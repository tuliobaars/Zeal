# SPDX-License-Identifier: MIT
"""The app's frame: the top bar and the pages behind it, the same in the
offline page and on Zeal's host (Gen 4: R/html_app.R's frame, its header
and teal's Module / Report menus).

The top bar (``header()``): the logo, the three main views (Pipeline
board, Canvas, TLG Catalog), **Modules** (the outputs by class: demographics,
adverse events, labs, vital signs and ECG, exposure and medications,
efficacy, other graphs, exploratory analyses, data, ADaM pipelines; each a
flyout of its outputs: a click opens the output's template on the canvas,
its blocks ready to change; "module" opens the classic module page, with
the filters of the sidebar), **Learn** (Learn ARD, Why ARD, the Tutorial),
**Report**; then the command bar (Ctrl K), the Tutorial, the data and the
light / dark switch.

The pages (``panes()``): one per module of ``app_tree()``, each with its
title row (Add to Report, Show code) and its sidebar (the data summary and
the filters, filled by zeal_app.js), as Gen 4's offline page had them.

``mode``: "offline" (every page in one HTML file: the canvas and the board
too) or "host" (the pages of /app; the board, the canvas and the catalog
are pages of their own, linked).
"""
from __future__ import annotations

import re
from urllib.parse import quote

from . import pages as P
from .tags import Raw, icon, t

# ---- the modules ---------------------------------------------------------------------------------------

EXPLORATORY = ["File viewer", "Missing Data", "Distribution", "Outliers", "Association", "Bivariate Plots", "Regression",
               "Response Plot", "Scatterplot Matrix", "Scatterplot", "Table Choices", "Principal Component Analysis"]


def _grp(label, *children):
    return {"label": label, "children": list(children)}


def app_tree(mode: str = "offline") -> list:
    """Every page of the frame, as Gen 4's module tree (a string per page, {label, children} per group)."""
    from .app import module_tree
    zeal = module_tree()  # Pipeline board, Free canvas, TLG Catalog, Safety Analysis, Efficacy Analysis
    groups = [x for x in zeal if isinstance(x, dict)]
    top = (["Canvas", "Pipeline board"] if mode == "offline" else []) + \
        ["TLG Catalog", "Learn ARD", "Why ARD", "Visualizations", "Data Table", "Variable Browser"]
    return top + [_grp("Exploratory Analysis", *EXPLORATORY)] + groups


def paths(tree=None, path=()) -> list:
    out = []
    for x in tree if tree is not None else app_tree():
        if isinstance(x, dict):
            out += paths(x["children"], path + (x["label"],))
        else:
            out.append(list(path) + [x])
    return out


def slug(x: str) -> str:
    return re.sub(r"^-+|-+$", "", re.sub(r"[^a-z0-9]+", "-", x.lower()))


def pane_id(path) -> str:
    return "za-m-" + slug(" ".join(path))


def _path_of(leaf: str, mode: str) -> list:
    for p in paths(app_tree(mode)):
        if p[-1] == leaf:
            return p
    raise KeyError(leaf)


def _item(label, tlg=None, module=None, board=None, page=None, sub=None):
    return {"label": label, "tlg": tlg, "module": module, "board": board, "page": page, "sub": sub}


