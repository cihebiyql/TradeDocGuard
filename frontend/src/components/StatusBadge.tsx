"use client";

import React from "react";
import { AlertCircle, AlertTriangle, CheckCircle2, Info, MinusCircle, ShieldCheck } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import type { AuditOutcome, CoverageStatus } from "@/lib/types";

export type BadgeKind =
  | "P0"
  | "P1"
  | "INFO"
  | "PASS"
  | "SKIPPED"
  | "WIPED"
  | "L2_OCR"
  | "AUDITED_FAIL"
  | "AUDITED_WARN"
  | "AUDITED_PASS"
  | "REVIEW_REQUIRED"
  | "EXPORTED"
  | "UPLOADING"
  | "PARSING";

export interface AuditOutcomeInput {
  status: string;
  p0_count?: number;
  p1_count?: number;
  audit_outcome?: AuditOutcome;
  coverage_status?: CoverageStatus;
  overall_status?: "PASS" | "WARN" | "FAIL";
}

/**
 * Resolves the truthful audit outcome badge independent of export state (P0-07 / P0-02).
 * An exported audit with unresolved critical discrepancies NEVER renders as green "Verified & Exported".
 */
export function resolveAuditBadgeKind(input: AuditOutcomeInput): BadgeKind {
  const { status, p0_count = 0, p1_count = 0, audit_outcome, coverage_status, overall_status } = input;
  if (status === "WIPED") return "WIPED";
  if (status === "UPLOADING") return "UPLOADING";
  if (status === "PARSING") return "PARSING";

  if (p0_count > 0 || audit_outcome === "CRITICAL" || overall_status === "FAIL") {
    return "AUDITED_FAIL";
  }
  if (
    audit_outcome === "REVIEW_REQUIRED" ||
    coverage_status === "UNREADABLE" ||
    coverage_status === "PARTIAL"
  ) {
    return "REVIEW_REQUIRED";
  }
  if (p1_count > 0 || audit_outcome === "WARN" || overall_status === "WARN" || status === "AUDITED_WARN") {
    return "AUDITED_WARN";
  }
  if (status === "AUDITED_FAIL") return "AUDITED_FAIL";
  if (status === "AUDITED_PASS" || audit_outcome === "PASS" || overall_status === "PASS" || status === "EXPORTED") {
    return "AUDITED_PASS";
  }
  return "REVIEW_REQUIRED";
}

interface StatusBadgeProps {
  kind: BadgeKind;
  label?: string;
  count?: number;
  testId?: string;
}

export function StatusBadge({ kind, label, count, testId = "status-badge" }: StatusBadgeProps) {
  const { t } = useI18n();

  let cls = "tdg-badge-muted";
  let text = label || kind;
  let Icon = MinusCircle;

  switch (kind) {
    case "P0":
    case "AUDITED_FAIL":
      cls = "tdg-badge-danger";
      Icon = AlertCircle;
      text =
        label ||
        (kind === "P0"
          ? t("Critical", "需优先处理")
          : count !== undefined && count > 0
            ? t(`${count} critical`, `${count} 项重要差异`)
            : t("Critical discrepancies", "有重要差异"));
      break;
    case "P1":
    case "AUDITED_WARN":
    case "REVIEW_REQUIRED":
    case "L2_OCR":
      cls = "tdg-badge-warn";
      Icon = AlertTriangle;
      text =
        label ||
        (kind === "P1"
          ? t("Warning", "提醒")
          : kind === "L2_OCR"
            ? t("Scanned · Verify", "扫描件 · 需核对")
            : kind === "REVIEW_REQUIRED"
              ? t("Needs review", "需人工复核")
              : count !== undefined && count > 0
                ? t(`${count} warnings`, `${count} 项提醒`)
                : t("Warnings", "需复核提醒"));
      break;
    case "PASS":
    case "AUDITED_PASS":
      cls = "tdg-badge-success";
      Icon = CheckCircle2;
      text = label || t("Passed", "已通过");
      break;
    case "EXPORTED":
      cls = "tdg-badge-muted";
      Icon = Info;
      text = label || t("Draft exported", "已导出草稿");
      break;
    case "WIPED":
      cls = "tdg-badge-muted";
      Icon = ShieldCheck;
      text = label || t("Originals deleted", "原件已删除");
      break;
    case "INFO":
      cls = "tdg-badge-muted";
      Icon = Info;
      text = label || t("Note", "说明");
      break;
    case "SKIPPED":
      cls = "tdg-badge-muted";
      Icon = MinusCircle;
      text = label || t("Not applicable", "不适用");
      break;
    default:
      cls = "tdg-badge-muted";
      Icon = Info;
      text = label || (kind === "PARSING" ? t("Checking...", "核对中") : t("Draft upload", "待上传"));
      break;
  }

  return (
    <span
      data-testid={testId}
      data-severity={kind}
      className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold whitespace-nowrap ${cls}`}
    >
      <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span>{text}</span>
    </span>
  );
}
