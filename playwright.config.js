// SPDX-License-Identifier: MIT
// JS / browser side of Zeal's tests. `npm test` builds first (python3 -m zeal build).
//   engine, offline   the ARD engine and the offline code writer on Zeal's data (node only)
//   canvas            the block editor in a bare harness, driving `python3 -m zeal run`
//   board, host       the pipeline board, the free canvas and the TLG Catalog on Zeal's host (started below)
const { defineConfig } = require("@playwright/test");

const PORT = 8791;
module.exports = defineConfig({
  testDir: "tests/js",
  testMatch: /.*\.spec\.js/,
  timeout: 60000,
  fullyParallel: false,
  workers: 1,
  reporter: [["list"], ["json", { outputFile: "build/playwright.json" }]],
  use: { browserName: "chromium", viewport: { width: 1600, height: 1000 }, baseURL: `http://127.0.0.1:${PORT}` },
  webServer: {
    command: `python3 -m zeal serve --port ${PORT}`,
    env: { ZEAL_CACHE_DIR: "build/cache", ZEAL_UPLOAD_DIR: "build/uploads" },
    url: `http://127.0.0.1:${PORT}/api/health`,
    reuseExistingServer: false,
    timeout: 60000,
  },
});
