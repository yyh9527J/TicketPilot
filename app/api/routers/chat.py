from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    Principal,
    get_container,
    get_session,
    require_role,
)
from app.core.errors import ApiError
from app.models.conversation import Conversation, Message
from app.schemas.chat import (
    ActionSummary,
    AgentMessageRequest,
    ChatRequest,
    ChatResponse,
    Citation,
    ConversationDetail,
    ConversationListResponse,
    ConversationOut,
    HandoffRequest,
    MessageOut,
)
from app.services.agent import ChatOutcome
from app.services.audit import record_audit
from app.services.container import Container

router = APIRouter(tags=["chat"])


def _response(outcome: ChatOutcome) -> ChatResponse:
    action = ActionSummary(**outcome.action) if outcome.action else None
    return ChatResponse(
        conversation_id=outcome.conversation_id,
        message_id=outcome.message_id,
        answer=outcome.answer,
        citations=[Citation(**citation) for citation in outcome.citations],
        status=outcome.status,
        intent=outcome.intent,
        action=action,
        latency_ms=outcome.latency_ms,
        degraded=outcome.degraded,
    )


def _payload(outcome: ChatOutcome) -> dict:
    return _response(outcome).model_dump(mode="json")


async def _get_conversation(
    session: AsyncSession, tenant_id: uuid.UUID, conversation_id: uuid.UUID
) -> Conversation:
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None or conversation.tenant_id != tenant_id:
        raise ApiError(404, "not_found", "conversation not found")
    return conversation


@router.post("/chat", response_model=ChatResponse)
async def chat(
    payload: ChatRequest,
    request: Request,
    principal: Principal = Depends(require_role("viewer")),
    session: AsyncSession = Depends(get_session),
    container: Container = Depends(get_container),
) -> ChatResponse:
    try:
        outcome = await container.agent.handle_chat(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            conversation_id=payload.conversation_id,
            message=payload.message,
            channel=payload.channel,
            end_user_id=payload.end_user_id,
            request_id=getattr(request.state, "request_id", None),
        )
    except TimeoutError:
        raise ApiError(504, "agent_timeout", "the agent took too long to respond") from None
    return _response(outcome)


@router.get("/conversations", response_model=ConversationListResponse)
async def list_conversations(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    status: str | None = None,
    channel: str | None = None,
    q: str | None = None,
    principal: Principal = Depends(require_role("viewer")),
    session: AsyncSession = Depends(get_session),
) -> ConversationListResponse:
    filters = [Conversation.tenant_id == principal.tenant_id]
    if status:
        filters.append(Conversation.status == status)
    if channel:
        filters.append(Conversation.channel == channel)
    if q:
        filters.append(Conversation.title.ilike(f"%{q}%"))
    total = (
        await session.execute(select(func.count()).select_from(Conversation).where(*filters))
    ).scalar_one()
    rows = (
        (
            await session.execute(
                select(Conversation)
                .where(*filters)
                .order_by(Conversation.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return ConversationListResponse(
        items=[ConversationOut.model_validate(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(
    conversation_id: uuid.UUID,
    principal: Principal = Depends(require_role("viewer")),
    session: AsyncSession = Depends(get_session),
) -> ConversationDetail:
    conversation = await _get_conversation(session, principal.tenant_id, conversation_id)
    rows = (
        (
            await session.execute(
                select(Message)
                .where(Message.conversation_id == conversation.id)
                .order_by(Message.id.asc())
            )
        )
        .scalars()
        .all()
    )
    return ConversationDetail(
        conversation=ConversationOut.model_validate(conversation),
        messages=[MessageOut.model_validate(message) for message in rows],
    )


@router.post("/conversations/{conversation_id}/messages", response_model=MessageOut)
async def send_agent_message(
    conversation_id: uuid.UUID,
    payload: AgentMessageRequest,
    request: Request,
    principal: Principal = Depends(require_role("agent")),
    session: AsyncSession = Depends(get_session),
) -> MessageOut:
    """Human agent reply: persists an agent message without invoking the AI."""
    conversation = await _get_conversation(session, principal.tenant_id, conversation_id)
    if conversation.status == "closed":
        raise ApiError(409, "conversation_closed", "conversation is closed")
    content = payload.content.strip()
    if not content:
        raise ApiError(422, "empty_message", "message content is required")
    message = Message(
        tenant_id=principal.tenant_id,
        conversation_id=conversation.id,
        role="agent",
        content=content,
        meta={"kind": "agent_reply", "author_id": str(principal.user_id)},
    )
    conversation.last_message_at = datetime.now(UTC)
    if conversation.status != "escalated":
        conversation.status = "escalated"
        conversation.handoff_reason = conversation.handoff_reason or "客服人工接入"
    session.add(message)
    await session.flush()
    await record_audit(
        session,
        action="conversation.agent_message",
        tenant_id=principal.tenant_id,
        actor_id=str(principal.user_id),
        actor_type="user",
        target_type="conversation",
        target_id=str(conversation.id),
        request_id=getattr(request.state, "request_id", None),
        detail={"message_id": message.id},
    )
    await session.commit()
    return MessageOut.model_validate(message)


@router.post("/conversations/{conversation_id}/handoff", response_model=ConversationOut)
async def handoff(
    conversation_id: uuid.UUID,
    payload: HandoffRequest,
    request: Request,
    principal: Principal = Depends(require_role("agent")),
    session: AsyncSession = Depends(get_session),
) -> ConversationOut:
    conversation = await _get_conversation(session, principal.tenant_id, conversation_id)
    if conversation.status == "closed":
        raise ApiError(409, "conversation_closed", "conversation is closed")
    if conversation.status == "escalated":
        return ConversationOut.model_validate(conversation)
    conversation.status = "escalated"
    conversation.handoff_reason = payload.reason
    conversation.last_message_at = datetime.now(UTC)
    session.add(
        Message(
            tenant_id=principal.tenant_id,
            conversation_id=conversation.id,
            role="agent",
            content="已为您转接人工客服，请稍候。",
            meta={"kind": "handoff", "reason": payload.reason},
        )
    )
    await record_audit(
        session,
        action="conversation.handoff_requested",
        tenant_id=principal.tenant_id,
        actor_id=str(principal.user_id),
        actor_type="user",
        target_type="conversation",
        target_id=str(conversation.id),
        request_id=getattr(request.state, "request_id", None),
        detail={"reason": payload.reason},
    )
    await session.commit()
    return ConversationOut.model_validate(conversation)
