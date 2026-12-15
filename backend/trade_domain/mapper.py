"""Deterministic mapper converting doc_core.ParsedDocument into TradeDocumentPayload with real SourceAnchors."""

from __future__ import annotations

import re
from typing import Any

from doc_core.models import ParsedDocument, SourceAnchor, TableCell, TableGrid
from trade_domain.schemas import DocType, LineItem, TradeDocumentPayload


def _find_text_anchor(doc: ParsedDocument, needle: str) -> SourceAnchor | None:
    n_up = needle.strip().upper()
    if not n_up:
        return None
    for b in doc.text_blocks:
        if n_up in b.text.upper():
            return b.anchor
    # Fallback: first token of needle
    first = n_up.split()[0]
    for b in doc.text_blocks:
        if first in b.text.upper():
            return b.anchor
    return doc.text_blocks[0].anchor if doc.text_blocks else None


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
    if not raw:
        return None, None
    m = re.search(r"([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*([A-Za-z]+)?", raw)
    if not m:
        return None, None
    return m.group(1).replace(",", ""), (m.group(2).upper() if m.group(2) else None)


def _map_ci_pdf(doc: ParsedDocument) -> TradeDocumentPayload:
    meta, m_anc = _extract_meta_pairs_from_pdf(doc)
    ft = doc.full_text
    payload = TradeDocumentPayload(
        doc_type="CI",
        parse_tier=doc.parse_tier,
        filename=doc.filename,
    )

    m_inv = re.search(r"Invoice\s*No\s*:\s*([^\s]+)", ft, re.IGNORECASE)
    if m_inv:
        payload.invoice_no = m_inv.group(1).strip()
        a = _find_text_anchor(doc, payload.invoice_no)
        if a:
            payload.anchors["invoice_no"] = a

    m_dt = re.search(r"Invoice\s*Date\s*:\s*([0-9A-Za-z\-/]+(?:\s+[A-Za-z]{3,9}\s+\d{4})?)", ft, re.IGNORECASE)
    if m_dt:
        payload.invoice_date = m_dt.group(1).strip()
        a = _find_text_anchor(doc, payload.invoice_date)
        if a:
            payload.anchors["invoice_date"] = a

    m_lc = re.search(r"L/C\s*No\s*:\s*([^\s]+)", ft, re.IGNORECASE)
    if m_lc:
        payload.lc_no = m_lc.group(1).strip()
        a = _find_text_anchor(doc, payload.lc_no)
        if a:
            payload.anchors["lc_no"] = a

    key_map = [
        ("shipper", "shipper"),
        ("consignee", "consignee"),
        ("notify", "notify_party"),
        ("loading", "pol"),
        ("discharge", "pod"),
        ("incoterms", "incoterms"),
        ("trade terms", "incoterms"),
        ("currency", "currency"),
        ("marks", "shipping_marks"),
    ]
    for k, v in meta.items():
        for needle, attr in key_map:
            if needle in k and getattr(payload, attr) is None:
                setattr(payload, attr, v)
                if k in m_anc:
                    payload.anchors[attr] = m_anc[k]

    # Line items table (multi-column >= 5 cols)
    for tbl in doc.tables:
        if tbl.rows and len(tbl.rows[0]) >= 5:
            headers_low = [h.lower() for h in tbl.headers]
            qty_unit = "PCS"
            for h in headers_low:
                mu = re.search(r"\(([a-z]+)\)", h)
                if "qty" in h and mu:
                    qty_unit = mu.group(1).upper()

            for idx, row in enumerate(tbl.rows, start=1):
                first_txt = row[0].raw_text.strip().upper()
                if first_txt.startswith("TOTAL"):
                    # Parse summary row: Total GW: X kg | NW: Y kg | CBM: Z, grand total col -2, cartons col -1
                    summary_txt = " ".join(c.raw_text for c in row)
                    mgw = re.search(r"GW\s*:\s*([0-9,.]+)\s*(kg|lbs)?", summary_txt, re.IGNORECASE)
                    mnw = re.search(r"NW\s*:\s*([0-9,.]+)\s*(kg|lbs)?", summary_txt, re.IGNORECASE)
                    mcbm = re.search(r"CBM\s*:\s*([0-9,.]+)", summary_txt, re.IGNORECASE)
                    if mgw:
                        payload.stated_total_gw = mgw.group(1).replace(",", "")
                        payload.gw_unit = (mgw.group(2) or "kg").lower()
                        payload.anchors["stated_total_gw"] = row[2].anchor
                    if mnw:
                        payload.stated_total_nw = mnw.group(1).replace(",", "")
                        payload.nw_unit = (mnw.group(2) or "kg").lower()
                        payload.anchors["stated_total_nw"] = row[2].anchor
                    if mcbm:
                        payload.stated_total_cbm = mcbm.group(1).replace(",", "")
                        payload.anchors["stated_total_cbm"] = row[2].anchor
                    if len(row) >= 7:
                        gt_v, _ = _parse_num_and_unit(row[5].raw_text)
                        ct_v, _ = _parse_num_and_unit(row[6].raw_text)
                        if gt_v:
                            payload.stated_grand_total = gt_v
                            payload.anchors["stated_grand_total"] = row[5].anchor
                        if ct_v:
                            payload.stated_total_cartons = ct_v
                            payload.package_unit = "CTNS"
                            payload.anchors["stated_total_cartons"] = row[6].anchor
                    continue

                if len(row) >= 7:
                    line_no = int(re.sub(r"[^0-9]", "", row[0].raw_text) or str(idx))
                    qty_v, _ = _parse_num_and_unit(row[3].raw_text)
                    up_v, _ = _parse_num_and_unit(row[4].raw_text)
                    lt_v, _ = _parse_num_and_unit(row[5].raw_text)
                    ct_v, _ = _parse_num_and_unit(row[6].raw_text)
                    payload.line_items.append(
                        LineItem(
                            line_no=line_no,
                            hs_code=row[1].raw_text.strip() or None,
                            description=" ".join(row[2].raw_text.split()) or None,
                            qty=qty_v,
                            qty_unit=qty_unit,
                            unit_price=up_v,
                            line_total=lt_v,
                            currency=payload.currency,
                            cartons=ct_v,
                            anchors={
                                "row": row[0].anchor,
                                "hs_code": row[1].anchor,
                                "description": row[2].anchor,
                                "qty": row[3].anchor,
                                "unit_price": row[4].anchor,
                                "line_total": row[5].anchor,
                                "cartons": row[6].anchor,
                            },
                        )
                    )
    return payload


def _map_pl_excel(doc: ParsedDocument) -> TradeDocumentPayload:
    payload = TradeDocumentPayload(
        doc_type="PL",
        parse_tier=doc.parse_tier,
        filename=doc.filename,
        package_unit="CTNS",
    )
    if not doc.tables:
        return payload

    tbl: TableGrid = doc.tables[0]
    header_row_idx: int | None = None
    col_map: dict[str, int] = {}

    for r_idx, row in enumerate(tbl.rows):
        texts = [c.raw_text.strip() for c in row]
        lows = [t.lower() for t in texts]

        # Detect header row for line items
        if any("hs code" in t or "hs" == t for t in lows) and any("carton" in t or "qty" in t for t in lows):
            header_row_idx = r_idx
            for c_idx, h in enumerate(lows):
                if "line" in h:
                    col_map["line"] = c_idx
                elif "hs" in h:
                    col_map["hs_code"] = c_idx
                elif "desc" in h:
                    col_map["description"] = c_idx
                elif "qty" in h or "quantity" in h:
                    col_map["qty"] = c_idx
                elif "carton" in h or "ctn" in h:
                    col_map["cartons"] = c_idx
                elif "net" in h or h == "nw":
                    col_map["nw"] = c_idx
                elif "gross" in h or h == "gw":
                    col_map["gw"] = c_idx
                elif "cbm" in h or "vol" in h:
                    col_map["cbm"] = c_idx
            continue

        if header_row_idx is None:
            # Parse key-value metadata cells in top rows
            for c_idx, cell in enumerate(row):
                k = cell.raw_text.strip().lower()
                val_cell: TableCell | None = row[c_idx + 1] if c_idx + 1 < len(row) else None
                if not k or val_cell is None or not val_cell.raw_text.strip():
                    continue
                v = val_cell.raw_text.strip()
                if "invoice no" in k:
                    payload.invoice_no = v
                    payload.anchors["invoice_no"] = val_cell.anchor
                elif "packing date" in k or "date" == k:
                    payload.packing_date = v
                    payload.anchors["packing_date"] = val_cell.anchor
                elif "shipper" in k:
                    payload.shipper = v
                    payload.anchors["shipper"] = val_cell.anchor
                elif "consignee" in k:
                    payload.consignee = v
                    payload.anchors["consignee"] = val_cell.anchor
                elif "port of loading" in k or k == "pol":
                    payload.pol = v
                    payload.anchors["pol"] = val_cell.anchor
                elif "port of discharge" in k or k == "pod":
                    payload.pod = v
                    payload.anchors["pod"] = val_cell.anchor
                elif "marks" in k:
                    payload.shipping_marks = v
                    payload.anchors["shipping_marks"] = val_cell.anchor
        else:
            # Data or TOTAL row
            first_up = texts[0].upper() if texts else ""
            if first_up.startswith("TOTAL"):
                if "cartons" in col_map and col_map["cartons"] < len(row):
                    c_cell = row[col_map["cartons"]]
                    payload.stated_total_cartons, _ = _parse_num_and_unit(c_cell.raw_text)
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
            line_no = int(re.sub(r"[^0-9]", "", l_cell.raw_text) or str(len(payload.line_items) + 1)) if l_cell else (len(payload.line_items) + 1)
            anc_dict: dict[str, SourceAnchor] = {"row": row[0].anchor}
            for k in ("hs_code", "description", "qty", "cartons", "nw", "gw", "cbm"):
                c = _cell(k)
                if c is not None:
                    anc_dict[k] = c.anchor
            payload.line_items.append(
                LineItem(
                    line_no=line_no,
                    hs_code=_cell("hs_code").raw_text.strip() if _cell("hs_code") else None,
                    description=_cell("description").raw_text.strip() if _cell("description") else None,
                    qty=_parse_num_and_unit(_cell("qty").raw_text)[0] if _cell("qty") else None,
                    qty_unit="PCS",
                    cartons=_parse_num_and_unit(_cell("cartons").raw_text)[0] if _cell("cartons") else None,
                    nw=_parse_num_and_unit(_cell("nw").raw_text)[0] if _cell("nw") else None,
                    gw=_parse_num_and_unit(_cell("gw").raw_text)[0] if _cell("gw") else None,
                    cbm=_parse_num_and_unit(_cell("cbm").raw_text)[0] if _cell("cbm") else None,
                    anchors=anc_dict,
                )
            )
    return payload


