"""Domain-agnostic Pydantic contracts for document ingestion and coordinate anchoring."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, model_validator


def _col_to_letters(col: int) -> str:
    chars: list[str] = []
    n = col
    while n > 0:
        n, rem = divmod(n - 1, 26)
        chars.append(chr(65 + rem))
    return "".join(reversed(chars))


class PdfNormRect(BaseModel):
    """Normalized [0, 1] top-left visual bounding box relative to PDF CropBox and Rotate."""

    kind: Literal["pdf_rect"] = "pdf_rect"
    page: int = Field(ge=1)
    x0: float = Field(ge=0.0, le=1.0)
    y0: float = Field(ge=0.0, le=1.0)
    x1: float = Field(ge=0.0, le=1.0)
    y1: float = Field(ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _validate_order(self) -> PdfNormRect:
        if self.x0 > self.x1 or self.y0 > self.y1:
            raise ValueError(f"Invalid rect ordering: ({self.x0}, {self.y0}, {self.x1}, {self.y1})")
        return self


class ExcelCellRef(BaseModel):
    """1-based worksheet cell coordinate anchor."""

    kind: Literal["excel_cell"] = "excel_cell"
    sheet: str = Field(min_length=1)
    row: int = Field(ge=1)
    col: int = Field(ge=1)

    def to_a1(self) -> str:
        col_str = _col_to_letters(self.col)
        sheet_label = f"'{self.sheet}'" if (" " in self.sheet or "!" in self.sheet) else self.sheet
        return f"{sheet_label}!{col_str}{self.row}"


SourceAnchor = Annotated[PdfNormRect | ExcelCellRef, Field(discriminator="kind")]


class GateReport(BaseModel):
    """Pre-parse security and format inspection result."""

    filename: str
    extension: str
    sha256_hash: str
    byte_size: int = Field(ge=0)
    gate_status: Literal["PASSED_L1", "SCANNED_PENDING", "BLOCKED"]
    gate_error_code: str | None = None
    page_count: int = Field(default=0, ge=0)
    sheet_names: list[str] = Field(default_factory=list)
    sheet_dimensions: dict[str, tuple[int, int]] = Field(default_factory=dict)
    extracted_text_chars: int = Field(default=0, ge=0)
    requires_l2: bool = False
    error_details: list[dict[str, Any]] = Field(default_factory=list)


class TextBlock(BaseModel):
    """Positioned text fragment extracted by L1 native parser or L2 vision adapter."""

    text: str
    anchor: SourceAnchor
    source: Literal["L1_NATIVE", "L2_OCR"] = "L1_NATIVE"
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    requires_human_review: bool = False
    low_confidence: bool = False


class TableCell(BaseModel):
    """Single cell inside an extracted table grid with exact anchor."""

    raw_text: str
    value: Any = None
    anchor: SourceAnchor
    is_merged_fill: bool = False
    merged_origin: ExcelCellRef | None = None
    cell_error: str | None = None


class TableGrid(BaseModel):
    """Structured 2D grid extracted from a PDF table or spreadsheet worksheet."""

    table_index: int = Field(ge=0)
    sheet_name: str | None = None
    page_span: list[int] = Field(default_factory=list)
    headers: list[str] = Field(default_factory=list)
    rows: list[list[TableCell]] = Field(default_factory=list)


class ParsedDocument(BaseModel):
    """Unified domain-agnostic parsed document tree."""

    sha256_hash: str
    filename: str
    parse_tier: Literal["L1", "L2", "SKIPPED"]
    status: Literal["ok", "l2_unavailable", "l2_failed", "skipped"] = "ok"
    error_code: str | None = None
    requires_human_review: bool = False
    page_count: int = Field(default=0, ge=0)
    text_blocks: list[TextBlock] = Field(default_factory=list)
    tables: list[TableGrid] = Field(default_factory=list)
    full_text: str = ""
    l2_pages_processed: int = Field(default=0, ge=0)
    min_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    avg_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    metadata: dict[str, Any] = Field(default_factory=dict)
