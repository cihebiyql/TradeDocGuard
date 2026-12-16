"""Unified L1/L2 document parsing pipeline for doc_core."""

from __future__ import annotations

import io
import os
from typing import Any

from PIL import Image, ImageOps
from pydantic import ValidationError

from doc_core.errors import GateRejectionError
from doc_core.excel_parser import parse_excel
from doc_core.ingestion_gate import IMAGE_EXTENSIONS, inspect_file, sanitize_filename
from doc_core.l2_protocol import L2ExtractionResponse, L2PagePayload, L2VisionProtocol, NullL2VisionAdapter
from doc_core.models import GateReport, ParsedDocument, TextBlock
from doc_core.pdf_parser import parse_pdf
from doc_core.slicing import parse_and_validate_page_ranges

DEFAULT_L2_MAX_DIM = 2200
DEFAULT_PDF_RENDER_SCALE = 2.0


def _normalize_pil_to_png_bytes(im: Image.Image, *, max_dim: int = DEFAULT_L2_MAX_DIM) -> bytes:
    """Convert any PIL image cleanly to RGB PNG, compositing alpha onto white and bounding longest edge."""
    if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        canvas = Image.new("RGB", rgba.size, (255, 255, 255))
        canvas.paste(rgba, mask=rgba.getchannel("A"))
        rgb = canvas
    elif im.mode != "RGB":
        rgb = im.convert("RGB")
    else:
        rgb = im.copy()

    if max(rgb.size) > max_dim:
        rgb.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    rgb.save(buf, format="PNG")
    return buf.getvalue()


