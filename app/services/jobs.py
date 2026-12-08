from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import Database, set_tenant_context
from app.core.metrics import INGESTION_JOBS
from app.models.job import Job

logger = logging.getLogger(__name__)

Handler = Callable[[AsyncSession, dict[str, Any]], Awaitable[dict[str, Any]]]
TERMINAL = {"succeeded", "failed", "dead"}


class JobService:
    """Runs jobs with retry/backoff; ``dead`` status is the dead-letter queue."""

    def __init__(self, db: Database, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.handlers: dict[str, Handler] = {}
        self.producer = None

    def register(self, kind: str, handler: Handler) -> None:
        self.handlers[kind] = handler

    async def enqueue(
        self,
        tenant_id: uuid.UUID,
        kind: str,
        payload: dict[str, Any],
        *,
        max_attempts: int | None = None,
    ) -> Job:
        if kind not in self.handlers:
            raise ValueError(f"no handler registered for job kind {kind}")
        job = Job(
            tenant_id=tenant_id,
            type=kind,
            status="queued",
            payload=payload,
            max_attempts=max_attempts or self.settings.job_max_attempts,
        )
        async with self.db.session() as session:
            session.add(job)
        if self.producer is None:
            logger.warning("no queue producer configured; job %s stays queued", job.id)
            return job
        try:
            await self.producer.enqueue(job.id)
        except Exception as exc:
            async with self.db.session() as session:
                stored = await session.get(Job, job.id)
                if stored is not None:
                    stored.status = "failed"
                    stored.error = f"enqueue failed: {exc}"[:2000]
            raise
        return job

    async def get(self, session: AsyncSession, job_id: uuid.UUID) -> Job | None:
        return await session.get(Job, job_id)

    def _backoff(self, attempt: int) -> float:
        delay = self.settings.job_retry_base_seconds * (2 ** max(0, attempt - 1))
        return min(delay, self.settings.job_retry_max_seconds)

    async def process(self, job_id: uuid.UUID) -> None:
        while True:
            async with self.db.session() as session:
                job = await session.get(Job, job_id)
                if job is None or job.status in TERMINAL:
                    return
                if job.attempts >= job.max_attempts:
                    job.status = "dead"
                    job.finished_at = datetime.now(UTC)
                    INGESTION_JOBS.labels(status="dead").inc()
                    return
                job.status = "running"
                job.attempts += 1
                job.started_at = datetime.now(UTC)
                job.error = None
                await set_tenant_context(session, self.db, job.tenant_id)
                payload = dict(job.payload or {})
                kind = job.type
                attempt = job.attempts
                max_attempts = job.max_attempts

            handler = self.handlers.get(kind)
            if handler is None:
                await self._finalize(job_id, status="failed", error=f"no handler for {kind}")
                return
            try:
                async with self.db.session() as session:
                    result = await handler(session, payload)
                await self._finalize(job_id, status="succeeded", result=result or {})
                INGESTION_JOBS.labels(status="succeeded").inc()
                return
            except Exception as exc:
                logger.warning(
                    "job_attempt_failed",
                    extra={"job_id": str(job_id), "attempt": attempt, "error": str(exc)},
                )
                if attempt >= max_attempts:
                    await self._finalize(job_id, status="dead", error=str(exc)[:2000])
                    INGESTION_JOBS.labels(status="dead").inc()
                    return
                async with self.db.session() as session:
                    stored = await session.get(Job, job_id)
                    if stored is not None:
                        stored.status = "queued"
                        stored.error = str(exc)[:2000]
                INGESTION_JOBS.labels(status="retry").inc()
                await asyncio.sleep(self._backoff(attempt))

    async def _finalize(
        self,
        job_id: uuid.UUID,
        *,
        status: str,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        async with self.db.session() as session:
            job = await session.get(Job, job_id)
            if job is None:
                return
            job.status = status
            job.result = result
            job.error = error
            job.finished_at = datetime.now(UTC)
