# SPDX-License-Identifier: MIT
"""The runtime: runs graphs as run() does, enforces each block's
contract, and writes Python code that gives the same values."""
import copy

import pandas as pd
import pytest

from zeal import adam, graph, pipelines, registry, rlit, r_build


def node(g, fn):
    return next(n for n in g["nodes"] if n.get("fn") == fn)


def test_every_block_ok(run_adsl):
    st = run_adsl.status["nodes"]
    assert all(s["state"] == "ok" for s in st.values()), st
    assert run_adsl.status["result"] == node(pipelines.adsl_graph(), "adam.finalize")["id"]
    r = st[run_adsl.status["result"]]
    assert (r["rows"], r["cols"], r["var"]) == (400, 54, "adsl")


def test_status_rows_go_420_to_400(run_adsl):
    g = pipelines.adsl_graph()
    st = run_adsl.status["nodes"]
    assert st[node(g, "adam.adsl_from_dm")["input"]]["rows"] == 420
    assert st[node(g, "adam.adsl_from_dm")["id"]]["rows"] == 400


def test_schema_labels_and_types(run_adsl):
    sch = run_adsl.status["schemas"][run_adsl.status["nodes"][run_adsl.status["result"]]["schema"]]
    by = {c["n"]: c for c in sch}
    assert by["AGE"]["t"] == "int" and by["AGE"]["l"] == "Age" and by["AGE"]["r"][0] >= 20
    assert by["TRTSDT"]["t"] == "date" and by["TRTSDTM"]["t"] == "dttm"
    assert by["SAFFL"]["t"] == "chr" and by["SAFFL"]["v"] == ["N", "Y"]
    assert by["BMIBL"]["t"] == "num"


def test_generated_python_gives_the_same_adsl(sdtm, run_adsl):
    code = run_adsl.status["code_python"]
    assert "from zeal import adam" in code and "needs R" not in code
    env = dict(sdtm)
    exec(compile(code, "<zeal>", "exec"), env)
    pd.testing.assert_frame_equal(env["adsl"], run_adsl.result)


def test_generated_python_gives_the_same_study(sdtm, run_study):
    code = run_study.status["code_python"]
    env = dict(sdtm)
    exec(compile(code, "<zeal>", "exec"), env)
    pd.testing.assert_frame_equal(env["adae"], run_study.result)
    # a variable named like the module would hide it: never
    assert "\nadam = " not in code


def test_parameters_reach_the_blocks(sdtm):
    res = graph.run(pipelines.adsl_graph(age_cutoffs=[45, 65], death_days=60), sdtm)
    a = res.result
    assert set(a["AGEGR1"]) == {"<45", "45-<65", ">=65"}
    assert set(a["LDDTHGR1"].dropna()) <= {"<=60", ">60"}


def test_wrong_order_is_reported_on_the_block(sdtm):
    g = pipelines.adsl_graph()
    flags, dates = node(g, "adam.derive_pop_flags"), node(g, "adam.derive_trt_dates")
    # swap: population flags before treatment dates
    flags_in, dates_in = flags["input"], dates["input"]
    flags["input"], dates["input"] = dates_in, flags["id"]
    below = next(n for n in g["nodes"] if n.get("input") == flags["id"] and n is not dates)
    below["input"] = dates["id"]
    st = graph.run(g, sdtm).status["nodes"]
    assert st[flags["id"]]["state"] == "error"
    assert "TRTSDT" in st[flags["id"]]["error"] and "add the block" in st[flags["id"]]["error"]
    assert st[node(g, "adam.finalize")["id"]]["state"] == "blocked"


def test_unwired_socket_and_missing_dataset(sdtm):
    g = pipelines.adsl_graph()
    node(g, "adam.derive_trt_dates")["args"][0] = {"name": "ex", "ref": None}
    st = graph.run(g, sdtm).status["nodes"]
    assert "not connected" in st[node(g, "adam.derive_trt_dates")["id"]]["error"]
    no_ex = {k: v for k, v in sdtm.items() if k != "EX"}
    st = graph.run(pipelines.adsl_graph(), no_ex).status["nodes"]
    ex_id = next(n["id"] for n in pipelines.adsl_graph()["nodes"] if n.get("dataset") == "EX")
    assert st[ex_id] == {"state": "error", "error": "The dataset EX is not available in this app."}
    assert st[node(g, "adam.derive_trt_dates")["id"]]["state"] == "blocked"


def test_sdtm_without_a_variable(sdtm):
    bad = dict(sdtm, EX=sdtm["EX"].drop(columns=["EXDOSE"]))
    st = graph.run(pipelines.adsl_graph(), bad).status["nodes"]
    assert st[node(pipelines.adsl_graph(), "adam.derive_trt_dates")["id"]]["error"] == "EX is missing variables: EXDOSE"


