// SPDX-License-Identifier: MIT
// The team on Zeal's host (zeal/accounts.py, zeal/tracker.py, zeal/team.py;
// www/zeal_team.js, zeal_tracker.js, zeal_dashboard.js), as people use it:
// the first administrator, the accounts and their roles, access, the
// activity log; the tracker (deliverables, a pasted spreadsheet with its
// header, editing, undo, columns, a conflict); what a programmer and a
// viewer may do; the dashboard; logging out. The host on TEAM (playwright.config.js)
// starts with no account; the tests run in order on it.
const { test, expect } = require("@playwright/test");

const { sweepHeader } = require("./harness");

const TEAM = "http://127.0.0.1:8792";
const PW = "a long password";
const people = { temp: null };

test.describe.configure({ mode: "serial" });

async function login(page, username, password) {
  const r = await page.request.post(TEAM + "/api/login", { headers: { "X-Zeal": "1" }, data: { username, password: password || PW } });
  expect(r.status(), await r.text()).toBe(200);
}
async function openTracker(page) {
  await page.goto(TEAM + "/tracker");
  await expect(page.locator("#zt-tracker .zt-grid")).toBeVisible();
}
const cell = (page, title, key) =>
  page.evaluate(([t, k]) => {
    const S = window.zealTracker.state;
    const i = S.view.findIndex((r) => r.data.title === t);
    const j = S.cols.findIndex((c) => c.key === k);
    return [i, j];
  }, [title, key]);
async function clickCell(page, title, key) {
  const [i, j] = await cell(page, title, key);
  expect(i, `row ${title}`).toBeGreaterThanOrEqual(0);
  const td = page.locator(`#zt-tracker td[data-r="${i}"][data-c="${j}"]`);
  await td.click();
  return td;
}

test("the first administrator is made on the login page, then every page asks for a login", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  // no account yet: the host is open, the login page makes the administrator
  await page.goto(TEAM + "/login?next=/tracker");
  await expect(page.locator("#zt-setup h1")).toHaveText("Create the administrator");
  await page.fill('#zt-setup input[name="username"]', "ada");
  await page.fill('#zt-setup input[name="name"]', "Ada Admin");
  await page.fill('#zt-setup input[name="password"]', PW);
  await page.fill('#zt-setup input[name="password2"]', "another password");
  await page.click('#zt-setup button[type="submit"]');
  await expect(page.locator("#zt-setup .zt-msg")).toHaveText("The two passwords differ.");
  await page.fill('#zt-setup input[name="password2"]', PW);
  await page.click('#zt-setup button[type="submit"]');
  await page.waitForURL(TEAM + "/admin");
  await expect(page.locator('.zt-tabpane[data-pane="users"] tbody tr')).toHaveCount(1);
  await expect(page.locator(".zl-team-btn")).toContainText("Ada");
  // a stranger (another browser) is sent to the login page, wherever they go
  const other = await page.context().browser().newContext();
  const p2 = await other.newPage();
  await p2.goto(TEAM + "/canvas");
  await expect(p2).toHaveURL(/\/login\?next=\/canvas/);
  await expect(p2.locator("#zt-login h1")).toHaveText("Log in");
  await p2.fill('#zt-login input[name="username"]', "ada");
  await p2.fill('#zt-login input[name="password"]', "not the password");
  await p2.click('#zt-login button[type="submit"]');
  await expect(p2.locator("#zt-login .zt-msg")).toContainText("wrong");
  await p2.fill('#zt-login input[name="password"]', PW);
  await p2.click('#zt-login button[type="submit"]');
  await p2.waitForURL(TEAM + "/canvas");
  await other.close();
  expect(errors).toEqual([]);
});

