from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel

SourceType = Literal["pdf", "url", "text", "faq"]
SourceStatus = Literal["pending", "processing", "ready", "failed"]


class TextSourceCreate(BaseModel):
    """Create a knowledge source without a file upload."""

    type: Literal["text", "faq", "url"]
    title: str = Field(min_length=1, max_length=300)
    content: str | None = Field(default=None, description="Required for text/faq")
    uri: str | None = Field(default=None, description="Required for url")


class SourceOut(ORMModel):
    id: uuid.UUID
    type: str
    title: str
    uri: str | None
    status: str
    error: str | None
    meta: dict[str, Any]
    created_at: datetime
    updated_at: datetime | None = None


class SourceCreated(BaseModel):
    source: SourceOut
    job_id: uuid.UUID


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=20)


class SearchHit(BaseModel):
    chunk_id: uuid.UUID
    source_id: uuid.UUID
    source_title: str
    content: str
    score: float
    bm25_score: float = 0.0
    vector_score: float = 0.0
    rank: int


class SearchResponse(BaseModel):
    query: str
    results: list[SearchHit]
    timings_ms: dict[str, float]
    corpus_size: int
