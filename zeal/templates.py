# SPDX-License-Identifier: MIT
"""Canvas templates: whole pipelines to start from, next to the block
templates (the palette). Each is a graph (Gen 4's v1) that the pipeline
board and the free canvas both open; the board draws each dataset as a lane
and each block in the region of its stage."""
from __future__ import annotations

from . import pipelines
from .registry import STAGE_IDS, zeal_blocks

TOPIC = "Zeal · ADaM pipelines"
FLOW_TOPIC = "Zeal · from SDTM to an output"


_TEMPLATES: list = []

# "From SDTM to an output": a pipeline, then a TLG Catalog output read from what it builds
FLOWS = [
    ("ZEAL_SDTM_DMT01", "DMT01", "adsl", "From SDTM to the demographics table (DMT01)", "subjects",
     "ADSL from DM, SUPPDM, EX, DS, AE and VS, then the demographics and baseline characteristics table read from it."),
    ("ZEAL_SDTM_DST01", "DST01", "adsl", "From SDTM to patient disposition (DST01)", "disposition",
     "ADSL with its disposition from DS, then the disposition table: completed, discontinued and why."),
    ("ZEAL_SDTM_AET01", "AET01", "study", "From SDTM to the safety summary (AET01)", "ae",
     "ADSL and ADAE built from SDTM, then the safety summary: patients with an AE, serious, fatal, leading to withdrawal."),
    ("ZEAL_SDTM_AET02", "AET02", "study", "From SDTM to adverse events by SOC and term (AET02)", "ae",
     "ADSL and ADAE built from SDTM, then the adverse events by body system and preferred term."),
    ("ZEAL_SDTM_AET02_ARD", "AET02_ARD", "study", "From SDTM to the AE table as an ARD (cards)", "table",
     "ADSL and ADAE built from SDTM, then AET02 written with {cards} + {gtsummary}: every number a row of an ARD."),
    ("ZEAL_SDTM_AEL02", "AEL02", "study", "From SDTM to the listing of adverse events (AEL02)", "query",
     "ADSL and ADAE built from SDTM, then the listing of the adverse events, one row each."),
    ("ZEAL_SDTM_LBT01", "LBT01", "lab", "From SDTM to the laboratory summary (LBT01)", "lab",
     "ADSL, ADAE and ADLB built from SDTM (LB), then the laboratory values and their change from baseline by visit, "
     "on ADLB's analysis records."),
]


def _build() -> list[dict]:
    out = [
        dict(id="ZEAL_STUDY", title="Safety study: ADSL and ADAE", icon="board", featured=True, kind="pipeline",
             description="The two datasets a safety analysis needs: subjects (ADSL) from DM, SUPPDM, EX, DS, AE and VS; "
                         "then adverse events (ADAE) from AE, reading the ADSL above.",
             graph=pipelines.study_graph()),
        dict(id="ZEAL_ADSL", title="ADSL: subject level", icon="subjects", featured=True, kind="pipeline",
             description="One row per randomised subject: identifiers, demographics, treatment dates, populations, "
                         "disposition, death, baseline vitals, age groups and regions.",
             graph=pipelines.adsl_graph()),
        dict(id="ZEAL_ADSL_65", title="ADSL: older population (age groups at 65)", icon="age", kind="pipeline",
             description="ADSL with the age groups of an older population: below 65, 65 to 74, 75 and over.",
             graph=pipelines.adsl_graph(age_cutoffs=[65, 75], template="ZEAL_ADSL_65",
                                        title="ADSL: older population (age groups at 65 and 75)")),
        dict(id="ZEAL_ADSL_SCREENED", title="ADSL: every screened subject", icon="population", kind="pipeline",
             description="ADSL with the screen failures kept (one row per screened subject): for the disposition of the screening.",
             graph=pipelines.adsl_graph(template="ZEAL_ADSL_SCREENED", screen_failures=True,
                                        title="ADSL: every screened subject (screen failures kept)")),
        dict(id="ZEAL_ADAE", title="ADAE: adverse events", icon="ae", featured=True, kind="pipeline",
             description="One row per adverse event with the subject's data from ADSL: analysis dates, treatment-emergent "
                         "and analysis flags, first occurrences, SMQs and a customised query.",
             graph=pipelines.adae_graph()),
        dict(id="ZEAL_ADAE_ONTRT", title="ADAE: treatment-emergent on treatment only", icon="flags", kind="pipeline",
             description="ADAE where an event is treatment-emergent only between the first and the last dose (no days after it): "
                         "the window of a strict on-treatment analysis.",
             graph=pipelines.adae_graph(window=0, template="ZEAL_ADAE_ONTRT",
                                        title="ADAE: treatment-emergent on treatment only (no days after the last dose)")),
        dict(id="ZEAL_ADLB", title="ADLB: laboratory results", icon="lab", kind="pipeline",
             description="One row per laboratory result with the subject's data from ADSL: parameters in standard units, "
                         "analysis visits by windows, baseline, change, reference range, toxicity grade, shift, analysis flags.",
             graph=pipelines.adlb_graph()),
        dict(id="ZEAL_STUDY_LAB", title="Safety study with labs: ADSL, ADAE and ADLB", icon="board", kind="pipeline",
             description="Subjects (ADSL) from SDTM, then adverse events (ADAE) and laboratory results (ADLB), both "
                         "reading the ADSL above: three lanes.",
             graph=pipelines.lab_study_graph()),
        dict(id="ZEAL_BLANK_ADSL", title="Empty ADSL board", icon="template", kind="pipeline",
             description="Only where ADSL starts (DM) and where it ends: drag the blocks you need into their regions.",
             graph=pipelines.blank_graph("ADSL")),
        dict(id="ZEAL_BLANK_ADAE", title="Empty ADAE board", icon="template", kind="pipeline",
             description="ADAE from AE with the subject data of ADSL, and its end: add dates, flags and queries.",
             graph=pipelines.blank_graph("ADAE")),
    ]
    for tid, out_id, base, title, icon, desc in FLOWS:
        provides = {}
        if base == "lab":
            g0, anl = pipelines.lab_analysis_records(pipelines.lab_study_graph())
            provides = {"ADLB": anl}
        else:
            g0 = pipelines.study_graph() if base == "study" else pipelines.adsl_graph()
        g = pipelines.with_output(g0, out_id, tid, title, provides)
        out.append(dict(id=tid, title=title, icon=icon, kind="flow", output=out_id, featured=tid == "ZEAL_SDTM_AET02",
                        description=desc, graph=g, provides=provides))
    blocks = zeal_blocks()
    for t in out:
        calls = [n for n in t["graph"]["nodes"] if n.get("type") == "call"]
        zcalls = [n for n in calls if n["fn"] in blocks]
        t["graph"]["template"] = t["id"]
        t["lanes"] = [n["args"][0]["value"].strip('"') for n in zcalls if n["fn"] == "adam.finalize"]
        t["blocks"] = len(calls)
        t["stages"] = {s: sum(1 for n in zcalls if blocks[n["fn"]].spec["zeal"]["stage"] == s) for s in STAGE_IDS if s != "source"}
        t["sources"] = sorted({n["dataset"] for n in t["graph"]["nodes"] if n.get("type") == "dataset"})
        t["board"] = t["kind"] == "pipeline"  # the board draws Zeal's blocks only
    return out


