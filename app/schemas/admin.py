from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class TenantSettingsOut(BaseModel):
    id: str
    name: str
    slug: str
    plan: str
    publishable_key: str
    allowed_origins: list[str]


class TenantUpdate(BaseModel):
    name: str | None = None
    allowed_origins: list[str] | None = None


class JobOut(ORMModel):
    id: uuid.UUID
    type: str
    status: str
    attempts: int
    max_attempts: int
    error: str | None = None
    created_at: datetime
    finished_at: datetime | None


class JobListResponse(BaseModel):
    items: list[JobOut]
    total: int
    limit: int
    offset: int


class UsageBucket(BaseModel):
    kind: str
    events: int
    quantity: int
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_micros: int = 0


class UsageSummary(BaseModel):
    month: str
    conversations: int
    messages: int
    tickets: int
    actions_pending: int
    tokens: int
    cost_micros: int
    buckets: list[UsageBucket]


class DashboardStats(BaseModel):
    conversations_total: int
    conversations_30d: int
    escalated_total: int
    tickets_open: int
    tickets_total: int
    actions_pending: int
    knowledge_sources: int
    knowledge_chunks: int
    auto_resolution_rate: float
    escalation_rate: float
    p50_latency_ms: float | None = None
    p95_latency_ms: float | None = None


class AuditLogOut(ORMModel):
    id: int
    actor_type: str
    actor_id: str | None
    action: str
    target_type: str | None
    target_id: str | None
    detail: dict[str, Any]
    request_id: str | None
    created_at: datetime


class AuditListResponse(BaseModel):
    items: list[AuditLogOut]
    total: int
    limit: int
    offset: int


class HealthResponse(BaseModel):
    status: str
    version: str
    env: str
    database: str
    queue: str
    llm: str
    embeddings: str


class OrderCreate(BaseModel):
    order_no: str = Field(min_length=2, max_length=64)
    customer_name: str = "demo"
    customer_phone: str | None = None
    status: str = "paid"
    amount_cents: int = Field(default=19900, ge=0)
    currency: str = "CNY"
    items: list[dict[str, Any]] | None = None
    purchased_at: datetime | None = None
    refund_deadline: datetime | None = None
    meta: dict[str, Any] | None = None


class OrderOut(ORMModel):
    id: uuid.UUID
    order_no: str
    customer_name: str
    status: str
    amount_cents: int
    currency: str
    items: list[dict[str, Any]] | None = None
    purchased_at: datetime | None = None
    refund_deadline: datetime | None = None
    created_at: datetime


class OrderListResponse(BaseModel):
    items: list[OrderOut]
    total: int
