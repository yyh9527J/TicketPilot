from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.config import Settings
from app.core.ratelimit import RateLimiter
from app.main import create_app
from app.models.audit import AuditLog
from tests.conftest import make_settings, register


class _BrokenRedis:
    @property
    def client(self):  # noqa: ANN201 - test double
        return self

    def pipeline(self):  # noqa: ANN201 - test double
        raise RuntimeError("redis down")


@pytest.fixture()
def lock_client(workdir) -> Iterator[TestClient]:
    settings: Settings = make_settings(workdir)
    settings.login_max_failures = 3
    settings.login_lockout_seconds = 120
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client


def test_rate_limiter_fails_closed_for_security_callers() -> None:
    limiter = RateLimiter(_BrokenRedis())  # type: ignore[arg-type]
    allowed, retry_after = asyncio.run(limiter.hit("login:1.2.3.4", 10, fail_closed=True))
    assert allowed is False
    assert retry_after == 60


def test_metrics_token_is_authoritative(workdir) -> None:
    settings: Settings = make_settings(workdir)
    settings.env = "prod"
    settings.metrics_token = "metrics-secret"
    app = create_app(settings)
    with TestClient(app) as client:
        assert client.get("/health/ready").status_code == 200
        assert client.get("/metrics").status_code == 403
        assert client.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 403
        response = client.get(
            "/metrics", headers={"Authorization": "Bearer metrics-secret"}
        )
        assert response.status_code == 200


def test_rate_limiter_degrades_to_memory_for_general_callers() -> None:
    limiter = RateLimiter(_BrokenRedis())  # type: ignore[arg-type]
    allowed, _ = asyncio.run(limiter.hit("tenant:demo", 10, fail_closed=False))
    assert allowed is True


def test_login_locks_account_and_writes_audit(lock_client: TestClient) -> None:
    auth = register(lock_client)
    email = auth["user"]["email"]
    for _ in range(2):
        response = lock_client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "definitely-wrong"},
        )
        assert response.status_code == 401, response.text

    response = lock_client.post(
        "/api/v1/auth/login", json={"email": email, "password": "definitely-wrong"}
    )
    assert response.status_code == 429, response.text
    assert response.json()["error"]["code"] == "account_locked"
    assert response.headers.get("Retry-After")

    # Even the right password cannot bypass an active lock.
    response = lock_client.post(
        "/api/v1/auth/login", json={"email": email, "password": "Passw0rd!"}
    )
    assert response.status_code == 429

    async def count_locks() -> int:
        container = lock_client.app.state.container
        async with container.db.session() as session:
            return int(
                (
                    await session.execute(
                        select(func.count())
                        .select_from(AuditLog)
                        .where(AuditLog.action == "auth.account_locked")
                    )
                ).scalar_one()
            )

    assert asyncio.run(count_locks()) >= 1


def test_successful_login_resets_failure_counter(lock_client: TestClient) -> None:
    auth = register(lock_client)
    email = auth["user"]["email"]
    for _ in range(2):
        assert (
            lock_client.post(
                "/api/v1/auth/login", json={"email": email, "password": "wrong"}
            ).status_code
            == 401
        )
    assert (
        lock_client.post(
            "/api/v1/auth/login", json={"email": email, "password": "Passw0rd!"}
        ).status_code
        == 200
    )
    for _ in range(2):
        assert (
            lock_client.post(
                "/api/v1/auth/login", json={"email": email, "password": "wrong"}
            ).status_code
            == 401
        )

    async def failure_count() -> int:
        container = lock_client.app.state.container
        async with container.db.session() as session:
            from app.models.user import User

            user = (await session.execute(select(User).where(User.email == email))).scalar_one()
            return user.failed_login_attempts

    assert asyncio.run(failure_count()) == 2
