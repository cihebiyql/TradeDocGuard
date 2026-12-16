import React from "react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within, act } from "@testing-library/react";

// Stable Next.js navigation mock (mirrors real Next.js App Router stable router instance)
const mockPush = vi.fn();
const mockReplace = vi.fn();
const mockRouter = {
  push: mockPush,
  replace: mockReplace,
  back: vi.fn(),
  refresh: vi.fn(),
};
let mockPathname = "/audits";
let mockSearchParams = new URLSearchParams();

vi.mock("next/navigation", () => ({
  useRouter: () => mockRouter,
  usePathname: () => mockPathname,
  useSearchParams: () => mockSearchParams,
  useParams: () => ({ id: "aud_test_1", token: "tok_demo_1" }),
}));

import { I18nProvider } from "@/lib/i18n";
import { AuthProvider } from "@/lib/authContext";
import { draftKey, loadDraft, saveDraft } from "@/lib/api";
import { AppShell } from "@/components/AppShell";
import { ReauthModal } from "@/components/ReauthModal";
import { AuditWorkbench } from "@/components/AuditWorkbench";
import { PdfEvidenceViewer } from "@/components/PdfEvidenceViewer";
import { ImageEvidenceViewer } from "@/components/ImageEvidenceViewer";
import { ExcelEvidenceViewer } from "@/components/ExcelEvidenceViewer";
import LandingPage from "@/app/page";
import LoginPage from "@/app/login/page";
import BossPayPublicPage from "@/app/pay/[token]/page";
import AuditsListPage from "@/app/audits/page";
import NewAuditPage from "@/app/audits/new/page";
import MastersPage from "@/app/masters/page";
import SettingsPage from "@/app/settings/page";
import {
  normalizeHsCode,
  parsePageRange,
  checkRangesOverlap,
  projectPdfNormRect,
  sanitizeRedirectPath,
  validateCnTaxId,
  validatePassword,
  hasDangerousHtml,
} from "@/lib/validators";
import type { AuditDetailDTO, QuotaSettingsDTO, RuleFindingDTO, UserDTO } from "@/lib/types";

