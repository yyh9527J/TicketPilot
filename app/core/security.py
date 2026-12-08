"""Password hashing, JWT issuing/verification and API key helpers."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.core.config import Settings, get_settings

_hasher = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2)

TokenType = Literal["access", "refresh"]


@dataclass(frozen=True)
class TokenClaims:
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    role: str
    token_type: TokenType
    jti: str
    expires_at: datetime
    version: int = 0


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError, ValueError):
        return False


def needs_rehash(password_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(password_hash)
    except (InvalidHashError, ValueError):
        return True


def _encode(
    *,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    role: str,
    token_type: TokenType,
    ttl_seconds: int,
    settings: Settings,
    version: int = 0,
) -> tuple[str, datetime]:
    now = datetime.now(UTC)
    expires_at = now + timedelta(seconds=ttl_seconds)
    payload = {
        "sub": str(user_id),
        "tid": str(tenant_id),
        "role": role,
        "type": token_type,
        "ver": int(version),
        "iss": settings.jwt_issuer,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": uuid.uuid4().hex,
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    return token, expires_at


def create_access_token(
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    role: str,
    settings: Settings | None = None,
    *,
    version: int = 0,
) -> tuple[str, datetime]:
    settings = settings or get_settings()
    return _encode(
        user_id=user_id,
        tenant_id=tenant_id,
        role=role,
        token_type="access",
        ttl_seconds=settings.access_token_ttl_seconds,
        settings=settings,
        version=version,
    )


def create_refresh_token(
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    role: str,
    settings: Settings | None = None,
    *,
    version: int = 0,
) -> tuple[str, datetime]:
    settings = settings or get_settings()
    return _encode(
        user_id=user_id,
        tenant_id=tenant_id,
        role=role,
        token_type="refresh",
        ttl_seconds=settings.refresh_token_ttl_seconds,
        settings=settings,
        version=version,
    )


def decode_token(
    token: str, *, expected_type: TokenType | None = None, settings: Settings | None = None
) -> TokenClaims:
    settings = settings or get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            issuer=settings.jwt_issuer,
            options={"require": ["exp", "sub", "tid", "type"]},
        )
    except jwt.PyJWTError as exc:  # pragma: no cover - exercised via API tests
        raise ValueError("invalid token") from exc

    token_type = payload.get("type")
    if token_type not in ("access", "refresh"):
        raise ValueError("invalid token type")
    if expected_type and token_type != expected_type:
        raise ValueError(f"expected {expected_type} token")
    try:
        user_id = uuid.UUID(payload["sub"])
        tenant_id = uuid.UUID(payload["tid"])
    except (KeyError, ValueError) as exc:
        raise ValueError("invalid token claims") from exc
    return TokenClaims(
        user_id=user_id,
        tenant_id=tenant_id,
        role=payload.get("role", "viewer"),
        token_type=token_type,
        jti=payload.get("jti", ""),
        expires_at=datetime.fromtimestamp(payload["exp"], tz=UTC),
        version=int(payload.get("ver", 0)),
    )


def new_publishable_key() -> str:
    return f"pk_{secrets.token_urlsafe(24)}"


def secure_equals(a: str, b: str) -> bool:
    return secrets.compare_digest(a, b)


def new_invite_token() -> str:
    return secrets.token_urlsafe(32)


def hash_invite_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_conversation_token(
    tenant_id: uuid.UUID,
    conversation_id: uuid.UUID,
    settings: Settings,
    ttl_seconds: int | None = None,
) -> str:
    """Sign a public-widget conversation handle so callers cannot attach to an
    arbitrary conversation id by guessing a UUID."""
    expires = int(time.time()) + (ttl_seconds or settings.conversation_token_ttl_seconds)
    payload = f"{tenant_id}.{conversation_id}.{expires}"
    signature = hmac.new(
        settings.conversation_token_secret.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{payload}.{signature}"


def verify_conversation_token(
    token: str,
    tenant_id: uuid.UUID,
    conversation_id: uuid.UUID,
    settings: Settings,
) -> bool:
    try:
        token_tenant, token_conversation, expires_raw, signature = token.split(".")
        expires = int(expires_raw)
    except (ValueError, AttributeError):
        return False
    if expires < int(time.time()):
        return False
    if token_tenant != str(tenant_id) or token_conversation != str(conversation_id):
        return False
    payload = f"{token_tenant}.{token_conversation}.{expires}"
    expected = hmac.new(
        settings.conversation_token_secret.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)
