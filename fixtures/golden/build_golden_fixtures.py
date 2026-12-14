"""Generate deterministic, realistic export trade document fixtures for TradeDocGuard.

Produces 5 golden shipment cases under fixtures/golden/:
  1. case_01_clean_tt              - Clean T/T shipment (CI.pdf + PL.xlsx + Draft_BL.pdf) -> 0 errors
  2. case_02_math_and_weight_trap  - Arithmetic total error + NW>GW physics inversion + Carton cross-doc mismatch
  3. case_03_lc_entity_date_drift  - Consignee suffix drift (Pvt Ltd vs Private Limited) + Incoterms mismatch + Date inequality breach
  4. case_04_multipage_complex     - 3-page 35-SKU multi-page Commercial Invoice & Packing List table stitching stress test
  5. case_05_corrupt_and_scanned   - Encrypted PDF + truncated corrupt PDF + image-only (no text layer) scanned Draft B/L

Run via:
  uv run --with reportlab --with openpyxl --with pypdf --with pdfplumber --with pillow python fixtures/golden/build_golden_fixtures.py
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import openpyxl
import pdfplumber
from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

ROOT = Path(__file__).resolve().parent


def _base_styles() -> dict[str, ParagraphStyle]:
    styles = getSampleStyleSheet()
    return {
        "title": ParagraphStyle("TDGTitle", parent=styles["Heading1"], fontSize=15, spaceAfter=6),
        "sub": ParagraphStyle("TDGSub", parent=styles["Normal"], fontSize=9, leading=12),
        "cell": ParagraphStyle("TDGCell", parent=styles["Normal"], fontSize=8, leading=10),
    }


def _render_ci_pdf(
    out_path: Path,
    *,
    invoice_no: str,
    invoice_date: str,
    shipper: str,
    consignee: str,
    notify_party: str,
    pol: str,
    pod: str,
    incoterms: str,
    currency: str,
    lc_no: str | None,
    marks: str,
    rows: list[dict[str, Any]],
    stated_grand_total: float,
    stated_total_cartons: int,
    stated_total_gw: float,
    stated_total_nw: float,
    stated_total_cbm: float,
) -> None:
    st = _base_styles()
    doc = SimpleDocTemplate(str(out_path), pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm)
    story: list[Any] = [
        Paragraph("COMMERCIAL INVOICE", st["title"]),
        Paragraph(f"<b>Invoice No:</b> {invoice_no} &nbsp;&nbsp; <b>Invoice Date:</b> {invoice_date}" + (f" &nbsp;&nbsp; <b>L/C No:</b> {lc_no}" if lc_no else ""), st["sub"]),
        Spacer(1, 3 * mm),
    ]
    meta_table = Table(
        [
            ["Shipper / Exporter", shipper],
            ["Consignee", consignee],
            ["Notify Party", notify_party],
            ["Port of Loading (POL)", pol],
            ["Port of Discharge (POD)", pod],
            ["Trade Terms (Incoterms)", incoterms],
            ["Currency", currency],
            ["Shipping Marks", marks],
        ],
        colWidths=[48 * mm, 134 * mm],
    )
    meta_table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F1F5F9")),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    story.extend([meta_table, Spacer(1, 4 * mm)])

    table_data = [["Line", "HS Code", "Description of Goods", "Qty (PCS)", "Unit Price", "Amount (" + currency + ")", "Cartons"]]
    for idx, r in enumerate(rows, start=1):
        table_data.append(
            [
                str(idx),
                r["hs_code"],
                r["description"],
                f"{r['qty']:,}",
                f"{r['unit_price']:,.2f}",
                f"{r['line_total']:,.2f}",
                str(r["cartons"]),
            ]
        )
    table_data.append(["TOTAL", "", f"Total GW: {stated_total_gw:,.2f} kg | NW: {stated_total_nw:,.2f} kg | CBM: {stated_total_cbm:,.2f}", "", "", f"{stated_grand_total:,.2f}", str(stated_total_cartons)])

    items_table = Table(table_data, colWidths=[12 * mm, 24 * mm, 64 * mm, 20 * mm, 20 * mm, 26 * mm, 16 * mm], repeatRows=1)
    items_table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#94A3B8")),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F8FAFC")),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("ALIGN", (3, 1), (-1, -1), "RIGHT"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    story.append(items_table)
    doc.build(story)


def _render_pl_xlsx(
    out_path: Path,
    *,
    invoice_no: str,
    packing_date: str,
    shipper: str,
    consignee: str,
    pol: str,
    pod: str,
    marks: str,
    rows: list[dict[str, Any]],
    stated_total_cartons: int,
    stated_total_gw: float,
    stated_total_nw: float,
    stated_total_cbm: float,
) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Packing List"
    ws.append(["PACKING LIST"])
    ws.append(["Invoice No", invoice_no, "Packing Date", packing_date])
    ws.append(["Shipper", shipper])
    ws.append(["Consignee", consignee])
    ws.append(["Port of Loading", pol, "Port of Discharge", pod])
    ws.append(["Shipping Marks", marks])
    ws.append([])
    ws.append(["Line", "HS Code", "Description", "Qty (PCS)", "Cartons", "Net Weight (kg)", "Gross Weight (kg)", "Volume (CBM)"])
    for idx, r in enumerate(rows, start=1):
        ws.append([idx, r["hs_code"], r["description"], r["qty"], r["cartons"], r["nw"], r["gw"], r["cbm"]])
    ws.append(["TOTAL", "", "", sum(r["qty"] for r in rows), stated_total_cartons, stated_total_nw, stated_total_gw, stated_total_cbm])
    wb.save(out_path)


def _render_bl_pdf(
    out_path: Path,
    *,
    bl_no: str,
    shipper: str,
    consignee: str,
    notify_party: str,
    pol: str,
    pod: str,
    vessel: str,
    on_board_date: str,
    issue_date: str,
    freight_terms: str,
    incoterms: str,
    marks: str,
    goods_summary: str,
    total_cartons: int,
    total_gw: float,
    total_nw: float,
    total_cbm: float,
    lc_no: str | None = None,
) -> None:
    st = _base_styles()
    doc = SimpleDocTemplate(str(out_path), pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm)
    story: list[Any] = [
        Paragraph("DRAFT BILL OF LADING (NON-NEGOTIABLE)", st["title"]),
        Paragraph(f"<b>B/L No:</b> {bl_no} &nbsp;&nbsp; <b>Shipped On Board Date:</b> {on_board_date} &nbsp;&nbsp; <b>Issue Date:</b> {issue_date}", st["sub"]),
        Spacer(1, 3 * mm),
    ]
    rows = [
        ["Shipper", shipper],
        ["Consignee", consignee],
        ["Notify Party", notify_party],
        ["Vessel / Voyage", vessel],
        ["Port of Loading (POL)", pol],
        ["Port of Discharge (POD)", pod],
        ["Freight Terms / Incoterms", f"{freight_terms} / {incoterms}"],
        ["L/C Reference", lc_no or "N/A"],
        ["Shipping Marks", marks],
        ["Description of Goods", goods_summary],
        ["Total Packages", f"{total_cartons} CARTONS"],
        ["Total Gross Weight", f"{total_gw:,.2f} KG"],
        ["Total Net Weight", f"{total_nw:,.2f} KG"],
        ["Total Measurement", f"{total_cbm:,.2f} CBM"],
    ]
    tbl = Table(rows, colWidths=[50 * mm, 132 * mm])
    tbl.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#94A3B8")),
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F1F5F9")),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(tbl)
    doc.build(story)


def _render_lc_pdf(
    out_path: Path,
    *,
    lc_no: str,
    applicant: str,
    beneficiary: str,
    pol: str,
    pod: str,
    incoterms: str,
    currency: str,
    max_amount: float,
    latest_shipment_date: str,
    expiry_date: str,
    presentation_days: int,
) -> None:
    st = _base_styles()
    doc = SimpleDocTemplate(str(out_path), pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm)
    rows = [
        ["20 Documentary Credit Number", lc_no],
        ["31D Date and Place of Expiry", expiry_date],
        ["50 Applicant (Consignee)", applicant],
        ["59 Beneficiary (Shipper)", beneficiary],
        ["32B Currency Code, Amount", f"{currency} {max_amount:,.2f}"],
        ["44E Port of Loading", pol],
        ["44F Port of Discharge", pod],
        ["44C Latest Date of Shipment", latest_shipment_date],
        ["45A Trade Terms", incoterms],
        ["48 Period for Presentation", f"{presentation_days} DAYS AFTER SHIPMENT DATE"],
    ]
    tbl = Table(rows, colWidths=[62 * mm, 120 * mm])
    tbl.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#94A3B8")),
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#FEF3C7")),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    doc.build([Paragraph("MT700 LETTER OF CREDIT SUMMARY", st["title"]), Spacer(1, 3 * mm), tbl])


def build_all() -> dict[str, Any]:
    manifest: dict[str, Any] = {"version": "1.0.0", "cases": []}

    # Case 01: Clean T/T shipment (0 errors)
    c1 = ROOT / "case_01_clean_tt"
    c1.mkdir(parents=True, exist_ok=True)
    rows1 = [
        {"hs_code": "8504.40.99", "description": "Industrial DC Power Supply 24V 10A", "qty": 500, "unit_price": 22.50, "line_total": 11250.00, "cartons": 50, "nw": 420.0, "gw": 465.0, "cbm": 3.40},
        {"hs_code": "8544.42.21", "description": "Shielded Control Harness 3m", "qty": 1000, "unit_price": 4.20, "line_total": 4200.00, "cartons": 25, "nw": 180.0, "gw": 205.0, "cbm": 1.60},
    ]
    _render_ci_pdf(
        c1 / "CI_2026_001.pdf",
        invoice_no="INV-2026-001",
        invoice_date="2026-12-08",
        shipper="SHENZHEN NOVA ELECTRO-TECH CO., LTD., 88 KEXING RD, NANSHAN, SHENZHEN, CHINA",
        consignee="HARBORLINE AUTOMATION GMBH, HAFENSTRASSE 42, 20457 HAMBURG, GERMANY",
        notify_party="HARBORLINE AUTOMATION GMBH, HAFENSTRASSE 42, 20457 HAMBURG, GERMANY",
        pol="SHENZHEN, CHINA",
        pod="HAMBURG, GERMANY",
        incoterms="FOB SHENZHEN",
        currency="USD",
        lc_no=None,
        marks="HL-DE-2026 / C/NO. 1-75",
        rows=rows1,
        stated_grand_total=15450.00,
        stated_total_cartons=75,
        stated_total_gw=670.00,
        stated_total_nw=600.00,
        stated_total_cbm=5.00,
    )
    _render_pl_xlsx(
        c1 / "PL_2026_001.xlsx",
        invoice_no="INV-2026-001",
        packing_date="2026-12-08",
        shipper="SHENZHEN NOVA ELECTRO-TECH CO., LTD., 88 KEXING RD, NANSHAN, SHENZHEN, CHINA",
        consignee="HARBORLINE AUTOMATION GMBH, HAFENSTRASSE 42, 20457 HAMBURG, GERMANY",
        pol="SHENZHEN, CHINA",
        pod="HAMBURG, GERMANY",
        marks="HL-DE-2026 / C/NO. 1-75",
        rows=rows1,
        stated_total_cartons=75,
        stated_total_gw=670.00,
        stated_total_nw=600.00,
        stated_total_cbm=5.00,
    )
    _render_bl_pdf(
        c1 / "Draft_BL_2026_001.pdf",
        bl_no="COSU6391820410",
        shipper="SHENZHEN NOVA ELECTRO-TECH CO., LTD., 88 KEXING RD, NANSHAN, SHENZHEN, CHINA",
        consignee="HARBORLINE AUTOMATION GMBH, HAFENSTRASSE 42, 20457 HAMBURG, GERMANY",
        notify_party="HARBORLINE AUTOMATION GMBH, HAFENSTRASSE 42, 20457 HAMBURG, GERMANY",
        pol="SHENZHEN, CHINA",
        pod="HAMBURG, GERMANY",
        vessel="COSCO SHIPPING UNIVERSE / 041W",
        on_board_date="2026-12-10",
        issue_date="2026-12-10",
        freight_terms="FREIGHT COLLECT",
        incoterms="FOB SHENZHEN",
        marks="HL-DE-2026 / C/NO. 1-75",
        goods_summary="INDUSTRIAL DC POWER SUPPLY & SHIELDED CONTROL HARNESS",
        total_cartons=75,
        total_gw=670.00,
        total_nw=600.00,
        total_cbm=5.00,
    )
    manifest["cases"].append(
        {
            "id": "case_01_clean_tt",
            "description": "100% consistent T/T shipment (CI PDF + PL XLSX + Draft B/L PDF)",
            "files": ["CI_2026_001.pdf", "PL_2026_001.xlsx", "Draft_BL_2026_001.pdf"],
            "expected_status": "PASS",
            "expected_error_count": 0,
            "expected_rule_hits": [],
        }
    )

    # Case 02: Math error + NW > GW inversion + Carton cross-doc mismatch
    c2 = ROOT / "case_02_math_and_weight_trap"
    c2.mkdir(parents=True, exist_ok=True)
    rows2_ci = [
        # Intentional trap: 1250 * 14.80 = 18500.00, deliberately stated as 18550.00
        {"hs_code": "7318.15.90", "description": "Stainless Hex Flange Bolt M8x30", "qty": 1250, "unit_price": 14.80, "line_total": 18550.00, "cartons": 80, "nw": 960.0, "gw": 1020.0, "cbm": 4.20},
        {"hs_code": "7318.16.00", "description": "Stainless Lock Nut M8", "qty": 800, "unit_price": 6.50, "line_total": 5200.00, "cartons": 40, "nw": 420.5, "gw": 410.0, "cbm": 2.10},
    ]
    _render_ci_pdf(
        c2 / "CI_2026_002.pdf",
        invoice_no="INV-2026-002",
        invoice_date="2026-12-09",
        shipper="NINGBO PRECISION FASTENERS CO., LTD., BEILUN PORT ZONE, NINGBO, CHINA",
        consignee="PACIFIC BUILD SUPPLY LLC, 1900 HARBOR BLVD, LONG BEACH, CA 90802, USA",
        notify_party="PACIFIC BUILD SUPPLY LLC, 1900 HARBOR BLVD, LONG BEACH, CA 90802, USA",
        pol="NINGBO, CHINA",
        pod="LONG BEACH, USA",
        incoterms="CIF LONG BEACH",
        currency="USD",
        lc_no=None,
        marks="PBS-US-88 / C/NO. 1-120",
        rows=rows2_ci,
        stated_grand_total=23750.00,
        stated_total_cartons=120,
        stated_total_gw=1430.00,
        stated_total_nw=1380.50,
        stated_total_cbm=6.30,
    )
    # PL has deliberate NW > GW on line 2 (420.5 > 410.0) and total cartons 122 vs CI/BL 120
    rows2_pl = [
        {"hs_code": "7318.15.90", "description": "Stainless Hex Flange Bolt M8x30", "qty": 1250, "cartons": 82, "nw": 960.0, "gw": 1020.0, "cbm": 4.20},
        {"hs_code": "7318.16.00", "description": "Stainless Lock Nut M8", "qty": 800, "cartons": 40, "nw": 420.5, "gw": 410.0, "cbm": 2.10},
    ]
    _render_pl_xlsx(
        c2 / "PL_2026_002.xlsx",
        invoice_no="INV-2026-002",
        packing_date="2026-12-09",
        shipper="NINGBO PRECISION FASTENERS CO., LTD., BEILUN PORT ZONE, NINGBO, CHINA",
        consignee="PACIFIC BUILD SUPPLY LLC, 1900 HARBOR BLVD, LONG BEACH, CA 90802, USA",
        pol="NINGBO, CHINA",
        pod="LONG BEACH, USA",
        marks="PBS-US-88 / C/NO. 1-122",
        rows=rows2_pl,
        stated_total_cartons=122,
        stated_total_gw=1430.00,
        stated_total_nw=1380.50,
        stated_total_cbm=6.30,
    )
    _render_bl_pdf(
        c2 / "Draft_BL_2026_002.pdf",
        bl_no="MAEU269918442",
        shipper="NINGBO PRECISION FASTENERS CO., LTD., BEILUN PORT ZONE, NINGBO, CHINA",
        consignee="PACIFIC BUILD SUPPLY LLC, 1900 HARBOR BLVD, LONG BEACH, CA 90802, USA",
        notify_party="PACIFIC BUILD SUPPLY LLC, 1900 HARBOR BLVD, LONG BEACH, CA 90802, USA",
        pol="NINGBO, CHINA",
        pod="LONG BEACH, USA",
        vessel="MAERSK EINDHOVEN / 648E",
        on_board_date="2026-12-11",
        issue_date="2026-12-11",
        freight_terms="FREIGHT PREPAID",
        incoterms="CIF LONG BEACH",
        marks="PBS-US-88 / C/NO. 1-120",
        goods_summary="STAINLESS FASTENERS AND LOCK NUTS",
        total_cartons=120,
        total_gw=1430.00,
        total_nw=1380.50,
        total_cbm=6.30,
    )
    manifest["cases"].append(
        {
            "id": "case_02_math_and_weight_trap",
            "description": "Line arithmetic error ($50 over), NW>GW physics inversion (420.5>410.0), and CI/PL/BL carton mismatch (120 vs 122)",
            "files": ["CI_2026_002.pdf", "PL_2026_002.xlsx", "Draft_BL_2026_002.pdf"],
            "expected_status": "FAIL",
            "expected_rule_hits": [
                "R01_LINE_ARITHMETIC",
                "R09_NET_WEIGHT_EXCEEDS_GROSS",
                "R14_CROSS_DOC_CARTONS_MISMATCH",
            ],
        }
    )

    # Case 03: L/C strict entity drift + Incoterms conflict + Date inequality violations
    c3 = ROOT / "case_03_lc_entity_date_drift"
    c3.mkdir(parents=True, exist_ok=True)
    rows3 = [
        {"hs_code": "8414.59.90", "description": "Brushless Axial Cooling Fan 120mm", "qty": 2000, "unit_price": 12.00, "line_total": 24000.00, "cartons": 100, "nw": 780.0, "gw": 850.0, "cbm": 7.50},
    ]
    _render_ci_pdf(
        c3 / "CI_2026_003.pdf",
        invoice_no="INV-2026-003",
        invoice_date="2026-12-18",  # Trap: later than On-Board Date 2026-12-15
        shipper="SUZHOU AEROFLOW MACHINERY CO., LTD., SIP INDUSTRIAL PARK, SUZHOU, CHINA",
        consignee="APEX GLOBAL TRADING PVT LTD, 14 RAFFLES QUAY, SINGAPORE 048583",
        notify_party="APEX GLOBAL TRADING PVT LTD, 14 RAFFLES QUAY, SINGAPORE 048583",
        pol="SHANGHAI, CHINA",
        pod="SINGAPORE",
        incoterms="FOB SHANGHAI",  # Trap: differs from B/L & L/C CIF SINGAPORE
        currency="USD",
        lc_no="LC-SG-2026-7789",
        marks="APEX-SG-03 / 1-100",
        rows=rows3,
        stated_grand_total=24000.00,
        stated_total_cartons=100,
        stated_total_gw=850.00,
        stated_total_nw=780.00,
        stated_total_cbm=7.50,
    )
    _render_pl_xlsx(
        c3 / "PL_2026_003.xlsx",
        invoice_no="INV-2026-003",
        packing_date="2026-12-12",
        shipper="SUZHOU AEROFLOW MACHINERY CO., LTD., SIP INDUSTRIAL PARK, SUZHOU, CHINA",
        consignee="APEX GLOBAL TRADING PVT LTD, 14 RAFFLES QUAY, SINGAPORE 048583",
        pol="SHANGHAI, CHINA",
        pod="SINGAPORE",
        marks="APEX-SG-03 / 1-100",
        rows=rows3,
        stated_total_cartons=100,
        stated_total_gw=850.00,
        stated_total_nw=780.00,
        stated_total_cbm=7.50,
    )
    _render_bl_pdf(
        c3 / "Draft_BL_2026_003.pdf",
        bl_no="OOLU4110928371",
        shipper="SUZHOU AEROFLOW MACHINERY CO., LTD., SIP INDUSTRIAL PARK, SUZHOU, CHINA",
        consignee="APEX GLOBAL TRADING PRIVATE LIMITED, 14 RAFFLES QUAY, SINGAPORE 048583",  # Trap: Pvt Ltd vs Private Limited
        notify_party="APEX GLOBAL TRADING PRIVATE LIMITED, 14 RAFFLES QUAY, SINGAPORE 048583",
        pol="SHANGHAI, CHINA",
        pod="SINGAPORE",
        vessel="OOCL SINGAPORE / 109S",
        on_board_date="2026-12-15",  # Trap: exceeds L/C latest shipment date 2026-12-10
        issue_date="2026-12-15",
        freight_terms="FREIGHT PREPAID",
        incoterms="CIF SINGAPORE",
        marks="APEX-SG-03 / 1-100",
        goods_summary="BRUSHLESS AXIAL COOLING FAN 120MM",
        total_cartons=100,
        total_gw=850.00,
        total_nw=780.00,
        total_cbm=7.50,
        lc_no="LC-SG-2026-7789",
    )
    _render_lc_pdf(
        c3 / "LC_MT700_2026_003.pdf",
        lc_no="LC-SG-2026-7789",
        applicant="APEX GLOBAL TRADING PVT LTD, 14 RAFFLES QUAY, SINGAPORE 048583",
        beneficiary="SUZHOU AEROFLOW MACHINERY CO., LTD., SIP INDUSTRIAL PARK, SUZHOU, CHINA",
        pol="SHANGHAI, CHINA",
        pod="SINGAPORE",
        incoterms="CIF SINGAPORE",
        currency="USD",
        max_amount=24000.00,
        latest_shipment_date="2026-12-10",
        expiry_date="2026-12-28",
        presentation_days=21,
    )
    manifest["cases"].append(
        {
            "id": "case_03_lc_entity_date_drift",
            "description": "Strict L/C entity suffix drift (Pvt Ltd vs Private Limited), Incoterms conflict (FOB vs CIF), Invoice Date > On-Board Date, and On-Board Date > L/C Latest Shipment Date",
            "files": ["CI_2026_003.pdf", "PL_2026_003.xlsx", "Draft_BL_2026_003.pdf", "LC_MT700_2026_003.pdf"],
            "expected_status": "FAIL",
            "expected_rule_hits": [
                "R20_INCOTERMS_MISMATCH",
                "R24_CONSIGNEE_STRICT_DIFF",
                "R27_INVOICE_AFTER_SHIPMENT",
                "R28_SHIPMENT_AFTER_LC_LATEST",
            ],
        }
    )

    # Case 04: 35-SKU multi-page PDF stress test (cross-page table stitching + 1 subtle error on page 2)
    c4 = ROOT / "case_04_multipage_complex"
    c4.mkdir(parents=True, exist_ok=True)
    rows4 = []
    for i in range(1, 36):
        qty = 100 + i * 10
        unit_price = round(5.5 + (i % 7) * 1.25, 2)
        line_total = round(qty * unit_price, 2)
        if i == 22:
            # Subtle 10-cent discrepancy buried on page 2
            line_total = round(line_total + 0.10, 2)
        rows4.append(
            {
                "hs_code": f"3926.90.{10 + (i % 80):02d}",
                "description": f"Precision Molded Housing Component SKU-{i:03d}",
                "qty": qty,
                "unit_price": unit_price,
                "line_total": line_total,
                "cartons": 4 + (i % 5),
                "nw": round(18.0 + i * 0.6, 2),
                "gw": round(21.5 + i * 0.6, 2),
                "cbm": round(0.24 + (i % 4) * 0.05, 2),
            }
        )
    tot_amt4 = round(sum(r["line_total"] for r in rows4), 2)
    tot_ctn4 = sum(r["cartons"] for r in rows4)
    tot_gw4 = round(sum(r["gw"] for r in rows4), 2)
    tot_nw4 = round(sum(r["nw"] for r in rows4), 2)
    tot_cbm4 = round(sum(r["cbm"] for r in rows4), 2)
    _render_ci_pdf(
        c4 / "CI_2026_004_MultiPage.pdf",
        invoice_no="INV-2026-004",
        invoice_date="2026-12-05",
        shipper="DONGGUAN FORMWORK PLASTICS CO., LTD., CHANGAN TOWN, DONGGUAN, CHINA",
        consignee="NORDIC MEDTECH AB, BIRGER JARLSGATAN 18, 11434 STOCKHOLM, SWEDEN",
        notify_party="NORDIC MEDTECH AB, BIRGER JARLSGATAN 18, 11434 STOCKHOLM, SWEDEN",
        pol="SHENZHEN, CHINA",
        pod="GOTHENBURG, SWEDEN",
        incoterms="FOB SHENZHEN",
        currency="USD",
        lc_no=None,
        marks="NMT-SE-04 / C/NO. 1-" + str(tot_ctn4),
        rows=rows4,
        stated_grand_total=tot_amt4,
        stated_total_cartons=tot_ctn4,
        stated_total_gw=tot_gw4,
        stated_total_nw=tot_nw4,
        stated_total_cbm=tot_cbm4,
    )
    _render_pl_xlsx(
        c4 / "PL_2026_004_MultiPage.xlsx",
        invoice_no="INV-2026-004",
        packing_date="2026-12-05",
        shipper="DONGGUAN FORMWORK PLASTICS CO., LTD., CHANGAN TOWN, DONGGUAN, CHINA",
        consignee="NORDIC MEDTECH AB, BIRGER JARLSGATAN 18, 11434 STOCKHOLM, SWEDEN",
        pol="SHENZHEN, CHINA",
        pod="GOTHENBURG, SWEDEN",
        marks="NMT-SE-04 / C/NO. 1-" + str(tot_ctn4),
        rows=rows4,
        stated_total_cartons=tot_ctn4,
        stated_total_gw=tot_gw4,
        stated_total_nw=tot_nw4,
        stated_total_cbm=tot_cbm4,
    )
    _render_bl_pdf(
        c4 / "Draft_BL_2026_004.pdf",
        bl_no="HLCUSHA261209881",
        shipper="DONGGUAN FORMWORK PLASTICS CO., LTD., CHANGAN TOWN, DONGGUAN, CHINA",
        consignee="NORDIC MEDTECH AB, BIRGER JARLSGATAN 18, 11434 STOCKHOLM, SWEDEN",
        notify_party="NORDIC MEDTECH AB, BIRGER JARLSGATAN 18, 11434 STOCKHOLM, SWEDEN",
        pol="SHENZHEN, CHINA",
        pod="GOTHENBURG, SWEDEN",
        vessel="HAPAG-LLOYD BERLIN EXPRESS / 22W",
        on_board_date="2026-12-07",
        issue_date="2026-12-07",
        freight_terms="FREIGHT COLLECT",
        incoterms="FOB SHENZHEN",
        marks="NMT-SE-04 / C/NO. 1-" + str(tot_ctn4),
        goods_summary="PRECISION MOLDED HOUSING COMPONENTS (35 SKUS)",
        total_cartons=tot_ctn4,
        total_gw=tot_gw4,
        total_nw=tot_nw4,
        total_cbm=tot_cbm4,
    )
    manifest["cases"].append(
        {
            "id": "case_04_multipage_complex",
            "description": "35-SKU multi-page CI PDF + XLSX PL + Draft B/L with subtle $0.10 arithmetic trap on line 22 (page 2)",
            "files": ["CI_2026_004_MultiPage.pdf", "PL_2026_004_MultiPage.xlsx", "Draft_BL_2026_004.pdf"],
            "expected_status": "FAIL",
            "expected_rule_hits": ["R01_LINE_ARITHMETIC"],
            "notes": "Line 22 on page 2 has +0.10 rounding/typo drift.",
        }
    )

    # Case 05: Encrypted PDF + Corrupt PDF + Scanned image-only PDF (L1->L2 gate & honest rejection)
    c5 = ROOT / "case_05_corrupt_and_scanned"
    c5.mkdir(parents=True, exist_ok=True)
    # 5a: Password-encrypted PDF derived from case 01 CI
    reader = PdfReader(str(c1 / "CI_2026_001.pdf"))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt("secret-trade-2026")
    with (c5 / "CI_encrypted.pdf").open("wb") as fh:
        writer.write(fh)

    # 5b: Truncated corrupt PDF
    (c5 / "PL_corrupt.pdf").write_bytes(b"%PDF-1.7\n%truncated-corrupt-payload-for-gate-test\n")

    # 5c: Image-only (zero text layer) scanned Draft B/L PDF
    img = Image.new("RGB", (1240, 1754), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle([60, 60, 1180, 1690], outline="black", width=3)
    draw.text((100, 120), "SCANNED DRAFT BILL OF LADING (IMAGE ONLY - NO TEXT LAYER)", fill="black")
    draw.text((100, 180), "B/L NO: SCAN-2026-9901   POL: SHANGHAI   POD: ROTTERDAM", fill="black")
    draw.text((100, 240), "TOTAL: 88 CARTONS  GW: 1240.00 KG  NW: 1120.00 KG  CBM: 9.80", fill="black")
    img.save(c5 / "Draft_BL_scanned_no_text.pdf", "PDF", resolution=150.0)

    manifest["cases"].append(
        {
            "id": "case_05_corrupt_and_scanned",
            "description": "Ingestion gate & L1->L2 fallback test: encrypted PDF, truncated corrupt PDF, and image-only scanned PDF with zero text layer",
            "files": ["CI_encrypted.pdf", "PL_corrupt.pdf", "Draft_BL_scanned_no_text.pdf"],
            "expected_status": "GATE_WARNING",
            "expected_detections": {
                "CI_encrypted.pdf": "ENCRYPTED_PDF",
                "PL_corrupt.pdf": "CORRUPT_PDF",
                "Draft_BL_scanned_no_text.pdf": "NO_TEXT_LAYER_REQUIRES_L2_OCR",
            },
        }
    )

    # Verify all generated files immediately with real pdfplumber & openpyxl
    verification = []
    for case in manifest["cases"]:
        cdir = ROOT / case["id"]
        c_res: dict[str, Any] = {"id": case["id"], "files": {}}
        for fname in case["files"]:
            fpath = cdir / fname
            size = fpath.stat().st_size
            if fname.endswith(".xlsx"):
                wb = openpyxl.load_workbook(fpath, data_only=True)
                ws = wb.active
                c_res["files"][fname] = {"bytes": size, "rows": ws.max_row, "cols": ws.max_column}
            elif fname.endswith(".pdf"):
                if fname == "CI_encrypted.pdf":
                    r = PdfReader(str(fpath))
                    c_res["files"][fname] = {"bytes": size, "is_encrypted": r.is_encrypted}
                elif fname == "PL_corrupt.pdf":
                    c_res["files"][fname] = {"bytes": size, "deliberate_corrupt": True}
                else:
                    with pdfplumber.open(fpath) as pdf:
                        pages = len(pdf.pages)
                        text_len = sum(len((p.extract_text() or "").strip()) for p in pdf.pages)
                        c_res["files"][fname] = {"bytes": size, "pages": pages, "text_chars": text_len}
        verification.append(c_res)

    manifest["verification"] = verification
    (ROOT / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    result = build_all()
    print(json.dumps(result["verification"], indent=2, ensure_ascii=False))
