from __future__ import annotations

import shutil
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "data" / "test-runs"


@pytest.fixture()
def workdir() -> Iterator[Path]:
    """Workspace-local temp dir.

    tempfile/pytest tmp_path directories are created with a restrictive ACL on
    this Windows host, so tests use plain os.makedirs under data/ instead.
    """
    path = RUNS / uuid.uuid4().hex
    path.mkdir(parents=True, exist_ok=True)
    yield path
    shutil.rmtree(path, ignore_errors=True)


def make_settings(workdir: Path) -> Settings:
    return Settings(
        env="test",
        database_url=f"sqlite+aiosqlite:///{(workdir / 'test.db').as_posix()}",
        upload_dir=str(workdir / "uploads"),
        queue_backend="memory",
        rate_limit_enabled=False,
        jwt_secret="test-secret-that-is-long-enough-1234567890",
        llm_provider="mock",
        embedding_provider="hashing",
        cors_origins=["http://localhost:5173"],
    )


@pytest.fixture()
def client(workdir: Path) -> Iterator[TestClient]:
    app = create_app(make_settings(workdir))
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def container(client: TestClient):
    return client.app.state.container


OWNER = {
    "email": "owner@example.com",
    "password": "Passw0rd!",
    "name": "Owner",
    "tenant_name": "Acme Support",
    "tenant_slug": "acme",
}


def register(client: TestClient, payload: dict | None = None) -> dict:
    response = client.post("/api/v1/auth/register", json=payload or OWNER)
    assert response.status_code == 201, response.text
    return response.json()


def auth_headers(auth: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {auth['tokens']['access_token']}"}


@pytest.fixture()
def owner(client: TestClient) -> dict:
    return register(client)
