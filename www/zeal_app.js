/*
 * Zeal's app: the pages drawn in the browser (zeal/appframe.py writes their
 * markup), the same on the host (/app) and in the offline page (index.html):
 *
 *   the data      the page's sources: the study's data, the sample studies
 *                 (offline: chosen in the Data dialog, with your own CSV
 *                 files; on the host the Data dialog loads other data)
 *   the filters   the sidebar's, shared by the pages as teal's filter panel
 *                 was (SEX and AGE first; the safety pages on the safety
 *                 population, SAFFL = "Y"; the efficacy pages on the
 *                 intent-to-treat population, ITTFL = "Y"); any column of
 *                 ADSL can be added
 *   the pages     Learn ARD, Why ARD and the Visualizations (zeal_pages.js),
 *                 the Data Table, the Variable Browser, the exploratory
 *                 modules and each TLG module's page (below)
 *   the tools     Add to report and the Report menu (preview, download),
 *                 Show code, the snapshot and filter managers
 *
 * window.ZealApp.start(data, opts) once the page's data are read; the shell
 * (zeal_shell.js) shows a page and says so ("zeal:shown"). Gen 4: the R
 * package's offline app script (inst/offline), renamed and restyled, without
 * Bootstrap (native dialogs) and with the host as a source of data.
 *
 * SPDX-License-Identifier: MIT
 */
