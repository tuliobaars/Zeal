# SPDX-License-Identifier: MIT
"""The app's pages that are drawn in the browser (www/zeal_app.js and
www/zeal_pages.js), the same on the host (/app) and in the offline page:

  Learn ARD        the ARD row by row: where the migration stands, the
                   inspector (any table's ARD on the data, each row read back,
                   the tern code next to its cards code, practice questions),
                   six lessons, a cheat sheet from tern to cards, the columns
                   of an ARD, the cardinal catalog (FDA standard safety tables)
  Why ARD          the story: one number's two lives, the two ways side by
                   side, SAS's ODS OUTPUT, what stays and what changes, the
                   objections, the standard shelf, how to start
  Visualizations   Kaplan-Meier curves, adverse events, severity, age,
                   disposition, enrolment (drawn from the data, with the
                   filters of the sidebar)
  Modules          Data Table, Variable Browser and the exploratory modules;
                   each TLG module's page (its table computed in the browser,
                   with the filters; "Open in canvas" for its blocks)
  Report           the cards added with "Add to report"

Every page has its title row (the path, Add to report, Show code, the
snapshot and filter managers) and a sidebar (the data summary and the
filters). ``panes()`` writes them; ``payload()`` the data the browser draws
them from (the data sources, column by column, and each table's ARD for Learn
ARD).

Gen 4 (R): R/teaching.R (ui_ard_teaching), R/story.R (ui_why_ard),
R/html_app.R (the frame, the payload) and its offline app script (inst/offline).
"""
from __future__ import annotations

import html
import json

from . import shell

esc = html.escape


def _attrs(a: dict) -> str:
    out = []
    for k, v in a.items():
        if v is None or v is False:
            continue
        k = k.rstrip("_").replace("_", "-")
        out.append(k if v is True else f'{k}="{esc(str(v))}"')
    return (" " + " ".join(out)) if out else ""


def tag(name: str, *children, **attrs) -> str:
    inner = "".join(c for c in children if c)
    return f"<{name}{_attrs(attrs)}>{inner}</{name}>"


def t(x) -> str:
    return esc(str(x))


# ---- Learn ARD ---------------------------------------------------------------------------------------

LESSONS = [
    (1, "Statistics are data", "In an ARD every number of a table is a row of a data frame: which group, which variable and level, which statistic, its value. The table is made from it afterwards.",
     "Inspect AET02_ARD above: each cell of the table is one row (n, N and % are three rows).", "AET02_ARD"),
    (2, "One row, five questions", "group1 / group1_level: for whom (e.g. ACTARM = Placebo). variable / variable_level: about what (AEBODSYS = Cardiac disorders). stat_name: which statistic (n, N, p, mean). stat: the number; stat_fmt: as shown.",
     "Click a row of the inspector: it is read back in a sentence. Then try Practice.", None),
    (3, "Computing and showing are two steps", "R v1 builds the table in one go (a tern layout, then build_table()). R v2.0 computes the ARD with cards, then shows it with gtsummary: the numbers can be checked, stored and reused without the table.",
     "The inspector's Code tab puts R v1 next to R v2.0; on the canvas: Code \u203a Compare.", "AET02"),
    (4, "One ARD for the whole table", "Each analysis gives an ARD (ard_tabulate(), ard_summary(), ard_stack_hierarchical(), ...); ard_stack() binds them, .overall = TRUE adds the All Patients column, .total_n the column counts. The context column says which function made a row.",
     "Click a context chip of the inspector (hierarchical, tabulate, summary): only its rows stay.", "DMT01_ARD"),
    (5, "Same numbers, new code", "A migrated template (ARD Ready) has a version written with cards + gtsummary that is tested to give exactly the numbers of the tern table: the counts exactly, the percentages and means to their rounding.",
     "In the TLG Catalog, the ARD Ready badge marks them: DMT01, AET01, AET02, DST01.", "DMT01_ARD"),
    (6, "Check, store, reuse", "Because the ARD is data, it can be filtered, compared with another run (a QC double programming, SAS), written to a file and read back to make the table again, without recomputing anything.",
     "Download the inspector's ARD as CSV, or the Code pane's SAS and Python cards on the canvas.", None),
]

CHEATSHEET = [
    ('split_cols_by("ARM")', "by = ARM", "tbl_ard_summary(by = ARM)", "The columns: one group per arm"),
    ('add_overall_col("All Patients")', ".overall = TRUE", "add_overall()", "The All Patients column"),
    ("basic_table(show_colcounts = TRUE)", ".total_n = TRUE / ard_tabulate(N)", "(N = n) in the header", "The column counts"),
    ('analyze_vars(c("AGE", "SEX"))', "ard_summary() (numbers), ard_tabulate() (categories)", "tbl_ard_summary()", "Descriptive statistics"),
    ("summarize_num_patients()", "ard_stack_hierarchical(over_variables = TRUE)", "tbl_ard_hierarchical()", "Patients with at least one record"),
    ('split_rows_by("AEBODSYS") + count_occurrences("AEDECOD")', "ard_stack_hierarchical(variables = c(AEBODSYS, AEDECOD), id = USUBJID, denominator = adsl)", "tbl_ard_hierarchical()", "Patients by body system and term, each counted once"),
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
    ("context", "the cards function that made the row: summary, tabulate, tabulate_value, hierarchical, total_n, attributes"),
    ("stat_name", "which statistic: n, N, p, mean, sd, median, p25, p75, min, max, N_obs, N_miss, ..."),
    ("stat_label", "the statistic's label in the table: n, %, Mean, SD, ..."),
    ("stat", "the number, unrounded (a list column in cards: any type)"),
    ("stat_fmt", "the number as shown, with the statistic's format (fmt_fun): 33.5 for p = 0.335"),
    ("fmt_fun, warning, error", "how to show the number; what went wrong computing it (kept, not dropped)"),
]

