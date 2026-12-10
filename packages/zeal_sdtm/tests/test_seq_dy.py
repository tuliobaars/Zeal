# SPDX-License-Identifier: MIT
"""The --SEQ and --DY derivation steps (sdtm.derive_seq / sdtm.derive_dy) and ADaM date imputation
(adam.derive_dtm): numbering, study-day boundaries, the lanes that use them, and R / SAS parity."""
from __future__ import annotations

import csv
import datetime as dt

import pytest

from zeal_sdtm import adam, blocks, compiler, graph, iso8601, runner, sdtm
from zeal_sdtm.codegen import to_r, to_sas
from zeal_sdtm.codegen.rrun import r_engine
from zeal_sdtm.codegen.saslint import lint_sas
from zeal_sdtm.codegen.verify import verify_r
from zeal_sdtm.graph import GraphBuilder, Ref
from zeal_sdtm.sdtm_derive import DY_VARS, SEQ_KEYS, derive_dy, derive_seq, dtc_of, sequence_numbers
from zeal_sdtm.table import Table

BLOCKS = blocks.all_blocks()
needs_r = pytest.mark.skipif(r_engine() is None, reason="no R engine: install R, or Node.js with `npm install webr`")


def _collect(fn, *args, **kwargs):
    tok, sink = adam.collecting()
    try:
        return fn(*args, **kwargs), sink
    finally:
        adam.stop_collecting(tok)


def _ae(rows):
    cols = ["STUDYID", "USUBJID", "AESEQ", "AEDECOD", "AESTDTC", "AEENDTC", "AESTDY", "AEENDY"]
    return Table.from_records([dict(zip(cols, ["S1", *r])) for r in rows], cols, dataset="AE")


DM = Table.from_records([
    {"STUDYID": "S1", "USUBJID": "S1-001", "RFSTDTC": "2025-03-05"},
    {"STUDYID": "S1", "USUBJID": "S1-002", "RFSTDTC": "2025-03-05T09:00"},
    {"STUDYID": "S1", "USUBJID": "S1-003", "RFSTDTC": None},          # screen failure: no reference start
    {"STUDYID": "S1", "USUBJID": "S1-004", "RFSTDTC": "2025-03"},     # partial reference start
], dataset="DM")


# ---- --SEQ -------------------------------------------------------------------------------------

def test_seq_numbers_within_subject_by_keys_without_reordering():
    ae = _ae([
        ("S1-002", None, "NAUSEA", "2025-03-07", None, None, None),
        ("S1-001", None, "HEADACHE", "2025-03-09", None, None, None),
        ("S1-001", None, "FATIGUE", "2025-03-06", None, None, None),
        ("S1-002", None, "COUGH", "2025-03-01", None, None, None),
        ("S1-001", None, "ANXIETY", "2025-03-09", None, None, None),
    ])
    out = derive_seq(ae, seq="AESEQ", by=["AESTDTC", "AEDECOD"])
    assert out["AESEQ"] == [2, 3, 1, 1, 2]
    assert out.columns == ae.columns                         # filled in place, no new column
    assert out["USUBJID"] == ae["USUBJID"]                   # rows are not reordered
    assert ae["AESEQ"] == [None] * 5                         # the input is not modified


def test_seq_missing_keys_sort_last_and_ties_keep_record_order():
    ae = _ae([
        ("S1-001", None, "B", None, None, None, None),
        ("S1-001", None, "A", "2025-03-06", None, None, None),
        ("S1-001", None, "C", "2025-03-06", None, None, None),
        ("S1-001", None, "C", "2025-03-06", None, None, None),   # exact tie: record order
        ("S1-001", None, None, "2025-03-06", None, None, None),  # missing decod after C
        ("S1-001", None, "A", None, None, None, None),
    ])
    assert derive_seq(ae, "AESEQ", ["AESTDTC", "AEDECOD"])["AESEQ"] == [6, 1, 2, 3, 4, 5]
    assert sequence_numbers(ae, []) == [1, 2, 3, 4, 5, 6]     # no keys: record order
    assert derive_seq(ae, "AESEQ", "AEDECOD")["AESEQ"] == [3, 1, 4, 5, 6, 2]  # one key as a string


