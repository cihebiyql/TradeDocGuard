"""Unit TDD suite for packages/doc_core (U-CORE-01 through U-CORE-44).

Strictly no mocks for real parsers (pdfplumber, openpyxl, xlrd, pypdf, zipfile).
Consumes real golden fixtures under fixtures/golden/ and real binary fixtures.
"""

from __future__ import annotations

import ast
import concurrent.futures
import datetime
import io
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

import openpyxl
import pytest
import xlwt
from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

REPO_ROOT = Path(__file__).resolve().parents[3]
GOLDEN_ROOT = REPO_ROOT / "fixtures" / "golden"
DOC_CORE_SRC = REPO_ROOT / "packages" / "doc_core" / "src" / "doc_core"


def _make_xls_bytes() -> bytes:
    wb = xlwt.Workbook()
    ws1 = wb.add_sheet("Sheet1")
    ws1.write(0, 0, "Code")
    ws1.write(0, 1, "Qty")
    ws1.write_merge(2, 3, 0, 0, "LOT-99")
    ws1.write(2, 1, 100)
    ws1.write(3, 1, 200)
    ws2 = wb.add_sheet("Second")
    ws2.write(0, 0, "Extra")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_zip_xlsx_bytes(uncompressed_total: int, entry_count: int, evil_path: str | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if evil_path:
            zf.writestr(evil_path, b"evil")
        per = uncompressed_total // max(entry_count, 1)
        rem = uncompressed_total - per * entry_count
        for i in range(entry_count):
            sz = per + (rem if i == 0 else 0)
            zf.writestr(f"xl/worksheets/part_{i}.xml", b"0" * sz)
    return buf.getvalue()


def _make_custom_pdf(
    *,
    crop_box: tuple[float, float, float, float] | None = None,
    rotate: int = 0,
    draw_items: list[tuple[float, float, str]] | None = None,
    pages: int = 1,
    image_only: bool = False,
    whitespace_only: bool = False,
) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    for p in range(pages):
        if image_only:
            img = Image.new("RGB", (200, 200), "white")
            img_buf = io.BytesIO()
            img.save(img_buf, format="PNG")
            img_buf.seek(0)
            from reportlab.lib.utils import ImageReader

            c.drawImage(ImageReader(img_buf), 20, 20, width=500, height=700)
            if whitespace_only:
                c.drawString(50, 500, "            ")
        elif draw_items:
            for x, y, txt in draw_items:
                c.drawString(x, y, txt)
        else:
            c.drawString(72, 720, f"PAGE-{p + 1}-HEADER")
        c.showPage()
    c.save()
    raw = buf.getvalue()
    if crop_box or rotate:
        reader = PdfReader(io.BytesIO(raw))
        writer = PdfWriter()
        for page in reader.pages:
            if crop_box:
                page.cropbox.lower_left = (crop_box[0], crop_box[1])
                page.cropbox.upper_right = (crop_box[2], crop_box[3])
            if rotate:
                page.rotate(rotate)
            writer.add_page(page)
        out = io.BytesIO()
        writer.write(out)
        return out.getvalue()
    return raw


def _make_cached_formula_xlsx(cached_val: str | None) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws["A1"] = "Item"
    ws["B1"] = "Amount"
    ws["B2"] = 1000.0
    ws["B3"] = 250.5
    ws["B4"] = "=SUM(B2:B3)"
    buf = io.BytesIO()
    wb.save(buf)
    if cached_val is None:
        return buf.getvalue()
    # Inject cached <v> value into sheet1.xml just as Excel does on save
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(buf.getvalue()), "r") as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                xml = data.decode("utf-8")
                xml = xml.replace(
                    "<f>SUM(B2:B3)</f>",
                    f"<f>SUM(B2:B3)</f><v>{cached_val}</v>",
                )
                data = xml.encode("utf-8")
            zout.writestr(item, data)
    return out.getvalue()


def _parse_golden_worker(path_str: str) -> str:
    from doc_core.pipeline import parse_document

    p = Path(path_str)
    doc = parse_document(p.read_bytes(), p.name)
    return doc.model_dump_json()


# ─── U-CORE-41..43 Architecture Isolation (P0) ───


def test_u_core_41_ast_import_isolation() -> None:
    forbidden = {"backend", "trade_domain", "sqlalchemy", "alembic", "fastapi", "starlette", "weasyprint"}
    py_files = list(DOC_CORE_SRC.rglob("*.py"))
    assert py_files, "packages/doc_core/src/doc_core must contain Python source files"
    violations: list[str] = []
    for f in py_files:
        tree = ast.parse(f.read_text(encoding="utf-8"), filename=str(f))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root_mod = alias.name.split(".")[0]
                    if root_mod in forbidden:
                        violations.append(f"{f.name}:{node.lineno} imports {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                root_mod = node.module.split(".")[0]
                if root_mod in forbidden:
                    violations.append(f"{f.name}:{node.lineno} from {node.module}")
    assert violations == [], f"Architecture isolation violations: {violations}"


def test_u_core_42_public_symbols_zero_domain_pollution() -> None:
    import doc_core
    from doc_core import models

    banned = {
        "shipper",
        "consignee",
        "notify_party",
        "incoterms",
        "hs_code",
        "carton",
        "bill_of_lading",
        "letter_of_credit",
        "lc_no",
        "commercial_invoice",
        "packing_list",
        "workspace_id",
        "audit_run",
    }
    hits: list[str] = []
    for name in dir(doc_core) + dir(models):
        low = name.lower()
        for b in banned:
            if b in low:
                hits.append(name)
        obj = getattr(models, name, None)
        if hasattr(obj, "model_fields"):
            for fld in obj.model_fields.keys():
                for b in banned:
                    if b in fld.lower():
                        hits.append(f"{name}.{fld}")
    assert hits == [], f"Domain leakage in doc_core symbols/fields: {hits}"


def test_u_core_43_standalone_subprocess_import_and_parse() -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO_ROOT / "packages" / "doc_core" / "src")
    code = (
        "import json; from pathlib import Path; from doc_core.pipeline import parse_document; "
        f"r = Path(r'{GOLDEN_ROOT / 'case_01_clean_tt'}'); "
        "d1 = parse_document((r/'CI_2026_001.pdf').read_bytes(), 'CI_2026_001.pdf'); "
        "d2 = parse_document((r/'PL_2026_001.xlsx').read_bytes(), 'PL_2026_001.xlsx'); "
        "assert d1.parse_tier == 'L1' and d2.parse_tier == 'L1'; "
        "print(json.dumps({'ci_tables': len(d1.tables), 'pl_tables': len(d2.tables)}))"
    )
    proc = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"Standalone doc_core failed: {proc.stderr}"
    payload = json.loads(proc.stdout.strip())
    assert payload["ci_tables"] >= 2 and payload["pl_tables"] >= 1


# ─── U-CORE-01..13 Ingestion Gate & Slicing ───


def test_u_core_01_golden_clean_tt_passes_gate() -> None:
    from doc_core.ingestion_gate import inspect_file

    c1 = GOLDEN_ROOT / "case_01_clean_tt"
    r_ci = inspect_file((c1 / "CI_2026_001.pdf").read_bytes(), "CI_2026_001.pdf")
    r_pl = inspect_file((c1 / "PL_2026_001.xlsx").read_bytes(), "PL_2026_001.xlsx")
    r_bl = inspect_file((c1 / "Draft_BL_2026_001.pdf").read_bytes(), "Draft_BL_2026_001.pdf")

    for r in (r_ci, r_pl, r_bl):
        assert r.gate_status == "PASSED_L1"
        assert r.gate_error_code is None
        assert len(r.sha256_hash) == 64 and r.sha256_hash == r.sha256_hash.lower()
    assert r_ci.page_count == 1 and r_ci.extracted_text_chars == 769
    assert r_bl.page_count == 1 and r_bl.extracted_text_chars == 785
    assert r_pl.sheet_names == ["Packing List"]


