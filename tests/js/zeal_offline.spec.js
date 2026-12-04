// SPDX-License-Identifier: MIT
// Zeal's offline page (python -m zeal offline: index.html): one HTML file, no
// server; the same header and pages as the host's, the canvas answered by its
// stand-in from what the Python runtime computed when the page was built.
const { test, expect } = require("@playwright/test");
const { execFileSync } = require("child_process");
const fs = require("fs");
const path = require("path");
const { ZEAL } = require("./harness");

const page_ = path.join(ZEAL, "build", "zeal-offline-test.html");

test.beforeAll(() => {
  fs.mkdirSync(path.dirname(page_), { recursive: true });
  execFileSync("python3", ["-m", "zeal", "offline", page_, "--templates", "ZEAL_STUDY,AET02,KMG01,AEL01,DMT01_ARD,ZEAL_SDTM_AET02", "--studies", "oncology", "--no-learn"], { cwd: ZEAL, stdio: "ignore" });
}, 180000);

test("the offline page opens from a file and shows a TLG template's blocks, result and code", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("file://" + page_);
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["canvas-main-"], null, { timeout: 30000 });
  await page.evaluate(() => window.zealCanvas.apps["canvas-main-"].loadTemplate("AET02"));
  await expect(page.locator(".bk-block").first()).toBeVisible({ timeout: 30000 });
  const n = await page.locator(".bk-block").count();
  expect(n).toBeGreaterThan(10);
  await expect(page.locator(".bk-block.bk-state-ok")).toHaveCount(n);
  await expect(page.locator("#canvas-main-result table.zeal-rtable")).toBeVisible({ timeout: 30000 });
  // the code deck: R v1, R v2.0, SAS and Python (the Python the build ran)
  await page.locator('#canvas-main-app .bk-panel-tab[data-pane="code"]').click();
  const cards = await page.evaluate(() => Object.keys(window.zealCanvas.apps["canvas-main-"].deck.cards));
  expect(cards).toEqual(["r1", "r2", "sas", "python"]);
  const py = await page.evaluate(() => window.zealCanvas.apps["canvas-main-"].deck.cards.python.code);
  expect(py).toContain("z.build_table(");
  await page.screenshot({ path: path.join(ZEAL, "build", "screens", "offline-aet02.png") });
  expect(errors).toEqual([]);
});

test("the offline page is the app: its header, the Modules menu, Learn ARD, the Tutorial, the data sources, the lines", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("file://" + page_);
  await page.waitForFunction(() => document.documentElement.classList.contains("za-ready"), null, { timeout: 30000 });
  // the header: as the host's, its links the page's own views
  await expect(page.locator(".zl-header .zl-logo")).toBeVisible();
  await expect(page.locator('.zl-nav > a[data-nav="canvas"]')).toHaveAttribute("href", "#/canvas");
  await expect(page.locator(".zl-offline-badge")).toBeVisible();
  // the header's items stay on one row, none over another
  const boxes = await page.locator(".zl-header > *, .zl-header-right > *").evaluateAll((els) => els.filter((e) => e.offsetParent).map((e) => { const r = e.getBoundingClientRect(); return [r.left, r.right, r.top, r.bottom]; }));
  for (const b of boxes) { expect(b[2]).toBeGreaterThanOrEqual(0); expect(b[3]).toBeLessThanOrEqual(57); }
  // the Modules menu: an item opens the canvas with the template's blocks
  await page.locator(".zl-menu-modules > .zl-nav-btn").click();
  await page.locator('.zl-mm-class[data-mm="pipelines"]').hover();
  await page.locator('.zl-mm-panel[data-mm="pipelines"] .zl-mm-link').first().click();
  await expect(page.locator("#canvas-main-app .bk-lane-name")).toHaveText(["ADSL", "ADAE"], { timeout: 30000 });
  // the lines' legend opens
  await page.locator("#canvas-main-app .bk-wire-legend summary").click();
  await expect(page.locator("#canvas-main-app .bk-wire-legend")).toHaveAttribute("open", "");
  // Learn ARD, computed in the page (AET02_ARD is one of the four {cards} outputs)
  await page.locator('.zl-menu[data-menu="learn"] > .zl-nav-btn').click();
  await page.locator('.zl-drop a[data-nav="learn-ard"]').click();
  await expect(page.locator("#za-m-learn-ard")).toBeVisible();
  await expect(page.locator(".tn-learn-body")).toContainText("statistics", { timeout: 30000 });
  await page.screenshot({ path: path.join(ZEAL, "build", "screens", "offline-learn-ard.png") });
  // the Visualizations and the Data dialog: the page's sources, a sample study among them
  await page.locator('.zl-nav > a[data-nav="visualizations"]').click();
  await expect(page.locator("#za-m-visualizations svg.tn-chart").first()).toBeVisible();
  await page.locator("#zl-data-btn").click();
  await expect(page.locator(".za-source")).toHaveCount(2);
  await page.locator(".za-source", { hasText: "HORIZON-Lung" }).click();
  await expect(page.locator("#zl-study")).toContainText("LUM-ONC-301");
  // the Tutorial: a canvas of its own
  await page.locator(".zl-header .bk-tutorial-btn").click();
  await expect(page.locator('.bk-view[data-view="tutorial"]')).toBeVisible();
  await expect(page.locator(".bk-coach")).toBeVisible();
  await page.screenshot({ path: path.join(ZEAL, "build", "screens", "offline-tutorial.png") });
  // the code pane's tabs on two lines, Python among them
  await page.locator(".zl-header .bk-tutorial-btn").click();
  await page.evaluate(() => { window.zealCanvas.apps["canvas-main-"].loadTemplate("AET02"); window.zealCanvas.apps["canvas-main-"].showPane("code"); });
  const bars = page.locator("#canvas-main-app .bk-deck-bar");
  await expect(bars).toHaveCount(4);
  await expect(bars.nth(3).locator(".bk-deck-bar-sub")).toHaveText("pandas + zeal.tlg");
  expect(errors).toEqual([]);
});

test("offline, the canvas lays blocks out as a flow too; a flow from SDTM to AET02 runs; no Team menu", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("file://" + page_);
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["canvas-main-"], null, { timeout: 30000 });
  await expect(page.locator('.zl-menu[data-menu="team"]')).toHaveCount(0); // the team lives on a host
  await page.evaluate(() => window.zealCanvas.apps["canvas-main-"].loadTemplate("AET02"));
  await expect(page.locator("#canvas-main-app .bk-lane-col-flow").first()).toBeVisible({ timeout: 30000 });
  const cols = await page.locator("#canvas-main-app .bk-lane-col").evaluateAll((els) => els.map((e) => e.getAttribute("data-stage")));
  expect(cols[0]).toBe("data");
  expect(cols[cols.length - 1]).toBe("output");
  await page.evaluate(() => window.zealCanvas.apps["canvas-main-"].loadTemplate("ZEAL_SDTM_AET02"));
  await expect(page.locator("#canvas-main-result table.zeal-rtable")).toBeVisible({ timeout: 30000 });
  await expect(page.locator("#canvas-main-result")).toContainText("Total number of patients with at least one adverse event");
  const steps = await page.locator("#canvas-main-app .bk-lane-col").evaluateAll((els) => els.map((e) => e.getAttribute("data-stage")));
  expect(steps.slice(0, 2)).toEqual(["source", "start"]);
  await page.screenshot({ path: path.join(ZEAL, "build", "screens", "offline-flow-sdtm-aet02.png") });
  expect(errors).toEqual([]);
});
