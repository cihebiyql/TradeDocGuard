"""Application configuration with graceful external-credential degradation."""

from __future__ import annotations

import datetime
import secrets
from pathlib import Path
from typing import Callable

from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_utc_now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TDG_", env_file=".env", extra="ignore")

    app_name: str = "TradeDocGuard API"
    database_url: str = "sqlite:///./data/tradedocguard.db"
    storage_root: str = "./data/storage"
    jwt_secret: str = secrets.token_urlsafe(48)
    jwt_algorithm: str = "HS256"
    access_token_ttl_seconds: int = 3600
    refresh_token_ttl_seconds: int = 86400 * 7
    cookie_secure: bool = False
    allowed_origins: str = "http://127.0.0.1:3000,http://localhost:3000,http://127.0.0.1:8000,http://testserver"

    # External optional providers (empty => graceful offline/reservation fallback, never 500)
    mor_api_key: str = ""
    mor_webhook_secret: str = ""
    l2_vision_api_key: str = ""
    l2_vision_endpoint: str = ""

    max_parse_workers: int = 2
    max_file_bytes: int = 20 * 1024 * 1024
    max_docs_per_audit: int = 4
    max_pages_per_audit: int = 30

    @property
    def allowed_origin_set(self) -> set[str]:
        return {o.strip().rstrip("/") for o in self.allowed_origins.split(",") if o.strip()}

    @property
    def storage_path(self) -> Path:
        p = Path(self.storage_root).resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p


settings = Settings()

# Injectable UTC clock for deterministic tests without sleeping
_clock_provider: Callable[[], datetime.datetime] = _default_utc_now


def utc_now() -> datetime.datetime:
    return _clock_provider()


def set_clock_provider(fn: Callable[[], datetime.datetime] | None) -> None:
    global _clock_provider
    _clock_provider = fn or _default_utc_now
