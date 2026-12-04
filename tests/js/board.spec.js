// SPDX-License-Identifier: MIT
// The pipeline board on Zeal's host (python3 -m zeal serve, started by the
// config): regions left to right, blocks snapping into the region of their
// stage, the order the structure imposes, the inspector, the templates.
const { test, expect } = require("@playwright/test");
const AxeBuilder = require("@axe-core/playwright").default;
const fs = require("fs");
const path = require("path");
const { ZEAL } = require("./harness");

const shots = path.join(ZEAL, "build", "screens");
fs.mkdirSync(shots, { recursive: true });
let REG = null;

async function fresh(page) {
  await page.goto("/");
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await page.waitForSelector(".zb-tpl");
  if (!REG) REG = await page.evaluate(() => fetch("/api/config").then((r) => r.json()).then((c) => c.registry));
}
async function open(page, id) {
  await fresh(page);
  await page.click(`.zb-welcome .zb-tpl[data-template="${id}"]`);
  await settled(page);
}
async function settled(page) {
  await page.waitForFunction(() => { const s = window.ZealBoard.state; return !s.running && s.status && s.status.rev === s.rev; }, null, { timeout: 30000 });
  await page.waitForTimeout(50);
}
const card = (page, label) => page.locator(".zb-card", { has: page.locator(".zb-card-title", { hasText: new RegExp("^" + label + "$") }) });
const cell = (page, lane, stage) => page.locator(`.zb-cell[data-lane="${lane}"][data-stage="${stage}"]`);
async function lanes(page) { return page.evaluate(() => window.ZealBoard.lanesOf(window.ZealBoard.state.g).lanes.map((l) => ({ id: l.id, dataset: l.dataset }))); }
async function drag(page, from, to) {
  const a = await from.boundingBox();
  const b = await to.boundingBox();
  await page.mouse.move(a.x + 20, a.y + a.height / 2);
  await page.mouse.down();
  await page.mouse.move(a.x + 40, a.y + a.height / 2 + 10, { steps: 4 });
  await page.mouse.move(b.x + b.width / 2, b.y + Math.min(40, b.height / 2), { steps: 12 });
}

test("canvas templates: the gallery, featured first", async ({ page }) => {
  await fresh(page);
  const ids = await page.locator(".zb-welcome .zb-tpl").evaluateAll((x) => x.map((e) => e.getAttribute("data-template")));
  expect(ids).toEqual(["ZEAL_STUDY", "ZEAL_ADSL", "ZEAL_ADAE", "ZEAL_ADSL_65", "ZEAL_ADSL_SCREENED", "ZEAL_ADAE_ONTRT", "ZEAL_ADLB", "ZEAL_STUDY_LAB",
    "ZEAL_BLANK_ADSL", "ZEAL_BLANK_ADAE"]);
  await expect(page.locator(".zb-welcome .zb-tpl").first().locator(".zb-mm")).toHaveCount(8);
  await page.screenshot({ path: path.join(shots, "board-welcome.png") });
});

test("the board of a study with labs: three lanes, ADLB reading ADSL, every block in its step", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await fresh(page);
  await page.locator('.zb-welcome .zb-tpl[data-template="ZEAL_STUDY_LAB"]').click();
  await expect.poll(async () => (await lanes(page)).map((l) => l.dataset)).toEqual(["ADSL", "ADAE", "ADLB"]);
  await expect(page.locator(".zb-lane-flow").nth(2)).toContainText("14,099 rows", { timeout: 60000 });
  const L = await lanes(page);
  await expect(cell(page, L[2].id, "source").locator(".zb-source-lane")).toContainText("ADSL");
  await page.screenshot({ path: path.join(shots, "board-lab-study.png") });
  expect(errors).toEqual([]);
});

