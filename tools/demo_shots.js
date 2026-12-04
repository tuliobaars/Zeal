// SPDX-License-Identifier: MIT
// The screenshots of demo.html (docs/demo/*.png), from a demo host:
//
//   python -m zeal demo --reset --serve --port 8777 &     # six accounts, twenty tasks
//   node tools/demo_shots.js http://127.0.0.1:8777
//   python -m zeal demo-page                              # demo.html, the screenshots in it
//
// Each shot is named after a feature of zeal/demo.py FEATURES.
const path = require("path");
const fs = require("fs");
const { chromium } = require("@playwright/test");

const BASE = process.argv[2] || "http://127.0.0.1:8777";
const OUT = path.join(__dirname, "..", "docs", "demo");
const PW = "zeal demo 2026";
fs.mkdirSync(OUT, { recursive: true });

async function as(browser, who, opts) {
  const ctx = await browser.newContext(Object.assign({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 }, opts || {}));
  if (who) {
    const r = await ctx.request.post(BASE + "/api/login", { headers: { "X-Zeal": "1" }, data: { username: who, password: PW } });
    if (r.status() !== 200) throw new Error(`login ${who}: ${r.status()} ${await r.text()}`);
  }
  const page = await ctx.newPage();
  page.on("pageerror", (e) => console.error(who, "page error:", e.message));
  return { ctx, page };
}
async function canvas(page, tid) {
  await page.goto(BASE + "/canvas?template=" + tid);
  await page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"]);
  // this template's run over (not the canvas's previous one)
  await page.waitForFunction((t) => { const a = window.zealCanvas.apps["zc-"]; const r = document.querySelector("#zc-app .bk-run");
    return a.g.template === t && r && /bk-run-(ok|error)/.test(r.className) && !a.running; }, tid, { timeout: 180000 });
  await page.evaluate(() => document.querySelectorAll(".bk-toast").forEach((x) => x.remove()));
  await page.waitForTimeout(900);
}
const shot = (page, name) => page.screenshot({ path: path.join(OUT, name) });

