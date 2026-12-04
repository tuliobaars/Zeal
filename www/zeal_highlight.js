/*
 * Zeal: syntax highlighting of R and SAS code, subtle and meaningful.
 *
 * Colour says what a function belongs to, so R v1 and R v2.0 can be read
 * side by side: table layouts of tern / rtables (violet), the ARD of cards
 * and the display of gtsummary (teal), data preparation with dplyr / tidyr
 * (blue); the ADaM datasets (ADSL, ADAE, ...) are bold. Comments are quiet,
 * TODO stands out. The lines that make the table (a layout and
 * build_table(); ard_*() and tbl_*(); PROC REPORT, MEANS, SQL, ...) carry a
 * thin mark in the gutter. Everything else keeps the text colour.
 *
 * window.zealHighlight.html(code, lang) -> HTML (escaped), one
 * <span class="tn-ln"> per line. .apply(el, lang) highlights an element's
 * text in place (once). Used by the canvas, the TLG Catalog's code dialogs
 * and the offline page. No dependencies.
 *
 * SPDX-License-Identifier: MIT
 */
(function (root) {
  "use strict";

  var FAMILY = {
    cards: /^(ard_\w+|bind_ard|sort_ard_hierarchical|filter_ard_hierarchical|continuous_summary_fns|apply_fmt_fun|tbl_\w+|modify_\w+|add_overall|add_p|add_stat_label|as_gt|as_kable|all_continuous2?|all_categorical|all_dichotomous|all_stat_cols|label_style_\w+|gt)$/,
    tern: /^(basic_table|split_cols_by\w*|split_rows_by\w*|add_overall_col|add_colcounts|add_rowcounts|append_topleft|analyze\w*|summarize_\w+|summarise_\w+|count_\w+|estimate_\w+|compare_\w+|coxph_\w+|surv_\w+|tabulate_\w+|build_table|prune_table|sort_at_path|trim_rows|score_occurrences\w*|cont_n_\w+|has_\w+|keep_split_levels|drop_split_levels|remove_split_levels|trim_levels_in_group|df_explicit_na|var_relabel|explicit_na|sas_na|h_\w+|g_\w+|as_listing|as_html|rtable|rrow|in_rows|d_\w+|s_\w+|a_\w+|control_\w+|format_\w+|fit_\w+|extract_\w+)$/,
    dplyr: /^(filter|mutate|transmute|select|rename|relocate|arrange|distinct|summarise|summarize|group_by|ungroup|count|tally|left_join|right_join|inner_join|full_join|semi_join|anti_join|bind_rows|bind_cols|pull|slice\w*|across|if_any|if_all|everything|where|starts_with|ends_with|contains|matches|all_of|any_of|n|n_distinct|if_else|case_when|coalesce|na_if|between|lag|lead|first|last|row_number|desc|pivot_longer|pivot_wider|separate|unite|fill|drop_na|replace_na|complete|nest|unnest)$/
  };
  var PKG = { cards: "cards", gtsummary: "cards", gt: "cards", tern: "tern", rtables: "tern", rlistings: "tern", formatters: "tern", dplyr: "dplyr", tidyr: "dplyr" };
  var R_KW = /^(library|require|function|if|else|for|while|repeat|return|in|next|break|TRUE|FALSE|NULL|NA|NA_character_|NA_integer_|NA_real_|Inf|NaN|T|F)$/;
  var KEY_R = /\b(basic_table|build_table|ard_\w+|bind_ard|tbl_ard_\w+|tbl_stack|tbl_merge|tbl_summary|tbl_hierarchical\w*|as_listing|ggplot|g_km|g_lineplot)\s*\(/;
  var KEY_SAS = /^\s*proc\s+(report|means|summary|sql|freq|tabulate|sgplot|sgpanel|lifetest|transpose|print)\b/i;
  var SAS_KW = /^(data|set|merge|by|run|proc|quit|where|if|then|else|do|end|output|keep|drop|rename|length|format|label|retain|array|over|select|from|create|table|as|on|left|right|inner|join|group|order|having|and|or|not|in|is|null|class|var|tables|model|strata|time|libname|options|title|footnote|columns|define|compute|endcomp|ods|when|otherwise|case|distinct|count|sum|mean|min|max|n|nmiss)$/i;

  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; });
  }
  function span(cls, text) { return '<span class="tn-hl-' + cls + '">' + esc(text) + "</span>"; }
  function comment(text) {
    // TODO stands out in a comment
    return '<span class="tn-hl-cm">' + esc(text).replace(/\b(TODO|FIXME|NOTE)\b/g, '<span class="tn-hl-todo">$1</span>') + "</span>";
  }

  // R: one line at a time, carrying an open string across lines
  function rLines(code) {
    var lines = String(code).split("\n");
    var out = [];
    var open = null; // the quote of a string that spans lines
    lines.forEach(function (line) {
      var html = "";
      var i = 0;
      var n = line.length;
      if (open) {
        var endAt = findClose(line, 0, open);
        if (endAt < 0) { out.push({ html: span("str", line), key: false }); return; }
        html += span("str", line.slice(0, endAt + 1));
        i = endAt + 1;
        open = null;
      }
      while (i < n) {
        var c = line.charAt(i);
        if (c === "#") { html += comment(line.slice(i)); break; }
        if (c === '"' || c === "'") {
          var e = findClose(line, i + 1, c);
          if (e < 0) { html += span("str", line.slice(i)); open = c; break; }
          html += span("str", line.slice(i, e + 1));
          i = e + 1;
          continue;
        }
        if (c === "`") {
          var b = line.indexOf("`", i + 1);
          var tick = b < 0 ? line.slice(i) : line.slice(i, b + 1);
          html += esc(tick);
          i += tick.length;
          continue;
        }
        var num = /^(\d+\.?\d*(?:[eE][+-]?\d+)?L?|\.\d+)/.exec(line.slice(i));
        if (num && !/[\w.]/.test(line.charAt(i - 1) || "")) { html += span("num", num[0]); i += num[0].length; continue; }
        var id = /^[A-Za-z.][\w.]*/.exec(line.slice(i));
        if (id) {
          var word = id[0];
          var after = line.slice(i + word.length);
          if (/^:::?/.test(after)) {
            // pkg::fn: the package sets the colour of the function
            var m = /^(:::?)([A-Za-z.][\w.]*)/.exec(after);
            var fam = PKG[word] || "fn";
            html += span("ns", word + m[1]) + span(fam, m[2]);
            i += word.length + m[0].length;
            continue;
          }
          var call = /^\s*\(/.test(after);
          if (R_KW.test(word)) html += span("kw", word);
          else if (call) html += span(familyOf(word), word);
          else if (/^AD[A-Z]{2,}$/.test(word)) html += span("data", word);
          else html += esc(word);
          i += word.length;
          continue;
        }
        var op = /^(%>%|%in%|%%|\|>|<-|->|<<-|~)/.exec(line.slice(i));
        if (op) { html += span("op", op[0]); i += op[0].length; continue; }
        html += esc(c);
        i++;
      }
      out.push({ html: html, key: KEY_R.test(line.replace(/#.*$/, "")) });
    });
    return out;
  }
  function findClose(line, from, q) {
    for (var j = from; j < line.length; j++) {
      if (line.charAt(j) === "\\") { j++; continue; }
      if (line.charAt(j) === q) return j;
    }
    return -1;
  }
  function familyOf(fn) {
    if (FAMILY.cards.test(fn)) return "cards";
    if (FAMILY.tern.test(fn)) return "tern";
    if (FAMILY.dplyr.test(fn)) return "dplyr";
    return "fn";
  }

  // SAS: comments /* */ (across lines), strings, keywords, procedures
  function sasLines(code) {
    var lines = String(code).split("\n");
    var out = [];
    var inComment = false;
    lines.forEach(function (line) {
      var html = "";
      var i = 0;
      var n = line.length;
      while (i < n) {
        if (inComment) {
          var e = line.indexOf("*/", i);
          if (e < 0) { html += comment(line.slice(i)); i = n; break; }
          html += comment(line.slice(i, e + 2));
          i = e + 2;
          inComment = false;
          continue;
        }
        var c = line.charAt(i);
        if (c === "/" && line.charAt(i + 1) === "*") { inComment = true; continue; }
        if (c === '"' || c === "'") {
          var s = line.indexOf(c, i + 1);
          var str = s < 0 ? line.slice(i) : line.slice(i, s + 1);
          html += span("str", str);
          i += str.length;
          continue;
        }
        var proc = /^proc\s+([A-Za-z]+)/i.exec(line.slice(i));
        if (proc && !/\w/.test(line.charAt(i - 1) || "")) {
          html += span("kw", line.substr(i, 4)) + esc(line.slice(i + 4, i + proc[0].length - proc[1].length)) + span("proc", proc[1]);
          i += proc[0].length;
          continue;
        }
        var id = /^[&A-Za-z_][\w.]*/.exec(line.slice(i));
        if (id) {
          var w = id[0];
          if (w.charAt(0) === "&") html += span("op", w);
          else if (SAS_KW.test(w)) html += span("kw", w);
          else if (/^(adam|work)\.\w+$/i.test(w)) html += span("data", w);
          else html += esc(w);
          i += w.length;
          continue;
        }
        var num = /^\d+\.?\d*/.exec(line.slice(i));
        if (num) { html += span("num", num[0]); i += num[0].length; continue; }
        html += esc(c);
        i++;
      }
      out.push({ html: html, key: KEY_SAS.test(line) });
    });
    return out;
  }

  function html(code, lang) {
    var lines = (lang === "sas" ? sasLines : rLines)(code || "");
    return lines.map(function (l) {
      return '<span class="tn-ln' + (l.key ? " tn-ln-key" : "") + '">' + (l.html || "") + "</span>";
    }).join("\n");
  }
  // the language of some code: SAS if it looks like it
  function guess(code) {
    return /(^|\n)\s*(proc\s+\w+|data\s+[\w.]+\s*;|libname\s)/i.test(code || "") ? "sas" : "r";
  }
  function apply(el, lang) {
    if (!el || el.getAttribute("data-hl") === "1") return;
    var text = el.textContent;
    el.innerHTML = html(text, lang || guess(text));
    el.setAttribute("data-hl", "1");
    el.classList.add("tn-hl");
  }
  // the legend of the colours (HTML)
  function legend() {
    return '<span class="tn-hl tn-hl-legend">' +
      '<span class="tn-hl-key-tern">tern + rtables</span>' +
      '<span class="tn-hl-key-cards">cards + gtsummary</span>' +
      '<span class="tn-hl-key-dplyr">dplyr</span>' +
      '<span class="tn-hl-key-line">makes the table</span></span>';
  }

  var api = { html: html, apply: apply, guess: guess, legend: legend, family: familyOf };
  root.zealHighlight = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;

  // the app: code shown in the TLG Catalog's dialogs and pages
  if (typeof document !== "undefined" && root.MutationObserver) {
    var queued = false;
    var run = function () {
      queued = false;
      var els = document.querySelectorAll("pre.tn-tlg-code > code:not([data-hl]), pre.tn-hl-auto > code:not([data-hl])");
      for (var k = 0; k < els.length; k++) apply(els[k]);
    };
    var start = function () {
      new root.MutationObserver(function () {
        if (queued) return;
        queued = true;
        root.requestAnimationFrame(run);
      }).observe(document.body, { childList: true, subtree: true });
      run();
    };
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
  }
// the global object: window in a page; globalThis under node and ES module
// loaders (bundlers, test runners), where a module's `this` is undefined
})(typeof window !== "undefined" ? window : typeof globalThis !== "undefined" ? globalThis : this);
