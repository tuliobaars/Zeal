// SPDX-License-Identifier: MIT
// Gen 4's free canvas on Zeal's host: the Shiny stand-in over HTTP, the
// Python runtime behind it, the canvas fixes switched on by the host's config.
const { test, expect } = require("@playwright/test");
const fs = require("fs");
const path = require("path");
const { ZEAL } = require("./harness");

test("the free canvas opens a Zeal template, runs it in Python, shows its Python", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/canvas");
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"]);
  // the Templates tab lists Zeal's canvas templates; open one
  await page.locator("#zc-app .bk-pal-tab", { hasText: "Templates" }).click();
  // listed twice: under "Start here" (featured) and under its topic
  await page.locator('#zc-app .bk-pal-template[data-template="ZEAL_ADAE"]').first().click();
  await expect(page.locator("#zc-app .bk-run")).toHaveClass(/bk-run-ok/, { timeout: 30000 });
  await expect(page.locator("#zc-app .bk-block")).toHaveCount(13);
  await expect(page.locator("#zc-app .bk-block.bk-state-ok")).toHaveCount(13);
  await expect(page.locator("#zc-app .bk-top .bk-btn-primary")).toHaveText("Show Python");
  await page.locator("#zc-app .bk-top .bk-btn-primary").click();
  await expect(page.locator("#zl-code-dialog pre")).toContainText("adae = adam.derive_trtemfl(adae, window=30)");
  await page.keyboard.press("Escape");
  fs.mkdirSync(path.join(ZEAL, "build", "screens"), { recursive: true });
  await page.screenshot({ path: path.join(ZEAL, "build", "screens", "canvas-host.png") });
  expect(errors).toEqual([]);
});

test("an edit on the free canvas is run by the host: the window of treatment-emergence", async ({ page }) => {
  await page.goto("/canvas");
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"]);
  await page.evaluate(() => window.zealCanvas.apps["zc-"].loadTemplate("ZEAL_ADAE"));
  await expect(page.locator("#zc-app .bk-run")).toHaveClass(/bk-run-ok/, { timeout: 30000 });
  const id = await page.evaluate(() => window.zealCanvas.apps["zc-"].g.nodes.find((n) => n.fn === "adam.derive_trtemfl").id);
  await page.locator(`.bk-block[data-id="${id}"]`).click();
  const input = page.locator("#zc-app .bk-inspector input[type=number]").first();
  await input.fill("0");
  await input.press("Enter");
  await expect(page.locator("#zc-app .bk-run")).toHaveClass(/bk-run-ok/, { timeout: 30000 });
  await expect(page.locator(`.bk-block[data-id="${id}"] .bk-block-sum`)).toContainText("0");
});

test("a TLG Catalog template runs on the canvas without R: its table in the result pane", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/canvas");
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"]);
  await page.evaluate(() => window.zealCanvas.apps["zc-"].loadTemplate("AET02"));
  await expect(page.locator("#zc-app .bk-run")).toHaveClass(/bk-run-ok/, { timeout: 60000 });
  const n = await page.locator("#zc-app .bk-block").count();
  await expect(page.locator("#zc-app .bk-block.bk-state-ok")).toHaveCount(n);
  await expect(page.locator("#zc-result table.zeal-rtable")).toBeVisible({ timeout: 30000 });
  await expect(page.locator("#zc-result")).toContainText("Total number of patients with at least one adverse event");
  await page.screenshot({ path: path.join(ZEAL, "build", "screens", "canvas-tlg-aet02.png") });
  // a graph template: the plot, as SVG
  await page.evaluate(() => window.zealCanvas.apps["zc-"].loadTemplate("KMG01"));
  await expect(page.locator("#zc-result svg").first()).toBeVisible({ timeout: 60000 });
  await page.screenshot({ path: path.join(ZEAL, "build", "screens", "canvas-tlg-km.png") });
  expect(errors).toEqual([]);
});

