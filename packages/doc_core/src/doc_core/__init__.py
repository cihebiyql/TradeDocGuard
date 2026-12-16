"""Domain-agnostic deterministic document ingestion gate and coordinate parser."""

from doc_core.errors import DocCoreError, GateRejectionError, InvalidPageRangeError, SheetNotFoundError
from doc_core.excel_parser import parse_excel
from doc_core.ingestion_gate import ALLOWED_EXTENSIONS, IMAGE_EXTENSIONS, inspect_file
from doc_core.l2_adapters import (
    HttpVisionL2Adapter,
    HybridL2Adapter,
    TesseractL2Adapter,
    build_default_l2_adapter,
    is_tesseract_installed,
    l2_runtime_status,
)
from doc_core.l2_protocol import (
    L2BlockDraft,
    L2ExtractionResponse,
    L2PagePayload,
    L2VisionProtocol,
    NullL2VisionAdapter,
)
from doc_core.models import (
    ExcelCellRef,
    GateReport,
    ParsedDocument,
    PdfNormRect,
    SourceAnchor,
    TableCell,
    TableGrid,
    TextBlock,
)
from doc_core.pdf_parser import parse_pdf
from doc_core.pipeline import parse_document, render_document_pages_to_png
from doc_core.slicing import parse_and_validate_page_ranges

__all__ = [
    "ALLOWED_EXTENSIONS",
    "DocCoreError",
    "ExcelCellRef",
    "GateRejectionError",
    "GateReport",
    "HttpVisionL2Adapter",
    "HybridL2Adapter",
    "IMAGE_EXTENSIONS",
    "InvalidPageRangeError",
    "L2BlockDraft",
    "L2ExtractionResponse",
    "L2PagePayload",
    "L2VisionProtocol",
    "NullL2VisionAdapter",
    "ParsedDocument",
    "PdfNormRect",
    "SheetNotFoundError",
    "SourceAnchor",
    "TableCell",
    "TableGrid",
    "TesseractL2Adapter",
    "TextBlock",
    "build_default_l2_adapter",
    "inspect_file",
    "is_tesseract_installed",
    "l2_runtime_status",
    "parse_and_validate_page_ranges",
    "parse_document",
    "parse_excel",
    "parse_pdf",
    "render_document_pages_to_png",
]
