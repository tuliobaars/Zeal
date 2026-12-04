# SPDX-License-Identifier: MIT
"""The code deck: the canvas's code in several languages.

A port of Gen 4's R/code_deck.R, with Zeal's own languages added:

    r1      R v1: the canvas's code, tables with rtables / tern layouts
    r2      R v2.0: the tables as an Analysis Results Dataset, {cards} +
            {gtsummary} (zeal/codegen/ard.py); for a canvas written with
            {cards}, its own code, and R v1 is its tern counterpart's
    sas     SAS (zeal/codegen/sas.py)
    python  Python: the code Zeal's runtime runs (ADaM blocks: zeal.graph;
            TLG blocks: zeal.tlg.pycode)

Only code is written here; nothing is evaluated. The three R / SAS cards
are those R wrote, byte for byte, for the 139 templates.
"""
from __future__ import annotations

from ..r.graph import compile_r, graph_packages
from ..tlg import library
from . import ard, sas
from . import common as C


def template_graph(t):
    g = dict(t["graph"])
    g["template"] = t["id"]
    g["title"] = t["title"]
    return g


def _adam_deck(graph, status, reg, python, head):
    """A graph with Zeal's ADaM blocks: their R and SAS translations, then the
    R blocks below them (if any) as Gen 4 writes them."""
    from . import adam_code

    def safely(f, what):
        try:
            return f()
        except Exception as e:  # noqa: BLE001
            return f"# The {what} could not be written: {e}"

    rest = adam_code.rest_graph(graph)
    has_rest = any(n["type"] != "dataset" for n in rest["nodes"])
    r_rest = safely(lambda: compile_r(rest, registry=reg)["code"], "R code of the R blocks") if has_rest else ""
    r1 = adam_code.r_code(graph) + (("\n# The R blocks, on the datasets above\n" + r_rest) if has_rest else "")
    r2 = (safely(lambda: ard.cards_code(rest, status=status, reg=reg), "{cards} code") if has_rest
          else r1 + "\n# QC of the derivations: every derived variable, one ARD row per statistic ({cards})\n"
          + _qc_ard(graph))
    s = adam_code.sas_code(graph) + (("\n/* The R blocks, in SAS */\n" + safely(lambda: sas.sas_code(rest, status=status, reg=reg), "SAS code"))
                                     if has_rest else "")
    cards = [
        dict(id="r1", label="R v1", sub="dplyr + tidyr", note="The ADaM pipeline in R: the same rules as Zeal's blocks", ext=".R", code=r1),
        dict(id="r2", label="R v2.0", sub="cards", note=("The R blocks as an Analysis Results Dataset" if has_rest
                                                        else "The pipeline, then an ARD of its derived variables to check them"),
             ext="-ard.R", code=r2),
        dict(id="sas", label="SAS", sub="DATA step, PROC SORT, TRANSPOSE, SQL", note="The ADaM pipeline in SAS, for double programming",
             ext=".sas", code=s),
    ]
    if python is not None:
        cards.append(dict(id="python", label="Python", sub="pandas + zeal.adam", note="The code Zeal runs: the same blocks, in Python",
                          ext=".py", code=python))
    return {"native": False, "legacy": None, "cards": cards}


def _qc_ard(graph):
    from ..graph import _derives
    from ..registry import zeal_blocks
    from . import adam_code
    blocks = zeal_blocks()
    steps = adam_code._walk(graph)
    out = []
    by_ds = {}
    for n, a, inp, refs, var in steps:
        b = blocks[n["fn"]]
        if n["fn"] in ("adam.finalize", "adam.adsl_from_dm", "adam.adae_from_ae", "adam.adlb_from_lb", "adam.merge_adsl"):
            continue
        try:
            d = _derives(b.spec, a)
        except Exception:  # noqa: BLE001
            d = []
        by_ds.setdefault(var, []).extend(d)
    from ..adam import spec_of
    types = {}
    for ds in ("adsl", "adae", "adlb"):
        types.update({v["name"]: v["type"] for v in spec_of(ds)["variables"]})
    for var, cols in by_ds.items():
        cats = [c for c in cols if types.get(c, "text") == "text"]
        nums = [c for c in cols if types.get(c) in ("integer", "float")]
        parts = []
        if cats:
            parts.append(f"  ard_tabulate(variables = c({', '.join(cats)}))")
        if nums:
            parts.append(f"  ard_summary(variables = c({', '.join(nums)}))")
        if parts:
            out.append(f"ard_{var} <- ard_stack(\n  {var},\n" + ",\n".join(parts) + ",\n  .missing = TRUE\n)")
    return "library(cards)\n\n" + "\n\n".join(out) + "\n"


