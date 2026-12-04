# SPDX-License-Identifier: MIT
"""The app's own pages, as HTML: the same in Zeal's host (/app) and in the
offline page (python -m zeal offline). Gen 4 made them in R (its
ui_tlg_catalog(), tlg_header_ui(), ui_ard_teaching(), ui_why_ard(),
ui_visualizations(), the bridge of its safety modules, its footer); here
they are Python, and the browser side (www/zeal_pages.js, www/zeal_app.js)
draws what moves: the inspector of Learn ARD, the story's scenes, the
charts of the Visualizations.

    tlg_catalog()        the TLG Catalog: the outputs by topic, a search, the
                         output's page (header, result) on the right
    tlg_page(entry)      one output's page (the efficacy modules)
    tlg_header(entry)    an output's header: chips, title, note, actions
    tlg_output(res)      an output's result, or why it could not be made
    learn_ard()          Learn ARD: where the migration stands, the ARD
                         inspector, six lessons, a cheat sheet, the columns
                         of an ARD, the cardinal catalog
    why_ard()            Why ARD: the story, in seven chapters
    visualizations()     the Visualizations' place (drawn by zeal_pages.js)
    bridge(tlg_id)       a classic module's way to the new workflow
    footer()             credits, keys, version
"""
from __future__ import annotations

import functools

from . import __version__
from .tags import Raw, icon, join, t

CATALOG_URL = "https://insightsengineering.github.io/tlg-catalog/stable/"


# ---- the catalog ------------------------------------------------------------------------------------------


@functools.lru_cache(maxsize=1)
def entries() -> tuple:
    """The TLG Catalog's outputs in page order: by topic, then tables, listings, graphs."""
    from .tlg import library
    order = {"Table": 0, "Listing": 1, "Graph": 2}
    topics = library.topics()
    cat = library.templates()
    out = []
    for tp in topics:
        out += sorted([e for e in cat if e["topic"] == tp], key=lambda e: order.get(e["type"], 3))
    return tuple(out)


def entry(tid: str) -> dict | None:
    return next((e for e in entries() if e["id"] == tid), None)


def topic_class(topic: str) -> str:
    from .ard import topic_class as tc
    return tc(topic)


def is_ard(e: dict) -> bool:
    return list(e.get("packages") or []) == ["cards", "gtsummary"]


def count_label(es) -> str:
    parts = []
    for ty in ("Table", "Listing", "Graph"):
        n = sum(1 for e in es if e["type"] == ty)
        if n:
            parts.append(f"{n} {ty.lower()}{'s' if n > 1 else ''}")
    return " \u00b7 ".join(parts)


def catalog_url(e: dict) -> str:
    return e.get("url") or CATALOG_URL


def tlg_catalog(ns: str = "tlg") -> Raw:
    """The TLG Catalog (Gen 4: ui_tlg_catalog()): the outputs by topic on the
    left, the output chosen on the right (its header and result: filled by
    the page)."""
    from .ard import ready_badge
    es = entries()
    topics = list(dict.fromkeys(e["topic"] for e in es))
    first = es[0]["id"]
    groups = []
    for tp in topics:
        items = [e for e in es if e["topic"] == tp]
        groups.append(t.div({"class": f"tn-tlg-group {topic_class(tp)}", "data-topic": tp},
                            t.div({"class": "tn-tlg-group-label"}, t.span({"class": "tn-topic-dot"}, tp),
                                  t.span({"class": "tn-tlg-group-count"}, str(len(items)))),
                            [t.button({"type": "button", "class": "tn-tlg-item" + (" active" if e["id"] == first else ""), "role": "option",
                                       "aria-selected": "true" if e["id"] == first else "false", "data-value": e["id"],
                                       "data-type": e["type"], "title": f"{e['id']}: {e['title']}"},
                                      t.span({"class": "tn-tlg-item-icon"}, icon(e["type"])),
                                      t.span({"class": "tn-tlg-item-text"},
                                             t.span({"class": "tn-tlg-item-id"}, e["id"], Raw(ready_badge(e))),
                                             t.span({"class": "tn-tlg-item-title"}, e["title"])))
                             for e in items]))
    return t.div({"class": "tn-tlg"}, t.div({"class": "tn-tlg-window"},
        t.aside({"class": "tn-tlg-sidebar"},
                t.div({"class": "tn-tlg-sidebar-head"}, t.h2({"class": "tn-tlg-heading"}, "TLG Catalog"),
                      t.p({"class": "tn-tlg-sub"}, f"{count_label(es)} \u00b7 {len(topics)} topics")),
                t.div({"class": "tn-tlg-search-wrap"}, icon("search"),
                      t.input({"type": "search", "class": "tn-tlg-search", "placeholder": "Search by ID, title or topic",
                               "aria-label": "Search the TLG Catalog", "autocomplete": "off", "spellcheck": "false"})),
                t.div({"class": "tn-tlg-list", "role": "listbox", "aria-label": "TLG Catalog outputs", "data-input-id": f"{ns}-tlg"}, groups),
                t.div({"class": "tn-tlg-sidebar-foot"}, "From the ",
                      t.a({"href": CATALOG_URL + "tlg-index.html", "target": "_blank", "rel": "noopener"}, "TLG Catalog"),
                      "; run by Zeal in Python")),
        t.section({"class": "tn-tlg-main"},
                  t.div({"class": "tn-modbar", "data-tn-dock": "module", "role": "toolbar", "aria-label": "Report, code, snapshots and filters"}),
                  t.div({"id": f"{ns}-header", "class": "zl-out"}),
                  t.div({"class": "tn-tlg-output"}, t.div({"id": f"{ns}-output", "class": "zl-out"})))))


