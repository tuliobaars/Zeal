/* SPDX-License-Identifier: MIT
 * The study tracker (zeal/tracker.py): a spreadsheet the team shares.
 *
 *   cells     click to select, type or Enter (F2, double-click) to edit,
 *             Tab / arrows to move, Shift to select a range, Delete to
 *             clear; Ctrl/Cmd+C copies the range (for a spreadsheet),
 *             Ctrl/Cmd+V pastes one (from Excel, Google Sheets, LibreOffice,
 *             a CSV): over the cells, new rows below; a pasted table with
 *             its header row is imported by its column names (new columns
 *             for those the tracker lacks); Ctrl/Cmd+Z undoes
 *   columns   a lead or an administrator adds, renames, retypes (text,
 *             number, date, select, user, yes/no, link, output), moves,
 *             widens and deletes them; a select's options have a colour,
 *             and may mean "done"
 *   rows      added, inserted, duplicated, deleted (and restored), their
 *             history (who changed what, when)
 *   views     search, "mine", filters by value, sorting; CSV / Excel out,
 *             a CSV or Excel file in
 *   together  the page asks the host for the changes every few seconds;
 *             who else has the tracker open is shown (their initials on top,
 *             an outline in their colour on the cell they are on, a pencil
 *             when they are editing it); a cell someone changed since you
 *             read it is not overwritten: a card shows yours (A) and theirs
 *             (B), keep either (both are in the row's history)
 *   offline   the offline page (index.html) carries a copy of the tracker
 *             (python -m zeal offline reads the host's database): edit it
 *             there, save your changes as a file, bring them in on the host
 *             (Sync): a card per change, A (the copy's) or B (the host's);
 *             a newer copy of the host's loaded into the offline page asks
 *             the same of your changes
 */
