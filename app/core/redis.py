from __future__ import annotations

import logging
from typing import Any

from app.core.config import Settings

logger = logging.getLogger(__name__)


class RedisCache:
    """Thin async Redis wrapper. ``client`` is ``None`` when unavailable."""

    def __init__(self, url: str) -> None:
        self.url = url
        self.client: Any | None = None

    async def connect(self, seconds: float = 2.0) -> bool:
        if not self.url:
            return False
        try:
            import redis.asyncio as aioredis

            client = aioredis.from_url(
                self.url, encoding="utf-8", decode_responses=True, socket_connect_timeout=seconds
            )
            await client.ping()
            self.client = client
            return True
        except Exception as exc:  # pragma: no cover - depends on environment
            logger.warning("redis_unavailable: %s", exc)
            self.client = None
            return False

    async def close(self) -> None:
        if self.client is not None:
            try:
                await self.client.aclose()
            except Exception:  # pragma: no cover
                pass
            self.client = None


async def build_redis(settings: Settings) -> RedisCache | None:
    if not settings.redis_url:
        return None
    cache = RedisCache(settings.redis_url)
    await cache.connect()
    return cache
