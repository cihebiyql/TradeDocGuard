"""Full-stack API & Golden Fixtures Integration TDD Suite (I-API-01 through I-API-24).

Strictly ZERO mocks for doc_core, trade_domain, SQLAlchemy SQLite WAL DB, disk storage, or PDF renderer.
Consumes real golden fixtures under fixtures/golden/case_01..case_05.
"""

from __future__ import annotations

import hashlib
import hmac
import io
import json
from pathlib import Path
from typing import Any

import pdfplumber
from sqlalchemy import select, text

from app.config import settings
from app.models import AuditRun, ExtractedPayload, SubscriptionQuota, UploadedDocument, User, WipeReceiptLog, Workspace
from app.services.quota_service import apply_plan_upgrade
from tests.conftest import (
    GOLDEN_ROOT,
    AuthedClient,
    add_member_and_login,
    register_user,
    upload_golden_case,
)


def _upgrade_ws(app: Any, workspace_id: str, plan_tier: str = "FORWARDER") -> None:
    db = app.state.session_factory()
    try:
        ws = db.execute(select(Workspace).where(Workspace.id == workspace_id)).scalars().first()
        assert ws is not None
        db.info["workspace_id"] = ws.id
        apply_plan_upgrade(db, ws, plan_tier=plan_tier)
        db.commit()
    finally:
        db.close()


# ─── I-API-01..03 Auth, Demo, List ───


def test_i_api_01_register_login_initial_quota_and_retention(isolated_app: Any) -> None:
    ac, reg = register_user(isolated_app, email="ops@nova-export.test", password="TradePass2026!")
    try:
        # Check Argon2id + DB defaults
        db = isolated_app.state.session_factory()
        try:
            u = db.execute(select(User).execution_options(allow_system_bypass=True)).scalars().first()
            assert u is not None and u.password_hash.startswith("$argon2id$") and "TradePass2026!" not in u.password_hash
            assert u.role == "ADMIN"
            ws = db.execute(select(Workspace).where(Workspace.id == u.workspace_id)).scalars().first()
            assert ws is not None and ws.plan_tier == "FREE" and ws.retention_days == 7
            db.info["workspace_id"] = ws.id
            q = db.execute(select(SubscriptionQuota)).scalars().first()
            assert q is not None and q.audits_limit == 2 and q.audits_used == 0
        finally:
            db.close()

        me = ac.get("/api/v1/auth/me")
        assert me.status_code == 200 and me.json()["user"]["email"] == "ops@nova-export.test"
        quota = ac.get("/api/v1/settings/quota")
        assert quota.status_code == 200 and quota.json()["audits_limit"] == 2 and quota.json()["retention_days"] == 7
    finally:
        ac.close()


def test_i_api_02_public_demo_audit_readonly_zero_db_writes(isolated_app: Any) -> None:
    ac = AuthedClient(isolated_app)
    try:
        resp = ac.get("/api/v1/demo/audit")
        assert resp.status_code == 200
        body = resp.json()
        assert body["is_demo"] is True and body["readonly"] is True
        hits = {f["rule_id"] for f in body["findings"] if f["severity"] in ("P0", "P1")}
        assert {"R01", "R09", "R14"}.issubset(hits)
        assert any(f["anchors_json"] for f in body["findings"] if f["rule_id"] == "R01")

        # Confirm zero DB writes
        db = isolated_app.state.session_factory()
        try:
            assert db.execute(select(AuditRun).execution_options(allow_system_bypass=True)).scalars().all() == []
            assert db.execute(select(UploadedDocument).execution_options(allow_system_bypass=True)).scalars().all() == []
        finally:
            db.close()
    finally:
        ac.close()


def test_i_api_03_audits_pagination_filter_search_and_desensitized_list(isolated_app: Any) -> None:
    ac, reg = register_user(isolated_app)
    wid = reg["user"]["workspace"]["id"]
    uid = reg["user"]["id"]
    try:
        db = isolated_app.state.session_factory()
        try:
            db.info["workspace_id"] = wid
            statuses = ["AUDITED_FAIL", "AUDITED_WARN", "AUDITED_PASS", "WIPED"]
            for i in range(23):
                st = statuses[i % len(statuses)]
                db.add(
                    AuditRun(
                        workspace_id=wid,
                        created_by=uid,
                        reference_no=f"INV-2026-{i + 1:03d}",
                        status=st,
                        summary_json={
                            "buyer_name": "PACIFIC BUILD SUPPLY LLC" if i == 1 else f"BUYER-{i}",
                            "p0_count": 3 if st == "AUDITED_FAIL" else 0,
                        },
                    )
                )
            db.commit()
        finally:
            db.close()

        p1 = ac.get("/api/v1/audits?page=1&page_size=20").json()
        p2 = ac.get("/api/v1/audits?page=2&page_size=20").json()
        assert p1["total"] == 23 and len(p1["items"]) == 20 and len(p2["items"]) == 3
        assert p1["status_counts"]["AUDITED_FAIL"] == 6
        assert "structured_json" not in json.dumps(p1)

        fail_only = ac.get("/api/v1/audits?status=AUDITED_FAIL").json()
        assert fail_only["total"] == 6 and all(x["status"] == "AUDITED_FAIL" for x in fail_only["items"])

        searched = ac.get("/api/v1/audits?q=pacific").json()
        assert searched["total"] == 1 and searched["items"][0]["reference_no"] == "INV-2026-002"
    finally:
        ac.close()


