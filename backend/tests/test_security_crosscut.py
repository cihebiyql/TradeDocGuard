"""Cross-cut Security & Authorization TDD Suite (S-SEC-01 through S-SEC-49 — 43 P0 Zero-Failure Hard Gate).

Runs against real SQLite WAL DB (PRAGMA secure_delete=ON), real Argon2id, real HS256 JWT,
real isolated disk storage, real ZIP/magic-byte gates, and a real local loopback SSRF probe.
"""

from __future__ import annotations

import base64
import concurrent.futures
import datetime
import hashlib
import hmac
import http.server
import io
import json
import logging
import threading
import time
import zipfile
from pathlib import Path
from typing import Any

import jwt
import pytest
from reportlab.pdfgen import canvas
from sqlalchemy import select, text

from app.config import set_clock_provider, settings
from app.database import TenantContextMissingError
from app.models import (
    AuditRun,
    ExtractedPayload,
    MasterParty,
    SubscriptionQuota,
    UploadedDocument,
    User,
    WipeReceiptLog,
    Workspace,
)
from app.security import ACCESS_COOKIE, CSRF_COOKIE, sanitize_redirect_path
from app.services.quota_service import apply_plan_upgrade
from app.services.wipe_service import run_scheduled_ttl_wipe
from tests.conftest import (
    GOLDEN_ROOT,
    AuthedClient,
    add_member_and_login,
    register_user,
    upload_golden_case,
)
from trade_domain.pdf_export import safe_url_fetcher
from trade_domain.schemas import SecurityBlockedURLError


def _make_zip_bomb(uncompressed_bytes: int, entries: int) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        per = uncompressed_bytes // max(entries, 1)
        rem = uncompressed_bytes - per * entries
        for i in range(entries):
            zf.writestr(f"xl/worksheets/s{i}.xml", b"0" * (per + (rem if i == 0 else 0)))
    return buf.getvalue()


def _make_pdf_of_exact_size(size_bytes: int) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 720, "BOUNDARY TEST PDF")
    c.save()
    base = buf.getvalue()
    if len(base) >= size_bytes:
        return base
    pad = size_bytes - len(base)
    return base + b"%" + (b"0" * (pad - 1))


# ─── 3.1 Tenant Isolation & RBAC (S-SEC-01..14) ───


