"use client";

import React from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { BookOpenCheck, FileCheck2, Globe, LogOut, ShieldCheck, SlidersHorizontal } from "lucide-react";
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

  // Auto-collapse left sidebar to 56px icon rail on /audits/[id] and /audits/demo (C-UI-03)
  const isAuditDetailRoute =
    forceCollapsed ||
    (pathname.startsWith("/audits/") && pathname !== "/audits/new");

  const navItems = [
    {
      href: "/audits",
      label: t("Audit Tasks", "审单任务台"),
      icon: FileCheck2,
      active: pathname === "/audits" || pathname.startsWith("/audits/"),
    },
    {
      href: "/masters",
      label: t("Master Parties & HS", "客户抬头主数据"),
      icon: BookOpenCheck,
      active: pathname.startsWith("/masters"),
    },
    {
      href: "/settings",
      label: t("Quota & Privacy", "配额与隐私设置"),
      icon: SlidersHorizontal,
      active: pathname.startsWith("/settings"),
    },
  ];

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
      {/* Left Navigation Sidebar — 220px normally, auto-collapses to 56px on /audits/[id] */}
      <aside
        data-testid="app-sidebar"
        data-collapsed={isAuditDetailRoute ? "true" : "false"}
        aria-label={t("Primary navigation", "主导航")}
        style={{ width: isAuditDetailRoute ? "56px" : "220px" }}
        className="shrink-0 border-r border-[var(--border)] bg-[var(--surface)] flex flex-col justify-between transition-[width] duration-150"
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

          {user && (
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
        <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-[var(--border)] bg-[var(--surface)] px-4">
          <div className="flex items-center gap-3 min-w-0">
            {isDemo ? (
              <div className="flex items-center gap-2 text-xs font-medium text-[var(--warn)]">
                <span>{t("Read-only Trap Demo · Register for 2 Free Audits", "只读演示模式 · 注册即赠 2 票免费真实审单")}</span>
                <Link href="/login?from=demo" className="tdg-btn tdg-btn-primary py-1 px-2.5 text-xs no-underline">
                  {t("Register & Upload Real Docs", "注册上传自己的真实单证")}
                </Link>
              </div>
            ) : (
              <div className="flex items-center gap-2 min-w-0">
                <span className="text-sm font-semibold text-[var(--fg)] truncate">
                  {user?.workspace.name || "TradeDocGuard"}
                </span>
                {user && (
                  <span className="rounded bg-[var(--surface-warm)] px-2 py-0.5 text-xs font-medium text-[var(--muted)]">
                    {user.workspace.plan_tier} · {user.role}
                  </span>
                )}
              </div>
            )}
          </div>

          <div className="flex items-center gap-3 shrink-0">
            {quota && !isDemo && (
              <Link
                href="/settings"
                data-testid="quota-pill"
                className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold no-underline ${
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
                {quota.quota_exhausted && <span>· {t("Exhausted", "额度已满")}</span>}
                {!quota.quota_exhausted && quota.usage_pct >= 80 && (
                  <span>· {t("Quota Alert", "额度预警")}</span>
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

        <main className="flex-1 min-w-0">{children}</main>
      </div>
    </div>
  );
}
