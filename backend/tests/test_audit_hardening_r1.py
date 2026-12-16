"""Comprehensive Round-1 Audit Hardening RED->GREEN Verification Suite (P0-02 through P0-15 & P1-13..P1-24).

Tests every backend P0/P1 finding against real SQLite WAL DB, real PDF/Excel parsers, real ReportLab + pdfplumber
readback, real maintenance lockfile/heartbeat/purge/recovery, and real FastAPI endpoints.
"""

from __future__ import annotations

import asyncio
import datetime
import io
from pathlib import Path
from typing import Any

import openpyxl
import pdfplumber
import pytest
from reportlab.pdfgen import canvas
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.attributes import flag_modified

from app.config import Settings, set_clock_provider, settings
from app.main import create_app
from app.maintenance import HEARTBEAT_FILENAME, run_maintenance_cycle
from app.models import (
    AuditRun,
    ExtractedPayload,
    RuleFinding,
    SubscriptionQuota,
    UpgradeReservation,
    UploadedDocument,
    WipeReceiptLog,
)
from app.services.quota_service import apply_plan_upgrade
from tests.conftest import GOLDEN_ROOT, AuthedClient, register_user, upload_golden_case


def _make_unreadable_memo_pdf() -> bytes:
    """Create a text-layer PDF that passes L1 ingestion gate but contains zero structured invoice rows or totals."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 720, "INTERNAL SHIPPING MEMO")
    c.drawString(72, 700, "Please check with warehouse before Friday regarding pallet labels.")
    c.drawString(72, 680, "No commercial figures or tabular records are included in this note.")
    c.save()
    return buf.getvalue()


def _make_ambiguous_date_ci_xlsx(date_str: str = "04/05/2026") -> bytes:
    """Create a clean Excel Commercial Invoice whose invoice_date is ambiguous DD/MM vs MM/DD."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Commercial Invoice"
    ws.append(["COMMERCIAL INVOICE"])
    ws.append(["Invoice No", "INV-AMB-001", "Invoice Date", date_str])
    ws.append(["Shipper", "SHANGHAI PRECISION CO., LTD."])
    ws.append(["Consignee", "PACIFIC BUYER LLC"])
    ws.append(["Currency", "USD", "Incoterms", "FOB SHANGHAI"])
    ws.append([])
    ws.append(["Line", "HS Code", "Description", "Qty (PCS)", "Unit Price", "Amount", "Cartons"])
    ws.append([1, "8504.40.99", "Industrial Power Supply", 100, 15.0, 1500.0, 10])
    ws.append(["TOTAL", "", "", 100, "", 1500.0, 10])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_cbm_mismatch_pl_xlsx(cbm_total: float = 9.80) -> bytes:
    """Create a Packing List matching Case 02 except CBM is deliberately 9.80 to trigger R17."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Packing List"
    ws.append(["PACKING LIST"])
    ws.append(["Invoice No", "INV-CBM-001", "Packing Date", "2026-12-09"])
    ws.append(["Shipper", "NINGBO PRECISION FASTENERS CO., LTD."])
    ws.append(["Consignee", "PACIFIC BUILD SUPPLY LLC"])
    ws.append(["Port of Loading", "NINGBO, CHINA", "Port of Discharge", "LONG BEACH, USA"])
    ws.append(["Shipping Marks", "PBS-2026-002"])
    ws.append([])
    ws.append(["Line", "HS Code", "Description", "Qty (PCS)", "Cartons", "Net Weight (kg)", "Gross Weight (kg)", "Volume (CBM)"])
    ws.append([1, "7318.15.00", "Hex Bolt M10", 1250, 100, 400.0, 440.0, cbm_total])
    ws.append(["TOTAL", "", "", 1250, 100, 400.0, 440.0, cbm_total])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_multi_row_inverted_weight_pl(rows: int = 6) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Packing List"
    ws.append(["PACKING LIST"])
    ws.append(["Invoice No", "INV-CAL-001", "Packing Date", "2026-12-09"])
    ws.append(["Shipper", "TEST SHIPPER CO., LTD."])
    ws.append(["Consignee", "TEST BUYER LLC"])
    ws.append(["Port of Loading", "SHANGHAI", "Port of Discharge", "HAMBURG"])
    ws.append(["Shipping Marks", "CAL-001"])
    ws.append([])
    ws.append(["Line", "HS Code", "Description", "Qty (PCS)", "Cartons", "Net Weight (kg)", "Gross Weight (kg)", "Volume (CBM)"])
    for i in range(1, rows + 1):
        ws.append([i, "8504.40.99", f"Motor Unit {i}", 100, 10, 120.0, 100.0, 1.0])
    ws.append(["TOTAL", "", "", rows * 100, rows * 10, rows * 120.0, rows * 100.0, float(rows)])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ─── P0-02: Unreadable document never PASSes & auto-refunds quota ───


def test_p0_02_unreadable_document_review_required_and_auto_quota_refund(isolated_app: Any) -> None:
    ac, _ = register_user(isolated_app, email="p002@test.com")
    try:
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        up = ac.post(
            f"/api/v1/audits/{aid}/documents",
            files={"file": ("memo_no_table.pdf", _make_unreadable_memo_pdf(), "application/pdf")},
            data={"doc_type": "CI"},
        )
        assert up.status_code == 201, up.text

        run_r = ac.post(f"/api/v1/audits/{aid}/run")
        assert run_r.status_code == 200, run_r.text
        detail = run_r.json()
        # NEVER AUDITED_PASS!
        assert detail["status"] == "AUDITED_WARN"
        assert detail["summary"]["audit_outcome"] == "REVIEW_REQUIRED"
        assert detail["summary"]["coverage_status"] == "UNREADABLE"
        assert detail["summary"]["quota_refunded"] is True
        assert any(f["rule_id"] == "R00" for f in detail["findings"])
        assert any(g["rule_id"] == "R00" for g in detail["groups"])

        # Quota MUST be automatically refunded back to 0!
        quota = ac.get("/api/v1/settings/quota").json()
        assert quota["audits_used"] == 0
    finally:
        ac.close()


# ─── P0-03: Strict server-generated correction targets (R17 -> total_cbm, R09 -> NW/GW, zero stated_grand_total fallback) ───


def test_p0_03_strict_correction_targets_r17_r09_and_reject_unrelated_fields(isolated_app: Any) -> None:
    ac, reg = register_user(isolated_app, email="p003@test.com")
    wid = reg["user"]["workspace"]["id"]
    try:
        # Build shipment with CI (6.30 CBM) + PL (9.80 CBM) -> triggers real R17!
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        d_ci = upload_golden_case(ac, aid, "case_02_math_and_weight_trap", [("CI_2026_002.pdf", "CI")])[0]
        d_pl = ac.post(
            f"/api/v1/audits/{aid}/documents",
            files={"file": ("pl_cbm_mismatch.xlsx", _make_cbm_mismatch_pl_xlsx(9.80), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"doc_type": "PL"},
        ).json()
        d_bl = upload_golden_case(ac, aid, "case_02_math_and_weight_trap", [("Draft_BL_2026_002.pdf", "BL")])[0]

        det = ac.post(f"/api/v1/audits/{aid}/run").json()
        r17 = next(f for f in det["findings"] if f["rule_id"] == "R17" and f["severity"] == "P1")

        # Verify Shared API Contract: summary_en/summary_zh + enriched document_id on correction_targets AND anchors
        assert r17["summary_en"] and r17["summary_zh"]
        targets = r17["detail"]["correction_targets"]
        assert any(t["doc_type"] == "PL" and t["document_id"] == d_pl["id"] and t["editable"] is True for t in targets)
        assert any(t["doc_type"] == "BL" and t["document_id"] == d_bl["id"] and t["editable"] is False for t in targets)
        assert all(a.get("document_id") in (d_ci["id"], d_pl["id"], d_bl["id"]) for a in r17["anchors"])

        # Attempting to target stated_grand_total on R17 MUST be rejected 422 INVALID_CORRECTION_TARGET!
        bad_field = ac.patch(
            f"/api/v1/audits/{aid}/findings/{r17['id']}",
            json={
                "action": "RESOLVE_PARSER",
                "target_doc_id": d_pl["id"],
                "field_path": "stated_grand_total",
                "corrected_value": "6.30",
                "expected_revision": det["revision"],
            },
        )
        assert bad_field.status_code == 422 and bad_field.json()["detail"]["code"] == "INVALID_CORRECTION_TARGET"

        # Targeting external BL MUST be rejected 422 EXTERNAL_DOC_READONLY!
        bad_ext = ac.patch(
            f"/api/v1/audits/{aid}/findings/{r17['id']}",
            json={
                "action": "RESOLVE_PARSER",
                "target_doc_id": d_bl["id"],
                "field_path": "total_cbm",
                "corrected_value": "9.80",
                "expected_revision": det["revision"],
            },
        )
        assert bad_ext.status_code == 422 and bad_ext.json()["detail"]["code"] == "EXTERNAL_DOC_READONLY"

        # Valid R17 correction using field_path alias 'total_cbm' updates ONLY stated_total_cbm, NEVER stated_grand_total!
        ok_r17 = ac.patch(
            f"/api/v1/audits/{aid}/findings/{r17['id']}",
            json={
                "action": "RESOLVE_PARSER",
                "target_doc_id": d_pl["id"],
                "field_path": "total_cbm",
                "corrected_value": "6.30",
                "expected_revision": det["revision"],
            },
        )
        assert ok_r17.status_code == 200, ok_r17.text
        after = ok_r17.json()
        assert any(f["rule_id"] == "R17" and f["severity"] == "PASS" and f["status"] == "RESOLVED_PARSER" for f in after["findings"])

        db = isolated_app.state.session_factory()
        try:
            db.info["workspace_id"] = wid
            ep_pl = db.execute(select(ExtractedPayload).where(ExtractedPayload.document_id == d_pl["id"])).scalars().first()
            assert ep_pl is not None
            assert ep_pl.parser_overrides_json.get("stated_total_cbm") == "6.30"
            assert "stated_grand_total" not in ep_pl.parser_overrides_json
        finally:
            db.close()

        # Also test R09 explicit NW vs GW target requirement on Case 02
        aid2 = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        _, d_pl2, _ = upload_golden_case(
            ac, aid2, "case_02_math_and_weight_trap", [("CI_2026_002.pdf", "CI"), ("PL_2026_002.xlsx", "PL"), ("Draft_BL_2026_002.pdf", "BL")]
        )
        det2 = ac.post(f"/api/v1/audits/{aid2}/run").json()
        r09 = next(f for f in det2["findings"] if f["rule_id"] == "R09" and f["severity"] == "P0")

        # Omitting field_path on R09 (which has BOTH nw and gw targets) MUST be rejected 422!
        ambig_r09 = ac.patch(
            f"/api/v1/audits/{aid2}/findings/{r09['id']}",
            json={"action": "RESOLVE_PARSER", "target_doc_id": d_pl2["id"], "corrected_value": "430.0"},
        )
        assert ambig_r09.status_code == 422 and ambig_r09.json()["detail"]["code"] == "INVALID_CORRECTION_TARGET"

        # Explicitly selecting gross_weight updates GW (not NW!) and clears R09
        fix_gw = ac.patch(
            f"/api/v1/audits/{aid2}/findings/{r09['id']}",
            json={
                "action": "RESOLVE_PARSER",
                "target_doc_id": d_pl2["id"],
                "field_path": "gross_weight",
                "corrected_value": "430.0",
                "expected_revision": det2["revision"],
            },
        )
        assert fix_gw.status_code == 200, fix_gw.text
        assert any(f["rule_id"] == "R09" and f["severity"] == "PASS" for f in fix_gw.json()["findings"])
    finally:
        ac.close()


# ─── P0-04 & P0-13: Authoritative effective document in Draft PDF ($18,500 + $23,700 + 上海甲公司) & disputed masters ───


def test_p0_04_effective_draft_pdf_readback_cjk_missing_doc_and_disputed_masters(isolated_app: Any) -> None:
    ac, reg = register_user(isolated_app, email="p004@test.com")
    wid = reg["user"]["workspace"]["id"]
    try:
        # Part A: Correct CI line 1 from $18,550 to $18,500 AND inject Chinese company name 上海甲公司 -> verify PDF readback!
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        d_ci = upload_golden_case(ac, aid, "case_02_math_and_weight_trap", [("CI_2026_002.pdf", "CI")])[0]
        det = ac.post(f"/api/v1/audits/{aid}/run").json()
        r01 = next(f for f in det["findings"] if f["rule_id"] == "R01" and f["severity"] == "P0")

        # Fix line 1 via PATCH using bracket alias items[0].amount
        fixed = ac.patch(
            f"/api/v1/audits/{aid}/findings/{r01['id']}",
            json={
                "action": "RESOLVE_PARSER",
                "target_doc_id": d_ci["id"],
                "field_path": "items[0].amount",
                "corrected_value": "18500.00",
                "expected_revision": det["revision"],
            },
        )
        assert fixed.status_code == 200, fixed.text

        # Set Chinese shipper name on CI payload to verify CJK Draft PDF rendering end-to-end
        db = isolated_app.state.session_factory()
        try:
            db.info["workspace_id"] = wid
            ep_ci = db.execute(select(ExtractedPayload).where(ExtractedPayload.document_id == d_ci["id"])).scalars().first()
            assert ep_ci is not None
            ov = dict(ep_ci.parser_overrides_json or {})
            ov["shipper"] = "上海甲公司"
            ep_ci.parser_overrides_json = ov
            flag_modified(ep_ci, "parser_overrides_json")
            db.commit()
        finally:
            db.close()

        # Requesting missing PL document MUST fail 422 MISSING_REQUESTED_DOCUMENT!
        missing_pl = ac.post(
            f"/api/v1/audits/{aid}/export/draft-pdf",
            json={"human_verified": True, "include_docs": ["CI", "PL"]},
        )
        assert missing_pl.status_code == 422 and missing_pl.json()["detail"]["code"] == "MISSING_REQUESTED_DOCUMENT"

        # Export CI Draft PDF and read back ACTUAL values via pdfplumber!
        pdf_resp = ac.post(
            f"/api/v1/audits/{aid}/export/draft-pdf",
            json={"human_verified": True, "include_docs": ["CI"]},
        )
        assert pdf_resp.status_code == 200 and pdf_resp.content.startswith(b"%PDF-")
        with pdfplumber.open(io.BytesIO(pdf_resp.content)) as pdf:
            txt = "\n".join(p.extract_text() or "" for p in pdf.pages)
        assert "$18,500.00" in txt
        assert "$18,550.00" not in txt
        assert "$23,700.00" in txt
        assert "上海甲公司" in txt
        assert "DRAFT REFERENCE" in txt
        assert "Rev. 2" in txt

        # Part B: Disputed entity roles (Case 03 R24 Consignee & R25 Notify) MUST be skipped by promote-masters!
        aid3 = ac.post("/api/v1/audits", json={"trade_mode": "LC"}).json()["id"]
        upload_golden_case(
            ac,
            aid3,
            "case_03_lc_entity_date_drift",
            [("CI_2026_003.pdf", "CI"), ("PL_2026_003.xlsx", "PL"), ("Draft_BL_2026_003.pdf", "BL"), ("LC_MT700_2026_003.pdf", "LC")],
        )
        ac.post(f"/api/v1/audits/{aid3}/run")
        prom = ac.post(f"/api/v1/audits/{aid3}/promote-masters")
        assert prom.status_code == 200
        prom_data = prom.json()
        assert "CONSIGNEE" in prom_data["skipped_disputed_roles"]
        parties = ac.get("/api/v1/masters/parties").json()["items"]
        assert all(p["party_role"] != "CONSIGNEE" for p in parties)
        assert any(p["party_role"] == "SHIPPER" and p["verified"] is False and p["source_audit_ref"] for p in parties)
    finally:
        ac.close()


# ─── P0-05: Amendment Notice preserves suggested_value, amendment_note, ZH purity & survives reruns ───


def test_p0_05_amendment_notice_preserves_operator_decision_and_zh_purity(isolated_app: Any) -> None:
    ac, _ = register_user(isolated_app, email="p005@test.com")
    try:
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        d_ci, d_pl, _ = upload_golden_case(
            ac, aid, "case_02_math_and_weight_trap", [("CI_2026_002.pdf", "CI"), ("PL_2026_002.xlsx", "PL"), ("Draft_BL_2026_002.pdf", "BL")]
        )
        det = ac.post(f"/api/v1/audits/{aid}/run").json()
        r14 = next(f for f in det["findings"] if f["rule_id"] == "R14" and f["severity"] == "P0")
        r01 = next(f for f in det["findings"] if f["rule_id"] == "R01" and f["severity"] == "P0")

        # Confirm R14 defect with unique suggested_value & amendment_note
        unique_val = "120 CTNS EXACT"
        unique_note = "请按实际装柜120箱重新出具装箱单"
        c_res = ac.patch(
            f"/api/v1/audits/{aid}/findings/{r14['id']}",
            json={
                "action": "CONFIRM_DEFECT",
                "target_doc_type": "PL",
                "suggested_value": unique_val,
                "amendment_note": unique_note,
                "apply_to_draft_pdf": True,
                "expected_revision": det["revision"],
            },
        )
        assert c_res.status_code == 200, c_res.text

        # Now resolve unrelated R01 via PARSER_FIX (triggers full rerun!) — R14 decision MUST survive!
        r01_ref = next(f for f in c_res.json()["findings"] if f["rule_id"] == "R01" and f["severity"] == "P0")
        fix_res = ac.patch(
            f"/api/v1/audits/{aid}/findings/{r01_ref['id']}",
            json={
                "action": "RESOLVE_PARSER",
                "target_doc_id": d_ci["id"],
                "field_path": "items[0].amount",
                "corrected_value": "18500.00",
                "expected_revision": c_res.json()["revision"],
            },
        )
        assert fix_res.status_code == 200, fix_res.text

        for lang in ("en", "zh", "bilingual"):
            am = ac.get(f"/api/v1/audits/{aid}/amendment?lang={lang}")
            assert am.status_code == 200
            data = am.json()
            assert data["confirmed_count"] == 1
            assert data["verify_count"] >= 1
            assert unique_val in data["text"]
            assert unique_note in data["text"]
            assert "R01" not in data["text"]
            if lang == "zh":
                assert "【已确认，请修改】" in data["text"]
                assert "【待核实，请确认】" in data["text"]
                assert "PL Line 2:" not in data["text"]
                assert "[{" not in data["text"]
    finally:
        ac.close()


# ─── P0-06: Durable column calibration survives expire_all() + sibling row decision isolation + no-op identity ───


def test_p0_06_durable_column_calibration_and_sibling_row_isolation(isolated_app: Any) -> None:
    ac, reg = register_user(isolated_app, email="p006@test.com")
    wid = reg["user"]["workspace"]["id"]
    try:
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        d_pl = ac.post(
            f"/api/v1/audits/{aid}/documents",
            files={"file": ("inverted_6rows.xlsx", _make_multi_row_inverted_weight_pl(6), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"doc_type": "PL"},
        ).json()
        det = ac.post(f"/api/v1/audits/{aid}/run").json()
        rev0 = det["revision"]

        # 1) Identity / no-op column map leaves revision & data untouched
        noop = ac.post(
            f"/api/v1/audits/{aid}/calibrate-columns",
            json={
                "document_id": d_pl["id"],
                "column_map": {"net_weight": "net_weight", "gross_weight": "gross_weight"},
                "expected_revision": rev0,
            },
        )
        assert noop.status_code == 200 and noop.json()["revision"] == rev0

        # 2) Confirm defect on R09 Row 1 ONLY, then resolve R09 Row 2 -> Row 1 stays CONFIRMED_DEFECT, Row 3 stays OPEN!
        r09_rows = sorted(
            [f for f in det["findings"] if f["rule_id"] == "R09" and f["severity"] == "P0"],
            key=lambda x: x["detail"]["line_no"],
        )
        assert len(r09_rows) == 6
        c1 = ac.patch(
            f"/api/v1/audits/{aid}/findings/{r09_rows[0]['id']}",
            json={
                "action": "CONFIRM_DEFECT",
                "target_doc_id": d_pl["id"],
                "suggested_value": "130",
                "amendment_note": "Row 1 confirmed only",
                "expected_revision": rev0,
            },
        )
        assert c1.status_code == 200
        r09_row2 = next(f for f in c1.json()["findings"] if f["rule_id"] == "R09" and f["detail"].get("line_no") == 2)
        fix2 = ac.patch(
            f"/api/v1/audits/{aid}/findings/{r09_row2['id']}",
            json={
                "action": "RESOLVE_PARSER",
                "target_doc_id": d_pl["id"],
                "field_path": "gross_weight",
                "corrected_value": "130",
                "expected_revision": c1.json()["revision"],
            },
        )
        assert fix2.status_code == 200
        r09_after_fix2 = {f["detail"]["line_no"]: f["status"] for f in fix2.json()["findings"] if f["rule_id"] == "R09" and f["severity"] == "P0"}
        assert r09_after_fix2[1] == "CONFIRMED_DEFECT"
        assert r09_after_fix2[3] == "OPEN"  # Sibling row 3 NEVER inherited row 1's confirmation!

        # 3) Real column swap persists durably across fresh DB session & swaps BOTH values and cell anchors!
        cal = ac.post(
            f"/api/v1/audits/{aid}/calibrate-columns",
            json={
                "document_id": d_pl["id"],
                "column_map": {"net_weight": "gross_weight", "gross_weight": "net_weight"},
                "expected_revision": fix2.json()["revision"],
            },
        )
        assert cal.status_code == 200, cal.text
        cal_data = cal.json()
        assert any(f["rule_id"] == "R09" and f["severity"] == "PASS" for f in cal_data["findings"])

        db = isolated_app.state.session_factory()
        try:
            db.expire_all()
            db.info["workspace_id"] = wid
            ep = db.execute(select(ExtractedPayload).where(ExtractedPayload.document_id == d_pl["id"])).scalars().first()
            assert ep is not None
            assert ep.calibration_map_json is not None
            assert ep.calibration_map_json.get("nw") == "gw" and ep.calibration_map_json.get("gw") == "nw"
            assert isinstance(ep.calibration_map_json.get("original_snapshot"), dict)
            row1 = ep.structured_json["line_items"][0]
            assert row1["nw"] == "100" and row1["gw"] == "120"
            # Cell anchors swapped too: originally NW was col 6 (F) and GW was col 7 (G)
            assert row1["anchors"]["nw"]["col"] == 7
            assert row1["anchors"]["gw"]["col"] == 6
        finally:
            db.close()
    finally:
        ac.close()


# ─── P0-07: Exported failed audit keeps critical outcome while matching EXPORTED filter ───


def test_p0_07_exported_failed_audit_preserves_critical_outcome_and_exported_filter(isolated_app: Any) -> None:
    ac, _ = register_user(isolated_app, email="p007@test.com")
    try:
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        upload_golden_case(
            ac, aid, "case_02_math_and_weight_trap", [("CI_2026_002.pdf", "CI"), ("PL_2026_002.xlsx", "PL"), ("Draft_BL_2026_002.pdf", "BL")]
        )
        ac.post(f"/api/v1/audits/{aid}/run")

        exp = ac.post(f"/api/v1/audits/{aid}/export/draft-pdf", json={"human_verified": True, "include_docs": ["CI"]})
        assert exp.status_code == 200

        detail = ac.get(f"/api/v1/audits/{aid}").json()
        assert detail["status"] == "AUDITED_FAIL"
        assert detail["summary"]["audit_outcome"] == "CRITICAL"
        assert detail["exported_at"] is not None
        assert detail["human_verified_at"] is not None

        lst_all = ac.get("/api/v1/audits").json()
        assert lst_all["status_counts"]["EXPORTED"] == 1
        assert lst_all["status_counts"]["AUDITED_FAIL"] == 1
        assert lst_all["items"][0]["status"] == "AUDITED_FAIL"
        assert lst_all["items"][0]["exported_at"] is not None

        lst_exp = ac.get("/api/v1/audits?status=EXPORTED").json()
        assert lst_exp["total"] == 1 and lst_exp["items"][0]["id"] == aid
    finally:
        ac.close()


# ─── P0-08 & P0-09: Maintenance cycle, abandoned PARSING recovery, receipt purge, residual metadata scrub & unique receipt ───


def test_p0_08_and_09_maintenance_cycle_retention_impact_and_clean_wipe_metadata(isolated_app: Any) -> None:
    ac, reg = register_user(isolated_app, email="p008@test.com")
    wid = reg["user"]["workspace"]["id"]
    try:
        # Upgrade to EXPORTER so we can seed multiple audits cleanly
        db = isolated_app.state.session_factory()
        try:
            db.info["workspace_id"] = wid
            from app.models import Workspace

            ws = db.execute(select(Workspace).where(Workspace.id == wid)).scalars().first()
            assert ws is not None
            apply_plan_upgrade(db, ws, plan_tier="EXPORTER")
            db.commit()
        finally:
            db.close()

        # Audit 1: expired audit
        aid_exp = ac.post("/api/v1/audits", json={"reference_no": "SECRET-REF-001", "trade_mode": "TT"}).json()["id"]
        upload_golden_case(ac, aid_exp, "case_01_clean_tt", [("CI_2026_001.pdf", "CI"), ("PL_2026_001.xlsx", "PL")])
        # Audit 2: abandoned PARSING audit charged in 2026-11
        aid_stuck = ac.post("/api/v1/audits", json={"reference_no": "STUCK-002", "trade_mode": "TT"}).json()["id"]
        upload_golden_case(ac, aid_stuck, "case_01_clean_tt", [("CI_2026_001.pdf", "CI")])
        # Audit 3: fresh active PARSING audit (NOT stale)
        aid_active_parsing = ac.post("/api/v1/audits", json={"reference_no": "ACTIVE-003", "trade_mode": "TT"}).json()["id"]
        upload_golden_case(ac, aid_active_parsing, "case_01_clean_tt", [("CI_2026_001.pdf", "CI")])

        now = datetime.datetime(2026, 12, 14, 12, 0, 0, tzinfo=datetime.timezone.utc)
        db = isolated_app.state.session_factory()
        try:
            db.info["workspace_id"] = wid
            a_exp = db.execute(select(AuditRun).where(AuditRun.id == aid_exp)).scalars().first()
            a_stuck = db.execute(select(AuditRun).where(AuditRun.id == aid_stuck)).scalars().first()
            a_act = db.execute(select(AuditRun).where(AuditRun.id == aid_active_parsing)).scalars().first()
            assert a_exp and a_stuck and a_act

            # Make aid_exp created 2 days ago and expired
            a_exp.created_at = now - datetime.timedelta(days=2)
            a_exp.expires_at = now - datetime.timedelta(minutes=5)

            # Make aid_stuck stuck in PARSING 30 minutes ago, charged to 2026-11
            a_stuck.status = "PARSING"
            a_stuck.parsing_started_at = now - datetime.timedelta(minutes=30)
            a_stuck.quota_charged_period = "2026-11"
            db.add(
                SubscriptionQuota(
                    workspace_id=wid,
                    period_ym="2026-11",
                    audits_used=5,
                    audits_limit=30,
                    l2_pages_used=0,
                    l2_pages_limit=30,
                    seats_limit=2,
                )
            )

            # Make aid_active_parsing recently started (10s ago)
            a_act.status = "PARSING"
            a_act.parsing_started_at = now - datetime.timedelta(seconds=10)

            # Seed an expired WipeReceiptLog (past 180 days)
            db.add(
                WipeReceiptLog(
                    workspace_id=wid,
                    audit_id="ancient-audit-id",
                    document_hashes_json=[{"doc_type": "CI", "sha256_hash": "a" * 64}],
                    trigger_mode="SCHEDULED_TTL",
                    wiped_by="SYSTEM",
                    wiped_at=now - datetime.timedelta(days=181),
                    receipt_expires_at=now - datetime.timedelta(days=1),
                )
            )
            db.commit()
        finally:
            db.close()

        # Check GET /api/v1/settings/retention-impact before maintenance
        assert ac.get("/api/v1/settings/retention-impact?retention_days=15").status_code == 422
        imp1 = ac.get("/api/v1/settings/retention-impact?retention_days=1")
        assert imp1.status_code == 200
        assert imp1.json() == {"retention_days": 1, "eligible_immediately_count": 1, "total_active_audits": 3}

        # Run real maintenance cycle!
        summary = run_maintenance_cycle(isolated_app.state.engine, isolated_app.state.session_factory)
        assert summary["skipped"] is False
        assert summary["recovered_parsing_count"] == 1
        assert summary["recovered_parsing_ids"] == [aid_stuck]
        assert summary["wiped_count"] == 1
        assert summary["wiped_audit_ids"] == [aid_exp]
        assert summary["purged_receipts_count"] == 1
        assert (isolated_app.state.storage_dir / HEARTBEAT_FILENAME).is_file()

        # Verify DB state: stuck audit reset + 2026-11 refunded; expired receipt purged; residual metadata scrubbed!
        db = isolated_app.state.session_factory()
        try:
            db.info["workspace_id"] = wid
            q_nov = db.execute(select(SubscriptionQuota).where(SubscriptionQuota.period_ym == "2026-11")).scalars().first()
            assert q_nov is not None and q_nov.audits_used == 4  # refunded from 5 -> 4!

            a_exp_after = db.execute(select(AuditRun).where(AuditRun.id == aid_exp)).scalars().first()
            assert a_exp_after is not None and a_exp_after.status == "WIPED"
            assert a_exp_after.reference_no == f"WIPED-{aid_exp[:8]}"
            assert a_exp_after.bound_master_party_id is None

            docs_after = list(db.execute(select(UploadedDocument).where(UploadedDocument.audit_id == aid_exp)).scalars().all())
            for d in docs_after:
                assert d.original_filename == f"{d.doc_type}_WIPED"
                assert d.sheet_names_json == []
                assert d.sheet_selector is None
                assert d.page_range is None
                assert d.storage_key is None

            # Ancient receipt purged, newly created receipt survives
            receipts = list(db.execute(select(WipeReceiptLog)).scalars().all())
            assert [r.audit_id for r in receipts] == [aid_exp]

            # DB-level unique constraint prevents duplicate WipeReceiptLog for same (workspace_id, audit_id)
            with pytest.raises(IntegrityError):
                db.add(
                    WipeReceiptLog(
                        workspace_id=wid,
                        audit_id=aid_exp,
                        document_hashes_json=[],
                        trigger_mode="MANUAL_SINGLE",
                        wiped_by="test",
                        wiped_at=now,
                        receipt_expires_at=now + datetime.timedelta(days=180),
                    )
                )
                db.commit()
            db.rollback()
        finally:
            db.close()

        # Wipe-all reports skipped_parsing_count accurately (aid_active_parsing is still PARSING)
        wa = ac.post("/api/v1/settings/wipe-all", json={"confirm_text": "WIPE ALL", "acknowledged": True}).json()
        assert wa["skipped_parsing_count"] == 1
        assert wa["skipped_parsing_ids"] == [aid_active_parsing]
    finally:
        ac.close()


# ─── P0-10 & P0-11: Manifest lock 409, duplicate doc_type 422, parse failure/timeout quota refund ───


def test_p0_10_and_11_manifest_lock_duplicate_doc_type_and_parse_error_refund(
    isolated_app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    ac, _ = register_user(isolated_app, email="p011@test.com")
    try:
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        d_ci = upload_golden_case(ac, aid, "case_01_clean_tt", [("CI_2026_001.pdf", "CI")])[0]

        # Duplicate CI upload rejected 422 DUPLICATE_DOC_TYPE
        dup = ac.post(
            f"/api/v1/audits/{aid}/documents",
            files={"file": ("CI_dup.pdf", (GOLDEN_ROOT / "case_01_clean_tt" / "CI_2026_001.pdf").read_bytes(), "application/pdf")},
            data={"doc_type": "CI"},
        )
        assert dup.status_code == 422 and dup.json()["detail"]["code"] == "DUPLICATE_DOC_TYPE"

        # Upload PL, then try PATCHing PL -> CI -> rejected 422 DUPLICATE_DOC_TYPE
        d_pl = upload_golden_case(ac, aid, "case_01_clean_tt", [("PL_2026_001.xlsx", "PL")])[0]
        dup_patch = ac.patch(f"/api/v1/audits/{aid}/documents/{d_pl['id']}", json={"doc_type": "CI"})
        assert dup_patch.status_code == 422 and dup_patch.json()["detail"]["code"] == "DUPLICATE_DOC_TYPE"

        # Simulate parse timeout -> 504 PARSE_TIMEOUT, audit resets to UPLOADING, quota refunded to 0!
        import app.routers.audits as audits_mod

        async def _boom_timeout(*args: Any, **kwargs: Any) -> dict[str, Any]:
            raise asyncio.TimeoutError("simulated worker timeout")

        monkeypatch.setattr(audits_mod, "run_parse_and_evaluate_async", _boom_timeout)
        r_to = ac.post(f"/api/v1/audits/{aid}/run")
        assert r_to.status_code == 504 and r_to.json()["detail"]["code"] == "PARSE_TIMEOUT"
        assert ac.get(f"/api/v1/audits/{aid}").json()["status"] == "UPLOADING"
        assert ac.get("/api/v1/settings/quota").json()["audits_used"] == 0
        monkeypatch.undo()

        # Now run cleanly -> manifest locks!
        ok_run = ac.post(f"/api/v1/audits/{aid}/run")
        assert ok_run.status_code == 200

        # Post-run upload / patch / delete MUST all return 409 MANIFEST_LOCKED!
        r_up_lock = ac.post(
            f"/api/v1/audits/{aid}/documents",
            files={"file": ("Draft_BL_2026_001.pdf", (GOLDEN_ROOT / "case_01_clean_tt" / "Draft_BL_2026_001.pdf").read_bytes(), "application/pdf")},
            data={"doc_type": "BL"},
        )
        assert r_up_lock.status_code == 409 and r_up_lock.json()["detail"]["code"] == "MANIFEST_LOCKED"

        r_pat_lock = ac.patch(f"/api/v1/audits/{aid}/documents/{d_ci['id']}", json={"page_range": "1-1"})
        assert r_pat_lock.status_code == 409 and r_pat_lock.json()["detail"]["code"] == "MANIFEST_LOCKED"

        r_del_lock = ac.delete(f"/api/v1/audits/{aid}/documents/{d_ci['id']}")
        assert r_del_lock.status_code == 409 and r_del_lock.json()["detail"]["code"] == "MANIFEST_LOCKED"
    finally:
        ac.close()


# ─── P1-13: Ambiguous date surfaced + POST /resolve-date free rerun ───


def test_p1_13_ambiguous_date_resolution_workflow(isolated_app: Any) -> None:
    ac, _ = register_user(isolated_app, email="p113@test.com")
    try:
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        up = ac.post(
            f"/api/v1/audits/{aid}/documents",
            files={"file": ("ci_ambig_date.xlsx", _make_ambiguous_date_ci_xlsx("04/05/2026"), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"doc_type": "CI"},
        )
        assert up.status_code == 201, up.text
        det = ac.post(f"/api/v1/audits/{aid}/run").json()
        assert det["status"] == "AUDITED_WARN"
        assert det["summary"]["audit_outcome"] == "REVIEW_REQUIRED"
        ambs = det["summary"]["ambiguous_dates"]
        assert len(ambs) == 1 and ambs[0]["doc_type"] == "CI" and ambs[0]["field"] == "invoice_date"
        assert set(ambs[0]["candidates"]) == {"2026-05-04", "2026-04-05"}

        # Reject invalid candidate date -> 422 INVALID_DATE_RESOLUTION
        bad_dt = ac.post(
            f"/api/v1/audits/{aid}/resolve-date",
            json={"doc_type": "CI", "field": "invoice_date", "resolved_iso_date": "2026-12-01", "expected_revision": det["revision"]},
        )
        assert bad_dt.status_code == 422 and bad_dt.json()["detail"]["code"] == "INVALID_DATE_RESOLUTION"

        # Stale expected_revision -> 409 REVISION_CONFLICT
        stale_dt = ac.post(
            f"/api/v1/audits/{aid}/resolve-date",
            json={"doc_type": "CI", "field": "invoice_date", "resolved_iso_date": "2026-05-04", "expected_revision": 99},
        )
        assert stale_dt.status_code == 409 and stale_dt.json()["detail"]["code"] == "REVISION_CONFLICT"

        # Valid candidate resolves ambiguity for FREE (quota stays 1!) and clears REVIEW_REQUIRED -> AUDITED_PASS!
        ok_dt = ac.post(
            f"/api/v1/audits/{aid}/resolve-date",
            json={"doc_type": "CI", "field": "invoice_date", "resolved_iso_date": "2026-05-04", "expected_revision": det["revision"]},
        )
        assert ok_dt.status_code == 200, ok_dt.text
        after = ok_dt.json()
        assert after["revision"] == det["revision"] + 1
        assert after["summary"]["ambiguous_dates"] == []
        assert after["status"] == "AUDITED_PASS"
        assert after["summary"]["audit_outcome"] == "PASS"
        assert ac.get("/api/v1/settings/quota").json()["audits_used"] == 1
    finally:
        ac.close()


# ─── P0-14, P0-15, P1-14, P1-21, P1-23, P1-24: Production config fail-fast, billing integrity, health & demo ───


def test_p0_14_production_config_fail_fast(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("TDG_JWT_SECRET", raising=False)

    # 1) Ephemeral default JWT secret in production -> RuntimeError
    bad_ephemeral = Settings(
        env="production",
        cookie_secure=True,
        allowed_origins="https://app.tradedocguard.com",
    )
    with pytest.raises(RuntimeError, match="TDG_JWT_SECRET"):
        bad_ephemeral.validate_production_config()

    # 2) Short JWT secret (<32 chars) -> RuntimeError
    bad_short = Settings(
        env="production",
        jwt_secret="too-short-secret",
        cookie_secure=True,
        allowed_origins="https://app.tradedocguard.com",
    )
    with pytest.raises(RuntimeError, match="at least 32"):
        bad_short.validate_production_config()

    # 3) cookie_secure=False -> RuntimeError
    bad_cookie = Settings(
        env="production",
        jwt_secret="S" * 48,
        cookie_secure=False,
        allowed_origins="https://app.tradedocguard.com",
    )
    with pytest.raises(RuntimeError, match="TDG_COOKIE_SECURE"):
        bad_cookie.validate_production_config()

    # 4) No https:// origin -> RuntimeError
    bad_origin = Settings(
        env="production",
        jwt_secret="S" * 48,
        cookie_secure=True,
        allowed_origins="http://localhost:3000",
    )
    with pytest.raises(RuntimeError, match="https://"):
        bad_origin.validate_production_config()

    # 5) All valid production settings (with absolute paths) pass cleanly
    good_prod = Settings(
        env="production",
        jwt_secret="P" * 48,
        cookie_secure=True,
        allowed_origins="https://app.tradedocguard.com",
        storage_root=str((tmp_path / "prod_storage").resolve()),
        database_url=f"sqlite:///{(tmp_path / 'prod.db').resolve().as_posix()}",
    )
    good_prod.validate_production_config()

    # Also verify create_app() enforces validate_production_config()
    orig_env = settings.env
    orig_cookie = settings.cookie_secure
    try:
        settings.env = "production"
        settings.cookie_secure = False
        with pytest.raises(RuntimeError, match="Invalid production configuration"):
            create_app(database_url=f"sqlite:///{(tmp_path / 'p.db').as_posix()}", storage_root=str(tmp_path / "st"))
    finally:
        settings.env = orig_env
        settings.cookie_secure = orig_cookie


def test_p0_15_p1_21_p1_23_p1_24_billing_reservations_honest_l2_boss_pay_health_and_demo(
    isolated_app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    ac, reg = register_user(isolated_app, email="p015@test.com", billing_region="INTL_USD")
    wid = reg["user"]["workspace"]["id"]
    pub = AuthedClient(isolated_app)
    try:
        # 1) Honest l2_available=False when BOTH cloud API key is empty AND local Tesseract is disabled;
        #    checkout_mode='mor' ONLY when BOTH mor_api_key & mor_checkout_base_url are set
        monkeypatch.setattr(settings, "l2_vision_api_key", "")
        monkeypatch.setattr(settings, "l2_enable_local_tesseract", False)
        settings.mor_api_key = "mor-key-only"
        settings.mor_checkout_base_url = ""
        q1 = ac.get("/api/v1/settings/quota").json()
        assert q1["l2_available"] is False
        assert q1["l2_engine"] == "none"
        assert q1["checkout_mode"] == "reservation"

        # When cloud vision key + endpoint are configured -> honest l2_available=True with engine='cloud_vision'
        monkeypatch.setattr(settings, "l2_vision_api_key", "sk-test-cloud-vision-secret")
        q_cloud = ac.get("/api/v1/settings/quota").json()
        assert q_cloud["l2_available"] is True
        assert q_cloud["l2_engine"] == "cloud_vision"
        assert "sk-test-cloud-vision-secret" not in str(q_cloud)

        # Checkout in reservation mode MUST persist UpgradeReservation in DB!
        ck = ac.post("/api/v1/billing/checkout", json={"plan_code": "EXPORTER_USD", "contact_email": "buyer@corp.test"})
        assert ck.status_code == 200
        ck_body = ck.json()
        assert ck_body["checkout_mode"] == "reservation" and ck_body["reservation_no"].startswith("RES-")

        db = isolated_app.state.session_factory()
        try:
            db.info["workspace_id"] = wid
            row = db.execute(select(UpgradeReservation).where(UpgradeReservation.reservation_no == ck_body["reservation_no"])).scalars().first()
            assert row is not None and row.plan_code == "EXPORTER_USD" and row.contact_email == "buyer@corp.test"
        finally:
            db.close()

        # When BOTH mor_api_key AND mor_checkout_base_url are set -> checkout_mode='mor'
        settings.mor_checkout_base_url = "https://checkout.example.com/pay"
        assert ac.get("/api/v1/settings/quota").json()["checkout_mode"] == "mor"

        # 2) Boss-pay link with 0 P0 findings -> estimated_savings_range MUST be "" (ZERO invented savings!)
        assert ac.post("/api/v1/billing/boss-pay-link", json={"target_plan": "FREE"}).status_code == 422
        bp = ac.post("/api/v1/billing/boss-pay-link", json={"target_plan": "FORWARDER"})
        assert bp.status_code == 200
        bp_data = bp.json()
        assert bp_data["p0_intercepted_count"] == 0
        assert bp_data["estimated_savings_range"] == ""
        assert bp_data["plan_name"] == "Forwarder"
        assert bp_data["monthly_price"] == 29
        assert bp_data["currency"] == "USD"

        pub_bp = pub.get(bp_data["url_path"])
        assert pub_bp.status_code == 200
        pb = pub_bp.json()
        assert pb["p0_intercepted_count"] == 0
        assert pb["estimated_savings_range"] == ""
        assert pb["plan_name"] == "Forwarder" and pb["monthly_price"] == 29 and pb["currency"] == "USD"

        # 3) Deep /health check verifies DB, storage, demo fixtures, CJK fonts, l2_ocr without leaking paths/secrets
        h = pub.get("/health")
        assert h.status_code == 200
        hj = h.json()
        assert hj["status"] == "ok"
        assert hj["checks"]["database"]["ok"] is True
        assert hj["checks"]["storage"]["ok"] is True
        assert hj["checks"]["demo_fixtures"]["ok"] is True
        assert hj["checks"]["pdf_fonts"]["cjk_ready"] is True
        assert hj["checks"]["l2_ocr"]["ok"] is True
        assert hj["checks"]["l2_ocr"]["cloud_vision"] is True
        assert hj["checks"]["l2_ocr"]["model"] == settings.l2_vision_model
        assert "mor-key-only" not in h.text
        assert "sk-test-cloud-vision-secret" not in h.text
        assert str(isolated_app.state.storage_dir) not in h.text

        # When L2 is completely unavailable, /health MUST still stay 200 ok!
        monkeypatch.setattr(settings, "l2_vision_api_key", "")
        monkeypatch.setattr(settings, "l2_enable_local_tesseract", False)
        h_nol2 = pub.get("/health")
        assert h_nol2.status_code == 200
        h_nol2_j = h_nol2.json()
        assert h_nol2_j["status"] == "ok"
        assert h_nol2_j["checks"]["l2_ocr"] == {
            "ok": False,
            "engine": "none",
            "local_tesseract": False,
            "cloud_vision": False,
            "model": "",
        }

        # 4) Demo audit exposes dynamic status, audit_outcome, coverage_status, story_steps, enriched demo-doc-* IDs
        dm = pub.get("/api/v1/demo/audit").json()
        assert dm["status"] == "AUDITED_FAIL"
        assert dm["summary"]["audit_outcome"] == "CRITICAL"
        assert dm["summary"]["coverage_status"] == "COMPLETE"
        assert len(dm["story_steps"]) >= 4
        r01_demo = next(f for f in dm["findings"] if f["rule_id"] == "R01" and f["severity"] == "P0")
        assert r01_demo["summary_en"] and r01_demo["summary_zh"]
        assert r01_demo["anchors"][0]["document_id"] == "demo-doc-ci"
        assert r01_demo["detail"]["correction_targets"][0]["document_id"] == "demo-doc-ci"
        assert dm["amendments"]["zh"]["verify_count"] >= 3
        assert "PL Line 2:" not in dm["amendments"]["zh"]["text"]

        # 5) Untrusted peer cannot bypass registration rate limit by rotating X-Forwarded-For (P1-14)
        for idx in range(3):
            r = pub.post(
                "/api/v1/auth/register",
                include_csrf=False,
                headers={"X-Forwarded-For": f"198.51.100.{idx + 1}"},
                json={
                    "email": f"spoof{idx}@ex.test",
                    "password": "TradePass2026!",
                    "workspace_name": f"Spoof {idx}",
                    "terms_accepted": True,
                    "device_token": "same-dev-token",
                },
            )
            assert r.status_code == 201
        r_blocked = pub.post(
            "/api/v1/auth/register",
            include_csrf=False,
            headers={"X-Forwarded-For": "198.51.100.99"},
            json={
                "email": "spoof4@ex.test",
                "password": "TradePass2026!",
                "workspace_name": "Spoof 4",
                "terms_accepted": True,
                "device_token": "same-dev-token",
            },
        )
        assert r_blocked.status_code == 429
    finally:
        ac.close()
        pub.close()


def test_p0_06_unrelated_waiver_survives_column_calibration_and_p0_08_lifespan_sweep(isolated_app: Any, tmp_path: Path) -> None:
    ac, _ = register_user(isolated_app, email="waive-cal@test.com")
    try:
        # Case 02 has R09 (P0) + R22 (P1 waivable): waive R22, then calibrate PL columns -> R22 MUST remain WAIVED!
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        _, d_pl, _ = upload_golden_case(
            ac, aid, "case_02_math_and_weight_trap", [("CI_2026_002.pdf", "CI"), ("PL_2026_002.xlsx", "PL"), ("Draft_BL_2026_002.pdf", "BL")]
        )
        det = ac.post(f"/api/v1/audits/{aid}/run").json()
        r22 = next(f for f in det["findings"] if f["rule_id"] == "R22" and f["severity"] == "P1")
        w_res = ac.patch(
            f"/api/v1/audits/{aid}/findings/{r22['id']}",
            json={"action": "WAIVE", "waiver_reason": "Marks approved by buyer email", "expected_revision": det["revision"]},
        )
        assert w_res.status_code == 200

        cal_res = ac.post(
            f"/api/v1/audits/{aid}/calibrate-columns",
            json={
                "document_id": d_pl["id"],
                "column_map": {"net_weight": "gross_weight", "gross_weight": "net_weight"},
                "expected_revision": w_res.json()["revision"],
            },
        )
        assert cal_res.status_code == 200
        r22_after = next(f for f in cal_res.json()["findings"] if f["rule_id"] == "R22" and f["severity"] == "P1")
        assert r22_after["status"] == "WAIVED"
        assert r22_after["detail"]["waiver_reason"] == "Marks approved by buyer email"
    finally:
        ac.close()

    # Verify FastAPI lifespan runs startup catch-up maintenance cycle cleanly when disable_bg_maintenance=False
    from fastapi.testclient import TestClient

    orig_bg = settings.disable_bg_maintenance
    orig_st = settings.storage_root
    try:
        settings.disable_bg_maintenance = False
        life_st = tmp_path / "lifespan_storage"
        life_st.mkdir(parents=True, exist_ok=True)
        life_app = create_app(
            database_url=f"sqlite:///{(tmp_path / 'lifespan.db').as_posix()}",
            storage_root=str(life_st),
        )
        with TestClient(life_app) as client:
            h = client.get("/health").json()
            assert h["status"] == "ok"
            assert h["checks"]["maintenance"]["last_run_at"] is not None
        assert (life_st / HEARTBEAT_FILENAME).is_file()
    finally:
        settings.disable_bg_maintenance = orig_bg
        settings.storage_root = orig_st


# ═══════════════════════════════════════════════════════════════════════════════
# ROUND-2 CODEX 6.3 ASTRO CLOSURE SUITE (Counterexamples 2.2..2.5, D-03..D-06, P1-13)
# ═══════════════════════════════════════════════════════════════════════════════


def _make_text_lines_pdf(lines: list[str]) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    y = 760
    for ln in lines:
        c.drawString(56, y, ln)
        y -= 18
    c.save()
    return buf.getvalue()


def _make_duplicate_line_no_pl_xlsx() -> bytes:
    """Create a Packing List where TWO distinct physical rows BOTH print Line = 1 with inverted weights."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Packing List"
    ws.append(["PACKING LIST"])
    ws.append(["Invoice No", "INV-DUP-LINE-001", "Packing Date", "2026-12-09"])
    ws.append(["Shipper", "SHANGHAI TEST CO., LTD."])
    ws.append(["Consignee", "PACIFIC BUYER LLC"])
    ws.append(["Port of Loading", "SHANGHAI", "Port of Discharge", "LONG BEACH"])
    ws.append(["Shipping Marks", "DUP-001"])
    ws.append([])
    ws.append(["Line", "HS Code", "Description", "Qty (PCS)", "Cartons", "Net Weight (kg)", "Gross Weight (kg)", "Volume (CBM)"])
    # Row index 0 (Excel row 9): printed line_no=1, NW 200 > GW 150
    ws.append([1, "7318.15.00", "Bolt Batch Alpha", 500, 20, 200.0, 150.0, 1.2])
    # Row index 1 (Excel row 10): ALSO printed line_no=1, NW 420.5 > GW 410
    ws.append([1, "7318.16.00", "Bolt Batch Beta", 600, 25, 420.5, 410.0, 1.8])
    ws.append(["TOTAL", "", "", 1100, 45, 620.5, 560.0, 3.0])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_r2_ce22_totals_only_and_multi_item_borderless_invoice_coverage(isolated_app: Any) -> None:
    """Counterexample 2.2: Totals-only CI NEVER passes or exports; 2-item borderless CI catches item 2 $3,000 R01."""
    ac, _ = register_user(isolated_app, email="r2-ce22@test.com")
    try:
        # A. Totals-only invoice -> MUST NOT be AUDITED_PASS, coverage NEVER COMPLETE, Draft PDF blocked 422!
        aid_tot = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        tot_pdf = _make_text_lines_pdf(["COMMERCIAL INVOICE", "Grand Total USD 1,500.00"])
        up_tot = ac.post(
            f"/api/v1/audits/{aid_tot}/documents",
            files={"file": ("totals_only_ci.pdf", tot_pdf, "application/pdf")},
            data={"doc_type": "CI"},
        )
        assert up_tot.status_code == 201, up_tot.text
        det_tot = ac.post(f"/api/v1/audits/{aid_tot}/run").json()
        assert det_tot["status"] != "AUDITED_PASS"
        assert det_tot["status"] == "AUDITED_WARN"
        assert det_tot["summary"]["audit_outcome"] == "REVIEW_REQUIRED"
        assert det_tot["summary"]["coverage_status"] in ("PARTIAL", "UNREADABLE")
        ci_cov = next(c for c in det_tot["summary"]["coverage"] if c["doc_type"] == "CI")
        assert ci_cov["extracted_rows"] == 0
        assert "line_items" in ci_cov["expected_fields_missing"]

        exp_tot = ac.post(
            f"/api/v1/audits/{aid_tot}/export/draft-pdf",
            json={"human_verified": True, "include_docs": ["CI"]},
        )
        assert exp_tot.status_code == 422
        assert exp_tot.json()["detail"]["code"] == "INCOMPLETE_COMMERCIAL_COVERAGE"

        # B. Two-item borderless invoice with $3,000 arithmetic error on Product B -> catches item 2 R01!
        aid_two = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        two_pdf = _make_text_lines_pdf(
            [
                "COMMERCIAL INVOICE",
                "Product A",
                "Quantity 100",
                "Unit price USD 10.00",
                "Amount USD 1,000.00",
                "Product B",
                "Quantity 200",
                "Unit price USD 20.00",
                "Amount USD 7,000.00",
            ]
        )
        up_two = ac.post(
            f"/api/v1/audits/{aid_two}/documents",
            files={"file": ("two_item_borderless.pdf", two_pdf, "application/pdf")},
            data={"doc_type": "CI"},
        )
        assert up_two.status_code == 201, up_two.text
        det_two = ac.post(f"/api/v1/audits/{aid_two}/run").json()
        assert det_two["status"] == "AUDITED_FAIL"
        assert det_two["summary"]["p0_count"] >= 1
        two_cov = next(c for c in det_two["summary"]["coverage"] if c["doc_type"] == "CI")
        assert two_cov["extracted_rows"] == 2
        assert two_cov["total_candidate_rows"] == 2

        r01_hits = [f for f in det_two["findings"] if f["rule_id"] == "R01" and f["severity"] == "P0"]
        assert len(r01_hits) == 1
        assert r01_hits[0]["detail"]["row_index"] == 1
        assert r01_hits[0]["detail"]["line_no"] == 2
        assert float(r01_hits[0]["detail"]["diff"]) == pytest.approx(3000.0)
    finally:
        ac.close()