# ─── I-API-04..09 All 5 Golden Dirty Fixtures End-to-End ───


def test_i_api_04_golden_case_01_clean_tt_pass_and_deduct_1_quota(isolated_app: Any) -> None:
    ac, _ = register_user(isolated_app)
    try:
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        docs = upload_golden_case(
            ac, aid, "case_01_clean_tt", [("CI_2026_001.pdf", "CI"), ("PL_2026_001.xlsx", "PL"), ("Draft_BL_2026_001.pdf", "BL")]
        )
        assert all(d["parse_tier"] == "L1" and d["gate_status"] == "PASSED_L1" and len(d["sha256_hash"]) == 64 for d in docs)

        run_r = ac.post(f"/api/v1/audits/{aid}/run", json={"idempotency_key": "k-case-01"})
        assert run_r.status_code == 200, run_r.text
        detail = run_r.json()
        assert detail["status"] == "AUDITED_PASS"
        assert detail["summary"]["p0_count"] == 0 and detail["summary"]["p1_count"] == 0
        by_rule = {f["rule_id"]: f["severity"] for f in detail["findings"]}
        for r in ("R08", "R21", "R26", "R28", "R29"):
            assert by_rule[r] == "SKIPPED"

        quota = ac.get("/api/v1/settings/quota").json()
        assert quota["audits_used"] == 1
    finally:
        ac.close()


def test_i_api_05_golden_case_02_hits_r01_r09_r14_with_dual_anchors(isolated_app: Any) -> None:
    ac, _ = register_user(isolated_app)
    try:
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        upload_golden_case(
            ac, aid, "case_02_math_and_weight_trap", [("CI_2026_002.pdf", "CI"), ("PL_2026_002.xlsx", "PL"), ("Draft_BL_2026_002.pdf", "BL")]
        )
        detail = ac.post(f"/api/v1/audits/{aid}/run").json()
        assert detail["status"] == "AUDITED_FAIL"
        p0s = {f["rule_id"]: f for f in detail["findings"] if f["severity"] == "P0"}
        assert {"R01", "R09", "R14"}.issubset(p0s.keys())
        r01_anc = p0s["R01"]["anchors_json"][0]
        assert r01_anc["kind"] == "pdf_rect" and r01_anc["page"] == 1 and 0.0 <= r01_anc["x0"] < r01_anc["x1"] <= 1.0
        r09_anc = p0s["R09"]["anchors_json"][0]
        assert r09_anc["kind"] == "excel_cell" and r09_anc["sheet"] == "Packing List" and r09_anc["row"] == 10
    finally:
        ac.close()


def test_i_api_06_golden_case_03_lc_entity_date_drift_r27_p1(isolated_app: Any) -> None:
    ac, _ = register_user(isolated_app)
    try:
        aid = ac.post("/api/v1/audits", json={"trade_mode": "LC", "lc_tolerance_pct": "0"}).json()["id"]
        upload_golden_case(
            ac,
            aid,
            "case_03_lc_entity_date_drift",
            [("CI_2026_003.pdf", "CI"), ("PL_2026_003.xlsx", "PL"), ("Draft_BL_2026_003.pdf", "BL"), ("LC_MT700_2026_003.pdf", "LC")],
        )
        detail = ac.post(f"/api/v1/audits/{aid}/run").json()
        assert detail["status"] == "AUDITED_FAIL"
        alerts = {f["rule_id"]: f for f in detail["findings"] if f["severity"] in ("P0", "P1")}
        assert alerts["R20"]["severity"] == "P0"
        assert alerts["R24"]["severity"] == "P0" and alerts["R24"]["detail_json"]["diff_segments"]
        assert alerts["R27"]["severity"] == "P1" and alerts["R27"]["waivable"] is True
        assert alerts["R28"]["severity"] == "P0"
    finally:
        ac.close()


def test_i_api_07_golden_case_04_35sku_multipage_line22_trap(isolated_app: Any) -> None:
    ac, _ = register_user(isolated_app)
    try:
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        docs = upload_golden_case(
            ac,
            aid,
            "case_04_multipage_complex",
            [("CI_2026_004_MultiPage.pdf", "CI"), ("PL_2026_004_MultiPage.xlsx", "PL"), ("Draft_BL_2026_004.pdf", "BL")],
        )
        assert docs[0]["page_count"] == 2
        detail = ac.post(f"/api/v1/audits/{aid}/run").json()
        assert detail["status"] == "AUDITED_FAIL"
        r01_p0 = [f for f in detail["findings"] if f["rule_id"] == "R01" and f["severity"] == "P0"]
        assert len(r01_p0) == 1 and r01_p0[0]["detail_json"]["line_no"] == 22 and r01_p0[0]["detail_json"]["diff"] == "0.10"
        assert r01_p0[0]["anchors_json"][0]["kind"] == "pdf_rect"
    finally:
        ac.close()


