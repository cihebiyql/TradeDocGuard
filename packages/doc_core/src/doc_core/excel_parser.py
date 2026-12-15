"""L1 deterministic Excel (.xlsx & .xls) parser with merged-cell forward fill and 1-based ExcelCellRef."""

from __future__ import annotations

import datetime
import io
import math
from decimal import Decimal
from typing import Any

import openpyxl
import xlrd

from doc_core.errors import GateRejectionError, SheetNotFoundError
from doc_core.models import ExcelCellRef, GateReport, ParsedDocument, TableCell, TableGrid, TextBlock

EXCEL_ERROR_TOKENS = {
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


def _float_to_clean_decimal(val: float) -> Decimal:
    """Convert an IEEE-754 float to Decimal preserving full precision while removing binary tail noise.

    Avoids arbitrary 12-significant-digit truncation (e.g. preserves 123456789012.345 exactly),
    while snapping genuine binary representation noise such as 0.1 + 0.2 -> 0.30000000000000004 -> 0.3.
    """
    d_exact = Decimal(repr(val))
    d_15 = Decimal(f"{val:.15g}")
    if d_15 != 0 and abs(d_exact - d_15) / abs(d_15) < Decimal("1e-14"):
        sig_exact = len(d_exact.normalize().as_tuple().digits)
        sig_15 = len(d_15.normalize().as_tuple().digits)
        if sig_exact - sig_15 >= 3:
            return d_15
    return d_exact


def _format_cell_value(val: Any, *, force_error: bool = False) -> tuple[str, Any, str | None]:
    if val is None:
        return "", None, None
    if force_error:
        err_tok = str(val).strip().upper() or "#VALUE!"
        return err_tok, None, err_tok
    if isinstance(val, bool):
        return ("TRUE" if val else "FALSE"), val, None
    if isinstance(val, (datetime.datetime, datetime.date)):
        s = val.strftime("%Y-%m-%d")
        return s, s, None
    if isinstance(val, int):
        return str(val), val, None
    if isinstance(val, Decimal):
        if val.is_nan() or val.is_infinite():
            return "#NUM!", None, "#NUM!"
        s = format(val.normalize(), "f")
        if "." in s:
            s = s.rstrip("0").rstrip(".")
        return s, val, None
    if isinstance(val, float):
        if math.isnan(val) or math.isinf(val):
            return "#NUM!", None, "#NUM!"
        d = _float_to_clean_decimal(val)
        s = format(d.normalize(), "f")
        if "." in s:
            s = s.rstrip("0").rstrip(".")
        return s, d, None
    s = str(val).strip()
    if s.upper() in EXCEL_ERROR_TOKENS:
        return s.upper(), None, s.upper()
    return s, s, None


def _trim_trailing_empty_rows(rows: list[list[TableCell]]) -> list[list[TableCell]]:
    last_non_empty = -1
    for i, row in enumerate(rows):
        if any(c.raw_text != "" or c.cell_error is not None for c in row):
            last_non_empty = i
    if last_non_empty == -1:
        return []
    return rows[: last_non_empty + 1]


def _parse_xlsx(data: bytes, gate_report: GateReport, sheet_selector: str | None) -> ParsedDocument:
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=False)
    try:
        available = list(wb.sheetnames)
        if sheet_selector is not None:
            if sheet_selector not in available:
                raise SheetNotFoundError(sheet_selector, available)
            target_sheets = [sheet_selector]
        else:
            target_sheets = [available[0]] if available else []

        tables: list[TableGrid] = []
        text_blocks: list[TextBlock] = []
        full_lines: list[str] = []
        cell_errors: list[dict[str, Any]] = []

        for t_idx, sname in enumerate(target_sheets):
            ws = wb[sname]
            # Build merged-cell lookup: (row, col) -> (origin_row, origin_col, origin_val, origin_is_err)
            merged_map: dict[tuple[int, int], tuple[int, int, Any, bool]] = {}
            for mrange in ws.merged_cells.ranges:
                origin_cell = ws.cell(row=mrange.min_row, column=mrange.min_col)
                origin_val = origin_cell.value
                origin_is_err = getattr(origin_cell, "data_type", None) == "e"
                for r in range(mrange.min_row, mrange.max_row + 1):
                    for c in range(mrange.min_col, mrange.max_col + 1):
                        if (r, c) != (mrange.min_row, mrange.min_col):
                            merged_map[(r, c)] = (mrange.min_row, mrange.min_col, origin_val, origin_is_err)

            max_r = ws.max_row or 0
            max_c = ws.max_column or 0
            grid_rows: list[list[TableCell]] = []
            for r in range(1, max_r + 1):
                row_cells: list[TableCell] = []
                for c in range(1, max_c + 1):
                    is_fill = False
                    origin_ref: ExcelCellRef | None = None
                    is_err_type = False
                    if (r, c) in merged_map:
                        orow, ocol, raw_val, is_err_type = merged_map[(r, c)]
                        is_fill = True
                        origin_ref = ExcelCellRef(sheet=sname, row=orow, col=ocol)
                    else:
                        cell_obj = ws.cell(row=r, column=c)
                        raw_val = cell_obj.value
                        is_err_type = getattr(cell_obj, "data_type", None) == "e"
                    raw_text, norm_val, cell_err = _format_cell_value(raw_val, force_error=is_err_type)
                    anchor = ExcelCellRef(sheet=sname, row=r, col=c)
                    if cell_err is not None and not is_fill:
                        cell_errors.append({"sheet": sname, "row": r, "col": c, "a1": anchor.to_a1(), "error": cell_err})
                    row_cells.append(
                        TableCell(
                            raw_text=raw_text,
                            value=norm_val,
                            anchor=anchor,
                            is_merged_fill=is_fill,
                            merged_origin=origin_ref,
                            cell_error=cell_err,
                        )
                    )
                grid_rows.append(row_cells)

            trimmed = _trim_trailing_empty_rows(grid_rows)
            for row_cells in trimmed:
                non_empty_texts = [c.raw_text for c in row_cells if c.raw_text]
                if non_empty_texts:
                    full_lines.append(" | ".join(non_empty_texts))
                for cell in row_cells:
                    if cell.raw_text:
                        text_blocks.append(
                            TextBlock(
                                text=cell.raw_text,
                                anchor=cell.anchor,
                                source="L1_NATIVE",
                                confidence=1.0,
                            )
                        )

            tables.append(
                TableGrid(
                    table_index=t_idx,
                    sheet_name=sname,
                    page_span=[1],
                    headers=[],
                    rows=trimmed,
                )
            )
    finally:
        wb.close()

    return ParsedDocument(
        sha256_hash=gate_report.sha256_hash,
        filename=gate_report.filename,
        parse_tier="L1",
        status="ok",
        requires_human_review=False,
        page_count=len(tables),
        text_blocks=text_blocks,
        tables=tables,
        full_text="\n".join(full_lines),
        min_confidence=1.0,
        avg_confidence=1.0,
        metadata={"sheet_names": gate_report.sheet_names, "cell_errors": cell_errors},
    )


