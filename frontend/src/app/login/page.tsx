"use client";

import React, { Suspense, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Eye, EyeOff, Globe, ShieldCheck } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/authContext";
import { useI18n } from "@/lib/i18n";
import { sanitizeRedirectPath, validatePassword } from "@/lib/validators";
import type { BillingRegion, UserDTO } from "@/lib/types";

function LoginFormInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { setUserDirect, refreshQuota } = useAuth();
  const { locale, toggleLocale, t } = useI18n();

  const fromDemo = searchParams?.get("from") === "demo";
  const rawRedirect = searchParams?.get("redirect");
  const safeRedirect = sanitizeRedirectPath(rawRedirect);

  const [tab, setTab] = useState<"login" | "register">(fromDemo ? "register" : "login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [workspaceName, setWorkspaceName] = useState("");
  const [billingRegion, setBillingRegion] = useState<BillingRegion>("INTL_USD");
  const [termsAccepted, setTermsAccepted] = useState(false);
  const [showPw, setShowPw] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [serverError, setServerError] = useState<string | null>(null);

  const emailRef = useRef<HTMLInputElement>(null);
  const pwRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (fromDemo) setTab("register");
  }, [fromDemo]);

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
      errs.email = t("Please enter a valid work email", "请输入合法的企业邮箱");
    }
    if (tab === "register") {
      const pwErr = validatePassword(password);
      if (pwErr) errs.password = pwErr;
      if (password !== confirmPassword) {
        errs.confirmPassword = t("Passwords do not match", "两次输入的密码不一致");
      }
      if (workspaceName.trim().length < 2) {
        errs.workspaceName = t("Company / workspace name must be at least 2 characters", "公司/工作区名称至少 2 个字符");
      }
      if (!termsAccepted) {
        errs.terms = t("Please accept the Terms & 7-Day Privacy Wipe Policy", "请先勾选同意服务条款与 7 天原件自动擦除声明");
      }
    } else if (!password.trim()) {
      errs.password = t("Password is required", "请输入登录密码");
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
            redirect: fromDemo ? "/audits/new" : safeRedirect,
          }),
        });
        setUserDirect(res.user);
        void refreshQuota();
        router.push(fromDemo ? "/audits/new" : sanitizeRedirectPath(res.redirect));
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
      setServerError(err instanceof ApiError ? err.message : t("Authentication failed", "认证失败，请重试"));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-[var(--bg)] flex flex-col">
      <header className="flex h-14 items-center justify-between border-b border-[var(--border)] bg-[var(--surface)] px-4 sm:px-8">
        <Link href="/" className="flex items-center gap-2 font-bold text-[var(--accent)] no-underline">
          <ShieldCheck className="h-5 w-5" aria-hidden="true" />
          <span>TradeDocGuard</span>
        </Link>
        <button type="button" onClick={toggleLocale} className="tdg-btn py-1 px-2.5 text-xs">
          <Globe className="h-3.5 w-3.5" aria-hidden="true" />
          <span>{locale === "en" ? "中文" : "EN"}</span>
        </button>
      </header>

      <main className="mx-auto flex w-full max-w-md flex-1 flex-col justify-center px-4 py-10">
        <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-6 shadow-sm space-y-5">
          <div>
            <h1 className="text-xl font-bold text-[var(--fg)]">
              {tab === "register"
                ? t("Start Your Free TradeDocGuard Desk", "免费创建外贸审单工作区")
                : t("Sign In to TradeDocGuard", "登录 TradeDocGuard 工作台")}
            </h1>
            {fromDemo && tab === "register" && (
              <p
                data-testid="demo-return-banner"
                className="mt-2 rounded border border-[var(--border)] bg-[var(--surface-warm)] px-3 py-2 text-xs text-[var(--fg-2)]"
              >
                {t(
                  "Ready to check your real CI / PL / Draft B/L? Register now for 2 free full audits with default 7-day automatic original wipe.",
                  "刚体验完陷阱演示票？立即注册即可获赠 2 票免费真实审单额度，上传原件默认 7 天自动擦除并可随时秒删。"
                )}
              </p>
            )}
          </div>

          <div className="grid grid-cols-2 rounded-md border border-[var(--border)] bg-[var(--bg)] p-0.5" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={tab === "login"}
              data-testid="tab-login"
              onClick={() => switchTab("login")}
              className={`rounded py-1.5 text-xs font-semibold ${
                tab === "login" ? "bg-[var(--accent)] text-white" : "text-[var(--fg-2)]"
              }`}
            >
              {t("Sign In", "账号登录")}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "register"}
              data-testid="tab-register"
              onClick={() => switchTab("register")}
              className={`rounded py-1.5 text-xs font-semibold ${
                tab === "register" ? "bg-[var(--accent)] text-white" : "text-[var(--fg-2)]"
              }`}
            >
              {t("Free Register (2 Audits)", "免费注册（赠 2 票）")}
            </button>
          </div>

          <form onSubmit={handleSubmit} noValidate className="space-y-3.5">
            <div>
              <label htmlFor="auth-email" className="mb-1 block text-xs font-semibold text-[var(--fg-2)]">
                {t("Work Email", "工作邮箱")}
              </label>
              <input
                ref={emailRef}
                id="auth-email"
                type="email"
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                aria-invalid={fieldErrors.email ? "true" : "false"}
                aria-describedby={fieldErrors.email ? "err-email" : undefined}
                className="tdg-input"
              />
              {fieldErrors.email && (
                <p id="err-email" role="alert" className="mt-1 text-xs font-medium text-[var(--danger)]">
                  {fieldErrors.email}
                </p>
              )}
            </div>

            {tab === "register" && (
              <>
                <div>
                  <label htmlFor="auth-ws" className="mb-1 block text-xs font-semibold text-[var(--fg-2)]">
                    {t("Company / Workspace Name", "公司或工作区名称")}
                  </label>
                  <input
                    id="auth-ws"
                    type="text"
                    value={workspaceName}
                    onChange={(e) => setWorkspaceName(e.target.value)}
                    aria-invalid={fieldErrors.workspaceName ? "true" : "false"}
                    aria-describedby={fieldErrors.workspaceName ? "err-ws" : undefined}
                    className="tdg-input"
                  />
                  {fieldErrors.workspaceName && (
                    <p id="err-ws" role="alert" className="mt-1 text-xs font-medium text-[var(--danger)]">
                      {fieldErrors.workspaceName}
                    </p>
                  )}
                </div>

                <div>
                  <label htmlFor="auth-region" className="mb-1 block text-xs font-semibold text-[var(--fg-2)]">
                    {t("Billing Region (Decoupled from UI Language)", "结算区与开票币种（与界面语言解耦）")}
                  </label>
                  <select
                    id="auth-region"
                    value={billingRegion}
                    onChange={(e) => setBillingRegion(e.target.value as BillingRegion)}
                    className="tdg-input"
                  >
                    <option value="INTL_USD">{t("International — USD ($49 / $149)", "海外结算区 — USD ($49 / $149)")}</option>
                    <option value="CN_CNY">{t("Mainland China — CNY Corporate VAT Invoice", "中国大陆 — CNY 对公开票（¥299 / ¥899）")}</option>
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
                  className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-[var(--muted)] hover:text-[var(--fg)]"
                >
                  {showPw ? <EyeOff className="h-4 w-4" aria-hidden="true" /> : <Eye className="h-4 w-4" aria-hidden="true" />}
                </button>
              </div>
              {fieldErrors.password && (
                <p id="err-pw" role="alert" className="mt-1 text-xs font-medium text-[var(--danger)]">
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
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    aria-invalid={fieldErrors.confirmPassword ? "true" : "false"}
                    aria-describedby={fieldErrors.confirmPassword ? "err-cpw" : undefined}
                    className="tdg-input"
                  />
                  {fieldErrors.confirmPassword && (
                    <p id="err-cpw" role="alert" className="mt-1 text-xs font-medium text-[var(--danger)]">
                      {fieldErrors.confirmPassword}
                    </p>
                  )}
                </div>

                <div>
                  <label className="flex items-start gap-2 text-xs text-[var(--fg-2)] cursor-pointer">
                    <input
                      type="checkbox"
                      checked={termsAccepted}
                      onChange={(e) => setTermsAccepted(e.target.checked)}
                      className="mt-0.5"
                    />
                    <span>
                      {t(
                        "I agree to the Terms of Service and 7-day automatic original-file deletion policy.",
                        "我同意服务条款，知晓上传单证原件默认 7 天自动安全擦除并保留 180 天脱敏 SHA-256 存证。"
                      )}
                    </span>
                  </label>
                  {fieldErrors.terms && (
                    <p role="alert" className="mt-1 text-xs font-medium text-[var(--danger)]">
                      {fieldErrors.terms}
                    </p>
                  )}
                </div>
              </>
            )}

            {serverError && (
              <p role="alert" data-testid="auth-server-error" className="rounded border border-[var(--danger)] bg-red-50 px-3 py-2 text-xs font-semibold text-[var(--danger)]">
                {serverError}
              </p>
            )}

            <button
              type="submit"
              disabled={submitting}
              data-testid="auth-submit-btn"
              className="tdg-btn tdg-btn-primary w-full py-2.5"
            >
              {submitting
                ? t("Submitting...", "提交中...")
                : tab === "register"
                  ? t("Create Free Workspace (2 Audits)", "免费注册并开始审单")
                  : t("Sign In", "登录")}
            </button>
          </form>
        </div>
      </main>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={<main className="flex min-h-screen items-center justify-center text-sm text-[var(--muted)]">Loading...</main>}>
      <LoginFormInner />
    </Suspense>
  );
}