def module_menu() -> list:
    """The top bar's Modules: the outputs by class of output, each class a
    flyout. An item opens its template on the canvas (``tlg``) or the board
    (``board``); ``module``: its classic module page (the leaf of
    app_tree()); ``page``: a page of the frame (the exploratory modules, the
    data)."""
    I = _item
    return [
        {"id": "demographics", "label": "Demographics", "icon": "subjects", "items": [
            I("Demographic Table", "DMT01", "Demographic Table (Safety)"), I("Demographics (ARD)", "DMT01_ARD"),
            I("Patient Disposition", "DST01"), I("Disposition (ARD)", "DST01_ARD"), I("Deaths", "DTHT01"),
            I("Medical History", "MHT01")]},
        {"id": "adverse-events", "label": "Adverse Events", "icon": "ae", "items": [
            I("AE Summary", "AET01", "AE Summary"), I("AE by Term", "AET02", "AE by Term"),
            I("AE Table by Grade", "AET04", "AE Table by Grade"),
            I("AE Rates Adjusted for Patient-Years at Risk", "AET05", "AE Rates Adjusted for Patient-Years at Risk"),
            I("Adverse Events by SMQ Table", "AET09_SMQ", "Adverse Events by SMQ Table"),
            I("Most Common AEs (\u2265 5%)", "AET10"), I("AE Summary (ARD)", "AET01_ARD"), I("AE by Term (ARD)", "AET02_ARD"),
            I("Listing of Adverse Events", "AEL02")]},
        {"id": "labs", "label": "Labs", "icon": "lab", "items": [
            I("Labs Summary", "LBT01", "Labs Summary"), I("Grade Laboratory Abnormality Table", "LBT07", "Grade Laboratory Abnormality Table"),
            I("Highest Grade Post-Baseline", "LBT14", "Laboratory test results with highest grade post-baseline"),
            I("Laboratory Abnormalities", "LBT04"), I("Marked Abnormalities", "LBT05")]},
        {"id": "vitals-ecg", "label": "Vital Signs & ECG", "icon": "heart", "items": [
            I("Vital Signs Abnormality", "VST02", "Vital Signs Abnormality"), I("Vital Signs by Visit", "VST01"),
            I("ECG Shift Table by Arm", "EGT02", "ECG Shift Table by Arm"), I("ECG by Visit", "EGT01"),
            I("Line Plot", "MNG01", "Line Plot")]},
        {"id": "exposure-meds", "label": "Exposure & Medications", "icon": "pill", "items": [
            I("Exposure Summary", "EXT01", "Exposure Summary"), I("Duration of Exposure Table", "RMPT01", "Duration of Exposure Table"),
            I("Concomitant Medication", "CMT01A", "Concomitant Medication"), I("Medications by Preferred Term", "CMT02_PT")]},
        {"id": "efficacy", "label": "Efficacy", "icon": "curve", "items": [
            I("Kaplan Meier Plot", "KMG01", "Kaplan Meier Plot"), I("Time To Event Table", "TTET01", "Time To Event Table"),
            I("Cox Regression", "COXT01", "Cox Reg"), I("Survival Forest Plot", "FSTG02", "Survival Forest Plot"),
            I("Response Forest Plot", "FSTG01", "Response Forest Plot"), I("Response Table", "RSPT01", "Response Table"),
            I("Logistic Regression", "LGRT02", "Logistic Regression"), I("ANCOVA Table", "AOVT01", "ANCOVA Table"),
            I("MMRM", "MMRMT01", "MMRM"), I("Duration of Response", "DORT01")]},
        {"id": "graphs", "label": "Graphs", "icon": "chart", "items": [
            I("Mean Plot", "MNG01"), I("Box Plot", "BWG01"), I("Bar Chart", "BRG01"), I("Confidence Interval Plot", "CIG01"),
            I("Individual Patient Plot", "IPPG01"), I("Lattice Graph", "LTG01")]},
        {"id": "exploratory", "label": "Exploratory", "icon": "explore", "items": [I(x, page=x) for x in EXPLORATORY]},
        {"id": "data", "label": "Data", "icon": "data", "items": [
            I("Data Table", page="Data Table", sub="every dataset, row by row"), I("Variable Browser", page="Variable Browser", sub="every column, summarised"),
            I("Visualizations", page="Visualizations", sub="survival, adverse events, demographics, disposition")]},
        {"id": "adam", "label": "ADaM pipelines", "icon": "board", "items": [
            I("Safety study: ADSL and ADAE", board="ZEAL_STUDY"), I("ADSL: subject level", board="ZEAL_ADSL"),
            I("ADSL: older population", board="ZEAL_ADSL_65"), I("ADAE: adverse events", board="ZEAL_ADAE")]},
    ]


