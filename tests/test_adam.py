# SPDX-License-Identifier: MIT
"""ADaM, in one file: every derivation, contract and QC diff of ADSL, ADAE
and ADLB, and whether the synthetic data they are built from (and the
analysis study the TLG Catalog runs on) make sense.

    pytest tests/test_adam.py            # about a minute
    pytest tests/test_adam.py -k adlb    # one dataset

1. SDTM in          the fixtures' LB domain, as SDTM is delivered (padded,
                    lower case) and what the pipeline and the QC do with it
2. Derivations      golden records worked out by hand from the SDTM rows
                    (ADSL, ADAE: tests/test_adsl_golden.py, tests/test_adae.py;
                    ADLB: below), the rules one by one, the blocks' arguments
3. Contract         the specs (zeal/specs/*.json) and the pipelines agree in
                    both directions; the datasets are their spec; the code
                    deck (Python, R, SAS) writes the same rules
4. QC diff          an independent second program (zeal/qc.py: the standard
                    library only) equals production value by value for the
                    three datasets, on the fixtures, on padded lower-case
                    SDTM and on another seed; the compare catches mutations
5. Sensible data    plausibility of the synthetic ADaM: ranges, units,
                    consistency between variables, the arms' signals
"""
import csv
import json
import math
import random
import re

import numpy as np
import pandas as pd
import pytest

from zeal import adam, adlb as L, fixtures, graph, pipelines, qc
from zeal.codegen import adam_code
from zeal.paths import FIXTURES
from zeal.r import parse
from zeal.registry import zeal_blocks

from test_adae import EXPECTED as ADAE_EXPECTED  # noqa: E402 (the golden data, not the tests)
from test_adsl_golden import EXPECTED as ADSL_EXPECTED  # noqa: E402

T = pd.Timestamp
U = "ZEAL-001-101-"
SDTM_SPEC = json.loads((adam.SPECS / "sdtm.json").read_text())["domains"]
KEYS = {"ADSL": ("USUBJID",), "ADAE": ("USUBJID", "AESEQ"), "ADLB": ("USUBJID", "PARAMCD", "LBSEQ")}


def same(a, b):
    if b is None or (isinstance(b, float) and math.isnan(b)):
        return a is None or pd.isna(a)
    if isinstance(b, pd.Timestamp):
        return a is not None and not pd.isna(a) and pd.Timestamp(a) == b
    if isinstance(b, float):
        return a is not None and not pd.isna(a) and math.isclose(float(a), b, abs_tol=1e-9)
    return a == b


def names(spec):
    return [v["name"] for v in spec["variables"]]


@pytest.fixture(scope="module")
def qc_adsl_rows():
    return qc.qc_adsl(FIXTURES)


# ======================================================================================================
# 1. SDTM in
# ======================================================================================================

def test_lb_is_sdtm_as_its_spec_says(sdtm):
    lb, spec = sdtm["LB"], SDTM_SPEC["LB"]
    assert list(lb.columns) == spec["vars"]
    assert not lb.duplicated(spec["keys"]).any()
    for var, terms in spec["ct"].items():
        assert set(lb[var].fillna("").astype(str)) <= set(terms), var
    # the standard result is the original one in SI units (the lab's factor), and the lab's indicator agrees with it
    factor = {"ALT": 1.0, "CREAT": 88.4, "HGB": 10.0}
    num = lb[lb["LBSTRESN"].notna()]
    conv = num["LBORRES"].astype(float) * num["LBTESTCD"].map(factor)
    assert np.allclose(conv.round(1), num["LBSTRESN"], atol=0.051)
    ind = np.select([num["LBSTRESN"] < num["LBSTNRLO"], num["LBSTRESN"] > num["LBSTNRHI"]], ["LOW", "HIGH"], "NORMAL")
    assert (num["LBNRIND"] == ind).all()
    # every subject of LB is in DM, and no screen failure has labs after screening
    assert set(lb["USUBJID"]) <= set(sdtm["DM"]["USUBJID"])
    sf = set(sdtm["DM"].loc[sdtm["DM"]["ARMCD"] == "SCRNFAIL", "USUBJID"])
    assert not set(lb["USUBJID"]) & sf


def test_lb_carries_its_golden_cases():
    manifest = json.loads((FIXTURES / "manifest.json").read_text())
    assert manifest["golden_lb"] == {U + k: v for k, v in fixtures.GOLDEN_LB.items()}


