# SPDX-License-Identifier: MIT
"""The ADaM layer in one file: ``pytest tests/test_adam.py`` runs every
derivation, contract and QC-compare test of ADSL, ADAE and ADLB.

It gathers the tests that live next to their subject (their files run on
their own too; in a whole run each test runs once: tests/conftest.py drops
the copies gathered here when their own file is collected):

  derivations  test_adsl_golden (ADSL's golden subjects), test_adae (ADAE's
               golden records), test_units (dates, study days, rounding,
               age groups), test_graph (every block on the canvas: errors on
               the block, the generated Python), test_fixtures (the
               synthetic SDTM), test_study_data (the study's datasets)
  contract     test_contract (blocks, specs and code agree), test_r_contract
               (what Gen 4's apps read), test_adam_code (the R and SAS cards)
  QC           test_qc (the independent ADSL, the compare catches)

and adds ADLB's own (golden results, the rules on every record, sensible
values, QC), the QC of padded or lower-case SDTM (the regular expression of
zeal/qc.py against the pipeline's trimming) and the sanity of the study's
drawn ADLB.
"""
import csv
import math
import shutil

import pandas as pd
import pytest

from zeal import adam, adlb, fixtures, graph, pipelines, qc
from zeal.paths import FIXTURES

GATHERED = ("test_adae", "test_adam_code", "test_adsl_golden", "test_contract", "test_fixtures", "test_graph", "test_qc",
            "test_r_contract", "test_study_data", "test_units")


def _gather():
    """The tests (and fixtures) of GATHERED, here under their names (a name two files share gets its file's)."""
    import importlib
    for m in GATHERED:
        mod = importlib.import_module(m)
        for k, v in vars(mod).items():
            if k.startswith("test_") and callable(v) and getattr(v, "__module__", None) == m:
                globals()[k if k not in globals() else f"{k}__{m[5:]}"] = v
            elif "Fixture" in type(v).__name__ and k not in globals():
                globals()[k] = v


_gather()
U = "ZEAL-001-101-"
T = pd.Timestamp


# ---- ADLB: the pipeline on the fixtures --------------------------------------------------------------------

@pytest.fixture(scope="module")
def run_lab(sdtm):
    return graph.run(pipelines.lab_study_graph(), sdtm)


@pytest.fixture(scope="module")
def lab(run_lab):
    assert run_lab.result is not None, {k: v for k, v in run_lab.status["nodes"].items() if v["state"] != "ok"}
    return run_lab.result


@pytest.fixture(scope="module")
def lab_spec():
    return adam.spec_of("ADLB")


def rec(lab, subj, param, visit=None, day=None):
    r = lab[(lab["USUBJID"] == U + subj) & (lab["PARAMCD"] == param)]
    if visit is not None:
        r = r[r["VISIT"] == visit]
    if day is not None:
        r = r[r["ADY"] == day]
    assert len(r) == 1, (subj, param, visit, day, len(r))
    return r.iloc[0]


def test_adlb_is_one_record_per_lb_record_with_the_spec_in_order(lab, lab_spec, sdtm):
    assert len(lab) == len(sdtm["LB"]) and list(lab.columns) == [v["name"] for v in lab_spec["variables"]]
    assert not lab.duplicated(["STUDYID", "USUBJID", "LBSEQ"]).any()
    assert lab.attrs["labels"]["AVAL"] == "Analysis Value"
    assert set(lab["USUBJID"]) <= set(sdtm["DM"]["USUBJID"])
    assert set(lab["PARAMCD"]) == {"ALT", "AST", "BILI", "CREAT", "HGB"}
    assert dict(zip(lab["PARAMCD"], lab["PARAMN"])) == {"ALT": 1, "AST": 2, "BILI": 3, "CREAT": 4, "HGB": 5}
    assert lab.groupby("PARAMCD")["PARAM"].nunique().eq(1).all()  # one PARAM per PARAMCD (its unit)
    assert set(lab["PARAM"]) >= {"Alanine Aminotransferase (U/L)", "Hemoglobin (g/L)", "Bilirubin (umol/L)"}


