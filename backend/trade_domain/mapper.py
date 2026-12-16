"""Deterministic mapper converting doc_core.ParsedDocument into TradeDocumentPayload with real SourceAnchors.

Handles:
- Physical word-coordinate labelled numeric extraction with union bounding boxes (P0-01)
- Borderless text-line fallback + explicit document extraction coverage tracking (P0-02)
- Accounting negatives, European decimals, and spreadsheet error rejection (P1-10)
- Format-independent Excel/PDF mapping for CI, PL, BL, LC, and PO (P1-11)
"""

from __future__ import annotations

import re
from typing import Any

from doc_core.models import ParsedDocument, PdfNormRect, SourceAnchor, TableCell, TableGrid, TextBlock
from trade_domain.effective import compute_effective_document
from trade_domain.normalizers import ISO_4217_CODES, extract_numeric_and_unit, is_spreadsheet_error
from trade_domain.schemas import DocType, DocumentCoverage, LineItem, TradeDocumentPayload


def _union_pdf_rects(rects: list[PdfNormRect]) -> PdfNormRect | None:
    if not rects:
        return None
    page = rects[0].page
    same_page = [r for r in rects if r.page == page]
    return PdfNormRect(
        page=page,
        x0=min(r.x0 for r in same_page),
        y0=min(r.y0 for r in same_page),
        x1=max(r.x1 for r in same_page),
        y1=max(r.y1 for r in same_page),
    )


def _find_text_anchor(doc: ParsedDocument, needle: str) -> SourceAnchor | None:
    anchor, _ = _find_block_anchor(doc, needle)
    return anchor


def _reconstruct_physical_lines(doc: ParsedDocument) -> list[str]:
    """Combine full_text lines with y-band grouped TextBlock lines (handles word-level L2 OCR)."""
    lines: list[str] = []
    seen: set[str] = set()

    def _add(ln: str) -> None:
        cleaned = " ".join(ln.split()).strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            lines.append(cleaned)

    for raw_ln in (doc.full_text or "").splitlines():
        _add(raw_ln)

    # Group PDF TextBlocks by physical page and horizontal band so word-level OCR reconstructs inline KVs
    pdf_blocks = [b for b in doc.text_blocks if isinstance(b.anchor, PdfNormRect) and b.text.strip()]
    by_page: dict[int, list[TextBlock]] = {}
    for b in pdf_blocks:
        assert isinstance(b.anchor, PdfNormRect)
        by_page.setdefault(b.anchor.page, []).append(b)

    for page in sorted(by_page.keys()):
        pblocks = sorted(
            by_page[page],
            key=lambda blk: (
                (blk.anchor.y0 + blk.anchor.y1) / 2.0 if isinstance(blk.anchor, PdfNormRect) else 0.0,
                blk.anchor.x0 if isinstance(blk.anchor, PdfNormRect) else 0.0,
            ),
        )
        bands: list[tuple[float, list[TextBlock]]] = []
        for blk in pblocks:
            assert isinstance(blk.anchor, PdfNormRect)
            ym = (blk.anchor.y0 + blk.anchor.y1) / 2.0
            placed = False
            for idx_b, (band_y, blist) in enumerate(bands):
                if abs(ym - band_y) <= 0.015:
                    blist.append(blk)
                    new_y = sum((x.anchor.y0 + x.anchor.y1) / 2.0 for x in blist if isinstance(x.anchor, PdfNormRect)) / len(blist)
                    bands[idx_b] = (new_y, blist)
                    placed = True
                    break
            if not placed:
                bands.append((ym, [blk]))
        for _, blist in bands:
            blist.sort(key=lambda blk: blk.anchor.x0 if isinstance(blk.anchor, PdfNormRect) else 0.0)
            _add(" ".join(blk.text.strip() for blk in blist if blk.text.strip()))

    return lines


def _find_block_anchor(
    doc: ParsedDocument,
    needle: str,
    *,
    label_hint: str | None = None,
) -> tuple[SourceAnchor | None, TextBlock | None]:
    """Match a value back to the most accurate TextBlock / PdfNormRect anchor in doc."""
    n_up = " ".join((needle or "").strip().upper().split())
    if not n_up or not doc.text_blocks:
        return None, None

    hint_up = " ".join((label_hint or "").strip().upper().split()) if label_hint else ""

    # 1. Context-aware match when a label hint is provided (avoids colliding repeated numbers like "88")
    if hint_up:
        for b in doc.text_blocks:
            t_up = " ".join(b.text.upper().split())
            if hint_up in t_up and n_up in t_up:
                return b.anchor, b
        hint_blocks = [b for b in doc.text_blocks if hint_up in b.text.upper() and isinstance(b.anchor, PdfNormRect)]
        for hb in hint_blocks:
            assert isinstance(hb.anchor, PdfNormRect)
            h_ym = (hb.anchor.y0 + hb.anchor.y1) / 2.0
            best_b: TextBlock | None = None
            best_dx = 1e9
            for b in doc.text_blocks:
                if not isinstance(b.anchor, PdfNormRect) or b.anchor.page != hb.anchor.page:
                    continue
                b_ym = (b.anchor.y0 + b.anchor.y1) / 2.0
                if abs(b_ym - h_ym) <= 0.025 and n_up in b.text.upper():
                    dx = b.anchor.x0 - hb.anchor.x0
                    if dx >= -0.02 and dx < best_dx:
                        best_dx = dx
                        best_b = b
            if best_b is not None:
                return best_b.anchor, best_b

    # 2. Exact block match
    for b in doc.text_blocks:
        if " ".join(b.text.strip().upper().split()) == n_up:
            return b.anchor, b

    # 3. Direct substring match
    for b in doc.text_blocks:
        if n_up in " ".join(b.text.upper().split()):
            return b.anchor, b

    # 4. Multi-token union on same physical PDF line
    tokens = [tok for tok in n_up.split() if tok]
    if len(tokens) > 1:
        matched_blocks: list[TextBlock] = []
        for tok in tokens:
            for b in doc.text_blocks:
                if tok in b.text.upper():
                    matched_blocks.append(b)
                    break
        pdf_rects = [b.anchor for b in matched_blocks if isinstance(b.anchor, PdfNormRect)]
        if pdf_rects:
            return _union_pdf_rects(pdf_rects), matched_blocks[0]

    # 5. Fallback: first token match
    first = tokens[0]
    for b in doc.text_blocks:
        if first in b.text.upper():
            return b.anchor, b

    # 6. Final fallback: first valid PdfNormRect or first TextBlock
    for b in doc.text_blocks:
        if isinstance(b.anchor, PdfNormRect):
            return b.anchor, b
    return doc.text_blocks[0].anchor, doc.text_blocks[0]


def _bind_field_anchor(
    payload: TradeDocumentPayload,
    doc: ParsedDocument,
    field: str,
    needle: str,
    *,
    label_hint: str | None = None,
) -> None:
    anchor, blk = _find_block_anchor(doc, needle, label_hint=label_hint)
    if anchor is not None:
        payload.anchors[field] = anchor
    if doc.parse_tier == "L2" or (blk is not None and blk.source == "L2_OCR"):
        payload.sources[field] = "L2_OCR"
        payload.confidence[field] = blk.confidence if blk is not None else (doc.avg_confidence if doc.avg_confidence is not None else 0.85)


_INLINE_NEXT_LABEL_RE = (
    r"(?=\s+(?:"
    r"B/L\s*NO\.?|BL\s*NO\.?|INVOICE\s*NO\.?|INV\s*NO\.?|L/C\s*NO\.?|LC\s*NO\.?|"
    r"PORT\s+OF\s+LOADING(?:\s*\(POL\))?|POL|PORT\s+OF\s+DISCHARGE(?:\s*\(POD\))?|POD|"
    r"SHIPPED\s+ON\s+BOARD\s*DATE|ON\s*BOARD\s*DATE|ISSUE\s*DATE|INVOICE\s*DATE|PACKING\s*DATE|"
    r"LATEST\s*SHIPMENT\s*DATE|EXPIRY\s*DATE|"
    r"SHIPPER(?:\s*/\s*EXPORTER)?|EXPORTER|SELLER|CONSIGNEE|BUYER|APPLICANT|NOTIFY\s*PARTY|"
    r"INCOTERMS|TRADE\s*TERMS|FREIGHT\s*TERMS|CURRENCY|SHIPPING\s*MARKS|MARKS|"
    r"DESCRIPTION(?:\s+OF\s+GOODS)?|"
    r"TOTAL(?:\s+(?:PACKAGES|CARTONS|CTNS|PKGS|GROSS\s*WEIGHT|NET\s*WEIGHT|GW|NW|CBM|VOLUME|MEASUREMENT|AMOUNT))?|"
    r"GRAND\s*TOTAL|GROSS\s*WEIGHT|NET\s*WEIGHT|G\.W\.|N\.W\.|GW|NW|CBM|VOLUME|MEASUREMENT|PACKAGES|CARTONS"
    r")\s*[:：]|\s*[|;]\s*|$)"
)


def _normalize_weight_unit(raw_u: str | None, default: str = "kg") -> str:
    if not raw_u:
        return default
    low = raw_u.strip().lower()
    if low.startswith("lb"):
        return "lbs"
    if low.startswith("kg"):
        return "kg"
    if low in ("mt", "ton", "tons"):
        return "mt"
    if low == "g":
        return "g"
    return default