STATUS_LABEL = {"native": "written with cards", "ready": "ARD Ready", "full": "translates completely", "partial": "translates in part",
                "none": "no translation"}


def ard_table_status():
    """The TLG Catalog's tables on the way to the ARD: [{id, title, topic, status}] (zeal.ard.ard_status())."""
    from . import ard
    from .tlg import library
    st = ard.ard_status()
    meta = {t["id"]: t for t in library.templates()}
    out = []
    for r in st.to_dict("records"):
        m = meta.get(r["id"], {})
        out.append({"id": r["id"], "title": m.get("title", r["id"]), "topic": m.get("topic", ""), "type": r["type"], "status": r["status"]})
    return out


def cardinal() -> list[dict]:
    """The cardinal catalog (FDA Standard Safety Tables and Figures), as shipped (zeal/library/cardinal.json)."""
    import ast
    from .paths import ZEAL
    d = json.loads((ZEAL / "zeal" / "library" / "cardinal.json").read_text(encoding="utf-8"))

    def lst(x):
        if isinstance(x, list):
            return x
        try:
            v = ast.literal_eval(str(x))
            return list(v) if isinstance(v, (list, tuple)) else []
        except (ValueError, SyntaxError):
            return []
    return [{"id": c["id"], "title": c["title"], "category": c["category"], "fn": c.get("fn", ""),
             "cards": str(c.get("cards")).lower() == "true", "tlg": lst(c.get("tlg"))} for c in d["templates"]]


