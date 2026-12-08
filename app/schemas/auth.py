from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from app.schemas.common import ORMModel, TokenPair

SLUG_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{1,48}[a-z0-9])?$")


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    name: str | None = Field(default=None, max_length=120)
    tenant_name: str | None = Field(default=None, min_length=1, max_length=120)
    tenant_slug: str | None = Field(default=None, min_length=2, max_length=50)
    invite_token: str | None = Field(default=None, max_length=200)

    @field_validator("tenant_slug")
    @classmethod
    def _slug_format(cls, v: str | None) -> str | None:
        if v is not None and not SLUG_RE.match(v):
            raise ValueError("slug must be lowercase letters, digits or hyphens")
        return v

    @model_validator(mode="after")
    def _require_tenant_or_invite(self) -> RegisterRequest:
        if not self.invite_token and not self.tenant_name:
            raise ValueError("tenant_name is required unless invite_token is supplied")
        return self


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str | None = None


class LogoutRequest(BaseModel):
    refresh_token: str | None = None
    all_devices: bool = False


class SwitchTenantRequest(BaseModel):
    tenant_id: uuid.UUID


class InviteRequest(BaseModel):
    email: EmailStr
    role: Literal["admin", "agent", "viewer"] = "agent"


class MemberUpdateRequest(BaseModel):
    role: Literal["owner", "admin", "agent", "viewer"]


class TenantSummary(ORMModel):
    id: uuid.UUID
    name: str
    slug: str
    plan: str
    role: str


class UserOut(ORMModel):
    id: uuid.UUID
    email: str
    name: str | None


class MeResponse(BaseModel):
    user: UserOut
    tenant_id: uuid.UUID
    tenant_name: str
    role: str
    memberships: list[TenantSummary]


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    name: str | None
    role: str
    created_at: str | None = None


class InviteResponse(BaseModel):
    invite_id: uuid.UUID
    email: str
    role: str
    expires_at: datetime
    invite_url: str
    # Demo/dev convenience: with no mail transport configured the caller has
    # to receive the link somehow. Production deployments should email it and
    # set TP_INVITE_RETURN_TOKEN=false.
    invite_token: str | None = None
    note: str | None = None


class InvitationInfo(BaseModel):
    tenant_name: str
    email: str
    role: str
    expires_at: datetime
    expired: bool


class AuthResponse(BaseModel):
    tokens: TokenPair
    tenant: TenantSummary
    user: UserOut
