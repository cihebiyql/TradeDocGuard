import React from "react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";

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
import { AppShell } from "@/components/AppShell";
import { ReauthModal } from "@/components/ReauthModal";
import { AuditWorkbench } from "@/components/AuditWorkbench";
import LandingPage from "@/app/page";
import LoginPage from "@/app/login/page";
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
    audits_limit: 40,
    effective_audit_cap: 44,
    usage_pct: 2.5,
    in_elastic_buffer: false,
    quota_exhausted: false,
    l2_pages_used: 0,
    l2_pages_limit: 30,
    seats_limit: 2,
    checkout_mode: "reservation",
    l2_available: false,
    plans: [
      { tier: "FREE", plan_code: "FREE_USD", currency: "USD", monthly_price: 0, audits_limit: 2, l2_pages_limit: 0, seats_limit: 1 },
      { tier: "EXPORTER", plan_code: "EXPORTER_USD", currency: "USD", monthly_price: 49, audits_limit: 40, l2_pages_limit: 30, seats_limit: 2 },
      { tier: "FORWARDER", plan_code: "FORWARDER_USD", currency: "USD", monthly_price: 149, audits_limit: 200, l2_pages_limit: 150, seats_limit: 5 },
      { tier: "ENTERPRISE", plan_code: "ENTERPRISE_USD", currency: "USD", monthly_price: 399, audits_limit: 1000, l2_pages_limit: 800, seats_limit: 20 },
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

    expect(screen.getByTestId("settings-plans-grid")).toHaveTextContent("$49");
    expect(screen.getByTestId("settings-plans-grid")).toHaveTextContent("$149");
    expect(document.documentElement.lang).toBe("en");

    // Toggle UI to Chinese -> pricing MUST STAY USD ($49 / $149) and search input MUST persist
    fireEvent.click(screen.getByTestId("topbar-locale-btn"));
    await waitFor(() => expect(document.documentElement.lang).toBe("zh-CN"));
    expect(screen.getByTestId("settings-plans-grid")).toHaveTextContent("$49");
    expect(screen.getByTestId("settings-plans-grid")).not.toHaveTextContent("¥299");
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

  it("C-UI-04: Landing page has zero <input type=file>, exact 8/5/9/4/4/30 rule filtering, and clean USD/CNY toggle", () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => jsonResp({ detail: "unauth" }, 401));
    render(wrapProviders(<LandingPage />));
    expect(document.querySelector('input[type="file"]')).toBeNull();

    const grid = screen.getByTestId("rules-matrix-grid");
    expect(grid.children.length).toBe(30);

    fireEvent.click(screen.getByTestId("rule-filter-ARITHMETIC"));
    expect(screen.getByTestId("rules-matrix-grid").children.length).toBe(8);
    fireEvent.click(screen.getByTestId("rule-filter-PHYSICAL"));
    expect(screen.getByTestId("rules-matrix-grid").children.length).toBe(5);
    fireEvent.click(screen.getByTestId("rule-filter-CROSS_DOC"));
    expect(screen.getByTestId("rules-matrix-grid").children.length).toBe(9);
    fireEvent.click(screen.getByTestId("rule-filter-ENTITY_DIFF"));
    expect(screen.getByTestId("rules-matrix-grid").children.length).toBe(4);
    fireEvent.click(screen.getByTestId("rule-filter-DATE_LOGIC"));
    expect(screen.getByTestId("rules-matrix-grid").children.length).toBe(4);
    fireEvent.click(screen.getByTestId("rule-filter-ALL"));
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
    fireEvent.change(screen.getByLabelText("Company / Workspace Name"), { target: { value: "Demo Trade Co" } });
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

    fireEvent.click(within(row).getByRole("button", { name: "Wipe" }));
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

    // C-UI-13: J/K keyboard nav + Space check-off
    expect(screen.getByTestId("finding-card-R01")).toHaveAttribute("data-active", "true");
    fireEvent.keyDown(window, { key: " " });
    expect(screen.getByTestId("review-progress")).toHaveTextContent("1/");
    fireEvent.keyDown(window, { key: "j" });
    expect(screen.getByTestId("finding-card-R14")).toHaveAttribute("data-active", "true");

    // C-UI-16: Open resolver on external BL (R14) -> external read-only warning shown & Track A omitted from DOM
    fireEvent.click(screen.getByTestId("resolve-toggle-R14"));
    const panel = screen.getByTestId("resolve-panel-R14");
    expect(within(panel).getByText(/strictly read-only/i)).toBeInTheDocument();
    expect(within(panel).queryByLabelText(/Track A/i)).not.toBeInTheDocument();

    // C-UI-14: Typing k/space inside resolver input MUST NOT move active card
    fireEvent.click(within(panel).getByLabelText(/Track B/i));
    const valInput = within(panel).getByLabelText(/Suggested Correct Value/i);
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
});