# the icons of the menu's classes (16 px line icons, as zeal.tags)
MENU_ICONS = {
    "subjects": '<circle cx="6" cy="5.5" r="2.2"/><path d="M2 13c0-2.2 1.8-4 4-4s4 1.8 4 4"/><circle cx="11.5" cy="6.5" r="1.7"/><path d="M10.8 9.4c2 .1 3.2 1.6 3.2 3.6"/>',
    "ae": '<path d="M1.5 8.5h3l1.5-4 2.5 8 2-6 1 2h3"/>',
    "lab": '<path d="M6 2h4M6.5 2v4.5L3 13a1 1 0 0 0 .9 1.5h8.2A1 1 0 0 0 13 13L9.5 6.5V2"/><path d="M4.5 10h7"/>',
    "heart": '<path d="M8 13.5S2 10 2 6a3 3 0 0 1 6-1 3 3 0 0 1 6 1c0 4-6 7.5-6 7.5z"/>',
    "pill": '<rect x="1.8" y="5.5" width="12.4" height="5" rx="2.5" transform="rotate(-30 8 8)"/><path d="M6.2 5 9.3 10.3"/>',
    "curve": '<path d="M2 3v10.5h12"/><path d="M3.5 4h3v2.5h2.5v3h3v2"/>',
    "chart": '<path d="M2.5 13.5h11"/><path d="M4.5 11V8M8 11V4.5M11.5 11V6.5"/>',
    "explore": '<circle cx="7" cy="7" r="4.5"/><path d="m10.5 10.5 3 3"/><path d="M5 7.5 6.5 6l1.5 2L9 6.5"/>',
    "data": '<ellipse cx="8" cy="4" rx="5" ry="2"/><path d="M3 4v8c0 1.1 2.2 2 5 2s5-.9 5-2V4M3 8c0 1.1 2.2 2 5 2s5-.9 5-2"/>',
    "board": '<rect x="1.5" y="2.5" width="3.5" height="11" rx="1"/><rect x="6.25" y="2.5" width="3.5" height="11" rx="1"/><rect x="11" y="2.5" width="3.5" height="11" rx="1"/>',
}


def _micon(name: str) -> Raw:
    from .tags import svg_icon
    return svg_icon(MENU_ICONS.get(name, ""), 16, "tn-icon")


def _title(tid: str) -> str:
    from . import templates
    e = P.entry(tid)
    if e:
        return f"{tid} \u00b7 {e['type']}"
    z = templates.by_id(tid)
    return f"{tid} \u00b7 {z['title']}" if z else tid


def _href(mode, kind, value, key=None) -> str:
    q = ("&data=" + quote(key)) if key else ""
    if kind == "tlg":
        return f"/canvas?template={quote(value)}{q}"
    if kind == "board":
        return f"/?template={quote(value)}{q}"
    return ("/app" + ("?data=" + quote(key) if key else "") + "#/" + "/".join(slug(x) for x in value))