def learn_ui(ns: str = "learn-") -> str:
    """The Learn ARD page (Gen 4: ui_ard_teaching())."""
    from . import ard
    st = ard_table_status()
    tables = [x for x in st if x["type"] == "Table"]
    by_id = {x["id"]: x for x in st}
    n = lambda *s: sum(1 for x in st if x["status"] in s)  # noqa: E731
    card = cardinal()

    def kpi(value, label, sub, cls=""):
        return tag("div", tag("strong", t(value)), tag("span", t(label)), tag("small", t(sub)) if sub else "", class_=("tn-learn-kpi " + cls).strip())

    topics = list(dict.fromkeys(x["topic"] for x in tables))
    progress = []
    for tp in topics:
        xs = [x for x in tables if x["topic"] == tp]

        def seg(ss, cls, what):
            k = sum(1 for x in xs if x["status"] in ss)
            return tag("span", class_=f"tn-learn-seg {cls}", style=f"flex-grow:{k}", title=f"{k} {what}") if k else ""
        chips = "".join(tag("button", t(x["id"]), type="button", class_=f"tn-learn-chip tn-learn-st-{x['status']}", data_learn_pick=x["id"],
                            title=f"{x['id']}: {x['title']} ({STATUS_LABEL[x['status']]}). Inspect its ARD") for x in xs)
        progress.append(tag("details", tag("summary",
                                           tag("span", t(tp), class_="tn-learn-topic-name tn-topic-dot"),
                                           tag("span", seg(("native", "ready"), "tn-learn-seg-ready", "ARD Ready or native"),
                                               seg(("full",), "tn-learn-seg-full", "translate completely"),
                                               seg(("partial",), "tn-learn-seg-partial", "translate in part"),
                                               seg(("none",), "tn-learn-seg-none", "no translation"), class_="tn-learn-bar"),
                                           tag("span", str(len(xs)), class_="tn-learn-topic-n")),
                            tag("div", chips, class_="tn-learn-topic-list"), class_="tn-learn-topic " + ard.topic_class(tp)))
    groups = "".join(tag("optgroup", "".join(f'<option value="{t(x["id"])}"{" selected" if x["id"] == "AET02_ARD" else ""}>{t(x["id"])}: {t(x["title"])}</option>'
                                             for x in tables if x["topic"] == tp), label=tp) for tp in topics)
    picker = f'<select id="{ns}tpl" class="zl-select tn-learn-select" aria-label="The table to inspect">{groups}</select>'
    rows = []
    for r in card:
        badges = []
        for tid in r["tlg"]:
            s = by_id.get(tid, {}).get("status")
            badges.append(tag("button", t(tid), tag("span", "ARD Ready", class_="tn-ard-ready") if s == "ready" else "", type="button",
                              class_="tn-learn-tlg" + (" is-ready" if s in ("ready", "native") else ""), data_bk_open=tid, title=f"Open {tid} on the canvas"))
        rows.append(tag("tr", tag("td", t(r["id"]), class_="tn-learn-mono"),
                        tag("td", t(r["title"]), tag("span", "gtsummary", class_="tn-learn-cards", title="cardinal has a version written with gtsummary + cards") if r["cards"] else ""),
                        tag("td", t(r["category"])),
                        tag("td", "".join(badges) or tag("span", "\u2014", class_="tn-learn-none")),
                        data_category=r["category"], data_search=" ".join([r["id"], r["title"], r["category"], r["fn"]] + r["tlg"]).lower()))
    lessons = []
    for k, title, text, try_, open_ in LESSONS:
        btn = ""
        if open_:
            is_ard = open_.endswith("_ARD")
            btn = tag("button", t(("Inspect " if is_ard else "Open ") + open_ + " \u203a"), type="button", class_="tn-learn-link",
                      data_learn_pick=open_ if is_ard else None, data_bk_open=None if is_ard else open_)
        lessons.append(tag("div", tag("span", str(k), class_="tn-learn-n"),
                           tag("div", tag("strong", t(title)), tag("p", t(text)), tag("p", t(try_) + " " + btn, class_="tn-learn-try")), class_="tn-learn-lesson"))
    cheat = "".join(tag("tr", tag("td", tag("code", t(a), class_="tn-hl-tern")), tag("td", tag("code", t(b), class_="tn-hl-cards")),
                        tag("td", tag("code", t(c), class_="tn-hl-cards")), tag("td", t(d))) for a, b, c, d in CHEATSHEET)
    gloss = "".join(tag("dt", tag("code", t(a))) + tag("dd", t(b)) for a, b in GLOSSARY)
    cats = list(dict.fromkeys(r["category"] for r in card))
    return tag("div",
               tag("header",
                   tag("div", tag("p", "Learn the ARD", class_="tn-learn-kicker"),
                       tag("h2", "From rtables layouts to an Analysis Results Dataset", class_="tn-learn-title"),
                       tag("p", "Zeal moves its tables to the pharmaverse's ARD workflow: cards computes every statistic as a row of data, gtsummary shows the table made from it. "
                                "Here: where the migration stands, an inspector to read any table's ARD on the study's data (and to practise), six short lessons, a cheat sheet from tern to cards, "
                                "and the cardinal catalog of the FDA's standard safety tables.", class_="tn-learn-lead")),
                   tag("div", kpi(n("ready"), "ARD Ready", "migrated: a cards + gtsummary version", "tn-learn-kpi-ready"),
                       kpi(n("native"), "Written with cards", "DMT01_ARD, AET01_ARD, ..."),
                       kpi(n("full"), "Translate completely", "the canvas's R v2.0 has every statistic"),
                       kpi(n("partial"), "Translate in part", "models and tests: TODO"),
                       kpi(len(card), "cardinal templates", "FDA safety tables and figures"), class_="tn-learn-kpis"),
                   class_="tn-learn-hero"),
               tag("section",
                   tag("h3", "Where the migration stands", tag("span", "tables of the TLG Catalog, by topic: open a topic to see its templates"), class_="tn-learn-h"),
                   tag("div", tag("span", "ARD Ready or written with cards", class_="tn-learn-seg-ready"), tag("span", "translate completely", class_="tn-learn-seg-full"),
                       tag("span", "translate in part", class_="tn-learn-seg-partial"), tag("span", "no translation", class_="tn-learn-seg-none"), class_="tn-learn-legend"),
                   tag("div", "".join(progress), class_="tn-learn-progress"), class_="tn-learn-box"),
               tag("div",
                   tag("section",
                       tag("h3", "ARD inspector", tag("span", "any table, on the study's filtered data"), class_="tn-learn-h"),
                       tag("div", picker, tag("button", shell.icon("canvas", 15) + "Open in Canvas", type="button", class_="zl-btn tn-learn-open", data_bk_open="AET02_ARD",
                                              title="Open this template on the canvas"), class_="tn-learn-pick"),
                       tag("nav", tag("button", "Rows", type="button", role="tab", class_="tn-learn-tab active", data_learn_tab="rows", aria_selected="true"),
                           tag("button", "Code: tern \u2192 cards", type="button", role="tab", class_="tn-learn-tab", data_learn_tab="code", aria_selected="false"),
                           tag("button", "Practice", type="button", role="tab", class_="tn-learn-tab", data_learn_tab="practice", aria_selected="false"),
                           class_="tn-learn-tabs", role="tablist", aria_label="The inspector"),
                       tag("div", tag("p", "Loading the ARD\u2026", class_="tn-learn-hint"), class_="tn-learn-body", aria_live="polite"),
                       class_="tn-learn-box tn-learn-inspector"),
                   tag("aside",
                       tag("section", tag("h3", "Reading a row", class_="tn-learn-h"),
                           tag("div", tag("span", tag("b", "group"), "for whom", class_="tn-learn-f tn-learn-f-group"),
                               tag("span", tag("b", "variable"), "about what", class_="tn-learn-f tn-learn-f-var"),
                               tag("span", tag("b", "stat_name"), "which statistic", class_="tn-learn-f tn-learn-f-stat"),
                               tag("span", tag("b", "stat"), "the number", class_="tn-learn-f tn-learn-f-value"), class_="tn-learn-fields"),
                           tag("div", tag("p", "Click a row of the inspector: it is read back here, field by field.", class_="tn-learn-hint"), class_="tn-learn-anatomy-out"),
                           class_="tn-learn-box tn-learn-anatomy"),
                       tag("section", tag("h3", "Lessons", class_="tn-learn-h"), "".join(lessons), class_="tn-learn-box"),
                       class_="tn-learn-side"),
                   class_="tn-learn-grid"),
               tag("div",
                   tag("section", tag("h3", "Cheat sheet", tag("span", "tern, its cards counterpart and gtsummary's, as the canvas translates them"), class_="tn-learn-h"),
                       tag("div", tag("table", tag("thead", tag("tr", tag("th", "tern / rtables"), tag("th", "cards"), tag("th", "gtsummary"), tag("th", "What"))),
                                      tag("tbody", cheat), class_="tn-learn-table tn-zebra tn-learn-cheat"), class_="tn-learn-scroll"), class_="tn-learn-box"),
                   tag("section", tag("h3", "The columns of an ARD", class_="tn-learn-h"), tag("dl", gloss, class_="tn-learn-glossary"), class_="tn-learn-box"),
                   class_="tn-learn-grid tn-learn-grid-even"),
               tag("section",
                   tag("h3", "The cardinal catalog", tag("span", "the FDA's Standard Safety Tables and Figures, as in ",
                                                        tag("a", "pharmaverse/cardinal", href="https://pharmaverse.github.io/cardinal/quarto/index-catalog.html", target="_blank", rel="noopener")),
                       class_="tn-learn-h"),
                   tag("p", "The list shipped with Zeal (zeal/library/cardinal.json). Next to each: the TLG Catalog templates that show the same table (click one to open it on the canvas).", class_="tn-learn-note"),
                   tag("div", f'<input type="search" class="zl-input tn-learn-search" placeholder="Search: adverse, disposition, Table 9, make_table_02 ..." aria-label="Search the cardinal catalog">',
                       tag("div", tag("button", "All", type="button", class_="tn-learn-chip active", data_learn_cat=""),
                           "".join(tag("button", t(c), type="button", class_="tn-learn-chip", data_learn_cat=c) for c in cats), class_="tn-learn-cats", role="group", aria_label="Categories"),
                       class_="tn-learn-filter"),
                   tag("div", tag("table", tag("thead", tag("tr", tag("th", "FDA template"), tag("th", "Title"), tag("th", "Category"), tag("th", "In the TLG Catalog"))),
                                  tag("tbody", "".join(rows)), class_="tn-learn-table tn-zebra"), class_="tn-learn-scroll"),
                   class_="tn-learn-box tn-learn-cardinal"),
               class_="tn-learn", id=ns + "learn", data_ns=ns)


