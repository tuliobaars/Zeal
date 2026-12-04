/* SPDX-License-Identifier: MIT
 * The TLG Catalog page: find an output as you type (its ID or title). */
(function () {
  "use strict";
  var q = document.getElementById("zl-catalog-q");
  if (!q) return;
  q.addEventListener("input", function () {
    var t = q.value.trim().toLowerCase();
    Array.prototype.forEach.call(document.querySelectorAll(".zl-tlg li[data-search]"), function (li) {
      li.hidden = !!t && li.getAttribute("data-search").indexOf(t) < 0;
    });
    Array.prototype.forEach.call(document.querySelectorAll(".zl-topic"), function (sec) {
      sec.hidden = !sec.querySelector("li:not([hidden])");
    });
    Array.prototype.forEach.call(document.querySelectorAll(".zl-classic li.zl-mod"), function (li) {
      li.hidden = !!t && li.textContent.toLowerCase().indexOf(t) < 0;
    });
  });
})();
