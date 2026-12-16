"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  AlertTriangle,
  BookMarked,
  Calendar,
  Check,
  CheckCircle2,
  CheckSquare,
  ChevronDown,
  ChevronRight,
  Copy,
  Download,
  FileDown,
  FileSpreadsheet,
  FileText,
  HelpCircle,
  Image as ImageIcon,
  Lock,
  RefreshCw,
  ShieldCheck,
  Sliders,
  Sparkles,
  Square,
  Trash2,
  X,
} from "lucide-react";
import { AppShell } from "./AppShell";
import { StatusBadge, resolveAuditBadgeKind } from "./StatusBadge";
import { PdfEvidenceViewer, type PdfOverlayBox } from "./PdfEvidenceViewer";
import { ImageEvidenceViewer } from "./ImageEvidenceViewer";
import { ExcelEvidenceViewer, type ExcelEvidenceContext } from "./ExcelEvidenceViewer";
import {
  apiFetch,
  ApiError,
  clearAuditLocalState,
  loadDraft,
  removeDraft,
  saveDraft,
  WIPE_EVENT_STORAGE_KEY,
} from "@/lib/api";
import { useAuth } from "@/lib/authContext";
import { useI18n } from "@/lib/i18n";
import { getRuleLabel } from "@/lib/rulesCatalog";
import type {
  AmbiguousDateDTO,
  AmendmentNoticeDTO,
  AuditDetailDTO,
  CorrectionTargetDTO,
  DiffSegment,
  ExcelCellRef,
  Locale,
  PdfNormRect,
  RuleFindingDTO,
  SourceAnchor,
  UploadedDocumentDTO,
  WipeReceiptDTO,
} from "@/lib/types";

interface AuditWorkbenchProps {
  initialAudit: AuditDetailDTO;
  onAuditUpdated?: (next: AuditDetailDTO) => void;
}

interface PersistedResolveDraft {
  findingId: string;
  track: "" | "PARSER_FIX" | "DOCUMENT_DEFECT" | "WAIVE";
  targetDocId: string;
  fieldPath: string;
  correctedValue: string;
  suggestedValue: string;
  amendmentNote: string;
  applyToDraft: boolean;
  waiverReason: string;
  revision: number;
}

const WEIGHT_CALIBRATION_RULES = new Set(["R04", "R05", "R09", "R10", "R15", "R16"]);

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

function fmtLocalDateTime(iso: string | null | undefined, locale: Locale): string {
  if (!iso) return "—";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) {
    return iso.length >= 16 ? iso.slice(0, 16).replace("T", " ") : iso;
  }
  try {
    return new Intl.DateTimeFormat(locale === "zh-CN" ? "zh-CN" : "en-GB", {
      year: "numeric",
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    }).format(dt);
  } catch {
    return iso.slice(0, 16).replace("T", " ");
  }
}

function fmtIsoDateReadable(isoDate: string, locale: Locale): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(isoDate.trim());
  if (!m) return isoDate;
  const dt = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])));
  try {
    return new Intl.DateTimeFormat(locale === "zh-CN" ? "zh-CN" : "en-GB", {
      year: "numeric",
      month: "long",
      day: "numeric",
      timeZone: "UTC",
    }).format(dt);
  } catch {
    return isoDate;
  }
}

function findingStableKey(f: RuleFindingDTO): string {
  const det = f.detail_json || {};
  const targets = Array.isArray(det.correction_targets)
    ? (det.correction_targets as CorrectionTargetDTO[])
    : [];
  const primaryTarget = targets[0];
  const docTypesKey = (f.source_doc_types || []).join(",");
  const docIds = Array.from(
    new Set(
      [
        ...(f.anchors_json || []).map((a) => a.document_id || a.doc_type || ""),
        ...targets.map((ct) => ct.document_id || ct.doc_type || ""),
        typeof det.document_id === "string" ? det.document_id : "",
        typeof det.doc_type === "string" ? det.doc_type : "",
      ].filter(Boolean)
    )
  ).join(",");
  const lineNo = det.line_no ?? primaryTarget?.line_no ?? "";
  const rowIndex = det.row_index ?? primaryTarget?.row_index ?? "";
  const fieldKey =
    (typeof det.field_path === "string" && det.field_path) ||
    (typeof primaryTarget?.field_path === "string" && primaryTarget.field_path) ||
    (typeof det.field === "string" && det.field) ||
    (typeof primaryTarget?.field === "string" && primaryTarget.field) ||
    "";
  const ancKey = (f.anchors_json || [])
    .map((anc) => {
      const docRef = anc.document_id || anc.doc_type || "";
      return anc.kind === "excel_cell"
        ? `${docRef}@${anc.sheet}:${anc.row}:${anc.col}`
        : `${docRef}@p${anc.page}:${anc.x0.toFixed(4)}:${anc.y0.toFixed(4)}:${anc.x1.toFixed(4)}:${anc.y1.toFixed(4)}`;
    })
    .join("|");
  return `${f.rule_id}::${f.title_key}::docs=${docIds || docTypesKey}::types=${docTypesKey}::line=${String(lineNo)}::row=${String(rowIndex)}::field=${fieldKey}::anc=${ancKey}`;
}

function sanitizeSummaryText(raw: string): string {
  // Never display raw Python list/dict reprs (e.g. "[{'op': 'replace', ...}]") to users
  const idx = raw.indexOf("[{'op'");
  if (idx >= 0) {
    const cleaned = raw.slice(0, idx).replace(/[:\s]+$/, "");
    return cleaned || raw;
  }
  const idx2 = raw.indexOf('[{"op"');
  if (idx2 >= 0) {
    const cleaned = raw.slice(0, idx2).replace(/[:\s]+$/, "");
    return cleaned || raw;
  }
  return raw;
}

function getFindingSummary(f: RuleFindingDTO, locale: Locale): string {
  const det = f.detail_json || {};
  const zh =
    (typeof f.summary_zh === "string" && f.summary_zh) ||
    (typeof det.summary_zh === "string" && det.summary_zh) ||
    "";
  const en =
    (typeof f.summary_en === "string" && f.summary_en) ||
    (typeof det.summary_en === "string" && det.summary_en) ||
    "";
  const fallback = typeof det.summary === "string" ? det.summary : "";
  const chosen = locale === "zh-CN" ? zh || en || fallback : en || fallback || zh;
  return sanitizeSummaryText(chosen);
}

function isExcelDoc(doc: UploadedDocumentDTO | undefined): boolean {
  if (!doc) return false;
  const low = doc.original_filename.toLowerCase();
  return low.endsWith(".xlsx") || low.endsWith(".xls");
}

function isImageDoc(doc: UploadedDocumentDTO | undefined): boolean {
  if (!doc) return false;
  const low = doc.original_filename.toLowerCase();
  return (
    low.endsWith(".jpg") ||
    low.endsWith(".jpeg") ||
    low.endsWith(".png") ||
    low.endsWith(".webp")
  );
}

function getDocDisplayName(docType: string, locale: Locale): string {
  if (locale === "zh-CN") {
    switch (docType) {
      case "CI":
        return "商业发票 (CI)";
      case "PL":
        return "装箱单 (PL)";
      case "BL":
        return "提单草稿 (B/L)";
      case "LC":
        return "信用证 (L/C)";
      case "PO":
        return "采购订单 (PO)";
      default:
        return docType;
    }
  }
  switch (docType) {
    case "CI":
      return "Invoice (CI)";
    case "PL":
      return "Packing List (PL)";
    case "BL":
      return "Draft B/L";
    case "LC":
      return "L/C";
    case "PO":
      return "Purchase Order (PO)";
    default:
      return docType;
  }
}

