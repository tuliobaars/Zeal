/* SPDX-License-Identifier: MIT
 * Zeal's offline page: what the host answers, from the page's data.
 *
 * The pipeline board (zeal_board.js) asks Zeal's host to run its pipeline
 * (POST /api/run) and reads its configuration (window.Zeal.ready). In the
 * offline page there is no host: the page carries each pipeline template
 * run when it was built (every block's status, what it adds and needs, the
 * previews of its tables), and answers here:
 *
 *   a block as it was in a template (with every block it depends on)
 *     keeps what it gave then (ZealStandIn.unchanged(): the canvas's rule)
 *   a block changed, added, or depending on one: "not run in this page"
 *     (running it needs the host: python -m zeal serve)
 *
 * window.ZealOffline.start(data) is the page's start (zeal/offline.py's
 * BOOT): the board's answers, then the app's pages (zeal_app.js).
 */
(function () {
  "use strict";
  var doc = document;
  var ICONS = {};
  var BOARD = null;

  function icon(name, size, cls) {
    var s = size || 16;
    return '<svg class="zl-i' + (cls ? " " + cls : "") + '" viewBox="0 0 16 16" width="' + s + '" height="' + s +
      '" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' +
      (ICONS[name] || "") + "</svg>";
  }
  function paintIcons(root) {
    Array.prototype.forEach.call((root || doc).querySelectorAll("[data-zl-icon]"), function (el) {
      el.innerHTML = icon(el.getAttribute("data-zl-icon"), +el.getAttribute("data-zl-size") || 16);
    });
  }
  function clone(x) { return JSON.parse(JSON.stringify(x)); }

  // the board's run, answered from the runs of the templates
  function run(body) {
    var g = body.graph || { nodes: [] };
    var SI = window.ZealStandIn;
    var nodes = {}, blocks = {}, previews = {};
    var runs = (BOARD && BOARD.runs) || {};
    var order = Object.keys(runs);
    if (g.template && runs[g.template]) order = [g.template].concat(order.filter(function (k) { return k !== g.template; }));
    var found = {};
    order.forEach(function (tid) {
      var r = runs[tid];
      var same = SI && SI.unchanged ? SI.unchanged(g, { graph: r.graph }) : {};
      g.nodes.forEach(function (n) {
        if (found[n.id] || !same[n.id] || !r.status.nodes[n.id]) return;
        found[n.id] = tid;
        nodes[n.id] = clone(r.status.nodes[n.id]);
        if (r.blocks && r.blocks[n.id]) blocks[n.id] = clone(r.blocks[n.id]);
        if (r.previews && r.previews[n.id]) previews[n.id] = clone(r.previews[n.id]);
      });
    });
    g.nodes.forEach(function (n) {
      if (nodes[n.id]) return;
      nodes[n.id] = { state: "offline", error: "changed here: not run in this page (the host runs it: python -m zeal serve)" };
    });
    var want = {};
    (body.preview || []).forEach(function (id) { want[id] = true; });
    Object.keys(previews).forEach(function (id) { if (!want[id]) delete previews[id]; });
    return { rev: body.rev || 0, nodes: nodes, result: g.result || null, code: "", native: false,
             zeal: { blocks: blocks, previews: previews, seconds: 0, offline: true } };
  }

  function post(path, body) {
    if (path === "/api/run") return Promise.resolve(run(body || {}));
    return Promise.reject(new Error("this needs Zeal's host (python -m zeal serve): the offline page has no " + path));
  }

  var readyResolve;
  var ready = new Promise(function (ok) { readyResolve = ok; });
  if (!window.Zeal || !window.Zeal.post) {
    window.Zeal = Object.assign(window.Zeal || {}, {
      offline: true, icon: icon, paintIcons: paintIcons, post: post, ready: ready, boot: { page: "offline" },
      url: function (p) { return p; }, dataKey: null,
      theme: function (t) { if (window.ZealNav) window.ZealNav.theme(t); }
    });
  }

  window.ZealOffline = {
    run: run,
    start: function (data) {
      window.ZealOffline.data = data;
      BOARD = data.board || null;
      ICONS = (data.icons && data.icons.icons) || data.icons || {};
      paintIcons();
      if (BOARD) readyResolve({ version: data.version, registry: BOARD.registry, templates: BOARD.templates, datasets: BOARD.datasets, study: BOARD.study, lost: false, label: BOARD.label });
      if (window.ZealPage && window.ZealPage.start) window.ZealPage.start(data);
      var t = doc.getElementById("zl-built");
      if (t) t.textContent = data.generated;
    }
  };
})();