def _inline_kv_ocr_fallback(doc: ParsedDocument, payload: TradeDocumentPayload) -> None:
    """Extract multiple inline key-value fields per line from plain-text or L2 OCR documents."""
    lines = _reconstruct_physical_lines(doc)
    if not lines:
        return

    for ln in lines:
        if payload.bl_no is None:
            m = re.search(r"\b(?:B/L|BL)\s*NO\.?\s*[:：]\s*([^\s|;,]+)", ln, re.IGNORECASE)
            if m:
                val = m.group(1).strip()
                if val:
                    payload.bl_no = val
                    _bind_field_anchor(payload, doc, "bl_no", val, label_hint="B/L")

        if payload.invoice_no is None:
            m = re.search(r"\b(?:INVOICE|INV|PO|ORDER)\s*NO\.?\s*[:：]\s*([^\s|;,]+)", ln, re.IGNORECASE)
            if m:
                val = m.group(1).strip()
                if val:
                    payload.invoice_no = val
                    _bind_field_anchor(payload, doc, "invoice_no", val, label_hint="INVOICE")

        if payload.lc_no is None:
            m = re.search(r"\b(?:L/C|LC)\s*(?:NO\.?|REF(?:ERENCE)?)\s*[:：]\s*([^\s|;,]+)", ln, re.IGNORECASE)
            if m:
                val = m.group(1).strip()
                if val and val.upper() not in ("N/A", "NONE", "-"):
                    payload.lc_no = val
                    _bind_field_anchor(payload, doc, "lc_no", val, label_hint="L/C")

        if payload.pol is None:
            m = re.search(
                r"\b(?:PORT\s+OF\s+LOADING(?:\s*\(POL\))?|POL)\s*[:：]\s*(.+?)" + _INLINE_NEXT_LABEL_RE,
                ln,
                re.IGNORECASE,
            )
            if m:
                val = m.group(1).strip(" ,;-")
                if val:
                    payload.pol = val
                    _bind_field_anchor(payload, doc, "pol", val, label_hint="POL")

        if payload.pod is None:
            m = re.search(
                r"\b(?:PORT\s+OF\s+DISCHARGE(?:\s*\(POD\))?|POD)\s*[:：]\s*(.+?)" + _INLINE_NEXT_LABEL_RE,
                ln,
                re.IGNORECASE,
            )
            if m:
                val = m.group(1).strip(" ,;-")
                if val:
                    payload.pod = val
                    _bind_field_anchor(payload, doc, "pod", val, label_hint="POD")

        if payload.shipper is None:
            m = re.search(
                r"\b(?:SHIPPER(?:\s*/\s*EXPORTER)?|EXPORTER|SELLER)\s*[:：]\s*(.+?)" + _INLINE_NEXT_LABEL_RE,
                ln,
                re.IGNORECASE,
            )
            if m:
                val = m.group(1).strip()
                if val:
                    payload.shipper = val
                    _bind_field_anchor(payload, doc, "shipper", val, label_hint="SHIPPER")

        if payload.consignee is None:
            m = re.search(
                r"\b(?:CONSIGNEE|BUYER|APPLICANT)\s*[:：]\s*(.+?)" + _INLINE_NEXT_LABEL_RE,
                ln,
                re.IGNORECASE,
            )
            if m:
                val = m.group(1).strip()
                if val:
                    payload.consignee = val
                    _bind_field_anchor(payload, doc, "consignee", val, label_hint="CONSIGNEE")

        if payload.notify_party is None:
            m = re.search(
                r"\bNOTIFY\s*PARTY\s*[:：]\s*(.+?)" + _INLINE_NEXT_LABEL_RE,
                ln,
                re.IGNORECASE,
            )
            if m:
                val = m.group(1).strip()
                if val:
                    payload.notify_party = val
                    _bind_field_anchor(payload, doc, "notify_party", val, label_hint="NOTIFY")

        if payload.incoterms is None:
            m = re.search(
                r"\b(?:INCOTERMS|TRADE\s*TERMS)\s*[:：]\s*(.+?)" + _INLINE_NEXT_LABEL_RE,
                ln,
                re.IGNORECASE,
            )
            if m:
                val = m.group(1).strip()
                if val:
                    payload.incoterms = val
                    _bind_field_anchor(payload, doc, "incoterms", val, label_hint="INCOTERMS")

        if payload.freight_terms is None:
            m = re.search(
                r"\bFREIGHT\s*TERMS\s*[:：]\s*(.+?)" + _INLINE_NEXT_LABEL_RE,
                ln,
                re.IGNORECASE,
            )
            if m:
                val = m.group(1).strip()
                if val:
                    payload.freight_terms = val
                    _bind_field_anchor(payload, doc, "freight_terms", val, label_hint="FREIGHT")

        if payload.currency is None:
            m = re.search(r"\bCURRENCY\s*[:：]\s*([A-Z]{3})\b", ln, re.IGNORECASE)
            if m and m.group(1).upper() in ISO_4217_CODES:
                val = m.group(1).upper()
                payload.currency = val
                _bind_field_anchor(payload, doc, "currency", val, label_hint="CURRENCY")

        if payload.shipping_marks is None:
            m = re.search(
                r"\b(?:SHIPPING\s*MARKS|MARKS)\s*[:：]\s*(.+?)" + _INLINE_NEXT_LABEL_RE,
                ln,
                re.IGNORECASE,
            )
            if m:
                val = m.group(1).strip()
                if val:
                    payload.shipping_marks = val
                    _bind_field_anchor(payload, doc, "shipping_marks", val, label_hint="MARKS")

        if payload.on_board_date is None:
            m = re.search(
                r"\b(?:SHIPPED\s+)?ON\s*BOARD\s*DATE\s*[:：]\s*([0-9A-Za-z\-/]+(?:\s+[A-Za-z]{3,9}\s+\d{4})?)",
                ln,
                re.IGNORECASE,
            )
            if m:
                val = m.group(1).strip()
                if val:
                    payload.on_board_date = val
                    _bind_field_anchor(payload, doc, "on_board_date", val, label_hint="BOARD")

        if payload.issue_date is None:
            m = re.search(
                r"\bISSUE\s*DATE\s*[:：]\s*([0-9A-Za-z\-/]+(?:\s+[A-Za-z]{3,9}\s+\d{4})?)",
                ln,
                re.IGNORECASE,
            )
            if m:
                val = m.group(1).strip()
                if val:
                    payload.issue_date = val
                    _bind_field_anchor(payload, doc, "issue_date", val, label_hint="ISSUE")

        if payload.invoice_date is None:
            m = re.search(
                r"\b(?:INVOICE|ORDER)\s*DATE\s*[:：]\s*([0-9A-Za-z\-/]+(?:\s+[A-Za-z]{3,9}\s+\d{4})?)",
                ln,
                re.IGNORECASE,
            )
            if m:
                val = m.group(1).strip()
                if val:
                    payload.invoice_date = val
                    _bind_field_anchor(payload, doc, "invoice_date", val, label_hint="DATE")

        if payload.packing_date is None:
            m = re.search(
                r"\bPACKING\s*DATE\s*[:：]\s*([0-9A-Za-z\-/]+(?:\s+[A-Za-z]{3,9}\s+\d{4})?)",
                ln,
                re.IGNORECASE,
            )
            if m:
                val = m.group(1).strip()
                if val:
                    payload.packing_date = val
                    _bind_field_anchor(payload, doc, "packing_date", val, label_hint="PACKING")

        if payload.stated_total_cartons is None:
            m_pkg = re.search(
                r"\b(?:TOTAL\s*(?:PACKAGES|CARTONS|CTNS|PKGS)|PACKAGES|CARTONS|TOTAL)\s*[:：]\s*"
                r"([0-9][0-9.,]*)\s*(CARTONS?|CTNS?|PKGS?|PACKAGES?|PALLETS?|PLTS?|BOXES?|CASES?|BAGS?|DRUMS?|CRATES?)\b",
                ln,
                re.IGNORECASE,
            )
            if m_pkg:
                raw_num = m_pkg.group(1).strip()
                raw_unit = m_pkg.group(2).strip().upper()
                num, _ = _parse_num_and_unit(raw_num)
                if num is not None:
                    payload.stated_total_cartons = num
                    payload.package_unit = raw_unit
                    _bind_field_anchor(payload, doc, "stated_total_cartons", raw_num, label_hint="TOTAL")
            else:
                m_pkg2 = re.search(
                    r"\bTOTAL\s*(?:PACKAGES|CARTONS|CTNS|PKGS)\s*[:：]\s*([0-9][0-9.,]*)\b",
                    ln,
                    re.IGNORECASE,
                )
                if m_pkg2:
                    raw_num = m_pkg2.group(1).strip()
                    num, _ = _parse_num_and_unit(raw_num)
                    if num is not None:
                        payload.stated_total_cartons = num
                        payload.package_unit = payload.package_unit or "CTNS"
                        _bind_field_anchor(payload, doc, "stated_total_cartons", raw_num, label_hint="CARTONS")

        if payload.stated_total_gw is None:
            m_gw = re.search(
                r"\b(?:TOTAL\s*)?(?:GROSS\s*WEIGHT|G\.W\.|GW)\s*[:：]\s*([0-9][0-9.,]*)\s*(KGS?|LBS?|MT|TONS?|G)?\b",
                ln,
                re.IGNORECASE,
            )
            if m_gw:
                raw_num = m_gw.group(1).strip()
                num, _ = _parse_num_and_unit(raw_num)
                if num is not None:
                    payload.stated_total_gw = num
                    payload.gw_unit = _normalize_weight_unit(m_gw.group(2), payload.gw_unit)
                    _bind_field_anchor(payload, doc, "stated_total_gw", raw_num, label_hint="GW")

        if payload.stated_total_nw is None:
            m_nw = re.search(
                r"\b(?:TOTAL\s*)?(?:NET\s*WEIGHT|N\.W\.|NW)\s*[:：]\s*([0-9][0-9.,]*)\s*(KGS?|LBS?|MT|TONS?|G)?\b",
                ln,
                re.IGNORECASE,
            )
            if m_nw:
                raw_num = m_nw.group(1).strip()
                num, _ = _parse_num_and_unit(raw_num)
                if num is not None:
                    payload.stated_total_nw = num
                    payload.nw_unit = _normalize_weight_unit(m_nw.group(2), payload.nw_unit)
                    _bind_field_anchor(payload, doc, "stated_total_nw", raw_num, label_hint="NW")

        if payload.stated_total_cbm is None:
            m_cbm = re.search(
                r"\b(?:TOTAL\s*)?(?:MEASUREMENT|VOLUME|CBM)\s*[:：]\s*([0-9][0-9.,]*)(?:\s*(?:CBM|M3))?\b",
                ln,
                re.IGNORECASE,
            )
            if m_cbm:
                raw_num = m_cbm.group(1).strip()
                num, _ = _parse_num_and_unit(raw_num)
                if num is not None:
                    payload.stated_total_cbm = num
                    _bind_field_anchor(payload, doc, "stated_total_cbm", raw_num, label_hint="CBM")

        if payload.stated_grand_total is None and payload.doc_type in ("CI", "PO"):
            m_gt = re.search(
                r"\b(?:GRAND\s*TOTAL|TOTAL\s*AMOUNT|INVOICE\s*TOTAL)\s*[:：]\s*(?:([A-Z]{3})\s*)?([$€£¥￥]?\s*[0-9][0-9.,]*)",
                ln,
                re.IGNORECASE,
            )
            if m_gt:
                raw_num = m_gt.group(2).strip()
                num, u = _parse_num_and_unit(raw_num)
                if num is not None:
                    payload.stated_grand_total = num
                    curr = (m_gt.group(1) or u or "").upper()
                    if curr in ISO_4217_CODES and payload.currency is None:
                        payload.currency = curr
                    _bind_field_anchor(payload, doc, "stated_grand_total", raw_num, label_hint="TOTAL")


