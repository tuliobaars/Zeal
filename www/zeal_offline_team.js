/* SPDX-License-Identifier: MIT
 * The team's tracker in the offline page (index.html): no host, no accounts.
 *
 * `python -m zeal offline` puts a copy of the host's tracker in the page
 * (read from its database: columns, rows, the team's names and roles, the
 * status history; no e-mail, no password). Here that copy answers the
 * tracker's and the dashboard's requests (window.Zeal.get / post route
 * /api/tracker..., /api/dashboard, /api/session and /api/presence to it),
 * and what you change is kept in this browser as a list of changes:
 *
 *   cell     {row, col, base (the copy's value), value}
 *   row      a row added here ({tmp, data}; its edits change its data)
 *   delete   a row of the copy deleted ({row, base: its data})
 *
 * Your changes leave as a file (Save my changes: the host's Tracker > Sync
 * brings them in, a card per change); the host's newer copy comes in as a
 * file (Load the host's copy): your changes are set on it, a card per change
 * it changed too (A yours, B the host's). The host checks every change
 * against your role when it applies it: here nothing is refused but the
 * columns (they change on the host).
 */
(function () {
  "use strict";
  var boot = window.ZealOfflineBoot || {};
  var SNAP = boot.tracker || null;
  var KEY = "zeal:tracker:" + (SNAP && SNAP.instance || "local");
  var TRUE = ["yes", "y", "true", "1", "x", "\u2713", "\u2714", "done", "oui", "ja", "sim", "si"];
  var FALSE = ["no", "n", "false", "0", "-", "non", "nein", "nao", "n\u00e3o"];
  var MONTHS = { jan: 1, feb: 2, mar: 3, apr: 4, may: 5, jun: 6, jul: 7, aug: 8, sep: 9, oct: 10, nov: 11, dec: 12 };

  function now() { return new Date().toISOString().replace(/\.\d+Z$/, "+00:00"); }
  function clone(x) { return JSON.parse(JSON.stringify(x)); }
  function local() {
    var j = null;
    try { j = JSON.parse(localStorage.getItem(KEY) || "null"); } catch (e) { j = null; }
    if (!j || (SNAP && j.base_rev !== undefined && j.instance !== SNAP.instance)) j = null;
    return j || { instance: SNAP && SNAP.instance, base_rev: SNAP ? SNAP.rev : 0, base: null, me: "", changes: [], seq: 0 };
  }
  function save(st) { try { localStorage.setItem(KEY, JSON.stringify(st)); } catch (e) { /* a full storage: the changes stay in the page */ } }
  function base(st) { return st.base || SNAP || { columns: [], rows: [], users: [], rev: 0, status_history: [] }; }

  /* ---- values read into their column's type (zeal/tracker.py normalize(), the same rules) ---------- */
  function ymd(y, m, d) {
    var dt = new Date(Date.UTC(y, m - 1, d));
    return dt.getUTCFullYear() === y && dt.getUTCMonth() === m - 1 && dt.getUTCDate() === d ? dt.toISOString().slice(0, 10) : null;
  }
  function parseDate(v) {
    var t = String(v === null || v === undefined ? "" : v).trim(), m;
    if (!t) return null;
    if ((m = /^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[T ].*)?$/.exec(t))) return ymd(+m[1], +m[2], +m[3]);
    if ((m = /^(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})$/.exec(t))) {
      var a = +m[1], b = +m[2], y = +m[3]; y = y < 100 ? y + 2000 : y;
      if (a > 12 && b <= 12) return ymd(y, b, a);
      if (b > 12 && a <= 12) return ymd(y, a, b);
      return ymd(y, b, a);
    }
    if ((m = /^(\d{1,2})[ -]([A-Za-z]{3,9})\.?[ ,\-]*(\d{2,4})$/.exec(t)) && MONTHS[m[2].slice(0, 3).toLowerCase()]) { var yy = +m[3]; return ymd(yy < 100 ? yy + 2000 : yy, MONTHS[m[2].slice(0, 3).toLowerCase()], +m[1]); }
    if ((m = /^([A-Za-z]{3,9})\.? (\d{1,2}),? (\d{4})$/.exec(t)) && MONTHS[m[1].slice(0, 3).toLowerCase()]) return ymd(+m[3], MONTHS[m[1].slice(0, 3).toLowerCase()], +m[2]);
    if (/^\d{4,5}(\.0+)?$/.test(t)) { var n = Math.floor(+t); if (n > 20000 && n < 80000) return new Date(Date.UTC(1899, 11, 30) + n * 864e5).toISOString().slice(0, 10); }
    return null;
  }
  function parseNumber(v) {
    if (typeof v === "number") return v;
    var t = String(v === null || v === undefined ? "" : v).trim().replace(/[\u00a0 ]/g, "");
    if (!t) return null;
    if (/^-?\d{1,3}(\.\d{3})+,\d+$/.test(t)) t = t.replace(/\./g, "").replace(",", ".");
    else if (/^-?\d{1,3}(,\d{3})+(\.\d+)?$/.test(t)) t = t.replace(/,/g, "");
    else if (/^-?\d+,\d+$/.test(t)) t = t.replace(",", ".");
    var pct = /%$/.test(t);
    if (pct) t = t.slice(0, -1);
    if (!/^-?\d+(\.\d+)?([eE][-+]?\d+)?$/.test(t)) return null;
    var x = +t;
    return pct ? x / 100 : x;
  }
  function normalize(col, value, users) {
    if (value === null || value === undefined) return [null, null];
    if (typeof value === "string") value = value.trim();
    if (value === "") return [null, null];
    var t = col.type, low = String(value).toLowerCase();
    if (t === "number") { var x = parseNumber(value); return x !== null ? [x, null] : [String(value), "not a number: " + value]; }
    if (t === "date") { var d = parseDate(value); return d ? [d, null] : [String(value), "not a date: " + value]; }
    if (t === "check") { if (value === true || TRUE.indexOf(low.trim()) >= 0) return [true, null]; if (value === false || FALSE.indexOf(low.trim()) >= 0) return [false, null]; return [String(value), "not yes or no: " + value]; }
    if (t === "select") { var o = (col.options || []).filter(function (x) { return x.value.toLowerCase() === low; })[0]; return o ? [o.value, null] : [String(value), "not an option of " + col.label + ": " + value]; }
    if (t === "user") { var u = users.filter(function (x) { return [x.username, x.name || "", x.email || ""].some(function (y) { return y.toLowerCase() === low; }); })[0]; return u ? [u.username, null] : [String(value), "no such user: " + value]; }
    if (t === "link") return /^(https?:\/\/|mailto:|\/)/.test(String(value)) ? [String(value), null] : [String(value), "not an address: " + value];
    if (t === "output") { var s = String(value).trim(); return [/^[A-Za-z0-9_]+$/.test(s) ? s.toUpperCase() : s, null]; }
    return [String(value).slice(0, 10000), null];
  }

  /* ---- the copy with your changes on it ------------------------------------------------------------- */
  function view(st) {
    var b = base(st);
    var rows = clone(b.rows), byId = {};
    rows.forEach(function (r) { byId[r.id] = r; });
    var problems = {};
    st.changes.forEach(function (c) {
      if (c.kind === "cell" && byId[c.row]) {
        var r = byId[c.row];
        if (c.value === null || c.value === undefined) delete r.data[c.col]; else r.data[c.col] = c.value;
        r.updated = c.at; r.updated_by = c.by; r.offline = true;
        if (c.problem) (problems[r.id] = problems[r.id] || {})[c.col] = c.problem;
      } else if (c.kind === "row") {
        var nr = { id: c.tmp, position: c.position || (rows.length ? rows[rows.length - 1].position + 1 : 1), data: clone(c.data), created: c.at, created_by: c.by, updated: c.at, updated_by: c.by, rev: 0, deleted: false, offline: true };
        rows.push(nr); byId[nr.id] = nr;
      } else if (c.kind === "delete" && byId[c.row]) {
        byId[c.row].deleted = true;
      }
    });
    rows = rows.filter(function (r) { return !r.deleted; });
    rows.sort(function (a, b2) { return a.position - b2.position || a.id - b2.id; });
    return { columns: b.columns, rows: rows, byId: byId, users: b.users || [], problems: problems };
  }
  function me(st) {
    var b = base(st);
    var u = (b.users || []).filter(function (x) { return x.username === st.me; })[0];
    return u ? { id: 0, username: u.username, name: u.name || u.username, role: u.role, role_label: "offline", must_change: false }
      : { id: 0, username: "offline", name: "You (offline)", role: "lead", role_label: "offline", must_change: false };
  }
  function can() { return { cells: true, any: true, rows: true, columns: false }; }
  function snapshotAnswer() {
    var st = local(), v = view(st);
    return { columns: v.columns, rows: v.rows, users: v.users.map(function (u) { return { username: u.username, name: u.name, email: "", role: u.role, active: u.active !== false }; }),
      me: me(st), can: can(), rev: (base(st).rev || 0), problems: v.problems,
      offline: { instance: base(st).instance, base_rev: base(st).rev || 0, exported: base(st).exported, changes: st.changes.length, me: st.me } };
  }
  function setCells(cells) {
    var st = local(), v = view(st), b = base(st), touched = {}, probs = [];
    var cols = {}; v.columns.forEach(function (c) { cols[c.key] = c; });
    var baseRows = {}; b.rows.forEach(function (r) { baseRows[r.id] = r; });
    cells.forEach(function (ch) {
      var c = cols[ch.col], r = v.byId[ch.row];
      if (!c || !r || r.deleted) return;
      var n = normalize(c, ch.value, v.users);
      if (n[1]) probs.push({ row: r.id, col: c.key, problem: n[1] });
      var by = me(st).username, at = now();
      if (r.id < 0) {  // a row added here: its data changes
        st.changes.forEach(function (x) { if (x.kind === "row" && x.tmp === r.id) { if (n[0] === null) delete x.data[c.key]; else x.data[c.key] = n[0]; x.at = at; } });
      } else {
        var baseVal = baseRows[r.id] ? baseRows[r.id].data[c.key] : null;
        st.changes = st.changes.filter(function (x) { return !(x.kind === "cell" && x.row === r.id && x.col === c.key); });
        var same = JSON.stringify(baseVal === undefined ? null : baseVal) === JSON.stringify(n[0]);
        if (!same) { st.seq += 1; st.changes.push({ id: "c" + st.seq, kind: "cell", row: r.id, col: c.key, base: baseVal === undefined ? null : baseVal, value: n[0], at: at, by: by, problem: n[1] || undefined }); }
      }
      touched[r.id] = true;
    });
    save(st);
    var v2 = view(st);
    return { rev: b.rev || 0, rows: Object.keys(touched).map(function (k) { return v2.byId[k]; }).filter(Boolean), conflicts: [], refused: [], problems: probs };
  }
  function addRows(items, after) {
    var st = local(), v = view(st), out = [], probs = [];
    var cols = {}; v.columns.forEach(function (c) { cols[c.key] = c; });
    var pos = v.rows.length ? v.rows[v.rows.length - 1].position + 1 : 1;
    if (after !== undefined && after !== null && v.byId[after]) {
      var i = v.rows.findIndex(function (r) { return r.id === after; });
      var nxt = v.rows[i + 1];
      pos = nxt ? (v.byId[after].position + nxt.position) / 2 : v.byId[after].position + 1;
    }
    (items || [{}]).forEach(function (d, k) {
      var data = {};
      Object.keys(d || {}).forEach(function (key) { if (cols[key]) { var n = normalize(cols[key], d[key], v.users); if (n[0] !== null) data[key] = n[0]; if (n[1]) probs.push({ index: k, col: key, problem: n[1] }); } });
      st.seq += 1;
      var tmp = -st.seq;
      st.changes.push({ id: "c" + st.seq, kind: "row", tmp: tmp, data: data, position: pos + k * 0.001, at: now(), by: me(st).username });
      out.push(tmp);
    });
    save(st);
    var v2 = view(st);
    return { rev: base(st).rev || 0, rows: out.map(function (id) { return v2.byId[id]; }), problems: probs };
  }
  function deleteRows(ids) {
    var st = local(), b = base(st), gone = [];
    var baseRows = {}; b.rows.forEach(function (r) { baseRows[r.id] = r; });
    ids.forEach(function (id) {
      if (id < 0) { st.changes = st.changes.filter(function (x) { return !(x.kind === "row" && x.tmp === id); }); gone.push({ id: id, deleted: true }); return; }
      if (!baseRows[id]) return;
      st.seq += 1;
      st.changes.push({ id: "c" + st.seq, kind: "delete", row: id, base: baseRows[id].data, at: now(), by: me(st).username });
      gone.push({ id: id, deleted: true });
    });
    save(st);
    return { rev: b.rev || 0, rows: gone };
  }
  function restoreRows(ids) {
    var st = local();
    st.changes = st.changes.filter(function (x) { return !(x.kind === "delete" && ids.indexOf(x.row) >= 0); });
    save(st);
    var v = view(st);
    return { rev: base(st).rev || 0, rows: ids.map(function (i) { return v.byId[i]; }).filter(Boolean) };
  }

  /* ---- the dashboard (zeal/tracker.py dashboard(), the same counts) ------------------------------------ */
  function dashboard() {
    var st = local(), v = view(st), cols = {};
    v.columns.forEach(function (c) { cols[c.key] = c; });
    var rs = v.rows;
    var done = {}; ((cols.status || {}).options || []).forEach(function (o) { if (o.done) done[o.value] = 1; });
    var isDone = function (r) { return !!done[r.data.status]; };
    // the day here (as the host's date.today()), not UTC's
    var day = function (plus) { var d = new Date(Date.now() + plus * 864e5); return d.getFullYear() + "-" + ("0" + (d.getMonth() + 1)).slice(-2) + "-" + ("0" + d.getDate()).slice(-2); };
    var today = day(0), week = day(7);
    var dueOf = function (r) { return cols.due ? parseDate(r.data.due) : null; };
    var brief = function (r) { return { id: r.id, title: r.data.title || "", due: dueOf(r), status: r.data.status, fl: r.data.fl, sl: r.data.sl, type: r.data.type }; };
    var countBy = function (key) {
      var c = cols[key]; if (!c) return null;
      var order = c.type === "select" ? c.options.map(function (o) { return o.value; }) : [];
      var counts = {};
      rs.forEach(function (r) { var x = r.data[key]; x = x === null || x === undefined || x === "" ? "(empty)" : x; counts[x] = (counts[x] || 0) + 1; });
      var keys = order.filter(function (o) { return counts[o]; }).concat(Object.keys(counts).filter(function (k) { return order.indexOf(k) < 0 && k !== "(empty)"; }).sort()).concat(counts["(empty)"] ? ["(empty)"] : []);
      var colors = {}; (c.options || []).forEach(function (o) { colors[o.value] = o.color || ""; });
      return { key: key, label: c.label, items: keys.map(function (k) { return { value: k, n: counts[k], color: colors[k] || "" }; }) };
    };
    var late = rs.filter(function (r) { return !isDone(r) && dueOf(r) && dueOf(r) < today; }).sort(function (a, b) { return dueOf(a) < dueOf(b) ? -1 : 1; });
    var wk = rs.filter(function (r) { return !isDone(r) && dueOf(r) && dueOf(r) >= today && dueOf(r) <= week; }).sort(function (a, b) { return dueOf(a) < dueOf(b) ? -1 : 1; });
    var wq = rs.filter(function (r) { return ["ready for qc", "in qc"].indexOf(String(r.data.status || "").toLowerCase()) >= 0; });
    var userCols = v.columns.filter(function (c) { return c.type === "user"; });
    var statusOrder = ((cols.status || {}).options || []).map(function (o) { return o.value; });
    var people = {};
    rs.forEach(function (r) { userCols.forEach(function (c) { if (r.data[c.key]) people[r.data[c.key]] = 1; }); });
    var load = Object.keys(people).sort().map(function (p) {
      var e = { user: p, by: {} };
      userCols.forEach(function (c) {
        var mine = rs.filter(function (r) { return r.data[c.key] === p; }), status = {};
        statusOrder.forEach(function (s) { var n = mine.filter(function (r) { return r.data.status === s; }).length; if (n) status[s] = n; });
        e.by[c.key] = { total: mine.length, open: mine.filter(function (r) { return !isDone(r); }).length, status: status };
      });
      return e;
    });
    var byDay = {};
    (base(st).status_history || []).slice().reverse().forEach(function (h2) { if (done[h2["new"]] && !done[h2.old]) { var d = h2.at.slice(0, 10); byDay[d] = (byDay[d] || 0) + 1; } });
    st.changes.forEach(function (c) { if (c.kind === "cell" && c.col === "status" && done[c.value] && !done[c.base]) { var d = c.at.slice(0, 10); byDay[d] = (byDay[d] || 0) + 1; } });
    var total = 0, progress = Object.keys(byDay).sort().map(function (d) { total += byDay[d]; return { day: d, done: byDay[d], cumulative: total }; });
    var matrix = null;
    if (cols.risk && cols.priority) {
      var rv = cols.risk.options.map(function (o) { return o.value; }), pv = cols.priority.options.map(function (o) { return o.value; });
      matrix = { rows: rv, cols: pv, cells: rv.map(function (a) { return pv.map(function (b) { return rs.filter(function (r) { return r.data.risk === a && r.data.priority === b && !isDone(r); }).length; }); }) };
    }
    var meU = me(st).username;
    var n = rs.length, nd = rs.filter(isDone).length;
    var by = {}; ["status", "type", "qc", "priority", "risk"].forEach(function (k) { if (cols[k]) by[k] = countBy(k); });
    return { total: n, done: nd, percent: n ? Math.round(1000 * nd / n) / 10 : 0, open: n - nd, late: late.map(brief), week: wk.map(brief), waiting_qc: wq.map(brief),
      mine: rs.filter(function (r) { return userCols.some(function (c) { return r.data[c.key] === meU; }) && !isDone(r); }).map(brief),
      risks_open: rs.filter(function (r) { return r.data.type === "Risk" && !isDone(r); }).length, by: by, load: load, progress: progress, matrix: matrix, today: today,
      groupable: v.columns.filter(function (c) { return ["select", "user", "check", "output"].indexOf(c.type) >= 0; }).map(function (c) { return { key: c.key, label: c.label }; }) };
  }

  /* ---- the host's newer copy: your changes set on it, a card each that it changed too ------------------- */
  function rebase(snap, choices, dry) {
    if (!snap || snap.kind !== "zeal-tracker" || !Array.isArray(snap.rows)) throw new Error("Not a copy of the tracker (the host's Tracker > Sync > A copy for the offline page)");
    var st = local(), b = base(st);
    var nowRows = {}; snap.rows.forEach(function (r) { nowRows[r.id] = r; });
    var cols = {}; snap.columns.forEach(function (c) { cols[c.key] = c; });
    var cards = st.changes.map(function (c) {
      var card = { id: c.id, kind: c.kind, a_by: c.by, a_at: c.at };
      if (c.kind === "row") return Object.assign(card, { status: "new", title: c.data.title || "(a new row)", a: c.data, b: null });
      var r = nowRows[c.row];
      card.title = r ? (r.data.title || "Row " + c.row) : "Row " + c.row;
      if (!r) return Object.assign(card, { status: "gone", a: c.value, b: null });
      if (c.kind === "delete") return Object.assign(card, { status: JSON.stringify(r.data) === JSON.stringify(c.base) ? "clean" : "conflict", a: "(deleted)", b: r.data, b_by: r.updated_by, b_at: r.updated });
      var theirs = r.data[c.col] === undefined ? null : r.data[c.col];
      card.column = cols[c.col] ? cols[c.col].label : c.col;
      Object.assign(card, { a: c.value, b: theirs, base: c.base, b_by: r.updated_by, b_at: r.updated });
      card.status = JSON.stringify(theirs) === JSON.stringify(c.value) ? "same" : JSON.stringify(theirs) === JSON.stringify(c.base) ? "clean" : "conflict";
      return card;
    });
    if (dry) return { cards: cards, rev: snap.rev, base_rev: b.rev };
    choices = choices || {};
    var kept = [];
    cards.forEach(function (card, i) {
      var pick = choices[card.id] || (card.status === "clean" || card.status === "new" ? "A" : "B");
      var c = st.changes[i];
      if (card.status === "same" || card.status === "gone" || pick !== "A") return;
      if (c.kind === "cell") c.base = card.b;   // set on the new copy: its base is the host's value now
      if (c.kind === "delete") c.base = nowRows[c.row].data;
      kept.push(c);
    });
    st.changes = kept;
    st.base = snap;
    st.base_rev = snap.rev;
    save(st);
    return { kept: kept.length, dropped: cards.length - kept.length };
  }
  function changesFile() {
    var st = local(), b = base(st), u = me(st);
    return { kind: "zeal-tracker-changes", version: 1, instance: b.instance, base_rev: b.rev || 0, made: now(), by: { username: u.username, name: u.name },
      changes: st.changes.map(function (c) { var o = clone(c); delete o.problem; if (o.kind === "row") { delete o.position; } return o; }) };
  }

  /* ---- the requests the pages make ------------------------------------------------------------------- */
  function handles(path) { return /^\/api\/(tracker|dashboard|session|presence|offline)/.test(path); }
  function answer(method, path, body) {
    var q = {}, p = path.split("?");
    (p[1] || "").split("&").forEach(function (kv) { if (kv) { var x = kv.split("="); q[decodeURIComponent(x[0])] = decodeURIComponent(x[1] || ""); } });
    path = p[0];
    body = body || {};
    if (path === "/api/session") { var st0 = local(); return { user: me(st0), accounts: (base(st0).users || []).length, access: "offline", setup: false, local: true, can: ["read", "cells.any", "rows"] }; }
    if (path === "/api/presence") return { here: [], online: [] };
    if (path === "/api/tracker" && method === "GET") return snapshotAnswer();
    if (path === "/api/tracker/changes") return { rev: base(local()).rev || 0, rows: [], columns: null };
    if (path === "/api/tracker/history") {
      var rid = +q.row;
      return { history: local().changes.filter(function (c) { return c.row === rid || c.tmp === rid; }).reverse().map(function (c) {
        return { at: c.at, user: c.by + " (offline)", row_id: rid, col: c.col || "", action: c.kind === "cell" ? "set" : c.kind === "row" ? "add" : "delete", old: c.base === undefined ? null : c.base, "new": c.kind === "cell" ? c.value : c.kind === "row" ? c.data : null };
      }) };
    }
    if (path === "/api/dashboard") return dashboard();
    if (path === "/api/offline/changes") return changesFile();
    if (path === "/api/offline/me") { var st1 = local(); st1.me = String(body.username || ""); save(st1); return { ok: true }; }
    if (path === "/api/offline/discard") { var st2 = local(); st2.changes = []; save(st2); return { ok: true }; }
    if (path === "/api/offline/rebase") return rebase(body.snapshot, body.choices, !!body.dry);
    if (method === "POST" && path === "/api/tracker/cells") return setCells(body.cells || []);
    if (method === "POST" && path === "/api/tracker/rows") {
      var a = body.action || "add";
      if (a === "add") return addRows(body.rows || [{}], body.after);
      if (a === "delete") return deleteRows(body.ids || []);
      if (a === "restore") return restoreRows(body.ids || []);
      throw Object.assign(new Error(a === "deliverables" ? "The deliverables are added on the host" : "Rows are moved on the host"), { status: 400 });
    }
    if (path.indexOf("/api/tracker/columns") === 0) throw Object.assign(new Error("Columns change on the host (a lead or an administrator)"), { status: 400 });
    if (path.indexOf("/api/tracker/import") === 0) throw Object.assign(new Error("Imports happen on the host; here, paste cells over the grid (without a header row)"), { status: 400 });
    if (path.indexOf("/api/tracker/export") === 0 || path.indexOf("/api/tracker/snapshot") === 0 || path.indexOf("/api/tracker/sync") === 0)
      throw Object.assign(new Error("On the host: this page is an offline copy (Save my changes, then the host's Sync)"), { status: 400 });
    throw Object.assign(new Error("not in the offline page: " + path), { status: 404 });
  }
  function call(method, path, body) {
    return new Promise(function (resolve) { resolve(answer(method, path, body)); });
  }
  window.ZealOfflineTeam = { handles: handles, call: call, normalize: normalize, parseDate: parseDate, parseNumber: parseNumber, dashboard: dashboard, snapshot: SNAP, key: KEY };
})();
