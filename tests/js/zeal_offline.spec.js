// SPDX-License-Identifier: MIT
// Zeal's offline page (python -m zeal offline: index.html): one HTML file, no
// server; the same header and pages as the host's, the canvas answered by its
// stand-in from what the Python runtime computed when the page was built.
const { test, expect } = require("./fixtures");  // Playwright's, with the scripts' coverage when asked
const { execFileSync } = require("child_process");
const fs = require("fs");
const path = require("path");
const { ZEAL } = require("./harness");

const page_ = path.join(ZEAL, "build", "zeal-offline-test.html");

const STATE = path.join(ZEAL, "build", "offline-test-state");

test.beforeAll(() => {
  fs.mkdirSync(path.dirname(page_), { recursive: true });
  // a team's database to carry: the demo team's tracker (python -m zeal demo)
  fs.rmSync(STATE, { recursive: true, force: true });
  execFileSync("python3", ["-m", "zeal", "demo"], { cwd: ZEAL, stdio: "ignore", env: Object.assign({}, process.env, { ZEAL_STATE_DIR: STATE, ZEAL_PBKDF2_ITER: "2000" }) });
  execFileSync("python3", ["-m", "zeal", "offline", page_, "--templates", "ZEAL_STUDY,AET02,KMG01,AEL01,DMT01_ARD,ZEAL_SDTM_AET02", "--studies", "oncology", "--no-learn",
    "--tracker", path.join(STATE, "zeal.db")], { cwd: ZEAL, stdio: "ignore" });
}, 240000);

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
  await expect(page.locator('.zl-menu[data-menu="team"]')).toHaveCount(0); // the accounts live on a host (the tracker's copy: its own menu)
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

test("offline, the team's tracker: the copy read from its database, edited here, kept, sent out as a file", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("file://" + page_ + "#/tracker");
  await page.evaluate(() => localStorage.removeItem("zeal:tracker:offline"));
  await page.reload();
  await expect(page.locator("#zt-tracker .zt-grid")).toBeVisible({ timeout: 30000 });
  await expect(page.locator("#zt-tracker .zt-sync")).toHaveText("Offline copy");
  expect(await page.evaluate(() => window.zealTracker.state.rows.length)).toBe(20);
  await expect(page.locator('[data-act="import"], [data-act="export"], [data-act="add-col"]')).toHaveCount(0);
  // a cell edited (at the end of its text), a row added: two changes, counted, kept in this browser
  const i = await page.evaluate(() => window.zealTracker.state.view.findIndex((r) => r.data.title.startsWith("ADTTE")));
  const j = await page.evaluate(() => window.zealTracker.state.cols.findIndex((c) => c.key === "title"));
  await page.locator(`#zt-tracker td[data-r="${i}"][data-c="${j}"]`).click();
  await page.keyboard.press("Enter");
  await page.keyboard.press("End");
  await page.keyboard.type(" (SAP v2)");
  await page.keyboard.press("Enter");
  await expect(page.locator(`#zt-tracker td[data-r="${i}"][data-c="${j}"]`)).toHaveText("ADTTE: time to event (SAP v2)");
  await page.locator('[data-act="add-row"]').click();
  await expect(page.locator(".zt-offline-note .zt-offline-n")).toHaveText("2");
  await page.reload();
  await expect(page.locator("#zt-tracker .zt-grid")).toBeVisible({ timeout: 30000 });
  expect(await page.evaluate(() => window.ZealLocal.changes().length)).toBe(2);
  // the dashboard counts them: 21 rows
  await page.evaluate(() => window.Zeal.go("dashboard"));
  await expect(page.locator(".zd-kpi").first().locator("b")).toHaveText("21", { timeout: 15000 });
  // Sync: the changes out, a file for the host
  await page.evaluate(() => window.Zeal.go("tracker"));
  await page.locator('[data-act="sync"]').click();
  const [dl] = await Promise.all([page.waitForEvent("download"), page.locator('.zt-sync-dialog [data-act="out"]').click()]);
  expect(dl.suggestedFilename()).toMatch(/^zeal-tracker-changes-\d{4}-\d\d-\d\d\.json$/);
  const cs = JSON.parse(fs.readFileSync(await dl.path(), "utf8"));
  expect(cs.format).toBe("zeal-tracker-changes/1");
  expect(cs.changes.map((c) => c.kind)).toEqual(["cell", "row"]);
  expect(cs.changes[0]).toMatchObject({ col: "title", old: "ADTTE: time to event", value: "ADTTE: time to event (SAP v2)" });
  await page.keyboard.press("Escape");
  expect(errors).toEqual([]);
});

test("offline, a newer copy of the host's tracker comes in card by card", async ({ page }) => {
  await page.goto("file://" + page_ + "#/tracker");
  await expect(page.locator("#zt-tracker .zt-grid")).toBeVisible({ timeout: 30000 });
  await page.evaluate(() => window.ZealLocal.reset());
  await page.reload();
  await expect(page.locator("#zt-tracker .zt-grid")).toBeVisible({ timeout: 30000 });
  // two changes here: ADCM's notes and KMG01's due date
  const edit = async (title, key, text) => {
    const [i, j] = await page.evaluate(([t, k]) => [window.zealTracker.state.view.findIndex((r) => r.data.title.startsWith(t)), window.zealTracker.state.cols.findIndex((c) => c.key === k)], [title, key]);
    await page.locator(`#zt-tracker td[data-r="${i}"][data-c="${j}"]`).click();
    await page.keyboard.type(text);
    await page.keyboard.press("Enter");
  };
  await edit("ADCM", "notes", "mine offline");
  await edit("Kaplan-Meier", "due", "2031-01-31");
  expect(await page.evaluate(() => window.ZealLocal.changes().length)).toBe(2);
  // the host's newer tracker: ADCM's notes changed there too (a conflict); KMG01 untouched there
  const newer = await page.evaluate(() => {
    const s = JSON.parse(JSON.stringify(window.ZealLocal.snapshot()));
    s.rev += 5;
    s.exported = new Date().toISOString();
    s.rows.find((r) => r.data.title.startsWith("ADCM")).data.notes = "the host's note";
    return s;
  });
  await page.locator('[data-act="sync"]').click();
  await page.locator('.zt-sync-dialog input[data-act="in"]').setInputFiles({ name: "zeal-tracker.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(newer)) });
  const dlg = page.locator(".zt-cards-dialog[open]");
  await expect(dlg.locator(".zt-card2")).toHaveCount(2);
  await expect(dlg.locator(".zt-card2.zt-card-conflict")).toHaveCount(1);
  await dlg.locator('.zt-card2.zt-card-conflict [data-pick="B"]').click();  // the host's note wins
  await page.locator(".zt-cards-dialog[open] [data-ok]").click();
  await expect.poll(() => page.evaluate(() => window.ZealLocal.changes().length)).toBe(1);
  const data = await page.evaluate(() => window.zealTracker.state.rows.map((r) => r.data));
  expect(data.find((d) => d.title.startsWith("ADCM")).notes).toBe("the host's note");
  expect(data.find((d) => d.title.startsWith("Kaplan-Meier")).due).toBe("2031-01-31");
  expect(await page.evaluate(() => window.ZealLocal.snapshot().rev)).toBe(newer.rev);
});