def _extract_meta_pairs_from_pdf(doc: ParsedDocument) -> tuple[dict[str, str], dict[str, SourceAnchor]]:
    meta: dict[str, str] = {}
    anchors: dict[str, SourceAnchor] = {}
    for tbl in doc.tables:
        if tbl.rows and len(tbl.rows[0]) == 2:
            for row in tbl.rows:
                k = " ".join(row[0].raw_text.split()).lower()
                v = " ".join(row[1].raw_text.split()).strip()
                if k and v:
                    meta[k] = v
                    anchors[k] = row[1].anchor
    return meta, anchors


def _parse_num_and_unit(raw: str | None) -> tuple[str | None, str | None]:
    """Parse normalized decimal string and optional unit; rejects Excel error tokens as (None, None)."""
    return extract_numeric_and_unit(raw)


def _row_physical_blocks(doc: ParsedDocument, row: list[TableCell]) -> list[TextBlock]:
    """Return all PDF TextBlocks overlapping a table row's physical page and vertical band, ordered left-to-right."""
    pdf_rects = [c.anchor for c in row if isinstance(c.anchor, PdfNormRect)]
    if not pdf_rects:
        return []
    page = pdf_rects[0].page
    y0 = min(r.y0 for r in pdf_rects) - 0.006
    y1 = max(r.y1 for r in pdf_rects) + 0.006
    blocks: list[TextBlock] = []
    for b in doc.text_blocks:
        if isinstance(b.anchor, PdfNormRect) and b.anchor.page == page:
            ym = (b.anchor.y0 + b.anchor.y1) / 2.0
            if y0 <= ym <= y1:
                blocks.append(b)
    blocks.sort(key=lambda blk: blk.anchor.x0 if isinstance(blk.anchor, PdfNormRect) else 0.0)
    return blocks


def _extract_labelled_numeric_from_row(
    doc: ParsedDocument,
    row: list[TableCell],
    label: str,
    *,
    unit_pattern: str | None = None,
) -> tuple[str | None, str | None, SourceAnchor | None]:
    """Extract a labelled numeric value (e.g. GW:, NW:, CBM:) using physical row word coordinates first.

    Reconstructs numbers split across adjacent PDF words/cell borders and returns the union PdfNormRect
    of the contributing glyph boxes as the exact evidence anchor.
    """
    row_blocks = _row_physical_blocks(doc, row)
    lbl_up = label.upper()
    if row_blocks:
        for i, blk in enumerate(row_blocks):
            tok_up = blk.text.strip().upper()
            matched_inline = re.match(rf"^{re.escape(lbl_up)}\s*:\s*(.+)$", tok_up)
            is_label_tok = tok_up in (lbl_up, f"{lbl_up}:") or tok_up.endswith(f"{lbl_up}:")
            if not (matched_inline or is_label_tok):
                continue

            used_rects: list[PdfNormRect] = []
            if isinstance(blk.anchor, PdfNormRect):
                used_rects.append(blk.anchor)

            val_tokens: list[str] = []
            unit_val: str | None = None
            j = i + 1
            if matched_inline:
                val_tokens.append(matched_inline.group(1))
            elif j < len(row_blocks):
                first_val_blk = row_blocks[j]
                val_tokens.append(first_val_blk.text.strip())
                if isinstance(first_val_blk.anchor, PdfNormRect):
                    used_rects.append(first_val_blk.anchor)
                j += 1

            # Stitch tightly adjacent fragmented numeric blocks (e.g. "6" + ".30" or "1" + "1.10")
            while j < len(row_blocks) and val_tokens:
                nxt = row_blocks[j]
                nxt_txt = nxt.text.strip()
                prev_rect = used_rects[-1] if used_rects else None
                cur_rect = nxt.anchor if isinstance(nxt.anchor, PdfNormRect) else None
                if (
                    prev_rect is not None
                    and cur_rect is not None
                    and (cur_rect.x0 - prev_rect.x1) <= 0.008
                    and re.match(r"^[.,\d]+$", nxt_txt)
                    and re.match(r"^[+-]?[\d.,]+$", val_tokens[-1])
                ):
                    val_tokens.append(nxt_txt)
                    used_rects.append(cur_rect)
                    j += 1
                    continue
                if unit_pattern and re.match(rf"^(?:{unit_pattern})$", nxt_txt, re.IGNORECASE):
                    unit_val = nxt_txt.lower()
                    if cur_rect is not None:
                        used_rects.append(cur_rect)
                break

            combined_num = "".join(val_tokens)
            num_s, parsed_u = _parse_num_and_unit(combined_num)
            if num_s is not None:
                if unit_val is None and parsed_u and unit_pattern and re.match(rf"^(?:{unit_pattern})$", parsed_u, re.IGNORECASE):
                    unit_val = parsed_u.lower()
                return num_s, unit_val, _union_pdf_rects(used_rects)

    # Fallback: reconstructed cell text across row
    summary_txt = " ".join(c.raw_text for c in row if c.raw_text)
    if unit_pattern:
        m = re.search(rf"\b{re.escape(label)}\s*:\s*([(\d.,+-]+)\s*({unit_pattern})?", summary_txt, re.IGNORECASE)
    else:
        m = re.search(rf"\b{re.escape(label)}\s*:\s*([(\d.,+-]+)", summary_txt, re.IGNORECASE)
    if m:
        num_s, _ = _parse_num_and_unit(m.group(1))
        unit_s = m.group(2).lower() if (unit_pattern and m.lastindex and m.lastindex >= 2 and m.group(2)) else None
        fallback_anc = row[2].anchor if len(row) > 2 else row[0].anchor
        return num_s, unit_s, fallback_anc
    return None, None, None


def _detect_header_col_map(headers_low: list[str]) -> tuple[dict[str, int], str, str, str]:
    """Map column header labels to canonical line-item field indices + detected units."""
    col_map: dict[str, int] = {}
    qty_unit = "PCS"
    nw_unit = "kg"
    gw_unit = "kg"

    for c_idx, h in enumerate(headers_low):
        h_clean = " ".join(h.split())
        mu = re.search(r"\(([a-z]+)\)", h_clean)
        if ("line" in h_clean or h_clean in ("#", "no", "no.", "item", "item no")) and "line" not in col_map:
            col_map["line"] = c_idx
        elif ("hs" in h_clean or "tariff" in h_clean or "commodity" in h_clean) and "hs_code" not in col_map:
            col_map["hs_code"] = c_idx
        elif ("desc" in h_clean or "goods" in h_clean or "product" in h_clean or "品名" in h_clean) and "description" not in col_map:
            col_map["description"] = c_idx
        elif ("qty" in h_clean or "quantity" in h_clean or "数量" in h_clean) and "qty" not in col_map:
            col_map["qty"] = c_idx
            if mu:
                qty_unit = mu.group(1).upper()
        elif ("unit price" in h_clean or "u/price" in h_clean or h_clean == "price" or "单价" in h_clean) and "unit_price" not in col_map:
            col_map["unit_price"] = c_idx
        elif ("amount" in h_clean or "total price" in h_clean or "line total" in h_clean or "subtotal" in h_clean or "金额" in h_clean) and "line_total" not in col_map:
            col_map["line_total"] = c_idx
        elif ("carton" in h_clean or "ctn" in h_clean or "pkg" in h_clean or "package" in h_clean or "箱数" in h_clean) and "cartons" not in col_map:
            col_map["cartons"] = c_idx
        elif ("net" in h_clean or h_clean in ("nw", "n.w.", "n.w") or "净重" in h_clean) and "nw" not in col_map:
            col_map["nw"] = c_idx
            if mu and mu.group(1) in ("kg", "kgs", "lb", "lbs", "mt", "g"):
                nw_unit = "lbs" if mu.group(1).startswith("lb") else ("kg" if mu.group(1).startswith("kg") else mu.group(1))
        elif ("gross" in h_clean or h_clean in ("gw", "g.w.", "g.w") or "毛重" in h_clean) and "gw" not in col_map:
            col_map["gw"] = c_idx
            if mu and mu.group(1) in ("kg", "kgs", "lb", "lbs", "mt", "g"):
                gw_unit = "lbs" if mu.group(1).startswith("lb") else ("kg" if mu.group(1).startswith("kg") else mu.group(1))
        elif ("cbm" in h_clean or "vol" in h_clean or "meas" in h_clean or "体积" in h_clean) and "cbm" not in col_map:
            col_map["cbm"] = c_idx
        elif ("curr" in h_clean or "币种" in h_clean) and "currency" not in col_map:
            col_map["currency"] = c_idx

    return col_map, qty_unit, nw_unit, gw_unit


def _find_text_anchor_unique(
    doc: ParsedDocument,
    needle: str,
    used_indices: set[int],
) -> SourceAnchor | None:
    """Find a distinct TextBlock anchor not yet claimed by an earlier borderless item block."""
    n_up = needle.strip().upper()
    if not n_up:
        return None
    for idx, b in enumerate(doc.text_blocks):
        if idx in used_indices:
            continue
        if n_up in b.text.upper():
            used_indices.add(idx)
            return b.anchor
    first = n_up.split()[0]
    for idx, b in enumerate(doc.text_blocks):
        if idx in used_indices:
            continue
        if first in b.text.upper():
            used_indices.add(idx)
            return b.anchor
    return _find_text_anchor(doc, needle)