test("the administrator adds the team: a lead, a programmer (a temporary password), a viewer", async ({ page }) => {
  await login(page, "ada");
  await page.goto(TEAM + "/admin");
  const pane = page.locator('.zt-tabpane[data-pane="users"]');
  await expect(pane.locator("tbody tr")).toHaveCount(1);
  const add = async (username, name, role, password) => {
    await pane.locator('[data-act="add"]').click();
    const d = page.locator("dialog.zt-dialog[open]");
    await d.locator('input[name="username"]').fill(username);
    await d.locator('input[name="name"]').fill(name);
    await d.locator('select[name="role"]').selectOption(role);
    if (password) await d.locator('input[name="password"]').fill(password);
    await d.locator('button[type="submit"]').click();
  };
  await add("lee", "Lee Lead", "lead", PW);
  await expect(pane.locator("tbody tr")).toHaveCount(2);
  await add("pat", "Pat Programmer", "programmer", null);
  // no password given: a temporary one, shown once
  const temp = page.locator("dialog.zt-dialog[open] .zt-temp code");
  await expect(temp).toBeVisible();
  people.temp = await temp.textContent();
  expect(people.temp.length).toBeGreaterThanOrEqual(10);
  await page.locator("dialog.zt-dialog[open] [data-x]").first().click();
  await expect(pane.locator('tr:has-text("pat") .zt-chip')).toHaveText("temporary password");
  await add("val", "Val Viewer", "viewer", PW);
  await expect(pane.locator("tbody tr")).toHaveCount(4);
  // a name taken twice is said in the dialog
  await add("LEE", "Lee again", "viewer", PW);
  await expect(page.locator("dialog.zt-dialog[open] .zt-msg")).toContainText("taken");
  await page.locator("dialog.zt-dialog[open] [data-x]").last().click();
  // the roles are explained
  await expect(pane.locator(".zt-roles dt")).toHaveCount(4);
  // edit: a new name
  await pane.locator('tr:has-text("val") [data-act="edit"]').click();
  await page.locator('dialog.zt-dialog[open] input[name="name"]').fill("Val V.");
  await page.locator('dialog.zt-dialog[open] button[type="submit"]').click();
  await expect(pane.locator('tr:has-text("val")')).toContainText("Val V.");
  // the administrator cannot delete their own account
  await expect(pane.locator('tr:has-text("ada") [data-act="delete"]')).toHaveCount(0);
  // the activity log has it all
  await page.locator('.zl-tab[data-tab="activity"]').click();
  const log = page.locator('.zt-tabpane[data-pane="activity"] tbody');
  await expect(log).toContainText("user.create");
  await expect(log).toContainText("setup");
  await page.locator('.zt-tabpane[data-pane="activity"] select[data-q="action"]').selectOption("login");
  await expect(log.locator("tr").first()).toContainText("login");
  await expect(log).not.toContainText("user.create");
});

test("access: the analysis pages open to all, then behind the login again", async ({ page, browser }) => {
  await login(page, "ada");
  await page.goto(TEAM + "/admin");
  await page.locator('.zl-tab[data-tab="access"]').click();
  const f = page.locator("#zt-settings");
  await f.locator('input[value="open"]').check();
  await f.locator('button[type="submit"]').click();
  await expect(f.locator(".zt-msg")).toHaveText("Saved.");
  const anon = await browser.newContext();
  const p = await anon.newPage();
  await p.goto(TEAM + "/canvas");
  await expect(p).toHaveURL(TEAM + "/canvas");
  await p.goto(TEAM + "/tracker");
  await expect(p).toHaveURL(/\/login\?next=\/tracker/); // the team's pages still need a login
  await f.locator('input[value="login"]').check();
  await f.locator('button[type="submit"]').click();
  await expect(f.locator(".zt-msg")).toHaveText("Saved.");
  await p.goto(TEAM + "/canvas");
  await expect(p).toHaveURL(/\/login\?next=(\/|%2F)canvas/); // the host redirects, or the page did (its call refused): either way
  await anon.close();
});