def test_u_core_02_magic_bytes_validation() -> None:
    from doc_core.ingestion_gate import inspect_file

    r_xls = inspect_file(_make_xls_bytes(), "legacy.xls")
    assert r_xls.gate_status == "PASSED_L1"
    r_fake_pdf = inspect_file(b"<html><body>not a pdf</body></html>", "fake.pdf")
    assert r_fake_pdf.gate_status == "BLOCKED" and r_fake_pdf.gate_error_code == "INVALID_MAGIC_OR_FORMAT"
    r_spoof_xlsx = inspect_file(b"plain text disguised as xlsx", "spoof.xlsx")
    assert r_spoof_xlsx.gate_status == "BLOCKED" and r_spoof_xlsx.gate_error_code == "INVALID_MAGIC_OR_FORMAT"


def test_u_core_03_extension_whitelist() -> None:
    from doc_core.ingestion_gate import inspect_file

    valid_pdf = (GOLDEN_ROOT / "case_01_clean_tt" / "CI_2026_001.pdf").read_bytes()
    for fname, data in [("invoice.exe", valid_pdf), ("invoice.zip", valid_pdf), ("packing.csv", b"a,b\n1,2"), ("quote.docx", b"PK\x03\x04")]:
        rep = inspect_file(data, fname)
        assert rep.gate_status == "BLOCKED" and rep.gate_error_code == "UNSUPPORTED_EXTENSION"


def test_u_core_04_zip_bomb_size_boundary() -> None:
    from doc_core.ingestion_gate import inspect_file

    exact = _make_zip_xlsx_bytes(50 * 1024 * 1024, 5)
    over = _make_zip_xlsx_bytes(50 * 1024 * 1024 + 1, 5)
    r_exact = inspect_file(exact, "exact50mb.xlsx")
    assert r_exact.gate_error_code != "ZIP_BOMB_SIZE_EXCEEDED"
    r_over = inspect_file(over, "over50mb.xlsx")
    assert r_over.gate_status == "BLOCKED" and r_over.gate_error_code == "ZIP_BOMB_SIZE_EXCEEDED"


def test_u_core_05_zip_bomb_entries_boundary() -> None:
    from doc_core.ingestion_gate import inspect_file

    exact = _make_zip_xlsx_bytes(1024, 200)
    over = _make_zip_xlsx_bytes(1024, 201)
    assert inspect_file(exact, "e200.xlsx").gate_error_code != "ZIP_BOMB_TOO_MANY_ENTRIES"
    r_over = inspect_file(over, "e201.xlsx")
    assert r_over.gate_status == "BLOCKED" and r_over.gate_error_code == "ZIP_BOMB_TOO_MANY_ENTRIES"


def test_u_core_06_encrypted_pdf_golden() -> None:
    from doc_core.ingestion_gate import inspect_file

    data = (GOLDEN_ROOT / "case_05_corrupt_and_scanned" / "CI_encrypted.pdf").read_bytes()
    rep = inspect_file(data, "CI_encrypted.pdf")
    assert rep.gate_status == "BLOCKED" and rep.gate_error_code == "ENCRYPTED_PDF"


def test_u_core_07_corrupt_pdf_golden() -> None:
    from doc_core.ingestion_gate import inspect_file

    data = (GOLDEN_ROOT / "case_05_corrupt_and_scanned" / "PL_corrupt.pdf").read_bytes()
    rep = inspect_file(data, "PL_corrupt.pdf")
    assert rep.gate_status == "BLOCKED" and rep.gate_error_code == "CORRUPT_PDF"


def test_u_core_08_scanned_no_text_pdf_golden() -> None:
    from doc_core.ingestion_gate import inspect_file

    data = (GOLDEN_ROOT / "case_05_corrupt_and_scanned" / "Draft_BL_scanned_no_text.pdf").read_bytes()
    rep = inspect_file(data, "Draft_BL_scanned_no_text.pdf")
    assert rep.gate_status == "SCANNED_PENDING"
    assert rep.gate_error_code == "NO_TEXT_LAYER_REQUIRES_L2_OCR"
    assert rep.page_count == 1 and rep.extracted_text_chars == 0 and rep.requires_l2 is True


def test_u_core_09_file_size_20mb_boundary() -> None:
    from doc_core.ingestion_gate import inspect_file

    base = (GOLDEN_ROOT / "case_01_clean_tt" / "CI_2026_001.pdf").read_bytes()
    exact = base + b" " * (20 * 1024 * 1024 - len(base))
    over = exact + b" "
    assert inspect_file(exact, "exact20mb.pdf").gate_error_code != "FILE_TOO_LARGE"
    r_over = inspect_file(over, "over20mb.pdf")
    assert r_over.gate_status == "BLOCKED" and r_over.gate_error_code == "FILE_TOO_LARGE"


def test_u_core_10_empty_corrupt_zip_slip_traversal() -> None:
    from doc_core.ingestion_gate import inspect_file

    assert inspect_file(b"", "empty.pdf").gate_error_code == "EMPTY_FILE"
    assert inspect_file(b"PK\x03\x04" + b"\x00" * 60, "bad.xlsx").gate_error_code == "CORRUPT_ARCHIVE"
    slip = _make_zip_xlsx_bytes(100, 1, evil_path="../../evil.xml")
    assert inspect_file(slip, "slip.xlsx").gate_error_code == "ZIP_PATH_TRAVERSAL"
    valid_pdf = (GOLDEN_ROOT / "case_01_clean_tt" / "CI_2026_001.pdf").read_bytes()
    trav = inspect_file(valid_pdf, "../../etc/passwd.pdf")
    assert trav.gate_status == "PASSED_L1"
    assert "/" not in trav.filename and "\\" not in trav.filename and ".." not in trav.filename


def test_u_core_11_whitespace_only_scanned_pdf() -> None:
    from doc_core.ingestion_gate import inspect_file

    raw = _make_custom_pdf(image_only=True, whitespace_only=True)
    rep = inspect_file(raw, "ws_scan.pdf")
    assert rep.gate_status == "SCANNED_PENDING" and rep.gate_error_code == "NO_TEXT_LAYER_REQUIRES_L2_OCR"


def test_u_core_12_page_range_slicing_validation() -> None:
    from doc_core.errors import InvalidPageRangeError
    from doc_core.slicing import parse_and_validate_page_ranges

    assert parse_and_validate_page_ranges(["2"], 5) == [[2]]
    assert parse_and_validate_page_ranges(["1-2", "3-5"], 5) == [[1, 2], [3, 4, 5]]
    with pytest.raises(InvalidPageRangeError) as e1:
        parse_and_validate_page_ranges(["5-2"], 5)
    assert e1.value.code == "REVERSED_RANGE"
    with pytest.raises(InvalidPageRangeError) as e2:
        parse_and_validate_page_ranges(["0-2"], 5)
    assert e2.value.code == "OUT_OF_BOUNDS"
    with pytest.raises(InvalidPageRangeError) as e3:
        parse_and_validate_page_ranges(["4-6"], 5)
    assert e3.value.code == "OUT_OF_BOUNDS"
    with pytest.raises(InvalidPageRangeError) as e4:
        parse_and_validate_page_ranges(["1-3", "3-5"], 5)
    assert e4.value.code == "OVERLAPPING_RANGES"


def test_u_core_13_blocked_gate_rejected_by_parser() -> None:
    from doc_core.errors import GateRejectionError
    from doc_core.ingestion_gate import inspect_file
    from doc_core.pdf_parser import parse_pdf

    raw = (GOLDEN_ROOT / "case_05_corrupt_and_scanned" / "CI_encrypted.pdf").read_bytes()
    rep = inspect_file(raw, "CI_encrypted.pdf")
    with pytest.raises(GateRejectionError) as exc:
        parse_pdf(raw, rep)
    assert exc.value.error_code == "ENCRYPTED_PDF"


# ─── U-CORE-14..23 PDF Parser & PdfNormRect ───


