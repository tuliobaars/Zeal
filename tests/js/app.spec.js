// SPDX-License-Identifier: MIT
// The header every page has (the Modules menu, the views, Learn, the Jump bar,
// the light / dark switch) and the app's pages on the host (/app): Learn ARD,
// Why ARD, the Visualizations, the exploratory and TLG modules, the report
// (zeal/shell.py, zeal/appframe.py, www/zeal_shell.js, zeal_app.js, zeal_pages.js).
const { test, expect } = require("./fixtures");  // Playwright's, with the scripts' coverage when asked
const path = require("path");
const { ZEAL } = require("./harness");

test("the Modules menu: classes, then their items; an item opens the canvas with its template's blocks", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/catalog");
  await page.locator(".zl-menu-modules > .zl-nav-btn").click();
  const mega = page.locator(".zl-mega");
  await expect(mega).toBeVisible();
  const classes = await page.locator(".zl-mm-class b").allTextContents();
  for (const c of ["Demographics", "Adverse Events", "Labs", "Efficacy", "Exploratory", "Visualizations", "ADaM Pipelines"]) expect(classes).toContain(c);
  await page.locator('.zl-mm-class[data-mm="adverse-events"]').hover();
  await expect(page.locator('.zl-mm-panel[data-mm="adverse-events"]')).toBeVisible();
  await expect(page.locator('.zl-mm-panel[data-mm="demographics"]')).toBeHidden();
  await page.screenshot({ path: path.join(ZEAL, "build", "screens", "header-modules.png") });
  await page.locator('.zl-mm-panel[data-mm="adverse-events"] .zl-mm-link', { hasText: "AE Summary" }).click();
  await expect(page).toHaveURL(/\/canvas\?template=AET01/);
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"] && window.zealCanvas.apps["zc-"].g.template === "AET01", null, { timeout: 30000 });
  await expect(page.locator("#zc-result table.zeal-rtable")).toBeVisible({ timeout: 60000 });
  expect(errors).toEqual([]);
});

test("the Jump bar (Ctrl+K) finds an output and opens it; the switch turns the pages dark", async ({ page }) => {
  await page.goto("/app#/learn-ard");
  await page.waitForFunction(() => document.documentElement.classList.contains("za-ready"));
  await page.keyboard.press("Control+k");
  await page.locator("#zl-jumpbox input").fill("kaplan meier plot");
  await expect(page.locator("#zl-jumpbox .zl-jump-item").first()).toContainText("Kaplan Meier Plot");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/template=KMG01/);
  const sw = page.locator("#zl-theme");
  await expect(sw).toHaveAttribute("role", "switch");
  const before = await page.locator("html").getAttribute("data-zl-theme");
  await sw.click();
  await expect(page.locator("html")).not.toHaveAttribute("data-zl-theme", before);
  await expect(sw).toHaveAttribute("aria-checked", before === "dark" ? "false" : "true");
  await sw.click();
});

test("Learn ARD on the host: the inspector reads a table's ARD, computed by the host", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/app#/learn-ard");
  await expect(page.locator("#za-m-learn-ard")).toBeVisible();
  await expect(page.locator(".tn-learn-kpi").first()).toBeVisible();
  // the four {cards} outputs are computed in the page; a tern table, by the host (/api/app/learn)
  await expect(page.locator(".tn-learn-body")).toContainText("statistics", { timeout: 30000 });
  await page.locator(".tn-learn-select").selectOption("AET02");
  await expect(page.locator(".tn-learn-body")).toContainText("statistics", { timeout: 60000 });
  await expect(page.locator(".tn-learn-body table tbody tr").first()).toBeVisible();
  await page.locator(".tn-learn-body table tbody tr").first().click();
  await expect(page.locator(".tn-learn-anatomy-out")).not.toContainText("Click a row");
  await page.screenshot({ path: path.join(ZEAL, "build", "screens", "app-learn-ard.png") });
  expect(errors).toEqual([]);
});

