"""Zero-DB-side-effect read-only Demo Audit built directly from real golden case_02 PDF/XLSX files."""

from __future__ import annotations

import datetime
import functools
from pathlib import Path
from typing import Any

from doc_core.ingestion_gate import inspect_file
from doc_core.pipeline import parse_document
from app.services.parse_pool import build_excel_sheet_preview
from trade_domain.amendment import generate_amendment_notice
from trade_domain.mapper import map_parsed_document
from trade_domain.rules import evaluate_rules
from trade_domain.schemas import RuleEngineConfig

REPO_ROOT = Path(__file__).resolve().parents[3]
DEMO_CASE_DIR = REPO_ROOT / "fixtures" / "golden" / "case_02_math_and_weight_trap"

DEMO_DOCS = [
    ("demo-doc-ci", "CI", "CI_2026_002.pdf"),
    ("demo-doc-pl", "PL", "PL_2026_002.xlsx"),
    ("demo-doc-bl", "BL", "Draft_BL_2026_002.pdf"),
]


@functools.lru_cache(maxsize=1)
def get_demo_bundle() -> dict[str, Any]:
    """Parse real golden case_02 files once in memory so GET /api/v1/demo/audit runs <5ms with 0 DB writes."""
    docs_meta: list[dict[str, Any]] = []
    raw_map: dict[str, tuple[str, bytes]] = {}
    payloads = []
    excel_previews: dict[str, dict[str, Any]] = {}

    for doc_id, dtype, fname in DEMO_DOCS:
        raw = (DEMO_CASE_DIR / fname).read_bytes()
        gate = inspect_file(raw, fname)
        parsed = parse_document(raw, fname)
        tp = map_parsed_document(parsed, doc_type=dtype)  # type: ignore[arg-type]
        payloads.append(tp)
        raw_map[doc_id] = (fname, raw)
        docs_meta.append(
            {
                "id": doc_id,
                "doc_type": dtype,
                "original_filename": fname,
                "sha256_hash": gate.sha256_hash,
                "page_count": gate.page_count,
                "sheet_names": gate.sheet_names,
                "parse_tier": "L1",
                "gate_status": gate.gate_status,
                "is_external_readonly": dtype in ("BL", "LC", "PO"),
            }
        )
        if fname.endswith((".xlsx", ".xls")):
            excel_previews[doc_id] = build_excel_sheet_preview(raw, fname)

    out = evaluate_rules(payloads, RuleEngineConfig(trade_mode="TT", reference_date=datetime.date(2026, 12, 14)))
    findings_out = []
    for idx, f in enumerate(out.findings, start=1):
        fd = f.model_dump(mode="json")
        fd["id"] = f"demo-{idx}"
        findings_out.append(fd)

    audit_payload = {
        "id": "demo",
        "is_demo": True,
        "readonly": True,
        "reference_no": "INV-2026-002",
        "buyer_name": "PACIFIC BUILD SUPPLY LLC",
        "trade_mode": "TT",
        "lc_tolerance_pct": "0",
        "status": "AUDITED_FAIL",
        "revision": 1,
        "summary": {
            "p0_count": out.p0_count,
            "p1_count": out.p1_count,
            "info_count": out.info_count,
            "pass_count": out.pass_count,
            "skipped_count": out.skipped_count,
            "overall_status": out.overall_status,
        },
        "documents": docs_meta,
        "findings": findings_out,
        "groups": [g.model_dump(mode="json") for g in out.groups],
        "amendments": {
            lang: generate_amendment_notice(
                shipment_ref="INV-2026-002",
                findings=findings_out,
                lang=lang,  # type: ignore[arg-type]
                plan_tier="FREE",
            )
            for lang in ("en", "zh", "bilingual")
        },
        "wipe_receipt": None,
    }
    return {
        "audit": audit_payload,
        "raw_map": raw_map,
        "excel_previews": excel_previews,
    }
