from __future__ import annotations

import logging
from dataclasses import dataclass, field

from app.core.config import Settings
from app.core.db import Database, build_database
from app.core.queue import ArqProducer, MemoryProducer, QueueProducer
from app.core.ratelimit import RateLimiter
from app.core.redis import RedisCache, build_redis
from app.services.agent import AgentService
from app.services.embedding import Embedder, build_embedder
from app.services.ingestion import IngestionService
from app.services.jobs import JobService
from app.services.llm import LLMClient, build_llm
from app.services.quota import QuotaService
from app.services.retrieval import RetrievalService
from app.services.storage import Storage
from app.services.tools import ToolRegistry

logger = logging.getLogger(__name__)


@dataclass
class Container:
    settings: Settings
    db: Database
    redis: RedisCache | None
    rate_limiter: RateLimiter
    storage: Storage
    embedder: Embedder
    retrieval: RetrievalService
    tools: ToolRegistry
    llm: LLMClient
    quota: QuotaService
    agent: AgentService
    ingestion: IngestionService
    jobs: JobService
    queue: QueueProducer | None
    queue_backend: str
    owns_db: bool = False
    extra: dict = field(default_factory=dict)


async def build_container(
    settings: Settings,
    *,
    db: Database | None = None,
    start_consumer: bool = True,
    with_queue: bool = True,
) -> Container:
    owns_db = db is None
    database = db or build_database(settings)
    redis_cache = await build_redis(settings)
    limiter = RateLimiter(redis_cache)
    storage = Storage(settings)
    embedder = build_embedder(settings)
    retrieval = RetrievalService(database, embedder, settings)
    tools = ToolRegistry(retrieval, settings)
    llm = build_llm(settings)
    quota = QuotaService(settings)
    agent = AgentService(database, llm, retrieval, tools, quota, settings)
    ingestion = IngestionService(database, storage, embedder, retrieval, settings)
    jobs = JobService(database, settings)
    jobs.register("ingest_source", ingestion.process_source)

    queue: QueueProducer | None = None
    queue_backend = settings.effective_queue_backend
    if with_queue:
        if queue_backend == "redis" and settings.redis_url:
            try:
                queue = await ArqProducer.create(settings.redis_url)
            except Exception as exc:  # pragma: no cover - environment dependent
                logger.warning("arq_unavailable_falling_back_to_memory: %s", exc)
                queue_backend = "memory"
        if queue is None:
            queue_backend = "memory"
            memory = MemoryProducer()
            memory.bind(jobs.process)
            if start_consumer:
                await memory.start()
            queue = memory
        jobs.producer = queue
    else:
        queue_backend = "none"

    return Container(
        settings=settings,
        db=database,
        redis=redis_cache,
        rate_limiter=limiter,
        storage=storage,
        embedder=embedder,
        retrieval=retrieval,
        tools=tools,
        llm=llm,
        quota=quota,
        agent=agent,
        ingestion=ingestion,
        jobs=jobs,
        queue=queue,
        queue_backend=queue_backend,
        owns_db=owns_db,
    )


async def shutdown_container(container: Container) -> None:
    if container.queue is not None:
        await container.queue.close()
    if container.redis is not None:
        await container.redis.close()
    if container.owns_db:
        await container.db.dispose()
