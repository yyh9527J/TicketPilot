from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import ApiError
from app.models.action import ActionRequest, IdempotencyKey
from app.models.base import as_utc
from app.models.ticket import Ticket
from app.models.user import ROLE_RANK
from app.services.audit import record_audit

# Tools whose execution changes money/customer state beyond a normal ticket.
HIGH_RISK_TOOLS = frozenset({"issue_refund", "refund_order"})


class ActionService:
    def __init__(self) -> None:
        pass

    async def list_actions(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[ActionRequest], int]:
        stmt = select(ActionRequest).where(ActionRequest.tenant_id == tenant_id)
        count_stmt = (
            select(func.count())
            .select_from(ActionRequest)
            .where(ActionRequest.tenant_id == tenant_id)
        )
        if status:
            stmt = stmt.where(ActionRequest.status == status)
            count_stmt = count_stmt.where(ActionRequest.status == status)
        total = int((await session.execute(count_stmt)).scalar_one())
        rows = (
            (
                await session.execute(
                    stmt.order_by(ActionRequest.created_at.desc()).limit(limit).offset(offset)
                )
            )
            .scalars()
            .all()
        )
        return list(rows), total

    async def _load_action(
        self, session: AsyncSession, tenant_id: uuid.UUID, action_id: uuid.UUID
    ) -> ActionRequest:
        action = await session.get(ActionRequest, action_id)
        if action is None or action.tenant_id != tenant_id:
            raise ApiError(404, "action_not_found", "action request not found")
        return action

    async def _claim(
        self,
        session: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        action_id: uuid.UUID,
        actor_id: uuid.UUID,
        now: datetime,
        target: str,
    ) -> ActionRequest:
        """Atomically move a pending action to approved/rejected.

        A plain SELECT-then-write check is racy on PostgreSQL: two reviewers can
        both read ``pending`` and execute twice. The conditional UPDATE makes
        exactly one of them win; loser gets 409.
        """
        result = await session.execute(
            update(ActionRequest)
            .where(
                ActionRequest.id == action_id,
                ActionRequest.tenant_id == tenant_id,
                ActionRequest.status == "pending",
            )
            .values(status=target, reviewed_by=actor_id, reviewed_at=now)
        )
        if result.rowcount != 1:
            current = await self._load_action(session, tenant_id, action_id)
            raise ApiError(409, "action_not_pending", f"action is already {current.status}")
        return await self._load_action(session, tenant_id, action_id)

    def _request_hash(self, action_id: uuid.UUID, decision: str, actor_id: uuid.UUID) -> str:
        return hashlib.sha256(f"{decision}:{action_id}:{actor_id}".encode()).hexdigest()

    async def _check_idempotency(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        key: str,
        request_hash: str,
    ) -> IdempotencyKey | None:
        existing = await session.get(IdempotencyKey, (tenant_id, key))
        if existing is not None:
            if existing.expires_at is not None and as_utc(existing.expires_at) <= datetime.now(UTC):
                # Expired records must not pin a key forever.
                await session.delete(existing)
                await session.flush()
                return None
            if existing.request_hash != request_hash:
                raise ApiError(
                    409,
                    "idempotency_conflict",
                    "idempotency key reused with different request",
                )
            return existing
        return None

    async def _store_idempotency(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        key: str,
        request_hash: str,
        response: dict[str, Any],
    ) -> None:
        ttl = timedelta(hours=max(1, get_settings().idempotency_ttl_hours))
        session.add(
            IdempotencyKey(
                tenant_id=tenant_id,
                key=key,
                request_hash=request_hash,
                status_code=200,
                response=response,
                expires_at=datetime.now(UTC) + ttl,
            )
        )
        await session.flush()

    async def approve(
        self,
        session: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        actor_id: uuid.UUID,
        actor_role: str,
        action_id: uuid.UUID,
        idempotency_key: str,
        request_id: str | None = None,
    ) -> tuple[ActionRequest, bool]:
        request_hash = self._request_hash(action_id, "approve", actor_id)
        existing = await self._check_idempotency(session, tenant_id, idempotency_key, request_hash)
        if existing is not None:
            action = await self._load_action(session, tenant_id, action_id)
            return action, True

        action = await self._load_action(session, tenant_id, action_id)
        if action.requested_by_user_id == actor_id:
            raise ApiError(403, "self_approval", "you cannot approve your own request")
        if (
            action.tool_name in HIGH_RISK_TOOLS
            and ROLE_RANK.get(actor_role, 0) < ROLE_RANK["admin"]
        ):
            raise ApiError(403, "approval_forbidden", "high-risk actions require an admin")

        now = datetime.now(UTC)
        action = await self._claim(
            session,
            tenant_id=tenant_id,
            action_id=action_id,
            actor_id=actor_id,
            now=now,
            target="approved",
        )
        action_id_value = action.id
        try:
            async with session.begin_nested():
                result = await self._execute(session, action)
                action.status = "executed"
                action.result = result
                action.executed_at = now
        except Exception as exc:
            # The nested transaction rolled back; persist the failure in its own
            # transaction so reviewers can see why nothing was executed.
            await session.rollback()
            failed = await session.get(ActionRequest, action_id_value)
            if failed is not None:
                failed.status = "failed"
                failed.error = str(exc)[:2000]
                failed.reviewed_by = actor_id
                failed.reviewed_at = now
                await record_audit(
                    session,
                    action="action.failed",
                    tenant_id=tenant_id,
                    actor_id=actor_id,
                    target_type="action_request",
                    target_id=str(action_id_value),
                    detail={"tool": failed.tool_name, "error": failed.error},
                    request_id=request_id,
                )
                await session.commit()
            raise ApiError(
                422, "action_execution_failed", "the action could not be executed"
            ) from exc

        await record_audit(
            session,
            action="action.approved",
            tenant_id=tenant_id,
            actor_id=actor_id,
            target_type="action_request",
            target_id=str(action.id),
            detail={"tool": action.tool_name, "result": action.result},
            request_id=request_id,
        )
        await self._store_idempotency(
            session,
            tenant_id,
            idempotency_key,
            request_hash,
            {"action_id": str(action.id), "status": action.status},
        )
        await session.flush()
        return action, False

    async def _execute(self, session: AsyncSession, action: ActionRequest) -> dict[str, Any]:
        if action.tool_name == "create_ticket":
            ticket = Ticket(
                tenant_id=action.tenant_id,
                conversation_id=action.conversation_id,
                source_action_id=action.id,
                title=str(action.args.get("subject", "售后工单"))[:300],
                description=action.args.get("description"),
                priority=action.args.get("priority", "normal"),
                status="open",
            )
            session.add(ticket)
            await session.flush()
            return {"ticket_id": str(ticket.id), "ticket_status": ticket.status}
        raise ValueError(f"no executor for tool {action.tool_name}")

    async def reject(
        self,
        session: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        actor_id: uuid.UUID,
        action_id: uuid.UUID,
        reason: str,
        idempotency_key: str,
        request_id: str | None = None,
    ) -> tuple[ActionRequest, bool]:
        request_hash = self._request_hash(action_id, "reject", actor_id)
        existing = await self._check_idempotency(session, tenant_id, idempotency_key, request_hash)
        if existing is not None:
            action = await self._load_action(session, tenant_id, action_id)
            return action, True

        now = datetime.now(UTC)
        action = await self._claim(
            session,
            tenant_id=tenant_id,
            action_id=action_id,
            actor_id=actor_id,
            now=now,
            target="rejected",
        )
        action.result = {"reason": reason}
        await record_audit(
            session,
            action="action.rejected",
            tenant_id=tenant_id,
            actor_id=actor_id,
            target_type="action_request",
            target_id=str(action.id),
            detail={"tool": action.tool_name, "reason": reason},
            request_id=request_id,
        )
        await self._store_idempotency(
            session,
            tenant_id,
            idempotency_key,
            request_hash,
            {"action_id": str(action.id), "status": action.status},
        )
        await session.flush()
        return action, False


action_service = ActionService()
