"""Single authoritative effective-document computation (P0-04).

Combines:
  Immutable original extraction (`structured_json`)
    + Verified parser corrections (`parser_overrides`)
    + Approved internal document patches (`approved_doc_patches`)
  -> Authoritative effective document payload (deep-copied, never mutates inputs)

Consumed consistently by:
  1. Deterministic rule evaluation (`recalculate_totals=False`, `approved_doc_patches=None`)
  2. Reviewed master-data promotion (`recalculate_totals=False`, `approved_doc_patches=None`)
  3. Draft CI/PL PDF export (`recalculate_totals=True`, `approved_doc_patches=document_defects_json`)
"""

from __future__ import annotations

import copy
import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from trade_domain.normalizers import safe_decimal
from trade_domain.schemas import DomainValidationError

_BRACKET_ITEM_RE = re.compile(r"^(?:line_items|items)\[(\d+)\]\.([A-Za-z_][A-Za-z0-9_]*)$")
_DOT_ITEM_RE = re.compile(r"^(?:line_items|items)\.(\d+)\.([A-Za-z_][A-Za-z0-9_]*)$")

ITEM_FIELD_ALIASES: dict[str, str] = {
    "amount": "line_total",
    "line_total": "line_total",
    "total": "line_total",
    "net_weight": "nw",
    "nw": "nw",
    "gross_weight": "gw",
    "gw": "gw",
    "quantity": "qty",
    "qty": "qty",
    "qty_unit": "qty_unit",
    "unit_price": "unit_price",
    "price": "unit_price",
    "cartons": "cartons",
    "packages": "cartons",
    "volume": "cbm",
    "cbm": "cbm",
    "hs_code": "hs_code",
    "description": "description",
    "currency": "currency",
}

TOP_FIELD_ALIASES: dict[str, str] = {
    "stated_grand_total": "stated_grand_total",
    "grand_total": "stated_grand_total",
    "total_amount": "stated_grand_total",
    "stated_total_cartons": "stated_total_cartons",
    "total_cartons": "stated_total_cartons",
    "total_packages": "stated_total_cartons",
    "stated_total_gw": "stated_total_gw",
    "total_gw": "stated_total_gw",
    "total_gross_weight": "stated_total_gw",
    "stated_total_nw": "stated_total_nw",
    "total_nw": "stated_total_nw",
    "total_net_weight": "stated_total_nw",
    "stated_total_cbm": "stated_total_cbm",
    "total_cbm": "stated_total_cbm",
    "total_volume": "stated_total_cbm",
    "charges": "charges",
    "discounts": "discounts",
    "max_amount": "max_amount",
    "package_unit": "package_unit",
    "gw_unit": "gw_unit",
    "nw_unit": "nw_unit",
    "shipper": "shipper",
    "consignee": "consignee",
    "notify_party": "notify_party",
    "pol": "pol",
    "pod": "pod",
    "incoterms": "incoterms",
    "freight_terms": "freight_terms",
    "currency": "currency",
    "shipping_marks": "shipping_marks",
    "goods_summary": "goods_summary",
    "invoice_no": "invoice_no",
    "invoice_date": "invoice_date",
    "packing_date": "packing_date",
    "bl_no": "bl_no",
    "on_board_date": "on_board_date",
    "issue_date": "issue_date",
    "lc_no": "lc_no",
    "latest_shipment_date": "latest_shipment_date",
    "expiry_date": "expiry_date",
    # Backwards-compatible legacy rule-id defect keys
    "R02": "stated_grand_total",
    "R03": "stated_total_cartons",
    "R04": "stated_total_gw",
    "R05": "stated_total_nw",
    "R06": "stated_total_cbm",
    "R14": "stated_total_cartons",
    "R15": "stated_total_gw",
    "R16": "stated_total_nw",
    "R17": "stated_total_cbm",
}

NUMERIC_ITEM_FIELDS: frozenset[str] = frozenset({"qty", "unit_price", "line_total", "cartons", "nw", "gw", "cbm"})
NUMERIC_TOP_FIELDS: frozenset[str] = frozenset(
    {
        "stated_grand_total",
        "stated_total_cartons",
        "stated_total_gw",
        "stated_total_nw",
        "stated_total_cbm",
        "charges",
        "discounts",
        "max_amount",
    }
)