def test_u_core_14_golden_single_page_pdfs() -> None:
    from doc_core.ingestion_gate import inspect_file
    from doc_core.pdf_parser import parse_pdf

    ci_raw = (GOLDEN_ROOT / "case_01_clean_tt" / "CI_2026_001.pdf").read_bytes()
    bl_raw = (GOLDEN_ROOT / "case_01_clean_tt" / "Draft_BL_2026_001.pdf").read_bytes()
    lc_raw = (GOLDEN_ROOT / "case_03_lc_entity_date_drift" / "LC_MT700_2026_003.pdf").read_bytes()

    ci_doc = parse_pdf(ci_raw, inspect_file(ci_raw, "CI_2026_001.pdf"))
    bl_doc = parse_pdf(bl_raw, inspect_file(bl_raw, "Draft_BL_2026_001.pdf"))
    lc_doc = parse_pdf(lc_raw, inspect_file(lc_raw, "LC_MT700_2026_003.pdf"))

    assert ci_doc.parse_tier == "L1" and len(ci_doc.tables) == 2
    assert len(ci_doc.tables[0].rows) == 8
    assert len(ci_doc.tables[1].rows) == 3  # 2 data rows + TOTAL
    assert "11,250.00" in ci_doc.full_text and "15,450.00" in ci_doc.full_text
    assert len(bl_doc.tables[0].rows) == 14
    assert len(lc_doc.tables[0].rows) == 10
    assert all(b.anchor is not None for b in ci_doc.text_blocks)


def test_u_core_15_multipage_table_stitching_and_header_dedupe() -> None:
    from doc_core.ingestion_gate import inspect_file
    from doc_core.pdf_parser import parse_pdf

    raw = (GOLDEN_ROOT / "case_04_multipage_complex" / "CI_2026_004_MultiPage.pdf").read_bytes()
    doc = parse_pdf(raw, inspect_file(raw, "CI_2026_004_MultiPage.pdf"))
    # Table 0 = 2-col metadata (8 rows); Table 1 = stitched 7-col items table (35 data rows + 1 TOTAL = 36 rows)
    assert len(doc.tables) == 2
    items_tbl = doc.tables[1]
    assert items_tbl.page_span == [1, 2]
    assert len(items_tbl.rows) == 36
    row22 = [r for r in items_tbl.rows if any("SKU-022" in (c.raw_text or "") for c in r)]
    assert len(row22) == 1
    row30 = [r for r in items_tbl.rows if any("SKU-030" in (c.raw_text or "") for c in r)]
    assert len(row30) == 1
    assert row30[0][0].anchor.page == 2


def test_u_core_16_pdf_norm_rect_upright_precision() -> None:
    from doc_core.ingestion_gate import inspect_file
    from doc_core.pdf_parser import parse_pdf

    raw = (GOLDEN_ROOT / "case_02_math_and_weight_trap" / "CI_2026_002.pdf").read_bytes()
    doc = parse_pdf(raw, inspect_file(raw, "CI_2026_002.pdf"))
    by_txt = {b.text: b.anchor for b in doc.text_blocks}
    title_a = next(a for t, a in by_txt.items() if "COMMERCIAL" in t)
    amt_a = next(a for t, a in by_txt.items() if "18,550.00" in t)
    tot_a = next(a for t, a in by_txt.items() if t.strip() == "TOTAL")
    for a in (title_a, amt_a, tot_a):
        assert a.page == 1 and 0.0 <= a.x0 < a.x1 <= 1.0 and 0.0 <= a.y0 < a.y1 <= 1.0
    assert title_a.y0 < amt_a.y0 < tot_a.y0


def test_u_core_17_pdf_norm_rect_cropbox_offset() -> None:
    from doc_core.ingestion_gate import inspect_file
    from doc_core.pdf_parser import parse_pdf

    # CropBox = [72, 100, 540, 700] -> width 468, height 600. Draw at (306, 400) -> x=0.5, y=0.5
    raw = _make_custom_pdf(crop_box=(72, 100, 540, 700), draw_items=[(306, 400, "CROP-ANCHOR-01")])
    doc = parse_pdf(raw, inspect_file(raw, "crop.pdf"))
    a = next(b.anchor for b in doc.text_blocks if "CROP-ANCHOR-01" in b.text)
    assert abs(a.x0 - 0.5) < 0.02 and abs(a.y1 - 0.5) < 0.02


def test_u_core_18_pdf_norm_rect_rotate_90() -> None:
    from doc_core.ingestion_gate import inspect_file
    from doc_core.pdf_parser import parse_pdf

    raw = _make_custom_pdf(rotate=90, draw_items=[(100, 720, "TOP-TITLE-90")])
    doc = parse_pdf(raw, inspect_file(raw, "rot90.pdf"))
    a = next(b.anchor for b in doc.text_blocks if "TOP-TITLE-90" in b.text)
    assert 0.0 <= a.x0 < a.x1 <= 1.0 and 0.0 <= a.y0 < a.y1 <= 1.0
    assert a.x0 > 0.70


def test_u_core_19_pdf_norm_rect_rotate_180_and_270() -> None:
    from doc_core.ingestion_gate import inspect_file
    from doc_core.pdf_parser import parse_pdf

    r0 = _make_custom_pdf(rotate=0, draw_items=[(100, 720, "TOP-MARK")])
    r180 = _make_custom_pdf(rotate=180, draw_items=[(100, 720, "TOP-MARK")])
    r270 = _make_custom_pdf(rotate=270, draw_items=[(100, 720, "TOP-MARK")])

    a0 = next(b.anchor for b in parse_pdf(r0, inspect_file(r0, "r0.pdf")).text_blocks if "TOP-MARK" in b.text)
    a180 = next(b.anchor for b in parse_pdf(r180, inspect_file(r180, "r180.pdf")).text_blocks if "TOP-MARK" in b.text)
    a270 = next(b.anchor for b in parse_pdf(r270, inspect_file(r270, "r270.pdf")).text_blocks if "TOP-MARK" in b.text)

    assert a270.x1 < 0.30 and a270.x0 < a270.x1 and a270.y0 < a270.y1
    assert a180.y0 > 0.70
    assert abs(a180.x0 - (1.0 - a0.x1)) < 0.01 and abs(a180.y0 - (1.0 - a0.y1)) < 0.01


def test_u_core_20_cropbox_plus_rotation_combined() -> None:
    from doc_core.ingestion_gate import inspect_file
    from doc_core.pdf_parser import parse_pdf

    # CropBox=[40, 50, 540, 750], center is (290, 400)
    for rot in (90, 270):
        raw = _make_custom_pdf(crop_box=(40, 50, 540, 750), rotate=rot, draw_items=[(265, 396, "CENTER-MARK")])
        doc = parse_pdf(raw, inspect_file(raw, f"comb_{rot}.pdf"))
        a = next(b.anchor for b in doc.text_blocks if "CENTER-MARK" in b.text)
        cx, cy = (a.x0 + a.x1) / 2.0, (a.y0 + a.y1) / 2.0
        assert abs(cx - 0.5) < 0.06 and abs(cy - 0.5) < 0.06


def test_u_core_21_pdf_page_range_preserves_physical_page_number() -> None:
    from doc_core.ingestion_gate import inspect_file
    from doc_core.pdf_parser import parse_pdf

    raw = (GOLDEN_ROOT / "case_04_multipage_complex" / "CI_2026_004_MultiPage.pdf").read_bytes()
    doc = parse_pdf(raw, inspect_file(raw, "CI_2026_004_MultiPage.pdf"), page_range="2-2")
    assert "SKU-001" not in doc.full_text
    assert "SKU-030" in doc.full_text
    assert all(b.anchor.page == 2 for b in doc.text_blocks)


def test_u_core_22_heterogeneous_tables_not_misstitched() -> None:
    from doc_core.ingestion_gate import inspect_file
    from doc_core.pdf_parser import parse_pdf

    raw = (GOLDEN_ROOT / "case_04_multipage_complex" / "CI_2026_004_MultiPage.pdf").read_bytes()
    doc = parse_pdf(raw, inspect_file(raw, "CI_2026_004_MultiPage.pdf"))
    assert len(doc.tables) == 2
    assert len(doc.tables[0].rows[0]) == 2
    assert len(doc.tables[1].rows[0]) == 7