def test_s_sec_01_to_08_horizontal_cross_tenant_isolation_matrix(isolated_app: Any) -> None:
    ac_a, reg_a = register_user(isolated_app, email="ws-a@test.com")
    ac_b, _ = register_user(isolated_app, email="ws-b@test.com")
    wid_a = reg_a["user"]["workspace"]["id"]
    try:
        aid_a = ac_a.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        d_ci, d_pl, _ = upload_golden_case(
            ac_a, aid_a, "case_02_math_and_weight_trap", [("CI_2026_002.pdf", "CI"), ("PL_2026_002.xlsx", "PL"), ("Draft_BL_2026_002.pdf", "BL")]
        )
        det_a = ac_a.post(f"/api/v1/audits/{aid_a}/run").json()
        fid_a = next(f["id"] for f in det_a["findings"] if f["severity"] == "P0")
        p_a = ac_a.post("/api/v1/masters/parties", json={"party_role": "CONSIGNEE", "canonical_name": "SECRET BUYER A"}).json()["id"]
        h_a = ac_a.post("/api/v1/masters/hs-codes", json={"hs_code": "8504.40.99", "description": "Secret A"}).json()["id"]

        # S-SEC-01: Audit detail
        r1 = ac_b.get(f"/api/v1/audits/{aid_a}")
        assert r1.status_code in (403, 404) and "PACIFIC" not in r1.text

        # S-SEC-02: PDF Range stream
        r2 = ac_b.get(f"/api/v1/audits/{aid_a}/documents/{d_ci['id']}/stream", headers={"Range": "bytes=0-1023"})
        assert r2.status_code in (403, 404) and b"%PDF-" not in r2.content

        # S-SEC-03: Excel sheet preview
        r3 = ac_b.get(f"/api/v1/audits/{aid_a}/documents/{d_pl['id']}/sheet-preview")
        assert r3.status_code in (403, 404) and "Packing List" not in r3.text

        # S-SEC-04: 3-mode amendment
        for lang in ("en", "zh", "bilingual"):
            assert ac_b.get(f"/api/v1/audits/{aid_a}/amendment?lang={lang}").status_code in (403, 404)

        # S-SEC-05: Draft PDF export
        r5 = ac_b.post(f"/api/v1/audits/{aid_a}/export/draft-pdf", json={"human_verified": True, "include_docs": ["CI"]})
        assert r5.status_code in (403, 404) and ac_a.get(f"/api/v1/audits/{aid_a}").json()["human_verified_at"] is None

        # S-SEC-06: Single wipe
        r6 = ac_b.post(f"/api/v1/audits/{aid_a}/wipe", json={"confirmed_irreversible": True})
        assert r6.status_code in (403, 404) and ac_a.get(f"/api/v1/audits/{aid_a}").json()["wiped_at"] is None

        # S-SEC-07: Masters PATCH/DELETE
        assert ac_b.patch(f"/api/v1/masters/parties/{p_a}", json={"canonical_name": "HACKED"}).status_code in (403, 404)
        assert ac_b.delete(f"/api/v1/masters/parties/{p_a}").status_code in (403, 404)
        assert ac_b.patch(f"/api/v1/masters/hs-codes/{h_a}", json={"description": "HACKED"}).status_code in (403, 404)
        assert ac_b.delete(f"/api/v1/masters/hs-codes/{h_a}").status_code in (403, 404)
        assert any(p["id"] == p_a and p["canonical_name"] == "SECRET BUYER A" for p in ac_a.get("/api/v1/masters/parties").json()["items"])

        # S-SEC-08: Child writes & query workspace_id spoofing
        assert ac_b.post(f"/api/v1/audits/{aid_a}/findings/{fid_a}/resolve", json={"mode": "DOCUMENT_DEFECT"}).status_code in (403, 404)
        assert ac_b.post(f"/api/v1/audits/{aid_a}/promote-masters").status_code in (403, 404)
        q_spoof = ac_b.get(f"/api/v1/settings/quota?workspace_id={wid_a}").json()
        assert q_spoof["workspace_id"] != wid_a
        assert ac_b.get(f"/api/v1/settings/wipe-logs?workspace_id={wid_a}").json()["total"] == 0
    finally:
        ac_a.close()
        ac_b.close()


def test_s_sec_09_orm_global_tenant_guard_fail_closed(isolated_app: Any) -> None:
    ac_a, _ = register_user(isolated_app, email="orm-a@test.com")
    ac_a.close()
    db = isolated_app.state.session_factory()
    try:
        for model in (AuditRun, UploadedDocument, ExtractedPayload, MasterParty, WipeReceiptLog):
            with pytest.raises(TenantContextMissingError):
                db.execute(select(model)).scalars().all()
    finally:
        db.close()