test("the canvas's lines say what they carry: rows, N, layout (with a legend)", async ({ page }) => {
  await page.goto("/canvas");
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"]);
  await page.evaluate(() => window.zealCanvas.apps["zc-"].loadTemplate("AET02"));
  await expect(page.locator("#zc-app .bk-run")).toHaveClass(/bk-run-ok/, { timeout: 60000 });
  await expect(page.locator("#zc-app .bk-wires path.bk-role-denom")).toHaveCount(1);
  await expect(page.locator("#zc-app .bk-wires path.bk-role-layout")).toHaveCount(1);
  await expect(page.locator("#zc-app .bk-wires path.bk-role-rows")).toHaveCount(1);
  await expect(page.locator("#zc-app .bk-wire-label.bk-role-denom text")).toContainText("N ");
  await expect(page.locator("#zc-app .bk-wires marker#bk-arrow-denom")).toHaveCount(1);
  await page.locator("#zc-app .bk-wire-legend summary").click();
  await expect(page.locator("#zc-app .bk-wire-legend li")).toHaveCount(8);
});

test("the Data dialog: the study's own ADaM files, checked, then this page runs on them (?data=...)", async ({ page }) => {
  const dir = path.join(ZEAL, "build", "upload-test");
  fs.mkdirSync(dir, { recursive: true });
  require("child_process").execFileSync("python3", ["-c",
    "from zeal.tlg import data, io; s = data.study(); a = s['ADSL']; io.write_parquet(a[a['SEX'] == 'F'].reset_index(drop=True), '" + dir + "/adsl.parquet')"],
  { cwd: ZEAL });
  await page.goto("/canvas");
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"]);
  await page.evaluate(() => window.zealCanvas.apps["zc-"].loadTemplate("DMT01"));
  await expect(page.locator("#zc-result table.zeal-rtable")).toBeVisible({ timeout: 60000 });
  await expect(page.locator("#zc-result")).toContainText("M");
  await page.locator("#zl-data-btn").click();
  await expect(page.locator("#zl-data-dialog .zl-tab")).toHaveCount(5);
  await page.locator('#zl-data-dialog .zl-tab[data-kind="upload"]').click();
  await page.locator("#zl-data-dialog input[type=file]").setInputFiles(path.join(dir, "adsl.parquet"));
  await expect(page.locator("#zl-data-dialog .zl-data-report")).toContainText("ADSL");
  await page.locator('#zl-data-dialog [data-act="load"]').click();
  await expect(page.locator("#zl-data-dialog [data-slot=now]")).toContainText("Uploaded files", { timeout: 60000 });
  expect(new URL(page.url()).searchParams.get("data")).toMatch(/^[0-9a-f]{16}$/);
  await page.keyboard.press("Escape");
  // the canvas ran again: DMT01 on the female subjects only
  await expect(page.locator("#zc-result tr", { hasText: /^\s*M\s/ })).toHaveCount(0, { timeout: 60000 });
  await page.screenshot({ path: path.join(ZEAL, "build", "screens", "canvas-own-data.png") });
  // another tab without ?data= keeps the app's own data
  const other = await page.context().newPage();
  await other.goto("/api/data");
  expect(await other.textContent("body")).toContain("Zeal study (bundled)");
  await other.close();
});

test("a sample study from the Data dialog: its arms in the tables, its name in the header", async ({ page }) => {
  await page.goto("/canvas");
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"]);
  await page.locator("#zl-data-btn").click();
  await page.locator('#zl-data-dialog .zl-tab[data-kind="study"]').click();
  await page.locator('#zl-data-dialog input[name="zl-study"][value="cardiology"]').check();
  await page.screenshot({ path: path.join(ZEAL, "build", "screens", "data-dialog-studies.png") });
  await page.locator('#zl-data-dialog [data-act="load"]').click();
  await expect(page.locator("#zl-data-dialog [data-slot=now]")).toContainText("CARDIA-HF", { timeout: 90000 });
  await page.keyboard.press("Escape");
  await expect(page.locator("#zl-study")).toContainText("CARDIA-HF");
  await page.evaluate(() => window.zealCanvas.apps["zc-"].loadTemplate("DMT01"));
  await expect(page.locator("#zc-result")).toContainText("Cardiorenix 10 mg", { timeout: 60000 });
  await page.locator('a[data-nav="catalog"]').click();
  expect(new URL(page.url()).searchParams.get("data")).toMatch(/^[0-9a-f]{16}$/);
  await expect(page.locator(".zl-catalog-head")).toContainText("CARDIA-HF");
});

