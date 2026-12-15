"use client";

import React, { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  AlertCircle,
  ArrowRight,
  Calculator,
  CheckCircle2,
  Globe,
  Lock,
  Play,
  ShieldCheck,
} from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { RULES_CATALOG, type RuleCategory } from "@/lib/rulesCatalog";
import { StatusBadge } from "@/components/StatusBadge";
import { apiFetch } from "@/lib/api";

export default function LandingPage() {
  const router = useRouter();
  const { locale, toggleLocale, t } = useI18n();
  const [ruleFilter, setRuleFilter] = useState<"ALL" | RuleCategory>("ALL");
  const [billingRegion, setBillingRegion] = useState<"INTL_USD" | "CN_CNY">("INTL_USD");
  const [monthlyShipments, setMonthlyShipments] = useState<number>(25);
  const [demoLoading, setDemoLoading] = useState(false);
  const [demoError, setDemoError] = useState<string | null>(null);

  const filteredRules = useMemo(() => {
    if (ruleFilter === "ALL") return RULES_CATALOG;
    return RULES_CATALOG.filter((r) => r.category === ruleFilter);
  }, [ruleFilter]);

  const handleLaunchDemo = async () => {
    setDemoLoading(true);
    setDemoError(null);
    try {
      await apiFetch("/api/v1/demo/audit", { skipReauth: true });
      router.push("/audits/demo");
    } catch {
      setDemoError(
        t(
          "Could not reach the demo audit engine. Please retry in a moment.",
          "演示引擎暂时未响应，请点击重试。"
        )
      );
      setDemoLoading(false);
    }
  };

  const estimatedSavedUsd = Math.round(monthlyShipments * 0.12 * 350);
  const estimatedSavedCny = Math.round(estimatedSavedUsd * 7.2);

  return (
    <div className="min-h-screen bg-[var(--bg)] text-[var(--fg)]">
      {/* Top Public Navigation */}
      <header className="sticky top-0 z-30 border-b border-[var(--border)] bg-[var(--surface)]/95 backdrop-blur-sm">
        <div className="mx-auto flex h-16 max-w-[1280px] items-center justify-between gap-4 px-4 sm:px-8">
          <Link href="/" className="flex items-center gap-2 font-bold text-[var(--accent)] no-underline">
            <ShieldCheck className="h-5 w-5 shrink-0" aria-hidden="true" />
            <span className="text-base tracking-tight">TradeDocGuard</span>
          </Link>

          <nav aria-label={t("Landing navigation", "首页导航")} className="hidden md:flex items-center gap-6 text-sm text-[var(--fg-2)]">
            <a href="#rules-matrix" className="hover:text-[var(--accent)] no-underline text-inherit">
              {t("30 Rules Matrix", "30 项确定性规则")}
            </a>
            <a href="#roi-calc" className="hover:text-[var(--accent)] no-underline text-inherit">
              {t("Payback Calculator", "挽损试算")}
            </a>
            <a href="#pricing" className="hover:text-[var(--accent)] no-underline text-inherit">
              {t("Pricing", "价格方案")}
            </a>
          </nav>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={toggleLocale}
              data-testid="landing-locale-btn"
              className="tdg-btn py-1.5 px-2.5 text-xs whitespace-nowrap"
            >
              <Globe className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>{locale === "en" ? "中文" : "EN"}</span>
            </button>
            <Link href="/login" className="tdg-btn py-1.5 px-3 text-xs no-underline whitespace-nowrap">
              {t("Sign In", "登录")}
            </Link>
            <Link href="/login?from=demo" className="tdg-btn tdg-btn-primary py-1.5 px-3 text-xs no-underline whitespace-nowrap hidden sm:inline-flex">
              {t("2 Free Audits", "免费审 2 票")}
            </Link>
          </div>
        </div>
      </header>

      <main>
        {/* Hero Section */}
        <section className="mx-auto max-w-[1280px] px-4 py-12 sm:px-8 lg:py-16">
          <div className="grid gap-10 lg:grid-cols-12 lg:items-center">
            <div className="lg:col-span-7 space-y-5">
              <div className="inline-flex items-center gap-2 rounded-full border border-[var(--border)] bg-[var(--surface)] px-3 py-1 text-xs font-semibold text-[var(--fg-2)]">
                <Lock className="h-3.5 w-3.5 text-[var(--accent)]" aria-hidden="true" />
                <span>
                  {locale === "zh-CN" ? (
                    "100% Python Decimal 确定性校验 · 零大模型裸算数 · 默认 7 天自动擦除原件"
                  ) : (
                    <>
                      100% Python Decimal Rules · Zero LLM Math ·{" "}
                      <span className="whitespace-nowrap">7-Day Auto-Wipe</span>
                    </>
                  )}
                </span>
              </div>

              <h1 className="text-3xl sm:text-4xl font-bold tracking-tight leading-[1.15] text-[var(--fg)]">
                {t(
                  "Catch B/L, Invoice & L/C Discrepancies Before Bank Presentation.",
                  "提单确认与交单前 60 秒，红框标出商业发票、箱单、提单与信用证致命不符点。"
                )}
              </h1>

              <p className="text-base text-[var(--fg-2)] max-w-2xl">
                {t(
                  "Cross-check Commercial Invoice, Packing List, Draft B/L, and MT700 L/C across 30 deterministic rules—arithmetic, NW>GW inversions, carton mismatches, and Pvt Ltd vs Private Limited drift—with instant PDF red-box & Excel cell traceability.",
                  "面向出口商、货代与报关行的确定性审单工作台：自动核验 30 条硬规则（含单行算术、毛净重倒挂、跨单箱数与收货人后缀逐字漂移），一键生成 EN / 中文 / 双语《勘误清单》。"
                )}
              </p>

              <div className="flex flex-wrap items-center gap-3 pt-1">
                <button
                  type="button"
                  disabled={demoLoading}
                  onClick={() => void handleLaunchDemo()}
                  data-testid="launch-demo-btn"
                  className="tdg-btn tdg-btn-primary px-5 py-2.5 text-sm"
                >
                  <Play className="h-4 w-4" aria-hidden="true" />
                  <span>
                    {demoLoading
                      ? t("Loading Trap Demo...", "正在进入演示工作台...")
                      : t("Run Built-in Trap Demo (No Sign-Up)", "一键试跑内置陷阱演示票（免登录）")}
                  </span>
                </button>
                <Link href="/login?from=demo" className="tdg-btn px-4 py-2.5 text-sm no-underline">
                  <span>{t("Create Free Account (2 Shipments)", "免费注册 · 赠 2 票真实额度")}</span>
                  <ArrowRight className="h-4 w-4" aria-hidden="true" />
                </Link>
              </div>

              {demoError && (
                <p role="alert" className="text-xs font-semibold text-[var(--danger)]">
                  {demoError}
                </p>
              )}

              <p className="text-xs text-[var(--muted)]">
                {t(
                  "Pre-check assistance tool for trade documentation teams. Always verify figures before formal customs or bank submission.",
                  "本工具用于出口单证发单前辅助核验，正式报关、放单或银行交单前请务必由经办人完成最终复核确认。"
                )}
              </p>
            </div>

            {/* Signature Live Evidence Preview Card */}
            <div className="lg:col-span-5">
              <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 shadow-sm space-y-3">
                <div className="flex items-center justify-between border-b border-[var(--border-soft)] pb-3">
                  <div>
                    <p className="text-xs text-[var(--muted)] font-mono-num">DEMO · INV-2026-002</p>
                    <p className="text-sm font-bold text-[var(--fg)]">PACIFIC BUILD SUPPLY LLC</p>
                  </div>
                  <StatusBadge kind="AUDITED_FAIL" count={3} />
                </div>

                <div className="space-y-2.5 text-xs">
                  <div className="rounded border border-[var(--border)] bg-[var(--bg)] p-2.5 space-y-1">
                    <div className="flex items-center justify-between">
                      <StatusBadge kind="P0" />
                      <span className="font-mono-num text-[var(--muted)]">CI · P1</span>
                    </div>
                    <p className="font-semibold text-[var(--fg)]">
                      {t("R01 · CI Line 1 Arithmetic +$50.00 Overcharge", "R01 · 商业发票第 1 行多算 $50.00")}
                    </p>
                    <p className="font-mono-num text-[var(--fg-2)]">1,250 × $14.80 = $18,500.00 ≠ $18,550.00</p>
                  </div>

                  <div className="rounded border border-[var(--border)] bg-[var(--bg)] p-2.5 space-y-1">
                    <div className="flex items-center justify-between">
                      <StatusBadge kind="P0" />
                      <span className="font-mono-num text-[var(--muted)]">PL · Packing List!F10</span>
                    </div>
                    <p className="font-semibold text-[var(--fg)]">
                      {t("R09 · Net Weight Exceeds Gross Weight", "R09 · 第 2 行净重大于毛重（物理倒挂）")}
                    </p>
                    <p className="font-mono-num text-[var(--fg-2)]">NW 420.50 kg &gt; GW 410.00 kg</p>
                  </div>

                  <div className="rounded border border-[var(--border)] bg-[var(--bg)] p-2.5 space-y-1">
                    <div className="flex items-center justify-between">
                      <StatusBadge kind="P0" />
                      <span className="font-mono-num text-[var(--muted)]">CI / PL / Draft B/L</span>
                    </div>
                    <p className="font-semibold text-[var(--fg)]">
                      {t("R14 · Cross-Document Carton Count Drift", "R14 · 跨单总箱数不一致（120 vs 122）")}
                    </p>
                    <p className="font-mono-num text-[var(--fg-2)]">
                      CI: 120 CTNS · B/L: 120 CTNS · PL: <span className="text-[var(--danger)] font-bold">122 CTNS</span>
                    </p>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Interactive 30 Deterministic Rules Matrix */}
        <section id="rules-matrix" className="border-t border-[var(--border)] bg-[var(--surface)] py-12">
          <div className="mx-auto max-w-[1280px] px-4 sm:px-8 space-y-6">
            <div className="flex flex-wrap items-end justify-between gap-4">
              <div>
                <h2 className="text-2xl font-bold tracking-tight text-[var(--fg)]">
                  {t("30 Deterministic Compliance Rules (UCP 600 Calibrated)", "30 条确定性审单规则矩阵（对齐 UCP 600 实务）")}
                </h2>
                <p className="mt-1 text-sm text-[var(--fg-2)]">
                  {t(
                    "Every calculation runs in strict Python Decimal—immune to IEEE-754 float drift and LLM hallucinations.",
                    "全部算术与字符比对均由确定性代码执行，零浮点误差，不靠大模型猜数字。"
                  )}
                </p>
              </div>
            </div>

            <div className="flex flex-wrap gap-2" role="tablist" aria-label={t("Rule category filter", "规则分类筛选")}>
              {(
                [
                  ["ALL", t("All (30)", "全部（30）")],
                  ["ARITHMETIC", t("Intra-Doc Math (8)", "单内算术（8）")],
                  ["PHYSICAL", t("Physical & Format (5)", "物理合规（5）")],
                  ["CROSS_DOC", t("Cross-Document (9)", "跨单钩稽（9）")],
                  ["ENTITY_DIFF", t("Entity Char Diff (4)", "实体字符 Diff（4）")],
                  ["DATE_LOGIC", t("Date Inequalities (4)", "日期不等式（4）")],
                ] as const
              ).map(([cat, lbl]) => (
                <button
                  key={cat}
                  type="button"
                  role="tab"
                  aria-selected={ruleFilter === cat}
                  data-testid={`rule-filter-${cat}`}
                  onClick={() => setRuleFilter(cat)}
                  className={`rounded-full px-3.5 py-1.5 text-xs font-semibold border transition-colors ${
                    ruleFilter === cat
                      ? "border-[var(--accent)] bg-[var(--accent)] text-white"
                      : "border-[var(--border)] bg-[var(--bg)] text-[var(--fg-2)] hover:text-[var(--fg)]"
                  }`}
                >
                  {lbl}
                </button>
              ))}
            </div>

            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3" data-testid="rules-matrix-grid">
              {filteredRules.map((r) => (
                <div
                  key={r.id}
                  data-testid={`rule-item-${r.id}`}
                  className="rounded-md border border-[var(--border)] bg-[var(--bg)] p-3.5 space-y-1.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono-num text-xs font-bold text-[var(--accent)]">{r.id}</span>
                    <StatusBadge kind={r.severity} />
                  </div>
                  <p className="text-sm font-semibold text-[var(--fg)]">
                    {locale === "zh-CN" ? r.zh : r.en}
                  </p>
                  <p className="font-mono-num text-xs text-[var(--muted)]">{r.formula}</p>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* ROI Payback Calculator */}
        <section id="roi-calc" className="border-t border-[var(--border)] py-12">
          <div className="mx-auto max-w-[1280px] px-4 sm:px-8">
            <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-6 grid gap-6 md:grid-cols-12 items-center">
              <div className="md:col-span-7 space-y-3">
                <div className="inline-flex items-center gap-1.5 text-xs font-bold text-[var(--accent)]">
                  <Calculator className="h-4 w-4" aria-hidden="true" />
                  <span>{t("Discrepancy Cost Payback Estimator", "单证改单费与不符点挽损试算")}</span>
                </div>
                <h2 className="text-xl font-bold text-[var(--fg)]">
                  {t(
                    "One caught B/L amendment or L/C discrepancy fee pays for a full year.",
                    "哪怕只拦住 1 票提单改单费或信用证不符点扣费，就已覆盖全年订阅成本。"
                  )}
                </h2>
                <div>
                  <label htmlFor="roi-slider" className="block text-xs font-semibold text-[var(--fg-2)] mb-1">
                    {t("Monthly Export Shipments:", "月均出口单证票数：")}{" "}
                    <span className="font-mono-num text-[var(--accent)] font-bold">{monthlyShipments}</span>
                  </label>
                  <input
                    id="roi-slider"
                    type="range"
                    min={5}
                    max={250}
                    step={5}
                    value={monthlyShipments}
                    onChange={(e) => setMonthlyShipments(Number(e.target.value))}
                    className="w-full accent-[var(--accent)]"
                  />
                </div>
              </div>
              <div className="md:col-span-5 rounded-md border border-[var(--border-soft)] bg-[var(--bg)] p-4 space-y-2">
                <p className="text-xs text-[var(--muted)]">
                  {t("Estimated Monthly Avoidable Risk", "预估月度可规避改单/不符点风险")}
                </p>
                <p className="text-2xl font-bold font-mono-num text-[var(--accent)]">
                  {billingRegion === "INTL_USD"
                    ? `$${estimatedSavedUsd.toLocaleString()} / mo`
                    : `¥${estimatedSavedCny.toLocaleString()} / 月`}
                </p>
                <p className="text-xs text-[var(--fg-2)]">
                  {t("Benchmark: $100-$150 B/L amendment + $75-$350 L/C bank discrepancy fee.", "参考口径：单次提单改单费 $100–$150，L/C 银行不符点扣费 $75–$350/票。")}
                </p>
              </div>
            </div>
          </div>
        </section>

        {/* Pricing Section (Billing Region Strictly Decoupled from UI Language!) */}
        <section id="pricing" className="border-t border-[var(--border)] bg-[var(--surface)] py-12">
          <div className="mx-auto max-w-[1280px] px-4 sm:px-8 space-y-6">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <h2 className="text-2xl font-bold tracking-tight text-[var(--fg)]">
                  {t("Transparent B2B Pricing", "清晰的按票次商业定价")}
                </h2>
                <p className="mt-1 text-xs text-[var(--muted)]">
                  {t(
                    "Billing region is independent of UI language (EN / 中文).",
                    "结算币种严格按工作区结算区锁定，切换界面语言（EN / 中文）不会改变报价币种。"
                  )}
                </p>
              </div>
              <div className="inline-flex rounded-md border border-[var(--border)] bg-[var(--bg)] p-0.5">
                <button
                  type="button"
                  onClick={() => setBillingRegion("INTL_USD")}
                  className={`rounded px-3 py-1 text-xs font-semibold ${
                    billingRegion === "INTL_USD" ? "bg-[var(--accent)] text-white" : "text-[var(--fg-2)]"
                  }`}
                >
                  {t("International (USD)", "海外结算区（USD）")}
                </button>
                <button
                  type="button"
                  onClick={() => setBillingRegion("CN_CNY")}
                  className={`rounded px-3 py-1 text-xs font-semibold ${
                    billingRegion === "CN_CNY" ? "bg-[var(--accent)] text-white" : "text-[var(--fg-2)]"
                  }`}
                >
                  {t("Mainland China (CNY · VAT Invoice)", "国内结算区（CNY · 对公开票）")}
                </button>
              </div>
            </div>

            <div className="grid gap-4 md:grid-cols-3" data-testid="pricing-grid">
              {[
                {
                  tier: "EXPORTER",
                  name: t("Exporter", "出口企业版"),
                  price: billingRegion === "INTL_USD" ? "$49" : "¥299",
                  unit: t("/ month", "/ 月"),
                  audits: t("40 shipments / mo (+10% elastic buffer)", "40 票/月（含 10% 弹性缓冲）"),
                  l2: t("30 L2 OCR fallback pages", "含 30 页 L2 扫描兜底"),
                  extra: t("2 seats · 7-day auto-wipe", "2 席位 · 7 天自动擦除"),
                },
                {
                  tier: "FORWARDER",
                  name: t("Forwarder Pro", "货代专业版"),
                  price: billingRegion === "INTL_USD" ? "$149" : "¥899",
                  unit: t("/ month", "/ 月"),
                  audits: t("200 shipments / mo (+10% elastic buffer)", "200 票/月（含 10% 弹性缓冲）"),
                  l2: t("150 L2 OCR fallback pages", "含 150 页 L2 扫描兜底"),
                  extra: t("5 seats · White-label amendment & PDF", "5 席位 · 白牌勘误单与草稿 PDF"),
                  featured: true,
                },
                {
                  tier: "ENTERPRISE",
                  name: t("Enterprise Desk", "大宗/集团版"),
                  price: billingRegion === "INTL_USD" ? "$399" : "¥2,499",
                  unit: t("/ month", "/ 月"),
                  audits: t("600 shipments / mo (+10% elastic buffer)", "600 票/月（含 10% 弹性缓冲）"),
                  l2: t("500 L2 OCR fallback pages", "含 500 页 L2 扫描兜底"),
                  extra: t("20 seats · Custom retention & white-label", "20 席位 · 定制留存与白牌"),
                },
              ].map((plan) => (
                <div
                  key={plan.tier}
                  className={`rounded-lg border p-5 flex flex-col justify-between space-y-4 ${
                    plan.featured
                      ? "border-[var(--accent)] bg-[var(--bg)] shadow-sm"
                      : "border-[var(--border)] bg-[var(--surface)]"
                  }`}
                >
                  <div className="space-y-2">
                    <p className="text-sm font-bold text-[var(--fg)]">{plan.name}</p>
                    <div className="flex items-baseline gap-1">
                      <span className="text-3xl font-bold font-mono-num text-[var(--fg)]">{plan.price}</span>
                      <span className="text-xs text-[var(--muted)]">{plan.unit}</span>
                    </div>
                    <ul className="space-y-1.5 pt-2 text-xs text-[var(--fg-2)] list-none p-0 m-0">
                      <li className="flex items-center gap-1.5">
                        <CheckCircle2 className="h-3.5 w-3.5 text-[var(--success)] shrink-0" aria-hidden="true" />
                        <span>{plan.audits}</span>
                      </li>
                      <li className="flex items-center gap-1.5">
                        <CheckCircle2 className="h-3.5 w-3.5 text-[var(--success)] shrink-0" aria-hidden="true" />
                        <span>{plan.l2}</span>
                      </li>
                      <li className="flex items-center gap-1.5">
                        <CheckCircle2 className="h-3.5 w-3.5 text-[var(--success)] shrink-0" aria-hidden="true" />
                        <span>{plan.extra}</span>
                      </li>
                    </ul>
                  </div>
                  <Link
                    href="/login?from=demo"
                    className={`tdg-btn w-full no-underline ${plan.featured ? "tdg-btn-primary" : ""}`}
                  >
                    {t("Start with 2 Free Audits", "免费注册试用 2 票")}
                  </Link>
                </div>
              ))}
            </div>
          </div>
        </section>
      </main>

      <footer className="border-t border-[var(--border)] py-6 text-center text-xs text-[var(--muted)]">
        <div className="mx-auto max-w-[1280px] px-4 flex flex-wrap items-center justify-between gap-2">
          <span>© 2026 TradeDocGuard · Deterministic Export Document Compliance</span>
          <span>
            {t(
              "Originals auto-wiped in 7 days by default · 180-day SHA-256 receipts",
              "上传原件默认 7 天自动擦除 · 保留 180 天脱敏 SHA-256 存证"
            )}
          </span>
        </div>
      </footer>
    </div>
  );
}
