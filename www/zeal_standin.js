/*
 * Zeal in one HTML file: a stand-in for Shiny, so the app's canvas
 * (zeal_editor.js, unchanged) runs in the page without R.
 *
 * The canvas talks to R through Shiny: it sets inputs (the graph after each
 * change, the template to load, the language of the code, ...) and R answers
 * with messages (the status of every block, the code, the deck). Here the
 * answers come from what R computed when the page was built
 * (html(): every template's blocks run on the app's data, their code
 * in R v1, R v2.0 and SAS, their result):
 *
 *   a block as it was in the template (and all the blocks it depends on)
 *     keeps what it gave then: rows, columns, a table, its result
 *   a block changed, added, or depending on one: "not run in this page"
 *     (running it needs Zeal's host: python -m zeal serve)
 *   the R code of the canvas is written here, as R writes it (pipes, one
 *     variable per stack), whatever the changes; R v2.0 and SAS are those of
 *     the template as built
 *   the four outputs written with {cards} are computed here, by the page's
 *     engine (zeal_engine.js)
 *
 * The page has two canvases, as the app: the Canvas and its Tutorial
 * (their namespaces: "canvas-main-", "canvas-tutorial-"); each has its own
 * state. The page's other modules listen to their inputs with
 * ZealStandIn.on(prefix, fn).
 *
 * window.ZealStandIn.start(data, hooks) once the page's data are read.
 *
 * SPDX-License-Identifier: MIT
 */