# ---- Why ARD ---------------------------------------------------------------------------------------------

def story_numbers(datasets: dict | None) -> dict:
    """The numbers of the story's table: AET02's first rows on the data (three arms), or Gen 4's."""
    dflt = {"arms": [("A: Drug X", 134), ("B: Placebo", 134), ("C: Combination", 132)], "any": ["122 (91.0%)", "123 (91.8%)", "120 (90.9%)"],
            "events": ["609", "622", "703"], "soc": "Gastrointestinal disorders", "soc_row": ["78 (58.2%)", "75 (56.0%)", "89 (67.4%)"],
            "n": 122, "N": 134, "p": 0.910, "pw": ["91.0", "91.8", "90.9"]}
    try:
        adsl, adae = datasets["ADSL"], datasets["ADAE"]
        arms = [a for a in adsl["ACTARM"].astype(str).value_counts(sort=False).index if a in set(adae["ACTARM"].astype(str))][:3]
        if len(arms) < 2:
            return dflt
        N = [int((adsl["ACTARM"].astype(str) == a).sum()) for a in arms]
        sub = [adae[adae["ACTARM"].astype(str) == a] for a in arms]
        nany = [int(s["USUBJID"].nunique()) for s in sub]
        soc = str(adae["AEBODSYS"].value_counts().index[0])
        nsoc = [int(s.loc[s["AEBODSYS"].astype(str) == soc, "USUBJID"].nunique()) for s in sub]
        pc = lambda k, d: f"{k} ({100 * k / d:.1f}%)"  # noqa: E731
        return {"arms": list(zip(arms, N)), "any": [pc(k, d) for k, d in zip(nany, N)], "events": [str(len(s)) for s in sub],
                "soc": soc.capitalize(), "soc_row": [pc(k, d) for k, d in zip(nsoc, N)], "n": nany[0], "N": N[0], "p": nany[0] / N[0],
                "pw": [f"{100 * k / d:.1f}" for k, d in zip(nany, N)]}
    except Exception:  # noqa: BLE001 - the story keeps Gen 4's numbers
        return dflt