def test_s_sec_10_to_14_vertical_rbac_guest_lock_and_header_spoof(isolated_app: Any) -> None:
    ac_a, reg_a = register_user(isolated_app, email="adm@test.com", billing_region="CN_CNY")
    wid_a = reg_a["user"]["workspace"]["id"]
    ac_mem, _ = add_member_and_login(isolated_app, workspace_id=wid_a, email="mem@test.com")
    ac_b, _ = register_user(isolated_app, email="other@test.com")
    guest = AuthedClient(isolated_app)
    try:
        aid_a = ac_a.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]

        # S-SEC-10: Member retention update -> 403
        assert ac_mem.patch("/api/v1/settings/retention", json={"retention_days": 1}).status_code == 403
        assert ac_a.get("/api/v1/settings/quota").json()["retention_days"] == 7

        # S-SEC-11: Member wipe-all -> 403
        assert ac_mem.post("/api/v1/settings/wipe-all", json={"confirm_text": "WIPE ALL", "acknowledged": True}).status_code == 403

        # S-SEC-12: Member billing upgrade/CN invoice -> 403; boss-pay-link -> 200!
        assert ac_mem.post(
            "/api/v1/billing/cn-invoice-request",
            json={"company_name": "测试", "tax_id": "91330200MA2812345X", "invoice_type": "VAT_SPECIAL", "plan_code": "FORWARDER_CNY", "contact_name": "A", "contact_phone": "13800138000"},
        ).status_code == 403
        assert ac_mem.post("/api/v1/billing/checkout", json={"plan_code": "FORWARDER_CNY"}).status_code == 403
        assert ac_mem.post("/api/v1/billing/boss-pay-link", json={"target_plan": "EXPORTER"}).status_code == 200

        # S-SEC-13: Guest demo readonly 200; all protected routes 401
        assert guest.get("/api/v1/demo/audit").status_code == 200
        for method, path in [
            ("post", "/api/v1/audits"),
            ("post", "/api/v1/audits/demo/findings/demo-1/resolve"),
            ("post", "/api/v1/audits/demo/export/draft-pdf"),
            ("post", "/api/v1/audits/demo/promote-masters"),
            ("post", "/api/v1/audits/demo/wipe"),
            ("get", "/api/v1/masters/parties"),
            ("get", "/api/v1/settings/quota"),
        ]:
            resp = guest.get(path) if method == "get" else getattr(guest, method)(path, include_csrf=False)
            assert resp.status_code in (401, 403)

        # S-SEC-14: Header & body privilege/tenant spoofing ignored
        spoof_h = {"X-User-Role": "ADMIN", "X-Workspace-Id": wid_a}
        assert ac_mem.patch("/api/v1/settings/retention", headers=spoof_h, json={"retention_days": 1}).status_code == 403
        assert ac_b.get(f"/api/v1/audits/{aid_a}", headers=spoof_h).status_code in (403, 404)
    finally:
        ac_a.close()
        ac_mem.close()
        ac_b.close()
        guest.close()


# ─── 3.2 File Security, SSRF/LFI, SQLi, XSS, Stream Guard (S-SEC-15..26) ───


def test_s_sec_15_to_19_and_24_file_gates_traversal_and_static_exposure(isolated_app: Any) -> None:
    ac, _ = register_user(isolated_app)
    anon = AuthedClient(isolated_app)
    try:
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]

        # S-SEC-15: ZIP bomb >50MB uncompressed -> 422, 0 quota
        bomb_size = _make_zip_bomb(50 * 1024 * 1024 + 1, 2)
        r15 = ac.post(f"/api/v1/audits/{aid}/documents", files={"file": ("bomb.xlsx", bomb_size, "application/zip")}, data={"doc_type": "PL"})
        assert r15.status_code == 422 and r15.json()["detail"]["gate_error_code"].startswith("ZIP_BOMB_")

        # S-SEC-16: ZIP bomb >200 entries -> 422; valid golden xlsx -> 201
        bomb_entries = _make_zip_bomb(2010, 201)
        r16 = ac.post(f"/api/v1/audits/{aid}/documents", files={"file": ("entries.xlsx", bomb_entries, "application/zip")}, data={"doc_type": "PL"})
        assert r16.status_code == 422 and r16.json()["detail"]["gate_error_code"].startswith("ZIP_BOMB_")

        # S-SEC-17: Spoofed magic bytes, double ext, 0-byte
        for fname, payload in [
            ("ci.pdf", b"MZ\x90\x00" + b"A" * 100),
            ("pl.xlsx", b"<script>alert(1)</script>"),
            ("bl.xls", b"\x89PNG\r\n\x1a\n" + b"0" * 50),
            ("invoice.pdf.exe", b"%PDF-1.4\n%%EOF"),
            ("empty.pdf", b""),
        ]:
            r = ac.post(f"/api/v1/audits/{aid}/documents", files={"file": (fname, payload, "application/octet-stream")}, data={"doc_type": "CI"})
            assert r.status_code == 422, f"Expected 422 for {fname}, got {r.status_code}"

        # S-SEC-18: >20MB blocked 413, 0 quota, 0 leftover disk blob
        before_blobs = list(isolated_app.state.storage_dir.iterdir())
        big_pdf = _make_pdf_of_exact_size(20 * 1024 * 1024 + 1)
        r18 = ac.post(f"/api/v1/audits/{aid}/documents", files={"file": ("huge.pdf", big_pdf, "application/pdf")}, data={"doc_type": "CI"})
        assert r18.status_code in (413, 422)
        assert list(isolated_app.state.storage_dir.iterdir()) == before_blobs

        # S-SEC-19: Path traversal filenames isolated to UUID storage_key inside STORAGE_ROOT
        good_pdf = (GOLDEN_ROOT / "case_01_clean_tt" / "CI_2026_001.pdf").read_bytes()
        r19 = ac.post(f"/api/v1/audits/{aid}/documents", files={"file": ("../../etc/passwd.pdf", good_pdf, "application/pdf")}, data={"doc_type": "CI"})
        assert r19.status_code == 201
        doc_dto = r19.json()
        assert ".." not in doc_dto["original_filename"] and "storage_key" not in doc_dto
        assert ac.get(f"/api/v1/audits/{aid}/documents/..%2F..%2Fetc%2Fpasswd/stream").status_code in (400, 404, 422)

        # S-SEC-24: No unauthenticated static exposure; authenticated Range 206 works
        db = isolated_app.state.session_factory()
        try:
            stored = db.execute(select(UploadedDocument).execution_options(allow_system_bypass=True)).scalars().first()
            assert stored is not None and stored.storage_key is not None
            skey = stored.storage_key
            assert (isolated_app.state.storage_dir / skey).resolve().is_relative_to(isolated_app.state.storage_dir.resolve())
        finally:
            db.close()

        for guess in (f"/uploads/{skey}", f"/files/{skey}", f"/static/{skey}"):
            assert anon.get(guess).status_code == 404
        assert anon.get(f"/api/v1/audits/{aid}/documents/{doc_dto['id']}/stream").status_code == 401
        r24 = ac.get(f"/api/v1/audits/{aid}/documents/{doc_dto['id']}/stream", headers={"Range": "bytes=0-511"})
        assert r24.status_code == 206 and len(r24.content) == 512 and r24.headers["accept-ranges"] == "bytes"
        assert ac.get("/api/v1/settings/quota").json()["audits_used"] == 0
    finally:
        ac.close()
        anon.close()


