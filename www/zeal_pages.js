/*
 * Zeal's pages drawn in the browser, the same on Zeal's host (/app) and in
 * the offline page (zeal/frame.py, zeal/pages.py make their HTML):
 *
 *   Visualizations   Kaplan-Meier curves, adverse events, severity, age,
 *                    disposition, enrolment, from the data coded as the
 *                    page carries them (zeal.offline.html_source()), with
 *                    the filters of the sidebar
 *   Learn ARD        the inspector (an ARD row by row: filters, search,
 *                    pages, CSV), a row read back in a sentence, the code
 *                    (tern, {cards} and Zeal's Python side by side),
 *                    practice questions; the cardinal catalog's search. The
 *                    ARD comes from the page's build, or the host (zeal.ard,
 *                    in Python), or the page's engine (zeal_engine.js)
 *   Why ARD          the story's scenes, as you scroll
 *   Charts           small SVG charts (axes, bars, points, lines, boxes),
 *                    also used by the page's own modules (zeal_app.js)
 *
 * No dependencies (the ARD engine, zeal_engine.js, for the curves and the
 * data; the highlighting, zeal_highlight.js, for the code).
 *
 * SPDX-License-Identifier: MIT
 */
(function (root) {
  "use strict";
  var doc = root.document;
  var E = function () { return root.ZealEngine; };
  var arr = function (x) { return Array.isArray(x) ? x : x === null || x === undefined ? [] : [x]; };
  var $ = function (sel, el) { return (el || doc).querySelector(sel); };
  var $$ = function (sel, el) { return Array.prototype.slice.call((el || doc).querySelectorAll(sel)); };

  function h(tag, attrs, children) {
    var el = doc.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) return;
      if (k === "class") el.className = v;
      else if (k === "text") el.textContent = v;
      else if (k === "html") el.innerHTML = v;
      else if (k.slice(0, 2) === "on") el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? "" : v);
    });
    arr(children).forEach(function (c) { if (c !== null && c !== undefined && c !== false) el.appendChild(typeof c === "string" || typeof c === "number" ? doc.createTextNode(String(c)) : c); });
    return el;
  }
  function svg(tag, attrs, children) {
    var el = doc.createElementNS("http://www.w3.org/2000/svg", tag);
    Object.keys(attrs || {}).forEach(function (k) { if (attrs[k] !== null && attrs[k] !== undefined) el.setAttribute(k, attrs[k]); });
    arr(children).forEach(function (c) { if (c !== null && c !== undefined) el.appendChild(typeof c === "string" || typeof c === "number" ? doc.createTextNode(String(c)) : c); });
    return el;
  }
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function pct(x, d) { return (x * 100).toFixed(d === undefined ? 1 : d) + "%"; }
  function fmtNum(x) { return typeof x === "number" && isFinite(x) ? String(+x.toPrecision(6)) : x === null || x === undefined ? "" : String(x); }
  var ICON = {
    copy: '<rect x="5" y="5" width="8.5" height="8.5" rx="1.5"/><path d="M3.5 10.5h-.5a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1h6.5a1 1 0 0 1 1 1v.5"/>',
    download: '<path d="M8 2.5v8M4.5 7 8 10.5 11.5 7M3 13.5h10"/>',
    search: '<circle cx="7" cy="7" r="4.5"/><path d="m10.5 10.5 3 3"/>',
    check: '<path d="m3 8.5 3 3 7-7"/>',
    cross: '<path d="m4 4 8 8M12 4l-8 8"/>'
  };
  function icon(name, size) {
    return '<svg viewBox="0 0 16 16" width="' + (size || 14) + '" height="' + (size || 14) + '" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (ICON[name] || "") + "</svg>";
  }
  function download(name, text, type) {
    var url = URL.createObjectURL(new Blob([text], { type: type || "text/plain" }));
    var a = h("a", { href: url, download: name });
    doc.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }
  function copy(text, done) {
    var ok = function () { if (done) done(); };
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(ok, function () {});
  }
  function load(key, dflt) { try { var v = root.localStorage.getItem("zeal:" + key); return v === null ? dflt : JSON.parse(v); } catch (e) { return dflt; } }
  function save(key, v) { try { root.localStorage.setItem("zeal:" + key, JSON.stringify(v)); } catch (e) { /* ignore */ } }

  /* ---- Charts ----------------------------------------------------------------------------- */

  var C = {
    // the arms' colours (zeal_app.css: Zeal's palette), with fallbacks for a page without it
    arm: function (i) { return "var(--tn-arm-" + (i % 6) + ", " + ["#39909B", "#84579B", "#9B3A43", "#65A987", "#1F6F79", "#B85E63"][i % 6] + ")"; },
    niceMax: function (x) {
      if (!(x > 0)) return 1;
      var p = Math.pow(10, Math.floor(Math.log10(x)));
      var m = x / p;
      return (m <= 1 ? 1 : m <= 2 ? 2 : m <= 2.5 ? 2.5 : m <= 5 ? 5 : 10) * p;
    },
    ticks: function (max, n) { var out = []; for (var i = 0; i <= n; i++) out.push(max * i / n); return out; },
    // "nice" ticks between lo and hi
    range: function (lo, hi, n) {
      if (!(hi > lo)) { lo = lo - 1; hi = hi + 1; }
      var step = C.niceMax((hi - lo) / (n || 5));
      var a = Math.floor(lo / step) * step, b = Math.ceil(hi / step) * step;
      var out = [];
      for (var t = a; t <= b + step / 2; t += step) out.push(+t.toFixed(10));
      return out;
    },
    quantile: function (v, p) {
      var s = v.slice().sort(function (a, b) { return a - b; });
      if (!s.length) return NaN;
      var hh = (s.length - 1) * p;
      var lo = Math.floor(hh);
      return s[lo] + (hh - lo) * ((s[Math.ceil(hh)] === undefined ? s[lo] : s[Math.ceil(hh)]) - s[lo]);
    },
    chart: function (W, H, label) { return svg("svg", { class: "tn-chart", viewBox: "0 0 " + W + " " + H, role: "img", "aria-label": label || "A chart" }); },
    legend: function (items) {
      return h("div", { class: "tn-legend" }, items.map(function (x, i) {
        return h("span", null, [h("i", { class: x.dot ? "tn-dot" : null, style: "background:" + (x.color || C.arm(i)) }), x.label]);
      }));
    },
    title: function (view, t, sub) {
      view.appendChild(h("h3", { class: "tn-chart-title", text: t }));
      if (sub) view.appendChild(h("p", { class: "tn-chart-sub", text: sub }));
    },
    empty: function (view, text) { view.appendChild(h("div", { class: "tn-empty", text: text || "No subjects with these filters." })); },
    // a plot area: x and y scales, grid, axes, labels
    frame: function (g, o) {
      // o: { W, H, L, R, T, B, x: [lo, hi] | levels, y: [lo, hi] | levels, xlab, ylab, xfmt, yfmt }
      var xs = Array.isArray(o.x) && typeof o.x[0] === "string" ? o.x : null;
      var ys = Array.isArray(o.y) && typeof o.y[0] === "string" ? o.y : null;
      var xt = xs ? null : C.range(o.x[0], o.x[1], o.xn || 6);
      var yt = ys ? null : C.range(o.y[0], o.y[1], o.yn || 5);
      var X = xs ? function (v) { var i = xs.indexOf(v); return o.L + (o.W - o.L - o.R) * (i + 0.5) / xs.length; }
        : function (v) { return o.L + (o.W - o.L - o.R) * (v - xt[0]) / (xt[xt.length - 1] - xt[0]); };
      var Y = ys ? function (v) { var i = ys.indexOf(v); return o.T + (o.H - o.T - o.B) * (i + 0.5) / ys.length; }
        : function (v) { return o.T + (o.H - o.T - o.B) * (1 - (v - yt[0]) / (yt[yt.length - 1] - yt[0])); };
      var xf = o.xfmt || fmtNum, yf = o.yfmt || fmtNum;
      (yt || []).forEach(function (t) {
        g.appendChild(svg("line", { class: "tn-grid", x1: o.L, x2: o.W - o.R, y1: Y(t), y2: Y(t) }));
        g.appendChild(svg("text", { x: o.L - 6, y: Y(t) + 4, "text-anchor": "end" }, [yf(t)]));
      });
      (ys || []).forEach(function (t) { g.appendChild(svg("text", { x: o.L - 6, y: Y(t) + 4, "text-anchor": "end" }, [String(t).length > 28 ? String(t).slice(0, 26) + "\u2026" : String(t)])); });
      (xt || []).forEach(function (t) {
        g.appendChild(svg("line", { class: "tn-grid", x1: X(t), x2: X(t), y1: o.T, y2: o.H - o.B }));
        g.appendChild(svg("text", { x: X(t), y: o.H - o.B + 15, "text-anchor": "middle" }, [xf(t)]));
      });
      (xs || []).forEach(function (t) { g.appendChild(svg("text", { x: X(t), y: o.H - o.B + 15, "text-anchor": "middle" }, [String(t).length > 16 ? String(t).slice(0, 14) + "\u2026" : String(t)])); });
      g.appendChild(svg("line", { class: "tn-ax", x1: o.L, x2: o.W - o.R, y1: o.H - o.B, y2: o.H - o.B }));
      g.appendChild(svg("line", { class: "tn-ax", x1: o.L, x2: o.L, y1: o.T, y2: o.H - o.B }));
      if (o.xlab) g.appendChild(svg("text", { x: (o.L + o.W - o.R) / 2, y: o.H - 4, "text-anchor": "middle", class: "tn-axlab" }, [o.xlab]));
      if (o.ylab) g.appendChild(svg("text", { x: 12, y: (o.T + o.H - o.B) / 2, "text-anchor": "middle", class: "tn-axlab", transform: "rotate(-90 12 " + (o.T + o.H - o.B) / 2 + ")" }, [o.ylab]));
      return { X: X, Y: Y, xt: xt, yt: yt };
    }
  };

  /* ---- Statistics (the exploratory modules of zeal_app.js; tested against scipy / statsmodels) --------------------- */

  function linfit(pts) {
    var n = pts.length;
    if (n < 2) return null;
    var mx = 0, my = 0;
    pts.forEach(function (p) { mx += p.x; my += p.y; });
    mx /= n; my /= n;
    var sxy = 0, sxx = 0;
    pts.forEach(function (p) { sxy += (p.x - mx) * (p.y - my); sxx += (p.x - mx) * (p.x - mx); });
    if (!sxx) return null;
    var b = sxy / sxx;
    return { a: my - b * mx, b: b };
  }
  // ordinary least squares: y ~ X (with an intercept), X's columns numbers
  function ols(y, X, names) {
    var n = y.length, p = X[0].length + 1;
    var M = X.map(function (r) { return [1].concat(r); });
    var XtX = [], Xty = [];
    for (var a = 0; a < p; a++) {
      XtX.push(new Array(p).fill(0));
      Xty.push(0);
      for (var i = 0; i < n; i++) { Xty[a] += M[i][a] * y[i]; for (var b = 0; b < p; b++) XtX[a][b] += M[i][a] * M[i][b]; }
    }
    var inv = invert(XtX);
    if (!inv) return null;
    var beta = inv.map(function (row) { return row.reduce(function (s, v, k) { return s + v * Xty[k]; }, 0); });
    var rss = 0, tss = 0, my = y.reduce(function (s, v) { return s + v; }, 0) / n;
    M.forEach(function (r, i) { var f = r.reduce(function (s, v, k) { return s + v * beta[k]; }, 0); rss += (y[i] - f) * (y[i] - f); tss += (y[i] - my) * (y[i] - my); });
    var df = n - p, s2 = rss / df;
    return { coef: beta.map(function (b, k) { var se = Math.sqrt(s2 * inv[k][k]); var t = b / se; return { term: k ? names[k - 1] : "(Intercept)", est: b, se: se, t: t, p: 2 * (1 - tcdf(Math.abs(t), df)) }; }), r2: 1 - rss / tss, df: df, n: n, sigma: Math.sqrt(s2) };
  }
  function invert(A0) {
    var n = A0.length, M = A0.map(function (r, i) { return r.concat(new Array(n).fill(0).map(function (_, j) { return i === j ? 1 : 0; })); });
    for (var c = 0; c < n; c++) {
      var piv = c;
      for (var r = c + 1; r < n; r++) if (Math.abs(M[r][c]) > Math.abs(M[piv][c])) piv = r;
      if (Math.abs(M[piv][c]) < 1e-12) return null;
      var t = M[c]; M[c] = M[piv]; M[piv] = t;
      var d = M[c][c];
      for (var k = 0; k < 2 * n; k++) M[c][k] /= d;
      for (r = 0; r < n; r++) if (r !== c) { var f = M[r][c]; for (k = 0; k < 2 * n; k++) M[r][k] -= f * M[c][k]; }
    }
    return M.map(function (r) { return r.slice(n); });
  }
  // Student's t distribution function (regularized incomplete beta)
  function tcdf(t, df) { var tail = 0.5 * ibeta(df / (df + t * t), df / 2, 0.5); return t >= 0 ? 1 - tail : tail; }
  function lgamma(z) {
    var g = [676.5203681218851, -1259.1392167224028, 771.32342877765313, -176.61502916214059, 12.507343278686905, -0.13857109526572012, 9.9843695780195716e-6, 1.5056327351493116e-7];
    if (z < 0.5) return Math.log(Math.PI / Math.sin(Math.PI * z)) - lgamma(1 - z);
    z -= 1;
    var x = 0.99999999999980993;
    for (var i = 0; i < 8; i++) x += g[i] / (z + i + 1);
    var t = z + 7.5;
    return 0.5 * Math.log(2 * Math.PI) + (z + 0.5) * Math.log(t) - t + Math.log(x);
  }
  function ibeta(x, a, b) {
    if (x <= 0) return 0;
    if (x >= 1) return 1;
    var bt = Math.exp(lgamma(a + b) - lgamma(a) - lgamma(b) + a * Math.log(x) + b * Math.log(1 - x));
    if (x < (a + 1) / (a + b + 2)) return bt * betacf(x, a, b) / a;
    return 1 - bt * betacf(1 - x, b, a) / b;
  }
  function betacf(x, a, b) {
    var qab = a + b, qap = a + 1, qam = a - 1, c = 1, d = 1 - qab * x / qap;
    if (Math.abs(d) < 1e-30) d = 1e-30;
    d = 1 / d;
    var hh = d;
    for (var m = 1; m <= 200; m++) {
      var m2 = 2 * m, aa = m * (b - m) * x / ((qam + m2) * (a + m2));
      d = 1 + aa * d; if (Math.abs(d) < 1e-30) d = 1e-30;
      c = 1 + aa / c; if (Math.abs(c) < 1e-30) c = 1e-30;
      d = 1 / d; hh *= d * c;
      aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2));
      d = 1 + aa * d; if (Math.abs(d) < 1e-30) d = 1e-30;
      c = 1 + aa / c; if (Math.abs(c) < 1e-30) c = 1e-30;
      d = 1 / d;
      var del = d * c;
      hh *= del;
      if (Math.abs(del - 1) < 3e-12) break;
    }
    return hh;
  }
  // eigen decomposition of a symmetric matrix (Jacobi)
  function eigen(M) {
    var n = M.length, a = M.map(function (r) { return r.slice(); }), v = a.map(function (r, i) { return r.map(function (_, j) { return i === j ? 1 : 0; }); });
    for (var sweep = 0; sweep < 100; sweep++) {
      var off = 0;
      for (var p = 0; p < n; p++) for (var q2 = p + 1; q2 < n; q2++) off += a[p][q2] * a[p][q2];
      if (off < 1e-20) break;
      for (p = 0; p < n; p++) for (q2 = p + 1; q2 < n; q2++) {
        if (Math.abs(a[p][q2]) < 1e-15) continue;
        var th = (a[q2][q2] - a[p][p]) / (2 * a[p][q2]);
        var t = (th >= 0 ? 1 : -1) / (Math.abs(th) + Math.sqrt(th * th + 1));
        var c = 1 / Math.sqrt(t * t + 1), s = t * c;
        for (var k = 0; k < n; k++) {
          var akp = a[k][p], akq = a[k][q2];
          a[k][p] = c * akp - s * akq; a[k][q2] = s * akp + c * akq;
        }
        for (k = 0; k < n; k++) {
          var apk = a[p][k], aqk = a[q2][k];
          a[p][k] = c * apk - s * aqk; a[q2][k] = s * apk + c * aqk;
        }
        for (k = 0; k < n; k++) {
          var vkp = v[k][p], vkq = v[k][q2];
          v[k][p] = c * vkp - s * vkq; v[k][q2] = s * vkp + c * vkq;
        }
      }
    }
    var order = a.map(function (r, i) { return i; }).sort(function (i, j) { return a[j][j] - a[i][i]; });
    return { values: order.map(function (i) { return a[i][i]; }), vectors: order.map(function (i) { return v.map(function (r) { return r[i]; }); }) };
  }

  var STATS = { linfit: linfit, ols: ols, invert: invert, tcdf: tcdf, ibeta: ibeta, lgamma: lgamma, eigen: eigen, quantile: function (v, p) { return C.quantile(v, p); } };

  /* ---- Visualizations ----------------------------------------------------------------------- */

  var VIZ = [
    { id: "km", label: "Time to event", sub: "Kaplan-Meier curves" },
    { id: "ae", label: "Adverse events", sub: "The most frequent terms" },
    { id: "soc", label: "Severity", sub: "By body system" },
    { id: "age", label: "Demographics", sub: "Age by arm" },
    { id: "dsp", label: "Disposition", sub: "Status and reasons" },
    { id: "enr", label: "Enrolment", sub: "By region and country" }
  ];

  function safety(d) {
    var adsl = { ids: [], arm: [] };
    for (var i = 0; i < d.adsl.n; i++) if (d.adsl.SAFFL[i] === "Y") { adsl.ids.push(d.adsl.USUBJID_[i]); adsl.arm.push(d.adsl.ACTARM[i]); }
    var armOf = {};
    adsl.ids.forEach(function (s, k) { armOf[s] = adsl.arm[k]; });
    var ae = [];
    for (var j = 0; j < d.adae.n; j++) {
      var s = d.adae.USUBJID_[j];
      if (d.adae.SAFFL[j] === "Y" && d.adae.ANL01FL[j] === "Y" && armOf[s] !== undefined) ae.push({ s: s, arm: armOf[s], soc: d.adae.AEBODSYS[j], pt: d.adae.AEDECOD[j], sev: d.adae.AESEV[j] });
    }
    var arms = E().levels(d.adsl, "ACTARM").filter(function (a) { return adsl.arm.indexOf(a) >= 0; });
    var nArm = {};
    arms.forEach(function (a) { nArm[a] = adsl.arm.filter(function (x) { return x === a; }).length; });
    return { arms: arms, nArm: nArm, ae: ae, n: adsl.ids.length };
  }

  function vizKm(view, ctx) {
    var src = ctx.src;
    if (!src.ADTTE) { C.empty(view, "No time-to-event data (ADTTE) in these data."); return; }
    var pc = src.ADTTE.cols.PARAMCD;
    var params = arr(pc.l).filter(function (l, i) { return pc.v.indexOf(i) >= 0; });
    if (!ctx.st.param || params.indexOf(ctx.st.param) < 0) ctx.st.param = params.indexOf("OS") >= 0 ? "OS" : params[0];
    var k = E().km(src, ctx.filters, ctx.st.param, "ARM");
    C.title(view, "Time to event: " + (k ? k.label : ctx.st.param), "Kaplan-Meier estimates by treatment arm (ARM), with censored times (ticks), the medians (dashed) and the numbers at risk.");
    view.appendChild(h("div", { class: "tn-viz-params" }, params.map(function (p) {
      return h("button", { type: "button", class: "tn-chip-btn", "aria-pressed": p === ctx.st.param ? "true" : "false", text: p, onclick: function () { ctx.st.param = p; ctx.redraw(); } });
    })));
    if (!k || !k.arms.length) { C.empty(view); return; }
    view.appendChild(h("div", { class: "tn-kpis" }, k.arms.map(function (a, i) {
      return h("div", { class: "tn-kpi", style: "border-left:3px solid " + C.arm(i) }, [
        h("b", { text: a.median === null ? "not reached" : a.median.toFixed(1) + (k.unit ? " " + k.unit.toLowerCase() : "") }),
        h("span", { text: a.arm + ": median \u00b7 " + a.events + " events / " + a.n })
      ]);
    })));
    var W = 1000, H = 360, L = 54, R = 20, T = 14, B = 42;
    var last = Math.max.apply(null, k.arms.map(function (a) { return a.times.length ? a.times[a.times.length - 1] : 0; }));
    var step = C.niceMax(last / 6);
    var tmax = Math.max(step, Math.ceil(last / step) * step);
    var x = function (t) { return L + (W - L - R) * t / tmax; };
    var y = function (s) { return T + (H - T - B) * (1 - s); };
    var g = C.chart(W, H, "Kaplan-Meier curves");
    C.ticks(1, 4).forEach(function (s) {
      g.appendChild(svg("line", { class: "tn-grid", x1: L, x2: W - R, y1: y(s), y2: y(s) }));
      g.appendChild(svg("text", { x: L - 8, y: y(s) + 4, "text-anchor": "end" }, [Math.round(s * 100) + "%"]));
    });
    var xt = C.ticks(tmax, Math.round(tmax / step));
    xt.forEach(function (t) {
      g.appendChild(svg("line", { class: "tn-ax", x1: x(t), x2: x(t), y1: H - B, y2: H - B + 4 }));
      g.appendChild(svg("text", { x: x(t), y: H - B + 17, "text-anchor": "middle" }, [String(+t.toFixed(1))]));
    });
    g.appendChild(svg("line", { class: "tn-ax", x1: L, x2: W - R, y1: H - B, y2: H - B }));
    g.appendChild(svg("text", { x: (L + W - R) / 2, y: H - 6, "text-anchor": "middle", class: "tn-axlab" }, ["Time" + (k.unit ? " (" + k.unit.toLowerCase() + ")" : "")]));
    g.appendChild(svg("line", { class: "tn-grid tn-grid-strong", x1: L, x2: W - R, y1: y(0.5), y2: y(0.5) }));
    k.arms.forEach(function (a, i) {
      var p = "M" + x(0) + "," + y(1);
      a.steps.slice(1).forEach(function (st) { p += " H" + x(st.t).toFixed(1) + " V" + y(st.s).toFixed(1); });
      var end = a.times.length ? a.times[a.times.length - 1] : 0;
      p += " H" + x(end).toFixed(1);
      g.appendChild(svg("path", { d: p, fill: "none", style: "stroke:" + C.arm(i) + ";stroke-width:2" }));
      a.censored.forEach(function (c) { g.appendChild(svg("line", { x1: x(c.t), x2: x(c.t), y1: y(c.s) - 4, y2: y(c.s) + 4, style: "stroke:" + C.arm(i) + ";stroke-width:1.2" })); });
      if (a.median !== null) g.appendChild(svg("line", { x1: x(a.median), x2: x(a.median), y1: y(0.5), y2: H - B, style: "stroke:" + C.arm(i) + ";stroke-dasharray:3 3;opacity:.7" }));
    });
    view.appendChild(C.legend(k.arms.map(function (a) { return { label: a.arm + " (n = " + a.n + ")" }; })));
    view.appendChild(g);
    var tb = h("table", { class: "tn-mini-table tn-zebra" });
    tb.appendChild(h("thead", null, [h("tr", null, [h("th", { text: "At risk" })].concat(xt.map(function (t) { return h("th", { class: "tn-num", text: String(+t.toFixed(1)) }); })))]));
    var tbd = h("tbody");
    k.arms.forEach(function (a, i) {
      tbd.appendChild(h("tr", null, [h("td", { html: '<span style="color:' + C.arm(i) + '">\u25cf</span> ' + esc(a.arm) })].concat(xt.map(function (t) {
        return h("td", { class: "tn-num", text: String(a.times.filter(function (v) { return v >= t; }).length) });
      }))));
    });
    tb.appendChild(tbd);
    view.appendChild(h("div", { class: "tn-scroll-x" }, [tb]));
  }
  function vizAe(view, ctx) {
    var sf = safety(ctx.d);
    C.title(view, "Adverse events: the most frequent terms", "The share of patients (safety population) with each preferred term, by arm: the 15 terms most patients had.");
    if (!sf.arms.length) { C.empty(view); return; }
    var by = {};
    sf.ae.forEach(function (r) {
      var x = by[r.pt] || (by[r.pt] = { pt: r.pt, soc: r.soc, all: {}, arm: {} });
      x.all[r.s] = true;
      (x.arm[r.arm] = x.arm[r.arm] || {})[r.s] = true;
    });
    var rows = Object.keys(by).map(function (k) {
      var x = by[k];
      return { pt: x.pt, soc: x.soc, p: Object.keys(x.all).length / sf.n, arms: sf.arms.map(function (a) { return Object.keys(x.arm[a] || {}).length / sf.nArm[a]; }) };
    }).sort(function (a, b) { return b.p - a.p || (a.pt < b.pt ? -1 : 1); }).slice(0, 15);
    if (!rows.length) { C.empty(view, "No adverse events with these filters."); return; }
    var W = 900, rowH = 26, L = 260, R = 60, T = 22;
    var H = T + rows.length * rowH + 30;
    var max = C.niceMax(Math.max.apply(null, rows.map(function (r) { return Math.max.apply(null, r.arms); }).concat([0.01])));
    var x = function (p) { return L + (W - L - R) * p / max; };
    var g = C.chart(W, H, "The most frequent adverse events by arm");
    C.ticks(max, 5).forEach(function (t) {
      g.appendChild(svg("line", { class: "tn-grid", x1: x(t), x2: x(t), y1: T - 6, y2: H - 28 }));
      g.appendChild(svg("text", { x: x(t), y: H - 12, "text-anchor": "middle" }, [Math.round(t * 100) + "%"]));
    });
    rows.forEach(function (r, i) {
      var yy = T + i * rowH + rowH / 2;
      g.appendChild(svg("text", { x: L - 10, y: yy + 4, "text-anchor": "end", class: "tn-strong" }, [r.pt]));
      var lo = Math.min.apply(null, r.arms), hi = Math.max.apply(null, r.arms);
      g.appendChild(svg("line", { x1: x(lo), x2: x(hi), y1: yy, y2: yy, class: "tn-range" }));
      r.arms.forEach(function (p, j) { g.appendChild(svg("circle", { cx: x(p), cy: yy, r: 5.5, style: "fill:" + C.arm(j) }, [svg("title", null, [sf.arms[j] + ": " + pct(p)])])); });
    });
    view.appendChild(C.legend(sf.arms.map(function (a) { return { label: a + " (N = " + sf.nArm[a] + ")", dot: true }; })));
    view.appendChild(g);
  }
  function vizSoc(view, ctx) {
    var sf = safety(ctx.d);
    C.title(view, "Severity by body system", "Patients (safety population) by the worst severity of their adverse events in each body system, by arm: mild, moderate, severe.");
    if (!sf.arms.length) { C.empty(view); return; }
    var SEV = ["MILD", "MODERATE", "SEVERE"];
    var COL = ["color-mix(in srgb, var(--tn-accent) 35%, var(--tn-panel))", "var(--tn-signal)", "var(--tn-danger)"];
    var worst = {};
    sf.ae.forEach(function (r) {
      var k = r.soc + "\u0001" + r.arm + "\u0001" + r.s;
      var v = SEV.indexOf(String(r.sev));
      if (worst[k] === undefined || v > worst[k]) worst[k] = v;
    });
    var socs = {};
    Object.keys(worst).forEach(function (k) {
      var p = k.split("\u0001");
      var x = socs[p[0]] || (socs[p[0]] = { soc: p[0], total: 0, arm: {} });
      var a = x.arm[p[1]] || (x.arm[p[1]] = [0, 0, 0]);
      if (worst[k] >= 0) a[worst[k]]++;
      x.total++;
    });
    var list = Object.keys(socs).map(function (k) { return socs[k]; }).sort(function (a, b) { return b.total - a.total; });
    if (!list.length) { C.empty(view, "No adverse events with these filters."); return; }
    var W = 900, barH = 12, gap = 3, group = sf.arms.length * (barH + gap) + 14, L = 300, R = 50, T = 10;
    var H = T + list.length * group + 24;
    var max = C.niceMax(Math.max.apply(null, list.map(function (s) { return Math.max.apply(null, sf.arms.map(function (a) { var v = s.arm[a] || [0, 0, 0]; return (v[0] + v[1] + v[2]) / sf.nArm[a]; })); }).concat([0.01])));
    var x = function (p) { return L + (W - L - R) * p / max; };
    var g = C.chart(W, H, "Severity by body system");
    C.ticks(max, 5).forEach(function (t) {
      g.appendChild(svg("line", { class: "tn-grid", x1: x(t), x2: x(t), y1: T, y2: H - 22 }));
      g.appendChild(svg("text", { x: x(t), y: H - 8, "text-anchor": "middle" }, [Math.round(t * 100) + "%"]));
    });
    list.forEach(function (s, i) {
      var y0 = T + i * group;
      g.appendChild(svg("text", { x: L - 10, y: y0 + group / 2, "text-anchor": "end", class: "tn-strong" }, [s.soc.length > 44 ? s.soc.slice(0, 42) + "\u2026" : s.soc]));
      sf.arms.forEach(function (a, j) {
        var v = s.arm[a] || [0, 0, 0];
        var yy = y0 + j * (barH + gap);
        var acc = 0;
        v.forEach(function (c, k) {
          if (!c) return;
          var p = c / sf.nArm[a];
          g.appendChild(svg("rect", { x: x(acc), y: yy, width: Math.max(0.5, x(acc + p) - x(acc)), height: barH, rx: 2, style: "fill:" + COL[k] }, [svg("title", null, [a + ", " + SEV[k].toLowerCase() + ": " + c + " (" + pct(p) + ")"])]));
          acc += p;
        });
        g.appendChild(svg("rect", { x: L - 6, y: yy + 2, width: 3, height: barH - 4, style: "fill:" + C.arm(j) }));
      });
    });
    view.appendChild(C.legend(SEV.map(function (sv, k) { return { label: sv.charAt(0) + sv.slice(1).toLowerCase(), color: COL[k] }; }).concat(sf.arms.map(function (a, j) { return { label: a, color: C.arm(j) }; }))));
    view.appendChild(g);
  }
  function vizAge(view, ctx) {
    var d = ctx.d;
    C.title(view, "Age by arm", "Box plots of the age of the patients by arm (ARM): quartiles, median, range; the dot is the mean.");
    var arms = E().levels(d.adsl, "ARM").filter(function (a) { return d.adsl.ARM.indexOf(a) >= 0; });
    if (!arms.length) { C.empty(view); return; }
    var ages = arms.map(function (a) { return d.adsl.AGE.filter(function (x, i) { return d.adsl.ARM[i] === a && x !== null; }); });
    var all = [].concat.apply([], ages);
    var lo = Math.floor(Math.min.apply(null, all) / 5) * 5, hi = Math.ceil(Math.max.apply(null, all) / 5) * 5;
    var W = 900, rowH = 64, L = 230, R = 40, T = 10;
    var H = T + arms.length * rowH + 30;
    var x = function (v) { return L + (W - L - R) * (v - lo) / Math.max(1, hi - lo); };
    var g = C.chart(W, H, "Age by arm");
    for (var t = lo; t <= hi; t += 5) {
      g.appendChild(svg("line", { class: "tn-grid", x1: x(t), x2: x(t), y1: T, y2: H - 26 }));
      g.appendChild(svg("text", { x: x(t), y: H - 10, "text-anchor": "middle" }, [String(t)]));
    }
    arms.forEach(function (a, i) {
      var v = ages[i];
      if (!v.length) return;
      var yy = T + i * rowH + rowH / 2;
      var q1 = C.quantile(v, 0.25), md = C.quantile(v, 0.5), q3 = C.quantile(v, 0.75);
      var mean = v.reduce(function (s, z) { return s + z; }, 0) / v.length;
      g.appendChild(svg("text", { x: L - 12, y: yy - 2, "text-anchor": "end", class: "tn-strong" }, [a]));
      g.appendChild(svg("text", { x: L - 12, y: yy + 13, "text-anchor": "end" }, ["n = " + v.length + " \u00b7 median " + md]));
      g.appendChild(svg("line", { x1: x(Math.min.apply(null, v)), x2: x(Math.max.apply(null, v)), y1: yy, y2: yy, style: "stroke:" + C.arm(i) }));
      g.appendChild(svg("rect", { x: x(q1), y: yy - 14, width: Math.max(1, x(q3) - x(q1)), height: 28, rx: 4, style: "fill:color-mix(in srgb, " + C.arm(i) + " 22%, transparent);stroke:" + C.arm(i) }));
      g.appendChild(svg("line", { x1: x(md), x2: x(md), y1: yy - 14, y2: yy + 14, style: "stroke:" + C.arm(i) + ";stroke-width:2.5" }));
      g.appendChild(svg("circle", { cx: x(mean), cy: yy, r: 3.5, style: "fill:var(--tn-panel);stroke:" + C.arm(i) + ";stroke-width:1.5" }));
    });
    view.appendChild(g);
  }
  function vizDsp(view, ctx) {
    var d = ctx.d;
    C.title(view, "Disposition", "End of study status by arm (ARM), and the reasons of the patients who discontinued: share of all the patients of the arm.");
    var arms = E().levels(d.adsl, "ARM").filter(function (a) { return d.adsl.ARM.indexOf(a) >= 0; });
    if (!arms.length) { C.empty(view); return; }
    var status = E().levels(d.adsl, "EOSSTT").filter(function (s) { return d.adsl.EOSSTT.indexOf(s) >= 0; });
    var COL = { COMPLETED: "var(--tn-accent)", ONGOING: "color-mix(in srgb, var(--tn-ink-3) 50%, var(--tn-panel))", DISCONTINUED: "var(--tn-signal)" };
    var W = 900, L = 230, R = 40, barH = 22, T = 8;
    var H1 = T + arms.length * (barH + 12) + 6;
    var g = C.chart(W, H1, "End of study status by arm");
    var x = function (p) { return L + (W - L - R) * p; };
    arms.forEach(function (a, i) {
      var rows = d.adsl.ARM.map(function (x2, k) { return x2 === a ? d.adsl.EOSSTT[k] : null; }).filter(function (v) { return v !== null; });
      var yy = T + i * (barH + 12);
      var acc = 0;
      g.appendChild(svg("text", { x: L - 12, y: yy + 15, "text-anchor": "end", class: "tn-strong" }, [a + " (" + rows.length + ")"]));
      status.forEach(function (s) {
        var c = rows.filter(function (v) { return v === s; }).length;
        if (!c) return;
        var p = c / rows.length;
        g.appendChild(svg("rect", { x: x(acc), y: yy, width: Math.max(0.5, x(acc + p) - x(acc)), height: barH, style: "fill:" + (COL[s] || "var(--tn-arm-2)") }, [svg("title", null, [s + ": " + c + " (" + pct(p) + ")"])]));
        if (p > 0.07) g.appendChild(svg("text", { x: x(acc) + 6, y: yy + 15, class: "tn-on-bar" }, [pct(p, 0)]));
        acc += p;
      });
    });
    view.appendChild(C.legend(status.map(function (s) { return { label: s.charAt(0) + s.slice(1).toLowerCase(), color: COL[s] || "var(--tn-arm-2)" }; })));
    view.appendChild(g);
    var reasons = E().levels(d.adsl, "DCSREAS").filter(function (s) { return d.adsl.DCSREAS.indexOf(s) >= 0; });
    if (!reasons.length) return;
    var nArm = arms.map(function (a) { return d.adsl.ARM.filter(function (v) { return v === a; }).length; });
    var data = reasons.map(function (r) {
      return { r: r, p: arms.map(function (a, i) { return d.adsl.DCSREAS.filter(function (v, k) { return v === r && d.adsl.ARM[k] === a; }).length / nArm[i]; }) };
    }).sort(function (a, b) { return Math.max.apply(null, b.p) - Math.max.apply(null, a.p); });
    var rowH = 24, H2 = 14 + data.length * rowH + 28;
    var max = C.niceMax(Math.max.apply(null, data.map(function (z) { return Math.max.apply(null, z.p); }).concat([0.01])));
    var x2 = function (p) { return L + (W - L - R) * p / max; };
    var g2 = C.chart(W, H2, "Reasons for discontinuation");
    C.ticks(max, 5).forEach(function (t) {
      g2.appendChild(svg("line", { class: "tn-grid", x1: x2(t), x2: x2(t), y1: 8, y2: H2 - 26 }));
      g2.appendChild(svg("text", { x: x2(t), y: H2 - 10, "text-anchor": "middle" }, [Math.round(t * 100) + "%"]));
    });
    data.forEach(function (z, i) {
      var yy = 14 + i * rowH + rowH / 2;
      g2.appendChild(svg("text", { x: L - 12, y: yy + 4, "text-anchor": "end", class: "tn-strong" }, [z.r.length > 36 ? z.r.slice(0, 34) + "\u2026" : z.r]));
      z.p.forEach(function (p, j) { g2.appendChild(svg("circle", { cx: x2(p), cy: yy, r: 5, style: "fill:" + C.arm(j) }, [svg("title", null, [arms[j] + ": " + pct(p)])])); });
    });
    view.appendChild(h("h4", { class: "tn-chart-h", text: "Reasons for discontinuation (share of the arm)" }));
    view.appendChild(C.legend(arms.map(function (a) { return { label: a, dot: true }; })));
    view.appendChild(g2);
  }
  function vizEnr(view, ctx) {
    var d = ctx.d;
    C.title(view, "Enrolment by region and country", "Patients per country, by arm (ARM), grouped by region.");
    var arms = E().levels(d.adsl, "ARM").filter(function (a) { return d.adsl.ARM.indexOf(a) >= 0; });
    if (!arms.length) { C.empty(view); return; }
    var sum = function (v) { return v.reduce(function (s, z) { return s + z; }, 0); };
    var total = function (r) { return Object.keys(r).reduce(function (s, k) { return s + sum(r[k]); }, 0); };
    var by = {};
    for (var i = 0; i < d.adsl.n; i++) {
      var reg = d.adsl.REGION1[i] || "(no region)";
      var c = d.adsl.COUNTRY[i] || "(none)";
      var r = by[reg] || (by[reg] = {});
      var x = r[c] || (r[c] = arms.map(function () { return 0; }));
      x[arms.indexOf(d.adsl.ARM[i])]++;
    }
    var rows = [];
    Object.keys(by).sort(function (a, b) { return total(by[b]) - total(by[a]); }).forEach(function (reg) {
      rows.push({ region: reg });
      Object.keys(by[reg]).sort(function (a, b) { return sum(by[reg][b]) - sum(by[reg][a]); }).forEach(function (cc) { rows.push({ country: cc, n: by[reg][cc] }); });
    });
    var W = 900, L = 200, R = 50, rowH = 20;
    var H = 10 + rows.length * rowH + 26;
    var max = C.niceMax(Math.max.apply(null, rows.filter(function (z) { return z.n; }).map(function (z) { return sum(z.n); })));
    var xx = function (v) { return L + (W - L - R) * v / max; };
    var g = C.chart(W, H, "Enrolment by country");
    C.ticks(max, 5).forEach(function (t) {
      g.appendChild(svg("line", { class: "tn-grid", x1: xx(t), x2: xx(t), y1: 6, y2: H - 24 }));
      g.appendChild(svg("text", { x: xx(t), y: H - 8, "text-anchor": "middle" }, [String(Math.round(t))]));
    });
    rows.forEach(function (z, k) {
      var yy = 10 + k * rowH;
      if (z.region) { g.appendChild(svg("text", { x: 8, y: yy + 14, class: "tn-strong" }, [z.region])); return; }
      g.appendChild(svg("text", { x: L - 10, y: yy + 13, "text-anchor": "end" }, [z.country]));
      var acc = 0;
      z.n.forEach(function (v, j) {
        if (!v) return;
        g.appendChild(svg("rect", { x: xx(acc), y: yy + 3, width: Math.max(0.5, xx(acc + v) - xx(acc)), height: rowH - 7, rx: 2, style: "fill:" + C.arm(j) }, [svg("title", null, [z.country + ", " + arms[j] + ": " + v])]));
        acc += v;
      });
      g.appendChild(svg("text", { x: xx(acc) + 5, y: yy + 13 }, [String(acc)]));
    });
    view.appendChild(C.legend(arms.map(function (a) { return { label: a }; })));
    view.appendChild(g);
  }
  var DRAW = { km: vizKm, ae: vizAe, soc: vizSoc, age: vizAge, dsp: vizDsp, enr: vizEnr };

  // The Visualizations page in `el`, on `src` (a source of data, coded as
  // the offline page carries it) with `filters` (the offline page's; the app
  // sends data already filtered)
  function viz(el, src, opts) {
    if (!el || !src) return;
    opts = opts || {};
    var st = el._tnViz || (el._tnViz = { viz: load("viz", "km"), param: null });
    if (!DRAW[st.viz]) st.viz = "km";
    var filters = opts.filters || {};
    var ctx = { src: src, filters: filters, st: st, d: E().prepare(src, filters), redraw: function () { viz(el, src, opts); } };
    el.innerHTML = "";
    el.appendChild(h("div", { class: "tn-viz-pills", role: "tablist", "aria-label": "Visualizations" }, VIZ.map(function (v) {
      return h("button", {
        type: "button", role: "tab", class: "tn-viz-pill", "aria-selected": v.id === st.viz ? "true" : "false",
        onclick: function () { st.viz = v.id; save("viz", v.id); ctx.redraw(); }
      }, [h("b", { text: v.label }), h("span", { text: v.sub })]);
    })));
    var view = h("div", { class: "tn-viz-view" });
    el.appendChild(view);
    try { DRAW[st.viz](view, ctx); } catch (e) { C.empty(view, "This graph could not be drawn: " + e.message); }
    if (opts.note) el.appendChild(h("p", { class: "tn-chart-sub", text: opts.note }));
  }

  /* ---- A table: search, pages, a row to click ------------------------------------------------- */

  // opts: { cols: [names], rows: [objects], per, search, numeric: [names], onRow(i, row), selected, caption }
  function table(opts) {
    var st = { q: opts.search || "", page: 0, sel: opts.selected === undefined ? -1 : opts.selected };
    var wrap = h("div", { class: "tn-table" });
    var input = h("input", { type: "search", class: "form-control form-control-sm tn-table-search", placeholder: opts.placeholder || "Search", "aria-label": "Search the rows", value: st.q });
    var count = h("span", { class: "tn-table-count" });
    var body = h("tbody");
    var pager = h("div", { class: "tn-table-pager" });
    var per = opts.per || 12;
    var numeric = opts.numeric || [];
    var text = opts.rows.map(function (r) { return opts.cols.map(function (c) { return r[c] === null || r[c] === undefined ? "" : String(r[c]); }).join(" ").toLowerCase(); });
    var hits = [];
    function paint() {
      var words = st.q.trim().toLowerCase().split(/\s+/).filter(Boolean);
      hits = [];
      for (var i = 0; i < opts.rows.length; i++) if (!words.length || words.every(function (w) { return text[i].indexOf(w) >= 0; })) hits.push(i);
      var pages = Math.max(1, Math.ceil(hits.length / per));
      st.page = Math.min(st.page, pages - 1);
      body.innerHTML = "";
      hits.slice(st.page * per, st.page * per + per).forEach(function (i) {
        var r = opts.rows[i];
        var tr = h("tr", { class: i === st.sel ? "tn-selected" : null, "data-i": i, tabindex: opts.onRow ? "0" : null }, opts.cols.map(function (c) {
          var v = r[c];
          return h("td", { class: numeric.indexOf(c) >= 0 ? "tn-num" : null, text: numeric.indexOf(c) >= 0 ? fmtNum(v) : v === null || v === undefined ? "" : String(v) });
        }));
        if (opts.onRow) {
          var pick = function () { st.sel = i; $$("tr.tn-selected", body).forEach(function (x) { x.classList.remove("tn-selected"); }); tr.classList.add("tn-selected"); opts.onRow(i, r); };
          tr.addEventListener("click", pick);
          tr.addEventListener("keydown", function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } });
        }
        body.appendChild(tr);
      });
      count.textContent = hits.length === opts.rows.length ? opts.rows.length.toLocaleString("en-US") + " rows" : hits.length.toLocaleString("en-US") + " of " + opts.rows.length.toLocaleString("en-US") + " rows";
      pager.innerHTML = "";
      if (pages > 1) {
        var btn = function (label, to, on) {
          return h("button", { type: "button", class: "tn-page-btn" + (on ? " active" : ""), disabled: to < 0 || to >= pages ? true : null, text: label, onclick: function () { st.page = to; paint(); } });
        };
        pager.appendChild(btn("Previous", st.page - 1));
        var shown = {};
        [0, st.page - 1, st.page, st.page + 1, pages - 1].forEach(function (p) { if (p >= 0 && p < pages) shown[p] = true; });
        var last = -1;
        Object.keys(shown).map(Number).sort(function (a, b) { return a - b; }).forEach(function (p) {
          if (last >= 0 && p > last + 1) pager.appendChild(h("span", { class: "tn-page-gap", text: "\u2026" }));
          pager.appendChild(btn(String(p + 1), p, p === st.page));
          last = p;
        });
        pager.appendChild(btn("Next", st.page + 1));
      }
    }
    input.addEventListener("input", function () { st.q = input.value; st.page = 0; paint(); });
    wrap.appendChild(h("div", { class: "tn-table-bar" }, [input, count, opts.tools ? h("span", { class: "tn-grow" }) : null].concat(arr(opts.tools))));
    wrap.appendChild(h("div", { class: "tn-table-scroll" }, [h("table", { class: "table table-sm tn-zebra tn-table-grid" + (opts.onRow ? " tn-table-pick" : "") }, [
      h("thead", null, [h("tr", null, opts.cols.map(function (c) { return h("th", { class: numeric.indexOf(c) >= 0 ? "tn-num" : null, title: (opts.labels && opts.labels[c]) || c, text: c }); }))]),
      body
    ])]));
    wrap.appendChild(pager);
    if (opts.caption) wrap.appendChild(h("p", { class: "tn-table-caption", text: opts.caption }));
    paint();
    wrap.tnTable = { hits: function () { return hits.slice(); }, repaint: paint };
    return wrap;
  }

  /* ---- Learn ARD ------------------------------------------------------------------------------ */

  var STAT_WORDS = {
    n: "the number of patients (or records)", N: "the denominator", p: "the proportion n / N", mean: "the mean", sd: "the standard deviation",
    median: "the median", min: "the minimum", max: "the maximum", sum: "the sum", N_obs: "the number of rows", N_miss: "the number of missing values",
    N_nonmiss: "the number of values", p25: "the first quartile", p75: "the third quartile", var: "the variance", geo_mean: "the geometric mean"
  };
  function missing(v) { return v === null || v === undefined || v === "" || v === "NA"; }
  // One row of a flattened ARD read back: who, what, which statistic, the number
  function rowParts(r) {
    var groups = [];
    for (var k = 1; k <= 9; k++) {
      var g = r["group" + k];
      if (g === undefined) break;
      if (!missing(g)) groups.push(g + " = " + r["group" + k + "_level"]);
    }
    var level = !missing(r.variable_level) ? " at " + r.variable_level : "";
    var what = STAT_WORDS[r.stat_name] || "the statistic " + r.stat_name;
    var shown = !missing(r.stat_fmt) ? String(r.stat_fmt) : fmtNum(r.stat);
    return { groups: groups, variable: r.variable + level, level: level, what: what, shown: shown, value: typeof r.stat === "number" ? String(+r.stat.toPrecision(6)) : fmtNum(r.stat) };
  }
  function sentence(r) {
    var p = rowParts(r);
    return "For " + (p.groups.length ? p.groups.join(" and ") : "all the patients") + ", " + p.what + " of " + p.variable + " is " + p.value + " (shown as " + p.shown + ").";
  }
  function anatomy(r) {
    var p = rowParts(r);
    var f = function (cls, text) { return h("span", { class: "tn-learn-f " + cls }, [h("b", { text: text })]); };
    return h("div", { class: "tn-learn-row" }, [
      h("div", { class: "tn-learn-fields tn-learn-fields-values" }, [
        f("tn-learn-f-group", p.groups.length ? p.groups.join(" \u00b7 ") : "all patients"),
        f("tn-learn-f-var", p.variable),
        f("tn-learn-f-stat", r.stat_name),
        f("tn-learn-f-value", p.shown)
      ]),
      h("p", { text: sentence(r) })
    ]);
  }
  function rowsOf(cols) {
    if (!cols || !cols.cols) return [];
    var names = arr(cols.cols);
    var n = names.length ? arr(cols.data[names[0]]).length : 0;
    var out = new Array(n);
    for (var i = 0; i < n; i++) {
      var r = {};
      for (var j = 0; j < names.length; j++) r[names[j]] = arr(cols.data[names[j]])[i];
      out[i] = r;
    }
    return out;
  }
  function csvOf(cols, rows) {
    var q = function (v) { return v === null || v === undefined ? "" : typeof v === "number" ? String(v) : '"' + String(v).replace(/"/g, '""') + '"'; };
    return [cols.map(function (c) { return '"' + c + '"'; }).join(",")].concat(rows.map(function (r) { return cols.map(function (c) { return q(r[c]); }).join(","); })).join("\n") + "\n";
  }

  // The Learn ARD page (zeal/pages.py learn_ard()) in `el`; provider(id) asks for
  // a template's ARD, which comes back through el.tnLearn.receive(msg)
  function learn(el, provider) {
    if (!el || el.tnLearn) return el && el.tnLearn;
    var body = $(".tn-learn-body", el);
    var select = $(".tn-learn-select", el);
    var openBtn = $(".tn-learn-open", el);
    var out = $(".tn-learn-anatomy-out", el);
    var st = { id: null, msg: null, rows: [], tab: "rows", ctx: null, stat: null, q: "", sel: -1, quiz: null, score: load("learn-score", { right: 0, total: 0 }) };

    function want(id) {
      if (!id) return;
      st.id = id;
      st.ctx = null; st.stat = null; st.sel = -1; st.quiz = null;
      if (select && select.value !== id) select.value = id;
      if (openBtn) openBtn.setAttribute("data-bk-open", id);
      body.innerHTML = "";
      body.appendChild(h("p", { class: "tn-learn-hint", text: "Computing the ARD of " + id + "\u2026" }));
      out.innerHTML = "";
      out.appendChild(h("p", { class: "tn-learn-hint", text: "Click a row of the inspector: it is read back here, field by field." }));
      provider(id);
    }
    function receive(msg) {
      if (!msg || (st.id && msg.id !== st.id)) return;
      st.id = msg.id;
      st.msg = msg;
      st.rows = rowsOf(msg.rows);
      paint();
    }
    function tabs() {
      $$(".tn-learn-tab", el).forEach(function (b) {
        var on = b.getAttribute("data-learn-tab") === st.tab;
        b.classList.toggle("active", on);
        b.setAttribute("aria-selected", on ? "true" : "false");
      });
    }
    function paint() {
      tabs();
      body.innerHTML = "";
      var m = st.msg;
      if (!m) return;
      if (st.tab === "code") { paintCode(m); return; }
      if (m.error || !st.rows.length) {
        body.appendChild(h("div", { class: "bk-message" }, [h("strong", { text: "No ARD" }), h("p", { text: m.error || "No statistics with these data." })]));
        return;
      }
      if (st.tab === "practice") { paintPractice(); return; }
      paintRows(m);
    }
    function shownRows() {
      return st.rows.filter(function (r) { return (!st.ctx || r.context === st.ctx) && (!st.stat || r.stat_name === st.stat); });
    }
    function chips(counts, current, onPick, cls) {
      return Object.keys(counts).sort(function (a, b) { return counts[b] - counts[a]; }).slice(0, 10).map(function (k) {
        return h("button", { type: "button", class: "tn-learn-chip " + (cls || "") + (current === k ? " active" : ""), "aria-pressed": current === k ? "true" : "false", title: current === k ? "Show every row" : "Only the rows of " + k, onclick: function () { onPick(current === k ? null : k); } }, [h("code", { text: k }), " " + counts[k]]);
      });
    }
    function paintRows(m) {
      var ctx = {}, stats = {}, vars = {};
      st.rows.forEach(function (r) { ctx[r.context] = (ctx[r.context] || 0) + 1; stats[r.stat_name] = (stats[r.stat_name] || 0) + 1; vars[r.variable] = true; });
      body.appendChild(h("div", { class: "tn-learn-summary" }, [
        h("span", null, [h("strong", { text: (m.n || st.rows.length).toLocaleString("en-US") }), " statistics"]),
        h("span", null, [h("strong", { text: String(Object.keys(vars).length) }), " variables"]),
        m.native ? h("span", { class: "tn-ard-ready", text: "written with cards" }) : m.todo > 0 ? h("span", { class: "tn-learn-todo", text: m.todo + " step(s) not translated (TODO)" }) : h("span", { class: "tn-learn-full", text: "translated completely" }),
        m.where ? h("span", { class: "tn-learn-where", text: "on " + m.where }) : null,
        m.n > st.rows.length ? h("span", { class: "tn-learn-where", text: "the first " + st.rows.length.toLocaleString("en-US") + " rows" }) : null
      ]));
      body.appendChild(h("div", { class: "tn-learn-chips" }, [h("span", { class: "tn-learn-chips-label", text: "context" })].concat(chips(ctx, st.ctx, function (k) { st.ctx = k; paint(); }))));
      body.appendChild(h("div", { class: "tn-learn-chips" }, [h("span", { class: "tn-learn-chips-label", text: "stat_name" })].concat(chips(stats, st.stat, function (k) { st.stat = k; paint(); }, "tn-learn-chip-stat"))));
      var rows = shownRows();
      var cols = arr(m.rows.cols).filter(function (c) { return c !== "error" || rows.some(function (r) { return !missing(r.error); }); });
      body.appendChild(table({
        cols: cols, rows: rows, per: 12, numeric: ["stat"], search: st.q, placeholder: "Search: AGE, Placebo, p, Nausea ...",
        onRow: function (i, r) { st.sel = i; out.innerHTML = ""; out.appendChild(anatomy(r)); },
        tools: [h("button", {
          type: "button", class: "btn btn-default btn-sm tn-learn-csv", html: icon("download") + "<span>CSV</span>", title: "Download these rows of the ARD as CSV",
          onclick: function () { download(String(st.id).toLowerCase() + "-ard.csv", csvOf(cols, rows), "text/csv"); }
        })]
      }));
    }
    function codeCard(label, sub, code, cls, lang) {
      var c = h("code", { class: "tn-hl" });
      if (root.zealHighlight) c.innerHTML = root.zealHighlight.html(code || "", lang || "r"); else c.textContent = code || "";
      return h("div", { class: "tn-learn-code " + cls }, [
        h("div", { class: "tn-learn-code-head" }, [h("b", { text: label }), h("span", { text: sub }), h("span", { class: "tn-grow" }),
          h("button", { type: "button", class: "tn-learn-iconbtn", title: "Copy", "aria-label": "Copy the " + label + " code", html: icon("copy"), onclick: function (e) { var b = e.currentTarget; copy(code || "", function () { b.classList.add("tn-done"); setTimeout(function () { b.classList.remove("tn-done"); }, 900); }); } })]),
        h("pre", { class: "tn-learn-pre" }, [c])
      ]);
    }
    function paintCode(m) {
      var code = m.code || {};
      body.appendChild(h("p", { class: "tn-learn-hint", text: m.native
        ? m.id + " is written with cards + gtsummary; on the left, the tern code of the table it gives the numbers of."
        : "The TLG Catalog's code (a tern layout, then build_table()); the same statistics as an ARD ({cards}), then the table ({gtsummary}); and the code Zeal runs, in Python (no R needed)." + (m.todo > 0 ? " Steps without a translation yet are TODO comments." : "") }));
      body.appendChild(h("div", { class: "tn-learn-codes" + (code.py ? " tn-learn-codes-3" : "") }, [
        codeCard("R v1", "tern + rtables", code.r1, "tn-learn-code-r1", "r"),
        codeCard("R v2.0", "cards + gtsummary", code.r2, "tn-learn-code-r2", "r"),
        code.py ? codeCard("Python", "Zeal (zeal.tlg)", code.py, "tn-learn-code-py", "python") : null
      ]));
      if (root.zealHighlight && root.zealHighlight.legend) body.appendChild(h("div", { class: "tn-learn-legend-hl", html: root.zealHighlight.legend() }));
    }
    // Practice: which number answers the question? (four choices, from the ARD)
    function question() {
      var pool = st.rows.filter(function (r) { return /^(n|p|mean|median)$/.test(r.stat_name) && typeof r.stat === "number" && !missing(r.stat_fmt) && r.variable.indexOf("..") !== 0; });
      if (pool.length < 4) pool = st.rows.filter(function (r) { return typeof r.stat === "number"; });
      if (pool.length < 2) return null;
      var r = pool[Math.floor(Math.random() * pool.length)];
      var shown = rowParts(r).shown;
      var others = pool.filter(function (x) { return x !== r && x.stat_name === r.stat_name && rowParts(x).shown !== shown; });
      if (others.length < 3) others = pool.filter(function (x) { return x !== r && rowParts(x).shown !== shown; });
      var picks = [];
      while (picks.length < 3 && others.length) {
        var k = Math.floor(Math.random() * others.length);
        var v = rowParts(others[k]).shown;
        if (picks.indexOf(v) < 0) picks.push(v);
        others.splice(k, 1);
      }
      var choices = picks.concat([shown]).sort(function () { return Math.random() - 0.5; });
      return { row: r, answer: shown, choices: choices, done: false };
    }
    function paintPractice() {
      if (!st.quiz) st.quiz = question();
      var q = st.quiz;
      if (!q) { body.appendChild(h("p", { class: "tn-learn-hint", text: "Not enough statistics in this ARD to practise: pick another table." })); return; }
      var p = rowParts(q.row);
      var who = p.groups.length ? p.groups.join(" and ") : "all the patients";
      var score = st.score;
      body.appendChild(h("div", { class: "tn-learn-quiz" }, [
        h("div", { class: "tn-learn-quiz-head" }, [h("b", { text: "Read the ARD" }), h("span", { class: "tn-grow" }),
          h("span", { class: "tn-learn-score", text: score.total ? score.right + " of " + score.total + " right" : "No answers yet" })]),
        h("p", { class: "tn-learn-q" }, ["In " + st.id + ", what is ", h("b", { text: p.what }), " of ", h("code", { text: p.variable }), " for ", h("b", { text: who }), "?"]),
        h("p", { class: "tn-learn-hint", text: "The row has group = " + (p.groups.join(", ") || "(none)") + ", variable = " + q.row.variable + (p.level ? ", variable_level = " + q.row.variable_level : "") + ", stat_name = " + q.row.stat_name + ": its stat_fmt is the answer." }),
        h("div", { class: "tn-learn-choices" }, q.choices.map(function (c) {
          var b = h("button", { type: "button", class: "tn-learn-choice", text: c, onclick: function () {
            if (q.done) return;
            q.done = true;
            var right = c === q.answer;
            score.total++;
            if (right) score.right++;
            save("learn-score", score);
            $$(".tn-learn-choice", body).forEach(function (x) {
              if (x.textContent === q.answer) x.classList.add("tn-right");
              else if (x === b) x.classList.add("tn-wrong");
              x.disabled = true;
            });
            fb.innerHTML = "";
            fb.appendChild(h("p", { class: right ? "tn-learn-ok" : "tn-learn-ko", html: icon(right ? "check" : "cross") + "<span>" + (right ? "Right." : "Not this one: " + esc(q.answer) + ".") + "</span>" }));
            fb.appendChild(h("p", { text: sentence(q.row) }));
            fb.appendChild(h("button", { type: "button", class: "btn btn-primary btn-sm", text: "Next question", onclick: function () { st.quiz = question(); paint(); } }));
            $(".tn-learn-score", body).textContent = score.right + " of " + score.total + " right";
            out.innerHTML = "";
            out.appendChild(anatomy(q.row));
          } });
          return b;
        })),
        (function () { var fb0 = h("div", { class: "tn-learn-feedback", "aria-live": "polite" }); return fb0; })()
      ]));
      var fb = $(".tn-learn-feedback", body);
    }

    el.addEventListener("click", function (e) {
      var t = e.target.closest && e.target.closest("[data-learn-tab]");
      if (t) { st.tab = t.getAttribute("data-learn-tab"); paint(); return; }
      var pick = e.target.closest && e.target.closest("[data-learn-pick]");
      if (pick) {
        e.preventDefault();
        want(pick.getAttribute("data-learn-pick"));
        var box = $(".tn-learn-inspector", el);
        if (box && box.scrollIntoView) box.scrollIntoView({ block: "start", behavior: "smooth" });
        return;
      }
      var cat = e.target.closest && e.target.closest("[data-learn-cat]");
      if (cat) { filterCardinal(cat.getAttribute("data-learn-cat")); }
    });
    if (select) select.addEventListener("change", function () { want(select.value); });
    var search = $(".tn-learn-search", el);
    var catNow = "";
    function filterCardinal(c) {
      if (c !== undefined) catNow = c;
      $$("[data-learn-cat]", el).forEach(function (b) { b.classList.toggle("active", b.getAttribute("data-learn-cat") === catNow); });
      var words = (search ? search.value : "").trim().toLowerCase().split(/\s+/).filter(Boolean);
      $$(".tn-learn-cardinal tbody tr", el).forEach(function (tr) {
        var text = tr.getAttribute("data-search") || "";
        tr.hidden = !((!catNow || tr.getAttribute("data-category") === catNow) && words.every(function (w) { return text.indexOf(w) >= 0; }));
      });
    }
    if (search) search.addEventListener("input", function () { filterCardinal(); });

    el.tnLearn = { want: want, receive: receive, state: st };
    want(select ? select.value : "AET02_ARD");
    return el.tnLearn;
  }

  /* ---- Why ARD: the story (zeal/pages.py why_ard()) --------------------------------------------------------- */

  // scenes that move as you scroll: revealed sections, counted numbers, and
  // the stage of "one number, two lives", which follows its steps
  function story(el) {
    if (!el || el.tnStory) return;
    el.tnStory = true;
    $$("code[data-tn-hl]", el).forEach(function (c) {
      if (root.zealHighlight) c.innerHTML = root.zealHighlight.html(c.textContent, c.getAttribute("data-tn-hl"));
    });
    var still = root.matchMedia && root.matchMedia("(prefers-reduced-motion: reduce)").matches;
    var reveal = function (x) {
      if (x.classList.contains("tn-in")) return;
      x.classList.add("tn-in");
      $$("[data-tn-count]", x).forEach(count);
    };
    var count = function (s) {
      var strong = $("strong", s);
      var to = Number(s.getAttribute("data-tn-count"));
      if (!strong || !isFinite(to) || still || to < 2) return;
      var t0 = null;
      var tick = function (t) {
        if (t0 === null) t0 = t;
        var k = Math.min(1, (t - t0) / 900);
        strong.textContent = String(Math.round(to * (1 - Math.pow(1 - k, 3))));
        if (k < 1) root.requestAnimationFrame(tick);
      };
      root.requestAnimationFrame(tick);
    };
    var targets = [$(".tn-story-hero", el)].concat($$("[data-tn-reveal]", el)).filter(Boolean);
    if (root.IntersectionObserver && !still) {
      var io = new root.IntersectionObserver(function (entries) {
        entries.forEach(function (e) { if (e.isIntersecting) { reveal(e.target); io.unobserve(e.target); } });
      }, { threshold: 0.12 });
      targets.forEach(function (x) { io.observe(x); });
    } else targets.forEach(reveal);
    // the stage follows the steps (and stays in view beside them)
    var scroller = $(".tn-story-scroller", el);
    var stage = $(".tn-story-stage", el);
    var steps = $$(".tn-story-step", el);
    var state = -1;
    var update = function () {
      if (!scroller || !stage || !el.offsetParent) return;
      var vh = root.innerHeight || 800;
      var r = scroller.getBoundingClientRect();
      var wide = root.innerWidth > 900;
      if (wide) {
        var mt = parseFloat(root.getComputedStyle(stage).marginTop) || 0;
        var top = Math.max(24, (vh - stage.offsetHeight) / 2);
        var y = Math.max(0, Math.min(r.height - stage.offsetHeight - mt, top - r.top - mt));
        stage.style.transform = "translateY(" + Math.round(y) + "px)";
      } else stage.style.transform = "";
      var best = 0, dist = Infinity;
      steps.forEach(function (s, i) {
        var b = s.getBoundingClientRect();
        var d = Math.abs(b.top + b.height / 2 - vh * 0.5);
        if (d < dist) { dist = d; best = i; }
      });
      if (best !== state) {
        state = best;
        stage.setAttribute("data-tn-state", String(best));
        steps.forEach(function (s, i) { s.classList.toggle("tn-on", i === best); });
      }
    };
    var queued = false;
    var onScroll = function () {
      if (queued) return;
      queued = true;
      root.requestAnimationFrame(function () { queued = false; update(); });
    };
    root.addEventListener("scroll", onScroll, { passive: true, capture: true });
    root.addEventListener("resize", onScroll, { passive: true });
    doc.addEventListener("shown.bs.tab", function () { setTimeout(update, 60); });
    el.addEventListener("click", function (e) {
      var b = e.target.closest && e.target.closest("[data-tn-scroll]");
      if (!b) return;
      var next = $(".tn-story-chapter", el);
      if (next) next.scrollIntoView({ behavior: still ? "auto" : "smooth", block: "start" });
    });
    update();
  }
  function bootStories() { $$(".tn-story").forEach(story); }

  // "Its ARD" (the classic modules' bridge, the story): Learn ARD, on that template
  function showPane(el) {
    var panes = [];
    for (var p = el.closest(".tab-pane"); p; p = p.parentElement && p.parentElement.closest(".tab-pane")) panes.unshift(p);
    panes.forEach(function (pane) {
      if (!pane.id || pane.classList.contains("active")) return;
      var t = doc.querySelector('[data-bs-target="#' + pane.id + '"], [href="#' + pane.id + '"]');
      if (!t) return;
      try { if (root.bootstrap && root.bootstrap.Tab) { root.bootstrap.Tab.getOrCreateInstance(t).show(); return; } } catch (e) { /* a click */ }
      if (root.jQuery && root.jQuery.fn && root.jQuery.fn.tab) root.jQuery(t).tab("show"); else t.click();
    });
  }
  if (doc) {
    doc.addEventListener("click", function (e) {
      var b = e.target.closest && e.target.closest("[data-tn-learn]");
      if (!b) return;
      var el = $(".tn-learn");
      if (!el) return;
      e.preventDefault();
      showPane(el);
      var id = b.getAttribute("data-tn-learn");
      setTimeout(function () {
        if (el.tnLearn) el.tnLearn.want(id);
        var box = $(".tn-learn-inspector", el);
        if (box && box.scrollIntoView) box.scrollIntoView({ block: "start" });
      }, 80);
    });
    if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", bootStories); else setTimeout(bootStories, 0);
    doc.addEventListener("shown.bs.tab", bootStories);
    if (root.MutationObserver) {
      var storyQueued = false;
      new MutationObserver(function () {
        if (storyQueued) return;
        storyQueued = true;
        setTimeout(function () { storyQueued = false; if ($(".tn-story")) bootStories(); }, 300);
      }).observe(doc.documentElement, { childList: true, subtree: true });
    }
  }

  root.ZealPages = {
    viz: viz, VIZ: VIZ, learn: learn, story: story, table: table, chart: C, stats: STATS, sentence: sentence, rowParts: rowParts, rowsOf: rowsOf, csv: csvOf,
    h: h, svg: svg, esc: esc, icon: icon, download: download, copy: copy, fmtNum: fmtNum, pct: pct
  };
  if (typeof module !== "undefined" && module.exports) module.exports = root.ZealPages;
})(typeof window !== "undefined" ? window : typeof globalThis !== "undefined" ? globalThis : this);