test("the lead fills the tracker: the deliverables, a pasted spreadsheet with its header, a new column", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await login(page, "lee");
  await openTracker(page);
  await expect(page.locator(".zt-empty")).toContainText("No row yet");
  await page.locator('[data-act="deliverables"]').click();
  await expect(page.locator(".za-toast").last()).toContainText("deliverables");
  const n0 = await page.evaluate(() => window.zealTracker.state.rows.length);
  expect(n0).toBeGreaterThan(5);
  await page.locator('[data-act="deliverables"]').click(); // twice: nothing more
  await expect(page.locator(".za-toast").last()).toContainText("Every deliverable is in the tracker already");
  // Import: a spreadsheet's cells with their header row
  await page.locator('[data-act="import"]').click();
  await page.locator("dialog.zt-dialog[open] textarea").fill(
    "Task\tProgrammer\tQC programmer\tStatus\tDue\tWork package\n" +
    "Pat's listing\tpat\tlee\tIn progress\t2030-06-30\tWP1\n" +
    "Pat's table\tpat\t\tNot started\t31/12/2030\tWP2\n" +
    "Odd dates\tlee\t\tNot started\tsoon\tWP2\n");
  await page.locator("dialog.zt-dialog[open] [data-ok]").click();
  const plan = page.locator("dialog.zt-dialog[open]");
  await expect(plan.locator(".zl-dialog-head b")).toHaveText("Import 3 rows");
  await expect(plan).toContainText("Programmer \u2192 FL");
  await expect(plan).toContainText("QC programmer \u2192 SL");
  await expect(plan.locator("h4", { hasText: "New columns" })).toBeVisible();
  await expect(plan).toContainText("Work package");
  await plan.locator("[data-ok]").click();
  await expect(page.locator(".za-toast").last()).toContainText("Imported 3 rows, 1 new columns");
  await expect(page.locator("#zt-tracker th .zt-th-label", { hasText: "Work package" })).toBeVisible();
  expect(await page.evaluate(() => window.zealTracker.state.rows.length)).toBe(n0 + 3);
  // a value that is not a date is kept, marked
  const [i, j] = await cell(page, "Odd dates", "due");
  await expect(page.locator(`td[data-r="${i}"][data-c="${j}"]`)).toHaveClass(/zt-problem/);
  await expect(page.locator(`td[data-r="${i}"][data-c="${j}"]`)).toHaveText("soon");
  // type over a cell, Enter; Ctrl+Z undoes it
  const td = await clickCell(page, "Odd dates", "title");
  await page.keyboard.type("Renamed");
  await page.keyboard.press("Enter");
  await expect(td).toHaveText("Renamed");
  await page.keyboard.press("Control+z");
  await expect(td).toHaveText("Odd dates");
  // cells pasted without a header go over the selection (the tab-separated text of a spreadsheet)
  const due = await clickCell(page, "Odd dates", "due");
  await page.evaluate(() => {
    const dt = new DataTransfer();
    dt.setData("text/plain", "2031-01-15");
    document.querySelector("#zt-tracker .zt-grid-wrap").dispatchEvent(new ClipboardEvent("paste", { clipboardData: dt, bubbles: true }));
  });
  await expect(due).toHaveText("2031-01-15");
  await expect(due).not.toHaveClass(/zt-problem/);
  // a new column, a yes / no; a click on its cell ticks it
  await page.locator('[data-act="add-col"]').click();
  const d = page.locator("dialog.zt-dialog[open]");
  await d.locator('input[name="label"]').fill("Validated");
  await d.locator('select[name="type"]').selectOption("check");
  await d.locator('button[type="submit"]').click();
  await expect(page.locator("#zt-tracker th .zt-th-label", { hasText: "Validated" })).toBeVisible();
  const key = await page.evaluate(() => window.zealTracker.state.cols.find((c) => c.label === "Validated").key);
  const tick = await clickCell(page, "Pat's table", key);
  await page.keyboard.press("Enter");
  await expect(tick.locator(".zt-tick")).toBeVisible();
  // search and "Mine" narrow the rows
  await page.locator(".zt-search").fill("Pat's");
  await expect(page.locator("#zt-tracker tbody tr")).toHaveCount(2);
  await page.locator(".zt-search").fill("");
  await page.locator(".zt-mine input").check();
  await expect(page.locator("#zt-tracker tbody tr")).toHaveCount(2); // lee: FL of "Odd dates", SL of "Pat's listing"
  await page.locator(".zt-mine input").uncheck();
  // a column's menu sorts
  const statusIdx = await page.evaluate(() => window.zealTracker.state.cols.findIndex((c) => c.key === "title"));
  await page.locator(`[data-colmenu="${statusIdx}"]`).click();
  await page.locator(".zt-menu button", { hasText: "Sort Z" }).click();
  const first = await page.evaluate(() => window.zealTracker.state.view[0].data.title);
  const titles = await page.evaluate(() => window.zealTracker.state.rows.map((r) => r.data.title || "").sort());
  expect(first).toBe(titles[titles.length - 1]);
  // a row's history: who changed what
  await page.locator(`th[data-rowmenu="${(await cell(page, "Odd dates", "title"))[0]}"]`).click();
  await page.locator(".zt-menu button", { hasText: "History" }).click();
  await expect(page.locator("dialog.zt-dialog[open] tbody")).toContainText("lee");
  await page.keyboard.press("Escape");
  expect(errors).toEqual([]);
});

