"""Pre-parse security and format ingestion gate (magic bytes, ZIP bombs, encryption, uncached formulas)."""

from __future__ import annotations

import hashlib
import io
import os
import posixpath
import warnings
import zipfile
from pathlib import PurePosixPath, PureWindowsPath

import openpyxl
import pdfplumber
import xlrd
from PIL import Image
from pypdf import PdfReader

from doc_core.models import ExcelCellRef, GateReport

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
ALLOWED_EXTENSIONS = {".pdf", ".xlsx", ".xls", ".jpg", ".jpeg", ".png", ".webp"}
PDF_MAGIC = b"%PDF-"
ZIP_MAGIC = b"PK\x03\x04"
OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
JPEG_MAGIC = b"\xff\xd8\xff"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
RIFF_MAGIC = b"RIFF"
WEBP_MAGIC = b"WEBP"

DEFAULT_MAX_BYTES = 20 * 1024 * 1024
DEFAULT_MAX_ZIP_UNCOMPRESSED = 50 * 1024 * 1024
DEFAULT_MAX_ZIP_ENTRIES = 200
DEFAULT_MAX_IMAGE_PIXELS = 40_000_000


def sanitize_filename(filename: str) -> str:
    """Strip any directory components from Windows or POSIX paths."""
    win_name = PureWindowsPath(filename).name
    posix_name = PurePosixPath(win_name).name
    cleaned = posix_name.replace("\x00", "").strip()
    return cleaned or "unnamed"


def _blocked(
    safe_name: str,
    ext: str,
    sha: str,
    size: int,
    code: str,
    details: list[dict] | None = None,
) -> GateReport:
    return GateReport(
        filename=safe_name,
        extension=ext,
        sha256_hash=sha,
        byte_size=size,
        gate_status="BLOCKED",
        gate_error_code=code,
        error_details=details or [],
    )


def _check_zip_safety(
    data: bytes,
    max_uncompressed: int,
    max_entries: int,
) -> tuple[str | None, list[dict]]:
    try:
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            infos = zf.infolist()
            if len(infos) > max_entries:
                return "ZIP_BOMB_TOO_MANY_ENTRIES", [{"entries": len(infos), "max": max_entries}]
            total_uncompressed = 0
            for info in infos:
                name = info.filename.replace("\\", "/")
                norm = posixpath.normpath(name)
                if name.startswith("/") or name.startswith("../") or norm == ".." or norm.startswith("../") or ":" in name:
                    return "ZIP_PATH_TRAVERSAL", [{"entry": info.filename}]
                total_uncompressed += info.file_size
                if total_uncompressed > max_uncompressed:
                    return "ZIP_BOMB_SIZE_EXCEEDED", [{"uncompressed_bytes": total_uncompressed, "max": max_uncompressed}]
    except zipfile.BadZipFile:
        return "CORRUPT_ARCHIVE", []
    except Exception:
        return "CORRUPT_ARCHIVE", []
    return None, []


