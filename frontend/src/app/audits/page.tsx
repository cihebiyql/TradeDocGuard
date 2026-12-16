"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AlertTriangle, ArrowRight, FilePlus2, Play, RefreshCw, Search, Trash2 } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { StatusBadge, resolveAuditBadgeKind } from "@/components/StatusBadge";
import { apiFetch, ApiError, clearAuditLocalState } from "@/lib/api";
import { useAuth } from "@/lib/authContext";
import { useI18n } from "@/lib/i18n";
import type { AuditListItemDTO, AuditListResponseDTO, Locale } from "@/lib/types";

function fmtLocalCreated(iso: string, locale: Locale): string {
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) {
    return iso.slice(0, 16).replace("T", " ");
  }
  try {
    return new Intl.DateTimeFormat(locale === "zh-CN" ? "zh-CN" : "en-GB", {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    }).format(dt);
  } catch {
    return iso.slice(0, 16).replace("T", " ");
  }
}

function fmtLocalTimeOnly(iso: string | null | undefined, locale: Locale): string {
  if (!iso) return "";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return "";
  try {
    return new Intl.DateTimeFormat(locale === "zh-CN" ? "zh-CN" : "en-GB", {
      hour: "2-digit",
      minute: "2-digit",
    }).format(dt);
  } catch {
    return "";
  }
}

function fmtRetentionCountdown(
  item: AuditListItemDTO,
  t: (en: string, zh: string) => string
): { text: string; urgent: boolean } {
  if (item.status === "WIPED" || item.wiped_at) {
    return { text: t("Deleted", "已删除"), urgent: false };
  }
  if (!item.expires_at) {
    return { text: "—", urgent: false };
  }
  const expMs = new Date(item.expires_at).getTime();
  if (Number.isNaN(expMs)) return { text: "—", urgent: false };
  const diffMs = expMs - Date.now();
  if (diffMs <= 0) {
    return { text: t("Due for deletion", "即将自动删除"), urgent: true };
  }
  const hours = Math.ceil(diffMs / (1000 * 60 * 60));
  if (hours < 24) {
    return {
      text: t(`Expires in ${hours}h`, `${hours} 小时后自动删除`),
      urgent: true,
    };
  }
  const days = Math.ceil(diffMs / (1000 * 60 * 60 * 24));
  return {
    text: t(`Expires in ${days}d`, `${days} 天后自动删除`),
    urgent: days <= 1,
  };
}

