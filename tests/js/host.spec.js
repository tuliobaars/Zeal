// SPDX-License-Identifier: MIT
// Gen 4's free canvas on Zeal's host: the Shiny stand-in over HTTP, the
// Python runtime behind it, the canvas fixes switched on by the host's config.
const { test, expect } = require("./fixtures");  // Playwright's, with the scripts' coverage when asked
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
  await expect(page.locator("#zc-app .bk-wire-legend li")).toHaveCount(9); // with "flow": a chain from column to column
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
  // the drop zone sits in the dialog (it shared a class with the header's menus: absolute, over the page)
  expect(await page.locator("#zl-data-dialog .zl-dropzone").evaluate((e) => getComputedStyle(e).position)).toBe("static");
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
  await expect(page.locator(".zl-topic")).toHaveCount(20);
  await page.locator("#zl-catalog-q").fill("aet02");
  // AET02 and its two variants, and the two flows from SDTM to it (Zeal · from SDTM to an output)
  await expect(page.locator('.zl-tlg li[data-tlg]:not([hidden])')).toHaveCount(5);
  await expect(page.locator('.zl-tlg li[data-tlg="ZEAL_SDTM_AET02"]:not([hidden])')).toHaveCount(1);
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

test("lanes on the free canvas: an ADaM pipeline left to right, one column per step; a block snaps into its step; the inspector in plain words", async ({ page }) => {
  await page.goto("/canvas");
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"]);
  await page.evaluate(() => window.zealCanvas.apps["zc-"].loadTemplate("ZEAL_ADSL"));
  await expect(page.locator("#zc-app .bk-lane-col").first()).toBeVisible({ timeout: 60000 });
  // the columns: the eight steps, sources (left) to output (right); their names in the bar on top
  const steps = await page.locator("#zc-app .bk-lane-col").evaluateAll((els) => els.map((e) => e.getAttribute("data-stage")));
  expect(steps).toEqual(["source", "start", "merge", "timing", "flags", "events", "groups", "finish"]);
  await expect(page.locator("#zc-app .bk-lane-bar .bk-lane-step")).toHaveCount(8);
  await expect(page.locator("#zc-app .bk-lane-name")).toHaveText(["ADSL"]);
  // each block in its step's column: further right the nearer the output
  const xs = await page.evaluate(() => {
    const a = window.zealCanvas.apps["zc-"];
    const x = (fn) => a.pos[a.g.nodes.find((n) => n.fn === fn).id].x;
    return [x("adam.adsl_from_dm"), x("adam.merge_supp"), x("adam.derive_trt_dates"), x("adam.derive_pop_flags"), x("adam.derive_disposition"), x("adam.derive_age_group"), x("adam.finalize")];
  });
  for (let i = 1; i < xs.length; i++) expect(xs[i]).toBeGreaterThan(xs[i - 1]);
  // two blocks of one step: one column, one below the other
  const same = await page.evaluate(() => {
    const a = window.zealCanvas.apps["zc-"];
    const p = (fn) => a.pos[a.g.nodes.find((n) => n.fn === fn).id];
    return [p("adam.derive_age_group").x === p("adam.derive_region").x, p("adam.derive_region").y > p("adam.derive_age_group").y];
  });
  expect(same).toEqual([true, true]);
  const id = await page.evaluate(() => window.zealCanvas.apps["zc-"].g.nodes.find((n) => n.fn === "adam.derive_trt_dates").id);
  await page.evaluate((i) => { const a = window.zealCanvas.apps["zc-"]; a.select(i); a.showPane("block"); }, id);
  await expect(page.locator(".bk-insp-plain")).toContainText("Step 4 of 8: Dates");
  await expect(page.locator(".bk-insp-plain")).toContainText("In the ADSL lane, column 3 (Dates)");
  await expect(page.locator(".bk-insp-plain")).toContainText("TRTSDTM");
  await page.screenshot({ path: path.join(ZEAL, "build", "screens", "canvas-lanes.png") });
  // a Flags block added at the end of the pipeline snaps into the Flags column, before the Output
  const order = await page.evaluate(() => {
    const a = window.zealCanvas.apps["zc-"];
    const fin = a.g.nodes.find((n) => n.fn === "adam.finalize").id;
    const n = { id: "nnew", type: "call", fn: "adam.derive_pop_flags", args: [], op: "%>%" };
    a.addNode(n, null, fin);
    a.computeStacks();
    a.place();
    const s = a.stackOf["nnew"].members;
    const flags = a.g.nodes.find((m) => m.fn === "adam.derive_pop_flags" && m.id !== "nnew").id;
    return [s.indexOf("nnew"), s.indexOf(fin), a.pos["nnew"].x === a.pos[flags].x];
  });
  expect(order[0]).toBeLessThan(order[1]);
  expect(order[2]).toBe(true);
  // a block dragged to another step's column of its lane snaps back into its own step (once the run of the
  // block added above is over, ok or not (it lacks its DS): it draws the blocks again)
  await expect(page.locator("#zc-app .bk-run")).toHaveClass(/bk-run-(ok|error)/, { timeout: 30000 });
  const tv = await page.evaluate(() => { const a = window.zealCanvas.apps["zc-"]; const n = a.g.nodes.find((m) => m.fn === "adam.derive_trt_vars"); return { id: n.id, x: a.pos[n.id].x, len: a.stackOf[n.id].members.length }; });
  await page.evaluate((i) => { const a = window.zealCanvas.apps["zc-"]; a.select(null); a.showPane("result"); a.fit(false); a.reveal(i); }, tv.id);
  await expect(page.locator(`#zc-app .bk-block[data-id="${tv.id}"] .bk-block-head`)).toBeVisible();
  let head = null;
  await expect.poll(async () => (head = await page.locator(`#zc-app .bk-block[data-id="${tv.id}"] .bk-block-head`).boundingBox()) !== null).toBe(true);
  const dates = await page.locator('#zc-app .bk-lane-step[data-stage="timing"]').boundingBox();
  await page.mouse.move(head.x + 20, head.y + 8);
  await page.mouse.down();
  await page.mouse.move(dates.x + 30, head.y + 40, { steps: 12 });
  await expect(page.locator("#zc-app .bk-slot")).toBeVisible();
  await page.mouse.up();
  await expect.poll(() => page.evaluate((i) => { const a = window.zealCanvas.apps["zc-"]; return [a.pos[i].x, a.stackOf[i].members.length]; }, tv.id)).toEqual([tv.x, tv.len]);
  // lanes off: free positions; on again
  await page.locator("#zc-app .bk-tbtn-lanes").click();
  await expect(page.locator("#zc-app .bk-lane-col")).toHaveCount(0);
  await page.locator("#zc-app .bk-tbtn-lanes").click();
  await expect(page.locator("#zc-app .bk-lane-col")).toHaveCount(8);
});

