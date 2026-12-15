"""TradeDocGuard FastAPI application factory."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.config import settings
from app.database import Base, build_engine, build_session_factory
from app.routers import audits, auth, demo, masters, settings_billing
from app.services.parse_pool import shutdown_pool

logging.basicConfig(level=logging.INFO, format="%(message)s")


def create_app(*, database_url: str | None = None, storage_root: str | None = None) -> FastAPI:
    if storage_root is not None:
        settings.storage_root = storage_root
    db_url = database_url or settings.database_url
    engine = build_engine(db_url)
    Base.metadata.create_all(bind=engine)
    session_factory = build_session_factory(engine)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
        yield
        shutdown_pool()
        engine.dispose()

    app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan)
    app.state.engine = engine
    app.state.session_factory = session_factory

    app.add_middleware(
        CORSMiddleware,
        allow_origins=sorted(settings.allowed_origin_set),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-CSRF-Token", "Range", "Accept"],
    )

    @app.get("/health")
    def health() -> dict:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ok", "service": "tradedocguard-backend"}

    app.include_router(demo.router)
    app.include_router(auth.router)
    app.include_router(audits.router)
    app.include_router(masters.router)
    app.include_router(settings_billing.router)
    return app


app = create_app()