def test_adlb_golden_results(lab):
    """zeal/fixtures.py GOLDEN_LB, by hand: 0001 TRTSDT 2024-05-28; 0002 2024-05-17; 0005 2023-06-12T09:30; 0009 2023-02-27."""
    # 0001: ALT not done at DAY 1, so the screening value (21) is the baseline
    nd = rec(lab, "0001", "ALT", "DAY 1")
    assert pd.isna(nd["AVAL"]) and nd["LBSTAT"] == "NOT DONE" and nd["ABLFL"] is None and nd["ANL01FL"] is None
    scr = rec(lab, "0001", "ALT", "SCREENING")
    assert (scr["ABLFL"], scr["ANL01FL"], scr["AVISIT"], scr["ADY"], scr["BASE"]) == ("Y", "Y", "BASELINE", -21, 21.0)
    assert math.isnan(scr["CHG"]) and scr["SHIFT1"] is None and scr["ONTRTFL"] is None
    w4 = rec(lab, "0001", "ALT", "WEEK 4")  # exactly at the upper limit: NORMAL, grade 0
    assert (w4["AVAL"], w4["ANRHI"], w4["ANRIND"], w4["ATOXGR"], w4["CHG"], w4["ADY"], w4["AVISIT"]) == (40.0, 40.0, "NORMAL", "0", 19.0, 29, "WEEK 4")
    w8 = rec(lab, "0001", "ALT", "WEEK 8")  # 3.2 x ULN: HIGH, grade 2 (above 3 x, not above 5 x)
    assert (w8["ANRIND"], w8["ATOXGR"], w8["SHIFT1"], w8["ONTRTFL"]) == ("HIGH", "2", "NORMAL to HIGH", "Y")
    assert w8["PCHG"] == pytest.approx(107 / 21 * 100)
    # 0002: an unscheduled visit on day 28 is nearer the WEEK 4 target (29) than WEEK 4 itself (day 33)
    un = rec(lab, "0002", "ALT", "UNSCHEDULED 4.1")
    sch = rec(lab, "0002", "ALT", "WEEK 4")
    assert (un["ADY"], un["AVISIT"], un["ANL01FL"]) == (28, "WEEK 4", "Y")
    assert (sch["ADY"], sch["AVISIT"], sch["ANL01FL"]) == (33, "WEEK 4", None)
    # 0005: DAY 1 at 08:00, the first dose at 09:30: compared as dates, the baseline; day 1
    d1 = rec(lab, "0005", "HGB", "DAY 1")
    assert (d1["LBDTC"], d1["ADT"], d1["ADY"], d1["ABLFL"], d1["ONTRTFL"]) == ("2023-06-12T08:00", T("2023-06-12"), 1, "Y", None)
    # 0009: HGB 140 at baseline, 95 at WEEK 4: LOW, grade -2 (below 100 g/L), NORMAL to LOW
    h = rec(lab, "0009", "HGB", "WEEK 4")
    assert (h["BASE"], h["ANRIND"], h["BNRIND"], h["ATOXGR"], h["BTOXGR"], h["SHIFT1"], h["CHG"]) == \
        (140.0, "LOW", "NORMAL", "-2", "0", "NORMAL to LOW", -45.0)
    # 0003, randomised, never dosed: screening labs only, no study day, no baseline
    nd3 = lab[lab["USUBJID"] == U + "0003"]
    assert set(nd3["VISIT"]) == {"SCREENING"} and nd3["ADY"].isna().all() and nd3["ABLFL"].isna().all() and nd3["TRTSDT"].isna().all()


