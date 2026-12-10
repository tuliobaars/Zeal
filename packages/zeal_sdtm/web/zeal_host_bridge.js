/* SPDX-License-Identifier: MIT
 * Zeal SDTM host bridge: connects zeal_board.js to either the local Python
 * HTTP server (python3 -m zeal_sdtm serve) or an embedded 100% offline snapshot
 * exported via python3 -m zeal_sdtm export-web.
 *
 * Study views of the header (the same in both modes; offline they come from
 * the snapshot, online from the server):
 *   SDTM Preview  mapped SDTM domains: DM and AE first, EX, LB and the others on
 *                 a click; --SEQ and --DY columns are marked
 *   Conformance   the SDTM conformance report of DM, AE, EX and LB
 *   Tables        the TLG tables of the raw EDC -> SDTM -> ADaM -> TLG pipeline
 */
(function (root) {
  "use strict";
  var doc = root.document;
  var ICONS = {};
  var SNAPSHOT = root.__ZEAL_OFFLINE_SNAPSHOT__ || null;
  var CORE = ["DM", "AE", "EX", "LB"];

  function apiUrl(p) {
    var base = root.__ZEAL_SDTM_BASE__ || "";
    if (!base || !p || p.charAt(0) !== "/") return p;
    return base + p;
  }

  function icon(name, size) {
    var s = size || 16;
    var markup = ICONS[name] || ICONS.adam || "";
    return (
      '<svg class="zl-i" viewBox="0 0 16 16" width="' + s + '" height="' + s +
      '" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      markup + "</svg>"
    );
  }

  function el(tag, attrs, kids) {
    var e = doc.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) return;
      if (k === "class") e.className = v;
      else if (k === "text") e.textContent = v;
      else if (k === "html") e.innerHTML = v;
      else if (k.slice(0, 2) === "on") e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? "" : v);
    });
    (kids || []).forEach(function (c) { if (c !== null && c !== undefined && c !== false) e.appendChild(typeof c === "string" ? doc.createTextNode(c) : c); });
    return e;
  }

  function applyTheme(theme) {
    var html = doc.documentElement;
    if (theme === "dark") html.setAttribute("data-zl-theme", "dark");
    else html.removeAttribute("data-zl-theme");
    try { localStorage.setItem("zeal:theme", theme); } catch (e) { /* ignore */ }
    var btn = doc.getElementById("zl-theme-toggle");
    if (btn) btn.innerHTML = icon(theme === "dark" ? "sun" : "moon", 16);
  }

  function wireHeader(cfg) {
    var btn = doc.getElementById("zl-theme-toggle");
    var saved = "light";
    try { saved = localStorage.getItem("zeal:theme") || "light"; } catch (e) { /* ignore */ }
    applyTheme(saved);
    if (btn) {
      btn.addEventListener("click", function () {
        var cur = doc.documentElement.getAttribute("data-zl-theme") === "dark" ? "dark" : "light";
        applyTheme(cur === "dark" ? "light" : "dark");
      });
    }
    var badge = doc.getElementById("zl-study-badge");
    if (badge && cfg && cfg.study) {
      badge.textContent = cfg.study.id + " \u00b7 " + cfg.study.mode;
    }
    var openers = { "zl-sdtm-preview-btn": openSdtmPreview, "zl-conformance-btn": openConformance, "zl-tlg-btn": openTables };
    Object.keys(openers).forEach(function (id) {
      var b = doc.getElementById(id);
      if (b) b.addEventListener("click", function () { openers[id](); });
    });
    root.addEventListener("storage", function (ev) {
      if (ev && ev.key === "zeal:theme" && ev.newValue) applyTheme(ev.newValue);
    });
    root.addEventListener("message", function (ev) {
      if (ev && ev.origin === root.location.origin && ev.data && ev.data.type === "zeal:theme") {
        applyTheme(ev.data.theme);
      }
    });
    if (root.__ZEAL_SDTM_BASE__ && !SNAPSHOT) {
      // Embedded inside main Zeal host: hide duplicate brand mark & theme toggle (Zeal's header provides both).
      var dupBrand = doc.querySelector(".zl-header > .zl-brand");
      if (dupBrand) dupBrand.style.display = "none";
      var dupTheme = doc.getElementById("zl-theme-toggle");
      if (dupTheme) dupTheme.style.display = "none";
      var right = doc.querySelector(".zl-header-right");
      if (right && !doc.getElementById("zl-send-to-zeal-btn")) {
        var sendBtn = el("button", {
          type: "button",
          id: "zl-send-to-zeal-btn",
          class: "zl-btn zl-btn-primary",
          title: "Send mapped SDTM domains into Zeal's ADaM & TLG Canvas",
          text: "Send SDTM to Zeal \u2192"
        });
        sendBtn.addEventListener("click", function () {
          sendBtn.disabled = true;
          var prev = sendBtn.textContent;
          sendBtn.textContent = "Loading into Zeal\u2026";
          fetch("/api/sdtm/send-to-zeal", {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-Zeal": "1" },
            body: JSON.stringify({})
          }).then(function (r) {
            return r.json().then(function (j) {
              if (!r.ok) throw new Error(j.error || ("HTTP " + r.status));
              return j;
            });
          }).then(function (res) {
            if (res && res.url) (root.top || root).location.href = res.url;
          }).catch(function (err) {
            sendBtn.disabled = false;
            sendBtn.textContent = prev;
            root.alert("Could not send SDTM to Zeal: " + (err && err.message || err));
          });
        });
        right.insertBefore(sendBtn, right.firstChild);
      }
    }
  }

  /* ---- dialogs ----------------------------------------------------------------------------- */
  function dialog(id, title, subtitle) {
    var existing = doc.getElementById(id);
    if (existing) existing.remove();
    var dlg = el("dialog", { id: id, class: "zl-dialog zl-view" });
    var closeBtn = el("button", { type: "button", class: "zl-iconbtn", "aria-label": "Close", html: icon("close", 16) });
    closeBtn.addEventListener("click", function () { dlg.close(); });
    var head = el("div", { class: "zl-dialog-head" }, [el("b", { text: title }), el("span", { class: "zl-view-sub", text: subtitle || "" }), closeBtn]);
    var body = el("div", { class: "zl-data-body" });
    dlg.appendChild(head);
    dlg.appendChild(body);
    dlg.addEventListener("close", function () { dlg.remove(); });
    doc.body.appendChild(dlg);
    if (dlg.showModal) dlg.showModal(); else dlg.setAttribute("open", "");
    return { dlg: dlg, body: body, sub: head.querySelector(".zl-view-sub") };
  }

  function dataTable(columns, rows, opts) {
    opts = opts || {};
    var table = el("table", { class: "zb-table" + (opts.cls ? " " + opts.cls : "") });
    var trH = el("tr");
    columns.forEach(function (c) {
      var th = el("th", { title: c.l || "", text: c.n });
      if (opts.mark && opts.mark(c.n)) th.className = "zl-derived";
      trH.appendChild(th);
    });
    table.appendChild(el("thead", {}, [trH]));
    var tbody = el("tbody");
    rows.forEach(function (row, i) {
      var tr = el("tr");
      if (opts.rowClass) tr.className = opts.rowClass(row, i) || "";
      row.forEach(function (val) {
        var td = el("td");
        if (val === null || val === undefined) {
          td.className = "zb-na";
          td.textContent = "\u00b7";
        } else {
          td.textContent = String(val);
        }
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    return el("div", { class: "zb-table-wrap" }, [table]);
  }

  function renderPreviewTable(container, title, pv) {
    var sec = el("section", { class: "zl-sdtm-sec" });
    sec.appendChild(el("h3", { text: title + " (" + pv.total + " rows \u00d7 " + pv.columns.length + " cols)" }));
    // --SEQ and --DY come from the Sequence numbers / Study days steps
    sec.appendChild(dataTable(pv.columns, pv.rows, { mark: function (n) { return /^[A-Z]{2}(SEQ|DY|STDY|ENDY)$/.test(n); } }));
    container.appendChild(sec);
  }

  var CONFIG = null;

  function getJSON(path) {
    return fetch(apiUrl(path)).then(function (r) {
      if (!r.ok) return r.json().then(function (j) { throw new Error(j.error || ("HTTP " + r.status)); }, function () { throw new Error("HTTP " + r.status); });
      return r.json();
    });
  }

  /* a study view: from the offline snapshot, or from the server */
  function view(name) {
    if (SNAPSHOT) {
      var v = SNAPSHOT.views && SNAPSHOT.views[name];
      return v ? Promise.resolve(v) : Promise.reject(new Error("this offline bundle has no " + name + " view"));
    }
    return getJSON("/api/" + name);
  }

  function previewDomains(list) {
    if (SNAPSHOT && SNAPSHOT.sdtm_preview) {
      var out = {};
      list.forEach(function (d) { if (SNAPSHOT.sdtm_preview[d]) out[d] = SNAPSHOT.sdtm_preview[d]; });
      return Promise.resolve(out);
    }
    return getJSON("/api/sdtm/preview?domains=" + encodeURIComponent(list.join(",")));
  }

  // The homepage preview loads only the default domains (config.homepage.domains, DM and AE);
  // EX and LB, then every other mapped domain, are one click away.
  function openSdtmPreview(extra) {
    var home = (CONFIG && CONFIG.homepage && CONFIG.homepage.domains) || ["DM", "AE"];
    var avail = (CONFIG && CONFIG.sdtm) || home.map(function (d) { return { id: d, label: d }; });
    var label = {};
    avail.forEach(function (a) { label[a.id] = a.label; });
    var d = dialog("zl-sdtm-dialog", "SDTM Preview", "Mapped from synthetic raw EDC fixtures: " + avail.length + " domains. Marked columns (--SEQ, --DY) come from the Sequence numbers and Study days steps.");
    var more = el("div", { class: "zl-sdtm-more", "aria-label": "More SDTM domains" });
    var tables = el("div", { class: "zl-sdtm-tables", text: "Loading SDTM " + home.join(" and ") + " preview\u2026" });
    d.body.appendChild(more);
    d.body.appendChild(tables);

    var shown = {};
    function show(list, replace) {
      var todo = list.filter(function (x) { return !shown[x]; });
      if (!todo.length) return Promise.resolve();
      return previewDomains(todo).then(function (data) {
        if (replace) tables.innerHTML = "";
        todo.forEach(function (x) {
          if (!data[x]) return;
          shown[x] = true;
          renderPreviewTable(tables, "SDTM " + x + " (" + (label[x] || x) + ")", data[x]);
          var chip = more.querySelector('[data-domain="' + x + '"]');
          if (chip) chip.remove();
        });
        if (!more.querySelector("[data-domain]")) more.remove();
      }).catch(function (err) {
        tables.textContent = "Could not load SDTM preview: " + err.message;
      });
    }
    // core domains first (EX, LB), then the others in mapping order
    var others = avail.filter(function (a) { return home.indexOf(a.id) < 0; });
    others.sort(function (a, b) {
      var ia = CORE.indexOf(a.id), ib = CORE.indexOf(b.id);
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
    });
    if (others.length) {
      more.appendChild(el("span", { text: "More domains:" }));
      others.forEach(function (a) {
        more.appendChild(el("button", {
          type: "button", class: "zl-btn zl-chip-btn" + (CORE.indexOf(a.id) >= 0 ? " zl-core" : ""), "data-domain": a.id,
          title: a.label + (a.rows !== undefined ? " (" + a.rows + " rows)" : ""), text: a.id,
          onclick: function () { show([a.id], false); }
        }));
      });
      var all = el("button", { type: "button", class: "zl-btn zl-chip-btn", "data-domain": "__all", text: "All" });
      all.addEventListener("click", function () { show(others.map(function (a) { return a.id; }), false); all.remove(); });
      more.appendChild(all);
    }
    return show(home, true).then(function () { return extra && extra.length ? show(extra, false) : null; });
  }

  /* ---- conformance ------------------------------------------------------------------------- */
  function openConformance() {
    var d = dialog("zl-conformance-dialog", "SDTM conformance", "Loading the conformance report\u2026");
    return view("conformance").then(function (rep) {
      if (!rep.available) { d.sub.textContent = "No report: " + (rep.error || "no data"); return; }
      var s = rep.summary;
      d.sub.textContent = rep.source;
      var verdict = s.ok ? "PASS" : "FAIL";
      var banner = el("div", { class: "zl-verdict " + (s.ok ? "zl-pass" : "zl-fail"), "data-verdict": verdict }, [
        el("b", { text: verdict }),
        el("span", { text: s.errors + " error(s), " + s.warnings + " warning(s)" + (s.complete ? "" : " \u00b7 INCOMPLETE") }),
        el("span", { class: "zl-muted", text: Object.keys(s.datasets).map(function (k) { return k + " " + s.datasets[k]; }).join(" \u00b7 ") + " rows \u00b7 " + s.rules_run + " rules run, " + s.rules_skipped + " skipped" })
      ]);
      d.body.appendChild(banner);

      var titles = {};
      rep.rules.forEach(function (r) { titles[r.id] = r; });
      var byRule = Object.keys(s.by_rule);
      var sec = el("section", { class: "zl-conf-rules" }, [el("h3", { text: "Findings by rule" })]);
      if (!byRule.length) sec.appendChild(el("p", { text: "No findings: every rule passed." }));
      else sec.appendChild(dataTable(
        [{ n: "Rule" }, { n: "Severity" }, { n: "Title" }, { n: "Findings" }, { n: "Domains" }],
        byRule.map(function (id) { var e = s.by_rule[id]; return [id, e.severity, (titles[id] || {}).title || id, e.count, e.domains.join(", ")]; }),
        { cls: "zl-conf-table", rowClass: function (row) { return row[1] === "ERROR" ? "zl-sev-error" : "zl-sev-warning"; } }
      ));
      d.body.appendChild(sec);

      var fsec = el("section", { class: "zl-conf-findings" }, [el("h3", { text: "Findings (" + rep.findings_total + ")" })]);
      var filter = el("div", { class: "zl-sdtm-more", "aria-label": "Filter findings" });
      var holder = el("div");
      function draw(sev) {
        holder.innerHTML = "";
        var list = rep.findings.filter(function (f) { return !sev || f.severity === sev; });
        if (!list.length) { holder.appendChild(el("p", { text: "None." })); return; }
        holder.appendChild(dataTable(
          [{ n: "Rule" }, { n: "Severity" }, { n: "Domain" }, { n: "Row" }, { n: "USUBJID" }, { n: "--SEQ" }, { n: "Variable" }, { n: "Value" }, { n: "Message" }],
          list.map(function (f) { return [f.rule, f.severity, f.domain, f.record, f.usubjid, f.seq, f.variable, f.value, f.message]; }),
          { cls: "zl-findings", rowClass: function (row) { return row[1] === "ERROR" ? "zl-sev-error" : "zl-sev-warning"; } }
        ));
      }
      [["All", null], ["Errors", "ERROR"], ["Warnings", "WARNING"]].forEach(function (p, i) {
        var b = el("button", { type: "button", class: "zl-btn zl-chip-btn" + (i === 0 ? " zb-on" : ""), "data-filter": p[1] || "all", text: p[0] });
        b.addEventListener("click", function () {
          Array.prototype.forEach.call(filter.querySelectorAll("button"), function (x) { x.classList.remove("zb-on"); });
          b.classList.add("zb-on");
          draw(p[1]);
        });
        filter.appendChild(b);
      });
      fsec.appendChild(filter);
      fsec.appendChild(holder);
      draw(null);
      d.body.appendChild(fsec);

      var skipped = Object.keys(rep.rules_skipped);
      var errs = Object.keys(rep.rule_errors);
      if (skipped.length || errs.length || rep.input_problems.length) {
        var notes = el("section", { class: "zl-conf-notes" }, [el("h3", { text: "Not checked" })]);
        rep.input_problems.forEach(function (p) { notes.appendChild(el("p", { text: "Input: " + p })); });
        errs.forEach(function (k) { notes.appendChild(el("p", { text: k + " failed: " + rep.rule_errors[k] })); });
        skipped.forEach(function (k) { notes.appendChild(el("p", { text: k + " skipped: " + rep.rules_skipped[k] })); });
        d.body.appendChild(notes);
      }
      return rep;
    }).catch(function (err) { d.sub.textContent = "Could not load the conformance report: " + err.message; });
  }

  /* ---- tables (TLG) ------------------------------------------------------------------------- */
  function tlgTable(t) {
    var table = el("table", { class: "zeal-tlg", "data-table": t.id });
    table.appendChild(el("caption", { text: t.title + (t.population ? " \u00b7 Population: " + t.population + " = Y" : "") }));
    // the label columns (and Statistic) are text, the arm columns numbers
    var numeric = function (i) { return i > 0 && !(i === 1 && t.header[1] === "Statistic"); };
    var trH = el("tr");
    t.header.forEach(function (h, i) { trH.appendChild(el("th", { class: numeric(i) ? "zt-num" : "zt-lbl", text: h })); });
    table.appendChild(el("thead", {}, [trH]));
    var tb = el("tbody");
    t.rows.forEach(function (r) {
      var tr = el("tr", { class: r.kind || null });
      r.cells.forEach(function (c, i) {
        var td = el("td", { class: numeric(i) ? "zt-num" : "zt-lbl", text: c });
        if (i === 0 && r.indent) td.classList.add("zt-indent");
        tr.appendChild(td);
      });
      tb.appendChild(tr);
    });
    table.appendChild(tb);
    return el("div", { class: "zl-tlg-wrap" }, [table]);
  }

  function openTables() {
    var d = dialog("zl-tlg-dialog", "Tables (TLG)", "Loading the tables\u2026");
    return view("tlg").then(function (v) {
      if (!v.available) { d.sub.textContent = "No tables: " + (v.error || "no data"); return; }
      var p = v.pipeline;
      var ds = p.datasets;
      d.sub.textContent = v.title + ": " + Object.keys(ds.sdtm).length + " SDTM datasets \u2192 " +
        Object.keys(ds.adam).map(function (k) { return k.toUpperCase(); }).join(" + ") + " \u2192 " + v.tables.length + " tables";
      var facts = el("div", { class: "zl-verdict " + (Object.keys(p.failed).length || !p.compiled_python_matches_runner ? "zl-fail" : "zl-pass") }, [
        el("b", { text: Object.keys(p.failed).length ? "FAILED" : "OK" }),
        el("span", { text: p.nodes + " blocks run" + (Object.keys(p.failed).length ? ", " + Object.keys(p.failed).length + " failed" : "") }),
        el("span", { class: "zl-muted", "data-compiled": String(p.compiled_python_matches_runner), text: "compiled Python script " + (p.compiled_python_matches_runner ? "matches the run" : "differs: " + p.problems.join("; ")) })
      ]);
      var open = el("button", { type: "button", class: "zl-btn", "data-open-template": v.template, text: "Open the pipeline on the board" });
      open.addEventListener("click", function () {
        d.dlg.close();
        if (root.ZealBoard && root.ZealBoard.useTemplate) root.ZealBoard.useTemplate(v.template);
      });
      d.body.appendChild(el("div", { class: "zl-tlg-top" }, [facts, open]));
      var tabs = el("div", { class: "zl-sdtm-more", role: "tablist", "aria-label": "Tables" });
      var holder = el("div", { class: "zl-tlg-holder" });
      v.tables.forEach(function (t, i) {
        var b = el("button", { type: "button", role: "tab", class: "zl-btn zl-chip-btn" + (i === 0 ? " zb-on" : ""), "data-tab": t.id, text: t.title.split(" ").slice(0, 2).join(" ") });
        b.title = t.title;
        b.addEventListener("click", function () {
          Array.prototype.forEach.call(tabs.querySelectorAll("button"), function (x) { x.classList.remove("zb-on"); });
          b.classList.add("zb-on");
          holder.innerHTML = "";
          holder.appendChild(tlgTable(t));
        });
        tabs.appendChild(b);
      });
      d.body.appendChild(tabs);
      d.body.appendChild(holder);
      if (v.tables.length) holder.appendChild(tlgTable(v.tables[0]));
      return v;
    }).catch(function (err) { d.sub.textContent = "Could not load the tables: " + err.message; });
  }

  function notServed(err) {
    var board = doc.getElementById("zl-board");
    if (!board) return;
    board.innerHTML =
      '<div class="zl-not-served"><h2>Start the local Zeal server</h2>' +
      "<p>This page needs the Python host for its pipelines and data (" + String(err && err.message || err) + ").</p>" +
      "<p>From the project folder run <code>python3 -m zeal_sdtm quickstart</code>, then browse to " +
      "<code>127.0.0.1:8765</code> (or open the exported offline canvas).</p></div>";
  }

  /* ---- offline runs: the snapshot stores code, schemas and previews once (see server.pack_run) ---- */
  function unpack(run) {
    var B = SNAPSHOT.blobs || {};
    var S = SNAPSHOT.schemas || {};
    var r = JSON.parse(JSON.stringify(run));
    ["code", "code_python", "code_r", "code_sas"].forEach(function (k) {
      if (r[k] && typeof r[k] === "object" && r[k].$blob !== undefined) r[k] = B[r[k].$blob];
    });
    if (r.schemas && r.schemas.$keys) {
      var o = {};
      r.schemas.$keys.forEach(function (k) { o[k] = S[k]; });
      r.schemas = o;
    }
    var pv = r.zeal && r.zeal.previews;
    if (pv) Object.keys(pv).forEach(function (id) { if (pv[id] && pv[id].$blob !== undefined) pv[id] = B[pv[id].$blob]; });
    return JSON.parse(JSON.stringify(r));
  }

  function offlinePost(path, payload) {
    if (path === "/api/run" && SNAPSHOT && SNAPSHOT.runs) {
      var tpl = payload && payload.graph && payload.graph.template;
      var hit = (tpl && SNAPSHOT.runs[tpl]) || SNAPSHOT.runs[Object.keys(SNAPSHOT.runs)[0]];
      if (hit) {
        var copy = unpack(hit);
        copy.rev = payload.rev || 1;
        return Promise.resolve(copy);
      }
    }
    return Promise.reject(new Error("Offline bundle supports precomputed template previews; run python3 -m zeal_sdtm serve for live edits."));
  }

  function post(path, payload) {
    if (SNAPSHOT) return offlinePost(path, payload);
    return fetch(apiUrl(path), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    }).then(function (r) {
      if (!r.ok) return r.json().then(function (j) { throw new Error(j.error || ("HTTP " + r.status)); });
      return r.json();
    });
  }

  var ready = (
    SNAPSHOT && SNAPSHOT.config
      ? Promise.resolve(SNAPSHOT.config)
      : getJSON("/api/config")
  ).then(function (cfg) {
    ICONS = (cfg && cfg.registry && cfg.registry.icons) || {};
    CONFIG = cfg;
    wireHeader(cfg);
    return cfg;
  });
  ready.catch(notServed);

  root.Zeal = {
    icon: icon,
    url: apiUrl,
    post: post,
    ready: ready,
    view: view,
    offline: !!SNAPSHOT,
    openSdtmPreview: openSdtmPreview,
    openConformance: openConformance,
    openTables: openTables
  };
})(window);
