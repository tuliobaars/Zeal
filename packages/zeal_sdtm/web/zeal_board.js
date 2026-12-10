/* SPDX-License-Identifier: MIT
 * Zeal's pipeline board: an ADaM pipeline as regions, left to right.
 *
 * The pipeline is a Gen 4 graph (version 1), as on the free canvas; the
 * board draws it in a fixed structure instead of free space:
 *
 *   columns   the stages of a pipeline (the registry's zeal.stages): Sources,
 *             Start, Bring in, Dates, Flags, Events, Baseline & groups,
 *             Output. The closer to the output, the closer to the mint.
 *   lanes     one row per dataset (a stack of the graph: ADSL, ADAE, ...)
 *   blocks    snap into the region of their stage (zeal.stage) in their lane;
 *             within a region they keep the order their needs impose (a block
 *             requiring TRTEMFL after the one deriving it)
 *   wires     drawn by the board: a block reading EX is wired to EX, a block
 *             reading ADSL to the ADSL lane's output
 *
 * So the pipe order is the board's order and cannot be wrong; dragging a
 * block only chooses its lane and its place in its region. Templates: block
 * templates (the palette, by region) and canvas templates (whole pipelines).
 *
 * Talks to Zeal's host: POST /api/run after each change (debounced), the
 * status of every block as the canvas gets it, plus what each block adds and
 * needs and the previews of the tables.
 */
