from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.audit import UsageEvent

CONVERSATION_EVENT = "conversation_started"
MESSAGE_EVENT = "message_sent"
PROMPT_TOKEN_EVENT = "prompt_tokens"
COMPLETION_TOKEN_EVENT = "completion_tokens"
TOOL_CALL_EVENT = "tool_call"
TOKEN_EVENTS = (PROMPT_TOKEN_EVENT, COMPLETION_TOKEN_EVENT)


@dataclass(slots=True)
class QuotaDecision:
    allowed: bool
    degraded: bool
    reason: str | None
    conversations_used: int
    tokens_used: int


class QuotaService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @staticmethod
    def _month_start() -> datetime:
        now = datetime.now(UTC)
        return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    async def check(self, session: AsyncSession, tenant_id: uuid.UUID) -> QuotaDecision:
        start = self._month_start()
        conv = await session.execute(
            select(func.count(func.distinct(UsageEvent.conversation_id))).where(
                UsageEvent.tenant_id == tenant_id,
                UsageEvent.kind == CONVERSATION_EVENT,
                UsageEvent.conversation_id.is_not(None),
                UsageEvent.created_at >= start,
            )
        )
        tokens = await session.execute(
            select(func.coalesce(func.sum(UsageEvent.quantity), 0)).where(
                UsageEvent.tenant_id == tenant_id,
                UsageEvent.kind.in_(TOKEN_EVENTS),
                UsageEvent.created_at >= start,
            )
        )
        conversations_used = int(conv.scalar_one())
        tokens_used = int(tokens.scalar_one())
        if (
            self.settings.quota_monthly_conversations >= 0
            and conversations_used >= self.settings.quota_monthly_conversations
        ):
            return QuotaDecision(
                allowed=not self.settings.quota_soft_degrade,
                degraded=self.settings.quota_soft_degrade,
                reason="monthly conversation quota exceeded",
                conversations_used=conversations_used,
                tokens_used=tokens_used,
            )
        if (
            self.settings.quota_monthly_tokens >= 0
            and tokens_used >= self.settings.quota_monthly_tokens
        ):
            return QuotaDecision(
                allowed=not self.settings.quota_soft_degrade,
                degraded=self.settings.quota_soft_degrade,
                reason="monthly token quota exceeded",
                conversations_used=conversations_used,
                tokens_used=tokens_used,
            )
        return QuotaDecision(True, False, None, conversations_used, tokens_used)

    async def record_chat(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        conversation_id: uuid.UUID,
        new_conversation: bool = False,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        request_id: str | None = None,
    ) -> None:
        """Record one chat turn using distinct event types.

        Conversation quota counts distinct conversation_started events, never
        messages. Token events use the provider usage when available; the
        current LLM adapter returns no usage, so these are estimates and carry
        ``estimated: true`` in metadata.
        """
        if new_conversation:
            session.add(
                UsageEvent(
                    tenant_id=tenant_id,
                    conversation_id=conversation_id,
                    kind=CONVERSATION_EVENT,
                    quantity=1,
                    request_id=request_id,
                )
            )
        session.add(
            UsageEvent(
                tenant_id=tenant_id,
                conversation_id=conversation_id,
                kind=MESSAGE_EVENT,
                quantity=1,
                request_id=request_id,
            )
        )
        if prompt_tokens:
            session.add(
                UsageEvent(
                    tenant_id=tenant_id,
                    conversation_id=conversation_id,
                    kind=PROMPT_TOKEN_EVENT,
                    quantity=prompt_tokens,
                    prompt_tokens=prompt_tokens,
                    request_id=request_id,
                    meta={"estimated": True},
                )
            )
        if completion_tokens:
            session.add(
                UsageEvent(
                    tenant_id=tenant_id,
                    conversation_id=conversation_id,
                    kind=COMPLETION_TOKEN_EVENT,
                    quantity=completion_tokens,
                    completion_tokens=completion_tokens,
                    request_id=request_id,
                    meta={"estimated": True},
                )
            )
        await session.flush()

    async def record_tool_call(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        conversation_id: uuid.UUID,
        tool_name: str,
        request_id: str | None = None,
    ) -> None:
        session.add(
            UsageEvent(
                tenant_id=tenant_id,
                conversation_id=conversation_id,
                kind=TOOL_CALL_EVENT,
                quantity=1,
                request_id=request_id,
                meta={"tool": tool_name},
            )
        )
        await session.flush()
