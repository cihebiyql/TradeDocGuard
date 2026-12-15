"""Unit TDD suite for backend/trade_domain (U-RULE-01 through U-RULE-41).

Tests all 30 deterministic export trade compliance rules (R01-R30), pure Decimal precision,
dual-layer entity diff, UCP 600 practical calibration, cascade folding, Fail-Closed validation,
L2_OCR metadata propagation, concurrency determinism, and real golden fixture mapping.
"""

from __future__ import annotations

import concurrent.futures
import datetime
import os
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from doc_core.models import ExcelCellRef, PdfNormRect
from doc_core.pipeline import parse_document

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN_ROOT = REPO_ROOT / "fixtures" / "golden"


def _pdf_anchor(page: int = 1, y: float = 0.2) -> PdfNormRect:
    return PdfNormRect(page=page, x0=0.1, y0=y, x1=0.5, y1=min(y + 0.05, 0.99))


def _xl_anchor(row: int = 9, col: int = 6, sheet: str = "Packing List") -> ExcelCellRef:
    return ExcelCellRef(sheet=sheet, row=row, col=col)


def _clean_tt_docs() -> list[Any]:
    from trade_domain.schemas import LineItem, TradeDocumentPayload

    ci = TradeDocumentPayload(
        doc_type="CI",
        filename="CI_2026_001.pdf",
        invoice_no="INV-2026-001",
        invoice_date="2026-12-08",
        shipper="SHENZHEN NOVA ELECTRO-TECH CO., LTD., 88 KEXING RD, NANSHAN, SHENZHEN, CHINA",
        consignee="HARBORLINE AUTOMATION GMBH, HAFENSTRASSE 42, 20457 HAMBURG, GERMANY",
        notify_party="HARBORLINE AUTOMATION GMBH, HAFENSTRASSE 42, 20457 HAMBURG, GERMANY",
        pol="SHENZHEN, CHINA",
        pod="HAMBURG, GERMANY",
        incoterms="FOB SHENZHEN",
        currency="USD",
        shipping_marks="HL-DE-2026 / C/NO. 1-75",
        stated_grand_total="15450.00",
        stated_total_cartons="75",
        package_unit="CTNS",
        stated_total_gw="670.00",
        stated_total_nw="600.00",
        stated_total_cbm="5.00",
        line_items=[
            LineItem(
                line_no=1,
                hs_code="8504.40.99",
                description="Industrial DC Power Supply 24V 10A",
                qty="500",
                qty_unit="PCS",
                unit_price="22.50",
                line_total="11250.00",
                currency="USD",
                cartons="50",
                nw="420.0",
                gw="465.0",
                cbm="3.40",
                anchors={"row": _pdf_anchor(1, 0.4)},
            ),
            LineItem(
                line_no=2,
                hs_code="8544.42.21",
                description="Shielded Control Harness 3m",
                qty="1000",
                qty_unit="PCS",
                unit_price="4.20",
                line_total="4200.00",
                currency="USD",
                cartons="25",
                nw="180.0",
                gw="205.0",
                cbm="1.60",
                anchors={"row": _pdf_anchor(1, 0.5)},
            ),
        ],
        anchors={"consignee": _pdf_anchor(1, 0.2), "stated_grand_total": _pdf_anchor(1, 0.7)},
    )
    pl = TradeDocumentPayload(
        doc_type="PL",
        filename="PL_2026_001.xlsx",
        invoice_no="INV-2026-001",
        packing_date="2026-12-08",
        shipper="SHENZHEN NOVA ELECTRO-TECH CO., LTD., 88 KEXING RD, NANSHAN, SHENZHEN, CHINA",
        consignee="HARBORLINE AUTOMATION GMBH, HAFENSTRASSE 42, 20457 HAMBURG, GERMANY",
        pol="SHENZHEN, CHINA",
        pod="HAMBURG, GERMANY",
        shipping_marks="HL-DE-2026 / C/NO. 1-75",
        stated_total_cartons="75",
        package_unit="CTNS",
        stated_total_gw="670.00",
        stated_total_nw="600.00",
        stated_total_cbm="5.00",
        line_items=[
            LineItem(
                line_no=1,
                hs_code="8504.40.99",
                description="Industrial DC Power Supply 24V 10A",
                qty="500",
                qty_unit="PCS",
                cartons="50",
                nw="420.0",
                gw="465.0",
                cbm="3.40",
                anchors={"row": _xl_anchor(9, 1)},
            ),
            LineItem(
                line_no=2,
                hs_code="8544.42.21",
                description="Shielded Control Harness 3m",
                qty="1000",
                qty_unit="PCS",
                cartons="25",
                nw="180.0",
                gw="205.0",
                cbm="1.60",
                anchors={"row": _xl_anchor(10, 1)},
            ),
        ],
        anchors={"stated_total_cartons": _xl_anchor(11, 5)},
    )
    bl = TradeDocumentPayload(
        doc_type="BL",
        filename="Draft_BL_2026_001.pdf",
        invoice_no="INV-2026-001",
        bl_no="COSU6391820410",
        on_board_date="2026-12-10",
        issue_date="2026-12-10",
        shipper="SHENZHEN NOVA ELECTRO-TECH CO., LTD., 88 KEXING RD, NANSHAN, SHENZHEN, CHINA",
        consignee="HARBORLINE AUTOMATION GMBH, HAFENSTRASSE 42, 20457 HAMBURG, GERMANY",
        notify_party="HARBORLINE AUTOMATION GMBH, HAFENSTRASSE 42, 20457 HAMBURG, GERMANY",
        pol="SHENZHEN, CHINA",
        pod="HAMBURG, GERMANY",
        incoterms="FOB SHENZHEN",
        freight_terms="FREIGHT COLLECT",
        shipping_marks="HL-DE-2026 / C/NO. 1-75",
        goods_summary="INDUSTRIAL DC POWER SUPPLY & SHIELDED CONTROL HARNESS",
        stated_total_cartons="75",
        package_unit="CARTONS",
        stated_total_gw="670.00",
        stated_total_nw="600.00",
        stated_total_cbm="5.00",
        anchors={"consignee": _pdf_anchor(1, 0.25), "stated_total_cartons": _pdf_anchor(1, 0.75)},
    )
    return [ci, pl, bl]


def _by_rule(res: Any, rule_id: str) -> list[Any]:
    return [f for f in res.findings if f.rule_id == rule_id]


# ─── U-RULE-01..10 Arithmetic & Decimal Guard ───


def test_u_rule_01_ci_line_arithmetic_tolerance_and_traps() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import LineItem, RuleEngineConfig, TradeDocumentPayload

    ci = TradeDocumentPayload(
        doc_type="CI",
        currency="USD",
        line_items=[
            LineItem(line_no=1, qty="10", unit_price="12.345", line_total="123.47", anchors={"line_total": _pdf_anchor(1, 0.2)}),
            LineItem(line_no=2, qty="10", unit_price="12.345", line_total="123.48", anchors={"line_total": _pdf_anchor(1, 0.3)}),
            LineItem(line_no=3, qty="100", unit_price="15.00", line_total="1550.00", anchors={"line_total": _pdf_anchor(1, 0.4)}),
            LineItem(line_no=22, qty="320", unit_price="9.25", line_total="2960.10", anchors={"line_total": _pdf_anchor(2, 0.5)}),
        ],
    )
    res = evaluate_rules([ci], RuleEngineConfig(reference_date=datetime.date(2026, 12, 14)))
    r01 = [f for f in _by_rule(res, "R01") if f.severity == "P0"]
    assert len(r01) == 3
    diffs = sorted(Decimal(f.detail_json["diff"]) for f in r01)
    assert diffs == [Decimal("0.03"), Decimal("0.10"), Decimal("50.00")]
    assert all(f.status == "OPEN" and len(f.anchors_json) >= 1 for f in r01)


