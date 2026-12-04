// SPDX-License-Identifier: MIT
// Zeal's offline page (python -m zeal offline: R/html_app.R in Python): one
// HTML file, no server; Gen 4's canvas answered by its Shiny stand-in from
// what the Python runtime computed when the page was built.
const { test, expect } = require("@playwright/test");
const { execFileSync } = require("child_process");
const fs = require("fs");
const path = require("path");
const { ZEAL } = require("./harness");

const page_ = path.join(ZEAL, "build", "zeal-offline-test.html");

test.beforeAll(() => {
  fs.mkdirSync(path.dirname(page_), { recursive: true });
  execFileSync("python3", ["-m", "zeal", "offline", page_, "--templates", "ZEAL_STUDY,AET02,KMG01,AEL01,DMT01_ARD"], { cwd: ZEAL, stdio: "ignore" });
});

test("the offline page opens from a file and shows a TLG template's blocks, result and code", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("file://" + page_);
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["canvas-main-"], null, { timeout: 30000 });
  await page.evaluate(() => window.zealCanvas.apps["canvas-main-"].loadTemplate("AET02"));
  await expect(page.locator("#canvas-main-app .bk-block").first()).toBeVisible({ timeout: 30000 });
  const n = await page.locator("#canvas-main-app .bk-block").count();
  expect(n).toBeGreaterThan(10);
  await expect(page.locator("#canvas-main-app .bk-block.bk-state-ok")).toHaveCount(n);
  await expect(page.locator("#canvas-main-result table.zeal-rtable")).toBeVisible({ timeout: 30000 });
  // the code deck: R v1, R v2.0, SAS and Python (the Python the build ran)
  await page.locator('#canvas-main-app .bk-panel-tab[data-pane="code"]').click();
  const cards = await page.evaluate(() => Object.keys(window.zealCanvas.apps["canvas-main-"].deck.cards));
  expect(cards).toEqual(["r1", "r2", "sas", "python"]);
  const py = await page.evaluate(() => window.zealCanvas.apps["canvas-main-"].deck.cards.python.code);
  expect(py).toContain("z.build_table(");
  await page.screenshot({ path: path.join(ZEAL, "build", "screens", "offline-aet02.png") });
  expect(errors).toEqual([]);
});
