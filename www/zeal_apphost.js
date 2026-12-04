/* SPDX-License-Identifier: MIT
 * /app on Zeal's host: the frame's pages (zeal/frame.py) on the host's data.
 * The page reads what the offline page carries from the host instead:
 * /api/appdata (the data, coded for the page's engine), /api/tlg?id= (an
 * output: its header, result and code deck, computed in Python), /api/learn?id=
 * (an output's ARD for Learn ARD, computed by zeal.ard). */
(function () {
  "use strict";
  var Z = window.Zeal;
  function get(path) {
    return fetch(Z.url(path)).then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || r.statusText); return j; }); });
  }
  var hooks = {
    tlg: function (id) { return get("/api/tlg?id=" + encodeURIComponent(id)); },
    learn: function (id) { return get("/api/learn?id=" + encodeURIComponent(id)); }
  };
  function start() {
    get("/api/appdata").then(function (data) {
      window.ZealPage.start(data, hooks);
    }).catch(function (e) {
      var m = document.querySelector(".za-main");
      if (m) m.insertAdjacentHTML("afterbegin", '<p class="zl-fatal">The pages could not start: ' + String(e.message || e) + "</p>");
    });
  }
  // new data in the Data dialog: the page again, on them (the view stays)
  document.addEventListener("zeal:data", function () { location.reload(); });
  Z.ready.then(start, start);
})();
