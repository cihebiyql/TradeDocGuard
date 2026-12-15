"""Isolated disk storage service with streaming 20MB limit, UUID keys, and anti-traversal enforcement."""

from __future__ import annotations

import os
import re
import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile, status

from app.config import settings

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._\-\u4e00-\u9fff ]+")


def sanitize_display_filename(raw_name: str | None) -> str:
    if not raw_name:
        return "document.pdf"
    cleaned = raw_name.replace("\x00", "").replace("\\", "/").split("/")[-1].strip()
    cleaned = _SAFE_NAME_RE.sub("_", cleaned)
    return cleaned[:180] or "document.pdf"


def resolve_storage_file(storage_key: str) -> Path:
    """Resolve a server-issued UUID storage_key strictly inside STORAGE_ROOT."""
    if not storage_key or "/" in storage_key or "\\" in storage_key or ".." in storage_key:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    root = settings.storage_path
    target = (root / storage_key).resolve()
    if not target.is_relative_to(root):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return target


async def read_upload_bounded(upload: UploadFile, max_bytes: int | None = None) -> bytes:
    """Stream uploaded file in 256KB chunks, aborting immediately if size exceeds 20MB."""
    limit = max_bytes if max_bytes is not None else settings.max_file_bytes
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(256 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail={
                    "gate_status": "BLOCKED",
                    "gate_error_code": "FILE_TOO_LARGE",
                    "message": "Single file exceeds 20MB limit; no quota deducted.",
                },
            )
        chunks.append(chunk)
    return b"".join(chunks)


def write_isolated_blob(data: bytes) -> str:
    """Write raw bytes to STORAGE_ROOT under a pure random UUID key (never using user filename)."""
    key = uuid.uuid4().hex
    target = resolve_storage_file(key)
    target.write_bytes(data)
    return key


def delete_isolated_blob(storage_key: str | None) -> bool:
    """Physically unlink a stored document blob; returns True iff the file is confirmed absent."""
    if not storage_key:
        return True
    try:
        target = resolve_storage_file(storage_key)
    except HTTPException:
        return False
    try:
        os.unlink(target)
        return not target.exists()
    except FileNotFoundError:
        return True
    except OSError:
        return not target.exists()