def _parse_xls(data: bytes, gate_report: GateReport, sheet_selector: str | None) -> ParsedDocument:
    book = xlrd.open_workbook(file_contents=data, formatting_info=True)
    available = list(book.sheet_names())
    if sheet_selector is not None:
        if sheet_selector not in available:
            raise SheetNotFoundError(sheet_selector, available)
        target_sheets = [sheet_selector]
    else:
        target_sheets = [available[0]] if available else []

    tables: list[TableGrid] = []
    text_blocks: list[TextBlock] = []
    full_lines: list[str] = []
    cell_errors: list[dict[str, Any]] = []

    def _read_xls_cell(sh_obj: Any, r_i: int, c_i: int) -> tuple[Any, bool]:
        cell_obj = sh_obj.cell(r_i, c_i)
        if cell_obj.ctype == xlrd.XL_CELL_DATE:
            dt = xlrd.xldate_as_datetime(cell_obj.value, book.datemode)
            return dt.date(), False
        if cell_obj.ctype == xlrd.XL_CELL_EMPTY:
            return None, False
        if cell_obj.ctype == xlrd.XL_CELL_ERROR:
            err_code = xlrd.error_text_from_code.get(cell_obj.value, "#VALUE!")
            return err_code, True
        return cell_obj.value, False

    for t_idx, sname in enumerate(target_sheets):
        sh = book.sheet_by_name(sname)
        merged_map: dict[tuple[int, int], tuple[int, int, Any, bool]] = {}
        for rlo, rhi, clo, chi in getattr(sh, "merged_cells", []):
            origin_val, origin_err = _read_xls_cell(sh, rlo, clo)
            for r0 in range(rlo, rhi):
                for c0 in range(clo, chi):
                    if (r0, c0) != (rlo, clo):
                        merged_map[(r0, c0)] = (rlo + 1, clo + 1, origin_val, origin_err)

        grid_rows: list[list[TableCell]] = []
        for r0 in range(sh.nrows):
            row_cells: list[TableCell] = []
            for c0 in range(sh.ncols):
                is_fill = False
                origin_ref: ExcelCellRef | None = None
                if (r0, c0) in merged_map:
                    orow, ocol, raw_val, is_err_type = merged_map[(r0, c0)]
                    is_fill = True
                    origin_ref = ExcelCellRef(sheet=sname, row=orow, col=ocol)
                else:
                    raw_val, is_err_type = _read_xls_cell(sh, r0, c0)
                raw_text, norm_val, cell_err = _format_cell_value(raw_val, force_error=is_err_type)
                anchor = ExcelCellRef(sheet=sname, row=r0 + 1, col=c0 + 1)
                if cell_err is not None and not is_fill:
                    cell_errors.append({"sheet": sname, "row": r0 + 1, "col": c0 + 1, "a1": anchor.to_a1(), "error": cell_err})
                row_cells.append(
                    TableCell(
                        raw_text=raw_text,
                        value=norm_val,
                        anchor=anchor,
                        is_merged_fill=is_fill,
                        merged_origin=origin_ref,
                        cell_error=cell_err,
                    )
                )
            grid_rows.append(row_cells)

        trimmed = _trim_trailing_empty_rows(grid_rows)
        for row_cells in trimmed:
            non_empty_texts = [c.raw_text for c in row_cells if c.raw_text]
            if non_empty_texts:
                full_lines.append(" | ".join(non_empty_texts))
            for cell in row_cells:
                if cell.raw_text:
                    text_blocks.append(
                        TextBlock(
                            text=cell.raw_text,
                            anchor=cell.anchor,
                            source="L1_NATIVE",
                            confidence=1.0,
                        )
                    )

        tables.append(
            TableGrid(
                table_index=t_idx,
                sheet_name=sname,
                page_span=[1],
                headers=[],
                rows=trimmed,
            )
        )

    return ParsedDocument(
        sha256_hash=gate_report.sha256_hash,
        filename=gate_report.filename,
        parse_tier="L1",
        status="ok",
        requires_human_review=False,
        page_count=len(tables),
        text_blocks=text_blocks,
        tables=tables,
        full_text="\n".join(full_lines),
        min_confidence=1.0,
        avg_confidence=1.0,
        metadata={"sheet_names": gate_report.sheet_names, "cell_errors": cell_errors},
    )


def parse_excel(
    data: bytes,
    gate_report: GateReport,
    *,
    sheet_selector: str | None = None,
) -> ParsedDocument:
    """Deterministically parse .xlsx or .xls workbook into unified TableGrid + ExcelCellRef anchors."""
    if gate_report.gate_status == "BLOCKED":
        raise GateRejectionError(gate_report.gate_error_code or "BLOCKED")
    if gate_report.gate_status != "PASSED_L1":
        raise GateRejectionError(gate_report.gate_error_code or gate_report.gate_status)

    if gate_report.extension == ".xls":
        return _parse_xls(data, gate_report, sheet_selector)
    return _parse_xlsx(data, gate_report, sheet_selector)
