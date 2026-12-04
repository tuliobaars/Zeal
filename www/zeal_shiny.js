/* SPDX-License-Identifier: MIT
 * Shiny, as Gen 4's canvas uses it, over Zeal's host: an input the canvas
 * sets goes to POST /shiny/input; the messages the host answers with
 * (zeal-status, zeal-graph, zeal-data, zeal-code) go to the
 * canvas's handlers. Inputs are sent in order, one at a time. */
(function () {
  "use strict";
  var handlers = {};
  var queue = Promise.resolve();
  var lastCode = "";
  var lastGraph = null;  // the canvas's last graph input: sent again when the data change
  function deliver(messages) {
    (messages || []).forEach(function (m) {
      if (m.type === "zeal-status" && m.message && (m.message.code_python || m.message.code)) lastCode = m.message.code_python || m.message.code;
      if (m.type === "zeal-code") { showCode(); return; }
      if (m.type === "zeal-output") { output(m.message); return; }
      var fn = handlers[m.type];
      if (fn) fn(m.message);
    });
  }
  // a block's value (the result pane, the selected block's preview): HTML made by the host,
  // with its tools: export in every format it takes, its code, everything (zip)
  var LABEL = { txt: "Text", html: "HTML", csv: "CSV", xlsx: "Excel", json: "JSON", rtf: "RTF (Word)", svg: "SVG", png: "PNG", pdf: "PDF", parquet: "Parquet" };
  function output(msg) {
    var el = document.getElementById((msg.ns || "") + msg.id);
    if (!el) return;
    el.innerHTML = msg.html || "";
    el.setAttribute("data-node", msg.node || "");
    el.setAttribute("data-kind", msg.kind || "");
    if (msg.id === "result" || msg.id === "preview") tools(el, msg);
  }
  function tools(el, msg) {
    var fmts = msg.formats || [];
    if (!fmts.length && msg.id !== "result") return;
    var bar = document.createElement("div");
    bar.className = "bk-result-tools";
    bar.setAttribute("role", "toolbar");
    bar.setAttribute("aria-label", "Export");
    var html = '<span class="bk-result-tools-label">Export</span>' + fmts.map(function (f) {
      return '<button type="button" class="bk-btn bk-btn-sm" data-export="' + f + '" title="' + (LABEL[f] || f) + '">' + f.toUpperCase() + "</button>";
    }).join("");
    if (msg.id === "result") {
      html += '<span class="bk-result-tools-sep"></span>' + ["py", "R", "sas"].map(function (f) {
        return '<button type="button" class="bk-btn bk-btn-sm" data-export="' + f + '" title="The canvas as a ' + (f === "py" ? "Python" : f === "R" ? "R" : "SAS") + ' script">.' + f + "</button>";
      }).join("") + '<button type="button" class="bk-btn bk-btn-sm bk-btn-primary" data-export="zip" title="Every output in its formats, the code and the canvas, in one zip">Export all</button>';
    }
    bar.innerHTML = html;
    bar.addEventListener("click", function (e) {
      var b = e.target.closest("[data-export]");
      if (!b || !lastGraph) return;
      var g = typeof lastGraph[1] === "string" ? JSON.parse(lastGraph[1]) : lastGraph[1];
      var fmt = b.getAttribute("data-export");
      var name = String(g.template || g.title || "canvas").toLowerCase().replace(/\W+/g, "_");
      var u = window.Zeal && window.Zeal.url ? window.Zeal.url("/api/export") : "/api/export";
      fetch(u, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ graph: g, node: msg.node || null, format: fmt, name: name }) })
        .then(function (r) { if (!r.ok) return r.json().then(function (j) { throw new Error(j.error || "the export failed"); }); return r.blob(); })
        .then(function (blob) {
          var a = document.createElement("a");
          a.href = URL.createObjectURL(blob);
          a.download = name + "." + fmt;
          document.body.appendChild(a); a.click();
          setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 0);
        })
        .catch(function (err) { if (window.console) console.error("zeal export:", err); });
    });
    el.insertBefore(bar, el.firstChild);
  }
  function send(name, value) {
    if (/-graph$/.test(name)) lastGraph = [name, value];
    queue = queue.then(function () {
      var u = window.Zeal && window.Zeal.url ? window.Zeal.url("/shiny/input") : "/shiny/input";
      return fetch(u, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: name, value: value }) })
        .then(function (r) { return r.json(); })
        .then(function (j) { deliver(j.messages); })
        .catch(function (e) { if (window.console) console.error("zeal host:", e); });
    });
  }
  // "Show Python": the code of the last run, in a dialog
  function showCode() {
    var old = document.getElementById("zl-code-dialog");
    if (old) old.remove();
    var d = document.createElement("dialog");
    d.id = "zl-code-dialog";
    d.className = "zl-dialog";
    d.innerHTML = '<div class="zl-dialog-head"><b>Python</b><span>the canvas as a script: run it with the SDTM as DM, SUPPDM, EX, \u2026</span>' +
      '<button type="button" class="zl-btn" data-act="copy">Copy</button><button type="button" class="zl-iconbtn" data-act="close" aria-label="Close">\u00d7</button></div><pre class="zl-code"></pre>';
    d.querySelector("pre").textContent = lastCode || "# run the canvas first";
    d.addEventListener("click", function (e) {
      var a = e.target.closest("[data-act]");
      if (!a) { if (e.target === d) d.close(); return; }
      if (a.getAttribute("data-act") === "close") d.close();
      if (a.getAttribute("data-act") === "copy" && navigator.clipboard) navigator.clipboard.writeText(lastCode);
    });
    d.addEventListener("close", function () { d.remove(); });
    document.body.appendChild(d);
    d.showModal();
  }
  // new data (the Data dialog): the datasets again, then the canvas runs again on them
  document.addEventListener("zeal:data", function () {
    var ns = (window.Zeal && window.Zeal.boot && window.Zeal.boot.ns) || "";
    send(ns + "ready", Date.now());
    if (lastGraph) send(lastGraph[0], lastGraph[1]);
  });
  // a template to open (/canvas?template=AET02: the TLG Catalog's links), once the canvas is ready
  var want = new URLSearchParams(location.search).get("template");
  if (want) {
    document.addEventListener("DOMContentLoaded", function () {
      var ns = (window.Zeal && window.Zeal.boot && window.Zeal.boot.ns) || "";
      var tries = 0;
      (function go() {
        var c = window.zealCanvas && window.zealCanvas.apps && window.zealCanvas.apps[ns];
        if (c && c.loadTemplate) { c.loadTemplate(want); return; }
        if (++tries < 100) setTimeout(go, 50);
      })();
    });
  }
  window.Shiny = {
    setInputValue: function (name, value) { send(name, value); },
    addCustomMessageHandler: function (type, fn) { handlers[type] = fn; },
    shinyapp: { isConnected: function () { return true; } }
  };
})();
