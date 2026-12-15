"""Structured exceptions for doc_core."""

from __future__ import annotations


class DocCoreError(Exception):
    """Base error for doc_core."""


class GateRejectionError(DocCoreError):
    """Raised when a parser is invoked on a document blocked by ingestion_gate."""

    def __init__(self, error_code: str, message: str = "") -> None:
        self.error_code = error_code
        super().__init__(message or f"Document blocked by ingestion gate: {error_code}")


class InvalidPageRangeError(DocCoreError):
    """Raised when a page range specification is malformed, reversed, out of bounds, or overlapping."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class SheetNotFoundError(DocCoreError):
    """Raised when a requested worksheet does not exist in the workbook."""

    def __init__(self, requested: str, available: list[str]) -> None:
        self.requested = requested
        self.available = available
        super().__init__(f"Sheet '{requested}' not found. Available sheets: {available}")
