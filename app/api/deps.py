from __future__ import annotations

import uuid
from dataclasses import dataclass

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import set_tenant_context
from app.core.errors import ApiError
from app.core.security import decode_token
from app.models.tenant import Tenant
from app.models.user import ROLE_RANK, Membership, User
from app.services.container import Container

security = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    role: str
    email: str
    name: str | None


def get_container(request: Request) -> Container:
    container = getattr(request.app.state, "container", None)
    if container is None:  # pragma: no cover - indicates startup failure
        raise ApiError(503, "not_ready", "service is starting")
    return container


async def get_session(container: Container = Depends(get_container)):
    async with container.db.session() as session:
        yield session


async def get_principal(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    session: AsyncSession = Depends(get_session),
    container: Container = Depends(get_container),
) -> Principal:
    if credentials is None or not credentials.credentials:
        raise ApiError(401, "not_authenticated", "missing bearer token")
    try:
        claims = decode_token(
            credentials.credentials, expected_type="access", settings=container.settings
        )
    except ValueError:
        raise ApiError(401, "invalid_token", "invalid or expired token") from None

    user = await session.get(User, claims.user_id)
    if user is None or not user.is_active:
        raise ApiError(401, "invalid_token", "user is inactive")
    if claims.version != user.token_version:
        raise ApiError(401, "invalid_token", "session has been revoked")
    membership = await session.get(Membership, (claims.tenant_id, claims.user_id))
    if membership is None:
        raise ApiError(403, "not_a_member", "no access to this tenant")
    await set_tenant_context(session, container.db, claims.tenant_id)

    if container.settings.rate_limit_enabled:
        allowed, retry_after = await container.rate_limiter.hit(
            f"tenant:{claims.tenant_id}",
            container.settings.rate_limit_tenant_per_min,
            window_seconds=60,
        )
        if not allowed:
            raise ApiError(
                429,
                "rate_limited",
                "too many requests",
                headers={"Retry-After": str(retry_after)},
            )
    return Principal(
        user_id=user.id,
        tenant_id=claims.tenant_id,
        role=membership.role,
        email=user.email,
        name=user.name,
    )


def require_role(minimum: str):
    async def _dependency(principal: Principal = Depends(get_principal)) -> Principal:
        if ROLE_RANK.get(principal.role, 0) < ROLE_RANK[minimum]:
            raise ApiError(403, "forbidden", f"requires {minimum} role or higher")
        return principal

    return _dependency


async def get_public_tenant(
    request: Request,
    container: Container = Depends(get_container),
    session: AsyncSession = Depends(get_session),
    publishable_key: str | None = None,
    origin: str | None = None,
) -> Tenant:
    key = (
        publishable_key
        or request.headers.get("x-publishable-key")
        or request.query_params.get("key")
    )
    origin = origin or request.headers.get("origin")
    if not key:
        raise ApiError(401, "missing_publishable_key", "publishable key is required")
    tenant = (
        await session.execute(select(Tenant).where(Tenant.publishable_key == key))
    ).scalar_one_or_none()
    if tenant is None:
        raise ApiError(401, "invalid_publishable_key", "invalid publishable key")
    allowed = list(tenant.allowed_origins or [])
    if allowed:
        if not origin or origin not in allowed:
            raise ApiError(403, "origin_not_allowed", "origin is not allowed for this key")
    elif container.settings.env == "prod":
        raise ApiError(403, "origin_not_allowed", "tenant has no allowed origins configured")

    if container.settings.rate_limit_enabled:
        client = request.client.host if request.client else "unknown"
        ok, retry_after = await container.rate_limiter.hit(
            f"ip:{client}", container.settings.rate_limit_ip_per_min, window_seconds=60
        )
        if not ok:
            raise ApiError(
                429,
                "rate_limited",
                "too many requests",
                headers={"Retry-After": str(retry_after)},
            )
    await set_tenant_context(session, container.db, tenant.id)
    return tenant