def _extract_embedded_pdf_images_fallback(
    data: bytes,
    page_numbers: list[int],
    *,
    max_dim: int = DEFAULT_L2_MAX_DIM,
) -> list[L2PagePayload]:
    """Fallback-only embedded image extraction via pypdf when pypdfium2 fails."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data), strict=False)
    payloads: list[L2PagePayload] = []
    for pno in page_numbers:
        page = reader.pages[pno - 1]
        images = list(getattr(page, "images", []))
        if not images:
            raise RuntimeError(f"No embedded raster image available on PDF page {pno}")
        raw_img = bytes(images[0].data)
        with Image.open(io.BytesIO(raw_img)) as im:
            png_bytes = _normalize_pil_to_png_bytes(im, max_dim=max_dim)
        payloads.append(L2PagePayload(page_number=pno, image_bytes=png_bytes, mime_type="image/png"))
    return payloads


def _render_pdf_pages_for_l2(
    data: bytes,
    page_numbers: list[int],
    *,
    scale: float = DEFAULT_PDF_RENDER_SCALE,
    max_dim: int = DEFAULT_L2_MAX_DIM,
) -> list[L2PagePayload]:
    """Render selected PDF pages into real RGB PNG payloads via pypdfium2 (pypdf fallback on error)."""
    if not page_numbers:
        return []
    try:
        import pypdfium2

        payloads: list[L2PagePayload] = []
        pdf = pypdfium2.PdfDocument(data)
        try:
            for pno in page_numbers:
                page = pdf[pno - 1]
                try:
                    bitmap = page.render(scale=scale)
                    try:
                        pil_img = bitmap.to_pil().copy()
                    finally:
                        bitmap.close()
                finally:
                    page.close()
                png_bytes = _normalize_pil_to_png_bytes(pil_img, max_dim=max_dim)
                payloads.append(L2PagePayload(page_number=pno, image_bytes=png_bytes, mime_type="image/png"))
        finally:
            pdf.close()
        return payloads
    except Exception as pdfium_err:
        try:
            return _extract_embedded_pdf_images_fallback(data, page_numbers, max_dim=max_dim)
        except Exception:
            raise pdfium_err


def _prepare_image_for_l2(data: bytes, *, max_dim: int = DEFAULT_L2_MAX_DIM) -> list[L2PagePayload]:
    """EXIF-transpose and normalize a raster image upload into a single PNG L2PagePayload."""
    with Image.open(io.BytesIO(data)) as raw_im:
        transposed = ImageOps.exif_transpose(raw_im)
        png_bytes = _normalize_pil_to_png_bytes(transposed, max_dim=max_dim)
    return [L2PagePayload(page_number=1, image_bytes=png_bytes, mime_type="image/png")]


def render_document_pages_to_png(
    data: bytes,
    filename: str,
    *,
    page_range: str | None = None,
    max_pages: int = 6,
) -> list[L2PagePayload]:
    """Render PDF or raster image document pages into normalized RGB PNG payloads (capped at max_pages)."""
    if max_pages <= 0:
        return []
    safe_name = sanitize_filename(filename)
    ext = os.path.splitext(safe_name)[1].lower()
    if ext in IMAGE_EXTENSIONS:
        if page_range:
            parse_and_validate_page_ranges([page_range], 1)
        return _prepare_image_for_l2(data)
    if ext != ".pdf":
        return []

    total_pages = 0
    try:
        import pypdfium2

        pdf = pypdfium2.PdfDocument(data)
        try:
            total_pages = len(pdf)
        finally:
            pdf.close()
    except Exception:
        from pypdf import PdfReader

        total_pages = len(PdfReader(io.BytesIO(data), strict=False).pages)

    if total_pages < 1:
        return []

    if page_range:
        groups = parse_and_validate_page_ranges([page_range], total_pages)
        target_pages = [p for grp in groups for p in grp]
    else:
        target_pages = list(range(1, total_pages + 1))

    target_pages = target_pages[:max_pages]
    return _render_pdf_pages_for_l2(data, target_pages)


def parse_document(
    data: bytes,
    filename: str,
    *,
    gate_report: GateReport | None = None,
    page_range: str | None = None,
    sheet_selector: str | None = None,
    l2_authorized: bool = False,
    l2_adapter: L2VisionProtocol | NullL2VisionAdapter | None = None,
    low_confidence_threshold: float = 0.80,
) -> ParsedDocument:
    """Run ingestion gate -> L1 native parser -> optional authorized L2 fallback."""
    report = gate_report or inspect_file(data, filename)

    if report.gate_status == "BLOCKED":
        raise GateRejectionError(report.gate_error_code or "BLOCKED")

    if report.gate_status == "PASSED_L1":
        if report.extension == ".pdf":
            return parse_pdf(data, report, page_range=page_range)
        return parse_excel(data, report, sheet_selector=sheet_selector)

    # SCANNED_PENDING path: NEVER call L2 unless explicitly authorized
    if not l2_authorized:
        return ParsedDocument(
            sha256_hash=report.sha256_hash,
            filename=report.filename,
            parse_tier="SKIPPED",
            status="skipped",
            error_code=report.gate_error_code,
            requires_human_review=True,
            page_count=report.page_count,
        )

    if l2_adapter is None or isinstance(l2_adapter, NullL2VisionAdapter) or not getattr(l2_adapter, "is_configured", True):
        return ParsedDocument(
            sha256_hash=report.sha256_hash,
            filename=report.filename,
            parse_tier="SKIPPED",
            status="l2_unavailable",
            error_code="L2_UNAVAILABLE",
            requires_human_review=True,
            page_count=report.page_count,
        )

    if report.extension in IMAGE_EXTENSIONS:
        if page_range:
            parse_and_validate_page_ranges([page_range], report.page_count)
        payloads = _prepare_image_for_l2(data)
    else:
        if page_range:
            groups = parse_and_validate_page_ranges([page_range], report.page_count)
            target_pages = [p for grp in groups for p in grp]
        else:
            target_pages = list(range(1, report.page_count + 1))
        payloads = _render_pdf_pages_for_l2(data, target_pages)

    try:
        raw_resp: Any = l2_adapter.extract_pages(payloads)
    except TimeoutError:
        return ParsedDocument(
            sha256_hash=report.sha256_hash,
            filename=report.filename,
            parse_tier="SKIPPED",
            status="l2_failed",
            error_code="L2_TIMEOUT",
            requires_human_review=True,
            page_count=report.page_count,
        )
    except Exception:
        return ParsedDocument(
            sha256_hash=report.sha256_hash,
            filename=report.filename,
            parse_tier="SKIPPED",
            status="l2_failed",
            error_code="L2_PROVIDER_ERROR",
            requires_human_review=True,
            page_count=report.page_count,
        )

    try:
        validated = (
            raw_resp
            if isinstance(raw_resp, L2ExtractionResponse)
            else L2ExtractionResponse.model_validate(raw_resp)
        )
    except (ValidationError, TypeError, ValueError):
        return ParsedDocument(
            sha256_hash=report.sha256_hash,
            filename=report.filename,
            parse_tier="SKIPPED",
            status="l2_failed",
            error_code="L2_INVALID_RESPONSE",
            requires_human_review=True,
            page_count=report.page_count,
        )

    blocks: list[TextBlock] = []
    confs: list[float] = []
    for b in validated.blocks:
        confs.append(b.confidence)
        blocks.append(
            TextBlock(
                text=b.text,
                anchor=b.anchor,
                source="L2_OCR",
                confidence=b.confidence,
                requires_human_review=True,
                low_confidence=b.confidence < low_confidence_threshold,
            )
        )

    min_c = min(confs) if confs else None
    avg_c = (sum(confs) / len(confs)) if confs else None

    return ParsedDocument(
        sha256_hash=report.sha256_hash,
        filename=report.filename,
        parse_tier="L2",
        status="ok",
        requires_human_review=True,
        page_count=report.page_count,
        text_blocks=blocks,
        tables=[],
        full_text="\n".join(b.text for b in blocks),
        l2_pages_processed=len(payloads),
        min_confidence=min_c,
        avg_confidence=avg_c,
    )