function jsonResp(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function makeUser(overrides: Partial<UserDTO> = {}): UserDTO {
  return {
    id: "usr_1",
    email: "ops@exporter.test",
    role: "ADMIN",
    locale: "en",
    workspace: {
      id: "ws_1",
      name: "OceanTrade Co.",
      billing_region: "INTL_USD",
      plan_tier: "EXPORTER",
      retention_days: 7,
    },
    ...overrides,
  };
}

function makeQuota(overrides: Partial<QuotaSettingsDTO> = {}): QuotaSettingsDTO {
  return {
    workspace_id: "ws_1",
    workspace_name: "OceanTrade Co.",
    role: "ADMIN",
    billing_region: "INTL_USD",
    currency: "USD",
    plan_tier: "EXPORTER",
    retention_days: 7,
    period_ym: "2026-12",
    audits_used: 1,
    audits_limit: 30,
    effective_audit_cap: 33,
    usage_pct: 3.3,
    in_elastic_buffer: false,
    quota_exhausted: false,
    l2_pages_used: 0,
    l2_pages_limit: 30,
    seats_limit: 2,
    checkout_mode: "reservation",
    l2_available: false,
    plans: [
      { tier: "FREE", plan_code: "FREE_USD", currency: "USD", monthly_price: 0, audits_limit: 10, l2_pages_limit: 10, seats_limit: 1 },
      { tier: "EXPORTER", plan_code: "EXPORTER_USD", currency: "USD", monthly_price: 9, audits_limit: 30, l2_pages_limit: 30, seats_limit: 2 },
      { tier: "FORWARDER", plan_code: "FORWARDER_USD", currency: "USD", monthly_price: 29, audits_limit: 150, l2_pages_limit: 150, seats_limit: 5 },
      { tier: "ENTERPRISE", plan_code: "ENTERPRISE_USD", currency: "USD", monthly_price: 99, audits_limit: 500, l2_pages_limit: 500, seats_limit: 20 },
    ],
    ...overrides,
  };
}

function makeSampleAudit(overrides: Partial<AuditDetailDTO> = {}): AuditDetailDTO {
  const f1: RuleFindingDTO = {
    id: "f_r01",
    rule_id: "R01",
    category: "ARITHMETIC",
    severity: "P0",
    status: "OPEN",
    title_key: "R01_LINE_ARITHMETIC",
    waivable: false,
    requires_human_review: false,
    source_doc_types: ["CI"],
    anchors_json: [{ kind: "pdf_rect", page: 2, x0: 0.1, y0: 0.2, x1: 0.8, y1: 0.26 }],
    detail_json: { summary: "Line 1 amount $1050.00 != qty 10 * unit_price $100.00 (diff +$50.00)" },
  };
  const f2: RuleFindingDTO = {
    id: "f_r09",
    rule_id: "R09",
    category: "PHYSICAL",
    severity: "P0",
    status: "OPEN",
    title_key: "R09_NET_WEIGHT_EXCEEDS_GROSS",
    waivable: false,
    requires_human_review: false,
    source_doc_types: ["PL"],
    anchors_json: [{ kind: "excel_cell", sheet: "PackingList", row: 14, col: 7 }],
    detail_json: { summary: "Net weight 420.50 kg exceeds gross weight 410.00 kg" },
  };
  const f3: RuleFindingDTO = {
    id: "f_r14",
    rule_id: "R14",
    category: "CROSS_DOC",
    severity: "P0",
    status: "OPEN",
    title_key: "R14_CROSS_DOC_CARTONS_MISMATCH",
    waivable: false,
    requires_human_review: false,
    source_doc_types: ["BL"],
    anchors_json: [{ kind: "pdf_rect", page: 1, x0: 0.15, y0: 0.5, x1: 0.75, y1: 0.56 }],
    detail_json: {
      summary: "Cartons mismatch: CI/PL 120 CTNS vs Draft B/L 122 CTNS",
      diff_segments: [{ op: "replace", a: "<script>window.__xss=1</script>Pvt Ltd", b: "Private Limited" }],
    },
  };
  const f4: RuleFindingDTO = {
    id: "f_r27",
    rule_id: "R27",
    category: "DATE_LOGIC",
    severity: "P1",
    status: "OPEN",
    title_key: "R27_INVOICE_DATE_AFTER_BL",
    waivable: true,
    requires_human_review: false,
    source_doc_types: ["CI", "BL"],
    anchors_json: [{ kind: "pdf_rect", page: 1, x0: 0.2, y0: 0.15, x1: 0.5, y1: 0.2 }],
    detail_json: { summary: "Invoice date 2026-06-20 later than B/L date 2026-06-18 (waivable)" },
  };

  return {
    id: "aud_002",
    is_demo: false,
    readonly: false,
    reference_no: "INV-2026-002",
    buyer_name: "Apex Global Imports Ltd",
    trade_mode: "TT",
    lc_tolerance_pct: "0",
    status: "AUDITED_FAIL",
    revision: 3,
    summary: {
      buyer_name: "Apex Global Imports Ltd",
      overall_status: "FAIL",
      p0_count: 3,
      p1_count: 1,
      pass_count: 23,
      skipped_count: 3,
      doc_count: 3,
    },
    created_at: "2026-12-15T08:00:00Z",
    expires_at: "2026-12-22T08:00:00Z",
    wiped_at: null,
    documents: [
      {
        id: "doc_ci",
        doc_type: "CI",
        original_filename: "CI_2026_002.pdf",
        page_count: 2,
        parse_tier: "L1",
        gate_status: "PASSED_L1",
        gate_error_code: null,
        is_external_readonly: false,
        sheet_names: [],
        sheet_selector: null,
        page_range: null,
        sha256_hash: "a".repeat(64),
      },
      {
        id: "doc_pl",
        doc_type: "PL",
        original_filename: "PL_2026_002.xlsx",
        page_count: 1,
        parse_tier: "L1",
        gate_status: "PASSED_L1",
        gate_error_code: null,
        is_external_readonly: false,
        sheet_names: ["PackingList"],
        sheet_selector: "PackingList",
        page_range: null,
        sha256_hash: "b".repeat(64),
      },
      {
        id: "doc_bl",
        doc_type: "BL",
        original_filename: "Draft_BL_2026_002.pdf",
        page_count: 1,
        parse_tier: "L1",
        gate_status: "PASSED_L1",
        gate_error_code: null,
        is_external_readonly: true,
        sheet_names: [],
        sheet_selector: null,
        page_range: null,
        sha256_hash: "c".repeat(64),
      },
    ],
    findings: [f1, f2, f3, f4],
    groups: [
      { rule_id: "R01", collapsed: false, hit_count: 1, hint_key: null, children: [f1] },
      { rule_id: "R09", collapsed: false, hit_count: 1, hint_key: null, children: [f2] },
      { rule_id: "R14", collapsed: false, hit_count: 1, hint_key: null, children: [f3] },
      { rule_id: "R27", collapsed: false, hit_count: 1, hint_key: null, children: [f4] },
    ],
    wipe_receipt: null,
    ...overrides,
  };
}

function wrapProviders(ui: React.ReactNode, initialLocale: "en" | "zh-CN" = "en") {
  return (
    <I18nProvider initialLocale={initialLocale}>
      <AuthProvider>{ui}</AuthProvider>
    </I18nProvider>
  );
}

beforeEach(() => {
  mockPush.mockReset();
  mockReplace.mockReset();
  mockPathname = "/audits";
  mockSearchParams = new URLSearchParams();
  window.localStorage.clear();
  window.sessionStorage.clear();
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("TradeDocGuard Component TDD Contract (C-UI-01 ~ C-UI-24)", () => {
  it("C-UI-01: UI locale toggle (EN/中文) is strictly decoupled from workspace billing currency & updates <html lang>", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) return jsonResp({ user: makeUser() });
      if (url.includes("/api/v1/settings/quota")) return jsonResp(makeQuota({ billing_region: "INTL_USD", currency: "USD" }));
      if (url.includes("/api/v1/settings/wipe-logs")) return jsonResp({ total: 0, items: [] });
      if (url.includes("/api/v1/auth/locale")) return jsonResp({ ok: true });
      return jsonResp({});
    });

    render(wrapProviders(<SettingsPage />));
    await waitFor(() => expect(screen.getByTestId("settings-plans-grid")).toBeInTheDocument());

    const searchInput = screen.getByRole("searchbox");
    fireEvent.change(searchInput, { target: { value: "AUD-2026" } });

    expect(screen.getByTestId("settings-plans-grid")).toHaveTextContent("$9");
    expect(screen.getByTestId("settings-plans-grid")).toHaveTextContent("$29");
    expect(document.documentElement.lang).toBe("en");

    // Toggle UI to Chinese -> pricing MUST STAY USD ($9 / $29) and search input MUST persist
    fireEvent.click(screen.getByTestId("topbar-locale-btn"));
    await waitFor(() => expect(document.documentElement.lang).toBe("zh-CN"));
    expect(screen.getByTestId("settings-plans-grid")).toHaveTextContent("$9");
    expect(screen.getByTestId("settings-plans-grid")).not.toHaveTextContent("¥29");
    expect((searchInput as HTMLInputElement).value).toBe("AUD-2026");
    expect(fetchMock).toHaveBeenCalled();
  });

  it("C-UI-02: 401 ReauthModal blocks Esc & backdrop close, shows inline error on wrong pw, and succeeds on valid pw", async () => {
    const onSuccess = vi.fn();
    const onAbandon = vi.fn();
    let attempt = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => {
      attempt += 1;
      if (attempt === 1) return jsonResp({ detail: "Invalid credentials" }, 401);
      return jsonResp({ user: makeUser() }, 200);
    });

    render(
      <I18nProvider initialLocale="en">
        <ReauthModal email="ops@exporter.test" onSuccess={onSuccess} onAbandonSwitch={onAbandon} />
      </I18nProvider>
    );

    const dialog = screen.getByRole("alertdialog");
    expect(dialog).toHaveAttribute("aria-modal", "true");

    // Esc MUST NOT close modal
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();

    const pwInput = screen.getByLabelText("Password");
    fireEvent.change(pwInput, { target: { value: "WrongPass1" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign In & Continue" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(/Incorrect password/i));
    expect(pwInput).toHaveAttribute("aria-invalid", "true");

    fireEvent.change(pwInput, { target: { value: "Trade2026" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign In & Continue" }));
    await waitFor(() => expect(onSuccess).toHaveBeenCalledTimes(1));

    fireEvent.click(screen.getByRole("button", { name: "Abandon Draft & Switch Account" }));
    expect(onAbandon).toHaveBeenCalledTimes(1);
  });

  it("C-UI-03: AppShell auto-collapses sidebar to 56px on /audits/[id] and restores 220px on /masters", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) return jsonResp({ user: makeUser() });
      if (url.includes("/api/v1/settings/quota")) return jsonResp(makeQuota());
      return jsonResp({});
    });

    mockPathname = "/audits/aud_002";
    const { rerender } = render(wrapProviders(<AppShell><div>Workbench</div></AppShell>));
    const sidebar = screen.getByTestId("app-sidebar");
    expect(sidebar).toHaveAttribute("data-collapsed", "true");
    expect(sidebar.style.width).toBe("56px");
    expect(screen.getByRole("link", { name: "Audit Tasks" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Master Parties & HS" })).toBeInTheDocument();

    mockPathname = "/masters";
    rerender(wrapProviders(<AppShell><div>Masters</div></AppShell>));
    expect(screen.getByTestId("app-sidebar")).toHaveAttribute("data-collapsed", "false");
    expect(screen.getByTestId("app-sidebar").style.width).toBe("220px");
  });

  it("C-UI-04: Landing page has zero <input type=file>, defaults to 6 core checks with expand-to-30 toggle, exact 8/5/9/4/4 category filtering, and clean USD/CNY pricing toggle", () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => jsonResp({ detail: "unauth" }, 401));
    render(wrapProviders(<LandingPage />));
    expect(document.querySelector('input[type="file"]')).toBeNull();

    // Collapsed by default on ALL -> 6 core rules covering all 5 categories
    const grid = screen.getByTestId("rules-matrix-grid");
    expect(grid.children.length).toBe(6);
    for (const id of ["R01", "R09", "R14", "R15", "R24", "R28"]) {
      expect(screen.getByTestId(`rule-item-${id}`)).toBeInTheDocument();
    }

    // Expand all 30 checks, then collapse back to 6
    const toggleBtn = screen.getByTestId("toggle-all-rules-btn");
    expect(toggleBtn).toHaveTextContent("Show all 30 checks (24 more)");
    fireEvent.click(toggleBtn);
    expect(screen.getByTestId("rules-matrix-grid").children.length).toBe(30);
    expect(toggleBtn).toHaveTextContent("Show fewer checks");
    fireEvent.click(toggleBtn);
    expect(screen.getByTestId("rules-matrix-grid").children.length).toBe(6);

    // Category tabs show all rules in each category without collapsing
    fireEvent.click(screen.getByTestId("rule-filter-ARITHMETIC"));
    expect(screen.getByTestId("rules-matrix-grid").children.length).toBe(8);
    expect(screen.queryByTestId("toggle-all-rules-btn")).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId("rule-filter-PHYSICAL"));
    expect(screen.getByTestId("rules-matrix-grid").children.length).toBe(5);
    fireEvent.click(screen.getByTestId("rule-filter-CROSS_DOC"));
    expect(screen.getByTestId("rules-matrix-grid").children.length).toBe(9);
    fireEvent.click(screen.getByTestId("rule-filter-ENTITY_DIFF"));
    expect(screen.getByTestId("rules-matrix-grid").children.length).toBe(4);
    fireEvent.click(screen.getByTestId("rule-filter-DATE_LOGIC"));
    expect(screen.getByTestId("rules-matrix-grid").children.length).toBe(4);
    fireEvent.click(screen.getByTestId("rule-filter-ALL"));
    expect(screen.getByTestId("rules-matrix-grid").children.length).toBe(6);
    fireEvent.click(screen.getByTestId("toggle-all-rules-btn"));
    expect(screen.getByTestId("rules-matrix-grid").children.length).toBe(30);
  });

  it("C-UI-05: Login/Register preserves email across tabs, validates weak password/terms, routes ?from=demo & sanitizes open redirect", async () => {
    expect(sanitizeRedirectPath("https://evil.example/phish")).toBe("/audits");
    expect(sanitizeRedirectPath("//evil.example")).toBe("/audits");
    expect(sanitizeRedirectPath("/masters")).toBe("/masters");
    expect(validatePassword("1234567")).not.toBeNull();
    expect(validatePassword("Trade2026")).toBeNull();

    mockSearchParams = new URLSearchParams("from=demo");
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) return jsonResp({ detail: "unauth" }, 401);
      if (url.includes("/api/v1/auth/register")) {
        return jsonResp({ user: makeUser(), redirect: "/audits/new" }, 201);
      }
      return jsonResp({});
    });

    render(wrapProviders(<LoginPage />));
    expect(screen.getByTestId("demo-return-banner")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Work Email"), { target: { value: "ops@export.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "1234567" } });
    fireEvent.click(screen.getByTestId("auth-submit-btn"));
    expect(fetchMock.mock.calls.some((c) => String(c[0]).includes("/register"))).toBe(false);

    fireEvent.click(screen.getByTestId("tab-login"));
    expect((screen.getByLabelText("Work Email") as HTMLInputElement).value).toBe("ops@export.com");
    expect((screen.getByLabelText("Password") as HTMLInputElement).value).toBe("");

    fireEvent.click(screen.getByTestId("tab-register"));
    fireEvent.change(screen.getByLabelText("Company name"), { target: { value: "Demo Trade Co" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "Trade2026" } });
    fireEvent.change(screen.getByLabelText("Confirm Password"), { target: { value: "Trade2026" } });
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByTestId("auth-submit-btn"));

    await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/audits/new"));
  });

  it("C-UI-06 & C-UI-07: Audits list distinguishes zero-workspace vs filter-empty & quota exhaustion modal", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) return jsonResp({ user: makeUser() });
      if (url.includes("/api/v1/settings/quota")) {
        return jsonResp(makeQuota({ audits_used: 2, audits_limit: 2, effective_audit_cap: 2, quota_exhausted: true }));
      }
      if (url.includes("/api/v1/audits")) {
        return jsonResp({ total: 0, page: 1, page_size: 20, status_counts: { ALL: 0 }, items: [] });
      }
      return jsonResp({});
    });

    render(wrapProviders(<AuditsListPage />));
    await waitFor(() => expect(screen.getByTestId("zero-workspace-empty")).toBeInTheDocument());

    fireEvent.click(screen.getByTestId("new-audit-btn"));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(mockPush).not.toHaveBeenCalledWith("/audits/new");
  });

  it("C-UI-07b: Audits table renders strictly 1 status badge per row and row wipe click stops propagation", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) return jsonResp({ user: makeUser() });
      if (url.includes("/api/v1/settings/quota")) return jsonResp(makeQuota());
      if (url.includes("/api/v1/audits")) {
        return jsonResp({
          total: 1,
          page: 1,
          page_size: 20,
          status_counts: { ALL: 1, AUDITED_FAIL: 1 },
          items: [
            {
              id: "aud_100",
              reference_no: "INV-100",
              buyer_name: "Global Buyer",
              trade_mode: "TT",
              status: "AUDITED_FAIL",
              p0_count: 3,
              p1_count: 1,
              pass_count: 20,
              doc_count: 3,
              created_at: "2026-12-15T00:00:00Z",
              expires_at: "2026-12-22T00:00:00Z",
              wiped_at: null,
            },
          ],
        });
      }
      return jsonResp({});
    });

    render(wrapProviders(<AuditsListPage />));
    await waitFor(() => expect(screen.getByTestId("audits-table")).toBeInTheDocument());
    const row = screen.getByTestId("audit-row-aud_100");
    expect(within(row).getAllByTestId("status-badge")).toHaveLength(1);

    fireEvent.click(within(row).getByRole("button", { name: /Delete originals|Wipe/i }));
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
    expect(mockPush).not.toHaveBeenCalled();
  });

  it("C-UI-08: Masters HS 6-10 normalization, dangerous HTML rejection & dirty Esc guard", async () => {
    expect(normalizeHsCode("8504.40.9990")).toEqual({ valid: true, cleaned: "8504409990" });
    expect(normalizeHsCode("85044").valid).toBe(false);
    expect(normalizeHsCode("85044099901").valid).toBe(false);
    expect(normalizeHsCode("8504A0").valid).toBe(false);
    expect(hasDangerousHtml("<script>alert(1)</script>")).toBe(true);

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) return jsonResp({ user: makeUser() });
      if (url.includes("/api/v1/settings/quota")) return jsonResp(makeQuota());
      if (url.includes("/api/v1/masters/parties")) return jsonResp({ total: 0, page: 1, page_size: 20, items: [] });
      if (url.includes("/api/v1/masters/hs-codes")) return jsonResp({ total: 0, page: 1, page_size: 20, items: [] });
      return jsonResp({});
    });

    render(wrapProviders(<MastersPage />));
    await waitFor(() => expect(screen.getByTestId("add-master-btn")).toBeInTheDocument());

    fireEvent.click(screen.getByTestId("add-master-btn"));
    fireEvent.change(screen.getByLabelText("Canonical Legal Name"), { target: { value: "<b>BadCo</b>" } });
    fireEvent.click(screen.getByTestId("save-master-btn"));
    expect(screen.getByRole("alert")).toHaveTextContent(/HTML/i);

    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
  });

  it("C-UI-09 ~ C-UI-12: Upload gate range validation, overlap detection & live retention bar sync", async () => {
    expect(parsePageRange("5-2", 25).valid).toBe(false);
    expect(parsePageRange("1-30", 25).valid).toBe(false);
    const r1 = parsePageRange("1-10", 25);
    const r2 = parsePageRange("8-15", 25);
    const r3 = parsePageRange("11-20", 25);
    expect(r1.valid && r2.valid && r3.valid).toBe(true);
    expect(checkRangesOverlap([r1.pages, r2.pages])).toBe(true);
    expect(checkRangesOverlap([r1.pages, r3.pages])).toBe(false);

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) {
        return jsonResp({
          user: makeUser({
            workspace: {
              id: "ws_1",
              name: "OceanTrade Co.",
              billing_region: "INTL_USD",
              plan_tier: "EXPORTER",
              retention_days: 1,
            },
          }),
        });
      }
      if (url.includes("/api/v1/settings/quota")) return jsonResp(makeQuota({ retention_days: 1, l2_available: false }));
      if (url.includes("/api/v1/masters/parties")) return jsonResp({ total: 0, items: [] });
      return jsonResp({});
    });

    render(wrapProviders(<NewAuditPage />));
    await waitFor(() => expect(screen.getByTestId("retention-promise-bar")).toHaveTextContent(/24 hours/i));
    expect(screen.getByTestId("start-audit-run-btn")).toBeDisabled();
  });

  it("C-UI-13 ~ C-UI-21: Workbench J/K/Space + input guard + XSS-safe Diff + Track A/B external lock + Cascade >5 + Amendment + Draft PDF gate + non-optimistic Wipe", async () => {
    // Pure PdfNormRect projection verification (unmocked!)
    const box = projectPdfNormRect({ kind: "pdf_rect", page: 2, x0: 0.1, y0: 0.2, x1: 0.6, y1: 0.3 }, 600, 800);
    expect(box).toEqual({ left: 60, top: 160, width: 300, height: 80 });

    const audit = makeSampleAudit();
    const cascadeFindings: RuleFindingDTO[] = Array.from({ length: 6 }, (_, i) => ({
      id: `f_c_${i}`,
      rule_id: "R09",
      category: "PHYSICAL",
      severity: "P0",
      status: "OPEN",
      title_key: "R09_NET_WEIGHT_EXCEEDS_GROSS",
      waivable: false,
      requires_human_review: false,
      source_doc_types: ["PL"],
      anchors_json: [{ kind: "excel_cell", sheet: "PackingList", row: i + 2, col: 7 }],
      detail_json: { summary: `Row ${i + 2} NW > GW` },
    }));
    const auditWithCascade = makeSampleAudit({
      findings: [audit.findings[0], audit.findings[2], audit.findings[3], ...cascadeFindings],
      groups: [
        { rule_id: "R01", collapsed: false, hit_count: 1, hint_key: null, children: [audit.findings[0]] },
        { rule_id: "R14", collapsed: false, hit_count: 1, hint_key: null, children: [audit.findings[2]] },
        { rule_id: "R27", collapsed: false, hit_count: 1, hint_key: null, children: [audit.findings[3]] },
        { rule_id: "R09", collapsed: true, hit_count: 6, hint_key: "COLUMN_SWAP_SUSPECTED", children: cascadeFindings },
      ],
    });

    let resolveWipe!: (resp: Response) => void;
    const wipePending = new Promise<Response>((res) => {
      resolveWipe = res;
    });

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) return jsonResp({ user: makeUser() });
      if (url.includes("/api/v1/settings/quota")) return jsonResp(makeQuota());
      if (url.includes("/documents/doc_ci/stream")) return new Response(new Uint8Array([37, 80, 68, 70]), { status: 200 });
      if (url.includes("/documents/doc_bl/stream")) return new Response(new Uint8Array([37, 80, 68, 70]), { status: 200 });
      if (url.includes("/amendment")) {
        return jsonResp({
          shipment_ref: "INV-2026-002",
          lang: "en",
          item_count: 1,
          white_label: false,
          text: "AMENDMENT NOTICE\n1. Draft B/L cartons 122 -> 120\nGenerated by TradeDocGuard",
        });
      }
      if (url.includes("/wipe")) return wipePending;
      if (url.endsWith("/api/v1/audits/aud_002")) {
        return jsonResp(
          makeSampleAudit({
            status: "WIPED",
            wiped_at: "2026-12-15T09:00:00Z",
            wipe_receipt: {
              receipt_id: "rcpt_1",
              trigger_mode: "MANUAL_SINGLE",
              wiped_at: "2026-12-15T09:00:00Z",
              receipt_expires_at: "2027-06-13T09:00:00Z",
              document_hashes: [{ doc_type: "CI", sha256_hash: "a".repeat(64) }],
            },
          })
        );
      }
      return jsonResp({});
    });

    render(wrapProviders(<AuditWorkbench initialAudit={auditWithCascade} />));

    // C-UI-17: Cascade >5 collapsed into single card
    expect(screen.getByTestId("cascade-collapse-R09")).toBeInTheDocument();

    // C-UI-14: XSS payload rendered strictly as escaped text inside <del>, zero <script>
    expect(document.querySelectorAll("script").length).toBe(0);
    expect((window as unknown as { __xss?: number }).__xss).toBeUndefined();

    // C-UI-13 & P1-07: Safe keyboard focus context — BODY Space MUST NOT toggle, header button J/Space MUST NOT hijack,
    // focused finding card Space toggles cleanly & J navigates and focuses next card
    const r01Card = screen.getByTestId("finding-card-R01");
    expect(r01Card).toHaveAttribute("data-active", "true");
    // 1) Space on <body> must NOT toggle reviewed
    (document.activeElement as HTMLElement | null)?.blur?.();
    fireEvent.keyDown(window, { key: " " });
    expect(screen.getByTestId("review-progress")).toHaveTextContent("Reviewed 0/");
    // 2) J/Space while focused on header button must NOT hijack
    const amendBtn = screen.getByTestId("open-amendment-btn");
    amendBtn.focus();
    fireEvent.keyDown(amendBtn, { key: "j" });
    fireEvent.keyDown(amendBtn, { key: " " });
    expect(r01Card).toHaveAttribute("data-active", "true");
    expect(screen.getByTestId("review-progress")).toHaveTextContent("Reviewed 0/");
    // 3) Focus inside finding card -> Space toggles & J advances
    r01Card.focus();
    fireEvent.keyDown(r01Card, { key: " " });
    expect(screen.getByTestId("review-progress")).toHaveTextContent("Reviewed 1/");
    fireEvent.keyDown(r01Card, { key: "j" });
    expect(screen.getByTestId("finding-card-R14")).toHaveAttribute("data-active", "true");

    // C-UI-16: Open resolver on external BL (R14) -> external read-only warning shown & Correct a reading omitted from DOM
    fireEvent.click(screen.getByTestId("resolve-toggle-R14"));
    const panel = screen.getByTestId("resolve-panel-R14");
    expect(within(panel).getByText(/strictly read-only/i)).toBeInTheDocument();
    expect(within(panel).queryByTestId("track-parser-fix")).not.toBeInTheDocument();

    // C-UI-14: Typing k/space inside resolver input MUST NOT move active card
    fireEvent.click(within(panel).getByTestId("track-document-defect"));
    const valInput = within(panel).getByLabelText(/Requested correct value|Suggested Correct Value/i);
    valInput.focus();
    fireEvent.keyDown(valInput, { key: "k" });
    fireEvent.keyDown(valInput, { key: " " });
    expect(screen.getByTestId("finding-card-R14")).toHaveAttribute("data-active", "true");

    // C-UI-18: Amendment modal + Esc close
    fireEvent.click(screen.getByTestId("open-amendment-btn"));
    await waitFor(() => expect(screen.getByTestId("amendment-preview-text")).toHaveTextContent("AMENDMENT NOTICE"));
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => expect(screen.queryByTestId("amendment-preview-text")).not.toBeInTheDocument());

    // C-UI-19: Export Draft PDF requires human_verified checkbox unchecked by default
    fireEvent.click(screen.getByTestId("open-export-btn"));
    const confirmExportBtn = screen.getByTestId("confirm-export-pdf-btn");
    expect(confirmExportBtn).toBeDisabled();
    fireEvent.click(screen.getByTestId("human-verified-checkbox"));
    expect(confirmExportBtn).not.toBeDisabled();
    fireEvent.keyDown(window, { key: "Escape" });

    // C-UI-21: Non-optimistic Wipe — stays UN-WIPED while pending, switches ONLY after 200
    fireEvent.click(screen.getByTestId("open-wipe-btn"));
    expect(screen.getByTestId("confirm-wipe-btn")).toBeDisabled();
    fireEvent.click(screen.getByTestId("wipe-confirm-checkbox"));
    fireEvent.click(screen.getByTestId("confirm-wipe-btn"));

    expect(screen.queryByTestId("wiped-receipt-panel")).not.toBeInTheDocument();

    resolveWipe(
      jsonResp({
        receipt_id: "rcpt_1",
        trigger_mode: "MANUAL_SINGLE",
        wiped_at: "2026-12-15T09:00:00Z",
        receipt_expires_at: "2027-06-13T09:00:00Z",
        document_hashes: [{ doc_type: "CI", sha256_hash: "a".repeat(64) }],
      })
    );
    await waitFor(() => expect(screen.getByTestId("wiped-receipt-panel")).toBeInTheDocument());
  });

  it("C-UI-20: Demo mode locks mutating controls & hides wipe button", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) return jsonResp({ detail: "unauth" }, 401);
      if (url.includes("/stream")) return new Response(new Uint8Array([37, 80, 68, 70]), { status: 200 });
      return jsonResp({});
    });
    render(wrapProviders(<AuditWorkbench initialAudit={makeSampleAudit({ is_demo: true, readonly: true })} />));
    expect(screen.getByTestId("open-export-btn")).toBeDisabled();
    expect(screen.getByTestId("promote-masters-btn")).toBeDisabled();
    expect(screen.getByTestId("open-wipe-btn")).toBeDisabled();
  });

  it("C-UI-22, C-UI-23, C-UI-24: Settings Member omits WIPE ALL from DOM; Admin requires exact 'WIPE ALL', checks 80% alert & CN 18-char tax ID", async () => {
    expect(validateCnTaxId("91330200MA2812345X")).toBe(true);
    expect(validateCnTaxId("1234567890")).toBe(false);

    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) return jsonResp({ user: makeUser({ role: "MEMBER" }) });
      if (url.includes("/api/v1/settings/quota")) {
        return jsonResp(
          makeQuota({
            role: "MEMBER",
            audits_used: 32,
            audits_limit: 40,
            usage_pct: 80.0,
          })
        );
      }
      if (url.includes("/api/v1/settings/wipe-logs")) return jsonResp({ total: 0, items: [] });
      return jsonResp({});
    });

    const { unmount } = render(wrapProviders(<SettingsPage />));
    await waitFor(() => expect(screen.getByTestId("boss-pay-btn")).toBeInTheDocument());
    expect(screen.queryByTestId("open-wipe-all-btn")).not.toBeInTheDocument();
    expect(screen.getByTestId("save-retention-btn")).toBeDisabled();
    expect(screen.getByText(/80% quota alert reached/i)).toBeInTheDocument();
    unmount();

    fetchMock.mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) return jsonResp({ user: makeUser({ role: "ADMIN" }) });
      if (url.includes("/api/v1/settings/quota")) return jsonResp(makeQuota({ role: "ADMIN", retention_days: 7 }));
      if (url.includes("/api/v1/settings/wipe-logs")) return jsonResp({ total: 0, items: [] });
      return jsonResp({});
    });

    render(wrapProviders(<SettingsPage />));
    await waitFor(() => expect(screen.getByTestId("open-wipe-all-btn")).toBeInTheDocument());

    expect(screen.getByTestId("save-retention-btn")).toBeDisabled();
    fireEvent.click(screen.getByLabelText("24 Hours"));
    expect(screen.getByText(/recalculates expiration timestamps/i)).toBeInTheDocument();
    expect(screen.getByTestId("save-retention-btn")).not.toBeDisabled();

    fireEvent.click(screen.getByTestId("open-wipe-all-btn"));
    const phraseInput = screen.getByTestId("wipe-all-phrase-input");
    const confirmBtn = screen.getByTestId("confirm-wipe-all-btn");
    const ackBox = screen.getByRole("checkbox");

    fireEvent.click(ackBox);
    fireEvent.change(phraseInput, { target: { value: "wipe all" } });
    expect(confirmBtn).toBeDisabled();
    fireEvent.change(phraseInput, { target: { value: "WIPE ALL " } });
    expect(confirmBtn).toBeDisabled();
    fireEvent.change(phraseInput, { target: { value: "WIPE ALL" } });
    expect(confirmBtn).not.toBeDisabled();
  });

  it("Redesign-Landing: renders 3-step workflow, launches /audits/demo directly, passes pricing region to /login, and fixes 唛头 typo", () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async () => jsonResp({ detail: "unauth" }, 401));
    render(wrapProviders(<LandingPage />));

    expect(screen.getByTestId("how-it-works-steps").children.length).toBe(3);

    // Direct demo navigation without redundant pre-fetch of /api/v1/demo/audit
    fireEvent.click(screen.getByTestId("launch-demo-btn"));
    expect(mockPush).toHaveBeenCalledWith("/audits/demo");
    expect(fetchMock.mock.calls.some((c) => String(c[0]).includes("/api/v1/demo/audit"))).toBe(false);

    // Pricing region toggle updates CTA links & ROI estimator cleanly without altering UI language
    expect(screen.getByTestId("pricing-free-beta-bar")).toHaveTextContent("$0");
    expect(screen.getByTestId("pricing-grid")).toHaveTextContent("$9");
    expect(screen.getByTestId("pricing-grid")).toHaveTextContent("$29");
    expect(screen.getByTestId("pricing-grid")).toHaveTextContent("$99");
    expect(screen.getByTestId("pricing-cta-EXPORTER")).toHaveAttribute("href", "/login?from=pricing&region=INTL_USD");
    fireEvent.click(screen.getByTestId("pricing-region-cny"));
    expect(screen.getByTestId("pricing-cta-EXPORTER")).toHaveAttribute("href", "/login?from=pricing&region=CN_CNY");
    expect(screen.getByTestId("pricing-free-beta-bar")).toHaveTextContent("¥0");
    expect(screen.getByTestId("pricing-grid")).toHaveTextContent("¥29");
    expect(screen.getByTestId("pricing-grid")).toHaveTextContent("¥129");
    expect(screen.getByTestId("pricing-grid")).toHaveTextContent("¥499");
    expect(screen.getByTestId("roi-monthly-estimate")).toHaveTextContent("¥");

    // Switching UI to Chinese keeps CNY and verifies R22 (after expanding all 30 checks) uses 唛头 (never typo 麦头)
    fireEvent.click(screen.getByTestId("landing-locale-btn"));
    fireEvent.click(screen.getByTestId("toggle-all-rules-btn"));
    expect(screen.getByTestId("rule-item-R22")).toHaveTextContent("唛头");
    expect(screen.getByTestId("rule-item-R22")).not.toHaveTextContent("麦头");
    expect(screen.getByTestId("pricing-grid")).toHaveTextContent("¥29");
  });

  it("Redesign-Login: pre-populates billing region from ?region=CN_CNY, opens Terms modal, and localizes Chinese validation errors", () => {
    mockSearchParams = new URLSearchParams("from=pricing&region=CN_CNY");
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => jsonResp({ detail: "unauth" }, 401));

    render(wrapProviders(<LoginPage />, "zh-CN"));

    expect(screen.getByTestId("pricing-return-banner")).toBeInTheDocument();
    expect((screen.getByLabelText("结算地区") as HTMLSelectElement).value).toBe("CN_CNY");

    // Terms & Privacy Summary Modal opens and accepts
    fireEvent.click(screen.getByTestId("open-terms-modal-btn"));
    expect(screen.getByTestId("terms-privacy-modal")).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("accept-terms-modal-btn"));
    expect(screen.queryByTestId("terms-privacy-modal")).not.toBeInTheDocument();
    expect((screen.getByRole("checkbox") as HTMLInputElement).checked).toBe(true);

    // Weak password shows localized Chinese error (never raw English)
    fireEvent.change(screen.getByLabelText("企业邮箱"), { target: { value: "ops@export.cn" } });
    fireEvent.change(screen.getByLabelText("密码"), { target: { value: "1234567" } });
    fireEvent.click(screen.getByTestId("auth-submit-btn"));
    expect(screen.getByText("密码至少需要 8 位字符。")).toBeInTheDocument();
  });

  it("Redesign-Pay: shows exact tier & monthly price, omits savings when p0=0, preserves ?upgrade_tier=, and differentiates 410 vs network error", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementationOnce(async () =>
      jsonResp({
        billing_region: "INTL_USD",
        target_plan: "FORWARDER",
        p0_intercepted_count: 0,
        estimated_savings_range: "$150 - $450",
        expires_at: "2026-12-22T00:00:00Z",
      })
    );

    const { unmount } = render(wrapProviders(<BossPayPublicPage />));
    await waitFor(() => expect(screen.getByTestId("pay-plan-summary")).toBeInTheDocument());
    expect(screen.getByTestId("pay-plan-summary")).toHaveTextContent("Forwarder Pro");
    expect(screen.getByTestId("pay-plan-summary")).toHaveTextContent("$29");
    expect(screen.getByTestId("pay-plan-summary")).toHaveTextContent(/Monthly/i);
    // Zero discrepancies -> MUST NOT display invented savings
    expect(screen.queryByTestId("pay-discrepancy-summary")).not.toBeInTheDocument();
    expect(screen.getByTestId("pay-admin-signin-link")).toHaveAttribute(
      "href",
      `/login?redirect=${encodeURIComponent("/settings?upgrade_tier=FORWARDER")}`
    );
    unmount();

    // 410 Expired token
    fetchMock.mockImplementationOnce(async () => jsonResp({ detail: "Payment link expired" }, 410));
    const r2 = render(wrapProviders(<BossPayPublicPage />));
    await waitFor(() => expect(screen.getByTestId("pay-error-expired")).toBeInTheDocument());
    r2.unmount();

    // Network/server error shows distinct network state with Retry button
    fetchMock.mockImplementationOnce(async () => jsonResp({ detail: "Server error" }, 503));
    render(wrapProviders(<BossPayPublicPage />));
    await waitFor(() => expect(screen.getByTestId("pay-error-network")).toBeInTheDocument());
    expect(screen.getByTestId("pay-retry-btn")).toBeInTheDocument();
  });

  it("Round1-PDF: PdfEvidenceViewer places rule pills strictly OUTSIDE evidence boxes (above / below top-edge) and toggles highlights", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(new Uint8Array([37, 80, 68, 70]), { status: 200 })
    );
    const pdfjs = await import("pdfjs-dist");
    vi.spyOn(pdfjs, "getDocument").mockReturnValueOnce({
      promise: Promise.resolve({
        numPages: 2,
        getPage: async () => ({
          getViewport: ({ scale }: { scale: number }) => ({ width: 600 * scale, height: 800 * scale }),
          render: () => ({ promise: Promise.resolve(), cancel: () => {} }),
        }),
        destroy: async () => {},
      }),
    } as never);

    render(
      <I18nProvider initialLocale="en">
        <PdfEvidenceViewer
          streamUrl="/api/v1/demo/documents/doc_ci/stream"
          targetPage={1}
          overlays={[
            {
              findingId: "f_r01",
              ruleId: "R01",
              rect: { kind: "pdf_rect", page: 1, x0: 0.5, y0: 0.4, x1: 0.85, y1: 0.44 },
              active: true,
              label: "Invoice line 1 amount",
            },
            {
              findingId: "f_r14",
              ruleId: "R14",
              rect: { kind: "pdf_rect", page: 1, x0: 0.1, y0: 0.005, x1: 0.3, y1: 0.04 },
              active: false,
              label: "Top edge carton count",
            },
          ]}
        />
      </I18nProvider>
    );

    const pillR01 = await screen.findByTestId("pdf-pill-R01");
    expect(pillR01).toHaveAttribute("data-placement", "above");
    expect(parseFloat(pillR01.style.top)).toBeLessThan(0);

    const pillR14 = screen.getByTestId("pdf-pill-R14");
    const boxR14 = screen.getByTestId("pdf-evidence-box-R14");
    expect(pillR14).toHaveAttribute("data-placement", "below");
    expect(parseFloat(pillR14.style.top)).toBeGreaterThanOrEqual(parseFloat(boxR14.style.height));

    // Toggle highlights off -> overlays hidden; toggle back on -> visible
    fireEvent.click(screen.getByTestId("pdf-toggle-overlays-btn"));
    expect(screen.queryByTestId("pdf-evidence-box-R01")).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId("pdf-toggle-overlays-btn"));
    expect(screen.getByTestId("pdf-evidence-box-R01")).toBeInTheDocument();
  });

  it("Round1-Excel: ExcelEvidenceViewer renders summary strip, safe A..Z headers, frozen business header, and quick jump chips", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      jsonResp({
        filename: "PL_2026_002.xlsx",
        sheets: ["Packing List"],
        active_sheet: "Packing List",
        frozen_header_row: 2,
        row_count: 3,
        col_count: 3,
        rows: [
          {
            row: 1,
            cells: [
              { row: 1, col: 1, col_letter: "", a1: "A1", raw_text: "PACKING LIST", value: "PACKING LIST", is_merged_fill: false, cell_error: null },
              { row: 1, col: 2, col_letter: "", a1: "B1", raw_text: "", value: "", is_merged_fill: true, cell_error: null },
              { row: 1, col: 3, col_letter: "", a1: "C1", raw_text: "", value: "", is_merged_fill: true, cell_error: null },
            ],
          },
          {
            row: 2,
            cells: [
              { row: 2, col: 1, col_letter: "A", a1: "A2", raw_text: "Description", value: "Description", is_merged_fill: false, cell_error: null },
              { row: 2, col: 2, col_letter: "B", a1: "B2", raw_text: "Net Weight (kg)", value: "Net Weight (kg)", is_merged_fill: false, cell_error: null },
              { row: 2, col: 3, col_letter: "C", a1: "C2", raw_text: "Gross Weight (kg)", value: "Gross Weight (kg)", is_merged_fill: false, cell_error: null },
            ],
          },
          {
            row: 10,
            cells: [
              { row: 10, col: 1, col_letter: "A", a1: "A10", raw_text: "Stainless Lock Nut M8", value: "Stainless Lock Nut M8", is_merged_fill: false, cell_error: null },
              { row: 10, col: 2, col_letter: "B", a1: "B10", raw_text: "420.5", value: "420.5", is_merged_fill: false, cell_error: null },
              { row: 10, col: 3, col_letter: "C", a1: "C10", raw_text: "410", value: "410", is_merged_fill: false, cell_error: null },
            ],
          },
        ],
      })
    );

    const onSelectCell = vi.fn();
    render(
      <I18nProvider initialLocale="en">
        <ExcelEvidenceViewer
          previewUrl="/api/v1/demo/documents/doc_pl/sheet-preview"
          activeCell={{ kind: "excel_cell", sheet: "Packing List", row: 10, col: 3 }}
          evidenceContext={{
            title: "Packing List · Row 10",
            rowSummary: "Stainless Lock Nut M8",
            relatedCells: [
              { label: "View B10", cell: { kind: "excel_cell", sheet: "Packing List", row: 10, col: 2 } },
              { label: "View C10", cell: { kind: "excel_cell", sheet: "Packing List", row: 10, col: 3 } },
            ],
            onSelectCell,
          }}
        />
      </I18nProvider>
    );

    await waitFor(() => expect(screen.getByTestId("excel-evidence-summary")).toBeInTheDocument());
    expect(screen.getByTestId("excel-evidence-summary")).toHaveTextContent("Packing List · Row 10");
    expect(screen.getByTestId("excel-evidence-summary")).toHaveTextContent("Stainless Lock Nut M8");
    expect(screen.getByTestId("excel-frozen-business-header")).toHaveTextContent("Gross Weight (kg)");
    expect(screen.getByTestId("excel-active-cell-pill")).toHaveTextContent("Packing List!C10");

    fireEvent.click(screen.getByRole("button", { name: "View B10" }));
    expect(onSelectCell).toHaveBeenCalledWith({
      kind: "excel_cell",
      sheet: "Packing List",
      row: 10,
      col: 2,
    });
  });

  it("Round1-Mobile-Demo: Demo workbench shows 4-step walkthrough, hides auth-walled nav links, and switches Findings/Document tabs on mobile", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) return jsonResp({ detail: "unauth" }, 401);
      if (url.includes("/stream")) return new Response(new Uint8Array([37, 80, 68, 70]), { status: 200 });
      if (url.includes("/sheet-preview")) {
        return jsonResp({
          filename: "PL_2026_002.xlsx",
          sheets: ["PackingList"],
          active_sheet: "PackingList",
          frozen_header_row: 1,
          row_count: 1,
          col_count: 2,
          rows: [],
        });
      }
      return jsonResp({});
    });

    render(wrapProviders(<AuditWorkbench initialAudit={makeSampleAudit({ is_demo: true, readonly: true })} />));

    // Guided 4-step bar & public-only sidebar in demo mode
    expect(screen.getByTestId("demo-guided-bar")).toBeInTheDocument();
    expect(screen.getByTestId("demo-step-1")).toBeInTheDocument();
    expect(screen.getByTestId("demo-step-2")).toBeInTheDocument();
    expect(screen.getByTestId("demo-step-3")).toBeInTheDocument();
    expect(screen.getByTestId("demo-step-4")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Audit Tasks" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Quota & Privacy" })).not.toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /Back to Overview/i }).length).toBeGreaterThan(0);

    // Clicking step 2 jumps straight to R09 Excel viewer
    fireEvent.click(screen.getByTestId("demo-step-2"));
    expect(screen.getByTestId("finding-card-R09")).toHaveAttribute("data-active", "true");
    await waitFor(() => expect(screen.getByTestId("excel-evidence-viewer")).toBeInTheDocument());

    // Mobile segmented pane switcher toggles aria-selected cleanly
    const switcher = screen.getByTestId("mobile-pane-switcher");
    expect(within(switcher).getByTestId("mobile-tab-findings")).toHaveAttribute("aria-selected", "true");
    fireEvent.click(within(switcher).getByTestId("mobile-tab-document"));
    expect(within(switcher).getByTestId("mobile-tab-document")).toHaveAttribute("aria-selected", "true");
  });

  it("Round1-P0-07 & P0-03 & Settings: Exported failed audit stays red critical (never Verified & Exported), correction_targets PATCHes exact field_path, and Settings shows retention impact", async () => {
    // 1) Exported audit with p0_count=3 MUST render critical red badge + secondary Draft exported note
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) return jsonResp({ user: makeUser() });
      if (url.includes("/api/v1/settings/quota")) return jsonResp(makeQuota());
      if (url.includes("/api/v1/audits")) {
        return jsonResp({
          total: 1,
          page: 1,
          page_size: 20,
          status_counts: { ALL: 1, EXPORTED: 1 },
          items: [
            {
              id: "aud_exp_fail",
              reference_no: "INV-EXP-FAIL",
              buyer_name: "Pacific Build Supply LLC",
              trade_mode: "TT",
              status: "EXPORTED",
              p0_count: 3,
              p1_count: 1,
              pass_count: 20,
              doc_count: 3,
              exported_at: "2026-12-15T10:12:00Z",
              created_at: "2026-12-15T08:00:00Z",
              expires_at: "2026-12-22T08:00:00Z",
              wiped_at: null,
            },
          ],
        });
      }
      return jsonResp({});
    });

    const listRender = render(wrapProviders(<AuditsListPage />));
    await waitFor(() => expect(screen.getByTestId("audit-row-aud_exp_fail")).toBeInTheDocument());
    const expRow = screen.getByTestId("audit-row-aud_exp_fail");
    const badges = within(expRow).getAllByTestId("status-badge");
    expect(badges).toHaveLength(1);
    expect(badges[0]).toHaveAttribute("data-severity", "AUDITED_FAIL");
    expect(badges[0]).toHaveTextContent("3 critical");
    expect(expRow).not.toHaveTextContent(/Verified & Exported/i);
    expect(within(expRow).getByTestId("exported-note-aud_exp_fail")).toHaveTextContent(/Draft exported/i);
    expect(within(expRow).getByRole("link", { name: /Review/i })).toHaveAttribute("href", "/audits/aud_exp_fail");
    listRender.unmount();

    // 2) Settings retention-impact warning, ?upgrade_tier= highlight, and honest OCR text (never 0/0)
    mockSearchParams = new URLSearchParams("upgrade_tier=FORWARDER");
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) return jsonResp({ user: makeUser({ role: "ADMIN" }) });
      if (url.includes("/api/v1/settings/quota")) {
        return jsonResp(makeQuota({ role: "ADMIN", retention_days: 7, l2_available: false, l2_pages_limit: 0, l2_pages_used: 0 }));
      }
      if (url.includes("/api/v1/settings/wipe-logs")) return jsonResp({ total: 0, items: [] });
      if (url.includes("/api/v1/settings/retention-impact")) {
        return jsonResp({ retention_days: 1, eligible_immediately_count: 5, total_active_audits: 8 });
      }
      return jsonResp({});
    });

    render(wrapProviders(<SettingsPage />));
    await waitFor(() => expect(screen.getByTestId("requested-tier-banner")).toBeInTheDocument());
    expect(screen.getByTestId("ocr-capability-card")).toHaveTextContent(/Electronic PDF & Excel included/i);
    expect(screen.getByTestId("ocr-capability-card")).not.toHaveTextContent("0 / 0");

    fireEvent.click(screen.getByLabelText("24 Hours"));
    await waitFor(() =>
      expect(screen.getByTestId("retention-impact-warning")).toHaveTextContent(/5 existing shipment/i)
    );
  });

  it("Round1-Targets-Dates-Calibration: Server-driven correction_targets PATCHes exact field_path, resolves ambiguous dates, blocks R01 column swap, and aligns parsePageRange", async () => {
    // Strict slicing.py alignment: reject duplicate pages and >30 pages
    expect(parsePageRange("1-3,3-5", 10).valid).toBe(false);
    expect(parsePageRange("1-31", 40).valid).toBe(false);
    expect(parsePageRange("1-3,5-6", 10)).toEqual({ valid: true, pages: [1, 2, 3, 5, 6] });

    const r09WithTargets: RuleFindingDTO = {
      id: "f_r09_t",
      rule_id: "R09",
      category: "PHYSICAL",
      severity: "P0",
      status: "OPEN",
      title_key: "R09_NET_WEIGHT_EXCEEDS_GROSS",
      waivable: false,
      requires_human_review: false,
      summary_en: "Net weight exceeds gross weight by 10.50 kg on row 10.",
      summary_zh: "装箱单第 10 行净重比毛重多 10.50 千克。",
      source_doc_types: ["PL"],
      anchors_json: [{ kind: "excel_cell", document_id: "doc_pl", sheet: "PackingList", row: 10, col: 7 }],
      detail_json: {
        correction_targets: [
          {
            document_id: "doc_pl",
            doc_type: "PL",
            editable: true,
            field_path: "line_items.2.nw",
            field: "nw",
            line_no: 2,
            label_en: "Net Weight",
            label_zh: "净重",
            value_type: "decimal",
            unit: "kg",
            current_value: "420.5",
            location_label: "Packing List!F10",
          },
          {
            document_id: "doc_pl",
            doc_type: "PL",
            editable: true,
            field_path: "line_items.2.gw",
            field: "gw",
            line_no: 2,
            label_en: "Gross Weight",
            label_zh: "毛重",
            value_type: "decimal",
            unit: "kg",
            current_value: "410",
            location_label: "Packing List!G10",
          },
        ],
      },
    };

    const r01Cascade: RuleFindingDTO[] = Array.from({ length: 6 }, (_, i) => ({
      id: `f_r01_${i}`,
      rule_id: "R01",
      category: "ARITHMETIC",
      severity: "P0",
      status: "OPEN",
      title_key: "R01_LINE_ARITHMETIC",
      waivable: false,
      requires_human_review: false,
      source_doc_types: ["CI"],
      anchors_json: [{ kind: "pdf_rect", document_id: "doc_ci", page: 1, x0: 0.1, y0: 0.2, x1: 0.5, y1: 0.24 }],
      detail_json: { summary: `Line ${i + 1} diff` },
    }));

    const customAudit = makeSampleAudit({
      summary: {
        buyer_name: "Apex Global Imports Ltd",
        overall_status: "FAIL",
        audit_outcome: "CRITICAL",
        coverage_status: "PARTIAL",
        coverage: [{ doc_type: "CI", status: "PARTIAL", note_en: "Charges row omitted" }],
        ambiguous_dates: [
          {
            doc_type: "CI",
            field: "invoice_date",
            raw: "04/05/2026",
            candidates: ["2026-05-04", "2026-04-05"],
            label_en: "Invoice date",
            label_zh: "发票日期",
          },
        ],
        p0_count: 7,
        p1_count: 0,
        pass_count: 20,
        skipped_count: 3,
      },
      findings: [r09WithTargets, ...r01Cascade],
      groups: [
        { rule_id: "R09", collapsed: false, hit_count: 1, hint_key: null, children: [r09WithTargets] },
        { rule_id: "R01", collapsed: true, hit_count: 6, hint_key: null, children: r01Cascade },
      ],
    });

    let capturedPatchBody: Record<string, unknown> | null = null;
    let capturedDateBody: Record<string, unknown> | null = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) return jsonResp({ user: makeUser() });
      if (url.includes("/api/v1/settings/quota")) return jsonResp(makeQuota());
      if (url.includes("/sheet-preview")) {
        return jsonResp({
          filename: "PL_2026_002.xlsx",
          sheets: ["PackingList"],
          active_sheet: "PackingList",
          frozen_header_row: 1,
          row_count: 1,
          col_count: 2,
          rows: [],
        });
      }
      if (url.includes("/findings/f_r09_t") && init?.method === "PATCH") {
        capturedPatchBody = JSON.parse(String(init.body)) as Record<string, unknown>;
        return jsonResp({ ...customAudit, revision: customAudit.revision + 1 });
      }
      if (url.includes("/resolve-date") && init?.method === "POST") {
        capturedDateBody = JSON.parse(String(init.body)) as Record<string, unknown>;
        return jsonResp({
          ...customAudit,
          revision: customAudit.revision + 1,
          summary: { ...customAudit.summary, ambiguous_dates: [] },
        });
      }
      return jsonResp({});
    });

    render(wrapProviders(<AuditWorkbench initialAudit={customAudit} />));

    // Coverage banner & ambiguous date card visible; R01 collapse MUST NOT offer weight column calibration!
    expect(screen.getByTestId("coverage-warning-banner")).toBeInTheDocument();
    expect(screen.getByTestId("ambiguous-date-card")).toBeInTheDocument();
    expect(screen.getByTestId("cascade-collapse-R01")).toBeInTheDocument();
    expect(screen.queryByTestId("calibrate-columns-btn-R01")).not.toBeInTheDocument();

    // Select Gross Weight target on R09 & submit PATCH with exact field_path + expected_revision
    fireEvent.click(screen.getByTestId("resolve-toggle-R09"));
    const panel = screen.getByTestId("resolve-panel-R09");
    const targetSel = within(panel).getByTestId("correction-target-select");
    fireEvent.change(targetSel, { target: { value: "doc_pl::line_items.2.gw" } });
    fireEvent.click(within(panel).getByTestId("track-parser-fix"));
    fireEvent.change(within(panel).getByLabelText(/Source value shown on document/i), {
      target: { value: "445.0" },
    });
    fireEvent.click(within(panel).getByRole("button", { name: /Save & Recheck/i }));

    await waitFor(() => expect(capturedPatchBody).not.toBeNull());
    expect(capturedPatchBody).toMatchObject({
      action: "PARSER_FIX",
      target_doc_id: "doc_pl",
      target_doc_type: "PL",
      field_path: "line_items.2.gw",
      corrected_value: "445.0",
      expected_revision: 3,
    });

    // Resolve ambiguous date
    const dateCard = screen.getByTestId("ambiguous-date-card");
    fireEvent.click(within(dateCard).getByLabelText(/2026-05-04/));
    fireEvent.click(within(dateCard).getByRole("button", { name: /Confirm Date & Recheck/i }));
    await waitFor(() => expect(capturedDateBody).not.toBeNull());
    expect(capturedDateBody).toMatchObject({
      doc_type: "CI",
      field: "invoice_date",
      resolved_iso_date: "2026-05-04",
    });
  });

  it("Round2-P1-08 & P0-09: DOCUMENT_DEFECT persists & restores suggestedValue across remounts, and WIPED audit purges stale local state", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) return jsonResp({ user: makeUser() });
      if (url.includes("/api/v1/settings/quota")) return jsonResp(makeQuota());
      if (url.includes("/stream")) return new Response(new Uint8Array([37, 80, 68, 70]), { status: 200 });
      return jsonResp({});
    });

    const audit = makeSampleAudit();
    const firstRender = render(wrapProviders(<AuditWorkbench initialAudit={audit} />));
    // Wait for auth context to hydrate so persistDraft has workspace.id
    await waitFor(() => expect(screen.getByTestId("finding-card-R01")).toBeInTheDocument());
    await waitFor(() =>
      expect(globalThis.fetch).toHaveBeenCalledWith(expect.stringContaining("/api/v1/auth/me"), expect.anything())
    );

    fireEvent.click(screen.getByTestId("resolve-toggle-R01"));
    const panel = screen.getByTestId("resolve-panel-R01");
    fireEvent.click(within(panel).getByTestId("track-document-defect"));
    const input = within(panel).getByLabelText(/Requested correct value/i);
    fireEvent.change(input, { target: { value: "18500.00" } });
    const note = within(panel).getByLabelText(/Note for supplier/i);
    fireEvent.change(note, { target: { value: "Please amend line 1 amount" } });

    const saved = loadDraft<{ track: string; suggestedValue: string; correctedValue: string; amendmentNote: string }>(
      "ws_1",
      `resolve_${audit.id}`
    );
    expect(saved).not.toBeNull();
    expect(saved?.track).toBe("DOCUMENT_DEFECT");
    expect(saved?.suggestedValue).toBe("18500.00");
    expect(saved?.correctedValue).toBe("");
    expect(saved?.amendmentNote).toBe("Please amend line 1 amount");

    // Remount -> restores suggestedValue cleanly under DOCUMENT_DEFECT
    firstRender.unmount();
    const secondRender = render(wrapProviders(<AuditWorkbench initialAudit={audit} />));
    await waitFor(() => expect(screen.getByTestId("resolve-panel-R01")).toBeInTheDocument());
    const restoredPanel = screen.getByTestId("resolve-panel-R01");
    expect((within(restoredPanel).getByLabelText(/Requested correct value/i) as HTMLInputElement).value).toBe(
      "18500.00"
    );
    expect((within(restoredPanel).getByLabelText(/Note for supplier/i) as HTMLTextAreaElement).value).toBe(
      "Please amend line 1 amount"
    );
    secondRender.unmount();

    // P0-09: Seed local draft + checked state, then observe WIPED audit -> local state MUST be purged automatically
    saveDraft("ws_1", `resolve_${audit.id}`, {
      findingId: "f_r01",
      track: "DOCUMENT_DEFECT",
      suggestedValue: "18500.00",
      revision: audit.revision,
    });
    window.localStorage.setItem(`tdg_checked_${audit.id}`, JSON.stringify({ f_r01: true }));

    render(
      wrapProviders(
        <AuditWorkbench
          initialAudit={makeSampleAudit({
            status: "WIPED",
            readonly: true,
            wiped_at: "2026-12-15T10:00:00Z",
            wipe_receipt: {
              receipt_id: "rcpt_wiped_1",
              trigger_mode: "TTL_AUTO",
              wiped_at: "2026-12-15T10:00:00Z",
              receipt_expires_at: "2027-06-13T10:00:00Z",
              document_hashes: [{ doc_type: "CI", sha256_hash: "a".repeat(64) }],
            },
          })}
        />
      )
    );

    await waitFor(() => expect(screen.getByTestId("wiped-receipt-panel")).toBeInTheDocument());
    expect(window.localStorage.getItem(draftKey("ws_1", `resolve_${audit.id}`))).toBeNull();
    expect(window.localStorage.getItem(`tdg_checked_${audit.id}`)).toBeNull();
  });

  it("Round2-P0-05: Amendment language switch sequences async requests & disables Copy Full Notice until active language loads", async () => {
    let resolveBilingual!: (resp: Response) => void;
    let resolveEn!: (resp: Response) => void;
    const writeTextMock = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue(undefined);

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) return jsonResp({ user: makeUser() });
      if (url.includes("/api/v1/settings/quota")) return jsonResp(makeQuota());
      if (url.includes("/stream")) return new Response(new Uint8Array([37, 80, 68, 70]), { status: 200 });
      if (url.includes("/amendment?lang=bilingual")) {
        return new Promise<Response>((res) => {
          resolveBilingual = res;
        });
      }
      if (url.includes("/amendment?lang=en")) {
        return new Promise<Response>((res) => {
          resolveEn = res;
        });
      }
      return jsonResp({});
    });

    render(wrapProviders(<AuditWorkbench initialAudit={makeSampleAudit()} />));

    // Open modal -> triggers bilingual request (pending) -> Copy Full Notice MUST be disabled
    fireEvent.click(screen.getByTestId("open-amendment-btn"));
    const copyBtn = screen.getByTestId("copy-amendment-btn");
    expect(copyBtn).toBeDisabled();

    // Switch immediately to English before bilingual resolves
    fireEvent.click(screen.getByTestId("amend-lang-en"));
    expect(copyBtn).toBeDisabled();

    // English resolves FIRST -> Copy button enabled and shows English text
    resolveEn(
      jsonResp({
        shipment_ref: "INV-2026-002",
        lang: "en",
        item_count: 1,
        white_label: false,
        text: "ENGLISH NOTICE ONLY",
      })
    );
    await waitFor(() => expect(screen.getByTestId("amendment-preview-text")).toHaveTextContent("ENGLISH NOTICE ONLY"));
    expect(copyBtn).not.toBeDisabled();

    // Stale bilingual response arrives LATE -> MUST NOT overwrite English notice!
    await act(async () => {
      resolveBilingual(
        jsonResp({
          shipment_ref: "INV-2026-002",
          lang: "bilingual",
          item_count: 1,
          white_label: false,
          text: "STALE BILINGUAL NOTICE",
        })
      );
      await new Promise((r) => setTimeout(r, 20));
    });
    expect(screen.getByTestId("amendment-preview-text")).toHaveTextContent("ENGLISH NOTICE ONLY");

    fireEvent.click(copyBtn);
    await waitFor(() => expect(writeTextMock).toHaveBeenCalledWith("ENGLISH NOTICE ONLY"));
  });

  it("Round2-P1-06 & Excel Comparison: Review keys never collide across documents sharing coordinates, and Excel shows non-truncated comparison", async () => {
    const fCi: RuleFindingDTO = {
      id: "f_shared_ci",
      rule_id: "R09",
      category: "PHYSICAL",
      severity: "P0",
      status: "OPEN",
      title_key: "rule.R09.row_nw_exceeds_gw",
      waivable: false,
      requires_human_review: false,
      source_doc_types: ["CI"],
      anchors_json: [{ kind: "excel_cell", document_id: "doc_ci_xl", doc_type: "CI", sheet: "Sheet1", row: 10, col: 6 }],
      detail_json: { line_no: 2, row_index: 1, nw: "420.5", gw: "410", nw_unit: "kg", gw_unit: "kg", description: "Bolt M8" },
    };
    const fPl: RuleFindingDTO = {
      id: "f_shared_pl",
      rule_id: "R09",
      category: "PHYSICAL",
      severity: "P0",
      status: "OPEN",
      title_key: "rule.R09.row_nw_exceeds_gw",
      waivable: false,
      requires_human_review: false,
      source_doc_types: ["PL"],
      anchors_json: [{ kind: "excel_cell", document_id: "doc_pl", doc_type: "PL", sheet: "Sheet1", row: 10, col: 6 }],
      detail_json: { line_no: 2, row_index: 1, nw: "420.5", gw: "410", nw_unit: "kg", gw_unit: "kg", description: "Bolt M8" },
    };

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) return jsonResp({ user: makeUser() });
      if (url.includes("/api/v1/settings/quota")) return jsonResp(makeQuota());
      if (url.includes("/sheet-preview")) {
        return jsonResp({
          filename: "PL_2026_002.xlsx",
          sheets: ["Sheet1"],
          active_sheet: "Sheet1",
          frozen_header_row: 8,
          row_count: 10,
          col_count: 7,
          rows: [
            {
              row: 8,
              cells: [
                { row: 8, col: 1, col_letter: "A", a1: "A8", raw_text: "Description", value: "Description", is_merged_fill: false, cell_error: null },
                { row: 8, col: 6, col_letter: "F", a1: "F8", raw_text: "Net Weight (kg)", value: "Net Weight (kg)", is_merged_fill: false, cell_error: null },
                { row: 8, col: 7, col_letter: "G", a1: "G8", raw_text: "Gross Weight (kg)", value: "Gross Weight (kg)", is_merged_fill: false, cell_error: null },
              ],
            },
            {
              row: 10,
              cells: [
                { row: 10, col: 1, col_letter: "A", a1: "A10", raw_text: "Bolt M8", value: "Bolt M8", is_merged_fill: false, cell_error: null },
                { row: 10, col: 6, col_letter: "F", a1: "F10", raw_text: "420.5", value: "420.5", is_merged_fill: false, cell_error: null },
                { row: 10, col: 7, col_letter: "G", a1: "G10", raw_text: "410", value: "410", is_merged_fill: false, cell_error: null },
              ],
            },
          ],
        });
      }
      return jsonResp({});
    });

    const collisionAudit = makeSampleAudit({
      documents: [
        {
          id: "doc_ci_xl",
          doc_type: "CI",
          original_filename: "CI.xlsx",
          page_count: 1,
          parse_tier: "L1",
          gate_status: "PASSED_L1",
          gate_error_code: null,
          is_external_readonly: false,
          sheet_names: ["Sheet1"],
          sheet_selector: "Sheet1",
          page_range: null,
          sha256_hash: "a".repeat(64),
        },
        {
          id: "doc_pl",
          doc_type: "PL",
          original_filename: "PL.xlsx",
          page_count: 1,
          parse_tier: "L1",
          gate_status: "PASSED_L1",
          gate_error_code: null,
          is_external_readonly: false,
          sheet_names: ["Sheet1"],
          sheet_selector: "Sheet1",
          page_range: null,
          sha256_hash: "b".repeat(64),
        },
      ],
      findings: [fCi, fPl],
      groups: [{ rule_id: "R09", collapsed: false, hit_count: 2, hint_key: null, children: [fCi, fPl] }],
    });

    render(wrapProviders(<AuditWorkbench initialAudit={collisionAudit} />));
    const cards = screen.getAllByTestId("finding-card-R09");
    expect(cards).toHaveLength(2);

    // Check off ONLY the first card (CI) -> second card (PL) MUST stay unchecked!
    const cb0 = within(cards[0]).getByRole("checkbox");
    const cb1 = within(cards[1]).getByRole("checkbox");
    fireEvent.click(cb0);
    expect(cb0).toHaveAttribute("aria-checked", "true");
    expect(cb1).toHaveAttribute("aria-checked", "false");
    expect(screen.getByTestId("review-progress")).toHaveTextContent("Reviewed 1/2");

    // Excel comparison summary renders crisp non-truncated comparison text
    await waitFor(() => expect(screen.getByTestId("excel-comparison-summary")).toBeInTheDocument());
    expect(screen.getByTestId("excel-comparison-summary")).toHaveTextContent("Net 420.5 kg > Gross 410 kg");
    expect(screen.getByTestId("excel-comparison-summary").className).toContain("whitespace-normal");
  });

  it("Round2-P1-05 & Mobile Landing: PdfEvidenceViewer recenters when ResizeObserver reveals hidden pane, and Landing mobile CTA/ZH headline/caption match polish specs", async () => {
    // 1) Verify PdfEvidenceViewer re-measures and calls scrollTo when container transitions 0x0 -> 375x500
    let resizeCb: ResizeObserverCallback | null = null;
    const origRO = globalThis.ResizeObserver;
    class MockResizeObserver {
      constructor(cb: ResizeObserverCallback) {
        resizeCb = cb;
      }
      observe() {}
      unobserve() {}
      disconnect() {}
    }
    (globalThis as unknown as { ResizeObserver: typeof ResizeObserver }).ResizeObserver =
      MockResizeObserver as unknown as typeof ResizeObserver;

    try {
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
        new Response(new Uint8Array([37, 80, 68, 70]), { status: 200 })
      );
      const pdfjs = await import("pdfjs-dist");
      vi.spyOn(pdfjs, "getDocument").mockReturnValueOnce({
        promise: Promise.resolve({
          numPages: 1,
          getPage: async () => ({
            getViewport: ({ scale }: { scale: number }) => ({ width: 600 * scale, height: 800 * scale }),
            render: () => ({ promise: Promise.resolve(), cancel: () => {} }),
          }),
          destroy: async () => {},
        }),
      } as never);

      const scrollToMock = vi.fn();
      const rafSpy = vi.spyOn(window, "requestAnimationFrame").mockImplementation((cb) => {
        cb(0);
        return 1;
      });

      const { unmount } = render(
        <I18nProvider initialLocale="en">
          <PdfEvidenceViewer
            streamUrl="/api/v1/demo/documents/doc_ci/stream"
            targetPage={1}
            overlays={[
              {
                findingId: "f_r01",
                ruleId: "R01",
                rect: { kind: "pdf_rect", page: 1, x0: 0.5, y0: 0.4, x1: 0.85, y1: 0.44 },
                active: true,
                label: "Invoice line 1 amount",
              },
            ]}
          />
        </I18nProvider>
      );

      await screen.findByTestId("pdf-evidence-box-R01");
      const viewer = screen.getByTestId("pdf-evidence-viewer");
      const scroller = viewer.querySelector(".overflow-auto") as HTMLDivElement;
      expect(scroller).toBeTruthy();
      scroller.scrollTo = scrollToMock;

      // Initially hidden (0x0) -> scrollTo MUST NOT be called with broken zero geometry
      Object.defineProperty(scroller, "clientWidth", { configurable: true, value: 0 });
      Object.defineProperty(scroller, "clientHeight", { configurable: true, value: 0 });
      expect(scrollToMock).not.toHaveBeenCalled();

      // Mobile tab reveals container (0x0 -> 375x500) -> ResizeObserver triggers recenter!
      Object.defineProperty(scroller, "clientWidth", { configurable: true, value: 375 });
      Object.defineProperty(scroller, "clientHeight", { configurable: true, value: 500 });
      scroller.getBoundingClientRect = () =>
        ({ left: 0, top: 0, width: 375, height: 500, right: 375, bottom: 500, x: 0, y: 0, toJSON: () => {} }) as DOMRect;
      const activeBox = screen.getByTestId("pdf-evidence-box-R01");
      activeBox.getBoundingClientRect = () =>
        ({ left: 300, top: 320, width: 200, height: 32, right: 500, bottom: 352, x: 300, y: 320, toJSON: () => {} }) as DOMRect;

      await act(async () => {
        resizeCb?.(
          [{ contentRect: { width: 375, height: 500 } } as ResizeObserverEntry],
          {} as ResizeObserver
        );
      });

      expect(scrollToMock).toHaveBeenCalledWith(
        expect.objectContaining({ behavior: "auto" })
      );
      rafSpy.mockRestore();
      unmount();
    } finally {
      (globalThis as unknown as { ResizeObserver: typeof ResizeObserver | undefined }).ResizeObserver = origRO;
    }

    // 2) Mobile Landing polish: min-h-[44px] CTA, tightened ZH headline (text-[27px]), and concise mobile footer caption
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => jsonResp({ detail: "unauth" }, 401));
    render(wrapProviders(<LandingPage />, "zh-CN"));
    expect(screen.getByTestId("launch-demo-btn").className).toContain("min-h-[44px]");
    expect(screen.getByRole("heading", { level: 1 }).className).toContain("text-[27px]");
    expect(screen.getByText("原件红框定位")).toBeInTheDocument();
  });

  it("ColdStart-NewAudit-Sample-OCR: One-click sample loading, scanned B/L OCR opt-in, ?sample=1 auto-load, and image upload accept list", async () => {
    const loadSamplePayloads: Array<Record<string, unknown>> = [];
    const patchPayloads: Array<Record<string, unknown>> = [];

    const trapAudit = makeSampleAudit({ id: "aud_sample_trap", reference_no: "INV-2026-002" });
    const scannedAudit = makeSampleAudit({
      id: "aud_sample_scan",
      reference_no: "INV-SCAN-005",
      documents: [
        {
          id: "doc_scan_bl",
          doc_type: "BL",
          original_filename: "Scanned_BL_005.pdf",
          page_count: 1,
          parse_tier: "PENDING",
          gate_status: "SCANNED_PENDING",
          gate_error_code: null,
          is_external_readonly: true,
          sheet_names: [],
          sheet_selector: null,
          page_range: null,
          sha256_hash: "d".repeat(64),
        },
      ],
    });

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) return jsonResp({ user: makeUser() });
      if (url.includes("/api/v1/settings/quota")) {
        return jsonResp(
          makeQuota({
            plan_tier: "FREE",
            audits_limit: 10,
            l2_available: true,
            l2_pages_used: 2,
            l2_pages_limit: 10,
            l2_engine: "volcengine-doubao-vision",
          })
        );
      }
      if (url.includes("/api/v1/masters/parties")) return jsonResp({ total: 0, items: [] });
      if (url.includes("/api/v1/audits/load-sample") && init?.method === "POST") {
        const body = JSON.parse(String(init.body)) as Record<string, unknown>;
        loadSamplePayloads.push(body);
        if (body.sample_id === "case_05_scanned_bl") return jsonResp(scannedAudit);
        return jsonResp(trapAudit);
      }
      if (url.includes("/documents/doc_scan_bl") && init?.method === "PATCH") {
        const body = JSON.parse(String(init.body)) as Record<string, unknown>;
        patchPayloads.push(body);
        return jsonResp({
          ...scannedAudit.documents[0],
          parse_tier: "L2",
          gate_status: "PASSED_L2",
        });
      }
      return jsonResp({});
    });

    const first = render(wrapProviders(<NewAuditPage />));
    await waitFor(() => expect(screen.getByTestId("quick-sample-bar")).toBeInTheDocument());

    // File input accepts JPG/PNG/WebP in addition to PDF/Excel
    const fileInput = screen.getByTestId("audit-file-input") as HTMLInputElement;
    expect(fileInput.accept).toContain(".jpg");
    expect(fileInput.accept).toContain(".png");
    expect(fileInput.accept).toContain(".webp");
    expect(screen.getByTestId("download-sample-zip-link")).toHaveAttribute(
      "href",
      "/api/v1/demo/samples/bundle.zip"
    );

    // 1) Click 3-file trap sample button -> stages 3 ready documents & enables Run button
    fireEvent.click(screen.getByTestId("load-sample-trap-btn"));
    await waitFor(() => expect(screen.getByTestId("uploaded-doc-CI")).toBeInTheDocument());
    expect(screen.getByTestId("uploaded-doc-PL")).toBeInTheDocument();
    expect(screen.getByTestId("uploaded-doc-BL")).toBeInTheDocument();
    expect(loadSamplePayloads[0]).toEqual({ sample_id: "case_02_trap" });
    expect((screen.getByLabelText(/Shipment \/ Invoice Ref/i) as HTMLInputElement).value).toBe("INV-2026-002");
    expect(screen.getByTestId("start-audit-run-btn")).not.toBeDisabled();
    first.unmount();

    // 2) Test scanned B/L OCR sample + Authorize Vision OCR -> L2 OCR Ready badge
    const second = render(wrapProviders(<NewAuditPage />));
    await waitFor(() => expect(screen.getByTestId("load-sample-scanned-btn")).toBeInTheDocument());
    fireEvent.click(screen.getByTestId("load-sample-scanned-btn"));
    await waitFor(() => expect(screen.getByTestId("scanned-choice-card-BL")).toBeInTheDocument());
    expect(loadSamplePayloads[1]).toEqual({ sample_id: "case_05_scanned_bl", auto_authorize_l2: false });

    const authBtn = screen.getByTestId("authorize-ocr-btn-BL");
    expect(authBtn).not.toBeDisabled();
    expect(authBtn).toHaveTextContent(/8p left/i);
    fireEvent.click(authBtn);
    await waitFor(() => expect(screen.getByTestId("doc-l2-badge-BL")).toHaveTextContent("L2 OCR Ready"));
    expect(patchPayloads[0]).toEqual({ l2_authorized: true });
    second.unmount();

    // 3) ?sample=1 URL param auto-loads case_02_trap exactly once
    const prevCount = loadSamplePayloads.length;
    mockSearchParams = new URLSearchParams("sample=1");
    render(wrapProviders(<NewAuditPage />));
    await waitFor(() => expect(screen.getByTestId("uploaded-doc-CI")).toBeInTheDocument());
    expect(loadSamplePayloads.length).toBe(prevCount + 1);
    expect(loadSamplePayloads[loadSamplePayloads.length - 1]).toEqual({ sample_id: "case_02_trap" });
  });

  it("ColdStart-ImageViewer-DemoBridge-SettingsL2: ImageEvidenceViewer renders percentage red boxes & zoom; Demo banner links to editable copy; Settings shows L2 OCR badge", async () => {
    // 1) ImageEvidenceViewer standalone zoom, toggle, percentage boxes & external top pills
    const onOverlayClick = vi.fn();
    const imgRender = render(
      <I18nProvider initialLocale="en">
        <ImageEvidenceViewer
          streamUrl="/api/v1/audits/aud_img/documents/doc_photo/stream"
          filename="Invoice_Photo_01.jpg"
          activeOverlayId="f_r01"
          onOverlayClick={onOverlayClick}
          overlays={[
            {
              findingId: "f_r01",
              ruleId: "R01",
              rect: { kind: "pdf_rect", page: 1, x0: 0.25, y0: 0.4, x1: 0.75, y1: 0.48 },
              active: true,
              label: "Line 1 overcharge",
            },
            {
              findingId: "f_r14",
              ruleId: "R14",
              rect: { kind: "pdf_rect", page: 1, x0: 0.1, y0: 0.01, x1: 0.35, y1: 0.05 },
              active: false,
              label: "Top edge cartons",
            },
          ]}
        />
      </I18nProvider>
    );

    const imgEl = screen.getByRole("img", { name: "Invoice_Photo_01.jpg" });
    expect(imgEl).toHaveAttribute("src", "/api/v1/audits/aud_img/documents/doc_photo/stream");
    const boxR01 = screen.getByTestId("image-evidence-box-R01");
    expect(boxR01).toHaveAttribute("data-active", "true");
    expect(boxR01.style.left).toBe("25%");
    expect(boxR01.style.top).toBe("40%");
    expect(boxR01.style.width).toBe("50%");
    expect(boxR01.style.height).toBe("8%");
    expect(screen.getByTestId("image-pill-R01")).toHaveAttribute("data-placement", "above");
    expect(screen.getByTestId("image-pill-R14")).toHaveAttribute("data-placement", "below");

    fireEvent.click(boxR01);
    expect(onOverlayClick).toHaveBeenCalledWith("f_r01");

    // Zoom 150% updates stage width cleanly
    fireEvent.click(screen.getByTestId("image-zoom-150"));
    expect(screen.getByTestId("image-zoom-150")).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByTestId("image-evidence-stage").style.width).toBe("960px");

    // Toggle highlights off & back on
    fireEvent.click(screen.getByTestId("image-toggle-overlays-btn"));
    expect(screen.queryByTestId("image-evidence-box-R01")).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId("image-toggle-overlays-btn"));
    expect(screen.getByTestId("image-evidence-box-R01")).toBeInTheDocument();
    imgRender.unmount();

    // 2) AuditWorkbench renders ImageEvidenceViewer for .jpg documents & Demo banner editable copy bridge
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) return jsonResp({ detail: "unauth" }, 401);
      return jsonResp({});
    });
    const photoAudit = makeSampleAudit({
      is_demo: true,
      readonly: true,
      documents: [
        {
          id: "doc_ci_jpg",
          doc_type: "CI",
          original_filename: "CI_Mobile_Photo.jpg",
          page_count: 1,
          parse_tier: "L2",
          gate_status: "PASSED_L2",
          gate_error_code: null,
          is_external_readonly: false,
          sheet_names: [],
          sheet_selector: null,
          page_range: null,
          sha256_hash: "e".repeat(64),
        },
      ],
    });
    const wbUnauth = render(wrapProviders(<AuditWorkbench initialAudit={photoAudit} />));
    expect(screen.getByTestId("image-evidence-viewer")).toBeInTheDocument();
    expect(screen.getByTestId("demo-open-editable-copy-btn")).toHaveAttribute(
      "href",
      "/login?from=demo&redirect=%2Faudits%2Fnew%3Fsample%3D1"
    );
    wbUnauth.unmount();

    // Authenticated user on /audits/demo gets direct /audits/new?sample=1 link
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/auth/me")) return jsonResp({ user: makeUser() });
      if (url.includes("/api/v1/settings/quota")) return jsonResp(makeQuota({ l2_available: true, l2_engine: "doubao-vision" }));
      if (url.includes("/api/v1/settings/wipe-logs")) return jsonResp({ total: 0, items: [] });
      return jsonResp({});
    });
    const wbAuth = render(wrapProviders(<AuditWorkbench initialAudit={photoAudit} />));
    await waitFor(() =>
      expect(screen.getByTestId("demo-open-editable-copy-btn")).toHaveAttribute(
        "href",
        "/audits/new?sample=1"
      )
    );
    wbAuth.unmount();

    // 3) Settings page shows L2 Vision OCR status badge and updated Chinese tier names
    render(wrapProviders(<SettingsPage />, "zh-CN"));
    await waitFor(() => expect(screen.getByTestId("l2-ocr-status-badge")).toBeInTheDocument());
    expect(screen.getByTestId("l2-ocr-status-badge")).toHaveTextContent("L2 视觉 OCR 已就绪");
    expect(screen.getByTestId("settings-plans-grid")).toHaveTextContent("轻享版");
    expect(screen.getByTestId("settings-plans-grid")).toHaveTextContent("货代专业版");
    expect(screen.getByTestId("settings-plans-grid")).toHaveTextContent("团队版");
  });
});
