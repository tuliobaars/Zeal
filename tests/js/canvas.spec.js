// SPDX-License-Identifier: MIT
// Gen 4's canvas (zeal_editor.js and its CSS, unchanged) with
// Zeal's registry, driving the Python runtime: what the canvas sends is run by
// `python3 -m zeal run` and its status sent back, as Shiny would.
const { test, expect } = require("./fixtures");  // Playwright's, with the scripts' coverage when asked
const { execFileSync } = require("child_process");
const fs = require("fs");
const path = require("path");
const { ZEAL, build, openCanvas, send } = require("./harness");

const allZealBlocks = build("registry.zeal.json").blocks;
const adslFns = new Set(build("adsl.graph.json").nodes.map((n) => n.fn));
const zealBlocks = allZealBlocks.filter((b) => adslFns.has(b.fn)); // the blocks of the ADSL graph
const tokens = JSON.parse(require("fs").readFileSync(path.join(ZEAL, "www", "zeal_tokens.json"), "utf8"));
const shots = path.join(ZEAL, "build", "screens");
fs.mkdirSync(shots, { recursive: true });

function python(args, input) {
  return execFileSync("python3", ["-m", "zeal", ...args], { cwd: ZEAL, input, maxBuffer: 64 << 20 }).toString();
}

// the last graph the canvas sent, run in Python, its status sent back
async function roundTrip(page) {
  const graph = await page.evaluate(() => window.__sent.filter((s) => s.name === "z-graph").pop().value);
  const status = JSON.parse(python(["run"], graph));
  await send(page, "zeal-status", status);
  return { graph: JSON.parse(graph), status };
}

async function loadAdsl(page, opts = {}) {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await openCanvas(page, opts);
  await send(page, "zeal-data", { datasets: build("datasets.json") });
  await send(page, "zeal-graph", { graph: build("adsl.graph.json") });
  const rt = await roundTrip(page);
  return { errors, ...rt };
}

const blockIds = (g, fn) => g.nodes.filter((n) => n.fn === fn).map((n) => n.id);

test("the canvas draws Zeal's ADSL pipeline with the Python runtime's status", async ({ page }) => {
  const { errors, graph, status } = await loadAdsl(page);
  expect(errors).toEqual([]);
  await expect(page.locator(".bk-block")).toHaveCount(17);
  // the graph the canvas sends is the one it received
  expect(graph.nodes.map((n) => n.fn || n.dataset)).toEqual(build("adsl.graph.json").nodes.map((n) => n.fn || n.dataset));
  expect(graph.rev).toBe(status.rev);
  for (const b of zealBlocks) {
    const [id] = blockIds(graph, b.fn);
    const el = page.locator(`.bk-block[data-id="${id}"]`);
    await expect(el.locator(".bk-block-title")).toHaveText(b.label);
    await expect(el).toHaveClass(/bk-cat-adam/);
    await expect(el).toHaveClass(/bk-state-ok/);
    const st = status.nodes[id];
    await expect(el.locator(".bk-block-foot")).toContainText(`${st.rows} rows · ${st.cols} cols`);
    // summaries filled in: no "…" chip for a missing main argument
    await expect(el.locator(".bk-chip-missing")).toHaveCount(0);
  }
  await expect(page.locator(`.bk-block[data-id="${blockIds(graph, "adam.adsl_from_dm")[0]}"] .bk-delta`)).toHaveText("−20");
  await expect(page.locator(".bk-run")).toHaveClass(/bk-run-ok/);
  await page.screenshot({ path: path.join(shots, "canvas-adsl.png") });
  // a close-up at 100 %: the top of the stack, with its wires
  const dm = blockIds(graph, "adam.adsl_from_dm")[0];
  await page.evaluate((id) => { const a = window.zealCanvas.apps["z-"]; a.view.k = 1; a.applyView(); a.reveal(id); }, dm);
  await page.click(`.bk-block[data-id="${blockIds(graph, "adam.derive_trt_dates")[0]}"]`);
  await page.waitForTimeout(300);
  await page.screenshot({ path: path.join(shots, "canvas-adsl-detail.png") });
});

