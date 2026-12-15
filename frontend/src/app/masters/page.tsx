"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  AlertTriangle,
  CheckCircle2,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  X,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { apiFetch, ApiError } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { hasDangerousHtml, normalizeHsCode } from "@/lib/validators";
import type { MasterHsCodeDTO, MasterPartyDTO } from "@/lib/types";

export default function MastersPage() {
  const router = useRouter();
  const { t } = useI18n();

  const [tab, setTab] = useState<"parties" | "hs">("parties");
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [parties, setParties] = useState<MasterPartyDTO[]>([]);
  const [hsCodes, setHsCodes] = useState<MasterHsCodeDTO[]>([]);
  const [partiesLoaded, setPartiesLoaded] = useState(false);
  const [hsLoaded, setHsLoaded] = useState(false);
  const [expandedAddrIds, setExpandedAddrIds] = useState<Record<string, boolean>>({});
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  // Slide-over Drawer state
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [partyRole, setPartyRole] = useState<"SHIPPER" | "CONSIGNEE" | "NOTIFY">("CONSIGNEE");
  const [partyName, setPartyName] = useState("");
  const [partyAddr, setPartyAddr] = useState("");
  const [hsInput, setHsInput] = useState("");
  const [hsDesc, setHsDesc] = useState("");
  const [dirty, setDirty] = useState(false);
  const [discardConfirm, setDiscardConfirm] = useState(false);
  const [formErr, setFormErr] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  // Delete confirmation modal
  const [deleteTarget, setDeleteTarget] = useState<{
    kind: "parties" | "hs";
    id: string;
    label: string;
  } | null>(null);
  const [deleting, setDeleting] = useState(false);

  const reqSeqRef = useRef(0);

  // Debounce search query 200ms
  useEffect(() => {
    const id = window.setTimeout(() => setDebouncedSearch(search.trim()), 200);
    return () => window.clearTimeout(id);
  }, [search]);

  // Fetch ONLY the active tab (never firing two redundant requests per keystroke!)
  const loadActiveTab = useCallback(async () => {
    const mySeq = ++reqSeqRef.current;
    setLoading(true);
    setLoadError(null);
    try {
      const q = debouncedSearch ? `?q=${encodeURIComponent(debouncedSearch)}` : "";
      if (tab === "parties") {
        const pRes = await apiFetch<{ items: MasterPartyDTO[] }>(`/api/v1/masters/parties${q}`);
        if (mySeq === reqSeqRef.current) {
          setParties(pRes.items || []);
          setPartiesLoaded(true);
        }
      } else {
        const hRes = await apiFetch<{ items: MasterHsCodeDTO[] }>(`/api/v1/masters/hs-codes${q}`);
        if (mySeq === reqSeqRef.current) {
          setHsCodes(hRes.items || []);
          setHsLoaded(true);
        }
      }
    } catch (err) {
      if (mySeq !== reqSeqRef.current) return;
      if (err instanceof ApiError && err.status === 401) {
        router.push("/login?redirect=/masters");
        return;
      }
      setLoadError(
        err instanceof Error
          ? err.message
          : t("Could not load saved entries. Please retry.", "加载常用资料失败，请重试。")
      );
    } finally {
      if (mySeq === reqSeqRef.current) {
        setLoading(false);
      }
    }
  }, [tab, debouncedSearch, router, t]);

  useEffect(() => {
    void loadActiveTab();
  }, [loadActiveTab]);

  // Esc with dirty-form discard guard (C-UI-08 / A-A11Y-05)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (discardConfirm) {
        setDiscardConfirm(false);
      } else if (drawerOpen) {
        if (dirty) setDiscardConfirm(true);
        else setDrawerOpen(false);
      } else if (deleteTarget && !deleting) {
        setDeleteTarget(null);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [drawerOpen, dirty, discardConfirm, deleteTarget, deleting]);

  const openCreateDrawer = () => {
    setEditingId(null);
    setPartyRole("CONSIGNEE");
    setPartyName("");
    setPartyAddr("");
    setHsInput("");
    setHsDesc("");
    setDirty(false);
    setFormErr(null);
    setDrawerOpen(true);
  };

  const openEditParty = (p: MasterPartyDTO) => {
    setTab("parties");
    setEditingId(p.id);
    setPartyRole(p.party_role);
    setPartyName(p.canonical_name);
    setPartyAddr(p.canonical_address);
    setDirty(false);
    setFormErr(null);
    setDrawerOpen(true);
  };

  const openEditHs = (h: MasterHsCodeDTO) => {
    setTab("hs");
    setEditingId(h.id);
    setHsInput(h.hs_code);
    setHsDesc(h.description);
    setDirty(false);
    setFormErr(null);
    setDrawerOpen(true);
  };

  const handleSaveDrawer = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormErr(null);

    if (tab === "parties") {
      if (partyName.trim().length < 2) {
        setFormErr(t("Canonical name must be at least 2 characters", "公司全称至少 2 个字符"));
        return;
      }
      if (partyName.length > 200) {
        setFormErr(t("Canonical name cannot exceed 200 characters", "公司全称不超过 200 字符"));
        return;
      }
      if (hasDangerousHtml(partyName) || hasDangerousHtml(partyAddr)) {
        setFormErr(t("HTML tags (< or >) are not permitted", "禁止包含 < 或 > HTML 标签"));
        return;
      }
      setSaving(true);
      try {
        if (editingId) {
          await apiFetch(`/api/v1/masters/parties/${editingId}`, {
            method: "PATCH",
            body: JSON.stringify({
              party_role: partyRole,
              canonical_name: partyName.trim(),
              canonical_address: partyAddr.trim(),
            }),
          });
        } else {
          await apiFetch("/api/v1/masters/parties", {
            method: "POST",
            body: JSON.stringify({
              party_role: partyRole,
              canonical_name: partyName.trim(),
              canonical_address: partyAddr.trim(),
            }),
          });
        }
        setDrawerOpen(false);
        setDirty(false);
        void loadActiveTab();
      } catch (err) {
        setFormErr(err instanceof ApiError ? err.message : t("Save failed", "保存失败"));
      } finally {
        setSaving(false);
      }
    } else {
      const check = normalizeHsCode(hsInput);
      if (!check.valid) {
        setFormErr(t(check.error || "Invalid HS code", "HS 编码去点后必须为 6–10 位纯数字"));
        return;
      }
      if (hasDangerousHtml(hsDesc)) {
        setFormErr(t("HTML tags (< or >) are not permitted", "品名描述禁止包含 < 或 > 标签"));
        return;
      }
      setSaving(true);
      try {
        if (editingId) {
          await apiFetch(`/api/v1/masters/hs-codes/${editingId}`, {
            method: "PATCH",
            body: JSON.stringify({ hs_code: check.cleaned, description: hsDesc.trim() }),
          });
        } else {
          await apiFetch("/api/v1/masters/hs-codes", {
            method: "POST",
            body: JSON.stringify({ hs_code: check.cleaned, description: hsDesc.trim() }),
          });
        }
        setDrawerOpen(false);
        setDirty(false);
        void loadActiveTab();
      } catch (err) {
        setFormErr(err instanceof ApiError ? err.message : t("Save failed", "保存失败"));
      } finally {
        setSaving(false);
      }
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      const ep =
        deleteTarget.kind === "parties"
          ? `/api/v1/masters/parties/${deleteTarget.id}`
          : `/api/v1/masters/hs-codes/${deleteTarget.id}`;
      await apiFetch(ep, { method: "DELETE" });
      setDeleteTarget(null);
      void loadActiveTab();
    } finally {
      setDeleting(false);
    }
  };

  const isSearching = Boolean(debouncedSearch);

  return (
    <AppShell>
      <div className="mx-auto w-full max-w-[1120px] p-4 sm:p-6 space-y-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="max-w-2xl">
            <h1 className="text-2xl font-bold tracking-tight text-[var(--fg)]">
              {t("Saved Companies & HS Codes", "常用企业抬头与 HS 编码")}
            </h1>
            <p className="mt-1 text-xs text-[var(--muted)]">
              {t(
                "Saved Consignee baselines are checked automatically against your documents; Shipper and Notify details are stored for reference. Never removed when shipment originals are deleted.",
                "保存的收货人资料可在审单时自动对照核验，发货人与通知人资料供日常参考；删除历史单据原件时不会影响此处资料。"
              )}
            </p>
          </div>
          <button
            type="button"
            onClick={openCreateDrawer}
            data-testid="add-master-btn"
            className="tdg-btn tdg-btn-primary shrink-0"
          >
            <Plus className="h-4 w-4" aria-hidden="true" />
            <span>{tab === "parties" ? t("Add Company", "新增常用抬头") : t("Add HS Code", "新增 HS 编码")}</span>
          </button>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3">
          <div
            className="inline-flex rounded-md border border-[var(--border)] bg-[var(--surface)] p-0.5"
            role="tablist"
          >
            <button
              type="button"
              role="tab"
              aria-selected={tab === "parties"}
              data-testid="tab-parties"
              onClick={() => setTab("parties")}
              className={`rounded px-4 py-1.5 text-xs font-semibold ${
                tab === "parties" ? "bg-[var(--accent)] text-white" : "text-[var(--fg-2)]"
              }`}
            >
              {partiesLoaded
                ? t(`Saved Companies (${parties.length})`, `常用企业抬头（${parties.length}）`)
                : t("Saved Companies", "常用企业抬头")}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "hs"}
              data-testid="tab-hs"
              onClick={() => setTab("hs")}
              className={`rounded px-4 py-1.5 text-xs font-semibold ${
                tab === "hs" ? "bg-[var(--accent)] text-white" : "text-[var(--fg-2)]"
              }`}
            >
              {hsLoaded
                ? t(`HS Codes (${hsCodes.length})`, `常用 HS 编码（${hsCodes.length}）`)
                : t("HS Codes", "常用 HS 编码")}
            </button>
          </div>

          <div className="relative w-full sm:w-72">
            <Search
              className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[var(--muted)]"
              aria-hidden="true"
            />
            <label htmlFor="masters-search" className="sr-only">
              {t("Search saved companies or HS codes", "搜索企业抬头或 HS 编码")}
            </label>
            <input
              id="masters-search"
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={t("Search name, address, or HS...", "搜索公司名、地址或 HS 编码...")}
              className="tdg-input pl-8 py-1.5 text-xs"
            />
          </div>
        </div>

        {loadError ? (
          <div className="rounded-lg border border-[var(--danger)] bg-[var(--surface)] p-8 text-center space-y-3">
            <AlertTriangle className="mx-auto h-6 w-6 text-[var(--danger)]" aria-hidden="true" />
            <p className="text-sm font-semibold text-[var(--fg)]">{loadError}</p>
            <button
              type="button"
              onClick={() => void loadActiveTab()}
              className="tdg-btn tdg-btn-primary text-xs"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t("Retry", "重试加载")}</span>
            </button>
          </div>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-[var(--border)] bg-[var(--surface)]">
            {tab === "parties" ? (
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-[var(--border)] bg-[var(--surface-warm)] text-[var(--fg-2)]">
                    <th className="px-4 py-2.5 font-semibold">{t("Role", "角色")}</th>
                    <th className="px-4 py-2.5 font-semibold">{t("Company Name", "公司全称")}</th>
                    <th className="px-4 py-2.5 font-semibold">{t("Address", "地址")}</th>
                    <th className="px-4 py-2.5 font-semibold">{t("Status & Source", "状态与来源")}</th>
                    <th className="px-4 py-2.5 font-semibold text-right">{t("Actions", "操作")}</th>
                  </tr>
                </thead>
                <tbody>
                  {loading ? (
                    <tr>
                      <td colSpan={5} className="px-4 py-8 text-center text-[var(--muted)]">
                        {t("Loading saved companies...", "正在加载常用企业抬头...")}
                      </td>
                    </tr>
                  ) : parties.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="px-4 py-8 text-center space-y-2">
                        <p className="text-sm font-medium text-[var(--fg-2)]">
                          {isSearching
                            ? t(
                                `No matching companies for "${debouncedSearch}".`,
                                `未找到包含「${debouncedSearch}」的企业抬头。`
                              )
                            : t(
                                "No saved companies yet. Save details from a shipment review or click Add Company.",
                                "暂无常用企业抬头，可从审单工作台一键保存，或点击右上角手动添加。"
                              )}
                        </p>
                        {isSearching && (
                          <button
                            type="button"
                            onClick={() => setSearch("")}
                            className="tdg-btn text-xs"
                          >
                            {t("Clear search", "清空搜索")}
                          </button>
                        )}
                      </td>
                    </tr>
                  ) : (
                    parties.map((p) => {
                      const isVerified = p.verified ?? p.source === "MANUAL";
                      const sourceRef =
                        p.source_audit_ref || (p.source_audit_id ? p.source_audit_id.slice(0, 8) : null);
                      const isLongAddr = (p.canonical_address || "").length > 56;
                      const isExpanded = Boolean(expandedAddrIds[p.id]);
                      return (
                        <tr key={p.id} className="border-b border-[var(--border-soft)] align-top">
                          <td className="px-4 py-3 font-mono-num font-semibold text-[var(--accent)] whitespace-nowrap">
                            {p.party_role}
                          </td>
                          <td className="px-4 py-3 font-semibold text-[var(--fg)]">
                            {p.canonical_name}
                          </td>
                          <td className="px-4 py-3 text-[var(--fg-2)] max-w-[340px]">
                            {p.canonical_address ? (
                              <div className="space-y-0.5">
                                <p
                                  title={p.canonical_address}
                                  className={isExpanded ? "whitespace-normal break-words" : "truncate"}
                                >
                                  {p.canonical_address}
                                </p>
                                {isLongAddr && (
                                  <button
                                    type="button"
                                    onClick={() =>
                                      setExpandedAddrIds((prev) => ({ ...prev, [p.id]: !prev[p.id] }))
                                    }
                                    className="text-[11px] font-medium text-[var(--accent)] hover:underline"
                                  >
                                    {isExpanded ? t("Collapse", "收起") : t("Show full address", "展开完整地址")}
                                  </button>
                                )}
                              </div>
                            ) : (
                              "—"
                            )}
                          </td>
                          <td className="px-4 py-3 space-y-1 whitespace-nowrap">
                            <div className="flex flex-wrap items-center gap-1.5">
                              {isVerified ? (
                                <span className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold tdg-badge-success">
                                  <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                                  <span>{t("Verified", "已核验")}</span>
                                </span>
                              ) : (
                                <span className="rounded-full px-2 py-0.5 text-[11px] font-semibold tdg-badge-muted">
                                  {t("Saved from shipment", "审单沉淀")}
                                </span>
                              )}
                            </div>
                            {sourceRef && (
                              <div className="text-[11px] font-mono-num text-[var(--muted)]">
                                {t("Ref:", "来源：")} {sourceRef}
                              </div>
                            )}
                          </td>
                          <td className="px-4 py-3 text-right space-x-1.5 whitespace-nowrap">
                            <button
                              type="button"
                              onClick={() => openEditParty(p)}
                              className="tdg-btn py-1 px-2 text-[11px]"
                            >
                              <Pencil className="h-3 w-3" aria-hidden="true" />
                              <span>{t("Edit", "编辑")}</span>
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                setDeleteTarget({ kind: "parties", id: p.id, label: p.canonical_name })
                              }
                              className="tdg-btn tdg-btn-danger-outline py-1 px-2 text-[11px]"
                            >
                              <Trash2 className="h-3 w-3" aria-hidden="true" />
                              <span>{t("Delete", "删除")}</span>
                            </button>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            ) : (
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-[var(--border)] bg-[var(--surface-warm)] text-[var(--fg-2)]">
                    <th className="px-4 py-2.5 font-semibold">{t("HS Code", "HS 编码")}</th>
                    <th className="px-4 py-2.5 font-semibold">{t("Goods Description", "品名描述")}</th>
                    <th className="px-4 py-2.5 font-semibold">{t("Status & Source", "状态与来源")}</th>
                    <th className="px-4 py-2.5 font-semibold text-right">{t("Actions", "操作")}</th>
                  </tr>
                </thead>
                <tbody>
                  {loading ? (
                    <tr>
                      <td colSpan={4} className="px-4 py-8 text-center text-[var(--muted)]">
                        {t("Loading HS codes...", "正在加载常用 HS 编码...")}
                      </td>
                    </tr>
                  ) : hsCodes.length === 0 ? (
                    <tr>
                      <td colSpan={4} className="px-4 py-8 text-center space-y-2">
                        <p className="text-sm font-medium text-[var(--fg-2)]">
                          {isSearching
                            ? t(
                                `No matching HS codes for "${debouncedSearch}".`,
                                `未找到包含「${debouncedSearch}」的 HS 编码。`
                              )
                            : t("No HS codes saved yet.", "暂无常用 HS 编码记录。")}
                        </p>
                        {isSearching && (
                          <button
                            type="button"
                            onClick={() => setSearch("")}
                            className="tdg-btn text-xs"
                          >
                            {t("Clear search", "清空搜索")}
                          </button>
                        )}
                      </td>
                    </tr>
                  ) : (
                    hsCodes.map((h) => {
                      const isVerified = h.verified ?? h.source === "MANUAL";
                      const sourceRef =
                        h.source_audit_ref || (h.source_audit_id ? h.source_audit_id.slice(0, 8) : null);
                      return (
                        <tr key={h.id} className="border-b border-[var(--border-soft)]">
                          <td className="px-4 py-3 font-mono-num font-bold text-[var(--accent)]">
                            {h.hs_code}
                          </td>
                          <td className="px-4 py-3 text-[var(--fg-2)]">{h.description || "—"}</td>
                          <td className="px-4 py-3 space-y-1 whitespace-nowrap">
                            <div>
                              {isVerified ? (
                                <span className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold tdg-badge-success">
                                  <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                                  <span>{t("Verified", "已核验")}</span>
                                </span>
                              ) : (
                                <span className="rounded-full px-2 py-0.5 text-[11px] font-semibold tdg-badge-muted">
                                  {t("Saved from shipment", "审单沉淀")}
                                </span>
                              )}
                            </div>
                            {sourceRef && (
                              <div className="text-[11px] font-mono-num text-[var(--muted)]">
                                {t("Ref:", "来源：")} {sourceRef}
                              </div>
                            )}
                          </td>
                          <td className="px-4 py-3 text-right space-x-1.5 whitespace-nowrap">
                            <button
                              type="button"
                              onClick={() => openEditHs(h)}
                              className="tdg-btn py-1 px-2 text-[11px]"
                            >
                              <Pencil className="h-3 w-3" aria-hidden="true" />
                              <span>{t("Edit", "编辑")}</span>
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                setDeleteTarget({ kind: "hs", id: h.id, label: h.hs_code })
                              }
                              className="tdg-btn tdg-btn-danger-outline py-1 px-2 text-[11px]"
                            >
                              <Trash2 className="h-3 w-3" aria-hidden="true" />
                              <span>{t("Delete", "删除")}</span>
                            </button>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            )}
          </div>
        )}
      </div>

      {/* Right Slide-Over Drawer */}
      {drawerOpen && (
        <div
          className="fixed inset-0 z-50 flex justify-end bg-black/40"
          onClick={() => (dirty ? setDiscardConfirm(true) : setDrawerOpen(false))}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="drawer-title"
            onClick={(e) => e.stopPropagation()}
            className="tdg-drawer-panel h-full w-full max-w-md border-l border-[var(--border)] bg-[var(--surface)] p-6 shadow-xl flex flex-col justify-between"
          >
            <div className="space-y-4">
              <div className="flex items-center justify-between border-b border-[var(--border-soft)] pb-3">
                <h2 id="drawer-title" className="text-base font-bold text-[var(--fg)]">
                  {tab === "parties"
                    ? editingId
                      ? t("Edit Saved Company", "编辑常用企业抬头")
                      : t("Add Saved Company", "新增常用企业抬头")
                    : editingId
                      ? t("Edit HS Code", "编辑 HS 编码")
                      : t("Add HS Code", "新增常用 HS 编码")}
                </h2>
                <button
                  type="button"
                  aria-label={t("Close drawer", "关闭抽屉")}
                  onClick={() => (dirty ? setDiscardConfirm(true) : setDrawerOpen(false))}
                  className="tdg-btn p-1"
                >
                  <X className="h-4 w-4" aria-hidden="true" />
                </button>
              </div>

              <form id="master-drawer-form" onSubmit={handleSaveDrawer} className="space-y-3.5 text-xs">
                {tab === "parties" ? (
                  <>
                    <div>
                      <label htmlFor="mp-role" className="mb-1 block font-semibold text-[var(--fg-2)]">
                        {t("Party Role", "主体角色")}
                      </label>
                      <select
                        id="mp-role"
                        value={partyRole}
                        onChange={(e) => {
                          setPartyRole(e.target.value as "SHIPPER" | "CONSIGNEE" | "NOTIFY");
                          setDirty(true);
                        }}
                        className="tdg-input text-xs"
                      >
                        <option value="CONSIGNEE">CONSIGNEE ({t("Buyer / Consignee", "收货人")})</option>
                        <option value="SHIPPER">SHIPPER ({t("Exporter / Shipper", "发货人")})</option>
                        <option value="NOTIFY">NOTIFY ({t("Notify Party", "通知人")})</option>
                      </select>
                    </div>
                    <div>
                      <label htmlFor="mp-name" className="mb-1 block font-semibold text-[var(--fg-2)]">
                        {t("Canonical Legal Name", "企业法定全称")}
                      </label>
                      <input
                        id="mp-name"
                        type="text"
                        value={partyName}
                        onChange={(e) => {
                          setPartyName(e.target.value);
                          setDirty(true);
                        }}
                        aria-invalid={formErr ? "true" : "false"}
                        className="tdg-input text-xs"
                      />
                    </div>
                    <div>
                      <label htmlFor="mp-addr" className="mb-1 block font-semibold text-[var(--fg-2)]">
                        {t("Address", "企业详细地址")}
                      </label>
                      <textarea
                        id="mp-addr"
                        rows={3}
                        value={partyAddr}
                        onChange={(e) => {
                          setPartyAddr(e.target.value);
                          setDirty(true);
                        }}
                        className="tdg-input text-xs"
                      />
                    </div>
                  </>
                ) : (
                  <>
                    <div>
                      <label htmlFor="hs-code" className="mb-1 block font-semibold text-[var(--fg-2)]">
                        {t("HS Code (6–10 digits; dots auto-removed)", "HS 编码（去点后 6–10 位纯数字）")}
                      </label>
                      <input
                        id="hs-code"
                        type="text"
                        value={hsInput}
                        onChange={(e) => {
                          setHsInput(e.target.value);
                          setDirty(true);
                        }}
                        placeholder="8504.40.99"
                        aria-invalid={formErr ? "true" : "false"}
                        className="tdg-input text-xs font-mono-num"
                      />
                    </div>
                    <div>
                      <label htmlFor="hs-desc" className="mb-1 block font-semibold text-[var(--fg-2)]">
                        {t("Goods Description", "标准品名描述")}
                      </label>
                      <input
                        id="hs-desc"
                        type="text"
                        value={hsDesc}
                        onChange={(e) => {
                          setHsDesc(e.target.value);
                          setDirty(true);
                        }}
                        className="tdg-input text-xs"
                      />
                    </div>
                  </>
                )}

                {formErr && (
                  <p role="alert" className="font-semibold text-[var(--danger)]">
                    {formErr}
                  </p>
                )}
              </form>
            </div>

            <div className="flex justify-end gap-2 border-t border-[var(--border-soft)] pt-4">
              <button
                type="button"
                onClick={() => (dirty ? setDiscardConfirm(true) : setDrawerOpen(false))}
                className="tdg-btn text-xs"
              >
                {t("Cancel", "取消")}
              </button>
              <button
                type="submit"
                form="master-drawer-form"
                disabled={saving}
                data-testid="save-master-btn"
                className="tdg-btn tdg-btn-primary text-xs"
              >
                {saving ? t("Saving...", "保存中...") : t("Save Record", "保存资料")}
              </button>
            </div>
          </div>
        </div>
      )}

      {discardConfirm && (
        <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/50 p-4">
          <div
            role="alertdialog"
            aria-modal="true"
            className="w-full max-w-sm rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 shadow-xl space-y-4"
          >
            <h2 className="text-base font-bold">{t("Discard unsaved changes?", "放弃未保存的修改？")}</h2>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setDiscardConfirm(false)}
                className="tdg-btn tdg-btn-primary text-xs"
              >
                {t("Keep Editing", "继续编辑")}
              </button>
              <button
                type="button"
                onClick={() => {
                  setDiscardConfirm(false);
                  setDrawerOpen(false);
                  setDirty(false);
                }}
                className="tdg-btn text-xs"
              >
                {t("Discard", "放弃修改")}
              </button>
            </div>
          </div>
        </div>
      )}

      {deleteTarget && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
          onClick={() => !deleting && setDeleteTarget(null)}
        >
          <div
            role="alertdialog"
            aria-modal="true"
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md rounded-lg border border-[var(--danger)] bg-[var(--surface)] p-5 shadow-xl space-y-4"
          >
            <h2 className="text-base font-bold text-[var(--danger)]">
              {t(`Delete "${deleteTarget.label}"?`, `确认删除「${deleteTarget.label}」？`)}
            </h2>
            <p className="text-xs text-[var(--fg-2)]">
              {t(
                "Deleting this saved entry does not alter completed historical shipment checks.",
                "删除此常用资料不会影响已完成的历史审单快照。"
              )}
            </p>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                disabled={deleting}
                onClick={() => setDeleteTarget(null)}
                className="tdg-btn text-xs"
              >
                {t("Cancel", "取消")}
              </button>
              <button
                type="button"
                disabled={deleting}
                onClick={() => void handleConfirmDelete()}
                className="tdg-btn tdg-btn-danger text-xs"
              >
                {deleting ? t("Deleting...", "删除中...") : t("Confirm Delete", "确认删除")}
              </button>
            </div>
          </div>
        </div>
      )}
    </AppShell>
  );
}
