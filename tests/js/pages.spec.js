// SPDX-License-Identifier: MIT
// The app's pages as a person goes through them, where the other specs only open them: every graph of the
// Visualizations, Learn ARD's tabs (the code, the practice questions, the cardinal catalog's filters), the
// Tutorial's lesson card (show me, a hint, fold, the lessons' menu, skip, back, restart) and a lesson's
// first step done by hand; and the offline page's canvas changed (its stand-in: a block not run there, the
// code written again in the page). These were the least exercised scripts (npm run coverage:js).
const { test, expect } = require("./fixtures");
const path = require("path");
const fs = require("fs");
const { execFileSync } = require("child_process");
const { ZEAL } = require("./harness");

test("the Visualizations: each of the six graphs is drawn on the study's data", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/app#/visualizations");
  const pills = page.locator("#za-m-visualizations .tn-viz-pill");
  await expect(pills).toHaveCount(6, { timeout: 30000 });
  for (let i = 0; i < 6; i++) {
    await pills.nth(i).click();
    await expect(pills.nth(i)).toHaveAttribute("aria-selected", "true");
    const view = page.locator("#za-m-visualizations .tn-viz-view");
    await expect(view.locator("svg, table").first()).toBeVisible({ timeout: 30000 });
    await expect(view).not.toContainText("could not be drawn");
  }
  // the choice is kept for the next visit
  await page.reload();
  await expect(page.locator("#za-m-visualizations .tn-viz-pill").nth(5)).toHaveAttribute("aria-selected", "true", { timeout: 30000 });
  expect(errors).toEqual([]);
});

test("Learn ARD: the code of a table, practice questions with a score, the cardinal catalog filtered", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/app#/learn-ard");
  await page.evaluate(() => { for (const k of Object.keys(localStorage)) if (/learn-score/.test(k)) localStorage.removeItem(k); });
  const body = page.locator(".tn-learn-body");
  await expect(body).toContainText("statistics", { timeout: 30000 });
  // the rows: a context chip narrows them, again shows all
  const chip = body.locator(".tn-learn-chip").first();
  await chip.click();
  await expect(body.locator(".tn-learn-chip.active")).toHaveCount(1);
  await body.locator(".tn-learn-chip.active").click();
  await expect(body.locator(".tn-learn-chip.active")).toHaveCount(0);
  // the code: R v1 and R v2.0 side by side
  await page.locator('[data-learn-tab="code"]').click();
  await expect(body.locator(".tn-learn-code")).toHaveCount(2);
  // practice: a question, four choices; an answer scored, the next question
  await page.locator('[data-learn-tab="practice"]').click();
  await expect(body.locator(".tn-learn-q")).toBeVisible();
  const choices = body.locator(".tn-learn-choice");
  expect(await choices.count()).toBeGreaterThanOrEqual(2);
  await choices.first().click();
  await expect(body.locator(".tn-learn-score")).toContainText("of 1 right");
  await expect(body.locator(".tn-learn-choice.tn-right")).toHaveCount(1);
  await expect(page.locator(".tn-learn-anatomy-out")).not.toContainText("Click a row");
  await body.locator("button", { hasText: "Next question" }).click();
  await expect(body.locator(".tn-learn-choice[disabled]")).toHaveCount(0);
  await page.locator('[data-learn-tab="rows"]').click();
  await expect(body.locator("table tbody tr").first()).toBeVisible();
  // the cardinal catalog: a category, then a search within all
  const rows = page.locator(".tn-learn-cardinal tbody tr");
  const all = await rows.count();
  const cat = page.locator(".tn-learn-cats [data-learn-cat]").nth(1);
  await cat.click();
  await expect(cat).toHaveClass(/active/);
  const inCat = await page.locator(".tn-learn-cardinal tbody tr:not([hidden])").count();
  expect(inCat).toBeGreaterThan(0);
  expect(inCat).toBeLessThan(all);
  await page.locator('.tn-learn-cats [data-learn-cat=""]').click();
  await page.locator(".tn-learn-cardinal .tn-learn-search").fill("adverse");
  const found = await page.locator(".tn-learn-cardinal tbody tr:not([hidden])").count();
  expect(found).toBeGreaterThan(0);
  expect(found).toBeLessThan(all);
  expect(errors).toEqual([]);
});