def test_i_api_08_golden_case_05_corrupt_encrypted_scanned_zero_quota(isolated_app: Any) -> None:
    ac, _ = register_user(isolated_app)
    try:
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]

        enc = ac.post(
            f"/api/v1/audits/{aid}/documents",
            files={"file": ("CI_encrypted.pdf", (GOLDEN_ROOT / "case_05_corrupt_and_scanned" / "CI_encrypted.pdf").read_bytes(), "application/pdf")},
            data={"doc_type": "CI"},
        )
        assert enc.status_code == 422 and enc.json()["detail"]["gate_error_code"] == "ENCRYPTED_PDF"

        cor = ac.post(
            f"/api/v1/audits/{aid}/documents",
            files={"file": ("PL_corrupt.pdf", (GOLDEN_ROOT / "case_05_corrupt_and_scanned" / "PL_corrupt.pdf").read_bytes(), "application/pdf")},
            data={"doc_type": "PL"},
        )
        assert cor.status_code == 422 and cor.json()["detail"]["gate_error_code"] == "CORRUPT_PDF"

        scn = ac.post(
            f"/api/v1/audits/{aid}/documents",
            files={"file": ("Draft_BL_scanned_no_text.pdf", (GOLDEN_ROOT / "case_05_corrupt_and_scanned" / "Draft_BL_scanned_no_text.pdf").read_bytes(), "application/pdf")},
            data={"doc_type": "BL"},
        )
        assert scn.status_code == 201 and scn.json()["gate_error_code"] == "NO_TEXT_LAYER_REQUIRES_L2_OCR"

        run_blocked = ac.post(f"/api/v1/audits/{aid}/run")
        assert run_blocked.status_code == 422
        assert ac.get("/api/v1/settings/quota").json()["audits_used"] == 0
    finally:
        ac.close()


def test_i_api_09_patch_doc_l2_unavailable_skip_and_idempotent_run(isolated_app: Any) -> None:
    ac, _ = register_user(isolated_app)
    try:
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        d_ci, d_pl = upload_golden_case(ac, aid, "case_01_clean_tt", [("CI_2026_001.pdf", "CI"), ("PL_2026_001.xlsx", "PL")])
        scn = ac.post(
            f"/api/v1/audits/{aid}/documents",
            files={"file": ("Draft_BL_scanned_no_text.pdf", (GOLDEN_ROOT / "case_05_corrupt_and_scanned" / "Draft_BL_scanned_no_text.pdf").read_bytes(), "application/pdf")},
            data={"doc_type": "BL"},
        ).json()

        l2_try = ac.patch(f"/api/v1/audits/{aid}/documents/{scn['id']}", json={"l2_authorized": True})
        assert l2_try.status_code == 422 and l2_try.json()["detail"]["code"] == "l2_unavailable"
        assert "L2_VISION_API_KEY" not in l2_try.text

        assert ac.patch(f"/api/v1/audits/{aid}/documents/{scn['id']}", json={"parse_tier": "SKIPPED"}).status_code == 200
        assert ac.patch(f"/api/v1/audits/{aid}/documents/{d_pl['id']}", json={"sheet_selector": "Packing List"}).status_code == 200
        assert ac.patch(f"/api/v1/audits/{aid}/documents/{d_ci['id']}", json={"page_range": "1-1", "doc_type": "CI"}).status_code == 200

        r1 = ac.post(f"/api/v1/audits/{aid}/run", json={"idempotency_key": "idem-99"})
        r2 = ac.post(f"/api/v1/audits/{aid}/run", json={"idempotency_key": "idem-99"})
        assert r1.status_code == 200 and r2.status_code == 200
        assert ac.get("/api/v1/settings/quota").json()["audits_used"] == 1
    finally:
        ac.close()


# ─── I-API-10..12 Range PDF Stream & Excel Sheet Preview ───


def test_i_api_10_and_11_authenticated_pdf_range_stream_206_416_401_404(isolated_app: Any) -> None:
    ac_a, _ = register_user(isolated_app, email="a@test.com")
    ac_b, _ = register_user(isolated_app, email="b@test.com")
    anon = AuthedClient(isolated_app)
    try:
        aid = ac_a.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        raw = (GOLDEN_ROOT / "case_04_multipage_complex" / "CI_2026_004_MultiPage.pdf").read_bytes()
        doc = upload_golden_case(ac_a, aid, "case_04_multipage_complex", [("CI_2026_004_MultiPage.pdf", "CI")])[0]
        url = f"/api/v1/audits/{aid}/documents/{doc['id']}/stream"

        full = ac_a.get(url)
        assert full.status_code == 200 and full.headers["accept-ranges"] == "bytes" and full.content == raw

        p1 = ac_a.get(url, headers={"Range": "bytes=0-1023"})
        assert p1.status_code == 206 and p1.headers["content-range"] == f"bytes 0-1023/{len(raw)}" and p1.content == raw[:1024]

        p2 = ac_a.get(url, headers={"Range": "bytes=1024-2047"})
        assert p2.status_code == 206 and p2.content == raw[1024:2048]

        oob = ac_a.get(url, headers={"Range": "bytes=99999-100500"})
        assert oob.status_code == 416 and oob.headers["content-range"] == f"bytes */{len(raw)}"

        assert anon.get(url).status_code == 401
        cross = ac_b.get(url, headers={"Range": "bytes=0-511"})
        assert cross.status_code in (403, 404) and b"%PDF-" not in cross.content
    finally:
        ac_a.close()
        ac_b.close()
        anon.close()


