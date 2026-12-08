from __future__ import annotations

import time
import uuid

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    Principal,
    get_container,
    get_session,
    require_role,
)
from app.core.errors import ApiError
from app.models.job import Job
from app.models.knowledge import KnowledgeChunk, KnowledgeSource
from app.schemas.common import OkResponse
from app.schemas.knowledge import (
    SearchHit,
    SearchRequest,
    SearchResponse,
    SourceCreated,
    SourceOut,
    TextSourceCreate,
)
from app.services.audit import record_audit
from app.services.container import Container

router = APIRouter(prefix="/knowledge", tags=["knowledge"])

MAX_SOURCE_CONTENT = 2_000_000


async def _get_source(
    session: AsyncSession, tenant_id: uuid.UUID, source_id: uuid.UUID
) -> KnowledgeSource:
    source = await session.get(KnowledgeSource, source_id)
    if source is None or source.tenant_id != tenant_id:
        raise ApiError(404, "not_found", "knowledge source not found")
    return source


async def _schedule(container: Container, tenant_id: uuid.UUID, source_id: uuid.UUID) -> Job:
    return await container.jobs.enqueue(tenant_id, "ingest_source", {"source_id": str(source_id)})


@router.get("/sources")
async def list_sources(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    status: str | None = None,
    type: str | None = None,
    q: str | None = None,
    principal: Principal = Depends(require_role("viewer")),
    session: AsyncSession = Depends(get_session),
) -> dict:
    filters = [KnowledgeSource.tenant_id == principal.tenant_id]
    if status:
        filters.append(KnowledgeSource.status == status)
    if type:
        filters.append(KnowledgeSource.type == type)
    if q:
        filters.append(KnowledgeSource.title.ilike(f"%{q}%"))
    total = (
        await session.execute(select(func.count()).select_from(KnowledgeSource).where(*filters))
    ).scalar_one()
    rows = (
        (
            await session.execute(
                select(KnowledgeSource)
                .where(*filters)
                .order_by(KnowledgeSource.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return {
        "items": [SourceOut.model_validate(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/sources/{source_id}", response_model=SourceOut)
async def get_source(
    source_id: uuid.UUID,
    principal: Principal = Depends(require_role("viewer")),
    session: AsyncSession = Depends(get_session),
) -> SourceOut:
    source = await _get_source(session, principal.tenant_id, source_id)
    return SourceOut.model_validate(source)


@router.get("/sources/{source_id}/chunks")
async def list_chunks(
    source_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(require_role("viewer")),
    session: AsyncSession = Depends(get_session),
) -> dict:
    source = await _get_source(session, principal.tenant_id, source_id)
    total = (
        await session.execute(
            select(func.count())
            .select_from(KnowledgeChunk)
            .where(KnowledgeChunk.source_id == source.id)
        )
    ).scalar_one()
    rows = (
        (
            await session.execute(
                select(KnowledgeChunk)
                .where(KnowledgeChunk.source_id == source.id)
                .order_by(KnowledgeChunk.created_at.asc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return {
        "items": [
            {
                "id": str(chunk.id),
                "content": chunk.content,
                "token_count": chunk.token_count,
                "meta": chunk.meta,
            }
            for chunk in rows
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.post("/sources", response_model=SourceCreated, status_code=201)
async def create_text_source(
    payload: TextSourceCreate,
    request: Request,
    principal: Principal = Depends(require_role("agent")),
    session: AsyncSession = Depends(get_session),
    container: Container = Depends(get_container),
) -> SourceCreated:
    if payload.type in {"text", "faq"}:
        if not payload.content or not payload.content.strip():
            raise ApiError(422, "content_required", "content is required for text/faq sources")
        if len(payload.content) > MAX_SOURCE_CONTENT:
            raise ApiError(413, "content_too_large", "source content is too large")
        source = await container.ingestion.create_text_source(
            session,
            principal.tenant_id,
            payload.type,
            payload.title,
            payload.content,
        )
    else:
        if not payload.uri:
            raise ApiError(422, "uri_required", "uri is required for url sources")
        try:
            source = await container.ingestion.create_url_source(
                session, principal.tenant_id, payload.title, payload.uri
            )
        except ValueError as exc:
            raise ApiError(422, "invalid_url", str(exc)) from None
    await record_audit(
        session,
        action="knowledge.source_created",
        tenant_id=principal.tenant_id,
        actor_id=str(principal.user_id),
        actor_type="user",
        target_type="knowledge_source",
        target_id=str(source.id),
        request_id=getattr(request.state, "request_id", None),
        detail={"type": source.type, "title": source.title},
    )
    output = SourceOut.model_validate(source)
    await session.commit()
    job = await _schedule(container, principal.tenant_id, source.id)
    return SourceCreated(source=output, job_id=job.id)


@router.post("/sources/upload", response_model=SourceCreated, status_code=201)
async def upload_source(
    request: Request,
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    principal: Principal = Depends(require_role("agent")),
    session: AsyncSession = Depends(get_session),
    container: Container = Depends(get_container),
) -> SourceCreated:
    filename = file.filename or "document.pdf"
    if not filename.lower().endswith(".pdf"):
        raise ApiError(422, "unsupported_file", "only PDF uploads are supported")
    content_type = (file.content_type or "").split(";", 1)[0].strip().lower()
    if content_type and content_type not in {
        "application/pdf",
        "application/x-pdf",
        "application/octet-stream",
    }:
        raise ApiError(422, "unsupported_file", "only PDF uploads are supported")
    limit = container.settings.max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise ApiError(413, "file_too_large", f"file exceeds {container.settings.max_upload_mb} MB")
    if not data.startswith(b"%PDF"):
        raise ApiError(422, "invalid_pdf", "uploaded file is not a valid PDF")
    source = await container.ingestion.create_pdf_source(
        session,
        principal.tenant_id,
        title or filename.rsplit(".pdf", 1)[0],
        filename,
        data,
    )
    await record_audit(
        session,
        action="knowledge.source_created",
        tenant_id=principal.tenant_id,
        actor_id=str(principal.user_id),
        actor_type="user",
        target_type="knowledge_source",
        target_id=str(source.id),
        request_id=getattr(request.state, "request_id", None),
        detail={"type": "pdf", "filename": filename, "size": len(data)},
    )
    output = SourceOut.model_validate(source)
    await session.commit()
    job = await _schedule(container, principal.tenant_id, source.id)
    return SourceCreated(source=output, job_id=job.id)


@router.post("/sources/{source_id}/reprocess", response_model=SourceCreated)
async def reprocess_source(
    source_id: uuid.UUID,
    request: Request,
    principal: Principal = Depends(require_role("agent")),
    session: AsyncSession = Depends(get_session),
    container: Container = Depends(get_container),
) -> SourceCreated:
    source = await _get_source(session, principal.tenant_id, source_id)
    source.status = "pending"
    source.error = None
    await record_audit(
        session,
        action="knowledge.source_reprocess_requested",
        tenant_id=principal.tenant_id,
        actor_id=str(principal.user_id),
        actor_type="user",
        target_type="knowledge_source",
        target_id=str(source.id),
        request_id=getattr(request.state, "request_id", None),
    )
    output = SourceOut.model_validate(source)
    await session.commit()
    job = await _schedule(container, principal.tenant_id, source.id)
    return SourceCreated(source=output, job_id=job.id)


@router.delete("/sources/{source_id}", response_model=OkResponse)
async def delete_source(
    source_id: uuid.UUID,
    request: Request,
    principal: Principal = Depends(require_role("agent")),
    session: AsyncSession = Depends(get_session),
    container: Container = Depends(get_container),
) -> OkResponse:
    source = await _get_source(session, principal.tenant_id, source_id)
    uri = source.uri
    await session.delete(source)
    await record_audit(
        session,
        action="knowledge.source_deleted",
        tenant_id=principal.tenant_id,
        actor_id=str(principal.user_id),
        actor_type="user",
        target_type="knowledge_source",
        target_id=str(source_id),
        request_id=getattr(request.state, "request_id", None),
        detail={"title": source.title},
    )
    await session.commit()
    if uri and uri.startswith("local:"):
        try:
            await container.storage.delete(uri)
        except Exception:
            pass
    return OkResponse()


@router.post("/search", response_model=SearchResponse)
async def search(
    payload: SearchRequest,
    principal: Principal = Depends(require_role("viewer")),
    session: AsyncSession = Depends(get_session),
    container: Container = Depends(get_container),
) -> SearchResponse:
    started = time.perf_counter()
    hits = await container.retrieval.search(
        session, principal.tenant_id, payload.query, top_k=payload.top_k
    )
    elapsed = (time.perf_counter() - started) * 1000
    corpus_size = (
        await session.execute(
            select(func.count())
            .select_from(KnowledgeChunk)
            .where(KnowledgeChunk.tenant_id == principal.tenant_id)
        )
    ).scalar_one()
    return SearchResponse(
        query=payload.query,
        results=[
            SearchHit(
                chunk_id=hit.chunk_id,
                source_id=hit.source_id,
                source_title=hit.source_title,
                content=hit.content,
                score=hit.score,
                bm25_score=hit.bm25_score,
                vector_score=hit.vector_score,
                rank=index + 1,
            )
            for index, hit in enumerate(hits)
        ],
        timings_ms={"retrieval": round(elapsed, 2)},
        corpus_size=corpus_size,
    )


@router.get("/jobs/{job_id}")
async def job_status(
    job_id: uuid.UUID,
    principal: Principal = Depends(require_role("viewer")),
    session: AsyncSession = Depends(get_session),
) -> dict:
    job = await session.get(Job, job_id)
    if job is None or job.tenant_id != principal.tenant_id:
        raise ApiError(404, "not_found", "job not found")
    return {
        "id": str(job.id),
        "type": job.type,
        "status": job.status,
        "attempts": job.attempts,
        "max_attempts": job.max_attempts,
        "error": job.error,
        "result": job.result,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }
