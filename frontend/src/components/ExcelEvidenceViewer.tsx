"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, RefreshCw, Table2 } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { ExcelCellRef, ExcelSheetPreviewDTO } from "@/lib/types";

interface ExcelEvidenceViewerProps {
  previewUrl: string;
  activeCell?: ExcelCellRef | null;
}

const ROW_HEIGHT = 32;
const VIEWPORT_ROWS = 28;
const OVERSCAN = 8;

export function ExcelEvidenceViewer({ previewUrl, activeCell }: ExcelEvidenceViewerProps) {
  const { t } = useI18n();
  const [data, setData] = useState<ExcelSheetPreviewDTO | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [reloadTick, setReloadTick] = useState(0);
  const scrollerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    apiFetch<ExcelSheetPreviewDTO>(previewUrl)
      .then((res) => {
        if (active) setData(res);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : "Preview error");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [previewUrl, reloadTick]);

  // Auto-scroll target Excel row & column into view (both vertical and horizontal)
  useEffect(() => {
    if (!activeCell || !data || !scrollerRef.current) return;
    const idx = data.rows.findIndex((r) => r.row === activeCell.row);
    if (idx >= 0) {
      const targetTop = Math.max(0, (idx - 3) * ROW_HEIGHT);
      scrollerRef.current.scrollTop = targetTop;
      setScrollTop(targetTop);
      window.requestAnimationFrame(() => {
        const cellEl = scrollerRef.current?.querySelector<HTMLElement>('td[data-active="true"]');
        cellEl?.scrollIntoView?.({ block: "nearest", inline: "center" });
      });
    }
  }, [activeCell, data]);

  const { visibleRows, topSpacer, bottomSpacer } = useMemo(() => {
    if (!data) return { visibleRows: [], topSpacer: 0, bottomSpacer: 0 };
    const total = data.rows.length;
    const startIdx = Math.max(0, Math.floor(scrollTop / ROW_HEIGHT) - OVERSCAN);
    const endIdx = Math.min(total, startIdx + VIEWPORT_ROWS + OVERSCAN * 2);
    return {
      visibleRows: data.rows.slice(startIdx, endIdx),
      topSpacer: startIdx * ROW_HEIGHT,
      bottomSpacer: Math.max(0, (total - endIdx) * ROW_HEIGHT),
    };
  }, [data, scrollTop]);

  const activeA1 = useMemo(() => {
    if (!activeCell || !data) return null;
    const row = data.rows.find((r) => r.row === activeCell.row);
    const cell = row?.cells.find((c) => c.col === activeCell.col);
    return cell ? `${activeCell.sheet}!${cell.a1}` : `${activeCell.sheet}!R${activeCell.row}C${activeCell.col}`;
  }, [activeCell, data]);

  return (
    <div className="flex h-full flex-col bg-[var(--surface-warm)]" data-testid="excel-evidence-viewer">
      <div className="flex items-center justify-between border-b border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-xs">
        <div className="flex items-center gap-2">
          <Table2 className="h-3.5 w-3.5 text-[var(--accent)]" aria-hidden="true" />
          <span className="font-semibold text-[var(--fg)]">{data?.active_sheet || "Sheet"}</span>
          <span className="text-[var(--muted)] font-mono-num">
            {data ? `${data.row_count} × ${data.col_count}` : ""}
          </span>
        </div>
        {activeA1 && (
          <span
            data-testid="excel-active-cell-pill"
            className="rounded-full px-2.5 py-0.5 text-xs font-semibold tdg-badge-danger font-mono-num"
          >
            {activeA1}
          </span>
        )}
      </div>

      {error ? (
        <div className="m-auto max-w-sm rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 text-center">
          <AlertTriangle className="mx-auto mb-2 h-6 w-6 text-[var(--warn)]" aria-hidden="true" />
          <p className="text-sm font-semibold">{t("Spreadsheet preview failed", "表格预览加载失败")}</p>
          <button type="button" onClick={() => setReloadTick((n) => n + 1)} className="tdg-btn tdg-btn-primary mt-3 text-xs">
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{t("Retry", "重试加载")}</span>
          </button>
        </div>
      ) : loading || !data ? (
        <div className="flex flex-1 items-center justify-center text-xs text-[var(--muted)]">
          {t("Loading spreadsheet grid...", "正在加载 Excel 网格...")}
        </div>
      ) : (
        <div
          ref={scrollerRef}
          onScroll={(e) => setScrollTop(e.currentTarget.scrollTop)}
          className="flex-1 overflow-auto bg-[var(--surface)]"
        >
          <table className="w-full border-collapse text-xs font-mono-num">
            <thead className="sticky top-0 z-10 bg-[var(--surface-warm)] border-b border-[var(--border)]">
              <tr>
                <th className="sticky left-0 z-20 w-10 border-r border-[var(--border)] bg-[var(--surface-warm)] px-2 py-1.5 text-center text-[var(--muted)]">#</th>
                {Array.from({ length: data.col_count }, (_, idx) => {
                  const sampleCell = data.rows[0]?.cells[idx];
                  const colLabel = sampleCell?.col_letter || String(idx + 1);
                  return (
                    <th
                      key={colLabel}
                      className="border-r border-[var(--border)] px-2 py-1.5 text-left font-semibold text-[var(--fg-2)]"
                    >
                      {colLabel}
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody>
              {topSpacer > 0 && (
                <tr style={{ height: `${topSpacer}px` }}>
                  <td colSpan={data.col_count + 1} />
                </tr>
              )}
              {visibleRows.map((row) => {
                const isRowActive = activeCell?.row === row.row;
                return (
                  <tr
                    key={row.row}
                    data-row={row.row}
                    style={{ height: `${ROW_HEIGHT}px` }}
                    className={`border-b border-[var(--border-soft)] ${
                      isRowActive ? "bg-red-50/50" : "bg-[var(--surface)]"
                    }`}
                  >
                    <td className="sticky left-0 z-10 border-r border-[var(--border)] bg-[var(--surface-warm)] px-2 text-center text-[var(--muted)]">
                      {row.row}
                    </td>
                    {row.cells.map((cell) => {
                      const isTarget =
                        activeCell?.row === cell.row && activeCell?.col === cell.col;
                      return (
                        <td
                          key={cell.a1}
                          data-cell={cell.a1}
                          data-active={isTarget ? "true" : "false"}
                          className={`border-r border-[var(--border-soft)] px-2 py-1 whitespace-nowrap max-w-[220px] truncate ${
                            isTarget
                              ? "outline-2 outline-[var(--danger)] bg-red-100/70 font-bold text-[var(--danger)]"
                              : "text-[var(--fg)]"
                          }`}
                          title={cell.raw_text}
                        >
                          {cell.raw_text}
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
              {bottomSpacer > 0 && (
                <tr style={{ height: `${bottomSpacer}px` }}>
                  <td colSpan={data.col_count + 1} />
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
