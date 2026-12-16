import fs from "node:fs";
import path from "node:path";
import { test, expect, type Page, type Browser } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

const REPO_ROOT = path.resolve(__dirname, "..", "..");
const GOLDEN_DIR = path.join(REPO_ROOT, "fixtures", "golden");
const VISUAL_DIR = path.join(REPO_ROOT, "output", "tests", "visual");
fs.mkdirSync(VISUAL_DIR, { recursive: true });

const RUN_TAG = Date.now().toString(36);
const ACCOUNTS_STATE_PATH = path.join(REPO_ROOT, "frontend", "test-results", ".e2e_accounts.json");
let userSeq = 0;

function readSavedAccounts(): Record<string, string> {
  try {
    return JSON.parse(fs.readFileSync(ACCOUNTS_STATE_PATH, "utf-8")) as Record<string, string>;
  } catch {
    return {};
  }
}

function saveAccount(key: string, email: string): void {
  fs.mkdirSync(path.dirname(ACCOUNTS_STATE_PATH), { recursive: true });
  const cur = readSavedAccounts();
  cur[key] = email;
  fs.writeFileSync(ACCOUNTS_STATE_PATH, JSON.stringify(cur), "utf-8");
}

function nextEmail(prefix: string): string {
  userSeq += 1;
  return `${prefix}_${RUN_TAG}_${userSeq}@exporter.test`;
}

async function loginViaUI(page: Page, email: string, expectedUrl: RegExp = /\/audits/) {
  await page.goto("/login");
  await page.getByLabel(/Work Email|企业邮箱/i).fill(email);
  await page.getByLabel(/^Password$|^登录密码/i).fill("Trade2026");
  await page.getByTestId("auth-submit-btn").click();
  await page.waitForURL(expectedUrl);
}

function attachZeroErrorGuards(page: Page, opts: { allowNetworkErrors?: boolean } = {}) {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") {
      const txt = msg.text();
      if (opts.allowNetworkErrors && /Failed to load resource|401|503|ERR_FAILED|net::/i.test(txt)) {
        return;
      }
      consoleErrors.push(txt);
    }
  });
  page.on("pageerror", (err) => {
    pageErrors.push(err.message);
  });
  return {
    assertClean: () => {
      expect(consoleErrors, `Unexpected console.error: ${consoleErrors.join(" | ")}`).toEqual([]);
      expect(pageErrors, `Unexpected pageerror: ${pageErrors.join(" | ")}`).toEqual([]);
    },
  };
}

async function assertNoHorizontalOverflow(page: Page, label: string) {
  const dims = await page.evaluate(() => ({
    scrollW: document.documentElement.scrollWidth,
    clientW: document.documentElement.clientWidth,
  }));
  expect(dims.scrollW, `${label}: horizontal overflow ${dims.scrollW} > ${dims.clientW}`).toBeLessThanOrEqual(
    dims.clientW
  );
}

async function assertContrastZeroViolations(page: Page, routeName: string) {
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
    .analyze();
  const summary = results.violations.map(
    (v) =>
      `${v.id} (${v.impact}): ${v.nodes
        .slice(0, 3)
        .map((n) => `${n.target.join(" ")} (${n.failureSummary})`)
        .join("; ")}`
  );
  expect(results.violations, `WCAG A/AA violations on ${routeName}:\n${summary.join("\n")}`).toEqual([]);
}

async function registerViaUI(
  page: Page,
  email: string,
  opts: { fromDemo?: boolean; workspaceName?: string; billingRegion?: "INTL_USD" | "CN_CNY" } = {}
) {
  await page.goto(opts.fromDemo ? "/login?from=demo" : "/login");
  if (!opts.fromDemo) {
    await page.getByTestId("tab-register").click();
  }
  await page.getByLabel(/Company name|Company \/ Workspace Name|公司名称|公司/i).fill(opts.workspaceName || "Pacific Export Ltd");
  await page.getByLabel(/Work Email|企业邮箱/i).fill(email);
  if (opts.billingRegion) {
    await page.getByLabel(/Billing region|结算地区|结算区/i).selectOption(opts.billingRegion);
  }
  await page.getByLabel(/^Password$|^设置密码/i).fill("Trade2026");
  await page.getByLabel(/Confirm Password|确认密码/i).fill("Trade2026");
  await page.locator('input[type="checkbox"]').check();
  await page.getByTestId("auth-submit-btn").click();
  await page.waitForURL(opts.fromDemo ? /\/audits\/new/ : /\/audits/);
}