def test_r_code_in_an_argument_is_not_guessed(sdtm):
    g = pipelines.adsl_graph()
    node(g, "adam.derive_age_group")["args"][0]["value"] = "seq(40, 70, by = 10)"
    st = graph.run(g, sdtm).status["nodes"]
    assert "is R code" in st[node(g, "adam.derive_age_group")["id"]]["error"]


def test_a_skipped_block_passes_its_input(sdtm):
    g = pipelines.adsl_graph()
    node(g, "adam.derive_region")["off"] = True
    st = graph.run(g, sdtm).status["nodes"]
    assert st[node(g, "adam.derive_region")["id"]]["state"] == "ok"
    assert "REGION1" in st[node(g, "adam.finalize")["id"]]["error"]  # the spec still wants it


def test_contract_breaches_are_caught(sdtm, monkeypatch):
    blocks = registry.zeal_blocks()
    b = blocks["adam.derive_region"]
    original = b.impl
    try:
        b.impl = lambda data, mapping=None: original(data, mapping).assign(EXTRA=1)
        st = graph.run(pipelines.adsl_graph(), sdtm).status["nodes"]
        assert "does not declare: EXTRA" in st[node(pipelines.adsl_graph(), "adam.derive_region")["id"]]["error"]
        b.impl = lambda data, mapping=None: original(data, mapping).assign(SEX="X")
        st = graph.run(pipelines.adsl_graph(), sdtm).status["nodes"]
        assert "changed SEX" in st[node(pipelines.adsl_graph(), "adam.derive_region")["id"]]["error"]
        b.impl = lambda data, mapping=None: original(data, mapping).iloc[:-1]
        st = graph.run(pipelines.adsl_graph(), sdtm).status["nodes"]
        assert "changed the number of rows" in st[node(pipelines.adsl_graph(), "adam.derive_region")["id"]]["error"]
    finally:
        b.impl = original


def test_finalize_checks_codelists(sdtm):
    res = graph.run(pipelines.adsl_graph(), sdtm)
    pre = res.values[node(pipelines.adsl_graph(), "adam.derive_region")["id"]].copy()
    pre.loc[0, "SAFFL"] = "y"
    with pytest.raises(adam.BlockError, match="SAFFL has values outside its codelist: y"):
        adam.finalize(pre)


def test_cycle_is_reported(sdtm):
    g = pipelines.adsl_graph()
    a, b = node(g, "adam.derive_age_group"), node(g, "adam.derive_region")
    a["input"] = b["id"]
    st = graph.run(g, sdtm).status["nodes"]
    assert "loop" in st[a["id"]]["error"] and "loop" in st[b["id"]]["error"]


def test_r_templates_run_without_guessing():
    """Every TLG template through Zeal's runtime without data: nothing is run by
    guesswork (a dataset that is not there is an error, every block below it
    waits; only blocks that need no data, e.g. basic_table(), are ok)."""
    from zeal.tlg import library

    for t in library.templates():
        g = t["graph"]
        st = graph.run(g, {}).status["nodes"]
        nodes = graph.nodes_by_id(g)
        for i, s in st.items():
            if nodes[i]["type"] == "dataset":
                assert s["state"] == "error" and "not available" in s["error"]
            elif any(nodes[d]["type"] == "dataset" for d in graph.deps(nodes[i])):
                assert s["state"] == "blocked"
        assert not any(s["state"] == "missing" for s in st.values())


@pytest.mark.r_contract
def test_what_porting_the_catalog_involves():
    """needs_r() over the 139 templates: the blocks Zeal runs with its R
    interpreter (zeal.tlg) rather than as Python ADaM blocks, by function.
    Pinned so the report's table stays true."""
    from collections import Counter
    p = r_build.payload()["canvas"]["templates"]
    fns, kinds, templates = Counter(), Counter(), 0
    for t in p.values():
        todo = graph.needs_r(t["graph"])
        templates += bool(todo)
        for x in todo:
            kinds[x["what"]] += 1
            if x["what"] == "no-implementation":
                fns[x["fn"]] += 1
    assert templates == 139
    assert kinds["no-implementation"] == 1551 and kinds["r-code"] == 110
    assert [f for f, _ in fns.most_common(3)] == ["filter", "df_explicit_na", "mutate"]
    assert graph.needs_r(pipelines.adsl_graph()) == []
    assert graph.needs_r(pipelines.study_graph()) == []


def test_match_args_like_r():
    m = graph.match_args({"input": "n1", "args": [{"name": "", "value": "1"}, {"name": "b", "value": "2"}]}, ["data", "a", "b"])
    assert m["a"]["value"] == "1" and m["b"]["value"] == "2"
    with pytest.raises(ValueError):
        graph.match_args({"args": [{"name": "", "value": "1"}] * 3}, ["a", "b"])
