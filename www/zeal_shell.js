/* SPDX-License-Identifier: MIT
 * Zeal's shell: the header (logo, the Modules menu, the views, Learn, the
 * Jump bar, the study and its data, the Report, light / dark), the icons
 * (zeal_icons.json), the views of a page (#/learn-ard, #/m/distribution,
 * ...: the offline page's and the host's /app) and the API client every
 * page uses (window.Zeal). On the host the icons and the configuration come
 * from it; offline (window.ZealOfflineBoot) from the page. */
(function () {
  "use strict";
  var doc = document;
  var OFFLINE = window.ZealOfflineBoot || null;
  var iconsP = OFFLINE ? Promise.resolve(OFFLINE.icons) : fetch("/static/zeal/zeal_icons.json").then(function (r) { return r.json(); }).then(function (j) { return j.icons; });
  var configP = OFFLINE ? Promise.resolve(OFFLINE.config || {}) : fetch(url0("/api/config")).then(function (r) {
    // a host that asks for a session: the pages' data wait for the login (the login page has none)
    if (r.status === 401) return { login: true };
    if (!r.ok) throw new Error("the host did not answer");
    return r.json();
  });
  var ICONS = {};
  function url0(path) {
    var k = new URLSearchParams(location.search).get("data");
    return k ? path + (path.indexOf("?") >= 0 ? "&" : "?") + "data=" + encodeURIComponent(k) : path;
  }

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
  /* the data of this page: ?data=<key> (chosen in the Data dialog), else the app's own */
  var dataKey = new URLSearchParams(location.search).get("data") || null;
  function url(path) {
    if (!dataKey) return path;
    return path + (path.indexOf("?") >= 0 ? "&" : "?") + "data=" + encodeURIComponent(dataKey);
  }
  // the offline page: what the tracker and the dashboard ask the host, answered in the page (zeal_local.js)
  function local(path) { return OFFLINE && window.ZealLocal && window.ZealLocal.handles(path); }
  function post(path, body) {
    if (local(path)) return window.ZealLocal.request("POST", path, body || {});
    return fetch(url(path), { method: "POST", headers: { "Content-Type": "application/json", "X-Zeal": "1" }, body: JSON.stringify(body) })
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) { var e = new Error(j.error || r.statusText); e.status = r.status; e.data = j; throw e; } return j; }); });
  }
  function get(path) {
    if (local(path)) return window.ZealLocal.request("GET", path, null);
    return fetch(url(path), { headers: { "X-Zeal": "1" } })
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) { var e = new Error(j.error || r.statusText); e.status = r.status; throw e; } return j; }); });
  }
  /* new data for this page: its address carries them (shareable, per tab), its links too; the page runs again */
  function switchData(key, info) {
    dataKey = key || null;
    window.Zeal.dataKey = dataKey;
    var u = new URL(location.href);
    if (dataKey) u.searchParams.set("data", dataKey); else u.searchParams.delete("data");
    history.replaceState(null, "", u.pathname + u.search + u.hash);
    Array.prototype.forEach.call(doc.querySelectorAll(".zl-nav a[href], .zl-brand, .zl-catalog a[href], .zl-mega a[href], .zl-drop a[href]"), function (a) {
      if (a.getAttribute("href").charAt(0) === "#") return;
      var h = new URL(a.getAttribute("href"), location.href);
      if (dataKey) h.searchParams.set("data", dataKey); else h.searchParams.delete("data");
      a.setAttribute("href", h.pathname + h.search + h.hash);
    });
    if (info) { setStudy(info); doc.dispatchEvent(new CustomEvent("zeal:data", { detail: info })); }
  }
  function osDark() { return !!(window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches); }
  // light, dark, or "auto" (the system's); without an argument: the other one
  function theme(t) {
    var el = doc.documentElement;
    if (t === undefined) t = el.getAttribute("data-zl-theme") === "dark" ? "light" : "dark";
    try { localStorage.setItem("zeal:theme", t); } catch (e) { /* ignore */ }
    if (t === "auto") t = osDark() ? "dark" : "light";
    el.setAttribute("data-zl-theme", t);
    el.setAttribute("data-bs-theme", t);
    doc.dispatchEvent(new CustomEvent("zeal:theme", { detail: t }));
    doc.querySelectorAll("iframe.zl-plugin-frame").forEach(function (f) {
      try {
        if (f.contentDocument && f.contentDocument.documentElement) {
          f.contentDocument.documentElement.setAttribute("data-zl-theme", t);
        }
        if (f.contentWindow) f.contentWindow.postMessage({ type: "zeal:theme", theme: t }, window.location.origin);
      } catch (e) { /* ignore */ }
    });
  }

  /* ---- the data: the synthetic study, or the study's own ADaM files -------------------------- */
  var ACCEPT = ".parquet,.pq,.feather,.arrow,.sas7bdat,.xpt,.csv,.tsv,.txt,.json,.xlsx,.xls";
  function esc(s) { return String(s === null || s === undefined ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function fmtN(n) { return Number(n).toLocaleString("en-US"); }
  function readB64(file) {
    return new Promise(function (ok, ko) {
      var r = new FileReader();
      r.onload = function () { var s = String(r.result); ok({ name: file.name, data: s.slice(s.indexOf(",") + 1) }); };
      r.onerror = function () { ko(r.error); };
      r.readAsDataURL(file);
    });
  }
  function reportHtml(rep) {
    if (!rep || !rep.length) return "";
    return '<table class="zl-data-report"><thead><tr><th>Dataset</th><th>File</th><th>Rows</th><th>Cols</th><th>Labels</th><th>Checks</th></tr></thead><tbody>' +
      rep.map(function (r) {
        var checks = r.error ? '<span class="zl-bad">' + esc(r.error) + "</span>" :
          (r.checks || []).map(function (c) { return '<span class="' + (c.ok ? "zl-good" : c.level === "error" ? "zl-bad" : "zl-warn") + '">' + (c.ok ? "\u2713 " : "\u2717 ") + esc(c.check) + (c.detail ? " (" + esc(c.detail) + ")" : "") + "</span>"; }).join(" ");
        return "<tr" + (r.ok ? "" : ' class="zl-row-bad"') + "><td><b>" + esc(r.name) + "</b></td><td>" + esc(r.file) + " <small>" + esc(r.format || "") + "</small></td><td>" +
          (r.rows !== undefined ? fmtN(r.rows) : "") + "</td><td>" + (r.cols !== undefined ? r.cols : "") + "</td><td>" + (r.labels !== undefined ? r.labels : "") + "</td><td>" + checks + "</td></tr>";
      }).join("") + "</tbody></table>";
  }
  var KINDS = { study: "Sample study", bundled: "Bundled", synthetic: "Synthetic", folder: "Folder", upload: "Upload" };
  function dataDialog() {
    var old = doc.getElementById("zl-data-dialog");
    if (old) old.remove();
    var d = doc.createElement("dialog");
    d.id = "zl-data-dialog";
    d.className = "zl-dialog zl-data-dialog";
    d.innerHTML =
      '<div class="zl-dialog-head"><b>Data</b><span>where this page\'s ADaM datasets come from</span>' +
      '<button type="button" class="zl-iconbtn" data-act="close" aria-label="Close">\u00d7</button></div>' +
      '<div class="zl-data-body"><section class="zl-data-now"><h3>Now</h3><div data-slot="now">\u2026</div></section>' +
      '<p class="zl-data-lead">The data are checked (the datasets and columns the app needs) and pre-processed before anything changes; then this page runs on them, in this browser tab only (its address carries them). Your canvas is kept.</p>' +
      '<div class="zl-tabs" role="tablist" data-slot="tabs"></div><div data-slot="pane"></div>' +
      '<div data-slot="report"></div>' +
      '<div class="zl-data-actions"><button type="button" class="zl-btn zl-btn-primary" data-act="load">Load the data</button>' +
      '<button type="button" class="zl-btn" data-act="default" hidden>Back to the app\'s data</button><span data-slot="msg" role="status"></span></div></div>';
    var slot = function (n) { return d.querySelector('[data-slot="' + n + '"]'); };
    var msg = function (t, bad) { slot("msg").textContent = t || ""; slot("msg").className = bad ? "zl-bad" : ""; };
    var state = null, kind = null, files = null;
    function showNow(info) {
      var src = info.source || {};
      slot("now").innerHTML = "<p><b>" + esc(src.label || "") + "</b></p>" +
        (src.report || []).filter(function (r) { return r.note; }).map(function (r) { return '<p class="zl-warn">' + esc(r.note) + "</p>"; }).join("") +
        '<div class="zl-data-chips">' + (info.datasets || []).map(function (x) { return '<span class="zl-chip" title="' + esc(x.label) + '"><b>' + esc(x.name) + "</b> " + fmtN(x.rows) + "\u00d7" + x.cols + "</span>"; }).join("") + "</div>";
      state = info.dialog;
      d.querySelector('[data-act="default"]').hidden = !(state && state.default);
    }
    function tabs() {
      slot("tabs").innerHTML = state.kinds.map(function (k) {
        return '<button type="button" role="tab" class="zl-tab" data-kind="' + k + '" aria-selected="' + (k === kind) + '">' + KINDS[k] + "</button>";
      }).join("");
      var p = slot("pane");
      if (kind === "study") {
        p.innerHTML = '<div class="zl-studies" role="radiogroup" aria-label="Study">' + state.studies.map(function (s) {
          return '<label class="zl-study-card"><input type="radio" name="zl-study" value="' + esc(s.id) + '"' + (s.id === state.study ? " checked" : "") + '>' +
            '<span class="zl-study-area">' + esc(s.area) + " \u00b7 " + esc(s.phase) + "</span><b>" + esc(s.title) + "</b>" +
            '<span class="zl-study-desc">' + esc(s.disease) + ". " + esc(s.drug) + ", " + s.arms + " treatment groups, " + s.patients + " patients.</span></label>";
        }).join("") + "</div>" +
        '<div class="zl-data-row"><label>Treatment groups <select data-in="arms"><option value="">As designed</option><option>1</option><option>2</option><option>3</option><option>4</option></select></label>' +
        '<label>Patients <input type="number" min="10" step="1" data-in="patients" placeholder="as designed"></label>' +
        '<label>Treatment effects <select data-in="effect">' + state.effects.map(function (e) { return '<option' + (e === "designed" ? " selected" : "") + ">" + e + "</option>"; }).join("") + "</select></label>" +
        '<label>Seed <input type="number" step="1" data-in="study_seed" placeholder="20250101"></label></div>' +
        "<p>Fictitious studies, one per disease area, made from the synthetic patients: their arms, population, countries, endpoints, adverse events and treatment effects. More than 400 patients: freshly drawn ones.</p>";
      } else if (kind === "bundled") {
        p.innerHTML = "<p>Zeal's committed study (ZEAL-001): its SDTM, ADSL and ADAE by Zeal's pipelines, the other datasets drawn for the same 400 subjects. Always the same data.</p>";
      } else if (kind === "synthetic") {
        p.innerHTML = '<div class="zl-data-row"><label>Subjects <input type="number" min="1" step="1" data-in="n" placeholder="400" value="' + esc((state.synthetic || {}).N || "") + '"></label>' +
          '<label>Seed <input type="number" step="1" data-in="seed" placeholder="a new draw"></label></div>' +
          "<p>A freshly drawn study: SDTM, then ADSL and ADAE by Zeal's pipelines, every other dataset for the same subjects. An empty seed: a new draw (with a seed of its own, so it can be drawn again).</p>";
      } else if (kind === "folder") {
        p.innerHTML = '<div class="zl-data-path"><input type="text" data-in="dir" placeholder="a folder on this machine, e.g. ~/study/adam" aria-label="A folder on this machine" value="' + esc(state.dir || "") + '"></div>' +
          "<p>The ADaM data files of a study: " + esc(state.hint) + " SDTM files there (dm.xpt, ae.xpt, \u2026) feed the ADaM pipelines. Other files are left out.</p>";
      } else if (kind === "upload") {
        p.innerHTML = '<label class="zl-dropzone" data-slot="drop"><input type="file" multiple accept="' + state.formats.map(function (f) { return "." + f; }).join(",") + '" hidden><span>Drop files here, or <u>choose files</u></span></label>' +
          "<p>Files from your computer: " + esc(state.hint) + " They are kept on this machine while Zeal runs.</p>";
        var drop = p.querySelector(".zl-dropzone");
        drop.querySelector("input").addEventListener("change", function (e) { pick(e.target.files); });
        drop.addEventListener("dragover", function (e) { e.preventDefault(); drop.classList.add("zl-over"); });
        drop.addEventListener("dragleave", function () { drop.classList.remove("zl-over"); });
        drop.addEventListener("drop", function (e) { e.preventDefault(); drop.classList.remove("zl-over"); pick(e.dataTransfer.files); });
      }
    }
    function pick(list) {
      var arr = Array.prototype.slice.call(list || []);
      if (!arr.length) return;
      msg("Reading\u2026");
      Promise.all(arr.map(readB64)).then(function (fs) {
        files = fs;
        return post("/api/data/files", { files: fs, dry: true });
      }).then(function (j) {
        slot("report").innerHTML = reportHtml(j.report);
        msg((j.report || []).some(function (r) { return r.ok; }) ? "Ready: Load the data." : "No usable dataset in these files.", !(j.report || []).some(function (r) { return r.ok; }));
      }).catch(function (e) { msg(String(e.message || e), true); });
    }
    function inputs() {
      var out = {};
      Array.prototype.forEach.call(slot("pane").querySelectorAll("[data-in]"), function (el) { out[el.getAttribute("data-in")] = el.value.trim(); });
      var r = slot("pane").querySelector('input[name="zl-study"]:checked');
      if (r) out.study = r.value;
      if (kind === "upload") out.files = files;
      return out;
    }
    fetch(url("/api/data")).then(function (r) { return r.json(); }).then(function (info) {
      showNow(info);
      kind = state.selected;
      if (!state.kinds.length) { slot("tabs").innerHTML = "<p>Changing the data is turned off on this host (option data_dialog).</p>"; d.querySelector('[data-act="load"]').hidden = true; return; }
      tabs();
    });
    d.addEventListener("click", function (e) {
      var t = e.target.closest(".zl-tab");
      if (t) { kind = t.getAttribute("data-kind"); files = null; slot("report").innerHTML = ""; msg(""); tabs(); return; }
      var a = e.target.closest("[data-act]");
      if (!a) { if (e.target === d) d.close(); return; }
      var act = a.getAttribute("data-act");
      if (act === "close") d.close();
      if (act === "load") {
        if (kind === "upload" && !files) { msg("Choose the files to upload.", true); return; }
        msg("Loading the data: reading, checking, pre-processing\u2026");
        a.disabled = true;
        post("/api/data/source", { kind: kind, input: inputs() }).then(function (info) {
          a.disabled = false;
          showNow(info);
          switchData(info.key, info);
          msg("Loaded: this page runs on " + (info.source || {}).label + (info.warnings && info.warnings.length ? " (see the notes above)" : "") + ".");
        }).catch(function (e2) { a.disabled = false; msg("The data could not be loaded; the page keeps its data. " + String(e2.message || e2), true); });
      }
      if (act === "default") {
        post("/api/data/reset", {}).then(function (info) {
          switchData(null, info);
          showNow(info); slot("report").innerHTML = ""; msg("Back to the app's data.");
        });
      }
    });
    d.addEventListener("close", function () { d.remove(); });
    doc.body.appendChild(d);
    d.showModal();
  }
  function setStudy(info) {
    var src = (info && info.source) || info || {};
    var el = doc.getElementById("zl-data-btn");
    if (el) el.classList.toggle("zl-data-own", !!dataKey);
    var st = doc.getElementById("zl-study");
    if (st && src.label) st.innerHTML = icon("source", 14) + "<span>" + esc(src.label) + "</span>";
  }

  /* ---- the views of a page (#/route): the offline page's, the host's /app -------------------- */
  var MODE = OFFLINE ? "offline" : "host";
  var HOST_PAGES = { board: "/", canvas: "/canvas", catalog: "/catalog", tracker: "/tracker", dashboard: "/dashboard", admin: "/admin",
    account: "/account", login: "/login", logout: "/logout" };
  // the address of a view (zeal/shell.py: link())
  function href(route) {
    if (MODE === "offline") return "#/" + route;
    var parts = String(route).split("?");
    var base = parts[0];
    var q = new URLSearchParams(parts[1] || "");
    if (dataKey) q.set("data", dataKey);
    var qs = q.toString() ? "?" + q.toString() : "";
    if (HOST_PAGES[base]) return HOST_PAGES[base] + qs;
    if (base === "tutorial") return "/canvas" + (dataKey ? "?data=" + encodeURIComponent(dataKey) : "") + "#tutorial";
    return "/app" + (dataKey ? "?data=" + encodeURIComponent(dataKey) : "") + "#/" + route;
  }
  function views() { return Array.prototype.slice.call(doc.querySelectorAll(".za-pane[data-route], .zl-view[data-route]")); }
  function hasView(base) { return views().some(function (v) { return v.getAttribute("data-route") === base; }); }
  function parse(route) {
    var parts = String(route || "").split("?");
    var path = parts[0].replace(/^\/+|\/+$/g, "");
    var query = {};
    new URLSearchParams(parts[1] || "").forEach(function (v, k) { query[k] = v; });
    var base = path;
    if (/^visualizations\//.test(path)) { query.viz = path.split("/")[1]; base = "visualizations"; }
    if (base === "tutorial") { base = "canvas"; query.view = "tutorial"; }
    return { path: path, base: base, query: query };
  }
  function navKey(base) {
    if (base === "learn-ard" || base === "why-ard") return "learn";
    if (/^m\//.test(base)) return "modules";
    return base;
  }
  function markNav(base, sub) {
    var key = navKey(base);
    Array.prototype.forEach.call(doc.querySelectorAll(".zl-nav a[data-nav], .zl-nav .zl-nav-btn"), function (a) {
      var k = a.getAttribute("data-nav") || (a.closest(".zl-menu-modules") ? "modules" : "");
      if (k === key || (sub && k === sub)) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
    });
  }
  var current = null;
  function show(route) {
    var r = parse(route);
    var vs = views();
    if (!vs.length) return false;
    var target = vs.filter(function (v) { return v.getAttribute("data-route") === r.base; })[0];
    if (!target) { r = parse(vs[0].getAttribute("data-route")); target = vs[0]; }
    vs.forEach(function (v) { v.hidden = v !== target; });
    current = r;
    markNav(r.base, r.base === "why-ard" || r.base === "learn-ard" ? null : null);
    var label = target.getAttribute("data-value") || r.base;
    doc.title = label + " \u00b7 Zeal";
    var detail = { pane: target, route: r.path, base: r.base, query: r.query };
    doc.dispatchEvent(new CustomEvent("zeal:shown", { detail: detail }));
    // the canvas and Gen 4's scripts listen to Bootstrap's event name too
    doc.dispatchEvent(new CustomEvent("shown.bs.tab", { detail: detail }));
    return true;
  }
  function go(route) {
    var r = parse(route);
    if (MODE === "host" && !hasView(r.base)) { location.href = href(route); return; }
    if (location.hash === "#/" + route) show(route); else location.hash = "#/" + route;
  }
  function startViews() {
    if (!views().length) return;
    var first = function () { return location.hash.indexOf("#/") === 0 ? location.hash.slice(2) : (window.Zeal.boot.route || views()[0].getAttribute("data-route")); };
    window.addEventListener("hashchange", function () { if (location.hash.indexOf("#/") === 0) show(location.hash.slice(2)); });
    show(first());
    // links to a view of this page: no reload
    doc.addEventListener("click", function (e) {
      var a = e.target.closest && e.target.closest("a[href]");
      if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
      var h = a.getAttribute("href");
      var m = /^(?:\/app(?:\?[^#]*)?)?#\/(.+)$/.exec(h);
      if (!m) return;
      if (MODE === "host" && h.indexOf("/app") === 0 && location.pathname !== "/app") return;
      var r = parse(m[1]);
      if (!hasView(r.base)) return;
      e.preventDefault();
      closeMenus();
      go(m[1]);
    });
  }

  /* ---- the menus: Modules (classes, then their items), Learn, Report -------------------------- */
  function closeMenus(except) {
    Array.prototype.forEach.call(doc.querySelectorAll(".zl-menu"), function (m) {
      if (m === except) return;
      var b = m.querySelector(":scope > .zl-nav-btn, :scope > .zl-iconbtn, :scope > .zl-team-btn");
      var p = m.querySelector(":scope > .zl-drop, :scope > .zl-mega");
      if (p) p.hidden = true;
      if (b) b.setAttribute("aria-expanded", "false");
    });
  }
  function mmPick(menu, id) {
    Array.prototype.forEach.call(menu.querySelectorAll(".zl-mm-class"), function (c) { c.setAttribute("aria-selected", c.getAttribute("data-mm") === id ? "true" : "false"); });
    Array.prototype.forEach.call(menu.querySelectorAll(".zl-mm-panel"), function (p) { p.hidden = p.getAttribute("data-mm") !== id; });
  }
  function wireMenus() {
    Array.prototype.forEach.call(doc.querySelectorAll(".zl-menu"), function (m) {
      var b = m.querySelector(":scope > .zl-nav-btn, :scope > .zl-iconbtn, :scope > .zl-team-btn");
      var p = m.querySelector(":scope > .zl-drop, :scope > .zl-mega");
      if (!b || !p) return;
      b.addEventListener("click", function (e) {
        e.stopPropagation();
        var open = p.hidden;
        closeMenus(m);
        p.hidden = !open;
        b.setAttribute("aria-expanded", open ? "true" : "false");
        if (open) {
          var first = p.querySelector('.zl-mm-class[aria-selected="true"], a, button');
          if (first && e.detail === 0) first.focus();
        }
      });
      m.addEventListener("keydown", function (e) {
        if (e.key === "Escape") { closeMenus(); b.focus(); }
        var cls = e.target.closest && e.target.closest(".zl-mm-class");
        if (cls && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
          e.preventDefault();
          var all = Array.prototype.slice.call(m.querySelectorAll(".zl-mm-class"));
          var k = (all.indexOf(cls) + (e.key === "ArrowDown" ? 1 : -1) + all.length) % all.length;
          all[k].focus();
          mmPick(m, all[k].getAttribute("data-mm"));
        }
        if (cls && e.key === "ArrowRight") { e.preventDefault(); var f = m.querySelector(".zl-mm-panel:not([hidden]) .zl-mm-link"); if (f) f.focus(); }
        var link = e.target.closest && e.target.closest(".zl-mm-link");
        if (link && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
          e.preventDefault();
          var ls = Array.prototype.slice.call(m.querySelectorAll(".zl-mm-panel:not([hidden]) .zl-mm-link"));
          var j = (ls.indexOf(link) + (e.key === "ArrowDown" ? 1 : -1) + ls.length) % ls.length;
          ls[j].focus();
        }
        if (link && e.key === "ArrowLeft") { e.preventDefault(); var c0 = m.querySelector('.zl-mm-class[aria-selected="true"]'); if (c0) c0.focus(); }
      });
      Array.prototype.forEach.call(m.querySelectorAll(".zl-mm-class"), function (c) {
        var pick = function () { mmPick(m, c.getAttribute("data-mm")); };
        c.addEventListener("mouseenter", pick);
        c.addEventListener("focus", pick);
        c.addEventListener("click", function (e) { e.stopPropagation(); pick(); });
      });
      p.addEventListener("click", function (e) {
        if (e.target.closest("a, [data-report]")) closeMenus();
      });
    });
    doc.addEventListener("click", function (e) { if (!(e.target.closest && e.target.closest(".zl-menu"))) closeMenus(); });
  }

  /* ---- Appearance: light / dark / the system's, text size, the canvas's grid, motion, tips ------- */
  var APPEARANCE = [
    { id: "mode", label: "Mode", options: [["light", "Light"], ["dark", "Dark"], ["auto", "System"]] },
    { id: "text", label: "Text size of the pages", attr: "data-zl-text", def: "m", options: [["s", "S"], ["m", "M"], ["l", "L"], ["xl", "XL"]] },
    { id: "font", label: "Font", attr: "data-zl-font", def: "lexend", options: [["lexend", "Lexend"], ["helvetica", "Helvetica Neue"], ["system", "System"]] },
    { id: "weights", label: "Headings", attr: "data-zl-weights", def: "auto", options: [["auto", "Auto"], ["bold", "Bold"], ["graded", "By weight"]],
      help: "By weight: titles light, sections regular, subsections medium, small capitals below (Auto: by weight with Helvetica Neue)" },
    { id: "canvas", label: "Canvas", attr: "data-tn-canvas", def: "dots", options: [["dots", "Dot grid"], ["plain", "Plain"]] },
    { id: "motion", label: "Motion", def: "on", options: [["on", "On"], ["off", "Off"]] },
    { id: "tips", label: "\u201cWhat is this?\u201d tips", attr: "data-tn-tips", def: "on", options: [["on", "Show"], ["off", "Hide"]] }
  ];
  function appearance() { try { return JSON.parse(localStorage.getItem("zeal:appearance") || "{}") || {}; } catch (e) { return {}; } }
  function setting(id) {
    var root = doc.documentElement;
    if (id === "mode") { var t = null; try { t = localStorage.getItem("zeal:theme"); } catch (e) { t = null; } return t || root.getAttribute("data-zl-theme") || "light"; }
    if (id === "motion") return root.classList.contains("tn-still") ? "off" : "on";
    var spec = APPEARANCE.filter(function (a) { return a.id === id; })[0];
    return root.getAttribute(spec.attr) || spec.def;
  }
  function setSetting(id, v) {
    var root = doc.documentElement;
    if (id === "mode") { theme(v); return; }
    var st = appearance();
    var spec = APPEARANCE.filter(function (a) { return a.id === id; })[0];
    if (id === "motion") root.classList.toggle("tn-still", v === "off");
    else if (v === spec.def) root.removeAttribute(spec.attr); else root.setAttribute(spec.attr, v);
    if (v === spec.def) delete st[id]; else st[id] = v;
    try { localStorage.setItem("zeal:appearance", JSON.stringify(st)); } catch (e) { /* ignore */ }
    window.dispatchEvent(new Event("resize"));
  }
  function openAppearance(btn) {
    var old = doc.getElementById("zl-appear");
    if (old) { old.remove(); if (btn) btn.setAttribute("aria-expanded", "false"); return; }
    var p = doc.createElement("div");
    p.id = "zl-appear";
    p.className = "zl-appear";
    p.setAttribute("role", "dialog");
    p.setAttribute("aria-label", "Appearance");
    p.innerHTML = '<div class="zl-appear-head"><b>Appearance</b><span>kept in this browser</span></div>' + APPEARANCE.map(function (a) {
      return '<div class="zl-appear-row"' + (a.help ? ' title="' + esc(a.help) + '"' : "") + '><span>' + esc(a.label) + '</span><div class="zl-seg" role="radiogroup" aria-label="' + esc(a.label) + '">' + a.options.map(function (o) {
        var face = a.id === "font" ? { lexend: "Lexend, sans-serif", helvetica: "'Helvetica Neue', Helvetica, Arial, sans-serif", system: "system-ui, sans-serif" }[o[0]] : "";
        return '<button type="button" role="radio" data-set="' + a.id + '" data-value="' + o[0] + '" aria-checked="false"' + (face ? ' style="font-family: ' + esc(face) + '"' : "") + ">" + esc(o[1]) + "</button>";
      }).join("") + "</div></div>";
    }).join("") + '<div class="zl-appear-foot"><button type="button" class="zl-btn zl-btn-sm" data-set="reset">Reset</button></div>';
    var paint = function () {
      Array.prototype.forEach.call(p.querySelectorAll("[data-value]"), function (b) {
        b.setAttribute("aria-checked", setting(b.getAttribute("data-set")) === b.getAttribute("data-value") ? "true" : "false");
      });
    };
    p.addEventListener("click", function (e) {
      var b = e.target.closest("[data-set]");
      if (!b) return;
      if (b.getAttribute("data-set") === "reset") { APPEARANCE.forEach(function (a) { if (a.id !== "mode") setSetting(a.id, a.def); }); paint(); return; }
      setSetting(b.getAttribute("data-set"), b.getAttribute("data-value"));
      paint();
    });
    p.addEventListener("keydown", function (e) { if (e.key === "Escape") { p.remove(); if (btn) { btn.setAttribute("aria-expanded", "false"); btn.focus(); } } });
    doc.body.appendChild(p);
    var r = btn ? btn.getBoundingClientRect() : { right: window.innerWidth - 16, bottom: 56 };
    p.style.top = (r.bottom + 8) + "px";
    p.style.left = Math.max(8, r.right - p.offsetWidth) + "px";
    if (btn) btn.setAttribute("aria-expanded", "true");
    paint();
    var first = p.querySelector('[aria-checked="true"]');
    if (first) first.focus();
    setTimeout(function () {
      doc.addEventListener("mousedown", function out(e) {
        if (!doc.getElementById("zl-appear")) { doc.removeEventListener("mousedown", out); return; }
        if (!p.contains(e.target) && !(btn && btn.contains(e.target))) { p.remove(); if (btn) btn.setAttribute("aria-expanded", "false"); doc.removeEventListener("mousedown", out); }
      });
    }, 0);
  }
  if (window.matchMedia) {
    var mq = window.matchMedia("(prefers-color-scheme: dark)");
    var follow = function () { var t = null; try { t = localStorage.getItem("zeal:theme"); } catch (e) { t = null; } if (t === "auto") theme("auto"); };
    if (mq.addEventListener) mq.addEventListener("change", follow);
  }

  /* ---- the Jump bar: every view, module, template and action (Ctrl/Cmd+K or /) ----------------- */
  function fuzzy(q, text) {
    q = q.toLowerCase(); text = text.toLowerCase();
    if (!q) return 1;
    var i = text.indexOf(q);
    if (i >= 0) return 100 - Math.min(i, 50) + (i === 0 ? 40 : 0);
    var words = q.split(/\s+/).filter(Boolean);
    if (words.every(function (w) { return text.indexOf(w) >= 0; })) return 30;
    // letters in order, close together (e.g. "aet2" for AET02)
    var k = 0, first = -1;
    for (var j = 0; j < text.length && k < q.length; j++) if (text[j] === q[k]) { if (first < 0) first = j; k++; if (j - first > q.length * 2) return 0; }
    return k === q.length ? 5 : 0;
  }
  function openJump(prefill) {
    var old = doc.getElementById("zl-jumpbox");
    if (old) { old.close(); old.remove(); }
    var idx = (window.Zeal.boot && window.Zeal.boot.index) || [];
    var d = doc.createElement("dialog");
    d.id = "zl-jumpbox";
    d.className = "zl-jumpbox";
    d.setAttribute("aria-label", "Jump to");
    d.innerHTML = '<div class="zl-jump-in">' + icon("search", 17) + '<input type="search" placeholder="Jump to a module, an output (AET02, Kaplan), a view or an action" aria-label="Jump to" autocomplete="off"></div>' +
      '<ul class="zl-jump-list" role="listbox"></ul><div class="zl-jump-foot"><span><kbd class="zl-kbd">\u2191\u2193</kbd> choose</span><span><kbd class="zl-kbd">Enter</kbd> open</span><span><kbd class="zl-kbd">Esc</kbd> close</span><span><kbd class="zl-kbd">?</kbd> every shortcut</span></div>';
    var input = d.querySelector("input");
    var list = d.querySelector("ul");
    var hits = [], on = 0;
    var actions = [
      { label: "Light or dark", sub: "the colour mode", group: "Actions", run: function () { theme(); } },
      { label: "Data", sub: "where the data come from", group: "Actions", run: function () { var b = doc.getElementById("zl-data-btn"); if (b) b.click(); } },
      { label: "Keyboard shortcuts", sub: "?", group: "Actions", run: function () { openKeys(); } },
      { label: "Appearance", sub: "light or dark, text size, canvas, motion, tips", group: "Actions", run: function () { openAppearance(doc.querySelector('[data-act="appearance"]')); } }
    ];
    function paint() {
      var q = input.value.trim();
      hits = idx.concat(actions).map(function (x) { return { x: x, s: fuzzy(q, x.label + " " + (x.sub || "") + " " + (x.group || "")) }; })
        .filter(function (r) { return r.s > 0; }).sort(function (a, b) { return b.s - a.s; }).slice(0, 60).map(function (r) { return r.x; });
      on = Math.min(on, Math.max(0, hits.length - 1));
      var html = "", last = null;
      hits.forEach(function (x, i) {
        if (!q && x.group !== last) { html += '<li class="zl-jump-group">' + esc(x.group) + "</li>"; last = x.group; }
        html += '<li class="zl-jump-item' + (i === on ? " zl-on" : "") + '" role="option" data-i="' + i + '"><a href="' + esc(x.href ? (MODE === "offline" || x.href.charAt(0) === "/" ? x.href : href(x.href)) : "#") + '"><b>' + esc(x.label) + "</b><small>" + esc((q ? x.group + " \u00b7 " : "") + (x.sub || "")) + "</small></a></li>";
      });
      list.innerHTML = html || '<li class="zl-jump-group">Nothing: try another word</li>';
    }
    function pick(i) {
      var x = hits[i];
      if (!x) return;
      d.close();
      if (x.run) { x.run(); return; }
      var m = /#\/(.+)$/.exec(x.href || "");
      if (m && hasView(parse(m[1]).base)) go(m[1]); else location.href = x.href;
    }
    input.addEventListener("input", function () { on = 0; paint(); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); on = (on + (e.key === "ArrowDown" ? 1 : -1) + hits.length) % Math.max(1, hits.length); paint(); var el = list.querySelector(".zl-on"); if (el) el.scrollIntoView({ block: "nearest" }); }
      if (e.key === "Enter") { e.preventDefault(); pick(on); }
    });
    list.addEventListener("click", function (e) { var li = e.target.closest("[data-i]"); if (li) { e.preventDefault(); pick(+li.getAttribute("data-i")); } });
    d.addEventListener("click", function (e) { if (e.target === d) d.close(); });
    d.addEventListener("close", function () { d.remove(); });
    doc.body.appendChild(d);
    d.showModal();
    input.value = prefill || "";
    paint();
    input.focus();
  }
  function openKeys() {
    var d = doc.createElement("dialog");
    d.className = "zl-dialog";
    d.style.width = "min(560px, 92vw)";
    var keys = [["Ctrl/Cmd K, /", "Jump to a module, an output, a view"], ["?", "These shortcuts"], ["\\", "The sidebar (data and filters) of a page"],
      ["Ctrl/Cmd Z", "Undo (canvas)"], ["Shift Ctrl/Cmd Z", "Redo (canvas)"], ["Delete", "Remove the selected block (canvas)"], ["Esc", "Close a menu or a dialog"]];
    d.innerHTML = '<div class="zl-dialog-head"><b>Keyboard shortcuts</b><span></span><button type="button" class="zl-iconbtn" aria-label="Close">\u00d7</button></div><dl class="zl-keys">' +
      keys.map(function (k) { return "<dt><kbd class=\"zl-kbd\">" + esc(k[0]) + "</kbd></dt><dd>" + esc(k[1]) + "</dd>"; }).join("") + "</dl>";
    d.querySelector("button").onclick = function () { d.close(); };
    d.addEventListener("close", function () { d.remove(); });
    doc.body.appendChild(d);
    d.showModal();
  }
  function typing(t) { return !!(t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))); }
  doc.addEventListener("keydown", function (e) {
    if ((e.ctrlKey || e.metaKey) && (e.key === "k" || e.key === "K")) { e.preventDefault(); openJump(); return; }
    if (typing(e.target) || e.ctrlKey || e.metaKey || e.altKey || doc.querySelector("dialog[open]")) return;
    if (e.key === "/") { e.preventDefault(); openJump(); }
    else if (e.key === "?") { e.preventDefault(); openKeys(); }
  });

  /* ---- the team: who is logged in, what their role lets them see (the header's Team menu) ------ */
  function initials(u) {
    var n = String(u.name || u.username || "?").trim().split(/\s+/);
    return ((n[0] || "?").charAt(0) + (n.length > 1 ? n[n.length - 1].charAt(0) : "")).toUpperCase();
  }
  function teamMenu(cfg, again) {
    var m = doc.querySelector('.zl-menu[data-menu="team"]');
    if (cfg && cfg.login && window.Zeal.boot.page !== "login") { location.href = "/login?next=" + encodeURIComponent(location.pathname + location.search + location.hash); return; }
    // who is online changes: the menu asks again each time it opens
    if (m && !again) m.querySelector(".zl-team-btn").addEventListener("click", function () { teamMenu(null, true); });
    get("/api/session").then(function (ses) {
      window.Zeal.session = ses;
      if (!again) doc.dispatchEvent(new CustomEvent("zeal:session", { detail: ses }));
      if (!m) return;
      var u = ses.user;
      var who = m.querySelector('[data-team="who"]');
      var btn = m.querySelector(".zl-team-btn");
      var show = function (k, on) { var a = m.querySelector('[data-team="' + k + '"]'); if (a) a.hidden = !on; };
      show("admin", !!(u ? u.role === "admin" : ses.setup));
      show("account", !!u);
      show("logout", !!u);
      show("login", !u && !ses.setup);
      var on = (ses.online || []).filter(function (o) { return !u || o.user !== u.username; });
      var onTxt = on.length ? '<small class="zl-team-online"><i></i>' + esc(on.length === 1 ? on[0].name + " is online" : on.length + " others online: " + on.map(function (o) { return o.name.split(/\s+/)[0]; }).join(", ")) + "</small>" : "";
      if (u) {
        who.innerHTML = '<span class="zl-avatar">' + esc(initials(u)) + "</span><span><b>" + esc(u.name) + "</b><small>" + esc(u.username) + " \u00b7 " + esc(u.role_label) + "</small>" + onTxt + "</span>";
        btn.innerHTML = '<span class="zl-avatar zl-avatar-sm">' + esc(initials(u)) + '</span><span class="zl-team-label">' + esc(String(u.name).split(/\s+/)[0]) + "</span>";
        btn.title = u.name + " (" + u.role_label + "): the tracker, the dashboard, your account";
      } else if (ses.setup) {
        who.innerHTML = "<span><b>No team yet</b><small>Administration: create the first account (then every user logs in)</small></span>";
      } else {
        who.innerHTML = "<span><b>Not logged in</b><small>The analysis pages are open; the tracker needs a login</small></span>";
      }
    }).catch(function () { if (m) m.hidden = true; });
  }

  /* ---- the report: cards added from any page (kept in this browser), the header's count ------- */
  var report = {
    list: function () { try { return JSON.parse(localStorage.getItem("zeal:report") || "[]") || []; } catch (e) { return []; } },
    save: function (cards) { try { localStorage.setItem("zeal:report", JSON.stringify(cards.slice(-40))); } catch (e) { /* ignore */ } report.paint(); },
    add: function (card) { var l = report.list(); l.push(card); report.save(l); return l.length; },
    paint: function () {
      var n = report.list().length;
      Array.prototype.forEach.call(doc.querySelectorAll(".zl-report-n"), function (b) { b.textContent = String(n); b.hidden = !n; });
    }
  };
  window.addEventListener("storage", function (e) { if (e.key === "zeal:report") report.paint(); });

  // the light / dark switch works at once: it does not wait for the host's configuration
  function wireTheme() {
    var b = doc.getElementById("zl-theme");
    if (!b || b.getAttribute("data-wired")) return;
    b.setAttribute("data-wired", "1");
    var paintTheme = function () { b.setAttribute("aria-checked", doc.documentElement.getAttribute("data-zl-theme") === "dark" ? "true" : "false"); };
    paintTheme();
    b.addEventListener("click", function () { theme(); paintTheme(); });
    doc.addEventListener("zeal:theme", paintTheme);
  }
  if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", wireTheme); else wireTheme();

  window.Zeal = {
    report: report, get: get, session: null,
    dataDialog: dataDialog, dataKey: dataKey, url: url, switchData: switchData,
    icon: icon, paintIcons: paintIcons, post: post, theme: theme,
    go: go, navigate: function (h) { go(String(h).replace(/^#\//, "")); }, href: href, show: show, mode: MODE, jump: openJump, appearance: openAppearance,
    ready: Promise.all([iconsP, configP]).then(function (x) { ICONS = x[0]; return x[1]; }),
    boot: OFFLINE || JSON.parse((doc.getElementById("zl-boot") || { textContent: "{}" }).textContent || "{}")
  };

  window.Zeal.ready.then(function (cfg) {
    paintIcons();
    var page = window.Zeal.boot.page;
    if (page) markNav(page);
    wireMenus();
    var jb = doc.querySelector('[data-act="jump"]');
    if (jb) jb.addEventListener("click", function () { openJump(); });
    var ab = doc.querySelector('[data-act="appearance"]');
    if (ab) ab.addEventListener("click", function (e) { e.stopPropagation(); openAppearance(ab); });
    var st = doc.getElementById("zl-study");
    if (st && cfg.study) st.innerHTML = icon("source", 14) + "<span><b>" + esc(cfg.study.title || cfg.study.id) + "</b> \u00b7 " + cfg.study.subjects + '<span class="zl-study-n"> subjects</span></span>';
    if (cfg.lost) { var m0 = doc.createElement("p"); m0.className = "zl-note zl-warn"; m0.textContent = "The data of this address are no longer loaded (the host restarted?): the page shows the app's data."; doc.body.appendChild(m0); }
    var db = doc.getElementById("zl-data-btn");
    if (db) {
      db.classList.toggle("zl-data-own", !!dataKey);
      db.innerHTML = icon("data", 15) + "<span>Data</span>";
      if (MODE === "host") db.addEventListener("click", dataDialog);
    }
    if (st && MODE === "host") st.addEventListener("click", dataDialog);
    startViews();
    report.paint();
    if (MODE === "host") teamMenu(cfg);
    // the report's menu where the page has no preview of it (the canvas, the board, the catalog): to /app
    doc.addEventListener("click", function (e) {
      var r = e.target.closest && e.target.closest("[data-report]");
      if (!r || doc.querySelector(".za-report")) return;
      if (r.getAttribute("data-report") === "reset") { report.save([]); return; }
      if (r.getAttribute("data-report") === "download") location.href = href("report");
    });
    if (MODE === "offline") {
      doc.addEventListener("click", function (e) {
        var b = e.target.closest && e.target.closest(".zl-header .bk-tutorial-btn");
        if (!b) return;
        if (b.getAttribute("data-bk-view") === "tutorial") { e.preventDefault(); e.stopPropagation(); go("tutorial"); }
        else if (current && current.base !== "canvas") { e.preventDefault(); e.stopPropagation(); go("canvas"); }
      }, true);
    }
    // the host's canvas page: #tutorial opens the Tutorial
    if (MODE === "host" && location.hash === "#tutorial") {
      var tries = 0;
      (function tut() { if (window.zealCanvas && window.zealCanvas.showTutorial && doc.querySelector('.bk-view[data-view="tutorial"] .bk-app')) window.zealCanvas.showTutorial(true); else if (++tries < 60) setTimeout(tut, 100); })();
    }
    doc.dispatchEvent(new CustomEvent("zeal:ready", { detail: cfg }));
  }).catch(function (e) {
    var m = doc.getElementById("zl-main");
    if (m) m.innerHTML = '<p class="zl-fatal">Zeal could not start: ' + String(e.message || e) + "</p>";
  });
})();
