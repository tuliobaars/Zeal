# SPDX-License-Identifier: MIT
"""test-ard.R: the canvas as an Analysis Results Dataset (zeal.codegen.ard,
zeal.ard): {cards} for the statistics, {gtsummary} for the display; the
numbers recomputed independently (pandas) on the data the script prepared."""
import re

import numpy as np
import pandas as pd
import pytest

from zeal import ard as Z
from zeal.codegen import ard as cg
from zeal.codegen.deck import template_graph
from zeal.r.graph import graph_from_code
from zeal.r.parse import parse
from zeal.tlg import library
from zeal.tlg import run as tlgrun

CATALOG = {t["id"]: t for t in library.templates()}


def cards_of(code, **kw):
    return cg.cards_code(graph_from_code(code), **kw)


def lines(x):
    return x.split("\n")


def template_ard(tid, **kw):
    return cg.translate(template_graph(CATALOG[tid]), **kw)


@pytest.fixture(scope="module")
def data():
    from zeal.tlg import data as tdata
    return tdata.study()


def run_template(tid, data):
    r = Z.ard_run(cg.cards_code(template_graph(CATALOG[tid])), data, display=False)
    assert r["error"] is None, f"{tid}: {r['error']}"
    r["flat"] = Z.ard_flat(r["env"]["ard_result"])
    return r


def pdf(x):
    return tlgrun.as_pandas(x)


def lv(s):
    """levels(factor(x)): the values there, in the factor's order (R's data had no empty arm)."""
    seen = {str(v) for v in s.dropna()}
    if isinstance(s.dtype, pd.CategoricalDtype):
        return [str(c) for c in s.cat.categories if str(c) in seen]
    return sorted(seen)


# ---- the translation ---------------------------------------------------------------------------------

def test_every_template_translates_the_script_is_valid_r_and_leaves_rtables_behind():
    """R: test-ard.R › every template translates; the script is valid R and leaves rtables behind"""
    full = []
    for tid, t in CATALOG.items():
        r = template_ard(tid)
        assert isinstance(r["code"], str) and "could not be translated" not in r["code"], tid
        parse(r["code"])
        l = lines(r["code"])
        assert not any(re.match(r"^library\((rtables|rlistings)\)", x) for x in l), tid
        assert not any(re.search(r"\bbuild_table\(|\bbasic_table\(", x) and not x.startswith("#") for x in l), tid
        if t["type"] == "Table" and r["todo"] == 0:
            full.append(tid)
    assert len(full) >= 55
    for tid in ("AET01", "AET01_AESI", "AET02", "AET03", "AET04", "AET10", "CMT01A", "DMT01", "DST01",
                "ENROLLMENT01", "EGT03", "EXT01", "LBT01", "LBT04", "VST02", "PKPT03"):
        assert tid in full, tid


def test_tables_become_cards_calls_hierarchies_denominators_total_column_sorting():
    """R: test-ard.R › tables become cards calls: hierarchies, denominators, total column, sorting"""
    l = lines(template_ard("AET02")["code"])
    assert "ard_result_1 <- cards::ard_stack_hierarchical(" in l
    assert "  variables = c(AEBODSYS, AEDECOD)," in l
    assert {"  by = ACTARM,", "  id = USUBJID,", "  denominator = adsl,", "  overall = TRUE,", "  over_variables = TRUE,"} <= set(l)
    assert '    sort = list(AEBODSYS ~ "descending", AEDECOD ~ "descending")' in l
    assert "    cards::ard_tabulate_rows(strata = AEBODSYS)," in l
    assert "  cards::ard_tabulate(adsl, variables = ACTARM)," in l
    assert "ard_result <- cards::bind_ard(ard_result_n, ard_result_1, ard_result_2)" in l
    assert "tbl_result <- gtsummary::tbl_ard_hierarchical(" in l
    assert 'adae <- ADAE %>% filter(SAFFL == "Y", ANL01FL == "Y") %>% tern::df_explicit_na()' in l
    assert "library(tern)" not in l
    assert "cards::filter_ard_hierarchical(p >= 0.05)" in template_ard("AET10")["code"]
    a1 = template_ard("AET01")["code"]
    assert "~any(.x, na.rm = TRUE)" in a1 and "cards::ard_tabulate_value(" in a1 and "dplyr::mutate(..any_record.. = TRUE)" in a1
    a4 = template_ard("AET04")["code"]
    assert "dplyr::slice_max(AETOXGR, by = USUBJID, n = 1L, with_ties = FALSE)" in a4
    assert "    by = c(USUBJID, AEBODSYS, AEDECOD)," in lines(a4)
    assert '`Grade 3-4` = AETOXGR %in% c("3", "4")' in a4
    assert 'dplyr::filter(EOSSTT %in% "DISCONTINUED")' in template_ard("DST01")["code"]
    assert 'dplyr::if_else(any(BNRIND %in% "LOW"), NA, any(ANRIND %in% "LOW"))' in template_ard("LBT04")["code"]
    assert "denominator = dplyr::select(adeg, ARM)" in template_ard("EGT03")["code"]


