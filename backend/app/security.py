"""Security primitives: Argon2id hashing, HS256 JWT, CSRF/Origin guard, rate limiters, sanitizers."""

from __future__ import annotations

import datetime
import hashlib
import hmac
import re
import secrets
import threading
from collections import defaultdict
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import HTTPException, Request, Response, status

from app.config import settings, utc_now

_ph = PasswordHasher()

ACCESS_COOKIE = "tdg_access"
REFRESH_COOKIE = "tdg_refresh"
CSRF_COOKIE = "tdg_csrf"
CSRF_HEADER = "x-csrf-token"

_DANGEROUS_HTML_RE = re.compile(r"[<>]")


def validate_password_strength(password: str) -> None:
    """Reject empty, whitespace-only, short (<8), or >72-char passwords BEFORE Argon2id (anti-DoS)."""
    if not isinstance(password, str) or len(password) < 8 or len(password) > 72:
        raise ValueError("Password must be between 8 and 72 characters")
    if not password.strip():
        raise ValueError("Password cannot be whitespace-only")
    has_alpha = any(c.isalpha() for c in password)
    has_digit = any(c.isdigit() for c in password)
    if not (has_alpha and has_digit):
        raise ValueError("Password must include both letters and digits")


def hash_password(password: str) -> str:
    validate_password_strength(password)
    return _ph.hash(password)


def verify_password(password_hash: str, plain: str) -> bool:
    if not plain or len(plain) > 72:
        return False
    try:
        return _ph.verify(password_hash, plain)
    except (VerifyMismatchError, Exception):
        return False


