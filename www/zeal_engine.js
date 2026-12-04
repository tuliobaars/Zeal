/*
 * Gen 4's ARD engine, in the browser: the offline page (R/html_app.R)
 * and the app's Visualizations (drawn in the browser).
 *
 * Computes the Analysis Results Datasets (ARD) of the four outputs written
 * with {cards} + {gtsummary} (R/tlg_entries_ard.R) -- DMT01_ARD, AET01_ARD,
 * AET02_ARD, DST01_ARD -- with the definitions of {cards}: the same rows
 * (group, variable, level, context, statistic), the same statistics and the
 * same formatting (cards' round5: half away from zero). The display tables
 * are made from the ARD, as {gtsummary} does. No dependencies; runs in the
 * browser and in node (tests/testthat/test-html-app.R compares it with
 * {cards}).
 *
 * SPDX-License-Identifier: MIT
 */
(function (root) {
  "use strict";

  /* ---- Data: columns of ADSL and ADAE (R/html_app.R) ------------------------------ */

  // A column as values: numbers, or level indices with their levels
  function column(tab, name) {
    var c = tab.cols[name];
    if (!c) return null;
    return c;
  }
  function levelOf(c, i) {
    if (c.t === "n") return c.v[i];
    var k = c.v[i];
    return k < 0 ? null : c.l[k];
  }

  // The rows of ADSL kept by the filters; ADAE's rows of those subjects
  // filters: { arms: [labels] | null, sex: [..] | null, region: [..] | null, age: [min, max] | null,
  //            where: { VAR: [levels] }, range: { VAR: [min, max] } (any column of ADSL; a
  //            missing value is kept by a range only if keepNA[VAR]), keepNA: { VAR: true } }
  function subjects(src, filters) {
    var adsl = src.ADSL;
    var keep = new Array(adsl.n);
    var f = filters || {};
    var test = function (name, allowed, i) {
      if (!allowed) return true;
      var c = column(adsl, name);
      if (!c) return true;
      var v = levelOf(c, i);
      return allowed.indexOf(v) >= 0;
    };
    var age = column(adsl, "AGE");
    var where = Object.keys(f.where || {}).filter(function (k) { return f.where[k] && column(adsl, k); });
    var range = Object.keys(f.range || {}).filter(function (k) { return f.range[k] && column(adsl, k); });
    var na = f.keepNA || {};
    for (var i = 0; i < adsl.n; i++) {
      var ok = test("ARM", f.arms, i) && test("SEX", f.sex, i) && test("REGION1", f.region, i);
      if (ok && f.age && age) {
        var a = age.v[i];
        ok = a !== null && a >= f.age[0] && a <= f.age[1];
      }
      for (var w = 0; ok && w < where.length; w++) {
        var lv = levelOf(column(adsl, where[w]), i);
        ok = lv === null ? !!na[where[w]] : f.where[where[w]].indexOf(lv) >= 0;
      }
      for (var r = 0; ok && r < range.length; r++) {
        var x = column(adsl, range[r]).v[i];
        ok = x === null || x === undefined ? !!na[range[r]] : x >= f.range[range[r]][0] && x <= f.range[range[r]][1];
      }
      keep[i] = ok;
    }
    return keep;
  }

  // A data frame (plain object of arrays, level values) of some rows
  function frame(tab, vars, rows) {
    var out = { n: rows.length };
    vars.forEach(function (v) {
      var c = column(tab, v);
      var x = new Array(rows.length);
      for (var j = 0; j < rows.length; j++) x[j] = c ? levelOf(c, rows[j]) : null;
      out[v] = x;
      out["." + v] = c; // the column's coding: levels, type, label
    });
    return out;
  }
  function which(mask) {
    var out = [];
    for (var i = 0; i < mask.length; i++) if (mask[i]) out.push(i);
    return out;
  }
  function subset(df, keep) {
    var rows = [];
    for (var i = 0; i < df.n; i++) if (keep(i)) rows.push(i);
    var out = { n: rows.length };
    Object.keys(df).forEach(function (k) {
      if (k === "n") return;
      if (k.charAt(0) === ".") { out[k] = df[k]; return; }
      out[k] = rows.map(function (r) { return df[k][r]; });
    });
    return out;
  }

  // The levels {cards} uses: a factor's levels (all of them), else the
  // values seen, in R's order (the order of the levels sent by R)
  function levels(df, v) {
    var c = df["." + v];
    if (c && c.t === "f") return c.l.slice();
    var seen = {};
    df[v].forEach(function (x) { if (x !== null && x !== undefined) seen[x] = true; });
    if (c && c.l) return c.l.filter(function (l) { return seen[l]; });
    return Object.keys(seen).sort();
  }

  /* ---- Statistics, as R computes them -------------------------------------------- */

  function nonmissing(x) { return x.filter(function (v) { return v !== null && v !== undefined && !(typeof v === "number" && isNaN(v)); }); }
  // mean(): R sums in long double, then corrects by the mean deviation
  function mean(x) {
    if (!x.length) return NaN;
    var s = 0;
    for (var i = 0; i < x.length; i++) s += x[i];
    s /= x.length;
    var t = 0;
    for (var j = 0; j < x.length; j++) t += x[j] - s;
    return s + t / x.length;
  }
  function sd(x) {
    if (x.length < 2) return NaN;
    var m = mean(x);
    var s = 0;
    for (var i = 0; i < x.length; i++) s += (x[i] - m) * (x[i] - m);
    return Math.sqrt(s / (x.length - 1));
  }
  function median(x) {
    if (!x.length) return NaN;
    var s = x.slice().sort(function (a, b) { return a - b; });
    var h = Math.floor(s.length / 2);
    return s.length % 2 ? s[h] : (s[h - 1] + s[h]) / 2;
  }
  // (no values: NA, as in {cards})
  function min(x) { return x.length ? Math.min.apply(null, x) : NaN; }
  function max(x) { return x.length ? Math.max.apply(null, x) : NaN; }
  function sum(x) { var s = 0; for (var i = 0; i < x.length; i++) s += x[i]; return s; }

  // cards' round5(): half away from zero
  function round5(x, digits) {
    var p = Math.pow(10, digits);
    var z = Math.abs(x) * p;
    z = Math.trunc(z + 0.5 + Math.sqrt(2.220446049250313e-16));
    return (z / p) * (x < 0 ? -1 : 1);
  }
  // cards' default formats: counts without decimals, % (x 100) and the
  // other statistics with one
  function fmt(stat, value, digits) {
    if (value === null || value === undefined || (typeof value === "number" && isNaN(value))) return "NA";
    if (value === Infinity) return "Inf";
    if (value === -Infinity) return "-Inf";
    var d = digits !== undefined ? digits : /^(n|N|N_obs|N_miss|N_nonmiss|n_cum|N_cum)$/.test(stat) ? 0 : 1;
    var v = stat === "p" ? value * 100 : value;
    return round5(v, d).toFixed(d);
  }

  /* ---- ARD rows ------------------------------------------------------------------------------- */

  var LABELS = { n: "n", N: "N", p: "%", mean: "Mean", sd: "SD", median: "Median", min: "Min", max: "Max", sum: "Sum" };
  function row(groups, variable, level, context, stat, value, label, digits) {
    return {
      groups: groups || [], variable: variable, level: level === undefined ? null : level, context: context,
      stat_name: stat, stat_label: label || LABELS[stat] || stat, stat: value, stat_fmt: fmt(stat, value, digits)
    };
  }
  // each by group (its rows), then all together (.overall): [groups, rows]
  function byGroups(df, by, overall, byLevels) {
    var out = [];
    if (by) {
      (byLevels || levels(df, by)).forEach(function (lv) {
        var rows = [];
        for (var i = 0; i < df.n; i++) if (df[by][i] === lv) rows.push(i);
        out.push([[[by, lv]], rows]);
      });
    }
    if (!by || overall) {
      var all = [];
      for (var j = 0; j < df.n; j++) all.push(j);
      out.push([[], all]);
    }
    return out;
  }
  function pick(x, rows) { return rows.map(function (r) { return x[r]; }); }
  // the number of rows of a data frame in a group ([[variable, level], ...])
  function rowsIn(df, groups) {
    var n = 0;
    for (var i = 0; i < df.n; i++) {
      var ok = true;
      for (var k = 0; k < groups.length && ok; k++) ok = df[groups[k][0]][i] === groups[k][1];
      if (ok) n++;
    }
    return n;
  }

  // ard_summary(): statistics of numbers
  function ardSummary(df, vars, by, overall, stats, opts) {
    var out = [];
    var o = opts || {};
    byGroups(df, by, overall).forEach(function (g) {
      vars.forEach(function (v) {
        var x = nonmissing(pick(df[v], g[1]));
        // R keeps integers integer: min, max, sum, the median of an odd count
        // ({cards} then shows no decimals)
        var c = df["." + v];
        var int = !!(c && c.i) || o.integer === true;
        var isInt = { N: true, min: int, max: int, sum: int, median: int && x.length % 2 === 1 };
        var fns = { N: function () { return x.length; }, mean: function () { return mean(x); }, sd: function () { return sd(x); },
          median: function () { return median(x); }, min: function () { return min(x); }, max: function () { return max(x); }, sum: function () { return sum(x); } };
        stats.forEach(function (s) {
          var d = o.digits && o.digits[s] !== undefined ? o.digits[s] : isInt[s] ? 0 : undefined;
          out.push(row(g[0], v, null, "summary", s, fns[s](), o.labels && o.labels[s], d));
        });
      });
    });
    return out;
  }
  // ard_tabulate(): n, N, % of each level; N the non-missing values (or the
  // rows of `denominator`, by group)
  function ardTabulate(df, vars, by, overall, denominator) {
    var out = [];
    byGroups(df, by, overall).forEach(function (g) {
      vars.forEach(function (v) {
        var x = pick(df[v], g[1]);
        var N = denominator ? rowsIn(denominator, g[0]) : nonmissing(x).length;
        levels(df, v).forEach(function (lv) {
          var n = 0;
          for (var i = 0; i < x.length; i++) if (x[i] === lv) n++;
          out.push(row(g[0], v, lv, "tabulate", "n", n));
          out.push(row(g[0], v, lv, "tabulate", "N", N));
          out.push(row(g[0], v, lv, "tabulate", "p", n / N));
        });
      });
    });
    return out;
  }
  // ard_tabulate_value(): n, N, % of one value (TRUE)
  function ardTabulateValue(df, vars, by, overall, value) {
    var out = [];
    byGroups(df, by, overall).forEach(function (g) {
      vars.forEach(function (v) {
        var x = nonmissing(pick(df[v], g[1]));
        var n = x.filter(function (y) { return y === value; }).length;
        out.push(row(g[0], v, value, "tabulate_value", "n", n));
        out.push(row(g[0], v, value, "tabulate_value", "N", x.length));
        out.push(row(g[0], v, value, "tabulate_value", "p", n / x.length));
      });
    });
    return out;
  }
  function totalN(df) { return [row([], "..ard_total_n..", null, "total_n", "N", df.n)]; }
  function attributes(df, vars) {
    var out = [];
    vars.forEach(function (v) {
      var c = df["." + v];
      out.push({ groups: [], variable: v, level: null, context: "attributes", stat_name: "label", stat_label: "Variable Label", stat: null, stat_fmt: (c && c.label) || v });
    });
    return out;
  }

  // ard_stack_hierarchical(): patients with at least one record, in all
  // (over_variables) and at each level of the hierarchy; N: the rows of the
  // denominator (by group); observed combinations only
  function ardHierarchical(data, vars, by, id, denominator, overall) {
    var out = [];
    // the by variable's counts (by_stats), N: the denominator's rows
    var dN = denominator.n;
    levels(denominator, by).forEach(function (lv) {
      var n = denominator[by].filter(function (x) { return x === lv; }).length;
      out.push(row([], by, lv, "tabulate", "n", n));
      out.push(row([], by, lv, "tabulate", "N", dN));
      out.push(row([], by, lv, "tabulate", "p", n / dN));
    });
    var combos = {};
    for (var i = 0; i < data.n; i++) {
      var a = data[vars[0]][i];
      var b = data[vars[1]][i];
      if (a === null || b === null) continue;
      combos[a] = combos[a] || [];
      if (combos[a].indexOf(b) < 0) combos[a].push(b);
    }
    // the groups: the by levels of the denominator
    byGroups(data, by, overall, levels(denominator, by)).forEach(function (g) {
      var N = rowsIn(denominator, g[0]);
      var rows = g[1];
      var distinct = function (sel) {
        var seen = {};
        var k = 0;
        sel.forEach(function (r) { var s = data[id][r]; if (!seen[s]) { seen[s] = true; k++; } });
        return k;
      };
      var add = function (groups, variable, level, n) {
        out.push(row(groups, variable, level, "hierarchical", "n", n));
        out.push(row(groups, variable, level, "hierarchical", "N", N));
        out.push(row(groups, variable, level, "hierarchical", "p", n / N));
      };
      add(g[0], "..ard_hierarchical_overall..", true, distinct(rows));
      // every combination seen in the data (level 1; level 1 and 2), in
      // every group, with 0 where the group has none (as {cards})
      var l1 = {};
      rows.forEach(function (r) { var a = data[vars[0]][r]; (l1[a] = l1[a] || []).push(r); });
      Object.keys(combos).forEach(function (a) {
        var inA = l1[a] || [];
        add(g[0], vars[0], a, distinct(inA));
        var l2 = {};
        inA.forEach(function (r) { var b = data[vars[1]][r]; (l2[b] = l2[b] || []).push(r); });
        combos[a].forEach(function (b) {
          add(g[0].concat([[vars[0], a]]), vars[1], b, distinct(l2[b] || []));
        });
      });
    });
    return out;
  }
  // ard_tabulate_rows(): the number of rows, in all and per strata
  function ardRows(df, by, overall, strata) {
    var out = [];
    byGroups(df, by, overall).forEach(function (g) {
      if (!strata) {
        out.push(row(g[0], "..row_count..", true, "tabulate_value", "n", g[1].length));
        return;
      }
      // the strata seen in the group, in the order of their levels
      var count = {};
      g[1].forEach(function (r) { var v = df[strata][r]; if (v !== null) count[v] = (count[v] || 0) + 1; });
      // every stratum seen in the data, in every group (0: none; as {cards})
      df[strata].forEach(function (v) { if (v !== null && !(v in count)) count[v] = 0; });
      var c = df["." + strata];
      var seen = c && c.l ? c.l.filter(function (l) { return l in count; }) : Object.keys(count).sort();
      seen.forEach(function (lv) {
        out.push(row(g[0].concat([[strata, lv]]), "..row_count..", true, "tabulate_value", "n", count[lv]));
      });
    });
    return out;
  }

  /* ---- The outputs --------------------------------------------------------------------------- */

  var DMT01_NUM = ["AGE", "BMRKR1"];
  var DMT01_CAT = ["AGEGR1", "SEX", "ETHNIC", "RACE", "COUNTRY", "BMRKR2"];
  var AET01_FLAGS = ["FATAL", "SER", "SERWD", "SERDSM", "RELSER", "WD", "DSM", "REL", "RELWD", "RELDSM", "SEV"];
  var MODIFIED = ["DRUG INTERRUPTED", "DOSE INCREASED", "DOSE REDUCED"];

  // The data of a source after the filters: adsl (all subjects kept) and
  // adae (their records)
  function prepare(src, filters) {
    var keep = subjects(src, filters);
    var adslRows = which(keep);
    var adsl = frame(src.ADSL, ["USUBJID_", "ARM", "ACTARM", "SAFFL", "AGE", "AGEGR1", "SEX", "ETHNIC", "RACE", "COUNTRY", "REGION1", "BMRKR1", "BMRKR2", "EOSSTT", "EOTSTT", "DCSREAS"], adslRows);
    adsl.USUBJID_ = adslRows.slice(); // the subject: its row of ADSL
    var aeRows = [];
    for (var i = 0; i < src.ADAE.n; i++) {
      var s = src.ADAE.subject[i];
      if (s >= 0 && keep[s]) aeRows.push(i);
    }
    var adae = frame(src.ADAE, ["ACTARM", "SAFFL", "ANL01FL", "AEBODSYS", "AEDECOD", "AESDTH", "AESER", "AEACN", "AEREL", "AESEV"], aeRows);
    adae.USUBJID_ = aeRows.map(function (r) { return src.ADAE.subject[r]; });
    return { adsl: adsl, adae: adae };
  }

  var OUTPUTS = {
    DMT01_ARD: function (d) {
      var adsl = subset(d.adsl, function (i) { return d.adsl.SAFFL[i] === "Y"; });
      var rows = [].concat(
        ardSummary(adsl, DMT01_NUM, "ACTARM", true, ["N", "mean", "sd", "median", "min", "max"]),
        ardTabulate(adsl, DMT01_CAT, "ACTARM", true),
        ardTabulate(adsl, ["ACTARM"], null, false),
        attributes(adsl, DMT01_NUM.concat(DMT01_CAT, ["ACTARM"])),
        totalN(adsl)
      );
      return { by: "ACTARM", rows: rows, data: { adsl: adsl } };
    },
    AET01_ARD: function (d) {
      var adsl = subset(d.adsl, function (i) { return d.adsl.SAFFL[i] === "Y"; });
      var adae = subset(d.adae, function (i) { return d.adae.SAFFL[i] === "Y" && d.adae.ANL01FL[i] === "Y"; });
      // per patient: the number of AEs and a flag per kind of AE
      var per = {};
      for (var i = 0; i < adae.n; i++) {
        var s = adae.USUBJID_[i];
        var p = per[s] || (per[s] = { N_AE: 0, FATAL: false, SER: false, SERWD: false, SERDSM: false, RELSER: false, WD: false, DSM: false, REL: false, RELWD: false, RELDSM: false, SEV: false });
        var ser = adae.AESER[i] === "Y";
        var rel = adae.AEREL[i] === "Y";
        var wd = adae.AEACN[i] === "DRUG WITHDRAWN";
        var dsm = MODIFIED.indexOf(adae.AEACN[i]) >= 0;
        p.N_AE++;
        p.FATAL = p.FATAL || adae.AESDTH[i] === "Y";
        p.SER = p.SER || ser;
        p.SERWD = p.SERWD || (ser && wd);
        p.SERDSM = p.SERDSM || (ser && dsm);
        p.RELSER = p.RELSER || (ser && rel);
        p.WD = p.WD || wd;
        p.DSM = p.DSM || dsm;
        p.REL = p.REL || rel;
        p.RELWD = p.RELWD || (rel && wd);
        p.RELDSM = p.RELDSM || (rel && dsm);
        p.SEV = p.SEV || adae.AESEV[i] === "SEVERE";
      }
      var flags = { n: adsl.n, ACTARM: adsl.ACTARM.slice(), ".ACTARM": adsl[".ACTARM"], ANY: [], N_AE: [] };
      AET01_FLAGS.forEach(function (f) { flags[f] = []; });
      for (var j = 0; j < adsl.n; j++) {
        var q = per[adsl.USUBJID_[j]];
        flags.ANY.push(!!q);
        flags.N_AE.push(q ? q.N_AE : 0);
        AET01_FLAGS.forEach(function (f) { flags[f].push(q ? q[f] : false); });
      }
      var rows = [].concat(
        ardTabulateValue(flags, ["ANY"], "ACTARM", true, true),
        ardSummary(flags, ["N_AE"], "ACTARM", true, ["sum"], { labels: { sum: "Number of AEs" }, digits: { sum: 0 } }),
        ardTabulateValue(flags, AET01_FLAGS, "ACTARM", true, true),
        ardTabulate(flags, ["ACTARM"], null, false),
        totalN(flags)
      );
      return { by: "ACTARM", rows: rows, data: { adsl: adsl, adae: adae } };
    },
    AET02_ARD: function (d) {
      var adsl = subset(d.adsl, function (i) { return d.adsl.SAFFL[i] === "Y"; });
      var adae = subset(d.adae, function (i) { return d.adae.SAFFL[i] === "Y" && d.adae.ANL01FL[i] === "Y"; });
      var rows = [].concat(
        ardHierarchical(adae, ["AEBODSYS", "AEDECOD"], "ACTARM", "USUBJID_", adsl, true),
        ardRows(adae, "ACTARM", true, null),
        ardRows(adae, "ACTARM", true, "AEBODSYS")
      );
      return { by: "ACTARM", rows: rows, data: { adsl: adsl, adae: adae } };
    },
    DST01_ARD: function (d) {
      var adsl = d.adsl;
      var disc = subset(adsl, function (i) { return adsl.EOSSTT[i] === "DISCONTINUED"; });
      var rows = [].concat(
        ardTabulate(adsl, ["EOSSTT", "EOTSTT"], "ARM", true),
        ardTabulate(adsl, ["ARM"], null, false),
        attributes(adsl, ["EOSSTT", "EOTSTT", "ARM"]),
        totalN(adsl),
        ardTabulate(disc, ["DCSREAS"], "ARM", true, adsl)
      );
      return { by: "ARM", rows: rows, data: { adsl: adsl } };
    }
  };

  // The ARD of an output on a source, after the filters
  function ard(id, src, filters) {
    var d = prepare(src, filters);
    var res = OUTPUTS[id](d);
    res.id = id;
    res.arms = levels(res.data.adsl, res.by).filter(function (a) { return res.data.adsl[res.by].indexOf(a) >= 0; });
    res.index = index(res.rows);
    return res;
  }

  /* ---- Reading an ARD ------------------------------------------------------------------------ */

  function key(groups, variable, level, stat) {
    return groups.map(function (g) { return g[0] + "=" + g[1]; }).sort().join("|") + "#" + variable + "#" + (level === null || level === undefined ? "" : String(level)) + "#" + stat;
  }
  function index(rows) {
    var ix = {};
    rows.forEach(function (r) { ix[key(r.groups, r.variable, r.level, r.stat_name)] = r; });
    return ix;
  }
  function get(res, groups, variable, level, stat) {
    return res.index[key(groups, variable, level, stat)] || null;
  }

  // Flat rows, as ard_flat() in R (the CSV)
  function flat(res) {
    var depth = 0;
    res.rows.forEach(function (r) { depth = Math.max(depth, r.groups.length); });
    return res.rows.map(function (r) {
      var o = {};
      for (var k = 0; k < depth; k++) {
        o["group" + (k + 1)] = r.groups[k] ? r.groups[k][0] : null;
        o["group" + (k + 1) + "_level"] = r.groups[k] ? String(r.groups[k][1]) : null;
      }
      o.variable = r.variable;
      o.variable_level = r.level === null ? null : String(r.level).replace(/^true$/, "TRUE");
      o.context = r.context;
      o.stat_name = r.stat_name;
      o.stat_label = r.stat_label;
      o.stat = typeof r.stat === "number" ? r.stat : null;
      o.stat_fmt = r.stat_fmt;
      return o;
    });
  }
  function csv(res) {
    var rows = flat(res);
    if (!rows.length) return "";
    var cols = Object.keys(rows[0]);
    var q = function (v) {
      if (v === null || v === undefined) return "";
      if (typeof v === "number") return isFinite(v) ? String(v) : (isNaN(v) ? "NaN" : (v > 0 ? "Inf" : "-Inf"));
      return '"' + String(v).replace(/"/g, '""') + '"';
    };
    return [cols.map(function (c) { return '"' + c + '"'; }).join(",")].concat(rows.map(function (r) {
      return cols.map(function (c) { return q(r[c]); }).join(",");
    })).join("\n") + "\n";
  }

  /* ---- The display tables, made from the ARD (as {gtsummary}) --------------------------------- */

  // columns: one per arm, then all patients; each cell a statistic as shown
  function columns(res) {
    var n = function (groups) {
      var r = get(res, [], res.by, groups.length ? groups[0][1] : null, "n");
      return r ? r.stat : null;
    };
    var cols = res.arms.map(function (a) { return { label: a, groups: [[res.by, a]], n: n([[res.by, a]]) }; });
    var total = get(res, [], "..ard_total_n..", null, "N");
    var h = get(res, [], "..ard_hierarchical_overall..", true, "N");
    cols.push({ label: "All Patients", groups: [], n: total ? total.stat : h ? h.stat : null, overall: true });
    return cols;
  }
  function cell(res, groups, variable, level, pattern) {
    return pattern.replace(/\{(\w+)\}/g, function (m, s) {
      var r = get(res, groups, variable, level, s);
      return r ? r.stat_fmt : "\u2014";
    });
  }
  var DMT01_LABELS = {
    AGE: "Age (yr)", AGEGR1: "Age group", SEX: "Sex", ETHNIC: "Ethnicity", RACE: "Race",
    COUNTRY: "Country", BMRKR1: "Continuous biomarker 1", BMRKR2: "Categorical biomarker 2"
  };
  var AET01_LABELS = {
    ANY: "Total number of patients with at least one AE", N_AE: "Total number of AEs",
    FATAL: "AE with fatal outcome", SER: "Serious AE", SERWD: "Serious AE leading to withdrawal from treatment",
    SERDSM: "Serious AE leading to dose modification/interruption", RELSER: "Related Serious AE",
    WD: "AE leading to withdrawal from treatment", DSM: "AE leading to dose modification/interruption",
    REL: "Related AE", RELWD: "Related AE leading to withdrawal from treatment",
    RELDSM: "Related AE leading to dose modification/interruption", SEV: "Severe AE (at greatest intensity)"
  };

  // A table: { columns, rows: [{ label, indent, kind: "head"|"stat"|"soc", cells: [..] }] }
  function display(res) {
    var cols = columns(res);
    var rows = [];
    var cells = function (variable, level, pattern) {
      return cols.map(function (c) { return cell(res, c.groups, variable, level, pattern); });
    };
    var lvls = function (variable) {
      var seen = [];
      res.rows.forEach(function (r) { if (r.variable === variable && r.context === "tabulate" && seen.indexOf(r.level) < 0) seen.push(r.level); });
      return seen;
    };
    if (res.id === "DMT01_ARD") {
      ["AGE", "AGEGR1", "SEX", "ETHNIC", "RACE", "COUNTRY", "BMRKR1", "BMRKR2"].forEach(function (v) {
        rows.push({ label: DMT01_LABELS[v], indent: 0, kind: "head", cells: cols.map(function () { return ""; }) });
        if (DMT01_NUM.indexOf(v) >= 0) {
          rows.push({ label: "N", indent: 1, kind: "stat", cells: cells(v, null, "{N}") });
          rows.push({ label: "Mean (SD)", indent: 1, kind: "stat", cells: cells(v, null, "{mean} ({sd})") });
          rows.push({ label: "Median", indent: 1, kind: "stat", cells: cells(v, null, "{median}") });
          rows.push({ label: "Min - Max", indent: 1, kind: "stat", cells: cells(v, null, "{min} - {max}") });
        } else {
          lvls(v).forEach(function (lv) { rows.push({ label: lv, indent: 1, kind: "stat", cells: cells(v, lv, "{n} ({p}%)") }); });
        }
      });
    } else if (res.id === "AET01_ARD") {
      rows.push({ label: AET01_LABELS.ANY, indent: 0, kind: "stat", cells: cells("ANY", true, "{n} ({p}%)") });
      rows.push({ label: AET01_LABELS.N_AE, indent: 0, kind: "stat", cells: cells("N_AE", null, "{sum}") });
      rows.push({ label: "Total number of patients with at least one", indent: 0, kind: "head", cells: cols.map(function () { return ""; }) });
      AET01_FLAGS.forEach(function (f) { rows.push({ label: AET01_LABELS[f], indent: 1, kind: "stat", cells: cells(f, true, "{n} ({p}%)") }); });
    } else if (res.id === "AET02_ARD") {
      var cnt = function (groups, strata) {
        return cols.map(function (c) {
          var r = get(res, c.groups.concat(strata ? [["AEBODSYS", strata]] : []), "..row_count..", true, "n");
          return r ? r.stat_fmt : "0";
        });
      };
      rows.push({ label: "Total number of patients with at least one adverse event", indent: 0, kind: "stat", cells: cells("..ard_hierarchical_overall..", true, "{n} ({p}%)") });
      rows.push({ label: "Overall total number of events", indent: 0, kind: "stat", cells: cnt([], null) });
      sortedHierarchy(res).forEach(function (s) {
        rows.push({ label: s.soc, indent: 0, kind: "soc", cells: cells("AEBODSYS", s.soc, "{n} ({p}%)") });
        rows.push({ label: "Total number of events", indent: 1, kind: "stat sub", cells: cnt([], s.soc) });
        s.pts.forEach(function (pt) {
          rows.push({
            label: pt, indent: 1, kind: "stat",
            cells: cols.map(function (c) { return cell(res, c.groups.concat([["AEBODSYS", s.soc]]), "AEDECOD", pt, "{n} ({p}%)").replace(/^\u2014$/, "0"); })
          });
        });
      });
      rows.forEach(function (r) { r.cells = r.cells.map(function (x) { return x === "\u2014" ? "0" : x.replace(/^0 \(0\.0%\)$/, "0"); }); });
    } else if (res.id === "DST01_ARD") {
      [["EOSSTT", "Study status"], ["EOTSTT", "Treatment status"], ["DCSREAS", "Reason for study discontinuation"]].forEach(function (v) {
        rows.push({ label: v[1], indent: 0, kind: "head", cells: cols.map(function () { return ""; }) });
        lvls(v[0]).forEach(function (lv) { rows.push({ label: lv, indent: 1, kind: "stat", cells: cells(v[0], lv, "{n} ({p}%)") }); });
      });
    }
    return { columns: cols, rows: rows };
  }

  // Body systems, then their terms: the most patients (all arms) first,
  // ties in alphabetical order (cards' sort_ard_hierarchical())
  function sortedHierarchy(res) {
    var socs = [];
    var nOf = function (groups, variable, level) { var r = get(res, groups, variable, level, "n"); return r ? r.stat : 0; };
    res.rows.forEach(function (r) {
      if (r.variable === "AEBODSYS" && r.context === "hierarchical" && r.stat_name === "n" && !r.groups.length) socs.push(r.level);
    });
    var byN = function (groups, variable) {
      return function (a, b) {
        var d = nOf(groups(b), variable, b) - nOf(groups(a), variable, a);
        return d !== 0 ? d : (a < b ? -1 : a > b ? 1 : 0);
      };
    };
    socs.sort(byN(function () { return []; }, "AEBODSYS"));
    return socs.map(function (soc) {
      var pts = [];
      res.rows.forEach(function (r) {
        if (r.variable === "AEDECOD" && r.stat_name === "n" && r.groups.length === 1 && r.groups[0][0] === "AEBODSYS" && r.groups[0][1] === soc) pts.push(r.level);
      });
      pts.sort(byN(function () { return [["AEBODSYS", soc]]; }, "AEDECOD"));
      return { soc: soc, pts: pts };
    });
  }

  /* ---- Kaplan-Meier (the Visualizations page) ---------------------------------------------- */

  // The Kaplan-Meier estimate of one ADTTE parameter, per arm (ARM of ADSL),
  // for the subjects kept by the filters: the steps of the curve, the
  // censored times, the median (as survival::survfit(): the first time the
  // curve is at or below 0.5; the midpoint where it stays at exactly 0.5)
  function km(src, filters, paramcd, by) {
    var tte = src.ADTTE;
    if (!tte) return null;
    by = by || "ARM";
    var keep = subjects(src, filters);
    var pc = column(tte, "PARAMCD");
    var pl = column(tte, "PARAM");
    var unit = column(tte, "AVALU");
    var byc = column(src.ADSL, by);
    var groups = {};
    var label = paramcd;
    var u = "";
    for (var i = 0; i < tte.n; i++) {
      if (levelOf(pc, i) !== paramcd) continue;
      var s = tte.subject[i];
      if (s < 0 || !keep[s]) continue;
      var t = tte.cols.AVAL.v[i];
      var c = tte.cols.CNSR.v[i];
      if (t === null || c === null || isNaN(t)) continue;
      if (pl) label = levelOf(pl, i) || label;
      if (unit) u = levelOf(unit, i) || u;
      var a = levelOf(byc, s);
      (groups[a] = groups[a] || []).push({ t: t, e: c === 0 });
    }
    var arms = (byc && byc.l ? byc.l : Object.keys(groups)).filter(function (a) { return groups[a]; });
    return {
      paramcd: paramcd, label: label, unit: u,
      arms: arms.map(function (a) { return Object.assign({ arm: a }, kmFit(groups[a])); })
    };
  }
  function kmFit(x) {
    x = x.slice().sort(function (a, b) { return a.t - b.t; });
    var n = x.length;
    var s = 1;
    var steps = [{ t: 0, s: 1, atRisk: n }];
    var censored = [];
    var events = 0;
    var i = 0;
    while (i < n) {
      var t = x[i].t;
      var d = 0;
      var c = 0;
      var atRisk = n - i;
      while (i < n && x[i].t === t) { if (x[i].e) d++; else c++; i++; }
      if (d) { s = s * (1 - d / atRisk); steps.push({ t: t, s: s, atRisk: atRisk, d: d }); events += d; }
      if (c) censored.push({ t: t, s: s });
    }
    var median = null;
    for (var k = 1; k < steps.length; k++) {
      if (steps[k].s < 0.5 - 1e-12) { median = steps[k].t; break; }
      if (Math.abs(steps[k].s - 0.5) < 1e-12) { median = k + 1 < steps.length ? (steps[k].t + steps[k + 1].t) / 2 : steps[k].t; break; }
    }
    return { n: n, events: events, steps: steps, censored: censored, median: median, times: x.map(function (y) { return y.t; }) };
  }
  var api = {
    ard: ard, flat: flat, csv: csv, display: display, fmt: fmt, round5: round5, get: get,
    subjects: subjects, levelOf: levelOf, prepare: prepare, levels: levels, km: km, kmFit: kmFit,
    outputs: Object.keys(OUTPUTS),
    // the building blocks, for the offline page's own modules
    frame: frame, subset: subset, ardSummary: ardSummary, ardTabulate: ardTabulate, ardTabulateValue: ardTabulateValue,
    ardHierarchical: ardHierarchical, mean: mean, sd: sd, median: median, min: min, max: max, nonmissing: nonmissing
  };
  root.ZealEngine = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
// the global object: window in a page; globalThis under node and ES module
// loaders (bundlers, test runners), where a module's `this` is undefined
})(typeof window !== "undefined" ? window : typeof globalThis !== "undefined" ? globalThis : this);