def test_u_rule_02_pure_decimal_immune_to_ieee754_float() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import LineItem, RuleEngineConfig, TradeDocumentPayload

    ci1 = TradeDocumentPayload(
        doc_type="CI",
        currency="USD",
        stated_grand_total="115.02",
        line_items=[LineItem(line_no=1, qty="100", unit_price="1.15", line_total="115.02")],
    )
    r1 = evaluate_rules([ci1], RuleEngineConfig(reference_date=datetime.date(2026, 12, 14)))
    assert all(f.severity == "PASS" for f in _by_rule(r1, "R01"))

    ci2 = TradeDocumentPayload(
        doc_type="CI",
        currency="USD",
        charges="0",
        discounts="0",
        stated_grand_total="0.25",
        line_items=[
            LineItem(line_no=1, qty="1", unit_price="0.10", line_total="0.10"),
            LineItem(line_no=2, qty="1", unit_price="0.20", line_total="0.20"),
        ],
    )
    r2 = evaluate_rules([ci2], RuleEngineConfig(reference_date=datetime.date(2026, 12, 14)))
    assert all(f.severity == "PASS" for f in _by_rule(r2, "R02"))


def test_u_rule_03_r02_ci_grand_total_charges_discounts_and_tolerance() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import LineItem, RuleEngineConfig, TradeDocumentPayload

    def _run(gt: str) -> Any:
        ci = TradeDocumentPayload(
            doc_type="CI",
            currency="USD",
            charges="250.00",
            discounts="100.00",
            stated_grand_total=gt,
            line_items=[LineItem(line_no=1, qty="100", unit_price="100.00", line_total="10000.00")],
        )
        return _by_rule(evaluate_rules([ci], RuleEngineConfig(reference_date=datetime.date(2026, 12, 14))), "R02")[0]

    assert _run("10150.05").severity == "PASS"
    f2 = _run("10150.06")
    assert f2.severity == "P0" and Decimal(f2.detail_json["expected_total"]) == Decimal("10150.00")
    f3 = _run("10250.00")
    assert f3.severity == "P0" and Decimal(f3.detail_json["discounts"]) == Decimal("100.00")


def test_u_rule_04_r03_pl_total_cartons_zero_tolerance() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import LineItem, RuleEngineConfig, TradeDocumentPayload

    def _run(stated: str) -> Any:
        pl = TradeDocumentPayload(
            doc_type="PL",
            stated_total_cartons=stated,
            line_items=[
                LineItem(line_no=1, cartons="40"),
                LineItem(line_no=2, cartons="35"),
                LineItem(line_no=3, cartons="45"),
            ],
        )
        return _by_rule(evaluate_rules([pl], RuleEngineConfig(reference_date=datetime.date(2026, 12, 14))), "R03")[0]

    assert _run("120").severity == "PASS"
    fail = _run("121")
    assert fail.severity == "P0" and fail.detail_json["sum_cartons"] == "120" and fail.detail_json["stated_total_cartons"] == "121"


def test_u_rule_05_r04_pl_total_gw_tolerance() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import LineItem, RuleEngineConfig, TradeDocumentPayload

    def _run(stated: str) -> Any:
        pl = TradeDocumentPayload(
            doc_type="PL",
            stated_total_gw=stated,
            line_items=[LineItem(line_no=1, gw="1000.10"), LineItem(line_no=2, gw="520.20")],
        )
        return _by_rule(evaluate_rules([pl], RuleEngineConfig(reference_date=datetime.date(2026, 12, 14))), "R04")[0]

    assert _run("1520.40").severity == "PASS"
    assert _run("1520.20").severity == "PASS"
    fail = _run("1520.41")
    assert fail.severity == "P0" and Decimal(fail.detail_json["diff"]) == Decimal("0.11")


def test_u_rule_06_r05_pl_total_nw_tolerance() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import LineItem, RuleEngineConfig, TradeDocumentPayload

    def _run(stated: str) -> Any:
        pl = TradeDocumentPayload(
            doc_type="PL",
            stated_total_nw=stated,
            line_items=[LineItem(line_no=1, nw="800.00"), LineItem(line_no=2, nw="580.00")],
        )
        return _by_rule(evaluate_rules([pl], RuleEngineConfig(reference_date=datetime.date(2026, 12, 14))), "R05")[0]

    assert _run("1379.90").severity == "PASS"
    fail = _run("1379.89")
    assert fail.severity == "P0"


def test_u_rule_07_r06_pl_total_cbm_p1_tolerance() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import LineItem, RuleEngineConfig, TradeDocumentPayload

    def _run(stated: str) -> Any:
        pl = TradeDocumentPayload(
            doc_type="PL",
            stated_total_cbm=stated,
            line_items=[LineItem(line_no=1, cbm="10.200"), LineItem(line_no=2, cbm="8.300")],
        )
        return _by_rule(evaluate_rules([pl], RuleEngineConfig(reference_date=datetime.date(2026, 12, 14))), "R06")[0]

    assert _run("18.550").severity == "PASS"
    warn = _run("18.551")
    assert warn.severity == "P1" and Decimal(warn.detail_json["diff"]) == Decimal("0.051")


def test_u_rule_08_r07_ci_pl_total_qty_unit_normalization() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import LineItem, RuleEngineConfig, TradeDocumentPayload

    def _run(q1: str, u1: str, q2: str, u2: str) -> Any:
        ci = TradeDocumentPayload(doc_type="CI", line_items=[LineItem(line_no=1, qty=q1, qty_unit=u1)])
        pl = TradeDocumentPayload(doc_type="PL", line_items=[LineItem(line_no=1, qty=q2, qty_unit=u2)])
        return _by_rule(evaluate_rules([ci, pl], RuleEngineConfig(reference_date=datetime.date(2026, 12, 14))), "R07")[0]

    assert _run("500", "PCS", "500", "PIECES").severity == "PASS"
    assert _run("500", "EA", "500", "PCS").severity == "PASS"
    assert _run("500", "PCS", "498", "PCS").severity == "P0"
    assert _run("10", "DOZ", "10", "PCS").severity == "P0"


def test_u_rule_09_r08_lc_and_po_strict_zero_tolerance_cap() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import RuleEngineConfig, TradeDocumentPayload

    ci_ok = TradeDocumentPayload(doc_type="CI", currency="USD", stated_grand_total="100000.00")
    ci_over = TradeDocumentPayload(doc_type="CI", currency="USD", stated_grand_total="100000.01")
    lc = TradeDocumentPayload(doc_type="LC", currency="USD", max_amount="100000.00", lc_about=False)

    assert _by_rule(evaluate_rules([ci_ok, lc], RuleEngineConfig(trade_mode="LC")), "R08")[0].severity == "PASS"
    assert _by_rule(evaluate_rules([ci_over, lc], RuleEngineConfig(trade_mode="LC")), "R08")[0].severity == "P0"

    ci_po = TradeDocumentPayload(doc_type="CI", currency="USD", stated_grand_total="50000.01")
    po = TradeDocumentPayload(doc_type="PO", currency="USD", max_amount="50000.00")
    assert _by_rule(evaluate_rules([ci_po, po], RuleEngineConfig(trade_mode="TT")), "R08")[0].severity == "P0"