def parse_field_path(field_path: str) -> tuple[str, int | None, str | None, str | None]:
    """Parse and canonicalize a field path into (scope, locator, field_name, locator_mode).

    Supported forms:
      - 'items[0].amount'           -> ('line_items', 0, 'line_total', 'index')
      - 'items[1].net_weight'       -> ('line_items', 1, 'nw', 'index')
      - 'items[1].gross_weight'     -> ('line_items', 1, 'gw', 'index')
      - 'line_items.1.line_total'   -> ('line_items', 1, 'line_total', 'line_no')
      - 'total_cbm'                 -> ('top', None, 'stated_total_cbm', None)
      - 'stated_grand_total'        -> ('top', None, 'stated_grand_total', None)

    Returns ('unknown', None, None, None) if unrecognized.
    """
    fp = (field_path or "").strip()
    if not fp:
        return ("unknown", None, None, None)

    m_br = _BRACKET_ITEM_RE.match(fp)
    if m_br:
        idx = int(m_br.group(1))
        raw_fld = m_br.group(2)
        canon = ITEM_FIELD_ALIASES.get(raw_fld)
        if canon is None:
            return ("unknown", None, None, None)
        return ("line_items", idx, canon, "index")

    m_dot = _DOT_ITEM_RE.match(fp)
    if m_dot:
        lno = int(m_dot.group(1))
        raw_fld = m_dot.group(2)
        canon = ITEM_FIELD_ALIASES.get(raw_fld)
        if canon is None:
            return ("unknown", None, None, None)
        return ("line_items", lno, canon, "line_no")

    top_canon = TOP_FIELD_ALIASES.get(fp) or TOP_FIELD_ALIASES.get(fp.lower())
    if top_canon is not None:
        return ("top", None, top_canon, None)

    return ("unknown", None, None, None)


def normalize_field_path(field_path: str) -> str:
    """Return canonical field path string or raise DomainValidationError if invalid."""
    scope, loc, fname, mode = parse_field_path(field_path)
    if scope == "top" and fname:
        return fname
    if scope == "line_items" and loc is not None and fname:
        if mode == "index":
            return f"items[{loc}].{fname}"
        return f"line_items.{loc}.{fname}"
    raise DomainValidationError(f"Unsupported correction field_path: '{field_path}'")


def _format_decimal_val(d: Decimal, *, min_places: int = 2, integer_if_whole: bool = False) -> str:
    if integer_if_whole and d == d.to_integral_value():
        return str(int(d))
    norm = d.normalize()
    exp = norm.as_tuple().exponent
    places = max(min_places, -exp if isinstance(exp, int) and exp < 0 else 0)
    places = min(places, 4)
    q = Decimal(10) ** (-places)
    return str(d.quantize(q, rounding=ROUND_HALF_UP))


def _coerce_value(field_name: str, raw_val: Any, *, is_numeric: bool) -> Any:
    if raw_val is None:
        return None
    if is_numeric:
        res = safe_decimal(raw_val)
        if not res.invalid and res.value is not None:
            return str(res.value)
    return str(raw_val).strip() if isinstance(raw_val, str) else raw_val


def _locate_item(
    items: list[dict[str, Any]],
    locator: int,
    mode: str,
    *,
    strict: bool = False,
) -> tuple[int, dict[str, Any]] | tuple[None, None]:
    if mode == "index":
        if 0 <= locator < len(items):
            return locator, items[locator]
        return None, None
    # mode == "line_no": collect ALL matching rows so duplicate business line_no is detected unambiguously
    matches: list[tuple[int, dict[str, Any]]] = []
    for idx, it in enumerate(items):
        try:
            if int(it.get("line_no", -1)) == locator:
                matches.append((idx, it))
        except (TypeError, ValueError):
            continue
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        if strict:
            raise DomainValidationError(
                f"Ambiguous business line_no {locator} matches {len(matches)} physical rows; use items[row_index] instead"
            )
        return matches[0]
    if 1 <= locator <= len(items):
        return locator - 1, items[locator - 1]
    return None, None


