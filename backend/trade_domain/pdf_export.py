"""Publication-grade, CJK-capable Draft CI/PL PDF exporter with strict SSRF/LFI firewall & draft watermark (P0-13).

Font strategy:
1. Always registers ReportLab's built-in `UnicodeCIDFont("STSong-Light")` as a reliable cross-platform CJK fallback.
2. Detects and embeds a system or bundled CJK TrueType/TTC font (`NotoSansSC`, `NotoSansCJK`, Windows `msyh.ttc`/`msyhbd.ttc`,
   `simsun.ttc`, macOS `PingFang.ttc`, Linux `wqy-zenhei.ttc`) with proper `registerFontFamily` mapping so regular and bold
   Chinese + Unicode math/currency symbols (`上海甲公司`, `商业发票`, `1,250 × $14.80`, `￥123,456.78`, `≤ ≥ ≠`) always render
   and extract back cleanly without missing-glyph tofu (`nnnnn`).
"""

from __future__ import annotations

import datetime
import html
import io
import os
import re
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from trade_domain.normalizers import safe_decimal
from trade_domain.schemas import DomainValidationError, SecurityBlockedURLError

DRAFT_WATERMARK_TEXT = "DRAFT REFERENCE — VERIFY BEFORE SUBMISSION"
_URL_ATTR_RE = re.compile(r"""(?:src|href|url)\s*=\s*['"]?\s*([^'"\s>]+)""", re.IGNORECASE)
_CSS_URL_RE = re.compile(r"""url\(\s*['"]?([^'")\s]+)['"]?\s*\)""", re.IGNORECASE)

_CURRENCY_PREFIX: dict[str, str] = {
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
    "CNY": "￥",
    "JPY": "￥",
}

_FONT_STATE: dict[str, Any] | None = None


