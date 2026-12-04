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

// ---- round 7: the look: typefaces and weights, alternate rows, buttons by what they do, the code tabs' names ----

test("Appearance: a typeface and headings by weight, kept; Reset goes back to Lexend", async ({ page }) => {
  await page.goto("/app#/learn-ard");
  await page.waitForFunction(() => document.documentElement.classList.contains("za-ready"));
  await page.evaluate(() => localStorage.removeItem("zeal:appearance"));
  const face = () => page.evaluate(() => getComputedStyle(document.body).fontFamily);
  expect(await face()).toContain("Lexend");
  await page.locator('[data-act="appearance"]').click();
  await page.locator('[data-set="font"][data-value="helvetica"]').click();
  await page.locator('[data-set="weights"][data-value="contrast"]').click();
  expect(await face()).toContain("Helvetica Neue");
  await page.goto("/dashboard");
  await page.waitForSelector(".zd-head h1");
  expect(await page.evaluate(() => getComputedStyle(document.querySelector(".zd-head h1")).fontWeight)).toBe("200");
  expect(await page.evaluate(() => getComputedStyle(document.querySelector(".zd-card h3")).fontWeight)).toBe("500");
  expect(await face()).toContain("Helvetica Neue");  // kept: applied before the page paints
  await page.locator('[data-act="appearance"]').click();
  await page.locator('.zl-appear [data-set="reset"]').click();
  expect(await face()).toContain("Lexend");
  expect(await page.evaluate(() => getComputedStyle(document.querySelector(".zd-head h1")).fontWeight)).not.toBe("200");
});

test("tables: a tinted header and alternate rows; buttons coloured by what they do; the code tabs' names whole", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/canvas");
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"]);
  await page.evaluate(() => window.zealCanvas.apps["zc-"].loadTemplate("AET02"));
  await expect(page.locator("#zc-result table.zeal-rtable")).toBeVisible({ timeout: 60000 });
  const bg = (sel) => page.evaluate((s) => getComputedStyle(document.querySelector(s)).backgroundColor, sel);
  const odd = await bg("#zc-result table.zeal-rtable tbody tr:nth-child(1) td");
  const even = await bg("#zc-result table.zeal-rtable tbody tr:nth-child(2) td");
  expect(even).not.toBe(odd);
  expect(await bg("#zc-result table.zeal-rtable thead th")).not.toBe("rgba(0, 0, 0, 0)");
  // buttons: not white; templates teal, exports violet, the code as a file teal, "Export all" the primary
  const white = "rgb(255, 255, 255)";
  expect(await bg("#zc-app .bk-btn-gallery")).not.toBe(white);
  expect(await bg('#zc-result .bk-result-tools [data-export="txt"]')).not.toBe(await bg('#zc-result .bk-result-tools [data-export="py"]'));
  expect(await bg("#zl-data-btn")).not.toBe(white);
  // the Code tab: each language's name, then what it is written with, whole (on up to three more lines)
  await page.evaluate(() => window.zealCanvas.apps["zc-"].showPane("code"));
  const subs = page.locator("#zc-app .bk-deck-bar-sub");
  await expect(subs).toHaveCount(4);
  const cut = await subs.evaluateAll((els) => els.filter((e) => e.scrollHeight > e.clientHeight + 1 || e.scrollWidth > e.clientWidth + 1).map((e) => e.textContent));
  expect(cut).toEqual([]);
});

test("demo.html: every feature with its picture, the contents' links, Zeal's look", async ({ page }) => {
  const fs = require("fs");
  const file = path.join(ZEAL, "demo.html");
  test.skip(!fs.existsSync(file), "demo.html not built (python -m zeal demo-page)");
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("file://" + file);
  const n = await page.locator("main section").count();
  expect(n).toBeGreaterThanOrEqual(15);
  expect(await page.locator("nav.toc a").count()).toBe(n);
  const broken = await page.evaluate(() => Promise.all([...document.images].map((i) => i.decode().then(() => i.naturalWidth > 0, () => false))).then((x) => x.filter((ok) => !ok).length));
  expect(broken).toBe(0);
  await page.locator('nav.toc a[href="#sync"]').click();
  await expect(page.locator("#sync h2")).toBeInViewport();
  expect(await page.evaluate(() => getComputedStyle(document.body).fontFamily)).toContain("Lexend");
  for (const w of [1440, 1024, 760]) {
    await page.setViewportSize({ width: w, height: 900 });
    expect(await page.evaluate(() => document.scrollingElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
  }
  expect(errors).toEqual([]);
});
