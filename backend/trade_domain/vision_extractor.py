"""Multimodal vision structured extractor for scanned/unreadable trade documents.

Strictly enforces the deterministic arithmetic red line:
- The vision model ONLY transcribes printed text and printed numbers verbatim.
- It is explicitly forbidden from recalculating, rounding, or "correcting" arithmetic or weight errors.
- All downstream arithmetic, cross-document checks, and compliance decisions remain 100% pure Decimal in rules.py.
"""

from __future__ import annotations

import base64
import copy
import io
import json
import logging
import re
import socket
import urllib.error
import urllib.request
from decimal import Decimal
from typing import Any

from PIL import Image

from doc_core.models import ParsedDocument, PdfNormRect, TextBlock
from doc_core.pipeline import render_document_pages_to_png
from trade_domain.mapper import compute_document_coverage
from trade_domain.normalizers import ISO_4217_CODES, extract_numeric_and_unit, safe_decimal
from trade_domain.schemas import DocType, LineItem, TradeDocumentPayload

logger = logging.getLogger(__name__)

VISION_DEFAULT_CONFIDENCE = 0.88
_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)

_SCALAR_TEXT_FIELDS: tuple[str, ...] = (
    "invoice_no",
    "bl_no",
    "lc_no",
    "invoice_date",
    "packing_date",
    "on_board_date",
    "issue_date",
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
    "package_unit",
    "gw_unit",
    "nw_unit",
)

_SCALAR_NUMERIC_FIELDS: tuple[str, ...] = (
    "stated_grand_total",
    "max_amount",
    "stated_total_cartons",
    "stated_total_gw",
    "stated_total_nw",
    "stated_total_cbm",
)

_SCHEMA_TEMPLATE = """{
  "invoice_no": null,
  "bl_no": null,
  "lc_no": null,
  "invoice_date": null,
  "packing_date": null,
  "on_board_date": null,
  "issue_date": null,
  "latest_shipment_date": null,
  "expiry_date": null,
  "shipper": null,
  "consignee": null,
  "notify_party": null,
  "pol": null,
  "pod": null,
  "incoterms": null,
  "freight_terms": null,
  "currency": null,
  "shipping_marks": null,
  "goods_summary": null,
  "stated_grand_total": null,
  "max_amount": null,
  "stated_total_cartons": null,
  "package_unit": null,
  "stated_total_gw": null,
  "gw_unit": null,
  "stated_total_nw": null,
  "nw_unit": null,
  "stated_total_cbm": null,
  "line_items": [
    {
      "line_no": 1,
      "hs_code": null,
      "description": null,
      "qty": null,
      "qty_unit": null,
      "unit_price": null,
      "line_total": null,
      "currency": null,
      "cartons": null,
      "nw": null,
      "gw": null,
      "cbm": null
    }
  ]
}"""


def _encode_compact_vision_image(image_bytes: bytes, mime_type: str, max_dim: int = 1400) -> tuple[str, str]:
    """Compress rasterized document pages to crisp <=1400px JPEG for fast multimodal extraction."""
    try:
        with Image.open(io.BytesIO(image_bytes)) as raw_im:
            im = raw_im.convert("RGB")
            if max(im.size) > max_dim:
                im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=85, optimize=True)
            return base64.b64encode(buf.getvalue()).decode("ascii"), "image/jpeg"
    except Exception:
        return base64.b64encode(image_bytes).decode("ascii"), (mime_type or "image/png")


def _build_vision_prompt(doc_type: DocType) -> str:
    return (
        f"Output ONLY valid JSON with the fields printed on this export {doc_type} document. "
        "Copy every printed number and text verbatim as strings. Never recalculate numbers. Omit absent fields.\n"
        "Allowed keys: invoice_no, bl_no, lc_no, invoice_date, packing_date, on_board_date, issue_date, "
        "latest_shipment_date, expiry_date, shipper, consignee, notify_party, pol, pod, incoterms, freight_terms, "
        "currency, shipping_marks, goods_summary, stated_grand_total, max_amount, stated_total_cartons, package_unit, "
        "stated_total_gw, gw_unit, stated_total_nw, nw_unit, stated_total_cbm, "
        "line_items ([{line_no, hs_code, description, qty, qty_unit, unit_price, line_total, currency, cartons, nw, gw, cbm}])."
    )


def _strip_fences(raw_text: str) -> str:
    txt = raw_text.strip()
    if txt.startswith("```"):
        txt = _CODE_FENCE_RE.sub("", txt).strip()
    return txt