def menu_modules(mode: str, key=None) -> Raw:
    """The Modules menu: a class per row, its outputs in a flyout."""
    groups = []
    for g in module_menu():
        rows = []
        for it in g["items"]:
            alt = None
            if it["module"]:
                p = _path_of(it["module"], mode)
                if mode == "offline":
                    alt = t.button({"type": "button", "class": "zl-fly-alt", "data-za-go": "#" + pane_id(p),
                                    "title": f"The classic module: {' / '.join(p)}, with the filters of the sidebar"}, "module")
                else:
                    alt = t.a({"class": "zl-fly-alt", "href": _href(mode, "page", p, key),
                               "title": f"The classic module: {' / '.join(p)}, with the filters of the sidebar"}, "module")
            if it["tlg"]:
                attrs = {"class": "zl-fly-main", "role": "menuitem", "title": f"Open {it['tlg']} on the canvas: its blocks, its result, its code"}
                sub = _title(it["tlg"])
                if mode == "offline":
                    main = t.button(dict(attrs, type="button", **{"data-bk-open": it["tlg"]}), t.span(None, it["label"]), t.small(None, sub))
                else:
                    main = t.a(dict(attrs, href=_href(mode, "tlg", it["tlg"], key)), t.span(None, it["label"]), t.small(None, sub))
            elif it["board"]:
                attrs = {"class": "zl-fly-main", "role": "menuitem", "title": "Open this pipeline on the board: its blocks in their regions, left to right"}
                if mode == "offline":
                    main = t.button(dict(attrs, type="button", **{"data-zb-open": it["board"]}), t.span(None, it["label"]), t.small(None, _title(it["board"])))
                else:
                    main = t.a(dict(attrs, href=_href(mode, "board", it["board"], key)), t.span(None, it["label"]), t.small(None, _title(it["board"])))
            else:
                p = _path_of(it["page"], mode)
                attrs = {"class": "zl-fly-main", "role": "menuitem", "title": " / ".join(p)}
                sub = it.get("sub") or " / ".join(p[:-1]) or "page"
                if mode == "offline":
                    main = t.button(dict(attrs, type="button", **{"data-za-go": "#" + pane_id(p)}), t.span(None, it["label"]), t.small(None, sub))
                else:
                    main = t.a(dict(attrs, href=_href(mode, "page", p, key)), t.span(None, it["label"]), t.small(None, sub))
            rows.append(t.div({"class": "zl-fly-row"}, main, alt))
        groups.append(t.div({"class": "zl-mega-group", "data-group": g["id"]},
                            t.button({"type": "button", "class": "zl-mega-head", "role": "menuitem", "aria-haspopup": "menu", "aria-expanded": "false"},
                                     _micon(g["icon"]), t.span({"class": "zl-mega-label"}, g["label"]),
                                     t.span({"class": "zl-mega-n"}, str(len(g["items"]))), icon("chevron", 14, "tn-icon zl-mega-chev")),
                            t.div({"class": "zl-fly", "role": "menu", "aria-label": g["label"]},
                                  t.div({"class": "zl-fly-title"}, g["label"],
                                        t.small(None, "click: open on the canvas \u00b7 module: the classic page" if any(i["tlg"] for i in g["items"]) else "")),
                                  rows)))
    return t.div({"class": "zl-menu", "data-zl-menu": "modules"},
                 t.button({"type": "button", "class": "zl-navlink zl-menu-toggle", "aria-haspopup": "menu", "aria-expanded": "false",
                           "title": "Every output by class: opens on the canvas as blocks"},
                          icon("modules"), t.span(None, "Modules"), icon("caret", 14, "tn-icon zl-caret")),
                 t.div({"class": "zl-menu-panel zl-mega", "role": "menu", "aria-label": "Modules"}, groups))


def _menu(name, label, ic, items) -> Raw:
    return t.div({"class": "zl-menu", "data-zl-menu": name},
                 t.button({"type": "button", "class": "zl-navlink zl-menu-toggle", "aria-haspopup": "menu", "aria-expanded": "false"},
                          icon(ic), t.span(None, label), icon("caret", 14, "tn-icon zl-caret")),
                 t.div({"class": "zl-menu-panel", "role": "menu", "aria-label": label}, items))


def menu_learn(mode: str, key=None) -> Raw:
    def go(leaf, text, sub, ic):
        p = _path_of(leaf, mode)
        body = [icon(ic), t.span(None, text, t.small(None, sub))]
        if mode == "offline":
            return t.button({"type": "button", "class": "zl-menu-item", "role": "menuitem", "data-za-go": "#" + pane_id(p)}, *body)
        return t.a({"class": "zl-menu-item", "role": "menuitem", "href": _href(mode, "page", p, key)}, *body)
    tut_body = [icon("grad"), t.span(None, "Tutorial", t.small(None, "eight lessons, on a canvas of their own"))]
    tut = (t.button({"type": "button", "class": "zl-menu-item", "role": "menuitem", "data-za-tutorial": "1"}, *tut_body) if mode == "offline" else
           t.a({"class": "zl-menu-item", "role": "menuitem", "href": "/canvas" + ("?data=" + quote(key) if key else "") + "#tutorial"}, *tut_body))
    return _menu("learn", "Learn", "learn", [
        go("Learn ARD", "Learn ARD", "the ARD inspector, lessons, cheat sheet", "ard"),
        go("Why ARD", "Why ARD", "the story, in five minutes", "story"), tut])


