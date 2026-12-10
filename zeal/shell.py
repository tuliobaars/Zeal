# SPDX-License-Identifier: MIT
"""Zeal's shell: the header every page has (the host's pages and the offline
page), its Modules menu and its index (the Jump bar, Ctrl/Cmd+K).

The header: the logo; the Modules menu (the analyses grouped by class:
demographics, adverse events, labs, vital signs, exposure, efficacy, the ARD
outputs, the ADaM pipelines, the exploratory modules, the visualizations),
a nested menu whose items open the canvas with the template's blocks (or
the module's page); the views (pipeline board, canvas, TLG Catalog,
visualizations, Learn: Learn ARD, Why ARD, the Tutorial); on the right the
Jump bar, the study and its Data dialog, the Report and the light / dark
switch. The same markup on the host (links to its pages) and offline (links
to the page's own views, #/...): ``header(mode=...)``.

Gen 4 (the R app) had these as teal's "Module" and "Report" menus and its own
header (R/app_ui.R and its interaction script, inst/www); Zeal writes them in Python and
JavaScript (www/zeal_shell.js).
"""
from __future__ import annotations

import html
import json
import re

from .paths import WWW

esc = html.escape


def slug(x: str) -> str:
    return re.sub(r"^-+|-+$", "", re.sub(r"[^a-z0-9]+", "-", str(x).lower()))


# ---- the Modules menu -----------------------------------------------------------------------------
# item kinds: "tlg" (a template: the canvas opens with its blocks; `module`: its classic view, a page
# drawn in the browser), "pipeline" (a canvas template), "module" (a page of the app), "viz" (a view of
# the Visualizations page)

def _t(label, tid, module=None):
    return {"kind": "tlg", "label": label, "id": tid, "module": module}


def _m(label, sub=""):
    return {"kind": "module", "label": label, "module": slug(label), "sub": sub}


def _v(label, viz, sub):
    return {"kind": "viz", "label": label, "viz": viz, "sub": sub}


VIZ = [("km", "Time to event", "Kaplan-Meier curves"), ("ae", "Adverse events", "The most frequent terms"),
       ("soc", "Severity", "By body system"), ("age", "Demographics", "Age by arm"),
       ("dsp", "Disposition", "Status and reasons"), ("enr", "Enrolment", "By region and country")]


