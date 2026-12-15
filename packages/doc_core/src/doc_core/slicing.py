"""Page range parsing and validation utilities."""

from __future__ import annotations

import re

from doc_core.errors import InvalidPageRangeError

_RANGE_TOKEN = re.compile(r"^\s*(\d+)(?:\s*-\s*(\d+))?\s*$")


def parse_and_validate_page_ranges(range_specs: list[str], total_pages: int) -> list[list[int]]:
    """Parse one or more page range specs (e.g. ['1-2', '3-5']) and reject overlaps/bounds errors."""
    if total_pages < 1:
        raise InvalidPageRangeError("OUT_OF_BOUNDS", "Document has no valid pages.")

    result: list[list[int]] = []
    seen_pages: set[int] = set()

    for raw_spec in range_specs:
        if not raw_spec or not raw_spec.strip():
            raise InvalidPageRangeError("INVALID_FORMAT", "Empty page range specification.")
        pages_for_spec: list[int] = []
        for token in raw_spec.split(","):
            m = _RANGE_TOKEN.match(token)
            if not m:
                raise InvalidPageRangeError("INVALID_FORMAT", f"Invalid page range token: '{token}'")
            start = int(m.group(1))
            end = int(m.group(2)) if m.group(2) is not None else start
            if start < 1 or end < 1 or start > total_pages or end > total_pages:
                raise InvalidPageRangeError(
                    "OUT_OF_BOUNDS",
                    f"Page range '{token.strip()}' out of bounds for 1..{total_pages}.",
                )
            if start > end:
                raise InvalidPageRangeError(
                    "REVERSED_RANGE",
                    f"Page range '{token.strip()}' has start > end.",
                )
            for p in range(start, end + 1):
                if p in seen_pages:
                    raise InvalidPageRangeError(
                        "OVERLAPPING_RANGES",
                        f"Page {p} appears in overlapping page ranges.",
                    )
                seen_pages.add(p)
                pages_for_spec.append(p)
        result.append(pages_for_spec)
    return result