def why_ui(ns: str = "why-", datasets: dict | None = None) -> str:
    """The Why ARD page (Gen 4: ui_why_ard(), R/story.R)."""
    st = ard_table_status()
    tables = [x for x in st if x["type"] == "Table"]
    n_ready = sum(1 for x in tables if x["status"] in ("ready", "native"))
    n_full = sum(1 for x in tables if x["status"] == "full")
    card = cardinal()
    from collections import Counter
    cats = Counter(c["category"] for c in card).most_common()
    S = story_numbers(datasets)
    a0 = S["arms"][0][0]
    p = f"{S['p']:.3f}"

    def stat(v, label):
        return tag("div", tag("strong", t(v)), tag("span", t(label)), class_="tn-story-stat", data_tn_count=v)

    def chapter(k, kicker, title, *body):
        return tag("section", tag("div", tag("span", k, class_="tn-story-n"), t(kicker), class_="tn-story-kicker"),
                   tag("h3", title, class_="tn-story-h"), *body, class_="tn-story-chapter", data_tn_reveal=True)

    def step(i, title, text):
        return tag("div", tag("span", f"Step {i + 1}", class_="tn-story-step-n"), tag("h4", t(title)), tag("p", text), class_="tn-story-step", data_tn_step=i)

    def row3(label, cells, cls=None):
        return tag("tr", tag("td", t(label)), *[tag("td", t(c), class_="tn-sc-a" if i == 0 else None) for i, c in enumerate(cells)], class_=cls)

    def ard_row(stat_name, stat, fmt, cls):
        return tag("div", tag("span", t("ACTARM = " + a0), class_="tn-sf tn-sf-group"), tag("span", "any adverse event", class_="tn-sf tn-sf-var"),
                   tag("span", t(stat_name), class_="tn-sf tn-sf-stat"), tag("span", t(stat), class_="tn-sf tn-sf-value"), tag("span", t(fmt), class_="tn-sf-fmt"),
                   class_="tn-story-ardrow " + cls)

    def vs(topic, old, new):
        return tag("tr", tag("th", t(topic)), tag("td", tag("span", "\u2715", class_="tn-story-x"), t(old), class_="tn-story-old"),
                   tag("td", tag("span", "\u2713", class_="tn-story-v"), t(new), class_="tn-story-new"))

    def objection(q, a, proof=None):
        return tag("details", tag("summary", tag("span", "\u201c", class_="tn-story-quote"), t(q)),
                   tag("div", tag("p", a), tag("p", proof, class_="tn-story-proof") if proof else "", class_="tn-story-obj-a"), class_="tn-story-obj", data_tn_reveal=True)

    def code(lang, title, text):
        return tag("div", tag("div", t(title), class_="tn-story-code-head"), tag("pre", tag("code", t(text), class_="tn-hl", data_tn_hl=lang)),
                   class_=f"tn-story-code tn-story-code-{lang}")

    arms = S["arms"]
    head = tag("tr", tag("th", ""), *[tag("th", t(a), tag("small", f"N = {nn}")) for a, nn in arms])
    hero = tag("header",
               tag("p", "Why ARD \u00b7 a five-minute read", class_="tn-story-eyebrow"),
               tag("h2", "Your tables are data.<br>Start keeping them.", class_="tn-story-title"),
               tag("p", "For twenty years we have programmed tables as pictures of numbers. ",
                   tag("span", "The Analysis Results Dataset computes the numbers first, as data, and draws the table afterwards. Same numbers. A better way to make them, check them and use them again.", class_="tn-story-dim"),
                   class_="tn-story-lead"),
               tag("div", stat("1", "row of data for every number of a table"), stat("0", "differences with tern on the migrated tables: tested"),
                   stat(str(n_full + n_ready), f"of the {len(tables)} TLG Catalog tables translate completely"),
                   stat(str(len(card)), "standard tables and figures in cardinal"), class_="tn-story-stats"),
               tag("button", "Begin", tag("span", class_="tn-story-mouse", aria_hidden="true"), type="button", class_="tn-story-begin", data_tn_scroll="next"),
               class_="tn-story-hero")
    first = S["any"][0]
    scenes = tag("div",
                 tag("div",
                     step(0, "Today: a layout draws the table", "You describe the table: columns by arm, rows by body system, counts under each. <code>build_table()</code> computes and draws in one go."),
                     step(1, "The number is locked in", f"<b>{t(first)}</b> exists only as text in a cell. To check it, a second programmer computes it again, in SAS, and someone compares two listings by eye."),
                     step(2, "The ARD: compute first", f"The same number, as data: <b>three rows</b>, one per statistic. Each row says for whom, about what, which statistic, and the value: n = {S['n']}, N = {S['N']}, p = {p}."),
                     step(3, "Then show it, anywhere", "The table is drawn from the rows (gtsummary). So is a figure, a sentence of the report, an app. <b>One ARD, many outputs</b>: they cannot disagree."),
                     step(4, "Check by joining", "The second programmer's ARD (R, Python or SAS ODS OUTPUT) meets yours row by row. <b>A join, not a squint</b>: 0 differences, or the exact rows that differ."),
                     class_="tn-story-steps"),
                 tag("div",
                     tag("div", tag("pre", 'lyt &lt;- basic_table() %&gt;%\n  split_cols_by("ACTARM") %&gt;%\n  summarize_num_patients("USUBJID") %&gt;%\n  split_rows_by("AEBODSYS") %&gt;%\n  count_occurrences("AEDECOD")\nbuild_table(lyt, adae, adsl)'),
                         class_="tn-story-layer tn-sl-code"),
                     tag("div", tag("table", tag("thead", head),
                                    tag("tbody", row3("Patients with at least one adverse event", S["any"], "tn-sc-row"), row3("Total number of events", S["events"]),
                                        row3(S["soc"], S["soc_row"]))),
                         tag("span", "inside a picture of a table", class_="tn-story-lock"), class_="tn-story-layer tn-sl-table"),
                     tag("div", tag("div", tag("span", "group1 / level"), tag("span", "variable"), tag("span", "stat_name"), tag("span", "stat"), tag("span", "stat_fmt"), class_="tn-story-ardhead"),
                         ard_row("n", str(S["n"]), str(S["n"]), "tn-r1"), ard_row("N", str(S["N"]), str(S["N"]), "tn-r2"), ard_row("p", p, S["pw"][0], "tn-r3"),
                         class_="tn-story-layer tn-sl-ard"),
                     tag("div",
                         tag("div", tag("span", "gtsummary", class_="tn-so-label"), tag("b", t(first)), class_="tn-story-out tn-so-table"),
                         tag("div", tag("span", "figure", class_="tn-so-label"), tag("span", "".join(tag("span", style=f"--w:{w}%") for w in S["pw"]), class_="tn-so-bars"), class_="tn-story-out tn-so-bar"),
                         tag("div", tag("span", "report", class_="tn-so-label"), t(f"{round(100 * S['p'])}% of patients on {a0.split(': ')[-1]} had at least one adverse event."), class_="tn-story-out tn-so-text"),
                         tag("div", tag("span", "app / ARS", class_="tn-so-label"), tag("code", t('{"stat_name": "p", "stat": ' + p + "}")), class_="tn-story-out tn-so-app"),
                         class_="tn-story-layer tn-sl-out"),
                     tag("div",
                         tag("div", tag("span", "your ARD (R or Python)", class_="tn-so-label"), tag("span", f"n {S['n']}"), tag("span", f"N {S['N']}"), tag("span", f"p {p}"), class_="tn-story-qc-col"),
                         tag("div", tag("span", "\u27f7"), tag("code", "anti_join()"), class_="tn-story-qc-join"),
                         tag("div", tag("span", "QC ARD (SAS ODS)", class_="tn-so-label"), tag("span", f"n {S['n']}"), tag("span", f"N {S['N']}"), tag("span", f"p {p}"), class_="tn-story-qc-col"),
                         tag("div", tag("strong", "0"), tag("span", "differences"), class_="tn-story-qc-result"),
                         class_="tn-story-layer tn-sl-qc"),
                     class_="tn-story-stage", data_tn_state="0", aria_hidden="true"),
                 class_="tn-story-scroller")
    vs_table = tag("div", tag("table", tag("thead", tag("tr", tag("th", ""), tag("th", "rtables layout (R v1)", class_="tn-story-old"), tag("th", "ARD: cards + gtsummary (R v2.0)", class_="tn-story-new"))),
                              tag("tbody",
                                  vs("What you write", "A layout: the shape of the table, statistics tucked inside it", "Analyses: which statistics, by which groups. The shape comes later"),
                                  vs("What you get", "A rendered table", "A data frame of every number, and the table made from it"),
                                  vs("How you QC", "Re-derive, print, compare listings by eye", "Join two ARDs: the rows that differ, or none"),
                                  vs("Change decimals", "Edit the layout, run it all again", "Change the format: nothing is recomputed"),
                                  vs("Reuse a number", "Copy it by hand into a figure or the report", "Read it from the same ARD: one source of truth"),
                                  vs("Traceability", "A cell's provenance lives in the code", "Every row names its group, variable and statistic"),
                                  vs("Standards", "House style, study by study", "The same columns everywhere; CDISC ARS, FDA standard tables (cardinal)")),
                              class_="tn-story-vs"), class_="tn-story-vs-wrap")
    sas = tag("div",
              code("sas", "SAS: ODS OUTPUT, then REPORT", "ods output OneWayFreqs = freq;\nproc freq data = adsl;\n  tables sex;\n  by trt01a;\nrun;\n\n/* freq: one row per level */\nproc report data = freq; ... run;"),
              code("r", "R: cards, then gtsummary", "ard <- cards::ard_tabulate(\n  adsl, by = TRT01A, variables = SEX\n)\n\n# ard: one row per level and statistic\ngtsummary::tbl_ard_summary(ard, by = TRT01A)"),
              class_="tn-story-codes")
    two = tag("div",
              tag("div", tag("h4", "Stays"), tag("ul", tag("li", "Your ADaM data, and the steps that prepare them (dplyr, or Zeal's pipelines)"),
                                                   tag("li", "Your numbers: the migrated tables are tested cell by cell against tern"),
                                                   tag("li", "Your tern code: it still runs (the canvas keeps it as R v1)"),
                                                   tag("li", "Double programming, in R, Python or SAS: it gets easier"),
                                                   tag("li", "The shells: gtsummary and gt draw what the FDA guide asks for")), class_="tn-story-panel tn-story-stays"),
              tag("div", tag("h4", "Changes"), tag("ul", tag("li", tag("code", "split_cols_by()"), " \u2192 ", tag("code", "by =")),
                                                     tag("li", tag("code", "analyze_vars()"), " \u2192 ", tag("code", "ard_summary()"), " + ", tag("code", "ard_tabulate()")),
                                                     tag("li", tag("code", "count_occurrences()"), " \u2192 ", tag("code", "ard_stack_hierarchical()")),
                                                     tag("li", tag("code", "build_table()"), " \u2192 ", tag("code", "tbl_ard_summary()"), " / ", tag("code", "tbl_ard_hierarchical()")),
                                                     tag("li", "QC: a comparison of datasets, not of documents")), class_="tn-story-panel tn-story-changes"),
              class_="tn-story-two")
    objs = tag("div",
               objection("My tern code works. Why touch it?", "It keeps working: nothing here deletes it. The question is what you do with its numbers afterwards: check them, reuse them, submit them. An ARD makes each of those a line of code instead of a task.",
                         "On the canvas, <b>Code \u203a Compare</b> puts your tern code (R v1) next to its ARD version (R v2.0)."),
               objection("Validation will take forever.", "The ARD makes validation shorter: two ARDs are compared with a join, statistic by statistic. The four migrated templates are tested against tern on every cell: counts exactly, percentages and means to their rounding.",
                         "The <b>ARD Ready</b> badge in the TLG Catalog marks them."),
               objection("Our shells are specific. gtsummary cannot draw them.", "The ARD does not draw: it computes. Draw with gtsummary, gt, flextable, rtables even, or your own code. cardinal ships the FDA's standard safety tables already built this way."),
               objection("I have no time to learn a new package.", "The translator writes the first draft for you: <code>python -m zeal ard my_table.R</code> turns rtables code into cards code, and marks what it cannot translate yet as TODO. The cheat sheet in Learn ARD maps each tern function."),
               objection("SAS is our language of record.", "Then keep it. An ARD is ODS OUTPUT with a standard shape: compare R's ARD with SAS's, row by row. The canvas writes each template in SAS (and Python) too."),
               objection("Is it not slower?", "Computing is the same work; drawing is separate, so you recompute less: change a format, a label or an order without running the analysis again."),
               class_="tn-story-objs")
    shelf = tag("div", "".join(tag("div", tag("strong", str(k)), tag("span", t(c)), class_="tn-story-shelf-item", data_tn_reveal=True) for c, k in cats), class_="tn-story-shelf")
    start = tag("div",
                tag("div", tag("span", "1", class_="tn-story-start-n"), tag("h4", "Look at one table both ways"),
                    tag("p", "Open AET02 on the canvas, then Code \u203a Compare: the tern code next to its ARD version."),
                    tag("button", "Open AET02 in Canvas", type="button", class_="tn-story-cta", data_bk_open="AET02"), class_="tn-story-startcard", data_tn_reveal=True),
                tag("div", tag("span", "2", class_="tn-story-start-n"), tag("h4", "Read its ARD"),
                    tag("p", "Every number of the table as a row; read one back in a sentence; practise."),
                    tag("button", "Inspect AET02 in Learn ARD", type="button", class_="tn-story-cta", data_tn_learn="AET02"), class_="tn-story-startcard", data_tn_reveal=True),
                tag("div", tag("span", "3", class_="tn-story-start-n"), tag("h4", "Translate one of yours"),
                    tag("p", "Give it your rtables program; keep what it writes, finish the TODOs."),
                    tag("pre", tag("code", "python -m zeal ard my_table.R")), class_="tn-story-startcard", data_tn_reveal=True),
                class_="tn-story-start")
    return tag("div", hero,
               chapter("1", "One number, two lives", "Follow one number<br>from the data to the table.", scenes),
               chapter("2", "Side by side", 'Same table. <span class="tn-story-grad">Different contract.</span>', vs_table),
               chapter("3", "For SAS programmers", 'You already work this way.<br><span class="tn-story-dim">You just call it ODS OUTPUT.</span>',
                       tag("p", "In SAS you rarely print PROC FREQ's output: you catch it in a dataset with ODS OUTPUT, then PROC REPORT draws the table. That dataset is an ARD, in a shape that changes with every procedure. cards gives it one shape, for every analysis, in every study.", class_="tn-story-p"),
                       sas),
               chapter("4", "What stays, what changes", "Less changes than you fear.", two),
               chapter("5", "Objections, answered", "\u201cBut\u2026\u201d", objs),
               chapter("6", "The standard shelf", "The FDA's standard safety tables,<br>already written this way.",
                       tag("p", t(f"cardinal (pharmaverse) implements the FDA's Standard Safety Tables and Figures. {len(card)} templates, matched here with the TLG Catalog's outputs of the same analyses."), class_="tn-story-p"),
                       shelf),
               chapter("7", "Start on Monday", 'Three steps. <span class="tn-story-grad">One afternoon.</span>', start),
               tag("footer", tag("p", "Same numbers.<br>Better workflow.", class_="tn-story-title tn-story-title-s"), class_="tn-story-end"),
               class_="tn-story", id=ns + "story", data_ns=ns)


