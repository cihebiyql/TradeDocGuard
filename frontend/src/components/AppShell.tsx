"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  ArrowLeft,
  BookOpenCheck,
  FileCheck2,
  Globe,
  Home,
  LogOut,
  Menu,
  ShieldCheck,
  SlidersHorizontal,
  UserPlus,
  X,
} from "lucide-react";
import { useAuth } from "@/lib/authContext";
import { useI18n } from "@/lib/i18n";
import { apiFetch } from "@/lib/api";

interface AppShellProps {
  children: React.ReactNode;
  forceCollapsed?: boolean;
  isDemo?: boolean;
}

export function AppShell({ children, forceCollapsed = false, isDemo = false }: AppShellProps) {
  const pathname = usePathname() || "";
  const { user, quota, logout } = useAuth();
  const { locale, toggleLocale, t } = useI18n();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  // Auto-collapse left sidebar to 56px icon rail on /audits/[id] and /audits/demo (C-UI-03)
  const isAuditDetailRoute =
    forceCollapsed || (pathname.startsWith("/audits/") && pathname !== "/audits/new");

  const workspaceNavItems = [
    {
      href: "/audits",
      label: t("Audit Tasks", "审单任务"),
      icon: FileCheck2,
      active: pathname === "/audits" || pathname.startsWith("/audits/"),
    },
    {
      href: "/masters",
      label: t("Master Parties & HS", "常用抬头与 HS"),
      icon: BookOpenCheck,
      active: pathname.startsWith("/masters"),
    },
    {
      href: "/settings",
      label: t("Quota & Privacy", "用量与隐私设置"),
      icon: SlidersHorizontal,
      active: pathname.startsWith("/settings"),
    },
  ];

  // Demo mode strictly hides auth-walled workspace destinations so visitors never hit dead auth walls
  const demoNavItems = [
    {
      href: "/",
      label: t("Back to Overview", "返回首页"),
      icon: Home,
      active: false,
    },
    {
      href: "/login?from=demo",
      label: t("Sign Up", "免费注册"),
      icon: UserPlus,
      active: false,
    },
  ];

  const navItems = isDemo ? demoNavItems : workspaceNavItems;

  const handleToggleLocale = async () => {
    const nextLoc = locale === "en" ? "zh-CN" : "en";
    toggleLocale();
    if (user) {
      try {
        await apiFetch("/api/v1/auth/locale", {
          method: "PATCH",
          skipReauth: true,
          body: JSON.stringify({ locale: nextLoc }),
        });
      } catch {
        // UI switch stays instant & independent of billing currency
      }
    }
  };

  return (
    <div className="flex min-h-screen w-full bg-[var(--bg)] text-[var(--fg)]">
      {/* Desktop Left Navigation Sidebar — 220px normally, auto-collapses to 56px on /audits/[id] (hidden on <768px) */}
      <aside
        data-testid="app-sidebar"
        data-collapsed={isAuditDetailRoute ? "true" : "false"}
        aria-label={t("Primary navigation", "主导航")}
        style={{ width: isAuditDetailRoute ? "56px" : "220px" }}
        className="hidden md:flex shrink-0 border-r border-[var(--border)] bg-[var(--surface)] flex-col justify-between transition-[width] duration-150"
      >
        <div>
          <div className="flex h-14 items-center border-b border-[var(--border-soft)] px-3">
            <Link
              href={isDemo ? "/" : "/audits"}
              aria-label="TradeDocGuard"
              className="flex items-center gap-2 font-bold tracking-tight text-[var(--accent)] no-underline"
            >
              <ShieldCheck className="h-5 w-5 shrink-0" aria-hidden="true" />
              {!isAuditDetailRoute && <span className="text-[15px] truncate">TradeDocGuard</span>}
            </Link>
          </div>

          <nav aria-label={t("Workspace sections", "工作区导航")} className="mt-3 flex flex-col gap-1 px-2">
            {navItems.map((item) => {
              const Icon = item.icon;
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  title={item.label}
                  aria-label={item.label}
                  aria-current={item.active ? "page" : undefined}
                  className={`group relative flex items-center gap-2.5 rounded-md px-2.5 py-2 text-sm font-medium no-underline transition-colors ${
                    item.active
                      ? "bg-[var(--surface-warm)] text-[var(--accent)] font-semibold"
                      : "text-[var(--fg-2)] hover:bg-[var(--surface-warm)] hover:text-[var(--fg)]"
                  } ${isAuditDetailRoute ? "justify-center px-0" : ""}`}
                >
                  <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                  {!isAuditDetailRoute && <span className="truncate">{item.label}</span>}
                </Link>
              );
            })}
          </nav>
        </div>

        {/* Bottom controls: Language Toggle & Account */}
        <div className="border-t border-[var(--border-soft)] p-2 flex flex-col gap-1.5">
          <button
            type="button"
            onClick={handleToggleLocale}
            title={t("Switch UI Language (EN / 中文)", "切换界面语言（EN / 中文）")}
            aria-label={t("Switch UI Language", "切换界面语言")}
            data-testid="locale-switcher"
            className={`tdg-btn w-full text-xs ${isAuditDetailRoute ? "px-0 justify-center" : "justify-start"}`}
          >
            <Globe className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            {!isAuditDetailRoute && <span>{locale === "en" ? "EN / 中文" : "中文 / EN"}</span>}
          </button>

          {user && !isDemo && (
            <button
              type="button"
              onClick={() => void logout()}
              title={t("Sign Out", "退出登录")}
              aria-label={t("Sign Out", "退出登录")}
              data-testid="logout-btn"
              className={`tdg-btn w-full text-xs ${isAuditDetailRoute ? "px-0 justify-center" : "justify-start"}`}
            >
              <LogOut className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              {!isAuditDetailRoute && <span className="truncate">{t("Sign Out", "退出登录")}</span>}
            </button>
          )}
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Compact Top Header Bar */}
        <header className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--surface)] px-3 sm:px-4">
          <div className="flex items-center gap-2 sm:gap-3 min-w-0">
            {/* Compact Mobile Nav / Back Button (<768px) */}
            {isDemo ? (
              <Link
                href="/"
                aria-label={t("Back to Overview", "返回首页")}
                className="md:hidden inline-flex items-center gap-1 rounded border border-[var(--border)] bg-[var(--surface)] px-2 py-1 text-xs font-medium text-[var(--fg-2)] no-underline shrink-0"
              >
                <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("Home", "首页")}</span>
              </Link>
            ) : (
              <button
                type="button"
                aria-label={mobileMenuOpen ? t("Close menu", "关闭菜单") : t("Open menu", "打开菜单")}
                aria-expanded={mobileMenuOpen}
                onClick={() => setMobileMenuOpen((v) => !v)}
                className="md:hidden tdg-btn p-1.5 shrink-0"
              >
                {mobileMenuOpen ? (
                  <X className="h-4 w-4" aria-hidden="true" />
                ) : (
                  <Menu className="h-4 w-4" aria-hidden="true" />
                )}
              </button>
            )}

            {isDemo ? (
              <div className="flex items-center gap-2 min-w-0">
                <span className="inline-flex items-center rounded-full border border-[var(--border)] bg-[var(--surface-warm)] px-2.5 py-0.5 text-xs font-semibold text-[var(--fg)] whitespace-nowrap">
                  {t("Sample shipment", "示例单据")}
                </span>
                <span className="hidden lg:inline text-xs text-[var(--muted)] truncate">
                  {t(
                    "Interactive read-only preview · No sign-up required",
                    "可交互只读示例 · 免登录直接体验"
                  )}
                </span>
              </div>
            ) : (
              <div className="flex items-center gap-2 min-w-0">
                <span className="text-sm font-semibold text-[var(--fg)] truncate">
                  {user?.workspace.name || "TradeDocGuard"}
                </span>
                {user && (
                  <span className="hidden sm:inline rounded bg-[var(--surface-warm)] px-2 py-0.5 text-xs font-medium text-[var(--muted)] shrink-0">
                    {user.workspace.plan_tier} · {user.role}
                  </span>
                )}
              </div>
            )}
          </div>

          <div className="flex items-center gap-2 sm:gap-3 shrink-0">
            {isDemo && (
              <Link
                href="/login?from=demo"
                className="tdg-btn tdg-btn-primary py-1 px-2.5 text-xs no-underline whitespace-nowrap"
              >
                {t("Register & Upload Real Docs", "注册并核对我的单据")}
              </Link>
            )}
            {quota && !isDemo && (
              <Link
                href="/settings"
                data-testid="quota-pill"
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 sm:px-3 py-1 text-xs font-semibold no-underline ${
                  quota.quota_exhausted
                    ? "tdg-badge-danger"
                    : quota.usage_pct >= 80
                      ? "tdg-badge-warn"
                      : "border-[var(--border)] bg-[var(--surface)] text-[var(--fg-2)]"
                }`}
              >
                <span className="font-mono-num">
                  {quota.audits_used}/{quota.audits_limit} {t("audits", "票")}
                </span>
                {quota.quota_exhausted && <span className="hidden sm:inline">· {t("Exhausted", "额度已满")}</span>}
                {!quota.quota_exhausted && quota.usage_pct >= 80 && (
                  <span className="hidden sm:inline">· {t("Quota Alert", "额度预警")}</span>
                )}
              </Link>
            )}
            <button
              type="button"
              onClick={handleToggleLocale}
              data-testid="topbar-locale-btn"
              className="tdg-btn py-1 px-2.5 text-xs"
            >
              {locale === "en" ? "中文" : "EN"}
            </button>
          </div>
        </header>

        {/* Mobile Navigation Panel (<768px) */}
        {mobileMenuOpen && !isDemo && (
          <nav
            aria-label={t("Mobile navigation", "移动端导航")}
            className="md:hidden border-b border-[var(--border)] bg-[var(--surface)] px-3 py-2 flex flex-wrap items-center gap-2"
          >
            {workspaceNavItems.map((item) => {
              const Icon = item.icon;
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  onClick={() => setMobileMenuOpen(false)}
                  aria-current={item.active ? "page" : undefined}
                  className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-medium no-underline ${
                    item.active
                      ? "bg-[var(--surface-warm)] text-[var(--accent)] font-semibold"
                      : "text-[var(--fg-2)]"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{item.label}</span>
                </Link>
              );
            })}
            {user && (
              <button
                type="button"
                onClick={() => {
                  setMobileMenuOpen(false);
                  void logout();
                }}
                className="ml-auto tdg-btn py-1 px-2 text-xs"
              >
                <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("Sign Out", "退出登录")}</span>
              </button>
            )}
          </nav>
        )}

        <main className="flex-1 min-w-0 min-h-0 flex flex-col">{children}</main>
      </div>
    </div>
  );
}
