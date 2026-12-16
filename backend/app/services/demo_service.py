"""Zero-DB-side-effect read-only Demo Audit built directly from real golden case_02 PDF/XLSX files."""

from __future__ import annotations

import copy
import datetime
import functools
import io
import zipfile
from pathlib import Path
from typing import Any

from app.services.parse_pool import build_excel_sheet_preview
from doc_core.ingestion_gate import inspect_file
from doc_core.pipeline import parse_document
from trade_domain.amendment import generate_amendment_notice
from trade_domain.mapper import map_parsed_document
from trade_domain.rules import evaluate_rules
from trade_domain.schemas import RuleEngineConfig

REPO_ROOT = Path(__file__).resolve().parents[3]
GOLDEN_DIR = REPO_ROOT / "fixtures" / "golden"
DEMO_CASE_DIR = GOLDEN_DIR / "case_02_math_and_weight_trap"
SCANNED_CASE_DIR = GOLDEN_DIR / "case_05_corrupt_and_scanned"

DEMO_DOCS = [
    ("demo-doc-ci", "CI", "CI_2026_002.pdf"),
    ("demo-doc-pl", "PL", "PL_2026_002.xlsx"),
    ("demo-doc-bl", "BL", "Draft_BL_2026_002.pdf"),
]

_INTERNAL_DOC_TYPES = {"CI", "PL"}
_WEIGHT_CALIBRATION_RULES = {"R04", "R05", "R09", "R10"}


def _derive_demo_status_and_outcome(
    overall_status: str,
    p0_count: int,
    p1_count: int,
    coverage_status: str,
    ambiguous_dates: list[Any],
) -> tuple[str, str]:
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


def _enrich_demo_finding(fd: dict[str, Any], docs_meta: list[dict[str, Any]]) -> dict[str, Any]:
    doc_by_type = {str(d["doc_type"]).upper(): d for d in docs_meta}
    detail = copy.deepcopy(fd.get("detail_json") or {})
    src_types = [str(dt).upper() for dt in (fd.get("source_doc_types") or [])]

    target_anchor_map: dict[tuple[Any, ...], tuple[str, str]] = {}
    targets = detail.get("correction_targets")
    if isinstance(targets, list):
        for t in targets:
            if not isinstance(t, dict):
                continue
            dt = str(t.get("doc_type") or "").upper()
            d = doc_by_type.get(dt)
            if d is not None:
                t["document_id"] = d["id"]
                t["editable"] = dt in _INTERNAL_DOC_TYPES
                if isinstance(t.get("anchor"), dict):
                    t["anchor"]["document_id"] = d["id"]
                    t["anchor"]["doc_type"] = dt
                    target_anchor_map[_anchor_coord_key(t["anchor"])] = (d["id"], dt)
            else:
                t.setdefault("document_id", None)

    enriched_anchors: list[dict[str, Any]] = []
    for idx, raw_anc in enumerate(fd.get("anchors_json") or []):
        if not isinstance(raw_anc, dict):
            continue
        anc = copy.deepcopy(raw_anc)
        if not anc.get("document_id"):
            matched = target_anchor_map.get(_anchor_coord_key(anc))
            if matched is not None:
                anc["document_id"], anc["doc_type"] = matched
            else:
                chosen: dict[str, Any] | None = None
                if len(src_types) == 1:
                    chosen = doc_by_type.get(src_types[0])
                elif anc.get("kind") == "excel_cell":
                    if idx < len(src_types):
                        cand = doc_by_type.get(src_types[idx])
                        if cand and str(cand["original_filename"]).lower().endswith((".xlsx", ".xls")):
                            chosen = cand
                    if chosen is None:
                        for dt in src_types:
                            cand = doc_by_type.get(dt)
                            if cand and str(cand["original_filename"]).lower().endswith((".xlsx", ".xls")):
                                chosen = cand
                                break
                elif anc.get("kind") == "pdf_rect":
                    if idx < len(src_types):
                        cand = doc_by_type.get(src_types[idx])
                        if cand and str(cand["original_filename"]).lower().endswith(".pdf"):
                            chosen = cand
                    if chosen is None:
                        for dt in src_types:
                            cand = doc_by_type.get(dt)
                            if cand and str(cand["original_filename"]).lower().endswith(".pdf"):
                                chosen = cand
                                break
                if chosen is None and idx < len(src_types):
                    chosen = doc_by_type.get(src_types[idx])
                if chosen is not None:
                    anc["document_id"] = chosen["id"]
                    anc["doc_type"] = chosen["doc_type"]
        enriched_anchors.append(anc)

    summary_en = str(fd.get("summary_en") or detail.get("summary_en") or detail.get("summary") or "")
    summary_zh = str(fd.get("summary_zh") or detail.get("summary_zh") or "")

    fd["summary_en"] = summary_en
    fd["summary_zh"] = summary_zh
    fd["detail_json"] = detail
    fd["detail"] = detail
    fd["anchors_json"] = enriched_anchors
    fd["anchors"] = enriched_anchors
    return fd