def inspect_file(
    data: bytes,
    filename: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_zip_uncompressed: int = DEFAULT_MAX_ZIP_UNCOMPRESSED,
    max_zip_entries: int = DEFAULT_MAX_ZIP_ENTRIES,
) -> GateReport:
    """Inspect raw bytes before any heavy parsing runs."""
    safe_name = sanitize_filename(filename)
    ext = os.path.splitext(safe_name)[1].lower()
    size = len(data)
    sha = hashlib.sha256(data).hexdigest()

    if ext not in ALLOWED_EXTENSIONS:
        return _blocked(safe_name, ext, sha, size, "UNSUPPORTED_EXTENSION")
    if size == 0:
        return _blocked(safe_name, ext, sha, size, "EMPTY_FILE")
    if size > max_bytes:
        return _blocked(safe_name, ext, sha, size, "FILE_TOO_LARGE", [{"byte_size": size, "max_bytes": max_bytes}])

    if ext in IMAGE_EXTENSIONS:
        if ext in (".jpg", ".jpeg") and not data.startswith(JPEG_MAGIC):
            return _blocked(safe_name, ext, sha, size, "INVALID_MAGIC_OR_FORMAT")
        if ext == ".png" and not data.startswith(PNG_MAGIC):
            return _blocked(safe_name, ext, sha, size, "INVALID_MAGIC_OR_FORMAT")
        if ext == ".webp" and not (len(data) >= 12 and data[:4] == RIFF_MAGIC and data[8:12] == WEBP_MAGIC):
            return _blocked(safe_name, ext, sha, size, "INVALID_MAGIC_OR_FORMAT")

        prev_max_pixels = Image.MAX_IMAGE_PIXELS
        Image.MAX_IMAGE_PIXELS = DEFAULT_MAX_IMAGE_PIXELS
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(data)) as im:
                    w, h = im.size
                    if w <= 0 or h <= 0 or (w * h) > DEFAULT_MAX_IMAGE_PIXELS:
                        return _blocked(
                            safe_name,
                            ext,
                            sha,
                            size,
                            "CORRUPT_IMAGE",
                            [{"width": w, "height": h, "max_pixels": DEFAULT_MAX_IMAGE_PIXELS}],
                        )
                    im.verify()
                with Image.open(io.BytesIO(data)) as im2:
                    w2, h2 = im2.size
                    if w2 <= 0 or h2 <= 0 or (w2 * h2) > DEFAULT_MAX_IMAGE_PIXELS:
                        return _blocked(
                            safe_name,
                            ext,
                            sha,
                            size,
                            "CORRUPT_IMAGE",
                            [{"width": w2, "height": h2, "max_pixels": DEFAULT_MAX_IMAGE_PIXELS}],
                        )
                    im2.load()
        except Exception:
            return _blocked(safe_name, ext, sha, size, "CORRUPT_IMAGE")
        finally:
            Image.MAX_IMAGE_PIXELS = prev_max_pixels

        return GateReport(
            filename=safe_name,
            extension=ext,
            sha256_hash=sha,
            byte_size=size,
            gate_status="SCANNED_PENDING",
            gate_error_code="IMAGE_REQUIRES_L2_OCR",
            page_count=1,
            extracted_text_chars=0,
            requires_l2=True,
        )

    if ext == ".pdf":
        if not data.startswith(PDF_MAGIC):
            return _blocked(safe_name, ext, sha, size, "INVALID_MAGIC_OR_FORMAT")
        try:
            reader = PdfReader(io.BytesIO(data), strict=False)
            if reader.is_encrypted:
                return _blocked(safe_name, ext, sha, size, "ENCRYPTED_PDF")
            page_count = len(reader.pages)
            if page_count < 1:
                return _blocked(safe_name, ext, sha, size, "CORRUPT_PDF")
        except Exception:
            return _blocked(safe_name, ext, sha, size, "CORRUPT_PDF")

        try:
            with pdfplumber.open(io.BytesIO(data)) as pdf:
                page_count = len(pdf.pages)
                visible_chars = 0
                raw_chars = 0
                for page in pdf.pages:
                    txt = page.extract_text() or ""
                    raw_chars += len(txt.strip())
                    visible_chars += len("".join(txt.split()))
        except Exception:
            return _blocked(safe_name, ext, sha, size, "CORRUPT_PDF")

        if visible_chars == 0:
            return GateReport(
                filename=safe_name,
                extension=ext,
                sha256_hash=sha,
                byte_size=size,
                gate_status="SCANNED_PENDING",
                gate_error_code="NO_TEXT_LAYER_REQUIRES_L2_OCR",
                page_count=page_count,
                extracted_text_chars=0,
                requires_l2=True,
            )
        return GateReport(
            filename=safe_name,
            extension=ext,
            sha256_hash=sha,
            byte_size=size,
            gate_status="PASSED_L1",
            gate_error_code=None,
            page_count=page_count,
            extracted_text_chars=raw_chars,
            requires_l2=False,
        )

    if ext == ".xlsx":
        if not data.startswith(ZIP_MAGIC):
            return _blocked(safe_name, ext, sha, size, "INVALID_MAGIC_OR_FORMAT")
        zip_err, zip_details = _check_zip_safety(data, max_zip_uncompressed, max_zip_entries)
        if zip_err:
            return _blocked(safe_name, ext, sha, size, zip_err, zip_details)
        try:
            wb_formulas = openpyxl.load_workbook(io.BytesIO(data), data_only=False, read_only=False)
            wb_values = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=False)
        except Exception:
            return _blocked(safe_name, ext, sha, size, "CORRUPT_ARCHIVE")

        sheet_names = list(wb_values.sheetnames)
        sheet_dims: dict[str, tuple[int, int]] = {}
        uncached: list[dict] = []
        for sname in sheet_names:
            ws_f = wb_formulas[sname]
            ws_v = wb_values[sname]
            sheet_dims[sname] = (ws_v.max_row or 0, ws_v.max_column or 0)
            for row in ws_f.iter_rows():
                for cell in row:
                    val = cell.value
                    if isinstance(val, str) and val.startswith("="):
                        cached = ws_v.cell(row=cell.row, column=cell.column).value
                        if cached is None:
                            ref = ExcelCellRef(sheet=sname, row=cell.row, col=cell.column)
                            uncached.append(
                                {
                                    "a1": ref.to_a1(),
                                    "sheet": sname,
                                    "row": cell.row,
                                    "col": cell.column,
                                    "formula": val,
                                }
                            )
        wb_formulas.close()
        wb_values.close()

        if uncached:
            return _blocked(safe_name, ext, sha, size, "UNCACHED_FORMULA", uncached)

        return GateReport(
            filename=safe_name,
            extension=ext,
            sha256_hash=sha,
            byte_size=size,
            gate_status="PASSED_L1",
            gate_error_code=None,
            page_count=len(sheet_names),
            sheet_names=sheet_names,
            sheet_dimensions=sheet_dims,
            requires_l2=False,
        )

    # .xls (BIFF8 OLE2)
    if not data.startswith(OLE2_MAGIC):
        return _blocked(safe_name, ext, sha, size, "INVALID_MAGIC_OR_FORMAT")
    try:
        book = xlrd.open_workbook(file_contents=data, formatting_info=True)
        sheet_names = list(book.sheet_names())
        sheet_dims = {s: (book.sheet_by_name(s).nrows, book.sheet_by_name(s).ncols) for s in sheet_names}
    except Exception:
        return _blocked(safe_name, ext, sha, size, "CORRUPT_ARCHIVE")

    return GateReport(
        filename=safe_name,
        extension=ext,
        sha256_hash=sha,
        byte_size=size,
        gate_status="PASSED_L1",
        gate_error_code=None,
        page_count=len(sheet_names),
        sheet_names=sheet_names,
        sheet_dimensions=sheet_dims,
        requires_l2=False,
    )