def test_u_rule_10_r08_lc_5pct_and_about_10pct_tolerance() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import RuleEngineConfig, TradeDocumentPayload

    lc5 = TradeDocumentPayload(doc_type="LC", currency="USD", max_amount="100000.00", lc_about=False)
    cfg5 = RuleEngineConfig(trade_mode="LC", lc_tolerance_pct=Decimal("0.05"))
    assert _by_rule(evaluate_rules([TradeDocumentPayload(doc_type="CI", stated_grand_total="105000.00"), lc5], cfg5), "R08")[0].severity == "PASS"
    assert _by_rule(evaluate_rules([TradeDocumentPayload(doc_type="CI", stated_grand_total="105000.01"), lc5], cfg5), "R08")[0].severity == "P0"

    lc10 = TradeDocumentPayload(doc_type="LC", currency="USD", max_amount="100000.00", lc_about=True)
    cfg10 = RuleEngineConfig(trade_mode="LC", lc_tolerance_pct=Decimal("0.10"))
    assert _by_rule(evaluate_rules([TradeDocumentPayload(doc_type="CI", stated_grand_total="110000.00"), lc10], cfg10), "R08")[0].severity == "PASS"
    fail10 = _by_rule(evaluate_rules([TradeDocumentPayload(doc_type="CI", stated_grand_total="110000.01"), lc10], cfg10), "R08")[0]
    assert fail10.severity == "P0" and Decimal(fail10.detail_json["effective_limit"]) == Decimal("110000.00")


# ─── U-RULE-11..15 Physical Compliance & Format Standards ───


def test_u_rule_11_r09_row_nw_le_gw_and_positive() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import LineItem, RuleEngineConfig, TradeDocumentPayload

    pl = TradeDocumentPayload(
        doc_type="PL",
        line_items=[
            LineItem(line_no=1, nw="380.0", gw="410.0"),
            LineItem(line_no=2, nw="410.0", gw="410.0"),
            LineItem(line_no=3, nw="420.5", gw="410.0"),
            LineItem(line_no=4, nw="0", gw="10.0"),
        ],
    )
    r09_p0 = [f for f in _by_rule(evaluate_rules([pl], RuleEngineConfig()), "R09") if f.severity == "P0"]
    assert len(r09_p0) == 2
    assert {f.detail_json["line_no"] for f in r09_p0} == {3, 4}


def test_u_rule_12_r10_doc_total_nw_le_gw_per_doc() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import RuleEngineConfig, TradeDocumentPayload

    docs = [
        TradeDocumentPayload(doc_type="CI", stated_total_nw="1000", stated_total_gw="1100"),
        TradeDocumentPayload(doc_type="PL", stated_total_nw="1150", stated_total_gw="1100", anchors={"stated_total_nw": _xl_anchor(11, 6)}),
        TradeDocumentPayload(doc_type="BL", stated_total_nw="1100", stated_total_gw="1100"),
    ]
    r10_p0 = [f for f in _by_rule(evaluate_rules(docs, RuleEngineConfig()), "R10") if f.severity == "P0"]
    assert len(r10_p0) == 1
    assert r10_p0[0].detail_json["doc_type"] == "PL"
    assert len(r10_p0[0].anchors_json) >= 1


def test_u_rule_13_r11_positive_nonzero_and_foc_exemption() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import LineItem, RuleEngineConfig, TradeDocumentPayload

    ci = TradeDocumentPayload(
        doc_type="CI",
        line_items=[
            LineItem(line_no=1, description="Bolt", qty="10", unit_price="0", cartons="1", nw="5", gw="6", cbm="0.1"),
            LineItem(line_no=2, description="Nut", qty="-5", unit_price="2", cartons="1", nw="5", gw="6", cbm="-0.2"),
            LineItem(line_no=3, description="FREE SAMPLE Bolt", qty="10", unit_price="0", cartons="1", nw="4.5", gw="5.0", cbm="0.1", is_free_of_charge=True),
            LineItem(line_no=4, description="FOC Sample", qty="-1", unit_price="0", cartons="1", nw="4.5", gw="5.0", cbm="0.1", is_free_of_charge=True),
        ],
    )
    r11_p0 = [f for f in _by_rule(evaluate_rules([ci], RuleEngineConfig()), "R11") if f.severity == "P0"]
    hit_lines = {f.detail_json["line_no"] for f in r11_p0}
    assert hit_lines == {1, 2, 4}


def test_u_rule_14_r12_iso_4217_and_single_currency() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import LineItem, RuleEngineConfig, TradeDocumentPayload

    assert _by_rule(evaluate_rules([TradeDocumentPayload(doc_type="CI", currency="USD")], RuleEngineConfig()), "R12")[0].severity == "PASS"
    for bad in ("RMB", "US$", "XXX"):
        assert _by_rule(evaluate_rules([TradeDocumentPayload(doc_type="CI", currency=bad)], RuleEngineConfig()), "R12")[0].severity == "P0"

    mixed = TradeDocumentPayload(
        doc_type="CI",
        currency="USD",
        line_items=[
            LineItem(line_no=1, currency="USD", qty="1", unit_price="10", line_total="10"),
            LineItem(line_no=2, currency="EUR", qty="1", unit_price="10", line_total="10"),
        ],
    )
    assert any(f.severity == "P0" for f in _by_rule(evaluate_rules([mixed], RuleEngineConfig()), "R12"))


def test_u_rule_15_r13_incoterms_2020_and_hs_format() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import LineItem, RuleEngineConfig, TradeDocumentPayload

    ok = TradeDocumentPayload(doc_type="CI", incoterms="DPU ROTTERDAM", line_items=[LineItem(line_no=1, hs_code="8504.40.99")])
    assert _by_rule(evaluate_rules([ok], RuleEngineConfig()), "R13")[0].severity == "PASS"

    for bad_doc in (
        TradeDocumentPayload(doc_type="CI", incoterms="DAT ROTTERDAM"),
        TradeDocumentPayload(doc_type="CI", incoterms="FOBB SHANGHAI"),
        TradeDocumentPayload(doc_type="CI", incoterms="FOB SHANGHAI", line_items=[LineItem(line_no=1, hs_code="8504.4")]),
        TradeDocumentPayload(doc_type="CI", incoterms="FOB SHANGHAI", line_items=[LineItem(line_no=1, hs_code="8504.40.99.123")]),
        TradeDocumentPayload(doc_type="CI", incoterms="FOB SHANGHAI", line_items=[LineItem(line_no=1, hs_code="8504.4A.99")]),
    ):
        hits = [f for f in _by_rule(evaluate_rules([bad_doc], RuleEngineConfig()), "R13") if f.severity == "P1"]
        assert len(hits) >= 1


# ─── U-RULE-16..24 Cross-Document Reconciliation ───


def test_u_rule_16_r14_cross_doc_cartons_and_package_unit() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import RuleEngineConfig, TradeDocumentPayload

    ok = [
        TradeDocumentPayload(doc_type="CI", stated_total_cartons="120", package_unit="CTNS"),
        TradeDocumentPayload(doc_type="PL", stated_total_cartons="120", package_unit="CTNS"),
        TradeDocumentPayload(doc_type="BL", stated_total_cartons="120", package_unit="CARTONS"),
    ]
    assert _by_rule(evaluate_rules(ok, RuleEngineConfig()), "R14")[0].severity == "PASS"

    mismatch = [
        TradeDocumentPayload(doc_type="CI", stated_total_cartons="120", package_unit="CTNS"),
        TradeDocumentPayload(doc_type="PL", stated_total_cartons="120", package_unit="CTNS"),
        TradeDocumentPayload(doc_type="BL", stated_total_cartons="122", package_unit="CTNS"),
    ]
    assert _by_rule(evaluate_rules(mismatch, RuleEngineConfig()), "R14")[0].severity == "P0"

    unit_diff = [
        TradeDocumentPayload(doc_type="CI", stated_total_cartons="20", package_unit="CTNS"),
        TradeDocumentPayload(doc_type="PL", stated_total_cartons="20", package_unit="CTNS"),
        TradeDocumentPayload(doc_type="BL", stated_total_cartons="20", package_unit="PALLETS"),
    ]
    f_unit = _by_rule(evaluate_rules(unit_diff, RuleEngineConfig()), "R14")[0]
    assert f_unit.severity in ("P0", "P1") and f_unit.detail_json.get("package_unit_mismatch") is True