def test_u_core_23_glyph_overflow_safe_clamping() -> None:
    from doc_core.ingestion_gate import inspect_file
    from doc_core.pdf_parser import parse_pdf

    raw = _make_custom_pdf(crop_box=(72, 100, 540, 700), draw_items=[(70, 400, "EDGE-GLYPH")])
    doc = parse_pdf(raw, inspect_file(raw, "edge.pdf"))
    assert doc.text_blocks
    for b in doc.text_blocks:
        assert 0.0 <= b.anchor.x0 <= b.anchor.x1 <= 1.0
        assert 0.0 <= b.anchor.y0 <= b.anchor.y1 <= 1.0


# ─── U-CORE-24..33 Excel Parser & ExcelCellRef ───


def test_u_core_24_golden_xlsx_coordinates() -> None:
    from doc_core.excel_parser import parse_excel
    from doc_core.ingestion_gate import inspect_file

    r2 = (GOLDEN_ROOT / "case_02_math_and_weight_trap" / "PL_2026_002.xlsx").read_bytes()
    d2 = parse_excel(r2, inspect_file(r2, "PL_2026_002.xlsx"))
    cells = {(c.anchor.row, c.anchor.col): c for row in d2.tables[0].rows for c in row}
    assert cells[(10, 6)].raw_text == "420.5" and cells[(10, 6)].anchor.sheet == "Packing List"
    assert cells[(10, 7)].raw_text == "410" or cells[(10, 7)].raw_text == "410.0"
    assert cells[(11, 5)].raw_text == "122"

    r4 = (GOLDEN_ROOT / "case_04_multipage_complex" / "PL_2026_004_MultiPage.xlsx").read_bytes()
    d4 = parse_excel(r4, inspect_file(r4, "PL_2026_004_MultiPage.xlsx"))
    assert len(d4.tables[0].rows) >= 43


def test_u_core_25_merged_cells_forward_fill() -> None:
    from doc_core.excel_parser import parse_excel
    from doc_core.ingestion_gate import inspect_file

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Merged"
    ws["B1"] = "MEASUREMENTS"
    ws.merge_cells("B1:D1")
    ws["A2"] = "BATCH-01"
    ws.merge_cells("A2:A4")
    ws["E5"] = "PALLET-X"
    ws.merge_cells("E5:F6")
    buf = io.BytesIO()
    wb.save(buf)
    raw = buf.getvalue()

    doc = parse_excel(raw, inspect_file(raw, "merged.xlsx"))
    cells = {(c.anchor.row, c.anchor.col): c for row in doc.tables[0].rows for c in row}
    for pos in [(2, 1), (3, 1), (4, 1)]:
        assert cells[pos].raw_text == "BATCH-01"
    assert cells[(3, 1)].is_merged_fill is True and cells[(3, 1)].merged_origin.row == 2 and cells[(3, 1)].merged_origin.col == 1
    for pos in [(1, 2), (1, 3), (1, 4)]:
        assert cells[pos].raw_text == "MEASUREMENTS"
    for pos in [(5, 5), (5, 6), (6, 5), (6, 6)]:
        assert cells[pos].raw_text == "PALLET-X"
    assert cells[(6, 6)].is_merged_fill is True and cells[(6, 6)].merged_origin.row == 5 and cells[(6, 6)].merged_origin.col == 5


def test_u_core_26_uncached_formula_blocked() -> None:
    from doc_core.ingestion_gate import inspect_file

    raw = _make_cached_formula_xlsx(cached_val=None)
    rep = inspect_file(raw, "uncached.xlsx")
    assert rep.gate_status == "BLOCKED"
    assert rep.gate_error_code == "UNCACHED_FORMULA"
    assert any("B4" in str(d) or "(4, 2)" in str(d) for d in rep.error_details)


def test_u_core_27_cached_formula_passes() -> None:
    from doc_core.excel_parser import parse_excel
    from doc_core.ingestion_gate import inspect_file

    raw = _make_cached_formula_xlsx(cached_val="1250.50")
    rep = inspect_file(raw, "cached.xlsx")
    assert rep.gate_status == "PASSED_L1"
    doc = parse_excel(raw, rep)
    cells = {(c.anchor.row, c.anchor.col): c for row in doc.tables[0].rows for c in row}
    assert cells[(4, 2)].raw_text in ("1250.5", "1250.50") and not cells[(4, 2)].raw_text.startswith("=")


def test_u_core_28_legacy_xls_xlrd_with_merged_cells() -> None:
    from doc_core.excel_parser import parse_excel
    from doc_core.ingestion_gate import inspect_file

    raw = _make_xls_bytes()
    rep = inspect_file(raw, "legacy.xls")
    assert rep.gate_status == "PASSED_L1"
    doc = parse_excel(raw, rep, sheet_selector="Sheet1")
    cells = {(c.anchor.row, c.anchor.col): c for row in doc.tables[0].rows for c in row}
    assert cells[(1, 1)].raw_text == "Code"
    assert cells[(3, 1)].raw_text == "LOT-99"
    assert cells[(4, 1)].raw_text == "LOT-99" and cells[(4, 1)].is_merged_fill is True


def test_u_core_29_multi_sheet_selector() -> None:
    from doc_core.excel_parser import parse_excel
    from doc_core.ingestion_gate import inspect_file

    wb = openpyxl.Workbook()
    ws_a = wb.active
    ws_a.title = "Sheet_A"
    ws_a.append(["OnlyA", 1])
    ws_b = wb.create_sheet("Sheet_B")
    ws_b.append(["OnlyB", 2])
    wb.create_sheet("Empty_C")
    buf = io.BytesIO()
    wb.save(buf)
    raw = buf.getvalue()

    rep = inspect_file(raw, "multi.xlsx")
    assert rep.sheet_names == ["Sheet_A", "Sheet_B", "Empty_C"]
    da = parse_excel(raw, rep, sheet_selector="Sheet_A")
    db = parse_excel(raw, rep, sheet_selector="Sheet_B")
    assert "OnlyA" in da.full_text and "OnlyB" not in da.full_text
    assert "OnlyB" in db.full_text and "OnlyA" not in db.full_text


def test_u_core_30_missing_sheet_and_empty_sheet() -> None:
    from doc_core.errors import SheetNotFoundError
    from doc_core.excel_parser import parse_excel
    from doc_core.ingestion_gate import inspect_file

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Empty_C"
    buf = io.BytesIO()
    wb.save(buf)
    raw = buf.getvalue()
    rep = inspect_file(raw, "empty_sheet.xlsx")
    with pytest.raises(SheetNotFoundError):
        parse_excel(raw, rep, sheet_selector="MissingSheet")
    doc = parse_excel(raw, rep, sheet_selector="Empty_C")
    assert doc.tables[0].rows == []


def test_u_core_31_numeric_precision_date_and_cell_error() -> None:
    from doc_core.excel_parser import parse_excel
    from doc_core.ingestion_gate import inspect_file

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Types"
    ws["A1"] = 0.1 + 0.2
    ws["B1"] = "8504409900"
    ws["C1"] = datetime.datetime(2026, 12, 8, 0, 0, 0)
    ws["D1"] = "#REF!"
    ws["E1"] = "#DIV/0!"
    buf = io.BytesIO()
    wb.save(buf)
    raw = buf.getvalue()
    doc = parse_excel(raw, inspect_file(raw, "types.xlsx"))
    row = doc.tables[0].rows[0]
    assert row[0].raw_text == "0.3"
    assert row[1].raw_text == "8504409900"
    assert row[2].raw_text == "2026-12-08"
    assert row[3].cell_error == "#REF!" and row[4].cell_error == "#DIV/0!"


