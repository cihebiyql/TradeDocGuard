"""Audit lifecycle endpoints: CRUD, manifest lock, bounded upload + gate, ProcessPoolExecutor run with timeout/refund,
Range stream, Excel preview, strict target resolution, date disambiguation, durable column calibration, 3-mode
amendment, authoritative effective-document Draft PDF export, verified master promotion, and atomic wipe."""

from __future__ import annotations

import asyncio
import copy
import datetime
import json
import logging
import re
import time
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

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
from app.services.demo_service import DEMO_CASE_DIR, SCANNED_CASE_DIR
from app.services.parse_pool import build_excel_sheet_preview, run_parse_and_evaluate_async
from app.services.quota_service import (
    consume_audit_quota_atomic,
    consume_l2_pages_atomic,
    current_period_ym,
    get_or_create_quota,
    refund_audit_quota_atomic,
    refund_l2_pages_atomic,
)
from app.services.storage import (
    delete_isolated_blob,
    read_upload_bounded,
    resolve_storage_file,
    sanitize_display_filename,
    write_isolated_blob,
)
from app.services.wipe_service import wipe_single_audit
from doc_core.errors import InvalidPageRangeError
from doc_core.ingestion_gate import inspect_file
from doc_core.l2_adapters import l2_runtime_status
from doc_core.slicing import parse_and_validate_page_ranges
from trade_domain.amendment import generate_amendment_notice
from trade_domain.effective import (
    ITEM_FIELD_ALIASES,
    NUMERIC_ITEM_FIELDS,
    NUMERIC_TOP_FIELDS,
    compute_effective_document,
    parse_field_path,
    same_effective_field,
)
from trade_domain.mapper import compute_document_coverage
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
_VISUAL_DOC_EXTENSIONS = (".pdf", ".jpg", ".jpeg", ".png", ".webp")
_STREAMABLE_MEDIA_TYPES: dict[str, str] = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
_SAMPLE_SHIPMENTS: dict[str, dict[str, Any]] = {
    "case_02_trap": {
        "reference_no": "SAMPLE-INV-2026-002",
        "trade_mode": "TT",
        "files": [
            ("CI", DEMO_CASE_DIR / "CI_2026_002.pdf", "CI_2026_002.pdf"),
            ("PL", DEMO_CASE_DIR / "PL_2026_002.xlsx", "PL_2026_002.xlsx"),
            ("BL", DEMO_CASE_DIR / "Draft_BL_2026_002.pdf", "Draft_BL_2026_002.pdf"),
        ],
    },
    "case_05_scanned_bl": {
        "reference_no": "SAMPLE-SCAN-2026-9901",
        "trade_mode": "TT",
        "files": [
            ("CI", DEMO_CASE_DIR / "CI_2026_002.pdf", "CI_2026_002.pdf"),
            ("PL", DEMO_CASE_DIR / "PL_2026_002.xlsx", "PL_2026_002.xlsx"),
            ("BL", SCANNED_CASE_DIR / "Draft_BL_scanned_no_text.pdf", "Draft_BL_scanned_no_text.pdf"),
        ],
    },
}
_WEIGHT_CALIBRATION_RULES = {"R04", "R05", "R09", "R10"}


def _get_l2_runtime_status() -> dict[str, Any]:
    cfg = settings.l2_vision_config()
    return l2_runtime_status(
        api_key=cfg["api_key"],
        endpoint=cfg["endpoint"],
        model=cfg["model"],
        protocol=cfg["protocol"],
        enable_local_tesseract=cfg["enable_local_tesseract"],
    )
_ENTITY_RULE_TO_ROLE: dict[str, str] = {"R23": "SHIPPER", "R24": "CONSIGNEE", "R25": "NOTIFY"}

_CAL_COL_ALIASES: dict[str, str] = {
    "net_weight": "nw",
    "nw": "nw",
    "gross_weight": "gw",
    "gw": "gw",
    "quantity": "qty",
    "qty": "qty",
    "unit_price": "unit_price",
    "price": "unit_price",
    "amount": "line_total",
    "line_total": "line_total",
    "cartons": "cartons",
    "packages": "cartons",
    "volume": "cbm",
    "cbm": "cbm",
    "hs_code": "hs_code",
    "description": "description",
}

_COL_TO_TOTAL_KEY: dict[str, str] = {
    "nw": "stated_total_nw",
    "gw": "stated_total_gw",
    "cartons": "stated_total_cartons",
    "cbm": "stated_total_cbm",
    "line_total": "stated_grand_total",
}

_CORP_SUFFIX_RE = re.compile(
    r"^(.+?(?:\bCO\.?,?\s*LTD\.?|\bPTE\.?\s*LTD\.?|\bPVT\.?\s*LTD\.?|\bLIMITED|\bLLC|\bL\.L\.C\.|\bINC\.?|\bCORP\.?|\bCORPORATION|\bGMBH|\bS\.A\.|\bB\.V\.|\bS\.R\.L\.|\bPLC))(?:\s*,\s*|\s+)(.+)$",
    re.IGNORECASE,
)


def _as_utc(dt: datetime.datetime) -> datetime.datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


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


def _derive_status_and_outcome(
    overall_status: str,
    p0_count: int,
    p1_count: int,
    coverage_status: str,
    ambiguous_dates: list[Any],
) -> tuple[str, str]:
    """Map rule output to persistent AuditRun.status and summary.audit_outcome (P0-02 & P0-07)."""
    if p0_count > 0 or overall_status == "FAIL":
        return "AUDITED_FAIL", "CRITICAL"
    if overall_status == "REVIEW_REQUIRED" or coverage_status == "UNREADABLE" or len(ambiguous_dates) > 0:
        return "AUDITED_WARN", "REVIEW_REQUIRED"
    if p1_count > 0 or overall_status == "WARN":
        return "AUDITED_WARN", "WARN"
    return "AUDITED_PASS", "PASS"


def _anchor_coord_key(anc: dict[str, Any]) -> tuple[Any, ...]:
    kind = anc.get("kind")
    if kind == "excel_cell":
        return ("excel_cell", anc.get("sheet"), anc.get("row"), anc.get("col"))
    if kind == "pdf_rect":
        return (
            "pdf_rect",
            anc.get("page"),
            round(float(anc.get("x0", 0.0)), 4),
            round(float(anc.get("y0", 0.0)), 4),
            round(float(anc.get("x1", 0.0)), 4),
            round(float(anc.get("y1", 0.0)), 4),
        )
    return (kind,)


