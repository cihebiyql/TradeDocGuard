"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { AlertTriangle, CheckCircle2, Lock, ShieldCheck } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

interface BossPaySummary {
  billing_region: "INTL_USD" | "CN_CNY";
  target_plan: string;
  p0_intercepted_count: number;
  estimated_savings_range: string;
  expires_at: string;
}

export default function BossPayPublicPage() {
  const params = useParams<{ token: string }>();
  const token = params?.token || "";
  const { locale, toggleLocale, t } = useI18n();
  const [data, setData] = useState<BossPaySummary | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return;
    apiFetch<BossPaySummary>(`/api/v1/billing/boss-pay/${encodeURIComponent(token)}`, { skipReauth: true })
      .then(setData)
      .catch(() => setError(t("This payment approval link has expired or does not exist.", "该代付审批链接已失效或不存在。")));
  }, [token, t]);

  return (
    <div className="min-h-screen bg-[var(--bg)] text-[var(--fg)] flex flex-col">
      <header className="flex h-14 items-center justify-between border-b border-[var(--border)] bg-[var(--surface)] px-4 sm:px-8">
        <Link href="/" className="flex items-center gap-2 font-bold text-[var(--accent)] no-underline">
          <ShieldCheck className="h-5 w-5" aria-hidden="true" />
          <span>TradeDocGuard</span>
        </Link>
        <button type="button" onClick={toggleLocale} className="tdg-btn py-1 px-2.5 text-xs">
          {locale === "en" ? "中文" : "EN"}
        </button>
      </header>

      <main className="mx-auto flex w-full max-w-lg flex-1 flex-col justify-center px-4 py-12">
        <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-6 shadow-sm space-y-5">
          {error ? (
            <div className="text-center space-y-3 py-4">
              <AlertTriangle className="mx-auto h-8 w-8 text-[var(--warn)]" aria-hidden="true" />
              <h1 className="text-lg font-bold">{t("Approval Link Unavailable", "代付链接不可用")}</h1>
              <p className="text-xs text-[var(--muted)]">{error}</p>
            </div>
          ) : !data ? (
            <div className="py-8 text-center text-sm text-[var(--muted)]">
              {t("Loading desensitized approval summary...", "加载脱敏审批汇总...")}
            </div>
          ) : (
            <>
              <div className="space-y-1">
                <div className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border)] bg-[var(--surface-warm)] px-2.5 py-0.5 text-[11px] font-semibold text-[var(--accent)]">
                  <Lock className="h-3 w-3" aria-hidden="true" />
                  <span>{t("Desensitized Approval Summary · Zero Commercial Plaintext", "脱敏审批汇总 · 零商业明文泄露")}</span>
                </div>
                <h1 className="text-xl font-bold text-[var(--fg)] pt-1">
                  {t("TradeDocGuard Plan Upgrade Request", "TradeDocGuard 套餐升级代付确认")}
                </h1>
              </div>

              <div className="grid grid-cols-2 gap-3 rounded-md border border-[var(--border-soft)] bg-[var(--bg)] p-4">
                <div>
                  <p className="text-xs text-[var(--muted)]">{t("P0 Discrepancies Intercepted", "累计拦截致命不符点")}</p>
                  <p className="mt-1 text-2xl font-bold font-mono-num text-[var(--danger)]">
                    {data.p0_intercepted_count}
                  </p>
                </div>
                <div>
                  <p className="text-xs text-[var(--muted)]">{t("Estimated Discrepancy Savings", "估算挽回不符点损失")}</p>
                  <p className="mt-1 text-xl font-bold font-mono-num text-[var(--success)]">
                    {data.estimated_savings_range}
                  </p>
                </div>
              </div>

              <div className="rounded-md border border-[var(--border-soft)] bg-[var(--surface)] p-4 text-xs space-y-1.5">
                <div className="flex justify-between">
                  <span className="text-[var(--muted)]">{t("Requested Tier", "申请开通方案")}</span>
                  <strong className="font-mono-num">{data.target_plan}</strong>
                </div>
                <div className="flex justify-between">
                  <span className="text-[var(--muted)]">{t("Billing Region", "工作区结算区")}</span>
                  <strong className="font-mono-num">{data.billing_region}</strong>
                </div>
                <div className="flex justify-between">
                  <span className="text-[var(--muted)]">{t("Link Expires", "链接有效期至")}</span>
                  <span className="font-mono-num">{data.expires_at.slice(0, 10)}</span>
                </div>
              </div>

              <div className="flex items-start gap-2 rounded border border-[var(--border-soft)] bg-[var(--bg)] p-3 text-[11px] text-[var(--muted)]">
                <CheckCircle2 className="h-4 w-4 shrink-0 text-[var(--accent)] mt-0.5" aria-hidden="true" />
                <span>
                  {t(
                    "For trade confidentiality, buyer identities, unit prices, and original documents are strictly excluded from this page. Savings estimates are illustrative only.",
                    "出于商业保密合规要求，本页不包含任何买家抬头、商品单价或原始单证文件。估算挽损仅作参考，不构成法律或财务保证。"
                  )}
                </span>
              </div>

              <Link href="/login?redirect=/settings" className="tdg-btn tdg-btn-primary w-full no-underline">
                {t("Sign In as Workspace Admin to Confirm", "以管理员身份登录确认开通")}
              </Link>
            </>
          )}
        </div>
      </main>
    </div>
  );
}
