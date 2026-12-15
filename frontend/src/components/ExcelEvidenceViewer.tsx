"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, RefreshCw, Table2 } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { ExcelCellRef, ExcelSheetPreviewDTO } from "@/lib/types";

export interface ExcelEvidenceContext {
  title: string;
  comparisonSummary?: string;
  rowSummary?: string;
  details?: Array<{ label: string; value: string; emphasis?: "danger" | "normal" }>;
  relatedCells?: Array<{ label: string; cell: ExcelCellRef }>;
  onSelectCell?: (cell: ExcelCellRef) => void;
}

interface ExcelEvidenceViewerProps {
  previewUrl: string;
  activeCell?: ExcelCellRef | null;
  evidenceContext?: ExcelEvidenceContext | null;
}

const ROW_HEIGHT = 32;
const VIEWPORT_ROWS = 28;
const OVERSCAN = 8;

function colIndexToLetter(zeroIdx: number): string {
  let n = Math.max(1, zeroIdx + 1);
  let res = "";
  while (n > 0) {
    const rem = (n - 1) % 26;
    res = String.fromCharCode(65 + rem) + res;
    n = Math.floor((n - 1) / 26);
  }
  return res;
}

export function ExcelEvidenceViewer({
  previewUrl,
  activeCell,
  evidenceContext,
}: ExcelEvidenceViewerProps) {
  const { t } = useI18n();
  const [data, setData] = useState<ExcelSheetPreviewDTO | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [reloadTick, setReloadTick] = useState(0);
  const [viewportTick, setViewportTick] = useState(0);
  const [localCell, setLocalCell] = useState<ExcelCellRef | null>(null);
  const scrollerRef = useRef<HTMLDivElement>(null);
  const lastContainerSizeRef = useRef<{ width: number; height: number }>({ width: 0, height: 0 });
  const reqSeqRef = useRef(0);

  // Sync local override whenever parent changes activeCell
  useEffect(() => {
    setLocalCell(null);
  }, [activeCell]);

  const effectiveCell = localCell || activeCell || null;

  useEffect(() => {
    const mySeq = ++reqSeqRef.current;
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    apiFetch<ExcelSheetPreviewDTO>(previewUrl, { signal: controller.signal })
      .then((res) => {
        if (mySeq === reqSeqRef.current) {
          setData(res);
          setLoading(false);
        }
      })
      .catch((err) => {
        if (controller.signal.aborted || mySeq !== reqSeqRef.current) return;
        setError(err instanceof Error ? err.message : "Preview error");
        setLoading(false);
      });
    return () => {
      controller.abort();
    };
  }, [previewUrl, reloadTick]);

  // Derive safe column letters (A, B, C...) across ALL rows so merged/empty rows[0] NEVER yield blank headers
  const colHeaders = useMemo(() => {
    if (!data) return [];
    const maxCols = Math.max(
      data.col_count || 0,
      ...data.rows.map((r) => Math.max(r.cells.length, ...r.cells.map((c) => c.col || 0)))
    );
    const letterByCol = new Map<number, string>();
    for (const row of data.rows) {
      for (const cell of row.cells) {
        if (cell.col >= 1 && cell.col_letter && !letterByCol.has(cell.col)) {
          letterByCol.set(cell.col, cell.col_letter);
        }
      }
      if (letterByCol.size >= maxCols) break;
    }
    return Array.from({ length: maxCols }, (_, idx) => ({
      col: idx + 1,
      letter: letterByCol.get(idx + 1) || colIndexToLetter(idx),
    }));
  }, [data]);

  // Separate frozen business header row cleanly so it stays sticky beneath A/B/C column letters
  const { frozenHeaderRow, bodyRows } = useMemo(() => {
    if (!data) return { frozenHeaderRow: null, bodyRows: [] };
    const frozenNum = data.frozen_header_row;
    const headerRow =
      frozenNum && frozenNum >= 1 ? data.rows.find((r) => r.row === frozenNum) || null : null;
    if (!headerRow) return { frozenHeaderRow: null, bodyRows: data.rows };
    return {
      frozenHeaderRow: headerRow,
      bodyRows: data.rows.filter((r) => r.row !== headerRow.row),
    };
  }, [data]);

  // Re-measure & recenter when the Excel viewer transitions from hidden (0px on mobile tab) to visible or resizes (P1-05)
  useEffect(() => {
    const container = scrollerRef.current;
    if (!container || typeof ResizeObserver === "undefined") return;
    lastContainerSizeRef.current = {
      width: Math.round(container.clientWidth),
      height: Math.round(container.clientHeight),
    };
    const observer = new ResizeObserver((entries) => {
      const entry = entries[0];
      const nextW = Math.round(entry?.contentRect?.width ?? container.clientWidth);
      const nextH = Math.round(entry?.contentRect?.height ?? container.clientHeight);
      const prev = lastContainerSizeRef.current;
      const becameVisible = (prev.width === 0 || prev.height === 0) && nextW > 0 && nextH > 0;
      const resizedMeaningfully =
        nextW > 0 &&
        nextH > 0 &&
        (Math.abs(nextW - prev.width) >= 16 || Math.abs(nextH - prev.height) >= 16);
      lastContainerSizeRef.current = { width: nextW, height: nextH };
      if (becameVisible || resizedMeaningfully) {
        setViewportTick((n) => n + 1);
      }
    });
    observer.observe(container);
    return () => observer.disconnect();
  }, [loading, error, data]);

  // Auto-scroll target Excel row & column ONLY inside the grid container (never scroll the outer window)
  useEffect(() => {
    if (!effectiveCell || !data || !scrollerRef.current) return;
    const idx = bodyRows.findIndex((r) => r.row === effectiveCell.row);
    if (idx >= 0) {
      const targetTop = Math.max(0, (idx - 3) * ROW_HEIGHT);
      scrollerRef.current.scrollTop = targetTop;
      setScrollTop(targetTop);
      const rafId = window.requestAnimationFrame(() => {
        const container = scrollerRef.current;
        if (!container || container.clientWidth <= 0 || container.clientHeight <= 0) return;
        const cellEl = container.querySelector<HTMLElement>('td[data-active="true"]');
        if (!cellEl) return;
        const cRect = container.getBoundingClientRect();
        const eRect = cellEl.getBoundingClientRect();
        if (cRect.width <= 0 || cRect.height <= 0) return;
        const nextLeft = Math.max(
          0,
          container.scrollLeft + (eRect.left - cRect.left) - Math.max(60, (cRect.width - eRect.width) / 2)
        );
        container.scrollLeft = nextLeft;
      });
      return () => window.cancelAnimationFrame(rafId);
    }
  }, [effectiveCell, data, bodyRows, viewportTick]);

  const { visibleRows, topSpacer, bottomSpacer } = useMemo(() => {
    const total = bodyRows.length;
    if (total === 0) return { visibleRows: [], topSpacer: 0, bottomSpacer: 0 };
    const startIdx = Math.max(0, Math.floor(scrollTop / ROW_HEIGHT) - OVERSCAN);
    const endIdx = Math.min(total, startIdx + VIEWPORT_ROWS + OVERSCAN * 2);
    return {
      visibleRows: bodyRows.slice(startIdx, endIdx),
      topSpacer: startIdx * ROW_HEIGHT,
      bottomSpacer: Math.max(0, (total - endIdx) * ROW_HEIGHT),
    };
  }, [bodyRows, scrollTop]);

  const activeRowObj = useMemo(() => {
    if (!effectiveCell || !data) return null;
    return data.rows.find((r) => r.row === effectiveCell.row) || null;
  }, [effectiveCell, data]);

  const activeCellObj = useMemo(() => {
    if (!effectiveCell || !activeRowObj) return null;
    return activeRowObj.cells.find((c) => c.col === effectiveCell.col) || null;
  }, [effectiveCell, activeRowObj]);

  const activeA1 = useMemo(() => {
    if (!effectiveCell) return null;
    const sheet = effectiveCell.sheet || data?.active_sheet || "Sheet";
    if (activeCellObj?.a1) return `${sheet}!${activeCellObj.a1}`;
    const letter = colIndexToLetter(Math.max(0, effectiveCell.col - 1));
    return `${sheet}!${letter}${effectiveCell.row}`;
  }, [effectiveCell, activeCellObj, data]);

  // Derive business row context (product name / description + column name) automatically when available
  const derivedRowSummary = useMemo(() => {
    if (evidenceContext?.rowSummary) return evidenceContext.rowSummary;
    if (!activeRowObj) return "";
    // Prefer first descriptive text cell (non-pure-numeric) in the row
    const descCell = activeRowObj.cells.find(
      (c) => c.raw_text && c.raw_text.trim().length > 1 && !/^[\d.,\s-]+$/.test(c.raw_text.trim())
    );
    return descCell?.raw_text?.trim() || "";
  }, [evidenceContext, activeRowObj]);

  const activeColBusinessLabel = useMemo(() => {
    if (!effectiveCell || !frozenHeaderRow) return "";
    const hdr = frozenHeaderRow.cells.find((c) => c.col === effectiveCell.col);
    return hdr?.raw_text?.trim() || "";
  }, [effectiveCell, frozenHeaderRow]);

  // Crisp comparison summary (e.g., "Net 420.5 kg > Gross 410 kg") from context or active weight row
  const effectiveComparisonSummary = useMemo(() => {
    if (evidenceContext?.comparisonSummary) return evidenceContext.comparisonSummary;
    if (!frozenHeaderRow || !activeRowObj) return "";
    const netHdr = frozenHeaderRow.cells.find((c) =>
      /\bnet\b.*(?:wt|weight)|n\.?\s*w\.?|净重/i.test(c.raw_text || "")
    );
    const grossHdr = frozenHeaderRow.cells.find((c) =>
      /\bgross\b.*(?:wt|weight)|g\.?\s*w\.?|毛重/i.test(c.raw_text || "")
    );
    if (!netHdr || !grossHdr) return "";
    const netCell = activeRowObj.cells.find((c) => c.col === netHdr.col);
    const grossCell = activeRowObj.cells.find((c) => c.col === grossHdr.col);
    const netRaw = (netCell?.raw_text || "").trim();
    const grossRaw = (grossCell?.raw_text || "").trim();
    const netNum = Number(netRaw.replace(/,/g, ""));
    const grossNum = Number(grossRaw.replace(/,/g, ""));
    if (!netRaw || !grossRaw || Number.isNaN(netNum) || Number.isNaN(grossNum)) return "";
    if (netNum > grossNum) {
      const unitMatch = /\((kg|kgs|lb|lbs|g|mt|t)\)/i.exec(netHdr.raw_text || grossHdr.raw_text || "");
      const unit = unitMatch ? unitMatch[1].toLowerCase() : "kg";
      return t(
        `Net ${netRaw} ${unit} > Gross ${grossRaw} ${unit}`,
        `净重 ${netRaw} ${unit} > 毛重 ${grossRaw} ${unit}`
      );
    }
    return "";
  }, [evidenceContext?.comparisonSummary, frozenHeaderRow, activeRowObj, t]);

  const relatedCellKeys = useMemo(() => {
    const s = new Set<string>();
    for (const rc of evidenceContext?.relatedCells || []) {
      s.add(`${rc.cell.row}:${rc.cell.col}`);
    }
    return s;
  }, [evidenceContext]);

  const handleJumpCell = (cell: ExcelCellRef) => {
    setLocalCell(cell);
    evidenceContext?.onSelectCell?.(cell);
  };

  const showSummaryStrip = Boolean(!loading && !error && data && (evidenceContext || effectiveCell));

  return (
    <div className="flex h-full flex-col bg-[var(--surface-warm)]" data-testid="excel-evidence-viewer">
      {/* Top Sheet Toolbar */}
      <div className="flex items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-xs">
        <div className="flex items-center gap-2 min-w-0">
          <Table2 className="h-3.5 w-3.5 text-[var(--accent)] shrink-0" aria-hidden="true" />
          <span className="font-semibold text-[var(--fg)] truncate">
            {data?.active_sheet || t("Sheet", "工作表")}
          </span>
          <span className="text-[var(--muted)] font-mono-num shrink-0">
            {data ? `${data.row_count} × ${colHeaders.length || data.col_count}` : ""}
          </span>
        </div>
        {activeA1 && (
          <span
            data-testid="excel-active-cell-pill"
            className="rounded-full px-2.5 py-0.5 text-xs font-semibold tdg-badge-danger font-mono-num shrink-0"
          >
            {activeA1}
          </span>
        )}
      </div>

      {/* Compact Business Evidence Summary Strip (Screenshot 07) */}
      {showSummaryStrip && (
        <div
          data-testid="excel-evidence-summary"
          className="border-b border-[var(--border)] bg-[var(--bg)] px-3.5 py-2.5 text-xs space-y-1.5"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="min-w-0 space-y-0.5">
              <div className="flex flex-wrap items-baseline gap-x-1.5 gap-y-0.5">
                <span className="font-bold text-[var(--fg)]">
                  {evidenceContext?.title ||
                    `${data?.active_sheet || t("Sheet", "工作表")} · ${t("Row", "第")} ${effectiveCell?.row ?? ""}${t("", " 行")}`}
                </span>
                {effectiveComparisonSummary && (
                  <>
                    <span aria-hidden="true" className="text-[var(--muted)]">·</span>
                    <span
                      data-testid="excel-comparison-summary"
                      className="font-mono-num font-bold text-[var(--danger)] whitespace-normal break-words"
                    >
                      {effectiveComparisonSummary}
                    </span>
                  </>
                )}
                {derivedRowSummary && derivedRowSummary !== effectiveComparisonSummary && (
                  <>
                    <span aria-hidden="true" className="text-[var(--muted)]">·</span>
                    <span
                      data-testid="excel-row-summary"
                      className="font-medium text-[var(--fg-2)] whitespace-normal break-words"
                    >
                      {derivedRowSummary}
                    </span>
                  </>
                )}
              </div>
              {activeCellObj && (
                <div className="flex flex-wrap items-center gap-2 text-[var(--fg-2)]">
                  <span>
                    {activeColBusinessLabel || activeCellObj.a1}:{" "}
                    <strong className="font-mono-num text-[var(--danger)]">{activeCellObj.raw_text || "—"}</strong>
                  </span>
                  {evidenceContext?.details?.map((d, i) => (
                    <span key={i} className="inline-flex items-center gap-1">
                      <span aria-hidden="true" className="text-[var(--border-control)]">|</span>
                      <span className="text-[var(--muted)]">{d.label}:</span>
                      <strong
                        className={`font-mono-num ${
                          d.emphasis === "danger" ? "text-[var(--danger)]" : "text-[var(--fg)]"
                        }`}
                      >
                        {d.value}
                      </strong>
                    </span>
                  ))}
                </div>
              )}
            </div>

            {evidenceContext?.relatedCells && evidenceContext.relatedCells.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                {evidenceContext.relatedCells.map((rc, idx) => {
                  const isSelected =
                    effectiveCell?.row === rc.cell.row && effectiveCell?.col === rc.cell.col;
                  return (
                    <button
                      key={idx}
                      type="button"
                      onClick={() => handleJumpCell(rc.cell)}
                      className={`rounded border px-2 py-0.5 text-[11px] font-semibold font-mono-num transition-colors ${
                        isSelected
                          ? "border-[var(--danger)] bg-[var(--danger)] text-white"
                          : "border-[var(--border-control)] bg-[var(--surface)] text-[var(--fg-2)] hover:border-[var(--accent)] hover:text-[var(--accent)]"
                      }`}
                    >
                      {rc.label}
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      )}

      {error ? (
        <div className="m-auto max-w-sm rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 text-center">
          <AlertTriangle className="mx-auto mb-2 h-6 w-6 text-[var(--warn)]" aria-hidden="true" />
          <p className="text-sm font-semibold">{t("Spreadsheet preview unavailable", "表格预览加载失败")}</p>
          <button
            type="button"
            onClick={() => setReloadTick((n) => n + 1)}
            className="tdg-btn tdg-btn-primary mt-3 text-xs"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{t("Retry", "重试加载")}</span>
          </button>
        </div>
      ) : loading || !data ? (
        <div className="flex flex-1 items-center justify-center text-xs text-[var(--muted)]">
          {t("Loading spreadsheet grid...", "正在加载 Excel 表格原件...")}
        </div>
      ) : (
        <div
          ref={scrollerRef}
          onScroll={(e) => setScrollTop(e.currentTarget.scrollTop)}
          className="flex-1 overflow-auto bg-[var(--surface)]"
        >
          <table className="w-full border-collapse text-xs font-mono-num">
            <thead className="sticky top-0 z-20 bg-[var(--surface-warm)] border-b border-[var(--border)]">
              <tr>
                <th className="sticky left-0 z-30 w-10 min-w-[40px] max-w-[40px] border-r-2 border-[var(--border)] bg-[var(--surface-warm)] px-2 py-1.5 text-center text-[var(--muted)]">
                  #
                </th>
                {colHeaders.map((ch) => (
                  <th
                    key={ch.col}
                    className="border-r border-[var(--border)] px-2 py-1.5 text-left font-semibold text-[var(--fg-2)]"
                  >
                    {ch.letter}
                  </th>
                ))}
              </tr>
              {frozenHeaderRow && (
                <tr
                  data-testid="excel-frozen-business-header"
                  data-row={frozenHeaderRow.row}
                  className="border-t border-b-2 border-[var(--border)] bg-[var(--bg)] text-[var(--fg)] font-sans"
                >
                  <th className="sticky left-0 z-30 w-10 min-w-[40px] max-w-[40px] border-r-2 border-[var(--border)] bg-[var(--surface-warm)] px-2 py-1.5 text-center font-mono-num text-[var(--muted)]">
                    {frozenHeaderRow.row}
                  </th>
                  {colHeaders.map((ch) => {
                    const cell = frozenHeaderRow.cells.find((c) => c.col === ch.col);
                    const isTarget =
                      effectiveCell?.row === frozenHeaderRow.row && effectiveCell?.col === ch.col;
                    return (
                      <th
                        key={`${frozenHeaderRow.row}-${ch.col}`}
                        data-cell={cell?.a1}
                        data-active={isTarget ? "true" : "false"}
                        title={cell?.raw_text || ""}
                        className={`border-r border-[var(--border-soft)] px-2 py-1.5 text-left font-semibold whitespace-nowrap max-w-[220px] truncate ${
                          isTarget
                            ? "outline-2 outline-[var(--danger)] bg-red-100/80 text-[var(--danger)]"
                            : "text-[var(--fg)]"
                        }`}
                      >
                        {cell?.raw_text || ""}
                      </th>
                    );
                  })}
                </tr>
              )}
            </thead>
            <tbody>
              {topSpacer > 0 && (
                <tr style={{ height: `${topSpacer}px` }}>
                  <td colSpan={colHeaders.length + 1} />
                </tr>
              )}
              {visibleRows.map((row) => {
                const isRowActive = effectiveCell?.row === row.row;
                const cellByCol = new Map(row.cells.map((c) => [c.col, c]));
                return (
                  <tr
                    key={row.row}
                    data-row={row.row}
                    style={{ height: `${ROW_HEIGHT}px` }}
                    className={`border-b border-[var(--border-soft)] ${
                      isRowActive ? "bg-red-50/50" : "bg-[var(--surface)]"
                    }`}
                  >
                    <td className="sticky left-0 z-10 w-10 min-w-[40px] max-w-[40px] border-r-2 border-[var(--border)] bg-[var(--surface-warm)] px-2 text-center text-[var(--muted)]">
                      {row.row}
                    </td>
                    {colHeaders.map((ch) => {
                      const cell = cellByCol.get(ch.col);
                      const isTarget =
                        effectiveCell?.row === row.row && effectiveCell?.col === ch.col;
                      const isRelated = !isTarget && relatedCellKeys.has(`${row.row}:${ch.col}`);
                      const a1 = cell?.a1 || `${ch.letter}${row.row}`;
                      const text = cell?.raw_text || "";
                      return (
                        <td
                          key={a1}
                          data-cell={a1}
                          data-active={isTarget ? "true" : "false"}
                          className={`border-r border-[var(--border-soft)] px-2 py-1 whitespace-nowrap max-w-[220px] truncate ${
                            isTarget
                              ? "outline-2 outline-[var(--danger)] bg-red-100/80 font-bold text-[var(--danger)]"
                              : isRelated
                                ? "bg-amber-50/90 font-semibold text-[var(--warn)]"
                                : "text-[var(--fg)]"
                          }`}
                          title={text}
                        >
                          {text}
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
              {bottomSpacer > 0 && (
                <tr style={{ height: `${bottomSpacer}px` }}>
                  <td colSpan={colHeaders.length + 1} />
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
