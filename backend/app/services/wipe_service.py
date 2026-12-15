"""Atomic original-file deletion, commercial plaintext clearing, and 180-day SHA-256 receipt logging."""

from __future__ import annotations

import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import utc_now
from app.models import AuditRun, ExtractedPayload, RuleFinding, UploadedDocument, WipeReceiptLog
from app.services.storage import delete_isolated_blob


def wipe_single_audit(
    db: Session,
    *,
    workspace_id: str,
    audit: AuditRun,
    trigger_mode: str,
    wiped_by: str | None,
) -> dict[str, Any]:
    """Idempotently wipe an audit's disk originals & sensitive commercial plaintext while keeping 180d receipt."""
    # Idempotency: if already wiped, return existing receipt without duplicating WipeReceiptLog
    if audit.status == "WIPED" and audit.wiped_at is not None:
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
                "receipt_id": existing.id,
                "trigger_mode": existing.trigger_mode,
                "document_hashes": existing.document_hashes_json,
                "wiped_at": existing.wiped_at.isoformat(),
                "receipt_expires_at": existing.receipt_expires_at.isoformat(),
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
            delete_isolated_blob(d.storage_key)
            d.storage_key = None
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

    # Desensitize AuditRun summary (strip buyer name & commercial amounts so searches never match wiped text)
    old_sum = dict(audit.summary_json or {})
    audit.summary_json = {
        "p0_count": old_sum.get("p0_count", 0),
        "p1_count": old_sum.get("p1_count", 0),
        "pass_count": old_sum.get("pass_count", 0),
        "skipped_count": old_sum.get("skipped_count", 0),
        "doc_count": len(docs),
        "wiped": True,
    }
    audit.bound_master_snapshot_json = None
    audit.status = "WIPED"
    audit.wiped_at = now

    receipt = WipeReceiptLog(
        workspace_id=workspace_id,
        audit_id=audit.id,
        document_hashes_json=hashes,
        trigger_mode=trigger_mode,
        wiped_by=wiped_by,
        wiped_at=now,
        receipt_expires_at=expires_180d,
    )
    db.add(receipt)
    db.flush()

    return {
        "audit_id": audit.id,
        "status": "WIPED",
        "already_wiped": False,
        "receipt_id": receipt.id,
        "trigger_mode": trigger_mode,
        "document_hashes": hashes,
        "wiped_at": now.isoformat(),
        "receipt_expires_at": expires_180d.isoformat(),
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
        "skipped_parsing_ids": skipped_parsing_ids,
    }


def run_scheduled_ttl_wipe(db: Session) -> dict[str, Any]:
    """System-level scheduled sweep: wipes all non-wiped, non-parsing audits whose expires_at <= utc_now()."""
    now = utc_now()
    expired = list(
        db.execute(
            select(AuditRun)
            .where(
                AuditRun.status != "WIPED",
                AuditRun.status != "PARSING",
                AuditRun.expires_at.is_not(None),
                AuditRun.expires_at <= now,
            )
            .execution_options(allow_system_bypass=True)
        ).scalars().all()
    )
    wiped_ids: list[str] = []
    for audit in expired:
        db.info["workspace_id"] = audit.workspace_id
        wipe_single_audit(
            db,
            workspace_id=audit.workspace_id,
            audit=audit,
            trigger_mode="SCHEDULED_TTL",
            wiped_by="SYSTEM_TTL_SCHEDULER",
        )
        wiped_ids.append(audit.id)
    db.info.pop("workspace_id", None)
    db.commit()
    return {"wiped_count": len(wiped_ids), "wiped_audit_ids": wiped_ids}
