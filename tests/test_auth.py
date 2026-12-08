from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import OWNER, auth_headers, register


def test_register_login_me(client: TestClient) -> None:
    auth = register(client)
    assert auth["tenant"]["slug"] == "acme"
    assert auth["tokens"]["role"] == "owner"

    response = client.post(
        "/api/v1/auth/login", json={"email": OWNER["email"], "password": OWNER["password"]}
    )
    assert response.status_code == 200, response.text
    assert response.json()["tenant"]["role"] == "owner"

    me = client.get("/api/v1/auth/me", headers=auth_headers(auth))
    assert me.status_code == 200
    assert me.json()["user"]["email"] == OWNER["email"]
    assert me.json()["role"] == "owner"


def test_refresh_and_switch_tenant(client: TestClient, owner: dict) -> None:
    second = register(
        client,
        {
            "email": "owner2@example.com",
            "password": "Passw0rd!",
            "name": "Owner Two",
            "tenant_name": "Beta",
            "tenant_slug": "beta",
        },
    )
    # Add the first user to the second tenant as agent via invite by tenant 2 owner.
    invite = client.post(
        "/api/v1/auth/invite",
        json={"email": "owner@example.com", "role": "agent"},
        headers=auth_headers(second),
    )
    assert invite.status_code == 201, invite.text
    accepted = client.post(
        f"/api/v1/auth/invitations/{invite.json()['invite_token']}/accept",
        headers=auth_headers(owner),
    )
    assert accepted.status_code == 200, accepted.text
    refresh = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": second["tokens"]["refresh_token"]}
    )
    assert refresh.status_code == 200
    me = client.get("/api/v1/auth/me", headers=auth_headers(owner)).json()
    assert len(me["memberships"]) == 2
    beta = next(item for item in me["memberships"] if item["slug"] == "beta")
    switched = client.post(
        "/api/v1/auth/switch-tenant",
        json={"tenant_id": beta["id"]},
        headers=auth_headers(owner),
    )
    assert switched.status_code == 200, switched.text
    switched_me = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {switched.json()['access_token']}"},
    )
    assert switched_me.status_code == 200
    assert switched_me.json()["role"] == "agent"


def test_role_guard(client: TestClient, owner: dict) -> None:
    invite = client.post(
        "/api/v1/auth/invite",
        json={"email": "viewer@example.com", "role": "viewer"},
        headers=auth_headers(owner),
    )
    assert invite.status_code == 201
    viewer = client.post(
        "/api/v1/auth/register",
        json={
            "email": "viewer@example.com",
            "password": "Viewer12345!",
            "name": "Viewer",
            "invite_token": invite.json()["invite_token"],
        },
    )
    assert viewer.status_code == 201, viewer.text
    headers = auth_headers(viewer.json())
    assert client.get("/api/v1/admin/dashboard", headers=headers).status_code == 403
    assert client.get("/api/v1/knowledge/sources", headers=headers).status_code == 200


def test_invalid_credentials(client: TestClient) -> None:
    register(client)
    response = client.post(
        "/api/v1/auth/login", json={"email": OWNER["email"], "password": "wrong-password"}
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"
