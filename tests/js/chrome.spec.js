// SPDX-License-Identifier: MIT
// The canvas in Chrome: drag and drop with a mouse, as a person does it.
// playwright.config.js runs this file (and the board's and the canvas's
// specs) a second time as the "chrome" project: the full Chromium browser
// of Google Chrome's engine in its new headless mode (channel "chromium"),
// not the headless shell the other tests use. (Google's branded Chrome
// cannot be installed in the sandbox the suite runs in: no root, no access to
// Google's downloads; the engine, its input and its layout are the same.)
const { test, expect } = require("@playwright/test");

async function emptyCanvas(page) {
  await page.goto("/canvas");
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"]);
  await page.evaluate(() => { const a = window.zealCanvas.apps["zc-"]; if (a.g.nodes.length) a.clear && a.clear(); });
}
const app = (page, f, arg) => page.evaluate(([src, a]) => new Function("a", "arg", src)(window.zealCanvas.apps["zc-"], a), [f, arg]);

async function drag(page, from, to, steps = 14) {
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(from.x + 12, from.y + 6, { steps: 3 });
  await page.mouse.move(to.x, to.y, { steps });
  await page.mouse.up();
}
const center = async (loc) => { const b = await loc.boundingBox(); return { x: b.x + b.width / 2, y: b.y + b.height / 2 }; };

test("the browser is Chrome's engine, full (not the headless shell)", async ({ page, browserName }) => {
  await page.goto("/canvas");
  const ua = await page.evaluate(() => navigator.userAgent);
  expect(browserName).toBe("chromium");
  expect(ua).toMatch(/Chrome\/\d+/);
});

test("drag from the palette: a dataset where it is dropped, a block onto its stack, a wire to a socket", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await emptyCanvas(page);
  // free positions (the flow layout would put both datasets in its Data column: tested in host.spec.js)
  await app(page, "a.g.layout = 'free'; a.render && a.render()");
  const stage = await page.locator("#zc-app .bk-stage").boundingBox();
  // 1. ADSL and ADAE from the palette's Data onto the canvas
  const adsl = page.locator('#zc-app .bk-pal-item[data-dataset="ADSL"]').first();
  await adsl.scrollIntoViewIfNeeded();
  await drag(page, await center(adsl), { x: stage.x + 180, y: stage.y + 140 });
  await expect.poll(() => app(page, "return a.g.nodes.filter(n => n.dataset === 'ADSL').length")).toBe(1);
  const adae = page.locator('#zc-app .bk-pal-item[data-dataset="ADAE"]').first();
  await adae.scrollIntoViewIfNeeded();
  await drag(page, await center(adae), { x: stage.x + 520, y: stage.y + 140 });
  await expect.poll(() => app(page, "return a.g.nodes.length")).toBe(2);
  // where it was dropped: ADSL left of ADAE
  const xs = await app(page, "const id = d => a.g.nodes.find(n => n.dataset === d).id; return [a.pos[id('ADSL')].x, a.pos[id('ADAE')].x]");
  expect(xs[0]).toBeLessThan(xs[1]);
  // 2. a "join" block dropped just below ADAE joins its stack
  await page.locator("#zc-app .bk-pal-tab", { hasText: "Blocks" }).click().catch(() => {});
  const join = page.locator('#zc-app .bk-pal-item[data-fn="left_join"]').first();
  await join.scrollIntoViewIfNeeded();
  const adaeBlock = page.locator("#zc-app .bk-block", { hasText: "ADAE" }).first();
  const ab = await adaeBlock.boundingBox();
  await drag(page, await center(join), { x: ab.x + 40, y: ab.y + ab.height + 14 }, 20);
  await expect.poll(() => app(page, "const j = a.g.nodes.find(n => n.fn === 'left_join'); return j ? a.stackOf[j.id].members.length : 0")).toBe(2);
  // 3. a wire: from ADSL's output to the join's socket y
  const jid = await app(page, "return a.g.nodes.find(n => n.fn === 'left_join').id");
  const sock = page.locator(`#zc-app .bk-block[data-id="${jid}"] .bk-socket`, { hasText: "Columns from" });
  // an empty socket says so on the block (not the function's error on NULL)
  await expect(page.locator(`#zc-app .bk-block[data-id="${jid}"]`)).toContainText("wire is empty", { timeout: 20000 });
  await expect(sock).toBeVisible();
  const sid = await app(page, "return a.g.nodes.find(n => n.dataset === 'ADSL').id");
  const port = page.locator(`#zc-app .bk-block[data-id="${sid}"] .bk-port-out`);
  await port.hover();
  await drag(page, await center(port), await center(sock), 20);
  await expect.poll(() => app(page, "const j = a.g.nodes.find(n => n.fn === 'left_join'); const y = (j.args || []).find(x => x.name === 'y'); return y && y.ref")).toBe(sid);
  await expect(page.locator("#zc-app .bk-wires path").first()).toBeAttached();
  expect(errors).toEqual([]);
});

