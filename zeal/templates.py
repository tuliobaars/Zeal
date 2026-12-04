# SPDX-License-Identifier: MIT
"""Canvas templates: whole pipelines to start from, next to the block
templates (the palette). Each is a graph (Gen 4's v1) that the pipeline
board and the free canvas both open; the board draws each dataset as a lane
and each block in the region of its stage."""
from __future__ import annotations

from . import pipelines
from .registry import STAGE_IDS, zeal_blocks

TOPIC = "Zeal · ADaM pipelines"


def templates() -> list[dict]:
    out = [
        dict(id="ZEAL_STUDY", title="Safety study: ADSL and ADAE", icon="board", featured=True,
             description="The two datasets a safety analysis needs: subjects (ADSL) from DM, SUPPDM, EX, DS, AE and VS; "
                         "then adverse events (ADAE) from AE, reading the ADSL above.",
             graph=pipelines.study_graph()),
        dict(id="ZEAL_ADSL", title="ADSL: subject level", icon="subjects", featured=True,
             description="One row per randomised subject: identifiers, demographics, treatment dates, populations, "
                         "disposition, death, baseline vitals, age groups and regions.",
             graph=pipelines.adsl_graph()),
        dict(id="ZEAL_ADSL_65", title="ADSL: older population (age groups at 65)", icon="age",
             description="ADSL with the age groups of an older population: below 65, 65 to 74, 75 and over.",
             graph=pipelines.adsl_graph(age_cutoffs=[65, 75], template="ZEAL_ADSL_65",
                                        title="ADSL: older population (age groups at 65 and 75)")),
        dict(id="ZEAL_ADAE", title="ADAE: adverse events", icon="ae", featured=True,
             description="One row per adverse event with the subject's data from ADSL: analysis dates, treatment-emergent "
                         "and analysis flags, first occurrences, SMQs and a customised query.",
             graph=pipelines.adae_graph()),
        dict(id="ZEAL_BLANK_ADSL", title="Empty ADSL board", icon="template",
             description="Only where ADSL starts (DM) and where it ends: drag the blocks you need into their regions.",
             graph=pipelines.blank_graph("ADSL")),
        dict(id="ZEAL_BLANK_ADAE", title="Empty ADAE board", icon="template",
             description="ADAE from AE with the subject data of ADSL, and its end: add dates, flags and queries.",
             graph=pipelines.blank_graph("ADAE")),
    ]
    blocks = zeal_blocks()
    for t in out:
        calls = [n for n in t["graph"]["nodes"] if n.get("type") == "call"]
        t["graph"]["template"] = t["id"]
        t["lanes"] = [n["args"][0]["value"].strip('"') for n in calls if n["fn"] == "adam.finalize"]
        t["blocks"] = len(calls)
        t["stages"] = {s: sum(1 for n in calls if blocks[n["fn"]].spec["zeal"]["stage"] == s) for s in STAGE_IDS if s != "source"}
        t["sources"] = sorted({n["dataset"] for n in t["graph"]["nodes"] if n.get("type") == "dataset"})
    return out


def by_id(tid: str) -> dict | None:
    return next((t for t in templates() if t["id"] == tid), None)


def canvas_entries() -> list[dict]:
    """Zeal's templates as the free canvas lists them (canvas_config()'s `templates`)."""
    return [{"id": t["id"], "title": t["title"], "type": "Dataset", "topic": TOPIC, "icon": t["icon"]} for t in templates()]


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
