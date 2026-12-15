"""Audit lifecycle endpoints: CRUD, bounded upload + gate, ProcessPoolExecutor run, Range stream,
Excel preview, dual-track resolve, 3-mode amendment, watermarked draft PDF, promote masters, atomic wipe."""

from __future__ import annotations

import datetime
import json
import logging
import re
import time
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings, utc_now
from app.deps import AuthContext, get_auth_context, get_raw_db
from app.models import (
    AuditRun,
    ExtractedPayload,
    MasterHsCode,
    MasterParty,
    RuleFinding,
    UploadedDocument,
    WipeReceiptLog,
)
from app.routers.demo import build_byte_range_response
from app.security import reject_dangerous_html, sanitize_search_query
from app.services.parse_pool import build_excel_sheet_preview, run_parse_and_evaluate_async
from app.services.quota_service import consume_audit_quota_atomic, refund_audit_quota_atomic
from app.services.storage import (
    read_upload_bounded,
    resolve_storage_file,
    sanitize_display_filename,
    write_isolated_blob,
)
from app.services.wipe_service import wipe_single_audit
from doc_core.errors import InvalidPageRangeError
from doc_core.ingestion_gate import inspect_file
from doc_core.slicing import parse_and_validate_page_ranges
from trade_domain.amendment import generate_amendment_notice
from trade_domain.mapper import apply_parser_overrides
from trade_domain.normalizers import normalize_hs_digits, safe_decimal
from trade_domain.pdf_export import render_draft_pdf
from trade_domain.rules import evaluate_rules, validate_config
from trade_domain.schemas import (
    DomainValidationError,
    MasterPartyBaseline,
    RuleEngineConfig,
    SecurityBlockedURLError,
    TradeDocumentPayload,
)

logger = logging.getLogger("tradedocguard.audit")
router = APIRouter(prefix="/api/v1/audits", tags=["audits"])

EXTERNAL_DOC_TYPES = {"BL", "DRAFT_BL", "LC", "PO"}
INTERNAL_DOC_TYPES = {"CI", "PL"}
ALLOWED_DOC_TYPES = {"CI", "PL", "BL", "PO", "LC"}


_CORP_SUFFIX_RE = re.compile(
    r"^(.+?(?:\bCO\.?,?\s*LTD\.?|\bPTE\.?\s*LTD\.?|\bPVT\.?\s*LTD\.?|\bLIMITED|\bLLC|\bL\.L\.C\.|\bINC\.?|\bCORP\.?|\bCORPORATION|\bGMBH|\bS\.A\.|\bB\.V\.|\bS\.R\.L\.|\bPLC))(?:\s*,\s*|\s+)(.+)$",
    re.IGNORECASE,
)


def _split_party_name_address(raw_val: str) -> tuple[str, str]:
    """Split party string into (canonical_name, canonical_address) without truncating 'CO., LTD.'."""
    text = raw_val.strip()
    if "\n" in text:
        first, rest = text.split("\n", 1)
        return first.strip()[:240], rest.strip()
    m = _CORP_SUFFIX_RE.match(text)
    if m:
        return m.group(1).strip().rstrip(",")[:240], m.group(2).strip().lstrip(",").strip()
    parts = [p.strip() for p in text.split(",", 1)]
    return parts[0][:240], (parts[1] if len(parts) > 1 else "")


def _clean_ref_no(v: str) -> str:
    cleaned = v.strip().replace("\r", "").replace("\n", "")
    if not cleaned:
        return ""
    return reject_dangerous_html(cleaned)


class AuditCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reference_no: str = Field(default="", max_length=100)
    trade_mode: Literal["TT", "LC"] = "TT"
    lc_tolerance_pct: str = "0"
    bound_master_party_id: str | None = Field(default=None, max_length=36)

    @field_validator("reference_no")
    @classmethod
    def _v_ref(cls, v: str) -> str:
        return _clean_ref_no(v)

    @field_validator("lc_tolerance_pct")
    @classmethod
    def _v_tol(cls, v: str) -> str:
        r = safe_decimal(v)
        if r.invalid or r.value is None or r.value < Decimal("0") or r.value > Decimal("0.20"):
            raise ValueError("lc_tolerance_pct must be between 0 and 0.20")
        return str(r.value)


class DocumentPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    doc_type: Literal["CI", "PL", "BL", "PO", "LC"] | None = None
    sheet_selector: str | None = Field(default=None, max_length=120)
    page_range: str | None = Field(default=None, max_length=64)
    parse_tier: Literal["L1", "L2", "SKIPPED"] | None = None
    l2_authorized: bool | None = None


class RunAuditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    idempotency_key: str | None = Field(default=None, max_length=128)
    reference_no: str | None = Field(default=None, max_length=100)
    trade_mode: Literal["TT", "LC"] | None = None
    lc_tolerance_pct: str | None = None
    bound_master_party_id: str | None = Field(default=None, max_length=36)

    @field_validator("reference_no")
    @classmethod
    def _v_run_ref(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _clean_ref_no(v)


class ResolveFindingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["PARSER_FIX", "DOCUMENT_DEFECT", "WAIVE"]
    target_doc_id: str | None = Field(default=None, max_length=36)
    field_path: str | None = Field(default=None, max_length=120)
    corrected_value: str | None = Field(default=None, max_length=1000)
    suggested_value: str | None = Field(default=None, max_length=1000)
    amendment_note: str | None = Field(default=None, max_length=500)
    apply_to_draft_pdf: bool = False
    waive_reason: str | None = Field(default=None, max_length=500)
    revision: int | None = None


class CalibrateColumnsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: str
    swap_nw_gw: bool = False
    overrides: dict[str, Any] = Field(default_factory=dict)
    revision: int | None = None


class DraftPdfExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    human_verified: StrictBool
    include_docs: list[Literal["CI", "PL"]] = Field(default_factory=lambda: ["CI"])
    include_audit_summary: bool = True
    custom_note: str | None = Field(default=None, max_length=1000)


class WipeAuditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed_irreversible: Literal[True]


def _get_tenant_audit(db: Session, workspace_id: str, audit_id: str) -> AuditRun:
    audit = db.execute(
        select(AuditRun).where(AuditRun.id == audit_id, AuditRun.workspace_id == workspace_id)
    ).scalars().first()
    if audit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Audit not found")
    return audit


def _doc_dto(d: UploadedDocument) -> dict[str, Any]:
    # Never expose storage_key or disk path!
    return {
        "id": d.id,
        "doc_type": d.doc_type,
        "original_filename": d.original_filename,
        "sha256_hash": d.sha256_hash,
        "file_size_bytes": d.file_size_bytes,
        "page_count": d.page_count,
        "sheet_names": d.sheet_names_json or [],
        "sheet_selector": d.sheet_selector,
        "page_range": d.page_range,
        "parse_tier": d.parse_tier,
        "gate_status": d.gate_status,
        "gate_error_code": d.gate_error_code,
        "is_external_readonly": d.doc_type in EXTERNAL_DOC_TYPES,
        "wiped": d.storage_key is None,
    }


def _finding_dto(f: RuleFinding) -> dict[str, Any]:
    return {
        "id": f.id,
        "rule_id": f.rule_id,
        "category": f.category,
        "severity": f.severity,
        "status": f.status,
        "title_key": f.title_key,
        "waivable": f.waivable,
        "requires_human_review": f.requires_human_review,
        "detail_json": f.detail_json or {},
        "anchors_json": f.anchors_json or [],
        "source_doc_types": f.source_doc_types_json or [],
    }


def _build_groups(findings: list[RuleFinding]) -> list[dict[str, Any]]:
    by_r: dict[str, list[dict[str, Any]]] = {}
    for f in findings:
        by_r.setdefault(f.rule_id, []).append(_finding_dto(f))
    groups = []
    for i in range(1, 31):
        rid = f"R{i:02d}"
        kids = by_r.get(rid, [])
        alerts = [k for k in kids if k["severity"] in ("P0", "P1") and k["status"] in ("OPEN", "CONFIRMED_DEFECT")]
        collapsed = len(alerts) > 5
        groups.append(
            {
                "rule_id": rid,
                "collapsed": collapsed,
                "hit_count": len(alerts),
                "hint_key": "SUGGEST_CALIBRATE_COLUMN_MAPPING" if collapsed else None,
                "children": kids,
            }
        )
    return groups


def _serialize_audit_detail(db: Session, workspace_id: str, audit: AuditRun) -> dict[str, Any]:
    docs = list(
        db.execute(
            select(UploadedDocument)
            .where(UploadedDocument.workspace_id == workspace_id, UploadedDocument.audit_id == audit.id)
            .order_by(UploadedDocument.created_at.asc())
        ).scalars().all()
    )
    findings = list(
        db.execute(
            select(RuleFinding).where(RuleFinding.workspace_id == workspace_id, RuleFinding.audit_id == audit.id)
        ).scalars().all()
    )
    wipe_receipt = None
    if audit.status == "WIPED":
        wr = db.execute(
            select(WipeReceiptLog)
            .where(WipeReceiptLog.workspace_id == workspace_id, WipeReceiptLog.audit_id == audit.id)
            .order_by(WipeReceiptLog.wiped_at.desc())
        ).scalars().first()
        if wr:
            wipe_receipt = {
                "receipt_id": wr.id,
                "trigger_mode": wr.trigger_mode,
                "document_hashes": wr.document_hashes_json,
                "wiped_at": wr.wiped_at.isoformat(),
                "receipt_expires_at": wr.receipt_expires_at.isoformat(),
            }

    # Check if bound master party was deleted since audit creation (graceful notice, never 500)
    bound_master_removed = False
    if audit.bound_master_party_id:
        mp_exists = db.execute(
            select(MasterParty.id).where(
                MasterParty.id == audit.bound_master_party_id,
                MasterParty.workspace_id == workspace_id,
            )
        ).scalar()
        bound_master_removed = mp_exists is None

    return {
        "id": audit.id,
        "is_demo": audit.is_demo,
        "readonly": audit.status == "WIPED",
        "reference_no": audit.reference_no or audit.id[:8],
        "trade_mode": audit.trade_mode,
        "lc_tolerance_pct": audit.lc_tolerance_pct,
        "status": audit.status,
        "revision": audit.revision,
        "summary": audit.summary_json or {},
        "bound_master_party_id": audit.bound_master_party_id,
        "bound_master_removed": bound_master_removed,
        "human_verified_at": audit.human_verified_at.isoformat() if audit.human_verified_at else None,
        "expires_at": audit.expires_at.isoformat() if audit.expires_at else None,
        "wiped_at": audit.wiped_at.isoformat() if audit.wiped_at else None,
        "created_at": audit.created_at.isoformat(),
        "documents": [_doc_dto(d) for d in docs],
        "findings": [_finding_dto(f) for f in findings],
        "groups": _build_groups(findings),
        "wipe_receipt": wipe_receipt,
    }


def _effective_page_count(d: UploadedDocument) -> int:
    if d.parse_tier == "SKIPPED":
        return 0
    if d.page_range and d.page_count > 0:
        try:
            groups = parse_and_validate_page_ranges([d.page_range], d.page_count)
            return sum(len(g) for g in groups)
        except InvalidPageRangeError:
            return d.page_count
    return max(d.page_count, 1)


@router.get("")
def list_audits(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status_filter: str | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict[str, Any]:
    db.info["workspace_id"] = ctx.workspace.id
    base_all = list(
        db.execute(
            select(AuditRun)
            .where(AuditRun.workspace_id == ctx.workspace.id)
            .order_by(AuditRun.created_at.desc())
        ).scalars().all()
    )

    counts: dict[str, int] = {
        "ALL": len(base_all),
        "AUDITED_FAIL": 0,
        "AUDITED_WARN": 0,
        "AUDITED_PASS": 0,
        "EXPORTED": 0,
        "WIPED": 0,
        "UPLOADING": 0,
    }
    for a in base_all:
        if a.status in counts:
            counts[a.status] += 1

    filtered = base_all
    if status_filter and status_filter != "ALL":
        filtered = [a for a in filtered if a.status == status_filter]

    clean_q = sanitize_search_query(q).lower()
    if clean_q:
        res_q = []
        for a in filtered:
            buyer = str((a.summary_json or {}).get("buyer_name", "")).lower()
            ref = (a.reference_no or "").lower()
            if clean_q in ref or clean_q in a.id.lower() or (a.status != "WIPED" and clean_q in buyer):
                res_q.append(a)
        filtered = res_q

    total = len(filtered)
    start = (page - 1) * page_size
    chunk = filtered[start : start + page_size]

    # List DTO strictly excludes heavy extracted_payloads & SourceAnchors
    items = [
        {
            "id": a.id,
            "reference_no": a.reference_no or a.id[:8],
            "buyer_name": (a.summary_json or {}).get("buyer_name", "—") if a.status != "WIPED" else "—",
            "trade_mode": a.trade_mode,
            "status": a.status,
            "p0_count": (a.summary_json or {}).get("p0_count", 0),
            "p1_count": (a.summary_json or {}).get("p1_count", 0),
            "pass_count": (a.summary_json or {}).get("pass_count", 0),
            "doc_count": (a.summary_json or {}).get("doc_count", 0),
            "expires_at": a.expires_at.isoformat() if a.expires_at else None,
            "wiped_at": a.wiped_at.isoformat() if a.wiped_at else None,
            "created_at": a.created_at.isoformat(),
        }
        for a in chunk
    ]
    return {"total": total, "page": page, "page_size": page_size, "status_counts": counts, "items": items}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_audit(
    body: AuditCreateRequest | None = None,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict[str, Any]:
    db.info["workspace_id"] = ctx.workspace.id
    req = body or AuditCreateRequest()
    try:
        validate_config(RuleEngineConfig(trade_mode=req.trade_mode, lc_tolerance_pct=Decimal(req.lc_tolerance_pct)))
    except DomainValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))

    snapshot = None
    if req.bound_master_party_id:
        mp = db.execute(
            select(MasterParty).where(
                MasterParty.id == req.bound_master_party_id,
                MasterParty.workspace_id == ctx.workspace.id,
            )
        ).scalars().first()
        if mp is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bound master party not found")
        snapshot = {
            "id": mp.id,
            "workspace_id": mp.workspace_id,
            "party_role": mp.party_role,
            "canonical_name": mp.canonical_name,
            "canonical_address": mp.canonical_address,
            "source": mp.source,
        }

    now = utc_now()
    audit = AuditRun(
        workspace_id=ctx.workspace.id,
        created_by=ctx.user.id,
        reference_no=req.reference_no.strip(),
        trade_mode=req.trade_mode,
        lc_tolerance_pct=req.lc_tolerance_pct,
        status="UPLOADING",
        revision=1,
        bound_master_party_id=req.bound_master_party_id,
        bound_master_snapshot_json=snapshot,
        summary_json={},
        expires_at=now + datetime.timedelta(days=ctx.workspace.retention_days),
        created_at=now,
    )
    db.add(audit)
    db.commit()
    return _serialize_audit_detail(db, ctx.workspace.id, audit)


@router.post("/{audit_id}/documents", status_code=status.HTTP_201_CREATED)
async def upload_document(
    audit_id: str,
    file: UploadFile = File(...),
    doc_type: str = Form(default="CI"),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict[str, Any]:
    db.info["workspace_id"] = ctx.workspace.id
    audit = _get_tenant_audit(db, ctx.workspace.id, audit_id)
    if audit.status == "WIPED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "AUDIT_WIPED"})

    dtype = doc_type.strip().upper()
    if dtype == "DRAFT_BL":
        dtype = "BL"
    if dtype not in ALLOWED_DOC_TYPES:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"code": "INVALID_DOC_TYPE"})

    existing_docs = list(
        db.execute(
            select(UploadedDocument).where(
                UploadedDocument.workspace_id == ctx.workspace.id,
                UploadedDocument.audit_id == audit.id,
                UploadedDocument.parse_tier != "REJECTED",
            )
        ).scalars().all()
    )
    if len(existing_docs) >= settings.max_docs_per_audit:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "MAX_DOCUMENTS_EXCEEDED",
                "message": f"Maximum {settings.max_docs_per_audit} documents allowed per audit",
            },
        )

    raw_bytes = await read_upload_bounded(file, settings.max_file_bytes)
    safe_name = sanitize_display_filename(file.filename)
    gate = inspect_file(raw_bytes, safe_name)

    if gate.gate_status == "BLOCKED":
        # Strictly DO NOT persist blob on disk and DO NOT deduct quota
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "gate_status": "BLOCKED",
                "parse_tier": "REJECTED",
                "gate_error_code": gate.gate_error_code,
                "filename": safe_name,
                "message": "Document blocked by ingestion gate; zero quota deducted.",
            },
        )

    storage_key = write_isolated_blob(raw_bytes)
    tier = "L1" if gate.gate_status == "PASSED_L1" else "PENDING"
    doc = UploadedDocument(
        workspace_id=ctx.workspace.id,
        audit_id=audit.id,
        doc_type=dtype,
        original_filename=safe_name,
        storage_key=storage_key,
        sha256_hash=gate.sha256_hash,
        file_size_bytes=len(raw_bytes),
        page_count=gate.page_count,
        sheet_names_json=gate.sheet_names,
        sheet_selector=(gate.sheet_names[0] if gate.sheet_names else None),
        parse_tier=tier,
        gate_status=gate.gate_status,
        gate_error_code=gate.gate_error_code,
    )
    db.add(doc)
    db.commit()
    return _doc_dto(doc)


