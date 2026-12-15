"use client";

import React, { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Pencil, Plus, Search, Trash2, X } from "lucide-react";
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
  const [parties, setParties] = useState<MasterPartyDTO[]>([]);
  const [hsCodes, setHsCodes] = useState<MasterHsCodeDTO[]>([]);
  const [loading, setLoading] = useState(true);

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
  const [deleteTarget, setDeleteTarget] = useState<{ kind: "parties" | "hs"; id: string; label: string } | null>(null);
  const [deleting, setDeleting] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const q = search.trim() ? `?q=${encodeURIComponent(search.trim())}` : "";
      const [pRes, hRes] = await Promise.all([
        apiFetch<{ items: MasterPartyDTO[] }>(`/api/v1/masters/parties${q}`),
        apiFetch<{ items: MasterHsCodeDTO[] }>(`/api/v1/masters/hs-codes${q}`),
      ]);
      setParties(pRes.items);
      setHsCodes(hRes.items);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.push("/login?redirect=/masters");
      }
    } finally {
      setLoading(false);
    }
  }, [search, router]);

  useEffect(() => {
    const id = window.setTimeout(() => void loadAll(), 200);
    return () => window.clearTimeout(id);
  }, [loadAll]);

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
        setFormErr(t("Canonical name must be at least 2 characters", "抬头全称至少 2 个字符"));
        return;
      }
      if (partyName.length > 200) {
        setFormErr(t("Canonical name cannot exceed 200 characters", "抬头全称不超过 200 字符"));
        return;
      }
      if (hasDangerousHtml(partyName) || hasDangerousHtml(partyAddr)) {
        setFormErr(t("HTML tags (< or >) are not permitted", "禁止包含 < 或 > 危险 HTML 标签"));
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
        void loadAll();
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
        setFormErr(t("HTML tags (< or >) are not permitted", "描述禁止包含 < 或 > 标签"));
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
        void loadAll();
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
      void loadAll();
    } finally {
      setDeleting(false);
    }
  };

  return (
    <AppShell>
      <div className="mx-auto max-w-[1120px] p-6 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-[var(--fg)]">
              {t("Master Parties & HS Code Library", "客户抬头与高频 HS 编码库")}
            </h1>
            <p className="text-xs text-[var(--muted)]">
              {t(
                "Golden Shipper/Consignee/Notify baselines used by R24 to catch shared drift across CI and B/L. Protected from audit wipes.",
                "供 R24 审单基线对照的标准收发货人抬头与高频 HS 库；擦除历史单证原件时主数据永不被误删。"
              )}
            </p>
          </div>
          <button type="button" onClick={openCreateDrawer} data-testid="add-master-btn" className="tdg-btn tdg-btn-primary">
            <Plus className="h-4 w-4" aria-hidden="true" />
            <span>{tab === "parties" ? t("Add Master Party", "新增标准抬头") : t("Add HS Code", "新增 HS 编码")}</span>
          </button>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="inline-flex rounded-md border border-[var(--border)] bg-[var(--surface)] p-0.5" role="tablist">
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
              {t(`Master Parties (${parties.length})`, `标准抬头库（${parties.length}）`)}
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
              {t(`HS Codes (${hsCodes.length})`, `高频 HS 编码库（${hsCodes.length}）`)}
            </button>
          </div>

          <div className="relative w-full sm:w-64">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[var(--muted)]" aria-hidden="true" />
            <label htmlFor="masters-search" className="sr-only">
              {t("Search masters", "搜索主数据")}
            </label>
            <input
              id="masters-search"
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={t("Filter by company, address, or HS...", "搜索抬头、地址或 HS 编码...")}
              className="tdg-input pl-8 py-1.5 text-xs"
            />
          </div>
        </div>

        <div className="overflow-x-auto rounded-lg border border-[var(--border)] bg-[var(--surface)]">
          {tab === "parties" ? (
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-[var(--border)] bg-[var(--surface-warm)] text-[var(--fg-2)]">
                  <th className="px-4 py-2.5 font-semibold">{t("Role", "角色")}</th>
                  <th className="px-4 py-2.5 font-semibold">{t("Canonical Name", "标准抬头全称")}</th>
                  <th className="px-4 py-2.5 font-semibold">{t("Address", "地址")}</th>
                  <th className="px-4 py-2.5 font-semibold">{t("Source", "来源")}</th>
                  <th className="px-4 py-2.5 font-semibold text-right">{t("Actions", "操作")}</th>
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-8 text-center text-[var(--muted)]">{t("Loading...", "加载中...")}</td>
                  </tr>
                ) : parties.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-8 text-center text-[var(--muted)]">
                      {t("No master parties yet. Promote from an audit or click Add Master Party.", "暂无抬头主数据，可从审单台一键沉淀或点击右上角手工录入。")}
                    </td>
                  </tr>
                ) : (
                  parties.map((p) => (
                    <tr key={p.id} className="border-b border-[var(--border-soft)]">
                      <td className="px-4 py-3 font-mono-num font-semibold text-[var(--accent)]">{p.party_role}</td>
                      <td className="px-4 py-3 font-semibold text-[var(--fg)]">{p.canonical_name}</td>
                      <td className="px-4 py-3 text-[var(--fg-2)] max-w-[320px] truncate">{p.canonical_address || "—"}</td>
                      <td className="px-4 py-3">
                        <span className="rounded px-2 py-0.5 text-[11px] bg-[var(--surface-warm)] text-[var(--fg-2)]">
                          {p.source === "AUTO_PROMOTED" ? t("Audit Promoted", "审单自动沉淀") : t("Manual", "手工录入")}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-right space-x-1.5 whitespace-nowrap">
                        <button type="button" onClick={() => openEditParty(p)} className="tdg-btn py-1 px-2 text-[11px]">
                          <Pencil className="h-3 w-3" aria-hidden="true" />
                          <span>{t("Edit", "编辑")}</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => setDeleteTarget({ kind: "parties", id: p.id, label: p.canonical_name })}
                          className="tdg-btn tdg-btn-danger-outline py-1 px-2 text-[11px]"
                        >
                          <Trash2 className="h-3 w-3" aria-hidden="true" />
                          <span>{t("Delete", "删除")}</span>
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          ) : (
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-[var(--border)] bg-[var(--surface-warm)] text-[var(--fg-2)]">
                  <th className="px-4 py-2.5 font-semibold">{t("Normalized HS Code", "标准 HS 编码")}</th>
                  <th className="px-4 py-2.5 font-semibold">{t("Goods Description", "品名描述")}</th>
                  <th className="px-4 py-2.5 font-semibold">{t("Source", "来源")}</th>
                  <th className="px-4 py-2.5 font-semibold text-right">{t("Actions", "操作")}</th>
                </tr>
              </thead>
              <tbody>
                {hsCodes.length === 0 ? (
                  <tr>
                    <td colSpan={4} className="px-4 py-8 text-center text-[var(--muted)]">
                      {t("No HS codes saved yet.", "暂无 HS 编码记录。")}
                    </td>
                  </tr>
                ) : (
                  hsCodes.map((h) => (
                    <tr key={h.id} className="border-b border-[var(--border-soft)]">
                      <td className="px-4 py-3 font-mono-num font-bold text-[var(--accent)]">{h.hs_code}</td>
                      <td className="px-4 py-3 text-[var(--fg-2)]">{h.description || "—"}</td>
                      <td className="px-4 py-3">
                        <span className="rounded px-2 py-0.5 text-[11px] bg-[var(--surface-warm)] text-[var(--fg-2)]">
                          {h.source === "AUTO_PROMOTED" ? t("Audit Promoted", "审单自动沉淀") : t("Manual", "手工录入")}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-right space-x-1.5 whitespace-nowrap">
                        <button type="button" onClick={() => openEditHs(h)} className="tdg-btn py-1 px-2 text-[11px]">
                          <Pencil className="h-3 w-3" aria-hidden="true" />
                          <span>{t("Edit", "编辑")}</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => setDeleteTarget({ kind: "hs", id: h.id, label: h.hs_code })}
                          className="tdg-btn tdg-btn-danger-outline py-1 px-2 text-[11px]"
                        >
                          <Trash2 className="h-3 w-3" aria-hidden="true" />
                          <span>{t("Delete", "删除")}</span>
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          )}
        </div>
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
                      ? t("Edit Master Party", "编辑标准抬头")
                      : t("Add Master Party", "新增标准抬头")
                    : editingId
                      ? t("Edit HS Code", "编辑 HS 编码")
                      : t("Add HS Code", "新增高频 HS 编码")}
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
                        {t("Canonical Legal Name", "标准法定全称")}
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
                        {t("Canonical Address", "标准详细地址")}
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
                        {t("HS Code (6-10 digits; dots auto-normalized)", "HS 编码（去点后 6–10 位纯数字）")}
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
                {saving ? t("Saving...", "保存中...") : t("Save Record", "保存入库")}
              </button>
            </div>
          </div>
        </div>
      )}

      {discardConfirm && (
        <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/50 p-4">
          <div role="alertdialog" aria-modal="true" className="w-full max-w-sm rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 shadow-xl space-y-4">
            <h2 className="text-base font-bold">{t("Discard unsaved changes?", "放弃未保存的修改？")}</h2>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setDiscardConfirm(false)} className="tdg-btn tdg-btn-primary text-xs">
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
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={() => !deleting && setDeleteTarget(null)}>
          <div role="alertdialog" aria-modal="true" onClick={(e) => e.stopPropagation()} className="w-full max-w-md rounded-lg border border-[var(--danger)] bg-[var(--surface)] p-5 shadow-xl space-y-4">
            <h2 className="text-base font-bold text-[var(--danger)]">
              {t(`Delete "${deleteTarget.label}"?`, `确认删除「${deleteTarget.label}」？`)}
            </h2>
            <p className="text-xs text-[var(--fg-2)]">
              {t(
                "Deleting this master record does NOT break historical audits (their snapshots remain intact).",
                "删除此主数据不会影响历史已完成票次的只读快照展示。"
              )}
            </p>
            <div className="flex justify-end gap-2">
              <button type="button" disabled={deleting} onClick={() => setDeleteTarget(null)} className="tdg-btn text-xs">
                {t("Cancel", "取消")}
              </button>
              <button type="button" disabled={deleting} onClick={() => void handleConfirmDelete()} className="tdg-btn tdg-btn-danger text-xs">
                {deleting ? t("Deleting...", "删除中...") : t("Confirm Delete", "确认删除")}
              </button>
            </div>
          </div>
        </div>
      )}
    </AppShell>
  );
}