def test_u_rule_17_r15_cross_doc_gw_lbs_conversion_and_tolerance() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import RuleEngineConfig, TradeDocumentPayload

    ok = [
        TradeDocumentPayload(doc_type="CI", stated_total_gw="1000.00", gw_unit="kg"),
        TradeDocumentPayload(doc_type="PL", stated_total_gw="1000.50", gw_unit="kg"),
        TradeDocumentPayload(doc_type="BL", stated_total_gw="2204.62", gw_unit="lbs"),
    ]
    assert _by_rule(evaluate_rules(ok, RuleEngineConfig()), "R15")[0].severity == "PASS"

    fail1 = [
        TradeDocumentPayload(doc_type="CI", stated_total_gw="1000.00", gw_unit="kg"),
        TradeDocumentPayload(doc_type="PL", stated_total_gw="1000.00", gw_unit="kg"),
        TradeDocumentPayload(doc_type="BL", stated_total_gw="1000.51", gw_unit="kg"),
    ]
    assert _by_rule(evaluate_rules(fail1, RuleEngineConfig()), "R15")[0].severity == "P0"

    fail2 = [
        TradeDocumentPayload(doc_type="CI", stated_total_gw="1000.00", gw_unit="kg"),
        TradeDocumentPayload(doc_type="BL", stated_total_gw="2206.00", gw_unit="lbs"),
    ]
    assert _by_rule(evaluate_rules(fail2, RuleEngineConfig()), "R15")[0].severity == "P0"


def test_u_rule_18_r16_cross_doc_nw_bl_omitted_skip() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import RuleEngineConfig, TradeDocumentPayload

    ok = [
        TradeDocumentPayload(doc_type="CI", stated_total_nw="850.00"),
        TradeDocumentPayload(doc_type="PL", stated_total_nw="850.50"),
        TradeDocumentPayload(doc_type="BL", stated_total_nw=None),
    ]
    assert _by_rule(evaluate_rules(ok, RuleEngineConfig()), "R16")[0].severity == "PASS"

    fail = [
        TradeDocumentPayload(doc_type="CI", stated_total_nw="850.00"),
        TradeDocumentPayload(doc_type="PL", stated_total_nw="850.51"),
        TradeDocumentPayload(doc_type="BL", stated_total_nw=None),
    ]
    assert _by_rule(evaluate_rules(fail, RuleEngineConfig()), "R16")[0].severity == "P0"

    single = [
        TradeDocumentPayload(doc_type="CI", stated_total_nw="850.00"),
        TradeDocumentPayload(doc_type="PL", stated_total_nw=None),
        TradeDocumentPayload(doc_type="BL", stated_total_nw=None),
    ]
    assert _by_rule(evaluate_rules(single, RuleEngineConfig()), "R16")[0].severity == "SKIPPED"


def test_u_rule_19_r17_cross_doc_cbm_p1_tolerance() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import RuleEngineConfig, TradeDocumentPayload

    ok = [
        TradeDocumentPayload(doc_type="CI", stated_total_cbm="12.40"),
        TradeDocumentPayload(doc_type="PL", stated_total_cbm="12.45"),
        TradeDocumentPayload(doc_type="BL", stated_total_cbm="12.42"),
    ]
    assert _by_rule(evaluate_rules(ok, RuleEngineConfig()), "R17")[0].severity == "PASS"

    warn = [
        TradeDocumentPayload(doc_type="PL", stated_total_cbm="12.40"),
        TradeDocumentPayload(doc_type="BL", stated_total_cbm="12.46"),
    ]
    assert _by_rule(evaluate_rules(warn, RuleEngineConfig()), "R17")[0].severity == "P1"


def test_u_rule_20_r18_pol_pod_normalization_and_mismatch() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import RuleEngineConfig, TradeDocumentPayload

    ok = [
        TradeDocumentPayload(doc_type="CI", pol="SHANGHAI, CHINA", pod="ROTTERDAM, NETHERLANDS"),
        TradeDocumentPayload(doc_type="BL", pol="CNSHA", pod="ROTTERDAM"),
    ]
    assert _by_rule(evaluate_rules(ok, RuleEngineConfig()), "R18")[0].severity == "PASS"

    pol_diff = [
        TradeDocumentPayload(doc_type="CI", pol="SHANGHAI", pod="ROTTERDAM"),
        TradeDocumentPayload(doc_type="BL", pol="NINGBO", pod="ROTTERDAM"),
    ]
    assert any(f.severity == "P0" and f.detail_json.get("port_field") == "POL" for f in _by_rule(evaluate_rules(pol_diff, RuleEngineConfig()), "R18"))

    pod_diff = [
        TradeDocumentPayload(doc_type="CI", pol="SHANGHAI", pod="ROTTERDAM"),
        TradeDocumentPayload(doc_type="LC", pol="SHANGHAI", pod="HAMBURG"),
    ]
    assert any(f.severity == "P0" and f.detail_json.get("port_field") == "POD" for f in _by_rule(evaluate_rules(pod_diff, RuleEngineConfig(trade_mode="LC")), "R18"))


def test_u_rule_21_r19_ucp600_general_description_allowed_contradiction_flagged() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import LineItem, RuleEngineConfig, TradeDocumentPayload

    ci = TradeDocumentPayload(
        doc_type="CI",
        line_items=[
            LineItem(line_no=1, description="MTR-24V: Brushless DC Motor 24V"),
            LineItem(line_no=2, description="MTR-48V: Brushless DC Motor 48V"),
        ],
    )
    pl_ok = TradeDocumentPayload(
        doc_type="PL",
        line_items=[
            LineItem(line_no=1, description="MTR-24V: Brushless DC Motor 24V"),
            LineItem(line_no=2, description="MTR-48V: Brushless DC Motor 48V"),
        ],
    )
    bl_gen = TradeDocumentPayload(doc_type="BL", goods_summary="ELECTRIC MOTORS")
    assert _by_rule(evaluate_rules([ci, pl_ok, bl_gen], RuleEngineConfig()), "R19")[0].severity == "PASS"

    ci2 = TradeDocumentPayload(doc_type="CI", line_items=[LineItem(line_no=1, description="SKU-A / Steel Bolts")])
    pl2 = TradeDocumentPayload(doc_type="PL", line_items=[LineItem(line_no=1, description="SKU-B / Copper Nuts")])
    assert any(f.severity == "P1" for f in _by_rule(evaluate_rules([ci2, pl2], RuleEngineConfig()), "R19"))

    bl_bad = TradeDocumentPayload(doc_type="BL", goods_summary="PLASTIC CHILDREN TOYS")
    assert any(f.severity == "P1" for f in _by_rule(evaluate_rules([ci, pl_ok, bl_bad], RuleEngineConfig()), "R19"))


def test_u_rule_22_r20_incoterms_and_freight_terms_consistency() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import RuleEngineConfig, TradeDocumentPayload

    ok = [
        TradeDocumentPayload(doc_type="CI", incoterms="FOB SHANGHAI"),
        TradeDocumentPayload(doc_type="BL", incoterms="FOB SHANGHAI", freight_terms="FREIGHT COLLECT"),
    ]
    assert _by_rule(evaluate_rules(ok, RuleEngineConfig()), "R20")[0].severity == "PASS"

    term_diff = [
        TradeDocumentPayload(doc_type="CI", incoterms="FOB SHANGHAI"),
        TradeDocumentPayload(doc_type="BL", incoterms="CIF ROTTERDAM", freight_terms="FREIGHT PREPAID"),
    ]
    assert any(f.severity == "P0" for f in _by_rule(evaluate_rules(term_diff, RuleEngineConfig()), "R20"))

    fob_prepaid = [
        TradeDocumentPayload(doc_type="CI", incoterms="FOB SHANGHAI"),
        TradeDocumentPayload(doc_type="BL", incoterms="FOB SHANGHAI", freight_terms="FREIGHT PREPAID"),
    ]
    assert any(f.severity == "P0" for f in _by_rule(evaluate_rules(fob_prepaid, RuleEngineConfig()), "R20"))

    cif_collect = [
        TradeDocumentPayload(doc_type="CI", incoterms="CIF ROTTERDAM"),
        TradeDocumentPayload(doc_type="BL", incoterms="CIF ROTTERDAM", freight_terms="FREIGHT COLLECT"),
    ]
    assert any(f.severity == "P0" for f in _by_rule(evaluate_rules(cif_collect, RuleEngineConfig()), "R20"))


