"""Domain-agnostic L2 OCR and multimodal vision adapters (stdlib HTTP + local Tesseract + hybrid)."""

from __future__ import annotations

import base64
import io
import json
import re
import shutil
import socket
import subprocess
import urllib.error
import urllib.request
from typing import Any

from PIL import Image

from doc_core.l2_protocol import L2BlockDraft, L2ExtractionResponse, L2PagePayload, L2VisionProtocol, NullL2VisionAdapter
from doc_core.models import PdfNormRect

_DEFAULT_OCR_PROMPT = (
    "Transcribe every visible text line on this document image verbatim in reading order, one line per line. "
    "Do not summarize, translate, round, or recalculate any numbers. Output ONLY the raw lines."
)


def _encode_image_for_vision(image_bytes: bytes, mime_type: str, max_dim: int = 1400) -> tuple[str, str]:
    """Shrink oversized raster pages to compact JPEG (<=max_dim) to cut vision API latency 4-6x."""
    try:
        with Image.open(io.BytesIO(image_bytes)) as raw_im:
            im = raw_im.convert("RGB")
            if max(im.size) > max_dim:
                im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=85, optimize=True)
            return base64.b64encode(buf.getvalue()).decode("ascii"), "image/jpeg"
    except Exception:
        return base64.b64encode(image_bytes).decode("ascii"), (mime_type or "image/png")

_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def _clamp01(val: float) -> float:
    return max(0.0, min(1.0, float(val)))


def _make_safe_rect(page: int, x0: float, y0: float, x1: float, y1: float) -> PdfNormRect:
    """Normalize and clamp coordinates to [0.0, 1.0] while strictly enforcing x0 < x1 and y0 < y1."""
    rx0, rx1 = _clamp01(min(x0, x1)), _clamp01(max(x0, x1))
    ry0, ry1 = _clamp01(min(y0, y1)), _clamp01(max(y0, y1))
    eps = 1e-4
    if rx1 <= rx0:
        if rx0 + eps <= 1.0:
            rx1 = rx0 + eps
        else:
            rx0 = max(0.0, rx1 - eps)
    if ry1 <= ry0:
        if ry0 + eps <= 1.0:
            ry1 = ry0 + eps
        else:
            ry0 = max(0.0, ry1 - eps)
    return PdfNormRect(page=page, x0=rx0, y0=ry0, x1=rx1, y1=ry1)


def _strip_json_fences(raw_text: str) -> str:
    txt = raw_text.strip()
    if txt.startswith("```"):
        txt = _CODE_FENCE_RE.sub("", txt).strip()
    return txt


def _try_parse_json_object(raw_text: str) -> dict[str, Any] | None:
    cleaned = _strip_json_fences(raw_text)
    if not cleaned:
        return None
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(cleaned[start : end + 1])
            return parsed if isinstance(parsed, dict) else None
        except Exception:
            return None
    return None


def _coerce_float(val: Any, default: float) -> float:
    try:
        f = float(val)
        if f != f:  # NaN
            return default
        return f
    except (TypeError, ValueError):
        return default


def _parse_tesseract_tsv(
    tsv_text: str,
    *,
    page_number: int,
    img_w: int,
    img_h: int,
) -> list[L2BlockDraft]:
    """Parse Tesseract TSV output into normalized word-level L2BlockDrafts."""
    if img_w <= 0 or img_h <= 0:
        return []
    rows = tsv_text.splitlines()
    if not rows:
        return []

    header = [h.strip().lower() for h in rows[0].split("\t")]
    col_idx = {name: idx for idx, name in enumerate(header)}
    required = ("left", "top", "width", "height", "conf", "text")
    if not all(k in col_idx for k in required):
        return []

    i_left = col_idx["left"]
    i_top = col_idx["top"]
    i_width = col_idx["width"]
    i_height = col_idx["height"]
    i_conf = col_idx["conf"]
    i_text = col_idx["text"]
    min_cols = max(i_left, i_top, i_width, i_height, i_conf, i_text) + 1

    blocks: list[L2BlockDraft] = []
    for raw_row in rows[1:]:
        if not raw_row:
            continue
        parts = raw_row.split("\t", i_text) if i_text == len(header) - 1 else raw_row.split("\t")
        if len(parts) < min_cols:
            continue
        word_txt = parts[i_text].strip()
        if not word_txt:
            continue
        try:
            conf_val = float(parts[i_conf])
        except (TypeError, ValueError):
            continue
        if conf_val < 0.0:
            continue

        left = _coerce_float(parts[i_left], 0.0)
        top = _coerce_float(parts[i_top], 0.0)
        bw = max(_coerce_float(parts[i_width], 1.0), 1.0)
        bh = max(_coerce_float(parts[i_height], 1.0), 1.0)

        rect = _make_safe_rect(
            page_number,
            left / img_w,
            top / img_h,
            (left + bw) / img_w,
            (top + bh) / img_h,
        )
        confidence = max(0.0, min(1.0, conf_val / 100.0))
        blocks.append(L2BlockDraft(text=word_txt, anchor=rect, confidence=confidence))
    return blocks


