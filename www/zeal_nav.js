/* SPDX-License-Identifier: MIT
 * Zeal's navigation: the top bar's menus (Modules, with a flyout per class
 * of output; Learn; Report), the light / dark switch, and the pages of the
 * frame (zeal/frame.py): tabs, their sidebars, dialogs.
 *
 * The pages were Bootstrap's tabs and modals in Gen 4; the scripts that
 * drive them (zeal_app.js, zeal_ui.js, the canvas) still speak that API, so
 * this file answers it with a few lines instead of Bootstrap:
 *
 *   window.bootstrap.Tab.getOrCreateInstance(trigger).show()   a page, shown
 *     (its trigger: [data-bs-toggle="tab"][data-bs-target="#id"]); the
 *     event "shown.bs.tab" on the trigger, as Bootstrap sends it
 *   window.bootstrap.Modal.getOrCreateInstance(el): show(), hide(),
 *     dispose(); getInstance(el); "hidden.bs.modal"; [data-bs-dismiss]
 *   a sidebar layout (.bslib-sidebar-layout): its toggle folds the sidebar
 *
 * Buttons of the top bar: [data-za-go="#pane"] shows a page,
 * [data-zb-open="ZEAL_ADSL"] opens a pipeline on the board,
 * [data-za-tutorial] the Tutorial (the canvas's lessons), #zl-theme
 * switches light / dark (kept: localStorage "zeal:theme").
 */