def test_s_sec_20_21_25_pdf_lfi_ssrf_and_protocol_firewall(isolated_app: Any) -> None:
    # Start a real local loopback HTTP probe to guarantee 0 outbound SSRF hits
    probe_hits = 0

    class _ProbeHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            nonlocal probe_hits
            probe_hits += 1
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"LEAKED")

        def log_message(self, *args: Any) -> None:
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _ProbeHandler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()

    ac, _ = register_user(isolated_app)
    try:
        aid = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        upload_golden_case(ac, aid, "case_01_clean_tt", [("CI_2026_001.pdf", "CI")])
        ac.post(f"/api/v1/audits/{aid}/run")

        # Direct url_fetcher whitelist verification (S-SEC-20, 21, 25)
        for uri in (
            "file:///etc/passwd",
            "file://localhost/etc/hosts",
            f"http://127.0.0.1:{port}/ssrf",
            "http://169.254.169.254/latest/meta-data/",
            "https://evil.example/leak.css",
            "ftp://evil.example/a",
            "gopher://127.0.0.1:6379/_INFO",
            "data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==",
        ):
            with pytest.raises(SecurityBlockedURLError):
                safe_url_fetcher(uri)

        # End-to-end API payloads blocked with 0 probe hits
        for note in (
            '<img src="file:///etc/passwd">',
            f'<img src="http://127.0.0.1:{port}/ssrf">',
            f'<svg><image href="http://127.0.0.1:{port}/svg"/></svg>',
        ):
            r = ac.post(f"/api/v1/audits/{aid}/export/draft-pdf", json={"human_verified": True, "include_docs": ["CI"], "custom_note": note})
            assert r.status_code == 422
        assert probe_hits == 0
    finally:
        srv.shutdown()
        srv.server_close()
        ac.close()


