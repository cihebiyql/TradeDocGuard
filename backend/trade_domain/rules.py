"""30 Deterministic Export Trade Compliance Rules (R01-R30) — 100% pure Decimal, zero LLM arithmetic.

Upgraded with:
- Explicit document extraction coverage gating (unreadable docs can never PASS) [P0-02]
- Structured `correction_targets` on every editable finding (R17 -> total_cbm, R09 -> NW & GW) [P0-03]
- Bilingual plain-language `summary_en` & `summary_zh` (zero raw Python repr leakage) [P1-09]
- Unicode-aware entity comparison & strict word-boundary FOC exemption [P0-12 / R11]
- True quantity anchors on R07 & preserved ambiguous date resolution metadata [R07 / P1-13]
"""

from __future__ import annotations

import datetime
import re
from collections import defaultdict
from decimal import Decimal
from typing import Any

from doc_core.models import ExcelCellRef, PdfNormRect, SourceAnchor
from trade_domain.mapper import compute_document_coverage
from trade_domain.normalizers import (
    INCOTERMS_2020,
    INCOTERMS_COLLECT_EXPECTED,
    INCOTERMS_PREPAID_EXPECTED,
    ISO_4217_CODES,
    dual_layer_entity_diff,
    extract_goods_keywords,
    extract_incoterm_code,
    extract_model_codes,
    is_same_as_consignee,
    normalize_hs_digits,
    normalize_package_unit,
    normalize_port,
    normalize_qty_unit,
    normalize_shipping_marks,
    parse_trade_date,
    safe_decimal,
    strict_char_diff,
    weight_to_kg,
)
from trade_domain.schemas import (
    CoverageStatus,
    DocumentCoverage,
    DomainValidationError,
    FindingGroup,
    LineItem,
    MasterPartyBaseline,
    OverallStatus,
    ResolutionMode,
    RuleEngineConfig,
    RuleEngineOutput,
    RuleFindingRecord,
    Severity,
    TradeDocumentPayload,
)

EXTERNAL_READONLY_DOCS: frozenset[str] = frozenset({"BL", "LC"})
INTERNAL_EDITABLE_DOCS: frozenset[str] = frozenset({"CI", "PL"})

_FOC_RE = re.compile(
    r"\b(?:FOC|F\.O\.C\.?|FREE\s+OF\s+CHARGE|FREE\s+SAMPLE|NO\s+COMMERCIAL\s+VALUE|NCV|SAMPLE)\b",
    re.IGNORECASE,
)

_DOC_NAME_EN: dict[str, str] = {
    "CI": "Invoice",
    "PL": "Packing List",
    "BL": "Draft B/L",
    "LC": "L/C",
    "PO": "PO",
}

_DOC_NAME_ZH: dict[str, str] = {
    "CI": "商业发票",
    "PL": "装箱单",
    "BL": "提单草稿",
    "LC": "信用证",
    "PO": "采购订单",
}

_CURRENCY_ZH: dict[str, str] = {
    "USD": "美元",
    "EUR": "欧元",
    "CNY": "人民币",
    "GBP": "英镑",
    "JPY": "日元",
    "HKD": "港币",
    "SGD": "新加坡元",
    "AUD": "澳元",
    "CAD": "加元",
}

_UNIT_ZH: dict[str, str] = {
    "CTNS": "箱",
    "PALLETS": "托",
    "PKGS": "件",
    "BAGS": "袋",
    "DRUMS": "桶",
    "CRATES": "木箱",
    "KG": "千克",
    "LBS": "磅",
    "CBM": "立方米",
    "PCS": "件",
}

_PARTY_EN: dict[str, str] = {"SHIPPER": "Shipper", "CONSIGNEE": "Consignee", "NOTIFY": "Notify Party"}
_PARTY_ZH: dict[str, str] = {"SHIPPER": "发货人", "CONSIGNEE": "收货人", "NOTIFY": "通知人"}

_FIELD_LABEL_EN: dict[str, str] = {
    "invoice_date": "Invoice Date",
    "packing_date": "Packing Date",
    "on_board_date": "On-Board Date",
    "issue_date": "B/L Issue Date",
    "latest_shipment_date": "L/C Latest Shipment Date",
    "expiry_date": "L/C Expiry Date",
    "qty": "Quantity",
    "unit_price": "Unit Price",
    "line_total": "Amount",
    "cartons": "Cartons",
    "nw": "Net Weight",
    "gw": "Gross Weight",
    "cbm": "Volume (CBM)",
}

_FIELD_LABEL_ZH: dict[str, str] = {
    "invoice_date": "发票日期",
    "packing_date": "装箱单日期",
    "on_board_date": "装船日期",
    "issue_date": "提单签发日",
    "latest_shipment_date": "信用证最晚装运期",
    "expiry_date": "信用证效期",
    "qty": "数量",
    "unit_price": "单价",
    "line_total": "金额",
    "cartons": "箱数",
    "nw": "净重",
    "gw": "毛重",
    "cbm": "体积",
}


def _doc_en(dt: str) -> str:
    return _DOC_NAME_EN.get(dt, dt)


def _doc_zh(dt: str) -> str:
    return _DOC_NAME_ZH.get(dt, dt)


def _fmt_dec(val: Decimal | str, places: int | None = None) -> str:
    d = val if isinstance(val, Decimal) else Decimal(str(val))
    if places is not None:
        return f"{d:,.{places}f}"
    if d == d.to_integral_value():
        return f"{int(d):,}"
    s = f"{d:,.4f}".rstrip("0").rstrip(".")
    return s


def _fmt_money_en(val: Decimal, currency: str | None) -> str:
    c = (currency or "USD").strip().upper()
    if c == "USD":
        return f"USD {val:,.2f}"
    return f"{c} {val:,.2f}"


def _fmt_money_zh(val: Decimal, currency: str | None) -> str:
    c = (currency or "USD").strip().upper()
    zh_c = _CURRENCY_ZH.get(c, c)
    return f"{val:,.2f} {zh_c}"


def _fmt_anchor_location(doc_type: str, anchor: SourceAnchor | None) -> str:
    if isinstance(anchor, ExcelCellRef):
        return f"{doc_type} · {anchor.to_a1()}"
    if isinstance(anchor, PdfNormRect):
        return f"{doc_type} · P{anchor.page}"
    return doc_type


def _fmt_diff_prose(segments: list[dict[str, str]], lang: str) -> str:
    """Format entity diff segments as clean human prose (NEVER raw Python dict/list repr)."""
    parts: list[str] = []
    for seg in segments[:3]:
        op = seg.get("op", "replace")
        a = (seg.get("a") or "").strip()
        b = (seg.get("b") or "").strip()
        if op == "replace":
            if lang == "zh":
                parts.append(f"“{a}” 与 “{b}”")
            else:
                parts.append(f"'{a}' vs '{b}'")
        elif op == "delete":
            if lang == "zh":
                parts.append(f"缺少“{a}”")
            else:
                parts.append(f"missing '{a}'")
        elif op == "insert":
            if lang == "zh":
                parts.append(f"多出“{b}”")
            else:
                parts.append(f"extra '{b}'")
    if not parts:
        return "文本内容不一致" if lang == "zh" else "values differ"
    return ("；".join(parts)) if lang == "zh" else ("; ".join(parts))


def _mk_target(
    *,
    doc_type: str,
    field_path: str,
    field: str,
    label_en: str,
    label_zh: str,
    value_type: str = "decimal",
    unit: str | None = None,
    current_value: Any = None,
    row_index: int | None = None,
    line_no: int | None = None,
    anchor: SourceAnchor | None = None,
) -> dict[str, Any]:
    return {
        "doc_type": doc_type,
        "editable": doc_type in INTERNAL_EDITABLE_DOCS,
        "field_path": field_path,
        "field": field,
        "row_index": row_index,
        "line_no": line_no,
        "label_en": label_en,
        "label_zh": label_zh,
        "value_type": value_type,
        "unit": unit,
        "current_value": None if current_value is None else str(current_value),
        "anchor": anchor.model_dump() if anchor is not None else None,
        "location_label": _fmt_anchor_location(doc_type, anchor),
    }


