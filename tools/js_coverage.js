// SPDX-License-Identifier: MIT
// The coverage of Zeal's scripts by the browser tests: npm run coverage:js
// (ZEAL_JS_COVERAGE=1 playwright test, then this). Reads build/js-coverage/*.json (Chromium's V8 block
// coverage, one file per test: tests/js/fixtures.js), matches every script to its www/*.js file by its text
// (the host serves them by URL, the offline page and the harness put them inline), and counts, per file,
// the share of its code that ran (bytes of code, blanks and comments left out) and of its functions.
// Writes build/js-coverage.json and prints a table; --min N fails below N % overall.
const fs = require("fs");
const path = require("path");

const ZEAL = path.resolve(__dirname, "..");
const WWW = path.join(ZEAL, "www");
const IN = path.join(ZEAL, "build", "js-coverage");
const min = Number((process.argv.find((a) => a.startsWith("--min=")) || "=0").split("=")[1]);

const files = fs.readdirSync(WWW).filter((f) => f.endsWith(".js"));
const byText = new Map(files.map((f) => [fs.readFileSync(path.join(WWW, f), "utf8"), f]));
const norm = (s) => s.replace(/\r\n/g, "\n");

// the bytes of code of a script: not blanks, not comments (a simple scanner: strings and regexes are code)
function codeMask(src) {
  const m = new Uint8Array(src.length);
  let i = 0;
  while (i < src.length) {
    const c = src[i], d = src[i + 1];
    if (c === "/" && d === "/") { while (i < src.length && src[i] !== "\n") i++; continue; }
    if (c === "/" && d === "*") { const e = src.indexOf("*/", i + 2); i = e < 0 ? src.length : e + 2; continue; }
    if (c === '"' || c === "'" || c === "`") {
      const q = c; m[i++] = 1;
      while (i < src.length && src[i] !== q) { if (src[i] === "\\") m[i++] = 1; m[i++] = 1; }
      m[i++] = 1; continue;
    }
    if (!/\s/.test(c)) m[i] = 1;
    i++;
  }
  return m;
}

// the tests that run Zeal's scripts in Node (engine.spec.js, offline.spec.js): NODE_V8_COVERAGE's files, whose
// scripts are named by their path (their text read from the file)
const NODE = path.join(ZEAL, "build", "node-coverage");
function nodeEntries() {
  const out = [];
  for (const f of fs.existsSync(NODE) ? fs.readdirSync(NODE) : []) {
    for (const r of JSON.parse(fs.readFileSync(path.join(NODE, f), "utf8")).result || []) {
      const m = /\/www\/([\w.]+\.js)$/.exec(r.url || "");
      if (m && files.includes(m[1])) out.push({ url: r.url, source: fs.readFileSync(path.join(WWW, m[1]), "utf8"), functions: r.functions });
    }
  }
  return out;
}

const acc = {};  // file -> { ran: Uint8Array, fns: Map(start -> ran) }
const batches = (fs.existsSync(IN) ? fs.readdirSync(IN) : []).map((f) => JSON.parse(fs.readFileSync(path.join(IN, f), "utf8")));
batches.push(nodeEntries());
for (const batch of batches) {
  for (const e of batch) {
    const file = byText.get(e.source) || byText.get(norm(e.source));
    if (!file) continue;
    const a = acc[file] || (acc[file] = { ran: new Uint8Array(e.source.length), fns: new Map(), len: e.source.length, src: e.source });
    // V8 block coverage: ranges nested in their function; applied outer to inner, the inner one wins
    const counts = new Int32Array(e.source.length).fill(-1);
    const ranges = [];
    for (const fn of e.functions) {
      fn.ranges.forEach((r) => ranges.push(r));
      const r0 = fn.ranges[0];
      if (r0 && r0.startOffset > 0) {  // a function of the script (not the script itself)
        const k = r0.startOffset;
        a.fns.set(k, (a.fns.get(k) || false) || r0.count > 0);
      }
    }
    ranges.sort((x, y) => x.startOffset - y.startOffset || y.endOffset - x.endOffset);
    for (const r of ranges) counts.fill(r.count, r.startOffset, Math.min(r.endOffset, counts.length));
    for (let i = 0; i < counts.length; i++) if (counts[i] > 0) a.ran[i] = 1;
  }
}

const rows = [];
let tc = 0, tr = 0, tf = 0, tfr = 0;
for (const f of files.sort()) {
  const a = acc[f];
  const src = a ? a.src : fs.readFileSync(path.join(WWW, f), "utf8");
  const mask = codeMask(src);
  let code = 0, ran = 0;
  for (let i = 0; i < mask.length; i++) if (mask[i]) { code++; if (a && a.ran[i]) ran++; }
  const fnsTotal = a ? a.fns.size : 0, fnsRan = a ? [...a.fns.values()].filter(Boolean).length : 0;
  rows.push({ file: f, code, ran, pct: code ? Math.round(1000 * ran / code) / 10 : 0, functions: fnsTotal, functions_ran: fnsRan, seen: !!a });
  tc += code; tr += ran; tf += fnsTotal; tfr += fnsRan;
}
const total = { code: tc, ran: tr, pct: Math.round(1000 * tr / Math.max(1, tc)) / 10, functions: tf, functions_ran: tfr };
fs.writeFileSync(path.join(ZEAL, "build", "js-coverage.json"), JSON.stringify({ total, files: rows }, null, 1));
console.log("file                      code bytes   ran   functions ran");
for (const r of rows) console.log(`${r.file.padEnd(24)} ${String(r.code).padStart(9)} ${String(r.pct).padStart(6)}%   ${String(r.functions_ran).padStart(4)} / ${r.functions}${r.seen ? "" : "  (not loaded by any test)"}`);
console.log(`${"total".padEnd(24)} ${String(total.code).padStart(9)} ${String(total.pct).padStart(6)}%   ${String(tfr).padStart(4)} / ${tf}`);
if (min && total.pct < min) { console.error(`JS coverage ${total.pct}% < ${min}%`); process.exit(1); }