def test_seq_is_per_study_and_subject():
    ae = _ae([("S1-001", None, "A", "2025-03-06", None, None, None)] * 2)
    ae["STUDYID"] = ["S1", "S2"]
    assert derive_seq(ae, "AESEQ", ["AESTDTC"])["AESEQ"] == [1, 1]


def test_seq_adds_the_variable_when_absent_and_checks_names():
    t = Table.from_records([{"STUDYID": "S", "USUBJID": "U", "CMTRT": "X"}])
    assert derive_seq(t, "CMSEQ", ["CMTRT"])["CMSEQ"] == [1]
    with pytest.raises(adam.BlockError, match="not a sequence variable"):
        derive_seq(t, "SEQ", ["CMTRT"])
    with pytest.raises(adam.BlockError, match="not a sequence variable"):
        derive_seq(t, "cmseq", ["CMTRT"])
    with pytest.raises(adam.BlockError, match="no column CMSTDTC to sort by"):
        derive_seq(t, "CMSEQ", ["CMSTDTC"])


def test_seq_matches_the_mapping_of_every_domain(raw_edc):
    mapped = sdtm.map_raw_to_sdtm(raw_edc)
    for dom, keys in SEQ_KEYS.items():
        t = mapped[dom]
        blank = t.copy()
        blank[f"{dom}SEQ"] = [None] * t.nrows
        assert derive_seq(blank, f"{dom}SEQ", keys)[f"{dom}SEQ"] == t[f"{dom}SEQ"], dom
        assert all(isinstance(v, int) and v >= 1 for v in t[f"{dom}SEQ"])
        assert not t.duplicated(["USUBJID", f"{dom}SEQ"]).count(True)


# ---- --DY --------------------------------------------------------------------------------------

def test_dy_boundaries_partials_and_subjects_without_a_reference():
    ae = _ae([
        ("S1-001", 1, "A", "2025-03-05", "2025-03-04", None, None),      # Day 1 and Day -1
        ("S1-001", 2, "B", "2025-02-26", "2025-03-06T23:00", None, None),  # Day -7, Day 2
        ("S1-002", 1, "C", "2025-03-05T08:00", "2025-03", None, None),   # time before the reference time: still Day 1
        ("S1-003", 1, "D", "2025-03-05", None, None, None),             # no RFSTDTC
        ("S1-004", 1, "E", "2025-03-05", "2025-03-10", None, None),      # partial RFSTDTC
    ])
    out, sink = _collect(derive_dy, ae, DM, ["AESTDY", "AEENDY"])
    assert out["AESTDY"] == [1, -7, 1, None, None]
    assert out["AEENDY"] == [-1, 2, None, None, None]
    assert 0 not in out["AESTDY"] + out["AEENDY"]
    assert out.columns == ae.columns and not sink


def test_dy_unknown_subjects_warn_and_dm_duplicates_fail():
    ae = _ae([("S1-999", 1, "A", "2025-03-05", None, None, None), ("S1-001", 1, "A", "2025-03-06", None, None, None)])
    out, sink = _collect(derive_dy, ae, DM, "AESTDY")
    assert out["AESTDY"] == [None, 2]
    assert any("1 subject(s) not in DM get no study day: S1-999" in str(w) for w in sink)
    dup = Table.from_records(DM.rows() + [DM.row(0)], DM.columns)
    with pytest.raises(adam.BlockError, match="DM has more than one record for S1-001"):
        derive_dy(ae, dup, ["AESTDY"])


def test_dy_names_and_sources():
    assert dtc_of("AESTDY") == "AESTDTC" and dtc_of("LBDY") == "LBDTC" and dtc_of("EXENDY") == "EXENDTC"
    for bad in ("AESTDTC", "DY", "aedy", "AESTARTDY"):
        with pytest.raises(adam.BlockError, match="not a study-day variable"):
            dtc_of(bad)
    lb = Table.from_records([{"STUDYID": "S1", "USUBJID": "S1-001", "LBDTC": "2025-03-04"}])
    assert derive_dy(lb, DM, "LBDY")["LBDY"] == [-1]
    with pytest.raises(adam.BlockError, match="no column VSDTC to take the study day from"):
        derive_dy(lb, DM, ["VSDY"])


