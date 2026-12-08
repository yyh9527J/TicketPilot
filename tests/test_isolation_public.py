from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import auth_headers, register
from tests.test_knowledge_chat import REFUND_POLICY, create_text_source

TENANT_B = {
    "email": "b@example.com",
    "password": "Passw0rd!",
    "name": "Bee",
    "tenant_name": "Beta Shop",
    "tenant_slug": "beta-shop",
}


def test_cross_tenant_isolation(client: TestClient, owner: dict) -> None:
    headers_a = auth_headers(owner)
    create_text_source(client, headers_a, "退款政策", REFUND_POLICY)
    chat = client.post("/api/v1/chat", json={"message": "退款政策是什么"}, headers=headers_a)
    assert chat.status_code == 200
    conversation_id = chat.json()["conversation_id"]

    tenant_b = register(client, TENANT_B)
    headers_b = auth_headers(tenant_b)

    assert (
        client.get(f"/api/v1/conversations/{conversation_id}", headers=headers_b).status_code == 404
    )
    assert client.get("/api/v1/conversations", headers=headers_b).json()["total"] == 0
    assert client.get("/api/v1/tickets", headers=headers_b).json()["total"] == 0
    search = client.post("/api/v1/knowledge/search", json={"query": "退款"}, headers=headers_b)
    assert search.status_code == 200
    assert search.json()["results"] == []
    dashboard = client.get("/api/v1/admin/dashboard", headers=headers_b)
    assert dashboard.status_code == 200
    assert dashboard.json()["conversations_total"] == 0


def test_public_widget_flow(client: TestClient, owner: dict) -> None:
    headers = auth_headers(owner)
    create_text_source(client, headers, "退款政策", REFUND_POLICY)
    tenant = client.get("/api/v1/admin/tenant", headers=headers).json()
    key = tenant["publishable_key"]
    public_headers = {"X-Publishable-Key": key}

    config = client.get("/api/v1/public/config", headers=public_headers)
    assert config.status_code == 200, config.text
    assert config.json()["tenant"] == "Acme Support"

    chat = client.post(
        "/api/v1/public/chat",
        json={"message": "退款多久到账", "end_user_id": "visitor-1"},
        headers=public_headers,
    )
    assert chat.status_code == 200, chat.text
    body = chat.json()
    assert body["conversation_id"]
    assert body["conversation_token"]
    assert body["answer"]

    # The conversation token is the only credential that may continue the
    # conversation; end_user_id is not trusted on its own.
    continuation = client.post(
        "/api/v1/public/chat",
        json={
            "message": "那退款要多久",
            "conversation_id": body["conversation_id"],
            "conversation_token": body["conversation_token"],
        },
        headers=public_headers,
    )
    assert continuation.status_code == 200, continuation.text

    missing = client.post(
        "/api/v1/public/chat",
        json={"message": "继续", "conversation_id": body["conversation_id"]},
        headers=public_headers,
    )
    assert missing.status_code == 403
    tampered = client.post(
        "/api/v1/public/chat",
        json={
            "message": "继续",
            "conversation_id": body["conversation_id"],
            "conversation_token": body["conversation_token"][:-2] + "xx",
        },
        headers=public_headers,
    )
    assert tampered.status_code == 403

    assert client.get("/api/v1/public/config").status_code == 401
    assert (
        client.get(
            "/api/v1/public/config", headers={"X-Publishable-Key": "tp_pub_wrong"}
        ).status_code
        == 401
    )
    script = client.get("/widget.js")
    assert script.status_code == 200
    assert "TicketPilot" in script.text


def test_public_origin_whitelist(client: TestClient, owner: dict) -> None:
    headers = auth_headers(owner)
    tenant = client.get("/api/v1/admin/tenant", headers=headers).json()
    updated = client.patch(
        "/api/v1/admin/tenant",
        json={"allowed_origins": ["https://shop.example.com"]},
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["allowed_origins"] == ["https://shop.example.com"]
    block = client.get(
        "/api/v1/public/config",
        headers={"X-Publishable-Key": tenant["publishable_key"], "Origin": "https://evil.example"},
    )
    assert block.status_code == 403
    allow = client.get(
        "/api/v1/public/config",
        headers={
            "X-Publishable-Key": tenant["publishable_key"],
            "Origin": "https://shop.example.com",
        },
    )
    assert allow.status_code == 200
