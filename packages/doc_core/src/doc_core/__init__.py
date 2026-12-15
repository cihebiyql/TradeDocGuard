"""Domain-agnostic deterministic document ingestion gate and coordinate parser."""

from doc_core.errors import DocCoreError, GateRejectionError, InvalidPageRangeError, SheetNotFoundError
from doc_core.excel_parser import parse_excel
from doc_core.ingestion_gate import inspect_file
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
from doc_core.pipeline import parse_document
from doc_core.slicing import parse_and_validate_page_ranges

__all__ = [
    "DocCoreError",
    "ExcelCellRef",
    "GateRejectionError",
    "GateReport",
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
    "TextBlock",
    "inspect_file",
    "parse_and_validate_page_ranges",
    "parse_document",
    "parse_excel",
    "parse_pdf",
]