def test_dy_matches_the_mapping_of_every_domain(raw_edc):
    mapped = sdtm.map_raw_to_sdtm(raw_edc)
    ref = dict(zip(mapped["DM"]["USUBJID"], mapped["DM"]["RFSTDTC"]))
    for dom, names in DY_VARS.items():
        t = mapped[dom]
        for var in names:
            expected = [iso8601.study_day(d, ref.get(u)) for d, u in zip(t[dtc_of(var)], t["USUBJID"])]
            assert t[var] == expected, (dom, var)
            assert 0 not in t[var]
        assert any(v is not None and v < 0 for var in names for v in t[var]) or dom == "EX"


# ---- mapping blocks leave placeholders; lanes add the steps ------------------------------------

@pytest.mark.parametrize("dom,fn", [("AE", "ae_from_raw"), ("EX", "ex_from_raw"), ("LB", "lb_from_raw")])
def test_mapping_blocks_leave_seq_and_dy_to_the_steps(raw_edc, dom, fn):
    dm = sdtm.dm_from_raw(raw_edc["RAW_DM"])
    raw = raw_edc[f"RAW_{dom}"]
    out = getattr(sdtm, fn)(raw, dm=dm)
    for var in [f"{dom}SEQ", *DY_VARS[dom]]:
        assert var in out.columns and set(out[var]) == {None}, var
    with pytest.raises(adam.BlockError, match=rf"{dom}SEQ is missing for \d+ record\(s\) \(add the Sequence numbers step, sdtm.derive_seq\)"):
        getattr(sdtm, f"validate_{dom.lower()}")(out)
    done = derive_seq(derive_dy(out, dm, DY_VARS[dom]), f"{dom}SEQ", SEQ_KEYS[dom])
    assert getattr(sdtm, f"validate_{dom.lower()}")(done).equals(sdtm.map_raw_to_sdtm(raw_edc)[dom])


@pytest.mark.parametrize("make,dom", [(graph.sdtm_ae_graph, "AE"), (graph.sdtm_ex_graph, "EX"), (graph.sdtm_lb_graph, "LB")])
def test_lanes_run_dy_then_seq_before_validation(raw_edc, make, dom):
    g = make()
    fns = [n.get("fn") for n in g["nodes"] if n["type"] == "call"]
    i = fns.index("sdtm.derive_dy")
    assert fns[i - 1] == f"sdtm.{dom.lower()}_from_raw" and fns[i + 1] == "sdtm.derive_seq"
    assert fns[i + 2] == f"sdtm.validate_{dom.lower()}"
    mapped = sdtm.map_raw_to_sdtm(raw_edc)
    res = runner.run(g, {**raw_edc, "DM": mapped["DM"]})
    assert all(s["state"] == "ok" for s in res.status["nodes"].values()), res.status["nodes"]
    assert res.result.equals(mapped[dom])
    code = compiler.to_python(g)
    assert "sdtm.derive_dy(" in code and "sdtm.derive_seq(" in code


def test_study_graph_and_full_graph_include_the_steps():
    for make in (graph.sdtm_study_graph, graph.sdtm_full_graph, graph.raw_study_graph):
        fns = [n.get("fn") for n in make()["nodes"]]
        assert fns.count("sdtm.derive_seq") >= 1 and fns.count("sdtm.derive_dy") >= 1, make.__name__


def test_block_metadata():
    seq, dy, dtm = (BLOCKS[k].spec for k in ("sdtm.derive_seq", "sdtm.derive_dy", "adam.derive_dtm"))
    assert seq["zeal"]["stage"] == "finish" and seq["zeal"]["derives"] == {"arg": "seq"}
    assert dy["zeal"]["stage"] == "timing" and dy["zeal"]["derives"] == {"arg": "dy"}
    assert dy["zeal"]["reads"] == [{"arg": "dm", "domain": "DM", "vars": ["USUBJID", "RFSTDTC"]}]
    assert {"AE", "EX", "LB"} <= set(seq["zeal"]["dataset"]) and {"AE", "EX", "LB"} <= set(dy["zeal"]["dataset"])
    assert dtm["zeal"]["derives"] == {"arg": "prefix", "suffixes": ["DTM", "DTF", "TMF"]}
    assert sdtm.derive_seq is derive_seq and sdtm.derive_dy is derive_dy  # reachable as sdtm.<name>


# ---- adam.derive_dtm ---------------------------------------------------------------------------

