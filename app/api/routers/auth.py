from __future__ import annotations

import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    Principal,
    get_container,
    get_principal,
    get_session,
    require_role,
)
from app.core.db import set_tenant_context
from app.core.errors import ApiError
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_invite_token,
    hash_password,
    new_invite_token,
    new_publishable_key,
    verify_password,
)
from app.models.auth import Invitation, RefreshToken
from app.models.base import as_utc
from app.models.tenant import Tenant
from app.models.user import ROLE_RANK, Membership, User
from app.schemas.auth import (
    AuthResponse,
    InvitationInfo,
    InviteRequest,
    InviteResponse,
    LoginRequest,
    LogoutRequest,
    MemberOut,
    MemberUpdateRequest,
    MeResponse,
    RefreshRequest,
    RegisterRequest,
    SwitchTenantRequest,
    TenantSummary,
    UserOut,
)
from app.schemas.common import TokenPair
from app.services.audit import record_audit
from app.services.container import Container

router = APIRouter(prefix="/auth", tags=["auth"])
logger = structlog.get_logger(__name__)


def _summary(tenant: Tenant, role: str) -> TenantSummary:
    return TenantSummary(
        id=tenant.id, name=tenant.name, slug=tenant.slug, plan=tenant.plan, role=role
    )


def _issue_tokens(
    session: AsyncSession,
    user: User,
    tenant: Tenant,
    role: str,
    container: Container,
    response: Response,
    request: Request,
) -> TokenPair:
    settings = container.settings
    access_token, _ = create_access_token(
        user.id, tenant.id, role, settings=settings, version=user.token_version
    )
    refresh_token, refresh_expires = create_refresh_token(
        user.id, tenant.id, role, settings=settings, version=user.token_version
    )
    claims = decode_token(refresh_token, expected_type="refresh", settings=settings)
    session.add(
        RefreshToken(
            jti=claims.jti,
            user_id=user.id,
            tenant_id=tenant.id,
            role=role,
            expires_at=refresh_expires,
            user_agent=(request.headers.get("user-agent") or "")[:255] or None,
            ip_address=request.client.host if request.client else None,
        )
    )
    response.set_cookie(
        settings.refresh_cookie_name,
        refresh_token,
        max_age=settings.refresh_token_ttl_seconds,
        httponly=True,
        secure=settings.refresh_cookie_secure and settings.env == "prod",
        samesite="strict",
        path="/api/v1/auth",
    )
    return TokenPair(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=settings.access_token_ttl_seconds,
        tenant_id=tenant.id,
        role=role,
    )


def _auth_response(user: User, tenant: Tenant, role: str, tokens: TokenPair) -> AuthResponse:
    return AuthResponse(
        tokens=tokens,
        tenant=_summary(tenant, role),
        user=UserOut.model_validate(user),
    )


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return (slug or "tenant")[:40].strip("-") or "tenant"


async def _guard_ip(request: Request, container: Container, bucket: str) -> None:
    if not container.settings.rate_limit_enabled:
        return
    client = request.client.host if request.client else "unknown"
    ok, retry_after = await container.rate_limiter.hit(
        f"ip:{bucket}:{client}",
        container.settings.rate_limit_ip_per_min,
        window_seconds=60,
        fail_closed=True,
    )
    if not ok:
        raise ApiError(
            429, "rate_limited", "too many requests", headers={"Retry-After": str(retry_after)}
        )


def _lock_retry_after(user: User) -> int:
    """Return seconds until the account lock expires (0 if not locked)."""
    if user.locked_until is None:
        return 0
    remaining = (as_utc(user.locked_until) - datetime.now(UTC)).total_seconds()
    return max(0, int(remaining) + 1)


async def _audit_security(
    container: Container,
    *,
    action: str,
    tenant_id: uuid.UUID | None,
    actor_id: uuid.UUID | None,
    email: str,
    request: Request,
    detail: dict[str, Any] | None = None,
) -> None:
    """Write security events in an independent session.

    The login request itself is usually rolled back when it fails, so a normal
    ``record_audit`` would disappear with the failed transaction.
    """
    if tenant_id is None:
        logger.warning("security_event_without_tenant", action=action, email=email)
        return
    try:
        async with container.db.session() as audit_session:
            await set_tenant_context(audit_session, container.db, tenant_id)
            await record_audit(
                audit_session,
                action=action,
                tenant_id=tenant_id,
                actor_type="user",
                actor_id=actor_id,
                target_type="user",
                target_id=str(actor_id) if actor_id else email,
                detail=detail or {"email": email},
                request_id=getattr(request.state, "request_id", None),
            )
    except Exception:  # noqa: BLE001 - auditing must not mask the auth failure
        logger.warning("security_audit_failed", action=action, exc_info=True)


