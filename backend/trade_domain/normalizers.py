"""Deterministic Decimal parsing, trade date parsing, unit/port normalization, and dual-layer diff."""

from __future__ import annotations

import datetime
import difflib
import re
import unicodedata
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

SPREADSHEET_ERROR_TOKENS: frozenset[str] = frozenset(
    {
        "#REF!",
        "#DIV/0!",
        "#VALUE!",
        "#NAME?",
        "#N/A",
        "#NUM!",
        "#NULL!",
        "#SPILL!",
        "#CALC!",
        "#GETTING_DATA",
    }
)

_CURRENCY_SYMBOLS = "$€£¥￥"
_US_THOUSANDS_DOT_RE = re.compile(r"^\d{1,3}(?:,\d{3})+\.\d+$")
_EU_THOUSANDS_COMMA_RE = re.compile(r"^\d{1,3}(?:\.\d{3})+,\d+$")
_US_THOUSANDS_ONLY_RE = re.compile(r"^\d{1,3}(?:,\d{3})+$")
_EU_THOUSANDS_ONLY_RE = re.compile(r"^\d{1,3}(?:\.\d{3}){2,}$")
_PLAIN_DOT_RE = re.compile(r"^\d+(?:\.\d+)?$")
_PLAIN_COMMA_DEC_RE = re.compile(r"^\d+,\d+$")
# Linear-time Unicode-aware entity tokenizer: CJK/Kana/Hangul per char, other scripts/digits per word
_ENTITY_TOKEN_RE = re.compile(
    r"[\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF\u3040-\u30FF\uAC00-\uD7AF]"
    r"|(?:[^\W_\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF\u3040-\u30FF\uAC00-\uD7AF]+)",
    re.UNICODE,
)
_CJK_RUN_RE = re.compile(r"[\u3400-\u4DBF\u4E00-\u9FFF]{2,}")
_MODEL_CODE_RE = re.compile(r"\b(?:[A-Z]{1,4}[-]?\d+[A-Z0-9]*|\d+[A-Z]{1,3})\b")

ISO_4217_CODES: frozenset[str] = frozenset(
    {
        "USD", "EUR", "CNY", "GBP", "JPY", "SGD", "HKD", "AUD", "CAD", "CHF",
        "NZD", "SEK", "NOK", "DKK", "KRW", "INR", "MYR", "THB", "VND", "IDR",
        "PHP", "TWD", "AED", "SAR", "ZAR", "BRL", "MXN", "PLN", "CZK", "TRY",
        "RUB", "ILS", "CLP", "COP", "PEN", "EGP", "NGN", "PKR", "BDT", "LKR",
    }
)

INCOTERMS_2020: frozenset[str] = frozenset(
    {"EXW", "FCA", "FAS", "FOB", "CFR", "CIF", "CPT", "CIP", "DAP", "DPU", "DDP"}
)

INCOTERMS_COLLECT_EXPECTED: frozenset[str] = frozenset({"EXW", "FCA", "FAS", "FOB"})
INCOTERMS_PREPAID_EXPECTED: frozenset[str] = frozenset({"CFR", "CIF", "CPT", "CIP", "DAP", "DPU", "DDP"})

UNLOCODE_PORTS: dict[str, str] = {
    "CNSHA": "SHANGHAI",
    "CNSZX": "SHENZHEN",
    "CNNGB": "NINGBO",
    "CNQDG": "QINGDAO",
    "CNXMN": "XIAMEN",
    "CNTSN": "TIANJIN",
    "CNGZU": "GUANGZHOU",
    "CNDLC": "DALIAN",
    "HKHKG": "HONG KONG",
    "SGSIN": "SINGAPORE",
    "NLRTM": "ROTTERDAM",
    "DEHAM": "HAMBURG",
    "DEBRV": "BREMERHAVEN",
    "USLGB": "LONG BEACH",
    "USLAX": "LOS ANGELES",
    "USNYC": "NEW YORK",
    "USSAV": "SAVANNAH",
    "USHOU": "HOUSTON",
    "GBFXT": "FELIXSTOWE",
    "GBSOU": "SOUTHAMPTON",
    "BEANR": "ANTWERP",
    "FRLEH": "LE HAVRE",
    "AEJEA": "JEBEL ALI",
    "INNSA": "NHAVA SHEVA",
    "INBOM": "MUMBAI",
    "JPTYO": "TOKYO",
    "JPYOK": "YOKOHAMA",
    "KRPUS": "BUSAN",
    "AUMEL": "MELBOURNE",
    "AUSYD": "SYDNEY",
    "CAVAN": "VANCOUVER",
    "MYPKG": "PORT KLANG",
    "THLCH": "LAEM CHABANG",
    "VNSGN": "HO CHI MINH",
}

