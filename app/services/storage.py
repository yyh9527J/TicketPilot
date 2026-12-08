from __future__ import annotations

import asyncio
import re
import uuid
from pathlib import Path

from app.core.config import Settings

_SAFE = re.compile(r"[^a-zA-Z0-9_.-]+")


class LocalStorage:
    """Local filesystem storage; URIs look like ``local:uploads/<uuid>.pdf``."""

    scheme = "local"

    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, uri: str) -> Path:
        if not uri.startswith("local:"):
            raise ValueError(f"unsupported uri: {uri}")
        relative = uri.split(":", 1)[1]
        path = (self.root / relative).resolve()
        if self.root.resolve() not in path.parents and path != self.root.resolve():
            raise ValueError("path traversal detected")
        return path

    async def save(self, data: bytes, filename: str) -> str:
        suffix = Path(filename).suffix.lower()[:10]
        safe_stem = _SAFE.sub("_", Path(filename).stem)[:40] or "file"
        name = f"{uuid.uuid4().hex}_{safe_stem}{suffix}"
        relative = f"uploads/{name}"
        target = self.root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(target.write_bytes, data)
        return f"local:{relative}"

    async def read(self, uri: str) -> bytes:
        return await asyncio.to_thread(self._path(uri).read_bytes)

    async def delete(self, uri: str) -> None:
        path = self._path(uri)
        if path.exists():
            await asyncio.to_thread(path.unlink)


class Storage:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.backend = LocalStorage(Path(settings.upload_dir))

    async def save(self, data: bytes, filename: str) -> str:
        return await self.backend.save(data, filename)

    async def read(self, uri: str) -> bytes:
        return await self.backend.read(uri)

    async def delete(self, uri: str) -> None:
        await self.backend.delete(uri)