def test_u_core_32_trim_trailing_styled_empty_rows() -> None:
    from doc_core.excel_parser import parse_excel
    from doc_core.ingestion_gate import inspect_file
    from openpyxl.styles import Border, Side

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Dense"
    for r in range(1, 501):
        ws.cell(r, 1, f"ROW-{r}")
    thin = Border(bottom=Side(style="thin"))
    for r in range(501, 1500):
        ws.cell(r, 1).border = thin
    buf = io.BytesIO()
    wb.save(buf)
    raw = buf.getvalue()
    doc = parse_excel(raw, inspect_file(raw, "dense.xlsx"))
    assert len(doc.tables[0].rows) == 500


def test_u_core_33_excel_cell_ref_a1_and_validation() -> None:
    from doc_core.models import ExcelCellRef
    from pydantic import ValidationError

    assert ExcelCellRef(sheet="PL", row=1, col=1).to_a1() == "PL!A1"
    assert ExcelCellRef(sheet="PL", row=14, col=7).to_a1() == "PL!G14"
    assert ExcelCellRef(sheet="PL", row=10, col=26).to_a1() == "PL!Z10"
    assert ExcelCellRef(sheet="PL", row=10, col=27).to_a1() == "PL!AA10"
    assert ExcelCellRef(sheet="Packing List", row=2, col=28).to_a1() == "'Packing List'!AB2"
    with pytest.raises(ValidationError):
        ExcelCellRef(sheet="PL", row=0, col=1)
    with pytest.raises(ValidationError):
        ExcelCellRef(sheet="PL", row=1, col=-1)


# ─── U-CORE-34..40 L2 Vision Protocol ───


class _CountingStubL2:
    def __init__(self, mode: str = "ok", confidences: list[float] | None = None) -> None:
        self.calls = 0
        self.received_pages: list[int] = []
        self.mode = mode
        self.confidences = confidences or [0.88]

    def extract_pages(self, pages: list[Any]) -> Any:
        from doc_core.l2_protocol import L2BlockDraft, L2ExtractionResponse
        from doc_core.models import PdfNormRect

        self.calls += 1
        self.received_pages = [p.page_number for p in pages]
        if self.mode == "timeout":
            raise TimeoutError("Vision API timed out")
        if self.mode == "http503":
            raise RuntimeError("HTTP 503 Service Unavailable")
        if self.mode == "bad_conf":
            return {"blocks": [{"text": "X", "confidence": 1.35, "page": 1, "x0": 0.1, "y0": 0.1, "x1": 0.5, "y1": 0.2}]}
        if self.mode == "bad_rect":
            return {"blocks": [{"text": "X", "confidence": 0.8, "page": 1, "x0": -0.5, "y0": 0.1, "x1": 1.8, "y1": 0.2}]}
        blocks = [
            L2BlockDraft(
                text=f"SCANNED-BLOCK-{i}",
                anchor=PdfNormRect(page=pages[0].page_number, x0=0.1, y0=0.1 + i * 0.05, x1=0.6, y1=0.14 + i * 0.05),
                confidence=c,
            )
            for i, c in enumerate(self.confidences)
        ]
        return L2ExtractionResponse(blocks=blocks)


def test_u_core_34_l2_never_called_when_unauthorized() -> None:
    from doc_core.pipeline import parse_document

    raw = (GOLDEN_ROOT / "case_05_corrupt_and_scanned" / "Draft_BL_scanned_no_text.pdf").read_bytes()
    stub = _CountingStubL2()
    doc = parse_document(raw, "Draft_BL_scanned_no_text.pdf", l2_authorized=False, l2_adapter=stub)
    assert doc.parse_tier == "SKIPPED" and stub.calls == 0


def test_u_core_35_l2_authorized_marks_source_and_review() -> None:
    from doc_core.pipeline import parse_document

    raw = (GOLDEN_ROOT / "case_05_corrupt_and_scanned" / "Draft_BL_scanned_no_text.pdf").read_bytes()
    stub = _CountingStubL2(confidences=[0.88])
    doc = parse_document(raw, "Draft_BL_scanned_no_text.pdf", l2_authorized=True, l2_adapter=stub)
    assert stub.calls == 1 and doc.parse_tier == "L2" and doc.requires_human_review is True
    assert doc.text_blocks[0].source == "L2_OCR" and doc.text_blocks[0].confidence == 0.88


def test_u_core_36_l2_null_adapter_graceful_degradation() -> None:
    from doc_core.l2_protocol import NullL2VisionAdapter
    from doc_core.pipeline import parse_document

    raw = (GOLDEN_ROOT / "case_05_corrupt_and_scanned" / "Draft_BL_scanned_no_text.pdf").read_bytes()
    doc = parse_document(raw, "Draft_BL_scanned_no_text.pdf", l2_authorized=True, l2_adapter=NullL2VisionAdapter())
    assert doc.status == "l2_unavailable" and doc.error_code == "L2_UNAVAILABLE" and doc.parse_tier == "SKIPPED"
    ci_raw = (GOLDEN_ROOT / "case_01_clean_tt" / "CI_2026_001.pdf").read_bytes()
    assert parse_document(ci_raw, "CI_2026_001.pdf").parse_tier == "L1"


def test_u_core_37_l2_timeout_and_503_degradation() -> None:
    from doc_core.pipeline import parse_document

    raw = (GOLDEN_ROOT / "case_05_corrupt_and_scanned" / "Draft_BL_scanned_no_text.pdf").read_bytes()
    d1 = parse_document(raw, "scan.pdf", l2_authorized=True, l2_adapter=_CountingStubL2("timeout"))
    assert d1.status == "l2_failed" and d1.error_code == "L2_TIMEOUT"
    d2 = parse_document(raw, "scan.pdf", l2_authorized=True, l2_adapter=_CountingStubL2("http503"))
    assert d2.status == "l2_failed" and d2.error_code == "L2_PROVIDER_ERROR"


def test_u_core_38_l2_malformed_response_rejected() -> None:
    from doc_core.pipeline import parse_document

    raw = (GOLDEN_ROOT / "case_05_corrupt_and_scanned" / "Draft_BL_scanned_no_text.pdf").read_bytes()
    for mode in ("bad_conf", "bad_rect"):
        d = parse_document(raw, "scan.pdf", l2_authorized=True, l2_adapter=_CountingStubL2(mode))
        assert d.status == "l2_failed" and d.error_code == "L2_INVALID_RESPONSE"


def test_u_core_39_l2_page_range_sends_selected_pages_only() -> None:
    from doc_core.pipeline import parse_document

    raw = _make_custom_pdf(pages=3, image_only=True)
    stub = _CountingStubL2()
    doc = parse_document(raw, "scan3p.pdf", page_range="1-2", l2_authorized=True, l2_adapter=stub)
    assert stub.received_pages == [1, 2]
    assert doc.l2_pages_processed == 2


def test_u_core_40_l2_low_confidence_summary() -> None:
    from doc_core.pipeline import parse_document

    raw = (GOLDEN_ROOT / "case_05_corrupt_and_scanned" / "Draft_BL_scanned_no_text.pdf").read_bytes()
    stub = _CountingStubL2(confidences=[0.95, 0.78, 0.52])
    doc = parse_document(raw, "scan.pdf", l2_authorized=True, l2_adapter=stub)
    assert [b.low_confidence for b in doc.text_blocks] == [False, True, True]
    assert doc.min_confidence == pytest.approx(0.52)
    assert doc.avg_confidence == pytest.approx(0.75)


# ─── U-CORE-44 ProcessPool Determinism ───


def test_u_core_44_process_pool_byte_determinism() -> None:
    paths = [
        str(p)
        for case in ("case_01_clean_tt", "case_02_math_and_weight_trap", "case_03_lc_entity_date_drift", "case_04_multipage_complex")
        for p in sorted((GOLDEN_ROOT / case).iterdir())
        if p.suffix in (".pdf", ".xlsx")
    ]
    assert len(paths) == 13
    rounds: list[dict[str, str]] = []
    with concurrent.futures.ProcessPoolExecutor(max_workers=4) as ex:
        for _ in range(3):
            res = list(ex.map(_parse_golden_worker, paths))
            rounds.append(dict(zip(paths, res)))
    assert rounds[0] == rounds[1] == rounds[2]