def _parse_json_strict_decimal_strings(raw_text: str) -> dict[str, Any] | None:
    cleaned = _strip_fences(raw_text)
    if not cleaned:
        return None
    for candidate in (cleaned,):
        try:
            obj = json.loads(candidate, parse_float=str)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            obj = json.loads(cleaned[start : end + 1], parse_float=str)
            if isinstance(obj, dict):
                return obj
        except Exception:
            return None
    return None


def _call_vision_api(
    *,
    pages: list[Any],
    doc_type: DocType,
    api_key: str,
    endpoint: str,
    model: str,
    protocol: str,
    timeout_seconds: float,
) -> dict[str, Any]:
    prompt = _build_vision_prompt(doc_type)
    proto = (protocol or "anthropic").strip().lower()

    if proto == "openai":
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        content_parts: list[dict[str, Any]] = []
        for page in pages:
            b64, media = _encode_compact_vision_image(page.image_bytes, page.mime_type or "image/png")
            content_parts.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{media};base64,{b64}"},
                }
            )
        content_parts.append({"type": "text", "text": prompt})
        req_body: dict[str, Any] = {
            "model": model,
            "max_tokens": 8192,
            "temperature": 0.1,
            "messages": [{"role": "user", "content": content_parts}],
        }
    else:
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        content_parts = []
        for page in pages:
            b64, media = _encode_compact_vision_image(page.image_bytes, page.mime_type or "image/png")
            content_parts.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": media,
                        "data": b64,
                    },
                }
            )
        content_parts.append({"type": "text", "text": prompt})
        req_body = {
            "model": model,
            "max_tokens": 8192,
            "temperature": 0.1,
            "messages": [{"role": "user", "content": content_parts}],
        }

    req = urllib.request.Request(
        endpoint,
        data=json.dumps(req_body).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            raw_resp = resp.read().decode("utf-8", errors="replace")
    except (TimeoutError, socket.timeout) as exc:
        raise TimeoutError("Vision extractor request timed out") from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            raise TimeoutError("Vision extractor request timed out") from exc
        raise RuntimeError(f"Vision extractor HTTP error: {exc}") from exc

    body = json.loads(raw_resp, parse_float=str)
    if not isinstance(body, dict):
        raise RuntimeError("Vision API returned non-object root JSON")

    if proto == "openai":
        choices = body.get("choices") or []
        raw_text = ""
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            msg = choices[0].get("message") or {}
            content = msg.get("content") if isinstance(msg, dict) else ""
            if isinstance(content, str):
                raw_text = content
            elif isinstance(content, list):
                raw_text = "\n".join(
                    str(p.get("text", ""))
                    for p in content
                    if isinstance(p, dict) and p.get("type") == "text"
                )
    else:
        # Anthropic protocol: strictly skip `thinking` blocks and read only `text` blocks
        blocks = body.get("content") or []
        parts: list[str] = []
        if isinstance(blocks, list):
            for blk in blocks:
                if not isinstance(blk, dict):
                    continue
                if blk.get("type") == "thinking":
                    continue
                if blk.get("type") == "text":
                    txt = blk.get("text")
                    if isinstance(txt, str) and txt.strip():
                        parts.append(txt)
        raw_text = "\n".join(parts)

    parsed = _parse_json_strict_decimal_strings(raw_text)
    if parsed is None:
        raise ValueError("Vision API response did not contain a valid JSON object")
    return parsed


def _union_rects(rects: list[PdfNormRect]) -> PdfNormRect | None:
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


def _numeric_variants(val: str) -> list[str]:
    variants: list[str] = []
    s = val.strip()
    if s:
        variants.append(s)
    dec_res = safe_decimal(s)
    if not dec_res.invalid and dec_res.value is not None:
        d: Decimal = dec_res.value
        plain = str(d)
        if plain not in variants:
            variants.append(plain)
        # Comma-formatted variant (e.g. 1,240.00)
        if abs(d) >= Decimal("1000"):
            tup = d.as_tuple()
            exp = tup.exponent if isinstance(tup.exponent, int) else 0
            places = max(0, -exp)
            fmt = f"{d:,.{places}f}" if places > 0 else f"{int(d):,}"
            if fmt not in variants:
                variants.append(fmt)
        # Normalized without trailing decimal zeros (e.g. 1240)
        norm_s = format(d.normalize(), "f")
        if norm_s not in variants:
            variants.append(norm_s)
    return variants


def _first_valid_pdf_rect(parsed_doc: ParsedDocument) -> PdfNormRect | None:
    for b in parsed_doc.text_blocks:
        if isinstance(b.anchor, PdfNormRect):
            return b.anchor
    return None


def _match_value_to_pdf_rect(
    parsed_doc: ParsedDocument,
    raw_value: str | None,
    *,
    numeric: bool = False,
    fallback_rect: PdfNormRect | None = None,
) -> PdfNormRect | None:
    """Backtrack an extracted vision field value to a real PdfNormRect from parsed_doc.text_blocks."""
    if not raw_value or not str(raw_value).strip():
        return fallback_rect

    pdf_blocks: list[TextBlock] = [b for b in parsed_doc.text_blocks if isinstance(b.anchor, PdfNormRect)]
    if not pdf_blocks:
        return fallback_rect

    val_str = " ".join(str(raw_value).strip().split())
    val_up = val_str.upper()

    if numeric:
        candidates = _numeric_variants(val_str)
        # 1. Exact or substring match across numeric representations
        for cand in candidates:
            c_up = cand.upper()
            for b in pdf_blocks:
                if " ".join(b.text.strip().upper().split()) == c_up:
                    assert isinstance(b.anchor, PdfNormRect)
                    return b.anchor
        for cand in candidates:
            c_up = cand.upper()
            for b in pdf_blocks:
                if c_up in b.text.upper():
                    assert isinstance(b.anchor, PdfNormRect)
                    return b.anchor
        # 2. Decimal-equal numeric token match
        target_dec = safe_decimal(val_str)
        if not target_dec.invalid and target_dec.value is not None:
            for b in pdf_blocks:
                for tok in re.findall(r"[0-9][0-9.,]*", b.text):
                    tok_dec = safe_decimal(tok)
                    if not tok_dec.invalid and tok_dec.value == target_dec.value:
                        assert isinstance(b.anchor, PdfNormRect)
                        return b.anchor
        return fallback_rect

    # Non-numeric text matching
    # 1. Exact block match
    for b in pdf_blocks:
        if " ".join(b.text.strip().upper().split()) == val_up:
            assert isinstance(b.anchor, PdfNormRect)
            return b.anchor

    # 2. Direct substring match
    for b in pdf_blocks:
        if val_up in " ".join(b.text.upper().split()):
            assert isinstance(b.anchor, PdfNormRect)
            return b.anchor

    # 3. Multi-token union on same page
    tokens = [tok for tok in re.split(r"[\s,;/]+", val_up) if len(tok) >= 2]
    if len(tokens) >= 2:
        matched_rects: list[PdfNormRect] = []
        for tok in tokens:
            for b in pdf_blocks:
                if tok in b.text.upper():
                    assert isinstance(b.anchor, PdfNormRect)
                    matched_rects.append(b.anchor)
                    break
        if matched_rects:
            return _union_rects(matched_rects)

    # 4. Single significant token fallback
    for tok in tokens or [val_up]:
        for b in pdf_blocks:
            if tok in b.text.upper():
                assert isinstance(b.anchor, PdfNormRect)
                return b.anchor

    return fallback_rect


def _clean_text(val: Any) -> str | None:
    if val is None or isinstance(val, (dict, list, bool)):
        return None
    s = " ".join(str(val).strip().split())
    if not s or s.lower() in ("null", "none"):
        return None
    return s


def _clean_numeric(val: Any) -> tuple[str | None, str | None]:
    if val is None or isinstance(val, (dict, list, bool)):
        return None, None
    s = str(val).strip()
    if not s or s.lower() in ("null", "none", "n/a"):
        return None, None
    num, unit = extract_numeric_and_unit(s)
    return num, unit


def _normalize_weight_unit(raw: str | None) -> str | None:
    if not raw:
        return None
    low = raw.strip().lower()
    if low.startswith("lb"):
        return "lbs"
    if low.startswith("kg"):
        return "kg"
    if low in ("mt", "ton", "tons"):
        return "mt"
    if low == "g":
        return "g"
    return None


def _is_excel_document(filename: str, parsed_doc: ParsedDocument) -> bool:
    return filename.lower().endswith((".xlsx", ".xls")) or any(t.sheet_name is not None for t in parsed_doc.tables)


def enrich_trade_payload_with_vision(
    payload: TradeDocumentPayload,
    *,
    raw_bytes: bytes,
    filename: str,
    parsed_doc: ParsedDocument,
    doc_type: DocType,
    vision_cfg: dict[str, Any] | None,
    page_range: str | None = None,
) -> TradeDocumentPayload:
    """Enrich an L2 or unreadable non-Excel L1 TradeDocumentPayload using multimodal vision transcription."""
    if not vision_cfg or not isinstance(vision_cfg, dict):
        return payload

    api_key = str(vision_cfg.get("api_key") or "").strip()
    endpoint = str(vision_cfg.get("endpoint") or "").strip()
    if not api_key or not endpoint:
        return payload

    is_l2 = parsed_doc.parse_tier == "L2"
    is_unreadable_l1 = (
        parsed_doc.parse_tier == "L1"
        and payload.coverage is not None
        and payload.coverage.coverage_status == "UNREADABLE"
        and not _is_excel_document(filename, parsed_doc)
    )
    if not (is_l2 or is_unreadable_l1):
        return payload

    model = str(vision_cfg.get("model") or "MiniMax-M3.1-Flash").strip() or "MiniMax-M3.1-Flash"
    protocol = str(vision_cfg.get("protocol") or "anthropic").strip().lower()
    try:
        timeout_seconds = float(vision_cfg.get("timeout_seconds") or 45.0)
    except (TypeError, ValueError):
        timeout_seconds = 45.0

    try:
        pages = render_document_pages_to_png(raw_bytes, filename, page_range=page_range, max_pages=6)
        if not pages:
            return payload
        extracted = _call_vision_api(
            pages=pages,
            doc_type=doc_type,
            api_key=api_key,
            endpoint=endpoint,
            model=model,
            protocol=protocol,
            timeout_seconds=timeout_seconds,
        )
    except Exception as exc:
        logger.warning("Vision structured extraction skipped for %s (%s): %s", filename, doc_type, exc)
        return payload

    updated = copy.deepcopy(payload)
    fallback_rect = _first_valid_pdf_rect(parsed_doc)

    def _can_write_top_field(fname: str) -> bool:
        existing = getattr(updated, fname, None)
        # Weight unit fields default to "kg" even when weight is absent
        if fname == "gw_unit" and updated.stated_total_gw is None:
            return True
        if fname == "nw_unit" and updated.stated_total_nw is None:
            return True
        if existing is None or (isinstance(existing, str) and not existing.strip()):
            return True
        if parsed_doc.parse_tier == "L2" or updated.sources.get(fname) == "L2_OCR":
            return True
        # Preserve existing high-quality L1_NATIVE value
        return False

    # 1. Merge text metadata fields
    for fname in _SCALAR_TEXT_FIELDS:
        if fname not in extracted:
            continue
        cleaned = _clean_text(extracted.get(fname))
        if cleaned is None:
            continue
        if fname == "lc_no" and cleaned.upper() in ("N/A", "NONE", "-"):
            continue
        if fname == "currency":
            cleaned = cleaned.upper()
            if cleaned not in ISO_4217_CODES:
                continue
        if fname in ("gw_unit", "nw_unit"):
            norm_u = _normalize_weight_unit(cleaned)
            if not norm_u:
                continue
            cleaned = norm_u
        if not _can_write_top_field(fname):
            continue

        old_val = getattr(updated, fname, None)
        setattr(updated, fname, cleaned)
        updated.sources[fname] = "L2_OCR"
        updated.confidence[fname] = VISION_DEFAULT_CONFIDENCE
        if old_val != cleaned or fname not in updated.anchors:
            matched_rect = _match_value_to_pdf_rect(parsed_doc, cleaned, numeric=False, fallback_rect=fallback_rect)
            if matched_rect is not None:
                updated.anchors[fname] = matched_rect

    # 2. Merge scalar numeric totals (never recalculated; verbatim printed numbers only)
    for fname in _SCALAR_NUMERIC_FIELDS:
        if fname not in extracted:
            continue
        num_s, unit_s = _clean_numeric(extracted.get(fname))
        if num_s is None:
            continue
        if not _can_write_top_field(fname):
            continue

        old_val = getattr(updated, fname, None)
        setattr(updated, fname, num_s)
        updated.sources[fname] = "L2_OCR"
        updated.confidence[fname] = VISION_DEFAULT_CONFIDENCE
        if str(old_val or "") != num_s or fname not in updated.anchors:
            matched_rect = _match_value_to_pdf_rect(parsed_doc, num_s, numeric=True, fallback_rect=fallback_rect)
            if matched_rect is not None:
                updated.anchors[fname] = matched_rect

        # Opportunistically capture embedded unit if unit field not explicitly provided
        if fname == "stated_total_cartons" and unit_s and not updated.package_unit:
            updated.package_unit = unit_s.upper()
        elif fname == "stated_total_gw" and unit_s:
            norm_u = _normalize_weight_unit(unit_s)
            if norm_u:
                updated.gw_unit = norm_u
        elif fname == "stated_total_nw" and unit_s:
            norm_u = _normalize_weight_unit(unit_s)
            if norm_u:
                updated.nw_unit = norm_u
        elif fname in ("stated_grand_total", "max_amount") and unit_s and unit_s.upper() in ISO_4217_CODES and not updated.currency:
            updated.currency = unit_s.upper()

    # 3. Merge line_items (preserve existing L1_NATIVE line_items; populate when missing or L2)
    raw_items = extracted.get("line_items")
    has_l1_items = bool(updated.line_items) and all(it.source == "L1_NATIVE" for it in updated.line_items) and parsed_doc.parse_tier == "L1"
    if isinstance(raw_items, list) and raw_items and not has_l1_items:
        new_items: list[LineItem] = []
        for idx, raw_it in enumerate(raw_items, start=1):
            if not isinstance(raw_it, dict):
                continue
            raw_lno = raw_it.get("line_no")
            try:
                line_no = int(str(raw_lno).strip()) if raw_lno is not None and str(raw_lno).strip().isdigit() else idx
            except (TypeError, ValueError):
                line_no = idx

            hs_code = _clean_text(raw_it.get("hs_code"))
            description = _clean_text(raw_it.get("description"))
            qty_s, qty_u_inline = _clean_numeric(raw_it.get("qty"))
            qty_unit = _clean_text(raw_it.get("qty_unit")) or (
                qty_u_inline if (qty_u_inline and qty_u_inline.upper() not in ISO_4217_CODES) else "PCS"
            )
            up_s, up_curr = _clean_numeric(raw_it.get("unit_price"))
            lt_s, lt_curr = _clean_numeric(raw_it.get("line_total"))
            cartons_s, _ = _clean_numeric(raw_it.get("cartons"))
            nw_s, _ = _clean_numeric(raw_it.get("nw"))
            gw_s, _ = _clean_numeric(raw_it.get("gw"))
            cbm_s, _ = _clean_numeric(raw_it.get("cbm"))

            item_curr_raw = _clean_text(raw_it.get("currency"))
            item_curr = (
                item_curr_raw.upper()
                if (item_curr_raw and item_curr_raw.upper() in ISO_4217_CODES)
                else (
                    lt_curr.upper()
                    if (lt_curr and lt_curr.upper() in ISO_4217_CODES)
                    else (
                        up_curr.upper()
                        if (up_curr and up_curr.upper() in ISO_4217_CODES)
                        else updated.currency
                    )
                )
            )

            # Skip completely empty placeholder items
            if not any((hs_code, description, qty_s, up_s, lt_s, cartons_s, nw_s, gw_s, cbm_s)):
                continue

            item_anchors: dict[str, PdfNormRect] = {}
            matched_row_rects: list[PdfNormRect] = []
            for key, val_s, is_num in (
                ("hs_code", hs_code, False),
                ("description", description, False),
                ("qty", qty_s, True),
                ("unit_price", up_s, True),
                ("line_total", lt_s, True),
                ("cartons", cartons_s, True),
                ("nw", nw_s, True),
                ("gw", gw_s, True),
                ("cbm", cbm_s, True),
            ):
                if val_s is None:
                    continue
                rect = _match_value_to_pdf_rect(parsed_doc, val_s, numeric=is_num, fallback_rect=fallback_rect)
                if rect is not None:
                    item_anchors[key] = rect
                    if rect != fallback_rect:
                        matched_row_rects.append(rect)

            row_rect = _union_rects(matched_row_rects) or fallback_rect
            if row_rect is not None:
                item_anchors["row"] = row_rect

            new_items.append(
                LineItem(
                    line_no=line_no,
                    hs_code=hs_code,
                    description=description,
                    qty=qty_s,
                    qty_unit=qty_unit or "PCS",
                    unit_price=up_s,
                    line_total=lt_s,
                    currency=item_curr,
                    cartons=cartons_s,
                    nw=nw_s,
                    gw=gw_s,
                    cbm=cbm_s,
                    anchors=item_anchors,
                    source="L2_OCR",
                    confidence=VISION_DEFAULT_CONFIDENCE,
                )
            )

        if new_items:
            updated.line_items = new_items
            updated.sources["line_items"] = "L2_OCR"
            updated.confidence["line_items"] = VISION_DEFAULT_CONFIDENCE

    if doc_type == "PO" and updated.stated_grand_total and not updated.max_amount:
        updated.max_amount = updated.stated_grand_total
        if "stated_grand_total" in updated.anchors:
            updated.anchors["max_amount"] = updated.anchors["stated_grand_total"]

    updated.coverage = compute_document_coverage(updated, parsed_doc)
    return updated