# ---- the panes -----------------------------------------------------------------------------------------

def _pane(pid: str, path: list, body: str, side: bool = True, tools: bool = True, cls: str = "", hidden=True) -> str:
    crumbs = " / ".join(["Home"] + path)
    tool_html = ""
    if tools:
        tool_html = (
            '<div class="za-tools" role="toolbar" aria-label="The page\'s tools">'
            f'<button type="button" class="zl-btn" data-za-act="report" title="Add what this page shows to the report">{shell.icon("plus", 14)}<span>Add to report</span></button>'
            f'<button type="button" class="zl-btn" data-za-act="code" title="The code of what this page shows">{shell.icon("code", 14)}<span>Show code</span></button>'
            '<span class="za-sep"></span>'
            f'<button type="button" class="zl-iconbtn" data-za-act="snapshots" title="Snapshot Manager: keep the filters, restore them" aria-label="Snapshot Manager">{shell.icon("camera")}</button>'
            f'<button type="button" class="zl-iconbtn" data-za-act="filters" title="Filter Manager: the filters of every page" aria-label="Filter Manager">{shell.icon("filter")}</button>'
            "</div>")
    side_html = ""
    if side:
        side_html = ('<aside class="za-side" aria-label="The data and the filters"><div class="za-side-in"></div></aside>'
                     f'<button type="button" class="za-side-toggle" aria-label="The data and the filters: show or hide" title="The data and the filters (\\)">{shell.icon("side", 15)}</button>')
    return (f'<section class="za-pane {cls}" id="za-m-{pid}" data-route="{esc(pid)}" data-value="{esc(path[-1])}" data-za-path="{esc(" / ".join(path))}"'
            f'{" hidden" if hidden else ""}>'
            f'<div class="za-pane-head"><h1 class="za-title">{esc(crumbs)}</h1>{tool_html}</div>'
            f'<div class="za-layout{" za-no-side" if not side else ""}">{side_html}<div class="za-body">{body}</div></div></section>')