def tlg_page(ns: str, e: dict) -> Raw:
    """One output's page (Gen 4: ui_tlg_page()): the efficacy modules."""
    return t.div({"class": "tn-tlg tn-tlg-single", "data-tn-tlg": e["id"]}, t.div({"class": "tn-tlg-window"},
        t.section({"class": "tn-tlg-main"},
                  t.div({"class": "tn-modbar", "data-tn-dock": "module", "role": "toolbar", "aria-label": "Report, code, snapshots and filters"}),
                  t.div({"id": f"{ns}-header", "class": "zl-out"}),
                  t.div({"class": "tn-tlg-output"}, t.div({"id": f"{ns}-output", "class": "zl-out"})))))


def tlg_header(e: dict) -> Raw:
    """An output's header (Gen 4: tlg_header_ui()): its chips (ID, topic,
    type, ARD, ARD Ready), title, note and actions."""
    from .ard import chip, coverage, ready_badge
    cov = coverage(e) if e["type"] == "Table" else {"status": "none"}
    native = is_ard(e)
    return t.header({"class": "tn-tlg-toolbar"},
        t.div({"class": "tn-tlg-title-block"},
              t.div({"class": "tn-tlg-meta"},
                    t.span({"class": "tn-tlg-chip tn-tlg-chip-id"}, e["id"]),
                    t.span({"class": f"tn-tlg-chip tn-tlg-chip-topic {topic_class(e['topic'])}"}, t.span({"class": "tn-topic-dot"}, e["topic"])),
                    t.span({"class": f"tn-tlg-chip tn-tlg-chip-{e['type'].lower()}"}, icon(e["type"]), e["type"]),
                    Raw(chip(cov)), Raw(ready_badge(e, long=True))),
              t.h3({"class": "tn-tlg-title"}, e["title"]),
              t.p({"class": "tn-tlg-note"}, e["note"]) if e.get("note") else None),
        t.div({"class": "tn-tlg-actions"},
              t.button({"type": "button", "class": "btn btn-primary tn-tlg-action tn-tlg-open", "data-bk-open": e["id"],
                        "title": "Open this output on the canvas: its steps become blocks you can change"}, icon("blocks"), "Open in Canvas"),
              t.button({"type": "button", "class": "btn btn-default tn-tlg-action", "id": "tlg-show_ard",
                        "title": "This table as an Analysis Results Dataset: every statistic a row of data"}, icon("ard"), "ARD")
              if cov["status"] != "none" else None,
              t.button({"type": "button", "class": "btn btn-default tn-tlg-action", "id": "tlg-show_code", "data-tn-own": "show-code",
                        "title": "The code of this output: Python (Zeal), R and SAS"}, icon("code"), "Show code"),
              t.a({"class": "btn btn-default tn-tlg-action", "href": catalog_url(e), "target": "_blank", "rel": "noopener",
                   "title": "The {cards} documentation" if native else "Open this output in the TLG Catalog"},
                  icon("external"), "cards" if native else "Catalog")))


def tlg_output(ok: bool, body_html: str | None, error: str | None = None, kind: str = "table") -> Raw:
    """An output's result (Gen 4: tlg_output_ui()), or why it could not be made."""
    if not ok:
        return t.div({"class": "tn-tlg-message tn-tlg-message-error"},
                     t.div({"class": "tn-tlg-message-icon"}, icon("warning")),
                     t.h4(None, "This output could not be produced with the current data"),
                     t.p(None, error or "The output could not be made."),
                     t.p({"class": "tn-tlg-message-hint"}, "Use \u201cShow code\u201d to inspect the code, or open it on the canvas."))
    cls = {"table": "tn-tlg-scroll tn-tlg-rtable", "gtsummary": "tn-tlg-scroll tn-tlg-gt"}.get(kind, "tn-tlg-scroll")
    return t.div({"class": cls}, Raw(body_html or ""))


# ---- the classic modules' way to the new workflow ---------------------------------------------------------


def bridge(tlg_id: str) -> Raw:
    """A classic module's bar (Gen 4: its bridge_ui()): the same output
    on the canvas, its ARD."""
    from .ard import ard_ready_ids
    e = entry(tlg_id)
    if e is None:
        return Raw("")
    ready = {v: k for k, v in ard_ready_ids().items()}
    return t.div({"class": "tn-bridge", "role": "note"},
        t.span({"class": "tn-bridge-kicker"}, "The new way"),
        t.span({"class": "tn-bridge-text"}, "This is the classic module. The same table: ", t.b(None, e["id"]), f" \u00b7 {e['title']}"),
        t.span({"class": "tn-ard-ready", "title": f"Migrated: {ready[tlg_id]} is its version written with {{cards}} + {{gtsummary}}, tested to give the same numbers"},
               "ARD Ready") if tlg_id in ready else None,
        t.span({"class": "tn-grow"}),
        t.button({"type": "button", "class": "btn btn-default btn-sm tn-bridge-btn", "data-bk-open": e["id"],
                  "title": "Open it on the canvas: its steps become blocks you can change"}, icon("blocks"), "Open in Canvas"),
        t.button({"type": "button", "class": "btn btn-default btn-sm tn-bridge-btn", "data-tn-learn": e["id"],
                  "title": "Its Analysis Results Dataset, row by row, in Learn ARD"}, icon("ard"), "Its ARD"))


# ---- Learn ARD --------------------------------------------------------------------------------------------

