"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { RefreshCw } from "lucide-react";
import { AuditWorkbench } from "@/components/AuditWorkbench";
import { apiFetch } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { AuditDetailDTO } from "@/lib/types";

export default function DemoAuditPage() {
  const { t } = useI18n();
  const [audit, setAudit] = useState<AuditDetailDTO | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const loadDemo = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiFetch<AuditDetailDTO>("/api/v1/demo/audit", { skipReauth: true });
      setAudit(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load sample shipment");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadDemo();
  }, [loadDemo]);

  if (error) {
    return (
      <main className="mx-auto max-w-lg py-16 px-4 text-center space-y-4">
        <h1 className="text-xl font-bold text-[var(--fg)]">
          {t("Sample shipment unavailable", "示例单据加载失败")}
        </h1>
        <p className="text-sm text-[var(--muted)]">{error}</p>
        <div className="flex items-center justify-center gap-3">
          <button type="button" onClick={() => void loadDemo()} className="tdg-btn tdg-btn-primary">
            <RefreshCw className="h-4 w-4" aria-hidden="true" />
            <span>{t("Retry", "重试加载")}</span>
          </button>
          <Link href="/" className="tdg-btn no-underline">
            {t("Back to Overview", "返回首页")}
          </Link>
        </div>
      </main>
    );
  }

  if (loading || !audit) {
    return (
      <main className="flex min-h-screen items-center justify-center text-sm text-[var(--muted)]">
        {t("Loading sample shipment...", "正在加载示例出口单据...")}
      </main>
    );
  }

  return <AuditWorkbench initialAudit={audit} />;
}
