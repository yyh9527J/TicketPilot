from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class ActionOut(ORMModel):
    id: uuid.UUID
    conversation_id: uuid.UUID | None
    tool_name: str
    args: dict[str, Any]
    status: str
    requested_by: str
    reviewed_by: uuid.UUID | None
    result: dict[str, Any] | None
    error: str | None
    created_at: datetime
    reviewed_at: datetime | None
    executed_at: datetime | None


class ActionListResponse(BaseModel):
    items: list[ActionOut]
    total: int
    limit: int
    offset: int


class RejectRequest(BaseModel):
    reason: str = Field(default="rejected by reviewer", min_length=1, max_length=1000)


class ApproveResponse(BaseModel):
    action: ActionOut
    replayed: bool = False