def is_tesseract_installed() -> bool:
    """Return True when the local tesseract executable is available on PATH."""
    return shutil.which("tesseract") is not None


class TesseractL2Adapter:
    """Local offline OCR adapter invoking Tesseract TSV mode for word-level normalized bounding boxes."""

    def __init__(self, *, timeout_seconds: float = 25.0, lang: str | None = None) -> None:
        self.timeout_seconds = float(timeout_seconds)
        self._explicit_lang = lang
        self._detected_lang: str | None = None

    @property
    def is_configured(self) -> bool:
        return is_tesseract_installed()

    @property
    def engine_label(self) -> str:
        return "local_tesseract" if self.is_configured else "none"

    def _resolve_lang(self) -> str:
        if self._explicit_lang:
            return self._explicit_lang
        if self._detected_lang is not None:
            return self._detected_lang
        try:
            proc = subprocess.run(
                ["tesseract", "--list-langs"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            combined = f"{proc.stdout or ''}\n{proc.stderr or ''}"
            langs = {ln.strip() for ln in combined.splitlines() if ln.strip()}
            self._detected_lang = "eng+chi_sim" if "chi_sim" in langs else "eng"
        except Exception:
            self._detected_lang = "eng"
        return self._detected_lang

    def extract_pages(self, pages: list[L2PagePayload]) -> L2ExtractionResponse:
        if not self.is_configured:
            raise RuntimeError("L2_UNAVAILABLE")

        lang = self._resolve_lang()
        blocks: list[L2BlockDraft] = []

        for page in pages:
            with Image.open(io.BytesIO(page.image_bytes)) as im:
                img_w, img_h = im.size
            if img_w <= 0 or img_h <= 0:
                continue

            try:
                proc = subprocess.run(
                    ["tesseract", "stdin", "stdout", "--psm", "6", "-l", lang, "tsv"],
                    input=page.image_bytes,
                    capture_output=True,
                    timeout=self.timeout_seconds,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise TimeoutError(f"Tesseract timed out on page {page.page_number}") from exc

            if proc.returncode != 0:
                err_msg = (proc.stderr or b"").decode("utf-8", errors="replace").strip()
                raise RuntimeError(f"Tesseract failed (exit {proc.returncode}): {err_msg}")

            tsv_text = (proc.stdout or b"").decode("utf-8", errors="replace")
            blocks.extend(
                _parse_tesseract_tsv(
                    tsv_text,
                    page_number=page.page_number,
                    img_w=img_w,
                    img_h=img_h,
                )
            )

        return L2ExtractionResponse(blocks=blocks)


class HttpVisionL2Adapter:
    """Domain-agnostic multimodal HTTP vision adapter supporting Anthropic and OpenAI wire protocols."""

    def __init__(
        self,
        *,
        api_key: str,
        endpoint: str,
        model: str = "MiniMax-M3.1-Flash",
        protocol: str = "anthropic",
        timeout_seconds: float = 45.0,
    ) -> None:
        self.api_key = api_key or ""
        self.endpoint = endpoint or ""
        self.model = model or "MiniMax-M3.1-Flash"
        self.protocol = (protocol or "anthropic").strip().lower()
        self.timeout_seconds = float(timeout_seconds)

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key.strip() and self.endpoint.strip())

    @property
    def engine_label(self) -> str:
        return "cloud_vision" if self.is_configured else "none"

    def _build_request(self, page: L2PagePayload) -> urllib.request.Request:
        b64, media_type = _encode_image_for_vision(page.image_bytes, page.mime_type or "image/png")

        if self.protocol == "openai":
            headers = {
                "Authorization": f"Bearer {self.api_key.strip()}",
                "Content-Type": "application/json",
            }
            payload: dict[str, Any] = {
                "model": self.model,
                "max_tokens": 8192,
                "temperature": 0.1,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:{media_type};base64,{b64}"},
                            },
                            {"type": "text", "text": _DEFAULT_OCR_PROMPT},
                        ],
                    }
                ],
            }
        else:
            headers = {
                "x-api-key": self.api_key.strip(),
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            }
            payload = {
                "model": self.model,
                "max_tokens": 8192,
                "temperature": 0.1,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image",
                                "source": {
                                    "type": "base64",
                                    "media_type": media_type,
                                    "data": b64,
                                },
                            },
                            {"type": "text", "text": _DEFAULT_OCR_PROMPT},
                        ],
                    }
                ],
            }

        data = json.dumps(payload).encode("utf-8")
        return urllib.request.Request(self.endpoint.strip(), data=data, headers=headers, method="POST")

    def _extract_response_text(self, body: dict[str, Any]) -> str:
        if self.protocol == "openai":
            choices = body.get("choices")
            if isinstance(choices, list) and choices:
                first = choices[0]
                if isinstance(first, dict):
                    msg = first.get("message")
                    if isinstance(msg, dict):
                        content = msg.get("content")
                        if isinstance(content, str):
                            return content
                        if isinstance(content, list):
                            parts = [
                                str(part.get("text", ""))
                                for part in content
                                if isinstance(part, dict) and part.get("type") == "text"
                            ]
                            return "\n".join(p for p in parts if p.strip())
            return ""

        # Anthropic protocol: strictly filter out `thinking` blocks and keep only `text` blocks
        content_blocks = body.get("content")
        if isinstance(content_blocks, list):
            parts: list[str] = []
            for blk in content_blocks:
                if not isinstance(blk, dict):
                    continue
                if blk.get("type") == "thinking":
                    continue
                if blk.get("type") == "text":
                    txt = blk.get("text")
                    if isinstance(txt, str) and txt.strip():
                        parts.append(txt)
            return "\n".join(parts)
        return ""

    def _parse_page_blocks(self, page_number: int, raw_text: str) -> list[L2BlockDraft]:
        parsed = _try_parse_json_object(raw_text)
        blocks: list[L2BlockDraft] = []

        if parsed is not None and isinstance(parsed.get("lines"), list):
            raw_lines = [it for it in parsed["lines"] if isinstance(it, dict)]
            total = max(len(raw_lines), 1)
            band_h = 0.90 / total
            for idx, item in enumerate(raw_lines):
                txt = str(item.get("text") or "").strip()
                if not txt:
                    continue
                default_y0 = 0.05 + idx * band_h
                default_y1 = min(0.98, default_y0 + max(band_h * 0.85, 0.015))
                x0 = _coerce_float(item.get("x0"), 0.05)
                y0 = _coerce_float(item.get("y0"), default_y0)
                x1 = _coerce_float(item.get("x1"), 0.95)
                y1 = _coerce_float(item.get("y1"), default_y1)
                conf = _clamp01(_coerce_float(item.get("confidence"), 0.88))
                blocks.append(
                    L2BlockDraft(
                        text=txt,
                        anchor=_make_safe_rect(page_number, x0, y0, x1, y1),
                        confidence=conf,
                    )
                )
            if blocks:
                return blocks

        # Fallback: non-JSON plain text response -> split into horizontal bands without crashing
        plain_lines = [
            ln.strip()
            for ln in _strip_json_fences(raw_text).splitlines()
            if ln.strip() and not ln.strip().startswith("```")
        ]
        if not plain_lines:
            return []

        n_lines = len(plain_lines)
        band_h = 0.90 / max(n_lines, 1)
        for idx, line in enumerate(plain_lines):
            y0 = 0.05 + idx * band_h
            y1 = min(0.98, y0 + max(band_h * 0.80, 0.01))
            blocks.append(
                L2BlockDraft(
                    text=line,
                    anchor=_make_safe_rect(page_number, 0.05, y0, 0.95, y1),
                    confidence=0.82,
                )
            )
        return blocks

    def extract_pages(self, pages: list[L2PagePayload]) -> L2ExtractionResponse:
        if not self.is_configured:
            raise RuntimeError("L2_UNAVAILABLE")

        all_blocks: list[L2BlockDraft] = []
        for page in pages:
            req = self._build_request(page)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                    raw_body = resp.read().decode("utf-8", errors="replace")
            except (TimeoutError, socket.timeout) as exc:
                raise TimeoutError(f"Vision HTTP request timed out on page {page.page_number}") from exc
            except urllib.error.HTTPError as exc:
                raise RuntimeError(f"Vision HTTP error {exc.code}") from exc
            except urllib.error.URLError as exc:
                if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                    raise TimeoutError(f"Vision HTTP request timed out on page {page.page_number}") from exc
                raise RuntimeError(f"Vision network error: {exc.reason}") from exc

            try:
                body = json.loads(raw_body)
            except Exception as exc:
                raise RuntimeError("Vision HTTP response was not valid JSON") from exc

            if not isinstance(body, dict):
                raise RuntimeError("Vision HTTP response root must be a JSON object")

            response_text = self._extract_response_text(body)
            all_blocks.extend(self._parse_page_blocks(page.page_number, response_text))

        return L2ExtractionResponse(blocks=all_blocks)


