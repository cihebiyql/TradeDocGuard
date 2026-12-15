"""Unified L1/L2 document parsing pipeline for doc_core."""

from __future__ import annotations

import io
from typing import Any

from PIL import Image
from pydantic import ValidationError

from doc_core.errors import GateRejectionError
from doc_core.excel_parser import parse_excel
from doc_core.ingestion_gate import inspect_file
from doc_core.l2_protocol import L2ExtractionResponse, L2PagePayload, L2VisionProtocol, NullL2VisionAdapter
from doc_core.models import GateReport, ParsedDocument, TextBlock
from doc_core.pdf_parser import parse_pdf
from doc_core.slicing import parse_and_validate_page_ranges


def _render_pdf_pages_for_l2(data: bytes, page_numbers: list[int]) -> list[L2PagePayload]:
    """Build lightweight PNG payloads for selected scanned PDF pages."""
    payloads: list[L2PagePayload] = []
    # Try pypdf image extraction or clean placeholder raster of the page canvas
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data), strict=False)
    for pno in page_numbers:
        page = reader.pages[pno - 1]
        img_bytes: bytes | None = None
        try:
            images = list(getattr(page, "images", []))
            if images:
                img_bytes = bytes(images[0].data)
        except Exception:
            img_bytes = None
        if not img_bytes:
            im = Image.new("RGB", (600, 800), "white")
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            img_bytes = buf.getvalue()
        payloads.append(L2PagePayload(page_number=pno, image_bytes=img_bytes))
    return payloads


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
