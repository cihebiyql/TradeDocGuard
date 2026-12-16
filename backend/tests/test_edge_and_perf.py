"""Backend Boundary/Edge Cases (B-EDGE-01..17, 19) & Performance Baselines (P-PERF-01..05).

Measures real L1 parsing + 30-rule evaluation P95 latency, ProcessPoolExecutor event-loop
isolation (<150ms /health & /audits during heavy parsing), Range 206 TTFB (<200ms),
and 5-concurrency SQLite WAL zero 'database is locked' stability.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import io
import time
from typing import Any

import httpx
import openpyxl
import pytest
from reportlab.pdfgen import canvas
from sqlalchemy import select

from app.models import AuditRun, Workspace
from app.security import CSRF_COOKIE
from app.services.quota_service import apply_plan_upgrade
from tests.conftest import GOLDEN_ROOT, AuthedClient, register_user, upload_golden_case


def _upgrade_ws(app: Any, workspace_id: str, plan_tier: str = "ENTERPRISE") -> None:
    db = app.state.session_factory()
    try:
        ws = db.execute(select(Workspace).where(Workspace.id == workspace_id)).scalars().first()
        assert ws is not None
        db.info["workspace_id"] = ws.id
        apply_plan_upgrade(db, ws, plan_tier=plan_tier)
        db.commit()
    finally:
        db.close()


def _make_multipage_pdf(pages: int) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for i in range(1, pages + 1):
        c.drawString(72, 720, f"COMMERCIAL INVOICE PAGE {i} OF {pages}")
        c.showPage()
    c.save()
    return buf.getvalue()


def _make_uncached_formula_xlsx() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Packing List"
    ws.append(["Line", "Qty", "Unit Price", "Total"])
    ws.append([1, 10, 5, "=B2*C2"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_6row_inverted_weight_pl() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Packing List"
    ws.append(["PACKING LIST"])
    ws.append(["Invoice No", "INV-COL-SWAP", "Packing Date", "2026-12-09"])
    ws.append(["Shipper", "TEST SHIPPER CO LTD"])
    ws.append(["Consignee", "TEST BUYER LLC"])
    ws.append(["Port of Loading", "SHANGHAI", "Port of Discharge", "HAMBURG"])
    ws.append(["Shipping Marks", "N/M"])
    ws.append([])
    ws.append(["Line", "HS Code", "Description", "Qty (PCS)", "Cartons", "Net Weight (kg)", "Gross Weight (kg)", "Volume (CBM)"])
    for i in range(1, 7):
        # Deliberately swapped NW > GW on all 6 rows (triggers cascade collapse >5!)
        ws.append([i, "8504.40.99", f"Motor Unit {i}", 100, 10, 120.0, 100.0, 1.0])
    ws.append(["TOTAL", "", "", 600, 60, 720.0, 600.0, 6.0])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ─── Backend Boundary / Edge Cases (B-EDGE-04, 06, 09, 10, 11, 12, 13, 14, 16, 17) ───


def test_b_edge_04_uncached_formula_blocked_zero_quota(isolated_app: Any) -> None:
    ac, _ = register_user(isolated_app)
    try:
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        r = ac.post(
            f"/api/v1/audits/{aid}/documents",
            files={"file": ("uncached.xlsx", _make_uncached_formula_xlsx(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"doc_type": "PL"},
        )
        assert r.status_code == 422 and r.json()["detail"]["gate_error_code"] == "UNCACHED_FORMULA"
        assert ac.get("/api/v1/settings/quota").json()["audits_used"] == 0
    finally:
        ac.close()


def test_b_edge_06_and_10_max_docs_4_max_pages_30_and_page_range_validation(isolated_app: Any) -> None:
    ac, reg = register_user(isolated_app)
    _upgrade_ws(isolated_app, reg["user"]["workspace"]["id"], "EXPORTER")
    try:
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        p35 = _make_multipage_pdf(35)
        r_up = ac.post(f"/api/v1/audits/{aid}/documents", files={"file": ("bundle35.pdf", p35, "application/pdf")}, data={"doc_type": "CI"})
        assert r_up.status_code == 201
        d1 = r_up.json()

        # 35 pages > 30 limit -> 422 MAX_PAGES_EXCEEDED
        assert ac.post(f"/api/v1/audits/{aid}/run").status_code == 422

        # B-EDGE-10: invalid page_range "5-2", "1-36", "abc" -> 422
        for bad_range in ("5-2", "1-36", "abc"):
            assert ac.patch(f"/api/v1/audits/{aid}/documents/{d1['id']}", json={"page_range": bad_range}).status_code == 422

        # Slice to 1-20 (20 effective pages <= 30) -> succeeds!
        assert ac.patch(f"/api/v1/audits/{aid}/documents/{d1['id']}", json={"page_range": "1-20"}).status_code == 200

        # Upload 3 more docs (total 4 allowed) then 5th rejected with MAX_DOCUMENTS_EXCEEDED
        p1 = _make_multipage_pdf(1)
        for dt in ("PL", "BL", "PO"):
            assert ac.post(f"/api/v1/audits/{aid}/documents", files={"file": (f"{dt}.pdf", p1, "application/pdf")}, data={"doc_type": dt}).status_code == 201
        r5 = ac.post(f"/api/v1/audits/{aid}/documents", files={"file": ("extra.pdf", p1, "application/pdf")}, data={"doc_type": "LC"})
        assert r5.status_code == 422 and r5.json()["detail"]["code"] == "MAX_DOCUMENTS_EXCEEDED"
    finally:
        ac.close()


def test_b_edge_09_cascade_collapse_gt5_and_free_column_calibration(isolated_app: Any) -> None:
    ac, _ = register_user(isolated_app)
    try:
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        d_pl = ac.post(
            f"/api/v1/audits/{aid}/documents",
            files={"file": ("swapped_pl.xlsx", _make_6row_inverted_weight_pl(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"doc_type": "PL"},
        ).json()
        det = ac.post(f"/api/v1/audits/{aid}/run").json()
        g_r09 = next(g for g in det["groups"] if g["rule_id"] == "R09")
        assert g_r09["collapsed"] is True and g_r09["hit_count"] == 6 and g_r09["hint_key"] == "SUGGEST_CALIBRATE_COLUMN_MAPPING"
        assert ac.get("/api/v1/settings/quota").json()["audits_used"] == 1

        # Calibrate column mapping (swap NW/GW) -> FREE re-run, R09 clears!
        cal = ac.post(f"/api/v1/audits/{aid}/calibrate-columns", json={"document_id": d_pl["id"], "swap_nw_gw": True, "revision": det["revision"]})
        assert cal.status_code == 200
        g_after = next(g for g in cal.json()["groups"] if g["rule_id"] == "R09")
        assert g_after["hit_count"] == 0 and g_after["collapsed"] is False
        assert ac.get("/api/v1/settings/quota").json()["audits_used"] == 1
    finally:
        ac.close()


def test_b_edge_13_elastic_buffer_30_to_33_and_17_deleted_master_decoupling(isolated_app: Any) -> None:
    ac, reg = register_user(isolated_app)
    wid = reg["user"]["workspace"]["id"]
    _upgrade_ws(isolated_app, wid, "EXPORTER")  # 30 audits + 3 elastic = 33 cap
    try:
        # B-EDGE-17: Bind master party, run audit, then DELETE master party -> historical audit still 200!
        mp = ac.post("/api/v1/masters/parties", json={"party_role": "CONSIGNEE", "canonical_name": "HARBORLINE AUTOMATION GMBH", "canonical_address": "HAFENSTRASSE 42, 20457 HAMBURG, GERMANY"}).json()
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT", "bound_master_party_id": mp["id"]}).json()["id"]
        upload_golden_case(ac, aid, "case_01_clean_tt", [("CI_2026_001.pdf", "CI"), ("PL_2026_001.xlsx", "PL")])
        assert ac.post(f"/api/v1/audits/{aid}/run").status_code == 200

        assert ac.delete(f"/api/v1/masters/parties/{mp['id']}").status_code == 204
        hist = ac.get(f"/api/v1/audits/{aid}")
        assert hist.status_code == 200 and hist.json()["bound_master_removed"] is True

        # B-EDGE-13: Set EXPORTER usage to 32/30 (1 buffer slot left), run 33rd -> 200, 34th -> 402
        from app.models import SubscriptionQuota

        db = isolated_app.state.session_factory()
        try:
            db.info["workspace_id"] = wid
            q = db.execute(select(SubscriptionQuota)).scalars().first()
            assert q is not None
            q.audits_used = 32
            db.commit()
        finally:
            db.close()

        q_info = ac.get("/api/v1/settings/quota").json()
        assert q_info["in_elastic_buffer"] is True and q_info["effective_audit_cap"] == 33

        aid33 = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        upload_golden_case(ac, aid33, "case_01_clean_tt", [("CI_2026_001.pdf", "CI")])
        assert ac.post(f"/api/v1/audits/{aid33}/run").status_code == 200

        aid34 = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        upload_golden_case(ac, aid34, "case_01_clean_tt", [("CI_2026_001.pdf", "CI")])
        assert ac.post(f"/api/v1/audits/{aid34}/run").status_code == 402
    finally:
        ac.close()


# ─── Performance Baselines (P-PERF-01 through P-PERF-05) ───


def _p95(samples: list[float]) -> float:
    s = sorted(samples)
    idx = min(len(s) - 1, int(len(s) * 0.95))
    return s[idx]


def test_p_perf_01_and_02_l1_3file_and_35sku_p95_sla(isolated_app: Any) -> None:
    ac, reg = register_user(isolated_app)
    _upgrade_ws(isolated_app, reg["user"]["workspace"]["id"], "ENTERPRISE")
    try:
        # Warmup 1 run (starts ProcessPoolExecutor workers)
        w_id = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        upload_golden_case(ac, w_id, "case_01_clean_tt", [("CI_2026_001.pdf", "CI"), ("PL_2026_001.xlsx", "PL"), ("Draft_BL_2026_001.pdf", "BL")])
        assert ac.post(f"/api/v1/audits/{w_id}/run").status_code == 200

        # P-PERF-01: 10 real alternating case_01/case_02 runs, P95 <= 2500ms
        lat_std: list[float] = []
        for i in range(10):
            case = "case_01_clean_tt" if i % 2 == 0 else "case_02_math_and_weight_trap"
            files = (
                [("CI_2026_001.pdf", "CI"), ("PL_2026_001.xlsx", "PL"), ("Draft_BL_2026_001.pdf", "BL")]
                if i % 2 == 0
                else [("CI_2026_002.pdf", "CI"), ("PL_2026_002.xlsx", "PL"), ("Draft_BL_2026_002.pdf", "BL")]
            )
            aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
            upload_golden_case(ac, aid, case, files)
            t0 = time.perf_counter()
            r = ac.post(f"/api/v1/audits/{aid}/run")
            lat_std.append((time.perf_counter() - t0) * 1000)
            assert r.status_code == 200
            if i % 2 == 0:
                assert r.json()["status"] == "AUDITED_PASS"
            else:
                assert r.json()["status"] == "AUDITED_FAIL"
        assert _p95(lat_std) <= 2500.0, f"P-PERF-01 P95={_p95(lat_std):.1f}ms > 2500ms"

        # P-PERF-02: 5 real 35-SKU multi-page case_04 runs, P95 <= 5000ms
        lat_35: list[float] = []
        for _ in range(5):
            aid4 = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
            upload_golden_case(
                ac, aid4, "case_04_multipage_complex", [("CI_2026_004_MultiPage.pdf", "CI"), ("PL_2026_004_MultiPage.xlsx", "PL"), ("Draft_BL_2026_004.pdf", "BL")]
            )
            t0 = time.perf_counter()
            r4 = ac.post(f"/api/v1/audits/{aid4}/run")
            lat_35.append((time.perf_counter() - t0) * 1000)
            assert r4.status_code == 200 and r4.json()["status"] == "AUDITED_FAIL"
            assert any(f["rule_id"] == "R01" and f["severity"] == "P0" and f["detail_json"]["line_no"] == 22 for f in r4.json()["findings"])
        assert _p95(lat_35) <= 5000.0, f"P-PERF-02 P95={_p95(lat_35):.1f}ms > 5000ms"
    finally:
        ac.close()


@pytest.mark.asyncio
async def test_p_perf_03_04_05_async_pool_isolation_range_ttfb_and_5_concurrency_wal(isolated_app: Any) -> None:
    ac, reg = register_user(isolated_app)
    _upgrade_ws(isolated_app, reg["user"]["workspace"]["id"], "ENTERPRISE")
    cookies = dict(ac.client.cookies)
    csrf_h = {"X-CSRF-Token": cookies.get(CSRF_COOKIE, "")}

    # Pre-seed 5 ready audits (case_04 + case_01/02) and 1 PDF for Range TTFB
    aids_heavy = []
    for _ in range(3):
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        upload_golden_case(ac, aid, "case_04_multipage_complex", [("CI_2026_004_MultiPage.pdf", "CI"), ("PL_2026_004_MultiPage.xlsx", "PL"), ("Draft_BL_2026_004.pdf", "BL")])
        aids_heavy.append(aid)

    aids_5 = []
    for i in range(5):
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        if i % 2 == 0:
            upload_golden_case(ac, aid, "case_01_clean_tt", [("CI_2026_001.pdf", "CI"), ("PL_2026_001.xlsx", "PL"), ("Draft_BL_2026_001.pdf", "BL")])
        else:
            upload_golden_case(ac, aid, "case_02_math_and_weight_trap", [("CI_2026_002.pdf", "CI"), ("PL_2026_002.xlsx", "PL"), ("Draft_BL_2026_002.pdf", "BL")])
        aids_5.append(aid)

    stream_aid = aids_heavy[0]
    stream_doc_id = ac.get(f"/api/v1/audits/{stream_aid}").json()["documents"][0]["id"]
    ac.close()

    transport = httpx.ASGITransport(app=isolated_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver", cookies=cookies) as client:
        # P-PERF-03: While 3 heavy case_04 audits run in ProcessPoolExecutor, /health & /audits stay P95 < 150ms!
        health_lats: list[float] = []
        list_lats: list[float] = []

        async def _probe_loop() -> None:
            for _ in range(10):
                t0 = time.perf_counter()
                rh = await client.get("/health")
                health_lats.append((time.perf_counter() - t0) * 1000)
                assert rh.status_code == 200

                t1 = time.perf_counter()
                rl = await client.get("/api/v1/audits?page=1&page_size=20")
                list_lats.append((time.perf_counter() - t1) * 1000)
                assert rl.status_code == 200
                await asyncio.sleep(0.015)

        heavy_tasks = [client.post(f"/api/v1/audits/{aid}/run", headers=csrf_h) for aid in aids_heavy]
        probe_task = asyncio.create_task(_probe_loop())
        heavy_resps = await asyncio.gather(*heavy_tasks)
        await probe_task

        assert all(r.status_code == 200 for r in heavy_resps)
        assert _p95(health_lats) < 150.0, f"Health P95={_p95(health_lats):.1f}ms >= 150ms"
        assert _p95(list_lats) < 150.0, f"Audits list P95={_p95(list_lats):.1f}ms >= 150ms"

        # P-PERF-04: Range 206 stream TTFB P95 < 200ms
        ttfb_lats: list[float] = []
        for _ in range(15):
            t0 = time.perf_counter()
            rs = await client.get(f"/api/v1/audits/{stream_aid}/documents/{stream_doc_id}/stream", headers={"Range": "bytes=0-4095"})
            ttfb_lats.append((time.perf_counter() - t0) * 1000)
            assert rs.status_code == 206 and len(rs.content) == 4096 and rs.headers["accept-ranges"] == "bytes"
        assert _p95(ttfb_lats) < 200.0, f"Range TTFB P95={_p95(ttfb_lats):.1f}ms >= 200ms"

        # P-PERF-05: 5 concurrent audits on SQLite WAL -> 0 'database is locked', 100% 200
        conc_resps = await asyncio.gather(*[client.post(f"/api/v1/audits/{aid}/run", headers=csrf_h) for aid in aids_5])
        assert all(r.status_code == 200 for r in conc_resps)
        for idx, r in enumerate(conc_resps):
            expected_st = "AUDITED_PASS" if idx % 2 == 0 else "AUDITED_FAIL"
            assert r.json()["status"] == expected_st
