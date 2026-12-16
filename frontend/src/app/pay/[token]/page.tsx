"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { AlertTriangle, CheckCircle2, Globe, Lock, RefreshCw, ShieldCheck, WifiOff } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

interface BossPaySummary {
  billing_region: "INTL_USD" | "CN_CNY";
  target_plan: string;
  p0_intercepted_count: number;
  estimated_savings_range: string;
  expires_at: string;
}

interface PlanDisplayMeta {
  tierKey: string;
  nameEn: string;
  nameZh: string;
  usdMonthly: number;
  cnyMonthly: number;
  auditsPerMonth: number;
  ocrPagesPerMonth: number;
  seats: number;
}

const PLAN_METADATA: Record<string, PlanDisplayMeta> = {
  EXPORTER: {
    tierKey: "EXPORTER",
    nameEn: "Starter",
    nameZh: "轻享版",
    usdMonthly: 9,
    cnyMonthly: 29,
    auditsPerMonth: 30,
    ocrPagesPerMonth: 30,
    seats: 2,
  },
  FORWARDER: {
    tierKey: "FORWARDER",
    nameEn: "Forwarder Pro",
    nameZh: "货代专业版",
    usdMonthly: 29,
    cnyMonthly: 129,
    auditsPerMonth: 150,
    ocrPagesPerMonth: 150,
    seats: 5,
  },
  ENTERPRISE: {
    tierKey: "ENTERPRISE",
    nameEn: "Team",
    nameZh: "团队版",
    usdMonthly: 99,
    cnyMonthly: 499,
    auditsPerMonth: 500,
    ocrPagesPerMonth: 500,
    seats: 20,
  },
};

type LoadErrorKind = "not_found" | "expired" | "network";

function resolvePlanMeta(rawPlan: string): PlanDisplayMeta | null {
  const normalized = rawPlan.trim().toUpperCase().replace(/_(USD|CNY)$/, "");
  return PLAN_METADATA[normalized] ?? null;
}