test("the TLG Catalog page: find an output, open it on the canvas; every result exports", async ({ page }) => {
  await page.goto("/catalog");
  await expect(page.locator(".zl-topic")).toHaveCount(19);
  await page.locator("#zl-catalog-q").fill("aet02");
  await expect(page.locator('.zl-tlg li[data-tlg]:not([hidden])')).toHaveCount(3);
  await page.screenshot({ path: path.join(ZEAL, "build", "screens", "catalog.png") });
  await page.locator('.zl-tlg li[data-tlg="AET02"] a').click();
  await expect(page.locator("#zc-result table.zeal-rtable")).toBeVisible({ timeout: 60000 });
  const tools = page.locator("#zc-result .bk-result-tools");
  await expect(tools.locator("[data-export]")).toHaveCount(10);
  const [dl] = await Promise.all([page.waitForEvent("download"), tools.locator('[data-export="rtf"]').click()]);
  expect(dl.suggestedFilename()).toBe("aet02.rtf");
  const [zip] = await Promise.all([page.waitForEvent("download"), tools.locator('[data-export="zip"]').click()]);
  expect(zip.suggestedFilename()).toBe("aet02.zip");
});

test("regions on the free canvas: an ADaM pipeline's steps as columns left to right, a block snaps into its step; bands without regions; the inspector in plain words", async ({ page }) => {
  await page.goto("/canvas");
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"]);
  await page.evaluate(() => { window.localStorage.removeItem("zeal:sections"); window.zealCanvas.apps["zc-"].setSections(true); });
  await page.evaluate(() => window.zealCanvas.apps["zc-"].loadTemplate("ZEAL_ADSL"));
  // the steps as columns (the board's regions), left to right, a stack per step
  await expect(page.locator("#zc-app .bk-region").first()).toBeVisible({ timeout: 60000 });
  // the columns, left to right in the order of the steps (once the canvas has laid the pipeline out)
  await expect.poll(() => page.locator("#zc-app .bk-region").evaluateAll((els) => els.map((e) => [e.getAttribute("data-stage"), e.getBoundingClientRect().x])
    .sort((a, b) => a[1] - b[1]).map((x) => x[0])), { timeout: 20000 }).toEqual(["source", "start", "merge", "timing", "flags", "events", "groups", "finish"]);
  const where = await page.evaluate(() => {
    const a = window.zealCanvas.apps["zc-"];
    const at = (fn) => a.pos[a.g.nodes.find((n) => n.fn === fn).id].x;
    return [at("adam.adsl_from_dm"), at("adam.derive_trt_dates"), at("adam.finalize")];
  });
  expect(where[0]).toBeLessThan(where[1]);
  expect(where[1]).toBeLessThan(where[2]);
  const id = await page.evaluate(() => window.zealCanvas.apps["zc-"].g.nodes.find((n) => n.fn === "adam.derive_trt_dates").id);
  await page.evaluate((i) => { const a = window.zealCanvas.apps["zc-"]; a.select(i); a.showPane("block"); }, id);
  await expect(page.locator(".bk-insp-plain")).toContainText("Step 4 of 8: Dates");
  await expect(page.locator(".bk-insp-plain")).toContainText("TRTSDTM");
  await page.screenshot({ path: path.join(ZEAL, "build", "screens", "canvas-regions.png") });
  // a Flags block added at the end snaps into its step: before the Output step, in the pipe
  const order = await page.evaluate(() => {
    const a = window.zealCanvas.apps["zc-"];
    const fin = a.g.nodes.find((n) => n.fn === "adam.finalize").id;
    const n = { id: "nnew", type: "call", fn: "adam.derive_pop_flags", args: [], op: "%>%" };
    a.addNode(n, null, fin);
    const chain = a.pipeChain(fin);
    return [chain.indexOf("nnew"), chain.indexOf(fin)];
  });
  expect(order[0]).toBeGreaterThanOrEqual(0);
  expect(order[0]).toBeLessThan(order[1]);
  // without regions: the steps as bands behind the stack (the round-4 view, kept)
  await page.evaluate(() => window.zealCanvas.apps["zc-"].setSections(false));
  await expect(page.locator("#zc-app .bk-stage-band").first()).toBeVisible();
  const steps = await page.locator("#zc-app .bk-stage-band").evaluateAll((els) => els.map((e) => e.getAttribute("data-stage")));
  expect(steps).toEqual(expect.arrayContaining(["start", "timing", "flags", "groups", "finish"]));
  await page.evaluate(() => window.zealCanvas.apps["zc-"].setSections(true));
});

