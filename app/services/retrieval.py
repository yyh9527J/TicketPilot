from __future__ import annotations

import logging
import math
import uuid
from collections import Counter
from dataclasses import dataclass

from sqlalchemy import or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import Database
from app.models.knowledge import KnowledgeChunk, KnowledgeSource
from app.services.embedding import Embedder
from app.services.text import tokens

logger = logging.getLogger(__name__)

_QUERY_STOP = frozenset(
    {
        "你们",
        "我们",
        "请问",
        "一下",
        "什么",
        "怎么",
        "如何",
        "是否",
        "可以",
        "能否",
        "现在",
        "我的",
        "我要",
        "这个",
        "那个",
        "以及",
        "还有",
        "支持",
        "支付",
        "帮我",
        "麻烦",
    }
)


_SYNONYMS = {
    "快递": ("物流", "顺丰", "京东"),
    "发货": ("发出", "物流"),
    "多久": ("小时", "天", "工作", "作日"),
    "几天": ("天", "工作", "作日"),
    "邮箱": ("邮件",),
    "发票": ("开票",),
    "增值": ("电子", "普通"),
    "专用": ("电子", "普通"),
    "密码": ("重置",),
}


def _query_terms(query: str) -> set[str]:
    """Terms used for the evidence gate; drop punctuation and stop words."""
    terms = {
        term
        for term in tokens(query)
        if len(term) > 1 and term not in _QUERY_STOP and not term.isdigit()
    }
    expanded = set(terms)
    for term, synonyms in _SYNONYMS.items():
        if term in terms:
            expanded.update(synonyms)
    return expanded


def lexical_overlap(query: str, content: str) -> float:
    query_terms = _query_terms(query)
    if not query_terms:
        return 0.0
    return len(query_terms & set(tokens(content))) / len(query_terms)


@dataclass(slots=True)
class Hit:
    chunk_id: uuid.UUID
    source_id: uuid.UUID
    source_title: str
    content: str
    score: float
    vector_score: float = 0.0
    bm25_score: float = 0.0


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def bm25_scores(
    query: list[str], docs: list[list[str]], k1: float = 1.5, b: float = 0.75
) -> list[float]:
    if not docs or not query:
        return [0.0] * len(docs)
    n = len(docs)
    avgdl = sum(len(d) for d in docs) / max(1, n)
    df: Counter[str] = Counter()
    for doc in docs:
        for term in set(doc):
            df[term] += 1
    idf = {term: math.log(1 + (n - freq + 0.5) / (freq + 0.5)) for term, freq in df.items()}
    q_counts = Counter(query)
    scores: list[float] = []
    for doc in docs:
        tf = Counter(doc)
        dl = len(doc)
        score = 0.0
        for term, qty in q_counts.items():
            freq = tf.get(term, 0)
            if not freq:
                continue
            denom = freq + k1 * (1 - b + b * dl / max(1.0, avgdl))
            score += idf.get(term, 0.0) * (freq * (k1 + 1)) / denom * (1 + math.log(qty))
        scores.append(score)
    return scores


