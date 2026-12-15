"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ChevronLeft,
  ChevronRight,
  Eye,
  EyeOff,
  Maximize2,
  RefreshCw,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { apiFetchBinary } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { projectPdfNormRect } from "@/lib/validators";
import type { PdfNormRect } from "@/lib/types";

export interface PdfOverlayBox {
  findingId: string;
  ruleId: string;
  rect: PdfNormRect;
  active: boolean;
  label?: string;
}

interface PdfEvidenceViewerProps {
  streamUrl: string;
  targetPage: number;
  overlays: PdfOverlayBox[];
  onSelectFinding?: (findingId: string) => void;
}

interface PdfPageLike {
  getViewport: (opts: { scale: number }) => { width: number; height: number };
  render: (ctx: {
    canvasContext: CanvasRenderingContext2D;
    viewport: { width: number; height: number };
  }) => {
    promise: Promise<void>;
    cancel: () => void;
  };
}

interface PdfDocLike {
  numPages: number;
  getPage: (n: number) => Promise<PdfPageLike>;
  destroy?: () => Promise<void> | void;
}

interface PositionedOverlay {
  overlay: PdfOverlayBox;
  key: string;
  box: { left: number; top: number; width: number; height: number };
  pillPlacement: "above" | "below";
  pillRelLeft: number;
  pillTop: number;
  staggered: boolean;
}

const PILL_HEIGHT = 18;
const PILL_GAP = 2;

function layoutExternalPills(
  overlays: PdfOverlayBox[],
  canvasWidth: number,
  canvasHeight: number
): PositionedOverlay[] {
  // Place active overlays first so the focused finding gets the cleanest direct position
  const indexed = overlays.map((ov, idx) => ({
    ov,
    idx,
    box: projectPdfNormRect(ov.rect, canvasWidth, canvasHeight),
  }));
  const ordered = [...indexed].sort((a, b) => {
    if (a.ov.active !== b.ov.active) return a.ov.active ? -1 : 1;
    if (Math.abs(a.box.top - b.box.top) > 4) return a.box.top - b.box.top;
    return a.box.left - b.box.left;
  });

  const placedPills: Array<{ x0: number; x1: number; y0: number; y1: number }> = [];
  const results = new Map<number, PositionedOverlay>();

  const collides = (x0: number, y0: number, w: number): boolean => {
    const x1 = x0 + w;
    const y1 = y0 + PILL_HEIGHT;
    return placedPills.some(
      (r) => x0 < r.x1 + 4 && x1 + 4 > r.x0 && y0 < r.y1 + 2 && y1 + 2 > r.y0
    );
  };

  for (const item of ordered) {
    const { ov, idx, box } = item;
    const pillW = Math.max(32, ov.ruleId.length * 7 + 12);
    const defaultAbove = box.top >= PILL_HEIGHT + PILL_GAP + 2;
    const primaryPlacement: "above" | "below" = defaultAbove ? "above" : "below";
    const altPlacement: "above" | "below" = primaryPlacement === "above" ? "below" : "above";

    const yFor = (pl: "above" | "below") =>
      pl === "above" ? box.top - PILL_HEIGHT - PILL_GAP : box.top + box.height + PILL_GAP;

    const canUseAlt =
      altPlacement === "above"
        ? box.top >= PILL_HEIGHT + PILL_GAP + 2
        : box.top + box.height + PILL_HEIGHT + PILL_GAP <= canvasHeight - 2;

    let chosenPlacement: "above" | "below" = primaryPlacement;
    let chosenAbsX = Math.max(0, Math.min(box.left, Math.max(0, canvasWidth - pillW)));
    let staggered = false;

    const candidates: Array<{ pl: "above" | "below"; absX: number; isStaggered: boolean }> = [
      { pl: primaryPlacement, absX: chosenAbsX, isStaggered: false },
      {
        pl: primaryPlacement,
        absX: Math.max(0, Math.min(box.left + box.width - pillW, Math.max(0, canvasWidth - pillW))),
        isStaggered: true,
      },
    ];
    if (canUseAlt) {
      candidates.push({ pl: altPlacement, absX: chosenAbsX, isStaggered: false });
      candidates.push({
        pl: altPlacement,
        absX: Math.max(0, Math.min(box.left + box.width - pillW, Math.max(0, canvasWidth - pillW))),
        isStaggered: true,
      });
    }
    for (let step = 1; step <= 5; step++) {
      const rightX = Math.min(Math.max(0, canvasWidth - pillW), box.left + step * (pillW + 6));
      candidates.push({ pl: primaryPlacement, absX: rightX, isStaggered: true });
      const leftX = Math.max(0, box.left - step * (pillW + 6));
      candidates.push({ pl: primaryPlacement, absX: leftX, isStaggered: true });
    }

    let picked = false;
    for (const c of candidates) {
      const absY = yFor(c.pl);
      if (!collides(c.absX, absY, pillW)) {
        chosenPlacement = c.pl;
        chosenAbsX = c.absX;
        staggered = c.isStaggered;
        picked = true;
        break;
      }
    }
    if (!picked) {
      // Fallback: place at primary vertical slot (strictly outside box!) staggered rightward
      chosenPlacement = primaryPlacement;
      chosenAbsX = Math.max(0, Math.min(box.left + placedPills.length * (pillW + 4), Math.max(0, canvasWidth - pillW)));
      staggered = true;
    }

    const finalAbsY = yFor(chosenPlacement);
    placedPills.push({
      x0: chosenAbsX,
      x1: chosenAbsX + pillW,
      y0: finalAbsY,
      y1: finalAbsY + PILL_HEIGHT,
    });

    results.set(idx, {
      overlay: ov,
      key: `${ov.findingId}-${idx}`,
      box,
      pillPlacement: chosenPlacement,
      pillRelLeft: Math.round((chosenAbsX - box.left) * 100) / 100,
      pillTop: chosenPlacement === "above" ? -(PILL_HEIGHT + PILL_GAP) : box.height + PILL_GAP,
      staggered,
    });
  }

  return indexed.map(({ idx }) => results.get(idx)!);
}