def _borderless_pdf_fallback(doc: ParsedDocument, payload: TradeDocumentPayload) -> None:
    """Clean fallback for text-based PDFs without ruled table borders (supports single & multi-item blocks)."""
    ft = doc.full_text or ""
    if not ft.strip():
        return
    lines = [ln.strip() for ln in ft.splitlines() if ln.strip()]
    if not lines:
        return

    # Extract header metadata from plain text lines if missing
    meta_patterns = [
        (r"^(?:Shipper|Exporter|Seller)\s*[:：]\s*(.+)$", "shipper"),
        (r"^(?:Consignee|Buyer|Applicant)\s*[:：]\s*(.+)$", "consignee"),
        (r"^(?:Notify\s*Party)\s*[:：]\s*(.+)$", "notify_party"),
        (r"^(?:Port\s*of\s*Loading|POL)\s*[:：]\s*(.+)$", "pol"),
        (r"^(?:Port\s*of\s*Discharge|POD)\s*[:：]\s*(.+)$", "pod"),
        (r"^(?:Incoterms|Trade\s*Terms)\s*[:：]\s*(.+)$", "incoterms"),
        (r"^(?:Currency)\s*[:：]\s*([A-Z]{3})\b", "currency"),
        (r"^(?:Shipping\s*Marks|Marks)\s*[:：]\s*(.+)$", "shipping_marks"),
    ]
    meta_line_indices: set[int] = set()
    for idx_ln, ln in enumerate(lines):
        for pat, attr in meta_patterns:
            m = re.match(pat, ln, re.IGNORECASE)
            if m:
                meta_line_indices.add(idx_ln)
                if getattr(payload, attr) is None:
                    val = m.group(1).strip()
                    setattr(payload, attr, val)
                    a = _find_text_anchor(doc, val)
                    if a:
                        payload.anchors[attr] = a
                break

    if payload.line_items:
        return

    # Pattern 1: Labelled vertical block(s) — loops over ALL repeated Quantity / Unit price / Amount blocks!
    title_noise = {
        "COMMERCIAL INVOICE",
        "INVOICE",
        "PACKING LIST",
        "PROFORMA INVOICE",
        "PURCHASE ORDER",
        "BILL OF LADING",
    }
    used_anchor_indices: set[int] = set()

    def _new_block() -> dict[str, Any]:
        return {
            "desc": None,
            "qty": None,
            "qty_anc": None,
            "qty_u": "PCS",
            "up": None,
            "up_anc": None,
            "amt": None,
            "amt_anc": None,
            "currency": None,
            "ctn": None,
            "ctn_anc": None,
            "nw": None,
            "nw_anc": None,
            "gw": None,
            "gw_anc": None,
            "cbm": None,
            "cbm_anc": None,
            "start_idx": None,
        }

    def _is_valid_block(blk: dict[str, Any]) -> bool:
        return bool(
            (blk["qty"] is not None and (blk["up"] is not None or blk["amt"] is not None))
            or (blk["nw"] is not None and blk["gw"] is not None)
        )

    cur = _new_block()
    pending_desc: str | None = None
    last_flushed_line_idx = -1

    def _flush_current(end_idx: int) -> None:
        nonlocal cur, pending_desc, last_flushed_line_idx
        if not _is_valid_block(cur):
            cur = _new_block()
            return
        desc_val = cur["desc"]
        if desc_val is None and cur["start_idx"] is not None:
            for back_idx in range(cur["start_idx"] - 1, last_flushed_line_idx, -1):
                if back_idx in meta_line_indices:
                    continue
                cand = lines[back_idx]
                if cand.upper() not in title_noise and ":" not in cand and "：" not in cand:
                    desc_val = cand
                    break
        if desc_val is None and pending_desc is not None:
            desc_val = pending_desc
            pending_desc = None

        ancs: dict[str, SourceAnchor] = {}
        row_anc = (
            cur["amt_anc"]
            or cur["qty_anc"]
            or cur["up_anc"]
            or cur["nw_anc"]
            or cur["gw_anc"]
            or _find_text_anchor_unique(doc, desc_val or lines[0], used_anchor_indices)
        )
        if row_anc:
            ancs["row"] = row_anc
        for k_field, k_anc in (
            ("qty", "qty_anc"),
            ("unit_price", "up_anc"),
            ("line_total", "amt_anc"),
            ("cartons", "ctn_anc"),
            ("nw", "nw_anc"),
            ("gw", "gw_anc"),
            ("cbm", "cbm_anc"),
        ):
            if cur[k_anc] is not None:
                ancs[k_field] = cur[k_anc]

        payload.line_items.append(
            LineItem(
                line_no=len(payload.line_items) + 1,
                description=desc_val,
                qty=cur["qty"],
                qty_unit=cur["qty_u"],
                unit_price=cur["up"],
                line_total=cur["amt"],
                currency=cur["currency"] or payload.currency,
                cartons=cur["ctn"],
                nw=cur["nw"],
                gw=cur["gw"],
                cbm=cur["cbm"],
                anchors=ancs,
            )
        )
        last_flushed_line_idx = end_idx
        cur = _new_block()

    for idx_ln, ln in enumerate(lines):
        if idx_ln in meta_line_indices:
            continue
        m_gt = re.match(r"^(?:Grand\s*Total|Total\s*Amount|Invoice\s*Total)\s*[:：]?\s+(.+)$", ln, re.IGNORECASE)
        m_tot_ct = re.match(r"^Total\s*(?:Cartons|Packages|CTNS)\s*[:：]?\s+(.+)$", ln, re.IGNORECASE)
        m_tot_nw = re.match(r"^Total\s*(?:Net\s*Weight|NW)\s*[:：]?\s+(.+)$", ln, re.IGNORECASE)
        m_tot_gw = re.match(r"^Total\s*(?:Gross\s*Weight|GW)\s*[:：]?\s+(.+)$", ln, re.IGNORECASE)
        m_tot_cbm = re.match(r"^Total\s*(?:Volume|CBM|Measurement)\s*[:：]?\s+(.+)$", ln, re.IGNORECASE)

        m_q = re.match(r"^(?:Quantity|Qty)\s*[:：]?\s+(.+)$", ln, re.IGNORECASE)
        m_u = re.match(r"^(?:Unit\s*Price|Price)\s*[:：]?\s+(.+)$", ln, re.IGNORECASE)
        m_a = re.match(r"^(?:Amount|Line\s*Total|Sub\s*Total)\s*[:：]?\s+(.+)$", ln, re.IGNORECASE)
        m_ct = re.match(r"^(?:Cartons|Packages)\s*[:：]?\s+(.+)$", ln, re.IGNORECASE)
        m_nw = re.match(r"^(?:Net\s*Weight|NW)\s*[:：]?\s+(.+)$", ln, re.IGNORECASE)
        m_gw = re.match(r"^(?:Gross\s*Weight|GW)\s*[:：]?\s+(.+)$", ln, re.IGNORECASE)
        m_cbm = re.match(r"^(?:Volume|CBM|Measurement)\s*[:：]?\s+(.+)$", ln, re.IGNORECASE)

        if m_gt:
            if _is_valid_block(cur):
                _flush_current(idx_ln - 1)
            if payload.stated_grand_total is None:
                num, unit = _parse_num_and_unit(m_gt.group(1))
                if num is not None:
                    payload.stated_grand_total = num
                    if unit and unit in ISO_4217_CODES and payload.currency is None:
                        payload.currency = unit
                    a = _find_text_anchor_unique(doc, m_gt.group(1).strip(), used_anchor_indices)
                    if a:
                        payload.anchors["stated_grand_total"] = a
            continue

        if m_tot_ct:
            if _is_valid_block(cur):
                _flush_current(idx_ln - 1)
            if payload.stated_total_cartons is None:
                num, _ = _parse_num_and_unit(m_tot_ct.group(1))
                if num is not None:
                    payload.stated_total_cartons = num
                    a = _find_text_anchor_unique(doc, m_tot_ct.group(1).strip(), used_anchor_indices)
                    if a:
                        payload.anchors["stated_total_cartons"] = a
            continue

        if m_tot_nw:
            if _is_valid_block(cur):
                _flush_current(idx_ln - 1)
            if payload.stated_total_nw is None:
                num, unit = _parse_num_and_unit(m_tot_nw.group(1))
                if num is not None:
                    payload.stated_total_nw = num
                    if unit and unit.lower() in ("kg", "kgs", "lb", "lbs"):
                        payload.nw_unit = "lbs" if unit.lower().startswith("lb") else "kg"
                    a = _find_text_anchor_unique(doc, m_tot_nw.group(1).strip(), used_anchor_indices)
                    if a:
                        payload.anchors["stated_total_nw"] = a
            continue

        if m_tot_gw:
            if _is_valid_block(cur):
                _flush_current(idx_ln - 1)
            if payload.stated_total_gw is None:
                num, unit = _parse_num_and_unit(m_tot_gw.group(1))
                if num is not None:
                    payload.stated_total_gw = num
                    if unit and unit.lower() in ("kg", "kgs", "lb", "lbs"):
                        payload.gw_unit = "lbs" if unit.lower().startswith("lb") else "kg"
                    a = _find_text_anchor_unique(doc, m_tot_gw.group(1).strip(), used_anchor_indices)
                    if a:
                        payload.anchors["stated_total_gw"] = a
            continue

        if m_tot_cbm:
            if _is_valid_block(cur):
                _flush_current(idx_ln - 1)
            if payload.stated_total_cbm is None:
                num, _ = _parse_num_and_unit(m_tot_cbm.group(1))
                if num is not None:
                    payload.stated_total_cbm = num
                    a = _find_text_anchor_unique(doc, m_tot_cbm.group(1).strip(), used_anchor_indices)
                    if a:
                        payload.anchors["stated_total_cbm"] = a
            continue

        if m_q:
            num, unit = _parse_num_and_unit(m_q.group(1))
            if num is not None:
                if cur["qty"] is not None:
                    _flush_current(idx_ln - 1)
                if cur["desc"] is None and pending_desc is not None:
                    cur["desc"] = pending_desc
                    pending_desc = None
                cur["qty"] = num
                if unit and unit not in ISO_4217_CODES:
                    cur["qty_u"] = unit
                cur["qty_anc"] = _find_text_anchor_unique(doc, m_q.group(1).strip(), used_anchor_indices)
                if cur["start_idx"] is None:
                    cur["start_idx"] = idx_ln
        elif m_u:
            num, unit = _parse_num_and_unit(m_u.group(1))
            if num is not None:
                if cur["up"] is not None:
                    _flush_current(idx_ln - 1)
                if cur["desc"] is None and pending_desc is not None:
                    cur["desc"] = pending_desc
                    pending_desc = None
                cur["up"] = num
                if unit and unit in ISO_4217_CODES:
                    cur["currency"] = cur["currency"] or unit
                    if payload.currency is None:
                        payload.currency = unit
                cur["up_anc"] = _find_text_anchor_unique(doc, m_u.group(1).strip(), used_anchor_indices)
                if cur["start_idx"] is None:
                    cur["start_idx"] = idx_ln
        elif m_a:
            num, unit = _parse_num_and_unit(m_a.group(1))
            if num is not None:
                if cur["amt"] is not None:
                    _flush_current(idx_ln - 1)
                if cur["desc"] is None and pending_desc is not None:
                    cur["desc"] = pending_desc
                    pending_desc = None
                cur["amt"] = num
                if unit and unit in ISO_4217_CODES:
                    cur["currency"] = cur["currency"] or unit
                    if payload.currency is None:
                        payload.currency = unit
                cur["amt_anc"] = _find_text_anchor_unique(doc, m_a.group(1).strip(), used_anchor_indices)
                if cur["start_idx"] is None:
                    cur["start_idx"] = idx_ln
        elif m_ct:
            num, _ = _parse_num_and_unit(m_ct.group(1))
            if num is not None:
                if cur["ctn"] is not None:
                    _flush_current(idx_ln - 1)
                cur["ctn"] = num
                cur["ctn_anc"] = _find_text_anchor_unique(doc, m_ct.group(1).strip(), used_anchor_indices)
                if cur["start_idx"] is None:
                    cur["start_idx"] = idx_ln
        elif m_nw:
            num, unit = _parse_num_and_unit(m_nw.group(1))
            if num is not None:
                if cur["nw"] is not None:
                    _flush_current(idx_ln - 1)
                cur["nw"] = num
                if unit and unit.lower() in ("kg", "kgs", "lb", "lbs"):
                    payload.nw_unit = "lbs" if unit.lower().startswith("lb") else "kg"
                cur["nw_anc"] = _find_text_anchor_unique(doc, m_nw.group(1).strip(), used_anchor_indices)
                if cur["start_idx"] is None:
                    cur["start_idx"] = idx_ln
        elif m_gw:
            num, unit = _parse_num_and_unit(m_gw.group(1))
            if num is not None:
                if cur["gw"] is not None:
                    _flush_current(idx_ln - 1)
                cur["gw"] = num
                if unit and unit.lower() in ("kg", "kgs", "lb", "lbs"):
                    payload.gw_unit = "lbs" if unit.lower().startswith("lb") else "kg"
                cur["gw_anc"] = _find_text_anchor_unique(doc, m_gw.group(1).strip(), used_anchor_indices)
                if cur["start_idx"] is None:
                    cur["start_idx"] = idx_ln
        elif m_cbm:
            num, _ = _parse_num_and_unit(m_cbm.group(1))
            if num is not None:
                if cur["cbm"] is not None:
                    _flush_current(idx_ln - 1)
                cur["cbm"] = num
                cur["cbm_anc"] = _find_text_anchor_unique(doc, m_cbm.group(1).strip(), used_anchor_indices)
                if cur["start_idx"] is None:
                    cur["start_idx"] = idx_ln
        else:
            # Non-label descriptive line (e.g. "Product A", "Product B", "Wooden table")
            if ln.upper() not in title_noise and ":" not in ln and "：" not in ln and any(ch.isalpha() for ch in ln):
                if _is_valid_block(cur):
                    _flush_current(idx_ln - 1)
                pending_desc = ln

    _flush_current(len(lines) - 1)

    if len(payload.line_items) == 1:
        sole = payload.line_items[0]
        if sole.cartons and payload.stated_total_cartons is None:
            payload.stated_total_cartons = sole.cartons
            if sole.anchors.get("cartons"):
                payload.anchors["stated_total_cartons"] = sole.anchors["cartons"]
        if sole.nw and payload.stated_total_nw is None:
            payload.stated_total_nw = sole.nw
            if sole.anchors.get("nw"):
                payload.anchors["stated_total_nw"] = sole.anchors["nw"]
        if sole.gw and payload.stated_total_gw is None:
            payload.stated_total_gw = sole.gw
            if sole.anchors.get("gw"):
                payload.anchors["stated_total_gw"] = sole.anchors["gw"]
        if sole.cbm and payload.stated_total_cbm is None:
            payload.stated_total_cbm = sole.cbm
            if sole.anchors.get("cbm"):
                payload.anchors["stated_total_cbm"] = sole.anchors["cbm"]