export default function BossPayPublicPage() {
  const params = useParams<{ token: string }>();
  const token = params?.token || "";
  const { locale, toggleLocale, t } = useI18n();
  const [data, setData] = useState<BossPaySummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorKind, setErrorKind] = useState<LoadErrorKind | null>(null);

  const loadSummary = useCallback(async () => {
    if (!token) {
      setLoading(false);
      setErrorKind("not_found");
      return;
    }
    setLoading(true);
    setErrorKind(null);
    try {
      const res = await apiFetch<BossPaySummary>(
        `/api/v1/billing/boss-pay/${encodeURIComponent(token)}`,
        { skipReauth: true }
      );
      setData(res);
    } catch (err) {
      setData(null);
      if (err instanceof ApiError && err.status === 410) {
        setErrorKind("expired");
      } else if (err instanceof ApiError && err.status === 404) {
        setErrorKind("not_found");
      } else {
        setErrorKind("network");
      }
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void loadSummary();
  }, [loadSummary]);

  const planMeta = data ? resolvePlanMeta(data.target_plan) : null;
  const normalizedTier = planMeta?.tierKey ?? (data?.target_plan.trim().toUpperCase().replace(/_(USD|CNY)$/, "") || "EXPORTER");
  const isUsd = data?.billing_region === "INTL_USD";
  const formattedPrice = planMeta
    ? isUsd
      ? `$${planMeta.usdMonthly.toLocaleString()}`
      : `¥${planMeta.cnyMonthly.toLocaleString()}`
    : null;
  const loginRedirectHref = `/login?redirect=${encodeURIComponent(`/settings?upgrade_tier=${encodeURIComponent(normalizedTier)}`)}`;

  return (
    <div className="min-h-screen bg-[var(--bg)] text-[var(--fg)] flex flex-col">
      <header className="flex h-14 items-center justify-between border-b border-[var(--border)] bg-[var(--surface)] px-4 sm:px-8">
        <Link href="/" className="flex items-center gap-2 font-bold text-[var(--accent)] no-underline">
          <ShieldCheck className="h-5 w-5" aria-hidden="true" />
          <span className="text-[15px] tracking-tight">TradeDocGuard</span>
        </Link>
        <button
          type="button"
          onClick={toggleLocale}
          data-testid="pay-locale-btn"
          className="tdg-btn py-1.5 px-2.5 text-xs"
        >
          <Globe className="h-3.5 w-3.5" aria-hidden="true" />
          <span>{locale === "en" ? "中文" : "EN"}</span>
        </button>
      </header>

      <main className="mx-auto flex w-full max-w-lg flex-1 flex-col justify-center px-4 py-10">
        <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-6 shadow-[var(--elev-raised)] space-y-5">
          {errorKind ? (
            <div className="text-center space-y-3 py-4" data-testid={`pay-error-${errorKind}`}>
              {errorKind === "network" ? (
                <WifiOff className="mx-auto h-8 w-8 text-[var(--warn)]" aria-hidden="true" />
              ) : (
                <AlertTriangle className="mx-auto h-8 w-8 text-[var(--warn)]" aria-hidden="true" />
              )}
              <h1 className="text-lg font-bold text-[var(--fg)] m-0">
                {errorKind === "expired"
                  ? t("Approval Link Expired", "审批链接已过期")
                  : errorKind === "not_found"
                    ? t("Approval Link Not Found", "审批链接无效或不存在")
                    : t("Unable to Load Approval Summary", "暂时无法加载审批详情")}
              </h1>
              <p className="text-xs leading-relaxed text-[var(--muted)] m-0">
                {errorKind === "expired"
                  ? t(
                      "This plan approval link has passed its 7-day validity window. Please ask your team member to create a fresh link from Settings.",
                      "该套餐审批链接已超过 7 天有效期。请让团队成员在工作台「配额与隐私」中重新生成新的链接。"
                    )
                  : errorKind === "not_found"
                    ? t(
                        "This approval link does not exist or is no longer active. Please verify the link with your team member.",
                        "未找到对应的审批链接，可能已被撤销或链接地址不完整，请向团队成员确认。"
                      )
                    : t(
                        "We could not reach the server to load this approval request. Your link may still be valid — please retry in a moment.",
                        "由于网络或服务暂时异常，未能获取审批详情。链接可能仍然有效，请点击下方按钮重试。"
                      )}
              </p>
              {errorKind === "network" && (
                <div className="pt-2">
                  <button
                    type="button"
                    data-testid="pay-retry-btn"
                    onClick={() => void loadSummary()}
                    className="tdg-btn tdg-btn-primary text-xs"
                  >
                    <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{t("Retry", "重新加载")}</span>
                  </button>
                </div>
              )}
            </div>
          ) : loading || !data ? (
            <div className="py-8 text-center text-sm text-[var(--muted)]">
              {t("Loading approval summary...", "正在加载套餐审批详情...")}
            </div>
          ) : (
            <>
              <div className="space-y-1.5">
                <div className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border)] bg-[var(--surface-warm)] px-2.5 py-0.5 text-[11px] font-semibold text-[var(--accent)]">
                  <Lock className="h-3 w-3" aria-hidden="true" />
                  <span>{t("Temporary Plan Approval Summary", "临时套餐审批摘要")}</span>
                </div>
                <h1 className="text-xl font-bold tracking-[-0.015em] text-[var(--fg)] pt-1 m-0">
                  {t("Plan Upgrade Request", "套餐升级审批请求")}
                </h1>
                <p className="text-xs text-[var(--muted)] m-0">
                  {t(
                    "Review the requested subscription tier and pricing below, then sign in as a workspace admin to confirm.",
                    "请核对下方申请的套餐版本与月费价格，确认后以工作区管理员身份登录完成开通。"
                  )}
                </p>
              </div>

              {/* Requested Plan Tier, Price & Billing Period */}
              <div
                data-testid="pay-plan-summary"
                className="rounded-md border border-[var(--border)] bg-[var(--bg)] p-4 space-y-3"
              >
                <div className="flex items-baseline justify-between gap-3 border-b border-[var(--border-soft)] pb-3">
                  <div>
                    <p className="text-[11px] font-semibold uppercase tracking-[0.06em] text-[var(--muted)] m-0">
                      {t("Requested plan", "申请方案")}
                    </p>
                    <p className="text-base font-bold text-[var(--fg)] mt-0.5 m-0">
                      {planMeta
                        ? locale === "zh-CN"
                          ? planMeta.nameZh
                          : planMeta.nameEn
                        : data.target_plan}
                    </p>
                  </div>
                  {formattedPrice && (
                    <div className="text-right">
                      <span className="text-2xl font-bold font-mono-num text-[var(--fg)]">
                        {formattedPrice}
                      </span>
                      <span className="text-xs text-[var(--muted)]">
                        {t(" / month", " / 月")}
                      </span>
                    </div>
                  )}
                </div>

                <dl className="m-0 space-y-1.5 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <dt className="text-[var(--muted)]">{t("Billing period", "计费周期")}</dt>
                    <dd className="m-0 font-semibold text-[var(--fg)]">
                      {t("Monthly subscription", "按月订阅")}
                    </dd>
                  </div>
                  <div className="flex items-center justify-between gap-2">
                    <dt className="text-[var(--muted)]">{t("Billing currency", "结算币种")}</dt>
                    <dd className="m-0 font-mono-num font-semibold text-[var(--fg)]">
                      {isUsd
                        ? t("USD (International)", "USD（海外结算）")
                        : t("CNY (Mainland China · VAT invoice)", "CNY（中国大陆 · 对公开票）")}
                    </dd>
                  </div>
                  {planMeta && (
                    <div className="flex items-center justify-between gap-2">
                      <dt className="text-[var(--muted)]">{t("Monthly allowance", "月度额度")}</dt>
                      <dd className="m-0 font-mono-num font-semibold text-[var(--fg)]">
                        {t(
                          `${planMeta.auditsPerMonth} shipments · ${planMeta.ocrPagesPerMonth} OCR pages · ${planMeta.seats} seats`,
                          `${planMeta.auditsPerMonth} 票 / 月 · ${planMeta.ocrPagesPerMonth} 页 OCR · ${planMeta.seats} 个席位`
                        )}
                      </dd>
                    </div>
                  )}
                  <div className="flex items-center justify-between gap-2">
                    <dt className="text-[var(--muted)]">{t("Link expires", "链接有效期至")}</dt>
                    <dd className="m-0 font-mono-num text-[var(--fg-2)]">
                      {data.expires_at.slice(0, 10)}
                    </dd>
                  </div>
                </dl>
              </div>

              {/* Discrepancy Summary — Strictly shown ONLY when p0_intercepted_count > 0 */}
              {data.p0_intercepted_count > 0 && (
                <div
                  data-testid="pay-discrepancy-summary"
                  className="grid grid-cols-2 gap-3 rounded-md border border-[var(--border-soft)] bg-[var(--surface-warm)]/60 p-4"
                >
                  <div>
                    <p className="text-xs text-[var(--muted)] m-0">
                      {t("Critical issues flagged", "已发现重要差异")}
                    </p>
                    <p className="mt-1 text-2xl font-bold font-mono-num text-[var(--danger)] m-0">
                      {data.p0_intercepted_count}
                    </p>
                  </div>
                  <div>
                    <p className="text-xs text-[var(--muted)] m-0">
                      {t("Illustrative fee reference", "参考改单/不符点费用")}
                    </p>
                    <p className="mt-1 text-lg font-bold font-mono-num text-[var(--success)] m-0">
                      {data.estimated_savings_range}
                    </p>
                  </div>
                </div>
              )}

              <div className="flex items-start gap-2 rounded-md border border-[var(--border-soft)] bg-[var(--bg)] p-3 text-[11px] leading-relaxed text-[var(--muted)]">
                <CheckCircle2 className="h-4 w-4 shrink-0 text-[var(--accent)] mt-0.5" aria-hidden="true" />
                <span>
                  {t(
                    "Buyer names, unit prices, and uploaded document files are not included on this summary page. Any cost figures shown are illustrative only.",
                    "为减少敏感信息暴露，本页不包含买家名称、商品单价或原始单证文件。页面中的参考费用仅作示意，不构成财务保证。"
                  )}
                </span>
              </div>

              <Link
                href={loginRedirectHref}
                data-testid="pay-admin-signin-link"
                className="tdg-btn tdg-btn-primary w-full h-10 no-underline"
              >
                {t("Sign in as workspace admin to review", "以工作区管理员身份登录确认")}
              </Link>
            </>
          )}
        </div>
      </main>
    </div>
  );
}