# ─── U-CORE-45..47 Round-1 Audit Hardening (Split Numeric Tokens, Safer Stitching, Excel Precision & Errors) ───


def test_u_core_45_pdf_split_numeric_token_reconstruction_and_union_bbox() -> None:
    from doc_core.ingestion_gate import inspect_file
    from doc_core.pdf_parser import parse_pdf

    # Golden case_02: "CBM: 6" + ".30" across cell border -> reconstructed "CBM: 6.30" + union bbox
    raw2 = (GOLDEN_ROOT / "case_02_math_and_weight_trap" / "CI_2026_002.pdf").read_bytes()
    doc2 = parse_pdf(raw2, inspect_file(raw2, "CI_2026_002.pdf"))
    tot2 = doc2.tables[1].rows[-1]
    assert "6.30" in tot2[2].raw_text
    assert tot2[3].raw_text == ""
    # Expanded bbox must cover the overflowing ".30" glyphs past original col-2 border (x=0.543)
    assert tot2[2].anchor.x1 > 0.56

    # Golden case_04: "CBM: 1" + "1.10" across cell border -> reconstructed "CBM: 11.10" + union bbox
    raw4 = (GOLDEN_ROOT / "case_04_multipage_complex" / "CI_2026_004_MultiPage.pdf").read_bytes()
    doc4 = parse_pdf(raw4, inspect_file(raw4, "CI_2026_004_MultiPage.pdf"))
    tot4 = doc4.tables[1].rows[-1]
    assert "11.10" in tot4[2].raw_text
    assert tot4[3].raw_text == ""
    assert tot4[2].anchor.page == 2 and tot4[2].anchor.x1 > 0.568


def test_u_core_46_pdf_multipage_table_stitching_safety() -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.platypus import PageBreak, SimpleDocTemplate, Table, TableStyle

    from doc_core.ingestion_gate import inspect_file
    from doc_core.pdf_parser import parse_pdf

    def _build_two_page_pdf(
        t1_rows: list[list[str]],
        t2_rows: list[list[str]],
        *,
        col_widths_1: list[float] | None = None,
        col_widths_2: list[float] | None = None,
        page2_landscape: bool = False,
    ) -> bytes:
        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=A4)
        cw1 = col_widths_1 or [60, 140, 100, 100]
        cw2 = col_widths_2 or cw1
        style = TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)])
        if page2_landscape:
            # Build two separate 1-page PDFs and combine so page 2 is landscape
            b1 = io.BytesIO()
            SimpleDocTemplate(b1, pagesize=A4).build([Table(t1_rows, colWidths=cw1, style=style)])
            b2 = io.BytesIO()
            SimpleDocTemplate(b2, pagesize=landscape(A4)).build([Table(t2_rows, colWidths=cw2, style=style)])
            w = PdfWriter()
            w.add_page(PdfReader(io.BytesIO(b1.getvalue())).pages[0])
            w.add_page(PdfReader(io.BytesIO(b2.getvalue())).pages[0])
            out = io.BytesIO()
            w.write(out)
            return out.getvalue()

        doc.build([Table(t1_rows, colWidths=cw1, style=style), PageBreak(), Table(t2_rows, colWidths=cw2, style=style)])
        return buf.getvalue()

    # 1. Two unrelated 4-column tables with different headers (items table followed by signature table) -> MUST NOT stitch
    unrelated_pdf = _build_two_page_pdf(
        [["Line", "Code", "Description", "Qty"], ["1", "A1", "Item One", "10"], ["2", "A2", "Item Two", "20"]],
        [["Prepared By", "Reviewed By", "Approved By", "Sign Date"], ["Alice", "Bob", "Carol", "2026-12-10"]],
    )
    d_unrel = parse_pdf(unrelated_pdf, inspect_file(unrelated_pdf, "unrelated.pdf"))
    assert len(d_unrel.tables) == 2

    # 2. Headerless continuation on page 2 with identical column geometry -> MUST stitch into 1 table
    cont_pdf = _build_two_page_pdf(
        [["Line", "Code", "Description", "Qty"], ["1", "A1", "Item One", "10"], ["2", "A2", "Item Two", "20"]],
        [["3", "A3", "Item Three", "30"], ["4", "A4", "Item Four", "40"]],
    )
    d_cont = parse_pdf(cont_pdf, inspect_file(cont_pdf, "cont.pdf"))
    assert len(d_cont.tables) == 1
    assert d_cont.tables[0].page_span == [1, 2]
    assert len(d_cont.tables[0].rows) == 4

    # 3. Portrait page 1 followed by Landscape page 2 with same column count -> MUST NOT stitch
    land_pdf = _build_two_page_pdf(
        [["Line", "Code", "Description", "Qty"], ["1", "A1", "Item One", "10"]],
        [["2", "A2", "Item Two", "20"], ["3", "A3", "Item Three", "30"]],
        page2_landscape=True,
    )
    d_land = parse_pdf(land_pdf, inspect_file(land_pdf, "land.pdf"))
    assert len(d_land.tables) == 2

    # 4. Page 1 ends with TOTAL footer -> Page 2 unrelated 4-col table MUST NOT stitch
    after_total_pdf = _build_two_page_pdf(
        [["Line", "Code", "Description", "Qty"], ["1", "A1", "Item One", "10"], ["TOTAL", "", "", "10"]],
        [["1", "B1", "Other Table", "5"], ["2", "B2", "Other Row", "8"]],
    )
    d_tot = parse_pdf(after_total_pdf, inspect_file(after_total_pdf, "after_total.pdf"))
    assert len(d_tot.tables) == 2

    # 5. P1-12: Headerless unrelated attendance table on page 2 MUST NOT merge into page-1 invoice table
    attendance_pdf = _build_two_page_pdf(
        [["Line", "Code", "Description", "Qty"], ["1", "A1", "Item One", "10"], ["2", "A2", "Item Two", "20"]],
        [["Alice", "2026-12-10", "Present", "8h"], ["Bob", "2026-12-10", "Absent", "0h"]],
    )
    d_att = parse_pdf(attendance_pdf, inspect_file(attendance_pdf, "attendance.pdf"))
    assert len(d_att.tables) == 2


def test_u_core_47_excel_precision_and_formula_error_cells() -> None:
    from decimal import Decimal

    from doc_core.excel_parser import parse_excel
    from doc_core.ingestion_gate import inspect_file

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Precision"
    ws["A1"] = 123456789012.34
    ws["B1"] = 0.1 + 0.2
    ws["C1"] = "#DIV/0!"
    ws["D1"] = "#REF!"
    ws["E1"] = "#VALUE!"
    ws["F1"] = "#N/A"
    ws["G1"] = "#NAME?"
    ws["H1"] = "#NUM!"
    buf = io.BytesIO()
    wb.save(buf)
    raw = buf.getvalue()

    doc = parse_excel(raw, inspect_file(raw, "precision.xlsx"))
    row = doc.tables[0].rows[0]
    # No arbitrary 12-significant-digit truncation
    assert row[0].raw_text == "123456789012.34"
    assert row[0].value == Decimal("123456789012.34")
    # IEEE-754 noise still cleaned
    assert row[1].raw_text == "0.3"
    # Formula error tokens explicitly flagged with value=None (NEVER converted to 0)
    expected_errs = ["#DIV/0!", "#REF!", "#VALUE!", "#N/A", "#NAME?", "#NUM!"]
    for idx, err_tok in enumerate(expected_errs, start=2):
        assert row[idx].cell_error == err_tok
        assert row[idx].value is None
    assert len(doc.metadata.get("cell_errors", [])) == 6


# ─── U-CORE-48..50 Image Gate, Real pypdfium2 Rendering, HTTP Vision & Hybrid L2 Adapters ───


