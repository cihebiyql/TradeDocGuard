"use client";

import React from "react";
import { AlertCircle, AlertTriangle, CheckCircle2, Info, MinusCircle, ShieldCheck } from "lucide-react";
import { useI18n } from "@/lib/i18n";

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
  | "EXPORTED"
  | "UPLOADING"
  | "PARSING";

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
          ? t("P0 Fatal", "P0 致命")
          : count !== undefined
            ? t(`Fatal Errors · ${count}`, `有致命红灯 · ${count} 项`)
            : t("Fatal Errors", "有致命红灯"));
      break;
    case "P1":
    case "AUDITED_WARN":
    case "L2_OCR":
      cls = "tdg-badge-warn";
      Icon = AlertTriangle;
      text =
        label ||
        (kind === "P1"
          ? t("P1 Warning", "P1 预警")
          : kind === "L2_OCR"
            ? t("L2 OCR · Human Review", "L2 扫描 · 需人工复核")
            : t("Warnings / Review", "需人工复核"));
      break;
    case "PASS":
    case "AUDITED_PASS":
    case "EXPORTED":
      cls = "tdg-badge-success";
      Icon = CheckCircle2;
      text =
        label ||
        (kind === "EXPORTED"
          ? t("Verified & Exported", "已复核导出")
          : t("Passed", "已通过"));
      break;
    case "WIPED":
      cls = "tdg-badge-muted";
      Icon = ShieldCheck;
      text = label || t("Originals Wiped", "原件已擦除");
      break;
    case "INFO":
      cls = "tdg-badge-muted";
      Icon = Info;
      text = label || t("Info", "提示");
      break;
    case "SKIPPED":
      cls = "tdg-badge-muted";
      Icon = MinusCircle;
      text = label || t("Skipped (Missing Doc)", "缺单跳过");
      break;
    default:
      cls = "tdg-badge-muted";
      Icon = Info;
      text = label || (kind === "PARSING" ? t("Auditing", "预检中") : t("Draft Upload", "待上传"));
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