def _candidate_font_pairs() -> list[tuple[Path, Path | None]]:
    """Return ordered (regular_path, optional_bold_path) candidates for bundled & system CJK TrueType fonts.

    Linux TrueType CJK paths (WenQuanYi, Arphic, Droid, Noto TrueType .ttf) are prioritized BEFORE
    OpenType/PostScript-outline OTC collections that ReportLab's TTFont rejects, and every registration
    is wrapped in try/except so unsupported outline formats gracefully fall through.
    """
    bundled_dir = Path(__file__).resolve().parent / "fonts"
    win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    return [
        # Bundled project TrueType fonts (highest priority if packaged)
        (bundled_dir / "NotoSansSC-Regular.ttf", bundled_dir / "NotoSansSC-Bold.ttf"),
        (bundled_dir / "NotoSansCJK-Regular.ttc", bundled_dir / "NotoSansCJK-Bold.ttc"),
        # Linux TrueType CJK fonts (compatible with ReportLab TTFont; checked BEFORE PostScript-outline OTCs!)
        (Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"), None),
        (Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"), None),
        (Path("/usr/share/fonts/truetype/arphic/uming.ttc"), None),
        (Path("/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf"), None),
        (Path("/usr/share/fonts/truetype/noto/NotoSansSC-Regular.ttf"), Path("/usr/share/fonts/truetype/noto/NotoSansSC-Bold.ttf")),
        # Windows TrueType CJK fonts
        (win_fonts / "msyh.ttc", win_fonts / "msyhbd.ttc"),
        (win_fonts / "simsun.ttc", None),
        (win_fonts / "simhei.ttf", None),
        # macOS CJK fonts
        (Path("/System/Library/Fonts/PingFang.ttc"), None),
        (Path("/System/Library/Fonts/STHeiti Light.ttc"), Path("/System/Library/Fonts/STHeiti Medium.ttc")),
        # Linux OpenType/OTC fallbacks last (try/except skips PostScript-outline OTCs safely)
        (Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"), Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc")),
        (Path("/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc"), Path("/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc")),
    ]


_FIELD_HUMAN_LABELS: dict[str, str] = {
    "stated_grand_total": "Invoice Grand Total",
    "stated_total_cartons": "Total Cartons",
    "stated_total_gw": "Total Gross Weight",
    "stated_total_nw": "Total Net Weight",
    "stated_total_cbm": "Total Volume (CBM)",
    "charges": "Additional Charges",
    "discounts": "Discounts",
    "max_amount": "Maximum Credit Amount",
    "line_total": "Line Item Amount",
    "qty": "Line Item Quantity",
    "unit_price": "Line Item Unit Price",
    "cartons": "Line Item Cartons",
    "gw": "Line Item Gross Weight",
    "nw": "Line Item Net Weight",
    "cbm": "Line Item Volume (CBM)",
}


def _humanize_field_label(raw_key: str) -> str:
    """Translate internal snake_case / path keys into clean customer-facing labels (D-06)."""
    s = (raw_key or "").strip()
    if not s:
        return "Document Field"
    if s in _FIELD_HUMAN_LABELS:
        return _FIELD_HUMAN_LABELS[s]
    m_item = re.match(r"^(?:line_items\.(\d+)|items\[(\d+)\])\.([A-Za-z_][A-Za-z0-9_]*)$", s)
    if m_item:
        leaf = m_item.group(3)
        return _FIELD_HUMAN_LABELS.get(leaf, leaf.replace("_", " ").title())
    return s.replace("_", " ").title()


def _ensure_cjk_fonts() -> dict[str, Any]:
    """Idempotently register CJK fonts for ReportLab and return readiness info."""
    global _FONT_STATE
    if _FONT_STATE is not None:
        return dict(_FONT_STATE)

    # Always register ReportLab's built-in cross-platform CID CJK font as reliable fallback
    cid_name = "STSong-Light"
    try:
        if cid_name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(UnicodeCIDFont(cid_name))
        pdfmetrics.registerFontFamily(
            cid_name,
            normal=cid_name,
            bold=cid_name,
            italic=cid_name,
            boldItalic=cid_name,
        )
    except Exception:
        cid_name = "Helvetica"

    active_regular = cid_name
    active_bold = cid_name
    embedded_ttf = False
    source_path: str | None = None

    for reg_path, bold_path in _candidate_font_pairs():
        if not reg_path.exists():
            continue
        try:
            reg_name = "TDGCjkRegular"
            if reg_name not in pdfmetrics.getRegisteredFontNames():
                kwargs = {"subfontIndex": 0} if reg_path.suffix.lower() == ".ttc" else {}
                pdfmetrics.registerFont(TTFont(reg_name, str(reg_path), **kwargs))
            bold_name = reg_name
            if bold_path is not None and bold_path.exists():
                try:
                    b_candidate = "TDGCjkBold"
                    if b_candidate not in pdfmetrics.getRegisteredFontNames():
                        b_kwargs = {"subfontIndex": 0} if bold_path.suffix.lower() == ".ttc" else {}
                        pdfmetrics.registerFont(TTFont(b_candidate, str(bold_path), **b_kwargs))
                    bold_name = b_candidate
                except Exception:
                    bold_name = reg_name
            pdfmetrics.registerFontFamily(
                reg_name,
                normal=reg_name,
                bold=bold_name,
                italic=reg_name,
                boldItalic=bold_name,
            )
            active_regular = reg_name
            active_bold = bold_name
            embedded_ttf = True
            source_path = str(reg_path)
            break
        except Exception:
            continue

    _FONT_STATE = {
        "cjk_ready": active_regular != "Helvetica",
        "font_name": active_regular,
        "bold_font_name": active_bold,
        "embedded_ttf": embedded_ttf,
        "cid_fallback": cid_name,
        "source_path": source_path,
    }
    return dict(_FONT_STATE)


def pdf_font_readiness() -> dict[str, Any]:
    """Return CJK PDF font readiness status for `/health` and diagnostics."""
    state = _ensure_cjk_fonts()
    return {
        "cjk_ready": bool(state["cjk_ready"]),
        "font_name": str(state["font_name"]),
        "bold_font_name": str(state["bold_font_name"]),
        "embedded_ttf": bool(state["embedded_ttf"]),
        "cid_fallback": str(state["cid_fallback"]),
    }


def safe_url_fetcher(url: str, *args: Any, **kwargs: Any) -> dict[str, Any]:
    """Strict allowlist url_fetcher: blocks ALL file://, http://, https://, ftp://, data:."""
    parsed = urlparse(url.strip())
    scheme = (parsed.scheme or "").lower()
    raise SecurityBlockedURLError(f"Blocked disallowed URL scheme '{scheme or 'relative'}': {url}")


def scan_html_for_disallowed_urls(html_content: str) -> None:
    """Defense-in-depth URL audit executed across ALL renderer backends."""
    for pattern in (_URL_ATTR_RE, _CSS_URL_RE):
        for match in pattern.finditer(html_content):
            url = match.group(1).strip()
            if url:
                safe_url_fetcher(url)


def _scan_payload_for_urls(obj: Any) -> None:
    if isinstance(obj, str):
        low = obj.lower()
        if any(proto in low for proto in ("file://", "http://", "https://", "ftp://", "data:")):
            if any(tag in low for tag in ("<img", "<iframe", "<script", "<link", "url(", "src=", "href=")):
                scan_html_for_disallowed_urls(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            _scan_payload_for_urls(v)
    elif isinstance(obj, list):
        for item in obj:
            _scan_payload_for_urls(item)


def _fmt_money_cell(raw_val: Any, currency: str | None) -> str:
    if raw_val is None or str(raw_val).strip() == "":
        return "-"
    res = safe_decimal(raw_val)
    if res.invalid or res.value is None:
        return str(raw_val)
    c = (currency or "USD").strip().upper()
    sym = _CURRENCY_PREFIX.get(c)
    if sym:
        if res.value < Decimal("0"):
            return f"-{sym}{abs(res.value):,.2f}"
        return f"{sym}{res.value:,.2f}"
    return f"{c} {res.value:,.2f}"


def _fmt_num_cell(raw_val: Any, *, places: int | None = None) -> str:
    if raw_val is None or str(raw_val).strip() == "":
        return "-"
    res = safe_decimal(raw_val)
    if res.invalid or res.value is None:
        return str(raw_val)
    d = res.value
    if places is not None:
        return f"{d:,.{places}f}"
    if d == d.to_integral_value():
        return f"{int(d):,}"
    return f"{d:,.4f}".rstrip("0").rstrip(".")


def _draw_draft_watermark(canvas_obj: Any, doc: Any) -> None:
    canvas_obj.saveState()
    canvas_obj.setFillColor(colors.Color(0.72, 0.11, 0.11, alpha=0.14))
    canvas_obj.setFont("Helvetica-Bold", 24)
    w, h = A4
    canvas_obj.translate(w / 2.0, h / 2.0)
    canvas_obj.rotate(38)
    canvas_obj.drawCentredString(0, 0, DRAFT_WATERMARK_TEXT)
    canvas_obj.restoreState()

    canvas_obj.saveState()
    canvas_obj.setFont("Helvetica", 8)
    canvas_obj.setFillColor(colors.HexColor("#57534E"))
    canvas_obj.drawString(14 * mm, 10 * mm, DRAFT_WATERMARK_TEXT)
    canvas_obj.drawRightString(w - 14 * mm, 10 * mm, f"Page {doc.page}")
    canvas_obj.restoreState()


def render_draft_pdf(
    *,
    doc_type: str = "CI",
    shipment_ref: str,
    payload: dict[str, Any] | None = None,
    human_verified: bool,
    white_label: bool = False,
    raw_html_fragment: str | None = None,
    documents: list[tuple[str, dict[str, Any]]] | None = None,
    audit_summary: dict[str, Any] | None = None,
    revision: int | None = None,
    human_verified_at: str | None = None,
    source_filenames: dict[str, str] | None = None,
) -> bytes:
    """Render publication-grade CJK-capable Draft CI/PL PDF with mandatory human gate, URL firewall & watermark."""
    if not human_verified:
        raise DomainValidationError("human_verified=True is mandatory before exporting Draft CI/PL PDF")

    doc_entries: list[tuple[str, dict[str, Any]]] = (
        list(documents) if documents else [(doc_type, payload or {})]
    )

    # Audit any custom HTML/string payloads for forbidden SSRF/LFI references first
    if raw_html_fragment:
        scan_html_for_disallowed_urls(raw_html_fragment)
    for _, p_item in doc_entries:
        _scan_payload_for_urls(p_item)

    fonts = _ensure_cjk_fonts()
    reg_font = str(fonts["font_name"])
    bold_font = str(fonts["bold_font_name"])

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=13 * mm,
        rightMargin=13 * mm,
        topMargin=15 * mm,
        bottomMargin=18 * mm,
    )
    styles = getSampleStyleSheet()
    title_st = ParagraphStyle(
        "DraftTitle",
        parent=styles["Heading1"],
        fontName=bold_font,
        fontSize=14.5,
        leading=19,
        textColor=colors.HexColor("#0B4F6C"),
        spaceAfter=3,
    )
    sub_st = ParagraphStyle(
        "DraftSub",
        parent=styles["Normal"],
        fontName=reg_font,
        fontSize=9,
        leading=13,
        textColor=colors.HexColor("#44403C"),
    )
    cell_st = ParagraphStyle(
        "DraftCell",
        parent=styles["Normal"],
        fontName=reg_font,
        fontSize=9.5,
        leading=12.5,
        alignment=TA_LEFT,
        textColor=colors.HexColor("#1C1917"),
    )
    cell_bold_st = ParagraphStyle(
        "DraftCellBold",
        parent=cell_st,
        fontName=bold_font,
    )
    cell_num_st = ParagraphStyle(
        "DraftCellNum",
        parent=cell_st,
        alignment=TA_RIGHT,
    )
    cell_num_bold_st = ParagraphStyle(
        "DraftCellNumBold",
        parent=cell_num_st,
        fontName=bold_font,
    )
    hdr_st = ParagraphStyle(
        "DraftHdr",
        parent=cell_bold_st,
        textColor=colors.white,
        fontSize=9,
        leading=11.5,
    )
    hdr_num_st = ParagraphStyle(
        "DraftHdrNum",
        parent=hdr_st,
        alignment=TA_RIGHT,
    )

    def _esc(v: Any) -> str:
        return html.escape("" if v is None else str(v))

    reviewed_ts = human_verified_at or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    story: list[Any] = []
    for entry_idx, (dt, p_data) in enumerate(doc_entries):
        if entry_idx > 0:
            story.append(PageBreak())
        dt_up = dt.upper()
        title = "COMMERCIAL INVOICE (DRAFT) · 商业发票" if dt_up == "CI" else "PACKING LIST (DRAFT) · 装箱单"
        rev_parts: list[str] = [DRAFT_WATERMARK_TEXT]
        if revision is not None:
            rev_parts.append(f"Rev. {revision}")
        rev_parts.append(f"Reviewed: {reviewed_ts}")
        src_fname = (source_filenames or {}).get(dt_up) or p_data.get("filename")
        if src_fname:
            rev_parts.append(f"Source: {src_fname}")

        story.extend(
            [
                Paragraph(f"{_esc(title)} — {_esc(shipment_ref)}", title_st),
                Paragraph(_esc(" · ".join(rev_parts)), sub_st),
                Spacer(1, 3.5 * mm),
            ]
        )

        # Build clean metadata rows, omitting empty optional fields rather than printing blank placeholders
        curr = (p_data.get("currency") or "USD").strip().upper()
        meta_rows: list[list[Any]] = []

        def _add_meta(label: str, value: str | None, *, required: bool = False) -> None:
            v_str = (value or "").strip()
            if not v_str:
                if not required:
                    return
                v_str = "-"
            meta_rows.append([Paragraph(f"<b>{_esc(label)}</b>", cell_bold_st), Paragraph(_esc(v_str), cell_st)])

        _add_meta("Shipper / 发货人", p_data.get("shipper"), required=True)
        _add_meta("Consignee / 收货人", p_data.get("consignee"), required=True)
        _add_meta("Notify Party / 通知人", p_data.get("notify_party"), required=False)

        pol_s = (p_data.get("pol") or "").strip()
        pod_s = (p_data.get("pod") or "").strip()
        if pol_s or pod_s:
            _add_meta("POL → POD", f"{pol_s or '-'} → {pod_s or '-'}")

        inc_s = (p_data.get("incoterms") or "").strip()
        if inc_s or dt_up == "CI":
            _add_meta("Terms & Currency", f"{inc_s or '-'} | {curr}")

        inv_s = (p_data.get("invoice_no") or "").strip()
        dt_s = (p_data.get("invoice_date") or p_data.get("packing_date") or "").strip()
        if inv_s or dt_s:
            _add_meta("Document No / Date", f"{inv_s or '-'} | {dt_s or '-'}")

        _add_meta("Shipping Marks / 唛头", p_data.get("shipping_marks"), required=False)

        meta_tbl = Table(meta_rows, colWidths=[42 * mm, 142 * mm])
        meta_tbl.setStyle(
            TableStyle(
                [
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#D6D3CD")),
                    ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F8F7F4")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.extend([meta_tbl, Spacer(1, 4.5 * mm)])

        items = p_data.get("line_items") or []
        gw_unit = (p_data.get("gw_unit") or "kg").strip()
        nw_unit = (p_data.get("nw_unit") or "kg").strip()

        if dt_up == "CI":
            rows_data: list[list[Any]] = [
                [
                    Paragraph("#", hdr_st),
                    Paragraph("HS Code", hdr_st),
                    Paragraph("Description / 品名", hdr_st),
                    Paragraph("Qty", hdr_num_st),
                    Paragraph("Unit Price", hdr_num_st),
                    Paragraph(f"Amount ({_esc(curr)})", hdr_num_st),
                    Paragraph("Ctns", hdr_num_st),
                ]
            ]
            for idx, it in enumerate(items, start=1):
                row_curr = it.get("currency") or curr
                rows_data.append(
                    [
                        Paragraph(_esc(it.get("line_no", idx)), cell_st),
                        Paragraph(_esc(it.get("hs_code") or "-"), cell_st),
                        Paragraph(_esc(it.get("description") or ""), cell_st),
                        Paragraph(_esc(_fmt_num_cell(it.get("qty"))), cell_num_st),
                        Paragraph(_esc(_fmt_money_cell(it.get("unit_price"), row_curr)), cell_num_st),
                        Paragraph(_esc(_fmt_money_cell(it.get("line_total"), row_curr)), cell_num_st),
                        Paragraph(_esc(_fmt_num_cell(it.get("cartons"))), cell_num_st),
                    ]
                )

            wt_parts: list[str] = []
            if p_data.get("stated_total_gw") is not None:
                wt_parts.append(f"GW: {_fmt_num_cell(p_data.get('stated_total_gw'), places=2)} {gw_unit}")
            if p_data.get("stated_total_nw") is not None:
                wt_parts.append(f"NW: {_fmt_num_cell(p_data.get('stated_total_nw'), places=2)} {nw_unit}")
            if p_data.get("stated_total_cbm") is not None:
                wt_parts.append(f"CBM: {_fmt_num_cell(p_data.get('stated_total_cbm'), places=2)}")

            rows_data.append(
                [
                    Paragraph("TOTAL", cell_bold_st),
                    Paragraph("", cell_st),
                    Paragraph(_esc(" | ".join(wt_parts)), cell_st),
                    Paragraph("", cell_num_st),
                    Paragraph("", cell_num_st),
                    Paragraph(_esc(_fmt_money_cell(p_data.get("stated_grand_total"), curr)), cell_num_bold_st),
                    Paragraph(_esc(_fmt_num_cell(p_data.get("stated_total_cartons"))), cell_num_bold_st),
                ]
            )
            col_w = [12 * mm, 24 * mm, 58 * mm, 18 * mm, 24 * mm, 30 * mm, 18 * mm]
        else:
            rows_data = [
                [
                    Paragraph("#", hdr_st),
                    Paragraph("HS Code", hdr_st),
                    Paragraph("Description / 品名", hdr_st),
                    Paragraph("Qty", hdr_num_st),
                    Paragraph("Ctns", hdr_num_st),
                    Paragraph(f"NW ({_esc(nw_unit)})", hdr_num_st),
                    Paragraph(f"GW ({_esc(gw_unit)})", hdr_num_st),
                    Paragraph("CBM", hdr_num_st),
                ]
            ]
            for idx, it in enumerate(items, start=1):
                rows_data.append(
                    [
                        Paragraph(_esc(it.get("line_no", idx)), cell_st),
                        Paragraph(_esc(it.get("hs_code") or "-"), cell_st),
                        Paragraph(_esc(it.get("description") or ""), cell_st),
                        Paragraph(_esc(_fmt_num_cell(it.get("qty"))), cell_num_st),
                        Paragraph(_esc(_fmt_num_cell(it.get("cartons"))), cell_num_st),
                        Paragraph(_esc(_fmt_num_cell(it.get("nw"), places=2)), cell_num_st),
                        Paragraph(_esc(_fmt_num_cell(it.get("gw"), places=2)), cell_num_st),
                        Paragraph(_esc(_fmt_num_cell(it.get("cbm"), places=2)), cell_num_st),
                    ]
                )
            rows_data.append(
                [
                    Paragraph("TOTAL", cell_bold_st),
                    Paragraph("", cell_st),
                    Paragraph("", cell_st),
                    Paragraph("", cell_num_st),
                    Paragraph(_esc(_fmt_num_cell(p_data.get("stated_total_cartons"))), cell_num_bold_st),
                    Paragraph(_esc(_fmt_num_cell(p_data.get("stated_total_nw"), places=2)), cell_num_bold_st),
                    Paragraph(_esc(_fmt_num_cell(p_data.get("stated_total_gw"), places=2)), cell_num_bold_st),
                    Paragraph(_esc(_fmt_num_cell(p_data.get("stated_total_cbm"), places=2)), cell_num_bold_st),
                ]
            )
            col_w = [12 * mm, 22 * mm, 50 * mm, 18 * mm, 16 * mm, 22 * mm, 22 * mm, 22 * mm]

        item_tbl = Table(rows_data, colWidths=col_w, repeatRows=1)
        item_tbl.setStyle(
            TableStyle(
                [
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#A8A29E")),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0B4F6C")),
                    ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F8F7F4")),
                    ("SPAN", (0, -1), (1, -1)),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4.5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4.5),
                    ("TOPPADDING", (0, 0), (-1, -1), 4.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
                ]
            )
        )
        story.append(item_tbl)

        eff_meta = p_data.get("_effective_meta")
        if isinstance(eff_meta, dict):
            recalc = eff_meta.get("recalculated_fields") or []
            n_fixes = len(eff_meta.get("applied_parser_overrides") or []) + len(eff_meta.get("applied_doc_patches") or [])
            if n_fixes > 0:
                story.append(Spacer(1, 2.5 * mm))
                note_txt = f"Applied {n_fixes} verified adjustment(s)."
                if recalc:
                    human_labels: list[str] = []
                    for x in recalc:
                        lbl = _humanize_field_label(str(x))
                        if lbl not in human_labels:
                            human_labels.append(lbl)
                    note_txt += f" Recalculated totals: {', '.join(human_labels)}."
                story.append(Paragraph(_esc(note_txt), sub_st))

        if p_data.get("amendment_note"):
            story.append(Spacer(1, 3 * mm))
            story.append(Paragraph(f"<b>Amendment Note / 勘误说明:</b> {_esc(p_data['amendment_note'])}", sub_st))

    if audit_summary:
        story.append(Spacer(1, 5 * mm))
        story.append(
            Paragraph(
                f"<b>Pre-Check Summary:</b> P0={_esc(audit_summary.get('p0_count', 0))} · P1={_esc(audit_summary.get('p1_count', 0))} · Pass={_esc(audit_summary.get('pass_count', 0))} · Skipped={_esc(audit_summary.get('skipped_count', 0))}",
                sub_st,
            )
        )

    if not white_label:
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph("Generated by TradeDocGuard · Human-verified draft for reference only.", sub_st))

    doc.build(story, onFirstPage=_draw_draft_watermark, onLaterPages=_draw_draft_watermark)
    return buf.getvalue()
