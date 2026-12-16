"use client";

import React, { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  FileText,
  Image as ImageIcon,
  Loader2,
  Play,
  ScanLine,
  ShieldCheck,
  Sparkles,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { apiFetch, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/authContext";
import { useI18n } from "@/lib/i18n";
import { parsePageRange } from "@/lib/validators";
import type { AuditDetailDTO, DocType, MasterPartyDTO, UploadedDocumentDTO } from "@/lib/types";

interface BlockedItem {
  localId: string;
  filename: string;
  errorCode: string;
  message: string;
}

const MAX_BYTES = 20 * 1024 * 1024;

function isImageFilename(filename: string): boolean {
  const low = filename.toLowerCase();
  return (
    low.endsWith(".jpg") ||
    low.endsWith(".jpeg") ||
    low.endsWith(".png") ||
    low.endsWith(".webp")
  );
}

function inferDocType(filename: string): DocType {
  const low = filename.toLowerCase();
  if (/(?:^|[\s._-])(lc|mt700|credit)(?:[\s._-]|$)/.test(low) || low.includes("mt700")) return "LC";
  if (/(?:^|[\s._-])(bl|b_l|lading|bol)(?:[\s._-]|$)/.test(low) || low.includes("lading")) return "BL";
  if (/(?:^|[\s._-])(po|purchase|order)(?:[\s._-]|$)/.test(low)) return "PO";
  if (/(?:^|[\s._-])(ci|inv|invoice)(?:[\s._-]|$)/.test(low) || low.includes("invoice")) return "CI";
  if (/(?:^|[\s._-])(pl|pack|packing)(?:[\s._-]|$)/.test(low) || low.includes("pack")) return "PL";
  if (low.endsWith(".xlsx") || low.endsWith(".xls")) return "PL";
  return "CI";
}

function NewAuditPageContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { user, quota, refreshQuota } = useAuth();
  const { t } = useI18n();

  const [auditId, setAuditId] = useState<string | null>(null);
  const [referenceNo, setReferenceNo] = useState("");
  const [tradeMode, setTradeMode] = useState<"TT" | "LC">("TT");
  const [lcTolerance, setLcTolerance] = useState("0");
  const [boundMasterId, setBoundMasterId] = useState("");
  const [masters, setMasters] = useState<MasterPartyDTO[]>([]);

  const [docs, setDocs] = useState<UploadedDocumentDTO[]>([]);
  const [blockedItems, setBlockedItems] = useState<BlockedItem[]>([]);
  const [rangeDrafts, setRangeDrafts] = useState<Record<string, string>>({});
  const [rangeErrors, setRangeErrors] = useState<Record<string, string>>({});
  const [inFlightFiles, setInFlightFiles] = useState<string[]>([]);
  const [loadingSample, setLoadingSample] = useState<string | null>(null);
  const [pendingOps, setPendingOps] = useState<number>(0);
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [leaveConfirmOpen, setLeaveConfirmOpen] = useState(false);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const runLockRef = useRef(false);
  const auditIdRef = useRef<string | null>(null);
  const auditCreatePromiseRef = useRef<Promise<string> | null>(null);
  const autoSampleTriggeredRef = useRef(false);

  const sampleParam = searchParams?.get("sample");

  useEffect(() => {
    apiFetch<{ items: MasterPartyDTO[] }>("/api/v1/masters/parties?party_role=CONSIGNEE")
      .then((res) => setMasters(res.items || []))
      .catch(() => setMasters([]));
  }, []);

  const handleLoadSample = useCallback(
    async (sampleId: "case_02_trap" | "case_05_scanned_bl", autoAuthorizeL2?: boolean) => {
      setLoadingSample(sampleId);
      setPendingOps((n) => n + 1);
      setRunError(null);
      try {
        const body: Record<string, unknown> = { sample_id: sampleId };
        if (autoAuthorizeL2 !== undefined) {
          body.auto_authorize_l2 = autoAuthorizeL2;
        }
        const res = await apiFetch<AuditDetailDTO>("/api/v1/audits/load-sample", {
          method: "POST",
          body: JSON.stringify(body),
        });
        auditIdRef.current = res.id;
        setAuditId(res.id);
        setReferenceNo(res.reference_no || "");
        setDocs(res.documents || []);
        setBlockedItems([]);
        setRangeDrafts({});
        setRangeErrors({});
        if ((res.documents || []).some((d) => d.doc_type === "LC")) {
          setTradeMode("LC");
        } else if (res.trade_mode === "LC" || res.trade_mode === "TT") {
          setTradeMode(res.trade_mode);
        }
      } catch (err) {
        setRunError(
          err instanceof ApiError
            ? err.message
            : t(
                "Could not load sample shipment. Please try again.",
                "载入示例单据失败，请稍后重试。"
              )
        );
      } finally {
        setLoadingSample(null);
        setPendingOps((n) => Math.max(0, n - 1));
      }
    },
    [t]
  );

  // Auto-load sample when navigated with ?sample=1 or ?sample=case_02_trap (guarded against duplicates)
  useEffect(() => {
    if (autoSampleTriggeredRef.current) return;
    if (!sampleParam) return;
    if (docs.length > 0 || auditIdRef.current) return;
    const norm = sampleParam.trim().toLowerCase();
    if (norm === "1" || norm === "case_02_trap") {
      autoSampleTriggeredRef.current = true;
      void handleLoadSample("case_02_trap");
    } else if (norm === "case_05_scanned_bl") {
      autoSampleTriggeredRef.current = true;
      void handleLoadSample("case_05_scanned_bl", false);
    }
  }, [sampleParam, docs.length, handleLoadSample]);

  const ensureAuditCreated = async (): Promise<string> => {
    if (auditIdRef.current) return auditIdRef.current;
    if (auditCreatePromiseRef.current) return auditCreatePromiseRef.current;
    auditCreatePromiseRef.current = apiFetch<AuditDetailDTO>("/api/v1/audits", {
      method: "POST",
      body: JSON.stringify({
        reference_no: referenceNo.trim(),
        trade_mode: tradeMode,
        lc_tolerance_pct: tradeMode === "LC" ? lcTolerance : "0",
        bound_master_party_id: boundMasterId || null,
      }),
    })
      .then((created) => {
        auditIdRef.current = created.id;
        setAuditId(created.id);
        return created.id;
      })
      .finally(() => {
        auditCreatePromiseRef.current = null;
      });
    return auditCreatePromiseRef.current;
  };

  const handleFilesSelected = async (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    const files = Array.from(fileList);
    setPendingOps((n) => n + 1);
    setRunError(null);
    try {
      for (const file of files) {
        // Client pre-check 20MB hard limit (zero network wasted, zero quota!)
        if (file.size > MAX_BYTES) {
          setBlockedItems((prev) => [
            ...prev,
            {
              localId: `${Date.now()}-${file.name}`,
              filename: file.name,
              errorCode: "FILE_TOO_LARGE",
              message: t(
                "Single file exceeds 20MB limit. Zero quota deducted.",
                "单文件超过 20MB 上限，本次拦截不扣除票次额度。"
              ),
            },
          ]);
          continue;
        }

        setInFlightFiles((prev) => [...prev, file.name]);
        try {
          const aid = await ensureAuditCreated();
          const inferred = inferDocType(file.name);
          const fd = new FormData();
          fd.append("file", file);
          fd.append("doc_type", inferred);

          const dto = await apiFetch<UploadedDocumentDTO>(`/api/v1/audits/${aid}/documents`, {
            method: "POST",
            body: fd,
          });
          setDocs((prev) => [...prev, dto]);
          if (dto.doc_type === "LC") {
            setTradeMode("LC");
          }
        } catch (err) {
          if (err instanceof ApiError) {
            const det = (typeof err.detail === "object" && err.detail !== null
              ? err.detail
              : {}) as Record<string, string>;
            const code = det.gate_error_code || det.code || "GATE_BLOCKED";
            setBlockedItems((prev) => [
              ...prev,
              {
                localId: `${Date.now()}-${file.name}`,
                filename: file.name,
                errorCode: code,
                message:
                  code === "ENCRYPTED_PDF"
                    ? t(
                        "Encrypted PDF detected. Please remove password and re-upload (0 quota deducted).",
                        "检测到加密 PDF，请移除密码后重传（本次拦截不扣除票次额度）。"
                      )
                    : code === "CORRUPT_PDF"
                      ? t(
                          "Corrupt or truncated PDF. Please re-export from source ERP (0 quota deducted).",
                          "文件已损坏或截断，请重新导出后上传（本次拦截不扣除票次额度）。"
                        )
                      : code.startsWith("ZIP_BOMB")
                        ? t(
                            "File failed safety inspection (0 quota deducted).",
                            "文件未通过安全校验（本次拦截不扣除票次额度）。"
                          )
                        : code === "UNCACHED_FORMULA"
                          ? t(
                              "Uncached Excel formulas detected. Open and save the workbook in Excel first (0 quota deducted).",
                              "Excel 含未缓存公式，请用 Excel 打开保存一次后再上传（本次拦截不扣除票次额度）。"
                            )
                          : err.message,
              },
            ]);
          } else {
            setRunError(
              t(
                `Upload failed for "${file.name}". Check your connection and try again.`,
                `「${file.name}」上传失败，请检查网络连接后重试。`
              )
            );
          }
        } finally {
          setInFlightFiles((prev) => {
            const idx = prev.indexOf(file.name);
            if (idx < 0) return prev;
            return [...prev.slice(0, idx), ...prev.slice(idx + 1)];
          });
        }
      }
    } finally {
      setPendingOps((n) => Math.max(0, n - 1));
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const handlePatchDoc = async (docId: string, patch: Record<string, unknown>) => {
    if (!auditId) return;
    setPendingOps((n) => n + 1);
    setRunError(null);
    try {
      const updated = await apiFetch<UploadedDocumentDTO>(
        `/api/v1/audits/${auditId}/documents/${docId}`,
        {
          method: "PATCH",
          body: JSON.stringify(patch),
        }
      );
      setDocs((prev) => prev.map((d) => (d.id === docId ? updated : d)));
      if (updated.doc_type === "LC") setTradeMode("LC");
      setRangeErrors((prev) => {
        const copy = { ...prev };
        delete copy[docId];
        return copy;
      });
    } catch (err) {
      if (err instanceof ApiError) {
        const det = (typeof err.detail === "object" && err.detail !== null
          ? err.detail
          : {}) as Record<string, string>;
        if (det.code === "INVALID_PAGE_RANGE") {
          setRangeErrors((prev) => ({
            ...prev,
            [docId]: det.message || t("Invalid page range", "页码区间格式有误"),
          }));
        } else {
          setRunError(det.message || err.message);
        }
      } else {
        setRunError(t("Failed to save document setting. Please retry.", "保存单据设置失败，请重试。"));
      }
    } finally {
      setPendingOps((n) => Math.max(0, n - 1));
    }
  };

  const handleDeleteDoc = async (docId: string) => {
    if (!auditId) return;
    setPendingOps((n) => n + 1);
    setRunError(null);
    try {
      await apiFetch(`/api/v1/audits/${auditId}/documents/${docId}`, { method: "DELETE" });
      setDocs((prev) => prev.filter((d) => d.id !== docId));
      setRangeErrors((prev) => {
        const copy = { ...prev };
        delete copy[docId];
        return copy;
      });
    } catch (err) {
      setRunError(
        err instanceof ApiError
          ? err.message
          : t("Could not remove document. Please try again.", "移除文件失败，请重试。")
      );
    } finally {
      setPendingOps((n) => Math.max(0, n - 1));
    }
  };

  const effectiveTotalPages = useMemo(() => {
    return docs.reduce((sum, d) => {
      if (d.parse_tier === "SKIPPED") return sum;
      if (d.page_range && d.page_count > 0) {
        const parsed = parsePageRange(d.page_range, d.page_count);
        return sum + (parsed.valid ? parsed.pages.length : d.page_count);
      }
      return sum + Math.max(d.page_count, 1);
    }, 0);
  }, [docs]);

  const pendingScannedCount = docs.filter(
    (d) => d.gate_status === "SCANNED_PENDING" && d.parse_tier === "PENDING"
  ).length;
  const activeCount = docs.filter((d) => d.parse_tier !== "SKIPPED").length;

  const blockReason = useMemo(() => {
    if (pendingOps > 0 || inFlightFiles.length > 0) {
      return t(
        "Waiting for file uploads and settings to finish saving...",
        "正在上传文件或保存单据设置，请稍候..."
      );
    }
    if (blockedItems.length > 0) {
      return t("Remove or replace blocked files before checking", "请先移除或替换未通过校验的文件");
    }
    if (pendingScannedCount > 0) {
      return t(
        `${pendingScannedCount} scanned / photo document needs a choice (authorize OCR or skip)`,
        `尚有 ${pendingScannedCount} 份扫描件或拍照单据未选择处理方式`
      );
    }
    if (Object.keys(rangeErrors).length > 0) {
      return t("Fix invalid page ranges first", "请先修正无效的页码区间");
    }
    if (activeCount === 0) {
      return t("Add at least 1 readable document", "请至少上传 1 份可读取的单据");
    }
    if (docs.length > 4) {
      return t("Maximum 4 documents per shipment", "单票最多上传 4 份单据");
    }
    if (effectiveTotalPages > 30) {
      return t(
        `Selected pages (${effectiveTotalPages}) exceed the 30-page limit`,
        `总页数（${effectiveTotalPages} 页）超出 30 页上限，请通过页码区间剔除附页`
      );
    }
    return null;
  }, [
    pendingOps,
    inFlightFiles.length,
    blockedItems.length,
    pendingScannedCount,
    rangeErrors,
    activeCount,
    docs.length,
    effectiveTotalPages,
    t,
  ]);

  const handleRunAudit = async () => {
    if (!auditId || blockReason || pendingOps > 0 || running || runLockRef.current) return;
    runLockRef.current = true;
    setRunning(true);
    setRunError(null);
    try {
      await apiFetch<AuditDetailDTO>(`/api/v1/audits/${auditId}/run`, {
        method: "POST",
        body: JSON.stringify({
          idempotency_key: `run-${auditId}`,
          reference_no: referenceNo.trim() || undefined,
          trade_mode: tradeMode,
          lc_tolerance_pct: tradeMode === "LC" ? lcTolerance : "0",
          bound_master_party_id: boundMasterId || null,
        }),
      });
      void refreshQuota();
      router.push(`/audits/${auditId}`);
    } catch (err) {
      setRunError(
        err instanceof ApiError
          ? err.message
          : t("Check could not start (0 quota used). Please retry.", "启动核对失败（未扣除额度），请重试。")
      );
      runLockRef.current = false;
      setRunning(false);
    }
  };

  const docTypesPresent = new Set(
    docs.filter((d) => d.parse_tier !== "SKIPPED").map((d) => d.doc_type)
  );
  // Sync with actual workspace policy (never hardcoded 7 days!)
  const retentionDays = quota?.retention_days ?? user?.workspace.retention_days ?? 7;

  return (
    <AppShell>
      <div className="mx-auto w-full max-w-[1120px] p-4 sm:p-6 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => (docs.length > 0 ? setLeaveConfirmOpen(true) : router.push("/audits"))}
              className="tdg-btn py-1.5 px-2.5 text-xs"
            >
              <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t("Back to Audits", "返回审单列表")}</span>
            </button>
            <h1 className="text-xl font-bold text-[var(--fg)]">
              {t("Check a New Shipment", "新建单据核对")}
            </h1>
          </div>

          {/* Document Completeness Indicators */}
          <div className="flex flex-wrap items-center gap-1.5 text-xs font-mono-num">
            {(
              [
                ["CI", t("Invoice", "发票")],
                ["PL", t("Packing list", "箱单")],
                ["BL", t("Draft B/L", "提单草稿")],
                ["PO", t("PO", "订单")],
                ["LC", t("L/C", "信用证")],
              ] as const
            ).map(([dt, label]) => (
              <span
                key={dt}
                className={`rounded-full px-2.5 py-0.5 font-semibold border ${
                  docTypesPresent.has(dt)
                    ? "tdg-badge-success"
                    : "border-[var(--border)] bg-[var(--surface)] text-[var(--muted)]"
                }`}
              >
                {docTypesPresent.has(dt) ? `✓ ${label}` : label}
              </span>
            ))}
          </div>
        </div>

        <div className="grid gap-6 lg:grid-cols-12">
          {/* Step 1 (7 cols): Add documents */}
          <div className="lg:col-span-7 space-y-4">
            <h2 className="text-sm font-bold text-[var(--fg)]">
              {t("1. Add documents", "1. 上传本票单据")}
            </h2>

            {/* Quick-Start Sample Bar — Full when empty, compact single-line after files staged */}
            {docs.length === 0 ? (
              <div
                data-testid="quick-sample-bar"
                className="rounded-lg border border-[var(--border)] bg-[var(--surface-warm)]/80 p-4 space-y-3"
              >
                <div className="flex items-start gap-2 text-xs text-[var(--fg)]">
                  <Sparkles className="h-4 w-4 text-[var(--accent)] shrink-0 mt-0.5" aria-hidden="true" />
                  <p className="m-0 leading-relaxed font-medium">
                    {t(
                      "No shipping files on hand? Load a real sample shipment with built-in errors to experience check → red-box evidence → fix → draft PDF → instant delete in 10 seconds.",
                      "手头暂时没有外贸单据？一键载入真实含错单据包，10 秒走完「审单 → 红框定位 → 纠偏 → 导出草稿 PDF → 秒删」全流程"
                    )}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    data-testid="load-sample-trap-btn"
                    disabled={Boolean(loadingSample) || pendingOps > 0 || running}
                    onClick={() => void handleLoadSample("case_02_trap")}
                    className="tdg-btn tdg-btn-primary py-1.5 px-3 text-xs"
                  >
                    {loadingSample === "case_02_trap" ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" aria-hidden="true" />
                    ) : (
                      <Sparkles className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    )}
                    <span>
                      {t("Load 3-file sample shipment", "一键载入示例单据包（3 份含错真文件）")}
                    </span>
                  </button>
                  <button
                    type="button"
                    data-testid="load-sample-scanned-btn"
                    disabled={Boolean(loadingSample) || pendingOps > 0 || running}
                    onClick={() => void handleLoadSample("case_05_scanned_bl", false)}
                    className="tdg-btn py-1.5 px-3 text-xs"
                  >
                    {loadingSample === "case_05_scanned_bl" ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" aria-hidden="true" />
                    ) : (
                      <ScanLine className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    )}
                    <span>{t("Try scanned B/L OCR sample", "试用扫描件提单 OCR 示例")}</span>
                  </button>
                  <a
                    href="/api/v1/demo/samples/bundle.zip"
                    download="TradeDocGuard-Sample-Shipment.zip"
                    data-testid="download-sample-zip-link"
                    className="inline-flex items-center gap-1 text-xs font-semibold text-[var(--accent)] hover:underline no-underline px-1.5 py-1"
                  >
                    <Download className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    <span>{t("Download sample files (.zip)", "下载示例文件包 (.zip)")}</span>
                  </a>
                </div>
              </div>
            ) : (
              <div
                data-testid="quick-sample-bar"
                className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[var(--border-soft)] bg-[var(--surface-warm)]/60 px-3 py-2 text-xs text-[var(--fg-2)]"
              >
                <span className="inline-flex items-center gap-1.5">
                  <Sparkles className="h-3.5 w-3.5 text-[var(--accent)] shrink-0" aria-hidden="true" />
                  <span>
                    {t(
                      "Files staged — click Check documents on the right, or download sample originals anytime.",
                      "单据已就绪，点击右侧「开始核对单据」即可进入红框对照工作台。"
                    )}
                  </span>
                </span>
                <a
                  href="/api/v1/demo/samples/bundle.zip"
                  download="TradeDocGuard-Sample-Shipment.zip"
                  data-testid="download-sample-zip-link"
                  className="inline-flex items-center gap-1 font-semibold text-[var(--accent)] hover:underline no-underline shrink-0"
                >
                  <Download className="h-3 w-3 shrink-0" aria-hidden="true" />
                  <span>{t("Download sample files (.zip)", "下载示例文件包 (.zip)")}</span>
                </a>
              </div>
            )}

            <div
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault();
                void handleFilesSelected(e.dataTransfer.files);
              }}
              className="rounded-lg border-2 border-dashed border-[var(--border)] bg-[var(--surface)] p-6 text-center space-y-3"
            >
              <UploadCloud className="mx-auto h-8 w-8 text-[var(--accent)]" aria-hidden="true" />
              <div>
                <p className="text-sm font-semibold text-[var(--fg)]">
                  {t(
                    "Drop Invoice, Packing List, Draft Bill of Lading, PO, or L/C files here",
                    "拖入商业发票、装箱单、提单草稿、采购订单（PO）或信用证文件"
                  )}
                </p>
                <p className="mt-1 text-xs text-[var(--muted)]">
                  {t(
                    "Supports electronic PDF, Excel (.xlsx/.xls), scanned PDF, and mobile photos (JPG / PNG / WebP) · Up to 4 files · ≤20MB each · Rejected files use 0 quota",
                    "支持电子 PDF、Excel、纯图扫描件 PDF 及手机拍照单据（JPG / PNG / WebP）· 单票最多 4 份 · 单文件 ≤20MB · 拦截文件不扣额度"
                  )}
                </p>
              </div>
              <input
                ref={fileInputRef}
                type="file"
                multiple
                accept=".pdf,.xlsx,.xls,.jpg,.jpeg,.png,.webp"
                data-testid="audit-file-input"
                onChange={(e) => void handleFilesSelected(e.target.files)}
                className="sr-only"
                id="audit-upload-input"
              />
              <label htmlFor="audit-upload-input" className="tdg-btn tdg-btn-primary inline-flex cursor-pointer">
                {inFlightFiles.length > 0
                  ? t("Uploading files...", "上传校验中...")
                  : t("Select Files to Upload", "选择文件上传")}
              </label>
            </div>

            {/* Per-file in-flight indicators */}
            {inFlightFiles.length > 0 && (
              <div className="space-y-1.5">
                {inFlightFiles.map((fname, idx) => (
                  <div
                    key={`${fname}-${idx}`}
                    className="flex items-center gap-2 rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-xs text-[var(--fg-2)]"
                  >
                    <Loader2 className="h-3.5 w-3.5 animate-spin text-[var(--accent)] shrink-0" aria-hidden="true" />
                    <span className="truncate">{fname}</span>
                    <span className="ml-auto text-[11px] text-[var(--muted)]">
                      {t("Checking file...", "正在校验...")}
                    </span>
                  </div>
                ))}
              </div>
            )}

            {/* Blocked Files (Zero Quota Deducted) */}
            {blockedItems.map((b) => (
              <div
                key={b.localId}
                data-testid={`blocked-card-${b.errorCode}`}
                className="rounded-md border border-[var(--danger)] bg-red-50/70 p-3.5 text-xs flex items-start justify-between gap-3"
              >
                <div className="space-y-1">
                  <div className="flex items-center gap-1.5 font-bold text-[var(--danger)]">
                    <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>{b.filename}</span>
                    <span className="font-mono-num">({b.errorCode})</span>
                  </div>
                  <p className="text-[var(--fg-2)]">{b.message}</p>
                </div>
                <button
                  type="button"
                  onClick={() => setBlockedItems((prev) => prev.filter((x) => x.localId !== b.localId))}
                  className="tdg-btn py-1 px-2 text-[11px]"
                >
                  {t("Remove", "移除")}
                </button>
              </div>
            ))}

            {/* Accepted / Pending Scanned Document Cards */}
            <div className="space-y-3">
              {docs.map((doc) => {
                const isXl =
                  doc.original_filename.toLowerCase().endsWith(".xlsx") ||
                  doc.original_filename.toLowerCase().endsWith(".xls");
                const isImg = isImageFilename(doc.original_filename);
                const isScannedPending =
                  doc.gate_status === "SCANNED_PENDING" && doc.parse_tier === "PENDING";
                const remainingL2Pages = quota
                  ? Math.max(0, quota.l2_pages_limit - quota.l2_pages_used)
                  : 0;
                const canAuthorizeL2 = Boolean(
                  quota?.l2_available && remainingL2Pages >= Math.max(doc.page_count, 1)
                );
                const pageRangeVal =
                  rangeDrafts[doc.id] !== undefined
                    ? rangeDrafts[doc.id]
                    : doc.page_range || `1-${doc.page_count}`;
                return (
                  <div
                    key={doc.id}
                    data-testid={`uploaded-doc-${doc.doc_type}`}
                    className="rounded-md border border-[var(--border)] bg-[var(--surface)] p-3.5 space-y-2.5 text-xs"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex items-center gap-2 min-w-0">
                        {isXl ? (
                          <FileSpreadsheet className="h-4 w-4 text-[var(--success)] shrink-0" aria-hidden="true" />
                        ) : isImg ? (
                          <ImageIcon className="h-4 w-4 text-[var(--accent)] shrink-0" aria-hidden="true" />
                        ) : (
                          <FileText className="h-4 w-4 text-[var(--accent)] shrink-0" aria-hidden="true" />
                        )}
                        <span className="font-semibold text-[var(--fg)] truncate">
                          {doc.original_filename}
                        </span>
                        <span className="font-mono-num text-[var(--muted)]">{doc.page_count}p</span>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        {doc.parse_tier === "SKIPPED" ? (
                          <span className="rounded-full px-2 py-0.5 font-semibold tdg-badge-muted">
                            {t("Skipped", "已跳过")}
                          </span>
                        ) : isScannedPending ? (
                          <span className="rounded-full px-2 py-0.5 font-semibold tdg-badge-warn">
                            {isImg
                              ? t("Photo · Choice Required", "拍照件 · 需选择")
                              : t("Scanned · Choice Required", "扫描件 · 需选择")}
                          </span>
                        ) : doc.parse_tier === "L2" ? (
                          <span
                            data-testid={`doc-l2-badge-${doc.doc_type}`}
                            className="inline-flex items-center gap-1 rounded-full border border-[var(--accent)] bg-[var(--surface-warm)] px-2 py-0.5 font-semibold text-[var(--accent)]"
                          >
                            <ScanLine className="h-3 w-3" aria-hidden="true" />
                            <span>{t("L2 OCR Ready", "已授权视觉 OCR")}</span>
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-semibold tdg-badge-success">
                            <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                            <span>{t("Ready", "已就绪")}</span>
                          </span>
                        )}
                        <button
                          type="button"
                          aria-label={t("Remove file", "移除文件")}
                          onClick={() => void handleDeleteDoc(doc.id)}
                          className="text-[var(--muted)] hover:text-[var(--danger)] p-1"
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                        </button>
                      </div>
                    </div>

                    {/* Doc Type, Sheet Selector, Page Range Slicing */}
                    <div className="grid gap-2.5 sm:grid-cols-2">
                      <div>
                        <label
                          htmlFor={`dt-${doc.id}`}
                          className="mb-0.5 block text-[11px] font-semibold text-[var(--muted)]"
                        >
                          {t("Document Type", "单据类型")}
                        </label>
                        <select
                          id={`dt-${doc.id}`}
                          value={doc.doc_type}
                          onChange={(e) => void handlePatchDoc(doc.id, { doc_type: e.target.value })}
                          className="tdg-input py-1 text-xs"
                        >
                          <option value="CI">{t("Commercial Invoice (CI)", "商业发票（CI）")}</option>
                          <option value="PL">{t("Packing List (PL)", "装箱单（PL）")}</option>
                          <option value="BL">{t("Draft Bill of Lading (Read-Only)", "提单草稿（只读）")}</option>
                          <option value="PO">{t("Purchase Order (PO)", "采购订单（PO）")}</option>
                          <option value="LC">{t("Letter of Credit (L/C)", "信用证（L/C）")}</option>
                        </select>
                      </div>

                      {isXl && doc.sheet_names.length > 0 && (
                        <div>
                          <label
                            htmlFor={`sh-${doc.id}`}
                            className="mb-0.5 block text-[11px] font-semibold text-[var(--muted)]"
                          >
                            {t("Worksheet", "选择工作表")}
                          </label>
                          <select
                            id={`sh-${doc.id}`}
                            value={doc.sheet_selector || doc.sheet_names[0]}
                            onChange={(e) =>
                              void handlePatchDoc(doc.id, { sheet_selector: e.target.value })
                            }
                            className="tdg-input py-1 text-xs"
                          >
                            {doc.sheet_names.map((sn) => (
                              <option key={sn} value={sn}>
                                {sn}
                              </option>
                            ))}
                          </select>
                        </div>
                      )}

                      {!isXl && doc.page_count > 1 && (
                        <div>
                          <label
                            htmlFor={`pr-${doc.id}`}
                            className="mb-0.5 block text-[11px] font-semibold text-[var(--muted)]"
                          >
                            {t("Pages to check (e.g. 1-2)", "核对页码范围（如 1-2）")}
                          </label>
                          <input
                            id={`pr-${doc.id}`}
                            type="text"
                            value={pageRangeVal}
                            onChange={(e) => {
                              const val = e.target.value;
                              setRangeDrafts((prev) => ({ ...prev, [doc.id]: val }));
                              const chk = parsePageRange(val, doc.page_count);
                              if (!chk.valid) {
                                setRangeErrors((prev) => ({
                                  ...prev,
                                  [doc.id]: chk.error || t("Invalid page range", "页码区间格式有误"),
                                }));
                              } else {
                                setRangeErrors((prev) => {
                                  const copy = { ...prev };
                                  delete copy[doc.id];
                                  return copy;
                                });
                              }
                            }}
                            onBlur={(e) => {
                              const val = e.target.value.trim();
                              const chk = parsePageRange(val, doc.page_count);
                              if (!chk.valid) {
                                setRangeErrors((prev) => ({
                                  ...prev,
                                  [doc.id]: chk.error || t("Invalid page range", "页码区间格式有误"),
                                }));
                              } else {
                                void handlePatchDoc(doc.id, { page_range: val });
                              }
                            }}
                            aria-invalid={rangeErrors[doc.id] ? "true" : "false"}
                            className="tdg-input py-1 text-xs font-mono-num"
                          />
                          {rangeErrors[doc.id] && (
                            <p role="alert" className="mt-0.5 text-[11px] text-[var(--danger)]">
                              {rangeErrors[doc.id]}
                            </p>
                          )}
                        </div>
                      )}
                    </div>

                    {/* Scanned PDF / Photo Document Explicit Opt-in vs Skip Choice (C-UI-11) */}
                    {isScannedPending && (
                      <div
                        data-testid={`scanned-choice-card-${doc.doc_type}`}
                        className="rounded border border-[var(--warn)] bg-amber-50 p-2.5 space-y-2"
                      >
                        <div className="flex items-center gap-1.5 font-semibold text-[var(--warn)]">
                          <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                          <span>
                            {isImg
                              ? t(
                                  "Phone photo / image document detected. Authorize Vision OCR to extract fields with red-box evidence, or skip:",
                                  "检测到手机拍照/图片单据，可授权视觉 OCR 识别并红框定位，或先跳过："
                                )
                              : t(
                                  "Scanned PDF detected (no electronic text layer). Authorize Vision OCR to read it, or skip:",
                                  "该文件为纯图扫描件 PDF（无电子文本层），可授权视觉 OCR 识别或先跳过："
                                )}
                          </span>
                        </div>
                        <div className="flex flex-wrap gap-2">
                          <button
                            type="button"
                            onClick={() => void handlePatchDoc(doc.id, { parse_tier: "SKIPPED" })}
                            className="tdg-btn py-1 px-2.5 text-xs"
                          >
                            {t("Skip & check electronic docs", "跳过此件，先核对电子单据")}
                          </button>
                          <button
                            type="button"
                            data-testid={`authorize-ocr-btn-${doc.doc_type}`}
                            disabled={!canAuthorizeL2}
                            onClick={() => void handlePatchDoc(doc.id, { l2_authorized: true })}
                            className="tdg-btn tdg-btn-primary py-1 px-2.5 text-xs"
                          >
                            {quota?.l2_available
                              ? canAuthorizeL2
                                ? t(
                                    `Authorize Vision OCR (${doc.page_count}p · ${remainingL2Pages}p left)`,
                                    `授权视觉 OCR 识别（耗 ${doc.page_count} 页 · 剩余 ${remainingL2Pages} 页）`
                                  )
                                : t(
                                    `OCR page quota insufficient (${remainingL2Pages}p left)`,
                                    `视觉 OCR 剩余页数不足（剩余 ${remainingL2Pages} 页）`
                                  )
                              : t("Scanned OCR coming soon", "扫描件 OCR 即将上线")}
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>

            {/* Always-Visible Retention Policy synced to actual workspace.retention_days (C-UI-12) */}
            <div
              data-testid="retention-promise-bar"
              className="flex items-center gap-2 rounded-md border border-[var(--border)] bg-[var(--surface-warm)] px-3.5 py-2.5 text-xs text-[var(--fg-2)]"
            >
              <ShieldCheck className="h-4 w-4 shrink-0 text-[var(--accent)]" aria-hidden="true" />
              <span>
                {t(
                  `Retention policy: Original files are scheduled for deletion after ${
                    retentionDays === 1 ? "24 hours" : `${retentionDays} days`
                  } (changeable in Settings), or you can delete them immediately after review.`,
                  `隐私保留策略：上传原件将在 ${
                    retentionDays === 1 ? "24 小时" : `${retentionDays} 天`
                  } 后按工作区策略自动删除（可在设置页调整），审单完成后也可随时手动秒删。`
                )}
              </span>
            </div>
          </div>

          {/* Step 2 (5 cols): Confirm settings & Check documents */}
          <div className="lg:col-span-5 space-y-4">
            <h2 className="text-sm font-bold text-[var(--fg)]">
              {t("2. Confirm settings", "2. 确认核对设置")}
            </h2>

            <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 space-y-4">
              <div>
                <label htmlFor="ref-no" className="mb-1 block text-xs font-semibold text-[var(--fg-2)]">
                  {t("Shipment / Invoice Ref (Optional)", "发票号 / 票号（可选，留空自动识别）")}
                </label>
                <input
                  id="ref-no"
                  type="text"
                  value={referenceNo}
                  onChange={(e) => setReferenceNo(e.target.value)}
                  placeholder="INV-2026-002"
                  className="tdg-input text-xs font-mono-num"
                />
              </div>

              <div>
                <span className="mb-1 block text-xs font-semibold text-[var(--fg-2)]">
                  {t("Payment method", "结算方式")}
                </span>
                <div className="grid grid-cols-2 gap-2">
                  {(["TT", "LC"] as const).map((m) => (
                    <button
                      key={m}
                      type="button"
                      onClick={() => setTradeMode(m)}
                      className={`rounded-md border px-3 py-2 text-xs font-semibold ${
                        tradeMode === m
                          ? "border-[var(--accent)] bg-[var(--accent)] text-white"
                          : "border-[var(--border)] bg-[var(--bg)] text-[var(--fg-2)]"
                      }`}
                    >
                      {m === "TT" ? t("T/T Wire Transfer", "T/T 电汇") : t("L/C Letter of Credit", "L/C 信用证")}
                    </button>
                  ))}
                </div>
              </div>

              {tradeMode === "LC" && (
                <div>
                  <label htmlFor="lc-tol" className="mb-1 block text-xs font-semibold text-[var(--fg-2)]">
                    {t("L/C Amount Tolerance", "信用证金额溢短装容差")}
                  </label>
                  <select
                    id="lc-tol"
                    value={lcTolerance}
                    onChange={(e) => setLcTolerance(e.target.value)}
                    className="tdg-input text-xs"
                  >
                    <option value="0">{t("0% Strict Cap (Default)", "0% 严格上限（默认）")}</option>
                    <option value="0.05">{t("±5% Tolerance Allowed", "±5% 溢短装容差")}</option>
                    <option value="0.10">{t("±10% (L/C states ABOUT)", "±10%（信用证标注 ABOUT）")}</option>
                  </select>
                </div>
              )}

              <div>
                <div className="flex items-center justify-between mb-1">
                  <label htmlFor="master-bind" className="text-xs font-semibold text-[var(--fg-2)]">
                    {t("Compare against saved buyer (optional)", "对照常用买家抬头（可选）")}
                  </label>
                  <a
                    href="/masters"
                    target="_blank"
                    rel="noreferrer"
                    className="text-[11px] text-[var(--accent)] underline"
                  >
                    {t("Manage saved list ↗", "管理常用资料 ↗")}
                  </a>
                </div>
                <select
                  id="master-bind"
                  value={boundMasterId}
                  onChange={(e) => setBoundMasterId(e.target.value)}
                  className="tdg-input text-xs"
                >
                  <option value="">
                    {t("None — compare uploaded documents only", "不指定 — 仅核对本票上传的单据")}
                  </option>
                  {masters.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.canonical_name}
                    </option>
                  ))}
                </select>
              </div>

              <div className="rounded border border-[var(--border-soft)] bg-[var(--bg)] p-3 text-xs space-y-1 font-mono-num">
                <div className="flex justify-between">
                  <span className="text-[var(--muted)]">{t("Documents:", "上传单据：")}</span>
                  <span>{activeCount} / 4</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[var(--muted)]">{t("Pages to check:", "核对页数：")}</span>
                  <span>{effectiveTotalPages} / 30</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[var(--muted)]">{t("Quota used:", "消耗额度：")}</span>
                  <span className="font-bold text-[var(--accent)]">1 {t("check", "票")}</span>
                </div>
              </div>

              {blockReason && (
                <p className="text-xs font-medium text-[var(--warn)]">{blockReason}</p>
              )}
              {runError && (
                <p role="alert" className="text-xs font-semibold text-[var(--danger)]">
                  {runError}
                </p>
              )}

              <button
                type="button"
                disabled={Boolean(blockReason) || pendingOps > 0 || running}
                onClick={() => void handleRunAudit()}
                data-testid="start-audit-run-btn"
                className="tdg-btn tdg-btn-primary w-full py-2.5 text-sm"
              >
                <Play className="h-4 w-4" aria-hidden="true" />
                <span>
                  {running
                    ? t("Comparing your documents...", "正在提取数据并核对单据...")
                    : t("Check documents", "开始核对单据")}
                </span>
              </button>
            </div>
          </div>
        </div>
      </div>

      {leaveConfirmOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div
            role="alertdialog"
            aria-modal="true"
            className="w-full max-w-sm rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 shadow-xl space-y-4"
          >
            <h2 className="text-base font-bold">
              {t("Leave unfinished upload?", "离开未开始的核对？")}
            </h2>
            <p className="text-xs text-[var(--fg-2)]">
              {t(
                "Your uploaded files have not been checked yet (0 quota used).",
                "已上传文件尚未启动核对（未扣除任何额度）。"
              )}
            </p>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setLeaveConfirmOpen(false)}
                className="tdg-btn tdg-btn-primary text-xs"
              >
                {t("Stay on Page", "留在本页")}
              </button>
              <button
                type="button"
                onClick={() => router.push("/audits")}
                className="tdg-btn text-xs"
              >
                {t("Leave", "确认离开")}
              </button>
            </div>
          </div>
        </div>
      )}
    </AppShell>
  );
}

export default function NewAuditPage() {
  return (
    <Suspense
      fallback={
        <AppShell>
          <div className="flex flex-1 items-center justify-center p-10 text-sm text-[var(--muted)]">
            Loading...
          </div>
        </AppShell>
      }
    >
      <NewAuditPageContent />
    </Suspense>
  );
}
