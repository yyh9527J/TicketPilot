from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Principal, get_session, require_role
from app.schemas.action import (
    ActionListResponse,
    ActionOut,
    ApproveResponse,
    RejectRequest,
)
from app.services.approval import action_service

router = APIRouter(prefix="/actions", tags=["actions"])


@router.get("", response_model=ActionListResponse)
async def list_actions(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    status: str | None = Query(default="pending"),
    principal: Principal = Depends(require_role("agent")),
    session: AsyncSession = Depends(get_session),
) -> ActionListResponse:
    rows, total = await action_service.list_actions(
        session, principal.tenant_id, status=status, limit=limit, offset=offset
    )
    return ActionListResponse(
        items=[ActionOut.model_validate(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("/{action_id}/approve", response_model=ApproveResponse)
async def approve(
    action_id: uuid.UUID,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: Principal = Depends(require_role("agent")),
    session: AsyncSession = Depends(get_session),
) -> ApproveResponse:
    key = idempotency_key or f"action:{action_id}:{principal.user_id}"
    action, replayed = await action_service.approve(
        session,
        tenant_id=principal.tenant_id,
        actor_id=principal.user_id,
        actor_role=principal.role,
        action_id=action_id,
        idempotency_key=key,
        request_id=getattr(request.state, "request_id", None),
    )
    await session.commit()
    return ApproveResponse(action=ActionOut.model_validate(action), replayed=replayed)


@router.post("/{action_id}/reject", response_model=ApproveResponse)
async def reject(
    action_id: uuid.UUID,
    payload: RejectRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: Principal = Depends(require_role("agent")),
    session: AsyncSession = Depends(get_session),
) -> ApproveResponse:
    key = idempotency_key or f"action:{action_id}:reject:{principal.user_id}"
    action, replayed = await action_service.reject(
        session,
        tenant_id=principal.tenant_id,
        actor_id=principal.user_id,
        action_id=action_id,
        reason=payload.reason,
        idempotency_key=key,
        request_id=getattr(request.state, "request_id", None),
    )
    await session.commit()
    return ApproveResponse(action=ActionOut.model_validate(action), replayed=replayed)