export function PdfEvidenceViewer({
  streamUrl,
  targetPage,
  overlays,
  onSelectFinding,
}: PdfEvidenceViewerProps) {
  const { t } = useI18n();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const scrollerRef = useRef<HTMLDivElement>(null);
  const pdfDocRef = useRef<PdfDocLike | null>(null);
  const renderTaskRef = useRef<{ cancel: () => void } | null>(null);
  const requestIdRef = useRef(0);
  const basePageWidthRef = useRef<number>(595);
  const lastContainerSizeRef = useRef<{ width: number; height: number }>({ width: 0, height: 0 });
  const revealedFromHiddenRef = useRef(false);
  const targetPageRef = useRef(targetPage);
  targetPageRef.current = targetPage;

  const [numPages, setNumPages] = useState(1);
  const [page, setPage] = useState(Math.max(1, targetPage));
  const [scale, setScale] = useState(1.05);
  const [canvasDims, setCanvasDims] = useState({ width: 595, height: 842 });
  const [loading, setLoading] = useState(true);
  const [renderTick, setRenderTick] = useState(0);
  const [viewportTick, setViewportTick] = useState(0);
  const [showOverlays, setShowOverlays] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadTick, setReloadTick] = useState(0);

  useEffect(() => {
    if (targetPage >= 1 && targetPage <= numPages) {
      setPage(targetPage);
    }
  }, [targetPage, numPages]);

  const loadDocument = useCallback(
    async (signal: AbortSignal, reqId: number) => {
      setLoading(true);
      setError(null);
      try {
        const bytes = await apiFetchBinary(streamUrl, { signal });
        if (signal.aborted || reqId !== requestIdRef.current) return;

        const pdfjs = await import("pdfjs-dist");
        if (signal.aborted || reqId !== requestIdRef.current) return;

        if (pdfjs.GlobalWorkerOptions) {
          pdfjs.GlobalWorkerOptions.workerSrc = "/pdf.worker.min.mjs";
        }
        const loadingTask = pdfjs.getDocument({ data: bytes });
        const doc = (await loadingTask.promise) as unknown as PdfDocLike;

        if (signal.aborted || reqId !== requestIdRef.current) {
          if (doc?.destroy) void doc.destroy();
          return;
        }

        if (pdfDocRef.current?.destroy) {
          void pdfDocRef.current.destroy();
        }
        pdfDocRef.current = doc;
        setNumPages(doc.numPages);
        setPage((prev) => Math.min(Math.max(1, targetPageRef.current || prev), doc.numPages));
        setLoading(false);
      } catch (err) {
        if (signal.aborted || reqId !== requestIdRef.current) return;
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err instanceof Error ? err.message : "Failed to load PDF");
        setLoading(false);
      }
    },
    [streamUrl]
  );

  useEffect(() => {
    const reqId = ++requestIdRef.current;
    const controller = new AbortController();
    void loadDocument(controller.signal, reqId);

    return () => {
      controller.abort();
      if (renderTaskRef.current) {
        try {
          renderTaskRef.current.cancel();
        } catch {
          // ignore
        }
        renderTaskRef.current = null;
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

        const baseVp = pg.getViewport({ scale: 1 });
        if (baseVp.width > 0) basePageWidthRef.current = baseVp.width;

        const cssViewport = pg.getViewport({ scale });
        const dpr = typeof window !== "undefined" ? Math.min(window.devicePixelRatio || 1, 2) : 1;
        const renderViewport = dpr > 1 ? pg.getViewport({ scale: scale * dpr }) : cssViewport;

        canvas.width = Math.max(1, Math.floor(renderViewport.width));
        canvas.height = Math.max(1, Math.floor(renderViewport.height));
        canvas.style.width = `${cssViewport.width}px`;
        canvas.style.height = `${cssViewport.height}px`;
        setCanvasDims({ width: cssViewport.width, height: cssViewport.height });

        const ctx = canvas.getContext("2d");
        if (!ctx) return;
        const task = pg.render({ canvasContext: ctx, viewport: renderViewport });
        renderTaskRef.current = task;
        await task.promise;
        if (!cancelled) {
          setRenderTick((n) => n + 1);
        }
      } catch (err) {
        if (cancelled) return;
        const name = err instanceof Error ? err.name : "";
        if (name === "RenderingCancelledException") return;
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [page, scale, loading, error]);

  const pageOverlays = useMemo(
    () => overlays.filter((o) => o.rect.page === page),
    [overlays, page]
  );

  const positionedOverlays = useMemo(
    () => layoutExternalPills(pageOverlays, canvasDims.width, canvasDims.height),
    [pageOverlays, canvasDims.width, canvasDims.height]
  );

  const activeFindingOnPage = useMemo(
    () => pageOverlays.find((o) => o.active)?.findingId || null,
    [pageOverlays]
  );

  // Re-measure & recenter when the viewer transitions from hidden (0px on mobile tab) to visible or resizes (P1-05)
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
      if (becameVisible) {
        revealedFromHiddenRef.current = true;
        setViewportTick((n) => n + 1);
      } else if (resizedMeaningfully) {
        setViewportTick((n) => n + 1);
      }
    });
    observer.observe(container);
    return () => observer.disconnect();
  }, []);

  // Auto-scroll ONLY the internal PDF scroll container so the outer app header never shifts out of view
  useEffect(() => {
    if (loading || error || !showOverlays || !activeFindingOnPage || !scrollerRef.current) return;
    const rafId = window.requestAnimationFrame(() => {
      const container = scrollerRef.current;
      if (!container || container.clientWidth <= 0 || container.clientHeight <= 0) return;
      const el = container.querySelector<HTMLElement>('[data-active="true"]');
      if (!el) return;
      const cRect = container.getBoundingClientRect();
      const eRect = el.getBoundingClientRect();
      if (cRect.width <= 0 || cRect.height <= 0) return;
      const targetTop = Math.max(
        0,
        container.scrollTop + (eRect.top - cRect.top) - Math.max(40, (cRect.height - eRect.height) / 2)
      );
      const targetLeft = Math.max(
        0,
        container.scrollLeft + (eRect.left - cRect.left) - Math.max(24, (cRect.width - eRect.width) / 2)
      );
      const reducedMotion =
        typeof window !== "undefined" &&
        window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
      const instant = revealedFromHiddenRef.current || reducedMotion;
      revealedFromHiddenRef.current = false;
      container.scrollTo?.({
        top: targetTop,
        left: targetLeft,
        behavior: instant ? "auto" : "smooth",
      });
    });
    return () => window.cancelAnimationFrame(rafId);
  }, [activeFindingOnPage, renderTick, viewportTick, loading, error, showOverlays]);

  const handleFitWidth = () => {
    const container = scrollerRef.current;
    const baseW = basePageWidthRef.current || 595;
    if (!container || container.clientWidth <= 0) {
      setScale(1.0);
      return;
    }
    const available = Math.max(240, container.clientWidth - 40);
    const nextScale = Math.max(0.55, Math.min(2.0, +(available / baseW).toFixed(2)));
    setScale(nextScale);
  };

  return (
    <div className="flex h-full flex-col bg-[var(--surface-warm)]" data-testid="pdf-evidence-viewer">
      {/* Compact PDF Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-xs">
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
              className="w-11 rounded border border-[var(--border-control)] bg-[var(--surface)] px-1 py-0.5 text-center font-mono-num text-xs text-[var(--fg)]"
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
            aria-pressed={showOverlays}
            aria-label={showOverlays ? t("Hide highlights", "隐藏高亮框") : t("Show highlights", "显示高亮框")}
            data-testid="pdf-toggle-overlays-btn"
            onClick={() => setShowOverlays((v) => !v)}
            className={`tdg-btn py-1 px-2 text-[11px] ${
              !showOverlays ? "bg-[var(--surface-warm)] text-[var(--fg-2)]" : ""
            }`}
          >
            {showOverlays ? (
              <Eye className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <EyeOff className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            <span className="hidden sm:inline">
              {showOverlays ? t("Highlights", "高亮") : t("Hidden", "已隐藏")}
            </span>
          </button>

          <button
            type="button"
            aria-label={t("Fit width", "适应宽度")}
            data-testid="pdf-fit-width-btn"
            onClick={handleFitWidth}
            className="tdg-btn py-1 px-2 text-[11px]"
          >
            <Maximize2 className="h-3 w-3" aria-hidden="true" />
            <span className="hidden sm:inline">{t("Fit Width", "适应宽度")}</span>
          </button>

          <button
            type="button"
            aria-label={t("Zoom out", "缩小")}
            onClick={() => setScale((s) => Math.max(0.55, +(s - 0.15).toFixed(2)))}
            className="tdg-btn p-1"
          >
            <ZoomOut className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
          <span className="font-mono-num w-10 text-center text-[var(--fg-2)]">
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

      {/* Canvas & External-Pill Vermilion Red-Box Overlay */}
      <div
        ref={scrollerRef}
        className="relative flex-1 overflow-auto p-5 flex justify-center items-start"
      >
        {error ? (
          <div
            data-testid="pdf-local-error"
            className="my-12 max-w-sm rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 text-center"
          >
            <AlertTriangle className="mx-auto mb-2 h-6 w-6 text-[var(--warn)]" aria-hidden="true" />
            <p className="text-sm font-semibold text-[var(--fg)]">
              {t("Document preview unavailable", "原文预览加载失败")}
            </p>
            <p className="mt-1 text-xs text-[var(--muted)]">
              {t(
                "Left-pane discrepancy review and correction requests remain fully available.",
                "左侧差异核对与勘误清单不受影响，可点击下方重试加载原件。"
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
            className="relative bg-white shadow-sm border border-[var(--border)] shrink-0"
            style={{ width: `${canvasDims.width}px`, height: `${canvasDims.height}px` }}
          >
            <canvas ref={canvasRef} className="block" />
            {loading && (
              <div className="absolute inset-0 flex items-center justify-center bg-white/80 text-xs text-[var(--muted)]">
                {t("Rendering PDF page...", "正在渲染原件 PDF...")}
              </div>
            )}
            {!loading &&
              showOverlays &&
              positionedOverlays.map(({ overlay: ov, key, box, pillPlacement, pillRelLeft, pillTop, staggered }) => (
                <button
                  key={key}
                  type="button"
                  data-testid={`pdf-evidence-box-${ov.ruleId}`}
                  data-active={ov.active ? "true" : "false"}
                  aria-label={
                    ov.label
                      ? `${ov.ruleId} · ${ov.label} (${t(`page ${ov.rect.page}`, `第 ${ov.rect.page} 页`)})`
                      : `${ov.ruleId} evidence box on page ${ov.rect.page}`
                  }
                  onClick={() => onSelectFinding?.(ov.findingId)}
                  className="tdg-evidence-box overflow-visible"
                  style={{
                    left: `${box.left}px`,
                    top: `${box.top}px`,
                    width: `${box.width}px`,
                    height: `${box.height}px`,
                    zIndex: ov.active ? 20 : 10,
                    border: ov.active
                      ? "2px solid var(--danger)"
                      : "1px dashed rgba(185, 28, 28, 0.55)",
                    backgroundColor: ov.active
                      ? "rgba(185, 28, 28, 0.08)"
                      : "rgba(185, 28, 28, 0.03)",
                    boxShadow: ov.active ? "0 0 0 2px rgba(185, 28, 28, 0.16)" : "none",
                  }}
                >
                  {/* External rule badge placed strictly OUTSIDE the bounding box so ZERO digits are covered */}
                  <span
                    data-testid={`pdf-pill-${ov.ruleId}`}
                    data-placement={pillPlacement}
                    style={{
                      top: `${pillTop}px`,
                      left: `${pillRelLeft}px`,
                      height: `${PILL_HEIGHT}px`,
                    }}
                    className={`absolute inline-flex items-center rounded-sm px-1.5 text-[11px] font-bold leading-none font-mono-num whitespace-nowrap pointer-events-none ${
                      ov.active
                        ? "bg-[var(--danger)] text-white shadow-sm"
                        : "bg-[var(--surface)] text-[var(--danger)] border border-[var(--danger)]/60"
                    }`}
                  >
                    {ov.ruleId}
                  </span>
                  {staggered && (
                    <span
                      aria-hidden="true"
                      style={{
                        top: pillPlacement === "above" ? "-3px" : `${box.height}px`,
                        left: `${Math.max(0, Math.min(box.width - 2, pillRelLeft + 8))}px`,
                      }}
                      className="absolute h-[3px] w-[1.5px] bg-[var(--danger)] pointer-events-none"
                    />
                  )}
                </button>
              ))}
          </div>
        )}
      </div>
    </div>
  );
}
