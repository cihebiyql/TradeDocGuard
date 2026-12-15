"""Atomic original-file deletion, residual metadata scrubbing, and 180-day SHA-256 receipt logging (P0-08 & P0-09)."""

from __future__ import annotations

import datetime
import json
import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.config import utc_now
from app.models import AuditRun, ExtractedPayload, RuleFinding, UploadedDocument, WipeReceiptLog
from app.services.storage import delete_isolated_blob

logger = logging.getLogger("tradedocguard.wipe")


def wipe_single_audit(
    db: Session,
    *,
    workspace_id: str,
    audit: AuditRun,
    trigger_mode: str,
    wiped_by: str | None,
) -> dict[str, Any]:
    """Idempotently wipe an audit's disk originals, commercial plaintext & residual metadata, keeping 180d receipt."""
    # Idempotency & post-expiry receipt guard (Counterexample 2.5C):
    # Once WIPED, NEVER reissue a receipt after 180-day purge and NEVER re-read document hashes!
    if audit.status == "WIPED":
        existing = db.execute(
            select(WipeReceiptLog)
            .where(WipeReceiptLog.workspace_id == workspace_id, WipeReceiptLog.audit_id == audit.id)
            .order_by(WipeReceiptLog.wiped_at.desc())
        ).scalars().first()
        if existing:
            return {
                "audit_id": audit.id,
                "status": "WIPED",
                "already_wiped": True,
                "receipt_expired": False,
                "receipt_id": existing.id,
                "trigger_mode": existing.trigger_mode,
                "document_hashes": existing.document_hashes_json,
                "wiped_at": existing.wiped_at.isoformat(),
                "receipt_expires_at": existing.receipt_expires_at.isoformat(),
            }
        return {
            "audit_id": audit.id,
            "status": "WIPED",
            "already_wiped": True,
            "receipt_expired": True,
            "receipt_id": None,
            "document_hashes": [],
            "wiped_at": audit.wiped_at.isoformat() if audit.wiped_at else None,
        }

    now = utc_now()
    expires_180d = now + datetime.timedelta(days=180)

    docs = list(
        db.execute(
            select(UploadedDocument).where(
                UploadedDocument.workspace_id == workspace_id,
                UploadedDocument.audit_id == audit.id,
            )
        ).scalars().all()
    )

    hashes: list[dict[str, str]] = []
    for d in docs:
        if d.storage_key:
            deleted_ok = delete_isolated_blob(d.storage_key)
            if not deleted_ok:
                logger.error(
                    json.dumps(
                        {
                            "event": "wipe_blob_delete_failed",
                            "workspace_id": workspace_id,
                            "audit_id": audit.id,
                            "document_id": d.id,
                        }
                    )
                )
                raise RuntimeError(f"Failed to delete stored blob for document {d.id}; aborting wipe receipt")
            d.storage_key = None
        # Scrub residual sensitive metadata on UploadedDocument (P0-09)
        d.original_filename = f"{d.doc_type}_WIPED"
        d.sheet_names_json = []
        d.sheet_selector = None
        d.page_range = None
        hashes.append({"doc_type": d.doc_type, "sha256_hash": d.sha256_hash})

    payloads = list(
        db.execute(
            select(ExtractedPayload).where(
                ExtractedPayload.workspace_id == workspace_id,
                ExtractedPayload.audit_id == audit.id,
            )
        ).scalars().all()
    )
    for p in payloads:
        p.structured_json = {}
        p.anchors_json = {}
        p.confidence_json = {}
        p.parser_overrides_json = {}
        p.document_defects_json = {}
        p.calibration_map_json = None
        p.updated_at = now

    # Desensitize rule findings: keep non-sensitive rule_id / severity / status only, purge prices/addresses
    findings = list(
        db.execute(
            select(RuleFinding).where(
                RuleFinding.workspace_id == workspace_id,
                RuleFinding.audit_id == audit.id,
            )
        ).scalars().all()
    )
    for f in findings:
        f.detail_json = {"wiped": True, "rule_id": f.rule_id, "severity": f.severity}
        f.anchors_json = []

    # Desensitize AuditRun metadata & summary (strip reference_no, buyer name, master link, commercial fields)
    old_sum = dict(audit.summary_json or {})
    audit.summary_json = {
        "p0_count": old_sum.get("p0_count", 0),
        "p1_count": old_sum.get("p1_count", 0),
        "pass_count": old_sum.get("pass_count", 0),
        "skipped_count": old_sum.get("skipped_count", 0),
        "doc_count": len(docs),
        "wiped": True,
        "receipt_issued": True,
    }
    flag_modified(audit, "summary_json")
    audit.reference_no = f"WIPED-{audit.id[:8]}"
    audit.bound_master_party_id = None
    audit.bound_master_snapshot_json = None
    audit.parsing_started_at = None
    audit.quota_charged_period = None
    audit.status = "WIPED"
    audit.wiped_at = now

    # Create single unique WipeReceiptLog per (workspace_id, audit_id)
    existing_receipt = db.execute(
        select(WipeReceiptLog).where(
            WipeReceiptLog.workspace_id == workspace_id,
            WipeReceiptLog.audit_id == audit.id,
        )
    ).scalars().first()
    if existing_receipt is not None:
        receipt = existing_receipt
        already_wiped = True
    else:
        receipt = WipeReceiptLog(
            workspace_id=workspace_id,
            audit_id=audit.id,
            document_hashes_json=hashes,
            trigger_mode=trigger_mode,
            wiped_by=wiped_by,
            wiped_at=now,
            receipt_expires_at=expires_180d,
        )
        try:
            with db.begin_nested():
                db.add(receipt)
                db.flush()
            already_wiped = False
        except IntegrityError:
            existing_after = db.execute(
                select(WipeReceiptLog).where(
                    WipeReceiptLog.workspace_id == workspace_id,
                    WipeReceiptLog.audit_id == audit.id,
                )
            ).scalars().first()
            if existing_after is None:
                raise
            receipt = existing_after
            already_wiped = True

    # Scrub UploadedDocument.sha256_hash AFTER persisting WipeReceiptLog so hashes cannot survive receipt expiry
    for d in docs:
        d.sha256_hash = "REDACTED"

    return {
        "audit_id": audit.id,
        "status": "WIPED",
        "already_wiped": already_wiped,
        "receipt_expired": False,
        "receipt_id": receipt.id,
        "trigger_mode": receipt.trigger_mode,
        "document_hashes": receipt.document_hashes_json,
        "wiped_at": receipt.wiped_at.isoformat(),
        "receipt_expires_at": receipt.receipt_expires_at.isoformat(),
    }