def _make_png_decompression_bomb(width: int, height: int) -> bytes:
    """Create a tiny valid-header PNG whose IHDR declares huge dimensions (>40M pixels)."""
    import struct
    import zlib

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    idat = zlib.compress(b"\x00" * 16)
    return sig + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def test_u_core_48_image_ingestion_gate_magic_corrupt_and_bomb() -> None:
    from PIL import Image, ImageDraw

    from doc_core.ingestion_gate import inspect_file

    # 1. Valid JPG / JPEG / PNG / WebP -> SCANNED_PENDING + IMAGE_REQUIRES_L2_OCR
    img = Image.new("RGB", (320, 200), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 20, 300, 180], outline="black", width=3)
    draw.text((40, 80), "DOCUMENT PHOTO 12345", fill="black")

    for fname, fmt in (
        ("photo.jpg", "JPEG"),
        ("photo.jpeg", "JPEG"),
        ("photo.png", "PNG"),
        ("photo.webp", "WEBP"),
    ):
        buf = io.BytesIO()
        img.save(buf, format=fmt)
        rep = inspect_file(buf.getvalue(), fname)
        assert rep.gate_status == "SCANNED_PENDING", f"{fname}: {rep}"
        assert rep.gate_error_code == "IMAGE_REQUIRES_L2_OCR"
        assert rep.page_count == 1
        assert rep.extracted_text_chars == 0
        assert rep.requires_l2 is True

    # 2. Spoofed magic bytes -> BLOCKED + INVALID_MAGIC_OR_FORMAT
    png_buf = io.BytesIO()
    img.save(png_buf, format="PNG")
    png_bytes = png_buf.getvalue()

    for fname, bad_bytes in (
        ("fake.jpg", b"not a jpeg payload"),
        ("png_as_jpg.jpg", png_bytes),
        ("fake.png", b"\xff\xd8\xff\xe0not a png"),
        ("fake.webp", b"RIFF\x24\x00\x00\x00AVI fake"),
    ):
        rep = inspect_file(bad_bytes, fname)
        assert rep.gate_status == "BLOCKED"
        assert rep.gate_error_code == "INVALID_MAGIC_OR_FORMAT"

    # 3. Valid magic bytes but corrupt / truncated image stream -> BLOCKED + CORRUPT_IMAGE
    jpg_buf = io.BytesIO()
    img.save(jpg_buf, format="JPEG")
    trunc_jpg = jpg_buf.getvalue()[:45]

    for fname, corrupt_bytes in (
        ("corrupt.png", b"\x89PNG\r\n\x1a\n" + b"\x00\x01\x02corrupt-body"),
        ("trunc.jpg", trunc_jpg),
        ("corrupt.webp", b"RIFF\x10\x00\x00\x00WEBPVP8 corrupted"),
    ):
        rep = inspect_file(corrupt_bytes, fname)
        assert rep.gate_status == "BLOCKED"
        assert rep.gate_error_code == "CORRUPT_IMAGE"

    # 4. Decompression bomb (>40,000,000 pixels) -> BLOCKED + CORRUPT_IMAGE
    bomb_png = _make_png_decompression_bomb(8000, 8000)
    rep_bomb = inspect_file(bomb_png, "bomb.png")
    assert rep_bomb.gate_status == "BLOCKED"
    assert rep_bomb.gate_error_code == "CORRUPT_IMAGE"


def test_u_core_49_pypdfium2_real_render_nonwhite_and_image_exif() -> None:
    from PIL import Image, ImageDraw, ImageStat

    from doc_core.pipeline import parse_document, render_document_pages_to_png

    # 1. Real pypdfium2 render of Draft_BL_scanned_no_text.pdf MUST produce non-white pixels & variance > 0
    scanned_raw = (GOLDEN_ROOT / "case_05_corrupt_and_scanned" / "Draft_BL_scanned_no_text.pdf").read_bytes()
    pages = render_document_pages_to_png(scanned_raw, "Draft_BL_scanned_no_text.pdf")
    assert len(pages) == 1
    assert pages[0].page_number == 1 and pages[0].mime_type == "image/png"

    with Image.open(io.BytesIO(pages[0].image_bytes)) as rendered:
        assert rendered.mode == "RGB"
        assert max(rendered.size) <= 2200
        gray = rendered.convert("L")
        stat = ImageStat.Stat(gray)
        non_white_pixels = sum(1 for px in gray.tobytes() if px < 250)
        assert non_white_pixels > 500, f"Expected real rendered content, got only {non_white_pixels} non-white pixels"
        assert stat.var[0] > 0.0, "Rendered PNG must not be a flat blank placeholder"

    # 2. Multi-page PDF respects max_pages and page_range
    multi_raw = (GOLDEN_ROOT / "case_04_multipage_complex" / "CI_2026_004_MultiPage.pdf").read_bytes()
    p_cap = render_document_pages_to_png(multi_raw, "CI_2026_004_MultiPage.pdf", max_pages=1)
    assert [p.page_number for p in p_cap] == [1]
    p_sel = render_document_pages_to_png(multi_raw, "CI_2026_004_MultiPage.pdf", page_range="2-2", max_pages=6)
    assert [p.page_number for p in p_sel] == [2]

    # 3. Smartphone EXIF orientation=6 (90 deg CW) auto-transposed + oversized image scaled to <= 2200px
    raw_photo = Image.new("RGB", (3000, 1200), "white")
    draw = ImageDraw.Draw(raw_photo)
    draw.rectangle([100, 100, 2900, 1100], outline="black", width=10)
    exif = Image.Exif()
    exif[274] = 6  # Orientation: Rotate 90 CW -> raw (3000, 1200) becomes portrait (width < height)
    jpg_buf = io.BytesIO()
    raw_photo.save(jpg_buf, format="JPEG", exif=exif.tobytes())
    jpg_bytes = jpg_buf.getvalue()

    img_pages = render_document_pages_to_png(jpg_bytes, "mobile_upload.jpg")
    assert len(img_pages) == 1
    with Image.open(io.BytesIO(img_pages[0].image_bytes)) as norm_im:
        assert norm_im.mode == "RGB"
        assert norm_im.width < norm_im.height, f"EXIF orientation 6 must transpose to portrait, got {norm_im.size}"
        assert max(norm_im.size) <= 2200

    # 4. parse_document routes image uploads through L2 path cleanly
    stub = _CountingStubL2(confidences=[0.91])
    doc_img = parse_document(jpg_bytes, "mobile_upload.jpg", l2_authorized=True, l2_adapter=stub)
    assert stub.calls == 1 and doc_img.parse_tier == "L2" and doc_img.l2_pages_processed == 1