_MONTHS: dict[str, int] = {
    "JAN": 1, "JANUARY": 1,
    "FEB": 2, "FEBRUARY": 2,
    "MAR": 3, "MARCH": 3,
    "APR": 4, "APRIL": 4,
    "MAY": 5,
    "JUN": 6, "JUNE": 6,
    "JUL": 7, "JULY": 7,
    "AUG": 8, "AUGUST": 8,
    "SEP": 9, "SEPT": 9, "SEPTEMBER": 9,
    "OCT": 10, "OCTOBER": 10,
    "NOV": 11, "NOVEMBER": 11,
    "DEC": 12, "DECEMBER": 12,
}

_STOP_WORDS_GOODS: frozenset[str] = frozenset(
    {
        "OF", "THE", "AND", "FOR", "WITH", "IN", "ON", "TO", "A", "AN", "BY",
        "AS", "PER", "PACKED", "PCS", "PIECES", "UNITS", "SETS", "TOTAL",
        "MODEL", "TYPE", "SIZE", "MM", "CM", "KG", "G", "V", "W", "A", "M",
        "INDUSTRIAL", "STANDARD", "HIGH", "QUALITY", "NEW", "SERIES",
        "SKU", "ITEM", "CODE", "PART", "NO", "REF",
    }
)


@dataclass(frozen=True)
class DecimalParseResult:
    value: Decimal | None
    invalid: bool
    raw: str | None


def is_spreadsheet_error(raw: Any) -> bool:
    """Return True when raw represents an Excel/spreadsheet formula error token."""
    if raw is None:
        return False
    s = str(raw).strip().upper()
    if not s:
        return False
    return s in SPREADSHEET_ERROR_TOKENS or any(tok in s for tok in SPREADSHEET_ERROR_TOKENS)


def _normalize_numeric_magnitude(tok: str) -> str | None:
    """Normalize an unsigned numeric token supporting US and European decimal/thousands conventions.

    Examples:
      '1,234.56' -> '1234.56'
      '1.234,56' -> '1234.56'
      '1.234.567,89' -> '1234567.89'
      '12,50' -> '12.50'
      '0,500' -> '0.500'
      '1,234' -> '1234'
      '12.345' -> '12.345'
      '1.234.567' -> '1234567'
    """
    if not tok or not tok[0].isdigit() or not tok[-1].isdigit():
        return None
    has_dot = "." in tok
    has_comma = "," in tok
    if has_dot and has_comma:
        if tok.rfind(",") > tok.rfind("."):
            if _EU_THOUSANDS_COMMA_RE.match(tok):
                return tok.replace(".", "").replace(",", ".")
            return None
        if _US_THOUSANDS_DOT_RE.match(tok):
            return tok.replace(",", "")
        return None
    if has_comma:
        if tok.startswith("0,") and _PLAIN_COMMA_DEC_RE.match(tok):
            return tok.replace(",", ".")
        if _US_THOUSANDS_ONLY_RE.match(tok):
            return tok.replace(",", "")
        if _PLAIN_COMMA_DEC_RE.match(tok):
            return tok.replace(",", ".")
        return None
    if has_dot:
        if _EU_THOUSANDS_ONLY_RE.match(tok):
            return tok.replace(".", "")
        if _PLAIN_DOT_RE.match(tok):
            return tok
        return None
    if tok.isascii() and tok.isdigit():
        return tok
    return None