def test_adlb_rules_hold_on_every_record(lab):
    treated = lab[lab["TRTSDT"].notna()]
    # one baseline per treated subject and parameter, the latest non-missing value on or before the first dose day
    nb = treated.groupby(["USUBJID", "PARAMCD"])["ABLFL"].apply(lambda x: (x == "Y").sum())
    assert nb.eq(1).all()
    b = lab[lab["ABLFL"] == "Y"]
    assert (b["ADT"] <= b["TRTSDT"]).all() and b["AVAL"].notna().all() and (b["ANL01FL"] == "Y").all()
    later = lab.merge(b[["USUBJID", "PARAMCD", "ADT"]], on=["USUBJID", "PARAMCD"], suffixes=("", "_b"))
    pre = later[(later["ADT"] <= later["TRTSDT"]) & later["AVAL"].notna()]
    assert (pre["ADT"] <= pre["ADT_b"]).all()
    # BASE is the baseline's value on every record of the subject-parameter
    assert lab.groupby(["USUBJID", "PARAMCD"])["BASE"].nunique(dropna=True).le(1).all()
    # CHG, PCHG after the first dose day only
    post = lab["ADT"] > lab["TRTSDT"]
    ok = post & lab["AVAL"].notna() & lab["BASE"].notna()
    assert ((lab.loc[ok, "CHG"] - (lab.loc[ok, "AVAL"] - lab.loc[ok, "BASE"])).abs() < 1e-9).all()
    assert lab.loc[~post, "CHG"].isna().all() and lab.loc[~post, "SHIFT1"].isna().all()
    assert ((lab.loc[ok, "PCHG"] - lab.loc[ok, "CHG"] / lab.loc[ok, "BASE"] * 100).abs() < 1e-9).all()
    # ANRIND from the value and its range
    k = lab["AVAL"].notna()
    want = pd.Series("NORMAL", index=lab.index).where(lab["AVAL"] >= lab["ANRLO"], "LOW").where(lab["AVAL"] <= lab["ANRHI"], "HIGH")
    assert (lab.loc[k, "ANRIND"] == want[k]).all() and lab.loc[~k, "ANRIND"].isna().all()
    # the study day has no day 0; AVISIT from the windows of ADY
    assert not (lab["ADY"] == 0).any()
    for _, r in lab[lab["ADY"].notna()].sample(400, random_state=1).iterrows():
        assert adlb.window_of(int(r["ADY"]))[0] == r["AVISIT"]
    # ANL01FL: one record per subject, parameter and analysis visit
    anl = lab[lab["ANL01FL"] == "Y"]
    assert not anl.duplicated(["USUBJID", "PARAMCD", "AVISIT"]).any() and anl["AVAL"].notna().all()
    # ONTRTFL: after the first dose day, up to 30 days after the last
    on = lab["ONTRTFL"] == "Y"
    assert (lab.loc[on, "ADT"] > lab.loc[on, "TRTSDT"]).all()
    assert (lab.loc[on, "ADT"] <= lab.loc[on, "TRTEDT"] + pd.Timedelta(days=30)).all()
    # SDTM's baseline flag (relative to the first exposure, RFXSTDTC) and ADaM's (relative to the first valid dose,
    # TRTSDT) agree, but for 0004, whose first dose was held (EXDOSE 0): its baseline moves to before the first valid dose
    apart = lab[(lab["LBBLFL"] == "Y") != (lab["ABLFL"] == "Y")]
    assert set(apart["USUBJID"]) == {U + "0004"}
    w2 = rec(lab, "0004", "ALT", "WEEK 2")
    assert w2["ABLFL"] == "Y" and w2["ADT"] < w2["TRTSDT"] and w2["AVISIT"] == "BASELINE"


def test_adlb_values_are_sensible(lab):
    """What a reviewer of synthetic labs looks for: units and ranges per parameter, values mostly normal, some high
    and some low, about 1.5% not done, the drug's effect where it was drawn (ALT up on the active arms, HGB down on
    the combination), no negative value."""
    v = lab["AVAL"].dropna()
    assert (v > 0).all()
    assert 0.005 < lab["AVAL"].isna().mean() < 0.03
    share = lab["ANRIND"].value_counts(normalize=True)
    assert share["NORMAL"] > 0.9 and share["HIGH"] > 0.005 and share["LOW"] > 0.003
    anl = lab[(lab["ANL01FL"] == "Y") & (lab["AVISIT"] != "BASELINE")]
    chg = anl.groupby(["PARAMCD", "ARMCD"])["CHG"].mean()
    assert chg["ALT", "ARM C"] > chg["ALT", "ARM B"] and chg["ALT", "ARM A"] > chg["ALT", "ARM B"]
    assert chg["HGB", "ARM C"] < -1 < chg["HGB", "ARM B"]
    base = lab[lab["ABLFL"] == "Y"].groupby("PARAMCD")["AVAL"].mean()
    assert 18 < base["ALT"] < 30 and 120 < base["HGB"] < 150 and 60 < base["CREAT"] < 100
    assert lab.groupby("PARAMCD")["ANRLO"].nunique().eq(1).all() and (lab["ANRLO"] < lab["ANRHI"]).all()
    # the visits of a subject come in order, one record per test and scheduled visit
    assert not lab[lab["VISIT"].str.match(r"^(DAY|WEEK)")].duplicated(["USUBJID", "PARAMCD", "VISIT"]).any()


