"""Application configuration with strict production validation and graceful external-credential degradation."""

from __future__ import annotations

import datetime
import os
import re
import secrets
from pathlib import Path
from typing import Any, Callable

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_EPHEMERAL_JWT_SECRETS: set[str] = set()


def _default_utc_now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _generate_ephemeral_jwt_secret() -> str:
    secret = secrets.token_urlsafe(48)
    _EPHEMERAL_JWT_SECRETS.add(secret)
    return secret


def _is_absolute_storage_path(raw: str) -> bool:
    s = (raw or "").strip()
    if not s:
        return False
    if Path(s).is_absolute():
        return True
    # Accept POSIX absolute paths (e.g. '/var/lib/tradedocguard/storage') even when validated on Windows
    if s.startswith("/") and not s.startswith("//") and not s.startswith("/."):
        return True
    return False


def _is_sqlite_url_absolute(url: str) -> bool:
    s = (url or "").strip()
    if not s.lower().startswith("sqlite"):
        return True
    m = re.match(r"^sqlite(?:\+[a-z0-9_]+)?:///(.*)$", s, re.IGNORECASE)
    if not m:
        return False
    db_part = m.group(1)
    if not db_part or db_part == ":memory:" or db_part.startswith((".", "file::memory:")):
        return False
    # POSIX absolute path: sqlite:////var/lib/... -> db_part starts with '/'
    if db_part.startswith("/") and not db_part.startswith("/."):
        return True
    # Windows absolute path: sqlite:///C:/... or sqlite:///D:\...
    if re.match(r"^[A-Za-z]:[\\/]", db_part):
        return True
    return False


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TDG_", env_file=".env", extra="ignore")

    app_name: str = "TradeDocGuard API"
    env: str = "development"
    database_url: str = "sqlite:///./data/tradedocguard.db"
    storage_root: str = "./data/storage"
    jwt_secret: str = Field(default_factory=_generate_ephemeral_jwt_secret)
    jwt_algorithm: str = "HS256"
    access_token_ttl_seconds: int = 3600
    refresh_token_ttl_seconds: int = 86400 * 7
    cookie_secure: bool = False
    allowed_origins: str = "http://127.0.0.1:3000,http://localhost:3000,http://127.0.0.1:8000,http://testserver"
    trusted_proxy_ips: str = "127.0.0.1,::1"

    # External optional providers (empty => graceful offline/reservation fallback, never 500)
    mor_api_key: str = ""
    mor_checkout_base_url: str = ""
    mor_webhook_secret: str = ""
    l2_vision_api_key: str = ""
    l2_vision_endpoint: str = "https://api.minimaxi.com/anthropic/v1/messages"
    l2_vision_model: str = "MiniMax-M3.1-Flash"
    l2_vision_protocol: str = "anthropic"
    l2_enable_local_tesseract: bool = True

    max_parse_workers: int = 2
    parse_timeout_seconds: int = 90
    disable_bg_maintenance: bool = False
    max_file_bytes: int = 20 * 1024 * 1024
    max_docs_per_audit: int = 4
    max_pages_per_audit: int = 30

    @property
    def allowed_origin_set(self) -> set[str]:
        return {o.strip().rstrip("/") for o in self.allowed_origins.split(",") if o.strip()}

    @property
    def trusted_proxy_ip_set(self) -> set[str]:
        return {ip.strip() for ip in self.trusted_proxy_ips.split(",") if ip.strip()}

    @property
    def is_jwt_secret_explicit(self) -> bool:
        if self.jwt_secret in _EPHEMERAL_JWT_SECRETS:
            return False
        return bool(self.jwt_secret and self.jwt_secret.strip())

    @property
    def storage_path(self) -> Path:
        p = Path(self.storage_root).resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p

    def l2_vision_config(self) -> dict[str, Any]:
        """Return picklable L2 OCR/Vision adapter runtime configuration (never logs or leaks secrets)."""
        return {
            "api_key": self.l2_vision_api_key.strip(),
            "endpoint": self.l2_vision_endpoint.strip(),
            "model": self.l2_vision_model.strip(),
            "protocol": self.l2_vision_protocol.strip(),
            "enable_local_tesseract": bool(self.l2_enable_local_tesseract),
            "timeout_seconds": float(min(self.parse_timeout_seconds, 60)),
        }

    def validate_production_config(
        self,
        *,
        database_url: str | None = None,
        storage_root: str | None = None,
    ) -> None:
        """Fail-fast guard for production and staging deployments (P0-14 & D-03)."""
        env_norm = self.env.strip().lower()
        if env_norm not in ("production", "staging"):
            return
        errors: list[str] = []
        env_secret = os.environ.get("TDG_JWT_SECRET", "").strip()
        if not self.is_jwt_secret_explicit and not env_secret:
            errors.append(f"TDG_JWT_SECRET must be explicitly set in {env_norm}")
        elif len(self.jwt_secret.strip()) < 32:
            errors.append(f"TDG_JWT_SECRET must be at least 32 characters in {env_norm}")
        if not self.cookie_secure:
            errors.append(f"TDG_COOKIE_SECURE must be true in {env_norm}")
        origins = self.allowed_origin_set
        if not origins or "*" in origins or not all(o.lower().startswith("https://") for o in origins):
            errors.append(
                f"TDG_ALLOWED_ORIGINS must contain only explicit https:// origins (no http:// or *) in {env_norm}"
            )
        eff_storage = storage_root if storage_root is not None else self.storage_root
        if not _is_absolute_storage_path(eff_storage):
            errors.append(f"TDG_STORAGE_ROOT must be an absolute path in {env_norm}")
        eff_db_url = database_url if database_url is not None else self.database_url
        if not _is_sqlite_url_absolute(eff_db_url):
            errors.append(f"TDG_DATABASE_URL SQLite path must be absolute in {env_norm}")
        if errors:
            raise RuntimeError(f"Invalid {env_norm} configuration: " + "; ".join(errors))


settings = Settings()

# Injectable UTC clock for deterministic tests without sleeping
_clock_provider: Callable[[], datetime.datetime] = _default_utc_now


def utc_now() -> datetime.datetime:
    return _clock_provider()


def set_clock_provider(fn: Callable[[], datetime.datetime] | None) -> None:
    global _clock_provider
    _clock_provider = fn or _default_utc_now