def test_tidy_sdtm_trims_and_upper_cases_the_controlled_terms_only():
    dm = pd.DataFrame({"USUBJID": [" S1 ", "S2"], "SEX": [" f", "M"], "ARM": [" A: Drug X ", "B: Placebo"],
                       "ARMCD": ["arm a ", "ARM B"], "AGE": [40, 50]})
    token, sink = adam.collecting()
    try:
        out = adam.tidy_sdtm(dm, "DM")
    finally:
        adam.stop_collecting(token)
    assert out["USUBJID"].tolist() == ["S1", "S2"] and out["SEX"].tolist() == ["F", "M"]
    assert out["ARM"].tolist() == ["A: Drug X", "B: Placebo"]  # text, not a controlled term: trimmed, case kept
    assert out["ARMCD"].tolist() == ["ARM A", "ARM B"] and out["AGE"].tolist() == [40, 50]
    assert sink == ["DM: 4 values trimmed or put in upper case (ARM, ARMCD, SEX, USUBJID)"]
    assert adam.tidy_sdtm(out, "DM") is out  # clean data: untouched, no copy


def test_the_qc_pattern_and_the_spec_name_the_same_coded_variables():
    """The QC program finds the controlled terms by a regular expression on the names (as grep would); the
    pipeline reads them from the spec. They must agree on every variable of every domain."""
    every = {v for d in SDTM_SPEC.values() for v in d["vars"]}
    coded = {v for d in SDTM_SPEC.values() for v in d.get("coded", [])}
    assert {v for v in every if qc.CODED.match(v)} == coded
    assert qc._clean("SEX", "  f ") == "F" and qc._clean("ARM", " A: Drug X ") == "A: Drug X"
    assert qc._clean("ARMCD", "\tscrnfail ") == "SCRNFAIL"


# ======================================================================================================
# 2. Derivations
# ======================================================================================================

@pytest.mark.parametrize("subj", sorted(ADSL_EXPECTED))
def test_adsl_golden_subject(by_subject, subj):
    row = by_subject.loc[subj]
    wrong = {k: (row[k], v) for k, v in ADSL_EXPECTED[subj].items() if not same(row[k], v)}
    assert wrong == {}


@pytest.mark.parametrize("key", sorted(ADAE_EXPECTED))
def test_adae_golden_record(adae, key):
    subj, seq = key
    row = adae[(adae["USUBJID"] == U + subj) & (adae["AESEQ"] == seq)]
    assert len(row) == 1
    wrong = {k: (row.iloc[0][k], v) for k, v in ADAE_EXPECTED[key].items() if not same(row.iloc[0][k], v)}
    assert wrong == {}


# ADLB, worked out by hand from fixtures/sdtm/lb.csv and the golden subjects' ADSL (TRTSDT, TRTEDT)
ADLB_EXPECTED = {
    # 0002 (TRTSDT 2024-05-17): ALT at week 4 below the limit of quantification
    ("0002", "ALT", 4): dict(ABLFL="Y", AVISIT="BASELINE", AVISITN=0.0, ADY=1, BASE=35.0, ANL01FL="Y", CHG=None),
    ("0002", "ALT", 7): dict(AVAL=None, AVALC="<5", ANRIND="LOW", ATOXGR=None, ADY=27, AVISIT="WEEK 4", AWTARGET=29,
                             ANL01FL=None, CHG=None, BASE=35.0, ONTRTFL="Y"),
    ("0002", "ALT", 16): dict(AVAL=53.0, ANRIND="HIGH", ATOXGR="1", BNRIND="NORMAL", CHG=18.0, AVISIT="WEEK 24"),
    # 0003: never dosed, a screening sample only
    ("0003", "CREAT", 2): dict(AVAL=102.5, AVALC="102.5", AVALU="umol/L", PARAM="Creatinine (umol/L)", PARCAT1="CHEMISTRY",
                               ADY=None, AVISIT=None, ABLFL=None, ONTRTFL=None, ANL01FL=None, BASE=None, SAFFL="N"),
    # 0005: week 4 on its target day (29) and an unscheduled sample on day 32: the visit is the analysis record
    ("0005", "ALT", 7): dict(ADY=29, AVISIT="WEEK 4", AWTARGET=29, ANL01FL="Y", CHG=0.0),
    ("0005", "ALT", 10): dict(VISIT="UNSCHEDULED 3.1", ADY=32, AVISIT="WEEK 4", ANL01FL=None, CHG=1.0, PCHG=5.0),
    ("0005", "ALT", 1): dict(AVISIT="SCREENING", AVISITN=-1.0, AWTARGET=None, ABLFL=None, ADY=-17),
    # 0006: ALT 4 x ULN (180 U/L; 7-45) at week 8
    ("0006", "ALT", 10): dict(AVAL=180.0, ANRIND="HIGH", ATOXGR="2", BNRIND="NORMAL", BTOXGR="0", BASE=18.0, CHG=162.0,
                              PCHG=900.0, AVISIT="WEEK 8", ANL01FL="Y"),
    # 0008 (TRTEDT 2025-02-06): a follow-up sample 35 days after the last dose
    ("0008", "ALT", 22): dict(ADT=T("2025-03-13"), ONTRTFL=None, ANL01FL=None, AVISIT="WEEK 48", ANRHI=35.0),
    # 0009: day 1 hemoglobin not done: the screening value is the baseline
    ("0009", "HGB", 3): dict(ABLFL="Y", AVISIT="BASELINE", AVAL=159.0, ANL01FL="Y"),
    ("0009", "HGB", 6): dict(LBSTAT="NOT DONE", AVAL=None, ABLFL=None, AVISIT="SCREENING", ANL01FL=None, BASE=159.0),
    ("0009", "HGB", 9): dict(BASE=159.0, CHG=5.0, AVISIT="WEEK 4", ANL01FL="Y"),
}