async def _load_membership(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID
) -> Membership:
    membership = await session.get(Membership, (tenant_id, user_id))
    if membership is None:
        raise ApiError(403, "not_a_member", "no access to this tenant")
    return membership


def _hash_lookup(token: str) -> str:
    return hash_invite_token(token)


async def _load_invitation(session: AsyncSession, token: str) -> Invitation:
    invitation = (
        await session.execute(
            select(Invitation).where(Invitation.token_hash == _hash_lookup(token))
        )
    ).scalar_one_or_none()
    if invitation is None:
        raise ApiError(404, "invite_not_found", "invitation not found")
    if invitation.revoked_at is not None:
        raise ApiError(410, "invite_revoked", "invitation has been revoked")
    if invitation.accepted_at is not None:
        raise ApiError(409, "invite_used", "invitation has already been accepted")
    if as_utc(invitation.expires_at) <= datetime.now(UTC):
        raise ApiError(410, "invite_expired", "invitation has expired")
    return invitation


@router.post("/register", response_model=AuthResponse, status_code=201)
async def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
    container: Container = Depends(get_container),
) -> AuthResponse:
    await _guard_ip(request, container, "register")
    email = payload.email.lower()
    existing = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if existing is not None:
        raise ApiError(409, "email_taken", "an account with this email already exists")

    invitation: Invitation | None = None
    if payload.invite_token:
        invitation = await _load_invitation(session, payload.invite_token)
        if invitation.email != email:
            raise ApiError(403, "invite_email_mismatch", "invitation belongs to another email")
        tenant = await session.get(Tenant, invitation.tenant_id)
        if tenant is None:
            raise ApiError(404, "tenant_not_found", "workspace no longer exists")
        role = invitation.role
    else:
        assert payload.tenant_name is not None
        if payload.tenant_slug:
            taken = (
                await session.execute(select(Tenant).where(Tenant.slug == payload.tenant_slug))
            ).scalar_one_or_none()
            if taken is not None:
                raise ApiError(409, "slug_taken", "tenant slug is already taken")
            slug = payload.tenant_slug
        else:
            base = _slugify(payload.tenant_name)
            slug = base
            for _ in range(5):
                found = (
                    await session.execute(select(Tenant.id).where(Tenant.slug == slug))
                ).scalar_one_or_none()
                if found is None:
                    break
                slug = f"{base[:34]}-{secrets.token_hex(2)}"
        tenant = Tenant(
            name=payload.tenant_name,
            slug=slug,
            plan="trial",
            publishable_key=new_publishable_key(),
            allowed_origins=[],
        )
        session.add(tenant)
        await session.flush()
        role = "owner"

    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        name=payload.name,
    )
    session.add(user)
    await session.flush()
    session.add(Membership(tenant_id=tenant.id, user_id=user.id, role=role))
    if invitation is not None:
        invitation.accepted_at = datetime.now(UTC)
    await session.flush()
    await set_tenant_context(session, container.db, tenant.id)
    await record_audit(
        session,
        action="user.registered",
        tenant_id=tenant.id,
        actor_id=str(user.id),
        target_type="user",
        target_id=str(user.id),
        request_id=getattr(request.state, "request_id", None),
        detail={"tenant": tenant.slug, "invited": invitation is not None},
    )
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise ApiError(409, "email_taken", "an account with this email already exists") from None
    tokens = _issue_tokens(session, user, tenant, role, container, response, request)
    await session.commit()
    return _auth_response(user, tenant, role, tokens)