LESSONS = [
    dict(n=1, title="Statistics are data", text="In an ARD every number of a table is a row of a data frame: which group, which variable and level, which statistic, its value. The table is made from it afterwards.",
         try_="Inspect AET02_ARD above: each cell of the table is one row (n, N and % are three rows).", open="AET02_ARD"),
    dict(n=2, title="One row, five questions", text="group1 / group1_level: for whom (e.g. ACTARM = Placebo). variable / variable_level: about what (AEBODSYS = Cardiac disorders). stat_name: which statistic (n, N, p, mean). stat: the number; stat_fmt: as shown.",
         try_="Click a row of the inspector: it is read back in a sentence. Then try Practice.", open=None),
    dict(n=3, title="Computing and showing are two steps", text="R v1 builds the table in one go (a tern layout, then build_table()). The ARD way computes every statistic first ({cards}, or zeal.ard in Python), then shows it ({gtsummary}): the numbers can be checked, stored and reused without the table.",
         try_="The inspector's Code tab puts tern next to {cards} and Zeal's Python; on the canvas: Code \u203a Compare.", open="AET02"),
    dict(n=4, title="One ARD for the whole table", text="Each analysis gives an ARD (ard_tabulate(), ard_summary(), ard_stack_hierarchical(), ...); ard_stack() binds them, .overall = TRUE adds the All Patients column, .total_n the column counts. The context column says which function made a row.",
         try_="Click a context chip of the inspector (hierarchical, tabulate, summary): only its rows stay.", open="DMT01_ARD"),
    dict(n=5, title="Same numbers, new code", text="A migrated template (ARD Ready) has a version written with cards + gtsummary that is tested to give exactly the numbers of the tern table: the counts exactly, the percentages and means to their rounding.",
         try_="In the TLG Catalog, the ARD Ready badge marks them: DMT01, AET01, AET02, DST01.", open="DMT01_ARD"),
    dict(n=6, title="Check, store, reuse", text="Because the ARD is data, it can be filtered, compared with another run (a QC double programming, SAS), written to a file and read back to make the table again, without recomputing anything.",
         try_="Download the inspector's ARD as CSV, or the Code pane's SAS card on the canvas.", open=None),
]

CHEATSHEET = [
    ('split_cols_by("ARM")', "by = ARM", "tbl_ard_summary(by = ARM)", "The columns: one group per arm"),
    ('add_overall_col("All Patients")', ".overall = TRUE", "add_overall()", "The All Patients column"),
    ("basic_table(show_colcounts = TRUE)", ".total_n = TRUE / ard_tabulate(N)", "(N = n) in the header", "The column counts"),
    ('analyze_vars(c("AGE", "SEX"))', "ard_summary() (numbers), ard_tabulate() (categories)", "tbl_ard_summary()", "Descriptive statistics"),
    ("summarize_num_patients()", "ard_stack_hierarchical(over_variables = TRUE)", "tbl_ard_hierarchical()", "Patients with at least one record"),
    ('split_rows_by("AEBODSYS") + count_occurrences("AEDECOD")', "ard_stack_hierarchical(variables = c(AEBODSYS, AEDECOD), id = USUBJID, denominator = adsl)",
     "tbl_ard_hierarchical()", "Patients by body system and term, each counted once"),
    ("count_patients_with_flags()", "ard_tabulate_value(value = TRUE)", "tbl_ard_summary()", "Patients with a flag (e.g. a serious event)"),
    ("count_occurrences_by_grade()", "slice_max(grade) per patient, then ard_tabulate()", "tbl_ard_summary()", "The worst grade of each patient"),
    ('count_abnormal("ANRIND")', "one row per patient, ard_tabulate_value()", "tbl_ard_summary()", "Patients with a low or high value"),
    ("sort_at_path(..., scorefun = cont_n_allcols)", 'sort_ard_hierarchical("descending")', "(sorted by the ARD)", "Most frequent first"),
    ("prune_table(has_fraction_in_any_col(0.05))", "filter_ard_hierarchical(p >= 0.05)", "(filtered by the ARD)", "Keep the frequent rows only"),
    ("build_table(lyt, adae, alt_counts_df = adsl)", "the ARD (a card object) is the result", "as_gt(), as_flex_table()", "Compute, then show"),
]

GLOSSARY = [
    ("group1, group1_level", "for whom: the column (e.g. ACTARM = B: Placebo); group2 for a second level (e.g. the body system of a term)"),
    ("variable, variable_level", "about what: the row (AGE; SEX = F; AEDECOD = Nausea)"),
    ("context", "the function that made the row: summary, tabulate, tabulate_value, hierarchical, total_n, attributes"),
    ("stat_name", "which statistic: n, N, p, mean, sd, median, p25, p75, min, max, N_obs, N_miss, ..."),
    ("stat_label", "the statistic's label in the table: n, %, Mean, SD, ..."),
    ("stat", "the number, unrounded (a list column in cards: any type)"),
    ("stat_fmt", "the number as shown, with the statistic's format (fmt_fun): 33.5 for p = 0.335"),
    ("fmt_fun, warning, error", "how to show the number; what went wrong computing it (kept, not dropped)"),
]

STATUS_LABEL = {"native": "written with cards", "ready": "ARD Ready", "full": "translates completely",
                "partial": "translates in part", "none": "no translation"}


@functools.lru_cache(maxsize=1)
def ard_status() -> tuple:
    """Where each output stands on the way to the ARD (zeal.ard.ard_status()), with its title and topic."""
    from .ard import ard_status as st
    from .tlg import library
    df = st()
    meta = {e["id"]: e for e in library.templates()}
    out = []
    for r in df.to_dict("records"):
        e = meta[r["id"]]
        status = "native" if is_ard(e) else r["status"]
        out.append(dict(r, status=status, title=e["title"], topic=e["topic"]))
    return tuple(out)


def cardinal_rows() -> list:
    from .tlg import library
    return library.cardinal()["templates"]