def wipe_all_workspace_audits(
    db: Session,
    *,
    workspace_id: str,
    wiped_by: str,
) -> dict[str, Any]:
    """Admin-only full workspace wipe: wipes completed/uploading audits, safely skips PARSING, preserves masters."""
    audits = list(
        db.execute(
            select(AuditRun).where(
                AuditRun.workspace_id == workspace_id,
                AuditRun.status != "WIPED",
            )
        ).scalars().all()
    )

    wiped_ids: list[str] = []
    skipped_parsing_ids: list[str] = []
    for audit in audits:
        if audit.status == "PARSING":
            skipped_parsing_ids.append(audit.id)
            continue
        wipe_single_audit(
            db,
            workspace_id=workspace_id,
            audit=audit,
            trigger_mode="MANUAL_ALL",
            wiped_by=wiped_by,
        )
        wiped_ids.append(audit.id)

    db.commit()
    return {
        "wiped_count": len(wiped_ids),
        "wiped_audit_ids": wiped_ids,
        "skipped_parsing_count": len(skipped_parsing_ids),
        "skipped_parsing_ids": skipped_parsing_ids,
    }


def run_scheduled_ttl_wipe(db: Session) -> dict[str, Any]:
    """System-level scheduled sweep with per-audit isolated transactions & error handling."""
    now = utc_now()
    expired_ids = list(
        db.execute(
            select(AuditRun.id, AuditRun.workspace_id)
            .where(
                AuditRun.status != "WIPED",
                AuditRun.status != "PARSING",
                AuditRun.expires_at.is_not(None),
                AuditRun.expires_at <= now,
            )
            .execution_options(allow_system_bypass=True)
        ).all()
    )
    wiped_ids: list[str] = []
    failed_ids: list[str] = []
    for audit_id, ws_id in expired_ids:
        try:
            db.info["workspace_id"] = ws_id
            audit = db.execute(
                select(AuditRun).where(AuditRun.id == audit_id, AuditRun.workspace_id == ws_id)
            ).scalars().first()
            if audit is None or audit.status in ("WIPED", "PARSING"):
                continue
            wipe_single_audit(
                db,
                workspace_id=ws_id,
                audit=audit,
                trigger_mode="SCHEDULED_TTL",
                wiped_by="SYSTEM_TTL_SCHEDULER",
            )
            db.commit()
            wiped_ids.append(audit_id)
        except Exception:
            db.rollback()
            failed_ids.append(audit_id)
            logger.exception(
                json.dumps(
                    {
                        "event": "scheduled_ttl_wipe_failed",
                        "workspace_id": ws_id,
                        "audit_id": audit_id,
                    }
                )
            )
        finally:
            db.info.pop("workspace_id", None)
    return {
        "wiped_count": len(wiped_ids),
        "wiped_audit_ids": wiped_ids,
        "failed_audit_ids": failed_ids,
    }
