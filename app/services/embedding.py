from __future__ import annotations

import hashlib
import logging
import math
from collections import Counter
from typing import Protocol

import httpx

from app.core.config import Settings
from app.services.text import tokens

logger = logging.getLogger(__name__)


class Embedder(Protocol):
    dim: int

    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class HashingEmbedder:
    """Deterministic offline embedder (feature hashing over lexical tokens).

    It is *not* semantic: good enough for local demos and tests, and the
    provider can be switched to a real embedding API via configuration.
    """

    def __init__(self, dim: int = 1024) -> None:
        self.dim = dim

    def _embed_one(self, text: str) -> list[float]:
        vector = [0.0] * self.dim
        counts = Counter(tokens(text))
        for token, count in counts.items():
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % self.dim
            sign = 1.0 if digest[4] & 1 else -1.0
            vector[index] += sign * (1.0 + math.log(count))
        norm = math.sqrt(sum(v * v for v in vector))
        if norm == 0:
            return vector
        return [v / norm for v in vector]

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]


class OpenAIEmbedder:
    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        dim: int,
        timeout: float = 30.0,
        send_dimensions: bool = False,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.dim = dim
        self.timeout = timeout
        self.send_dimensions = send_dimensions

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        payload: dict[str, object] = {"model": self.model, "input": texts}
        if self.send_dimensions:
            payload["dimensions"] = self.dim
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/embeddings",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json=payload,
            )
            response.raise_for_status()
            data = response.json()
        vectors = [item["embedding"] for item in data["data"]]
        cleaned: list[list[float]] = []
        for vector in vectors:
            if len(vector) != self.dim:
                raise ValueError(f"embedding dimension mismatch: {len(vector)} != {self.dim}")
            cleaned.append([float(v) for v in vector])
        return cleaned


def build_embedder(settings: Settings) -> Embedder:
    if settings.embedding_provider == "openai" and settings.embedding_api_key:
        return OpenAIEmbedder(
            api_key=settings.embedding_api_key,
            base_url=settings.embedding_base_url,
            model=settings.embedding_model,
            dim=settings.embedding_dim,
            send_dimensions=settings.embedding_send_dimensions,
        )
    if settings.embedding_provider == "openai" and not settings.embedding_api_key:
        logger.warning("embedding_api_key missing; falling back to hashing embedder")
    return HashingEmbedder(dim=settings.embedding_dim)