def menu_report(mode: str, key=None) -> Raw:
    if mode == "offline":
        prev = t.button({"type": "button", "class": "zl-menu-item", "role": "menuitem", "data-za-go": "#za-m-report"}, icon("report"),
                        t.span(None, "Preview", t.small(None, "what Add to Report kept")))
    else:
        prev = t.a({"class": "zl-menu-item", "role": "menuitem", "href": "/app" + ("?data=" + quote(key) if key else "") + "#/report/preview"},
                   icon("report"), t.span(None, "Preview", t.small(None, "what Add to Report kept")))
    return _menu("report", "Report", "report", [
        prev,
        t.button({"type": "button", "class": "zl-menu-item", "role": "menuitem", "data-za-report": "download"}, icon("download"),
                 t.span(None, "Download (HTML)", t.small(None, "the cards and their code"))),
        t.button({"type": "button", "class": "zl-menu-item", "role": "menuitem", "data-za-report": "reset"}, icon("trash"),
                 t.span(None, "Reset the report", t.small(None, "remove every card")))])


def header(mode: str = "offline", key=None, data_label: str = "", logo: str = "", right=None, cmd: bool = True) -> Raw:
    """The top bar. ``right``: the host's own right-hand side (its study, its
    Data button, a page's tools); ``cmd``: with the command bar (Ctrl K)."""
    def view(label, ic, leaf, href, nav):
        if mode == "offline":
            p = _path_of(leaf, mode)
            return t.button({"type": "button", "class": "zl-navlink", "data-za-go": "#" + pane_id(p), "data-nav": nav}, icon(ic), t.span(None, label))
        return t.a({"class": "zl-navlink", "href": href + ("?data=" + quote(key) if key else ""), "data-nav": nav}, icon(ic), t.span(None, label))
    views = [view("Pipeline board", "board", "Pipeline board", "/", "board"), view("Canvas", "canvas", "Canvas", "/canvas", "canvas"),
             view("TLG Catalog", "Table", "TLG Catalog", "/catalog", "catalog")]
    figure = data_label.rsplit(" \u00b7 ", 1)
    own = list(right or [])
    right = [
        t.button({"type": "button", "class": "tn-cmd zl-cmd", "data-tn-action": "palette", "aria-label": "Jump to a module, an output or an action",
                  "aria-keyshortcuts": "Control+K Meta+K"}, icon("search"), t.span({"class": "tn-cmd-label"}, "Jump to\u2026"), t.kbd({"class": "tn-cmd-key"}, "Ctrl K")),
    ] if cmd else []
    right += own
    if mode == "offline":
        right.append(t.button({"type": "button", "class": "bk-tutorial-btn zl-tutorial-btn", "data-za-tutorial": "1", "data-bk-page": "zl-canvas-page",
                               "title": "Eight short lessons, on a canvas of their own: your canvas stays as it is"},
                              t.span({"class": "bk-tutorial-ico", "aria-hidden": "true"}, icon("grad", 18)),
                              t.span({"class": "bk-tutorial-label"}, "Tutorial"), t.span({"class": "bk-tutorial-sub"}, "8 lessons")))
        right.append(t.button({"type": "button", "class": "tn-status tn-status-btn zl-status", "data-tn-action": "data-source", "aria-haspopup": "dialog",
                               "title": f"Data: {data_label}. Click to change the data: the app's data, a sample study or your files"},
                              t.span({"class": "tn-status-dot", "aria-hidden": "true"}),
                              t.span({"class": "tn-status-source"}, figure[0]),
                              t.span({"class": "tn-status-figure"}, t.span({"class": "tn-status-num"}, figure[1].split(" ")[0] if len(figure) > 1 else ""), " ",
                                     t.span({"class": "tn-status-unit"}, "subjects" if len(figure) > 1 else "")),
                              t.span({"class": "tn-status-time", "role": "status"})))
    if cmd:
        right.append(t.button({"type": "button", "class": "zl-iconbtn zl-appear-btn", "data-tn-action": "appearance", "aria-haspopup": "dialog",
                               "aria-expanded": "false", "title": "Appearance (A): text size, spacing, accent, corners, contrast, motion",
                               "aria-label": "Appearance: text size, spacing, accent and more"}, icon("density")))
    right.append(t.button({"type": "button", "class": "zl-theme-toggle", "id": "zl-theme", "data-tn-action": "theme", "aria-label": "Switch light / dark",
                           "title": "Light / dark (T)"}, t.span({"class": "zl-theme-ico zl-theme-moon"}, icon("moon")),
                          t.span({"class": "zl-theme-ico zl-theme-sun"}, icon("sun")), t.span({"class": "zl-theme-label"}, "Dark")))
    brand_href = "#/canvas" if mode == "offline" else "/" + ("?data=" + quote(key) if key else "")
    return t.header({"class": "zl-header"},
                    t.a({"class": "zl-brand", "href": brand_href, "aria-label": "Zeal, home", "title": "Zeal: clinical analysis, block by block"}, Raw(logo)),
                    t.nav({"class": "zl-nav", "aria-label": "Views"}, views, t.span({"class": "zl-nav-sep", "aria-hidden": "true"}),
                          menu_modules(mode, key), menu_learn(mode, key), menu_report(mode, key)),
                    t.div({"class": "zl-header-right"}, right))