@router.patch("/{audit_id}/documents/{doc_id}")
def patch_document(
    audit_id: str,
    doc_id: str,
    body: DocumentPatchRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict[str, Any]:
    db.info["workspace_id"] = ctx.workspace.id
    audit = _get_tenant_audit(db, ctx.workspace.id, audit_id)
    if audit.status == "WIPED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "AUDIT_WIPED"})

    doc = db.execute(
        select(UploadedDocument).where(
            UploadedDocument.id == doc_id,
            UploadedDocument.audit_id == audit.id,
            UploadedDocument.workspace_id == ctx.workspace.id,
        )
    ).scalars().first()
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    if body.l2_authorized is True or body.parse_tier == "L2":
        if not settings.l2_vision_api_key.strip():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "l2_unavailable",
                    "message": "L2 visual fallback is unavailable in this environment; you may mark this scanned document as SKIPPED and audit electronic documents first.",
                },
            )
        doc.parse_tier = "L2"
        doc.gate_status = "L2_AUTHORIZED"

    if body.parse_tier == "SKIPPED":
        doc.parse_tier = "SKIPPED"
        doc.gate_status = "SKIPPED_BY_USER"

    if body.doc_type is not None:
        doc.doc_type = body.doc_type

    if body.sheet_selector is not None:
        if doc.sheet_names_json and body.sheet_selector not in doc.sheet_names_json:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "SHEET_NOT_FOUND", "available_sheets": doc.sheet_names_json},
            )
        doc.sheet_selector = body.sheet_selector

    if body.page_range is not None:
        try:
            # Validate range and check overlap with any sibling doc sharing the same sha256
            siblings = list(
                db.execute(
                    select(UploadedDocument).where(
                        UploadedDocument.audit_id == audit.id,
                        UploadedDocument.workspace_id == ctx.workspace.id,
                        UploadedDocument.sha256_hash == doc.sha256_hash,
                        UploadedDocument.id != doc.id,
                    )
                ).scalars().all()
            )
            ranges_to_check = [body.page_range] + [s.page_range for s in siblings if s.page_range]
            parse_and_validate_page_ranges(ranges_to_check, max(doc.page_count, 1))
        except InvalidPageRangeError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "INVALID_PAGE_RANGE", "message": str(exc)},
            )
        doc.page_range = body.page_range

    db.commit()
    return _doc_dto(doc)