(function () {
  "use strict";
  var doc = document;
  var Z = window.Zeal;
  var KEY = "zeal:board";

  /* ---- small helpers ------------------------------------------------------------------------- */
  function h(tag, attrs, kids) {
    var el = doc.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) return;
      if (k === "class") el.className = v;
      else if (k === "html") el.innerHTML = v;
      else if (k === "text") el.textContent = v;
      else if (k.slice(0, 2) === "on") el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? "" : v);
    });
    (kids || []).forEach(function (c) { if (c !== null && c !== undefined && c !== false) el.appendChild(typeof c === "string" ? doc.createTextNode(c) : c); });
    return el;
  }
  function esc(s) { return String(s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function clone(x) { return JSON.parse(JSON.stringify(x)); }
  function fmt(n) { return Number(n).toLocaleString("en-US"); }
  function arr(x) { return Array.isArray(x) ? x : x === null || x === undefined ? [] : [x]; }
  var icon = function (n, s) { return Z.icon(n, s); };

  /* ---- R literals: what the editors read and write (the graph's argument values) ------------- */
  var R = {
    str: function (s) { return JSON.stringify(String(s)); },
    name: function (n) { return /^[A-Za-z.][A-Za-z0-9._]*$/.test(n) ? n : "`" + String(n).replace(/`/g, "\\`") + "`"; },
    vec: function (v) { return !v.length ? null : v.length === 1 ? R.str(v[0]) : "c(" + v.map(R.str).join(", ") + ")"; },
    named: function (pairs) { return pairs.length ? "c(" + pairs.map(function (p) { return R.name(p[0]) + " = " + R.str(p[1]); }).join(", ") + ")" : null; },
    // read a literal: string, number, TRUE/FALSE/NULL, c(...) / list(...) of them, optionally named; null if R code
    read: function (code) {
      if (code === null || code === undefined || String(code).trim() === "") return { v: null };
      var s = String(code), i = 0;
      var ws = function () { while (i < s.length && /\s/.test(s[i])) i++; };
      var bad = {};
      var val = function () {
        ws();
        var c = s[i];
        if (c === '"' || c === "'") {
          var j = i + 1, b = "";
          while (j < s.length && s[j] !== c) { if (s[j] === "\\") { b += s.slice(j, j + 2); j += 2; } else b += s[j++]; }
          if (j >= s.length) throw bad;
          i = j + 1;
          try { return JSON.parse('"' + b.replace(/\\'/g, "'").replace(/\\`/g, "`") + '"'); } catch (e) { throw bad; }
        }
        if (c === "`") { var k = s.indexOf("`", i + 1); if (k < 0) throw bad; var nm = s.slice(i + 1, k); i = k + 1; return { sym: nm }; }
        var m = /^-?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?L?/.exec(s.slice(i));
        if (m) { i += m[0].length; return parseFloat(m[0]); }
        m = /^[A-Za-z.][A-Za-z0-9._]*/.exec(s.slice(i));
        if (!m) throw bad;
        i += m[0].length;
        ws();
        if (s[i] === "(") {
          if (m[0] !== "c" && m[0] !== "list") throw bad;
          i++;
          var items = [];
          ws();
          if (s[i] === ")") { i++; return { items: items }; }
          for (;;) {
            ws();
            var save = i, nm2 = "";
            var mm = /^(`[^`]+`|"(?:[^"\\]|\\.)*"|[A-Za-z.][A-Za-z0-9._]*)\s*=(?!=)/.exec(s.slice(i));
            if (mm) { nm2 = mm[1].replace(/^[`"]|[`"]$/g, ""); i += mm[0].length; } else i = save;
            items.push([nm2, val()]);
            ws();
            if (s[i] === ",") { i++; continue; }
            if (s[i] === ")") { i++; return { items: items }; }
            throw bad;
          }
        }
        if (m[0] === "TRUE" || m[0] === "T") return true;
        if (m[0] === "FALSE" || m[0] === "F") return false;
        if (m[0] === "NULL" || m[0] === "NA") return null;
        return { sym: m[0] };
      };
      try { var v = val(); ws(); if (i < s.length) return null; return { v: v }; } catch (e) { if (e === bad) return null; throw e; }
    },
    plain: function (v) {
      if (v && v.sym !== undefined) return v.sym;
      if (v && v.items) return v.items.map(function (p) { return R.plain(p[1]); });
      return v;
    },
    strings: function (code) {
      var r = R.read(code);
      if (!r) return null;
      if (r.v === null) return [];
      var x = R.plain(r.v);
      x = Array.isArray(x) ? x : [x];
      return x.every(function (y) { return typeof y === "string"; }) ? x : null;
    },
    pairs: function (code) {
      var r = R.read(code);
      if (!r) return null;
      if (r.v === null) return [];
      if (!r.v.items) return null;
      var ok = r.v.items.every(function (p) { return p[0] && typeof R.plain(p[1]) === "string"; });
      return ok ? r.v.items.map(function (p) { return [p[0], R.plain(p[1])]; }) : null;
    },
    show: function (code) {
      var r = R.read(code);
      if (!r) return String(code);
      var x = R.plain(r.v);
      if (x === true) return "yes";
      if (x === false) return "no";
      if (x === null) return "";
      if (Array.isArray(x)) return x.map(function (y) { return String(y); }).join(", ");
      return String(x);
    }
  };

  /* ---- state --------------------------------------------------------------------------------- */
  var S = {
    cfg: null, reg: {}, stages: [], stageIx: {}, g: null, rev: 0, status: null, info: {}, selected: null,
    undo: [], redo: [], running: false, panel: "output", drawer: false, previewOf: null, previews: {}, lastRunMs: null
  };
  var el = {};

  function spec(n) { return n && n.type === "call" ? S.reg[n.fn] || null : null; }
  function zeal(n) { var s = spec(n); return s && s.zeal ? s.zeal : null; }
  function byId() { var m = {}; S.g.nodes.forEach(function (n) { m[n.id] = n; }); return m; }
  function nextId() {
    var k = 0;
    S.g.nodes.forEach(function (n) { var x = parseInt(String(n.id).slice(1), 10); if (x > k) k = x; });
    return "n" + (k + 1);
  }
  function stageOf(n) { var z = zeal(n); return z ? z.stage : null; }

  /* ---- the board's structure, from the graph --------------------------------------------------- */
  // lanes: each chain that starts with a block of the start stage
  function lanesOf(g) {
    var m = {};
    g.nodes.forEach(function (n) { m[n.id] = n; });
    var below = {};
    g.nodes.forEach(function (n) { if (n.input && m[n.input]) (below[n.input] = below[n.input] || []).push(n.id); });
    var lanes = [];
    var seen = {};
    g.nodes.forEach(function (n) {
      if (n.type !== "call" || stageOf(n) !== "start") return;
      var chain = [n.id];
      seen[n.id] = true;
      var cur = n.id;
      // a block that starts a dataset (e.g. ADSL from the DM lane) begins a lane of its own
      while (below[cur] && below[cur].length === 1 && m[below[cur][0]].type === "call" && zeal(m[below[cur][0]]) && stageOf(m[below[cur][0]]) !== "start") {
        cur = below[cur][0];
        chain.push(cur);
        seen[cur] = true;
      }
      var end = m[chain[chain.length - 1]];
      var fin = chain.map(function (id) { return m[id]; }).filter(function (x) { return x.fn === "adam.finalize" || /^sdtm\.validate_/.test(x.fn); })[0];
      var ds = (fin && fin.fn === "adam.finalize" ? R.show(arg(fin, "dataset")) : null) || (zeal(n).dataset || ["?"])[0];
      lanes.push({ id: n.id, dataset: ds, source: n.input, chain: chain, end: end.id, name: end.name || ds.toLowerCase() });
    });
    var loose = g.nodes.filter(function (n) { return n.type === "call" && !seen[n.id]; }).map(function (n) { return n.id; });
    return { lanes: lanes, loose: loose };
  }
  function arg(n, name) {
    var s = spec(n);
    var formals = s ? arr(s.formals) : [];
    var a = arr(n.args).filter(function (x) { return x.name === name; })[0];
    if (a) return a.ref ? null : a.value;
    // positional: the free formals in order (after the piped input)
    var unnamed = arr(n.args).filter(function (x) { return !x.name; });
    var free = formals.filter(function (f) { return f !== "..." && !arr(n.args).some(function (x) { return x.name === f; }); });
    if (n.input) free = free.slice(1);
    var k = free.indexOf(name);
    return k >= 0 && unnamed[k] ? unnamed[k].value : null;
  }
  function setArg(n, name, value) {
    var a = arr(n.args).filter(function (x) { return x.name === name; })[0];
    if (value === null || value === undefined || value === "") { n.args = arr(n.args).filter(function (x) { return x !== a; }); return; }
    if (a) { a.value = value; delete a.ref; } else n.args = arr(n.args).concat([{ name: name, value: value }]);
  }
  function refArg(n, name) { var a = arr(n.args).filter(function (x) { return x.name === name; })[0]; return a ? a.ref : undefined; }

  // the chain of a lane, re-linked in board order (stage, then place); orders renumbered
  function relink(lanes) {
    var m = byId();
    var order = 1;
    S.g.nodes.filter(function (n) { return n.type === "dataset"; }).forEach(function (n) { n.order = order++; });
    lanes.forEach(function (L) {
      var prev = L.source;
      L.chain.forEach(function (id) { m[id].input = prev; m[id].op = "%>%"; prev = id; m[id].order = order++; });
    });
    S.g.nodes.forEach(function (n) { if (n.type !== "dataset" && !lanes.some(function (L) { return L.chain.indexOf(n.id) >= 0; })) n.order = order++; });
    S.g.nodes.sort(function (a, b) { return a.order - b.order; });
    var last = lanes.length ? lanes[lanes.length - 1] : null;
    if (!S.g.result || !m[S.g.result]) S.g.result = last ? last.chain[last.chain.length - 1] : null;
    lanes.forEach(function (L) {
      // the lane's variable stays on its last block
      var named = L.chain.filter(function (id) { return m[id].name; });
      if (named.length && named[named.length - 1] !== L.chain[L.chain.length - 1]) {
        var v = m[named[named.length - 1]].name;
        named.forEach(function (id) { delete m[id].name; });
        m[L.chain[L.chain.length - 1]].name = v;
        if (S.g.result === named[named.length - 1]) S.g.result = L.chain[L.chain.length - 1];
      }
    });
  }

  // within a region, a block goes after the blocks deriving what it needs (stable otherwise)
  function derivesOf(n) {
    var z = zeal(n);
    if (!z) return [];
    var d = z.derives;
    if (Array.isArray(d)) return d;
    var v = R.strings(arg(n, d.arg));
    if (!v) { var s = spec(n); var ins = arr(s.insert).filter(function (x) { return x.name === d.arg; })[0]; v = ins ? R.strings(ins.value) || [] : []; }
    return d.suffixes ? v.reduce(function (o, p) { return o.concat(d.suffixes.map(function (x) { return p + x; })); }, []) : v;
  }
  function settle(ids) {
    var m = byId();
    var out = [];
    var left = ids.slice();
    var guard = 0;
    while (left.length && guard++ < 1000) {
      var pick = left.filter(function (id) {
        var need = zeal(m[id]).requires;
        return !left.some(function (o) { return o !== id && derivesOf(m[o]).some(function (c) { return need.indexOf(c) >= 0; }); });
      })[0] || left[0];
      out.push(pick);
      left.splice(left.indexOf(pick), 1);
    }
    return out;
  }
  // the chain of a lane sorted by stage, each region settled; returns true if the order moved
  function normalise(L) {
    var m = byId();
    var before = L.chain.join(",");
    var groups = {};
    L.chain.forEach(function (id) { var st = stageOf(m[id]); (groups[st] = groups[st] || []).push(id); });
    var chain = [];
    S.stages.forEach(function (st) { if (groups[st.id]) chain = chain.concat(settle(groups[st.id])); });
    L.chain = chain;
    return chain.join(",") !== before;
  }

  // a block's wires: each data argument to the source its reads name (a lane of that dataset first)
  function wire(n, lanes) {
    var s = spec(n);
    var m = byId();
    arr(s.zeal.reads).forEach(function (r) {
      if (r.arg === s.formals[0]) return;
      var cur = refArg(n, r.arg);
      if (cur && m[cur]) return;
      var lane = lanes.filter(function (L) { return L.dataset === r.domain && L.chain.indexOf(n.id) < 0; })[0];
      var target = lane ? lane.chain[lane.chain.length - 1] : datasetNode(r.domain).id;
      var a = arr(n.args).filter(function (x) { return x.name === r.arg; })[0];
      if (a) { a.ref = target; delete a.value; } else n.args = arr(n.args).concat([{ name: r.arg, ref: target }]);
    });
  }
  function datasetNode(name) {
    var d = S.g.nodes.filter(function (n) { return n.type === "dataset" && n.dataset === name; })[0];
    if (!d) { d = { id: nextId(), type: "dataset", dataset: name, order: 0 }; S.g.nodes.unshift(d); }
    return d;
  }
  function pruneDatasets() {
    var used = {};
    S.g.nodes.forEach(function (n) { if (n.input) used[n.input] = true; arr(n.args).forEach(function (a) { if (a.ref) used[a.ref] = true; }); });
    S.g.nodes = S.g.nodes.filter(function (n) { return n.type !== "dataset" || used[n.id]; });
  }

  /* ---- edits --------------------------------------------------------------------------------- */
  function remember() { S.undo.push(JSON.stringify(S.g)); if (S.undo.length > 100) S.undo.shift(); S.redo = []; }
  function changed(msg) { save(); render(); schedule(); if (msg) toast(msg); }
  function undo() { if (!S.undo.length) return; S.redo.push(JSON.stringify(S.g)); S.g = JSON.parse(S.undo.pop()); changed("Undone"); }
  function redo() { if (!S.redo.length) return; S.undo.push(JSON.stringify(S.g)); S.g = JSON.parse(S.redo.pop()); changed("Redone"); }

  function fits(s, L) { return arr(s.zeal.dataset).indexOf(L.dataset) >= 0; }

  // add a block (from the palette) to a lane, at `at` in its region (default: the end of it)
  function addBlock(fn, laneId, at) {
    var s = S.reg[fn];
    var st = lanesOf(S.g);
    var L = st.lanes.filter(function (x) { return x.id === laneId; })[0] || st.lanes.filter(function (x) { return fits(s, x); })[0];
    if (!L) { toast(s.label + " builds " + s.zeal.dataset.join(" or ") + ": there is no such lane. Open a template with one."); return; }
    if (!fits(s, L)) { toast(s.label + " belongs to " + s.zeal.dataset.join(" or ") + ", not to " + L.dataset + "."); return; }
    if (s.zeal.stage === "start" || (s.fn === "adam.finalize" && L.chain.some(function (id) { return byId()[id].fn === "adam.finalize"; }))) {
      toast(L.dataset + " already has its " + (s.zeal.stage === "start" ? "start" : "output") + "."); return;
    }
    remember();
    var n = { id: nextId(), type: "call", fn: fn, args: clone(arr(s.insert)).filter(function (a) { return !("ref" in a); }), input: null, op: "%>%", order: 0 };
    if (s.fn === "adam.finalize") n.args = [{ name: "dataset", value: R.str(L.dataset) }];
    S.g.nodes.push(n);
    insertAt(L, n.id, at);
    var moved = normalise(L);
    relink(st.lanes);
    wire(n, st.lanes);
    S.selected = n.id;
    changed(s.label + " added to " + stageLabel(s.zeal.stage) + (moved ? ", after the blocks it needs" : ""));
  }
  function insertAt(L, id, at) {
    var m = byId();
    var st = stageOf(m[id]);
    var inStage = L.chain.filter(function (x) { return stageOf(m[x]) === st && x !== id; });
    var chain = L.chain.filter(function (x) { return x !== id; });
    var k = at === undefined || at === null || at > inStage.length ? inStage.length : at;
    if (!inStage.length) {
      // after the last block of an earlier stage
      var ix = S.stageIx[st];
      var pos = 0;
      chain.forEach(function (x, j) { if (S.stageIx[stageOf(m[x])] < ix) pos = j + 1; });
      chain.splice(pos, 0, id);
    } else if (k < inStage.length) chain.splice(chain.indexOf(inStage[k]), 0, id);
    else chain.splice(chain.indexOf(inStage[inStage.length - 1]) + 1, 0, id);
    L.chain = chain;
  }
  function moveBlock(id, laneId, at) {
    var st = lanesOf(S.g);
    var m = byId();
    var s = spec(m[id]);
    var from = st.lanes.filter(function (L) { return L.chain.indexOf(id) >= 0; })[0];
    var to = st.lanes.filter(function (L) { return L.id === laneId; })[0];
    if (!from || !to) return;
    if (!fits(s, to)) { toast(s.label + " belongs to " + s.zeal.dataset.join(" or ") + ", not to " + to.dataset + "."); render(); return; }
    if (s.zeal.stage === "start") { toast("The start of a lane stays where it is."); render(); return; }
    remember();
    var beforeOrder = from.chain.join(",");
    from.chain = from.chain.filter(function (x) { return x !== id; });
    insertAt(to, id, at);
    var wanted = to.chain.join(",");
    var moved = normalise(to);
    if (from !== to) normalise(from);
    relink(st.lanes);
    var same = to.chain.join(",") === beforeOrder;
    changed(same ? null : moved && to.chain.join(",") !== wanted ? s.label + " goes after the blocks it needs" : s.label + " moved");
  }
  function removeBlock(id) {
    var st = lanesOf(S.g);
    var m = byId();
    var n = m[id];
    if (!n) return;
    var s = spec(n);
    var L = st.lanes.filter(function (x) { return x.chain.indexOf(id) >= 0; })[0];
    if (L && s && s.zeal && s.zeal.stage === "start") { toast("The start of a lane cannot be removed: it is where the rows come from."); return; }
    remember();
    if (L) L.chain = L.chain.filter(function (x) { return x !== id; });
    S.g.nodes = S.g.nodes.filter(function (x) { return x.id !== id; });
    // wires to it go to the lane's new end
    S.g.nodes.forEach(function (x) { arr(x.args).forEach(function (a) { if (a.ref === id) a.ref = L ? L.chain[L.chain.length - 1] : null; }); });
    if (S.g.result === id) S.g.result = null;
    if (n.name && L && L.chain.length) { var last = byId()[L.chain[L.chain.length - 1]]; if (!last.name) last.name = n.name; }
    relink(st.lanes);
    pruneDatasets();
    if (S.selected === id) S.selected = null;
    changed((s ? s.label : "The block") + " removed. Undo brings it back.");
  }
  function toggleOff(id) {
    remember();
    var n = byId()[id];
    if (n.off) delete n.off; else n.off = true;
    changed(n.off ? "Skipped: the block passes its rows through" : "Included again");
  }
  function editArg(id, name, value) {
    remember();
    setArg(byId()[id], name, value);
    var st = lanesOf(S.g);
    // a changed prefix or list changes what a block derives: the order may follow
    st.lanes.forEach(normalise);
    relink(st.lanes);
    changed();
  }

  function loadGraph(g, msg) {
    S.g = clone(g);
    S.selected = null;
    S.status = null;
    S.info = {};
    S.previews = {};
    var st = lanesOf(S.g);
    st.lanes.forEach(function (L) { normalise(L); S.g.nodes.forEach(function (n) { if (L.chain.indexOf(n.id) >= 0 && zeal(n)) wire(n, st.lanes); }); });
    relink(st.lanes);
    S.previewOf = st.lanes.length ? st.lanes[st.lanes.length - 1].end : null;
    changed(msg);
  }
  function useTemplate(id) {
    var t = S.cfg.templates.filter(function (x) { return x.id === id; })[0];
    if (!t) return;
    if (S.g && S.g.nodes.length) remember();
    closeGallery();
    loadGraph(t.graph, "Opened " + t.title + ": every block is editable.");
  }

  /* ---- running ------------------------------------------------------------------------------- */
  var timer = 0;
  function schedule() { clearTimeout(timer); timer = setTimeout(run, 180); }
  doc.addEventListener("zeal:data", function () { schedule(); });
  function run() {
    if (!S.g) return;
    var rev = ++S.rev;
    S.running = true;
    renderTop();
    var st = lanesOf(S.g);
    var want = {};
    st.lanes.forEach(function (L) { want[L.chain[L.chain.length - 1]] = true; });
    if (S.selected) want[S.selected] = true;
    if (S.previewOf) want[S.previewOf] = true;
    var code = S.drawer && S.panel === "code-r" ? ["r"] : S.drawer && S.panel === "code-sas" ? ["sas"] : [];
    Z.post("/api/run", { graph: S.g, rev: rev, preview: Object.keys(want), rows: 50, code: code }).then(function (status) {
      if (status.rev !== S.rev) return; // a later run is on its way
      S.status = status;
      S.info = (status.zeal && status.zeal.blocks) || {};
      S.previews = (status.zeal && status.zeal.previews) || {};
      S.running = false;
      render();
    }).catch(function (e) {
      S.running = false;
      toast("The host could not run the pipeline: " + e.message);
      renderTop();
    });
  }
  function stOf(id) { return S.status && S.status.nodes[id]; }

  /* ---- rendering ----------------------------------------------------------------------------- */
  function stageLabel(id) { var s = S.stages[S.stageIx[id]]; return s ? s.label : id; }
  function stageColour(id) { return "var(--zl-flow-" + (S.stageIx[id] + 1) + ")"; }

  function build(root) {
    root.innerHTML = "";
    el.root = root;
    // the palette folds to a rail of regions on narrower screens (unless chosen otherwise), so the whole pipeline fits
    var pref = null;
    try { pref = localStorage.getItem("zeal:palette"); } catch (e) { /* ignore */ }
    if (pref === "rail" || (pref === null && window.innerWidth < 1600)) root.classList.add("zb-pal-rail");
    el.top = h("div", { class: "zb-top", role: "toolbar", "aria-label": "Board" });
    el.palette = h("aside", { class: "zb-palette", "aria-label": "Block templates" });
    el.board = h("section", { class: "zb-board", "aria-label": "The pipeline, left to right", tabindex: "-1" });
    el.inspector = h("aside", { class: "zb-inspector", "aria-label": "The selected block", "aria-live": "polite" });
    el.drawer = h("section", { class: "zb-drawer", "aria-label": "Output and code" });
    el.toast = h("div", { class: "zb-toast", role: "status", "aria-live": "polite" });
    root.appendChild(el.top);
    root.appendChild(h("div", { class: "zb-body" }, [el.palette, h("div", { class: "zb-center" }, [el.board, el.drawer]), el.inspector]));
    root.appendChild(el.toast);
    doc.addEventListener("keydown", onKey);
  }

  function render() {
    renderTop();
    renderPalette();
    renderBoard();
    renderInspector();
    renderDrawer();
  }

  function renderTop() {
    if (!el.top) return;
    var errs = 0, warns = 0;
    if (S.status) Object.keys(S.status.nodes).forEach(function (k) { var s = S.status.nodes[k]; if (s.state === "error" || s.state === "missing") errs++; if (s.warnings) warns++; });
    var status;
    if (!S.g || !S.g.nodes.length) status = h("span", { class: "zb-run", text: "Empty board" });
    else if (S.running) status = h("span", { class: "zb-run zb-run-busy", html: '<span class="zb-spin"></span>Running\u2026' });
    else if (errs) status = h("button", { type: "button", class: "zb-run zb-run-bad", html: icon("error", 14) + "<span>" + errs + (errs === 1 ? " block needs" : " blocks need") + " attention</span>", onclick: function () { var id = Object.keys(S.status.nodes).filter(function (k) { var s = S.status.nodes[k]; return s.state === "error" || s.state === "missing"; })[0]; select(id, true); } });
    else if (S.status) {
      var cached = Object.keys(S.status.nodes).filter(function (k) { return S.status.nodes[k].cached; }).length;
      status = h("span", { class: "zb-run zb-run-ok", html: icon("check", 14) + "<span>Up to date \u00b7 " + (function (sec) { return sec < 1 ? Math.round(sec * 1000) + " ms" : sec.toFixed(1) + " s"; })(+(S.status.zeal && S.status.zeal.seconds) || 0) + (cached ? " \u00b7 " + cached + " unchanged" : "") + (warns ? " \u00b7 " + warns + " with notes" : "") + "</span>" });
    } else status = h("span", { class: "zb-run", text: "Not run yet" });
    var title = S.g && S.g.title ? S.g.title : "A pipeline";
    el.top.innerHTML = "";
    el.top.appendChild(h("div", { class: "zb-title" }, [
      S.g && S.g.template ? h("span", { class: "zb-chip zb-chip-tpl", text: S.g.template.replace(/^ZEAL_/, "") }) : null,
      h("h1", { text: title })
    ]));
    el.top.appendChild(h("div", { class: "zb-top-right" }, [
      status,
      h("button", { type: "button", class: "zl-iconbtn", title: "Undo (Ctrl+Z)", "aria-label": "Undo", html: icon("undo"), disabled: !S.undo.length, onclick: undo }),
      h("button", { type: "button", class: "zl-iconbtn", title: "Redo (Shift+Ctrl+Z)", "aria-label": "Redo", html: icon("redo"), disabled: !S.redo.length, onclick: redo }),
      h("button", { type: "button", class: "zl-btn", html: icon("template") + "<span>Canvas templates</span>", onclick: openGallery }),
      h("button", { type: "button", class: "zl-btn zb-export-all", title: "Every dataset the board makes (csv, xlsx), its code (py, R, sas) and the board, in one zip", html: icon("download") + "<span>Export all</span>", onclick: function () { exportAs(null, "zip", (S.g.template || "pipeline").toLowerCase()); } }),
      h("button", { type: "button", class: "zl-btn" + (S.drawer && /^code/.test(S.panel) ? " zb-on" : ""), html: icon("code") + "<span>Code</span>", onclick: function () { toggleDrawer(/^code/.test(S.panel) ? S.panel : "code"); } }),
      h("button", { type: "button", class: "zl-btn zl-btn-primary" + (S.drawer && S.panel === "output" ? " zb-on" : ""), html: icon("table") + "<span>Output</span>", onclick: function () { toggleDrawer("output"); } })
    ]));
  }

  // block templates: the palette, by region
  function renderPalette() {
    var q = el.search ? el.search.value.trim().toLowerCase() : "";
    el.palette.innerHTML = "";
    var rail = el.root.classList.contains("zb-pal-rail");
    var fold = h("button", { type: "button", class: "zl-iconbtn zb-pal-fold", "aria-label": rail ? "Show the block templates" : "Fold the block templates", title: rail ? "Show the block templates" : "Fold the block templates", "aria-expanded": rail ? "false" : "true",
      html: icon("chevron", 14), onclick: function () { el.root.classList.toggle("zb-pal-rail"); try { localStorage.setItem("zeal:palette", el.root.classList.contains("zb-pal-rail") ? "rail" : "open"); } catch (e) { /* ignore */ } renderPalette(); } });
    if (rail) {
      el.palette.appendChild(fold);
      S.stages.forEach(function (st) {
        if (st.id === "source") return;
        el.palette.appendChild(h("button", { type: "button", class: "zb-rail-btn", style: "--zb-c:" + stageColour(st.id), title: st.label + ": its blocks", "aria-label": st.label + ": show its blocks", html: icon(st.icon, 16),
          onclick: function () { el.root.classList.remove("zb-pal-rail"); try { localStorage.setItem("zeal:palette", "open"); } catch (e) { /* ignore */ } renderPalette(); var sec = el.palette.querySelector('[data-stage="' + st.id + '"]'); if (sec) sec.scrollIntoView({ block: "start" }); } }));
      });
      return;
    }
    el.palette.appendChild(h("div", { class: "zb-pal-head" }, [h("div", { class: "zb-pal-title" }, [h("b", { text: "Block templates" }), fold]), h("span", { text: "Drag into a lane, or click to add: a block snaps into its region." })]));
    var search = h("input", { type: "search", class: "zb-input zb-search", placeholder: "Search blocks", "aria-label": "Search blocks", value: q });
    search.addEventListener("input", function () { renderPalette(); var s = el.palette.querySelector(".zb-search"); s.focus(); s.setSelectionRange(s.value.length, s.value.length); });
    el.search = search;
    el.palette.appendChild(search);
    var lanes = S.g ? lanesOf(S.g).lanes : [];
    S.stages.forEach(function (st) {
      if (st.id === "source") return;
      var items = Object.keys(S.reg).map(function (k) { return S.reg[k]; }).filter(function (b) {
        return b.zeal && b.zeal.stage === st.id && b.palette && (!q || (b.label + " " + b.help + " " + b.fn).toLowerCase().indexOf(q) >= 0);
      });
      if (!items.length) return;
      var sec = h("div", { class: "zb-pal-sec", "data-stage": st.id, style: "--zb-c:" + stageColour(st.id) }, [
        h("div", { class: "zb-pal-sec-head", html: icon(st.icon, 14) + "<span>" + esc(st.label) + "</span>" })
      ]);
      items.forEach(function (b) {
        var usable = lanes.some(function (L) { return fits(b, L); });
        var it = h("div", {
          class: "zb-pal-item" + (usable ? "" : " zb-pal-off"), tabindex: "0", role: "button", "data-fn": b.fn,
          title: b.help + (usable ? "" : " (for " + b.zeal.dataset.join(" or ") + ": no such lane on the board)"),
          "aria-label": "Add " + b.label + " (" + st.label + ")"
        }, [
          h("span", { class: "zb-ico", html: icon(b.icon || "adam", 15) }),
          h("span", { class: "zb-pal-text" }, [h("span", { class: "zb-pal-label", text: b.label }), h("span", { class: "zb-pal-for", text: b.zeal.dataset.join(" \u00b7 ") })])
        ]);
        it.addEventListener("pointerdown", function (e) { startDrag(e, { fn: b.fn }, it); });
        it.addEventListener("keydown", function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); addBlock(b.fn, laneForSelection()); } });
        sec.appendChild(it);
      });
      el.palette.appendChild(sec);
    });
  }
  function laneForSelection() {
    if (!S.selected) return null;
    var L = lanesOf(S.g).lanes.filter(function (x) { return x.chain.indexOf(S.selected) >= 0; })[0];
    return L ? L.id : null;
  }

  function summary(n) {
    var s = spec(n);
    if (!s || !s.summary) return "";
    var m = byId();
    var show = function (key) {
      var a = arr(n.args).filter(function (x) { return x.name === key; })[0];
      if (a && a.ref) { var src = m[a.ref]; return src ? (src.type === "dataset" ? src.dataset : (src.name || "the lane above").toUpperCase()) : null; }
      var v = arg(n, key);
      if (v === null || v === undefined) return null;
      var shown = R.show(v);
      return shown.length > 40 ? shown.slice(0, 39) + "\u2026" : shown;
    };
    return String(s.summary).replace(/\{(\??)([^{}?]+)(\?(!?)([^{}]*))?\}/g, function (all, opt, key, cond, neg, txt) {
      var v = /^\d+$/.test(key) ? show(arr(s.formals)[+key - 1]) : show(key);  // {1}: the first formal, as the canvas counts
      if (cond) { var has = v !== null && v !== "" && v !== "no"; return (neg ? !has : has) ? esc(txt) : ""; }
      if (v === null || v === "") return opt ? "" : '<b class="zb-val zb-val-miss">\u2026</b>';
      return '<b class="zb-val">' + esc(v) + "</b>";
    });
  }

  function renderBoard() {
    el.board.innerHTML = "";
    if (!S.g || !S.g.nodes.length) {
      el.board.appendChild(welcome());
      return;
    }
    var st = lanesOf(S.g);
    var m = byId();
    var grid = h("div", { class: "zb-grid" });
    // the regions share the width, none narrower than a card: at 1440 px the pipeline fits without scrolling
    grid.style.gridTemplateColumns = "150px repeat(" + (S.stages.length - 1) + ", minmax(170px, 1fr))";
    grid.style.minWidth = (150 + (S.stages.length - 1) * 170) + "px";
    // the regions' headers
    S.stages.forEach(function (sg, i) {
      grid.appendChild(h("div", { class: "zb-colhead", style: "--zb-c:" + stageColour(sg.id), title: sg.help }, [
        h("span", { class: "zb-step", text: String(i) }),
        h("span", { class: "zb-colhead-ico", html: icon(sg.icon, 15) }),
        h("span", { class: "zb-colhead-text" }, [h("b", { text: sg.label }), h("small", { text: sg.help })]),
        i < S.stages.length - 1 ? h("span", { class: "zb-arrow", html: icon("chevron", 14) }) : null
      ]));
    });
    st.lanes.forEach(function (L) {
      var endSt = stOf(L.chain[L.chain.length - 1]);
      var srcSt = stOf(L.source);
      var laneHead = h("div", { class: "zb-lanehead", style: "grid-column: 1 / span " + S.stages.length }, [h("div", { class: "zb-lanehead-in" }, [
        h("span", { class: "zb-lane-ds", text: L.dataset }),
        h("span", { class: "zb-lane-flow", html: (m[L.source] ? esc(m[L.source].type === "dataset" ? m[L.source].dataset : (m[L.source].name || "lane").toUpperCase()) + (srcSt && srcSt.rows ? " " + fmt(srcSt.rows) : "") : "") +
          " " + icon("arrow", 13) + " " + (endSt && endSt.state === "ok" ? "<b>" + fmt(endSt.rows) + "</b> rows \u00d7 <b>" + endSt.cols + "</b> variables" : endSt && endSt.state === "blocked" ? "waiting for a block above" : "\u2026") }),
        h("button", { type: "button", class: "zl-btn zl-btn-quiet zb-lane-prev", html: icon("eye", 14) + "<span>Preview</span>", onclick: function () { S.previewOf = L.chain[L.chain.length - 1]; S.drawer = true; S.panel = "output"; renderDrawer(); renderTop(); schedule(); } })
      ])]);
      grid.appendChild(laneHead);
      S.stages.forEach(function (sg) {
        var cell = h("div", { class: "zb-cell", "data-lane": L.id, "data-stage": sg.id, role: "group", "aria-label": L.dataset + ", " + sg.label, style: "--zb-c:" + stageColour(sg.id) });
        if (sg.id === "source") {
          sourcesOf(L).forEach(function (src) { cell.appendChild(sourceCard(src)); });
        } else {
          var ids = L.chain.filter(function (id) { return stageOf(m[id]) === sg.id; });
          ids.forEach(function (id) { cell.appendChild(card(m[id], L)); });
          if (!ids.length) cell.appendChild(h("div", { class: "zb-empty", html: icon("plus", 14) + "<span>" + esc(suggest(sg.id, L)) + "</span>" }));
        }
        grid.appendChild(cell);
      });
    });
    if (st.loose.length) {
      grid.appendChild(h("div", { class: "zb-lanehead zb-loose", style: "grid-column: 1 / span " + S.stages.length, text: "Not on the board (not part of a lane): " + st.loose.map(function (id) { return m[id].fn; }).join(", ") }));
    }
    el.board.appendChild(grid);
    drawWires(grid, st);
  }

  /* ---- wires: what each connection carries, drawn over the board ------------------------------- */
  // rows: the lane's rows from block to block; reads: a source domain a block
  // reads (EX, DS, ...); merge: another lane's data brought in (ADSL into ADAE)
  var WIRES = {
    rows: "Rows: the lane's data, from block to block",
    source: "Reads: a source domain the block reads (its variables)",
    merge: "Merge: another lane's dataset brought in (e.g. ADSL's variables into ADAE)"
  };
  function drawWires(grid, st) {
    var old = grid.querySelector(".zb-wires");
    if (old) old.remove();
    var box = grid.getBoundingClientRect();
    if (!box.width) return;
    var m = byId();
    var paths = [];
    var rel = function (r) { return { l: r.left - box.left, r: r.right - box.left, t: r.top - box.top, b: r.bottom - box.top, cy: (r.top + r.bottom) / 2 - box.top, cx: (r.left + r.right) / 2 - box.left }; };
    var curve = function (a, b) {
      var dx = Math.max(24, (b.x - a.x) / 2);
      return "M" + a.x + "," + a.y + " C" + (a.x + dx) + "," + a.y + " " + (b.x - dx) + "," + b.y + " " + b.x + "," + b.y;
    };
    st.lanes.forEach(function (L) {
      var cards = L.chain.map(function (id) { return grid.querySelector('.zb-card[data-id="' + id + '"]'); }).filter(Boolean);
      var srcEl = grid.querySelector('.zb-cell[data-lane="' + L.id + '"] [data-source="' + L.source + '"]');
      var prev = srcEl ? rel(srcEl.getBoundingClientRect()) : null;
      var prevId = L.source;
      cards.forEach(function (c) {
        var r = rel(c.getBoundingClientRect());
        if (prev) {
          var same = Math.abs(prev.cx - r.cx) < 20;
          var d = same ? "M" + (r.l + 14) + "," + prev.b + " L" + (r.l + 14) + "," + r.t
            : curve({ x: prev.r, y: prev.cy }, { x: r.l, y: r.cy });
          var a = stOf(prevId), b = stOf(c.getAttribute("data-id"));
          var lab = a && b && a.state === "ok" && b.state === "ok" && a.rows !== b.rows ? fmt(a.rows) + " \u2192 " + fmt(b.rows) : null;
          paths.push({ d: d, role: "rows", label: same ? null : lab, mid: same ? null : { x: (prev.r + r.l) / 2, y: (prev.cy + r.cy) / 2 } });
        }
        prev = r;
        prevId = c.getAttribute("data-id");
      });
      // the reads of each block: from the source card (its lane's Sources region) to the block's chip
      cards.forEach(function (c) {
        Array.prototype.forEach.call(c.querySelectorAll(".zb-read[data-reads]"), function (chip) {
          var ref = chip.getAttribute("data-reads");
          if (!ref) return;
          var s2 = grid.querySelector('.zb-cell[data-lane="' + L.id + '"] [data-source="' + ref + '"]');
          if (!s2) return;
          var a = rel(s2.getBoundingClientRect()), b = rel(chip.getBoundingClientRect());
          var role = m[ref] && m[ref].type !== "dataset" ? "merge" : "source";
          paths.push({ d: curve({ x: a.r, y: a.cy }, { x: b.l - 2, y: b.cy }), role: role, label: null });
        });
      });
    });
    var svgWrap = doc.createElement("div"); svgWrap.innerHTML = '<svg class="zb-wires" aria-hidden="true"></svg>'; var svg = svgWrap.firstChild;


    svg.setAttribute("width", box.width);
    svg.setAttribute("height", box.height);
    svg.innerHTML = "<defs>" + Object.keys(WIRES).map(function (k) {
      return '<marker id="zb-arrow-' + k + '" class="zb-arrow zb-w-' + k + '" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0,0 L10,5 L0,10 z"/></marker>';
    }).join("") + "</defs>" + paths.map(function (p) {
      return '<path class="zb-wire zb-w-' + p.role + '" d="' + p.d + '" marker-end="url(#zb-arrow-' + p.role + ')"><title>' + esc(WIRES[p.role]) + "</title></path>" +
        (p.label && p.mid ? '<g class="zb-wire-label" transform="translate(' + p.mid.x + "," + p.mid.y + ')"><rect x="' + (-(p.label.length * 3.2 + 6)) + '" y="-8" rx="8" width="' + (p.label.length * 6.4 + 12) + '" height="16"/><text text-anchor="middle" dy="3.5">' + esc(p.label) + "</text></g>" : "");
    }).join("");
    grid.appendChild(svg);
    var head = grid.querySelector(".zb-lanehead-in");
    if (head && !head.querySelector(".zb-wire-legend")) {
      var leg = h("div", { class: "zb-wire-legend", role: "note", "aria-label": "What the lines carry" }, Object.keys(WIRES).map(function (k) {
        return h("span", { title: WIRES[k], html: '<svg width="28" height="8" aria-hidden="true"><path class="zb-wire zb-w-' + k + '" d="M1,4 L27,4"/></svg>' + esc(WIRES[k].split(":")[0]) });
      }));
      head.appendChild(leg);
    }
  }
  window.addEventListener("resize", function () { var g = el.board && el.board.querySelector(".zb-grid"); if (g && S.g) drawWires(g, lanesOf(S.g)); });

  function suggest(stage, L) {
    var names = Object.keys(S.reg).map(function (k) { return S.reg[k]; }).filter(function (b) { return b.zeal && b.zeal.stage === stage && fits(b, L); }).map(function (b) { return b.label; });
    return names.length ? "Drop " + names.slice(0, 2).join(" or ") + (names.length > 2 ? ", \u2026" : "") : "Nothing for " + L.dataset + " here";
  }
  function sourcesOf(L) {
    var m = byId();
    var out = [];
    var seen = {};
    var add = function (id, role) { if (!id || seen[id] || !m[id]) return; seen[id] = true; out.push({ id: id, node: m[id], role: role }); };
    add(L.source, "rows");
    L.chain.forEach(function (cid) { arr(m[cid].args).forEach(function (a) { if (a.ref) add(a.ref, "columns"); }); });
    return out;
  }
  function sourceCard(src) {
    var n = src.node;
    var st = stOf(n.id);
    var isLane = n.type !== "dataset";
    var label = isLane ? (n.name || "lane").toUpperCase() : n.dataset;
    var sub = isLane ? "from its lane" : (S.reg.__datasets[n.dataset] || "").replace(/ \(SDTM\)$/, "");
    return h("div", { class: "zb-source" + (isLane ? " zb-source-lane" : ""), "data-source": n.id, title: src.role === "rows" ? "The rows of this lane come from " + label : "Columns come from " + label }, [
      h("span", { class: "zb-ico", html: icon(isLane ? "link" : "source", 14) }),
      h("span", { class: "zb-source-text" }, [h("b", { text: label }), h("small", { text: sub + (st && st.rows !== undefined ? " \u00b7 " + fmt(st.rows) : "") })]),
      src.role === "rows" ? h("span", { class: "zb-source-role", text: "rows" }) : null
    ]);
  }
  function card(n, L) {
    var s = spec(n);
    var st = stOf(n.id);
    var info = S.info[n.id] || {};
    var m = byId();
    var state = !st ? "wait" : st.state;
    var reads = arr(s.zeal.reads).filter(function (r) { return r.arg !== s.formals[0]; }).map(function (r) {
      var ref = refArg(n, r.arg);
      var src = ref && m[ref];
      var name = src ? (src.type === "dataset" ? src.dataset : (src.name || r.domain).toUpperCase()) : r.domain;
      return h("span", { class: "zb-read" + (src ? "" : " zb-read-miss"), "data-reads": ref || "", title: "Reads " + name + (src ? "" : " (not connected)"), text: name });
    });
    var foot;
    if (n.off) foot = h("div", { class: "zb-foot zb-foot-off", text: "skipped: rows pass through" });
    else if (state === "ok") {
      var adds = (info.adds || []).length;
      var delta = info.rows_in !== undefined && info.rows_in !== st.rows ? fmt(info.rows_in) + " \u2192 " : "";
      foot = h("div", { class: "zb-foot", html: '<span class="zb-rows">' + delta + "<b>" + fmt(st.rows) + "</b></span>" + (adds ? '<span class="zb-adds" title="' + adds + ' variables added">+' + adds + "</span>" : "") + (st.warnings ? '<span class="zb-note" title="' + esc(st.warnings.join("\n")) + '">' + icon("info", 13) + "</span>" : "") });
    } else if (state === "error" || state === "missing") foot = h("div", { class: "zb-foot zb-foot-bad", html: icon("error", 13) + "<span>" + esc(String(st.error || "").split("\n")[0]) + "</span>" });
    else if (state === "blocked") foot = h("div", { class: "zb-foot zb-foot-wait", text: "waiting for a block above" });
    else foot = h("div", { class: "zb-foot zb-foot-wait", text: S.running ? "running\u2026" : "not run yet" });
    var c = h("div", {
      class: "zb-card zb-state-" + state + (S.selected === n.id ? " zb-selected" : "") + (n.off ? " zb-off" : ""), "data-id": n.id,
      tabindex: "0", role: "button", "aria-pressed": S.selected === n.id ? "true" : "false",
      "aria-label": s.label + ", " + stageLabel(s.zeal.stage) + (state === "ok" ? ", " + st.rows + " rows" : state === "error" ? ", needs attention" : "")
    }, [
      h("div", { class: "zb-card-head" }, [
        h("span", { class: "zb-grip", html: icon("grip", 14), title: "Drag to move", "aria-hidden": "true" }),
        h("span", { class: "zb-ico", html: icon(s.icon || "adam", 15) }),
        h("span", { class: "zb-card-title", text: s.label })
      ]),
      h("div", { class: "zb-card-sum", html: summary(n) }),
      foot
    ]);
    if (reads.length) foot.appendChild(h("span", { class: "zb-reads" }, reads));
    c.addEventListener("click", function () { select(n.id); });
    c.addEventListener("pointerdown", function (e) { if (e.button === 0 && !e.target.closest("input,select,textarea")) startDrag(e, { id: n.id }, c); });
    c.addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); select(n.id); }
      if ((e.key === "Delete" || e.key === "Backspace") && e.target === c) { e.preventDefault(); removeBlock(n.id); }
      if (e.altKey && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
        e.preventDefault();
        var inStage = L.chain.filter(function (x) { return stageOf(m[x]) === s.zeal.stage; });
        var k = inStage.indexOf(n.id) + (e.key === "ArrowUp" ? -1 : 2);
        moveBlock(n.id, L.id, Math.max(0, k));
        focusCard(n.id);
      }
    });
    c.addEventListener("mouseenter", function () { highlightReads(n.id, true); });
    c.addEventListener("mouseleave", function () { highlightReads(n.id, false); });
    return c;
  }
  function focusCard(id) { var c = el.board.querySelector('.zb-card[data-id="' + id + '"]'); if (c) c.focus(); }
  function highlightReads(id, on) {
    var n = byId()[id];
    if (!n) return;
    arr(n.args).forEach(function (a) {
      if (!a.ref) return;
      Array.prototype.forEach.call(el.board.querySelectorAll('[data-source="' + a.ref + '"], .zb-card[data-id="' + a.ref + '"]'), function (x) { x.classList.toggle("zb-lit", on); });
    });
  }
  function select(id, reveal) {
    S.selected = id;
    renderBoard();
    renderInspector();
    if (reveal) { var c = el.board.querySelector('.zb-card[data-id="' + id + '"]'); if (c) c.scrollIntoView({ block: "nearest", inline: "center", behavior: "smooth" }); }
    if (id && !(S.previews[id])) schedule();
  }

  function welcome() {
    var w = h("div", { class: "zb-welcome" }, [
      h("div", { class: "zb-welcome-mark", html: icon("zeal", 28) }),
      h("h2", { text: "Start from a canvas template" }),
      h("p", { text: "A template is a whole pipeline: its datasets as lanes, its blocks in their regions, from the SDTM sources on the left to the finished dataset on the right. Every block stays editable." })
    ]);
    w.appendChild(gallery(true));
    return w;
  }

  /* ---- the inspector ------------------------------------------------------------------------------ */
  function renderInspector() {
    var c = el.inspector;
    c.innerHTML = "";
    var n = S.selected && S.g ? byId()[S.selected] : null;
    el.root.classList.toggle("zb-has-sel", !!n);
    if (!n) {
      c.appendChild(h("div", { class: "zb-insp-empty" }, [
        h("span", { html: icon("info", 22) }),
        h("p", { html: "<b>Select a block</b> to see what it does, what it uses, what it adds, and to change its settings." }),
        h("p", { class: "zb-muted", text: "Left to right: the data comes in as SDTM, each region does one kind of task, the dataset comes out at the right." })
      ]));
      return;
    }
    var s = spec(n);
    var st = stOf(n.id) || {};
    var info = S.info[n.id] || {};
    var m = byId();
    var head = h("div", { class: "zb-insp-head", style: "--zb-c:" + stageColour(s.zeal.stage) }, [
      h("span", { class: "zb-ico zb-ico-lg", html: icon(s.icon || "adam", 20) }),
      h("div", {}, [
        h("h2", { text: s.label }),
        h("div", { class: "zb-insp-meta" }, [h("span", { class: "zb-chip", text: stageLabel(s.zeal.stage) }), h("code", { text: s.fn + "()" })])
      ]),
      h("button", { type: "button", class: "zl-iconbtn", "aria-label": "Close", title: "Close", html: icon("close"), onclick: function () { select(null); } })
    ]);
    c.appendChild(head);
    c.appendChild(section("What it does", [h("p", { text: s.help })]));

    // what it uses
    var uses = [];
    arr(s.zeal.reads).forEach(function (r) {
      var isInput = r.arg === s.formals[0];
      var ref = isInput ? n.input : refArg(n, r.arg);
      var src = ref && m[ref];
      var sst = ref && stOf(ref);
      var name = src ? (src.type === "dataset" ? src.dataset : (src.name || r.domain).toUpperCase()) : r.domain;
      uses.push(h("div", { class: "zb-use" }, [
        h("div", { class: "zb-use-head" }, [
          h("span", { class: "zb-read" + (src ? "" : " zb-read-miss"), text: name }),
          h("span", { class: "zb-muted", text: (isInput ? "its rows" : "columns from it") + (sst && sst.rows !== undefined ? " \u00b7 " + fmt(sst.rows) + " rows" : src ? "" : " \u00b7 not connected") })
        ]),
        h("div", { class: "zb-vars" }, r.vars.map(function (v) { return h("code", { class: "zb-var", text: v }); }))
      ]));
    });
    if (uses.length) c.appendChild(section("Uses", uses));
    var needs = arr(info.needs).filter(function (x) { return x.name !== "USUBJID" && x.name !== "STUDYID"; });
    if (needs.length) {
      c.appendChild(section("Needs from earlier steps", [h("div", { class: "zb-needs" }, needs.map(function (x) {
        var from = x.from && m[x.from];
        var who = from ? (from.type === "dataset" ? from.dataset : (spec(from) || {}).label) : null;
        return h("div", { class: "zb-need" + (x.ok === false ? " zb-need-bad" : "") }, [
          h("span", { html: icon(x.ok === false ? "error" : "check", 13) }),
          h("code", { text: x.name }),
          h("span", { class: "zb-muted", text: x.ok === false ? "missing: add the block deriving it to an earlier region" : who ? "from " + who : "" })
        ]);
      }))]));
    }
    // settings
    var edits = arr(s.args).filter(function (a) { return a.editor !== "data"; }).map(function (a) { return editor(n, a); });
    if (edits.length) c.appendChild(section("Settings", edits));
    // adds
    if (info.adds && info.adds.length) {
      var tbl = h("div", { class: "zb-adds-list" });
      info.adds.forEach(function (v) {
        var total = v.filled + v.missing;
        var pct = total ? Math.round(100 * v.filled / total) : 0;
        var ex = v.values ? v.values.map(function (p) { return p[0] + " (" + fmt(p[1]) + ")"; }).join(", ") + (v.distinct > v.values.length ? ", \u2026" : "")
          : v.range ? (v.range[0] === v.range[1] ? String(v.range[0]) : v.range[0] + " to " + v.range[1]) : "all missing";
        var row = h("details", { class: "zb-add" }, [
          h("summary", {}, [
            h("code", { class: "zb-var", text: v.name }),
            h("span", { class: "zb-add-label", text: v.label || "" }),
            h("span", { class: "zb-fill", title: fmt(v.filled) + " filled, " + fmt(v.missing) + " missing", html: '<i style="width:' + pct + '%"></i>' }),
            h("span", { class: "zb-add-ex", text: ex })
          ]),
          h("p", { class: "zb-rule", html: "<b>Rule</b> " + esc(v.rule || "as the block says") + "<br><b>Filled</b> " + fmt(v.filled) + " of " + fmt(total) })
        ]);
        tbl.appendChild(row);
      });
      c.appendChild(section("Adds " + info.adds.length + (info.adds.length === 1 ? " variable" : " variables"), [tbl]));
    }
    // result
    var res = [];
    if (n.off) res.push(h("p", { class: "zb-muted", text: "Skipped: the rows pass through unchanged." }));
    else if (st.state === "ok") {
      res.push(h("p", { html: (info.rows_in !== undefined ? fmt(info.rows_in) + " rows in, " : "") + "<b>" + fmt(st.rows) + "</b> rows out, " + st.cols + " columns" + (st.cached ? " \u00b7 unchanged since the last run" : " \u00b7 " + st.ms + " ms") }));
      arr(st.warnings).forEach(function (w) { res.push(h("p", { class: "zb-msg zb-msg-note", html: icon("info", 14) + "<span>" + esc(w) + "</span>" })); });
    } else if (st.state === "error" || st.state === "missing") res.push(h("p", { class: "zb-msg zb-msg-bad", html: icon("error", 14) + "<span>" + esc(st.error) + "</span>" }));
    else if (st.state === "blocked") res.push(h("p", { class: "zb-muted", text: "Waiting: a block above needs attention first." }));
    c.appendChild(section("Result", res));
    c.appendChild(h("div", { class: "zb-insp-actions" }, [
      h("button", { type: "button", class: "zl-btn", html: icon("eye", 14) + "<span>Preview its rows</span>", onclick: function () { S.previewOf = n.id; S.drawer = true; S.panel = "output"; renderTop(); renderDrawer(); schedule(); } }),
      s.zeal.stage !== "start" ? h("button", { type: "button", class: "zl-btn", text: n.off ? "Include" : "Skip", onclick: function () { toggleOff(n.id); } }) : null,
      s.zeal.stage !== "start" ? h("button", { type: "button", class: "zl-btn zb-danger", html: icon("trash", 14) + "<span>Remove</span>", onclick: function () { removeBlock(n.id); } }) : null
    ]));
  }
  function section(title, kids) { return h("section", { class: "zb-sec" }, [h("h3", { text: title })].concat(kids)); }

  // an argument's editor: what the canvas's editors write, as plain controls
  function editor(n, a) {
    var value = arg(n, a.name);
    var set = function (v) { editArg(n.id, a.name, v); };
    var field = function (ctl, note) { return h("label", { class: "zb-field" }, [h("span", { class: "zb-field-label", text: a.label }), ctl, note ? h("small", { class: "zb-muted", text: note }) : null]); };
    var ed = a.editor;
    if (ed === "bool") {
      var r = R.read(value);
      var on = r && r.v === true;
      var sw = h("input", { type: "checkbox", class: "zb-switch", role: "switch", checked: on, "aria-label": a.label });
      sw.addEventListener("change", function () { set(sw.checked ? "TRUE" : "FALSE"); });
      return h("label", { class: "zb-field zb-field-row" }, [sw, h("span", { class: "zb-field-label", text: a.label })]);
    }
    if (ed === "number") {
      var ni = h("input", { type: "number", class: "zb-input", step: "any", value: value === null ? "" : R.show(value) });
      ni.addEventListener("change", function () { set(ni.value === "" ? null : String(+ni.value)); });
      return field(ni);
    }
    if (ed === "choice") {
      var sel = h("select", { class: "zb-input" });
      arr(a.choices).forEach(function (c) { sel.appendChild(h("option", { value: c, text: R.show(c), selected: c === value })); });
      if (value !== null && arr(a.choices).indexOf(value) < 0) sel.appendChild(h("option", { value: value, text: R.show(value), selected: true }));
      sel.addEventListener("change", function () { set(sel.value); });
      return field(sel);
    }
    if (ed === "text") {
      var ti = h("input", { type: "text", class: "zb-input", value: value === null ? "" : R.show(value) });
      ti.addEventListener("change", function () { set(ti.value === "" ? null : R.str(ti.value)); });
      return field(ti);
    }
    if (ed === "strings" || ed === "columns") {
      var vals = R.strings(value);
      if (vals) {
        var box = h("div", { class: "zb-tags" });
        vals.forEach(function (v, k) {
          box.appendChild(h("span", { class: "zb-tag" }, [h("code", { text: v }), h("button", { type: "button", "aria-label": "Remove " + v, html: icon("close", 11), onclick: function () { var x = vals.slice(); x.splice(k, 1); set(R.vec(x)); } })]));
        });
        var add = h("input", { type: "text", class: "zb-input zb-tag-input", placeholder: "Add\u2026", "aria-label": "Add to " + a.label });
        add.addEventListener("keydown", function (e) { if (e.key === "Enter" && add.value.trim()) { e.preventDefault(); set(R.vec(vals.concat([add.value.trim()]))); } });
        box.appendChild(add);
        return field(box);
      }
    }
    if (ed === "named") {
      var pairs = R.pairs(value);
      if (pairs) {
        var t = h("div", { class: "zb-pairs" });
        var write = function () { set(R.named(pairs.filter(function (p) { return p[0]; }))); };
        pairs.forEach(function (p, k) {
          var kI = h("input", { type: "text", class: "zb-input zb-mono", value: p[0], "aria-label": "Key" });
          var vI = h("input", { type: "text", class: "zb-input", value: p[1], "aria-label": "Value" });
          kI.addEventListener("change", function () { pairs[k][0] = kI.value.trim(); write(); });
          vI.addEventListener("change", function () { pairs[k][1] = vI.value; write(); });
          t.appendChild(h("div", { class: "zb-pair" }, [kI, h("span", { html: icon("arrow", 12) }), vI,
            h("button", { type: "button", class: "zl-iconbtn", "aria-label": "Remove " + p[0], html: icon("close", 12), onclick: function () { pairs.splice(k, 1); write(); } })]));
        });
        t.appendChild(h("button", { type: "button", class: "zl-btn zl-btn-quiet", html: icon("plus", 13) + "<span>Add a row</span>", onclick: function () { pairs.push(["", ""]); renderPairsAdd(t, pairs, write); } }));
        return field(t);
      }
    }
    // anything else: the R literal itself (e.g. 45 or c(45, 65))
    var ci = h("input", { type: "text", class: "zb-input zb-mono", value: value === null ? "" : value, placeholder: a.placeholder || "a value" });
    ci.addEventListener("change", function () { set(ci.value.trim() || null); });
    return field(ci, R.read(ci.value) ? null : "This is R code: Zeal only reads values (numbers, texts, c(\u2026) lists).");
  }
  function renderPairsAdd(t, pairs, write) {
    var kI = h("input", { type: "text", class: "zb-input zb-mono", placeholder: "key", "aria-label": "New key" });
    var vI = h("input", { type: "text", class: "zb-input", placeholder: "value", "aria-label": "New value" });
    var done = function () { if (kI.value.trim()) { pairs[pairs.length - 1] = [kI.value.trim(), vI.value]; write(); } };
    kI.addEventListener("change", done);
    vI.addEventListener("change", done);
    t.insertBefore(h("div", { class: "zb-pair" }, [kI, h("span", { html: icon("arrow", 12) }), vI]), t.lastChild);
    kI.focus();
  }

  /* ---- the drawer: output rows and Python code ------------------------------------------------------ */
  function toggleDrawer(panel) {
    if (S.drawer && S.panel === panel) S.drawer = false; else { S.drawer = true; S.panel = panel; }
    renderTop();
    renderDrawer();
    if (S.drawer && panel === "output") schedule();
    if (S.drawer && S.status && ((panel === "code-r" && !S.status.code_r) || (panel === "code-sas" && !S.status.code_sas))) schedule();
  }
  function renderDrawer() {
    var d = el.drawer;
    d.innerHTML = "";
    d.hidden = !S.drawer;
    if (!S.drawer || !S.g) return;
    var m = byId();
    var tabs = h("div", { class: "zb-drawer-head" }, [
      h("button", { type: "button", class: "zb-tab" + (S.panel === "output" ? " zb-tab-on" : ""), text: "Output", onclick: function () { S.panel = "output"; renderDrawer(); renderTop(); } }),
      h("button", { type: "button", class: "zb-tab" + (S.panel === "code" ? " zb-tab-on" : ""), text: "Python", onclick: function () { S.panel = "code"; renderDrawer(); renderTop(); } }),
      h("button", { type: "button", class: "zb-tab" + (S.panel === "code-r" ? " zb-tab-on" : ""), text: "R", onclick: function () { S.panel = "code-r"; renderDrawer(); renderTop(); if (S.status && !S.status.code_r) schedule(); } }),
      h("button", { type: "button", class: "zb-tab" + (S.panel === "code-sas" ? " zb-tab-on" : ""), text: "SAS", onclick: function () { S.panel = "code-sas"; renderDrawer(); renderTop(); if (S.status && !S.status.code_sas) schedule(); } }),
      h("span", { class: "zb-grow" }),
      h("button", { type: "button", class: "zl-iconbtn", "aria-label": "Close", html: icon("close"), onclick: function () { S.drawer = false; renderDrawer(); renderTop(); } })
    ]);
    d.appendChild(tabs);
    if (S.panel === "code" || S.panel === "code-r" || S.panel === "code-sas") {
      var lang = S.panel === "code" ? "py" : S.panel === "code-r" ? "R" : "sas";
      var code = !S.status ? "# not run yet" : lang === "py" ? (S.status.code_python || S.status.code) : lang === "R" ? (S.status.code_r || "# generating the R program\u2026") : (S.status.code_sas || "/* generating the SAS program\u2026 */");
      var what = { py: "The board as a Python script: the same blocks, in the same order, calling the zeal_sdtm package",
        R: "The same pipeline as a standalone base-R program (no packages): the rules of Zeal's blocks, for double programming and review",
        sas: "The same pipeline as a standalone SAS program (DATA steps, PROC SORT / SQL / FCMP), for double programming" }[lang];
      d.appendChild(h("div", { class: "zb-code-actions" }, [
        h("span", { class: "zb-muted", text: what }),
        h("button", { type: "button", class: "zl-btn", html: icon("download", 14) + "<span>Download</span>", onclick: function () { download((S.g.template || "pipeline").toLowerCase() + "." + lang, code, "text/plain"); } })
      ]));
      d.appendChild(h("pre", { class: "zl-code zb-code", text: code }));
      return;
    }
    var id = S.previewOf && m[S.previewOf] ? S.previewOf : null;
    var pv = id && S.previews[id];
    var n = id && m[id];
    var label = n ? (spec(n) ? spec(n).label : n.dataset) : "";
    var bar = h("div", { class: "zb-code-actions" }, [
      h("span", { html: n ? "<b>" + esc(label) + "</b>" + (pv ? " \u00b7 " + fmt(pv.total) + " rows \u00d7 " + pv.columns.length + " columns, the first " + Math.min(50, pv.total) + " shown" : "") : "Preview a lane or a block" }),
      n ? h("span", { class: "zb-export" }, ["csv", "json"].map(function (f) {
        return h("button", { type: "button", class: "zl-btn", title: "This block's rows as " + f.toUpperCase(), html: icon("download", 14) + "<span>" + f.toUpperCase() + "</span>",
          onclick: function () { exportAs(id, f, (n.name || label).toLowerCase().replace(/\W+/g, "_")); } });
      })) : null
    ]);
    d.appendChild(bar);
    if (!pv) { d.appendChild(h("p", { class: "zb-muted zb-pad", text: S.running ? "Running\u2026" : "No rows: the block has not run, or it needs attention." })); return; }
    var wrap = h("div", { class: "zb-table-wrap" });
    var t = h("table", { class: "zb-table" });
    var thead = h("thead", {}, [h("tr", {}, pv.columns.map(function (c) { return h("th", { title: c.l || "" }, [h("code", { text: c.n }), c.l ? h("small", { text: c.l }) : null]); }))]);
    var tbody = h("tbody", {}, pv.rows.map(function (r) { return h("tr", {}, r.map(function (v) { return h("td", { class: v === null ? "zb-na" : typeof v === "number" ? "zb-num" : "", text: v === null ? "\u00b7" : String(v) }); })); }));
    t.appendChild(thead);
    t.appendChild(tbody);
    wrap.appendChild(t);
    d.appendChild(wrap);
  }
  function download(name, text, type) {
    var a = h("a", { href: URL.createObjectURL(new Blob([text], { type: type })), download: name });
    doc.body.appendChild(a);
    a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 0);
  }
  // any format of a block's value, the code, or everything (zip): POST /api/export
  function exportAs(id, format, name) {
    fetch(Z.url ? Z.url("/api/export") : "/api/export", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ graph: S.g, node: id, name: name, format: format }) })
      .then(function (r) { if (!r.ok) return r.json().then(function (j) { throw new Error(j.error || "the host could not export it"); }); return r.blob(); })
      .then(function (b) {
        var a = h("a", { href: URL.createObjectURL(b), download: name + "." + format });
        doc.body.appendChild(a); a.click();
        setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 0);
      })
      .catch(function (e) { toast(e.message); });
  }
  function exportCsv(id, name) {
    fetch(Z.url ? Z.url("/api/export") : "/api/export", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ graph: S.g, node: id, name: name }) })
      .then(function (r) { if (!r.ok) throw new Error("the host could not export it"); return r.text(); })
      .then(function (t) { download(name + ".csv", t, "text/csv"); })
      .catch(function (e) { toast(e.message); });
  }

  /* ---- canvas templates: the gallery ------------------------------------------------------------- */
  function gallery(inline) {
    var g = h("div", { class: "zb-gallery" + (inline ? " zb-gallery-inline" : "") });
    // grouped by category (Start here, End to end, SDTM, ADaM), featured templates first in each
    var cats = [];
    S.cfg.templates.forEach(function (t) { var c = t.category || "Templates"; if (cats.indexOf(c) < 0) cats.push(c); });
    var order = {};
    S.cfg.templates.forEach(function (t, i) { order[t.id] = i; });
    var sorted = S.cfg.templates.slice().sort(function (a, b) {
      var ca = cats.indexOf(a.category || "Templates"), cb = cats.indexOf(b.category || "Templates");
      return ca - cb || (b.featured ? 1 : 0) - (a.featured ? 1 : 0) || order[a.id] - order[b.id];
    });
    var lastCat = null;
    sorted.forEach(function (t) {
      var cat = t.category || "Templates";
      if (cats.length > 1 && cat !== lastCat) { g.appendChild(h("h3", { class: "zb-gallery-cat", text: cat })); lastCat = cat; }
      var map = h("div", { class: "zb-minimap", "aria-hidden": "true" }, S.stages.map(function (sg) {
        var k = sg.id === "source" ? t.sources.length : t.stages[sg.id] || 0;
        return h("span", { class: "zb-mm" + (k ? "" : " zb-mm-0"), style: "--zb-c:" + stageColour(sg.id), title: sg.label + ": " + k, text: k ? String(k) : "" });
      }));
      g.appendChild(h("button", { type: "button", class: "zb-tpl", "data-template": t.id, onclick: function () { useTemplate(t.id); } }, [
        h("div", { class: "zb-tpl-head" }, [h("span", { class: "zb-ico zb-ico-lg", html: icon(t.icon || "template", 20) }), h("div", {}, [h("b", { text: t.title }), h("div", { class: "zb-tpl-lanes" }, t.lanes.map(function (l) { return h("span", { class: "zb-chip", text: l }); }).concat([h("span", { class: "zb-muted", text: t.blocks + " blocks" })]))])]),
        h("p", { text: t.description }),
        map
      ]));
    });
    return g;
  }
  function openGallery() {
    closeGallery();
    var d = h("dialog", { class: "zl-dialog zb-gallery-dialog", id: "zb-gallery", "aria-label": "Canvas templates" }, [
      h("div", { class: "zl-dialog-head" }, [h("b", { text: "Canvas templates" }), h("span", { text: "Whole pipelines to start from. The board you have now stays in Undo." }),
        h("button", { type: "button", class: "zl-iconbtn", "aria-label": "Close", html: icon("close"), onclick: closeGallery })]),
      gallery(false)
    ]);
    d.addEventListener("close", function () { d.remove(); });
    d.addEventListener("click", function (e) { if (e.target === d) closeGallery(); });
    doc.body.appendChild(d);
    d.showModal();
  }
  function closeGallery() { var d = doc.getElementById("zb-gallery"); if (d) { if (d.open) d.close(); d.remove(); } }

  /* ---- drag and drop: snapping into regions -------------------------------------------------------- */
  var drag = null;
  function startDrag(e, what, source) {
    if (e.button !== 0) return;
    var x0 = e.clientX, y0 = e.clientY;
    var started = false;
    var s = what.fn ? S.reg[what.fn] : spec(byId()[what.id]);
    var move = function (ev) {
      if (!started) {
        if (Math.abs(ev.clientX - x0) + Math.abs(ev.clientY - y0) < 5) return;
        started = true;
        drag = { what: what, spec: s, ghost: h("div", { class: "zb-ghost", style: "--zb-c:" + stageColour(s.zeal.stage), html: icon(s.icon || "adam", 15) + "<span>" + esc(s.label) + "</span>" }) };
        doc.body.appendChild(drag.ghost);
        doc.body.classList.add("zb-dragging");
        if (what.id) source.classList.add("zb-drag-src");
        markTargets(s);
      }
      drag.ghost.style.transform = "translate(" + (ev.clientX + 12) + "px," + (ev.clientY + 8) + "px)";
      hover(ev.clientX, ev.clientY);
    };
    var up = function (ev) {
      doc.removeEventListener("pointermove", move);
      doc.removeEventListener("pointerup", up);
      if (!started) { if (what.fn) addBlock(what.fn, laneForSelection()); return; }
      var t = drag.target;
      drag.ghost.remove();
      doc.body.classList.remove("zb-dragging");
      source.classList.remove("zb-drag-src");
      clearMarks();
      drag = null;
      if (!t) { if (what.id) render(); return; }
      if (what.fn) addBlock(what.fn, t.lane, t.at);
      else moveBlock(what.id, t.lane, t.at);
    };
    doc.addEventListener("pointermove", move);
    doc.addEventListener("pointerup", up);
  }
  function markTargets(s) {
    Array.prototype.forEach.call(el.board.querySelectorAll(".zb-cell"), function (c) {
      var L = lanesOf(S.g).lanes.filter(function (x) { return x.id === c.getAttribute("data-lane"); })[0];
      if (c.getAttribute("data-stage") === s.zeal.stage) c.classList.add(L && fits(s, L) ? "zb-cell-can" : "zb-cell-no");
      else c.classList.add("zb-cell-dim");
    });
  }
  function clearMarks() {
    Array.prototype.forEach.call(el.board.querySelectorAll(".zb-cell"), function (c) { c.classList.remove("zb-cell-can", "zb-cell-no", "zb-cell-dim", "zb-cell-target"); });
    Array.prototype.forEach.call(el.board.querySelectorAll(".zb-insert"), function (x) { x.remove(); });
  }
  // the pointer over any region of a lane: the block's own region of that lane is the target (it snaps)
  function hover(x, y) {
    Array.prototype.forEach.call(el.board.querySelectorAll(".zb-insert"), function (i) { i.remove(); });
    Array.prototype.forEach.call(el.board.querySelectorAll(".zb-cell-target"), function (c) { c.classList.remove("zb-cell-target"); });
    drag.target = null;
    var under = doc.elementFromPoint(x, y);
    var cell = under && under.closest && under.closest(".zb-cell");
    if (!cell) return;
    var lane = cell.getAttribute("data-lane");
    var own = el.board.querySelector('.zb-cell[data-lane="' + lane + '"][data-stage="' + drag.spec.zeal.stage + '"]');
    if (!own || own.classList.contains("zb-cell-no")) return;
    own.classList.add("zb-cell-target");
    var cards = Array.prototype.filter.call(own.querySelectorAll(".zb-card"), function (c) { return !drag.what.id || c.getAttribute("data-id") !== drag.what.id; });
    var at = cards.length;
    if (cell === own) cards.forEach(function (c, k) { var r = c.getBoundingClientRect(); if (at === cards.length && y < r.top + r.height / 2) at = k; });
    var bar = h("div", { class: "zb-insert" });
    if (at < cards.length) own.insertBefore(bar, cards[at]); else own.appendChild(bar);
    drag.target = { lane: lane, at: at };
  }

  /* ---- keys, toast, storage ------------------------------------------------------------------------ */
  function onKey(e) {
    if (e.target.closest && e.target.closest("input, textarea, select, dialog")) return;
    var mod = e.ctrlKey || e.metaKey;
    if (mod && e.key.toLowerCase() === "z") { e.preventDefault(); if (e.shiftKey) redo(); else undo(); }
    if (mod && e.key.toLowerCase() === "y") { e.preventDefault(); redo(); }
    if (e.key === "Escape" && S.selected) select(null);
  }
  var toastTimer = 0;
  function toast(msg) {
    if (!msg || !el.toast) return;
    el.toast.textContent = msg;
    el.toast.classList.add("zb-toast-on");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.toast.classList.remove("zb-toast-on"); }, 3200);
  }
  function save() { try { localStorage.setItem(KEY, JSON.stringify(S.g)); } catch (e) { /* full or off */ } }

  /* ---- start ----------------------------------------------------------------------------------- */
  function start(cfg) {
    S.cfg = cfg;
    cfg.registry.blocks.forEach(function (b) { S.reg[b.fn] = b; });
    Object.defineProperty(S.reg, "__datasets", { value: cfg.registry.datasets, enumerable: false });
    S.stages = cfg.registry.zeal.stages;
    S.stages.forEach(function (s, i) { S.stageIx[s.id] = i; });
    build(doc.getElementById("zl-board"));
    var saved = null;
    try { saved = JSON.parse(localStorage.getItem(KEY) || "null"); } catch (e) { saved = null; }
    if (saved && saved.nodes && saved.nodes.length) loadGraph(saved);
    else if (cfg.templates && cfg.templates.length) { useTemplate((cfg.templates.filter(function (t) { return t.default; })[0] || cfg.templates[0]).id); } else { S.g = { version: 1, packages: [], nodes: [], result: null, template: null, title: null }; render(); }
  }
  window.ZealBoard = { state: S, lanesOf: lanesOf, useTemplate: useTemplate, addBlock: addBlock, moveBlock: moveBlock, removeBlock: removeBlock, select: select, R: R };
  Z.ready.then(start);
})();