test("two people, one cell: the second does not overwrite the first's value unseen", async ({ page, browser }) => {
  await login(page, "lee");
  await openTracker(page);
  await page.evaluate(() => clearInterval(window.zealTracker.state.poll)); // no sync while we race
  const other = await browser.newContext();
  const r = await other.request.post(TEAM + "/api/login", { headers: { "X-Zeal": "1" }, data: { username: "ada", password: PW } });
  expect(r.status()).toBe(200);
  const row = await page.evaluate(() => window.zealTracker.state.rows.find((x) => x.data.title === "Pat's listing"));
  const r2 = await other.request.post(TEAM + "/api/tracker/cells", { headers: { "X-Zeal": "1" },
    data: { cells: [{ row: row.id, col: "notes", value: "ada's note", old: null }] } });
  expect(r2.status()).toBe(200);
  const td = await clickCell(page, "Pat's listing", "notes");
  await page.keyboard.type("lee's note");
  await page.keyboard.press("Enter");
  await expect(page.locator(".za-toast").last()).toContainText("changed by ada meanwhile");
  await expect(td).toHaveText("ada's note");
  // a card: A (lee's) or B (ada's, shown); both are in the row's history; lee keeps A
  const card = page.locator(".zt-conflicts .zs-card.zs-conflict");
  await expect(card).toContainText("lee's note");
  await expect(card).toContainText("ada's note");
  const hist = await page.evaluate((id) => window.Zeal.get("/api/tracker/history?row=" + id), row.id);
  expect(hist.history.filter((h) => h.col === "notes").map((h) => [h.action, h.user, h.new])).toEqual([["conflict", "lee", "lee's note"], ["set", "ada", "ada's note"]]);
  await card.locator(".zs-a").click();
  await page.locator(".zt-conflicts [data-apply]").click();
  await expect(td).toHaveText("lee's note");
  await expect(page.locator(".zt-conflicts")).toHaveCount(0);
  await other.close();
});

test("together on one page: who else is here, on which cell, editing it", async ({ page, browser }) => {
  await login(page, "lee");
  await openTracker(page);
  const other = await browser.newContext();
  const ada = await other.newPage();
  await ada.request.post(TEAM + "/api/login", { headers: { "X-Zeal": "1" }, data: { username: "ada", password: PW } });
  await ada.goto(TEAM + "/tracker");
  await expect(ada.locator("#zt-tracker .zt-grid")).toBeVisible();
  const [i, j] = await ada.evaluate(() => { const S = window.zealTracker.state; return [S.view.findIndex((r) => r.data.title === "Pat's table"), S.cols.findIndex((c) => c.key === "notes")]; });
  await ada.locator(`#zt-tracker td[data-r="${i}"][data-c="${j}"]`).click();
  await ada.keyboard.press("Enter");  // ada is editing Pat's table's notes
  await page.evaluate(() => window.zealTracker.beat());
  await expect(page.locator(".zt-here .zt-peer-av")).toHaveCount(1, { timeout: 10000 });
  await expect(page.locator(".zt-here .zt-peer-av")).toHaveText("AA");
  const [pi, pj] = await page.evaluate(() => { const S = window.zealTracker.state; return [S.view.findIndex((r) => r.data.title === "Pat's table"), S.cols.findIndex((c) => c.key === "notes")]; });
  const peer = page.locator(`#zt-tracker td[data-r="${pi}"][data-c="${pj}"]`);
  await expect(peer).toHaveClass(/zt-peer-edit/);
  await expect(peer).toHaveAttribute("data-peer", /Ada/);
  await page.screenshot({ path: require("path").join(require("./harness").ZEAL, "build", "screens", "together.png") });
  // lee goes to edit the same cell: told who is editing it
  await peer.click();
  await page.keyboard.press("Enter");
  await expect(page.locator(".za-toast").last()).toContainText("is editing this cell too");
  await page.keyboard.press("Escape");
  await other.close();
});