class HybridL2Adapter:
    """Combines local Tesseract word-level boxes with cloud multimodal vision lines and graceful degradation."""

    def __init__(
        self,
        *,
        vision_adapter: HttpVisionL2Adapter | None = None,
        local_adapter: TesseractL2Adapter | None = None,
        prefer_local_when_available: bool = False,
    ) -> None:
        self.vision_adapter = vision_adapter
        self.local_adapter = local_adapter
        self.prefer_local_when_available = bool(prefer_local_when_available)

    @property
    def _has_vision(self) -> bool:
        return bool(self.vision_adapter is not None and self.vision_adapter.is_configured)

    @property
    def _has_local(self) -> bool:
        return bool(self.local_adapter is not None and self.local_adapter.is_configured)

    @property
    def is_configured(self) -> bool:
        return self._has_vision or self._has_local

    @property
    def engine_label(self) -> str:
        if self._has_vision and self._has_local:
            return "hybrid"
        if self._has_vision:
            return "cloud_vision"
        if self._has_local:
            return "local_tesseract"
        return "none"

    def extract_pages(self, pages: list[L2PagePayload]) -> L2ExtractionResponse:
        if not self.is_configured:
            raise RuntimeError("L2_UNAVAILABLE")

        local_blocks: list[L2BlockDraft] = []
        vision_blocks: list[L2BlockDraft] = []
        local_err: Exception | None = None
        vision_err: Exception | None = None

        if self._has_local and self.local_adapter is not None:
            try:
                local_resp = self.local_adapter.extract_pages(pages)
                local_blocks = list(local_resp.blocks)
            except Exception as exc:
                local_err = exc

        if local_blocks and self.prefer_local_when_available:
            return L2ExtractionResponse(blocks=local_blocks)

        if self._has_vision and self.vision_adapter is not None:
            try:
                vision_resp = self.vision_adapter.extract_pages(pages)
                vision_blocks = list(vision_resp.blocks)
            except Exception as exc:
                vision_err = exc

        if local_blocks and vision_blocks:
            merged: list[L2BlockDraft] = list(local_blocks)
            seen = {(b.anchor.page, " ".join(b.text.split()).lower()) for b in local_blocks}
            for vb in vision_blocks:
                key = (vb.anchor.page, " ".join(vb.text.split()).lower())
                if key not in seen:
                    seen.add(key)
                    merged.append(vb)
            return L2ExtractionResponse(blocks=merged)

        if local_blocks:
            # Cloud failed/timed out or returned empty; gracefully preserve local word-level blocks
            return L2ExtractionResponse(blocks=local_blocks)

        if vision_blocks:
            return L2ExtractionResponse(blocks=vision_blocks)

        if vision_err is not None:
            raise vision_err
        if local_err is not None:
            raise local_err

        return L2ExtractionResponse(blocks=[])