def test_u_rule_23_r21_cross_doc_currency_strict_match() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import RuleEngineConfig, TradeDocumentPayload

    assert _by_rule(evaluate_rules([TradeDocumentPayload(doc_type="CI", currency="USD"), TradeDocumentPayload(doc_type="LC", currency="USD")], RuleEngineConfig(trade_mode="LC")), "R21")[0].severity == "PASS"
    assert _by_rule(evaluate_rules([TradeDocumentPayload(doc_type="CI", currency="USD"), TradeDocumentPayload(doc_type="LC", currency="EUR")], RuleEngineConfig(trade_mode="LC")), "R21")[0].severity == "P0"
    assert _by_rule(evaluate_rules([TradeDocumentPayload(doc_type="CI", currency="USD"), TradeDocumentPayload(doc_type="PO", currency="CNY")], RuleEngineConfig(trade_mode="TT")), "R21")[0].severity == "P0"


def test_u_rule_24_r22_shipping_marks_and_invoice_cross_ref() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import RuleEngineConfig, TradeDocumentPayload

    ok = [
        TradeDocumentPayload(doc_type="CI", invoice_no="INV-2026-001", shipping_marks="ACME / C/NO. 1-120"),
        TradeDocumentPayload(doc_type="PL", invoice_no="INV-2026-001", shipping_marks="ACME /  C/NO. 1-120"),
        TradeDocumentPayload(doc_type="BL", invoice_no="INV-2026-001", shipping_marks="ACME / C/NO. 1-120"),
    ]
    assert _by_rule(evaluate_rules(ok, RuleEngineConfig()), "R22")[0].severity == "PASS"

    mark_diff = [
        TradeDocumentPayload(doc_type="CI", invoice_no="INV-2026-001", shipping_marks="ACME-EU"),
        TradeDocumentPayload(doc_type="BL", invoice_no="INV-2026-001", shipping_marks="ACME-US"),
    ]
    assert any(f.severity == "P1" for f in _by_rule(evaluate_rules(mark_diff, RuleEngineConfig()), "R22"))

    inv_diff = [
        TradeDocumentPayload(doc_type="CI", invoice_no="INV-2026-001", shipping_marks="ACME"),
        TradeDocumentPayload(doc_type="PL", invoice_no="INV-2026-009", shipping_marks="ACME"),
    ]
    assert any(f.severity == "P1" for f in _by_rule(evaluate_rules(inv_diff, RuleEngineConfig()), "R22"))


# ─── U-RULE-25..29 Dual-Layer Entity Diff & Master Baseline ───


def test_u_rule_25_r23_35char_line_wrap_zero_red_noise() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import RuleEngineConfig, TradeDocumentPayload

    ci = TradeDocumentPayload(
        doc_type="CI",
        shipper="SHENZHEN PRECISION MOTOR MANUFACTURING CO., LTD.\nNO. 88 KEJI SOUTH ROAD, NANSHAN, SHENZHEN, CHINA",
    )
    bl = TradeDocumentPayload(
        doc_type="BL",
        shipper="SHENZHEN PRECISION MOTOR\nMANUFACTURING CO., LTD.\nNO. 88  KEJI SOUTH ROAD,\nNANSHAN, SHENZHEN, CHINA",
    )
    hits = _by_rule(evaluate_rules([ci, bl], RuleEngineConfig()), "R23")
    assert all(f.severity != "P0" for f in hits)
    assert any(f.severity == "INFO" and f.detail_json.get("diff_kind") == "LINE_WRAP_ONLY" for f in hits)


def test_u_rule_26_r23_r24_substantive_token_drift() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import RuleEngineConfig, TradeDocumentPayload

    ci1 = TradeDocumentPayload(doc_type="CI", consignee="APEX INDUSTRIAL IMPORTS PVT LTD, 42 HARBOUR ST, MUMBAI 400001")
    bl1 = TradeDocumentPayload(doc_type="BL", consignee="APEX INDUSTRIAL IMPORTS PRIVATE LIMITED, 42 HARBOUR ST, MUMBAI 400001")
    f1 = _by_rule(evaluate_rules([ci1, bl1], RuleEngineConfig()), "R24")[0]
    assert f1.severity == "P0" and f1.detail_json["diff_segments"]

    ci2 = TradeDocumentPayload(doc_type="CI", consignee="APEX INC., 42 HARBOUR ST, MUMBAI 400001")
    bl2 = TradeDocumentPayload(doc_type="BL", consignee="APEX LLC, 43 HARBOUR ST, MUMBAI 400002")
    f2 = _by_rule(evaluate_rules([ci2, bl2], RuleEngineConfig()), "R24")[0]
    assert f2.severity == "P0" and f2.detail_json["diff_segments"]

    ci3 = TradeDocumentPayload(doc_type="CI", shipper="NOVA CO LTD, NO. 88 KEJI RD")
    bl3 = TradeDocumentPayload(doc_type="BL", shipper="NOVA CO LTD, NO. 89 KEJI RD")
    f3 = _by_rule(evaluate_rules([ci3, bl3], RuleEngineConfig()), "R23")[0]
    assert f3.severity == "P0" and f3.detail_json["diff_segments"]


def test_u_rule_27_r24_master_party_baseline_catches_shared_drift() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import MasterPartyBaseline, RuleEngineConfig, TradeDocumentPayload

    ci = TradeDocumentPayload(doc_type="CI", consignee="APEX INDUSTRIAL IMPORTS PVT LTD, 42 HARBOUR ST, MUMBAI 400009")
    bl = TradeDocumentPayload(doc_type="BL", consignee="APEX INDUSTRIAL IMPORTS PVT LTD, 42 HARBOUR ST, MUMBAI 400009")
    baseline = MasterPartyBaseline(
        id="mp-1",
        workspace_id="ws-1",
        party_role="CONSIGNEE",
        canonical_name="APEX INDUSTRIAL IMPORTS PVT LTD",
        canonical_address="42 HARBOUR ST, MUMBAI 400001",
        source="MANUAL",
    )
    hits = _by_rule(evaluate_rules([ci, bl], RuleEngineConfig(master_parties=[baseline])), "R24")
    assert any(f.severity == "P0" and f.detail_json.get("baseline_source") == "MASTER_PARTY" for f in hits)


def test_u_rule_28_r25_notify_party_same_as_consignee() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import RuleEngineConfig, TradeDocumentPayload

    ok = [
        TradeDocumentPayload(doc_type="CI", consignee="APEX IMPORTS PVT LTD, 42 HARBOUR ST", notify_party="APEX IMPORTS PVT LTD, 42 HARBOUR ST"),
        TradeDocumentPayload(doc_type="BL", consignee="APEX IMPORTS PVT LTD, 42 HARBOUR ST", notify_party="Same as consignee."),
    ]
    assert _by_rule(evaluate_rules(ok, RuleEngineConfig()), "R25")[0].severity == "PASS"

    phone_diff = [
        TradeDocumentPayload(doc_type="CI", notify_party="APEX IMPORTS, TEL +91-22-1234"),
        TradeDocumentPayload(doc_type="BL", notify_party="APEX IMPORTS, TEL +91-22-9999"),
    ]
    assert _by_rule(evaluate_rules(phone_diff, RuleEngineConfig()), "R25")[0].severity == "P0"

    third_party = [
        TradeDocumentPayload(doc_type="CI", consignee="APEX IMPORTS PVT LTD", notify_party="DHL GLOBAL FORWARDING"),
        TradeDocumentPayload(doc_type="BL", consignee="APEX IMPORTS PVT LTD", notify_party="SAME AS CONSIGNEE"),
    ]
    assert _by_rule(evaluate_rules(third_party, RuleEngineConfig()), "R25")[0].severity == "P0"