def test_statistics_follow_the_column_types_of_the_run_or_are_decided_when_the_code_runs():
    """R: test-ard.R › statistics follow the column types of the run, or are decided when the code runs"""
    g = template_graph(CATALOG["DMT01"])
    assert "& where(is.numeric)" in cg.cards_code(g)
    bt = next(n for n in g["nodes"] if n.get("fn") == "build_table")
    df_id = next(a["ref"] for a in bt["args"] if a.get("name") == "df")
    types = {"AGE": "num", "BMRKR1": "num", "AGEGR1": "fct", "SEX": "fct", "ETHNIC": "fct", "RACE": "fct", "COUNTRY": "fct", "BMRKR2": "fct"}
    typed = cg.cards_code(g, status={df_id: {"schema": [{"n": k, "t": v} for k, v in types.items()]}})
    assert "variables = c(AGE, BMRKR1)" in typed
    assert "variables = c(AGEGR1, SEX, ETHNIC, RACE, COUNTRY, BMRKR2)" in typed
    assert 'summaries = c("N", "mean", "sd", "median", "min", "max")' in typed
    pk = template_ard("PKPT03")["code"]
    assert "geom_mean = function(x)" in pk and "strata = c(ARM, PARAM)" in pk


def test_what_has_no_cards_translation_is_a_todo_with_its_r_code_never_dropped():
    """R: test-ard.R › what has no cards translation is a TODO with its R code, never dropped"""
    r = template_ard("COXT01")
    assert r["todo"] > 0
    assert "# TODO: summarize_coxreg() has no {cards} translation yet" in r["code"]
    assert "#   R: summarize_coxreg(variables = variables)" in r["code"]
    assert "library(tern)" in r["code"]
    assert "A listing shows rows, not statistics" in template_ard("AEL02")["code"]
    assert "library(ggplot2)" in template_ard("BRG01")["code"]
    assert 'x <- ADSL %>% filter(SAFFL == "Y") %>% my_step(AGE)' in cards_of('x <- ADSL %>% filter(SAFFL == "Y") %>% my_step(AGE)')


# ---- the numbers -----------------------------------------------------------------------------------------

def test_aet02_patients_and_events_in_all_per_body_system_and_per_term(data):
    """R: test-ard.R › AET02: patients and events in all, per body system and per term"""
    r = run_template("AET02", data)
    adsl, adae = pdf(r["env"]["adsl"]), pdf(r["env"]["adae"])
    f = r["flat"]
    for arm in lv(adsl["ACTARM"]):
        g = {"ACTARM": arm}
        ae = adae[adae["ACTARM"].astype(str) == arm]
        assert Z.ard_get(f, "..ard_hierarchical_overall..", stat="n", groups=g) == ae["USUBJID"].nunique()
        assert Z.ard_get(f, "..ard_hierarchical_overall..", stat="N", groups=g) == (adsl["ACTARM"].astype(str) == arm).sum()
        assert Z.ard_get(f, "..row_count..", groups=g) == len(ae)
        for soc in ae["AEBODSYS"].astype(str).unique():
            ins = ae["AEBODSYS"].astype(str) == soc
            assert Z.ard_get(f, "AEBODSYS", soc, groups=g) == ae.loc[ins, "USUBJID"].nunique(), soc
            assert Z.ard_get(f, "..row_count..", groups=dict(g, AEBODSYS=soc)) == ins.sum(), soc
            for pt in ae.loc[ins, "AEDECOD"].astype(str).unique():
                assert Z.ard_get(f, "AEDECOD", pt, groups=dict(g, AEBODSYS=soc)) == \
                    ae.loc[ins & (ae["AEDECOD"].astype(str) == pt), "USUBJID"].nunique(), pt
    assert Z.ard_get(f, "..ard_hierarchical_overall..", stat="n") == adae["USUBJID"].nunique()
    assert Z.ard_get(f, "..ard_hierarchical_overall..", stat="N") == len(adsl)
    assert Z.ard_get(f, "..row_count..") == len(adae)


