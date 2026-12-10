# SPDX-License-Identifier: MIT
"""Tests for the Zeal block graph, compiler, runner, and golden ADaM derivations."""
from __future__ import annotations

import datetime as dt

import pytest

from zeal_sdtm import adam, blocks, compiler, graph, runner


def _node(g, fn):
    return next(n for n in g["nodes"] if n.get("fn") == fn)


def test_adsl_and_study_pipelines_succeed(run_adsl, run_study):
    st = run_adsl.status["nodes"]
    assert all(s["state"] == "ok" for s in st.values()), st
    fin_id = _node(graph.adsl_graph(), "adam.finalize")["id"]
    assert run_adsl.status["result"] == fin_id
    r = st[fin_id]
    assert (r["rows"], r["cols"], r["var"]) == (400, 54, "adsl")

    st_study = run_study.status["nodes"]
    assert all(s["state"] == "ok" for s in st_study.values()), st_study
    assert run_study.result.nrows == 1024
    assert run_study.result.ncols == 68


def test_golden_adsl_subject_rules(run_adsl):
    adsl = run_adsl.result
    by_id = {r["USUBJID"]: r for r in adsl.rows()}

    assert by_id["ZEAL-001-101-0001"]["AGEGR1"] == ">=45"
    assert by_id["ZEAL-001-101-0002"]["AGEGR1"] == "<45"

    s3 = by_id["ZEAL-001-101-0003"]
    assert s3["ITTFL"] == "Y" and s3["SAFFL"] == "N" and s3["TRTSDTM"] is None and s3["TRT01A"] is None

    s5 = by_id["ZEAL-001-101-0005"]
    assert s5["TRTSDTM"] == dt.datetime(2023, 6, 12, 9, 30, 0)
    assert s5["TRTSTMF"] is None
    assert s5["TRTETMF"] == "H"

    s6 = by_id["ZEAL-001-101-0006"]
    assert s6["DTHCAT"] == "ADVERSE EVENT" and s6["DTHCAUS"] == "MYOCARDIAL INFARCTION"

    s7 = by_id["ZEAL-001-101-0007"]
    assert s7["DTHCAT"] == "PROGRESSIVE DISEASE"

    s8 = by_id["ZEAL-001-101-0008"]
    assert s8["DTHDT"] == dt.date(2025, 4, 1) and s8["DTHDTF"] == "D"

    s9 = by_id["ZEAL-001-101-0009"]
    assert s9["HEIGHTBL"] is None and s9["BMIBL"] is None and s9["WEIGHTBL"] is not None

    s11 = by_id["ZEAL-001-101-0011"]
    assert s11["EOSSTT"] == "ONGOING"

    s12 = by_id["ZEAL-001-101-0012"]
    assert s12["EOSSTT"] == "DISCONTINUED" and s12["DCSREAS"] == "ADVERSE EVENT"


def test_compiled_python_matches_runner_for_adsl_and_study(sdtm_data, run_adsl, run_study):
    for res, varname in ((run_adsl, "adsl"), (run_study, "adae")):
        code = res.status["code_python"]
        assert "from zeal_sdtm import adam" in code
        assert "\nadam = " not in code
        env = dict(sdtm_data)
        exec(compile(code, "<zeal_sdtm>", "exec"), env)
        assert env[varname].equals(res.result)


def test_parameters_reach_blocks(sdtm_data):
    res = runner.run(graph.adsl_graph(age_cutoffs=[45, 65], death_days=60), sdtm_data)
    a = res.result
    assert set(a["AGEGR1"]) == {"<45", "45-<65", ">=65"}
    assert {v for v in a["LDDTHGR1"] if v is not None} <= {"<=60", ">60"}


