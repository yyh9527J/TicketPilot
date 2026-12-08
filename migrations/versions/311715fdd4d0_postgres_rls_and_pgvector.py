"""postgres rls and pgvector

Revision ID: 311715fdd4d0
Revises: 58e94b711d90
Create Date: 2026-12-07 08:58:17.734189

This migration is intentionally a no-op on SQLite. The development database
keeps embeddings as JSON and enforces tenant isolation in the application
layer (covered by tests). On PostgreSQL it installs pgvector, converts the
embedding column to ``vector(1024)`` and enables row level security for every
tenant-scoped table.

The tenant id is provided per transaction by the application:

    SELECT set_config('app.tenant_id', '<uuid>', true);

Tables that are needed *before* a tenant is known (``tenants``, ``users``,
``memberships``) are deliberately left without RLS so login and tenant
discovery keep working.
"""
from collections.abc import Sequence

from alembic import op

revision: str = "311715fdd4d0"
down_revision: str | Sequence[str] | None = "58e94b711d90"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EMBEDDING_DIMENSIONS = 1024

TENANT_TABLES = (
    "knowledge_sources",
    "knowledge_chunks",
    "conversations",
    "messages",
    "tickets",
    "action_requests",
    "idempotency_keys",
    "audit_logs",
    "usage_events",
    "orders",
    "jobs",
)

POLICY_EXPRESSION = (
    "tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid"
)


def _is_postgres() -> bool:
    return op.get_context().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return

    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.execute(
        f"ALTER TABLE knowledge_chunks "
        f"ALTER COLUMN embedding TYPE vector({EMBEDDING_DIMENSIONS}) "
        f"USING (embedding::text)::vector"
    )

    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING ({POLICY_EXPRESSION}) "
            f"WITH CHECK ({POLICY_EXPRESSION})"
        )


def downgrade() -> None:
    if not _is_postgres():
        return

    for table in TENANT_TABLES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")

    op.execute(
        "ALTER TABLE knowledge_chunks "
        "ALTER COLUMN embedding TYPE json "
        "USING (embedding::text)::json"
    )