def test_aet01_patients_with_each_flag_dmt01_summary_statistics_and_counts(data):
    """R: test-ard.R › AET01: patients with each flag; DMT01: summary statistics and counts"""
    r = run_template("AET01", data)
    adsl, adae = pdf(r["env"]["adsl"]), pdf(r["env"]["adae"])
    for arm in lv(adsl["ACTARM"]):
        ae = adae[adae["ACTARM"].astype(str) == arm]
        for fl in ("FATAL", "SER", "WD", "REL", "SEV"):
            assert Z.ard_get(r["flat"], fl, True, groups={"ACTARM": arm}) == ae.loc[ae[fl] == True, "USUBJID"].nunique(), fl  # noqa: E712
            assert Z.ard_get(r["flat"], fl, True, stat="N", groups={"ACTARM": arm}) == (adsl["ACTARM"].astype(str) == arm).sum()
        assert Z.ard_get(r["flat"], "..any_record..", True, groups={"ACTARM": arm}) == ae["USUBJID"].nunique()
    d = run_template("DMT01", data)
    adsl = pdf(d["env"]["adsl"])
    for arm in lv(adsl["ACTARM"]):
        x = adsl[adsl["ACTARM"].astype(str) == arm]
        g = {"ACTARM": arm}
        age = x["AGE"].dropna().astype(float)
        if not len(age):
            continue  # an arm without patients (a factor level): nothing to compare
        assert Z.ard_get(d["flat"], "AGE", stat="mean", groups=g) == pytest.approx(age.mean())
        assert Z.ard_get(d["flat"], "AGE", stat="sd", groups=g) == pytest.approx(age.std())
        assert Z.ard_get(d["flat"], "AGE", stat="N", groups=g) == len(age)
        for s in lv(x["SEX"]):
            n = (x["SEX"].astype(str) == s).sum()
            assert Z.ard_get(d["flat"], "SEX", s, groups=g) == n, s
            assert Z.ard_get(d["flat"], "SEX", s, stat="p", groups=g) == pytest.approx(n / len(x)), s
    assert Z.ard_get(d["flat"], "AGE", stat="median") == pytest.approx(adsl["AGE"].dropna().astype(float).median())


def test_aet04_patients_by_their_worst_grade_aet10_terms_in_at_least_5pct_of_an_arm(data):
    """R: test-ard.R › AET04: patients by their worst grade; AET10: terms in at least 5% of an arm"""
    r = run_template("AET04", data)
    adsl, adae = pdf(r["env"]["adsl"]), pdf(r["env"]["adae"])
    grades = lv(adae["AETOXGR"])
    worst = adae.assign(g=adae["AETOXGR"].astype(str).map(lambda v: grades.index(v) + 1)).groupby(["USUBJID"], observed=False).agg(
        g=("g", "max"), ACTARM=("ACTARM", "first"))
    for arm in lv(adsl["ACTARM"]):
        w = worst.loc[worst["ACTARM"].astype(str) == arm, "g"]
        for k, gr in enumerate(grades, start=1):
            assert Z.ard_get(r["flat"], "AETOXGR", gr, groups={"ACTARM": arm}) == (w == k).sum(), gr
        assert Z.ard_get(r["flat"], "Grade 3-4", True, groups={"ACTARM": arm}) == w.map(lambda k: grades[k - 1] in ("3", "4")).sum()
    t10 = run_template("AET10", data)
    adsl, adae = pdf(t10["env"]["adsl"]), pdf(t10["env"]["adae"])
    n_arm = adsl["ACTARM"].astype(str).value_counts()
    pct = {}
    for pt, x in adae.groupby(adae["AEDECOD"].astype(str)):
        pct[pt] = max(x.loc[x["ACTARM"].astype(str) == a, "USUBJID"].nunique() / n for a, n in n_arm.items() if n)
    kept = set(t10["flat"].loc[t10["flat"]["variable"] == "AEDECOD", "variable_level"])
    assert kept == {k for k, v in pct.items() if v >= 0.05}


