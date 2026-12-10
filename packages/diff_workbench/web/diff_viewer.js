/* SPDX-License-Identifier: MIT
 * Zeal Diff Workbench — 100% offline vanilla JS app.
 *
 * Two ways to use it:
 *   * served by `python3 -m diff_workbench serve` (local engine): pick a study, browse local
 *     folders or upload files, set tolerance / filter / missing-value treatment and run;
 *   * opened as a file (file://) or as a self-contained report: a viewer for report JSON
 *     (import / export), without running new comparisons.
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.ZealDiffViewer = factory();
    if (typeof document !== "undefined") {
      document.addEventListener("DOMContentLoaded", function () {
        root.ZealDiffViewer.boot();
      });
    }
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  // ---------------------------------------------------------------------------
  // Formatting helpers
  // ---------------------------------------------------------------------------

  function escapeHtml(val) {
    if (val === null || val === undefined) return "";
    return String(val)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatNumber(n) {
    if (n === null || n === undefined || Number.isNaN(Number(n))) return "-";
    return Number(n).toLocaleString("en-US");
  }

  function formatPercent(rate) {
    if (rate === null || rate === undefined) return "-";
    return (Number(rate) * 100).toFixed(2) + "%";
  }

  function formatValue(v) {
    if (v === null || v === undefined || v === "") return "NULL";
    if (typeof v === "number") return String(Number(v.toPrecision(12)));
    return String(v);
  }

  function formatSig(v, digits) {
    if (v === null || v === undefined || Number.isNaN(Number(v))) return "-";
    var n = Number(v);
    if (n !== 0 && (Math.abs(n) < 1e-3 || Math.abs(n) >= 1e6)) return String(Number(n.toExponential(2)));
    return String(Number(n.toPrecision(digits || 4)));
  }

  /** Relative tolerance as a percentage text: 1e-4 -> "0.01%". */
  function formatTolPercent(rel) {
    if (rel === null || rel === undefined) return "-";
    return String(Number((Number(rel) * 100).toPrecision(6))) + "%";
  }

  function formatTolerance(absTol, relTol) {
    var parts = [];
    if (relTol) parts.push("rel " + formatTolPercent(relTol));
    if (absTol || absTol === 0) parts.push("abs " + formatSig(absTol, 3));
    return parts.length ? parts.join(" · ") : "exact";
  }

  function badgeClass(status) {
    var s = String(status || "").toLowerCase();
    if (s === "pass" || s === "equal" || s === "ok") return "dw-badge dw-badge-pass";
    if (s === "fail" || s === "error" || s === "different" || s === "removed" || s.indexOf("missing") === 0) {
      return "dw-badge dw-badge-fail";
    }
    if (s === "warn" || s === "warning" || s === "changed") return "dw-badge dw-badge-warn";
    if (s === "added" || s === "info") return "dw-badge dw-badge-added";
    return "dw-badge";
  }

  function renderValueChip(val, variant) {
    if (val === null || val === undefined || val === "") {
      return '<span class="dw-val dw-val-null">NULL</span>';
    }
    var cls = variant === "base" ? "dw-val dw-val-base" : (variant === "cand" ? "dw-val dw-val-cand" : "dw-val");
    return '<span class="' + cls + '">' + escapeHtml(formatValue(val)) + "</span>";
  }

  function plural(n, word, many) {
    return formatNumber(n) + " " + (Number(n) === 1 ? word : (many || word + "s"));
  }

  /** Verb agreeing with a count: verb(1, "differs", "differ") -> "differs". */
  function verb(n, one, many) {
    return Number(n) === 1 ? one : many;
  }

  // ---------------------------------------------------------------------------
  // Composite keys
  // ---------------------------------------------------------------------------

  function keyColumnsOf(diff) {
    if (diff && Array.isArray(diff.key_columns) && diff.key_columns.length) return diff.key_columns;
    return [diff && diff.key_column ? diff.key_column : "KEY"];
  }

  /** Key components of a cell / row diff as [{column, value}] (works for v1 payloads too). */
  function keyTuple(item, keyColumns) {
    var cols = keyColumns && keyColumns.length ? keyColumns : ["KEY"];
    var kv = item && item.key_values && typeof item.key_values === "object" ? item.key_values : null;
    return cols.map(function (c, i) {
      var value = kv && Object.prototype.hasOwnProperty.call(kv, c) ? kv[c] : (cols.length === 1 ? item.key : (i === 0 ? item.key : null));
      return { column: c, value: value };
    });
  }

  function keyTupleText(tuple) {
    return tuple.map(function (t) { return t.column + "=" + formatValue(t.value); }).join(", ");
  }

  function renderKeyTuple(tuple) {
    return '<span class="dw-keytuple">' + tuple.map(function (t) {
      return '<span class="dw-keychip" title="' + escapeHtml(t.column) + '"><b>' + escapeHtml(t.column) +
        "</b>" + escapeHtml(formatValue(t.value)) + "</span>";
    }).join("") + "</span>";
  }

  /** Where mismatches sit: counts per value of each key component (e.g. by PARAMCD, by AVISIT). */
  function mismatchLocations(items, keyColumns, limit) {
    var out = {};
    (keyColumns || []).forEach(function (col) { out[col] = {}; });
    (items || []).forEach(function (item) {
      keyTuple(item, keyColumns).forEach(function (t) {
        var v = formatValue(t.value);
        out[t.column][v] = (out[t.column][v] || 0) + 1;
      });
    });
    var result = {};
    Object.keys(out).forEach(function (col) {
      result[col] = Object.keys(out[col])
        .map(function (v) { return [v, out[col][v]]; })
        .sort(function (a, b) { return b[1] - a[1] || String(a[0]).localeCompare(String(b[0])); })
        .slice(0, limit || 6);
    });
    return result;
  }

  // ---------------------------------------------------------------------------
  // Filtering, CSV, tolerance helpers
  // ---------------------------------------------------------------------------

  function filterCellDiffs(cellDiffs, opts) {
    var list = Array.isArray(cellDiffs) ? cellDiffs : [];
    var query = (opts && opts.query ? String(opts.query) : "").trim().toLowerCase();
    var column = opts && opts.column ? String(opts.column) : "";
    var kind = opts && opts.kind ? String(opts.kind) : "";
    var hidden = (opts && opts.hidden) || {};
    return list.filter(function (c) {
      if (column && c.column !== column) return false;
      if (kind && c.kind !== kind) return false;
      if (hidden[c.column]) return false;
      if (!query) return true;
      var kv = c.key_values ? Object.keys(c.key_values).map(function (k) { return c.key_values[k]; }).join(" ") : "";
      var hay = [c.key, kv, c.column, c.baseline, c.candidate, c.kind].join(" ").toLowerCase();
      return hay.indexOf(query) !== -1;
    });
  }

  function filterVariables(byVariable, statusFilter, query, hidden) {
    var entries = Object.values(byVariable || {});
    var q = (query || "").trim().toLowerCase();
    return entries
      .filter(function (v) {
        if (hidden && hidden[v.column]) return false;
        if (statusFilter === "different" && v.status === "equal") return false;
        if (statusFilter === "equal" && v.status !== "equal") return false;
        if (statusFilter === "missing" && v.status.indexOf("missing") !== 0) return false;
        if (statusFilter === "tolerance" && !(v.within_tolerance > 0)) return false;
        if (!q) return true;
        return (
          String(v.column || "").toLowerCase().indexOf(q) !== -1 ||
          String(v.label || "").toLowerCase().indexOf(q) !== -1
        );
      })
      .sort(function (a, b) {
        if ((b.diff_count || 0) !== (a.diff_count || 0)) return (b.diff_count || 0) - (a.diff_count || 0);
        if (a.status !== b.status) return a.status === "equal" ? 1 : -1;
        return String(a.column).localeCompare(String(b.column));
      });
  }

  function cellDiffsToCsv(datasetName, keyColumn, cellDiffs, keyColumns) {
    function csvEscape(v) {
      if (v === null || v === undefined) return "";
      var s = String(v);
      if (/[",\n\r]/.test(s)) return '"' + s.replace(/"/g, '""') + '"';
      return s;
    }
    // Composite keys are exported as one CSV column per key component.
    var composite = Array.isArray(keyColumns) && keyColumns.length > 1;
    var keyHeader = composite ? keyColumns.map(csvEscape) : [keyColumn || "KEY"];
    var lines = [["dataset"].concat(keyHeader, ["column", "kind", "baseline", "candidate", "numeric_delta"]).join(",")];
    (cellDiffs || []).forEach(function (c) {
      var keyCells = composite
        ? keyColumns.map(function (k) { return csvEscape((c.key_values || {})[k]); })
        : [csvEscape(c.key)];
      lines.push(
        [csvEscape(datasetName)].concat(keyCells, [
          csvEscape(c.column),
          csvEscape(c.kind),
          csvEscape(c.baseline),
          csvEscape(c.candidate),
          csvEscape(c.numeric_delta),
        ]).join(",")
      );
    });
    return lines.join("\n") + "\n";
  }

  function toleranceSummary(diff) {
    if (!diff) return "";
    var tol = diff.tolerances || {};
    var dflt = tol["default"] || { abs_tol: diff.abs_tol, rel_tol: diff.rel_tol };
    var txt = "tol: abs " + String(dflt.abs_tol);
    if (dflt.rel_tol) txt += ", rel " + String(dflt.rel_tol);
    var overrides = Object.keys(tol.columns || {});
    if (overrides.length) {
      txt += " + " + overrides.length + " column override" + (overrides.length === 1 ? "" : "s") +
        " (" + overrides.join(", ") + ")";
    }
    return txt;
  }

  /** Badges describing how a variable was compared: tolerance used, values absorbed, NA treatment. */
  function toleranceBadges(variable) {
    var v = variable || {};
    var t = v.tolerance || {};
    var badges = [];
    if (t.abs_tol !== undefined && t.abs_tol !== null) {
      badges.push({
        text: (t.source === "column" ? "column tol " : "tol ") + formatTolerance(t.abs_tol, t.rel_tol),
        cls: t.source === "column" ? "dw-tol dw-tol-column" : "dw-tol",
        title: (t.source === "column" ? "Per-column tolerance override" : "Dataset default tolerance") +
          ": equal when |a-b| <= max(abs, rel x max(|a|,|b|))",
      });
    }
    if (v.within_tolerance > 0) {
      badges.push({
        text: "≈ " + formatNumber(v.within_tolerance) + " within tolerance",
        cls: "dw-tol dw-tol-within",
        title: "Numbers that differ but fall inside the tolerance, counted as equal",
      });
    }
    if (v.na_equalized > 0) {
      badges.push({
        text: formatNumber(v.na_equalized) + " equal via missing-value rule",
        cls: "dw-tol dw-tol-na",
        title: "Values that match only because of the missing / empty / zero treatment",
      });
    }
    if (v.max_abs_delta !== null && v.max_abs_delta !== undefined && v.diff_count > 0) {
      badges.push({ text: "max Δ " + formatSig(v.max_abs_delta, 4), cls: "dw-tol dw-tol-delta", title: "Largest numeric difference" });
    }
    return badges;
  }

  function renderBadges(badges) {
    return badges.map(function (b) {
      return '<span class="' + b.cls + '" title="' + escapeHtml(b.title || "") + '">' + escapeHtml(b.text) + "</span>";
    }).join(" ");
  }

  // ---------------------------------------------------------------------------
  // Explanations ("what happened and where")
  // ---------------------------------------------------------------------------

  function variableKindCounts(cells, column) {
    var counts = {};
    (cells || []).forEach(function (c) {
      if (c.column === column) counts[c.kind] = (counts[c.kind] || 0) + 1;
    });
    return counts;
  }

  var KIND_TEXT = {
    value_changed: "value changed",
    null_added: "value missing in candidate",
    null_removed: "value missing in baseline",
    type_changed: "type changed",
    whitespace_only: "whitespace only",
    both_missing: "missing on both sides (counted as different)",
  };

  function explainDataset(entry) {
    if (!entry || !entry.diff) return { verdict: "-", reasons: [], sentences: [] };
    var d = entry.diff;
    var rows = d.rows || {};
    var keys = keyColumnsOf(d);
    var s = [];
    var reasons = [];
    var settings = entry.settings || {};
    var filter = settings.row_filter;
    if (filter && filter.applied) {
      s.push("Filter " + filter.expression + " kept " + formatNumber(filter.baseline_rows_kept) + " of " +
        formatNumber(filter.baseline_rows_before) + " baseline and " + formatNumber(filter.candidate_rows_kept) +
        " of " + formatNumber(filter.candidate_rows_before) + " candidate records.");
    } else if (filter && filter.expression) {
      s.push("Filter " + filter.expression + " was not applied here: " + (filter.reason || "columns missing") + ".");
    }
    s.push("Records are matched on " + keys.join(" + ") + ": " + formatNumber(rows.matched) + " matched out of " +
      formatNumber(rows.baseline) + " baseline and " + formatNumber(rows.candidate) + " candidate records.");
    if (rows.added || rows.removed) {
      s.push(plural(rows.added, "record") + " " + verb(rows.added, "exists", "exist") + " only in the candidate and " +
        plural(rows.removed, "record") + " only in the baseline.");
      reasons.push((rows.added || 0) + (rows.removed || 0) + " unmatched record(s)");
    }
    var dupB = (rows.duplicate_keys_baseline || []).length;
    var dupC = (rows.duplicate_keys_candidate || []).length;
    if (dupB || dupC) {
      s.push("Duplicate keys: " + dupB + " in the baseline, " + dupC + " in the candidate (only the first of each is compared).");
      reasons.push("duplicate keys");
    }
    var vars = Object.values(d.by_variable || {});
    var differing = vars.filter(function (v) { return v.diff_count > 0; })
      .sort(function (a, b) { return b.diff_count - a.diff_count; });
    if (d.total_cell_diffs) {
      s.push(plural(rows.changed, "matched record") + " " + verb(rows.changed, "differs", "differ") + " in " +
        plural(d.total_cell_diffs, "value") + " across " +
        plural(differing.length, "variable") + ": " + differing.slice(0, 6).map(function (v) {
          return v.column + " (" + v.diff_count + ")";
        }).join(", ") + (differing.length > 6 ? ", ..." : "") + ".");
      reasons.push(plural(d.total_cell_diffs, "differing value"));
    } else if (rows.matched) {
      s.push("Every matched record has identical values in all compared variables.");
    }
    var missingCols = vars.filter(function (v) { return v.status.indexOf("missing") === 0; });
    if (missingCols.length) {
      s.push("Columns present on one side only: " + missingCols.map(function (v) {
        return v.column + " (" + v.status.replace(/_/g, " ") + ")";
      }).join(", ") + ".");
      reasons.push("schema differences");
    }
    var tol = d.tolerances || {};
    var dflt = tol["default"] || { abs_tol: d.abs_tol, rel_tol: d.rel_tol };
    if (d.values_within_tolerance) {
      s.push(plural(d.values_within_tolerance, "numeric value") + " " + verb(d.values_within_tolerance, "differs", "differ") +
        " only within tolerance (default " +
        formatTolerance(dflt.abs_tol, dflt.rel_tol) +
        (Object.keys(tol.columns || {}).length ? "; overrides for " + Object.keys(tol.columns).join(", ") : "") +
        ") and " + verb(d.values_within_tolerance, "counts", "count") + " as equal.");
    }
    var naEq = vars.reduce(function (acc, v) { return acc + (v.na_equalized || 0); }, 0);
    if (naEq) {
      var pol = settings.null_policy || {};
      s.push(plural(naEq, "value") + " " + verb(naEq, "matches", "match") + " only because of the missing-value treatment (empty text " +
        (pol.empty === "value" ? "kept as text" : "= missing") + (pol.zero === "na" ? ", zero = missing" : "") +
        ((pol.na_values || []).length ? ", codes " + pol.na_values.join(" ") + " = missing" : "") + ").");
    }
    var rules = entry.rules;
    if (rules && rules.findings) {
      var viol = rules.findings.filter(function (f) { return f.status === "fail" || f.status === "error"; });
      if (viol.length) {
        s.push(plural(viol.length, "YAML rule finding") + " flagged problems: " + viol.slice(0, 5).map(function (f) {
          return f.rule_id + " (" + f.side + ")";
        }).join(", ") + ".");
        if (viol.some(function (f) { return (f.effective_severity || f.severity) === "error"; })) reasons.push("rule errors");
      }
    }
    ["baseline_contract", "candidate_contract"].forEach(function (k) {
      var c = entry[k];
      if (c && c.error_count) {
        s.push(k.replace("_contract", "") + " contract: " + plural(c.error_count, "error") + ", " + plural(c.warning_count, "warning") + ".");
        reasons.push(k.replace("_", " ") + " errors");
      }
    });
    if (d.truncated) {
      Object.keys(d.truncated).forEach(function (k) {
        s.push("The report lists the first " + formatNumber(d.truncated[k].shown) + " of " +
          formatNumber(d.truncated[k].total) + " " + k.replace("_", " ") + " (counts are complete).");
      });
    }
    return { verdict: entry.verdict, reasons: reasons, sentences: s };
  }

  function explainVariable(entry, column) {
    var d = (entry && entry.diff) || {};
    var v = (d.by_variable || {})[column];
    if (!v) return { headline: column + " is not part of this comparison.", sentences: [], mismatches: [], locations: {} };
    var keys = keyColumnsOf(d);
    var cells = (d.cell_diffs || []).filter(function (c) { return c.column === column; });
    var s = [];
    var headline;
    if (v.status === "missing_in_candidate") headline = column + " exists in the baseline but not in the candidate.";
    else if (v.status === "missing_in_baseline") headline = column + " exists in the candidate but not in the baseline.";
    else if (v.diff_count) headline = column + " differs in " + plural(v.diff_count, "record") + " out of " +
      formatNumber(v.compared_count) + " compared (" + formatPercent(v.match_rate) + " match).";
    else headline = column + " is identical in all " + formatNumber(v.compared_count) + " matched records.";
    var kinds = variableKindCounts(d.cell_diffs, column);
    var kindText = Object.keys(kinds).map(function (k) { return formatNumber(kinds[k]) + " " + (KIND_TEXT[k] || k); });
    if (kindText.length) s.push("Kinds of difference: " + kindText.join(", ") + ".");
    var t = v.tolerance || {};
    if (t.abs_tol !== undefined && t.abs_tol !== null) {
      s.push("Compared with " + (t.source === "column" ? "a column-specific" : "the default") + " tolerance of " +
        formatTolerance(t.abs_tol, t.rel_tol) + (v.within_tolerance ? "; " + plural(v.within_tolerance, "value") + " " +
          verb(v.within_tolerance, "differs", "differ") + " only within it and " + verb(v.within_tolerance, "counts", "count") +
          " as equal" : "") + ".");
    }
    if (v.max_abs_delta !== null && v.max_abs_delta !== undefined && v.diff_count) {
      s.push("Largest numeric difference: " + formatSig(v.max_abs_delta, 6) + ".");
    }
    if (v.na_equalized) s.push(plural(v.na_equalized, "value") + " " + verb(v.na_equalized, "matches", "match") + " only because of the missing-value treatment.");
    if (d.truncated && d.truncated.cell_diffs && cells.length < v.diff_count) {
      s.push("Only " + formatNumber(cells.length) + " of the " + formatNumber(v.diff_count) + " differences are listed in this report.");
    }
    return { headline: headline, sentences: s, mismatches: cells, locations: mismatchLocations(cells, keys) };
  }

  function explainRow(entry, rowDiff) {
    var d = (entry && entry.diff) || {};
    var keys = keyColumnsOf(d);
    var tuple = keyTuple(rowDiff, keys);
    var changed = {};
    (rowDiff.cell_diffs || []).forEach(function (c) { changed[c.column] = c; });
    var base = rowDiff.baseline_row || {};
    var cand = rowDiff.candidate_row || {};
    var cols = [];
    Object.keys(base).concat(Object.keys(cand)).forEach(function (c) { if (cols.indexOf(c) === -1) cols.push(c); });
    var headline;
    if (rowDiff.status === "added") headline = "This record exists only in the candidate (no baseline record with " + keyTupleText(tuple) + ").";
    else if (rowDiff.status === "removed") headline = "This record exists only in the baseline (no candidate record with " + keyTupleText(tuple) + ").";
    else headline = plural((rowDiff.changed_columns || []).length, "value") + " " +
      verb((rowDiff.changed_columns || []).length, "differs", "differ") + " for " + keyTupleText(tuple) + ": " +
      (rowDiff.changed_columns || []).join(", ") + ".";
    return {
      headline: headline,
      tuple: tuple,
      fields: cols.map(function (c) {
        var cd = changed[c];
        return { column: c, baseline: base[c], candidate: cand[c], changed: !!cd, kind: cd ? cd.kind : null,
                 delta: cd ? cd.numeric_delta : null, isKey: keys.indexOf(c) !== -1 };
      }),
    };
  }

  function ruleFindingsList(entry, statusFilter) {
    var list = (entry && entry.rules && entry.rules.findings) || [];
    var order = { error: 0, fail: 1, pass: 2, not_applicable: 3 };
    return list
      .filter(function (f) {
        if (!statusFilter || statusFilter === "all") return true;
        if (statusFilter === "violations") return f.status === "fail" || f.status === "error";
        return f.status === statusFilter;
      })
      .slice()
      .sort(function (a, b) {
        return (order[a.status] - order[b.status]) || String(a.rule_id).localeCompare(String(b.rule_id)) ||
          String(a.side).localeCompare(String(b.side));
      });
  }

  function collectContractIssues(report, dsEntry) {
    var list = [];
    function pushFrom(label, contractObj) {
      if (!contractObj || !Array.isArray(contractObj.issues)) return;
      contractObj.issues.forEach(function (issue) {
        list.push({
          scope: label,
          dataset: issue.dataset,
          severity: issue.severity,
          rule: issue.rule,
          column: issue.column || "",
          message: issue.message,
        });
      });
    }
    if (dsEntry && (dsEntry.baseline_contract || dsEntry.candidate_contract)) {
      pushFrom("Baseline (" + dsEntry.dataset + ")", dsEntry.baseline_contract);
      pushFrom("Candidate (" + dsEntry.dataset + ")", dsEntry.candidate_contract);
    } else if (report) {
      pushFrom("Baseline Bundle", report.baseline_contract);
      pushFrom("Candidate Bundle", report.candidate_contract);
    }
    if (dsEntry && dsEntry.rules && Array.isArray(dsEntry.rules.findings)) {
      dsEntry.rules.findings.forEach(function (f) {
        if (f.status !== "fail" && f.status !== "error") return;
        list.push({
          scope: "Rules (" + f.side + ")",
          dataset: f.dataset,
          severity: f.effective_severity || f.severity,
          rule: "rule:" + f.rule_id,
          column: "",
          message: f.message,
        });
      });
    }
    return list;
  }

  // ---------------------------------------------------------------------------
  // Cut drift helpers (SVG / CSS trends)
  // ---------------------------------------------------------------------------

  /** CSS bar widths (percent of the largest |value|) for a series. */
  function trendBars(values) {
    var nums = (values || []).map(function (v) { return v === null || v === undefined ? null : Number(v); });
    var max = nums.reduce(function (m, v) { return v === null ? m : Math.max(m, Math.abs(v)); }, 0);
    return nums.map(function (v) {
      return { value: v, pct: v === null || max === 0 ? 0 : Math.round((Math.abs(v) / max) * 1000) / 10 };
    });
  }

  /** Inline SVG polyline of a series (nulls skipped). */
  function sparklineSvg(values, width, height) {
    var w = width || 84;
    var h = height || 24;
    var pts = [];
    var nums = (values || []).filter(function (v) { return v !== null && v !== undefined; }).map(Number);
    if (nums.length < 2) return "";
    var lo = Math.min.apply(null, nums);
    var hi = Math.max.apply(null, nums);
    var span = hi - lo || 1;
    var n = values.length;
    values.forEach(function (v, i) {
      if (v === null || v === undefined) return;
      var x = n > 1 ? (i * (w - 6)) / (n - 1) + 3 : w / 2;
      var y = h - 3 - ((Number(v) - lo) / span) * (h - 6);
      pts.push(x.toFixed(1) + "," + y.toFixed(1));
    });
    var dots = pts.map(function (p) {
      var xy = p.split(",");
      return '<circle cx="' + xy[0] + '" cy="' + xy[1] + '" r="2"/>';
    }).join("");
    return '<svg class="dw-spark" width="' + w + '" height="' + h + '" viewBox="0 0 ' + w + " " + h +
      '" role="img"><polyline points="' + pts.join(" ") + '"/>' + dots + "</svg>";
  }

  function cohortSteps(dsDrift) {
    var steps = (dsDrift && dsDrift.cohort) || [];
    var max = steps.reduce(function (m, s) { return Math.max(m, s.subjects || 0); }, 0) || 1;
    return steps.map(function (s) {
      var prev = s.previous || {};
      return {
        cut: s.cut,
        subjects: s.subjects,
        retained: prev.retained === undefined ? s.subjects : prev.retained,
        added: prev.new_subjects || 0,
        lost: prev.lost_subjects || 0,
        discontinued: prev.discontinued_new,
        attrition: prev.attrition_rate,
        retainedPct: Math.round(((prev.retained === undefined ? s.subjects : prev.retained) || 0) / max * 1000) / 10,
        addedPct: Math.round((prev.new_subjects || 0) / max * 1000) / 10,
        lostPct: Math.round((prev.lost_subjects || 0) / max * 1000) / 10,
      };
    });
  }

  function findDriftProfile(dsDrift, column, group) {
    var gkey = JSON.stringify(group || null);
    var lists = [(dsDrift && dsDrift.numeric) || [], (dsDrift && dsDrift.categorical) || []];
    for (var i = 0; i < lists.length; i++) {
      for (var j = 0; j < lists[i].length; j++) {
        var p = lists[i][j];
        if (p.column === column && JSON.stringify(p.group || null) === gkey) return { kind: i === 0 ? "numeric" : "categorical", profile: p };
      }
    }
    return null;
  }

  function groupText(group) {
    if (!group) return "";
    return Object.keys(group).map(function (k) { return k + "=" + formatValue(group[k]); }).join(", ");
  }

  function explainDriftAlert(drift, alert) {
    var ds = ((drift && drift.datasets) || {})[alert.dataset] || null;
    var where = alert.dataset + (alert.column ? "." + alert.column : "") + (alert.group ? " [" + groupText(alert.group) + "]" : "");
    var threshold = ((drift && drift.thresholds) || []).filter(function (t) { return t.id === alert.id; })[0];
    var s = [];
    if (threshold && threshold.description) s.push(threshold.description);
    s.push("Between " + alert.from_cut + " and " + alert.to_cut + " (" + (alert.against === "reference" ? "against the first cut" : "consecutive cuts") +
      "), " + alert.metric.replace(/_/g, " ") + " = " + formatSig(alert.value, 4) + " (limit: " + alert.limit + ").");
    var found = ds && alert.column ? findDriftProfile(ds, alert.column, alert.group) : null;
    if (found && found.kind === "numeric") {
      var st = found.profile.stats.map(function (x, i) {
        return ds.cuts[i] + ": " + (x ? "mean " + formatSig(x.mean) + ", SD " + formatSig(x.sd) + ", median " + formatSig(x.median) + ", n " + x.n : "absent");
      });
      s.push("Per cut - " + st.join("; ") + ".");
    } else if (found) {
      var last = found.profile.comparisons.filter(function (c) { return c.from_cut === alert.from_cut && c.to_cut === alert.to_cut; })[0];
      if (last && (last.new || last.lost)) {
        if ((last.new || []).length) s.push("New categories: " + last.new.join(", ") + ".");
        if ((last.lost || []).length) s.push("Categories that disappeared: " + last.lost.join(", ") + ".");
      }
    } else if (ds && alert.metric.indexOf("subjects") !== -1 || (ds && alert.metric.indexOf("rate") !== -1 && !alert.column)) {
      var step = (ds.cohort || []).filter(function (c) { return c.cut === alert.to_cut; })[0];
      var cmp = step && (step[alert.against] || step.previous);
      if (cmp && (cmp.lost || []).length) s.push("Subjects lost: " + cmp.lost.join(", ") + ".");
      if (cmp && cmp.discontinued_new !== null && cmp.discontinued_new !== undefined) {
        s.push("Newly discontinued: " + cmp.discontinued_new + "; retained: " + cmp.retained + "; new: " + cmp.new_subjects + ".");
      }
    }
    return { headline: alert.id + " - " + where, sentences: s, profile: found };
  }

  // ---------------------------------------------------------------------------
  // Settings, requests, export
  // ---------------------------------------------------------------------------

  function defaultSettings() {
    return {
      rel_tol_percent: 0.01,
      abs_tol: 1e-9,
      filter: "",
      null_policy: { empty: "na", zero: "value", na_vs_na: "equal", na_values: [".", "NA", "N/A"] },
      exclude_columns: "",
      column_tolerances: "",
      infer_types: true,
      contracts: true,
      apply_rules: true,
    };
  }

  /** Parse "AVAL = 0.5%", "ADLB.AVAL = abs 0.01", "CHG = rel 1e-5" lines. */
  function parseColumnTolerances(text) {
    var result = { columns: {}, datasets: {}, errors: [] };
    String(text || "").split(/\n|;/).forEach(function (line, i) {
      var raw = line.trim();
      if (!raw || raw.charAt(0) === "#") return;
      var m = raw.match(/^([A-Za-z_][A-Za-z0-9_]*)(?:\.([A-Za-z_][A-Za-z0-9_]*))?\s*[=:]\s*(.+)$/);
      if (!m) { result.errors.push("Line " + (i + 1) + ": expected COLUMN = 0.1% (or abs 0.01)"); return; }
      var spec = {};
      var ok = m[3].split(",").every(function (part) {
        var p = part.trim().toLowerCase();
        var pm = p.match(/^(abs|rel)?\s*([0-9.]+(?:e[-+]?\d+)?)\s*(%)?$/);
        if (!pm) return false;
        var num = Number(pm[2]);
        if (!isFinite(num) || num < 0) return false;
        if (pm[3] || pm[1] === "rel") spec.rel_tol = pm[3] ? num / 100 : num;
        else spec.abs_tol = num;
        return true;
      });
      if (!ok) { result.errors.push("Line " + (i + 1) + ": could not read tolerance '" + m[3] + "'"); return; }
      if (m[2]) {
        var ds = m[1].toUpperCase();
        result.datasets[ds] = result.datasets[ds] || {};
        result.datasets[ds][m[2]] = spec;
      } else {
        result.columns[m[1]] = spec;
      }
    });
    return result;
  }

  function splitList(text) {
    return String(text || "").split(/[,\n]/).map(function (s) { return s.trim(); }).filter(Boolean);
  }

  function settingsPayload(settings) {
    var s = settings || defaultSettings();
    var tol = parseColumnTolerances(s.column_tolerances);
    var pol = s.null_policy || {};
    return {
      rel_tol_percent: Number(s.rel_tol_percent),
      abs_tol: Number(s.abs_tol),
      filter: String(s.filter || "").trim(),
      null_policy: {
        empty: pol.empty || "na",
        zero: pol.zero || "value",
        na_vs_na: pol.na_vs_na || "equal",
        na_values: Array.isArray(pol.na_values) ? pol.na_values : splitList(pol.na_values),
      },
      exclude_columns: splitList(s.exclude_columns),
      column_tolerances: tol.columns,
      dataset_tolerances: tol.datasets,
      infer_types: !!s.infer_types,
      contracts: !!s.contracts,
      apply_rules: !!s.apply_rules,
    };
  }

  function settingsSummary(settings) {
    var p = settingsPayload(settings);
    var parts = ["numbers equal within " + formatTolPercent(p.rel_tol_percent / 100) + " (abs " + formatSig(p.abs_tol, 3) + ")"];
    var cols = Object.keys(p.column_tolerances).concat(Object.keys(p.dataset_tolerances).map(function (d) {
      return Object.keys(p.dataset_tolerances[d]).map(function (c) { return d + "." + c; }).join(", ");
    }));
    if (cols.length) parts.push("overrides for " + cols.join(", "));
    parts.push(p.filter ? "rows where " + p.filter : "all rows");
    parts.push("empty text " + (p.null_policy.empty === "na" ? "= missing" : "kept") + ", zero " +
      (p.null_policy.zero === "na" ? "= missing" : "is a value") + ", missing vs missing " + p.null_policy.na_vs_na);
    if (p.null_policy.na_values.length) parts.push("missing codes " + p.null_policy.na_values.join(" "));
    if (p.exclude_columns.length) parts.push("excluding " + p.exclude_columns.join(", "));
    return parts.join("; ");
  }

  function buildCompareRequest(sources, settings) {
    var src = sources || {};
    var req = { settings: settingsPayload(settings) };
    if (src.study) req.study = src.study;
    if (src.baseline) req.baseline = src.baseline;
    if (src.candidate) req.candidate = src.candidate;
    if (src.dataset) req.dataset = String(src.dataset).trim().toUpperCase();
    var keys = splitList(String(src.keys || "").replace(/\+/g, ","));
    if (keys.length) req.keys = keys;
    var rules = splitList(src.rules);
    if (rules.length) req.rules = rules;
    return req;
  }

  function buildDriftRequest(sources) {
    var src = sources || {};
    var cuts = (src.cuts || []).map(function (c) { return String(c || "").trim(); }).filter(Boolean);
    var req = {};
    if (src.study && !cuts.length) req.study = src.study;
    if (cuts.length) req.cuts = cuts;
    var labels = splitList(src.labels);
    if (labels.length) req.labels = labels;
    if (src.thresholds) req.thresholds = src.thresholds;
    return req;
  }

  function reportFilename(report) {
    var title = (report && report.title) || "report";
    return "zeal-diff-" + title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60) + ".json";
  }

  function exportReportJson(report) {
    return JSON.stringify(report || {}, null, 2) + "\n";
  }

  /** A raw `drift --json` document (DriftReport) becomes a viewer payload with a Cut Drift tab. */
  function normalizeImportedReport(obj) {
    if (obj && typeof obj === "object" && obj.report_kind === "cut_drift" && !obj.drift && Array.isArray(obj.cuts) && obj.datasets) {
      return {
        schema_version: "1.0",
        report_kind: "cut_drift",
        title: obj.title || "Data-cut drift profile",
        verdict: obj.verdict,
        generated_at: obj.generated_at,
        summary: {
          dataset_count: 0, passing_datasets: 0, failing_datasets: 0, total_rows_baseline: 0, total_rows_candidate: 0,
          total_values_compared: 0, total_cell_diffs: 0, total_added_rows: 0, total_removed_rows: 0, total_changed_rows: 0,
          drift_alerts: (obj.alerts || []).length, drift_cuts: obj.cuts.length,
        },
        metadata: { report_kind: "cut_drift" },
        baseline_contract: null,
        candidate_contract: null,
        datasets: {},
        drift: obj,
      };
    }
    return obj;
  }

  function validateReportPayload(obj) {
    if (!obj || typeof obj !== "object" || Array.isArray(obj)) return "Not a report: expected a JSON object.";
    if (!obj.datasets && !obj.drift && !obj.baseline_contract) return "Not a workbench report: no datasets, drift or contract results.";
    return null;
  }

  // ---------------------------------------------------------------------------
  // Domains (bundled samples)
  // ---------------------------------------------------------------------------

  var VERDICT_RANK = { PASS: 0, WARN: 1, FAIL: 2 };

  function worstVerdict(a, b) {
    var ra = VERDICT_RANK[a] === undefined ? -1 : VERDICT_RANK[a];
    var rb = VERDICT_RANK[b] === undefined ? -1 : VERDICT_RANK[b];
    return rb > ra ? b : a;
  }

  function mergeDomainEntry(report, name, entry) {
    var base = report || { datasets: {}, summary: {} };
    var datasets = Object.assign({}, base.datasets || {});
    var replaced = datasets[name];
    datasets[name] = entry;
    var summary = Object.assign({}, base.summary || {});
    function add(key, value, sign) {
      summary[key] = (Number(summary[key]) || 0) + sign * (Number(value) || 0);
    }
    function apply(e, sign) {
      var d = e.diff || {};
      var rows = d.rows || {};
      var rules = e.rules || {};
      var counts = rules.counts || {};
      add("dataset_count", 1, sign);
      add(e.verdict === "PASS" ? "passing_datasets" : "failing_datasets", 1, sign);
      add("total_rows_baseline", rows.baseline, sign);
      add("total_rows_candidate", rows.candidate, sign);
      add("total_values_compared", d.values_compared, sign);
      add("total_cell_diffs", d.total_cell_diffs, sign);
      add("total_values_within_tolerance", d.values_within_tolerance, sign);
      add("total_added_rows", rows.added, sign);
      add("total_removed_rows", rows.removed, sign);
      add("total_changed_rows", rows.changed, sign);
      add("rules_evaluated", (counts.pass || 0) + (counts.fail || 0) + (counts.error || 0), sign);
      add("rule_violations", rules.violation_count, sign);
    }
    if (replaced) apply(replaced, -1);
    apply(entry, 1);
    return Object.assign({}, base, {
      datasets: datasets,
      summary: summary,
      verdict: worstVerdict(base.verdict || "PASS", entry.verdict),
    });
  }

  function availableDomains(state) {
    var loaded = (state.report && state.report.datasets) || {};
    return (state.catalog || []).filter(function (c) { return !loaded[c.name]; });
  }

  // ---------------------------------------------------------------------------
  // State
  // ---------------------------------------------------------------------------

  function newSessionId() {
    var chars = "abcdefghijklmnopqrstuvwxyz0123456789";
    var out = "s-";
    for (var i = 0; i < 16; i++) out += chars.charAt(Math.floor(Math.random() * chars.length));
    return out;
  }

  function createState(report, catalog) {
    var names = Object.keys((report && report.datasets) || {});
    if (catalog === undefined && typeof window !== "undefined") catalog = window.__ZDW_DOMAIN_CATALOG__;
    var hasDrift = !!(report && report.drift);
    return {
      report: report,
      catalog: Array.isArray(catalog) ? catalog : [],
      isSample: false,
      page: report ? "results" : "data",
      activeDataset: names.length ? names[0] : null,
      activeTab: names.length ? "overview" : (hasDrift ? "drift" : "contracts"),
      varStatusFilter: "all",
      varQuery: "",
      cellQuery: "",
      cellColumn: "",
      cellKind: "",
      rowStatusFilter: "all",
      rowQuery: "",
      profileQuery: "",
      ruleFilter: "violations",
      driftDataset: null,
      expandedRows: {},
      hiddenColumns: {},
      colpickOpen: false,
      detail: null,
      loadingDomain: null,
      server: { checked: false, available: false, studies: [], problems: [], defaults: null, version: null },
      mode: "compare",
      sources: { study: "", baseline: "", candidate: "", dataset: "", keys: "", rules: "", cuts: ["", ""], labels: "", thresholds: "" },
      settings: defaultSettings(),
      browser: null,
      busy: null,
      error: null,
      notice: null,
      session: newSessionId(),
    };
  }

  function currentDatasetEntry(state) {
    if (!state.report || !state.report.datasets || !state.activeDataset) return null;
    return state.report.datasets[state.activeDataset] || null;
  }

  function hiddenFor(state, ds) {
    if (!state.hiddenColumns[ds]) state.hiddenColumns[ds] = {};
    return state.hiddenColumns[ds];
  }

  function datasetColumns(entry) {
    if (!entry || !entry.diff) return [];
    return Object.keys(entry.diff.by_variable || {});
  }

  function visibleColumns(columns, hidden) {
    return (columns || []).filter(function (c) { return !(hidden && hidden[c]); });
  }

  // ---------------------------------------------------------------------------
  // Rendering (browser only)
  // ---------------------------------------------------------------------------

  function optionTag(value, label, current) {
    var sel = String(value) === String(current) ? " selected" : "";
    return '<option value="' + escapeHtml(value) + '"' + sel + ">" + escapeHtml(label) + "</option>";
  }

  function kpiCard(label, value, sub, action, attrs) {
    var clickable = action ? ' dw-kpi-click" role="button" tabindex="0" data-action="' + action + '"' + (attrs || "") : '"';
    return (
      '<div class="dw-kpi' + clickable + ">" +
      '<div class="dw-kpi-label">' + escapeHtml(label) + "</div>" +
      '<div class="dw-kpi-value">' + escapeHtml(String(value)) + "</div>" +
      '<div class="dw-kpi-sub">' + sub + "</div>" +
      "</div>"
    );
  }

  function renderColumnChooser(state, ds, entry) {
    var cols = datasetColumns(entry);
    if (!cols.length) return "";
    var hidden = hiddenFor(state, ds);
    var shown = visibleColumns(cols, hidden).length;
    var byVar = entry.diff.by_variable || {};
    return (
      '<details class="dw-colpick"' + (state.colpickOpen ? " open" : "") + ' data-action="colpick-toggle">' +
      "<summary>Columns (" + shown + "/" + cols.length + ")</summary>" +
      '<div class="dw-colpick-menu">' +
      '<div class="dw-colpick-actions">' +
      '<button type="button" class="dw-link-btn" data-action="col-all">All</button>' +
      '<button type="button" class="dw-link-btn" data-action="col-none">None</button>' +
      '<button type="button" class="dw-link-btn" data-action="col-diff">Only differing</button>' +
      "</div>" +
      cols.map(function (c) {
        var v = byVar[c] || {};
        return '<label class="dw-colpick-item"><input type="checkbox" data-action="col-toggle" data-col="' + escapeHtml(c) + '"' +
          (hidden[c] ? "" : " checked") + "> <span class=\"dw-mono\">" + escapeHtml(c) + "</span>" +
          (v.diff_count ? ' <span class="dw-count">' + v.diff_count + "</span>" : "") + "</label>";
      }).join("") +
      "</div></details>"
    );
  }

  function renderTopNav(state) {
    var pages = [
      { id: "data", label: "1 · Data" },
      { id: "settings", label: "2 · Settings" },
      { id: "results", label: "3 · Results" },
    ];
    var engine = state.server.available
      ? '<span class="dw-engine dw-engine-on" title="Local engine ' + escapeHtml(state.server.version || "") + '">Engine connected</span>'
      : '<span class="dw-engine" title="Start: python3 -m diff_workbench serve">Viewer only (no engine)</span>';
    return (
      '<nav class="dw-pagenav" aria-label="Workbench">' +
      pages.map(function (p) {
        return '<button type="button" class="dw-pagebtn' + (state.page === p.id ? " is-active" : "") + '" data-action="page" data-page="' + p.id + '">' + p.label + "</button>";
      }).join("") + engine + "</nav>"
    );
  }

  function renderBanner(state) {
    var out = "";
    if (state.busy) out += '<div class="dw-banner dw-banner-busy"><span class="dw-spinner"></span>' + escapeHtml(state.busy) + "</div>";
    if (state.error) {
      out += '<div class="dw-banner dw-banner-error" role="alert"><b>Problem:</b> ' + escapeHtml(state.error) +
        ' <button type="button" class="dw-link-btn" data-action="dismiss">Dismiss</button></div>';
    }
    if (state.notice) {
      out += '<div class="dw-banner dw-banner-info">' + state.notice +
        ' <button type="button" class="dw-link-btn" data-action="dismiss-notice">Dismiss</button></div>';
    }
    if (state.isSample && state.page === "results") {
      out += '<div class="dw-banner dw-banner-info">You are viewing the <b>bundled sample report</b> (synthetic STUDY-001). ' +
        '<button type="button" class="dw-link-btn" data-action="page" data-page="data">Load your own data &rarr;</button></div>';
    }
    return out;
  }

  // -- Data page ---------------------------------------------------------------

  function pathField(label, target, value, hint) {
    return (
      '<div class="dw-field"><label>' + escapeHtml(label) + "</label>" +
      '<div class="dw-pathrow">' +
      '<input class="dw-input dw-grow" type="text" data-bind="' + target + '" value="' + escapeHtml(value || "") +
      '" placeholder="' + escapeHtml(hint || "/path/to/folder or file.csv") + '">' +
      '<button type="button" class="zl-btn" data-action="browse" data-target="' + target + '">Browse…</button>' +
      '<label class="zl-btn dw-file-btn">Upload…<input type="file" multiple hidden data-action="upload" data-target="' + target + '"></label>' +
      "</div></div>"
    );
  }

  function renderDataPage(state) {
    if (!state.server.available) {
      return (
        '<section class="dw-panel dw-pad">' +
        "<h2>Load data</h2>" +
        "<p>This page is open without the local engine (" + escapeHtml(typeof location !== "undefined" ? location.protocol : "file:") +
        "). You can import any workbench report JSON with <b>Import JSON</b> and browse the bundled samples.</p>" +
        "<p>To compare your own files - point to folders on this machine, upload CSV / JSON files, pick a study and adjust " +
        "tolerance, filters and missing-value treatment - start the engine and open the address it prints:</p>" +
        '<pre class="dw-code">python3 -m diff_workbench serve --open\npython3 -m diff_workbench serve --studies /path/to/your/studies</pre>' +
        "<p class=\"dw-muted\">Everything runs locally; no data leaves this machine.</p>" +
        "</section>"
      );
    }
    var src = state.sources;
    var studies = state.server.studies || [];
    var study = studies.filter(function (s) { return s.id === src.study; })[0];
    var studyPicker =
      '<div class="dw-field"><label>Study</label><select class="dw-select dw-grow" data-bind="sources.study">' +
      optionTag("", studies.length ? "— choose a study or fill in paths below —" : "(no studies)", src.study) +
      studies.map(function (s) { return optionTag(s.id, s.title + " [" + s.source + "]", src.study); }).join("") +
      "</select></div>" +
      (study ? '<p class="dw-muted">' + escapeHtml(study.description || "") + "</p>" : "") +
      (state.server.problems && state.server.problems.length
        ? '<p class="dw-warn-text">' + state.server.problems.map(escapeHtml).join("<br>") + "</p>" : "");

    var modeSwitch =
      '<div class="dw-seg" role="radiogroup">' +
      ["compare", "drift"].map(function (m) {
        return '<button type="button" class="dw-segbtn' + (state.mode === m ? " is-active" : "") + '" data-action="mode" data-mode="' + m + '">' +
          (m === "compare" ? "Compare baseline vs candidate" : "Data-cut drift (IA1 → IA2 → …)") + "</button>";
      }).join("") + "</div>";

    var body;
    if (state.mode === "compare") {
      body =
        pathField("Baseline (folder of datasets, one file, or a Lumen story .html)", "sources.baseline", src.baseline) +
        pathField("Candidate (folder of datasets, one file, or a Lumen story .html)", "sources.candidate", src.candidate) +
        '<div class="dw-grid2">' +
        '<div class="dw-field"><label>Dataset (optional)</label><input class="dw-input" type="text" data-bind="sources.dataset" value="' + escapeHtml(src.dataset) + '" placeholder="e.g. ADLB"></div>' +
        '<div class="dw-field"><label>Key columns (optional)</label><input class="dw-input" type="text" data-bind="sources.keys" value="' + escapeHtml(src.keys) + '" placeholder="e.g. USUBJID,PARAMCD,AVISIT (blank = automatic)"></div>' +
        "</div>" +
        '<div class="dw-field"><label>YAML rule packs (optional: files or folders, comma-separated)</label><input class="dw-input" type="text" data-bind="sources.rules" value="' + escapeHtml(src.rules) + '" placeholder="blank = the study\'s packs"></div>' +
        '<div class="dw-actions-row"><button type="button" class="zl-btn dw-primary" data-action="run-compare">Run comparison</button>' +
        '<span class="dw-muted">Settings: ' + escapeHtml(settingsSummary(state.settings)) + ' · <button type="button" class="dw-link-btn" data-action="page" data-page="settings">change</button></span></div>';
    } else {
      body =
        src.cuts.map(function (c, i) {
          return '<div class="dw-cutrow">' + pathField("Cut " + (i + 1) + (i === 0 ? " (oldest)" : ""), "sources.cuts." + i, c) +
            (src.cuts.length > 2 ? '<button type="button" class="dw-link-btn" data-action="remove-cut" data-index="' + i + '">remove</button>' : "") + "</div>";
        }).join("") +
        '<button type="button" class="dw-link-btn" data-action="add-cut">+ add a cut</button>' +
        '<div class="dw-grid2">' +
        '<div class="dw-field"><label>Cut labels (optional)</label><input class="dw-input" type="text" data-bind="sources.labels" value="' + escapeHtml(src.labels) + '" placeholder="IA1, IA2, FINAL"></div>' +
        '<div class="dw-field"><label>Drift thresholds YAML (optional)</label><input class="dw-input" type="text" data-bind="sources.thresholds" value="' + escapeHtml(src.thresholds) + '" placeholder="blank = built-in thresholds"></div>' +
        "</div>" +
        '<div class="dw-actions-row"><button type="button" class="zl-btn dw-primary" data-action="run-drift">Profile drift</button></div>';
    }
    return (
      '<section class="dw-panel dw-pad"><h2>Load data</h2>' + studyPicker + modeSwitch + body + "</section>" +
      '<section class="dw-panel dw-pad dw-muted-panel"><h3>Your data</h3>' +
      "<ul><li><b>Paths</b> are read where they are on this machine - nothing is copied. Folders are scanned for ADaM / SDTM files (adsl.csv, ae.json, …).</li>" +
      "<li><b>Upload</b> copies the chosen files into a temporary folder of this session (deleted when the engine stops).</li>" +
      "<li>Formats: " + escapeHtml((state.server.formats || ["csv", "tsv", "json", "ndjson"]).join(", ")) +
      ", and Lumen study-story exports (.html, read as ADSL, ADAE, ADTTE, ADRS, ADLB, ADVS, ADEG, ADQS).</li>" +
      "<li>Register your own study folders with <code>serve --studies DIR</code> (see README).</li></ul></section>"
    );
  }

  function renderBrowser(state) {
    var b = state.browser;
    if (!b) return "";
    var list = (b.entries || []).map(function (e) {
      if (e.type === "dir") {
        return '<li><button type="button" class="dw-link-btn" data-action="browse-nav" data-path="' + escapeHtml(e.path) + '">📁 ' + escapeHtml(e.name) + "</button>" +
          (e.data_files ? ' <span class="dw-count">' + e.data_files + " data file(s)</span>" : "") +
          ' <button type="button" class="dw-link-btn" data-action="browse-use" data-path="' + escapeHtml(e.path) + '">use folder</button></li>';
      }
      return '<li><button type="button" class="dw-link-btn" data-action="browse-use" data-path="' + escapeHtml(e.path) + '">📄 ' + escapeHtml(e.name) + "</button>" +
        (e.format === "lumen" ? ' <span class="dw-count" title="Lumen study story: the whole study (ADSL, ADAE, ADLB, …)">Lumen story</span>' : "") +
        " <span class=\"dw-muted\">" + formatNumber(e.size) + " bytes</span></li>";
    }).join("");
    return (
      '<div class="dw-overlay" role="dialog" aria-modal="true"><div class="dw-modal">' +
      '<div class="dw-modal-head"><h3>Choose a folder or file</h3><button type="button" class="dw-link-btn" data-action="browse-close">Close ✕</button></div>' +
      '<div class="dw-pathrow"><input class="dw-input dw-grow" type="text" data-bind="browser.path" value="' + escapeHtml(b.path || "") + '">' +
      '<button type="button" class="zl-btn" data-action="browse-go">Go</button>' +
      (b.parent ? '<button type="button" class="zl-btn" data-action="browse-nav" data-path="' + escapeHtml(b.parent) + '">Up</button>' : "") +
      '<button type="button" class="zl-btn dw-primary" data-action="browse-use" data-path="' + escapeHtml(b.path || "") + '">Use this folder</button></div>' +
      '<ul class="dw-browse">' + (list || '<li class="dw-muted">No sub-folders or data files here.</li>') + "</ul>" +
      "</div></div>"
    );
  }

  // -- Settings page -------------------------------------------------------------

  function radio(name, value, current, label) {
    return '<label class="dw-radio"><input type="radio" name="' + name + '" data-bind="' + name + '" value="' + value + '"' +
      (String(current) === String(value) ? " checked" : "") + "> " + escapeHtml(label) + "</label>";
  }

  function renderSettingsPage(state) {
    var s = state.settings;
    var pol = s.null_policy;
    var tolParse = parseColumnTolerances(s.column_tolerances);
    var canRun = state.server.available && (state.lastRequest || state.sources.study || state.sources.baseline);
    return (
      '<section class="dw-panel dw-pad"><h2>Tolerance</h2>' +
      '<div class="dw-field dw-inline">Numbers are equal when they differ by at most ' +
      '<input class="dw-input dw-num-input" type="number" step="any" min="0" data-bind="settings.rel_tol_percent" value="' + escapeHtml(s.rel_tol_percent) + '"> %' +
      ' <span class="dw-muted">(relative; standard 0.01%)</span></div>' +
      '<div class="dw-field dw-inline">…or by at most <input class="dw-input dw-num-input" type="number" step="any" min="0" data-bind="settings.abs_tol" value="' + escapeHtml(s.abs_tol) + '"> absolute <span class="dw-muted">(for values at or near zero)</span></div>' +
      '<div class="dw-field"><label>Per-column tolerances (one per line: <code>AVAL = 0.5%</code>, <code>CHG = abs 0.01</code>, <code>ADTTE.AVAL = 0.1%</code>)</label>' +
      '<textarea class="dw-input" rows="3" data-bind="settings.column_tolerances">' + escapeHtml(s.column_tolerances) + "</textarea>" +
      (tolParse.errors.length ? '<p class="dw-warn-text">' + tolParse.errors.map(escapeHtml).join("<br>") + "</p>" : "") + "</div>" +
      "</section>" +
      '<section class="dw-panel dw-pad"><h2>Filter condition</h2>' +
      '<div class="dw-pathrow"><input class="dw-input dw-grow dw-mono" type="text" data-bind="settings.filter" value="' + escapeHtml(s.filter) + '" placeholder=\'e.g. SAFFL == "Y" and PARAMCD in ("ALT", "CRP")\'>' +
      '<button type="button" class="zl-btn" data-action="check-filter">Check</button></div>' +
      '<p class="dw-muted">Only rows matching the condition are compared (on both sides). Datasets without the referenced columns are compared in full. Examples: ' +
      ['SAFFL == "Y"', 'AVISITN > 0', 'PARAMCD in ("ALT", "CRP")', 'ADT >= "2024-03-01"', "AVAL is not None"].map(function (ex) {
        return '<button type="button" class="dw-chip" data-action="filter-example" data-value="' + escapeHtml(ex) + '">' + escapeHtml(ex) + "</button>";
      }).join(" ") + "</p>" +
      (state.filterCheck ? '<p class="' + (state.filterCheck.ok ? "dw-ok-text" : "dw-warn-text") + '">' + escapeHtml(state.filterCheck.text) + "</p>" : "") +
      "</section>" +
      '<section class="dw-panel dw-pad"><h2>Missing, empty and zero values</h2>' +
      '<div class="dw-field"><b>Empty text ("")</b> ' + radio("settings.null_policy.empty", "na", pol.empty, "is missing (NA)") + radio("settings.null_policy.empty", "value", pol.empty, "is a value (\"\" ≠ NA)") + "</div>" +
      '<div class="dw-field"><b>Zero (0)</b> ' + radio("settings.null_policy.zero", "value", pol.zero, "is a number") + radio("settings.null_policy.zero", "na", pol.zero, "is missing (0 = NA)") + "</div>" +
      '<div class="dw-field"><b>Missing vs missing</b> ' + radio("settings.null_policy.na_vs_na", "equal", pol.na_vs_na, "equal") + radio("settings.null_policy.na_vs_na", "different", pol.na_vs_na, "reported as a difference") + "</div>" +
      '<div class="dw-field"><label>Text codes that mean missing</label><input class="dw-input" type="text" data-bind="settings.null_policy.na_values" value="' + escapeHtml((pol.na_values || []).join(", ")) + '" placeholder=". , NA, N/A"></div>' +
      "</section>" +
      '<section class="dw-panel dw-pad"><h2>Columns &amp; checks</h2>' +
      '<div class="dw-field"><label>Leave these columns out of the comparison</label><input class="dw-input" type="text" data-bind="settings.exclude_columns" value="' + escapeHtml(s.exclude_columns) + '" placeholder="e.g. DTHDTF, LBSEQ"></div>' +
      '<label class="dw-check"><input type="checkbox" data-bind="settings.infer_types"' + (s.infer_types ? " checked" : "") + "> Read numbers in files without a bundled spec as numbers</label>" +
      '<label class="dw-check"><input type="checkbox" data-bind="settings.contracts"' + (s.contracts ? " checked" : "") + "> Validate data contracts</label>" +
      '<label class="dw-check"><input type="checkbox" data-bind="settings.apply_rules"' + (s.apply_rules ? " checked" : "") + "> Apply YAML rule packs</label>" +
      "</section>" +
      '<section class="dw-panel dw-pad"><p><b>Current settings:</b> ' + escapeHtml(settingsSummary(s)) + "</p>" +
      '<div class="dw-actions-row">' +
      '<button type="button" class="zl-btn dw-primary" data-action="apply-settings"' + (canRun ? "" : " disabled") + ">Apply &amp; run again</button>" +
      '<button type="button" class="zl-btn" data-action="reset-settings">Reset to standard (0.01%)</button>' +
      (canRun ? "" : '<span class="dw-muted">' + (state.server.available ? "Choose data on the Data page first." : "Running needs the local engine (serve).") + "</span>") +
      "</div></section>"
    );
  }

  // -- Results ---------------------------------------------------------------

  function renderDatasetBar(state) {
    var names = Object.keys((state.report && state.report.datasets) || {});
    var dsPills = names.map(function (name) {
      var entry = state.report.datasets[name];
      var v = String(entry.verdict || "").toLowerCase();
      var dot = v === "pass" ? "dw-dot-pass" : (v === "warn" ? "dw-dot-warn" : "dw-dot-fail");
      var active = state.activeDataset === name ? " is-active" : "";
      return '<button type="button" class="dw-pill' + active + '" data-action="ds" data-ds="' + escapeHtml(name) + '">' +
        '<span class="dw-pill-dot ' + dot + '"></span>' + escapeHtml(name) + "</button>";
    }).join("");
    var extra = availableDomains(state);
    var domainPicker = "";
    if (extra.length) {
      domainPicker =
        '<select id="domain-add" class="dw-select" aria-label="Add a domain" data-action="domain-add">' +
        '<option value="">' + (state.loadingDomain ? "Loading " + escapeHtml(state.loadingDomain) + "..." : "+ Add domain (" + extra.length + ")") + "</option>" +
        extra.map(function (c) {
          return '<option value="' + escapeHtml(c.name) + '">' + escapeHtml(c.name + " - " + c.label + " [" + c.structure + "]") + "</option>";
        }).join("") +
        (extra.length > 1 ? '<option value="__all__">Load all ' + extra.length + " domains</option>" : "") +
        "</select>";
    }
    var tabs = [
      { id: "overview", label: "Overview", show: names.length },
      { id: "variables", label: "Variables", show: names.length },
      { id: "cells", label: "Cell Diffs", show: names.length },
      { id: "rows", label: "Row Diffs", show: names.length },
      { id: "rules", label: "Rules", show: names.length },
      { id: "contracts", label: "Contracts", show: names.length || !(state.report && state.report.drift) },
      { id: "profiles", label: "Column Profiles", show: names.length },
      { id: "drift", label: "Cut Drift", show: !!(state.report && state.report.drift) },
    ].filter(function (t) { return t.show; });
    return (
      '<div class="dw-bar"><div class="dw-ds-pills" role="group" aria-label="Datasets">' +
      (dsPills || '<span class="dw-subtitle">' + (state.report && state.report.drift ? "Data-cut drift report" : "Contract-only report") + "</span>") +
      domainPicker + "</div>" +
      '<div class="dw-tabs" role="tablist">' + tabs.map(function (t) {
        return '<button type="button" class="dw-tab' + (state.activeTab === t.id ? " is-active" : "") + '" data-action="tab" data-tab="' + t.id + '">' + escapeHtml(t.label) + "</button>";
      }).join("") + "</div></div>"
    );
  }

  function renderKpis(state) {
    var report = state.report;
    var dsEntry = currentDatasetEntry(state);
    var summary = (report && report.summary) || {};
    var issues = collectContractIssues(report, dsEntry);
    var errCount = issues.filter(function (i) { return i.severity === "error"; }).length;
    var warnCount = issues.filter(function (i) { return i.severity === "warning"; }).length;
    if (!dsEntry) {
      return (
        '<section class="dw-kpi-grid">' +
        kpiCard("Verdict", (report && report.verdict) || "UNKNOWN", report && report.drift ? "Data-cut drift" : "Contract validation") +
        kpiCard("Datasets", formatNumber(summary.dataset_count), "compared") +
        kpiCard("Drift alerts", formatNumber(summary.drift_alerts || 0), "threshold breaches", report && report.drift ? "tab" : "", ' data-tab="drift"') +
        kpiCard("Contract findings", formatNumber(errCount) + " err / " + formatNumber(warnCount) + " warn", "schema checks", "tab", ' data-tab="contracts"') +
        "</section>"
      );
    }
    var diff = dsEntry.diff;
    var rows = diff.rows;
    var vars = diff.variables;
    var naEq = Object.values(diff.by_variable || {}).reduce(function (a, v) { return a + (v.na_equalized || 0); }, 0);
    var rules = dsEntry.rules || {};
    var ds = ' data-ds="' + escapeHtml(state.activeDataset) + '"';
    return (
      '<section class="dw-kpi-grid">' +
      kpiCard("Dataset verdict", dsEntry.verdict,
        "Key: " + escapeHtml(keyColumnsOf(diff).join(" + ")) + " | " + escapeHtml(toleranceSummary(diff)),
        "detail", ' data-detail="dataset"' + ds) +
      kpiCard("Rows aligned", formatNumber(rows.matched) + " / " + formatNumber(rows.baseline),
        "+" + rows.added + " added, -" + rows.removed + " removed, ~" + rows.changed + " changed",
        "detail", ' data-detail="rows"' + ds) +
      kpiCard("Variable parity", formatNumber(vars.equal) + " / " + formatNumber(vars.compared),
        vars.unequal + " variable(s) differ", "tab", ' data-tab="variables"') +
      kpiCard("Cell differences", formatNumber(diff.total_cell_diffs),
        formatNumber(diff.values_compared) + " values compared" +
          (diff.values_within_tolerance ? " · " + formatNumber(diff.values_within_tolerance) + " equal within tolerance" : "") +
          (naEq ? " · " + formatNumber(naEq) + " via missing-value rule" : ""),
        "detail", ' data-detail="cells"' + ds) +
      kpiCard("Rules", rules.findings ? formatNumber(rules.violation_count) + " violation(s)" : "not run",
        rules.findings ? formatNumber((rules.counts || {}).pass) + " rule checks passed" : "no YAML rule packs",
        rules.findings ? "tab" : "", ' data-tab="rules"') +
      kpiCard("Contract & rule findings", formatNumber(errCount) + " err / " + formatNumber(warnCount) + " warn",
        dsEntry.rules ? "Schema, ADaM & YAML rule checks" : "Schema & ADaM checks", "tab", ' data-tab="contracts"') +
      "</section>"
    );
  }

  function renderOverviewTab(state, dsEntry) {
    var report = state.report;
    var names = Object.keys(report.datasets || {});
    var exp = explainDataset(dsEntry);
    var settings = dsEntry.settings || {};
    var meta = report.metadata || {};
    var sources = meta.sources || {};
    var bundle = names.length > 1
      ? '<section class="dw-panel"><div class="dw-panel-head"><h2>All datasets (' + names.length + ")</h2></div>" +
        '<div class="dw-table-wrap"><table class="dw-table"><thead><tr><th>Dataset</th><th>Verdict</th><th class="dw-num">Matched</th><th class="dw-num">Added</th><th class="dw-num">Removed</th><th class="dw-num">Cell diffs</th><th class="dw-num">Within tol.</th><th class="dw-num">Rule violations</th></tr></thead><tbody>' +
        names.map(function (n) {
          var e = report.datasets[n];
          var r = e.diff.rows;
          return '<tr class="dw-rowlink" data-action="ds" data-ds="' + escapeHtml(n) + '"><td class="dw-mono">' + escapeHtml(n) + '</td><td><span class="' + badgeClass(e.verdict) + '">' + escapeHtml(e.verdict) + "</span></td>" +
            '<td class="dw-num">' + formatNumber(r.matched) + '</td><td class="dw-num">' + formatNumber(r.added) + '</td><td class="dw-num">' + formatNumber(r.removed) +
            '</td><td class="dw-num">' + formatNumber(e.diff.total_cell_diffs) + '</td><td class="dw-num">' + formatNumber(e.diff.values_within_tolerance || 0) +
            '</td><td class="dw-num">' + formatNumber((e.rules || {}).violation_count || 0) + "</td></tr>";
        }).join("") + "</tbody></table></div></section>"
      : "";
    var settingRows = [
      ["Key", keyColumnsOf(dsEntry.diff).join(" + ")],
      ["Tolerance", toleranceSummary(dsEntry.diff)],
      ["Filter", settings.row_filter ? settings.row_filter.expression + (settings.row_filter.applied ? "" : " (not applied: " + settings.row_filter.reason + ")") : "none"],
      ["Missing values", settings.null_policy ? "empty " + settings.null_policy.empty + ", zero " + settings.null_policy.zero + ", NA vs NA " + settings.null_policy.na_vs_na + (settings.null_policy.na_values.length ? ", codes " + settings.null_policy.na_values.join(" ") : "") : "engine defaults"],
      ["Excluded columns", (settings.excluded_columns || []).join(", ") || "none"],
      ["Rule packs", (settings.rule_packs || []).join(", ") || "none"],
    ];
    if (sources.baseline) settingRows.unshift(["Candidate", sources.candidate], ["Baseline", sources.baseline]);
    return (
      '<section class="dw-panel dw-pad dw-explain">' +
      "<h2>What happened in " + escapeHtml(state.activeDataset) + ' <span class="' + badgeClass(exp.verdict) + '">' + escapeHtml(exp.verdict) + "</span></h2>" +
      (exp.reasons.length ? '<p class="dw-muted">Verdict driven by: ' + escapeHtml(exp.reasons.join(", ")) + "</p>" : "") +
      "<ul>" + exp.sentences.map(function (t) { return "<li>" + escapeHtml(t) + "</li>"; }).join("") + "</ul>" +
      '<p><button type="button" class="zl-btn" data-action="detail" data-detail="dataset" data-ds="' + escapeHtml(state.activeDataset) + '">Open the full explanation</button></p>' +
      "</section>" +
      '<section class="dw-panel dw-pad"><h3>How it was compared</h3><table class="dw-kv">' +
      settingRows.map(function (r) { return "<tr><th>" + escapeHtml(r[0]) + "</th><td>" + escapeHtml(r[1]) + "</td></tr>"; }).join("") +
      "</table></section>" + bundle
    );
  }

  function renderVariablesTab(state, dsEntry) {
    var diff = dsEntry.diff;
    var hidden = hiddenFor(state, state.activeDataset);
    var rows = filterVariables(diff.by_variable, state.varStatusFilter, state.varQuery, hidden);
    var body = rows.map(function (v) {
      var pct = Math.max(0, Math.min(100, Math.round((v.match_rate || 0) * 100)));
      var fillCls = v.status === "equal" ? "" : (pct > 80 ? " is-warn" : " is-fail");
      var exampleHtml = "";
      if (Array.isArray(v.examples) && v.examples.length) {
        exampleHtml = renderValueChip(v.examples[0].baseline, "base") + " &rarr; " + renderValueChip(v.examples[0].candidate, "cand");
      }
      return (
        '<tr class="dw-rowlink" data-action="detail" data-detail="variable" data-ds="' + escapeHtml(state.activeDataset) + '" data-id="' + escapeHtml(v.column) + '">' +
        '<td class="dw-mono">' + escapeHtml(v.column) + "</td>" +
        "<td>" + escapeHtml(v.label || "") + "</td>" +
        '<td><span class="' + badgeClass(v.status) + '">' + escapeHtml(v.status) + "</span></td>" +
        '<td class="dw-num">' + formatNumber(v.diff_count) + "</td>" +
        '<td class="dw-num"><span class="dw-meter"><span class="dw-meter-fill' + fillCls + '" style="width:' + pct + '%"></span></span>' + formatPercent(v.match_rate) + "</td>" +
        "<td>" + renderBadges(toleranceBadges(v)) + "</td>" +
        "<td>" + exampleHtml + "</td></tr>"
      );
    }).join("");
    return (
      '<section class="dw-panel"><div class="dw-panel-head"><h2>Variables (' + rows.length + " shown)</h2>" +
      '<div class="dw-controls">' + renderColumnChooser(state, state.activeDataset, dsEntry) +
      '<select class="dw-select" data-bind="varStatusFilter" aria-label="Filter variable status">' +
      optionTag("all", "All statuses", state.varStatusFilter) +
      optionTag("different", "Different / missing only", state.varStatusFilter) +
      optionTag("equal", "Equal only", state.varStatusFilter) +
      optionTag("tolerance", "Equal within tolerance", state.varStatusFilter) +
      optionTag("missing", "Missing columns", state.varStatusFilter) +
      "</select>" +
      '<input class="dw-input" type="search" data-bind="varQuery" data-live="1" placeholder="Search variable or label..." value="' + escapeHtml(state.varQuery) + '">' +
      "</div></div>" +
      '<div class="dw-table-wrap">' + (rows.length
        ? '<table class="dw-table"><thead><tr><th>Variable</th><th>Label</th><th>Status</th><th class="dw-num">Diffs</th><th class="dw-num">Match rate</th><th>Tolerance</th><th>Sample diff</th></tr></thead><tbody>' + body + "</tbody></table>"
        : '<div class="dw-empty">No variables match the active filter.</div>') + "</div>" +
      '<p class="dw-muted dw-pad-x">Click a variable to see where its mismatches are.</p></section>'
    );
  }

  function renderCellsTab(state, dsEntry) {
    var diff = dsEntry.diff;
    var keys = keyColumnsOf(diff);
    var hidden = hiddenFor(state, state.activeDataset);
    var cols = Object.keys(diff.by_variable || {}).filter(function (c) { return (diff.by_variable[c].diff_count || 0) > 0; });
    var filtered = filterCellDiffs(diff.cell_diffs, { query: state.cellQuery, column: state.cellColumn, kind: state.cellKind, hidden: hidden });
    var capped = filtered.slice(0, 500);
    var body = capped.map(function (c, i) {
      var deltaTxt = c.numeric_delta === null || c.numeric_delta === undefined ? "-" : (c.numeric_delta > 0 ? "+" : "") + formatSig(c.numeric_delta, 6);
      return (
        '<tr class="dw-rowlink" data-action="detail" data-detail="row" data-ds="' + escapeHtml(state.activeDataset) + '" data-id="' + escapeHtml(c.key) + '">' +
        keyTuple(c, keys).map(function (t) { return '<td class="dw-mono">' + escapeHtml(formatValue(t.value)) + "</td>"; }).join("") +
        '<td class="dw-mono">' + escapeHtml(c.column) + "</td>" +
        '<td><span class="' + badgeClass(c.kind === "value_changed" ? "changed" : c.kind) + '">' + escapeHtml(c.kind) + "</span></td>" +
        "<td>" + renderValueChip(c.baseline, "base") + "</td><td>" + renderValueChip(c.candidate, "cand") + "</td>" +
        '<td class="dw-num">' + escapeHtml(deltaTxt) + "</td></tr>"
      );
    }).join("");
    var truncated = diff.truncated && diff.truncated.cell_diffs
      ? '<p class="dw-warn-text dw-pad-x">This report lists ' + formatNumber(diff.truncated.cell_diffs.shown) + " of " + formatNumber(diff.truncated.cell_diffs.total) + " cell differences.</p>" : "";
    return (
      '<section class="dw-panel"><div class="dw-panel-head"><h2>Cell diffs (' + formatNumber(filtered.length) + (filtered.length > 500 ? ", showing first 500" : "") + ")</h2>" +
      '<div class="dw-controls">' + renderColumnChooser(state, state.activeDataset, dsEntry) +
      '<select class="dw-select" data-bind="cellColumn" aria-label="Filter column"><option value="">All columns (' + cols.length + ")</option>" +
      cols.map(function (c) { return optionTag(c, c, state.cellColumn); }).join("") + "</select>" +
      '<select class="dw-select" data-bind="cellKind" aria-label="Filter diff kind">' + optionTag("", "All kinds", state.cellKind) +
      Object.keys(KIND_TEXT).map(function (k) { return optionTag(k, KIND_TEXT[k], state.cellKind); }).join("") + "</select>" +
      '<input class="dw-input" type="search" data-bind="cellQuery" data-live="1" placeholder="Search key, column, value..." value="' + escapeHtml(state.cellQuery) + '">' +
      "</div></div>" + truncated +
      '<div class="dw-table-wrap">' + (capped.length
        ? '<table class="dw-table"><thead><tr>' + keys.map(function (k) { return '<th class="dw-keycol">' + escapeHtml(k) + "</th>"; }).join("") +
          '<th>Column</th><th>Kind</th><th>Baseline</th><th>Candidate</th><th class="dw-num">Delta</th></tr></thead><tbody>' + body + "</tbody></table>"
        : '<div class="dw-empty">No cell-level differences match the current filter.</div>') + "</div></section>"
    );
  }

  function renderRowsTab(state, dsEntry) {
    var diff = dsEntry.diff;
    var keys = keyColumnsOf(diff);
    var q = (state.rowQuery || "").trim().toLowerCase();
    var rows = (diff.row_diffs || []).filter(function (r) {
      if (state.rowStatusFilter !== "all" && r.status !== state.rowStatusFilter) return false;
      if (!q) return true;
      var kv = r.key_values ? Object.keys(r.key_values).map(function (k) { return r.key_values[k]; }).join(" ") : "";
      return [r.key, kv, r.status, (r.changed_columns || []).join(" ")].join(" ").toLowerCase().indexOf(q) !== -1;
    });
    var body = rows.slice(0, 300).map(function (r) {
      var summaryTxt = r.status === "changed" ? (r.changed_columns || []).join(", ") : (r.status === "added" ? "Present only in candidate" : "Present only in baseline");
      return '<tr class="dw-rowlink" data-action="detail" data-detail="row" data-ds="' + escapeHtml(state.activeDataset) + '" data-id="' + escapeHtml(r.key) + '">' +
        keyTuple(r, keys).map(function (t) { return '<td class="dw-mono">' + escapeHtml(formatValue(t.value)) + "</td>"; }).join("") +
        '<td><span class="' + badgeClass(r.status) + '">' + escapeHtml(r.status) + '</span></td><td class="dw-mono">' + escapeHtml(summaryTxt) + "</td></tr>";
    }).join("");
    return (
      '<section class="dw-panel"><div class="dw-panel-head"><h2>Row diffs (' + formatNumber(rows.length) + ")</h2>" +
      '<div class="dw-controls">' + renderColumnChooser(state, state.activeDataset, dsEntry) +
      '<select class="dw-select" data-bind="rowStatusFilter" aria-label="Filter row status">' +
      optionTag("all", "All row diffs", state.rowStatusFilter) + optionTag("changed", "Changed rows", state.rowStatusFilter) +
      optionTag("added", "Added rows", state.rowStatusFilter) + optionTag("removed", "Removed rows", state.rowStatusFilter) + "</select>" +
      '<input class="dw-input" type="search" data-bind="rowQuery" data-live="1" placeholder="Search key or column..." value="' + escapeHtml(state.rowQuery) + '">' +
      "</div></div>" +
      '<div class="dw-table-wrap">' + (rows.length
        ? '<table class="dw-table"><thead><tr>' + keys.map(function (k) { return '<th class="dw-keycol">' + escapeHtml(k) + "</th>"; }).join("") + "<th>Status</th><th>Changed columns / notes</th></tr></thead><tbody>" + body + "</tbody></table>"
        : '<div class="dw-empty">All rows match cleanly (no added, removed, or changed records).</div>') + "</div>" +
      '<p class="dw-muted dw-pad-x">Click a record to compare it side by side.</p></section>'
    );
  }

  function renderRulesTab(state, dsEntry) {
    if (!dsEntry.rules) {
      return '<section class="dw-panel dw-pad"><h2>Rules</h2><p>No YAML rule packs were applied to this comparison. Add packs on the Data page (or <code>--rules</code> on the command line).</p></section>';
    }
    var list = ruleFindingsList(dsEntry, state.ruleFilter);
    var counts = dsEntry.rules.counts || {};
    var body = list.map(function (f, i) {
      return '<tr class="dw-rowlink" data-action="detail" data-detail="rule" data-ds="' + escapeHtml(state.activeDataset) + '" data-id="' + escapeHtml(f.rule_id + "|" + f.side) + '">' +
        '<td class="dw-mono">' + escapeHtml(f.rule_id) + "</td><td>" + escapeHtml(f.rule_type) + "</td><td>" + escapeHtml(f.side) + "</td>" +
        '<td><span class="' + badgeClass(f.status === "fail" || f.status === "error" ? (f.effective_severity || f.severity) : f.status) + '">' + escapeHtml(f.status) + "</span></td>" +
        '<td><span class="' + badgeClass(f.effective_severity || f.severity) + '">' + escapeHtml(f.effective_severity || f.severity) + "</span></td>" +
        '<td class="dw-num">' + formatNumber(f.checked) + '</td><td class="dw-num">' + formatNumber(f.failed) + "</td>" +
        "<td>" + escapeHtml(f.description || f.message) + "</td></tr>";
    }).join("");
    return (
      '<section class="dw-panel"><div class="dw-panel-head"><h2>YAML rule findings</h2>' +
      '<div class="dw-controls"><span class="dw-muted">' + formatNumber(counts.pass) + " pass · " + formatNumber(counts.fail) + " fail · " + formatNumber(counts.error) + " error · " + formatNumber(counts.not_applicable) + " n/a · packs: " + escapeHtml((dsEntry.rules.packs || []).join(", ")) + "</span>" +
      '<select class="dw-select" data-bind="ruleFilter">' + optionTag("violations", "Violations", state.ruleFilter) + optionTag("all", "All findings", state.ruleFilter) +
      optionTag("pass", "Passed", state.ruleFilter) + optionTag("not_applicable", "Not applicable", state.ruleFilter) + "</select></div></div>" +
      '<div class="dw-table-wrap">' + (list.length
        ? '<table class="dw-table"><thead><tr><th>Rule</th><th>Type</th><th>Side</th><th>Status</th><th>Severity</th><th class="dw-num">Checked</th><th class="dw-num">Failed</th><th>What it checks</th></tr></thead><tbody>' + body + "</tbody></table>"
        : '<div class="dw-empty">No findings match this filter.</div>') + "</div></section>"
    );
  }

  function renderContractsTab(state, dsEntry) {
    var issues = collectContractIssues(state.report, dsEntry);
    var body = issues.map(function (i) {
      return "<tr><td>" + escapeHtml(i.scope) + '</td><td class="dw-mono">' + escapeHtml(i.dataset) + '</td><td><span class="' + badgeClass(i.severity) + '">' + escapeHtml(i.severity) +
        '</span></td><td class="dw-mono">' + escapeHtml(i.rule) + '</td><td class="dw-mono">' + escapeHtml(i.column || "-") + "</td><td>" + escapeHtml(i.message) + "</td></tr>";
    }).join("");
    return (
      '<section class="dw-panel"><div class="dw-panel-head"><h2>Data contract &amp; rule findings (' + issues.length + ")</h2></div>" +
      '<div class="dw-table-wrap">' + (issues.length
        ? '<table class="dw-table"><thead><tr><th>Scope</th><th>Dataset</th><th>Severity</th><th>Rule</th><th>Column</th><th>Message</th></tr></thead><tbody>' + body + "</tbody></table>"
        : '<div class="dw-empty">All contract checks passed with zero errors or warnings.</div>') + "</div></section>"
    );
  }

  function renderProfilesTab(state, dsEntry) {
    if (!dsEntry.diff.profiles) return '<div class="dw-panel"><div class="dw-empty">Column profiles are not included in this report.</div></div>';
    var hidden = hiddenFor(state, state.activeDataset);
    var baseMap = {};
    (dsEntry.diff.profiles.baseline || []).forEach(function (p) { baseMap[p.column] = p; });
    var candMap = {};
    (dsEntry.diff.profiles.candidate || []).forEach(function (p) { candMap[p.column] = p; });
    var allCols = Array.from(new Set(Object.keys(baseMap).concat(Object.keys(candMap))));
    var q = (state.profileQuery || "").trim().toLowerCase();
    var cols = allCols.filter(function (c) {
      if (hidden[c]) return false;
      if (!q) return true;
      var lbl = (baseMap[c] && baseMap[c].label) || (candMap[c] && candMap[c].label) || "";
      return c.toLowerCase().indexOf(q) !== -1 || lbl.toLowerCase().indexOf(q) !== -1;
    });
    function summarize(p) {
      if (!p) return '<span class="dw-val dw-val-null">MISSING</span>';
      if (p.range) return '<span class="dw-mono">[' + escapeHtml(p.range[0]) + " .. " + escapeHtml(p.range[1]) + "]</span>";
      if (Array.isArray(p.top_values) && p.top_values.length) {
        return p.top_values.slice(0, 3).map(function (kv) { return escapeHtml(kv[0]) + " (" + kv[1] + ")"; }).join(", ");
      }
      return "-";
    }
    var body = cols.map(function (c) {
      var bp = baseMap[c];
      var cp = candMap[c];
      return '<tr><td class="dw-mono">' + escapeHtml(c) + "</td><td>" + escapeHtml((bp && bp.label) || (cp && cp.label) || "") + '</td><td class="dw-mono">' +
        escapeHtml((bp && bp.inferred_type) || (cp && cp.inferred_type) || "-") + '</td><td class="dw-num">' + escapeHtml(bp ? bp.filled + "/" + (bp.filled + bp.missing) : "-") +
        '</td><td class="dw-num">' + escapeHtml(cp ? cp.filled + "/" + (cp.filled + cp.missing) : "-") + "</td><td>" + summarize(bp) + "</td><td>" + summarize(cp) + "</td></tr>";
    }).join("");
    return (
      '<section class="dw-panel"><div class="dw-panel-head"><h2>Column profiles (' + cols.length + ")</h2>" +
      '<div class="dw-controls">' + renderColumnChooser(state, state.activeDataset, dsEntry) +
      '<input class="dw-input" type="search" data-bind="profileQuery" data-live="1" placeholder="Search column..." value="' + escapeHtml(state.profileQuery) + '"></div></div>' +
      '<div class="dw-table-wrap"><table class="dw-table"><thead><tr><th>Column</th><th>Label</th><th>Type</th><th class="dw-num">Base filled</th><th class="dw-num">Cand filled</th><th>Baseline summary</th><th>Candidate summary</th></tr></thead><tbody>' + body + "</tbody></table></div></section>"
    );
  }

  function barRow(label, bars, fmt, title) {
    return '<div class="dw-trend" title="' + escapeHtml(title || "") + '"><span class="dw-trend-label">' + escapeHtml(label) + "</span>" +
      bars.map(function (b) {
        return '<span class="dw-trend-bar"><span class="dw-trend-fill" style="width:' + b.pct + '%"></span><span class="dw-trend-val">' + escapeHtml(fmt(b.value)) + "</span></span>";
      }).join("") + "</div>";
  }

  function renderDriftTab(state) {
    var drift = state.report.drift;
    var names = Object.keys(drift.datasets || {});
    var active = state.driftDataset && drift.datasets[state.driftDataset] ? state.driftDataset : names[0];
    var ds = drift.datasets[active];
    var alerts = (drift.alerts || []).map(function (a, i) {
      return '<tr class="dw-rowlink" data-action="detail" data-detail="alert" data-id="' + i + '"><td><span class="' + badgeClass(a.severity) + '">' + escapeHtml(a.severity) + '</span></td><td class="dw-mono">' + escapeHtml(a.id) + "</td>" +
        '<td class="dw-mono">' + escapeHtml(a.dataset + (a.column ? "." + a.column : "") + (a.group ? " [" + groupText(a.group) + "]" : "")) + "</td><td>" + escapeHtml(a.from_cut + " → " + a.to_cut) + "</td>" +
        "<td>" + escapeHtml(a.metric) + '</td><td class="dw-num">' + escapeHtml(formatSig(a.value, 4)) + "</td><td>" + escapeHtml(a.limit) + "</td></tr>";
    }).join("");
    var head = '<div class="dw-trend-head"><span class="dw-trend-label"></span>' + drift.cuts.map(function (c) { return '<span class="dw-trend-bar dw-trend-cut">' + escapeHtml(c) + "</span>"; }).join("") + "</div>";
    var cohort = cohortSteps(ds).map(function (s) {
      return '<div class="dw-cohort"><span class="dw-trend-label">' + escapeHtml(s.cut) + '</span><span class="dw-stack">' +
        '<span class="dw-stack-retained" style="width:' + s.retainedPct + '%" title="retained ' + s.retained + '"></span>' +
        '<span class="dw-stack-new" style="width:' + s.addedPct + '%" title="new ' + s.added + '"></span>' +
        '<span class="dw-stack-lost" style="width:' + s.lostPct + '%" title="lost ' + s.lost + '"></span></span>' +
        '<span class="dw-muted">' + formatNumber(s.subjects) + " subjects · +" + s.added + " new · −" + s.lost + " lost" +
        (s.discontinued !== null && s.discontinued !== undefined ? " · " + s.discontinued + " newly discontinued" : "") +
        (s.attrition !== null && s.attrition !== undefined ? " · attrition " + formatPercent(s.attrition) : "") + "</span></div>";
    }).join("");
    var numeric = (ds.numeric || []).map(function (n, i) {
      var means = n.stats.map(function (x) { return x ? x.mean : null; });
      var lastPsi = n.comparisons.filter(function (c) { return c.against === "previous"; }).slice(-1)[0];
      var label = n.column + (n.group ? " [" + groupText(n.group) + "]" : "");
      return '<div class="dw-trendline">' + barRow(label, trendBars(means), function (v) { return formatSig(v); }, "mean per cut") +
        '<span class="dw-spark-wrap">' + sparklineSvg(means) + "</span>" +
        (lastPsi && lastPsi.psi !== null ? '<span class="' + (lastPsi.psi > 0.25 ? "dw-badge dw-badge-fail" : lastPsi.psi > 0.1 ? "dw-badge dw-badge-warn" : "dw-badge dw-badge-pass") + '">PSI ' + formatSig(lastPsi.psi, 3) + "</span>" : "") + "</div>";
    }).join("");
    var nulls = Object.keys(ds.nulls || {}).filter(function (c) { return (ds.nulls[c] || []).some(function (r) { return r; }); }).map(function (c) {
      return barRow(c, ds.nulls[c].map(function (r) { return { value: r, pct: r === null ? 0 : Math.round(r * 1000) / 10 }; }), function (v) { return v === null ? "-" : formatPercent(v); }, "missing rate per cut");
    }).join("");
    var cats = (ds.categorical || []).filter(function (c) {
      return c.comparisons.some(function (x) { return x.category_shift > 0.05 || x.new_categories || x.lost_categories; });
    }).map(function (c) {
      var label = c.column + (c.group ? " [" + groupText(c.group) + "]" : "");
      var allCats = [];
      c.shares.forEach(function (sh) { Object.keys(sh || {}).forEach(function (k) { if (allCats.indexOf(k) === -1) allCats.push(k); }); });
      return '<div class="dw-catblock"><div class="dw-mono">' + escapeHtml(label) + "</div>" + c.shares.map(function (sh, i) {
        return '<div class="dw-cohort"><span class="dw-trend-label">' + escapeHtml(drift.cuts[i]) + '</span><span class="dw-stack">' +
          allCats.map(function (k, j) {
            var v = (sh || {})[k] || 0;
            return v ? '<span class="dw-cat dw-cat-' + (j % 6) + '" style="width:' + (v * 100).toFixed(1) + '%" title="' + escapeHtml(k + ": " + formatPercent(v)) + '"></span>' : "";
          }).join("") + "</span></div>";
      }).join("") + '<div class="dw-legend">' + allCats.map(function (k, j) { return '<span><i class="dw-cat dw-cat-' + (j % 6) + '"></i>' + escapeHtml(k) + "</span>"; }).join("") + "</div></div>";
    }).join("");
    return (
      '<section class="dw-panel"><div class="dw-panel-head"><h2>Cut drift: ' + escapeHtml(drift.cuts.join(" → ")) + ' <span class="' + badgeClass(drift.verdict) + '">' + escapeHtml(drift.verdict) + "</span></h2>" +
      '<div class="dw-controls"><span class="dw-muted">thresholds: ' + escapeHtml(drift.thresholds_source || "") + "</span></div></div>" +
      '<div class="dw-table-wrap">' + (alerts
        ? '<table class="dw-table"><thead><tr><th>Severity</th><th>Alert</th><th>Where</th><th>Cuts</th><th>Metric</th><th class="dw-num">Value</th><th>Limit</th></tr></thead><tbody>' + alerts + "</tbody></table>"
        : '<div class="dw-empty">No drift threshold was exceeded.</div>') + "</div></section>" +
      '<section class="dw-panel dw-pad"><div class="dw-ds-pills">' + names.map(function (n) {
        return '<button type="button" class="dw-pill' + (n === active ? " is-active" : "") + '" data-action="drift-ds" data-ds="' + escapeHtml(n) + '">' + escapeHtml(n) + "</button>";
      }).join("") + "</div>" +
      "<h3>Cohort</h3>" + cohort + '<div class="dw-legend"><span><i class="dw-stack-retained"></i>retained</span><span><i class="dw-stack-new"></i>new</span><span><i class="dw-stack-lost"></i>lost</span></div>' +
      (numeric ? "<h3>Numeric trends (mean per cut)" + (ds.groups_by && ds.groups_by.length ? " by " + escapeHtml(ds.groups_by.join(", ")) : "") + "</h3>" + head + numeric : "") +
      (cats ? "<h3>Category shares</h3>" + cats : "") +
      (nulls ? "<h3>Missing values</h3>" + head + nulls : "") +
      "</section>"
    );
  }

  // -- Detail panel ------------------------------------------------------------

  function findRowDiff(entry, key) {
    var list = (entry && entry.diff && entry.diff.row_diffs) || [];
    for (var i = 0; i < list.length; i++) if (String(list[i].key) === String(key)) return list[i];
    var cells = ((entry && entry.diff && entry.diff.cell_diffs) || []).filter(function (c) { return String(c.key) === String(key); });
    if (cells.length) {
      return { key: key, key_values: cells[0].key_values, status: "changed", changed_columns: cells.map(function (c) { return c.column; }), cell_diffs: cells,
               baseline_row: null, candidate_row: null };
    }
    return null;
  }

  function renderMismatchTable(ds, entry, cells, limit) {
    var keys = keyColumnsOf(entry.diff);
    return '<table class="dw-table"><thead><tr>' + keys.map(function (k) { return '<th class="dw-keycol">' + escapeHtml(k) + "</th>"; }).join("") +
      '<th>Column</th><th>Kind</th><th>Baseline</th><th>Candidate</th><th class="dw-num">Delta</th></tr></thead><tbody>' +
      cells.slice(0, limit || 200).map(function (c) {
        return '<tr class="dw-rowlink" data-action="detail" data-detail="row" data-ds="' + escapeHtml(ds) + '" data-id="' + escapeHtml(c.key) + '">' +
          keyTuple(c, keys).map(function (t) { return '<td class="dw-mono">' + escapeHtml(formatValue(t.value)) + "</td>"; }).join("") +
          '<td class="dw-mono">' + escapeHtml(c.column) + "</td><td>" + escapeHtml(KIND_TEXT[c.kind] || c.kind) + "</td><td>" + renderValueChip(c.baseline, "base") + "</td><td>" + renderValueChip(c.candidate, "cand") +
          '</td><td class="dw-num">' + escapeHtml(c.numeric_delta === null || c.numeric_delta === undefined ? "-" : formatSig(c.numeric_delta, 6)) + "</td></tr>";
      }).join("") + "</tbody></table>";
  }

  function renderLocations(locations) {
    var cols = Object.keys(locations || {}).filter(function (c) { return locations[c].length; });
    if (!cols.length) return "";
    return '<div class="dw-locations"><h4>Where</h4>' + cols.map(function (c) {
      return '<div><span class="dw-mono">' + escapeHtml(c) + "</span>: " + locations[c].map(function (x) {
        return '<span class="dw-chip">' + escapeHtml(x[0]) + " × " + x[1] + "</span>";
      }).join(" ") + "</div>";
    }).join("") + "</div>";
  }

  function detailContent(state) {
    var d = state.detail;
    var report = state.report || {};
    var entry = d.ds ? (report.datasets || {})[d.ds] : null;
    var title = "";
    var body = "";
    if (d.type === "dataset" && entry) {
      var exp = explainDataset(entry);
      title = d.ds + " - what happened";
      var vars = Object.values(entry.diff.by_variable).filter(function (v) { return v.diff_count > 0 || v.status.indexOf("missing") === 0 || v.within_tolerance > 0 || v.na_equalized > 0; });
      body = '<p><span class="' + badgeClass(exp.verdict) + '">' + escapeHtml(exp.verdict) + "</span> " + escapeHtml(exp.reasons.join(", ") || "no differences") + "</p>" +
        "<ul>" + exp.sentences.map(function (t) { return "<li>" + escapeHtml(t) + "</li>"; }).join("") + "</ul>" +
        (vars.length ? "<h4>Variables involved</h4><table class=\"dw-table\"><thead><tr><th>Variable</th><th>Status</th><th class=\"dw-num\">Diffs</th><th>Tolerance</th></tr></thead><tbody>" +
          vars.map(function (v) {
            return '<tr class="dw-rowlink" data-action="detail" data-detail="variable" data-ds="' + escapeHtml(d.ds) + '" data-id="' + escapeHtml(v.column) + '"><td class="dw-mono">' + escapeHtml(v.column) + '</td><td><span class="' + badgeClass(v.status) + '">' + escapeHtml(v.status) +
              '</span></td><td class="dw-num">' + formatNumber(v.diff_count) + "</td><td>" + renderBadges(toleranceBadges(v)) + "</td></tr>";
          }).join("") + "</tbody></table>" : "") +
        renderUnmatched(d.ds, entry);
    } else if (d.type === "rows" && entry) {
      title = d.ds + " - record alignment";
      var r = entry.diff.rows;
      body = "<p>" + escapeHtml(formatNumber(r.matched) + " records matched on " + keyColumnsOf(entry.diff).join(" + ") + "; " + r.changed + " of them differ; " + r.added + " only in the candidate; " + r.removed + " only in the baseline.") + "</p>" +
        renderUnmatched(d.ds, entry);
    } else if (d.type === "cells" && entry) {
      title = d.ds + " - cell differences";
      var cells = entry.diff.cell_diffs || [];
      body = "<p>" + escapeHtml(plural(entry.diff.total_cell_diffs, "value") + " differ out of " + formatNumber(entry.diff.values_compared) + " compared.") + "</p>" +
        renderLocations(mismatchLocations(cells, keyColumnsOf(entry.diff))) + renderMismatchTable(d.ds, entry, cells);
    } else if (d.type === "variable" && entry) {
      var ev = explainVariable(entry, d.id);
      var v = entry.diff.by_variable[d.id] || {};
      title = d.ds + "." + d.id + (v.label ? " - " + v.label : "");
      body = '<p class="dw-lead">' + escapeHtml(ev.headline) + "</p><p>" + renderBadges(toleranceBadges(v)) + "</p>" +
        "<ul>" + ev.sentences.map(function (t) { return "<li>" + escapeHtml(t) + "</li>"; }).join("") + "</ul>" +
        renderLocations(ev.locations) + (ev.mismatches.length ? "<h4>Mismatches</h4>" + renderMismatchTable(d.ds, entry, ev.mismatches) : "");
    } else if (d.type === "row" && entry) {
      var rd = findRowDiff(entry, d.id);
      if (!rd) { title = "Record"; body = "<p>Record not found in this report.</p>"; }
      else {
        var er = explainRow(entry, rd);
        var hidden = hiddenFor(state, d.ds);
        var onlyChanged = !!state.detailOnlyChanged;
        title = d.ds + " record " + keyTupleText(er.tuple);
        var fields = er.fields.filter(function (f) { return f.isKey || ((!onlyChanged || f.changed) && !hidden[f.column]); });
        body = '<p class="dw-lead">' + escapeHtml(er.headline) + "</p>" + renderKeyTuple(er.tuple) +
          '<div class="dw-controls dw-pad-y">' + renderColumnChooser(state, d.ds, entry) +
          '<label class="dw-check"><input type="checkbox" data-action="only-changed"' + (onlyChanged ? " checked" : "") + "> only differing columns</label></div>" +
          (er.fields.length
            ? '<table class="dw-table"><thead><tr><th>Column</th><th>Baseline</th><th>Candidate</th><th>Result</th></tr></thead><tbody>' +
              fields.map(function (f) {
                return '<tr class="' + (f.changed ? "dw-changed" : "") + '"><td class="dw-mono">' + escapeHtml(f.column) + (f.isKey ? ' <span class="dw-count">key</span>' : "") + "</td>" +
                  "<td>" + renderValueChip(f.baseline, rd.status === "added" ? "" : "base") + "</td><td>" + renderValueChip(f.candidate, rd.status === "removed" ? "" : "cand") + "</td>" +
                  "<td>" + (f.changed ? '<span class="dw-badge dw-badge-warn">' + escapeHtml(KIND_TEXT[f.kind] || f.kind) + "</span>" + (f.delta !== null && f.delta !== undefined ? " Δ " + escapeHtml(formatSig(f.delta, 6)) : "") : (rd.status === "changed" ? '<span class="dw-muted">equal</span>' : "")) + "</td></tr>";
              }).join("") + "</tbody></table>"
            : renderMismatchTable(d.ds, entry, rd.cell_diffs || []));
      }
    } else if (d.type === "rule" && entry) {
      var parts = String(d.id).split("|");
      var f = ((entry.rules || {}).findings || []).filter(function (x) { return x.rule_id === parts[0] && x.side === parts[1]; })[0];
      if (!f) { title = "Rule"; body = "<p>Finding not found.</p>"; }
      else {
        title = f.rule_id + " (" + f.side + ")";
        var ex = f.examples || [];
        var cols = [];
        ex.forEach(function (e) { Object.keys(e).forEach(function (k) { if (cols.indexOf(k) === -1) cols.push(k); }); });
        body = '<p class="dw-lead">' + escapeHtml(f.message) + "</p>" +
          "<p>" + escapeHtml(f.description || "") + "</p>" +
          '<table class="dw-kv"><tr><th>Status</th><td><span class="' + badgeClass(f.status === "pass" ? "pass" : (f.effective_severity || f.severity)) + '">' + escapeHtml(f.status) + "</span></td></tr>" +
          "<tr><th>Type</th><td>" + escapeHtml(f.rule_type) + "</td></tr><tr><th>Pack</th><td>" + escapeHtml(f.pack) + "</td></tr>" +
          "<tr><th>Rows checked</th><td>" + formatNumber(f.checked) + "</td></tr><tr><th>Failed</th><td>" + formatNumber(f.failed) + "</td></tr>" +
          "<tr><th>Skipped (missing values)</th><td>" + formatNumber(f.skipped) + "</td></tr><tr><th>Evaluation errors</th><td>" + formatNumber(f.errors) + "</td></tr></table>" +
          (ex.length ? "<h4>Examples</h4><table class=\"dw-table\"><thead><tr>" + cols.map(function (c) { return "<th>" + escapeHtml(c) + "</th>"; }).join("") + "</tr></thead><tbody>" +
            ex.map(function (e) { return "<tr>" + cols.map(function (c) { var val = e[c]; return '<td class="dw-mono">' + escapeHtml(typeof val === "object" && val !== null ? JSON.stringify(val) : formatValue(val)) + "</td>"; }).join("") + "</tr>"; }).join("") + "</tbody></table>" : "");
      }
    } else if (d.type === "alert" && report.drift) {
      var alert = report.drift.alerts[Number(d.id)];
      var ea = explainDriftAlert(report.drift, alert);
      title = ea.headline;
      body = '<p><span class="' + badgeClass(alert.severity) + '">' + escapeHtml(alert.severity) + "</span></p><ul>" + ea.sentences.map(function (t) { return "<li>" + escapeHtml(t) + "</li>"; }).join("") + "</ul>";
      if (ea.profile && ea.profile.kind === "numeric") {
        var st = ea.profile.profile.stats;
        body += '<table class="dw-table"><thead><tr><th>Cut</th><th class="dw-num">n</th><th class="dw-num">Mean</th><th class="dw-num">SD</th><th class="dw-num">Median</th><th class="dw-num">Min</th><th class="dw-num">Max</th></tr></thead><tbody>' +
          st.map(function (x, i) {
            return "<tr><td>" + escapeHtml(report.drift.cuts[i]) + "</td>" + (x ? ["n", "mean", "sd", "median", "min", "max"].map(function (k) { return '<td class="dw-num">' + escapeHtml(formatSig(x[k])) + "</td>"; }).join("") : '<td colspan="6">absent</td>') + "</tr>";
          }).join("") + "</tbody></table><p>" + sparklineSvg(st.map(function (x) { return x ? x.mean : null; }), 220, 50) + "</p>";
      }
    }
    return { title: title, body: body };
  }

  function renderUnmatched(ds, entry) {
    var keys = keyColumnsOf(entry.diff);
    var list = (entry.diff.row_diffs || []).filter(function (r) { return r.status !== "changed"; });
    if (!list.length) return "";
    return "<h4>Unmatched records</h4><table class=\"dw-table\"><thead><tr>" + keys.map(function (k) { return '<th class="dw-keycol">' + escapeHtml(k) + "</th>"; }).join("") + "<th>Where</th></tr></thead><tbody>" +
      list.slice(0, 200).map(function (r) {
        return '<tr class="dw-rowlink" data-action="detail" data-detail="row" data-ds="' + escapeHtml(ds) + '" data-id="' + escapeHtml(r.key) + '">' +
          keyTuple(r, keys).map(function (t) { return '<td class="dw-mono">' + escapeHtml(formatValue(t.value)) + "</td>"; }).join("") +
          '<td><span class="' + badgeClass(r.status) + '">' + (r.status === "added" ? "only in candidate" : "only in baseline") + "</span></td></tr>";
      }).join("") + "</tbody></table>";
  }

  function renderDetail(state) {
    if (!state.detail) return "";
    var c = detailContent(state);
    return '<div class="dw-overlay" data-action="close-detail-bg"><aside class="dw-drawer" role="dialog" aria-modal="true" aria-label="' + escapeHtml(c.title) + '">' +
      '<div class="dw-modal-head"><h3>' + escapeHtml(c.title) + '</h3><button type="button" class="dw-link-btn" data-action="close-detail">Close ✕</button></div>' +
      '<div class="dw-drawer-body">' + c.body + "</div></aside></div>";
  }

  // -- App -------------------------------------------------------------------

  function renderResults(state) {
    if (!state.report) {
      return '<section class="dw-panel dw-pad"><h2>No results yet</h2><p>Run a comparison on the Data page, or import a report JSON.</p></section>';
    }
    var dsEntry = currentDatasetEntry(state);
    var tab = state.activeTab;
    var html = renderKpis(state) + renderDatasetBar(state);
    if (tab === "drift" && state.report.drift) return html + renderDriftTab(state);
    if (tab === "contracts" || !dsEntry) return html + (state.report.drift && !dsEntry ? renderDriftTab(state) : renderContractsTab(state, dsEntry));
    if (tab === "overview") return html + renderOverviewTab(state, dsEntry);
    if (tab === "variables") return html + renderVariablesTab(state, dsEntry);
    if (tab === "cells") return html + renderCellsTab(state, dsEntry);
    if (tab === "rows") return html + renderRowsTab(state, dsEntry);
    if (tab === "rules") return html + renderRulesTab(state, dsEntry);
    if (tab === "profiles") return html + renderProfilesTab(state, dsEntry);
    return html + renderOverviewTab(state, dsEntry);
  }

  function renderApp(state) {
    var rootEl = document.getElementById("workbench-root");
    if (!rootEl) return;
    var report = state.report || {};
    var titleEl = document.getElementById("report-title");
    if (titleEl) titleEl.textContent = report.title || "Zeal Diff Workbench";
    var metaEl = document.getElementById("report-meta");
    if (metaEl) metaEl.textContent = state.report
      ? "Generated " + (report.generated_at || "offline") + (report.metadata && report.metadata.sources && report.metadata.sources.baseline ? " · " + report.metadata.sources.baseline + " vs " + report.metadata.sources.candidate : "")
      : "Offline ADaM / SDTM dataset diff, contract, rule & drift workbench";
    var verdictEl = document.getElementById("overall-verdict");
    if (verdictEl) {
      verdictEl.textContent = report.verdict || "NO DATA";
      verdictEl.className = badgeClass(report.verdict);
    }
    var footerEl = document.getElementById("footer-stats");
    if (footerEl && report.summary) {
      footerEl.textContent = formatNumber(report.summary.total_values_compared) + " values compared · " +
        formatNumber(report.summary.total_cell_diffs) + " cell diffs" +
        (report.summary.drift_alerts ? " · " + formatNumber(report.summary.drift_alerts) + " drift alerts" : "");
    }
    var page = state.page === "data" ? renderDataPage(state) : state.page === "settings" ? renderSettingsPage(state) : renderResults(state);
    rootEl.innerHTML = renderTopNav(state) + renderBanner(state) + page + renderDetail(state) + renderBrowser(state);
  }

  // ---------------------------------------------------------------------------
  // Browser plumbing: events, engine calls, routing
  // ---------------------------------------------------------------------------

  function setPath(obj, path, value) {
    var parts = path.split(".");
    var target = obj;
    for (var i = 0; i < parts.length - 1; i++) {
      var k = /^\d+$/.test(parts[i]) ? Number(parts[i]) : parts[i];
      target = target[k];
    }
    var last = /^\d+$/.test(parts[parts.length - 1]) ? Number(parts[parts.length - 1]) : parts[parts.length - 1];
    target[last] = value;
  }

  function apiFetch(path, options) {
    var opts = options || {};
    var headers = Object.assign({ "X-ZDW": "1" }, opts.headers || {});
    var init = { method: opts.method || (opts.body !== undefined ? "POST" : "GET"), headers: headers };
    if (opts.body !== undefined) {
      if (opts.raw) init.body = opts.body;
      else { init.body = JSON.stringify(opts.body); headers["Content-Type"] = "application/json"; }
    }
    var base = (typeof window !== "undefined" && window.__ZDW_API_BASE__) ? String(window.__ZDW_API_BASE__).replace(/\/+$/, "") : "";
    var url = (base && path && path.charAt(0) === "/") ? (base + path) : path;
    return fetch(url, init).then(function (resp) {
      return resp.json().catch(function () { return {}; }).then(function (data) {
        if (!resp.ok) throw new Error(data.error || ("HTTP " + resp.status));
        return data;
      });
    });
  }

  function downloadText(text, filename, mime) {
    var blob = new Blob([text], { type: mime });
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  }

  function encodeDetail(detail) {
    return detail ? "#detail/" + [detail.type, detail.ds || "", detail.id || ""].map(encodeURIComponent).join("/") : "";
  }

  function decodeDetail(hash) {
    var m = String(hash || "").match(/^#detail\/([^/]*)\/([^/]*)\/?(.*)$/);
    if (!m) return null;
    return { type: decodeURIComponent(m[1]), ds: decodeURIComponent(m[2]) || null, id: decodeURIComponent(m[3]) || null };
  }

  /** Reflect the open detail page in the URL hash (Back closes it). Works on file:// pages too. */
  function writeHash(hash) {
    try {
      if ((location.hash || "") === (hash || "")) return;
      if (hash) {
        location.hash = hash;
      } else if (location.hash) {
        try { history.replaceState(null, "", location.pathname + location.search); } catch (_) { location.hash = ""; }
      }
    } catch (_) { /* some file:// contexts forbid URL changes: the app works without them */ }
  }

  function boot() {
    var initial = (typeof window !== "undefined" && (window.__DIFF_REPORT__ || window.__SAMPLE_DIFF_REPORT__)) || null;
    var state = createState(initial);
    state.isSample = !!(window.__SAMPLE_DIFF_REPORT__ && !window.__DIFF_REPORT__);
    var rootEl = document.getElementById("workbench-root");

    /** Re-render, keeping the keyboard focus (and caret) on the same field when it is re-created. */
    function render() {
      var active = document.activeElement;
      var restore = null;
      if (active && active !== document.body && rootEl.contains(active) && active.getAttribute && active.getAttribute("data-bind")) {
        restore = { bind: active.getAttribute("data-bind"), type: active.type, value: active.value, start: null, end: null };
        try { restore.start = active.selectionStart; restore.end = active.selectionEnd; } catch (_) { /* not a text field */ }
      }
      renderApp(state);
      if (!restore) return;
      var candidates = rootEl.querySelectorAll("[data-bind]");
      for (var i = 0; i < candidates.length; i++) {
        var el = candidates[i];
        if (el.getAttribute("data-bind") !== restore.bind) continue;
        if (restore.type === "radio" && el.value !== restore.value) continue;
        if (document.activeElement !== el) {
          el.focus();
          if (restore.start !== null) { try { el.setSelectionRange(restore.start, restore.end); } catch (_) { /* ignore */ } }
        }
        break;
      }
    }

    // A text field commits on "change" when it loses focus - typically because another field or a
    // button is being used. Re-rendering synchronously would replace that element mid-interaction
    // (swallowing a click, or the next field's focus), so such renders run after the pointer is
    // released, or on the next tick when the focus moved by keyboard / script.
    var pointerDown = false;
    var renderAfterPointer = false;
    function pointerStart() { pointerDown = true; }
    function pointerEnd() {
      pointerDown = false;
      if (renderAfterPointer) { renderAfterPointer = false; setTimeout(render, 0); }
    }
    document.addEventListener("mousedown", pointerStart, true);
    document.addEventListener("mouseup", pointerEnd, true);
    if (typeof window !== "undefined" && "PointerEvent" in window) {
      document.addEventListener("pointerdown", pointerStart, true);
      document.addEventListener("pointerup", pointerEnd, true);
      document.addEventListener("pointercancel", pointerEnd, true);
    }
    function renderSoon() {
      if (pointerDown) renderAfterPointer = true;
      else setTimeout(render, 0);
    }

    function openDetail(detail, push) {
      state.detail = detail;
      if (detail && detail.ds && state.report && state.report.datasets && state.report.datasets[detail.ds]) state.activeDataset = detail.ds;
      if (push !== false) writeHash(encodeDetail(detail));
      render();
    }

    function applyReport(rep, opts) {
      var o = opts || {};
      var keep = { server: state.server, sources: state.sources, settings: state.settings, session: state.session, mode: state.mode, lastRequest: state.lastRequest };
      state = Object.assign(createState(rep, o.keepCatalog ? undefined : []), keep);
      state.isSample = !!o.sample;
      state.page = "results";
      writeHash("");
      render();
    }

    function run(kind) {
      var req = kind === "drift" ? buildDriftRequest(state.sources) : buildCompareRequest(state.sources, state.settings);
      var tolErrors = parseColumnTolerances(state.settings.column_tolerances).errors;
      if (tolErrors.length) { state.error = tolErrors.join("; "); state.page = "settings"; render(); return; }
      state.busy = kind === "drift" ? "Profiling data cuts…" : "Running the comparison…";
      state.error = null;
      render();
      apiFetch(kind === "drift" ? "/api/drift" : "/api/compare", { body: req })
        .then(function (payload) {
          state.lastRequest = { kind: kind };
          state.busy = null;
          applyReport(payload, { sample: false });
        })
        .catch(function (err) { state.busy = null; state.error = err.message; render(); });
    }

    function browse(path) {
      apiFetch("/api/browse" + (path ? "?path=" + encodeURIComponent(path) : ""))
        .then(function (res) { state.browser = Object.assign({ target: state.browser && state.browser.target }, res); render(); })
        .catch(function (err) { state.error = err.message; render(); });
    }

    function upload(files, target) {
      var slot = target === "sources.baseline" ? "baseline" : target === "sources.candidate" ? "candidate" : "cut" + target.split(".").pop();
      var list = Array.prototype.slice.call(files || []);
      if (!list.length) return;
      state.busy = "Uploading " + list.length + " file(s)…";
      render();
      list.reduce(function (p, f) {
        return p.then(function () {
          return apiFetch("/api/upload?session=" + state.session + "&slot=" + slot + "&name=" + encodeURIComponent(f.name), { body: f, raw: true });
        });
      }, Promise.resolve())
        .then(function (res) {
          setPath(state, target, res.path);
          state.busy = null;
          state.notice = "Uploaded " + escapeHtml(res.files.join(", ")) + " (" + escapeHtml(slot) + ").";
          render();
        })
        .catch(function (err) { state.busy = null; state.error = err.message; render(); });
    }

    function loadJsonFile(file) {
      var reader = new FileReader();
      reader.onload = function () {
        try {
          var parsed = normalizeImportedReport(JSON.parse(String(reader.result || "{}")));
          var problem = validateReportPayload(parsed);
          if (problem) { state.error = problem; render(); return; }
          applyReport(parsed, { sample: false });
        } catch (err) {
          state.error = "Could not parse JSON report: " + err.message;
          render();
        }
      };
      reader.readAsText(file);
    }

    function loadDomains(names) {
      var queue = names.slice();
      function next() {
        if (!queue.length) { state.loadingDomain = null; render(); return; }
        var name = queue.shift();
        var entry = (state.catalog || []).filter(function (c) { return c.name === name; })[0];
        if (!entry) { next(); return; }
        state.loadingDomain = name;
        var store = window.__ZDW_DOMAIN_SAMPLES__ || {};
        function done(result) {
          state.report = mergeDomainEntry(state.report, name, result);
          state.activeDataset = name;
          next();
        }
        if (store[name]) { done(store[name]); return; }
        var script = document.createElement("script");
        script.src = (window.__ZDW_ASSET_BASE__ || "") + entry.file;
        script.onload = function () {
          var loaded = (window.__ZDW_DOMAIN_SAMPLES__ || {})[name];
          if (loaded) done(loaded); else { state.loadingDomain = null; state.error = "Sample did not register " + name; render(); }
        };
        script.onerror = function () { state.loadingDomain = null; state.error = "Could not load " + script.src; render(); };
        document.head.appendChild(script);
      }
      next();
    }

    function studyChosen(id) {
      var s = (state.server.studies || []).filter(function (x) { return x.id === id; })[0];
      state.sources.study = id;
      if (!s) return;
      state.mode = s.kind === "cuts" ? "drift" : "compare";
      if (s.kind === "cuts") {
        state.sources.cuts = s.cuts.slice();
        state.sources.labels = (s.cut_labels || []).join(", ");
        state.sources.thresholds = s.thresholds || "";
      } else {
        state.sources.baseline = s.baseline || "";
        state.sources.candidate = s.candidate || "";
        state.sources.dataset = s.dataset || "";
        state.sources.keys = (s.keys || []).join(",");
        state.sources.rules = (s.rules || []).join(", ");
      }
    }

    rootEl.addEventListener("click", function (ev) {
      var el = ev.target.closest("[data-action]");
      if (!el || !rootEl.contains(el)) return;
      var action = el.getAttribute("data-action");
      if (el.tagName === "INPUT" && el.type === "file") return;
      if (action === "close-detail-bg" && ev.target !== el) return;
      if (action === "colpick-toggle") {
        if (ev.target.tagName === "SUMMARY") state.colpickOpen = !el.hasAttribute("open");
        return;
      }
      if (["col-toggle", "only-changed", "upload", "domain-add"].indexOf(action) !== -1) return;
      var ds = el.getAttribute("data-ds");
      switch (action) {
        case "page": state.page = el.getAttribute("data-page"); state.detail = null; break;
        case "ds": state.activeDataset = ds; state.cellColumn = ""; state.page = "results"; if (state.activeTab === "drift") state.activeTab = "overview"; break;
        case "tab": state.activeTab = el.getAttribute("data-tab"); state.page = "results"; break;
        case "drift-ds": state.driftDataset = ds; break;
        case "detail": openDetail({ type: el.getAttribute("data-detail"), ds: ds, id: el.getAttribute("data-id") }); return;
        case "close-detail": case "close-detail-bg":
          state.detail = null;
          writeHash("");
          break;
        case "col-all": state.hiddenColumns[state.detail ? state.detail.ds : state.activeDataset] = {}; break;
        case "col-none":
        case "col-diff": {
          var dsName = state.detail ? state.detail.ds : state.activeDataset;
          var entry = state.report.datasets[dsName];
          var hidden = {};
          datasetColumns(entry).forEach(function (c) {
            if (action === "col-none" || !(entry.diff.by_variable[c].diff_count > 0)) hidden[c] = true;
          });
          state.hiddenColumns[dsName] = hidden;
          break;
        }
        case "dismiss": state.error = null; break;
        case "dismiss-notice": state.notice = null; break;
        case "mode": state.mode = el.getAttribute("data-mode"); break;
        case "add-cut": state.sources.cuts.push(""); break;
        case "remove-cut": state.sources.cuts.splice(Number(el.getAttribute("data-index")), 1); break;
        case "run-compare": run("compare"); return;
        case "run-drift": run("drift"); return;
        case "apply-settings": run(state.mode === "drift" ? "drift" : "compare"); return;
        case "reset-settings": state.settings = defaultSettings(); state.filterCheck = null; break;
        case "filter-example": state.settings.filter = el.getAttribute("data-value"); state.filterCheck = null; break;
        case "check-filter":
          if (!state.server.available) { state.filterCheck = { ok: false, text: "Checking needs the local engine." }; break; }
          apiFetch("/api/check-filter", { body: { expression: state.settings.filter } }).then(function (res) {
            state.filterCheck = res.ok ? { ok: true, text: "Valid. Uses column(s): " + res.columns.join(", ") + "." } : { ok: false, text: res.error };
            render();
          }).catch(function (err) { state.filterCheck = { ok: false, text: err.message }; render(); });
          return;
        case "browse": state.browser = { target: el.getAttribute("data-target"), entries: [] }; browse(null); return;
        case "browse-nav": browse(el.getAttribute("data-path")); return;
        case "browse-go": browse(state.browser.path); return;
        case "browse-use": setPath(state, state.browser.target, el.getAttribute("data-path")); state.browser = null; break;
        case "browse-close": state.browser = null; break;
        default: return;
      }
      render();
    });

    rootEl.addEventListener("change", function (ev) {
      var el = ev.target;
      var action = el.getAttribute("data-action");
      if (action === "col-toggle") {
        var dsName = state.detail ? state.detail.ds : state.activeDataset;
        var hidden = hiddenFor(state, dsName);
        if (el.checked) delete hidden[el.getAttribute("data-col")]; else hidden[el.getAttribute("data-col")] = true;
        state.colpickOpen = true;
        render();
        return;
      }
      if (action === "only-changed") { state.detailOnlyChanged = el.checked; render(); return; }
      if (action === "upload") { upload(el.files, el.getAttribute("data-target")); return; }
      if (action === "domain-add") {
        var names = el.value === "__all__" ? availableDomains(state).map(function (c) { return c.name; }) : (el.value ? [el.value] : []);
        loadDomains(names);
        return;
      }
      var bind = el.getAttribute("data-bind");
      if (!bind) return;
      var value = el.type === "checkbox" ? el.checked : el.value;
      if (bind === "settings.null_policy.na_values") value = splitList(value);
      if (bind === "sources.study") { studyChosen(value); render(); return; }
      setPath(state, bind, value);
      if (bind.indexOf("settings.filter") === 0) state.filterCheck = null;
      if (!el.getAttribute("data-live")) renderSoon();
    });

    rootEl.addEventListener("input", function (ev) {
      var el = ev.target;
      var bind = el.getAttribute("data-bind");
      if (!bind || el.type === "checkbox" || el.type === "radio") return;
      setPath(state, bind, bind === "settings.null_policy.na_values" ? splitList(el.value) : el.value);
      if (el.getAttribute("data-live")) {
        render();
        var again = rootEl.querySelector('[data-bind="' + bind + '"]');
        if (again) { again.focus(); try { again.setSelectionRange(el.value.length, el.value.length); } catch (_) { /* ignore */ } }
      }
    });

    rootEl.addEventListener("keydown", function (ev) {
      if ((ev.key === "Enter" || ev.key === " ") && ev.target.classList && ev.target.classList.contains("dw-kpi-click")) {
        ev.preventDefault();
        ev.target.click();
      }
    });

    var fileInput = document.getElementById("json-file-input");
    if (fileInput) {
      fileInput.addEventListener("change", function () {
        if (fileInput.files && fileInput.files[0]) loadJsonFile(fileInput.files[0]);
        fileInput.value = "";
      });
    }
    var appEl = document.getElementById("app");
    if (appEl) {
      appEl.addEventListener("dragover", function (ev) { ev.preventDefault(); appEl.classList.add("dw-dropzone-active"); });
      appEl.addEventListener("dragleave", function () { appEl.classList.remove("dw-dropzone-active"); });
      appEl.addEventListener("drop", function (ev) {
        ev.preventDefault();
        appEl.classList.remove("dw-dropzone-active");
        if (ev.dataTransfer && ev.dataTransfer.files && ev.dataTransfer.files[0]) loadJsonFile(ev.dataTransfer.files[0]);
      });
    }
    var themeBtn = document.getElementById("btn-theme");
    function applyZdwTheme(t) {
      var mode = t === "dark" ? "dark" : "light";
      document.documentElement.setAttribute("data-zl-theme", mode);
      if (themeBtn) themeBtn.textContent = mode === "dark" ? "Light Theme" : "Dark Theme";
    }
    try {
      var savedTheme = localStorage.getItem("zeal:theme");
      if (savedTheme === "dark" || savedTheme === "light") applyZdwTheme(savedTheme);
    } catch (_) { /* ignore */ }
    if (themeBtn) {
      themeBtn.addEventListener("click", function () {
        var next = document.documentElement.getAttribute("data-zl-theme") === "dark" ? "light" : "dark";
        applyZdwTheme(next);
        try { localStorage.setItem("zeal:theme", next); } catch (_) { /* ignore */ }
      });
    }
    window.addEventListener("storage", function (ev) {
      if (ev && ev.key === "zeal:theme" && ev.newValue) applyZdwTheme(ev.newValue);
    });
    window.addEventListener("message", function (ev) {
      if (ev && ev.origin === window.location.origin && ev.data && ev.data.type === "zeal:theme") {
        applyZdwTheme(ev.data.theme);
      }
    });
    var csvBtn = document.getElementById("btn-export-csv");
    if (csvBtn) {
      csvBtn.addEventListener("click", function () {
        var dsEntry = currentDatasetEntry(state);
        if (!dsEntry) { state.error = "No dataset differences to export."; render(); return; }
        var filtered = filterCellDiffs(dsEntry.diff.cell_diffs, { query: state.cellQuery, column: state.cellColumn, kind: state.cellKind });
        downloadText(cellDiffsToCsv(dsEntry.dataset, dsEntry.diff.key_column, filtered, dsEntry.diff.key_columns),
          String(dsEntry.dataset).toLowerCase() + "_cell_diffs.csv", "text/csv;charset=utf-8");
      });
    }
    var jsonBtn = document.getElementById("btn-export-json");
    if (jsonBtn) {
      jsonBtn.addEventListener("click", function () {
        if (!state.report) { state.error = "Nothing to export yet."; render(); return; }
        downloadText(exportReportJson(state.report), reportFilename(state.report), "application/json");
      });
    }
    window.addEventListener("hashchange", function () {
      var next = decodeDetail(location.hash);
      if (JSON.stringify(next) !== JSON.stringify(state.detail)) {
        state.detail = next;
        render();
      }
    });
    document.addEventListener("keydown", function (ev) {
      var active = document.activeElement;
      var tag = active && active.tagName ? active.tagName.toUpperCase() : "";
      var typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
      if (ev.key === "/" && !typing && !ev.ctrlKey && !ev.metaKey && !ev.altKey) {
        // v1 shortcut: "/" jumps to the search box of the current tab.
        var search = rootEl.querySelector('input[type="search"]');
        if (search) { ev.preventDefault(); search.focus(); }
        return;
      }
      if (ev.key === "Escape" && typing) {
        // v1 shortcut: Escape clears the focused search box and leaves it.
        if (tag === "INPUT" && active.type === "search" && active.value) {
          active.value = "";
          var evt;
          try { evt = new Event("input", { bubbles: true }); } catch (_) {
            evt = document.createEvent("Event"); evt.initEvent("input", true, true);
          }
          active.dispatchEvent(evt);
        }
        if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
        return;
      }
      if (ev.key === "Escape" && (state.detail || state.browser)) {
        state.browser = null;
        if (state.detail) { state.detail = null; writeHash(""); }
        render();
      }
    });

    var fromHash = decodeDetail(typeof location !== "undefined" ? location.hash : "");
    if (fromHash) state.detail = fromHash;
    render();

    // Exported reports (data-embedded) are static documents: only the app page looks for the engine.
    var appRoot = document.getElementById("app");
    var embedded = !!(appRoot && appRoot.getAttribute("data-embedded") === "true");
    if (typeof fetch === "function" && location.protocol !== "file:" && !embedded) {
      apiFetch("/api/health").then(function (health) {
        if (!health || health.ok === false) throw new Error("engine API disabled");
        state.server = { checked: true, available: true, version: health.version, defaults: health.defaults, formats: health.formats, studies: [], problems: [] };
        if (!state.report || state.isSample) state.notice = "Local engine connected - load your own data on the <b>Data</b> page.";
        render();
        return apiFetch("/api/studies").then(function (res) {
          state.server.studies = res.studies || [];
          state.server.problems = res.problems || [];
          render();
        });
      }).catch(function () {
        state.server.checked = true;
        render();
      });
    }
  }

  return {
    boot: boot,
    escapeHtml: escapeHtml,
    formatNumber: formatNumber,
    formatPercent: formatPercent,
    formatValue: formatValue,
    formatTolPercent: formatTolPercent,
    formatTolerance: formatTolerance,
    badgeClass: badgeClass,
    filterCellDiffs: filterCellDiffs,
    filterVariables: filterVariables,
    cellDiffsToCsv: cellDiffsToCsv,
    createState: createState,
    collectContractIssues: collectContractIssues,
    toleranceSummary: toleranceSummary,
    toleranceBadges: toleranceBadges,
    mergeDomainEntry: mergeDomainEntry,
    availableDomains: availableDomains,
    worstVerdict: worstVerdict,
    keyColumnsOf: keyColumnsOf,
    keyTuple: keyTuple,
    keyTupleText: keyTupleText,
    mismatchLocations: mismatchLocations,
    explainDataset: explainDataset,
    explainVariable: explainVariable,
    explainRow: explainRow,
    ruleFindingsList: ruleFindingsList,
    trendBars: trendBars,
    sparklineSvg: sparklineSvg,
    cohortSteps: cohortSteps,
    explainDriftAlert: explainDriftAlert,
    defaultSettings: defaultSettings,
    parseColumnTolerances: parseColumnTolerances,
    settingsPayload: settingsPayload,
    settingsSummary: settingsSummary,
    buildCompareRequest: buildCompareRequest,
    buildDriftRequest: buildDriftRequest,
    reportFilename: reportFilename,
    exportReportJson: exportReportJson,
    validateReportPayload: validateReportPayload,
    normalizeImportedReport: normalizeImportedReport,
    visibleColumns: visibleColumns,
    encodeDetail: encodeDetail,
    decodeDetail: decodeDetail,
  };
});
