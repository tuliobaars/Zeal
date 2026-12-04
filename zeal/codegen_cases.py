# SPDX-License-Identifier: MIT
"""Graphs whose Python code both writers must agree on, byte for byte:
zeal.graph.to_python() and zeal_standin.js compilePython()
(tests/js/offline.spec.js). The pipelines, and variants that exercise every
branch of the writers."""
import copy

from . import graph, pipelines


def _node(g, fn, k=0):
    return [n for n in g["nodes"] if n.get("fn") == fn][k]


def cases() -> list[dict]:
    out = []

    def add(name, g):
        out.append({"name": name, "graph": g, "code": graph.to_python(g)})

    add("adsl", pipelines.adsl_graph())
    add("adae", pipelines.adae_graph())
    add("study", pipelines.study_graph())
    add("blank_adsl", pipelines.blank_graph("ADSL"))
    add("blank_adae", pipelines.blank_graph("ADAE"))
    add("numbers", pipelines.adsl_graph(age_cutoffs=[18.5, 45, 1e-7, 1500.0, 2.5e16, -0.25], death_days=30.0))
    add("strings", pipelines.adsl_graph(regions={"USA": 'North "America"', "GBR": "Europe \\ UK", "JPN": "アジア", "BRA": "Sul\tAmérica",
                                               "CHN": "é ≥ <45 — ü", "CAN": "a`b", "CHE": "", "PAK": "line\nbreak"}))
    g = pipelines.adsl_graph()
    # floats as written on the wire: Python's repr() of each, in both writers
    _node(g, "adam.derive_age_group")["args"][0]["value"] = "c(65.0, 1e3, 2.5e16, -0.0, 1e21, 0.0001, 1e-05, 123456789.123, 2L, .5)"
    _node(g, "adam.derive_death")["args"][-1]["value"] = "30.0"
    add("float_literals", g)
    g = pipelines.adsl_graph()
    _node(g, "adam.derive_region")["off"] = True
    _node(g, "adam.merge_supp")["off"] = True
    add("skipped", g)
    g = pipelines.adsl_graph()
    _node(g, "adam.derive_age_group")["args"][0]["value"] = "seq(40, 70, by = 10)"
    _node(g, "adam.derive_trt_dates")["args"][0] = {"name": "ex", "ref": None}
    add("r_code_and_unwired", g)
    g = pipelines.adsl_graph()
    dm = _node(g, "adam.adsl_from_dm")
    g["nodes"].append({"id": "n90", "type": "call", "fn": "filter", "args": [{"name": "", "value": 'SAFFL == "Y"'}],
                       "input": _node(g, "adam.finalize")["id"], "op": "%>%", "order": 90})
    g["nodes"].append({"id": "n91", "type": "expr", "code": "x <- 1\ny <- 2", "order": 91})
    g["nodes"].append({"id": "n92", "type": "call", "fn": "adam.derive_trt_vars", "args": [], "input": dm["id"], "op": "%>%", "order": 92})
    add("r_blocks_branch_and_expr", g)
    g = pipelines.adsl_graph()
    # a block reading the middle of a stack: a snapshot variable
    mid = _node(g, "adam.derive_trt_vars")["id"]
    g["nodes"].append({"id": "n93", "type": "call", "fn": "adam.derive_age_group", "args": [{"name": "cutoffs", "value": "65"}],
                       "input": None, "op": "%>%", "order": 93, "name": "older"})
    g["nodes"][-1]["args"].insert(0, {"name": "data", "ref": mid})
    add("mid_stack_ref", g)
    g = copy.deepcopy(pipelines.study_graph())
    _node(g, "adam.derive_smq")["args"] = [{"name": "", "value": '"SMQ03"'}, {"name": "", "value": '"A name"'},
                                           {"name": "scope", "value": '"NARROW"'}, {"name": "", "value": 'c(x = "RASH", y = "COUGH")'}]
    add("positional_and_named_vectors", g)
    g = pipelines.adsl_graph()
    g["title"] = None
    for n in g["nodes"]:
        n.pop("order", None)
        n.pop("note", None)
    add("no_title_no_order", g)
    return out