def learn_ard(ns: str = "learn") -> Raw:
    """Learn ARD (Gen 4: ui_ard_teaching())."""
    st = list(ard_status())
    tables = [r for r in st if r["type"] == "Table"]
    by_id = {r["id"]: r for r in st}

    def n(*s):
        return sum(1 for r in st if r["status"] in s)

    def kpi(value, label, sub, cls=""):
        return t.div({"class": f"tn-learn-kpi {cls}".strip()}, t.strong(None, str(value)), t.span(None, label), t.small(None, sub) if sub else None)

    topics = list(dict.fromkeys(r["topic"] for r in tables))
    progress = []
    for tp in topics:
        x = [r for r in tables if r["topic"] == tp]

        def seg(states, cls, what, x=x):
            k = sum(1 for r in x if r["status"] in states)
            return t.span({"class": f"tn-learn-seg {cls}", "style": f"flex-grow:{k}", "title": f"{k} {what}"}) if k else None
        progress.append(t.details({"class": f"tn-learn-topic {topic_class(tp)}"},
            t.summary(None, t.span({"class": "tn-learn-topic-name tn-topic-dot"}, tp),
                      t.span({"class": "tn-learn-bar"}, seg(("native", "ready"), "tn-learn-seg-ready", "ARD Ready or native"),
                             seg(("full",), "tn-learn-seg-full", "translate completely"),
                             seg(("partial",), "tn-learn-seg-partial", "translate in part"),
                             seg(("none",), "tn-learn-seg-none", "no translation")),
                      t.span({"class": "tn-learn-topic-n"}, str(len(x)))),
            t.div({"class": "tn-learn-topic-list"},
                  [t.button({"type": "button", "class": f"tn-learn-chip tn-learn-st-{r['status']}", "data-learn-pick": r["id"],
                             "title": f"{r['id']}: {r['title']} ({STATUS_LABEL[r['status']]}). Inspect its ARD"}, r["id"]) for r in x])))
    picker = t.select({"id": f"{ns}-tpl", "class": "form-select tn-learn-select", "aria-label": "The table to inspect"},
                      [t.optgroup({"label": tp}, [t.option({"value": r["id"], "selected": r["id"] == "AET02_ARD"}, f"{r['id']}: {r['title']}")
                                                  for r in tables if r["topic"] == tp]) for tp in topics])
    card = cardinal_rows()
    crow = []
    for c in card:
        tlg = list(c.get("tlg") or [])
        badges = []
        for x in tlg:
            s = by_id.get(x, {}).get("status")
            badges.append(t.button({"type": "button", "class": "tn-learn-tlg" + (" is-ready" if s in ("ready", "native") else ""),
                                    "data-bk-open": x, "title": f"Open {x} on the canvas"}, x,
                                   t.span({"class": "tn-ard-ready"}, "ARD Ready") if s == "ready" else None))
        crow.append(t.tr({"data-category": c["category"], "data-search": " ".join([c["id"], c["title"], c["category"], c["fn"]] + tlg).lower()},
                         t.td({"class": "tn-learn-mono"}, c["id"]),
                         t.td(None, c["title"], t.span({"class": "tn-learn-cards", "title": "cardinal has a version written with gtsummary + cards"}, "gtsummary") if c.get("cards") else None),
                         t.td(None, c["category"]),
                         t.td(None, badges or t.span({"class": "tn-learn-none"}, "\u2014"))))
    cats = list(dict.fromkeys(c["category"] for c in card))
    lessons = []
    for l in LESSONS:
        o = l["open"]
        link = None
        if o:
            native = o.endswith("_ARD")
            link = t.button({"type": "button", "class": "tn-learn-link", "data-learn-pick": o if native else None,
                             "data-bk-open": None if native else o}, f"{'Inspect' if native else 'Open'} {o} \u203a")
        lessons.append(t.div({"class": "tn-learn-lesson"}, t.span({"class": "tn-learn-n"}, str(l["n"])),
                             t.div(None, t.strong(None, l["title"]), t.p(None, l["text"]), t.p({"class": "tn-learn-try"}, l["try_"], link))))
    return t.div({"class": "tn-learn", "id": f"{ns}-learn", "data-ns": f"{ns}-"},
        t.header({"class": "tn-learn-hero"},
                 t.div(None, t.p({"class": "tn-learn-kicker"}, "Learn the ARD"),
                       t.h2({"class": "tn-learn-title"}, "From rtables layouts to an Analysis Results Dataset"),
                       t.p({"class": "tn-learn-lead"},
                           "Zeal moves its tables to the ARD workflow: every statistic is computed as a row of data ({cards}, "
                           "run by Zeal in Python: zeal.ard), the table is made from it afterwards. Here: where the migration "
                           "stands, an inspector to read any table's ARD on the study's data (and to practise), six short "
                           "lessons, a cheat sheet from tern to cards, and the cardinal catalog of the FDA's standard safety tables.")),
                 t.div({"class": "tn-learn-kpis"},
                       kpi(n("ready"), "ARD Ready", "migrated: a cards + gtsummary version", "tn-learn-kpi-ready"),
                       kpi(n("native"), "Written with cards", "DMT01_ARD, AET01_ARD, ..."),
                       kpi(n("full"), "Translate completely", "the canvas's ARD code has every statistic"),
                       kpi(n("partial"), "Translate in part", "models and tests: TODO"),
                       kpi(len(card), "cardinal templates", "FDA safety tables and figures"))),
        t.section({"class": "tn-learn-box"},
                  t.h3({"class": "tn-learn-h"}, "Where the migration stands", t.span(None, "tables of the TLG Catalog, by topic: open a topic to see its templates")),
                  t.div({"class": "tn-learn-legend"}, t.span({"class": "tn-learn-seg-ready"}, "ARD Ready or written with cards"),
                        t.span({"class": "tn-learn-seg-full"}, "translate completely"), t.span({"class": "tn-learn-seg-partial"}, "translate in part"),
                        t.span({"class": "tn-learn-seg-none"}, "no translation")),
                  t.div({"class": "tn-learn-progress"}, progress)),
        t.div({"class": "tn-learn-grid"},
              t.section({"class": "tn-learn-box tn-learn-inspector"},
                        t.h3({"class": "tn-learn-h"}, "ARD inspector", t.span(None, "any table, on the study's filtered data")),
                        t.div({"class": "tn-learn-pick"}, picker,
                              t.button({"type": "button", "class": "btn btn-default tn-learn-open", "data-bk-open": "AET02_ARD",
                                        "title": "Open this template on the canvas"}, icon("blocks"), "Open in Canvas")),
                        t.nav({"class": "tn-learn-tabs", "role": "tablist", "aria-label": "The inspector"},
                              t.button({"type": "button", "role": "tab", "class": "tn-learn-tab active", "data-learn-tab": "rows", "aria-selected": "true"}, "Rows"),
                              t.button({"type": "button", "role": "tab", "class": "tn-learn-tab", "data-learn-tab": "code", "aria-selected": "false"}, "Code: tern \u2192 cards \u2192 Python"),
                              t.button({"type": "button", "role": "tab", "class": "tn-learn-tab", "data-learn-tab": "practice", "aria-selected": "false"}, "Practice")),
                        t.div({"class": "tn-learn-body", "aria-live": "polite"}, t.p({"class": "tn-learn-hint"}, "Loading the ARD\u2026"))),
              t.aside({"class": "tn-learn-side"},
                      t.section({"class": "tn-learn-box tn-learn-anatomy"}, t.h3({"class": "tn-learn-h"}, "Reading a row"),
                                t.div({"class": "tn-learn-fields"},
                                      t.span({"class": "tn-learn-f tn-learn-f-group"}, t.b(None, "group"), "for whom"),
                                      t.span({"class": "tn-learn-f tn-learn-f-var"}, t.b(None, "variable"), "about what"),
                                      t.span({"class": "tn-learn-f tn-learn-f-stat"}, t.b(None, "stat_name"), "which statistic"),
                                      t.span({"class": "tn-learn-f tn-learn-f-value"}, t.b(None, "stat"), "the number")),
                                t.div({"class": "tn-learn-anatomy-out"}, t.p({"class": "tn-learn-hint"}, "Click a row of the inspector: it is read back here, field by field."))),
                      t.section({"class": "tn-learn-box"}, t.h3({"class": "tn-learn-h"}, "Lessons"), lessons))),
        t.div({"class": "tn-learn-grid tn-learn-grid-even"},
              t.section({"class": "tn-learn-box"},
                        t.h3({"class": "tn-learn-h"}, "Cheat sheet", t.span(None, "tern, its cards counterpart and gtsummary's, as the canvas translates them")),
                        t.div({"class": "tn-learn-scroll"},
                              t.table({"class": "tn-learn-table tn-zebra tn-learn-cheat"},
                                      t.thead(None, t.tr(None, t.th(None, "tern / rtables"), t.th(None, "cards"), t.th(None, "gtsummary"), t.th(None, "What"))),
                                      t.tbody(None, [t.tr(None, t.td(None, t.code({"class": "tn-hl-tern"}, a)), t.td(None, t.code({"class": "tn-hl-cards"}, b)),
                                                          t.td(None, t.code({"class": "tn-hl-cards"}, c)), t.td(None, d)) for a, b, c, d in CHEATSHEET])))),
              t.section({"class": "tn-learn-box"}, t.h3({"class": "tn-learn-h"}, "The columns of an ARD"),
                        t.dl({"class": "tn-learn-glossary"}, [join(t.dt(None, t.code(None, a)), t.dd(None, b)) for a, b in GLOSSARY]))),
        t.section({"class": "tn-learn-box tn-learn-cardinal"},
                  t.h3({"class": "tn-learn-h"}, "The cardinal catalog",
                       t.span(None, "the FDA's Standard Safety Tables and Figures, as in ",
                              t.a({"href": "https://pharmaverse.github.io/cardinal/quarto/index-catalog.html", "target": "_blank", "rel": "noopener"}, "pharmaverse/cardinal"))),
                  t.p({"class": "tn-learn-note"}, "The list shipped with Zeal (zeal/library/cardinal.json); every template runs on the canvas. "
                      "Next to each: the TLG Catalog templates that show the same table (click one to open it on the canvas)."),
                  t.div({"class": "tn-learn-filter"},
                        t.input({"type": "search", "class": "form-control tn-learn-search", "placeholder": "Search: adverse, disposition, Table 9, make_table_02 ...",
                                 "aria-label": "Search the cardinal catalog"}),
                        t.div({"class": "tn-learn-cats", "role": "group", "aria-label": "Categories"},
                              t.button({"type": "button", "class": "tn-learn-chip active", "data-learn-cat": ""}, "All"),
                              [t.button({"type": "button", "class": "tn-learn-chip", "data-learn-cat": c}, c) for c in cats])),
                  t.div({"class": "tn-learn-scroll"},
                        t.table({"class": "tn-learn-table tn-zebra"},
                                t.thead(None, t.tr(None, t.th(None, "FDA template"), t.th(None, "Title"), t.th(None, "Category"), t.th(None, "In the TLG Catalog"))),
                                t.tbody(None, crow)))))


