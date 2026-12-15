"""L1 deterministic PDF extractor with CropBox/Rotate normalized [0,1] rects and cross-page table stitching."""

from __future__ import annotations

import io
from typing import Any

import pdfplumber

from doc_core.errors import GateRejectionError
from doc_core.models import GateReport, ParsedDocument, PdfNormRect, TableCell, TableGrid, TextBlock
from doc_core.slicing import parse_and_validate_page_ranges


def _clamp01(v: float) -> float:
    return max(0.0, min(1.0, float(v)))


def _visual_cropbox(page: Any) -> tuple[float, float, float, float]:
    """Return the visible CropBox (vx0, vy0, vx1, vy1) in pdfplumber's rotated top-left space.

    Matches pdf.js PageViewport semantics (CropBox clamped to MediaBox, rotated by /Rotate).
    Note: pdfplumber already rotates character & table coords into visual space, but its own
    page.bbox ignores CropBox and page.cropbox is inconsistent under 90/180/270 rotations,
    so we derive the exact visual CropBox directly from raw pdfminer mediabox/cropbox + rotation.
    """
    bx0, by0, bx1, by1 = [float(v) for v in page.bbox]
    page_obj = getattr(page, "page_obj", None)
    raw_mb = getattr(page_obj, "mediabox", None) if page_obj is not None else None
    raw_cb = getattr(page_obj, "cropbox", None) if page_obj is not None else None

    if not raw_mb or len(raw_mb) != 4:
        return bx0, by0, bx1, by1

    mx0, my0, mx1, my1 = [float(v) for v in raw_mb]
    if raw_cb and len(raw_cb) == 4:
        cx0, cy0, cx1, cy1 = [float(v) for v in raw_cb]
        cx0, cy0 = max(mx0, min(cx0, cx1)), max(my0, min(cy0, cy1))
        cx1, cy1 = min(mx1, max(cx0, cx1)), min(my1, max(cy0, cy1))
    else:
        cx0, cy0, cx1, cy1 = mx0, my0, mx1, my1

    rot = int(getattr(page, "rotation", 0) or 0) % 360
    if rot == 0:
        vx0, vy0, vx1, vy1 = cx0 - mx0, my1 - cy1, cx1 - mx0, my1 - cy0
    elif rot == 90:
        vx0, vy0, vx1, vy1 = cy0 - my0, cx0 - mx0, cy1 - my0, cx1 - mx0
    elif rot == 180:
        vx0, vy0, vx1, vy1 = mx1 - cx1, cy0 - my0, mx1 - cx0, cy1 - my0
    elif rot == 270:
        vx0, vy0, vx1, vy1 = my1 - cy1, mx1 - cx1, my1 - cy0, mx1 - cx0
    else:
        return bx0, by0, bx1, by1

    return bx0 + vx0, by0 + vy0, bx0 + vx1, by0 + vy1


def _normalize_rect(page: Any, x0: float, top: float, x1: float, bottom: float, physical_page: int) -> PdfNormRect:
    """Convert pdfplumber visual bbox into [0,1] visual coordinates consistent with pdf.js."""
    vx0, vy0, vx1, vy1 = _visual_cropbox(page)
    vw = vx1 - vx0
    vh = vy1 - vy0
    if vw <= 0 or vh <= 0:
        return PdfNormRect(page=physical_page, x0=0.0, y0=0.0, x1=0.0, y1=0.0)

    nx0 = (float(x0) - vx0) / vw
    nx1 = (float(x1) - vx0) / vw
    ny0 = (float(top) - vy0) / vh
    ny1 = (float(bottom) - vy0) / vh

    rx0, rx1 = _clamp01(min(nx0, nx1)), _clamp01(max(nx0, nx1))
    ry0, ry1 = _clamp01(min(ny0, ny1)), _clamp01(max(ny0, ny1))
    return PdfNormRect(page=physical_page, x0=rx0, y0=ry0, x1=rx1, y1=ry1)


