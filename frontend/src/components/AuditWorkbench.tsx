"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  BookMarked,
  Check,
  CheckSquare,
  Copy,
  FileDown,
  FileSpreadsheet,
  FileText,
  Lock,
  ShieldCheck,
  Sliders,
  Square,
  Trash2,
  X,
} from "lucide-react";
import { AppShell } from "./AppShell";
import { StatusBadge } from "./StatusBadge";
import { PdfEvidenceViewer, type PdfOverlayBox } from "./PdfEvidenceViewer";
import { ExcelEvidenceViewer } from "./ExcelEvidenceViewer";
import { apiFetch, ApiError, loadDraft, removeDraft, saveDraft } from "@/lib/api";
import { useAuth } from "@/lib/authContext";
import { useI18n } from "@/lib/i18n";
import { getRuleLabel } from "@/lib/rulesCatalog";
import type {
  AmendmentNoticeDTO,
  AuditDetailDTO,
  DiffSegment,
  ExcelCellRef,
  PdfNormRect,
  RuleFindingDTO,
  SourceAnchor,
  UploadedDocumentDTO,
} from "@/lib/types";

interface AuditWorkbenchProps {
  initialAudit: AuditDetailDTO;
  onAuditUpdated?: (next: AuditDetailDTO) => void;
}

function colNumToLetter(col: number): string {
  let n = Math.max(1, Math.floor(col));
  let res = "";
  while (n > 0) {
    const rem = (n - 1) % 26;
    res = String.fromCharCode(65 + rem) + res;
    n = Math.floor((n - 1) / 26);
  }
  return res;
}

function fmtUtcIso(iso: string): string {
  return iso.length >= 19 ? `${iso.slice(0, 19).replace("T", " ")} UTC` : iso;
}