test("Zeal's colours: the ADaM category is the mint's dark ink in light mode, the mint in dark mode", async ({ page }) => {
  await loadAdsl(page);
  const [hue, light, dark] = tokens.categories.adam;
  const colour = () => page.locator(".bk-block.bk-cat-adam").first().evaluate((el) => getComputedStyle(el).getPropertyValue("--bk-c").trim());
  expect((await colour()).toLowerCase()).toBe(tokens.palette[hue][light].toLowerCase());
  await page.evaluate(() => { document.documentElement.setAttribute("data-bs-theme", "dark"); document.documentElement.setAttribute("data-zl-theme", "dark"); });
  expect((await colour()).toLowerCase()).toBe(tokens.palette[hue][dark].toLowerCase());
  expect(tokens.palette[hue][dark]).toBe("#91E0B7");
  await page.screenshot({ path: path.join(shots, "canvas-adsl-dark.png") });
});

test("the palette offers the ADaM blocks and the SDTM datasets", async ({ page }) => {
  await loadAdsl(page);
  const adam = page.locator('.bk-pal-sec[data-cat="adam"]');
  await expect(adam.locator(".bk-pal-sec-head")).toContainText("ADaM");
  await expect(adam.locator(".bk-pal-item")).toHaveCount(allZealBlocks.filter((b) => b.palette).length);
  for (const d of ["DM", "SUPPDM", "EX", "DS", "AE", "VS"]) await expect(page.locator(`.bk-pal-item[data-dataset="${d}"]`)).toHaveCount(1);
  // Gen 4's blocks are still there, first
  await expect(page.locator('.bk-pal-item[data-fn="filter"]')).toHaveCount(1);
});

test("editing a block in the inspector runs again in Python: keep the screen failures", async ({ page }) => {
  const { graph } = await loadAdsl(page);
  const [dm] = blockIds(graph, "adam.adsl_from_dm");
  const [fin] = blockIds(graph, "adam.finalize");
  await page.click(`.bk-block[data-id="${dm}"]`);
  const field = page.locator(".bk-inspector .bk-field", { hasText: "Keep screen failures" });
  await field.getByRole("button", { name: "Yes" }).click();
  const rt = await roundTrip(page);
  const arg = rt.graph.nodes.find((n) => n.id === dm).args.find((a) => a.name === "screen_failures");
  expect(arg.value).toBe("TRUE"); // the canvas writes R; Python reads it
  expect(rt.status.nodes[dm].rows).toBe(420);
  expect(rt.status.nodes[fin].state).toBe("ok");
  await expect(page.locator(`.bk-block[data-id="${fin}"] .bk-block-foot`)).toContainText("420 rows");
});

test("editing a code argument: two age cut-offs give three groups", async ({ page }) => {
  const { graph } = await loadAdsl(page);
  const [age] = blockIds(graph, "adam.derive_age_group");
  await page.click(`.bk-block[data-id="${age}"]`);
  const input = page.locator(".bk-inspector .bk-field", { hasText: "Cut-offs" }).locator("input");
  await expect(input).toHaveValue("45");
  await input.fill("c(45, 65)");
  await input.press("Enter");
  const rt = await roundTrip(page);
  const sch = rt.status.schemas[rt.status.nodes[age].schema];
  expect(sch.find((c) => c.n === "AGEGR1").v).toEqual(["45-<65", "<45", ">=65"]);
  await expect(page.locator(`.bk-block[data-id="${age}"] .bk-block-sum`)).toContainText("45, 65");
  // R code Zeal cannot read is reported on the block, not guessed
  await input.fill("seq(40, 70, 10)");
  await input.press("Enter");
  const bad = await roundTrip(page);
  expect(bad.status.nodes[age].state).toBe("error");
  await expect(page.locator(`.bk-block[data-id="${age}"]`)).toHaveClass(/bk-state-error/);
  await expect(page.locator(`.bk-block[data-id="${age}"] .bk-block-foot`)).toContainText("is R code");
});

