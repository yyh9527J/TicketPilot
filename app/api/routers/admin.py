from __future__ import annotations

from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    Principal,
    get_session,
    require_role,
)
from app.core.errors import ApiError
from app.core.security import new_publishable_key
from app.models.action import ActionRequest
from app.models.audit import AuditLog, UsageEvent
from app.models.conversation import Conversation, Message
from app.models.job import Job
from app.models.knowledge import KnowledgeChunk, KnowledgeSource
from app.models.order import Order
from app.models.tenant import Tenant
from app.models.ticket import Ticket
from app.schemas.admin import (
    AuditListResponse,
    AuditLogOut,
    DashboardStats,
    JobListResponse,
    JobOut,
    OrderCreate,
    OrderListResponse,
    OrderOut,
    TenantSettingsOut,
    TenantUpdate,
    UsageBucket,
    UsageSummary,
)
from app.services.audit import record_audit

router = APIRouter(prefix="/admin", tags=["admin"])


def _month_start() -> datetime:
    now = datetime.now(UTC)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def _count(session: AsyncSession, stmt) -> int:
    return int((await session.execute(stmt)).scalar_one())


@router.get("/dashboard", response_model=DashboardStats)
async def dashboard(
    principal: Principal = Depends(require_role("admin")),
    session: AsyncSession = Depends(get_session),
) -> DashboardStats:
    tenant_id = principal.tenant_id
    total = await _count(
        session,
        select(func.count()).select_from(Conversation).where(Conversation.tenant_id == tenant_id),
    )
    escalated = await _count(
        session,
        select(func.count())
        .select_from(Conversation)
        .where(Conversation.tenant_id == tenant_id, Conversation.status == "escalated"),
    )
    since = datetime.now(UTC) - timedelta(days=30)
    last_30d = await _count(
        session,
        select(func.count())
        .select_from(Conversation)
        .where(Conversation.tenant_id == tenant_id, Conversation.created_at >= since),
    )
    tickets_total = await _count(
        session, select(func.count()).select_from(Ticket).where(Ticket.tenant_id == tenant_id)
    )
    tickets_open = await _count(
        session,
        select(func.count())
        .select_from(Ticket)
        .where(Ticket.tenant_id == tenant_id, Ticket.status.in_(["open", "pending"])),
    )
    actions_pending = await _count(
        session,
        select(func.count())
        .select_from(ActionRequest)
        .where(ActionRequest.tenant_id == tenant_id, ActionRequest.status == "pending"),
    )
    sources = await _count(
        session,
        select(func.count())
        .select_from(KnowledgeSource)
        .where(KnowledgeSource.tenant_id == tenant_id),
    )
    chunks = await _count(
        session,
        select(func.count())
        .select_from(KnowledgeChunk)
        .where(KnowledgeChunk.tenant_id == tenant_id),
    )
    return DashboardStats(
        conversations_total=total,
        conversations_30d=last_30d,
        escalated_total=escalated,
        tickets_open=tickets_open,
        tickets_total=tickets_total,
        actions_pending=actions_pending,
        knowledge_sources=sources,
        knowledge_chunks=chunks,
        auto_resolution_rate=round((total - escalated) / total, 4) if total else 0.0,
        escalation_rate=round(escalated / total, 4) if total else 0.0,
    )