def test_u_rule_29_r26_lc_no_strict_char_diff_0_O_1_I() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import RuleEngineConfig, TradeDocumentPayload

    ok = [
        TradeDocumentPayload(doc_type="LC", lc_no="LC20260O1I88"),
        TradeDocumentPayload(doc_type="CI", lc_no="LC20260O1I88"),
        TradeDocumentPayload(doc_type="BL", lc_no="LC20260O1I88"),
    ]
    assert _by_rule(evaluate_rules(ok, RuleEngineConfig(trade_mode="LC")), "R26")[0].severity == "PASS"

    d1 = [
        TradeDocumentPayload(doc_type="LC", lc_no="LC2026001188"),
        TradeDocumentPayload(doc_type="BL", lc_no="LC20260O1188"),
    ]
    f1 = _by_rule(evaluate_rules(d1, RuleEngineConfig(trade_mode="LC")), "R26")[0]
    assert f1.severity == "P0" and f1.detail_json["char_diffs"]

    d2 = [
        TradeDocumentPayload(doc_type="LC", lc_no="LC2026001188"),
        TradeDocumentPayload(doc_type="CI", lc_no="LC2026001I88"),
    ]
    f2 = _by_rule(evaluate_rules(d2, RuleEngineConfig(trade_mode="LC")), "R26")[0]
    assert f2.severity == "P0" and f2.detail_json["char_diffs"]


# ─── U-RULE-30..33 Date Inequalities & UCP 600 ───


def test_u_rule_30_r27_invoice_after_onboard_p1_waivable_not_p0() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import RuleEngineConfig, TradeDocumentPayload

    assert _by_rule(evaluate_rules([TradeDocumentPayload(doc_type="CI", invoice_date="2026-12-08"), TradeDocumentPayload(doc_type="BL", on_board_date="2026-12-10")], RuleEngineConfig()), "R27")[0].severity == "PASS"
    assert _by_rule(evaluate_rules([TradeDocumentPayload(doc_type="CI", invoice_date="2026-12-10"), TradeDocumentPayload(doc_type="BL", on_board_date="2026-12-10")], RuleEngineConfig()), "R27")[0].severity == "PASS"

    f = _by_rule(evaluate_rules([TradeDocumentPayload(doc_type="CI", invoice_date="2026-12-12"), TradeDocumentPayload(doc_type="BL", on_board_date="2026-12-10")], RuleEngineConfig()), "R27")[0]
    assert f.severity == "P1" and f.waivable is True


def test_u_rule_31_r28_onboard_le_lc_latest_multiformat() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import RuleEngineConfig, TradeDocumentPayload

    lc = TradeDocumentPayload(doc_type="LC", latest_shipment_date="15 DEC 2026")
    assert _by_rule(evaluate_rules([TradeDocumentPayload(doc_type="BL", on_board_date="2026-12-15"), lc], RuleEngineConfig(trade_mode="LC")), "R28")[0].severity == "PASS"
    fail = _by_rule(evaluate_rules([TradeDocumentPayload(doc_type="BL", on_board_date="16/12/2026"), lc], RuleEngineConfig(trade_mode="LC")), "R28")[0]
    assert fail.severity == "P0" and fail.detail_json["late_days"] == 1


def test_u_rule_32_r29_lc_expiry_and_presentation_window() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import RuleEngineConfig, TradeDocumentPayload

    lc1 = TradeDocumentPayload(doc_type="LC", expiry_date="2026-12-31")
    bl1 = TradeDocumentPayload(doc_type="BL", on_board_date="2026-12-01")
    assert _by_rule(evaluate_rules([bl1, lc1], RuleEngineConfig(trade_mode="LC", presentation_date=datetime.date(2026, 12, 22))), "R29")[0].severity == "PASS"
    assert _by_rule(evaluate_rules([bl1, lc1], RuleEngineConfig(trade_mode="LC", presentation_date=datetime.date(2026, 12, 23))), "R29")[0].severity == "P0"

    lc2 = TradeDocumentPayload(doc_type="LC", expiry_date="2026-12-15")
    assert _by_rule(evaluate_rules([bl1, lc2], RuleEngineConfig(trade_mode="LC", presentation_date=datetime.date(2026, 12, 16))), "R29")[0].severity == "P0"

    bl3 = TradeDocumentPayload(doc_type="BL", on_board_date="2027-01-01")
    assert _by_rule(evaluate_rules([bl3, lc1], RuleEngineConfig(trade_mode="LC", presentation_date=datetime.date(2026, 12, 20))), "R29")[0].severity == "P0"

    lc4 = TradeDocumentPayload(doc_type="LC", expiry_date="2026-12-31", presentation_days=15)
    assert _by_rule(evaluate_rules([bl1, lc4], RuleEngineConfig(trade_mode="LC", presentation_date=datetime.date(2026, 12, 17))), "R29")[0].severity == "P0"


def test_u_rule_33_r30_antedated_bl_future_30d_and_year_typo() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import RuleEngineConfig, TradeDocumentPayload

    cfg = RuleEngineConfig(reference_date=datetime.date(2026, 12, 14))
    ok = [
        TradeDocumentPayload(doc_type="CI", invoice_date="2027-01-13"),
        TradeDocumentPayload(doc_type="BL", on_board_date="2026-12-10", issue_date="2026-12-10"),
    ]
    assert _by_rule(evaluate_rules(ok, cfg), "R30")[0].severity == "PASS"

    ante = [TradeDocumentPayload(doc_type="BL", on_board_date="2026-12-10", issue_date="2026-12-09")]
    assert any(f.severity == "P1" for f in _by_rule(evaluate_rules(ante, cfg), "R30"))

    fut = [TradeDocumentPayload(doc_type="CI", invoice_date="2027-01-14")]
    assert any(f.severity == "P1" for f in _by_rule(evaluate_rules(fut, cfg), "R30"))

    new_year = [
        TradeDocumentPayload(doc_type="CI", invoice_date="2025-01-05"),
        TradeDocumentPayload(doc_type="PL", packing_date="2026-01-05"),
        TradeDocumentPayload(doc_type="BL", on_board_date="2026-01-05", issue_date="2026-01-05"),
    ]
    assert any(f.severity == "P1" for f in _by_rule(evaluate_rules(new_year, RuleEngineConfig(reference_date=datetime.date(2026, 1, 5))), "R30"))


# ─── U-RULE-34..41 Orchestration, Cascade, Security, L2, Concurrency, Edge ───


def test_u_rule_34_missing_optional_docs_skipped_and_clean_tt_pass() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import RuleEngineConfig

    res = evaluate_rules(_clean_tt_docs(), RuleEngineConfig(trade_mode="TT", reference_date=datetime.date(2026, 12, 14)))
    assert res.overall_status == "PASS"
    assert res.p0_count == 0 and res.p1_count == 0
    seen_rules = {f.rule_id for f in res.findings}
    assert seen_rules == {f"R{i:02d}" for i in range(1, 31)}
    for r in ("R08", "R21", "R26", "R28", "R29"):
        f = _by_rule(res, r)[0]
        assert f.severity == "SKIPPED"


def test_u_rule_35_cascade_folding_gt_5_threshold() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import LineItem, RuleEngineConfig, TradeDocumentPayload

    def _run(n: int) -> Any:
        ci = TradeDocumentPayload(
            doc_type="CI",
            currency="USD",
            line_items=[LineItem(line_no=i, qty="10", unit_price="5.00", line_total="99.00", anchors={"row": _pdf_anchor(1, 0.1)}) for i in range(1, n + 1)],
        )
        res = evaluate_rules([ci], RuleEngineConfig())
        return next(g for g in res.groups if g.rule_id == "R01")

    g5 = _run(5)
    assert g5.collapsed is False and g5.hit_count == 5 and len(g5.children) == 5

    g6 = _run(6)
    assert g6.collapsed is True and g6.hit_count == 6 and g6.hint_key == "SUGGEST_CALIBRATE_COLUMN_MAPPING" and len(g6.children) == 6

    g12 = _run(12)
    assert g12.collapsed is True and g12.hit_count == 12 and len(g12.children) == 12