def mint_jwt(
    *,
    user_id: str,
    workspace_id: str,
    role: str,
    token_version: int,
    token_type: str = "access",
    ttl_seconds: int | None = None,
) -> str:
    now = utc_now()
    ttl = ttl_seconds if ttl_seconds is not None else (
        settings.access_token_ttl_seconds if token_type == "access" else settings.refresh_token_ttl_seconds
    )
    payload = {
        "sub": user_id,
        "wid": workspace_id,
        "role": role,
        "tv": token_version,
        "typ": token_type,
        "jti": secrets.token_hex(16),
        "iat": int(now.timestamp()),
        "exp": int((now + datetime.timedelta(seconds=ttl)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_jwt(token: str) -> dict[str, Any]:
    """Strict HS256-only JWT decode; rejects alg:none, tampered payloads, wrong secret, and expired tokens."""
    if not token or not isinstance(token, str):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing authentication token")
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "HS256":
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token algorithm")
        now_ts = int(utc_now().timestamp())
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=["HS256"],
            options={"require": ["sub", "wid", "role", "tv", "exp"], "verify_exp": False},
        )
        if int(payload["exp"]) <= now_ts:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired")
        return payload
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication token")


def set_auth_cookies(
    response: Response,
    *,
    user_id: str,
    workspace_id: str,
    role: str,
    token_version: int,
) -> str:
    access = mint_jwt(user_id=user_id, workspace_id=workspace_id, role=role, token_version=token_version, token_type="access")
    refresh = mint_jwt(user_id=user_id, workspace_id=workspace_id, role=role, token_version=token_version, token_type="refresh")
    csrf = secrets.token_urlsafe(32)
    secure = settings.cookie_secure

    response.set_cookie(
        key=ACCESS_COOKIE,
        value=access,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
        max_age=settings.access_token_ttl_seconds,
    )
    response.set_cookie(
        key=REFRESH_COOKIE,
        value=refresh,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
        max_age=settings.refresh_token_ttl_seconds,
    )
    response.set_cookie(
        key=CSRF_COOKIE,
        value=csrf,
        httponly=False,
        secure=secure,
        samesite="lax",
        path="/",
        max_age=settings.refresh_token_ttl_seconds,
    )
    return csrf


def clear_auth_cookies(response: Response) -> None:
    for cname in (ACCESS_COOKIE, REFRESH_COOKIE, CSRF_COOKIE):
        response.set_cookie(
            key=cname,
            value="",
            httponly=(cname != CSRF_COOKIE),
            secure=settings.cookie_secure,
            samesite="lax",
            path="/",
            max_age=0,
        )


def sanitize_redirect_path(target: str | None) -> str:
    """Prevent Open Redirect: only allow single-slash relative in-app paths."""
    if not target or not isinstance(target, str):
        return "/audits"
    s = target.strip()
    if not s.startswith("/"):
        return "/audits"
    if len(s) >= 2 and s[1] in ("/", "\\"):
        return "/audits"
    low = s.lower()
    if "://" in low or "javascript:" in low or "data:" in low or "\r" in s or "\n" in s or "\\" in s:
        return "/audits"
    return s


def sanitize_search_query(q: str | None, max_len: int = 100) -> str:
    if not q:
        return ""
    cleaned = q.replace("\x00", "").replace("\r", " ").replace("\n", " ").strip()
    return cleaned[:max_len]


def reject_dangerous_html(val: str, field_name: str = "field") -> str:
    if _DANGEROUS_HTML_RE.search(val):
        raise ValueError(f"{field_name} must not contain '<' or '>' HTML tags")
    return val.replace("\x00", "").strip()


def verify_csrf_and_origin(request: Request) -> None:
    """Verify Origin allowlist & Double-Submit CSRF token on authenticated state-changing requests."""
    if request.method.upper() in ("GET", "HEAD", "OPTIONS"):
        return

    origin = request.headers.get("origin")
    if origin:
        norm_origin = origin.strip().rstrip("/")
        if norm_origin not in settings.allowed_origin_set:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cross-origin write request blocked")

    cookie_csrf = request.cookies.get(CSRF_COOKIE) or ""
    header_csrf = request.headers.get(CSRF_HEADER) or ""
    if not cookie_csrf or not header_csrf or not hmac.compare_digest(cookie_csrf, header_csrf):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing or invalid CSRF token")


def verify_mor_hmac_signature(raw_body: bytes, signature_header: str | None) -> bool:
    secret = settings.mor_webhook_secret
    if not secret or not signature_header:
        return False
    sig = signature_header.strip()
    if sig.lower().startswith("sha256="):
        sig = sig[7:].strip()
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig)


class SlidingWindowLimiter:
    """Thread-safe in-memory sliding-window limiter using injectable utc_now()."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._login_fails: dict[str, list[float]] = defaultdict(list)
        self._trial_regs: dict[str, list[float]] = defaultdict(list)

    def reset(self) -> None:
        with self._lock:
            self._login_fails.clear()
            self._trial_regs.clear()

    def is_login_blocked(self, email: str, window_seconds: int = 900, max_fails: int = 5) -> bool:
        key = email.strip().lower()
        now_ts = utc_now().timestamp()
        with self._lock:
            arr = [t for t in self._login_fails[key] if now_ts - t < window_seconds]
            self._login_fails[key] = arr
            return len(arr) >= max_fails

    def record_login_failure(self, email: str, window_seconds: int = 900, max_fails: int = 5) -> bool:
        """Record failure and return True if now rate-limited (429)."""
        key = email.strip().lower()
        now_ts = utc_now().timestamp()
        with self._lock:
            arr = [t for t in self._login_fails[key] if now_ts - t < window_seconds]
            arr.append(now_ts)
            self._login_fails[key] = arr
            return len(arr) >= max_fails

    def clear_login_failures(self, email: str) -> None:
        with self._lock:
            self._login_fails.pop(email.strip().lower(), None)

    def check_and_record_trial_registration(
        self, ip: str, device_token: str | None, window_seconds: int = 86400, max_regs: int = 3
    ) -> bool:
        """Return True if allowed, False if free-trial abuse limit exceeded."""
        key = f"{ip.strip()}:{(device_token or 'anon').strip()}"
        now_ts = utc_now().timestamp()
        with self._lock:
            arr = [t for t in self._trial_regs[key] if now_ts - t < window_seconds]
            if len(arr) >= max_regs:
                self._trial_regs[key] = arr
                return False
            arr.append(now_ts)
            self._trial_regs[key] = arr
            return True


rate_limiter = SlidingWindowLimiter()