@router.post("/login", response_model=AuthResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
    container: Container = Depends(get_container),
) -> AuthResponse:
    await _guard_ip(request, container, "login")
    email = payload.email.lower()
    user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    row = None
    if user is not None:
        row = (
            await session.execute(
                select(Membership, Tenant)
                .join(Tenant, Tenant.id == Membership.tenant_id)
                .where(Membership.user_id == user.id)
                .order_by(Membership.created_at.asc())
                .limit(1)
            )
        ).first()
        lock_seconds = _lock_retry_after(user)
        if lock_seconds:
            await _audit_security(
                container,
                action="auth.login_blocked",
                tenant_id=row[1].id if row else None,
                actor_id=user.id,
                email=email,
                request=request,
                detail={"reason": "account_locked", "retry_after": lock_seconds},
            )
            raise ApiError(
                429,
                "account_locked",
                "too many failed sign-in attempts; try again later",
                headers={"Retry-After": str(lock_seconds)},
            )
    if user is None or not verify_password(payload.password, user.password_hash):
        if user is not None:
            user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
            now = datetime.now(UTC)
            locked = user.failed_login_attempts >= container.settings.login_max_failures
            if locked:
                user.locked_until = now + timedelta(
                    seconds=container.settings.login_lockout_seconds
                )
                user.failed_login_attempts = 0
            await session.commit()
            await _audit_security(
                container,
                action="auth.account_locked" if locked else "auth.login_failed",
                tenant_id=row[1].id if row else None,
                actor_id=user.id,
                email=email,
                request=request,
                detail={
                    "reason": "invalid_password",
                    "failed_attempts": (
                        container.settings.login_max_failures
                        if locked
                        else user.failed_login_attempts
                    ),
                    "lockout_seconds": (container.settings.login_lockout_seconds if locked else 0),
                },
            )
            if locked:
                raise ApiError(
                    429,
                    "account_locked",
                    "too many failed sign-in attempts; try again later",
                    headers={"Retry-After": str(container.settings.login_lockout_seconds)},
                )
        raise ApiError(401, "invalid_credentials", "incorrect email or password")
    if not user.is_active:
        raise ApiError(403, "account_disabled", "account is disabled")
    if row is None:
        raise ApiError(403, "no_tenant", "account does not belong to any workspace")
    membership, tenant = row
    user.failed_login_attempts = 0
    user.locked_until = None
    user.last_login_at = datetime.now(UTC)
    await set_tenant_context(session, container.db, tenant.id)
    await record_audit(
        session,
        action="user.logged_in",
        tenant_id=tenant.id,
        actor_id=str(user.id),
        target_type="user",
        target_id=str(user.id),
        request_id=getattr(request.state, "request_id", None),
    )
    tokens = _issue_tokens(session, user, tenant, membership.role, container, response, request)
    await session.commit()
    return _auth_response(user, tenant, membership.role, tokens)


def _refresh_value(payload: RefreshRequest, request: Request, container: Container) -> str:
    token = payload.refresh_token or request.cookies.get(container.settings.refresh_cookie_name)
    if not token:
        raise ApiError(401, "invalid_token", "missing refresh token")
    return token


async def _revoke_all_refresh_tokens(session: AsyncSession, user_id: uuid.UUID) -> None:
    rows = (
        await session.execute(
            select(RefreshToken).where(
                RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None)
            )
        )
    ).scalars()
    now = datetime.now(UTC)
    for row in rows:
        row.revoked_at = now


@router.post("/refresh", response_model=TokenPair)
async def refresh(
    payload: RefreshRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
    container: Container = Depends(get_container),
) -> TokenPair:
    token = _refresh_value(payload, request, container)
    try:
        claims = decode_token(token, expected_type="refresh", settings=container.settings)
    except ValueError:
        raise ApiError(401, "invalid_token", "invalid or expired refresh token") from None
    user = await session.get(User, claims.user_id)
    if user is None or not user.is_active or claims.version != user.token_version:
        raise ApiError(401, "invalid_token", "session has been revoked")
    record = await session.get(RefreshToken, claims.jti)
    if record is None:
        raise ApiError(401, "invalid_token", "refresh token is not registered")
    if record.revoked_at is not None:
        if record.replaced_by:
            # Re-use of a rotated token means the token likely leaked.
            await _revoke_all_refresh_tokens(session, user.id)
            user.token_version += 1
            await record_audit(
                session,
                action="auth.refresh_reuse_detected",
                tenant_id=claims.tenant_id,
                actor_id=str(user.id),
                target_type="user",
                target_id=str(user.id),
                request_id=getattr(request.state, "request_id", None),
                detail={"jti": claims.jti},
            )
            await session.commit()
        raise ApiError(401, "invalid_token", "refresh token has been rotated or revoked")
    if as_utc(record.expires_at) <= datetime.now(UTC):
        raise ApiError(401, "invalid_token", "refresh token expired")
    membership = await _load_membership(session, claims.tenant_id, claims.user_id)
    tenant = await session.get(Tenant, claims.tenant_id)
    if tenant is None:
        raise ApiError(401, "invalid_token", "tenant no longer exists")

    record.revoked_at = datetime.now(UTC)
    tokens = _issue_tokens(session, user, tenant, membership.role, container, response, request)
    new_claims = decode_token(
        tokens.refresh_token, expected_type="refresh", settings=container.settings
    )
    record.replaced_by = new_claims.jti
    await session.commit()
    return tokens