@pytest.mark.parametrize("key", sorted(ADLB_EXPECTED))
def test_adlb_golden_record(adlb, key):
    subj, param, seq = key
    row = adlb[(adlb["USUBJID"] == U + subj) & (adlb["PARAMCD"] == param) & (adlb["LBSEQ"] == seq)]
    assert len(row) == 1
    wrong = {k: (row.iloc[0][k], v) for k, v in ADLB_EXPECTED[key].items() if not same(row.iloc[0][k], v)}
    assert wrong == {}


def test_adlb_shape_and_keys(adlb, sdtm):
    assert len(adlb) == len(sdtm["LB"])
    assert not adlb.duplicated(["USUBJID", "PARAMCD", "LBSEQ"]).any()
    bl = adlb[adlb["ABLFL"] == "Y"]
    assert not bl.duplicated(["USUBJID", "PARAMCD"]).any()
    # every treated subject has a baseline of every parameter; the never-dosed one has none
    treated = set(adlb.loc[adlb["TRTSDT"].notna(), "USUBJID"])
    assert set(zip(bl["USUBJID"], bl["PARAMCD"])) == {(u, p) for u in treated for p in ("ALT", "CREAT", "HGB")}
    # one analysis record per subject, parameter and post-baseline visit
    post = adlb[(adlb["ANL01FL"] == "Y") & (adlb["AVISITN"] > 0)]
    assert not post.duplicated(["USUBJID", "PARAMCD", "AVISITN"]).any()


@pytest.mark.parametrize("targets,day,want", [
    ({"WEEK 4": 29, "WEEK 8": 57}, 2, "WEEK 4"), ({"WEEK 4": 29, "WEEK 8": 57}, 43, "WEEK 4"),
    ({"WEEK 4": 29, "WEEK 8": 57}, 44, "WEEK 8"), ({"WEEK 4": 29, "WEEK 8": 57}, 71, "WEEK 8"),
    ({"WEEK 4": 29, "WEEK 8": 57}, 72, None), ({"W1": 8}, 11, "W1"), ({"W1": 8}, 12, None),
])
def test_the_analysis_windows(targets, day, want):
    df = pd.DataFrame({"ADY": pd.array([day], dtype="Int64"), "ABLFL": [None]})
    token, _ = adam.collecting()
    try:
        out = L.derive_avisit(df, targets=targets)
    finally:
        adam.stop_collecting(token)
    assert same(out["AVISIT"].iloc[0], want)
    assert qc._visit_of(day, False, tuple(targets.items()))[0] == want  # the QC's own arithmetic agrees


