// SPDX-License-Identifier: MIT
// Zeal's app frame (zeal/frame.py): the top bar (views, Modules by class of
// output, Learn, Report, command bar, Tutorial, data, light / dark) and the
// pages behind it (Gen 4's offline page, ported): offline, in one HTML file,
// and on the host (/app).
const { test, expect } = require("@playwright/test");
const { execFileSync } = require("child_process");
const fs = require("fs");
const path = require("path");
const { ZEAL } = require("./harness");

const page_ = path.join(ZEAL, "build", "zeal-offline-app.html");
const SHOTS = path.join(ZEAL, "build", "screens");

test.beforeAll(() => {
  fs.mkdirSync(SHOTS, { recursive: true });
  execFileSync("python3", ["-m", "zeal", "offline", page_, "--templates", "ZEAL_STUDY,ZEAL_ADSL,AET01,AET02,KMG01,DMT01,DMT01_ARD,AET01_ARD,AET02_ARD",
    "--studies", "oncology,cardiology"], { cwd: ZEAL, stdio: "ignore" });
});

async function open(page) {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("file://" + page_);
  await page.waitForFunction(() => window.ZealPage && window.ZealPage.state && window.ZealPage.state.source, null, { timeout: 30000 });
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["canvas-main-"], null, { timeout: 30000 });
  return errors;
}
async function modules(page, group) {
  await page.click('[data-zl-menu="modules"] .zl-menu-toggle');
  await page.hover(`.zl-mega-group[data-group="${group}"] .zl-mega-head`);
  await expect(page.locator(`.zl-mega-group[data-group="${group}"] .zl-fly`)).toBeVisible();
}

test("offline: the top bar, the Modules menu by class of output, a template opened on the canvas with its wires", async ({ page }) => {
  const errors = await open(page);
  const top = page.locator(".zl-header");
  for (const t of ["Pipeline board", "Canvas", "TLG Catalog", "Modules", "Learn", "Report", "Tutorial", "Dark"]) await expect(top).toContainText(t);
  // the header's items line up (one row, centred on the bar)
  const mids = await page.locator(".zl-header .zl-navlink, .zl-header-right > *").evaluateAll((els) => els.map((e) => { const r = e.getBoundingClientRect(); return r.y + r.height / 2; }));
  expect(Math.max(...mids) - Math.min(...mids)).toBeLessThan(3);
  await modules(page, "adverse-events");
  await page.screenshot({ path: path.join(SHOTS, "app-modules-menu.png") });
  await page.locator('.zl-mega-group[data-group="adverse-events"] [data-bk-open="AET02"]').click();
  await expect(page.locator("#za-m-canvas")).toBeVisible();
  await expect(page.locator("#canvas-main-app .bk-block.bk-state-ok").first()).toBeVisible({ timeout: 30000 });
  // the wires are drawn (a colour, not none)
  const strokes = await page.locator("#canvas-main-app path.bk-wire").evaluateAll((els) => els.map((e) => getComputedStyle(e).stroke));
  expect(strokes.length).toBeGreaterThan(2);
  expect(strokes.every((s) => s !== "none")).toBe(true);
  // the Lines legend opens
  await page.locator("#canvas-main-app .bk-wire-legend summary").click();
  await expect(page.locator("#canvas-main-app .bk-wire-legend")).toHaveAttribute("open", "");
  // sections: Data, Layout & analyses, Output
  await expect(page.locator("#canvas-main-app .bk-section")).toHaveCount(3);
  // the code deck: two lines per tab, Python among them
  await page.locator('#canvas-main-app .bk-panel-tab[data-pane="code"]').click();
  const bars = page.locator("#canvas-main-app .bk-deck-bar");
  await expect(bars).toHaveCount(4);
  await expect(bars.nth(3)).toContainText("Python");
  expect(await bars.nth(0).locator(".bk-deck-bar-label").evaluate((el) => getComputedStyle(el).flexDirection)).toBe("column");
  await page.screenshot({ path: path.join(SHOTS, "app-canvas-aet02.png") });
  expect(errors).toEqual([]);
});

