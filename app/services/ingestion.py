from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
import uuid
from pathlib import Path
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from pypdf import PdfReader
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.knowledge import KnowledgeChunk, KnowledgeSource
from app.services.embedding import Embedder
from app.services.retrieval import RetrievalService
from app.services.storage import Storage
from app.services.text import chunk_text, estimate_tokens, normalize_text

logger = logging.getLogger(__name__)

MAX_EXTRACTED_CHARS = 2_000_000
MAX_FETCH_BYTES = 5_000_000
MAX_PDF_PAGES = 300
MAX_REDIRECTS = 3
REDIRECT_STATUSES = {301, 302, 303, 307, 308}


def _blocked_ip(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_reserved
        or address.is_multicast
        or address.is_unspecified
    )


def _blocked_host(host: str) -> bool:
    if not host:
        return True
    lowered = host.lower().rstrip(".")
    if lowered in {"localhost", "localhost.localdomain"} or lowered.endswith(".local"):
        return True
    try:
        return _blocked_ip(ipaddress.ip_address(lowered))
    except ValueError:
        return False


async def _resolve_public_host(host: str) -> None:
    """Reject a hostname if *any* A/AAAA record points at a non-public IP.

    Checking only the literal hostname misses ``internal.example.com`` and
    ``169.254.169.254``-style metadata endpoints reached through DNS.
    """
    if _blocked_host(host):
        raise ValueError("URL host is not allowed")
    try:
        infos = await asyncio.to_thread(socket.getaddrinfo, host, None, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError("URL host cannot be resolved") from exc
    addresses = {info[4][0] for info in infos}
    if not addresses:
        raise ValueError("URL host cannot be resolved")
    for raw in addresses:
        if _blocked_ip(ipaddress.ip_address(raw)):
            raise ValueError("URL host resolves to a non-public address")


async def _validate_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("only http(s) URLs are supported")
    if parsed.username or parsed.password:
        raise ValueError("credentials in URL are not allowed")
    await _resolve_public_host(parsed.hostname or "")
    return url


async def _fetch_url(url: str) -> str:
    """Fetch a URL with SSRF and response-size protections.

    Redirects are followed manually so every hop is re-validated; automatic
    redirects could reach an internal address after the first public check.
    """
    current = await _validate_url(url)
    headers = {"User-Agent": "TicketPilotBot/1.0"}
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=False) as client:
        for _ in range(MAX_REDIRECTS + 1):
            async with client.stream("GET", current, headers=headers) as response:
                if response.status_code in REDIRECT_STATUSES:
                    location = response.headers.get("location")
                    if not location:
                        raise ValueError("redirect without location")
                    current = await _validate_url(str(response.url.join(location)))
                    continue
                response.raise_for_status()
                content_type = response.headers.get("content-type", "")
                declared = response.headers.get("content-length")
                if declared and int(declared) > MAX_FETCH_BYTES:
                    raise ValueError("response is too large")
                chunks: list[bytes] = []
                size = 0
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_FETCH_BYTES:
                        raise ValueError("response is too large")
                    chunks.append(chunk)
                body = b"".join(chunks)
                if "html" in content_type:
                    soup = BeautifulSoup(
                        body.decode(response.encoding or "utf-8", "replace"), "lxml"
                    )
                    for tag in soup(["script", "style", "noscript", "svg"]):
                        tag.decompose()
                    return soup.get_text("\n")
                return body.decode(response.encoding or "utf-8", "replace")
    raise ValueError("too many redirects")


def _extract_pdf(data: bytes) -> tuple[str, int]:
    import io

    reader = PdfReader(io.BytesIO(data))
    pages: list[str] = []
    total_chars = 0
    for index, page in enumerate(reader.pages):
        if index >= MAX_PDF_PAGES:
            raise ValueError(f"pdf has more than {MAX_PDF_PAGES} pages")
        text = page.extract_text() or ""
        total_chars += len(text)
        if total_chars > MAX_EXTRACTED_CHARS:
            raise ValueError("pdf text is too large")
        pages.append(text)
    return "\n\n".join(pages), len(reader.pages)


def _blocked_host(host: str) -> bool:
    if not host:
        return True
    lowered = host.lower()
    if lowered in {"localhost", "localhost.localdomain"} or lowered.endswith(".local"):
        return True
    try:
        address = ipaddress.ip_address(lowered)
        return (
            address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_reserved
        )
    except ValueError:
        return False