def safe_decimal(raw: Any) -> DecimalParseResult:
    """Parse strict finite Decimal without ever converting through IEEE-754 float.

    Supports accounting parentheses negatives '(50)' -> Decimal('-50'),
    European decimals '1.234,56' -> Decimal('1234.56'), currency symbols,
    and strictly rejects spreadsheet error tokens ('#DIV/0!', etc.) as invalid.
    """
    if raw is None:
        return DecimalParseResult(None, False, None)
    if isinstance(raw, bool):
        return DecimalParseResult(None, True, str(raw))
    if isinstance(raw, Decimal):
        if raw.is_nan() or raw.is_infinite():
            return DecimalParseResult(None, True, str(raw))
        return DecimalParseResult(raw, False, str(raw))
    if isinstance(raw, int):
        return DecimalParseResult(Decimal(raw), False, str(raw))
    s = str(raw).strip()
    if not s:
        return DecimalParseResult(None, False, "")
    if is_spreadsheet_error(s):
        return DecimalParseResult(None, True, s)
    low = s.lower()
    if low in ("nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity", "n/a", "null", "none"):
        return DecimalParseResult(None, True, s)

    work = s
    # Optional leading ISO currency code (e.g. "USD 1,234.56" or "EUR (50.00)")
    m_iso = re.match(r"^([A-Z]{3})\s+(.+)$", work)
    if m_iso and m_iso.group(1) in ISO_4217_CODES:
        work = m_iso.group(2).strip()

    # Optional leading currency symbol before accounting parens, e.g. "$(50.00)"
    if work and work[0] in _CURRENCY_SYMBOLS:
        work = work[1:].strip()

    negative = False
    if "(" in work or ")" in work:
        if work.startswith("(") and work.endswith(")") and work.count("(") == 1 and work.count(")") == 1:
            negative = True
            work = work[1:-1].strip()
        else:
            return DecimalParseResult(None, True, s)

    # Optional currency symbol inside parens, e.g. "($1,234.56)"
    if work and work[0] in _CURRENCY_SYMBOLS:
        work = work[1:].strip()

    # Optional leading ISO code inside parens, e.g. "(USD 50.00)"
    m_iso_in = re.match(r"^([A-Z]{3})\s+(.+)$", work)
    if m_iso_in and m_iso_in.group(1) in ISO_4217_CODES:
        work = m_iso_in.group(2).strip()

    if work.startswith(("+", "-")):
        if negative:
            # Reject ambiguous double sign such as "(-50)"
            return DecimalParseResult(None, True, s)
        negative = work[0] == "-"
        work = work[1:].strip()
        if work and work[0] in _CURRENCY_SYMBOLS:
            work = work[1:].strip()

    norm_mag = _normalize_numeric_magnitude(work)
    if norm_mag is None:
        return DecimalParseResult(None, True, s)
    cleaned = f"-{norm_mag}" if negative else norm_mag
    try:
        d = Decimal(cleaned)
    except InvalidOperation:
        return DecimalParseResult(None, True, s)
    if d.is_nan() or d.is_infinite():
        return DecimalParseResult(None, True, s)
    return DecimalParseResult(d, False, s)


def extract_numeric_and_unit(raw: str | None) -> tuple[str | None, str | None]:
    """Extract normalized decimal string and optional unit/currency from a raw cell string.

    Handles accounting parentheses negatives '(50)' -> '-50', European decimals '1.234,56' -> '1234.56',
    currency prefixes 'USD 1,234.56' -> ('1234.56', 'USD'), unit suffixes '120 CTNS' -> ('120', 'CTNS'),
    and strictly returns (None, None) on spreadsheet error tokens ('#DIV/0!', '#REF!', etc.).
    """
    if not raw or not str(raw).strip():
        return None, None
    s = str(raw).strip()
    if is_spreadsheet_error(s):
        return None, None

    # Fast path: whole cell parses cleanly as a pure formatted decimal
    direct = safe_decimal(s)
    if not direct.invalid and direct.value is not None:
        m_iso = re.match(r"^([A-Z]{3})\s+", s)
        iso_u = m_iso.group(1) if (m_iso and m_iso.group(1) in ISO_4217_CODES) else None
        return str(direct.value), iso_u

    # Pattern matching accounting parens OR signed/unsigned full numeric token (both US & EU) with optional prefix currency / suffix unit
    m = re.search(
        r"(?<!\w)(?:([A-Z]{3})\s+)?([$€£¥￥])?\s*"
        r"(?:\(\s*(?:([A-Z]{3})\s+)?([$€£¥￥])?\s*(\d+(?:[.,]\d+)*)\s*\)|([+-]?)\s*(?:[$€£¥￥]\s*)?(\d+(?:[.,]\d+)*))"
        r"(?:\s*([A-Za-z]+))?",
        s,
    )
    if not m:
        return None, None
    lead_iso = m.group(1) or m.group(3)
    paren_mag = m.group(5)
    sign = m.group(6) or ""
    plain_mag = m.group(7)
    trail_unit = m.group(8)

    if paren_mag is not None:
        norm = _normalize_numeric_magnitude(paren_mag)
        if norm is None:
            return None, None
        num_str = f"-{norm}"
    else:
        norm = _normalize_numeric_magnitude(plain_mag or "")
        if norm is None:
            return None, None
        num_str = f"-{norm}" if sign == "-" else norm

    unit = (trail_unit.upper() if trail_unit else None) or (lead_iso if (lead_iso and lead_iso in ISO_4217_CODES) else None)
    return num_str, unit