def test_i_api_12_excel_sheet_preview_grid_and_pdf_reject(isolated_app: Any) -> None:
    ac, _ = register_user(isolated_app)
    try:
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        d_ci, d_pl = upload_golden_case(ac, aid, "case_02_math_and_weight_trap", [("CI_2026_002.pdf", "CI"), ("PL_2026_002.xlsx", "PL")])
        grid = ac.get(f"/api/v1/audits/{aid}/documents/{d_pl['id']}/sheet-preview")
        assert grid.status_code == 200
        g = grid.json()
        assert "Packing List" in g["sheets"] and g["row_count"] == 11 and g["col_count"] == 8
        row10 = next(r for r in g["rows"] if r["row"] == 10)
        vals = {c["col"]: c["raw_text"] for c in row10["cells"]}
        assert vals[6] == "420.5" and vals[7] == "410"

        bad = ac.get(f"/api/v1/audits/{aid}/documents/{d_ci['id']}/sheet-preview")
        assert bad.status_code in (400, 422)
    finally:
        ac.close()


# ─── I-API-13..18 Dual-Track Resolve, 3-Mode Amendment, Watermarked Draft PDF ───


def test_i_api_13_and_14_and_15_dual_track_resolve_amendment_and_whitelabel(isolated_app: Any) -> None:
    ac_exp, reg_exp = register_user(isolated_app, email="exp@test.com")
    ac_fwd, reg_fwd = register_user(isolated_app, email="fwd@test.com")
    _upgrade_ws(isolated_app, reg_exp["user"]["workspace"]["id"], "EXPORTER")
    _upgrade_ws(isolated_app, reg_fwd["user"]["workspace"]["id"], "FORWARDER")
    try:
        # Case 02 on EXPORTER: PARSER_FIX R01 (free re-run, optimistic lock, excluded from amendment)
        aid = ac_exp.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        d_ci, d_pl, d_bl = upload_golden_case(
            ac_exp, aid, "case_02_math_and_weight_trap", [("CI_2026_002.pdf", "CI"), ("PL_2026_002.xlsx", "PL"), ("Draft_BL_2026_002.pdf", "BL")]
        )
        detail = ac_exp.post(f"/api/v1/audits/{aid}/run").json()
        r01 = next(f for f in detail["findings"] if f["rule_id"] == "R01" and f["severity"] == "P0")
        r14 = next(f for f in detail["findings"] if f["rule_id"] == "R14" and f["severity"] == "P0")

        # Negative correction rejected 422
        assert ac_exp.post(
            f"/api/v1/audits/{aid}/findings/{r01['id']}/resolve",
            json={"mode": "PARSER_FIX", "target_doc_id": d_ci["id"], "field_path": "line_items.1.line_total", "corrected_value": "-100", "revision": 1},
        ).status_code == 422

        # Valid PARSER_FIX -> revision=2, quota unchanged (still 1!)
        fixed = ac_exp.post(
            f"/api/v1/audits/{aid}/findings/{r01['id']}/resolve",
            json={"mode": "PARSER_FIX", "target_doc_id": d_ci["id"], "field_path": "line_items.1.line_total", "corrected_value": "18500.00", "revision": 1},
        )
        assert fixed.status_code == 200 and fixed.json()["revision"] == 2
        assert any(f["rule_id"] == "R01" and f["status"] == "RESOLVED_PARSER" for f in fixed.json()["findings"])
        assert ac_exp.get("/api/v1/settings/quota").json()["audits_used"] == 1

        # Stale revision=1 -> 409 Conflict
        r14_new = next(f for f in fixed.json()["findings"] if f["rule_id"] == "R14" and f["severity"] == "P0")
        assert ac_exp.post(
            f"/api/v1/audits/{aid}/findings/{r14_new['id']}/resolve",
            json={"mode": "DOCUMENT_DEFECT", "target_doc_id": d_pl["id"], "suggested_value": "120", "apply_to_draft_pdf": True, "revision": 1},
        ).status_code == 409

        # Valid internal PL DOCUMENT_DEFECT -> draft override saved
        assert ac_exp.post(
            f"/api/v1/audits/{aid}/findings/{r14_new['id']}/resolve",
            json={"mode": "DOCUMENT_DEFECT", "target_doc_id": d_pl["id"], "suggested_value": "120", "apply_to_draft_pdf": True, "revision": 2},
        ).status_code == 200

        # Amendment: excludes PARSER_FIX R01, includes R09 & R14, EXPORTER = BRANDED
        for lang in ("en", "zh", "bilingual"):
            am = ac_exp.get(f"/api/v1/audits/{aid}/amendment?lang={lang}")
            assert am.status_code == 200
            d_am = am.json()
            assert d_am["footer_brand_mode"] == "BRANDED" and "TradeDocGuard" in d_am["text"]
            assert "R01" not in d_am["text"] and "R14" in d_am["text"]

        # Case 03 on FORWARDER: external B/L readonly guard, R27 P1 waive ok, R28 P0 waive forbidden, WHITE_LABEL
        aid3 = ac_fwd.post("/api/v1/audits", json={"trade_mode": "LC"}).json()["id"]
        _, _, d_bl3, _ = upload_golden_case(
            ac_fwd,
            aid3,
            "case_03_lc_entity_date_drift",
            [("CI_2026_003.pdf", "CI"), ("PL_2026_003.xlsx", "PL"), ("Draft_BL_2026_003.pdf", "BL"), ("LC_MT700_2026_003.pdf", "LC")],
        )
        det3 = ac_fwd.post(f"/api/v1/audits/{aid3}/run").json()
        r24 = next(f for f in det3["findings"] if f["rule_id"] == "R24" and f["severity"] == "P0")
        r27 = next(f for f in det3["findings"] if f["rule_id"] == "R27" and f["severity"] == "P1")
        r28 = next(f for f in det3["findings"] if f["rule_id"] == "R28" and f["severity"] == "P0")

        # External BL apply_to_draft_pdf=True rejected
        assert ac_fwd.post(
            f"/api/v1/audits/{aid3}/findings/{r24['id']}/resolve",
            json={"mode": "DOCUMENT_DEFECT", "target_doc_id": d_bl3["id"], "apply_to_draft_pdf": True},
        ).status_code == 422

        # External BL DOCUMENT_DEFECT ok (stays CONFIRMED_DEFECT, never PASS)
        res_bl = ac_fwd.post(
            f"/api/v1/audits/{aid3}/findings/{r24['id']}/resolve",
            json={"mode": "DOCUMENT_DEFECT", "target_doc_id": d_bl3["id"], "suggested_value": "APEX GLOBAL TRADING PVT LTD"},
        )
        assert res_bl.status_code == 200
        assert any(f["rule_id"] == "R24" and f["status"] == "CONFIRMED_DEFECT" for f in res_bl.json()["findings"])

        # R27 P1 waive ok, R28 P0 waive forbidden
        assert ac_fwd.post(f"/api/v1/audits/{aid3}/findings/{r27['id']}/resolve", json={"mode": "WAIVE", "waive_reason": "UCP 600 verified"}).status_code == 200
        assert ac_fwd.post(f"/api/v1/audits/{aid3}/findings/{r28['id']}/resolve", json={"mode": "WAIVE", "waive_reason": "try waive p0"}).status_code == 422

        am_fwd = ac_fwd.get(f"/api/v1/audits/{aid3}/amendment?lang=en").json()
        assert am_fwd["footer_brand_mode"] == "WHITE_LABEL" and "TradeDocGuard" not in am_fwd["text"]
    finally:
        ac_exp.close()
        ac_fwd.close()