(function () {
  "use strict";
  var doc = document;
  var P, E, HL, OFF, C, h, svg, esc;
  var $ = function (sel, el) { return (el || doc).querySelector(sel); };
  var $$ = function (sel, el) { return Array.prototype.slice.call((el || doc).querySelectorAll(sel)); };
  var arr = function (x) { return Array.isArray(x) ? x : x === null || x === undefined ? [] : [x]; };
  var D = null;
  var O = {};
  var S = { source: null, where: {}, range: {}, keepNA: {}, report: [], modState: {}, pane: null, built: {}, learnCache: {} };
  var MODS = {};

  function load(key, dflt) { try { var v = localStorage.getItem("zeal:" + key); return v === null ? dflt : JSON.parse(v); } catch (e) { return dflt; } }
  function save(key, v) { try { localStorage.setItem("zeal:" + key, JSON.stringify(v)); } catch (e) { /* ignore */ } }
  function slug(x) { return String(x).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, ""); }
  function fmtInt(n) { return Number(n).toLocaleString("en-US"); }
  function toast(text) {
    var t = h("div", { class: "za-toast", role: "status", text: text });
    doc.body.appendChild(t);
    setTimeout(function () { t.remove(); }, 2400);
  }
  function icon(name, size) { return window.Zeal && window.Zeal.icon ? window.Zeal.icon(name, size) : ""; }

  /* ---- Data, filters ------------------------------------------------------------------------ */

  function source() { return D.sources.filter(function (s) { return s.key === S.source; })[0] || D.sources[0]; }
  function datasets(src) {
    return ["ADSL", "ADAE", "ADTTE", "ADLB", "ADVS", "ADEG", "ADCM", "ADEX", "ADRS"].filter(function (n) { return (src || source())[n]; });
  }
  function isSafety(pane) { return !!(pane && pane.classList.contains("za-pop-safety")); }
  function isEfficacy(pane) { return !!(pane && pane.classList.contains("za-pop-efficacy")); }
  // the engine's filters: the sidebar's, and the page's population (safety: SAFFL, efficacy: ITTFL)
  function filters(pane) {
    var f = { where: JSON.parse(JSON.stringify(S.where)), range: JSON.parse(JSON.stringify(S.range)), keepNA: S.keepNA };
    if (isSafety(pane || S.pane) && source().ADSL.cols.SAFFL) f.where.SAFFL = ["Y"];
    if (isEfficacy(pane || S.pane) && source().ADSL.cols.ITTFL) f.where.ITTFL = ["Y"];
    return f;
  }
  function mask(pane) { return E.subjects(source(), filters(pane)); }
  function nKept(m) { var k = 0; for (var i = 0; i < m.length; i++) if (m[i]) k++; return k; }
  function colInfo(tab, name) {
    var c = tab.cols[name];
    return c ? { name: name, type: c.t === "n" ? "numeric" : "factor", label: c.label || name, col: c } : null;
  }
  // a dataset's rows of the kept subjects, as a data frame (level values), with the subjects' rows of ADSL
  function rowsOf(name, m, vars) {
    var src = source();
    var tab = src[name];
    if (!tab) return null;
    var rows = [];
    if (name === "ADSL") { for (var i = 0; i < tab.n; i++) if (m[i]) rows.push(i); }
    else { for (var j = 0; j < tab.n; j++) { var s = tab.subject[j]; if (s >= 0 && m[s]) rows.push(j); } }
    var df = E.frame(tab, vars || Object.keys(tab.cols), rows);
    df.subj_ = name === "ADSL" ? rows.slice() : rows.map(function (r) { return tab.subject[r]; });
    return df;
  }
  function adslOf(name, subj) {
    var c = source().ADSL.cols[name];
    return subj.map(function (s) { return c ? E.levelOf(c, s) : null; });
  }
  function levelsIn(c, values) {
    var seen = {};
    values.forEach(function (v) { if (v !== null && v !== undefined) seen[v] = true; });
    return c && c.l ? arr(c.l).filter(function (l) { return seen[l]; }) : Object.keys(seen).sort();
  }
  function filterCode(pane) {
    var f = filters(pane);
    var q = function (x) { return '"' + String(x).replace(/"/g, '\\"') + '"'; };
    var parts = [];
    Object.keys(f.where).forEach(function (v) { var l = f.where[v]; parts.push(v + (l.length === 1 ? " == " + q(l[0]) : " %in% c(" + l.map(q).join(", ") + ")")); });
    Object.keys(f.range).forEach(function (v) { var r = f.range[v]; parts.push(v + " >= " + r[0] + " & " + v + " <= " + r[1]); });
    if (!parts.length) return "";
    return "# the filters of the sidebar\nADSL <- dplyr::filter(ADSL, " + parts.join(", ") + ")\n";
  }

  /* ---- The sidebar: the data summary and the filters -------------------------------------------- */

  function side(pane) {
    var box = $(".za-side-in", pane);
    if (!box) return;
    var src = source();
    var m = mask(pane);
    box.innerHTML = "";
    var summary = h("table", { class: "za-summary" }, [
      h("thead", null, [h("tr", null, [h("th", { text: "Data" }), h("th", { class: "tn-num", text: "Obs" }), h("th", { class: "tn-num", text: "Subjects" })])]),
      h("tbody", null, datasets(src).map(function (n) {
        var tab = src[n];
        var obs = 0, subj = {};
        if (n === "ADSL") { obs = nKept(m); }
        else for (var j = 0; j < tab.n; j++) { var s = tab.subject[j]; if (s >= 0 && m[s]) { obs++; subj[s] = true; } }
        var ns = n === "ADSL" ? obs : Object.keys(subj).length;
        return h("tr", null, [h("td", { text: n }), h("td", { class: "tn-num", text: fmtInt(obs) + "/" + fmtInt(tab.n) }), h("td", { class: "tn-num", text: fmtInt(ns) })]);
      }))
    ]);
    box.appendChild(acc("Active data", summary, "summary"));
    var list = h("div", { class: "za-filters" });
    var fixed = function (v, text, why) {
      list.appendChild(h("div", { class: "za-filter-card za-filter-fixed", title: why }, [
        h("div", { class: "za-filter-head" }, [h("span", { class: "za-filter-ds", text: "ADSL" }), h("b", { text: v }), h("span", { class: "za-grow" }), h("span", { class: "za-filter-tag", text: "this page" })]),
        h("p", { class: "za-filter-fixed-text", text: text })
      ]));
    };
    if (isSafety(pane) && src.ADSL.cols.SAFFL) fixed("SAFFL", "Y: the safety population", "The safety pages start on the safety population");
    if (isEfficacy(pane) && src.ADSL.cols.ITTFL) fixed("ITTFL", "Y: the intent-to-treat population", "The efficacy pages start on the intent-to-treat population");
    var vars = Object.keys(S.where).concat(Object.keys(S.range));
    vars.forEach(function (v) { list.appendChild(filterCard(v)); });
    var free = Object.keys(src.ADSL.cols).filter(function (v) { return v !== "USUBJID" && vars.indexOf(v) < 0; });
    var add = h("select", { class: "zl-select za-filter-add", "aria-label": "Add a filter variable" }, [h("option", { value: "", text: "Add a filter variable (ADSL)\u2026" })].concat(free.map(function (v) {
      var c = src.ADSL.cols[v];
      return h("option", { value: v, text: v + (c.label && c.label !== v ? ": " + c.label : "") });
    })));
    add.addEventListener("change", function () {
      var v = add.value;
      if (!v) return;
      var c = src.ADSL.cols[v];
      if (c.t === "n") S.range[v] = numRange(c); else S.where[v] = allLevels(c);
      refilter();
    });
    var n = nKept(m);
    var reset = h("button", { type: "button", class: "za-link", text: "Reset", onclick: function () { S.where = {}; S.range = {}; S.keepNA = {}; defaults(); refilter(); } });
    box.appendChild(acc("Filter data", h("div", null, [
      h("p", { class: "za-side-count", html: "<b>" + fmtInt(n) + "</b> of <b>" + fmtInt(src.n) + "</b> subjects" }),
      list, add, h("div", { class: "za-side-foot" }, [reset])
    ]), "filters"));
  }
  function acc(title, body, key) {
    var open = load("side-" + key, true);
    var d = h("details", { class: "za-acc", open: open ? true : null }, [h("summary", { class: "za-acc-head", text: title }), h("div", { class: "za-acc-body" }, [body])]);
    d.addEventListener("toggle", function () { save("side-" + key, d.open); });
    return d;
  }
  function allLevels(c) { var seen = {}; c.v.forEach(function (k) { if (k >= 0) seen[k] = true; }); return arr(c.l).filter(function (l, i) { return seen[i]; }); }
  function numRange(c) {
    var v = c.v.filter(function (x) { return x !== null && x !== undefined; });
    return v.length ? [Math.min.apply(null, v), Math.max.apply(null, v)] : [0, 0];
  }
  function filterCard(v) {
    var src = source();
    var c = src.ADSL.cols[v];
    var remove = h("button", { type: "button", class: "za-filter-x", title: "Remove this filter", "aria-label": "Remove the filter of " + v, html: P.icon("cross", 12), onclick: function () { delete S.where[v]; delete S.range[v]; delete S.keepNA[v]; refilter(); } });
    var card = h("div", { class: "za-filter-card" }, [h("div", { class: "za-filter-head" }, [h("span", { class: "za-filter-ds", text: "ADSL" }), h("b", { text: v }), h("span", { class: "za-filter-label", text: c && c.label && c.label !== v ? c.label : "" }), h("span", { class: "za-grow" }), remove])]);
    if (!c) return card;
    if (c.t === "n") {
      var full = numRange(c);
      var cur = S.range[v] || full;
      var step = full[1] - full[0] > 20 || c.i ? 1 : 0.1;
      var lo = h("input", { type: "number", class: "zl-input", step: step, value: cur[0], "aria-label": v + " from" });
      var hi = h("input", { type: "number", class: "zl-input", step: step, value: cur[1], "aria-label": v + " to" });
      var apply = function () {
        var a = Number(lo.value), b = Number(hi.value);
        if (!isFinite(a) || !isFinite(b)) return;
        if (a > b) { var t = a; a = b; b = t; }
        S.range[v] = [a, b];
        refilter();
      };
      lo.addEventListener("change", apply);
      hi.addEventListener("change", apply);
      card.appendChild(hist(c, cur));
      card.appendChild(h("div", { class: "za-filter-range" }, [lo, h("span", { text: "to" }), hi]));
      card.appendChild(h("p", { class: "za-filter-note", text: "Range " + full[0] + " to " + full[1] }));
    } else {
      var lv = allLevels(c);
      var sel = S.where[v] || lv;
      var counts = {};
      c.v.forEach(function (k) { if (k >= 0) counts[k] = (counts[k] || 0) + 1; });
      var listEl = h("div", { class: "za-filter-levels" });
      lv.forEach(function (l) {
        var k = arr(c.l).indexOf(l);
        var id = "za-f-" + slug(v + "-" + l) + "-" + Math.random().toString(36).slice(2, 7);
        var cb = h("input", { type: "checkbox", class: "za-check-input", id: id, checked: sel.indexOf(l) >= 0 ? true : null });
        cb.addEventListener("change", function () {
          var now = (S.where[v] || lv).slice();
          if (cb.checked && now.indexOf(l) < 0) now.push(l);
          if (!cb.checked) now = now.filter(function (x) { return x !== l; });
          S.where[v] = now;
          refilter();
        });
        listEl.appendChild(h("div", { class: "za-check za-filter-level" }, [cb, h("label", { class: "za-check-label", for: id }, [h("span", { text: l }), h("small", { text: String(counts[k] || 0) })])]));
      });
      card.appendChild(listEl);
    }
    return card;
  }
  function hist(c, cur) {
    var v = c.v.filter(function (x) { return x !== null && x !== undefined; });
    var g = C.chart(220, 38, "Distribution");
    if (!v.length) return g;
    var lo = Math.min.apply(null, v), hi = Math.max.apply(null, v), nb = 24;
    var w = (hi - lo) / nb || 1;
    var b = new Array(nb).fill(0);
    v.forEach(function (x) { b[Math.min(nb - 1, Math.floor((x - lo) / w))]++; });
    var max = Math.max.apply(null, b);
    b.forEach(function (k, i) {
      var x0 = lo + i * w;
      var on = x0 + w >= cur[0] && x0 <= cur[1];
      g.appendChild(svg("rect", { x: i * 220 / nb + 0.5, y: 38 - 36 * k / max, width: 220 / nb - 1, height: 36 * k / max, class: on ? "za-hist-on" : "za-hist-off" }));
    });
    g.setAttribute("class", "tn-chart za-filter-hist");
    return g;
  }
  function defaults() {
    arr(D.filters && D.filters.global).forEach(function (v) {
      var c = source().ADSL.cols[v];
      if (!c) return;
      if (c.t === "n") S.range[v] = numRange(c); else S.where[v] = allLevels(c);
    });
  }

  /* ---- Pages: shown, drawn, drawn again when the data or filters change ------------------------- */

  function activePane() { return $$(".za-pane").filter(function (p) { return !p.hidden; })[0] || null; }
  function shown(pane) {
    if (!pane) return;
    S.pane = pane;
    side(pane);
    draw(pane);
  }
  function draw(pane) {
    var leaf = pane.getAttribute("data-route");
    var host = $(".za-mod", pane);
    if (host) {
      var key = host.getAttribute("data-za-mod");
      if (key === "report") { renderReport(); return; }
      var mod = MODS[key];
      host.innerHTML = "";
      var tid = host.getAttribute("data-za-tlg");
      if (tid && O.deck) O.deck(tid);
      if (!mod) { host.appendChild(h("div", { class: "tn-empty", text: "This module is not in this page." })); return; }
      try { mod.render(host, ctx(pane, key)); } catch (e) {
        host.innerHTML = "";
        host.appendChild(h("div", { class: "bk-message" }, [h("strong", { text: "This module could not be drawn" }), h("p", { text: e.message })]));
        if (window.console) console.error(e);
      }
      return;
    }
    if (leaf === "visualizations") P.viz($(".tn-viz", pane), source(), { filters: filters(pane), note: "Drawn in this page on " + source().label + ", with the filters of the sidebar." });
    else if (leaf === "learn-ard") learnRefresh();
  }
  function ctx(pane, key) {
    var st = S.modState[key] || (S.modState[key] = {});
    return { pane: pane, src: source(), filters: filters(pane), mask: mask(pane), st: st, redraw: function () { draw(pane); } };
  }
  function refilter() {
    var pane = S.pane || activePane();
    if (pane && !pane.hidden) shown(pane);
    try { save("filters:" + S.source, { where: S.where, range: S.range }); } catch (e) { /* ignore */ }
    if (OFF && OFF.refresh) OFF.refresh();
  }
  function setSource(key) {
    S.source = key;
    S.where = {}; S.range = {}; S.keepNA = {};
    defaults();
    save("offline-source", key);
    paintStudy();
    refilter();
  }
  function paintStudy() {
    var src = source();
    var st = doc.getElementById("zl-study");
    var name = src.study ? src.study.study_id || src.label : (O.study || src.label);
    if (st && O.mode === "offline") { st.innerHTML = icon("source", 14) + "<span><b>" + esc(name) + "</b> \u00b7 " + fmtInt(src.n) + '<span class="zl-study-n"> subjects</span></span>'; st.title = src.label + ": click to change the data"; }
  }

  /* ---- Dialogs --------------------------------------------------------------------------------- */

  function modal(title, body, opts) {
    opts = opts || {};
    var d = h("dialog", { class: "zl-dialog za-modal za-modal-" + (opts.size || "lg"), "aria-label": title }, [
      h("div", { class: "zl-dialog-head" }, [h("b", { text: title }), h("span", { text: opts.sub || "" }), h("button", { type: "button", class: "zl-iconbtn", "aria-label": "Close", html: icon("close") || "\u00d7", onclick: function () { d.close(); } })]),
      h("div", { class: "za-modal-body" }, [body]),
      h("div", { class: "za-modal-foot" }, arr(opts.footer).concat([h("button", { type: "button", class: "zl-btn zl-btn-primary", text: "Done", onclick: function () { d.close(); } })]))
    ]);
    d.addEventListener("close", function () { d.remove(); });
    d.addEventListener("click", function (e) { if (e.target === d) d.close(); });
    doc.body.appendChild(d);
    if (d.showModal) d.showModal(); else d.setAttribute("open", "");
    return d;
  }
  function codeBlock(code, lang) {
    var c = h("code", { class: "tn-hl" });
    c.innerHTML = HL ? HL.html(code, lang || "r") : esc(code);
    return h("pre", { class: "za-code" }, [c]);
  }
  // code: a string (R), or {python, r}: a tab for each
  function showCode(title, code) {
    var body = h("div");
    var langs = typeof code === "string" ? { r: code } : code;
    var order = ["python", "r"].filter(function (k) { return langs[k]; });
    var on = order[0];
    var text = "";
    var paint = function () {
      body.innerHTML = "";
      if (order.length > 1) body.appendChild(h("div", { class: "zl-tabs za-code-tabs", role: "tablist" }, order.map(function (k) {
        return h("button", { type: "button", role: "tab", class: "zl-tab", "aria-selected": k === on ? "true" : "false", text: k === "python" ? "Python" : "R", onclick: function () { on = k; paint(); } });
      })));
      text = langs[on] || "";
      body.appendChild(codeBlock(text, on === "python" ? "python" : "r"));
    };
    paint();
    modal(title, body, { sub: "what this page shows, as code", footer: [h("button", { type: "button", class: "zl-btn", text: "Copy", onclick: function (e) { P.copy(text, function () { e.target.textContent = "Copied"; }); } })] });
  }
  var DATA_CODE = "# the study's ADaM datasets (Zeal: python -m zeal serve, or the offline page, has them as data frames)\n# ADSL, ADAE, ADTTE, ADLB, ... : read them with your usual tools (haven::read_xpt(), readr::read_csv())\n\n";

  // offline: the page's sources (the study's data, the sample studies) and your CSV files
  function dataDialog() {
    var list = h("div", { class: "za-sources", role: "radiogroup", "aria-label": "The data" });
    var m = null;
    D.sources.forEach(function (s) {
      var st = s.study;
      var on = s.key === source().key;
      list.appendChild(h("button", {
        type: "button", role: "radio", "aria-checked": on ? "true" : "false", class: "za-source" + (on ? " active" : ""),
        onclick: function () { setSource(s.key); m.close(); toast("Data: " + s.label); }
      }, [
        h("b", { text: s.label }),
        h("span", { text: (st ? st.area + " \u00b7 " + st.phase + " \u00b7 " : (s.sub ? s.sub + " \u00b7 " : "")) + fmtInt(s.n) + " subjects \u00b7 " + datasets(s).join(", ") }),
        st && st.disease ? h("small", { text: st.disease + (st.drug ? " \u00b7 " + st.drug : "") }) : null
      ]));
    });
    var files = h("input", { type: "file", multiple: true, accept: ".csv,text/csv", class: "zl-input", "aria-label": "ADaM files (CSV)" });
    files.addEventListener("change", function () { readFiles(files.files, function (err, src) {
      if (err) { toast(err); return; }
      D.sources = D.sources.filter(function (s) { return s.key !== src.key; }).concat([src]);
      setSource(src.key);
      m.close();
      toast("Data: " + src.label);
    }); });
    var body = h("div", null, [
      h("p", { class: "tn-learn-hint", text: "The page carries the study's data and the sample studies of other disease areas (the same pages, other numbers). Or open your own ADaM files. The canvas keeps the data it was built on." }),
      list,
      h("h5", { class: "za-h5", text: "Your files" }),
      h("p", { class: "tn-learn-hint", text: "ADSL.csv (needed), ADAE.csv, ADTTE.csv, ADLB.csv, ... as CSV with a header row; read in this page only, never sent anywhere." }),
      files
    ]);
    m = modal("Data", body, { size: "lg", sub: "where the pages' data come from" });
  }

  // CSV files -> a source, coded as the page's data
  function readFiles(list, done) {
    var files = Array.prototype.slice.call(list || []);
    if (!files.length) return;
    var out = {};
    var left = files.length;
    files.forEach(function (f) {
      var r = new FileReader();
      r.onload = function () {
        out[f.name.replace(/\.csv$/i, "").toUpperCase()] = parseCsv(String(r.result));
        if (--left) return;
        if (!out.ADSL) { done("ADSL.csv is needed"); return; }
        try { done(null, encodeSource(out, files.map(function (x) { return x.name; }).join(", "))); } catch (e) { done("The files could not be read: " + e.message); }
      };
      r.onerror = function () { done("The files could not be read"); };
      r.readAsText(f);
    });
  }
  function parseCsv(text) {
    var rows = [], row = [], cell = "", q = false;
    for (var i = 0; i < text.length; i++) {
      var ch = text[i];
      if (q) {
        if (ch === '"') { if (text[i + 1] === '"') { cell += '"'; i++; } else q = false; }
        else cell += ch;
      } else if (ch === '"') q = true;
      else if (ch === ",") { row.push(cell); cell = ""; }
      else if (ch === "\n" || ch === "\r") { if (ch === "\r" && text[i + 1] === "\n") i++; row.push(cell); rows.push(row); row = []; cell = ""; }
      else cell += ch;
    }
    if (cell !== "" || row.length) { row.push(cell); rows.push(row); }
    var head = rows.shift() || [];
    return { names: head, rows: rows.filter(function (r) { return r.length > 1 || r[0] !== ""; }) };
  }
  function encodeSource(tables, label) {
    var cols = function (t) {
      var out = {};
      t.names.forEach(function (n, j) {
        var raw = t.rows.map(function (r) { var v = r[j]; return v === undefined || v === "" || v === "NA" ? null : v; });
        var num = raw.every(function (v) { return v === null || !isNaN(Number(v)); }) && raw.some(function (v) { return v !== null; });
        if (num) { out[n] = { t: "n", v: raw.map(function (v) { return v === null ? null : Number(v); }) }; return; }
        var lev = Array.from(new Set(raw.filter(function (v) { return v !== null; }))).sort();
        out[n] = { t: "c", l: lev, v: raw.map(function (v) { return v === null ? -1 : lev.indexOf(v); }) };
      });
      return out;
    };
    var adsl = tables.ADSL;
    var idj = adsl.names.indexOf("USUBJID");
    if (idj < 0) throw new Error("ADSL has no USUBJID");
    var ids = adsl.rows.map(function (r) { return r[idj]; });
    var pos = {};
    ids.forEach(function (x, i) { pos[x] = i; });
    var src = { key: "files-" + Date.now(), label: "Your files", sub: label, n: ids.length, study: null, ADSL: { n: ids.length, cols: cols(adsl) } };
    Object.keys(tables).forEach(function (n) {
      if (n === "ADSL") return;
      var t = tables[n];
      var j = t.names.indexOf("USUBJID");
      if (j < 0) return;
      src[n] = { n: t.rows.length, subject: t.rows.map(function (r) { var p = pos[r[j]]; return p === undefined ? -1 : p; }), cols: cols(t) };
    });
    return src;
  }

  /* ---- The tools: Add to report, the report, Show code, snapshots, the filter manager ---------- */

  // the filters of the sidebar, in Python (pandas)
  function filterPy(pane) {
    var f = filters(pane);
    var parts = [];
    Object.keys(f.where).forEach(function (v) { parts.push('ADSL["' + v + '"].isin(' + JSON.stringify(f.where[v]) + ")"); });
    Object.keys(f.range).forEach(function (v) { var r = f.range[v]; parts.push('ADSL["' + v + '"].between(' + r[0] + ", " + r[1] + ")"); });
    if (!parts.length) return "";
    return "# the filters of the sidebar\nADSL = ADSL[" + parts.map(function (p) { return "(" + p + ")"; }).join(" & ") + "]\n";
  }
  var DATA_PY = "import pandas as pd\nfrom zeal.tlg import data\n\n# the study's ADaM datasets, as data frames (python -m zeal serve has the same)\nADSL, ADAE, ADTTE, ADLB, ADRS = (data.study()[k] for k in (\"ADSL\", \"ADAE\", \"ADTTE\", \"ADLB\", \"ADRS\"))\n\n";
  // a page's code: {python, r}
  function pageCode(pane) {
    var host = $(".za-mod", pane);
    var key = host && host.getAttribute("data-za-mod");
    var r = moduleCode(pane);
    var py = null;
    if (key && MODS[key] && MODS[key].py) py = DATA_PY + filterPy(pane) + "\n" + MODS[key].py(ctx(pane, key));
    else if (pane.getAttribute("data-route") === "learn-ard") { var l = $(".tn-learn", pane); var id = l && l.tnLearn && l.tnLearn.state.id; py = DATA_PY + filterPy(pane) + "\n" + deckCode(id, "python"); }
    else if (pane.getAttribute("data-route") === "visualizations") py = DATA_PY + filterPy(pane) + "\n# e.g. the Kaplan-Meier curves (statsmodels)\nfrom statsmodels.duration.survfunc import SurvfuncRight\nos_ = ADTTE[ADTTE[\"PARAMCD\"] == \"OS\"].merge(ADSL[[\"USUBJID\", \"ARM\"]], on=\"USUBJID\", suffixes=(\"_tte\", \"\"))\nfor arm, rows in os_.groupby(\"ARM\", observed=True):\n    SurvfuncRight(rows[\"AVAL\"], 1 - rows[\"CNSR\"]).plot()\n";
    return { python: py, r: r };
  }
  function moduleCode(pane) {
    var leaf = pane.getAttribute("data-route");
    var host = $(".za-mod", pane);
    var key = host && host.getAttribute("data-za-mod");
    var f = filterCode(pane);
    if (key && MODS[key] && MODS[key].code) return DATA_CODE + f + "\n" + MODS[key].code(ctx(pane, key));
    if (leaf === "learn-ard") { var l = $(".tn-learn", pane); var id = l && l.tnLearn && l.tnLearn.state.id; return DATA_CODE + f + "\n" + deckCode(id, "r2"); }
    if (leaf === "visualizations") return DATA_CODE + f + "\n# The visualizations are drawn in the browser (zeal_pages.js) from ADSL, ADAE and ADTTE:\n# in R, e.g. the Kaplan-Meier curves:\nfit <- survival::survfit(survival::Surv(AVAL, 1 - CNSR) ~ ARM,\n  data = merge(ADTTE[ADTTE$PARAMCD == \"OS\", ], ADSL[c(\"USUBJID\", \"ARM\")]))\nplot(fit)\n\n# in Python (zeal.tlg):\n# from statsmodels.duration.survfunc import SurvfuncRight\n";
    return DATA_CODE + f;
  }
  function reportCount() {
    var n = S.report.length;
    $$(".zl-report-n").forEach(function (b) { b.textContent = String(n); b.hidden = !n; });
  }
  function saveReport() { save("report", S.report.slice(-40)); reportCount(); }
  // cards added on other pages (the canvas) since: the shell's store is the report
  function syncReport() { S.report = load("report", []) || []; reportCount(); }
  function addToReport(pane) {
    syncReport();
    var path = pane.getAttribute("data-za-path") || pane.getAttribute("data-value");
    var host = $(".za-mod", pane) || $(".tn-viz .tn-viz-view", pane) || $(".tn-learn-body", pane) || $(".tn-story-vs-wrap", pane);
    if (!host) { toast("Nothing to add from this page"); return; }
    var clone = host.cloneNode(true);
    $$("input, select, button, .za-encoding, .tn-table-bar, .tn-table-pager, .tn-viz-pills", clone).forEach(function (x) { x.remove(); });
    var pc = pageCode(pane);
    S.report.push({ title: path, when: new Date().toLocaleString(), html: clone.innerHTML, code: pc.python || pc.r, source: source().label });
    saveReport();
    toast("Added to the report (" + S.report.length + "): Report \u203a Preview");
  }
  function renderReport() {
    var host = $(".za-report");
    if (!host) return;
    syncReport();
    host.innerHTML = "";
    if (!S.report.length) { host.appendChild(h("div", { class: "tn-empty", text: "The report is empty: Add to report, on any page, puts what it shows here." })); return; }
    host.appendChild(h("div", { class: "za-report-bar" }, [
      h("span", { text: S.report.length + " card" + (S.report.length > 1 ? "s" : "") }), h("span", { class: "za-grow" }),
      h("button", { type: "button", class: "zl-btn zl-btn-sm", text: "Download (HTML)", onclick: downloadReport }),
      h("button", { type: "button", class: "zl-btn zl-btn-sm", text: "Reset", onclick: function () { S.report = []; saveReport(); renderReport(); } })
    ]));
    S.report.forEach(function (c, i) {
      host.appendChild(h("section", { class: "za-report-card" }, [
        h("header", null, [h("b", { text: c.title }), h("small", { text: c.when + " \u00b7 " + c.source }), h("span", { class: "za-grow" }),
          h("button", { type: "button", class: "za-link", text: "Up", disabled: i === 0 ? true : null, onclick: function () { var x = S.report.splice(i, 1)[0]; S.report.splice(i - 1, 0, x); saveReport(); renderReport(); } }),
          h("button", { type: "button", class: "za-link", text: "Remove", onclick: function () { S.report.splice(i, 1); saveReport(); renderReport(); } })]),
        h("div", { class: "za-report-body", html: c.html }),
        h("details", null, [h("summary", { text: "The code" }), codeBlock(c.code)])
      ]));
    });
  }
  function downloadReport() {
    var css = Array.prototype.map.call(doc.querySelectorAll("style"), function (s) { return s.textContent; }).join("\n");
    var body = S.report.map(function (c) {
      return "<section class=\"za-report-card\"><header><b>" + esc(c.title) + "</b> <small>" + esc(c.when + " \u00b7 " + c.source) + "</small></header><div class=\"za-report-body\">" + c.html + "</div><details><summary>The code</summary><pre>" + esc(c.code) + "</pre></details></section>";
    }).join("\n");
    var html = "<!DOCTYPE html><html lang=\"en\" data-zl-theme=\"" + (doc.documentElement.getAttribute("data-zl-theme") || "light") + "\"><head><meta charset=\"utf-8\"><title>Zeal report</title><style>" + css + "</style></head><body class=\"za-report-page\"><h1>Zeal report</h1>" + body + "</body></html>";
    P.download("zeal-report.html", html, "text/html");
  }
  function snapshots() {
    var list = load("snapshots", []);
    var body = h("div");
    var paint = function () {
      body.innerHTML = "";
      body.appendChild(h("p", { class: "tn-learn-hint", text: "A snapshot keeps the filters of the sidebar; restore it at any time (kept in this browser)." }));
      var name = h("input", { type: "text", class: "zl-input", placeholder: "Name of the snapshot", value: "Snapshot " + (list.length + 1) });
      body.appendChild(h("div", { class: "za-snap-new" }, [name, h("button", { type: "button", class: "zl-btn zl-btn-primary zl-btn-sm", text: "Take a snapshot", onclick: function () {
        list.push({ name: name.value || "Snapshot", when: new Date().toLocaleString(), source: S.source, where: S.where, range: S.range });
        save("snapshots", list);
        paint();
      } })]));
      body.appendChild(h("ul", { class: "za-snaps" }, list.map(function (s, i) {
        return h("li", null, [h("b", { text: s.name }), h("small", { text: s.when }), h("span", { class: "za-grow" }),
          h("button", { type: "button", class: "za-link", text: "Restore", onclick: function () {
            if (s.source && D.sources.some(function (x) { return x.key === s.source; })) S.source = s.source;
            S.where = JSON.parse(JSON.stringify(s.where)); S.range = JSON.parse(JSON.stringify(s.range));
            paintStudy(); refilter(); toast("Restored: " + s.name);
          } }),
          h("button", { type: "button", class: "za-link", text: "Delete", onclick: function () { list.splice(i, 1); save("snapshots", list); paint(); } })]);
      })));
    };
    paint();
    modal("Snapshot Manager", body, { size: "md", sub: "the filters, kept" });
  }
  function filterManager() {
    var vars = Object.keys(S.where).concat(Object.keys(S.range));
    var panes = $$(".za-pane[data-za-path]");
    var t = h("table", { class: "za-table tn-zebra za-fm" }, [
      h("thead", null, [h("tr", null, [h("th", { text: "Page" })].concat(vars.map(function (v) { return h("th", { text: "ADSL " + v }); })).concat([h("th", { text: "Population" })]))]),
      h("tbody", null, panes.map(function (p) {
        var pop = isSafety(p) ? "SAFFL = Y" : isEfficacy(p) ? "ITTFL = Y" : "\u2014";
        return h("tr", null, [h("td", { text: p.getAttribute("data-za-path") })].concat(vars.map(function () { return h("td", { class: "za-fm-on", text: "\u25cf" }); })).concat([h("td", { class: pop === "\u2014" ? "za-fm-off" : "za-fm-on", text: pop })]));
      }))
    ]);
    modal("Filter Manager", h("div", null, [h("p", { class: "tn-learn-hint", text: "The filters of the sidebar apply to every page; the safety pages also keep the safety population (SAFFL = Y), the efficacy pages the intent-to-treat population (ITTFL = Y)." }), h("div", { class: "tn-scroll-x" }, [t])]), { size: "xl", sub: "every page's filters" });
  }

  /* ---- The TLG outputs: their code, their result, the ARD outputs computed here ------------------- */

  function catalogEntry(id) { return D.canvas && D.canvas.catalog ? D.canvas.catalog.filter(function (e) { return e.id === id; })[0] : null; }
  function deckCode(id, card) {
    if (!id) return "";
    var t = D.canvas && D.canvas.templates && D.canvas.templates[id];
    var deck = t ? t.deck : S.built[id] && S.built[id].deck;
    var c = arr(deck).filter(function (x) { return x.id === card; })[0];
    return c ? c.code : "# the code of " + id + " (" + card + ") is on its way: open it on the canvas (its Code pane)";
  }
  // the result of a TLG output: the offline page's (built with the page), else the host's (cb(t))
  function built(id, cb) {
    var t = D.canvas && D.canvas.tlg && D.canvas.tlg[id];
    if (t) { cb(t); return; }
    if (S.built[id]) { cb(S.built[id]); return; }
    if (!O.fetchTlg) { cb(null); return; }
    O.fetchTlg(id).then(function (x) { S.built[id] = x; cb(x); }, function () { cb(null); });
  }
  function isNativeId(id) { return /_ARD$/.test(id) && E.outputs.indexOf(id) >= 0; }
  function liveTable(id, caption) {
    var res = E.ard(id, source(), filters());
    var t = E.display(res);
    if (!t.rows.length || !res.arms.length) return h("div", { class: "tn-empty", text: "No subjects with these filters." });
    var head = h("tr", null, [h("th", { scope: "col", text: "" })].concat(t.columns.map(function (c) {
      return h("th", { scope: "col", class: c.overall ? "za-col-all" : null, html: esc(c.label) + "<br><small>N = " + (c.n === null ? "\u2014" : c.n) + "</small>" });
    })));
    var body = h("tbody");
    t.rows.forEach(function (r) {
      body.appendChild(h("tr", { class: r.kind.split(" ").map(function (k) { return "za-r-" + k; }).join(" ") }, [
        h("td", { class: r.indent ? "za-i1" : null, text: r.label })
      ].concat(r.cells.map(function (x, i) { return h("td", { class: t.columns[i].overall ? "za-col-all" : null, text: x }); }))));
    });
    return h("div", null, [
      h("div", { class: "tn-tlg-scroll tn-tlg-gt" }, [h("table", { class: "za-arm-table tn-zebra" }, [h("thead", null, [head]), body])]),
      caption === false ? null : h("p", { class: "tn-tlg-note", text: caption || ("Computed in this page (the definitions of {cards}) on " + source().label + ", with the filters of the sidebar.") })
    ]);
  }

  /* ---- Learn ARD ------------------------------------------------------------------------------- */

  function learnData(id) { return (D.learn && D.learn.ards && D.learn.ards[id]) || S.learnCache[id] || null; }
  function learnProvide(id) {
    var el = $(".tn-learn");
    if (!el || !el.tnLearn) return;
    var e = catalogEntry(id) || { id: id };
    var send = function (msg) {
      msg.code = { r1: deckCode(id, "r1"), r2: deckCode(id, "r2") };
      setTimeout(function () { el.tnLearn.receive(msg); }, 0);
    };
    if (isNativeId(id) && O.fetchTlg && !(S.built[id] && S.built[id].deck) && !(D.canvas && D.canvas.templates && D.canvas.templates[id])) {
      O.fetchTlg(id).then(function (t) { S.built[id] = t; learnProvide(id); }, function () { S.built[id] = { deck: [] }; learnProvide(id); });
      return;
    }
    if (isNativeId(id)) {
      var rows = E.flat(E.ard(id, source(), filters()));
      var cols = Object.keys(rows[0] || {});
      var data = {};
      cols.forEach(function (c) { data[c] = rows.map(function (r) { return r[c] === undefined ? null : r[c]; }); });
      send({ id: id, title: e.title, native: true, todo: 0, n: rows.length, rows: { cols: cols, data: data }, where: "this page's data (" + source().label + "), with the filters of the sidebar" });
      return;
    }
    var l = learnData(id);
    if (!l && O.fetchLearn) {
      // the host computes the table's ARD; its code (the deck) comes with it
      var deckP = O.fetchTlg && !(S.built[id] && S.built[id].deck) ? O.fetchTlg(id).catch(function () { return null; }) : Promise.resolve(null);
      Promise.all([O.fetchLearn(id), deckP]).then(function (x) {
        S.learnCache[id] = x[0];
        if (x[1]) S.built[id] = x[1];
        var m = JSON.parse(JSON.stringify(x[0]));
        m.where = x[0].where || (D.learn ? D.learn.where : "");
        send(m);
      }, function (err) { send({ id: id, error: "The ARD could not be computed: " + (err && err.message || err) }); });
      return;
    }
    var msg = JSON.parse(JSON.stringify(l || { id: id, error: "This table's ARD is not in this page." }));
    msg.where = (source().key === D.sources[0].key ? "" : D.sources[0].label + ": ") + (D.learn ? D.learn.where : "");
    send(msg);
  }
  function learnRefresh() {
    var el = $(".tn-learn");
    if (!el) return;
    if (!el.tnLearn) {
      P.learn(el, learnProvide);
      var want = O.learnWant;
      if (want && el.tnLearn) { O.learnWant = null; el.tnLearn.want(want); }
      return;
    }
    var id = el.tnLearn.state.id;
    if (id && isNativeId(id)) learnProvide(id);
  }

  /* ---- Start --------------------------------------------------------------------------------------- */

  function wire() {
    doc.addEventListener("zeal:shown", function (e) {
      var pane = e.detail && e.detail.pane;
      if (!pane || !pane.classList.contains("za-pane")) return;
      if (e.detail.query && e.detail.query.id && pane.getAttribute("data-route") === "learn-ard") O.learnWant = e.detail.query.id;
      if (e.detail.query && e.detail.query.viz) save("viz", e.detail.query.viz);
      shown(pane);
      if (O.learnWant) { var el = $(".tn-learn", pane); if (el && el.tnLearn) { el.tnLearn.want(O.learnWant); O.learnWant = null; } }
    });
    doc.addEventListener("click", function (e) {
      var act = e.target.closest && e.target.closest("[data-za-act]");
      if (act) {
        var pane = act.closest(".za-pane") || S.pane;
        if (!pane) return;
        var a = act.getAttribute("data-za-act");
        if (a === "report") addToReport(pane);
        else if (a === "code") showCode((pane.getAttribute("data-value") || "") + " \u00b7 code", pageCode(pane));
        else if (a === "snapshots") snapshots();
        else if (a === "filters") filterManager();
        return;
      }
      var rep = e.target.closest && e.target.closest("[data-report]");
      if (rep) {
        if (rep.getAttribute("data-report") === "download") { if (S.report.length) downloadReport(); else toast("The report is empty"); }
        else { S.report = []; saveReport(); renderReport(); toast("The report is empty"); }
        return;
      }
      var tog = e.target.closest && e.target.closest(".za-side-toggle");
      if (tog) {
        var lay = tog.closest(".za-layout");
        var off = !lay.classList.contains("za-side-off");
        $$(".za-layout").forEach(function (x) { if (!x.classList.contains("za-no-side")) x.classList.toggle("za-side-off", off); });
        save("side-off", off);
        return;
      }
      // "Open in canvas" where the page has no canvas (the host's app page): to the canvas page
      var open = e.target.closest && e.target.closest("[data-bk-open]");
      if (open && !$(".bk-app") && window.Zeal && window.Zeal.href) {
        e.preventDefault();
        location.href = window.Zeal.href("canvas?template=" + open.getAttribute("data-bk-open"));
      }
    });
    doc.addEventListener("keydown", function (e) {
      if (e.key !== "\\" || e.ctrlKey || e.metaKey || e.altKey) return;
      var t = e.target;
      if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
      var b = S.pane && $(".za-side-toggle", S.pane);
      if (b) { e.preventDefault(); b.click(); }
    });
  }

  function start(data, opts) {
    P = window.ZealPages; E = window.ZealEngine; HL = window.zealHighlight; OFF = window.ZealStandIn;
    C = P.chart; h = P.h; svg = P.svg; esc = P.esc;
    D = data;
    O = opts || {};
    D.learn = D.learn || { ards: {} };
    // CHG is AVAL - BASE (the pages do not carry it)
    D.sources.forEach(function (src) {
      ["ADLB", "ADVS", "ADEG"].forEach(function (n) {
        var t = src[n];
        if (!t || t.cols.CHG || !t.cols.AVAL || !t.cols.BASE) return;
        t.cols.CHG = { t: "n", label: "Change from Baseline", v: t.cols.AVAL.v.map(function (a, i) { var b = t.cols.BASE.v[i]; return a === null || b === null || a === undefined || b === undefined ? null : +(a - b).toPrecision(6); }) };
      });
    });
    S.source = D.sources[0].key;
    var saved = O.mode === "offline" ? load("offline-source", null) : null;
    if (saved && D.sources.some(function (s) { return s.key === saved; })) S.source = saved;
    defaults();
    var kept = load("filters:" + S.source, null);
    if (kept && kept.where && kept.range) { S.where = kept.where; S.range = kept.range; }
    S.report = load("report", []) || [];
    reportCount();
    if (load("side-off", false)) $$(".za-layout").forEach(function (x) { if (!x.classList.contains("za-no-side")) x.classList.add("za-side-off"); });
    wire();
    if (O.mode === "offline") {
      paintStudy();
      ["zl-data-btn", "zl-study"].forEach(function (id) { var b = doc.getElementById(id); if (b) b.addEventListener("click", dataDialog); });
      if (OFF) {
        OFF.on("zeal_data_dialog", function () { dataDialog(); });
        OFF.start(D.canvas || { templates: {}, datasets: [], schemas: {}, catalog: [] }, {
          liveOutput: function (id) { return liveTable(id); },
          liveArdView: function (id) {
            var rows = E.flat(E.ard(id, source(), filters()));
            return h("div", null, [liveTable(id, false), h("div", { style: "margin-top:12px" }, [P.table({ cols: Object.keys(rows[0] || {}), rows: rows, per: 15, numeric: ["stat"] })])]);
          },
          showCode: function (code) { showCode("The code of the canvas", code); }
        });
      }
    }
    // the view shown before the data came: shown again, now that its page can be drawn
    var r = location.hash.indexOf("#/") === 0 ? location.hash.slice(2) : null;
    if (window.Zeal && window.Zeal.show && (r || O.route)) window.Zeal.show(r || O.route);
    else { var pane = activePane(); if (pane) shown(pane); }
    doc.documentElement.classList.add("za-ready");
  }

  window.ZealApp = { start: start, modules: MODS, state: S };
  // the app's own modules (below) register here
  window.ZealApp.register = function (key, mod) { MODS[key] = mod; };
  window.ZealApp.api = function () {
    return { D: D, S: S, source: source, filters: filters, mask: mask, rowsOf: rowsOf, adslOf: adslOf, colInfo: colInfo, levelsIn: levelsIn, datasets: datasets, catalogEntry: catalogEntry, deckCode: deckCode, liveTable: liveTable, built: built, fmtInt: fmtInt, slug: slug, load: load, save: save };
  };
})();

/*
 * The app's own modules (Gen 4 showed teal's: teal.modules.general and
 * teal.modules.clinical, which need R): the same labels, defaults and
 * datasets, drawn in the browser on the page's data and the sidebar's
 * filters. Each module: render(el, ctx) and code(ctx), the code of what it
 * shows (R, as teal writes it).
 */
(function () {
  "use strict";
  var T = window.ZealApp;
  var doc = document;
  var arr = function (x) { return Array.isArray(x) ? x : x === null || x === undefined ? [] : [x]; };
  function P() { return window.ZealPages; }
  function E() { return window.ZealEngine; }
  function h() { return P().h.apply(null, arguments); }
  function svg() { return P().svg.apply(null, arguments); }
  function C() { return P().chart; }
  function A() { return T.api(); }
  var q = function (x) { return '"' + String(x).replace(/"/g, '\\"') + '"'; };

  /* ---- Layout: the output, and the encodings (the standard layout of an analysis: output and encodings) ---------------------- */

  function layout(el, controls) {
    var out = h("div", { class: "za-mod-out" });
    var enc = h("aside", { class: "za-encoding", "aria-label": "Encodings" }, [h("h5", { class: "za-encoding-head", text: "Encodings" })].concat(controls.filter(Boolean)));
    el.appendChild(h("div", { class: "za-mod-layout" }, [out, enc]));
    return out;
  }
  function field(label, input, help) {
    return h("label", { class: "za-field" }, [h("span", { class: "za-field-label", text: label }), input, help ? h("small", { class: "za-field-help", text: help }) : null]);
  }
  // a select: options are strings or [value, label]; onchange(value)
  function select(label, options, current, onchange, opts) {
    opts = opts || {};
    var s = h("select", { class: "zl-select", multiple: opts.multiple ? true : null, size: opts.multiple ? Math.min(6, options.length) : null },
      (opts.none ? [h("option", { value: "", text: opts.none })] : []).concat(options.map(function (o) {
        var v = Array.isArray(o) ? o[0] : o, l = Array.isArray(o) ? o[1] : o;
        var on = opts.multiple ? arr(current).indexOf(v) >= 0 : v === current;
        return h("option", { value: v, text: l, selected: on ? true : null });
      })));
    s.addEventListener("change", function () {
      onchange(opts.multiple ? Array.prototype.filter.call(s.options, function (o) { return o.selected; }).map(function (o) { return o.value; }) : s.value);
    });
    return field(label, s, opts.help);
  }
  function check(label, on, onchange) {
    var id = "za-c-" + Math.random().toString(36).slice(2, 8);
    var cb = h("input", { type: "checkbox", class: "za-check-input", id: id, checked: on ? true : null });
    cb.addEventListener("change", function () { onchange(cb.checked); });
    return h("div", { class: "form-check za-check" }, [cb, h("label", { class: "za-check-label", for: id, text: label })]);
  }
  function title(out, t, sub) {
    out.appendChild(h("h3", { class: "tn-chart-title", text: t }));
    if (sub) out.appendChild(h("p", { class: "tn-chart-sub", text: sub }));
  }
  function empty(out, text) { out.appendChild(h("div", { class: "tn-empty", text: text || "No data with these settings and filters." })); }
  function note(out, text) { out.appendChild(h("p", { class: "za-mod-note", text: text })); }
  function missingDs(out, name) {
    empty(out, "These data have no " + name + " in this page" + (A().source().study ? " (the sample studies carry ADSL, ADAE and ADTTE: the study's own data has the other datasets)" : "") + ".");
  }

  function vars(name, type) {
    var tab = A().source()[name];
    if (!tab) return [];
    return Object.keys(tab.cols).filter(function (v) { var c = tab.cols[v]; return !type || (type === "numeric" ? c.t === "n" : c.t !== "n"); });
  }
  function label(name, v) { var tab = A().source()[name]; var c = tab && tab.cols[v]; return c && c.label && c.label !== v ? v + ": " + c.label : v; }
  function opts(name, type) { return vars(name, type).map(function (v) { return [v, label(name, v)]; }); }
  function nums(x) { return x.filter(function (v) { return typeof v === "number" && isFinite(v); }); }
  function stats(x) {
    var v = nums(x);
    var e = E();
    return { n: v.length, mean: e.mean(v), sd: e.sd(v), median: e.median(v), min: e.min(v), max: e.max(v), q1: C().quantile(v, 0.25), q3: C().quantile(v, 0.75) };
  }
  function f1(x, d) { return typeof x === "number" && isFinite(x) ? x.toFixed(d === undefined ? 1 : d) : "\u2014"; }
  function groupsOf(df, by) {
    if (!by) return [{ label: "All", rows: df[Object.keys(df).filter(function (k) { return k !== "n" && k.charAt(0) !== "."; })[0]].map(function (_, i) { return i; }) }];
    var lv = A().levelsIn(df["." + by], df[by]);
    return lv.map(function (l) { return { label: l, rows: df[by].map(function (v, i) { return v === l ? i : -1; }).filter(function (i) { return i >= 0; }) }; });
  }
  function pick(x, rows) { return rows.map(function (r) { return x[r]; }); }
  function armVar(src, safety) { return src.ADSL.cols[safety ? "ACTARM" : "ARM"] ? (safety ? "ACTARM" : "ARM") : "ARM"; }
  function statsTable(groups, cols) {
    cols = cols || ["n", "Mean", "SD", "Median", "Q1", "Q3", "Min", "Max"];
    return h("div", { class: "tn-scroll-x" }, [h("table", { class: "za-table tn-zebra za-stats" }, [
      h("thead", null, [h("tr", null, [h("th", { text: "" })].concat(cols.map(function (c) { return h("th", { class: "tn-num", text: c }); })))]),
      h("tbody", null, groups.map(function (g) {
        var s = g.s;
        var val = { n: String(s.n), Mean: f1(s.mean, 2), SD: f1(s.sd, 2), Median: f1(s.median, 2), Q1: f1(s.q1, 2), Q3: f1(s.q3, 2), Min: f1(s.min, 2), Max: f1(s.max, 2) };
        return h("tr", null, [h("td", { text: g.label })].concat(cols.map(function (c) { return h("td", { class: "tn-num", text: val[c] }); })));
      }))
    ])]);
  }

  /* ---- Charts -------------------------------------------------------------------------------- */

  function scatter(points, o) {
    // points: [{x, y, c (group index), t (tooltip)}]; o: {xlab, ylab, groups, fit, W, H}
    var W = o.W || 860, H = o.H || 420;
    var xs = nums(points.map(function (p) { return p.x; })), ys = nums(points.map(function (p) { return p.y; }));
    var g = C().chart(W, H, o.label || "Scatter plot");
    if (!xs.length || !ys.length) return g;
    var fr = C().frame(g, { W: W, H: H, L: 58, R: 16, T: 12, B: 42, x: [Math.min.apply(null, xs), Math.max.apply(null, xs)], y: [Math.min.apply(null, ys), Math.max.apply(null, ys)], xlab: o.xlab, ylab: o.ylab });
    points.forEach(function (p) {
      if (typeof p.x !== "number" || typeof p.y !== "number") return;
      g.appendChild(svg("circle", { cx: fr.X(p.x), cy: fr.Y(p.y), r: o.r || 3.2, class: "za-pt", style: "fill:" + C().arm(p.c || 0) }, p.t ? [svg("title", null, [p.t])] : null));
    });
    if (o.fit) {
      (o.groups || [null]).forEach(function (gr, gi) {
        var pts = points.filter(function (p) { return (!o.groups || p.c === gi) && typeof p.x === "number" && typeof p.y === "number"; });
        var l = P().stats.linfit(pts);
        if (!l) return;
        var x0 = Math.min.apply(null, pts.map(function (p) { return p.x; })), x1 = Math.max.apply(null, pts.map(function (p) { return p.x; }));
        g.appendChild(svg("line", { x1: fr.X(x0), y1: fr.Y(l.a + l.b * x0), x2: fr.X(x1), y2: fr.Y(l.a + l.b * x1), style: "stroke:" + C().arm(gi) + ";stroke-width:2" }));
      });
    }
    return g;
  }
  function boxes(groups, o) {
    // groups: [{label, values, c}]; o: {ylab, W, H, outliers (show points)}
    var W = o.W || 860, H = o.H || 400;
    var g = C().chart(W, H, o.label || "Box plots");
    var all = nums([].concat.apply([], groups.map(function (x) { return x.values; })));
    if (!all.length) return g;
    var fr = C().frame(g, { W: W, H: H, L: 58, R: 16, T: 12, B: 42, x: groups.map(function (x) { return x.label; }), y: [Math.min.apply(null, all), Math.max.apply(null, all)], ylab: o.ylab, xlab: o.xlab });
    var bw = Math.min(70, (W - 74) / groups.length * 0.5);
    groups.forEach(function (gr, i) {
      var v = nums(gr.values);
      if (!v.length) return;
      var q1 = C().quantile(v, 0.25), md = C().quantile(v, 0.5), q3 = C().quantile(v, 0.75), iqr = q3 - q1;
      var lo = Math.min.apply(null, v.filter(function (x) { return x >= q1 - 1.5 * iqr; })), hi = Math.max.apply(null, v.filter(function (x) { return x <= q3 + 1.5 * iqr; }));
      var cx = fr.X(gr.label), col = C().arm(gr.c === undefined ? i : gr.c);
      g.appendChild(svg("line", { x1: cx, x2: cx, y1: fr.Y(lo), y2: fr.Y(hi), style: "stroke:" + col }));
      g.appendChild(svg("rect", { x: cx - bw / 2, y: fr.Y(q3), width: bw, height: Math.max(1, fr.Y(q1) - fr.Y(q3)), rx: 3, style: "fill:color-mix(in srgb, " + col + " 22%, transparent);stroke:" + col }, [svg("title", null, [gr.label + ": n = " + v.length + ", median " + f1(md, 2) + ", IQR " + f1(q1, 2) + " to " + f1(q3, 2)])]));
      g.appendChild(svg("line", { x1: cx - bw / 2, x2: cx + bw / 2, y1: fr.Y(md), y2: fr.Y(md), style: "stroke:" + col + ";stroke-width:2.5" }));
      if (o.outliers !== false) v.forEach(function (x) { if (x < q1 - 1.5 * iqr || x > q3 + 1.5 * iqr) g.appendChild(svg("circle", { cx: cx, cy: fr.Y(x), r: 3, class: "za-pt-out", style: "stroke:" + col })); });
    });
    return g;
  }
  function histogram(series, o) {
    // series: [{label, values}] drawn over each other
    var W = o.W || 860, H = o.H || 360;
    var g = C().chart(W, H, o.label || "Histogram");
    var all = nums([].concat.apply([], series.map(function (s) { return s.values; })));
    if (!all.length) return g;
    var lo = Math.min.apply(null, all), hi = Math.max.apply(null, all);
    var nb = o.bins || Math.min(30, Math.max(8, Math.round(Math.sqrt(all.length))));
    var w = (hi - lo) / nb || 1;
    var counts = series.map(function (s) {
      var b = new Array(nb).fill(0);
      nums(s.values).forEach(function (x) { b[Math.min(nb - 1, Math.floor((x - lo) / w))]++; });
      return b;
    });
    var max = Math.max.apply(null, counts.map(function (b) { return Math.max.apply(null, b); }));
    var fr = C().frame(g, { W: W, H: H, L: 50, R: 16, T: 12, B: 42, x: [lo, hi], y: [0, max], xlab: o.xlab, ylab: "Count" });
    counts.forEach(function (b, si) {
      b.forEach(function (k, i) {
        if (!k) return;
        var x0 = lo + i * w;
        g.appendChild(svg("rect", { x: fr.X(x0) + 0.5, y: fr.Y(k), width: Math.max(0.5, fr.X(x0 + w) - fr.X(x0) - 1), height: fr.Y(0) - fr.Y(k), style: "fill:" + C().arm(si) + ";opacity:" + (series.length > 1 ? 0.45 : 0.8) }, [svg("title", null, [series[si].label + ": " + f1(x0, 2) + " to " + f1(x0 + w, 2) + ": " + k])]));
      });
    });
    return g;
  }
  function hbars(rows, o) {
    // rows: [{label, parts: [numbers]}] (stacked), o: {max, fmt, colors, W}
    var W = o.W || 860, L = o.L || 240, R = 60, rowH = o.rowH || 22, T = 8;
    var H = T + rows.length * rowH + 28;
    var g = C().chart(W, H, o.label || "Bars");
    var max = o.max || C().niceMax(Math.max.apply(null, rows.map(function (r) { return r.parts.reduce(function (a, b) { return a + b; }, 0); }).concat([1e-9])));
    var x = function (v) { return L + (W - L - R) * v / max; };
    C().ticks(max, 5).forEach(function (t) {
      g.appendChild(svg("line", { class: "tn-grid", x1: x(t), x2: x(t), y1: T, y2: H - 24 }));
      g.appendChild(svg("text", { x: x(t), y: H - 8, "text-anchor": "middle" }, [(o.fmt || P().fmtNum)(t)]));
    });
    rows.forEach(function (r, i) {
      var yy = T + i * rowH;
      g.appendChild(svg("text", { x: L - 8, y: yy + rowH / 2 + 4, "text-anchor": "end", class: "tn-strong" }, [r.label.length > 34 ? r.label.slice(0, 32) + "\u2026" : r.label]));
      var acc = 0;
      r.parts.forEach(function (v, k) {
        if (!v) return;
        g.appendChild(svg("rect", { x: x(acc), y: yy + 3, width: Math.max(0.5, x(acc + v) - x(acc)), height: rowH - 7, rx: 2, style: "fill:" + (o.colors ? o.colors[k] : C().arm(k)) }, [svg("title", null, [r.label + (o.parts ? ", " + o.parts[k] : "") + ": " + (o.fmt || P().fmtNum)(v)])]));
        acc += v;
      });
      g.appendChild(svg("text", { x: x(acc) + 5, y: yy + rowH / 2 + 4 }, [r.text !== undefined ? r.text : (o.fmt || P().fmtNum)(acc)]));
    });
    return g;
  }
  function lines(series, levels, o) {
    // series: [{label, pts: {level: {y, lo, hi, n}}}]
    var W = o.W || 900, H = o.H || 400;
    var g = C().chart(W, H, o.label || "Lines");
    var ys = [];
    series.forEach(function (s) { levels.forEach(function (l) { var p = s.pts[l]; if (p) { [p.y, p.lo, p.hi].forEach(function (v) { if (typeof v === "number" && isFinite(v)) ys.push(v); }); } }); });
    if (!ys.length) return g;
    var fr = C().frame(g, { W: W, H: H, L: 58, R: 16, T: 12, B: 56, x: levels, y: [Math.min.apply(null, ys), Math.max.apply(null, ys)], ylab: o.ylab });
    var off = function (si) { return (si - (series.length - 1) / 2) * 6; };
    series.forEach(function (s, si) {
      var d = "";
      levels.forEach(function (l) {
        var p = s.pts[l];
        if (!p || typeof p.y !== "number") return;
        var cx = fr.X(l) + off(si);
        if (typeof p.lo === "number" && typeof p.hi === "number") g.appendChild(svg("line", { x1: cx, x2: cx, y1: fr.Y(p.lo), y2: fr.Y(p.hi), style: "stroke:" + C().arm(si) + ";opacity:.7" }));
        g.appendChild(svg("circle", { cx: cx, cy: fr.Y(p.y), r: 3.5, style: "fill:" + C().arm(si) }, [svg("title", null, [s.label + ", " + l + ": " + f1(p.y, 2) + (p.n !== undefined ? " (n = " + p.n + ")" : "")])]));
        d += (d ? " L" : "M") + cx.toFixed(1) + "," + fr.Y(p.y).toFixed(1);
      });
      if (d) g.appendChild(svg("path", { d: d, fill: "none", style: "stroke:" + C().arm(si) + ";stroke-width:2" }));
    });
    return g;
  }

  /* ---- Tables (the safety modules): columns by arm, rows of counts or statistics ------------------ */

  // cols: [{label, n}], rows: [{label, indent, kind, cells}]
  function armTable(cols, rows, caption) {
    return h("div", null, [
      h("div", { class: "tn-tlg-scroll" }, [h("table", { class: "za-table tn-zebra" }, [
        h("thead", null, [h("tr", null, [h("th", { text: "" })].concat(cols.map(function (c) { return h("th", { class: c.all ? "za-col-all" : null, html: P().esc(c.label) + (c.n !== undefined ? "<br><small>(N=" + c.n + ")</small>" : "") }); })))]),
        h("tbody", null, rows.map(function (r) {
          return h("tr", { class: "za-r-" + (r.kind || "stat") }, [h("td", { class: r.indent ? "za-i" + r.indent : null, text: r.label })].concat(r.cells.map(function (x, i) { return h("td", { class: cols[i] && cols[i].all ? "za-col-all" : null, text: x }); })));
        }))
      ])]),
      caption ? h("p", { class: "tn-tlg-note", text: caption }) : null
    ]);
  }
  function np(n, d) { return d ? n + " (" + (100 * n / d).toFixed(1) + "%)" : String(n); }
  // the subjects of ADSL kept, by arm (with All Patients)
  function armGroups(ctx, armv, total) {
    var src = ctx.src;
    var c = src.ADSL.cols[armv];
    var ids = [];
    ctx.mask.forEach(function (k, i) { if (k) ids.push(i); });
    var arm = ids.map(function (i) { return E().levelOf(c, i); });
    var lv = A().levelsIn(c, arm);
    var groups = lv.map(function (l) { var s = {}; ids.forEach(function (i, k) { if (arm[k] === l) s[i] = true; }); return { label: l, subj: s, n: Object.keys(s).length }; });
    if (total) { var all = {}; ids.forEach(function (i) { all[i] = true; }); groups.push({ label: "All Patients", subj: all, n: ids.length, all: true }); }
    return groups;
  }
  function distinct(rows, subjOf) { var s = {}; rows.forEach(function (r) { s[subjOf(r)] = true; }); return Object.keys(s).length; }
  function tlgNote(id) {
    var e = A().catalogEntry(id);
    return e ? "As the TLG Catalog's " + id + " (" + e.title + "); on the canvas, its blocks compute it." : "";
  }
  function tlgCode(id) { return "# the table, as the TLG Catalog's " + id + " (tern + rtables)\n" + A().deckCode(id, "r1"); }
  function builtResult(out, id, why) {
    var box = h("div", { class: "za-built" }, [h("p", { class: "tn-learn-hint", text: "Opening " + id + "\u2026" })]);
    out.appendChild(box);
    A().built(id, function (t) {
      box.innerHTML = "";
      if (t && t.ok && t.output) {
        box.appendChild(h("div", { class: "zl-out", html: t.output }));
        note(box, why + " Here: the TLG Catalog's " + id + ", computed on " + (t.where || A().D.sources[0].label) + " (all the patients).");
      } else {
        empty(box, why + " The canvas computes it (Open in Canvas); \u201cShow code\u201d has the code of the TLG Catalog's " + id + ".");
      }
    });
  }

  /* ---- Data: Data Table, Variable Browser, File viewer ---------------------------------------------- */

  function datasetTabs(ctx, current, onpick) {
    var names = A().datasets();
    return h("ul", { class: "za-pills za-ds-tabs", role: "tablist" }, names.map(function (n) {
      return h("li", { class: "za-pill-item" }, [h("button", { type: "button", class: "za-pill" + (n === current ? " active" : ""), role: "tab", "aria-selected": n === current ? "true" : "false", text: n, onclick: function () { onpick(n); } })]);
    }));
  }
  function tableRows(name, df) {
    var src = A().source();
    var tab = src[name];
    var cols = Object.keys(tab.cols);
    var id = src.ADSL.cols.USUBJID;
    var show = name === "ADSL" ? cols : (id ? ["USUBJID"] : []).concat(cols);
    var rows = df.subj_.map(function (s, i) {
      var r = {};
      show.forEach(function (c) { r[c] = c === "USUBJID" && name !== "ADSL" ? E().levelOf(id, s) : df[c][i]; });
      return r;
    });
    return { cols: show, rows: rows, numeric: cols.filter(function (c) { return tab.cols[c].t === "n"; }) };
  }
  T.register("data-table", {
    render: function (el, ctx) {
      var names = A().datasets();
      if (names.indexOf(ctx.st.ds) < 0) ctx.st.ds = "ADSL";
      el.appendChild(datasetTabs(ctx, ctx.st.ds, function (n) { ctx.st.ds = n; ctx.redraw(); }));
      var df = A().rowsOf(ctx.st.ds, ctx.mask);
      var t = tableRows(ctx.st.ds, df);
      var n = A().source()[ctx.st.ds].n;
      el.appendChild(P().table({ cols: t.cols, rows: t.rows, per: 25, numeric: t.numeric, placeholder: "Search the rows",
        caption: fmt(df.subj_.length) + " of " + fmt(n) + " rows (the filters of the sidebar). The pages carry the columns their modules use; the canvas has every column." }));
    },
    code: function (ctx) { return ctx.st.ds || "ADSL"; }
  });
  function fmt(n) { return Number(n).toLocaleString("en-US"); }

  T.register("variable-browser", {
    render: function (el, ctx) {
      var names = A().datasets();
      if (names.indexOf(ctx.st.ds) < 0) ctx.st.ds = "ADSL";
      var tab = A().source()[ctx.st.ds];
      var cols = Object.keys(tab.cols);
      if (cols.indexOf(ctx.st.v) < 0) ctx.st.v = cols.indexOf("AGE") >= 0 && ctx.st.ds === "ADSL" ? "AGE" : cols[0];
      el.appendChild(datasetTabs(ctx, ctx.st.ds, function (n) { ctx.st.ds = n; ctx.st.v = null; ctx.redraw(); }));
      var df = A().rowsOf(ctx.st.ds, ctx.mask);
      var list = h("div", { class: "za-vb-list", role: "listbox", "aria-label": "Variables" });
      cols.forEach(function (v) {
        var c = tab.cols[v];
        var x = df[v];
        var miss = x.filter(function (z) { return z === null || z === undefined || (typeof z === "number" && isNaN(z)); }).length;
        list.appendChild(h("button", { type: "button", role: "option", class: "za-vb-item" + (v === ctx.st.v ? " active" : ""), "aria-selected": v === ctx.st.v ? "true" : "false", onclick: function () { ctx.st.v = v; ctx.redraw(); } }, [
          h("span", { class: "za-vb-type za-vb-" + (c.t === "n" ? "num" : "fct"), text: c.t === "n" ? "123" : "abc" }),
          h("span", { class: "za-vb-text" }, [h("b", { text: v }), h("small", { text: c.label || "" })]),
          h("span", { class: "za-vb-miss", title: "Missing", text: x.length ? Math.round(100 * miss / x.length) + "%" : "" })
        ]));
      });
      var detail = h("div", { class: "za-vb-detail" });
      el.appendChild(h("div", { class: "za-vb" }, [list, detail]));
      var v = ctx.st.v, c = tab.cols[v], x = df[v];
      title(detail, v, c.label && c.label !== v ? c.label : null);
      if (c.t === "n") {
        var s = stats(x);
        detail.appendChild(statsTable([{ label: v, s: s }]));
        detail.appendChild(histogram([{ label: v, values: x }], { xlab: v, H: 300 }));
        detail.appendChild(boxes([{ label: v, values: x }], { H: 160, ylab: v }));
      } else {
        var counts = {};
        x.forEach(function (z) { var k = z === null ? "<Missing>" : z; counts[k] = (counts[k] || 0) + 1; });
        var keys = Object.keys(counts).sort(function (a, b) { return counts[b] - counts[a]; });
        detail.appendChild(h("p", { class: "za-mod-note", text: keys.length + " levels \u00b7 " + fmt(x.length) + " values" }));
        detail.appendChild(hbars(keys.slice(0, 30).map(function (k) { return { label: k, parts: [counts[k]], text: counts[k] + " (" + (100 * counts[k] / x.length).toFixed(1) + "%)" }; }), { L: 230 }));
        if (keys.length > 30) note(detail, "The 30 most frequent of " + keys.length + " levels.");
      }
    },
    code: function (ctx) { return "summary(" + (ctx.st.ds || "ADSL") + "$" + (ctx.st.v || "AGE") + ")"; }
  });

  T.register("file-viewer", {
    render: function (el, ctx) {
      var names = A().datasets();
      if (names.indexOf(ctx.st.ds) < 0) ctx.st.ds = "ADSL";
      var list = h("div", { class: "za-files" }, names.map(function (n) {
        return h("button", { type: "button", class: "za-file" + (n === ctx.st.ds ? " active" : ""), onclick: function () { ctx.st.ds = n; ctx.redraw(); } }, [h("b", { text: n.toLowerCase() + ".csv" }), h("small", { text: fmt(A().source()[n].n) + " rows" })]);
      }));
      var df = A().rowsOf(ctx.st.ds, ctx.mask);
      var t = tableRows(ctx.st.ds, df);
      var csv = P().csv(t.cols, t.rows);
      var lines = csv.split("\n");
      var view = h("div", { class: "za-file-view" }, [
        h("div", { class: "za-file-bar" }, [h("b", { text: ctx.st.ds.toLowerCase() + ".csv" }), h("span", { class: "tn-grow" }),
          h("button", { type: "button", class: "zl-btn zl-btn-sm", text: "Download", onclick: function () { P().download(ctx.st.ds.toLowerCase() + ".csv", csv, "text/csv"); } })]),
        h("pre", { class: "za-file-pre", text: lines.slice(0, 60).join("\n") + (lines.length > 61 ? "\n\u2026 " + fmt(lines.length - 61) + " more lines" : "") })
      ]);
      el.appendChild(h("div", { class: "za-files-layout" }, [list, view]));
      note(el, "The files of this page: its datasets (the columns it carries), with the filters of the sidebar. The app lists the files of its data folder.");
    },
    code: function (ctx) { return "write.csv(" + (ctx.st.ds || "ADSL") + ", \"" + (ctx.st.ds || "ADSL").toLowerCase() + ".csv\", row.names = FALSE)"; }
  });

  /* ---- Exploratory Analysis ----------------------------------------------------------------------- */

  T.register("missing-data", {
    render: function (el, ctx) {
      var names = A().datasets();
      if (names.indexOf(ctx.st.ds) < 0) ctx.st.ds = "ADSL";
      var out = layout(el, [select("Dataset", names, ctx.st.ds, function (v) { ctx.st.ds = v; ctx.redraw(); }), check("Only the variables with missing values", ctx.st.only !== false, function (v) { ctx.st.only = v; ctx.redraw(); })]);
      var df = A().rowsOf(ctx.st.ds, ctx.mask);
      var n = df.subj_.length;
      var rows = Object.keys(A().source()[ctx.st.ds].cols).map(function (v) {
        var m = df[v].filter(function (z) { return z === null || z === undefined || (typeof z === "number" && isNaN(z)); }).length;
        return { v: v, m: m };
      }).filter(function (r) { return ctx.st.only === false || r.m > 0; }).sort(function (a, b) { return b.m - a.m; });
      title(out, "Missing values: " + ctx.st.ds, fmt(n) + " rows: the share of missing values of each variable.");
      if (!rows.length) { empty(out, "No missing values in " + ctx.st.ds + " (with these filters)."); return; }
      out.appendChild(hbars(rows.map(function (r) { return { label: r.v, parts: [n ? r.m / n : 0, n ? (n - r.m) / n : 0], text: r.m + " (" + (n ? (100 * r.m / n).toFixed(1) : 0) + "%)" }; }),
        { max: 1, fmt: function (t) { return Math.round(t * 100) + "%"; }, colors: ["var(--tn-signal)", "color-mix(in srgb, var(--tn-accent) 30%, var(--tn-panel))"], parts: ["missing", "present"] }));
      out.appendChild(C().legend([{ label: "Missing", color: "var(--tn-signal)" }, { label: "Present", color: "color-mix(in srgb, var(--tn-accent) 30%, var(--tn-panel))" }]));
    },
    code: function (ctx) { var d = ctx.st.ds || "ADSL"; return "colSums(is.na(" + d + ")) / nrow(" + d + ")"; }
  });

  T.register("distribution", {
    render: function (el, ctx) {
      var st = ctx.st;
      if (!st.v) st.v = vars("ADSL", "numeric").indexOf("BMRKR1") >= 0 ? "BMRKR1" : vars("ADSL", "numeric")[0];
      var out = layout(el, [
        select("Variable", opts("ADSL", "numeric"), st.v, function (v) { st.v = v; ctx.redraw(); }),
        select("Group by", opts("ADSL", "factor"), st.by || "", function (v) { st.by = v || null; ctx.redraw(); }, { none: "(none)" }),
        select("Bins", ["10", "20", "30", "50"], String(st.bins || 30), function (v) { st.bins = +v; ctx.redraw(); })
      ]);
      var df = A().rowsOf("ADSL", ctx.mask, [st.v].concat(st.by ? [st.by] : []));
      var groups = groupsOf(df, st.by).map(function (g) { return { label: g.label, values: pick(df[st.v], g.rows) }; });
      title(out, "Distribution of " + st.v + (st.by ? " by " + st.by : ""), label("ADSL", st.v));
      if (!nums(df[st.v]).length) { empty(out); return; }
      out.appendChild(histogram(groups, { xlab: st.v, bins: st.bins || 30 }));
      if (st.by) out.appendChild(C().legend(groups.map(function (g) { return { label: g.label }; })));
      out.appendChild(statsTable(groups.map(function (g) { return { label: g.label, s: stats(g.values) }; })));
    },
    code: function (ctx) { return "library(ggplot2)\nggplot(ADSL, aes(x = " + ctx.st.v + (ctx.st.by ? ", fill = " + ctx.st.by : "") + ")) +\n  geom_histogram(bins = " + (ctx.st.bins || 30) + (ctx.st.by ? ", position = \"identity\", alpha = 0.5" : "") + ")"; }
  });

  T.register("outliers", {
    render: function (el, ctx) {
      var st = ctx.st;
      if (!A().source().ADLB) { missingDs(el, "ADLB"); return; }
      st.v = st.v || "AVAL";
      var out = layout(el, [
        select("Variable (ADLB)", opts("ADLB", "numeric").filter(function (o) { return ["AVAL", "CHG", "PCHG", "BASE"].indexOf(o[0]) >= 0; }), st.v, function (v) { st.v = v; ctx.redraw(); }),
        select("Categorical factor", opts("ADLB", "factor").filter(function (o) { return ["PARAM", "PARAMCD"].indexOf(o[0]) >= 0; }), st.cat || "", function (v) { st.cat = v || null; ctx.redraw(); }, { none: "(none)" }),
        select("Method", [["iqr", "IQR: 1.5 \u00d7 the interquartile range"], ["z", "Z-score: |z| > 3"]], st.m || "iqr", function (v) { st.m = v; ctx.redraw(); })
      ]);
      var df = A().rowsOf("ADLB", ctx.mask, [st.v, "PARAMCD", "PARAM"].concat(st.cat ? [st.cat] : []));
      var groups = groupsOf(df, st.cat);
      title(out, "Outliers of ADLB " + st.v + (st.cat ? " by " + st.cat : ""), st.m === "z" ? "Values more than 3 standard deviations from the mean (of their category)." : "Values beyond 1.5 interquartile ranges of the quartiles (of their category).");
      var outl = [];
      var id = A().source().ADSL.cols.USUBJID;
      groups.forEach(function (g) {
        var v = pick(df[st.v], g.rows);
        var s = stats(v);
        g.rows.forEach(function (r, k) {
          var x = v[k];
          if (typeof x !== "number") return;
          var isOut = st.m === "z" ? Math.abs((x - s.mean) / s.sd) > 3 : x < s.q1 - 1.5 * (s.q3 - s.q1) || x > s.q3 + 1.5 * (s.q3 - s.q1);
          if (isOut) outl.push({ USUBJID: id ? E().levelOf(id, df.subj_[r]) : df.subj_[r], category: g.label, PARAMCD: df.PARAMCD[r], value: x });
        });
      });
      out.appendChild(boxes(groups.map(function (g) { return { label: g.label, values: pick(df[st.v], g.rows) }; }), { ylab: st.v }));
      out.appendChild(h("h4", { class: "tn-chart-h", text: outl.length + " outlier" + (outl.length === 1 ? "" : "s") + " of " + fmt(nums(df[st.v]).length) + " values" }));
      if (outl.length) out.appendChild(P().table({ cols: ["USUBJID", "category", "PARAMCD", "value"], rows: outl, per: 10, numeric: ["value"] }));
    },
    code: function (ctx) { return "x <- ADLB$" + (ctx.st.v || "AVAL") + "\nq <- quantile(x, c(0.25, 0.75), na.rm = TRUE)\noutliers <- ADLB[which(x < q[1] - 1.5 * diff(q) | x > q[2] + 1.5 * diff(q)), ]"; }
  });

  T.register("association", {
    render: function (el, ctx) {
      var st = ctx.st;
      st.ref = st.ref || "AGE";
      st.v = st.v || "ARMCD";
      var out = layout(el, [
        select("Reference variable", opts("ADSL"), st.ref, function (v) { st.ref = v; ctx.redraw(); }),
        select("Associated variable", opts("ADSL"), st.v, function (v) { st.v = v; ctx.redraw(); })
      ]);
      var df = A().rowsOf("ADSL", ctx.mask, [st.ref, st.v]);
      var tab = A().source().ADSL.cols;
      var refNum = tab[st.ref] && tab[st.ref].t === "n", vNum = tab[st.v] && tab[st.v].t === "n";
      title(out, st.ref + " and " + st.v, "The reference variable against the associated variable.");
      if (refNum && vNum) {
        out.appendChild(scatter(df[st.ref].map(function (x, i) { return { x: df[st.v][i], y: x }; }), { xlab: st.v, ylab: st.ref, fit: true }));
        var l = P().stats.linfit(df[st.ref].map(function (x, i) { return { x: df[st.v][i], y: x }; }).filter(function (p) { return typeof p.x === "number" && typeof p.y === "number"; }));
        if (l) note(out, "Linear fit: " + st.ref + " = " + f1(l.a, 3) + " + " + f1(l.b, 3) + " \u00d7 " + st.v);
      } else if (refNum && !vNum) {
        var gs = groupsOf(df, st.v);
        out.appendChild(boxes(gs.map(function (g) { return { label: g.label, values: pick(df[st.ref], g.rows) }; }), { ylab: st.ref, xlab: st.v }));
        out.appendChild(statsTable(gs.map(function (g) { return { label: g.label, s: stats(pick(df[st.ref], g.rows)) }; })));
      } else {
        crossTable(out, df, st.ref, st.v);
      }
    },
    code: function (ctx) { return "library(ggplot2)\nggplot(ADSL, aes(x = " + ctx.st.v + ", y = " + ctx.st.ref + ")) +\n  geom_boxplot()"; }
  });

  function crossTable(out, df, x, y) {
    var xl = A().levelsIn(df["." + x], df[x]), yl = A().levelsIn(df["." + y], df[y]);
    var cnt = {}, rowT = {}, colT = {}, n = 0;
    df[x].forEach(function (a, i) {
      var b = df[y][i];
      if (a === null || b === null) return;
      cnt[a + "\u0001" + b] = (cnt[a + "\u0001" + b] || 0) + 1;
      rowT[a] = (rowT[a] || 0) + 1; colT[b] = (colT[b] || 0) + 1; n++;
    });
    out.appendChild(h("div", { class: "tn-scroll-x" }, [h("table", { class: "za-table tn-zebra za-cross" }, [
      h("thead", null, [h("tr", null, [h("th", { text: x + " \\ " + y })].concat(yl.map(function (b) { return h("th", { class: "tn-num", text: b }); })).concat([h("th", { class: "tn-num za-col-all", text: "Total" })]))]),
      h("tbody", null, xl.map(function (a) {
        return h("tr", null, [h("th", { text: a })].concat(yl.map(function (b) { var k = cnt[a + "\u0001" + b] || 0; return h("td", { class: "tn-num", text: np(k, colT[b]) }); })).concat([h("td", { class: "tn-num za-col-all", text: np(rowT[a] || 0, n) })]));
      }).concat([h("tr", { class: "za-r-total" }, [h("th", { text: "Total" })].concat(yl.map(function (b) { return h("td", { class: "tn-num", text: String(colT[b] || 0) }); })).concat([h("td", { class: "tn-num za-col-all", text: String(n) })]))]))
    ])]));
    note(out, "Counts, with the share of each column (n (%)); the total column: the share of all.");
  }

  // ADLB of one parameter and visit, one value per subject ("Select lab" and "Select visit")
  function labOf(ctx, param, visit, v) {
    var df = A().rowsOf("ADLB", ctx.mask, ["PARAMCD", "AVISIT", v || "AVAL"]);
    var by = {};
    df.subj_.forEach(function (s, i) { if (df.PARAMCD[i] === param && (!visit || df.AVISIT[i] === visit) && typeof df[v || "AVAL"][i] === "number") by[s] = df[v || "AVAL"][i]; });
    return by;
  }
  function levelsOf(name, v) {
    var tab = A().source()[name];
    var c = tab && tab.cols[v];
    if (!c) return [];
    if (c.t === "n") return [];
    var seen = {};
    c.v.forEach(function (k) { if (k >= 0) seen[k] = true; });
    return arr(c.l).filter(function (l, i) { return seen[i]; });
  }
  function visitsOf(name, param) {
    var tab = A().source()[name];
    if (!tab || !tab.cols.AVISIT) return [];
    var pc = tab.cols.PARAMCD, vc = tab.cols.AVISIT, vn = tab.cols.AVISITN;
    var seen = {}, order = {};
    for (var i = 0; i < tab.n; i++) {
      if (param && E().levelOf(pc, i) !== param) continue;
      var v = E().levelOf(vc, i);
      if (v === null) continue;
      seen[v] = true;
      if (vn && order[v] === undefined) order[v] = vn.v[i];
    }
    var lv = vc.t === "f" ? arr(vc.l).filter(function (l) { return seen[l]; }) : Object.keys(seen);
    if (vn && vc.t !== "f") lv.sort(function (a, b) { return (order[a] || 0) - (order[b] || 0); });
    return lv;
  }

  T.register("bivariate-plots", {
    render: function (el, ctx) {
      var st = ctx.st;
      if (!A().source().ADLB) { missingDs(el, "ADLB"); return; }
      var params = levelsOf("ADLB", "PARAMCD");
      st.param = params.indexOf(st.param) >= 0 ? st.param : params.indexOf("ALT") >= 0 ? "ALT" : params[0];
      var visits = visitsOf("ADLB", st.param);
      st.visit = visits.indexOf(st.visit) >= 0 ? st.visit : visits.indexOf("SCREENING") >= 0 ? "SCREENING" : visits[0];
      st.x = st.x || "AGE";
      var out = layout(el, [
        select("x (ADSL)", opts("ADSL"), st.x, function (v) { st.x = v; ctx.redraw(); }),
        select("Select lab (ADLB PARAMCD)", params, st.param, function (v) { st.param = v; ctx.redraw(); }),
        select("Select visit (ADLB AVISIT)", visits, st.visit, function (v) { st.visit = v; ctx.redraw(); }),
        check("Colour by arm (ARM)", st.color !== false, function (v) { st.color = v; ctx.redraw(); })
      ]);
      var y = labOf(ctx, st.param, st.visit);
      var xs = A().adslOf(st.x, Object.keys(y).map(Number));
      var arm = A().adslOf("ARM", Object.keys(y).map(Number));
      var arms = A().levelsIn(A().source().ADSL.cols.ARM, arm);
      title(out, "ADLB AVAL (" + st.param + ", " + st.visit + ") by " + st.x, null);
      var ys = Object.keys(y).map(function (s) { return y[s]; });
      if (!ys.length) { empty(out); return; }
      if (A().source().ADSL.cols[st.x].t === "n") {
        out.appendChild(scatter(ys.map(function (v, i) { return { x: xs[i], y: v, c: st.color !== false ? arms.indexOf(arm[i]) : 0 }; }), { xlab: st.x, ylab: st.param + " AVAL" }));
      } else {
        var lv = A().levelsIn(A().source().ADSL.cols[st.x], xs);
        out.appendChild(boxes(lv.map(function (l) { return { label: l, values: ys.filter(function (_, i) { return xs[i] === l; }) }; }), { ylab: st.param + " AVAL", xlab: st.x }));
      }
      if (st.color !== false) out.appendChild(C().legend(arms.map(function (a) { return { label: a, dot: true }; })));
    },
    code: function (ctx) { return "library(ggplot2)\nanl <- merge(ADSL, subset(ADLB, PARAMCD == " + q(ctx.st.param) + " & AVISIT == " + q(ctx.st.visit) + "), by = \"USUBJID\")\nggplot(anl, aes(x = " + ctx.st.x + ", y = AVAL, colour = ARM.x)) +\n  geom_point()"; }
  });

  // ADRS of one parameter: a response per subject ("Choose endpoint")
  function respOf(ctx, param) {
    var df = A().rowsOf("ADRS", ctx.mask, ["PARAMCD", "AVALC"]);
    var by = {};
    df.subj_.forEach(function (s, i) { if (df.PARAMCD[i] === param && df.AVALC[i] !== null) by[s] = df.AVALC[i]; });
    return by;
  }
  function pfmt(p) { return !isFinite(p) ? "\u2014" : p < 0.0001 ? "<0.0001" : p.toFixed(4); }

  T.register("regression", {
    render: function (el, ctx) {
      var st = ctx.st;
      var src = A().source();
      st.y = st.y || "BMRKR1";
      var hasRs = !!src.ADRS;
      var params = hasRs ? levelsOf("ADRS", "PARAMCD") : [];
      st.param = params.indexOf(st.param) >= 0 ? st.param : params.indexOf("BESRSPI") >= 0 ? "BESRSPI" : params[0];
      st.x = st.x || (hasRs ? "ADRS:AVALC" : "AGE");
      var xopts = (hasRs ? [["ADRS:AVALC", "ADRS AVALC: the response"]] : []).concat(opts("ADSL").filter(function (o) { return o[0] !== st.y; }));
      var out = layout(el, [
        select("Response (ADSL)", opts("ADSL", "numeric"), st.y, function (v) { st.y = v; ctx.redraw(); }),
        select("Regressor", xopts, st.x, function (v) { st.x = v; ctx.redraw(); }),
        hasRs ? select("Choose endpoint (ADRS PARAMCD)", params, st.param, function (v) { st.param = v; ctx.redraw(); }) : null
      ]);
      var ids = [];
      ctx.mask.forEach(function (k, i) { if (k) ids.push(i); });
      var y = A().adslOf(st.y, ids);
      var x;
      if (st.x === "ADRS:AVALC") { var r = respOf(ctx, st.param); x = ids.map(function (s) { return r[s] === undefined ? null : r[s]; }); }
      else x = A().adslOf(st.x, ids);
      var keep = ids.map(function (_, i) { return typeof y[i] === "number" && x[i] !== null && x[i] !== undefined; });
      y = y.filter(function (_, i) { return keep[i]; });
      x = x.filter(function (_, i) { return keep[i]; });
      var xname = st.x === "ADRS:AVALC" ? "AVALC" : st.x;
      title(out, st.y + " ~ " + xname, "Linear regression (lm()): the response against the regressor.");
      if (y.length < 3) { empty(out); return; }
      var numeric = typeof x[0] === "number";
      var fit;
      if (numeric) {
        fit = P().stats.ols(y, x.map(function (v) { return [v]; }), [xname]);
        out.appendChild(scatter(x.map(function (v, i) { return { x: v, y: y[i] }; }), { xlab: xname, ylab: st.y, fit: true }));
      } else {
        var lv = Array.from(new Set(x)).sort();
        fit = P().stats.ols(y, x.map(function (v) { return lv.slice(1).map(function (l) { return v === l ? 1 : 0; }); }), lv.slice(1).map(function (l) { return xname + l; }));
        out.appendChild(boxes(lv.map(function (l) { return { label: l, values: y.filter(function (_, i) { return x[i] === l; }) }; }), { ylab: st.y, xlab: xname }));
      }
      if (!fit) { note(out, "The model could not be fitted (a regressor with one value?)."); return; }
      out.appendChild(h("div", { class: "tn-scroll-x" }, [h("table", { class: "za-table tn-zebra za-stats" }, [
        h("thead", null, [h("tr", null, ["", "Estimate", "Std. Error", "t value", "Pr(>|t|)"].map(function (c, i) { return h("th", { class: i ? "tn-num" : null, text: c }); }))]),
        h("tbody", null, fit.coef.map(function (c) { return h("tr", null, [h("td", { text: c.term }), h("td", { class: "tn-num", text: f1(c.est, 4) }), h("td", { class: "tn-num", text: f1(c.se, 4) }), h("td", { class: "tn-num", text: f1(c.t, 3) }), h("td", { class: "tn-num", text: pfmt(c.p) })]); }))
      ])]));
      note(out, "Residual standard error " + f1(fit.sigma, 3) + " on " + fit.df + " degrees of freedom \u00b7 R\u00b2 = " + f1(fit.r2, 4) + " \u00b7 n = " + fit.n);
    },
    code: function (ctx) {
      var st = ctx.st;
      if (st.x === "ADRS:AVALC") return "anl <- merge(ADSL, subset(ADRS, PARAMCD == " + q(st.param) + ")[c(\"USUBJID\", \"AVALC\")], by = \"USUBJID\")\nfit <- lm(" + st.y + " ~ AVALC, data = anl)\nsummary(fit)";
      return "fit <- lm(" + st.y + " ~ " + st.x + ", data = ADSL)\nsummary(fit)";
    }
  });

  T.register("response-plot", {
    render: function (el, ctx) {
      var st = ctx.st;
      if (!A().source().ADRS) { missingDs(el, "ADRS"); return; }
      var params = levelsOf("ADRS", "PARAMCD");
      st.param = params.indexOf(st.param) >= 0 ? st.param : params.indexOf("BESRSPI") >= 0 ? "BESRSPI" : params[0];
      st.x = st.x || (A().source().ADSL.cols.STRATA2 ? "STRATA2" : "ARM");
      var out = layout(el, [
        select("Choose endpoint (ADRS PARAMCD)", params, st.param, function (v) { st.param = v; ctx.redraw(); }),
        select("X variable (ADSL)", opts("ADSL", "factor"), st.x, function (v) { st.x = v; ctx.redraw(); }),
        check("Counts instead of shares", !!st.counts, function (v) { st.counts = v; ctx.redraw(); })
      ]);
      var r = respOf(ctx, st.param);
      var subj = Object.keys(r).map(Number);
      var xs = A().adslOf(st.x, subj);
      var resp = subj.map(function (s) { return r[s]; });
      var rl = A().levelsIn(A().source().ADRS.cols.AVALC, resp);
      var xl = A().levelsIn(A().source().ADSL.cols[st.x], xs);
      title(out, "Response (" + st.param + ") by " + st.x, "The responses (ADRS AVALC) of the patients of each group.");
      if (!subj.length) { empty(out); return; }
      out.appendChild(hbars(xl.map(function (l) {
        var here = resp.filter(function (_, i) { return xs[i] === l; });
        var parts = rl.map(function (v) { var k = here.filter(function (z) { return z === v; }).length; return st.counts ? k : here.length ? k / here.length : 0; });
        return { label: l + " (n = " + here.length + ")", parts: parts, text: "" };
      }), { max: st.counts ? undefined : 1, fmt: st.counts ? undefined : function (t) { return Math.round(t * 100) + "%"; }, parts: rl }));
      out.appendChild(C().legend(rl.map(function (v) { return { label: v }; })));
    },
    code: function (ctx) { return "library(ggplot2)\nanl <- merge(ADSL, subset(ADRS, PARAMCD == " + q(ctx.st.param) + "), by = \"USUBJID\")\nggplot(anl, aes(x = " + ctx.st.x + ".x, fill = AVALC)) +\n  geom_bar(position = \"fill\")"; }
  });

  T.register("scatterplot-matrix", {
    render: function (el, ctx) {
      var st = ctx.st;
      var nv = vars("ADSL", "numeric");
      st.vars = (st.vars || ["AGE", "BMRKR1"]).filter(function (v) { return nv.indexOf(v) >= 0; });
      if (st.vars.length < 2) st.vars = nv.slice(0, 2);
      var out = layout(el, [select("Variables (ADSL, up to 5)", opts("ADSL", "numeric"), st.vars, function (v) { st.vars = v.slice(0, 5); ctx.redraw(); }, { multiple: true, help: "Ctrl/Cmd+click to pick several" })]);
      var df = A().rowsOf("ADSL", ctx.mask, st.vars.concat(["ARM"]));
      var k = st.vars.length, cell = Math.min(220, Math.floor(860 / k));
      title(out, "Scatterplot matrix", "Each pair of variables; the diagonal: their distributions; above: the correlations (Pearson).");
      var arms = A().levelsIn(df[".ARM"], df.ARM);
      var grid = h("div", { class: "za-spm", style: "grid-template-columns:repeat(" + k + ", 1fr)" });
      st.vars.forEach(function (yv, r) {
        st.vars.forEach(function (xv, c) {
          var box = h("div", { class: "za-spm-cell" });
          if (r === c) { box.appendChild(h("b", { class: "za-spm-name", text: yv })); box.appendChild(histogram([{ label: yv, values: df[yv] }], { W: cell * 2, H: cell * 1.3, bins: 15 })); }
          else if (r < c) {
            var pts = df[xv].map(function (x, i) { return [x, df[yv][i]]; }).filter(function (p) { return typeof p[0] === "number" && typeof p[1] === "number"; });
            var mx = pts.reduce(function (s, p) { return s + p[0]; }, 0) / pts.length, my = pts.reduce(function (s, p) { return s + p[1]; }, 0) / pts.length;
            var sxy = 0, sxx = 0, syy = 0;
            pts.forEach(function (p) { sxy += (p[0] - mx) * (p[1] - my); sxx += (p[0] - mx) * (p[0] - mx); syy += (p[1] - my) * (p[1] - my); });
            var cor = sxy / Math.sqrt(sxx * syy);
            box.appendChild(h("div", { class: "za-spm-cor", style: "--r:" + Math.abs(cor || 0) }, [h("b", { text: isFinite(cor) ? cor.toFixed(2) : "\u2014" }), h("small", { text: "n = " + pts.length })]));
          } else {
            box.appendChild(scatter(df[xv].map(function (x, i) { return { x: x, y: df[yv][i], c: arms.indexOf(df.ARM[i]) }; }), { W: cell * 2, H: cell * 1.3, r: 2.6, xlab: xv, ylab: yv }));
          }
          grid.appendChild(box);
        });
      });
      out.appendChild(grid);
      out.appendChild(C().legend(arms.map(function (a) { return { label: a, dot: true }; })));
    },
    code: function (ctx) { return "pairs(ADSL[c(" + (ctx.st.vars || []).map(q).join(", ") + ")], col = as.integer(ADSL$ARM))"; }
  });

  T.register("scatterplot", {
    render: function (el, ctx) {
      var st = ctx.st;
      st.x = st.x || "AGE"; st.y = st.y || "BMRKR1";
      var out = layout(el, [
        select("x (ADSL)", opts("ADSL", "numeric"), st.x, function (v) { st.x = v; ctx.redraw(); }),
        select("y (ADSL)", opts("ADSL", "numeric"), st.y, function (v) { st.y = v; ctx.redraw(); }),
        select("Color by", opts("ADSL", "factor"), st.color || "", function (v) { st.color = v || null; ctx.redraw(); }, { none: "(none)" }),
        check("Add a linear fit", !!st.fit, function (v) { st.fit = v; ctx.redraw(); })
      ]);
      var df = A().rowsOf("ADSL", ctx.mask, [st.x, st.y].concat(st.color ? [st.color] : []));
      var lv = st.color ? A().levelsIn(df["." + st.color], df[st.color]) : null;
      title(out, st.y + " against " + st.x, null);
      out.appendChild(scatter(df[st.x].map(function (x, i) { return { x: x, y: df[st.y][i], c: lv ? lv.indexOf(df[st.color][i]) : 0 }; }), { xlab: st.x, ylab: st.y, fit: st.fit, groups: lv, r: 2.5 }));
      if (lv) out.appendChild(C().legend(lv.map(function (l) { return { label: l, dot: true }; })));
    },
    code: function (ctx) { var st = ctx.st; return "library(ggplot2)\nggplot(ADSL, aes(x = " + st.x + ", y = " + st.y + (st.color ? ", colour = " + st.color : "") + ")) +\n  geom_point(size = 2.5, alpha = 0.8)" + (st.fit ? " +\n  geom_smooth(method = \"lm\", se = FALSE)" : ""); }
  });

  T.register("table-choices", {
    render: function (el, ctx) {
      var st = ctx.st;
      st.x = st.x || (A().source().ADSL.cols.STRATA2 ? "STRATA2" : "SEX");
      st.y = st.y || (A().source().ADSL.cols.ARMCD ? "ARMCD" : "ARM");
      var out = layout(el, [
        select("Row values (x)", opts("ADSL", "factor"), st.x, function (v) { st.x = v; ctx.redraw(); }),
        select("Column values (y)", opts("ADSL", "factor"), st.y, function (v) { st.y = v; ctx.redraw(); })
      ]);
      var df = A().rowsOf("ADSL", ctx.mask, [st.x, st.y]);
      title(out, "Cross table: " + st.x + " by " + st.y, null);
      crossTable(out, df, st.x, st.y);
    },
    code: function (ctx) { return "table(ADSL$" + ctx.st.x + ", ADSL$" + ctx.st.y + ")"; }
  });

  T.register("principal-component-analysis", {
    render: function (el, ctx) {
      var st = ctx.st;
      if (!A().source().ADLB) { missingDs(el, "ADLB"); return; }
      var params = levelsOf("ADLB", "PARAMCD");
      var visits = visitsOf("ADLB");
      st.visit = visits.indexOf(st.visit) >= 0 ? st.visit : visits.indexOf("WEEK 5 DAY 36") >= 0 ? "WEEK 5 DAY 36" : visits[visits.length - 1];
      st.params = (st.params || params).filter(function (p) { return params.indexOf(p) >= 0; });
      st.plot = st.plot || "biplot";
      var out = layout(el, [
        select("Lab parameters (the columns of ADLBPCA)", params, st.params, function (v) { st.params = v; ctx.redraw(); }, { multiple: true }),
        select("Visit", visits, st.visit, function (v) { st.visit = v; ctx.redraw(); }),
        select("Plot type", [["biplot", "Biplot"], ["elbow", "Elbow plot"], ["circle", "Circle plot"]], st.plot, function (v) { st.plot = v; ctx.redraw(); }),
        check("Standardise the variables", st.scale !== false, function (v) { st.scale = v; ctx.redraw(); })
      ]);
      var cols = st.params.map(function (p) { return labOf(ctx, p, st.visit); });
      var subj = Object.keys(cols[0] || {}).filter(function (s) { return cols.every(function (c) { return typeof c[s] === "number"; }); }).map(Number);
      title(out, "Principal components of " + st.params.length + " lab parameters at " + st.visit, "ADLB AVAL, one column per parameter (as ADLBPCA); " + subj.length + " patients with all of them.");
      if (st.params.length < 2 || subj.length < 3) { empty(out, "Pick at least two parameters with values at this visit."); return; }
      var X = subj.map(function (s) { return cols.map(function (c) { return c[s]; }); });
      var k = st.params.length, n = X.length;
      var mu = [], sd = [];
      for (var j = 0; j < k; j++) { var col = X.map(function (r) { return r[j]; }); mu.push(E().mean(col)); sd.push(st.scale !== false ? E().sd(col) || 1 : 1); }
      var Z = X.map(function (r) { return r.map(function (v, j2) { return (v - mu[j2]) / sd[j2]; }); });
      var Cm = [];
      for (var a = 0; a < k; a++) { Cm.push([]); for (var b = 0; b < k; b++) { var s = 0; for (var i = 0; i < n; i++) s += Z[i][a] * Z[i][b]; Cm[a].push(s / (n - 1)); } }
      var eg = P().stats.eigen(Cm);
      var tot = eg.values.reduce(function (s2, v) { return s2 + Math.max(0, v); }, 0);
      var arm = A().adslOf("ARM", subj);
      var arms = A().levelsIn(A().source().ADSL.cols.ARM, arm);
      if (st.plot === "elbow") {
        out.appendChild(hbars(eg.values.map(function (v, i) { return { label: "PC" + (i + 1), parts: [Math.max(0, v) / tot], text: (100 * Math.max(0, v) / tot).toFixed(1) + "%" }; }), { max: 1, fmt: function (t) { return Math.round(t * 100) + "%"; } }));
      } else if (st.plot === "circle") {
        var g = C().chart(520, 520, "Circle plot");
        var cx = 260, cy = 260, R = 220;
        g.appendChild(svg("circle", { cx: cx, cy: cy, r: R, class: "tn-grid", fill: "none" }));
        g.appendChild(svg("line", { x1: cx - R, x2: cx + R, y1: cy, y2: cy, class: "tn-ax" }));
        g.appendChild(svg("line", { x1: cx, x2: cx, y1: cy - R, y2: cy + R, class: "tn-ax" }));
        st.params.forEach(function (p, j2) {
          var l1 = eg.vectors[0][j2] * Math.sqrt(Math.max(0, eg.values[0])), l2 = eg.vectors[1][j2] * Math.sqrt(Math.max(0, eg.values[1]));
          g.appendChild(svg("line", { x1: cx, y1: cy, x2: cx + R * l1, y2: cy - R * l2, style: "stroke:var(--tn-arm-2);stroke-width:2" }));
          g.appendChild(svg("text", { x: cx + R * l1 * 1.06, y: cy - R * l2 * 1.06, "text-anchor": "middle", class: "tn-strong" }, [p]));
        });
        out.appendChild(g);
      } else {
        var pts = Z.map(function (r, i) { return { x: r.reduce(function (s3, v, j3) { return s3 + v * eg.vectors[0][j3]; }, 0), y: r.reduce(function (s3, v, j3) { return s3 + v * eg.vectors[1][j3]; }, 0), c: arms.indexOf(arm[i]) }; });
        out.appendChild(scatter(pts, { xlab: "PC1 (" + (100 * eg.values[0] / tot).toFixed(1) + "%)", ylab: "PC2 (" + (100 * eg.values[1] / tot).toFixed(1) + "%)", r: 2.6 }));
        out.appendChild(C().legend(arms.map(function (a2) { return { label: a2, dot: true }; })));
      }
      out.appendChild(h("div", { class: "tn-scroll-x" }, [h("table", { class: "za-table tn-zebra za-stats" }, [
        h("thead", null, [h("tr", null, [h("th", { text: "" })].concat(eg.values.map(function (_, i) { return h("th", { class: "tn-num", text: "PC" + (i + 1) }); })))]),
        h("tbody", null, [h("tr", null, [h("td", { text: "Proportion of variance" })].concat(eg.values.map(function (v) { return h("td", { class: "tn-num", text: (Math.max(0, v) / tot).toFixed(3) }); })))].concat(st.params.map(function (p, j4) {
          return h("tr", null, [h("td", { text: p + " (loading)" })].concat(eg.vectors.map(function (vec) { return h("td", { class: "tn-num", text: vec[j4].toFixed(3) }); })));
        })))
      ])]));
    },
    code: function (ctx) {
      var st = ctx.st;
      return "wide <- reshape(subset(ADLB, AVISIT == " + q(st.visit) + " & PARAMCD %in% c(" + (st.params || []).map(q).join(", ") + "))[c(\"USUBJID\", \"PARAMCD\", \"AVAL\")],\n  idvar = \"USUBJID\", timevar = \"PARAMCD\", direction = \"wide\")\npca <- prcomp(na.omit(wide[-1]), scale. = " + (st.scale !== false ? "TRUE" : "FALSE") + ")\nsummary(pca)\nbiplot(pca)";
    }
  });

  /* ---- Safety Analysis ------------------------------------------------------------------------------ */

  T.register("demographic-table-safety", {
    render: function (el, ctx) {
      var st = ctx.st;
      var avail = vars("ADSL").filter(function (v) { return v !== "USUBJID"; });
      st.vars = (st.vars || ["SEX", "AGE", "RACE"]).filter(function (v) { return avail.indexOf(v) >= 0; });
      st.arm = st.arm || "ACTARM";
      var out = layout(el, [
        select("Arm variable", ["ACTARMCD", "ACTARM"].filter(function (v) { return A().source().ADSL.cols[v]; }), st.arm, function (v) { st.arm = v; ctx.redraw(); }),
        select("Summarize variables", avail.map(function (v) { return [v, label("ADSL", v)]; }), st.vars, function (v) { st.vars = v; ctx.redraw(); }, { multiple: true })
      ]);
      var groups = armGroups(ctx, st.arm, true);
      var cols = groups.map(function (g) { return { label: g.label, n: g.n, all: g.all }; });
      var src = A().source();
      var rows = [];
      st.vars.forEach(function (v) {
        var c = src.ADSL.cols[v];
        if (!c) return;
        rows.push({ label: c.label || v, kind: "head", cells: groups.map(function () { return ""; }) });
        var vals = groups.map(function (g) { return Object.keys(g.subj).map(function (s) { return E().levelOf(c, +s); }); });
        if (c.t === "n") {
          var ss = vals.map(stats);
          rows.push({ label: "n", indent: 1, cells: ss.map(function (s) { return String(s.n); }) });
          rows.push({ label: "Mean (SD)", indent: 1, cells: ss.map(function (s) { return f1(s.mean) + " (" + f1(s.sd) + ")"; }) });
          rows.push({ label: "Median", indent: 1, cells: ss.map(function (s) { return f1(s.median); }) });
          rows.push({ label: "Min - Max", indent: 1, cells: ss.map(function (s) { return f1(s.min) + " - " + f1(s.max); }) });
        } else {
          var lv = A().levelsIn(c, [].concat.apply([], vals));
          rows.push({ label: "n", indent: 1, cells: vals.map(function (x) { return String(x.filter(function (z) { return z !== null; }).length); }) });
          lv.forEach(function (l) { rows.push({ label: l, indent: 1, cells: vals.map(function (x, i) { return np(x.filter(function (z) { return z === l; }).length, groups[i].n); }) }); });
        }
      });
      title(out, "Demographic Table (Safety)", "ADSL, the safety population, by " + st.arm + ".");
      out.appendChild(armTable(cols, rows, "Computed in this page (as tern's analyze_vars())."));
    },
    code: function (ctx) { return "library(tern)\nlyt <- basic_table(show_colcounts = TRUE) %>%\n  split_cols_by(" + q(ctx.st.arm || "ACTARM") + ") %>%\n  add_overall_col(\"All Patients\") %>%\n  analyze_vars(c(" + (ctx.st.vars || []).map(q).join(", ") + "))\nbuild_table(lyt, ADSL)"; }
  });

  function nativeModule(id, what) {
    return {
      render: function (el, ctx) {
        title(el, what, tlgNote(id.replace(/_ARD$/, "")));
        el.appendChild(A().liveTable(id, "Computed in this page on " + A().source().label + " with the filters of the sidebar: the numbers of the TLG Catalog's " + id.replace(/_ARD$/, "") + " (tested against tern), the same ARD as " + id + " (cards)."));
      },
      code: function () { return tlgCode(id.replace(/_ARD$/, "")); }
    };
  }
  T.register("ae-summary", nativeModule("AET01_ARD", "AE Summary"));
  T.register("ae-by-term", nativeModule("AET02_ARD", "AE by Term"));

  // the patients of the safety population with adverse events, by arm
  function aeOf(ctx) {
    var df = A().rowsOf("ADAE", ctx.mask, ["AEBODSYS", "AEDECOD", "AETOXGR", "SAFFL", "ANL01FL"]);
    return df;
  }
  T.register("ae-table-by-grade", {
    render: function (el, ctx) {
      if (!A().source().ADAE || !A().source().ADAE.cols.AETOXGR) { missingDs(el, "ADAE AETOXGR (the grades)"); return; }
      var groups = armGroups(ctx, "ACTARM", true);
      var df = aeOf(ctx);
      var grades = levelsOf("ADAE", "AETOXGR");
      var gnum = function (g) { var x = parseFloat(g); return isNaN(x) ? -1 : x; };
      var worst = {}; // key -> subject -> grade
      var put = function (k, s, g) { var m = worst[k] || (worst[k] = {}); if (m[s] === undefined || gnum(g) > gnum(m[s])) m[s] = g; };
      df.subj_.forEach(function (s, i) {
        var g = df.AETOXGR[i];
        if (g === null) return;
        put("", s, g); put(df.AEBODSYS[i], s, g); put(df.AEBODSYS[i] + "\u0001" + df.AEDECOD[i], s, g);
      });
      var gradeRows = function (key, indent) {
        var m = worst[key] || {};
        var rows = [{ label: "- Any Grade -", indent: indent, cells: groups.map(function (gr) { return np(Object.keys(m).filter(function (s) { return gr.subj[s]; }).length, gr.n); }) }];
        grades.forEach(function (g) { rows.push({ label: "Grade " + g, indent: indent + 1, cells: groups.map(function (gr) { return np(Object.keys(m).filter(function (s) { return gr.subj[s] && m[s] === g; }).length, gr.n); }) }); });
        return rows;
      };
      var rows = [{ label: "- Any adverse events -", kind: "head", cells: groups.map(function () { return ""; }) }].concat(gradeRows("", 1));
      var socs = {};
      df.AEBODSYS.forEach(function (s, i) { var p = df.AEDECOD[i]; (socs[s] = socs[s] || {})[p] = true; });
      var nOf = function (k) { return Object.keys(worst[k] || {}).length; };
      Object.keys(socs).sort(function (a, b) { return nOf(b) - nOf(a) || (a < b ? -1 : 1); }).forEach(function (s) {
        rows.push({ label: s, kind: "soc", cells: groups.map(function () { return ""; }) });
        rows = rows.concat(gradeRows(s, 1));
        Object.keys(socs[s]).sort(function (a, b) { return nOf(s + "\u0001" + b) - nOf(s + "\u0001" + a); }).forEach(function (p) {
          rows.push({ label: p, kind: "pt", indent: 1, cells: groups.map(function () { return ""; }) });
          rows = rows.concat(gradeRows(s + "\u0001" + p, 2));
        });
      });
      title(el, "AE Table by Grade", "Patients by the worst grade (AETOXGR) of their adverse events: overall, by body system and preferred term; safety population, by ACTARM.");
      el.appendChild(armTable(groups.map(function (g) { return { label: g.label, n: g.n, all: g.all }; }), rows, "Computed in this page. " + tlgNote("AET04")));
    },
    code: function () { return tlgCode("AET04"); }
  });
  T.register("ae-rates-adjusted-for-patient-years-at-risk", {
    render: function (el) { title(el, "AE Rates Adjusted for Patient-Years at Risk", "ADAETTE: time to the first adverse event, per 100 patient-years."); builtResult(el, "AET05", "This module needs ADAETTE, which the page does not carry."); },
    code: function () { return tlgCode("AET05"); }
  });
  T.register("adverse-events-by-smq-table", {
    render: function (el) { title(el, "Adverse Events by SMQ Table", "Adverse events in the standardised MedDRA queries (SMQ) and customised queries."); builtResult(el, "AET09_SMQ", "This module needs the SMQ baskets of ADAE, which the page does not carry."); },
    code: function () { return tlgCode("AET09_SMQ"); }
  });

  // a BDS dataset (ADLB, ADVS, ADEG): rows of one parameter, with the arm of ADSL
  function bds(ctx, name, param, vs) {
    var df = A().rowsOf(name, ctx.mask, ["PARAMCD", "PARAM", "AVISIT", "AVISITN", "AVAL", "CHG", "ANRIND", "BNRIND", "ATOXGR", "BTOXGR", "AVALU"].concat(vs || []));
    var rows = [];
    df.subj_.forEach(function (s, i) { if (!param || df.PARAMCD[i] === param) rows.push(i); });
    return { df: df, rows: rows };
  }
  function paramSelect(ctx, name, dflt) {
    var params = levelsOf(name, "PARAMCD");
    ctx.st.param = params.indexOf(ctx.st.param) >= 0 ? ctx.st.param : params.indexOf(dflt) >= 0 ? dflt : params[0];
    return select("Parameter (" + name + " PARAMCD)", params, ctx.st.param, function (v) { ctx.st.param = v; ctx.redraw(); });
  }

  T.register("labs-summary", {
    render: function (el, ctx) {
      if (!A().source().ADLB) { missingDs(el, "ADLB"); return; }
      var st = ctx.st;
      st.v = st.v || "AVAL";
      var out = layout(el, [paramSelect(ctx, "ADLB", "ALT"), select("Summarize", ["AVAL", "CHG"], st.v, function (v) { st.v = v; ctx.redraw(); })]);
      var groups = armGroups(ctx, "ACTARM", false);
      var b = bds(ctx, "ADLB", st.param);
      var visits = visitsOf("ADLB", st.param);
      var rows = [];
      visits.forEach(function (vis) {
        rows.push({ label: vis, kind: "head", cells: groups.map(function () { return ""; }) });
        var vals = groups.map(function (g) { return b.rows.filter(function (i) { return b.df.AVISIT[i] === vis && g.subj[b.df.subj_[i]]; }).map(function (i) { return b.df[st.v][i]; }); });
        var ss = vals.map(stats);
        rows.push({ label: "n", indent: 1, cells: ss.map(function (s) { return String(s.n); }) });
        rows.push({ label: "Mean (SD)", indent: 1, cells: ss.map(function (s) { return s.n ? f1(s.mean, 2) + " (" + f1(s.sd, 2) + ")" : ""; }) });
        rows.push({ label: "Median", indent: 1, cells: ss.map(function (s) { return s.n ? f1(s.median, 2) : ""; }) });
        rows.push({ label: "Min - Max", indent: 1, cells: ss.map(function (s) { return s.n ? f1(s.min, 2) + " - " + f1(s.max, 2) : ""; }) });
      });
      title(out, "Labs Summary: " + st.param + " (" + st.v + ")", "ADLB by visit, safety population, by ACTARM.");
      out.appendChild(armTable(groups.map(function (g) { return { label: g.label, n: g.n }; }), rows, "Computed in this page. " + tlgNote("LBT01")));
    },
    code: function () { return tlgCode("LBT01"); }
  });

  function worstGrade(ctx, name, param, dir) {
    // each patient's worst post-baseline grade in a direction ("low": negative grades, "high": positive)
    var b = bds(ctx, name, param);
    var out = {};
    b.rows.forEach(function (i) {
      var g = parseFloat(b.df.ATOXGR[i]);
      if (isNaN(g) || (b.df.AVISITN[i] !== null && b.df.AVISITN[i] <= 0)) return;
      var v = dir === "low" ? -g : g;
      var s = b.df.subj_[i];
      if (out[s] === undefined || v > out[s]) out[s] = v;
    });
    return out;
  }
  T.register("grade-laboratory-abnormality-table", {
    render: function (el, ctx) {
      var src = A().source();
      if (!src.ADLB || !src.ADLB.cols.ATOXGR) { title(el, "Grade Laboratory Abnormality Table", null); builtResult(el, "LBT07", "This module needs ADLB's toxicity grades (ATOXGR, BTOXGR)."); return; }
      var st = ctx.st;
      st.dir = st.dir || "low";
      var out = layout(el, [paramSelect(ctx, "ADLB", "ALT"), select("Direction", [["low", "Low (WGRLOVFL)"], ["high", "High (WGRHIVFL)"]], st.dir, function (v) { st.dir = v; ctx.redraw(); })]);
      var groups = armGroups(ctx, "ACTARM", false);
      var b = bds(ctx, "ADLB", st.param);
      var base = {};
      b.rows.forEach(function (i) { var g = parseFloat(b.df.BTOXGR[i]); if (!isNaN(g)) base[b.df.subj_[i]] = st.dir === "low" ? Math.max(0, -g) : Math.max(0, g); });
      var worst = worstGrade(ctx, "ADLB", st.param, st.dir);
      var rows = [];
      [0, 1, 2, 3, 4].forEach(function (bg) {
        rows.push({ label: "Baseline grade " + bg, kind: "head", cells: groups.map(function (g) { return String(Object.keys(base).filter(function (s) { return g.subj[s] && base[s] === bg; }).length); }) });
        [0, 1, 2, 3, 4].forEach(function (wg) {
          rows.push({ label: "Post-baseline grade " + wg, indent: 1, cells: groups.map(function (g) {
            var den = Object.keys(base).filter(function (s) { return g.subj[s] && base[s] === bg; });
            var k = den.filter(function (s) { return Math.max(0, worst[s] || 0) === wg; }).length;
            return den.length ? np(k, den.length) : "0";
          }) });
        });
      });
      title(out, "Grade Laboratory Abnormality Table: " + st.param + " (" + st.dir + ")", "The worst post-baseline grade by the baseline grade, safety population, by ACTARM.");
      out.appendChild(armTable(groups.map(function (g) { return { label: g.label, n: g.n }; }), rows, "Computed in this page. " + tlgNote("LBT07")));
    },
    code: function () { return tlgCode("LBT07"); }
  });
  T.register("laboratory-test-results-with-highest-grade-post-baseline", {
    render: function (el, ctx) {
      var src = A().source();
      if (!src.ADLB || !src.ADLB.cols.ATOXGR) { title(el, "Laboratory test results with highest grade post-baseline", null); builtResult(el, "LBT14", "This module needs ADLB's toxicity grades (ATOXGR)."); return; }
      var groups = armGroups(ctx, "ARM", false);
      var params = levelsOf("ADLB", "PARAMCD").filter(function (p) { return ["ALT", "CRP", "IGA"].indexOf(p) >= 0; });
      if (!params.length) params = levelsOf("ADLB", "PARAMCD").slice(0, 3);
      var rows = [];
      params.forEach(function (p) {
        ["low", "high"].forEach(function (dir) {
          var w = worstGrade(ctx, "ADLB", p, dir);
          rows.push({ label: p + " (" + dir + ")", kind: "head", cells: groups.map(function (g) { return String(Object.keys(w).filter(function (s) { return g.subj[s]; }).length); }) });
          [1, 2, 3, 4].forEach(function (gr) {
            rows.push({ label: "Grade " + gr, indent: 1, cells: groups.map(function (g) { var den = Object.keys(w).filter(function (s) { return g.subj[s]; }); return np(den.filter(function (s) { return w[s] === gr; }).length, den.length); }) });
          });
        });
      });
      title(el, "Laboratory test results with highest grade post-baseline", "The highest post-baseline grade of each patient (low and high), by ARM.");
      el.appendChild(armTable(groups.map(function (g) { return { label: g.label, n: g.n }; }), rows, "Computed in this page. " + tlgNote("LBT14")));
    },
    code: function () { return tlgCode("LBT14"); }
  });

  T.register("exposure-summary", {
    render: function (el, ctx) {
      if (!A().source().ADEX) { title(el, "Exposure Summary", null); builtResult(el, "EXT01", "This module needs ADEX, which these data do not carry in this page."); return; }
      var groups = armGroups(ctx, "ACTARM", true);
      var b = bds(ctx, "ADEX", null, ["PARCAT2"]);
      var params = levelsOf("ADEX", "PARAMCD");
      var rows = [];
      params.forEach(function (p) {
        var idx = b.rows.filter(function (i) { return b.df.PARAMCD[i] === p; });
        if (!idx.length) return;
        rows.push({ label: b.df.PARAM[idx[0]] || p, kind: "head", cells: groups.map(function () { return ""; }) });
        var vals = groups.map(function (g) { return idx.filter(function (i) { return g.subj[b.df.subj_[i]]; }).map(function (i) { return b.df.AVAL[i]; }); });
        var ss = vals.map(stats);
        rows.push({ label: "n", indent: 1, cells: ss.map(function (s) { return String(s.n); }) });
        rows.push({ label: "Mean (SD)", indent: 1, cells: ss.map(function (s) { return s.n ? f1(s.mean, 1) + " (" + f1(s.sd, 1) + ")" : ""; }) });
        rows.push({ label: "Median", indent: 1, cells: ss.map(function (s) { return s.n ? f1(s.median, 1) : ""; }) });
        rows.push({ label: "Min - Max", indent: 1, cells: ss.map(function (s) { return s.n ? f1(s.min, 1) + " - " + f1(s.max, 1) : ""; }) });
      });
      title(el, "Exposure Summary", "ADEX by parameter, safety population, by ACTARM.");
      el.appendChild(armTable(groups.map(function (g) { return { label: g.label, n: g.n, all: g.all }; }), rows, "Computed in this page. " + tlgNote("EXT01")));
    },
    code: function () { return tlgCode("EXT01"); }
  });
  T.register("duration-of-exposure-table", {
    render: function (el, ctx) {
      if (!A().source().ADEX) { title(el, "Duration of Exposure Table", null); builtResult(el, "RMPT01", "This module needs ADEX, which these data do not carry in this page."); return; }
      var groups = armGroups(ctx, "SEX", true);
      var b = bds(ctx, "ADEX", "TDURD");
      var dur = {};
      b.rows.forEach(function (i) { if (typeof b.df.AVAL[i] === "number") dur[b.df.subj_[i]] = b.df.AVAL[i]; });
      var cats = [["< 1 month", 0, 30], ["1 to <3 months", 30, 91], ["3 to <6 months", 91, 183], [">= 6 months", 183, Infinity]];
      var rows = cats.map(function (c) {
        return { label: c[0], cells: groups.map(function (g) {
          var s = Object.keys(dur).filter(function (x) { return g.subj[x] && dur[x] >= c[1] && dur[x] < c[2]; });
          var pt = s.reduce(function (a, x) { return a + dur[x]; }, 0);
          return np(s.length, g.n) + " \u00b7 " + Math.round(pt) + " d";
        }) };
      });
      title(el, "Duration of Exposure Table", "Patients and person-time (days) by duration of exposure (ADEX TDURD), by SEX.");
      el.appendChild(armTable(groups.map(function (g) { return { label: g.label, n: g.n, all: g.all }; }), rows, "Computed in this page. " + tlgNote("RMPT01")));
    },
    code: function () { return tlgCode("RMPT01"); }
  });
  T.register("vital-signs-abnormality", {
    render: function (el, ctx) {
      if (!A().source().ADVS) { missingDs(el, "ADVS"); return; }
      var groups = armGroups(ctx, "ACTARM", false);
      var params = levelsOf("ADVS", "PARAMCD");
      var b = bds(ctx, "ADVS", null);
      var rows = [];
      params.forEach(function (p) {
        var idx = b.rows.filter(function (i) { return b.df.PARAMCD[i] === p; });
        if (!idx.length) return;
        rows.push({ label: b.df.PARAM[idx[0]] || p, kind: "head", cells: groups.map(function () { return ""; }) });
        ["LOW", "HIGH"].forEach(function (dir) {
          // tern's count_abnormal(): patients abnormal after baseline, among those not abnormal that way at baseline
          var abn = {}, base = {};
          idx.forEach(function (i) {
            var s = b.df.subj_[i];
            if (b.df.AVISITN[i] !== null && b.df.AVISITN[i] <= 0) { if (b.df.ANRIND[i] === dir || b.df.BNRIND[i] === dir) base[s] = true; }
            else if (b.df.ANRIND[i] === dir) abn[s] = true;
            if (b.df.BNRIND[i] === dir) base[s] = true;
          });
          rows.push({ label: dir.charAt(0) + dir.slice(1).toLowerCase(), indent: 1, cells: groups.map(function (g) {
            var den = {}; idx.forEach(function (i) { var s = b.df.subj_[i]; if (g.subj[s] && !base[s]) den[s] = true; });
            var k = Object.keys(den).filter(function (s) { return abn[s]; }).length;
            return k + "/" + Object.keys(den).length + (Object.keys(den).length ? " (" + (100 * k / Object.keys(den).length).toFixed(1) + "%)" : "");
          }) });
        });
      });
      title(el, "Vital Signs Abnormality", "Patients with a low or high value after baseline (ANRIND), among those without it at baseline; safety population, by ACTARM.");
      el.appendChild(armTable(groups.map(function (g) { return { label: g.label, n: g.n }; }), rows, "Computed in this page (tern's count_abnormal()). " + tlgNote("VST02")));
    },
    code: function () { return tlgCode("VST02"); }
  });
  T.register("concomitant-medication", {
    render: function (el, ctx) {
      if (!A().source().ADCM) { title(el, "Concomitant Medication", null); builtResult(el, "CMT01A", "This module needs ADCM, which these data do not carry in this page."); return; }
      var groups = armGroups(ctx, "ACTARM", true);
      var df = A().rowsOf("ADCM", ctx.mask, ["ATC2", "CMDECOD"]);
      var key = {};
      df.subj_.forEach(function (s, i) { var a = df.ATC2[i] || "(no class)", m = df.CMDECOD[i]; [["", ""], [a, ""], [a, m]].forEach(function (k) { var kk = k[0] + "\u0001" + k[1]; (key[kk] = key[kk] || { subj: {}, n: 0 }).subj[s] = true; key[kk].n++; }); });
      var cell = function (kk, what) { var x = key[kk] || { subj: {}, n: 0 }; return groups.map(function (g) { return what === "n" ? String(Object.keys(x.subj).length ? 0 : 0) : np(Object.keys(x.subj).filter(function (s) { return g.subj[s]; }).length, g.n); }); };
      var rows = [{ label: "Total number of patients with at least one treatment", cells: cell("\u0001", "p") }];
      var classes = {};
      df.ATC2.forEach(function (a, i) { (classes[a || "(no class)"] = classes[a || "(no class)"] || {})[df.CMDECOD[i]] = true; });
      var nOf = function (kk) { return Object.keys((key[kk] || { subj: {} }).subj).length; };
      Object.keys(classes).sort(function (a, b) { return nOf(b + "\u0001") - nOf(a + "\u0001"); }).forEach(function (a) {
        rows.push({ label: a, kind: "soc", cells: cell(a + "\u0001", "p") });
        Object.keys(classes[a]).sort(function (x, y) { return nOf(a + "\u0001" + y) - nOf(a + "\u0001" + x); }).forEach(function (m) { rows.push({ label: m, indent: 1, cells: cell(a + "\u0001" + m, "p") }); });
      });
      title(el, "Concomitant Medication", "Patients with at least one treatment, by ATC class (ATC2) and medication (CMDECOD); safety population, by ACTARM.");
      el.appendChild(armTable(groups.map(function (g) { return { label: g.label, n: g.n, all: g.all }; }), rows, "Computed in this page. " + tlgNote("CMT01A")));
    },
    code: function () { return tlgCode("CMT01A"); }
  });
  T.register("ecg-shift-table-by-arm", {
    render: function (el, ctx) {
      if (!A().source().ADEG) { missingDs(el, "ADEG"); return; }
      var st = ctx.st;
      var visits = visitsOf("ADEG", st.param);
      var post = visits.filter(function (v) { return !/BASELINE|SCREENING/i.test(v) || /POST-BASELINE/i.test(v); });
      st.visit = visits.indexOf(st.visit) >= 0 ? st.visit : visits.indexOf("POST-BASELINE MINIMUM") >= 0 ? "POST-BASELINE MINIMUM" : post[post.length - 1] || visits[visits.length - 1];
      var out = layout(el, [paramSelect(ctx, "ADEG", "HR"), select("Visit (AVISIT)", visits, st.visit, function (v) { st.visit = v; ctx.redraw(); })]);
      var groups = armGroups(ctx, "ACTARM", false);
      var b = bds(ctx, "ADEG", st.param);
      var lv = ["LOW", "NORMAL", "HIGH"];
      var rows = [];
      groups.forEach(function (g) {
        var idx = b.rows.filter(function (i) { return b.df.AVISIT[i] === st.visit && g.subj[b.df.subj_[i]]; });
        rows.push({ label: g.label + " (n = " + idx.length + ")", kind: "head", cells: lv.map(function () { return ""; }).concat([""]) });
        lv.forEach(function (bl) {
          var x = idx.filter(function (i) { return b.df.BNRIND[i] === bl; });
          rows.push({ label: "Baseline " + bl, indent: 1, cells: lv.map(function (al) { return np(x.filter(function (i) { return b.df.ANRIND[i] === al; }).length, x.length); }).concat([String(x.length)]) });
        });
      });
      title(out, "ECG Shift Table by Arm: " + st.param + " at " + st.visit, "Baseline reference range (BNRIND) against the reference range at the visit (ANRIND), by ACTARM.");
      out.appendChild(armTable(lv.map(function (l) { return { label: l }; }).concat([{ label: "Total" }]), rows, "Computed in this page. " + tlgNote("EGT02")));
    },
    code: function () { return tlgCode("EGT02"); }
  });
  T.register("line-plot", {
    render: function (el, ctx) {
      if (!A().source().ADLB) { missingDs(el, "ADLB"); return; }
      var st = ctx.st;
      st.y = st.y || "AVAL";
      st.arm = st.arm || "ACTARM";
      var out = layout(el, [paramSelect(ctx, "ADLB", "ALT"), select("y", ["AVAL", "CHG"].filter(function (v) { return A().source().ADLB.cols[v]; }), st.y, function (v) { st.y = v; ctx.redraw(); }),
        select("Group by", ["ACTARM", "ACTARMCD"].filter(function (v) { return A().source().ADSL.cols[v]; }), st.arm, function (v) { st.arm = v; ctx.redraw(); })]);
      var b = bds(ctx, "ADLB", st.param);
      var visits = visitsOf("ADLB", st.param);
      var groups = armGroups(ctx, st.arm, false);
      var unit = b.rows.length ? b.df.AVALU[b.rows[0]] : "";
      var series = groups.map(function (g) {
        var pts = {};
        visits.forEach(function (vis) {
          var v = nums(b.rows.filter(function (i) { return b.df.AVISIT[i] === vis && g.subj[b.df.subj_[i]]; }).map(function (i) { return b.df[st.y][i]; }));
          if (!v.length) return;
          var m = E().mean(v), se = v.length > 1 ? E().sd(v) / Math.sqrt(v.length) : 0;
          pts[vis] = { y: m, lo: m - 1.96 * se, hi: m + 1.96 * se, n: v.length };
        });
        return { label: g.label, pts: pts };
      });
      title(out, "Line Plot: " + st.param + " " + st.y + (unit ? " (" + unit + ")" : ""), "The mean by visit with its 95% confidence interval, by " + st.arm + ".");
      out.appendChild(lines(series, visits, { ylab: st.y + (unit ? " (" + unit + ")" : "") }));
      out.appendChild(C().legend(groups.map(function (g) { return { label: g.label + " (N = " + g.n + ")" }; })));
    },
    code: function (ctx) { return "library(tern)\ng_lineplot(subset(ADLB, PARAMCD == " + q(ctx.st.param || "ALT") + "), ADSL, variables = control_lineplot_vars(x = \"AVISIT\", y = " + q(ctx.st.y || "AVAL") + ", group_var = " + q(ctx.st.arm || "ACTARM") + "))"; }
  });

  /* ---- Efficacy Analysis: the TLG Catalog's output of the same analysis ------------------------------ */

  function builtModule(id, what) {
    return {
      render: function (el) { title(el, what, tlgNote(id)); builtResult(el, id, "The efficacy modules show the TLG Catalog's output of the same analysis."); },
      code: function () { return tlgCode(id); }
    };
  }
  [["kaplan-meier-plot", "KMG01", "Kaplan Meier Plot"], ["time-to-event-table", "TTET01", "Time To Event Table"], ["cox-reg", "COXT01", "Cox Reg"],
    ["survival-forest-plot", "FSTG02", "Survival Forest Plot"], ["response-forest-plot", "FSTG01", "Response Forest Plot"], ["response-table", "RSPT01", "Response Table"],
    ["logistic-regression", "LGRT02", "Logistic Regression"], ["ancova-table", "AOVT01", "ANCOVA Table"], ["mmrm", "MMRMT01", "MMRM"]].forEach(function (x) {
    T.register(x[0], builtModule(x[1], x[2]));
  });
})();

/*
 * Each module's code in Python too (pandas, matplotlib, statsmodels: what
 * Zeal runs on): "Show code" offers Python first, then R (as teal wrote it).
 * A TLG module: the Python of its template (the canvas's code deck).
 */
(function () {
  "use strict";
  var T = window.ZealApp;
  var M = T.modules;
  function A() { return T.api(); }
  var q = function (x) { return '"' + String(x).replace(/"/g, '\\"') + '"'; };
  var PLT = "import matplotlib.pyplot as plt\n";
  var PY = {
    "data-table": function (st) { return (st.ds || "ADSL"); },
    "variable-browser": function (st) { return (st.ds || "ADSL") + "[" + q(st.v || "AGE") + "].describe()"; },
    "file-viewer": function (st) { return (st.ds || "ADSL") + ".to_csv(" + q((st.ds || "ADSL").toLowerCase() + ".csv") + ", index=False)"; },
    "missing-data": function (st) { return (st.ds || "ADSL") + ".isna().mean().sort_values(ascending=False)"; },
    "distribution": function (st) {
      return PLT + (st.by ? "for level, rows in ADSL.groupby(" + q(st.by) + ", observed=True):\n    plt.hist(rows[" + q(st.v) + "].dropna(), bins=" + (st.bins || 30) + ", alpha=0.5, label=str(level))\nplt.legend()\n"
        : "plt.hist(ADSL[" + q(st.v) + "].dropna(), bins=" + (st.bins || 30) + ")\n") + "plt.xlabel(" + q(st.v) + ")\nplt.show()\nADSL[" + q(st.v) + "].describe()";
    },
    "outliers": function (st) {
      var v = q(st.v || "AVAL");
      return "x = ADLB[" + v + "]\nq1, q3 = x.quantile([0.25, 0.75])\noutliers = ADLB[(x < q1 - 1.5 * (q3 - q1)) | (x > q3 + 1.5 * (q3 - q1))]";
    },
    "association": function (st) { return PLT + "ADSL.boxplot(column=" + q(st.ref || "AGE") + ", by=" + q(st.v || "ARMCD") + ")\nplt.show()"; },
    "bivariate-plots": function (st) {
      return PLT + "lab = ADLB[(ADLB[\"PARAMCD\"] == " + q(st.param) + ") & (ADLB[\"AVISIT\"] == " + q(st.visit) + ")]\nanl = ADSL.merge(lab[[\"USUBJID\", \"AVAL\"]], on=\"USUBJID\")\n" +
        "for arm, rows in anl.groupby(\"ARM\", observed=True):\n    plt.scatter(rows[" + q(st.x || "AGE") + "], rows[\"AVAL\"], label=str(arm))\nplt.legend()\nplt.show()";
    },
    "regression": function (st) {
      if (st.x === "ADRS:AVALC") return "import statsmodels.formula.api as smf\nrs = ADRS[ADRS[\"PARAMCD\"] == " + q(st.param) + "][[\"USUBJID\", \"AVALC\"]]\nanl = ADSL.merge(rs, on=\"USUBJID\")\nfit = smf.ols(" + q((st.y || "BMRKR1") + " ~ AVALC") + ", data=anl).fit()\nprint(fit.summary())";
      return "import statsmodels.formula.api as smf\nfit = smf.ols(" + q((st.y || "BMRKR1") + " ~ " + (st.x || "AGE")) + ", data=ADSL).fit()\nprint(fit.summary())";
    },
    "response-plot": function (st) {
      return PLT + "rs = ADRS[ADRS[\"PARAMCD\"] == " + q(st.param) + "]\nanl = ADSL[[\"USUBJID\", " + q(st.x || "ARM") + "]].merge(rs[[\"USUBJID\", \"AVALC\"]], on=\"USUBJID\")\n" +
        "pd.crosstab(anl[" + q(st.x || "ARM") + "], anl[\"AVALC\"], normalize=\"index\").plot.barh(stacked=True)\nplt.show()";
    },
    "scatterplot-matrix": function (st) { return PLT + "pd.plotting.scatter_matrix(ADSL[[" + (st.vars || []).map(q).join(", ") + "]])\nplt.show()\nADSL[[" + (st.vars || []).map(q).join(", ") + "]].corr()"; },
    "scatterplot": function (st) {
      return PLT + (st.color ? "for level, rows in ADSL.groupby(" + q(st.color) + ", observed=True):\n    plt.scatter(rows[" + q(st.x) + "], rows[" + q(st.y) + "], s=12, alpha=0.8, label=str(level))\nplt.legend()\n"
        : "plt.scatter(ADSL[" + q(st.x) + "], ADSL[" + q(st.y) + "], s=12, alpha=0.8)\n") + "plt.xlabel(" + q(st.x) + ")\nplt.ylabel(" + q(st.y) + ")\nplt.show()";
    },
    "table-choices": function (st) { return "pd.crosstab(ADSL[" + q(st.x) + "], ADSL[" + q(st.y) + "], margins=True)"; },
    "principal-component-analysis": function (st) {
      return "import numpy as np\nlab = ADLB[(ADLB[\"AVISIT\"] == " + q(st.visit) + ") & ADLB[\"PARAMCD\"].isin([" + (st.params || []).map(q).join(", ") + "])]\n" +
        "wide = lab.pivot_table(index=\"USUBJID\", columns=\"PARAMCD\", values=\"AVAL\").dropna()\nz = (wide - wide.mean()) / " + (st.scale !== false ? "wide.std()" : "1") + "\n" +
        "u, s, vt = np.linalg.svd(z, full_matrices=False)\nshare = s ** 2 / (s ** 2).sum()  # the proportion of variance of each component\nloadings = pd.DataFrame(vt.T, index=wide.columns)";
    },
    "demographic-table-safety": function (st) { return A().deckCode("DMT01", "python"); },
    "line-plot": function (st) {
      return PLT + "lab = ADLB[ADLB[\"PARAMCD\"] == " + q(st.param || "ALT") + "].merge(ADSL[[\"USUBJID\", " + q(st.arm || "ACTARM") + "]], on=\"USUBJID\", suffixes=(\"_lab\", \"\"))\n" +
        "means = lab.groupby([" + q(st.arm || "ACTARM") + ", \"AVISIT\"], observed=True)[" + q(st.y || "AVAL") + "].agg([\"mean\", \"sem\"]).reset_index()\n" +
        "for arm, rows in means.groupby(" + q(st.arm || "ACTARM") + ", observed=True):\n    plt.errorbar(rows[\"AVISIT\"].astype(str), rows[\"mean\"], yerr=1.96 * rows[\"sem\"], label=str(arm), capsize=3)\nplt.legend()\nplt.show()";
    }
  };
  var TLG = { "ae-summary": "AET01", "ae-by-term": "AET02", "ae-table-by-grade": "AET04", "ae-rates-adjusted-for-patient-years-at-risk": "AET05",
    "adverse-events-by-smq-table": "AET09_SMQ", "labs-summary": "LBT01", "grade-laboratory-abnormality-table": "LBT07",
    "laboratory-test-results-with-highest-grade-post-baseline": "LBT14", "exposure-summary": "EXT01", "duration-of-exposure-table": "RMPT01",
    "vital-signs-abnormality": "VST02", "concomitant-medication": "CMT01A", "ecg-shift-table-by-arm": "EGT02", "kaplan-meier-plot": "KMG01",
    "time-to-event-table": "TTET01", "cox-reg": "COXT01", "survival-forest-plot": "FSTG02", "response-forest-plot": "FSTG01", "response-table": "RSPT01",
    "logistic-regression": "LGRT02", "ancova-table": "AOVT01", "mmrm": "MMRMT01" };
  Object.keys(PY).forEach(function (k) { if (M[k]) M[k].py = function (ctx) { return PY[k](ctx.st || {}); }; });
  Object.keys(TLG).forEach(function (k) { if (M[k]) M[k].py = function () { return "# the table, as the TLG Catalog's " + TLG[k] + " (Python: pandas + zeal.tlg)\n" + A().deckCode(TLG[k], "python"); }; });
})();