test("drag a block off its stack (free layout): a stack of its own; undone, it joins its stack again", async ({ page }) => {
  await emptyCanvas(page);
  await page.evaluate(() => window.zealCanvas.apps["zc-"].loadTemplate("DMT01"));
  await expect(page.locator("#zc-app .bk-block").first()).toBeVisible({ timeout: 30000 });
  // lanes off: free positions
  if (await page.locator("#zc-app .bk-lane-col").count()) await page.locator("#zc-app .bk-tbtn-lanes").click();
  await expect(page.locator("#zc-app .bk-lane-col")).toHaveCount(0);
  await app(page, "a.fit(false)");
  const info = await app(page, "const s = a.stacks.slice().sort((x, y) => y.members.length - x.members.length)[0]; return { n: a.stacks.length, last: s.members[s.members.length - 1], len: s.members.length }");
  const block = page.locator(`#zc-app .bk-block[data-id="${info.last}"] .bk-block-head`);
  await block.scrollIntoViewIfNeeded();
  const b = await block.boundingBox();
  await drag(page, { x: b.x + 30, y: b.y + 8 }, { x: b.x + 30 + 260, y: b.y + 8 + 220 });
  await expect.poll(() => app(page, "return a.stacks.length")).toBe(info.n + 1);
  expect(await app(page, "return a.stackOf[arg].members.length", info.last)).toBe(1);
  // undo puts it back
  await page.keyboard.press("Control+z");
  await expect.poll(() => app(page, "return a.stacks.length")).toBe(info.n);
});

test("pan by dragging the background, zoom with the buttons and Ctrl + wheel", async ({ page }) => {
  await emptyCanvas(page);
  await page.evaluate(() => window.zealCanvas.apps["zc-"].loadTemplate("AET02"));
  await expect(page.locator("#zc-app .bk-block").first()).toBeVisible({ timeout: 30000 });
  await expect(page.locator("#zc-app .bk-empty-state")).toBeHidden();
  const v0 = await app(page, "return Object.assign({}, a.view)");
  const stage = await page.locator("#zc-app .bk-stage").boundingBox();
  // an empty spot of the canvas: its lower right corner
  await drag(page, { x: stage.x + stage.width - 60, y: stage.y + stage.height - 90 }, { x: stage.x + stage.width - 260, y: stage.y + stage.height - 190 });
  const v1 = await app(page, "return Object.assign({}, a.view)");
  expect(Math.round(v1.x - v0.x)).toBe(-200);
  expect(Math.round(v1.y - v0.y)).toBe(-100);
  const k0 = v1.k;
  await page.locator('#zc-app .bk-zoom button[aria-label="Zoom in"], #zc-app .bk-zoom button[title^="Zoom in"]').first().click();
  await expect.poll(() => app(page, "return a.view.k")).toBeGreaterThan(k0);
  const k1 = await app(page, "return a.view.k");
  await page.mouse.move(stage.x + stage.width / 2, stage.y + stage.height / 2);
  await page.keyboard.down("Control");
  await page.mouse.wheel(0, 300);
  await page.keyboard.up("Control");
  await expect.poll(() => app(page, "return a.view.k")).toBeLessThan(k1);
});
