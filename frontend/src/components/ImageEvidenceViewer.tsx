"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Eye,
  EyeOff,
  Image as ImageIcon,
  RefreshCw,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { useI18n } from "@/lib/i18n";
import type { PdfOverlayBox } from "./PdfEvidenceViewer";

export interface ImageEvidenceViewerProps {
  streamUrl: string;
  filename?: string;
  overlays: PdfOverlayBox[];
  activeOverlayId?: string | null;
  onOverlayClick?: (findingId: string) => void;
  onSelectFinding?: (findingId: string) => void;
}

const ZOOM_LEVELS = [0.75, 1, 1.25, 1.5] as const;

function clamp01(val: number): number {
  if (!Number.isFinite(val)) return 0;
  return Math.max(0, Math.min(1, val));
}

export function ImageEvidenceViewer({
  streamUrl,
  filename,
  overlays,
  activeOverlayId,
  onOverlayClick,
  onSelectFinding,
}: ImageEvidenceViewerProps) {
  const { t } = useI18n();
  const scrollerRef = useRef<HTMLDivElement>(null);

  const [zoom, setZoom] = useState<number>(1);
  const [showOverlays, setShowOverlays] = useState<boolean>(true);
  const [loaded, setLoaded] = useState<boolean>(false);
  const [error, setError] = useState<boolean>(false);
  const [reloadTick, setReloadTick] = useState<number>(0);
  const [naturalWidth, setNaturalWidth] = useState<number | null>(null);

  useEffect(() => {
    setLoaded(false);
    setError(false);
    setNaturalWidth(null);
  }, [streamUrl, reloadTick]);

  const effectiveSrc = useMemo(() => {
    if (reloadTick === 0) return streamUrl;
    const sep = streamUrl.includes("?") ? "&" : "?";
    return `${streamUrl}${sep}_r=${reloadTick}`;
  }, [streamUrl, reloadTick]);

  const resolvedOverlays = useMemo(
    () =>
      overlays.map((ov, idx) => {
        const isActive =
          activeOverlayId !== undefined && activeOverlayId !== null
            ? ov.findingId === activeOverlayId
            : ov.active;
        const x0 = clamp01(ov.rect.x0);
        const y0 = clamp01(ov.rect.y0);
        const x1 = Math.max(x0, clamp01(ov.rect.x1));
        const y1 = Math.max(y0, clamp01(ov.rect.y1));
        const placement: "above" | "below" = y0 < 0.05 ? "below" : "above";
        const alignRight = x0 > 0.78;
        return {
          ov,
          key: `${ov.findingId}-${idx}`,
          isActive,
          leftPct: x0 * 100,
          topPct: y0 * 100,
          widthPct: Math.max((x1 - x0) * 100, 1.5),
          heightPct: Math.max((y1 - y0) * 100, 1.5),
          placement,
          alignRight,
        };
      }),
    [overlays, activeOverlayId]
  );

  const activeBoxKey = useMemo(
    () => resolvedOverlays.find((item) => item.isActive)?.key || null,
    [resolvedOverlays]
  );

  // Auto-scroll active red box into view inside the viewer without shifting outer page chrome
  useEffect(() => {
    if (!showOverlays || !activeBoxKey || !scrollerRef.current) return;
    const rafId = window.requestAnimationFrame(() => {
      const container = scrollerRef.current;
      if (!container) return;
      const el = container.querySelector<HTMLElement>('[data-active="true"]');
      if (!el) return;
      const reducedMotion =
        typeof window !== "undefined" &&
        window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
      el.scrollIntoView?.({
        block: "center",
        inline: "center",
        behavior: reducedMotion ? "auto" : "smooth",
      });
    });
    return () => window.cancelAnimationFrame(rafId);
  }, [activeBoxKey, showOverlays, zoom, loaded]);

  const zoomIdx = ZOOM_LEVELS.findIndex((z) => Math.abs(z - zoom) < 0.01);
  const handleZoomOut = () => {
    const nextIdx = zoomIdx > 0 ? zoomIdx - 1 : 0;
    setZoom(ZOOM_LEVELS[nextIdx]);
  };
  const handleZoomIn = () => {
    const nextIdx =
      zoomIdx >= 0 && zoomIdx < ZOOM_LEVELS.length - 1 ? zoomIdx + 1 : ZOOM_LEVELS.length - 1;
    setZoom(ZOOM_LEVELS[nextIdx]);
  };

  const baseWidth = naturalWidth && naturalWidth > 0 ? Math.min(naturalWidth, 680) : 640;
  const displayWidthPx = Math.round(baseWidth * zoom);

  return (
    <div
      className="flex h-full flex-col bg-[var(--surface-warm)]"
      data-testid="image-evidence-viewer"
    >
      {/* Compact Image Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-xs">
        <div className="flex items-center gap-1.5 min-w-0">
          <ImageIcon className="h-3.5 w-3.5 shrink-0 text-[var(--accent)]" aria-hidden="true" />
          <span
            className="truncate font-medium text-[var(--fg-2)] max-w-[200px]"
            title={filename || t("Photo / Scanned Document", "拍照 / 图片单据")}
          >
            {filename || t("Photo / Scanned Document", "拍照 / 图片单据")}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            aria-pressed={showOverlays}
            aria-label={
              showOverlays ? t("Hide highlights", "隐藏红框") : t("Show highlights", "显示红框")
            }
            data-testid="image-toggle-overlays-btn"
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
              {showOverlays ? t("Highlights", "红框") : t("Hidden", "已隐藏")}
            </span>
          </button>

          <div
            className="inline-flex items-center rounded border border-[var(--border-control)] bg-[var(--bg)] p-0.5"
            role="group"
            aria-label={t("Image zoom level", "图片缩放比例")}
          >
            {ZOOM_LEVELS.map((z) => {
              const pct = Math.round(z * 100);
              const active = Math.abs(zoom - z) < 0.01;
              return (
                <button
                  key={pct}
                  type="button"
                  aria-pressed={active}
                  data-testid={`image-zoom-${pct}`}
                  onClick={() => setZoom(z)}
                  className={`rounded px-1.5 py-0.5 font-mono-num text-[11px] font-semibold cursor-pointer border-0 transition-colors ${
                    active
                      ? "bg-[var(--accent)] text-white"
                      : "bg-transparent text-[var(--fg-2)] hover:text-[var(--fg)]"
                  }`}
                >
                  {pct}%
                </button>
              );
            })}
          </div>

          <button
            type="button"
            aria-label={t("Zoom out", "缩小")}
            disabled={zoom <= ZOOM_LEVELS[0]}
            onClick={handleZoomOut}
            className="tdg-btn p-1"
          >
            <ZoomOut className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
          <button
            type="button"
            aria-label={t("Zoom in", "放大")}
            disabled={zoom >= ZOOM_LEVELS[ZOOM_LEVELS.length - 1]}
            onClick={handleZoomIn}
            className="tdg-btn p-1"
          >
            <ZoomIn className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>
      </div>

      {/* Image Canvas & Normalized [0, 1] Percentage Vermilion Red-Box Overlays */}
      <div
        ref={scrollerRef}
        className="relative flex-1 overflow-auto p-5 flex justify-center items-start"
      >
        {error ? (
          <div
            data-testid="image-local-error"
            className="my-12 max-w-sm rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 text-center"
          >
            <AlertTriangle className="mx-auto mb-2 h-6 w-6 text-[var(--warn)]" aria-hidden="true" />
            <p className="text-sm font-semibold text-[var(--fg)]">
              {t("Image preview unavailable", "单据图片预览加载失败")}
            </p>
            <p className="mt-1 text-xs text-[var(--muted)]">
              {t(
                "Left-pane discrepancy review and correction requests remain fully available.",
                "左侧差异核对与勘误清单不受影响，可点击下方重试加载原图。"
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
            data-testid="image-evidence-stage"
            className="relative inline-block bg-white shadow-sm border border-[var(--border)] shrink-0"
            style={{ width: `${displayWidthPx}px` }}
          >
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              key={effectiveSrc}
              src={effectiveSrc}
              alt={filename || t("Original shipping document image", "原始单据图片")}
              onLoad={(e) => {
                const img = e.currentTarget;
                if (img.naturalWidth > 0) {
                  setNaturalWidth(img.naturalWidth);
                }
                setLoaded(true);
                setError(false);
              }}
              onError={() => {
                setError(true);
                setLoaded(false);
              }}
              className="block w-full h-auto select-none"
            />

            {!loaded && !error && (
              <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-white/75 text-xs text-[var(--muted)]">
                {t("Loading document image...", "正在加载单据原图...")}
              </div>
            )}

            {showOverlays &&
              resolvedOverlays.map(
                ({
                  ov,
                  key,
                  isActive,
                  leftPct,
                  topPct,
                  widthPct,
                  heightPct,
                  placement,
                  alignRight,
                }) => (
                  <button
                    key={key}
                    type="button"
                    data-testid={`image-evidence-box-${ov.ruleId}`}
                    data-active={isActive ? "true" : "false"}
                    aria-label={
                      ov.label
                        ? `${ov.ruleId} · ${ov.label}`
                        : `${ov.ruleId} evidence box`
                    }
                    onClick={() => {
                      onOverlayClick?.(ov.findingId);
                      onSelectFinding?.(ov.findingId);
                    }}
                    className="tdg-evidence-box overflow-visible"
                    style={{
                      left: `${leftPct.toFixed(4)}%`,
                      top: `${topPct.toFixed(4)}%`,
                      width: `${widthPct.toFixed(4)}%`,
                      height: `${heightPct.toFixed(4)}%`,
                      zIndex: isActive ? 20 : 10,
                      border: isActive
                        ? "2px solid var(--danger)"
                        : "1px dashed rgba(185, 28, 28, 0.55)",
                      backgroundColor: isActive
                        ? "rgba(185, 28, 28, 0.08)"
                        : "rgba(185, 28, 28, 0.03)",
                      boxShadow: isActive ? "0 0 0 2px rgba(185, 28, 28, 0.16)" : "none",
                    }}
                  >
                    {/* External rule pill strictly outside the box so ZERO digits are covered */}
                    <span
                      data-testid={`image-pill-${ov.ruleId}`}
                      data-placement={placement}
                      style={{
                        ...(placement === "above"
                          ? { bottom: "calc(100% + 2px)" }
                          : { top: "calc(100% + 2px)" }),
                        ...(alignRight ? { right: 0 } : { left: 0 }),
                        height: "18px",
                      }}
                      className={`absolute inline-flex items-center rounded-sm px-1.5 text-[11px] font-bold leading-none font-mono-num whitespace-nowrap pointer-events-none ${
                        isActive
                          ? "bg-[var(--danger)] text-white shadow-sm"
                          : "bg-[var(--surface)] text-[var(--danger)] border border-[var(--danger)]/60"
                      }`}
                    >
                      {ov.ruleId}
                    </span>
                  </button>
                )
              )}
          </div>
        )}
      </div>
    </div>
  );
}