def _map_pdf_commercial_doc(doc: ParsedDocument, doc_type: DocType = "CI") -> TradeDocumentPayload:
    """Format-independent PDF mapper for CI, PDF Packing Lists, and PDF Purchase Orders."""
    meta, m_anc = _extract_meta_pairs_from_pdf(doc)
    ft = doc.full_text
    payload = TradeDocumentPayload(
        doc_type=doc_type,
        parse_tier=doc.parse_tier,
        filename=doc.filename,
        package_unit="CTNS" if doc_type == "PL" else None,
    )

    m_inv = re.search(r"(?:Invoice|PO|Order)\s*No\s*[:：]\s*([^\s]+)", ft, re.IGNORECASE)
    if m_inv:
        payload.invoice_no = m_inv.group(1).strip()
        a = _find_text_anchor(doc, payload.invoice_no)
        if a:
            payload.anchors["invoice_no"] = a

    m_dt = re.search(r"(?:Invoice|Order)\s*Date\s*[:：]\s*([0-9A-Za-z\-/]+(?:\s+[A-Za-z]{3,9}\s+\d{4})?)", ft, re.IGNORECASE)
    if m_dt:
        payload.invoice_date = m_dt.group(1).strip()
        a = _find_text_anchor(doc, payload.invoice_date)
        if a:
            payload.anchors["invoice_date"] = a

    m_pdt = re.search(r"Packing\s*Date\s*[:：]\s*([0-9A-Za-z\-/]+(?:\s+[A-Za-z]{3,9}\s+\d{4})?)", ft, re.IGNORECASE)
    if m_pdt:
        payload.packing_date = m_pdt.group(1).strip()
        a = _find_text_anchor(doc, payload.packing_date)
        if a:
            payload.anchors["packing_date"] = a

    m_lc = re.search(r"L/C\s*No\s*[:：]\s*([^\s]+)", ft, re.IGNORECASE)
    if m_lc and m_lc.group(1).strip().upper() not in ("N/A", "NONE", "-"):
        payload.lc_no = m_lc.group(1).strip()
        a = _find_text_anchor(doc, payload.lc_no)
        if a:
            payload.anchors["lc_no"] = a

    key_map = [
        ("shipper", "shipper"),
        ("exporter", "shipper"),
        ("seller", "shipper"),
        ("consignee", "consignee"),
        ("buyer", "consignee"),
        ("notify", "notify_party"),
        ("loading", "pol"),
        ("discharge", "pod"),
        ("incoterms", "incoterms"),
        ("trade terms", "incoterms"),
        ("freight", "freight_terms"),
        ("currency", "currency"),
        ("marks", "shipping_marks"),
        ("invoice no", "invoice_no"),
        ("po no", "invoice_no"),
        ("packing date", "packing_date"),
        ("invoice date", "invoice_date"),
        ("l/c no", "lc_no"),
    ]
    for k, v in meta.items():
        if "charges" in k or "freight charge" in k or "surcharge" in k:
            num, _ = _parse_num_and_unit(v)
            if num is not None:
                payload.charges = num
                if k in m_anc:
                    payload.anchors["charges"] = m_anc[k]
            continue
        if "discount" in k:
            num, _ = _parse_num_and_unit(v)
            if num is not None:
                payload.discounts = num
                if k in m_anc:
                    payload.anchors["discounts"] = m_anc[k]
            continue
        for needle, attr in key_map:
            if needle in k and getattr(payload, attr) is None:
                if attr == "lc_no" and v.upper() in ("N/A", "NONE", "-"):
                    continue
                setattr(payload, attr, v)
                if k in m_anc:
                    payload.anchors[attr] = m_anc[k]

    # Line items table (multi-column >= 4 cols)
    for tbl in doc.tables:
        if not (tbl.rows and len(tbl.rows[0]) >= 4):
            continue
        headers_low = [h.lower() for h in tbl.headers]
        col_map, qty_unit, nw_unit, gw_unit = _detect_header_col_map(headers_low)
        payload.nw_unit = nw_unit
        payload.gw_unit = gw_unit

        # Infer currency from header such as "Amount (USD)" if not already in meta
        if payload.currency is None:
            for h in tbl.headers:
                mc = re.search(r"\(([A-Z]{3})\)", h.upper())
                if mc and mc.group(1) in ISO_4217_CODES:
                    payload.currency = mc.group(1)
                    break

        # Fallback positional mapping when standard 7-col CI has no parsed headers
        ncols = len(tbl.rows[0])
        if not col_map and ncols >= 7:
            if doc_type == "PL":
                col_map = {"line": 0, "hs_code": 1, "description": 2, "qty": 3, "cartons": 4, "nw": 5, "gw": 6}
                if ncols >= 8:
                    col_map["cbm"] = 7
            else:
                col_map = {"line": 0, "hs_code": 1, "description": 2, "qty": 3, "unit_price": 4, "line_total": 5, "cartons": 6}

        if not any(k in col_map for k in ("qty", "unit_price", "line_total", "cartons", "nw", "gw", "cbm")):
            continue

        for idx, row in enumerate(tbl.rows, start=1):
            first_txt = row[0].raw_text.strip().upper()
            if first_txt.startswith(("TOTAL", "GRAND TOTAL", "SUBTOTAL")):
                # Extract labelled totals (GW:, NW:, CBM:) from physical row words + union bbox (P0-01)
                gw_num, gw_u, gw_anc = _extract_labelled_numeric_from_row(doc, row, "GW", unit_pattern=r"kg|kgs|lb|lbs")
                nw_num, nw_u, nw_anc = _extract_labelled_numeric_from_row(doc, row, "NW", unit_pattern=r"kg|kgs|lb|lbs")
                cbm_num, _, cbm_anc = _extract_labelled_numeric_from_row(doc, row, "CBM")

                if gw_num is not None:
                    payload.stated_total_gw = gw_num
                    payload.gw_unit = "lbs" if (gw_u and gw_u.startswith("lb")) else (gw_u or payload.gw_unit)
                    if gw_anc:
                        payload.anchors["stated_total_gw"] = gw_anc
                elif "gw" in col_map and col_map["gw"] < len(row):
                    v_gw, _ = _parse_num_and_unit(row[col_map["gw"]].raw_text)
                    if v_gw is not None:
                        payload.stated_total_gw = v_gw
                        payload.anchors["stated_total_gw"] = row[col_map["gw"]].anchor

                if nw_num is not None:
                    payload.stated_total_nw = nw_num
                    payload.nw_unit = "lbs" if (nw_u and nw_u.startswith("lb")) else (nw_u or payload.nw_unit)
                    if nw_anc:
                        payload.anchors["stated_total_nw"] = nw_anc
                elif "nw" in col_map and col_map["nw"] < len(row):
                    v_nw, _ = _parse_num_and_unit(row[col_map["nw"]].raw_text)
                    if v_nw is not None:
                        payload.stated_total_nw = v_nw
                        payload.anchors["stated_total_nw"] = row[col_map["nw"]].anchor

                if cbm_num is not None:
                    payload.stated_total_cbm = cbm_num
                    if cbm_anc:
                        payload.anchors["stated_total_cbm"] = cbm_anc
                elif "cbm" in col_map and col_map["cbm"] < len(row):
                    v_cbm, _ = _parse_num_and_unit(row[col_map["cbm"]].raw_text)
                    if v_cbm is not None:
                        payload.stated_total_cbm = v_cbm
                        payload.anchors["stated_total_cbm"] = row[col_map["cbm"]].anchor

                if "line_total" in col_map and col_map["line_total"] < len(row):
                    gt_v, _ = _parse_num_and_unit(row[col_map["line_total"]].raw_text)
                    if gt_v is not None:
                        payload.stated_grand_total = gt_v
                        payload.anchors["stated_grand_total"] = row[col_map["line_total"]].anchor
                if "cartons" in col_map and col_map["cartons"] < len(row):
                    ct_v, ct_u = _parse_num_and_unit(row[col_map["cartons"]].raw_text)
                    if ct_v is not None:
                        payload.stated_total_cartons = ct_v
                        payload.package_unit = ct_u or payload.package_unit or "CTNS"
                        payload.anchors["stated_total_cartons"] = row[col_map["cartons"]].anchor
                continue

            def _cell(key: str) -> TableCell | None:
                ci_i = col_map.get(key)
                return row[ci_i] if (ci_i is not None and ci_i < len(row)) else None

            l_cell = _cell("line")
            line_no = (
                int(re.sub(r"[^0-9]", "", l_cell.raw_text) or str(len(payload.line_items) + 1))
                if l_cell
                else (len(payload.line_items) + 1)
            )
            qty_v, qty_u_row = _parse_num_and_unit(_cell("qty").raw_text) if _cell("qty") else (None, None)
            up_v, _ = _parse_num_and_unit(_cell("unit_price").raw_text) if _cell("unit_price") else (None, None)
            lt_v, _ = _parse_num_and_unit(_cell("line_total").raw_text) if _cell("line_total") else (None, None)
            ct_v, _ = _parse_num_and_unit(_cell("cartons").raw_text) if _cell("cartons") else (None, None)
            nw_v, _ = _parse_num_and_unit(_cell("nw").raw_text) if _cell("nw") else (None, None)
            gw_v, _ = _parse_num_and_unit(_cell("gw").raw_text) if _cell("gw") else (None, None)
            cbm_v, _ = _parse_num_and_unit(_cell("cbm").raw_text) if _cell("cbm") else (None, None)
            row_curr = (_cell("currency").raw_text.strip().upper() if (_cell("currency") and _cell("currency").raw_text.strip()) else payload.currency)

            anc_dict: dict[str, SourceAnchor] = {"row": row[0].anchor}
            for k in ("hs_code", "description", "qty", "unit_price", "line_total", "cartons", "nw", "gw", "cbm"):
                c = _cell(k)
                if c is not None:
                    anc_dict[k] = c.anchor

            payload.line_items.append(
                LineItem(
                    line_no=line_no,
                    hs_code=_cell("hs_code").raw_text.strip() or None if _cell("hs_code") else None,
                    description=" ".join(_cell("description").raw_text.split()) or None if _cell("description") else None,
                    qty=qty_v,
                    qty_unit=(qty_u_row if (qty_u_row and qty_u_row not in ISO_4217_CODES) else qty_unit),
                    unit_price=up_v,
                    line_total=lt_v,
                    currency=row_curr,
                    cartons=ct_v,
                    nw=nw_v,
                    gw=gw_v,
                    cbm=cbm_v,
                    anchors=anc_dict,
                )
            )

    # Borderless text fallback if ruled tables yielded 0 line items
    if not payload.line_items:
        _borderless_pdf_fallback(doc, payload)
    _inline_kv_ocr_fallback(doc, payload)

    if doc_type == "PO" and payload.stated_grand_total and not payload.max_amount:
        payload.max_amount = payload.stated_grand_total
        if "stated_grand_total" in payload.anchors:
            payload.anchors["max_amount"] = payload.anchors["stated_grand_total"]

    return payload


