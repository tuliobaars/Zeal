/* SPDX-License-Identifier: MIT
 * Zeal's shell: the header (logo, views, study, light / dark), the icons
 * (zeal_icons.json), and the API client every page uses (window.Zeal). */
(function () {
  "use strict";
  var doc = document;
  var iconsP = fetch("/static/zeal/zeal_icons.json").then(function (r) { return r.json(); }).then(function (j) { return j.icons; });
  var configP = fetch(url0("/api/config")).then(function (r) { if (!r.ok) throw new Error("the host did not answer"); return r.json(); });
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
  function post(path, body) {
    return fetch(url(path), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || r.statusText); return j; }); });
  }
  /* new data for this page: its address carries them (shareable, per tab), its links too; the page runs again */
  function switchData(key, info) {
    dataKey = key || null;
    window.Zeal.dataKey = dataKey;
    var u = new URL(location.href);
    if (dataKey) u.searchParams.set("data", dataKey); else u.searchParams.delete("data");
    history.replaceState(null, "", u.pathname + u.search + u.hash);
    Array.prototype.forEach.call(doc.querySelectorAll(".zl-nav a[href], .zl-brand, .zl-catalog a[href]"), function (a) {
      var h = new URL(a.getAttribute("href"), location.href);
      if (dataKey) h.searchParams.set("data", dataKey); else h.searchParams.delete("data");
      a.setAttribute("href", h.pathname + h.search + h.hash);
    });
    if (info) { setStudy(info); doc.dispatchEvent(new CustomEvent("zeal:data", { detail: info })); }
  }
  function theme(t) {
    if (window.ZealNav) { window.ZealNav.theme(t); return; }
    var el = doc.documentElement;
    if (t === undefined) t = el.getAttribute("data-zl-theme") === "dark" ? "light" : "dark";
    el.setAttribute("data-zl-theme", t);
    el.setAttribute("data-bs-theme", t);
    try { localStorage.setItem("zeal:theme", t); } catch (e) { /* ignore */ }
    var b = doc.getElementById("zl-theme");
    if (b) b.innerHTML = icon(t === "dark" ? "sun" : "moon");
    doc.dispatchEvent(new CustomEvent("zeal:theme", { detail: t }));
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
        p.innerHTML = '<label class="zl-drop" data-slot="drop"><input type="file" multiple accept="' + state.formats.map(function (f) { return "." + f; }).join(",") + '" hidden><span>Drop files here, or <u>choose files</u></span></label>' +
          "<p>Files from your computer: " + esc(state.hint) + " They are kept on this machine while Zeal runs.</p>";
        var drop = p.querySelector(".zl-drop");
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

  window.Zeal = {
    dataDialog: dataDialog, dataKey: dataKey, url: url, switchData: switchData,
    icon: icon, paintIcons: paintIcons, post: post, theme: theme,
    ready: Promise.all([iconsP, configP]).then(function (x) { ICONS = x[0]; return x[1]; }),
    boot: JSON.parse((doc.getElementById("zl-boot") || { textContent: "{}" }).textContent || "{}")
  };

  window.Zeal.ready.then(function (cfg) {
    paintIcons();
    var page = window.Zeal.boot.page;
    Array.prototype.forEach.call(doc.querySelectorAll(".zl-nav a[data-nav]"), function (a) {
      if (a.getAttribute("data-nav") === page) a.setAttribute("aria-current", "page");
    });
    var st = doc.getElementById("zl-study");
    if (st && cfg.study) st.innerHTML = icon("source", 14) + "<span><b>" + esc(cfg.study.title || cfg.study.id) + "</b> \u00b7 " + cfg.study.subjects + " subjects</span>";
    if (cfg.lost) { var m0 = doc.createElement("p"); m0.className = "zl-note zl-warn"; m0.textContent = "The data of this address are no longer loaded (the host restarted?): the page shows the app's data."; doc.body.appendChild(m0); }
    var db0 = doc.getElementById("zl-data-btn");
    if (db0) db0.classList.toggle("zl-data-own", !!dataKey);
    var db = doc.getElementById("zl-data-btn");
    if (db) {
      db.innerHTML = icon("data", 15) + "<span>Data</span>";
      db.addEventListener("click", dataDialog);
    }
    var b = doc.getElementById("zl-theme");
    if (b && !window.ZealNav) {
      b.innerHTML = icon(doc.documentElement.getAttribute("data-zl-theme") === "dark" ? "sun" : "moon");
      b.addEventListener("click", function () { theme(); });
    }
  }).catch(function (e) {
    var m = doc.getElementById("zl-main");
    if (m) m.innerHTML = '<p class="zl-fatal">Zeal could not start: ' + String(e.message || e) + "</p>";
  });
})();