def test_wrong_order_unwired_missing_var_and_r_code_errors(sdtm_data):
    # Wrong order
    g = graph.adsl_graph()
    flags, dates = _node(g, "adam.derive_pop_flags"), _node(g, "adam.derive_trt_dates")
    flags_in, dates_in = flags["input"], dates["input"]
    flags["input"], dates["input"] = dates_in, flags["id"]
    below = next(n for n in g["nodes"] if n.get("input") == flags["id"] and n is not dates)
    below["input"] = dates["id"]
    st = runner.run(g, sdtm_data).status["nodes"]
    assert st[flags["id"]]["state"] == "error" and "TRTSDT" in st[flags["id"]]["error"]
    assert st[_node(g, "adam.finalize")["id"]]["state"] == "blocked"

    # Unwired socket
    g2 = graph.adsl_graph()
    _node(g2, "adam.derive_trt_dates")["args"][0] = {"name": "ex", "ref": None}
    st2 = runner.run(g2, sdtm_data).status["nodes"]
    assert "not connected" in st2[_node(g2, "adam.derive_trt_dates")["id"]]["error"]

    # Missing SDTM variable
    bad_sdtm = dict(sdtm_data, EX=sdtm_data["EX"].drop(["EXDOSE"]))
    st3 = runner.run(graph.adsl_graph(), bad_sdtm).status["nodes"]
    assert st3[_node(graph.adsl_graph(), "adam.derive_trt_dates")["id"]]["error"] == "EX is missing variables: EXDOSE"

    # Non-literal R expression in argument
    g4 = graph.adsl_graph()
    _node(g4, "adam.derive_age_group")["args"][0]["value"] = "seq(40, 70, by = 10)"
    st4 = runner.run(g4, sdtm_data).status["nodes"]
    assert "is R code" in st4[_node(g4, "adam.derive_age_group")["id"]]["error"]


def test_skipped_block_and_cycle_detection(sdtm_data):
    g = graph.adsl_graph()
    _node(g, "adam.derive_region")["off"] = True
    st = runner.run(g, sdtm_data).status["nodes"]
    assert st[_node(g, "adam.derive_region")["id"]]["state"] == "ok"
    assert "REGION1" in st[_node(g, "adam.finalize")["id"]]["error"]

    g_cyc = graph.adsl_graph()
    a, b = _node(g_cyc, "adam.derive_age_group"), _node(g_cyc, "adam.derive_region")
    a["input"] = b["id"]
    issues = graph.validate_graph(g_cyc)
    assert any("cycle" in i for i in issues)
    st_cyc = runner.run(g_cyc, sdtm_data).status["nodes"]
    assert "loop" in st_cyc[a["id"]]["error"] and "loop" in st_cyc[b["id"]]["error"]


def test_runner_catches_block_contract_breaches(sdtm_data):
    blk = blocks.all_blocks()["adam.derive_region"]
    orig = blk.impl
    try:
        blk.impl = lambda data, mapping=None: orig(data, mapping).assign(EXTRA=1)
        st = runner.run(graph.adsl_graph(), sdtm_data).status["nodes"]
        assert "does not declare: EXTRA" in st[_node(graph.adsl_graph(), "adam.derive_region")["id"]]["error"]

        blk.impl = lambda data, mapping=None: orig(data, mapping).assign(SEX="X")
        st = runner.run(graph.adsl_graph(), sdtm_data).status["nodes"]
        assert "changed SEX" in st[_node(graph.adsl_graph(), "adam.derive_region")["id"]]["error"]

        blk.impl = lambda data, mapping=None: orig(data, mapping).filter_indices(range(data.nrows - 1))
        st = runner.run(graph.adsl_graph(), sdtm_data).status["nodes"]
        assert "changed the number of rows" in st[_node(graph.adsl_graph(), "adam.derive_region")["id"]]["error"]
    finally:
        blk.impl = orig


def test_runner_caching_and_block_info(raw_edc):
    cache = {}
    g = graph.sdtm_study_graph()
    r1 = runner.run(g, raw_edc, cache=cache, data_version="v1")
    r2 = runner.run(g, raw_edc, cache=cache, data_version="v1")
    assert all(v.get("cached") is True for v in r2.status["nodes"].values())
    info = runner.block_info(g, r1)
    dm_map_id = _node(g, "sdtm.dm_from_raw")["id"]
    assert info[dm_map_id]["rows_in"] == raw_edc["RAW_DM"].nrows
    assert any(a["name"] == "USUBJID" for a in info[dm_map_id]["adds"])