def menu() -> list[dict]:
    """The Modules menu: classes, each with its items (see the module's docstring)."""
    return [
        {"id": "demographics", "label": "Demographics", "icon": "subjects", "sub": "Who is in the study",
         "items": [_t("Demographic Table (Safety)", "DMT01", "demographic-table-safety"), _t("Patient Disposition", "DST01"),
                   _t("Enrollment by Region and Country", "ENROLLMENT01"), _t("Medical History", "MHT01")]},
        {"id": "adverse-events", "label": "Adverse Events", "icon": "ae", "sub": "Safety: what happened",
         "items": [_t("AE Summary", "AET01", "ae-summary"), _t("AE by Term", "AET02", "ae-by-term"),
                   _t("AE by Greatest Intensity", "AET03"), _t("AE Table by Grade", "AET04", "ae-table-by-grade"),
                   _t("AE Rates Adjusted for Patient-Years at Risk", "AET05", "ae-rates-adjusted-for-patient-years-at-risk"),
                   _t("Adverse Events by SMQ Table", "AET09_SMQ", "adverse-events-by-smq-table"),
                   _t("Most Common Adverse Events (≥5%)", "AET10"), _t("Death Table", "DTHT01"), _t("Listing of Adverse Events", "AEL02")]},
        {"id": "labs", "label": "Labs", "icon": "vitals", "sub": "Laboratory results",
         "items": [_t("Labs Summary", "LBT01", "labs-summary"), _t("Laboratory Abnormalities Not Present at Baseline", "LBT04"),
                   _t("Grade Laboratory Abnormality Table", "LBT07", "grade-laboratory-abnormality-table"),
                   _t("Laboratory test results with highest grade post-baseline", "LBT14", "laboratory-test-results-with-highest-grade-post-baseline"),
                   _t("Line Plot", "MNG01", "line-plot")]},
        {"id": "vital-signs", "label": "Vital Signs & ECG", "icon": "vitals", "sub": "Vital signs, ECG",
         "items": [_t("Vital Signs by Visit", "VST01"), _t("Vital Signs Abnormality", "VST02", "vital-signs-abnormality"),
                   _t("ECG by Visit", "EGT01"), _t("ECG Shift Table by Arm", "EGT02", "ecg-shift-table-by-arm")]},
        {"id": "exposure", "label": "Exposure & Medications", "icon": "treatment", "sub": "Study drug, concomitant medications",
         "items": [_t("Exposure Summary", "EXT01", "exposure-summary"), _t("Duration of Exposure Table", "RMPT01", "duration-of-exposure-table"),
                   _t("Concomitant Medication", "CMT01A", "concomitant-medication"), _t("Medications by Preferred Name", "CMT02_PT")]},
        {"id": "efficacy", "label": "Efficacy", "icon": "analyze", "sub": "Time to event, response, models",
         "items": [_t("Kaplan Meier Plot", "KMG01", "kaplan-meier-plot"), _t("Time To Event Table", "TTET01", "time-to-event-table"),
                   _t("Cox Reg", "COXT01", "cox-reg"), _t("Survival Forest Plot", "FSTG02", "survival-forest-plot"),
                   _t("Response Forest Plot", "FSTG01", "response-forest-plot"), _t("Response Table", "RSPT01", "response-table"),
                   _t("Logistic Regression", "LGRT02", "logistic-regression"), _t("ANCOVA Table", "AOVT01", "ancova-table"),
                   _t("MMRM", "MMRMT01", "mmrm")]},
        {"id": "ard", "label": "ARD · cards + gtsummary", "icon": "table", "sub": "Tables written as Analysis Results Datasets",
         "items": [_t("Demographics (ARD)", "DMT01_ARD"), _t("Safety Summary (ARD)", "AET01_ARD"),
                   _t("AEs by Body System and Term (ARD)", "AET02_ARD"), _t("Patient Disposition (ARD)", "DST01_ARD")]},
        {"id": "pipelines", "label": "ADaM Pipelines", "icon": "board", "sub": "Datasets from SDTM, in lanes",
         "items": [{"kind": "pipeline", "label": "Safety study: ADSL and ADAE", "id": "ZEAL_STUDY"},
                   {"kind": "pipeline", "label": "ADSL: subject level", "id": "ZEAL_ADSL"},
                   {"kind": "pipeline", "label": "ADSL: older population", "id": "ZEAL_ADSL_65"},
                   {"kind": "pipeline", "label": "ADSL: every screened subject", "id": "ZEAL_ADSL_SCREENED"},
                   {"kind": "pipeline", "label": "ADAE: adverse events", "id": "ZEAL_ADAE"},
                   {"kind": "pipeline", "label": "ADAE: treatment-emergent on treatment only", "id": "ZEAL_ADAE_ONTRT"},
                   {"kind": "pipeline", "label": "Laboratory data: ADSL and ADLB", "id": "ZEAL_ADLB"}]},
        {"id": "flows", "label": "From SDTM to Outputs", "icon": "arrow", "sub": "A pipeline, then a table: the whole flow",
         "items": [{"kind": "pipeline", "label": label, "id": tid} for tid, label in (
             ("ZEAL_SDTM_DMT01", "Demographics (DMT01) from SDTM"), ("ZEAL_SDTM_DST01", "Disposition (DST01) from SDTM"),
             ("ZEAL_SDTM_AET01", "Safety summary (AET01) from SDTM"), ("ZEAL_SDTM_AET02", "AEs by SOC and term (AET02) from SDTM"),
             ("ZEAL_SDTM_AET02_ARD", "AET02 as an ARD (cards) from SDTM"), ("ZEAL_SDTM_AEL02", "Listing of AEs (AEL02) from SDTM"),
             ("ZEAL_SDTM_LBT01", "Lab values by visit (LBT01) from SDTM"))]},
        {"id": "exploratory", "label": "Exploratory", "icon": "search", "sub": "Any variable, any dataset",
         "items": [_m("Data Table", "Every dataset, row by row"), _m("Variable Browser", "Each variable: its distribution"),
                   _m("File viewer", "The datasets as files"), _m("Missing Data", "The share of missing values"),
                   _m("Distribution", "Histogram and statistics"), _m("Outliers", "Lab values far from the rest"),
                   _m("Association", "Two variables of ADSL"), _m("Bivariate Plots", "A lab value against ADSL"),
                   _m("Regression", "A linear model"), _m("Response Plot", "Responses by group"),
                   _m("Scatterplot Matrix", "Pairs of variables"), _m("Scatterplot", "y against x"),
                   _m("Table Choices", "A cross table"), _m("Principal Component Analysis", "Lab values")]},
        {"id": "visualizations", "label": "Visualizations", "icon": "plot", "sub": "Graphs drawn in the browser",
         "items": [_v(label, vid, sub) for vid, label, sub in VIZ]},
    ]


