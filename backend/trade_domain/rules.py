"""30 Deterministic Export Trade Compliance Rules (R01-R30) — 100% pure Decimal, zero LLM arithmetic."""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal
from typing import Any

from doc_core.models import SourceAnchor
from trade_domain.normalizers import (
    INCOTERMS_2020,
    INCOTERMS_COLLECT_EXPECTED,
    INCOTERMS_PREPAID_EXPECTED,
    ISO_4217_CODES,
    dual_layer_entity_diff,
    extract_goods_keywords,
    extract_incoterm_code,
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
    DomainValidationError,
    FindingGroup,
    LineItem,
    MasterPartyBaseline,
    ResolutionMode,
    RuleEngineConfig,
    RuleEngineOutput,
    RuleFindingRecord,
    Severity,
    TradeDocumentPayload,
)

EXTERNAL_READONLY_DOCS: frozenset[str] = frozenset({"BL", "LC"})


def _fmt_map(m: dict[str, Any]) -> str:
    return " | ".join(f"{k}: {v}" for k, v in m.items())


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
    detail: dict[str, Any] | None = None,
    anchors: list[SourceAnchor | None] | None = None,
    source_doc_types: list[str] | None = None,
    waivable: bool = False,
    docs_used: list[TradeDocumentPayload] | None = None,
    fields_used: list[str] | None = None,
) -> RuleFindingRecord:
    d_json = dict(detail or {})
    req_review = False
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
        detail_json=d_json,
        anchors_json=_anchor_dicts(anchors or []),
        source_doc_types=source_doc_types or [],
    )


