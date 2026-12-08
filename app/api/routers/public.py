from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_container, get_public_tenant, get_session
from app.core.errors import ApiError
from app.core.security import create_conversation_token, verify_conversation_token
from app.models.tenant import Tenant
from app.schemas.chat import (
    ActionSummary,
    ChatResponse,
    Citation,
    PublicChatRequest,
)
from app.services.container import Container

router = APIRouter(tags=["public"])

WIDGET_JS = Path(__file__).resolve().parents[3] / "web" / "widget" / "widget.js"


def _response(outcome, conversation_token: str | None = None) -> ChatResponse:
    return ChatResponse(
        conversation_id=outcome.conversation_id,
        message_id=outcome.message_id,
        answer=outcome.answer,
        citations=[Citation(**citation) for citation in outcome.citations],
        status=outcome.status,
        intent=outcome.intent,
        action=ActionSummary(**outcome.action) if outcome.action else None,
        latency_ms=outcome.latency_ms,
        degraded=outcome.degraded,
        conversation_token=conversation_token,
    )


@router.get("/public/config")
async def public_config(tenant: Tenant = Depends(get_public_tenant)) -> dict:
    return {
        "tenant": tenant.name,
        "slug": tenant.slug,
        "widget_title": "在线客服",
        "handoff_enabled": True,
    }


@router.post("/public/chat", response_model=ChatResponse)
async def public_chat(
    payload: PublicChatRequest,
    request: Request,
    tenant: Tenant = Depends(get_public_tenant),
    session: AsyncSession = Depends(get_session),
    container: Container = Depends(get_container),
) -> ChatResponse:
    if payload.conversation_id is not None:
        if not payload.conversation_token or not verify_conversation_token(
            payload.conversation_token, tenant.id, payload.conversation_id, container.settings
        ):
            raise ApiError(
                403, "invalid_conversation_token", "conversation token is missing or invalid"
            )
    try:
        outcome = await container.agent.handle_chat(
            session,
            tenant_id=tenant.id,
            actor_id=None,
            conversation_id=payload.conversation_id,
            message=payload.message,
            channel="widget",
            end_user_id=payload.end_user_id,
            request_id=getattr(request.state, "request_id", None),
        )
    except TimeoutError:
        raise ApiError(504, "agent_timeout", "the agent took too long to respond") from None
    token = create_conversation_token(tenant.id, outcome.conversation_id, container.settings)
    return _response(outcome, token)


def _widget_response() -> Response:
    if not WIDGET_JS.exists():
        return Response(
            "/* widget not built */", media_type="application/javascript", status_code=404
        )
    return Response(
        WIDGET_JS.read_text(encoding="utf-8"),
        media_type="application/javascript; charset=utf-8",
        headers={"Cache-Control": "public, max-age=60"},
    )


@router.get("/public/widget.js", include_in_schema=False)
async def widget_js() -> Response:
    return _widget_response()


@router.get("/widget.js", include_in_schema=False)
async def widget_js_root() -> Response:
    return _widget_response()