def module_pages() -> list[dict]:
    """The pages of the app's modules (drawn in the browser: www/zeal_app.js): the exploratory modules and the
    classic views of the TLG modules, each with its path (class / label) and its template."""
    out = []
    for c in menu():
        for it in c["items"]:
            if it.get("module"):
                out.append({"slug": it["module"], "label": it["label"], "class": c["label"], "id": it.get("id"),
                            "population": "safety" if c["id"] in ("demographics", "adverse-events", "labs", "vital-signs", "exposure")
                            else "efficacy" if c["id"] == "efficacy" else None})
    return out


# ---- links: the host's pages, or the offline page's views -----------------------------------------

def link(route: str, mode: str = "host", key: str | None = None) -> str:
    """The address of a view. Routes: board, canvas, catalog, canvas?template=ID, learn-ard, why-ard,
    visualizations[/viz], tutorial, report, m/<module>. Host: its pages (/, /canvas, /catalog, /app#/...);
    offline: the page's own views (#/...)."""
    from urllib.parse import urlencode
    if mode == "offline":
        return "#/" + route
    q = {"data": key} if key else {}
    base, _, rest = route.partition("?")
    if rest:
        q.update(dict(x.split("=", 1) for x in rest.split("&") if "=" in x))
    qs = ("?" + urlencode(q)) if q else ""
    if base == "board":
        return "/" + qs
    if base in ("canvas", "catalog"):
        return f"/{base}{qs}"
    if base == "tutorial":
        return "/canvas" + qs + "#tutorial"
    if base in ("tracker", "dashboard", "admin", "account", "login", "logout", "sdtm", "diff", "protocols"):
        return "/" + base + qs
    return "/app" + qs + "#/" + route


def item_link(it: dict, mode="host", key=None) -> str:
    if it["kind"] in ("tlg", "pipeline"):
        return link("canvas?template=" + it["id"], mode, key)
    if it["kind"] == "viz":
        return link("visualizations/" + it["viz"], mode, key)
    return link("m/" + it["module"], mode, key)


# ---- the header -------------------------------------------------------------------------------------

ICON_SVG = ('<svg class="zl-i" viewBox="0 0 16 16" width="{s}" height="{s}" fill="none" stroke="currentColor" stroke-width="1.6" '
            'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">{d}</svg>')


def _icons() -> dict:
    return json.loads((WWW / "zeal_icons.json").read_text(encoding="utf-8"))["icons"]


def icon(name: str, size: int = 16) -> str:
    return ICON_SVG.format(s=size, d=_icons().get(name, ""))


def logo() -> str:
    return (WWW / "zeal_logo.svg").read_text(encoding="utf-8").replace("<svg ", '<svg class="zl-logo" ', 1)


def modules_menu(mode="host", key=None, titles: dict | None = None) -> str:
    """The Modules menu's markup: the classes on the left, each one's items in a panel beside it."""
    titles = titles or {}
    cls, panels = [], []
    for k, c in enumerate(menu()):
        cid = "zl-mm-" + c["id"]
        cls.append(f'<button type="button" class="zl-mm-class" role="tab" data-mm="{c["id"]}" aria-controls="{cid}" aria-selected="{"true" if k == 0 else "false"}">'
                   f'<span class="zl-mm-ico">{icon(c["icon"], 15)}</span><span class="zl-mm-text"><b>{esc(c["label"])}</b><small>{esc(c["sub"])}</small></span>'
                   f'<span class="zl-mm-n">{len(c["items"])}</span></button>')
        rows = []
        for it in c["items"]:
            href = item_link(it, mode, key)
            tid = it.get("id")
            sub = titles.get(tid, "") if tid else it.get("sub", "")
            chip = f'<span class="zl-tid">{esc(tid)}</span>' if tid else ""
            classic = ""
            if it["kind"] == "tlg" and it.get("module"):
                classic = (f'<a class="zl-mm-alt" href="{esc(link("m/" + it["module"], mode, key))}" title="Its module page: computed here, with the filters of the sidebar">'
                           f'{icon("table", 14)}<span class="zl-sr">module page</span></a>')
            what = {"tlg": "Opens on the canvas as blocks", "pipeline": "Opens on the canvas, in lanes", "module": "A module page",
                    "viz": "A view of the Visualizations"}[it["kind"]]
            rows.append(f'<li class="zl-mm-item" data-kind="{it["kind"]}"><a class="zl-mm-link" href="{esc(href)}" title="{esc(what)}" '
                        f'data-route="{esc(item_link(it, "offline"))[2:]}">'
                        f'<span class="zl-mm-label">{esc(it["label"])}{chip}</span><small>{esc(sub)}</small></a>{classic}</li>')
        panels.append(f'<div class="zl-mm-panel" id="{cid}" role="tabpanel" data-mm="{c["id"]}"{"" if k == 0 else " hidden"}>'
                      f'<div class="zl-mm-head"><b>{esc(c["label"])}</b><span>{esc(c["sub"])}</span></div><ul>{"".join(rows)}</ul></div>')
    n = sum(len(c["items"]) for c in menu())
    return (f'<div class="zl-menu zl-menu-modules" data-menu="modules">'
            f'<button type="button" class="zl-nav-btn" aria-haspopup="true" aria-expanded="false" title="Every analysis, by class: each opens on the canvas with its blocks">'
            f'{icon("template", 16)}<span class="zl-nav-label">Modules</span><span class="zl-count">{n}</span>{icon("chevron", 12)}</button>'
            f'<div class="zl-mega" role="menu" aria-label="Modules" hidden><div class="zl-mm-classes" role="tablist" aria-orientation="vertical">{"".join(cls)}</div>'
            f'<div class="zl-mm-panels">{"".join(panels)}</div></div></div>')


