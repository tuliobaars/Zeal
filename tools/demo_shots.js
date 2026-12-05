// SPDX-License-Identifier: MIT
// The pictures of demo.html: every feature, on a demo host (python -m zeal demo; python -m zeal serve) and on
// the offline page. Run by tools/demo.js (npm run demo), which starts the host, then builds the page.
//
//   node tools/demo_shots.js http://127.0.0.1:8799 build/demo-offline.html docs/demo
const { chromium } = require("@playwright/test");
const fs = require("fs");
const path = require("path");

const [BASE, OFFLINE, OUT] = process.argv.slice(2);
const PW = "zeal-demo";
const W = { width: 1440, height: 900 };

async function as(browser, user) {
  const ctx = await browser.newContext({ viewport: W });
  if (user) {
    const r = await ctx.request.post(BASE + "/api/login", { headers: { "X-Zeal": "1" }, data: { username: user, password: PW } });
    if (r.status() !== 200) throw new Error(`login ${user}: ${r.status()}`);
  }
  return ctx;
}
const shot = (page, name, opts) => page.screenshot(Object.assign({ path: path.join(OUT, name + ".png") }, opts || {}));
const canvas = (page) => page.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["zc-"]);
const tpl = async (page, id) => {
  await page.evaluate((t) => window.zealCanvas.apps["zc-"].loadTemplate(t), id);
  // this template's run over: every block drawn as run (not the previous template's "up to date")
  await page.waitForFunction((t) => {
    const a = window.zealCanvas.apps["zc-"];
    const blocks = document.querySelectorAll("#zc-app .bk-block");
    return a.g.template === t && document.querySelector("#zc-app .bk-run.bk-run-ok") && blocks.length &&
      document.querySelectorAll("#zc-app .bk-block.bk-state-ok").length === blocks.length;
  }, id, { timeout: 120000 });
  await page.waitForTimeout(900);
};

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const browser = await chromium.launch();
  const done = [];
  const step = async (name, fn) => { const t0 = Date.now(); await fn(); done.push(name); console.log(`${name} ${((Date.now() - t0) / 1000).toFixed(1)}s`); };

  // ---- the canvas ------------------------------------------------------------------------------------
  const lee = await as(browser, "lee");
  let p = await lee.newPage();
  await step("canvas-flow", async () => {
    await p.goto(BASE + "/canvas"); await canvas(p);
    await tpl(p, "ZEAL_SDTM_AET02");
    await shot(p, "01-canvas-flow");
  });
  await step("canvas-adlb", async () => {
    await tpl(p, "ZEAL_ADLB");
    await p.evaluate(() => { const a = window.zealCanvas.apps["zc-"]; const id = a.g.nodes.find((n) => n.fn === "adam.derive_atoxgr").id; a.select(id); a.showPane("block"); });
    await p.waitForTimeout(600);
    await shot(p, "02-canvas-adlb-inspector");
  });
  await step("canvas-code", async () => {
    await tpl(p, "AET02");
    await p.evaluate(() => window.zealCanvas.apps["zc-"].showPane("code"));
    await p.waitForTimeout(1500);
    const got = p.locator(".bk-coach button", { hasText: "Got it" });
    if (await got.count()) await got.first().click();
    await p.waitForTimeout(600);
    await shot(p, "03-canvas-code-deck");
  });
  await step("gallery", async () => {
    await p.locator("#zc-app .bk-btn-gallery").click();
    await p.waitForTimeout(700);
    await shot(p, "04-canvas-templates");
    await p.keyboard.press("Escape");
  });
  await step("catalog", async () => {
    await p.goto(BASE + "/catalog"); await p.waitForTimeout(1200);
    await p.locator("#zl-catalog-q").fill("lab");
    await p.waitForTimeout(500);
    await shot(p, "05-tlg-catalog");
  });
  await step("learn-ard", async () => {
    await p.goto(BASE + "/app#/learn-ard"); await p.waitForTimeout(3500);
    await shot(p, "06-learn-ard");
  });
  await step("board", async () => {
    await p.goto(BASE + "/"); await p.waitForTimeout(2500);
    await shot(p, "07-pipeline-board");
  });

  // ---- the team ---------------------------------------------------------------------------------------
  await step("login", async () => {
    const anon = await browser.newContext({ viewport: W });
    const a = await anon.newPage();
    await a.goto(BASE + "/tracker"); await a.waitForSelector("#zt-login"); await a.waitForTimeout(300);
    await shot(a, "08-login");
    await anon.close();
  });
  await step("tracker-presence", async () => {
    const pat = await as(browser, "pat");
    const pp = await pat.newPage();
    await pp.goto(BASE + "/tracker"); await pp.waitForSelector(".zt-grid");
    await p.goto(BASE + "/tracker"); await p.waitForSelector(".zt-grid");
    // Pat on a cell of his row (the title of ADTTE), typing in it; Lee on another
    await pp.evaluate(() => { const S = window.zealTracker.state; const i = S.view.findIndex((r) => r.data.title.startsWith("ADTTE")); const j = S.cols.findIndex((c) => c.key === "title"); document.querySelector(`#zt-tracker td[data-r="${i}"][data-c="${j}"]`).dispatchEvent(new MouseEvent("mousedown", { bubbles: true })); });
    await pp.keyboard.press("Enter");
    await p.locator('#zt-tracker td[data-r="2"][data-c="1"]').click();
    await p.waitForTimeout(1200);
    await p.evaluate(() => window.zealTracker.sync());
    await p.waitForTimeout(1500);
    await shot(p, "09-tracker-presence");
    await pp.keyboard.press("Escape");
    await pat.close();
  });
  await step("tracker-import", async () => {
    await p.locator('[data-act="import"]').click();
    await p.locator("dialog.zt-dialog[open] textarea").fill("Task\tProgrammer\tQC programmer\tStatus\tDue\tEffort (days)\nADEX: exposure\tsam\tkim\tNot started\t15/12/2026\t3\nLab listing (LBL01)\tkim\tsam\tNot started\t2026-12-18\t1,5\n");
    await p.locator("dialog.zt-dialog[open] [data-ok]").click();
    await p.waitForTimeout(800);
    await shot(p, "10-tracker-paste-import");
    await p.keyboard.press("Escape");
  });
  await step("dashboard", async () => {
    await p.goto(BASE + "/dashboard"); await p.waitForSelector(".zd-kpi"); await p.waitForTimeout(1200);
    await shot(p, "11-dashboard");
  });
  await step("admin", async () => {
    const ada = await as(browser, "ada");
    const a = await ada.newPage();
    await a.goto(BASE + "/admin"); await a.waitForSelector(".zt-table tbody tr"); await a.waitForTimeout(500);
    await shot(a, "12-admin-accounts");
    await a.locator('.zl-tab[data-tab="activity"]').click(); await a.waitForTimeout(900);
    await shot(a, "13-admin-activity");
    await ada.close();
  });
  await step("sync-cards", async () => {
    // the changes of an offline page: one without conflict, one the host changed meanwhile, a new row
    const snap = await (await lee.request.get(BASE + "/api/tracker/export?format=json")).json();
    const row = (t) => snap.rows.find((r) => r.data.title.startsWith(t));
    const adtte = row("ADTTE"), aet04 = row("AEs by grade"), kmg = row("Kaplan-Meier");
    const changes = { format: "zeal-tracker-changes/1", base_rev: snap.rev, exported: new Date().toISOString(), changes: [
      { kind: "cell", row: adtte.id, col: "notes", old: adtte.data.notes || null, value: "Censoring at the last contact date (SAP v2)", by: "Pat (offline)", at: new Date().toISOString() },
      { kind: "cell", row: aet04.id, col: "status", old: "Not started", value: "Ready for QC", by: "Kim (offline)", at: new Date().toISOString() },
      { kind: "cell", row: kmg.id, col: "due", old: kmg.data.due, value: "2026-12-20", by: "Pat (offline)", at: new Date().toISOString() },
      { kind: "row", data: { type: "Task", title: "Forest plot of subgroups (FSTG02)", output: "FSTG02", fl: "pat", status: "Not started" }, by: "Pat (offline)", at: new Date().toISOString() },
    ] };
    const f = path.join(OUT, "..", "demo-changes.json");
    fs.writeFileSync(f, JSON.stringify(changes));
    await p.goto(BASE + "/tracker"); await p.waitForSelector(".zt-grid");
    await p.locator('[data-act="sync"]').click();
    await p.locator("dialog.zt-dialog[open] input[type=file]").setInputFiles(f);
    await p.waitForSelector(".zt-cards-dialog[open]");
    await p.waitForTimeout(600);
    await shot(p, "14-sync-cards");
    await p.keyboard.press("Escape");
    fs.unlinkSync(f);
  });
  await step("appearance", async () => {
    await p.goto(BASE + "/dashboard"); await p.waitForSelector(".zd-kpi");
    await p.evaluate(() => localStorage.setItem("zeal:appearance", JSON.stringify({ font: "helvetica" })));
    await p.reload(); await p.waitForSelector(".zd-kpi"); await p.waitForTimeout(900);
    await p.locator('[data-act="appearance"]').click(); await p.waitForTimeout(400);
    await shot(p, "15-appearance-helvetica");
    await p.evaluate(() => localStorage.removeItem("zeal:appearance"));
  });
  await step("dark", async () => {
    await p.goto(BASE + "/tracker"); await p.waitForSelector(".zt-grid");
    await p.locator("#zl-theme").click(); await p.waitForTimeout(500);
    await shot(p, "16-tracker-dark");
    await p.locator("#zl-theme").click();
  });
  await lee.close();

  // ---- the offline page ------------------------------------------------------------------------------
  if (OFFLINE && fs.existsSync(OFFLINE)) {
    const off = await browser.newContext({ viewport: W });
    const o = await off.newPage();
    await step("offline-tracker", async () => {
      await o.goto("file://" + path.resolve(OFFLINE) + "#/tracker"); await o.waitForSelector(".zt-grid", { timeout: 60000 }); await o.waitForTimeout(800);
      await o.locator('#zt-tracker td[data-r="3"][data-c="1"]').click();
      await o.keyboard.press("Enter"); await o.keyboard.press("End");  // edit the cell, at the end of its text
      await o.keyboard.type(" (censoring: SAP v2)"); await o.keyboard.press("Enter");
      await o.waitForTimeout(400);
      await shot(o, "17-offline-tracker");
      await o.locator('[data-act="sync"]').click(); await o.waitForTimeout(500);
      await shot(o, "18-offline-sync");
      await o.keyboard.press("Escape");
    });
    await step("offline-canvas", async () => {
      await o.goto("file://" + path.resolve(OFFLINE) + "#/canvas"); await o.waitForFunction(() => window.zealCanvas && window.zealCanvas.apps["canvas-main-"], null, { timeout: 60000 });
      await o.evaluate(() => window.zealCanvas.apps["canvas-main-"].loadTemplate("ZEAL_SDTM_AET02"));
      await o.waitForTimeout(2500);
      await shot(o, "19-offline-canvas");
    });
    await off.close();
  }
  await browser.close();
  fs.writeFileSync(path.join(OUT, "shots.json"), JSON.stringify({ taken: new Date().toISOString(), shots: done }, null, 1));
})().catch((e) => { console.error(e); process.exit(1); });