test("the Tutorial's lesson card: show me, a hint, fold, the lessons, skip and back; a step done ticks", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/canvas");
  await page.evaluate(() => { for (const k of Object.keys(localStorage)) if (/^zeal:tutorial/.test(k)) localStorage.removeItem(k); });
  await page.reload();
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zt-"]);
  await page.locator(".bk-tutorial-btn").first().click();
  const card = page.locator('.bk-view[data-view="tutorial"] .bk-coach');
  await expect(card).toBeVisible();
  await expect(card.locator(".bk-coach-kicker")).toHaveText(/^Lesson 1 \//);
  await expect(card.locator(".bk-coach-step.bk-now")).toHaveCount(1);
  // show me: the palette's ADSL lights up
  await card.locator('[data-act="show"]').click();
  await expect(page.locator("#zt-app .bk-spot").first()).toBeVisible();
  const hint = card.locator('[data-act="hint"]');
  if (await hint.count()) { await hint.click(); await expect(card.locator(".bk-coach-hint")).toBeVisible(); }
  // the first step done by hand: ADSL on the canvas ticks it
  await page.evaluate(() => {
    const e = window.zealCanvas.apps["zt-"];
    e.remember();
    e.g.nodes.push({ id: "n900", type: "dataset", dataset: "ADSL", order: 900 });
    e.changed();
  });
  await expect(card.locator(".bk-coach-step.bk-done")).toHaveCount(1);
  // fold, unfold
  await card.locator('[data-act="collapse"]').first().click();
  await expect(card.locator(".bk-coach-pill")).toContainText("Lesson 1/");
  await card.locator(".bk-coach-pill").click();
  await expect(card.locator(".bk-coach-title")).toBeVisible();
  // the lessons' menu, by level; lesson 3 chosen from it
  await card.locator('[data-act="menu"]').click();
  const item = page.locator("#zt-app .bk-menu button, .bk-menu button").filter({ hasText: /^3\. / }).first();
  await item.click();
  await expect(card.locator(".bk-coach-kicker")).toHaveText(/^Lesson 3 \//, { timeout: 30000 });
  // skip, back, restart; a dot
  await card.locator('[data-act="next"]', { hasText: "Skip" }).click();
  await expect(card.locator(".bk-coach-kicker")).toHaveText(/^Lesson 4 \//, { timeout: 30000 });
  await card.locator('[data-act="prev"]').click();
  await expect(card.locator(".bk-coach-kicker")).toHaveText(/^Lesson 3 \//, { timeout: 30000 });
  await card.locator('[data-act="restart"]').click();
  await expect(card.locator(".bk-coach-step.bk-now")).toHaveCount(1, { timeout: 30000 });
  await card.locator('[data-act="lesson"]').first().click();
  await expect(card.locator(".bk-coach-kicker")).toHaveText(/^Lesson 1 \//, { timeout: 30000 });
  expect(errors).toEqual([]);
});

const OFF = path.join(ZEAL, "build", "zeal-offline-pages.html");
test.describe("offline", () => {
  test.beforeAll(() => {
    execFileSync("python3", ["-m", "zeal", "offline", OFF, "--templates", "ZEAL_STUDY,AET02,DMT01", "--no-learn"], { cwd: ZEAL, stdio: "ignore" });
  }, 240000);

  test("the offline page's canvas changed: a block marked not run here, the R and the Python written again in the page", async ({ page }) => {
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto("file://" + OFF);
    await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["canvas-main-"], null, { timeout: 30000 });
    const ed = (src, a) => page.evaluate(([s, x]) => new Function("e", "a", s)(window.zealCanvas.apps["canvas-main-"], x), [src, a]);
    // a TLG template: its filter changed; that block (and what follows) not run in the page, the code rewritten
    await ed("e.loadTemplate('DMT01');");
    await expect(page.locator("#canvas-main-app .bk-block.bk-state-ok").first()).toBeVisible({ timeout: 30000 });
    const fid = await ed("return e.g.nodes.find(n => n.fn === 'filter' || n.fn === 'dplyr::filter').id;");
    await ed("e.setFormal(a, '...', 'SAFFL == \"Y\" & SEX == \"F\"');", fid);
    await expect(page.locator("#canvas-main-app .bk-block.bk-state-offline").first()).toBeVisible({ timeout: 30000 });
    await ed("e.showPane('code');");
    await expect.poll(() => ed("return e.deck && e.deck.cards.r1 && e.deck.cards.r1.code;"), { timeout: 30000 }).toContain('SEX == "F"');
    // a block selected: its preview; a block switched off
    await ed("e.select(a);", fid);
    await ed("e.toggleOff(a);", fid);
    await expect.poll(() => ed("return e.deck.cards.r1.code;")).not.toContain('SEX == "F"');
    // Zeal's own graph (Python): changed, its Python written by the page
    await ed("e.loadTemplate('ZEAL_STUDY');");
    await expect(page.locator("#canvas-main-app .bk-block.bk-state-ok").first()).toBeVisible({ timeout: 30000 });
    const sf = await ed("return e.g.nodes.find(n => n.fn === 'adam.adsl_from_dm').id;");
    await ed("e.setFormal(a, 'screen_failures', 'TRUE');", sf);
    await expect(page.locator("#canvas-main-app .bk-block.bk-state-offline").first()).toBeVisible({ timeout: 30000 });
    await expect.poll(() => ed("return e.status && e.status.code;"), { timeout: 30000 }).toContain("screen_failures=True");
    // its Python card too: written by the page (not the template's as it was)
    await ed("e.showPane('code');");
    await expect.poll(() => ed("return e.deck.cards.python.code;"), { timeout: 30000 }).toContain("screen_failures=True");
    expect(await ed("return e.deck.cards.python.code;")).not.toContain("Of the template as it was");
    // code the page was not built with: said, not drawn
    await ed("e.input('code', JSON.stringify({ code: 'x <- 1', mode: 'replace' }), true);");
    await expect(page.locator("#canvas-main-app").getByText("needs Zeal's host", { exact: false }).first()).toBeVisible({ timeout: 30000 });
    expect(errors).toEqual([]);
  });
});