def test_u_core_50_http_vision_and_hybrid_l2_real_loopback() -> None:
    import http.server
    import threading
    import time

    from doc_core.l2_adapters import (
        HttpVisionL2Adapter,
        HybridL2Adapter,
        build_default_l2_adapter,
        l2_runtime_status,
    )
    from doc_core.l2_protocol import L2BlockDraft, L2ExtractionResponse, NullL2VisionAdapter
    from doc_core.models import PdfNormRect
    from doc_core.pipeline import parse_document

    captured: list[dict[str, Any]] = []
    mode_state = {"mode": "anthropic_thinking"}

    class _LoopbackVisionHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            body = json.loads(raw.decode("utf-8"))
            captured.append({"headers": {k.lower(): v for k, v in self.headers.items()}, "body": body})

            cur_mode = mode_state["mode"]
            if cur_mode == "timeout":
                time.sleep(0.5)
                return
            if cur_mode == "http503":
                self.send_response(503)
                self.end_headers()
                self.wfile.write(b"Service Unavailable")
                return
            if cur_mode == "openai_plain":
                resp = {
                    "choices": [
                        {
                            "message": {
                                "content": "LINE ONE HEADER\nLINE TWO BODY 123.45",
                            }
                        }
                    ]
                }
            else:
                # Anthropic thinking + text blocks (thinking MUST be ignored!)
                resp = {
                    "content": [
                        {
                            "type": "thinking",
                            "thinking": '{"lines": [{"text": "THINKING_SHOULD_BE_FILTERED", "x0": 0.1, "y0": 0.1, "x1": 0.5, "y1": 0.2}]}',
                        },
                        {
                            "type": "text",
                            "text": (
                                "```json\n"
                                + json.dumps(
                                    {
                                        "lines": [
                                            {
                                                "text": "DOCUMENT ID: DOC-2026-9901  REF-A: ALPHA  REF-B: BETA",
                                                "x0": 0.08,
                                                "y0": 0.10,
                                                "x1": 0.85,
                                                "y1": 0.14,
                                            },
                                            {
                                                "text": "SUMMARY: 88 UNITS  VAL1: 1240.00  VAL2: 1120.00",
                                                "x0": 0.08,
                                                "y0": 0.16,
                                                "x1": 0.85,
                                                "y1": 0.20,
                                            },
                                        ]
                                    }
                                )
                                + "\n```"
                            ),
                        },
                    ]
                }

            payload = json.dumps(resp).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _LoopbackVisionHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        endpoint = f"http://127.0.0.1:{port}/v1/messages"
        scanned_raw = (GOLDEN_ROOT / "case_05_corrupt_and_scanned" / "Draft_BL_scanned_no_text.pdf").read_bytes()

        # 1. Anthropic protocol: sends base64 PNG, filters out thinking block, extracts real text blocks
        anth_adapter = HttpVisionL2Adapter(
            api_key="test-key-local",
            endpoint=endpoint,
            model="MiniMax-M3.1-Flash",
            protocol="anthropic",
            timeout_seconds=5.0,
        )
        assert anth_adapter.is_configured is True
        doc = parse_document(scanned_raw, "Draft_BL_scanned_no_text.pdf", l2_authorized=True, l2_adapter=anth_adapter)
        assert doc.parse_tier == "L2" and doc.status == "ok"
        assert "THINKING_SHOULD_BE_FILTERED" not in doc.full_text
        assert "DOC-2026-9901" in doc.full_text and "1240.00" in doc.full_text
        assert len(doc.text_blocks) == 2
        assert captured[-1]["headers"]["x-api-key"] == "test-key-local"
        assert captured[-1]["headers"]["anthropic-version"] == "2023-06-01"
        req_content = captured[-1]["body"]["messages"][0]["content"]
        assert req_content[0]["type"] == "image"
        assert req_content[0]["source"]["media_type"] in ("image/jpeg", "image/png")
        assert len(req_content[0]["source"]["data"]) > 100

        # 2. OpenAI protocol + plain-text non-JSON fallback
        mode_state["mode"] = "openai_plain"
        oai_adapter = HttpVisionL2Adapter(
            api_key="oai-key",
            endpoint=endpoint,
            model="gpt-vision-local",
            protocol="openai",
            timeout_seconds=5.0,
        )
        doc_oai = parse_document(scanned_raw, "Draft_BL_scanned_no_text.pdf", l2_authorized=True, l2_adapter=oai_adapter)
        assert doc_oai.parse_tier == "L2" and len(doc_oai.text_blocks) == 2
        assert captured[-1]["headers"]["authorization"] == "Bearer oai-key"
        assert captured[-1]["body"]["messages"][0]["content"][0]["type"] == "image_url"
        assert all(0.0 <= b.anchor.x0 < b.anchor.x1 <= 1.0 and 0.0 <= b.anchor.y0 < b.anchor.y1 <= 1.0 for b in doc_oai.text_blocks)

        # 3. Timeout propagation -> parse_document marks L2_TIMEOUT
        mode_state["mode"] = "timeout"
        slow_adapter = HttpVisionL2Adapter(
            api_key="test-key-local",
            endpoint=endpoint,
            protocol="anthropic",
            timeout_seconds=0.1,
        )
        doc_to = parse_document(scanned_raw, "Draft_BL_scanned_no_text.pdf", l2_authorized=True, l2_adapter=slow_adapter)
        assert doc_to.status == "l2_failed" and doc_to.error_code == "L2_TIMEOUT"

        # 4. HybridL2Adapter: graceful degradation to local word boxes when cloud fails (HTTP 503), and fusion when both succeed
        class _LocalWordProvider:
            is_configured = True

            def extract_pages(self, pages: list[Any]) -> L2ExtractionResponse:
                return L2ExtractionResponse(
                    blocks=[
                        L2BlockDraft(
                            text="LOCAL-WORD-1",
                            anchor=PdfNormRect(page=pages[0].page_number, x0=0.10, y0=0.10, x1=0.25, y1=0.13),
                            confidence=0.94,
                        )
                    ]
                )

        mode_state["mode"] = "http503"
        hybrid_failover = HybridL2Adapter(vision_adapter=anth_adapter, local_adapter=_LocalWordProvider())  # type: ignore[arg-type]
        assert hybrid_failover.is_configured is True and hybrid_failover.engine_label == "hybrid"
        doc_deg = parse_document(scanned_raw, "Draft_BL_scanned_no_text.pdf", l2_authorized=True, l2_adapter=hybrid_failover)
        assert doc_deg.parse_tier == "L2" and doc_deg.status == "ok"
        assert [b.text for b in doc_deg.text_blocks] == ["LOCAL-WORD-1"]

        mode_state["mode"] = "anthropic_thinking"
        doc_fused = parse_document(scanned_raw, "Draft_BL_scanned_no_text.pdf", l2_authorized=True, l2_adapter=hybrid_failover)
        assert doc_fused.parse_tier == "L2" and len(doc_fused.text_blocks) == 3
        assert doc_fused.text_blocks[0].text == "LOCAL-WORD-1"
        assert "DOC-2026-9901" in doc_fused.full_text

        # 5. Factory & runtime status contracts
        st_none = l2_runtime_status(api_key="", endpoint="", enable_local_tesseract=False)
        assert st_none == {
            "available": False,
            "engine": "none",
            "local_tesseract": False,
            "cloud_vision": False,
            "model": "",
        }
        assert isinstance(build_default_l2_adapter(api_key="", endpoint="", enable_local_tesseract=False), NullL2VisionAdapter)

        st_cloud = l2_runtime_status(api_key="k", endpoint=endpoint, model="MiniMax-M3.1-Flash", enable_local_tesseract=False)
        assert st_cloud == {
            "available": True,
            "engine": "cloud_vision",
            "local_tesseract": False,
            "cloud_vision": True,
            "model": "MiniMax-M3.1-Flash",
        }
        built_cloud = build_default_l2_adapter(api_key="k", endpoint=endpoint, enable_local_tesseract=False)
        assert isinstance(built_cloud, HttpVisionL2Adapter)

        # 6. Tesseract TSV parser normalization, clamping, and negative-conf filtering
        from doc_core.l2_adapters import _parse_tesseract_tsv

        sample_tsv = (
            "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
            "4\t1\t1\t1\t1\t0\t100\t200\t400\t40\t-1\t\n"
            "5\t1\t1\t1\t1\t1\t100\t200\t200\t40\t92.5\tSCAN-01\n"
            "5\t1\t1\t1\t1\t2\t995\t1995\t30\t20\t80\tEDGE\n"
            "5\t1\t1\t1\t1\t3\t100\t200\t50\t20\t-1\tSKIPPED\n"
        )
        tsv_blocks = _parse_tesseract_tsv(sample_tsv, page_number=1, img_w=1000, img_h=2000)
        assert [b.text for b in tsv_blocks] == ["SCAN-01", "EDGE"]
        assert tsv_blocks[0].confidence == pytest.approx(0.925)
        assert tsv_blocks[0].anchor.x0 == pytest.approx(0.1) and tsv_blocks[0].anchor.x1 == pytest.approx(0.3)
        assert tsv_blocks[1].anchor.x0 < tsv_blocks[1].anchor.x1 <= 1.0
        assert tsv_blocks[1].anchor.y0 < tsv_blocks[1].anchor.y1 <= 1.0
    finally:
        server.shutdown()
        server.server_close()
