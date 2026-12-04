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

test("offline, the canvas lays blocks out as a flow too; a flow from SDTM to AET02 runs; the Team menu of a copy", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("file://" + page_);
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["canvas-main-"], null, { timeout: 30000 });
  // the team's menu: the offline copy of the tracker (round 7), no accounts: no administration, no login
  await expect(page.locator('.zl-menu[data-menu="team"][data-offline="1"]')).toHaveCount(1);
  await expect(page.locator('.zl-menu[data-menu="team"] [data-team="admin"]')).toHaveCount(0);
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

// ---- the tracker offline: a copy of the team host's (tests/js/team.spec.js made its team), changes back by a file --

const TEAM = "http://127.0.0.1:8792";
const tpage = path.join(ZEAL, "build", "zeal-offline-team.html");

async function teamReady(request) {
  const ses = await (await request.get(TEAM + "/api/session")).json();
  if (ses.setup) {  // this file alone: make the team team.spec.js would have made
    await request.post(TEAM + "/api/setup", { headers: { "X-Zeal": "1" }, data: { username: "ada", password: "a long password" } });
    await request.post(TEAM + "/api/admin/users", { headers: { "X-Zeal": "1" }, data: { username: "lee", role: "lead", password: "a long password" } });
  }
  const r = await request.post(TEAM + "/api/login", { headers: { "X-Zeal": "1" }, data: { username: "lee", password: "a long password" } });
  expect(r.status()).toBe(200);
  const snap = await (await request.get(TEAM + "/api/tracker")).json();
  if (snap.rows.length < 3) await request.post(TEAM + "/api/tracker/rows", { headers: { "X-Zeal": "1" }, data: { action: "add", rows: [{ title: "T1" }, { title: "T2" }, { title: "T3" }] } });
}

