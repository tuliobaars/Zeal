// SPDX-License-Identifier: MIT
// Playwright's test, with one addition: ZEAL_JS_COVERAGE=1 records which parts of Zeal's scripts (www/*.js)
// each test's page ran (Chromium's V8 coverage), into build/js-coverage/. tools/js_coverage.js sums it up
// per file (npm run coverage:js). Without the variable, nothing changes.
const base = require("@playwright/test");
const fs = require("fs");
const path = require("path");

const OUT = path.resolve(__dirname, "..", "..", "build", "js-coverage");
const ON = process.env.ZEAL_JS_COVERAGE === "1";

const test = base.test.extend({
  page: async ({ page }, use, testInfo) => {
    if (ON) await page.coverage.startJSCoverage({ resetOnNavigation: false, reportAnonymousScripts: true });
    await use(page);
    if (!ON) return;
    const entries = await page.coverage.stopJSCoverage();
    fs.mkdirSync(OUT, { recursive: true });
    const keep = entries.filter((e) => e.source && e.source.length > 200);  // scripts, not the tests' one-liners
    const name = testInfo.titlePath.join(" ").replace(/[^\w]+/g, "_").slice(0, 120) + "_" + testInfo.project.name + "_" + testInfo.repeatEachIndex;
    fs.writeFileSync(path.join(OUT, name + ".json"), JSON.stringify(keep.map((e) => ({ url: e.url, source: e.source, functions: e.functions }))));
  },
});

module.exports = { test, expect: base.expect };