@router.delete("/{audit_id}/documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    audit_id: str,
    doc_id: str,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> None:
    db.info["workspace_id"] = ctx.workspace.id
    audit = _get_tenant_audit(db, ctx.workspace.id, audit_id)
    if audit.status != "UPLOADING":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cannot delete document after audit started")
    doc = db.execute(
        select(UploadedDocument).where(
            UploadedDocument.id == doc_id,
            UploadedDocument.audit_id == audit.id,
            UploadedDocument.workspace_id == ctx.workspace.id,
        )
    ).scalars().first()
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    from app.services.storage import delete_isolated_blob

    delete_isolated_blob(doc.storage_key)
    db.delete(doc)
    db.commit()


@router.post("/{audit_id}/run")
async def run_audit(
    audit_id: str,
    body: RunAuditRequest | None = None,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict[str, Any]:
    t0 = time.perf_counter()
    db.info["workspace_id"] = ctx.workspace.id
    audit = _get_tenant_audit(db, ctx.workspace.id, audit_id)
    idem_key = body.idempotency_key if body else None

    if audit.status == "WIPED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "AUDIT_WIPED"})

    # Apply final pre-check parameters set by the user before starting run
    if body is not None and audit.status == "UPLOADING":
        if body.reference_no is not None and body.reference_no.strip():
            audit.reference_no = body.reference_no.strip()
        if body.trade_mode is not None:
            audit.trade_mode = body.trade_mode
        if body.lc_tolerance_pct is not None:
            tol_check = safe_decimal(body.lc_tolerance_pct)
            if not tol_check.invalid and tol_check.value is not None and Decimal("0") <= tol_check.value <= Decimal("0.20"):
                audit.lc_tolerance_pct = str(tol_check.value)
        if body.bound_master_party_id is not None:
            mp_id = body.bound_master_party_id.strip() if body.bound_master_party_id else ""
            if mp_id:
                mp = db.execute(
                    select(MasterParty).where(
                        MasterParty.id == mp_id,
                        MasterParty.workspace_id == ctx.workspace.id,
                    )
                ).scalars().first()
                if mp is None:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail="Bound master party not found in workspace",
                    )
                audit.bound_master_party_id = mp.id
                audit.bound_master_snapshot_json = {
                    "id": mp.id,
                    "workspace_id": mp.workspace_id,
                    "party_role": mp.party_role,
                    "canonical_name": mp.canonical_name,
                    "canonical_address": mp.canonical_address,
                    "source": mp.source,
                }
            else:
                audit.bound_master_party_id = None
                audit.bound_master_snapshot_json = None

    # Idempotent replay if already completed
    if audit.status in ("AUDITED_PASS", "AUDITED_WARN", "AUDITED_FAIL", "EXPORTED"):
        if idem_key and audit.idempotency_key == idem_key:
            return _serialize_audit_detail(db, ctx.workspace.id, audit)
        return _serialize_audit_detail(db, ctx.workspace.id, audit)

    docs = list(
        db.execute(
            select(UploadedDocument)
            .where(UploadedDocument.workspace_id == ctx.workspace.id, UploadedDocument.audit_id == audit.id)
            .order_by(UploadedDocument.created_at.asc())
        ).scalars().all()
    )
    if not docs:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "NO_VALID_DOCUMENTS", "message": "Upload at least 1 valid document before running audit"},
        )
    if len(docs) > settings.max_docs_per_audit:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"code": "MAX_DOCUMENTS_EXCEEDED"})

    for d in docs:
        if d.gate_status == "BLOCKED" or d.parse_tier == "REJECTED":
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"code": "BLOCKED_DOCUMENTS_PRESENT"})
        if d.gate_status == "SCANNED_PENDING" or d.parse_tier == "PENDING":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "SCANNED_DOC_PENDING_DECISION", "doc_id": d.id},
            )

    active_docs = [d for d in docs if d.parse_tier != "SKIPPED"]
    if not active_docs:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"code": "NO_VALID_DOCUMENTS"})

    total_pages = sum(_effective_page_count(d) for d in active_docs)
    if total_pages > settings.max_pages_per_audit:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "MAX_PAGES_EXCEEDED", "total_pages": total_pages, "limit": settings.max_pages_per_audit},
        )

    # Short Atomic Transaction #1: Transition UPLOADING -> PARSING & atomically deduct 1 quota
    res = db.execute(
        update(AuditRun)
        .where(
            AuditRun.id == audit.id,
            AuditRun.workspace_id == ctx.workspace.id,
            AuditRun.status == "UPLOADING",
        )
        .values(status="PARSING", idempotency_key=idem_key)
    )
    if (res.rowcount or 0) == 0:
        db.rollback()
        refreshed = _get_tenant_audit(db, ctx.workspace.id, audit_id)
        if refreshed.status in ("AUDITED_PASS", "AUDITED_WARN", "AUDITED_FAIL", "EXPORTED"):
            return _serialize_audit_detail(db, ctx.workspace.id, refreshed)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "AUDIT_ALREADY_RUNNING"})

    if not consume_audit_quota_atomic(db, ctx.workspace):
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail={"code": "QUOTA_EXHAUSTED", "message": "Monthly audit quota exhausted. Upgrade plan to run new audits."},
        )
    db.commit()

    # Load raw bytes outside DB write lock and offload CPU-heavy work to ProcessPoolExecutor
    doc_specs: list[dict[str, Any]] = []
    for d in docs:
        raw_b = b""
        if d.parse_tier != "SKIPPED" and d.storage_key:
            raw_b = resolve_storage_file(d.storage_key).read_bytes()
        doc_specs.append(
            {
                "doc_id": d.id,
                "doc_type": d.doc_type,
                "parse_tier": d.parse_tier,
                "filename": d.original_filename,
                "sheet_selector": d.sheet_selector,
                "page_range": d.page_range,
                "raw_bytes": raw_b,
                "parser_overrides": {},
            }
        )

    master_baselines = [audit.bound_master_snapshot_json] if audit.bound_master_snapshot_json else []
    try:
        result = await run_parse_and_evaluate_async(
            doc_specs,
            trade_mode=audit.trade_mode,
            lc_tolerance_pct=audit.lc_tolerance_pct,
            reference_date_iso=utc_now().date().isoformat(),
            master_parties_raw=master_baselines,
            max_workers=settings.max_parse_workers,
        )
    except Exception:
        # Roll back status & refund quota cleanly on unexpected parse error
        audit_re = _get_tenant_audit(db, ctx.workspace.id, audit_id)
        audit_re.status = "UPLOADING"
        refund_audit_quota_atomic(db, ctx.workspace)
        db.commit()
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={"code": "PARSE_FAILED"})

    # Short Atomic Transaction #2: Persist ExtractedPayloads & RuleFindings
    mapped_by_id: dict[str, dict[str, Any]] = result["mapped_by_doc_id"]
    rule_out: dict[str, Any] = result["rule_output"]

    db.execute(delete(ExtractedPayload).where(ExtractedPayload.audit_id == audit.id, ExtractedPayload.workspace_id == ctx.workspace.id))
    db.execute(delete(RuleFinding).where(RuleFinding.audit_id == audit.id, RuleFinding.workspace_id == ctx.workspace.id))

    buyer_name = "—"
    inferred_ref = audit.reference_no
    for d in docs:
        mp_data = mapped_by_id.get(d.id) or {}
        st_json = mp_data.get("structured_json") or {}
        if not inferred_ref and (st_json.get("invoice_no") or st_json.get("bl_no")):
            inferred_ref = str(st_json.get("invoice_no") or st_json.get("bl_no"))
        if buyer_name == "—" and st_json.get("consignee"):
            buyer_name = str(st_json["consignee"]).split(",")[0][:80]
        db.add(
            ExtractedPayload(
                workspace_id=ctx.workspace.id,
                audit_id=audit.id,
                document_id=d.id,
                structured_json=st_json,
                anchors_json=mp_data.get("anchors_json") or {},
                confidence_json=mp_data.get("confidence_json") or {},
                parser_overrides_json={},
                document_defects_json={},
            )
        )

    for f in rule_out["findings"]:
        db.add(
            RuleFinding(
                workspace_id=ctx.workspace.id,
                audit_id=audit.id,
                rule_id=f["rule_id"],
                category=f["category"],
                severity=f["severity"],
                status=f["status"],
                title_key=f["title_key"],
                waivable=bool(f["waivable"]),
                requires_human_review=bool(f["requires_human_review"]),
                detail_json=f["detail_json"],
                anchors_json=f["anchors_json"],
                source_doc_types_json=f["source_doc_types"],
            )
        )

    overall = rule_out["overall_status"]
    final_status = "AUDITED_FAIL" if overall == "FAIL" else ("AUDITED_WARN" if overall == "WARN" else "AUDITED_PASS")
    audit_ref = _get_tenant_audit(db, ctx.workspace.id, audit_id)
    audit_ref.status = final_status
    audit_ref.reference_no = inferred_ref or audit_ref.id[:8]
    audit_ref.summary_json = {
        "buyer_name": buyer_name,
        "overall_status": overall,
        "p0_count": rule_out["p0_count"],
        "p1_count": rule_out["p1_count"],
        "info_count": rule_out["info_count"],
        "pass_count": rule_out["pass_count"],
        "skipped_count": rule_out["skipped_count"],
        "doc_count": len(docs),
    }
    audit_ref.expires_at = utc_now() + datetime.timedelta(days=ctx.workspace.retention_days)
    db.commit()

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    logger.info(
        json.dumps(
            {
                "event": "audit_run_completed",
                "workspace_id": ctx.workspace.id,
                "audit_id": audit.id,
                "status": final_status,
                "elapsed_ms": elapsed_ms,
            }
        )
    )
    return _serialize_audit_detail(db, ctx.workspace.id, audit_ref)