@pytest.mark.parametrize("param,aval,lo,hi,grade", [
    ("ALT", 45, 7, 45, "0"), ("ALT", 46, 7, 45, "1"), ("ALT", 135, 7, 45, "1"), ("ALT", 136, 7, 45, "2"),
    ("ALT", 226, 7, 45, "3"), ("ALT", 901, 7, 45, "4"), ("CREAT", 100, 62, 115, "0"), ("CREAT", 173, 62, 115, "2"),
    ("HGB", 120, 120, 155, "0"), ("HGB", 119, 120, 155, "1"), ("HGB", 99, 120, 155, "2"), ("HGB", 79, 120, 155, "3"),
    ("XYZ", 5, 1, 9, None), ("ALT", None, 7, 45, None),
])
def test_toxicity_grades_by_ctcae(param, aval, lo, hi, grade):
    assert L.toxicity_grade(param, aval, lo, hi) == grade
    assert qc._ctcae(param, aval, lo, hi) == grade


def test_the_baseline_is_the_last_value_on_or_before_the_first_dose():
    d = pd.DataFrame({"USUBJID": ["S"] * 4, "PARAMCD": ["ALT"] * 4, "AVAL": [10.0, 12.0, None, 15.0],
                      "ADT": pd.to_datetime(["2024-01-01", "2024-01-05", "2024-01-10", "2024-01-11"]),
                      "TRTSDT": pd.to_datetime(["2024-01-10"] * 4), "VISITNUM": [1.0, 1.5, 2.0, 3.0],
                      "LBSEQ": pd.array([1, 2, 3, 4], dtype="Int64")})
    out = L.derive_ablfl(d)
    assert out["ABLFL"].tolist() == [None, "Y", None, None]  # day 1's value missing: the one before it


def test_the_analysis_record_of_a_visit_is_the_nearest_the_later_on_a_tie():
    d = pd.DataFrame({"USUBJID": ["S"] * 3, "PARAMCD": ["ALT"] * 3, "AVISIT": ["WEEK 4"] * 3, "AVISITN": [1.0] * 3,
                      "AWTARGET": pd.array([29] * 3, dtype="Int64"), "ADY": pd.array([27, 31, 35], dtype="Int64"),
                      "AVAL": [1.0, 2.0, 3.0], "ABLFL": [None] * 3, "ONTRTFL": ["Y"] * 3,
                      "LBSEQ": pd.array([1, 2, 3], dtype="Int64")})
    assert L.derive_bds_anl01fl(d)["ANL01FL"].tolist() == [None, "Y", None]
    d.loc[1, "ONTRTFL"] = None  # not on treatment: not analysed
    assert L.derive_bds_anl01fl(d)["ANL01FL"].tolist() == ["Y", None, None]


def test_the_blocks_arguments(sdtm, adsl):
    base = graph.run(pipelines.adlb_graph(), dict(sdtm, ADSL=adsl)).result
    strict = graph.run(pipelines.adlb_graph(window=0), dict(sdtm, ADSL=adsl)).result
    wide = graph.run(pipelines.adlb_graph(window=40), dict(sdtm, ADSL=adsl)).result
    # window 0: nothing after the last dose is on treatment; 40 days: the follow-up samples (35 days after) are
    assert strict.loc[strict["ADT"] > strict["TRTEDT"], "ONTRTFL"].isna().all()
    fu = wide["VISIT"] == "FOLLOW-UP"
    assert (wide.loc[fu, "ONTRTFL"] == "Y").all() and base.loc[fu, "ONTRTFL"].isna().all()
    g = pipelines.adlb_graph()
    for n in g["nodes"]:
        if n.get("fn") == "adam.derive_avisit":
            n["args"] = [{"name": "targets", "value": 'c("MONTH 1" = 31, "MONTH 3" = 91)'}]
    custom = graph.run(g, dict(sdtm, ADSL=adsl)).result
    assert set(custom["AVISIT"].dropna()) == {"SCREENING", "BASELINE", "MONTH 1", "MONTH 3"}


def test_adlb_alone_equals_adlb_in_the_lab_study(sdtm, adsl, adlb):
    res = graph.run(pipelines.adlb_graph(), dict(sdtm, ADSL=adsl))
    pd.testing.assert_frame_equal(res.result, adlb)


# ======================================================================================================
# 3. Contract
# ======================================================================================================

GRAPHS = {"ADSL": pipelines.adsl_graph, "ADAE": pipelines.adae_graph, "ADLB": pipelines.adlb_graph}