def bridge(tid: str, label: str) -> str:
    """A TLG module's page: its way to the canvas (its blocks) and to its ARD (Gen 4: its bridge_ui())."""
    from . import ard, templates
    t0 = templates.by_id(tid) or {}
    from .tlg import library
    meta = {x["id"]: x for x in library.templates()}.get(tid, {})
    badge = ard.ready_badge(meta) if meta else ""
    return (f'<div class="za-bridge"><span class="za-bridge-tag">Blocks</span>'
            f'<span>This module is the TLG Catalog\'s <code>{esc(tid)}</code> \u00b7 {esc(meta.get("title", t0.get("title", label)))} {badge}: on the canvas, as blocks you can change.</span>'
            f'<span class="za-grow"></span><button type="button" class="zl-btn zl-btn-primary" data-bk-open="{esc(tid)}">{shell.icon("canvas", 14)}Open in Canvas</button>'
            + (f'<button type="button" class="zl-btn" data-tn-learn="{esc(tid)}">{shell.icon("table", 14)}Its ARD</button>' if meta.get("type") == "Table" else "")
            + "</div>")


def panes(mode: str = "host", datasets: dict | None = None) -> str:
    """Every page of the app drawn in the browser (see the module's docstring)."""
    out = [
        _pane("learn-ard", ["Learn ARD"], learn_ui()),
        _pane("why-ard", ["Why ARD"], why_ui(datasets=datasets), side=False, cls="za-pane-story"),
        _pane("visualizations", ["Visualizations"], '<div class="tn-viz" id="viz-viz"></div>'),
    ]
    for m in shell.module_pages():
        body = ""
        if m["id"]:
            body += bridge(m["id"], m["label"])
        body += f'<div class="za-mod" data-za-mod="{esc(m["slug"])}" data-za-tlg="{esc(m["id"] or "")}"><div class="za-mod-boot">Opening\u2026</div></div>'
        out.append(_pane("m/" + m["slug"], [m["class"], m["label"]], body, cls="za-pop-" + (m["population"] or "all")))
    out.append(_pane("report", ["Report", "Preview"], '<div class="za-mod za-report" data-za-mod="report"></div>', side=False, tools=False))
    return "".join(out)


