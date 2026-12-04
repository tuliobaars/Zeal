# SPDX-License-Identifier: MIT
"""Block graphs and R code, both ways, as Gen 4's R did it: for the 139
templates, R's code becomes R's graph and R's graph R's code, byte for byte."""
import pytest

from zeal.r.graph import compile_r, graph_deps, graph_from_code, topo_order
from zeal.tlg import library
from golden_util import IDS, gold


@pytest.mark.parametrize("tid", IDS)
def test_code_to_graph(tid):
    g = gold()[tid]
    mine = graph_from_code(g["code"])
    assert mine["nodes"] == g["graph"]["nodes"]
    assert mine["result"] == g["graph"].get("result")


@pytest.mark.parametrize("tid", IDS)
def test_graph_to_code(tid):
    g = gold()[tid]
    assert compile_r(g["graph"], registry=library.registry_by_fn())["code"] == g["code"]


def test_library_holds_every_template():
    ts = library.templates()
    assert len(ts) == 139 and len({t["id"] for t in ts}) == 139
    assert {t["type"] for t in ts} == {"Table", "Listing", "Graph"}
    for t in ts:
        assert t["graph"] == gold()[t["id"]]["graph"]


def test_dependencies_and_order():
    g = gold()["AET02"]["graph"]
    deps = graph_deps(g)
    nodes = {n["id"]: n for n in g["nodes"]}
    order, cycle = topo_order(nodes, deps)
    assert not cycle and set(order) == set(nodes)
    pos = {i: k for k, i in enumerate(order)}
    for i, d in deps.items():
        for up in [d["input"]] + d["refs"] + d["implicit"]:
            if up:
                assert pos[up] < pos[i]


def test_comments_become_notes_and_back():
    code = "# The safety population\nadsl <- ADSL %>% filter(SAFFL == \"Y\")\n"
    g = graph_from_code(code)
    assert g["nodes"][1]["note"] == "The safety population"
    assert compile_r(g)["code"] == "# The safety population\nadsl <- ADSL %>% filter(SAFFL == \"Y\")"
