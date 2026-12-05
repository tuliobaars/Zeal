// SPDX-License-Identifier: MIT
// A page with Gen 4's canvas (unchanged) and Zeal's registry: a stand-in
// for Shiny records what the canvas sends and lets the test answer as the
// Zeal runtime does (the graph, the status of every block).
const fs = require("fs");
const path = require("path");

const ZEAL = path.resolve(__dirname, "..", "..");
const WWW = path.join(ZEAL, "www");
const zlib = require("zlib");
const read = (p) => fs.readFileSync(p, "utf8");
const build = (f) => JSON.parse(read(path.join(ZEAL, "build", f)));

// The canvas's HTML skeleton: a port of R's ui_canvas_app() (R/canvas.R),
// which the app renders on the server; zeal_editor.js fills it in.
function skeleton(ns, cfg) {
  const pane = (name, inner) => `<div class="bk-pane" data-pane="${name}"${name !== "result" ? " hidden" : ""}>${inner}</div>`;
  const out = (id, cls = "") => `<div id="${ns}${id}" class="shiny-html-output bk-output${cls}"></div>`;
  return `<div class="bk-app" id="${ns}app" data-ns="${ns}">
<script type="application/json" class="bk-config">${JSON.stringify(cfg).replace(/</g, "\\u003c")}</script>
<div class="bk-top"></div>
<div class="bk-body">
<aside class="bk-palette" aria-label="Blocks and templates"></aside>
<div class="bk-stage" tabindex="0" aria-label="Canvas"><div class="bk-boot">Loading the canvas…</div></div>
<section class="bk-panel" aria-label="Result and block settings"><div class="bk-panel-head"></div>
${pane("result", out("result"))}
${pane("block", `<div class="bk-inspector"></div>${out("preview", " bk-preview")}`)}
${pane("code", `<div class="bk-ard">${out("ard")}</div>`)}
</section></div></div>`;
}

function html(registry, opts = {}) {
  const dark = !!opts.dark;
  const cfg = { registry, templates: [], topics: [], featured: [], tutorial: false, height: 0.9 };
  if (opts.code) cfg.code = opts.code;
  return `<!doctype html><html lang="en" data-bs-theme="${dark ? "dark" : "light"}"><head><meta charset="utf-8">
<style>${read(path.join(WWW, "zeal_tokens.css"))}</style>
<style>${read(path.join(WWW, "zeal_base.css"))}</style>
<style>${read(path.join(WWW, "zeal_highlight.css"))}</style>
<style>${read(path.join(WWW, "zeal_editor.css"))}</style>
<style>${read(path.join(WWW, "zeal_canvas.css"))}</style>
<style>body{margin:0;padding:12px;background:var(--tn-bg,#edf1f3)} .bk-app{height:860px}</style>
<script>
  window.__sent = [];
  window.__handlers = {};
  window.Shiny = {
    setInputValue: function (name, value) { window.__sent.push({ name: name, value: value }); },
    addCustomMessageHandler: function (type, fn) { window.__handlers[type] = fn; },
    shinyapp: { isConnected: function () { return true; } }
  };
  try { localStorage.clear(); localStorage.setItem("zeal:tutorial:seen", "1"); } catch (e) {}
</script></head><body>
<div class="bk-page" id="pg"><div class="bk-view" data-view="main">
${skeleton("z-", cfg)}
</div></div>
<script>${read(path.join(WWW, "zeal_highlight.js"))}</script>
<script>${read(path.join(WWW, "zeal_editor.js"))}</script>
</body></html>`;
}

async function openCanvas(page, opts = {}) {
  const registry = opts.registry || build("registry.json");
  await page.setContent(html(registry, opts), { waitUntil: "load" });
  await page.waitForFunction(() => window.zealCanvas && Object.keys(window.zealCanvas.apps).length > 0);
}

async function send(page, type, msg) {
  await page.evaluate(([t, m]) => window.__handlers[t](Object.assign({ ns: "z-" }, m)), [type, msg]);
}

// Gen 4's UMD files end with `})(typeof window !== "undefined" ? window : this)`:
// under an ES module loader (Playwright's, a bundler) `this` is undefined and
// they throw. Load them as CommonJS with a `this` (report.md: use globalThis).
function load(rel) {
  const file = path.join(WWW, rel);
  const m = { exports: {} };
  // compiled with its file's name: Node's coverage (NODE_V8_COVERAGE) names the script by it
  require("vm").compileFunction(read(file), ["module", "exports", "require"], { filename: file }).call({}, m, m.exports, require);
  return m.exports;
}

// the data of the offline page the R app built (tests/golden/r_page.json.gz)
function rPage() {
  return JSON.parse(zlib.gunzipSync(fs.readFileSync(path.join(ZEAL, "tests", "golden", "r_page.json.gz"))).toString("utf8"));
}

const WIDTHS = [1024, 1100, 1180, 1240, 1280, 1366, 1440, 1500, 1540, 1600, 1660, 1720, 1800, 1920];

// the header at each width: its items never overlap nor leave the window; the page never scrolls sideways
async function sweepHeader(page) {
  const bad = [];
  for (const w of WIDTHS) {
    await page.setViewportSize({ width: w, height: 900 });
    await page.waitForTimeout(50);
    const o = await page.evaluate(() => {
      const hd = document.querySelector(".zl-header");
      const nav = document.querySelector(".zl-nav");
      const right = document.querySelector(".zl-header-right");
      const vis = (e) => e.offsetParent !== null && getComputedStyle(e).visibility !== "hidden";
      const navRight = Math.max(0, ...[...nav.children].filter(vis).map((e) => e.getBoundingClientRect().right));
      const kids = [...right.children].filter(vis).map((e) => e.getBoundingClientRect());
      const rightLeft = Math.min(...kids.map((r) => r.left));
      const rightEnd = Math.max(...kids.map((r) => r.right));
      // the header's own items: none over another
      let overlap = 0;
      for (let i = 1; i < kids.length; i++) if (kids[i].left < kids[i - 1].right - 1) overlap++;
      return {
        gap: Math.round(rightLeft - navRight), overlap, out: Math.round(rightEnd - innerWidth),
        hOverflow: hd.scrollWidth - hd.clientWidth, pageScroll: document.scrollingElement.scrollWidth - innerWidth,
      };
    });
    if (o.gap < 2 || o.overlap || o.out > 0 || o.hOverflow > 0 || o.pageScroll > 1) bad.push(`${w}px: ${JSON.stringify(o)}`);
  }
  return bad;
}

module.exports = { sweepHeader, WIDTHS, load, ZEAL, WWW, build, html, skeleton, openCanvas, send, read, rPage };