test("the canvas's R literals are read back exactly by Python", async ({ page }) => {
  await loadAdsl(page);
  const values = ["ACTARM", 'quote " and \\ backslash', "é ≥ <45 — ü", "tab\tnew\nline", "", "a`b", "SAFFL == \"Y\""];
  const written = await page.evaluate((vals) => {
    const R = window.zealCanvas.R;
    return {
      str: vals.map((v) => R.str(v)),
      vec: R.vec(vals),
      named: R.namedVec(vals.map((v, i) => ["k" + i, v])),
      odd: R.namedVec([["non syntactic name", "x"], ["ok", "y"]]),
    };
  }, values);
  const script = `
import json, sys
from zeal import rlit
w = json.loads(sys.stdin.read())
print(json.dumps({"str": [rlit.to_python(rlit.read(s)) for s in w["str"]],
                  "vec": rlit.to_python(rlit.read(w["vec"])),
                  "named": rlit.to_python(rlit.read(w["named"])),
                  "odd": rlit.to_python(rlit.read(w["odd"]))}))`;
  const back = JSON.parse(execFileSync("python3", ["-c", script], { cwd: ZEAL, input: JSON.stringify(written) }).toString());
  expect(back.str).toEqual(values);
  expect(back.vec).toEqual(values);
  expect(back.named).toEqual(Object.fromEntries(values.map((v, i) => ["k" + i, v])));
  expect(back.odd).toEqual({ "non syntactic name": "x", ok: "y" });
});

test("fix 1: the registry's icons draw the blocks, the palette and the inspector", async ({ page }) => {
  const { graph } = await loadAdsl(page);
  const icons = build("registry.json").icons;
  for (const b of zealBlocks) {
    const [id] = blockIds(graph, b.fn);
    const svg = await page.locator(`.bk-block[data-id="${id}"] .bk-block-ico svg`).innerHTML();
    expect(svg.length, b.fn).toBeGreaterThan(10);
    // exactly the registry's icon, as the browser serialises it
    const want = await page.evaluate((m) => { const e = document.createElementNS("http://www.w3.org/2000/svg", "svg"); e.innerHTML = m; return e.innerHTML; }, icons[b.icon]);
    expect(svg, b.fn).toBe(want);
  }
  // a Gen 4 category takes the icon the registry names for it (Zeal's)
  const data = await page.locator('.bk-pal-item[data-dataset="DM"] .bk-pal-ico svg').innerHTML();
  expect(data).toContain("ellipse");
  await page.click(`.bk-block[data-id="${blockIds(graph, "adam.derive_trt_dates")[0]}"]`);
  expect((await page.locator(".bk-insp-ico svg").first().innerHTML()).length).toBeGreaterThan(10);
});

test("fix 2 and 3: the code's language and an argument's placeholder", async ({ page }) => {
  const { graph } = await loadAdsl(page, { code: { lang: "Python", button: "Show Python", placeholder: "a value" } });
  await expect(page.locator(".bk-top .bk-btn-primary")).toHaveText("Show Python");
  await page.click(`.bk-block[data-id="${blockIds(graph, "adam.derive_age_group")[0]}"]`);
  // the argument's own placeholder (registry), not "R code"
  await expect(page.locator(".bk-inspector .bk-field", { hasText: "Cut-offs" }).locator("input")).toHaveAttribute("placeholder", "45 or c(45, 65)");
  // the toolbar's tip names the button as configured
  await page.locator(".bk-top .bk-tip").first().click();
  await expect(page.locator(".bk-pop")).toContainText("Show Python");
});

test("the editor without the new settings is as in Gen 4: Show R code, R code placeholders, its own icons", async ({ page }) => {
  const td = JSON.parse(JSON.stringify(build("registry.json")));
  delete td.icons;
  td.categories.forEach((c) => { delete c.icon; });
  td.blocks.forEach((b) => { delete b.icon; });
  await openCanvas(page, { registry: td });
  await expect(page.locator(".bk-top .bk-btn-primary")).toHaveText("Show R code");
  await send(page, "zeal-graph", { graph: build("adsl.graph.json") });
  const dmId = build("adsl.graph.json").nodes.find((n) => n.fn === "adam.adsl_from_dm").id;
  // a category without an icon of its own: Gen 4's built-in one, or none (adam is not a Gen 4 category)
  expect(await page.locator(`.bk-block[data-id="${dmId}"] .bk-block-ico svg`).innerHTML()).toBe("");
  const ds = build("adsl.graph.json").nodes.find((n) => n.dataset === "DM").id;
  expect(await page.locator(`.bk-block[data-id="${ds}"] .bk-block-ico svg`).innerHTML()).toContain("ellipse");
});