def _is_foc(item: LineItem) -> bool:
    if item.is_free_of_charge:
        return True
    desc = (item.description or "").upper()
    return any(tok in desc for tok in ("FREE OF CHARGE", "FREE SAMPLE", "FOC", "NO COMMERCIAL VALUE"))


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
    if finding.status == "CONFIRMED_DEFECT" and (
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
    """Execute all 30 deterministic compliance rules R01-R30 with zero mutable global state."""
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

    findings: list[RuleFindingRecord] = []
    ambiguous_dates: list[dict[str, Any]] = []

    def _parse_date_track(doc: TradeDocumentPayload, field: str, raw: str | None) -> datetime.date | None:
        pd = parse_trade_date(raw)
        if pd.ambiguous:
            ambiguous_dates.append(
                {
                    "doc_type": doc.doc_type,
                    "field": field,
                    "raw": pd.raw,
                    "ambiguous_date": True,
                    "candidates": list(pd.candidates),
                }
            )
        return pd.value

    # ── R01: CI Line Arithmetic (qty * unit_price ≈ line_total ± 0.02) ──
    if not ci or not ci.line_items:
        findings.append(_mk_finding("R01", "ARITHMETIC", "SKIPPED", "rule.R01.skipped", detail={"reason": "缺单据或无CI明细"}))
    else:
        r01_hits: list[RuleFindingRecord] = []
        r01_checked = 0
        for item in ci.line_items:
            q_r = safe_decimal(item.qty)
            u_r = safe_decimal(item.unit_price)
            t_r = safe_decimal(item.line_total)
            anc = [item.anchors.get("line_total") or item.anchors.get("row")]
            if q_r.invalid or u_r.invalid or t_r.invalid:
                r01_checked += 1
                r01_hits.append(
                    _mk_finding(
                        "R01", "ARITHMETIC", "P0", "rule.R01.invalid_numeric",
                        detail={"line_no": item.line_no, "qty": q_r.raw, "unit_price": u_r.raw, "line_total": t_r.raw, "summary": f"CI Line {item.line_no}: invalid numeric value"},
                        anchors=anc, source_doc_types=["CI"], docs_used=[ci],
                    )
                )
                continue
            if q_r.value is None or u_r.value is None or t_r.value is None:
                continue
            r01_checked += 1
            expected = q_r.value * u_r.value
            diff = abs(expected - t_r.value)
            if diff > Decimal("0.02"):
                r01_hits.append(
                    _mk_finding(
                        "R01", "ARITHMETIC", "P0", "rule.R01.line_arithmetic_mismatch",
                        detail={
                            "line_no": item.line_no,
                            "description": item.description or "",
                            "qty": str(q_r.value),
                            "unit_price": str(u_r.value),
                            "expected": str(expected),
                            "stated": str(t_r.value),
                            "diff": str(diff),
                            "summary": f"CI Line {item.line_no}: {q_r.value} × {u_r.value} = {expected}, stated {t_r.value} (diff {diff})",
                        },
                        anchors=anc, source_doc_types=["CI"], docs_used=[ci],
                    )
                )
        if r01_checked == 0:
            findings.append(_mk_finding("R01", "ARITHMETIC", "SKIPPED", "rule.R01.skipped", detail={"reason": "CI无完整行金额字段"}))
        elif r01_hits:
            findings.extend(r01_hits)
        else:
            findings.append(_mk_finding("R01", "ARITHMETIC", "PASS", "rule.R01.pass", detail={"checked_lines": r01_checked}, source_doc_types=["CI"]))

    # ── R02: CI Grand Total (sum(line_total) + charges - discounts ≈ stated_grand_total ± 0.05) ──
    if not ci or not ci.line_items or ci.stated_grand_total is None:
        findings.append(_mk_finding("R02", "ARITHMETIC", "SKIPPED", "rule.R02.skipped", detail={"reason": "缺CI明细或总金额"}))
    else:
        gt_r = safe_decimal(ci.stated_grand_total)
        ch_r = safe_decimal(ci.charges)
        ds_r = safe_decimal(ci.discounts)
        line_vals: list[Decimal] = []
        any_bad = gt_r.invalid or ch_r.invalid or ds_r.invalid
        for it in ci.line_items:
            lt_r = safe_decimal(it.line_total)
            if lt_r.invalid:
                any_bad = True
            elif lt_r.value is not None:
                line_vals.append(lt_r.value)
        anc = [ci.anchors.get("stated_grand_total")]
        if any_bad or gt_r.value is None or not line_vals:
            findings.append(
                _mk_finding(
                    "R02", "ARITHMETIC", "P0", "rule.R02.invalid_numeric",
                    detail={"stated_grand_total": gt_r.raw, "charges": ch_r.raw, "discounts": ds_r.raw, "summary": "CI grand total contains invalid numeric values"},
                    anchors=anc, source_doc_types=["CI"], docs_used=[ci], fields_used=["stated_grand_total"],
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
                        "R02", "ARITHMETIC", "P0", "rule.R02.grand_total_mismatch",
                        detail={
                            "line_sum": str(line_sum),
                            "charges": str(charges_v),
                            "discounts": str(discounts_v),
                            "expected_total": str(expected_total),
                            "stated_grand_total": str(gt_r.value),
                            "diff": str(diff),
                            "summary": f"CI grand total expected {expected_total} (lines {line_sum} + charges {charges_v} - discounts {discounts_v}), stated {gt_r.value}",
                        },
                        anchors=anc, source_doc_types=["CI"], docs_used=[ci], fields_used=["stated_grand_total"],
                    )
                )
            else:
                findings.append(_mk_finding("R02", "ARITHMETIC", "PASS", "rule.R02.pass", detail={"stated_grand_total": str(gt_r.value)}, source_doc_types=["CI"]))

    # ── R03: PL Total Cartons Exact Sum (zero tolerance) ──
    if not pl or not pl.line_items or pl.stated_total_cartons is None:
        findings.append(_mk_finding("R03", "ARITHMETIC", "SKIPPED", "rule.R03.skipped", detail={"reason": "缺PL明细或总箱数"}))
    else:
        st_c = safe_decimal(pl.stated_total_cartons)
        row_cs = [safe_decimal(it.cartons) for it in pl.line_items if it.cartons is not None]
        if st_c.invalid or any(x.invalid for x in row_cs) or st_c.value is None or not row_cs:
            findings.append(_mk_finding("R03", "ARITHMETIC", "P0", "rule.R03.invalid_numeric", detail={"summary": "PL cartons invalid numeric"}, source_doc_types=["PL"], docs_used=[pl]))
        else:
            sum_c = sum((x.value for x in row_cs if x.value is not None), Decimal("0"))
            if sum_c != st_c.value:
                findings.append(
                    _mk_finding(
                        "R03", "ARITHMETIC", "P0", "rule.R03.pl_cartons_sum_mismatch",
                        detail={"sum_cartons": str(sum_c), "stated_total_cartons": str(st_c.value), "diff": str(abs(sum_c - st_c.value)), "summary": f"PL row cartons sum {sum_c} != stated total {st_c.value}"},
                        anchors=[pl.anchors.get("stated_total_cartons")], source_doc_types=["PL"], docs_used=[pl], fields_used=["stated_total_cartons"],
                    )
                )
            else:
                findings.append(_mk_finding("R03", "ARITHMETIC", "PASS", "rule.R03.pass", detail={"total_cartons": str(st_c.value)}, source_doc_types=["PL"]))

    # ── R04: PL Total GW Sum (±0.10 kg) ──
    if not pl or not pl.line_items or pl.stated_total_gw is None:
        findings.append(_mk_finding("R04", "ARITHMETIC", "SKIPPED", "rule.R04.skipped", detail={"reason": "缺PL逐行毛重或总毛重"}))
    else:
        st_gw = safe_decimal(pl.stated_total_gw)
        row_gws = [safe_decimal(it.gw) for it in pl.line_items if it.gw is not None]
        if st_gw.invalid or any(x.invalid for x in row_gws) or st_gw.value is None or not row_gws:
            findings.append(_mk_finding("R04", "ARITHMETIC", "P0", "rule.R04.invalid_numeric", detail={"summary": "PL gross weight invalid"}, source_doc_types=["PL"], docs_used=[pl]))
        else:
            sum_gw = sum((x.value for x in row_gws if x.value is not None), Decimal("0"))
            diff = abs(sum_gw - st_gw.value)
            if diff > Decimal("0.10"):
                findings.append(
                    _mk_finding(
                        "R04", "ARITHMETIC", "P0", "rule.R04.pl_gw_sum_mismatch",
                        detail={"sum_gw": str(sum_gw), "stated_total_gw": str(st_gw.value), "diff": str(diff), "summary": f"PL row GW sum {sum_gw} kg vs stated {st_gw.value} kg (diff {diff} kg)"},
                        anchors=[pl.anchors.get("stated_total_gw")], source_doc_types=["PL"], docs_used=[pl], fields_used=["stated_total_gw"],
                    )
                )
            else:
                findings.append(_mk_finding("R04", "ARITHMETIC", "PASS", "rule.R04.pass", detail={"total_gw": str(st_gw.value)}, source_doc_types=["PL"]))

    # ── R05: PL Total NW Sum (±0.10 kg) ──
    if not pl or not pl.line_items or pl.stated_total_nw is None:
        findings.append(_mk_finding("R05", "ARITHMETIC", "SKIPPED", "rule.R05.skipped", detail={"reason": "缺PL逐行净重或总净重"}))
    else:
        st_nw = safe_decimal(pl.stated_total_nw)
        row_nws = [safe_decimal(it.nw) for it in pl.line_items if it.nw is not None]
        if st_nw.invalid or any(x.invalid for x in row_nws) or st_nw.value is None or not row_nws:
            findings.append(_mk_finding("R05", "ARITHMETIC", "P0", "rule.R05.invalid_numeric", detail={"summary": "PL net weight invalid"}, source_doc_types=["PL"], docs_used=[pl]))
        else:
            sum_nw = sum((x.value for x in row_nws if x.value is not None), Decimal("0"))
            diff = abs(sum_nw - st_nw.value)
            if diff > Decimal("0.10"):
                findings.append(
                    _mk_finding(
                        "R05", "ARITHMETIC", "P0", "rule.R05.pl_nw_sum_mismatch",
                        detail={"sum_nw": str(sum_nw), "stated_total_nw": str(st_nw.value), "diff": str(diff), "summary": f"PL row NW sum {sum_nw} kg vs stated {st_nw.value} kg (diff {diff} kg)"},
                        anchors=[pl.anchors.get("stated_total_nw")], source_doc_types=["PL"], docs_used=[pl], fields_used=["stated_total_nw"],
                    )
                )
            else:
                findings.append(_mk_finding("R05", "ARITHMETIC", "PASS", "rule.R05.pass", detail={"total_nw": str(st_nw.value)}, source_doc_types=["PL"]))

    # ── R06: PL Total CBM Sum (±0.05 CBM, P1) ──
    if not pl or not pl.line_items or pl.stated_total_cbm is None:
        findings.append(_mk_finding("R06", "ARITHMETIC", "SKIPPED", "rule.R06.skipped", detail={"reason": "缺PL逐行体积或总体积"}))
    else:
        st_cbm = safe_decimal(pl.stated_total_cbm)
        row_cbms = [safe_decimal(it.cbm) for it in pl.line_items if it.cbm is not None]
        if st_cbm.invalid or any(x.invalid for x in row_cbms) or st_cbm.value is None or not row_cbms:
            findings.append(_mk_finding("R06", "ARITHMETIC", "P1", "rule.R06.invalid_numeric", detail={"summary": "PL CBM invalid"}, source_doc_types=["PL"], docs_used=[pl]))
        else:
            sum_cbm = sum((x.value for x in row_cbms if x.value is not None), Decimal("0"))
            diff = abs(sum_cbm - st_cbm.value)
            if diff > Decimal("0.05"):
                findings.append(
                    _mk_finding(
                        "R06", "ARITHMETIC", "P1", "rule.R06.pl_cbm_sum_mismatch",
                        detail={"sum_cbm": str(sum_cbm), "stated_total_cbm": str(st_cbm.value), "diff": str(diff), "summary": f"PL row CBM sum {sum_cbm} vs stated {st_cbm.value} (diff {diff} CBM)"},
                        anchors=[pl.anchors.get("stated_total_cbm")], source_doc_types=["PL"], docs_used=[pl], fields_used=["stated_total_cbm"],
                    )
                )
            else:
                findings.append(_mk_finding("R06", "ARITHMETIC", "PASS", "rule.R06.pass", detail={"total_cbm": str(st_cbm.value)}, source_doc_types=["PL"]))

    # ── R07: CI vs PL Total Quantity (with unit normalization) ──
    if not ci or not pl or not ci.line_items or not pl.line_items:
        findings.append(_mk_finding("R07", "ARITHMETIC", "SKIPPED", "rule.R07.skipped", detail={"reason": "缺CI或PL明细数量"}))
    else:
        ci_dims: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        pl_dims: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        bad_q = False
        for it in ci.line_items:
            q = safe_decimal(it.qty)
            if q.invalid:
                bad_q = True
            elif q.value is not None:
                dim, mult = normalize_qty_unit(it.qty_unit)
                ci_dims[dim] += q.value * mult
        for it in pl.line_items:
            q = safe_decimal(it.qty)
            if q.invalid:
                bad_q = True
            elif q.value is not None:
                dim, mult = normalize_qty_unit(it.qty_unit)
                pl_dims[dim] += q.value * mult
        if not ci_dims or not pl_dims:
            findings.append(_mk_finding("R07", "ARITHMETIC", "SKIPPED", "rule.R07.skipped", detail={"reason": "CI或PL无有效数量"}))
        elif bad_q or dict(ci_dims) != dict(pl_dims):
            findings.append(
                _mk_finding(
                    "R07", "ARITHMETIC", "P0", "rule.R07.qty_mismatch",
                    detail={
                        "ci_qty_by_unit": {k: str(v) for k, v in ci_dims.items()},
                        "pl_qty_by_unit": {k: str(v) for k, v in pl_dims.items()},
                        "summary": f"CI normalized qty ({_fmt_map({k: str(v) for k, v in ci_dims.items()})}) != PL ({_fmt_map({k: str(v) for k, v in pl_dims.items()})})",
                    },
                    anchors=[ci.anchors.get("stated_grand_total"), pl.anchors.get("stated_total_cartons")],
                    source_doc_types=["CI", "PL"], docs_used=[ci, pl],
                )
            )
        else:
            findings.append(_mk_finding("R07", "ARITHMETIC", "PASS", "rule.R07.pass", detail={"qty_by_unit": {k: str(v) for k, v in ci_dims.items()}}, source_doc_types=["CI", "PL"]))

    # ── R08: CI Grand Total <= L/C or PO Cap * (1 + tol) ──
    cap_doc = lc if (lc and lc.max_amount is not None) else (po if (po and po.max_amount is not None) else None)
    if not ci or ci.stated_grand_total is None or cap_doc is None:
        findings.append(_mk_finding("R08", "ARITHMETIC", "SKIPPED", "rule.R08.skipped", detail={"reason": "缺单据（未上传L/C或PO）"}))
    else:
        ci_gt = safe_decimal(ci.stated_grand_total)
        cap_v = safe_decimal(cap_doc.max_amount)
        if ci_gt.invalid or cap_v.invalid or ci_gt.value is None or cap_v.value is None:
            findings.append(_mk_finding("R08", "ARITHMETIC", "P0", "rule.R08.invalid_numeric", detail={"summary": "Invalid CI/LC/PO amount"}, source_doc_types=["CI", cap_doc.doc_type]))
        else:
            eff_tol = cfg.lc_tolerance_pct if cap_doc.doc_type == "LC" else Decimal("0")
            if cap_doc.doc_type == "LC" and cap_doc.lc_about and eff_tol == Decimal("0"):
                # Still respect explicit config tolerance; only enlarge when config allows or explicit 10%
                pass
            effective_limit = cap_v.value * (Decimal("1") + eff_tol)
            if ci_gt.value > effective_limit:
                findings.append(
                    _mk_finding(
                        "R08", "ARITHMETIC", "P0", "rule.R08.exceeds_credit_cap",
                        detail={
                            "ci_grand_total": str(ci_gt.value),
                            "cap_doc": cap_doc.doc_type,
                            "cap_amount": str(cap_v.value),
                            "tolerance_pct": str(eff_tol),
                            "effective_limit": str(effective_limit),
                            "excess": str(ci_gt.value - effective_limit),
                            "summary": f"CI total {ci_gt.value} exceeds {cap_doc.doc_type} cap {effective_limit} by {ci_gt.value - effective_limit}",
                        },
                        anchors=[ci.anchors.get("stated_grand_total"), cap_doc.anchors.get("max_amount")],
                        source_doc_types=["CI", cap_doc.doc_type], docs_used=[ci, cap_doc],
                    )
                )
            else:
                findings.append(_mk_finding("R08", "ARITHMETIC", "PASS", "rule.R08.pass", detail={"effective_limit": str(effective_limit)}, source_doc_types=["CI", cap_doc.doc_type]))

    # ── R09: Per-row NW <= GW and both > 0 ──
    r09_hits: list[RuleFindingRecord] = []
    r09_checked = 0
    for d in [x for x in (pl, ci) if x is not None]:
        for it in d.line_items:
            if it.nw is None and it.gw is None:
                continue
            nw_r = safe_decimal(it.nw)
            gw_r = safe_decimal(it.gw)
            anc = [it.anchors.get("nw"), it.anchors.get("gw"), it.anchors.get("row")]
            if nw_r.invalid or gw_r.invalid:
                r09_checked += 1
                r09_hits.append(_mk_finding("R09", "PHYSICAL", "P0", "rule.R09.invalid_weight", detail={"doc_type": d.doc_type, "line_no": it.line_no, "summary": f"{d.doc_type} Line {it.line_no}: invalid weight"}, anchors=anc, source_doc_types=[d.doc_type], docs_used=[d]))
                continue
            if nw_r.value is None or gw_r.value is None:
                continue
            r09_checked += 1
            if nw_r.value <= Decimal("0") or gw_r.value <= Decimal("0") or nw_r.value > gw_r.value:
                r09_hits.append(
                    _mk_finding(
                        "R09", "PHYSICAL", "P0", "rule.R09.row_nw_exceeds_gw",
                        detail={
                            "doc_type": d.doc_type,
                            "line_no": it.line_no,
                            "nw": str(nw_r.value),
                            "gw": str(gw_r.value),
                            "diff": str(nw_r.value - gw_r.value),
                            "summary": f"{d.doc_type} Line {it.line_no}: NW {nw_r.value} kg > GW {gw_r.value} kg or non-positive",
                        },
                        anchors=anc, source_doc_types=[d.doc_type], docs_used=[d],
                    )
                )
    if r09_checked == 0:
        findings.append(_mk_finding("R09", "PHYSICAL", "SKIPPED", "rule.R09.skipped", detail={"reason": "无逐行毛净重数据"}))
    elif r09_hits:
        findings.extend(r09_hits)
    else:
        findings.append(_mk_finding("R09", "PHYSICAL", "PASS", "rule.R09.pass", detail={"checked_rows": r09_checked}))

    # ── R10: Document-level total NW <= total GW per doc ──
    r10_hits: list[RuleFindingRecord] = []
    r10_checked = 0
    for d in [x for x in (ci, pl, bl) if x is not None]:
        if d.stated_total_nw is None or d.stated_total_gw is None:
            continue
        nw_r = safe_decimal(d.stated_total_nw)
        gw_r = safe_decimal(d.stated_total_gw)
        anc = [d.anchors.get("stated_total_nw"), d.anchors.get("stated_total_gw")]
        r10_checked += 1
        if nw_r.invalid or gw_r.invalid or nw_r.value is None or gw_r.value is None:
            r10_hits.append(_mk_finding("R10", "PHYSICAL", "P0", "rule.R10.invalid_weight", detail={"doc_type": d.doc_type, "summary": f"{d.doc_type}: invalid total weight"}, anchors=anc, source_doc_types=[d.doc_type], docs_used=[d]))
            continue
        nw_kg = weight_to_kg(nw_r.value, d.nw_unit)
        gw_kg = weight_to_kg(gw_r.value, d.gw_unit)
        if nw_kg <= Decimal("0") or gw_kg <= Decimal("0") or nw_kg > gw_kg:
            r10_hits.append(
                _mk_finding(
                    "R10", "PHYSICAL", "P0", "rule.R10.doc_nw_exceeds_gw",
                    detail={"doc_type": d.doc_type, "total_nw_kg": str(nw_kg), "total_gw_kg": str(gw_kg), "summary": f"{d.doc_type} total NW {nw_kg} kg > total GW {gw_kg} kg"},
                    anchors=anc, source_doc_types=[d.doc_type], docs_used=[d], fields_used=["stated_total_nw", "stated_total_gw"],
                )
            )
    if r10_checked == 0:
        findings.append(_mk_finding("R10", "PHYSICAL", "SKIPPED", "rule.R10.skipped", detail={"reason": "单据缺少总毛净重"}))
    elif r10_hits:
        findings.extend(r10_hits)
    else:
        findings.append(_mk_finding("R10", "PHYSICAL", "PASS", "rule.R10.pass", detail={"checked_docs": r10_checked}))

    # ── R11: Positive & Non-zero Numeric Fields (FOC unit_price==0 exempt) ──
    r11_hits: list[RuleFindingRecord] = []
    r11_checked = 0
    for d in active_docs:
        for it in d.line_items:
            foc = _is_foc(it)
            bad_fields: list[dict[str, Any]] = []
            for fname in ("qty", "unit_price", "cartons", "nw", "gw", "cbm"):
                raw_v = getattr(it, fname)
                if raw_v is None:
                    continue
                r11_checked += 1
                res_d = safe_decimal(raw_v)
                if res_d.invalid:
                    bad_fields.append({"field": fname, "value": res_d.raw, "reason": "invalid_numeric"})
                elif res_d.value is not None:
                    if res_d.value < Decimal("0"):
                        bad_fields.append({"field": fname, "value": str(res_d.value), "reason": "negative"})
                    elif res_d.value == Decimal("0"):
                        if fname == "unit_price" and foc:
                            continue
                        bad_fields.append({"field": fname, "value": "0", "reason": "zero_non_foc"})
            if bad_fields:
                r11_hits.append(
                    _mk_finding(
                        "R11", "PHYSICAL", "P0", "rule.R11.non_positive_field",
                        detail={"doc_type": d.doc_type, "line_no": it.line_no, "bad_fields": bad_fields, "summary": f"{d.doc_type} Line {it.line_no}: non-positive/invalid numeric {bad_fields}"},
                        anchors=[it.anchors.get("row")], source_doc_types=[d.doc_type], docs_used=[d],
                    )
                )
    if r11_checked == 0:
        findings.append(_mk_finding("R11", "PHYSICAL", "SKIPPED", "rule.R11.skipped", detail={"reason": "无数值明细行"}))
    elif r11_hits:
        findings.extend(r11_hits)
    else:
        findings.append(_mk_finding("R11", "PHYSICAL", "PASS", "rule.R11.pass", detail={"checked_fields": r11_checked}))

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
                        "R12", "PHYSICAL", "P0", "rule.R12.invalid_iso_currency",
                        detail={"doc_type": d.doc_type, "currency": d.currency, "summary": f"{d.doc_type}: '{d.currency}' is not a valid ISO 4217 currency code"},
                        anchors=[d.anchors.get("currency")], source_doc_types=[d.doc_type], docs_used=[d],
                    )
                )
        for it in d.line_items:
            if it.currency:
                r12_checked += 1
                lc_up = it.currency.strip().upper()
                doc_currs.add(lc_up)
                if lc_up not in ISO_4217_CODES:
                    r12_hits.append(
                        _mk_finding(
                            "R12", "PHYSICAL", "P0", "rule.R12.invalid_iso_currency",
                            detail={"doc_type": d.doc_type, "line_no": it.line_no, "currency": it.currency, "summary": f"{d.doc_type} Line {it.line_no}: invalid currency '{it.currency}'"},
                            anchors=[it.anchors.get("row")], source_doc_types=[d.doc_type], docs_used=[d],
                        )
                    )
        if len(doc_currs) > 1:
            r12_hits.append(
                _mk_finding(
                    "R12", "PHYSICAL", "P0", "rule.R12.mixed_currency_in_doc",
                    detail={"doc_type": d.doc_type, "currencies": sorted(doc_currs), "summary": f"{d.doc_type}: mixed currencies in single document {sorted(doc_currs)}"},
                    anchors=[d.anchors.get("currency")], source_doc_types=[d.doc_type], docs_used=[d],
                )
            )
    if r12_checked == 0:
        findings.append(_mk_finding("R12", "PHYSICAL", "SKIPPED", "rule.R12.skipped", detail={"reason": "无币种字段"}))
    elif r12_hits:
        findings.extend(r12_hits)
    else:
        findings.append(_mk_finding("R12", "PHYSICAL", "PASS", "rule.R12.pass", detail={"checked": r12_checked}))

    # ── R13: Incoterms 2020 (11 terms) & HS Code Format (6-10 digits) [P1] ──
    r13_hits: list[RuleFindingRecord] = []
    r13_checked = 0
    for d in active_docs:
        if d.incoterms:
            r13_checked += 1
            code = extract_incoterm_code(d.incoterms)
            if code not in INCOTERMS_2020:
                r13_hits.append(
                    _mk_finding(
                        "R13", "PHYSICAL", "P1", "rule.R13.invalid_incoterms_2020",
                        detail={"doc_type": d.doc_type, "raw_incoterms": d.incoterms, "extracted_code": code, "summary": f"{d.doc_type}: '{d.incoterms}' is not a valid Incoterms 2020 rule"},
                        anchors=[d.anchors.get("incoterms")], source_doc_types=[d.doc_type], docs_used=[d],
                    )
                )
        for it in d.line_items:
            if it.hs_code:
                r13_checked += 1
                ok_hs, cleaned = normalize_hs_digits(it.hs_code)
                if not ok_hs:
                    r13_hits.append(
                        _mk_finding(
                            "R13", "PHYSICAL", "P1", "rule.R13.invalid_hs_code",
                            detail={"doc_type": d.doc_type, "line_no": it.line_no, "hs_code": it.hs_code, "cleaned": cleaned, "summary": f"{d.doc_type} Line {it.line_no}: HS code '{it.hs_code}' must be 6-10 digits"},
                            anchors=[it.anchors.get("hs_code") or it.anchors.get("row")], source_doc_types=[d.doc_type], docs_used=[d],
                        )
                    )
    if r13_checked == 0:
        findings.append(_mk_finding("R13", "PHYSICAL", "SKIPPED", "rule.R13.skipped", detail={"reason": "无贸易术语与HS编码"}))
    elif r13_hits:
        findings.extend(r13_hits)
    else:
        findings.append(_mk_finding("R13", "PHYSICAL", "PASS", "rule.R13.pass", detail={"checked": r13_checked}))

    # ── R14: Cross-Document Total Cartons / Package Unit Consistency ──
    c_docs = [d for d in (ci, pl, bl) if d is not None and d.stated_total_cartons is not None]
    if len(c_docs) < 2:
        findings.append(_mk_finding("R14", "CROSS_DOC", "SKIPPED", "rule.R14.skipped", detail={"reason": "不足2份单据含件数"}))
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
        if num_mismatch or unit_mismatch:
            findings.append(
                _mk_finding(
                    "R14", "CROSS_DOC", "P0", "rule.R14.cartons_mismatch",
                    detail={
                        "values": vals_map,
                        "package_units": units_map,
                        "package_unit_mismatch": unit_mismatch,
                        "summary": f"Total packages mismatch: {_fmt_map({k: (f'{v} {units_map[k]}' if units_map.get(k) else str(v)) for k, v in vals_map.items()})}",
                    },
                    anchors=ancs, source_doc_types=[d.doc_type for d in c_docs], docs_used=c_docs, fields_used=["stated_total_cartons"],
                )
            )
        else:
            findings.append(_mk_finding("R14", "CROSS_DOC", "PASS", "rule.R14.pass", detail={"values": vals_map}, source_doc_types=[d.doc_type for d in c_docs]))

    # ── R15: Cross-Document Total GW (±0.50 kg after kg/lbs conversion) ──
    gw_docs = [d for d in (ci, pl, bl) if d is not None and d.stated_total_gw is not None]
    if len(gw_docs) < 2:
        findings.append(_mk_finding("R15", "CROSS_DOC", "SKIPPED", "rule.R15.skipped", detail={"reason": "不足2份单据含总毛重"}))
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
        if bad_gw or max_diff > Decimal("0.50"):
            findings.append(
                _mk_finding(
                    "R15", "CROSS_DOC", "P0", "rule.R15.cross_doc_gw_mismatch",
                    detail={"gw_kg": {k: str(v.quantize(Decimal("0.0001"))) for k, v in kg_map.items()}, "max_diff_kg": str(max_diff.quantize(Decimal("0.0001"))), "summary": f"Cross-doc GW diff {max_diff:.2f} kg > 0.50 kg"},
                    anchors=[d.anchors.get("stated_total_gw") for d in gw_docs], source_doc_types=[d.doc_type for d in gw_docs], docs_used=gw_docs, fields_used=["stated_total_gw"],
                )
            )
        else:
            findings.append(_mk_finding("R15", "CROSS_DOC", "PASS", "rule.R15.pass", detail={"max_diff_kg": str(max_diff)}, source_doc_types=[d.doc_type for d in gw_docs]))

    # ── R16: Cross-Document Total NW (±0.50 kg, skip docs omitting NW such as B/L) ──
    nw_docs = [d for d in (ci, pl, bl) if d is not None and d.stated_total_nw is not None]
    if len(nw_docs) < 2:
        findings.append(_mk_finding("R16", "CROSS_DOC", "SKIPPED", "rule.R16.skipped", detail={"reason": "缺单据（含总净重单据不足2份）"}))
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
        if bad_nw or max_diff > Decimal("0.50"):
            findings.append(
                _mk_finding(
                    "R16", "CROSS_DOC", "P0", "rule.R16.cross_doc_nw_mismatch",
                    detail={"nw_kg": {k: str(v) for k, v in nw_map.items()}, "max_diff_kg": str(max_diff), "summary": f"Cross-doc NW diff {max_diff} kg > 0.50 kg"},
                    anchors=[d.anchors.get("stated_total_nw") for d in nw_docs], source_doc_types=[d.doc_type for d in nw_docs], docs_used=nw_docs, fields_used=["stated_total_nw"],
                )
            )
        else:
            findings.append(_mk_finding("R16", "CROSS_DOC", "PASS", "rule.R16.pass", detail={"max_diff_kg": str(max_diff)}, source_doc_types=[d.doc_type for d in nw_docs]))

    # ── R17: Cross-Document Total CBM (±0.05 CBM, P1) ──
    cbm_docs = [d for d in (ci, pl, bl) if d is not None and d.stated_total_cbm is not None]
    if len(cbm_docs) < 2:
        findings.append(_mk_finding("R17", "CROSS_DOC", "SKIPPED", "rule.R17.skipped", detail={"reason": "不足2份单据含体积"}))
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
        if bad_cbm or max_diff > Decimal("0.05"):
            findings.append(
                _mk_finding(
                    "R17", "CROSS_DOC", "P1", "rule.R17.cross_doc_cbm_mismatch",
                    detail={"cbm": {k: str(v) for k, v in cbm_map.items()}, "max_diff_cbm": str(max_diff), "summary": f"Cross-doc CBM diff {max_diff} > 0.05"},
                    anchors=[d.anchors.get("stated_total_cbm") for d in cbm_docs], source_doc_types=[d.doc_type for d in cbm_docs], docs_used=cbm_docs, fields_used=["stated_total_cbm"],
                )
            )
        else:
            findings.append(_mk_finding("R17", "CROSS_DOC", "PASS", "rule.R17.pass", detail={"max_diff_cbm": str(max_diff)}, source_doc_types=[d.doc_type for d in cbm_docs]))

    # ── R18: POL & POD Normalization & Cross-Doc Match ──
    pol_docs = [d for d in active_docs if d.pol]
    pod_docs = [d for d in active_docs if d.pod]
    if len(pol_docs) < 2 and len(pod_docs) < 2:
        findings.append(_mk_finding("R18", "CROSS_DOC", "SKIPPED", "rule.R18.skipped", detail={"reason": "不足2份单据含港口"}))
    else:
        r18_hits: list[RuleFindingRecord] = []
        if len(pol_docs) >= 2:
            pol_norm = {d.doc_type: normalize_port(d.pol) for d in pol_docs}
            if len(set(pol_norm.values())) > 1:
                r18_hits.append(
                    _mk_finding(
                        "R18", "CROSS_DOC", "P0", "rule.R18.pol_mismatch",
                        detail={"port_field": "POL", "raw": {d.doc_type: d.pol for d in pol_docs}, "normalized": pol_norm, "summary": f"POL mismatch: {_fmt_map({d.doc_type: d.pol for d in pol_docs})}"},
                        anchors=[d.anchors.get("pol") for d in pol_docs], source_doc_types=[d.doc_type for d in pol_docs], docs_used=pol_docs, fields_used=["pol"],
                    )
                )
        if len(pod_docs) >= 2:
            pod_norm = {d.doc_type: normalize_port(d.pod) for d in pod_docs}
            if len(set(pod_norm.values())) > 1:
                r18_hits.append(
                    _mk_finding(
                        "R18", "CROSS_DOC", "P0", "rule.R18.pod_mismatch",
                        detail={"port_field": "POD", "raw": {d.doc_type: d.pod for d in pod_docs}, "normalized": pod_norm, "summary": f"POD mismatch: {_fmt_map({d.doc_type: d.pod for d in pod_docs})}"},
                        anchors=[d.anchors.get("pod") for d in pod_docs], source_doc_types=[d.doc_type for d in pod_docs], docs_used=pod_docs, fields_used=["pod"],
                    )
                )
        if r18_hits:
            findings.extend(r18_hits)
        else:
            findings.append(_mk_finding("R18", "CROSS_DOC", "PASS", "rule.R18.pass", detail={"pol": normalize_port(pol_docs[0].pol) if pol_docs else None, "pod": normalize_port(pod_docs[0].pod) if pod_docs else None}))

    # ── R19: Goods Description (UCP 600 Art. 14(e): CI↔PL row align, B/L general desc allowed) [P1] ──
    if not ci or not pl or not ci.line_items or not pl.line_items:
        findings.append(_mk_finding("R19", "CROSS_DOC", "SKIPPED", "rule.R19.skipped", detail={"reason": "缺CI或PL品名明细"}))
    else:
        r19_hits: list[RuleFindingRecord] = []
        max_len = min(len(ci.line_items), len(pl.line_items))
        for i in range(max_len):
            c_desc = (ci.line_items[i].description or "").strip()
            p_desc = (pl.line_items[i].description or "").strip()
            if c_desc and p_desc:
                ck = extract_goods_keywords(c_desc)
                pk = extract_goods_keywords(p_desc)
                overlap = ck & pk
                if ck and pk and not overlap:
                    r19_hits.append(
                        _mk_finding(
                            "R19", "CROSS_DOC", "P1", "rule.R19.ci_pl_description_mismatch",
                            detail={"line_no": i + 1, "ci_description": c_desc, "pl_description": p_desc, "summary": f"Line {i + 1} CI '{c_desc}' vs PL '{p_desc}'"},
                            anchors=[ci.line_items[i].anchors.get("row"), pl.line_items[i].anchors.get("row")],
                            source_doc_types=["CI", "PL"], docs_used=[ci, pl],
                        )
                    )
        if bl and bl.goods_summary:
            ci_all_kw = set()
            for it in ci.line_items:
                ci_all_kw |= extract_goods_keywords(it.description)
            bl_kw = extract_goods_keywords(bl.goods_summary)
            # UCP 600 Art. 14(e): General description on B/L is valid if at least one substantive stem overlaps
            if ci_all_kw and bl_kw and not (ci_all_kw & bl_kw):
                r19_hits.append(
                    _mk_finding(
                        "R19", "CROSS_DOC", "P1", "rule.R19.bl_description_contradiction",
                        detail={"bl_goods_summary": bl.goods_summary, "ci_keywords": sorted(ci_all_kw)[:10], "bl_keywords": sorted(bl_kw)[:10], "summary": f"B/L description '{bl.goods_summary}' contradicts CI goods"},
                        anchors=[bl.anchors.get("goods_summary")], source_doc_types=["CI", "BL"], docs_used=[ci, bl],
                    )
                )
        if r19_hits:
            findings.extend(r19_hits)
        else:
            findings.append(_mk_finding("R19", "CROSS_DOC", "PASS", "rule.R19.pass", source_doc_types=["CI", "PL"]))

    # ── R20: Incoterms Cross-Doc Consistency & Freight Terms Matrix ──
    inc_docs = [d for d in active_docs if d.incoterms]
    fr_docs = [d for d in active_docs if d.freight_terms]
    if len(inc_docs) < 2 and not (inc_docs and fr_docs):
        findings.append(_mk_finding("R20", "CROSS_DOC", "SKIPPED", "rule.R20.skipped", detail={"reason": "不足2份单据含贸易或运费条款"}))
    else:
        r20_hits: list[RuleFindingRecord] = []
        codes = {d.doc_type: extract_incoterm_code(d.incoterms) for d in inc_docs}
        if len(inc_docs) >= 2 and len(set(codes.values())) > 1:
            r20_hits.append(
                _mk_finding(
                    "R20", "CROSS_DOC", "P0", "rule.R20.incoterms_mismatch",
                    detail={"incoterms": {d.doc_type: d.incoterms for d in inc_docs}, "codes": codes, "summary": f"Incoterms mismatch: {_fmt_map({d.doc_type: d.incoterms for d in inc_docs})}"},
                    anchors=[d.anchors.get("incoterms") for d in inc_docs], source_doc_types=[d.doc_type for d in inc_docs], docs_used=inc_docs, fields_used=["incoterms"],
                )
            )
        ref_code = codes.get("CI") or (next(iter(codes.values())) if codes else None)
        for fd in fr_docs:
            ft = (fd.freight_terms or "").upper()
            doc_code = extract_incoterm_code(fd.incoterms) or ref_code
            if doc_code in INCOTERMS_COLLECT_EXPECTED and "PREPAID" in ft:
                r20_hits.append(
                    _mk_finding(
                        "R20", "CROSS_DOC", "P0", "rule.R20.freight_terms_conflict",
                        detail={"doc_type": fd.doc_type, "incoterm": doc_code, "freight_terms": fd.freight_terms, "summary": f"{doc_code} conflicts with '{fd.freight_terms}' (expected FREIGHT COLLECT)"},
                        anchors=[fd.anchors.get("freight_terms") or fd.anchors.get("incoterms")], source_doc_types=[fd.doc_type], docs_used=[fd],
                    )
                )
            elif doc_code in INCOTERMS_PREPAID_EXPECTED and "COLLECT" in ft:
                r20_hits.append(
                    _mk_finding(
                        "R20", "CROSS_DOC", "P0", "rule.R20.freight_terms_conflict",
                        detail={"doc_type": fd.doc_type, "incoterm": doc_code, "freight_terms": fd.freight_terms, "summary": f"{doc_code} conflicts with '{fd.freight_terms}' (expected FREIGHT PREPAID)"},
                        anchors=[fd.anchors.get("freight_terms") or fd.anchors.get("incoterms")], source_doc_types=[fd.doc_type], docs_used=[fd],
                    )
                )
        if r20_hits:
            findings.extend(r20_hits)
        else:
            findings.append(_mk_finding("R20", "CROSS_DOC", "PASS", "rule.R20.pass", detail={"codes": codes}))

    # ── R21: Cross-Doc Currency CI vs LC / PO ──
    ref_curr_docs = [d for d in (lc, po) if d is not None and d.currency]
    if not ci or not ci.currency or not ref_curr_docs:
        findings.append(_mk_finding("R21", "CROSS_DOC", "SKIPPED", "rule.R21.skipped", detail={"reason": "缺单据（未上传L/C或PO）"}))
    else:
        ci_c = ci.currency.strip().upper()
        r21_hits: list[RuleFindingRecord] = []
        for rd in ref_curr_docs:
            rc = (rd.currency or "").strip().upper()
            if ci_c != rc:
                r21_hits.append(
                    _mk_finding(
                        "R21", "CROSS_DOC", "P0", "rule.R21.cross_doc_currency_mismatch",
                        detail={"ci_currency": ci_c, "ref_doc": rd.doc_type, "ref_currency": rc, "summary": f"CI currency {ci_c} != {rd.doc_type} currency {rc}"},
                        anchors=[ci.anchors.get("currency"), rd.anchors.get("currency")], source_doc_types=["CI", rd.doc_type], docs_used=[ci, rd],
                    )
                )
        if r21_hits:
            findings.extend(r21_hits)
        else:
            findings.append(_mk_finding("R21", "CROSS_DOC", "PASS", "rule.R21.pass", detail={"currency": ci_c}, source_doc_types=["CI"] + [d.doc_type for d in ref_curr_docs]))

    # ── R22: Shipping Marks & Invoice Number Cross-Ref [P1] ──
    mark_docs = [d for d in (ci, pl, bl) if d is not None and d.shipping_marks]
    inv_docs = [d for d in (ci, pl, bl) if d is not None and d.invoice_no]
    if len(mark_docs) < 2 and len(inv_docs) < 2:
        findings.append(_mk_finding("R22", "CROSS_DOC", "SKIPPED", "rule.R22.skipped", detail={"reason": "无跨单麦头或发票号引用"}))
    else:
        r22_hits: list[RuleFindingRecord] = []
        if len(mark_docs) >= 2:
            m_map = {d.doc_type: normalize_shipping_marks(d.shipping_marks) for d in mark_docs}
            if len(set(m_map.values())) > 1:
                r22_hits.append(
                    _mk_finding(
                        "R22", "CROSS_DOC", "P1", "rule.R22.shipping_marks_mismatch",
                        detail={"marks": {d.doc_type: d.shipping_marks for d in mark_docs}, "summary": f"Shipping marks differ: {_fmt_map({d.doc_type: d.shipping_marks for d in mark_docs})}"},
                        anchors=[d.anchors.get("shipping_marks") for d in mark_docs], source_doc_types=[d.doc_type for d in mark_docs], docs_used=mark_docs,
                    )
                )
        if len(inv_docs) >= 2:
            i_map = {d.doc_type: " ".join((d.invoice_no or "").strip().upper().split()) for d in inv_docs}
            if len(set(i_map.values())) > 1:
                r22_hits.append(
                    _mk_finding(
                        "R22", "CROSS_DOC", "P1", "rule.R22.invoice_ref_mismatch",
                        detail={"invoice_refs": {d.doc_type: d.invoice_no for d in inv_docs}, "summary": f"Invoice No mismatch: {_fmt_map({d.doc_type: d.invoice_no for d in inv_docs})}"},
                        anchors=[d.anchors.get("invoice_no") for d in inv_docs], source_doc_types=[d.doc_type for d in inv_docs], docs_used=inv_docs,
                    )
                )
        if r22_hits:
            findings.extend(r22_hits)
        else:
            findings.append(_mk_finding("R22", "CROSS_DOC", "PASS", "rule.R22.pass"))

    # ── Helper for R23/R24/R25 Dual-Layer Entity Diff ──
    def _eval_party_rule(
        rule_id: str,
        field_name: str,
        party_role: str,
        title_prefix: str,
        expand_same_as: bool = False,
    ) -> None:
        p_docs: list[tuple[TradeDocumentPayload, str]] = []
        for d in active_docs:
            val = getattr(d, field_name)
            if not val or not str(val).strip():
                continue
            resolved_val = str(val)
            if expand_same_as and is_same_as_consignee(resolved_val):
                cons = d.consignee or (ci.consignee if ci else None) or (bl.consignee if bl else None)
                if cons:
                    resolved_val = cons
            p_docs.append((d, resolved_val))

        baselines: list[MasterPartyBaseline] = [
            m for m in cfg.master_parties if m.party_role == party_role
        ]

        if len(p_docs) < 2 and not (p_docs and baselines):
            findings.append(_mk_finding(rule_id, "ENTITY_DIFF", "SKIPPED", f"rule.{rule_id}.skipped", detail={"reason": f"不足2份单据含{party_role}"}))
            return

        party_hits: list[RuleFindingRecord] = []
        saw_wrap_only = False
        wrap_detail: dict[str, Any] = {}

        if len(p_docs) >= 2:
            base_doc, base_val = p_docs[0]
            for other_doc, other_val in p_docs[1:]:
                diff_res = dual_layer_entity_diff(base_val, other_val)
                if diff_res["diff_kind"] == "SUBSTANTIVE_DRIFT":
                    party_hits.append(
                        _mk_finding(
                            rule_id, "ENTITY_DIFF", "P0", f"rule.{rule_id}.{title_prefix}_drift",
                            detail={
                                "diff_kind": "SUBSTANTIVE_DRIFT",
                                "left_doc": base_doc.doc_type,
                                "right_doc": other_doc.doc_type,
                                "values": {base_doc.doc_type: base_val, other_doc.doc_type: other_val},
                                "diff_segments": diff_res["diff_segments"],
                                "summary": f"{party_role} drift ({base_doc.doc_type} vs {other_doc.doc_type}): {diff_res['diff_segments'][:3]}",
                            },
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
                        "summary": f"{party_role}: 35-char line wrap / whitespace difference only (zero substantive drift)",
                    }

        # Check bound master_parties baseline even if all uploaded docs match each other!
        if baselines and p_docs:
            for mp in baselines:
                canonical_full = f"{mp.canonical_name}, {mp.canonical_address}".strip(", ")
                # Check against first doc (or all docs)
                for d, val in p_docs:
                    diff_res = dual_layer_entity_diff(canonical_full, val)
                    if diff_res["diff_kind"] == "SUBSTANTIVE_DRIFT":
                        party_hits.append(
                            _mk_finding(
                                rule_id, "ENTITY_DIFF", "P0", f"rule.{rule_id}.master_baseline_drift",
                                detail={
                                    "diff_kind": "SUBSTANTIVE_DRIFT",
                                    "baseline_source": "MASTER_PARTY",
                                    "master_party_id": mp.id,
                                    "values": {"MASTER_PARTY": canonical_full, d.doc_type: val},
                                    "diff_segments": diff_res["diff_segments"],
                                    "summary": f"{party_role} on {d.doc_type} drifts from Master Party baseline: {diff_res['diff_segments'][:3]}",
                                },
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
                    rule_id, "ENTITY_DIFF", "INFO", f"rule.{rule_id}.line_wrap_only",
                    detail=wrap_detail,
                    anchors=[d.anchors.get(field_name) for d, _ in p_docs],
                    source_doc_types=[d.doc_type for d, _ in p_docs],
                )
            )
        else:
            findings.append(_mk_finding(rule_id, "ENTITY_DIFF", "PASS", f"rule.{rule_id}.pass", source_doc_types=[d.doc_type for d, _ in p_docs]))

    _eval_party_rule("R23", "shipper", "SHIPPER", "shipper")
    _eval_party_rule("R24", "consignee", "CONSIGNEE", "consignee")
    _eval_party_rule("R25", "notify_party", "NOTIFY", "notify", expand_same_as=True)

    # ── R26: L/C No. Strict Character-by-Character Match (0/O, 1/I) ──
    lc_no_docs = [d for d in active_docs if d.lc_no and d.lc_no.strip().upper() not in ("N/A", "NONE", "-")]
    if len(lc_no_docs) < 2:
        findings.append(_mk_finding("R26", "ENTITY_DIFF", "SKIPPED", "rule.R26.skipped", detail={"reason": "缺单据（未上传L/C或不足2份单据含信用证号）"}))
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
                        "R26", "ENTITY_DIFF", "P0", "rule.R26.lc_no_char_mismatch",
                        detail={
                            "values": {base_d.doc_type: base_d.lc_no, other.doc_type: other.lc_no},
                            "char_diffs": cdiffs,
                            "summary": f"L/C No. strict char diff: {base_d.doc_type} '{base_d.lc_no}' vs {other.doc_type} '{other.lc_no}'",
                        },
                        anchors=[base_d.anchors.get("lc_no"), other.anchors.get("lc_no")],
                        source_doc_types=[base_d.doc_type, other.doc_type],
                        docs_used=[base_d, other],
                        fields_used=["lc_no"],
                    )
                )
        if r26_hits:
            findings.extend(r26_hits)
        else:
            findings.append(_mk_finding("R26", "ENTITY_DIFF", "PASS", "rule.R26.pass", detail={"lc_no": base_d.lc_no}))

    # ── Parse all dates with ambiguity tracking ──
    ci_inv_date = _parse_date_track(ci, "invoice_date", ci.invoice_date) if ci else None
    pl_pack_date = _parse_date_track(pl, "packing_date", pl.packing_date) if pl else None
    bl_ob_date = _parse_date_track(bl, "on_board_date", bl.on_board_date) if bl else None
    bl_issue_date = _parse_date_track(bl, "issue_date", bl.issue_date) if bl else None
    lc_latest_date = _parse_date_track(lc, "latest_shipment_date", lc.latest_shipment_date) if lc else None
    lc_expiry_date = _parse_date_track(lc, "expiry_date", lc.expiry_date) if lc else None

    # ── R27: Invoice Date > On-Board Date (UCP 600 P1 Waivable Warning — NEVER P0) ──
    if ci_inv_date is None or bl_ob_date is None:
        findings.append(_mk_finding("R27", "DATE_LOGIC", "SKIPPED", "rule.R27.skipped", detail={"reason": "缺CI发票日或B/L装船日"}))
    elif ci_inv_date > bl_ob_date:
        findings.append(
            _mk_finding(
                "R27", "DATE_LOGIC", "P1", "rule.R27.invoice_after_onboard",
                waivable=True,
                detail={
                    "invoice_date": ci_inv_date.isoformat(),
                    "on_board_date": bl_ob_date.isoformat(),
                    "delta_days": (ci_inv_date - bl_ob_date).days,
                    "ucp600_note": "UCP 600 allows invoice date after shipment date if <= presentation/expiry date; verify manually.",
                    "summary": f"CI invoice date ({ci_inv_date.isoformat()}) is {(ci_inv_date - bl_ob_date).days}d after B/L on-board date ({bl_ob_date.isoformat()})",
                },
                anchors=[ci.anchors.get("invoice_date") if ci else None, bl.anchors.get("on_board_date") if bl else None],
                source_doc_types=["CI", "BL"],
                docs_used=[x for x in (ci, bl) if x is not None],
            )
        )
    else:
        findings.append(_mk_finding("R27", "DATE_LOGIC", "PASS", "rule.R27.pass", detail={"invoice_date": ci_inv_date.isoformat(), "on_board_date": bl_ob_date.isoformat()}))

    # ── R28: On-Board Date <= L/C Latest Shipment Date ──
    if bl_ob_date is None or lc_latest_date is None:
        findings.append(_mk_finding("R28", "DATE_LOGIC", "SKIPPED", "rule.R28.skipped", detail={"reason": "缺单据（未上传L/C或B/L装船日）"}))
    elif bl_ob_date > lc_latest_date:
        late_days = (bl_ob_date - lc_latest_date).days
        findings.append(
            _mk_finding(
                "R28", "DATE_LOGIC", "P0", "rule.R28.late_shipment",
                detail={
                    "on_board_date": bl_ob_date.isoformat(),
                    "latest_shipment_date": lc_latest_date.isoformat(),
                    "late_days": late_days,
                    "summary": f"Late shipment: B/L on-board {bl_ob_date.isoformat()} > L/C latest {lc_latest_date.isoformat()} (+{late_days} days)",
                },
                anchors=[bl.anchors.get("on_board_date") if bl else None, lc.anchors.get("latest_shipment_date") if lc else None],
                source_doc_types=["BL", "LC"],
                docs_used=[x for x in (bl, lc) if x is not None],
            )
        )
    else:
        findings.append(_mk_finding("R28", "DATE_LOGIC", "PASS", "rule.R28.pass", detail={"on_board_date": bl_ob_date.isoformat(), "latest_shipment_date": lc_latest_date.isoformat()}))

    # ── R29: On-Board & Presentation Date <= min(L/C Expiry, On-Board + presentation_days) ──
    if bl_ob_date is None or lc_expiry_date is None:
        findings.append(_mk_finding("R29", "DATE_LOGIC", "SKIPPED", "rule.R29.skipped", detail={"reason": "缺单据（未上传L/C效期或B/L装船日）"}))
    else:
        p_days = (lc.presentation_days if (lc and lc.presentation_days) else 21)
        pres_deadline = min(lc_expiry_date, bl_ob_date + datetime.timedelta(days=p_days))
        if bl_ob_date > lc_expiry_date:
            findings.append(
                _mk_finding(
                    "R29", "DATE_LOGIC", "P0", "rule.R29.onboard_after_lc_expiry",
                    detail={"on_board_date": bl_ob_date.isoformat(), "expiry_date": lc_expiry_date.isoformat(), "summary": f"On-board {bl_ob_date.isoformat()} exceeds L/C expiry {lc_expiry_date.isoformat()}"},
                    anchors=[bl.anchors.get("on_board_date") if bl else None, lc.anchors.get("expiry_date") if lc else None],
                    source_doc_types=["BL", "LC"],
                    docs_used=[x for x in (bl, lc) if x is not None],
                )
            )
        elif pres_date > pres_deadline:
            reason = "exceeds_lc_expiry" if pres_date > lc_expiry_date else "exceeds_presentation_period"
            findings.append(
                _mk_finding(
                    "R29", "DATE_LOGIC", "P0", f"rule.R29.{reason}",
                    detail={
                        "on_board_date": bl_ob_date.isoformat(),
                        "expiry_date": lc_expiry_date.isoformat(),
                        "presentation_days": p_days,
                        "presentation_date": pres_date.isoformat(),
                        "presentation_deadline": pres_deadline.isoformat(),
                        "summary": f"Presentation date {pres_date.isoformat()} exceeds deadline {pres_deadline.isoformat()} ({reason})",
                    },
                    anchors=[lc.anchors.get("expiry_date") if lc else None],
                    source_doc_types=["BL", "LC"],
                    docs_used=[x for x in (bl, lc) if x is not None],
                )
            )
        else:
            findings.append(_mk_finding("R29", "DATE_LOGIC", "PASS", "rule.R29.pass", detail={"presentation_deadline": pres_deadline.isoformat()}))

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
        findings.append(_mk_finding("R30", "DATE_LOGIC", "SKIPPED", "rule.R30.skipped", detail={"reason": "无单证日期"}))
    else:
        r30_hits: list[RuleFindingRecord] = []
        if bl and bl_ob_date and bl_issue_date and bl_issue_date < bl_ob_date:
            r30_hits.append(
                _mk_finding(
                    "R30", "DATE_LOGIC", "P1", "rule.R30.antedated_bl",
                    detail={"issue_date": bl_issue_date.isoformat(), "on_board_date": bl_ob_date.isoformat(), "summary": f"B/L issue date {bl_issue_date.isoformat()} earlier than on-board date {bl_ob_date.isoformat()}"},
                    anchors=[bl.anchors.get("issue_date"), bl.anchors.get("on_board_date")],
                    source_doc_types=["BL"], docs_used=[bl],
                )
            )
        future_limit = ref_date + datetime.timedelta(days=30)
        for d, fname, dval in dated_entries:
            if dval > future_limit:
                r30_hits.append(
                    _mk_finding(
                        "R30", "DATE_LOGIC", "P1", "rule.R30.future_date_over_30d",
                        detail={"doc_type": d.doc_type, "field": fname, "date": dval.isoformat(), "reference_date": ref_date.isoformat(), "summary": f"{d.doc_type} {fname} ({dval.isoformat()}) is >30 days in the future"},
                        anchors=[d.anchors.get(fname)], source_doc_types=[d.doc_type], docs_used=[d],
                    )
                )
        # Cross-year typo detection: e.g., in Jan 2026 one doc says 2025-01-05 while peers say 2026-01-05
        if len(dated_entries) >= 2:
            years = [dv.year for _, _, dv in dated_entries]
            max_yr = max(years)
            for d, fname, dval in dated_entries:
                if dval.year < max_yr and any((other_d - dval).days >= 300 for _, _, other_d in dated_entries):
                    r30_hits.append(
                        _mk_finding(
                            "R30", "DATE_LOGIC", "P1", "rule.R30.cross_year_typo",
                            detail={"doc_type": d.doc_type, "field": fname, "date": dval.isoformat(), "peer_year": max_yr, "summary": f"{d.doc_type} {fname} ({dval.isoformat()}) appears to have previous-year typo vs {max_yr}"},
                            anchors=[d.anchors.get(fname)], source_doc_types=[d.doc_type], docs_used=[d],
                        )
                    )
        if r30_hits:
            findings.extend(r30_hits)
        else:
            findings.append(_mk_finding("R30", "DATE_LOGIC", "PASS", "rule.R30.pass"))

    # ── Cascade Collapse (>5 hits on same rule) ──
    grouped_map: dict[str, list[RuleFindingRecord]] = defaultdict(list)
    for f in findings:
        grouped_map[f.rule_id].append(f)

    groups: list[FindingGroup] = []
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

    if p0_count > 0:
        overall = "FAIL"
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
    )