def _build_demo_groups(findings_out: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_r: dict[str, list[dict[str, Any]]] = {}
    for f in findings_out:
        by_r.setdefault(str(f["rule_id"]), []).append(f)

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


def _build_story_steps(findings_out: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def _first_id(rule_id: str) -> str | None:
        for f in findings_out:
            if f["rule_id"] == rule_id and f["severity"] in ("P0", "P1"):
                return str(f["id"])
        return None

    return [
        {
            "step": 1,
            "rule_id": "R01",
            "finding_id": _first_id("R01"),
            "document_id": "demo-doc-ci",
            "action_type": "inspect_finding",
            "title_en": "Invoice line 1 is $50.00 too high",
            "title_zh": "商业发票第 1 行金额多算了 50.00 美元",
            "description_en": "1,250 × $14.80 equals $18,500.00, while the invoice prints $18,550.00. Click to jump to the original PDF highlight.",
            "description_zh": "1,250 × 14.80 美元应为 18,500.00 美元，原件列明 18,550.00 美元。点击直接定位到原件高亮处。",
        },
        {
            "step": 2,
            "rule_id": "R09",
            "finding_id": _first_id("R09"),
            "document_id": "demo-doc-pl",
            "action_type": "inspect_finding",
            "title_en": "Packing List row 10 has net weight above gross weight",
            "title_zh": "装箱单第 10 行净重大于毛重",
            "description_en": "Row 10 lists 420.50 kg net weight vs 410.00 kg gross weight — physically impossible and a guaranteed customs hold.",
            "description_zh": "第 10 行净重 420.50 千克大于毛重 410.00 千克，存在明显重量倒挂，报关必定受阻。",
        },
        {
            "step": 3,
            "rule_id": "R14",
            "finding_id": _first_id("R14"),
            "document_id": "demo-doc-pl",
            "action_type": "inspect_finding",
            "title_en": "Carton totals disagree across three documents",
            "title_zh": "三份单据总箱数不一致",
            "description_en": "The Packing List totals 122 cartons while the Commercial Invoice and Draft B/L show 120 cartons.",
            "description_zh": "装箱单列明 122 箱，而商业发票与提单草稿均为 120 箱，请核实实际装柜箱数。",
        },
        {
            "step": 4,
            "rule_id": None,
            "finding_id": None,
            "document_id": None,
            "action_type": "open_amendment",
            "title_en": "Copy a ready-to-send bilingual correction request",
            "title_zh": "一键复制可直接发给工厂/货代的中英文勘误清单",
            "description_en": "Generate a clean English, Chinese, or bilingual message with exact page and cell citations.",
            "description_zh": "自动附带原件页码与单元格位置，支持英文、中文、双语三种模式直接发出。",
        },
        {
            "step": 5,
            "rule_id": None,
            "finding_id": None,
            "document_id": None,
            "action_type": "register_cta",
            "title_en": "Check your own shipment documents",
            "title_zh": "注册并核对您自己的真实出口单据",
            "description_en": "Create a free workspace to get 10 complimentary shipment checks with automatic file deletion.",
            "description_zh": "免费注册即可获得 10 次完整审单额度，支持自动清理原件并生成销毁回执。",
        },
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
    findings_out: list[dict[str, Any]] = []
    for idx, f in enumerate(out.findings, start=1):
        fd = f.model_dump(mode="json")
        fd["id"] = f"demo-{idx}"
        findings_out.append(_enrich_demo_finding(fd, docs_meta))

    derived_status, audit_outcome = _derive_demo_status_and_outcome(
        out.overall_status,
        out.p0_count,
        out.p1_count,
        out.coverage_status,
        out.ambiguous_dates,
    )

    audit_payload = {
        "id": "demo",
        "is_demo": True,
        "readonly": True,
        "reference_no": "INV-2026-002",
        "buyer_name": "PACIFIC BUILD SUPPLY LLC",
        "trade_mode": "TT",
        "lc_tolerance_pct": "0",
        "status": derived_status,
        "revision": 1,
        "exported_at": None,
        "expires_at": None,
        "summary": {
            "buyer_name": "PACIFIC BUILD SUPPLY LLC",
            "p0_count": out.p0_count,
            "p1_count": out.p1_count,
            "info_count": out.info_count,
            "pass_count": out.pass_count,
            "skipped_count": out.skipped_count,
            "doc_count": len(docs_meta),
            "overall_status": out.overall_status,
            "audit_outcome": audit_outcome,
            "coverage_status": out.coverage_status,
            "coverage": [c.model_dump(mode="json") for c in out.coverage],
            "ambiguous_dates": out.ambiguous_dates,
        },
        "story_steps": _build_story_steps(findings_out),
        "documents": docs_meta,
        "findings": findings_out,
        "groups": _build_demo_groups(findings_out),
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


_SAMPLE_BUNDLE_README = """TradeDocGuard 示例出口单据测试包 / Sample Shipment Document Bundle
================================================================

本压缩包包含 4 份真实格式的脱敏测试单据，可直接上传至 TradeDocGuard 体验全流程审单：
This bundle contains 4 realistic desensitized export documents ready to upload into TradeDocGuard:

1. CI_2026_002.pdf (商业发票 / Commercial Invoice)
   - 第 1 行金额故意多算 $50.00（1,250 × $14.80 应为 $18,500.00，原件误写为 $18,550.00），用于触发 R01 算术核验。
   - Line 1 intentionally overstates amount by $50.00 ($18,550.00 vs 1,250 × $14.80 = $18,500.00) to trigger rule R01.

2. PL_2026_002.xlsx (装箱单 / Packing List)
   - 第 10 行存在净重大于毛重（420.50 kg > 410.00 kg，触发 R09），且总箱数 122 箱与发票/提单 120 箱冲突（触发 R14）。
   - Row 10 has Net Weight (420.50 kg) > Gross Weight (410.00 kg) triggering R09, and total 122 cartons vs 120 on CI/BL triggering R14.

3. Draft_BL_2026_002.pdf (电子版提单草稿 / Electronic Draft B/L)
   - 与 CI_2026_002.pdf、PL_2026_002.xlsx 搭配上传，即可体验全套 30 条确定性跨单核对、PDF/Excel 双锚点定位、一键中英勘误清单与修正草稿 PDF 导出。
   - Pair with CI_2026_002.pdf and PL_2026_002.xlsx to test all 30 deterministic checks, PDF/Excel anchoring, bilingual amendment notices, and Draft PDF export.

4. Draft_BL_scanned_no_text.pdf (纯图像扫描件提单 / Scanned Image-Only Draft B/L)
   - 无内置文字层的真实扫描件 PDF。用它替换 Draft_BL_2026_002.pdf 上传，可体验「扫描件门检拦截 -> L2 OCR 授权解析 / 跳过扫描件先审电子单据」完整流程。
   - Image-only PDF with zero text layer. Swap in place of Draft_BL_2026_002.pdf to test scanned gate detection and L2 OCR authorization or skip workflow.
"""


@functools.lru_cache(maxsize=1)
def build_sample_bundle_zip() -> bytes:
    """Build cached in-memory ZIP bundle of realistic sample documents + bilingual README (zero DB writes)."""
    files_to_pack = [
        ("CI_2026_002.pdf", DEMO_CASE_DIR / "CI_2026_002.pdf"),
        ("PL_2026_002.xlsx", DEMO_CASE_DIR / "PL_2026_002.xlsx"),
        ("Draft_BL_2026_002.pdf", DEMO_CASE_DIR / "Draft_BL_2026_002.pdf"),
        ("Draft_BL_scanned_no_text.pdf", SCANNED_CASE_DIR / "Draft_BL_scanned_no_text.pdf"),
    ]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arcname, path in files_to_pack:
            zf.writestr(arcname, path.read_bytes())
        zf.writestr("README.txt", _SAMPLE_BUNDLE_README.encode("utf-8"))
    return buf.getvalue()