def test_i_api_16_17_18_draft_pdf_pdfplumber_watermark_ssrf_and_clean_amendment(isolated_app: Any) -> None:
    ac, _ = register_user(isolated_app)
    try:
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        upload_golden_case(ac, aid, "case_02_math_and_weight_trap", [("CI_2026_002.pdf", "CI"), ("PL_2026_002.xlsx", "PL")])
        ac.post(f"/api/v1/audits/{aid}/run")

        # I-API-17: human_verified=false rejected 422 & SSRF blocked 422
        assert ac.post(f"/api/v1/audits/{aid}/export/draft-pdf", json={"human_verified": False, "include_docs": ["CI"]}).status_code == 422
        ssrf = ac.post(
            f"/api/v1/audits/{aid}/export/draft-pdf",
            json={"human_verified": True, "include_docs": ["CI"], "custom_note": '<img src="file:///etc/passwd">'},
        )
        assert ssrf.status_code == 422 and ssrf.json()["detail"]["code"] == "SECURITY_URL_BLOCKED"

        # I-API-16: Real PDF generated & re-read with real pdfplumber verifying watermark on every page
        ok = ac.post(f"/api/v1/audits/{aid}/export/draft-pdf", json={"human_verified": True, "include_docs": ["CI"]})
        assert ok.status_code == 200 and ok.headers["content-type"] == "application/pdf" and ok.content.startswith(b"%PDF-")
        with pdfplumber.open(io.BytesIO(ok.content)) as pdf:
            assert len(pdf.pages) >= 1
            for pg in pdf.pages:
                assert "DRAFT REFERENCE" in (pg.extract_text() or "")
        assert ac.get(f"/api/v1/audits/{aid}").json()["human_verified_at"] is not None

        # I-API-18: invalid lang=jp -> 422; clean case_01 -> sections=[]
        aid_clean = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        upload_golden_case(ac, aid_clean, "case_01_clean_tt", [("CI_2026_001.pdf", "CI"), ("PL_2026_001.xlsx", "PL"), ("Draft_BL_2026_001.pdf", "BL")])
        ac.post(f"/api/v1/audits/{aid_clean}/run")
        assert ac.get(f"/api/v1/audits/{aid_clean}/amendment?lang=jp").status_code == 422
        am_ok = ac.get(f"/api/v1/audits/{aid_clean}/amendment?lang=en").json()
        assert am_ok["sections"] == [] and am_ok["item_count"] == 0
    finally:
        ac.close()


# ─── I-API-19..20 Masters Flywheel & CRUD ───