def _dates(values, **extra):
    recs = [{"USUBJID": f"U{i}", "AESTDTC": v, **{k: x[i] for k, x in extra.items()}} for i, v in enumerate(values)]
    return Table.from_records(recs)


def test_derive_dtm_imputes_and_flags():
    t = _dates(["2025-03-05T09:30:15", "2025-03-05T09:30", "2025-03-05", "2025-03", "2024-02", "2025", None])
    out = adam.derive_dtm(t, "AESTDTC", "AST", date="last", time="last")
    assert out.columns == t.columns + ["ASTDTM", "ASTDTF", "ASTTMF"]
    assert out["ASTDTM"] == [dt.datetime(2025, 3, 5, 9, 30, 15), dt.datetime(2025, 3, 5, 9, 30, 59),
                             dt.datetime(2025, 3, 5, 23, 59, 59), dt.datetime(2025, 3, 31, 23, 59, 59),
                             dt.datetime(2024, 2, 29, 23, 59, 59), dt.datetime(2025, 12, 31, 23, 59, 59), None]
    assert out["ASTDTF"] == [None, None, None, "D", "D", "M", None]
    assert out["ASTTMF"] == [None, "S", "H", "H", "H", "H", None]
    quiet = adam.derive_dtm(t, "AESTDTC", "AST", flag_seconds=False)
    assert quiet["ASTTMF"][1] is None and quiet["ASTDTM"][1] == dt.datetime(2025, 3, 5, 9, 30)
    none = adam.derive_dtm(t, "AESTDTC", "AST", date="none")
    assert none["ASTDTM"][3:6] == [None, None, None] and none["ASTDTF"][3:6] == [None, None, None]


def test_derive_dtm_bounds_from_variables():
    t = _dates(["2025-03", "2025-03", "2025-04"], TRTSDT=[dt.date(2025, 3, 10), "2025-03-12", dt.date(2025, 3, 10)],
               CUT=[None, "2025-03-20", None])
    out = adam.derive_dtm(t, "AESTDTC", "AST", min_var="TRTSDT")
    assert [d.date() for d in out["ASTDTM"]] == [dt.date(2025, 3, 10), dt.date(2025, 3, 12), dt.date(2025, 4, 1)]
    out = adam.derive_dtm(t, "AESTDTC", "AEN", date="last", max_var="CUT")
    assert [d.date() for d in out["AENDTM"]] == [dt.date(2025, 3, 31), dt.date(2025, 3, 20), dt.date(2025, 4, 30)]


def test_derive_dtm_errors():
    t = _dates(["2025-03"])
    with pytest.raises(adam.BlockError, match="not a variable prefix"):
        adam.derive_dtm(t, "AESTDTC", "ast")
    with pytest.raises(adam.BlockError, match="first, mid or last"):
        adam.derive_dtm(t, "AESTDTC", "AST", date="middle")
    with pytest.raises(adam.BlockError, match="first or last second"):
        adam.derive_dtm(t, "AESTDTC", "AST", time="noon")
    with pytest.raises(adam.BlockError, match="no column TRTSDT"):
        adam.derive_dtm(t, "AESTDTC", "AST", min_var="TRTSDT")
    with pytest.raises(adam.BlockError, match="AESTDTC is not ISO 8601"):
        adam.derive_dtm(_dates(["05MAR2025"]), "AESTDTC", "AST")


# ---- generated R and SAS -------------------------------------------------------------------------

def _derivation_graph():
    g = GraphBuilder("SEQ / DY / DTM", "ZEAL_TEST_DERIVE")
    dm = g.dataset("DM")
    x = g.call("sdtm.derive_dy", g.dataset("AE"), dm=Ref(dm), dy=["AESTDY", "AEENDY"])
    x = g.call("sdtm.derive_seq", x, seq="AESEQ", by=["AESTDTC", "AEDECOD"])
    x = g.call("adam.derive_dtm", x, dtc="AESTDTC", prefix="AST", date="first", time="first", min_var="TRTSDT")
    x = g.call("adam.derive_dtm", x, dtc="AEENDTC", prefix="AEN", date="last", time="last", max_var="CUTDT",
               flag_seconds=False)
    x = g.call("adam.derive_dtm", x, dtc="AESTDTC", prefix="ASM", date="mid", time="first", var="dtm")
    return g.build(x)