test.describe("TradeDocGuard Full-Stack E2E, Accessibility & Visual Verification (Zero Mock)", () => {
  test("E-FLOW-01 + E-FLOW-06 + P-PERF-06/08 + A-A11Y-01/10: Landing -> Demo Workbench (Real PDF/Red Box) -> Register(?from=demo) + Desktop/Mobile Zero Overflow & Contrast", async ({
    page,
    browser,
  }) => {
    const guards = attachZeroErrorGuards(page);

    // 1) Desktop 1280x720 Landing Page
    let workerStatus = 0;
    page.on("response", (resp) => {
      if (resp.url().includes("/pdf.worker.min.mjs")) {
        workerStatus = resp.status();
      }
    });

    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.locator('input[type="file"]')).toHaveCount(0);
    await assertNoHorizontalOverflow(page, "Landing 1280x720");
    await assertContrastZeroViolations(page, "/ (1280x720)");

    // Forbidden phrase compliance check on Landing & collapsed 6->30 rules check
    const landingText = await page.locator("body").innerText();
    expect(landingText).not.toMatch(/保证零不符点|物理粉碎/);
    await expect(page.getByTestId("rules-matrix-grid").locator("> div")).toHaveCount(6);
    await page.getByTestId("toggle-all-rules-btn").click();
    await expect(page.getByTestId("rules-matrix-grid").locator("> div")).toHaveCount(30);
    await page.getByTestId("toggle-all-rules-btn").click();
    await expect(page.getByTestId("rules-matrix-grid").locator("> div")).toHaveCount(6);

    await page.screenshot({ path: path.join(VISUAL_DIR, "01_landing_desktop_1280.png"), fullPage: false });

    // 1b) Desktop 1280x720 Chinese Landing Page
    await page.getByTestId("landing-locale-btn").click();
    await expect(page.locator("html")).toHaveAttribute("lang", "zh-CN");
    await expect(page.getByRole("heading", { level: 1 })).toContainText("发货前");
    await assertNoHorizontalOverflow(page, "Landing ZH 1280x720");
    await assertContrastZeroViolations(page, "/ ZH (1280x720)");
    await page.screenshot({ path: path.join(VISUAL_DIR, "01b_landing_zh_desktop_1280.png"), fullPage: false });
    // Restore EN for subsequent assertions
    await page.getByTestId("landing-locale-btn").click();
    await expect(page.locator("html")).toHaveAttribute("lang", "en");

    // 2) Mobile 375x667 Landing Page (EN + ZH) + above-the-fold worked example + Mobile Demo Workbench
    const mobileCtx = await browser.newContext({ viewport: { width: 375, height: 667 } });
    const mobilePage = await mobileCtx.newPage();
    const mobileGuards = attachZeroErrorGuards(mobilePage);
    await mobilePage.goto("/");
    await expect(mobilePage.getByTestId("launch-demo-btn")).toBeVisible();
    await assertNoHorizontalOverflow(mobilePage, "Landing 375x667");
    await mobilePage.screenshot({ path: path.join(VISUAL_DIR, "02_landing_mobile_375.png"), fullPage: false });
    await mobilePage.getByTestId("landing-locale-btn").click();
    await expect(mobilePage.locator("html")).toHaveAttribute("lang", "zh-CN");
    await assertNoHorizontalOverflow(mobilePage, "Landing ZH 375x667");
    await mobilePage.screenshot({ path: path.join(VISUAL_DIR, "02b_landing_zh_mobile_375.png"), fullPage: false });
    // Also verify Mobile 375x667 Workbench (P1-05)
    await mobilePage.getByTestId("launch-demo-btn").click();
    await mobilePage.waitForURL(/\/audits\/demo/);
    await expect(mobilePage.getByTestId("mobile-pane-switcher")).toBeVisible();
    await assertNoHorizontalOverflow(mobilePage, "/audits/demo 375x667");
    await mobilePage.screenshot({ path: path.join(VISUAL_DIR, "06c_workbench_mobile_375.png"), fullPage: false });
    mobileGuards.assertClean();
    await mobileCtx.close();

    // 3) Launch Demo & verify ZERO R17 false positive + Guided Bar + EN & ZH Workbench
    const t0 = Date.now();
    await page.getByTestId("launch-demo-btn").click();
    await page.waitForURL(/\/audits\/demo/);
    await expect(page.getByTestId("finding-card-R01")).toBeVisible();
    await expect(page.getByTestId("finding-card-R09")).toBeVisible();
    await expect(page.getByTestId("finding-card-R14")).toBeVisible();
    await expect(page.getByTestId("finding-card-R22")).toBeVisible();
    // P0-01 regression: ZERO false-positive R17!
    await expect(page.getByTestId("finding-card-R17")).toHaveCount(0);
    await expect(page.getByTestId("demo-guided-bar")).toBeVisible();
    await expect(page.getByTestId("demo-open-editable-copy-btn")).toBeVisible();
    await expect(page.getByTestId("pdf-evidence-viewer")).toBeVisible();
    // Wait for real PDF canvas to finish rendering
    await expect(page.getByText(/Rendering PDF page/i)).toHaveCount(0, { timeout: 15000 });
    const demoElapsed = Date.now() - t0;
    expect(demoElapsed).toBeLessThan(10000);

    // Verify local pdf.worker.min.mjs loaded with 200 (zero external CDN)
    expect(workerStatus).toBe(200);
    // Sidebar auto-collapsed to 56px on /audits/demo
    const sidebarBox = await page.getByTestId("app-sidebar").boundingBox();
    expect(sidebarBox?.width).toBeCloseTo(56, 0);
    await assertNoHorizontalOverflow(page, "/audits/demo 1280x720");
    await assertContrastZeroViolations(page, "/audits/demo");
    await page.screenshot({ path: path.join(VISUAL_DIR, "06_workbench_demo_pdf_1280.png"), fullPage: false });

    // Switch Demo to ZH and capture 06b_workbench_demo_zh_1280.png (verify pure Chinese summaries)
    await page.getByTestId("topbar-locale-btn").click();
    await expect(page.locator("html")).toHaveAttribute("lang", "zh-CN");
    await expect(page.getByTestId("finding-card-R01")).toContainText(/发票第\s*1\s*行|多算|差额/);
    await assertContrastZeroViolations(page, "/audits/demo ZH");
    await page.screenshot({ path: path.join(VISUAL_DIR, "06b_workbench_demo_zh_1280.png"), fullPage: false });
    await page.getByTestId("topbar-locale-btn").click();
    await expect(page.locator("html")).toHaveAttribute("lang", "en");

    // Switch doc tabs & verify Excel grid + Amendment 3-mode preview
    await page.getByTestId("doc-tab-PL").click();
    await expect(page.getByTestId("excel-evidence-viewer")).toBeVisible();
    await page.getByTestId("open-amendment-btn").click();
    await expect(page.getByTestId("amendment-preview-text")).toBeVisible();
    await page.getByTestId("amend-lang-zh").click();
    await expect(page.getByTestId("amendment-preview-text")).toContainText(/勘误|建议|请核对/);
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("amendment-preview-text")).toHaveCount(0);

    // Demo locks mutating buttons
    await expect(page.getByTestId("open-export-btn")).toBeDisabled();
    await expect(page.getByTestId("promote-masters-btn")).toBeDisabled();

    // 4) Follow Demo banner -> /login?from=demo -> Register -> lands on /audits/new
    await page.getByRole("link", { name: /Register & Upload Real Docs/i }).click();
    await page.waitForURL(/\/login\?from=demo/);
    await expect(page.getByTestId("demo-return-banner")).toBeVisible();
    await assertContrastZeroViolations(page, "/login?from=demo");
    await page.screenshot({ path: path.join(VISUAL_DIR, "03_login_1280.png"), fullPage: false });

    const email = nextEmail("flow1");
    saveAccount("flow1", email);
    await registerViaUI(page, email, { fromDemo: true });
    await expect(page.getByTestId("quota-pill")).toContainText("0/10");
    await expect(page.getByTestId("quick-sample-bar")).toBeVisible();
    await expect(page.getByTestId("load-sample-trap-btn")).toBeVisible();
    await expect(page.getByTestId("download-sample-zip-link")).toBeVisible();
    await expect(page.getByTestId("retention-promise-bar")).toBeVisible();
    guards.assertClean();
  });

  test("E-FLOW-02 + E-FLOW-03 + E-FLOW-04 + A-A11Y-02/03/04/05/09: Real case_02 Upload -> 30 Rules -> J/K/Space -> Track A/B -> Amendment -> Watermarked PDF -> Masters -> Atomic Wipe & 180d SHA-256 Receipt", async ({
    page,
    context,
  }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    const guards = attachZeroErrorGuards(page);

    const email = nextEmail("flow2");
    saveAccount("flow2", email);
    await registerViaUI(page, email, { fromDemo: true, workspaceName: "Shenzhen Precision Export Co." });

    // Upload real golden case_02 files
    const case02 = path.join(GOLDEN_DIR, "case_02_math_and_weight_trap");
    const fileInput = page.getByTestId("audit-file-input");
    await fileInput.setInputFiles([
      path.join(case02, "CI_2026_002.pdf"),
      path.join(case02, "PL_2026_002.xlsx"),
      path.join(case02, "Draft_BL_2026_002.pdf"),
    ]);

    await expect(page.getByTestId("uploaded-doc-CI")).toBeVisible();
    await expect(page.getByTestId("uploaded-doc-PL")).toBeVisible();
    await expect(page.getByTestId("uploaded-doc-BL")).toBeVisible();
    // P0-1 regression: explicitly enter Shipment / Invoice Ref before starting pre-check
    await page.getByLabel(/Shipment \/ Invoice Ref/i).fill("INV-2026-002");
    await assertContrastZeroViolations(page, "/audits/new");
    await page.screenshot({ path: path.join(VISUAL_DIR, "05_audits_new_1280.png"), fullPage: false });

    // Run real 30-rule deterministic check
    await page.getByTestId("start-audit-run-btn").click();
    await page.waitForURL(/\/audits\/[a-f0-9-]+/);
    const auditUrl = page.url();
    const auditId = auditUrl.split("/").pop()!;

    await expect(page.getByTestId("finding-card-R01")).toBeVisible();
    await expect(page.getByTestId("finding-card-R09")).toBeVisible();
    await expect(page.getByTestId("finding-card-R14")).toBeVisible();
    await expect(page.getByTestId("quota-pill")).toContainText("1/10");

    // Verify zero translateY physics & reduced-motion compliance (A-A11Y-09)
    await page.getByTestId("finding-card-R01").hover();
    const cardTransform = await page.getByTestId("finding-card-R01").evaluate((el) => getComputedStyle(el).transform);
    expect(cardTransform).toBe("none");

    await page.emulateMedia({ reducedMotion: "reduce" });
    const rmStyle = await page.getByTestId("finding-card-R01").evaluate((el) => ({
      anim: getComputedStyle(el).animationName,
      trans: getComputedStyle(el).transitionDuration,
    }));
    expect(rmStyle.anim).toBe("none");
    expect(rmStyle.trans).toBe("0s");
    await page.emulateMedia({ reducedMotion: "no-preference" });

    // Click R09 to switch right pane to Excel grid & capture screenshot 07
    await page.getByTestId("finding-card-R09").click();
    await expect(page.getByTestId("excel-evidence-viewer")).toBeVisible();
    await expect(page.getByTestId("excel-active-cell-pill")).toBeVisible();
    await page.waitForTimeout(100);
    await page.screenshot({ path: path.join(VISUAL_DIR, "07_workbench_excel_1280.png"), fullPage: false });

    // Keyboard J/K/Space persistence across reload (A-A11Y-03 / E-FLOW-02)
    await page.getByTestId("finding-card-R01").click();
    await page.keyboard.press("Space");
    await expect(page.getByTestId("review-progress")).toContainText("1/");
    await page.reload();
    await expect(page.getByTestId("review-progress")).toContainText("1/");

    // Track A free parser fix on R01 -> exact true value 18500.00 turns R01 green ("Reading Corrected") & quota stays 1/2
    await page.getByTestId("resolve-toggle-R01").click();
    const panelR01 = page.getByTestId("resolve-panel-R01");
    await panelR01.getByTestId("track-parser-fix").check();
    const valInput = panelR01.getByLabel(/Source value shown on document|True Source Value|原件显示的真实值/i);
    await valInput.fill("18500.00");
    // Input guard check (A-A11Y-04): typing space inside input doesn't move focus
    await valInput.type(" ");
    await valInput.fill("18500.00");
    await panelR01.getByRole("button", { name: /Save & Recheck|Save & Free Re-run/i }).click();
    await expect(page.getByTestId("workbench-toast")).toBeVisible();
    await expect(page.getByTestId("quota-pill")).toContainText("1/10");
    await page.getByRole("button", { name: /All \(30\)/i }).click();
    await expect(page.getByTestId("finding-card-R01")).toContainText(/Reading Corrected|Parser Fixed/i);
    await page.getByRole("button", { name: /Alerts \(/i }).click();

    // Track B on external Draft B/L (R14): select Draft B/L -> locked read-only, enters amendment
    await page.getByTestId("resolve-toggle-R14").click();
    const panelR14 = page.getByTestId("resolve-panel-R14");
    const targetSelect = panelR14.getByLabel(/Field to review|Target Document|Document & field|Document/i).first();
    const blVal = await targetSelect.locator("option", { hasText: /BL|B\/L|Bill of Lading|Read-Only/i }).first().getAttribute("value");
    expect(blVal).toBeTruthy();
    await targetSelect.selectOption(blVal!);
    await expect(panelR14.getByText(/strictly read-only/i)).toBeVisible();
    await panelR14.getByTestId("track-document-defect").check();
    await panelR14.getByLabel(/Requested correct value|Suggested Correct Value/i).fill("120 CTNS");
    await panelR14.getByRole("button", { name: /^Confirm$/i }).click();
    await expect(page.getByTestId("finding-card-R14")).toContainText(/Original Error Confirmed|Confirmed Defect|Correction Requested/i);

    // E-FLOW-03: Three-mode Amendment copy + Watermarked Draft PDF download
    await page.getByTestId("open-amendment-btn").click();
    await expect(page.getByTestId("amendment-preview-text")).toContainText(/120 CTNS|R14/);
    await page.getByRole("button", { name: /Copy Full Notice/i }).click();
    await expect(page.getByTestId("workbench-toast")).toBeVisible();
    await page.keyboard.press("Escape");

    // Export Draft PDF with mandatory human_verified checkbox
    await page.getByTestId("open-export-btn").click();
    await expect(page.getByTestId("confirm-export-pdf-btn")).toBeDisabled();
    await page.getByTestId("human-verified-checkbox").check();
    const downloadPromise = page.waitForEvent("download");
    await page.getByTestId("confirm-export-pdf-btn").click();
    const download = await downloadPromise;
    const dlPath = await download.path();
    expect(dlPath).toBeTruthy();
    const pdfHeader = fs.readFileSync(dlPath!).subarray(0, 5).toString("ascii");
    expect(pdfHeader).toBe("%PDF-");

    // Promote Masters -> visit /masters -> verify sidebar restored to 220px
    await page.getByTestId("promote-masters-btn").click();
    await expect(page.getByTestId("workbench-toast")).toBeVisible();
    await page.getByRole("link", { name: "Master Parties & HS" }).click();
    await page.waitForURL(/\/masters/);
    const mastersSidebar = await page.getByTestId("app-sidebar").boundingBox();
    expect(mastersSidebar?.width).toBeCloseTo(220, 0);
    await expect(page.locator("table tbody tr").first()).toBeVisible();
    // P1-2 regression: SHIPPER 'CO., LTD.' MUST stay intact without truncation at comma!
    await expect(page.locator("table")).toContainText("NINGBO PRECISION FASTENERS CO., LTD.");
    await assertNoHorizontalOverflow(page, "/masters 1280x720");
    await assertContrastZeroViolations(page, "/masters");
    await page.screenshot({ path: path.join(VISUAL_DIR, "08_masters_1280.png"), fullPage: false });

    // Visit /audits list before wipe & capture screenshot 04
    await page.getByRole("link", { name: "Audit Tasks" }).click();
    await page.waitForURL(/\/audits$/);
    const rowEl = page.getByTestId(`audit-row-${auditId}`);
    await expect(rowEl).toBeVisible();
    await expect(rowEl.getByTestId("status-badge")).toHaveCount(1);
    // P0-07 regression: Exported audit with unresolved P0 MUST show truthful critical status + Draft exported (NEVER green Verified & Exported!)
    await expect(rowEl.getByTestId("status-badge")).toContainText(/Critical|Fatal/i);
    await expect(rowEl).toContainText(/Draft exported/i);
    await expect(page.getByTestId("status-pill-EXPORTED")).toContainText("(1)");
    await assertNoHorizontalOverflow(page, "/audits 1280x720");
    await assertContrastZeroViolations(page, "/audits");
    await page.screenshot({ path: path.join(VISUAL_DIR, "04_audits_list_1280.png"), fullPage: false });

    // E-FLOW-04: Return to audit via explicit accessible Review link -> Single-Audit Atomic Wipe -> Clean Dedicated Receipt View
    await rowEl.getByRole("link", { name: /Review|View|Open/i }).click();
    await page.waitForURL(new RegExp(`/audits/${auditId}`));
    await page.getByTestId("open-wipe-btn").click();
    await expect(page.getByTestId("confirm-wipe-btn")).toBeDisabled();
    await page.getByTestId("wipe-confirm-checkbox").check();
    await page.getByTestId("confirm-wipe-btn").click();
    await expect(page.getByTestId("wiped-receipt-panel")).toBeVisible();
    // Dedicated receipt view hides dead operational action buttons
    await expect(page.getByTestId("open-amendment-btn")).toHaveCount(0);
    await assertContrastZeroViolations(page, "/audits/[wiped]");
    await page.screenshot({ path: path.join(VISUAL_DIR, "10_wiped_receipt_1280.png"), fullPage: false });

    await page.reload();
    await expect(page.getByTestId("wiped-receipt-panel")).toBeVisible();
    // Direct export API call on WIPED audit MUST be rejected (409/410/422) via Playwright APIRequestContext
    const csrfCookie = (await context.cookies()).find((c) => c.name === "tdg_csrf")?.value || "";
    const exportResp = await page.request.post(`/api/v1/audits/${auditId}/export/draft-pdf`, {
      headers: { "X-CSRF-Token": decodeURIComponent(csrfCookie) },
      data: { human_verified: true, include_docs: ["CI"] },
    });
    expect([409, 410, 422]).toContain(exportResp.status());

    // Check /settings 180-day wipe log shows MANUAL_SINGLE & capture screenshot 09
    await page.getByRole("link", { name: "Quota & Privacy" }).click();
    await page.waitForURL(/\/settings/);
    await expect(page.getByText("MANUAL_SINGLE")).toBeVisible();
    await assertNoHorizontalOverflow(page, "/settings 1280x720");
    await assertContrastZeroViolations(page, "/settings");
    await page.screenshot({ path: path.join(VISUAL_DIR, "09_settings_1280.png"), fullPage: false });

    guards.assertClean();
  });

  test("E-FLOW-05 + E-FLOW-07 + E-FLOW-09: case_03 L/C 4-file boundary (R24 Diff, R27 P1 Waive, R28 P0) + case_05 Encrypted/Corrupt/Scanned 0-deduction + case_01 Clean Pass", async ({
    page,
  }) => {
    const guards = attachZeroErrorGuards(page, { allowNetworkErrors: true });
    const email = nextEmail("flow5");
    await registerViaUI(page, email, { fromDemo: true, workspaceName: "Ningbo LC Traders" });

    // E-FLOW-07: Upload case_05 encrypted + corrupt -> blocked with 0 quota deduction
    const case05 = path.join(GOLDEN_DIR, "case_05_corrupt_and_scanned");
    const fileInput = page.getByTestId("audit-file-input");
    await fileInput.setInputFiles([
      path.join(case05, "CI_encrypted.pdf"),
      path.join(case05, "PL_corrupt.pdf"),
    ]);
    await expect(page.getByText(/0 quota deducted|不扣除票次额度/i).first()).toBeVisible();
    await expect(page.getByTestId("quota-pill")).toContainText("0/10");

    // Start fresh on /audits/new for case_03 L/C 4-file test
    await page.goto("/audits/new");
    const case03 = path.join(GOLDEN_DIR, "case_03_lc_entity_date_drift");
    await page.getByTestId("audit-file-input").setInputFiles([
      path.join(case03, "CI_2026_003.pdf"),
      path.join(case03, "PL_2026_003.xlsx"),
      path.join(case03, "Draft_BL_2026_003.pdf"),
      path.join(case03, "LC_MT700_2026_003.pdf"),
    ]);
    await expect(page.getByTestId("uploaded-doc-LC")).toBeVisible();
    // Auto-switched to LC mode
    await expect(page.getByLabel(/L\/C Amount Tolerance|信用证溢短装/i)).toBeVisible();
    await page.getByTestId("start-audit-run-btn").click();
    await page.waitForURL(/\/audits\/[a-f0-9-]+/);

    await expect(page.getByTestId("finding-card-R20")).toBeVisible();
    await expect(page.getByTestId("finding-card-R24")).toBeVisible();
    await expect(page.getByTestId("finding-card-R27")).toBeVisible();
    await expect(page.getByTestId("finding-card-R28")).toBeVisible();

    // R24 renders semantic <del> with line-through (A-A11Y-02)
    const delEl = page.getByTestId("finding-card-R24").locator("del").first();
    await expect(delEl).toBeVisible();
    const textDec = await delEl.evaluate((el) => getComputedStyle(el).textDecorationLine);
    expect(textDec).toContain("line-through");

    // R27 (P1) is waivable; waive with valid reason -> WAIVED
    await page.getByTestId("resolve-toggle-R27").click();
    const p27 = page.getByTestId("resolve-panel-R27");
    await p27.getByTestId("track-waive").check();
    await p27.getByLabel(/Review justification|Justification/i).fill("Buyer confirmed invoice issued after B/L");
    await p27.getByRole("button", { name: /^Confirm$/i }).click();
    await expect(page.getByTestId("finding-card-R27")).toContainText(/Waived/i);

    // E-FLOW-09: Clean case_01 -> AUDITED_PASS all green (uses 2nd of 10 free beta audits)
    await page.goto("/audits/new");
    const case01 = path.join(GOLDEN_DIR, "case_01_clean_tt");
    await page.getByTestId("audit-file-input").setInputFiles([
      path.join(case01, "CI_2026_001.pdf"),
      path.join(case01, "PL_2026_001.xlsx"),
      path.join(case01, "Draft_BL_2026_001.pdf"),
    ]);
    await page.getByTestId("start-audit-run-btn").click();
    await page.waitForURL(/\/audits\/[a-f0-9-]+/);
    await expect(page.getByText(/^Passed$|全部通过/i).first()).toBeVisible();
    await expect(page.getByRole("button", { name: /Alerts \(0\)/i })).toBeVisible();

    guards.assertClean();
  });

  test("E-FLOW-08 + E-FLOW-10 + E-FLOW-11 + E-FLOW-12 + A-A11Y-06: case_04 Page-2 $0.10 + 401 Keep-Alive Reauth + Locale/Currency Decoupling + Boss-Pay Incognito + Cross-Tenant Isolation + PDF Local Abort Retry", async ({
    page,
    browser,
    context,
  }) => {
    const guards = attachZeroErrorGuards(page, { allowNetworkErrors: true });
    const saved = readSavedAccounts();
    expect(saved.flow1).toBeTruthy();
    await loginViaUI(page, saved.flow1, /\/audits/);
    await page.goto("/audits/new");

    // Upload case_04 35-SKU multipage
    const case04 = path.join(GOLDEN_DIR, "case_04_multipage_complex");
    await page.getByTestId("audit-file-input").setInputFiles([
      path.join(case04, "CI_2026_004_MultiPage.pdf"),
      path.join(case04, "PL_2026_004_MultiPage.xlsx"),
      path.join(case04, "Draft_BL_2026_004.pdf"),
    ]);

    let sawAcceptRanges = false;
    page.on("response", (resp) => {
      if (resp.url().includes("/documents/") && resp.url().includes("/stream")) {
        const ar = resp.headers()["accept-ranges"] || "";
        if (ar.toLowerCase().includes("bytes")) sawAcceptRanges = true;
      }
    });

    await page.getByTestId("start-audit-run-btn").click();
    await page.waitForURL(/\/audits\/[a-f0-9-]+/);
    const auditUrlA = page.url();

    await expect(page.getByTestId("finding-card-R01")).toBeVisible();
    await expect(page.getByTestId("pdf-page-input")).toHaveAttribute("max", "2");
    await expect(page.getByTestId("pdf-evidence-box-R01")).toBeVisible();
    // Flip to Page 2 and back to Page 1 to verify multipage range navigation without re-fetching
    await page.getByRole("button", { name: "Next page" }).click();
    await expect(page.getByTestId("pdf-page-input")).toHaveValue("2");
    await page.getByRole("button", { name: "Previous page" }).click();
    await expect(page.getByTestId("pdf-page-input")).toHaveValue("1");
    expect(sawAcceptRanges).toBe(true);

    // E-FLOW-08 & A-A11Y-06: Simulate 401 expiry while holding unsaved resolver draft -> ReauthModal keeps draft & blocks Esc
    await page.getByTestId("resolve-toggle-R01").click();
    const p01 = page.getByTestId("resolve-panel-R01");
    await p01.getByTestId("track-parser-fix").check();
    await p01.getByLabel(/Source value shown on document|True Source Value/i).fill("999.90");
    await context.clearCookies();

    await p01.getByRole("button", { name: /Save & Recheck|Save & Free Re-run/i }).click();
    const reauthDialog = page.getByRole("alertdialog");
    await expect(reauthDialog).toBeVisible();
    expect(page.url()).toBe(auditUrlA); // MUST NOT redirect to /login!
    await page.keyboard.press("Escape");
    await expect(reauthDialog).toBeVisible(); // Esc strictly blocked!

    await reauthDialog.getByLabel(/^Password$/i).fill("Trade2026");
    await reauthDialog.getByRole("button", { name: /Sign In & Continue/i }).click();
    await expect(reauthDialog).toHaveCount(0);
    await expect(page.getByTestId("workbench-toast")).toBeVisible();

    // E-FLOW-12: Single network abort on right-pane PDF stream -> local Retry card recovers cleanly
    let abortedOnce = false;
    await page.route("**/api/v1/audits/*/documents/*/stream", async (route) => {
      if (!abortedOnce) {
        abortedOnce = true;
        await route.abort("failed");
      } else {
        await route.continue();
      }
    });
    await page.getByTestId("doc-tab-BL").click();
    await expect(page.getByTestId("pdf-local-error")).toBeVisible();
    // Left pane remains fully interactive
    await page.keyboard.press("Space");
    await page.getByRole("button", { name: /Retry Load/i }).click();
    await expect(page.getByTestId("pdf-local-error")).toHaveCount(0);
    await page.unroute("**/api/v1/audits/*/documents/*/stream");

    // E-FLOW-10: /settings Locale/Currency decoupling + Boss-Pay Link opened in fresh incognito context + Reservation upgrade
    await page.getByRole("link", { name: "Quota & Privacy" }).click();
    await page.waitForURL(/\/settings/);
    await expect(page.getByTestId("settings-plans-grid")).toContainText("$9");
    await page.getByTestId("topbar-locale-btn").click();
    await expect(page.locator("html")).toHaveAttribute("lang", "zh-CN");
    await expect(page.getByTestId("settings-plans-grid")).toContainText("$9"); // Still USD!
    await expect(page.getByTestId("settings-plans-grid")).not.toContainText("¥29");
    await page.getByTestId("topbar-locale-btn").click();
    await expect(page.locator("html")).toHaveAttribute("lang", "en");

    // Generate Boss-Pay Link & open in clean unauthenticated incognito context
    await page.getByTestId("boss-pay-btn").click();
    const bossPath = (await page.locator("div.break-all").innerText()).trim();
    expect(bossPath).toMatch(/^\/pay\//);
    const bossCtx = await browser.newContext();
    const bossPage = await bossCtx.newPage();
    const bossGuards = attachZeroErrorGuards(bossPage);
    await bossPage.goto(bossPath);
    await expect(bossPage.getByRole("heading", { level: 1 })).toContainText(/Plan Upgrade Request|Upgrade Request/i);
    const bossBody = await bossPage.locator("body").innerText();
    expect(bossBody).not.toContain("Alpha Global Logistics"); // Zero commercial plaintext!
    bossGuards.assertClean();
    await bossCtx.close();
    await page.keyboard.press("Escape");

    // Admin retention change 7d -> 24h syncs to /audits/new + WIPE ALL exact phrase
    await page.getByLabel("24 Hours").click();
    await page.getByTestId("save-retention-btn").click();
    await expect(page.getByTestId("save-retention-btn")).toBeDisabled();

    await page.getByTestId("open-wipe-all-btn").click();
    await page.getByTestId("wipe-all-phrase-input").fill("WIPE ALL");
    await page.locator('[role="alertdialog"] input[type="checkbox"]').check();
    await page.getByTestId("confirm-wipe-all-btn").click();
    await expect(page.getByText("MANUAL_ALL")).toBeVisible();

    // E-FLOW-11: Cross-tenant Workspace B visiting Workspace A's audit sees unified safe empty state
    const ctxB = await browser.newContext();
    const pageB = await ctxB.newPage();
    // Unauthenticated /masters -> redirects to /login?redirect=/masters
    await pageB.goto("/masters");
    await pageB.waitForURL(/\/login\?redirect=/);
    await pageB.getByLabel(/Work Email|企业邮箱/i).fill(saved.flow2);
    await pageB.getByLabel(/^Password$|^登录密码/i).fill("Trade2026");
    await pageB.getByTestId("auth-submit-btn").click();
    await pageB.waitForURL((u) => u.pathname === "/masters");
    await pageB.goto(auditUrlA);
    await expect(pageB.getByRole("heading", { name: /Audit Not Accessible|无法访问该审单票次/i })).toBeVisible();
    await ctxB.close();

    guards.assertClean();
  });
});