def _extract_page_words(page: Any, *, x_tolerance: float = 3.0) -> list[dict[str, Any]]:
    """Extract words respecting PDF /Rotate reading direction so rotated text is never split or reversed."""
    rot = int(getattr(page, "rotation", 0) or 0) % 360
    if rot == 90:
        return (
            page.extract_words(
                x_tolerance=x_tolerance,
                keep_blank_chars=False,
                use_text_flow=False,
                line_dir="ttb",
                char_dir="ltr",
                line_dir_rotated="rtl",
                char_dir_rotated="ttb",
            )
            or []
        )
    if rot == 180:
        return (
            page.extract_words(
                x_tolerance=x_tolerance,
                keep_blank_chars=False,
                use_text_flow=False,
                line_dir="btt",
                char_dir="rtl",
            )
            or []
        )
    if rot == 270:
        return (
            page.extract_words(
                x_tolerance=x_tolerance,
                keep_blank_chars=False,
                use_text_flow=False,
                line_dir="ttb",
                char_dir="ltr",
                line_dir_rotated="ltr",
                char_dir_rotated="btt",
            )
            or []
        )
    return page.extract_words(x_tolerance=x_tolerance, keep_blank_chars=False, use_text_flow=False) or []


def _bbox_union(
    b1: tuple[float, float, float, float],
    b2: tuple[float, float, float, float],
) -> tuple[float, float, float, float]:
    return (
        min(float(b1[0]), float(b2[0])),
        min(float(b1[1]), float(b2[1])),
        max(float(b1[2]), float(b2[2])),
        max(float(b1[3]), float(b2[3])),
    )


def _reconstruct_row_split_tokens(
    row_texts: list[str],
    row_bboxes: list[tuple[float, float, float, float] | None],
    tight_words: list[dict[str, Any]],
    page: Any,
) -> tuple[list[str], list[tuple[float, float, float, float] | None]]:
    """Reconstruct single physical tokens split across interior or trailing table cell borders.

    Uses both geometric evidence (a tight-tolerance physical word straddling the cell border)
    and lexical evidence (left cell's trailing fragment + right cell's leading fragment == word)
    so genuinely distinct adjacent column values are never merged, and expands the owning cell's
    bbox to the union of contributing glyph/cell boxes.
    """
    texts = list(row_texts)
    bboxes = list(row_bboxes)
    ncols = len(texts)
    if ncols == 0:
        return texts, bboxes

    # 1. Recover glyphs slightly overflowing the rightmost cell border
    last_bbox = bboxes[-1]
    if last_bbox is not None:
        ext_x1 = min(float(page.bbox[2]), float(last_bbox[2]) + 40.0)
        if ext_x1 > float(last_bbox[2]):
            try:
                ext_txt = (
                    page.crop((float(last_bbox[0]), float(last_bbox[1]), ext_x1, float(last_bbox[3])))
                    .extract_text()
                    or ""
                ).strip()
                if len(ext_txt) > len(texts[-1]):
                    texts[-1] = ext_txt
                    # Expand rightmost bbox to enclose overflowing words on this row
                    for w in tight_words:
                        wy = (float(w["top"]) + float(w["bottom"])) / 2.0
                        if float(last_bbox[1]) - 1.5 <= wy <= float(last_bbox[3]) + 1.5:
                            if float(w["x0"]) >= float(last_bbox[0]) - 1.0 and float(w["x1"]) <= ext_x1 + 1.0:
                                bboxes[-1] = _bbox_union(
                                    bboxes[-1] or last_bbox,
                                    (float(w["x0"]), float(w["top"]), float(w["x1"]), float(w["bottom"])),
                                )
            except Exception:
                pass

    # 2. Reconstruct tokens split across interior cell borders (left-to-right)
    for c_idx in range(ncols - 1):
        b_left = bboxes[c_idx]
        b_right = bboxes[c_idx + 1]
        if b_left is None or b_right is None:
            continue
        border_x = float(b_left[2])
        row_y0 = min(float(b_left[1]), float(b_right[1])) - 1.5
        row_y1 = max(float(b_left[3]), float(b_right[3])) + 1.5

        straddling = [
            w
            for w in tight_words
            if row_y0 <= (float(w["top"]) + float(w["bottom"])) / 2.0 <= row_y1
            and float(b_left[0]) - 1.5 <= float(w["x0"]) < border_x - 0.25
            and float(w["x1"]) > border_x + 0.25
        ]
        if not straddling:
            continue

        straddling.sort(key=lambda item: float(item["x0"]))
        for w in straddling:
            wt = str(w.get("text", "")).strip()
            if len(wt) < 2:
                continue
            left_txt = texts[c_idx]
            right_txt = texts[c_idx + 1]
            if not left_txt or not right_txt:
                continue

            left_parts = left_txt.split()
            right_parts = right_txt.split()
            if not left_parts or not right_parts:
                continue
            left_tail = left_parts[-1]
            right_head = right_parts[0]

            # Exact split match (e.g. "6" + ".30" == "6.30" or "1" + "1.10" == "11.10")
            # Also handle suffix-attached left fragment (e.g. "CBM:6" + ".30" where wt == "6.30")
            matched_suffix: str | None = None
            if left_tail + right_head == wt:
                matched_suffix = right_head
            elif wt.endswith(right_head) and len(wt) > len(right_head):
                expected_prefix = wt[: len(wt) - len(right_head)]
                if expected_prefix and left_tail.endswith(expected_prefix):
                    matched_suffix = right_head

            if matched_suffix is None:
                continue

            # Append split tail directly to left cell and strip it from right cell
            texts[c_idx] = left_txt + matched_suffix
            idx_pos = right_txt.find(matched_suffix)
            if idx_pos >= 0:
                texts[c_idx + 1] = (right_txt[:idx_pos] + right_txt[idx_pos + len(matched_suffix) :]).strip()
            bboxes[c_idx] = _bbox_union(
                bboxes[c_idx] or b_left,
                (float(w["x0"]), float(w["top"]), float(w["x1"]), float(w["bottom"])),
            )

    return texts, bboxes