export function AuditWorkbench({ initialAudit, onAuditUpdated }: AuditWorkbenchProps) {
  const { user, refreshQuota } = useAuth();
  const { locale, t } = useI18n();
  const [audit, setAudit] = useState<AuditDetailDTO>(initialAudit);
  const [filterTab, setFilterTab] = useState<"ALERTS" | "ALL" | "PASS" | "SKIPPED">("ALERTS");
  const [activeFindingId, setActiveFindingId] = useState<string | null>(null);
  const [checkedIds, setCheckedIds] = useState<Record<string, boolean>>({});
  const [expandedGroups, setExpandedGroups] = useState<Record<string, boolean>>({});

  // Restore persisted check-off state across reloads (E-FLOW-02)
  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(`tdg_checked_${initialAudit.id}`);
      if (raw) {
        const parsed = JSON.parse(raw) as Record<string, boolean>;
        if (parsed && typeof parsed === "object") setCheckedIds(parsed);
      }
    } catch {
      // ignore storage errors
    }
  }, [initialAudit.id]);

  const toggleChecked = useCallback(
    (findingId: string) => {
      setCheckedIds((prev) => {
        const next = { ...prev, [findingId]: !prev[findingId] };
        try {
          window.localStorage.setItem(`tdg_checked_${audit.id}`, JSON.stringify(next));
        } catch {
          // ignore
        }
        return next;
      });
    },
    [audit.id]
  );

  // Right pane document & anchor focus
  const [activeDocId, setActiveDocId] = useState<string>(initialAudit.documents[0]?.id || "");
  const [activePdfPage, setActivePdfPage] = useState<number>(1);
  const [activeExcelCell, setActiveExcelCell] = useState<ExcelCellRef | null>(null);

  // Inline dual-track resolver state
  const [editingFindingId, setEditingFindingId] = useState<string | null>(null);
  const [resolveTrack, setResolveTrack] = useState<"" | "PARSER_FIX" | "DOCUMENT_DEFECT" | "WAIVE">("");
  const [resolveTargetDocId, setResolveTargetDocId] = useState<string>("");
  const [resolveValue, setResolveValue] = useState<string>("");
  const [resolveNote, setResolveNote] = useState<string>("");
  const [resolveApplyDraft, setResolveApplyDraft] = useState<boolean>(false);
  const [resolveWaiveReason, setResolveWaiveReason] = useState<string>("");
  const [resolveError, setResolveError] = useState<string | null>(null);
  const [resolving, setResolving] = useState(false);
  const [hasUnsavedDraft, setHasUnsavedDraft] = useState(false);

  // Modals
  const [amendOpen, setAmendOpen] = useState(false);
  const [amendLang, setAmendLang] = useState<"en" | "zh" | "bilingual">("bilingual");
  const [amendData, setAmendData] = useState<AmendmentNoticeDTO | null>(null);
  const [amendLoading, setAmendLoading] = useState(false);

  const [exportOpen, setExportOpen] = useState(false);
  const [exportVerified, setExportVerified] = useState(false);
  const [exportDocs, setExportDocs] = useState<Array<"CI" | "PL">>(["CI"]);
  const [exportBusy, setExportBusy] = useState(false);
  const [exportErr, setExportErr] = useState<string | null>(null);

  const [wipeOpen, setWipeOpen] = useState(false);
  const [wipeChecked, setWipeChecked] = useState(false);
  const [wipeBusy, setWipeBusy] = useState(false);
  const [wipeErr, setWipeErr] = useState<string | null>(null);

  const [calibrateOpen, setCalibrateOpen] = useState(false);
  const [calibrateBusy, setCalibrateBusy] = useState(false);
  const [calCol1Target, setCalCol1Target] = useState<"gross_weight" | "net_weight">("net_weight");
  const [calCol2Target, setCalCol2Target] = useState<"gross_weight" | "net_weight">("gross_weight");
  const [calErr, setCalErr] = useState<string | null>(null);

  const [promoteBusy, setPromoteBusy] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  const amendTriggerRef = useRef<HTMLButtonElement>(null);
  const wipeTriggerRef = useRef<HTMLButtonElement>(null);
  const activeModalRef = useRef<HTMLDivElement>(null);

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    window.setTimeout(() => {
      setToast((cur) => (cur === msg ? null : cur));
    }, 2500);
  }, []);

  useEffect(() => {
    setAudit(initialAudit);
  }, [initialAudit]);

  const anyModalOpen = amendOpen || exportOpen || wipeOpen || calibrateOpen;

  const visibleFindings = useMemo(() => {
    if (filterTab === "ALERTS") {
      return audit.findings.filter((f) => f.severity === "P0" || f.severity === "P1" || f.severity === "INFO");
    }
    if (filterTab === "PASS") return audit.findings.filter((f) => f.severity === "PASS");
    if (filterTab === "SKIPPED") return audit.findings.filter((f) => f.severity === "SKIPPED");
    return audit.findings;
  }, [audit.findings, filterTab]);

  const alertFindings = useMemo(
    () => audit.findings.filter((f) => f.severity === "P0" || f.severity === "P1"),
    [audit.findings]
  );

  const focusAnchorOnRight = useCallback(
    (anchor: SourceAnchor | undefined, preferredDocTypes: string[]) => {
      if (!anchor) return;
      if (anchor.kind === "pdf_rect") {
        const pdfDoc =
          audit.documents.find(
            (d) =>
              d.original_filename.toLowerCase().endsWith(".pdf") &&
              (preferredDocTypes.length === 0 || preferredDocTypes.includes(d.doc_type))
          ) || audit.documents.find((d) => d.original_filename.toLowerCase().endsWith(".pdf"));
        if (pdfDoc) {
          setActiveDocId(pdfDoc.id);
          setActivePdfPage(anchor.page);
          setActiveExcelCell(null);
        }
      } else if (anchor.kind === "excel_cell") {
        const xlDoc = audit.documents.find((d) =>
          d.original_filename.toLowerCase().endsWith(".xlsx") || d.original_filename.toLowerCase().endsWith(".xls")
        );
        if (xlDoc) {
          setActiveDocId(xlDoc.id);
          setActiveExcelCell(anchor);
        }
      }
    },
    [audit.documents]
  );

  const selectFinding = useCallback(
    (f: RuleFindingDTO) => {
      setActiveFindingId(f.id);
      if (f.anchors_json && f.anchors_json.length > 0) {
        focusAnchorOnRight(f.anchors_json[0], f.source_doc_types);
      } else if (f.source_doc_types.length > 0) {
        const match = audit.documents.find((d) => d.doc_type === f.source_doc_types[0]);
        if (match) setActiveDocId(match.id);
      }
    },
    [audit.documents, focusAnchorOnRight]
  );

  // Auto-select first P0/P1 finding on mount
  useEffect(() => {
    if (!activeFindingId && visibleFindings.length > 0) {
      selectFinding(visibleFindings[0]);
    }
  }, [activeFindingId, visibleFindings, selectFinding]);

  // Auto-focus & Focus Trap + Esc close for workbench modals (A-A11Y-05)
  useEffect(() => {
    if (!anyModalOpen) return;
    const modalEl = activeModalRef.current;
    if (modalEl) {
      const first = modalEl.querySelector<HTMLElement>(
        'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
      );
      first?.focus();
    }
    const onModalKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        if (wipeOpen) {
          if (wipeBusy) return;
          e.preventDefault();
          setWipeOpen(false);
          wipeTriggerRef.current?.focus();
        } else if (amendOpen) {
          e.preventDefault();
          setAmendOpen(false);
          amendTriggerRef.current?.focus();
        } else if (exportOpen && !exportBusy) {
          e.preventDefault();
          setExportOpen(false);
        } else if (calibrateOpen && !calibrateBusy) {
          e.preventDefault();
          setCalibrateOpen(false);
        }
        return;
      }
      if (e.key === "Tab" && activeModalRef.current) {
        const focusables = activeModalRef.current.querySelectorAll<HTMLElement>(
          'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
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
    window.addEventListener("keydown", onModalKey);
    return () => window.removeEventListener("keydown", onModalKey);
  }, [anyModalOpen, amendOpen, exportOpen, exportBusy, wipeOpen, wipeBusy, calibrateOpen, calibrateBusy]);

  // Keyboard flow: J/K (ArrowDown/ArrowUp) + Space check-off + 1-4 doc switch (strictly guarded!)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (anyModalOpen) return;
      const el = document.activeElement as HTMLElement | null;
      const tag = el?.tagName?.toUpperCase() || "";
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || el?.isContentEditable) {
        return;
      }

      if (e.key === "j" || e.key === "J" || e.key === "ArrowDown") {
        if (visibleFindings.length === 0) return;
        e.preventDefault();
        const curIdx = visibleFindings.findIndex((f) => f.id === activeFindingId);
        const nextIdx = Math.min(visibleFindings.length - 1, curIdx < 0 ? 0 : curIdx + 1);
        const target = visibleFindings[nextIdx];
        selectFinding(target);
        document.getElementById(`finding-card-${target.id}`)?.scrollIntoView?.({ block: "nearest" });
      } else if (e.key === "k" || e.key === "K" || e.key === "ArrowUp") {
        if (visibleFindings.length === 0) return;
        e.preventDefault();
        const curIdx = visibleFindings.findIndex((f) => f.id === activeFindingId);
        const prevIdx = Math.max(0, curIdx <= 0 ? 0 : curIdx - 1);
        const target = visibleFindings[prevIdx];
        selectFinding(target);
        document.getElementById(`finding-card-${target.id}`)?.scrollIntoView?.({ block: "nearest" });
      } else if (e.key === " " && activeFindingId) {
        e.preventDefault();
        toggleChecked(activeFindingId);
      } else if (["1", "2", "3", "4"].includes(e.key)) {
        const idx = Number(e.key) - 1;
        const target = audit.documents[idx];
        if (target) {
          e.preventDefault();
          setActiveDocId(target.id);
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [anyModalOpen, visibleFindings, activeFindingId, selectFinding, toggleChecked, audit.documents]);

  // Restore saved sessionStorage draft if any
  useEffect(() => {
    if (!user || audit.is_demo) return;
    const saved = loadDraft<{ findingId: string; track: string; value: string; note: string }>(
      user.workspace.id,
      `resolve_${audit.id}`
    );
    if (saved) {
      setEditingFindingId(saved.findingId);
      setResolveTrack(saved.track as "" | "PARSER_FIX" | "DOCUMENT_DEFECT" | "WAIVE");
      setResolveValue(saved.value);
      setResolveNote(saved.note);
      setHasUnsavedDraft(true);
    }
  }, [user, audit.id, audit.is_demo]);

  const persistDraft = (findingId: string, track: string, value: string, note: string) => {
    if (!user || audit.is_demo) return;
    saveDraft(user.workspace.id, `resolve_${audit.id}`, { findingId, track, value, note });
    setHasUnsavedDraft(true);
  };

  const clearCurrentDraft = () => {
    if (user && !audit.is_demo) {
      removeDraft(user.workspace.id, `resolve_${audit.id}`);
    }
    setHasUnsavedDraft(false);
  };

  const openResolver = (f: RuleFindingDTO) => {
    if (audit.is_demo || audit.status === "WIPED") return;
    setEditingFindingId(f.id);
    setResolveTrack("");
    setResolveError(null);
    const matchedDoc =
      audit.documents.find((d) => f.source_doc_types.includes(d.doc_type)) || audit.documents[0];
    setResolveTargetDocId(matchedDoc?.id || "");
    setResolveValue("");
    setResolveNote("");
    setResolveApplyDraft(false);
    setResolveWaiveReason("");
  };

  const selectedTargetDoc: UploadedDocumentDTO | undefined = audit.documents.find(
    (d) => d.id === resolveTargetDocId
  );
  const targetIsExternal = Boolean(selectedTargetDoc?.is_external_readonly);

  const submitResolve = async (f: RuleFindingDTO) => {
    setResolveError(null);
    if (!resolveTrack) {
      setResolveError(t("Please select Track A or Track B first", "请先选择纠偏轨道（轨道 A 或轨道 B）"));
      return;
    }
    if (resolveTrack === "PARSER_FIX") {
      if (targetIsExternal) {
        setResolveError(t("External documents (B/L, L/C, PO) are read-only", "外部单据（提单/信用证/订单）不可改绿"));
        return;
      }
      if (!resolveValue.trim()) {
        setResolveError(t("Please enter the true source value", "请输入原件真实值"));
        return;
      }
      const numVal = Number(resolveValue.replace(/,/g, ""));
      if (!Number.isNaN(numVal) && numVal < 0) {
        setResolveError(t("Value cannot be negative", "修正值不可为负数"));
        return;
      }
    }
    if (resolveTrack === "DOCUMENT_DEFECT" && !resolveValue.trim()) {
      setResolveError(t("Please enter the suggested correction value", "请输入建议更正值"));
      return;
    }
    if (resolveTrack === "WAIVE" && resolveWaiveReason.trim().length < 2) {
      setResolveError(t("Waive reason must be at least 2 characters", "豁免理由不少于 2 个字符"));
      return;
    }

    setResolving(true);
    try {
      const payload =
        resolveTrack === "PARSER_FIX"
          ? {
              mode: "PARSER_FIX",
              target_doc_id: resolveTargetDocId || undefined,
              corrected_value: resolveValue.trim(),
              revision: audit.revision,
            }
          : resolveTrack === "DOCUMENT_DEFECT"
            ? {
                mode: "DOCUMENT_DEFECT",
                target_doc_id: resolveTargetDocId || undefined,
                suggested_value: resolveValue.trim(),
                amendment_note: resolveNote.trim() || undefined,
                apply_to_draft_pdf: !targetIsExternal && resolveApplyDraft,
                revision: audit.revision,
              }
            : {
                mode: "WAIVE",
                waive_reason: resolveWaiveReason.trim(),
                revision: audit.revision,
              };

      const next = await apiFetch<AuditDetailDTO>(`/api/v1/audits/${audit.id}/findings/${f.id}/resolve`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
      if (next.revision >= audit.revision) {
        setAudit(next);
        onAuditUpdated?.(next);
      }
      clearCurrentDraft();
      setEditingFindingId(null);
      showToast(
        resolveTrack === "PARSER_FIX"
          ? t("Parser override applied · 30 rules re-ran free", "已修正解析值并免费重跑 30 条规则")
          : resolveTrack === "DOCUMENT_DEFECT"
            ? t("Confirmed document defect · Added to amendment list", "已确认原件错并归入勘误清单")
            : t("P1 warning waived with audit trail", "已记录豁免理由")
      );
    } catch (err) {
      setResolveError(err instanceof ApiError ? err.message : t("Save failed", "提交失败"));
    } finally {
      setResolving(false);
    }
  };

  const loadAmendment = useCallback(
    async (lang: "en" | "zh" | "bilingual") => {
      setAmendLang(lang);
      if (audit.is_demo && audit.amendments) {
        setAmendData(audit.amendments[lang]);
        return;
      }
      setAmendLoading(true);
      try {
        const res = await apiFetch<AmendmentNoticeDTO>(`/api/v1/audits/${audit.id}/amendment?lang=${lang}`);
        setAmendData(res);
      } catch {
        setAmendData(null);
      } finally {
        setAmendLoading(false);
      }
    },
    [audit.id, audit.is_demo, audit.amendments]
  );

  const openAmendmentModal = () => {
    setAmendOpen(true);
    void loadAmendment(amendLang);
  };

  const handleCopyAmendment = async () => {
    if (!amendData) return;
    try {
      await navigator.clipboard.writeText(amendData.text);
      showToast(t("Amendment notice copied to clipboard", "勘误清单已复制，可直接发给货代或工厂"));
    } catch {
      showToast(t("Clipboard copy failed", "复制失败，请手动全选复制"));
    }
  };

  const handleExportDraftPdf = async () => {
    if (!exportVerified || exportDocs.length === 0 || audit.is_demo) return;
    setExportBusy(true);
    setExportErr(null);
    try {
      const blob = await apiFetch<Blob>(`/api/v1/audits/${audit.id}/export/draft-pdf`, {
        method: "POST",
        body: JSON.stringify({
          human_verified: true,
          include_docs: exportDocs,
          include_audit_summary: true,
        }),
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `DRAFT_${exportDocs[0]}_${audit.reference_no}.pdf`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      setExportOpen(false);
      showToast(t("Watermarked draft PDF downloaded", "带草稿水印 PDF 已生成并下载"));
    } catch (err) {
      setExportErr(err instanceof ApiError ? err.message : t("Export failed", "导出失败"));
    } finally {
      setExportBusy(false);
    }
  };

  const handlePromoteMasters = async () => {
    if (audit.is_demo || audit.status === "WIPED") return;
    setPromoteBusy(true);
    try {
      const res = await apiFetch<{ promoted_parties: number; promoted_hs_codes: number }>(
        `/api/v1/audits/${audit.id}/promote-masters`,
        { method: "POST" }
      );
      showToast(
        t(
          `Saved ${res.promoted_parties} parties & ${res.promoted_hs_codes} HS codes to Masters`,
          `已沉淀 ${res.promoted_parties} 条抬头与 ${res.promoted_hs_codes} 条 HS 编码至主数据`
        )
      );
    } catch {
      showToast(t("Promote failed", "主数据沉淀失败"));
    } finally {
      setPromoteBusy(false);
    }
  };

  const handleConfirmWipe = async () => {
    if (!wipeChecked || audit.is_demo) return;
    setWipeBusy(true);
    setWipeErr(null);
    // Strictly NON-OPTIMISTIC: wait for HTTP 200 before mutating UI state (C-UI-21)
    try {
      await apiFetch(`/api/v1/audits/${audit.id}/wipe`, {
        method: "POST",
        body: JSON.stringify({ confirmed_irreversible: true }),
      });
      const refreshed = await apiFetch<AuditDetailDTO>(`/api/v1/audits/${audit.id}`);
      setAudit(refreshed);
      onAuditUpdated?.(refreshed);
      setWipeOpen(false);
      showToast(t("Originals permanently wiped · 180-day SHA-256 receipt issued", "原件与明文已安全擦除 · 180 天存证回执已签发"));
    } catch (err) {
      setWipeErr(err instanceof ApiError ? err.message : t("Wipe failed — originals remain unchanged", "擦除失败，原件状态未变，请重试"));
    } finally {
      setWipeBusy(false);
    }
  };

  const handleCalibrateSwap = async () => {
    const plDoc = audit.documents.find((d) => d.doc_type === "PL") || audit.documents[0];
    if (!plDoc) return;
    setCalibrateBusy(true);
    try {
      const next = await apiFetch<AuditDetailDTO>(`/api/v1/audits/${audit.id}/calibrate-columns`, {
        method: "POST",
        body: JSON.stringify({ document_id: plDoc.id, swap_nw_gw: true, revision: audit.revision }),
      });
      setAudit(next);
      onAuditUpdated?.(next);
      setCalibrateOpen(false);
      void refreshQuota();
      showToast(t("Columns swapped & 30 rules re-ran free", "列映射已校准并免费重跑 30 条规则"));
    } finally {
      setCalibrateBusy(false);
    }
  };

  // Close standard modals on Escape & restore trigger focus (A-A11Y-05)
  useEffect(() => {
    const onEsc = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (amendOpen) {
        setAmendOpen(false);
        amendTriggerRef.current?.focus();
      } else if (wipeOpen && !wipeBusy) {
        setWipeOpen(false);
        wipeTriggerRef.current?.focus();
      } else if (exportOpen && !exportBusy) {
        setExportOpen(false);
      } else if (calibrateOpen && !calibrateBusy) {
        setCalibrateOpen(false);
      }
    };
    window.addEventListener("keydown", onEsc);
    return () => window.removeEventListener("keydown", onEsc);
  }, [amendOpen, wipeOpen, wipeBusy, exportOpen, exportBusy, calibrateOpen, calibrateBusy]);

  const activeDoc = audit.documents.find((d) => d.id === activeDocId) || audit.documents[0];
  const isActiveDocExcel = Boolean(
    activeDoc && (activeDoc.original_filename.toLowerCase().endsWith(".xlsx") || activeDoc.original_filename.toLowerCase().endsWith(".xls"))
  );

  const pdfOverlays: PdfOverlayBox[] = useMemo(() => {
    if (!activeDoc || isActiveDocExcel) return [];
    const boxes: PdfOverlayBox[] = [];
    for (const f of audit.findings) {
      if (f.severity !== "P0" && f.severity !== "P1") continue;
      if (f.source_doc_types.length > 0 && !f.source_doc_types.includes(activeDoc.doc_type)) continue;
      const anchors = f.anchors_json || [];
      anchors.forEach((anc, idx) => {
        if (anc.kind !== "pdf_rect") return;
        // Match cross-doc anchors 1-to-1 with source_doc_types so foreign B/L rects never bleed onto CI!
        if (f.source_doc_types.length === anchors.length && f.source_doc_types[idx] !== activeDoc.doc_type) {
          return;
        }
        boxes.push({
          findingId: f.id,
          ruleId: f.rule_id,
          rect: anc as PdfNormRect,
          active: f.id === activeFindingId,
        });
      });
    }
    return boxes;
  }, [activeDoc, isActiveDocExcel, audit.findings, activeFindingId]);

  const reviewedCount = alertFindings.filter((f) => checkedIds[f.id] || f.status !== "OPEN").length;
  const openDefectCount = audit.findings.filter(
    (f) => (f.severity === "P0" || f.severity === "P1") && (f.status === "OPEN" || f.status === "CONFIRMED_DEFECT")
  ).length;
  const collapsedGroups = (audit.groups || []).filter((g) => g.collapsed && !expandedGroups[g.rule_id]);
  const collapsedRuleSet = new Set(collapsedGroups.map((g) => g.rule_id));

  const streamBase = audit.is_demo ? "/api/v1/demo/documents" : `/api/v1/audits/${audit.id}/documents`;

  return (
    <AppShell forceCollapsed isDemo={audit.is_demo}>
      <div className="flex h-[calc(100vh-56px)] flex-col overflow-hidden">
        {/* Sticky Workbench Header */}
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--surface)] px-4 py-2">
          <div className="flex items-center gap-2.5 min-w-0">
            <h1 className="text-base font-bold text-[var(--fg)] font-mono-num truncate">
              {audit.reference_no}
            </h1>
            <StatusBadge
              kind={
                audit.status === "WIPED"
                  ? "WIPED"
                  : audit.status === "AUDITED_PASS"
                    ? "AUDITED_PASS"
                    : audit.status === "AUDITED_WARN"
                      ? "AUDITED_WARN"
                      : "AUDITED_FAIL"
              }
              count={audit.summary.p0_count}
            />
            <span className="text-xs text-[var(--muted)] font-mono-num">
              {audit.trade_mode} · Rev {audit.revision}
            </span>
            <span aria-live="polite" className="text-xs font-medium text-[var(--fg-2)]" data-testid="review-progress">
              {t(`Reviewed ${reviewedCount}/${alertFindings.length}`, `已核销 ${reviewedCount}/${alertFindings.length}`)}
            </span>
            {hasUnsavedDraft && (
              <span className="rounded bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-[var(--warn)]">
                {t("Draft saved (unsaved)", "草稿已暂存（未生效）")}
              </span>
            )}
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              ref={amendTriggerRef}
              type="button"
              disabled={audit.status === "WIPED"}
              onClick={openAmendmentModal}
              data-testid="open-amendment-btn"
              className="tdg-btn tdg-btn-primary py-1.5 px-3 text-xs"
            >
              <Copy className="h-3.5 w-3.5" aria-hidden="true" />
              <span>
                {t("Amendment List", "生成《勘误清单》")} ({openDefectCount})
              </span>
            </button>

            <button
              type="button"
              disabled={audit.is_demo || audit.status === "WIPED"}
              onClick={() => {
                setExportVerified(false);
                setExportErr(null);
                setExportOpen(true);
              }}
              data-testid="open-export-btn"
              className="tdg-btn py-1.5 px-3 text-xs"
            >
              <FileDown className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t("Draft PDF", "导出草稿 PDF")}</span>
            </button>

            <button
              type="button"
              disabled={audit.is_demo || audit.status === "WIPED" || promoteBusy}
              onClick={() => void handlePromoteMasters()}
              data-testid="promote-masters-btn"
              className="tdg-btn py-1.5 px-3 text-xs"
            >
              <BookMarked className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t("Save to Masters", "沉淀主数据")}</span>
            </button>

            {audit.status !== "WIPED" && (
              <button
                ref={wipeTriggerRef}
                type="button"
                disabled={audit.is_demo}
                onClick={() => {
                  setWipeChecked(false);
                  setWipeErr(null);
                  setWipeOpen(true);
                }}
                data-testid="open-wipe-btn"
                className="tdg-btn tdg-btn-danger-outline py-1.5 px-3 text-xs"
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("Wipe Originals", "立即删除本票原件")}</span>
              </button>
            )}
          </div>
        </div>

        {/* Bound Master Removed Info Notice (B-EDGE-17) */}
        {audit.bound_master_removed && (
          <div className="border-b border-[var(--border)] bg-[var(--surface-warm)] px-4 py-1.5 text-xs text-[var(--muted)]">
            {t(
              "Note: The bound Master Party record was later removed; historical snapshot results remain preserved.",
              "提示：本票原绑定的标准抬头主数据已移除，历史审单基线快照仍完整只读保留。"
            )}
          </div>
        )}

        {/* Dual-Pane Split Workspace (45% Left Discrepancies / 55% Right Document Evidence) */}
        <div className="flex min-h-0 flex-1 overflow-hidden">
          {/* LEFT PANE (45%) */}
          <section
            aria-label={t("Discrepancy checklist", "30 项审单核销区")}
            className="flex w-[45%] min-w-[340px] flex-col border-r border-[var(--border)] bg-[var(--bg)] overflow-hidden"
          >
            {/* Filter Pills + Keyboard Hint */}
            <div className="flex items-center justify-between gap-2 border-b border-[var(--border-soft)] bg-[var(--surface)] px-3 py-2 text-xs">
              <div className="flex items-center gap-1">
                {(
                  [
                    ["ALERTS", t(`Alerts (${alertFindings.length})`, `异常 (${alertFindings.length})`)],
                    ["ALL", t(`All (${audit.findings.length})`, `全部 (${audit.findings.length})`)],
                    ["PASS", t(`Pass (${audit.summary.pass_count ?? 0})`, `通过 (${audit.summary.pass_count ?? 0})`)],
                    ["SKIPPED", t(`Skipped (${audit.summary.skipped_count ?? 0})`, `跳过 (${audit.summary.skipped_count ?? 0})`)],
                  ] as const
                ).map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setFilterTab(key)}
                    className={`rounded-full px-2.5 py-1 text-xs font-semibold transition-colors ${
                      filterTab === key
                        ? "bg-[var(--accent)] text-white"
                        : "bg-[var(--surface-warm)] text-[var(--fg-2)] hover:text-[var(--fg)]"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <span className="text-[11px] text-[var(--muted)] font-mono-num hidden xl:inline">
                J/K · Space · 1-4
              </span>
            </div>

            {/* Findings Scroll List */}
            <div className="flex-1 overflow-y-auto p-3 space-y-2.5">
              {/* Cascade >5 Collapse Cards (C-UI-17) */}
              {collapsedGroups.map((g) => (
                <div
                  key={`collapse-${g.rule_id}`}
                  data-testid={`cascade-collapse-${g.rule_id}`}
                  className="rounded-md border border-[var(--warn)] bg-amber-50/70 p-3 text-xs"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-bold text-[var(--warn)]">
                      {g.rule_id} · {t(`${g.hit_count} repeated hits — possible column swap`, `连续命中 ${g.hit_count} 条同类异常，建议先校准列映射`)}
                    </span>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        disabled={audit.is_demo || audit.status === "WIPED"}
                        onClick={() => setCalibrateOpen(true)}
                        className="tdg-btn tdg-btn-primary py-1 px-2 text-[11px]"
                      >
                        <Sliders className="h-3 w-3" aria-hidden="true" />
                        <span>{t("Calibrate Columns", "校准列映射")}</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => setExpandedGroups((prev) => ({ ...prev, [g.rule_id]: true }))}
                        className="tdg-btn py-1 px-2 text-[11px]"
                      >
                        {t(`Expand all ${g.hit_count}`, `展开全部 ${g.hit_count} 条明细`)}
                      </button>
                    </div>
                  </div>
                </div>
              ))}

              {visibleFindings.length === 0 ? (
                <div className="rounded-md border border-[var(--border)] bg-[var(--surface)] p-6 text-center text-sm text-[var(--muted)]">
                  {t("No items under this filter.", "当前筛选下暂无条目。")}
                </div>
              ) : (
                visibleFindings.map((f) => {
                  if (collapsedRuleSet.has(f.rule_id) && (f.severity === "P0" || f.severity === "P1")) {
                    return null;
                  }
                  const isActive = f.id === activeFindingId;
                  const isChecked = Boolean(checkedIds[f.id]);
                  const isEditing = editingFindingId === f.id;
                  const detail = f.detail_json || {};
                  const summary = typeof detail.summary === "string" ? detail.summary : "";
                  const diffSegments = Array.isArray(detail.diff_segments)
                    ? (detail.diff_segments as DiffSegment[])
                    : [];

                  return (
                    <article
                      key={f.id}
                      id={`finding-card-${f.id}`}
                      tabIndex={isActive ? 0 : -1}
                      data-testid={`finding-card-${f.rule_id}`}
                      data-active={isActive ? "true" : "false"}
                      aria-current={isActive ? "true" : undefined}
                      onClick={() => selectFinding(f)}
                      className="tdg-finding-card p-3 cursor-pointer"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-center gap-2 flex-wrap">
                          <StatusBadge kind={f.severity} />
                          <span className="text-xs font-bold text-[var(--fg)]">
                            {getRuleLabel(f.rule_id, locale)}
                          </span>
                          {f.requires_human_review && <StatusBadge kind="L2_OCR" />}
                          {f.status === "RESOLVED_PARSER" && (
                            <span className="rounded px-1.5 py-0.5 text-[11px] font-semibold tdg-badge-success">
                              {t("Parser Fixed", "已纠解析转绿")}
                            </span>
                          )}
                          {f.status === "CONFIRMED_DEFECT" && (
                            <span className="rounded px-1.5 py-0.5 text-[11px] font-semibold tdg-badge-danger">
                              {t("Confirmed Defect · In Amendment", "已确认原件错 · 已入勘误")}
                            </span>
                          )}
                          {f.status === "WAIVED" && (
                            <span className="rounded px-1.5 py-0.5 text-[11px] font-semibold tdg-badge-muted">
                              {t("Waived", "已豁免")}
                            </span>
                          )}
                        </div>

                        {(f.severity === "P0" || f.severity === "P1") && (
                          <button
                            type="button"
                            role="checkbox"
                            aria-checked={isChecked}
                            aria-label={t("Toggle reviewed", "切换已核销状态")}
                            onClick={(e) => {
                              e.stopPropagation();
                              toggleChecked(f.id);
                            }}
                            className="shrink-0 rounded p-0.5 text-[var(--muted)] hover:text-[var(--accent)]"
                          >
                            {isChecked ? (
                              <CheckSquare className="h-4 w-4 text-[var(--success)]" aria-hidden="true" />
                            ) : (
                              <Square className="h-4 w-4" aria-hidden="true" />
                            )}
                          </button>
                        )}
                      </div>

                      {summary && (
                        <p className="mt-1.5 text-xs text-[var(--fg-2)] break-words font-mono-num">
                          {summary}
                        </p>
                      )}

                      {/* Entity Character/Token Diff Rendering (XSS-safe text only, <del> for deletions!) */}
                      {diffSegments.length > 0 && (
                        <div className="mt-2 rounded border border-[var(--border-soft)] bg-[var(--bg)] p-2 text-xs space-y-1">
                          {diffSegments.slice(0, 4).map((seg, i) => (
                            <div key={i} className="flex flex-wrap items-center gap-1.5">
                              {seg.a && <del className="tdg-diff-del">{seg.a}</del>}
                              <span aria-hidden="true" className="text-[var(--muted)]">→</span>
                              {seg.b && <span className="tdg-diff-ins">{seg.b}</span>}
                            </div>
                          ))}
                        </div>
                      )}

                      {/* Source Document Anchor Badges + Inline Resolve Trigger */}
                      <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          {(f.anchors_json || []).map((anc, idx) => {
                            const ancDocType =
                              f.source_doc_types.length === (f.anchors_json || []).length
                                ? f.source_doc_types[idx]
                                : f.source_doc_types[0] || "PDF";
                            return (
                              <button
                                key={idx}
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  setActiveFindingId(f.id);
                                  focusAnchorOnRight(anc, [ancDocType]);
                                }}
                                className="inline-flex items-center gap-1 rounded border border-[var(--border)] bg-[var(--surface-warm)] px-2 py-0.5 text-[11px] font-semibold text-[var(--fg-2)] hover:border-[var(--accent)] hover:text-[var(--accent)] font-mono-num"
                              >
                                {anc.kind === "pdf_rect"
                                  ? `${ancDocType} · P${anc.page}`
                                  : `PL · ${anc.sheet}!${colNumToLetter(anc.col)}${anc.row}`}
                              </button>
                            );
                          })}
                        </div>

                        {(f.severity === "P0" || f.severity === "P1") && !audit.is_demo && audit.status !== "WIPED" && (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              if (isEditing) setEditingFindingId(null);
                              else openResolver(f);
                            }}
                            data-testid={`resolve-toggle-${f.rule_id}`}
                            className="tdg-btn py-1 px-2 text-[11px]"
                          >
                            {isEditing ? t("Close", "收起") : t("Resolve / Annotate", "双轨纠偏")}
                          </button>
                        )}
                      </div>

                      {/* Inline Dual-Track Resolution Panel */}
                      {isEditing && (
                        <div
                          onClick={(e) => e.stopPropagation()}
                          data-testid={`resolve-panel-${f.rule_id}`}
                          className="mt-3 rounded-md border border-[var(--border)] bg-[var(--surface-warm)] p-3 space-y-2.5 text-xs"
                        >
                          <div>
                            <label htmlFor={`doc-sel-${f.id}`} className="mb-1 block font-semibold text-[var(--fg-2)]">
                              {t("Target Document", "涉及单据")}
                            </label>
                            <select
                              id={`doc-sel-${f.id}`}
                              value={resolveTargetDocId}
                              onChange={(e) => setResolveTargetDocId(e.target.value)}
                              className="tdg-input py-1 text-xs"
                            >
                              {audit.documents.map((d) => (
                                <option key={d.id} value={d.id}>
                                  {d.doc_type} · {d.original_filename} {d.is_external_readonly ? t("(External Read-Only)", "（外部单只读）") : ""}
                                </option>
                              ))}
                            </select>
                          </div>

                          {targetIsExternal && (
                            <div className="flex items-center gap-1.5 rounded border border-[var(--warn)] bg-white px-2.5 py-1.5 text-[var(--warn)]">
                              <Lock className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                              <span>
                                {t(
                                  "External document (B/L / L/C / PO) is strictly read-only — cannot be turned green via parser override.",
                                  "外部单据（Draft B/L / L/C / PO）强制只读，不可通过解析修正洗绿，仅可确认原件错归入《勘误清单》。"
                                )}
                              </span>
                            </div>
                          )}

                          <div className="flex flex-wrap gap-2">
                            {!targetIsExternal && (
                              <label className="inline-flex items-center gap-1.5 cursor-pointer font-medium">
                                <input
                                  type="radio"
                                  name={`track-${f.id}`}
                                  checked={resolveTrack === "PARSER_FIX"}
                                  onChange={() => {
                                    setResolveTrack("PARSER_FIX");
                                    persistDraft(f.id, "PARSER_FIX", resolveValue, resolveNote);
                                  }}
                                />
                                <span>{t("Track A: Parser Fix (Free Re-run)", "轨道 A：仅纠正解析误差（免费重跑·不入勘误）")}</span>
                              </label>
                            )}
                            <label className="inline-flex items-center gap-1.5 cursor-pointer font-medium">
                              <input
                                type="radio"
                                name={`track-${f.id}`}
                                checked={resolveTrack === "DOCUMENT_DEFECT"}
                                onChange={() => {
                                  setResolveTrack("DOCUMENT_DEFECT");
                                  persistDraft(f.id, "DOCUMENT_DEFECT", resolveValue, resolveNote);
                                }}
                              />
                              <span>{t("Track B: Confirmed Original Defect", "轨道 B：确认原件有错（入勘误清单）")}</span>
                            </label>
                            {f.severity === "P1" && f.waivable && (
                              <label className="inline-flex items-center gap-1.5 cursor-pointer font-medium">
                                <input
                                  type="radio"
                                  name={`track-${f.id}`}
                                  checked={resolveTrack === "WAIVE"}
                                  onChange={() => setResolveTrack("WAIVE")}
                                />
                                <span>{t("Waive P1 Warning", "人工豁免 P1 预警")}</span>
                              </label>
                            )}
                          </div>

                          {(resolveTrack === "PARSER_FIX" || resolveTrack === "DOCUMENT_DEFECT") && (
                            <>
                              <div>
                                <label htmlFor={`val-${f.id}`} className="mb-1 block font-semibold text-[var(--fg-2)]">
                                  {resolveTrack === "PARSER_FIX"
                                    ? t("True Source Value", "原文真实值")
                                    : t("Suggested Correct Value", "建议更正值")}
                                </label>
                                <input
                                  id={`val-${f.id}`}
                                  type="text"
                                  value={resolveValue}
                                  onChange={(e) => {
                                    setResolveValue(e.target.value);
                                    persistDraft(f.id, resolveTrack, e.target.value, resolveNote);
                                  }}
                                  aria-invalid={resolveError ? "true" : "false"}
                                  aria-describedby={resolveError ? `err-${f.id}` : undefined}
                                  className="tdg-input py-1 text-xs font-mono-num"
                                />
                              </div>

                              {resolveTrack === "DOCUMENT_DEFECT" && (
                                <>
                                  <div>
                                    <label htmlFor={`note-${f.id}`} className="mb-1 block font-semibold text-[var(--fg-2)]">
                                      {t("Amendment Note (Optional)", "勘误补充说明（可选）")}
                                    </label>
                                    <textarea
                                      id={`note-${f.id}`}
                                      rows={2}
                                      value={resolveNote}
                                      onChange={(e) => {
                                        setResolveNote(e.target.value);
                                        persistDraft(f.id, resolveTrack, resolveValue, e.target.value);
                                      }}
                                      className="tdg-input py-1 text-xs"
                                    />
                                  </div>
                                  {!targetIsExternal && (
                                    <label className="inline-flex items-center gap-1.5 cursor-pointer">
                                      <input
                                        type="checkbox"
                                        checked={resolveApplyDraft}
                                        onChange={(e) => setResolveApplyDraft(e.target.checked)}
                                      />
                                      <span>{t("Apply to internal Draft CI/PL PDF", "同步写入内部草稿 CI/PL 修正值")}</span>
                                    </label>
                                  )}
                                </>
                              )}
                            </>
                          )}

                          {resolveTrack === "WAIVE" && (
                            <div>
                              <label htmlFor={`waive-${f.id}`} className="mb-1 block font-semibold text-[var(--fg-2)]">
                                {t("UCP 600 / Review Justification", "豁免核验理由（至少 2 字）")}
                              </label>
                              <input
                                id={`waive-${f.id}`}
                                type="text"
                                value={resolveWaiveReason}
                                onChange={(e) => setResolveWaiveReason(e.target.value)}
                                aria-invalid={resolveError ? "true" : "false"}
                                className="tdg-input py-1 text-xs"
                              />
                            </div>
                          )}

                          {resolveError && (
                            <p id={`err-${f.id}`} role="alert" className="font-semibold text-[var(--danger)]">
                              {resolveError}
                            </p>
                          )}

                          <div className="flex items-center gap-2 pt-1">
                            <button
                              type="button"
                              disabled={resolving}
                              onClick={() => void submitResolve(f)}
                              className="tdg-btn tdg-btn-primary py-1 px-3 text-xs"
                            >
                              {resolving
                                ? t("Saving...", "保存中...")
                                : resolveTrack === "PARSER_FIX"
                                  ? t("Save & Free Re-run 30 Rules", "保存并免费重跑 30 条规则")
                                  : t("Confirm", "确认提交")}
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                clearCurrentDraft();
                                setEditingFindingId(null);
                              }}
                              className="tdg-btn py-1 px-2.5 text-xs"
                            >
                              {t("Cancel", "取消")}
                            </button>
                          </div>
                        </div>
                      )}
                    </article>
                  );
                })
              )}
            </div>
          </section>

          {/* RIGHT PANE (55%): Document Evidence Viewer OR 180-Day SHA-256 Wiped Receipt */}
          <section
            aria-label={t("Original document evidence viewer", "原文红框与表格溯源预览区")}
            className="flex w-[55%] min-w-0 flex-col bg-[var(--surface-warm)] overflow-hidden"
          >
            {audit.status === "WIPED" && audit.wipe_receipt ? (
              <div
                data-testid="wiped-receipt-panel"
                className="m-auto max-w-lg rounded-lg border border-[var(--border)] bg-[var(--surface)] p-6 space-y-4"
              >
                <div className="flex items-center gap-2 text-[var(--success)]">
                  <ShieldCheck className="h-6 w-6" aria-hidden="true" />
                  <h2 className="text-lg font-bold text-[var(--fg)]">
                    {t("Originals Permanently Wiped · 180-Day SHA-256 Receipt", "原件与商业明文已安全擦除 · 180 天存证回执")}
                  </h2>
                </div>
                <p className="text-xs text-[var(--fg-2)]">
                  {t(
                    "All uploaded source files and extracted commercial prices/addresses have been physically removed. Only desensitized cryptographic hashes and audit timestamps are retained for 180 days.",
                    "全部上传原件已从磁盘安全擦除，提取的单价、金额与客户地址明文已同步清空；仅保留以下脱敏 SHA-256 哈希存证 180 天。"
                  )}
                </p>
                <div className="rounded border border-[var(--border-soft)] bg-[var(--bg)] p-3 text-xs space-y-1.5 font-mono-num">
                  <div>
                    <span className="text-[var(--muted)]">{t("Wiped At:", "擦除时间：")} </span>
                    <span>{fmtUtcIso(audit.wipe_receipt.wiped_at)}</span>
                  </div>
                  <div>
                    <span className="text-[var(--muted)]">{t("Receipt Retained Until:", "存证留存至：")} </span>
                    <span>{fmtUtcIso(audit.wipe_receipt.receipt_expires_at)}</span>
                  </div>
                  <div className="pt-1 border-t border-[var(--border-soft)] space-y-1">
                    {audit.wipe_receipt.document_hashes.map((dh, idx) => (
                      <div key={idx} className="break-all">
                        <span className="font-semibold text-[var(--accent)]">[{dh.doc_type}]</span>{" "}
                        <span className="text-[var(--fg-2)]">{dh.sha256_hash}</span>
                      </div>
                    ))}
                  </div>
                </div>
                <Link href="/audits" className="tdg-btn text-xs no-underline">
                  {t("Back to Audit Tasks", "返回审单任务台")}
                </Link>
              </div>
            ) : (
              <>
                {/* Document Switch Tabs */}
                <div className="flex items-center gap-1 border-b border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 overflow-x-auto">
                  {audit.documents.map((doc, idx) => {
                    const isXl =
                      doc.original_filename.toLowerCase().endsWith(".xlsx") ||
                      doc.original_filename.toLowerCase().endsWith(".xls");
                    const active = doc.id === activeDoc?.id;
                    return (
                      <button
                        key={doc.id}
                        type="button"
                        data-testid={`doc-tab-${doc.doc_type}`}
                        onClick={() => setActiveDocId(doc.id)}
                        className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-semibold whitespace-nowrap border ${
                          active
                            ? "border-[var(--accent)] bg-[var(--accent)] text-white"
                            : "border-[var(--border)] bg-[var(--surface)] text-[var(--fg-2)] hover:bg-[var(--surface-warm)]"
                        }`}
                      >
                        {isXl ? (
                          <FileSpreadsheet className="h-3.5 w-3.5" aria-hidden="true" />
                        ) : (
                          <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                        )}
                        <span className="font-mono-num">{idx + 1}.</span>
                        <span>{doc.doc_type}</span>
                        {doc.is_external_readonly && <Lock className="h-3 w-3 opacity-80" aria-hidden="true" />}
                      </button>
                    );
                  })}
                </div>

                {/* Real PDF or Virtual Excel Viewer */}
                <div className="min-h-0 flex-1 overflow-hidden">
                  {activeDoc ? (
                    isActiveDocExcel ? (
                      <ExcelEvidenceViewer
                        previewUrl={`${streamBase}/${activeDoc.id}/sheet-preview`}
                        activeCell={activeExcelCell}
                      />
                    ) : (
                      <PdfEvidenceViewer
                        streamUrl={`${streamBase}/${activeDoc.id}/stream`}
                        targetPage={activePdfPage}
                        overlays={pdfOverlays}
                        onSelectFinding={(fid) => {
                          const target = audit.findings.find((f) => f.id === fid);
                          if (target) setActiveFindingId(target.id);
                        }}
                      />
                    )
                  ) : (
                    <div className="flex h-full items-center justify-center text-xs text-[var(--muted)]">
                      {t("No documents attached", "暂无原件")}
                    </div>
                  )}
                </div>
              </>
            )}
          </section>
        </div>
      </div>

      {/* Modal 1: Three-Mode Amendment List */}
      {amendOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
          onClick={() => {
            setAmendOpen(false);
            amendTriggerRef.current?.focus();
          }}
        >
          <div
            ref={activeModalRef}
            role="dialog"
            aria-modal="true"
            aria-labelledby="amend-modal-title"
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-2xl rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 shadow-xl space-y-4"
          >
            <div className="flex items-center justify-between">
              <h2 id="amend-modal-title" className="text-base font-bold text-[var(--fg)]">
                {t("Amendment Notice (EN / 中文 / Bilingual)", "三态《勘误清单》")}
              </h2>
              <button
                type="button"
                aria-label={t("Close", "关闭")}
                onClick={() => {
                  setAmendOpen(false);
                  amendTriggerRef.current?.focus();
                }}
                className="tdg-btn p-1"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            <div className="flex items-center justify-between gap-2 flex-wrap">
              <div className="inline-flex rounded-md border border-[var(--border)] p-0.5 bg-[var(--bg)]">
                {(
                  [
                    ["en", "English"],
                    ["zh", "中文"],
                    ["bilingual", t("Bilingual", "中英双语")],
                  ] as const
                ).map(([code, lbl]) => (
                  <button
                    key={code}
                    type="button"
                    data-testid={`amend-lang-${code}`}
                    onClick={() => void loadAmendment(code)}
                    className={`rounded px-3 py-1 text-xs font-semibold ${
                      amendLang === code ? "bg-[var(--accent)] text-white" : "text-[var(--fg-2)]"
                    }`}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
              {amendData && (
                <span className="text-xs text-[var(--muted)]">
                  {amendData.white_label
                    ? t("White-Label Output (Forwarder/Enterprise)", "白牌无水印输出")
                    : t("Branded Footer (Free/Exporter)", "轻署名页脚（升级货代版可去标白牌）")}
                </span>
              )}
            </div>

            <pre
              data-testid="amendment-preview-text"
              className="max-h-80 overflow-auto whitespace-pre-wrap rounded border border-[var(--border)] bg-[var(--bg)] p-3 text-xs font-mono-num text-[var(--fg)]"
            >
              {amendLoading ? t("Generating amendment notice...", "正在生成勘误清单...") : amendData?.text || ""}
            </pre>

            <div className="flex items-center justify-end gap-2">
              <button type="button" onClick={() => void handleCopyAmendment()} className="tdg-btn tdg-btn-primary text-xs">
                <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("Copy Full Notice", "一键复制全文")}</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal 2: Export Watermarked Draft CI/PL PDF */}
      {exportOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={() => !exportBusy && setExportOpen(false)}>
          <div
            ref={activeModalRef}
            role="dialog"
            aria-modal="true"
            aria-labelledby="export-modal-title"
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 shadow-xl space-y-4"
          >
            <h2 id="export-modal-title" className="text-base font-bold text-[var(--fg)]">
              {t("Export Corrected Draft CI / PL PDF", "导出修正版草稿 CI / PL PDF")}
            </h2>
            <div className="rounded border border-[var(--warn)] bg-amber-50 p-3 text-xs text-[var(--warn)] space-y-1">
              <p className="font-bold">DRAFT REFERENCE — VERIFY BEFORE SUBMISSION</p>
              <p>
                {t(
                  "All exported drafts carry an unremovable watermark. External B/L and L/C documents are never re-issued here.",
                  "导出草稿每页强制附带不可移除草稿水印；外部提单与信用证不在草稿重出之列。"
                )}
              </p>
            </div>

            <div className="space-y-2 text-xs">
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={exportDocs.includes("CI")}
                  onChange={(e) =>
                    setExportDocs((prev) =>
                      e.target.checked ? Array.from(new Set<"CI" | "PL">([...prev, "CI"])) : prev.filter((x) => x !== "CI")
                    )
                  }
                />
                <span>{t("Commercial Invoice (CI) Draft", "商业发票（CI）修正草稿")}</span>
              </label>
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={exportDocs.includes("PL")}
                  onChange={(e) =>
                    setExportDocs((prev) =>
                      e.target.checked ? Array.from(new Set<"CI" | "PL">([...prev, "PL"])) : prev.filter((x) => x !== "PL")
                    )
                  }
                />
                <span>{t("Packing List (PL) Draft", "装箱单（PL）修正草稿")}</span>
              </label>
            </div>

            <label className="flex items-start gap-2 rounded border border-[var(--border)] bg-[var(--bg)] p-3 text-xs cursor-pointer">
              <input
                type="checkbox"
                data-testid="human-verified-checkbox"
                checked={exportVerified}
                onChange={(e) => setExportVerified(e.target.checked)}
                className="mt-0.5"
              />
              <span>
                {t(
                  "I have manually verified all figures, weights, and trade terms and accept responsibility before submission.",
                  "我已人工复核全部金额、重量与贸易条款，知晓此文件为参考草稿并在正式交单前承担最终核验责任。"
                )}
              </span>
            </label>

            {exportErr && <p role="alert" className="text-xs font-semibold text-[var(--danger)]">{exportErr}</p>}

            <div className="flex justify-end gap-2">
              <button type="button" disabled={exportBusy} onClick={() => setExportOpen(false)} className="tdg-btn text-xs">
                {t("Cancel", "取消")}
              </button>
              <button
                type="button"
                disabled={!exportVerified || exportDocs.length === 0 || exportBusy}
                onClick={() => void handleExportDraftPdf()}
                data-testid="confirm-export-pdf-btn"
                className="tdg-btn tdg-btn-primary text-xs"
              >
                {exportBusy ? t("Generating PDF...", "生成中...") : t("Verify & Download Draft PDF", "确认复核并下载草稿 PDF")}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal 3: Single-Audit Atomic Wipe Confirmation (Non-Optimistic!) */}
      {wipeOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={() => !wipeBusy && setWipeOpen(false)}>
          <div
            ref={activeModalRef}
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="wipe-modal-title"
            aria-describedby="wipe-modal-desc"
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md rounded-lg border border-[var(--danger)] bg-[var(--surface)] p-5 shadow-xl space-y-4"
          >
            <div className="flex items-center gap-2 text-[var(--danger)]">
              <AlertCircle className="h-5 w-5" aria-hidden="true" />
              <h2 id="wipe-modal-title" className="text-base font-bold">
                {t("Permanently Wipe Originals & Commercial Plaintext", "确认立即物理删除本票原件与敏感明文")}
              </h2>
            </div>
            <p id="wipe-modal-desc" className="text-xs text-[var(--fg-2)]">
              {t(
                "This irreversible action physically deletes uploaded source PDFs/Excels from disk and wipes extracted unit prices & customer addresses. Only 64-char SHA-256 hashes are retained for 180 days. Saved Master Parties are NOT affected.",
                "此操作不可撤销：将立即物理删除磁盘源 PDF/Excel 并清空提取的单价与客户地址明文，仅保留 180 天脱敏 SHA-256 存证；已沉淀至主数据页的抬头不受影响。"
              )}
            </p>
            <ul className="rounded border border-[var(--border-soft)] bg-[var(--bg)] p-2.5 text-xs font-mono-num space-y-1">
              {audit.documents.map((d) => (
                <li key={d.id}>
                  [{d.doc_type}] {d.original_filename}
                </li>
              ))}
            </ul>
            <label className="flex items-center gap-2 text-xs cursor-pointer">
              <input
                type="checkbox"
                data-testid="wipe-confirm-checkbox"
                checked={wipeChecked}
                onChange={(e) => setWipeChecked(e.target.checked)}
              />
              <span>{t("I understand this wipe is irreversible.", "我已知晓此擦除不可撤销。")}</span>
            </label>
            {wipeErr && <p role="alert" className="text-xs font-semibold text-[var(--danger)]">{wipeErr}</p>}
            <div className="flex justify-end gap-2">
              <button type="button" disabled={wipeBusy} onClick={() => setWipeOpen(false)} className="tdg-btn text-xs">
                {t("Cancel", "取消")}
              </button>
              <button
                type="button"
                disabled={!wipeChecked || wipeBusy}
                onClick={() => void handleConfirmWipe()}
                data-testid="confirm-wipe-btn"
                className="tdg-btn tdg-btn-danger text-xs"
              >
                {wipeBusy ? t("Wiping...", "正在擦除...") : t("Confirm Permanent Wipe", "确认立即删除原件")}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal 4: Column Mapping Calibration (Cascade >5) */}
      {calibrateOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={() => !calibrateBusy && setCalibrateOpen(false)}>
          <div
            ref={activeModalRef}
            role="dialog"
            aria-modal="true"
            aria-labelledby="cal-modal-title"
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 shadow-xl space-y-4"
          >
            <h2 id="cal-modal-title" className="text-base font-bold text-[var(--fg)]">
              {t("Calibrate Packing List Column Mapping", "校准装箱单列映射")}
            </h2>
            <p className="text-xs text-[var(--fg-2)]">
              {t(
                "Detected >5 repeated weight inversions. Confirm target mapping for Net Weight (NW) and Gross Weight (GW) columns and re-run all 30 deterministic rules free of charge.",
                "检测到超过 5 行同类毛净重倒挂，疑似供应商模板将毛重与净重列对调。请确认目标列映射并免费重跑 30 条规则（0 扣额）。"
              )}
            </p>
            <div className="grid grid-cols-2 gap-3 text-xs">
              <div>
                <label htmlFor="cal-col-1" className="mb-1 block font-semibold text-[var(--fg-2)]">
                  {t("Source Column A (was GW)", "原模板毛重列")}
                </label>
                <select
                  id="cal-col-1"
                  value={calCol1Target}
                  onChange={(e) => {
                    setCalCol1Target(e.target.value as "gross_weight" | "net_weight");
                    setCalErr(null);
                  }}
                  className="tdg-input text-xs"
                >
                  <option value="gross_weight">{t("Gross Weight (GW)", "毛重（GW）")}</option>
                  <option value="net_weight">{t("Net Weight (NW)", "净重（NW）")}</option>
                </select>
              </div>
              <div>
                <label htmlFor="cal-col-2" className="mb-1 block font-semibold text-[var(--fg-2)]">
                  {t("Source Column B (was NW)", "原模板净重列")}
                </label>
                <select
                  id="cal-col-2"
                  value={calCol2Target}
                  onChange={(e) => {
                    setCalCol2Target(e.target.value as "gross_weight" | "net_weight");
                    setCalErr(null);
                  }}
                  className="tdg-input text-xs"
                >
                  <option value="gross_weight">{t("Gross Weight (GW)", "毛重（GW）")}</option>
                  <option value="net_weight">{t("Net Weight (NW)", "净重（NW）")}</option>
                </select>
              </div>
            </div>
            {calErr && (
              <p role="alert" className="text-xs font-semibold text-[var(--danger)]">
                {calErr}
              </p>
            )}
            <div className="flex justify-end gap-2">
              <button type="button" disabled={calibrateBusy} onClick={() => setCalibrateOpen(false)} className="tdg-btn text-xs">
                {t("Cancel", "取消")}
              </button>
              <button
                type="button"
                disabled={calibrateBusy}
                onClick={() => {
                  if (calCol1Target === calCol2Target) {
                    setCalErr(t("Duplicate target field mapping is not allowed.", "存在重复绑定的目标字段，请分别指向毛重与净重。"));
                    return;
                  }
                  setCalErr(null);
                  void handleCalibrateSwap();
                }}
                data-testid="confirm-calibrate-btn"
                className="tdg-btn tdg-btn-primary text-xs"
              >
                {calibrateBusy ? t("Re-running...", "重跑中...") : t("Save Mapping & Free Re-run", "保存并免费重跑")}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Non-blocking Aria-Live Toast */}
      {toast && (
        <div
          role="status"
          aria-live="polite"
          data-testid="workbench-toast"
          className="fixed bottom-4 right-4 z-50 flex items-center gap-2 rounded-md border border-[var(--accent)] bg-[var(--surface)] px-4 py-2.5 text-xs font-semibold text-[var(--fg)] shadow-lg"
        >
          <Check className="h-4 w-4 text-[var(--success)]" aria-hidden="true" />
          <span>{toast}</span>
        </div>
      )}
    </AppShell>
  );
}