def test_adlb_qc_by_an_independent_program(lab, lab_spec):
    q_adsl = qc.qc_adsl(FIXTURES)
    r = qc.compare(qc.normalize_prod(lab, lab_spec, key=("USUBJID", "LBSEQ")), qc.qc_adlb(FIXTURES, q_adsl),
                   [v["name"] for v in lab_spec["variables"]])
    assert r["verdict"] == "PASS", qc.compare_report(r)
    assert r["values_compared"] == len(lab) * 58


LAB_MUTATIONS = {
    "a baseline tie broken the other way": lambda d: d.assign(BASE=d["BASE"].where(d["USUBJID"] != U + "0001", d["BASE"] + 1)),
    "WEEK 2 window one day shorter": lambda d: d.assign(AVISIT=d["AVISIT"].where(d["ADY"] != 21, "WEEK 4")),
    "PCHG rounded": lambda d: d.assign(PCHG=d["PCHG"].round(1)),
    "grade 2 read as 1": lambda d: d.assign(ATOXGR=d["ATOXGR"].replace({"2": "1"})),
    "on treatment without the 30 days": lambda d: d.assign(ONTRTFL=d["ONTRTFL"].where(d["ADT"] <= d["TRTEDT"], None)),
}


@pytest.mark.parametrize("name", list(LAB_MUTATIONS))
def test_adlb_compare_catches(lab, lab_spec, name):
    q = qc.qc_adlb(FIXTURES, qc.qc_adsl(FIXTURES))
    bad = LAB_MUTATIONS[name](lab.copy())
    r = qc.compare(qc.normalize_prod(bad, lab_spec, key=("USUBJID", "LBSEQ")), q, [v["name"] for v in lab_spec["variables"]])
    assert r["verdict"] == "FAIL", name


def test_adlb_on_treatment_window_follows_its_argument(sdtm, adsl):
    a = graph.run(pipelines.adlb_graph(window=30), dict(sdtm, ADSL=adsl)).result
    b = graph.run(pipelines.adlb_graph(window=0), dict(sdtm, ADSL=adsl)).result
    fu = a["VISIT"] == "FOLLOW-UP"  # 28 days after the last dose
    assert (a.loc[fu & a["AVAL"].notna(), "ONTRTFL"] == "Y").all()
    assert b.loc[fu, "ONTRTFL"].isna().all()
    assert (b["ONTRTFL"] == "Y").sum() < (a["ONTRTFL"] == "Y").sum()


def test_adlb_blocks_say_what_is_wrong(sdtm, adsl):
    lb = sdtm["LB"].copy()
    lb.loc[lb.index[:3], "LBSTRESU"] = "mmol/L"  # ALT in two units
    res = graph.run(pipelines.adlb_graph(), dict(sdtm, LB=lb, ADSL=adsl))
    st = [s for s in res.status["nodes"].values() if s["state"] == "error"]
    assert st and "more than one standard unit" in st[0]["error"]
    res = graph.run(pipelines.adlb_graph(), dict(sdtm, LB=sdtm["LB"].drop(columns=["LBDTC"]), ADSL=adsl))
    assert any("LBDTC" in (s.get("error") or "") for s in res.status["nodes"].values())


def test_the_generated_python_gives_the_same_adlb(sdtm, run_lab, lab):
    code = run_lab.status["code_python"]
    env = dict(sdtm)
    exec(compile(code, "<zeal>", "exec"), env)
    pd.testing.assert_frame_equal(env["adlb"], lab)


# ---- QC on SDTM as it is sometimes delivered: padded, lower case -------------------------------------------