(async () => {
  const browser = await chromium.launch();
  const lee = await as(browser, "lee");
  const p = lee.page;
  await p.goto(BASE + "/tracker");
  await p.evaluate(() => { localStorage.removeItem("zeal:appearance"); localStorage.setItem("zeal:theme", "light"); });

  await canvas(p, "ZEAL_SDTM_AET02");
  await shot(p, "canvas-flow.png");
  await canvas(p, "ZEAL_STUDY_LAB");
  await shot(p, "canvas-lanes.png");
  await p.locator("#zc-app .bk-btn-gallery").click();
  await p.waitForTimeout(500);
  await shot(p, "gallery.png");
  await p.keyboard.press("Escape");
  await canvas(p, "ZEAL_ADLB");
  await p.evaluate(() => { const a = window.zealCanvas.apps["zc-"]; const n = a.g.nodes.find((x) => x.fn === "adam.derive_lb_baseline"); a.select(n.id); a.showPane("block"); });
  await p.waitForTimeout(800);
  await shot(p, "adlb.png");
  await canvas(p, "AET02");
  await p.evaluate(() => window.zealCanvas.apps["zc-"].showPane("code"));
  await p.waitForTimeout(600);
  await shot(p, "code.png");
  await p.goto(BASE + "/catalog");
  await p.waitForTimeout(800);
  await shot(p, "catalog.png");
  await p.goto(BASE + "/app#/learn-ard");
  await p.waitForSelector(".tn-learn-body table", { timeout: 60000 }).catch(() => {});
  await p.waitForTimeout(800);
  await shot(p, "learn.png");

  const anon = await as(browser, null);
  await anon.page.goto(BASE + "/login");
  await anon.page.waitForSelector("#zt-login");
  await shot(anon.page, "login.png");

  await p.goto(BASE + "/tracker");
  await p.waitForSelector(".zt-grid");
  await p.waitForTimeout(500);
  await shot(p, "tracker.png");

  // together: ada edits a cell, lee sees it
  const ada = await as(browser, "ada");
  await ada.page.goto(BASE + "/tracker");
  await ada.page.waitForSelector(".zt-grid");
  const [i, j] = await ada.page.evaluate(() => { const S = window.zealTracker.state; return [S.view.findIndex((r) => /ADLB/.test(r.data.title || "")), S.cols.findIndex((c) => c.key === "status")]; });
  await ada.page.locator(`#zt-tracker td[data-r="${i}"][data-c="${j}"]`).click();
  await ada.page.keyboard.press("Enter");
  await ada.page.evaluate(() => window.zealTracker.beat());
  await p.evaluate(() => window.zealTracker.beat());
  await p.waitForSelector(".zt-here .zt-peer-av", { timeout: 15000 });
  // and a card: two edits of one cell
  const row = await p.evaluate(() => window.zealTracker.state.rows.find((r) => /Kaplan/.test(r.data.title || "")));
  await p.evaluate(() => clearInterval(window.zealTracker.state.poll));
  await ada.page.evaluate((id) => window.Zeal.post("/api/tracker/cells", { cells: [{ row: id, col: "notes", value: "Censoring confirmed: as SAP 9.4" }] }), row.id);
  const nj = await p.evaluate(() => window.zealTracker.state.cols.findIndex((c) => c.key === "notes"));
  const ri = await p.evaluate((id) => window.zealTracker.state.view.findIndex((r) => r.id === id), row.id);
  await p.locator(`#zt-tracker td[data-r="${ri}"][data-c="${nj}"]`).click();
  await p.keyboard.type("Censoring: ask the statistician");
  await p.keyboard.press("Enter");
  await p.waitForSelector(".zt-conflicts .zs-card");
  await p.waitForTimeout(400);
  await shot(p, "together.png");
  await p.locator(".zt-conflicts [data-x]").click();
  await ada.page.keyboard.press("Escape");

  // sync: an offline copy's changes, a card each
  const snap = await (await lee.ctx.request.get(BASE + "/api/tracker/snapshot")).json();
  const byTitle = (re) => snap.rows.find((r) => re.test(r.data.title || ""));
  const a1 = byTitle(/AET01/), a2 = byTitle(/LBT01/), a3 = byTitle(/ADLB/);
  await ada.page.evaluate((id) => window.Zeal.post("/api/tracker/cells", { cells: [{ row: id, col: "status", value: "In QC" }] }), a2.id);
  const payload = { kind: "zeal-tracker-changes", version: 1, instance: snap.instance, base_rev: snap.rev, by: { username: "kim", name: "Kim Novak" }, changes: [
    { id: "c1", kind: "cell", row: a2.id, col: "status", base: a2.data.status, value: "Ready for QC", at: new Date().toISOString(), by: "kim" },
    { id: "c2", kind: "cell", row: a1.id, col: "notes", base: a1.data.notes || null, value: "Checked offline on the train", at: new Date().toISOString(), by: "kim" },
    { id: "c3", kind: "cell", row: a3.id, col: "due", base: a3.data.due, value: a3.data.due, at: new Date().toISOString(), by: "kim" },
    { id: "c4", kind: "row", tmp: -1, data: { type: "Task", title: "ADVS: vital signs", status: "Not started", fl: "kim" }, at: new Date().toISOString(), by: "kim" }] };
  await p.goto(BASE + "/tracker");
  await p.waitForSelector(".zt-grid");
  await p.evaluate((pl) => window.zealTracker.syncDialog(pl), payload);
  await p.waitForSelector(".zt-sync-dialog .zs-card");
  await p.waitForTimeout(400);
  await shot(p, "sync.png");
  await p.keyboard.press("Escape");

  await p.goto(BASE + "/dashboard");
  await p.waitForSelector(".zd-kpi");
  await p.waitForTimeout(600);
  await shot(p, "dashboard.png");
  // appearance: headings by weight (Lexend: its every weight is in the page)
  await p.locator('[data-act="appearance"]').click();
  await p.locator('[data-set="weights"][data-value="contrast"]').click();
  await p.waitForTimeout(400);
  await shot(p, "appearance.png");
  await p.locator('.zl-appear [data-set="reset"]').click();
  await p.keyboard.press("Escape");
  await p.evaluate(() => window.Zeal.theme("dark"));
  await p.waitForTimeout(400);
  await shot(p, "dark.png");
  await p.evaluate(() => window.Zeal.theme("light"));

  await ada.page.goto(BASE + "/admin");
  await ada.page.waitForSelector(".zt-table tbody tr");
  await ada.page.waitForTimeout(400);
  await shot(ada.page, "admin.png");
  await browser.close();
  console.log("screenshots in", OUT);
})().catch((e) => { console.error(e); process.exit(1); });