def _enrich_finding_payload(
    detail_json: dict[str, Any] | None,
    anchors_json: list[dict[str, Any]] | None,
    source_doc_types: list[str] | None,
    docs: list[UploadedDocument],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Attach real UploadedDocument.id to every correction_target and anchor (P0-03 & Shared API Contract)."""
    doc_by_type = {d.doc_type.upper(): d for d in docs}
    doc_by_id = {d.id: d for d in docs}
    src_types = [str(dt).upper() for dt in (source_doc_types or [])]

    detail = copy.deepcopy(detail_json or {})
    target_anchor_map: dict[tuple[Any, ...], tuple[str, str]] = {}

    targets = detail.get("correction_targets")
    if isinstance(targets, list):
        for t in targets:
            if not isinstance(t, dict):
                continue
            dt = str(t.get("doc_type") or "").upper()
            d = doc_by_type.get(dt)
            if d is not None:
                t["document_id"] = d.id
                t["editable"] = dt in INTERNAL_DOC_TYPES
                if isinstance(t.get("anchor"), dict):
                    t["anchor"]["document_id"] = d.id
                    t["anchor"]["doc_type"] = dt
                    target_anchor_map[_anchor_coord_key(t["anchor"])] = (d.id, dt)
            else:
                t.setdefault("document_id", None)
                t["editable"] = dt in INTERNAL_DOC_TYPES

    enriched_anchors: list[dict[str, Any]] = []
    for idx, raw_anc in enumerate(anchors_json or []):
        if not isinstance(raw_anc, dict):
            continue
        anc = copy.deepcopy(raw_anc)
        existing_id = anc.get("document_id")
        if existing_id and existing_id in doc_by_id:
            anc.setdefault("doc_type", doc_by_id[existing_id].doc_type)
        else:
            matched = target_anchor_map.get(_anchor_coord_key(anc))
            if matched is not None:
                anc["document_id"], anc["doc_type"] = matched
            else:
                chosen: UploadedDocument | None = None
                if len(src_types) == 1:
                    chosen = doc_by_type.get(src_types[0])
                elif anc.get("kind") == "excel_cell":
                    if idx < len(src_types):
                        cand = doc_by_type.get(src_types[idx])
                        if cand and (cand.sheet_names_json or cand.original_filename.lower().endswith((".xlsx", ".xls"))):
                            chosen = cand
                    if chosen is None:
                        sheet_name = anc.get("sheet")
                        for dt in src_types:
                            cand = doc_by_type.get(dt)
                            if cand and sheet_name and sheet_name in (cand.sheet_names_json or []):
                                chosen = cand
                                break
                    if chosen is None:
                        for dt in src_types:
                            cand = doc_by_type.get(dt)
                            if cand and (cand.sheet_names_json or cand.original_filename.lower().endswith((".xlsx", ".xls"))):
                                chosen = cand
                                break
                elif anc.get("kind") == "pdf_rect":
                    if idx < len(src_types):
                        cand = doc_by_type.get(src_types[idx])
                        if cand and cand.original_filename.lower().endswith(_VISUAL_DOC_EXTENSIONS):
                            chosen = cand
                    if chosen is None:
                        for dt in src_types:
                            cand = doc_by_type.get(dt)
                            if cand and cand.original_filename.lower().endswith(_VISUAL_DOC_EXTENSIONS):
                                chosen = cand
                                break
                if chosen is None and idx < len(src_types):
                    chosen = doc_by_type.get(src_types[idx])
                if chosen is not None:
                    anc["document_id"] = chosen.id
                    anc["doc_type"] = chosen.doc_type
        enriched_anchors.append(anc)

    return detail, enriched_anchors


def _enrich_ambiguous_dates(ambiguous_dates: list[dict[str, Any]], docs: list[UploadedDocument]) -> list[dict[str, Any]]:
    doc_by_type = {d.doc_type.upper(): d for d in docs}
    out: list[dict[str, Any]] = []
    for item in ambiguous_dates or []:
        if not isinstance(item, dict):
            continue
        entry = copy.deepcopy(item)
        dt = str(entry.get("doc_type") or "").upper()
        d = doc_by_type.get(dt)
        if d is not None:
            entry["document_id"] = d.id
            if isinstance(entry.get("anchor"), dict):
                entry["anchor"]["document_id"] = d.id
                entry["anchor"]["doc_type"] = dt
        out.append(entry)
    return out


def _finding_semantic_key(
    rule_id: str,
    source_doc_types: list[str] | tuple[str, ...] | None,
    detail: dict[str, Any] | None,
    title_key: str,
) -> tuple[str, tuple[str, ...], str]:
    """Stable semantic identity for preserving operator decisions across reruns (P0-06 & Counterexample 2.4).

    Prioritizes physical 0-based row_index over business line_no so duplicate printed line_no rows NEVER collide.
    """
    det = detail or {}
    doc_prefix = f"{str(det['doc_type']).upper()}:" if det.get("doc_type") else ""
    if det.get("row_index") is not None:
        discriminator = f"{doc_prefix}row:{det['row_index']}"
    elif det.get("line_no") is not None:
        discriminator = f"{doc_prefix}line:{det['line_no']}"
    elif det.get("field"):
        discriminator = f"{doc_prefix}field:{det['field']}"
    elif det.get("party_role"):
        discriminator = f"{doc_prefix}role:{det['party_role']}"
    elif det.get("doc_type"):
        discriminator = f"doc:{str(det['doc_type']).upper()}:{title_key}"
    else:
        discriminator = f"title:{title_key}"
    docs_tuple = tuple(sorted(str(x).upper() for x in (source_doc_types or [])))
    return (rule_id, docs_tuple, discriminator)


def _semantic_key_as_list(key: tuple[str, tuple[str, ...], str]) -> list[Any]:
    return [key[0], list(key[1]), key[2]]


_PRESERVED_DETAIL_KEYS = (
    "operator_decision",
    "target_doc_id",
    "target_doc_type",
    "field_path",
    "suggested_value",
    "amendment_note",
    "apply_to_draft_pdf",
    "waive_reason",
    "waiver_reason",
)


def _collect_preserved_decisions(
    findings: list[RuleFinding],
    *,
    exclude_finding_id: str | None = None,
) -> tuple[set[str], dict[tuple[str, tuple[str, ...], str], tuple[str, dict[str, Any]]]]:
    resolved_rules: set[str] = set()
    preserved: dict[tuple[str, tuple[str, ...], str], tuple[str, dict[str, Any]]] = {}
    for f0 in findings:
        if exclude_finding_id is not None and f0.id == exclude_finding_id:
            continue
        if f0.status == "RESOLVED_PARSER":
            resolved_rules.add(f0.rule_id)
        elif f0.status in ("CONFIRMED_DEFECT", "WAIVED"):
            det = f0.detail_json or {}
            extra = {k: copy.deepcopy(det[k]) for k in _PRESERVED_DETAIL_KEYS if k in det}
            key = _finding_semantic_key(f0.rule_id, f0.source_doc_types_json, det, f0.title_key)
            preserved[key] = (f0.status, extra)
    return resolved_rules, preserved


def _retire_defect_patches_for_finding(
    payload_rows: list[ExtractedPayload],
    *,
    finding_id: str,
    sem_key_list: list[Any],
    field_path: str | None = None,
    target_doc_id: str | None = None,
) -> None:
    """Remove any prior document_defects_json entries belonging to a superseded finding or matching field_path."""
    now = utc_now()
    for ep in payload_rows:
        defects = ep.document_defects_json or {}
        if not defects:
            continue
        items = list((ep.structured_json or {}).get("line_items") or [])
        cleaned: dict[str, Any] = {}
        changed = False
        for k, v in defects.items():
            drop = False
            entry_fp = str(v.get("field_path") or k) if isinstance(v, dict) else str(k)
            if isinstance(v, dict):
                if v.get("finding_id") == finding_id:
                    drop = True
                elif v.get("semantic_key") is not None and v.get("semantic_key") == sem_key_list:
                    drop = True
            if (
                not drop
                and field_path
                and (target_doc_id is None or ep.document_id == target_doc_id)
                and same_effective_field(entry_fp, field_path, items=items)
            ):
                drop = True
            if drop:
                changed = True
            else:
                cleaned[k] = v
        if changed:
            ep.document_defects_json = cleaned
            ep.updated_at = now
            flag_modified(ep, "document_defects_json")


def _retire_parser_overrides_for_field(ep: ExtractedPayload, canonical_fp: str) -> bool:
    """Remove any stale parser_overrides_json entry matching canonical_fp (or its legacy alias)."""
    overrides = ep.parser_overrides_json or {}
    if not overrides:
        return False
    items = list((ep.structured_json or {}).get("line_items") or [])
    cleaned: dict[str, Any] = {}
    changed = False
    for k, v in overrides.items():
        if same_effective_field(str(k), canonical_fp, items=items):
            changed = True
        else:
            cleaned[k] = v
    if changed:
        ep.parser_overrides_json = cleaned
        ep.updated_at = utc_now()
        flag_modified(ep, "parser_overrides_json")
    return changed


def _filter_active_defect_patches(
    defects: dict[str, Any] | None,
    *,
    active_finding_ids: set[str],
    active_sem_keys: set[tuple[str, tuple[str, ...], str]],
) -> dict[str, Any]:
    """Defense-in-depth projection filter: only apply defect patches backed by a currently CONFIRMED_DEFECT finding."""
    if not defects:
        return {}
    out: dict[str, Any] = {}
    for k, v in defects.items():
        if isinstance(v, dict):
            fid = v.get("finding_id")
            sk_raw = v.get("semantic_key")
            has_identity = bool(fid) or isinstance(sk_raw, list)
            if has_identity:
                matched = False
                if fid and str(fid) in active_finding_ids:
                    matched = True
                if not matched and isinstance(sk_raw, list) and len(sk_raw) == 3:
                    sk_tup = (str(sk_raw[0]), tuple(str(x) for x in (sk_raw[1] or [])), str(sk_raw[2]))
                    if sk_tup in active_sem_keys:
                        matched = True
                if not matched:
                    continue
        out[k] = v
    return out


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


class LoadSampleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sample_id: Literal["case_02_trap", "case_05_scanned_bl"] = "case_02_trap"
    auto_authorize_l2: bool = True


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
    """Unified schema supporting both POST /findings/{fid}/resolve (`mode`/`revision`) and PATCH /findings/{fid} (`action`/`expected_revision`)."""

    model_config = ConfigDict(extra="forbid")
    mode: Literal["PARSER_FIX", "DOCUMENT_DEFECT", "WAIVE", "RESOLVE_PARSER", "CONFIRM_DEFECT"] | None = None
    action: Literal["RESOLVE_PARSER", "CONFIRM_DEFECT", "WAIVE", "PARSER_FIX", "DOCUMENT_DEFECT"] | None = None
    target_doc_id: str | None = Field(default=None, max_length=36)
    target_doc_type: Literal["CI", "PL", "BL", "DRAFT_BL", "PO", "LC"] | None = None
    field_path: str | None = Field(default=None, max_length=120)
    corrected_value: str | None = Field(default=None, max_length=1000)
    suggested_value: str | None = Field(default=None, max_length=1000)
    amendment_note: str | None = Field(default=None, max_length=500)
    apply_to_draft_pdf: bool = False
    waive_reason: str | None = Field(default=None, max_length=500)
    waiver_reason: str | None = Field(default=None, max_length=500)
    revision: int | None = None
    expected_revision: int | None = None

    def normalized_mode(self) -> str:
        raw = self.action or self.mode
        if not raw:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "ACTION_REQUIRED", "message": "Either 'action' or 'mode' is required"},
            )
        mapping = {
            "RESOLVE_PARSER": "PARSER_FIX",
            "PARSER_FIX": "PARSER_FIX",
            "CONFIRM_DEFECT": "DOCUMENT_DEFECT",
            "DOCUMENT_DEFECT": "DOCUMENT_DEFECT",
            "WAIVE": "WAIVE",
        }
        return mapping[raw]

    def effective_expected_revision(self) -> int | None:
        return self.expected_revision if self.expected_revision is not None else self.revision

    def effective_waiver_reason(self) -> str | None:
        return self.waiver_reason if self.waiver_reason is not None else self.waive_reason


class ResolveDateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    doc_type: Literal["CI", "PL", "BL", "PO", "LC"]
    field: Literal["invoice_date", "packing_date", "on_board_date", "issue_date", "latest_shipment_date", "expiry_date"]
    resolved_iso_date: str = Field(..., min_length=10, max_length=10)
    expected_revision: int | None = None

    @field_validator("resolved_iso_date")
    @classmethod
    def _v_iso_date(cls, v: str) -> str:
        s = v.strip()
        try:
            datetime.date.fromisoformat(s)
        except ValueError:
            raise ValueError("resolved_iso_date must be a valid YYYY-MM-DD ISO date")
        return s


class CalibrateColumnsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: str | None = None
    column_map: dict[str, str] | None = None
    swap_nw_gw: bool = False
    overrides: dict[str, Any] = Field(default_factory=dict)
    revision: int | None = None
    expected_revision: int | None = None


class DraftPdfExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    human_verified: StrictBool
    include_docs: list[Literal["CI", "PL"]] | None = None
    doc_types: list[Literal["CI", "PL"]] | None = None
    include_audit_summary: bool = True
    custom_note: str | None = Field(default=None, max_length=1000)
    expected_revision: int | None = None

    def requested_doc_types(self) -> list[str]:
        raw = self.doc_types if self.doc_types is not None else (self.include_docs if self.include_docs is not None else ["CI"])
        seen: list[str] = []
        for dt in raw:
            up = dt.upper()
            if up not in seen:
                seen.append(up)
        return seen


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


def _bump_revision_atomic(
    db: Session,
    workspace_id: str,
    audit: AuditRun,
    expected_revision: int | None,
) -> int:
    """Atomic conditional SQL UPDATE incrementing revision iff revision matches & audit is not WIPED (P1-15)."""
    target_rev = expected_revision if expected_revision is not None else audit.revision
    res = db.execute(
        update(AuditRun)
        .where(
            AuditRun.id == audit.id,
            AuditRun.workspace_id == workspace_id,
            AuditRun.revision == target_rev,
            AuditRun.status != "WIPED",
        )
        .values(revision=AuditRun.revision + 1)
        .execution_options(synchronize_session=False)
    )
    if (res.rowcount or 0) == 0:
        db.rollback()
        fresh = db.execute(
            select(AuditRun).where(AuditRun.id == audit.id, AuditRun.workspace_id == workspace_id)
        ).scalars().first()
        if fresh is not None and fresh.status == "WIPED":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "AUDIT_WIPED"})
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "REVISION_CONFLICT",
                "current_revision": fresh.revision if fresh is not None else audit.revision,
                "expected_revision": target_rev,
                "message": "Audit was modified concurrently; please reload the latest revision.",
            },
        )
    db.expire(audit, ["revision"])
    return target_rev + 1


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


def _finding_dto(f: RuleFinding, docs: list[UploadedDocument] | None = None) -> dict[str, Any]:
    if docs is not None:
        det, anchors = _enrich_finding_payload(f.detail_json, f.anchors_json, f.source_doc_types_json, docs)
    else:
        det = copy.deepcopy(f.detail_json or {})
        anchors = copy.deepcopy(f.anchors_json or [])
    summary_en = str(det.get("summary_en") or det.get("summary") or "")
    summary_zh = str(det.get("summary_zh") or "")
    return {
        "id": f.id,
        "rule_id": f.rule_id,
        "category": f.category,
        "severity": f.severity,
        "status": f.status,
        "title_key": f.title_key,
        "waivable": f.waivable,
        "requires_human_review": f.requires_human_review,
        "summary_en": summary_en,
        "summary_zh": summary_zh,
        "detail_json": det,
        "detail": det,
        "anchors_json": anchors,
        "anchors": anchors,
        "source_doc_types": f.source_doc_types_json or [],
    }


def _build_groups(findings: list[RuleFinding], docs: list[UploadedDocument]) -> list[dict[str, Any]]:
    by_r: dict[str, list[dict[str, Any]]] = {}
    for f in findings:
        by_r.setdefault(f.rule_id, []).append(_finding_dto(f, docs=docs))

    groups: list[dict[str, Any]] = []
    if "R00" in by_r:
        kids = by_r["R00"]
        alerts = [k for k in kids if k["severity"] in ("P0", "P1")]
        groups.append(
            {
                "rule_id": "R00",
                "collapsed": False,
                "hit_count": len(alerts),
                "hint_key": "UNREADABLE_LAYOUT_REVIEW",
                "children": kids,
            }
        )
    for i in range(1, 31):
        rid = f"R{i:02d}"
        kids = by_r.get(rid, [])
        alerts = [k for k in kids if k["severity"] in ("P0", "P1") and k["status"] in ("OPEN", "CONFIRMED_DEFECT")]
        collapsed = len(alerts) > 5
        hint = None
        if collapsed:
            hint = "SUGGEST_CALIBRATE_COLUMN_MAPPING" if rid in _WEIGHT_CALIBRATION_RULES else "REVIEW_COLLAPSED_FINDINGS"
        groups.append(
            {
                "rule_id": rid,
                "collapsed": collapsed,
                "hit_count": len(alerts),
                "hint_key": hint,
                "children": kids,
            }
        )
    return groups


def _normalize_summary_dto(audit: AuditRun) -> dict[str, Any]:
    raw = dict(audit.summary_json or {})
    if audit.status == "WIPED":
        raw.setdefault("wiped", True)
        raw.setdefault("coverage_status", "COMPLETE")
        raw.setdefault("coverage", [])
        raw.setdefault("ambiguous_dates", [])
        return raw

    p0 = int(raw.get("p0_count") or 0)
    p1 = int(raw.get("p1_count") or 0)
    cov_st = str(raw.get("coverage_status") or "COMPLETE")
    amb = list(raw.get("ambiguous_dates") or [])
    overall = str(raw.get("overall_status") or ("FAIL" if p0 > 0 else ("WARN" if p1 > 0 else "PASS")))
    if "audit_outcome" not in raw:
        _, outcome = _derive_status_and_outcome(overall, p0, p1, cov_st, amb)
        raw["audit_outcome"] = outcome
    raw.setdefault("coverage_status", cov_st)
    raw.setdefault("coverage", [])
    raw.setdefault("ambiguous_dates", amb)
    return raw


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
        "summary": _normalize_summary_dto(audit),
        "bound_master_party_id": audit.bound_master_party_id,
        "bound_master_removed": bound_master_removed,
        "human_verified_at": audit.human_verified_at.isoformat() if audit.human_verified_at else None,
        "exported_at": audit.exported_at.isoformat() if audit.exported_at else None,
        "expires_at": audit.expires_at.isoformat() if audit.expires_at else None,
        "wiped_at": audit.wiped_at.isoformat() if audit.wiped_at else None,
        "created_at": audit.created_at.isoformat(),
        "documents": [_doc_dto(d) for d in docs],
        "findings": [_finding_dto(f, docs=docs) for f in findings],
        "groups": _build_groups(findings, docs),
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


def _is_exported(a: AuditRun) -> bool:
    return a.status != "WIPED" and (a.exported_at is not None or a.status == "EXPORTED")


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
        if a.status in counts and a.status != "EXPORTED":
            counts[a.status] += 1
        if _is_exported(a):
            counts["EXPORTED"] += 1

    filtered = base_all
    if status_filter and status_filter != "ALL":
        if status_filter == "EXPORTED":
            filtered = [a for a in filtered if _is_exported(a)]
        else:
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
    items = []
    for a in chunk:
        norm_sum = _normalize_summary_dto(a)
        items.append(
            {
                "id": a.id,
                "reference_no": a.reference_no or a.id[:8],
                "buyer_name": (a.summary_json or {}).get("buyer_name", "—") if a.status != "WIPED" else "—",
                "trade_mode": a.trade_mode,
                "status": a.status,
                "exported_at": a.exported_at.isoformat() if a.exported_at else None,
                "p0_count": norm_sum.get("p0_count", 0),
                "p1_count": norm_sum.get("p1_count", 0),
                "pass_count": norm_sum.get("pass_count", 0),
                "doc_count": norm_sum.get("doc_count", 0),
                "summary": norm_sum,
                "expires_at": a.expires_at.isoformat() if a.expires_at else None,
                "wiped_at": a.wiped_at.isoformat() if a.wiped_at else None,
                "created_at": a.created_at.isoformat(),
            }
        )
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


@router.post("/load-sample", status_code=status.HTTP_201_CREATED)
def load_sample_audit(
    body: LoadSampleRequest | None = None,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict[str, Any]:
    """Create a real UPLOADING audit pre-loaded with real golden fixture files (0 quota deducted until /run)."""
    db.info["workspace_id"] = ctx.workspace.id
    req = body or LoadSampleRequest()
    spec = _SAMPLE_SHIPMENTS[req.sample_id]

    now = utc_now()
    audit = AuditRun(
        workspace_id=ctx.workspace.id,
        created_by=ctx.user.id,
        reference_no=spec["reference_no"],
        trade_mode=spec["trade_mode"],
        lc_tolerance_pct="0",
        status="UPLOADING",
        revision=1,
        summary_json={},
        expires_at=now + datetime.timedelta(days=ctx.workspace.retention_days),
        created_at=now,
    )

    l2_stat = _get_l2_runtime_status()
    l2_available = bool(l2_stat.get("available"))
    q = get_or_create_quota(db, ctx.workspace)
    l2_remaining = max(q.l2_pages_limit - q.l2_pages_used, 0)

    written_keys: list[str] = []
    try:
        db.add(audit)
        db.flush()

        for dtype, file_path, fname in spec["files"]:
            raw_bytes = Path(file_path).read_bytes()
            gate = inspect_file(raw_bytes, fname)
            if gate.gate_status == "BLOCKED":
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail={"code": "SAMPLE_FIXTURE_BLOCKED", "filename": fname, "gate_error_code": gate.gate_error_code},
                )
            storage_key = write_isolated_blob(raw_bytes)
            written_keys.append(storage_key)

            if gate.gate_status == "PASSED_L1":
                parse_tier = "L1"
                gate_status = gate.gate_status
            else:
                need_pages = max(gate.page_count, 1)
                if req.auto_authorize_l2 and l2_available and l2_remaining >= need_pages:
                    parse_tier = "L2"
                    gate_status = "AUTHORIZED_L2"
                    l2_remaining -= need_pages
                else:
                    parse_tier = "PENDING"
                    gate_status = "SCANNED_PENDING"

            db.add(
                UploadedDocument(
                    workspace_id=ctx.workspace.id,
                    audit_id=audit.id,
                    doc_type=dtype,
                    original_filename=fname,
                    storage_key=storage_key,
                    sha256_hash=gate.sha256_hash,
                    file_size_bytes=len(raw_bytes),
                    page_count=gate.page_count,
                    sheet_names_json=gate.sheet_names,
                    sheet_selector=(gate.sheet_names[0] if gate.sheet_names else None),
                    parse_tier=parse_tier,
                    gate_status=gate_status,
                    gate_error_code=gate.gate_error_code,
                )
            )
        db.commit()
    except Exception:
        db.rollback()
        for k in written_keys:
            delete_isolated_blob(k)
        raise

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
    if audit.status != "UPLOADING":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "MANIFEST_LOCKED", "message": "Document manifest is locked once audit execution starts"},
        )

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
    if any(d.doc_type == dtype for d in existing_docs):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "DUPLICATE_DOC_TYPE",
                "doc_type": dtype,
                "message": f"A {dtype} document is already uploaded in this shipment. Remove it before uploading another.",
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

    # Counterexample 2.5A: Revalidate AuditRun.status in a fresh write transaction right before commit
    # (ending any earlier SQLite WAL read snapshot and bypassing identity-map cache).
    ws_id = ctx.workspace.id
    db.rollback()
    db.expire(audit)
    db.info["workspace_id"] = ws_id
    try:
        lock_res = db.execute(
            update(AuditRun)
            .where(
                AuditRun.id == audit_id,
                AuditRun.workspace_id == ws_id,
                AuditRun.status == "UPLOADING",
                AuditRun.wiped_at.is_(None),
            )
            .values(revision=AuditRun.revision)
            .execution_options(synchronize_session=False)
        )
        fresh_status = db.execute(
            select(AuditRun.status)
            .where(
                AuditRun.id == audit_id,
                AuditRun.workspace_id == ws_id,
            )
            .execution_options(populate_existing=True)
        ).scalar()
        if (lock_res.rowcount or 0) == 0 or fresh_status != "UPLOADING":
            db.rollback()
            delete_isolated_blob(storage_key)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "MANIFEST_LOCKED",
                    "status": fresh_status,
                    "message": "Document manifest is locked or audit was wiped before upload could commit.",
                },
            )

        fresh_docs = list(
            db.execute(
                select(UploadedDocument).where(
                    UploadedDocument.workspace_id == ctx.workspace.id,
                    UploadedDocument.audit_id == audit_id,
                    UploadedDocument.parse_tier != "REJECTED",
                )
            ).scalars().all()
        )
        if len(fresh_docs) >= settings.max_docs_per_audit:
            db.rollback()
            delete_isolated_blob(storage_key)
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "MAX_DOCUMENTS_EXCEEDED",
                    "message": f"Maximum {settings.max_docs_per_audit} documents allowed per audit",
                },
            )
        if any(d.doc_type == dtype for d in fresh_docs):
            db.rollback()
            delete_isolated_blob(storage_key)
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "DUPLICATE_DOC_TYPE",
                    "doc_type": dtype,
                    "message": f"A {dtype} document is already uploaded in this shipment. Remove it before uploading another.",
                },
            )

        doc = UploadedDocument(
            workspace_id=ctx.workspace.id,
            audit_id=audit_id,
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
    except HTTPException:
        raise
    except Exception:
        db.rollback()
        delete_isolated_blob(storage_key)
        raise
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
    if audit.status != "UPLOADING":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "MANIFEST_LOCKED", "message": "Document manifest is locked once audit execution starts"},
        )

    doc = db.execute(
        select(UploadedDocument).where(
            UploadedDocument.id == doc_id,
            UploadedDocument.audit_id == audit.id,
            UploadedDocument.workspace_id == ctx.workspace.id,
        )
    ).scalars().first()
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    wants_l2 = body.l2_authorized is True or body.parse_tier == "L2"
    if wants_l2:
        l2_stat = _get_l2_runtime_status()
        if not l2_stat.get("available"):
            # Honest P0-15 gate: fail clearly when neither cloud vision key nor local Tesseract OCR is available
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "l2_unavailable",
                    "message": "L2 visual fallback is unavailable in this environment; you may mark this scanned document as SKIPPED and audit electronic documents first.",
                },
            )

    if body.doc_type is not None and body.doc_type != doc.doc_type:
        dup = db.execute(
            select(UploadedDocument.id).where(
                UploadedDocument.workspace_id == ctx.workspace.id,
                UploadedDocument.audit_id == audit.id,
                UploadedDocument.id != doc.id,
                UploadedDocument.parse_tier != "REJECTED",
                UploadedDocument.doc_type == body.doc_type,
            )
        ).scalar()
        if dup is not None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "DUPLICATE_DOC_TYPE",
                    "doc_type": body.doc_type,
                    "message": f"Another document in this shipment already has type {body.doc_type}.",
                },
            )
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

    if wants_l2:
        doc.parse_tier = "L2"
        need_pages = _effective_page_count(doc)
        q = get_or_create_quota(db, ctx.workspace)
        remaining = q.l2_pages_limit - q.l2_pages_used
        if remaining < need_pages:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail={
                    "code": "L2_QUOTA_EXHAUSTED",
                    "needed_pages": need_pages,
                    "remaining_pages": max(remaining, 0),
                    "message": "Monthly L2 OCR page quota exhausted. Upgrade plan or mark scanned document as SKIPPED.",
                },
            )
        doc.gate_status = "AUTHORIZED_L2"
    elif body.parse_tier == "SKIPPED":
        doc.parse_tier = "SKIPPED"
        doc.gate_status = "SKIPPED_BY_USER"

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
    if audit.status == "WIPED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "AUDIT_WIPED"})
    if audit.status != "UPLOADING":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "MANIFEST_LOCKED", "message": "Cannot delete document after audit started"},
        )
    doc = db.execute(
        select(UploadedDocument).where(
            UploadedDocument.id == doc_id,
            UploadedDocument.audit_id == audit.id,
            UploadedDocument.workspace_id == ctx.workspace.id,
        )
    ).scalars().first()
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    delete_isolated_blob(doc.storage_key)
    db.delete(doc)
    db.commit()


class _ParseAttemptSupersededError(Exception):
    """Internal sentinel raised when a parsing attempt was superseded by recovery or wipe."""


def _rollback_failed_run(
    db: Session,
    ctx: AuthContext,
    audit_id: str,
    charged_period: str,
    *,
    attempt_id: str | None = None,
    l2_pages_charged: int = 0,
) -> None:
    """Reset PARSING audit back to UPLOADING and refund exact charged audit + L2 quota iff attempt_id still owns it."""
    try:
        db.rollback()
        db.info["workspace_id"] = ctx.workspace.id
        audit_re = db.execute(
            select(AuditRun)
            .where(AuditRun.id == audit_id, AuditRun.workspace_id == ctx.workspace.id)
            .execution_options(populate_existing=True)
        ).scalars().first()
        if audit_re is None or audit_re.status != "PARSING" or audit_re.wiped_at is not None:
            return
        cur_attempt = (audit_re.summary_json or {}).get("_parsing_attempt_id")
        if attempt_id is not None and cur_attempt != attempt_id:
            return
        period = audit_re.quota_charged_period or charged_period
        audit_re.status = "UPLOADING"
        audit_re.parsing_started_at = None
        audit_re.quota_charged_period = None
        new_sum = dict(audit_re.summary_json or {})
        new_sum.pop("_parsing_attempt_id", None)
        recorded_l2 = int(new_sum.pop("_charged_l2_pages", 0) or 0)
        l2_to_refund = recorded_l2 if recorded_l2 > 0 else l2_pages_charged
        audit_re.summary_json = new_sum
        flag_modified(audit_re, "summary_json")
        refund_audit_quota_atomic(db, ctx.workspace, period_ym=period)
        if l2_to_refund > 0:
            refund_l2_pages_atomic(db, ctx.workspace, l2_to_refund, period_ym=period)
        db.commit()
    except Exception:
        db.rollback()
        logger.exception(json.dumps({"event": "audit_run_rollback_failed", "workspace_id": ctx.workspace.id, "audit_id": audit_id}))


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

    seen_types: set[str] = set()
    for d in docs:
        if d.gate_status == "BLOCKED" or d.parse_tier == "REJECTED":
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"code": "BLOCKED_DOCUMENTS_PRESENT"})
        if d.gate_status == "SCANNED_PENDING" or d.parse_tier == "PENDING":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "SCANNED_DOC_PENDING_DECISION", "doc_id": d.id},
            )
        if d.doc_type in seen_types:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "DUPLICATE_DOC_TYPE", "doc_type": d.doc_type},
            )
        seen_types.add(d.doc_type)

    active_docs = [d for d in docs if d.parse_tier != "SKIPPED"]
    if not active_docs:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"code": "NO_VALID_DOCUMENTS"})

    total_pages = sum(_effective_page_count(d) for d in active_docs)
    if total_pages > settings.max_pages_per_audit:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "MAX_PAGES_EXCEEDED", "total_pages": total_pages, "limit": settings.max_pages_per_audit},
        )

    # Short Atomic Transaction #1: Transition UPLOADING -> PARSING, record attempt token & atomically deduct audit + L2 quota
    l2_pages_needed = sum(_effective_page_count(d) for d in active_docs if d.parse_tier == "L2")
    now = utc_now()
    charged_period = current_period_ym()
    attempt_id = str(uuid.uuid4())
    parsing_summary = dict(audit.summary_json or {})
    parsing_summary["_parsing_attempt_id"] = attempt_id
    parsing_summary["_charged_l2_pages"] = l2_pages_needed
    res = db.execute(
        update(AuditRun)
        .where(
            AuditRun.id == audit.id,
            AuditRun.workspace_id == ctx.workspace.id,
            AuditRun.status == "UPLOADING",
            AuditRun.wiped_at.is_(None),
        )
        .values(
            status="PARSING",
            idempotency_key=idem_key,
            parsing_started_at=now,
            quota_charged_period=charged_period,
            summary_json=parsing_summary,
        )
        .execution_options(synchronize_session=False)
    )
    if (res.rowcount or 0) == 0:
        db.rollback()
        refreshed = _get_tenant_audit(db, ctx.workspace.id, audit_id)
        if refreshed.status == "WIPED":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "AUDIT_WIPED"})
        if refreshed.status in ("AUDITED_PASS", "AUDITED_WARN", "AUDITED_FAIL", "EXPORTED"):
            return _serialize_audit_detail(db, ctx.workspace.id, refreshed)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "AUDIT_ALREADY_RUNNING"})

    if not consume_audit_quota_atomic(db, ctx.workspace, period_ym=charged_period):
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail={"code": "QUOTA_EXHAUSTED", "message": "Monthly audit quota exhausted. Upgrade plan to run new audits."},
        )
    if l2_pages_needed > 0 and not consume_l2_pages_atomic(
        db, ctx.workspace, l2_pages_needed, period_ym=charged_period
    ):
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail={
                "code": "L2_QUOTA_EXHAUSTED",
                "needed_pages": l2_pages_needed,
                "message": "Monthly L2 OCR page quota exhausted. Upgrade plan or mark scanned document as SKIPPED.",
            },
        )
    db.commit()
    db.expire(audit)

    # Everything after quota deduction runs inside a full try/except that refunds exact charged_period on failure (P0-10)
    try:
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
        result = await run_parse_and_evaluate_async(
            doc_specs,
            trade_mode=audit.trade_mode,
            lc_tolerance_pct=audit.lc_tolerance_pct,
            reference_date_iso=utc_now().date().isoformat(),
            master_parties_raw=master_baselines,
            l2_vision_cfg=settings.l2_vision_config(),
            max_workers=settings.max_parse_workers,
            timeout_seconds=float(settings.parse_timeout_seconds),
        )

        # Short Atomic Transaction #2: Re-verify fresh DB state & attempt_id under write lock BEFORE writing anything!
        db.rollback()
        db.info["workspace_id"] = ctx.workspace.id
        lock_res = db.execute(
            update(AuditRun)
            .where(
                AuditRun.id == audit_id,
                AuditRun.workspace_id == ctx.workspace.id,
                AuditRun.status == "PARSING",
                AuditRun.wiped_at.is_(None),
            )
            .values(parsing_started_at=AuditRun.parsing_started_at)
            .execution_options(synchronize_session=False)
        )
        audit_ref = db.execute(
            select(AuditRun)
            .where(AuditRun.id == audit_id, AuditRun.workspace_id == ctx.workspace.id)
            .execution_options(populate_existing=True)
        ).scalars().first()
        cur_attempt = (audit_ref.summary_json or {}).get("_parsing_attempt_id") if audit_ref is not None else None
        if (
            (lock_res.rowcount or 0) == 0
            or audit_ref is None
            or audit_ref.status != "PARSING"
            or audit_ref.wiped_at is not None
            or cur_attempt != attempt_id
        ):
            db.rollback()
            raise _ParseAttemptSupersededError()

        mapped_by_id: dict[str, dict[str, Any]] = result["mapped_by_doc_id"]
        rule_out: dict[str, Any] = result["rule_output"]

        db.execute(delete(ExtractedPayload).where(ExtractedPayload.audit_id == audit_ref.id, ExtractedPayload.workspace_id == ctx.workspace.id))
        db.execute(delete(RuleFinding).where(RuleFinding.audit_id == audit_ref.id, RuleFinding.workspace_id == ctx.workspace.id))

        buyer_name = "—"
        inferred_ref = audit_ref.reference_no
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
                    audit_id=audit_ref.id,
                    document_id=d.id,
                    structured_json=st_json,
                    anchors_json=mp_data.get("anchors_json") or {},
                    confidence_json=mp_data.get("confidence_json") or {},
                    parser_overrides_json={},
                    document_defects_json={},
                )
            )

        for f in rule_out["findings"]:
            enriched_det, enriched_anc = _enrich_finding_payload(
                f.get("detail_json"),
                f.get("anchors_json"),
                f.get("source_doc_types"),
                docs,
            )
            db.add(
                RuleFinding(
                    workspace_id=ctx.workspace.id,
                    audit_id=audit_ref.id,
                    rule_id=f["rule_id"],
                    category=f["category"],
                    severity=f["severity"],
                    status=f["status"],
                    title_key=f["title_key"],
                    waivable=bool(f["waivable"]),
                    requires_human_review=bool(f["requires_human_review"]),
                    detail_json=enriched_det,
                    anchors_json=enriched_anc,
                    source_doc_types_json=f["source_doc_types"],
                )
            )

        overall = str(rule_out["overall_status"])
        p0_count = int(rule_out["p0_count"])
        p1_count = int(rule_out["p1_count"])
        pass_count = int(rule_out["pass_count"])
        coverage_status = str(rule_out.get("coverage_status") or "COMPLETE")
        coverage_list = list(rule_out.get("coverage") or [])
        ambiguous_dates = _enrich_ambiguous_dates(list(rule_out.get("ambiguous_dates") or []), docs)

        final_status, audit_outcome = _derive_status_and_outcome(
            overall, p0_count, p1_count, coverage_status, ambiguous_dates
        )

        audit_ref.status = final_status
        audit_ref.parsing_started_at = None
        audit_ref.reference_no = inferred_ref or audit_ref.id[:8]

        # P0-02: Auto-refund quota if document set is UNREADABLE and produced zero applicable rule checks
        non_r00_evaluated = sum(
            1 for f in rule_out["findings"] if f.get("rule_id") != "R00" and f.get("severity") != "SKIPPED"
        )
        quota_refunded = False
        if coverage_status == "UNREADABLE" and non_r00_evaluated == 0 and p0_count == 0:
            period_to_refund = audit_ref.quota_charged_period or charged_period
            refund_audit_quota_atomic(db, ctx.workspace, period_ym=period_to_refund)
            if l2_pages_needed > 0:
                refund_l2_pages_atomic(db, ctx.workspace, l2_pages_needed, period_ym=period_to_refund)
            audit_ref.quota_charged_period = None
            quota_refunded = True

        audit_ref.summary_json = {
            "buyer_name": buyer_name,
            "overall_status": overall,
            "audit_outcome": audit_outcome,
            "coverage_status": coverage_status,
            "coverage": coverage_list,
            "ambiguous_dates": ambiguous_dates,
            "p0_count": p0_count,
            "p1_count": p1_count,
            "info_count": rule_out["info_count"],
            "pass_count": pass_count,
            "skipped_count": rule_out["skipped_count"],
            "doc_count": len(docs),
            "quota_refunded": quota_refunded,
        }
        flag_modified(audit_ref, "summary_json")
        audit_ref.expires_at = _as_utc(audit_ref.created_at) + datetime.timedelta(days=ctx.workspace.retention_days)
        db.commit()
    except _ParseAttemptSupersededError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "PARSE_ATTEMPT_SUPERSEDED",
                "message": "Parsing attempt was superseded by recovery or wipe; results discarded.",
            },
        )
    except asyncio.TimeoutError:
        _rollback_failed_run(db, ctx, audit_id, charged_period, attempt_id=attempt_id, l2_pages_charged=l2_pages_needed)
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail={"code": "PARSE_TIMEOUT", "message": "Document parsing timed out; quota has been refunded."},
        )
    except HTTPException:
        _rollback_failed_run(db, ctx, audit_id, charged_period, attempt_id=attempt_id, l2_pages_charged=l2_pages_needed)
        raise
    except Exception:
        _rollback_failed_run(db, ctx, audit_id, charged_period, attempt_id=attempt_id, l2_pages_charged=l2_pages_needed)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "PARSE_FAILED", "message": "Document parsing failed; quota has been refunded."},
        )

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    logger.info(
        json.dumps(
            {
                "event": "audit_run_completed",
                "workspace_id": ctx.workspace.id,
                "audit_id": audit.id,
                "status": final_status,
                "audit_outcome": audit_outcome,
                "coverage_status": coverage_status,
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
    ext = Path(doc.original_filename).suffix.lower()
    media_type = _STREAMABLE_MEDIA_TYPES.get(ext)
    if not media_type:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Document is not a streamable PDF or image",
        )

    target = resolve_storage_file(doc.storage_key)
    if not target.exists():
        raise HTTPException(status_code=status.HTTP_410_GONE, detail={"code": "FILE_WIPED"})
    return build_byte_range_response(target.read_bytes(), request.headers.get("range"), content_type=media_type)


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


def _build_effective_trade_payload(pr: ExtractedPayload) -> TradeDocumentPayload | None:
    """Compute authoritative effective TradeDocumentPayload for rule evaluation (recalculate_totals=False, P0-04)."""
    if not pr.structured_json:
        return None
    eff_dict = compute_effective_document(
        pr.structured_json,
        parser_overrides=pr.parser_overrides_json or None,
        approved_doc_patches=None,
        recalculate_totals=False,
    )
    tp = TradeDocumentPayload.model_validate(eff_dict)
    # Recompute extraction coverage if parser overrides or calibration modified extracted values
    if pr.parser_overrides_json or pr.calibration_map_json:
        prev_cell_errors = list(tp.coverage.cell_errors) if tp.coverage is not None else []
        recomp = compute_document_coverage(tp)
        if prev_cell_errors:
            recomp.cell_errors = prev_cell_errors
            if recomp.coverage_status == "COMPLETE":
                recomp.coverage_status = "PARTIAL"
        tp.coverage = recomp
    return tp


def _rerun_rules_from_payloads(
    db: Session,
    workspace_id: str,
    audit: AuditRun,
    *,
    resolved_parser_rule_ids: set[str],
    preserved_statuses: dict[tuple[str, tuple[str, ...], str], tuple[str, dict[str, Any]]],
) -> None:
    """Re-evaluate all 30 deterministic rules from effective ExtractedPayloads (FREE — zero quota deduction)."""
    docs = list(
        db.execute(
            select(UploadedDocument)
            .where(UploadedDocument.workspace_id == workspace_id, UploadedDocument.audit_id == audit.id)
            .order_by(UploadedDocument.created_at.asc())
        ).scalars().all()
    )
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
        tp = _build_effective_trade_payload(pr)
        if tp is not None:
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
        enriched_det, enriched_anc = _enrich_finding_payload(
            f.detail_json,
            f.anchors_json,
            f.source_doc_types,
            docs,
        )
        if f.rule_id in resolved_parser_rule_ids and f.severity == "PASS":
            st = "RESOLVED_PARSER"
        sem_key = _finding_semantic_key(f.rule_id, f.source_doc_types, enriched_det, f.title_key)
        if sem_key in preserved_statuses and f.severity in ("P0", "P1"):
            st, extra = preserved_statuses[sem_key]
            enriched_det.update(extra)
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
                detail_json=enriched_det,
                anchors_json=enriched_anc,
                source_doc_types_json=f.source_doc_types,
            )
        )

    ambiguous_dates = _enrich_ambiguous_dates(list(out.ambiguous_dates or []), docs)
    final_status, audit_outcome = _derive_status_and_outcome(
        out.overall_status,
        out.p0_count,
        out.p1_count,
        out.coverage_status,
        ambiguous_dates,
    )
    audit.status = final_status
    old_sum = dict(audit.summary_json or {})
    old_sum.update(
        {
            "overall_status": out.overall_status,
            "audit_outcome": audit_outcome,
            "coverage_status": out.coverage_status,
            "coverage": [c.model_dump(mode="json") for c in out.coverage],
            "ambiguous_dates": ambiguous_dates,
            "p0_count": out.p0_count,
            "p1_count": out.p1_count,
            "info_count": out.info_count,
            "pass_count": out.pass_count,
            "skipped_count": out.skipped_count,
        }
    )
    audit.summary_json = old_sum
    flag_modified(audit, "summary_json")


def _target_matches_field_path(
    req_fp: str,
    target: dict[str, Any],
    items: list[dict[str, Any]] | None = None,
) -> bool:
    """Match a user-supplied field_path or alias strictly against a server-generated correction target."""
    t_fp = str(target.get("field_path") or "").strip()
    if not t_fp:
        return False
    req_clean = req_fp.strip()
    if req_clean == t_fp:
        return True
    if req_clean.lower() == str(target.get("field") or "").lower():
        return True

    r_scope, r_loc, r_fname, r_mode = parse_field_path(req_clean)
    t_scope, t_loc, t_fname, t_mode = parse_field_path(t_fp)

    if r_scope == "top" and t_scope == "top" and r_fname is not None and r_fname == t_fname:
        return True

    if r_scope == "line_items" and t_scope == "line_items" and r_fname is not None and r_fname == t_fname:
        # Physical 0-based row_index takes strict precedence so duplicate printed line_no rows NEVER collide
        t_row_idx = target.get("row_index")
        t_line_no = target.get("line_no")
        if r_mode == "index":
            if t_row_idx is not None:
                return r_loc == int(t_row_idx)
            if t_mode == "index":
                return r_loc == t_loc
            return False
        # r_mode == "line_no" (legacy dot form e.g. line_items.1.line_total)
        if t_line_no is not None:
            return r_loc == int(t_line_no)
        if t_mode == "line_no":
            return r_loc == t_loc
        if items and r_loc is not None and t_row_idx is not None and 0 <= int(t_row_idx) < len(items):
            return int(items[int(t_row_idx)].get("line_no", int(t_row_idx) + 1)) == r_loc
        return False

    # Shorthand item-field alias (e.g. "net_weight", "gross_weight", "nw", "gw", "amount")
    if t_scope == "line_items" and t_fname is not None:
        alias = ITEM_FIELD_ALIASES.get(req_clean.lower())
        if alias is not None and alias == t_fname:
            return True

    return False


def _select_strict_correction_target(
    *,
    req_fp: str | None,
    finding: RuleFinding,
    docs: list[UploadedDocument],
    target_doc: UploadedDocument | None,
    items_by_doc_id: dict[str, list[dict[str, Any]]],
    require_editable: bool = True,
) -> tuple[dict[str, Any], UploadedDocument]:
    """Validate and resolve a correction target strictly from finding.detail_json['correction_targets'] (P0-03 & 2.3)."""
    enriched_det, _ = _enrich_finding_payload(finding.detail_json, finding.anchors_json, finding.source_doc_types_json, docs)
    raw_targets = enriched_det.get("correction_targets")
    if not isinstance(raw_targets, list) or not raw_targets:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "INVALID_CORRECTION_TARGET",
                "message": "This finding exposes no editable correction targets.",
            },
        )

    doc_by_id = {d.id: d for d in docs}
    doc_by_type = {d.doc_type.upper(): d for d in docs}

    if require_editable:
        eligible_targets = [
            t
            for t in raw_targets
            if isinstance(t, dict) and t.get("editable") and str(t.get("doc_type", "")).upper() in INTERNAL_DOC_TYPES
        ]
    else:
        eligible_targets = [t for t in raw_targets if isinstance(t, dict)]

    if target_doc is not None:
        candidates = [
            t
            for t in eligible_targets
            if t.get("document_id") == target_doc.id or str(t.get("doc_type", "")).upper() == target_doc.doc_type.upper()
        ]
    else:
        candidates = eligible_targets

    if not candidates:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "INVALID_CORRECTION_TARGET",
                "message": "No valid correction target exists for the selected document.",
            },
        )

    fp_clean = (req_fp or "").strip()
    if not fp_clean:
        if len(candidates) == 1:
            chosen_target = candidates[0]
        else:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "INVALID_CORRECTION_TARGET",
                    "reason": "FIELD_PATH_REQUIRED",
                    "message": "Multiple target fields exist for this finding; please specify field_path explicitly.",
                    "available_targets": [
                        {"document_id": t.get("document_id"), "doc_type": t.get("doc_type"), "field_path": t.get("field_path")}
                        for t in candidates
                    ],
                },
            )
    else:
        matched: list[dict[str, Any]] = []
        for t in candidates:
            did = str(t.get("document_id") or "")
            items = items_by_doc_id.get(did)
            if _target_matches_field_path(fp_clean, t, items=items):
                matched.append(t)
        if not matched:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "INVALID_CORRECTION_TARGET",
                    "message": f"Field '{fp_clean}' is not a valid correction target for rule {finding.rule_id}.",
                    "available_targets": [
                        {"document_id": t.get("document_id"), "doc_type": t.get("doc_type"), "field_path": t.get("field_path")}
                        for t in candidates
                    ],
                },
            )
        if len(matched) > 1:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "INVALID_CORRECTION_TARGET",
                    "reason": "AMBIGUOUS_CORRECTION_TARGET",
                    "message": "Multiple targets match; please specify target_doc_id or exact field_path.",
                    "available_targets": [
                        {"document_id": t.get("document_id"), "doc_type": t.get("doc_type"), "field_path": t.get("field_path")}
                        for t in matched
                    ],
                },
            )
        chosen_target = matched[0]

    resolved_doc = target_doc
    if resolved_doc is None:
        tid = chosen_target.get("document_id")
        tdt = str(chosen_target.get("doc_type") or "").upper()
        resolved_doc = doc_by_id.get(str(tid)) if tid else doc_by_type.get(tdt)
    if resolved_doc is None or (require_editable and resolved_doc.doc_type not in INTERNAL_DOC_TYPES):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "EXTERNAL_DOC_READONLY", "message": "External documents are read-only"},
        )
    return chosen_target, resolved_doc


def _handle_finding_resolution(
    audit_id: str,
    finding_id: str,
    body: ResolveFindingRequest,
    ctx: AuthContext,
    db: Session,
) -> dict[str, Any]:
    db.info["workspace_id"] = ctx.workspace.id
    audit = _get_tenant_audit(db, ctx.workspace.id, audit_id)
    if audit.status == "WIPED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "AUDIT_WIPED"})

    mode = body.normalized_mode()
    expected_rev = body.effective_expected_revision()
    if expected_rev is not None and expected_rev != audit.revision:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "REVISION_CONFLICT", "current_revision": audit.revision, "expected_revision": expected_rev},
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

    docs = list(
        db.execute(
            select(UploadedDocument)
            .where(UploadedDocument.workspace_id == ctx.workspace.id, UploadedDocument.audit_id == audit.id)
            .order_by(UploadedDocument.created_at.asc())
        ).scalars().all()
    )
    doc_by_id = {d.id: d for d in docs}
    doc_by_type = {d.doc_type.upper(): d for d in docs}

    target_doc: UploadedDocument | None = None
    if body.target_doc_id:
        target_doc = doc_by_id.get(body.target_doc_id)
        if target_doc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target document not found")
    elif body.target_doc_type:
        norm_dt = "BL" if body.target_doc_type == "DRAFT_BL" else body.target_doc_type.upper()
        target_doc = doc_by_type.get(norm_dt)
        if target_doc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target document not found")

    target_is_external = (
        (target_doc is not None and target_doc.doc_type in EXTERNAL_DOC_TYPES)
        or (
            target_doc is None
            and bool(finding.source_doc_types_json)
            and all(dt in EXTERNAL_DOC_TYPES for dt in finding.source_doc_types_json)
        )
    )

    cur_sem_key = _finding_semantic_key(
        finding.rule_id,
        finding.source_doc_types_json,
        finding.detail_json,
        finding.title_key,
    )
    cur_sem_key_list = _semantic_key_as_list(cur_sem_key)
    payload_rows = list(
        db.execute(
            select(ExtractedPayload).where(
                ExtractedPayload.audit_id == audit.id,
                ExtractedPayload.workspace_id == ctx.workspace.id,
            )
        ).scalars().all()
    )
    ep_by_doc_id = {p.document_id: p for p in payload_rows}
    items_by_doc_id = {p.document_id: list((p.structured_json or {}).get("line_items") or []) for p in payload_rows}

    if mode == "WAIVE":
        if finding.severity == "P0" and not finding.waivable:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "P0_WAIVE_FORBIDDEN", "message": "Fatal P0 rules cannot be waived"},
            )
        reason = (body.effective_waiver_reason() or "").strip()
        if len(reason) < 2:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "WAIVE_REASON_REQUIRED", "message": "Waive reason must be at least 2 characters"},
            )
        _bump_revision_atomic(db, ctx.workspace.id, audit, expected_rev)

        # Counterexample 2.3: Retire any prior document defect patch for this finding across all payloads
        prev_fp = str((finding.detail_json or {}).get("field_path") or "").strip() or None
        prev_doc_id = str((finding.detail_json or {}).get("target_doc_id") or "").strip() or None
        _retire_defect_patches_for_finding(
            payload_rows,
            finding_id=finding.id,
            sem_key_list=cur_sem_key_list,
            field_path=prev_fp,
            target_doc_id=prev_doc_id,
        )

        finding.status = "WAIVED"
        det = copy.deepcopy(finding.detail_json or {})
        det["waive_reason"] = reason
        det["waiver_reason"] = reason
        det["apply_to_draft_pdf"] = False
        det["operator_decision"] = {
            "action": "WAIVE",
            "waiver_reason": reason,
            "decided_at": utc_now().isoformat(),
        }
        finding.detail_json = det
        flag_modified(finding, "detail_json")
        db.commit()
        return _serialize_audit_detail(db, ctx.workspace.id, audit)

    if mode == "DOCUMENT_DEFECT":
        if target_is_external and body.apply_to_draft_pdf:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "EXTERNAL_DOC_READONLY", "message": "External B/L, L/C, or PO cannot be overridden into Draft PDF"},
            )

        # Counterexample 2.3: Enforce the EXACT same canonical correction_targets validation on Track B
        # whenever field_path is supplied OR apply_to_draft_pdf is True!
        req_fp_clean = (body.field_path or "").strip() or None
        eff_field_path: str | None = req_fp_clean
        chosen_row_index: int | None = None
        if req_fp_clean is not None or body.apply_to_draft_pdf:
            chosen_target, resolved_doc = _select_strict_correction_target(
                req_fp=req_fp_clean,
                finding=finding,
                docs=docs,
                target_doc=target_doc,
                items_by_doc_id=items_by_doc_id,
                require_editable=bool(body.apply_to_draft_pdf),
            )
            eff_field_path = str(chosen_target["field_path"]).strip()
            target_doc = resolved_doc
            if isinstance(chosen_target.get("row_index"), int):
                chosen_row_index = int(chosen_target["row_index"])

        inferred_doc_type = (
            target_doc.doc_type
            if target_doc is not None
            else (
                ("BL" if body.target_doc_type == "DRAFT_BL" else body.target_doc_type.upper())
                if body.target_doc_type
                else (finding.source_doc_types_json[0] if finding.source_doc_types_json else None)
            )
        )
        if eff_field_path is None and target_doc is not None:
            raw_targets = (finding.detail_json or {}).get("correction_targets") or []
            doc_targets = [
                t
                for t in raw_targets
                if isinstance(t, dict)
                and (t.get("document_id") == target_doc.id or str(t.get("doc_type", "")).upper() == target_doc.doc_type.upper())
            ]
            if len(doc_targets) == 1 and doc_targets[0].get("field_path"):
                eff_field_path = str(doc_targets[0]["field_path"])
                if isinstance(doc_targets[0].get("row_index"), int):
                    chosen_row_index = int(doc_targets[0]["row_index"])

        _bump_revision_atomic(db, ctx.workspace.id, audit, expected_rev)

        # Retire any prior defect patch for this finding before recording the updated Track-B decision
        _retire_defect_patches_for_finding(
            payload_rows,
            finding_id=finding.id,
            sem_key_list=cur_sem_key_list,
            field_path=eff_field_path,
            target_doc_id=(target_doc.id if target_doc is not None else None),
        )

        finding.status = "CONFIRMED_DEFECT"
        det = copy.deepcopy(finding.detail_json or {})
        decision = {
            "action": "CONFIRM_DEFECT",
            "target_doc_id": target_doc.id if target_doc is not None else None,
            "target_doc_type": inferred_doc_type,
            "field_path": eff_field_path,
            "suggested_value": body.suggested_value,
            "amendment_note": body.amendment_note,
            "apply_to_draft_pdf": bool(body.apply_to_draft_pdf),
            "decided_at": utc_now().isoformat(),
        }
        det["operator_decision"] = decision
        if inferred_doc_type:
            det["target_doc_type"] = inferred_doc_type
        if target_doc is not None:
            det["target_doc_id"] = target_doc.id
        if eff_field_path:
            det["field_path"] = eff_field_path
        if body.suggested_value is not None:
            det["suggested_value"] = body.suggested_value
        if body.amendment_note is not None:
            det["amendment_note"] = body.amendment_note
        det["apply_to_draft_pdf"] = bool(body.apply_to_draft_pdf)
        finding.detail_json = det
        flag_modified(finding, "detail_json")

        # Persist defect patch metadata on target ExtractedPayload & retire stale parser_overrides for same field_path
        if target_doc is not None:
            ep = ep_by_doc_id.get(target_doc.id)
            if ep is not None:
                if eff_field_path:
                    _retire_parser_overrides_for_field(ep, eff_field_path)
                defects = copy.deepcopy(ep.document_defects_json or {})
                defect_key = eff_field_path or finding.rule_id
                defects[defect_key] = {
                    "finding_id": finding.id,
                    "semantic_key": cur_sem_key_list,
                    "rule_id": finding.rule_id,
                    "target_doc_id": target_doc.id,
                    "target_doc_type": target_doc.doc_type,
                    "field_path": eff_field_path or finding.rule_id,
                    "row_index": chosen_row_index,
                    "suggested_value": body.suggested_value,
                    "amendment_note": body.amendment_note,
                    "apply_to_draft_pdf": bool(body.apply_to_draft_pdf and target_doc.doc_type in INTERNAL_DOC_TYPES),
                }
                ep.document_defects_json = defects
                ep.updated_at = utc_now()
                flag_modified(ep, "document_defects_json")

        db.commit()
        return _serialize_audit_detail(db, ctx.workspace.id, audit)

    # mode == "PARSER_FIX" / "RESOLVE_PARSER" (Track A: strict server-validated correction targets, zero fallback)
    if target_is_external:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "EXTERNAL_DOC_READONLY",
                "message": "External documents (Draft B/L, L/C, PO) are read-only and cannot be modified via PARSER_FIX",
            },
        )
    if body.corrected_value is None or not str(body.corrected_value).strip():
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"code": "EMPTY_CORRECTION_VALUE"})

    chosen_target, resolved_doc = _select_strict_correction_target(
        req_fp=body.field_path,
        finding=finding,
        docs=docs,
        target_doc=target_doc,
        items_by_doc_id=items_by_doc_id,
        require_editable=True,
    )
    canonical_fp = str(chosen_target["field_path"]).strip()
    scope, _, fname, _ = parse_field_path(canonical_fp)

    # Enforce strict numeric validation on numeric correction targets
    is_numeric_target = (
        chosen_target.get("value_type") in ("decimal", "integer", "number")
        or (scope == "top" and fname in NUMERIC_TOP_FIELDS)
        or (scope == "line_items" and fname in NUMERIC_ITEM_FIELDS)
    )
    cleaned_val = str(body.corrected_value).strip()
    if is_numeric_target:
        dec_check = safe_decimal(cleaned_val)
        if dec_check.invalid or dec_check.value is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "INVALID_NUMERIC_VALUE", "message": f"Expected a valid numeric value for '{canonical_fp}'"},
            )
        if dec_check.value < Decimal("0"):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"code": "NEGATIVE_CORRECTION_FORBIDDEN"})

    ep = ep_by_doc_id.get(resolved_doc.id)
    if ep is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Extracted payload not found")

    _bump_revision_atomic(db, ctx.workspace.id, audit, expected_rev)

    # Counterexample 2.3: Retire ANY prior document_defects_json entry for this finding or field_path
    # across ALL payloads so a superseded Track-B defect patch can NEVER resurrect in Draft PDF export!
    _retire_defect_patches_for_finding(
        payload_rows,
        finding_id=finding.id,
        sem_key_list=cur_sem_key_list,
        field_path=canonical_fp,
        target_doc_id=resolved_doc.id,
    )

    # Remove any legacy alias key for the same field before writing the canonical parser override
    _retire_parser_overrides_for_field(ep, canonical_fp)
    overrides = copy.deepcopy(ep.parser_overrides_json or {})
    overrides[canonical_fp] = cleaned_val
    ep.parser_overrides_json = overrides
    ep.updated_at = utc_now()
    flag_modified(ep, "parser_overrides_json")

    all_existing = list(
        db.execute(
            select(RuleFinding).where(RuleFinding.audit_id == audit.id, RuleFinding.workspace_id == ctx.workspace.id)
        ).scalars().all()
    )
    resolved_rules, preserved = _collect_preserved_decisions(all_existing, exclude_finding_id=finding.id)
    resolved_rules.add(finding.rule_id)

    _rerun_rules_from_payloads(
        db,
        ctx.workspace.id,
        audit,
        resolved_parser_rule_ids=resolved_rules,
        preserved_statuses=preserved,
    )
    db.commit()
    return _serialize_audit_detail(db, ctx.workspace.id, audit)


@router.patch("/{audit_id}/findings/{finding_id}")
def patch_finding(
    audit_id: str,
    finding_id: str,
    body: ResolveFindingRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict[str, Any]:
    """Primary shared-contract endpoint for RESOLVE_PARSER, CONFIRM_DEFECT, and WAIVE."""
    return _handle_finding_resolution(audit_id, finding_id, body, ctx, db)


@router.post("/{audit_id}/findings/{finding_id}/resolve")
def resolve_finding(
    audit_id: str,
    finding_id: str,
    body: ResolveFindingRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict[str, Any]:
    """Backwards-compatible alias delegating to the same strict finding resolution handler."""
    return _handle_finding_resolution(audit_id, finding_id, body, ctx, db)


@router.post("/{audit_id}/resolve-date")
def resolve_ambiguous_date(
    audit_id: str,
    body: ResolveDateRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict[str, Any]:
    """Record operator's disambiguated ISO date for an ambiguous source date and rerun rules for free (P1-13)."""
    db.info["workspace_id"] = ctx.workspace.id
    audit = _get_tenant_audit(db, ctx.workspace.id, audit_id)
    if audit.status == "WIPED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "AUDIT_WIPED"})
    if body.expected_revision is not None and body.expected_revision != audit.revision:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "REVISION_CONFLICT",
                "current_revision": audit.revision,
                "expected_revision": body.expected_revision,
            },
        )

    target_doc = db.execute(
        select(UploadedDocument).where(
            UploadedDocument.audit_id == audit.id,
            UploadedDocument.workspace_id == ctx.workspace.id,
            UploadedDocument.doc_type == body.doc_type,
        )
    ).scalars().first()
    if target_doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target document not found")

    amb_entries = list((audit.summary_json or {}).get("ambiguous_dates") or [])
    matching_amb = next(
        (
            a
            for a in amb_entries
            if isinstance(a, dict)
            and str(a.get("doc_type", "")).upper() == body.doc_type
            and str(a.get("field", "")) == body.field
        ),
        None,
    )
    if matching_amb is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "INVALID_DATE_RESOLUTION",
                "message": f"No unresolved ambiguous date entry exists for {body.doc_type}.{body.field}.",
            },
        )
    cands = list(matching_amb.get("candidates") or [])
    if not cands or body.resolved_iso_date not in cands:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "INVALID_DATE_RESOLUTION",
                "message": f"Resolved date must be one of the detected candidates: {cands}",
                "candidates": cands,
            },
        )

    ep = db.execute(
        select(ExtractedPayload).where(
            ExtractedPayload.audit_id == audit.id,
            ExtractedPayload.document_id == target_doc.id,
            ExtractedPayload.workspace_id == ctx.workspace.id,
        )
    ).scalars().first()
    if ep is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Extracted payload not found")

    _bump_revision_atomic(db, ctx.workspace.id, audit, body.expected_revision)

    overrides = copy.deepcopy(ep.parser_overrides_json or {})
    overrides[body.field] = body.resolved_iso_date
    ep.parser_overrides_json = overrides
    ep.updated_at = utc_now()
    flag_modified(ep, "parser_overrides_json")

    all_existing = list(
        db.execute(
            select(RuleFinding).where(RuleFinding.audit_id == audit.id, RuleFinding.workspace_id == ctx.workspace.id)
        ).scalars().all()
    )
    resolved_rules, preserved = _collect_preserved_decisions(all_existing)
    _rerun_rules_from_payloads(
        db,
        ctx.workspace.id,
        audit,
        resolved_parser_rule_ids=resolved_rules,
        preserved_statuses=preserved,
    )
    db.commit()
    return _serialize_audit_detail(db, ctx.workspace.id, audit)


