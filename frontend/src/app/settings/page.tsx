"use client";

import React, { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  AlertCircle,
  AlertTriangle,
  Check,
  Copy,
  Link2,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { apiFetch, ApiError, clearAllDrafts } from "@/lib/api";
import { useAuth } from "@/lib/authContext";
import { useI18n } from "@/lib/i18n";
import { validateCnTaxId } from "@/lib/validators";
import type {
  Locale,
  PlanTier,
  QuotaSettingsDTO,
  RetentionImpactDTO,
  WipeAllResponseDTO,
  WipeLogEntryDTO,
} from "@/lib/types";

type PaidTier = "EXPORTER" | "FORWARDER" | "ENTERPRISE";

function parsePaidTier(raw: string | null | undefined): PaidTier | null {
  if (!raw) return null;
  const up = raw.trim().toUpperCase();
  if (up === "EXPORTER" || up === "FORWARDER" || up === "ENTERPRISE") return up;
  return null;
}

function getTierDisplayName(tier: PlanTier, locale: Locale): string {
  if (locale === "zh-CN") {
    switch (tier) {
      case "FREE":
        return "公测免费版";
      case "EXPORTER":
        return "轻享版";
      case "FORWARDER":
        return "货代专业版";
      case "ENTERPRISE":
        return "团队版";
    }
  }
  switch (tier) {
    case "FREE":
      return "Free Public Beta";
    case "EXPORTER":
      return "Starter";
    case "FORWARDER":
      return "Forwarder Pro";
    case "ENTERPRISE":
      return "Team";
  }
}

function fmtLocalTimestamp(iso: string, locale: Locale): string {
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso.slice(0, 19).replace("T", " ");
  try {
    return new Intl.DateTimeFormat(locale === "zh-CN" ? "zh-CN" : "en-GB", {
      year: "numeric",
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    }).format(dt);
  } catch {
    return iso.slice(0, 19).replace("T", " ");
  }
}

function SettingsPageContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { refreshQuota } = useAuth();
  const { locale, t } = useI18n();

  const requestedUpgradeTier = parsePaidTier(searchParams?.get("upgrade_tier"));

  const [quota, setQuota] = useState<QuotaSettingsDTO | null>(null);
  const [wipeLogs, setWipeLogs] = useState<WipeLogEntryDTO[]>([]);
  const [logSearch, setLogSearch] = useState("");
  const [logTriggerFilter, setLogTriggerFilter] = useState<string>("ALL");
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [selectedRetention, setSelectedRetention] = useState<number>(7);
  const [retentionImpact, setRetentionImpact] = useState<RetentionImpactDTO | null>(null);
  const [impactLoading, setImpactLoading] = useState(false);
  const [savingRetention, setSavingRetention] = useState(false);

  // Admin WIPE ALL modal
  const [wipeAllOpen, setWipeAllOpen] = useState(false);
  const [wipeAllPhrase, setWipeAllPhrase] = useState("");
  const [wipeAllAck, setWipeAllAck] = useState(false);
  const [wipeAllBusy, setWipeAllBusy] = useState(false);
  const [wipeAllErr, setWipeAllErr] = useState<string | null>(null);

  // Approval link (Boss-pay) target tier & modal
  const [approvalTier, setApprovalTier] = useState<PaidTier>(requestedUpgradeTier || "EXPORTER");
  const [bossPayOpen, setBossPayOpen] = useState(false);
  const [bossPayBusy, setBossPayBusy] = useState(false);
  const [bossPayData, setBossPayData] = useState<{
    token: string;
    url_path: string;
    target_plan?: string;
    estimated_savings_range: string;
    p0_intercepted_count: number;
    expires_at: string;
  } | null>(null);

  // CN corporate invoice / USD reservation modal
  const [upgradeModalPlan, setUpgradeModalPlan] = useState<string | null>(null);
  const [companyName, setCompanyName] = useState("");
  const [taxId, setTaxId] = useState("");
  const [invoiceType, setInvoiceType] = useState<"VAT_SPECIAL" | "VAT_NORMAL">("VAT_SPECIAL");
  const [contactName, setContactName] = useState("");
  const [contactPhone, setContactPhone] = useState("");
  const [upgradeErr, setUpgradeErr] = useState<string | null>(null);
  const [upgradeReceipt, setUpgradeReceipt] = useState<string | null>(null);
  const [upgradeBusy, setUpgradeBusy] = useState(false);

  const [toast, setToast] = useState<{ msg: string; kind: "success" | "error" } | null>(null);
  const impactReqRef = useRef(0);

  const showToast = useCallback((msg: string, kind: "success" | "error" = "success") => {
    setToast({ msg, kind });
    window.setTimeout(() => setToast((c) => (c?.msg === msg ? null : c)), 3200);
  }, []);

  useEffect(() => {
    if (requestedUpgradeTier) {
      setApprovalTier(requestedUpgradeTier);
    }
  }, [requestedUpgradeTier]);

  const loadData = useCallback(
    async (isInitial = false) => {
      if (isInitial) {
        setLoading(true);
        setLoadError(null);
      }
      try {
        const qRes = await apiFetch<QuotaSettingsDTO>("/api/v1/settings/quota");
        setQuota(qRes);
        setSelectedRetention((prev) => (isInitial ? qRes.retention_days : prev));
        const lp = new URLSearchParams();
        if (logSearch.trim()) lp.set("q", logSearch.trim());
        if (logTriggerFilter !== "ALL") lp.set("trigger_mode", logTriggerFilter);
        const lq = lp.toString() ? `?${lp.toString()}` : "";
        const lRes = await apiFetch<{ items: WipeLogEntryDTO[] }>(
          `/api/v1/settings/wipe-logs${lq}`
        );
        setWipeLogs(lRes.items || []);
        setLoadError(null);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          router.push("/login?redirect=/settings");
          return;
        }
        if (isInitial || !quota) {
          setLoadError(
            err instanceof Error
              ? err.message
              : t("Could not load workspace settings. Please try again.", "加载工作区设置失败，请重试。")
          );
        }
      } finally {
        if (isInitial) setLoading(false);
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [logSearch, logTriggerFilter, router, t]
  );

  useEffect(() => {
    void loadData(quota === null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [logSearch, logTriggerFilter]);

  const isAdmin = quota?.role === "ADMIN";
  const isShortening = quota ? selectedRetention < quota.retention_days : false;
  const retentionDirty = quota ? selectedRetention !== quota.retention_days : false;

  // Fetch exact retention impact count whenever Admin shortens retention period (Screenshot 09)
  useEffect(() => {
    if (!isAdmin || !isShortening) {
      setRetentionImpact(null);
      setImpactLoading(false);
      return;
    }
    const seq = ++impactReqRef.current;
    const controller = new AbortController();
    setImpactLoading(true);
    apiFetch<RetentionImpactDTO>(
      `/api/v1/settings/retention-impact?retention_days=${selectedRetention}`,
      { signal: controller.signal }
    )
      .then((res) => {
        if (seq === impactReqRef.current) {
          setRetentionImpact(res);
          setImpactLoading(false);
        }
      })
      .catch(() => {
        if (seq === impactReqRef.current) {
          setRetentionImpact(null);
          setImpactLoading(false);
        }
      });
    return () => controller.abort();
  }, [isAdmin, isShortening, selectedRetention]);

  // Esc handler for modals: strictly block Esc while WIPE ALL submission is in-flight (C-UI-22)
  useEffect(() => {
    if (!wipeAllOpen && !bossPayOpen && !upgradeModalPlan) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (wipeAllOpen) {
        if (wipeAllBusy) {
          e.preventDefault();
          return;
        }
        setWipeAllOpen(false);
      } else if (bossPayOpen) {
        setBossPayOpen(false);
      } else if (upgradeModalPlan && !upgradeBusy) {
        setUpgradeModalPlan(null);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [wipeAllOpen, wipeAllBusy, bossPayOpen, upgradeModalPlan, upgradeBusy]);

  const handleSaveRetention = async () => {
    if (!isAdmin || !retentionDirty) return;
    setSavingRetention(true);
    try {
      await apiFetch("/api/v1/settings/retention", {
        method: "PATCH",
        body: JSON.stringify({ retention_days: selectedRetention }),
      });
      await loadData();
      void refreshQuota();
      setRetentionImpact(null);
      showToast(t("Retention policy updated", "原件保留与自动删除周期已更新"));
    } catch (err) {
      showToast(
        err instanceof ApiError ? err.message : t("Failed to save policy", "保存策略失败"),
        "error"
      );
    } finally {
      setSavingRetention(false);
    }
  };

  const handleConfirmWipeAll = async () => {
    if (!isAdmin || wipeAllPhrase !== "WIPE ALL" || !wipeAllAck) return;
    setWipeAllBusy(true);
    setWipeAllErr(null);
    // Strictly NON-OPTIMISTIC (C-UI-22)
    try {
      const res = await apiFetch<WipeAllResponseDTO>("/api/v1/settings/wipe-all", {
        method: "POST",
        body: JSON.stringify({ confirm_text: "WIPE ALL", acknowledged: true }),
      });
      clearAllDrafts();
      setWipeAllOpen(false);
      setWipeAllPhrase("");
      setWipeAllAck(false);
      await loadData();
      const skipped = res.skipped_parsing_count ?? 0;
      if (skipped > 0) {
        showToast(
          t(
            `Deleted ${res.wiped_count} shipments; ${skipped} shipment(s) currently processing were skipped. Saved companies intact.`,
            `已删除 ${res.wiped_count} 票原件；另有 ${skipped} 票正在处理中被跳过。常用企业资料完好保留。`
          )
        );
      } else {
        showToast(
          t(
            `Deleted ${res.wiped_count} historical shipments · Saved companies intact`,
            `已完成全量删除（${res.wiped_count} 票）· 常用企业资料完好保留`
          )
        );
      }
    } catch (err) {
      setWipeAllErr(
        err instanceof ApiError ? err.message : t("Workspace deletion failed", "全量删除失败")
      );
    } finally {
      setWipeAllBusy(false);
    }
  };

  const handleCreateBossPay = async () => {
    setBossPayBusy(true);
    try {
      const res = await apiFetch<{
        token: string;
        url_path: string;
        target_plan?: string;
        estimated_savings_range: string;
        p0_intercepted_count: number;
        expires_at: string;
      }>("/api/v1/billing/boss-pay-link", {
        method: "POST",
        body: JSON.stringify({ target_plan: approvalTier }),
      });
      setBossPayData(res);
      setBossPayOpen(true);
    } catch (err) {
      showToast(
        err instanceof ApiError
          ? err.message
          : t("Could not generate approval link", "生成审批链接失败"),
        "error"
      );
    } finally {
      setBossPayBusy(false);
    }
  };

  const handleCopyBossPayLink = async () => {
    if (!bossPayData) return;
    const fullUrl = `${window.location.origin}/pay/${bossPayData.token}`;
    try {
      if (!navigator.clipboard?.writeText) {
        throw new Error("Clipboard unavailable");
      }
      await navigator.clipboard.writeText(fullUrl);
      showToast(t("Approval link copied to clipboard", "套餐审批链接已复制"), "success");
    } catch {
      showToast(
        t("Could not copy automatically — please copy the link below", "自动复制失败，请手动复制下方链接"),
        "error"
      );
    }
  };

  const handleUpgradeSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!upgradeModalPlan || !quota) return;
    setUpgradeErr(null);
    setUpgradeBusy(true);
    try {
      if (quota.billing_region === "CN_CNY") {
        if (!validateCnTaxId(taxId)) {
          setUpgradeErr(
            t(
              "Tax ID must be a valid 18-character Unified Social Credit Code",
              "税号必须为合法的 18 位统一社会信用代码"
            )
          );
          setUpgradeBusy(false);
          return;
        }
        const res = await apiFetch<{ reservation_no: string }>("/api/v1/billing/cn-invoice-request", {
          method: "POST",
          body: JSON.stringify({
            company_name: companyName.trim(),
            tax_id: taxId.trim().toUpperCase(),
            invoice_type: invoiceType,
            plan_code: upgradeModalPlan,
            contact_name: contactName.trim(),
            contact_phone: contactPhone.trim(),
          }),
        });
        setUpgradeReceipt(res.reservation_no);
      } else {
        const res = await apiFetch<{ reservation_no?: string; checkout_url?: string }>(
          "/api/v1/billing/checkout",
          {
            method: "POST",
            body: JSON.stringify({ plan_code: upgradeModalPlan }),
          }
        );
        setUpgradeReceipt(res.reservation_no || res.checkout_url || "CONFIRMED");
      }
    } catch (err) {
      setUpgradeErr(err instanceof ApiError ? err.message : t("Submission failed", "提交失败"));
    } finally {
      setUpgradeBusy(false);
    }
  };

  const selectedRetentionLabelEn = selectedRetention === 1 ? "24 hours" : `${selectedRetention} days`;
  const selectedRetentionLabelZh = selectedRetention === 1 ? "24 小时" : `${selectedRetention} 天`;

  return (
    <AppShell>
      <div className="mx-auto w-full max-w-[1120px] p-4 sm:p-6 space-y-6">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-[var(--fg)]">
            {t("Usage, Plan & Data Privacy", "用量、套餐与原件隐私设置")}
          </h1>
          <p className="text-xs text-[var(--muted)]">
            {t(
              "Billing currency stays locked to your workspace region and never changes when switching UI language.",
              "报价币种按工作区结算地区锁定，切换中英文界面绝不影响计费币种。"
            )}
          </p>
        </div>

        {loadError && !quota ? (
          <div
            data-testid="settings-load-error"
            className="rounded-lg border border-[var(--danger)] bg-[var(--surface)] p-8 text-center space-y-3"
          >
            <AlertTriangle className="mx-auto h-6 w-6 text-[var(--danger)]" aria-hidden="true" />
            <h2 className="text-base font-bold text-[var(--fg)]">
              {t("Could not load workspace settings", "无法加载工作区设置")}
            </h2>
            <p className="text-xs text-[var(--muted)]">{loadError}</p>
            <button
              type="button"
              onClick={() => void loadData(true)}
              className="tdg-btn tdg-btn-primary text-xs"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t("Retry", "重新加载")}</span>
            </button>
          </div>
        ) : loading || !quota ? (
          <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-8 text-center text-sm text-[var(--muted)]">
            {t("Loading workspace settings...", "正在加载工作区用量与隐私策略...")}
          </div>
        ) : (
          <>
            {/* SECTION 1: Usage & Plan */}
            <section className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border-soft)] pb-4">
                <div>
                  <h2 className="text-base font-bold text-[var(--fg)]">
                    {t("1. Usage & Plan", "1. 用量与套餐")} ({quota.period_ym})
                  </h2>
                  <p className="text-xs text-[var(--muted)]">
                    {t("Current Plan:", "当前方案：")}{" "}
                    <strong className="text-[var(--fg)]">
                      {getTierDisplayName(quota.plan_tier, locale)}
                    </strong>{" "}
                    · {t("Billing Region:", "结算地区：")}{" "}
                    <strong className="font-mono-num text-[var(--fg)]">
                      {quota.billing_region} ({quota.currency})
                    </strong>
                  </p>
                </div>

                {/* Request Plan Approval Link (Available to BOTH Member and Admin! S-SEC-12 / P1-24) */}
                <div className="flex flex-wrap items-center gap-2">
                  <label htmlFor="approval-tier-select" className="sr-only">
                    {t("Plan for approval link", "选择审批目标套餐")}
                  </label>
                  <select
                    id="approval-tier-select"
                    data-testid="approval-tier-select"
                    value={approvalTier}
                    onChange={(e) => setApprovalTier(e.target.value as PaidTier)}
                    className="tdg-input w-auto py-1 text-xs"
                  >
                    <option value="EXPORTER">{getTierDisplayName("EXPORTER", locale)}</option>
                    <option value="FORWARDER">{getTierDisplayName("FORWARDER", locale)}</option>
                    <option value="ENTERPRISE">{getTierDisplayName("ENTERPRISE", locale)}</option>
                  </select>
                  <button
                    type="button"
                    disabled={bossPayBusy}
                    onClick={() => void handleCreateBossPay()}
                    data-testid="boss-pay-btn"
                    className="tdg-btn text-xs"
                  >
                    <Link2 className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{t("Request plan approval", "申请套餐审批")}</span>
                  </button>
                </div>
              </div>

              {/* Monthly Usage Cards */}
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="rounded-md border border-[var(--border-soft)] bg-[var(--bg)] p-4 space-y-2">
                  <div className="flex justify-between text-xs">
                    <span className="font-semibold text-[var(--fg-2)]">
                      {t("Shipment Checks", "本月审单票次")}
                    </span>
                    <span className="font-mono-num font-bold text-[var(--fg)]">
                      {quota.audits_used} / {quota.audits_limit}
                      {quota.effective_audit_cap > quota.audits_limit
                        ? t(
                            ` (up to ${quota.effective_audit_cap} with buffer)`,
                            `（含缓冲上限 ${quota.effective_audit_cap}）`
                          )
                        : ""}
                    </span>
                  </div>
                  <div className="h-2 w-full rounded-full bg-[var(--border-soft)] overflow-hidden">
                    <div
                      className="h-full rounded-full"
                      style={{
                        width: `${Math.min(100, quota.usage_pct)}%`,
                        backgroundColor: quota.quota_exhausted
                          ? "var(--danger)"
                          : quota.usage_pct >= 80
                            ? "var(--warn)"
                            : "var(--accent)",
                      }}
                    />
                  </div>
                  {quota.quota_exhausted && (
                    <p className="text-xs font-semibold text-[var(--danger)]">
                      {t(
                        "Quota exhausted (existing shipments still allow free reading rechecks).",
                        "本月审单额度已用完（已有票次仍支持免费修正识别并重核）。"
                      )}
                    </p>
                  )}
                  {!quota.quota_exhausted && quota.in_elastic_buffer && (
                    <p className="text-xs font-semibold text-[var(--warn)]">
                      {t(
                        "In 10% elastic buffer — upgrade soon to avoid interruption.",
                        "已进入 10% 弹性缓冲期，建议尽快升级方案。"
                      )}
                    </p>
                  )}
                  {!quota.quota_exhausted && !quota.in_elastic_buffer && quota.usage_pct >= 80 && (
                    <p className="text-xs font-semibold text-[var(--warn)]">
                      {t("80% quota alert reached.", "已达 80% 用量提醒阈值。")}
                    </p>
                  )}
                </div>

                <div
                  data-testid="ocr-capability-card"
                  className="rounded-md border border-[var(--border-soft)] bg-[var(--bg)] p-4 space-y-2"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold text-[var(--fg-2)]">
                        {t("Document Parsing Coverage", "文档识别能力")}
                      </span>
                      {quota.l2_available && (
                        <span
                          data-testid="l2-ocr-status-badge"
                          className="rounded-full px-2 py-0.5 text-[11px] font-semibold tdg-badge-success"
                        >
                          {t("Scanned & Photo OCR Active", "L2 视觉 OCR 已就绪")}
                        </span>
                      )}
                    </div>
                    {quota.l2_available ? (
                      <span className="font-mono-num font-bold text-[var(--fg)]">
                        {quota.l2_pages_used} / {quota.l2_pages_limit} {t("OCR pages", "页 OCR")}
                      </span>
                    ) : (
                      <span className="rounded-full px-2 py-0.5 text-[11px] font-semibold tdg-badge-success">
                        {t("Electronic included", "电子单据已包含")}
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-[var(--muted)]">
                    {quota.l2_available
                      ? t(
                          `Electronic PDF & Excel checks included. Scanned PDF & phone photo (JPG/PNG) Vision OCR is active when authorized${quota.l2_engine ? ` (${quota.l2_engine})` : ""}.`,
                          `电子 PDF 与 Excel 核对已包含；扫描件 PDF 与手机拍照单据（JPG/PNG）视觉 OCR 已就绪，仅在授权时扣页${quota.l2_engine ? `（引擎：${quota.l2_engine}）` : ""}。`
                        )
                      : t(
                          "Electronic PDF & Excel included · Scanned OCR coming soon",
                          "电子 PDF 与 Excel 核对已包含 · 扫描件 OCR 即将上线"
                        )}
                  </p>
                </div>
              </div>

              {/* Subscription Plans */}
              <div className="space-y-3 pt-1">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-bold text-[var(--fg)]">
                    {t("Available Plans", "可选套餐方案")} ({quota.currency})
                  </h3>
                  {!isAdmin && (
                    <span className="text-xs text-[var(--muted)]">
                      {t(
                        "Only Workspace Admins can initiate plan upgrades. Members can generate an approval link above.",
                        "仅工作区管理员可提交升级或开票预约；普通成员可通过上方按钮生成审批链接转发负责人。"
                      )}
                    </span>
                  )}
                </div>

                {requestedUpgradeTier && (
                  <div
                    data-testid="requested-tier-banner"
                    className="rounded-md border border-[var(--accent)] bg-[var(--bg)] px-3.5 py-2 text-xs text-[var(--fg)]"
                  >
                    {t(
                      `Requested plan from approval link: ${getTierDisplayName(requestedUpgradeTier, locale)}. Review details below to continue.`,
                      `来自套餐审批链接的推荐方案：${getTierDisplayName(requestedUpgradeTier, locale)}，请在下方核对并继续。`
                    )}
                  </div>
                )}

                <div className="grid gap-3 md:grid-cols-3" data-testid="settings-plans-grid">
                  {quota.plans
                    .filter((p) => p.tier !== "FREE")
                    .map((p) => {
                      const isRequested = requestedUpgradeTier === p.tier;
                      const isCurrent = quota.plan_tier === p.tier;
                      return (
                        <div
                          key={p.tier}
                          data-testid={`plan-card-${p.tier}`}
                          className={`rounded-md border p-4 space-y-3 ${
                            isRequested
                              ? "border-2 border-[var(--accent)] bg-[var(--surface)]"
                              : "border-[var(--border)] bg-[var(--bg)]"
                          }`}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div>
                              <p className="text-sm font-bold text-[var(--fg)]">
                                {getTierDisplayName(p.tier, locale)}
                              </p>
                              <p className="mt-1 text-2xl font-bold font-mono-num text-[var(--fg)]">
                                {p.currency === "USD" ? `$${p.monthly_price}` : `¥${p.monthly_price}`}
                                <span className="text-xs font-normal text-[var(--muted)]">
                                  {t(" / mo", " / 月")}
                                </span>
                              </p>
                            </div>
                            {isRequested && (
                              <span className="rounded-full bg-[var(--accent)] px-2 py-0.5 text-[10px] font-semibold text-white whitespace-nowrap">
                                {t("Requested", "审批指定")}
                              </span>
                            )}
                          </div>
                          <p className="text-xs text-[var(--fg-2)]">
                            {quota.l2_available
                              ? `${p.audits_limit} ${t("shipments", "票")} · ${p.l2_pages_limit} ${t("OCR pages", "页扫描/拍照 OCR")} · ${p.seats_limit} ${t("seats", "席位")}`
                              : `${p.audits_limit} ${t("shipments", "票")} · ${p.seats_limit} ${t("seats", "席位")} · ${t("Electronic PDF & Excel", "电子 PDF 与 Excel")}`}
                          </p>
                          <button
                            type="button"
                            disabled={!isAdmin || isCurrent}
                            onClick={() => {
                              setUpgradeModalPlan(p.plan_code);
                              setUpgradeErr(null);
                              setUpgradeReceipt(null);
                            }}
                            className={`tdg-btn w-full text-xs ${
                              isRequested ? "tdg-btn-primary" : ""
                            }`}
                          >
                            {isCurrent
                              ? t("Current Plan", "当前方案")
                              : quota.billing_region === "CN_CNY"
                                ? t("Request Corporate VAT Invoice", "预约对公开票开通")
                                : quota.checkout_mode === "reservation"
                                  ? t("Reserve Upgrade", "预约升级开通")
                                  : t("Upgrade Now", "立即升级")}
                          </button>
                        </div>
                      );
                    })}
                </div>
              </div>
            </section>

            {/* SECTION 2: Data Retention */}
            <section className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 space-y-4">
              <div className="flex items-center gap-2">
                <ShieldCheck className="h-5 w-5 text-[var(--accent)]" aria-hidden="true" />
                <div>
                  <h2 className="text-base font-bold text-[var(--fg)]">
                    {t("2. Data Retention", "2. 原件保留与自动删除")}
                  </h2>
                  <p className="text-xs text-[var(--muted)]">
                    {t(
                      "Choose how long uploaded original files are kept before scheduled deletion. Saved companies and HS codes are never affected.",
                      "设置上传原件的默认保留时长，到期后将按策略自动清理原件与商业明文；常用企业资料不受影响。"
                    )}
                  </p>
                </div>
              </div>

              <div
                className="grid grid-cols-2 sm:grid-cols-4 gap-2"
                role="radiogroup"
                aria-label={t("Retention period", "原件保留周期")}
              >
                {(
                  [
                    [1, t("24 Hours", "24 小时")],
                    [7, t("7 Days (Default)", "7 天（默认）")],
                    [30, t("30 Days", "30 天")],
                    [60, t("60 Days", "60 天")],
                  ] as const
                ).map(([days, lbl]) => (
                  <label
                    key={days}
                    className={`flex items-center gap-2 rounded-md border p-3 text-xs font-semibold ${
                      selectedRetention === days
                        ? "border-[var(--accent)] bg-[var(--bg)] text-[var(--accent)]"
                        : "border-[var(--border)] bg-[var(--surface)] text-[var(--fg-2)]"
                    } ${!isAdmin ? "opacity-60 cursor-not-allowed" : "cursor-pointer"}`}
                  >
                    <input
                      type="radio"
                      name="retention-days"
                      disabled={!isAdmin}
                      checked={selectedRetention === days}
                      onChange={() => setSelectedRetention(days)}
                    />
                    <span>{lbl}</span>
                  </label>
                ))}
              </div>

              {isShortening && isAdmin && (
                <div
                  data-testid="retention-impact-warning"
                  className="flex items-start gap-2 rounded border border-[var(--warn)] bg-amber-50 px-3 py-2.5 text-xs text-[var(--warn)]"
                >
                  <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
                  <span>
                    {impactLoading
                      ? t(
                          "Shortening retention recalculates expiration timestamps — checking affected shipments...",
                          "缩短留存周期会重算到期时间，正在统计受影响的现存票次..."
                        )
                      : retentionImpact
                        ? t(
                            `Changing retention to ${selectedRetentionLabelEn} recalculates expiration timestamps and will make ${retentionImpact.eligible_immediately_count} existing shipment(s) eligible for deletion (out of ${retentionImpact.total_active_audits} active).`,
                            `将保留周期缩短为 ${selectedRetentionLabelZh} 会重算到期时间，现有 ${retentionImpact.total_active_audits} 票中将有 ${retentionImpact.eligible_immediately_count} 票立即符合删除条件。`
                          )
                        : t(
                            "Shortening retention recalculates expiration timestamps for all existing non-wiped shipments.",
                            "缩短留存周期将立即重算工作区现存未删除票次的到期时间。"
                          )}
                  </span>
                </div>
              )}

              <div className="pt-1">
                <button
                  type="button"
                  disabled={!isAdmin || !retentionDirty || savingRetention}
                  onClick={() => void handleSaveRetention()}
                  data-testid="save-retention-btn"
                  className="tdg-btn tdg-btn-primary text-xs"
                >
                  {savingRetention
                    ? t("Saving...", "保存中...")
                    : t("Save Retention Policy", "保存保留策略")}
                </button>
              </div>
            </section>

            {/* SECTION 3: Deletion Receipts */}
            <section className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-base font-bold text-[var(--fg)]">
                    {t("3. Deletion Receipts (180 Days)", "3. 删除存证记录（保留 180 天）")}
                  </h2>
                  <p className="text-xs text-[var(--muted)]">
                    {t(
                      "Desensitized SHA-256 document fingerprints and deletion timestamps.",
                      "记录脱敏后的原件 SHA-256 指纹与删除时间。"
                    )}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {(
                    [
                      ["ALL", t("All", "全部")],
                      ["MANUAL_SINGLE", t("Manual Single", "单票删除")],
                      ["MANUAL_ALL", t("Admin Bulk Delete", "管理员全量删除")],
                      ["SCHEDULED_TTL", t("Scheduled TTL", "到期自动删除")],
                    ] as const
                  ).map(([val, lbl]) => (
                    <button
                      key={val}
                      type="button"
                      onClick={() => setLogTriggerFilter(val)}
                      className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
                        logTriggerFilter === val
                          ? "border-[var(--accent)] bg-[var(--accent)] text-white"
                          : "border-[var(--border)] bg-[var(--surface)] text-[var(--fg-2)]"
                      }`}
                    >
                      {lbl}
                    </button>
                  ))}
                  <input
                    type="search"
                    aria-label={t("Search deletion receipts by audit ID or SHA-256", "按票次 ID 或 SHA-256 检索存证")}
                    value={logSearch}
                    onChange={(e) => setLogSearch(e.target.value)}
                    placeholder={t("Filter by ID or SHA-256 prefix...", "按票次 ID 或指纹前缀检索...")}
                    className="tdg-input w-full sm:w-56 py-1 text-xs"
                  />
                </div>
              </div>

              <div className="overflow-x-auto rounded border border-[var(--border-soft)]">
                <table className="w-full border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-[var(--border)] bg-[var(--surface-warm)] text-[var(--fg-2)]">
                      <th className="px-3 py-2 font-semibold">{t("Deleted At", "删除时间")}</th>
                      <th className="px-3 py-2 font-semibold">{t("Trigger", "触发方式")}</th>
                      <th className="px-3 py-2 font-semibold">{t("Shipment ID", "票次 ID")}</th>
                      <th className="px-3 py-2 font-semibold">{t("SHA-256 Fingerprints", "原件 SHA-256 指纹")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {wipeLogs.length === 0 ? (
                      <tr>
                        <td colSpan={4} className="px-3 py-6 text-center text-[var(--muted)]">
                          {t("No deletion receipts recorded yet.", "暂无删除存证记录。")}
                        </td>
                      </tr>
                    ) : (
                      wipeLogs.map((row) => (
                        <tr key={row.id} className="border-b border-[var(--border-soft)] font-mono-num">
                          <td className="px-3 py-2.5 text-[var(--fg-2)] whitespace-nowrap">
                            {fmtLocalTimestamp(row.wiped_at, locale)}
                          </td>
                          <td className="px-3 py-2.5 font-semibold text-[var(--accent)] whitespace-nowrap">
                            {row.trigger_mode}
                          </td>
                          <td className="px-3 py-2.5 text-[var(--fg)]">{row.audit_id.slice(0, 8)}</td>
                          <td className="px-3 py-2.5 text-[11px] text-[var(--muted)]">
                            {row.document_hashes
                              .map((h) => `${h.doc_type}:${h.sha256_hash.slice(0, 12)}…`)
                              .join(" · ") || "—"}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </section>

            {/* SEPARATE DANGER ZONE CARD (Admin ONLY — strictly omitted from DOM for MEMBER! C-UI-23) */}
            {isAdmin && (
              <section
                data-testid="settings-danger-zone"
                className="rounded-lg border border-[var(--danger)]/60 bg-[var(--surface)] p-5 space-y-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex items-center gap-2 text-[var(--danger)]">
                      <ShieldAlert className="h-4 w-4 shrink-0" aria-hidden="true" />
                      <h2 className="text-sm font-bold">
                        {t("Danger Zone · Workspace-Wide Original Deletion", "高危操作区 · 删除工作区全部原件")}
                      </h2>
                    </div>
                    <p className="text-xs text-[var(--fg-2)]">
                      {t(
                        "Immediately delete original files and extracted commercial details across all completed shipments in this workspace. Shipments currently processing will be skipped; saved companies and HS codes remain intact.",
                        "立即删除本工作区所有已完成票次的原件与商业明文。正在处理中的票次将被跳过，常用企业抬头与 HS 编码不受影响。"
                      )}
                    </p>
                  </div>

                  <button
                    type="button"
                    onClick={() => {
                      setWipeAllPhrase("");
                      setWipeAllAck(false);
                      setWipeAllErr(null);
                      setWipeAllOpen(true);
                    }}
                    data-testid="open-wipe-all-btn"
                    className="tdg-btn tdg-btn-danger-outline text-xs shrink-0"
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{t("Delete all workspace originals", "删除工作区全部历史原件")}</span>
                  </button>
                </div>
              </section>
            )}
          </>
        )}
      </div>

      {/* Admin WIPE ALL Modal (Backdrop click strictly blocked; exact "WIPE ALL" match!) */}
      {wipeAllOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 p-4"
          onClick={(e) => e.stopPropagation()}
        >
          <div
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="wipe-all-title"
            className="w-full max-w-md rounded-lg border border-[var(--danger)] bg-[var(--surface)] p-5 shadow-xl space-y-4"
          >
            <div className="flex items-center gap-2 text-[var(--danger)]">
              <ShieldAlert className="h-5 w-5" aria-hidden="true" />
              <h2 id="wipe-all-title" className="text-base font-bold">
                {t("Confirm Workspace-Wide Original Deletion", "确认删除本工作区全部历史原件")}
              </h2>
            </div>
            <p className="text-xs text-[var(--fg-2)]">
              {t(
                "All completed shipment originals and extracted commercial details will be deleted. Any shipments currently processing will be skipped and reported back. Saved companies and HS codes are preserved.",
                "将立即删除所有已完成票次的磁盘原件并清空单价、客户地址明文；正在处理中的票次会被跳过并如实汇报；常用企业抬头与 HS 编码完好保留。"
              )}
            </p>
            <div>
              <label
                htmlFor="wipe-all-input"
                className="mb-1 block text-xs font-semibold text-[var(--fg-2)]"
              >
                {t(
                  'Type exact phrase "WIPE ALL" to unlock',
                  '请精确输入大写口令 "WIPE ALL" 以解锁确认按钮'
                )}
              </label>
              <input
                id="wipe-all-input"
                type="text"
                value={wipeAllPhrase}
                onChange={(e) => setWipeAllPhrase(e.target.value)}
                data-testid="wipe-all-phrase-input"
                className="tdg-input font-mono-num text-xs"
              />
            </div>
            <label className="flex items-center gap-2 text-xs cursor-pointer">
              <input
                type="checkbox"
                checked={wipeAllAck}
                onChange={(e) => setWipeAllAck(e.target.checked)}
              />
              <span>
                {t(
                  "I understand this deletion is permanent and irreversible.",
                  "我已知晓此批量删除永久不可撤销。"
                )}
              </span>
            </label>
            {wipeAllErr && (
              <p role="alert" className="text-xs font-semibold text-[var(--danger)]">
                {wipeAllErr}
              </p>
            )}
            <div className="flex justify-end gap-2">
              <button
                type="button"
                disabled={wipeAllBusy}
                onClick={() => setWipeAllOpen(false)}
                className="tdg-btn text-xs"
              >
                {t("Cancel", "取消")}
              </button>
              <button
                type="button"
                disabled={wipeAllPhrase !== "WIPE ALL" || !wipeAllAck || wipeAllBusy}
                onClick={() => void handleConfirmWipeAll()}
                data-testid="confirm-wipe-all-btn"
                className="tdg-btn tdg-btn-danger text-xs"
              >
                {wipeAllBusy
                  ? t("Deleting All...", "批量删除中...")
                  : t("Confirm Delete All Originals", "确认删除全部原件")}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Plan Approval Link Modal (Desensitized, P1-24) */}
      {bossPayOpen && bossPayData && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
          onClick={() => setBossPayOpen(false)}
        >
          <div
            role="dialog"
            aria-modal="true"
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 shadow-xl space-y-4"
          >
            <h2 className="text-base font-bold text-[var(--fg)]">
              {t("Plan Approval Link (Valid 7 Days)", "套餐审批脱敏链接（7 天有效）")}
            </h2>
            <p className="text-xs text-[var(--fg-2)]">
              {t(
                "No filenames, buyer names, or invoice prices are included—only the requested plan and aggregate issue count.",
                "链接不包含任何客户名、商品单价或原件文件名，仅展示申请方案与累计发现差异统计。"
              )}
            </p>
            <div className="rounded border border-[var(--border-soft)] bg-[var(--bg)] p-3 text-xs font-mono-num space-y-1.5">
              <div>
                <span className="text-[var(--muted)]">{t("Requested plan:", "申请套餐：")} </span>
                <span className="font-bold text-[var(--fg)]">
                  {getTierDisplayName((bossPayData.target_plan as PlanTier) || approvalTier, locale)}
                </span>
              </div>
              <div>
                <span className="text-[var(--muted)]">{t("Critical issues found:", "累计发现重要差异：")} </span>
                <span>{bossPayData.p0_intercepted_count}</span>
              </div>
              {bossPayData.p0_intercepted_count > 0 && (
                <div>
                  <span className="text-[var(--muted)]">{t("Reference estimate:", "行业参考估算：")} </span>
                  <span>{bossPayData.estimated_savings_range}</span>
                </div>
              )}
              <div className="break-all text-[var(--accent)] pt-1 border-t border-[var(--border-soft)]">
                {`/pay/${bossPayData.token}`}
              </div>
            </div>
            <p className="text-[11px] text-[var(--muted)]">
              {t(
                "* Estimates are industry-benchmark illustrations only and not a financial or legal guarantee.",
                "* 估算区间仅作行业费用参考，不构成财务或法律承诺。"
              )}
            </p>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setBossPayOpen(false)} className="tdg-btn text-xs">
                {t("Close", "关闭")}
              </button>
              <button
                type="button"
                onClick={() => void handleCopyBossPayLink()}
                className="tdg-btn tdg-btn-primary text-xs"
              >
                <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("Copy Link", "复制链接")}</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Upgrade Reservation / CN Corporate VAT Invoice Modal (100% Bilingual Localized) */}
      {upgradeModalPlan && quota && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
          onClick={() => !upgradeBusy && setUpgradeModalPlan(null)}
        >
          <div
            role="dialog"
            aria-modal="true"
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 shadow-xl space-y-4"
          >
            <h2 className="text-base font-bold text-[var(--fg)]">
              {quota.billing_region === "CN_CNY"
                ? t("Corporate VAT Invoice Reservation", "国内对公开票升级预约")
                : t("Plan Upgrade Reservation", "套餐升级预约")}
              {" · "}
              <span className="font-mono-num text-[var(--accent)]">{upgradeModalPlan}</span>
            </h2>

            {upgradeReceipt ? (
              <div className="rounded border border-[var(--success)] bg-emerald-50 p-3 text-xs space-y-1">
                <p className="font-bold text-[var(--success)]">
                  {t("Request Recorded", "预约登记成功")}
                </p>
                <p className="font-mono-num break-all">{upgradeReceipt}</p>
              </div>
            ) : (
              <form onSubmit={handleUpgradeSubmit} className="space-y-3 text-xs">
                {quota.billing_region === "CN_CNY" ? (
                  <>
                    <div>
                      <label htmlFor="cn-company" className="mb-1 block font-semibold">
                        {t("Company Legal Name", "企业全称")}
                      </label>
                      <input
                        id="cn-company"
                        required
                        value={companyName}
                        onChange={(e) => setCompanyName(e.target.value)}
                        className="tdg-input text-xs"
                      />
                    </div>
                    <div>
                      <label htmlFor="cn-tax" className="mb-1 block font-semibold">
                        {t("18-Digit Unified Social Credit Code (Tax ID)", "18 位统一社会信用代码（税号）")}
                      </label>
                      <input
                        id="cn-tax"
                        required
                        value={taxId}
                        onChange={(e) => setTaxId(e.target.value)}
                        placeholder="91330200MA2812345X"
                        className="tdg-input text-xs font-mono-num"
                      />
                    </div>
                    <div>
                      <label htmlFor="cn-inv-type" className="mb-1 block font-semibold">
                        {t("Invoice Type", "发票类型")}
                      </label>
                      <select
                        id="cn-inv-type"
                        value={invoiceType}
                        onChange={(e) =>
                          setInvoiceType(e.target.value as "VAT_SPECIAL" | "VAT_NORMAL")
                        }
                        className="tdg-input text-xs"
                      >
                        <option value="VAT_SPECIAL">{t("VAT Special Invoice", "增值税专用发票")}</option>
                        <option value="VAT_NORMAL">{t("VAT Normal Invoice", "增值税普通发票")}</option>
                      </select>
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label htmlFor="cn-contact" className="mb-1 block font-semibold">
                          {t("Contact Name", "联系人")}
                        </label>
                        <input
                          id="cn-contact"
                          required
                          value={contactName}
                          onChange={(e) => setContactName(e.target.value)}
                          className="tdg-input text-xs"
                        />
                      </div>
                      <div>
                        <label htmlFor="cn-phone" className="mb-1 block font-semibold">
                          {t("Contact Phone", "联系电话")}
                        </label>
                        <input
                          id="cn-phone"
                          required
                          value={contactPhone}
                          onChange={(e) => setContactPhone(e.target.value)}
                          className="tdg-input text-xs"
                        />
                      </div>
                    </div>
                  </>
                ) : (
                  <p className="text-[var(--fg-2)]">
                    {t(
                      "Online checkout is currently in reservation mode. Submit below to record your plan upgrade request and receive a confirmation number.",
                      "当前处于升级预约模式，点击下方提交即可记录您的套餐升级申请并获取预约编号。"
                    )}
                  </p>
                )}

                {upgradeErr && (
                  <p role="alert" className="font-semibold text-[var(--danger)]">
                    {upgradeErr}
                  </p>
                )}

                <div className="flex justify-end gap-2 pt-2">
                  <button
                    type="button"
                    disabled={upgradeBusy}
                    onClick={() => setUpgradeModalPlan(null)}
                    className="tdg-btn text-xs"
                  >
                    {t("Cancel", "取消")}
                  </button>
                  <button
                    type="submit"
                    disabled={upgradeBusy}
                    className="tdg-btn tdg-btn-primary text-xs"
                  >
                    {upgradeBusy ? t("Submitting...", "提交中...") : t("Submit Request", "确认提交")}
                  </button>
                </div>
              </form>
            )}
          </div>
        </div>
      )}

      {toast && (
        <div
          role="status"
          aria-live="polite"
          className={`fixed bottom-4 right-4 z-50 flex items-center gap-2 rounded-md border bg-[var(--surface)] px-4 py-2.5 text-xs font-semibold shadow-lg ${
            toast.kind === "error" ? "border-[var(--danger)]" : "border-[var(--accent)]"
          }`}
        >
          {toast.kind === "error" ? (
            <AlertCircle className="h-4 w-4 text-[var(--danger)]" aria-hidden="true" />
          ) : (
            <Check className="h-4 w-4 text-[var(--success)]" aria-hidden="true" />
          )}
          <span>{toast.msg}</span>
        </div>
      )}
    </AppShell>
  );
}

export default function SettingsPage() {
  return (
    <Suspense fallback={null}>
      <SettingsPageContent />
    </Suspense>
  );
}