def _map_ci_pdf(doc: ParsedDocument) -> TradeDocumentPayload:
    return _map_pdf_commercial_doc(doc, doc_type="CI")


def _map_excel_trade_doc(doc: ParsedDocument, doc_type: DocType = "PL") -> TradeDocumentPayload:
    """Format-independent Excel mapper supporting Packing Lists, Commercial Invoices, and Purchase Orders."""
    payload = TradeDocumentPayload(
        doc_type=doc_type,
        parse_tier=doc.parse_tier,
        filename=doc.filename,
        package_unit="CTNS" if doc_type == "PL" else None,
    )
    if not doc.tables:
        return payload

    tbl: TableGrid = doc.tables[0]
    header_row_idx: int | None = None
    col_map: dict[str, int] = {}
    qty_unit = "PCS"

    for r_idx, row in enumerate(tbl.rows):
        texts = [c.raw_text.strip() for c in row]
        lows = [t.lower() for t in texts]

        # Detect header row for line items (supports CI, PL, and PO spreadsheets)
        if header_row_idx is None:
            has_desc_or_hs = any("hs" in t or "desc" in t or "goods" in t or "product" in t or "品名" in t for t in lows)
            has_metric = any(
                any(kw in t for kw in ("carton", "ctn", "qty", "quantity", "unit price", "amount", "net", "gross", "cbm", "单价", "金额", "数量"))
                for t in lows
            )
            if has_desc_or_hs and has_metric:
                header_row_idx = r_idx
                col_map, qty_unit, nw_u, gw_u = _detect_header_col_map(lows)
                payload.nw_unit = nw_u
                payload.gw_unit = gw_u
                if payload.currency is None:
                    for t_raw in texts:
                        mc = re.search(r"\(([A-Z]{3})\)", t_raw.upper())
                        if mc and mc.group(1) in ISO_4217_CODES:
                            payload.currency = mc.group(1)
                            break
                continue

        if header_row_idx is None:
            # Parse key-value metadata cells in top rows
            for c_idx, cell in enumerate(row):
                k = cell.raw_text.strip().lower()
                val_cell: TableCell | None = row[c_idx + 1] if c_idx + 1 < len(row) else None
                if not k or val_cell is None or not val_cell.raw_text.strip():
                    continue
                v = val_cell.raw_text.strip()
                if "invoice no" in k or "po no" in k or "order no" in k:
                    payload.invoice_no = v
                    payload.anchors["invoice_no"] = val_cell.anchor
                elif "invoice date" in k or "order date" in k:
                    payload.invoice_date = v
                    payload.anchors["invoice_date"] = val_cell.anchor
                elif "packing date" in k or k == "date":
                    if doc_type == "CI":
                        payload.invoice_date = payload.invoice_date or v
                        payload.anchors["invoice_date"] = val_cell.anchor
                    else:
                        payload.packing_date = v
                        payload.anchors["packing_date"] = val_cell.anchor
                elif "shipper" in k or "exporter" in k or "seller" in k:
                    payload.shipper = v
                    payload.anchors["shipper"] = val_cell.anchor
                elif "consignee" in k or "buyer" in k:
                    payload.consignee = v
                    payload.anchors["consignee"] = val_cell.anchor
                elif "notify" in k:
                    payload.notify_party = v
                    payload.anchors["notify_party"] = val_cell.anchor
                elif "port of loading" in k or k == "pol":
                    payload.pol = v
                    payload.anchors["pol"] = val_cell.anchor
                elif "port of discharge" in k or k == "pod":
                    payload.pod = v
                    payload.anchors["pod"] = val_cell.anchor
                elif "incoterms" in k or "trade terms" in k:
                    payload.incoterms = v
                    payload.anchors["incoterms"] = val_cell.anchor
                elif "freight" in k:
                    payload.freight_terms = v
                    payload.anchors["freight_terms"] = val_cell.anchor
                elif "currency" in k:
                    payload.currency = v.upper()
                    payload.anchors["currency"] = val_cell.anchor
                elif "l/c" in k:
                    if v.upper() not in ("N/A", "NONE", "-"):
                        payload.lc_no = v
                        payload.anchors["lc_no"] = val_cell.anchor
                elif "marks" in k:
                    payload.shipping_marks = v
                    payload.anchors["shipping_marks"] = val_cell.anchor
                elif "charge" in k or "surcharge" in k:
                    num, _ = _parse_num_and_unit(v)
                    if num is not None:
                        payload.charges = num
                        payload.anchors["charges"] = val_cell.anchor
                elif "discount" in k:
                    num, _ = _parse_num_and_unit(v)
                    if num is not None:
                        payload.discounts = num
                        payload.anchors["discounts"] = val_cell.anchor
        else:
            # Data or TOTAL row
            first_up = texts[0].upper() if texts else ""
            if first_up.startswith(("TOTAL", "GRAND TOTAL", "合计", "总计")):
                if "line_total" in col_map and col_map["line_total"] < len(row):
                    gt_cell = row[col_map["line_total"]]
                    gt_v, gt_u = _parse_num_and_unit(gt_cell.raw_text)
                    payload.stated_grand_total = gt_v
                    if gt_u and gt_u in ISO_4217_CODES and payload.currency is None:
                        payload.currency = gt_u
                    payload.anchors["stated_grand_total"] = gt_cell.anchor
                if "cartons" in col_map and col_map["cartons"] < len(row):
                    c_cell = row[col_map["cartons"]]
                    payload.stated_total_cartons, ct_u = _parse_num_and_unit(c_cell.raw_text)
                    payload.package_unit = ct_u or payload.package_unit or "CTNS"
                    payload.anchors["stated_total_cartons"] = c_cell.anchor
                if "nw" in col_map and col_map["nw"] < len(row):
                    nw_cell = row[col_map["nw"]]
                    payload.stated_total_nw, _ = _parse_num_and_unit(nw_cell.raw_text)
                    payload.anchors["stated_total_nw"] = nw_cell.anchor
                if "gw" in col_map and col_map["gw"] < len(row):
                    gw_cell = row[col_map["gw"]]
                    payload.stated_total_gw, _ = _parse_num_and_unit(gw_cell.raw_text)
                    payload.anchors["stated_total_gw"] = gw_cell.anchor
                if "cbm" in col_map and col_map["cbm"] < len(row):
                    cbm_cell = row[col_map["cbm"]]
                    payload.stated_total_cbm, _ = _parse_num_and_unit(cbm_cell.raw_text)
                    payload.anchors["stated_total_cbm"] = cbm_cell.anchor
                continue

            if not any(texts):
                continue

            def _cell(key: str) -> TableCell | None:
                ci_idx = col_map.get(key)
                return row[ci_idx] if (ci_idx is not None and ci_idx < len(row)) else None

            l_cell = _cell("line")
            line_no = (
                int(re.sub(r"[^0-9]", "", l_cell.raw_text) or str(len(payload.line_items) + 1))
                if l_cell
                else (len(payload.line_items) + 1)
            )
            anc_dict: dict[str, SourceAnchor] = {"row": row[0].anchor}
            for k in ("hs_code", "description", "qty", "unit_price", "line_total", "cartons", "nw", "gw", "cbm"):
                c = _cell(k)
                if c is not None:
                    anc_dict[k] = c.anchor

            def _num_from(key: str) -> str | None:
                c = _cell(key)
                if c is None:
                    return None
                if c.cell_error or is_spreadsheet_error(c.raw_text):
                    return None
                return _parse_num_and_unit(c.raw_text)[0]

            row_curr = (
                _cell("currency").raw_text.strip().upper()
                if (_cell("currency") and _cell("currency").raw_text.strip())
                else payload.currency
            )
            payload.line_items.append(
                LineItem(
                    line_no=line_no,
                    hs_code=_cell("hs_code").raw_text.strip() or None if _cell("hs_code") else None,
                    description=_cell("description").raw_text.strip() or None if _cell("description") else None,
                    qty=_num_from("qty"),
                    qty_unit=qty_unit,
                    unit_price=_num_from("unit_price"),
                    line_total=_num_from("line_total"),
                    currency=row_curr,
                    cartons=_num_from("cartons"),
                    nw=_num_from("nw"),
                    gw=_num_from("gw"),
                    cbm=_num_from("cbm"),
                    anchors=anc_dict,
                )
            )

    if doc_type == "PO" and payload.stated_grand_total and not payload.max_amount:
        payload.max_amount = payload.stated_grand_total
        if "stated_grand_total" in payload.anchors:
            payload.anchors["max_amount"] = payload.anchors["stated_grand_total"]

    return payload