@dataclass(frozen=True)
class ParsedDate:
    value: datetime.date | None
    ambiguous: bool
    raw: str
    candidates: tuple[str, ...] = ()


def parse_trade_date(raw: str | None) -> ParsedDate:
    """Parse timezone-free calendar date in common export trade formats."""
    if raw is None or not str(raw).strip():
        return ParsedDate(None, False, "")
    s = " ".join(str(raw).strip().upper().split())

    # 1. YYYY-MM-DD or YYYY/MM/DD or YYYY.MM.DD
    m = re.match(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$", s)
    if m:
        try:
            return ParsedDate(datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3))), False, s)
        except ValueError:
            return ParsedDate(None, False, s)

    # 2. DD MMM YYYY or DD-MMM-YYYY (e.g. 15 DEC 2026)
    m = re.match(r"^(\d{1,2})[\s\-/]+([A-Z]{3,9})[\s\-/,]+(\d{4})$", s)
    if m and m.group(2) in _MONTHS:
        try:
            return ParsedDate(datetime.date(int(m.group(3)), _MONTHS[m.group(2)], int(m.group(1))), False, s)
        except ValueError:
            return ParsedDate(None, False, s)

    # 3. MMM DD, YYYY (e.g. DEC 15, 2026)
    m = re.match(r"^([A-Z]{3,9})[\s\-]+(\d{1,2}),?[\s\-]+(\d{4})$", s)
    if m and m.group(1) in _MONTHS:
        try:
            return ParsedDate(datetime.date(int(m.group(3)), _MONTHS[m.group(1)], int(m.group(2))), False, s)
        except ValueError:
            return ParsedDate(None, False, s)

    # 4. DD/MM/YYYY vs MM/DD/YYYY
    m = re.match(r"^(\d{1,2})[/\-](\d{1,2})[/\-](\d{4})$", s)
    if m:
        p1, p2, yr = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if p1 > 12 and 1 <= p2 <= 12:
            try:
                return ParsedDate(datetime.date(yr, p2, p1), False, s)
            except ValueError:
                return ParsedDate(None, False, s)
        if p2 > 12 and 1 <= p1 <= 12:
            try:
                return ParsedDate(datetime.date(yr, p1, p2), False, s)
            except ValueError:
                return ParsedDate(None, False, s)
        if 1 <= p1 <= 12 and 1 <= p2 <= 12:
            if p1 == p2:
                return ParsedDate(datetime.date(yr, p1, p2), False, s)
            c1 = datetime.date(yr, p2, p1).isoformat()
            c2 = datetime.date(yr, p1, p2).isoformat()
            return ParsedDate(None, True, s, candidates=(c1, c2))

    # 5. ISO-like prefix inside longer string (e.g. "2026-12-31 SINGAPORE")
    m = re.search(r"(\d{4}-\d{2}-\d{2})", s)
    if m:
        return parse_trade_date(m.group(1))
    m = re.search(r"(\d{1,2}\s+[A-Z]{3,9}\s+\d{4})", s)
    if m:
        return parse_trade_date(m.group(1))

    return ParsedDate(None, False, s)


def normalize_qty_unit(unit: str | None) -> tuple[str, Decimal]:
    """Return (canonical_dimension, multiplier_to_base)."""
    u = re.sub(r"[^A-Z]", "", (unit or "PCS").upper())
    if u in ("", "PC", "PCS", "PIECE", "PIECES", "EA", "EACH", "UNIT", "UNITS", "NO", "NOS", "SET", "SETS"):
        return "PCS", Decimal("1")
    if u in ("DOZ", "DOZEN", "DZ"):
        return "PCS", Decimal("12")
    if u == "GROSS":
        return "PCS", Decimal("144")
    if u in ("PR", "PAIR", "PAIRS"):
        return "PAIR", Decimal("1")
    if u in ("KG", "KGS", "KILOGRAM", "KILOGRAMS"):
        return "KG", Decimal("1")
    if u in ("MT", "TON", "TONS", "METRICTON"):
        return "KG", Decimal("1000")
    if u in ("M", "MTR", "METER", "METERS", "METRE", "METRES"):
        return "M", Decimal("1")
    return u, Decimal("1")