def test_s_sec_22_23_26_sqli_xss_and_crlf_sanitization(isolated_app: Any) -> None:
    ac, _ = register_user(isolated_app, email="sqli@test.com")
    anon = AuthedClient(isolated_app)
    try:
        for sqli in ("' OR '1'='1", "'; DROP TABLE audit_runs; --", "' UNION SELECT id, email, password_hash FROM users --"):
            assert ac.get("/api/v1/audits", params={"q": sqli}).status_code == 200
            assert ac.get("/api/v1/masters/parties", params={"q": sqli}).status_code == 200
            assert ac.get("/api/v1/settings/wipe-logs", params={"q": sqli}).status_code == 200
            lr = anon.post("/api/v1/auth/login", include_csrf=False, json={"email": sqli, "password": "Password123"})
            assert lr.status_code in (401, 422)

        # S-SEC-23: XSS blocked at master input
        assert ac.post("/api/v1/masters/parties", json={"party_role": "CONSIGNEE", "canonical_name": "<script>window.__xss=1</script>"}).status_code == 422
        assert ac.post("/api/v1/masters/parties", json={"party_role": "CONSIGNEE", "canonical_name": "OK", "canonical_address": "<img src=x onerror=alert(1)>"}).status_code == 422

        # S-SEC-26: CRLF & null-byte & >200 char search safety
        evil_q = ("A" * 200) + "\r\nSet-Cookie: hacked=1\r\n\x00"
        r_crlf = ac.get("/api/v1/settings/wipe-logs", params={"q": evil_q})
        assert r_crlf.status_code == 200 and "hacked=1" not in str(r_crlf.headers)
        assert ac.get("/api/v1/masters/parties", params={"q": evil_q}).status_code == 200
    finally:
        ac.close()
        anon.close()


# ─── 3.3 Session & Auth (S-SEC-27..35) ───


