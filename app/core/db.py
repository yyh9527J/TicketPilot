"""Async SQLAlchemy engine/session plumbing.

The same code runs on SQLite (local development and tests) and PostgreSQL
(production). PostgreSQL additionally gets row-level security applied in the
Alembic migration; the application always filters by tenant as well.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.base import Base


@event.listens_for(Session, "after_begin")
def _replay_tenant_context(
    session: Session,
    transaction,
    connection,  # noqa: ARG001
) -> None:
    """Re-apply the RLS GUC for every new transaction on a session.

    ``set_config(..., true)`` is transaction-local, so a ``commit()`` would
    otherwise silently clear the tenant and make the next query return zero
    rows. The tenant id is kept on ``session.info`` and replayed on begin.
    """
    if connection.dialect.name != "postgresql":
        return
    tenant_id = session.info.get("tenant_id")
    if not tenant_id:
        return
    connection.execute(
        text("select set_config('app.tenant_id', :tid, true)"),
        {"tid": str(tenant_id)},
    )


class Database:
    def __init__(self, url: str, *, echo: bool = False) -> None:
        self.url = url
        self.engine: AsyncEngine = create_async_engine(
            url,
            echo=echo,
            pool_pre_ping=not url.startswith("sqlite"),
            future=True,
        )
        self.session_factory = async_sessionmaker(
            self.engine, expire_on_commit=False, autoflush=False
        )

    @property
    def dialect(self) -> str:
        return self.engine.dialect.name

    @property
    def is_postgres(self) -> bool:
        return self.dialect == "postgresql"

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self.session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    async def create_all(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async def drop_all(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)

    async def dispose(self) -> None:
        await self.engine.dispose()


def build_database(settings: Settings | None = None) -> Database:
    settings = settings or get_settings()
    return Database(settings.database_url, echo=settings.db_echo)


async def set_tenant_context(session: AsyncSession, db: Database, tenant_id: str) -> None:
    """Set ``app.tenant_id`` for PostgreSQL RLS.

    On SQLite the id is remembered but no SQL is issued: tenant isolation is
    enforced by the repository layer (and tested separately).
    """
    session.info["tenant_id"] = str(tenant_id)
    if not db.is_postgres:
        return
    await session.execute(
        text("select set_config('app.tenant_id', :tid, true)"), {"tid": str(tenant_id)}
    )


async def clear_tenant_context(session: AsyncSession) -> None:
    session.info.pop("tenant_id", None)
    if session.bind is None or session.bind.dialect.name != "postgresql":
        return
    await session.execute(text("select set_config('app.tenant_id', '', true)"))
