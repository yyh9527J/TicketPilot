"""Arq worker entrypoint: ``arq app.workers.ingestion.WorkerSettings``."""

from __future__ import annotations

import logging
import uuid

from arq.connections import RedisSettings

from app.core.config import get_settings
from app.core.db import build_database
from app.services.container import build_container, shutdown_container

logger = logging.getLogger(__name__)
_settings = get_settings()
_database = build_database(_settings)


async def process_job(ctx: dict, job_id: str) -> None:
    container = ctx["container"]
    await container.jobs.process(uuid.UUID(job_id))


async def startup(ctx: dict) -> None:
    container = await build_container(_settings, db=_database, with_queue=False)
    ctx["container"] = container
    logger.info("ingestion_worker_started")


async def shutdown(ctx: dict) -> None:
    await shutdown_container(ctx["container"])


class WorkerSettings:
    functions = [process_job]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(_settings.redis_url or "redis://localhost:6379/0")
    max_jobs = 10
    job_timeout = 300
    keep_result = 3600