export default function AuditsListPage() {
  const router = useRouter();
  const { user, quota } = useAuth();
  const { locale, t } = useI18n();

  const [data, setData] = useState<AuditListResponseDTO | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<string>("ALL");
  const [searchInput, setSearchInput] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);

  const [wipeTarget, setWipeTarget] = useState<AuditListItemDTO | null>(null);
  const [wipeConfirm, setWipeConfirm] = useState(false);
  const [wipeBusy, setWipeBusy] = useState(false);
  const [wipeErr, setWipeErr] = useState<string | null>(null);
  const [quotaModalOpen, setQuotaModalOpen] = useState(false);

  const reqSeqRef = useRef(0);

  // Debounce search 250ms
  useEffect(() => {
    const id = window.setTimeout(() => {
      setPage(1);
      setQuery(searchInput.trim());
    }, 250);
    return () => window.clearTimeout(id);
  }, [searchInput]);

  const fetchList = useCallback(async () => {
    const mySeq = ++reqSeqRef.current;
    setLoading(true);
    setLoadError(null);
    try {
      const params = new URLSearchParams({ page: String(page), page_size: "20" });
      if (statusFilter !== "ALL") params.set("status", statusFilter);
      if (query) params.set("q", query);
      const res = await apiFetch<AuditListResponseDTO>(`/api/v1/audits?${params.toString()}`);
      // Drop stale out-of-order responses (C-UI-06)
      if (mySeq === reqSeqRef.current) {
        setData(res);
      }
    } catch (err) {
      if (mySeq !== reqSeqRef.current) return;
      if (err instanceof ApiError && err.status === 401) {
        router.push("/login?redirect=/audits");
        return;
      }
      setLoadError(
        err instanceof Error
          ? err.message
          : t("Could not load shipment list. Please try again.", "无法加载审单列表，请重试。")
      );
    } finally {
      if (mySeq === reqSeqRef.current) {
        setLoading(false);
      }
    }
  }, [page, statusFilter, query, router, t]);

  useEffect(() => {
    void fetchList();
  }, [fetchList]);

  const handleNewAuditClick = () => {
    if (quota?.quota_exhausted) {
      setQuotaModalOpen(true);
      return;
    }
    router.push("/audits/new");
  };

  const handleInlineWipe = async () => {
    if (!wipeTarget || !wipeConfirm) return;
    setWipeBusy(true);
    setWipeErr(null);
    try {
      await apiFetch(`/api/v1/audits/${wipeTarget.id}/wipe`, {
        method: "POST",
        body: JSON.stringify({ confirmed_irreversible: true }),
      });
      clearAuditLocalState(user?.workspace.id, wipeTarget.id);
      setWipeTarget(null);
      setWipeConfirm(false);
      void fetchList();
    } catch (err) {
      setWipeErr(
        err instanceof ApiError
          ? err.message
          : t("Deletion failed — originals remain unchanged", "删除失败，原件未变，请重试")
      );
    } finally {
      setWipeBusy(false);
    }
  };

  const workspaceTotal = data?.status_counts?.ALL ?? 0;
  const totalPages = Math.max(1, Math.ceil((data?.total ?? 0) / 20));
  const hasActiveFilter = statusFilter !== "ALL" || Boolean(query);

  return (
    <AppShell>
      <div className="mx-auto w-full max-w-[1200px] p-4 sm:p-6 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-[var(--fg)]">
              {t("Shipment Checks", "审单任务")}
            </h1>
            <p className="text-xs text-[var(--muted)]">
              {t(
                "Review document discrepancies against original files, track expiry countdowns, or delete originals anytime.",
                "对照原件核对每票单据差异、查看自动删除倒计时，或随时删除已上传原件。"
              )}
            </p>
          </div>
          <button
            type="button"
            onClick={handleNewAuditClick}
            data-testid="new-audit-btn"
            className="tdg-btn tdg-btn-primary"
          >
            <FilePlus2 className="h-4 w-4" aria-hidden="true" />
            <span>{t("Check a Shipment", "新建审单")}</span>
          </button>
        </div>

        {/* Distinct Load Error State with Retry */}
        {loadError ? (
          <div
            data-testid="audits-load-error"
            className="rounded-lg border border-[var(--danger)] bg-[var(--surface)] p-8 text-center space-y-3"
          >
            <AlertTriangle className="mx-auto h-6 w-6 text-[var(--danger)]" aria-hidden="true" />
            <h2 className="text-base font-bold text-[var(--fg)]">
              {t("Could not load shipment checks", "加载审单任务失败")}
            </h2>
            <p className="text-xs text-[var(--muted)]">{loadError}</p>
            <button
              type="button"
              onClick={() => void fetchList()}
              className="tdg-btn tdg-btn-primary text-xs"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t("Retry", "重新加载")}</span>
            </button>
          </div>
        ) : !loading && data && workspaceTotal === 0 ? (
          /* New Workspace Zero-Data Dual-CTA Empty State (C-UI-06) */
          <div
            data-testid="zero-workspace-empty"
            className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-10 text-center space-y-4"
          >
            <h2 className="text-lg font-bold text-[var(--fg)]">
              {t("Upload your first shipment or explore an example", "上传首票单据，或先看看示例单据")}
            </h2>
            <p className="mx-auto max-w-md text-sm text-[var(--fg-2)]">
              {t(
                "Add a Commercial Invoice, Packing List, and Draft Bill of Lading (electronic PDF, Excel, scanned PDF, or phone photo)—or load a real 3-file sample shipment in one click. Free public beta includes 10 free checks / month.",
                "上传同一票货的商业发票、装箱单与提单草稿（支持电子 PDF、Excel、扫描件或手机拍照），或一键载入真实示例单据包。公测免费赠送每月 10 票（含扫描件 OCR）。"
              )}
            </p>
            <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
              <button type="button" onClick={handleNewAuditClick} className="tdg-btn tdg-btn-primary">
                <FilePlus2 className="h-4 w-4" aria-hidden="true" />
                <span>{t("Upload First Real Shipment", "上传首票真实单据")}</span>
              </button>
              <Link href="/audits/demo" className="tdg-btn no-underline">
                <Play className="h-4 w-4" aria-hidden="true" />
                <span>{t("Explore Sample Shipment (0 Quota)", "查看示例单据（不扣额）")}</span>
              </Link>
            </div>
          </div>
        ) : (
          <>
            {/* Filter Pills & Search */}
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-1.5">
                {(
                  [
                    ["ALL", t("All", "全部")],
                    ["AUDITED_FAIL", t("Critical", "有重要差异")],
                    ["AUDITED_WARN", t("Warnings", "需复核")],
                    ["AUDITED_PASS", t("Passed", "已通过")],
                    ["EXPORTED", t("Exported", "已导出草稿")],
                    ["WIPED", t("Deleted", "已删除原件")],
                  ] as const
                ).map(([st, lbl]) => (
                  <button
                    key={st}
                    type="button"
                    data-testid={`status-pill-${st}`}
                    onClick={() => {
                      setPage(1);
                      setStatusFilter(st);
                    }}
                    className={`rounded-full border px-3 py-1 text-xs font-semibold transition-colors ${
                      statusFilter === st
                        ? "border-[var(--accent)] bg-[var(--accent)] text-white"
                        : "border-[var(--border)] bg-[var(--surface)] text-[var(--fg-2)] hover:text-[var(--fg)]"
                    }`}
                  >
                    {lbl} ({data?.status_counts?.[st] ?? 0})
                  </button>
                ))}
              </div>

              <div className="relative w-full sm:w-64">
                <Search
                  className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[var(--muted)]"
                  aria-hidden="true"
                />
                <label htmlFor="audits-search" className="sr-only">
                  {t("Search shipment ref or buyer", "搜索票号或买家")}
                </label>
                <input
                  id="audits-search"
                  type="search"
                  value={searchInput}
                  onChange={(e) => setSearchInput(e.target.value)}
                  placeholder={t("Search invoice no. or buyer...", "搜索发票号或买家...")}
                  className="tdg-input pl-8 py-1.5 text-xs"
                />
              </div>
            </div>

            {/* Table */}
            <div className="overflow-x-auto rounded-lg border border-[var(--border)] bg-[var(--surface)]">
              <table data-testid="audits-table" className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-[var(--border)] bg-[var(--surface-warm)] text-[var(--fg-2)]">
                    <th className="px-4 py-2.5 font-semibold">{t("Shipment", "票号 / 发票号")}</th>
                    <th className="px-4 py-2.5 font-semibold">{t("Buyer", "买家抬头")}</th>
                    <th className="px-4 py-2.5 font-semibold">{t("Result", "核对结果")}</th>
                    <th className="px-4 py-2.5 font-semibold">{t("Originals expire", "原件自动删除")}</th>
                    <th className="px-4 py-2.5 font-semibold">{t("Created", "创建时间")}</th>
                    <th className="px-4 py-2.5 font-semibold text-right">{t("Actions", "操作")}</th>
                  </tr>
                </thead>
                <tbody>
                  {loading && !data ? (
                    <tr>
                      <td colSpan={6} className="px-4 py-10 text-center text-[var(--muted)]">
                        {t("Loading shipment checks...", "正在加载审单列表...")}
                      </td>
                    </tr>
                  ) : data && data.items.length === 0 ? (
                    <tr>
                      <td
                        colSpan={6}
                        data-testid="filter-empty-state"
                        className="px-4 py-10 text-center space-y-2"
                      >
                        <p className="text-sm font-medium text-[var(--fg-2)]">
                          {query
                            ? t(`No matching shipments for "${query}".`, `未找到包含「${query}」的票次。`)
                            : t("No matching shipments under current filter.", "当前筛选条件下未找到匹配票次。")}
                        </p>
                        {hasActiveFilter && (
                          <button
                            type="button"
                            onClick={() => {
                              setStatusFilter("ALL");
                              setSearchInput("");
                              setQuery("");
                              setPage(1);
                            }}
                            className="tdg-btn text-xs"
                          >
                            {t("Reset Filters", "重置筛选条件")}
                          </button>
                        )}
                      </td>
                    </tr>
                  ) : (
                    data?.items.map((item) => {
                      const badgeKind = resolveAuditBadgeKind({
                        status: item.status,
                        p0_count: item.p0_count,
                        p1_count: item.p1_count,
                        audit_outcome: item.audit_outcome,
                        coverage_status: item.coverage_status,
                      });
                      const wasExported = Boolean(item.exported_at) || item.status === "EXPORTED";
                      const exportTime = fmtLocalTimeOnly(item.exported_at, locale);
                      const retention = fmtRetentionCountdown(item, t);
                      const targetHref =
                        item.status === "UPLOADING" ? "/audits/new" : `/audits/${item.id}`;
                      const actionLabel =
                        item.status === "WIPED"
                          ? t("View receipt", "查看存证")
                          : item.status === "UPLOADING"
                            ? t("Resume", "继续上传")
                            : t("Review", "查看审单");

                      return (
                        <tr
                          key={item.id}
                          data-testid={`audit-row-${item.id}`}
                          onClick={() => router.push(targetHref)}
                          className="cursor-pointer border-b border-[var(--border-soft)] hover:bg-[var(--bg)] transition-colors"
                        >
                          <td className="px-4 py-3">
                            <div className="font-mono-num font-bold text-[var(--fg)]">
                              {item.reference_no}
                            </div>
                            <div className="text-[11px] text-[var(--muted)] font-mono-num">
                              {item.trade_mode} · {item.doc_count} {t("docs", "份单据")}
                            </div>
                          </td>
                          <td
                            className="px-4 py-3 text-[var(--fg-2)] max-w-[220px] truncate"
                            title={item.buyer_name}
                          >
                            {item.buyer_name}
                          </td>
                          <td className="px-4 py-3">
                            <div className="flex flex-col items-start gap-1">
                              {/* Strictly 1 status-badge per row reflecting truthful outcome (never green Verified & Exported when p0_count > 0!) */}
                              <StatusBadge
                                testId="status-badge"
                                kind={badgeKind}
                                count={
                                  badgeKind === "AUDITED_FAIL"
                                    ? item.p0_count
                                    : badgeKind === "AUDITED_WARN"
                                      ? item.p1_count
                                      : undefined
                                }
                              />
                              {wasExported && item.status !== "WIPED" && (
                                <span
                                  data-testid={`exported-note-${item.id}`}
                                  className="text-[11px] font-medium text-[var(--muted)]"
                                >
                                  {exportTime
                                    ? t(`Draft exported · ${exportTime}`, `已导出草稿 · ${exportTime}`)
                                    : t("Draft exported", "已导出草稿")}
                                </span>
                              )}
                            </div>
                          </td>
                          <td
                            className={`px-4 py-3 text-[11px] font-medium whitespace-nowrap ${
                              retention.urgent ? "text-[var(--warn)]" : "text-[var(--muted)]"
                            }`}
                          >
                            {retention.text}
                          </td>
                          <td className="px-4 py-3 font-mono-num text-[var(--muted)] whitespace-nowrap">
                            {fmtLocalCreated(item.created_at, locale)}
                          </td>
                          <td className="px-4 py-3 text-right whitespace-nowrap">
                            <div className="inline-flex items-center gap-2">
                              <Link
                                href={targetHref}
                                onClick={(e) => e.stopPropagation()}
                                className="tdg-btn py-1 px-2.5 text-[11px] no-underline text-[var(--accent)] border-[var(--border)] hover:border-[var(--accent)]"
                              >
                                <span>{actionLabel}</span>
                                <ArrowRight className="h-3 w-3" aria-hidden="true" />
                              </Link>
                              {item.status !== "WIPED" && (
                                <button
                                  type="button"
                                  data-testid={`row-delete-btn-${item.id}`}
                                  title={t("Delete original files", "删除原件")}
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    setWipeTarget(item);
                                    setWipeConfirm(false);
                                    setWipeErr(null);
                                  }}
                                  className="inline-flex items-center gap-1 rounded px-2 py-1 text-[11px] font-medium text-[var(--muted)] hover:bg-red-50 hover:text-[var(--danger)] transition-colors"
                                >
                                  <Trash2 className="h-3 w-3" aria-hidden="true" />
                                  <span>{t("Delete originals", "删除原件")}</span>
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>

            {data && data.total > 20 && (
              <div className="flex items-center justify-between text-xs text-[var(--muted)]">
                <span>
                  {t(
                    `Page ${page} of ${totalPages} (${data.total} total)`,
                    `第 ${page} / ${totalPages} 页（共 ${data.total} 票）`
                  )}
                </span>
                <div className="flex gap-2">
                  <button
                    type="button"
                    disabled={page <= 1}
                    onClick={() => setPage((p) => p - 1)}
                    className="tdg-btn py-1 px-3 text-xs"
                  >
                    {t("Previous", "上一页")}
                  </button>
                  <button
                    type="button"
                    disabled={page >= totalPages}
                    onClick={() => setPage((p) => p + 1)}
                    className="tdg-btn py-1 px-3 text-xs"
                  >
                    {t("Next", "下一页")}
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </div>

      {/* Inline Single Delete Confirmation Modal */}
      {wipeTarget && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
          onClick={() => !wipeBusy && setWipeTarget(null)}
        >
          <div
            role="alertdialog"
            aria-modal="true"
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md rounded-lg border border-[var(--danger)] bg-[var(--surface)] p-5 shadow-xl space-y-4"
          >
            <h2 className="text-base font-bold text-[var(--danger)]">
              {t(
                `Delete original files for ${wipeTarget.reference_no}?`,
                `确认删除 ${wipeTarget.reference_no} 的全部原件？`
              )}
            </h2>
            <p className="text-xs text-[var(--fg-2)]">
              {t(
                "Original PDF/Excel/photo files and extracted commercial details will be deleted immediately; a 180-day SHA-256 deletion receipt remains.",
                "源 PDF/Excel/拍照原件与单价、客户地址明文将立即删除，仅保留 180 天脱敏 SHA-256 删除存证。"
              )}
            </p>
            <label className="flex items-center gap-2 text-xs cursor-pointer">
              <input
                type="checkbox"
                checked={wipeConfirm}
                onChange={(e) => setWipeConfirm(e.target.checked)}
              />
              <span>{t("I understand this deletion is irreversible.", "我已知晓此操作不可撤销。")}</span>
            </label>
            {wipeErr && (
              <p role="alert" className="text-xs font-semibold text-[var(--danger)]">
                {wipeErr}
              </p>
            )}
            <div className="flex justify-end gap-2">
              <button
                type="button"
                disabled={wipeBusy}
                onClick={() => setWipeTarget(null)}
                className="tdg-btn text-xs"
              >
                {t("Cancel", "取消")}
              </button>
              <button
                type="button"
                disabled={!wipeConfirm || wipeBusy}
                onClick={() => void handleInlineWipe()}
                className="tdg-btn tdg-btn-danger text-xs"
              >
                {wipeBusy
                  ? t("Deleting...", "删除中...")
                  : t("Confirm Delete Originals", "确认立即删除原件")}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Quota Exhausted Intercept Modal (C-UI-07) */}
      {quotaModalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
          onClick={() => setQuotaModalOpen(false)}
        >
          <div
            role="dialog"
            aria-modal="true"
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 shadow-xl space-y-4"
          >
            <h2 className="text-base font-bold text-[var(--fg)]">
              {t("Monthly Check Quota Reached", "本月审单额度已用完")}
            </h2>
            <p className="text-xs text-[var(--fg-2)]">
              {t(
                "You can still recheck reading corrections on existing shipments for free, or upgrade your plan / request plan approval in Settings.",
                "您仍可免费对已有票次修正识别并重核；如需新建审单，请前往设置页升级方案或申请套餐审批。"
              )}
            </p>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setQuotaModalOpen(false)}
                className="tdg-btn text-xs"
              >
                {t("Close", "关闭")}
              </button>
              <Link href="/settings" className="tdg-btn tdg-btn-primary text-xs no-underline">
                {t("Go to Usage & Plans", "前往用量与升级设置")}
              </Link>
            </div>
          </div>
        </div>
      )}
    </AppShell>
  );
}