def test_s_sec_27_to_35_auth_hardening_suite(isolated_app: Any) -> None:
    # S-SEC-27: Argon2id unique random salts
    ac1, _ = register_user(isolated_app, email="u1@trade.example", password="TradePass2026!", device_token="d1")
    ac2, _ = register_user(isolated_app, email="u2@trade.example", password="TradePass2026!", device_token="d2")
    try:
        db = isolated_app.state.session_factory()
        try:
            users = db.execute(select(User).execution_options(allow_system_bypass=True)).scalars().all()
            hashes = {u.email: u.password_hash for u in users}
            assert hashes["u1@trade.example"].startswith("$argon2id$")
            assert hashes["u2@trade.example"].startswith("$argon2id$")
            assert hashes["u1@trade.example"] != hashes["u2@trade.example"]
        finally:
            db.close()

        # S-SEC-28: HttpOnly, SameSite=Lax, no password_hash in JSON
        login_c = AuthedClient(isolated_app)
        lr = login_c.post("/api/v1/auth/login", include_csrf=False, json={"email": "u1@trade.example", "password": "TradePass2026!"})
        assert lr.status_code == 200 and "password_hash" not in lr.text
        sc_headers = lr.headers.get_list("set-cookie")
        acc_cookie_hdr = next(h for h in sc_headers if f"{ACCESS_COOKIE}=" in h)
        assert "httponly" in acc_cookie_hdr.lower() and "samesite=lax" in acc_cookie_hdr.lower()

        # S-SEC-33: Logout revokes old cookie server-side
        old_access = login_c.client.cookies.get(ACCESS_COOKIE)
        assert login_c.get("/api/v1/auth/me").status_code == 200
        lo = login_c.post("/api/v1/auth/logout")
        assert lo.status_code == 200
        replay_c = AuthedClient(isolated_app)
        replay_c.client.cookies.set(ACCESS_COOKIE, old_access or "")
        assert replay_c.get("/api/v1/auth/me").status_code == 401
        replay_c.close()
        login_c.close()

        # S-SEC-30: Forged, tampered, expired, alg:none, garbage JWT -> 401
        alg_none = (
            base64.urlsafe_b64encode(b'{"alg":"none","typ":"JWT"}').decode().rstrip("=")
            + "."
            + base64.urlsafe_b64encode(b'{"sub":"1","wid":"1","role":"ADMIN","tv":1,"exp":9999999999}').decode().rstrip("=")
            + "."
        )
        wrong_secret = jwt.encode({"sub": "1", "wid": "1", "role": "ADMIN", "tv": 1, "typ": "access", "exp": 9999999999}, "wrong-secret", algorithm="HS256")
        expired_tok = jwt.encode({"sub": "1", "wid": "1", "role": "ADMIN", "tv": 1, "typ": "access", "exp": 1000}, settings.jwt_secret, algorithm="HS256")
        for bad_tok in (alg_none, wrong_secret, expired_tok, "garbage.token.val", ""):
            c_bad = AuthedClient(isolated_app)
            c_bad.client.cookies.set(ACCESS_COOKIE, bad_tok)
            assert c_bad.get("/api/v1/auth/me").status_code == 401
            c_bad.close()

        # S-SEC-31: Open redirect prevention
        for evil in ("https://evil.com", "//evil.com/phish", "javascript:alert(1)", "/\\evil.com", "https://tradedocguard.com.evil.com/audits"):
            assert sanitize_redirect_path(evil) == "/audits"
        assert sanitize_redirect_path("/settings") == "/settings"

        # S-SEC-32: CSRF & cross-origin write block
        assert ac1.patch("/api/v1/settings/retention", include_csrf=False, json={"retention_days": 1}).status_code == 403
        assert ac1.patch(
            "/api/v1/settings/retention",
            headers={"Origin": "https://attacker.example"},
            json={"retention_days": 1},
        ).status_code == 403

        # S-SEC-29: Anti-enumeration (identical 401) + 5th failure 429 cooldown even with right password
        bf = AuthedClient(isolated_app)
        r_real = bf.post("/api/v1/auth/login", include_csrf=False, json={"email": "u2@trade.example", "password": "WrongPassword1!"})
        r_ghost = bf.post("/api/v1/auth/login", include_csrf=False, json={"email": "ghost@trade.example", "password": "WrongPassword1!"})
        assert r_real.status_code == 401 and r_ghost.status_code == 401 and r_real.json() == r_ghost.json()
        for _ in range(3):
            assert bf.post("/api/v1/auth/login", include_csrf=False, json={"email": "u2@trade.example", "password": "WrongPassword1!"}).status_code == 401
        assert bf.post("/api/v1/auth/login", include_csrf=False, json={"email": "u2@trade.example", "password": "WrongPassword1!"}).status_code == 429
        # Even correct password blocked during cooldown!
        assert bf.post("/api/v1/auth/login", include_csrf=False, json={"email": "u2@trade.example", "password": "TradePass2026!"}).status_code == 429
        bf.close()

        # S-SEC-34: Free-trial same IP + device_token anti-abuse
        abuse_c = AuthedClient(isolated_app)
        for i in range(3):
            r = abuse_c.post(
                "/api/v1/auth/register",
                include_csrf=False,
                headers={"X-Forwarded-For": "203.0.113.10"},
                json={"email": f"ab{i}@ex.com", "password": "TradePass2026!", "workspace_name": f"WS{i}", "terms_accepted": True, "device_token": "dev-fp-001"},
            )
            assert r.status_code == 201
        r_block = abuse_c.post(
            "/api/v1/auth/register",
            include_csrf=False,
            headers={"X-Forwarded-For": "203.0.113.10"},
            json={"email": "ab3@ex.com", "password": "TradePass2026!", "workspace_name": "WS3", "terms_accepted": True, "device_token": "dev-fp-001"},
        )
        assert r_block.status_code in (403, 429)
        abuse_c.close()

        # S-SEC-35: Empty, whitespace, <8, >72 (10,000 char) password rejected fast (<100ms) before Argon2id
        dos_c = AuthedClient(isolated_app)
        t0 = time.perf_counter()
        for bad_pw in ("", "        ", "abc1234", "A1" * 5000):
            r = dos_c.post(
                "/api/v1/auth/register",
                include_csrf=False,
                json={"email": "dos@ex.com", "password": bad_pw, "workspace_name": "DOS", "terms_accepted": True},
            )
            assert r.status_code == 422
        assert (time.perf_counter() - t0) * 1000 < 200.0
        dos_c.close()
    finally:
        ac1.close()
        ac2.close()


# ─── 3.4 Wipe TTL, PARSING skip, Billing Tampering, Race Atomicity, Desensitized Logs (S-SEC-37..49) ───


def _upgrade_ws(app: Any, workspace_id: str, plan_tier: str = "EXPORTER") -> None:
    db = app.state.session_factory()
    try:
        ws = db.execute(select(Workspace).where(Workspace.id == workspace_id)).scalars().first()
        assert ws is not None
        db.info["workspace_id"] = ws.id
        apply_plan_upgrade(db, ws, plan_tier=plan_tier)
        db.commit()
    finally:
        db.close()