@router.get("/{audit_id}")
def get_audit_detail(
    audit_id: str,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict[str, Any]:
    db.info["workspace_id"] = ctx.workspace.id
    audit = _get_tenant_audit(db, ctx.workspace.id, audit_id)
    return _serialize_audit_detail(db, ctx.workspace.id, audit)


@router.get("/{audit_id}/documents/{doc_id}/stream")
def stream_document(
    audit_id: str,
    doc_id: str,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> Response:
    db.info["workspace_id"] = ctx.workspace.id
    audit = _get_tenant_audit(db, ctx.workspace.id, audit_id)
    if audit.status == "WIPED":
        raise HTTPException(status_code=status.HTTP_410_GONE, detail={"code": "AUDIT_WIPED"})

    doc = db.execute(
        select(UploadedDocument).where(
            UploadedDocument.id == doc_id,
            UploadedDocument.audit_id == audit.id,
            UploadedDocument.workspace_id == ctx.workspace.id,
        )
    ).scalars().first()
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    if not doc.storage_key:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail={"code": "AUDIT_WIPED"})
    if not doc.original_filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Document is not a PDF")

    target = resolve_storage_file(doc.storage_key)
    if not target.exists():
        raise HTTPException(status_code=status.HTTP_410_GONE, detail={"code": "FILE_WIPED"})
    return build_byte_range_response(target.read_bytes(), request.headers.get("range"))


@router.get("/{audit_id}/documents/{doc_id}/sheet-preview")
def sheet_preview(
    audit_id: str,
    doc_id: str,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict[str, Any]:
    db.info["workspace_id"] = ctx.workspace.id
    audit = _get_tenant_audit(db, ctx.workspace.id, audit_id)
    if audit.status == "WIPED":
        raise HTTPException(status_code=status.HTTP_410_GONE, detail={"code": "AUDIT_WIPED"})

    doc = db.execute(
        select(UploadedDocument).where(
            UploadedDocument.id == doc_id,
            UploadedDocument.audit_id == audit.id,
            UploadedDocument.workspace_id == ctx.workspace.id,
        )
    ).scalars().first()
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    if not doc.storage_key:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail={"code": "AUDIT_WIPED"})
    if not doc.original_filename.lower().endswith((".xlsx", ".xls")):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "NOT_A_SPREADSHEET", "message": "Sheet preview is only supported for Excel files"},
        )

    target = resolve_storage_file(doc.storage_key)
    if not target.exists():
        raise HTTPException(status_code=status.HTTP_410_GONE, detail={"code": "FILE_WIPED"})
    return build_excel_sheet_preview(target.read_bytes(), doc.original_filename, doc.sheet_selector)


