// SPDX-License-Identifier: MIT
// The canvas's other tools, each as a person uses it: the "..." menu (paste R code, the SAS and ARD code,
// compare, export and import a canvas, help), the code deck (edit the code: the blocks follow; copy;
// download), the title, zoom, undo and redo, a block's menu (show as the result, bypass, duplicate), a
// block's "what is this?" tip, the "+" after a block, the result's exports. The browser tests covered
// the drag and drop and the runs; these were the canvas's least exercised parts (npm run coverage:js).
const { test, expect } = require("./fixtures");
const fs = require("fs");

const app = (page, f, arg) => page.evaluate(([src, a]) => new Function("e", "a", src)(window.zealCanvas.apps["zc-"], a), [f, arg]);
async function open(page, tid) {
  await page.goto("/canvas");
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"]);
  if (tid) {
    await app(page, "e.loadTemplate(a);", tid);
    await expect(page.locator("#zc-app .bk-run")).toHaveClass(/bk-run-ok/, { timeout: 60000 });
  }
}
async function more(page, label) {
  await page.locator('#zc-app .bk-top button[title*="More"], #zc-app .bk-top .bk-tbtn-more').first().click();
  await page.locator(".bk-menu button, .bk-menu [role=menuitem]", { hasText: label }).first().click();
}

test("paste R code: it becomes blocks, added to the canvas or replacing it", async ({ page }) => {
  await open(page, null);
  await app(page, "e.newCanvas();");
  await page.locator("#zc-app .bk-empty-state .bk-btn", { hasText: "Paste R code" }).click();
  const dlg = page.locator('#zc-app .bk-dialog[aria-label="Paste R code"]');
  await expect(dlg).toBeVisible();
  await dlg.locator("textarea").fill('adsl <- ADSL %>% filter(SAFFL == "Y")\nresult <- adsl %>% count(ARM)');
  await dlg.locator("button", { hasText: "Draw the blocks" }).click();
  await expect.poll(() => page.locator("#zc-app .bk-block").count()).toBeGreaterThanOrEqual(3);
  await expect(dlg).toHaveCount(0);  // the dialog closes once the blocks are drawn (r8: it stayed open)
  const before = await page.locator("#zc-app .bk-block").count();
  const fns = await app(page, "return e.g.nodes.map(n => n.fn || n.dataset);");
  expect(fns).toContain("ADSL");
  expect(fns).toContain("filter");
  expect(fns).toContain("count");
  // code that is not R: said in the dialog, the canvas unchanged
  await more(page, "Paste R code");
  await page.locator('#zc-app .bk-dialog[aria-label="Paste R code"] textarea').fill("adsl <- filter(");
  await page.locator('#zc-app .bk-dialog[aria-label="Paste R code"] button', { hasText: "Draw the blocks" }).click();
  await expect(page.locator('#zc-app .bk-dialog[aria-label="Paste R code"] .bk-code-error')).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator('#zc-app .bk-dialog[aria-label="Paste R code"]')).toHaveCount(0);
  await expect(page.locator("#zc-app .bk-block")).toHaveCount(before);
});

test("the code deck: edit the code and the blocks follow; copy, download; compare R v1 and R v2.0; SAS and the ARD", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await open(page, "DMT01");
  await app(page, "e.showPane('code');");
  const coach = page.locator("#zc-app .bk-deck-coach button", { hasText: "Got it" });
  if (await coach.count()) await coach.click();
  // edit the R code: a block's argument changed in the code, the canvas redrawn from it
  await page.locator("#zc-app .bk-deck-edit").first().click();
  const area = page.locator("#zc-app .bk-code-editor textarea");
  await expect(area).toBeVisible();
  const code = await area.inputValue();
  expect(code).toContain("basic_table");
  await area.fill(code.replace('SAFFL == "Y"', 'SAFFL == "Y" & SEX == "F"'));
  await page.locator("#zc-app .bk-code-editor button", { hasText: "Draw the blocks" }).click();
  await expect(page.locator("#zc-app .bk-code-editor")).toHaveCount(0, { timeout: 30000 });
  await expect(page.locator("#zc-app .bk-run")).toHaveClass(/bk-run-ok/, { timeout: 60000 });
  expect(JSON.stringify(await app(page, "return e.g.nodes.filter(n => n.fn === 'filter').map(n => n.args);"))).toContain("SEX");
  // copy and download the front card (the code pane again: drawing the blocks showed the result)
  await app(page, "e.showPane('code');");
  await page.locator('#zc-app .bk-deck-act[aria-label^="Copy the"]:visible').first().click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toContain("basic_table");
  const [dl] = await Promise.all([page.waitForEvent("download"), page.locator('#zc-app .bk-deck-act[aria-label^="Download the"]:visible').first().click()]);
  expect(dl.suggestedFilename()).toMatch(/\.R$/);
  // compare: two sides, then Escape
  await more(page, "Compare R v1 and R v2.0");
  await expect(page.locator("#zc-app .bk-compare-side")).toHaveCount(2, { timeout: 30000 });
  await page.keyboard.press("Escape");
  await expect(page.locator("#zc-app .bk-compare-side")).toHaveCount(0);
  // SAS, the ARD
  await more(page, "Show the SAS code");
  await expect(page.locator("#zc-app .bk-deck-bar.active")).toHaveAttribute("data-card", "sas");
  await more(page, "Show the ARD");
  await expect(page.locator("#zc-app .bk-deck-bar.active")).toHaveAttribute("data-card", "r2");  // the {cards} card
  // its views: the code, the ARD's rows, the table made from them
  for (const v of ["rows", "table", "code"]) {
    await app(page, "e.setArdView(a);", v);
    expect(await app(page, "return e.ardView;")).toBe(v);
  }
});

