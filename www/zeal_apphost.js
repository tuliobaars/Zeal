/* SPDX-License-Identifier: MIT
 * The host's app page (/app): the pages drawn in the browser (zeal_app.js)
 * on the host's data. Their data come from the host: the study's data
 * sources (/api/app/data), a table's ARD for Learn ARD (/api/app/learn), a
 * TLG output's code and result (/api/app/tlg). The offline page has the
 * same pages with the data inside (zeal/offline.py). */
(function () {
  "use strict";
  function get(path) {
    var u = window.Zeal && window.Zeal.url ? window.Zeal.url(path) : path;
    return fetch(u).then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || r.statusText); return j; }); });
  }
  var decks = {};
  function deck(id) {
    if (decks[id]) return decks[id];
    decks[id] = get("/api/app/tlg?id=" + encodeURIComponent(id)).then(function (t) {
      var S = window.ZealApp && window.ZealApp.state;
      if (S) S.built[id] = t;
      return t;
    });
    return decks[id];
  }
  function start() {
    var app = document.getElementById("za-app");
    if (!app) return;
    get("/api/app/data").then(function (data) {
      window.ZealApp.start(data, {
        mode: "host",
        route: (window.Zeal.boot && window.Zeal.boot.route) || "learn-ard",
        fetchLearn: function (id) { return get("/api/app/learn?id=" + encodeURIComponent(id)); },
        fetchTlg: function (id) { return deck(id); },
        deck: function (id) { deck(id); }
      });
    }).catch(function (e) {
      app.insertAdjacentHTML("afterbegin", '<p class="zl-fatal">The pages could not get their data: ' + String(e.message || e) + "</p>");
    });
  }
  if (window.Zeal && window.Zeal.ready) window.Zeal.ready.then(start); else document.addEventListener("DOMContentLoaded", start);
})();