class IngestionService:
    def __init__(
        self,
        db,
        storage: Storage,
        embedder: Embedder,
        retrieval: RetrievalService,
        settings: Settings,
    ) -> None:
        self.db = db
        self.storage = storage
        self.embedder = embedder
        self.retrieval = retrieval
        self.settings = settings

    async def create_pdf_source(
        self, session: AsyncSession, tenant_id: uuid.UUID, title: str, filename: str, data: bytes
    ) -> KnowledgeSource:
        uri = await self.storage.save(data, filename)
        source = KnowledgeSource(
            tenant_id=tenant_id,
            type="pdf",
            title=title or Path(filename).name,
            uri=uri,
            status="pending",
            meta={"filename": filename, "size": len(data)},
        )
        session.add(source)
        await session.flush()
        return source

    async def create_text_source(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        source_type: str,
        title: str,
        content: str,
    ) -> KnowledgeSource:
        source = KnowledgeSource(
            tenant_id=tenant_id,
            type=source_type,
            title=title,
            status="pending",
            meta={"content": content},
        )
        session.add(source)
        await session.flush()
        return source

    async def create_url_source(
        self, session: AsyncSession, tenant_id: uuid.UUID, title: str, url: str
    ) -> KnowledgeSource:
        await _validate_url(url)
        source = KnowledgeSource(
            tenant_id=tenant_id,
            type="url",
            title=title or url,
            uri=url,
            status="pending",
            meta={"url": url},
        )
        session.add(source)
        await session.flush()
        return source

    async def process_source(self, session: AsyncSession, payload: dict) -> dict:
        source_id = uuid.UUID(str(payload["source_id"]))
        source = await session.get(KnowledgeSource, source_id)
        if source is None:
            raise ValueError(f"source {source_id} not found")
        source.status = "processing"
        source.error = None
        await session.commit()

        try:
            text = await self._extract(source)
            text = normalize_text(text)
            if len(text) > MAX_EXTRACTED_CHARS:
                text = text[:MAX_EXTRACTED_CHARS]
            if not text:
                raise ValueError("no text could be extracted")
            chunks = chunk_text(
                text,
                target_tokens=self.settings.chunk_target_tokens,
                overlap_tokens=self.settings.chunk_overlap_tokens,
            )
            if not chunks:
                raise ValueError("document produced no chunks")
            vectors = await self._embed_chunks(chunks)
            expected_dim = self.settings.embedding_dim
            if any(len(vector) != expected_dim for vector in vectors):
                raise ValueError(
                    f"embedding dimension mismatch: expected {expected_dim}, "
                    f"got {[len(vector) for vector in vectors if len(vector) != expected_dim][:3]}"
                )
            await session.execute(
                delete(KnowledgeChunk).where(KnowledgeChunk.source_id == source.id)
            )
            for index, (content, vector) in enumerate(zip(chunks, vectors, strict=False)):
                session.add(
                    KnowledgeChunk(
                        tenant_id=source.tenant_id,
                        source_id=source.id,
                        chunk_index=index,
                        content=content,
                        token_count=estimate_tokens(content),
                        embedding=vector,
                        meta={"index": index},
                    )
                )
            source.status = "ready"
            source.meta = {**(source.meta or {}), "chunk_count": len(chunks), "chars": len(text)}
            source.error = None
        except Exception as exc:
            source.status = "failed"
            source.error = str(exc)[:2000]
            raise
        await session.flush()
        return {"source_id": str(source.id), "chunks": len(chunks)}

    async def _embed_chunks(self, chunks: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        batch = 32
        for start in range(0, len(chunks), batch):
            vectors.extend(await self.embedder.embed(chunks[start : start + batch]))
        if len(vectors) != len(chunks):
            raise ValueError("embedding count mismatch")
        return vectors

    async def _extract(self, source: KnowledgeSource) -> str:
        if source.type in {"text", "faq"}:
            return str((source.meta or {}).get("content", ""))
        if source.type == "pdf":
            if not source.uri:
                raise ValueError("pdf source has no file")
            data = await self.storage.read(source.uri)
            text, pages = await asyncio.to_thread(_extract_pdf, data)
            source.meta = {**(source.meta or {}), "pages": pages}
            return text
        if source.type == "url":
            url = str((source.meta or {}).get("url") or source.uri or "")
            return await _fetch_url(url)
        raise ValueError(f"unsupported source type {source.type}")