def header(mode: str = "host", key: str | None = None, tools: str = "", titles: dict | None = None, board: bool = True,
           tracker: bool = False) -> str:
    """The header of every page (see the module's docstring). mode: host or offline."""
    L = lambda r: esc(link(r, mode, key))  # noqa: E731
    nav = [modules_menu(mode, key, titles)]
    if board:
        nav.append(f'<a href="{L("board")}" data-nav="board" title="The ADaM pipelines of the study, in lanes">{icon("board")}<span class="zl-nav-label">Pipeline board</span></a>')
    nav += [f'<a href="{L("canvas")}" data-nav="canvas" title="The canvas: any analysis, block by block">{icon("canvas")}<span class="zl-nav-label">Canvas</span></a>',
            f'<a href="{L("catalog")}" data-nav="catalog" title="Every output of the TLG Catalog">{icon("table")}<span class="zl-nav-label">TLG Catalog</span></a>',
            f'<a href="{L("visualizations")}" data-nav="visualizations" title="Kaplan-Meier curves, adverse events, demographics, disposition, enrolment">{icon("plot")}<span class="zl-nav-label">Visualizations</span></a>',
            '<div class="zl-menu" data-menu="learn"><button type="button" class="zl-nav-btn" data-nav="learn" aria-haspopup="true" aria-expanded="false" title="Learn the ARD, why it matters, and the canvas">'
            f'{icon("info")}<span class="zl-nav-label">Learn</span>{icon("chevron", 12)}</button>'
            '<div class="zl-drop" role="menu" aria-label="Learn" hidden>'
            f'<a role="menuitem" href="{L("learn-ard")}" data-nav="learn-ard"><b>Learn ARD</b><small>An ARD row by row: the inspector, lessons, the cheat sheet, the cardinal catalog</small></a>'
            f'<a role="menuitem" href="{L("why-ard")}" data-nav="why-ard"><b>Why ARD</b><small>The story: your tables are data, start keeping them (five minutes)</small></a>'
            f'<a role="menuitem" href="{L("tutorial")}" data-nav="tutorial"><b>Tutorial</b><small>Eight short lessons on a canvas of their own</small></a>'
            '</div></div>']
    if mode != "offline":
        nav.append(
            '<div class="zl-menu" data-menu="suite"><button type="button" class="zl-nav-btn" data-nav="suite" aria-haspopup="true" aria-expanded="false" title="SDTM Studio, Diff Workbench, and Protocols & QC">'
            f'{icon("grid")}<span class="zl-nav-label">Suite</span>{icon("chevron", 12)}</button>'
            '<div class="zl-drop" role="menu" aria-label="Suite" hidden>'
            f'<a role="menuitem" href="{L("sdtm")}" data-nav="sdtm"><b>SDTM Studio</b><small>Raw EDC to 19 SDTM domains, conformance rules, R/SAS codegen</small></a>'
            f'<a role="menuitem" href="{L("diff")}" data-nav="diff"><b>Diff Workbench</b><small>ADaM parity, contracts, rules, data-cut drift &amp; live QC</small></a>'
            f'<a role="menuitem" href="{L("protocols")}" data-nav="protocols"><b>Protocols &amp; QC</b><small>Clinical protocols, TLG catalog, specs &amp; deliverable sign-off</small></a>'
            '</div></div>')
    report = ('<div class="zl-menu" data-menu="report"><button type="button" class="zl-iconbtn zl-report-btn" aria-haspopup="true" aria-expanded="false" '
              f'title="The report: the cards added to it from the pages" aria-label="Report">{icon("file")}<span class="zl-report-n" hidden>0</span></button>'
              '<div class="zl-drop zl-drop-right" role="menu" aria-label="Report" hidden>'
              f'<a role="menuitem" href="{L("report")}" data-nav="report"><b>Preview</b><small>The cards added to the report</small></a>'
              '<button type="button" role="menuitem" data-report="download"><b>Download (HTML)</b><small>One file, with the code of each card</small></button>'
              '<button type="button" role="menuitem" data-report="reset"><b>Reset the report</b><small>Remove every card</small></button></div></div>')
    jump = ('<button type="button" class="zl-jump" data-act="jump" title="Jump to a module, an output or an action (Ctrl/Cmd+K)" aria-label="Jump to">'
            f'{icon("search", 15)}<span class="zl-jump-label">Jump to\u2026</span><kbd class="zl-kbd">Ctrl K</kbd></button>')
    theme = ('<button type="button" class="zl-theme" id="zl-theme" role="switch" aria-checked="false" aria-label="Dark mode" title="Light or dark (the choice is kept)">'
             f'<span class="zl-theme-track"><span class="zl-theme-knob"></span></span><span class="zl-theme-sun">{icon("sun", 13)}</span><span class="zl-theme-moon">{icon("moon", 13)}</span></button>')
    study = ('<button type="button" class="zl-study" id="zl-study" title="The study the pages run on: click to change the data"></button>'
             '<button type="button" class="zl-btn zl-data-btn" id="zl-data-btn" title="The data: a sample study, the bundled or a fresh synthetic study, your study\'s ADaM files">Data</button>')
    brand_href = esc(link("board" if board else "canvas", mode, key))
    offline_team = ('<div class="zl-menu zl-menu-team" data-menu="tracker-offline"><button type="button" class="zl-btn zl-team-btn" aria-haspopup="true" aria-expanded="false" '
                    f'title="The team\'s tracker, a copy in this page: work on it offline, sync with the host" aria-label="Tracker">{icon("grid", 15)}<span class="zl-team-label">Tracker</span></button>'
                    '<div class="zl-drop zl-drop-right" role="menu" aria-label="Tracker" hidden><div class="zl-team-who"><span><b>An offline copy</b>'
                    '<small>Of the host\'s tracker: changes stay in this browser until you sync</small></span></div>'
                    f'<a role="menuitem" href="{L("tracker")}" data-nav="tracker"><b>Tracker</b><small>Tasks, risks, QC: who does what (FL, SL)</small></a>'
                    f'<a role="menuitem" href="{L("dashboard")}" data-nav="dashboard"><b>Dashboard</b><small>Progress, status, everyone\'s load</small></a>'
                    '<button type="button" role="menuitem" data-act="tracker-sync"><b>Sync with the host\u2026</b><small>Your changes out, its newer tracker in: card by card</small></button>'
                    '</div></div>') if mode == "offline" and tracker else ""
    team = offline_team if mode == "offline" else (
        '<div class="zl-menu zl-menu-team" data-menu="team"><button type="button" class="zl-btn zl-team-btn" aria-haspopup="true" aria-expanded="false" '
        f'title="The team: the tracker, the dashboard, your account" aria-label="Team">{icon("users", 15)}<span class="zl-team-label">Team</span></button>'
        '<div class="zl-drop zl-drop-right" role="menu" aria-label="Team" hidden><div class="zl-team-who" data-team="who"></div>'
        f'<a role="menuitem" href="{L("tracker")}" data-nav="tracker"><b>Tracker</b><small>Tasks, risks, QC: who does what (FL, SL), and where it stands</small></a>'
        f'<a role="menuitem" href="{L("protocols")}" data-nav="protocols"><b>Protocols &amp; QC</b><small>Protocol specs, TLG catalog, deliverables &amp; QC sign-off</small></a>'
        f'<a role="menuitem" href="{L("dashboard")}" data-nav="dashboard"><b>Dashboard</b><small>Progress, status, everyone\'s load, QC, risks</small></a>'
        f'<a role="menuitem" href="{L("admin")}" data-team="admin" data-nav="admin"><b>Administration</b><small>Accounts and roles, access, the activity log</small></a>'
        f'<a role="menuitem" href="{L("account")}" data-team="account"><b>My account</b><small>Your password</small></a>'
        f'<a role="menuitem" href="{L("login")}" data-team="login"><b>Log in</b><small>Your account on this host</small></a>'
        f'<a role="menuitem" href="{L("logout")}" data-team="logout"><b>Log out</b><small>End this session</small></a></div></div>')
    appearance = ('<button type="button" class="zl-iconbtn" data-act="appearance" aria-haspopup="dialog" aria-expanded="false" '
                  f'title="Appearance: light or dark, text size, canvas, motion, tips" aria-label="Appearance">{icon("settings")}</button>')
    return (f'<header class="zl-header" data-mode="{mode}">'
            f'<a class="zl-brand" href="{brand_href}" aria-label="Zeal, home" title="Zeal: clinical analysis, block by block">{logo()}</a>'
            f'<nav class="zl-nav" aria-label="Views">{"".join(nav)}</nav>'
            f'<div class="zl-header-right">{jump}{tools}{study}{team}{report}{appearance}{theme}</div></header>')


