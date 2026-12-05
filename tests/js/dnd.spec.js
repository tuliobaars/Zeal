// SPDX-License-Identifier: MIT
// The canvas by hand, as a person works it in Chrome: blocks dragged from the
// palette onto the canvas, dropped under another block (a stack: a pipe),
// a stack moved by its head, a block pulled out of a stack and Undo, a click
// that opens the inspector, a wire drawn from a block's output to another's
// socket, and a Zeal block dropped anywhere on a lane snapping into its step.
// The canvas uses pointer events (zeal_editor.js track()): these are real mouse
// gestures (Playwright drives Chromium's input), not calls of the editor.
// playwright.config.js runs this file twice: in the headless shell and in the
// full Chromium build (project "chrome": the browser Chrome is made from).
const { test, expect } = require("./fixtures");  // Playwright's, with the scripts' coverage when asked

const APP = "zc-";
const app = (page, f, arg) => page.evaluate(([src, a]) => { const e = window.zealCanvas.apps["zc-"]; return new Function("e", "a", src)(e, a); }, [f, arg]);

async function openEmpty(page) {
  await page.goto("/canvas");
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"]);
  await page.evaluate(() => window.zealCanvas.apps["zc-"].newCanvas());
  await expect(page.locator("#zc-app .bk-block")).toHaveCount(0);
}
async function paletteItem(page, sel) {
  const it = page.locator(`#zc-app .bk-pal-item${sel}`).first();
  await it.scrollIntoViewIfNeeded();
  return it;
}
// a real drag: press, move in steps (the editor starts a drag after 5 px), release
async function drag(page, from, to) {
  let b = null;  // the canvas draws its blocks again after a run: wait for the one to grab
  await expect.poll(async () => (b = await from.boundingBox()) !== null, { timeout: 15000 }).toBe(true);
  await page.mouse.move(b.x + Math.min(30, b.width / 2), b.y + Math.min(12, b.height / 2));
  await page.mouse.down();
  await page.mouse.move(b.x + 40, b.y + 20, { steps: 4 });
  await page.mouse.move(to.x, to.y, { steps: 16 });
  await page.mouse.up();
}
async function stageAt(page, fx, fy) {
  const s = await page.locator("#zc-app .bk-stage").boundingBox();
  return { x: s.x + s.width * fx, y: s.y + s.height * fy };
}

test("blocks from the palette onto the canvas: a dataset, then blocks dropped under it make a pipe", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await openEmpty(page);
  await drag(page, await paletteItem(page, '[data-dataset="ADSL"]'), await stageAt(page, 0.25, 0.2));
  await expect(page.locator("#zc-app .bk-block")).toHaveCount(1);
  const ds = await app(page, "return e.g.nodes[0];");
  expect(ds.type).toBe("dataset");
  // "Filter rows" dropped just under the dataset: it goes into its stack, reading it
  const head = await page.locator(`#zc-app .bk-block[data-id="${ds.id}"]`).boundingBox();
  await drag(page, await paletteItem(page, '[data-fn="filter"]'), { x: head.x + 40, y: head.y + head.height + 14 });
  await expect(page.locator("#zc-app .bk-block")).toHaveCount(2);
  let g = await app(page, "return e.g.nodes.map(n => ({ id: n.id, fn: n.fn, input: n.input }));");
  const filter = g.find((n) => n.fn === "filter");
  expect(filter.input).toBe(ds.id);
  // "Count" under "Filter rows": a pipe of three
  const fb = await page.locator(`#zc-app .bk-block[data-id="${filter.id}"]`).boundingBox();
  await drag(page, await paletteItem(page, '[data-fn="count"]'), { x: fb.x + 40, y: fb.y + fb.height + 14 });
  await expect(page.locator("#zc-app .bk-block")).toHaveCount(3);
  g = await app(page, "return e.g.nodes.map(n => ({ id: n.id, fn: n.fn, input: n.input }));");
  expect(g.find((n) => n.fn === "count").input).toBe(filter.id);
  expect(await app(page, "return e.stackOf[a].members.length;", ds.id)).toBe(3);
  // a block dropped far from any other: a stack of its own
  await drag(page, await paletteItem(page, '[data-fn="mutate"]'), await stageAt(page, 0.7, 0.75));
  g = await app(page, "return e.g.nodes.map(n => ({ id: n.id, fn: n.fn, input: n.input }));");
  expect(g.find((n) => n.fn === "mutate").input || null).toBe(null);
  expect(errors).toEqual([]);
});