def _map_bl_pdf(doc: ParsedDocument) -> TradeDocumentPayload:
    meta, m_anc = _extract_meta_pairs_from_pdf(doc)
    ft = doc.full_text
    payload = TradeDocumentPayload(
        doc_type="BL",
        parse_tier=doc.parse_tier,
        filename=doc.filename,
    )

    m_bl = re.search(r"B/L\s*No\s*:\s*([^\s]+)", ft, re.IGNORECASE)
    if m_bl:
        payload.bl_no = m_bl.group(1).strip()
        a = _find_text_anchor(doc, payload.bl_no)
        if a:
            payload.anchors["bl_no"] = a

    m_ob = re.search(r"On\s*Board\s*Date\s*:\s*([0-9A-Za-z\-/]+(?:\s+[A-Za-z]{3,9}\s+\d{4})?)", ft, re.IGNORECASE)
    if m_ob:
        payload.on_board_date = m_ob.group(1).strip()
        a = _find_text_anchor(doc, payload.on_board_date)
        if a:
            payload.anchors["on_board_date"] = a

    m_is = re.search(r"Issue\s*Date\s*:\s*([0-9A-Za-z\-/]+(?:\s+[A-Za-z]{3,9}\s+\d{4})?)", ft, re.IGNORECASE)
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
            m = re.match(r"([A-Z]{3})\s+([0-9,.]+)", v.upper())
            if m:
                payload.currency = m.group(1)
                payload.max_amount = m.group(2).replace(",", "")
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
    return payload


def apply_parser_overrides(payload: TradeDocumentPayload, overrides: dict[str, Any] | None) -> TradeDocumentPayload:
    """Apply user PARSER_FIX field or line-item overrides deterministically without mutating original."""
    if not overrides:
        return payload
    data = payload.model_dump()
    for key, val in overrides.items():
        if key.startswith("line_items."):
            # Format: line_items.<line_no>.<field>
            parts = key.split(".")
            if len(parts) == 3:
                try:
                    lno = int(parts[1])
                except ValueError:
                    continue
                fname = parts[2]
                for it in data.get("line_items", []):
                    if it.get("line_no") == lno and fname in it:
                        it[fname] = val
        elif key in data:
            data[key] = val
    return TradeDocumentPayload.model_validate(data)


def map_parsed_document(
    doc: ParsedDocument,
    *,
    doc_type: DocType,
    parser_overrides: dict[str, Any] | None = None,
) -> TradeDocumentPayload:
    """Map a doc_core.ParsedDocument into a TradeDocumentPayload."""
    if doc.parse_tier == "SKIPPED":
        return TradeDocumentPayload(doc_type=doc_type, parse_tier="SKIPPED", filename=doc.filename)

    if doc_type == "CI":
        payload = _map_ci_pdf(doc) if not doc.filename.lower().endswith((".xlsx", ".xls")) else _map_pl_excel(doc).model_copy(update={"doc_type": "CI"})
    elif doc_type == "PL":
        payload = _map_pl_excel(doc) if doc.filename.lower().endswith((".xlsx", ".xls")) else _map_ci_pdf(doc).model_copy(update={"doc_type": "PL"})
    elif doc_type == "BL":
        payload = _map_bl_pdf(doc)
    elif doc_type == "LC":
        payload = _map_lc_pdf(doc)
    else:
        # PO fallback uses CI parser structure
        payload = _map_ci_pdf(doc).model_copy(update={"doc_type": "PO"})
        if payload.stated_grand_total and not payload.max_amount:
            payload.max_amount = payload.stated_grand_total

    if parser_overrides:
        payload = apply_parser_overrides(payload, parser_overrides)
    return payload