def _anchor_dicts(anchors: list[SourceAnchor | None]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for a in anchors:
        if a is not None:
            out.append(a.model_dump())
    return out


def _l2_meta(docs: list[TradeDocumentPayload], fields: list[str] | None = None) -> tuple[bool, float | None]:
    has_l2 = False
    confs: list[float] = []
    for d in docs:
        if d.parse_tier == "L2":
            has_l2 = True
            if fields:
                for fn in fields:
                    if fn in d.confidence:
                        confs.append(d.confidence[fn])
            elif d.confidence:
                confs.extend(d.confidence.values())
        if fields:
            for fn in fields:
                if d.sources.get(fn) == "L2_OCR":
                    has_l2 = True
                    if fn in d.confidence:
                        confs.append(d.confidence[fn])
    return has_l2, (min(confs) if confs else None)


def _mk_finding(
    rule_id: str,
    category: str,
    severity: Severity,
    title_key: str,
    *,
    summary_en: str = "",
    summary_zh: str = "",
    detail: dict[str, Any] | None = None,
    correction_targets: list[dict[str, Any]] | None = None,
    anchors: list[SourceAnchor | None] | None = None,
    source_doc_types: list[str] | None = None,
    waivable: bool = False,
    requires_human_review: bool = False,
    docs_used: list[TradeDocumentPayload] | None = None,
    fields_used: list[str] | None = None,
) -> RuleFindingRecord:
    d_json = dict(detail or {})
    en_text = summary_en or str(d_json.get("summary_en") or d_json.get("summary") or "")
    zh_text = summary_zh or str(d_json.get("summary_zh") or d_json.get("reason") or "")
    if not en_text:
        if severity == "PASS":
            en_text = f"Check {rule_id} passed."
        elif severity == "SKIPPED":
            en_text = f"Check {rule_id} skipped (not applicable for current documents)."
        else:
            en_text = f"Discrepancy detected in check {rule_id}."
    if not zh_text:
        if severity == "PASS":
            zh_text = f"规则 {rule_id} 核对通过。"
        elif severity == "SKIPPED":
            zh_text = f"规则 {rule_id} 未触发（当前单据不适用）。"
        else:
            zh_text = f"规则 {rule_id} 发现单证差异，请核对原件。"

    d_json["summary"] = en_text
    d_json["summary_en"] = en_text
    d_json["summary_zh"] = zh_text
    if correction_targets is not None:
        d_json["correction_targets"] = correction_targets

    req_review = bool(requires_human_review)
    if docs_used:
        has_l2, min_c = _l2_meta(docs_used, fields_used)
        if has_l2:
            req_review = True
            d_json["source_tier"] = "L2_OCR"
            if min_c is not None:
                d_json["l2_min_confidence"] = min_c

    return RuleFindingRecord(
        rule_id=rule_id,
        category=category,
        severity=severity,
        status="OPEN",
        title_key=title_key,
        waivable=waivable or (severity in ("P1", "INFO")),
        requires_human_review=req_review,
        summary_en=en_text,
        summary_zh=zh_text,
        detail_json=d_json,
        anchors_json=_anchor_dicts(anchors or []),
        source_doc_types=source_doc_types or [],
    )


def _is_foc(item: LineItem) -> bool:
    """Return True only when explicit FOC flag or word-bounded free-of-charge indicator is present.

    Word boundaries prevent false exemptions such as 'FOCUS LENS'.
    """
    if item.is_free_of_charge:
        return True
    desc = item.description or ""
    return bool(_FOC_RE.search(desc))


def validate_config(cfg: RuleEngineConfig) -> None:
    if cfg.trade_mode not in ("TT", "LC"):
        raise DomainValidationError(f"Unsupported trade_mode '{cfg.trade_mode}'; must be 'TT' or 'LC'")
    tol = safe_decimal(cfg.lc_tolerance_pct)
    if tol.invalid or tol.value is None:
        raise DomainValidationError("Invalid lc_tolerance_pct")
    if tol.value < Decimal("0") or tol.value > Decimal("0.20"):
        raise DomainValidationError(f"lc_tolerance_pct {tol.value} out of allowed bounds [0, 0.20]")


def validate_finding_resolution(
    finding: RuleFindingRecord,
    *,
    mode: ResolutionMode,
    target_doc_type: str | None = None,
) -> str:
    """Fail-Closed validator for dual-track finding resolution transitions. Returns target status."""
    if mode not in ("PARSER_FIX", "DOCUMENT_DEFECT", "WAIVE"):
        raise DomainValidationError(f"Illegal resolution mode: {mode}")

    if mode == "WAIVE":
        if finding.severity == "P0" and not finding.waivable:
            raise DomainValidationError(f"P0 rule {finding.rule_id} cannot be waived")
        return "WAIVED"

    if mode == "DOCUMENT_DEFECT":
        return "CONFIRMED_DEFECT"

    # mode == "PARSER_FIX"
    if finding.status in ("CONFIRMED_DEFECT", "CONFIRMED_DOC_DEFECT") and (
        (target_doc_type and target_doc_type.upper() in EXTERNAL_READONLY_DOCS)
        or any(dt in EXTERNAL_READONLY_DOCS for dt in finding.source_doc_types)
    ):
        raise DomainValidationError(
            "Cannot silently PARSER_FIX a CONFIRMED_DEFECT on external read-only document (BL/LC)"
        )
    return "RESOLVED_PARSER"


def evaluate_rules(
    documents: list[TradeDocumentPayload],
    config: RuleEngineConfig | None = None,
) -> RuleEngineOutput:
    """Execute all 30 deterministic compliance rules R01-R30 with explicit extraction coverage."""
    cfg = config or RuleEngineConfig()
    validate_config(cfg)

    ref_date = cfg.reference_date or datetime.date.today()
    pres_date = cfg.presentation_date or ref_date

    active_docs = [d for d in documents if d.parse_tier not in ("SKIPPED", "REJECTED")]
    by_type: dict[str, TradeDocumentPayload] = {}
    for d in active_docs:
        by_type[d.doc_type] = d

    ci = by_type.get("CI")
    pl = by_type.get("PL")
    bl = by_type.get("BL")
    po = by_type.get("PO")
    lc = by_type.get("LC")

    # Compute per-document extraction coverage (P0-02)
    doc_coverages: list[DocumentCoverage] = []
    for d in active_docs:
        cov = d.coverage if d.coverage is not None else compute_document_coverage(d)
        doc_coverages.append(cov)

    findings: list[RuleFindingRecord] = []
    ambiguous_dates: list[dict[str, Any]] = []
    ambiguous_fields: set[tuple[str, str]] = set()

    # Emit explicit coverage/error findings for unreadable layouts or spreadsheet error cells
    for cov in doc_coverages:
        if cov.cell_errors:
            err_cells_txt = ", ".join(f"{e.get('a1', '?')} ({e.get('error', '#ERR')})" for e in cov.cell_errors[:5])
            err_anchors: list[SourceAnchor | None] = [
                ExcelCellRef(sheet=str(e["sheet"]), row=int(e["row"]), col=int(e["col"]))
                for e in cov.cell_errors[:5]
                if all(k in e for k in ("sheet", "row", "col"))
            ]
            findings.append(
                _mk_finding(
                    "R00",
                    "COVERAGE",
                    "P0",
                    "rule.R00.spreadsheet_cell_error",
                    summary_en=f"{_doc_en(cov.doc_type)} contains spreadsheet formula error cells: {err_cells_txt}.",
                    summary_zh=f"{_doc_zh(cov.doc_type)}存在表格公式错误单元格：{err_cells_txt}，请先修正原表。",
                    detail={"doc_type": cov.doc_type, "cell_errors": cov.cell_errors},
                    anchors=err_anchors,
                    source_doc_types=[cov.doc_type],
                    requires_human_review=True,
                )
            )
        if cov.coverage_status == "UNREADABLE":
            findings.append(
                _mk_finding(
                    "R00",
                    "COVERAGE",
                    "P1",
                    "rule.R00.unreadable_layout",
                    summary_en=cov.notes_en
                    or f"{_doc_en(cov.doc_type)} yielded no recognizable line items or totals; manual check or remapping required.",
                    summary_zh=cov.notes_zh
                    or f"{_doc_zh(cov.doc_type)}未能提取出有效明细或合计字段，请人工核对原件或调整映射。",
                    detail={
                        "doc_type": cov.doc_type,
                        "filename": cov.filename,
                        "extracted_rows": cov.extracted_rows,
                        "expected_fields_missing": cov.expected_fields_missing,
                        "unrecognized_layout": True,
                        "coverage_status": "UNREADABLE",
                    },
                    source_doc_types=[cov.doc_type],
                    waivable=False,
                    requires_human_review=True,
                )
            )
        elif (
            cov.doc_type in ("CI", "PL")
            and cov.coverage_status == "PARTIAL"
            and (cov.extracted_rows == 0 or cov.total_candidate_rows > cov.extracted_rows)
        ):
            findings.append(
                _mk_finding(
                    "R00",
                    "COVERAGE",
                    "P1",
                    "rule.R00.incomplete_commercial_coverage",
                    summary_en=cov.notes_en
                    or f"{_doc_en(cov.doc_type)} has incomplete line-item coverage ({cov.extracted_rows}/{cov.total_candidate_rows} rows); manual review required.",
                    summary_zh=cov.notes_zh
                    or f"{_doc_zh(cov.doc_type)}商品明细提取不完整（{cov.extracted_rows}/{cov.total_candidate_rows} 行），需人工复核。",
                    detail={
                        "doc_type": cov.doc_type,
                        "filename": cov.filename,
                        "extracted_rows": cov.extracted_rows,
                        "total_candidate_rows": cov.total_candidate_rows,
                        "expected_fields_missing": cov.expected_fields_missing,
                        "coverage_status": "PARTIAL",
                    },
                    source_doc_types=[cov.doc_type],
                    waivable=False,
                    requires_human_review=True,
                )
            )

    def _parse_date_track(doc: TradeDocumentPayload, field: str, raw: str | None) -> datetime.date | None:
        pd = parse_trade_date(raw)
        if pd.ambiguous:
            key = (doc.doc_type, field)
            if key not in ambiguous_fields:
                ambiguous_fields.add(key)
                anc = doc.anchors.get(field)
                ambiguous_dates.append(
                    {
                        "doc_type": doc.doc_type,
                        "field": field,
                        "raw": pd.raw,
                        "ambiguous_date": True,
                        "candidates": list(pd.candidates),
                        "anchor": anc.model_dump() if anc is not None else None,
                        "label_en": f"{_doc_en(doc.doc_type)} {_FIELD_LABEL_EN.get(field, field)}",
                        "label_zh": f"{_doc_zh(doc.doc_type)}{_FIELD_LABEL_ZH.get(field, field)}",
                    }
                )
        return pd.value

    # ── R01: CI Line Arithmetic (qty * unit_price ≈ line_total ± 0.02) ──
    if not ci or not ci.line_items:
        findings.append(
            _mk_finding(
                "R01",
                "ARITHMETIC",
                "SKIPPED",
                "rule.R01.skipped",
                summary_en="Skipped: no Commercial Invoice line items extracted.",
                summary_zh="未触发：缺少商业发票明细行。",
                detail={"reason": "缺单据或无CI明细", "checked_rows": 0, "unevaluated_rows": 0},
            )
        )
    else:
        r01_hits: list[RuleFindingRecord] = []
        r01_checked = 0
        r01_unevaluated = 0
        for row_idx, item in enumerate(ci.line_items):
            q_r = safe_decimal(item.qty)
            u_r = safe_decimal(item.unit_price)
            t_r = safe_decimal(item.line_total)
            curr = item.currency or ci.currency or "USD"
            anc = [item.anchors.get("line_total") or item.anchors.get("row")]
            targets = [
                _mk_target(
                    doc_type="CI",
                    field_path=f"items[{row_idx}].line_total",
                    field="amount",
                    row_index=row_idx,
                    line_no=item.line_no,
                    label_en=f"Invoice Line {item.line_no} Amount",
                    label_zh=f"发票第 {item.line_no} 行金额",
                    value_type="decimal",
                    unit=curr,
                    current_value=item.line_total,
                    anchor=item.anchors.get("line_total") or item.anchors.get("row"),
                ),
                _mk_target(
                    doc_type="CI",
                    field_path=f"items[{row_idx}].qty",
                    field="qty",
                    row_index=row_idx,
                    line_no=item.line_no,
                    label_en=f"Invoice Line {item.line_no} Quantity",
                    label_zh=f"发票第 {item.line_no} 行数量",
                    value_type="decimal",
                    unit=item.qty_unit,
                    current_value=item.qty,
                    anchor=item.anchors.get("qty") or item.anchors.get("row"),
                ),
                _mk_target(
                    doc_type="CI",
                    field_path=f"items[{row_idx}].unit_price",
                    field="unit_price",
                    row_index=row_idx,
                    line_no=item.line_no,
                    label_en=f"Invoice Line {item.line_no} Unit Price",
                    label_zh=f"发票第 {item.line_no} 行单价",
                    value_type="decimal",
                    unit=curr,
                    current_value=item.unit_price,
                    anchor=item.anchors.get("unit_price") or item.anchors.get("row"),
                ),
            ]
            if q_r.invalid or u_r.invalid or t_r.invalid:
                r01_checked += 1
                r01_hits.append(
                    _mk_finding(
                        "R01",
                        "ARITHMETIC",
                        "P0",
                        "rule.R01.invalid_numeric",
                        summary_en=f"Invoice line {item.line_no} contains an invalid numeric value.",
                        summary_zh=f"发票第 {item.line_no} 行存在无效数值，无法完成金额计算。",
                        detail={"line_no": item.line_no, "row_index": row_idx, "qty": q_r.raw, "unit_price": u_r.raw, "line_total": t_r.raw},
                        correction_targets=targets,
                        anchors=anc,
                        source_doc_types=["CI"],
                        docs_used=[ci],
                    )
                )
                continue
            if q_r.value is None or u_r.value is None or t_r.value is None:
                r01_unevaluated += 1
                continue
            r01_checked += 1
            expected = q_r.value * u_r.value
            diff = abs(expected - t_r.value)
            if diff > Decimal("0.02"):
                dir_en = "higher" if t_r.value > expected else "lower"
                dir_zh = "多算了" if t_r.value > expected else "少算了"
                r01_hits.append(
                    _mk_finding(
                        "R01",
                        "ARITHMETIC",
                        "P0",
                        "rule.R01.line_arithmetic_mismatch",
                        summary_en=(
                            f"Invoice line {item.line_no} shows {_fmt_money_en(t_r.value, curr)}, "
                            f"which is {_fmt_money_en(diff, curr)} {dir_en} than "
                            f"{_fmt_dec(q_r.value)} × {_fmt_money_en(u_r.value, curr)} ({_fmt_money_en(expected, curr)})."
                        ),
                        summary_zh=(
                            f"发票第 {item.line_no} 行列明金额 {_fmt_money_zh(t_r.value, curr)}，"
                            f"按数量 {_fmt_dec(q_r.value)} × 单价 {_fmt_money_zh(u_r.value, curr)} 应为 "
                            f"{_fmt_money_zh(expected, curr)}，{dir_zh} {_fmt_money_zh(diff, curr)}。"
                        ),
                        detail={
                            "line_no": item.line_no,
                            "row_index": row_idx,
                            "description": item.description or "",
                            "currency": curr,
                            "qty": str(q_r.value),
                            "unit_price": str(u_r.value),
                            "expected": str(expected),
                            "stated": str(t_r.value),
                            "diff": str(diff),
                        },
                        correction_targets=targets,
                        anchors=anc,
                        source_doc_types=["CI"],
                        docs_used=[ci],
                    )
                )
        if r01_checked == 0:
            findings.append(
                _mk_finding(
                    "R01",
                    "ARITHMETIC",
                    "SKIPPED",
                    "rule.R01.skipped",
                    summary_en=f"Skipped: {r01_unevaluated} invoice line(s) lacked complete quantity, unit price, or amount.",
                    summary_zh=f"未触发：{r01_unevaluated} 行发票明细缺少完整的数量、单价或金额。",
                    detail={"reason": "CI无完整行金额字段", "checked_rows": 0, "unevaluated_rows": r01_unevaluated},
                )
            )
        elif r01_hits:
            findings.extend(r01_hits)
        else:
            findings.append(
                _mk_finding(
                    "R01",
                    "ARITHMETIC",
                    "PASS",
                    "rule.R01.pass",
                    summary_en=f"All {r01_checked} evaluated invoice line amounts match quantity × unit price.",
                    summary_zh=f"已核对 {r01_checked} 行发票明细，金额计算全部正确。",
                    detail={"checked_lines": r01_checked, "checked_rows": r01_checked, "unevaluated_rows": r01_unevaluated},
                    source_doc_types=["CI"],
                )
            )

    # ── R02: CI Grand Total (sum(line_total) + charges - discounts ≈ stated_grand_total ± 0.05) ──
    if not ci or not ci.line_items or ci.stated_grand_total is None:
        findings.append(
            _mk_finding(
                "R02",
                "ARITHMETIC",
                "SKIPPED",
                "rule.R02.skipped",
                summary_en="Skipped: missing invoice line items or grand total.",
                summary_zh="未触发：缺少商业发票明细或发票总额。",
                detail={"reason": "缺CI明细或总金额"},
            )
        )
    else:
        gt_r = safe_decimal(ci.stated_grand_total)
        ch_r = safe_decimal(ci.charges)
        ds_r = safe_decimal(ci.discounts)
        curr = ci.currency or "USD"
        line_vals: list[Decimal] = []
        missing_lt = 0
        any_bad = gt_r.invalid or ch_r.invalid or ds_r.invalid
        for it in ci.line_items:
            lt_r = safe_decimal(it.line_total)
            if lt_r.invalid:
                any_bad = True
            elif lt_r.value is not None:
                line_vals.append(lt_r.value)
            else:
                missing_lt += 1
        anc = [ci.anchors.get("stated_grand_total")]
        r02_targets = [
            _mk_target(
                doc_type="CI",
                field_path="stated_grand_total",
                field="stated_grand_total",
                label_en="Invoice Grand Total",
                label_zh="发票总金额",
                value_type="decimal",
                unit=curr,
                current_value=ci.stated_grand_total,
                anchor=ci.anchors.get("stated_grand_total"),
            ),
        ]
        if any_bad or gt_r.value is None or not line_vals:
            findings.append(
                _mk_finding(
                    "R02",
                    "ARITHMETIC",
                    "P0",
                    "rule.R02.invalid_numeric",
                    summary_en="Invoice grand total, charges, or discounts contain an invalid numeric value.",
                    summary_zh="商业发票总金额、附加费或折扣包含无效数值。",
                    detail={"stated_grand_total": gt_r.raw, "charges": ch_r.raw, "discounts": ds_r.raw, "checked_rows": len(line_vals), "unevaluated_rows": missing_lt},
                    correction_targets=r02_targets,
                    anchors=anc,
                    source_doc_types=["CI"],
                    docs_used=[ci],
                    fields_used=["stated_grand_total"],
                )
            )
        else:
            line_sum = sum(line_vals, Decimal("0"))
            charges_v = ch_r.value or Decimal("0")
            discounts_v = ds_r.value or Decimal("0")
            expected_total = line_sum + charges_v - discounts_v
            diff = abs(expected_total - gt_r.value)
            if diff > Decimal("0.05"):
                findings.append(
                    _mk_finding(
                        "R02",
                        "ARITHMETIC",
                        "P0",
                        "rule.R02.grand_total_mismatch",
                        summary_en=(
                            f"Invoice grand total shows {_fmt_money_en(gt_r.value, curr)}, "
                            f"but lines plus charges minus discounts equal {_fmt_money_en(expected_total, curr)} "
                            f"(difference {_fmt_money_en(diff, curr)})."
                        ),
                        summary_zh=(
                            f"商业发票总额列明 {_fmt_money_zh(gt_r.value, curr)}，"
                            f"按各行金额加费用减折扣合计应为 {_fmt_money_zh(expected_total, curr)}，"
                            f"相差 {_fmt_money_zh(diff, curr)}。"
                        ),
                        detail={
                            "currency": curr,
                            "line_sum": str(line_sum),
                            "charges": str(charges_v),
                            "discounts": str(discounts_v),
                            "expected_total": str(expected_total),
                            "stated_grand_total": str(gt_r.value),
                            "diff": str(diff),
                            "checked_rows": len(line_vals),
                            "unevaluated_rows": missing_lt,
                        },
                        correction_targets=r02_targets,
                        anchors=anc,
                        source_doc_types=["CI"],
                        docs_used=[ci],
                        fields_used=["stated_grand_total"],
                    )
                )
            else:
                findings.append(
                    _mk_finding(
                        "R02",
                        "ARITHMETIC",
                        "PASS",
                        "rule.R02.pass",
                        summary_en=f"Invoice grand total ({_fmt_money_en(gt_r.value, curr)}) matches the sum of line items.",
                        summary_zh=f"商业发票总金额（{_fmt_money_zh(gt_r.value, curr)}）与明细行加总一致。",
                        detail={"stated_grand_total": str(gt_r.value), "checked_rows": len(line_vals), "unevaluated_rows": missing_lt},
                        source_doc_types=["CI"],
                    )
                )

    # ── R03: PL Total Cartons Exact Sum (zero tolerance) ──
    if not pl or not pl.line_items or pl.stated_total_cartons is None:
        findings.append(
            _mk_finding(
                "R03",
                "ARITHMETIC",
                "SKIPPED",
                "rule.R03.skipped",
                summary_en="Skipped: missing packing list carton rows or stated carton total.",
                summary_zh="未触发：缺少装箱单逐行箱数或总箱数。",
                detail={"reason": "缺PL明细或总箱数"},
            )
        )
    else:
        st_c = safe_decimal(pl.stated_total_cartons)
        row_cs = [safe_decimal(it.cartons) for it in pl.line_items if it.cartons is not None]
        missing_c = sum(1 for it in pl.line_items if it.cartons is None)
        r03_targets = [
            _mk_target(
                doc_type="PL",
                field_path="stated_total_cartons",
                field="total_cartons",
                label_en="Packing List Total Cartons",
                label_zh="装箱单总箱数",
                value_type="integer",
                unit=pl.package_unit or "CTNS",
                current_value=pl.stated_total_cartons,
                anchor=pl.anchors.get("stated_total_cartons"),
            )
        ]
        if st_c.invalid or any(x.invalid for x in row_cs) or st_c.value is None or not row_cs:
            findings.append(
                _mk_finding(
                    "R03",
                    "ARITHMETIC",
                    "P0",
                    "rule.R03.invalid_numeric",
                    summary_en="Packing List carton counts contain an invalid numeric value.",
                    summary_zh="装箱单箱数字段包含无效数值。",
                    detail={"checked_rows": len(row_cs), "unevaluated_rows": missing_c},
                    correction_targets=r03_targets,
                    anchors=[pl.anchors.get("stated_total_cartons")],
                    source_doc_types=["PL"],
                    docs_used=[pl],
                )
            )
        else:
            sum_c = sum((x.value for x in row_cs if x.value is not None), Decimal("0"))
            if sum_c != st_c.value:
                diff_c = abs(sum_c - st_c.value)
                findings.append(
                    _mk_finding(
                        "R03",
                        "ARITHMETIC",
                        "P0",
                        "rule.R03.pl_cartons_sum_mismatch",
                        summary_en=f"Packing List carton rows sum to {_fmt_dec(sum_c)}, but stated total is {_fmt_dec(st_c.value)} (difference {_fmt_dec(diff_c)}).",
                        summary_zh=f"装箱单逐行箱数合计为 {_fmt_dec(sum_c)} 箱，与列明总箱数 {_fmt_dec(st_c.value)} 箱相差 {_fmt_dec(diff_c)} 箱。",
                        detail={"sum_cartons": str(sum_c), "stated_total_cartons": str(st_c.value), "diff": str(diff_c), "checked_rows": len(row_cs), "unevaluated_rows": missing_c},
                        correction_targets=r03_targets,
                        anchors=[pl.anchors.get("stated_total_cartons")],
                        source_doc_types=["PL"],
                        docs_used=[pl],
                        fields_used=["stated_total_cartons"],
                    )
                )
            else:
                findings.append(
                    _mk_finding(
                        "R03",
                        "ARITHMETIC",
                        "PASS",
                        "rule.R03.pass",
                        summary_en=f"Packing List carton rows match stated total ({_fmt_dec(st_c.value)}).",
                        summary_zh=f"装箱单逐行箱数加总与总箱数（{_fmt_dec(st_c.value)} 箱）一致。",
                        detail={"total_cartons": str(st_c.value), "checked_rows": len(row_cs), "unevaluated_rows": missing_c},
                        source_doc_types=["PL"],
                    )
                )

    # ── R04: PL Total GW Sum (±0.10 kg) ──
    if not pl or not pl.line_items or pl.stated_total_gw is None:
        findings.append(
            _mk_finding(
                "R04",
                "ARITHMETIC",
                "SKIPPED",
                "rule.R04.skipped",
                summary_en="Skipped: missing packing list gross-weight rows or total.",
                summary_zh="未触发：缺少装箱单逐行毛重或总毛重。",
                detail={"reason": "缺PL逐行毛重或总毛重"},
            )
        )
    else:
        st_gw = safe_decimal(pl.stated_total_gw)
        row_gws = [safe_decimal(it.gw) for it in pl.line_items if it.gw is not None]
        missing_gw = sum(1 for it in pl.line_items if it.gw is None)
        gw_u = pl.gw_unit or "kg"
        gw_u_zh = _UNIT_ZH.get(gw_u.upper(), gw_u)
        r04_targets = [
            _mk_target(
                doc_type="PL",
                field_path="stated_total_gw",
                field="total_gw",
                label_en=f"Packing List Total Gross Weight ({gw_u})",
                label_zh=f"装箱单总毛重（{gw_u_zh}）",
                value_type="decimal",
                unit=gw_u,
                current_value=pl.stated_total_gw,
                anchor=pl.anchors.get("stated_total_gw"),
            )
        ]
        if st_gw.invalid or any(x.invalid for x in row_gws) or st_gw.value is None or not row_gws:
            findings.append(
                _mk_finding(
                    "R04",
                    "ARITHMETIC",
                    "P0",
                    "rule.R04.invalid_numeric",
                    summary_en="Packing List gross weights contain an invalid numeric value.",
                    summary_zh="装箱单毛重字段包含无效数值。",
                    detail={"checked_rows": len(row_gws), "unevaluated_rows": missing_gw},
                    correction_targets=r04_targets,
                    anchors=[pl.anchors.get("stated_total_gw")],
                    source_doc_types=["PL"],
                    docs_used=[pl],
                )
            )
        else:
            sum_gw = sum((x.value for x in row_gws if x.value is not None), Decimal("0"))
            diff = abs(sum_gw - st_gw.value)
            if diff > Decimal("0.10"):
                findings.append(
                    _mk_finding(
                        "R04",
                        "ARITHMETIC",
                        "P0",
                        "rule.R04.pl_gw_sum_mismatch",
                        summary_en=f"Packing List row gross weights sum to {_fmt_dec(sum_gw, 2)} {gw_u}, but stated total is {_fmt_dec(st_gw.value, 2)} {gw_u} (difference {_fmt_dec(diff, 2)} {gw_u}).",
                        summary_zh=f"装箱单逐行毛重合计 {_fmt_dec(sum_gw, 2)} {gw_u_zh}，与总毛重 {_fmt_dec(st_gw.value, 2)} {gw_u_zh} 相差 {_fmt_dec(diff, 2)} {gw_u_zh}。",
                        detail={"sum_gw": str(sum_gw), "stated_total_gw": str(st_gw.value), "diff": str(diff), "unit": gw_u, "checked_rows": len(row_gws), "unevaluated_rows": missing_gw},
                        correction_targets=r04_targets,
                        anchors=[pl.anchors.get("stated_total_gw")],
                        source_doc_types=["PL"],
                        docs_used=[pl],
                        fields_used=["stated_total_gw"],
                    )
                )
            else:
                findings.append(
                    _mk_finding(
                        "R04",
                        "ARITHMETIC",
                        "PASS",
                        "rule.R04.pass",
                        summary_en=f"Packing List gross weight sum matches stated total ({_fmt_dec(st_gw.value, 2)} {gw_u}).",
                        summary_zh=f"装箱单逐行毛重加总与总毛重（{_fmt_dec(st_gw.value, 2)} {gw_u_zh}）一致。",
                        detail={"total_gw": str(st_gw.value), "checked_rows": len(row_gws), "unevaluated_rows": missing_gw},
                        source_doc_types=["PL"],
                    )
                )

    # ── R05: PL Total NW Sum (±0.10 kg) ──
    if not pl or not pl.line_items or pl.stated_total_nw is None:
        findings.append(
            _mk_finding(
                "R05",
                "ARITHMETIC",
                "SKIPPED",
                "rule.R05.skipped",
                summary_en="Skipped: missing packing list net-weight rows or total.",
                summary_zh="未触发：缺少装箱单逐行净重或总净重。",
                detail={"reason": "缺PL逐行净重或总净重"},
            )
        )
    else:
        st_nw = safe_decimal(pl.stated_total_nw)
        row_nws = [safe_decimal(it.nw) for it in pl.line_items if it.nw is not None]
        missing_nw = sum(1 for it in pl.line_items if it.nw is None)
        nw_u = pl.nw_unit or "kg"
        nw_u_zh = _UNIT_ZH.get(nw_u.upper(), nw_u)
        r05_targets = [
            _mk_target(
                doc_type="PL",
                field_path="stated_total_nw",
                field="total_nw",
                label_en=f"Packing List Total Net Weight ({nw_u})",
                label_zh=f"装箱单总净重（{nw_u_zh}）",
                value_type="decimal",
                unit=nw_u,
                current_value=pl.stated_total_nw,
                anchor=pl.anchors.get("stated_total_nw"),
            )
        ]
        if st_nw.invalid or any(x.invalid for x in row_nws) or st_nw.value is None or not row_nws:
            findings.append(
                _mk_finding(
                    "R05",
                    "ARITHMETIC",
                    "P0",
                    "rule.R05.invalid_numeric",
                    summary_en="Packing List net weights contain an invalid numeric value.",
                    summary_zh="装箱单净重字段包含无效数值。",
                    detail={"checked_rows": len(row_nws), "unevaluated_rows": missing_nw},
                    correction_targets=r05_targets,
                    anchors=[pl.anchors.get("stated_total_nw")],
                    source_doc_types=["PL"],
                    docs_used=[pl],
                )
            )
        else:
            sum_nw = sum((x.value for x in row_nws if x.value is not None), Decimal("0"))
            diff = abs(sum_nw - st_nw.value)
            if diff > Decimal("0.10"):
                findings.append(
                    _mk_finding(
                        "R05",
                        "ARITHMETIC",
                        "P0",
                        "rule.R05.pl_nw_sum_mismatch",
                        summary_en=f"Packing List row net weights sum to {_fmt_dec(sum_nw, 2)} {nw_u}, but stated total is {_fmt_dec(st_nw.value, 2)} {nw_u} (difference {_fmt_dec(diff, 2)} {nw_u}).",
                        summary_zh=f"装箱单逐行净重合计 {_fmt_dec(sum_nw, 2)} {nw_u_zh}，与总净重 {_fmt_dec(st_nw.value, 2)} {nw_u_zh} 相差 {_fmt_dec(diff, 2)} {nw_u_zh}。",
                        detail={"sum_nw": str(sum_nw), "stated_total_nw": str(st_nw.value), "diff": str(diff), "unit": nw_u, "checked_rows": len(row_nws), "unevaluated_rows": missing_nw},
                        correction_targets=r05_targets,
                        anchors=[pl.anchors.get("stated_total_nw")],
                        source_doc_types=["PL"],
                        docs_used=[pl],
                        fields_used=["stated_total_nw"],
                    )
                )
            else:
                findings.append(
                    _mk_finding(
                        "R05",
                        "ARITHMETIC",
                        "PASS",
                        "rule.R05.pass",
                        summary_en=f"Packing List net weight sum matches stated total ({_fmt_dec(st_nw.value, 2)} {nw_u}).",
                        summary_zh=f"装箱单逐行净重加总与总净重（{_fmt_dec(st_nw.value, 2)} {nw_u_zh}）一致。",
                        detail={"total_nw": str(st_nw.value), "checked_rows": len(row_nws), "unevaluated_rows": missing_nw},
                        source_doc_types=["PL"],
                    )
                )

    # ── R06: PL Total CBM Sum (±0.05 CBM, P1) ──
    if not pl or not pl.line_items or pl.stated_total_cbm is None:
        findings.append(
            _mk_finding(
                "R06",
                "ARITHMETIC",
                "SKIPPED",
                "rule.R06.skipped",
                summary_en="Skipped: missing packing list volume rows or total CBM.",
                summary_zh="未触发：缺少装箱单逐行体积或总体积。",
                detail={"reason": "缺PL逐行体积或总体积"},
            )
        )
    else:
        st_cbm = safe_decimal(pl.stated_total_cbm)
        row_cbms = [safe_decimal(it.cbm) for it in pl.line_items if it.cbm is not None]
        missing_cbm = sum(1 for it in pl.line_items if it.cbm is None)
        r06_targets = [
            _mk_target(
                doc_type="PL",
                field_path="stated_total_cbm",
                field="total_cbm",
                label_en="Packing List Total Volume (CBM)",
                label_zh="装箱单总体积（立方米）",
                value_type="decimal",
                unit="CBM",
                current_value=pl.stated_total_cbm,
                anchor=pl.anchors.get("stated_total_cbm"),
            )
        ]
        if st_cbm.invalid or any(x.invalid for x in row_cbms) or st_cbm.value is None or not row_cbms:
            findings.append(
                _mk_finding(
                    "R06",
                    "ARITHMETIC",
                    "P1",
                    "rule.R06.invalid_numeric",
                    summary_en="Packing List volume (CBM) contains an invalid numeric value.",
                    summary_zh="装箱单体积（CBM）字段包含无效数值。",
                    detail={"checked_rows": len(row_cbms), "unevaluated_rows": missing_cbm},
                    correction_targets=r06_targets,
                    anchors=[pl.anchors.get("stated_total_cbm")],
                    source_doc_types=["PL"],
                    docs_used=[pl],
                )
            )
        else:
            sum_cbm = sum((x.value for x in row_cbms if x.value is not None), Decimal("0"))
            diff = abs(sum_cbm - st_cbm.value)
            if diff > Decimal("0.05"):
                findings.append(
                    _mk_finding(
                        "R06",
                        "ARITHMETIC",
                        "P1",
                        "rule.R06.pl_cbm_sum_mismatch",
                        summary_en=f"Packing List row volumes sum to {_fmt_dec(sum_cbm)} CBM, but stated total is {_fmt_dec(st_cbm.value)} CBM (difference {_fmt_dec(diff)} CBM).",
                        summary_zh=f"装箱单逐行体积合计 {_fmt_dec(sum_cbm)} 立方米，与总体积 {_fmt_dec(st_cbm.value)} 立方米相差 {_fmt_dec(diff)} 立方米。",
                        detail={"sum_cbm": str(sum_cbm), "stated_total_cbm": str(st_cbm.value), "diff": str(diff), "checked_rows": len(row_cbms), "unevaluated_rows": missing_cbm},
                        correction_targets=r06_targets,
                        anchors=[pl.anchors.get("stated_total_cbm")],
                        source_doc_types=["PL"],
                        docs_used=[pl],
                        fields_used=["stated_total_cbm"],
                    )
                )
            else:
                findings.append(
                    _mk_finding(
                        "R06",
                        "ARITHMETIC",
                        "PASS",
                        "rule.R06.pass",
                        summary_en=f"Packing List volume rows match stated total ({_fmt_dec(st_cbm.value)} CBM).",
                        summary_zh=f"装箱单逐行体积加总与总体积（{_fmt_dec(st_cbm.value)} 立方米）一致。",
                        detail={"total_cbm": str(st_cbm.value), "checked_rows": len(row_cbms), "unevaluated_rows": missing_cbm},
                        source_doc_types=["PL"],
                    )
                )

    # ── R07: CI vs PL Total Quantity (with unit normalization & TRUE quantity anchors) ──
    if not ci or not pl or not ci.line_items or not pl.line_items:
        findings.append(
            _mk_finding(
                "R07",
                "ARITHMETIC",
                "SKIPPED",
                "rule.R07.skipped",
                summary_en="Skipped: missing Invoice or Packing List item quantities.",
                summary_zh="未触发：缺少商业发票或装箱单明细数量。",
                detail={"reason": "缺CI或PL明细数量"},
            )
        )
    else:
        ci_dims: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        pl_dims: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        bad_q = False
        ci_qty_checked = 0
        pl_qty_checked = 0
        for it in ci.line_items:
            q = safe_decimal(it.qty)
            if q.invalid:
                bad_q = True
            elif q.value is not None:
                ci_qty_checked += 1
                dim, mult = normalize_qty_unit(it.qty_unit)
                ci_dims[dim] += q.value * mult
        for it in pl.line_items:
            q = safe_decimal(it.qty)
            if q.invalid:
                bad_q = True
            elif q.value is not None:
                pl_qty_checked += 1
                dim, mult = normalize_qty_unit(it.qty_unit)
                pl_dims[dim] += q.value * mult

        if not ci_dims or not pl_dims:
            findings.append(
                _mk_finding(
                    "R07",
                    "ARITHMETIC",
                    "SKIPPED",
                    "rule.R07.skipped",
                    summary_en="Skipped: no valid quantities found in Invoice or Packing List.",
                    summary_zh="未触发：发票或装箱单未提取到有效数量。",
                    detail={"reason": "CI或PL无有效数量"},
                )
            )
        elif bad_q or dict(ci_dims) != dict(pl_dims):
            # Anchor directly to actual quantity fields/rows (NEVER monetary grand total or PL carton total!)
            qty_anchors: list[SourceAnchor | None] = []
            r07_targets: list[dict[str, Any]] = []
            pair_count = max(len(ci.line_items), len(pl.line_items))
            for idx_i in range(pair_count):
                c_it = ci.line_items[idx_i] if idx_i < len(ci.line_items) else None
                p_it = pl.line_items[idx_i] if idx_i < len(pl.line_items) else None
                cq = safe_decimal(c_it.qty).value if c_it else None
                pq = safe_decimal(p_it.qty).value if p_it else None
                cdim, cmult = normalize_qty_unit(c_it.qty_unit) if c_it else ("PCS", Decimal("1"))
                pdim, pmult = normalize_qty_unit(p_it.qty_unit) if p_it else ("PCS", Decimal("1"))
                if c_it is None or p_it is None or cq is None or pq is None or (cq * cmult, cdim) != (pq * pmult, pdim):
                    if c_it is not None:
                        c_anc = c_it.anchors.get("qty") or c_it.anchors.get("row")
                        if c_anc is not None:
                            qty_anchors.append(c_anc)
                        r07_targets.append(
                            _mk_target(
                                doc_type="CI",
                                field_path=f"items[{idx_i}].qty",
                                field="qty",
                                row_index=idx_i,
                                line_no=c_it.line_no,
                                label_en=f"Invoice Line {c_it.line_no} Quantity",
                                label_zh=f"发票第 {c_it.line_no} 行数量",
                                value_type="decimal",
                                unit=c_it.qty_unit,
                                current_value=c_it.qty,
                                anchor=c_anc,
                            )
                        )
                    if p_it is not None:
                        p_anc = p_it.anchors.get("qty") or p_it.anchors.get("row")
                        if p_anc is not None:
                            qty_anchors.append(p_anc)
                        r07_targets.append(
                            _mk_target(
                                doc_type="PL",
                                field_path=f"items[{idx_i}].qty",
                                field="qty",
                                row_index=idx_i,
                                line_no=p_it.line_no,
                                label_en=f"Packing List Line {p_it.line_no} Quantity",
                                label_zh=f"装箱单第 {p_it.line_no} 行数量",
                                value_type="decimal",
                                unit=p_it.qty_unit,
                                current_value=p_it.qty,
                                anchor=p_anc,
                            )
                        )
                    if len(r07_targets) >= 6:
                        break
            if not qty_anchors:
                for it in ci.line_items[:1]:
                    qty_anchors.append(it.anchors.get("qty") or it.anchors.get("row"))
                for it in pl.line_items[:1]:
                    qty_anchors.append(it.anchors.get("qty") or it.anchors.get("row"))

            ci_en = ", ".join(f"{_fmt_dec(v)} {k}" for k, v in ci_dims.items())
            pl_en = ", ".join(f"{_fmt_dec(v)} {k}" for k, v in pl_dims.items())
            ci_zh = "、".join(f"{_fmt_dec(v)} {_UNIT_ZH.get(k, k)}" for k, v in ci_dims.items())
            pl_zh = "、".join(f"{_fmt_dec(v)} {_UNIT_ZH.get(k, k)}" for k, v in pl_dims.items())
            findings.append(
                _mk_finding(
                    "R07",
                    "ARITHMETIC",
                    "P0",
                    "rule.R07.qty_mismatch",
                    summary_en=f"Total quantities do not match: Invoice shows {ci_en}, while Packing List shows {pl_en}.",
                    summary_zh=f"发票与装箱单总数量不一致：商业发票为 {ci_zh}，装箱单为 {pl_zh}。",
                    detail={
                        "ci_qty_by_unit": {k: str(v) for k, v in ci_dims.items()},
                        "pl_qty_by_unit": {k: str(v) for k, v in pl_dims.items()},
                        "ci_rows_checked": ci_qty_checked,
                        "pl_rows_checked": pl_qty_checked,
                    },
                    correction_targets=r07_targets,
                    anchors=qty_anchors,
                    source_doc_types=["CI", "PL"],
                    docs_used=[ci, pl],
                )
            )
        else:
            qty_txt_en = ", ".join(f"{_fmt_dec(v)} {k}" for k, v in ci_dims.items())
            qty_txt_zh = "、".join(f"{_fmt_dec(v)} {_UNIT_ZH.get(k, k)}" for k, v in ci_dims.items())
            findings.append(
                _mk_finding(
                    "R07",
                    "ARITHMETIC",
                    "PASS",
                    "rule.R07.pass",
                    summary_en=f"Invoice and Packing List total quantities match ({qty_txt_en}).",
                    summary_zh=f"商业发票与装箱单总数量一致（{qty_txt_zh}）。",
                    detail={"qty_by_unit": {k: str(v) for k, v in ci_dims.items()}},
                    source_doc_types=["CI", "PL"],
                )
            )

    # ── R08: CI Grand Total <= L/C or PO Cap * (1 + tol) ──
    cap_doc = lc if (lc and lc.max_amount is not None) else (po if (po and po.max_amount is not None) else None)
    if not ci or ci.stated_grand_total is None or cap_doc is None:
        findings.append(
            _mk_finding(
                "R08",
                "ARITHMETIC",
                "SKIPPED",
                "rule.R08.skipped",
                summary_en="Skipped: no L/C or PO amount ceiling uploaded.",
                summary_zh="未触发：未上传信用证或采购订单金额上限。",
                detail={"reason": "缺单据（未上传L/C或PO）"},
            )
        )
    else:
        ci_gt = safe_decimal(ci.stated_grand_total)
        cap_v = safe_decimal(cap_doc.max_amount)
        curr = ci.currency or cap_doc.currency or "USD"
        r08_targets = [
            _mk_target(
                doc_type="CI",
                field_path="stated_grand_total",
                field="stated_grand_total",
                label_en="Invoice Grand Total",
                label_zh="商业发票总金额",
                value_type="decimal",
                unit=curr,
                current_value=ci.stated_grand_total,
                anchor=ci.anchors.get("stated_grand_total"),
            ),
            _mk_target(
                doc_type=cap_doc.doc_type,
                field_path="max_amount",
                field="max_amount",
                label_en=f"{_doc_en(cap_doc.doc_type)} Maximum Amount",
                label_zh=f"{_doc_zh(cap_doc.doc_type)}金额上限",
                value_type="decimal",
                unit=curr,
                current_value=cap_doc.max_amount,
                anchor=cap_doc.anchors.get("max_amount"),
            ),
        ]
        if ci_gt.invalid or cap_v.invalid or ci_gt.value is None or cap_v.value is None:
            findings.append(
                _mk_finding(
                    "R08",
                    "ARITHMETIC",
                    "P0",
                    "rule.R08.invalid_numeric",
                    summary_en=f"Invoice total or {_doc_en(cap_doc.doc_type)} cap contains an invalid numeric value.",
                    summary_zh=f"商业发票总额或{_doc_zh(cap_doc.doc_type)}上限金额包含无效数值。",
                    correction_targets=r08_targets,
                    anchors=[ci.anchors.get("stated_grand_total"), cap_doc.anchors.get("max_amount")],
                    source_doc_types=["CI", cap_doc.doc_type],
                )
            )
        else:
            eff_tol = cfg.lc_tolerance_pct if cap_doc.doc_type == "LC" else Decimal("0")
            effective_limit = cap_v.value * (Decimal("1") + eff_tol)
            if ci_gt.value > effective_limit:
                excess = ci_gt.value - effective_limit
                findings.append(
                    _mk_finding(
                        "R08",
                        "ARITHMETIC",
                        "P0",
                        "rule.R08.exceeds_credit_cap",
                        summary_en=(
                            f"Invoice total ({_fmt_money_en(ci_gt.value, curr)}) exceeds {_doc_en(cap_doc.doc_type)} limit "
                            f"({_fmt_money_en(effective_limit, curr)}) by {_fmt_money_en(excess, curr)}."
                        ),
                        summary_zh=(
                            f"商业发票总额（{_fmt_money_zh(ci_gt.value, curr)}）超出{_doc_zh(cap_doc.doc_type)}允许上限"
                            f"（{_fmt_money_zh(effective_limit, curr)}）{_fmt_money_zh(excess, curr)}。"
                        ),
                        detail={
                            "ci_grand_total": str(ci_gt.value),
                            "cap_doc": cap_doc.doc_type,
                            "cap_amount": str(cap_v.value),
                            "tolerance_pct": str(eff_tol),
                            "effective_limit": str(effective_limit),
                            "excess": str(excess),
                            "currency": curr,
                        },
                        correction_targets=r08_targets,
                        anchors=[ci.anchors.get("stated_grand_total"), cap_doc.anchors.get("max_amount")],
                        source_doc_types=["CI", cap_doc.doc_type],
                        docs_used=[ci, cap_doc],
                    )
                )
            else:
                findings.append(
                    _mk_finding(
                        "R08",
                        "ARITHMETIC",
                        "PASS",
                        "rule.R08.pass",
                        summary_en=f"Invoice total is within the {_doc_en(cap_doc.doc_type)} ceiling ({_fmt_money_en(effective_limit, curr)}).",
                        summary_zh=f"商业发票总额未超出{_doc_zh(cap_doc.doc_type)}上限（{_fmt_money_zh(effective_limit, curr)}）。",
                        detail={"effective_limit": str(effective_limit)},
                        source_doc_types=["CI", cap_doc.doc_type],
                    )
                )

    # ── R09: Per-row NW <= GW and both > 0 (EXPLICIT NW & GW correction targets) ──
    r09_hits: list[RuleFindingRecord] = []
    r09_checked = 0
    r09_unevaluated = 0
    for d in [x for x in (pl, ci) if x is not None]:
        nw_u = d.nw_unit or "kg"
        gw_u = d.gw_unit or "kg"
        nw_u_zh = _UNIT_ZH.get(nw_u.upper(), nw_u)
        gw_u_zh = _UNIT_ZH.get(gw_u.upper(), gw_u)
        for row_idx, it in enumerate(d.line_items):
            if it.nw is None and it.gw is None:
                continue
            nw_r = safe_decimal(it.nw)
            gw_r = safe_decimal(it.gw)
            anc = [it.anchors.get("nw"), it.anchors.get("gw"), it.anchors.get("row")]
            r09_targets = [
                _mk_target(
                    doc_type=d.doc_type,
                    field_path=f"items[{row_idx}].nw",
                    field="net_weight",
                    row_index=row_idx,
                    line_no=it.line_no,
                    label_en=f"{_doc_en(d.doc_type)} Line {it.line_no} Net Weight",
                    label_zh=f"{_doc_zh(d.doc_type)}第 {it.line_no} 行净重",
                    value_type="decimal",
                    unit=nw_u,
                    current_value=it.nw,
                    anchor=it.anchors.get("nw") or it.anchors.get("row"),
                ),
                _mk_target(
                    doc_type=d.doc_type,
                    field_path=f"items[{row_idx}].gw",
                    field="gross_weight",
                    row_index=row_idx,
                    line_no=it.line_no,
                    label_en=f"{_doc_en(d.doc_type)} Line {it.line_no} Gross Weight",
                    label_zh=f"{_doc_zh(d.doc_type)}第 {it.line_no} 行毛重",
                    value_type="decimal",
                    unit=gw_u,
                    current_value=it.gw,
                    anchor=it.anchors.get("gw") or it.anchors.get("row"),
                ),
            ]
            if nw_r.invalid or gw_r.invalid:
                r09_checked += 1
                r09_hits.append(
                    _mk_finding(
                        "R09",
                        "PHYSICAL",
                        "P0",
                        "rule.R09.invalid_weight",
                        summary_en=f"{_doc_en(d.doc_type)} line {it.line_no} has an invalid net or gross weight value.",
                        summary_zh=f"{_doc_zh(d.doc_type)}第 {it.line_no} 行毛重或净重数值无效。",
                        detail={"doc_type": d.doc_type, "line_no": it.line_no, "row_index": row_idx, "nw": nw_r.raw, "gw": gw_r.raw},
                        correction_targets=r09_targets,
                        anchors=anc,
                        source_doc_types=[d.doc_type],
                        docs_used=[d],
                    )
                )
                continue
            if nw_r.value is None or gw_r.value is None:
                r09_unevaluated += 1
                continue
            r09_checked += 1
            nw_kg = weight_to_kg(nw_r.value, nw_u)
            gw_kg = weight_to_kg(gw_r.value, gw_u)
            if nw_r.value <= Decimal("0") or gw_r.value <= Decimal("0"):
                r09_hits.append(
                    _mk_finding(
                        "R09",
                        "PHYSICAL",
                        "P0",
                        "rule.R09.non_positive_weight",
                        summary_en=f"{_doc_en(d.doc_type)} line {it.line_no} has a non-positive weight (Net {_fmt_dec(nw_r.value, 2)} {nw_u}, Gross {_fmt_dec(gw_r.value, 2)} {gw_u}).",
                        summary_zh=f"{_doc_zh(d.doc_type)}第 {it.line_no} 行重量非正值（净重 {_fmt_dec(nw_r.value, 2)} {nw_u_zh}，毛重 {_fmt_dec(gw_r.value, 2)} {gw_u_zh}），请核对。",
                        detail={
                            "doc_type": d.doc_type,
                            "line_no": it.line_no,
                            "row_index": row_idx,
                            "description": it.description or "",
                            "nw": str(nw_r.value),
                            "gw": str(gw_r.value),
                            "nw_unit": nw_u,
                            "gw_unit": gw_u,
                            "reason_code": "NON_POSITIVE_WEIGHT",
                        },
                        correction_targets=r09_targets,
                        anchors=anc,
                        source_doc_types=[d.doc_type],
                        docs_used=[d],
                    )
                )
            elif nw_kg > gw_kg:
                diff_w = nw_r.value - gw_r.value if nw_u == gw_u else nw_kg - gw_kg
                disp_u = nw_u if nw_u == gw_u else "kg"
                disp_u_zh = _UNIT_ZH.get(disp_u.upper(), disp_u)
                r09_hits.append(
                    _mk_finding(
                        "R09",
                        "PHYSICAL",
                        "P0",
                        "rule.R09.row_nw_exceeds_gw",
                        summary_en=(
                            f"{_doc_en(d.doc_type)} line {it.line_no} net weight ({_fmt_dec(nw_r.value, 2)} {nw_u}) "
                            f"exceeds gross weight ({_fmt_dec(gw_r.value, 2)} {gw_u}) by {_fmt_dec(diff_w, 2)} {disp_u}."
                        ),
                        summary_zh=(
                            f"{_doc_zh(d.doc_type)}第 {it.line_no} 行净重（{_fmt_dec(nw_r.value, 2)} {nw_u_zh}）"
                            f"比毛重（{_fmt_dec(gw_r.value, 2)} {gw_u_zh}）多 {_fmt_dec(diff_w, 2)} {disp_u_zh}，请核对。"
                        ),
                        detail={
                            "doc_type": d.doc_type,
                            "line_no": it.line_no,
                            "row_index": row_idx,
                            "description": it.description or "",
                            "nw": str(nw_r.value),
                            "gw": str(gw_r.value),
                            "nw_unit": nw_u,
                            "gw_unit": gw_u,
                            "diff": str(diff_w),
                            "reason_code": "NW_EXCEEDS_GW",
                        },
                        correction_targets=r09_targets,
                        anchors=anc,
                        source_doc_types=[d.doc_type],
                        docs_used=[d],
                    )
                )
    if r09_checked == 0:
        findings.append(
            _mk_finding(
                "R09",
                "PHYSICAL",
                "SKIPPED",
                "rule.R09.skipped",
                summary_en="Skipped: no line-level net and gross weights present.",
                summary_zh="未触发：无逐行毛净重数据。",
                detail={"reason": "无逐行毛净重数据", "checked_rows": 0, "unevaluated_rows": r09_unevaluated},
            )
        )
    elif r09_hits:
        findings.extend(r09_hits)
    else:
        findings.append(
            _mk_finding(
                "R09",
                "PHYSICAL",
                "PASS",
                "rule.R09.pass",
                summary_en=f"All {r09_checked} checked rows have valid net weight ≤ gross weight.",
                summary_zh=f"已核对 {r09_checked} 行明细，净重均不超过毛重且为正值。",
                detail={"checked_rows": r09_checked, "unevaluated_rows": r09_unevaluated},
            )
        )

    # ── R10: Document-level total NW <= total GW per doc ──
    r10_hits: list[RuleFindingRecord] = []
    r10_checked = 0
    for d in [x for x in (ci, pl, bl) if x is not None]:
        if d.stated_total_nw is None or d.stated_total_gw is None:
            continue
        nw_r = safe_decimal(d.stated_total_nw)
        gw_r = safe_decimal(d.stated_total_gw)
        anc = [d.anchors.get("stated_total_nw"), d.anchors.get("stated_total_gw")]
        nw_u = d.nw_unit or "kg"
        gw_u = d.gw_unit or "kg"
        r10_targets = [
            _mk_target(
                doc_type=d.doc_type,
                field_path="stated_total_nw",
                field="total_nw",
                label_en=f"{_doc_en(d.doc_type)} Total Net Weight ({nw_u})",
                label_zh=f"{_doc_zh(d.doc_type)}总净重",
                value_type="decimal",
                unit=nw_u,
                current_value=d.stated_total_nw,
                anchor=d.anchors.get("stated_total_nw"),
            ),
            _mk_target(
                doc_type=d.doc_type,
                field_path="stated_total_gw",
                field="total_gw",
                label_en=f"{_doc_en(d.doc_type)} Total Gross Weight ({gw_u})",
                label_zh=f"{_doc_zh(d.doc_type)}总毛重",
                value_type="decimal",
                unit=gw_u,
                current_value=d.stated_total_gw,
                anchor=d.anchors.get("stated_total_gw"),
            ),
        ]
        r10_checked += 1
        if nw_r.invalid or gw_r.invalid or nw_r.value is None or gw_r.value is None:
            r10_hits.append(
                _mk_finding(
                    "R10",
                    "PHYSICAL",
                    "P0",
                    "rule.R10.invalid_weight",
                    summary_en=f"{_doc_en(d.doc_type)} total net or gross weight is not a valid number.",
                    summary_zh=f"{_doc_zh(d.doc_type)}总毛重或总净重包含无效数值。",
                    detail={"doc_type": d.doc_type},
                    correction_targets=r10_targets,
                    anchors=anc,
                    source_doc_types=[d.doc_type],
                    docs_used=[d],
                )
            )
            continue
        nw_kg = weight_to_kg(nw_r.value, nw_u)
        gw_kg = weight_to_kg(gw_r.value, gw_u)
        if nw_kg <= Decimal("0") or gw_kg <= Decimal("0") or nw_kg > gw_kg:
            r10_hits.append(
                _mk_finding(
                    "R10",
                    "PHYSICAL",
                    "P0",
                    "rule.R10.doc_nw_exceeds_gw",
                    summary_en=f"{_doc_en(d.doc_type)} total net weight ({_fmt_dec(nw_kg, 2)} kg) exceeds total gross weight ({_fmt_dec(gw_kg, 2)} kg) or is non-positive.",
                    summary_zh=f"{_doc_zh(d.doc_type)}总净重（{_fmt_dec(nw_kg, 2)} 千克）大于总毛重（{_fmt_dec(gw_kg, 2)} 千克）或非正值。",
                    detail={"doc_type": d.doc_type, "total_nw_kg": str(nw_kg), "total_gw_kg": str(gw_kg)},
                    correction_targets=r10_targets,
                    anchors=anc,
                    source_doc_types=[d.doc_type],
                    docs_used=[d],
                    fields_used=["stated_total_nw", "stated_total_gw"],
                )
            )
    if r10_checked == 0:
        findings.append(
            _mk_finding(
                "R10",
                "PHYSICAL",
                "SKIPPED",
                "rule.R10.skipped",
                summary_en="Skipped: no document contains both total net weight and total gross weight.",
                summary_zh="未触发：单据缺少总毛净重。",
                detail={"reason": "单据缺少总毛净重"},
            )
        )
    elif r10_hits:
        findings.extend(r10_hits)
    else:
        findings.append(
            _mk_finding(
                "R10",
                "PHYSICAL",
                "PASS",
                "rule.R10.pass",
                summary_en=f"Total net weight ≤ total gross weight across all {r10_checked} checked document(s).",
                summary_zh=f"已核对 {r10_checked} 份单据，总净重均不超过总毛重。",
                detail={"checked_docs": r10_checked},
            )
        )

    # ── R11: Positive & Non-zero Numeric Fields (strict word-boundary FOC exemption) ──
    r11_hits: list[RuleFindingRecord] = []
    r11_checked = 0
    for d in active_docs:
        for row_idx, it in enumerate(d.line_items):
            foc = _is_foc(it)
            bad_fields: list[dict[str, Any]] = []
            r11_targets: list[dict[str, Any]] = []
            for fname in ("qty", "unit_price", "cartons", "nw", "gw", "cbm"):
                raw_v = getattr(it, fname)
                if raw_v is None:
                    continue
                r11_checked += 1
                res_d = safe_decimal(raw_v)
                bad_reason: str | None = None
                val_disp: str | None = None
                if res_d.invalid:
                    bad_reason = "invalid_numeric"
                    val_disp = res_d.raw
                elif res_d.value is not None:
                    if res_d.value < Decimal("0"):
                        bad_reason = "negative"
                        val_disp = str(res_d.value)
                    elif res_d.value == Decimal("0"):
                        if fname == "unit_price" and foc:
                            continue
                        bad_reason = "zero_non_foc"
                        val_disp = "0"
                if bad_reason:
                    bad_fields.append({"field": fname, "value": val_disp, "reason": bad_reason})
                    r11_targets.append(
                        _mk_target(
                            doc_type=d.doc_type,
                            field_path=f"items[{row_idx}].{fname}",
                            field=fname,
                            row_index=row_idx,
                            line_no=it.line_no,
                            label_en=f"{_doc_en(d.doc_type)} Line {it.line_no} {_FIELD_LABEL_EN.get(fname, fname)}",
                            label_zh=f"{_doc_zh(d.doc_type)}第 {it.line_no} 行{_FIELD_LABEL_ZH.get(fname, fname)}",
                            value_type="decimal",
                            current_value=raw_v,
                            anchor=it.anchors.get(fname) or it.anchors.get("row"),
                        )
                    )
            if bad_fields:
                en_parts = [f"{_FIELD_LABEL_EN.get(b['field'], b['field'])} = {b['value']}" for b in bad_fields]
                zh_parts = [f"{_FIELD_LABEL_ZH.get(b['field'], b['field'])} 为 {b['value']}" for b in bad_fields]
                r11_hits.append(
                    _mk_finding(
                        "R11",
                        "PHYSICAL",
                        "P0",
                        "rule.R11.non_positive_field",
                        summary_en=f"{_doc_en(d.doc_type)} line {it.line_no} has non-positive or invalid values: {', '.join(en_parts)}.",
                        summary_zh=f"{_doc_zh(d.doc_type)}第 {it.line_no} 行存在负数、异常零值或无效数值：{'、'.join(zh_parts)}。",
                        detail={"doc_type": d.doc_type, "line_no": it.line_no, "row_index": row_idx, "bad_fields": bad_fields},
                        correction_targets=r11_targets,
                        anchors=[it.anchors.get(bad_fields[0]["field"]) or it.anchors.get("row")],
                        source_doc_types=[d.doc_type],
                        docs_used=[d],
                    )
                )
    if r11_checked == 0:
        findings.append(
            _mk_finding(
                "R11",
                "PHYSICAL",
                "SKIPPED",
                "rule.R11.skipped",
                summary_en="Skipped: no numeric line items present.",
                summary_zh="未触发：无数值明细行。",
                detail={"reason": "无数值明细行"},
            )
        )
    elif r11_hits:
        findings.extend(r11_hits)
    else:
        findings.append(
            _mk_finding(
                "R11",
                "PHYSICAL",
                "PASS",
                "rule.R11.pass",
                summary_en=f"All {r11_checked} numeric line fields are valid and positive.",
                summary_zh=f"已核对 {r11_checked} 个明细数值字段，均合法且为正值。",
                detail={"checked_fields": r11_checked},
            )
        )

    # ── R12: ISO 4217 Currency Code Validity & Intra-Doc Uniqueness ──
    r12_hits: list[RuleFindingRecord] = []
    r12_checked = 0
    for d in [x for x in (ci, lc, po) if x is not None]:
        doc_currs: set[str] = set()
        if d.currency:
            r12_checked += 1
            c_up = d.currency.strip().upper()
            doc_currs.add(c_up)
            if c_up not in ISO_4217_CODES:
                r12_hits.append(
                    _mk_finding(
                        "R12",
                        "PHYSICAL",
                        "P0",
                        "rule.R12.invalid_iso_currency",
                        summary_en=f"{_doc_en(d.doc_type)} uses '{d.currency}', which is not a valid ISO 4217 currency code.",
                        summary_zh=f"{_doc_zh(d.doc_type)}币种“{d.currency}”不是有效的 ISO 4217 国际标准币种代码。",
                        detail={"doc_type": d.doc_type, "currency": d.currency},
                        correction_targets=[
                            _mk_target(
                                doc_type=d.doc_type,
                                field_path="currency",
                                field="currency",
                                label_en=f"{_doc_en(d.doc_type)} Currency",
                                label_zh=f"{_doc_zh(d.doc_type)}币种",
                                value_type="currency",
                                current_value=d.currency,
                                anchor=d.anchors.get("currency"),
                            )
                        ],
                        anchors=[d.anchors.get("currency")],
                        source_doc_types=[d.doc_type],
                        docs_used=[d],
                    )
                )
        for row_idx, it in enumerate(d.line_items):
            if it.currency:
                r12_checked += 1
                lc_up = it.currency.strip().upper()
                doc_currs.add(lc_up)
                if lc_up not in ISO_4217_CODES:
                    r12_hits.append(
                        _mk_finding(
                            "R12",
                            "PHYSICAL",
                            "P0",
                            "rule.R12.invalid_iso_currency",
                            summary_en=f"{_doc_en(d.doc_type)} line {it.line_no} uses invalid currency '{it.currency}'.",
                            summary_zh=f"{_doc_zh(d.doc_type)}第 {it.line_no} 行币种“{it.currency}”不符合 ISO 4217 规范。",
                            detail={"doc_type": d.doc_type, "line_no": it.line_no, "row_index": row_idx, "currency": it.currency},
                            correction_targets=[
                                _mk_target(
                                    doc_type=d.doc_type,
                                    field_path=f"items[{row_idx}].currency",
                                    field="currency",
                                    row_index=row_idx,
                                    line_no=it.line_no,
                                    label_en=f"{_doc_en(d.doc_type)} Line {it.line_no} Currency",
                                    label_zh=f"{_doc_zh(d.doc_type)}第 {it.line_no} 行币种",
                                    value_type="currency",
                                    current_value=it.currency,
                                    anchor=it.anchors.get("row"),
                                )
                            ],
                            anchors=[it.anchors.get("row")],
                            source_doc_types=[d.doc_type],
                            docs_used=[d],
                        )
                    )
        if len(doc_currs) > 1:
            curr_list = ", ".join(sorted(doc_currs))
            r12_hits.append(
                _mk_finding(
                    "R12",
                    "PHYSICAL",
                    "P0",
                    "rule.R12.mixed_currency_in_doc",
                    summary_en=f"{_doc_en(d.doc_type)} mixes multiple currencies in one document ({curr_list}).",
                    summary_zh=f"{_doc_zh(d.doc_type)}单内混用了多个币种（{curr_list}）。",
                    detail={"doc_type": d.doc_type, "currencies": sorted(doc_currs)},
                    correction_targets=[
                        _mk_target(
                            doc_type=d.doc_type,
                            field_path="currency",
                            field="currency",
                            label_en=f"{_doc_en(d.doc_type)} Currency",
                            label_zh=f"{_doc_zh(d.doc_type)}币种",
                            value_type="currency",
                            current_value=d.currency,
                            anchor=d.anchors.get("currency"),
                        )
                    ],
                    anchors=[d.anchors.get("currency")],
                    source_doc_types=[d.doc_type],
                    docs_used=[d],
                )
            )
    if r12_checked == 0:
        findings.append(
            _mk_finding(
                "R12",
                "PHYSICAL",
                "SKIPPED",
                "rule.R12.skipped",
                summary_en="Skipped: no currency fields extracted.",
                summary_zh="未触发：无币种字段。",
                detail={"reason": "无币种字段"},
            )
        )
    elif r12_hits:
        findings.extend(r12_hits)
    else:
        findings.append(
            _mk_finding(
                "R12",
                "PHYSICAL",
                "PASS",
                "rule.R12.pass",
                summary_en="All currency codes follow ISO 4217 and are consistent within each document.",
                summary_zh="所有单据币种均符合 ISO 4217 标准且单内统一。",
                detail={"checked": r12_checked},
            )
        )

    # ── R13: Incoterms 2020 (11 terms) & HS Code Format (6-10 ASCII digits) [P1] ──
    r13_hits: list[RuleFindingRecord] = []
    r13_checked = 0
    for d in active_docs:
        if d.incoterms:
            r13_checked += 1
            code = extract_incoterm_code(d.incoterms)
            if code not in INCOTERMS_2020:
                r13_hits.append(
                    _mk_finding(
                        "R13",
                        "PHYSICAL",
                        "P1",
                        "rule.R13.invalid_incoterms_2020",
                        summary_en=f"{_doc_en(d.doc_type)} trade term '{d.incoterms}' is not a valid Incoterms 2020 rule.",
                        summary_zh=f"{_doc_zh(d.doc_type)}贸易术语“{d.incoterms}”不属于 Incoterms 2020 标准术语。",
                        detail={"doc_type": d.doc_type, "raw_incoterms": d.incoterms, "extracted_code": code},
                        correction_targets=[
                            _mk_target(
                                doc_type=d.doc_type,
                                field_path="incoterms",
                                field="incoterms",
                                label_en=f"{_doc_en(d.doc_type)} Incoterms",
                                label_zh=f"{_doc_zh(d.doc_type)}贸易术语",
                                value_type="code",
                                current_value=d.incoterms,
                                anchor=d.anchors.get("incoterms"),
                            )
                        ],
                        anchors=[d.anchors.get("incoterms")],
                        source_doc_types=[d.doc_type],
                        docs_used=[d],
                    )
                )
        for row_idx, it in enumerate(d.line_items):
            if it.hs_code:
                r13_checked += 1
                ok_hs, cleaned = normalize_hs_digits(it.hs_code)
                if not ok_hs:
                    r13_hits.append(
                        _mk_finding(
                            "R13",
                            "PHYSICAL",
                            "P1",
                            "rule.R13.invalid_hs_code",
                            summary_en=f"{_doc_en(d.doc_type)} line {it.line_no} HS code '{it.hs_code}' must contain 6 to 10 ASCII digits.",
                            summary_zh=f"{_doc_zh(d.doc_type)}第 {it.line_no} 行 HS 编码“{it.hs_code}”格式异常，应为 6 至 10 位数字。",
                            detail={"doc_type": d.doc_type, "line_no": it.line_no, "row_index": row_idx, "hs_code": it.hs_code, "cleaned": cleaned},
                            correction_targets=[
                                _mk_target(
                                    doc_type=d.doc_type,
                                    field_path=f"items[{row_idx}].hs_code",
                                    field="hs_code",
                                    row_index=row_idx,
                                    line_no=it.line_no,
                                    label_en=f"{_doc_en(d.doc_type)} Line {it.line_no} HS Code",
                                    label_zh=f"{_doc_zh(d.doc_type)}第 {it.line_no} 行 HS 编码",
                                    value_type="code",
                                    current_value=it.hs_code,
                                    anchor=it.anchors.get("hs_code") or it.anchors.get("row"),
                                )
                            ],
                            anchors=[it.anchors.get("hs_code") or it.anchors.get("row")],
                            source_doc_types=[d.doc_type],
                            docs_used=[d],
                        )
                    )
    if r13_checked == 0:
        findings.append(
            _mk_finding(
                "R13",
                "PHYSICAL",
                "SKIPPED",
                "rule.R13.skipped",
                summary_en="Skipped: no Incoterms or HS codes present.",
                summary_zh="未触发：无贸易术语与 HS 编码。",
                detail={"reason": "无贸易术语与HS编码"},
            )
        )
    elif r13_hits:
        findings.extend(r13_hits)
    else:
        findings.append(
            _mk_finding(
                "R13",
                "PHYSICAL",
                "PASS",
                "rule.R13.pass",
                summary_en="All Incoterms 2020 rules and HS codes are validly formatted.",
                summary_zh="所有贸易术语与 HS 编码格式均符合标准。",
                detail={"checked": r13_checked},
            )
        )

    # ── R14: Cross-Document Total Cartons / Package Unit Consistency ──
    c_docs = [d for d in (ci, pl, bl) if d is not None and d.stated_total_cartons is not None]
    if len(c_docs) < 2:
        findings.append(
            _mk_finding(
                "R14",
                "CROSS_DOC",
                "SKIPPED",
                "rule.R14.skipped",
                summary_en="Skipped: fewer than two documents specify total package counts.",
                summary_zh="未触发：不足 2 份单据包含总箱数/件数。",
                detail={"reason": "不足2份单据含件数"},
            )
        )
    else:
        vals_map: dict[str, str] = {}
        units_map: dict[str, str] = {}
        parsed_vals: list[Decimal] = []
        bad_c = False
        for d in c_docs:
            r = safe_decimal(d.stated_total_cartons)
            if r.invalid or r.value is None:
                bad_c = True
                vals_map[d.doc_type] = str(r.raw)
            else:
                parsed_vals.append(r.value)
                vals_map[d.doc_type] = str(r.value)
            units_map[d.doc_type] = normalize_package_unit(d.package_unit)
        num_mismatch = bad_c or len(set(parsed_vals)) > 1
        unit_mismatch = len(set(units_map.values())) > 1
        ancs = [d.anchors.get("stated_total_cartons") for d in c_docs]
        r14_targets = [
            _mk_target(
                doc_type=d.doc_type,
                field_path="stated_total_cartons",
                field="total_cartons",
                label_en=f"{_doc_en(d.doc_type)} Total Packages ({units_map[d.doc_type]})",
                label_zh=f"{_doc_zh(d.doc_type)}总箱数",
                value_type="integer",
                unit=units_map[d.doc_type],
                current_value=d.stated_total_cartons,
                anchor=d.anchors.get("stated_total_cartons"),
            )
            for d in c_docs
        ]
        if num_mismatch or unit_mismatch:
            en_list = ", ".join(f"{_doc_en(k)} shows {v} {units_map[k]}" for k, v in vals_map.items())
            zh_list = "，".join(f"{_doc_zh(k)}为 {v} {_UNIT_ZH.get(units_map[k], units_map[k])}" for k, v in vals_map.items())
            findings.append(
                _mk_finding(
                    "R14",
                    "CROSS_DOC",
                    "P0",
                    "rule.R14.cartons_mismatch",
                    summary_en=f"Total package counts or units do not match: {en_list}.",
                    summary_zh=f"各单据总箱数或包装单位不一致：{zh_list}，请确认实际件数。",
                    detail={
                        "values": vals_map,
                        "package_units": units_map,
                        "package_unit_mismatch": unit_mismatch,
                    },
                    correction_targets=r14_targets,
                    anchors=ancs,
                    source_doc_types=[d.doc_type for d in c_docs],
                    docs_used=c_docs,
                    fields_used=["stated_total_cartons"],
                )
            )
        else:
            val0 = next(iter(vals_map.values()))
            u0 = next(iter(units_map.values()))
            findings.append(
                _mk_finding(
                    "R14",
                    "CROSS_DOC",
                    "PASS",
                    "rule.R14.pass",
                    summary_en=f"Total package counts match across documents ({val0} {u0}).",
                    summary_zh=f"各单据总箱数一致（{val0} {_UNIT_ZH.get(u0, u0)}）。",
                    detail={"values": vals_map},
                    source_doc_types=[d.doc_type for d in c_docs],
                )
            )

    # ── R15: Cross-Document Total GW (±0.50 kg after kg/lbs conversion) ──
    gw_docs = [d for d in (ci, pl, bl) if d is not None and d.stated_total_gw is not None]
    if len(gw_docs) < 2:
        findings.append(
            _mk_finding(
                "R15",
                "CROSS_DOC",
                "SKIPPED",
                "rule.R15.skipped",
                summary_en="Skipped: fewer than two documents specify total gross weight.",
                summary_zh="未触发：不足 2 份单据包含总毛重。",
                detail={"reason": "不足2份单据含总毛重"},
            )
        )
    else:
        kg_map: dict[str, Decimal] = {}
        bad_gw = False
        for d in gw_docs:
            r = safe_decimal(d.stated_total_gw)
            if r.invalid or r.value is None:
                bad_gw = True
            else:
                kg_map[d.doc_type] = weight_to_kg(r.value, d.gw_unit)
        max_diff = (max(kg_map.values()) - min(kg_map.values())) if len(kg_map) >= 2 else Decimal("0")
        r15_targets = [
            _mk_target(
                doc_type=d.doc_type,
                field_path="stated_total_gw",
                field="total_gw",
                label_en=f"{_doc_en(d.doc_type)} Total Gross Weight ({d.gw_unit})",
                label_zh=f"{_doc_zh(d.doc_type)}总毛重（{_UNIT_ZH.get((d.gw_unit or 'kg').upper(), d.gw_unit)}）",
                value_type="decimal",
                unit=d.gw_unit,
                current_value=d.stated_total_gw,
                anchor=d.anchors.get("stated_total_gw"),
            )
            for d in gw_docs
        ]
        if bad_gw or max_diff > Decimal("0.50"):
            en_list = ", ".join(f"{_doc_en(k)} shows {_fmt_dec(v, 2)} kg" for k, v in kg_map.items())
            zh_list = "，".join(f"{_doc_zh(k)}为 {_fmt_dec(v, 2)} 千克" for k, v in kg_map.items())
            findings.append(
                _mk_finding(
                    "R15",
                    "CROSS_DOC",
                    "P0",
                    "rule.R15.cross_doc_gw_mismatch",
                    summary_en=f"Total gross weight differs by {_fmt_dec(max_diff, 2)} kg (tolerance 0.50 kg): {en_list}.",
                    summary_zh=f"各单据总毛重相差 {_fmt_dec(max_diff, 2)} 千克（容差 0.50 千克）：{zh_list}。",
                    detail={"gw_kg": {k: str(v.quantize(Decimal("0.0001"))) for k, v in kg_map.items()}, "max_diff_kg": str(max_diff.quantize(Decimal("0.0001")))},
                    correction_targets=r15_targets,
                    anchors=[d.anchors.get("stated_total_gw") for d in gw_docs],
                    source_doc_types=[d.doc_type for d in gw_docs],
                    docs_used=gw_docs,
                    fields_used=["stated_total_gw"],
                )
            )
        else:
            findings.append(
                _mk_finding(
                    "R15",
                    "CROSS_DOC",
                    "PASS",
                    "rule.R15.pass",
                    summary_en=f"Total gross weight matches across documents (max difference {_fmt_dec(max_diff, 2)} kg).",
                    summary_zh=f"各单据总毛重一致（最大偏差 {_fmt_dec(max_diff, 2)} 千克）。",
                    detail={"max_diff_kg": str(max_diff)},
                    source_doc_types=[d.doc_type for d in gw_docs],
                )
            )

    # ── R16: Cross-Document Total NW (±0.50 kg, skip docs omitting NW such as B/L) ──
    nw_docs = [d for d in (ci, pl, bl) if d is not None and d.stated_total_nw is not None]
    if len(nw_docs) < 2:
        findings.append(
            _mk_finding(
                "R16",
                "CROSS_DOC",
                "SKIPPED",
                "rule.R16.skipped",
                summary_en="Skipped: fewer than two documents specify total net weight.",
                summary_zh="未触发：含总净重的单据不足 2 份。",
                detail={"reason": "缺单据（含总净重单据不足2份）"},
            )
        )
    else:
        nw_map: dict[str, Decimal] = {}
        bad_nw = False
        for d in nw_docs:
            r = safe_decimal(d.stated_total_nw)
            if r.invalid or r.value is None:
                bad_nw = True
            else:
                nw_map[d.doc_type] = weight_to_kg(r.value, d.nw_unit)
        max_diff = (max(nw_map.values()) - min(nw_map.values())) if len(nw_map) >= 2 else Decimal("0")
        r16_targets = [
            _mk_target(
                doc_type=d.doc_type,
                field_path="stated_total_nw",
                field="total_nw",
                label_en=f"{_doc_en(d.doc_type)} Total Net Weight ({d.nw_unit})",
                label_zh=f"{_doc_zh(d.doc_type)}总净重（{_UNIT_ZH.get((d.nw_unit or 'kg').upper(), d.nw_unit)}）",
                value_type="decimal",
                unit=d.nw_unit,
                current_value=d.stated_total_nw,
                anchor=d.anchors.get("stated_total_nw"),
            )
            for d in nw_docs
        ]
        if bad_nw or max_diff > Decimal("0.50"):
            en_list = ", ".join(f"{_doc_en(k)} shows {_fmt_dec(v, 2)} kg" for k, v in nw_map.items())
            zh_list = "，".join(f"{_doc_zh(k)}为 {_fmt_dec(v, 2)} 千克" for k, v in nw_map.items())
            findings.append(
                _mk_finding(
                    "R16",
                    "CROSS_DOC",
                    "P0",
                    "rule.R16.cross_doc_nw_mismatch",
                    summary_en=f"Total net weight differs by {_fmt_dec(max_diff, 2)} kg (tolerance 0.50 kg): {en_list}.",
                    summary_zh=f"各单据总净重相差 {_fmt_dec(max_diff, 2)} 千克（容差 0.50 千克）：{zh_list}。",
                    detail={"nw_kg": {k: str(v) for k, v in nw_map.items()}, "max_diff_kg": str(max_diff)},
                    correction_targets=r16_targets,
                    anchors=[d.anchors.get("stated_total_nw") for d in nw_docs],
                    source_doc_types=[d.doc_type for d in nw_docs],
                    docs_used=nw_docs,
                    fields_used=["stated_total_nw"],
                )
            )
        else:
            findings.append(
                _mk_finding(
                    "R16",
                    "CROSS_DOC",
                    "PASS",
                    "rule.R16.pass",
                    summary_en=f"Total net weight matches across documents (max difference {_fmt_dec(max_diff, 2)} kg).",
                    summary_zh=f"各单据总净重一致（最大偏差 {_fmt_dec(max_diff, 2)} 千克）。",
                    detail={"max_diff_kg": str(max_diff)},
                    source_doc_types=[d.doc_type for d in nw_docs],
                )
            )

    # ── R17: Cross-Document Total CBM (±0.05 CBM, P1; targets total_cbm NEVER stated_grand_total) ──
    cbm_docs = [d for d in (ci, pl, bl) if d is not None and d.stated_total_cbm is not None]
    if len(cbm_docs) < 2:
        findings.append(
            _mk_finding(
                "R17",
                "CROSS_DOC",
                "SKIPPED",
                "rule.R17.skipped",
                summary_en="Skipped: fewer than two documents specify total volume (CBM).",
                summary_zh="未触发：不足 2 份单据包含总体积。",
                detail={"reason": "不足2份单据含体积"},
            )
        )
    else:
        cbm_map: dict[str, Decimal] = {}
        bad_cbm = False
        for d in cbm_docs:
            r = safe_decimal(d.stated_total_cbm)
            if r.invalid or r.value is None:
                bad_cbm = True
            else:
                cbm_map[d.doc_type] = r.value
        max_diff = (max(cbm_map.values()) - min(cbm_map.values())) if len(cbm_map) >= 2 else Decimal("0")
        r17_targets = [
            _mk_target(
                doc_type=d.doc_type,
                field_path="stated_total_cbm",
                field="total_cbm",
                label_en=f"{_doc_en(d.doc_type)} Total Volume (CBM)",
                label_zh=f"{_doc_zh(d.doc_type)}总体积（立方米）",
                value_type="decimal",
                unit="CBM",
                current_value=d.stated_total_cbm,
                anchor=d.anchors.get("stated_total_cbm"),
            )
            for d in cbm_docs
        ]
        if bad_cbm or max_diff > Decimal("0.05"):
            en_list = ", ".join(f"{_doc_en(k)} shows {_fmt_dec(v, 2)} CBM" for k, v in cbm_map.items())
            zh_list = "，".join(f"{_doc_zh(k)}为 {_fmt_dec(v, 2)} 立方米" for k, v in cbm_map.items())
            findings.append(
                _mk_finding(
                    "R17",
                    "CROSS_DOC",
                    "P1",
                    "rule.R17.cross_doc_cbm_mismatch",
                    summary_en=f"Total volume differs by {_fmt_dec(max_diff, 2)} CBM (tolerance 0.05 CBM): {en_list}.",
                    summary_zh=f"各单据总体积相差 {_fmt_dec(max_diff, 2)} 立方米（容差 0.05 立方米）：{zh_list}。",
                    detail={"cbm": {k: str(v) for k, v in cbm_map.items()}, "max_diff_cbm": str(max_diff)},
                    correction_targets=r17_targets,
                    anchors=[d.anchors.get("stated_total_cbm") for d in cbm_docs],
                    source_doc_types=[d.doc_type for d in cbm_docs],
                    docs_used=cbm_docs,
                    fields_used=["stated_total_cbm"],
                )
            )
        else:
            findings.append(
                _mk_finding(
                    "R17",
                    "CROSS_DOC",
                    "PASS",
                    "rule.R17.pass",
                    summary_en=f"Total volume (CBM) matches across documents (max difference {_fmt_dec(max_diff, 2)} CBM).",
                    summary_zh=f"各单据总体积一致（最大偏差 {_fmt_dec(max_diff, 2)} 立方米）。",
                    detail={"max_diff_cbm": str(max_diff)},
                    source_doc_types=[d.doc_type for d in cbm_docs],
                )
            )

    # ── R18: POL & POD Normalization & Cross-Doc Match ──
    pol_docs = [d for d in active_docs if d.pol]
    pod_docs = [d for d in active_docs if d.pod]
    if len(pol_docs) < 2 and len(pod_docs) < 2:
        findings.append(
            _mk_finding(
                "R18",
                "CROSS_DOC",
                "SKIPPED",
                "rule.R18.skipped",
                summary_en="Skipped: fewer than two documents specify loading or discharge ports.",
                summary_zh="未触发：不足 2 份单据包含起运港或目的港。",
                detail={"reason": "不足2份单据含港口"},
            )
        )
    else:
        r18_hits: list[RuleFindingRecord] = []
        if len(pol_docs) >= 2:
            pol_norm = {d.doc_type: normalize_port(d.pol) for d in pol_docs}
            if len(set(pol_norm.values())) > 1:
                en_l = ", ".join(f"{_doc_en(d.doc_type)}: {d.pol}" for d in pol_docs)
                zh_l = "，".join(f"{_doc_zh(d.doc_type)}为 {d.pol}" for d in pol_docs)
                r18_hits.append(
                    _mk_finding(
                        "R18",
                        "CROSS_DOC",
                        "P0",
                        "rule.R18.pol_mismatch",
                        summary_en=f"Port of loading does not match across documents ({en_l}).",
                        summary_zh=f"各单据起运港不一致：{zh_l}。",
                        detail={"port_field": "POL", "raw": {d.doc_type: d.pol for d in pol_docs}, "normalized": pol_norm},
                        correction_targets=[
                            _mk_target(
                                doc_type=d.doc_type,
                                field_path="pol",
                                field="pol",
                                label_en=f"{_doc_en(d.doc_type)} Port of Loading",
                                label_zh=f"{_doc_zh(d.doc_type)}起运港",
                                value_type="text",
                                current_value=d.pol,
                                anchor=d.anchors.get("pol"),
                            )
                            for d in pol_docs
                        ],
                        anchors=[d.anchors.get("pol") for d in pol_docs],
                        source_doc_types=[d.doc_type for d in pol_docs],
                        docs_used=pol_docs,
                        fields_used=["pol"],
                    )
                )
        if len(pod_docs) >= 2:
            pod_norm = {d.doc_type: normalize_port(d.pod) for d in pod_docs}
            if len(set(pod_norm.values())) > 1:
                en_l = ", ".join(f"{_doc_en(d.doc_type)}: {d.pod}" for d in pod_docs)
                zh_l = "，".join(f"{_doc_zh(d.doc_type)}为 {d.pod}" for d in pod_docs)
                r18_hits.append(
                    _mk_finding(
                        "R18",
                        "CROSS_DOC",
                        "P0",
                        "rule.R18.pod_mismatch",
                        summary_en=f"Port of discharge does not match across documents ({en_l}).",
                        summary_zh=f"各单据目的港不一致：{zh_l}。",
                        detail={"port_field": "POD", "raw": {d.doc_type: d.pod for d in pod_docs}, "normalized": pod_norm},
                        correction_targets=[
                            _mk_target(
                                doc_type=d.doc_type,
                                field_path="pod",
                                field="pod",
                                label_en=f"{_doc_en(d.doc_type)} Port of Discharge",
                                label_zh=f"{_doc_zh(d.doc_type)}目的港",
                                value_type="text",
                                current_value=d.pod,
                                anchor=d.anchors.get("pod"),
                            )
                            for d in pod_docs
                        ],
                        anchors=[d.anchors.get("pod") for d in pod_docs],
                        source_doc_types=[d.doc_type for d in pod_docs],
                        docs_used=pod_docs,
                        fields_used=["pod"],
                    )
                )
        if r18_hits:
            findings.extend(r18_hits)
        else:
            findings.append(
                _mk_finding(
                    "R18",
                    "CROSS_DOC",
                    "PASS",
                    "rule.R18.pass",
                    summary_en="Ports of loading and discharge match across documents.",
                    summary_zh="各单据起运港与目的港一致。",
                    detail={"pol": normalize_port(pol_docs[0].pol) if pol_docs else None, "pod": normalize_port(pod_docs[0].pod) if pod_docs else None},
                )
            )

    # ── R19: Goods Description Consistency (UCP 600 Art. 14(e) + model code checks) [P1] ──
    if not ci or not ci.line_items or (not pl and not (bl and bl.goods_summary)):
        findings.append(
            _mk_finding(
                "R19",
                "CROSS_DOC",
                "SKIPPED",
                "rule.R19.skipped",
                summary_en="Skipped: insufficient goods descriptions for cross-document comparison.",
                summary_zh="未触发：缺少可用于比对的货描信息。",
                detail={"reason": "缺货描数据"},
            )
        )
    else:
        r19_hits: list[RuleFindingRecord] = []
        if pl and pl.line_items:
            if len(ci.line_items) != len(pl.line_items):
                r19_hits.append(
                    _mk_finding(
                        "R19",
                        "CROSS_DOC",
                        "P1",
                        "rule.R19.line_count_mismatch",
                        summary_en=f"Invoice lists {len(ci.line_items)} product line(s), while Packing List lists {len(pl.line_items)}.",
                        summary_zh=f"商业发票列明 {len(ci.line_items)} 行货品，装箱单列明 {len(pl.line_items)} 行，行数不一致。",
                        detail={"ci_line_count": len(ci.line_items), "pl_line_count": len(pl.line_items)},
                        source_doc_types=["CI", "PL"],
                        docs_used=[ci, pl],
                    )
                )
            for i in range(min(len(ci.line_items), len(pl.line_items))):
                c_it = ci.line_items[i]
                p_it = pl.line_items[i]
                c_desc = c_it.description or ""
                p_desc = p_it.description or ""
                ck = extract_goods_keywords(c_desc)
                pk = extract_goods_keywords(p_desc)
                c_models = extract_model_codes(c_desc)
                p_models = extract_model_codes(p_desc)
                keyword_conflict = bool(ck and pk and not (ck & pk))
                model_conflict = bool(c_models and p_models and c_models != p_models)
                if keyword_conflict or model_conflict:
                    r19_hits.append(
                        _mk_finding(
                            "R19",
                            "CROSS_DOC",
                            "P1",
                            "rule.R19.ci_pl_description_mismatch",
                            summary_en=f"Line {i + 1} product description differs between Invoice ('{c_desc}') and Packing List ('{p_desc}').",
                            summary_zh=f"第 {i + 1} 行货品描述不一致：商业发票为“{c_desc}”，装箱单为“{p_desc}”。",
                            detail={
                                "line_no": i + 1,
                                "row_index": i,
                                "ci_description": c_desc,
                                "pl_description": p_desc,
                                "model_mismatch": model_conflict,
                            },
                            correction_targets=[
                                _mk_target(
                                    doc_type="CI",
                                    field_path=f"items[{i}].description",
                                    field="description",
                                    row_index=i,
                                    line_no=c_it.line_no,
                                    label_en=f"Invoice Line {c_it.line_no} Description",
                                    label_zh=f"发票第 {c_it.line_no} 行品名",
                                    value_type="text",
                                    current_value=c_desc,
                                    anchor=c_it.anchors.get("description") or c_it.anchors.get("row"),
                                ),
                                _mk_target(
                                    doc_type="PL",
                                    field_path=f"items[{i}].description",
                                    field="description",
                                    row_index=i,
                                    line_no=p_it.line_no,
                                    label_en=f"Packing List Line {p_it.line_no} Description",
                                    label_zh=f"装箱单第 {p_it.line_no} 行品名",
                                    value_type="text",
                                    current_value=p_desc,
                                    anchor=p_it.anchors.get("description") or p_it.anchors.get("row"),
                                ),
                            ],
                            anchors=[c_it.anchors.get("description") or c_it.anchors.get("row"), p_it.anchors.get("description") or p_it.anchors.get("row")],
                            source_doc_types=["CI", "PL"],
                            docs_used=[ci, pl],
                        )
                    )
        if bl and bl.goods_summary:
            ci_all_kw: set[str] = set()
            for it in ci.line_items:
                ci_all_kw |= extract_goods_keywords(it.description)
            bl_kw = extract_goods_keywords(bl.goods_summary)
            # UCP 600 Art. 14(e): General description on B/L is valid if at least one substantive stem overlaps
            if ci_all_kw and bl_kw and not (ci_all_kw & bl_kw):
                r19_hits.append(
                    _mk_finding(
                        "R19",
                        "CROSS_DOC",
                        "P1",
                        "rule.R19.bl_description_contradiction",
                        summary_en=f"Draft B/L goods description ('{bl.goods_summary}') appears inconsistent with Invoice line items.",
                        summary_zh=f"提单草稿货描（“{bl.goods_summary}”）与商业发票货品品名存在明显出入，请核对。",
                        detail={"bl_goods_summary": bl.goods_summary, "ci_keywords": sorted(ci_all_kw)[:10], "bl_keywords": sorted(bl_kw)[:10]},
                        anchors=[bl.anchors.get("goods_summary")],
                        source_doc_types=["CI", "BL"],
                        docs_used=[ci, bl],
                    )
                )
        if r19_hits:
            findings.extend(r19_hits)
        else:
            findings.append(
                _mk_finding(
                    "R19",
                    "CROSS_DOC",
                    "PASS",
                    "rule.R19.pass",
                    summary_en="Goods descriptions are consistent across documents.",
                    summary_zh="各单据货品描述一致，无矛盾项。",
                    source_doc_types=["CI", "PL"],
                )
            )

    # ── R20: Incoterms Cross-Doc Consistency & Freight Terms Matrix ──
    inc_docs = [d for d in active_docs if d.incoterms]
    fr_docs = [d for d in active_docs if d.freight_terms]
    if len(inc_docs) < 2 and not (inc_docs and fr_docs):
        findings.append(
            _mk_finding(
                "R20",
                "CROSS_DOC",
                "SKIPPED",
                "rule.R20.skipped",
                summary_en="Skipped: fewer than two documents specify Incoterms or freight terms.",
                summary_zh="未触发：不足 2 份单据包含贸易或运费条款。",
                detail={"reason": "不足2份单据含贸易或运费条款"},
            )
        )
    else:
        r20_hits: list[RuleFindingRecord] = []
        codes = {d.doc_type: extract_incoterm_code(d.incoterms) for d in inc_docs}
        if len(inc_docs) >= 2 and len(set(codes.values())) > 1:
            en_l = ", ".join(f"{_doc_en(d.doc_type)}: {d.incoterms}" for d in inc_docs)
            zh_l = "，".join(f"{_doc_zh(d.doc_type)}为 {d.incoterms}" for d in inc_docs)
            r20_hits.append(
                _mk_finding(
                    "R20",
                    "CROSS_DOC",
                    "P0",
                    "rule.R20.incoterms_mismatch",
                    summary_en=f"Trade terms (Incoterms) do not match across documents ({en_l}).",
                    summary_zh=f"各单据贸易术语不一致：{zh_l}。",
                    detail={"incoterms": {d.doc_type: d.incoterms for d in inc_docs}, "codes": codes},
                    correction_targets=[
                        _mk_target(
                            doc_type=d.doc_type,
                            field_path="incoterms",
                            field="incoterms",
                            label_en=f"{_doc_en(d.doc_type)} Incoterms",
                            label_zh=f"{_doc_zh(d.doc_type)}贸易术语",
                            value_type="code",
                            current_value=d.incoterms,
                            anchor=d.anchors.get("incoterms"),
                        )
                        for d in inc_docs
                    ],
                    anchors=[d.anchors.get("incoterms") for d in inc_docs],
                    source_doc_types=[d.doc_type for d in inc_docs],
                    docs_used=inc_docs,
                    fields_used=["incoterms"],
                )
            )
        ref_code = codes.get("CI") or (next(iter(codes.values())) if codes else None)
        for fd in fr_docs:
            ft = (fd.freight_terms or "").upper()
            doc_code = extract_incoterm_code(fd.incoterms) or ref_code
            if doc_code in INCOTERMS_COLLECT_EXPECTED and "PREPAID" in ft:
                r20_hits.append(
                    _mk_finding(
                        "R20",
                        "CROSS_DOC",
                        "P0",
                        "rule.R20.freight_terms_conflict",
                        summary_en=f"{doc_code} conflicts with '{fd.freight_terms}' on {_doc_en(fd.doc_type)} (expected Freight Collect).",
                        summary_zh=f"{_doc_zh(fd.doc_type)}上的运费条款“{fd.freight_terms}”与贸易术语 {doc_code} 冲突（通常应为运费到付 FREIGHT COLLECT）。",
                        detail={"doc_type": fd.doc_type, "incoterm": doc_code, "freight_terms": fd.freight_terms},
                        anchors=[fd.anchors.get("freight_terms") or fd.anchors.get("incoterms")],
                        source_doc_types=[fd.doc_type],
                        docs_used=[fd],
                    )
                )
            elif doc_code in INCOTERMS_PREPAID_EXPECTED and "COLLECT" in ft:
                r20_hits.append(
                    _mk_finding(
                        "R20",
                        "CROSS_DOC",
                        "P0",
                        "rule.R20.freight_terms_conflict",
                        summary_en=f"{doc_code} conflicts with '{fd.freight_terms}' on {_doc_en(fd.doc_type)} (expected Freight Prepaid).",
                        summary_zh=f"{_doc_zh(fd.doc_type)}上的运费条款“{fd.freight_terms}”与贸易术语 {doc_code} 冲突（通常应为运费预付 FREIGHT PREPAID）。",
                        detail={"doc_type": fd.doc_type, "incoterm": doc_code, "freight_terms": fd.freight_terms},
                        anchors=[fd.anchors.get("freight_terms") or fd.anchors.get("incoterms")],
                        source_doc_types=[fd.doc_type],
                        docs_used=[fd],
                    )
                )
        if r20_hits:
            findings.extend(r20_hits)
        else:
            findings.append(
                _mk_finding(
                    "R20",
                    "CROSS_DOC",
                    "PASS",
                    "rule.R20.pass",
                    summary_en="Incoterms and freight terms are consistent across documents.",
                    summary_zh="各单据贸易术语与运费条款匹配一致。",
                    detail={"codes": codes},
                )
            )

    # ── R21: Cross-Doc Currency CI vs LC / PO ──
    ref_curr_docs = [d for d in (lc, po) if d is not None and d.currency]
    if not ci or not ci.currency or not ref_curr_docs:
        findings.append(
            _mk_finding(
                "R21",
                "CROSS_DOC",
                "SKIPPED",
                "rule.R21.skipped",
                summary_en="Skipped: no L/C or PO currency to compare against Invoice.",
                summary_zh="未触发：未上传信用证或采购订单币种。",
                detail={"reason": "缺单据（未上传L/C或PO）"},
            )
        )
    else:
        ci_c = ci.currency.strip().upper()
        r21_hits: list[RuleFindingRecord] = []
        for rd in ref_curr_docs:
            rc = (rd.currency or "").strip().upper()
            if ci_c != rc:
                r21_hits.append(
                    _mk_finding(
                        "R21",
                        "CROSS_DOC",
                        "P0",
                        "rule.R21.cross_doc_currency_mismatch",
                        summary_en=f"Invoice currency ({ci_c}) does not match {_doc_en(rd.doc_type)} currency ({rc}).",
                        summary_zh=f"商业发票币种（{ci_c}）与{_doc_zh(rd.doc_type)}币种（{rc}）不一致。",
                        detail={"ci_currency": ci_c, "ref_doc": rd.doc_type, "ref_currency": rc},
                        correction_targets=[
                            _mk_target(
                                doc_type="CI",
                                field_path="currency",
                                field="currency",
                                label_en="Invoice Currency",
                                label_zh="商业发票币种",
                                value_type="currency",
                                current_value=ci.currency,
                                anchor=ci.anchors.get("currency"),
                            )
                        ],
                        anchors=[ci.anchors.get("currency"), rd.anchors.get("currency")],
                        source_doc_types=["CI", rd.doc_type],
                        docs_used=[ci, rd],
                    )
                )
        if r21_hits:
            findings.extend(r21_hits)
        else:
            findings.append(
                _mk_finding(
                    "R21",
                    "CROSS_DOC",
                    "PASS",
                    "rule.R21.pass",
                    summary_en=f"Currency ({ci_c}) matches across Invoice and reference credit/order.",
                    summary_zh=f"商业发票与关联单据币种一致（{ci_c}）。",
                    detail={"currency": ci_c},
                    source_doc_types=["CI"] + [d.doc_type for d in ref_curr_docs],
                )
            )

    # ── R22: Shipping Marks & Invoice Number Cross-Ref [P1] ──
    mark_docs = [d for d in (ci, pl, bl) if d is not None and d.shipping_marks]
    inv_docs = [d for d in (ci, pl, bl) if d is not None and d.invoice_no]
    if len(mark_docs) < 2 and len(inv_docs) < 2:
        findings.append(
            _mk_finding(
                "R22",
                "CROSS_DOC",
                "SKIPPED",
                "rule.R22.skipped",
                summary_en="Skipped: fewer than two documents specify shipping marks or invoice numbers.",
                summary_zh="未触发：不足 2 份单据包含唛头或发票号引用。",
                detail={"reason": "无跨单麦头或发票号引用"},
            )
        )
    else:
        r22_hits: list[RuleFindingRecord] = []
        if len(mark_docs) >= 2:
            m_map = {d.doc_type: normalize_shipping_marks(d.shipping_marks) for d in mark_docs}
            if len(set(m_map.values())) > 1:
                en_l = ", ".join(f"{_doc_en(d.doc_type)}: {d.shipping_marks}" for d in mark_docs)
                zh_l = "，".join(f"{_doc_zh(d.doc_type)}为“{d.shipping_marks}”" for d in mark_docs)
                r22_hits.append(
                    _mk_finding(
                        "R22",
                        "CROSS_DOC",
                        "P1",
                        "rule.R22.shipping_marks_mismatch",
                        summary_en=f"Shipping marks differ across documents ({en_l}).",
                        summary_zh=f"各单据唛头不一致：{zh_l}。",
                        detail={"marks": {d.doc_type: d.shipping_marks for d in mark_docs}},
                        correction_targets=[
                            _mk_target(
                                doc_type=d.doc_type,
                                field_path="shipping_marks",
                                field="shipping_marks",
                                label_en=f"{_doc_en(d.doc_type)} Shipping Marks",
                                label_zh=f"{_doc_zh(d.doc_type)}唛头",
                                value_type="text",
                                current_value=d.shipping_marks,
                                anchor=d.anchors.get("shipping_marks"),
                            )
                            for d in mark_docs
                        ],
                        anchors=[d.anchors.get("shipping_marks") for d in mark_docs],
                        source_doc_types=[d.doc_type for d in mark_docs],
                        docs_used=mark_docs,
                    )
                )
        if len(inv_docs) >= 2:
            i_map = {d.doc_type: " ".join((d.invoice_no or "").strip().upper().split()) for d in inv_docs}
            if len(set(i_map.values())) > 1:
                en_l = ", ".join(f"{_doc_en(d.doc_type)}: {d.invoice_no}" for d in inv_docs)
                zh_l = "，".join(f"{_doc_zh(d.doc_type)}为“{d.invoice_no}”" for d in inv_docs)
                r22_hits.append(
                    _mk_finding(
                        "R22",
                        "CROSS_DOC",
                        "P1",
                        "rule.R22.invoice_ref_mismatch",
                        summary_en=f"Invoice numbers do not match across documents ({en_l}).",
                        summary_zh=f"各单据引用的发票号不一致：{zh_l}。",
                        detail={"invoice_refs": {d.doc_type: d.invoice_no for d in inv_docs}},
                        correction_targets=[
                            _mk_target(
                                doc_type=d.doc_type,
                                field_path="invoice_no",
                                field="invoice_no",
                                label_en=f"{_doc_en(d.doc_type)} Invoice Number",
                                label_zh=f"{_doc_zh(d.doc_type)}发票号",
                                value_type="text",
                                current_value=d.invoice_no,
                                anchor=d.anchors.get("invoice_no"),
                            )
                            for d in inv_docs
                        ],
                        anchors=[d.anchors.get("invoice_no") for d in inv_docs],
                        source_doc_types=[d.doc_type for d in inv_docs],
                        docs_used=inv_docs,
                    )
                )
        if r22_hits:
            findings.extend(r22_hits)
        else:
            findings.append(
                _mk_finding(
                    "R22",
                    "CROSS_DOC",
                    "PASS",
                    "rule.R22.pass",
                    summary_en="Shipping marks and invoice references match across documents.",
                    summary_zh="各单据唛头与发票号交叉引用一致。",
                )
            )

    # ── Helper for R23/R24/R25 Dual-Layer Unicode Entity Diff ──
    def _eval_party_rule(
        rule_id: str,
        field_name: str,
        party_role: str,
        title_prefix: str,
        expand_same_as: bool = False,
    ) -> None:
        p_en = _PARTY_EN.get(party_role, party_role)
        p_zh = _PARTY_ZH.get(party_role, party_role)
        p_docs: list[tuple[TradeDocumentPayload, str]] = []
        for d in active_docs:
            val = getattr(d, field_name)
            if not val or not str(val).strip():
                continue
            resolved_val = str(val)
            if expand_same_as and is_same_as_consignee(resolved_val):
                # Prefer same document's consignee locally before any peer fallback
                cons = d.consignee or (ci.consignee if ci else None) or (bl.consignee if bl else None)
                if cons:
                    resolved_val = cons
            p_docs.append((d, resolved_val))

        baselines: list[MasterPartyBaseline] = [
            m for m in cfg.master_parties if m.party_role == party_role
        ]

        if len(p_docs) < 2 and not (p_docs and baselines):
            findings.append(
                _mk_finding(
                    rule_id,
                    "ENTITY_DIFF",
                    "SKIPPED",
                    f"rule.{rule_id}.skipped",
                    summary_en=f"Skipped: fewer than two documents specify {p_en.lower()}.",
                    summary_zh=f"未触发：不足 2 份单据包含{p_zh}信息。",
                    detail={"reason": f"不足2份单据含{party_role}"},
                )
            )
            return

        party_hits: list[RuleFindingRecord] = []
        saw_wrap_only = False
        wrap_detail: dict[str, Any] = {}

        if len(p_docs) >= 2:
            base_doc, base_val = p_docs[0]
            for other_doc, other_val in p_docs[1:]:
                diff_res = dual_layer_entity_diff(base_val, other_val)
                if diff_res["diff_kind"] == "SUBSTANTIVE_DRIFT":
                    segs = diff_res["diff_segments"]
                    prose_en = _fmt_diff_prose(segs, "en")
                    prose_zh = _fmt_diff_prose(segs, "zh")
                    party_hits.append(
                        _mk_finding(
                            rule_id,
                            "ENTITY_DIFF",
                            "P0",
                            f"rule.{rule_id}.{title_prefix}_drift",
                            summary_en=f"{p_en} details differ between {_doc_en(base_doc.doc_type)} and {_doc_en(other_doc.doc_type)} ({prose_en}).",
                            summary_zh=f"{_doc_zh(base_doc.doc_type)}与{_doc_zh(other_doc.doc_type)}上的{p_zh}信息不一致（{prose_zh}）。",
                            detail={
                                "diff_kind": "SUBSTANTIVE_DRIFT",
                                "left_doc": base_doc.doc_type,
                                "right_doc": other_doc.doc_type,
                                "values": {base_doc.doc_type: base_val, other_doc.doc_type: other_val},
                                "diff_segments": segs,
                            },
                            correction_targets=[
                                _mk_target(
                                    doc_type=base_doc.doc_type,
                                    field_path=field_name,
                                    field=field_name,
                                    label_en=f"{_doc_en(base_doc.doc_type)} {p_en}",
                                    label_zh=f"{_doc_zh(base_doc.doc_type)}{p_zh}",
                                    value_type="text",
                                    current_value=getattr(base_doc, field_name),
                                    anchor=base_doc.anchors.get(field_name),
                                ),
                                _mk_target(
                                    doc_type=other_doc.doc_type,
                                    field_path=field_name,
                                    field=field_name,
                                    label_en=f"{_doc_en(other_doc.doc_type)} {p_en}",
                                    label_zh=f"{_doc_zh(other_doc.doc_type)}{p_zh}",
                                    value_type="text",
                                    current_value=getattr(other_doc, field_name),
                                    anchor=other_doc.anchors.get(field_name),
                                ),
                            ],
                            anchors=[base_doc.anchors.get(field_name), other_doc.anchors.get(field_name)],
                            source_doc_types=[base_doc.doc_type, other_doc.doc_type],
                            docs_used=[base_doc, other_doc],
                            fields_used=[field_name],
                        )
                    )
                elif diff_res["diff_kind"] == "LINE_WRAP_ONLY":
                    saw_wrap_only = True
                    wrap_detail = {
                        "diff_kind": "LINE_WRAP_ONLY",
                        "values": {base_doc.doc_type: base_val, other_doc.doc_type: other_val},
                        "diff_segments": diff_res["diff_segments"],
                    }

        # Check bound master_parties baseline even if all uploaded docs match each other
        if baselines and p_docs:
            for mp in baselines:
                canonical_full = f"{mp.canonical_name}, {mp.canonical_address}".strip(", ")
                for d, val in p_docs:
                    diff_res = dual_layer_entity_diff(canonical_full, val)
                    if diff_res["diff_kind"] == "SUBSTANTIVE_DRIFT":
                        segs = diff_res["diff_segments"]
                        prose_en = _fmt_diff_prose(segs, "en")
                        prose_zh = _fmt_diff_prose(segs, "zh")
                        party_hits.append(
                            _mk_finding(
                                rule_id,
                                "ENTITY_DIFF",
                                "P0",
                                f"rule.{rule_id}.master_baseline_drift",
                                summary_en=f"{p_en} on {_doc_en(d.doc_type)} differs from your saved reference record ({prose_en}).",
                                summary_zh=f"{_doc_zh(d.doc_type)}上的{p_zh}信息与已保存的标准企业资料不一致（{prose_zh}）。",
                                detail={
                                    "diff_kind": "SUBSTANTIVE_DRIFT",
                                    "baseline_source": "MASTER_PARTY",
                                    "master_party_id": mp.id,
                                    "values": {"MASTER_PARTY": canonical_full, d.doc_type: val},
                                    "diff_segments": segs,
                                },
                                correction_targets=[
                                    _mk_target(
                                        doc_type=d.doc_type,
                                        field_path=field_name,
                                        field=field_name,
                                        label_en=f"{_doc_en(d.doc_type)} {p_en}",
                                        label_zh=f"{_doc_zh(d.doc_type)}{p_zh}",
                                        value_type="text",
                                        current_value=getattr(d, field_name),
                                        anchor=d.anchors.get(field_name),
                                    )
                                ],
                                anchors=[d.anchors.get(field_name)],
                                source_doc_types=[d.doc_type],
                                docs_used=[d],
                                fields_used=[field_name],
                            )
                        )
                        break

        if party_hits:
            findings.extend(party_hits)
        elif saw_wrap_only:
            findings.append(
                _mk_finding(
                    rule_id,
                    "ENTITY_DIFF",
                    "INFO",
                    f"rule.{rule_id}.line_wrap_only",
                    summary_en=f"{p_en} differs only in line breaks or spacing between documents (no substantive drift).",
                    summary_zh=f"{p_zh}信息仅存在换行或空格差异，无实质内容不一致。",
                    detail=wrap_detail,
                    anchors=[d.anchors.get(field_name) for d, _ in p_docs],
                    source_doc_types=[d.doc_type for d, _ in p_docs],
                )
            )
        else:
            findings.append(
                _mk_finding(
                    rule_id,
                    "ENTITY_DIFF",
                    "PASS",
                    f"rule.{rule_id}.pass",
                    summary_en=f"{p_en} details match across documents.",
                    summary_zh=f"各单据{p_zh}抬头与地址完全一致。",
                    source_doc_types=[d.doc_type for d, _ in p_docs],
                )
            )

    _eval_party_rule("R23", "shipper", "SHIPPER", "shipper")
    _eval_party_rule("R24", "consignee", "CONSIGNEE", "consignee")
    _eval_party_rule("R25", "notify_party", "NOTIFY", "notify", expand_same_as=True)

    # ── R26: L/C No. Strict Character-by-Character Match (0/O, 1/I) ──
    lc_no_docs = [d for d in active_docs if d.lc_no and d.lc_no.strip().upper() not in ("N/A", "NONE", "-")]
    if len(lc_no_docs) < 2:
        findings.append(
            _mk_finding(
                "R26",
                "ENTITY_DIFF",
                "SKIPPED",
                "rule.R26.skipped",
                summary_en="Skipped: fewer than two documents contain an L/C number.",
                summary_zh="未触发：未上传信用证或不足 2 份单据包含信用证号。",
                detail={"reason": "缺单据（未上传L/C或不足2份单据含信用证号）"},
            )
        )
    else:
        base_d = lc if (lc and lc in lc_no_docs) else lc_no_docs[0]
        r26_hits: list[RuleFindingRecord] = []
        for other in lc_no_docs:
            if other is base_d:
                continue
            cdiffs = strict_char_diff(base_d.lc_no or "", other.lc_no or "")
            if cdiffs:
                r26_hits.append(
                    _mk_finding(
                        "R26",
                        "ENTITY_DIFF",
                        "P0",
                        "rule.R26.lc_no_char_mismatch",
                        summary_en=f"L/C number does not match character-for-character: {_doc_en(base_d.doc_type)} shows '{base_d.lc_no}', while {_doc_en(other.doc_type)} shows '{other.lc_no}'.",
                        summary_zh=f"信用证号逐字符比对不一致：{_doc_zh(base_d.doc_type)}为“{base_d.lc_no}”，{_doc_zh(other.doc_type)}为“{other.lc_no}”。",
                        detail={
                            "values": {base_d.doc_type: base_d.lc_no, other.doc_type: other.lc_no},
                            "char_diffs": cdiffs,
                        },
                        correction_targets=[
                            _mk_target(
                                doc_type=other.doc_type,
                                field_path="lc_no",
                                field="lc_no",
                                label_en=f"{_doc_en(other.doc_type)} L/C Number",
                                label_zh=f"{_doc_zh(other.doc_type)}信用证号",
                                value_type="code",
                                current_value=other.lc_no,
                                anchor=other.anchors.get("lc_no"),
                            )
                        ],
                        anchors=[base_d.anchors.get("lc_no"), other.anchors.get("lc_no")],
                        source_doc_types=[base_d.doc_type, other.doc_type],
                        docs_used=[base_d, other],
                        fields_used=["lc_no"],
                    )
                )
        if r26_hits:
            findings.extend(r26_hits)
        else:
            findings.append(
                _mk_finding(
                    "R26",
                    "ENTITY_DIFF",
                    "PASS",
                    "rule.R26.pass",
                    summary_en=f"L/C number ({base_d.lc_no}) matches character-for-character across documents.",
                    summary_zh=f"各单据信用证号（{base_d.lc_no}）逐字符完全一致。",
                    detail={"lc_no": base_d.lc_no},
                )
            )

    # ── Parse all dates with ambiguity tracking (P1-13) ──
    ci_inv_date = _parse_date_track(ci, "invoice_date", ci.invoice_date) if ci else None
    pl_pack_date = _parse_date_track(pl, "packing_date", pl.packing_date) if pl else None
    bl_ob_date = _parse_date_track(bl, "on_board_date", bl.on_board_date) if bl else None
    bl_issue_date = _parse_date_track(bl, "issue_date", bl.issue_date) if bl else None
    lc_latest_date = _parse_date_track(lc, "latest_shipment_date", lc.latest_shipment_date) if lc else None
    lc_expiry_date = _parse_date_track(lc, "expiry_date", lc.expiry_date) if lc else None

    # ── R27: Invoice Date > On-Board Date (UCP 600 P1 Waivable Warning — NEVER P0) ──
    r27_amb = ("CI", "invoice_date") in ambiguous_fields or ("BL", "on_board_date") in ambiguous_fields
    if ci_inv_date is None or bl_ob_date is None:
        findings.append(
            _mk_finding(
                "R27",
                "DATE_LOGIC",
                "SKIPPED",
                "rule.R27.skipped",
                summary_en=(
                    "Skipped: ambiguous date format must be confirmed before comparing invoice date and on-board date."
                    if r27_amb
                    else "Skipped: missing Invoice date or B/L on-board date."
                ),
                summary_zh=(
                    "待确认：发票日期或装船日期格式存在歧义，请先确认日期后再核对。"
                    if r27_amb
                    else "未触发：缺少商业发票日期或提单装船日期。"
                ),
                detail={"reason": "缺CI发票日或B/L装船日", "ambiguous_date": r27_amb},
                requires_human_review=r27_amb,
            )
        )
    elif ci_inv_date > bl_ob_date:
        delta_days = (ci_inv_date - bl_ob_date).days
        findings.append(
            _mk_finding(
                "R27",
                "DATE_LOGIC",
                "P1",
                "rule.R27.invoice_after_onboard",
                waivable=True,
                summary_en=f"Invoice date ({ci_inv_date.isoformat()}) is {delta_days} day(s) after B/L on-board date ({bl_ob_date.isoformat()}). Confirm applicable presentation requirements.",
                summary_zh=f"商业发票日期（{ci_inv_date.isoformat()}）比提单装船日（{bl_ob_date.isoformat()}）晚 {delta_days} 天，请核对信用证及交单要求。",
                detail={
                    "invoice_date": ci_inv_date.isoformat(),
                    "on_board_date": bl_ob_date.isoformat(),
                    "delta_days": delta_days,
                    "ucp600_note": "UCP 600 allows invoice date after shipment date if <= presentation/expiry date; verify manually.",
                },
                correction_targets=[
                    _mk_target(
                        doc_type="CI",
                        field_path="invoice_date",
                        field="invoice_date",
                        label_en="Invoice Date",
                        label_zh="商业发票日期",
                        value_type="date",
                        current_value=ci.invoice_date if ci else None,
                        anchor=ci.anchors.get("invoice_date") if ci else None,
                    ),
                    _mk_target(
                        doc_type="BL",
                        field_path="on_board_date",
                        field="on_board_date",
                        label_en="B/L On-Board Date",
                        label_zh="提单装船日期",
                        value_type="date",
                        current_value=bl.on_board_date if bl else None,
                        anchor=bl.anchors.get("on_board_date") if bl else None,
                    ),
                ],
                anchors=[ci.anchors.get("invoice_date") if ci else None, bl.anchors.get("on_board_date") if bl else None],
                source_doc_types=["CI", "BL"],
                docs_used=[x for x in (ci, bl) if x is not None],
            )
        )
    else:
        findings.append(
            _mk_finding(
                "R27",
                "DATE_LOGIC",
                "PASS",
                "rule.R27.pass",
                summary_en=f"Invoice date ({ci_inv_date.isoformat()}) is on or before B/L on-board date ({bl_ob_date.isoformat()}).",
                summary_zh=f"商业发票日期（{ci_inv_date.isoformat()}）不晚于提单装船日（{bl_ob_date.isoformat()}）。",
                detail={"invoice_date": ci_inv_date.isoformat(), "on_board_date": bl_ob_date.isoformat()},
            )
        )

    # ── R28: On-Board Date <= L/C Latest Shipment Date ──
    r28_amb = ("BL", "on_board_date") in ambiguous_fields or ("LC", "latest_shipment_date") in ambiguous_fields
    if bl_ob_date is None or lc_latest_date is None:
        findings.append(
            _mk_finding(
                "R28",
                "DATE_LOGIC",
                "SKIPPED",
                "rule.R28.skipped",
                summary_en=(
                    "Skipped: ambiguous date format must be confirmed before checking L/C latest shipment date."
                    if r28_amb
                    else "Skipped: missing L/C latest shipment date or B/L on-board date."
                ),
                summary_zh=(
                    "待确认：日期格式存在歧义，请先确认后再核对最晚装运期。"
                    if r28_amb
                    else "未触发：未上传信用证最晚装运期或提单装船日。"
                ),
                detail={"reason": "缺单据（未上传L/C或B/L装船日）", "ambiguous_date": r28_amb},
                requires_human_review=r28_amb,
            )
        )
    elif bl_ob_date > lc_latest_date:
        late_days = (bl_ob_date - lc_latest_date).days
        findings.append(
            _mk_finding(
                "R28",
                "DATE_LOGIC",
                "P0",
                "rule.R28.late_shipment",
                summary_en=f"Late shipment: Draft B/L on-board date ({bl_ob_date.isoformat()}) is {late_days} day(s) after L/C latest shipment date ({lc_latest_date.isoformat()}).",
                summary_zh=f"逾期装运：提单装船日（{bl_ob_date.isoformat()}）晚于信用证最晚装运期（{lc_latest_date.isoformat()}）{late_days} 天。",
                detail={
                    "on_board_date": bl_ob_date.isoformat(),
                    "latest_shipment_date": lc_latest_date.isoformat(),
                    "late_days": late_days,
                },
                anchors=[bl.anchors.get("on_board_date") if bl else None, lc.anchors.get("latest_shipment_date") if lc else None],
                source_doc_types=["BL", "LC"],
                docs_used=[x for x in (bl, lc) if x is not None],
            )
        )
    else:
        findings.append(
            _mk_finding(
                "R28",
                "DATE_LOGIC",
                "PASS",
                "rule.R28.pass",
                summary_en=f"On-board date ({bl_ob_date.isoformat()}) is within L/C latest shipment date ({lc_latest_date.isoformat()}).",
                summary_zh=f"提单装船日（{bl_ob_date.isoformat()}）未超出信用证最晚装运期（{lc_latest_date.isoformat()}）。",
                detail={"on_board_date": bl_ob_date.isoformat(), "latest_shipment_date": lc_latest_date.isoformat()},
            )
        )

    # ── R29: On-Board & Presentation Date <= min(L/C Expiry, On-Board + presentation_days) ──
    r29_amb = ("BL", "on_board_date") in ambiguous_fields or ("LC", "expiry_date") in ambiguous_fields
    if bl_ob_date is None or lc_expiry_date is None:
        findings.append(
            _mk_finding(
                "R29",
                "DATE_LOGIC",
                "SKIPPED",
                "rule.R29.skipped",
                summary_en=(
                    "Skipped: ambiguous date format must be confirmed before checking L/C expiry and presentation period."
                    if r29_amb
                    else "Skipped: missing L/C expiry date or B/L on-board date."
                ),
                summary_zh=(
                    "待确认：日期格式存在歧义，请先确认后再核对信用证效期与交单期。"
                    if r29_amb
                    else "未触发：未上传信用证效期或提单装船日。"
                ),
                detail={"reason": "缺单据（未上传L/C效期或B/L装船日）", "ambiguous_date": r29_amb},
                requires_human_review=r29_amb,
            )
        )
    else:
        p_days = lc.presentation_days if (lc and lc.presentation_days) else 21
        pres_deadline = min(lc_expiry_date, bl_ob_date + datetime.timedelta(days=p_days))
        if bl_ob_date > lc_expiry_date:
            findings.append(
                _mk_finding(
                    "R29",
                    "DATE_LOGIC",
                    "P0",
                    "rule.R29.onboard_after_lc_expiry",
                    summary_en=f"Draft B/L on-board date ({bl_ob_date.isoformat()}) exceeds L/C expiry date ({lc_expiry_date.isoformat()}).",
                    summary_zh=f"提单装船日（{bl_ob_date.isoformat()}）超出信用证效期（{lc_expiry_date.isoformat()}）。",
                    detail={"on_board_date": bl_ob_date.isoformat(), "expiry_date": lc_expiry_date.isoformat()},
                    anchors=[bl.anchors.get("on_board_date") if bl else None, lc.anchors.get("expiry_date") if lc else None],
                    source_doc_types=["BL", "LC"],
                    docs_used=[x for x in (bl, lc) if x is not None],
                )
            )
        elif pres_date > pres_deadline:
            reason = "exceeds_lc_expiry" if pres_date > lc_expiry_date else "exceeds_presentation_period"
            findings.append(
                _mk_finding(
                    "R29",
                    "DATE_LOGIC",
                    "P0",
                    f"rule.R29.{reason}",
                    summary_en=f"Presentation date ({pres_date.isoformat()}) exceeds deadline ({pres_deadline.isoformat()}; {p_days}-day window / L/C expiry {lc_expiry_date.isoformat()}).",
                    summary_zh=f"交单日期（{pres_date.isoformat()}）超出最晚交单截止日（{pres_deadline.isoformat()}，信用证效期 {lc_expiry_date.isoformat()}，交单期 {p_days} 天）。",
                    detail={
                        "on_board_date": bl_ob_date.isoformat(),
                        "expiry_date": lc_expiry_date.isoformat(),
                        "presentation_days": p_days,
                        "presentation_date": pres_date.isoformat(),
                        "presentation_deadline": pres_deadline.isoformat(),
                    },
                    anchors=[bl.anchors.get("on_board_date") if bl else None, lc.anchors.get("expiry_date") if lc else None],
                    source_doc_types=["BL", "LC"],
                    docs_used=[x for x in (bl, lc) if x is not None],
                )
            )
        else:
            findings.append(
                _mk_finding(
                    "R29",
                    "DATE_LOGIC",
                    "PASS",
                    "rule.R29.pass",
                    summary_en=f"Presentation deadline ({pres_deadline.isoformat()}) and L/C expiry ({lc_expiry_date.isoformat()}) are satisfied.",
                    summary_zh=f"装船日与交单期满足信用证效期要求（截止日 {pres_deadline.isoformat()}）。",
                    detail={"presentation_deadline": pres_deadline.isoformat()},
                )
            )

    # ── R30: Antedated B/L, Future >30d Date, and New-Year Previous-Year Typo [P1] ──
    dated_entries: list[tuple[TradeDocumentPayload, str, datetime.date]] = []
    if ci and ci_inv_date:
        dated_entries.append((ci, "invoice_date", ci_inv_date))
    if pl and pl_pack_date:
        dated_entries.append((pl, "packing_date", pl_pack_date))
    if bl and bl_ob_date:
        dated_entries.append((bl, "on_board_date", bl_ob_date))
    if bl and bl_issue_date:
        dated_entries.append((bl, "issue_date", bl_issue_date))

    if not dated_entries:
        r30_amb = bool(ambiguous_fields)
        findings.append(
            _mk_finding(
                "R30",
                "DATE_LOGIC",
                "SKIPPED",
                "rule.R30.skipped",
                summary_en=(
                    "Skipped: ambiguous date format requires operator confirmation."
                    if r30_amb
                    else "Skipped: no document dates extracted."
                ),
                summary_zh=(
                    "待确认：存在歧义日期，请人工确认后重新核对。"
                    if r30_amb
                    else "未触发：无单证日期。"
                ),
                detail={"reason": "无单证日期", "ambiguous_date": r30_amb},
                requires_human_review=r30_amb,
            )
        )
    else:
        r30_hits: list[RuleFindingRecord] = []
        if bl and bl_ob_date and bl_issue_date and bl_issue_date < bl_ob_date:
            r30_hits.append(
                _mk_finding(
                    "R30",
                    "DATE_LOGIC",
                    "P1",
                    "rule.R30.antedated_bl",
                    summary_en=f"Draft B/L issue date ({bl_issue_date.isoformat()}) is earlier than on-board date ({bl_ob_date.isoformat()}).",
                    summary_zh=f"提单签发日（{bl_issue_date.isoformat()}）早于装船日（{bl_ob_date.isoformat()}），存在倒签提单风险。",
                    detail={"issue_date": bl_issue_date.isoformat(), "on_board_date": bl_ob_date.isoformat()},
                    anchors=[bl.anchors.get("issue_date"), bl.anchors.get("on_board_date")],
                    source_doc_types=["BL"],
                    docs_used=[bl],
                )
            )
        future_limit = ref_date + datetime.timedelta(days=30)
        for d, fname, dval in dated_entries:
            if dval > future_limit:
                r30_hits.append(
                    _mk_finding(
                        "R30",
                        "DATE_LOGIC",
                        "P1",
                        "rule.R30.future_date_over_30d",
                        summary_en=f"{_doc_en(d.doc_type)} {_FIELD_LABEL_EN.get(fname, fname)} ({dval.isoformat()}) is more than 30 days in the future.",
                        summary_zh=f"{_doc_zh(d.doc_type)}{_FIELD_LABEL_ZH.get(fname, fname)}（{dval.isoformat()}）超过当前日期 30 天以上，请确认是否存在年份笔误。",
                        detail={"doc_type": d.doc_type, "field": fname, "date": dval.isoformat(), "reference_date": ref_date.isoformat()},
                        correction_targets=[
                            _mk_target(
                                doc_type=d.doc_type,
                                field_path=fname,
                                field=fname,
                                label_en=f"{_doc_en(d.doc_type)} {_FIELD_LABEL_EN.get(fname, fname)}",
                                label_zh=f"{_doc_zh(d.doc_type)}{_FIELD_LABEL_ZH.get(fname, fname)}",
                                value_type="date",
                                current_value=getattr(d, fname),
                                anchor=d.anchors.get(fname),
                            )
                        ],
                        anchors=[d.anchors.get(fname)],
                        source_doc_types=[d.doc_type],
                        docs_used=[d],
                    )
                )
        if len(dated_entries) >= 2:
            years = [dv.year for _, _, dv in dated_entries]
            max_yr = max(years)
            for d, fname, dval in dated_entries:
                if dval.year < max_yr and any((other_d - dval).days >= 300 for _, _, other_d in dated_entries):
                    r30_hits.append(
                        _mk_finding(
                            "R30",
                            "DATE_LOGIC",
                            "P1",
                            "rule.R30.cross_year_typo",
                            summary_en=f"{_doc_en(d.doc_type)} {_FIELD_LABEL_EN.get(fname, fname)} ({dval.isoformat()}) appears to contain a previous-year typo compared with {max_yr}.",
                            summary_zh=f"{_doc_zh(d.doc_type)}{_FIELD_LABEL_ZH.get(fname, fname)}（{dval.isoformat()}）疑似跨年笔误，同票其余单据年份为 {max_yr} 年。",
                            detail={"doc_type": d.doc_type, "field": fname, "date": dval.isoformat(), "peer_year": max_yr},
                            correction_targets=[
                                _mk_target(
                                    doc_type=d.doc_type,
                                    field_path=fname,
                                    field=fname,
                                    label_en=f"{_doc_en(d.doc_type)} {_FIELD_LABEL_EN.get(fname, fname)}",
                                    label_zh=f"{_doc_zh(d.doc_type)}{_FIELD_LABEL_ZH.get(fname, fname)}",
                                    value_type="date",
                                    current_value=getattr(d, fname),
                                    anchor=d.anchors.get(fname),
                                )
                            ],
                            anchors=[d.anchors.get(fname)],
                            source_doc_types=[d.doc_type],
                            docs_used=[d],
                        )
                    )
        if r30_hits:
            findings.extend(r30_hits)
        else:
            findings.append(
                _mk_finding(
                    "R30",
                    "DATE_LOGIC",
                    "PASS",
                    "rule.R30.pass",
                    summary_en="All document dates are chronological with no antedating or year anomalies.",
                    summary_zh="所有单证日期逻辑正常，无倒签或异常年份。",
                )
            )

    # ── Cascade Collapse (>5 hits on same rule) ──
    grouped_map: dict[str, list[RuleFindingRecord]] = defaultdict(list)
    for f in findings:
        grouped_map[f.rule_id].append(f)

    groups: list[FindingGroup] = []
    if "R00" in grouped_map:
        r00_items = grouped_map["R00"]
        r00_alerts = [x for x in r00_items if x.severity in ("P0", "P1")]
        groups.append(
            FindingGroup(
                rule_id="R00",
                collapsed=False,
                hit_count=len(r00_alerts),
                hint_key="UNREADABLE_LAYOUT_REVIEW",
                children=r00_items,
            )
        )
    for rid in [f"R{i:02d}" for i in range(1, 31)]:
        items = grouped_map.get(rid, [])
        alert_items = [x for x in items if x.severity in ("P0", "P1")]
        collapsed = len(alert_items) > 5
        groups.append(
            FindingGroup(
                rule_id=rid,
                collapsed=collapsed,
                hit_count=len(alert_items),
                hint_key="SUGGEST_CALIBRATE_COLUMN_MAPPING" if collapsed else None,
                children=items,
            )
        )

    p0_count = sum(1 for f in findings if f.severity == "P0")
    p1_count = sum(1 for f in findings if f.severity == "P1")
    info_count = sum(1 for f in findings if f.severity == "INFO")
    pass_count = sum(1 for f in findings if f.severity == "PASS")
    skipped_count = sum(1 for f in findings if f.severity == "SKIPPED")

    # Overall extraction coverage status
    if not doc_coverages or any(c.coverage_status == "UNREADABLE" for c in doc_coverages):
        overall_cov: CoverageStatus = "UNREADABLE"
    elif any(c.coverage_status == "PARTIAL" for c in doc_coverages):
        overall_cov = "PARTIAL"
    else:
        overall_cov = "COMPLETE"

    _core_commercial_rules = {
        "R01",
        "R02",
        "R03",
        "R04",
        "R05",
        "R06",
        "R07",
        "R08",
        "R09",
        "R10",
        "R14",
        "R15",
        "R16",
        "R17",
    }
    core_commercial_evaluated = any(
        f.rule_id in _core_commercial_rules and f.severity != "SKIPPED"
        for f in findings
    )
    incomplete_ci_pl = any(
        c.doc_type in ("CI", "PL") and c.coverage_status != "COMPLETE"
        for c in doc_coverages
    )

    # P0-02 & Counterexample 2.2 & P1-13 gate:
    # Unreadable doc, incomplete CI/PL coverage, zero core arithmetic/weight/cross-doc rules evaluated,
    # 0 passed checks, or unresolved ambiguous dates can NEVER return PASS!
    if p0_count > 0:
        overall: OverallStatus = "FAIL"
    elif (
        overall_cov == "UNREADABLE"
        or incomplete_ci_pl
        or not core_commercial_evaluated
        or (pass_count == 0 and p1_count == 0 and info_count == 0)
        or len(ambiguous_dates) > 0
    ):
        overall = "REVIEW_REQUIRED"
    elif p1_count > 0 or any(f.requires_human_review for f in findings):
        overall = "WARN"
    else:
        overall = "PASS"

    return RuleEngineOutput(
        overall_status=overall,
        findings=findings,
        groups=groups,
        p0_count=p0_count,
        p1_count=p1_count,
        info_count=info_count,
        pass_count=pass_count,
        skipped_count=skipped_count,
        ambiguous_dates=ambiguous_dates,
        coverage_status=overall_cov,
        coverage=doc_coverages,
    )