(function (root) {
  "use strict";
  var doc = root.document;
  var handlers = {};
  var connected = false;
  var queue = [];
  var D = null;   // the canvas's part of the page's data
  var hooks = {};
  var NS = "canvas-main-";
  var listeners = []; // [prefix, fn]: the page's other modules

  // Shiny, as the canvas uses it
  root.Shiny = root.Shiny || {
    setInputValue: function (name, value) {
      if (!connected) { queue.push([name, value]); return; }
      input(name, value);
    },
    addCustomMessageHandler: function (type, fn) { handlers[type] = fn; },
    shinyapp: { isConnected: function () { return connected; } },
    // what bslib's components expect of Shiny (their inputs are not sent anywhere)
    InputBinding: function () {},
    OutputBinding: function () {},
    inputBindings: { register: function () {} },
    outputBindings: { register: function () {} },
    bindAll: function () {},
    unbindAll: function () {},
    renderDependencies: function () {},
    offline: true
  };

  function send(type, msg) {
    msg.ns = NS;
    if (handlers[type]) handlers[type](msg);
  }
  function clone(x) { return JSON.parse(JSON.stringify(x)); }
  function arr(x) { return Array.isArray(x) ? x : x === null || x === undefined ? [] : [x]; }
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }

  /* ---- State ------------------------------------------------------------------------ */

  function fresh() { return { graph: null, tpl: null, status: null, deckOn: false, lang: "r", selected: null, sentSchemas: false }; }
  var S = fresh();
  var states = {}; // by namespace
  function canvases() {
    return Array.prototype.slice.call(doc.querySelectorAll(".bk-app[data-ns]")).map(function (a) { return a.getAttribute("data-ns"); });
  }
  // the canvas `ns` answers now
  function use(ns) {
    NS = ns;
    S = states[ns] || (states[ns] = fresh());
  }

  function template(id) { return id && D.templates[id] ? D.templates[id] : null; }

  // a node as the graph stores what it computes (not where it is drawn)
  function semantic(n) {
    return JSON.stringify({
      type: n.type, dataset: n.dataset || null, fn: n.fn || null, code: n.code || null, name: n.name || null,
      input: n.input || null, op: n.input ? (n.op || "%>%") : null, off: !!n.off,
      args: arr(n.args).map(function (a) { return [a.name || "", a.ref || null, a.ref ? null : (a.value === undefined ? null : a.value)]; })
    });
  }

  // the names a node defines, and those its code uses
  function defines(n) {
    if (n.name) return [n.name];
    if (n.type === "code" && n.code) {
      var out = [];
      String(n.code).replace(/(^|\n)\s*([A-Za-z.][\w.]*)\s*(<-|=)/g, function (m, a, v) { out.push(v); return m; });
      return out;
    }
    return [];
  }
  function symbols(n) {
    var text = n.type === "call" ? arr(n.args).map(function (a) { return a.ref ? "" : a.value || ""; }).join(" ") : n.code || "";
    var out = {};
    String(text).replace(/"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'/g, " ").replace(/[A-Za-z.][\w.]*/g, function (w) { out[w] = true; return w; });
    return Object.keys(out);
  }

  // what each node depends on: its input, its wires, the variables its code uses
  function deps(g) {
    var nodes = g.nodes;
    var ids = nodes.map(function (n) { return n.id; });
    var defs = nodes.map(defines);
    var order = nodes.map(function (n, i) { return typeof n.order === "number" ? n.order : i + 1; });
    var out = {};
    nodes.forEach(function (n, i) {
      var refs = arr(n.args).map(function (a) { return a.ref; }).filter(function (r) { return r && ids.indexOf(r) >= 0; });
      var implicit = [];
      symbols(n).forEach(function (s) {
        var who = [];
        defs.forEach(function (d, j) { if (j !== i && d.indexOf(s) >= 0) who.push(j); });
        if (!who.length) return;
        var before = who.filter(function (j) { return order[j] < order[i]; });
        var pick = before.length ? before.reduce(function (a, b) { return order[a] > order[b] ? a : b; }) : who.reduce(function (a, b) { return order[a] < order[b] ? a : b; });
        var id = ids[pick];
        if (id !== n.input && refs.indexOf(id) < 0 && implicit.indexOf(id) < 0) implicit.push(id);
      });
      out[n.id] = { input: n.input && ids.indexOf(n.input) >= 0 ? n.input : null, refs: refs, implicit: implicit };
    });
    return out;
  }

  // The nodes that are as they were in the template, with all they depend on
  function unchanged(g, tpl) {
    var same = {};
    if (!tpl) return same;
    var orig = {};
    tpl.graph.nodes.forEach(function (n) { orig[n.id] = semantic(n); });
    var dp = deps(g);
    var memo = {};
    var visit = function (id, seen) {
      if (memo[id] !== undefined) return memo[id];
      if (seen[id]) return false;
      seen[id] = true;
      var n = g.nodes.filter(function (x) { return x.id === id; })[0];
      var ok = !!n && orig[id] === semantic(n);
      if (ok) {
        var d = dp[id];
        [d.input].concat(d.refs, d.implicit).forEach(function (u) { if (u && ok) ok = visit(u, seen); });
      }
      memo[id] = ok;
      return ok;
    };
    g.nodes.forEach(function (n) { same[n.id] = visit(n.id, {}); });
    return same;
  }

  /* ---- The Python code of a graph of Zeal blocks --------------------------------------------
     Blocks whose registry entry says `zeal.runtime: "python"` run in Zeal's
     Python runtime; their code is Python, written here exactly as Zeal writes
     it (zeal/graph.py to_python(): the same text, tested in Zeal's
     tests/js/offline.spec.js). Arguments are R literals on the wire; they
     are read (never evaluated) and written as Python literals. */

  function RLitError(msg) { this.message = msg; }
  // R literal -> tagged value: string, true/false/null, {i: int}, {f: float}, {sym}, {fn, items: [[name, v]]}
  function readR(code) {
    if (code === null || code === undefined || String(code).trim() === "") return null;
    var str = String(code);
    var i = 0;
    var ws = function () { while (i < str.length && /[ \t\r\n]/.test(str[i])) i++; };
    var peek = function () { ws(); return i < str.length ? str[i] : ""; };
    var fail = function (what) { throw new RLitError(what + " at position " + i); };
    var stringLit = function () {
      var q = str[i];
      var j = i + 1;
      var body = "";
      while (j < str.length) {
        var ch = str[j];
        if (ch === "\\") { body += str.slice(j, j + 2); j += 2; continue; }
        if (ch === q) break;
        body += ch;
        j++;
      }
      if (j >= str.length) fail("unterminated string");
      i = j + 1;
      body = body.replace(/\\'/g, "'").replace(/\\`/g, "`");
      if (q === "'") body = body.replace(/"/g, '\\"');
      try { return JSON.parse('"' + body + '"'); } catch (e) { fail("unsupported escape in string"); }
      return null;
    };
    var backtick = function () {
      var j = i + 1;
      var out = "";
      while (j < str.length && str[j] !== "`") {
        if (str[j] === "\\" && j + 1 < str.length) { out += str[j + 1]; j += 2; continue; }
        out += str[j];
        j++;
      }
      if (j >= str.length) fail("unterminated backtick name");
      i = j + 1;
      return { sym: out };
    };
    var NUM = /^-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?L?/;
    var IDENT = /^(?:[A-Za-z]|\.[A-Za-z._])[A-Za-z0-9._]*|^\./;
    var value = function () {
      var ch = peek();
      if (!ch) fail("missing value");
      if (ch === '"' || ch === "'") return stringLit();
      if (ch === "`") return backtick();
      var rest = str.slice(i);
      var m = NUM.exec(rest);
      if (m && (/[0-9.\-]/.test(ch))) {
        var idm = IDENT.exec(rest);
        if (!(ch === "." && idm && !/[0-9]/.test(m[0].charAt(1)))) {
          i += m[0].length;
          var t = m[0];
          if (/L$/.test(t)) return { i: parseInt(t.slice(0, -1), 10) };
          return /^-?\d+$/.test(t) ? { i: parseInt(t, 10) } : { f: parseFloat(t) };
        }
      }
      var id = IDENT.exec(rest);
      if (!id) fail("unexpected character");
      var word = id[0];
      i += word.length;
      if (peek() === "(") {
        if (word !== "c" && word !== "list") fail("function call " + word + "() is R code, not a literal");
        i++;
        return items(word);
      }
      if (word === "TRUE" || word === "T") return true;
      if (word === "FALSE" || word === "F") return false;
      if (word === "NULL" || word === "NA" || word === "NA_character_" || word === "NA_integer_") return null;
      if (word === "NA_real_") return { f: NaN };
      if (word === "Inf") return { f: Infinity };
      return { sym: word };
    };
    var items = function (fn) {
      var out = [];
      if (peek() === ")") { i++; return { fn: fn, items: out }; }
      for (;;) {
        var name = "";
        var save = i;
        ws();
        var ch = peek();
        var cand = null;
        if (ch === "`") cand = backtick().sym;
        else if (ch === '"') cand = stringLit();
        else {
          var m = IDENT.exec(str.slice(i));
          if (m) { cand = m[0]; i += m[0].length; }
        }
        if (cand !== null && peek() === "=" && str.charAt(i + 1) !== "=") { i++; name = cand; } else i = save;
        out.push([name, value()]);
        ch = peek();
        if (ch === ",") { i++; continue; }
        if (ch === ")") { i++; return { fn: fn, items: out }; }
        fail("expected , or )");
      }
    };
    var v = value();
    if (peek() !== "") fail("trailing code after the literal");
    return v;
  }
  // tagged R value -> plain (Python's to_python()): vectors as lists, all-named ones as [[k, v]] dicts
  function plainR(v) {
    if (v && v.sym !== undefined) return v.sym;
    if (v && v.items) {
      var vals = v.items.map(function (p) { return plainR(p[1]); });
      var names = v.items.map(function (p) { return p[0]; });
      if (names.length && names.every(Boolean)) {
        var keys = [];
        var at = {};
        names.forEach(function (k, j) { if (!(k in at)) { at[k] = keys.length; keys.push([k, vals[j]]); } else keys[at[k]][1] = vals[j]; });
        return { dict: keys };
      }
      return vals;
    }
    return v;
  }
  // Python's repr() of a float
  function pyFloat(x) {
    if (x !== x) return 'float("nan")';
    if (x === Infinity) return 'float("inf")';
    if (x === -Infinity) return '-float("inf")';
    if (x === 0) return Object.is(x, -0) ? "-0.0" : "0.0";
    var m = /^(-?)(\d)(?:\.(\d+))?e([+-]\d+)$/.exec(x.toExponential());
    var sign = m[1];
    var digits = m[2] + (m[3] || "");
    var e = parseInt(m[4], 10);
    if (e >= -4 && e < 16) {
      var s;
      if (e >= digits.length - 1) s = digits + "0".repeat(e - digits.length + 1) + ".0";
      else if (e >= 0) s = digits.slice(0, e + 1) + "." + digits.slice(e + 1);
      else s = "0." + "0".repeat(-e - 1) + digits;
      return sign + s;
    }
    var mant = digits.length > 1 ? digits[0] + "." + digits.slice(1) : digits;
    var ex = Math.abs(e) < 10 ? "0" + Math.abs(e) : String(Math.abs(e));
    return sign + mant + "e" + (e < 0 ? "-" : "+") + ex;
  }
  function pyLiteral(v) {
    if (v === null || v === undefined) return "None";
    if (v === true) return "True";
    if (v === false) return "False";
    if (typeof v === "string") return JSON.stringify(v);
    if (v.i !== undefined) return String(v.i);
    if (v.f !== undefined) return pyFloat(v.f);
    if (v.dict) return "{" + v.dict.map(function (p) { return JSON.stringify(p[0]) + ": " + pyLiteral(p[1]); }).join(", ") + "}";
    if (Array.isArray(v)) return "[" + v.map(pyLiteral).join(", ") + "]";
    throw new RLitError("cannot write as Python");
  }
  function pyLen(s) { return Array.from(s).length; }
  // zeal/graph.py match_args(): names first, then unnamed arguments in order of the free formals
  function pyMatch(n, formals) {
    var out = {};
    var args = arr(n.args);
    args.forEach(function (a) { if (a.name) out[a.name] = a; });
    var free = formals.filter(function (f) { return !(f in out) && f !== "..."; });
    if (n.input && free.length) free = free.slice(1);
    var unnamed = args.filter(function (a) { return !a.name; });
    if (unnamed.length > free.length) return null;
    unnamed.forEach(function (a, k) { out[free[k]] = a; });
    return out;
  }
  // zeal/graph.py topo_order(): each step, the ready node first by (order, id)
  function pyOrder(g, byId) {
    var pending = {};
    g.nodes.forEach(function (n) {
      var d = [];
      if (n.input) d.push(n.input);
      arr(n.args).forEach(function (a) { if (a.ref) d.push(a.ref); });
      pending[n.id] = d.filter(function (x) { return byId[x]; });
    });
    var key = function (id) { var o = byId[id].order; return [typeof o === "number" ? o : 0, id]; };
    var cmp = function (a, b) { var x = key(a), y = key(b); return x[0] - y[0] || (x[1] < y[1] ? -1 : x[1] > y[1] ? 1 : 0); };
    var done = {};
    var order = [];
    for (;;) {
      var ready = Object.keys(pending).filter(function (id) { return !done[id] && pending[id].every(function (d) { return done[d]; }); }).sort(cmp);
      if (!ready.length) break;
      order.push(ready[0]);
      done[ready[0]] = true;
    }
    return order;
  }
  function isPython(g, registry) {
    if (!registry) return false;
    return arr(g.nodes).some(function (n) { var b = n.type === "call" && registry[n.fn]; return !!(b && b.zeal && b.zeal.runtime === "python"); });
  }
  function compilePython(g, registry) {
    var byId = {};
    g.nodes.forEach(function (n) { byId[n.id] = n; });
    var zb = function (fn) { var b = registry[fn]; return b && b.zeal && b.zeal.runtime === "python" ? b : null; };
    var order = pyOrder(g, byId);
    var consumers = {};
    order.forEach(function (id) { var n = byId[id]; if (n.input && byId[n.input]) (consumers[n.input] = consumers[n.input] || []).push(id); });
    var refd = {};
    g.nodes.forEach(function (n) { arr(n.args).forEach(function (a) { if (a.ref) refd[a.ref] = true; }); });
    var continues = function (id) {
      var src = byId[id].input;
      var c = consumers[src];
      return !!(src && byId[src] && byId[src].type === "call" && c && c.length === 1 && c[0] === id);
    };
    var stackEnd = function (id) {
      while (consumers[id] && consumers[id].length === 1 && continues(consumers[id][0])) id = consumers[id][0];
      return id;
    };
    var used = { adam: true };
    var varOf = {};
    g.nodes.forEach(function (n) { if (n.type === "dataset") { used[n.dataset] = true; varOf[n.id] = n.dataset; } });
    order.forEach(function (id) {
      var n = byId[id];
      if (n.type === "dataset") return;
      if (continues(id)) { varOf[id] = varOf[n.input]; return; }
      var end = byId[stackEnd(id)];
      var spec = zb(end.fn);
      var base = end.name || (spec && spec.hint) || "x_" + id;
      var name = base;
      var k = 2;
      while (used[name]) { name = base + "_" + k; k++; }
      used[name] = true;
      varOf[id] = name;
    });
    var datasets = {};
    g.nodes.forEach(function (n) { if (n.type === "dataset") datasets[n.dataset] = true; });
    var lines = [
      "# Zeal: " + (g.title || "canvas"),
      "# The datasets (" + Object.keys(datasets).sort().join(", ") + ") come from the runtime, e.g. zeal.fixtures.read_sdtm().",
      "from zeal import adam", ""
    ];
    var snap = {};
    var refVar = function (id) { return snap[id] || varOf[id] || id; };
    order.forEach(function (id) {
      var n = byId[id];
      if (n.type === "dataset") return;
      if (n.type === "expr" || n.type === "code") { lines.push("# needs R (not translated): " + String(n.code || "").split("\n")[0]); return; }
      var target = varOf[id];
      if (n.note) lines.push("# " + n.note);
      var b = zb(n.fn);
      if (n.off) {
        lines.push("# skipped: " + n.fn + "()");
        if (n.input && varOf[n.input] !== undefined && varOf[n.input] !== target) lines.push(target + " = " + refVar(n.input));
        return;
      }
      if (!b) { lines.push("# needs R: " + n.fn + "() has no Zeal implementation yet"); return; }
      var formals = arr(b.formals);
      var parts = [];
      if (n.input && varOf[n.input] !== undefined) parts.push(refVar(n.input));
      var m = pyMatch(n, formals) || {};
      formals.forEach(function (f) {
        var a = m[f];
        if (!a) return;
        if (a.ref) { parts.push(f + "=" + refVar(a.ref)); return; }
        if (a.ref === null && a.value === undefined) { parts.push(f + "=None  # not connected"); return; }
        try { parts.push(f + "=" + pyLiteral(plainR(readR(a.value)))); } catch (e) {
          if (!(e instanceof RLitError)) throw e;
          parts.push(f + "=None  # R code: " + JSON.stringify(a.value === undefined ? null : a.value));
        }
      });
      var call = n.fn + "(" + parts.join(", ") + ")";
      var comment = parts.some(function (p) { return p.indexOf("#") >= 0; });
      if (pyLen(target) + pyLen(call) + 3 <= 100 && !comment) lines.push(target + " = " + call);
      else lines.push(target + " = " + n.fn + "(\n    " + parts.join(",\n    ") + "\n)");
      if (refd[id] && stackEnd(id) !== id) { snap[id] = target + "_" + id; lines.push(snap[id] + " = " + target); }
    });
    return lines.join("\n").replace(/\s+$/, "") + "\n";  // Python's rstrip()
  }

  /* ---- The R code of a graph (as compile() writes it) ------------------------------ */

  function topo(g, dp) {
    var ids = g.nodes.map(function (n) { return n.id; });
    var ord = {};
    g.nodes.forEach(function (n, i) { ord[n.id] = typeof n.order === "number" ? n.order : 1e6 + i; });
    var done = {};
    var out = [];
    var left = ids.slice();
    while (left.length) {
      var ready = left.filter(function (id) {
        var d = dp[id];
        return [d.input].concat(d.refs, d.implicit).every(function (u) { return !u || done[u]; });
      });
      if (!ready.length) break;
      ready.sort(function (a, b) { return ord[a] - ord[b]; });
      out.push(ready[0]);
      done[ready[0]] = true;
      left.splice(left.indexOf(ready[0]), 1);
    }
    return out.concat(left);
  }
  function autoName(n, byId) {
    var seen = {};
    while (n && n.input && byId[n.input] && !seen[n.input]) { seen[n.input] = true; n = byId[n.input]; }
    if (!n) return "x";
    if (n.type === "dataset") return String(n.dataset || "x").toLowerCase();
    var fn = String(n.fn || "").replace(/^.*::/, "");
    return { basic_table: "lyt", build_table: "tbl", as_listing: "lst", ggplot: "plot", c: "values" }[fn] || (fn ? fn.replace(/[^A-Za-z0-9_.]/g, "_") : "x");
  }
  var RESERVED = /^(if|else|repeat|while|function|for|next|break|TRUE|FALSE|NULL|Inf|NaN|NA|NA_integer_|NA_real_|NA_character_|in)$/;
  function argName(nm) {
    if (!nm || nm === "...") return nm;
    return /^([A-Za-z]|\.(?![0-9]))[\w.]*$/.test(nm) && !RESERVED.test(nm) ? nm : "`" + nm.replace(/`/g, "\\`") + "`";
  }
  // fn(args) on one line when it fits, else one argument per line
  function callText(n, varOf, width, indent) {
    var args = arr(n.args).map(function (a) {
      var v = a.ref ? varOf(a.ref) : a.value === undefined || a.value === null ? "" : String(a.value);
      return (a.name ? argName(a.name) + " = " : "") + v;
    });
    var one = n.fn + "(" + args.join(", ") + ")";
    if (one.length + indent <= width && one.indexOf("\n") < 0) return one;
    return n.fn + "(\n" + args.map(function (x) { return "  " + x.split("\n").join("\n  "); }).join(",\n") + "\n)";
  }
  // opts.registry (fn -> block): graphs of Zeal blocks (zeal.runtime "python") are written in Python
  function compile(g, packages, opts) {
    if (opts && isPython(g, opts.registry)) return compilePython(g, opts.registry);
    var byId = {};
    g.nodes.forEach(function (n) { byId[n.id] = n; });
    var dp = deps(g);
    var order = topo(g, dp);
    var consumers = {};
    Object.keys(dp).forEach(function (id) {
      var d = dp[id];
      if (d.input) (consumers[d.input] = consumers[d.input] || []).push([id, "pipe"]);
      d.refs.forEach(function (r) { (consumers[r] = consumers[r] || []).push([id, "ref"]); });
      d.implicit.forEach(function (r) { (consumers[r] = consumers[r] || []).push([id, "implicit"]); });
    });
    var continues = function (id) {
      var n = byId[id];
      var x = n.input;
      if (!x || !byId[x] || byId[x].type === "dataset") return false;
      if (byId[x].type === "code" || n.type === "code") return false;
      if (byId[x].name) return false;
      var c = consumers[x] || [];
      return c.length === 1 && c[0][0] === id && c[0][1] === "pipe" && g.result !== x;
    };
    var chainOf = {};
    var chains = [];
    order.forEach(function (id) {
      if (continues(id) && chainOf[byId[id].input] !== undefined) {
        var k = chainOf[byId[id].input];
        chains[k].push(id);
        chainOf[id] = k;
      } else {
        chainOf[id] = chains.length;
        chains.push([id]);
      }
    });
    var taken = {};
    g.nodes.forEach(function (n) { defines(n).forEach(function (v) { taken[v] = true; }); if (n.dataset) taken[n.dataset] = true; });
    var vars = chains.map(function (members) {
      var first = byId[members[0]];
      if (first.type === "dataset") return first.dataset;
      if (first.type === "code") return "";
      for (var i = members.length - 1; i >= 0; i--) if (byId[members[i]].name) return byId[members[i]].name;
      var base = autoName(first, byId);
      var v = base;
      var k = 1;
      while (taken[v]) { k++; v = base + "_" + k; }
      taken[v] = true;
      return v;
    });
    var varOf = function (id) { return vars[chainOf[id]] || id; };
    var statements = [];
    chains.forEach(function (members, k) {
      var first = byId[members[0]];
      if (first.type === "dataset") return;
      var notes = members.map(function (m) { return byId[m].note; }).filter(Boolean);
      var comment = notes.length ? notes.map(function (t) { return "# " + t; }).join("\n") + "\n" : "";
      if (first.type === "code") { statements.push(comment + first.code); return; }
      var head = null;
      var steps = []; // [operator, code]
      members.forEach(function (m, i) {
        var n = byId[m];
        var text = n.type === "call" ? callText(n, varOf, 80, 2) : String(n.code || "");
        if (i === 0 && n.input) head = varOf(n.input);
        if (n.off && (n.input || head !== null)) return;
        if (head === null) head = text; else steps.push([n.op || "%>%", text]);
      });
      var body = head;
      var rest = steps.map(function (x) { return " " + x[0] + " " + x[1]; }).join("");
      var flat = vars[k] + " <- " + head + rest;
      if (flat.length <= 80 && flat.indexOf("\n") < 0) {
        body = head + rest;
      } else {
        steps.forEach(function (x) { body += " " + x[0] + "\n  " + x[1].split("\n").join("\n  "); });
      }
      statements.push(comment + vars[k] + " <- " + body);
    });
    var pkgs = arr(packages);
    return (pkgs.length ? pkgs.map(function (p) { return "library(" + p + ")"; }).join("\n") + "\n\n" : "") + statements.join("\n\n");
  }

  /* ---- Answers to the canvas -------------------------------------------------------------- */

  function input(full, value) {
    var ns = canvases().filter(function (x) { return full.indexOf(x) === 0; })[0];
    if (!ns) {
      listeners.forEach(function (l) { if (full.indexOf(l[0]) === 0) l[1](full.slice(l[0].length), value, full); });
      return;
    }
    use(ns);
    var name = full.slice(ns.length);
    if (name === "ready") {
      send("zeal-data", { datasets: D.datasets });
    } else if (name === "template") {
      var t = template(value);
      if (!t) return;
      S.tpl = t;
      send("zeal-graph", { graph: clone(t.graph), implicit: t.implicit || {} });
    } else if (name === "graph") {
      var g = null;
      try { g = JSON.parse(value); } catch (e) { g = null; }
      if (!g) return;
      S.graph = g;
      S.tpl = template(g.template);
      update();
    } else if (name === "deck") {
      S.deckOn = !!value;
      if (S.deckOn) sendDeck();
    } else if (name === "lang") {
      S.lang = value;
      sendLang();
    } else if (name === "selected") {
      S.selected = value || null;
      renderOutput("preview", S.selected);
    } else if (name === "code") {
      var x = {};
      try { x = JSON.parse(value) || {}; } catch (e) { /* ignore */ }
      var mode = x.mode === "add" ? "add" : "replace";
      // code the page's build read already (the tutorial's lessons start from it)
      var known = D.codes && D.codes[x.code];
      if (known) {
        var kg = clone(known.graph);
        if (x.title) kg.title = x.title;
        send("zeal-graph", { graph: kg, implicit: known.implicit || {}, mode: mode, source: "code" });
        return;
      }
      send("zeal-code-error", { mode: mode, message: "Reading code into blocks needs Zeal's host: this page reads only the code it was built with (the Tutorial's). Run python -m zeal serve and open its canvas to draw any code as blocks." });
    } else if (name === "show_code") {
      if (hooks.showCode) hooks.showCode(fullCode());
    }
  }

  function nodeById(g, id) { return g.nodes.filter(function (n) { return n.id === id; })[0] || null; }
  function resultOf(g, st) {
    if (g.result && nodeById(g, g.result)) return g.result;
    var named = g.nodes.filter(function (n) { return n.name === "result"; });
    if (named.length) return named[named.length - 1].id;
    return st && st.result && nodeById(g, st.result) ? st.result : (g.nodes.length ? g.nodes[g.nodes.length - 1].id : null);
  }
  function isNative(g) {
    var fns = g.nodes.map(function (n) { return String(n.fn || "").replace(/^.*::/, ""); });
    var text = g.nodes.map(function (n) { return (n.code || "") + " " + arr(n.args).map(function (a) { return a.value || ""; }).join(" "); }).join(" ");
    var cards = fns.some(function (f) { return /^(ard_|bind_ard|sort_ard|filter_ard)/.test(f); }) || /\bard_\w+\(/.test(text);
    var tern = fns.some(function (f) { return /^(basic_table|build_table|split_cols_by|analyze_vars)$/.test(f); });
    return cards && !tern;
  }
  function pristine(g, tpl, same) {
    return !!tpl && g.nodes.length === tpl.graph.nodes.length && g.nodes.every(function (n) { return same[n.id]; });
  }

  function update() {
    var g = S.graph;
    var tpl = S.tpl;
    var same = unchanged(g, tpl);
    var pre = tpl ? tpl.status : { nodes: {} };
    var nodes = {};
    var dsStatus = D.datasetStatus || {};
    g.nodes.forEach(function (n) {
      if (same[n.id] && pre.nodes[n.id]) { nodes[n.id] = pre.nodes[n.id]; return; }
      if (n.type === "dataset") {
        nodes[n.id] = dsStatus[n.dataset] || { state: "error", error: "The dataset " + n.dataset + " is not in this page." };
        return;
      }
      nodes[n.id] = { state: "offline", error: "changed here: not run in this page (Zeal's host runs it: python -m zeal serve)" };
    });
    S.pristine = pristine(g, tpl, same);
    S.same = same;
    var app = root.zealCanvas && root.zealCanvas.apps && root.zealCanvas.apps[NS];
    S.python = isPython(g, app ? app.reg : null);
    var code = S.pristine ? pre.code : compile(g, g.packages, { registry: app ? app.reg : null });
    S.status = { rev: g.rev || 0, nodes: nodes, result: resultOf(g, pre), code: code, native: S.pristine ? !!pre.native : isNative(g) };
    var msg = clone(S.status);
    if (!S.sentSchemas) { msg.schemas = D.schemas || {}; S.sentSchemas = true; }
    send("zeal-status", msg);
    renderOutput("result", S.status.result);
    if (S.selected) renderOutput("preview", S.selected);
    if (S.deckOn) sendDeck();
    sendLang();
  }

  function canvasCode() {
    var g = S.graph;
    if (!g) return "";
    return "# Zeal canvas: " + (g.template ? g.template + " \u00b7 " : "") + (g.title || "Untitled canvas") + "\n" +
      "# The datasets (ADSL, ADAE, ...) come from the study: Zeal's host (python -m zeal serve) gives the code that loads them.\n\n" +
      (S.status ? S.status.code : "");
  }
  function fullCode() {
    return "library(zeal)\n\n# the app's datasets, as in the app\nbk <- load_data(cache_global = TRUE)\n\n" + canvasCode();
  }
  // R v2.0 and SAS: those of the template as it was built; a changed canvas says so
  function deckCards() {
    var tpl = S.tpl;
    var cards = tpl && tpl.deck ? clone(tpl.deck) : [];
    var changed = !S.pristine;
    var nat = S.status && S.status.native;
    var own = nat ? "r2" : "r1";
    var note = function (lang) {
      return lang === "sas"
        ? "/* Of the template as it was: the canvas has changed, and translating it needs Zeal's host (python -m zeal serve). */\n\n"
        : "# Of the template as it was: the canvas has changed, and translating it needs Zeal's host (python -m zeal serve).\n\n";
    };
    if (!cards.length) {
      cards = [
        { id: "r1", code: "" }, { id: "r2", code: "# Translating this canvas to {cards} + {gtsummary} needs Zeal's host: open it there (python -m zeal serve).\n" },
        { id: "sas", code: "/* Translating this canvas to SAS needs Zeal's host: open it there (python -m zeal serve). */\n" }
      ];
    }
    cards.forEach(function (c) {
      // Zeal's own graphs run in Python: this page writes their Python again, as the host does
      if (c.id === own || (c.id === "python" && S.python && !S.pristine)) c.code = c.id === "python" ? S.status.code : canvasCode();
      else if (changed && tpl && tpl.deck && !(nat && c.id === "r1")) c.code = note(c.id === "sas" ? "sas" : "r") + c.code;
    });
    return cards;
  }
  function sendDeck() {
    if (!S.graph) return;
    send("zeal-deck", { rev: S.status ? S.status.rev : 0, native: !!(S.status && S.status.native), cards: deckCards() });
  }
  function sendLang() {
    if (!S.graph || !S.status) return;
    var cards = deckCards();
    var code = function (id) { var c = cards.filter(function (x) { return x.id === id; })[0]; return c ? c.code : ""; };
    if (S.lang === "sas") send("zeal-sas", { rev: S.status.rev, code: code("sas") });
    if (S.lang === "ard") {
      send("zeal-ard", { rev: S.status.rev, code: code("r2"), todo: 0, tables: [] });
      renderArd();
    }
  }

  /* ---- Outputs: the result, the selected block, the ARD ---------------------------------- */

  function el(id) { return doc.getElementById(NS + id); }
  function message(title, text, cls) {
    return '<div class="bk-message ' + (cls || "") + '"><strong>' + esc(title) + "</strong><p>" + esc(text) + "</p></div>";
  }
  // the four outputs written with {cards}: computed here, on the page's data
  function liveArd(tplId) {
    return hooks.liveOutput && D.ard && D.ard.indexOf(tplId) >= 0 ? hooks.liveOutput(tplId) : null;
  }
  function renderOutput(where, id) {
    var box = el(where);
    if (!box || !S.graph) return;
    if (!id) { box.innerHTML = '<div class="bk-empty">' + (where === "result" ? "Nothing to show yet: add blocks, or start from a template." : "Select a block to see what it produces.") + "</div>"; return; }
    var st = S.status.nodes[id] || {};
    var g = S.graph;
    var isResult = id === S.status.result;
    // the four outputs written with {cards}: computed here, whatever the build could run
    if (isResult && S.pristine) {
      var now = liveArd(g.template);
      if (now) { box.innerHTML = ""; box.appendChild(now); return; }
    }
    if (st.state === "offline") {
      box.innerHTML = message(S.same && S.same[id] ? "Not run in this page" : "Changed here", S.same && S.same[id]
        ? "The page was built where this block's package is not installed. Zeal's host computes it (python -m zeal serve); the code is in the Code tab."
        : "Running changed blocks needs Zeal's host: open the canvas there (python -m zeal serve). The code of your changes is in the Code tab.", "bk-message-blocked");
      return;
    }
    if (st.state === "error" || st.state === "missing") { box.innerHTML = message("This block has a problem", st.error || ""); return; }
    // the result of the template, computed when the page was built (or here, for the {cards} outputs)
    if (isResult && S.pristine) {
      var live = liveArd(g.template);
      if (live) { box.innerHTML = ""; box.appendChild(live); return; }
      // the result the build made (the TLG Catalog's page shows the same)
      var r = D.tlg && D.tlg[g.template];
      if (r && r.ok && r.output) {
        box.innerHTML = '<div class="bk-scroll td-result">' + r.output + "</div>";
        return;
      }
    }
    var node = nodeById(g, id);
    var info = st.kind === "data" || st.kind === "listing"
      ? (st.rows !== undefined ? Number(st.rows).toLocaleString("en-US") + " rows \u00d7 " + st.cols + " columns" : "rows")
      : st.kind === "table" ? "a table" : st.kind === "plot" ? "a plot" : st.kind === "layout" ? "a table layout" : (st.info || "a value");
    var cols = "";
    var sch = st.schema && D.schemas ? D.schemas[st.schema] : null;
    if (sch && sch.length) {
      cols = '<table class="td-cols"><thead><tr><th>Column</th><th>Label</th><th>Type</th></tr></thead><tbody>' + sch.slice(0, 120).map(function (c) {
        return "<tr><td><code>" + esc(c.n) + "</code></td><td>" + esc(c.l || "") + "</td><td>" + esc(c.t) + "</td></tr>";
      }).join("") + "</tbody></table>";
    }
    box.innerHTML = '<div class="bk-message"><strong>' + esc(node && node.type === "dataset" ? node.dataset : (node && node.name) || "This block") + " gives " + esc(info) + "</strong><p>" +
      esc(isResult ? "Its table, listing or graph is shown by Zeal's host (python -m zeal serve); this page keeps the results of the templates as they are." : "What it gave when the page was built, on the app's data.") + "</p></div>" + cols;
  }
  function renderArd() {
    var box = el("ard");
    if (!box || !S.graph) return;
    var live = S.pristine ? liveArd(S.graph.template) : null;
    if (live) { box.innerHTML = ""; box.appendChild(hooks.liveArdView ? hooks.liveArdView(S.graph.template) : live); return; }
    box.innerHTML = message("The ARD is computed on Zeal's host", S.pristine
      ? "This page computes the ARD of the four outputs written with {cards} (e.g. AET02_ARD); for this one, open it on Zeal's host (python -m zeal serve)."
      : "The canvas has changed: computing its ARD needs Zeal's host (python -m zeal serve).", "bk-message-blocked");
  }

  /* ---- Start -------------------------------------------------------------------------------- */

  function start(canvasData, h) {
    D = canvasData;
    hooks = h || {};
    // what a dataset block gives: taken from the templates' status
    D.datasetStatus = {};
    Object.keys(D.templates).forEach(function (id) {
      var t = D.templates[id];
      t.graph.nodes.forEach(function (n) {
        var st = t.status.nodes[n.id];
        if (n.type === "dataset" && st && st.state === "ok" && !D.datasetStatus[n.dataset]) D.datasetStatus[n.dataset] = st;
      });
    });
    D.ard = Object.keys(D.templates).filter(function (id) { return /_ARD$/.test(id); });
    connected = true;
    var q = queue;
    queue = [];
    var apps = root.zealCanvas && root.zealCanvas.apps;
    if (apps) Object.keys(apps).forEach(function (k) { apps[k].connected(); });
    q.forEach(function (x) { if (!/-ready$/.test(x[0]) || !canvases().some(function (n) { return x[0].indexOf(n) === 0; })) input(x[0], x[1]); });
  }
  function refresh() {
    // the page's data changed (the {cards} outputs follow it)
    Object.keys(states).forEach(function (ns) {
      use(ns);
      if (S.graph) { renderOutput("result", S.status && S.status.result); renderArd(); }
    });
  }
  // the page's other modules: their inputs (e.g. "tlg-tlg", "learn-want")
  function on(prefix, fn) { listeners.push([prefix, fn]); }

  root.ZealStandIn = { start: start, refresh: refresh, on: on, compile: compile, compilePython: compilePython, readR: readR, unchanged: unchanged, semantic: semantic };
  if (typeof module !== "undefined" && module.exports) module.exports = root.ZealStandIn;
// the global object: window in a page; globalThis under node and ES module
// loaders (bundlers, test runners), where a module's `this` is undefined
})(typeof window !== "undefined" ? window : typeof globalThis !== "undefined" ? globalThis : this);
