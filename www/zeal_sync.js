/* SPDX-License-Identifier: MIT
 * Change cards: one small card per change of a tracker cell (or row) that two
 * versions disagree on, to keep A or B, change by change.
 *
 *   live       two people on one cell (zeal_tracker.js): A yours, B theirs
 *   host sync  an offline copy's changes brought in (/api/tracker/sync):
 *              A the copy's, B the tracker's
 *   offline    the host's newer copy loaded into the offline page: A yours
 *              (offline), B the host's
 *
 * window.zealCards.render(box, cards, opts) draws them; each card is
 * {id, title, column, status, a, b, base, a_by, a_at, b_by, b_at}; status
 * "conflict" asks for a choice, "clean" / "new" are A by default, "same",
 * "gone" and "refused" are said and left out. It returns {choices(),
 * setAll("A" | "B"), count()}. */
(function () {
  "use strict";
  var doc = document;
  function esc(s) { return String(s === null || s === undefined ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function val(v) {
    if (v === null || v === undefined || v === "") return '<em class="zs-empty">empty</em>';
    if (v === true) return "yes";
    if (v === false) return "no";
    if (typeof v === "object") return esc(Object.keys(v).filter(function (k) { return v[k] !== null && v[k] !== ""; }).map(function (k) { return k + ": " + v[k]; }).join(" \u00b7 "));
    return esc(v);
  }
  function when(iso) { if (!iso) return ""; var d = new Date(iso); return isNaN(d) ? String(iso) : d.toLocaleString([], { dateStyle: "medium", timeStyle: "short" }); }
  var STATUS = {
    conflict: ["Both changed it", "choose A or B"], clean: ["Only A changed it", "A by default"], "new": ["A new row", "A by default"],
    same: ["Already the same", "nothing to do"], gone: ["Its row is gone", "left out"], refused: ["Not yours to change", "left out"]
  };
  function render(box, cards, opts) {
    opts = opts || {};
    var aLabel = opts.aLabel || "A \u00b7 yours", bLabel = opts.bLabel || "B \u00b7 theirs";
    var pick = {};
    cards.forEach(function (c) { pick[c.id] = c.status === "conflict" ? (opts.defaultConflict || null) : (c.status === "clean" || c.status === "new") ? "A" : null; });
    box.classList.add("zs-cards");
    box.innerHTML = cards.map(function (c) {
      var st = STATUS[c.status] || [c.status, ""];
      var off = !(c.status in { conflict: 1, clean: 1, "new": 1 });
      var head = (c.title ? "<b>" + esc(c.title) + "</b>" : "") + (c.column ? '<span class="zs-col">' + esc(c.column) + "</span>" : "");
      return '<article class="zs-card zs-' + esc(c.status) + '" data-id="' + esc(c.id) + '">' +
        '<header>' + head + '<span class="zs-chip" title="' + esc(st[1]) + '">' + esc(st[0]) + "</span></header>" +
        (c.base !== undefined && c.kind !== "row" ? '<p class="zs-base">Before: ' + val(c.base) + "</p>" : "") +
        '<div class="zs-ab" role="radiogroup" aria-label="Keep A or B">' +
        '<button type="button" class="zs-opt zs-a" data-pick="A" role="radio" aria-checked="false"' + (off ? " disabled" : "") + '><i>A</i><span class="zs-who">' + esc(aLabel) +
        (c.a_by ? " \u00b7 " + esc(c.a_by) : "") + (c.a_at ? " \u00b7 " + esc(when(c.a_at)) : "") + '</span><span class="zs-val">' + val(c.a) + "</span></button>" +
        '<button type="button" class="zs-opt zs-b" data-pick="B" role="radio" aria-checked="false"' + (off ? " disabled" : "") + '><i>B</i><span class="zs-who">' + esc(bLabel) +
        (c.b_by ? " \u00b7 " + esc(c.b_by) : "") + (c.b_at ? " \u00b7 " + esc(when(c.b_at)) : "") + '</span><span class="zs-val">' + (c.kind === "row" ? '<em class="zs-empty">not in it</em>' : val(c.b)) + "</span></button>" +
        "</div></article>";
    }).join("") || '<p class="zs-none">Nothing to sync.</p>';
    function paint() {
      Array.prototype.forEach.call(box.querySelectorAll(".zs-card"), function (el) {
        var p = pick[el.getAttribute("data-id")];
        el.classList.toggle("zs-picked", !!p);
        Array.prototype.forEach.call(el.querySelectorAll(".zs-opt"), function (b) { b.setAttribute("aria-checked", String(b.getAttribute("data-pick") === p)); });
      });
      if (opts.onChange) opts.onChange(ctl);
    }
    box.onclick = function (e) {
      var b = e.target.closest(".zs-opt");
      if (!b || b.disabled) return;
      var id = b.closest(".zs-card").getAttribute("data-id");
      pick[id] = b.getAttribute("data-pick");
      paint();
      if (opts.onPick) opts.onPick(id, pick[id]);
    };
    var ctl = {
      choices: function () { var o = {}; Object.keys(pick).forEach(function (k) { if (pick[k]) o[k] = pick[k]; }); return o; },
      setAll: function (x) { cards.forEach(function (c) { if (c.status in { conflict: 1, clean: 1, "new": 1 }) pick[c.id] = x; }); paint(); },
      open: function () { return cards.filter(function (c) { return c.status === "conflict" && !pick[c.id]; }).length; },
      count: function (st) { return cards.filter(function (c) { return !st || c.status === st; }).length; }
    };
    paint();
    return ctl;
  }
  window.zealCards = { render: render, val: val, when: when };
})();
