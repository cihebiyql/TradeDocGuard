"use client";

import React, { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { AlertTriangle, Check, Copy, Link2, ShieldAlert, ShieldCheck, Trash2 } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { apiFetch, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/authContext";
import { useI18n } from "@/lib/i18n";
import { validateCnTaxId } from "@/lib/validators";
import type { QuotaSettingsDTO, WipeLogEntryDTO } from "@/lib/types";

export default function SettingsPage() {
  const router = useRouter();
  const { refreshQuota } = useAuth();
  const { t } = useI18n();

  const [quota, setQuota] = useState<QuotaSettingsDTO | null>(null);
  const [wipeLogs, setWipeLogs] = useState<WipeLogEntryDTO[]>([]);
  const [logSearch, setLogSearch] = useState("");
  const [logTriggerFilter, setLogTriggerFilter] = useState<string>("ALL");
  const [loading, setLoading] = useState(true);

  const [selectedRetention, setSelectedRetention] = useState<number>(7);
  const [savingRetention, setSavingRetention] = useState(false);

  // Admin WIPE ALL modal
  const [wipeAllOpen, setWipeAllOpen] = useState(false);
  const [wipeAllPhrase, setWipeAllPhrase] = useState("");
  const [wipeAllAck, setWipeAllAck] = useState(false);
  const [wipeAllBusy, setWipeAllBusy] = useState(false);
  const [wipeAllErr, setWipeAllErr] = useState<string | null>(null);

  // Boss-pay modal
  const [bossPayOpen, setBossPayOpen] = useState(false);
  const [bossPayData, setBossPayData] = useState<{
    token: string;
    url_path: string;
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

  const [toast, setToast] = useState<string | null>(null);

  const showToast = (msg: string) => {
    setToast(msg);
    window.setTimeout(() => setToast((c) => (c === msg ? null : c)), 2500);
  };

  const loadData = useCallback(async (isInitial = false) => {
    if (isInitial) setLoading(true);
    try {
      const qRes = await apiFetch<QuotaSettingsDTO>("/api/v1/settings/quota");
      setQuota(qRes);
      setSelectedRetention((prev) => (isInitial ? qRes.retention_days : prev));
      const lp = new URLSearchParams();
      if (logSearch.trim()) lp.set("q", logSearch.trim());
      if (logTriggerFilter !== "ALL") lp.set("trigger_mode", logTriggerFilter);
      const lq = lp.toString() ? `?${lp.toString()}` : "";
      const lRes = await apiFetch<{ items: WipeLogEntryDTO[] }>(`/api/v1/settings/wipe-logs${lq}`);
      setWipeLogs(lRes.items);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.push("/login?redirect=/settings");
      }
    } finally {
      if (isInitial) setLoading(false);
    }
  }, [logSearch, logTriggerFilter, router]);

  useEffect(() => {
    void loadData(quota === null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [logSearch, logTriggerFilter]);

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

  const isAdmin = quota?.role === "ADMIN";
  const isShortening = quota ? selectedRetention < quota.retention_days : false;
  const retentionDirty = quota ? selectedRetention !== quota.retention_days : false;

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
      showToast(t("Auto-wipe retention policy updated", "默认原件自动擦除周期已更新"));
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
      const res = await apiFetch<{ wiped_count: number }>("/api/v1/settings/wipe-all", {
        method: "POST",
        body: JSON.stringify({ confirm_text: "WIPE ALL", acknowledged: true }),
      });
      setWipeAllOpen(false);
      setWipeAllPhrase("");
      setWipeAllAck(false);
      await loadData();
      showToast(t(`Wiped ${res.wiped_count} historical audits · Masters intact`, `已完成全量擦除（${res.wiped_count} 票）· 主数据完好保留`));
    } catch (err) {
      setWipeAllErr(err instanceof ApiError ? err.message : t("Wipe-all failed", "全量擦除失败"));
    } finally {
      setWipeAllBusy(false);
    }
  };

  const handleCreateBossPay = async () => {
    const res = await apiFetch<{
      token: string;
      url_path: string;
      estimated_savings_range: string;
      p0_intercepted_count: number;
      expires_at: string;
    }>("/api/v1/billing/boss-pay-link", {
      method: "POST",
      body: JSON.stringify({ target_plan: "EXPORTER" }),
    });
    setBossPayData(res);
    setBossPayOpen(true);
  };

  const handleUpgradeSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!upgradeModalPlan || !quota) return;
    setUpgradeErr(null);
    setUpgradeBusy(true);
    try {
      if (quota.billing_region === "CN_CNY") {
        if (!validateCnTaxId(taxId)) {
          setUpgradeErr(t("Tax ID must be a valid 18-character Unified Social Credit Code", "税号必须为合法 18 位统一社会信用代码"));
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
        const res = await apiFetch<{ reservation_no?: string; checkout_url?: string }>("/api/v1/billing/checkout", {
          method: "POST",
          body: JSON.stringify({ plan_code: upgradeModalPlan }),
        });
        setUpgradeReceipt(res.reservation_no || res.checkout_url || "CONFIRMED");
      }
    } catch (err) {
      setUpgradeErr(err instanceof ApiError ? err.message : t("Submission failed", "提交失败"));
    } finally {
      setUpgradeBusy(false);
    }
  };

  return (
    <AppShell>
      <div className="mx-auto max-w-[1120px] p-6 space-y-6">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-[var(--fg)]">
            {t("Quota, Billing & Data Privacy Settings", "配额、计费与原件隐私设置")}
          </h1>
          <p className="text-xs text-[var(--muted)]">
            {t(
              "Billing currency is locked to your workspace region and never changes when switching EN / 中文 UI.",
              "报价币种按工作区结算区锁定，切换中英文界面绝不串价。"
            )}
          </p>
        </div>

        {!quota ? (
          <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-8 text-center text-sm text-[var(--muted)]">
            {t("Loading workspace settings...", "加载工作区配额与隐私策略...")}
          </div>
        ) : (
          <>
            {/* Section 1: Monthly Quota & Elastic Buffer */}
            <section className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-base font-bold text-[var(--fg)]">
                    {t("Monthly Audit Quota", "月度审单配额与 L2 页额")} ({quota.period_ym})
                  </h2>
                  <p className="text-xs text-[var(--muted)]">
                    {t("Current Plan:", "当前套餐：")}{" "}
                    <strong className="text-[var(--fg)]">{quota.plan_tier}</strong> ·{" "}
                    {t("Billing Region:", "结算区：")}{" "}
                    <strong className="font-mono-num text-[var(--fg)]">
                      {quota.billing_region} ({quota.currency})
                    </strong>
                  </p>
                </div>

                {/* Boss-Pay Link: Available to BOTH Member and Admin! (S-SEC-12 / C-UI-23) */}
                <button
                  type="button"
                  onClick={() => void handleCreateBossPay()}
                  data-testid="boss-pay-btn"
                  className="tdg-btn text-xs"
                >
                  <Link2 className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{t("Generate Boss-Pay Link (Desensitized)", "生成转发老板代付链接")}</span>
                </button>
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <div className="rounded-md border border-[var(--border-soft)] bg-[var(--bg)] p-4 space-y-2">
                  <div className="flex justify-between text-xs">
                    <span className="font-semibold text-[var(--fg-2)]">{t("Shipment Audits", "审单票次")}</span>
                    <span className="font-mono-num font-bold text-[var(--fg)]">
                      {quota.audits_used} / {quota.audits_limit}
                      {quota.effective_audit_cap > quota.audits_limit
                        ? ` (max ${quota.effective_audit_cap} w/ 10% buffer)`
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
                      {t("Quota exhausted (existing audits still allow free parser re-runs).", "本月额度已耗尽（已有票次仍支持免费解析纠偏重跑）。")}
                    </p>
                  )}
                  {!quota.quota_exhausted && quota.in_elastic_buffer && (
                    <p className="text-xs font-semibold text-[var(--warn)]">
                      {t("In 10% elastic buffer — upgrade soon to avoid interruption.", "已进入 10% 弹性缓冲期，建议尽快升级套餐。")}
                    </p>
                  )}
                  {!quota.quota_exhausted && !quota.in_elastic_buffer && quota.usage_pct >= 80 && (
                    <p className="text-xs font-semibold text-[var(--warn)]">
                      {t("80% quota alert reached.", "已触发 80% 额度预警。")}
                    </p>
                  )}
                </div>

                <div className="rounded-md border border-[var(--border-soft)] bg-[var(--bg)] p-4 space-y-2">
                  <div className="flex justify-between text-xs">
                    <span className="font-semibold text-[var(--fg-2)]">{t("L2 Scanned OCR Pages", "L2 扫描兜底页额")}</span>
                    <span className="font-mono-num font-bold text-[var(--fg)]">
                      {quota.l2_pages_used} / {quota.l2_pages_limit}
                    </span>
                  </div>
                  <p className="text-xs text-[var(--muted)]">
                    {quota.l2_available
                      ? t("L2 opt-in OCR fallback active.", "L2 视觉兜底通道已就绪（仅勾选授权后扣页）。")
                      : t("L1 deterministic engine 100% available offline; L2 OCR disabled in current env.", "核心 L1 确定性审单 100% 离线可用；当前环境未启用外部 L2 视觉兜底。")}
                  </p>
                </div>
              </div>
            </section>

            {/* Section 2: Billing Region Locked Plans */}
            <section className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-base font-bold text-[var(--fg)]">
                  {t("Subscription Plans", "套餐与升级方案")} ({quota.currency})
                </h2>
                {!isAdmin && (
                  <span className="text-xs text-[var(--muted)]">
                    {t("Only Workspace Admins can initiate plan upgrades.", "仅工作区管理员可发起套餐升级或对公开票预约。")}
                  </span>
                )}
              </div>

              <div className="grid gap-3 md:grid-cols-3" data-testid="settings-plans-grid">
                {quota.plans
                  .filter((p) => p.tier !== "FREE")
                  .map((p) => (
                    <div key={p.tier} className="rounded-md border border-[var(--border)] bg-[var(--bg)] p-4 space-y-3">
                      <div>
                        <p className="text-sm font-bold text-[var(--fg)]">{p.tier}</p>
                        <p className="mt-1 text-2xl font-bold font-mono-num text-[var(--fg)]">
                          {p.currency === "USD" ? `$${p.monthly_price}` : `¥${p.monthly_price}`}
                          <span className="text-xs font-normal text-[var(--muted)]"> / mo</span>
                        </p>
                      </div>
                      <p className="text-xs text-[var(--fg-2)]">
                        {p.audits_limit} {t("audits", "票")} · {p.l2_pages_limit} L2 {t("pages", "页")} · {p.seats_limit} {t("seats", "席位")}
                      </p>
                      <button
                        type="button"
                        disabled={!isAdmin || quota.plan_tier === p.tier}
                        onClick={() => {
                          setUpgradeModalPlan(p.plan_code);
                          setUpgradeErr(null);
                          setUpgradeReceipt(null);
                        }}
                        className={`tdg-btn w-full text-xs ${p.tier === "FORWARDER" ? "tdg-btn-primary" : ""}`}
                      >
                        {quota.plan_tier === p.tier
                          ? t("Current Plan", "当前方案")
                          : quota.billing_region === "CN_CNY"
                            ? t("Request Corporate VAT Invoice", "预约对公开票开通")
                            : quota.checkout_mode === "reservation"
                              ? t("Reserve Upgrade", "预约升级开通")
                              : t("Upgrade Now", "立即升级")}
                      </button>
                    </div>
                  ))}
              </div>
            </section>

            {/* Section 3: Auto-Wipe Retention & Admin WIPE ALL (Role Isolated C-UI-23) */}
            <section className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 space-y-4">
              <div className="flex items-center gap-2">
                <ShieldCheck className="h-5 w-5 text-[var(--accent)]" aria-hidden="true" />
                <h2 className="text-base font-bold text-[var(--fg)]">
                  {t("Original Document Auto-Wipe Policy", "原件自动擦除周期与隐私治理")}
                </h2>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2" role="radiogroup" aria-label={t("Retention period", "自动擦除周期")}>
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
                <div className="flex items-center gap-2 rounded border border-[var(--warn)] bg-amber-50 px-3 py-2 text-xs text-[var(--warn)]">
                  <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>
                    {t(
                      "Shortening retention recalculates expiration timestamps for all existing non-wiped shipments.",
                      "缩短留存周期将立即重算工作区现存未擦除票次的到期时间。"
                    )}
                  </span>
                </div>
              )}

              <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                <button
                  type="button"
                  disabled={!isAdmin || !retentionDirty || savingRetention}
                  onClick={() => void handleSaveRetention()}
                  data-testid="save-retention-btn"
                  className="tdg-btn tdg-btn-primary text-xs"
                >
                  {savingRetention ? t("Saving...", "保存中...") : t("Save Retention Policy", "保存擦除策略")}
                </button>

                {/* Member MUST NOT see WIPE ALL button in DOM at all (C-UI-23) */}
                {isAdmin && (
                  <button
                    type="button"
                    onClick={() => {
                      setWipeAllPhrase("");
                      setWipeAllAck(false);
                      setWipeAllErr(null);
                      setWipeAllOpen(true);
                    }}
                    data-testid="open-wipe-all-btn"
                    className="tdg-btn tdg-btn-danger-outline text-xs"
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{t("WIPE ALL Historical Originals Now", "全量历史原件立即擦除")}</span>
                  </button>
                )}
              </div>
            </section>

            {/* Section 4: 180-Day Desensitized SHA-256 Wipe Receipt Log */}
            <section className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-base font-bold text-[var(--fg)]">
                  {t("180-Day Cryptographic Wipe Receipt Log", "180 天脱敏擦除存证日志")}
                </h2>
                <div className="flex flex-wrap items-center gap-2">
                  {(
                    [
                      ["ALL", t("All", "全部")],
                      ["MANUAL_SINGLE", t("Manual Single", "单票手动擦除")],
                      ["MANUAL_ALL", t("Admin Wipe All", "管理员全量擦除")],
                      ["SCHEDULED_TTL", t("Scheduled TTL", "到期自动擦除")],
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
                    aria-label={t("Search wipe logs by audit ID or SHA-256", "按票号或 SHA-256 检索存证")}
                    value={logSearch}
                    onChange={(e) => setLogSearch(e.target.value)}
                    placeholder={t("Filter by audit ID or SHA-256 prefix...", "按票号或 SHA-256 前缀检索...")}
                    className="tdg-input w-full sm:w-56 py-1 text-xs"
                  />
                </div>
              </div>

              <div className="overflow-x-auto rounded border border-[var(--border-soft)]">
                <table className="w-full border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-[var(--border)] bg-[var(--surface-warm)] text-[var(--fg-2)]">
                      <th className="px-3 py-2 font-semibold">{t("Wiped At", "擦除时间")}</th>
                      <th className="px-3 py-2 font-semibold">{t("Trigger", "触发方式")}</th>
                      <th className="px-3 py-2 font-semibold">{t("Audit ID", "票次 ID")}</th>
                      <th className="px-3 py-2 font-semibold">{t("SHA-256 Fingerprints", "原件 SHA-256 存证")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {wipeLogs.length === 0 ? (
                      <tr>
                        <td colSpan={4} className="px-3 py-6 text-center text-[var(--muted)]">
                          {t("No wipe receipts recorded yet.", "暂无擦除存证记录。")}
                        </td>
                      </tr>
                    ) : (
                      wipeLogs.map((row) => (
                        <tr key={row.id} className="border-b border-[var(--border-soft)] font-mono-num">
                          <td className="px-3 py-2.5 text-[var(--fg-2)]">{row.wiped_at.slice(0, 19).replace("T", " ")}</td>
                          <td className="px-3 py-2.5 font-semibold text-[var(--accent)]">{row.trigger_mode}</td>
                          <td className="px-3 py-2.5 text-[var(--fg)]">{row.audit_id.slice(0, 8)}</td>
                          <td className="px-3 py-2.5 text-[11px] text-[var(--muted)]">
                            {row.document_hashes.map((h) => `${h.doc_type}:${h.sha256_hash.slice(0, 12)}…`).join(" · ") || "—"}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          </>
        )}
      </div>

      {/* Admin WIPE ALL Modal (Backdrop click strictly blocked; exact "WIPE ALL" match!) */}
      {wipeAllOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 p-4" onClick={(e) => e.stopPropagation()}>
          <div
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="wipe-all-title"
            className="w-full max-w-md rounded-lg border border-[var(--danger)] bg-[var(--surface)] p-5 shadow-xl space-y-4"
          >
            <div className="flex items-center gap-2 text-[var(--danger)]">
              <ShieldAlert className="h-5 w-5" aria-hidden="true" />
              <h2 id="wipe-all-title" className="text-base font-bold">
                {t("Confirm Workspace-Wide Original Wipe", "确认全量立即擦除本工作区历史原件")}
              </h2>
            </div>
            <p className="text-xs text-[var(--fg-2)]">
              {t(
                "All completed audit originals and extracted commercial plaintext will be physically wiped. Saved Master Parties & HS Codes are preserved.",
                "将立即物理删除所有已完成票次的磁盘原件并清空单价/客户地址明文，同时完整保留您的主数据抬头与 HS 库。"
              )}
            </p>
            <div>
              <label htmlFor="wipe-all-input" className="mb-1 block text-xs font-semibold text-[var(--fg-2)]">
                {t('Type exact phrase "WIPE ALL" to unlock', '请精确输入大写口令 "WIPE ALL" 解锁确认')}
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
              <input type="checkbox" checked={wipeAllAck} onChange={(e) => setWipeAllAck(e.target.checked)} />
              <span>{t("I understand this action is permanent and irreversible.", "我已知晓此全量擦除永久不可逆。")}</span>
            </label>
            {wipeAllErr && <p role="alert" className="text-xs font-semibold text-[var(--danger)]">{wipeAllErr}</p>}
            <div className="flex justify-end gap-2">
              <button type="button" disabled={wipeAllBusy} onClick={() => setWipeAllOpen(false)} className="tdg-btn text-xs">
                {t("Cancel", "取消")}
              </button>
              <button
                type="button"
                disabled={wipeAllPhrase !== "WIPE ALL" || !wipeAllAck || wipeAllBusy}
                onClick={() => void handleConfirmWipeAll()}
                data-testid="confirm-wipe-all-btn"
                className="tdg-btn tdg-btn-danger text-xs"
              >
                {wipeAllBusy ? t("Wiping All...", "全量擦除中...") : t("Confirm WIPE ALL", "确认立即全量擦除")}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Boss-Pay Desensitized Modal */}
      {bossPayOpen && bossPayData && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={() => setBossPayOpen(false)}>
          <div role="dialog" aria-modal="true" onClick={(e) => e.stopPropagation()} className="w-full max-w-md rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 shadow-xl space-y-4">
            <h2 className="text-base font-bold text-[var(--fg)]">
              {t("Desensitized Boss-Pay Approval Link", "转发老板代付脱敏链接（7 天有效）")}
            </h2>
            <p className="text-xs text-[var(--fg-2)]">
              {t(
                "Zero filenames, buyer names, or invoice prices are shared—only intercepted P0 count and estimated savings.",
                "链接绝不包含任何客户名、单价或原件文件名，仅展示累计拦截 P0 次数与估算挽损区间。"
              )}
            </p>
            <div className="rounded border border-[var(--border-soft)] bg-[var(--bg)] p-3 text-xs font-mono-num space-y-1">
              <div>P0 Intercepted: {bossPayData.p0_intercepted_count}</div>
              <div>Est. Savings: {bossPayData.estimated_savings_range}</div>
              <div className="break-all text-[var(--accent)]">{`/pay/${bossPayData.token}`}</div>
            </div>
            <p className="text-[11px] text-[var(--muted)]">
              {t(
                "* Savings range is an industry-benchmark illustration only, not a financial or legal guarantee.",
                "* 估算挽损区间仅参考银行不符点费行业均价，不构成法律或赔付承诺。"
              )}
            </p>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setBossPayOpen(false)} className="tdg-btn text-xs">
                {t("Close", "关闭")}
              </button>
              <button
                type="button"
                onClick={() => {
                  void navigator.clipboard.writeText(`${window.location.origin}/pay/${bossPayData.token}`);
                  showToast(t("Boss-pay link copied", "代付链接已复制"));
                }}
                className="tdg-btn tdg-btn-primary text-xs"
              >
                <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("Copy Link", "复制链接")}</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Upgrade Reservation / CN Corporate VAT Invoice Modal */}
      {upgradeModalPlan && quota && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={() => !upgradeBusy && setUpgradeModalPlan(null)}>
          <div role="dialog" aria-modal="true" onClick={(e) => e.stopPropagation()} className="w-full max-w-md rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 shadow-xl space-y-4">
            <h2 className="text-base font-bold text-[var(--fg)]">
              {quota.billing_region === "CN_CNY"
                ? t("Corporate VAT Invoice Reservation", "国内对公开票升级预约")
                : t("Plan Upgrade Reservation", "海外套餐升级预约")}
              {" · "}
              <span className="font-mono-num text-[var(--accent)]">{upgradeModalPlan}</span>
            </h2>

            {upgradeReceipt ? (
              <div className="rounded border border-[var(--success)] bg-emerald-50 p-3 text-xs space-y-1">
                <p className="font-bold text-[var(--success)]">{t("Request Recorded", "预约登记成功")}</p>
                <p className="font-mono-num">{upgradeReceipt}</p>
              </div>
            ) : (
              <form onSubmit={handleUpgradeSubmit} className="space-y-3 text-xs">
                {quota.billing_region === "CN_CNY" ? (
                  <>
                    <div>
                      <label htmlFor="cn-company" className="mb-1 block font-semibold">企业全称</label>
                      <input id="cn-company" required value={companyName} onChange={(e) => setCompanyName(e.target.value)} className="tdg-input text-xs" />
                    </div>
                    <div>
                      <label htmlFor="cn-tax" className="mb-1 block font-semibold">18 位统一社会信用代码（税号）</label>
                      <input id="cn-tax" required value={taxId} onChange={(e) => setTaxId(e.target.value)} placeholder="91330200MA2812345X" className="tdg-input text-xs font-mono-num" />
                    </div>
                    <div>
                      <label htmlFor="cn-inv-type" className="mb-1 block font-semibold">发票类型</label>
                      <select id="cn-inv-type" value={invoiceType} onChange={(e) => setInvoiceType(e.target.value as "VAT_SPECIAL" | "VAT_NORMAL")} className="tdg-input text-xs">
                        <option value="VAT_SPECIAL">增值税专用发票</option>
                        <option value="VAT_NORMAL">增值税普通发票</option>
                      </select>
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label htmlFor="cn-contact" className="mb-1 block font-semibold">联系人</label>
                        <input id="cn-contact" required value={contactName} onChange={(e) => setContactName(e.target.value)} className="tdg-input text-xs" />
                      </div>
                      <div>
                        <label htmlFor="cn-phone" className="mb-1 block font-semibold">联系电话</label>
                        <input id="cn-phone" required value={contactPhone} onChange={(e) => setContactPhone(e.target.value)} className="tdg-input text-xs" />
                      </div>
                    </div>
                  </>
                ) : (
                  <p className="text-[var(--fg-2)]">
                    {t(
                      "Online MoR checkout is running in reservation mode. Confirm to log your upgrade request and receive an instant reservation ID.",
                      "当前为升级预约通道，点击下方确认登记预约编号。"
                    )}
                  </p>
                )}

                {upgradeErr && <p role="alert" className="font-semibold text-[var(--danger)]">{upgradeErr}</p>}

                <div className="flex justify-end gap-2 pt-2">
                  <button type="button" disabled={upgradeBusy} onClick={() => setUpgradeModalPlan(null)} className="tdg-btn text-xs">
                    {t("Cancel", "取消")}
                  </button>
                  <button type="submit" disabled={upgradeBusy} className="tdg-btn tdg-btn-primary text-xs">
                    {upgradeBusy ? t("Submitting...", "提交中...") : t("Submit Request", "确认提交")}
                  </button>
                </div>
              </form>
            )}
          </div>
        </div>
      )}

      {toast && (
        <div role="status" aria-live="polite" className="fixed bottom-4 right-4 z-50 flex items-center gap-2 rounded-md border border-[var(--accent)] bg-[var(--surface)] px-4 py-2.5 text-xs font-semibold shadow-lg">
          <Check className="h-4 w-4 text-[var(--success)]" aria-hidden="true" />
          <span>{toast}</span>
        </div>
      )}
    </AppShell>
  );
}