@router.post("/logout", status_code=204)
async def logout(
    payload: LogoutRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
    container: Container = Depends(get_container),
) -> Response:
    token = payload.refresh_token or request.cookies.get(container.settings.refresh_cookie_name)
    if token:
        try:
            claims = decode_token(token, expected_type="refresh", settings=container.settings)
        except ValueError:
            claims = None
        if claims is not None:
            user = await session.get(User, claims.user_id)
            if user is not None:
                await _revoke_all_refresh_tokens(session, user.id)
                user.token_version += 1
                await session.commit()
    response.delete_cookie(container.settings.refresh_cookie_name, path="/api/v1/auth")
    response.status_code = 204
    return response


@router.get("/me", response_model=MeResponse)
async def me(
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MeResponse:
    rows = (
        await session.execute(
            select(Membership, Tenant)
            .join(Tenant, Tenant.id == Membership.tenant_id)
            .where(Membership.user_id == principal.user_id)
            .order_by(Membership.created_at.asc())
        )
    ).all()
    memberships = [_summary(tenant, membership.role) for membership, tenant in rows]
    current = next((m for m in memberships if m.id == principal.tenant_id), None)
    if current is None:
        raise ApiError(403, "not_a_member", "no access to this tenant")
    return MeResponse(
        user=UserOut(id=principal.user_id, email=principal.email, name=principal.name),
        tenant_id=principal.tenant_id,
        tenant_name=current.name,
        role=principal.role,
        memberships=memberships,
    )


@router.post("/switch-tenant", response_model=TokenPair)
async def switch_tenant(
    payload: SwitchTenantRequest,
    request: Request,
    response: Response,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
    container: Container = Depends(get_container),
) -> TokenPair:
    membership = await _load_membership(session, payload.tenant_id, principal.user_id)
    tenant = await session.get(Tenant, payload.tenant_id)
    user = await session.get(User, principal.user_id)
    if tenant is None or user is None:
        raise ApiError(404, "not_found", "tenant not found")
    tokens = _issue_tokens(session, user, tenant, membership.role, container, response, request)
    await session.commit()
    return tokens


def _member_out(membership: Membership, user: User) -> MemberOut:
    return MemberOut(
        user_id=user.id,
        email=user.email,
        name=user.name,
        role=membership.role,
        created_at=membership.created_at.isoformat() if membership.created_at else None,
    )


@router.get("/members", response_model=list[MemberOut])
async def list_members(
    principal: Principal = Depends(require_role("viewer")),
    session: AsyncSession = Depends(get_session),
) -> list[MemberOut]:
    rows = (
        await session.execute(
            select(Membership, User)
            .join(User, User.id == Membership.user_id)
            .where(Membership.tenant_id == principal.tenant_id)
            .order_by(Membership.created_at.asc())
        )
    ).all()
    return [_member_out(membership, user) for membership, user in rows]


@router.post("/invite", response_model=InviteResponse, status_code=201)
async def invite(
    payload: InviteRequest,
    request: Request,
    principal: Principal = Depends(require_role("admin")),
    session: AsyncSession = Depends(get_session),
    container: Container = Depends(get_container),
) -> InviteResponse:
    email = payload.email.lower()
    user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is not None:
        existing = await session.get(Membership, (principal.tenant_id, user.id))
        if existing is not None:
            raise ApiError(409, "already_member", "user is already a member of this workspace")
    pending = (
        await session.execute(
            select(Invitation).where(
                Invitation.tenant_id == principal.tenant_id,
                Invitation.email == email,
                Invitation.accepted_at.is_(None),
                Invitation.revoked_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if pending is not None and as_utc(pending.expires_at) > datetime.now(UTC):
        raise ApiError(409, "invite_pending", "an invitation is already pending for this email")

    token = new_invite_token()
    expires_at = datetime.now(UTC) + timedelta(seconds=container.settings.invite_ttl_seconds)
    invitation = Invitation(
        tenant_id=principal.tenant_id,
        email=email,
        role=payload.role,
        token_hash=_hash_lookup(token),
        invited_by=principal.user_id,
        expires_at=expires_at,
    )
    session.add(invitation)
    await session.flush()
    await record_audit(
        session,
        action="member.invited",
        tenant_id=principal.tenant_id,
        actor_id=str(principal.user_id),
        target_type="invitation",
        target_id=str(invitation.id),
        request_id=getattr(request.state, "request_id", None),
        detail={"role": payload.role, "email": email},
    )
    await session.commit()
    invite_url = f"{container.settings.public_base_url.rstrip('/')}/admin/#/invite/{token}"
    return InviteResponse(
        invite_id=invitation.id,
        email=email,
        role=payload.role,
        expires_at=expires_at,
        invite_url=invite_url,
        invite_token=token if container.settings.invite_return_token else None,
        note="邀请需要对方确认后才会加入工作区",
    )


@router.get("/invitations/{token}", response_model=InvitationInfo)
async def invitation_info(
    token: str,
    session: AsyncSession = Depends(get_session),
) -> InvitationInfo:
    invitation = (
        await session.execute(
            select(Invitation).where(Invitation.token_hash == _hash_lookup(token))
        )
    ).scalar_one_or_none()
    if invitation is None or invitation.revoked_at is not None:
        raise ApiError(404, "invite_not_found", "invitation not found")
    tenant = await session.get(Tenant, invitation.tenant_id)
    if tenant is None:
        raise ApiError(404, "invite_not_found", "workspace no longer exists")
    local, _, domain = invitation.email.partition("@")
    masked = f"{local[:1]}***@{domain}" if domain else "***"
    return InvitationInfo(
        tenant_name=tenant.name,
        email=masked,
        role=invitation.role,
        expires_at=invitation.expires_at,
        expired=as_utc(invitation.expires_at) <= datetime.now(UTC),
    )


@router.post("/invitations/{token}/accept", response_model=MemberOut)
async def accept_invitation(
    token: str,
    request: Request,
    principal: Principal = Depends(get_principal),
    session: AsyncSession = Depends(get_session),
) -> MemberOut:
    invitation = await _load_invitation(session, token)
    user = await session.get(User, principal.user_id)
    if user is None:
        raise ApiError(401, "invalid_token", "user not found")
    if invitation.email != user.email.lower():
        raise ApiError(403, "invite_email_mismatch", "invitation belongs to another email")
    existing = await session.get(Membership, (invitation.tenant_id, user.id))
    if existing is not None:
        raise ApiError(409, "already_member", "user is already a member of this workspace")
    membership = Membership(tenant_id=invitation.tenant_id, user_id=user.id, role=invitation.role)
    session.add(membership)
    invitation.accepted_at = datetime.now(UTC)
    await record_audit(
        session,
        action="member.joined",
        tenant_id=invitation.tenant_id,
        actor_id=str(user.id),
        target_type="user",
        target_id=str(user.id),
        request_id=getattr(request.state, "request_id", None),
        detail={"role": invitation.role},
    )
    await session.commit()
    return _member_out(membership, user)


@router.patch("/members/{user_id}", response_model=MemberOut)
async def update_member(
    user_id: uuid.UUID,
    payload: MemberUpdateRequest,
    request: Request,
    principal: Principal = Depends(require_role("admin")),
    session: AsyncSession = Depends(get_session),
) -> MemberOut:
    membership = await session.get(Membership, (principal.tenant_id, user_id))
    if membership is None:
        raise ApiError(404, "not_found", "member not found")
    user = await session.get(User, user_id)
    if user is None:
        raise ApiError(404, "not_found", "member not found")
    if principal.role != "owner" and (membership.role == "owner" or payload.role == "owner"):
        raise ApiError(403, "forbidden", "only owners can manage owner roles")
    if membership.role == "owner" and payload.role != "owner":
        owners = (
            await session.execute(
                select(func.count())
                .select_from(Membership)
                .where(Membership.tenant_id == principal.tenant_id, Membership.role == "owner")
            )
        ).scalar_one()
        if owners <= 1:
            raise ApiError(409, "last_owner", "workspace must keep at least one owner")
    previous = membership.role
    membership.role = payload.role
    await record_audit(
        session,
        action="member.role_changed",
        tenant_id=principal.tenant_id,
        actor_id=str(principal.user_id),
        target_type="user",
        target_id=str(user_id),
        request_id=getattr(request.state, "request_id", None),
        detail={"from": previous, "to": payload.role},
    )
    await session.commit()
    return _member_out(membership, user)


@router.get("/roles")
async def roles(principal: Principal = Depends(get_principal)) -> dict[str, int]:
    return ROLE_RANK