@router.get("/usage", response_model=UsageSummary)
async def usage(
    principal: Principal = Depends(require_role("admin")),
    session: AsyncSession = Depends(get_session),
) -> UsageSummary:
    tenant_id = principal.tenant_id
    start = _month_start()
    conversations = await _count(
        session,
        select(func.count())
        .select_from(Conversation)
        .where(Conversation.tenant_id == tenant_id, Conversation.created_at >= start),
    )
    messages = await _count(
        session,
        select(func.count())
        .select_from(Message)
        .where(Message.tenant_id == tenant_id, Message.created_at >= start),
    )
    tickets = await _count(
        session,
        select(func.count())
        .select_from(Ticket)
        .where(Ticket.tenant_id == tenant_id, Ticket.created_at >= start),
    )
    actions_pending = await _count(
        session,
        select(func.count())
        .select_from(ActionRequest)
        .where(ActionRequest.tenant_id == tenant_id, ActionRequest.status == "pending"),
    )
    rows = (
        await session.execute(
            select(
                UsageEvent.kind,
                func.count().label("events"),
                func.coalesce(func.sum(UsageEvent.quantity), 0).label("quantity"),
                func.coalesce(func.sum(UsageEvent.prompt_tokens), 0).label("prompt_tokens"),
                func.coalesce(func.sum(UsageEvent.completion_tokens), 0).label("completion_tokens"),
                func.coalesce(func.sum(UsageEvent.cost_micros), 0).label("cost_micros"),
            )
            .where(UsageEvent.tenant_id == tenant_id, UsageEvent.created_at >= start)
            .group_by(UsageEvent.kind)
            .order_by(UsageEvent.kind)
        )
    ).all()
    buckets = [
        UsageBucket(
            kind=row.kind,
            events=int(row.events),
            quantity=int(row.quantity),
            prompt_tokens=int(row.prompt_tokens),
            completion_tokens=int(row.completion_tokens),
            cost_micros=int(row.cost_micros),
        )
        for row in rows
    ]
    tokens = sum(bucket.prompt_tokens + bucket.completion_tokens for bucket in buckets)
    cost = sum(bucket.cost_micros for bucket in buckets)
    return UsageSummary(
        month=start.strftime("%Y-%m"),
        conversations=conversations,
        messages=messages,
        tickets=tickets,
        actions_pending=actions_pending,
        tokens=tokens,
        cost_micros=cost,
        buckets=buckets,
    )