(function () {
  "use strict";
  var doc = document;
  var root = doc.documentElement;
  var $ = function (s, el) { return (el || doc).querySelector(s); };
  var $$ = function (s, el) { return Array.prototype.slice.call((el || doc).querySelectorAll(s)); };

  /* ---- light / dark ------------------------------------------------------------------------- */
  function mode() { return root.getAttribute("data-zl-theme") === "dark" ? "dark" : "light"; }
  function paintTheme() {
    var dark = mode() === "dark";
    $$("#zl-theme, .zl-theme-toggle").forEach(function (b) {
      b.setAttribute("aria-pressed", dark ? "true" : "false");
      var l = $(".zl-theme-label", b);
      if (l) l.textContent = dark ? "Light" : "Dark";
      b.title = dark ? "Switch to light (T)" : "Switch to dark (T)";
    });
  }
  function theme(t) {
    if (t === undefined) t = mode() === "dark" ? "light" : "dark";
    root.setAttribute("data-zl-theme", t);
    root.setAttribute("data-bs-theme", t);
    try { localStorage.setItem("zeal:theme", t); } catch (e) { /* ignore */ }
    paintTheme();
    doc.dispatchEvent(new CustomEvent("zeal:theme", { detail: t }));
  }
  (function () {
    var t = null;
    try { t = localStorage.getItem("zeal:theme"); } catch (e) { /* ignore */ }
    if (t === "dark" || t === "light") { root.setAttribute("data-zl-theme", t); root.setAttribute("data-bs-theme", t); }
  })();

  /* ---- pages (tabs) ------------------------------------------------------------------------- */
  function targetOf(t) {
    var s = t.getAttribute("data-bs-target") || t.getAttribute("href") || "";
    return s.charAt(0) === "#" && s.length > 1 ? doc.getElementById(s.slice(1)) : null;
  }
  function showTab(trigger) {
    var pane = targetOf(trigger);
    if (!pane) return;
    var content = pane.parentElement;
    var before = $(":scope > .tab-pane.active", content);
    if (before === pane && pane.classList.contains("active")) { paintNav(pane); return; }
    $$(":scope > .tab-pane", content).forEach(function (p) { var on = p === pane; p.classList.toggle("active", on); p.classList.toggle("show", on); });
    $$('[data-bs-toggle="tab"]').forEach(function (t) {
      var p = targetOf(t);
      if (p && p.parentElement === content) { var on = p === pane; t.classList.toggle("active", on); t.setAttribute("aria-selected", on ? "true" : "false"); }
    });
    paintNav(pane);
    var ev = new CustomEvent("shown.bs.tab", { bubbles: true, detail: { previous: before } });
    ev.relatedTarget = before;
    trigger.dispatchEvent(ev);
    if (window.jQuery) { try { window.jQuery(trigger).trigger("shown.bs.tab"); } catch (e) { /* ignore */ } }
  }
  // the top bar says which page is shown (its view, its menu)
  function paintNav(pane) {
    if (!pane || !pane.id) return;
    $$(".zl-header [data-za-go]").forEach(function (b) {
      var on = b.getAttribute("data-za-go") === "#" + pane.id;
      if (b.classList.contains("zl-navlink")) { if (on) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current"); }
    });
    $$(".zl-menu").forEach(function (m) {
      var inside = !!$('[data-za-go="#' + pane.id + '"]', m);
      m.classList.toggle("zl-menu-here", inside);
    });
  }
  function go(sel) {
    var t = $('.za-triggers [data-bs-target="' + sel + '"]') || $('[data-bs-toggle="tab"][data-bs-target="' + sel + '"]');
    if (t) showTab(t);
    return t;
  }
  var Tab = {
    getOrCreateInstance: function (el) { return { show: function () { showTab(el); } }; },
    getInstance: function (el) { return { show: function () { showTab(el); } }; }
  };

  /* ---- dialogs (modal) ---------------------------------------------------------------------- */
  var modals = [];
  function Modal(el) { this.el = el; this.backdrop = null; }
  Modal.prototype.show = function () {
    var el = this.el, self = this;
    this.backdrop = doc.createElement("div");
    this.backdrop.className = "modal-backdrop show";
    doc.body.appendChild(this.backdrop);
    el.style.display = "block";
    el.classList.add("show");
    el.setAttribute("aria-modal", "true");
    el.removeAttribute("aria-hidden");
    doc.body.classList.add("modal-open");
    this.onclick = function (e) {
      if (e.target === el || (e.target.closest && e.target.closest('[data-bs-dismiss="modal"]'))) self.hide();
    };
    el.addEventListener("click", this.onclick);
    var f = $("input, select, textarea, button:not(.btn-close)", el) || $(".btn-close", el);
    if (f) setTimeout(function () { try { f.focus(); } catch (e) { /* ignore */ } }, 30);
    el.dispatchEvent(new CustomEvent("shown.bs.modal", { bubbles: true }));
  };
  Modal.prototype.hide = function () {
    var el = this.el;
    if (!el.classList.contains("show")) return;
    el.classList.remove("show");
    el.style.display = "none";
    el.setAttribute("aria-hidden", "true");
    if (this.backdrop) this.backdrop.remove();
    this.backdrop = null;
    if (!$(".modal.show")) doc.body.classList.remove("modal-open");
    el.removeEventListener("click", this.onclick);
    el.dispatchEvent(new CustomEvent("hidden.bs.modal", { bubbles: true }));
  };
  Modal.prototype.dispose = function () {
    var i = modals.indexOf(this);
    if (i >= 0) modals.splice(i, 1);
  };
  Modal.getInstance = function (el) { return modals.filter(function (m) { return m.el === el; })[0] || null; };
  Modal.getOrCreateInstance = function (el) {
    var m = Modal.getInstance(el);
    if (!m) { m = new Modal(el); modals.push(m); }
    return m;
  };

  window.bootstrap = window.bootstrap || { Tab: Tab, Modal: Modal };

  /* ---- the top bar's menus ------------------------------------------------------------------ */
  function closeMenus(except) {
    $$(".zl-menu.open").forEach(function (m) {
      if (m === except) return;
      m.classList.remove("open");
      var b = $(".zl-menu-toggle", m);
      if (b) b.setAttribute("aria-expanded", "false");
      $$(".zl-mega-group.open", m).forEach(function (g) { g.classList.remove("open"); var h = $(".zl-mega-head", g); if (h) h.setAttribute("aria-expanded", "false"); });
    });
  }
  function openMenu(m) {
    closeMenus(m);
    m.classList.add("open");
    $(".zl-menu-toggle", m).setAttribute("aria-expanded", "true");
    // the Modules menu opens on the class of the page shown, else the first
    if ($(".zl-mega", m) && !$(".zl-mega-group.open", m)) {
      var here = $(".zl-mega-group .zl-current", m);
      openGroup(here ? here.closest(".zl-mega-group") : $(".zl-mega-group", m));
    }
  }
  function openGroup(g) {
    if (!g) return;
    $$(".zl-mega-group.open", g.parentElement).forEach(function (x) {
      if (x !== g) { x.classList.remove("open"); $(".zl-mega-head", x).setAttribute("aria-expanded", "false"); }
    });
    g.classList.add("open");
    $(".zl-mega-head", g).setAttribute("aria-expanded", "true");
  }
  var hoverTimer = 0;
  doc.addEventListener("mouseover", function (e) {
    var head = e.target.closest && e.target.closest(".zl-mega-head");
    if (!head) return;
    clearTimeout(hoverTimer);
    hoverTimer = setTimeout(function () { openGroup(head.closest(".zl-mega-group")); }, 90);
  });

  doc.addEventListener("click", function (e) {
    var el = e.target;
    var tog = el.closest && el.closest(".zl-menu-toggle");
    if (tog) {
      var m = tog.closest(".zl-menu");
      if (m.classList.contains("open")) closeMenus(); else openMenu(m);
      return;
    }
    var head = el.closest && el.closest(".zl-mega-head");
    if (head) { openGroup(head.closest(".zl-mega-group")); return; }
    var thm = el.closest && el.closest("#zl-theme, .zl-theme-toggle");
    if (thm) { e.preventDefault(); theme(); return; }
    var goBtn = el.closest && el.closest("[data-za-go]");
    if (goBtn) { e.preventDefault(); closeMenus(); go(goBtn.getAttribute("data-za-go")); return; }
    var board = el.closest && el.closest("[data-zb-open]");
    if (board) {
      e.preventDefault();
      closeMenus();
      go("#za-m-pipeline-board");
      var id = board.getAttribute("data-zb-open");
      var tries = 0;
      (function open() {
        if (window.ZealBoard && window.ZealBoard.useTemplate && window.ZealBoard.state && window.ZealBoard.state.cfg) { window.ZealBoard.useTemplate(id); return; }
        if (tries++ < 50) setTimeout(open, 100);
      })();
      return;
    }
    var tut = el.closest && el.closest("[data-za-tutorial]");
    if (tut) {
      e.preventDefault();
      closeMenus();
      go("#za-m-canvas");
      // the header's button switches the canvas's view itself (zeal_editor.js: data-bk-view); the menu's opens the lessons
      if (!tut.hasAttribute("data-bk-view")) setTimeout(function () { if (window.zealCanvas && window.zealCanvas.showTutorial) window.zealCanvas.showTutorial(true); }, 30);
      return;
    }
    if (el.closest && el.closest(".zl-menu-panel [role='menuitem'], .zl-menu-panel [data-bk-open], .zl-menu-panel a")) { closeMenus(); return; }
    if (!(el.closest && el.closest(".zl-menu"))) closeMenus();
    // a page's trigger
    var t = el.closest && el.closest('[data-bs-toggle="tab"]');
    if (t) { e.preventDefault(); showTab(t); return; }
    // a sidebar folds
    var ct = el.closest && el.closest(".bslib-sidebar-layout > .collapse-toggle");
    if (ct) {
      var lay = ct.parentElement;
      var collapsed = !lay.classList.contains("sidebar-collapsed");
      lay.classList.toggle("sidebar-collapsed", collapsed);
      var sb = $(":scope > .sidebar", lay);
      if (sb) sb.hidden = collapsed;
      ct.setAttribute("aria-expanded", collapsed ? "false" : "true");
      lay.dispatchEvent(new CustomEvent("transitionend", { bubbles: true }));
    }
  });
  doc.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && $(".zl-menu.open")) { closeMenus(); return; }
    var head = e.target.closest && e.target.closest(".zl-mega-head");
    if (head && (e.key === "ArrowRight" || e.key === "Enter")) {
      e.preventDefault();
      var g = head.closest(".zl-mega-group");
      openGroup(g);
      var first = $(".zl-fly [role='menuitem']", g);
      if (first) first.focus();
    }
    if (head && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
      e.preventDefault();
      var heads = $$(".zl-mega-head", head.closest(".zl-mega"));
      var n = heads[(heads.indexOf(head) + (e.key === "ArrowDown" ? 1 : heads.length - 1)) % heads.length];
      n.focus();
      openGroup(n.closest(".zl-mega-group"));
    }
    var item = e.target.closest && e.target.closest(".zl-fly [role='menuitem']");
    if (item && e.key === "ArrowLeft") { e.preventDefault(); $(".zl-mega-head", item.closest(".zl-mega-group")).focus(); }
  });

  // mark the menu item of the page shown (host pages: by address)
  function markCurrent() {
    var here = location.pathname + location.search;
    $$(".zl-menu-panel a[href]").forEach(function (a) {
      var u = new URL(a.getAttribute("href"), location.href);
      a.classList.toggle("zl-current", u.pathname + u.search === here && !u.hash);
    });
  }

  function start() {
    paintTheme();
    markCurrent();
    var active = $(".za-tabbable > .tab-content > .tab-pane.active");
    if (active) paintNav(active);
  }
  if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", start); else start();

  window.ZealNav = { theme: theme, mode: mode, go: go, showTab: showTab, closeMenus: closeMenus, paint: start };
})();
