"""Public zero-DB-write Demo Audit endpoints serving real golden case_02 files & Range streams."""

from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException, Request, Response, status

from app.services.demo_service import build_sample_bundle_zip, get_demo_bundle

router = APIRouter(prefix="/api/v1/demo", tags=["demo"])
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def build_byte_range_response(data: bytes, range_header: str | None, content_type: str = "application/pdf") -> Response:
    total = len(data)
    if not range_header:
        return Response(
            content=data,
            status_code=status.HTTP_200_OK,
            media_type=content_type,
            headers={
                "Accept-Ranges": "bytes",
                "Content-Length": str(total),
                "Cache-Control": "private, no-store",
            },
        )
    m = _RANGE_RE.match(range_header.strip())
    if not m:
        return Response(
            status_code=status.HTTP_416_RANGE_NOT_SATISFIABLE,
            headers={"Content-Range": f"bytes */{total}", "Accept-Ranges": "bytes"},
        )
    start_s, end_s = m.group(1), m.group(2)
    if start_s == "" and end_s == "":
        return Response(
            status_code=status.HTTP_416_RANGE_NOT_SATISFIABLE,
            headers={"Content-Range": f"bytes */{total}", "Accept-Ranges": "bytes"},
        )
    if start_s == "":
        suffix = int(end_s)
        start = max(total - suffix, 0)
        end = total - 1
    else:
        start = int(start_s)
        end = int(end_s) if end_s else (total - 1)
    if start >= total or start > end or start < 0:
        return Response(
            status_code=status.HTTP_416_RANGE_NOT_SATISFIABLE,
            headers={"Content-Range": f"bytes */{total}", "Accept-Ranges": "bytes"},
        )
    end = min(end, total - 1)
    chunk = data[start : end + 1]
    return Response(
        content=chunk,
        status_code=status.HTTP_206_PARTIAL_CONTENT,
        media_type=content_type,
        headers={
            "Accept-Ranges": "bytes",
            "Content-Range": f"bytes {start}-{end}/{total}",
            "Content-Length": str(len(chunk)),
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/audit")
def get_demo_audit() -> dict:
    return get_demo_bundle()["audit"]


@router.get("/documents/{doc_id}/stream")
def stream_demo_document(doc_id: str, request: Request) -> Response:
    bundle = get_demo_bundle()
    entry = bundle["raw_map"].get(doc_id)
    if not entry:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Demo document not found")
    fname, raw = entry
    if not fname.lower().endswith(".pdf"):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Document is not a PDF")
    return build_byte_range_response(raw, request.headers.get("range"))


@router.get("/documents/{doc_id}/sheet-preview")
def preview_demo_sheet(doc_id: str) -> dict:
    bundle = get_demo_bundle()
    preview = bundle["excel_previews"].get(doc_id)
    if not preview:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Document is not an Excel spreadsheet")
    return preview


@router.get("/samples/bundle.zip")
def download_sample_bundle() -> Response:
    """Public zero-DB-write download of realistic sample shipment documents + bilingual README."""
    data = build_sample_bundle_zip()
    return Response(
        content=data,
        status_code=status.HTTP_200_OK,
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="TradeDocGuard-Sample-Shipment.zip"',
            "Content-Length": str(len(data)),
            "Cache-Control": "public, max-age=3600",
        },
    )