class RetrievalService:
    def __init__(self, db: Database, embedder: Embedder, settings: Settings) -> None:
        self.db = db
        self.embedder = embedder
        self.settings = settings

    async def _query_vector(self, query: str) -> list[float] | None:
        try:
            vectors = await self.embedder.embed([query])
            return vectors[0] if vectors else None
        except Exception as exc:  # network failures degrade to lexical retrieval
            logger.warning("embedding_failed: %s", exc)
            return None

    async def search(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        query: str,
        *,
        top_k: int | None = None,
        source_ids: list[uuid.UUID] | None = None,
    ) -> list[Hit]:
        top_k = top_k or self.settings.retrieval_top_k
        limit = self.settings.retrieval_candidate_limit
        query = (query or "").strip()
        if not query:
            return []
        vector = await self._query_vector(query)
        rows = await self._fetch_candidates(session, tenant_id, query, vector, limit, source_ids)
        if not rows:
            return []

        minimum = self.settings.retrieval_min_overlap
        if minimum > 0:
            matched = [row for row in rows if lexical_overlap(query, row["content"]) >= minimum]
            if not matched:
                return []
            rows = matched

        docs = [tokens(row["content"]) for row in rows]
        lexical = bm25_scores(tokens(query), docs, k1=self.settings.bm25_k1, b=self.settings.bm25_b)
        vector_scores = [
            _cosine(vector, row["embedding"]) if vector and row["embedding"] else 0.0
            for row in rows
        ]

        lexical_order = sorted(range(len(rows)), key=lambda i: lexical[i], reverse=True)
        vector_order = sorted(range(len(rows)), key=lambda i: vector_scores[i], reverse=True)

        rrf_k = self.settings.rrf_k
        fused: list[float] = [0.0] * len(rows)
        weights = (1.0, self.settings.retrieval_vector_weight)
        for ranking, weight in zip((lexical_order, vector_order), weights, strict=True):
            for rank, index in enumerate(ranking):
                fused[index] += weight / (rrf_k + rank + 1)

        order = sorted(range(len(rows)), key=lambda i: fused[i], reverse=True)[:top_k]
        hits: list[Hit] = []
        for index in order:
            if fused[index] <= 0:
                continue
            row = rows[index]
            hits.append(
                Hit(
                    chunk_id=row["id"],
                    source_id=row["source_id"],
                    source_title=row["source_title"],
                    content=row["content"],
                    score=round(fused[index], 6),
                    vector_score=round(vector_scores[index], 4),
                    bm25_score=round(lexical[index], 4),
                )
            )
        return hits

    async def _fetch_candidates(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        query: str,
        vector: list[float] | None,
        limit: int,
        source_ids: list[uuid.UUID] | None,
    ) -> list[dict]:
        """Candidate pool = vector top-N ∪ lexical top-N, then dedupe by chunk id.

        The old code only took the vector top-N and filtered that small pool by
        lexical overlap, so long-tail keyword hits never had a chance to rank.
        """
        merged: dict[uuid.UUID, dict] = {}
        if self.db.is_postgres and vector is not None:
            for row in await self._vector_candidates(session, tenant_id, vector, limit, source_ids):
                merged[row["id"]] = row

        terms = [term for term in _query_terms(query) if len(term) > 1]
        if terms:
            for row in await self._lexical_candidates(
                session, tenant_id, sorted(terms)[:12], limit, source_ids
            ):
                merged.setdefault(row["id"], row)
        return list(merged.values())

    @staticmethod
    def _like_pattern(term: str) -> str:
        escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        return f"%{escaped}%"

    async def _lexical_candidates(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        terms: list[str],
        limit: int,
        source_ids: list[uuid.UUID] | None,
    ) -> list[dict]:
        stmt = (
            select(KnowledgeChunk, KnowledgeSource.title)
            .join(KnowledgeSource, KnowledgeSource.id == KnowledgeChunk.source_id)
            .where(
                KnowledgeChunk.tenant_id == tenant_id,
                KnowledgeSource.status == "ready",
                or_(
                    *[
                        KnowledgeChunk.content.ilike(self._like_pattern(term), escape="\\")
                        for term in terms
                    ]
                ),
            )
            .limit(limit)
        )
        if source_ids:
            stmt = stmt.where(KnowledgeChunk.source_id.in_(source_ids))
        result = await session.execute(stmt)
        return [
            {
                "id": chunk.id,
                "source_id": chunk.source_id,
                "source_title": title,
                "content": chunk.content,
                "embedding": list(chunk.embedding) if chunk.embedding else None,
            }
            for chunk, title in result.all()
        ]

    async def _vector_candidates(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        vector: list[float],
        limit: int,
        source_ids: list[uuid.UUID] | None,
    ) -> list[dict]:
        vector_literal = "[" + ",".join(f"{v:.6f}" for v in vector) + "]"
        source_clause = ""
        params: dict = {"tid": tenant_id, "lim": limit, "vec": vector_literal}
        if source_ids:
            source_clause = " AND c.source_id = ANY(:source_ids)"
            params["source_ids"] = source_ids
        stmt = text(
            f"""
            SELECT c.id, c.source_id, c.content, s.title AS source_title, c.embedding
            FROM knowledge_chunks c
            JOIN knowledge_sources s ON s.id = c.source_id
            WHERE c.tenant_id = :tid AND s.status = 'ready'
              AND c.embedding IS NOT NULL {source_clause}
            ORDER BY c.embedding <=> CAST(:vec AS vector)
            LIMIT :lim
            """
        )
        result = await session.execute(stmt, params)
        return [
            {
                "id": row.id,
                "source_id": row.source_id,
                "source_title": row.source_title,
                "content": row.content,
                "embedding": list(row.embedding) if row.embedding is not None else None,
            }
            for row in result
        ]
