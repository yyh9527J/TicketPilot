from __future__ import annotations

import time
from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import auth_headers

REFUND_POLICY = (
    "退款政策：自签收之日起 7 天内，商品未使用且包装完整，可以申请无理由退款。"
    "生鲜商品、定制商品和已拆封的软件不支持无理由退款。"
    "退款审核通过后，款项将在 3 到 5 个工作日内原路退回。"
)


def wait_for_source(client: TestClient, source_id: str, headers: dict[str, str]) -> dict[str, Any]:
    for _ in range(120):
        response = client.get(f"/api/v1/knowledge/sources/{source_id}", headers=headers)
        assert response.status_code == 200, response.text
        source = response.json()
        if source["status"] in {"ready", "failed"}:
            return source
        time.sleep(0.05)
    raise AssertionError("ingestion did not finish in time")


def create_text_source(
    client: TestClient, headers: dict[str, str], title: str, content: str
) -> dict[str, Any]:
    response = client.post(
        "/api/v1/knowledge/sources",
        json={"type": "text", "title": title, "content": content},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["job_id"]
    source = wait_for_source(client, payload["source"]["id"], headers)
    assert source["status"] == "ready", source
    return source


def create_order(client: TestClient, headers: dict[str, str], order_no: str = "A10001") -> dict:
    response = client.post(
        "/api/v1/admin/orders",
        json={"order_no": order_no, "amount_cents": 12900, "status": "paid"},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_knowledge_ingest_and_search(client: TestClient, owner: dict) -> None:
    headers = auth_headers(owner)
    source = create_text_source(client, headers, "退款政策", REFUND_POLICY)
    assert source["status"] == "ready"
    chunks = client.get(f"/api/v1/knowledge/sources/{source['id']}/chunks", headers=headers)
    assert chunks.status_code == 200
    assert chunks.json()["items"], "expected at least one chunk"

    response = client.post(
        "/api/v1/knowledge/search", json={"query": "退款多久到账", "top_k": 3}, headers=headers
    )
    assert response.status_code == 200, response.text
    results = response.json()["results"]
    assert results
    assert "退款" in results[0]["content"]
    assert results[0]["rank"] == 1


def test_chat_faq_with_citation(client: TestClient, owner: dict) -> None:
    headers = auth_headers(owner)
    create_text_source(client, headers, "退款政策", REFUND_POLICY)
    response = client.post("/api/v1/chat", json={"message": "退款政策是什么"}, headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["answer"]
    assert body["status"] == "open"
    assert body["citations"], "FAQ answer should cite the knowledge base"
    assert body["latency_ms"] >= 0


def test_order_tool_roundtrip(client: TestClient, owner: dict) -> None:
    headers = auth_headers(owner)
    create_order(client, headers, "A10001")
    response = client.post(
        "/api/v1/chat", json={"message": "我的订单 A10001 到哪了"}, headers=headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert "paid" in body["answer"]
    assert body["intent"] == "order"


def test_refund_eligibility(client: TestClient, owner: dict) -> None:
    headers = auth_headers(owner)
    create_order(client, headers, "A10002")
    response = client.post(
        "/api/v1/chat", json={"message": "订单 A10002 可以退款吗"}, headers=headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["intent"] == "refund"
    assert "符合退款条件" in body["answer"]


def test_ticket_requires_approval(client: TestClient, owner: dict) -> None:
    headers = auth_headers(owner)
    response = client.post(
        "/api/v1/chat",
        json={"message": "我要提交问题：登录一直报错，请帮我建个工单"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["action"] is not None
    assert body["action"]["status"] == "pending"
    assert body["action"]["tool_name"] == "create_ticket"
    action_id = body["action"]["id"]

    # A pending action must not create a ticket yet.
    assert client.get("/api/v1/tickets", headers=headers).json()["total"] == 0

    approved = client.post(
        f"/api/v1/actions/{action_id}/approve",
        headers={**headers, "Idempotency-Key": "test-approve-1"},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["action"]["status"] == "executed"
    tickets = client.get("/api/v1/tickets", headers=headers).json()
    assert tickets["total"] == 1

    replay = client.post(
        f"/api/v1/actions/{action_id}/approve",
        headers={**headers, "Idempotency-Key": "test-approve-1"},
    )
    assert replay.status_code == 200
    assert replay.json()["replayed"] is True
    assert client.get("/api/v1/tickets", headers=headers).json()["total"] == 1


def test_escalation_on_complaint(client: TestClient, owner: dict) -> None:
    headers = auth_headers(owner)
    response = client.post(
        "/api/v1/chat", json={"message": "我要投诉，服务太差了"}, headers=headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "escalated"
    detail = client.get(f"/api/v1/conversations/{body['conversation_id']}", headers=headers)
    assert detail.status_code == 200
    conversation = detail.json()["conversation"]
    assert conversation["status"] == "escalated"
    assert conversation["handoff_reason"]


def test_usage_events_distinguish_conversations(client: TestClient, owner: dict) -> None:
    headers = auth_headers(owner)
    first = client.post("/api/v1/chat", json={"message": "退款政策是什么"}, headers=headers)
    assert first.status_code == 200, first.text
    conversation_id = first.json()["conversation_id"]
    for _ in range(9):
        reply = client.post(
            "/api/v1/chat",
            json={"message": "再解释一下", "conversation_id": conversation_id},
            headers=headers,
        )
        assert reply.status_code == 200, reply.text

    usage = client.get("/api/v1/admin/usage", headers=headers)
    assert usage.status_code == 200, usage.text
    buckets = {bucket["kind"]: bucket for bucket in usage.json()["buckets"]}
    assert buckets["conversation_started"]["events"] == 1
    assert buckets["message_sent"]["events"] == 10
    assert usage.json()["tokens"] > 0


def test_greeting_does_not_escalate(client: TestClient, owner: dict) -> None:
    headers = auth_headers(owner)
    response = client.post(
        "/api/v1/chat",
        json={"message": "你好，哈哈", "channel": "admin"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["status"] == "open", payload
    assert "转接" not in payload["answer"], payload


def test_agent_reply_is_persisted_as_agent_message(client: TestClient, owner: dict) -> None:
    headers = auth_headers(owner)
    chat = client.post(
        "/api/v1/chat",
        json={"message": "你们服务太差了，我要投诉", "channel": "admin"},
        headers=headers,
    )
    assert chat.status_code == 200, chat.text
    conversation_id = chat.json()["conversation_id"]
    assert chat.json()["status"] == "escalated"

    reply = client.post(
        f"/api/v1/conversations/{conversation_id}/messages",
        json={"content": "您好，我是人工客服，正在为您处理。"},
        headers=headers,
    )
    assert reply.status_code == 200, reply.text
    assert reply.json()["role"] == "agent"
    assert reply.json()["content"].startswith("您好，我是人工客服")

    detail = client.get(f"/api/v1/conversations/{conversation_id}", headers=headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["messages"][-1]["role"] == "agent"
