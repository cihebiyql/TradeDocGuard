"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FilePlus2, Play, Search, Trash2 } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { StatusBadge, type BadgeKind } from "@/components/StatusBadge";
import { apiFetch, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/authContext";
import { useI18n } from "@/lib/i18n";
import type { AuditListItemDTO, AuditListResponseDTO } from "@/lib/types";

export default function AuditsListPage() {
  const router = useRouter();
  const { quota } = useAuth();
  const { t } = useI18n();

  const [data, setData] = useState<AuditListResponseDTO | null>(null);
  const [loading, setLoading] = useState(true);
  const [statusFilter, setStatusFilter] = useState<string>("ALL");
  const [searchInput, setSearchInput] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);

  const [wipeTarget, setWipeTarget] = useState<AuditListItemDTO | null>(null);
  const [wipeConfirm, setWipeConfirm] = useState(false);
  const [wipeBusy, setWipeBusy] = useState(false);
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
      if (err instanceof ApiError && err.status === 401) {
        router.push("/login?redirect=/audits");
      }
    } finally {
      if (mySeq === reqSeqRef.current) {
        setLoading(false);
      }
    }
  }, [page, statusFilter, query, router]);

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
    try {
      await apiFetch(`/api/v1/audits/${wipeTarget.id}/wipe`, {
        method: "POST",
        body: JSON.stringify({ confirmed_irreversible: true }),
      });
      setWipeTarget(null);
      setWipeConfirm(false);
      void fetchList();
    } finally {
      setWipeBusy(false);
    }
  };

  const workspaceTotal = data?.status_counts?.ALL ?? 0;
  const totalPages = Math.max(1, Math.ceil((data?.total ?? 0) / 20));

  return (
    <AppShell>
      <div className="mx-auto max-w-[1200px] p-6 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-[var(--fg)]">
              {t("Audit Tasks", "审单任务台")}
            </h1>
            <p className="text-xs text-[var(--muted)]">
              {t(
                "Track shipment pre-checks, jump directly to red-box evidence, or wipe originals on demand.",
                "追踪历史单证预检结果，一键进入红框溯源工作台或随时立即擦除原件。"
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
            <span>{t("New Shipment Audit", "新建审单")}</span>
          </button>
        </div>

        {/* New Workspace Zero-Data Dual-CTA Empty State vs Filterable List (C-UI-06) */}
        {!loading && data && workspaceTotal === 0 ? (
          <div
            data-testid="zero-workspace-empty"
            className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-10 text-center space-y-4"
          >
            <h2 className="text-lg font-bold text-[var(--fg)]">
              {t("No shipment audits yet", "工作区尚无审单记录")}
            </h2>
            <p className="mx-auto max-w-md text-sm text-[var(--fg-2)]">
              {t(
                "Upload your Commercial Invoice, Packing List, and Draft B/L to run all 30 deterministic checks in seconds—or explore our built-in trap demo.",
                "上传商业发票（CI）、装箱单（PL）与提单草稿（Draft B/L）立即执行 30 项确定性预检，或先体验内置陷阱演示票（不扣额）。"
              )}
            </p>
            <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
              <button type="button" onClick={handleNewAuditClick} className="tdg-btn tdg-btn-primary">
                <FilePlus2 className="h-4 w-4" aria-hidden="true" />
                <span>{t("Upload First Real Shipment", "上传首票真实单证")}</span>
              </button>
              <Link href="/audits/demo" className="tdg-btn no-underline">
                <Play className="h-4 w-4" aria-hidden="true" />
                <span>{t("Run Built-in Trap Demo (0 Quota)", "先跑内置陷阱演示票（不扣额）")}</span>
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
                    ["AUDITED_FAIL", t("Fatal Errors", "有致命红灯")],
                    ["AUDITED_WARN", t("Warnings", "需人工复核")],
                    ["AUDITED_PASS", t("Passed", "已通过")],
                    ["EXPORTED", t("Exported", "已导出草稿")],
                    ["WIPED", t("Wiped", "已擦除存证")],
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
                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[var(--muted)]" aria-hidden="true" />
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
                    <th className="px-4 py-2.5 font-semibold">{t("Shipment Ref", "票号 / 发票号")}</th>
                    <th className="px-4 py-2.5 font-semibold">{t("Buyer / Consignee", "买家抬头")}</th>
                    <th className="px-4 py-2.5 font-semibold">{t("Mode", "模式")}</th>
                    <th className="px-4 py-2.5 font-semibold">{t("Status", "审单状态")}</th>
                    <th className="px-4 py-2.5 font-semibold">{t("Created", "创建时间")}</th>
                    <th className="px-4 py-2.5 font-semibold text-right">{t("Actions", "操作")}</th>
                  </tr>
                </thead>
                <tbody>
                  {loading && !data ? (
                    <tr>
                      <td colSpan={6} className="px-4 py-10 text-center text-[var(--muted)]">
                        {t("Loading audits...", "正在加载审单列表...")}
                      </td>
                    </tr>
                  ) : data && data.items.length === 0 ? (
                    <tr>
                      <td colSpan={6} data-testid="filter-empty-state" className="px-4 py-10 text-center space-y-2">
                        <p className="text-sm font-medium text-[var(--fg-2)]">
                          {t("No matching shipments under current filter.", "当前筛选条件下未找到匹配票次。")}
                        </p>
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
                      </td>
                    </tr>
                  ) : (
                    data?.items.map((item) => (
                      <tr
                        key={item.id}
                        data-testid={`audit-row-${item.id}`}
                        onClick={() => router.push(`/audits/${item.id}`)}
                        className="cursor-pointer border-b border-[var(--border-soft)] hover:bg-[var(--bg)] transition-colors"
                      >
                        <td className="px-4 py-3 font-mono-num font-bold text-[var(--fg)]">{item.reference_no}</td>
                        <td className="px-4 py-3 text-[var(--fg-2)] max-w-[220px] truncate">{item.buyer_name}</td>
                        <td className="px-4 py-3 font-mono-num text-[var(--muted)]">{item.trade_mode}</td>
                        <td className="px-4 py-3">
                          <StatusBadge
                            testId="status-badge"
                            kind={item.status as BadgeKind}
                            count={item.status === "AUDITED_FAIL" ? item.p0_count : undefined}
                          />
                        </td>
                        <td className="px-4 py-3 font-mono-num text-[var(--muted)]">
                          {item.created_at.slice(0, 16).replace("T", " ")}
                        </td>
                        <td className="px-4 py-3 text-right">
                          {item.status !== "WIPED" && (
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                setWipeTarget(item);
                                setWipeConfirm(false);
                              }}
                              className="tdg-btn tdg-btn-danger-outline py-1 px-2 text-[11px]"
                            >
                              <Trash2 className="h-3 w-3" aria-hidden="true" />
                              <span>{t("Wipe", "立即擦除")}</span>
                            </button>
                          )}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>

            {data && data.total > 20 && (
              <div className="flex items-center justify-between text-xs text-[var(--muted)]">
                <span>
                  {t(`Page ${page} of ${totalPages} (${data.total} total)`, `第 ${page} / ${totalPages} 页（共 ${data.total} 票）`)}
                </span>
                <div className="flex gap-2">
                  <button type="button" disabled={page <= 1} onClick={() => setPage((p) => p - 1)} className="tdg-btn py-1 px-3 text-xs">
                    {t("Previous", "上一页")}
                  </button>
                  <button type="button" disabled={page >= totalPages} onClick={() => setPage((p) => p + 1)} className="tdg-btn py-1 px-3 text-xs">
                    {t("Next", "下一页")}
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </div>

      {/* Inline Single Wipe Modal */}
      {wipeTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={() => !wipeBusy && setWipeTarget(null)}>
          <div
            role="alertdialog"
            aria-modal="true"
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md rounded-lg border border-[var(--danger)] bg-[var(--surface)] p-5 shadow-xl space-y-4"
          >
            <h2 className="text-base font-bold text-[var(--danger)]">
              {t(`Wipe Originals for ${wipeTarget.reference_no}?`, `确认擦除 ${wipeTarget.reference_no} 的全部原件？`)}
            </h2>
            <p className="text-xs text-[var(--fg-2)]">
              {t(
                "Original PDF/Excel files and sensitive commercial plaintext will be physically deleted; 180-day SHA-256 receipts remain.",
                "源 PDF/Excel 与单价客户地址明文将立即物理擦除，仅保留 180 天脱敏 SHA-256 存证。"
              )}
            </p>
            <label className="flex items-center gap-2 text-xs cursor-pointer">
              <input type="checkbox" checked={wipeConfirm} onChange={(e) => setWipeConfirm(e.target.checked)} />
              <span>{t("I understand this is irreversible.", "我已知晓此操作不可撤销。")}</span>
            </label>
            <div className="flex justify-end gap-2">
              <button type="button" disabled={wipeBusy} onClick={() => setWipeTarget(null)} className="tdg-btn text-xs">
                {t("Cancel", "取消")}
              </button>
              <button type="button" disabled={!wipeConfirm || wipeBusy} onClick={() => void handleInlineWipe()} className="tdg-btn tdg-btn-danger text-xs">
                {wipeBusy ? t("Wiping...", "擦除中...") : t("Confirm Wipe", "确认立即擦除")}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Quota Exhausted Intercept Modal (C-UI-07) */}
      {quotaModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={() => setQuotaModalOpen(false)}>
          <div role="dialog" aria-modal="true" onClick={(e) => e.stopPropagation()} className="w-full max-w-md rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 shadow-xl space-y-4">
            <h2 className="text-base font-bold text-[var(--fg)]">
              {t("Monthly Audit Quota Exhausted", "本月审单票次已用尽")}
            </h2>
            <p className="text-xs text-[var(--fg-2)]">
              {t(
                "You can still freely re-run parser fixes on existing audits, or upgrade your plan / send a boss-pay link in Settings.",
                "您仍可免费对已有未擦除票次进行解析纠偏重跑；如需新建审单，请前往设置页升级套餐或生成转发老板代付链接。"
              )}
            </p>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setQuotaModalOpen(false)} className="tdg-btn text-xs">
                {t("Close", "关闭")}
              </button>
              <Link href="/settings" className="tdg-btn tdg-btn-primary text-xs no-underline">
                {t("Go to Quota & Upgrade", "前往配额升级 / 老板代付")}
              </Link>
            </div>
          </div>
        </div>
      )}
    </AppShell>
  );
}