def same_effective_field(
    path_a: str,
    path_b: str,
    items: list[dict[str, Any]] | None = None,
) -> bool:
    """Return True iff two field paths refer to the exact same canonical field (and physical row if item-scoped)."""
    if (path_a or "").strip() == (path_b or "").strip():
        return True
    sa, la, fa, ma = parse_field_path(path_a)
    sb, lb, fb, mb = parse_field_path(path_b)
    if sa == "unknown" or sb == "unknown" or sa != sb or fa != fb:
        return False
    if sa == "top":
        return True
    # Both are line_items with same canonical field name
    if la is None or lb is None or ma is None or mb is None:
        return False
    if ma == mb:
        return la == lb
    if items is not None:
        idx_a, _ = _locate_item(items, la, ma)
        idx_b, _ = _locate_item(items, lb, mb)
        return idx_a is not None and idx_a == idx_b
    return False


def compute_effective_document(
    structured_json: dict[str, Any],
    parser_overrides: dict[str, Any] | None = None,
    approved_doc_patches: dict[str, Any] | None = None,
    *,
    recalculate_totals: bool = True,
    strict: bool = False,
) -> dict[str, Any]:
    """Build the single authoritative effective document from immutable extraction + overrides + approved patches.

    - Never mutates `structured_json`, `parser_overrides`, or `approved_doc_patches`.
    - Applies `parser_overrides` first (Track A reading corrections), then `approved_doc_patches` (Track B
      explicitly approved draft corrections where `apply_to_draft_pdf=True` or direct scalar patches).
    - Supports both bracket (`items[0].amount`, `items[1].net_weight`, `items[1].gross_weight`) and dot
      (`line_items.1.line_total`, `line_items.2.nw`, `line_items.2.gw`) paths, as well as top-level
      aliases (`total_cbm`, `total_cartons`, `stated_grand_total`, `consignee`, `shipping_marks`, etc.).
    - When `recalculate_totals=True`, deterministically recalculates affected dependent totals
      (`stated_grand_total`, `stated_total_cartons`, `stated_total_gw`, `stated_total_nw`, `stated_total_cbm`)
      in pure `Decimal` unless that total was itself explicitly overridden.
    """
    effective = copy.deepcopy(structured_json or {})
    items: list[dict[str, Any]] = effective.get("line_items") or []

    explicit_top_fields: set[str] = set()
    modified_item_fields: set[str] = set()
    explicit_item_line_totals: set[int] = set()
    qty_or_price_modified_rows: set[int] = set()

    applied_parser: list[dict[str, Any]] = []
    applied_patches: list[dict[str, Any]] = []
    amendment_notes: list[str] = []

    def _apply_one(
        raw_path: str,
        raw_val: Any,
        source_kind: str,
        *,
        explicit_row_index: int | None = None,
    ) -> None:
        scope, loc, fname, mode = parse_field_path(raw_path)
        if scope == "unknown" or fname is None:
            if strict:
                raise DomainValidationError(f"Unsupported field_path '{raw_path}'")
            return

        if scope == "top":
            old_val = effective.get(fname)
            new_val = _coerce_value(fname, raw_val, is_numeric=(fname in NUMERIC_TOP_FIELDS))
            effective[fname] = new_val
            explicit_top_fields.add(fname)
            rec = {"field_path": fname, "raw_path": raw_path, "old_value": old_val, "new_value": new_val}
            (applied_parser if source_kind == "parser" else applied_patches).append(rec)
        elif scope == "line_items" and loc is not None and mode is not None:
            eff_loc = explicit_row_index if explicit_row_index is not None else loc
            eff_mode = "index" if explicit_row_index is not None else mode
            row_idx, item = _locate_item(items, eff_loc, eff_mode, strict=strict)
            if item is None or row_idx is None:
                if strict:
                    raise DomainValidationError(f"Line item not found for path '{raw_path}'")
                return
            old_val = item.get(fname)
            new_val = _coerce_value(fname, raw_val, is_numeric=(fname in NUMERIC_ITEM_FIELDS))
            item[fname] = new_val
            modified_item_fields.add(fname)
            if fname == "line_total":
                explicit_item_line_totals.add(row_idx)
            elif fname in ("qty", "unit_price"):
                qty_or_price_modified_rows.add(row_idx)
            rec = {
                "field_path": f"items[{row_idx}].{fname}",
                "raw_path": raw_path,
                "row_index": row_idx,
                "old_value": old_val,
                "new_value": new_val,
            }
            (applied_parser if source_kind == "parser" else applied_patches).append(rec)

    if parser_overrides:
        for path, val in parser_overrides.items():
            if val is None:
                continue
            _apply_one(str(path), val, "parser")

    if approved_doc_patches:
        for path, val in approved_doc_patches.items():
            if isinstance(val, dict):
                note = val.get("amendment_note")
                if note and str(note).strip():
                    amendment_notes.append(str(note).strip())
                if val.get("apply_to_draft_pdf") and val.get("suggested_value") is not None:
                    patch_path = str(val.get("field_path") or path)
                    raw_ridx = val.get("row_index")
                    ridx_opt = int(raw_ridx) if isinstance(raw_ridx, int) else None
                    _apply_one(patch_path, val["suggested_value"], "patch", explicit_row_index=ridx_opt)
            elif val is not None:
                _apply_one(str(path), val, "patch")

    recalculated_fields: list[str] = []
    if recalculate_totals and items:
        # If qty or unit_price changed on a row without explicit line_total override, recompute line_total
        for row_idx in sorted(qty_or_price_modified_rows):
            if row_idx in explicit_item_line_totals:
                continue
            it = items[row_idx]
            q_r = safe_decimal(it.get("qty"))
            u_r = safe_decimal(it.get("unit_price"))
            if not q_r.invalid and not u_r.invalid and q_r.value is not None and u_r.value is not None:
                it["line_total"] = _format_decimal_val(q_r.value * u_r.value, min_places=2)
                modified_item_fields.add("line_total")
                recalculated_fields.append(f"line_items.{it.get('line_no', row_idx + 1)}.line_total")

        # Recalculate stated_grand_total if any line_total, charges, or discounts changed
        if (
            ("line_total" in modified_item_fields or "charges" in explicit_top_fields or "discounts" in explicit_top_fields)
            and "stated_grand_total" not in explicit_top_fields
        ):
            line_decs: list[Decimal] = []
            all_valid = True
            for it in items:
                if it.get("line_total") is None:
                    continue
                r = safe_decimal(it.get("line_total"))
                if r.invalid or r.value is None:
                    all_valid = False
                    break
                line_decs.append(r.value)
            if all_valid and line_decs:
                ch_r = safe_decimal(effective.get("charges") or "0")
                ds_r = safe_decimal(effective.get("discounts") or "0")
                ch_v = ch_r.value if (not ch_r.invalid and ch_r.value is not None) else Decimal("0")
                ds_v = ds_r.value if (not ds_r.invalid and ds_r.value is not None) else Decimal("0")
                grand = sum(line_decs, Decimal("0")) + ch_v - ds_v
                effective["stated_grand_total"] = _format_decimal_val(grand, min_places=2)
                recalculated_fields.append("stated_grand_total")

        # Recalculate cartons, GW, NW, CBM totals when corresponding line-item columns changed
        for item_key, total_key, int_whole in (
            ("cartons", "stated_total_cartons", True),
            ("gw", "stated_total_gw", False),
            ("nw", "stated_total_nw", False),
            ("cbm", "stated_total_cbm", False),
        ):
            if item_key in modified_item_fields and total_key not in explicit_top_fields:
                vals: list[Decimal] = []
                all_valid = True
                for it in items:
                    if it.get(item_key) is None:
                        continue
                    r = safe_decimal(it.get(item_key))
                    if r.invalid or r.value is None:
                        all_valid = False
                        break
                    vals.append(r.value)
                if all_valid and vals:
                    tot = sum(vals, Decimal("0"))
                    effective[total_key] = _format_decimal_val(tot, min_places=2, integer_if_whole=int_whole)
                    recalculated_fields.append(total_key)

    if amendment_notes:
        existing_note = str(effective.get("amendment_note") or "").strip()
        all_notes = ([existing_note] if existing_note else []) + [n for n in amendment_notes if n != existing_note]
        effective["amendment_note"] = " | ".join(all_notes)

    effective["_effective_meta"] = {
        "applied_parser_overrides": applied_parser,
        "applied_doc_patches": applied_patches,
        "recalculated_fields": recalculated_fields,
    }
    return effective
