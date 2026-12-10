/* SPDX-License-Identifier: MIT
 * Zeal Protocol Tracker Dashboard renderer (adapted from zeal_dashboard.js).
 * Renders offline SVG completion ring, KPI cards, breakdown bar charts,
 * Risk x Priority heatmap matrix, cumulative progress SVG chart, owner
 * workload bars, and actionable attention lists using Zeal CSS tokens.
 */
(function (global) {
  "use strict";

  var COLOR = {
    teal: "var(--zl-teal-600)",
    mint: "var(--zl-mint-500)",
    violet: "var(--zl-violet-700)",
    crimson: "var(--zl-crimson-700)",
    grey: "var(--zl-neutral-400)",
    "": "var(--zl-teal-400)"
  };

  var PALETTE = [
    "var(--zl-teal-600)",
    "var(--zl-violet-700)",
    "var(--zl-crimson-700)",
    "var(--zl-mint-600)",
    "var(--zl-teal-800)",
    "var(--zl-violet-500)",
    "var(--zl-crimson-500)",
    "var(--zl-mint-400)"
  ];

  function esc(val) {
    return String(val === null || val === undefined ? "" : val).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }

  function renderKpi(n, label, sub, cls) {
    return (
      '<div class="zd-kpi ' + (cls || "") + '">' +
        "<b>" + esc(n) + "</b>" +
        "<span>" + esc(label) + "</span>" +
        (sub ? "<small>" + esc(sub) + "</small>" : "") +
      "</div>"
    );
  }

  function renderRing(pct) {
    var val = Math.max(0, Math.min(100, Number(pct) || 0));
    var r = 44;
    var c = 2 * Math.PI * r;
    return (
      '<svg class="zd-ring" viewBox="0 0 110 110" role="img" aria-label="' + val + '% complete">' +
        '<circle cx="55" cy="55" r="' + r + '" class="zd-ring-bg"/>' +
        '<circle cx="55" cy="55" r="' + r + '" class="zd-ring-fg" stroke-dasharray="' +
        (c * val / 100).toFixed(1) + " " + c.toFixed(1) + '" transform="rotate(-90 55 55)"/>' +
        '<text x="55" y="61" text-anchor="middle">' + Math.round(val) + "%</text>" +
      "</svg>"
    );
  }

  function renderBars(title, items, total) {
    if (!items || !items.length) return "";
    var max = Math.max.apply(null, items.map(function (x) { return x.count; }).concat([1]));
    return (
      '<section class="zd-card"><h3>' + esc(title) + '</h3><div class="zd-bars">' +
      items.slice(0, 12).map(function (x, k) {
        var fill = COLOR[x.color] || PALETTE[k % PALETTE.length];
        var pctText = total ? " <small>" + Math.round(100 * x.count / total) + "%</small>" : "";
        return (
          '<div class="zd-bar-row">' +
            '<span class="zd-bar-label" title="' + esc(x.value) + '">' + esc(x.value) + "</span>" +
            '<span class="zd-bar"><i style="width:' + (100 * x.count / max).toFixed(1) + "%;background:" + fill + '"></i></span>' +
            '<span class="zd-bar-n">' + x.count + pctText + "</span>" +
          "</div>"
        );
      }).join("") +
      "</div></section>"
    );
  }

  function renderMatrix(matrix) {
    if (!matrix || !matrix.rows || !matrix.cols) return "";
    var flat = [];
    matrix.cells.forEach(function (row) { row.forEach(function (v) { flat.push(v); }); });
    var max = Math.max.apply(null, flat.concat([1]));
    return (
      '<section class="zd-card"><h3>Open Deliverables: Risk by Priority</h3>' +
      '<table class="zd-matrix"><thead><tr><th>Risk \\ Priority</th>' +
      matrix.cols.map(function (c) { return "<th>" + esc(c) + "</th>"; }).join("") +
      "</tr></thead><tbody>" +
      matrix.rows.map(function (r, i) {
        return "<tr><th>" + esc(r) + "</th>" + matrix.cells[i].map(function (n) {
          return '<td style="--a:' + (n / max).toFixed(2) + '">' + (n || "") + "</td>";
        }).join("") + "</tr>";
      }).join("") +
      "</tbody></table></section>"
    );
  }

  function renderProgress(points) {
    if (!points || !points.length) {
      return '<section class="zd-card"><h3>Cumulative Completions</h3><p class="zd-empty">No completed transitions recorded yet.</p></section>';
    }
    var W = 520;
    var H = 160;
    var max = points[points.length - 1].cumulative || 1;
    var coords = points.map(function (pt, idx) {
      var x = 30 + (W - 50) * (points.length === 1 ? 1 : idx / (points.length - 1));
      var y = H - 24 - (H - 44) * pt.cumulative / max;
      return [x, y];
    });
    var pathD = "M" + coords.map(function (p) { return p[0].toFixed(1) + "," + p[1].toFixed(1); }).join(" L");
    var dots = coords.map(function (p, i) {
      return '<circle cx="' + p[0].toFixed(1) + '" cy="' + p[1].toFixed(1) + '" r="3.2"><title>' +
        esc(points[i].day + ": " + points[i].cumulative + " done") + "</title></circle>";
    }).join("");

    return (
      '<section class="zd-card"><h3>Cumulative Completions</h3>' +
      '<svg class="zd-line" viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Deliverables completed over time">' +
        '<path d="' + pathD + '"/>' + dots +
        '<text x="30" y="' + (H - 6) + '">' + esc(points[0].day) + "</text>" +
        '<text x="' + (W - 20) + '" y="' + (H - 6) + '" text-anchor="end">' + esc(points[points.length - 1].day) + "</text>" +
        '<text x="4" y="18">' + max + "</text>" +
      "</svg></section>"
    );
  }

  function renderWorkload(dash, roleKey) {
    var people = dash.workload || [];
    if (!people.length) return "";
    var statusItems = (dash.by && dash.by.status) || [];
    var statusOrder = statusItems.map(function (s) { return s.value; });
    var colors = {};
    statusItems.forEach(function (s) { colors[s.value] = COLOR[s.color] || "var(--zl-teal-400)"; });

    var max = Math.max.apply(null, people.map(function (p) {
      return (p[roleKey] || {}).total || 0;
    }).concat([1]));

    var rowsHtml = people.filter(function (p) {
      return (p[roleKey] || {}).total > 0;
    }).map(function (p) {
      var bucket = p[roleKey];
      var segs = statusOrder.filter(function (st) {
        return bucket.by_status && bucket.by_status[st];
      }).map(function (st) {
        var cnt = bucket.by_status[st];
        return '<i title="' + esc(st + ": " + cnt) + '" style="width:' +
          (100 * cnt / max).toFixed(1) + "%;background:" + (colors[st] || "var(--zl-teal-400)") + '"></i>';
      }).join("");
      return (
        '<div class="zd-bar-row">' +
          '<span class="zd-bar-label" title="' + esc(p.owner) + '">' + esc(p.owner) + "</span>" +
          '<span class="zd-bar zd-stack">' + segs + "</span>" +
          '<span class="zd-bar-n">' + bucket.open + " open <small>of " + bucket.total + "</small></span>" +
        "</div>"
      );
    }).join("");

    return (
      '<section class="zd-card zd-wide">' +
        '<h3>Owner Placeholder Workload <span class="zd-seg" role="radiogroup">' +
          '<button type="button" data-dash-role="primary" aria-checked="' + (roleKey === "primary") + '">Primary Owner</button>' +
          '<button type="button" data-dash-role="qc" aria-checked="' + (roleKey === "qc") + '">QC Placeholder</button>' +
        "</span></h3>" +
        '<div class="zd-bars">' + (rowsHtml || '<p class="zd-empty">No assignments in this role.</p>') + "</div>" +
        '<div class="zd-legend">' +
          statusOrder.map(function (st) {
            return '<span><i style="background:' + (colors[st] || "var(--zl-teal-400)") + '"></i>' + esc(st) + "</span>";
          }).join("") +
        "</div>" +
      "</section>"
    );
  }

  function renderList(title, items, emptyText) {
    return (
      '<section class="zd-card"><h3>' + esc(title) + " <small>" + (items ? items.length : 0) + "</small></h3>" +
      (items && items.length
        ? '<ul class="zd-list">' + items.slice(0, 10).map(function (x) {
            var meta = [x.status, x.due_date, x.milestone, x.owner].filter(Boolean).join(" \u00b7 ");
            return (
              '<li><a href="#" data-dash-open="' + esc(x.id) + '"><b>' + esc(x.code) + "</b> " +
              esc(x.title) + "</a><small>" + esc(meta) + "</small></li>"
            );
          }).join("") +
          (items.length > 10 ? "<li><small>and " + (items.length - 10) + " more</small></li>" : "") +
          "</ul>"
        : '<p class="zd-empty">' + esc(emptyText) + "</p>") +
      "</section>"
    );
  }

  function createDashboardController(opts) {
    var roleKey = "primary";
    var lastData = null;
    var bound = false;

    function render(dash) {
      lastData = dash;
      var root = document.getElementById("zt-dashboard");
      if (!root || !dash) return;

      if (!bound) {
        bound = true;
        root.addEventListener("click", function (ev) {
          var roleBtn = ev.target.closest("[data-dash-role]");
          if (roleBtn) {
            roleKey = roleBtn.getAttribute("data-dash-role") || "primary";
            render(lastData);
            return;
          }
          var openLink = ev.target.closest("[data-dash-open]");
          if (openLink) {
            ev.preventDefault();
            if (opts && typeof opts.onOpenDeliverable === "function") {
              opts.onOpenDeliverable(Number(openLink.getAttribute("data-dash-open")));
            }
          }
        });
      }

      var by = dash.by || {};
      root.innerHTML =
        '<div class="zd-head">' +
          "<h1>Study Deliverable Dashboard</h1>" +
          '<span class="zd-muted">' + esc(dash.total) + " deliverables \u00b7 snapshot date " + esc(dash.today) + "</span>" +
        "</div>" +
        '<div class="zd-top">' +
          '<div class="zd-ringbox">' + renderRing(dash.percent) + "<span>complete</span></div>" +
          '<div class="zd-kpis">' +
            renderKpi(dash.total, "Total", "tracked items") +
            renderKpi(dash.done, "Done", dash.percent + "%", "zd-good") +
            renderKpi(dash.open, "Open", "remaining") +
            renderKpi(dash.spec_coverage_pct + "%", "Spec Coverage", dash.spec_linked + " / " + dash.total + " linked", dash.spec_coverage_pct >= 80 ? "zd-good" : "zd-qc") +
            renderKpi(dash.late_count, "Overdue", "past target due", dash.late_count ? "zd-bad" : "") +
            renderKpi(dash.waiting_qc_count, "In / Ready for QC", "awaiting validation", "zd-qc") +
            renderKpi(dash.blocked_count, "Blocked", "needs attention", dash.blocked_count ? "zd-bad" : "") +
          "</div>" +
        "</div>" +
        '<div class="zd-grid">' +
          renderBars("By Status", by.status, dash.total) +
          renderBars("By Deliverable Type", by.type, dash.total) +
          renderBars("By QC Level", by.qc_level, dash.total) +
          renderBars("By Milestone", by.milestone, dash.total) +
          renderMatrix(dash.risk_matrix) +
          renderProgress(dash.progress) +
          renderWorkload(dash, roleKey) +
          renderList("Overdue Deliverables", dash.late, "No overdue deliverables.") +
          renderList("Due Within 7 Days", dash.due_week, "Nothing due in the next 7 days.") +
          renderList("Waiting for QC", dash.waiting_qc, "No deliverables currently waiting for QC.") +
          renderList("Blocked Deliverables", dash.blocked, "No blocked deliverables.") +
        "</div>";
    }

    return { render: render };
  }

  global.ZealDashboard = { create: createDashboardController };
})(window);
