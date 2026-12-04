# SPDX-License-Identifier: MIT
"""Zeal's ADaM blocks as R and SAS (zeal.codegen.adam_code): every block is
translated, the R is valid R (Zeal's R parser reads it), the SAS steps are
closed, and the code deck of an ADaM pipeline carries R v1, R v2.0 (with the
ARD of the derived variables), SAS and Python."""
import re

import pytest

from zeal import graph, pipelines
from zeal.codegen import adam_code, deck
from zeal.r import parse
from zeal.registry import zeal_blocks


@pytest.mark.parametrize("g", [pipelines.adsl_graph(), pipelines.adae_graph(), pipelines.study_graph(),
                               pipelines.adsl_graph(age_cutoffs=[65, 75]), pipelines.adlb_graph(), pipelines.lab_study_graph()],
                         ids=["adsl", "adae", "study", "adsl65", "adlb", "lab_study"])
def test_pipelines_as_r_and_sas(g):
    r = adam_code.r_code(g)
    parse(r)  # valid R
    s = adam_code.sas_code(g)
    assert s.count("data ") + s.count("proc ") > 5
    assert len(re.findall(r"\bdata [\w.]+(\(|;)", s)) == s.count("\nrun;") + s.count(" run;") - s.count("proc sort") - s.count("proc transpose")
    calls = [n for n in g["nodes"] if n.get("type") == "call"]
    assert r.count("\n# ") >= len(calls)  # each block, with its note
    assert s.count("\n/* ") >= len(calls)


def test_every_block_is_translated():
    for fn in zeal_blocks():
        r, _ = adam_code.r_block(fn, {}, "x", {})
        assert "{out} <-" in r
        assert adam_code.sas_block(fn, {}, "x", {}, "y").rstrip().endswith(("run;", "quit;"))


def test_the_rules_follow_the_arguments():
    g = pipelines.adsl_graph(age_cutoffs=[65, 75])
    r = adam_code.r_code(g)
    assert 'labels = c("<65", "65-<75", ">=75")' in r
    s = adam_code.sas_code(g)
    assert 'else if AGE < 75 then AGEGR1 = "65-<75";' in s


def test_the_deck_of_an_adam_pipeline():
    g = pipelines.study_graph()
    res = graph.run(g, __import__("zeal.fixtures", fromlist=["x"]).read_sdtm(__import__("zeal.paths", fromlist=["x"]).FIXTURES))
    d = deck.deck(g, status=res.status, python=res.status["code_python"])
    ids = [c["id"] for c in d["cards"]]
    assert ids == ["r1", "r2", "sas", "python"]
    r2 = d["cards"][1]["code"]
    assert "ard_stack(" in r2 and "ard_tabulate(variables = c(" in r2
    parse(r2)
    assert res.status["code"].startswith("# Zeal:") and "library(dplyr)" in res.status["code"]
    assert "data adsl;" in res.status["code_sas"]


def test_mixed_graph_zeal_then_r_blocks():
    g = pipelines.adsl_graph()
    end = g["nodes"][-1]["id"]
    g["nodes"].append({"id": "nx", "type": "call", "fn": "count", "args": [{"name": "", "value": "ARM"}], "input": end,
                       "op": "%>%", "order": 99, "name": "arms"})
    r = graph.code_r(g)
    assert "# The R blocks, on the datasets above" in r and "arms <- adsl %>% count(ARM)" in r
    parse(r)
    assert "z.count(adsl, \"ARM\")" in graph.code_of(g)