EDGE_AE = [
    # USUBJID, AEDECOD, AESTDTC, AEENDTC, TRTSDT, CUTDT
    ("S1-001", "HEADACHE", "2025-03", "2025-03", "2025-03-10", "2025-03-20"),
    ("S1-001", "NAUSEA", "2025-03", "2025-04", "2025-03-10", "2025-03-20"),
    ("S1-001", "ANXIETY", "2025-03-04T10:15", "2025-03-05T08:00:30", "2025-03-10", ""),
    ("S1-001", "", "2025", "2025", "2025-03-10", "2025-12-01"),
    ("S1-002", "COUGH", "2024-02", "2024-02", "", ""),
    ("S1-002", "COUGH", "2025-03-05T09:00", "", "", ""),
    ("S1-002", "FEVER", "", "", "", ""),
    ("S1-003", "RASH", "2025-03-06", "2025-03-07", "", ""),
    ("S1-004", "RASH", "2025-03-06", "2025-03-07", "", ""),
    ("S1-009", "RASH", "2025-03-06", "2025-03-07", "", ""),
]


@pytest.fixture()
def edge_sdtm(tmp_path):
    d = tmp_path / "sdtm"
    d.mkdir()
    with (d / "dm.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["STUDYID", "USUBJID", "RFSTDTC"])
        w.writerows([[r["STUDYID"], r["USUBJID"], r["RFSTDTC"] or ""] for r in DM.rows()])
    with (d / "ae.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["STUDYID", "USUBJID", "AESEQ", "AEDECOD", "AESTDTC", "AEENDTC", "AESTDY", "AEENDY", "TRTSDT", "CUTDT"])
        w.writerows([["S1", u, "", dec, s, e, "", "", t, c] for u, dec, s, e, t, c in EDGE_AE])
    return d


def test_derivation_graph_runs_in_python(edge_sdtm):
    from zeal_sdtm import fixtures

    data = fixtures.read_sdtm_fixtures(edge_sdtm)
    res = runner.run(_derivation_graph(), data)
    assert all(s["state"] == "ok" for s in res.status["nodes"].values()), res.status["nodes"]
    out = res.result
    assert out["AESEQ"] == [2, 3, 4, 1, 1, 2, 3, 1, 1, 1]  # text order: "2025" < "2025-03" < "2025-03-04T10:15"
    assert out["AESTDY"][:3] == [None, None, -1] and out["AESTDY"][5] == 1
    assert [d.date() if d else None for d in out["ASTDTM"][:2]] == [dt.date(2025, 3, 10)] * 2
    assert out["AENDTM"][0] == dt.datetime(2025, 3, 20, 23, 59, 59) and out["AENTMF"][2] is None
    assert out["ASMDTM"][3] == dt.datetime(2025, 6, 30) and out["ASMDTF"][3] == "M"


@needs_r
def test_r_program_reproduces_the_derivations(edge_sdtm):
    report = verify_r(_derivation_graph(), sdtm_dir=edge_sdtm)
    assert report["ok"], report["problems"] or report["log"][-2000:]


@needs_r
@pytest.mark.parametrize("make", [graph.sdtm_ae_graph, graph.sdtm_ex_graph, graph.sdtm_lb_graph])
def test_r_lanes_with_the_steps(make):
    report = verify_r(make())
    assert report["ok"], report["problems"] or report["log"][-2000:]


def test_generated_code_calls_the_steps():
    g = _derivation_graph()
    r = to_r(g)
    for fn in ("sdtm_derive_dy", "sdtm_derive_seq", "adam_derive_dtm", "zl_impute"):
        assert f"{fn} <- function" in r
    assert 'flag_seconds = FALSE' in r
    sas = to_sas(g)
    for mac in ("%macro sdtm_derive_dy", "%macro sdtm_derive_seq", "%macro adam_derive_dtm"):
        assert mac in sas
    assert "%sdtm_derive_seq(" in sas and "%adam_derive_dtm(" in sas
    assert lint_sas(sas) == []
    for make in (graph.sdtm_ae_graph, graph.sdtm_ex_graph, graph.sdtm_lb_graph, graph.sdtm_study_graph):
        assert lint_sas(to_sas(make())) == [], make.__name__