@router.get("/audit", response_model=AuditListResponse)
async def audit_logs(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    action: str | None = None,
    actor_id: str | None = None,
    principal: Principal = Depends(require_role("admin")),
    session: AsyncSession = Depends(get_session),
) -> AuditListResponse:
    filters = [AuditLog.tenant_id == principal.tenant_id]
    if action:
        filters.append(AuditLog.action == action)
    if actor_id:
        filters.append(AuditLog.actor_id == actor_id)
    total = (
        await session.execute(select(func.count()).select_from(AuditLog).where(*filters))
    ).scalar_one()
    rows = (
        (
            await session.execute(
                select(AuditLog)
                .where(*filters)
                .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return AuditListResponse(
        items=[AuditLogOut.model_validate(row) for row in rows],
        total=int(total),
        limit=limit,
        offset=offset,
    )


@router.get("/jobs", response_model=JobListResponse)
async def list_jobs(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    status: str | None = Query(default=None),
    principal: Principal = Depends(require_role("admin")),
    session: AsyncSession = Depends(get_session),
) -> JobListResponse:
    filters = [Job.tenant_id == principal.tenant_id]
    if status:
        filters.append(Job.status == status)
    total = (
        await session.execute(select(func.count()).select_from(Job).where(*filters))
    ).scalar_one()
    rows = (
        (
            await session.execute(
                select(Job)
                .where(*filters)
                .order_by(Job.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return JobListResponse(
        items=[JobOut.model_validate(row) for row in rows],
        total=int(total),
        limit=limit,
        offset=offset,
    )


def _tenant_out(tenant: Tenant) -> TenantSettingsOut:
    return TenantSettingsOut(
        id=str(tenant.id),
        name=tenant.name,
        slug=tenant.slug,
        plan=tenant.plan,
        publishable_key=tenant.publishable_key,
        allowed_origins=list(tenant.allowed_origins or []),
    )


def _normalize_origins(origins: list[str]) -> list[str]:
    normalized: list[str] = []
    for origin in origins:
        origin = origin.strip()
        if not origin:
            continue
        parsed = urlparse(origin)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ApiError(422, "invalid_origin", f"invalid origin: {origin}")
        value = f"{parsed.scheme}://{parsed.netloc}"
        if value not in normalized:
            normalized.append(value)
    return normalized


@router.get("/tenant", response_model=TenantSettingsOut)
async def get_tenant_settings(
    principal: Principal = Depends(require_role("admin")),
    session: AsyncSession = Depends(get_session),
) -> TenantSettingsOut:
    tenant = await session.get(Tenant, principal.tenant_id)
    if tenant is None:
        raise ApiError(404, "not_found", "tenant not found")
    return _tenant_out(tenant)


@router.patch("/tenant", response_model=TenantSettingsOut)
async def update_tenant_settings(
    payload: TenantUpdate,
    request: Request,
    principal: Principal = Depends(require_role("admin")),
    session: AsyncSession = Depends(get_session),
) -> TenantSettingsOut:
    tenant = await session.get(Tenant, principal.tenant_id)
    if tenant is None:
        raise ApiError(404, "not_found", "tenant not found")
    if payload.name is not None:
        tenant.name = payload.name
    if payload.allowed_origins is not None:
        tenant.allowed_origins = _normalize_origins(payload.allowed_origins)
    await record_audit(
        session,
        action="tenant.settings_updated",
        tenant_id=principal.tenant_id,
        actor_id=str(principal.user_id),
        actor_type="user",
        target_type="tenant",
        target_id=str(tenant.id),
        request_id=getattr(request.state, "request_id", None),
        detail={
            "name": tenant.name,
            "allowed_origins": list(tenant.allowed_origins or []),
        },
    )
    await session.commit()
    return _tenant_out(tenant)


@router.post("/tenant/rotate-key", response_model=TenantSettingsOut)
async def rotate_publishable_key(
    request: Request,
    principal: Principal = Depends(require_role("admin")),
    session: AsyncSession = Depends(get_session),
) -> TenantSettingsOut:
    tenant = await session.get(Tenant, principal.tenant_id)
    if tenant is None:
        raise ApiError(404, "not_found", "tenant not found")
    tenant.publishable_key = new_publishable_key()
    await record_audit(
        session,
        action="tenant.publishable_key_rotated",
        tenant_id=principal.tenant_id,
        actor_id=str(principal.user_id),
        actor_type="user",
        target_type="tenant",
        target_id=str(tenant.id),
        request_id=getattr(request.state, "request_id", None),
    )
    await session.commit()
    return _tenant_out(tenant)


def _naive_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(UTC).replace(tzinfo=None)
    return value


@router.post("/orders", response_model=OrderOut, status_code=201)
async def create_order(
    payload: OrderCreate,
    request: Request,
    principal: Principal = Depends(require_role("admin")),
    session: AsyncSession = Depends(get_session),
) -> OrderOut:
    """Create a demo order. In production orders come from the commerce system."""
    existing = await session.scalar(
        select(Order).where(
            Order.tenant_id == principal.tenant_id, Order.order_no == payload.order_no
        )
    )
    if existing is not None:
        raise ApiError(409, "order_exists", "order_no already exists in this tenant")
    purchased_at = _naive_utc(payload.purchased_at) or datetime.now(UTC).replace(tzinfo=None)
    refund_deadline = _naive_utc(payload.refund_deadline)
    if refund_deadline is None:
        refund_deadline = purchased_at + timedelta(days=7)
    order = Order(
        tenant_id=principal.tenant_id,
        order_no=payload.order_no,
        customer_name=payload.customer_name,
        customer_phone=payload.customer_phone,
        status=payload.status,
        amount_cents=payload.amount_cents,
        currency=payload.currency,
        items=payload.items or [],
        purchased_at=purchased_at,
        refund_deadline=refund_deadline,
        meta=payload.meta or {},
    )
    session.add(order)
    await record_audit(
        session,
        action="order.created",
        tenant_id=principal.tenant_id,
        actor_id=str(principal.user_id),
        actor_type="user",
        target_type="order",
        target_id=order.order_no,
        request_id=getattr(request.state, "request_id", None),
        detail={"order_no": order.order_no, "amount_cents": order.amount_cents},
    )
    await session.commit()
    await session.refresh(order)
    return OrderOut.model_validate(order)


@router.get("/orders", response_model=OrderListResponse)
async def list_orders(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(require_role("admin")),
    session: AsyncSession = Depends(get_session),
) -> OrderListResponse:
    base = select(Order).where(Order.tenant_id == principal.tenant_id)
    total = await _count(session, select(func.count()).select_from(base.subquery()))
    rows = (
        (await session.execute(base.order_by(Order.created_at.desc()).limit(limit).offset(offset)))
        .scalars()
        .all()
    )
    return OrderListResponse(items=[OrderOut.model_validate(row) for row in rows], total=total)
