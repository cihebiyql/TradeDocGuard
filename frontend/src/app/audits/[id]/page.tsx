"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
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

  useEffect(() => {
    if (!auditId) return;
    apiFetch<AuditDetailDTO>(`/api/v1/audits/${auditId}`)
      .then(setAudit)
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) {
          router.push(`/login?redirect=/audits/${auditId}`);
          return;
        }
        setError(err instanceof Error ? err.message : "Audit not found");
      });
  }, [auditId, router]);

  if (error) {
    return (
      <main className="mx-auto max-w-lg py-16 px-4 text-center space-y-4">
        <h1 className="text-xl font-bold">{t("Audit Not Accessible", "无法访问该审单票次")}</h1>
        <p className="text-sm text-[var(--muted)]">{error}</p>
        <Link href="/audits" className="tdg-btn tdg-btn-primary no-underline">
          {t("Back to Audit Tasks", "返回审单任务台")}
        </Link>
      </main>
    );
  }

  if (!audit) {
    return (
      <main className="flex min-h-screen items-center justify-center text-sm text-[var(--muted)]">
        {t("Loading audit workbench...", "正在加载双栏审单与红框溯源台...")}
      </main>
    );
  }

  return <AuditWorkbench initialAudit={audit} onAuditUpdated={setAudit} />;
}
