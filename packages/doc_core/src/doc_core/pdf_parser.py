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


def _extract_page_words(page: Any) -> list[dict[str, Any]]:
    """Extract words respecting PDF /Rotate reading direction so rotated text is never split or reversed."""
    rot = int(getattr(page, "rotation", 0) or 0) % 360
    if rot == 90:
        return (
            page.extract_words(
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
                keep_blank_chars=False,
                use_text_flow=False,
                line_dir="ttb",
                char_dir="ltr",
                line_dir_rotated="ltr",
                char_dir_rotated="btt",
            )
            or []
        )
    return page.extract_words(keep_blank_chars=False, use_text_flow=False) or []


def _header_fingerprint(row_cells: list[TableCell]) -> tuple[str, ...]:
    return tuple(" ".join(c.raw_text.split()).lower() for c in row_cells)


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
    raw_tables: list[tuple[int, list[list[TableCell]]]] = []

    with pdfplumber.open(io.BytesIO(data)) as pdf:
        total_pages = len(pdf.pages)
        for idx, page in enumerate(pdf.pages, start=1):
            if selected_pages is not None and idx not in selected_pages:
                continue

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
            for tbl in found_tables:
                extracted = tbl.extract() or []
                tbl_rows = getattr(tbl, "rows", []) or []
                grid_rows: list[list[TableCell]] = []
                for r_idx, row_vals in enumerate(extracted):
                    cell_bboxes = tbl_rows[r_idx].cells if r_idx < len(tbl_rows) else []
                    row_cells: list[TableCell] = []
                    for c_idx, raw_v in enumerate(row_vals):
                        cell_txt = "" if raw_v is None else str(raw_v).strip()
                        bbox = cell_bboxes[c_idx] if c_idx < len(cell_bboxes) else None
                        if bbox is not None:
                            # Recover glyphs slightly overflowing the rightmost cell border (common in dense tabular PDFs)
                            if c_idx == len(row_vals) - 1:
                                ext_x1 = min(float(page.bbox[2]), float(bbox[2]) + 40.0)
                                if ext_x1 > float(bbox[2]):
                                    try:
                                        ext_txt = (
                                            page.crop((float(bbox[0]), float(bbox[1]), ext_x1, float(bbox[3])))
                                            .extract_text()
                                            or ""
                                        ).strip()
                                        if len(ext_txt) > len(cell_txt):
                                            cell_txt = ext_txt
                                    except Exception:
                                        pass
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
                    raw_tables.append((idx, grid_rows))

    # Stitch contiguous cross-page tables with matching column count & repeated header detection
    stitched: list[TableGrid] = []
    for phys_page, grid_rows in raw_tables:
        col_count = len(grid_rows[0])
        if (
            stitched
            and stitched[-1].rows
            and len(stitched[-1].rows[0]) == col_count
            and stitched[-1].page_span[-1] == phys_page - 1
            and col_count >= 3
        ):
            prev = stitched[-1]
            prev_hdr = tuple(h.lower() for h in prev.headers)
            cur_first = _header_fingerprint(grid_rows[0])
            rows_to_add = grid_rows[1:] if (prev_hdr and cur_first == prev_hdr) else grid_rows
            prev.rows.extend(rows_to_add)
            if phys_page not in prev.page_span:
                prev.page_span.append(phys_page)
        else:
            # Determine if first row looks like a header (multi-column tables >= 3 cols)
            if col_count >= 3 and len(grid_rows) >= 2:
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
