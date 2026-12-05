/* SPDX-License-Identifier: MIT
 * The tracker on the offline page: no host, so this file answers what the
 * tracker and the dashboard ask the host for (zeal_shell.js routes their
 * requests here when the page is a file).
 *
 *   the copy   the tracker as it was in the host's database when the page
 *              was built (python -m zeal offline), or a newer copy loaded
 *              from the host (Tracker › Export › for the offline page)
 *   changes    kept in this browser (localStorage): a cell changed, a row
 *              added; the columns and the accounts are the host's
 *   sync       your changes to a file the host takes (Tracker › Sync on the
 *              host: a card per change, your value or the host's); a newer
 *              copy of the host's tracker taken in, card by card the same way
 */
(function () {
  "use strict";
  var doc = document;
  var el = doc.getElementById("zl-tracker-snapshot");
  if (!el) return;
  var SNAP = null;
  try { SNAP = JSON.parse(el.textContent || "null"); } catch (e) { SNAP = null; }
  if (!SNAP || !SNAP.columns) return;
  var KEY = "zeal:tracker:offline";

  function load() {
    var st = null;
    try { st = JSON.parse(localStorage.getItem(KEY) || "null"); } catch (e) { st = null; }
    // a copy taken in later (Sync) replaces the page's
    if (st && st.snapshot && st.snapshot.rev >= SNAP.rev) SNAP = st.snapshot;
    return st && Array.isArray(st.changes) ? st : { changes: [], next: -1, snapshot: null };
  }
  var ST = load();
  function save() { try { localStorage.setItem(KEY, JSON.stringify(ST)); } catch (e) { /* a full storage: the changes stay for this visit */ } }
  function now() { return new Date().toISOString().replace(/\.\d+Z$/, "+00:00"); }
  function copy(x) { return JSON.parse(JSON.stringify(x)); }
  var ME = { username: "offline", name: "You (offline)", role: "lead", role_label: "Offline" };

  function rows() {
    var out = SNAP.rows.map(copy), by = {};
    out.forEach(function (r) { by[r.id] = r; });
    ST.changes.forEach(function (ch, k) {
      if (ch.kind === "row") {
        var r = { id: ch.tmp, position: 1e6 + k, data: copy(ch.data), created: ch.at, created_by: "offline", updated: ch.at, updated_by: "offline", rev: SNAP.rev, deleted: false, local: true };
        out.push(r);
        by[r.id] = r;
      } else if (ch.kind === "cell" && by[ch.row]) {
        var d = by[ch.row].data;
        if (ch.value === null || ch.value === undefined || ch.value === "") delete d[ch.col]; else d[ch.col] = ch.value;
        by[ch.row].updated = ch.at;
        by[ch.row].updated_by = "offline";
        by[ch.row].edited = true;
      }
    });
    return out.sort(function (a, b) { return a.position - b.position || a.id - b.id; });
  }
  function rev() { return SNAP.rev + ST.changes.length; }
  function rowById(id) { return rows().filter(function (r) { return r.id === id; })[0]; }
  function setCell(rid, key, value) {
    var base = SNAP.rows.filter(function (r) { return r.id === rid; })[0];
    if (rid < 0) {  // a row added here: its data change
      var add = ST.changes.filter(function (c) { return c.kind === "row" && c.tmp === rid; })[0];
      if (!add) return false;
      if (value === null || value === "" || value === undefined) delete add.data[key]; else add.data[key] = value;
      add.at = now();
      return true;
    }
    if (!base) return false;
    var old = base.data[key] === undefined ? null : base.data[key];
    ST.changes = ST.changes.filter(function (c) { return !(c.kind === "cell" && c.row === rid && c.col === key); });
    var same = (value === null || value === "" || value === undefined) ? old === null : String(value) === String(old);
    if (!same) ST.changes.push({ kind: "cell", row: rid, col: key, old: old, value: value === "" ? null : value, at: now(), by: ME.name });
    return true;
  }

  /* ---- the dashboard, as zeal/tracker.py dashboard() computes it, from this copy and its changes ---------- */
  function dashboard() {
    var cols = {}; SNAP.columns.forEach(function (c) { cols[c.key] = c; });
    var rs = rows();
    var done = {}; ((cols.status || {}).options || []).forEach(function (o) { if (o.done) done[o.value] = 1; });
    var isDone = function (r) { return !!done[r.data.status]; };
    var today = new Date().toISOString().slice(0, 10);
    var in7 = new Date(Date.now() + 7 * 864e5).toISOString().slice(0, 10);
    var due = function (r) { var v = r.data.due; return typeof v === "string" && /^\d{4}-\d\d-\d\d$/.test(v) ? v : null; };
    var brief = function (r) { return { id: r.id, title: r.data.title || "", due: due(r), status: r.data.status, fl: r.data.fl, sl: r.data.sl, type: r.data.type }; };
    var countBy = function (key) {
      var c = cols[key];
      if (!c) return null;
      var counts = {};
      rs.forEach(function (r) { var v = r.data[key]; v = v === undefined || v === null || v === "" ? "(empty)" : String(v); counts[v] = (counts[v] || 0) + 1; });
      var order = (c.options || []).map(function (o) { return o.value; }).filter(function (v) { return counts[v]; });
      var rest = Object.keys(counts).filter(function (k) { return order.indexOf(k) < 0 && k !== "(empty)"; }).sort();
      var colors = {}; (c.options || []).forEach(function (o) { colors[o.value] = o.color || ""; });
      return { key: key, label: c.label, items: order.concat(rest).concat(counts["(empty)"] ? ["(empty)"] : []).map(function (k) { return { value: k, n: counts[k], color: colors[k] || "" }; }) };
    };
    var userCols = SNAP.columns.filter(function (c) { return c.type === "user"; });
    var statusOrder = ((cols.status || {}).options || []).map(function (o) { return o.value; });
    var people = {};
    rs.forEach(function (r) { userCols.forEach(function (c) { if (r.data[c.key]) people[r.data[c.key]] = 1; }); });
    var load = Object.keys(people).sort().map(function (p) {
      var e = { user: p, by: {} };
      userCols.forEach(function (c) {
        var mine = rs.filter(function (r) { return r.data[c.key] === p; });
        var st = {};
        statusOrder.forEach(function (s) { var n = mine.filter(function (r) { return r.data.status === s; }).length; if (n) st[s] = n; });
        e.by[c.key] = { total: mine.length, open: mine.filter(function (r) { return !isDone(r); }).length, status: st };
      });
      return e;
    });
    var matrix = null;
    if (cols.risk && cols.priority) {
      var rv = cols.risk.options.map(function (o) { return o.value; }), pv = cols.priority.options.map(function (o) { return o.value; });
      matrix = { rows: rv, cols: pv, cells: rv.map(function (a) { return pv.map(function (b) { return rs.filter(function (r) { return r.data.risk === a && r.data.priority === b && !isDone(r); }).length; }); }) };
    }
    var n = rs.length, nd = rs.filter(isDone).length;
    var byKey = {};
    ["status", "type", "qc", "priority", "risk"].forEach(function (k) { if (cols[k]) byKey[k] = countBy(k); });
    return {
      total: n, done: nd, percent: n ? Math.round(1000 * nd / n) / 10 : 0, open: n - nd,
      late: rs.filter(function (r) { return !isDone(r) && due(r) && due(r) < today; }).map(brief),
      week: rs.filter(function (r) { return !isDone(r) && due(r) && due(r) >= today && due(r) <= in7; }).map(brief),
      waiting_qc: rs.filter(function (r) { return /^(ready for qc|in qc)$/i.test(String(r.data.status || "")); }).map(brief),
      mine: null, risks_open: rs.filter(function (r) { return r.data.type === "Risk" && !isDone(r); }).length,
      by: byKey, load: load, progress: (SNAP.dashboard || {}).progress || [], matrix: matrix, today: today, offline: true
    };
  }

  /* ---- what the pages ask the host, answered here ----------------------------------------------------- */
  function fail(msg, status) { var e = new Error(msg); e.status = status || 400; return Promise.reject(e); }
  var HOST_ONLY = "Offline, this copy takes cell changes and new rows; the columns, imports and exports are the host's (python -m zeal serve).";
  function request(method, path, body) {
    var u = new URL(path, "file:///");  // a path of the host's API: its route and its query
    var p = u.pathname, q = u.searchParams;
    if (method === "GET" && p === "/api/session") return Promise.resolve({ user: ME, accounts: 0, access: "open", setup: false, online: [], offline: true });
    if (method === "GET" && p === "/api/tracker") {
      return Promise.resolve({ columns: copy(SNAP.columns), rows: rows(), rev: rev(), users: copy(SNAP.users || []), me: ME, problems: {},
        can: { columns: false, rows: true, cells: true, any: true, assign: true, read: true }, offline: { exported: SNAP.exported, changes: ST.changes.length } });
    }
    if (method === "GET" && p === "/api/tracker/changes") return Promise.resolve({ rev: rev(), rows: [], columns: null, presence: [] });
    if (method === "GET" && p === "/api/tracker/presence") return Promise.resolve({ presence: [], online: [] });
    if (method === "GET" && p === "/api/dashboard") return Promise.resolve(dashboard());
    if (method === "GET" && p === "/api/tracker/history") {
      var rid = +q.get("row");
      var h = ST.changes.filter(function (c) { return c.kind === "cell" && c.row === rid; }).map(function (c) { return { at: c.at, user: "offline", col: c.col, action: "set", old: c.old, "new": c.value }; });
      return Promise.resolve({ history: h.reverse() });
    }
    if (method === "POST" && p === "/api/tracker/cells") {
      var touched = {}, refused = [];
      (body.cells || []).forEach(function (c) { if (setCell(c.row, c.col, c.value)) touched[c.row] = 1; else refused.push({ row: c.row, col: c.col, why: "no such row" }); });
      save();
      return Promise.resolve({ rev: rev(), rows: Object.keys(touched).map(function (id) { return rowById(+id); }).filter(Boolean), conflicts: [], refused: refused, problems: [] });
    }
    if (method === "POST" && p === "/api/tracker/rows") {
      if (body.action === "add") {
        var made = (body.rows || [{}]).map(function (d) {
          var tmp = ST.next--;
          ST.changes.push({ kind: "row", tmp: tmp, data: copy(d || {}), at: now(), by: ME.name });
          return tmp;
        });
        save();
        return Promise.resolve({ rev: rev(), rows: made.map(rowById), problems: [] });
      }
      if (body.action === "delete") {
        var ids = body.ids || [];
        if (ids.some(function (i) { return i > 0; })) return fail("Offline, only the rows added here can be deleted: the host's are deleted on the host.");
        ST.changes = ST.changes.filter(function (c) { return !(c.kind === "row" && ids.indexOf(c.tmp) >= 0); });
        save();
        return Promise.resolve({ rev: rev(), rows: ids.map(function (i) { return { id: i, deleted: true }; }) });
      }
      return fail(HOST_ONLY);
    }
    return fail(HOST_ONLY);
  }
  function handles(path) { return /^\/api\/(tracker|dashboard|session)/.test(String(path)); }

  /* ---- sync: the changes out (a file for the host), a newer copy in (card by card) ------------------- */
  function changeset() {
    return { format: "zeal-tracker-changes/1", base_rev: SNAP.rev, snapshot_exported: SNAP.exported, exported: now(),
      changes: ST.changes.map(function (c) { return c.kind === "row" ? { kind: "row", data: c.data, at: c.at, by: c.by } : { kind: "cell", row: c.row, col: c.col, old: c.old, value: c.value, at: c.at, by: c.by }; }) };
  }
  function download(name, text) {
    var a = doc.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "application/json" }));
    a.download = name;
    doc.body.appendChild(a);
    a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 500);
  }
  // a newer copy of the host's tracker: each of your changes against it, A (yours) or B (the host's now)
  function mergeCards(newer) {
    var hostRows = {}; newer.rows.forEach(function (r) { hostRows[r.id] = r; });
    var label = {}; newer.columns.forEach(function (c) { label[c.key] = c.label; });
    return ST.changes.map(function (c, k) {
      if (c.kind === "row") return { id: String(k), kind: "row", title: c.data.title || "(no title)", a: { value: c.data, by: c.by, at: c.at }, b: null, conflict: false, same: false, choice: "A", may: true };
      var hr = hostRows[c.row], hv = hr ? (hr.data[c.col] === undefined ? null : hr.data[c.col]) : null;
      var same = hr && String(hv === null ? "" : hv) === String(c.value === null ? "" : c.value);
      var conflict = !hr || String(hv === null ? "" : hv) !== String(c.old === null ? "" : c.old);
      return { id: String(k), kind: "cell", row: c.row, col: c.col, label: label[c.col] || c.col, title: hr ? hr.data.title || "" : "",
        a: { value: c.value, by: c.by, at: c.at }, b: hr ? { value: hv, by: hr.updated_by, at: hr.updated } : null,
        conflict: conflict && !same, same: !!same, choice: same ? "B" : (conflict ? null : "A"), may: !!hr, why: hr ? "" : "the row is no longer on the host" };
    });
  }
  function takeIn(newer, choices, cards) {
    var keep = [];
    cards.forEach(function (card) {
      var pick = choices[card.id] || card.choice;
      if (pick !== "A" || card.same || card.may === false) return;
      var c = ST.changes[+card.id];
      if (c.kind === "cell") {
        var hr = newer.rows.filter(function (r) { return r.id === c.row; })[0];
        keep.push({ kind: "cell", row: c.row, col: c.col, old: hr.data[c.col] === undefined ? null : hr.data[c.col], value: c.value, at: c.at, by: c.by });
      } else keep.push(c);
    });
    ST = { changes: keep, next: ST.next, snapshot: newer };
    SNAP = newer;
    save();
  }
  function syncDialog() {
    var T = window.zealTracker, team = window.zealTeam;
    var n = ST.changes.length;
    var d = doc.createElement("dialog");
    d.className = "zl-dialog zt-dialog zt-sync-dialog";
    d.innerHTML = '<div class="zl-dialog-head"><b>Sync with the host</b><span>this page is a copy of ' + String(SNAP.exported || "").slice(0, 16).replace("T", " ") + '</span><button type="button" class="zl-iconbtn" data-x aria-label="Close">\u00d7</button></div>' +
      '<div class="zt-dialog-body"><p><b>' + n + " change" + (n === 1 ? "" : "s") + "</b> made here (kept in this browser).</p>" +
      '<div class="zt-sync-steps"><section><h4>1 \u00b7 Send your changes to the host</h4><p>Download them, then on the host: Tracker \u203a Sync \u203a open the file. The host shows a card per change: yours (A) or the host\'s (B).</p>' +
      '<button type="button" class="zl-btn zl-btn-primary" data-act="out"' + (n ? "" : " disabled") + ">Download my changes</button></section>" +
      '<section><h4>2 \u00b7 Take in a newer copy of the host\'s tracker</h4><p>On the host: Tracker \u203a Export \u203a For the offline page. Open the file here: your changes are kept where you choose, card by card.</p>' +
      '<input type="file" accept=".json,application/json" data-act="in"></section>' +
      '<section><h4>Start again</h4><p>Forget the changes made here.</p><button type="button" class="zl-btn zt-danger" data-act="forget"' + (n ? "" : " disabled") + ">Discard my changes</button></section></div>" +
      '<p class="zt-msg" role="status"></p></div>';
    var msg = function (t, bad) { var m = d.querySelector(".zt-msg"); m.textContent = t; m.className = "zt-msg" + (bad ? " zt-bad" : ""); };
    d.addEventListener("click", function (e) {
      if (e.target.closest("[data-x]") || e.target === d) d.close();
      var a = e.target.closest("[data-act]");
      if (!a) return;
      if (a.getAttribute("data-act") === "out") download("zeal-tracker-changes-" + now().slice(0, 10) + ".json", JSON.stringify(changeset(), null, 1));
      if (a.getAttribute("data-act") === "forget" && window.confirm("Discard the " + n + " changes made here?")) { ST = { changes: [], next: -1, snapshot: ST.snapshot }; save(); d.close(); if (T) T.reload(); }
    });
    d.querySelector('[data-act="in"]').addEventListener("change", function (e) {
      var f = e.target.files && e.target.files[0];
      if (!f) return;
      f.text().then(function (txt) {
        var newer = JSON.parse(txt);
        if (!newer || newer.format !== "zeal-tracker/1") throw new Error("Not the host's tracker for the offline page (Tracker \u203a Export \u203a For the offline page).");
        var cards = mergeCards(newer);
        d.close();
        if (!cards.length) { takeIn(newer, {}, []); if (T) T.reload(); return; }
        window.zealSync.cards(cards, { title: "Take in the host's tracker", a: "Yours (offline)", b: "The host's", apply: "Take it in" }).then(function (choices) {
          if (!choices) return;
          takeIn(newer, choices, cards);
          if (T) T.reload();
        });
      }).catch(function (err) { msg(err.message || String(err), true); });
    });
    d.addEventListener("close", function () { d.remove(); });
    doc.body.appendChild(d);
    d.showModal();
    void team;
  }

  doc.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest('[data-act="tracker-sync"]');
    if (b) { e.preventDefault(); syncDialog(); }
  });

  window.ZealLocal = { handles: handles, request: request, sync: syncDialog, changeset: changeset, snapshot: function () { return SNAP; },
    changes: function () { return ST.changes.slice(); }, reset: function () { ST = { changes: [], next: -1, snapshot: null }; save(); } };
})();