@router.post("/{audit_id}/calibrate-columns")
def calibrate_columns(
    audit_id: str,
    body: CalibrateColumnsRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict[str, Any]:
    """Durable column-mapping calibration remapping values + anchors together, preserving unrelated decisions (P0-06)."""
    db.info["workspace_id"] = ctx.workspace.id
    audit = _get_tenant_audit(db, ctx.workspace.id, audit_id)
    if audit.status == "WIPED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "AUDIT_WIPED"})

    expected_rev = body.expected_revision if body.expected_revision is not None else body.revision
    if expected_rev is not None and expected_rev != audit.revision:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "REVISION_CONFLICT", "current_revision": audit.revision, "expected_revision": expected_rev},
        )

    if body.document_id:
        target_doc = db.execute(
            select(UploadedDocument).where(
                UploadedDocument.id == body.document_id,
                UploadedDocument.audit_id == audit.id,
                UploadedDocument.workspace_id == ctx.workspace.id,
            )
        ).scalars().first()
    else:
        docs_all = list(
            db.execute(
                select(UploadedDocument)
                .where(UploadedDocument.audit_id == audit.id, UploadedDocument.workspace_id == ctx.workspace.id)
                .order_by(UploadedDocument.created_at.asc())
            ).scalars().all()
        )
        target_doc = next((d for d in docs_all if d.doc_type == "PL"), None) or next(
            (d for d in docs_all if d.doc_type == "CI"), None
        )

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
            ExtractedPayload.document_id == target_doc.id,
            ExtractedPayload.workspace_id == ctx.workspace.id,
        )
    ).scalars().first()
    if ep is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Extracted payload not found")

    # Normalize column_map and detect identity / no-op requests
    norm_map: dict[str, str] = {}
    if body.column_map:
        for src_raw, dst_raw in body.column_map.items():
            src_c = _CAL_COL_ALIASES.get(str(src_raw).strip().lower())
            dst_c = _CAL_COL_ALIASES.get(str(dst_raw).strip().lower())
            if src_c is None or dst_c is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail={"code": "INVALID_COLUMN_MAP", "message": f"Unsupported column mapping '{src_raw}' -> '{dst_raw}'"},
                )
            norm_map[src_c] = dst_c
    elif body.swap_nw_gw:
        norm_map = {"nw": "gw", "gw": "nw"}

    prev_cal = ep.calibration_map_json if isinstance(ep.calibration_map_json, dict) else {}
    has_prior_snapshot = isinstance(prev_cal.get("original_snapshot"), dict)
    has_effective_remap = any(k != v for k, v in norm_map.items())
    if not has_effective_remap and not has_prior_snapshot and not body.overrides:
        # Identity / no-op calibration when no prior calibration exists MUST return unchanged without mutating DB or revision!
        return _serialize_audit_detail(db, ctx.workspace.id, audit)

    _bump_revision_atomic(db, ctx.workspace.id, audit, expected_rev)

    if ep.structured_json and (has_effective_remap or has_prior_snapshot):
        # Counterexample 2.4: Snapshot immutable original extraction once, then ALWAYS rebuild from original_snapshot!
        # Submitting the exact same column_map twice is 100% IDEMPOTENT (never flips values back and forth).
        if has_prior_snapshot:
            orig_snapshot = copy.deepcopy(prev_cal["original_snapshot"])
            orig_st = copy.deepcopy(orig_snapshot.get("structured_json") or ep.structured_json)
            orig_anc = copy.deepcopy(orig_snapshot.get("anchors_json") or {})
        else:
            orig_st = copy.deepcopy(ep.structured_json)
            orig_anc = copy.deepcopy(ep.anchors_json or {})
            orig_snapshot = {
                "structured_json": copy.deepcopy(orig_st),
                "anchors_json": copy.deepcopy(orig_anc),
            }

        new_st = copy.deepcopy(orig_st)
        new_top_anchors = copy.deepcopy(orig_anc)
        st_top_anchors = copy.deepcopy(new_st.get("anchors") or new_top_anchors)

        items = new_st.get("line_items") or []
        for it in items:
            old_it = copy.deepcopy(it)
            old_it_anc = copy.deepcopy(it.get("anchors") or {})
            new_it_anc = copy.deepcopy(old_it_anc)
            for src_col, dst_col in norm_map.items():
                if src_col == dst_col:
                    continue
                it[dst_col] = old_it.get(src_col)
                if src_col in old_it_anc:
                    new_it_anc[dst_col] = copy.deepcopy(old_it_anc[src_col])
            it["anchors"] = new_it_anc

        # Also remap corresponding top-level totals & anchors for swapped pairs (e.g. nw <-> gw)
        old_st_top = copy.deepcopy(new_st)
        old_top_anc_snap = copy.deepcopy(new_top_anchors)
        old_st_anc_snap = copy.deepcopy(st_top_anchors)
        for src_col, dst_col in norm_map.items():
            if src_col == dst_col:
                continue
            src_tot = _COL_TO_TOTAL_KEY.get(src_col)
            dst_tot = _COL_TO_TOTAL_KEY.get(dst_col)
            if src_tot and dst_tot and dst_col in norm_map:
                new_st[dst_tot] = old_st_top.get(src_tot)
                if src_tot in old_top_anc_snap:
                    new_top_anchors[dst_tot] = copy.deepcopy(old_top_anc_snap[src_tot])
                if src_tot in old_st_anc_snap:
                    st_top_anchors[dst_tot] = copy.deepcopy(old_st_anc_snap[src_tot])

        new_st["anchors"] = st_top_anchors
        ep.structured_json = new_st
        ep.anchors_json = new_top_anchors
        ep.calibration_map_json = {
            **norm_map,
            "column_map": dict(norm_map),
            "original_snapshot": orig_snapshot,
        }
        flag_modified(ep, "structured_json")
        flag_modified(ep, "anchors_json")
        flag_modified(ep, "calibration_map_json")

    if body.overrides:
        ov = copy.deepcopy(ep.parser_overrides_json or {})
        ov.update(body.overrides)
        ep.parser_overrides_json = ov
        flag_modified(ep, "parser_overrides_json")

    ep.updated_at = utc_now()

    all_existing = list(
        db.execute(
            select(RuleFinding).where(RuleFinding.audit_id == audit.id, RuleFinding.workspace_id == ctx.workspace.id)
        ).scalars().all()
    )
    resolved_rules, preserved = _collect_preserved_decisions(all_existing)
    if "nw" in norm_map or "gw" in norm_map:
        resolved_rules.add("R09")

    _rerun_rules_from_payloads(
        db,
        ctx.workspace.id,
        audit,
        resolved_parser_rule_ids=resolved_rules,
        preserved_statuses=preserved,
    )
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
    docs = list(
        db.execute(
            select(UploadedDocument)
            .where(UploadedDocument.workspace_id == ctx.workspace.id, UploadedDocument.audit_id == audit.id)
            .order_by(UploadedDocument.created_at.asc())
        ).scalars().all()
    )
    findings = list(
        db.execute(
            select(RuleFinding).where(RuleFinding.workspace_id == ctx.workspace.id, RuleFinding.audit_id == audit.id)
        ).scalars().all()
    )
    f_dicts = [_finding_dto(f, docs=docs) for f in findings]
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
    if body.expected_revision is not None and body.expected_revision != audit.revision:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "REVISION_CONFLICT",
                "current_revision": audit.revision,
                "expected_revision": body.expected_revision,
                "message": "Audit revision changed since review; please refresh before exporting Draft PDF.",
            },
        )
    if body.human_verified is not True:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "HUMAN_VERIFICATION_REQUIRED", "message": "human_verified=true is required"},
        )

    requested_types = body.requested_doc_types()
    if not requested_types:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "NO_INTERNAL_DOC_FOR_DRAFT", "message": "Select at least one internal CI/PL document to export"},
        )

    docs = list(
        db.execute(
            select(UploadedDocument).where(
                UploadedDocument.audit_id == audit.id,
                UploadedDocument.workspace_id == ctx.workspace.id,
                UploadedDocument.doc_type.in_(requested_types),
                UploadedDocument.parse_tier.notin_(("SKIPPED", "REJECTED")),
            )
        ).scalars().all()
    )
    docs_by_type = {d.doc_type.upper(): d for d in docs}
    missing_types = [dt for dt in requested_types if dt not in docs_by_type]
    if missing_types:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "MISSING_REQUESTED_DOCUMENT",
                "missing_doc_types": missing_types,
                "message": f"Requested document type(s) not available in this audit: {', '.join(missing_types)}",
            },
        )

    # Active CONFIRMED_DEFECT findings for defense-in-depth defect patch projection (Counterexample 2.3)
    active_defect_findings = list(
        db.execute(
            select(RuleFinding).where(
                RuleFinding.audit_id == audit.id,
                RuleFinding.workspace_id == ctx.workspace.id,
                RuleFinding.status == "CONFIRMED_DEFECT",
            )
        ).scalars().all()
    )
    active_defect_ids = {f.id for f in active_defect_findings}
    active_defect_sem_keys = {
        _finding_semantic_key(f.rule_id, f.source_doc_types_json, f.detail_json, f.title_key)
        for f in active_defect_findings
    }

    ordered_docs = [docs_by_type[dt] for dt in requested_types]
    doc_entries: list[tuple[str, dict[str, Any]]] = []
    source_filenames: dict[str, str] = {}
    for d_item in ordered_docs:
        ep = db.execute(
            select(ExtractedPayload).where(
                ExtractedPayload.document_id == d_item.id,
                ExtractedPayload.workspace_id == ctx.workspace.id,
            )
        ).scalars().first()
        if ep is None or not ep.structured_json:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "MISSING_REQUESTED_DOCUMENT",
                    "missing_doc_types": [d_item.doc_type],
                    "message": f"Document {d_item.doc_type} has not been extracted yet.",
                },
            )
        # P0-04 & Counterexample 2.3: Project ONLY active CONFIRMED_DEFECT patches + parser_overrides
        active_patches = _filter_active_defect_patches(
            ep.document_defects_json,
            active_finding_ids=active_defect_ids,
            active_sem_keys=active_defect_sem_keys,
        )
        effective_payload = compute_effective_document(
            ep.structured_json,
            parser_overrides=ep.parser_overrides_json or None,
            approved_doc_patches=active_patches or None,
            recalculate_totals=True,
        )
        # Counterexample 2.2: Block incomplete/unreadable CI/PL (0 line items or UNREADABLE) from entering Draft PDF!
        eff_items = effective_payload.get("line_items") or []
        eff_cov_raw = effective_payload.get("coverage")
        eff_cov_status = (
            str(eff_cov_raw.get("coverage_status") or "").upper()
            if isinstance(eff_cov_raw, dict)
            else ""
        )
        if not eff_cov_status:
            eff_cov_status = compute_document_coverage(
                TradeDocumentPayload.model_validate(effective_payload)
            ).coverage_status
        if len(eff_items) == 0 or eff_cov_status == "UNREADABLE":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "INCOMPLETE_COMMERCIAL_COVERAGE",
                    "doc_type": d_item.doc_type,
                    "coverage_status": eff_cov_status or "PARTIAL",
                    "extracted_rows": len(eff_items),
                    "message": f"Cannot export Draft PDF for {d_item.doc_type}: commercial line items were not extracted.",
                },
            )
        doc_entries.append((d_item.doc_type, effective_payload))
        source_filenames[d_item.doc_type.upper()] = d_item.original_filename

    now = utc_now()
    primary_doc = ordered_docs[0]
    white_label = ctx.workspace.plan_tier.upper() in ("FORWARDER", "ENTERPRISE")
    try:
        pdf_bytes = render_draft_pdf(
            doc_type=primary_doc.doc_type,
            shipment_ref=audit.reference_no or audit.id[:8],
            documents=doc_entries,
            audit_summary=(_normalize_summary_dto(audit) if body.include_audit_summary else None),
            human_verified=True,
            white_label=white_label,
            raw_html_fragment=body.custom_note,
            revision=audit.revision,
            human_verified_at=now.strftime("%Y-%m-%d %H:%M UTC"),
            source_filenames=source_filenames,
        )
    except SecurityBlockedURLError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "SECURITY_URL_BLOCKED", "message": str(exc)},
        )

    # P0-07: Record export timestamp separately; NEVER overwrite AUDITED_FAIL/WARN outcome with EXPORTED
    audit.exported_at = now
    audit.human_verified_at = now
    db.commit()

    safe_ref = re.sub(r"[^A-Za-z0-9._-]", "_", audit.reference_no or audit.id[:8])[:64] or audit.id[:8]
    doc_tag = "_".join(d.doc_type for d in ordered_docs)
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

    findings = list(
        db.execute(
            select(RuleFinding).where(
                RuleFinding.audit_id == audit.id,
                RuleFinding.workspace_id == ctx.workspace.id,
            )
        ).scalars().all()
    )
    # P0-04 / Screenshot 08: Never elevate disputed party roles into master baseline while R23/R24/R25 P0 is open
    disputed_roles: set[str] = set()
    for rf in findings:
        role = _ENTITY_RULE_TO_ROLE.get(rf.rule_id)
        if role and rf.severity == "P0" and rf.status in ("OPEN", "CONFIRMED_DEFECT"):
            disputed_roles.add(role)

    payloads = list(
        db.execute(
            select(ExtractedPayload).where(
                ExtractedPayload.audit_id == audit.id,
                ExtractedPayload.workspace_id == ctx.workspace.id,
            )
        ).scalars().all()
    )

    active_defect_ids = {rf.id for rf in findings if rf.status == "CONFIRMED_DEFECT"}
    active_defect_sem_keys = {
        _finding_semantic_key(rf.rule_id, rf.source_doc_types_json, rf.detail_json, rf.title_key)
        for rf in findings
        if rf.status == "CONFIRMED_DEFECT"
    }

    audit_ref_str = (audit.reference_no or audit.id[:8])[:120]
    parties_added = 0
    hs_added = 0
    for ep in payloads:
        if not ep.structured_json:
            continue
        # Use authoritative effective document so verified parser fixes enter masters (P0-04)
        active_patches = _filter_active_defect_patches(
            ep.document_defects_json,
            active_finding_ids=active_defect_ids,
            active_sem_keys=active_defect_sem_keys,
        )
        st = compute_effective_document(
            ep.structured_json,
            parser_overrides=ep.parser_overrides_json or None,
            approved_doc_patches=active_patches or None,
            recalculate_totals=False,
        )
        for role, field in (("SHIPPER", "shipper"), ("CONSIGNEE", "consignee"), ("NOTIFY", "notify_party")):
            if role in disputed_roles:
                continue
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
                        source_audit_ref=audit_ref_str,
                        verified=False,
                        reviewed_at=None,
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
                        source_audit_ref=audit_ref_str,
                        verified=False,
                        reviewed_at=None,
                    )
                )
                db.flush()
                hs_added += 1

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
    return {
        "promoted_parties": parties_added,
        "promoted_hs_codes": hs_added,
        "skipped_disputed_roles": sorted(disputed_roles),
    }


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