test("a stack moves by its head; a block pulled out of a stack (with Shift: what is under it too); Undo puts it back", async ({ page }) => {
  await openEmpty(page);
  await app(page, "e.loadTemplate('AET02');");
  await expect(page.locator("#zc-app .bk-run")).toHaveClass(/bk-run-(ok|error)/, { timeout: 60000 });
  // lanes off: free positions (the flow layout would put the blocks back in their columns)
  await page.locator("#zc-app .bk-tbtn-lanes").click();
  await expect(page.locator("#zc-app .bk-lane-col")).toHaveCount(0);
  await app(page, "e.fit(false);");
  const chain = await app(page, "const h = e.g.nodes.find(n => n.fn === 'basic_table').id; return e.stackOf[h].members;");
  expect(chain.length).toBeGreaterThan(3);
  const before = await app(page, "return a.map(id => ({ x: e.pos[id].x, y: e.pos[id].y }));", chain);
  // the head, dragged 120 px right and 60 px down: every member follows by the same amount
  const hb = await page.locator(`#zc-app .bk-block[data-id="${chain[0]}"] .bk-block-head`).boundingBox();
  await drag(page, page.locator(`#zc-app .bk-block[data-id="${chain[0]}"] .bk-block-head`), { x: hb.x + 30 + 120, y: hb.y + 12 + 60 });
  const after = await app(page, "return a.map(id => ({ x: e.pos[id].x, y: e.pos[id].y }));", chain);
  const dx = after[0].x - before[0].x, dy = after[0].y - before[0].y;
  expect(dx).toBeGreaterThan(60);
  for (let i = 1; i < chain.length; i++) {
    expect(after[i].x - before[i].x).toBeCloseTo(dx, 0);
    expect(after[i].y - before[i].y).toBeCloseTo(dy, 0);
  }
  // the third block pulled out to an empty corner: it alone leaves, the pipe closes up under it
  const third = chain[2];
  const stage = await page.locator("#zc-app .bk-stage").boundingBox();
  const corner = { x: stage.x + 90, y: stage.y + stage.height - 70 };
  await drag(page, page.locator(`#zc-app .bk-block[data-id="${third}"] .bk-block-head`), corner);
  let split = await app(page, "return { head: e.stackOf[a[0]].members.length, alone: e.stackOf[a[2]].members, into: e.g.nodes.find(n => n.id === a[3]).input };", chain);
  expect(split.head).toBe(chain.length - 1);
  expect(split.alone).toEqual([third]);
  expect(split.into).toBe(chain[1]);  // the block under it now reads the one above it
  // Undo: the pipe is whole again
  await page.keyboard.press("Control+z");
  await expect.poll(() => app(page, "return e.stackOf[a[0]].members.length;", chain)).toBe(chain.length);
  // Shift + drag: the block and everything under it leave together
  await page.keyboard.down("Shift");
  await drag(page, page.locator(`#zc-app .bk-block[data-id="${third}"] .bk-block-head`), corner);
  await page.keyboard.up("Shift");
  split = await app(page, "return { head: e.stackOf[a[0]].members.length, tail: e.stackOf[a[2]].members };", chain);
  expect(split.head).toBe(2);
  expect(split.tail).toEqual(chain.slice(2));
  await page.keyboard.press("Control+z");
  await expect.poll(() => app(page, "return e.stackOf[a[0]].members.length;", chain)).toBe(chain.length);
  // a click without moving: the block is selected, its inspector opens
  await page.locator(`#zc-app .bk-block[data-id="${chain[1]}"] .bk-block-head`).click();
  await expect(page.locator("#zc-app .bk-inspector")).toBeVisible();
  expect(await app(page, "return e.selected;")).toBe(chain[1]);
});