def _rerun_rules_from_payloads(
    db: Session,
    workspace_id: str,
    audit: AuditRun,
    *,
    resolved_parser_rule_ids: set[str],
    preserved_statuses: dict[tuple[str, str], tuple[str, dict[str, Any]]],
) -> None:
    """Re-evaluate all 30 deterministic rules from stored ExtractedPayloads (FREE — zero quota deduction)."""
    payload_rows = list(
        db.execute(
            select(ExtractedPayload).where(
                ExtractedPayload.workspace_id == workspace_id,
                ExtractedPayload.audit_id == audit.id,
            )
        ).scalars().all()
    )
    trade_docs: list[TradeDocumentPayload] = []
    for pr in payload_rows:
        if not pr.structured_json:
            continue
        tp = TradeDocumentPayload.model_validate(pr.structured_json)
        if pr.parser_overrides_json:
            tp = apply_parser_overrides(tp, pr.parser_overrides_json)
        trade_docs.append(tp)

    baselines = [MasterPartyBaseline.model_validate(audit.bound_master_snapshot_json)] if audit.bound_master_snapshot_json else []
    out = evaluate_rules(
        trade_docs,
        RuleEngineConfig(
            trade_mode=audit.trade_mode,
            lc_tolerance_pct=Decimal(audit.lc_tolerance_pct or "0"),
            reference_date=utc_now().date(),
            master_parties=baselines,
        ),
    )

    db.execute(delete(RuleFinding).where(RuleFinding.audit_id == audit.id, RuleFinding.workspace_id == workspace_id))
    for f in out.findings:
        st = f.status
        det = dict(f.detail_json)
        if f.rule_id in resolved_parser_rule_ids and f.severity == "PASS":
            st = "RESOLVED_PARSER"
        key = (f.rule_id, f.title_key)
        if key in preserved_statuses and f.severity in ("P0", "P1"):
            st, extra = preserved_statuses[key]
            det.update(extra)
        db.add(
            RuleFinding(
                workspace_id=workspace_id,
                audit_id=audit.id,
                rule_id=f.rule_id,
                category=f.category,
                severity=f.severity,
                status=st,
                title_key=f.title_key,
                waivable=f.waivable,
                requires_human_review=f.requires_human_review,
                detail_json=det,
                anchors_json=f.anchors_json,
                source_doc_types_json=f.source_doc_types,
            )
        )

    open_p0 = sum(1 for f in out.findings if f.severity == "P0")
    open_p1 = sum(1 for f in out.findings if f.severity == "P1")
    audit.status = "AUDITED_FAIL" if open_p0 > 0 else ("AUDITED_WARN" if open_p1 > 0 else "AUDITED_PASS")
    old_sum = dict(audit.summary_json or {})
    old_sum.update(
        {
            "overall_status": out.overall_status,
            "p0_count": open_p0,
            "p1_count": open_p1,
            "pass_count": out.pass_count,
            "skipped_count": out.skipped_count,
        }
    )
    audit.summary_json = old_sum
    audit.revision += 1


@router.post("/{audit_id}/findings/{finding_id}/resolve")
def resolve_finding(
    audit_id: str,
    finding_id: str,
    body: ResolveFindingRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict[str, Any]:
    db.info["workspace_id"] = ctx.workspace.id
    audit = _get_tenant_audit(db, ctx.workspace.id, audit_id)
    if audit.status == "WIPED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "AUDIT_WIPED"})
    if body.revision is not None and body.revision != audit.revision:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "STALE_REVISION", "current_revision": audit.revision},
        )

    finding = db.execute(
        select(RuleFinding).where(
            RuleFinding.id == finding_id,
            RuleFinding.audit_id == audit.id,
            RuleFinding.workspace_id == ctx.workspace.id,
        )
    ).scalars().first()
    if finding is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Finding not found")

    target_doc: UploadedDocument | None = None
    if body.target_doc_id:
        target_doc = db.execute(
            select(UploadedDocument).where(
                UploadedDocument.id == body.target_doc_id,
                UploadedDocument.audit_id == audit.id,
                UploadedDocument.workspace_id == ctx.workspace.id,
            )
        ).scalars().first()
        if target_doc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target document not found")

    target_is_external = (
        (target_doc is not None and target_doc.doc_type in EXTERNAL_DOC_TYPES)
        or (target_doc is None and bool(finding.source_doc_types_json) and all(dt in EXTERNAL_DOC_TYPES for dt in finding.source_doc_types_json))
    )

    if body.mode == "WAIVE":
        if finding.severity == "P0" and not finding.waivable:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "P0_WAIVE_FORBIDDEN", "message": "Fatal P0 rules cannot be waived"},
            )
        if not body.waive_reason or len(body.waive_reason.strip()) < 2:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "WAIVE_REASON_REQUIRED", "message": "Waive reason must be at least 2 characters"},
            )
        finding.status = "WAIVED"
        det = dict(finding.detail_json or {})
        det["waive_reason"] = body.waive_reason.strip()
        finding.detail_json = det
        audit.revision += 1
        db.commit()
        return _serialize_audit_detail(db, ctx.workspace.id, audit)

    if body.mode == "DOCUMENT_DEFECT":
        if target_is_external and body.apply_to_draft_pdf:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "EXTERNAL_DOC_READONLY", "message": "External B/L, L/C, or PO cannot be overridden into Draft PDF"},
            )
        finding.status = "CONFIRMED_DEFECT"
        det = dict(finding.detail_json or {})
        if body.suggested_value is not None:
            det["suggested_value"] = body.suggested_value
        if body.amendment_note is not None:
            det["amendment_note"] = body.amendment_note
        finding.detail_json = det

        # If internal CI/PL and apply_to_draft_pdf=True, persist draft override in document_defects_json
        if target_doc is not None and target_doc.doc_type in INTERNAL_DOC_TYPES:
            ep = db.execute(
                select(ExtractedPayload).where(
                    ExtractedPayload.document_id == target_doc.id,
                    ExtractedPayload.workspace_id == ctx.workspace.id,
                )
            ).scalars().first()
            if ep is not None:
                defects = dict(ep.document_defects_json or {})
                key = body.field_path or finding.rule_id
                defects[key] = {
                    "finding_id": finding.id,
                    "suggested_value": body.suggested_value,
                    "amendment_note": body.amendment_note,
                    "apply_to_draft_pdf": bool(body.apply_to_draft_pdf),
                }
                ep.document_defects_json = defects
        audit.revision += 1
        db.commit()
        return _serialize_audit_detail(db, ctx.workspace.id, audit)

    # mode == "PARSER_FIX" (Track A: free deterministic re-run; forbidden on external B/L, L/C, PO)
    if target_is_external:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "EXTERNAL_DOC_PARSER_FIX_FORBIDDEN",
                "message": "External documents (Draft B/L, L/C, PO) are read-only and cannot be turned green via PARSER_FIX",
            },
        )
    if body.corrected_value is None or not str(body.corrected_value).strip():
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"code": "EMPTY_CORRECTION_VALUE"})

    # Reject negative numeric override on numeric fields
    fp = (body.field_path or "").strip()
    numeric_hints = ("line_total", "unit_price", "qty", "cartons", "gw", "nw", "cbm", "grand_total")
    if any(h in fp.lower() for h in numeric_hints) or fp == "":
        dec_check = safe_decimal(body.corrected_value)
        if not dec_check.invalid and dec_check.value is not None and dec_check.value < Decimal("0"):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"code": "NEGATIVE_CORRECTION_FORBIDDEN"})

    # Pick internal document payload to patch
    if target_doc is None:
        preferred = next((dt for dt in (finding.source_doc_types_json or []) if dt in INTERNAL_DOC_TYPES), "CI")
        target_doc = db.execute(
            select(UploadedDocument).where(
                UploadedDocument.audit_id == audit.id,
                UploadedDocument.workspace_id == ctx.workspace.id,
                UploadedDocument.doc_type == preferred,
            )
        ).scalars().first()
    if target_doc is None or target_doc.doc_type not in INTERNAL_DOC_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "EXTERNAL_DOC_PARSER_FIX_FORBIDDEN"},
        )

    ep = db.execute(
        select(ExtractedPayload).where(
            ExtractedPayload.document_id == target_doc.id,
            ExtractedPayload.workspace_id == ctx.workspace.id,
        )
    ).scalars().first()
    if ep is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Extracted payload not found")

    overrides = dict(ep.parser_overrides_json or {})
    if not fp:
        # Infer default field path from finding rule & line_no
        lno = (finding.detail_json or {}).get("line_no")
        if finding.rule_id == "R01" and lno:
            fp = f"line_items.{lno}.line_total"
        elif finding.rule_id == "R02":
            fp = "stated_grand_total"
        elif finding.rule_id in ("R03", "R14"):
            fp = "stated_total_cartons"
        elif finding.rule_id == "R09" and lno:
            fp = f"line_items.{lno}.nw"
        else:
            fp = "stated_grand_total"
    overrides[fp] = body.corrected_value.strip()
    ep.parser_overrides_json = overrides

    # Preserve existing CONFIRMED_DEFECT / WAIVED statuses on other findings
    all_existing = list(
        db.execute(
            select(RuleFinding).where(RuleFinding.audit_id == audit.id, RuleFinding.workspace_id == ctx.workspace.id)
        ).scalars().all()
    )
    preserved: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}
    resolved_rules = {finding.rule_id}
    for f0 in all_existing:
        if f0.status == "RESOLVED_PARSER":
            resolved_rules.add(f0.rule_id)
        elif f0.status in ("CONFIRMED_DEFECT", "WAIVED"):
            extra = {k: v for k, v in (f0.detail_json or {}).items() if k in ("suggested_value", "amendment_note", "waive_reason")}
            preserved[(f0.rule_id, f0.title_key)] = (f0.status, extra)

    _rerun_rules_from_payloads(db, ctx.workspace.id, audit, resolved_parser_rule_ids=resolved_rules, preserved_statuses=preserved)
    db.commit()
    return _serialize_audit_detail(db, ctx.workspace.id, audit)