test("canvas templates: a gallery of whole pipelines on the canvas; one opens in lanes", async ({ page }) => {
  await page.goto("/canvas");
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"]);
  // the empty canvas shows the featured ones; the bar's button, all of them
  await expect(page.locator("#zc-app .bk-empty-state .bk-gal-card")).toHaveCount(3);
  await page.locator("#zc-app .bk-btn-gallery").click();
  const cards = page.locator(".bk-gallery .bk-gal-card");
  await expect(cards).toHaveCount(16);  // r7: ADLB (a pipeline) and SDTM -> LBT01 (a flow)
  await expect(page.locator('.bk-gallery .bk-gal-section[data-kind="pipeline"] .bk-gal-card')).toHaveCount(9);
  await expect(page.locator('.bk-gallery .bk-gal-section[data-kind="flow"] .bk-gal-card')).toHaveCount(7);
  await expect(page.locator(".bk-gallery .bk-gal-out")).toHaveCount(8);
  await page.screenshot({ path: path.join(ZEAL, "build", "screens", "canvas-gallery.png") });
  await page.locator('.bk-gallery .bk-gal-card[data-template="ZEAL_STUDY"]').click();
  await expect(page.locator(".bk-gallery")).toHaveCount(0);
  await expect(page.locator("#zc-app .bk-lane-name")).toHaveText(["ADSL", "ADAE"], { timeout: 60000 });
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

test("flow on the canvas: any module's blocks in categories, left to right (data, prepare, layout, analyze, output)", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/canvas");
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"]);
  await page.evaluate(() => window.zealCanvas.apps["zc-"].loadTemplate("AET02"));
  await expect(page.locator("#zc-app .bk-run")).toHaveClass(/bk-run-ok/, { timeout: 60000 });
  // a TLG Catalog template (no Zeal step): the columns of the categories it uses, in the order of a dataflow
  const cols = await page.locator("#zc-app .bk-lane-col").evaluateAll((els) => els.map((e) => e.getAttribute("data-stage")));
  const order = ["data", "prep", "layout", "analyze", "output"];
  expect(cols.length).toBeGreaterThanOrEqual(3);
  expect(cols).toEqual(order.filter((c) => cols.includes(c)));
  expect(cols[0]).toBe("data");
  expect(cols[cols.length - 1]).toBe("output");
  await expect(page.locator("#zc-app .bk-lane-col-flow")).toHaveCount(cols.length);
  // every block in a column at or right of its category's (a chain never goes back: a layout call after an
  // analysis stays in its column), the columns left to right, and along a chain never leftwards
  const f = await page.evaluate(() => {
    const a = window.zealCanvas.apps["zc-"];
    const L = a.computeLanes();
    const ids = L.cols.map((c) => c.id);
    const nodes = a.g.nodes.map((n) => ({ id: n.id, cat: ids.indexOf(a.flowCat(n)), k: L.col[n.id], x: a.pos[n.id].x }));
    const chains = a.g.nodes.filter((n) => a.stackOf[n.id] && a.stackOf[n.id].head === n.id).map((n) => a.stackOf[n.id].members.map((m) => L.col[m]));
    return { nodes, chains };
  });
  for (const n of f.nodes) expect(n.k, n.id).toBeGreaterThanOrEqual(n.cat);
  for (const a of f.nodes) for (const b of f.nodes) if (a.k < b.k) expect(a.x).toBeLessThan(b.x);
  for (const ch of f.chains) for (let i = 1; i < ch.length; i++) expect(ch[i]).toBeGreaterThanOrEqual(ch[i - 1]);
  // the connectors of the flow say so (role "flow"), and the legend lists them
  expect(await page.locator("#zc-app .bk-wires path.bk-role-flow").count()).toBeGreaterThan(0);
  await page.locator("#zc-app .bk-wire-legend summary").click();
  await expect(page.locator("#zc-app .bk-wire-legend li", { hasText: "next column" })).toBeVisible();
  // the lanes button turns the flow off (free positions) and on again
  await page.locator("#zc-app .bk-tbtn-lanes").click();
  await expect(page.locator("#zc-app .bk-lane-col")).toHaveCount(0);
  await page.locator("#zc-app .bk-tbtn-lanes").click();
  await expect(page.locator("#zc-app .bk-lane-col")).toHaveCount(cols.length);
  fs.mkdirSync(path.join(ZEAL, "build", "screens"), { recursive: true });
  await page.screenshot({ path: path.join(ZEAL, "build", "screens", "canvas-flow-aet02.png") });
  expect(errors).toEqual([]);
});

test("flow from SDTM to an output: the ADaM steps then the table's, the TLG on the row of the ADaM it reads", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/canvas");
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"]);
  await page.evaluate(() => window.zealCanvas.apps["zc-"].loadTemplate("ZEAL_SDTM_AET02"));
  await expect(page.locator("#zc-app .bk-run")).toHaveClass(/bk-run-ok/, { timeout: 90000 });
  const cols = await page.locator("#zc-app .bk-lane-col").evaluateAll((els) => els.map((e) => e.getAttribute("data-stage")));
  // Zeal's steps first (source ... finish), then only the analysis columns the table uses
  expect(cols.slice(0, 8)).toEqual(["source", "start", "merge", "timing", "flags", "events", "groups", "finish"]);
  expect(cols[cols.length - 1]).toBe("output");
  expect(cols).not.toContain("data"); // the ADaM steps read the data already
  await expect(page.locator("#zc-app .bk-lane-name").first()).toHaveText("ADSL");
  // the table's chain shares a row with a lane, right of its Output (first-fit: no overlap)
  const L = await page.evaluate(() => { const a = window.zealCanvas.apps["zc-"]; const L = a.computeLanes(); return { rows: L.rows.length, lanes: L.lanes.length, first: L.rows[0].lanes.map((l) => [l.name, l.k0, l.k1]) }; });
  expect(L.lanes).toBeGreaterThanOrEqual(3);
  expect(L.rows).toBeLessThan(L.lanes);
  // ADSL's row goes on with the table's chains, each right of the one before
  expect(L.first[0][0]).toBe("ADSL");
  for (let i = 1; i < L.first.length; i++) expect(L.first[i][1]).toBeGreaterThan(L.first[i - 1][2]);
  await expect(page.locator("#zc-result table.zeal-rtable")).toBeVisible({ timeout: 60000 });
  await page.screenshot({ path: path.join(ZEAL, "build", "screens", "canvas-flow-sdtm-aet02.png") });
  expect(errors).toEqual([]);
});
