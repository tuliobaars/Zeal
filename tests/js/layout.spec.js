// SPDX-License-Identifier: MIT
// Breakpoints: the header on every page, from a small laptop to a wide
// screen. Its menus and buttons never overlap, never leave the window,
// and the page never scrolls sideways (the wide parts scroll inside
// themselves: the canvas, the tracker's grid). The header hides labels
// step by step (www/zeal_shell.css, the @media rules); this is what
// keeps those steps honest when a button is added (the Team menu, round 6).
// Logged in (the Team button with a name): tests/js/team.spec.js.
const { test, expect } = require("@playwright/test");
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