test("a programmer: a temporary password to change first, then their own rows only", async ({ page }) => {
  await login(page, "pat", people.temp);
  await page.goto(TEAM + "/tracker");
  await expect(page).toHaveURL(/\/account\?first=1/);
  await expect(page.locator("#zt-password .zt-first")).toBeVisible();
  await page.fill('#zt-password input[name="old"]', people.temp);
  await page.fill('#zt-password input[name="new"]', "pats own password");
  await page.fill('#zt-password input[name="new2"]', "pats own password");
  await page.click('#zt-password button[type="submit"]');
  await expect(page.locator("#zt-password .zt-msg")).toContainText("new password is set");
  await page.waitForURL(TEAM + "/");
  await openTracker(page);
  await expect(page.locator('[data-act="add-row"]')).toHaveCount(0);
  await expect(page.locator('[data-act="add-col"]')).toHaveCount(0);
  // their row: the status changes
  await clickCell(page, "Pat's table", "status");
  await page.keyboard.press("Enter");
  await page.locator("select.zt-editor").selectOption("In progress");
  const [i, j] = await cell(page, "Pat's table", "status");
  await expect(page.locator(`td[data-r="${i}"][data-c="${j}"]`)).toHaveText("In progress");
  // not the assignments, not the rows of others
  await clickCell(page, "Pat's table", "fl");
  await page.keyboard.press("Enter");
  await expect(page.locator(".za-toast").last()).toContainText("Not yours");
  await clickCell(page, "Odd dates", "notes");
  await page.keyboard.press("Enter");
  await expect(page.locator(".za-toast").last()).toContainText("Not yours");
  // "Mine": the two rows pat is FL of
  await page.locator(".zt-mine input").check();
  await expect(page.locator("#zt-tracker tbody tr")).toHaveCount(2);
  // no administration
  const r = await page.goto(TEAM + "/admin");
  expect(r.status()).toBe(403);
  await expect(page.locator("h1")).toHaveText("Not for your role");
});

test("a viewer reads the tracker and the dashboard, changes nothing", async ({ page }) => {
  await login(page, "val");
  await openTracker(page);
  await expect(page.locator(".zt-foot")).toContainText("Read only");
  await expect(page.locator('[data-act="import"]')).toHaveCount(0);
  await clickCell(page, "Pat's table", "notes");
  await page.keyboard.press("Enter");
  await expect(page.locator(".za-toast").last()).toContainText("Read only");
  const r = await page.request.post(TEAM + "/api/tracker/rows", { headers: { "X-Zeal": "1" }, data: { action: "add" } });
  expect(r.status()).toBe(403);
  await page.goto(TEAM + "/dashboard");
  await expect(page.locator(".zd-kpi")).toHaveCount(7);
});

test("the dashboard: progress, status, everyone's load, any column by any other", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await login(page, "lee");
  await page.goto(TEAM + "/dashboard");
  await expect(page.locator(".zd-kpi")).toHaveCount(7);
  const total = await page.evaluate(() => fetch("/api/dashboard").then((r) => r.json()).then((d) => d.total));
  await expect(page.locator(".zd-kpi").first().locator("b")).toHaveText(String(total));
  await expect(page.locator(".zd-card h3", { hasText: /^Status$/ })).toBeVisible();
  const load = page.locator(".zd-card", { hasText: "Everyone's load" });
  await expect(load).toContainText("Pat Programmer");
  await load.locator('[data-load="sl"]').click();
  await expect(page.locator(".zd-card", { hasText: "Everyone's load" })).toContainText("Lee Lead");
  const anyCol = page.locator(".zd-card", { hasText: "Any column" });
  await anyCol.locator('select[data-custom="by"]').selectOption("fl");
  await expect(page.locator(".zd-card", { hasText: "Any column" }).locator(".zd-bar-label").first()).toHaveText(/Pat Programmer|Lee Lead|\(empty\)/);
  await page.locator(".zd-card", { hasText: "Any column" }).locator('select[data-custom="split"]').selectOption("status");
  await expect(page.locator(".zd-card", { hasText: "Any column" }).locator(".zd-legend span").first()).toBeVisible();
  expect(errors).toEqual([]);
});

