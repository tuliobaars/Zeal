/* SPDX-License-Identifier: MIT
 * Zeal's tools over what the pages show (Gen 4's hover tools, viewer and
 * pins, for Zeal's graphs and tables):
 *
 *   graphs (SVG)   Expand: a viewer, full screen, zoom (wheel, + / -, 0 fits,
 *                  1 actual size), pan (drag); Download (SVG, PNG); Pin
 *   tables         Copy (for a spreadsheet: tab-separated, and HTML),
 *                  Download (CSV), Pin
 *   pins           kept for the session in a tray (P shows it); one opens in
 *                  the viewer, two side by side to compare them
 *
 * Wherever a graph or a table is: the app's pages, the canvas's result pane,
 * the TLG Catalog's module pages (the host and the offline page). */
(function () {
  "use strict";
  var doc = document;
  var SCOPE = ".za-body, .bk-panel, .zl-catalog";
  var GRAPHS = "svg.tn-chart, .zeal-plot svg, .zl-out svg";
  var TABLES = "table.za-arm-table, table.zeal-rtable, table.zeal-gt, table.zeal-listing, table.za-stats, table.za-cross, .tn-tlg-gt table";
  function $(s, c) { return (c || doc).querySelector(s); }
  function icon(n, s) { return window.Zeal && window.Zeal.icon ? window.Zeal.icon(n, s || 15) : ""; }
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function toast(t) {
    var el = doc.createElement("div");
    el.className = "za-toast";
    el.setAttribute("role", "status");
    el.textContent = t;
    doc.body.appendChild(el);
    setTimeout(function () { el.remove(); }, 2200);
  }
  function title() { return (doc.title || "zeal").replace(/\s*·\s*Zeal$/, ""); }
  function fileName(ext) { return (title().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "zeal") + "." + ext; }
  function download(href, name) { var a = doc.createElement("a"); a.href = href; a.download = name; doc.body.appendChild(a); a.click(); a.remove(); }
  function svgText(svg) {
    var c = svg.cloneNode(true);
    c.setAttribute("xmlns", "http://www.w3.org/2000/svg");
    // the colours of the page's styles, written in (the file has no stylesheet)
    var src = svg.querySelectorAll("*"), dst = c.querySelectorAll("*");
    for (var i = 0; i < src.length; i++) {
      var cs = getComputedStyle(src[i]);
      ["fill", "stroke", "stroke-width", "stroke-dasharray", "opacity", "font-size", "font-family", "font-weight"].forEach(function (p) {
        var v = cs.getPropertyValue(p);
        if (v) dst[i].style.setProperty(p, v);
      });
    }
    var r = svg.getBoundingClientRect();
    if (!c.getAttribute("width")) c.setAttribute("width", Math.round(r.width));
    if (!c.getAttribute("height")) c.setAttribute("height", Math.round(r.height));
    return new XMLSerializer().serializeToString(c);
  }
  function svgUrl(svg) { return "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svgText(svg)); }
  function png(svg, done) {
    var img = new Image();
    var r = svg.getBoundingClientRect();
    img.onload = function () {
      var k = 2, cv = doc.createElement("canvas");
      cv.width = Math.round(r.width * k); cv.height = Math.round(r.height * k);
      var g = cv.getContext("2d");
      g.fillStyle = "#FFFFFF";
      g.fillRect(0, 0, cv.width, cv.height);
      g.drawImage(img, 0, 0, cv.width, cv.height);
      done(cv.toDataURL("image/png"));
    };
    img.src = svgUrl(svg);
  }
  function matrix(t) {
    return Array.prototype.map.call(t.rows, function (row) {
      var cells = [];
      Array.prototype.forEach.call(row.cells, function (c) {
        cells.push((c.innerText || c.textContent || "").replace(/\s*\n\s*/g, " ").trim());
        for (var k = 1; k < (c.colSpan || 1); k++) cells.push("");
      });
      return cells;
    }).filter(function (r) { return r.some(Boolean); });
  }
  function tsv(m) { return m.map(function (r) { return r.join("\t"); }).join("\n"); }
  function csv(m) { return m.map(function (r) { return r.map(function (c) { return /[",\n]/.test(c) ? '"' + c.replace(/"/g, '""') + '"' : c; }).join(","); }).join("\r\n"); }
  function copy(text, html) {
    if (navigator.clipboard && window.ClipboardItem && window.isSecureContext && html) {
      return navigator.clipboard.write([new window.ClipboardItem({ "text/plain": new Blob([text], { type: "text/plain" }), "text/html": new Blob([html], { type: "text/html" }) })]);
    }
    if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
    return new Promise(function (ok, ko) {
      var ta = doc.createElement("textarea");
      ta.value = text; ta.style.position = "fixed"; ta.style.left = "-9999px";
      doc.body.appendChild(ta); ta.select();
      var done = false;
      try { done = doc.execCommand("copy"); } catch (e) { done = false; }
      ta.remove();
      if (done) ok(); else ko(new Error("copy"));
    });
  }

  /* ---- pins ---------------------------------------------------------------------------------- */
  var pins = [];
  var seq = 0;
  var tray = null;
  function pin(kind, el) {
    pins.unshift({ id: ++seq, kind: kind, html: kind === "graph" ? svgText(el) : el.outerHTML, title: title(), at: new Date().toTimeString().slice(0, 5) });
    pins = pins.slice(0, 16);
    paintTray(true);
    toast("Pinned (" + pins.length + "): P shows the pins");
  }
  function paintTray(show) {
    if (!tray) {
      tray = doc.createElement("aside");
      tray.className = "zt-tray";
      tray.setAttribute("aria-label", "Pins");
      doc.body.appendChild(tray);
    }
    if (show !== undefined) tray.hidden = !show || !pins.length;
    var picked = pins.filter(function (p) { return p.on; });
    tray.innerHTML = '<div class="zt-tray-head"><b>Pins</b><span>' + pins.length + " \u00b7 pick two to compare</span>" +
      (picked.length === 2 ? '<button type="button" class="zl-btn zl-btn-sm" data-zt="compare">Compare</button>' : "") +
      '<button type="button" class="zl-btn zl-btn-sm" data-zt="clear">Clear</button><button type="button" class="zl-iconbtn" data-zt="hide" aria-label="Hide the pins">' + icon("close") + "</button></div>" +
      '<div class="zt-pins">' + pins.map(function (p) {
        return '<figure class="zt-pin' + (p.on ? " zt-on" : "") + '" data-id="' + p.id + '"><div class="zt-pin-view">' + (p.kind === "graph" ? p.html : '<div class="zt-pin-table">' + p.html + "</div>") +
          '</div><figcaption><input type="checkbox" aria-label="Pick to compare"' + (p.on ? " checked" : "") + "><span>" + esc(p.title) + " \u00b7 " + p.at + "</span></figcaption></figure>";
      }).join("") + "</div>";
  }
  doc.addEventListener("click", function (e) {
    if (!tray || !tray.contains(e.target)) return;
    var b = e.target.closest("[data-zt]");
    if (b) {
      var a = b.getAttribute("data-zt");
      if (a === "clear") { pins = []; paintTray(false); }
      if (a === "hide") paintTray(false);
      if (a === "compare") view(pins.filter(function (p) { return p.on; }));
      return;
    }
    var f = e.target.closest(".zt-pin");
    if (!f) return;
    var p = pins.filter(function (x) { return x.id === +f.getAttribute("data-id"); })[0];
    if (e.target.matches("input")) { p.on = e.target.checked; if (pins.filter(function (x) { return x.on; }).length > 2) { p.on = false; e.target.checked = false; toast("Two pins at most"); } paintTray(); return; }
    view([p]);
  });

  /* ---- the viewer: one graph or table, or two side by side; zoom and pan ---------------------- */
  function view(items) {
    var d = doc.createElement("dialog");
    d.className = "zt-viewer";
    d.setAttribute("aria-label", "Viewer");
    var st = { k: 1, x: 0, y: 0 };
    d.innerHTML = '<div class="zt-viewer-bar"><b>' + esc(items.length > 1 ? "Compare: " + items.map(function (p) { return p.title; }).join(" \u2194 ") : items[0].title) + '</b><span class="zl-grow"></span>' +
      '<button type="button" class="zl-iconbtn" data-v="out" title="Zoom out (-)" aria-label="Zoom out">' + icon("minus") + '</button><span class="zt-zoom">100%</span>' +
      '<button type="button" class="zl-iconbtn" data-v="in" title="Zoom in (+)" aria-label="Zoom in">' + icon("plus") + "</button>" +
      '<button type="button" class="zl-btn zl-btn-sm" data-v="fit" title="Fit (0)">Fit</button><button type="button" class="zl-btn zl-btn-sm" data-v="one" title="Actual size (1)">1:1</button>' +
      '<button type="button" class="zl-iconbtn" data-v="close" title="Close (Esc)" aria-label="Close">' + icon("close") + "</button></div>" +
      '<div class="zt-viewer-stage"><div class="zt-viewer-world' + (items.length > 1 ? " zt-two" : "") + '">' + items.map(function (p) {
        return '<div class="zt-viewer-item">' + (p.kind === "graph" ? p.html : '<div class="zt-pin-table">' + p.html + "</div>") + "</div>";
      }).join("") + "</div></div>";
    var world = d.querySelector(".zt-viewer-world"), stage = d.querySelector(".zt-viewer-stage");
    var apply = function () { world.style.transform = "translate(" + st.x + "px," + st.y + "px) scale(" + st.k + ")"; d.querySelector(".zt-zoom").textContent = Math.round(st.k * 100) + "%"; };
    var fit = function () {
      var r = stage.getBoundingClientRect(), w = world.scrollWidth, hh = world.scrollHeight;
      st.k = Math.min(4, Math.max(.2, Math.min((r.width - 40) / w, (r.height - 40) / hh)));
      st.x = (r.width - w * st.k) / 2; st.y = (r.height - hh * st.k) / 2; apply();
    };
    var zoom = function (f) { var r = stage.getBoundingClientRect(), cx = r.width / 2, cy = r.height / 2, k = Math.min(8, Math.max(.1, st.k * f)); st.x = cx - (cx - st.x) * k / st.k; st.y = cy - (cy - st.y) * k / st.k; st.k = k; apply(); };
    d.addEventListener("click", function (e) {
      var b = e.target.closest("[data-v]");
      if (!b) return;
      var v = b.getAttribute("data-v");
      if (v === "close") d.close();
      if (v === "in") zoom(1.25);
      if (v === "out") zoom(0.8);
      if (v === "fit") fit();
      if (v === "one") { st.k = 1; st.x = 20; st.y = 20; apply(); }
    });
    d.addEventListener("keydown", function (e) {
      if (e.key === "+" || e.key === "=") zoom(1.25);
      if (e.key === "-") zoom(0.8);
      if (e.key === "0") fit();
      if (e.key === "1") { st.k = 1; st.x = 20; st.y = 20; apply(); }
    });
    stage.addEventListener("wheel", function (e) { e.preventDefault(); zoom(e.deltaY < 0 ? 1.1 : 1 / 1.1); }, { passive: false });
    stage.addEventListener("pointerdown", function (e) {
      var x0 = e.clientX - st.x, y0 = e.clientY - st.y;
      stage.setPointerCapture(e.pointerId);
      var move = function (ev) { st.x = ev.clientX - x0; st.y = ev.clientY - y0; apply(); };
      var up = function () { stage.removeEventListener("pointermove", move); stage.removeEventListener("pointerup", up); };
      stage.addEventListener("pointermove", move);
      stage.addEventListener("pointerup", up);
    });
    d.addEventListener("close", function () { d.remove(); });
    doc.body.appendChild(d);
    d.showModal();
    requestAnimationFrame(fit);
  }

  /* ---- the hover tools ------------------------------------------------------------------------ */
  var bar = null, target = null, hideT = 0;
  function tools(kind, el) {
    if (!bar) {
      bar = doc.createElement("div");
      bar.className = "zt-hover";
      bar.setAttribute("role", "toolbar");
      bar.setAttribute("aria-label", "Tools");
      bar.addEventListener("mouseenter", function () { clearTimeout(hideT); });
      bar.addEventListener("mouseleave", function () { hideT = setTimeout(function () { bar.hidden = true; }, 250); });
      bar.addEventListener("click", function (e) {
        var b = e.target.closest("[data-t]");
        if (!b || !target) return;
        var a = b.getAttribute("data-t"), t = target;
        if (a === "expand") view([{ kind: t.kind, html: t.kind === "graph" ? svgText(t.el) : t.el.outerHTML, title: title() }]);
        if (a === "pin") pin(t.kind, t.el);
        if (a === "svg") download(svgUrl(t.el), fileName("svg"));
        if (a === "png") png(t.el, function (u) { download(u, fileName("png")); });
        if (a === "copy") { var m = matrix(t.el); copy(tsv(m), t.el.outerHTML).then(function () { toast("Table copied: paste it in a spreadsheet"); }, function () { toast("Copy is not allowed here: use CSV"); }); }
        if (a === "csv") download("data:text/csv;charset=utf-8," + encodeURIComponent(csv(matrix(t.el))), fileName("csv"));
      });
      doc.body.appendChild(bar);
    }
    target = { kind: kind, el: el };
    var b = function (a, ic, label) { return '<button type="button" data-t="' + a + '" title="' + label + '" aria-label="' + label + '">' + icon(ic, 14) + "<span>" + label.split(" ")[0] + "</span></button>"; };
    bar.innerHTML = kind === "graph"
      ? b("expand", "eye", "Expand (zoom, pan)") + b("svg", "download", "SVG file") + b("png", "download", "PNG image") + b("pin", "plus", "Pin it")
      : b("copy", "copy", "Copy for a spreadsheet") + b("csv", "download", "CSV file") + b("expand", "eye", "Expand") + b("pin", "plus", "Pin it");
    var r = el.getBoundingClientRect();
    bar.hidden = false;
    bar.style.top = Math.max(60, r.top + 6) + "px";
    bar.style.left = Math.max(8, Math.min(window.innerWidth - bar.offsetWidth - 8, r.right - bar.offsetWidth - 6)) + "px";
  }
  doc.addEventListener("mouseover", function (e) {
    var t = e.target;
    if (!t.closest || !t.closest(SCOPE) || t.closest(".bk-stage, .zt-viewer, .zt-tray")) return;
    var g = t.closest(GRAPHS);
    var tb = !g && t.closest(TABLES);
    var el = g || tb;
    if (!el || (target && target.el === el && bar && !bar.hidden)) { if (el) clearTimeout(hideT); return; }
    var r = el.getBoundingClientRect();
    if (r.width < 120 || r.height < 60) return;
    clearTimeout(hideT);
    tools(g ? "graph" : "table", el);
  });
  doc.addEventListener("mouseout", function (e) {
    if (!bar || bar.hidden || !target) return;
    var to = e.relatedTarget;
    if (to && (target.el.contains(to) || bar.contains(to))) return;
    if (e.target.closest && e.target.closest(GRAPHS + ", " + TABLES) === target.el) hideT = setTimeout(function () { bar.hidden = true; }, 350);
  });
  doc.addEventListener("keydown", function (e) {
    if (e.key !== "p" && e.key !== "P") return;
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    var t = e.target;
    if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
    if (doc.querySelector("dialog[open]")) return;
    if (!pins.length) { toast("No pins yet: hover a graph or a table, then Pin it"); return; }
    paintTray(tray ? tray.hidden : true);
  });
  window.zealTools = { pin: pin, view: view, pins: function () { return pins; }, matrix: matrix };
})();
