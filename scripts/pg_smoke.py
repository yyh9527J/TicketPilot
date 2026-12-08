"""PostgreSQL RLS / pgvector smoke test used by CI.

Requires a migrated PostgreSQL database and a superuser connection URL.

What it proves:
1. the ``vector`` extension and ``vector(1024)`` embedding column exist;
2. every tenant table has RLS enabled, forced, and a ``tenant_isolation`` policy;
3. a non-superuser, non-owner role sees only the tenant in ``app.tenant_id``;
4. the same role cannot insert a row for a different tenant.

The application normally connects as a database owner, and PostgreSQL owners
bypass RLS unless FORCE is set; even then superusers always bypass it. This
script exists to verify the second isolation layer the way production must use
it: an application role that is not the table owner.
"""

from __future__ import annotations

import os
import sys
import uuid

import psycopg
from psycopg import sql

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

PROBE_ROLE = "ticketpilot_rls_probe"


def _dsn() -> str:
    dsn = os.getenv("TP_DATABASE_URL", "")
    if not dsn:
        raise SystemExit("TP_DATABASE_URL is not set")
    return dsn.replace("postgresql+psycopg://", "postgresql://")


def _check_schema(cur: psycopg.Cursor) -> None:
    cur.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
    if cur.fetchone() is None:
        raise AssertionError("pgvector extension is not installed")

    cur.execute(
        """
        SELECT format_type(a.atttypid, a.atttypmod)
        FROM pg_attribute a
        WHERE a.attrelid = 'knowledge_chunks'::regclass
          AND a.attname = 'embedding'
        """
    )
    column_type = cur.fetchone()[0]
    if column_type != "vector(1024)":
        raise AssertionError(f"unexpected embedding column type: {column_type}")

    for table in TENANT_TABLES:
        cur.execute(
            """
            SELECT c.relrowsecurity, c.relforcerowsecurity,
                   (SELECT count(*) FROM pg_policies p
                    WHERE p.schemaname = 'public'
                      AND p.tablename = c.relname
                      AND p.policyname = 'tenant_isolation')
            FROM pg_class c
            WHERE c.oid = to_regclass(%s)
            """,
            (f"public.{table}",),
        )
        row = cur.fetchone()
        if row is None:
            raise AssertionError(f"table does not exist: {table}")
        enabled, forced, policies = row
        if not enabled or not forced or policies != 1:
            raise AssertionError(f"{table}: rls={enabled} force={forced} policies={policies}")
    print(f"[ok] pgvector + RLS schema for {len(TENANT_TABLES)} tenant tables")


def _drop_probe_role(cur: psycopg.Cursor) -> None:
    cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (PROBE_ROLE,))
    if cur.fetchone() is None:
        return
    cur.execute(sql.SQL("DROP OWNED BY {}").format(sql.Identifier(PROBE_ROLE)))
    cur.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(PROBE_ROLE)))


def _run(cur: psycopg.Cursor) -> None:
    tenant_a = uuid.uuid4()
    tenant_b = uuid.uuid4()
    source_a = uuid.uuid4()
    source_b = uuid.uuid4()

    for tenant_id, name in ((tenant_a, "probe-a"), (tenant_b, "probe-b")):
        cur.execute(
            """
            INSERT INTO tenants
                (id, name, slug, plan, publishable_key, allowed_origins, settings)
            VALUES (%s, %s, %s, 'free', %s, '[]'::json, '{}'::json)
            """,
            (tenant_id, name, f"{name}-{tenant_id.hex[:8]}", f"pk_{tenant_id.hex}"),
        )
    cur.execute(
        """
        INSERT INTO knowledge_sources
            (id, tenant_id, type, title, status, meta, created_at, updated_at)
        VALUES (%s, %s, 'text', 'probe A', 'ready', '{}'::json, now(), now()),
               (%s, %s, 'text', 'probe B', 'ready', '{}'::json, now(), now())
        """,
        (source_a, tenant_a, source_b, tenant_b),
    )

    _drop_probe_role(cur)
    cur.execute(
        sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOBYPASSRLS").format(sql.Identifier(PROBE_ROLE))
    )
    cur.execute(
        f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {PROBE_ROLE};"
        f"GRANT USAGE ON SCHEMA public TO {PROBE_ROLE};"
        f"GRANT SELECT ON tenants TO {PROBE_ROLE};"
        f"GRANT SELECT, INSERT ON knowledge_sources TO {PROBE_ROLE};"
    )

    # Role switching keeps us on the superuser connection but enforces RLS for
    # the probe role. FORCE RLS makes this meaningful even if it owned tables.
    cur.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(PROBE_ROLE)))

    with cur.connection.transaction():
        cur.execute("SELECT set_config('app.tenant_id', %s, true)", (str(tenant_a),))
        cur.execute("SELECT count(*) FROM knowledge_sources")
        visible = cur.fetchone()[0]
        if visible != 1:
            raise AssertionError(f"tenant A should see 1 row, saw {visible}")

    with cur.connection.transaction():
        cur.execute("SELECT set_config('app.tenant_id', '', true)")
        cur.execute("SELECT count(*) FROM knowledge_sources")
        visible = cur.fetchone()[0]
        if visible != 0:
            raise AssertionError(f"empty tenant context should see 0 rows, saw {visible}")

    try:
        with cur.connection.transaction():
            cur.execute("SELECT set_config('app.tenant_id', %s, true)", (str(tenant_a),))
            cur.execute(
                """
                INSERT INTO knowledge_sources
                    (id, tenant_id, type, title, status, meta, created_at, updated_at)
                VALUES (%s, %s, 'text', 'cross tenant', 'ready', '{}'::json, now(), now())
                """,
                (uuid.uuid4(), tenant_b),
            )
    except psycopg.errors.InsufficientPrivilege:
        print("[ok] cross-tenant insert rejected by RLS")
    else:
        raise AssertionError("cross-tenant insert was not rejected")

    cur.execute("RESET ROLE")
    cur.execute("DELETE FROM knowledge_sources WHERE tenant_id IN (%s, %s)", (tenant_a, tenant_b))
    cur.execute("DELETE FROM tenants WHERE id IN (%s, %s)", (tenant_a, tenant_b))
    _drop_probe_role(cur)
    print("[ok] RLS isolation and WITH CHECK verified")


def main() -> None:
    dsn = _dsn()
    with psycopg.connect(dsn, autocommit=True) as conn:
        with conn.cursor() as cur:
            _check_schema(cur)
            _run(cur)
    print("PostgreSQL RLS smoke test passed")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as exc:
        print(f"RLS smoke test failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
