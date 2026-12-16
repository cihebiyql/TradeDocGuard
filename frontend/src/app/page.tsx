"use client";

import React, { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  ArrowRight,
  Calculator,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  FileSpreadsheet,
  FileText,
  Globe,
  Image as ImageIcon,
  Mail,
  Play,
  ScanSearch,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { RULES_CATALOG, type RuleCategory } from "@/lib/rulesCatalog";
import { StatusBadge } from "@/components/StatusBadge";

const CORE_RULE_IDS = new Set(["R01", "R09", "R14", "R15", "R24", "R28"]);

export default function LandingPage() {
  const router = useRouter();
  const { locale, toggleLocale, t } = useI18n();
  const [ruleFilter, setRuleFilter] = useState<"ALL" | RuleCategory>("ALL");
  const [rulesExpanded, setRulesExpanded] = useState(false);
  const [billingRegion, setBillingRegion] = useState<"INTL_USD" | "CN_CNY">("INTL_USD");
  const [monthlyShipments, setMonthlyShipments] = useState<number>(25);
  const [errorRatePct, setErrorRatePct] = useState<number>(10);
  const [avgFeeUsd, setAvgFeeUsd] = useState<number>(200);
  const [avgFeeCny, setAvgFeeCny] = useState<number>(1400);

  const filteredRules = useMemo(() => {
    if (ruleFilter === "ALL") return RULES_CATALOG;
    return RULES_CATALOG.filter((r) => r.category === ruleFilter);
  }, [ruleFilter]);

  const isCollapsedAll = ruleFilter === "ALL" && !rulesExpanded;
  const displayedRules = useMemo(() => {
    if (isCollapsedAll) {
      return RULES_CATALOG.filter((r) => CORE_RULE_IDS.has(r.id));
    }
    return filteredRules;
  }, [isCollapsedAll, filteredRules]);

  const handleLaunchDemo = () => {
    router.push("/audits/demo");
  };

  const activeAvgFee = billingRegion === "INTL_USD" ? avgFeeUsd : avgFeeCny;
  const affectedShipmentsPerMonth = (monthlyShipments * errorRatePct) / 100;
  const estimatedMonthlyCost = Math.round(affectedShipmentsPerMonth * activeAvgFee);
  const estimatedAnnualCost = estimatedMonthlyCost * 12;

  return (
    <div className="min-h-screen bg-[var(--bg)] text-[var(--fg)]">
      {/* Top Public Navigation — 56px height, zero CTA competition */}
      <header className="sticky top-0 z-30 border-b border-[var(--border)] bg-[var(--surface)]/95 backdrop-blur-sm">
        <div className="mx-auto flex h-14 max-w-[1280px] items-center justify-between gap-4 px-4 sm:px-8">
          <Link href="/" className="flex items-center gap-2 font-bold text-[var(--accent)] no-underline">
            <ShieldCheck className="h-5 w-5 shrink-0" aria-hidden="true" />
            <span className="text-[15px] tracking-tight">TradeDocGuard</span>
          </Link>

          <nav
            aria-label={t("Primary navigation", "主导航")}
            className="hidden md:flex items-center gap-7 text-sm font-medium text-[var(--fg-2)]"
          >
            <a href="#how-it-works" className="hover:text-[var(--accent)] no-underline text-inherit">
              {t("How it works", "怎么用")}
            </a>
            <a href="#rules-matrix" className="hover:text-[var(--accent)] no-underline text-inherit">
              {t("Checks", "核对项")}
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
              aria-label={locale === "en" ? "Switch language to Chinese" : "切换界面语言为英文"}
            >
              <Globe className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>{locale === "en" ? "中文" : "EN"}</span>
            </button>
            <Link href="/login" className="tdg-btn py-1.5 px-3 text-xs no-underline whitespace-nowrap">
              {t("Sign In", "登录")}
            </Link>
          </div>
        </div>
      </header>

      <main>
        {/* Hero Section — 3-Second Comprehension on Desktop 1280×720 AND Mobile 375×667 */}
        <section className="mx-auto max-w-[1280px] px-4 pt-4 pb-8 sm:px-8 sm:py-10 lg:py-12">
          <div className="grid gap-3.5 sm:gap-6 lg:grid-cols-12 lg:gap-x-10 lg:gap-y-5 lg:items-center">
            {/* Block 1: Audience Eyebrow + Plain Headline + Human Value Copy */}
            <div className="lg:col-span-6 lg:col-start-1 lg:row-start-1 space-y-2 sm:space-y-3.5">
              <p className="text-[11px] sm:text-xs font-semibold uppercase tracking-[0.06em] text-[var(--accent)] m-0">
                {t("For exporters and freight forwarders", "出口企业与货代单证助手")}
              </p>

              <h1
                className={`${
                  locale === "zh-CN"
                    ? "text-[27px] sm:text-[32px] lg:text-[44px]"
                    : "text-[30px] sm:text-[42px] lg:text-[44px]"
                } font-bold tracking-[-0.025em] leading-[1.12] text-[var(--fg)] m-0`}
              >
                {t("Catch mistakes in your shipping documents.", "发货前，查出单据里的错误。")}
              </h1>

              <p className="text-[14px] sm:text-[15px] leading-[1.48] sm:leading-[1.6] text-[var(--fg-2)] max-w-xl m-0">
                {t(
                  "Compare invoices, packing lists, and draft bills of lading—across electronic PDFs, Excel files, scanned PDFs, and phone photos (JPG/PNG). See exact red-box evidence on the original file and generate a ready-to-send correction request.",
                  "把同一票货的发票、装箱单和提单草稿放在一起核对，支持电子 PDF、Excel、扫描件 PDF 与手机拍照单据（JPG/PNG）。自动找出金额、箱数、重量和抬头差异，直接红框定位原件并生成中英文勘误清单。"
                )}
              </p>
            </div>

            {/* Block 2: Signature Worked Commercial Invoice Visual (Above CTA on mobile 375×667, Right column on Desktop) */}
            <div className="lg:col-span-6 lg:col-start-7 lg:row-start-1 lg:row-span-2">
              <figure
                aria-label={t(
                  "Example commercial invoice showing a $50.00 line amount error highlighted in red",
                  "商业发票示例：红框标出第 1 行多算 50.00 美元"
                )}
                className="m-0 rounded-lg border border-[var(--border)] bg-[var(--surface)] shadow-[var(--elev-raised)] overflow-hidden"
              >
                {/* Miniature Document Header Bar */}
                <div className="flex items-center justify-between gap-2 border-b border-[var(--border-soft)] bg-[var(--surface-warm)] px-3.5 py-2 sm:px-5 sm:py-2.5">
                  <span className="font-mono-num text-[11px] font-semibold uppercase tracking-[0.06em] text-[var(--fg-2)] truncate">
                    <span className="sm:hidden">
                      {t("EXAMPLE · INVOICE · INV-2026-002", "示例 · 商业发票 · INV-2026-002")}
                    </span>
                    <span className="hidden sm:inline">
                      {t("EXAMPLE · COMMERCIAL INVOICE · INV-2026-002", "示例 · 商业发票 · INV-2026-002")}
                    </span>
                  </span>
                  <span className="font-mono-num text-[11px] text-[var(--muted)] shrink-0">
                    {t("Page 1", "第 1 页")}
                  </span>
                </div>

                {/* Miniature Invoice Paper Content */}
                <div className="px-3.5 py-3 sm:px-5 sm:py-4 space-y-2.5 sm:space-y-3.5">
                  <div className="flex items-baseline justify-between gap-2 text-xs">
                    <span className="font-medium text-[var(--fg)] truncate">
                      {t("Line 1 · Stainless Hex Flange Bolt M8x30", "第 1 行 · 不锈钢六角法兰螺栓 M8x30")}
                    </span>
                    <span className="font-mono-num text-[11px] text-[var(--muted)] shrink-0">USD</span>
                  </div>

                  {/* Crisp Invoice Ledger Row with Aligned Headers, Vermilion Evidence Frame & External Top Tag */}
                  <div className="rounded-md border border-[var(--border-soft)] bg-[var(--bg)]/60 px-3 py-2.5 sm:px-4 sm:py-3">
                    <div className="grid grid-cols-12 gap-2 border-b border-[var(--border-soft)] pb-1.5 text-[11px] font-medium text-[var(--muted)]">
                      <span className="col-span-3">{t("Qty", "数量")}</span>
                      <span className="col-span-4">{t("Unit Price", "单价")}</span>
                      <span className="col-span-5 text-right">{t("Invoice Amount", "发票金额")}</span>
                    </div>
                    <div className="grid grid-cols-12 items-center gap-2 pt-6 pb-0.5">
                      <span className="col-span-3 font-mono-num text-sm sm:text-[15px] font-semibold text-[var(--fg)]">
                        1,250
                      </span>
                      <span className="col-span-4 font-mono-num text-sm sm:text-[15px] font-semibold text-[var(--fg)]">
                        $14.80
                      </span>
                      <div className="col-span-5 text-right">
                        <div className="relative inline-block">
                          {/* External floating badge positioned cleanly ABOVE the red box — never covers digits */}
                          <span className="absolute -top-[20px] right-0 rounded-[3px] bg-[var(--danger)] px-1.5 py-0.5 font-mono-num text-[10px] font-bold leading-none text-white whitespace-nowrap">
                            {t("R01 · Mismatch", "R01 · 金额有误")}
                          </span>
                          <span className="inline-block rounded-[3px] border-2 border-[var(--danger)] bg-[var(--diff-del-bg)] px-2 py-0.5 font-mono-num text-[15px] sm:text-base font-bold text-[var(--fg)]">
                            $18,550.00
                          </span>
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* Single Crystal-Clear Calculation Strip */}
                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-soft)] pt-2.5 text-xs sm:text-[13px]">
                    <div className="text-[var(--fg-2)]">
                      <span>{t("Expected:", "应为：")} </span>
                      <span className="font-mono-num font-semibold text-[var(--fg)]">$18,500.00</span>
                      <span className="hidden sm:inline font-mono-num text-[11px] text-[var(--muted)]">
                        {" "}
                        (1,250 × $14.80)
                      </span>
                    </div>
                    <div className="inline-flex items-center gap-1.5 font-semibold text-[var(--danger)]">
                      <span className="h-2 w-2 rounded-full bg-[var(--danger)] shrink-0" aria-hidden="true" />
                      <span className="font-mono-num">
                        {t("+$50.00 overcharge", "多算了 $50.00")}
                      </span>
                    </div>
                  </div>
                </div>

                {/* Miniature Card Footer with Direct Jump to Interactive Demo */}
                <div className="flex items-center justify-between gap-2 border-t border-[var(--border-soft)] bg-[var(--surface-warm)]/65 px-3.5 py-2 sm:px-5 sm:py-2.5 text-[11px] sm:text-xs">
                  <span className="text-[var(--muted)] whitespace-nowrap">
                    <span className="sm:hidden">{t("Highlighted on original PDF", "原件红框定位")}</span>
                    <span className="hidden sm:inline">
                      {t("Highlighted directly on the original PDF", "直接红框定位在原始 PDF 页面")}
                    </span>
                  </span>
                  <button
                    type="button"
                    onClick={handleLaunchDemo}
                    className="inline-flex items-center gap-1 font-semibold text-[var(--accent)] hover:underline cursor-pointer bg-transparent border-0 p-0 shrink-0 whitespace-nowrap"
                  >
                    <span>{t("View original invoice", "查看原件定位")}</span>
                    <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                </div>
              </figure>
            </div>

            {/* Block 3: Primary CTA + Secondary Link + Quiet Trust Line */}
            <div className="lg:col-span-6 lg:col-start-1 lg:row-start-2 space-y-2.5 sm:space-y-3">
              <div className="flex flex-col sm:flex-row sm:items-center gap-2.5 sm:gap-4">
                <button
                  type="button"
                  onClick={handleLaunchDemo}
                  data-testid="launch-demo-btn"
                  className="tdg-btn tdg-btn-primary min-h-[44px] py-3 w-full sm:w-auto px-6 text-sm"
                >
                  <Play className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>{t("Try the demo", "查看演示")}</span>
                </button>

                <Link
                  href="/login?from=demo"
                  className="inline-flex items-center justify-center sm:justify-start gap-1.5 py-1.5 text-sm font-semibold text-[var(--accent)] hover:underline no-underline"
                >
                  <span>{t("Check my documents", "核对我的单据")}</span>
                  <ArrowRight className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span className="text-xs font-normal text-[var(--muted)]">
                    {t("(10 free checks · Beta)", "（公测免费送 10 票）")}
                  </span>
                </Link>
              </div>

              <p className="text-xs text-[var(--muted)] m-0">
                {t(
                  "No sign-up needed · Interactive sample shipment",
                  "免登录，无需上传文件 · 交互式示例单据"
                )}
              </p>

              <p className="text-xs text-[var(--fg-2)] border-t border-[var(--border-soft)] pt-2.5 m-0">
                {t(
                  "30 automated checks · Electronic PDF, Excel, Scanned PDF & Phone Photos (JPG/PNG) · Human review before submission",
                  "30 项自动核对 · 支持电子 PDF / Excel / 扫描件 PDF / 手机拍照（JPG/PNG）· 正式交单前人工复核"
                )}
              </p>
            </div>
          </div>
        </section>

        {/* 3-Step Visual Workflow — Immediately After Hero, Zero Acronym Barrier */}
        <section
          id="how-it-works"
          className="border-t border-[var(--border)] bg-[var(--surface)] py-10 sm:py-14"
        >
          <div className="mx-auto max-w-[1280px] px-4 sm:px-8 space-y-6">
            <div className="max-w-2xl space-y-1.5">
              <p className="text-xs font-semibold uppercase tracking-[0.06em] text-[var(--accent)] m-0">
                {t("How it works", "三步完成核对")}
              </p>
              <h2 className="text-2xl sm:text-[28px] font-bold tracking-[-0.015em] text-[var(--fg)] m-0">
                {t(
                  "From raw shipment files to a ready-to-send correction request.",
                  "把单据传进来，核对完直接发给工厂或货代修改。"
                )}
              </h2>
            </div>

            <div className="grid gap-5 md:grid-cols-3" data-testid="how-it-works-steps">
              {/* Step 01 */}
              <article className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-5 flex flex-col justify-between gap-4">
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="font-mono-num text-xs font-bold tracking-[0.06em] text-[var(--accent)]">
                      01
                    </span>
                    <FileText className="h-4 w-4 text-[var(--muted)]" aria-hidden="true" />
                  </div>
                  <h3 className="text-base font-bold text-[var(--fg)] m-0">
                    {t("Add documents for one shipment", "上传同一票货的单据")}
                  </h3>
                  <p className="text-[13px] leading-relaxed text-[var(--fg-2)] m-0">
                    {t(
                      "Upload the commercial invoice, packing list, and draft bill of lading together—electronic PDF, Excel (.xlsx/.xls), scanned PDF, or mobile photo (JPG/PNG). Add an L/C or PO when applicable.",
                      "把同一票货的商业发票、装箱单和提单草稿一起传进来，支持电子 PDF、Excel、扫描件 PDF 及手机拍照单据（JPG/PNG），如有信用证或采购订单也可一并核对。"
                    )}
                  </p>
                </div>

                {/* Mini visual chips */}
                <div className="rounded-md border border-[var(--border-soft)] bg-[var(--surface)] p-3 space-y-2">
                  <div className="flex items-center justify-between text-xs">
                    <span className="inline-flex items-center gap-1.5 font-medium text-[var(--fg)]">
                      <FileText className="h-3.5 w-3.5 text-[var(--accent)]" aria-hidden="true" />
                      {t("Commercial Invoice", "商业发票")}
                    </span>
                    <span className="font-mono-num text-[11px] text-[var(--muted)]">PDF / JPG / PNG</span>
                  </div>
                  <div className="flex items-center justify-between border-t border-[var(--border-soft)] pt-2 text-xs">
                    <span className="inline-flex items-center gap-1.5 font-medium text-[var(--fg)]">
                      <FileSpreadsheet className="h-3.5 w-3.5 text-[var(--success)]" aria-hidden="true" />
                      {t("Packing List", "装箱单")}
                    </span>
                    <span className="font-mono-num text-[11px] text-[var(--muted)]">Excel (.xlsx)</span>
                  </div>
                  <div className="flex items-center justify-between border-t border-[var(--border-soft)] pt-2 text-xs">
                    <span className="inline-flex items-center gap-1.5 font-medium text-[var(--fg)]">
                      <ImageIcon className="h-3.5 w-3.5 text-[var(--accent)]" aria-hidden="true" />
                      {t("Draft Bill of Lading", "提单草稿")}
                    </span>
                    <span className="font-mono-num text-[11px] text-[var(--muted)]">
                      {t("PDF / Scan / Photo", "电子 PDF / 扫描件 / 拍照")}
                    </span>
                  </div>
                </div>
              </article>

              {/* Step 02 */}
              <article className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-5 flex flex-col justify-between gap-4">
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="font-mono-num text-xs font-bold tracking-[0.06em] text-[var(--accent)]">
                      02
                    </span>
                    <ScanSearch className="h-4 w-4 text-[var(--muted)]" aria-hidden="true" />
                  </div>
                  <h3 className="text-base font-bold text-[var(--fg)] m-0">
                    {t("Check highlighted differences in the original", "点击差异，直接核对原件")}
                  </h3>
                  <p className="text-[13px] leading-relaxed text-[var(--fg-2)] m-0">
                    {t(
                      "Select any mismatch to jump straight to the exact PDF or photo red box or Excel cell, so you can verify figures in seconds.",
                      "点选任意一条异常，右侧立即跳到对应的 PDF / 拍照件红框或 Excel 单元格，不用再人工翻页对照。"
                    )}
                  </p>
                </div>

                {/* Mini comparison ledger */}
                <div className="rounded-md border border-[var(--border-soft)] bg-[var(--surface)] p-3 space-y-2 text-xs">
                  <div className="space-y-0.5">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-[var(--fg)]">
                        {t("Total cartons", "跨单总箱数")}
                      </span>
                      <span className="font-mono-num text-[11px] text-[var(--danger)] font-semibold">
                        120 vs 122
                      </span>
                    </div>
                    <p className="font-mono-num text-[11px] text-[var(--muted)] m-0">
                      {t("Invoice & B/L: 120 · Packing List: 122", "发票与提单：120 箱 · 装箱单：122 箱")}
                    </p>
                  </div>

                  <div className="border-t border-[var(--border-soft)] pt-2 space-y-0.5">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-[var(--fg)]">
                        {t("Weight inversion", "净重大于毛重")}
                      </span>
                      <span className="font-mono-num text-[11px] text-[var(--danger)] font-semibold">
                        {t("Row 10", "第 10 行")}
                      </span>
                    </div>
                    <p className="font-mono-num text-[11px] text-[var(--muted)] m-0">
                      {t("Net 420.5 kg > Gross 410.0 kg", "净重 420.5 kg > 毛重 410.0 kg")}
                    </p>
                  </div>
                </div>
              </article>

              {/* Step 03 */}
              <article className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-5 flex flex-col justify-between gap-4">
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="font-mono-num text-xs font-bold tracking-[0.06em] text-[var(--accent)]">
                      03
                    </span>
                    <Mail className="h-4 w-4 text-[var(--muted)]" aria-hidden="true" />
                  </div>
                  <h3 className="text-base font-bold text-[var(--fg)] m-0">
                    {t("Send a bilingual correction request", "一键复制中英文勘误清单发给工厂或货代")}
                  </h3>
                  <p className="text-[13px] leading-relaxed text-[var(--fg-2)] m-0">
                    {t(
                      "Copy a clear English, Chinese, or bilingual correction list ready to paste into email or chat for your supplier or forwarder.",
                      "自动生成条理清晰的英文、中文或中英双语修改说明，直接复制发邮件或微信给工厂与货代。"
                    )}
                  </p>
                </div>

                {/* Authentic miniature correction email preview */}
                <div className="rounded-md border border-[var(--border-soft)] bg-[var(--surface)] overflow-hidden text-[11px]">
                  <div className="border-b border-[var(--border-soft)] bg-[var(--surface-warm)]/80 px-3 py-1.5 font-mono-num text-[var(--fg-2)] truncate">
                    {t("Subject: Corrections for INV-2026-002", "主题：INV-2026-002 单据核对与修改清单")}
                  </div>
                  <div className="p-3 space-y-1.5 text-[var(--fg-2)] leading-snug">
                    <p className="m-0">
                      {t(
                        "1. Invoice line 1 shows $18,550.00 (1,250 × $14.80 = $18,500.00). Please confirm.",
                        "1. 发票第 1 行金额为 $18,550.00，按 1,250 × $14.80 应为 $18,500.00，请核实修改。"
                      )}
                    </p>
                    <p className="m-0">
                      {t(
                        "2. Packing list row 10: net weight 420.5 kg exceeds gross weight 410.0 kg.",
                        "2. 装箱单第 10 行净重 420.5 kg 大于毛重 410.0 kg，请确认实际重量。"
                      )}
                    </p>
                  </div>
                </div>
              </article>
            </div>
          </div>
        </section>

        {/* 30 Automated Checks Inventory */}
        <section id="rules-matrix" className="border-t border-[var(--border)] bg-[var(--bg)] py-12 sm:py-14">
          <div className="mx-auto max-w-[1280px] px-4 sm:px-8 space-y-6">
            <div className="max-w-2xl space-y-1.5">
              <p className="text-xs font-semibold uppercase tracking-[0.06em] text-[var(--accent)] m-0">
                {t("Complete check coverage", "完整核对清单")}
              </p>
              <h2 className="text-2xl sm:text-[28px] font-bold tracking-[-0.015em] text-[var(--fg)] m-0">
                {t("30 automated checks across every shipment", "30 项出口单证自动核对")}
              </h2>
              <p className="text-sm text-[var(--fg-2)] m-0">
                {t(
                  "Every amount, weight, carton count, company name, and shipment deadline is checked with exact decimal math and character-level comparison.",
                  "每票单据的金额、重量、箱数、公司抬头与装船交单日期，均由精确数值运算与逐字比对自动核验。"
                )}
              </p>
            </div>

            <div className="flex flex-wrap gap-2" role="tablist" aria-label={t("Check category filter", "核对分类筛选")}>
              {(
                [
                  ["ALL", t("All (30)", "全部（30）")],
                  ["ARITHMETIC", t("Amounts & Totals (8)", "金额与合计（8）")],
                  ["PHYSICAL", t("Weights & Compliance (5)", "重量与合规（5）")],
                  ["CROSS_DOC", t("Cross-Document (9)", "跨单核对（9）")],
                  ["ENTITY_DIFF", t("Company Details (4)", "企业抬头核对（4）")],
                  ["DATE_LOGIC", t("Dates & Deadlines (4)", "日期与交单期限（4）")],
                ] as const
              ).map(([cat, lbl]) => (
                <button
                  key={cat}
                  type="button"
                  role="tab"
                  aria-selected={ruleFilter === cat}
                  data-testid={`rule-filter-${cat}`}
                  onClick={() => setRuleFilter(cat)}
                  className={`rounded-full px-3.5 py-1.5 text-xs font-semibold border cursor-pointer transition-colors ${
                    ruleFilter === cat
                      ? "border-[var(--accent)] bg-[var(--accent)] text-white"
                      : "border-[var(--border-control)] bg-[var(--surface)] text-[var(--fg-2)] hover:text-[var(--fg)] hover:border-[var(--fg-2)]"
                  }`}
                >
                  {lbl}
                </button>
              ))}
            </div>

            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3" data-testid="rules-matrix-grid">
              {displayedRules.map((r) => (
                <div
                  key={r.id}
                  data-testid={`rule-item-${r.id}`}
                  className="rounded-md border border-[var(--border)] bg-[var(--surface)] p-4 space-y-1.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono-num text-xs font-bold text-[var(--accent)]">{r.id}</span>
                    <StatusBadge
                      kind={r.severity}
                      label={
                        r.severity === "P0"
                          ? t("Critical", "重要差异")
                          : t("Warning", "提醒复核")
                      }
                    />
                  </div>
                  <p className="text-sm font-semibold text-[var(--fg)] m-0">
                    {locale === "zh-CN" ? r.zh : r.en}
                  </p>
                  <p className="text-xs leading-relaxed text-[var(--muted)] m-0">
                    {locale === "zh-CN" ? r.explanationZh : r.explanationEn}
                  </p>
                </div>
              ))}
            </div>

            {ruleFilter === "ALL" && (
              <div className="flex justify-center pt-1">
                <button
                  type="button"
                  data-testid="toggle-all-rules-btn"
                  aria-expanded={rulesExpanded}
                  onClick={() => setRulesExpanded((v) => !v)}
                  className="tdg-btn py-2 px-4 text-xs"
                >
                  {rulesExpanded ? (
                    <>
                      <span>{t("Show fewer checks", "收起部分规则")}</span>
                      <ChevronUp className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    </>
                  ) : (
                    <>
                      <span>
                        {t(
                          "Show all 30 checks (24 more)",
                          "展开查看全部 30 项核对规则（其余 24 项）"
                        )}
                      </span>
                      <ChevronDown className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    </>
                  )}
                </button>
              </div>
            )}
          </div>
        </section>

        {/* Honest Correction Cost Estimator (P1-23) */}
        <section id="roi-calc" className="border-t border-[var(--border)] bg-[var(--surface)] py-12 sm:py-14">
          <div className="mx-auto max-w-[1280px] px-4 sm:px-8">
            <div className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-5 sm:p-7 grid gap-6 lg:grid-cols-12 items-start">
              <div className="lg:col-span-7 space-y-4">
                <div className="space-y-1.5">
                  <div className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-[0.06em] text-[var(--accent)]">
                    <Calculator className="h-4 w-4" aria-hidden="true" />
                    <span>{t("Correction cost estimator", "单证差错费用估算")}</span>
                  </div>
                  <h2 className="text-xl sm:text-2xl font-bold tracking-[-0.015em] text-[var(--fg)] m-0">
                    {t(
                      "Estimate the cost of document corrections.",
                      "算一算单证差错可能产生的费用。"
                    )}
                  </h2>
                  <p className="text-[13px] text-[var(--fg-2)] m-0">
                    {t(
                      "Enter your own monthly volume, typical correction rate, and average amendment or discrepancy fee.",
                      "按您自己的月发运票数、预计差错比例和单次改单或不符点费用进行透明试算。"
                    )}
                  </p>
                </div>

                <div className="grid gap-4 sm:grid-cols-3 pt-1">
                  {/* Input 1: Monthly Shipments */}
                  <div className="space-y-1.5">
                    <label htmlFor="calc-shipments" className="flex items-center justify-between text-xs font-semibold text-[var(--fg-2)]">
                      <span>{t("Monthly shipments", "月发运票数")}</span>
                      <span className="font-mono-num text-[var(--accent)] font-bold">{monthlyShipments}</span>
                    </label>
                    <input
                      id="calc-shipments"
                      type="range"
                      min={5}
                      max={250}
                      step={5}
                      value={monthlyShipments}
                      onChange={(e) => setMonthlyShipments(Number(e.target.value))}
                      className="w-full accent-[var(--accent)] cursor-pointer"
                    />
                    <div className="flex justify-between font-mono-num text-[11px] text-[var(--muted)]">
                      <span>5</span>
                      <span>250</span>
                    </div>
                  </div>

                  {/* Input 2: Error Rate % */}
                  <div className="space-y-1.5">
                    <label htmlFor="calc-error-rate" className="flex items-center justify-between text-xs font-semibold text-[var(--fg-2)]">
                      <span>{t("Error rate", "预计差错率")}</span>
                      <span className="font-mono-num text-[var(--accent)] font-bold">{errorRatePct}%</span>
                    </label>
                    <input
                      id="calc-error-rate"
                      type="range"
                      min={2}
                      max={30}
                      step={1}
                      value={errorRatePct}
                      onChange={(e) => setErrorRatePct(Number(e.target.value))}
                      className="w-full accent-[var(--accent)] cursor-pointer"
                    />
                    <div className="flex justify-between font-mono-num text-[11px] text-[var(--muted)]">
                      <span>2%</span>
                      <span>30%</span>
                    </div>
                  </div>

                  {/* Input 3: Average Amendment / Discrepancy Fee */}
                  <div className="space-y-1.5">
                    <label htmlFor="calc-avg-fee" className="flex items-center justify-between text-xs font-semibold text-[var(--fg-2)]">
                      <span>{t("Avg. fee / issue", "均次改单费")}</span>
                      <span className="font-mono-num text-[var(--accent)] font-bold">
                        {billingRegion === "INTL_USD"
                          ? `$${avgFeeUsd}`
                          : `¥${avgFeeCny.toLocaleString()}`}
                      </span>
                    </label>
                    {billingRegion === "INTL_USD" ? (
                      <input
                        id="calc-avg-fee"
                        type="range"
                        min={50}
                        max={500}
                        step={25}
                        value={avgFeeUsd}
                        onChange={(e) => setAvgFeeUsd(Number(e.target.value))}
                        className="w-full accent-[var(--accent)] cursor-pointer"
                      />
                    ) : (
                      <input
                        id="calc-avg-fee"
                        type="range"
                        min={350}
                        max={3500}
                        step={150}
                        value={avgFeeCny}
                        onChange={(e) => setAvgFeeCny(Number(e.target.value))}
                        className="w-full accent-[var(--accent)] cursor-pointer"
                      />
                    )}
                    <div className="flex justify-between font-mono-num text-[11px] text-[var(--muted)]">
                      <span>{billingRegion === "INTL_USD" ? "$50" : "¥350"}</span>
                      <span>{billingRegion === "INTL_USD" ? "$500" : "¥3,500"}</span>
                    </div>
                  </div>
                </div>
              </div>

              {/* Transparent Formula & Output Panel */}
              <div className="lg:col-span-5 rounded-md border border-[var(--border)] bg-[var(--surface)] p-5 space-y-3">
                <div className="space-y-0.5">
                  <p className="text-xs font-medium text-[var(--muted)] m-0">
                    {t("Estimated monthly correction cost", "预估月度单证改错费用")}
                  </p>
                  <p className="text-3xl font-bold font-mono-num text-[var(--fg)] m-0" data-testid="roi-monthly-estimate">
                    {billingRegion === "INTL_USD"
                      ? `$${estimatedMonthlyCost.toLocaleString()} / mo`
                      : `¥${estimatedMonthlyCost.toLocaleString()} / 月`}
                  </p>
                  <p className="text-xs font-mono-num text-[var(--muted)] m-0">
                    {billingRegion === "INTL_USD"
                      ? t(`≈ $${estimatedAnnualCost.toLocaleString()} per year`, `约合每年 $${estimatedAnnualCost.toLocaleString()}`)
                      : t(`≈ ¥${estimatedAnnualCost.toLocaleString()} per year`, `约合每年 ¥${estimatedAnnualCost.toLocaleString()}`)}
                  </p>
                </div>

                <div className="rounded border border-[var(--border-soft)] bg-[var(--surface-warm)]/70 p-3 text-xs space-y-1">
                  <p className="font-semibold text-[var(--fg)] m-0">
                    {t("Formula", "计算公式")}
                  </p>
                  <p className="font-mono-num text-[var(--fg-2)] m-0">
                    {billingRegion === "INTL_USD"
                      ? `${monthlyShipments} × ${errorRatePct}% (${affectedShipmentsPerMonth.toFixed(1)}) × $${avgFeeUsd} = $${estimatedMonthlyCost.toLocaleString()}`
                      : `${monthlyShipments} 票 × ${errorRatePct}%（${affectedShipmentsPerMonth.toFixed(1)} 票）× ¥${avgFeeCny.toLocaleString()} = ¥${estimatedMonthlyCost.toLocaleString()}`}
                  </p>
                </div>

                <p className="text-[11px] leading-relaxed text-[var(--muted)] m-0">
                  {t(
                    "Illustrative estimate based solely on your inputs. Typical bill of lading amendment fees ($100–$150) and L/C discrepancy fees ($75–$350) vary by carrier and bank.",
                    "以上仅根据您填写的参数估算。常见提单改单费（约 $100–$150）与信用证银行不符点费（约 $75–$350）因船公司和银行而异。"
                  )}
                </p>
              </div>
            </div>
          </div>
        </section>

        {/* Pricing Section — Billing Region Strictly Decoupled from UI Language */}
        <section id="pricing" className="border-t border-[var(--border)] bg-[var(--bg)] py-12 sm:py-14">
          <div className="mx-auto max-w-[1280px] px-4 sm:px-8 space-y-6">
            <div className="flex flex-wrap items-end justify-between gap-4">
              <div className="space-y-1">
                <p className="text-xs font-semibold uppercase tracking-[0.06em] text-[var(--accent)] m-0">
                  {t("Pricing", "价格方案")}
                </p>
                <h2 className="text-2xl sm:text-[28px] font-bold tracking-[-0.015em] text-[var(--fg)] m-0">
                  {t(
                    "Start free during public beta — 10 shipments/month",
                    "公测期每月免费送 10 票（含扫描件 OCR）"
                  )}
                </h2>
                <p className="text-xs text-[var(--muted)] m-0">
                  {t(
                    "Choose your billing currency below. Switching site language (EN / 中文) never changes your billing currency.",
                    "在右侧选择结算币种。切换页面语言（EN / 中文）不会改变您的结算币种。"
                  )}
                </p>
              </div>

              <div
                className="inline-flex rounded-md border border-[var(--border-control)] bg-[var(--surface)] p-0.5"
                role="group"
                aria-label={t("Billing currency", "结算币种")}
              >
                <button
                  type="button"
                  onClick={() => setBillingRegion("INTL_USD")}
                  aria-pressed={billingRegion === "INTL_USD"}
                  data-testid="pricing-region-usd"
                  className={`rounded px-3 py-1.5 text-xs font-semibold cursor-pointer border-0 transition-colors ${
                    billingRegion === "INTL_USD"
                      ? "bg-[var(--accent)] text-white"
                      : "bg-transparent text-[var(--fg-2)] hover:text-[var(--fg)]"
                  }`}
                >
                  {t("International (USD)", "海外结算（USD）")}
                </button>
                <button
                  type="button"
                  onClick={() => setBillingRegion("CN_CNY")}
                  aria-pressed={billingRegion === "CN_CNY"}
                  data-testid="pricing-region-cny"
                  className={`rounded px-3 py-1.5 text-xs font-semibold cursor-pointer border-0 transition-colors ${
                    billingRegion === "CN_CNY"
                      ? "bg-[var(--accent)] text-white"
                      : "bg-transparent text-[var(--fg-2)] hover:text-[var(--fg)]"
                  }`}
                >
                  {t("Mainland China (CNY · VAT Invoice)", "中国大陆（CNY · 对公开票）")}
                </button>
              </div>
            </div>

            {/* Public Beta Free Tier Strip */}
            <div
              data-testid="pricing-free-beta-bar"
              className="rounded-lg border border-[var(--accent)]/40 bg-[var(--surface-warm)]/80 px-5 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-4"
            >
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex items-center gap-1 rounded-full bg-[var(--accent)] px-2.5 py-0.5 text-[11px] font-semibold text-white">
                    <Sparkles className="h-3 w-3" aria-hidden="true" />
                    <span>{t("Free Public Beta", "公测免费版")}</span>
                  </span>
                  <span className="font-mono-num text-lg font-bold text-[var(--fg)]">
                    {billingRegion === "INTL_USD" ? "$0" : "¥0"}
                  </span>
                  <span className="text-xs text-[var(--muted)]">{t("/ month", "/ 月")}</span>
                </div>
                <p className="text-xs text-[var(--fg-2)] m-0">
                  {t(
                    "10 shipments / month + 10 scanned & photo OCR pages · No credit card required · One-click sample shipment included",
                    "每月免费 10 票 + 10 页扫描件/拍照 OCR · 无需绑卡 · 支持一键载入示例单据"
                  )}
                </p>
              </div>
              <Link
                href={`/login?from=pricing&region=${billingRegion}`}
                data-testid="pricing-cta-FREE"
                className="tdg-btn tdg-btn-primary min-h-[40px] py-2 px-4 text-xs no-underline shrink-0 whitespace-nowrap"
              >
                {t("Start free (10 checks)", "免费注册领 10 票")}
              </Link>
            </div>

            <div className="grid gap-4 md:grid-cols-3" data-testid="pricing-grid">
              {[
                {
                  tier: "EXPORTER",
                  name: t("Starter", "轻享版"),
                  price: billingRegion === "INTL_USD" ? "$9" : "¥29",
                  unit: t("/ month", "/ 月"),
                  audits: t("30 shipments / month (+10% buffer)", "30 票 / 月（含 10% 弹性缓冲）"),
                  ocr: t(
                    "30 scanned & photo OCR pages / month included (PDF, Excel, JPG/PNG)",
                    "含 30 页/月扫描件与拍照单据 OCR（电子 PDF / Excel / JPG / PNG 全支持）"
                  ),
                  extra: t("2 team seats · Configurable retention window", "2 个团队席位 · 支持自定义原件留存周期"),
                },
                {
                  tier: "FORWARDER",
                  name: t("Forwarder Pro", "货代专业版"),
                  price: billingRegion === "INTL_USD" ? "$29" : "¥129",
                  unit: t("/ month", "/ 月"),
                  audits: t("150 shipments / month (+10% buffer)", "150 票 / 月（含 10% 弹性缓冲）"),
                  ocr: t(
                    "150 scanned & photo OCR pages / month included (PDF, Excel, JPG/PNG)",
                    "含 150 页/月扫描件与拍照单据 OCR（电子 PDF / Excel / JPG / PNG 全支持）"
                  ),
                  extra: t("5 team seats · White-label correction list & draft PDF", "5 个团队席位 · 白牌勘误清单与复核草稿 PDF"),
                  featured: true,
                },
                {
                  tier: "ENTERPRISE",
                  name: t("Team", "团队版"),
                  price: billingRegion === "INTL_USD" ? "$99" : "¥499",
                  unit: t("/ month", "/ 月"),
                  audits: t("500 shipments / month (+10% buffer)", "500 票 / 月（含 10% 弹性缓冲）"),
                  ocr: t(
                    "500 scanned & photo OCR pages / month included (PDF, Excel, JPG/PNG)",
                    "含 500 页/月扫描件与拍照单据 OCR（电子 PDF / Excel / JPG / PNG 全支持）"
                  ),
                  extra: t("20 team seats · Custom retention & white-label", "20 个团队席位 · 定制留存与白牌输出"),
                },
              ].map((plan) => (
                <div
                  key={plan.tier}
                  className={`rounded-lg border p-5 flex flex-col justify-between space-y-5 ${
                    plan.featured
                      ? "border-[var(--accent)] bg-[var(--surface)] shadow-[var(--elev-raised)]"
                      : "border-[var(--border)] bg-[var(--surface)]"
                  }`}
                >
                  <div className="space-y-2.5">
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-sm font-bold text-[var(--fg)] m-0">{plan.name}</p>
                      {plan.featured && (
                        <span className="rounded-full border border-[var(--accent)] bg-[var(--surface-warm)] px-2 py-0.5 text-[11px] font-semibold text-[var(--accent)]">
                          {t("Most popular", "常用方案")}
                        </span>
                      )}
                    </div>
                    <div className="flex items-baseline gap-1">
                      <span className="text-3xl font-bold font-mono-num text-[var(--fg)]">{plan.price}</span>
                      <span className="text-xs text-[var(--muted)]">{plan.unit}</span>
                    </div>
                    <ul className="space-y-2 pt-2 text-xs text-[var(--fg-2)] list-none p-0 m-0">
                      <li className="flex items-start gap-2">
                        <CheckCircle2 className="h-3.5 w-3.5 text-[var(--success)] shrink-0 mt-0.5" aria-hidden="true" />
                        <span>{plan.audits}</span>
                      </li>
                      <li className="flex items-start gap-2">
                        <CheckCircle2 className="h-3.5 w-3.5 text-[var(--success)] shrink-0 mt-0.5" aria-hidden="true" />
                        <span>{plan.ocr}</span>
                      </li>
                      <li className="flex items-start gap-2">
                        <CheckCircle2 className="h-3.5 w-3.5 text-[var(--success)] shrink-0 mt-0.5" aria-hidden="true" />
                        <span>{plan.extra}</span>
                      </li>
                    </ul>
                  </div>

                  <Link
                    href={`/login?from=pricing&region=${billingRegion}`}
                    data-testid={`pricing-cta-${plan.tier}`}
                    className={`tdg-btn min-h-[44px] py-3 w-full no-underline ${plan.featured ? "tdg-btn-primary" : ""}`}
                  >
                    {t("Start free (10 checks)", "免费注册领 10 票")}
                  </Link>
                </div>
              ))}
            </div>
          </div>
        </section>
      </main>

      <footer className="border-t border-[var(--border)] bg-[var(--surface)] py-6 text-xs text-[var(--muted)]">
        <div className="mx-auto max-w-[1280px] px-4 sm:px-8 flex flex-wrap items-center justify-between gap-2">
          <span>
            {t(
              "© 2026 TradeDocGuard · Export shipping document pre-check assistant",
              "© 2026 TradeDocGuard · 出口单证发单前核对助手"
            )}
          </span>
          <span>
            {t(
              "Pre-check assistance only · Always verify figures before customs or bank submission",
              "本工具仅作发单前辅助核对 · 正式报关或银行交单前请由经办人复核确认"
            )}
          </span>
        </div>
      </footer>
    </div>
  );
}
