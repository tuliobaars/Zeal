/* SPDX-License-Identifier: MIT
 * The team's pages (zeal/team.py): log in (or create the first
 * administrator), your password, and the administration: the accounts
 * (add, role, turn off, reset a password, delete), access (login for every
 * page or for the team's only; how long a session lasts) and the activity
 * log. Every request goes through window.Zeal (zeal_shell.js: the header
 * X-Zeal, the data key). */
(function () {
  "use strict";
  var doc = document;
  var Z = function () { return window.Zeal; };
  function $(s, c) { return (c || doc).querySelector(s); }
  function $$(s, c) { return Array.prototype.slice.call((c || doc).querySelectorAll(s)); }
  function esc(s) { return String(s === null || s === undefined ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function form(f) { var o = {}; $$("input, select, textarea", f).forEach(function (i) { if (i.name) o[i.name] = i.type === "checkbox" ? i.checked : i.value; }); return o; }
  function msg(f, text, bad) { var m = $(".zt-msg", f); if (m) { m.textContent = text || ""; m.className = "zt-msg" + (bad ? " zt-bad" : ""); } }
  function when(iso) { if (!iso) return "\u2014"; var d = new Date(iso); return isNaN(d) ? iso : d.toLocaleString(); }

  /* ---- log in, set up, your password -------------------------------------------------------- */
  function wireLogin() {
    var f = $("#zt-login");
    if (f) f.addEventListener("submit", function (e) {
      e.preventDefault();
      msg(f, "Logging in\u2026");
      Z().post("/api/login", form(f)).then(function (j) {
        location.href = j.must_change ? "/account?first=1" : j.next || "/";
      }).catch(function (err) { msg(f, err.message, true); $("input[name=password]", f).select(); });
    });
    var s = $("#zt-setup");
    if (s) s.addEventListener("submit", function (e) {
      e.preventDefault();
      var v = form(s);
      if (v.password !== v.password2) { msg(s, "The two passwords differ.", true); return; }
      msg(s, "Creating the account\u2026");
      Z().post("/api/setup", v).then(function () { location.href = "/admin"; }).catch(function (err) { msg(s, err.message, true); });
    });
    var p = $("#zt-password");
    if (p) {
      if (/first=1/.test(location.search)) $(".zt-first", p).hidden = false;
      p.addEventListener("submit", function (e) {
        e.preventDefault();
        var v = form(p);
        if (v["new"] !== v.new2) { msg(p, "The two new passwords differ.", true); return; }
        Z().post("/api/account/password", v).then(function () {
          msg(p, "Done: your new password is set.");
          p.reset();
          if (/first=1/.test(location.search)) setTimeout(function () { location.href = "/"; }, 900);
        }).catch(function (err) { msg(p, err.message, true); });
      });
    }
  }

  /* ---- the administration ------------------------------------------------------------------- */
  var ROLES = [];
  function dialog(title, html, onok, okText) {
    var d = doc.createElement("dialog");
    d.className = "zl-dialog zt-dialog";
    d.innerHTML = '<div class="zl-dialog-head"><b>' + esc(title) + '</b><span></span><button type="button" class="zl-iconbtn" data-x aria-label="Close">\u00d7</button></div>' +
      '<form class="zt-dialog-body" method="dialog">' + html + '<p class="zt-msg" role="status"></p><div class="zt-dialog-foot">' +
      (onok ? '<button type="submit" class="zl-btn zl-btn-primary">' + esc(okText || "Save") + "</button>" : "") +
      '<button type="button" class="zl-btn" data-x>' + (onok ? "Cancel" : "Close") + "</button></div></form>";
    d.addEventListener("click", function (e) { if (e.target.closest("[data-x]") || e.target === d) d.close(); });
    d.addEventListener("close", function () { d.remove(); });
    var f = $("form", d);
    f.addEventListener("submit", function (e) {
      e.preventDefault();
      if (!onok) { d.close(); return; }
      Promise.resolve(onok(form(f), f)).then(function (keep) { if (!keep) d.close(); }).catch(function (err) { msg(f, err.message, true); });
    });
    doc.body.appendChild(d);
    d.showModal();
    var first = $("input:not([type=hidden]), select", f);
    if (first) first.focus();
    return d;
  }
  function roleSelect(cur) {
    return '<select name="role">' + ROLES.map(function (r) { return '<option value="' + r.id + '"' + (r.id === cur ? " selected" : "") + ">" + esc(r.label) + "</option>"; }).join("") + "</select>";
  }
  function showTemp(user, temp) {
    dialog("The temporary password of " + user, '<p>Give it to them; they choose their own at the first login. It is shown once.</p>' +
      '<p class="zt-temp"><code>' + esc(temp) + '</code> <button type="button" class="zl-btn zl-btn-sm" data-copy>Copy</button></p>', null);
    var b = $(".zt-temp [data-copy]");
    if (b) b.addEventListener("click", function () { if (navigator.clipboard) navigator.clipboard.writeText(temp); b.textContent = "Copied"; });
  }
  function users(pane) {
    Z().get("/api/admin/users").then(function (j) {
      ROLES = j.roles;
      var me = (Z().session || {}).user || {};
      pane.innerHTML = '<div class="zt-bar"><button type="button" class="zl-btn zl-btn-primary" data-act="add">Add an account</button>' +
        '<span class="zt-grow"></span><span class="zt-muted">' + j.users.length + " accounts</span></div>" +
        '<table class="zt-table"><thead><tr><th>User name</th><th>Name</th><th>E-mail</th><th>Role</th><th>Active</th><th>Last login</th><th></th></tr></thead><tbody>' +
        j.users.map(function (u) {
          return '<tr data-id="' + u.id + '"' + (u.active ? "" : ' class="zt-off"') + "><td><b>" + esc(u.username) + "</b>" + (u.must_change ? ' <span class="zt-chip">temporary password</span>' : "") +
            "</td><td>" + esc(u.name) + "</td><td>" + esc(u.email) + '</td><td><span class="zt-role zt-role-' + u.role + '">' + esc(u.role_label) + "</span></td><td>" +
            (u.active ? "yes" : "no") + "</td><td>" + esc(when(u.last_login)) + '</td><td class="zt-actions">' +
            '<button type="button" class="zl-btn zl-btn-sm" data-act="edit">Edit</button><button type="button" class="zl-btn zl-btn-sm" data-act="reset">Reset password</button>' +
            (u.id !== me.id ? '<button type="button" class="zl-btn zl-btn-sm zt-danger" data-act="delete">Delete</button>' : "") + "</td></tr>";
        }).join("") + "</tbody></table>" +
        '<h3>Roles</h3><dl class="zt-roles">' + j.roles.map(function (r) { return "<dt>" + esc(r.label) + "</dt><dd>" + esc(ROLE_HELP[r.id]) + "</dd>"; }).join("") + "</dl>";
      pane.onclick = function (e) {
        var b = e.target.closest("[data-act]");
        if (!b) return;
        var tr = b.closest("tr");
        var u = tr ? j.users.filter(function (x) { return String(x.id) === tr.getAttribute("data-id"); })[0] : null;
        var act = b.getAttribute("data-act");
        if (act === "add") {
          dialog("Add an account", '<label>User name<input name="username" required minlength="2"></label><label>Name<input name="name"></label>' +
            '<label>E-mail<input name="email" type="email"></label><label>Role' + roleSelect("programmer") + "</label>" +
            '<label>Password <small>(empty: a temporary one, shown once)</small><input name="password" type="password" minlength="8" autocomplete="new-password"></label>',
          function (v) {
            return Z().post("/api/admin/users", v).then(function (r) { users(pane); if (r.temp_password) showTemp(r.user.username, r.temp_password); });
          }, "Add");
        } else if (act === "edit") {
          dialog("Edit " + u.username, '<label>Name<input name="name" value="' + esc(u.name) + '"></label><label>E-mail<input name="email" type="email" value="' + esc(u.email) + '"></label>' +
            "<label>Role" + roleSelect(u.role) + '</label><label class="zt-check"><input type="checkbox" name="active"' + (u.active ? " checked" : "") + "> Active (can log in)</label>",
          function (v) { v.id = u.id; return Z().post("/api/admin/users/update", v).then(function () { users(pane); }); });
        } else if (act === "reset") {
          Z().post("/api/admin/users/reset", { id: u.id }).then(function (r) { users(pane); showTemp(u.username, r.temp_password); }).catch(function (err) { alert(err.message); });
        } else if (act === "delete") {
          dialog("Delete " + u.username + "?", "<p>The account goes; what they did stays in the history and the activity log (under their name).</p>",
            function () { return Z().post("/api/admin/users/delete", { id: u.id }).then(function () { users(pane); }); }, "Delete");
        }
      };
    }).catch(function (err) { pane.innerHTML = '<p class="zt-bad">' + esc(err.message) + "</p>"; });
  }
  var ROLE_HELP = {
    admin: "Everything: the accounts and their roles, access, the activity log; and all a lead can.",
    lead: "The tracker's columns and rows, every cell, the assignments (FL, SL), imports; the dashboard; loading other data.",
    programmer: "The tracker's cells of the rows assigned to them (FL or SL), not the assignments; the analysis pages and the canvas; loading other data.",
    viewer: "Reads everything (the analysis pages, the canvas, the tracker, the dashboard); changes nothing."
  };
  function access(pane) {
    Z().get("/api/admin/settings").then(function (st) {
      pane.innerHTML = '<form class="zt-card zt-settings" id="zt-settings"><h3>Who needs to log in</h3>' +
        '<label class="zt-radio"><input type="radio" name="access" value="login"' + (st.access === "login" ? " checked" : "") + "> <span><b>Every page</b><small>The analysis pages, the canvas and the data too: only the team sees the study.</small></span></label>" +
        '<label class="zt-radio"><input type="radio" name="access" value="open"' + (st.access === "open" ? " checked" : "") + "> <span><b>The team's pages only</b><small>The tracker, the dashboard and the administration; the analysis pages stay open on this host.</small></span></label>" +
        (st.env_access ? '<p class="zt-warn">ZEAL_ACCESS=' + esc(st.env_access) + " is set where Zeal runs: it wins over this choice.</p>" : "") +
        '<label>A session lasts (hours)<input name="session_hours" type="number" min="0.25" max="720" step="0.25" value="' + esc(st.session_hours) + '"></label>' +
        '<button type="submit" class="zl-btn zl-btn-primary">Save</button><p class="zt-msg" role="status"></p></form>';
      var f = $("#zt-settings", pane);
      f.addEventListener("submit", function (e) {
        e.preventDefault();
        var v = form(f);
        v.access = ($("input[name=access]:checked", f) || {}).value;
        v.session_hours = Number(v.session_hours);
        Z().post("/api/admin/settings", v).then(function () { msg(f, "Saved."); }).catch(function (err) { msg(f, err.message, true); });
      });
    }).catch(function (err) { pane.innerHTML = '<p class="zt-bad">' + esc(err.message) + "</p>"; });
  }
  function activity(pane) {
    var q = { user: "", action: "" };
    var paint = function () {
      Z().get("/api/admin/activity?limit=300&user=" + encodeURIComponent(q.user) + "&action=" + encodeURIComponent(q.action)).then(function (j) {
        $("tbody", pane).innerHTML = j.activity.map(function (a) {
          return "<tr><td>" + esc(when(a.at)) + "</td><td>" + esc(a.user) + '</td><td><span class="zt-chip">' + esc(a.action) + "</span></td><td>" + esc(a.target) + '</td><td class="zt-detail">' + esc(a.detail) + "</td></tr>";
        }).join("") || '<tr><td colspan="5" class="zt-muted">Nothing yet.</td></tr>';
      });
    };
    pane.innerHTML = '<div class="zt-bar"><input type="search" class="zl-input" placeholder="Who (a user name)" data-q="user"><select class="zl-select" data-q="action">' +
      '<option value="">Every action</option><option value="login">Logins</option><option value="user.">Accounts</option><option value="tracker.">Tracker</option><option value="settings">Settings</option></select>' +
      '<span class="zt-grow"></span><button type="button" class="zl-btn zl-btn-sm" data-act="refresh">Refresh</button></div>' +
      '<table class="zt-table"><thead><tr><th>When</th><th>Who</th><th>What</th><th>On</th><th>Detail</th></tr></thead><tbody></tbody></table>';
    pane.addEventListener("input", function (e) { var k = e.target.getAttribute("data-q"); if (k) { q[k] = e.target.value; paint(); } });
    pane.addEventListener("click", function (e) { if (e.target.closest('[data-act="refresh"]')) paint(); });
    paint();
  }
  function wireAdmin() {
    var root = $("#zt-admin");
    if (!root) return;
    var shown = {};
    var show = function (tab) {
      $$(".zl-tab", root).forEach(function (t) { t.setAttribute("aria-selected", t.getAttribute("data-tab") === tab ? "true" : "false"); });
      $$(".zt-tabpane", root).forEach(function (p) { p.hidden = p.getAttribute("data-pane") !== tab; });
      var pane = $('.zt-tabpane[data-pane="' + tab + '"]', root);
      if (tab === "users") users(pane);
      else if (tab === "access" && !shown.access) access(pane);
      else if (tab === "activity" && !shown.activity) activity(pane);
      shown[tab] = true;
    };
    $$(".zl-tab", root).forEach(function (t) { t.addEventListener("click", function () { show(t.getAttribute("data-tab")); }); });
    var start = function () { show("users"); };
    if (Z().session) start(); else doc.addEventListener("zeal:session", start, { once: true });
  }

  function start() { wireLogin(); wireAdmin(); }
  if (window.Zeal && window.Zeal.ready) window.Zeal.ready.then(start); else doc.addEventListener("DOMContentLoaded", start);
  window.zealTeam = { dialog: dialog, esc: esc };
})();
