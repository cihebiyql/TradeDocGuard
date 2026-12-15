"use client";

import React, { useEffect, useRef, useState } from "react";
import { Eye, EyeOff, Lock } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { UserDTO } from "@/lib/types";

interface ReauthModalProps {
  email: string;
  onSuccess: (user: UserDTO) => void;
  onAbandonSwitch: () => void;
}

export function ReauthModal({ email, onSuccess, onAbandonSwitch }: ReauthModalProps) {
  const { t } = useI18n();
  const [inputEmail, setInputEmail] = useState(email);
  const [password, setPassword] = useState("");
  const [showPw, setShowPw] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const pwRef = useRef<HTMLInputElement>(null);
  const modalRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    pwRef.current?.focus();
    const handleKey = (e: KeyboardEvent) => {
      // Strictly block Esc from dismissing 401 keep-alive modal (A-A11Y-06)
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        return;
      }
      // Strong Focus Trap inside modal
      if (e.key === "Tab" && modalRef.current) {
        const focusables = modalRef.current.querySelectorAll<HTMLElement>(
          'button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])'
        );
        if (focusables.length === 0) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    window.addEventListener("keydown", handleKey, true);
    return () => window.removeEventListener("keydown", handleKey, true);
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!password.trim()) {
      setError(t("Please enter your password", "请输入密码"));
      pwRef.current?.focus();
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const res = await apiFetch<{ user: UserDTO }>("/api/v1/auth/login", {
        method: "POST",
        skipReauth: true,
        body: JSON.stringify({ email: inputEmail.trim(), password }),
      });
      onSuccess(res.user);
    } catch (err) {
      const msg =
        err instanceof ApiError && err.status === 401
          ? t("Incorrect password. Your unsaved draft is still intact — please retry.", "密码错误，请重试（底层未保存草稿仍完好保留）")
          : t("Re-authentication failed. Please retry.", "重新登录失败，请重试");
      setError(msg);
      pwRef.current?.focus();
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
      // Backdrop clicks intentionally DO NOT close 401 modal
      onClick={(e) => e.stopPropagation()}
    >
      <div
        ref={modalRef}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="reauth-title"
        aria-describedby="reauth-desc"
        className="w-full max-w-md rounded-lg border border-[var(--border)] bg-[var(--surface)] p-6 shadow-xl"
      >
        <div className="mb-3 flex items-center gap-2 text-[var(--accent)]">
          <Lock className="h-5 w-5" aria-hidden="true" />
          <h2 id="reauth-title" className="text-lg font-bold text-[var(--fg)]">
            {t("Session Expired — Re-authenticate to Continue", "登录会话已过期 · 请重新验证继续")}
          </h2>
        </div>
        <p id="reauth-desc" className="mb-4 text-sm text-[var(--fg-2)]">
          {t(
            "Your unsaved edits are safely preserved in place. Enter your password to resume without losing any work.",
            "您当前页面未保存的纠偏草稿已完好保留。重新输入密码验证后将自动继续提交原请求。"
          )}
        </p>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label htmlFor="reauth-email" className="mb-1 block text-xs font-semibold text-[var(--fg-2)]">
              {t("Account Email", "登录邮箱")}
            </label>
            <input
              id="reauth-email"
              type="email"
              value={inputEmail}
              onChange={(e) => setInputEmail(e.target.value)}
              readOnly={Boolean(email)}
              className="tdg-input bg-[var(--surface-warm)]"
            />
          </div>

          <div>
            <label htmlFor="reauth-password" className="mb-1 block text-xs font-semibold text-[var(--fg-2)]">
              {t("Password", "密码")}
            </label>
            <div className="relative">
              <input
                ref={pwRef}
                id="reauth-password"
                type={showPw ? "text" : "password"}
                value={password}
                onChange={(e) => {
                  setPassword(e.target.value);
                  if (error) setError(null);
                }}
                aria-invalid={error ? "true" : "false"}
                aria-describedby={error ? "reauth-error" : undefined}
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
            {error && (
              <p id="reauth-error" role="alert" className="mt-1.5 text-xs font-medium text-[var(--danger)]">
                {error}
              </p>
            )}
          </div>

          <div className="flex flex-col gap-2 pt-2">
            <button type="submit" disabled={submitting} className="tdg-btn tdg-btn-primary w-full">
              {submitting ? t("Verifying...", "验证中...") : t("Sign In & Continue", "重新登录并继续")}
            </button>
            <button type="button" onClick={onAbandonSwitch} className="tdg-btn w-full text-xs">
              {t("Abandon Draft & Switch Account", "放弃草稿并切换账号")}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
