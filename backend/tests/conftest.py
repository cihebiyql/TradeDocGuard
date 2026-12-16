"""Shared pytest fixtures for isolated real SQLite WAL databases, isolated storage roots, and CSRF helpers."""

from __future__ import annotations

import datetime
from pathlib import Path
from typing import Any, Generator

import pytest
from fastapi.testclient import TestClient

from app.config import set_clock_provider, settings
from app.main import create_app
from app.models import User
from app.security import CSRF_COOKIE, hash_password, rate_limiter

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN_ROOT = REPO_ROOT / "fixtures" / "golden"


class AuthedClient:
    """Thin wrapper over FastAPI TestClient that automatically forwards Double-Submit CSRF cookie header."""

    def __init__(self, app: Any) -> None:
        self.client = TestClient(app)

    def _headers(self, extra: dict[str, str] | None = None, *, include_csrf: bool = True) -> dict[str, str]:
        h: dict[str, str] = {}
        if include_csrf:
            tok = self.client.cookies.get(CSRF_COOKIE)
            if tok:
                h["X-CSRF-Token"] = tok
        if extra:
            h.update(extra)
        return h

    def get(self, url: str, **kwargs: Any) -> Any:
        return self.client.get(url, **kwargs)

    def post(self, url: str, *, include_csrf: bool = True, headers: dict[str, str] | None = None, **kwargs: Any) -> Any:
        return self.client.post(url, headers=self._headers(headers, include_csrf=include_csrf), **kwargs)

    def patch(self, url: str, *, include_csrf: bool = True, headers: dict[str, str] | None = None, **kwargs: Any) -> Any:
        return self.client.patch(url, headers=self._headers(headers, include_csrf=include_csrf), **kwargs)

    def delete(self, url: str, *, include_csrf: bool = True, headers: dict[str, str] | None = None, **kwargs: Any) -> Any:
        return self.client.delete(url, headers=self._headers(headers, include_csrf=include_csrf), **kwargs)

    def close(self) -> None:
        self.client.close()


@pytest.fixture()
def isolated_app(tmp_path: Path) -> Generator[Any, None, None]:
    """Fresh SQLite WAL database + isolated storage directory per test; resets clock & rate limiters."""
    rate_limiter.reset()
    set_clock_provider(lambda: datetime.datetime(2026, 12, 14, 12, 0, 0, tzinfo=datetime.timezone.utc))
    orig_mor_key = settings.mor_api_key
    orig_mor_checkout_url = settings.mor_checkout_base_url
    orig_mor_secret = settings.mor_webhook_secret
    orig_l2_key = settings.l2_vision_api_key
    orig_l2_endpoint = settings.l2_vision_endpoint
    orig_l2_model = settings.l2_vision_model
    orig_l2_protocol = settings.l2_vision_protocol
    orig_l2_local_tess = settings.l2_enable_local_tesseract
    orig_storage = settings.storage_root
    orig_env = settings.env
    orig_cookie_secure = settings.cookie_secure
    orig_allowed_origins = settings.allowed_origins
    orig_trusted_proxies = settings.trusted_proxy_ips
    orig_disable_bg = settings.disable_bg_maintenance
    orig_parse_timeout = settings.parse_timeout_seconds
    orig_jwt_secret = settings.jwt_secret

    settings.mor_api_key = ""
    settings.mor_checkout_base_url = ""
    settings.mor_webhook_secret = ""
    settings.l2_vision_api_key = ""
    settings.env = "test"
    settings.disable_bg_maintenance = True

    db_file = tmp_path / "test_tdg.db"
    storage_dir = tmp_path / "storage"
    storage_dir.mkdir(parents=True, exist_ok=True)
    app = create_app(database_url=f"sqlite:///{db_file.as_posix()}", storage_root=str(storage_dir))
    app.state.db_file = db_file
    app.state.storage_dir = storage_dir
    try:
        yield app
    finally:
        app.state.engine.dispose()
        set_clock_provider(None)
        rate_limiter.reset()
        settings.mor_api_key = orig_mor_key
        settings.mor_checkout_base_url = orig_mor_checkout_url
        settings.mor_webhook_secret = orig_mor_secret
        settings.l2_vision_api_key = orig_l2_key
        settings.l2_vision_endpoint = orig_l2_endpoint
        settings.l2_vision_model = orig_l2_model
        settings.l2_vision_protocol = orig_l2_protocol
        settings.l2_enable_local_tesseract = orig_l2_local_tess
        settings.storage_root = orig_storage
        settings.env = orig_env
        settings.cookie_secure = orig_cookie_secure
        settings.allowed_origins = orig_allowed_origins
        settings.trusted_proxy_ips = orig_trusted_proxies
        settings.disable_bg_maintenance = orig_disable_bg
        settings.parse_timeout_seconds = orig_parse_timeout
        settings.jwt_secret = orig_jwt_secret


def register_user(
    app: Any,
    *,
    email: str = "admin@nova-export.test",
    password: str = "TradePass2026!",
    workspace_name: str = "Nova Export Ltd",
    billing_region: str = "INTL_USD",
    device_token: str | None = None,
) -> tuple[AuthedClient, dict[str, Any]]:
    ac = AuthedClient(app)
    resp = ac.post(
        "/api/v1/auth/register",
        include_csrf=False,
        json={
            "email": email,
            "password": password,
            "workspace_name": workspace_name,
            "billing_region": billing_region,
            "terms_accepted": True,
            "device_token": device_token or f"dev-{email}",
        },
    )
    assert resp.status_code == 201, resp.text
    return ac, resp.json()


def add_member_and_login(
    app: Any,
    *,
    workspace_id: str,
    email: str = "member@nova-export.test",
    password: str = "MemberPass2026!",
) -> tuple[AuthedClient, dict[str, Any]]:
    db = app.state.session_factory()
    try:
        u = User(
            workspace_id=workspace_id,
            email=email.lower(),
            password_hash=hash_password(password),
            role="MEMBER",
            locale="en",
            token_version=1,
        )
        db.add(u)
        db.commit()
    finally:
        db.close()

    ac = AuthedClient(app)
    resp = ac.post("/api/v1/auth/login", include_csrf=False, json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return ac, resp.json()


def upload_golden_case(ac: AuthedClient, audit_id: str, case_dir: str, files: list[tuple[str, str]]) -> list[dict[str, Any]]:
    uploaded = []
    for fname, dtype in files:
        p = GOLDEN_ROOT / case_dir / fname
        resp = ac.post(
            f"/api/v1/audits/{audit_id}/documents",
            files={"file": (fname, p.read_bytes(), "application/octet-stream")},
            data={"doc_type": dtype},
        )
        assert resp.status_code == 201, resp.text
        uploaded.append(resp.json())
    return uploaded