@pytest.mark.parametrize("ds", ["ADSL", "ADAE", "ADLB"])
def test_every_variable_of_the_spec_is_derived_by_exactly_the_block_it_names(ds):
    blocks = zeal_blocks()
    who = {}
    for n in GRAPHS[ds]()["nodes"]:
        if n.get("type") == "call":
            for v in graph._derives(blocks[n["fn"]].spec, {a["name"]: _arg(a) for a in n["args"]}):
                who.setdefault(v, []).append(n["fn"])
    spec = adam.spec_of(ds)
    for v in spec["variables"]:
        assert who.get(v["name"]) == [v["derived_by"]], v["name"]
    assert set(who) <= set(names(spec))


def _arg(a):
    from zeal import rlit
    return rlit.to_python(rlit.read(a["value"])) if "value" in a else None


@pytest.mark.parametrize("ds,fixture", [("ADSL", "adsl"), ("ADAE", "adae"), ("ADLB", "adlb")])
def test_each_dataset_is_its_spec(request, ds, fixture):
    df, spec = request.getfixturevalue(fixture), adam.spec_of(ds)
    assert list(df.columns) == names(spec)
    assert df.attrs["labels"] == {v["name"]: v["label"] for v in spec["variables"]}
    kinds = {"text": "object", "integer": "Int64", "float": "float64", "date": "datetime64[ns]", "datetime": "datetime64[ns]"}
    for v in spec["variables"]:
        assert str(df[v["name"]].dtype) == kinds[v["type"]], v["name"]
        if v.get("codelist"):
            assert set(df[v["name"]].dropna()) <= set(v["codelist"]), v["name"]
        if v["core"] == "Req":
            assert df[v["name"]].notna().all(), v["name"]
    assert not df.duplicated(spec["keys"]).any()


def test_the_finish_block_refuses_what_is_not_the_spec(adlb):
    bad = adlb.copy()
    bad.loc[0, "ANRIND"] = "ABNORMAL"
    with pytest.raises(adam.BlockError, match="ANRIND has values outside its codelist"):
        adam.finalize(bad, "ADLB")
    with pytest.raises(adam.BlockError, match="not derived yet: ATOXGR"):
        adam.finalize(adlb.drop(columns=["ATOXGR"]), "ADLB")
    with pytest.raises(adam.BlockError, match="more than one record"):
        adam.finalize(pd.concat([adlb.head(2), adlb.head(1)]), "ADLB")


def test_the_python_the_canvas_shows_gives_the_same_adlb(sdtm, run_lab, adlb):
    code = run_lab.status["code_python"]
    assert "adam.derive_avisit(" in code and "needs R" not in code
    env = dict(sdtm)
    exec(compile(code, "<zeal>", "exec"), env)  # noqa: S102 - Zeal's own generated code
    pd.testing.assert_frame_equal(env["adlb"], adlb)


def test_the_r_and_sas_of_the_lab_pipeline():
    g = pipelines.lab_study_graph()
    r = adam_code.r_code(g)
    parse(r)
    assert 'LB <- zeal_tidy(LB, c("LBTESTCD", "LBCAT", "LBNRIND", "LBSTAT", "LBBLFL"))' in r
    assert 'ADY >= 44 & ADY <= 71 ~ "WEEK 8"' in r  # the windows, written out
    s = adam_code.sas_code(g)
    assert len(re.findall(r"\bdata [\w.]+(\(|;)", s)) == s.count("\nrun;") + s.count(" run;") - s.count("proc sort") - s.count("proc transpose")
    assert 'LBTESTCD = upcase(LBTESTCD);' in s and 'else if 44 <= ADY <= 71 then do; AVISIT = "WEEK 8"' in s


# ======================================================================================================
# 4. QC diff
# ======================================================================================================

def _compare(ds, prod_df, qc_rows, spec=None):
    spec = spec or adam.spec_of(ds)
    return qc.compare(qc.normalize_prod(prod_df, spec, key=KEYS[ds]), qc_rows, names(spec))


def test_qc_adsl_equals_production(adsl, qc_adsl_rows):
    r = _compare("ADSL", adsl, qc_adsl_rows)
    assert r["verdict"] == "PASS", qc.compare_report(r)
    assert r["values_compared"] == 400 * 54


def test_qc_adae_equals_production(adae, qc_adsl_rows):
    r = _compare("ADAE", adae, qc.qc_adae(FIXTURES, qc_adsl_rows))
    assert r["verdict"] == "PASS", qc.compare_report(r)
    assert r["values_compared"] == len(adae) * 68


