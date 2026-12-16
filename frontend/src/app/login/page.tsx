"use client";

import React, { Suspense, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Eye, EyeOff, Globe, ShieldCheck, X } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/authContext";
import { useI18n } from "@/lib/i18n";
import { sanitizeRedirectPath, validatePassword } from "@/lib/validators";
import type { BillingRegion, UserDTO } from "@/lib/types";

function parseRegionParam(raw: string | null | undefined): BillingRegion | null {
  if (!raw) return null;
  const upper = raw.trim().toUpperCase();
  if (upper === "CN_CNY") return "CN_CNY";
  if (upper === "INTL_USD") return "INTL_USD";
  return null;
}

function localizePasswordValidation(
  pw: string,
  t: (en: string, zh: string) => string
): string | null {
  const err = validatePassword(pw);
  if (!err) return null;
  if (/required/i.test(err)) {
    return t("Please enter a password.", "请设置登录密码。");
  }
  if (/at least 8/i.test(err)) {
    return t("Password must be at least 8 characters.", "密码至少需要 8 位字符。");
  }
  if (/72 characters/i.test(err)) {
    return t("Password must be 72 characters or fewer.", "密码不能超过 72 位字符。");
  }
  if (/letters and numbers/i.test(err)) {
    return t("Password must include both letters and numbers.", "密码必须同时包含字母和数字。");
  }
  return t(err, "密码格式不符合安全要求，请包含字母和数字且不少于 8 位。");
}

function localizeAuthError(
  err: unknown,
  tab: "login" | "register",
  t: (en: string, zh: string) => string
): string {
  if (err instanceof ApiError) {
    const raw = (err.message || "").toLowerCase();
    if (err.status === 401 || raw.includes("invalid credentials") || raw.includes("incorrect")) {
      return t(
        "Incorrect email or password. Please check your details and try again.",
        "邮箱或密码不正确，请核对后重试。"
      );
    }
    if (err.status === 409 || raw.includes("already registered") || raw.includes("already exists")) {
      return t(
        "An account with this email already exists. Try signing in instead.",
        "该企业邮箱已注册，请直接切换到登录。"
      );
    }
    if (err.status === 429 || raw.includes("too many") || raw.includes("rate limit")) {
      return t(
        "Too many attempts. Please wait a minute before trying again.",
        "尝试次数过多，请稍等 1 分钟后再试。"
      );
    }
    if (err.status === 422) {
      if (raw.includes("password")) {
        return t(
          "Password must be at least 8 characters and include both letters and numbers.",
          "密码至少 8 位，且须同时包含字母和数字。"
        );
      }
      if (raw.includes("email")) {
        return t("Please enter a valid work email address.", "请输入有效的企业邮箱地址。");
      }
      if (raw.includes("workspace") || raw.includes("company")) {
        return t("Please enter a valid company name (at least 2 characters).", "请输入有效的公司名称（至少 2 个字符）。");
      }
      if (raw.includes("terms")) {
        return t("Please accept the Terms & Privacy Summary before continuing.", "请先同意服务条款与隐私留存说明。");
      }
      return t(
        "Some details could not be verified. Please check the form and try again.",
        "提交的信息未通过校验，请检查表单内容后重试。"
      );
    }
    if (err.status >= 500) {
      return t(
        "Our server ran into a temporary issue. Please try again in a moment.",
        "服务暂时遇到异常，请稍后再试。"
      );
    }
    return tab === "register"
      ? t("Could not create your account right now. Please try again.", "暂时无法创建账号，请稍后重试。")
      : t("Sign in failed. Please check your email and password.", "登录失败，请核对邮箱与密码后重试。");
  }
  return t(
    "Unable to reach the server. Please check your network connection and try again.",
    "无法连接到服务器，请检查网络后重试。"
  );
}

function LoginFormInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { setUserDirect, refreshQuota } = useAuth();
  const { locale, toggleLocale, t } = useI18n();

  const fromParam = searchParams?.get("from");
  const fromDemo = fromParam === "demo";
  const fromPricing = fromParam === "pricing";
  const regionFromUrl = parseRegionParam(searchParams?.get("region"));
  const rawRedirect = searchParams?.get("redirect");
  const safeRedirect = sanitizeRedirectPath(rawRedirect);

  const [tab, setTab] = useState<"login" | "register">(fromDemo || fromPricing ? "register" : "login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [workspaceName, setWorkspaceName] = useState("");
  const [billingRegion, setBillingRegion] = useState<BillingRegion>(regionFromUrl ?? "INTL_USD");
  const [termsAccepted, setTermsAccepted] = useState(false);
  const [termsModalOpen, setTermsModalOpen] = useState(false);
  const [showPw, setShowPw] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [serverError, setServerError] = useState<string | null>(null);

  const emailRef = useRef<HTMLInputElement>(null);
  const pwRef = useRef<HTMLInputElement>(null);
  const termsTriggerRef = useRef<HTMLButtonElement>(null);
  const termsCloseRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (fromDemo || fromPricing) {
      setTab("register");
    }
  }, [fromDemo, fromPricing]);

  useEffect(() => {
    if (regionFromUrl) {
      setBillingRegion(regionFromUrl);
    }
  }, [regionFromUrl]);

  useEffect(() => {
    if (!termsModalOpen) return;
    termsCloseRef.current?.focus();
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        setTermsModalOpen(false);
        termsTriggerRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [termsModalOpen]);

  const closeTermsModal = (accept = false) => {
    if (accept) {
      setTermsAccepted(true);
      setFieldErrors((prev) => {
        if (!prev.terms) return prev;
        const next = { ...prev };
        delete next.terms;
        return next;
      });
    }
    setTermsModalOpen(false);
    termsTriggerRef.current?.focus();
  };

  const switchTab = (next: "login" | "register") => {
    // Preserve typed email; clear password, errors, and reset visibility to masked (C-UI-05)
    setTab(next);
    setPassword("");
    setConfirmPassword("");
    setShowPw(false);
    setFieldErrors({});
    setServerError(null);
  };

  const validateFields = (): boolean => {
    const errs: Record<string, string> = {};
    const em = email.trim();
    if (!em || !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(em)) {
      errs.email = t("Please enter a valid work email address.", "请输入有效的企业邮箱地址。");
    }
    if (tab === "register") {
      const pwErr = localizePasswordValidation(password, t);
      if (pwErr) errs.password = pwErr;
      if (password !== confirmPassword) {
        errs.confirmPassword = t("Passwords do not match.", "两次输入的密码不一致。");
      }
      if (workspaceName.trim().length < 2) {
        errs.workspaceName = t("Company name must be at least 2 characters.", "公司名称至少需要 2 个字符。");
      }
      if (!termsAccepted) {
        errs.terms = t(
          "Please accept the Terms & Privacy Summary to create your account.",
          "请先勾选同意服务条款与隐私留存说明。"
        );
      }
    } else if (!password.trim()) {
      errs.password = t("Please enter your password.", "请输入登录密码。");
    }
    setFieldErrors(errs);
    if (errs.email) emailRef.current?.focus();
    else if (errs.password) pwRef.current?.focus();
    return Object.keys(errs).length === 0;
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submitting) return;
    setServerError(null);
    if (!validateFields()) return;

    setSubmitting(true);
    try {
      if (tab === "register") {
        const registerTarget = rawRedirect
          ? safeRedirect
          : fromDemo || fromPricing
            ? "/audits/new"
            : safeRedirect;
        const res = await apiFetch<{ user: UserDTO; redirect: string }>("/api/v1/auth/register", {
          method: "POST",
          skipReauth: true,
          body: JSON.stringify({
            email: email.trim(),
            password,
            workspace_name: workspaceName.trim(),
            billing_region: billingRegion,
            locale,
            terms_accepted: true,
            redirect: registerTarget,
          }),
        });
        setUserDirect(res.user);
        void refreshQuota();
        router.push(rawRedirect ? safeRedirect : fromDemo || fromPricing ? "/audits/new" : sanitizeRedirectPath(res.redirect));
      } else {
        const res = await apiFetch<{ user: UserDTO; redirect: string }>("/api/v1/auth/login", {
          method: "POST",
          skipReauth: true,
          body: JSON.stringify({
            email: email.trim(),
            password,
            redirect: safeRedirect,
          }),
        });
        setUserDirect(res.user);
        void refreshQuota();
        router.push(sanitizeRedirectPath(res.redirect));
      }
    } catch (err) {
      setServerError(localizeAuthError(err, tab, t));
    } finally {
      setSubmitting(false);
    }
  };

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
          data-testid="login-locale-btn"
          className="tdg-btn py-1.5 px-2.5 text-xs"
        >
          <Globe className="h-3.5 w-3.5" aria-hidden="true" />
          <span>{locale === "en" ? "中文" : "EN"}</span>
        </button>
      </header>

      <main className="mx-auto flex w-full max-w-md flex-1 flex-col justify-center px-4 py-6">
        <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 sm:p-6 shadow-[var(--elev-raised)] space-y-4">
          <div className="space-y-1.5">
            <h1 className="text-xl font-bold tracking-[-0.015em] text-[var(--fg)] m-0">
              {tab === "register"
                ? t("Create your workspace", "创建工作区")
                : t("Sign in to TradeDocGuard", "登录 TradeDocGuard")}
            </h1>
            <p className="text-xs text-[var(--muted)] m-0">
              {tab === "register"
                ? t(
                    "Includes 10 free checks / month (with scanned & photo OCR) — no credit card required.",
                    "公测期间新账号每月赠送 10 票（含扫描件 OCR），无需绑定支付方式。"
                  )
                : t(
                    "Sign in to check shipping documents and review past audits.",
                    "登录后继续核对出口单据并查看历史审单记录。"
                  )}
            </p>

            {fromDemo && tab === "register" && (
              <p
                data-testid="demo-return-banner"
                className="mt-2 rounded-md border border-[var(--border)] bg-[var(--surface-warm)] px-3 py-2 text-xs text-[var(--fg-2)]"
              >
                {t(
                  "Liked the sample? Create your account to get 10 free checks / month (with scanned & photo OCR).",
                  "看完示例单据了？创建账号即可免费领 10 票（含扫描件 OCR），亲手走完审单与纠偏闭环。"
                )}
              </p>
            )}

            {fromPricing && tab === "register" && (
              <p
                data-testid="pricing-return-banner"
                className="mt-2 rounded-md border border-[var(--border)] bg-[var(--surface-warm)] px-3 py-2 text-xs text-[var(--fg-2)]"
              >
                {t(
                  "Create your workspace to start with 10 free checks / month (with scanned & photo OCR).",
                  "创建您的工作区，即可免费领 10 票（含扫描件 OCR）开始核对。"
                )}
              </p>
            )}
          </div>

          <div
            className="grid grid-cols-2 rounded-md border border-[var(--border-control)] bg-[var(--bg)] p-0.5"
            role="tablist"
            aria-label={t("Authentication mode", "登录或注册切换")}
          >
            <button
              type="button"
              role="tab"
              aria-selected={tab === "login"}
              data-testid="tab-login"
              onClick={() => switchTab("login")}
              className={`rounded py-1.5 text-xs font-semibold cursor-pointer border-0 transition-colors ${
                tab === "login"
                  ? "bg-[var(--accent)] text-white"
                  : "bg-transparent text-[var(--fg-2)] hover:text-[var(--fg)]"
              }`}
            >
              {t("Sign in", "登录")}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "register"}
              data-testid="tab-register"
              onClick={() => switchTab("register")}
              className={`rounded py-1.5 text-xs font-semibold cursor-pointer border-0 transition-colors ${
                tab === "register"
                  ? "bg-[var(--accent)] text-white"
                  : "bg-transparent text-[var(--fg-2)] hover:text-[var(--fg)]"
              }`}
            >
              {t("Create account", "免费注册")}
            </button>
          </div>

          <form onSubmit={handleSubmit} noValidate className="space-y-3">
            <div>
              <label htmlFor="auth-email" className="mb-1 block text-xs font-semibold text-[var(--fg-2)]">
                {t("Work Email", "企业邮箱")}
              </label>
              <input
                ref={emailRef}
                id="auth-email"
                type="email"
                autoComplete="email"
                placeholder={t("name@company.com", "name@company.com")}
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                aria-invalid={fieldErrors.email ? "true" : "false"}
                aria-describedby={fieldErrors.email ? "err-email" : undefined}
                className="tdg-input"
              />
              {fieldErrors.email && (
                <p id="err-email" role="alert" className="mt-1 text-xs font-medium text-[var(--danger)] m-0">
                  {fieldErrors.email}
                </p>
              )}
            </div>

            {tab === "register" && (
              <>
                <div>
                  <label htmlFor="auth-ws" className="mb-1 block text-xs font-semibold text-[var(--fg-2)]">
                    {t("Company name", "公司名称")}
                  </label>
                  <input
                    id="auth-ws"
                    type="text"
                    autoComplete="organization"
                    placeholder={t("e.g. Pacific Export Trading Ltd", "例如：宁波精密紧固件出口有限公司")}
                    value={workspaceName}
                    onChange={(e) => setWorkspaceName(e.target.value)}
                    aria-invalid={fieldErrors.workspaceName ? "true" : "false"}
                    aria-describedby={fieldErrors.workspaceName ? "err-ws" : undefined}
                    className="tdg-input"
                  />
                  {fieldErrors.workspaceName && (
                    <p id="err-ws" role="alert" className="mt-1 text-xs font-medium text-[var(--danger)] m-0">
                      {fieldErrors.workspaceName}
                    </p>
                  )}
                </div>

                <div>
                  <label htmlFor="auth-region" className="mb-1 block text-xs font-semibold text-[var(--fg-2)]">
                    {t("Billing region", "结算地区")}
                  </label>
                  <select
                    id="auth-region"
                    value={billingRegion}
                    onChange={(e) => setBillingRegion(e.target.value as BillingRegion)}
                    className="tdg-input"
                  >
                    <option value="INTL_USD">
                      {t("International (USD)", "海外地区（USD 美元）")}
                    </option>
                    <option value="CN_CNY">
                      {t("Mainland China (CNY · VAT invoice)", "中国大陆（CNY 人民币 · 支持对公开票）")}
                    </option>
                  </select>
                </div>
              </>
            )}

            <div>
              <label htmlFor="auth-password" className="mb-1 block text-xs font-semibold text-[var(--fg-2)]">
                {t("Password", "密码")}
              </label>
              <div className="relative">
                <input
                  ref={pwRef}
                  id="auth-password"
                  type={showPw ? "text" : "password"}
                  autoComplete={tab === "register" ? "new-password" : "current-password"}
                  placeholder={tab === "register" ? t("At least 8 characters with letters & numbers", "至少 8 位，需含字母与数字") : ""}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  aria-invalid={fieldErrors.password ? "true" : "false"}
                  aria-describedby={fieldErrors.password ? "err-pw" : undefined}
                  className="tdg-input pr-10"
                />
                <button
                  type="button"
                  aria-label={showPw ? t("Hide password", "隐藏密码") : t("Show password", "显示密码")}
                  aria-pressed={showPw}
                  onClick={() => setShowPw((v) => !v)}
                  className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-[var(--muted)] hover:text-[var(--fg)] bg-transparent border-0 cursor-pointer"
                >
                  {showPw ? <EyeOff className="h-4 w-4" aria-hidden="true" /> : <Eye className="h-4 w-4" aria-hidden="true" />}
                </button>
              </div>
              {fieldErrors.password && (
                <p id="err-pw" role="alert" className="mt-1 text-xs font-medium text-[var(--danger)] m-0">
                  {fieldErrors.password}
                </p>
              )}
            </div>

            {tab === "register" && (
              <>
                <div>
                  <label htmlFor="auth-confirm-pw" className="mb-1 block text-xs font-semibold text-[var(--fg-2)]">
                    {t("Confirm Password", "确认密码")}
                  </label>
                  <input
                    id="auth-confirm-pw"
                    type={showPw ? "text" : "password"}
                    autoComplete="new-password"
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    aria-invalid={fieldErrors.confirmPassword ? "true" : "false"}
                    aria-describedby={fieldErrors.confirmPassword ? "err-cpw" : undefined}
                    className="tdg-input"
                  />
                  {fieldErrors.confirmPassword && (
                    <p id="err-cpw" role="alert" className="mt-1 text-xs font-medium text-[var(--danger)] m-0">
                      {fieldErrors.confirmPassword}
                    </p>
                  )}
                </div>

                <div>
                  <div className="flex items-start gap-2">
                    <input
                      id="auth-terms"
                      type="checkbox"
                      checked={termsAccepted}
                      onChange={(e) => setTermsAccepted(e.target.checked)}
                      aria-invalid={fieldErrors.terms ? "true" : "false"}
                      aria-describedby={fieldErrors.terms ? "err-terms" : undefined}
                      className="mt-0.5 shrink-0 cursor-pointer"
                    />
                    <div className="text-xs text-[var(--fg-2)] leading-relaxed">
                      <label htmlFor="auth-terms" className="cursor-pointer">
                        {t("I have read and agree to the ", "我已阅读并同意")}
                      </label>
                      <button
                        ref={termsTriggerRef}
                        type="button"
                        data-testid="open-terms-modal-btn"
                        onClick={() => setTermsModalOpen(true)}
                        className="inline font-semibold text-[var(--accent)] underline bg-transparent border-0 p-0 cursor-pointer text-xs"
                      >
                        {t("Terms & Privacy Summary", "《服务条款与隐私留存说明》")}
                      </button>
                      <label htmlFor="auth-terms" className="cursor-pointer">
                        {t(" (including the 7-day default document retention policy).", "（含默认 7 天原件留存与手动删除说明）。")}
                      </label>
                    </div>
                  </div>
                  {fieldErrors.terms && (
                    <p id="err-terms" role="alert" className="mt-1 text-xs font-medium text-[var(--danger)] m-0">
                      {fieldErrors.terms}
                    </p>
                  )}
                </div>
              </>
            )}

            {serverError && (
              <p
                role="alert"
                data-testid="auth-server-error"
                className="rounded-md border border-[var(--danger)] bg-[var(--diff-del-bg)] px-3 py-2 text-xs font-semibold text-[var(--danger)] m-0"
              >
                {serverError}
              </p>
            )}

            <button
              type="submit"
              disabled={submitting}
              data-testid="auth-submit-btn"
              className="tdg-btn tdg-btn-primary w-full h-10"
            >
              {submitting
                ? tab === "register"
                  ? t("Creating account...", "正在创建...")
                  : t("Signing in...", "正在登录...")
                : tab === "register"
                  ? t("Create account", "创建账号")
                  : t("Sign in", "登录")}
            </button>
          </form>
        </div>
      </main>

      {/* Accessible Terms & Privacy Summary Modal */}
      {termsModalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4"
          onClick={(e) => {
            if (e.target === e.currentTarget) closeTermsModal(false);
          }}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="terms-modal-title"
            data-testid="terms-privacy-modal"
            className="w-full max-w-lg rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 sm:p-6 shadow-[var(--elev-float)] space-y-4"
          >
            <div className="flex items-start justify-between gap-3 border-b border-[var(--border-soft)] pb-3">
              <div>
                <h2 id="terms-modal-title" className="text-base font-bold text-[var(--fg)] m-0">
                  {t("Terms & Privacy Summary", "服务条款与隐私留存说明")}
                </h2>
                <p className="text-xs text-[var(--muted)] mt-0.5 m-0">
                  {t("Plain-language summary of how TradeDocGuard handles your documents.", "用直白语言说明 TradeDocGuard 如何处理您的出口单据。")}
                </p>
              </div>
              <button
                ref={termsCloseRef}
                type="button"
                aria-label={t("Close", "关闭")}
                onClick={() => closeTermsModal(false)}
                className="rounded p-1 text-[var(--muted)] hover:text-[var(--fg)] hover:bg-[var(--surface-warm)] bg-transparent border-0 cursor-pointer"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            <div className="space-y-3 text-xs leading-relaxed text-[var(--fg-2)]">
              <div className="rounded-md border border-[var(--border-soft)] bg-[var(--bg)] p-3 space-y-1">
                <p className="font-semibold text-[var(--fg)] m-0">
                  {t("1. Pre-check assistance, not legal or bank certification", "1. 辅助核对定位，替代不了最终人工复核")}
                </p>
                <p className="m-0">
                  {t(
                    "TradeDocGuard compares your uploaded invoices, packing lists, draft bills of lading, and letters of credit to surface discrepancies before submission. Your team remains responsible for final verification before customs filing, B/L release, or bank presentation.",
                    "TradeDocGuard 用于在发单或交单前辅助发现发票、装箱单、提单草稿与信用证之间的差异。正式报关、放单或向银行交单前，仍须由贵司经办人完成最终核对确认。"
                  )}
                </p>
              </div>

              <div className="rounded-md border border-[var(--border-soft)] bg-[var(--bg)] p-3 space-y-1">
                <p className="font-semibold text-[var(--fg)] m-0">
                  {t("2. 7-day default document retention & manual deletion", "2. 默认 7 天原件留存与随时手动删除")}
                </p>
                <p className="m-0">
                  {t(
                    "Uploaded files follow your workspace retention policy (7 days by default; workspace admins can adjust to 24 hours, 7, 30, or 60 days in Settings). You can also delete original files for any shipment at any time. After deletion, only anonymized SHA-256 document fingerprints and timestamps are kept for 180 days as deletion receipts.",
                    "上传的单据原件按工作区留存周期管理（默认 7 天，管理员可在设置中调整为 24 小时、7 天、30 天或 60 天），并支持随时手动删除单票或全部原件。删除后仅保留 180 天脱敏 SHA-256 摘要与操作时间作为删除回执。"
                  )}
                </p>
              </div>

              <div className="rounded-md border border-[var(--border-soft)] bg-[var(--bg)] p-3 space-y-1">
                <p className="font-semibold text-[var(--fg)] m-0">
                  {t("3. Workspace isolation & commercial confidentiality", "3. 工作区隔离与商业信息保密")}
                </p>
                <p className="m-0">
                  {t(
                    "Documents and saved company references remain strictly isolated within your workspace and are never shared with other workspaces or used to train third-party AI models.",
                    "您的单据文件与保存的常用客户资料严格隔离在所属工作区内，不会向其他企业泄露，也不会用于训练第三方模型。"
                  )}
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-end gap-2 border-t border-[var(--border-soft)] pt-3">
              <button
                type="button"
                onClick={() => closeTermsModal(false)}
                className="tdg-btn py-1.5 px-3 text-xs"
              >
                {t("Close", "关闭")}
              </button>
              <button
                type="button"
                data-testid="accept-terms-modal-btn"
                onClick={() => closeTermsModal(true)}
                className="tdg-btn tdg-btn-primary py-1.5 px-4 text-xs"
              >
                {t("Accept & continue", "同意并返回")}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense
      fallback={
        <main className="flex min-h-screen items-center justify-center bg-[var(--bg)] text-sm text-[var(--muted)]">
          Loading...
        </main>
      }
    >
      <LoginFormInner />
    </Suspense>
  );
}
