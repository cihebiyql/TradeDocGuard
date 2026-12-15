"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { AuditWorkbench } from "@/components/AuditWorkbench";
import { apiFetch } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { AuditDetailDTO } from "@/lib/types";

export default function DemoAuditPage() {
  const { t } = useI18n();
  const [audit, setAudit] = useState<AuditDetailDTO | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<AuditDetailDTO>("/api/v1/demo/audit", { skipReauth: true })
      .then(setAudit)
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load demo"));
  }, []);

  if (error) {
    return (
      <main className="mx-auto max-w-lg py-16 px-4 text-center space-y-4">
        <h1 className="text-xl font-bold">{t("Demo Audit Unavailable", "演示票加载失败")}</h1>
        <p className="text-sm text-[var(--muted)]">{error}</p>
        <Link href="/" className="tdg-btn tdg-btn-primary no-underline">
          {t("Back to Home", "返回首页")}
        </Link>
      </main>
    );
  }

  if (!audit) {
    return (
      <main className="flex min-h-screen items-center justify-center text-sm text-[var(--muted)]">
        {t("Loading deterministic trap demo audit...", "正在加载内置陷阱演示票（30 项确定性审单）...")}
      </main>
    );
  }

  return <AuditWorkbench initialAudit={audit} />;
}