test("the tracker in the offline page: the host's copy, edited offline, its changes brought back card by card", async ({ page, browser }) => {
  test.setTimeout(240000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const host = await browser.newContext({ acceptDownloads: true });
  await teamReady(host.request);
  // the page carries a copy of the team host's tracker (its database, read by python -m zeal offline --state)
  execFileSync("python3", ["-m", "zeal", "offline", tpage, "--templates", "AET02", "--studies", "none", "--no-learn", "--state", "build/state-team"], { cwd: ZEAL, stdio: "ignore" });
  const hostRows = (await (await host.request.get(TEAM + "/api/tracker")).json()).rows;
  await page.goto("file://" + tpage + "#/tracker");
  await expect(page.locator("#zt-tracker .zt-grid")).toBeVisible({ timeout: 30000 });
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await expect(page.locator("#zt-tracker .zt-offline-bar")).toContainText("A copy of the tracker");
  expect(await page.evaluate(() => window.zealTracker.state.rows.length)).toBe(hostRows.length);
  // offline: a title changed, a row added; the dashboard counts them
  const first = hostRows[0];
  const j = await page.evaluate(() => window.zealTracker.state.cols.findIndex((c) => c.key === "title"));
  await page.locator(`#zt-tracker td[data-r="0"][data-c="${j}"]`).click();
  await page.keyboard.type("Edited offline");
  await page.keyboard.press("Enter");
  await page.locator('[data-act="add-row"]').click();
  await expect(page.locator("#zt-tracker tbody tr[data-id] td.zt-cur")).toHaveCount(1);
  await page.keyboard.press("ArrowRight");
  await page.keyboard.type("Added offline");
  await page.keyboard.press("Enter");
  await expect(page.locator(".zt-offline-n")).toHaveText("2");
  // kept in this browser: a reload keeps them
  await page.reload();
  await expect(page.locator(".zt-offline-n")).toHaveText("2", { timeout: 30000 });
  await page.goto("file://" + tpage + "#/dashboard");
  await expect(page.locator(".zd-kpi").first().locator("b")).toHaveText(String(hostRows.length + 1), { timeout: 30000 });
  // the changes leave as a file
  await page.goto("file://" + tpage + "#/tracker");
  await expect(page.locator(".zt-offline-n")).toHaveText("2", { timeout: 30000 });
  const [dl] = await Promise.all([page.waitForEvent("download"), page.locator('[data-off="save"]').click()]);
  const file = path.join(ZEAL, "build", "zeal-tracker-changes.json");
  await dl.saveAs(file);
  const changes = JSON.parse(fs.readFileSync(file, "utf8"));
  expect(changes.kind).toBe("zeal-tracker-changes");
  expect(changes.changes.map((c) => c.kind)).toEqual(["cell", "row"]);
  // meanwhile on the host: the same title changed: a conflict
  await host.request.post(TEAM + "/api/tracker/cells", { headers: { "X-Zeal": "1" }, data: { cells: [{ row: first.id, col: "title", value: "Edited on the host" }] } });
  // on the host: Sync > the file; a card per change; the conflict: keep A (the copy's)
  const hp = await host.newPage();
  hp.on("pageerror", (e) => errors.push("host: " + e.message));
  await hp.goto(TEAM + "/tracker");
  await expect(hp.locator("#zt-tracker .zt-grid")).toBeVisible();
  await hp.locator('[data-act="sync"]').click();
  const [fc] = await Promise.all([hp.waitForEvent("filechooser"), hp.locator(".zt-menu button", { hasText: "Bring in" }).click()]);
  await fc.setFiles(file);
  const dlg = hp.locator("dialog.zt-sync-dialog[open]");
  await expect(dlg.locator(".zs-card")).toHaveCount(2);
  await expect(dlg.locator(".zs-card.zs-conflict")).toContainText("Edited offline");
  await expect(dlg.locator(".zs-card.zs-conflict")).toContainText("Edited on the host");
  await expect(dlg.locator(".zs-card.zs-new")).toContainText("Added offline");
  await dlg.locator("[data-apply]").click();
  await expect(hp.locator(".za-toast").last()).toContainText("cards to choose");  // the conflict first
  await dlg.locator(".zs-card.zs-conflict .zs-a").click();
  await hp.screenshot({ path: path.join(ZEAL, "build", "screens", "sync-cards.png") });
  await dlg.locator("[data-apply]").click();
  await expect(hp.locator(".za-toast").last()).toContainText("Synced: 1 cells, 1 new rows");
  const after = (await (await host.request.get(TEAM + "/api/tracker")).json()).rows;
  expect(after.find((r) => r.id === first.id).data.title).toBe("Edited offline");
  expect(after.some((r) => r.data.title === "Added offline")).toBe(true);
  // both edits are in the row's history (the host's and the copy's)
  const hist = (await (await host.request.get(TEAM + "/api/tracker/history?row=" + first.id)).json()).history.map((h) => h.new);
  expect(hist).toContain("Edited on the host");
  expect(hist).toContain("Edited offline");
  // the offline page takes the host's newer copy: a change of its own the host changed too is a card (A or B)
  await page.locator(`#zt-tracker td[data-r="1"][data-c="${j}"]`).click();
  await page.keyboard.type("Second offline edit");
  await page.keyboard.press("Enter");
  const second = (await page.evaluate(() => window.zealTracker.state.view[1].id));
  await host.request.post(TEAM + "/api/tracker/cells", { headers: { "X-Zeal": "1" }, data: { cells: [{ row: second, col: "title", value: "Second host edit" }] } });
  const snapFile = path.join(ZEAL, "build", "zeal-tracker-copy.json");
  fs.writeFileSync(snapFile, await (await host.request.get(TEAM + "/api/tracker/snapshot")).text());
  const [fc2] = await Promise.all([page.waitForEvent("filechooser"), page.locator('[data-off="load"]').click()]);
  await fc2.setFiles(snapFile);
  const rb = page.locator("dialog.zt-sync-dialog[open]");
  await expect(rb.locator(".zs-card.zs-conflict")).toContainText("Second offline edit");
  await expect(rb.locator(".zs-card.zs-conflict")).toContainText("Second host edit");
  await rb.locator(".zs-card.zs-conflict .zs-b").click();  // keep the host's
  await rb.locator("[data-apply]").click();
  await expect(page.locator(".za-toast").last()).toContainText("The host's copy");
  expect(await page.evaluate((id) => window.zealTracker.state.byId[id].data.title, second)).toBe("Second host edit");
  expect(await page.evaluate(() => window.zealTracker.state.rows.some((r) => r.data.title === "Added offline"))).toBe(true);
  await host.close();
  expect(errors).toEqual([]);
});