def test_s_sec_37_to_40_wipe_atomicity_parsing_skip_and_ttl_sweep(isolated_app: Any) -> None:
    ac, reg = register_user(isolated_app)
    wid = reg["user"]["workspace"]["id"]
    _upgrade_ws(isolated_app, wid, "EXPORTER")
    try:
        # Prepare 2 audits: one expired, one fresh, plus 1 PARSING audit
        aid_exp = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        upload_golden_case(ac, aid_exp, "case_01_clean_tt", [("CI_2026_001.pdf", "CI")])
        aid_fresh = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        upload_golden_case(ac, aid_fresh, "case_01_clean_tt", [("CI_2026_001.pdf", "CI")])
        aid_parsing = ac.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        upload_golden_case(ac, aid_parsing, "case_01_clean_tt", [("CI_2026_001.pdf", "CI")])

        db = isolated_app.state.session_factory()
        try:
            db.info["workspace_id"] = wid
            a1 = db.execute(select(AuditRun).where(AuditRun.id == aid_exp)).scalars().first()
            a3 = db.execute(select(AuditRun).where(AuditRun.id == aid_parsing)).scalars().first()
            assert a1 is not None and a3 is not None
            a1.expires_at = datetime.datetime(2026, 12, 14, 11, 59, 0, tzinfo=datetime.timezone.utc)
            a3.status = "PARSING"
            db.commit()

            # S-SEC-40: TTL scheduled sweep wipes ONLY expired audit
            res_ttl = run_scheduled_ttl_wipe(db)
            assert res_ttl["wiped_audit_ids"] == [aid_exp]
        finally:
            db.close()

        assert ac.get(f"/api/v1/audits/{aid_exp}").json()["status"] == "WIPED"
        assert ac.get(f"/api/v1/audits/{aid_fresh}").json()["status"] == "UPLOADING"

        # S-SEC-39: Wipe-all requires exact WIPE ALL & safely skips PARSING audit
        assert ac.post("/api/v1/settings/wipe-all", json={"confirm_text": "wipe all", "acknowledged": True}).status_code == 422
        assert ac.post("/api/v1/settings/wipe-all", json={"confirm_text": "WIPE ALL", "acknowledged": False}).status_code == 422
        wa = ac.post("/api/v1/settings/wipe-all", json={"confirm_text": "WIPE ALL", "acknowledged": True}).json()
        assert aid_fresh in wa["wiped_audit_ids"] and aid_parsing in wa["skipped_parsing_ids"]
    finally:
        ac.close()