export function AuditWorkbench({ initialAudit, onAuditUpdated }: AuditWorkbenchProps) {
  const { user, refreshQuota } = useAuth();
  const { locale, t } = useI18n();
  const [audit, setAudit] = useState<AuditDetailDTO>(initialAudit);
  const [filterTab, setFilterTab] = useState<"ALERTS" | "ALL" | "PASS" | "SKIPPED">("ALERTS");
  const [activeFindingId, setActiveFindingId] = useState<string | null>(null);
  const [checkedIds, setCheckedIds] = useState<Record<string, boolean>>({});
  const [expandedGroups, setExpandedGroups] = useState<Record<string, boolean>>({});

  // Mobile responsive pane switcher (<768px)
  const [mobilePane, setMobilePane] = useState<"findings" | "document">("findings");

  // Guided 4-step demo walkthrough state
  const [demoGuideDismissed, setDemoGuideDismissed] = useState(false);
  const [demoStep, setDemoStep] = useState<number>(1);

  // Wiped receipt UI toggles
  const [fingerprintsExpanded, setFingerprintsExpanded] = useState(false);
  const [wipedSummaryExpanded, setWipedSummaryExpanded] = useState(false);

  // Keyboard shortcut guide popover
  const [shortcutsOpen, setShortcutsOpen] = useState(false);

  // Ambiguous date resolution state
  const [dateChoices, setDateChoices] = useState<Record<string, string>>({});
  const [dateResolvingKey, setDateResolvingKey] = useState<string | null>(null);
  const [dateResolveErr, setDateResolveErr] = useState<string | null>(null);

  // Restore persisted check-off state across reloads (keyed by finding ID & stable key)
  useEffect(() => {
    if (audit.status === "WIPED") {
      setCheckedIds({});
      return;
    }
    try {
      const raw = window.localStorage.getItem(`tdg_checked_${audit.id}`);
      if (raw) {
        const parsed = JSON.parse(raw) as Record<string, boolean>;
        if (parsed && typeof parsed === "object") setCheckedIds(parsed);
      } else {
        setCheckedIds({});
      }
    } catch {
      // ignore storage errors
    }
  }, [audit.id, audit.status]);

  // Listen for cross-tab wipe broadcast to clear drafts immediately (P0-09)
  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (e.key === WIPE_EVENT_STORAGE_KEY && e.newValue) {
        try {
          const ev = JSON.parse(e.newValue) as { auditId?: string };
          if (ev.auditId === audit.id) {
            setCheckedIds({});
            setHasUnsavedDraft(false);
            setEditingFindingId(null);
          }
        } catch {
          // ignore
        }
      }
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, [audit.id]);

  const isFindingReviewed = useCallback(
    (f: RuleFindingDTO): boolean => {
      if (f.status !== "OPEN") return true;
      return Boolean(checkedIds[f.id] || checkedIds[findingStableKey(f)]);
    },
    [checkedIds]
  );

  const toggleChecked = useCallback(
    (f: RuleFindingDTO) => {
      if (audit.status === "WIPED") return;
      if (f.status !== "OPEN") return; // Resolved/confirmed/waived items are durably reviewed
      const stable = findingStableKey(f);
      setCheckedIds((prev) => {
        const cur = Boolean(prev[f.id] || prev[stable]);
        const nextVal = !cur;
        const next = { ...prev, [f.id]: nextVal, [stable]: nextVal };
        try {
          window.localStorage.setItem(`tdg_checked_${audit.id}`, JSON.stringify(next));
        } catch {
          // ignore
        }
        return next;
      });
    },
    [audit.id, audit.status]
  );

  // Right pane document & anchor focus
  const [activeDocId, setActiveDocId] = useState<string>(initialAudit.documents[0]?.id || "");
  const [activePdfPage, setActivePdfPage] = useState<number>(1);
  const [activeExcelCell, setActiveExcelCell] = useState<ExcelCellRef | null>(null);

  // Inline dual-track resolver state (complete draft fields)
  const [editingFindingId, setEditingFindingId] = useState<string | null>(null);
  const [resolveTrack, setResolveTrack] = useState<"" | "PARSER_FIX" | "DOCUMENT_DEFECT" | "WAIVE">("");
  const [resolveTargetDocId, setResolveTargetDocId] = useState<string>("");
  const [resolveFieldPath, setResolveFieldPath] = useState<string>("");
  const [resolveValue, setResolveValue] = useState<string>("");
  const [resolveNote, setResolveNote] = useState<string>("");
  const [resolveApplyDraft, setResolveApplyDraft] = useState<boolean>(false);
  const [resolveWaiveReason, setResolveWaiveReason] = useState<string>("");
  const [resolveError, setResolveError] = useState<string | null>(null);
  const [revisionConflict, setRevisionConflict] = useState(false);
  const [resolving, setResolving] = useState(false);
  const [hasUnsavedDraft, setHasUnsavedDraft] = useState(false);

  // Modals
  const [amendOpen, setAmendOpen] = useState(false);
  const [amendLang, setAmendLang] = useState<"en" | "zh" | "bilingual">("bilingual");
  const [amendLoadedLang, setAmendLoadedLang] = useState<"en" | "zh" | "bilingual" | null>(null);
  const [amendLoadedRevision, setAmendLoadedRevision] = useState<number | null>(null);
  const [amendData, setAmendData] = useState<AmendmentNoticeDTO | null>(null);
  const [amendLoading, setAmendLoading] = useState(false);
  const amendReqIdRef = useRef(0);
  const amendAbortRef = useRef<AbortController | null>(null);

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
  const [calibrateRuleId, setCalibrateRuleId] = useState<string>("R09");
  const [calibrateDocId, setCalibrateDocId] = useState<string>("");
  const [calibrateBusy, setCalibrateBusy] = useState(false);
  const [calCol1Target, setCalCol1Target] = useState<"gross_weight" | "net_weight">("net_weight");
  const [calCol2Target, setCalCol2Target] = useState<"gross_weight" | "net_weight">("gross_weight");
  const [calErr, setCalErr] = useState<string | null>(null);

  const [promoteBusy, setPromoteBusy] = useState(false);
  const [toast, setToast] = useState<{ msg: string; kind: "success" | "error" } | null>(null);

  const amendTriggerRef = useRef<HTMLButtonElement>(null);
  const exportTriggerRef = useRef<HTMLButtonElement>(null);
  const wipeTriggerRef = useRef<HTMLButtonElement>(null);
  const calibrateTriggerRef = useRef<HTMLButtonElement>(null);
  const activeModalRef = useRef<HTMLDivElement>(null);
  const findingsListRef = useRef<HTMLDivElement>(null);

  const showToast = useCallback((msg: string, kind: "success" | "error" = "success") => {
    setToast({ msg, kind });
    window.setTimeout(() => {
      setToast((cur) => (cur?.msg === msg ? null : cur));
    }, 2800);
  }, []);

  useEffect(() => {
    setAudit(initialAudit);
  }, [initialAudit]);

  const anyModalOpen = amendOpen || exportOpen || wipeOpen || calibrateOpen;

  // Alerts tab displays P0, P1, and INFO — badge count strictly matches visible items! (P1-06)
  const alertTabFindings = useMemo(
    () =>
      audit.findings.filter(
        (f) => f.severity === "P0" || f.severity === "P1" || f.severity === "INFO"
      ),
    [audit.findings]
  );

  // Actionable findings for review progress (P0 + P1)
  const actionableFindings = useMemo(
    () => audit.findings.filter((f) => f.severity === "P0" || f.severity === "P1"),
    [audit.findings]
  );

  const visibleFindings = useMemo(() => {
    if (filterTab === "ALERTS") return alertTabFindings;
    if (filterTab === "PASS") return audit.findings.filter((f) => f.severity === "PASS");
    if (filterTab === "SKIPPED") return audit.findings.filter((f) => f.severity === "SKIPPED");
    return audit.findings;
  }, [audit.findings, alertTabFindings, filterTab]);

  // Collapsed groups strictly scoped to currently visible alerts
  const collapsedGroups = useMemo(() => {
    if (filterTab === "PASS" || filterTab === "SKIPPED") return [];
    return (audit.groups || []).filter((g) => g.collapsed && !expandedGroups[g.rule_id]);
  }, [audit.groups, expandedGroups, filterTab]);

  const collapsedRuleSet = useMemo(
    () => new Set(collapsedGroups.map((g) => g.rule_id)),
    [collapsedGroups]
  );

  // Navigable (actually rendered, non-collapsed) findings for J/K & active selection sync
  const renderedFindings = useMemo(
    () =>
      visibleFindings.filter(
        (f) => !(collapsedRuleSet.has(f.rule_id) && (f.severity === "P0" || f.severity === "P1"))
      ),
    [visibleFindings, collapsedRuleSet]
  );

  // Explicit anchor document resolver: document_id first, then doc_type, then extension fallback
  const resolveAnchorDocument = useCallback(
    (anchor: SourceAnchor, fallbackDocTypes: string[]): UploadedDocumentDTO | undefined => {
      if (anchor.document_id) {
        const exact = audit.documents.find((d) => d.id === anchor.document_id);
        if (exact) return exact;
      }
      const preferredTypes = anchor.doc_type ? [anchor.doc_type, ...fallbackDocTypes] : fallbackDocTypes;
      if (anchor.kind === "pdf_rect") {
        return (
          audit.documents.find(
            (d) =>
              !isExcelDoc(d) && (preferredTypes.length === 0 || preferredTypes.includes(d.doc_type))
          ) || audit.documents.find((d) => !isExcelDoc(d))
        );
      }
      return (
        audit.documents.find(
          (d) => isExcelDoc(d) && (preferredTypes.length === 0 || preferredTypes.includes(d.doc_type))
        ) || audit.documents.find((d) => isExcelDoc(d))
      );
    },
    [audit.documents]
  );

  const focusAnchorOnRight = useCallback(
    (anchor: SourceAnchor | undefined, preferredDocTypes: string[]) => {
      if (!anchor) return;
      const targetDoc = resolveAnchorDocument(anchor, preferredDocTypes);
      if (!targetDoc) return;
      setActiveDocId(targetDoc.id);
      if (anchor.kind === "pdf_rect") {
        setActivePdfPage(anchor.page);
        setActiveExcelCell(null);
      } else {
        setActiveExcelCell(anchor);
      }
    },
    [resolveAnchorDocument]
  );

  const selectFinding = useCallback(
    (f: RuleFindingDTO) => {
      setActiveFindingId(f.id);
      if (f.anchors_json && f.anchors_json.length > 0) {
        const firstAnc = f.anchors_json[0];
        const firstType =
          firstAnc.doc_type ||
          (f.source_doc_types.length > 0 ? [f.source_doc_types[0]] : f.source_doc_types);
        focusAnchorOnRight(firstAnc, Array.isArray(firstType) ? firstType : [firstType]);
      } else if (f.source_doc_types.length > 0) {
        const match = audit.documents.find((d) => d.doc_type === f.source_doc_types[0]);
        if (match) setActiveDocId(match.id);
      }
    },
    [audit.documents, focusAnchorOnRight]
  );

  // Sync activeFindingId whenever filter changes so hidden findings never remain selected (P1-06)
  useEffect(() => {
    if (renderedFindings.length === 0) {
      setActiveFindingId(null);
      return;
    }
    if (!activeFindingId || !renderedFindings.some((f) => f.id === activeFindingId)) {
      selectFinding(renderedFindings[0]);
    }
  }, [activeFindingId, renderedFindings, selectFinding]);

  // ONE consolidated Focus Trap + Esc close handler restoring trigger focus (P1-07 / A-A11Y-05)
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
          exportTriggerRef.current?.focus();
        } else if (calibrateOpen && !calibrateBusy) {
          e.preventDefault();
          setCalibrateOpen(false);
          calibrateTriggerRef.current?.focus();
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

  // Automatically purge stale local drafts & checked checkboxes whenever a WIPED audit is observed (on load OR update) (P0-09)
  useEffect(() => {
    if (audit.status === "WIPED") {
      clearAuditLocalState(user?.workspace.id, audit.id);
      setCheckedIds({});
      setHasUnsavedDraft(false);
      setEditingFindingId(null);
    }
  }, [audit.id, audit.status, user?.workspace.id]);

  // Restore saved localStorage draft ONLY after verifying user, workspace, audit status & revision (P1-08)
  useEffect(() => {
    if (!user || audit.is_demo || audit.status === "WIPED") {
      setHasUnsavedDraft(false);
      return;
    }
    const saved = loadDraft<PersistedResolveDraft>(user.workspace.id, `resolve_${audit.id}`);
    if (
      saved &&
      saved.revision === audit.revision &&
      audit.findings.some((f) => f.id === saved.findingId)
    ) {
      setEditingFindingId(saved.findingId);
      setResolveTrack(saved.track);
      setResolveTargetDocId(saved.targetDocId || "");
      setResolveFieldPath(saved.fieldPath || "");
      setResolveValue(
        saved.track === "DOCUMENT_DEFECT"
          ? saved.suggestedValue || ""
          : saved.track === "PARSER_FIX"
            ? saved.correctedValue || ""
            : ""
      );
      setResolveNote(saved.amendmentNote || "");
      setResolveApplyDraft(Boolean(saved.applyToDraft));
      setResolveWaiveReason(saved.waiverReason || "");
      setHasUnsavedDraft(true);
    } else if (saved && saved.revision !== audit.revision) {
      removeDraft(user.workspace.id, `resolve_${audit.id}`);
      setHasUnsavedDraft(false);
    }
  }, [user, audit.id, audit.is_demo, audit.status, audit.revision, audit.findings]);

  const persistDraft = useCallback(
    (patch: Partial<PersistedResolveDraft> & { findingId: string }) => {
      if (!user || audit.is_demo || audit.status === "WIPED") return;
      const track = patch.track ?? resolveTrack;
      const val =
        track === "DOCUMENT_DEFECT"
          ? (patch.suggestedValue ?? resolveValue)
          : track === "PARSER_FIX"
            ? (patch.correctedValue ?? resolveValue)
            : resolveValue;
      const draft: PersistedResolveDraft = {
        findingId: patch.findingId,
        track,
        targetDocId: patch.targetDocId ?? resolveTargetDocId,
        fieldPath: patch.fieldPath ?? resolveFieldPath,
        correctedValue: track === "PARSER_FIX" ? val : "",
        suggestedValue: track === "DOCUMENT_DEFECT" ? val : "",
        amendmentNote: patch.amendmentNote ?? resolveNote,
        applyToDraft: patch.applyToDraft ?? resolveApplyDraft,
        waiverReason: patch.waiverReason ?? resolveWaiveReason,
        revision: audit.revision,
      };
      saveDraft(user.workspace.id, `resolve_${audit.id}`, draft);
      setHasUnsavedDraft(true);
    },
    [
      user,
      audit.id,
      audit.is_demo,
      audit.status,
      audit.revision,
      resolveTrack,
      resolveTargetDocId,
      resolveFieldPath,
      resolveValue,
      resolveNote,
      resolveApplyDraft,
      resolveWaiveReason,
    ]
  );

  const clearCurrentDraft = useCallback(() => {
    if (user && !audit.is_demo) {
      removeDraft(user.workspace.id, `resolve_${audit.id}`);
    }
    setHasUnsavedDraft(false);
  }, [user, audit.id, audit.is_demo]);

  const getCorrectionTargets = useCallback((f: RuleFindingDTO): CorrectionTargetDTO[] => {
    const raw = f.detail_json?.correction_targets;
    return Array.isArray(raw) ? (raw as CorrectionTargetDTO[]) : [];
  }, []);

  const openResolver = useCallback(
    (f: RuleFindingDTO) => {
      if (audit.is_demo || audit.status === "WIPED") return;
      setEditingFindingId(f.id);
      setResolveTrack("");
      setResolveError(null);
      setRevisionConflict(false);
      const targets = getCorrectionTargets(f);
      if (targets.length > 0) {
        const first = targets[0];
        const doc =
          (first.document_id && audit.documents.find((d) => d.id === first.document_id)) ||
          audit.documents.find((d) => d.doc_type === first.doc_type) ||
          audit.documents[0];
        setResolveTargetDocId(doc?.id || first.document_id || "");
        setResolveFieldPath(first.field_path || "");
      } else {
        const matchedDoc =
          audit.documents.find((d) => f.source_doc_types.includes(d.doc_type)) || audit.documents[0];
        setResolveTargetDocId(matchedDoc?.id || "");
        setResolveFieldPath("");
      }
      setResolveValue("");
      setResolveNote("");
      setResolveApplyDraft(false);
      setResolveWaiveReason("");
    },
    [audit.is_demo, audit.status, audit.documents, getCorrectionTargets]
  );

  // Keyboard flow: safe focus-scoped Space/Enter (ONLY inside findings list, NEVER on <body>!),
  // and J/K/1-4 never hijack focused buttons/links/inputs or header/nav/modal controls (P1-07)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (anyModalOpen || audit.status === "WIPED") return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const el = document.activeElement as HTMLElement | null;
      const tag = el?.tagName?.toUpperCase() || "";
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || el?.isContentEditable) {
        return;
      }

      const role = el?.getAttribute?.("role") || "";
      const isInteractiveControl =
        tag === "BUTTON" ||
        tag === "A" ||
        tag === "SUMMARY" ||
        role === "button" ||
        role === "checkbox" ||
        role === "tab" ||
        role === "link" ||
        role === "menuitem" ||
        role === "option" ||
        role === "radio" ||
        role === "switch";

      const isInHeaderNavOrModal = Boolean(
        el && el.closest?.("header, nav, [role='dialog'], [role='alertdialog']")
      );

      // Never let J/K/Arrow/Space/Enter/1-4 hijack buttons, links, or header/nav/modal focus
      if (isInteractiveControl || isInHeaderNavOrModal) {
        return;
      }

      const isInFindingsList = Boolean(
        el &&
          (el.hasAttribute("data-finding-card") ||
            Boolean(el.closest?.("[data-finding-card]")) ||
            findingsListRef.current?.contains(el))
      );

      if (e.key === "j" || e.key === "J" || (e.key === "ArrowDown" && isInFindingsList)) {
        if (renderedFindings.length === 0) return;
        e.preventDefault();
        const curIdx = renderedFindings.findIndex((f) => f.id === activeFindingId);
        const nextIdx = Math.min(renderedFindings.length - 1, curIdx < 0 ? 0 : curIdx + 1);
        const target = renderedFindings[nextIdx];
        selectFinding(target);
        const cardEl = document.getElementById(`finding-card-${target.id}`);
        cardEl?.scrollIntoView?.({ block: "nearest" });
        cardEl?.focus?.();
      } else if (e.key === "k" || e.key === "K" || (e.key === "ArrowUp" && isInFindingsList)) {
        if (renderedFindings.length === 0) return;
        e.preventDefault();
        const curIdx = renderedFindings.findIndex((f) => f.id === activeFindingId);
        const prevIdx = Math.max(0, curIdx <= 0 ? 0 : curIdx - 1);
        const target = renderedFindings[prevIdx];
        selectFinding(target);
        const cardEl = document.getElementById(`finding-card-${target.id}`);
        cardEl?.scrollIntoView?.({ block: "nearest" });
        cardEl?.focus?.();
      } else if (e.key === " " && activeFindingId) {
        // Strictly allow Space to toggle review ONLY when focus is inside the findings list / finding card!
        if (!isInFindingsList) return;
        const activeF = renderedFindings.find((f) => f.id === activeFindingId);
        if (activeF && (activeF.severity === "P0" || activeF.severity === "P1")) {
          e.preventDefault();
          toggleChecked(activeF);
        }
      } else if (e.key === "Enter" && activeFindingId) {
        if (!isInFindingsList) return;
        const activeF = renderedFindings.find((f) => f.id === activeFindingId);
        if (
          activeF &&
          (activeF.severity === "P0" || activeF.severity === "P1") &&
          !audit.is_demo &&
          editingFindingId !== activeF.id
        ) {
          e.preventDefault();
          openResolver(activeF);
        }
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
  }, [
    anyModalOpen,
    audit.status,
    audit.is_demo,
    audit.documents,
    renderedFindings,
    activeFindingId,
    editingFindingId,
    selectFinding,
    toggleChecked,
    openResolver,
  ]);

  const editingFinding = useMemo(
    () => audit.findings.find((f) => f.id === editingFindingId) || null,
    [audit.findings, editingFindingId]
  );

  const editingTargets = useMemo(
    () => (editingFinding ? getCorrectionTargets(editingFinding) : []),
    [editingFinding, getCorrectionTargets]
  );

  const selectedCorrectionTarget = useMemo(() => {
    if (editingTargets.length === 0) return null;
    return (
      editingTargets.find(
        (ct) =>
          ct.field_path === resolveFieldPath &&
          (!resolveTargetDocId || !ct.document_id || ct.document_id === resolveTargetDocId)
      ) || editingTargets[0]
    );
  }, [editingTargets, resolveFieldPath, resolveTargetDocId]);

  const selectedTargetDoc: UploadedDocumentDTO | undefined = useMemo(() => {
    if (resolveTargetDocId) {
      const byId = audit.documents.find((d) => d.id === resolveTargetDocId);
      if (byId) return byId;
    }
    if (selectedCorrectionTarget) {
      return audit.documents.find((d) => d.doc_type === selectedCorrectionTarget.doc_type);
    }
    return undefined;
  }, [audit.documents, resolveTargetDocId, selectedCorrectionTarget]);

  const targetIsExternal = Boolean(
    selectedTargetDoc?.is_external_readonly ||
      (selectedCorrectionTarget && selectedCorrectionTarget.editable === false)
  );

  const reloadLatestAudit = async () => {
    try {
      const latest = await apiFetch<AuditDetailDTO>(`/api/v1/audits/${audit.id}`);
      setAudit(latest);
      onAuditUpdated?.(latest);
      setRevisionConflict(false);
      setResolveError(null);
      setEditingFindingId(null);
      clearCurrentDraft();
      showToast(t("Reloaded latest shipment revision", "已重新加载最新审单版本"));
    } catch {
      showToast(t("Failed to reload latest revision", "重新加载失败，请稍后重试"), "error");
    }
  };

  const submitResolve = async (f: RuleFindingDTO) => {
    setResolveError(null);
    setRevisionConflict(false);
    if (!resolveTrack) {
      setResolveError(
        t(
          "Please choose whether to correct a reading or flag an original error",
          "请先选择处理方式（系统识别有误或原件内容有误）"
        )
      );
      return;
    }
    if (resolveTrack === "PARSER_FIX") {
      if (targetIsExternal) {
        setResolveError(
          t(
            "External documents (Draft B/L, L/C, PO) are strictly read-only",
            "外部单据（提单、信用证、订单）仅可核对，无法通过识别修正改为通过"
          )
        );
        return;
      }
      if (!resolveValue.trim()) {
        setResolveError(t("Please enter the source value shown on the document", "请输入原件上显示的真实值"));
        return;
      }
      const numVal = Number(resolveValue.replace(/,/g, ""));
      if (!Number.isNaN(numVal) && numVal < 0) {
        setResolveError(t("Value cannot be negative", "修正值不可为负数"));
        return;
      }
    }
    if (resolveTrack === "DOCUMENT_DEFECT" && !resolveValue.trim()) {
      setResolveError(t("Please enter the requested correct value", "请输入建议更正后的正确值"));
      return;
    }
    if (resolveTrack === "WAIVE" && resolveWaiveReason.trim().length < 2) {
      setResolveError(t("Please enter a short reason (at least 2 characters)", "请输入豁免说明（至少 2 个字符）"));
      return;
    }

    setResolving(true);
    try {
      const targetDocType = selectedCorrectionTarget?.doc_type || selectedTargetDoc?.doc_type;
      const fieldPath = selectedCorrectionTarget?.field_path || resolveFieldPath || undefined;
      const patchPayload =
        resolveTrack === "PARSER_FIX"
          ? {
              action: "PARSER_FIX",
              target_doc_id: resolveTargetDocId || undefined,
              target_doc_type: targetDocType,
              field_path: fieldPath,
              corrected_value: resolveValue.trim(),
              expected_revision: audit.revision,
            }
          : resolveTrack === "DOCUMENT_DEFECT"
            ? {
                action: "DOCUMENT_DEFECT",
                target_doc_id: resolveTargetDocId || undefined,
                target_doc_type: targetDocType,
                field_path: fieldPath,
                suggested_value: resolveValue.trim(),
                amendment_note: resolveNote.trim() || undefined,
                apply_to_draft_pdf: !targetIsExternal && resolveApplyDraft,
                expected_revision: audit.revision,
              }
            : {
                action: "WAIVE",
                waiver_reason: resolveWaiveReason.trim(),
                expected_revision: audit.revision,
              };

      let next: AuditDetailDTO;
      try {
        next = await apiFetch<AuditDetailDTO>(`/api/v1/audits/${audit.id}/findings/${f.id}`, {
          method: "PATCH",
          body: JSON.stringify(patchPayload),
        });
      } catch (patchErr) {
        // Fallback for legacy endpoint if PATCH route returns 404/405
        if (patchErr instanceof ApiError && (patchErr.status === 404 || patchErr.status === 405)) {
          const legacyPayload =
            resolveTrack === "PARSER_FIX"
              ? {
                  mode: "PARSER_FIX",
                  target_doc_id: resolveTargetDocId || undefined,
                  field_path: fieldPath,
                  corrected_value: resolveValue.trim(),
                  revision: audit.revision,
                }
              : resolveTrack === "DOCUMENT_DEFECT"
                ? {
                    mode: "DOCUMENT_DEFECT",
                    target_doc_id: resolveTargetDocId || undefined,
                    field_path: fieldPath,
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
          next = await apiFetch<AuditDetailDTO>(`/api/v1/audits/${audit.id}/findings/${f.id}/resolve`, {
            method: "POST",
            body: JSON.stringify(legacyPayload),
          });
        } else {
          throw patchErr;
        }
      }

      if (next.revision >= audit.revision) {
        setAudit(next);
        onAuditUpdated?.(next);
      }
      clearCurrentDraft();
      setEditingFindingId(null);
      showToast(
        resolveTrack === "PARSER_FIX"
          ? t("Reading corrected · Checks re-ran free", "已修正识别结果并免费重新核对")
          : resolveTrack === "DOCUMENT_DEFECT"
            ? t("Added to correction request", "已确认原件有误并加入勘误清单")
            : t("Warning waived with review note", "已记录核对说明并豁免该提醒")
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        const det = (typeof err.detail === "object" && err.detail !== null ? err.detail : {}) as Record<
          string,
          string
        >;
        if (det.code === "REVISION_CONFLICT" || det.code === "STALE_REVISION") {
          setRevisionConflict(true);
          setResolveError(
            t(
              "Another update occurred on this shipment. Reload the latest version before applying changes.",
              "本票单据已被更新为新版本，请先重新加载最新内容后再提交。"
            )
          );
          return;
        }
      }
      setResolveError(err instanceof ApiError ? err.message : t("Save failed", "提交失败"));
    } finally {
      setResolving(false);
    }
  };

  const handleResolveAmbiguousDate = async (item: AmbiguousDateDTO) => {
    const key = `${item.doc_type}:${item.field}`;
    const chosen = dateChoices[key];
    if (!chosen) return;
    setDateResolvingKey(key);
    setDateResolveErr(null);
    try {
      const next = await apiFetch<AuditDetailDTO>(`/api/v1/audits/${audit.id}/resolve-date`, {
        method: "POST",
        body: JSON.stringify({
          doc_type: item.doc_type,
          field: item.field,
          resolved_iso_date: chosen,
          expected_revision: audit.revision,
        }),
      });
      setAudit(next);
      onAuditUpdated?.(next);
      showToast(t("Date confirmed · Checks re-ran free", "日期已确认并免费重新核对"));
    } catch (err) {
      setDateResolveErr(
        err instanceof ApiError ? err.message : t("Could not confirm date", "确认日期失败，请重试")
      );
    } finally {
      setDateResolvingKey(null);
    }
  };

  const loadAmendment = useCallback(
    async (lang: "en" | "zh" | "bilingual") => {
      const reqId = ++amendReqIdRef.current;
      amendAbortRef.current?.abort();
      amendAbortRef.current = null;
      const targetRevision = audit.revision;
      setAmendLang(lang);
      if (audit.is_demo && audit.amendments) {
        setAmendLoading(false);
        setAmendData(audit.amendments[lang]);
        setAmendLoadedLang(lang);
        setAmendLoadedRevision(targetRevision);
        return;
      }
      setAmendLoading(true);
      setAmendLoadedLang(null);
      setAmendLoadedRevision(null);
      const controller = new AbortController();
      amendAbortRef.current = controller;
      try {
        const res = await apiFetch<AmendmentNoticeDTO>(
          `/api/v1/audits/${audit.id}/amendment?lang=${lang}`,
          { signal: controller.signal }
        );
        if (reqId !== amendReqIdRef.current || controller.signal.aborted) return;
        setAmendData(res);
        setAmendLoadedLang(lang);
        setAmendLoadedRevision(targetRevision);
      } catch (err) {
        if (reqId !== amendReqIdRef.current || controller.signal.aborted) return;
        if (err instanceof DOMException && err.name === "AbortError") return;
        setAmendData(null);
        setAmendLoadedLang(null);
        setAmendLoadedRevision(null);
      } finally {
        if (reqId === amendReqIdRef.current) {
          setAmendLoading(false);
        }
      }
    },
    [audit.id, audit.is_demo, audit.amendments, audit.revision]
  );

  useEffect(() => {
    if (!amendOpen) {
      amendAbortRef.current?.abort();
      amendAbortRef.current = null;
    }
  }, [amendOpen]);

  useEffect(() => {
    return () => {
      amendAbortRef.current?.abort();
      amendAbortRef.current = null;
    };
  }, []);

  const amendReadyToCopy = Boolean(
    !amendLoading &&
      amendData?.text &&
      amendLoadedLang === amendLang &&
      amendLoadedRevision === audit.revision
  );

  const openAmendmentModal = useCallback(() => {
    setAmendOpen(true);
    void loadAmendment(amendLang);
  }, [amendLang, loadAmendment]);

  const copyTextSafely = async (text: string, okMsg: string) => {
    try {
      if (!navigator.clipboard?.writeText) {
        throw new Error("Clipboard unavailable");
      }
      await navigator.clipboard.writeText(text);
      showToast(okMsg, "success");
    } catch {
      showToast(
        t("Clipboard copy failed — please select and copy manually", "复制失败，请手动选中文本复制"),
        "error"
      );
    }
  };

  const handleCopyAmendment = async () => {
    if (!amendReadyToCopy || !amendData?.text) return;
    await copyTextSafely(
      amendData.text,
      t("Correction request copied to clipboard", "勘误清单已复制，可直接发给货代或工厂")
    );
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
      exportTriggerRef.current?.focus();
      showToast(t("Reviewed draft PDF downloaded", "已生成并下载参考草稿 PDF"));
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
          `Saved ${res.promoted_parties} companies & ${res.promoted_hs_codes} HS codes`,
          `已保存 ${res.promoted_parties} 条常用企业抬头与 ${res.promoted_hs_codes} 条 HS 编码`
        )
      );
    } catch {
      showToast(t("Could not save company details", "保存常用资料失败"), "error");
    } finally {
      setPromoteBusy(false);
    }
  };

  const handleConfirmWipe = async () => {
    if (!wipeChecked || audit.is_demo) return;
    setWipeBusy(true);
    setWipeErr(null);
    // Strictly NON-OPTIMISTIC: wait for HTTP 200 before mutating UI state (C-UI-21 / P0-09)
    let receipt: WipeReceiptDTO;
    try {
      receipt = await apiFetch<WipeReceiptDTO>(`/api/v1/audits/${audit.id}/wipe`, {
        method: "POST",
        body: JSON.stringify({ confirmed_irreversible: true }),
      });
    } catch (err) {
      setWipeErr(
        err instanceof ApiError
          ? err.message
          : t("Deletion failed — original files remain unchanged", "删除失败，原件状态未变，请重试")
      );
      setWipeBusy(false);
      return;
    }

    // Deletion succeeded on server: immediately clear local draft & check-off state across tabs!
    clearAuditLocalState(user?.workspace.id, audit.id);
    setCheckedIds({});
    setHasUnsavedDraft(false);
    setEditingFindingId(null);

    try {
      const refreshed = await apiFetch<AuditDetailDTO>(`/api/v1/audits/${audit.id}`);
      setAudit(refreshed);
      onAuditUpdated?.(refreshed);
      setWipeOpen(false);
      showToast(
        t(
          "Original files deleted · 180-day receipt issued",
          "原件与敏感字段已删除 · 180 天删除存证已生成"
        )
      );
    } catch {
      // Never falsely claim "originals remain unchanged" after POST /wipe returned 200!
      const fallbackWiped: AuditDetailDTO = {
        ...audit,
        status: "WIPED",
        readonly: true,
        wiped_at: receipt?.wiped_at || new Date().toISOString(),
        wipe_receipt: receipt || audit.wipe_receipt,
      };
      setAudit(fallbackWiped);
      onAuditUpdated?.(fallbackWiped);
      setWipeOpen(false);
      showToast(
        t("Deletion completed · Refreshing receipt...", "原件已删除 · 正在同步完整存证回执...")
      );
    } finally {
      setWipeBusy(false);
    }
  };

  const handleCalibrateSubmit = async () => {
    if (calCol1Target === calCol2Target) {
      setCalErr(
        t(
          "Please map each source column to a distinct weight field.",
          "两个列不能重复指向同一个重量字段，请分别选择毛重与净重。"
        )
      );
      return;
    }
    // Unchanged mapping is a clean no-op (P0-06)
    if (calCol1Target === "gross_weight" && calCol2Target === "net_weight") {
      setCalibrateOpen(false);
      showToast(t("Column mapping unchanged — no recheck needed", "列映射未改动，无需重跑"));
      return;
    }
    const targetDoc =
      audit.documents.find((d) => d.id === calibrateDocId && !d.is_external_readonly) ||
      audit.documents.find((d) => d.doc_type === "PL" && !d.is_external_readonly) ||
      audit.documents.find((d) => !d.is_external_readonly);
    if (!targetDoc) return;

    setCalibrateBusy(true);
    setCalErr(null);
    try {
      const next = await apiFetch<AuditDetailDTO>(`/api/v1/audits/${audit.id}/calibrate-columns`, {
        method: "POST",
        body: JSON.stringify({
          document_id: targetDoc.id,
          column_map: {
            gross_weight: calCol1Target,
            net_weight: calCol2Target,
          },
          expected_revision: audit.revision,
        }),
      });
      setAudit(next);
      onAuditUpdated?.(next);
      setCalibrateOpen(false);
      calibrateTriggerRef.current?.focus();
      void refreshQuota();
      showToast(t("Columns updated · Checks re-ran free", "列映射已更新并免费重新核对"));
    } catch (err) {
      setCalErr(
        err instanceof ApiError ? err.message : t("Calibration failed", "列映射校准失败，请重试")
      );
    } finally {
      setCalibrateBusy(false);
    }
  };

  const handleDownloadReceiptJson = () => {
    if (!audit.wipe_receipt) return;
    const payload = {
      shipment_ref: audit.reference_no,
      audit_id: audit.id,
      receipt_id: audit.wipe_receipt.receipt_id,
      trigger_mode: audit.wipe_receipt.trigger_mode,
      deleted_at: audit.wipe_receipt.wiped_at,
      receipt_valid_until: audit.wipe_receipt.receipt_expires_at,
      document_hashes: audit.wipe_receipt.document_hashes,
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `deletion-receipt-${audit.reference_no || audit.id.slice(0, 8)}.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  // Demo guided 4-step helper
  const jumpDemoStep = (step: number) => {
    setDemoStep(step);
    if (step === 4) {
      openAmendmentModal();
      return;
    }
    const targetRule = step === 1 ? "R01" : step === 2 ? "R09" : "R14";
    setFilterTab("ALERTS");
    const found = audit.findings.find((f) => f.rule_id === targetRule && (f.severity === "P0" || f.severity === "P1"));
    if (found) {
      selectFinding(found);
      document.getElementById(`finding-card-${found.id}`)?.scrollIntoView?.({ block: "nearest" });
    }
  };

  const activeDoc = audit.documents.find((d) => d.id === activeDocId) || audit.documents[0];
  const activeIsExcel = isExcelDoc(activeDoc);
  const activeIsImage = isImageDoc(activeDoc);
  const editableCopyHref = user
    ? "/audits/new?sample=1"
    : "/login?from=demo&redirect=%2Faudits%2Fnew%3Fsample%3D1";

  // Explicit anchor ownership for PDF overlays (document_id first, never cross-doc bleed!)
  const pdfOverlays: PdfOverlayBox[] = useMemo(() => {
    if (!activeDoc || activeIsExcel) return [];
    const boxes: PdfOverlayBox[] = [];
    for (const f of audit.findings) {
      if (f.severity !== "P0" && f.severity !== "P1") continue;
      const anchors = f.anchors_json || [];
      anchors.forEach((anc, idx) => {
        if (anc.kind !== "pdf_rect") return;
        if (anc.document_id) {
          if (anc.document_id !== activeDoc.id) return;
        } else {
          if (f.source_doc_types.length > 0 && !f.source_doc_types.includes(activeDoc.doc_type)) return;
          if (f.source_doc_types.length === anchors.length && f.source_doc_types[idx] !== activeDoc.doc_type) {
            return;
          }
        }
        boxes.push({
          findingId: f.id,
          ruleId: f.rule_id,
          rect: anc as PdfNormRect,
          active: f.id === activeFindingId,
          label: getFindingSummary(f, locale),
        });
      });
    }
    return boxes;
  }, [activeDoc, activeIsExcel, audit.findings, activeFindingId, locale]);

  const activeFinding = useMemo(
    () => audit.findings.find((f) => f.id === activeFindingId) || null,
    [audit.findings, activeFindingId]
  );

  // Business context card above Excel grid (Screenshot 07)
  const excelEvidenceContext: ExcelEvidenceContext | null = useMemo(() => {
    if (!activeDoc || !activeIsExcel) return null;
    if (!activeFinding && !activeExcelCell) return null;

    const xlAnchors = (activeFinding?.anchors_json || []).filter(
      (a): a is ExcelCellRef =>
        a.kind === "excel_cell" && (!a.document_id || a.document_id === activeDoc.id)
    );
    const primaryCell = activeExcelCell || xlAnchors[0] || null;
    const relatedCells: Array<{ label: string; cell: ExcelCellRef }> = [];
    const seen = new Set<string>();

    for (const anc of xlAnchors) {
      const a1 = `${colNumToLetter(anc.col)}${anc.row}`;
      const k = `${anc.row}:${anc.col}`;
      if (!seen.has(k)) {
        seen.add(k);
        relatedCells.push({ label: t(`View ${a1}`, `定位 ${a1}`), cell: anc });
      }
    }

    // For R09 (Net > Gross Weight), also offer quick jump to the adjacent sibling column if only one anchor was provided
    if (activeFinding?.rule_id === "R09" && primaryCell && relatedCells.length === 1) {
      const siblingCol = primaryCell.col > 1 ? primaryCell.col - 1 : primaryCell.col + 1;
      const sibA1 = `${colNumToLetter(siblingCol)}${primaryCell.row}`;
      relatedCells.unshift({
        label: t(`View ${sibA1}`, `定位 ${sibA1}`),
        cell: { ...primaryCell, col: siblingCol },
      });
    }

    const sheetTitle = primaryCell?.sheet || activeDoc.sheet_selector || getDocDisplayName(activeDoc.doc_type, locale);
    const title = primaryCell
      ? `${sheetTitle} · ${t(`Row ${primaryCell.row}`, `第 ${primaryCell.row} 行`)}`
      : sheetTitle;

    const det = activeFinding?.detail_json || {};
    let comparisonSummary: string | undefined;
    if (det.nw !== undefined && det.gw !== undefined && det.nw !== null && det.gw !== null) {
      const nwStr = String(det.nw);
      const gwStr = String(det.gw);
      const nwUnit = typeof det.nw_unit === "string" && det.nw_unit ? det.nw_unit : "kg";
      const gwUnit = typeof det.gw_unit === "string" && det.gw_unit ? det.gw_unit : "kg";
      const nwNum = Number(nwStr.replace(/,/g, ""));
      const gwNum = Number(gwStr.replace(/,/g, ""));
      if (!Number.isNaN(nwNum) && !Number.isNaN(gwNum) && nwNum > gwNum) {
        comparisonSummary = t(
          `Net ${nwStr} ${nwUnit} > Gross ${gwStr} ${gwUnit}`,
          `净重 ${nwStr} ${nwUnit} > 毛重 ${gwStr} ${gwUnit}`
        );
      } else {
        comparisonSummary = t(
          `Net ${nwStr} ${nwUnit} · Gross ${gwStr} ${gwUnit}`,
          `净重 ${nwStr} ${nwUnit} · 毛重 ${gwStr} ${gwUnit}`
        );
      }
    }

    const descText =
      typeof det.description === "string" && det.description.trim() ? det.description.trim() : "";

    return {
      title,
      comparisonSummary,
      rowSummary: comparisonSummary
        ? descText || undefined
        : activeFinding
          ? getFindingSummary(activeFinding, locale)
          : undefined,
      relatedCells,
      onSelectCell: (cell) => setActiveExcelCell(cell),
    };
  }, [activeDoc, activeIsExcel, activeFinding, activeExcelCell, locale, t]);

  // Unified review progress & operational summary metrics (P1-06 / P2-05)
  const reviewedCount = actionableFindings.filter((f) => isFindingReviewed(f)).length;
  const openDefectCount = audit.findings.filter(
    (f) => (f.severity === "P0" || f.severity === "P1") && (f.status === "OPEN" || f.status === "CONFIRMED_DEFECT")
  ).length;
  const confirmedDefectCount = actionableFindings.filter((f) => f.status === "CONFIRMED_DEFECT").length;
  const readingCorrectedCount = audit.findings.filter((f) => f.status === "RESOLVED_PARSER").length;
  const waivedCount = actionableFindings.filter((f) => f.status === "WAIVED").length;
  const allActionableReviewed =
    actionableFindings.length > 0 && reviewedCount === actionableFindings.length;

  // Key numeric diffs for post-audit operational summary strip (P2-05)
  const keyNumericHighlights = useMemo(() => {
    const items: Array<{ label: string; value: string }> = [];
    const r01 = audit.findings.find((f) => (f.rule_id === "R01" || f.rule_id === "R02") && f.severity === "P0");
    if (r01) {
      const det = r01.detail_json || {};
      const diff = det.diff ?? det.difference;
      const cur = typeof det.currency === "string" ? det.currency : "$";
      if (diff !== undefined && diff !== null) {
        const prefix = cur === "USD" || cur === "$" ? "$" : `${cur} `;
        items.push({
          label: t("Invoice difference", "发票金额差异"),
          value: `${prefix}${String(diff).replace(/^[+-]/, "")}`,
        });
      }
    }
    const r14 = audit.findings.find((f) => f.rule_id === "R14" && f.severity === "P0");
    if (r14) {
      const det = r14.detail_json || {};
      const diff = det.diff ?? det.carton_diff;
      if (diff !== undefined && diff !== null) {
        items.push({
          label: t("Carton difference", "箱数差异"),
          value: `${String(diff).replace(/^[+-]/, "")} ${t("CTNS", "箱")}`,
        });
      }
    }
    const r09 = audit.findings.find((f) => (f.rule_id === "R09" || f.rule_id === "R15") && f.severity === "P0");
    if (r09) {
      const det = r09.detail_json || {};
      const diff = det.diff ?? det.weight_diff;
      if (diff !== undefined && diff !== null) {
        items.push({
          label: t("Weight inconsistency", "重量差异"),
          value: `${String(diff).replace(/^[+-]/, "")} kg`,
        });
      }
    }
    return items;
  }, [audit.findings, t]);

  const outcomeBadgeKind = resolveAuditBadgeKind({
    status: audit.status,
    p0_count: audit.summary.p0_count,
    p1_count: audit.summary.p1_count,
    audit_outcome: audit.summary.audit_outcome,
    coverage_status: audit.summary.coverage_status,
    overall_status: audit.summary.overall_status,
  });

  const streamBase = audit.is_demo ? "/api/v1/demo/documents" : `/api/v1/audits/${audit.id}/documents`;
  const isWiped = audit.status === "WIPED";

  // Separated amendment sections for clean email-like preview (P0-05)
  const confirmedAmendItems = useMemo(
    () => (amendData?.sections || []).filter((s) => s.status === "CONFIRMED_DEFECT"),
    [amendData]
  );
  const verifyAmendItems = useMemo(
    () => (amendData?.sections || []).filter((s) => s.status !== "CONFIRMED_DEFECT"),
    [amendData]
  );

  // Representative preview rows for column calibration modal (P0-06)
  const calibrationPreviewRows = useMemo(() => {
    const grp = (audit.groups || []).find((g) => g.rule_id === calibrateRuleId);
    return (grp?.children || []).slice(0, 3);
  }, [audit.groups, calibrateRuleId]);

  const internalDocs = useMemo(
    () => audit.documents.filter((d) => !d.is_external_readonly),
    [audit.documents]
  );

  return (
    <AppShell forceCollapsed isDemo={audit.is_demo}>
      <div className="flex h-[calc(100dvh-3.5rem)] min-h-0 flex-1 flex-col overflow-hidden">
        {/* Sticky Workbench Header */}
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--surface)] px-3 sm:px-4 py-2">
          <div className="flex flex-wrap items-center gap-2 min-w-0">
            <h1 className="text-base font-bold text-[var(--fg)] font-mono-num truncate">
              {audit.reference_no}
            </h1>
            <StatusBadge
              kind={outcomeBadgeKind}
              count={outcomeBadgeKind === "AUDITED_FAIL" ? audit.summary.p0_count : undefined}
            />
            {(audit.exported_at || audit.status === "EXPORTED") && !isWiped && (
              <span className="rounded bg-[var(--surface-warm)] px-2 py-0.5 text-[11px] font-medium text-[var(--fg-2)]">
                {t("Draft exported", "已导出草稿")}
              </span>
            )}
            <span className="text-xs text-[var(--muted)] font-mono-num">
              {audit.trade_mode} · Rev {audit.revision}
            </span>
            {!isWiped && (
              <span
                aria-live="polite"
                className="text-xs font-medium text-[var(--fg-2)]"
                data-testid="review-progress"
              >
                {t(
                  `Reviewed ${reviewedCount}/${actionableFindings.length}`,
                  `已核对 ${reviewedCount}/${actionableFindings.length}`
                )}
              </span>
            )}
            {hasUnsavedDraft && !isWiped && (
              <span
                data-testid="unsaved-draft-pill"
                className="rounded bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-[var(--warn)]"
              >
                {t("Saved locally · Changes not applied", "已暂存，尚未应用")}
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-1.5 sm:gap-2 shrink-0">
            {!isWiped && (
              <>
                <button
                  ref={amendTriggerRef}
                  type="button"
                  onClick={openAmendmentModal}
                  data-testid="open-amendment-btn"
                  className="tdg-btn tdg-btn-primary py-1.5 px-2.5 sm:px-3 text-xs"
                >
                  <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>
                    {t("Correction Request", "生成勘误清单")} ({openDefectCount})
                  </span>
                </button>
                <button
                  ref={exportTriggerRef}
                  type="button"
                  disabled={audit.is_demo}
                  onClick={() => {
                    setExportVerified(false);
                    setExportErr(null);
                    setExportOpen(true);
                  }}
                  data-testid="open-export-btn"
                  className="tdg-btn py-1.5 px-2.5 text-xs"
                >
                  <FileDown className="h-3.5 w-3.5" aria-hidden="true" />
                  <span className="hidden sm:inline">{t("Reviewed Draft PDF", "导出草稿 PDF")}</span>
                  <span className="sm:hidden">{t("Draft", "草稿")}</span>
                </button>

                <button
                  type="button"
                  disabled={audit.is_demo || promoteBusy}
                  onClick={() => void handlePromoteMasters()}
                  data-testid="promote-masters-btn"
                  className="tdg-btn py-1.5 px-2.5 text-xs"
                >
                  <BookMarked className="h-3.5 w-3.5" aria-hidden="true" />
                  <span className="hidden lg:inline">{t("Save company details", "保存常用资料")}</span>
                </button>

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
                  className="tdg-btn tdg-btn-danger-outline py-1.5 px-2.5 text-xs"
                >
                  <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                  <span className="hidden lg:inline">{t("Delete original files", "删除原件")}</span>
                </button>
              </>
            )}
          </div>
        </div>

        {/* Guided 4-Step Interactive Sample Walkthrough (Demo Mode, P1-04) */}
        {audit.is_demo && !demoGuideDismissed && (
          <div
            data-testid="demo-guided-bar"
            className="shrink-0 border-b border-[var(--border)] bg-[var(--surface-warm)] px-3 sm:px-4 py-2.5 space-y-2"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-semibold text-[var(--fg)]">
                <Sparkles className="h-4 w-4 text-[var(--accent)] shrink-0" aria-hidden="true" />
                <span>
                  {t(
                    "Explore a sample shipment · 3 critical discrepancies found — start with the $50 invoice difference",
                    "这是一票模拟出口单据 · 发现 3 处重要差异，先看看发票为什么多算了 50 美元"
                  )}
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Link
                  href={editableCopyHref}
                  data-testid="demo-open-editable-copy-btn"
                  className="tdg-btn tdg-btn-primary py-1 px-2.5 text-xs no-underline whitespace-nowrap"
                >
                  {t("Open editable copy →", "复制为我的可编辑演练单 →")}
                </Link>
                <button
                  type="button"
                  data-testid="demo-dismiss-guide-btn"
                  onClick={() => setDemoGuideDismissed(true)}
                  className="text-xs font-medium text-[var(--muted)] hover:text-[var(--fg)] underline"
                >
                  {t("Explore freely", "自由浏览")}
                </button>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              {(
                [
                  [1, t("1. $50 Invoice Overcharge", "1. 发票多算 50 美元")],
                  [2, t("2. Net > Gross Weight", "2. 净重大于毛重")],
                  [3, t("3. Carton Count 120 vs 122", "3. 箱数 120 与 122 不一致")],
                  [4, t("4. Bilingual Correction Request", "4. 中英文勘误清单")],
                ] as const
              ).map(([num, label]) => (
                <button
                  key={num}
                  type="button"
                  data-testid={`demo-step-${num}`}
                  onClick={() => jumpDemoStep(num)}
                  className={`rounded-md border px-2.5 py-1 text-xs font-semibold transition-colors ${
                    demoStep === num
                      ? "border-[var(--accent)] bg-[var(--accent)] text-white"
                      : "border-[var(--border-control)] bg-[var(--surface)] text-[var(--fg-2)] hover:border-[var(--accent)] hover:text-[var(--accent)]"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
        )}

        {audit.is_demo && demoGuideDismissed && (
          <div
            data-testid="demo-compact-bar"
            className="shrink-0 flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--surface-warm)]/80 px-3 sm:px-4 py-1.5 text-xs"
          >
            <span className="text-[var(--fg-2)]">
              {t(
                "Read-only demo · Want to edit, export draft PDF, and test instant delete?",
                "当前为只读示例 · 想亲自纠偏、导出草稿 PDF 并体验秒删原件？"
              )}
            </span>
            <Link
              href={editableCopyHref}
              data-testid="demo-open-editable-copy-btn"
              className="tdg-btn tdg-btn-primary py-1 px-2.5 text-xs no-underline whitespace-nowrap"
            >
              {t("Open editable copy →", "复制为我的可编辑演练单 →")}
            </Link>
          </div>
        )}

        {/* Bound Master Removed Info Notice (B-EDGE-17) */}
        {audit.bound_master_removed && !isWiped && (
          <div className="shrink-0 border-b border-[var(--border)] bg-[var(--surface-warm)] px-4 py-1.5 text-xs text-[var(--muted)]">
            {t(
              "Note: The saved buyer reference linked to this shipment was later removed; the historical check snapshot remains intact.",
              "提示：本票原关联的常用买家资料已被移除，历史核对快照结果仍完整保留。"
            )}
          </div>
        )}

        {/* Dedicated Clean Wiped Receipt View (Screenshot 10) */}
        {isWiped ? (
          <div className="flex-1 overflow-y-auto bg-[var(--bg)] p-4 sm:p-8 flex items-start justify-center">
            <div
              data-testid="wiped-receipt-panel"
              className="w-full max-w-xl rounded-lg border border-[var(--border)] bg-[var(--surface)] p-6 space-y-5 shadow-sm"
            >
              <div className="flex items-start gap-3">
                <div className="rounded-full bg-emerald-50 p-2 text-[var(--success)] shrink-0">
                  <ShieldCheck className="h-5 w-5" aria-hidden="true" />
                </div>
                <div className="space-y-1">
                  <h2 className="text-lg font-bold text-[var(--fg)]">
                    {t("Original documents deleted", "原件已删除")}
                  </h2>
                  <p className="text-xs text-[var(--fg-2)]">
                    {t(
                      "The original files and extracted commercial fields have been removed according to your retention policy. Saved company references are unaffected.",
                      "本票上传的原始文件及提取的单价、金额、客户地址等商业字段已按留存策略删除；常用企业资料不受影响。"
                    )}
                  </p>
                </div>
              </div>

              {audit.wipe_receipt && (
                <dl className="grid grid-cols-1 sm:grid-cols-3 gap-3 rounded-md border border-[var(--border-soft)] bg-[var(--bg)] p-4 text-xs">
                  <div>
                    <dt className="text-[var(--muted)]">{t("Deleted on", "删除时间")}</dt>
                    <dd className="mt-0.5 font-semibold text-[var(--fg)] font-mono-num">
                      {fmtLocalDateTime(audit.wipe_receipt.wiped_at, locale)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[var(--muted)]">{t("Documents", "文件数量")}</dt>
                    <dd className="mt-0.5 font-semibold text-[var(--fg)] font-mono-num">
                      {audit.wipe_receipt.document_hashes.length || audit.documents.length}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[var(--muted)]">{t("Receipt valid until", "回执保留至")}</dt>
                    <dd className="mt-0.5 font-semibold text-[var(--fg)] font-mono-num">
                      {fmtLocalDateTime(audit.wipe_receipt.receipt_expires_at, locale)}
                    </dd>
                  </div>
                </dl>
              )}

              {/* Collapsible SHA-256 Fingerprints */}
              {audit.wipe_receipt && audit.wipe_receipt.document_hashes.length > 0 && (
                <div className="rounded-md border border-[var(--border-soft)] bg-[var(--bg)]">
                  <button
                    type="button"
                    data-testid="toggle-fingerprints-btn"
                    aria-expanded={fingerprintsExpanded}
                    onClick={() => setFingerprintsExpanded((v) => !v)}
                    className="flex w-full items-center justify-between px-3.5 py-2.5 text-xs font-semibold text-[var(--fg-2)] hover:text-[var(--fg)]"
                  >
                    <span>
                      {t(
                        `View document fingerprints (${audit.wipe_receipt.document_hashes.length})`,
                        `查看原件 SHA-256 指纹 (${audit.wipe_receipt.document_hashes.length})`
                      )}
                    </span>
                    {fingerprintsExpanded ? (
                      <ChevronDown className="h-4 w-4" aria-hidden="true" />
                    ) : (
                      <ChevronRight className="h-4 w-4" aria-hidden="true" />
                    )}
                  </button>
                  {fingerprintsExpanded && (
                    <div className="border-t border-[var(--border-soft)] px-3.5 py-2.5 space-y-1.5 text-[11px] font-mono-num">
                      {audit.wipe_receipt.document_hashes.map((dh, idx) => (
                        <div key={idx} className="break-all">
                          <span className="font-semibold text-[var(--accent)]">[{dh.doc_type}]</span>{" "}
                          <span className="text-[var(--fg-2)]">{dh.sha256_hash}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* Optional Read-Only Previous Findings Count Summary */}
              <div className="rounded-md border border-[var(--border-soft)] bg-[var(--bg)]">
                <button
                  type="button"
                  aria-expanded={wipedSummaryExpanded}
                  onClick={() => setWipedSummaryExpanded((v) => !v)}
                  className="flex w-full items-center justify-between px-3.5 py-2.5 text-xs font-semibold text-[var(--fg-2)] hover:text-[var(--fg)]"
                >
                  <span>{t("Previous check summary (read-only)", "历史核对结果摘要（只读）")}</span>
                  {wipedSummaryExpanded ? (
                    <ChevronDown className="h-4 w-4" aria-hidden="true" />
                  ) : (
                    <ChevronRight className="h-4 w-4" aria-hidden="true" />
                  )}
                </button>
                {wipedSummaryExpanded && (
                  <div className="border-t border-[var(--border-soft)] px-3.5 py-2.5 flex flex-wrap gap-4 text-xs text-[var(--fg-2)] font-mono-num">
                    <span>
                      {t("Critical:", "重要差异：")} <strong>{audit.summary.p0_count ?? 0}</strong>
                    </span>
                    <span>
                      {t("Warnings:", "提醒：")} <strong>{audit.summary.p1_count ?? 0}</strong>
                    </span>
                    <span>
                      {t("Passed:", "已通过：")} <strong>{audit.summary.pass_count ?? 0}</strong>
                    </span>
                  </div>
                )}
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                <Link href="/audits" className="tdg-btn tdg-btn-primary text-xs no-underline">
                  {t("Back to audits", "返回审单任务")}
                </Link>
                {audit.wipe_receipt && (
                  <button
                    type="button"
                    onClick={handleDownloadReceiptJson}
                    className="tdg-btn text-xs"
                  >
                    <Download className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{t("Download receipt JSON", "下载回执 JSON")}</span>
                  </button>
                )}
              </div>
            </div>
          </div>
        ) : (
          <>
            {/* Mobile Segmented Pane Switcher (<768px, P1-05) */}
            <div
              data-testid="mobile-pane-switcher"
              role="tablist"
              aria-label={t("Switch workbench pane", "切换工作台视图")}
              className="md:hidden shrink-0 grid grid-cols-2 border-b border-[var(--border)] bg-[var(--surface)] p-1.5 gap-1.5"
            >
              <button
                type="button"
                role="tab"
                aria-selected={mobilePane === "findings"}
                data-testid="mobile-tab-findings"
                onClick={() => setMobilePane("findings")}
                className={`rounded-md py-1.5 text-xs font-semibold transition-colors ${
                  mobilePane === "findings"
                    ? "bg-[var(--accent)] text-white"
                    : "bg-[var(--surface-warm)] text-[var(--fg-2)]"
                }`}
              >
                {t(`Findings (${alertTabFindings.length})`, `差异列表 (${alertTabFindings.length})`)}
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={mobilePane === "document"}
                data-testid="mobile-tab-document"
                onClick={() => setMobilePane("document")}
                className={`rounded-md py-1.5 text-xs font-semibold transition-colors ${
                  mobilePane === "document"
                    ? "bg-[var(--accent)] text-white"
                    : "bg-[var(--surface-warm)] text-[var(--fg-2)]"
                }`}
              >
                {t("Original Document", "原件对照")}
              </button>
            </div>

            {/* Dual-Pane Split Workspace (Mobile full-width switched / Desktop 45/55 split) */}
            <div className="flex min-h-0 flex-1 overflow-hidden">
              {/* LEFT PANE (45% on md+) */}
              <section
                aria-label={t("Discrepancy checklist", "审单差异核对区")}
                className={`${
                  mobilePane === "findings" ? "flex" : "hidden"
                } md:flex w-full md:w-[45%] md:min-w-[340px] min-w-0 flex-col border-r border-[var(--border)] bg-[var(--bg)] overflow-hidden`}
              >
                {/* Filter Pills + Keyboard Shortcuts Toggle */}
                <div className="flex items-center justify-between gap-2 border-b border-[var(--border-soft)] bg-[var(--surface)] px-3 py-2 text-xs">
                  <div className="flex items-center gap-1 overflow-x-auto">
                    {(
                      [
                        ["ALERTS", t(`Alerts (${alertTabFindings.length})`, `差异 (${alertTabFindings.length})`)],
                        ["ALL", t(`All (${audit.findings.length})`, `全部 (${audit.findings.length})`)],
                        ["PASS", t(`Pass (${audit.summary.pass_count ?? 0})`, `通过 (${audit.summary.pass_count ?? 0})`)],
                        ["SKIPPED", t(`Skipped (${audit.summary.skipped_count ?? 0})`, `不适用 (${audit.summary.skipped_count ?? 0})`)],
                      ] as const
                    ).map(([key, label]) => (
                      <button
                        key={key}
                        type="button"
                        onClick={() => setFilterTab(key)}
                        className={`rounded-full px-2.5 py-1 text-xs font-semibold whitespace-nowrap transition-colors ${
                          filterTab === key
                            ? "bg-[var(--accent)] text-white"
                            : "bg-[var(--surface-warm)] text-[var(--fg-2)] hover:text-[var(--fg)]"
                        }`}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                  <div className="relative hidden md:block shrink-0">
                    <button
                      type="button"
                      aria-label={t("Keyboard shortcuts", "快捷键说明")}
                      aria-expanded={shortcutsOpen}
                      onClick={() => setShortcutsOpen((v) => !v)}
                      className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] text-[var(--muted)] hover:text-[var(--fg)] font-mono-num"
                    >
                      <HelpCircle className="h-3.5 w-3.5" aria-hidden="true" />
                      <span className="hidden xl:inline">J/K · Space</span>
                    </button>
                    {shortcutsOpen && (
                      <div className="absolute right-0 top-7 z-30 w-56 rounded-md border border-[var(--border)] bg-[var(--surface)] p-3 text-[11px] text-[var(--fg-2)] shadow-lg space-y-1.5">
                        <div className="flex items-center justify-between font-semibold text-[var(--fg)]">
                          <span>{t("Keyboard shortcuts", "键盘快捷键")}</span>
                          <button
                            type="button"
                            aria-label={t("Close", "关闭")}
                            onClick={() => setShortcutsOpen(false)}
                            className="text-[var(--muted)] hover:text-[var(--fg)]"
                          >
                            <X className="h-3.5 w-3.5" aria-hidden="true" />
                          </button>
                        </div>
                        <div className="flex justify-between">
                          <span>{t("Next / previous item", "上 / 下一条差异")}</span>
                          <kbd className="font-mono-num font-semibold">J / K</kbd>
                        </div>
                        <div className="flex justify-between">
                          <span>{t("Mark reviewed", "标记已核对")}</span>
                          <kbd className="font-mono-num font-semibold">Space</kbd>
                        </div>
                        <div className="flex justify-between">
                          <span>{t("Review selected item", "展开处理面板")}</span>
                          <kbd className="font-mono-num font-semibold">Enter</kbd>
                        </div>
                        <div className="flex justify-between">
                          <span>{t("Switch document", "切换右侧原件")}</span>
                          <kbd className="font-mono-num font-semibold">1–4</kbd>
                        </div>
                      </div>
                    )}
                  </div>
                </div>

                {/* Findings Scroll List */}
                <div
                  ref={findingsListRef}
                  data-testid="findings-list-container"
                  className="flex-1 overflow-y-auto p-3 space-y-2.5"
                >
                  {/* Coverage Warning Banner (P0-02) */}
                  {(audit.summary.coverage_status === "UNREADABLE" ||
                    audit.summary.coverage_status === "PARTIAL") && (
                    <div
                      data-testid="coverage-warning-banner"
                      className="rounded-md border border-[var(--warn)] bg-amber-50/80 p-3 text-xs space-y-1"
                    >
                      <div className="flex items-center gap-1.5 font-bold text-[var(--warn)]">
                        <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
                        <span>
                          {audit.summary.coverage_status === "UNREADABLE"
                            ? t(
                                "Some uploaded documents could not be read automatically",
                                "部分上传单据无法自动提取商业明细"
                              )
                            : t(
                                "Partial extraction coverage — please review missing fields manually",
                                "部分单据字段未能完整识别，请人工补充核对"
                              )}
                        </span>
                      </div>
                      <p className="text-[var(--fg-2)]">
                        {t(
                          "Incomplete checks are flagged as needing review rather than passed. Verify figures against the original file on the right.",
                          "未完整覆盖的核对项不会标记为“已通过”，请对照右侧原件核实相关金额、数量与日期。"
                        )}
                      </p>
                      {audit.summary.coverage && audit.summary.coverage.length > 0 && (
                        <ul className="pt-1 space-y-0.5 text-[11px] text-[var(--fg-2)]">
                          {audit.summary.coverage
                            .filter((c) => c.status !== "COMPLETE")
                            .map((c, idx) => (
                              <li key={idx}>
                                • <strong>{getDocDisplayName(c.doc_type, locale)}</strong>:{" "}
                                {locale === "zh-CN"
                                  ? c.note_zh || c.note_en || c.missing_fields?.join("、")
                                  : c.note_en || c.note_zh || c.missing_fields?.join(", ")}
                              </li>
                            ))}
                        </ul>
                      )}
                    </div>
                  )}

                  {/* Ambiguous Date Resolution Cards (P1-13) */}
                  {!audit.is_demo &&
                    audit.summary.ambiguous_dates &&
                    audit.summary.ambiguous_dates.length > 0 && (
                      <div
                        data-testid="ambiguous-date-card"
                        className="rounded-md border border-[var(--accent)] bg-[var(--surface)] p-3 text-xs space-y-2.5"
                      >
                        <div className="flex items-center gap-1.5 font-bold text-[var(--accent)]">
                          <Calendar className="h-4 w-4 shrink-0" aria-hidden="true" />
                          <span>
                            {t("Confirm ambiguous document date", "请确认存在歧义的单据日期")}
                          </span>
                        </div>
                        {audit.summary.ambiguous_dates.map((ad) => {
                          const key = `${ad.doc_type}:${ad.field}`;
                          const selectedIso = dateChoices[key] || "";
                          const busy = dateResolvingKey === key;
                          return (
                            <div
                              key={key}
                              className="rounded border border-[var(--border-soft)] bg-[var(--bg)] p-2.5 space-y-2"
                            >
                              <p className="text-[var(--fg)]">
                                <strong>
                                  {locale === "zh-CN"
                                    ? ad.label_zh || `${getDocDisplayName(ad.doc_type, locale)} · ${ad.field}`
                                    : ad.label_en || `${getDocDisplayName(ad.doc_type, locale)} · ${ad.field}`}
                                </strong>
                                :{" "}
                                {t("The original document shows", "原件日期显示为")}{" "}
                                <span className="font-mono-num font-bold">{ad.raw}</span>
                              </p>
                              <div className="flex flex-wrap gap-3">
                                {ad.candidates.map((iso) => (
                                  <label
                                    key={iso}
                                    className="inline-flex items-center gap-1.5 cursor-pointer font-medium text-[var(--fg-2)]"
                                  >
                                    <input
                                      type="radio"
                                      name={`amb-date-${key}`}
                                      checked={selectedIso === iso}
                                      onChange={() =>
                                        setDateChoices((prev) => ({ ...prev, [key]: iso }))
                                      }
                                    />
                                    <span>
                                      {fmtIsoDateReadable(iso, locale)}{" "}
                                      <span className="font-mono-num text-[var(--muted)]">({iso})</span>
                                    </span>
                                  </label>
                                ))}
                              </div>
                              <button
                                type="button"
                                disabled={!selectedIso || busy}
                                onClick={() => void handleResolveAmbiguousDate(ad)}
                                className="tdg-btn tdg-btn-primary py-1 px-2.5 text-[11px]"
                              >
                                {busy
                                  ? t("Rechecking...", "重新核对中...")
                                  : t("Confirm Date & Recheck", "确认日期并免费重核")}
                              </button>
                            </div>
                          );
                        })}
                        {dateResolveErr && (
                          <p role="alert" className="font-semibold text-[var(--danger)]">
                            {dateResolveErr}
                          </p>
                        )}
                      </div>
                    )}

                  {/* Compact Post-Audit Operational Summary Strip (P2-05) */}
                  <div
                    data-testid="operational-summary-strip"
                    className="rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-2.5 text-xs space-y-1.5"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2 font-mono-num">
                        <span className="font-semibold text-[var(--danger)]">
                          {audit.summary.p0_count ?? 0} {t("critical", "项重要差异")}
                        </span>
                        <span aria-hidden="true" className="text-[var(--border-control)]">·</span>
                        <span className="font-semibold text-[var(--warn)]">
                          {audit.summary.p1_count ?? 0}{" "}
                          {t(
                            (audit.summary.p1_count ?? 0) === 1 ? "warning" : "warnings",
                            "项提醒"
                          )}
                        </span>
                        <span aria-hidden="true" className="text-[var(--border-control)]">·</span>
                        <span className="text-[var(--muted)]">
                          {audit.summary.skipped_count ?? 0} {t("not applicable", "项不适用")}
                        </span>
                      </div>
                      {audit.buyer_name && (
                        <span className="text-[11px] text-[var(--muted)] truncate max-w-[180px]" title={audit.buyer_name}>
                          {audit.buyer_name}
                        </span>
                      )}
                    </div>
                    {keyNumericHighlights.length > 0 && (
                      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-[var(--border-soft)] pt-1.5 text-[11px]">
                        {keyNumericHighlights.map((item, idx) => (
                          <span key={idx} className="inline-flex items-center gap-1">
                            <span className="text-[var(--muted)]">{item.label}:</span>
                            <strong className="font-mono-num text-[var(--fg)]">{item.value}</strong>
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Review Complete Banner (P2-05) */}
                  {allActionableReviewed && (
                    <div
                      data-testid="review-complete-banner"
                      className="rounded-md border border-[var(--success)] bg-[var(--surface)] p-3 text-xs space-y-2"
                    >
                      <div className="flex items-center gap-1.5 font-bold text-[var(--success)]">
                        <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                        <span>{t("Review complete", "本票差异已全部核对完成")}</span>
                      </div>
                      <p className="text-[var(--fg-2)]">
                        {t(
                          `${confirmedDefectCount} corrections requested · ${readingCorrectedCount} readings corrected · ${waivedCount} warnings waived`,
                          `已确认原件错 ${confirmedDefectCount} 项 · 修正识别 ${readingCorrectedCount} 项 · 豁免提醒 ${waivedCount} 项`
                        )}
                      </p>
                      <div className="flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          onClick={openAmendmentModal}
                          className="tdg-btn tdg-btn-primary py-1 px-2.5 text-[11px]"
                        >
                          <Copy className="h-3 w-3" aria-hidden="true" />
                          <span>{t("Copy correction request", "复制勘误清单")}</span>
                        </button>
                        {!audit.is_demo && (
                          <button
                            type="button"
                            onClick={() => {
                              setExportVerified(false);
                              setExportErr(null);
                              setExportOpen(true);
                            }}
                            className="tdg-btn py-1 px-2.5 text-[11px]"
                          >
                            <FileDown className="h-3 w-3" aria-hidden="true" />
                            <span>{t("Download reviewed draft", "下载复核草稿")}</span>
                          </button>
                        )}
                      </div>
                    </div>
                  )}

                  {/* Cascade >5 Collapse Cards (P0-06: weight-column calibration ONLY for weight rules!) */}
                  {collapsedGroups.map((g) => {
                    const canCalibrateWeight = WEIGHT_CALIBRATION_RULES.has(g.rule_id);
                    return (
                      <div
                        key={`collapse-${g.rule_id}`}
                        data-testid={`cascade-collapse-${g.rule_id}`}
                        className="rounded-md border border-[var(--warn)] bg-amber-50/70 p-3 text-xs space-y-2"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-bold text-[var(--warn)]">
                            {g.rule_id} ·{" "}
                            {canCalibrateWeight
                              ? t(
                                  `${g.hit_count} repeated weight hits — net/gross columns may be swapped`,
                                  `连续命中 ${g.hit_count} 条同类重量异常，疑似毛重与净重列对调`
                                )
                              : t(
                                  `${g.hit_count} repeated items grouped together`,
                                  `同类异常共 ${g.hit_count} 条，已自动折叠`
                                )}
                          </span>
                          <div className="flex items-center gap-1.5">
                            {canCalibrateWeight && (
                              <button
                                ref={calibrateTriggerRef}
                                type="button"
                                disabled={audit.is_demo}
                                onClick={() => {
                                  const defaultPl =
                                    internalDocs.find((d) => d.doc_type === "PL") || internalDocs[0];
                                  setCalibrateRuleId(g.rule_id);
                                  setCalibrateDocId(defaultPl?.id || "");
                                  setCalCol1Target("net_weight");
                                  setCalCol2Target("gross_weight");
                                  setCalErr(null);
                                  setCalibrateOpen(true);
                                }}
                                data-testid={`calibrate-columns-btn-${g.rule_id}`}
                                className="tdg-btn tdg-btn-primary py-1 px-2 text-[11px]"
                              >
                                <Sliders className="h-3 w-3" aria-hidden="true" />
                                <span>{t("Calibrate Columns", "校准列映射")}</span>
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={() =>
                                setExpandedGroups((prev) => ({ ...prev, [g.rule_id]: true }))
                              }
                              className="tdg-btn py-1 px-2 text-[11px]"
                            >
                              {t(`Expand all ${g.hit_count}`, `展开全部 ${g.hit_count} 条明细`)}
                            </button>
                          </div>
                        </div>
                      </div>
                    );
                  })}

                  {renderedFindings.length === 0 ? (
                    <div className="rounded-md border border-[var(--border)] bg-[var(--surface)] p-6 text-center text-sm text-[var(--muted)]">
                      {filterTab === "ALERTS" && audit.summary.p0_count === 0 && audit.summary.p1_count === 0
                        ? t("All applicable checks passed.", "所有适用核对项均已通过。")
                        : t("No items under this filter.", "当前筛选下暂无条目。")}
                    </div>
                  ) : (
                    renderedFindings.map((f) => {
                      const isActive = f.id === activeFindingId;
                      const reviewed = isFindingReviewed(f);
                      const isEditing = editingFindingId === f.id;
                      const detail = f.detail_json || {};
                      const summary = getFindingSummary(f, locale);
                      const diffSegments = Array.isArray(detail.diff_segments)
                        ? (detail.diff_segments as DiffSegment[])
                        : [];
                      const findingTargets = getCorrectionTargets(f);

                      return (
                        <article
                          key={f.id}
                          id={`finding-card-${f.id}`}
                          data-finding-card="true"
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
                              <span className="text-[13px] font-semibold text-[var(--fg)]">
                                {getRuleLabel(f.rule_id, locale)}
                              </span>
                              {f.requires_human_review && <StatusBadge kind="L2_OCR" />}
                              {f.status === "RESOLVED_PARSER" && (
                                <span className="rounded px-1.5 py-0.5 text-[11px] font-semibold tdg-badge-success">
                                  {t("Reading corrected", "已修正识别结果")}
                                </span>
                              )}
                              {f.status === "CONFIRMED_DEFECT" && (
                                <span className="rounded px-1.5 py-0.5 text-[11px] font-semibold tdg-badge-danger">
                                  {t("Correction requested", "已确认原件有误")}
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
                                aria-checked={reviewed}
                                disabled={f.status !== "OPEN"}
                                title={
                                  f.status !== "OPEN"
                                    ? t("Reviewed and recorded", "已完成处理并记录")
                                    : t("Toggle reviewed", "切换已核对状态")
                                }
                                aria-label={t("Toggle reviewed", "切换已核对状态")}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  toggleChecked(f);
                                }}
                                className="shrink-0 rounded p-0.5 text-[var(--muted)] hover:text-[var(--accent)] disabled:opacity-75 disabled:cursor-default"
                              >
                                {reviewed ? (
                                  <CheckSquare className="h-4 w-4 text-[var(--success)]" aria-hidden="true" />
                                ) : (
                                  <Square className="h-4 w-4" aria-hidden="true" />
                                )}
                              </button>
                            )}
                          </div>

                          {summary && (
                            <p className="mt-1.5 text-[13px] leading-relaxed text-[var(--fg-2)] break-words">
                              {summary}
                            </p>
                          )}

                          {/* Entity Character/Token Diff Rendering (XSS-safe text only, <del> for deletions!) */}
                          {diffSegments.length > 0 && (
                            <div className="mt-2 rounded border border-[var(--border-soft)] bg-[var(--bg)] p-2 text-xs space-y-1">
                              {diffSegments.slice(0, 4).map((seg, i) => (
                                <div key={i} className="flex flex-wrap items-center gap-1.5">
                                  {seg.a && <del className="tdg-diff-del">{seg.a}</del>}
                                  <span aria-hidden="true" className="text-[var(--muted)]">
                                    →
                                  </span>
                                  {seg.b && <span className="tdg-diff-ins">{seg.b}</span>}
                                </div>
                              ))}
                            </div>
                          )}

                          {/* Source Document Anchor Badges + Inline Review Trigger */}
                          <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
                            <div className="flex flex-wrap items-center gap-1.5">
                              {(f.anchors_json || []).map((anc, idx) => {
                                const resolvedDoc = resolveAnchorDocument(anc, f.source_doc_types);
                                const ancDocType =
                                  anc.doc_type ||
                                  resolvedDoc?.doc_type ||
                                  (f.source_doc_types.length === (f.anchors_json || []).length
                                    ? f.source_doc_types[idx]
                                    : f.source_doc_types[0] || "DOC");
                                return (
                                  <button
                                    key={idx}
                                    type="button"
                                    title={resolvedDoc?.original_filename || ancDocType}
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      setActiveFindingId(f.id);
                                      focusAnchorOnRight(anc, [ancDocType]);
                                      setMobilePane("document");
                                    }}
                                    className="inline-flex items-center gap-1 rounded border border-[var(--border)] bg-[var(--surface-warm)] px-2 py-0.5 text-[11px] font-semibold text-[var(--fg-2)] hover:border-[var(--accent)] hover:text-[var(--accent)] font-mono-num"
                                  >
                                    {anc.kind === "pdf_rect"
                                      ? `${ancDocType} · P${anc.page}`
                                      : `${ancDocType} · ${anc.sheet}!${colNumToLetter(anc.col)}${anc.row}`}
                                  </button>
                                );
                              })}
                            </div>

                            {(f.severity === "P0" || f.severity === "P1") && !audit.is_demo && (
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
                                {isEditing ? t("Close", "收起") : t("Review issue", "处理差异")}
                              </button>
                            )}
                          </div>

                          {/* Inline Server-Driven Dual-Track Resolution Panel (P0-03) */}
                          {isEditing && (
                            <div
                              onClick={(e) => e.stopPropagation()}
                              data-testid={`resolve-panel-${f.rule_id}`}
                              className="mt-3 rounded-md border border-[var(--border)] bg-[var(--surface-warm)] p-3 space-y-2.5 text-xs"
                            >
                              {findingTargets.length > 0 ? (
                                <div className="space-y-2">
                                  <label
                                    htmlFor={`target-sel-${f.id}`}
                                    className="block font-semibold text-[var(--fg-2)]"
                                  >
                                    {t("Field to review", "选择需要处理的字段")}
                                  </label>
                                  <select
                                    id={`target-sel-${f.id}`}
                                    data-testid="correction-target-select"
                                    value={`${selectedCorrectionTarget?.document_id || ""}::${selectedCorrectionTarget?.field_path || ""}`}
                                    onChange={(e) => {
                                      const [docId, fp] = e.target.value.split("::");
                                      const picked = findingTargets.find(
                                        (ct) =>
                                          ct.field_path === fp &&
                                          (!docId || ct.document_id === docId)
                                      );
                                      const matchedDoc =
                                        (picked?.document_id &&
                                          audit.documents.find((d) => d.id === picked.document_id)) ||
                                        (picked &&
                                          audit.documents.find((d) => d.doc_type === picked.doc_type));
                                      const nextDocId = matchedDoc?.id || docId || "";
                                      setResolveTargetDocId(nextDocId);
                                      setResolveFieldPath(fp || "");
                                      if (picked && !picked.editable && resolveTrack === "PARSER_FIX") {
                                        setResolveTrack("");
                                      }
                                      persistDraft({
                                        findingId: f.id,
                                        targetDocId: nextDocId,
                                        fieldPath: fp || "",
                                      });
                                    }}
                                    className="tdg-input py-1 text-xs"
                                  >
                                    {findingTargets.map((ct, idx) => {
                                      const lbl = locale === "zh-CN" ? ct.label_zh : ct.label_en;
                                      const loc = ct.location_label ? ` (${ct.location_label})` : "";
                                      const val = ct.current_value
                                        ? ` · ${ct.current_value}${ct.unit ? ` ${ct.unit}` : ""}`
                                        : "";
                                      const ro = !ct.editable
                                        ? ` ${t("(Read-Only)", "（只读）")}`
                                        : "";
                                      return (
                                        <option
                                          key={`${ct.document_id || ct.doc_type}-${ct.field_path}-${idx}`}
                                          value={`${ct.document_id || ""}::${ct.field_path}`}
                                        >
                                          {getDocDisplayName(ct.doc_type, locale)} · {lbl}
                                          {loc}
                                          {val}
                                          {ro}
                                        </option>
                                      );
                                    })}
                                  </select>

                                  {selectedCorrectionTarget && (
                                    <dl className="grid grid-cols-2 gap-x-3 gap-y-1 rounded border border-[var(--border-soft)] bg-[var(--surface)] px-2.5 py-2 text-[11px]">
                                      <div>
                                        <dt className="text-[var(--muted)]">{t("Document", "单据")}</dt>
                                        <dd className="font-semibold text-[var(--fg)]">
                                          {getDocDisplayName(selectedCorrectionTarget.doc_type, locale)}
                                        </dd>
                                      </div>
                                      <div>
                                        <dt className="text-[var(--muted)]">{t("Field", "字段")}</dt>
                                        <dd className="font-semibold text-[var(--fg)]">
                                          {locale === "zh-CN"
                                            ? selectedCorrectionTarget.label_zh
                                            : selectedCorrectionTarget.label_en}
                                        </dd>
                                      </div>
                                      {selectedCorrectionTarget.location_label && (
                                        <div>
                                          <dt className="text-[var(--muted)]">{t("Location", "位置")}</dt>
                                          <dd className="font-mono-num text-[var(--fg-2)]">
                                            {selectedCorrectionTarget.location_label}
                                          </dd>
                                        </div>
                                      )}
                                      {selectedCorrectionTarget.current_value !== undefined && (
                                        <div>
                                          <dt className="text-[var(--muted)]">{t("Read value", "识别值")}</dt>
                                          <dd className="font-mono-num font-bold text-[var(--danger)]">
                                            {selectedCorrectionTarget.current_value}
                                            {selectedCorrectionTarget.unit
                                              ? ` ${selectedCorrectionTarget.unit}`
                                              : ""}
                                          </dd>
                                        </div>
                                      )}
                                    </dl>
                                  )}
                                </div>
                              ) : (
                                <div>
                                  <label
                                    htmlFor={`doc-sel-${f.id}`}
                                    className="mb-1 block font-semibold text-[var(--fg-2)]"
                                  >
                                    {t("Target Document", "涉及单据")}
                                  </label>
                                  <select
                                    id={`doc-sel-${f.id}`}
                                    value={resolveTargetDocId}
                                    onChange={(e) => {
                                      setResolveTargetDocId(e.target.value);
                                      persistDraft({ findingId: f.id, targetDocId: e.target.value });
                                    }}
                                    className="tdg-input py-1 text-xs"
                                  >
                                    {audit.documents.map((d) => (
                                      <option key={d.id} value={d.id}>
                                        {d.doc_type} · {d.original_filename}{" "}
                                        {d.is_external_readonly
                                          ? t("(External Read-Only)", "（外部单据仅可核对）")
                                          : ""}
                                      </option>
                                    ))}
                                  </select>
                                </div>
                              )}

                              {targetIsExternal && (
                                <div className="flex items-center gap-1.5 rounded border border-[var(--warn)] bg-white px-2.5 py-1.5 text-[var(--warn)]">
                                  <Lock className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                                  <span>
                                    {t(
                                      "External document (Draft B/L, L/C, or PO) is strictly read-only — original remains read-only and can only be flagged in the correction request.",
                                      "外部单据（提单、信用证或订单）仅可核对，不可通过修改识别值转为通过，请确认原件有误并加入勘误清单。"
                                    )}
                                  </span>
                                </div>
                              )}

                              <div className="flex flex-col gap-1.5">
                                {!targetIsExternal && (
                                  <label className="inline-flex items-center gap-1.5 cursor-pointer font-medium">
                                    <input
                                      type="radio"
                                      name={`track-${f.id}`}
                                      data-testid="track-parser-fix"
                                      checked={resolveTrack === "PARSER_FIX"}
                                      onChange={() => {
                                        setResolveTrack("PARSER_FIX");
                                        persistDraft({ findingId: f.id, track: "PARSER_FIX" });
                                      }}
                                    />
                                    <span>
                                      {t(
                                        "Correct a reading (free recheck · not added to notice)",
                                        "系统识别有误（修正识别值并免费重核，不入勘误）"
                                      )}
                                    </span>
                                  </label>
                                )}
                                <label className="inline-flex items-center gap-1.5 cursor-pointer font-medium">
                                  <input
                                    type="radio"
                                    name={`track-${f.id}`}
                                    data-testid="track-document-defect"
                                    checked={resolveTrack === "DOCUMENT_DEFECT"}
                                    onChange={() => {
                                      setResolveTrack("DOCUMENT_DEFECT");
                                      persistDraft({ findingId: f.id, track: "DOCUMENT_DEFECT" });
                                    }}
                                  />
                                  <span>
                                    {t(
                                      "Flag an original error (add to correction request)",
                                      "原件内容有误（加入中英文勘误清单）"
                                    )}
                                  </span>
                                </label>
                                {f.severity === "P1" && f.waivable && (
                                  <label className="inline-flex items-center gap-1.5 cursor-pointer font-medium">
                                    <input
                                      type="radio"
                                      name={`track-${f.id}`}
                                      data-testid="track-waive"
                                      checked={resolveTrack === "WAIVE"}
                                      onChange={() => {
                                        setResolveTrack("WAIVE");
                                        persistDraft({ findingId: f.id, track: "WAIVE" });
                                      }}
                                    />
                                    <span>{t("Waive warning with note", "记录原因并豁免此提醒")}</span>
                                  </label>
                                )}
                              </div>

                              {(resolveTrack === "PARSER_FIX" ||
                                resolveTrack === "DOCUMENT_DEFECT") && (
                                <>
                                  <div>
                                    <label
                                      htmlFor={`val-${f.id}`}
                                      className="mb-1 block font-semibold text-[var(--fg-2)]"
                                    >
                                      {resolveTrack === "PARSER_FIX"
                                        ? t("Source value shown on document", "原件显示的真实值")
                                        : t("Requested correct value", "建议更正后的正确值")}
                                    </label>
                                    <input
                                      id={`val-${f.id}`}
                                      type="text"
                                      value={resolveValue}
                                      onChange={(e) => {
                                        const nextVal = e.target.value;
                                        setResolveValue(nextVal);
                                        persistDraft(
                                          resolveTrack === "DOCUMENT_DEFECT"
                                            ? {
                                                findingId: f.id,
                                                track: "DOCUMENT_DEFECT",
                                                suggestedValue: nextVal,
                                              }
                                            : {
                                                findingId: f.id,
                                                track: resolveTrack,
                                                correctedValue: nextVal,
                                              }
                                        );
                                      }}
                                      aria-invalid={resolveError ? "true" : "false"}
                                      aria-describedby={resolveError ? `err-${f.id}` : undefined}
                                      className="tdg-input py-1 text-xs font-mono-num"
                                    />
                                  </div>

                                  {resolveTrack === "DOCUMENT_DEFECT" && (
                                    <>
                                      <div>
                                        <label
                                          htmlFor={`note-${f.id}`}
                                          className="mb-1 block font-semibold text-[var(--fg-2)]"
                                        >
                                          {t("Note for supplier or forwarder (optional)", "给工厂或货代的补充说明（可选）")}
                                        </label>
                                        <textarea
                                          id={`note-${f.id}`}
                                          rows={2}
                                          value={resolveNote}
                                          onChange={(e) => {
                                            setResolveNote(e.target.value);
                                            persistDraft({
                                              findingId: f.id,
                                              amendmentNote: e.target.value,
                                            });
                                          }}
                                          className="tdg-input py-1 text-xs"
                                        />
                                      </div>
                                      {!targetIsExternal && (
                                        <label className="inline-flex items-center gap-1.5 cursor-pointer">
                                          <input
                                            type="checkbox"
                                            checked={resolveApplyDraft}
                                            onChange={(e) => {
                                              setResolveApplyDraft(e.target.checked);
                                              persistDraft({
                                                findingId: f.id,
                                                applyToDraft: e.target.checked,
                                              });
                                            }}
                                          />
                                          <span>
                                            {t(
                                              "Apply to internal Draft CI / PL PDF",
                                              "同步应用到内部草稿 CI / PL PDF"
                                            )}
                                          </span>
                                        </label>
                                      )}
                                    </>
                                  )}
                                </>
                              )}

                              {resolveTrack === "WAIVE" && (
                                <div>
                                  <label
                                    htmlFor={`waive-${f.id}`}
                                    className="mb-1 block font-semibold text-[var(--fg-2)]"
                                  >
                                    {t("Review justification", "豁免核对说明（至少 2 字）")}
                                  </label>
                                  <input
                                    id={`waive-${f.id}`}
                                    type="text"
                                    value={resolveWaiveReason}
                                    onChange={(e) => {
                                      setResolveWaiveReason(e.target.value);
                                      persistDraft({
                                        findingId: f.id,
                                        waiverReason: e.target.value,
                                      });
                                    }}
                                    aria-invalid={resolveError ? "true" : "false"}
                                    className="tdg-input py-1 text-xs"
                                  />
                                </div>
                              )}

                              {resolveError && (
                                <div id={`err-${f.id}`} role="alert" className="space-y-1.5">
                                  <p className="font-semibold text-[var(--danger)]">{resolveError}</p>
                                  {revisionConflict && (
                                    <button
                                      type="button"
                                      onClick={() => void reloadLatestAudit()}
                                      className="tdg-btn tdg-btn-primary py-1 px-2.5 text-[11px]"
                                    >
                                      <RefreshCw className="h-3 w-3" aria-hidden="true" />
                                      <span>{t("Reload latest", "重新加载最新版本")}</span>
                                    </button>
                                  )}
                                </div>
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
                                      ? t("Save & Recheck", "保存并免费重核")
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

              {/* RIGHT PANE (55% on md+): Document Evidence Viewer */}
              <section
                aria-label={t("Original document evidence viewer", "原件对照与定位预览区")}
                className={`${
                  mobilePane === "document" ? "flex" : "hidden"
                } md:flex w-full md:w-[55%] min-w-0 flex-col bg-[var(--surface-warm)] overflow-hidden`}
              >
                {/* Document Switch Tabs */}
                <div className="flex items-center gap-1 border-b border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 overflow-x-auto">
                  {audit.documents.map((doc, idx) => {
                    const isXl = isExcelDoc(doc);
                    const isImg = isImageDoc(doc);
                    const active = doc.id === activeDoc?.id;
                    return (
                      <button
                        key={doc.id}
                        type="button"
                        title={`${doc.original_filename} (${doc.page_count}p)`}
                        data-testid={`doc-tab-${doc.doc_type}`}
                        onClick={() => setActiveDocId(doc.id)}
                        className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-semibold whitespace-nowrap border transition-colors ${
                          active
                            ? "border-[var(--accent)] bg-[var(--accent)] text-white"
                            : "border-[var(--border)] bg-[var(--surface)] text-[var(--fg-2)] hover:bg-[var(--surface-warm)]"
                        }`}
                      >
                        {isXl ? (
                          <FileSpreadsheet className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                        ) : isImg ? (
                          <ImageIcon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                        ) : (
                          <FileText className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                        )}
                        <span className="font-mono-num">{idx + 1}.</span>
                        <span>{doc.doc_type}</span>
                        <span
                          className={`hidden xl:inline text-[11px] font-normal max-w-[110px] truncate ${
                            active ? "text-white/85" : "text-[var(--muted)]"
                          }`}
                        >
                          {doc.original_filename}
                        </span>
                        {doc.is_external_readonly && (
                          <Lock className="h-3 w-3 opacity-80 shrink-0" aria-hidden="true" />
                        )}
                      </button>
                    );
                  })}
                </div>

                {/* Real PDF, Photo/Image, or Virtual Excel Viewer */}
                <div className="min-h-0 flex-1 overflow-hidden">
                  {activeDoc ? (
                    activeIsExcel ? (
                      <ExcelEvidenceViewer
                        previewUrl={`${streamBase}/${activeDoc.id}/sheet-preview`}
                        activeCell={activeExcelCell}
                        evidenceContext={excelEvidenceContext}
                      />
                    ) : activeIsImage ? (
                      <ImageEvidenceViewer
                        streamUrl={`${streamBase}/${activeDoc.id}/stream`}
                        filename={activeDoc.original_filename}
                        overlays={pdfOverlays}
                        activeOverlayId={activeFindingId}
                        onOverlayClick={(fid) => {
                          const target = audit.findings.find((f) => f.id === fid);
                          if (target) setActiveFindingId(target.id);
                        }}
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
              </section>
            </div>
          </>
        )}
      </div>

      {/* Modal 1: Three-Mode Email-Like Correction Request (P0-05) */}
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
            className="w-full max-w-2xl max-h-[90vh] flex flex-col rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 shadow-xl space-y-4"
          >
            <div className="flex items-center justify-between shrink-0">
              <div>
                <h2 id="amend-modal-title" className="text-base font-bold text-[var(--fg)]">
                  {t("Correction Request (EN / 中文 / Bilingual)", "中英文勘误清单")}
                </h2>
                <p className="text-xs text-[var(--muted)]">
                  {t(
                    "Ready to email or paste to your factory or freight forwarder.",
                    "可直接复制发送给工厂、业务员或货代修改单据。"
                  )}
                </p>
              </div>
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

            <div className="flex items-center justify-between gap-2 flex-wrap shrink-0">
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
                    ? t("White-label output", "无署名白牌输出")
                    : t("Includes TradeDocGuard footer", "附轻署名页脚")}
                </span>
              )}
            </div>

            <div className="flex-1 overflow-y-auto space-y-3 pr-0.5">
              {/* Separated Structured Items with Individual Copy Buttons */}
              {(confirmedAmendItems.length > 0 || verifyAmendItems.length > 0) && (
                <div className="space-y-2.5">
                  {confirmedAmendItems.length > 0 && (
                    <div className="space-y-1.5">
                      <h3 className="text-xs font-bold text-[var(--danger)]">
                        {t("Confirmed corrections", "已确认，请修改")} ({confirmedAmendItems.length})
                      </h3>
                      {confirmedAmendItems.map((sec) => {
                        const txt = getFindingSummary(sec, locale);
                        const sug =
                          typeof sec.detail_json?.suggested_value === "string"
                            ? sec.detail_json.suggested_value
                            : "";
                        const note =
                          typeof sec.detail_json?.amendment_note === "string"
                            ? sec.detail_json.amendment_note
                            : "";
                        const copyLine = [
                          `${getRuleLabel(sec.rule_id, locale)}: ${txt}`,
                          sug ? `${t("Requested value", "请修改为")}: ${sug}` : "",
                          note ? `${t("Note", "备注")}: ${note}` : "",
                        ]
                          .filter(Boolean)
                          .join(" | ");
                        return (
                          <div
                            key={sec.id}
                            className="flex items-start justify-between gap-2 rounded border border-[var(--border)] bg-[var(--bg)] p-2.5 text-xs"
                          >
                            <div className="space-y-0.5 min-w-0">
                              <p className="font-semibold text-[var(--fg)]">
                                {getRuleLabel(sec.rule_id, locale)}
                              </p>
                              <p className="text-[var(--fg-2)]">{txt}</p>
                              {sug && (
                                <p className="font-mono-num text-[var(--accent)] font-semibold">
                                  {t("Requested:", "建议更正：")} {sug}
                                </p>
                              )}
                              {note && <p className="text-[var(--muted)]">{note}</p>}
                            </div>
                            <button
                              type="button"
                              disabled={!amendReadyToCopy}
                              onClick={() =>
                                void copyTextSafely(
                                  copyLine,
                                  t("Item copied", "单条勘误已复制")
                                )
                              }
                              className="tdg-btn py-1 px-2 text-[11px] shrink-0"
                            >
                              <Copy className="h-3 w-3" aria-hidden="true" />
                              <span>{t("Copy", "复制")}</span>
                            </button>
                          </div>
                        );
                      })}
                    </div>
                  )}

                  {verifyAmendItems.length > 0 && (
                    <div className="space-y-1.5">
                      <h3 className="text-xs font-bold text-[var(--warn)]">
                        {t("Items to verify", "待核实，请确认")} ({verifyAmendItems.length})
                      </h3>
                      {verifyAmendItems.map((sec) => {
                        const txt = getFindingSummary(sec, locale);
                        return (
                          <div
                            key={sec.id}
                            className="flex items-start justify-between gap-2 rounded border border-[var(--border-soft)] bg-[var(--bg)] p-2.5 text-xs"
                          >
                            <div className="space-y-0.5 min-w-0">
                              <p className="font-semibold text-[var(--fg)]">
                                {getRuleLabel(sec.rule_id, locale)}
                              </p>
                              <p className="text-[var(--fg-2)]">{txt}</p>
                            </div>
                            <button
                              type="button"
                              disabled={!amendReadyToCopy}
                              onClick={() =>
                                void copyTextSafely(
                                  `${getRuleLabel(sec.rule_id, locale)}: ${txt}`,
                                  t("Item copied", "单条核实项已复制")
                                )
                              }
                              className="tdg-btn py-1 px-2 text-[11px] shrink-0"
                            >
                              <Copy className="h-3 w-3" aria-hidden="true" />
                              <span>{t("Copy", "复制")}</span>
                            </button>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              )}

              {/* Full Email-Ready Text Preview */}
              <div className="rounded-md border border-[var(--border)] bg-[var(--bg)] overflow-hidden">
                <div className="border-b border-[var(--border-soft)] bg-[var(--surface-warm)] px-3 py-1.5 text-[11px] font-semibold text-[var(--fg-2)]">
                  {t("Full message preview", "完整发送文本预览")} · {audit.reference_no}
                </div>
                <pre
                  data-testid="amendment-preview-text"
                  className="max-h-64 overflow-auto whitespace-pre-wrap p-3.5 text-xs leading-relaxed text-[var(--fg)] font-sans"
                >
                  {amendLoading || amendLoadedLang !== amendLang
                    ? t("Preparing correction request...", "正在生成勘误清单...")
                    : amendData?.text || ""}
                </pre>
              </div>
            </div>

            <div className="flex items-center justify-end gap-2 shrink-0 pt-1 border-t border-[var(--border-soft)]">
              <button
                type="button"
                onClick={() => {
                  setAmendOpen(false);
                  amendTriggerRef.current?.focus();
                }}
                className="tdg-btn text-xs"
              >
                {t("Close", "关闭")}
              </button>
              <button
                type="button"
                data-testid="copy-amendment-btn"
                disabled={!amendReadyToCopy}
                onClick={() => void handleCopyAmendment()}
                className="tdg-btn tdg-btn-primary text-xs"
              >
                <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("Copy Full Notice", "复制全文")}</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal 2: Export Watermarked Draft CI/PL PDF */}
      {exportOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
          onClick={() => {
            if (!exportBusy) {
              setExportOpen(false);
              exportTriggerRef.current?.focus();
            }
          }}
        >
          <div
            ref={activeModalRef}
            role="dialog"
            aria-modal="true"
            aria-labelledby="export-modal-title"
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 shadow-xl space-y-4"
          >
            <h2 id="export-modal-title" className="text-base font-bold text-[var(--fg)]">
              {t("Download Reviewed Draft CI / PL PDF", "导出复核参考草稿 CI / PL PDF")}
            </h2>
            <div className="rounded border border-[var(--warn)] bg-amber-50 p-3 text-xs text-[var(--warn)] space-y-1">
              <p className="font-bold">DRAFT REFERENCE — VERIFY BEFORE SUBMISSION</p>
              <p>
                {t(
                  "Every exported page includes a draft reference watermark. External Bills of Lading and Letters of Credit are never re-issued here.",
                  "导出草稿每页均带有参考草稿水印；外部提单与信用证不会在此重出。"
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
                      e.target.checked
                        ? Array.from(new Set<"CI" | "PL">([...prev, "CI"]))
                        : prev.filter((x) => x !== "CI")
                    )
                  }
                />
                <span>{t("Commercial Invoice (CI) Draft", "商业发票（CI）参考草稿")}</span>
              </label>
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={exportDocs.includes("PL")}
                  onChange={(e) =>
                    setExportDocs((prev) =>
                      e.target.checked
                        ? Array.from(new Set<"CI" | "PL">([...prev, "PL"]))
                        : prev.filter((x) => x !== "PL")
                    )
                  }
                />
                <span>{t("Packing List (PL) Draft", "装箱单（PL）参考草稿")}</span>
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

            {exportErr && (
              <p role="alert" className="text-xs font-semibold text-[var(--danger)]">
                {exportErr}
              </p>
            )}

            <div className="flex justify-end gap-2">
              <button
                type="button"
                disabled={exportBusy}
                onClick={() => {
                  setExportOpen(false);
                  exportTriggerRef.current?.focus();
                }}
                className="tdg-btn text-xs"
              >
                {t("Cancel", "取消")}
              </button>
              <button
                type="button"
                disabled={!exportVerified || exportDocs.length === 0 || exportBusy}
                onClick={() => void handleExportDraftPdf()}
                data-testid="confirm-export-pdf-btn"
                className="tdg-btn tdg-btn-primary text-xs"
              >
                {exportBusy
                  ? t("Generating PDF...", "生成中...")
                  : t("Verify & Download Draft PDF", "确认复核并下载草稿 PDF")}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal 3: Single-Audit Deletion Confirmation (Non-Optimistic!) */}
      {wipeOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
          onClick={() => {
            if (!wipeBusy) {
              setWipeOpen(false);
              wipeTriggerRef.current?.focus();
            }
          }}
        >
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
                {t("Delete original files for this shipment", "确认删除本票单据原件")}
              </h2>
            </div>
            <p id="wipe-modal-desc" className="text-xs text-[var(--fg-2)]">
              {t(
                "This irreversible action deletes uploaded source PDFs/spreadsheets/photos and clears extracted prices and customer addresses. A 180-day SHA-256 deletion receipt is retained. Saved companies are not affected.",
                "此操作不可撤销：将立即删除已上传的原件 PDF/Excel/拍照原件并清空提取的价格与客户地址，仅保留 180 天脱敏 SHA-256 删除存证；常用企业资料不受影响。"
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
              <span>{t("I understand this deletion is irreversible.", "我已知晓此删除不可撤销。")}</span>
            </label>
            {wipeErr && (
              <p role="alert" className="text-xs font-semibold text-[var(--danger)]">
                {wipeErr}
              </p>
            )}
            <div className="flex justify-end gap-2">
              <button
                type="button"
                disabled={wipeBusy}
                onClick={() => {
                  setWipeOpen(false);
                  wipeTriggerRef.current?.focus();
                }}
                className="tdg-btn text-xs"
              >
                {t("Cancel", "取消")}
              </button>
              <button
                type="button"
                disabled={!wipeChecked || wipeBusy}
                onClick={() => void handleConfirmWipe()}
                data-testid="confirm-wipe-btn"
                className="tdg-btn tdg-btn-danger text-xs"
              >
                {wipeBusy
                  ? t("Deleting...", "正在删除...")
                  : t("Confirm Delete Originals", "确认立即删除原件")}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal 4: Safe Weight-Column Mapping Calibration (P0-06) */}
      {calibrateOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
          onClick={() => {
            if (!calibrateBusy) {
              setCalibrateOpen(false);
              calibrateTriggerRef.current?.focus();
            }
          }}
        >
          <div
            ref={activeModalRef}
            role="dialog"
            aria-modal="true"
            aria-labelledby="cal-modal-title"
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 shadow-xl space-y-4"
          >
            <h2 id="cal-modal-title" className="text-base font-bold text-[var(--fg)]">
              {t("Calibrate Weight Column Mapping", "校准重量列映射")}
            </h2>
            <p className="text-xs text-[var(--fg-2)]">
              {t(
                "Detected repeated weight discrepancies. Confirm which column holds Gross Weight (GW) and Net Weight (NW), then recheck free of charge.",
                "检测到连续多行重量异常，请确认模板中毛重（GW）与净重（NW）对应的列并免费重新核对。"
              )}
            </p>

            {internalDocs.length > 1 && (
              <div className="text-xs">
                <label htmlFor="cal-doc-sel" className="mb-1 block font-semibold text-[var(--fg-2)]">
                  {t("Target document", "目标单据")}
                </label>
                <select
                  id="cal-doc-sel"
                  value={calibrateDocId}
                  onChange={(e) => setCalibrateDocId(e.target.value)}
                  className="tdg-input text-xs"
                >
                  {internalDocs.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.doc_type} · {d.original_filename}
                    </option>
                  ))}
                </select>
              </div>
            )}

            <div className="grid grid-cols-2 gap-3 text-xs">
              <div>
                <label htmlFor="cal-col-1" className="mb-1 block font-semibold text-[var(--fg-2)]">
                  {t("Current GW column", "当前识别的毛重列")}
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
                  {t("Current NW column", "当前识别的净重列")}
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

            {calibrationPreviewRows.length > 0 && (
              <div className="rounded border border-[var(--border-soft)] bg-[var(--bg)] p-2.5 text-[11px] space-y-1">
                <p className="font-semibold text-[var(--fg-2)]">
                  {t("Affected sample rows:", "受影响示例行：")}
                </p>
                {calibrationPreviewRows.map((rowF) => (
                  <p key={rowF.id} className="text-[var(--muted)] truncate">
                    • {getFindingSummary(rowF, locale)}
                  </p>
                ))}
              </div>
            )}

            {calErr && (
              <p role="alert" className="text-xs font-semibold text-[var(--danger)]">
                {calErr}
              </p>
            )}
            <div className="flex justify-end gap-2">
              <button
                type="button"
                disabled={calibrateBusy}
                onClick={() => {
                  setCalibrateOpen(false);
                  calibrateTriggerRef.current?.focus();
                }}
                className="tdg-btn text-xs"
              >
                {t("Cancel", "取消")}
              </button>
              <button
                type="button"
                disabled={calibrateBusy}
                onClick={() => void handleCalibrateSubmit()}
                data-testid="confirm-calibrate-btn"
                className="tdg-btn tdg-btn-primary text-xs"
              >
                {calibrateBusy
                  ? t("Rechecking...", "重新核对中...")
                  : t("Apply Mapping & Recheck", "应用映射并免费重核")}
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
          className={`fixed bottom-4 right-4 z-50 flex items-center gap-2 rounded-md border bg-[var(--surface)] px-4 py-2.5 text-xs font-semibold text-[var(--fg)] shadow-lg ${
            toast.kind === "error" ? "border-[var(--danger)]" : "border-[var(--accent)]"
          }`}
        >
          {toast.kind === "error" ? (
            <AlertCircle className="h-4 w-4 text-[var(--danger)]" aria-hidden="true" />
          ) : (
            <Check className="h-4 w-4 text-[var(--success)]" aria-hidden="true" />
          )}
          <span>{toast.msg}</span>
        </div>
      )}
    </AppShell>
  );
}