# ---- the pages -----------------------------------------------------------------------------------------


def _sidebar_layout(body, open_: bool = True) -> Raw:
    return t.div({"class": "bslib-sidebar-layout" + ("" if open_ else " sidebar-collapsed"), "data-bslib-sidebar-open": "desktop" if open_ else "closed"},
                 t.div({"class": "main"}, body),
                 t.aside({"class": "sidebar", "hidden": True}, t.div({"class": "sidebar-content"}, t.div({"class": "za-side"}))),
                 t.button({"class": "collapse-toggle", "type": "button", "title": "Show / hide the filters", "aria-expanded": "true" if open_ else "false"},
                          icon("chevron", 14, "tn-icon collapse-icon")))


def panes(mode: str = "offline", canvas_html: str = "", board_html: str = "") -> Raw:
    """Every page of the frame (a tab pane each), and the hidden triggers the
    router and the command bar read (the pages' paths)."""
    from .app import classic_tlg
    classic = classic_tlg()
    tree = app_tree(mode)
    ps = paths(tree)
    own = {"TLG Catalog": lambda: P.tlg_catalog("tlg"), "Learn ARD": lambda: P.learn_ard("learn"),
           "Why ARD": lambda: P.why_ard("why"), "Visualizations": lambda: P.visualizations("viz"),
           "Canvas": lambda: Raw(canvas_html), "Pipeline board": lambda: Raw(board_html)}
    first = ps[0]
    out = []
    for p in ps:
        leaf = p[-1]
        if leaf in own and len(p) == 1:
            body = own[leaf]()
        elif p[0] == "Efficacy Analysis" and leaf in classic:
            body = P.tlg_page("eff-" + slug(leaf), P.entry(classic[leaf]))
        else:
            body = [P.bridge(classic[leaf]) if p[0] == "Safety Analysis" and leaf in classic else None,
                    t.div({"class": "za-mod", "data-za-mod": slug(leaf)}, t.div({"class": "za-mod-boot"}, "Opening\u2026"))]
        full = leaf in ("Canvas", "Pipeline board")
        tools = None if full else t.div({"class": "za-module-tools"},
                                        t.button({"type": "button", "class": "btn btn-outline-primary btn-sm", "data-za-act": "report"}, Raw("&#43;"), " Add to Report"),
                                        t.button({"type": "button", "class": "btn btn-outline-primary btn-sm", "data-za-act": "code"}, icon("code", 14), " Show code"))
        head = None if full else t.div({"class": "za-module-header"}, t.h4({"class": "za-module-title"}, " / ".join(["Home"] + p)), tools)
        inner = body if full else _sidebar_layout(body, open_=leaf not in ("Why ARD",))
        out.append(t.div({"class": "tab-pane" + (" active show" if p == first else "") + (" za-full" if full else ""), "id": pane_id(p),
                          "role": "tabpanel", "data-value": leaf, "data-za-path": " / ".join(p)}, head, inner))
    out.append(t.div({"class": "tab-pane", "id": "za-m-report", "role": "tabpanel", "data-value": "Preview", "data-za-path": "Report / Preview"},
                     t.div({"class": "za-module-header"}, t.h4({"class": "za-module-title"}, "Home / Report / Preview")),
                     t.div({"class": "za-mod za-report", "data-za-mod": "report"})))
    triggers = [t.a({"href": "#" + pane_id(p), "data-bs-toggle": "tab", "data-bs-target": "#" + pane_id(p), "role": "tab",
                     "data-value": p[-1], "data-tn-groups": " / ".join(p[:-1]) or None}, p[-1]) for p in ps]
    triggers.append(t.a({"href": "#za-m-report", "data-bs-toggle": "tab", "data-bs-target": "#za-m-report", "role": "tab",
                         "data-value": "Preview", "data-tn-groups": "Report"}, "Preview"))
    # the snapshot and filter managers (zeal_ui.js docks them into the module shown)
    topbar = t.div({"class": "za-topbar"},
                   t.button({"type": "button", "class": "btn btn-link", "id": "za-snapshot", "title": "Snapshot Manager"}, icon("camera", 15),
                            t.span({"class": "tool-label"}, "Snapshot Manager")),
                   t.button({"type": "button", "class": "btn btn-link", "id": "za-filter-manager", "title": "Filter Manager"}, icon("funnel", 15),
                            t.span({"class": "tool-label"}, "Filter Manager")))
    return t.div({"class": "tabbable za-tabbable"}, topbar,
                 t.div({"class": "za-triggers", "hidden": True, "aria-hidden": "true"}, triggers),
                 t.div({"class": "tab-content"}, out))