# ---- the data of the pages -----------------------------------------------------------------------------

def learn_data(tid: str, datasets: dict, max_rows: int = 1500) -> dict:
    """What Learn ARD's inspector shows for one table: its ARD on the data (by column), how complete its
    translation is (Gen 4: its learn_data())."""
    from . import ard
    from .tlg import library
    meta = {x["id"]: x for x in library.templates()}.get(tid)
    out = {"id": tid, "title": (meta or {}).get("title", tid), "topic": (meta or {}).get("topic", ""), "native": tid.endswith("_ARD"),
           "todo": 0, "n": 0, "rows": None, "error": None}
    if not meta:
        out["error"] = "No such output."
        return out
    cov = ard.coverage(meta) if meta["type"] == "Table" else {"status": "none"}
    out["todo"] = int(cov.get("todo", 0) or 0)
    try:
        a = ard.ard(tid, datasets)
        flat = ard.ard_flat(a)
    except Exception as err:  # noqa: BLE001 - said in the page
        out["error"] = "This output has no ARD yet: it is not a table, or its steps have no {cards} translation. (" + str(err)[:200] + ")"
        return out
    out["n"] = int(len(flat))
    flat = flat.head(max_rows)
    cols = [str(c) for c in flat.columns]

    def col(s):
        import math
        vals = []
        for v in s.tolist():
            if v is None or (isinstance(v, float) and math.isnan(v)):
                vals.append(None)
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                vals.append(float(f"{float(v):.10g}"))
            else:
                vals.append(str(v))
        return vals
    out["rows"] = {"cols": cols, "data": {c: col(flat[c]) for c in flat.columns}}
    return out


def learn_all(datasets: dict, progress=None) -> dict:
    """Every table's ARD for Learn ARD (the offline page carries them)."""
    st = [x for x in ard_table_status() if x["type"] == "Table" and x["status"] != "native"]
    out = {}
    for k, x in enumerate(st):
        out[x["id"]] = learn_data(x["id"], datasets)
        if progress:
            progress(k + 1, len(st), x["id"])
    return out


def _app_module_tree():
    from . import app
    return app.module_tree()


def payload(datasets: dict, label: str, studies=(), learn: dict | None = None, where: str = "the study's data, all the patients") -> dict:
    """The data the pages are drawn from: the data sources (the study's, the sample studies'), the filters, the
    ARD outputs computed in the browser, each table's ARD (Learn ARD)."""
    from . import offline
    return {"sources": [offline.html_source(datasets, "data", label, "The study's ADaMs", extra=True)] + offline.study_sources(datasets, studies),
            "filters": {"global": ["SEX", "AGE"], "safety": ["SAFFL"]},
            "modules": _app_module_tree(), "pages": shell.module_pages(),
            "learn": {"ards": learn or {}, "where": where}}