# ---- the index of the Jump bar ------------------------------------------------------------------------

def index(mode="host", key=None, catalog: list | None = None) -> list[dict]:
    """Everything the Jump bar finds: the views, every item of the Modules menu, every template
    (its canvas), the actions. {label, sub, group, href, kind}."""
    out = []
    views = [("Pipeline board", "board", "The ADaM pipelines of the study, in lanes"), ("Canvas", "canvas", "Any analysis, block by block"),
             ("TLG Catalog", "catalog", "Every output"), ("Visualizations", "visualizations", "Graphs drawn in the browser"),
             ("Learn ARD", "learn-ard", "The ARD, row by row"), ("Why ARD", "why-ard", "The story"),
             ("Tutorial", "tutorial", "Eight lessons"), ("Report", "report", "The report's preview")]
    if mode != "offline":
        views += [("SDTM Studio", "sdtm", "Raw EDC to 19 SDTM domains, conformance & codegen"),
                  ("Diff Workbench", "diff", "ADaM parity, contracts, data-cut drift & live QC"),
                  ("Protocols & QC", "protocols", "Clinical protocols, TLG specs & QC sign-off"),
                  ("Tracker", "tracker", "Tasks, risks, QC: who does what"), ("Dashboard", "dashboard", "The tracker in charts"),
                  ("Administration", "admin", "Accounts, access, activity")]
    for label, r, sub in views:
        if mode == "offline" and r == "board":
            continue
        out.append({"label": label, "sub": sub, "group": "Views", "href": link(r, mode, key), "kind": "view"})
    seen = set()
    for c in menu():
        for it in c["items"]:
            out.append({"label": it["label"], "sub": (it.get("id") or it.get("sub") or ""), "group": c["label"],
                        "href": item_link(it, mode, key), "kind": it["kind"]})
            if it.get("id"):
                seen.add(it["id"])
    for t in catalog or []:
        if t["id"] in seen:
            continue
        out.append({"label": t["id"], "sub": t["title"], "group": t["topic"], "href": link("canvas?template=" + t["id"], mode, key), "kind": "tlg"})
    return out


# ---- before the page paints: the colour mode and the appearance chosen (no flash) ---------------------
HEAD_SCRIPT = """<script>
  // the theme (light, dark, or the system's) and the appearance, before the page paints (no flash)
  (function () { try {
    var d = document.documentElement, t = localStorage.getItem("zeal:theme");
    if (t === "auto") t = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    if (t === "light" || t === "dark") { d.setAttribute("data-zl-theme", t); d.setAttribute("data-bs-theme", t); }
    var a = JSON.parse(localStorage.getItem("zeal:appearance") || "{}");
    if (a.text) d.setAttribute("data-zl-text", a.text);
    if (a.font) d.setAttribute("data-zl-font", a.font);
    if (a.weights) d.setAttribute("data-zl-weights", a.weights);
    if (a.canvas) d.setAttribute("data-tn-canvas", a.canvas);
    if (a.tips) d.setAttribute("data-tn-tips", a.tips);
    if (a.motion === "off") d.classList.add("tn-still");
  } catch (e) {} })();
</script>"""