def _map_pl_excel(doc: ParsedDocument) -> TradeDocumentPayload:
    return _map_excel_trade_doc(doc, doc_type="PL")


def _map_bl_pdf(doc: ParsedDocument) -> TradeDocumentPayload:
    meta, m_anc = _extract_meta_pairs_from_pdf(doc)
    ft = doc.full_text
    payload = TradeDocumentPayload(
        doc_type="BL",
        parse_tier=doc.parse_tier,
        filename=doc.filename,
    )

    m_bl = re.search(r"B/L\s*No\s*[:：]\s*([^\s]+)", ft, re.IGNORECASE)
    if m_bl:
        payload.bl_no = m_bl.group(1).strip()
        a = _find_text_anchor(doc, payload.bl_no)
        if a:
            payload.anchors["bl_no"] = a

    m_inv = re.search(r"Invoice\s*No\s*[:：]\s*([^\s,;]+)", ft, re.IGNORECASE)
    if m_inv:
        payload.invoice_no = m_inv.group(1).strip()
        a = _find_text_anchor(doc, payload.invoice_no)
        if a:
            payload.anchors["invoice_no"] = a

    m_ob = re.search(r"On\s*Board\s*Date\s*[:：]\s*([0-9A-Za-z\-/]+(?:\s+[A-Za-z]{3,9}\s+\d{4})?)", ft, re.IGNORECASE)
    if m_ob:
        payload.on_board_date = m_ob.group(1).strip()
        a = _find_text_anchor(doc, payload.on_board_date)
        if a:
            payload.anchors["on_board_date"] = a

    m_is = re.search(r"Issue\s*Date\s*[:：]\s*([0-9A-Za-z\-/]+(?:\s+[A-Za-z]{3,9}\s+\d{4})?)", ft, re.IGNORECASE)
    if m_is:
        payload.issue_date = m_is.group(1).strip()
        a = _find_text_anchor(doc, payload.issue_date)
        if a:
            payload.anchors["issue_date"] = a

    for k, v in meta.items():
        anc = m_anc.get(k)
        if "shipper" in k:
            payload.shipper = v
            if anc:
                payload.anchors["shipper"] = anc
        elif "consignee" in k:
            payload.consignee = v
            if anc:
                payload.anchors["consignee"] = anc
        elif "notify" in k:
            payload.notify_party = v
            if anc:
                payload.anchors["notify_party"] = anc
        elif "loading" in k:
            payload.pol = v
            if anc:
                payload.anchors["pol"] = anc
        elif "discharge" in k:
            payload.pod = v
            if anc:
                payload.anchors["pod"] = anc
        elif "invoice" in k and payload.invoice_no is None:
            payload.invoice_no = v
            if anc:
                payload.anchors["invoice_no"] = anc
        elif "freight" in k or "incoterms" in k:
            parts = [p.strip() for p in v.split("/")]
            for p in parts:
                if "FREIGHT" in p.upper() or "PREPAID" in p.upper() or "COLLECT" in p.upper():
                    payload.freight_terms = p
                    if anc:
                        payload.anchors["freight_terms"] = anc
                else:
                    payload.incoterms = p
                    if anc:
                        payload.anchors["incoterms"] = anc
        elif "l/c" in k:
            if v.upper() not in ("N/A", "NONE", "-"):
                payload.lc_no = v
                if anc:
                    payload.anchors["lc_no"] = anc
        elif "marks" in k:
            payload.shipping_marks = v
            if anc:
                payload.anchors["shipping_marks"] = anc
        elif "description" in k:
            payload.goods_summary = v
            if anc:
                payload.anchors["goods_summary"] = anc
        elif "package" in k or "carton" in k:
            num, unit = _parse_num_and_unit(v)
            payload.stated_total_cartons = num
            payload.package_unit = unit or "CTNS"
            if anc:
                payload.anchors["stated_total_cartons"] = anc
        elif "gross weight" in k:
            num, unit = _parse_num_and_unit(v)
            payload.stated_total_gw = num
            payload.gw_unit = (unit or "kg").lower()
            if anc:
                payload.anchors["stated_total_gw"] = anc
        elif "net weight" in k:
            num, unit = _parse_num_and_unit(v)
            payload.stated_total_nw = num
            payload.nw_unit = (unit or "kg").lower()
            if anc:
                payload.anchors["stated_total_nw"] = anc
        elif "measurement" in k or "cbm" in k or "volume" in k:
            num, _ = _parse_num_and_unit(v)
            payload.stated_total_cbm = num
            if anc:
                payload.anchors["stated_total_cbm"] = anc

    _inline_kv_ocr_fallback(doc, payload)
    return payload


def _map_lc_pdf(doc: ParsedDocument) -> TradeDocumentPayload:
    meta, m_anc = _extract_meta_pairs_from_pdf(doc)
    payload = TradeDocumentPayload(
        doc_type="LC",
        parse_tier=doc.parse_tier,
        filename=doc.filename,
    )
    for k, v in meta.items():
        anc = m_anc.get(k)
        if "credit number" in k or k.startswith("20 "):
            payload.lc_no = v
            if anc:
                payload.anchors["lc_no"] = anc
        elif "expiry" in k or k.startswith("31d"):
            payload.expiry_date = v
            if anc:
                payload.anchors["expiry_date"] = anc
        elif "applicant" in k or k.startswith("50 "):
            payload.consignee = v
            if anc:
                payload.anchors["consignee"] = anc
        elif "beneficiary" in k or k.startswith("59 "):
            payload.shipper = v
            if anc:
                payload.anchors["shipper"] = anc
        elif "currency" in k or "32b" in k:
            # Handle "USD 100,000.00", "USD100,000.00", "EUR 100.000,00 ABOUT"
            m = re.search(r"([A-Z]{3})\s*([0-9][0-9.,]*)", v.upper())
            if m:
                payload.currency = m.group(1)
                num_s, _ = _parse_num_and_unit(m.group(2))
                payload.max_amount = num_s
                if anc:
                    payload.anchors["currency"] = anc
                    payload.anchors["max_amount"] = anc
            if "ABOUT" in v.upper():
                payload.lc_about = True
        elif "44e" in k or "loading" in k:
            payload.pol = v
            if anc:
                payload.anchors["pol"] = anc
        elif "44f" in k or "discharge" in k:
            payload.pod = v
            if anc:
                payload.anchors["pod"] = anc
        elif "44c" in k or "latest" in k:
            payload.latest_shipment_date = v
            if anc:
                payload.anchors["latest_shipment_date"] = anc
        elif "45a" in k or "trade terms" in k or "incoterms" in k:
            payload.incoterms = v
            if anc:
                payload.anchors["incoterms"] = anc
        elif "48 " in k or "presentation" in k:
            m = re.search(r"(\d+)\s*DAY", v.upper())
            if m:
                payload.presentation_days = int(m.group(1))

    _inline_kv_ocr_fallback(doc, payload)
    return payload


def _count_candidate_commercial_rows(
    payload: TradeDocumentPayload,
    doc: ParsedDocument | None,
) -> int:
    """Count candidate commercial line blocks independently of extracted_rows (Counterexample 2.2)."""
    extracted = len(payload.line_items)
    if doc is None or payload.doc_type not in ("CI", "PL", "PO"):
        return extracted

    cand = extracted
    ft = doc.full_text or ""
    if ft.strip():
        lines = [ln.strip() for ln in ft.splitlines() if ln.strip()]
        qty_cues = sum(1 for ln in lines if re.match(r"^(?:Quantity|Qty)\s*[:：]?\s+\S", ln, re.IGNORECASE))
        price_cues = sum(1 for ln in lines if re.match(r"^(?:Unit\s*Price|Price)\s*[:：]?\s+\S", ln, re.IGNORECASE))
        amt_cues = sum(1 for ln in lines if re.match(r"^(?:Amount|Line\s*Total)\s*[:：]?\s+\S", ln, re.IGNORECASE))
        nw_cues = sum(1 for ln in lines if re.match(r"^(?:Net\s*Weight|NW)\s*[:：]?\s+\S", ln, re.IGNORECASE))
        gw_cues = sum(1 for ln in lines if re.match(r"^(?:Gross\s*Weight|GW)\s*[:：]?\s+\S", ln, re.IGNORECASE))
        cand = max(cand, qty_cues, price_cues, amt_cues, nw_cues, gw_cues)

    if extracted == 0 and doc.tables:
        unmapped_rows = 0
        for tbl in doc.tables:
            if not tbl.rows or len(tbl.rows[0]) < 3:
                continue
            for r in tbl.rows:
                first_txt = " ".join(c.raw_text.split()).lower() if r else ""
                if first_txt.startswith(("total", "grand total", "subtotal", "合计", "总计")):
                    continue
                if any(_parse_num_and_unit(c.raw_text)[0] is not None for c in r):
                    unmapped_rows += 1
        cand = max(cand, unmapped_rows)

    return cand