def templates() -> list[dict]:
    """The canvas templates: Zeal's ADaM pipelines (kind "pipeline": the board's and the canvas's) and the
    flows from SDTM to an output (kind "flow": a pipeline, then a TLG Catalog output read from it: the canvas's)."""
    import copy
    if not _TEMPLATES:
        _TEMPLATES.extend(_build())
    return copy.deepcopy(_TEMPLATES)


# the outputs the canvas templates' gallery shows next to the pipelines
FEATURED_OUTPUTS = ["DMT01", "AET01", "AET02", "AEL02", "LBT01", "KMG01", "DST01_ARD", "AET02_ARD"]


def pipeline_cards() -> list[dict]:
    """The canvas templates as the gallery shows them (no graphs: the page asks for one when it opens it)."""
    keep = ("id", "title", "description", "icon", "lanes", "blocks", "stages", "sources", "kind")
    return [dict({k: t[k] for k in keep}, featured=bool(t.get("featured")), output=t.get("output")) for t in templates()]


def by_id(tid: str) -> dict | None:
    return next((t for t in templates() if t["id"] == tid), None)


def canvas_entries() -> list[dict]:
    """Zeal's templates as the free canvas lists them (canvas_config()'s `templates`)."""
    return [{"id": t["id"], "title": t["title"], "type": "Dataset" if t["kind"] == "pipeline" else t["graph"].get("type", "Table"),
             "topic": TOPIC if t["kind"] == "pipeline" else FLOW_TOPIC, "icon": t["icon"]} for t in templates()]


CARDINAL_TOPIC = "Cardinal · FDA tables and figures"


def tlg_entries() -> list[dict]:
    """The 139 TLG Catalog templates and the 33 cardinal ones, as the canvas lists them."""
    from .tlg import library
    out = [{"id": t["id"], "title": t["title"], "type": t["type"], "topic": t["topic"]} for t in library.templates()]
    for t in library.cardinal()["templates"]:
        out.append({"id": t["id"], "title": t["title"], "type": "Graph" if t["kind"] == "Figure" else t["kind"],
                    "topic": CARDINAL_TOPIC})
    return out


def canvas_catalog() -> list[dict]:
    """Every template the canvas offers: Zeal's pipelines, then the TLGs."""
    return canvas_entries() + tlg_entries()


_GRAPHS: dict = {}


def graph_of(tid: str) -> dict | None:
    """A template's graph: Zeal's pipelines, a TLG Catalog template, or a
    cardinal template (its graph made from its code)."""
    t = by_id(tid)
    if t is not None:
        return t["graph"]
    return tlg_graph_of(tid)


def tlg_graph_of(tid: str) -> dict | None:
    """A TLG Catalog or cardinal template's graph (not one of Zeal's canvas templates)."""
    from .tlg import library
    try:
        return library.template(tid)["graph"]
    except KeyError:
        pass
    if tid in _GRAPHS:
        return _GRAPHS[tid]
    c = next((x for x in library.cardinal()["templates"] if x["id"] == tid), None)
    if c is None:
        return None
    from .r.graph import graph_from_code
    g = graph_from_code(c["zeal_code"])
    g["template"] = tid
    g["title"] = c["title"]
    _GRAPHS[tid] = g
    return g


def regions() -> list[dict]:
    """The regions of the free canvas for Zeal's ADaM graphs: the pipeline's
    stages, left to right (the board's lanes): each block goes to the region
    of its task (its registry entry's zeal.stage)."""
    from .registry import STAGES
    return [dict(s) for s in STAGES]


def implicit_deps(graph: dict) -> dict:
    """The implicit dependencies of a template's blocks (a variable used inside
    an argument), which travel with the graph for the first layout."""
    from .r.graph import graph_deps
    return {i: d["implicit"] for i, d in graph_deps(graph).items() if d["implicit"]}
