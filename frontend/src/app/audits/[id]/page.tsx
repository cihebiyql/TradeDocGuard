"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { RefreshCw } from "lucide-react";
import { AuditWorkbench } from "@/components/AuditWorkbench";
import { apiFetch, ApiError } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { AuditDetailDTO } from "@/lib/types";

export default function AuditDetailPage() {
  const params = useParams();
  const router = useRouter();
  const { t } = useI18n();
  const auditId = String(params?.id || "");
  const [audit, setAudit] = useState<AuditDetailDTO | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const loadAudit = useCallback(async () => {
    if (!auditId) return;
    setLoading(true);
    setError(null);
    try {
      const res = await apiFetch<AuditDetailDTO>(`/api/v1/audits/${auditId}`);
      setAudit(res);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.push(`/login?redirect=/audits/${auditId}`);
        return;
      }
      setError(err instanceof Error ? err.message : "Audit not found");
    } finally {
      setLoading(false);
    }
  }, [auditId, router]);

  useEffect(() => {
    void loadAudit();
  }, [loadAudit]);

  if (error) {
    return (
      <main className="mx-auto max-w-lg py-16 px-4 text-center space-y-4">
        <h1 className="text-xl font-bold text-[var(--fg)]">
          {t("Audit Not Accessible", "无法访问该审单票次")}
        </h1>
        <p className="text-sm text-[var(--muted)]">{error}</p>
        <div className="flex items-center justify-center gap-3">
          <button type="button" onClick={() => void loadAudit()} className="tdg-btn">
            <RefreshCw className="h-4 w-4" aria-hidden="true" />
            <span>{t("Retry", "重试")}</span>
          </button>
          <Link href="/audits" className="tdg-btn tdg-btn-primary no-underline">
            {t("Back to Audit Tasks", "返回审单任务台")}
          </Link>
        </div>
      </main>
    );
  }

  if (loading || !audit) {
    return (
      <main className="flex min-h-screen items-center justify-center text-sm text-[var(--muted)]">
        {t("Loading shipment review...", "正在加载双栏审单与原件溯源工作台...")}
      </main>
    );
  }

  return <AuditWorkbench initialAudit={audit} onAuditUpdated={setAudit} />;
}