@router.post("/{audit_id}/calibrate-columns")
def calibrate_columns(
    audit_id: str,
    body: CalibrateColumnsRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict[str, Any]:
    """Free column-mapping calibration re-run for cascade >5 error collapse (zero quota deduction)."""
    db.info["workspace_id"] = ctx.workspace.id
    audit = _get_tenant_audit(db, ctx.workspace.id, audit_id)
    if audit.status == "WIPED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "AUDIT_WIPED"})
    if body.revision is not None and body.revision != audit.revision:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "STALE_REVISION", "current_revision": audit.revision})

    target_doc = db.execute(
        select(UploadedDocument).where(
            UploadedDocument.id == body.document_id,
            UploadedDocument.audit_id == audit.id,
            UploadedDocument.workspace_id == ctx.workspace.id,
        )
    ).scalars().first()
    if target_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    if target_doc.doc_type in EXTERNAL_DOC_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "EXTERNAL_DOC_READONLY",
                "message": "External documents (Draft B/L, L/C, PO) are read-only and cannot be column-calibrated",
            },
        )

    ep = db.execute(
        select(ExtractedPayload).where(
            ExtractedPayload.audit_id == audit.id,
            ExtractedPayload.document_id == body.document_id,
            ExtractedPayload.workspace_id == ctx.workspace.id,
        )
    ).scalars().first()
    if ep is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Extracted payload not found")

    if body.swap_nw_gw and ep.structured_json:
        st = dict(ep.structured_json)
        items = list(st.get("line_items") or [])
        for it in items:
            it["nw"], it["gw"] = it.get("gw"), it.get("nw")
        st["line_items"] = items
        ep.structured_json = st
    if body.overrides:
        ov = dict(ep.parser_overrides_json or {})
        ov.update(body.overrides)
        ep.parser_overrides_json = ov

    _rerun_rules_from_payloads(db, ctx.workspace.id, audit, resolved_parser_rule_ids={"R09"}, preserved_statuses={})
    db.commit()
    return _serialize_audit_detail(db, ctx.workspace.id, audit)


@router.get("/{audit_id}/amendment")
def get_amendment(
    audit_id: str,
    lang: Literal["en", "zh", "bilingual"] = Query(default="bilingual"),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict[str, Any]:
    db.info["workspace_id"] = ctx.workspace.id
    audit = _get_tenant_audit(db, ctx.workspace.id, audit_id)
    if audit.status == "WIPED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "AUDIT_WIPED", "message": "Originals and commercial plaintext have been wiped"},
        )
    findings = list(
        db.execute(
            select(RuleFinding).where(RuleFinding.workspace_id == ctx.workspace.id, RuleFinding.audit_id == audit.id)
        ).scalars().all()
    )
    f_dicts = [_finding_dto(f) for f in findings]
    notice = generate_amendment_notice(
        shipment_ref=audit.reference_no or audit.id[:8],
        findings=f_dicts,
        lang=lang,
        plan_tier=ctx.workspace.plan_tier,
    )
    sections = [
        f
        for f in f_dicts
        if f["severity"] in ("P0", "P1") and f["status"] in ("OPEN", "CONFIRMED_DEFECT")
    ]
    notice["sections"] = sections
    notice["footer_brand_mode"] = "WHITE_LABEL" if notice["white_label"] else "BRANDED"
    return notice