test("the Visualizations and an exploratory module, drawn in the page with the sidebar's filters", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/app#/visualizations");
  await expect(page.locator("#za-m-visualizations .tn-viz-pill")).toHaveCount(6, { timeout: 30000 });
  await expect(page.locator("#za-m-visualizations svg.tn-chart").first()).toBeVisible();
  await page.goto("/app#/m/distribution");
  const pane = page.locator('section[data-route="m/distribution"]');
  await expect(pane.locator(".za-encoding")).toBeVisible({ timeout: 30000 });
  await expect(pane.locator(".za-side-count")).toContainText("of");
  const n0 = await pane.locator(".za-side-count b").first().textContent();
  await pane.locator(".za-filter-level input").first().uncheck();
  await expect(pane.locator(".za-side-count b").first()).not.toHaveText(n0);
  await pane.locator(".za-filter-level input").first().check();
  // a TLG module's page: its table, and its way to the canvas
  await page.goto("/app#/m/ae-summary");
  const ae = page.locator('section[data-route="m/ae-summary"]');
  await expect(ae.locator(".za-bridge [data-bk-open]")).toBeVisible({ timeout: 30000 });
  await expect(ae.locator(".za-filter-fixed")).toContainText("SAFFL");
  await expect(ae.locator(".za-arm-table")).toBeVisible();
  await page.screenshot({ path: path.join(ZEAL, "build", "screens", "app-ae-summary.png") });
  // Add to report, then its preview
  await ae.locator('[data-za-act="report"]').click();
  await expect(page.locator(".zl-report-n")).toHaveText("1");
  await page.goto("/app#/report");
  await expect(page.locator(".za-report-card")).toHaveCount(1);
  await page.locator(".za-report-bar button", { hasText: "Reset" }).click();
  await expect(page.locator(".za-report-card")).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("Why ARD: the story, with the study's numbers", async ({ page }) => {
  await page.goto("/app#/why-ard");
  await expect(page.locator(".tn-story-title").first()).toContainText("Your tables are data.");
  await expect(page.locator(".tn-story-stat")).toHaveCount(4);
  await expect(page.locator(".tn-sl-table")).toContainText("A: Drug X");
});

test("the palette's lists: rows in alternating shades; the lines' legend opens", async ({ page }) => {
  await page.goto("/canvas");
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"]);
  const bg = await page.locator("#zc-app .bk-pal-sec").first().locator(".bk-pal-item").evaluateAll((els) => els.slice(0, 2).map((e) => getComputedStyle(e).backgroundColor));
  expect(bg[0]).not.toEqual(bg[1]);
  await page.locator("#zc-app .bk-wire-legend summary").click();
  await expect(page.locator("#zc-app .bk-wire-legend")).toHaveAttribute("open", "");
});

test("every page of the app draws on the host's data, without an error", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/app#/learn-ard");
  await page.waitForFunction(() => document.documentElement.classList.contains("za-ready"), null, { timeout: 60000 });
  const routes = await page.evaluate(() => [...document.querySelectorAll(".za-pane[data-route]")].map((x) => x.getAttribute("data-route")));
  expect(routes.length).toBeGreaterThan(40);
  for (const r of routes) {
    await page.evaluate((x) => window.Zeal.go(x), r);
    const pane = page.locator(`.za-pane[data-route="${r}"]`);
    await expect(pane).toBeVisible();
    if (r.startsWith("m/")) await expect(pane.locator(".za-mod > *").first()).toBeVisible({ timeout: 30000 });
    await expect(pane.locator(".bk-message")).toHaveCount(0);
  }
  expect(errors).toEqual([]);
});

test("the canvas's result goes into the report; the report's preview shows it", async ({ page }) => {
  await page.goto("/canvas");
  await page.evaluate(() => localStorage.removeItem("zeal:report"));
  await page.reload();
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"]);
  await page.evaluate(() => window.zealCanvas.apps["zc-"].loadTemplate("DMT01"));
  await expect(page.locator("#zc-result table.zeal-rtable")).toBeVisible({ timeout: 60000 });
  await page.locator("#zc-app .bk-btn-report").click();
  await expect(page.locator(".zl-report-n")).toHaveText("1");
  await page.goto("/app#/report");
  await expect(page.locator(".za-report-card")).toHaveCount(1);
  await expect(page.locator(".za-report-card header b")).toContainText("DMT01");
  await expect(page.locator(".za-report-card table").first()).toBeVisible();
  await page.locator(".za-report-bar button", { hasText: "Reset" }).click();
  await expect(page.locator(".zl-report-n")).toBeHidden();
});

test("the tools over graphs and tables: expand, download, pin", async ({ page }) => {
  await page.goto("/app#/visualizations");
  const chart = page.locator("#za-m-visualizations .tn-viz-view svg.tn-chart").first();
  await expect(chart).toBeVisible({ timeout: 30000 });
  await chart.hover();
  const bar = page.locator(".zt-hover");
  await expect(bar).toBeVisible();
  await bar.locator('[data-t="pin"]').click();
  await expect(page.locator(".zt-tray .zt-pin")).toHaveCount(1);
  const [svg] = await Promise.all([page.waitForEvent("download"), (async () => { await chart.hover(); await bar.locator('[data-t="svg"]').click(); })()]);
  expect(svg.suggestedFilename()).toMatch(/\.svg$/);
  await chart.hover();
  await bar.locator('[data-t="expand"]').click();
  await expect(page.locator("dialog.zt-viewer")).toBeVisible();
  await page.keyboard.press("Escape");
  // a table: CSV, and a second pin to compare
  await page.goto("/app#/m/ae-summary");
  const table = page.locator('section[data-route="m/ae-summary"] table.za-arm-table');
  await expect(table).toBeVisible({ timeout: 30000 });
  await table.hover();
  await expect(bar.locator('[data-t="csv"]')).toBeVisible();
  const [csv] = await Promise.all([page.waitForEvent("download"), bar.locator('[data-t="csv"]').click()]);
  expect(csv.suggestedFilename()).toMatch(/\.csv$/);
});
