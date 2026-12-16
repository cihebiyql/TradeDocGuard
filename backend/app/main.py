"""TradeDocGuard FastAPI application factory with production fail-fast, background maintenance & deep health checks."""

from __future__ import annotations

import asyncio
import contextlib
import datetime
import logging
import os
from contextlib import asynccontextmanager
from typing import Any, AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.config import settings, utc_now
from app.database import Base, build_engine, build_session_factory
from app.maintenance import read_maintenance_heartbeat, run_maintenance_cycle
from app.routers import audits, auth, demo, masters, settings_billing
from app.services.demo_service import DEMO_CASE_DIR, DEMO_DOCS
from app.services.parse_pool import shutdown_pool
from doc_core.l2_adapters import l2_runtime_status
from trade_domain.pdf_export import pdf_font_readiness

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("tradedocguard.app")

_MAINTENANCE_INTERVAL_SECONDS = 30 * 60


def _check_storage_writable() -> bool:
    try:
        root = settings.storage_path
        if not root.is_dir():
            return False
        probe = root / f".health_probe_{os.getpid()}"
        probe.write_bytes(b"ok")
        probe.unlink(missing_ok=True)
        return True
    except Exception:
        return False


def _check_demo_fixtures() -> bool:
    try:
        return all((DEMO_CASE_DIR / fname).is_file() for _, _, fname in DEMO_DOCS)
    except Exception:
        return False


def create_app(*, database_url: str | None = None, storage_root: str | None = None) -> FastAPI:
    eff_storage_root = storage_root if storage_root is not None else settings.storage_root
    db_url = database_url or settings.database_url
    # P0-14 & D-03: Fail fast in production/staging with missing/unsafe secrets, cookies, origins, or relative paths
    settings.validate_production_config(database_url=db_url, storage_root=eff_storage_root)

    if storage_root is not None:
        settings.storage_root = storage_root
    engine = build_engine(db_url)
    Base.metadata.create_all(bind=engine)
    session_factory = build_session_factory(engine)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
        bg_task: asyncio.Task[None] | None = None
        if not settings.disable_bg_maintenance:
            try:
                await asyncio.to_thread(run_maintenance_cycle, engine, session_factory)
            except Exception:
                logger.exception("Initial startup maintenance sweep failed")

            async def _maintenance_loop() -> None:
                while True:
                    await asyncio.sleep(_MAINTENANCE_INTERVAL_SECONDS)
                    try:
                        await asyncio.to_thread(run_maintenance_cycle, engine, session_factory)
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        logger.exception("Periodic maintenance sweep failed")

            bg_task = asyncio.create_task(_maintenance_loop())
        try:
            yield
        finally:
            if bg_task is not None:
                bg_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await bg_task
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
    def health() -> Any:
        db_ok = False
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            db_ok = True
        except Exception:
            db_ok = False

        storage_ok = _check_storage_writable()
        demo_ok = _check_demo_fixtures()

        font_info = pdf_font_readiness()
        fonts_ok = bool(font_info.get("cjk_ready"))

        l2_cfg = settings.l2_vision_config()
        l2_stat = l2_runtime_status(
            api_key=l2_cfg["api_key"],
            endpoint=l2_cfg["endpoint"],
            model=l2_cfg["model"],
            protocol=l2_cfg["protocol"],
            enable_local_tesseract=l2_cfg["enable_local_tesseract"],
        )

        hb = read_maintenance_heartbeat()
        last_maint = hb.get("last_run_at") if isinstance(hb, dict) else None
        failed_wipes = int(hb.get("failed_wipe_count") or 0) if isinstance(hb, dict) else 0
        failed_recoveries = int(hb.get("failed_recovery_count") or 0) if isinstance(hb, dict) else 0
        is_deployed_env = settings.env.strip().lower() in ("production", "staging")

        maint_stale = False
        if isinstance(last_maint, str) and last_maint.strip():
            try:
                dt_last = datetime.datetime.fromisoformat(last_maint.replace("Z", "+00:00"))
                if dt_last.tzinfo is None:
                    dt_last = dt_last.replace(tzinfo=datetime.timezone.utc)
                age_sec = (utc_now() - dt_last.astimezone(datetime.timezone.utc)).total_seconds()
                if age_sec > 3 * 3600:
                    maint_stale = True
            except ValueError:
                maint_stale = True
        elif is_deployed_env:
            maint_stale = True

        maint_ok = (failed_wipes == 0) and (failed_recoveries == 0) and (not (is_deployed_env and maint_stale))
        overall_ok = db_ok and storage_ok and demo_ok and fonts_ok and maint_ok
        payload = {
            "status": "ok" if overall_ok else "degraded",
            "service": "tradedocguard-backend",
            "checks": {
                "database": {"ok": db_ok},
                "storage": {"ok": storage_ok},
                "demo_fixtures": {"ok": demo_ok},
                "pdf_fonts": {
                    "ok": fonts_ok,
                    "cjk_ready": fonts_ok,
                    "embedded_ttf": bool(font_info.get("embedded_ttf")),
                },
                "maintenance": {
                    "ok": maint_ok,
                    "last_run_at": last_maint,
                    "failed_wipe_count": failed_wipes,
                    "stale": maint_stale,
                },
                "l2_ocr": {
                    "ok": bool(l2_stat["available"]),
                    "engine": l2_stat["engine"],
                    "local_tesseract": bool(l2_stat["local_tesseract"]),
                    "cloud_vision": bool(l2_stat["cloud_vision"]),
                    "model": l2_stat["model"] if l2_stat["cloud_vision"] else "",
                },
            },
        }
        if not overall_ok and is_deployed_env:
            return JSONResponse(status_code=503, content=payload)
        return payload

    app.include_router(demo.router)
    app.include_router(auth.router)
    app.include_router(audits.router)
    app.include_router(masters.router)
    app.include_router(settings_billing.router)
    return app


app = create_app()
