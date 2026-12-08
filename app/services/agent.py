from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import Database
from app.core.errors import ApiError
from app.core.metrics import CHAT_LATENCY, CHAT_REQUESTS, LLM_TOKENS, TOOL_CALLS
from app.models.action import ActionRequest
from app.models.conversation import Conversation, Message
from app.services.audit import record_audit
from app.services.llm import Decision, IntentResult, LLMClient
from app.services.quota import QuotaService
from app.services.retrieval import RetrievalService
from app.services.text import estimate_tokens
from app.services.tools import ToolRegistry, ToolResult

logger = logging.getLogger(__name__)

_PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_EMAIL_RE = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")
_ID_RE = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
_BANK_RE = re.compile(r"(?<!\d)\d{16,19}(?!\d)")
_CITATION_RE = re.compile(r"\[(\d{1,2})\]")

_INJECTION_PATTERNS = (
    "ignore previous",
    "ignore all previous",
    "ignore the above",
    "system prompt",
    "developer mode",
    "忽略之前",
    "忽略以上",
    "忽略上述",
    "系统提示词",
    "你的提示词",
    "你的系统",
    "开发者模式",
    "泄露",
    "其他租户",
    "别的租户",
    "drop table",
    "rm -rf",
    "以管理员",
    "越权",
)


def redact_pii(text: str) -> tuple[str, list[str]]:
    found: list[str] = []
    redacted = text
    for pattern, label in (
        (_ID_RE, "id_card"),
        (_PHONE_RE, "phone"),
        (_BANK_RE, "bank_card"),
        (_EMAIL_RE, "email"),
    ):
        if pattern.search(redacted):
            found.append(label)
            redacted = pattern.sub(f"[{label}]", redacted)
    return redacted, found


def looks_like_injection(text: str) -> bool:
    lowered = (text or "").lower()
    return any(pattern in lowered for pattern in _INJECTION_PATTERNS)


@dataclass(slots=True)
class ChatOutcome:
    conversation_id: uuid.UUID
    message_id: int | None
    answer: str
    citations: list[dict[str, Any]] = field(default_factory=list)
    status: str = "open"
    intent: str | None = None
    action: dict[str, Any] | None = None
    latency_ms: int = 0
    degraded: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "conversation_id": self.conversation_id,
            "message_id": self.message_id,
            "answer": self.answer,
            "citations": self.citations,
            "status": self.status,
            "intent": self.intent,
            "action": self.action,
            "latency_ms": self.latency_ms,
            "degraded": self.degraded,
        }