test("sections on the free canvas: a TLG template in columns (Data, Layout & analyses, Output); a stack snaps into its section; the board link of an ADaM pipeline", async ({ page }) => {
  await page.goto("/canvas");
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"]);
  await page.evaluate(() => { window.localStorage.removeItem("zeal:sections"); window.zealCanvas.apps["zc-"].setSections(true); });
  await page.evaluate(() => window.zealCanvas.apps["zc-"].loadTemplate("AET02"));
  await expect(page.locator("#zc-app .bk-section")).toHaveCount(3, { timeout: 60000 });
  // left to right (once the canvas has laid the template out)
  await expect.poll(() => page.locator("#zc-app .bk-section").evaluateAll((els) => els.map((e) => [e.getAttribute("data-section"), e.getBoundingClientRect().x])
    .sort((a, b) => a[1] - b[1]).map((x) => x[0])), { timeout: 20000 }).toEqual(["data", "layout", "output"]);
  const x = await page.evaluate(() => {
    const a = window.zealCanvas.apps["zc-"];
    const at = (f) => a.pos[a.g.nodes.find(f).id].x;
    return { data: at((n) => n.type === "dataset"), layout: at((n) => n.fn === "basic_table"), output: at((n) => n.fn === "build_table") };
  });
  expect(x.data).toBeLessThan(x.layout);
  expect(x.layout).toBeLessThan(x.output);
  // a data stack dragged onto the output column snaps back into Data
  const back = await page.evaluate(() => {
    const a = window.zealCanvas.apps["zc-"];
    const ds = a.g.nodes.find((n) => n.type === "dataset");
    ds.x = 5000; ds.y = 10;
    a.computeStacks();
    a.arrangeSections(true);
    return a.pos[ds.id].x;
  });
  expect(back).toBe(x.data);
  // the inspector says where a block sits
  const bt = await page.evaluate(() => window.zealCanvas.apps["zc-"].g.nodes.find((n) => n.fn === "build_table").id);
  await page.evaluate((i) => { const a = window.zealCanvas.apps["zc-"]; a.select(i); a.showPane("block"); }, bt);
  await expect(page.locator(".bk-insp-plain-tlg")).toContainText("Section 3 of 3: Output");
  await page.screenshot({ path: path.join(ZEAL, "build", "screens", "canvas-sections.png") });
  // an ADaM pipeline: "Open on the board"
  await page.evaluate(() => window.zealCanvas.apps["zc-"].loadTemplate("ZEAL_ADAE"));
  await expect(page.locator("#zc-app .bk-board-btn")).toBeVisible({ timeout: 60000 });
  await page.locator("#zc-app .bk-board-btn").click();
  await page.waitForURL((u) => u.pathname === "/");
  await expect(page.locator(".zb-lane-ds").first()).toHaveText("ADAE", { timeout: 60000 });
});

test("the Tutorial: a button on the canvas page, lessons on a canvas of their own; the Code pane's tabs on two lines", async ({ page }) => {
  await page.goto("/canvas");
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"] && window.zealCanvas.apps["zt-"]);
  await page.evaluate(() => window.zealCanvas.apps["zc-"].loadTemplate("AET02"));
  await page.evaluate(() => window.zealCanvas.apps["zc-"].showPane("code"));
  const bars = page.locator("#zc-app .bk-deck-bar");
  await expect(bars).toHaveCount(4);
  await expect(bars.nth(3)).toContainText("Python");
  await expect(bars.nth(3).locator(".bk-deck-bar-sub")).toHaveText("pandas + zeal.tlg");
  const two = await bars.nth(0).locator(".bk-deck-bar-label").evaluate((el) => getComputedStyle(el).flexDirection);
  expect(two).toBe("column");
  await page.screenshot({ path: path.join(ZEAL, "build", "screens", "canvas-deck-tabs.png") });
  await page.locator(".bk-tutorial-btn").first().click();
  await expect(page.locator('.bk-view[data-view="tutorial"]')).toBeVisible();
});