test("the study: two lanes, every block in the region of its stage, left to right", async ({ page }) => {
  await open(page, "ZEAL_STUDY");
  const L = await lanes(page);
  expect(L.map((l) => l.dataset)).toEqual(["ADSL", "ADAE"]);
  await expect(page.locator(".zb-card")).toHaveCount(22);
  const placed = await page.locator(".zb-card").evaluateAll((cards) => cards.map((c) => ({ fn: window.ZealBoard.state.g.nodes.find((n) => n.id === c.dataset.id).fn, stage: c.closest(".zb-cell").dataset.stage })));
  const reg = Object.fromEntries(REG.blocks.map((b) => [b.fn, b]));
  for (const p of placed) expect(p.stage, p.fn).toBe(reg[p.fn].zeal.stage);
  // regions in the registry's order, the mint at the end
  const heads = await page.locator(".zb-colhead b").allTextContents();
  expect(heads).toEqual(REG.zeal.stages.map((s) => s.label));
  await expect(page.locator(".zb-state-ok")).toHaveCount(22);
  await expect(page.locator(".zb-lane-flow").nth(0)).toContainText("400 rows × 54 variables");
  await expect(page.locator(".zb-lane-flow").nth(1)).toContainText("1,024 rows × 68 variables");
  // ADAE reads ADSL from its lane, not a file
  await expect(cell(page, L[1].id, "source").locator(".zb-source-lane")).toContainText("ADSL");
  await expect(page.locator(".zb-run-ok")).toContainText("Up to date");
  await page.screenshot({ path: path.join(shots, "board-study.png") });
});

test("a block dropped anywhere in a lane snaps into its own region, wired to what it reads", async ({ page }) => {
  await open(page, "ZEAL_BLANK_ADSL");
  const [L] = await lanes(page);
  const item = page.locator('.zb-pal-item[data-fn="adam.derive_trt_dates"]');
  await drag(page, item, cell(page, L.id, "groups"));
  // while dragging: its own region is the target, the others are dimmed
  await expect(cell(page, L.id, "timing")).toHaveClass(/zb-cell-target/);
  await expect(cell(page, L.id, "groups")).toHaveClass(/zb-cell-dim/);
  await page.screenshot({ path: path.join(shots, "board-drag.png") });
  await page.mouse.up();
  await settled(page);
  await expect(cell(page, L.id, "timing").locator(".zb-card")).toHaveCount(1);
  await expect(cell(page, L.id, "groups").locator(".zb-card")).toHaveCount(0);
  await expect(card(page, "Treatment dates")).toHaveClass(/zb-state-ok/);
  await expect(cell(page, L.id, "source").locator('.zb-source:has-text("EX")')).toHaveCount(1);
});

test("the structure makes the order: a block needing TRTSDT waits for the Dates region, wherever it is added first", async ({ page }) => {
  await open(page, "ZEAL_BLANK_ADSL");
  const [L] = await lanes(page);
  await page.click('.zb-pal-item[data-fn="adam.derive_pop_flags"]');
  await settled(page);
  await expect(card(page, "Population flags")).toHaveClass(/zb-state-error/);
  await expect(page.locator(".zb-inspector .zb-need-bad")).toContainText("TRTSDT");
  await page.click('.zb-pal-item[data-fn="adam.derive_trt_dates"]');
  await settled(page);
  await expect(card(page, "Population flags")).toHaveClass(/zb-state-ok/);
  const order = await page.evaluate((id) => window.ZealBoard.lanesOf(window.ZealBoard.state.g).lanes.find((l) => l.id === id).chain.map((x) => window.ZealBoard.state.g.nodes.find((n) => n.id === x).fn), L.id);
  expect(order).toEqual(["adam.adsl_from_dm", "adam.derive_trt_dates", "adam.derive_pop_flags", "adam.finalize"]);
});