# ---- Why ARD: the story -----------------------------------------------------------------------------------


def why_ard(ns: str = "why") -> Raw:
    """Why ARD (Gen 4: ui_why_ard()): the story, for the programmer who has
    made tables for twenty years and sees no reason to stop."""
    st = list(ard_status())
    tables = [r for r in st if r["type"] == "Table"]
    n_ready = sum(1 for r in tables if r["status"] in ("ready", "native"))
    n_full = sum(1 for r in tables if r["status"] == "full")
    card = cardinal_rows()
    cats: dict = {}
    for c in card:
        cats[c["category"]] = cats.get(c["category"], 0) + 1
    cats = dict(sorted(cats.items(), key=lambda kv: -kv[1]))

    def stat(value, label):
        return t.div({"class": "tn-story-stat", "data-tn-count": str(value)}, t.strong(None, str(value)), t.span(None, label))

    def chapter(n, kicker, title, *body):
        return t.section({"class": "tn-story-chapter", "data-tn-reveal": True},
                         t.div({"class": "tn-story-kicker"}, t.span({"class": "tn-story-n"}, n), kicker),
                         t.h3({"class": "tn-story-h"}, Raw(title)), *body)

    def step(i, title, text):
        return t.div({"class": "tn-story-step", "data-tn-step": str(i)}, t.span({"class": "tn-story-step-n"}, f"Step {i + 1}"),
                     t.h4(None, title), t.p(None, Raw(text)))

    def row3(label, a, b, c, cls=None):
        return t.tr({"class": cls}, t.td(None, label), t.td({"class": "tn-sc-a"}, a), t.td(None, b), t.td(None, c))

    def ard_row(stat_name, v, fmt, cls):
        return t.div({"class": f"tn-story-ardrow {cls}"}, t.span({"class": "tn-sf tn-sf-group"}, "ACTARM = A: Drug X"),
                     t.span({"class": "tn-sf tn-sf-var"}, "any adverse event"), t.span({"class": "tn-sf tn-sf-stat"}, stat_name),
                     t.span({"class": "tn-sf tn-sf-value"}, v), t.span({"class": "tn-sf-fmt"}, fmt))

    def vs(topic, old, new):
        return t.tr(None, t.th(None, topic), t.td({"class": "tn-story-old"}, t.span({"class": "tn-story-x"}, "\u2715"), old),
                    t.td({"class": "tn-story-new"}, t.span({"class": "tn-story-v"}, "\u2713"), new))

    def objection(q, a, proof=None):
        return t.details({"class": "tn-story-obj", "data-tn-reveal": True},
                         t.summary(None, t.span({"class": "tn-story-quote"}, "\u201c"), q),
                         t.div({"class": "tn-story-obj-a"}, t.p(None, Raw(a)), t.p({"class": "tn-story-proof"}, Raw(proof)) if proof else None))

    def code(lang, title, text):
        return t.div({"class": f"tn-story-code tn-story-code-{lang}"}, t.div({"class": "tn-story-code-head"}, title),
                     t.pre(None, t.code({"class": "tn-hl", "data-tn-hl": lang}, text)))

    layout = ('lyt <- basic_table() %>%\n  split_cols_by("ACTARM") %>%\n  summarize_num_patients("USUBJID") %>%\n'
              '  split_rows_by("AEBODSYS") %>%\n  count_occurrences("AEDECOD")\nbuild_table(lyt, adae, adsl)')
    return t.div({"class": "tn-story", "id": f"{ns}-story", "data-ns": f"{ns}-"},
        t.header({"class": "tn-story-hero"},
                 t.p({"class": "tn-story-eyebrow"}, "Why ARD \u00b7 a five-minute read"),
                 t.h2({"class": "tn-story-title"}, "Your tables are data.", t.br(), "Start keeping them."),
                 t.p({"class": "tn-story-lead"}, "For twenty years we have programmed tables as pictures of numbers. ",
                     t.span({"class": "tn-story-dim"}, "The Analysis Results Dataset computes the numbers first, as data, and draws the table afterwards. "
                            "Same numbers. A better way to make them, check them and use them again.")),
                 t.div({"class": "tn-story-stats"},
                       stat(1, "row of data for every number of a table"),
                       stat(0, "differences with tern on the migrated tables: tested"),
                       stat(n_full + n_ready, f"of the {len(tables)} TLG Catalog tables translate completely"),
                       stat(len(card), "standard tables and figures in cardinal")),
                 t.button({"type": "button", "class": "tn-story-begin", "data-tn-scroll": "next"}, "Begin", t.span({"class": "tn-story-mouse", "aria-hidden": "true"}))),
        chapter("1", "One number, two lives", "Follow one number<br>from the data to the table.",
                t.div({"class": "tn-story-scroller"},
                      t.div({"class": "tn-story-steps"},
                            step(0, "Today: a layout draws the table", "You describe the table: columns by arm, rows by body system, counts under each. <code>build_table()</code> computes and draws in one go."),
                            step(1, "The number is locked in", "<b>122 (91.0%)</b> exists only as text in a cell. To check it, a second programmer computes it again, in SAS, and someone compares two listings by eye."),
                            step(2, "The ARD: compute first", "The same number, as data: <b>three rows</b>, one per statistic. Each row says for whom, about what, which statistic, and the value: n = 122, N = 134, p = 0.910."),
                            step(3, "Then show it, anywhere", "The table is drawn from the rows. So is a figure, a sentence of the report, an app. <b>One ARD, many outputs</b>: they cannot disagree."),
                            step(4, "Check by joining", "The second programmer's ARD (Python, R, or SAS ODS OUTPUT) meets yours row by row. <b>A join, not a squint</b>: 0 differences, or the exact rows that differ.")),
                      t.div({"class": "tn-story-stage", "data-tn-state": "0", "aria-hidden": "true"},
                            t.div({"class": "tn-story-layer tn-sl-code"}, t.pre(None, layout)),
                            t.div({"class": "tn-story-layer tn-sl-table"},
                                  t.table(None, t.thead(None, t.tr(None, t.th(None, ""), t.th(None, "A: Drug X", t.small(None, "N = 134")),
                                                                   t.th(None, "B: Placebo", t.small(None, "N = 134")), t.th(None, "C: Combination", t.small(None, "N = 132")))),
                                          t.tbody(None, row3("Patients with at least one adverse event", "122 (91.0%)", "123 (91.8%)", "120 (90.9%)", "tn-sc-row"),
                                                  row3("Total number of events", "609", "622", "703"),
                                                  row3("Gastrointestinal disorders", "78 (58.2%)", "75 (56.0%)", "89 (67.4%)"))),
                                  t.span({"class": "tn-story-lock"}, "inside a picture of a table")),
                            t.div({"class": "tn-story-layer tn-sl-ard"},
                                  t.div({"class": "tn-story-ardhead"}, t.span(None, "group1 / level"), t.span(None, "variable"), t.span(None, "stat_name"),
                                        t.span(None, "stat"), t.span(None, "stat_fmt")),
                                  ard_row("n", "122", "122", "tn-r1"), ard_row("N", "134", "134", "tn-r2"), ard_row("p", "0.910", "91.0", "tn-r3")),
                            t.div({"class": "tn-story-layer tn-sl-out"},
                                  t.div({"class": "tn-story-out tn-so-table"}, t.span({"class": "tn-so-label"}, "table"), t.b(None, "122 (91.0%)")),
                                  t.div({"class": "tn-story-out tn-so-bar"}, t.span({"class": "tn-so-label"}, "figure"),
                                        t.span({"class": "tn-so-bars"}, t.span({"style": "--w:91%"}), t.span({"style": "--w:91.8%"}), t.span({"style": "--w:90.9%"}))),
                                  t.div({"class": "tn-story-out tn-so-text"}, t.span({"class": "tn-so-label"}, "report"), "91% of patients on Drug X had at least one adverse event."),
                                  t.div({"class": "tn-story-out tn-so-app"}, t.span({"class": "tn-so-label"}, "app / ARS"), t.code(None, '{"stat_name": "p", "stat": 0.910}'))),
                            t.div({"class": "tn-story-layer tn-sl-qc"},
                                  t.div({"class": "tn-story-qc-col"}, t.span({"class": "tn-so-label"}, "your ARD (Zeal)"), t.span(None, "n 122"), t.span(None, "N 134"), t.span(None, "p 0.910")),
                                  t.div({"class": "tn-story-qc-join"}, t.span(None, "\u27f7"), t.code(None, "anti_join()")),
                                  t.div({"class": "tn-story-qc-col"}, t.span({"class": "tn-so-label"}, "QC ARD (SAS ODS)"), t.span(None, "n 122"), t.span(None, "N 134"), t.span(None, "p 0.910")),
                                  t.div({"class": "tn-story-qc-result"}, t.strong(None, "0"), t.span(None, "differences")))))),
        chapter("2", "Side by side", 'Same table. <span class="tn-story-grad">Different contract.</span>',
                t.div({"class": "tn-story-vs-wrap"},
                      t.table({"class": "tn-story-vs"},
                              t.thead(None, t.tr(None, t.th(None, ""), t.th({"class": "tn-story-old"}, "rtables layout (R v1)"),
                                                 t.th({"class": "tn-story-new"}, "ARD: cards + gtsummary, or zeal.ard"))),
                              t.tbody(None,
                                      vs("What you write", "A layout: the shape of the table, statistics tucked inside it", "Analyses: which statistics, by which groups. The shape comes later"),
                                      vs("What you get", "A rendered table", "A data frame of every number, and the table made from it"),
                                      vs("How you QC", "Re-derive, print, compare listings by eye", "Join two ARDs: the rows that differ, or none"),
                                      vs("Change decimals", "Edit the layout, run it all again", "Change the format: nothing is recomputed"),
                                      vs("Reuse a number", "Copy it by hand into a figure or the report", "Read it from the same ARD: one source of truth"),
                                      vs("Traceability", "A cell's provenance lives in the code", "Every row names its group, variable and statistic"),
                                      vs("Standards", "House style, study by study", "The same columns everywhere; CDISC ARS, FDA standard tables (cardinal)"))))),
        chapter("3", "For SAS programmers", 'You already work this way.<br><span class="tn-story-dim">You just call it ODS OUTPUT.</span>',
                t.p({"class": "tn-story-p"}, "In SAS you rarely print PROC FREQ's output: you catch it in a dataset with ODS OUTPUT, then PROC REPORT draws the table. "
                    "That dataset is an ARD, in a shape that changes with every procedure. The ARD gives it one shape, for every analysis, in every study: "
                    "in R ({cards}) and in Python (Zeal)."),
                t.div({"class": "tn-story-codes"},
                      code("sas", "SAS: ODS OUTPUT, then REPORT", "ods output OneWayFreqs = freq;\nproc freq data = adsl;\n  tables sex;\n  by trt01a;\nrun;\n\n/* freq: one row per level */\nproc report data = freq; ... run;"),
                      code("r", "R: cards, then gtsummary", "ard <- cards::ard_tabulate(\n  adsl, by = TRT01A, variables = SEX\n)\n\n# ard: one row per level and statistic\ngtsummary::tbl_ard_summary(ard, by = TRT01A)"),
                      code("python", "Python: Zeal", "from zeal.tlg import api as z\n\nard = z.ard_tabulate(ADSL, by=\"TRT01A\",\n                     variables=\"SEX\")\n\n# ard: one row per level and statistic\nprint(z.text(z.tbl_ard_summary(ard, by=\"TRT01A\")))"))),
        chapter("4", "What stays, what changes", "Less changes than you fear.",
                t.div({"class": "tn-story-two"},
                      t.div({"class": "tn-story-panel tn-story-stays"}, t.h4(None, "Stays"),
                            t.ul(None, t.li(None, "Your ADaM data, and the steps that prepare them"),
                                 t.li(None, "Your numbers: the migrated tables are tested cell by cell against tern"),
                                 t.li(None, "Your tern code: it still runs (the canvas keeps it as R v1, Zeal runs it in Python)"),
                                 t.li(None, "Double programming, in Python, R or SAS: it gets easier"),
                                 t.li(None, "The shells: the tables draw what the FDA guide asks for"))),
                      t.div({"class": "tn-story-panel tn-story-changes"}, t.h4(None, "Changes"),
                            t.ul(None, t.li(None, t.code(None, "split_cols_by()"), " \u2192 ", t.code(None, "by =")),
                                 t.li(None, t.code(None, "analyze_vars()"), " \u2192 ", t.code(None, "ard_summary()"), " + ", t.code(None, "ard_tabulate()")),
                                 t.li(None, t.code(None, "count_occurrences()"), " \u2192 ", t.code(None, "ard_stack_hierarchical()")),
                                 t.li(None, t.code(None, "build_table()"), " \u2192 ", t.code(None, "tbl_ard_summary()"), " / ", t.code(None, "tbl_ard_hierarchical()")),
                                 t.li(None, "QC: a comparison of datasets, not of documents"))))),
        chapter("5", "Objections, answered", "\u201cBut\u2026\u201d",
                t.div({"class": "tn-story-objs"},
                      objection("My tern code works. Why touch it?", "It keeps working: nothing here deletes it. The question is what you do with its numbers afterwards: check them, reuse them, submit them. An ARD makes each of those a line of code instead of a task.",
                                "On the canvas, <b>Code \u203a Compare</b> puts your tern code (R v1) next to its ARD version (R v2.0) and Zeal's Python."),
                      objection("Validation will take forever.", "The ARD makes validation shorter: two ARDs are compared with a join, statistic by statistic. The four migrated templates are tested against tern on every cell: counts exactly, percentages and means to their rounding.",
                                "The <b>ARD Ready</b> badge in the TLG Catalog marks them."),
                      objection("Our shells are specific. gtsummary cannot draw them.", "The ARD does not draw: it computes. Draw with gtsummary, gt, flextable, rtables even, or your own code. cardinal ships the FDA's standard safety tables already built this way."),
                      objection("I have no time to learn a new package.", "The translator writes the first draft for you: <code>zeal.ard.ard_code()</code> turns rtables code into cards code, and marks what it cannot translate yet as TODO. The cheat sheet in Learn ARD maps each tern function."),
                      objection("SAS is our language of record.", "Then keep it. An ARD is ODS OUTPUT with a standard shape: compare Zeal's ARD with SAS's, row by row. The canvas writes each template in SAS too."),
                      objection("Is it not slower?", "Computing is the same work; drawing is separate, so you recompute less: change a format, a label or an order without running the analysis again."))),
        chapter("6", "The standard shelf", "The FDA's standard safety tables,<br>already written this way.",
                t.p({"class": "tn-story-p"}, f"cardinal (pharmaverse) implements the FDA's Standard Safety Tables and Figures. {len(card)} templates, matched here with the TLG Catalog's outputs of the same analyses; Zeal runs every one."),
                t.div({"class": "tn-story-shelf"}, [t.div({"class": "tn-story-shelf-item", "data-tn-reveal": True}, t.strong(None, str(v)), t.span(None, k)) for k, v in cats.items()])),
        chapter("7", "Start on Monday", 'Three steps. <span class="tn-story-grad">One afternoon.</span>',
                t.div({"class": "tn-story-start"},
                      t.div({"class": "tn-story-startcard", "data-tn-reveal": True}, t.span({"class": "tn-story-start-n"}, "1"),
                            t.h4(None, "Look at one table both ways"),
                            t.p(None, "Open AET02 on the canvas, then Code \u203a Compare: the tern code next to its ARD version."),
                            t.button({"type": "button", "class": "tn-story-cta", "data-bk-open": "AET02"}, "Open AET02 in Canvas")),
                      t.div({"class": "tn-story-startcard", "data-tn-reveal": True}, t.span({"class": "tn-story-start-n"}, "2"),
                            t.h4(None, "Read its ARD"), t.p(None, "Every number of the table as a row; read one back in a sentence; practise."),
                            t.button({"type": "button", "class": "tn-story-cta", "data-tn-learn": "AET02"}, "Inspect AET02 in Learn ARD")),
                      t.div({"class": "tn-story-startcard", "data-tn-reveal": True}, t.span({"class": "tn-story-start-n"}, "3"),
                            t.h4(None, "Translate one of yours"), t.p(None, "Give it your rtables program; keep what it writes, finish the TODOs."),
                            t.pre({"class": "tn-story-snippet"}, t.code(None, 'python3 -c "import zeal.ard as a; print(a.ard_code(\'my_table.R\'))"'))))),
        t.footer({"class": "tn-story-end"}, t.p({"class": "tn-story-title tn-story-title-s"}, "Same numbers.", t.br(), "Better workflow.")))


