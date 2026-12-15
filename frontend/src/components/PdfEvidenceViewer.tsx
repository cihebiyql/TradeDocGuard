"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { AlertTriangle, ChevronLeft, ChevronRight, RefreshCw, ZoomIn, ZoomOut } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { projectPdfNormRect } from "@/lib/validators";
import type { PdfNormRect } from "@/lib/types";

export interface PdfOverlayBox {
  findingId: string;
  ruleId: string;
  rect: PdfNormRect;
  active: boolean;
}

interface PdfEvidenceViewerProps {
  streamUrl: string;
  targetPage: number;
  overlays: PdfOverlayBox[];
  onSelectFinding?: (findingId: string) => void;
}

interface PdfPageLike {
  getViewport: (opts: { scale: number }) => { width: number; height: number };
  render: (ctx: { canvasContext: CanvasRenderingContext2D; viewport: { width: number; height: number } }) => {
    promise: Promise<void>;
    cancel: () => void;
  };
}

interface PdfDocLike {
  numPages: number;
  getPage: (n: number) => Promise<PdfPageLike>;
  destroy?: () => Promise<void> | void;
}

export function PdfEvidenceViewer({
  streamUrl,
  targetPage,
  overlays,
  onSelectFinding,
}: PdfEvidenceViewerProps) {
  const { t } = useI18n();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const pdfDocRef = useRef<PdfDocLike | null>(null);
  const renderTaskRef = useRef<{ cancel: () => void } | null>(null);
  const targetPageRef = useRef(targetPage);
  targetPageRef.current = targetPage;

  const [numPages, setNumPages] = useState(1);
  const [page, setPage] = useState(Math.max(1, targetPage));
  const [scale, setScale] = useState(1.05);
  const [canvasDims, setCanvasDims] = useState({ width: 595, height: 842 });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadTick, setReloadTick] = useState(0);

  useEffect(() => {
    if (targetPage >= 1 && targetPage <= numPages) {
      setPage(targetPage);
    }
  }, [targetPage, numPages]);

  const loadDocument = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const resp = await fetch(streamUrl, { credentials: "include" });
      if (!resp.ok) {
        throw new Error(`Stream returned HTTP ${resp.status}`);
      }
      const bytes = new Uint8Array(await resp.arrayBuffer());
      const pdfjs = await import("pdfjs-dist");
      if (pdfjs.GlobalWorkerOptions) {
        pdfjs.GlobalWorkerOptions.workerSrc = "/pdf.worker.min.mjs";
      }
      const loadingTask = pdfjs.getDocument({ data: bytes });
      const doc = (await loadingTask.promise) as unknown as PdfDocLike;
      if (pdfDocRef.current?.destroy) {
        void pdfDocRef.current.destroy();
      }
      pdfDocRef.current = doc;
      setNumPages(doc.numPages);
      setPage((prev) => Math.min(Math.max(1, targetPageRef.current || prev), doc.numPages));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load PDF");
    } finally {
      setLoading(false);
    }
  }, [streamUrl]);

  useEffect(() => {
    void loadDocument();
    return () => {
      if (renderTaskRef.current) {
        try {
          renderTaskRef.current.cancel();
        } catch {
          // ignore
        }
      }
      if (pdfDocRef.current?.destroy) {
        void pdfDocRef.current.destroy();
        pdfDocRef.current = null;
      }
    };
  }, [loadDocument, reloadTick]);

  useEffect(() => {
    const doc = pdfDocRef.current;
    const canvas = canvasRef.current;
    if (!doc || !canvas || loading || error) return;

    let cancelled = false;
    (async () => {
      try {
        if (renderTaskRef.current) {
          try {
            renderTaskRef.current.cancel();
          } catch {
            // ignore
          }
        }
        const pg = await doc.getPage(Math.min(Math.max(1, page), doc.numPages));
        if (cancelled) return;
        const viewport = pg.getViewport({ scale });
        canvas.width = Math.floor(viewport.width);
        canvas.height = Math.floor(viewport.height);
        setCanvasDims({ width: viewport.width, height: viewport.height });
        const ctx = canvas.getContext("2d");
        if (!ctx) return;
        const task = pg.render({ canvasContext: ctx, viewport });
        renderTaskRef.current = task;
        await task.promise;
      } catch {
        // ignore cancel exceptions
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [page, scale, loading, error]);

  const pageOverlays = overlays.filter((o) => o.rect.page === page);

  return (
    <div className="flex h-full flex-col bg-[var(--surface-warm)]" data-testid="pdf-evidence-viewer">
      {/* Compact PDF Toolbar */}
      <div className="flex items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-xs">
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            aria-label={t("Previous page", "上一页")}
            disabled={page <= 1}
            onClick={() => setPage((p) => Math.max(1, p - 1))}
            className="tdg-btn p-1"
          >
            <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
          <span className="font-mono-num text-[var(--fg-2)]" data-testid="pdf-page-indicator">
            {t("Page", "第")}{" "}
            <input
              type="number"
              min={1}
              max={numPages}
              aria-label={t("Jump to page", "跳转到页码")}
              data-testid="pdf-page-input"
              value={page}
              onChange={(e) => {
                const v = Number(e.target.value);
                if (Number.isInteger(v) && v >= 1 && v <= numPages) {
                  setPage(v);
                }
              }}
              className="w-11 rounded border border-[var(--border)] bg-[var(--surface)] px-1 py-0.5 text-center font-mono-num text-xs text-[var(--fg)]"
            />{" "}
            / {numPages}
          </span>
          <button
            type="button"
            aria-label={t("Next page", "下一页")}
            disabled={page >= numPages}
            onClick={() => setPage((p) => Math.min(numPages, p + 1))}
            className="tdg-btn p-1"
          >
            <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            aria-label={t("Zoom out", "缩小")}
            onClick={() => setScale((s) => Math.max(0.6, +(s - 0.15).toFixed(2)))}
            className="tdg-btn p-1"
          >
            <ZoomOut className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
          <span className="font-mono-num w-11 text-center text-[var(--fg-2)]">
            {Math.round(scale * 100)}%
          </span>
          <button
            type="button"
            aria-label={t("Zoom in", "放大")}
            onClick={() => setScale((s) => Math.min(2.0, +(s + 0.15).toFixed(2)))}
            className="tdg-btn p-1"
          >
            <ZoomIn className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>
      </div>

      {/* Canvas & Vermilion Red-Box Overlay */}
      <div className="relative flex-1 overflow-auto p-4 flex justify-center items-start">
        {error ? (
          <div
            data-testid="pdf-local-error"
            className="my-12 max-w-sm rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 text-center"
          >
            <AlertTriangle className="mx-auto mb-2 h-6 w-6 text-[var(--warn)]" aria-hidden="true" />
            <p className="text-sm font-semibold text-[var(--fg)]">
              {t("Document Preview Unavailable", "原文加载失败")}
            </p>
            <p className="mt-1 text-xs text-[var(--muted)]">
              {t(
                "Left-pane discrepancy review and amendment copy remain fully available.",
                "左侧不符点核销与勘误单复制不受影响，可点击下方重试加载原文。"
              )}
            </p>
            <button
              type="button"
              onClick={() => setReloadTick((n) => n + 1)}
              className="tdg-btn tdg-btn-primary mt-3 text-xs"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t("Retry Load", "重试加载")}</span>
            </button>
          </div>
        ) : (
          <div
            className="relative bg-white shadow-sm border border-[var(--border)]"
            style={{ width: `${canvasDims.width}px`, height: `${canvasDims.height}px` }}
          >
            <canvas ref={canvasRef} className="block" />
            {loading && (
              <div className="absolute inset-0 flex items-center justify-center bg-white/80 text-xs text-[var(--muted)]">
                {t("Rendering PDF page...", "正在渲染原件 PDF...")}
              </div>
            )}
            {!loading &&
              pageOverlays.map((ov, i) => {
                const box = projectPdfNormRect(ov.rect, canvasDims.width, canvasDims.height);
                return (
                  <button
                    key={`${ov.findingId}-${i}`}
                    type="button"
                    data-testid={`pdf-evidence-box-${ov.ruleId}`}
                    data-active={ov.active ? "true" : "false"}
                    aria-label={`${ov.ruleId} evidence box on page ${ov.rect.page}`}
                    onClick={() => onSelectFinding?.(ov.findingId)}
                    className="tdg-evidence-box"
                    style={{
                      left: `${box.left}px`,
                      top: `${box.top}px`,
                      width: `${box.width}px`,
                      height: `${box.height}px`,
                    }}
                  >
                    <span className="absolute top-0 right-0 rounded-bl-sm bg-[var(--danger)] px-1 py-0 text-[9px] font-bold leading-[14px] text-white font-mono-num pointer-events-none">
                      {ov.ruleId}
                    </span>
                  </button>
                );
              })}
          </div>
        )}
      </div>
    </div>
  );
}