def test_u_rule_36_malformed_nan_inf_xss_sqli_zero_crash() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import LineItem, RuleEngineConfig, TradeDocumentPayload

    empty = [TradeDocumentPayload(doc_type="CI"), TradeDocumentPayload(doc_type="PL")]
    r_empty = evaluate_rules(empty, RuleEngineConfig())
    assert r_empty.findings

    bad_nums = TradeDocumentPayload(
        doc_type="CI",
        currency="USD",
        stated_grand_total="NaN",
        charges="Infinity",
        discounts="-Infinity",
        line_items=[LineItem(line_no=1, qty="N/A", unit_price="$1,250.50abc", line_total="Infinity")],
    )
    r_bad = evaluate_rules([bad_nums], RuleEngineConfig())
    assert any(f.severity == "P0" for f in r_bad.findings)

    xss_sqli = [
        TradeDocumentPayload(doc_type="CI", shipper="<script>alert(1)</script>", consignee="'; DROP TABLE rule_findings;--"),
        TradeDocumentPayload(doc_type="BL", shipper="NORMAL SHIPPER", consignee="NORMAL CONSIGNEE"),
    ]
    r_inj = evaluate_rules(xss_sqli, RuleEngineConfig())
    assert any(f.rule_id == "R23" and f.severity == "P0" for f in r_inj.findings)
    assert any(f.rule_id == "R24" and f.severity == "P0" for f in r_inj.findings)


def test_u_rule_37_fail_closed_invalid_config_and_resolution_transitions() -> None:
    from trade_domain.rules import evaluate_rules, validate_finding_resolution
    from trade_domain.schemas import DomainValidationError, RuleEngineConfig, RuleFindingRecord, TradeDocumentPayload

    with pytest.raises((DomainValidationError, ValueError)):
        evaluate_rules([], RuleEngineConfig(trade_mode="OPEN_ACCOUNT"))  # type: ignore[arg-type]

    with pytest.raises((DomainValidationError, ValueError)):
        evaluate_rules([], RuleEngineConfig(trade_mode="LC", lc_tolerance_pct=Decimal("-0.05")))

    with pytest.raises((DomainValidationError, ValueError)):
        evaluate_rules([], RuleEngineConfig(trade_mode="LC", lc_tolerance_pct=Decimal("0.80")))

    p0_finding = RuleFindingRecord(
        rule_id="R14", category="CROSS_DOC", severity="P0", status="OPEN", title_key="rule.R14.cartons_mismatch", waivable=False, source_doc_types=["CI", "BL"]
    )
    with pytest.raises(DomainValidationError):
        validate_finding_resolution(p0_finding, mode="WAIVE", target_doc_type="CI")

    confirmed_bl = RuleFindingRecord(
        rule_id="R24", category="ENTITY_DIFF", severity="P0", status="CONFIRMED_DEFECT", title_key="rule.R24.consignee_drift", waivable=False, source_doc_types=["CI", "BL"]
    )
    with pytest.raises(DomainValidationError):
        validate_finding_resolution(confirmed_bl, mode="PARSER_FIX", target_doc_type="BL")


def test_u_rule_38_partial_skipped_doc_and_l2_ocr_review_propagation() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import LineItem, RuleEngineConfig, TradeDocumentPayload

    ci = TradeDocumentPayload(
        doc_type="CI",
        currency="USD",
        invoice_date="2026-12-08",
        stated_total_cartons="100",
        line_items=[LineItem(line_no=1, qty="10", unit_price="10.00", line_total="150.00")],
    )
    pl = TradeDocumentPayload(doc_type="PL", stated_total_cartons="100")
    bl_skip = TradeDocumentPayload(doc_type="BL", parse_tier="SKIPPED")

    res_skip = evaluate_rules([ci, pl, bl_skip], RuleEngineConfig())
    assert any(f.rule_id == "R01" and f.severity == "P0" for f in res_skip.findings)
    assert _by_rule(res_skip, "R27")[0].severity == "SKIPPED"

    bl_l2 = TradeDocumentPayload(
        doc_type="BL",
        parse_tier="L2",
        stated_total_cartons="105",
        sources={"stated_total_cartons": "L2_OCR"},
        confidence={"stated_total_cartons": 0.82},
    )
    res_l2 = evaluate_rules([ci, pl, bl_l2], RuleEngineConfig())
    r14 = _by_rule(res_l2, "R14")[0]
    assert r14.severity == "P0" and r14.requires_human_review is True
    assert r14.detail_json.get("l2_min_confidence") == pytest.approx(0.82)


def test_u_rule_39_35sku_concurrency_idempotency_and_anchors() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import LineItem, RuleEngineConfig, TradeDocumentPayload

    def _build_35sku(idx: int) -> tuple[list[TradeDocumentPayload], RuleEngineConfig]:
        ci_items = []
        pl_items = []
        total = Decimal("0")
        for i in range(1, 36):
            qty = Decimal(100 + i * 10)
            up = Decimal("5.50")
            lt = qty * up + (Decimal("0.10") if i == 22 else Decimal("0"))
            total += lt
            ci_items.append(
                LineItem(
                    line_no=i,
                    hs_code=f"3926.90.{10 + i}",
                    description=f"Component SKU-{i:03d}",
                    qty=str(qty),
                    unit_price=str(up),
                    line_total=str(lt),
                    cartons="4",
                    anchors={"line_total": _pdf_anchor(2 if i >= 20 else 1, 0.2)},
                )
            )
            pl_items.append(
                LineItem(
                    line_no=i,
                    hs_code=f"3926.90.{10 + i}",
                    description=f"Component SKU-{i:03d}",
                    qty=str(qty),
                    cartons="4",
                    nw="20.0",
                    gw="22.0",
                    cbm="0.30",
                    anchors={"row": _xl_anchor(i + 3, 6, "PL")},
                )
            )
        ci = TradeDocumentPayload(doc_type="CI", currency="USD", stated_grand_total=str(total), stated_total_cartons="140", line_items=ci_items)
        pl = TradeDocumentPayload(doc_type="PL", stated_total_cartons="140", stated_total_nw="700.0", stated_total_gw="770.0", stated_total_cbm="10.50", line_items=pl_items)
        cfg = RuleEngineConfig(trade_mode="LC" if idx % 2 else "TT", lc_tolerance_pct=Decimal("0.05") if idx % 2 else Decimal("0"), reference_date=datetime.date(2026, 12, 14))
        return [ci, pl], cfg

    t0 = time.perf_counter()
    docs0, cfg0 = _build_35sku(0)
    run1 = evaluate_rules(docs0, cfg0)
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert elapsed_ms < 200.0
    run2 = evaluate_rules(docs0, cfg0)
    assert run1.model_dump_json() == run2.model_dump_json()

    r01_22 = [f for f in _by_rule(run1, "R01") if f.severity == "P0"]
    assert len(r01_22) == 1 and r01_22[0].anchors_json[0]["page"] == 2

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(lambda k: evaluate_rules(*_build_35sku(k)), i) for i in range(20)]
        outs = [f.result() for f in futs]
    assert all(len([x for x in _by_rule(o, "R01") if x.severity == "P0"]) == 1 for o in outs)