def deck(graph, status=None, code=None, reg=None, python=None) -> dict:
    """original_code_deck(): {native, legacy, cards: [{id, label, sub, note, ext, code}]}."""
    reg = reg if reg is not None else C.registry()
    head = None
    if code is None:
        try:
            code = compile_r(graph, registry=reg)["code"]
        except Exception:
            code = ""
    title = graph.get("title") or "Untitled canvas"
    head = f"# Zeal canvas{': ' + graph['template'] if graph.get('template') else ''} \u00b7 {title}"

    def safely(f, what):
        try:
            return f()
        except Exception as e:  # noqa: BLE001 - the card says what went wrong
            return f"# The {what} could not be written: {e}"

    empty = not graph.get("nodes")
    from . import adam_code
    if not empty and adam_code.has_zeal_blocks(graph):
        return _adam_deck(graph, status, reg, python, head)
    native = not empty and ard.is_native(graph)
    legacy = None
    legacy_entry = None
    if native and graph.get("template"):
        try:
            legacy = library.template(graph["template"]).get("legacy")
            legacy_entry = library.template(legacy) if legacy else None
        except KeyError:
            legacy = None
    canvas_r = head + "\n" + '# The datasets (ADSL, ADAE, ...) come from the app: "Show R code" gives the code that loads them.\n\n' + code
    uses_tern = any(p in ("tern", "rtables") for p in graph_packages(graph, reg))
    if empty:
        r1 = r2 = "# The canvas is empty: start from a template, or add blocks."
        s = "/* The canvas is empty: start from a template, or add blocks. */"
        r1_sub = "tern + rtables"
    elif not native:
        r1 = canvas_r
        r1_sub = "tern + rtables" if uses_tern else "R"
        r2 = safely(lambda: ard.cards_code(graph, status=status, reg=reg), "{cards} code")
        s = safely(lambda: sas.sas_code(graph, status=status, reg=reg), "SAS code")
    else:
        r2 = canvas_r
        r1_sub = "tern + rtables"
        if legacy_entry is not None:
            src = legacy_entry.get("source") or legacy_entry["code"]
            r1 = (f"# TLG Catalog {legacy_entry['id']} \u00b7 {legacy_entry['title']}\n"
                  f"# The tern / rtables version of {graph['template']}: the same statistics, as an rtables table.\n\n{src}\n")
            s = safely(lambda: sas.sas_code(template_graph(legacy_entry), reg=reg), "SAS code")
        else:
            r1 = head + "\n# Written with {cards} + {gtsummary}: this canvas has no tern / rtables version.\n"
            s = safely(lambda: sas.sas_code(graph, status=status, reg=reg), "SAS code")
    cards = [
        dict(id="r1", label="R v1", sub=r1_sub,
             note="The tern output this ARD gives the numbers of" if native else "The canvas's code: tables with rtables / tern layouts",
             ext=".R", code=r1),
        dict(id="r2", label="R v2.0", sub="cards + gtsummary",
             note=("The canvas's code: every statistic an ARD row ({cards}), the display table from it ({gtsummary})" if native
                   else "The canvas as an Analysis Results Dataset: {cards} computes, {gtsummary} shows"),
             ext="-ard.R", code=r2),
        dict(id="sas", label="SAS", sub="DATA step, PROC SQL, MEANS, REPORT",
             note=(f"The SAS translation of {legacy_entry['id']}" if native and legacy_entry is not None else "A translation for SAS users"),
             ext=".sas", code=s),
    ]
    if python is not None:
        cards.append(dict(id="python", label="Python", sub="pandas + zeal.tlg", note="The code Zeal runs: the same blocks, in Python",
                          ext=".py", code=python))
    return {"native": native, "legacy": legacy, "cards": cards}