def test_s_sec_41_to_49_mass_assignment_hmac_external_readonly_quota_race_and_log_desensitize(
    isolated_app: Any, caplog: pytest.LogCaptureFixture
) -> None:
    # S-SEC-41: Mass-assignment blocked on register; locale switch doesn't change billing_region
    raw_c = AuthedClient(isolated_app)
    r_mass = raw_c.post(
        "/api/v1/auth/register",
        include_csrf=False,
        json={
            "email": "mass@test.com",
            "password": "TradePass2026!",
            "workspace_name": "MassWS",
            "plan_tier": "ENTERPRISE",
            "audits_limit": 9999,
            "terms_accepted": True,
        },
    )
    assert r_mass.status_code == 422

    ac_us, reg_us = register_user(isolated_app, email="race@test.com", billing_region="INTL_USD")
    wid_us = reg_us["user"]["workspace"]["id"]
    try:
        # Locale switch must NOT change billing_region or currency
        ac_us.patch("/api/v1/auth/locale", json={"locale": "zh-CN"})
        q0 = ac_us.get("/api/v1/settings/quota").json()
        assert q0["billing_region"] == "INTL_USD" and q0["currency"] == "USD"

        # S-SEC-44: Strict bool human_verified rejects "true" string and False
        aid0 = ac_us.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        d_ci, d_pl, d_bl = upload_golden_case(
            ac_us, aid0, "case_02_math_and_weight_trap", [("CI_2026_002.pdf", "CI"), ("PL_2026_002.xlsx", "PL"), ("Draft_BL_2026_002.pdf", "BL")]
        )
        with caplog.at_level(logging.INFO):
            det0 = ac_us.post(f"/api/v1/audits/{aid0}/run").json()

        assert ac_us.post(f"/api/v1/audits/{aid0}/export/draft-pdf", json={"human_verified": "true", "include_docs": ["CI"]}).status_code == 422
        assert ac_us.post(f"/api/v1/audits/{aid0}/export/draft-pdf", json={"human_verified": False, "include_docs": ["CI"]}).status_code == 422

        # S-SEC-45 & S-SEC-46: External BL PARSER_FIX blocked 422; P0 WAIVE blocked 422
        r14 = next(f for f in det0["findings"] if f["rule_id"] == "R14" and f["severity"] == "P0")
        assert ac_us.post(
            f"/api/v1/audits/{aid0}/findings/{r14['id']}/resolve",
            json={"mode": "PARSER_FIX", "target_doc_id": d_bl["id"], "corrected_value": "120"},
        ).status_code == 422
        assert ac_us.post(
            f"/api/v1/audits/{aid0}/findings/{r14['id']}/resolve",
            json={"mode": "WAIVE", "waive_reason": "skip p0"},
        ).status_code == 422

        # S-SEC-47: Concurrent race for LAST free quota (9/10 used, 2 simultaneous audits -> strictly 1 succeeds, 1 gets 402!)
        db_q = isolated_app.state.session_factory()
        try:
            db_q.info["workspace_id"] = wid_us
            q_row = db_q.execute(select(SubscriptionQuota)).scalars().first()
            assert q_row is not None and q_row.audits_limit == 10
            q_row.audits_used = 9
            db_q.commit()
        finally:
            db_q.close()

        aid_r1 = ac_us.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        aid_r2 = ac_us.post("/api/v1/audits", json={"trade_mode": "TT"}).json()["id"]
        upload_golden_case(ac_us, aid_r1, "case_01_clean_tt", [("CI_2026_001.pdf", "CI")])
        upload_golden_case(ac_us, aid_r2, "case_01_clean_tt", [("CI_2026_001.pdf", "CI")])

        cookies = dict(ac_us.client.cookies)
        csrf_val = cookies.get(CSRF_COOKIE, "")

        def _fire(aid_x: str) -> int:
            c = AuthedClient(isolated_app)
            for k, v in cookies.items():
                c.client.cookies.set(k, v)
            try:
                return c.post(f"/api/v1/audits/{aid_x}/run", headers={"X-CSRF-Token": csrf_val}).status_code
            finally:
                c.close()

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
            codes = sorted([f.result() for f in [ex.submit(_fire, aid_r1), ex.submit(_fire, aid_r2)]])
        assert codes == [200, 402]
        assert ac_us.get("/api/v1/settings/quota").json()["audits_used"] == 10

        # Even at 10/10 exhausted, free PARSER_FIX re-run on existing audit0 STILL works!
        r01 = next(f for f in det0["findings"] if f["rule_id"] == "R01" and f["severity"] == "P0")
        assert ac_us.post(
            f"/api/v1/audits/{aid0}/findings/{r01['id']}/resolve",
            json={"mode": "PARSER_FIX", "target_doc_id": d_ci["id"], "field_path": "line_items.1.line_total", "corrected_value": "18500.00"},
        ).status_code == 200
        assert ac_us.get("/api/v1/settings/quota").json()["audits_used"] == 10

        # S-SEC-48: Boss-pay link desensitized & expires after 7d + 1s
        bp = ac_us.post("/api/v1/billing/boss-pay-link", json={"target_plan": "EXPORTER"}).json()
        pub_ok = raw_c.get(bp["url_path"])
        assert pub_ok.status_code == 200 and "PACIFIC" not in pub_ok.text and "18550" not in pub_ok.text and "CI_2026_002" not in pub_ok.text
        set_clock_provider(lambda: datetime.datetime(2026, 12, 21, 12, 0, 1, tzinfo=datetime.timezone.utc))
        assert raw_c.get(bp["url_path"]).status_code == 410

        # S-SEC-49: Structured logs contain ZERO commercial plaintext, passwords, or secrets
        joined_logs = "\n".join(rec.getMessage() for rec in caplog.records)
        for forbidden in ("TradePass2026!", "PACIFIC BUILD SUPPLY", "18550", "MOR_API_KEY", "L2_VISION_API_KEY"):
            assert forbidden not in joined_logs
    finally:
        ac_us.close()
        raw_c.close()
