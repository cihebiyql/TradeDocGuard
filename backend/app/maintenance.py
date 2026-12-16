"""Operational retention scheduler, abandoned PARSING recovery, and expired wipe-receipt purger (P0-08 & P0-10).

Run standalone via cron / systemd timer:
    python -m app.maintenance
"""

from __future__ import annotations

import contextlib
import datetime
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Iterator

from sqlalchemy import Engine, delete, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.orm.attributes import flag_modified

from app.config import settings, utc_now
from app.database import build_engine, build_session_factory
from app.models import AuditRun, WipeReceiptLog, Workspace
from app.services.quota_service import refund_audit_quota_atomic, refund_l2_pages_atomic
from app.services.wipe_service import run_scheduled_ttl_wipe

logger = logging.getLogger("tradedocguard.maintenance")

LOCK_FILENAME = ".maintenance.lock"
HEARTBEAT_FILENAME = ".maintenance_heartbeat.json"


def _as_utc(dt: datetime.datetime) -> datetime.datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


@contextlib.contextmanager
def _nonblocking_lockfile(lock_path: Path) -> Iterator[bool]:
    """Acquire an OS-level non-blocking exclusive lockfile (POSIX fcntl or Windows msvcrt)."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd: int | None = None
    acquired = False
    try:
        fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR)
        if os.name == "nt":
            import msvcrt

            if os.fstat(fd).st_size == 0:
                os.write(fd, b"0")
            os.lseek(fd, 0, os.SEEK_SET)
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                acquired = True
            except OSError:
                acquired = False
        else:
            import fcntl

            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
            except OSError:
                acquired = False
        yield acquired
    finally:
        if fd is not None:
            if acquired:
                try:
                    if os.name == "nt":
                        import msvcrt

                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl

                        fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
            try:
                os.close(fd)
            except OSError:
                pass


def _write_heartbeat(heartbeat_path: Path, payload: dict[str, Any]) -> None:
    heartbeat_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = heartbeat_path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp_path, heartbeat_path)


def read_maintenance_heartbeat() -> dict[str, Any] | None:
    """Return last persisted maintenance heartbeat if present and valid JSON."""
    hb = settings.storage_path / HEARTBEAT_FILENAME
    if not hb.is_file():
        return None
    try:
        data = json.loads(hb.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def recover_abandoned_parsing_audits(db: Session) -> dict[str, Any]:
    """Reset PARSING audits older than parse_timeout_seconds * 2 back to UPLOADING and refund original quota period."""
    now = utc_now()
    stale_seconds = max(int(settings.parse_timeout_seconds) * 2, 1)
    cutoff = now - datetime.timedelta(seconds=stale_seconds)

    parsing_rows = list(
        db.execute(
            select(
                AuditRun.id,
                AuditRun.workspace_id,
                AuditRun.parsing_started_at,
                AuditRun.created_at,
                AuditRun.summary_json,
            )
            .where(AuditRun.status == "PARSING", AuditRun.wiped_at.is_(None))
            .execution_options(allow_system_bypass=True)
        ).all()
    )

    recovered_ids: list[str] = []
    failed_ids: list[str] = []
    for audit_id, ws_id, started_at, created_at, raw_summary in parsing_rows:
        anchor_ts = _as_utc(started_at or created_at)
        if anchor_ts > cutoff:
            continue
        expected_attempt_id = (raw_summary or {}).get("_parsing_attempt_id") if isinstance(raw_summary, dict) else None
        try:
            db.info["workspace_id"] = ws_id
            audit = db.execute(
                select(AuditRun).where(AuditRun.id == audit_id, AuditRun.workspace_id == ws_id)
            ).scalars().first()
            if audit is None or audit.status != "PARSING" or audit.wiped_at is not None:
                continue
            cur_summary = dict(audit.summary_json or {})
            if cur_summary.get("_parsing_attempt_id") != expected_attempt_id:
                continue
            cur_anchor = _as_utc(audit.parsing_started_at or audit.created_at)
            if cur_anchor > cutoff:
                continue
            ws = db.execute(select(Workspace).where(Workspace.id == ws_id)).scalars().first()
            charged_l2 = int(cur_summary.get("_charged_l2_pages") or 0)
            if ws is not None and audit.quota_charged_period:
                refund_audit_quota_atomic(db, ws, period_ym=audit.quota_charged_period)
                if charged_l2 > 0:
                    refund_l2_pages_atomic(db, ws, charged_l2, period_ym=audit.quota_charged_period)
            audit.status = "UPLOADING"
            audit.parsing_started_at = None
            audit.quota_charged_period = None
            changed_summary = False
            if "_parsing_attempt_id" in cur_summary:
                cur_summary.pop("_parsing_attempt_id", None)
                changed_summary = True
            if "_charged_l2_pages" in cur_summary:
                cur_summary.pop("_charged_l2_pages", None)
                changed_summary = True
            if changed_summary:
                audit.summary_json = cur_summary
                flag_modified(audit, "summary_json")
            db.commit()
            recovered_ids.append(audit_id)
        except Exception:
            db.rollback()
            failed_ids.append(audit_id)
            logger.exception(
                json.dumps(
                    {
                        "event": "recover_abandoned_parsing_failed",
                        "workspace_id": ws_id,
                        "audit_id": audit_id,
                    }
                )
            )
        finally:
            db.info.pop("workspace_id", None)

    return {
        "recovered_count": len(recovered_ids),
        "recovered_audit_ids": recovered_ids,
        "failed_audit_ids": failed_ids,
    }


def purge_expired_wipe_receipts(db: Session) -> int:
    """Delete WipeReceiptLog rows past their 180-day receipt_expires_at timestamp."""
    now = utc_now()
    res = db.execute(
        delete(WipeReceiptLog)
        .where(WipeReceiptLog.receipt_expires_at <= now)
        .execution_options(allow_system_bypass=True)
    )
    db.commit()
    return int(res.rowcount or 0)


def run_maintenance_cycle(
    engine: Engine,
    session_factory: sessionmaker[Session],
) -> dict[str, Any]:
    """Execute one idempotent, single-instance maintenance cycle across recovery, TTL wipe, and receipt purge."""
    _ = engine
    storage_dir = settings.storage_path
    lock_path = storage_dir / LOCK_FILENAME
    heartbeat_path = storage_dir / HEARTBEAT_FILENAME

    with _nonblocking_lockfile(lock_path) as acquired:
        if not acquired:
            logger.info(json.dumps({"event": "maintenance_cycle_skipped", "reason": "lock_held"}))
            return {"skipped": True, "reason": "lock_held"}

        db = session_factory()
        try:
            step1 = recover_abandoned_parsing_audits(db)
            step2 = run_scheduled_ttl_wipe(db)
            purged_receipts = purge_expired_wipe_receipts(db)
        finally:
            db.close()

        finished_at = utc_now().isoformat()
        summary = {
            "skipped": False,
            "last_run_at": finished_at,
            "recovered_parsing_count": step1["recovered_count"],
            "recovered_parsing_ids": step1["recovered_audit_ids"],
            "failed_recovery_count": len(step1["failed_audit_ids"]),
            "wiped_count": step2["wiped_count"],
            "wiped_audit_ids": step2["wiped_audit_ids"],
            "failed_wipe_count": len(step2["failed_audit_ids"]),
            "purged_receipts_count": purged_receipts,
        }
        _write_heartbeat(heartbeat_path, summary)
        logger.info(json.dumps({"event": "maintenance_cycle_completed", **{k: v for k, v in summary.items() if not k.endswith("_ids")}}))
        return summary


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    engine = build_engine(settings.database_url)
    session_factory = build_session_factory(engine)
    try:
        res = run_maintenance_cycle(engine, session_factory)
        print(json.dumps(res))
        if int(res.get("failed_wipe_count") or 0) > 0 or int(res.get("failed_recovery_count") or 0) > 0:
            return 1
        return 0
    except Exception:
        logger.exception(json.dumps({"event": "maintenance_cli_failed"}))
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