def build_default_l2_adapter(
    *,
    api_key: str = "",
    endpoint: str = "",
    model: str = "MiniMax-M3.1-Flash",
    protocol: str = "anthropic",
    enable_local_tesseract: bool = True,
    timeout_seconds: float = 60.0,
    prefer_local_when_available: bool = False,
) -> L2VisionProtocol | NullL2VisionAdapter:
    """Build the best configured L2 adapter (Hybrid, Cloud Vision, Local Tesseract, or Null)."""
    vision: HttpVisionL2Adapter | None = None
    if api_key.strip() and endpoint.strip():
        vision = HttpVisionL2Adapter(
            api_key=api_key,
            endpoint=endpoint,
            model=model,
            protocol=protocol,
            timeout_seconds=timeout_seconds,
        )

    local: TesseractL2Adapter | None = None
    if enable_local_tesseract and is_tesseract_installed():
        local = TesseractL2Adapter(timeout_seconds=min(float(timeout_seconds), 25.0))

    if vision is not None and local is not None:
        return HybridL2Adapter(
            vision_adapter=vision,
            local_adapter=local,
            prefer_local_when_available=prefer_local_when_available,
        )
    if vision is not None:
        return vision
    if local is not None:
        return local
    return NullL2VisionAdapter()


def l2_runtime_status(
    *,
    api_key: str = "",
    endpoint: str = "",
    model: str = "MiniMax-M3.1-Flash",
    protocol: str = "anthropic",
    enable_local_tesseract: bool = True,
) -> dict[str, Any]:
    """Report current L2 engine availability without invoking external services."""
    _ = protocol
    cloud = bool(api_key.strip() and endpoint.strip())
    local = bool(enable_local_tesseract and is_tesseract_installed())
    if cloud and local:
        engine = "hybrid"
    elif cloud:
        engine = "cloud_vision"
    elif local:
        engine = "local_tesseract"
    else:
        engine = "none"
    return {
        "available": cloud or local,
        "engine": engine,
        "local_tesseract": local,
        "cloud_vision": cloud,
        "model": model.strip() if cloud else "",
    }
