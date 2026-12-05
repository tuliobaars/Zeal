// SPDX-License-Identifier: MIT
// JS / browser side of Zeal's tests. `npm test` builds first (python3 -m zeal build).
//   engine, offline   the ARD engine and the offline code writer on Zeal's data (node only)
//   canvas            the block editor in a bare harness, driving `python3 -m zeal run`
//   board, host       the pipeline board, the free canvas and the TLG Catalog on Zeal's host (started below)
const { defineConfig } = require("@playwright/test");

const PORT = 8791;
const TEAM_PORT = 8792;
module.exports = defineConfig({
  testDir: "tests/js",
  testMatch: /.*\.spec\.js/,
  timeout: 60000,
  fullyParallel: false,
  workers: 1,
  reporter: [["list"], ["json", { outputFile: "build/playwright.json" }]],
  use: { browserName: "chromium", viewport: { width: 1600, height: 1000 }, baseURL: `http://127.0.0.1:${PORT}` },
  // every spec in Chromium's headless shell; the canvas by hand (dnd.spec.js) and the canvas's harness again in the
  // full Chromium build (channel "chromium": the browser Google Chrome is built from, in its new headless mode;
  // Google Chrome itself cannot be installed here: no package, no root)
  projects: [
    { name: "chromium", use: { browserName: "chromium" } },
    { name: "chrome", testMatch: /(dnd|canvas)\.spec\.js/, use: { browserName: "chromium", channel: "chromium" } },
  ],
  // two hosts: the app as one person uses it (no account: open), and a team's (accounts, logins, roles:
  // tests/js/team.spec.js); each with a fresh state directory (its accounts and tracker)
  webServer: [
    {
      command: `python3 -c "import shutil; shutil.rmtree('build/state', ignore_errors=True)" && python3 -m zeal serve --port ${PORT}`,
      env: { ZEAL_CACHE_DIR: "build/cache", ZEAL_UPLOAD_DIR: "build/uploads", ZEAL_STATE_DIR: "build/state" },
      url: `http://127.0.0.1:${PORT}/api/health`,
      reuseExistingServer: false,
      timeout: 60000,
    },
    {
      command: `python3 -c "import shutil; shutil.rmtree('build/state-team', ignore_errors=True)" && python3 -m zeal serve --port ${TEAM_PORT}`,
      env: { ZEAL_CACHE_DIR: "build/cache", ZEAL_UPLOAD_DIR: "build/uploads", ZEAL_STATE_DIR: "build/state-team", ZEAL_PBKDF2_ITER: "2000" },
      url: `http://127.0.0.1:${TEAM_PORT}/api/health`,
      reuseExistingServer: false,
      timeout: 60000,
    },
  ],
});