test("a wire drawn by hand: a dataset's output to a block's socket", async ({ page }) => {
  await openEmpty(page);
  await drag(page, await paletteItem(page, '[data-dataset="ADSL"]'), await stageAt(page, 0.2, 0.2));
  await drag(page, await paletteItem(page, '[data-dataset="ADAE"]'), await stageAt(page, 0.2, 0.55));
  // "left_join" (a socket y = the other data frame) dropped under ADAE: it reads ADAE
  const ids = await app(page, "return e.g.nodes.map(n => n.id);");
  const ae = await page.locator(`#zc-app .bk-block[data-id="${ids[1]}"]`).boundingBox();
  await drag(page, await paletteItem(page, '[data-fn="left_join"]'), { x: ae.x + 40, y: ae.y + ae.height + 14 });
  const join = await app(page, "return e.g.nodes.find(n => n.fn === 'left_join').id;");
  // the run the new block started is over (it draws the blocks again): then the socket stays where it is
  await expect(page.locator("#zc-app .bk-run")).toHaveClass(/bk-run-(ok|error)/, { timeout: 30000 });
  const socket = page.locator(`#zc-app .bk-block[data-id="${join}"] .bk-socket`).first();
  await expect(socket).toBeVisible();
  const port = page.locator(`#zc-app .bk-block[data-id="${ids[0]}"] .bk-port-out`).first();
  let sb = null;
  await expect.poll(async () => (sb = await socket.boundingBox()) !== null).toBe(true);
  await drag(page, port, { x: sb.x + sb.width / 2, y: sb.y + sb.height / 2 });
  const refs = await app(page, "return (e.g.nodes.find(n => n.id === a).args || []).filter(x => x.ref).map(x => x.ref);", join);
  expect(refs).toContain(ids[0]);
  expect(await page.locator("#zc-app .bk-wires path").count()).toBeGreaterThan(0);
});

test("flow: a Zeal block dropped anywhere on its lane snaps into its step, after the block it needs", async ({ page }) => {
  await openEmpty(page);
  await app(page, "e.loadTemplate('ZEAL_ADLB');");
  await expect(page.locator("#zc-app .bk-lane-name").first()).toBeVisible({ timeout: 60000 });
  await expect(page.locator("#zc-app .bk-run")).toHaveClass(/bk-run-(ok|error)/, { timeout: 90000 });
  // the toxicity grade removed from the ADLB lane, then dragged back from the palette onto the lane's left end
  const tox = await app(page, "return e.g.nodes.find(n => n.fn === 'adam.derive_atoxgr').id;");
  await app(page, "e.deleteNode(a);", tox);
  await expect.poll(() => app(page, "return e.g.nodes.some(n => n.fn === 'adam.derive_atoxgr');")).toBe(false);
  await app(page, "e.fit(false);");
  const lane = await app(page, "const L = e.computeLanes(); const l = L.lanes.find(x => x.dataset === 'ADLB'); const m = l.stack.members; return m[1];");
  const lb = await page.locator(`#zc-app .bk-block[data-id="${lane}"]`).boundingBox();
  await drag(page, await paletteItem(page, '[data-fn="adam.derive_atoxgr"]'), { x: lb.x + 20, y: lb.y + lb.height / 2 });
  const r = await app(page, `
    const n = e.g.nodes.find(x => x.fn === 'adam.derive_atoxgr');
    const s = e.stackOf[n.id].members;
    const fn = (id) => e.g.nodes.find(x => x.id === id).fn;
    const L = e.computeLanes();
    return { before: fn(s[s.indexOf(n.id) - 1]), after: fn(s[s.indexOf(n.id) + 1]), col: L.cols[L.col[n.id]].id };`);
  // its step (Events) comes after the flags and before Baseline and change
  expect(r.col).toBe("events");
  expect(r.before).toBe("adam.derive_bds_anl01fl");
  expect(r.after).toBe("adam.derive_base");
  await expect(page.locator("#zc-app .bk-run")).toHaveClass(/bk-run-ok/, { timeout: 90000 });
});

test("the keyboard way: Enter on a palette block adds it under the selected one", async ({ page }) => {
  await openEmpty(page);
  await drag(page, await paletteItem(page, '[data-dataset="ADSL"]'), await stageAt(page, 0.3, 0.3));
  const ds = await app(page, "return e.g.nodes[0].id;");
  await app(page, "e.select(a);", ds);
  const it = await paletteItem(page, '[data-fn="filter"]');
  await it.focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#zc-app .bk-block")).toHaveCount(2);
  expect(await app(page, "return e.g.nodes.find(n => n.fn === 'filter').input;")).toBe(ds);
  void APP;
});