def test_i_api_19_and_20_promote_masters_and_crud(isolated_app: Any) -> None:
    ac, _ = register_user(isolated_app)
    try:
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        upload_golden_case(ac, aid, "case_01_clean_tt", [("CI_2026_001.pdf", "CI"), ("PL_2026_001.xlsx", "PL"), ("Draft_BL_2026_001.pdf", "BL")])
        ac.post(f"/api/v1/audits/{aid}/run")

        p1 = ac.post(f"/api/v1/audits/{aid}/promote-masters")
        assert p1.status_code == 200 and p1.json()["promoted_parties"] >= 2 and p1.json()["promoted_hs_codes"] == 2
        p2 = ac.post(f"/api/v1/audits/{aid}/promote-masters")
        assert p2.status_code == 200 and p2.json()["promoted_parties"] == 0 and p2.json()["promoted_hs_codes"] == 0

        parties = ac.get("/api/v1/masters/parties").json()["items"]
        hs_codes = ac.get("/api/v1/masters/hs-codes").json()["items"]
        assert any(p["source"] == "AUTO_PROMOTED" and "HARBORLINE" in p["canonical_name"] for p in parties)
        assert {h["hs_code"] for h in hs_codes} == {"85044099", "85444221"}

        # I-API-20: Manual CRUD + 409 conflict + 422 invalid HS & XSS
        c_party = ac.post("/api/v1/masters/parties", json={"party_role": "CONSIGNEE", "canonical_name": "ACME GMBH", "canonical_address": "BERLIN"})
        assert c_party.status_code == 201 and c_party.json()["source"] == "MANUAL"
        assert ac.post("/api/v1/masters/parties", json={"party_role": "CONSIGNEE", "canonical_name": "ACME GMBH"}).status_code == 409
        assert ac.post("/api/v1/masters/parties", json={"party_role": "CONSIGNEE", "canonical_name": "<script>x</script>"}).status_code == 422

        c_hs = ac.post("/api/v1/masters/hs-codes", json={"hs_code": "8504.40.9990", "description": "Inverter"})
        assert c_hs.status_code == 201 and c_hs.json()["hs_code"] == "8504409990"
        assert ac.post("/api/v1/masters/hs-codes", json={"hs_code": "8504.40.9990"}).status_code == 409
        assert ac.post("/api/v1/masters/hs-codes", json={"hs_code": "85044"}).status_code == 422
        assert ac.post("/api/v1/masters/hs-codes", json={"hs_code": "8504AB"}).status_code == 422

        hid = c_hs.json()["id"]
        assert ac.patch(f"/api/v1/masters/hs-codes/{hid}", json={"description": "Power Inverter"}).status_code == 200
        assert ac.delete(f"/api/v1/masters/hs-codes/{hid}").status_code == 204
        assert ac.delete(f"/api/v1/masters/hs-codes/{hid}").status_code == 404
    finally:
        ac.close()


# ─── I-API-21..22 Atomic Wipe, Retention & RBAC ───


def test_i_api_21_and_22_atomic_wipe_180d_receipt_retention_and_rbac(isolated_app: Any) -> None:
    ac_a, reg_a = register_user(isolated_app, email="admin-a@test.com")
    wid_a = reg_a["user"]["workspace"]["id"]
    _upgrade_ws(isolated_app, wid_a, "EXPORTER")
    ac_mem, _ = add_member_and_login(isolated_app, workspace_id=wid_a, email="mem-a@test.com")
    ac_b, _ = register_user(isolated_app, email="admin-b@test.com")
    try:
        # Audit 1 on WS A
        aid1 = ac_a.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        d_ci, d_pl, _ = upload_golden_case(
            ac_a, aid1, "case_02_math_and_weight_trap", [("CI_2026_002.pdf", "CI"), ("PL_2026_002.xlsx", "PL"), ("Draft_BL_2026_002.pdf", "BL")]
        )
        ac_a.post(f"/api/v1/audits/{aid1}/run")
        ac_a.post(f"/api/v1/audits/{aid1}/promote-masters")

        # Capture real storage files before wipe
        db = isolated_app.state.session_factory()
        try:
            db.info["workspace_id"] = wid_a
            skeys = [d.storage_key for d in db.execute(select(UploadedDocument).where(UploadedDocument.audit_id == aid1)).scalars().all()]
            assert len(skeys) == 3 and all(k and (isolated_app.state.storage_dir / k).exists() for k in skeys)
            sec_del = db.execute(text("PRAGMA secure_delete;")).scalar()
            assert sec_del == 1
        finally:
            db.close()

        # Single audit wipe
        w1 = ac_a.post(f"/api/v1/audits/{aid1}/wipe", json={"confirmed_irreversible": True})
        assert w1.status_code == 200 and len(w1.json()["document_hashes"]) == 3
        assert all(not (isolated_app.state.storage_dir / k).exists() for k in skeys if k)

        # Idempotent second wipe -> no duplicate log
        w2 = ac_a.post(f"/api/v1/audits/{aid1}/wipe", json={"confirmed_irreversible": True})
        assert w2.status_code == 200 and w2.json()["already_wiped"] is True

        # Wiped state enforcement
        assert ac_a.get(f"/api/v1/audits/{aid1}/documents/{d_ci['id']}/stream").status_code == 410
        assert ac_a.get(f"/api/v1/audits/{aid1}/documents/{d_pl['id']}/sheet-preview").status_code == 410
        assert ac_a.post(f"/api/v1/audits/{aid1}/export/draft-pdf", json={"human_verified": True, "include_docs": ["CI"]}).status_code == 409
        assert ac_a.get("/api/v1/audits?q=PACIFIC").json()["total"] == 0
        # Masters survived wipe!
        assert ac_a.get("/api/v1/masters/parties").json()["total"] >= 2

        # I-API-22: Member 403, Admin retention, Admin wipe-all isolates WS B
        assert ac_mem.patch("/api/v1/settings/retention", json={"retention_days": 1}).status_code == 403
        assert ac_mem.post("/api/v1/settings/wipe-all", json={"confirm_text": "WIPE ALL", "acknowledged": True}).status_code == 403

        assert ac_a.patch("/api/v1/settings/retention", json={"retention_days": 15}).status_code == 422
        assert ac_a.patch("/api/v1/settings/retention", json={"retention_days": 1}).status_code == 200

        aid2 = ac_a.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        upload_golden_case(ac_a, aid2, "case_01_clean_tt", [("CI_2026_001.pdf", "CI")])
        aid_b = ac_b.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        upload_golden_case(ac_b, aid_b, "case_01_clean_tt", [("CI_2026_001.pdf", "CI")])

        assert ac_a.post("/api/v1/settings/wipe-all", json={"confirm_text": "wipe", "acknowledged": True}).status_code == 422
        wa = ac_a.post("/api/v1/settings/wipe-all", json={"confirm_text": "WIPE ALL", "acknowledged": True})
        assert wa.status_code == 200 and wa.json()["wiped_count"] == 1
        assert ac_b.get(f"/api/v1/audits/{aid_b}").json()["status"] == "UPLOADING"

        logs = ac_a.get("/api/v1/settings/wipe-logs?trigger_mode=MANUAL_ALL").json()
        assert logs["total"] == 1
    finally:
        ac_a.close()
        ac_mem.close()
        ac_b.close()


