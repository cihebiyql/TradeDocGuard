"""ProcessPoolExecutor isolation for CPU-bound PDF/Excel parsing so FastAPI event loop stays responsive."""

from __future__ import annotations

import asyncio
import atexit
import concurrent.futures
import datetime
from decimal import Decimal
from typing import Any

from openpyxl.utils import get_column_letter

from doc_core.excel_parser import parse_excel
from doc_core.ingestion_gate import inspect_file
from doc_core.l2_adapters import build_default_l2_adapter
from doc_core.pipeline import parse_document
from trade_domain.mapper import map_parsed_document
from trade_domain.rules import evaluate_rules
from trade_domain.schemas import MasterPartyBaseline, RuleEngineConfig, TradeDocumentPayload
from trade_domain.vision_extractor import enrich_trade_payload_with_vision

_POOL: concurrent.futures.ProcessPoolExecutor | None = None


def _get_pool(max_workers: int = 2) -> concurrent.futures.ProcessPoolExecutor:
    global _POOL
    if _POOL is None:
        _POOL = concurrent.futures.ProcessPoolExecutor(max_workers=max_workers)
    return _POOL


def shutdown_pool() -> None:
    global _POOL
    if _POOL is not None:
        _POOL.shutdown(wait=False, cancel_futures=True)
        _POOL = None


atexit.register(shutdown_pool)


def run_batch_parse_and_evaluate_worker(
    doc_specs: list[dict[str, Any]],
    trade_mode: str,
    lc_tolerance_pct: str,
    reference_date_iso: str,
    master_parties_raw: list[dict[str, Any]],
    l2_vision_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Top-level picklable worker executing doc_core parsing + trade_domain mapping + 30 deterministic rules."""
    payloads: list[TradeDocumentPayload] = []
    mapped_by_doc_id: dict[str, dict[str, Any]] = {}
    l2_adapter = build_default_l2_adapter(**(l2_vision_cfg or {}), prefer_local_when_available=True)

    for spec in doc_specs:
        doc_id = spec["doc_id"]
        doc_type = spec["doc_type"]
        parse_tier = spec["parse_tier"]
        filename = spec["filename"]
        overrides = spec.get("parser_overrides") or {}

        if parse_tier == "SKIPPED":
            tp = TradeDocumentPayload(doc_type=doc_type, parse_tier="SKIPPED", filename=filename)
            payloads.append(tp)
            mapped_by_doc_id[doc_id] = {
                "structured_json": tp.model_dump(mode="json"),
                "anchors_json": {},
                "confidence_json": {},
            }
            continue

        raw_bytes = spec["raw_bytes"]
        parsed = parse_document(
            raw_bytes,
            filename,
            sheet_selector=spec.get("sheet_selector"),
            page_range=spec.get("page_range"),
            l2_authorized=(parse_tier == "L2"),
            l2_adapter=l2_adapter,
        )
        tp = map_parsed_document(parsed, doc_type=doc_type, parser_overrides=overrides)
        tp = enrich_trade_payload_with_vision(
            tp,
            raw_bytes=raw_bytes,
            filename=filename,
            parsed_doc=parsed,
            doc_type=doc_type,
            vision_cfg=l2_vision_cfg,
            page_range=spec.get("page_range"),
        )
        payloads.append(tp)
        mapped_by_doc_id[doc_id] = {
            "structured_json": tp.model_dump(mode="json"),
            "anchors_json": {k: v.model_dump(mode="json") for k, v in tp.anchors.items()},
            "confidence_json": tp.confidence,
        }

    cfg = RuleEngineConfig(
        trade_mode=trade_mode,
        lc_tolerance_pct=Decimal(lc_tolerance_pct or "0"),
        reference_date=datetime.date.fromisoformat(reference_date_iso),
        master_parties=[MasterPartyBaseline.model_validate(m) for m in master_parties_raw],
    )
    rule_out = evaluate_rules(payloads, cfg)
    return {
        "mapped_by_doc_id": mapped_by_doc_id,
        "rule_output": rule_out.model_dump(mode="json"),
    }


async def run_parse_and_evaluate_async(
    doc_specs: list[dict[str, Any]],
    *,
    trade_mode: str,
    lc_tolerance_pct: str,
    reference_date_iso: str,
    master_parties_raw: list[dict[str, Any]],
    l2_vision_cfg: dict[str, Any] | None = None,
    max_workers: int = 2,
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    """Offload CPU-bound parsing & 30-rule evaluation to ProcessPoolExecutor with enforced timeout."""
    loop = asyncio.get_running_loop()
    pool = _get_pool(max_workers=max_workers)
    fut = loop.run_in_executor(
        pool,
        run_batch_parse_and_evaluate_worker,
        doc_specs,
        trade_mode,
        lc_tolerance_pct,
        reference_date_iso,
        master_parties_raw,
        l2_vision_cfg,
    )
    if timeout_seconds is not None and timeout_seconds > 0:
        return await asyncio.wait_for(fut, timeout=timeout_seconds)
    return await fut


def build_excel_sheet_preview(raw_bytes: bytes, filename: str, sheet_selector: str | None = None) -> dict[str, Any]:
    """Read structured Excel cell grid with 1-based row/col alignment matching ExcelCellRef."""
    gate = inspect_file(raw_bytes, filename)
    parsed = parse_excel(raw_bytes, gate, sheet_selector=sheet_selector)
    tbl = parsed.tables[0] if parsed.tables else None
    rows_out: list[dict[str, Any]] = []
    header_row_idx = 1
    if tbl:
        for row in tbl.rows:
            if not row:
                continue
            r_num = row[0].anchor.row  # type: ignore[union-attr]
            lows = [c.raw_text.strip().lower() for c in row]
            if any("hs" in t for t in lows) and any("carton" in t or "qty" in t for t in lows):
                header_row_idx = r_num
            rows_out.append(
                {
                    "row": r_num,
                    "cells": [
                        {
                            "row": c.anchor.row,  # type: ignore[union-attr]
                            "col": c.anchor.col,  # type: ignore[union-attr]
                            "col_letter": get_column_letter(c.anchor.col),  # type: ignore[union-attr]
                            "a1": f"{get_column_letter(c.anchor.col)}{c.anchor.row}",  # type: ignore[union-attr]
                            "raw_text": c.raw_text,
                            "value": str(c.value) if c.value is not None else "",
                            "is_merged_fill": c.is_merged_fill,
                            "cell_error": c.cell_error,
                        }
                        for c in row
                    ],
                }
            )
    return {
        "filename": filename,
        "sheets": gate.sheet_names,
        "active_sheet": tbl.sheet_name if tbl else (gate.sheet_names[0] if gate.sheet_names else ""),
        "frozen_header_row": header_row_idx,
        "row_count": len(rows_out),
        "col_count": max((len(r["cells"]) for r in rows_out), default=0),
        "rows": rows_out,
    }