(function () {
  "use strict";
  var doc = document;
  var Z = function () { return window.Zeal; };
  function $(s, c) { return (c || doc).querySelector(s); }
  function $$(s, c) { return Array.prototype.slice.call((c || doc).querySelectorAll(s)); }
  function esc(s) { return String(s === null || s === undefined ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function h(tag, attrs, kids) {
    var el = doc.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) return;
      if (k === "class") el.className = v; else if (k === "text") el.textContent = v; else if (k === "html") el.innerHTML = v;
      else if (k.slice(0, 2) === "on") el.addEventListener(k.slice(2), v); else el.setAttribute(k, v === true ? "" : v);
    });
    (kids || []).forEach(function (c) { if (c) el.appendChild(typeof c === "string" ? doc.createTextNode(c) : c); });
    return el;
  }
  function icon(n, s) { return Z() && Z().icon ? Z().icon(n, s || 14) : ""; }
  function toast(t) { var el = h("div", { class: "za-toast", role: "status", text: t }); doc.body.appendChild(el); setTimeout(function () { el.remove(); }, 2600); }
  var TYPE_LABELS = { text: "Text", number: "Number", date: "Date", select: "Choice", user: "Person", check: "Yes / no", link: "Link", output: "Output (template)" };
  var TYPE_ICONS = { text: "T", number: "#", date: "\u25f7", select: "\u25be", user: "@", check: "\u2713", link: "\u2197", output: "\u25a6" };
  var COLORS = ["teal", "mint", "violet", "crimson", "grey"];

  var S = { cols: [], rows: [], byId: {}, users: [], me: null, can: {}, rev: 0, problems: {}, view: [], sort: null, q: "", mine: false,
    filters: {}, sel: null, edit: null, undo: [], busy: false, poll: 0, root: null,
    tab: Math.random().toString(36).slice(2, 10), peers: [], online: [], offline: null };
  var PEER_COLORS = ["var(--zl-teal-600)", "var(--zl-violet-600)", "var(--zl-crimson-600)", "var(--zl-mint-700)", "var(--zl-teal-800)",
    "var(--zl-violet-800)", "var(--zl-crimson-800)", "var(--zl-mint-900)"];
  function peerColor(name) { var hsh = 0; for (var i = 0; i < name.length; i++) hsh = (hsh * 31 + name.charCodeAt(i)) >>> 0; return PEER_COLORS[hsh % PEER_COLORS.length]; }

  /* ---- data ---------------------------------------------------------------------------------- */
  function load() {
    return Z().get("/api/tracker").then(function (d) {
      S.cols = d.columns; S.rows = d.rows; S.users = d.users; S.me = d.me; S.can = d.can; S.rev = d.rev; S.problems = d.problems || {};
      S.offline = d.offline || null;
      index();
    });
  }
  function index() { S.byId = {}; S.rows.forEach(function (r) { S.byId[r.id] = r; }); }
  function col(key) { return S.cols.filter(function (c) { return c.key === key; })[0]; }
  function merge(rows) {
    (rows || []).forEach(function (r) {
      if (!r) return;
      var k = S.rows.findIndex(function (x) { return x.id === r.id; });
      if (r.deleted) { if (k >= 0) S.rows.splice(k, 1); return; }
      if (k >= 0) S.rows[k] = r; else S.rows.push(r);
    });
    S.rows.sort(function (a, b) { return a.position - b.position || a.id - b.id; });
    index();
  }
  function sync() {
    if (S.busy || doc.hidden) return;
    Z().get("/api/tracker/changes?since=" + S.rev).then(function (d) {
      if (d.rev === S.rev) { paintSync(true); return; }
      var editing = S.edit;
      if (d.columns) S.cols = d.columns;
      merge(d.rows);
      S.rev = d.rev;
      render(!editing);
      paintSync(true, d.rows.length);
    }).catch(function () { paintSync(false); });
  }
  function paintSync(ok, n) {
    var el = $(".zt-sync", S.root);
    if (!el) return;
    el.className = "zt-sync" + (ok ? "" : " zt-sync-off");
    el.innerHTML = '<i></i>' + (ok ? "Live" + (n ? " \u00b7 " + n + " change" + (n > 1 ? "s" : "") + " from the team" : "") : "Offline: changes wait");
  }
  function post(path, body) {
    S.busy = true;
    // the answer's revision is not taken as ours: the team's changes in between come with the next sync
    return Z().post(path, body).then(function (r) { S.busy = false; return r; },
      function (e) { S.busy = false; toast(e.message); throw e; });
  }

  /* ---- which rows are shown ------------------------------------------------------------------ */
  function text(v) { return v === null || v === undefined ? "" : typeof v === "boolean" ? (v ? "yes" : "no") : String(v); }
  function userName(u) { var x = S.users.filter(function (y) { return y.username === u; })[0]; return x ? x.name || x.username : u; }
  function isDone(r) { var c = col("status"); return !!(c && c.options.some(function (o) { return o.done && o.value === r.data.status; })); }
  function mine(r) { var me = S.me && S.me.username; return !!me && S.cols.some(function (c) { return c.type === "user" && r.data[c.key] === me; }); }
  function view() {
    var q = S.q.trim().toLowerCase();
    var out = S.rows.filter(function (r) {
      if (S.mine && !mine(r)) return false;
      for (var k in S.filters) { if (S.filters[k] && S.filters[k].length && S.filters[k].indexOf(text(r.data[k])) < 0) return false; }
      if (!q) return true;
      return S.cols.some(function (c) { var v = r.data[c.key]; return v !== undefined && (text(v).toLowerCase().indexOf(q) >= 0 || (c.type === "user" && userName(v).toLowerCase().indexOf(q) >= 0)); }) || String(r.id) === q;
    });
    if (S.sort) {
      var c = col(S.sort.key), dir = S.sort.dir;
      var order = c && c.type === "select" ? c.options.map(function (o) { return o.value; }) : null;
      out.sort(function (a, b) {
        var x = a.data[S.sort.key], y = b.data[S.sort.key];
        if (x === undefined || x === null) return 1;
        if (y === undefined || y === null) return -1;
        if (order) { x = order.indexOf(x); y = order.indexOf(y); }
        return (x < y ? -1 : x > y ? 1 : 0) * dir;
      });
    }
    S.view = out;
    return out;
  }

  /* ---- drawing ------------------------------------------------------------------------------- */
  function build() {
    var root = S.root;
    root.innerHTML = "";
    var canCols = S.can.columns, canRows = S.can.rows;
    root.appendChild(h("div", { class: "zt-tbar" }, [
      h("div", { class: "zt-title" }, [h("h1", { text: "Tracker" }), S.offline ? h("span", { class: "zt-sync zt-sync-off", html: "<i></i>Offline copy" }) : h("span", { class: "zt-sync", html: "<i></i>Live" }),
        h("span", { class: "zt-here", "aria-live": "polite" })]),
      h("input", { type: "search", class: "zl-input zt-search", placeholder: "Search every cell", "aria-label": "Search the tracker", oninput: function (e) { S.q = e.target.value; render(); } }),
      h("label", { class: "zt-mine" }, [h("input", { type: "checkbox", onchange: function (e) { S.mine = e.target.checked; render(); } }), " Mine"]),
      h("span", { class: "zt-filters" }),
      h("span", { class: "zt-grow" }),
      canRows ? h("button", { type: "button", class: "zl-btn zl-btn-primary", "data-act": "add-row", html: icon("plus") + "<span>Row</span>", title: "Add a row at the end (or Insert below, on a row's menu)" }) : null,
      canCols ? h("button", { type: "button", class: "zl-btn zl-btn-teal", "data-act": "add-col", html: icon("plus") + "<span>Column</span>", title: "Add a column: any name, any type" }) : null,
      canRows && !S.offline ? h("button", { type: "button", class: "zl-btn zl-btn-teal", "data-act": "deliverables", html: icon("template") + "<span>Deliverables</span>", title: "Add the study's usual deliverables (ADSL, ADAE and the analyses of the Modules menu) the tracker does not have yet" }) : null,
      S.can.cells && !S.offline ? h("button", { type: "button", class: "zl-btn zl-btn-teal", "data-act": "import", html: icon("download") + "<span>Import</span>", title: "Paste a spreadsheet's cells, or open a CSV or Excel file" }) : null,
      !S.offline ? h("div", { class: "zl-menu zt-export" }, [
        h("button", { type: "button", class: "zl-btn zl-btn-violet", "data-act": "export", html: icon("file") + "<span>Export</span>", title: "Export: CSV, or Excel with the history" })
      ]) : null,
      !S.offline ? h("button", { type: "button", class: "zl-btn zl-btn-teal", "data-act": "sync", html: icon("redo") + "<span>Sync</span>", title: "A copy for the offline page; bring an offline copy's changes in, change by change" }) : null,
      h("a", { class: "zl-btn zl-btn-violet", href: Z().href ? Z().href("dashboard") : "/dashboard", html: icon("dashboard") + "<span>Dashboard</span>", title: "The dashboard: the tracker in charts" })
    ]));
    if (S.offline) root.appendChild(offlineBar());
    var wrap = h("div", { class: "zt-grid-wrap", tabindex: "0", role: "grid", "aria-label": "The tracker: arrows to move, Enter to edit, Ctrl+V to paste from a spreadsheet" });
    root.appendChild(wrap);
    root.appendChild(h("div", { class: "zt-foot" }, [h("span", { class: "zt-count" }), h("span", { class: "zt-grow" }),
      h("span", { class: "zt-muted", html: S.can.cells ? "Paste from a spreadsheet with <kbd>Ctrl</kbd>+<kbd>V</kbd> (a header row: columns by name) \u00b7 <kbd>Enter</kbd> edit \u00b7 <kbd>Ctrl</kbd>+<kbd>Z</kbd> undo" :
        "Read only: your role cannot change the tracker" })]));
    S.grid = wrap;
    bind();
  }
  function cellHtml(c, r) {
    var v = r.data[c.key];
    var prob = S.problems[r.id] && S.problems[r.id][c.key];
    if (v === undefined || v === null || v === "") return "";
    if (c.type === "select") {
      var o = c.options.filter(function (x) { return x.value === v; })[0];
      return '<span class="zt-pill zt-c-' + esc((o && o.color) || "none") + (o ? "" : " zt-pill-x") + '">' + esc(v) + "</span>";
    }
    if (c.type === "user") {
      var known = S.users.some(function (u) { return u.username === v; });
      var nm = userName(v);
      return '<span class="zt-user' + (known ? "" : " zt-user-x") + '"><span class="zl-avatar zl-avatar-sm">' + esc(initials(nm)) + "</span>" + esc(nm) + "</span>";
    }
    if (c.type === "check") return v === true ? '<span class="zt-tick">\u2713</span>' : v === false ? '<span class="zt-muted">no</span>' : esc(v);
    if (c.type === "date") {
      var late = !prob && c.key === "due" && /^\d{4}-\d\d-\d\d$/.test(v) && v < new Date().toISOString().slice(0, 10) && !isDone(r);
      return '<span class="' + (late ? "zt-late" : "") + '">' + esc(v) + "</span>";
    }
    if (c.type === "output" && /^[A-Z0-9_]+$/.test(v)) return '<a class="zt-out" href="' + esc(Z().href ? Z().href("canvas?template=" + v) : "/canvas?template=" + v) + '" title="Open ' + esc(v) + ' on the canvas">' + esc(v) + "</a>";
    if (c.type === "link" && /^(https?:|mailto:|\/)/.test(v)) return '<a href="' + esc(v) + '" target="_blank" rel="noopener">' + esc(v) + "</a>";
    return esc(text(v));
  }
  function initials(n) { var p = String(n || "?").trim().split(/\s+/); return ((p[0] || "?").charAt(0) + (p.length > 1 ? p[p.length - 1].charAt(0) : "")).toUpperCase(); }
  function render(keepScroll) {
    var wrap = S.grid;
    if (!wrap) return;
    var top = wrap.scrollTop, left = wrap.scrollLeft;
    var rows = view();
    var cols = S.cols;
    var head = '<thead><tr><th class="zt-rn" scope="col" title="The row\'s number (click: its menu)">#</th>' + cols.map(function (c, j) {
      var srt = S.sort && S.sort.key === c.key ? (S.sort.dir > 0 ? " \u25b4" : " \u25be") : "";
      var f = S.filters[c.key] && S.filters[c.key].length ? " zt-filtered" : "";
      return '<th scope="col" data-c="' + j + '" style="width:' + c.width + "px;min-width:" + c.width + 'px" class="' + f + '"><span class="zt-th"><span class="zt-type" title="' + esc(TYPE_LABELS[c.type]) + '">' +
        esc(TYPE_ICONS[c.type]) + '</span><span class="zt-th-label">' + esc(c.label) + srt + '</span><button type="button" class="zt-th-menu" data-colmenu="' + j + '" aria-label="The column\'s menu: ' + esc(c.label) + '">\u25be</button></span>' +
        (S.can.columns ? '<span class="zt-resize" data-resize="' + j + '"></span>' : "") + "</th>";
    }).join("") + "</tr></thead>";
    var body = "<tbody>" + rows.map(function (r, i) {
      return '<tr data-r="' + i + '" data-id="' + r.id + '"' + (isDone(r) ? ' class="zt-done"' : "") + '><th class="zt-rn' + (r.offline ? " zt-rn-offline" : "") + '" scope="row" data-rowmenu="' + i + '"' +
        (r.offline ? ' title="Changed in this offline copy"' : "") + ">" + (r.id < 0 ? "new" : r.id) + "</th>" + cols.map(function (c, j) {
        var prob = S.problems[r.id] && S.problems[r.id][c.key];
        return '<td data-r="' + i + '" data-c="' + j + '" class="zt-t-' + c.type + (prob ? " zt-problem" : "") + '"' + (prob ? ' title="' + esc(prob) + '"' : "") + ">" + cellHtml(c, r) + "</td>";
      }).join("") + "</tr>";
    }).join("") + (rows.length ? "" : '<tr><td class="zt-empty" colspan="' + (cols.length + 1) + '">' + (S.rows.length ? "No row matches the search or the filters." :
      "No row yet. " + (S.can.rows ? "Add one (Row), or paste a spreadsheet here (Ctrl+V)." : "A lead or an administrator adds them.")) + "</td></tr>") + "</tbody>";
    wrap.innerHTML = '<table class="zt-grid"><colgroup><col style="width:56px">' + cols.map(function (c) { return '<col style="width:' + c.width + 'px">'; }).join("") + "</colgroup>" + head + body + "</table>";
    wrap.scrollTop = top; wrap.scrollLeft = left;
    paintSel();
    var cnt = $(".zt-count", S.root);
    if (cnt) cnt.textContent = rows.length + (rows.length !== S.rows.length ? " of " + S.rows.length : "") + " rows \u00b7 " + S.cols.length + " columns \u00b7 revision " + S.rev;
    paintFilters();
    paintPeers();
    if (S.offline) Z().get("/api/offline/changes").then(function (j) {
      var n = j.changes.length, el = $(".zt-offline-n", S.root);
      if (el) { el.textContent = n; el.nextSibling.textContent = " change" + (n === 1 ? "" : "s") + " of yours, kept in this browser"; }
    });
  }
  function paintFilters() {
    var box = $(".zt-filters", S.root);
    if (!box) return;
    box.innerHTML = "";
    Object.keys(S.filters).forEach(function (k) {
      var v = S.filters[k];
      if (!v || !v.length) return;
      var c = col(k);
      box.appendChild(h("button", { type: "button", class: "zt-chip zt-chip-x", title: "Remove this filter", text: (c ? c.label : k) + ": " + v.join(", ") + " \u00d7",
        onclick: function () { delete S.filters[k]; render(); } }));
    });
  }

  /* ---- selection ------------------------------------------------------------------------------ */
  function range() {
    if (!S.sel) return null;
    return { r0: Math.min(S.sel.r, S.sel.r2), r1: Math.max(S.sel.r, S.sel.r2), c0: Math.min(S.sel.c, S.sel.c2), c1: Math.max(S.sel.c, S.sel.c2) };
  }
  function select(r, c, extend) {
    var nr = S.view.length, nc = S.cols.length;
    if (!nr || !nc) { S.sel = null; return; }
    r = Math.max(0, Math.min(nr - 1, r)); c = Math.max(0, Math.min(nc - 1, c));
    if (extend && S.sel) { S.sel.r2 = r; S.sel.c2 = c; } else S.sel = { r: r, c: c, r2: r, c2: c };
    paintSel();
    beatSoon();
    var td = $('td[data-r="' + S.sel.r2 + '"][data-c="' + S.sel.c2 + '"]', S.grid);
    if (td && td.scrollIntoView) td.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
  function paintSel() {
    $$(".zt-sel, .zt-cur", S.grid).forEach(function (x) { x.classList.remove("zt-sel", "zt-cur"); });
    var g = range();
    if (!g) return;
    for (var r = g.r0; r <= g.r1; r++) for (var c = g.c0; c <= g.c1; c++) {
      var td = $('td[data-r="' + r + '"][data-c="' + c + '"]', S.grid);
      if (td) td.classList.add("zt-sel");
    }
    var cur = $('td[data-r="' + S.sel.r2 + '"][data-c="' + S.sel.c2 + '"]', S.grid);
    if (cur) cur.classList.add("zt-cur");
  }

  /* ---- editing -------------------------------------------------------------------------------- */
  function canEdit(r, c) {
    if (S.can.any) return true;
    if (!S.can.cells || c.type === "user") return false;
    return mine(r);
  }
  function startEdit(initial) {
    if (!S.sel) return;
    var r = S.view[S.sel.r2], c = S.cols[S.sel.c2];
    if (!r || !c) return;
    if (!canEdit(r, c)) { toast(S.can.cells ? "Not yours to change (rows assigned to you, not the assignments)" : "Read only: your role cannot change the tracker"); return; }
    var busy = S.peers.filter(function (p) { return p.editing && p.cell && String(p.cell.row) === String(r.id) && p.cell.col === c.key; })[0];
    if (busy) toast((busy.name || busy.username) + " is editing this cell too: the first to save wins, the other chooses (A or B)");
    setTimeout(beatSoon, 0);
    if (c.type === "check" && initial === undefined) { change([{ row: r.id, col: c.key, value: r.data[c.key] === true ? false : true, old: r.data[c.key] }]); return; }
    var td = $('td[data-r="' + S.sel.r2 + '"][data-c="' + S.sel.c2 + '"]', S.grid);
    if (!td) return;
    var v = r.data[c.key];
    var ed;
    if (c.type === "select" || c.type === "user") {
      var opts = c.type === "select" ? c.options.map(function (o) { return [o.value, o.value]; }) : S.users.filter(function (u) { return u.active; }).map(function (u) { return [u.username, (u.name || u.username) + " (" + u.username + ")"]; });
      ed = h("select", { class: "zt-editor" }, [h("option", { value: "", text: "(empty)" })].concat(opts.map(function (o) { return h("option", { value: o[0], text: o[1], selected: o[0] === v ? true : null }); })));
      if (v && !opts.some(function (o) { return o[0] === v; })) ed.appendChild(h("option", { value: v, text: v + " (not an option)", selected: true }));
      ed.addEventListener("change", function () { commit(true); });
    } else {
      ed = h("input", { class: "zt-editor", type: c.type === "date" && initial === undefined ? "date" : "text", value: initial !== undefined ? initial : text(v) });
    }
    var box = td.getBoundingClientRect(), wb = S.grid.getBoundingClientRect();
    ed.style.left = (box.left - wb.left + S.grid.scrollLeft) + "px";
    ed.style.top = (box.top - wb.top + S.grid.scrollTop) + "px";
    ed.style.width = Math.max(box.width, c.type === "text" ? 220 : 120) + "px";
    ed.style.height = box.height + "px";
    S.grid.appendChild(ed);
    S.edit = { el: ed, row: r.id, col: c.key, old: v };
    ed.focus();
    if (ed.tagName === "INPUT" && initial === undefined && ed.select) ed.select();
    else if (ed.tagName === "INPUT" && ed.setSelectionRange) ed.setSelectionRange(ed.value.length, ed.value.length); // the key typed, then the next ones
    ed.addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); commit(true); select(S.sel.r2 + 1, S.sel.c2); }
      else if (e.key === "Tab") { e.preventDefault(); commit(true); select(S.sel.r2, S.sel.c2 + (e.shiftKey ? -1 : 1)); }
      else if (e.key === "Escape") { e.preventDefault(); cancelEdit(); }
      e.stopPropagation();
    });
    ed.addEventListener("blur", function () { setTimeout(function () { if (S.edit && S.edit.el === ed) commit(true); }, 0); });
  }
  function cancelEdit() { if (!S.edit) return; var el = S.edit.el; S.edit = null; el.remove(); S.grid.focus(); }
  function commit() {
    if (!S.edit) return;
    var e = S.edit, v = e.el.value;
    S.edit = null;
    e.el.remove();
    S.grid.focus();
    if (text(v) === text(e.old)) return;
    change([{ row: e.row, col: e.col, value: v, old: e.old }]);
  }
  // cells changed: sent, merged, undoable; conflicts said
  function change(cells, noUndo) {
    if (!cells.length) return Promise.resolve();
    // an empty cell read is sent as null (JSON drops undefined): someone's value since is a conflict too
    var sent = cells.map(function (c) { return { row: c.row, col: c.col, value: c.value, old: c.old === undefined ? null : c.old }; });
    return post("/api/tracker/cells", { cells: sent }).then(function (res) {
      merge(res.rows);
      (res.problems || []).forEach(function (p) { (S.problems[p.row] = S.problems[p.row] || {})[p.col] = p.problem; });
      cells.forEach(function (c) { var r = S.byId[c.row]; if (r && S.problems[c.row] && !(res.problems || []).some(function (p) { return p.row === c.row && p.col === c.col; })) delete S.problems[c.row][c.col]; });
      if (!noUndo) {
        var done = cells.filter(function (c) { return !(res.conflicts || []).some(function (x) { return x.row === c.row && x.col === c.col; }) && !(res.refused || []).some(function (x) { return x.row === c.row && x.col === c.col; }); });
        if (done.length) S.undo.push(done.map(function (c) { var r = S.byId[c.row]; return { row: c.row, col: c.col, value: c.old === undefined ? null : c.old, old: r ? r.data[c.col] : undefined }; }));
      }
      if (res.conflicts && res.conflicts.length) {
        toast(res.conflicts.length + " cell" + (res.conflicts.length > 1 ? "s" : "") + " changed by " + (res.conflicts[0].by || "someone") + " meanwhile: theirs is kept, shown now");
        conflictCards(res.conflicts);
      }
      if (res.refused && res.refused.length) toast(res.refused.length + " cell" + (res.refused.length > 1 ? "s" : "") + " not changed: " + res.refused[0].why);
      if (res.problems && res.problems.length) toast(res.problems[0].problem + (res.problems.length > 1 ? " (and " + (res.problems.length - 1) + " more)" : "") + ": kept, marked");
      if (res.conflicts && res.conflicts.length) return sync();
      render();
    }).catch(function () { render(); });
  }
  function undo() {
    var last = S.undo.pop();
    if (!last) { toast("Nothing to undo"); return; }
    change(last, true);
  }
  function clearCells() {
    var g = range();
    if (!g) return;
    var cells = [];
    for (var r = g.r0; r <= g.r1; r++) for (var c = g.c0; c <= g.c1; c++) {
      var row = S.view[r], cl = S.cols[c];
      if (row && cl && row.data[cl.key] !== undefined && canEdit(row, cl)) cells.push({ row: row.id, col: cl.key, value: null, old: row.data[cl.key] });
    }
    change(cells);
  }

  /* ---- copy and paste: a spreadsheet's tab-separated cells, or its HTML table ------------------ */
  function copy(e) {
    var g = range();
    if (!g || S.edit) return;
    var lines = [], html = "<table>";
    for (var r = g.r0; r <= g.r1; r++) {
      var cells = [];
      html += "<tr>";
      for (var c = g.c0; c <= g.c1; c++) {
        var row = S.view[r], cl = S.cols[c];
        var v = row ? row.data[cl.key] : "";
        var t = cl.type === "user" && v ? userName(v) : text(v);
        cells.push(t.replace(/[\t\n]/g, " "));
        html += "<td>" + esc(t) + "</td>";
      }
      html += "</tr>";
      lines.push(cells.join("\t"));
    }
    html += "</table>";
    e.clipboardData.setData("text/plain", lines.join("\n"));
    e.clipboardData.setData("text/html", html);
    e.preventDefault();
    toast("Copied " + (g.r1 - g.r0 + 1) * (g.c1 - g.c0 + 1) + " cells");
  }
  function tableFromHtml(html) {
    var d = new DOMParser().parseFromString(html, "text/html");
    var t = d.querySelector("table");
    if (!t) return null;
    return Array.prototype.map.call(t.rows, function (tr) {
      var out = [];
      Array.prototype.forEach.call(tr.cells, function (td) { out.push((td.innerText || td.textContent || "").replace(/\s*\n\s*/g, " ").trim()); for (var k = 1; k < (td.colSpan || 1); k++) out.push(""); });
      return out;
    });
  }
  function tableFromText(t) {
    t = String(t || "").replace(/\r\n?/g, "\n");
    if (!t.trim()) return [];
    var rows = [], row = [], cell = "", q = false, delim = t.indexOf("\t") >= 0 ? "\t" : (t.split("\n")[0].split(";").length > t.split("\n")[0].split(",").length ? ";" : ",");
    if (delim !== "\t" && t.indexOf(delim) < 0) delim = "\t";
    for (var i = 0; i < t.length; i++) {
      var ch = t[i];
      if (q) { if (ch === '"') { if (t[i + 1] === '"') { cell += '"'; i++; } else q = false; } else cell += ch; }
      else if (ch === '"' && cell === "") q = true;
      else if (ch === delim) { row.push(cell); cell = ""; }
      else if (ch === "\n") { row.push(cell); rows.push(row); row = []; cell = ""; }
      else cell += ch;
    }
    if (cell !== "" || row.length) { row.push(cell); rows.push(row); }
    while (rows.length && !rows[rows.length - 1].some(function (c) { return c.trim(); })) rows.pop();
    return rows;
  }
  function norm(s) { return String(s || "").toLowerCase().replace(/[^a-z0-9]/g, ""); }
  function headerLike(first) {
    var filled = first.filter(function (c) { return String(c).trim(); });
    var hits = filled.filter(function (c) { return S.cols.some(function (k) { return norm(k.label) === norm(c) || k.key === norm(c); }); });
    return filled.length > 1 && hits.length >= 2 && hits.length >= filled.length / 2;
  }
  function paste(e) {
    if (S.edit || !S.root.contains(doc.activeElement) && doc.activeElement !== doc.body) return;
    var cd = e.clipboardData;
    var table = (cd.getData("text/html") && tableFromHtml(cd.getData("text/html"))) || tableFromText(cd.getData("text/plain"));
    if (!table || !table.length) return;
    e.preventDefault();
    pasteTable(table);
  }
  function pasteTable(table) {
    if (!S.can.cells) { toast("Read only: your role cannot change the tracker"); return; }
    if (headerLike(table[0])) { importDialog(table); return; }
    var g = range() || { r0: S.view.length, c0: 0, r1: S.view.length, c1: 0 };
    // one value over a range: every selected cell gets it
    if (table.length === 1 && table[0].length === 1 && g && (g.r1 > g.r0 || g.c1 > g.c0)) {
      var fill = [];
      for (var r = g.r0; r <= g.r1; r++) for (var c = g.c0; c <= g.c1; c++) { var row = S.view[r], cl = S.cols[c]; if (row && cl && canEdit(row, cl)) fill.push({ row: row.id, col: cl.key, value: table[0][0], old: row.data[cl.key] }); }
      change(fill);
      return;
    }
    var cells = [], extra = [];
    table.forEach(function (vals, i) {
      var row = S.view[g.r0 + i];
      if (!row) { var d = {}; vals.forEach(function (v, j) { var cl = S.cols[g.c0 + j]; if (cl && String(v).trim() !== "") d[cl.key] = v; }); extra.push(d); return; }
      vals.forEach(function (v, j) {
        var cl = S.cols[g.c0 + j];
        if (!cl || !canEdit(row, cl)) return;
        if (text(row.data[cl.key]) === String(v)) return;
        cells.push({ row: row.id, col: cl.key, value: v, old: row.data[cl.key] });
      });
    });
    if (extra.length && !S.can.rows) { toast(extra.length + " pasted rows go beyond the tracker: a lead or an administrator adds rows"); extra = []; }
    var next = Promise.resolve();
    if (cells.length) next = change(cells);
    next.then(function () {
      if (!extra.length) return;
      return post("/api/tracker/rows", { action: "add", rows: extra }).then(function (res) {
        merge(res.rows);
        (res.problems || []).forEach(function (p) { var r = res.rows[p.index]; if (r) (S.problems[r.id] = S.problems[r.id] || {})[p.col] = p.problem; });
        render();
        toast("Pasted: " + cells.length + " cells, " + extra.length + " new rows" + (res.problems && res.problems.length ? " (" + res.problems.length + " values marked: not of their column's type)" : ""));
      });
    });
  }
  // a table with its header: import by column names (a preview first: the mapping, the new columns)
  function importDialog(table, file) {
    var body = file ? { file: file.data, name: file.name } : { table: table };
    post("/api/tracker/import", Object.assign({ dry: true }, body)).then(function (plan) {
      var labels = plan.labels || {};
      var mapped = Object.keys(plan.mapping || {}).map(function (i) { return "<li>" + esc(table ? (table[0] || [])[i] : "column " + (Number(i) + 1)) + " \u2192 <b>" + esc(labels[plan.mapping[i]] || plan.mapping[i]) + "</b></li>"; }).join("");
      var fresh = (plan.new_columns || []).map(function (c) { return "<li><b>" + esc(c.label) + "</b> <small>(" + esc(TYPE_LABELS[c.type] || c.type) + ")</small></li>"; }).join("");
      var d = window.zealTeam ? null : null;
      var dlg = h("dialog", { class: "zl-dialog zt-dialog" });
      var what = plan.updated ? (plan.added ? plan.added + " new rows, " : "") + plan.updated + " rows updated" : plan.added + " rows";
      dlg.innerHTML = '<div class="zl-dialog-head"><b>Import ' + what + "</b><span>" + (plan.header ? "with their header: columns by name" : "no header: the tracker's columns in order") + "</span></div>" +
        '<div class="zt-dialog-body"><h4>Columns</h4><ul class="zt-list">' + (mapped || "<li>None matched</li>") + "</ul>" +
        (fresh ? (S.can.columns ? '<h4>New columns</h4><ul class="zt-list">' + fresh + "</ul>" : '<p class="zt-warn">The table has columns the tracker lacks; your role cannot add them: their values are left out.</p>') : "") +
        '<p class="zt-muted">' + (plan.updated ? "The rows its <b>#</b> column names (the tracker's export, edited) are updated; the others are added at the end. " : "The rows are added at the end. ") +
        "Values that do not fit their column are kept and marked.</p>" +
        '<div class="zt-dialog-foot"><button type="button" class="zl-btn zl-btn-primary" data-ok>Import</button><button type="button" class="zl-btn" data-x>Cancel</button></div></div>';
      dlg.addEventListener("click", function (e) {
        if (e.target.closest("[data-x]") || e.target === dlg) dlg.close();
        if (e.target.closest("[data-ok]")) {
          post("/api/tracker/import", Object.assign({ create: !!S.can.columns }, body)).then(function (res) {
            dlg.close();
            if (res.columns) S.cols = res.columns;
            merge(res.rows);
            merge(res.changed);
            (res.problems || []).forEach(function (p) { var r = res.rows[p.index]; if (r) (S.problems[r.id] = S.problems[r.id] || {})[p.col] = p.problem; });
            render();
            toast("Imported " + res.added + " rows" + (res.updated ? ", updated " + res.updated : "") + (res.new_columns && res.new_columns.length ? ", " + res.new_columns.length + " new columns" : "") +
              (res.refused && res.refused.length ? " (" + res.refused.length + " cells not yours to change)" : ""));
          });
        }
      });
      dlg.addEventListener("close", function () { dlg.remove(); });
      doc.body.appendChild(dlg);
      dlg.showModal();
      void d;
    });
  }
  function importPanel() {
    var dlg = h("dialog", { class: "zl-dialog zt-dialog" });
    dlg.innerHTML = '<div class="zl-dialog-head"><b>Import</b><span>a spreadsheet\'s cells, or a file</span><button type="button" class="zl-iconbtn" data-x aria-label="Close">\u00d7</button></div>' +
      '<div class="zt-dialog-body"><p>Paste here what you copied from Excel, Google Sheets or LibreOffice (with its header row, its columns are matched by name: <i>Programmer</i> \u2192 FL, <i>QC programmer</i> \u2192 SL, ...):</p>' +
      '<textarea class="zl-input zt-paste" rows="8" placeholder="Paste the cells here (Ctrl+V)"></textarea>' +
      '<p>Or open a file: <input type="file" accept=".csv,.tsv,.txt,.xlsx,.xlsm"></p>' +
      '<div class="zt-dialog-foot"><button type="button" class="zl-btn zl-btn-primary" data-ok>Next</button><button type="button" class="zl-btn" data-x>Cancel</button></div></div>';
    var ta = $("textarea", dlg), fi = $("input[type=file]", dlg);
    dlg.addEventListener("click", function (e) {
      if (e.target.closest("[data-x]") || e.target === dlg) dlg.close();
      if (e.target.closest("[data-ok]")) {
        if (fi.files && fi.files[0]) {
          var f = fi.files[0], rd = new FileReader();
          rd.onload = function () { var s = String(rd.result); dlg.close(); importDialog(null, { name: f.name, data: s.slice(s.indexOf(",") + 1) }); };
          rd.readAsDataURL(f);
          return;
        }
        var t = tableFromText(ta.value);
        if (!t.length) { toast("Nothing to import"); return; }
        dlg.close();
        importDialog(t);
      }
    });
    ta.addEventListener("paste", function (e) {
      var html = e.clipboardData.getData("text/html");
      var t = html && tableFromHtml(html);
      if (t) { e.preventDefault(); ta.value = t.map(function (r) { return r.join("\t"); }).join("\n"); }
    });
    dlg.addEventListener("close", function () { dlg.remove(); });
    doc.body.appendChild(dlg);
    dlg.showModal();
    ta.focus();
  }

  /* ---- menus: a column's, a row's --------------------------------------------------------------- */
  function menu(items, x, y) {
    closeMenu();
    var m = h("div", { class: "zt-menu", role: "menu" });
    items.forEach(function (it) {
      if (it === "-") { m.appendChild(h("hr")); return; }
      m.appendChild(h("button", { type: "button", role: "menuitem", class: it.danger ? "zt-danger" : "", disabled: it.disabled ? true : null, text: it.label, onclick: function () { closeMenu(); it.run(); } }));
    });
    doc.body.appendChild(m);
    m.style.left = Math.min(x, window.innerWidth - m.offsetWidth - 8) + "px";
    m.style.top = Math.min(y, window.innerHeight - m.offsetHeight - 8) + "px";
    S.menu = m;
    var first = $("button:not([disabled])", m);
    if (first) first.focus();
    m.addEventListener("keydown", function (e) { if (e.key === "Escape") closeMenu(); });
  }
  function closeMenu() { if (S.menu) { S.menu.remove(); S.menu = null; } }
  function colMenu(j, x, y) {
    var c = S.cols[j];
    var items = [
      { label: "Sort A \u2192 Z", run: function () { S.sort = { key: c.key, dir: 1 }; render(); } },
      { label: "Sort Z \u2192 A", run: function () { S.sort = { key: c.key, dir: -1 }; render(); } },
      { label: "Filter by value\u2026", run: function () { filterDialog(c); } }
    ];
    if (S.sort) items.push({ label: "No sorting", run: function () { S.sort = null; render(); } });
    if (S.can.columns) {
      items = items.concat(["-",
        { label: "Rename\u2026", run: function () { columnDialog(c); } },
        { label: "Type and options\u2026", run: function () { columnDialog(c); } },
        { label: "Insert a column to the right\u2026", run: function () { columnDialog(null, c.key); } },
        { label: "Move left", disabled: j === 0, run: function () { post("/api/tracker/columns", { action: "move", key: c.key, before: S.cols[j - 1].key }).then(colsChanged); } },
        { label: "Move right", disabled: j === S.cols.length - 1, run: function () { post("/api/tracker/columns", { action: "move", key: c.key, before: S.cols[j + 2] ? S.cols[j + 2].key : null }).then(colsChanged); } },
        "-",
        { label: "Delete the column", danger: true, disabled: c.key === "title", run: function () {
          if (!window.confirm("Delete the column " + c.label + "? Its values are kept in the history; the column can be restored.")) return;
          post("/api/tracker/columns", { action: "delete", key: c.key }).then(function (r) { colsChanged(r); toast("Column deleted: " + c.label); });
        } }]);
    }
    menu(items, x, y);
  }
  function colsChanged(r) { if (r && r.columns) S.cols = r.columns; render(); }
  function rowMenu(i, x, y) {
    var r = S.view[i];
    var items = [{ label: "History of row " + r.id + "\u2026", run: function () { historyDialog(r.id); } }];
    if (S.can.rows) {
      items = items.concat(["-",
        { label: "Insert a row below", run: function () { post("/api/tracker/rows", { action: "add", rows: [{}], after: r.id }).then(function (res) { merge(res.rows); render(); }); } },
        { label: "Duplicate the row", run: function () { post("/api/tracker/rows", { action: "add", rows: [Object.assign({}, r.data)], after: r.id }).then(function (res) { merge(res.rows); render(); }); } },
        { label: "Move up", disabled: i === 0, run: function () { post("/api/tracker/rows", { action: "move", id: r.id, before: S.view[i - 1].id }).then(function (res) { merge(res.rows); render(); }); } },
        "-",
        { label: "Delete the row", danger: true, run: function () { deleteRows([r.id]); } }]);
    }
    menu(items, x, y);
  }
  function deleteRows(ids) {
    post("/api/tracker/rows", { action: "delete", ids: ids }).then(function (res) {
      merge(res.rows);
      S.sel = null;
      render();
      var t = h("div", { class: "za-toast", role: "status" }, [doc.createTextNode(ids.length + " row" + (ids.length > 1 ? "s" : "") + " deleted "),
        h("button", { type: "button", class: "zt-link", text: "Undo", onclick: function () { post("/api/tracker/rows", { action: "restore", ids: ids }).then(function (r2) { merge(r2.rows); render(); }); t.remove(); } })]);
      doc.body.appendChild(t);
      setTimeout(function () { t.remove(); }, 6000);
    });
  }
  function columnDialog(c, after) {
    var type = c ? c.type : "text";
    var opts = c ? c.options.slice() : [];
    var dlg = h("dialog", { class: "zl-dialog zt-dialog" });
    var paint = function () {
      dlg.innerHTML = '<div class="zl-dialog-head"><b>' + (c ? "Column " + esc(c.label) : "A new column") + '</b><span></span><button type="button" class="zl-iconbtn" data-x aria-label="Close">\u00d7</button></div>' +
        '<form class="zt-dialog-body"><label>Name<input name="label" required value="' + esc(c ? c.label : "") + '"></label>' +
        '<label>Type<select name="type">' + Object.keys(TYPE_LABELS).map(function (t) { return '<option value="' + t + '"' + (t === type ? " selected" : "") + ">" + TYPE_LABELS[t] + "</option>"; }).join("") + "</select></label>" +
        (type === "select" ? '<div class="zt-opts"><b>Options</b><small>a colour each; "done": the row counts as done (the dashboard)</small>' + opts.map(function (o, k) {
          return '<div class="zt-opt" data-k="' + k + '"><input data-f="value" value="' + esc(o.value) + '"><select data-f="color">' + ['<option value="">no colour</option>'].concat(COLORS.map(function (cl) { return '<option value="' + cl + '"' + (o.color === cl ? " selected" : "") + ">" + cl + "</option>"; })).join("") +
            '</select><label class="zt-check"><input type="checkbox" data-f="done"' + (o.done ? " checked" : "") + '> done</label><button type="button" class="zl-iconbtn" data-del="' + k + '" aria-label="Remove">\u00d7</button></div>';
        }).join("") + '<button type="button" class="zl-btn zl-btn-sm" data-addopt>Add an option</button></div>' : "") +
        (c && type !== c.type ? '<p class="zt-warn">Changing the type reads every value again into it: those that do not fit are kept and marked.</p>' : "") +
        '<p class="zt-msg" role="status"></p><div class="zt-dialog-foot"><button type="submit" class="zl-btn zl-btn-primary">' + (c ? "Save" : "Add the column") + '</button><button type="button" class="zl-btn" data-x>Cancel</button></div></form>';
    };
    var read = function () {
      $$(".zt-opt", dlg).forEach(function (el) {
        var k = +el.getAttribute("data-k");
        opts[k] = { value: $('[data-f="value"]', el).value, color: $('[data-f="color"]', el).value, done: $('[data-f="done"]', el).checked };
      });
    };
    paint();
    dlg.addEventListener("change", function (e) { if (e.target.name === "type") { read(); type = e.target.value; var lab = $("input[name=label]", dlg).value; paint(); $("input[name=label]", dlg).value = lab; } });
    dlg.addEventListener("click", function (e) {
      if (e.target.closest("[data-x]") || e.target === dlg) { dlg.close(); return; }
      if (e.target.closest("[data-addopt]")) { read(); opts.push({ value: "", color: "", done: false }); var lab = $("input[name=label]", dlg).value; paint(); $("input[name=label]", dlg).value = lab; }
      var del = e.target.closest("[data-del]");
      if (del) { read(); opts.splice(+del.getAttribute("data-del"), 1); var lab2 = $("input[name=label]", dlg).value; paint(); $("input[name=label]", dlg).value = lab2; }
    });
    dlg.addEventListener("submit", function (e) {
      e.preventDefault();
      read();
      var label = $("input[name=label]", dlg).value;
      var body = c ? { action: "update", key: c.key, label: label, type: type, options: opts.filter(function (o) { return o.value.trim(); }) } :
        { action: "add", label: label, type: type, options: opts.filter(function (o) { return o.value.trim(); }), after: after };
      post("/api/tracker/columns", body).then(function (r) { dlg.close(); colsChanged(r); return load().then(render); }).catch(function (err) { var m = $(".zt-msg", dlg); if (m) { m.textContent = err.message; m.className = "zt-msg zt-bad"; } });
    });
    dlg.addEventListener("close", function () { dlg.remove(); });
    doc.body.appendChild(dlg);
    dlg.showModal();
    $("input[name=label]", dlg).focus();
  }
  function filterDialog(c) {
    var vals = {};
    S.rows.forEach(function (r) { var v = text(r.data[c.key]); vals[v] = (vals[v] || 0) + 1; });
    var cur = S.filters[c.key] || [];
    var dlg = h("dialog", { class: "zl-dialog zt-dialog" });
    dlg.innerHTML = '<div class="zl-dialog-head"><b>Filter: ' + esc(c.label) + '</b><span>the rows with these values</span></div><div class="zt-dialog-body"><div class="zt-filter-vals">' +
      Object.keys(vals).sort().map(function (v) { return '<label class="zt-check"><input type="checkbox" value="' + esc(v) + '"' + (cur.indexOf(v) >= 0 ? " checked" : "") + "> " + esc(v === "" ? "(empty)" : c.type === "user" ? userName(v) : v) + " <small>" + vals[v] + "</small></label>"; }).join("") +
      '</div><div class="zt-dialog-foot"><button type="button" class="zl-btn zl-btn-primary" data-ok>Apply</button><button type="button" class="zl-btn" data-clear>All</button><button type="button" class="zl-btn" data-x>Cancel</button></div></div>';
    dlg.addEventListener("click", function (e) {
      if (e.target.closest("[data-x]") || e.target === dlg) dlg.close();
      if (e.target.closest("[data-clear]")) { delete S.filters[c.key]; dlg.close(); render(); }
      if (e.target.closest("[data-ok]")) { S.filters[c.key] = $$("input:checked", dlg).map(function (x) { return x.value; }); dlg.close(); render(); }
    });
    dlg.addEventListener("close", function () { dlg.remove(); });
    doc.body.appendChild(dlg);
    dlg.showModal();
  }
  function historyDialog(rid) {
    Z().get("/api/tracker/history?row=" + rid + "&limit=300").then(function (j) {
      var dlg = h("dialog", { class: "zl-dialog zt-dialog" });
      dlg.innerHTML = '<div class="zl-dialog-head"><b>Row ' + rid + '</b><span>who changed what, when</span><button type="button" class="zl-iconbtn" data-x aria-label="Close">\u00d7</button></div><div class="zt-dialog-body">' +
        '<table class="zt-table"><thead><tr><th>When</th><th>Who</th><th>Column</th><th>Before</th><th>After</th></tr></thead><tbody>' + j.history.map(function (x) {
          var c = col(x.col);
          return "<tr><td>" + esc(new Date(x.at).toLocaleString()) + "</td><td>" + esc(x.user) + "</td><td>" + esc(x.action === "set" ? (c ? c.label : x.col) : x.action) + "</td><td>" + esc(typeof x.old === "object" && x.old ? JSON.stringify(x.old) : text(x.old)) + "</td><td>" + esc(typeof x["new"] === "object" && x["new"] ? JSON.stringify(x["new"]) : text(x["new"])) + "</td></tr>";
        }).join("") + "</tbody></table></div>";
      dlg.addEventListener("click", function (e) { if (e.target.closest("[data-x]") || e.target === dlg) dlg.close(); });
      dlg.addEventListener("close", function () { dlg.remove(); });
      doc.body.appendChild(dlg);
      dlg.showModal();
    });
  }

  /* ---- together: who else is here, two edits of one cell ---------------------------------------- */
  var beatTimer = 0;
  function beatSoon() { clearTimeout(beatTimer); beatTimer = setTimeout(beat, 300); }
  function beat() {
    if (doc.hidden) return;
    var cell = null;
    if (S.sel && S.view[S.sel.r2] && S.cols[S.sel.c2]) cell = { row: S.view[S.sel.r2].id, col: S.cols[S.sel.c2].key };
    Z().post("/api/presence", { tab: S.tab, page: "tracker", cell: cell, editing: !!S.edit }).then(function (j) {
      // the others (another tab of yours is not another person; guests, with no account, are each someone)
      var mine = function (p) { return S.me && p.username === S.me.username && p.username !== "guest"; };
      S.peers = (j.here || []).filter(function (p) { return !mine(p); });
      S.online = (j.online || []).filter(function (p) { return !mine(p); });
      paintPeers();
    }).catch(function () { /* the next beat */ });
  }
  function paintPeers() {
    var box = S.root && $(".zt-here", S.root);
    if (box) {
      var seen = {};
      var people = S.peers.filter(function (p) { var k = p.username + (p.username === "guest" ? p.tab : ""); if (seen[k]) return false; seen[k] = 1; return true; });
      box.innerHTML = people.length ? '<span class="zt-here-label">Here now</span>' + people.slice(0, 6).map(function (p) {
        var nm = p.name || p.username;
        return '<span class="zl-avatar zl-avatar-sm zt-peer-av" style="--peer:' + peerColor(nm) + '" title="' + esc(nm + (p.cell ? (p.editing ? " \u00b7 editing a cell" : " \u00b7 on a cell") : "")) + '">' + esc(initials(nm)) + "</span>";
      }).join("") + (people.length > 6 ? '<span class="zt-muted">+' + (people.length - 6) + "</span>" : "") : "";
    }
    if (!S.grid) return;
    $$(".zt-peer", S.grid).forEach(function (td) { td.classList.remove("zt-peer", "zt-peer-edit"); td.removeAttribute("data-peer"); td.style.removeProperty("--peer"); });
    S.peers.forEach(function (p) {
      if (!p.cell) return;
      var i = S.view.findIndex(function (r) { return String(r.id) === String(p.cell.row); });
      var j = S.cols.findIndex(function (c) { return c.key === p.cell.col; });
      if (i < 0 || j < 0) return;
      var td = $('td[data-r="' + i + '"][data-c="' + j + '"]', S.grid);
      if (!td) return;
      var nm = p.name || p.username;
      td.classList.add("zt-peer");
      if (p.editing) td.classList.add("zt-peer-edit");
      td.setAttribute("data-peer", (p.editing ? "\u270e " : "") + nm.split(/\s+/)[0]);
      td.style.setProperty("--peer", peerColor(nm));
    });
  }
  // a change refused because someone changed the cell first: A yours, B theirs, keep either
  function conflictCards(conflicts) {
    if (!window.zealCards) return;
    var old = $(".zt-conflicts");
    if (old) old.remove();
    var panel = h("aside", { class: "zt-conflicts", role: "dialog", "aria-label": "Two edits of one cell" });
    panel.innerHTML = '<header><b>Two edits of one cell</b><span>Someone changed ' + (conflicts.length > 1 ? "these cells" : "this cell") + ' while you edited it. Both edits are in the row\'s history; keep one.</span><button type="button" class="zl-iconbtn" data-x aria-label="Close">\u00d7</button></header><div class="zt-cards-box"></div>' +
      '<footer><button type="button" class="zl-btn zl-btn-sm" data-all="B">Keep all of theirs (B)</button><button type="button" class="zl-btn zl-btn-sm zl-btn-primary" data-apply>Done</button></footer>';
    doc.body.appendChild(panel);
    var cards = conflicts.map(function (c, k) {
      var r = S.byId[c.row], cl = col(c.col);
      return { id: "k" + k, kind: "cell", row: c.row, col: c.col, title: r ? (r.data.title || "Row " + r.id) : "Row " + c.row, column: cl ? cl.label : c.col,
        status: "conflict", a: c.mine, b: c.value, b_by: c.by, b_at: c.at };
    });
    var ctl = window.zealCards.render($(".zt-cards-box", panel), cards, { aLabel: "A \u00b7 yours", bLabel: "B \u00b7 theirs", defaultConflict: "B" });
    var close = function () { panel.remove(); };
    panel.addEventListener("click", function (e) {
      if (e.target.closest("[data-x]")) { close(); return; }
      var all = e.target.closest("[data-all]");
      if (all) { ctl.setAll(all.getAttribute("data-all")); return; }
      if (e.target.closest("[data-apply]")) {
        var ch = ctl.choices();
        var mine = cards.filter(function (c) { return ch[c.id] === "A"; }).map(function (c) { return { row: c.row, col: c.col, value: c.a, old: c.b }; });
        close();
        if (mine.length) change(mine).then(function () { toast("Kept yours (A) in " + mine.length + " cell" + (mine.length > 1 ? "s" : "")); });
      }
    });
  }
  // the host: an offline copy's changes (the file the offline page saves), a card per change
  function syncDialog(payload) {
    if (!payload) {
      var fi = h("input", { type: "file", accept: ".json,application/json" });
      fi.addEventListener("change", function () {
        var f = fi.files && fi.files[0];
        if (!f) return;
        var rd = new FileReader();
        rd.onload = function () { var j; try { j = JSON.parse(String(rd.result)); } catch (e) { toast("Not a file of changes (JSON)"); return; } syncDialog(j); };
        rd.readAsText(f);
      });
      fi.click();
      return;
    }
    post("/api/tracker/sync", { dry: true, payload: payload }).then(function (plan) {
      var dlg = h("dialog", { class: "zl-dialog zt-dialog zt-sync-dialog" });
      var c = plan.count;
      dlg.innerHTML = '<div class="zl-dialog-head"><b>Bring in an offline copy\'s changes</b><span>' + esc((plan.by && (plan.by.name || plan.by.username)) || "") + " \u00b7 made from revision " + esc(plan.base_rev) + ", the tracker is at " + esc(plan.rev) + '</span><button type="button" class="zl-iconbtn" data-x aria-label="Close">\u00d7</button></div>' +
        '<div class="zt-dialog-body">' + (plan.same_tracker ? "" : '<p class="zt-warn">This copy was made from another tracker (another host or database): check each card.</p>') +
        '<p class="zt-sync-sum">' + [["conflict", "both changed: choose"], ["clean", "only the copy changed"], ["new", "new row", "new rows"], ["same", "already the same"], ["gone", "of a row gone", "of rows gone"], ["refused", "not yours"]]
          .filter(function (x) { return c[x[0]]; }).map(function (x) { return '<span class="zs-chip zs-chip-' + x[0] + '">' + c[x[0]] + " " + (c[x[0]] > 1 && x[2] ? x[2] : x[1]) + "</span>"; }).join(" ") + "</p>" +
        '<div class="zt-cards-box"></div></div><div class="zt-dialog-foot"><button type="button" class="zl-btn" data-all="A">All A (the copy)</button><button type="button" class="zl-btn" data-all="B">All B (the tracker)</button>' +
        '<span class="zt-grow"></span><span class="zt-muted zt-sync-left"></span><button type="button" class="zl-btn zl-btn-primary" data-apply>Apply</button><button type="button" class="zl-btn" data-x>Cancel</button></div>';
      doc.body.appendChild(dlg);
      var left = $(".zt-sync-left", dlg);
      var ctl = window.zealCards.render($(".zt-cards-box", dlg), plan.cards, { aLabel: "A \u00b7 the copy", bLabel: "B \u00b7 the tracker",
        onChange: function (k) { var n = k.open(); left.textContent = n ? n + " to choose" : ""; } });
      dlg.addEventListener("click", function (e) {
        if (e.target.closest("[data-x]") || e.target === dlg) { dlg.close(); return; }
        var all = e.target.closest("[data-all]");
        if (all) { ctl.setAll(all.getAttribute("data-all")); return; }
        if (e.target.closest("[data-apply]")) {
          if (ctl.open()) { toast(ctl.open() + " cards to choose (A or B) first"); return; }
          post("/api/tracker/sync", { payload: payload, choices: ctl.choices() }).then(function (res) {
            dlg.close();
            merge(res.changed);
            render();
            toast("Synced: " + res.cells + " cells, " + res.rows + " new rows, " + res.deleted + " deleted; " + res.kept_theirs + " kept as the tracker had them");
          });
        }
      });
      dlg.addEventListener("close", function () { dlg.remove(); });
      dlg.showModal();
    });
  }
  // the offline page: who you are, your changes saved as a file, the host's newer copy brought in
  function offlineBar() {
    var o = S.offline;
    var bar = h("div", { class: "zt-offline-bar" });
    var users = S.users.filter(function (u) { return u.active !== false; });
    bar.innerHTML = '<span class="zt-offline-what">' + icon("info") + " A copy of the tracker" + (o.instance ? " <code>" + esc(o.instance) + "</code>" : "") + ", revision " + esc(o.base_rev) +
      (o.exported ? ", " + esc(window.zealCards ? window.zealCards.when(o.exported) : o.exported) : "") + ' \u00b7 <b class="zt-offline-n">' + o.changes + "</b> change" + (o.changes === 1 ? "" : "s") + " of yours, kept in this browser</span>" +
      '<label class="zt-offline-me">You are <select class="zl-select">' + '<option value="">(choose)</option>' + users.map(function (u) { return '<option value="' + esc(u.username) + '"' + (o.me === u.username ? " selected" : "") + ">" + esc(u.name || u.username) + "</option>"; }).join("") + "</select></label>" +
      '<button type="button" class="zl-btn zl-btn-sm zl-btn-primary" data-off="save">Save my changes (file)</button>' +
      '<button type="button" class="zl-btn zl-btn-sm zl-btn-teal" data-off="load">Load the host\'s copy\u2026</button>' +
      '<button type="button" class="zl-btn zl-btn-sm zl-btn-crimson" data-off="discard">Discard my changes</button>';
    bar.addEventListener("change", function (e) { if (e.target.tagName === "SELECT") Z().post("/api/offline/me", { username: e.target.value }).then(function () { return load(); }).then(function () { build(); render(); }); });
    bar.addEventListener("click", function (e) {
      var b = e.target.closest("[data-off]");
      if (!b) return;
      var a = b.getAttribute("data-off");
      if (a === "save") Z().get("/api/offline/changes").then(function (j) {
        var blob = new Blob([JSON.stringify(j, null, 1)], { type: "application/json" });
        var link = h("a", { href: URL.createObjectURL(blob), download: "zeal-tracker-changes-" + (j.by && j.by.username || "me") + "-" + new Date().toISOString().slice(0, 10) + ".json" });
        doc.body.appendChild(link); link.click(); link.remove();
        toast(j.changes.length + " changes saved: bring them in on the host (Tracker \u203a Sync)");
      });
      if (a === "discard") { if (window.confirm("Discard your " + o.changes + " changes of this copy?")) Z().post("/api/offline/discard", {}).then(function () { return load(); }).then(function () { build(); render(); }); }
      if (a === "load") {
        var fi = h("input", { type: "file", accept: ".json,application/json" });
        fi.addEventListener("change", function () {
          var f = fi.files && fi.files[0];
          if (!f) return;
          var rd = new FileReader();
          rd.onload = function () {
            var snap; try { snap = JSON.parse(String(rd.result)); } catch (err) { toast("Not a copy of the tracker (JSON)"); return; }
            Z().post("/api/offline/rebase", { snapshot: snap, dry: true }).then(function (plan) { rebaseDialog(snap, plan); }).catch(function (err) { toast(err.message); });
          };
          rd.readAsText(f);
        });
        fi.click();
      }
    });
    return bar;
  }
  function rebaseDialog(snap, plan) {
    var dlg = h("dialog", { class: "zl-dialog zt-dialog zt-sync-dialog" });
    dlg.innerHTML = '<div class="zl-dialog-head"><b>The host\'s newer copy</b><span>revision ' + esc(snap.rev) + ": your changes against it, a card each</span></div>" +
      '<div class="zt-dialog-body"><div class="zt-cards-box"></div></div><div class="zt-dialog-foot"><button type="button" class="zl-btn" data-all="A">All mine (A)</button><button type="button" class="zl-btn" data-all="B">All the host\'s (B)</button><span class="zt-grow"></span><button type="button" class="zl-btn zl-btn-primary" data-apply>Use the host\'s copy</button><button type="button" class="zl-btn" data-x>Cancel</button></div>';
    doc.body.appendChild(dlg);
    var ctl = window.zealCards.render($(".zt-cards-box", dlg), plan.cards, { aLabel: "A \u00b7 yours (offline)", bLabel: "B \u00b7 the host's" });
    dlg.addEventListener("click", function (e) {
      if (e.target.closest("[data-x]") || e.target === dlg) { dlg.close(); return; }
      var all = e.target.closest("[data-all]");
      if (all) { ctl.setAll(all.getAttribute("data-all")); return; }
      if (e.target.closest("[data-apply]")) {
        if (ctl.open()) { toast(ctl.open() + " cards to choose (A or B) first"); return; }
        Z().post("/api/offline/rebase", { snapshot: snap, choices: ctl.choices() }).then(function (r) { dlg.close(); return load().then(function () { build(); render(); toast("The host's copy (revision " + snap.rev + "), " + r.kept + " of your changes on it"); }); });
      }
    });
    dlg.addEventListener("close", function () { dlg.remove(); });
    dlg.showModal();
  }

  /* ---- events --------------------------------------------------------------------------------- */
  function bind() {
    var wrap = S.grid;
    var dragging = false;
    wrap.addEventListener("mousedown", function (e) {
      var td = e.target.closest("td[data-c]");
      if (e.target.closest("a")) return;
      if (td) {
        if (S.edit) commit();
        select(+td.getAttribute("data-r"), +td.getAttribute("data-c"), e.shiftKey);
        dragging = true;
        wrap.focus({ preventScroll: true });
        e.preventDefault();
      }
    });
    wrap.addEventListener("mouseover", function (e) {
      if (!dragging) return;
      var td = e.target.closest("td[data-c]");
      if (td) select(+td.getAttribute("data-r"), +td.getAttribute("data-c"), true);
    });
    doc.addEventListener("mouseup", function () { dragging = false; });
    wrap.addEventListener("dblclick", function (e) { if (e.target.closest("td[data-c]") && !e.target.closest("a")) startEdit(); });
    wrap.addEventListener("click", function (e) {
      var cm = e.target.closest("[data-colmenu]");
      if (cm) { var b = cm.getBoundingClientRect(); colMenu(+cm.getAttribute("data-colmenu"), b.left, b.bottom + 4); return; }
      var rm = e.target.closest("[data-rowmenu]");
      if (rm) { var b2 = rm.getBoundingClientRect(); rowMenu(+rm.getAttribute("data-rowmenu"), b2.right + 4, b2.top); return; }
      var th = e.target.closest("th[data-c]");
      if (th && !e.target.closest(".zt-resize")) {
        var c = S.cols[+th.getAttribute("data-c")];
        S.sort = S.sort && S.sort.key === c.key ? (S.sort.dir > 0 ? { key: c.key, dir: -1 } : null) : { key: c.key, dir: 1 };
        render();
      }
    });
    wrap.addEventListener("contextmenu", function (e) {
      var td = e.target.closest("td[data-r]");
      if (!td) return;
      e.preventDefault();
      rowMenu(+td.getAttribute("data-r"), e.clientX, e.clientY);
    });
    // widening a column (a lead): drag its edge
    wrap.addEventListener("pointerdown", function (e) {
      var rz = e.target.closest("[data-resize]");
      if (!rz) return;
      e.preventDefault();
      var j = +rz.getAttribute("data-resize"), c = S.cols[j], x0 = e.clientX, w0 = c.width;
      var move = function (ev) { c.width = Math.max(60, Math.min(800, w0 + ev.clientX - x0)); render(); };
      var up = function () { doc.removeEventListener("pointermove", move); doc.removeEventListener("pointerup", up); post("/api/tracker/columns", { action: "update", key: c.key, width: c.width }); };
      doc.addEventListener("pointermove", move);
      doc.addEventListener("pointerup", up);
    });
    wrap.addEventListener("keydown", function (e) {
      if (S.edit) return;
      var mod = e.ctrlKey || e.metaKey;
      if (mod && (e.key === "z" || e.key === "Z")) { e.preventDefault(); undo(); return; }
      if (mod && (e.key === "a" || e.key === "A")) { e.preventDefault(); S.sel = { r: 0, c: 0, r2: S.view.length - 1, c2: S.cols.length - 1 }; paintSel(); return; }
      if (!S.sel) { if (/^Arrow|Enter|Tab/.test(e.key)) { e.preventDefault(); select(0, 0); } return; }
      var r = S.sel.r2, c = S.sel.c2;
      var mv = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] }[e.key];
      if (mv) { e.preventDefault(); select(r + mv[0], c + mv[1], e.shiftKey); return; }
      if (e.key === "Tab") { e.preventDefault(); select(r, c + (e.shiftKey ? -1 : 1)); return; }
      if (e.key === "Enter" || e.key === "F2") { e.preventDefault(); startEdit(); return; }
      if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); clearCells(); return; }
      if (e.key === "Escape") { S.sel = null; paintSel(); return; }
      if (!mod && !e.altKey && e.key.length === 1) { e.preventDefault(); startEdit(e.key); }
    });
    doc.addEventListener("copy", function (e) { if (S.root.contains(doc.activeElement)) copy(e); });
    doc.addEventListener("paste", function (e) { if (S.root.contains(doc.activeElement) && !e.target.closest("input, textarea, select")) paste(e); });
    S.root.addEventListener("click", function (e) {
      var b = e.target.closest("[data-act]");
      if (!b) return;
      var a = b.getAttribute("data-act");
      if (a === "add-row") post("/api/tracker/rows", { action: "add", rows: [{}] }).then(function (res) { merge(res.rows); render(); select(S.view.length - 1, 0); S.grid.focus(); });
      if (a === "add-col") columnDialog(null);
      if (a === "deliverables") post("/api/tracker/rows", { action: "deliverables" }).then(function (res) { merge(res.rows); render(); toast(res.added ? "Added " + res.added + " deliverables" : "Every deliverable is in the tracker already"); });
      if (a === "import") importPanel();
      if (a === "sync") { var r3 = b.getBoundingClientRect(); menu([
        { label: "Bring in an offline copy's changes\u2026", run: function () { syncDialog(); } },
        { label: "A copy for the offline page (file)", run: function () { location.href = Z().url("/api/tracker/snapshot"); } }], r3.left, r3.bottom + 4); }
      if (a === "export") { var r2 = b.getBoundingClientRect(); menu([
        { label: "CSV (for any spreadsheet)", run: function () { location.href = Z().url("/api/tracker/export?format=csv"); } },
        { label: "Excel (with the history)", run: function () { location.href = Z().url("/api/tracker/export?format=xlsx"); } }], r2.left, r2.bottom + 4); }
    });
    doc.addEventListener("mousedown", function (e) { if (S.menu && !S.menu.contains(e.target)) closeMenu(); });
  }

  function start() {
    S.root = doc.getElementById("zt-tracker");
    if (!S.root) return;
    load().then(function () {
      build();
      render();
      S.poll = setInterval(function () { sync(); beat(); }, 4000);
      beat();
      if (/[?&]sync=1/.test(location.search + location.hash)) syncDialog();
      doc.addEventListener("visibilitychange", function () { if (!doc.hidden) sync(); });
    }).catch(function (err) {
      S.root.innerHTML = '<div class="zt-card"><h1>Tracker</h1><p class="zt-bad">' + esc(err.message) + "</p>" + (err.status === 401 ? '<p><a class="zl-btn zl-btn-primary" href="/login?next=/tracker">Log in</a></p>' : "") + "</div>";
    });
  }
  if (window.Zeal && window.Zeal.ready) window.Zeal.ready.then(start); else doc.addEventListener("DOMContentLoaded", start);
  window.zealTracker = { state: S, pasteTable: pasteTable, tableFromText: tableFromText, tableFromHtml: tableFromHtml, sync: sync, beat: beat,
    syncDialog: syncDialog, conflictCards: conflictCards, reload: function () { return load().then(function () { build(); render(); }); } };
})();
