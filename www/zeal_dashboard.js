/* SPDX-License-Identifier: MIT
 * The dashboard: the tracker in numbers and charts (zeal/tracker.py
 * dashboard()): done and open, late, due this week, waiting for QC, open
 * risks; by status, type, QC need, priority; everyone's load as FL and SL;
 * a risk by priority matrix; progress over time; what is yours; and a chart
 * of any column by any other (the columns the lead added included).
 * Refreshed every 15 seconds. */
(function () {
  "use strict";
  var doc = document;
  var Z = function () { return window.Zeal; };
  function esc(s) { return String(s === null || s === undefined ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  var COLOR = { teal: "var(--zl-teal-600)", mint: "var(--zl-mint-500)", violet: "var(--zl-violet-700)", crimson: "var(--zl-crimson-700)", grey: "var(--zl-neutral-400)", "": "var(--zl-teal-400)" };
  var PALETTE = ["var(--zl-teal-600)", "var(--zl-violet-700)", "var(--zl-crimson-700)", "var(--zl-mint-600)", "var(--zl-teal-800)", "var(--zl-violet-500)", "var(--zl-crimson-500)", "var(--zl-mint-400)"];
  var S = { by: null, split: null, fl: "fl" };
  function trackerHref() { return Z() && Z().href ? Z().href("tracker") : "/tracker"; }

  function kpi(n, label, sub, cls) { return '<div class="zd-kpi ' + (cls || "") + '"><b>' + esc(n) + "</b><span>" + esc(label) + "</span>" + (sub ? "<small>" + esc(sub) + "</small>" : "") + "</div>"; }
  function bars(title, items, total) {
    if (!items || !items.length) return "";
    var max = Math.max.apply(null, items.map(function (x) { return x.n; }).concat([1]));
    return '<section class="zd-card"><h3>' + esc(title) + '</h3><div class="zd-bars">' + items.map(function (x, k) {
      return '<div class="zd-bar-row"><span class="zd-bar-label" title="' + esc(x.value) + '">' + esc(x.value) + '</span><span class="zd-bar"><i style="width:' + (100 * x.n / max).toFixed(1) + "%;background:" +
        (COLOR[x.color] || PALETTE[k % PALETTE.length]) + '"></i></span><span class="zd-bar-n">' + x.n + (total ? " <small>" + Math.round(100 * x.n / total) + "%</small>" : "") + "</span></div>";
    }).join("") + "</div></section>";
  }
  function ring(pct) {
    var r = 44, c = 2 * Math.PI * r;
    return '<svg class="zd-ring" viewBox="0 0 110 110" role="img" aria-label="' + pct + '% done"><circle cx="55" cy="55" r="' + r + '" class="zd-ring-bg"/><circle cx="55" cy="55" r="' + r +
      '" class="zd-ring-fg" stroke-dasharray="' + (c * pct / 100).toFixed(1) + " " + c.toFixed(1) + '" transform="rotate(-90 55 55)"/><text x="55" y="61" text-anchor="middle">' + Math.round(pct) + "%</text></svg>";
  }
  function list(title, items, empty) {
    return '<section class="zd-card"><h3>' + esc(title) + " <small>" + items.length + "</small></h3>" + (items.length ? '<ul class="zd-list">' + items.slice(0, 12).map(function (x) {
      return '<li><a href="' + esc(trackerHref()) + '"><b>#' + x.id + "</b> " + esc(x.title || "(no title)") + "</a><small>" + esc([x.status, x.due, x.fl && "FL " + x.fl, x.sl && "SL " + x.sl].filter(Boolean).join(" \u00b7 ")) + "</small></li>";
    }).join("") + (items.length > 12 ? "<li><small>and " + (items.length - 12) + " more</small></li>" : "") + "</ul>" : '<p class="zd-empty">' + esc(empty) + "</p>") + "</section>";
  }
  function load(d, key, users) {
    var people = d.load || [];
    var nameOf = function (u) { var x = (users || []).filter(function (y) { return y.username === u; })[0]; return x ? x.name || u : u; };
    if (!people.length) return "";
    var statusOrder = ((d.by.status || {}).items || []).map(function (x) { return x.value; });
    var colors = {};
    ((d.by.status || {}).items || []).forEach(function (x) { colors[x.value] = COLOR[x.color]; });
    var max = Math.max.apply(null, people.map(function (p) { return (p.by[key] || {}).total || 0; }).concat([1]));
    return '<section class="zd-card zd-wide"><h3>Everyone\'s load <span class="zd-seg" role="radiogroup">' +
      ["fl", "sl"].filter(function (k) { return people.some(function (p) { return p.by[k]; }); }).map(function (k) {
        return '<button type="button" data-load="' + k + '" aria-checked="' + (k === key) + '">' + (k === "fl" ? "As FL (first line)" : "As SL (QC)") + "</button>";
      }).join("") + '</span></h3><div class="zd-bars">' + people.filter(function (p) { return (p.by[key] || {}).total; }).map(function (p) {
        var b = p.by[key];
        return '<div class="zd-bar-row"><span class="zd-bar-label" title="' + esc(p.user) + '">' + esc(nameOf(p.user)) + '</span><span class="zd-bar zd-stack">' + statusOrder.filter(function (s) { return b.status[s]; }).map(function (s) {
          return '<i title="' + esc(s) + ": " + b.status[s] + '" style="width:' + (100 * b.status[s] / max).toFixed(1) + "%;background:" + (colors[s] || "var(--zl-teal-400)") + '"></i>';
        }).join("") + '</span><span class="zd-bar-n">' + b.open + " open <small>of " + b.total + "</small></span></div>";
      }).join("") + '</div><div class="zd-legend">' + statusOrder.map(function (s) { return '<span><i style="background:' + (colors[s] || "var(--zl-teal-400)") + '"></i>' + esc(s) + "</span>"; }).join("") + "</div></section>";
  }
  function matrix(m) {
    if (!m) return "";
    var max = Math.max.apply(null, m.cells.map(function (r) { return Math.max.apply(null, r); }).concat([1]));
    return '<section class="zd-card"><h3>Open items: risk by priority</h3><table class="zd-matrix"><thead><tr><th>Risk \\ Priority</th>' + m.cols.map(function (c) { return "<th>" + esc(c) + "</th>"; }).join("") +
      "</tr></thead><tbody>" + m.rows.map(function (r, i) {
        return "<tr><th>" + esc(r) + "</th>" + m.cells[i].map(function (n) { return '<td style="--a:' + (n / max).toFixed(2) + '">' + (n || "") + "</td>"; }).join("") + "</tr>";
      }).join("") + "</tbody></table></section>";
  }
  function progress(p) {
    if (!p || !p.length) return "";
    var W = 520, H = 160, max = p[p.length - 1].cumulative || 1;
    var pts = p.map(function (x, i) { return [30 + (W - 50) * (p.length === 1 ? 1 : i / (p.length - 1)), H - 24 - (H - 44) * x.cumulative / max]; });
    return '<section class="zd-card"><h3>Done over time</h3><svg class="zd-line" viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Rows done, cumulated by day">' +
      '<path d="M' + pts.map(function (q) { return q[0].toFixed(1) + "," + q[1].toFixed(1); }).join(" L") + '"/>' + pts.map(function (q, i) { return '<circle cx="' + q[0].toFixed(1) + '" cy="' + q[1].toFixed(1) + '" r="3"><title>' + esc(p[i].day) + ": " + p[i].cumulative + "</title></circle>"; }).join("") +
      '<text x="30" y="' + (H - 6) + '">' + esc(p[0].day) + '</text><text x="' + (W - 20) + '" y="' + (H - 6) + '" text-anchor="end">' + esc(p[p.length - 1].day) + '</text><text x="4" y="18">' + max + "</text></svg></section>";
  }
  // any column by any other, from the rows (the columns added by the lead too)
  function custom(rows, cols, users) {
    var g = cols.filter(function (c) { return ["select", "user", "check", "output", "text"].indexOf(c.type) >= 0; });
    if (!S.by || !cols.some(function (c) { return c.key === S.by; })) S.by = (g.filter(function (c) { return c.key === "type"; })[0] || g[0] || {}).key;
    var by = cols.filter(function (c) { return c.key === S.by; })[0], split = cols.filter(function (c) { return c.key === S.split; })[0];
    var name = function (c, v) { if (v === undefined || v === null || v === "") return "(empty)"; if (c && c.type === "user") { var u = users.filter(function (x) { return x.username === v; })[0]; return u ? u.name || v : v; } return typeof v === "boolean" ? (v ? "yes" : "no") : String(v); };
    var groups = {}, splits = {};
    rows.forEach(function (r) {
      var a = name(by, r.data[S.by]), b = split ? name(split, r.data[S.split]) : "rows";
      groups[a] = groups[a] || {}; groups[a][b] = (groups[a][b] || 0) + 1; splits[b] = true;
    });
    var keys = Object.keys(groups).sort(function (x, y) { return tot(groups[y]) - tot(groups[x]); });
    function tot(o) { return Object.keys(o).reduce(function (s, k) { return s + o[k]; }, 0); }
    var sk = Object.keys(splits);
    var max = Math.max.apply(null, keys.map(function (k) { return tot(groups[k]); }).concat([1]));
    var sel = function (id, cur, none) { return '<select class="zl-select" data-custom="' + id + '">' + (none ? '<option value="">(nothing)</option>' : "") + g.map(function (c) { return '<option value="' + c.key + '"' + (c.key === cur ? " selected" : "") + ">" + esc(c.label) + "</option>"; }).join("") + "</select>"; };
    return '<section class="zd-card zd-wide"><h3>Any column <span class="zd-pick">count by ' + sel("by", S.by) + " split by " + sel("split", S.split, true) + '</span></h3><div class="zd-bars">' + keys.slice(0, 30).map(function (k) {
      return '<div class="zd-bar-row"><span class="zd-bar-label" title="' + esc(k) + '">' + esc(k) + '</span><span class="zd-bar zd-stack">' + sk.map(function (s, i) {
        var n = groups[k][s] || 0;
        return n ? '<i title="' + esc(s) + ": " + n + '" style="width:' + (100 * n / max).toFixed(1) + "%;background:" + PALETTE[i % PALETTE.length] + '"></i>' : "";
      }).join("") + '</span><span class="zd-bar-n">' + tot(groups[k]) + "</span></div>";
    }).join("") + "</div>" + (split ? '<div class="zd-legend">' + sk.map(function (s, i) { return '<span><i style="background:' + PALETTE[i % PALETTE.length] + '"></i>' + esc(s) + "</span>"; }).join("") + "</div>" : "") + "</section>";
  }
  function paint(root, d, t) {
    var mine = d.mine || [];
    root.innerHTML = '<div class="zd-head"><h1>Dashboard</h1><span class="zd-muted">From the tracker: ' + d.total + " rows \u00b7 " + esc(new Date().toLocaleTimeString()) +
      '</span><span class="zt-grow"></span><a class="zl-btn" href="' + esc(trackerHref()) + '">Open the tracker</a></div>' +
      '<div class="zd-top"><div class="zd-ringbox">' + ring(d.percent) + "<span>done</span></div>" +
      '<div class="zd-kpis">' + kpi(d.total, "Rows", "tasks, risks, QC, ...") + kpi(d.done, "Done", d.percent + "%", "zd-good") + kpi(d.open, "Open") +
      kpi(d.late.length, "Late", "past their due date", d.late.length ? "zd-bad" : "") + kpi(d.week.length, "Due in 7 days") + kpi(d.waiting_qc.length, "Waiting for QC", "ready for / in QC", "zd-qc") +
      kpi(d.risks_open, "Open risks", "rows of type Risk", d.risks_open ? "zd-bad" : "") + "</div></div>" +
      '<div class="zd-grid">' + bars("Status", (d.by.status || {}).items, d.total) + bars("Type", (d.by.type || {}).items, d.total) +
      bars("QC need", (d.by.qc || {}).items, d.total) + bars("Priority", (d.by.priority || {}).items, d.total) + matrix(d.matrix) + progress(d.progress) +
      load(d, S.fl, t.users) + custom(t.rows, t.columns, t.users) +
      list("Late", d.late, "Nothing late.") + list("Due in the next 7 days", d.week, "Nothing due this week.") + list("Waiting for QC", d.waiting_qc, "Nothing waits for QC.") +
      (d.mine ? list("Yours (open)", mine, "Nothing open is assigned to you.") : "") + "</div>";
  }
  function start() {
    var root = doc.getElementById("zt-dashboard");
    if (!root) return;
    var ping = null;
    var refresh = function () {
      return Promise.all([Z().get("/api/dashboard"), Z().get("/api/tracker")]).then(function (x) { S.last = x; paint(root, x[0], x[1]); if (ping) ping(); })
        .catch(function (err) { root.innerHTML = '<div class="zt-card"><h1>Dashboard</h1><p class="zt-bad">' + esc(err.message) + "</p></div>"; });
    };
    root.addEventListener("change", function (e) { var k = e.target.getAttribute("data-custom"); if (k) { S[k] = e.target.value || null; paint(root, S.last[0], S.last[1]); } });
    root.addEventListener("click", function (e) { var b = e.target.closest("[data-load]"); if (b) { S.fl = b.getAttribute("data-load"); paint(root, S.last[0], S.last[1]); } });
    refresh();
    setInterval(function () { if (!doc.hidden) refresh(); }, 15000);
    // who else looks at the dashboard (presence: the host forgets a page 15 s after its last word)
    var client = (function () { var k = "zeal:client", v = null; try { v = sessionStorage.getItem(k); } catch (e) { v = null; }
      if (!v) { v = Math.random().toString(36).slice(2, 10); try { sessionStorage.setItem(k, v); } catch (e) { /* ignore */ } } return v; })();
    ping = function () {
      if (doc.hidden) return;
      Z().get("/api/tracker/presence?page=dashboard&client=" + encodeURIComponent(client)).then(function (d) {
        var head = root.querySelector(".zd-head"), el = root.querySelector(".zd-peers");
        if (!head) return;
        if (!el) { el = doc.createElement("span"); el.className = "zd-peers zt-peers"; head.insertBefore(el, head.querySelector(".zt-grow")); }
        var seen = {}, ppl = (d.presence || []).filter(function (p) { if (seen[p.user]) return false; seen[p.user] = 1; return true; });
        el.hidden = !ppl.length;
        el.innerHTML = ppl.map(function (p) { return '<span class="zl-avatar zl-avatar-sm" title="' + esc(p.name) + '">' + esc(p.name.split(/\s+/).map(function (w) { return w.charAt(0); }).join("").slice(0, 2).toUpperCase()) + "</span>"; }).join("") +
          (ppl.length ? '<span class="zt-peers-n">' + (ppl.length === 1 ? esc(ppl[0].name.split(/\s+/)[0]) + " is looking too" : ppl.length + " others here") + "</span>" : "");
      }).catch(function () { /* ignore */ });
    };
    ping();
    setInterval(ping, 10000);
  }
  if (window.Zeal && window.Zeal.ready) window.Zeal.ready.then(start); else doc.addEventListener("DOMContentLoaded", start);
})();