test("within a region, a block goes after the block it needs", async ({ page }) => {
  await open(page, "ZEAL_BLANK_ADAE");
  const [L] = await lanes(page);
  await page.click('.zb-pal-item[data-fn="adam.derive_anl01fl"]');
  await page.click('.zb-pal-item[data-fn="adam.derive_ae_dates"]');
  await page.click('.zb-pal-item[data-fn="adam.derive_trtemfl"]');
  await settled(page);
  await expect(cell(page, L.id, "flags").locator(".zb-card-title")).toHaveText(["Treatment-emergent", "Analysis flag"]);
  await expect(card(page, "Analysis flag")).toHaveClass(/zb-state-ok/);
  await expect(page.locator(".zb-toast")).toContainText("after the blocks it needs");
});

test("a block for ADAE cannot go into the ADSL lane", async ({ page }) => {
  await open(page, "ZEAL_STUDY");
  const [adsl] = await lanes(page);
  await drag(page, page.locator('.zb-pal-item[data-fn="adam.derive_ae_dates"]'), cell(page, adsl.id, "timing"));
  await expect(cell(page, adsl.id, "timing")).toHaveClass(/zb-cell-no/);
  await page.mouse.up();
  await expect(page.locator(".zb-card")).toHaveCount(22);
});

test("the inspector: what a block does, uses, needs and adds; its settings rerun it", async ({ page }) => {
  await open(page, "ZEAL_STUDY");
  await card(page, "Age group").click();
  const insp = page.locator(".zb-inspector");
  await expect(insp.locator("h2")).toHaveText("Age group");
  await expect(insp.locator(".zb-need")).toContainText("AGE");
  await expect(insp.locator(".zb-add code")).toHaveText(["AGEGR1"]);
  const input = insp.locator(".zb-field", { hasText: "Cut-offs" }).locator("input");
  await input.fill("c(45, 65)");
  await input.press("Enter");
  await settled(page);
  await expect(insp.locator(".zb-add-ex")).toContainText("45-<65");
  await expect(card(page, "Age group").locator(".zb-card-sum")).toContainText("45, 65");
  await card(page, "Treatment dates").click();
  await expect(insp.locator(".zb-use")).toContainText("EX");
  await expect(insp.locator(".zb-add code")).toHaveCount(7);
  await page.screenshot({ path: path.join(shots, "board-inspector.png") });
});

test("a switch: keeping the screen failures gives 420 subjects", async ({ page }) => {
  await open(page, "ZEAL_ADSL");
  await card(page, "ADSL from DM").click();
  await page.locator(".zb-inspector .zb-switch").check();
  await settled(page);
  await expect(page.locator(".zb-lane-flow").first()).toContainText("420 rows");
});

test("remove, and undo", async ({ page }) => {
  await open(page, "ZEAL_ADSL");
  await card(page, "Geographic region").click();
  await page.locator(".zb-inspector").getByRole("button", { name: "Remove", exact: true }).click();
  await settled(page);
  await expect(page.locator(".zb-run-bad")).toContainText("1 block needs attention");
  await expect(card(page, "Finish the dataset").locator(".zb-foot-bad")).toContainText("REGION1");
  await page.keyboard.press("Control+z");
  await settled(page);
  await expect(page.locator(".zb-run-ok")).toBeVisible();
  await expect(card(page, "Geographic region")).toHaveCount(1);
});

test("keyboard: Alt+Down moves a block within its region", async ({ page }) => {
  await open(page, "ZEAL_ADSL");
  const [L] = await lanes(page);
  await expect(cell(page, L.id, "events").locator(".zb-card-title")).toHaveText(["Disposition", "Death"]);
  await card(page, "Disposition").focus();
  await page.keyboard.press("Alt+ArrowDown");
  await settled(page);
  await expect(cell(page, L.id, "events").locator(".zb-card-title")).toHaveText(["Death", "Disposition"]);
  await expect(page.locator(".zb-run-ok")).toBeVisible();
});

