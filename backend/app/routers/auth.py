"""Authentication endpoints with Argon2id, HttpOnly JWT, anti-enumeration, rate-limit, & anti-open-redirect."""

from __future__ import annotations

from typing import Literal
import re

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.deps import AuthContext, get_auth_context, get_raw_db
from app.models import SubscriptionQuota, User, Workspace
from app.security import (
    clear_auth_cookies,
    hash_password,
    rate_limiter,
    reject_dangerous_html,
    sanitize_redirect_path,
    set_auth_cookies,
    validate_password_strength,
    verify_password,
)
from app.services.quota_service import PLAN_CATALOG, current_period_ym

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


class RegisterRequest(BaseModel):
    # Strict allowlist: reject mass-assignment of plan_tier, audits_limit, role, etc.
    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=5, max_length=254)
    password: str = Field(..., min_length=8, max_length=72)
    workspace_name: str = Field(..., min_length=2, max_length=100)
    billing_region: Literal["INTL_USD", "CN_CNY"] = "INTL_USD"
    locale: Literal["en", "zh-CN"] = "en"
    terms_accepted: Literal[True]
    device_token: str | None = Field(default=None, max_length=128)
    redirect: str | None = None

    @field_validator("email")
    @classmethod
    def _v_email(cls, v: str) -> str:
        s = v.strip()
        if not _EMAIL_RE.match(s):
            raise ValueError("Invalid email address format")
        return s

    @field_validator("password")
    @classmethod
    def _v_pw(cls, v: str) -> str:
        validate_password_strength(v)
        return v

    @field_validator("workspace_name")
    @classmethod
    def _v_ws(cls, v: str) -> str:
        return reject_dangerous_html(v, "workspace_name")


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=1, max_length=72)
    redirect: str | None = None

    @field_validator("email")
    @classmethod
    def _v_email(cls, v: str) -> str:
        s = v.strip()
        if not _EMAIL_RE.match(s):
            raise ValueError("Invalid email address format")
        return s

    @field_validator("password")
    @classmethod
    def _v_pw(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Password cannot be blank")
        return v


class LocaleUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    locale: Literal["en", "zh-CN"]


def _client_ip(request: Request) -> str:
    """Resolve client IP trusting X-Forwarded-For ONLY when immediate peer is a configured trusted proxy."""
    peer_ip = request.client.host if request.client else "127.0.0.1"
    if peer_ip in settings.trusted_proxy_ip_set:
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            first = fwd.split(",")[0].strip()
            if first:
                return first
    return peer_ip


def _user_dto(user: User, ws: Workspace) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "role": user.role,
        "locale": user.locale,
        "workspace": {
            "id": ws.id,
            "name": ws.name,
            "billing_region": ws.billing_region,
            "plan_tier": ws.plan_tier,
            "retention_days": ws.retention_days,
        },
    }


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(
    body: RegisterRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_raw_db),
) -> dict:
    email_norm = body.email.strip().lower()
    existing = db.execute(
        select(User)
        .where(func.lower(User.email) == email_norm)
        .execution_options(allow_system_bypass=True)
    ).scalars().first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "EMAIL_ALREADY_REGISTERED", "message": "Email is already registered"},
        )

    ip = _client_ip(request)
    if not rate_limiter.check_and_record_trial_registration(ip, body.device_token):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "FREE_TRIAL_LIMIT_REACHED", "message": "Free trial registration limit reached for this device/network"},
        )

    ws = Workspace(
        name=body.workspace_name,
        billing_region=body.billing_region,
        plan_tier="FREE",
        retention_days=7,
    )
    db.add(ws)
    db.flush()

    user = User(
        workspace_id=ws.id,
        email=email_norm,
        password_hash=hash_password(body.password),
        role="ADMIN",
        locale=body.locale,
        token_version=1,
    )
    db.add(user)

    free_spec = PLAN_CATALOG["FREE"]
    quota = SubscriptionQuota(
        workspace_id=ws.id,
        period_ym=current_period_ym(),
        audits_used=0,
        audits_limit=free_spec["audits_limit"],
        l2_pages_used=0,
        l2_pages_limit=free_spec["l2_pages_limit"],
        seats_limit=free_spec["seats_limit"],
    )
    db.add(quota)
    db.commit()

    csrf = set_auth_cookies(
        response,
        user_id=user.id,
        workspace_id=ws.id,
        role=user.role,
        token_version=user.token_version,
    )
    return {
        "user": _user_dto(user, ws),
        "csrf_token": csrf,
        "redirect": sanitize_redirect_path(body.redirect),
    }


@router.post("/login")
def login(
    body: LoginRequest,
    response: Response,
    db: Session = Depends(get_raw_db),
) -> dict:
    email_norm = body.email.strip().lower()
    if rate_limiter.is_login_blocked(email_norm):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "LOGIN_RATE_LIMITED", "message": "Too many failed attempts. Please retry after 15 minutes."},
        )

    user = db.execute(
        select(User)
        .where(func.lower(User.email) == email_norm)
        .execution_options(allow_system_bypass=True)
    ).scalars().first()

    # Uniform anti-enumeration check: identical 401 code & message whether user exists or password mismatches
    if user is None or not verify_password(user.password_hash, body.password):
        blocked = rate_limiter.record_login_failure(email_norm)
        if blocked:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={"code": "LOGIN_RATE_LIMITED", "message": "Too many failed attempts. Please retry after 15 minutes."},
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_CREDENTIALS", "message": "Invalid email or password"},
        )

    rate_limiter.clear_login_failures(email_norm)
    ws = db.execute(select(Workspace).where(Workspace.id == user.workspace_id)).scalars().first()
    assert ws is not None

    csrf = set_auth_cookies(
        response,
        user_id=user.id,
        workspace_id=ws.id,
        role=user.role,
        token_version=user.token_version,
    )
    return {
        "user": _user_dto(user, ws),
        "csrf_token": csrf,
        "redirect": sanitize_redirect_path(body.redirect),
    }


@router.post("/logout")
def logout(
    response: Response,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict:
    # Revoke all existing tokens server-side by bumping token_version
    user = db.execute(
        select(User)
        .where(User.id == ctx.user.id, User.workspace_id == ctx.workspace.id)
        .execution_options(allow_system_bypass=True)
    ).scalars().first()
    if user is not None:
        user.token_version += 1
        db.commit()
    clear_auth_cookies(response)
    return {"ok": True}


@router.get("/me")
def me(ctx: AuthContext = Depends(get_auth_context)) -> dict:
    return {"user": _user_dto(ctx.user, ctx.workspace)}


@router.patch("/locale")
def update_locale(
    body: LocaleUpdateRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict:
    """Switch UI language ONLY; never alters workspace.billing_region or pricing."""
    db.info["workspace_id"] = ctx.workspace.id
    user = db.execute(select(User).where(User.id == ctx.user.id)).scalars().first()
    if user is not None:
        user.locale = body.locale
        db.commit()
        ctx.user.locale = body.locale
    return {"user": _user_dto(ctx.user, ctx.workspace)}
