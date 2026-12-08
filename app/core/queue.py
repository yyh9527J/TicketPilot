"""Queue producers.

The queue only carries job ids. Retry policy, dead-letter state and handler
execution live in :class:`app.services.jobs.JobService`, which keeps behaviour
identical for the in-memory backend and the Arq/Redis backend.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from typing import Protocol

logger = logging.getLogger(__name__)

Consumer = Callable[[uuid.UUID], Awaitable[None]]


class QueueProducer(Protocol):
    async def enqueue(self, job_id: uuid.UUID) -> None: ...

    async def close(self) -> None: ...


class MemoryProducer:
    """In-process asyncio queue used for development and tests."""

    def __init__(self) -> None:
        self._queue: asyncio.Queue[uuid.UUID] = asyncio.Queue()
        self._consumer: Consumer | None = None
        self._task: asyncio.Task | None = None

    def bind(self, consumer: Consumer) -> None:
        self._consumer = consumer

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="memory-queue")

    async def _run(self) -> None:
        while True:
            job_id = await self._queue.get()
            try:
                if self._consumer is not None:
                    await self._consumer(job_id)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("memory_queue_consumer_failed", extra={"job_id": str(job_id)})
            finally:
                self._queue.task_done()

    async def enqueue(self, job_id: uuid.UUID) -> None:
        await self._queue.put(job_id)

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None


class ArqProducer:
    """Redis-backed producer; jobs are consumed by ``app.workers.ingestion``."""

    def __init__(self, pool) -> None:  # arq.connections.ArqRedis
        self._pool = pool

    @classmethod
    async def create(cls, redis_url: str) -> ArqProducer:
        from arq import create_pool
        from arq.connections import RedisSettings

        pool = await create_pool(RedisSettings.from_dsn(redis_url))
        return cls(pool)

    async def enqueue(self, job_id: uuid.UUID) -> None:
        await self._pool.enqueue_job("process_job", str(job_id), _job_id=str(job_id))

    async def close(self) -> None:
        try:
            await self._pool.aclose()
        except Exception:  # pragma: no cover
            pass