def test_u_rule_40_ambiguous_date_and_timezone_invariance() -> None:
    from trade_domain.normalizers import parse_trade_date
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import RuleEngineConfig, TradeDocumentPayload

    amb = parse_trade_date("04/05/2026")
    assert amb.ambiguous is True

    lc = TradeDocumentPayload(doc_type="LC", latest_shipment_date="2026-12-15")
    bl = TradeDocumentPayload(doc_type="BL", on_board_date="2026-12-15")
    orig_tz = os.environ.get("TZ")
    try:
        for tz in ("UTC-8", "UTC+0", "UTC+8"):
            os.environ["TZ"] = tz
            res = evaluate_rules([bl, lc], RuleEngineConfig(trade_mode="LC"))
            assert _by_rule(res, "R28")[0].severity == "PASS"
    finally:
        if orig_tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = orig_tz


def test_u_rule_41_long_text_diff_anti_redos_and_bilingual_keys() -> None:
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import RuleEngineConfig, TradeDocumentPayload

    base = ("PRECISION INDUSTRIAL MANUFACTURING CO., LTD. / " + ("-., " * 20)) * 12
    assert len(base) > 1200
    ci = TradeDocumentPayload(doc_type="CI", consignee=base + " ZIP 400001")
    bl = TradeDocumentPayload(doc_type="BL", consignee=base + " ZIP 400002")

    t0 = time.perf_counter()
    res = evaluate_rules([ci, bl], RuleEngineConfig())
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert elapsed_ms < 50.0
    r24 = _by_rule(res, "R24")[0]
    assert r24.severity == "P0" and r24.title_key.startswith("rule.R24.")
    assert all(f.title_key.startswith(f"rule.{f.rule_id}.") and f.category for f in res.findings)


# ─── Bonus Golden End-to-End Domain Mapper Verification ───


def test_golden_fixtures_mapper_and_30_rules_end_to_end() -> None:
    """Real golden PDF + XLSX files through doc_core -> trade_domain.mapper -> evaluate_rules."""
    from trade_domain.mapper import map_parsed_document
    from trade_domain.rules import evaluate_rules
    from trade_domain.schemas import RuleEngineConfig

    def _run_case(case_dir: str, mapping: list[tuple[str, str]], trade_mode: str = "TT") -> Any:
        payloads = []
        for fname, dtype in mapping:
            raw = (GOLDEN_ROOT / case_dir / fname).read_bytes()
            parsed = parse_document(raw, fname)
            assert parsed is not None
            payloads.append(map_parsed_document(parsed, doc_type=dtype))
        return evaluate_rules(payloads, RuleEngineConfig(trade_mode=trade_mode, reference_date=datetime.date(2026, 12, 14)))  # type: ignore[arg-type]

    # Case 01: Clean T/T -> 0 errors
    r1 = _run_case("case_01_clean_tt", [("CI_2026_001.pdf", "CI"), ("PL_2026_001.xlsx", "PL"), ("Draft_BL_2026_001.pdf", "BL")])
    assert r1.overall_status == "PASS" and r1.p0_count == 0 and r1.p1_count == 0

    # Case 02: R01 ($50) + R09 (420.5 > 410) + R14 (120 vs 122)
    r2 = _run_case("case_02_math_and_weight_trap", [("CI_2026_002.pdf", "CI"), ("PL_2026_002.xlsx", "PL"), ("Draft_BL_2026_002.pdf", "BL")])
    hit2 = {f.rule_id for f in r2.findings if f.severity in ("P0", "P1")}
    assert {"R01", "R09", "R14"}.issubset(hit2)

    # Case 03: R20 + R24 + R27 (P1) + R28 (P0)
    r3 = _run_case(
        "case_03_lc_entity_date_drift",
        [("CI_2026_003.pdf", "CI"), ("PL_2026_003.xlsx", "PL"), ("Draft_BL_2026_003.pdf", "BL"), ("LC_MT700_2026_003.pdf", "LC")],
        trade_mode="LC",
    )
    hit3 = {f.rule_id: f.severity for f in r3.findings if f.severity in ("P0", "P1")}
    assert hit3.get("R20") == "P0"
    assert hit3.get("R24") == "P0"
    assert hit3.get("R27") == "P1"
    assert hit3.get("R28") == "P0"

    # Case 04: 35-SKU multi-page subtle $0.10 trap on line 22
    r4 = _run_case("case_04_multipage_complex", [("CI_2026_004_MultiPage.pdf", "CI"), ("PL_2026_004_MultiPage.xlsx", "PL"), ("Draft_BL_2026_004.pdf", "BL")])
    r4_p0 = [f for f in r4.findings if f.severity == "P0"]
    assert any(f.rule_id == "R01" and Decimal(f.detail_json["diff"]) == Decimal("0.10") for f in r4_p0)


def test_amendment_three_modes_and_whitelabel() -> None:
    from trade_domain.amendment import generate_amendment_notice

    findings = [
        {"rule_id": "R01", "severity": "P0", "status": "RESOLVED_PARSER", "detail_json": {"summary": "Parser typo fixed"}},
        {"rule_id": "R24", "severity": "P0", "status": "CONFIRMED_DEFECT", "detail_json": {"summary": "Consignee Pvt Ltd vs Private Limited"}},
        {"rule_id": "R27", "severity": "P1", "status": "WAIVED", "detail_json": {"summary": "Waived UCP 600"}},
    ]
    en_free = generate_amendment_notice(shipment_ref="INV-2026-003", findings=findings, lang="en", plan_tier="FREE")
    assert en_free["item_count"] == 1
    assert "R24" in en_free["text"] and "R01" not in en_free["text"] and "R27" not in en_free["text"]
    assert "Generated by TradeDocGuard" in en_free["text"]

    zh_wl = generate_amendment_notice(shipment_ref="INV-2026-003", findings=findings, lang="zh", plan_tier="FORWARDER")
    assert zh_wl["white_label"] is True and "Generated by TradeDocGuard" not in zh_wl["text"]
    assert "单证勘误" in zh_wl["text"]

    bi = generate_amendment_notice(shipment_ref="INV-2026-003", findings=[], lang="bilingual", plan_tier="EXPORTER")
    assert bi["item_count"] == 0 and "No open document defects" in bi["text"]


def test_draft_pdf_export_watermark_human_gate_and_ssrf_firewall() -> None:
    import io
    from pypdf import PdfReader
    from trade_domain.pdf_export import DRAFT_WATERMARK_TEXT, render_draft_pdf, safe_url_fetcher
    from trade_domain.schemas import DomainValidationError, SecurityBlockedURLError

    with pytest.raises(DomainValidationError):
        render_draft_pdf(doc_type="CI", shipment_ref="INV-1", payload={}, human_verified=False)

    for evil_url in ("file:///etc/passwd", "http://169.254.169.254/latest/meta-data/", "https://evil.example/x.png"):
        with pytest.raises(SecurityBlockedURLError):
            safe_url_fetcher(evil_url)

    with pytest.raises(SecurityBlockedURLError):
        render_draft_pdf(
            doc_type="CI",
            shipment_ref="INV-1",
            payload={"consignee": '<img src="file:///etc/passwd">'},
            human_verified=True,
        )

    pdf_bytes = render_draft_pdf(
        doc_type="CI",
        shipment_ref="INV-2026-001",
        payload={
            "shipper": "NOVA TECH <SAFE & CO>",
            "consignee": "HARBORLINE GMBH",
            "line_items": [{"line_no": 1, "hs_code": "8504.40.99", "description": "DC Power Supply", "qty": "500", "unit_price": "22.50", "line_total": "11250.00", "cartons": "50"}],
            "stated_grand_total": "11250.00",
            "stated_total_cartons": "50",
        },
        human_verified=True,
    )
    assert pdf_bytes.startswith(b"%PDF-")
    extracted = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf_bytes)).pages)
    assert DRAFT_WATERMARK_TEXT in extracted
    assert "INV-2026-001" in extracted

    pl_bytes = render_draft_pdf(doc_type="PL", shipment_ref="PL-2026-001", payload={"line_items": []}, human_verified=True, white_label=True)
    assert pl_bytes.startswith(b"%PDF-")

