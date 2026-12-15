"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  FileSpreadsheet,
  FileText,
  Play,
  ShieldCheck,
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

function inferDocType(filename: string): DocType {
  const low = filename.toLowerCase();
  if (low.includes("lc") || low.includes("mt700")) return "LC";
  if (low.includes("bl") || low.includes("lading")) return "BL";
  if (low.includes("pl") || low.includes("pack") || low.endsWith(".xlsx") || low.endsWith(".xls")) return "PL";
  if (low.includes("po") || low.includes("order")) return "PO";
  return "CI";
}

export default function NewAuditPage() {
  const router = useRouter();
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
  const [rangeErrors, setRangeErrors] = useState<Record<string, string>>({});
  const [uploading, setUploading] = useState(false);
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [leaveConfirmOpen, setLeaveConfirmOpen] = useState(false);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const runLockRef = useRef(false);
  const auditIdRef = useRef<string | null>(null);
  const auditCreatePromiseRef = useRef<Promise<string> | null>(null);

  useEffect(() => {
    apiFetch<{ items: MasterPartyDTO[] }>("/api/v1/masters/parties?party_role=CONSIGNEE")
      .then((res) => setMasters(res.items || []))
      .catch(() => setMasters([]));
  }, []);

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
    setUploading(true);
    setRunError(null);
    try {
      const files = Array.from(fileList);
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
        const aid = await ensureAuditCreated();
        const inferred = inferDocType(file.name);
        const fd = new FormData();
        fd.append("file", file);
        fd.append("doc_type", inferred);

        try {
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
                    ? t("Encrypted PDF detected. Please remove password and re-upload (0 quota deducted).", "检测到加密 PDF，请移除密码后重传（本次拦截不扣除票次额度）。")
                    : code === "CORRUPT_PDF"
                      ? t("Corrupt or truncated PDF. Please re-export from source ERP (0 quota deducted).", "文件已损坏或截断，请重新导出后上传（本次拦截不扣除票次额度）。")
                      : code.startsWith("ZIP_BOMB")
                        ? t("ZIP bomb security gate triggered (0 quota deducted).", "触发压缩炸弹安全门禁拦截（本次拦截不扣除票次额度）。")
                        : code === "UNCACHED_FORMULA"
                          ? t("Uncached Excel formulas detected. Open & re-save in Excel first (0 quota deducted).", "Excel 含未缓存公式，请用 Excel 打开保存一次后再传（本次拦截不扣除票次额度）。")
                          : err.message,
              },
            ]);
          }
        }
      }
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const handlePatchDoc = async (docId: string, patch: Record<string, unknown>) => {
    if (!auditId) return;
    setRunError(null);
    try {
      const updated = await apiFetch<UploadedDocumentDTO>(`/api/v1/audits/${auditId}/documents/${docId}`, {
        method: "PATCH",
        body: JSON.stringify(patch),
      });
      setDocs((prev) => prev.map((d) => (d.id === docId ? updated : d)));
      if (updated.doc_type === "LC") setTradeMode("LC");
      setRangeErrors((prev) => {
        const copy = { ...prev };
        delete copy[docId];
        return copy;
      });
    } catch (err) {
      if (err instanceof ApiError) {
        const det = (typeof err.detail === "object" && err.detail !== null ? err.detail : {}) as Record<string, string>;
        if (det.code === "INVALID_PAGE_RANGE") {
          setRangeErrors((prev) => ({ ...prev, [docId]: det.message || "Invalid page range" }));
        } else {
          setRunError(det.message || err.message);
        }
      }
    }
  };

  const handleDeleteDoc = async (docId: string) => {
    if (!auditId) return;
    try {
      await apiFetch(`/api/v1/audits/${auditId}/documents/${docId}`, { method: "DELETE" });
      setDocs((prev) => prev.filter((d) => d.id !== docId));
    } catch {
      // ignore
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
    if (blockedItems.length > 0) return t("Resolve or dismiss blocked files before running", "请先移除或替换被门禁拦截的文件");
    if (pendingScannedCount > 0)
      return t(`${pendingScannedCount} scanned PDF awaiting Skip or L2 choice`, `尚有 ${pendingScannedCount} 份扫描件未选择跳过或 L2 兜底`);
    if (Object.keys(rangeErrors).length > 0) return t("Fix invalid page ranges first", "请先修正非法页码区间");
    if (activeCount === 0) return t("Upload at least 1 valid document", "请至少上传 1 份有效电子单证");
    if (docs.length > 4) return t("Maximum 4 documents per shipment", "单票最多支持 4 份单证");
    if (effectiveTotalPages > 30) return t(`Effective pages (${effectiveTotalPages}) exceed 30-page limit`, `有效总页数（${effectiveTotalPages} 页）超出 30 页上限，请切分剔除附页`);
    return null;
  }, [blockedItems.length, pendingScannedCount, rangeErrors, activeCount, docs.length, effectiveTotalPages, t]);

  const handleRunAudit = async () => {
    if (!auditId || blockReason || running || runLockRef.current) return;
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
      setRunError(err instanceof ApiError ? err.message : t("Audit run failed", "启动预检失败，未扣票次，请重试"));
      runLockRef.current = false;
      setRunning(false);
    }
  };

  const docTypesPresent = new Set(docs.filter((d) => d.parse_tier !== "SKIPPED").map((d) => d.doc_type));
  const retentionDays = user?.workspace.retention_days ?? 7;

  return (
    <AppShell>
      <div className="mx-auto max-w-[1120px] p-6 space-y-5">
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
              {t("New Shipment Audit & Instant Security Gate", "新建审单与上传瞬检")}
            </h1>
          </div>

          {/* Completeness Slots */}
          <div className="flex items-center gap-1.5 text-xs font-mono-num">
            {(["CI", "PL", "BL", "LC"] as const).map((dt) => (
              <span
                key={dt}
                className={`rounded-full px-2.5 py-0.5 font-semibold border ${
                  docTypesPresent.has(dt)
                    ? "tdg-badge-success"
                    : "border-[var(--border)] bg-[var(--surface)] text-[var(--muted)]"
                }`}
              >
                {dt === "BL" ? "Draft B/L" : dt}
              </span>
            ))}
          </div>
        </div>

        <div className="grid gap-6 lg:grid-cols-12">
          {/* Left Column (7 cols): Dropzone + Instant Gate Cards */}
          <div className="lg:col-span-7 space-y-4">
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
                  {t("Drop CI, Packing List (.xlsx/.xls), Draft B/L, or L/C PDF here", "拖入商业发票（CI）、装箱单（.xlsx/.xls）、提单草稿（Draft B/L）或信用证 PDF")}
                </p>
                <p className="mt-1 text-xs text-[var(--muted)]">
                  {t("Max 4 documents · ≤20MB each · ≤30 effective pages · Blocked files consume 0 quota", "单票最多 4 份 · 单文件 ≤20MB · 有效总页 ≤30 页 · 瞬检拦截不扣票次")}
                </p>
              </div>
              <input
                ref={fileInputRef}
                type="file"
                multiple
                accept=".pdf,.xlsx,.xls"
                data-testid="audit-file-input"
                onChange={(e) => void handleFilesSelected(e.target.files)}
                className="sr-only"
                id="audit-upload-input"
              />
              <label htmlFor="audit-upload-input" className="tdg-btn tdg-btn-primary inline-flex cursor-pointer">
                {uploading ? t("Inspecting files...", "瞬检中...") : t("Select Files to Upload", "选择文件上传")}
              </label>
            </div>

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
                  {t("Dismiss", "移除")}
                </button>
              </div>
            ))}

            {/* Accepted / Pending Scanned Document Cards */}
            <div className="space-y-3">
              {docs.map((doc) => {
                const isXl = doc.original_filename.toLowerCase().endsWith(".xlsx") || doc.original_filename.toLowerCase().endsWith(".xls");
                const isScannedPending = doc.gate_status === "SCANNED_PENDING" && doc.parse_tier === "PENDING";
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
                        ) : (
                          <FileText className="h-4 w-4 text-[var(--accent)] shrink-0" aria-hidden="true" />
                        )}
                        <span className="font-semibold text-[var(--fg)] truncate">{doc.original_filename}</span>
                        <span className="font-mono-num text-[var(--muted)]">{doc.page_count}p</span>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        {doc.parse_tier === "SKIPPED" ? (
                          <span className="rounded-full px-2 py-0.5 font-semibold tdg-badge-muted">
                            {t("Skipped", "已跳过")}
                          </span>
                        ) : isScannedPending ? (
                          <span className="rounded-full px-2 py-0.5 font-semibold tdg-badge-warn">
                            {t("Scanned · Choice Required", "纯图扫描件 · 待选择")}
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-semibold tdg-badge-success">
                            <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                            <span>L1 OK</span>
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
                        <label htmlFor={`dt-${doc.id}`} className="mb-0.5 block text-[11px] font-semibold text-[var(--muted)]">
                          {t("Document Type", "单证类型")}
                        </label>
                        <select
                          id={`dt-${doc.id}`}
                          value={doc.doc_type}
                          onChange={(e) => void handlePatchDoc(doc.id, { doc_type: e.target.value })}
                          className="tdg-input py-1 text-xs"
                        >
                          <option value="CI">{t("Commercial Invoice (CI)", "商业发票（CI）")}</option>
                          <option value="PL">{t("Packing List (PL)", "装箱单（PL）")}</option>
                          <option value="BL">{t("Draft B/L (Read-Only)", "提单草稿（Draft B/L）")}</option>
                          <option value="LC">{t("Letter of Credit (MT700)", "信用证（L/C）")}</option>
                          <option value="PO">{t("Purchase Order (PO)", "采购订单（PO）")}</option>
                        </select>
                      </div>

                      {isXl && doc.sheet_names.length > 0 && (
                        <div>
                          <label htmlFor={`sh-${doc.id}`} className="mb-0.5 block text-[11px] font-semibold text-[var(--muted)]">
                            {t("Excel Sheet", "选择工作表")}
                          </label>
                          <select
                            id={`sh-${doc.id}`}
                            value={doc.sheet_selector || doc.sheet_names[0]}
                            onChange={(e) => void handlePatchDoc(doc.id, { sheet_selector: e.target.value })}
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
                          <label htmlFor={`pr-${doc.id}`} className="mb-0.5 block text-[11px] font-semibold text-[var(--muted)]">
                            {t("Page Range (e.g. 1-2)", "页码切分（如 1-2）")}
                          </label>
                          <input
                            id={`pr-${doc.id}`}
                            type="text"
                            defaultValue={doc.page_range || `1-${doc.page_count}`}
                            onBlur={(e) => {
                              const val = e.target.value.trim();
                              const chk = parsePageRange(val, doc.page_count);
                              if (!chk.valid) {
                                setRangeErrors((prev) => ({ ...prev, [doc.id]: chk.error || "Invalid range" }));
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

                    {/* Scanned PDF Explicit Opt-in vs Skip Choice (C-UI-11) */}
                    {isScannedPending && (
                      <div className="rounded border border-[var(--warn)] bg-amber-50 p-2.5 space-y-2">
                        <div className="flex items-center gap-1.5 font-semibold text-[var(--warn)]">
                          <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                          <span>
                            {t(
                              "Zero text layer detected. Choose whether to skip or explicitly authorize L2 vision OCR.",
                              "检测到纯图扫描件（零文本层）。严禁静默扣费，请选择跳过先审电子单或显式授权开启 L2 兜底。"
                            )}
                          </span>
                        </div>
                        <div className="flex flex-wrap gap-2">
                          <button
                            type="button"
                            onClick={() => void handlePatchDoc(doc.id, { parse_tier: "SKIPPED" })}
                            className="tdg-btn py-1 px-2.5 text-xs"
                          >
                            {t("Skip Scanned Doc (Audit Electronic Docs First)", "跳过扫描件，先审电子单（0 页耗）")}
                          </button>
                          <button
                            type="button"
                            disabled={!quota?.l2_available || (quota.l2_pages_limit - quota.l2_pages_used) < doc.page_count}
                            onClick={() => void handlePatchDoc(doc.id, { l2_authorized: true })}
                            className="tdg-btn tdg-btn-primary py-1 px-2.5 text-xs"
                          >
                            {quota?.l2_available
                              ? t(`Authorize L2 OCR (${doc.page_count} pages)`, `显式授权开启 L2 兜底（耗 ${doc.page_count} 页）`)
                              : t("L2 Unavailable in Current Environment", "当前环境未启用 L2 视觉兜底")}
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>

            {/* Always-Visible Retention Privacy Promise synced to workspace.retention_days (C-UI-12) */}
            <div
              data-testid="retention-promise-bar"
              className="flex items-center gap-2 rounded-md border border-[var(--border)] bg-[var(--surface-warm)] px-3.5 py-2.5 text-xs text-[var(--fg-2)]"
            >
              <ShieldCheck className="h-4 w-4 shrink-0 text-[var(--accent)]" aria-hidden="true" />
              <span>
                {t(
                  `Privacy lock: Uploaded originals are automatically wiped after ${retentionDays === 1 ? "24 hours" : `${retentionDays} days`} (configurable in Settings), or wipe instantly on the workbench.`,
                  `商业机密保护：上传原件将在 ${retentionDays === 1 ? "24 小时" : `${retentionDays} 天`} 后自动安全擦除并清空敏感明文（可于审单台一键秒删），仅留存 180 天脱敏 SHA-256 哈希。`
                )}
              </span>
            </div>
          </div>

          {/* Right Column (5 cols): Audit Configuration & Start Action */}
          <div className="lg:col-span-5 space-y-4">
            <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 space-y-4">
              <h2 className="text-base font-bold text-[var(--fg)]">
                {t("Pre-Check Parameters", "审单口径配置")}
              </h2>

              <div>
                <label htmlFor="ref-no" className="mb-1 block text-xs font-semibold text-[var(--fg-2)]">
                  {t("Shipment / Invoice Ref (Optional)", "票号 / 发票号（可选，留空自动提取）")}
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
                  {t("Settlement Mode", "贸易结算模式")}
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
                      {m === "TT" ? t("T/T Wire Transfer", "T/T 电汇模式") : t("L/C Letter of Credit", "L/C 信用证严审")}
                    </button>
                  ))}
                </div>
              </div>

              {tradeMode === "LC" && (
                <div>
                  <label htmlFor="lc-tol" className="mb-1 block text-xs font-semibold text-[var(--fg-2)]">
                    {t("L/C Amount Tolerance (UCP 600 Art. 30)", "信用证溢短装容差（R08）")}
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
                    {t("Consignee Master Baseline (R24)", "绑定标准收货人主数据基线（可选）")}
                  </label>
                  <a href="/masters" target="_blank" rel="noreferrer" className="text-[11px] text-[var(--accent)] underline">
                    {t("Manage Masters ↗", "去维护主数据 ↗")}
                  </a>
                </div>
                <select
                  id="master-bind"
                  value={boundMasterId}
                  onChange={(e) => setBoundMasterId(e.target.value)}
                  className="tdg-input text-xs"
                >
                  <option value="">{t("None — compare uploaded docs pairwise", "不绑定 — 仅做本票单据两两比对")}</option>
                  {masters.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.canonical_name}
                    </option>
                  ))}
                </select>
              </div>

              <div className="rounded border border-[var(--border-soft)] bg-[var(--bg)] p-3 text-xs space-y-1 font-mono-num">
                <div className="flex justify-between">
                  <span className="text-[var(--muted)]">{t("Active Docs:", "参与单据：")}</span>
                  <span>{activeCount} / 4</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[var(--muted)]">{t("Effective Pages:", "有效总页数：")}</span>
                  <span>{effectiveTotalPages} / 30</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[var(--muted)]">{t("Quota Cost:", "本次消耗额度：")}</span>
                  <span className="font-bold text-[var(--accent)]">1 {t("audit", "票")}</span>
                </div>
              </div>

              {blockReason && (
                <p className="text-xs font-medium text-[var(--warn)]">{blockReason}</p>
              )}
              {runError && (
                <p role="alert" className="text-xs font-semibold text-[var(--danger)]">{runError}</p>
              )}

              <button
                type="button"
                disabled={Boolean(blockReason) || running}
                onClick={() => void handleRunAudit()}
                data-testid="start-audit-run-btn"
                className="tdg-btn tdg-btn-primary w-full py-2.5 text-sm"
              >
                <Play className="h-4 w-4" aria-hidden="true" />
                <span>
                  {running
                    ? t("Running 30 Deterministic Rules...", "L1 坐标抽取 → 30 项硬规则比对中...")
                    : t("Start 30-Rule Deterministic Pre-Check", "开始 30 项确定性预检")}
                </span>
              </button>
            </div>
          </div>
        </div>
      </div>

      {leaveConfirmOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div role="alertdialog" aria-modal="true" className="w-full max-w-sm rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 shadow-xl space-y-4">
            <h2 className="text-base font-bold">{t("Leave unfinished upload?", "离开未提交的审单上传？")}</h2>
            <p className="text-xs text-[var(--fg-2)]">
              {t("Your uploaded files have not been audited yet (0 quota used).", "已上传文件尚未启动预检（未扣除任何额度）。")}
            </p>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setLeaveConfirmOpen(false)} className="tdg-btn tdg-btn-primary text-xs">
                {t("Stay on Page", "留在本页")}
              </button>
              <button type="button" onClick={() => router.push("/audits")} className="tdg-btn text-xs">
                {t("Leave", "确认离开")}
              </button>
            </div>
          </div>
        </div>
      )}
    </AppShell>
  );
}
