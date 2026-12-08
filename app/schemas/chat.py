from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class Citation(BaseModel):
    source_id: uuid.UUID
    chunk_id: uuid.UUID | None = None
    title: str
    snippet: str | None = None
    score: float | None = None


class ActionSummary(BaseModel):
    id: uuid.UUID
    tool_name: str
    status: str
    args: dict[str, Any]


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: uuid.UUID | None = None
    channel: Literal["widget", "admin", "api"] = "api"
    end_user_id: str | None = Field(default=None, max_length=120)


class ChatResponse(BaseModel):
    conversation_id: uuid.UUID
    message_id: int | None
    answer: str
    citations: list[Citation]
    status: str
    intent: str | None = None
    action: ActionSummary | None = None
    latency_ms: int
    degraded: bool = False
    conversation_token: str | None = None


class PublicChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: uuid.UUID | None = None
    conversation_token: str | None = Field(default=None, max_length=512)
    end_user_id: str | None = Field(default=None, max_length=120)


class HandoffRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


class AgentMessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


class ConversationOut(ORMModel):
    id: uuid.UUID
    channel: str
    end_user_id: str | None
    title: str | None
    status: str
    handoff_reason: str | None
    created_at: datetime
    updated_at: datetime


class MessageOut(ORMModel):
    id: int
    role: str
    content: str
    citations: list[Any]
    token_count: int
    created_at: datetime


class ConversationDetail(BaseModel):
    conversation: ConversationOut
    messages: list[MessageOut]


class ConversationListResponse(BaseModel):
    items: list[ConversationOut]
    total: int
    limit: int
    offset: int