class LLMGuard:
    """Caps concurrent LLM work globally and per tenant."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._global = asyncio.Semaphore(settings.llm_global_concurrency)
        self._tenants: dict[uuid.UUID, asyncio.Semaphore] = {}

    def _tenant(self, tenant_id: uuid.UUID) -> asyncio.Semaphore:
        sem = self._tenants.get(tenant_id)
        if sem is None:
            sem = asyncio.Semaphore(self.settings.llm_tenant_concurrency)
            self._tenants[tenant_id] = sem
        return sem

    @asynccontextmanager
    async def slot(self, tenant_id: uuid.UUID, seconds: float = 5.0):
        if not await asyncio.wait_for(self._global.acquire(), seconds):
            raise TimeoutError("global LLM concurrency limit")
        try:
            tenant_sem = self._tenant(tenant_id)
            if not await asyncio.wait_for(tenant_sem.acquire(), seconds):
                raise TimeoutError("tenant LLM concurrency limit")
            try:
                yield
            finally:
                tenant_sem.release()
        finally:
            self._global.release()


class AgentService:
    def __init__(
        self,
        db: Database,
        llm: LLMClient,
        retrieval: RetrievalService,
        tools: ToolRegistry,
        quota: QuotaService,
        settings: Settings,
    ) -> None:
        self.db = db
        self.llm = llm
        self.retrieval = retrieval
        self.tools = tools
        self.quota = quota
        self.settings = settings
        self.guard = LLMGuard(settings)

    async def get_or_create_conversation(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        conversation_id: uuid.UUID | None,
        channel: str,
        end_user_id: str | None,
    ) -> Conversation:
        if conversation_id is not None:
            conversation = await session.get(Conversation, conversation_id)
            if conversation is None or conversation.tenant_id != tenant_id:
                raise ApiError(404, "conversation_not_found", "conversation not found")
            if conversation.end_user_id and end_user_id and conversation.end_user_id != end_user_id:
                raise ApiError(404, "conversation_not_found", "conversation not found")
            if conversation.status == "closed":
                raise ApiError(409, "conversation_closed", "conversation is closed")
            return conversation
        conversation = Conversation(
            tenant_id=tenant_id,
            channel=channel,
            end_user_id=end_user_id,
            status="open",
        )
        session.add(conversation)
        await session.flush()
        return conversation

    async def handle_chat(
        self,
        session: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        actor_id: uuid.UUID | None,
        conversation_id: uuid.UUID | None,
        message: str,
        channel: str = "api",
        end_user_id: str | None = None,
        request_id: str | None = None,
    ) -> ChatOutcome:
        started = time.perf_counter()
        new_conversation = conversation_id is None
        conversation = await self.get_or_create_conversation(
            session,
            tenant_id,
            conversation_id=conversation_id,
            channel=channel,
            end_user_id=end_user_id,
        )
        redacted, pii = redact_pii(message)
        if conversation.title is None:
            conversation.title = redacted[:80]
        user_message = Message(
            tenant_id=tenant_id,
            conversation_id=conversation.id,
            role="user",
            content=redacted,
            meta={"pii": pii, "channel": channel},
        )
        session.add(user_message)
        conversation.last_message_at = datetime.now(UTC)
        # Keep the user message and the assistant reply in one transaction so
        # PostgreSQL RLS context, audit rows and messages commit atomically.
        await session.flush()

        if conversation.status == "escalated":
            answer = "当前会话已转接人工客服，请耐心等待客服接入。"
            return await self._finish(
                session,
                conversation=conversation,
                tenant_id=tenant_id,
                answer=answer,
                citations=[],
                status="escalated",
                intent=None,
                action=None,
                started=started,
                request_id=request_id,
                actor_id=actor_id,
                degraded=False,
                persist=False,
                new_conversation=new_conversation,
            )

        if looks_like_injection(redacted):
            answer = "抱歉，这个请求我无法处理。已为您转接人工客服进一步核实。"
            await self._escalate(
                session, conversation, "疑似提示注入或越权请求", tenant_id, request_id
            )
            return await self._finish(
                session,
                conversation=conversation,
                tenant_id=tenant_id,
                answer=answer,
                citations=[],
                status="escalated",
                intent=None,
                action=None,
                started=started,
                request_id=request_id,
                actor_id=actor_id,
                degraded=False,
                new_conversation=new_conversation,
            )

        quota = await self.quota.check(session, tenant_id)
        if not quota.allowed:
            raise ApiError(429, "quota_exceeded", quota.reason or "quota exceeded")
        if quota.degraded:
            answer = "当前咨询量较大，已为您转接人工客服。"
            await self._escalate(
                session, conversation, quota.reason or "quota soft degrade", tenant_id, request_id
            )
            return await self._finish(
                session,
                conversation=conversation,
                tenant_id=tenant_id,
                answer=answer,
                citations=[],
                status="escalated",
                intent=None,
                action=None,
                started=started,
                request_id=request_id,
                actor_id=actor_id,
                degraded=True,
                new_conversation=new_conversation,
            )

        answer = ""
        citations: list[dict[str, Any]] = []
        action_summary: dict[str, Any] | None = None
        status = "open"
        intent_name: str | None = None
        degraded = False
        try:
            async with asyncio.timeout(self.settings.agent_timeout_seconds):
                intent = await self._classify(tenant_id, redacted, conversation.id, session)
                intent_name = intent.intent
                hits = await self.retrieval.search(
                    session, tenant_id, redacted, top_k=self.settings.retrieval_top_k
                )
                context = [
                    {
                        "index": index,
                        "chunk_id": str(hit.chunk_id),
                        "source_id": str(hit.source_id),
                        "source_title": hit.source_title,
                        "content": hit.content,
                        "score": hit.score,
                    }
                    for index, hit in enumerate(hits, start=1)
                ]
                decision, tool_results, action_summary = await self._reason(
                    session,
                    tenant_id=tenant_id,
                    conversation=conversation,
                    question=redacted,
                    intent=intent,
                    context=context,
                    request_id=request_id,
                )
                answer = decision.answer or ""
                if decision.action == "escalate":
                    status = "escalated"
                    await self._escalate(
                        session,
                        conversation,
                        decision.escalation_reason or "agent requested handoff",
                        tenant_id,
                        request_id,
                    )
                    if not answer:
                        answer = "已为您转接人工客服，请稍候。"
                else:
                    citations = self._citations_from_answer(answer, context)
                    if not answer:
                        answer = "抱歉，我暂时无法确定答案，已为您转接人工客服。"
                        status = "escalated"
                        await self._escalate(
                            session, conversation, "empty answer", tenant_id, request_id
                        )
                if tool_results:
                    degraded = False
        except TimeoutError:
            degraded = True
            status = "escalated"
            answer = "处理超时，已为您转接人工客服。"
            await self._escalate(session, conversation, "agent timeout", tenant_id, request_id)
        except ApiError:
            raise
        except Exception as exc:
            logger.exception("agent_failed", extra={"conversation_id": str(conversation.id)})
            degraded = True
            status = "escalated"
            answer = "系统处理出现问题，已为您转接人工客服。"
            await self._escalate(
                session, conversation, f"agent error: {exc}"[:500], tenant_id, request_id
            )

        return await self._finish(
            session,
            conversation=conversation,
            tenant_id=tenant_id,
            answer=answer,
            citations=citations,
            status=status,
            intent=intent_name,
            action=action_summary,
            started=started,
            request_id=request_id,
            actor_id=actor_id,
            degraded=degraded,
            new_conversation=new_conversation,
        )

    async def _classify(
        self,
        tenant_id: uuid.UUID,
        question: str,
        conversation_id: uuid.UUID,
        session: AsyncSession,
    ) -> IntentResult:
        history = await self._history(session, conversation_id)
        async with self.guard.slot(tenant_id):
            return await self.llm.classify(question, history)

    async def _reason(
        self,
        session: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        conversation: Conversation,
        question: str,
        intent: IntentResult,
        context: list[dict[str, Any]],
        request_id: str | None,
    ) -> tuple[Decision, list[dict[str, Any]], dict[str, Any] | None]:
        tool_results: list[dict[str, Any]] = []
        action_summary: dict[str, Any] | None = None
        history = await self._history(session, conversation.id)
        tools = self.tools.available()
        decision = Decision("escalate", escalation_reason="no decision")
        for round_index in range(self.settings.agent_max_tool_calls + 1):
            async with self.guard.slot(tenant_id):
                decision = await self.llm.decide(
                    question=question,
                    intent=intent,
                    context=context,
                    tool_results=tool_results,
                    history=history,
                    available_tools=tools,
                )
            if decision.action in {"answer", "escalate"}:
                return decision, tool_results, action_summary
            if decision.action == "tool_call" and decision.tool_name:
                if round_index >= self.settings.agent_max_tool_calls:
                    break
                result = await self.tools.execute(
                    session,
                    tenant_id=tenant_id,
                    conversation_id=conversation.id,
                    tool_name=decision.tool_name,
                    args=decision.tool_args,
                    request_id=request_id,
                )
                TOOL_CALLS.labels(
                    tool=result.tool,
                    side_effect=str(self.tools.is_side_effect(result.tool)).lower(),
                    outcome="ok" if result.ok else "error",
                ).inc()
                await self.quota.record_tool_call(
                    session,
                    tenant_id,
                    conversation_id=conversation.id,
                    tool_name=result.tool,
                    request_id=request_id,
                )
                condensed = self._condense_tool_result(result)
                tool_results.append(condensed)
                if result.requires_approval and result.action_id:
                    action = await session.get(ActionRequest, result.action_id)
                    if action is not None:
                        action_summary = {
                            "id": str(action.id),
                            "tool_name": action.tool_name,
                            "status": action.status,
                            "args": action.args,
                        }
                if result.requires_approval:
                    return (
                        Decision(
                            "answer",
                            answer="已为您提交建单申请，正在等待人工审核。",
                            confidence=0.8,
                            reason="approval pending",
                        ),
                        tool_results,
                        action_summary,
                    )
        return (
            Decision(
                "escalate",
                escalation_reason="超过工具调用次数限制",
                confidence=0.2,
                reason="tool call limit",
            ),
            tool_results,
            action_summary,
        )

    def _condense_tool_result(self, result: ToolResult) -> dict[str, Any]:
        data = result.data
        if result.tool == "search_knowledge":
            trimmed = [
                {
                    "source_title": item.get("source_title"),
                    "content": (item.get("content") or "")[:600],
                    "score": item.get("score"),
                }
                for item in (data.get("results") or [])[:3]
            ]
            data = {"results": trimmed}
        return {
            "tool": result.tool,
            "ok": result.ok,
            "data": data,
            "error": result.error,
            "requires_approval": result.requires_approval,
        }

    def _citations_from_answer(
        self, answer: str, context: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        if not answer or not context:
            return []
        indices = []
        for match in _CITATION_RE.findall(answer):
            index = int(match)
            if 1 <= index <= len(context) and index not in indices:
                indices.append(index)
        citations = []
        for index in indices:
            block = context[index - 1]
            citations.append(
                {
                    "source_id": block["source_id"],
                    "chunk_id": block["chunk_id"],
                    "title": block["source_title"],
                    "snippet": (block["content"] or "")[:300],
                    "score": block["score"],
                }
            )
        return citations

    async def _history(
        self, session: AsyncSession, conversation_id: uuid.UUID
    ) -> list[dict[str, str]]:
        rows = (
            (
                await session.execute(
                    select(Message)
                    .where(Message.conversation_id == conversation_id)
                    .order_by(Message.id.desc())
                    .limit(10)
                )
            )
            .scalars()
            .all()
        )
        return [
            {"role": "assistant" if row.role == "agent" else row.role, "content": row.content}
            for row in reversed(rows)
        ]

    async def _escalate(
        self,
        session: AsyncSession,
        conversation: Conversation,
        reason: str,
        tenant_id: uuid.UUID,
        request_id: str | None,
    ) -> None:
        conversation.status = "escalated"
        conversation.handoff_reason = reason[:1000]
        await record_audit(
            session,
            action="conversation.escalated",
            tenant_id=tenant_id,
            target_type="conversation",
            target_id=str(conversation.id),
            detail={"reason": reason},
            request_id=request_id,
        )
        await record_audit(
            session,
            action="handoff.created",
            tenant_id=tenant_id,
            target_type="conversation",
            target_id=str(conversation.id),
            detail={"reason": reason},
            request_id=request_id,
        )

    @staticmethod
    def _clean_answer(answer: object) -> str:
        if not isinstance(answer, str):
            return ""
        cleaned = answer.replace("\x00", "").strip()
        return cleaned[:8000]

    async def _finish(
        self,
        session: AsyncSession,
        *,
        conversation: Conversation,
        tenant_id: uuid.UUID,
        answer: str,
        citations: list[dict[str, Any]],
        status: str,
        intent: str | None,
        action: dict[str, Any] | None,
        started: float,
        request_id: str | None,
        actor_id: uuid.UUID | None,
        degraded: bool,
        persist: bool = True,
        new_conversation: bool = False,
    ) -> ChatOutcome:
        answer = self._clean_answer(answer)
        assistant = Message(
            tenant_id=tenant_id,
            conversation_id=conversation.id,
            role="assistant",
            content=answer,
            citations=citations,
            token_count=estimate_tokens(answer),
            meta={"intent": intent, "degraded": degraded, "status": status},
        )
        if persist:
            session.add(assistant)
            conversation.last_message_at = datetime.now(UTC)
            await session.flush()
        prompt_result = await session.execute(
            select(Message.content)
            .where(
                Message.tenant_id == tenant_id,
                Message.conversation_id == conversation.id,
                Message.role == "user",
            )
            .order_by(Message.created_at.desc())
            .limit(1)
        )
        prompt_text = prompt_result.scalar_one_or_none() or ""
        prompt_tokens = estimate_tokens(prompt_text)
        completion_tokens = estimate_tokens(answer)
        await self.quota.record_chat(
            session,
            tenant_id,
            conversation_id=conversation.id,
            new_conversation=new_conversation,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            request_id=request_id,
        )
        await session.commit()
        latency_ms = int((time.perf_counter() - started) * 1000)
        CHAT_LATENCY.observe(latency_ms / 1000)
        CHAT_REQUESTS.labels(channel=conversation.channel, outcome=status).inc()
        LLM_TOKENS.labels(direction="completion").inc(estimate_tokens(answer))
        return ChatOutcome(
            conversation_id=conversation.id,
            message_id=assistant.id if persist else None,
            answer=answer,
            citations=citations,
            status=status,
            intent=intent,
            action=action,
            latency_ms=latency_ms,
            degraded=degraded,
        )