def test_r2_ce23_superseded_defect_patch_r17_track_b_guard_and_export_revision(isolated_app: Any) -> None:
    """Counterexample 2.3 & D-06: Superseded defect patch retired; Track B rejects invalid target; export checks revision."""
    ac, _ = register_user(isolated_app, email="r2-ce23@test.com")
    try:
        # Part A: Confirm R01 defect (18510, apply_to_draft_pdf=True) -> reclassify to PARSER_FIX (18500) ->
        # Draft PDF MUST show $18,500.00 & $23,700.00, NEVER 18,510 or 23,710!
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        d_ci = upload_golden_case(ac, aid, "case_02_math_and_weight_trap", [("CI_2026_002.pdf", "CI")])[0]
        det = ac.post(f"/api/v1/audits/{aid}/run").json()
        r01 = next(f for f in det["findings"] if f["rule_id"] == "R01" and f["severity"] == "P0")

        c_def = ac.patch(
            f"/api/v1/audits/{aid}/findings/{r01['id']}",
            json={
                "action": "CONFIRM_DEFECT",
                "target_doc_id": d_ci["id"],
                "field_path": "items[0].amount",
                "suggested_value": "18510.00",
                "amendment_note": "Temporary defect estimate",
                "apply_to_draft_pdf": True,
                "expected_revision": det["revision"],
            },
        )
        assert c_def.status_code == 200, c_def.text
        rev_after_def = c_def.json()["revision"]

        r01_re = next(f for f in c_def.json()["findings"] if f["rule_id"] == "R01" and f["severity"] == "P0")
        p_fix = ac.patch(
            f"/api/v1/audits/{aid}/findings/{r01_re['id']}",
            json={
                "action": "RESOLVE_PARSER",
                "target_doc_id": d_ci["id"],
                "field_path": "items[0].amount",
                "corrected_value": "18500.00",
                "expected_revision": rev_after_def,
            },
        )
        assert p_fix.status_code == 200, p_fix.text
        rev_after_fix = p_fix.json()["revision"]
        assert any(f["rule_id"] == "R01" and f["status"] == "RESOLVED_PARSER" for f in p_fix.json()["findings"])

        # Stale expected_revision on Draft PDF export MUST fail 409 REVISION_CONFLICT
        stale_exp = ac.post(
            f"/api/v1/audits/{aid}/export/draft-pdf",
            json={"human_verified": True, "include_docs": ["CI"], "expected_revision": rev_after_def},
        )
        assert stale_exp.status_code == 409
        assert stale_exp.json()["detail"]["code"] == "REVISION_CONFLICT"

        # Export with current expected_revision -> readback MUST contain $18,500.00 & $23,700.00, NEVER 18,510!
        ok_exp = ac.post(
            f"/api/v1/audits/{aid}/export/draft-pdf",
            json={"human_verified": True, "include_docs": ["CI"], "expected_revision": rev_after_fix},
        )
        assert ok_exp.status_code == 200, ok_exp.text
        with pdfplumber.open(io.BytesIO(ok_exp.content)) as pdf:
            txt = "\n".join(pg.extract_text() or "" for pg in pdf.pages)
        assert "$18,500.00" in txt
        assert "$23,700.00" in txt
        assert "18,510" not in txt
        assert "23,710" not in txt
        # D-06 craft assertions: humanized field label (no raw stated_grand_total) and intact TOTAL row label
        assert "stated_grand_total" not in txt
        assert "Invoice Grand Total" in txt
        assert "TOTAL" in txt

        # Part B: R17 Track-B CONFIRM_DEFECT targeting stated_grand_total MUST be rejected 422 INVALID_CORRECTION_TARGET!
        aid2 = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        upload_golden_case(ac, aid2, "case_02_math_and_weight_trap", [("CI_2026_002.pdf", "CI"), ("Draft_BL_2026_002.pdf", "BL")])
        d_pl2 = ac.post(
            f"/api/v1/audits/{aid2}/documents",
            files={"file": ("pl_cbm_r17.xlsx", _make_cbm_mismatch_pl_xlsx(9.80), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"doc_type": "PL"},
        ).json()
        det2 = ac.post(f"/api/v1/audits/{aid2}/run").json()
        r17 = next(f for f in det2["findings"] if f["rule_id"] == "R17" and f["severity"] == "P1")

        bad_track_b = ac.patch(
            f"/api/v1/audits/{aid2}/findings/{r17['id']}",
            json={
                "action": "CONFIRM_DEFECT",
                "target_doc_id": d_pl2["id"],
                "field_path": "stated_grand_total",
                "suggested_value": "6.30",
                "apply_to_draft_pdf": True,
                "expected_revision": det2["revision"],
            },
        )
        assert bad_track_b.status_code == 422
        assert bad_track_b.json()["detail"]["code"] == "INVALID_CORRECTION_TARGET"
    finally:
        ac.close()


def test_r2_ce24_idempotent_column_calibration_and_duplicate_line_no_identity(isolated_app: Any) -> None:
    """Counterexample 2.4: Repeating identical calibration is idempotent; duplicate line_no=1 rows stay isolated."""
    ac, reg = register_user(isolated_app, email="r2-ce24@test.com")
    wid = reg["user"]["workspace"]["id"]
    try:
        # Part A: Submitting identical column calibration twice stays 410/420.5 (NEVER toggles back!)
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        _, d_pl, _ = upload_golden_case(
            ac, aid, "case_02_math_and_weight_trap", [("CI_2026_002.pdf", "CI"), ("PL_2026_002.xlsx", "PL"), ("Draft_BL_2026_002.pdf", "BL")]
        )
        det = ac.post(f"/api/v1/audits/{aid}/run").json()

        cal1 = ac.post(
            f"/api/v1/audits/{aid}/calibrate-columns",
            json={
                "document_id": d_pl["id"],
                "column_map": {"net_weight": "gross_weight", "gross_weight": "net_weight"},
                "expected_revision": det["revision"],
            },
        )
        assert cal1.status_code == 200, cal1.text

        # Submit the EXACT same swap mapping a second time — MUST remain idempotent (never flips back!)
        cal2 = ac.post(
            f"/api/v1/audits/{aid}/calibrate-columns",
            json={
                "document_id": d_pl["id"],
                "column_map": {"net_weight": "gross_weight", "gross_weight": "net_weight"},
                "expected_revision": cal1.json()["revision"],
            },
        )
        assert cal2.status_code == 200, cal2.text

        db = isolated_app.state.session_factory()
        try:
            db.expire_all()
            db.info["workspace_id"] = wid
            ep = db.execute(select(ExtractedPayload).where(ExtractedPayload.document_id == d_pl["id"])).scalars().first()
            assert ep is not None
            row1 = ep.structured_json["line_items"][0]
            row2 = ep.structured_json["line_items"][1]
            # Row 2 stays swapped at 410 / G10 (NW) and 420.5 / F10 (GW) — NEVER toggled back!
            assert float(row2["nw"]) == pytest.approx(410.0)
            assert float(row2["gw"]) == pytest.approx(420.5)
            assert row2["anchors"]["nw"]["col"] == 7
            assert row2["anchors"]["gw"]["col"] == 6
            # Row 1 likewise stays swapped (not reverted to original)
            assert float(row1["nw"]) == pytest.approx(1020.0)
            assert float(row1["gw"]) == pytest.approx(960.0)
        finally:
            db.close()

        # Part B: Two rows that BOTH print line_no=1 -> correcting physical row index 1 updates ONLY row index 1!
        aid_dup = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        d_dup = ac.post(
            f"/api/v1/audits/{aid_dup}/documents",
            files={"file": ("dup_line_no_pl.xlsx", _make_duplicate_line_no_pl_xlsx(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"doc_type": "PL"},
        ).json()
        det_dup = ac.post(f"/api/v1/audits/{aid_dup}/run").json()
        r09_list = sorted(
            [f for f in det_dup["findings"] if f["rule_id"] == "R09" and f["severity"] == "P0"],
            key=lambda x: x["detail"]["row_index"],
        )
        assert len(r09_list) == 2
        assert r09_list[0]["detail"]["line_no"] == 1 and r09_list[0]["detail"]["row_index"] == 0
        assert r09_list[1]["detail"]["line_no"] == 1 and r09_list[1]["detail"]["row_index"] == 1
        assert {t["field_path"] for t in r09_list[1]["detail"]["correction_targets"]} == {"items[1].nw", "items[1].gw"}

        # Confirm defect on physical row 0 ONLY
        c0 = ac.patch(
            f"/api/v1/audits/{aid_dup}/findings/{r09_list[0]['id']}",
            json={
                "action": "CONFIRM_DEFECT",
                "target_doc_id": d_dup["id"],
                "amendment_note": "Row 0 defect only",
                "expected_revision": det_dup["revision"],
            },
        )
        assert c0.status_code == 200, c0.text

        # Resolve physical row 1's gross_weight -> MUST update ONLY items[1].gw, keeping row 0 untouched & CONFIRMED_DEFECT!
        r09_idx1 = next(f for f in c0.json()["findings"] if f["rule_id"] == "R09" and f["detail"].get("row_index") == 1)
        fix1 = ac.patch(
            f"/api/v1/audits/{aid_dup}/findings/{r09_idx1['id']}",
            json={
                "action": "RESOLVE_PARSER",
                "target_doc_id": d_dup["id"],
                "field_path": "gross_weight",
                "corrected_value": "430.0",
                "expected_revision": c0.json()["revision"],
            },
        )
        assert fix1.status_code == 200, fix1.text
        remaining_r09 = [f for f in fix1.json()["findings"] if f["rule_id"] == "R09" and f["severity"] == "P0"]
        assert len(remaining_r09) == 1
        assert remaining_r09[0]["detail"]["row_index"] == 0
        assert remaining_r09[0]["status"] == "CONFIRMED_DEFECT"
        assert remaining_r09[0]["detail"]["amendment_note"] == "Row 0 defect only"

        db = isolated_app.state.session_factory()
        try:
            db.info["workspace_id"] = wid
            ep_dup = db.execute(select(ExtractedPayload).where(ExtractedPayload.document_id == d_dup["id"])).scalars().first()
            assert ep_dup is not None
            assert ep_dup.parser_overrides_json == {"items[1].gw": "430.0"}
        finally:
            db.close()
    finally:
        ac.close()


def test_r2_ce25_late_upload_late_parser_and_post_expiry_receipt_non_reissuance(
    isolated_app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Counterexample 2.5: Late upload discarded 409; late parser rejected 409; post-180d wipe never reissues receipt."""
    import app.routers.audits as audits_mod
    from app.services.wipe_service import wipe_single_audit

    ac, reg = register_user(isolated_app, email="r2-ce25@test.com")
    wid = reg["user"]["workspace"]["id"]
    uid = reg["user"]["id"]
    try:
        # Part A: Late upload while another session wipes the audit mid-upload -> 409 MANIFEST_LOCKED & blob unlinked!
        aid_up = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        upload_golden_case(ac, aid_up, "case_01_clean_tt", [("CI_2026_001.pdf", "CI")])

        orig_read = audits_mod.read_upload_bounded
        blobs_before = {p.name for p in isolated_app.state.storage_dir.iterdir() if p.is_file()}

        async def _wipe_mid_upload(upload: Any, max_bytes: int) -> bytes:
            data = await orig_read(upload, max_bytes)
            other_db = isolated_app.state.session_factory()
            try:
                other_db.info["workspace_id"] = wid
                other_audit = other_db.execute(select(AuditRun).where(AuditRun.id == aid_up)).scalars().first()
                assert other_audit is not None
                wipe_single_audit(other_db, workspace_id=wid, audit=other_audit, trigger_mode="MANUAL_SINGLE", wiped_by=uid)
                other_db.commit()
            finally:
                other_db.close()
            return data

        monkeypatch.setattr(audits_mod, "read_upload_bounded", _wipe_mid_upload)
        late_up = ac.post(
            f"/api/v1/audits/{aid_up}/documents",
            files={"file": ("PL_late.xlsx", (GOLDEN_ROOT / "case_01_clean_tt" / "PL_2026_001.xlsx").read_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"doc_type": "PL"},
        )
        monkeypatch.undo()
        assert late_up.status_code == 409
        assert late_up.json()["detail"]["code"] == "MANIFEST_LOCKED"

        db = isolated_app.state.session_factory()
        try:
            db.info["workspace_id"] = wid
            up_docs = list(db.execute(select(UploadedDocument).where(UploadedDocument.audit_id == aid_up)).scalars().all())
            assert len(up_docs) == 1 and up_docs[0].storage_key is None
            assert up_docs[0].sha256_hash == "REDACTED"
        finally:
            db.close()
        blobs_after = {p.name for p in isolated_app.state.storage_dir.iterdir() if p.is_file()}
        assert len(blobs_after - blobs_before) == 0

        # Part B: Late parser completion AFTER maintenance recovery & wipe -> 409 PARSE_ATTEMPT_SUPERSEDED!
        from app.config import utc_now

        aid_lp = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        upload_golden_case(ac, aid_lp, "case_01_clean_tt", [("CI_2026_001.pdf", "CI")])

        orig_parse = audits_mod.run_parse_and_evaluate_async
        t_start = utc_now()
        set_clock_provider(lambda: t_start)

        async def _delayed_parse_after_recovery_and_wipe(*args: Any, **kwargs: Any) -> dict[str, Any]:
            res = await orig_parse(*args, **kwargs)
            # Advance clock past parse_timeout_seconds * 2 so maintenance recovers it, then wipe it!
            t_later = t_start + datetime.timedelta(seconds=settings.parse_timeout_seconds * 2 + 10)
            set_clock_provider(lambda: t_later)
            run_maintenance_cycle(isolated_app.state.engine, isolated_app.state.session_factory)

            other_db = isolated_app.state.session_factory()
            try:
                other_db.info["workspace_id"] = wid
                other_audit = other_db.execute(select(AuditRun).where(AuditRun.id == aid_lp)).scalars().first()
                assert other_audit is not None and other_audit.status == "UPLOADING"
                wipe_single_audit(other_db, workspace_id=wid, audit=other_audit, trigger_mode="MANUAL_SINGLE", wiped_by=uid)
                other_db.commit()
            finally:
                other_db.close()
            return res

        monkeypatch.setattr(audits_mod, "run_parse_and_evaluate_async", _delayed_parse_after_recovery_and_wipe)
        late_run = ac.post(f"/api/v1/audits/{aid_lp}/run")
        monkeypatch.undo()
        assert late_run.status_code == 409
        assert late_run.json()["detail"]["code"] == "PARSE_ATTEMPT_SUPERSEDED"

        db = isolated_app.state.session_factory()
        try:
            db.info["workspace_id"] = wid
            a_lp = db.execute(select(AuditRun).where(AuditRun.id == aid_lp)).scalars().first()
            assert a_lp is not None
            assert a_lp.status == "WIPED"
            assert a_lp.wiped_at is not None
            assert a_lp.summary_json.get("receipt_issued") is True
            eps = list(db.execute(select(ExtractedPayload).where(ExtractedPayload.audit_id == aid_lp)).scalars().all())
            assert all(not p.structured_json for p in eps)
        finally:
            db.close()
        assert ac.get("/api/v1/settings/quota").json()["audits_used"] == 0

        # Part C: Post-180d receipt purge -> repeat wipe returns receipt_expired=True WITHOUT reissuing receipt!
        t_after_180d = t_start + datetime.timedelta(days=185)
        set_clock_provider(lambda: t_after_180d)
        purge_res = run_maintenance_cycle(isolated_app.state.engine, isolated_app.state.session_factory)
        assert purge_res["purged_receipts_count"] >= 1
        set_clock_provider(lambda: t_start)

        repeat_wipe = ac.post(f"/api/v1/audits/{aid_lp}/wipe", json={"confirmed_irreversible": True})
        assert repeat_wipe.status_code == 200, repeat_wipe.text
        rw = repeat_wipe.json()
        assert rw["status"] == "WIPED"
        assert rw["already_wiped"] is True
        assert rw["receipt_expired"] is True
        assert rw["document_hashes"] == []

        db = isolated_app.state.session_factory()
        try:
            db.info["workspace_id"] = wid
            receipts = list(db.execute(select(WipeReceiptLog).where(WipeReceiptLog.audit_id == aid_lp)).scalars().all())
            assert receipts == []
        finally:
            db.close()
    finally:
        set_clock_provider(None)
        ac.close()


def test_r2_d03_d04_d05_p1_13_config_health_migration_and_resolve_date(
    isolated_app: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """D-03 staging/mixed origins/relative paths, D-04 exit code & 503 health, D-05 legacy migration, P1-13 date guard."""
    import json
    from alembic import command as alembic_command
    from alembic.config import Config as AlembicConfig
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, text

    import app.maintenance as maint_mod
    import app.services.wipe_service as wipe_mod

    # 1. D-03: staging/production reject mixed HTTP+HTTPS origins and relative storage/SQLite paths
    monkeypatch.delenv("TDG_JWT_SECRET", raising=False)
    abs_st = str((tmp_path / "abs_st").resolve())
    abs_db = f"sqlite:///{(tmp_path / 'abs.db').resolve().as_posix()}"

    for env_name in ("production", "staging"):
        mixed_origins = Settings(
            env=env_name,
            jwt_secret="S" * 48,
            cookie_secure=True,
            allowed_origins="https://app.tradedocguard.com,http://localhost:3000",
            storage_root=abs_st,
            database_url=abs_db,
        )
        with pytest.raises(RuntimeError, match="https://"):
            mixed_origins.validate_production_config()

        rel_storage = Settings(
            env=env_name,
            jwt_secret="S" * 48,
            cookie_secure=True,
            allowed_origins="https://app.tradedocguard.com",
            storage_root="./data/storage",
            database_url=abs_db,
        )
        with pytest.raises(RuntimeError, match="TDG_STORAGE_ROOT"):
            rel_storage.validate_production_config()

        rel_sqlite = Settings(
            env=env_name,
            jwt_secret="S" * 48,
            cookie_secure=True,
            allowed_origins="https://app.tradedocguard.com",
            storage_root=abs_st,
            database_url="sqlite:///./data/tradedocguard.db",
        )
        with pytest.raises(RuntimeError, match="TDG_DATABASE_URL"):
            rel_sqlite.validate_production_config()

        # Valid POSIX-absolute and OS-absolute paths pass cleanly
        Settings(
            env=env_name,
            jwt_secret="S" * 48,
            cookie_secure=True,
            allowed_origins="https://app.tradedocguard.com",
            storage_root="/var/lib/tradedocguard/storage",
            database_url="sqlite:////var/lib/tradedocguard/tradedocguard.db",
        ).validate_production_config()

    # 2. D-04: Maintenance CLI returns exit code 1 on failed wipe; /health degrades (503 in staging/production)
    ac, reg = register_user(isolated_app, email="r2-d04@test.com")
    wid = reg["user"]["workspace"]["id"]
    try:
        aid_fail = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        upload_golden_case(ac, aid_fail, "case_01_clean_tt", [("CI_2026_001.pdf", "CI")])
        past = datetime.datetime(2026, 12, 10, 0, 0, 0, tzinfo=datetime.timezone.utc)
        db = isolated_app.state.session_factory()
        try:
            db.info["workspace_id"] = wid
            a_f = db.execute(select(AuditRun).where(AuditRun.id == aid_fail)).scalars().first()
            assert a_f is not None
            a_f.expires_at = past
            db.commit()
        finally:
            db.close()

        # Force blob deletion failure during maintenance CLI run
        monkeypatch.setattr(wipe_mod, "delete_isolated_blob", lambda _k: False)
        orig_db_url = settings.database_url
        try:
            settings.database_url = str(isolated_app.state.engine.url)
            exit_code = maint_mod.main()
        finally:
            settings.database_url = orig_db_url
        monkeypatch.undo()
        assert exit_code == 1

        # /health must report degraded maintenance when failed_wipe_count > 0!
        h_dev = AuthedClient(isolated_app).get("/health")
        assert h_dev.json()["status"] == "degraded"
        assert h_dev.json()["checks"]["maintenance"]["ok"] is False
        assert h_dev.json()["checks"]["maintenance"]["failed_wipe_count"] >= 1

        # In staging/production with stale/missing heartbeat (>3h old), /health returns HTTP 503 degraded!
        from app.config import utc_now

        st_dir = tmp_path / "staging_storage"
        st_dir.mkdir(parents=True, exist_ok=True)
        stale_ts = (utc_now() - datetime.timedelta(hours=5)).isoformat()
        (st_dir / HEARTBEAT_FILENAME).write_text(
            json.dumps({"last_run_at": stale_ts, "failed_wipe_count": 0}),
            encoding="utf-8",
        )
        orig_vals = (
            settings.env,
            settings.jwt_secret,
            settings.cookie_secure,
            settings.allowed_origins,
            settings.storage_root,
            settings.disable_bg_maintenance,
        )
        try:
            settings.env = "staging"
            settings.jwt_secret = "S" * 48
            settings.cookie_secure = True
            settings.allowed_origins = "https://preview.tradedocguard.com"
            settings.disable_bg_maintenance = True
            st_app = create_app(
                database_url=f"sqlite:///{(tmp_path / 'staging.db').resolve().as_posix()}",
                storage_root=str(st_dir.resolve()),
            )
            with TestClient(st_app) as st_client:
                h_st = st_client.get("/health")
                assert h_st.status_code == 503
                assert h_st.json()["status"] == "degraded"
                assert h_st.json()["checks"]["maintenance"]["ok"] is False
                assert h_st.json()["checks"]["maintenance"]["stale"] is True
        finally:
            (
                settings.env,
                settings.jwt_secret,
                settings.cookie_secure,
                settings.allowed_origins,
                settings.storage_root,
                settings.disable_bg_maintenance,
            ) = orig_vals

        # 3. P1-13: resolve-date rejects unrelated non-ambiguous date fields (422 INVALID_DATE_RESOLUTION)
        aid_dt = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        upload_golden_case(ac, aid_dt, "case_01_clean_tt", [("CI_2026_001.pdf", "CI")])
        det_dt = ac.post(f"/api/v1/audits/{aid_dt}/run").json()
        assert det_dt["summary"]["ambiguous_dates"] == []
        bad_unrel = ac.post(
            f"/api/v1/audits/{aid_dt}/resolve-date",
            json={
                "doc_type": "CI",
                "field": "invoice_date",
                "resolved_iso_date": "2026-12-09",
                "expected_revision": det_dt["revision"],
            },
        )
        assert bad_unrel.status_code == 422
        assert bad_unrel.json()["detail"]["code"] == "INVALID_DATE_RESOLUTION"
    finally:
        ac.close()

    # 4. D-05: Legacy DB with duplicate wipe_receipt_logs + legacy status='EXPORTED' (p0_count=3) upgrades cleanly!
    legacy_db_path = tmp_path / "legacy_upgrade.db"
    legacy_db_url = f"sqlite:///{legacy_db_path.resolve().as_posix()}"
    backend_root = Path(__file__).resolve().parents[1]
    alembic_cfg = AlembicConfig(str(backend_root / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(backend_root / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", legacy_db_url)

    orig_env_db = settings.database_url
    monkeypatch.setenv("TDG_DATABASE_URL", legacy_db_url)
    try:
        alembic_command.upgrade(alembic_cfg, "1331679058f7")

        leg_eng = create_engine(legacy_db_url)
        try:
            with leg_eng.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO workspaces (id, name, billing_region, plan_tier, retention_days, created_at) "
                        "VALUES ('ws-leg-1', 'Legacy Co', 'INTL_USD', 'FREE', 7, '2026-12-01 00:00:00')"
                    )
                )
                conn.execute(
                    text(
                        "INSERT INTO audit_runs (id, workspace_id, is_demo, reference_no, trade_mode, lc_tolerance_pct, "
                        "status, revision, summary_json, human_verified_at, source_channel, created_at) "
                        "VALUES ('aud-exp-1', 'ws-leg-1', 0, 'LEG-001', 'TT', '0', 'EXPORTED', 2, "
                        "'{\"p0_count\": 3, \"p1_count\": 1}', '2026-12-05 10:00:00', 'WEB', '2026-12-01 00:00:00')"
                    )
                )
                # Insert TWO duplicate wipe_receipt_logs for the same (workspace_id, audit_id)
                conn.execute(
                    text(
                        "INSERT INTO wipe_receipt_logs (id, workspace_id, audit_id, document_hashes_json, "
                        "trigger_mode, wiped_by, wiped_at, receipt_expires_at) "
                        "VALUES ('rec-old', 'ws-leg-1', 'aud-dup-1', '[]', 'MANUAL_SINGLE', 'u1', "
                        "'2026-12-02 00:00:00', '2027-06-01 00:00:00')"
                    )
                )
                conn.execute(
                    text(
                        "INSERT INTO wipe_receipt_logs (id, workspace_id, audit_id, document_hashes_json, "
                        "trigger_mode, wiped_by, wiped_at, receipt_expires_at) "
                        "VALUES ('rec-new', 'ws-leg-1', 'aud-dup-1', '[]', 'MANUAL_SINGLE', 'u1', "
                        "'2026-12-03 00:00:00', '2027-06-02 00:00:00')"
                    )
                )
        finally:
            leg_eng.dispose()

        # Upgrade to head (0002_audit_hardening) -> MUST succeed without IntegrityError!
        alembic_command.upgrade(alembic_cfg, "head")

        check_eng = create_engine(legacy_db_url)
        try:
            with check_eng.connect() as conn:
                rec_ids = [r[0] for r in conn.execute(text("SELECT id FROM wipe_receipt_logs")).fetchall()]
                assert rec_ids == ["rec-new"]

                row = conn.execute(
                    text("SELECT status, exported_at FROM audit_runs WHERE id = 'aud-exp-1'")
                ).fetchone()
                assert row is not None
                assert row[0] == "AUDITED_FAIL"
                assert row[1] is not None
        finally:
            check_eng.dispose()
    finally:
        settings.database_url = orig_env_db
