"""Domain schemas for TradeDocGuard deterministic compliance rule engine."""

from __future__ import annotations

import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

from doc_core.models import SourceAnchor

DocType = Literal["CI", "PL", "BL", "PO", "LC"]
ParseTier = Literal["L1", "L2", "SKIPPED", "REJECTED"]
TradeMode = Literal["TT", "LC"]
Severity = Literal["P0", "P1", "INFO", "PASS", "SKIPPED"]
FindingStatus = Literal["OPEN", "RESOLVED_PARSER", "CONFIRMED_DEFECT", "CONFIRMED_DOC_DEFECT", "WAIVED"]
ResolutionMode = Literal["PARSER_FIX", "DOCUMENT_DEFECT", "WAIVE"]
CoverageStatus = Literal["COMPLETE", "PARTIAL", "UNREADABLE"]
OverallStatus = Literal["PASS", "WARN", "FAIL", "REVIEW_REQUIRED"]


class DocumentCoverage(BaseModel):
    """Explicit document-level extraction coverage metadata so unreadable docs never silently PASS."""

    doc_type: DocType
    filename: str = ""
    extracted_rows: int = 0
    total_candidate_rows: int = 0
    incomplete_rows: int = 0
    expected_fields_present: list[str] = Field(default_factory=list)
    expected_fields_missing: list[str] = Field(default_factory=list)
    unrecognized_layout: bool = False
    cell_errors: list[dict[str, Any]] = Field(default_factory=list)
    coverage_status: CoverageStatus = "COMPLETE"
    notes_en: str = ""
    notes_zh: str = ""


class DomainValidationError(ValueError):
    """Fail-Closed domain validation error for illegal config or status transitions."""


class SecurityBlockedURLError(ValueError):
    """Raised when PDF export url_fetcher blocks an unsafe external or file:// URL."""


class LineItem(BaseModel):
    line_no: int = 1
    hs_code: str | None = None
    description: str | None = None
    qty: str | int | Decimal | None = None
    qty_unit: str = "PCS"
    unit_price: str | int | Decimal | None = None
    line_total: str | int | Decimal | None = None
    currency: str | None = None
    cartons: str | int | Decimal | None = None
    nw: str | int | Decimal | None = None
    gw: str | int | Decimal | None = None
    cbm: str | int | Decimal | None = None
    is_free_of_charge: bool = False
    anchors: dict[str, SourceAnchor] = Field(default_factory=dict)
    source: Literal["L1_NATIVE", "L2_OCR"] = "L1_NATIVE"
    confidence: float = 1.0


class TradeDocumentPayload(BaseModel):
    doc_type: DocType
    parse_tier: ParseTier = "L1"
    filename: str = ""
    invoice_no: str | None = None
    invoice_date: str | None = None
    packing_date: str | None = None
    bl_no: str | None = None
    on_board_date: str | None = None
    issue_date: str | None = None
    lc_no: str | None = None
    latest_shipment_date: str | None = None
    expiry_date: str | None = None
    presentation_days: int | None = None
    lc_about: bool = False

    shipper: str | None = None
    consignee: str | None = None
    notify_party: str | None = None
    pol: str | None = None
    pod: str | None = None
    incoterms: str | None = None
    freight_terms: str | None = None
    currency: str | None = None
    shipping_marks: str | None = None
    goods_summary: str | None = None

    charges: str | int | Decimal | None = "0"
    discounts: str | int | Decimal | None = "0"
    stated_grand_total: str | int | Decimal | None = None
    max_amount: str | int | Decimal | None = None

    stated_total_cartons: str | int | Decimal | None = None
    package_unit: str | None = None
    stated_total_gw: str | int | Decimal | None = None
    gw_unit: str = "kg"
    stated_total_nw: str | int | Decimal | None = None
    nw_unit: str = "kg"
    stated_total_cbm: str | int | Decimal | None = None

    line_items: list[LineItem] = Field(default_factory=list)
    anchors: dict[str, SourceAnchor] = Field(default_factory=dict)
    sources: dict[str, Literal["L1_NATIVE", "L2_OCR"]] = Field(default_factory=dict)
    confidence: dict[str, float] = Field(default_factory=dict)
    coverage: DocumentCoverage | None = None


class MasterPartyBaseline(BaseModel):
    id: str
    workspace_id: str
    party_role: Literal["SHIPPER", "CONSIGNEE", "NOTIFY"]
    canonical_name: str
    canonical_address: str = ""
    source: Literal["AUTO_PROMOTED", "MANUAL"] = "MANUAL"


class RuleFindingRecord(BaseModel):
    rule_id: str
    category: str
    severity: Severity
    status: FindingStatus = "OPEN"
    title_key: str
    waivable: bool = False
    requires_human_review: bool = False
    summary_en: str = ""
    summary_zh: str = ""
    detail_json: dict[str, Any] = Field(default_factory=dict)
    anchors_json: list[dict[str, Any]] = Field(default_factory=list)
    source_doc_types: list[str] = Field(default_factory=list)


class FindingGroup(BaseModel):
    rule_id: str
    collapsed: bool = False
    hit_count: int = 0
    hint_key: str | None = None
    children: list[RuleFindingRecord] = Field(default_factory=list)


class RuleEngineConfig(BaseModel):
    trade_mode: str = "TT"
    lc_tolerance_pct: Decimal = Decimal("0")
    reference_date: datetime.date | None = None
    presentation_date: datetime.date | None = None
    master_parties: list[MasterPartyBaseline] = Field(default_factory=list)


class RuleEngineOutput(BaseModel):
    overall_status: OverallStatus
    findings: list[RuleFindingRecord]
    groups: list[FindingGroup]
    p0_count: int
    p1_count: int
    info_count: int
    pass_count: int
    skipped_count: int
    ambiguous_dates: list[dict[str, Any]] = Field(default_factory=list)
    coverage_status: CoverageStatus = "COMPLETE"
    coverage: list[DocumentCoverage] = Field(default_factory=list)