def test_qc_adlb_equals_production(adlb, qc_adsl_rows):
    r = _compare("ADLB", adlb, qc.qc_adlb(FIXTURES, qc_adsl_rows))
    assert r["verdict"] == "PASS", qc.compare_report(r)
    assert r["values_compared"] == len(adlb) * 61


def test_the_qc_program_shares_no_code_with_production():
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(qc))
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    imported |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert not imported & {"zeal", "adam", "adae", "adlb", "graph", "numpy"}, imported
    for f in (qc.qc_adsl, qc.qc_adae, qc.qc_adlb, qc._read, qc._visit_of, qc._ctcae):
        src = inspect.getsource(f)
        assert "pandas" not in src and "pd." not in src and "adam." not in src


ADLB_MUTATIONS = {
    "the baseline one day later": (lambda d: d.assign(ABLFL=d.groupby(["USUBJID", "PARAMCD"])["ABLFL"].shift(1)), "ABLFL"),
    "HIGH from the upper limit inclusive": (lambda d: d.assign(ANRIND=d["ANRIND"].where(d["AVAL"] != d["ANRHI"], "HIGH")), "ANRIND"),
    "change at baseline 0 instead of missing": (lambda d: d.assign(CHG=d["CHG"].where(d["ABLFL"] != "Y", 0.0)), "CHG"),
    "the unscheduled sample analysed instead of the visit": (lambda d: d.assign(ANL01FL=d["ANL01FL"].where(
        ~((d["USUBJID"] == U + "0005") & (d["PARAMCD"] == "ALT") & d["LBSEQ"].isin([7, 10])),
        d["LBSEQ"].map({7: None, 10: "Y"}))), "ANL01FL"),
    "visits by the collected visit, not the window": (lambda d: d.assign(AVISIT=d["AVISIT"].where(
        ~d["VISIT"].str.startswith("UNSCHEDULED"), None)), "AVISIT"),
    "on treatment only after the day of the first dose": (lambda d: d.assign(ONTRTFL=d["ONTRTFL"].where(
        d["ADT"] != d["TRTSDT"], None)), "ONTRTFL"),
    "SI units lost for creatinine": (lambda d: d.assign(AVAL=d["AVAL"].where(d["PARAMCD"] != "CREAT", d["AVAL"] / 88.4)), "AVAL"),
}


@pytest.mark.parametrize("name", list(ADLB_MUTATIONS))
def test_the_compare_catches_an_adlb_mistake(adlb, qc_adsl_rows, name):
    mutate, var = ADLB_MUTATIONS[name]
    bad = mutate(adlb.copy())
    if bad.equals(adlb):
        pytest.skip("the fixtures have no record this mistake would change")
    r = _compare("ADLB", bad, qc.qc_adlb(FIXTURES, qc_adsl_rows))
    assert r["verdict"] == "FAIL"
    if var:
        assert r["by_variable"][var]["status"] == "different"