def compute_document_coverage(
    payload: TradeDocumentPayload,
    doc: ParsedDocument | None = None,
) -> DocumentCoverage:
    """Compute explicit extraction coverage so unreadable or partially parsed documents never silently PASS."""
    cell_errors: list[dict[str, Any]] = []
    if doc is not None:
        raw_errs = doc.metadata.get("cell_errors")
        if isinstance(raw_errs, list):
            cell_errors = list(raw_errs)

    present: list[str] = []
    missing: list[str] = []
    extracted_rows = len(payload.line_items)
    total_candidate_rows = _count_candidate_commercial_rows(payload, doc)
    incomplete_rows = 0
    unrecognized_layout = False

    if payload.doc_type == "CI":
        checks = [
            ("line_items", extracted_rows > 0),
            ("stated_grand_total", payload.stated_grand_total is not None),
            ("currency", bool(payload.currency)),
            ("consignee", bool(payload.consignee)),
            ("shipper", bool(payload.shipper)),
        ]
        for fname, ok in checks:
            (present if ok else missing).append(fname)
        for it in payload.line_items:
            if it.qty is None or it.unit_price is None or it.line_total is None:
                incomplete_rows += 1
        has_any_core = (
            extracted_rows > 0
            or payload.stated_grand_total is not None
            or payload.stated_total_cartons is not None
            or payload.stated_total_gw is not None
            or payload.stated_total_nw is not None
            or payload.stated_total_cbm is not None
            or bool(payload.currency)
            or bool(payload.consignee)
            or bool(payload.shipper)
            or bool(payload.incoterms)
            or bool(payload.invoice_date)
        )
        # An uploaded CI PDF/Excel with zero extracted rows AND zero monetary/weight/package totals is unreadable
        if doc is not None and extracted_rows == 0 and payload.stated_grand_total is None and payload.stated_total_gw is None and payload.stated_total_cartons is None:
            unrecognized_layout = True
        elif not has_any_core:
            unrecognized_layout = True

    elif payload.doc_type == "PL":
        checks = [
            ("line_items", extracted_rows > 0),
            ("stated_total_cartons", payload.stated_total_cartons is not None),
            ("stated_total_gw", payload.stated_total_gw is not None),
            ("stated_total_nw", payload.stated_total_nw is not None),
        ]
        for fname, ok in checks:
            (present if ok else missing).append(fname)
        for it in payload.line_items:
            if it.cartons is None and it.nw is None and it.gw is None:
                incomplete_rows += 1
        has_any_core = (
            extracted_rows > 0
            or payload.stated_total_cartons is not None
            or payload.stated_total_gw is not None
            or payload.stated_total_nw is not None
            or payload.stated_total_cbm is not None
            or bool(payload.consignee)
            or bool(payload.shipper)
            or bool(payload.packing_date)
        )
        if doc is not None and extracted_rows == 0 and payload.stated_total_cartons is None and payload.stated_total_gw is None and payload.stated_total_nw is None and payload.stated_total_cbm is None:
            unrecognized_layout = True
        elif not has_any_core:
            unrecognized_layout = True

    elif payload.doc_type == "BL":
        checks = [
            ("shipper", bool(payload.shipper)),
            ("consignee", bool(payload.consignee)),
            ("pol", bool(payload.pol)),
            ("pod", bool(payload.pod)),
            ("stated_total_cartons", payload.stated_total_cartons is not None),
            ("on_board_date", bool(payload.on_board_date)),
        ]
        for fname, ok in checks:
            (present if ok else missing).append(fname)
        if not present and payload.stated_total_gw is None and payload.stated_total_cbm is None and not payload.lc_no and not payload.incoterms and not payload.freight_terms and not payload.goods_summary and not payload.notify_party and not payload.shipping_marks and not payload.issue_date:
            unrecognized_layout = True

    elif payload.doc_type == "LC":
        checks = [
            ("lc_no", bool(payload.lc_no)),
            ("max_amount", payload.max_amount is not None),
            ("currency", bool(payload.currency)),
            ("expiry_date", bool(payload.expiry_date)),
            ("latest_shipment_date", bool(payload.latest_shipment_date)),
        ]
        for fname, ok in checks:
            (present if ok else missing).append(fname)
        if not present and not payload.consignee and not payload.shipper and not payload.pol and not payload.pod and not payload.incoterms:
            unrecognized_layout = True

    else:  # PO
        checks = [
            ("line_items", extracted_rows > 0),
            ("max_amount", payload.max_amount is not None or payload.stated_grand_total is not None),
            ("currency", bool(payload.currency)),
        ]
        for fname, ok in checks:
            (present if ok else missing).append(fname)
        if not present and not payload.consignee and not payload.shipper:
            unrecognized_layout = True

    missing_ci_pl_items = payload.doc_type in ("CI", "PL") and extracted_rows == 0
    missed_candidate_rows = total_candidate_rows > extracted_rows

    if unrecognized_layout:
        cov_status = "UNREADABLE"
        notes_en = (
            f"{payload.doc_type} ({payload.filename or 'uploaded file'}) could not be parsed into structured commercial "
            "rows or totals. Manual review or layout remapping is required."
        )
        notes_zh = (
            f"{payload.doc_type}（{payload.filename or '已上传文件'}）未能识别出有效的明细行或合计金额/重量字段，"
            "请人工复核原件或调整版式映射。"
        )
    elif cell_errors or incomplete_rows > 0 or missing_ci_pl_items or missed_candidate_rows:
        cov_status = "PARTIAL"
        if missing_ci_pl_items:
            notes_en = (
                f"{payload.doc_type}: totals detected without itemized commercial rows (0 line items extracted); "
                "manual review required."
            )
            notes_zh = (
                f"{payload.doc_type}：仅识别到汇总字段，未提取出逐行商品明细（0 行明细），需人工复核。"
            )
        else:
            notes_en = (
                f"{payload.doc_type}: extracted {extracted_rows} of {total_candidate_rows} candidate row(s)"
                + (f" ({incomplete_rows} incomplete)" if incomplete_rows else "")
                + (f"; {len(cell_errors)} spreadsheet error cell(s) detected" if cell_errors else "")
                + "."
            )
            notes_zh = (
                f"{payload.doc_type}：已识别 {extracted_rows}/{total_candidate_rows} 行候选明细"
                + (f"（其中 {incomplete_rows} 行字段不完整）" if incomplete_rows else "")
                + (f"，并检测到 {len(cell_errors)} 个表格公式错误单元格" if cell_errors else "")
                + "。"
            )
    else:
        cov_status = "COMPLETE"
        notes_en = f"{payload.doc_type}: extraction complete."
        notes_zh = f"{payload.doc_type}：字段识别完整。"

    return DocumentCoverage(
        doc_type=payload.doc_type,
        filename=payload.filename,
        extracted_rows=extracted_rows,
        total_candidate_rows=total_candidate_rows,
        incomplete_rows=incomplete_rows,
        expected_fields_present=present,
        expected_fields_missing=missing,
        unrecognized_layout=unrecognized_layout,
        cell_errors=cell_errors,
        coverage_status=cov_status,
        notes_en=notes_en,
        notes_zh=notes_zh,
    )


def apply_parser_overrides(payload: TradeDocumentPayload, overrides: dict[str, Any] | None) -> TradeDocumentPayload:
    """Apply user PARSER_FIX field or line-item overrides deterministically without mutating original."""
    if not overrides:
        return payload
    eff = compute_effective_document(
        payload.model_dump(),
        parser_overrides=overrides,
        approved_doc_patches=None,
        recalculate_totals=False,
    )
    return TradeDocumentPayload.model_validate(eff)


def map_parsed_document(
    doc: ParsedDocument,
    *,
    doc_type: DocType,
    parser_overrides: dict[str, Any] | None = None,
) -> TradeDocumentPayload:
    """Map a doc_core.ParsedDocument into a TradeDocumentPayload with explicit extraction coverage."""
    if doc.parse_tier == "SKIPPED":
        return TradeDocumentPayload(doc_type=doc_type, parse_tier="SKIPPED", filename=doc.filename)

    is_excel = doc.filename.lower().endswith((".xlsx", ".xls")) or any(t.sheet_name is not None for t in doc.tables)

    if doc_type == "CI":
        payload = _map_excel_trade_doc(doc, doc_type="CI") if is_excel else _map_pdf_commercial_doc(doc, doc_type="CI")
    elif doc_type == "PL":
        payload = _map_excel_trade_doc(doc, doc_type="PL") if is_excel else _map_pdf_commercial_doc(doc, doc_type="PL")
    elif doc_type == "BL":
        payload = _map_bl_pdf(doc)
    elif doc_type == "LC":
        payload = _map_lc_pdf(doc)
    else:
        payload = _map_excel_trade_doc(doc, doc_type="PO") if is_excel else _map_pdf_commercial_doc(doc, doc_type="PO")

    if doc.parse_tier == "L2":
        default_conf = doc.avg_confidence if doc.avg_confidence is not None else 0.85
        for fld in (
            "invoice_no",
            "invoice_date",
            "packing_date",
            "bl_no",
            "on_board_date",
            "issue_date",
            "lc_no",
            "latest_shipment_date",
            "expiry_date",
            "shipper",
            "consignee",
            "notify_party",
            "pol",
            "pod",
            "incoterms",
            "freight_terms",
            "currency",
            "shipping_marks",
            "goods_summary",
            "stated_grand_total",
            "max_amount",
            "stated_total_cartons",
            "stated_total_gw",
            "stated_total_nw",
            "stated_total_cbm",
        ):
            if getattr(payload, fld) is not None and fld not in payload.sources:
                payload.sources[fld] = "L2_OCR"
                payload.confidence[fld] = default_conf

    if parser_overrides:
        payload = apply_parser_overrides(payload, parser_overrides)

    payload.coverage = compute_document_coverage(payload, doc)
    return payload