test("the header at every width, logged in: the Team button with a name (tests/js/layout.spec.js: the others)", async ({ page }) => {
  await login(page, "lee");
  for (const p of ["/canvas", "/tracker", "/app"]) {
    await page.goto(TEAM + p);
    await page.waitForSelector(".zl-team-btn .zl-avatar");
    expect(await sweepHeader(page), p).toEqual([]);
  }
});

test("the header's Team menu says who is in, and logs out", async ({ page }) => {
  await login(page, "lee");
  await page.goto(TEAM + "/tracker");
  await page.locator(".zl-team-btn").click();
  const drop = page.locator('.zl-menu[data-menu="team"] .zl-drop');
  await expect(drop.locator('[data-team="who"]')).toContainText("Lee Lead");
  await expect(drop.locator('[data-team="admin"]')).toBeHidden();
  // its items one under the other, each the menu's width (not centred: a class once shared with the drop zone)
  const lefts = await drop.locator("a:visible").evaluateAll((as) => as.map((a) => Math.round(a.getBoundingClientRect().left)));
  expect(new Set(lefts).size).toBe(1);
  await drop.locator('[data-team="logout"]').click();
  await page.waitForURL(/\/login/);
  await page.goto(TEAM + "/tracker");
  await expect(page).toHaveURL(/\/login\?next=\/tracker/);
  const r = await page.request.get(TEAM + "/api/tracker");
  expect(r.status()).toBe(401);
});