def _pad_copy(src, dst, seed=7):
    """The fixtures as a careless delivery: coded values in lower case, values padded with blanks."""
    rng = random.Random(seed)
    dst.mkdir(parents=True, exist_ok=True)
    for dom, m in SDTM_SPEC.items():
        f = dom.lower() + ".csv"
        with open(src / f, newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        coded = set(m.get("coded", []))
        for r in rows:
            for k, v in r.items():
                if v and k in coded and rng.random() < 0.5:
                    v = v.lower()
                if v and rng.random() < 0.3 and not k.endswith("SEQ"):
                    v = " " * rng.randint(1, 2) + v + " " * rng.randint(0, 2)
                r[k] = v
        with open(dst / f, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    (dst / "manifest.json").write_text((src / "manifest.json").read_text())
    return dst


@pytest.fixture(scope="module")
def padded(tmp_path_factory):
    return _pad_copy(FIXTURES, tmp_path_factory.mktemp("padded"))


def test_padded_lower_case_sdtm_gives_the_pipeline_the_same_datasets(padded, adae, adlb):
    dirty = fixtures.read_sdtm(padded)
    assert (dirty["DM"]["SEX"].str.strip() != dirty["DM"]["SEX"]).any() and dirty["DM"]["ARMCD"].str.islower().any()
    study = graph.run(pipelines.study_graph(), dirty)
    lab = graph.run(pipelines.lab_study_graph(), dirty)
    pd.testing.assert_frame_equal(study.result, adae)
    pd.testing.assert_frame_equal(lab.result, adlb)
    # ... and says so on the blocks that read the padded domains
    warned = [w for s in study.status["nodes"].values() for w in s.get("warnings", [])]
    assert any(w.startswith("DM: ") and "trimmed or put in upper case" in w for w in warned)


def test_padded_lower_case_sdtm_gives_the_qc_program_the_same_datasets(padded, adsl, adae, adlb):
    """The QC program used to read ARMCD and SEX exactly as written: on padded or lower-case SDTM it kept the
    screen failures ('scrnfail ') and disagreed with the pipeline. Its pattern now tidies them."""
    q = qc.qc_adsl(padded)
    assert len(q) == 400
    for ds, prod, rows in (("ADSL", adsl, q), ("ADAE", adae, qc.qc_adae(padded, q)), ("ADLB", adlb, qc.qc_adlb(padded, q))):
        r = _compare(ds, prod, rows)
        assert r["verdict"] == "PASS", (ds, qc.compare_report(r))


@pytest.fixture(scope="module")
def another_study(tmp_path_factory):
    """Another seed and size: 90 subjects drawn with seed 11 (the golden ones included)."""
    d = tmp_path_factory.mktemp("seed11")
    data = fixtures.make_sdtm(11, n=90)
    for name, df in data.items():
        (d / f"{name.lower()}.csv").write_bytes(fixtures.to_csv_bytes(df))
    (d / "manifest.json").write_text(json.dumps({"files": {k: {"file": f"{k.lower()}.csv"} for k in data}}))
    return d


def test_qc_agrees_on_another_seed(another_study):
    sd = fixtures.read_sdtm(another_study)
    study = graph.run(pipelines.study_graph(), sd)
    lab = graph.run(pipelines.lab_study_graph(), sd)
    assert study.result is not None and lab.result is not None
    ids = {n["name"]: n["id"] for n in pipelines.study_graph()["nodes"] if n.get("name")}
    q = qc.qc_adsl(another_study)
    for ds, prod, rows in (("ADSL", study.values[ids["adsl"]], q), ("ADAE", study.result, qc.qc_adae(another_study, q)),
                           ("ADLB", lab.result, qc.qc_adlb(another_study, q))):
        r = _compare(ds, prod, rows)
        assert r["verdict"] == "PASS", (ds, qc.compare_report(r))
        assert r["subjects"]["both"] > 0


# ======================================================================================================
# 5. Sensible data
# ======================================================================================================

def test_adsl_makes_sense(adsl):
    assert adsl["AGE"].between(18, 90).all()
    n = adsl["ARM"].value_counts()
    assert n.max() - n.min() <= 2  # randomised in blocks of three
    assert (adsl["SAFFL"] == "Y").equals(adsl["TRTSDT"].notna())
    assert adsl["BMIBL"].dropna().between(14, 50).all()
    assert ((adsl["DTHFL"] == "Y") == adsl["DTHDT"].notna()).all()
    assert (adsl["TRTEDT"].dropna() >= adsl.loc[adsl["TRTEDT"].notna(), "TRTSDT"]).all()
    assert (adsl["SEX"].value_counts(normalize=True) > 0.35).all()


def test_adae_makes_sense(adae, adsl):
    te = adae[adae["TRTEMFL"] == "Y"]
    assert (te["ASTDT"] >= te["TRTSDT"]).all()
    assert (te["ASTDT"] <= te["TRTEDT"] + pd.Timedelta(days=30)).all()
    assert (adae["AENDT"].dropna() >= adae.loc[adae["AENDT"].notna(), "ASTDT"]).all()
    rate = te.groupby("ARM")["USUBJID"].nunique() / adsl[adsl["SAFFL"] == "Y"].groupby("ARM")["USUBJID"].nunique()
    assert rate.between(0.3, 0.95).all(), rate
    # a preferred term sits in one body system
    assert (adae.groupby("AEDECOD")["AEBODSYS"].nunique() == 1).all()
    assert set(adae.loc[adae["AESDTH"] == "Y", "USUBJID"]) <= set(adsl.loc[adsl["DTHFL"] == "Y", "USUBJID"])


RANGES = {"ALT": (1, 1000), "CREAT": (20, 600), "HGB": (50, 220)}


def _lab_sense(lb, params):
    for p in params:
        x = lb[lb["PARAMCD"] == p]
        v = x["AVAL"].dropna()
        lo, hi = RANGES.get(p, (-math.inf, math.inf))
        assert v.between(lo, hi).all(), (p, v.min(), v.max())
        assert x["AVALU"].nunique() <= 1 if "AVALU" in x else True
        assert (x["ANRLO"] < x["ANRHI"]).all(), p
    num = lb[lb["AVAL"].notna()]
    ind = np.select([num["AVAL"] < num["ANRLO"], num["AVAL"] > num["ANRHI"]], ["LOW", "HIGH"], "NORMAL")
    assert (num["ANRIND"].astype(str) == ind).all()
    post = lb[(lb["AVISITN"] > 0) & lb["AVAL"].notna() & lb["BASE"].notna()]
    assert np.allclose(post["CHG"], post["AVAL"] - post["BASE"])
    bl = lb[lb["ABLFL"] == "Y"]
    assert not bl.duplicated(["USUBJID", "PARAMCD"]).any()
    assert (bl["ADY"] <= 1).all()  # a baseline is never after the first dose
    assert np.allclose(bl["BASE"], bl["AVAL"])


def test_adlb_makes_sense(adlb, adsl):
    _lab_sense(adlb, ["ALT", "CREAT", "HGB"])
    assert set(adlb["USUBJID"]) <= set(adsl["USUBJID"])
    # hemoglobin: men higher than women at baseline; ALT rises on Drug X and on the combination, not on placebo
    bl = adlb[adlb["ABLFL"] == "Y"]
    hgb = bl[bl["PARAMCD"] == "HGB"].groupby("SEX")["AVAL"].mean()
    assert hgb["M"] - hgb["F"] > 10
    w12 = adlb[(adlb["PARAMCD"] == "ALT") & (adlb["AVISIT"] == "WEEK 12") & (adlb["ANL01FL"] == "Y")]
    chg = w12.groupby("ARMCD")["CHG"].mean()
    assert chg["ARM C"] > chg["ARM A"] > chg["ARM B"] and abs(chg["ARM B"]) < 2
    # the share of abnormal values stays clinical: a few percent low or high, not a third
    share = adlb.groupby("PARAMCD")["ANRIND"].value_counts(normalize=True).unstack().fillna(0)
    assert (share["NORMAL"] > 0.8).all(), share
    # study days follow the dates; visits follow the days
    d = adlb.dropna(subset=["ADT", "TRTSDT"])
    delta = (d["ADT"] - d["TRTSDT"]).dt.days
    assert ((delta >= 0) & (d["ADY"] == delta + 1) | (delta < 0) & (d["ADY"] == delta)).all()
    vis = adlb[adlb["AVISITN"] > 0].groupby("AVISITN")["ADY"].agg(["min", "max"])
    assert (vis["min"].shift(-1).dropna() > vis["max"].iloc[:-1].values).all()


@pytest.fixture(scope="module")
def tlg_study():
    from zeal.tlg import data
    return data.study()


def test_the_tlg_studys_adam_makes_sense(tlg_study):
    """The analysis study the TLG Catalog runs on (zeal.tlg.data: ADSL and ADAE from the pipelines, the other
    datasets drawn for the same subjects, shaped as Gen 4's)."""
    adsl, adae, lb = tlg_study["ADSL"], tlg_study["ADAE"], tlg_study["ADLB"]
    assert set(adae["USUBJID"]) <= set(adsl["USUBJID"]) and set(lb["USUBJID"]) <= set(adsl["USUBJID"])
    ranges = {"ALT": (1, 1000), "CRP": (0.05, 300), "IGA": (0.01, 20)}
    for p, (lo, hi) in ranges.items():
        assert lb.loc[lb["PARAMCD"] == p, "AVAL"].between(lo, hi).all(), p
    _lab_sense(lb.assign(ANRIND=lb["ANRIND"].astype(object)), [])


def test_a_changed_rule_is_changed_data(monkeypatch):
    """The cache of built data (zeal/pipeline.py) is keyed by the code that makes the data: the derivations too.
    It left them out: a changed rule could serve yesterday's cached ADaM."""
    import inspect
    from zeal import adae as zadae, adlb as zadlb, pipeline
    base = pipeline.code_fingerprint()
    real = inspect.getsource
    for mod in (adam, zadae, zadlb):
        monkeypatch.setattr(inspect, "getsource", lambda m, _mod=mod: real(m) + ("\n# a rule changed" if m is _mod else ""))
        assert pipeline.code_fingerprint() != base, mod.__name__
        monkeypatch.setattr(inspect, "getsource", real)
