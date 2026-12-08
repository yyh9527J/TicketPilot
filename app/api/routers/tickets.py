from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    Principal,
    get_session,
    require_role,
)
from app.core.errors import ApiError
from app.models.conversation import Conversation
from app.models.ticket import Ticket
from app.schemas.ticket import TicketCreate, TicketListResponse, TicketOut, TicketUpdate
from app.services.audit import record_audit

router = APIRouter(prefix="/tickets", tags=["tickets"])


async def _get_ticket(session: AsyncSession, tenant_id: uuid.UUID, ticket_id: uuid.UUID) -> Ticket:
    ticket = await session.get(Ticket, ticket_id)
    if ticket is None or ticket.tenant_id != tenant_id:
        raise ApiError(404, "not_found", "ticket not found")
    return ticket


@router.get("", response_model=TicketListResponse)
async def list_tickets(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    status: str | None = None,
    priority: str | None = None,
    assignee_id: uuid.UUID | None = None,
    principal: Principal = Depends(require_role("viewer")),
    session: AsyncSession = Depends(get_session),
) -> TicketListResponse:
    filters = [Ticket.tenant_id == principal.tenant_id]
    if status:
        filters.append(Ticket.status == status)
    if priority:
        filters.append(Ticket.priority == priority)
    if assignee_id:
        filters.append(Ticket.assignee_id == assignee_id)
    total = (
        await session.execute(select(func.count()).select_from(Ticket).where(*filters))
    ).scalar_one()
    rows = (
        (
            await session.execute(
                select(Ticket)
                .where(*filters)
                .order_by(Ticket.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return TicketListResponse(
        items=[TicketOut.model_validate(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=TicketOut, status_code=201)
async def create_ticket(
    payload: TicketCreate,
    request: Request,
    principal: Principal = Depends(require_role("agent")),
    session: AsyncSession = Depends(get_session),
) -> TicketOut:
    if payload.conversation_id is not None:
        conversation = await session.get(Conversation, payload.conversation_id)
        if conversation is None or conversation.tenant_id != principal.tenant_id:
            raise ApiError(404, "not_found", "conversation not found")
    ticket = Ticket(
        tenant_id=principal.tenant_id,
        conversation_id=payload.conversation_id,
        title=payload.title,
        description=payload.description,
        priority=payload.priority,
        status="open",
        assignee_id=payload.assignee_id,
    )
    session.add(ticket)
    await session.flush()
    await record_audit(
        session,
        action="ticket.created",
        tenant_id=principal.tenant_id,
        actor_id=str(principal.user_id),
        actor_type="user",
        target_type="ticket",
        target_id=str(ticket.id),
        request_id=getattr(request.state, "request_id", None),
        detail={"priority": ticket.priority},
    )
    await session.commit()
    return TicketOut.model_validate(ticket)


@router.get("/{ticket_id}", response_model=TicketOut)
async def get_ticket(
    ticket_id: uuid.UUID,
    principal: Principal = Depends(require_role("viewer")),
    session: AsyncSession = Depends(get_session),
) -> TicketOut:
    ticket = await _get_ticket(session, principal.tenant_id, ticket_id)
    return TicketOut.model_validate(ticket)


@router.patch("/{ticket_id}", response_model=TicketOut)
async def update_ticket(
    ticket_id: uuid.UUID,
    payload: TicketUpdate,
    request: Request,
    principal: Principal = Depends(require_role("agent")),
    session: AsyncSession = Depends(get_session),
) -> TicketOut:
    ticket = await _get_ticket(session, principal.tenant_id, ticket_id)
    updates = payload.model_dump(exclude_unset=True)
    for key, value in updates.items():
        setattr(ticket, key, value)
    await record_audit(
        session,
        action="ticket.updated",
        tenant_id=principal.tenant_id,
        actor_id=str(principal.user_id),
        actor_type="user",
        target_type="ticket",
        target_id=str(ticket.id),
        request_id=getattr(request.state, "request_id", None),
        detail={"fields": sorted(updates.keys())},
    )
    await session.commit()
    return TicketOut.model_validate(ticket)
