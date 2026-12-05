// SPDX-License-Identifier: MIT
// Breakpoints: the header on every page, from a small laptop to a wide
// screen. Its menus and buttons never overlap, never leave the window,
// and the page never scrolls sideways (the wide parts scroll inside
// themselves: the canvas, the tracker's grid). The header hides labels
// step by step (www/zeal_shell.css, the @media rules); this is what
// keeps those steps honest when a button is added (the Team menu, round 6).
// Logged in (the Team button with a name): tests/js/team.spec.js.
const { test, expect } = require("./fixtures");  // Playwright's, with the scripts' coverage when asked
const path = require("path");
const { ZEAL, sweepHeader: sweep } = require("./harness");

for (const p of ["/", "/canvas", "/catalog", "/app", "/app#/visualizations", "/tracker", "/dashboard", "/login"]) {
  test(`the header at every width: ${p}`, async ({ page }) => {
    await page.goto(p);
    await page.waitForSelector(".zl-header .zl-header-right");
    await page.waitForTimeout(800); // the session, the study's name, the Team menu
    expect(await sweep(page)).toEqual([]);
  });
}

test("the header at every width: the offline page", async ({ page }) => {
  await page.goto("file://" + path.join(ZEAL, "index.html") + "#/canvas");
  await page.waitForSelector(".zl-header .zl-header-right");
  await page.waitForTimeout(1500);
  expect(await sweep(page)).toEqual([]);
});

test("Appearance: a font (Helvetica Neue) and headings by weight, kept across pages", async ({ page }) => {
  await page.goto("/app#/learn-ard");
  await page.evaluate(() => localStorage.removeItem("zeal:appearance"));
  await page.reload();
  await page.waitForFunction(() => document.documentElement.classList.contains("za-ready"));
  const h1 = page.locator("h1:visible").first();
  const before = await h1.evaluate((e) => getComputedStyle(e).fontWeight);
  await page.locator('[data-act="appearance"]').click();
  await expect(page.locator('#zl-appear [data-set="font"]')).toHaveCount(3);
  await page.locator('#zl-appear [data-set="font"][data-value="helvetica"]').click();
  await expect(page.locator("html")).toHaveAttribute("data-zl-font", "helvetica");
  expect(await page.evaluate(() => getComputedStyle(document.body).fontFamily)).toMatch(/^"?Helvetica Neue/);
  // Auto: with Helvetica Neue, headings by weight (the title light)
  expect(Number(await h1.evaluate((e) => getComputedStyle(e).fontWeight))).toBe(300);
  await page.locator('#zl-appear [data-set="weights"][data-value="bold"]').click();
  expect(Number(await h1.evaluate((e) => getComputedStyle(e).fontWeight))).toBe(Number(before));
  await page.locator('#zl-appear [data-set="weights"][data-value="graded"]').click();
  // kept: another page, before it paints
  await page.goto("/canvas");
  await expect(page.locator("html")).toHaveAttribute("data-zl-font", "helvetica");
  await expect(page.locator("html")).toHaveAttribute("data-zl-weights", "graded");
  await page.locator('[data-act="appearance"]').click();
  await page.locator('#zl-appear [data-set="reset"]').click();
  await expect(page.locator("html")).not.toHaveAttribute("data-zl-font", /./);
  expect(await page.evaluate(() => getComputedStyle(document.body).fontFamily)).toMatch(/^"?Lexend/);
});

test("tables in subtle alternate rows; buttons coloured by kind (actions, data and files, templates)", async ({ page }) => {
  await page.goto("/canvas");
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"]);
  test.setTimeout(150000);
  await page.evaluate(() => window.zealCanvas.apps["zc-"].loadTemplate("DMT01"));
  await expect(page.locator("#zc-app .bk-run")).toHaveClass(/bk-run-ok/, { timeout: 120000 });
  await expect(page.locator("#zc-result table.zeal-rtable tbody tr").nth(3)).toBeVisible({ timeout: 30000 });
  const bg = (sel) => page.locator(sel).first().evaluate((e) => getComputedStyle(e).backgroundColor);
  const odd = await bg("#zc-result table.zeal-rtable tbody tr:nth-child(odd) > td");
  const even = await bg("#zc-result table.zeal-rtable tbody tr:nth-child(even) > td");
  expect(even).not.toBe(odd);
  // the kinds: an export (data and files: violet), an action (teal), the gallery (templates: mint), the main action (mint, filled)
  const exp = await bg("#zc-app [data-export]:not(.bk-btn-primary)");
  const gal = await bg("#zc-app .bk-btn-gallery");
  const main = await bg("#zc-app .bk-top .bk-btn-primary");
  // an action: the inspector's (Bypass, Show as result, Duplicate) for the table's block
  await page.evaluate(() => { const a = window.zealCanvas.apps["zc-"]; a.select(a.g.nodes.find((n) => n.fn === "build_table").id); a.showPane("block"); });
  const act = await bg("#zc-app .bk-inspector .bk-btn:not(.bk-btn-primary):not([data-export])");
  expect(new Set([exp, act, gal, main]).size, JSON.stringify({ exp, act, gal, main })).toBe(4);
  for (const c of [exp, act, gal]) expect(c).not.toBe("rgb(255, 255, 255)");  // not white
});

test("the code pane: every card's name and its libraries read in full", async ({ page }) => {
  await page.goto("/canvas");
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"]);
  await page.evaluate(() => { const a = window.zealCanvas.apps["zc-"]; a.loadTemplate("AET02"); a.showPane("code"); });
  const subs = page.locator("#zc-app .bk-deck-bar-sub");
  await expect(subs).toHaveCount(4);
  for (const w of [1600, 1366, 1180]) {
    await page.setViewportSize({ width: w, height: 900 });
    await page.waitForTimeout(200);
    const cut = await subs.evaluateAll((els) => els.filter((e) => e.scrollHeight > e.clientHeight + 1 || e.scrollWidth > e.clientWidth + 1).map((e) => e.textContent));
    expect(cut, `${w}px`).toEqual([]);
  }
  // the first time: the coach says there are four versions, names them all (Python was missing)
  await expect(page.locator("#zc-app .bk-deck-coach strong")).toHaveText("Four versions of this code");
  await expect(page.locator("#zc-app .bk-deck-coach p")).toContainText("and Python (pandas + zeal.tlg)");
});