test("a spreadsheet's HTML pasted with its header, rows deleted and back, a column's type, the exports", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await login(page, "lee");
  await openTracker(page);
  const n0 = await page.evaluate(() => window.zealTracker.state.rows.length);
  // what Excel or Google Sheets put on the clipboard: an HTML table (and its text); the header maps the columns
  await page.locator("#zt-tracker .zt-grid-wrap").focus();
  await page.evaluate(() => {
    const dt = new DataTransfer();
    dt.setData("text/html", "<table><tr><td>Title</td><td>Status</td><td>Priority</td><td>Effort (days)</td></tr>" +
      "<tr><td>From HTML 1</td><td>Done</td><td>High</td><td>2,5</td></tr><tr><td>From HTML 2</td><td>Blocked</td><td>Low</td><td>1</td></tr></table>");
    dt.setData("text/plain", "ignored");
    document.querySelector("#zt-tracker .zt-grid-wrap").dispatchEvent(new ClipboardEvent("paste", { clipboardData: dt, bubbles: true }));
  });
  const plan = page.locator("dialog.zt-dialog[open]");
  await expect(plan.locator(".zl-dialog-head b")).toHaveText("Import 2 rows");
  await expect(plan).toContainText("Effort (days)");
  await plan.locator("[data-ok]").click();
  await expect(page.locator(".za-toast").last()).toContainText("Imported 2 rows");
  expect(await page.evaluate(() => window.zealTracker.state.rows.length)).toBe(n0 + 2);
  const eff = await page.evaluate(() => window.zealTracker.state.cols.find((c) => c.label === "Effort (days)"));
  expect(eff.type).toBe("number"); // guessed from its values (2,5: a decimal comma)
  expect(await page.evaluate(() => window.zealTracker.state.rows.find((r) => r.data.title === "From HTML 1").data[
    window.zealTracker.state.cols.find((c) => c.label === "Effort (days)").key])).toBe(2.5);
  // two rows selected (their titles), Delete clears the cells; the row menu deletes a row; Undo brings it back
  const [i] = await cell(page, "From HTML 2", "title");
  await page.locator(`th[data-rowmenu="${i}"]`).click();
  await page.locator(".zt-menu button", { hasText: "Delete the row" }).click();
  await expect(page.locator(".za-toast", { hasText: "1 row deleted" })).toBeVisible();
  expect(await page.evaluate(() => window.zealTracker.state.rows.some((r) => r.data.title === "From HTML 2"))).toBe(false);
  await page.locator(".za-toast .zt-link", { hasText: "Undo" }).click();
  await expect.poll(() => page.evaluate(() => window.zealTracker.state.rows.some((r) => r.data.title === "From HTML 2"))).toBe(true);
  // "Work package" came in as a choice (a few values, guessed): its values are pills; made text, they are plain
  await expect(page.locator("#zt-tracker .zt-pill", { hasText: "WP1" }).first()).toBeVisible();
  const j = await page.evaluate(() => window.zealTracker.state.cols.findIndex((c) => c.label === "Work package"));
  await page.locator(`[data-colmenu="${j}"]`).click();
  await page.locator(".zt-menu button", { hasText: "Type and options" }).click();
  const d = page.locator("dialog.zt-dialog[open]");
  await expect(d.locator('.zt-opt input[data-f="value"]')).toHaveCount(2);
  await d.locator('select[name="type"]').selectOption("text");
  await expect(d.locator(".zt-warn")).toContainText("Changing the type");
  await d.locator('button[type="submit"]').click();
  await expect(page.locator("#zt-tracker .zt-pill", { hasText: "WP1" })).toHaveCount(0);
  await expect(page.locator("#zt-tracker td", { hasText: "WP1" }).first()).toBeVisible();
  // the exports: a CSV (for any spreadsheet) and an Excel workbook (with the history)
  const csv = await page.request.get(TEAM + "/api/tracker/export?format=csv");
  expect(csv.status()).toBe(200);
  expect((await csv.text()).split("\n")[0]).toContain("Work package");
  const xlsx = await page.request.get(TEAM + "/api/tracker/export?format=xlsx");
  expect(xlsx.headers()["content-type"]).toContain("spreadsheetml");
  await page.locator('[data-act="export"]').click();
  const [dl] = await Promise.all([page.waitForEvent("download"), page.locator(".zt-menu button", { hasText: "CSV" }).click()]);
  expect(dl.suggestedFilename()).toMatch(/\.csv$/);
  // the export, edited (a status changed), back in by the Import panel's file: its rows updated, none added
  const text = (await csv.text()).replace(/^\ufeff/, "");
  const lines = text.trim().split(/\r?\n/);
  const k = lines.findIndex((l) => l.includes("From HTML 1"));
  expect(lines[k]).toContain(",Done,"); // its status (the header has quoted commas: no naive split)
  lines[k] = lines[k].replace(",Done,", ",Blocked,");
  const n1 = await page.evaluate(() => window.zealTracker.state.rows.length);
  await page.locator('[data-act="import"]').click();
  await page.locator("dialog.zt-dialog[open] input[type=file]").setInputFiles({ name: "tracker-edited.csv", mimeType: "text/csv", buffer: Buffer.from(lines.join("\n")) });
  await page.locator("dialog.zt-dialog[open] [data-ok]").click();
  const up = page.locator("dialog.zt-dialog[open]");
  await expect(up.locator(".zl-dialog-head b")).toHaveText(`Import ${n1} rows updated`);
  await expect(up.locator("h4", { hasText: "New columns" })).toHaveCount(0);
  await up.locator("[data-ok]").click();
  await expect(page.locator(".za-toast").last()).toContainText(`Imported 0 rows, updated ${n1}`);
  expect(await page.evaluate(() => window.zealTracker.state.rows.length)).toBe(n1);
  expect(await page.evaluate(() => window.zealTracker.state.rows.find((r) => r.data.title === "From HTML 1").data.status)).toBe("Blocked");
  expect(errors).toEqual([]);
});

test("the tracker with no account (one person on their machine): open, editable", async ({ page }) => {
  // the other host (playwright.config.js): no account, nothing asks for a login
  await page.goto("/tracker");
  await expect(page.locator("#zt-tracker .zt-grid")).toBeVisible();
  await page.locator('[data-act="add-row"]').click();
  await expect(page.locator("#zt-tracker tbody tr[data-id] td.zt-cur")).toHaveCount(1); // the new row, its first cell selected
  await page.keyboard.press("ArrowRight"); // from its type to its title
  await page.keyboard.type("A task of mine");
  await page.keyboard.press("Enter");
  await expect(page.locator("#zt-tracker tbody tr").first()).toContainText("A task of mine");
  await page.locator(".zl-team-btn").click();
  await expect(page.locator('[data-team="who"]')).toContainText("No team yet");
  await expect(page.locator('[data-team="admin"]')).toBeVisible();
  // the first row added here is gone again: the other specs share this host
  await page.evaluate(() => window.Zeal.post("/api/tracker/rows", { action: "delete", ids: window.zealTracker.state.rows.map((r) => r.id) }));
});