def index(mode: str = "offline") -> dict:
    """The command bar's index: every page (its path and kind) and every output."""
    def kind(p):
        leaf = p[-1].lower()
        if leaf in ("canvas", "pipeline board"):
            return "canvas"
        if leaf in ("tlg catalog", "learn ard", "why ard"):
            return "catalog"
        if re.search(r"data table|variable browser|file viewer", leaf):
            return "data"
        if re.search(r"plot|forest|kaplan|scatter|bivariate|association|\bregression\b|distribution|outlier|principal|missing|visuali", leaf):
            return "graph"
        return "table"
    return {"modules": [{"path": p, "kind": kind(p)} for p in paths(app_tree(mode))],
            "tlg": [{"id": e["id"], "title": e["title"], "type": e["type"], "topic": e["topic"]} for e in P.entries()]}


def frame(mode: str = "offline", key=None, data_label: str = "", logo: str = "", canvas_html: str = "", board_html: str = "") -> str:
    """The whole frame: the top bar, the pages, the footer."""
    import json
    idx = json.dumps(index(mode)).replace("</", "<\\/")
    return str(t.div({"class": "zl-app", "data-mode": mode},
                     header(mode, key, data_label, logo),
                     Raw(f'<script type="application/json" id="tn-index">{idx}</script>'),
                     t.main({"class": "zl-main za-main", "id": "zl-main"}, panes(mode, canvas_html, board_html)),
                     P.footer()))
