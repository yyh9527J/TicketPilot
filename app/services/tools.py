from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.action import ActionRequest
from app.models.conversation import Conversation, Message
from app.models.order import Order
from app.services.audit import record_audit
from app.services.retrieval import RetrievalService


class SearchKnowledgeArgs(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=10)


class GetOrderArgs(BaseModel):
    order_id: str = Field(min_length=2, max_length=64)


class CheckRefundArgs(BaseModel):
    order_id: str = Field(min_length=2, max_length=64)


class CreateTicketArgs(BaseModel):
    subject: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)
    priority: Literal["low", "normal", "high", "urgent"] = "normal"
    order_id: str | None = Field(default=None, max_length=64)


class EscalateArgs(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


@dataclass(slots=True)
class ToolResult:
    tool: str
    ok: bool
    data: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    requires_approval: bool = False
    action_id: uuid.UUID | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "ok": self.ok,
            "data": self.data,
            "error": self.error,
            "requires_approval": self.requires_approval,
            "action_id": str(self.action_id) if self.action_id else None,
        }


@dataclass(slots=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    side_effect: bool


SPECS: list[ToolSpec] = [
    ToolSpec(
        "search_knowledge",
        "在租户知识库中检索相关文档片段，回答产品与政策问题前应先检索。",
        SearchKnowledgeArgs,
        False,
    ),
    ToolSpec(
        "get_order",
        "按订单号查询订单状态、金额和购买时间。只读。",
        GetOrderArgs,
        False,
    ),
    ToolSpec(
        "check_refund_eligibility",
        "按订单号检查是否满足退款条件（只检查，不执行退款）。",
        CheckRefundArgs,
        False,
    ),
    ToolSpec(
        "create_ticket",
        "创建售后工单。写操作，必须经过人工审批后才会真正执行。",
        CreateTicketArgs,
        True,
    ),
    ToolSpec(
        "escalate_to_human",
        "把会话升级给人工客服。",
        EscalateArgs,
        True,
    ),
]


class ToolRegistry:
    def __init__(self, retrieval: RetrievalService, settings: Settings) -> None:
        self.retrieval = retrieval
        self.settings = settings
        self._specs = {spec.name: spec for spec in SPECS}

    def available(self) -> list[dict[str, Any]]:
        out = []
        for spec in SPECS:
            schema = spec.args_model.model_json_schema()
            out.append(
                {
                    "name": spec.name,
                    "description": spec.description,
                    "args": schema.get("properties", {}),
                    "side_effect": spec.side_effect,
                }
            )
        return out

    def is_side_effect(self, name: str) -> bool:
        spec = self._specs.get(name)
        return bool(spec and spec.side_effect)

    async def execute(
        self,
        session: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID | None,
        tool_name: str,
        args: dict[str, Any],
        request_id: str | None = None,
    ) -> ToolResult:
        spec = self._specs.get(tool_name)
        if spec is None:
            return ToolResult(tool_name, False, error="unknown tool")
        try:
            parsed = spec.args_model.model_validate(args or {})
        except ValidationError as exc:
            return ToolResult(
                tool_name, False, error=f"invalid arguments: {exc.errors()[0]['msg']}"
            )

        if tool_name == "search_knowledge":
            assert isinstance(parsed, SearchKnowledgeArgs)
            hits = await self.retrieval.search(session, tenant_id, parsed.query, top_k=parsed.top_k)
            return ToolResult(
                tool_name,
                True,
                data={
                    "results": [
                        {
                            "chunk_id": str(hit.chunk_id),
                            "source_id": str(hit.source_id),
                            "source_title": hit.source_title,
                            "content": hit.content,
                            "score": hit.score,
                        }
                        for hit in hits
                    ]
                },
            )

        if tool_name == "get_order":
            assert isinstance(parsed, GetOrderArgs)
            order = await self._find_order(session, tenant_id, parsed.order_id)
            if order is None:
                return ToolResult(tool_name, False, error="order not found")
            return ToolResult(tool_name, True, data=self._order_payload(order))

        if tool_name == "check_refund_eligibility":
            assert isinstance(parsed, CheckRefundArgs)
            order = await self._find_order(session, tenant_id, parsed.order_id)
            if order is None:
                return ToolResult(tool_name, False, error="order not found")
            eligible, reason = self._refund_eligibility(order)
            return ToolResult(
                tool_name,
                True,
                data={"order_no": order.order_no, "eligible": eligible, "reason": reason},
            )

        if tool_name == "create_ticket":
            assert isinstance(parsed, CreateTicketArgs)
            action = ActionRequest(
                tenant_id=tenant_id,
                conversation_id=conversation_id,
                tool_name="create_ticket",
                args=parsed.model_dump(),
                status="pending",
                requested_by="agent",
            )
            session.add(action)
            await session.flush()
            await record_audit(
                session,
                action="action.requested",
                tenant_id=tenant_id,
                target_type="action_request",
                target_id=str(action.id),
                detail={"tool": "create_ticket", "args": parsed.model_dump()},
                request_id=request_id,
            )
            return ToolResult(
                tool_name,
                True,
                data={"status": "pending_approval", "action_id": str(action.id)},
                requires_approval=True,
                action_id=action.id,
            )

        if tool_name == "escalate_to_human":
            assert isinstance(parsed, EscalateArgs)
            if conversation_id is None:
                return ToolResult(tool_name, False, error="conversation required")
            conversation = await session.get(Conversation, conversation_id)
            if conversation is None or conversation.tenant_id != tenant_id:
                return ToolResult(tool_name, False, error="conversation not found")
            conversation.status = "escalated"
            conversation.handoff_reason = parsed.reason
            conversation.last_message_at = datetime.now(UTC)
            session.add(
                Message(
                    tenant_id=tenant_id,
                    conversation_id=conversation_id,
                    role="agent",
                    content="已为您转接人工客服，请稍候。",
                    meta={"kind": "handoff", "reason": parsed.reason},
                )
            )
            await record_audit(
                session,
                action="conversation.escalated",
                tenant_id=tenant_id,
                target_type="conversation",
                target_id=str(conversation_id),
                detail={"reason": parsed.reason},
                request_id=request_id,
            )
            return ToolResult(
                tool_name, True, data={"status": "escalated", "reason": parsed.reason}
            )

        return ToolResult(tool_name, False, error="unimplemented tool")

    async def _find_order(
        self, session: AsyncSession, tenant_id: uuid.UUID, order_no: str
    ) -> Order | None:
        stmt = select(Order).where(
            Order.tenant_id == tenant_id,
            Order.order_no == order_no.strip().upper(),
        )
        order = (await session.execute(stmt)).scalar_one_or_none()
        if order is not None:
            return order
        # tolerate lower-case input without changing stored data
        stmt = select(Order).where(Order.tenant_id == tenant_id, Order.order_no == order_no.strip())
        return (await session.execute(stmt)).scalar_one_or_none()

    def _order_payload(self, order: Order) -> dict[str, Any]:
        return {
            "order_no": order.order_no,
            "status": order.status,
            "amount_cents": order.amount_cents,
            "currency": order.currency,
            "items": order.items,
            "purchased_at": order.purchased_at.isoformat() if order.purchased_at else None,
            "refund_deadline": order.refund_deadline.isoformat() if order.refund_deadline else None,
        }

    def _refund_eligibility(self, order: Order) -> tuple[bool, str]:
        if order.status in {"refunded", "cancelled"}:
            return False, f"订单状态为 {order.status}"
        if order.status not in {"paid", "shipped", "delivered"}:
            return False, f"订单状态 {order.status} 不支持退款"
        deadline = order.refund_deadline
        if deadline is not None:
            if deadline.tzinfo is None:
                deadline = deadline.replace(tzinfo=UTC)
            if datetime.now(UTC) > deadline:
                return False, "已超过退款期限"
        return True, "在退款期限内且订单状态符合条件"