def normalize_package_unit(unit: str | None) -> str:
    u = re.sub(r"[^A-Z]", "", (unit or "CTNS").upper())
    if u in ("", "CTN", "CTNS", "CARTON", "CARTONS", "BOX", "BOXES", "CASE", "CASES"):
        return "CTNS"
    if u in ("PLT", "PLTS", "PALLET", "PALLETS"):
        return "PALLETS"
    if u in ("PKG", "PKGS", "PACKAGE", "PACKAGES"):
        return "PKGS"
    if u in ("BAG", "BAGS"):
        return "BAGS"
    if u in ("DRUM", "DRUMS"):
        return "DRUMS"
    if u in ("CRATE", "CRATES"):
        return "CRATES"
    return u


def weight_to_kg(val: Decimal, unit: str | None) -> Decimal:
    u = (unit or "kg").strip().lower()
    if u in ("lb", "lbs", "pound", "pounds"):
        return (val * Decimal("0.45359237")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if u in ("mt", "ton", "tons"):
        return val * Decimal("1000")
    if u in ("g", "gram", "grams"):
        return val / Decimal("1000")
    return val


def extract_incoterm_code(raw: str | None) -> str | None:
    if not raw or not str(raw).strip():
        return None
    s = str(raw).strip().upper()
    # Handle "FREIGHT COLLECT / FOB SHENZHEN" or "FOB SHANGHAI"
    parts = re.split(r"[/|]", s)
    for part in reversed(parts):
        toks = re.findall(r"[A-Z]+", part)
        if not toks:
            continue
        if toks[0] in INCOTERMS_2020 or toks[0] in ("DAT", "FOBB"):
            return toks[0]
        for t in toks:
            if t in INCOTERMS_2020 or t == "DAT":
                return t
        if len(parts) == 1:
            return toks[0]
    toks = re.findall(r"[A-Z]+", s)
    return toks[0] if toks else None


def normalize_port(raw: str | None) -> str | None:
    if not raw or not str(raw).strip():
        return None
    s = " ".join(str(raw).strip().upper().split())
    s = re.sub(r"^(PORT\s+OF\s+|SEAPORT\s+OF\s+)", "", s)
    # Direct UN/LOCODE match (5-letter code anywhere or standalone)
    code_only = re.sub(r"[^A-Z]", "", s)
    if code_only in UNLOCODE_PORTS:
        return UNLOCODE_PORTS[code_only]
    # Split off country after comma
    city = s.split(",")[0].strip()
    city = re.sub(r"\s+PORT$", "", city).strip()
    city_code = re.sub(r"[^A-Z]", "", city)
    if city_code in UNLOCODE_PORTS:
        return UNLOCODE_PORTS[city_code]
    return city


def normalize_hs_digits(hs: str | None) -> tuple[bool, str]:
    """Strip dots, hyphens and whitespace; valid HS code is 6-10 pure ASCII digits (leading zeros preserved)."""
    if not hs or not str(hs).strip():
        return False, ""
    cleaned = str(hs).strip().replace(".", "").replace(" ", "").replace("-", "")
    if cleaned.isascii() and cleaned.isdigit() and 6 <= len(cleaned) <= 10:
        return True, cleaned
    return False, cleaned


def normalize_shipping_marks(raw: str | None) -> str | None:
    if not raw or not str(raw).strip():
        return None
    s = " ".join(str(raw).strip().upper().split())
    if s in ("N/M", "NM", "NO MARK", "NO MARKS", "NONE"):
        return "N/M"
    return s


def extract_goods_keywords(text: str | None) -> set[str]:
    if not text:
        return set()
    up = text.upper()
    words = re.findall(r"[A-Z]{3,}", up)
    stems: set[str] = set()
    for w in words:
        if w in _STOP_WORDS_GOODS:
            continue
        stem = w[:-1] if len(w) > 4 and w.endswith("S") else w
        stems.add(stem)
    # Preserve CJK goods bigrams so multilingual descriptions are never silently dropped
    for run in _CJK_RUN_RE.findall(text):
        if len(run) <= 2:
            stems.add(run)
        else:
            for i in range(len(run) - 1):
                stems.add(run[i : i + 2])
    return stems


def extract_model_codes(text: str | None) -> set[str]:
    """Extract specific alphanumeric model/size codes (e.g. M8, M10, 24V, 48V, SKU-001)."""
    if not text:
        return set()
    raw_codes = _MODEL_CODE_RE.findall(text.upper())
    ignore = {"3M", "2M", "1M"}
    out: set[str] = set()
    for c in raw_codes:
        if c in ignore:
            continue
        # Exclude pure HS-like digits or generic single-letter quantity/unit tags
        if re.match(r"^\d+(?:PCS|KG|KGS|CTN|CTNS|CBM|MM|CM)$", c):
            continue
        out.add(c)
    return out


def is_same_as_consignee(raw: str | None) -> bool:
    if not raw:
        return False
    cleaned = re.sub(r"[^A-Z]", "", str(raw).upper())
    return cleaned in ("SAMEASCONSIGNEE", "SAMEASABOVE", "SAMEASAPPLICANT", "ASCONSIGNEE")


def _linear_tokenize_entity(text: str) -> list[str]:
    """O(n) Unicode-aware tokenization preserving CJK ideographs, non-Latin letters, legal suffixes, and digits."""
    # NFKC normalizes full-width Latin/digits while keeping distinct Chinese/Japanese/Korean characters intact
    norm = unicodedata.normalize("NFKC", text).upper()
    return _ENTITY_TOKEN_RE.findall(norm)


def dual_layer_entity_diff(raw_a: str, raw_b: str) -> dict[str, Any]:
    """Two-layer Unicode-aware entity comparator:
    Layer 1: Strip B/L 35-char line wraps & extra whitespace -> LINE_WRAP_ONLY (INFO, never P0).
    Layer 2: Strict Unicode token comparison catching Pvt Ltd vs Private Limited, CJK drift (上海甲公司 vs 上海乙公司), zip/street drift.
    """
    flat_a = " ".join(raw_a.split())
    flat_b = " ".join(raw_b.split())

    if unicodedata.normalize("NFKC", flat_a).upper() == unicodedata.normalize("NFKC", flat_b).upper():
        if raw_a.strip() == raw_b.strip():
            return {"diff_kind": "IDENTICAL", "diff_segments": []}
        return {
            "diff_kind": "LINE_WRAP_ONLY",
            "diff_segments": [{"op": "line_wrap", "a": raw_a, "b": raw_b}],
        }

    toks_a = _linear_tokenize_entity(flat_a)
    toks_b = _linear_tokenize_entity(flat_b)

    # Safeguard: distinct non-empty strings must NEVER collapse to equivalent empty token lists
    if (not toks_a or not toks_b) and flat_a != flat_b:
        return {
            "diff_kind": "SUBSTANTIVE_DRIFT",
            "diff_segments": [{"op": "replace", "a": flat_a, "b": flat_b}],
        }

    if toks_a == toks_b:
        return {
            "diff_kind": "LINE_WRAP_ONLY",
            "diff_segments": [{"op": "punctuation_only", "a": flat_a, "b": flat_b}],
        }

    sm = difflib.SequenceMatcher(a=toks_a, b=toks_b, autojunk=False)
    segments: list[dict[str, str]] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        seg_a_toks = toks_a[i1:i2]
        seg_b_toks = toks_b[j1:j2]
        # Join CJK tokens cleanly without spurious spaces; join Latin tokens with spaces
        def _join_seg(ts: list[str]) -> str:
            if not ts:
                return ""
            if all(len(t) == 1 and ord(t) > 0x2E80 for t in ts):
                return "".join(ts)
            return " ".join(ts)

        segments.append(
            {
                "op": tag,
                "a": _join_seg(seg_a_toks),
                "b": _join_seg(seg_b_toks),
            }
        )
    return {"diff_kind": "SUBSTANTIVE_DRIFT", "diff_segments": segments}


def strict_char_diff(raw_a: str, raw_b: str) -> list[dict[str, Any]]:
    """Strict case-sensitive character-level diff (catches 0/O, 1/I in L/C numbers)."""
    a = raw_a.strip()
    b = raw_b.strip()
    if a == b:
        return []
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    diffs: list[dict[str, Any]] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        diffs.append(
            {
                "op": tag,
                "pos_a": i1 + 1,
                "pos_b": j1 + 1,
                "a": a[i1:i2],
                "b": b[j1:j2],
            }
        )
    return diffs