# ---- Visualizations, the footer ------------------------------------------------------------------------------


def visualizations(ns: str = "viz") -> Raw:
    """The Visualizations (Gen 4: ui_visualizations()): drawn by zeal_pages.js."""
    return t.div({"class": "tn-viz", "id": f"{ns}-viz", "data-ns": f"{ns}-"}, t.div({"class": "tn-viz-boot"}, "Drawing the graphs\u2026"))


def footer() -> Raw:
    link = lambda href, text: t.a({"href": href, "target": "_blank", "rel": "noopener"}, text)  # noqa: E731
    sep = t.span({"class": "tn-sep", "aria-hidden": "true"}, "\u00b7")
    return t.div({"class": "tn-footer"},
                 t.span(None, "Zeal: ADaM, TLGs and the block canvas in Python and JavaScript. Templates from the ",
                        link(CATALOG_URL, "TLG Catalog"), sep, link("https://pharmaverse.github.io/cardinal/", "cardinal"), sep,
                        "the classic modules after ", link("https://insightsengineering.github.io/teal/", "teal"), "."),
                 t.span({"class": "tn-footer-keys"}, t.span(None, t.kbd(None, "Ctrl K"), " jump"), t.span(None, t.kbd(None, "?"), " shortcuts"),
                        t.span(None, t.kbd(None, "T"), " light / dark")),
                 t.span({"class": "tn-version"}, f"Zeal {__version__}"))