test("the output: a preview of the rows, a CSV, the Python code", async ({ page }) => {
  await open(page, "ZEAL_STUDY");
  await page.locator(".zb-top").getByRole("button", { name: "Output" }).click();
  await settled(page);
  const table = page.locator(".zb-drawer .zb-table");
  await expect(table.locator("tbody tr")).toHaveCount(50);
  await expect(table.locator("th code").first()).toHaveText("STUDYID");
  const [dl] = await Promise.all([page.waitForEvent("download"), page.locator(".zb-drawer").getByRole("button", { name: "CSV" }).click()]);
  const file = await dl.path();
  expect(fs.readFileSync(file, "utf8").trim().split("\n").length).toBe(1025);
  await page.locator(".zb-drawer").getByRole("button", { name: "Python" }).click();
  await expect(page.locator(".zb-drawer pre")).toContainText("adae = adam.derive_trtemfl(adae, window=30)");
  await page.screenshot({ path: path.join(shots, "board-output.png") });
});

test("the board is kept: a reload opens it again", async ({ page }) => {
  await open(page, "ZEAL_ADAE");
  await page.reload();
  await settled(page);
  await expect(page.locator(".zb-title h1")).toContainText("ADAE");
  await expect(page.locator(".zb-card")).toHaveCount(11);
});

test("dark mode: Zeal's dark tokens, the mint as the accent", async ({ page }) => {
  await open(page, "ZEAL_STUDY");
  await page.click("#zl-theme");
  await expect(page.locator("html")).toHaveAttribute("data-zl-theme", "dark");
  const accent = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue("--zl-accent-ink").trim());
  expect(accent.toUpperCase()).toBe("#91E0B7");
  await card(page, "Death").click();
  await page.screenshot({ path: path.join(shots, "board-dark.png") });
});

test("accessibility: no serious or critical axe violations (board, gallery, inspector, canvas)", async ({ page }) => {
  const audit = async (where) => {
    // a settled page: no run on its way, no toast fading in or out (axe measures contrast mid-fade)
    await page.waitForFunction(() => { const s = window.ZealBoard.state; return !s.running && !document.querySelector(".zb-toast-on"); }, null, { timeout: 10000 });
    await page.waitForTimeout(250);
    const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
    return r.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => `${where}: ${v.id} (${v.nodes.length}) ${v.nodes[0].target}`);
  };
  await fresh(page);
  const out = await audit("welcome");
  await page.click('.zb-welcome .zb-tpl[data-template="ZEAL_STUDY"]');
  await settled(page);
  await card(page, "Treatment dates").click();
  out.push(...await audit("board"));
  await page.click("#zl-theme");
  out.push(...await audit("board, dark"));
  expect(out).toEqual([]);
});

test("a narrower screen: the palette folds to a rail of regions, the whole pipeline fits", async ({ browser }) => {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await open(page, "ZEAL_STUDY");
  await expect(page.locator(".zl-board-app")).toHaveClass(/zb-pal-rail/);
  const overflow = await page.evaluate(() => { const b = document.querySelector(".zb-board"); return b.scrollWidth - b.clientWidth; });
  expect(overflow).toBeLessThanOrEqual(0);
  await expect(page.locator(".zb-rail-btn")).toHaveCount(7);
  await page.getByRole("button", { name: "Flags: show its blocks" }).click();
  await expect(page.locator(".zl-board-app")).not.toHaveClass(/zb-pal-rail/);
  await expect(page.locator('.zb-pal-sec[data-stage="flags"]')).toBeInViewport();
  await page.close();
});

test("the board's lines: rows along a lane, reads from the sources, ADSL merged into ADAE", async ({ page }) => {
  await open(page, "ZEAL_STUDY");
  expect(await page.locator(".zb-wires path.zb-w-rows").count()).toBeGreaterThan(20);
  expect(await page.locator(".zb-wires path.zb-w-source").count()).toBeGreaterThan(5);
  await expect(page.locator(".zb-wires path.zb-w-merge")).toHaveCount(1);
  await expect(page.locator(".zb-wire-legend span")).toHaveCount(3);
});