# ─── I-API-23..24 MoR HMAC Webhook, CN Invoice, Boss-Pay Link ───


def test_i_api_23_and_24_mor_hmac_webhook_cn_invoice_and_boss_pay(isolated_app: Any) -> None:
    ac_us, reg_us = register_user(isolated_app, email="us@test.com", billing_region="INTL_USD")
    ac_cn, reg_cn = register_user(isolated_app, email="cn@test.com", billing_region="CN_CNY")
    wid_us = reg_us["user"]["workspace"]["id"]
    raw_client = AuthedClient(isolated_app)
    try:
        # I-API-23: MoR HMAC webhook
        settings.mor_webhook_secret = "test_whsec_super_secret_key"
        evt = {"event_id": "evt_sub_001", "workspace_id": wid_us, "plan_tier": "FORWARDER", "provider_customer_id": "cus_123"}
        payload_bytes = json.dumps(evt).encode("utf-8")
        good_sig = hmac.new(settings.mor_webhook_secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()

        assert raw_client.post("/api/v1/billing/webhooks/mor", include_csrf=False, content=payload_bytes).status_code == 401
        assert raw_client.post("/api/v1/billing/webhooks/mor", include_csrf=False, content=payload_bytes, headers={"X-MoR-Signature": "deadbeef"}).status_code == 401

        ok1 = raw_client.post("/api/v1/billing/webhooks/mor", include_csrf=False, content=payload_bytes, headers={"X-MoR-Signature": f"sha256={good_sig}"})
        assert ok1.status_code == 200 and ok1.json()["audits_limit"] == 200 and ok1.json()["l2_pages_limit"] == 150

        ok2 = raw_client.post("/api/v1/billing/webhooks/mor", include_csrf=False, content=payload_bytes, headers={"X-MoR-Signature": good_sig})
        assert ok2.status_code == 200 and ok2.json()["idempotent_replay"] is True

        # I-API-24: CN invoice + cross-region block + reservation fallback + boss-pay desensitized
        cn_ok = ac_cn.post(
            "/api/v1/billing/cn-invoice-request",
            json={
                "company_name": "宁波精密紧固件有限公司",
                "tax_id": "91330200MA2812345X",
                "invoice_type": "VAT_SPECIAL",
                "plan_code": "FORWARDER_CNY",
                "contact_name": "张经理",
                "contact_phone": "13800138000",
            },
        )
        assert cn_ok.status_code == 201 and cn_ok.json()["reservation_no"].startswith("CNINV-")

        # 10-char bad tax_id -> 422
        assert ac_cn.post(
            "/api/v1/billing/cn-invoice-request",
            json={
                "company_name": "测试公司",
                "tax_id": "1234567890",
                "invoice_type": "VAT_SPECIAL",
                "plan_code": "FORWARDER_CNY",
                "contact_name": "张",
                "contact_phone": "13800138000",
            },
        ).status_code == 422

        # Cross-region arbitrage block: US workspace requesting CNY plan -> 422
        assert ac_us.post("/api/v1/billing/checkout", json={"plan_code": "FORWARDER_CNY"}).status_code == 422

        # Unconfigured MoR API key -> graceful reservation mode, zero env var leaks
        q_us = ac_us.get("/api/v1/settings/quota")
        assert q_us.status_code == 200 and q_us.json()["checkout_mode"] == "reservation"
        assert "MOR_API_KEY" not in q_us.text

        # Boss-pay link desensitized
        bp = ac_us.post("/api/v1/billing/boss-pay-link", json={"target_plan": "FORWARDER"})
        assert bp.status_code == 200 and len(bp.json()["token"]) >= 32
        pub = raw_client.get(bp.json()["url_path"])
        assert pub.status_code == 200 and "estimated_savings_range" in pub.json()
    finally:
        ac_us.close()
        ac_cn.close()
        raw_client.close()


def test_audit_remediation_p0_p1_regressions(isolated_app: Any) -> None:
    """Regression locks for every P0/P1 finding caught during independent zero-context audit."""
    ac_a, reg_a = register_user(isolated_app, email="audit_a@trade.test")
    ac_b, _ = register_user(isolated_app, email="audit_b@trade.test")
    try:
        # P1-1 setup: Workspace A & B each create a MasterParty
        mp_a = ac_a.post(
            "/api/v1/masters/parties",
            json={
                "party_role": "CONSIGNEE",
                "canonical_name": "PACIFIC BUILD SUPPLY LLC",
                "canonical_address": "1900 HARBOR BLVD, LONG BEACH, CA 90802, USA",
            },
        ).json()
        mp_b = ac_b.post(
            "/api/v1/masters/parties",
            json={
                "party_role": "CONSIGNEE",
                "canonical_name": "RIVAL BUYER INC.",
                "canonical_address": "1 RIVAL WAY",
            },
        ).json()

        # P0-1: Create & /run with custom reference_no succeeds (no NameError 500), and <script> returns 422
        assert ac_a.post("/api/v1/audits", json={"reference_no": "<script>x</script>", "trade_mode": "TT"}).status_code == 422
        aid = ac_a.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        docs = upload_golden_case(
            ac_a,
            aid,
            "case_02_math_and_weight_trap",
            [("CI_2026_002.pdf", "CI"), ("PL_2026_002.xlsx", "PL"), ("Draft_BL_2026_002.pdf", "BL")],
        )
        bl_doc = next(d for d in docs if d["doc_type"] == "BL")

        # HTML injection in /run reference_no -> 422
        assert ac_a.post(f"/api/v1/audits/{aid}/run", json={"reference_no": "<img src=x>"}).status_code == 422
        # P1-1: Binding Workspace B's master party in /run -> 404 cross-tenant block
        assert ac_a.post(f"/api/v1/audits/{aid}/run", json={"bound_master_party_id": mp_b["id"]}).status_code == 404

        # Valid custom reference_no + own master party succeeds cleanly & populates snapshot
        run_ok = ac_a.post(
            f"/api/v1/audits/{aid}/run",
            json={"reference_no": "INV-CUSTOM-2026", "bound_master_party_id": mp_a["id"]},
        )
        assert run_ok.status_code == 200
        assert run_ok.json()["reference_no"] == "INV-CUSTOM-2026"
        assert run_ok.json()["bound_master_party_id"] == mp_a["id"]

        # P1-4: calibrate-columns on external BL MUST be rejected with 422 EXTERNAL_DOC_READONLY
        cal_ext = ac_a.post(
            f"/api/v1/audits/{aid}/calibrate-columns",
            json={"document_id": bl_doc["id"], "swap_nw_gw": True},
        )
        assert cal_ext.status_code == 422 and cal_ext.json()["detail"]["code"] == "EXTERNAL_DOC_READONLY"

        # P1-2: promote-masters preserves 'CO., LTD.' intact (no comma truncation!)
        prom = ac_a.post(f"/api/v1/audits/{aid}/promote-masters")
        assert prom.status_code == 200
        parties = ac_a.get("/api/v1/masters/parties").json()["items"]
        shipper = next(p for p in parties if p["party_role"] == "SHIPPER")
        assert shipper["canonical_name"].upper().endswith("CO., LTD.")
        assert not shipper["canonical_address"].upper().startswith("LTD.")

        # P1-5: Multi-doc CI+PL Draft PDF includes >=2 pages (both CI and PL) + summary + sanitized filename
        pdf_multi = ac_a.post(
            f"/api/v1/audits/{aid}/export/draft-pdf",
            json={"human_verified": True, "include_docs": ["CI", "PL"], "include_audit_summary": True},
        )
        assert pdf_multi.status_code == 200
        with pdfplumber.open(io.BytesIO(pdf_multi.content)) as pdf:
            assert len(pdf.pages) >= 2
            full_txt = "\n".join(p.extract_text() or "" for p in pdf.pages)
            assert "COMMERCIAL INVOICE (DRAFT)" in full_txt
            assert "PACKING LIST (DRAFT)" in full_txt
            assert "Pre-Check Summary:" in full_txt

        # P1-7: EXPORTED status counted in GET /audits status_counts & filterable
        lst = ac_a.get("/api/v1/audits").json()
        assert lst["status_counts"]["EXPORTED"] == 1
        assert lst["status_counts"]["ALL"] == 1

        # P1-6: After wipe, GET /amendment returns 409 AUDIT_WIPED (never leaks Python dict repr)
        assert ac_a.post(f"/api/v1/audits/{aid}/wipe", json={"confirmed_irreversible": True}).status_code == 200
        am_wiped = ac_a.get(f"/api/v1/audits/{aid}/amendment?lang=en")
        assert am_wiped.status_code == 409 and am_wiped.json()["detail"]["code"] == "AUDIT_WIPED"

        # P1-3: Direct bulk ORM update without explicit workspace_id WHERE still cannot mutate another tenant's row
        from sqlalchemy import update as sa_update
        from app.models import MasterParty as MPModel

        with isolated_app.state.session_factory() as sess:
            sess.info["workspace_id"] = reg_a["user"]["workspace"]["id"]
            sess.execute(
                sa_update(MPModel)
                .where(MPModel.id == mp_b["id"])
                .values(canonical_name="HACKED")
            )
            sess.commit()
        b_parties = ac_b.get("/api/v1/masters/parties").json()["items"]
        assert b_parties[0]["canonical_name"] == "RIVAL BUYER INC."
    finally:
        ac_a.close()
        ac_b.close()