test("a canvas exported and imported; its title edited; help; zoom; undo and redo", async ({ page }) => {
  await open(page, "AET02");
  const [dl] = await Promise.all([page.waitForEvent("download"), more(page, "Export the canvas")]);
  expect(dl.suggestedFilename()).toMatch(/\.zeal\.json$/);
  const saved = JSON.parse(fs.readFileSync(await dl.path(), "utf8"));
  expect(saved.zeal).toBe(1);
  expect(saved.graph.nodes.length).toBeGreaterThan(10);
  await app(page, "e.newCanvas();");
  await expect(page.locator("#zc-app .bk-block")).toHaveCount(0);
  const [chooser] = await Promise.all([page.waitForEvent("filechooser"), more(page, "Import a canvas")]);
  await chooser.setFiles(await dl.path());
  await expect(page.locator("#zc-app .bk-block")).toHaveCount(saved.graph.nodes.length, { timeout: 30000 });
  // the title
  await page.locator("#zc-app .bk-title-text").click();
  await page.locator("#zc-app .bk-title-input").fill("My AE table");
  await page.keyboard.press("Enter");
  await expect(page.locator("#zc-app .bk-title-text")).toHaveText("My AE table");
  // help
  await more(page, "Help: mouse and keys");
  await expect(page.locator("#zc-app .bk-dialog, #zc-app .bk-help").first()).toBeVisible();
  await page.keyboard.press("Escape");
  // zoom in and out by the buttons
  const z0 = await app(page, "return e.view.k;");
  await page.locator('#zc-app .bk-zoom button[aria-label="Zoom in"]').click();
  expect(await app(page, "return e.view.k;")).toBeGreaterThan(z0);
  await page.locator('#zc-app .bk-zoom button[aria-label="Zoom out"]').click();
  await page.locator('#zc-app .bk-zoom button[aria-label="Zoom out"]').click();
  expect(await app(page, "return e.view.k;")).toBeLessThan(z0);
  // a block removed; undo; redo
  const n = await app(page, "return e.g.nodes.length;");
  await app(page, "e.deleteNode(e.g.nodes.find(x => x.fn === 'prune_table').id);");
  expect(await app(page, "return e.g.nodes.length;")).toBe(n - 1);
  await page.locator("#zc-app .bk-stage").click({ position: { x: 5, y: 5 } });
  await page.keyboard.press("Control+z");
  await expect.poll(() => app(page, "return e.g.nodes.length;")).toBe(n);
  await page.keyboard.press("Control+Shift+z");
  await expect.poll(() => app(page, "return e.g.nodes.length;")).toBe(n - 1);
});

test("a block's menu: show as the result, bypass, duplicate; its tip; the + after it", async ({ page }) => {
  await open(page, "AET02");
  const sort = await app(page, "return e.g.nodes.find(n => n.fn === 'prune_table').id;");
  const block = page.locator(`#zc-app .bk-block[data-id="${sort}"] .bk-block-head`);
  await block.click({ button: "right" });
  await page.locator(".bk-menu button", { hasText: "Show as the result" }).click();
  await expect.poll(() => app(page, "return e.status.result;"), { timeout: 30000 }).toBe(sort);
  await block.click({ button: "right" });
  await page.locator(".bk-menu button", { hasText: "Bypass" }).click();
  expect(await app(page, "return !!e.g.nodes.find(n => n.id === a).off;", sort)).toBe(true);
  await expect(page.locator(`#zc-app .bk-block[data-id="${sort}"]`)).toHaveClass(/bk-off/);
  await block.click({ button: "right" });
  await page.locator(".bk-menu button", { hasText: "Turn back on" }).click();
  const n = await app(page, "return e.g.nodes.length;");
  await block.click({ button: "right" });
  await page.locator(".bk-menu button", { hasText: "Duplicate" }).click();
  expect(await app(page, "return e.g.nodes.length;")).toBe(n + 1);
  // the tip: what the block does
  await page.locator(`#zc-app .bk-block[data-id="${sort}"] .bk-tip`).click();
  await expect(page.locator(".bk-pop")).toBeVisible();
  await expect(page.locator(".bk-pop strong")).not.toHaveText("");
  await page.locator(".bk-pop .bk-x").click();
  await expect(page.locator(".bk-pop")).toHaveCount(0);
  // the "+" after a block: the blocks that may come next
  await page.locator(`#zc-app .bk-block[data-id="${sort}"]`).click();
  const plus = page.locator(`#zc-app .bk-block[data-id="${sort}"] .bk-add-next`);
  if (await plus.count()) {
    await plus.click();
    await expect(page.locator(".bk-menu")).toBeVisible();
    await page.keyboard.press("Escape");
  }
});