def test_dst01_enrollment01_cmt01a_row_groups_their_filters_counts_and_order(data):
    """R: test-ard.R › DST01, ENROLLMENT01, CMT01A: row groups, their filters, counts and order"""
    r = run_template("DST01", data)
    adsl = pdf(r["env"]["adsl"])
    disc = adsl[adsl["EOSSTT"].astype(str) == "DISCONTINUED"]
    for arm in lv(adsl["ARM"]):
        g = {"ARM": arm}
        for v in adsl["EOSSTT"].astype(str).unique():
            assert Z.ard_get(r["flat"], "EOSSTT", v, groups=g) == ((adsl["ARM"].astype(str) == arm) & (adsl["EOSSTT"].astype(str) == v)).sum()
        for why in disc["DCSREAS"].dropna().astype(str).unique():
            assert Z.ard_get(r["flat"], "DCSREAS", why, groups=dict(g, EOSSTT="DISCONTINUED")) == \
                ((disc["ARM"].astype(str) == arm) & (disc["DCSREAS"].astype(str) == why)).sum(), why
    f = r["flat"]
    assert not ((f["variable"] == "DCSREAS") & f["group2_level"].notna() & (f["group2_level"] != "DISCONTINUED")).any()
    e = run_template("ENROLLMENT01", data)
    adsl = pdf(e["env"]["adsl"])
    for arm in lv(adsl["ARM"]):
        x = adsl[adsl["ARM"].astype(str) == arm]
        for reg in x["REGION1"].astype(str).unique():
            assert Z.ard_get(e["flat"], "REGION1", reg, groups={"ARM": arm}) == (x["REGION1"].astype(str) == reg).sum()
            for cty in x.loc[x["REGION1"].astype(str) == reg, "COUNTRY"].astype(str).unique():
                assert Z.ard_get(e["flat"], "COUNTRY", cty, groups={"ARM": arm, "REGION1": reg}) == \
                    ((x["REGION1"].astype(str) == reg) & (x["COUNTRY"].astype(str) == cty)).sum()
    cm = run_template("CMT01A", data)
    adcm = pdf(cm["env"]["adcm"])
    ff = cm["flat"]
    order_ard = list(dict.fromkeys(ff.loc[(ff["variable"] == "ATC2") & (ff["stat_name"] == "n"), "variable_level"]))
    n_pat = adcm.groupby(adcm["ATC2"].astype(str))["USUBJID"].nunique()
    assert [n_pat[o] for o in order_ard] == sorted(n_pat.values, reverse=True)


def test_lbt01_egt03_statistics_within_row_groups_row_percentages(data):
    """R: test-ard.R › LBT01, EGT03: statistics within row groups; row percentages"""
    r = run_template("LBT01", data)
    adlb = pdf(r["env"]["adlb"])
    cells = adlb[["PARAM", "AVISIT", "ACTARM"]].astype(str).drop_duplicates().head(12)
    for _, c in cells.iterrows():
        x = adlb[(adlb["PARAM"].astype(str) == c.PARAM) & (adlb["AVISIT"].astype(str) == c.AVISIT) & (adlb["ACTARM"].astype(str) == c.ACTARM)]
        g = {"ACTARM": c.ACTARM, "PARAM": c.PARAM, "AVISIT": c.AVISIT}
        assert Z.ard_get(r["flat"], "AVAL", stat="mean", groups=g) == pytest.approx(x["AVAL"].astype(float).mean())
        assert Z.ard_get(r["flat"], "AVAL", stat="N", groups=g) == x["AVAL"].notna().sum()
        if x["CHG"].notna().any():
            assert Z.ard_get(r["flat"], "CHG", stat="max", groups=g) == pytest.approx(x["CHG"].astype(float).max())
    e = run_template("EGT03", data)
    adeg = pdf(e["env"]["adeg"])
    for arm in adeg["ARM"].astype(str).unique():
        x = adeg[adeg["ARM"].astype(str) == arm]
        for col in x["ANRIND"].astype(str).unique():
            for b in x["BNRIND"].astype(str).unique():
                g = {"ANRIND": col, "ARM": arm}
                assert Z.ard_get(e["flat"], "BNRIND", b, groups=g) == ((x["ANRIND"].astype(str) == col) & (x["BNRIND"].astype(str) == b)).sum()
                assert Z.ard_get(e["flat"], "BNRIND", b, stat="N", groups=g) == len(x)  # tern's denom = "N_row"


