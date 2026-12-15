"""Pluggable L2 Vision/OCR adapter protocol and null offline adapter."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from pydantic import BaseModel, Field

from doc_core.models import PdfNormRect


class L2PagePayload(BaseModel):
    """Rendered page payload sent to an external L2 vision provider."""

    page_number: int = Field(ge=1)
    image_bytes: bytes
    mime_type: str = "image/png"


class L2BlockDraft(BaseModel):
    """Single text block returned by an L2 vision provider."""

    text: str
    anchor: PdfNormRect
    confidence: float = Field(ge=0.0, le=1.0)


class L2ExtractionResponse(BaseModel):
    """Validated response contract from any L2 vision adapter."""

    blocks: list[L2BlockDraft] = Field(default_factory=list)


@runtime_checkable
class L2VisionProtocol(Protocol):
    """Protocol for pluggable external vision/OCR extraction."""

    def extract_pages(self, pages: list[L2PagePayload]) -> L2ExtractionResponse: ...


class NullL2VisionAdapter:
    """Default offline adapter when no external vision API key is configured."""

    is_configured: bool = False

    def extract_pages(self, pages: list[L2PagePayload]) -> L2ExtractionResponse:
        raise RuntimeError("L2_UNAVAILABLE")
