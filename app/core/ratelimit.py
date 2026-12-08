"""Token-bucket-ish rate limiting with Redis and in-memory backends."""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict, deque

import structlog

from app.core.redis import RedisCache

logger = structlog.get_logger(__name__)


class RateLimiter:
    def __init__(self, redis: RedisCache | None = None) -> None:
        self.redis = redis
        self._memory: dict[str, deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    async def hit(
        self,
        key: str,
        limit: int,
        window_seconds: int = 60,
        *,
        fail_closed: bool = False,
    ) -> tuple[bool, int]:
        """Return ``(allowed, retry_after_seconds)``.

        ``fail_closed`` is for security-sensitive callers (sign-in, register):
        if Redis dies, deny instead of silently allowing an unlimited burst.
        Other callers fall back to the process-local bucket so a backend
        outage degrades across workers without taking the API down.
        """
        if limit <= 0:
            return True, 0
        if self.redis and self.redis.client is not None:
            try:
                return await self._hit_redis(key, limit, window_seconds)
            except Exception:
                logger.warning("rate_limiter_backend_failed", exc_info=True)
                if fail_closed:
                    return False, window_seconds
                return await self._hit_memory(key, limit, window_seconds)
        return await self._hit_memory(key, limit, window_seconds)

    async def _hit_redis(self, key: str, limit: int, window: int) -> tuple[bool, int]:
        assert self.redis and self.redis.client is not None
        redis_key = f"rl:{key}:{int(time.time()) // window}"
        pipe = self.redis.client.pipeline()
        pipe.incr(redis_key)
        pipe.expire(redis_key, window + 1)
        count, _ = await pipe.execute()
        if int(count) > limit:
            retry_after = window - (int(time.time()) % window)
            return False, max(1, retry_after)
        return True, 0

    async def _hit_memory(self, key: str, limit: int, window: int) -> tuple[bool, int]:
        now = time.monotonic()
        async with self._lock:
            bucket = self._memory[key]
            cutoff = now - window
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                retry_after = max(1, int(window - (now - bucket[0])) + 1)
                return False, retry_after
            bucket.append(now)
            return True, 0

    def reset(self) -> None:
        self._memory.clear()