def _header_fingerprint(row_cells: list[TableCell]) -> tuple[str, ...]:
    return tuple(" ".join(c.raw_text.split()).lower() for c in row_cells)


def _is_summary_footer_row(row_cells: list[TableCell]) -> bool:
    for c in row_cells:
        t = " ".join(c.raw_text.split()).lower()
        if not t:
            continue
        return t.startswith(("total", "grand total", "subtotal", "sub-total", "合计", "总计", "小计"))
    return False


def _is_numeric_like_cell(txt: str) -> bool:
    s = txt.strip()
    if not s:
        return False
    cleaned = s.strip("()+- ").lstrip("$€£¥￥").rstrip("%").replace(",", "").replace(".", "").replace("/", "").replace("-", "").replace(" ", "")
    return bool(cleaned) and cleaned.isdigit()


def _looks_like_header_row(row_cells: list[TableCell]) -> bool:
    """Domain-agnostic heuristic identifying a column-header row vs a data or summary row."""
    if not row_cells or _is_summary_footer_row(row_cells):
        return False
    non_empty = [" ".join(c.raw_text.split()) for c in row_cells if c.raw_text.strip()]
    if len(non_empty) < 2:
        return False
    first_non_empty = row_cells[0].raw_text.strip()
    if first_non_empty and first_non_empty.isdigit():
        return False
    alpha_count = sum(1 for t in non_empty if any(ch.isalpha() for ch in t))
    num_count = sum(1 for t in non_empty if _is_numeric_like_cell(t))
    return alpha_count >= max(2, len(non_empty) // 2) and (num_count / len(non_empty)) <= 0.30


def _row_col_spans(row_cells: list[TableCell]) -> list[tuple[float, float]]:
    spans: list[tuple[float, float]] = []
    for c in row_cells:
        if isinstance(c.anchor, PdfNormRect):
            spans.append((c.anchor.x0, c.anchor.x1))
        else:
            spans.append((0.0, 0.0))
    return spans


def _col_spans_aligned(
    spans_a: list[tuple[float, float]],
    spans_b: list[tuple[float, float]],
    tol: float = 0.035,
) -> bool:
    if len(spans_a) != len(spans_b) or not spans_a:
        return False
    for (ax0, ax1), (bx0, bx1) in zip(spans_a, spans_b, strict=True):
        if abs(ax0 - bx0) > tol or abs(ax1 - bx1) > tol:
            return False
    return True


def _cell_shape_class(txt: str) -> str:
    """Domain-agnostic lexical shape class for headerless table continuation checks (P1-12)."""
    s = " ".join((txt or "").split())
    if not s:
        return "empty"
    if s.isdigit():
        return "int"
    if _is_numeric_like_cell(s):
        return "num"
    has_alpha = any(ch.isalpha() for ch in s)
    has_digit = any(ch.isdigit() for ch in s)
    if has_alpha and has_digit:
        return "alnum"
    return "text"


def _headerless_continuation_compatible(
    prev_rows: list[list[TableCell]],
    cur_rows: list[list[TableCell]],
) -> bool:
    """Require concrete continuation evidence before merging a headerless next-page table (P1-12)."""
    if not prev_rows or not cur_rows:
        return False
    prev_body = [r for r in prev_rows if not _is_summary_footer_row(r)]
    cur_body = [r for r in cur_rows if not _is_summary_footer_row(r)]
    if not prev_body or not cur_body:
        return False
    ncols = len(prev_body[0])
    cur_first = cur_body[0]
    if len(cur_first) != ncols:
        return False

    # 1. If the previous table uses positive integer row numbering in col 0, require monotonic continuation
    prev_col0 = [" ".join(r[0].raw_text.split()) for r in prev_body if r[0].raw_text.strip()]
    if prev_col0 and all(v.isdigit() for v in prev_col0):
        cur_c0 = " ".join(cur_first[0].raw_text.split())
        if not cur_c0.isdigit():
            return False
        if int(cur_c0) <= int(prev_col0[-1]):
            return False

    # 2. Check per-column numeric vs non-numeric profile compatibility
    prev_sample = prev_body[-min(len(prev_body), 5) :]
    cur_sample = cur_body[: min(len(cur_body), 3)]
    checked_cols = 0
    matched_cols = 0
    for c_idx in range(ncols):
        p_classes = [_cell_shape_class(r[c_idx].raw_text) for r in prev_sample]
        p_non_empty = [cls for cls in p_classes if cls != "empty"]
        c_classes = [_cell_shape_class(r[c_idx].raw_text) for r in cur_sample]
        c_non_empty = [cls for cls in c_classes if cls != "empty"]
        if not p_non_empty or not c_non_empty:
            continue
        checked_cols += 1
        p_all_num = all(cls in ("int", "num") for cls in p_non_empty)
        c_all_num = all(cls in ("int", "num") for cls in c_non_empty)
        p_all_alpha = all(cls == "text" for cls in p_non_empty)
        c_all_alpha = all(cls == "text" for cls in c_non_empty)
        # Hard mismatch: a consistently numeric column suddenly turns purely non-numeric (or vice versa)
        if p_all_num and not any(cls in ("int", "num") for cls in c_non_empty):
            return False
        if p_all_alpha and c_all_num:
            return False
        if (p_all_num == c_all_num) and not (p_all_alpha and not any(cls in ("text", "alnum") for cls in c_non_empty)):
            matched_cols += 1

    if checked_cols == 0:
        return False
    return (matched_cols / checked_cols) >= 0.75


def parse_pdf(
    data: bytes,
    gate_report: GateReport,
    *,
    page_range: str | None = None,
) -> ParsedDocument:
    """Deterministically extract text blocks, normalized rects, and stitched tables from a PDF."""
    if gate_report.gate_status == "BLOCKED":
        raise GateRejectionError(gate_report.gate_error_code or "BLOCKED")
    if gate_report.gate_status != "PASSED_L1":
        raise GateRejectionError(gate_report.gate_error_code or gate_report.gate_status)

    selected_pages: set[int] | None = None
    if page_range:
        parsed_ranges = parse_and_validate_page_ranges([page_range], gate_report.page_count)
        selected_pages = {p for grp in parsed_ranges for p in grp}

    text_blocks: list[TextBlock] = []
    full_text_parts: list[str] = []
    raw_tables: list[dict[str, Any]] = []

    with pdfplumber.open(io.BytesIO(data)) as pdf:
        total_pages = len(pdf.pages)
        for idx, page in enumerate(pdf.pages, start=1):
            if selected_pages is not None and idx not in selected_pages:
                continue

            vx0, vy0, vx1, vy1 = _visual_cropbox(page)
            page_aspect = (vx1 - vx0) / max(vy1 - vy0, 1.0)

            page_text = (page.extract_text() or "").strip()
            if page_text:
                full_text_parts.append(page_text)

            words = _extract_page_words(page)
            for w in words:
                txt = str(w.get("text", "")).strip()
                if not txt:
                    continue
                rect = _normalize_rect(
                    page,
                    float(w["x0"]),
                    float(w["top"]),
                    float(w["x1"]),
                    float(w["bottom"]),
                    idx,
                )
                text_blocks.append(
                    TextBlock(
                        text=txt,
                        anchor=rect,
                        source="L1_NATIVE",
                        confidence=1.0,
                        requires_human_review=False,
                        low_confidence=False,
                    )
                )

            found_tables = page.find_tables() or []
            tight_words = _extract_page_words(page, x_tolerance=1.5) if found_tables else []
            page_tables: list[dict[str, Any]] = []
            for tbl in found_tables:
                extracted = tbl.extract() or []
                tbl_rows = getattr(tbl, "rows", []) or []
                grid_rows: list[list[TableCell]] = []
                raw_col_spans: list[tuple[float, float]] | None = None
                for r_idx, row_vals in enumerate(extracted):
                    cell_bboxes = tbl_rows[r_idx].cells if r_idx < len(tbl_rows) else []
                    raw_texts = ["" if raw_v is None else str(raw_v).strip() for raw_v in row_vals]
                    raw_bboxes: list[tuple[float, float, float, float] | None] = [
                        tuple(float(v) for v in cell_bboxes[c_idx]) if (c_idx < len(cell_bboxes) and cell_bboxes[c_idx] is not None) else None
                        for c_idx in range(len(row_vals))
                    ]
                    if raw_col_spans is None and raw_bboxes and all(b is not None for b in raw_bboxes):
                        raw_col_spans = [
                            (
                                _normalize_rect(page, b[0], b[1], b[2], b[3], idx).x0,
                                _normalize_rect(page, b[0], b[1], b[2], b[3], idx).x1,
                            )
                            for b in raw_bboxes
                            if b is not None
                        ]

                    fixed_texts, fixed_bboxes = _reconstruct_row_split_tokens(raw_texts, raw_bboxes, tight_words, page)
                    row_cells: list[TableCell] = []
                    for c_idx, cell_txt in enumerate(fixed_texts):
                        bbox = fixed_bboxes[c_idx]
                        if bbox is not None:
                            rect = _normalize_rect(page, bbox[0], bbox[1], bbox[2], bbox[3], idx)
                        else:
                            tb = tbl.bbox
                            rect = _normalize_rect(page, tb[0], tb[1], tb[2], tb[3], idx)
                        row_cells.append(
                            TableCell(
                                raw_text=cell_txt,
                                value=cell_txt,
                                anchor=rect,
                            )
                        )
                    if any(c.raw_text for c in row_cells):
                        grid_rows.append(row_cells)
                if grid_rows:
                    tbl_top_y = float(tbl.bbox[1]) if getattr(tbl, "bbox", None) else 0.0
                    # Check if non-running-header text (e.g. a new section title) appears above this table on the page
                    page_y0_limit = float(page.bbox[1]) + 0.05 * float(page.height or 1.0)
                    has_preceding_text = any(
                        float(w["bottom"]) <= tbl_top_y - 4.0 and float(w["top"]) >= page_y0_limit
                        for w in words
                        if str(w.get("text", "")).strip()
                    )
                    page_tables.append(
                        {
                            "page": idx,
                            "rows": grid_rows,
                            "col_spans": raw_col_spans or _row_col_spans(grid_rows[0]),
                            "aspect": page_aspect,
                            "has_preceding_text": has_preceding_text,
                        }
                    )
            for t_pos, entry in enumerate(page_tables):
                entry["is_first_on_page"] = t_pos == 0
                entry["is_last_on_page"] = t_pos == len(page_tables) - 1
                raw_tables.append(entry)

    # Stitch contiguous cross-page tables only when geometry, orientation, continuation, and headers align
    stitched: list[TableGrid] = []
    stitched_meta: list[dict[str, Any]] = []
    for entry in raw_tables:
        phys_page: int = entry["page"]
        grid_rows: list[list[TableCell]] = entry["rows"]
        col_count = len(grid_rows[0])

        can_stitch = False
        drop_repeated_header = False
        if (
            stitched
            and stitched[-1].rows
            and col_count >= 3
            and len(stitched[-1].rows[0]) == col_count
            and stitched[-1].page_span[-1] == phys_page - 1
            and stitched_meta[-1]["is_last_on_page"]
            and entry["is_first_on_page"]
            and abs(stitched_meta[-1]["aspect"] - entry["aspect"]) < 0.15
            and not _is_summary_footer_row(stitched[-1].rows[-1])
            and _col_spans_aligned(stitched_meta[-1]["col_spans"], entry["col_spans"])
        ):
            prev = stitched[-1]
            prev_hdr = tuple(h.lower() for h in prev.headers)
            cur_first = _header_fingerprint(grid_rows[0])
            if prev_hdr and cur_first == prev_hdr:
                can_stitch = True
                drop_repeated_header = True
            elif (
                not _looks_like_header_row(grid_rows[0])
                and not entry.get("has_preceding_text", False)
                and _headerless_continuation_compatible(prev.rows, grid_rows)
            ):
                can_stitch = True
                drop_repeated_header = False

        if can_stitch:
            prev = stitched[-1]
            rows_to_add = grid_rows[1:] if drop_repeated_header else grid_rows
            prev.rows.extend(rows_to_add)
            if phys_page not in prev.page_span:
                prev.page_span.append(phys_page)
            stitched_meta[-1]["is_last_on_page"] = entry["is_last_on_page"]
            stitched_meta[-1]["aspect"] = entry["aspect"]
            stitched_meta[-1]["col_spans"] = entry["col_spans"]
        else:
            if col_count >= 3 and len(grid_rows) >= 2 and _looks_like_header_row(grid_rows[0]):
                headers = [" ".join(c.raw_text.split()) for c in grid_rows[0]]
                body_rows = grid_rows[1:]
            else:
                headers = []
                body_rows = grid_rows
            stitched.append(
                TableGrid(
                    table_index=len(stitched),
                    sheet_name=None,
                    page_span=[phys_page],
                    headers=headers,
                    rows=body_rows,
                )
            )
            stitched_meta.append(
                {
                    "is_last_on_page": entry["is_last_on_page"],
                    "aspect": entry["aspect"],
                    "col_spans": entry["col_spans"],
                }
            )

    return ParsedDocument(
        sha256_hash=gate_report.sha256_hash,
        filename=gate_report.filename,
        parse_tier="L1",
        status="ok",
        requires_human_review=False,
        page_count=total_pages,
        text_blocks=text_blocks,
        tables=stitched,
        full_text="\n".join(full_text_parts),
        min_confidence=1.0,
        avg_confidence=1.0,
    )