def test_vst02_lbt04_patients_with_low_high_values_baseline_abnormalities_left_out(data):
    """R: test-ard.R › VST02, LBT04: patients with low / high values, baseline abnormalities left out"""
    def abnormal(x, val, exclude_base):
        ids = x["USUBJID"].astype(str)
        base = x["BNRIND"].astype(str).eq(val).groupby(ids).any()
        keep = ~base if exclude_base else base | True
        hit = x["ANRIND"].astype(str).eq(val).groupby(ids).any()
        kept = keep[keep].index
        return int(hit[kept].sum()), len(kept)
    for tid in ("VST02", "LBT04"):
        r = run_template(tid, data)
        d = pdf(r["env"]["advs" if tid == "VST02" else "adlb"])
        rows = ["PARAM"] if tid == "VST02" else ["LBCAT", "PARAM"]
        cells = d[["ACTARM"] + rows].astype(str).drop_duplicates().head(8)
        for _, c in cells.iterrows():
            sel = np.logical_and.reduce([d[k].astype(str) == c[k] for k in cells.columns])
            g = {k: c[k] for k in cells.columns}
            for lab in ("Low", "High"):
                n, N = abnormal(d[sel], lab.upper(), tid == "LBT04")
                assert Z.ard_get(r["flat"], lab, True, groups=g) == n, (tid, lab)
                assert Z.ard_get(r["flat"], lab, True, stat="N", groups=g) == N, (tid, lab)


def test_the_ard_matches_the_rtables_table_of_the_tlg_catalog(data):
    """R: test-ard.R › the ARD matches the rtables table of the TLG Catalog (tern)"""
    for tid in ("AET02", "AET01"):
        _, tbl = tlgrun.run_code(CATALOG[tid]["code"], data)
        r = run_template(tid, data)
        label = "Total number of patients with at least one adverse event" if tid == "AET02" else "Total number of patients with at least one AE"
        row = next(x for x in tbl.to_rows() if x["label"].strip() == label)
        counts = [int(c.split(" ")[0]) for c in row["cells"]]
        arms = [c.label for c in tbl.cols if c.label != "All Patients"]
        v = "..ard_hierarchical_overall.." if tid == "AET02" else "..any_record.."
        lvl = True if tid == "AET01" else None
        ard_n = [Z.ard_get(r["flat"], v, lvl, groups={"ACTARM": a}) for a in arms] + [Z.ard_get(r["flat"], v, lvl)]
        assert counts == ard_n, tid


def test_ard_code_and_ard_the_ard_of_r_code_or_of_a_tlg_catalog_output(tmp_path):
    """R: test-ard.R › ard_code() and ard(): the ARD of R code or of a TLG Catalog output"""
    assert Z.ard_code("aet02") == cg.cards_code(template_graph(CATALOG["AET02"]))
    code = 'lyt <- basic_table() %>% split_cols_by("ARM") %>% analyze_vars(c("AGE", "SEX"))\nresult <- build_table(lyt, ADSL)'
    assert "cards::ard_summary(" in Z.ard_code(code)
    with pytest.raises(Z.ARDError, match="must be R code"):
        Z.ard_code(1)
    f = tmp_path / "prog.R"
    f.write_text(code)
    assert Z.ard_code(str(f)) == Z.ard_code(code)
    d = {"ADSL": pd.DataFrame({"USUBJID": [f"S{i}" for i in range(1, 7)], "ARM": ["A", "B"] * 3, "AGE": [30, 41, 52, 33, 44, 55],
                               "SEX": ["F", "M", "F", "F", "M", "M"]})}
    a = Z.ard(code, d)
    flat = Z.ard_flat(a)
    assert Z.ard_get(flat, "AGE", stat="mean", groups={"ARM": "A"}) == pytest.approx(np.mean([30, 52, 44]))
    assert Z.ard_get(flat, "SEX", "F", groups={"ARM": "B"}) == 1
    with pytest.raises(Z.ARDError, match="no table"):
        Z.ard("x <- ADSL %>% filter(AGE > 1)", d)


def test_running_the_ard_code_errors_are_reported_a_display_problem_never_hides_the_ard():
    """R: test-ard.R › running the ARD code: errors are reported, a display problem never hides the ARD"""
    d = {"ADSL": pd.DataFrame({"USUBJID": ["a", "b", "c"], "ARM": ["X", "Y", "Y"], "AGE": [30, 40, 50]})}
    ok = Z.ard_run("ard_x <- cards::ard_summary(ADSL, variables = AGE, by = ARM)\ntbl_x <- stop('no display')", d)
    assert ok["error"] is None and ok["ards"] == ["ard_x"]
    assert "no display" in ok["display_errors"]["tbl_x"]
    bad = Z.ard_run("ard_x <- cards::ard_summary(ADSL, variables = NOPE)", d)
    assert bad["error"].startswith("ard_x: ")
    assert "not valid R code" in Z.ard_run("ard_x <- (", d)["error"]
    flat = Z.ard_flat(ok["env"]["ard_x"])
    assert {"group1", "group1_level", "variable", "stat_name", "stat", "stat_fmt"} <= set(flat.columns)
    assert Z.ard_get(flat, "AGE", stat="mean", groups={"ARM": "Y"}) == 45