test("offline: the TLG Catalog, Learn ARD, Why ARD, the Visualizations, a classic module, an exploratory one", async ({ page }) => {
  const errors = await open(page);
  await page.click('[data-nav="catalog"]');
  await page.locator('.tn-tlg-item[data-value="AET02"]').click();
  await expect(page.locator("#tlg-output table.zeal-rtable")).toBeVisible();
  await expect(page.locator("#tlg-header")).toContainText("ARD Ready");
  await page.screenshot({ path: path.join(SHOTS, "app-catalog.png") });
  // Learn ARD: the inspector's rows, read back
  await page.click('[data-zl-menu="learn"] .zl-menu-toggle');
  await page.click('[data-za-go="#za-m-learn-ard"]');
  await expect(page.locator(".tn-learn-body table tbody tr").first()).toBeVisible({ timeout: 20000 });
  await page.locator(".tn-learn-body table tbody tr").first().click();
  await expect(page.locator(".tn-learn-anatomy-out")).toContainText("For ");
  await page.locator('.tn-learn-tab[data-learn-tab="code"]').click();
  await expect(page.locator(".tn-learn-code")).toHaveCount(3); // tern, cards, Python
  await page.screenshot({ path: path.join(SHOTS, "app-learn-ard.png") });
  await page.click('[data-zl-menu="learn"] .zl-menu-toggle');
  await page.click('[data-za-go="#za-m-why-ard"]');
  await expect(page.locator(".tn-story-title").first()).toContainText("Your tables are data.");
  // the Visualizations: Kaplan-Meier curves
  await modules(page, "data");
  await page.locator('.zl-mega-group[data-group="data"] [data-za-go="#za-m-visualizations"]').click();
  await expect(page.locator(".tn-viz-view svg").first()).toBeVisible();
  // a classic module: AE Summary, on the safety population, with its way to the canvas
  await modules(page, "adverse-events");
  await page.locator('.zl-mega-group[data-group="adverse-events"] .zl-fly-alt').first().click();
  await expect(page.locator("#za-m-safety-analysis-adverse-events-ae-summary .tn-bridge")).toContainText("The new way");
  await expect(page.locator("#za-m-safety-analysis-adverse-events-ae-summary .za-table")).toBeVisible();
  await expect(page.locator("#za-m-safety-analysis-adverse-events-ae-summary .za-side")).toContainText("SAFFL");
  // an exploratory module, its code in Python
  await modules(page, "exploratory");
  await page.locator('[data-za-go="#za-m-exploratory-analysis-distribution"]').click();
  await expect(page.locator("#za-m-exploratory-analysis-distribution .za-mod svg.tn-chart")).toBeVisible();
  await page.locator('#za-m-exploratory-analysis-distribution [data-za-act="code"]').click();
  await expect(page.locator(".modal.show pre")).toContainText("import matplotlib.pyplot as plt");
  await page.locator(".modal.show .btn-close").click();
  // Add to Report, then the Report
  await page.locator('#za-m-exploratory-analysis-distribution [data-za-act="report"]').click();
  await page.click('[data-zl-menu="report"] .zl-menu-toggle');
  await page.click('[data-za-go="#za-m-report"]');
  await expect(page.locator(".za-report-card")).toHaveCount(1);
  expect(errors).toEqual([]);
});

test("offline: the board runs its templates from the page, the Tutorial, the data, the command bar, light and dark", async ({ page }) => {
  const errors = await open(page);
  await modules(page, "adam");
  await page.locator('[data-zb-open="ZEAL_ADSL"]').click();
  await expect(page.locator("#za-m-pipeline-board")).toBeVisible();
  await expect(page.locator(".zb-lane-ds").first()).toHaveText("ADSL", { timeout: 20000 });
  await expect(page.locator(".zb-top")).toContainText("unchanged");
  await page.screenshot({ path: path.join(SHOTS, "app-board.png") });
  // the Tutorial: its lessons on the canvas page
  await page.locator(".zl-header .zl-tutorial-btn").click();
  await expect(page.locator('#zl-canvas-page .bk-view[data-view="tutorial"]')).toBeVisible();
  await expect(page.locator(".zl-header .zl-tutorial-btn")).toContainText("Back to my canvas");
  // the data: the sample studies carried by the page
  await page.locator(".zl-status").click();
  await expect(page.locator(".modal.show .za-source")).toHaveCount(3);
  await page.locator(".modal.show .za-source", { hasText: "HORIZON-Lung" }).click();
  await expect(page.locator(".zl-status .tn-status-source")).toContainText("HORIZON-Lung");
  // the command bar
  await page.keyboard.press("Control+k");
  await expect(page.locator(".tn-overlay:not([hidden])")).toHaveCount(1);
  await page.keyboard.press("Escape");
  // light / dark, from the top bar
  await page.locator("#zl-theme").click();
  await expect(page.locator("html")).toHaveAttribute("data-zl-theme", "dark");
  await expect(page.locator("#zl-theme .zl-theme-label")).toHaveText("Light");
  await page.screenshot({ path: path.join(SHOTS, "app-dark.png") });
  await page.locator("#zl-theme").click();
  await expect(page.locator("html")).toHaveAttribute("data-zl-theme", "light");
  expect(errors).toEqual([]);
});

test("the host's /app: the same pages on the host's data (its outputs and ARDs computed in Python)", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/app#/tlg-catalog");
  await page.waitForFunction(() => window.ZealPage && window.ZealPage.state && window.ZealPage.state.source, null, { timeout: 60000 });
  await page.locator('.tn-tlg-item[data-value="AET02"]').click();
  await expect(page.locator("#tlg-output table.zeal-rtable")).toBeVisible({ timeout: 60000 });
  await page.goto("/app#/learn-ard");
  await page.waitForFunction(() => window.ZealPage && window.ZealPage.state && window.ZealPage.state.source, null, { timeout: 60000 });
  await page.locator(".tn-learn-select").selectOption("AET02");
  await expect(page.locator(".tn-learn-body table tbody tr").first()).toBeVisible({ timeout: 60000 });
  // the top bar of every page: its Modules open the canvas on a template
  await page.goto("/");
  await modules(page, "efficacy");
  await page.locator('.zl-mega-group[data-group="efficacy"] a.zl-fly-main').first().click();
  await page.waitForURL(/\/canvas\?template=KMG01/);
  await expect(page.locator("#zc-app .bk-block").first()).toBeVisible({ timeout: 60000 });
  expect(errors).toEqual([]);
});