@pytest.fixture(scope="module")
def messy_sdtm(tmp_path_factory):
    """The fixtures, DM's codes padded and in lower case ('  arm a ', 'f', 'ARM B\\t', a non-breaking space)."""
    d = tmp_path_factory.mktemp("messy") / "sdtm"
    shutil.copytree(FIXTURES, d)
    with open(d / "dm.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    fields = list(rows[0])
    for i, r in enumerate(rows):
        if i % 3 == 0:
            r["ARMCD"] = "  " + r["ARMCD"].lower() + " "
            r["SEX"] = r["SEX"].lower()
        if i % 4 == 1:
            r["ACTARMCD"] = r["ACTARMCD"] + "\t"
            r["SEX"] = "\u00a0" + r["SEX"] + " "
        if i % 5 == 2:
            r["COUNTRY"] = " " + r["COUNTRY"]
    with open(d / "dm.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return d


def test_padded_or_lower_case_sdtm_gives_the_same_adam_on_both_sides(messy_sdtm, adsl, spec, adae, adae_spec, lab, lab_spec):
    sd = fixtures.read_sdtm(messy_sdtm)
    assert (sd["DM"]["ARMCD"].str.strip() != sd["DM"]["ARMCD"]).sum() > 100  # the mess is there
    res = graph.run(pipelines.lab_study_graph(), sd)
    names = {n["name"]: n["id"] for n in pipelines.lab_study_graph()["nodes"] if n.get("name")}
    p_adsl, p_adae, p_adlb = (res.values[names[k]] for k in ("adsl", "adae", "adlb"))
    # production: the same datasets as from the clean SDTM
    pd.testing.assert_frame_equal(p_adsl, adsl)
    pd.testing.assert_frame_equal(p_adae, adae)
    pd.testing.assert_frame_equal(p_adlb, lab)
    # QC, reading the messy files with its regular expression: PASS on all three
    q = qc.qc_adsl(messy_sdtm)
    for prod, sp, key, qrows in ((p_adsl, spec, ("USUBJID",), q), (p_adae, adae_spec, ("USUBJID", "AESEQ"), qc.qc_adae(messy_sdtm, q)),
                                 (p_adlb, lab_spec, ("USUBJID", "LBSEQ"), qc.qc_adlb(messy_sdtm, q))):
        r = qc.compare(qc.normalize_prod(prod, sp, key=key), qrows, [v["name"] for v in sp["variables"]])
        assert r["verdict"] == "PASS", qc.compare_report(r)


def test_qc_reads_codes_with_a_regular_expression():
    assert qc._EDGE.pattern.startswith("^[") and qc._code("  arm a\t") == "ARM A" and qc._code("\u00a0f ") == "F"
    assert qc._clean("   ") is None and qc._clean(" A: Drug X ") == "A: Drug X" and qc._code(None) is None


# ---- the study's drawn ADLB (the TLG Catalog's): sensible too ----------------------------------------------

def test_the_studys_adlb_is_sensible():
    from zeal.tlg import data
    lb = data.study()["ADLB"]
    assert ((lb["CHG"] - (lb["AVAL"] - lb["BASE"])).abs().fillna(0) < 1e-9).all()
    assert lb.groupby(["USUBJID", "PARAMCD"])["ABLFL"].apply(lambda x: (x == "Y").sum()).eq(1).all()
    b = lb[lb["ABLFL"] == "Y"].set_index(["USUBJID", "PARAMCD"])
    m = lb.join(b[["AVAL", "ANRIND"]].rename(columns={"AVAL": "_b", "ANRIND": "_bnr"}), on=["USUBJID", "PARAMCD"])
    assert (m["BASE"] == m["_b"]).all() and (m["BNRIND"].astype(str) == m["_bnr"].astype(str)).all()
    hi, lo = lb["AVAL"] > lb["ANRHI"], lb["AVAL"] < lb["ANRLO"]
    assert (lb.loc[hi, "ANRIND"] == "HIGH").all() and (lb.loc[lo, "ANRIND"] == "LOW").all()
    assert (lb["AVAL"] > 0).all() and set(lb["USUBJID"]) <= set(data.study()["ADSL"]["USUBJID"])
