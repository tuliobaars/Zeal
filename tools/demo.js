// SPDX-License-Identifier: MIT
// npm run demo: demo.html at the project's root, a tour of every feature with its pictures.
//   1. a demo team in build/demo-state (python -m zeal demo: six accounts, 20 tracker rows)
//   2. an offline page carrying that tracker (build/demo-offline.html)
//   3. a host on that state (port 8799), the pictures taken (tools/demo_shots.js -> docs/demo/)
//   4. the page (python -m zeal demo-page)
const { execFileSync, spawn } = require("child_process");
const fs = require("fs");
const path = require("path");
const http = require("http");

const ZEAL = path.resolve(__dirname, "..");
const STATE = path.join(ZEAL, "build", "demo-state");
const PORT = 8799;
const env = Object.assign({}, process.env, { ZEAL_STATE_DIR: STATE, ZEAL_CACHE_DIR: path.join(ZEAL, "build", "cache") });
const py = (args, extra) => execFileSync("python3", ["-m", "zeal"].concat(args), { cwd: ZEAL, env: Object.assign({}, env, extra || {}), stdio: "inherit" });

function up(url, tries) {
  return new Promise((resolve, reject) => {
    const once = (n) => http.get(url, (r) => { r.resume(); resolve(); }).on("error", () => (n > 0 ? setTimeout(() => once(n - 1), 1000) : reject(new Error("the host did not start"))));
    once(tries);
  });
}

(async () => {
  fs.rmSync(STATE, { recursive: true, force: true });
  py(["demo"]);
  const offline = path.join(ZEAL, "build", "demo-offline.html");
  py(["offline", offline, "--templates", "ZEAL_SDTM_AET02,ZEAL_ADLB,AET02,DMT01", "--studies", "none", "--no-learn", "--tracker", path.join(STATE, "zeal.db")]);
  const host = spawn("python3", ["-m", "zeal", "serve", "--port", String(PORT)], { cwd: ZEAL, env, stdio: "ignore" });
  try {
    await up(`http://127.0.0.1:${PORT}/api/health`, 90);
    execFileSync("node", [path.join(__dirname, "demo_shots.js"), `http://127.0.0.1:${PORT}`, offline, path.join(ZEAL, "docs", "demo")], { cwd: ZEAL, stdio: "inherit" });
  } finally {
    host.kill();
  }
  py(["demo-page"]);
})().catch((e) => { console.error(e); process.exit(1); });