@router.post("/{audit_id}/export/draft-pdf")
def export_draft_pdf(
    audit_id: str,
    body: DraftPdfExportRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> Response:
    db.info["workspace_id"] = ctx.workspace.id
    audit = _get_tenant_audit(db, ctx.workspace.id, audit_id)
    if audit.status == "WIPED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "AUDIT_WIPED"})
    if body.human_verified is not True:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "HUMAN_VERIFICATION_REQUIRED", "message": "human_verified=true is required"},
        )

    docs = list(
        db.execute(
            select(UploadedDocument).where(
                UploadedDocument.audit_id == audit.id,
                UploadedDocument.workspace_id == ctx.workspace.id,
                UploadedDocument.doc_type.in_(body.include_docs),
            )
        ).scalars().all()
    )
    if not docs:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "NO_INTERNAL_DOC_FOR_DRAFT", "message": "No internal CI/PL document available for draft export"},
        )

    doc_entries: list[tuple[str, dict[str, Any]]] = []
    for d_item in docs:
        ep = db.execute(
            select(ExtractedPayload).where(
                ExtractedPayload.document_id == d_item.id,
                ExtractedPayload.workspace_id == ctx.workspace.id,
            )
        ).scalars().first()
        payload_dict = dict(ep.structured_json) if (ep and ep.structured_json) else {}
        if ep and ep.document_defects_json:
            for k, v in ep.document_defects_json.items():
                if isinstance(v, dict) and v.get("apply_to_draft_pdf") and v.get("suggested_value") is not None:
                    if k in payload_dict:
                        payload_dict[k] = v["suggested_value"]
                    elif k == "R14":
                        payload_dict["stated_total_cartons"] = v["suggested_value"]
                if isinstance(v, dict) and v.get("amendment_note"):
                    payload_dict["amendment_note"] = v["amendment_note"]
        doc_entries.append((d_item.doc_type, payload_dict))

    primary_doc = docs[0]
    white_label = ctx.workspace.plan_tier.upper() in ("FORWARDER", "ENTERPRISE")
    try:
        pdf_bytes = render_draft_pdf(
            doc_type=primary_doc.doc_type,
            shipment_ref=audit.reference_no or audit.id[:8],
            documents=doc_entries,
            audit_summary=(audit.summary_json or None) if body.include_audit_summary else None,
            human_verified=True,
            white_label=white_label,
            raw_html_fragment=body.custom_note,
        )
    except SecurityBlockedURLError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "SECURITY_URL_BLOCKED", "message": str(exc)},
        )

    audit.human_verified_at = utc_now()
    if audit.status in ("AUDITED_PASS", "AUDITED_WARN", "AUDITED_FAIL"):
        audit.status = "EXPORTED"
    db.commit()

    safe_ref = re.sub(r"[^A-Za-z0-9._-]", "_", audit.reference_no or audit.id[:8])[:64] or audit.id[:8]
    doc_tag = "_".join(d.doc_type for d in docs)
    return Response(
        content=pdf_bytes,
        status_code=status.HTTP_200_OK,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="DRAFT_{doc_tag}_{safe_ref}.pdf"'},
    )


@router.post("/{audit_id}/promote-masters", status_code=status.HTTP_200_OK)
def promote_masters(
    audit_id: str,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict[str, Any]:
    db.info["workspace_id"] = ctx.workspace.id
    audit = _get_tenant_audit(db, ctx.workspace.id, audit_id)
    if audit.status == "WIPED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "AUDIT_WIPED"})

    payloads = list(
        db.execute(
            select(ExtractedPayload).where(
                ExtractedPayload.audit_id == audit.id,
                ExtractedPayload.workspace_id == ctx.workspace.id,
            )
        ).scalars().all()
    )

    parties_added = 0
    hs_added = 0
    for ep in payloads:
        st = ep.structured_json or {}
        for role, field in (("SHIPPER", "shipper"), ("CONSIGNEE", "consignee"), ("NOTIFY", "notify_party")):
            raw_val = (st.get(field) or "").strip()
            if not raw_val or "<" in raw_val or ">" in raw_val:
                continue
            name, addr = _split_party_name_address(raw_val)
            norm = " ".join(name.upper().split())
            exists = db.execute(
                select(MasterParty.id).where(
                    MasterParty.workspace_id == ctx.workspace.id,
                    MasterParty.party_role == role,
                    MasterParty.normalized_name == norm,
                )
            ).scalar()
            if not exists:
                db.add(
                    MasterParty(
                        workspace_id=ctx.workspace.id,
                        party_role=role,
                        canonical_name=name,
                        normalized_name=norm,
                        canonical_address=addr,
                        source="AUTO_PROMOTED",
                        source_audit_id=audit.id,
                    )
                )
                db.flush()
                parties_added += 1

        for it in st.get("line_items") or []:
            ok_hs, cleaned = normalize_hs_digits(it.get("hs_code"))
            if not ok_hs:
                continue
            desc = str(it.get("description") or "").replace("<", "").replace(">", "")[:480]
            exists_hs = db.execute(
                select(MasterHsCode.id).where(
                    MasterHsCode.workspace_id == ctx.workspace.id,
                    MasterHsCode.hs_code == cleaned,
                )
            ).scalar()
            if not exists_hs:
                db.add(
                    MasterHsCode(
                        workspace_id=ctx.workspace.id,
                        hs_code=cleaned,
                        description=desc,
                        source="AUTO_PROMOTED",
                        source_audit_id=audit.id,
                    )
                )
                db.flush()
                hs_added += 1

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
    return {"promoted_parties": parties_added, "promoted_hs_codes": hs_added}


@router.post("/{audit_id}/wipe")
def wipe_audit(
    audit_id: str,
    body: WipeAuditRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict[str, Any]:
    db.info["workspace_id"] = ctx.workspace.id
    audit = _get_tenant_audit(db, ctx.workspace.id, audit_id)
    if audit.status == "PARSING":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "AUDIT_PARSING_IN_PROGRESS"})
    receipt = wipe_single_audit(
        db,
        workspace_id=ctx.workspace.id,
        audit=audit,
        trigger_mode="MANUAL_SINGLE",
        wiped_by=ctx.user.id,
    )
    db.commit()
    return receipt
