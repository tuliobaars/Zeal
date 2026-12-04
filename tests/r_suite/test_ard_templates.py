# SPDX-License-Identifier: MIT
"""test-ard-templates.R: the TLG Catalog's outputs written with {cards} +
{gtsummary}: DMT01_ARD, AET01_ARD, AET02_ARD, DST01_ARD give exactly the
numbers of DMT01, AET01, AET02 and DST01 (tern / rtables): recomputed
independently (pandas), against the ARD translated from the tern code, and
against the rtables tables themselves, cell by cell; on the bundled study
and on a sample study."""
import re

import numpy as np
import pandas as pd
import pytest

from zeal import ard as Z
from zeal import studies
from zeal.codegen import ard as cg
from zeal.codegen.deck import template_graph
from zeal.r.graph import compile_r
from zeal.r.parse import parse
from zeal.tlg import data as tdata
from zeal.tlg import library
from zeal.tlg import run as tlgrun
from zeal.tlg.lib import gtsummary
from zeal.tlg.lib.cards import ARD

CATALOG = {t["id"]: t for t in library.templates()}
NATIVE = {"DMT01_ARD": "DMT01", "AET01_ARD": "AET01", "AET02_ARD": "AET02", "DST01_ARD": "DST01"}


@pytest.fixture(scope="module")
def sets():
    d = tdata.study()
    return {"bundled": d, "cardiology": studies.study_apply({"datasets": d, "meta": {}}, {"id": "cardiology", "seed": 11})["datasets"]}


def run_ard_code(code, data):
    r = Z.ard_run(code, data, display=False)
    assert r["error"] is None, r["error"]
    r["flat"] = Z.ard_flat(r["env"]["ard_result"])
    return r


def run_native(tid, data):
    return run_ard_code(CATALOG[tid]["code"], data)


def arms(s):
    seen = {str(v) for v in s.dropna()}
    return [str(c) for c in s.cat.categories if str(c) in seen] if isinstance(s.dtype, pd.CategoricalDtype) else sorted(seen)


def keyed(flat):
    gcols = [c for c in flat.columns if c.startswith("group") and not c.endswith("_level")]
    return flat.assign(_key=flat.apply(lambda r: "|".join(sorted(f"{r[g]}={r[g + '_level']}" for g in gcols if r[g] is not None and r[g] == r[g])), axis=1))


# ---- the entries -------------------------------------------------------------------------------------------

def test_four_outputs_written_with_cards_gtsummary_each_the_ard_of_a_tern_output():
    """R: test-ard-templates.R › four outputs written with cards + gtsummary, each the ARD of a tern output"""
    topic = library.topics()[0]
    assert topic == "ARD \u00b7 cards + gtsummary"
    assert [t["id"] for t in library.templates() if t["topic"] == topic] == list(NATIVE)
    for tid, legacy in NATIVE.items():
        e = CATALOG[tid]
        assert e["legacy"] == legacy and legacy in CATALOG
        assert e["type"] == "Table" and e["packages"] == ["cards", "gtsummary"]
        assert "pharmaverse.github.io/cards" in e["url"]
        l = e["code"].split("\n")
        assert any(x.startswith("ard_result <- ") for x in l), tid
        assert any(x.startswith("result <- tbl_ard_") for x in l), tid
        assert not any(re.search("tern|rtables|df_explicit_na|build_table", x) for x in l), tid
        assert set(e["datasets"]) <= set(CATALOG[legacy]["datasets"]), tid
        tr = cg.translate(template_graph(e))
        assert tr.get("native") is True and tr["todo"] == 0
        assert {k: tr["tables"][0][k] for k in ("var", "ard", "tbl")} == {"var": "result", "ard": "ard_result", "tbl": "result"}
        assert Z.coverage(e)["status"] == "native"
        assert "ARD \u00b7 native" in Z.chip(Z.coverage(e))
        # opened on the canvas, the code is the same code
        assert parse(compile_r(template_graph(e))["code"]).exprs == parse(e["code"]).exprs, tid
    assert Z.tlg_kind(gtsummary.GTable(columns=[], body=[])) == "gtsummary"
    assert Z.tlg_kind(ARD([])) == "ard"


def test_the_ard_code_runs_without_the_display_and_skips_only_the_display(sets):
    """R: test-ard-templates.R › the ARD code runs without the display packages, and skips only the display"""
    r = Z.ard_run(CATALOG["DST01_ARD"]["code"], {"ADSL": sets["bundled"]["ADSL"]})
    assert r["error"] is None
    assert {"ard_result", "ard_status", "ard_reasons"} <= set(r["ards"])
    assert "result" in r["tables"] and r["display_errors"] == {} and r["missing"] == []


def test_the_catalog_shows_a_native_outputs_ard_its_code_without_the_display(sets):
    """R: test-ard-templates.R › without {gtsummary}, the catalog shows a native output's ARD (its code without the display)"""
    code = Z.ard_only_code(CATALOG["AET02_ARD"]["code"])
    parse(code)
    assert not re.search(r"gtsummary|tbl_ard_|^result <- tbl", code, re.M)
    assert "# Number of AEs: in all and per system organ class" in code
    assert "ard_result <- bind_ard(ard_patients, ard_events)" in code
    assert code.endswith("\nresult <- ard_result\n")
    # Zeal's runtime always has {gtsummary}: the display runs too, and the ARD-only code gives the ARD
    _, res = tlgrun.run_code(code, sets["bundled"])
    assert isinstance(res, ARD)


# ---- 1. recomputed independently -------------------------------------------------------------------------

def test_dmt01_ard_summary_statistics_and_counts_by_arm_and_for_all_patients(sets):
    """R: test-ard-templates.R › DMT01_ARD: summary statistics and counts, by arm and for all patients"""
    for nm, d in sets.items():
        r = run_native("DMT01_ARD", d)
        adsl = d["ADSL"][d["ADSL"]["SAFFL"] == "Y"]
        for arm in arms(adsl["ACTARM"]) + [None]:
            g = {"ACTARM": arm} if arm else {}
            x = adsl[adsl["ACTARM"].astype(str) == arm] if arm else adsl
            for v in ("AGE", "BMRKR1"):
                y = x[v].dropna().astype(float)
                assert Z.ard_get(r["flat"], v, stat="N", groups=g) == len(y)
                for st, val in (("mean", y.mean()), ("sd", y.std()), ("median", y.median()), ("min", y.min()), ("max", y.max())):
                    assert Z.ard_get(r["flat"], v, stat=st, groups=g) == pytest.approx(val), (nm, arm, v, st)
            for v in ("AGEGR1", "SEX", "ETHNIC", "RACE", "COUNTRY", "BMRKR2"):
                for lv in x[v].dropna().astype(str).unique():
                    n = (x[v].astype(str) == lv).sum()
                    assert Z.ard_get(r["flat"], v, lv, groups=g) == n, (nm, arm, v, lv)
                    assert Z.ard_get(r["flat"], v, lv, stat="p", groups=g) == pytest.approx(n / x[v].notna().sum())
        assert Z.ard_get(r["flat"], "..ard_total_n..", stat="N") == len(adsl)


MODIFIED = ["DRUG INTERRUPTED", "DOSE INCREASED", "DOSE REDUCED"]
FLAGS = {
    "ANY": lambda a: np.ones(len(a), bool), "FATAL": lambda a: a["AESDTH"] == "Y", "SER": lambda a: a["AESER"] == "Y",
    "SERWD": lambda a: (a["AESER"] == "Y") & (a["AEACN"] == "DRUG WITHDRAWN"),
    "SERDSM": lambda a: (a["AESER"] == "Y") & a["AEACN"].isin(MODIFIED), "RELSER": lambda a: (a["AESER"] == "Y") & (a["AEREL"] == "Y"),
    "WD": lambda a: a["AEACN"] == "DRUG WITHDRAWN", "DSM": lambda a: a["AEACN"].isin(MODIFIED), "REL": lambda a: a["AEREL"] == "Y",
    "RELWD": lambda a: (a["AEREL"] == "Y") & (a["AEACN"] == "DRUG WITHDRAWN"),
    "RELDSM": lambda a: (a["AEREL"] == "Y") & a["AEACN"].isin(MODIFIED), "SEV": lambda a: a["AESEV"] == "SEVERE",
}


def test_aet01_ard_patients_with_each_kind_of_ae_the_number_of_aes(sets):
    """R: test-ard-templates.R › AET01_ARD: patients with each kind of AE, the number of AEs"""
    for nm, d in sets.items():
        r = run_native("AET01_ARD", d)
        adsl = d["ADSL"][d["ADSL"]["SAFFL"] == "Y"]
        adae = d["ADAE"][(d["ADAE"]["SAFFL"] == "Y") & (d["ADAE"]["ANL01FL"] == "Y")]
        for arm in arms(adsl["ACTARM"]) + [None]:
            g = {"ACTARM": arm} if arm else {}
            ids = adsl["USUBJID"] if not arm else adsl.loc[adsl["ACTARM"].astype(str) == arm, "USUBJID"]
            ae = adae[adae["USUBJID"].isin(ids)]
            for f, fn in FLAGS.items():
                n = ae.loc[np.asarray(fn(ae), bool), "USUBJID"].nunique()
                assert Z.ard_get(r["flat"], f, True, groups=g) == n, (nm, arm, f)
                assert Z.ard_get(r["flat"], f, True, stat="N", groups=g) == len(ids)
                assert Z.ard_get(r["flat"], f, True, stat="p", groups=g) == pytest.approx(n / len(ids))
            assert Z.ard_get(r["flat"], "N_AE", stat="sum", groups=g) == len(ae)


def test_aet02_ard_patients_and_aes_in_all_per_body_system_and_per_term_the_most_frequent_first(sets):
    """R: test-ard-templates.R › AET02_ARD: patients and AEs in all, per body system and per term; the most frequent first"""
    for nm, d in sets.items():
        r = run_native("AET02_ARD", d)
        f = keyed(r["flat"])
        adsl = d["ADSL"][d["ADSL"]["SAFFL"] == "Y"]
        adae = d["ADAE"][(d["ADAE"]["SAFFL"] == "Y") & (d["ADAE"]["ANL01FL"] == "Y")]
        for arm in arms(adsl["ACTARM"]) + [None]:
            g = {"ACTARM": arm} if arm else {}
            ae = adae[adae["ACTARM"].astype(str) == arm] if arm else adae
            n_arm = (adsl["ACTARM"].astype(str) == arm).sum() if arm else len(adsl)
            assert Z.ard_get(f, "..ard_hierarchical_overall..", True, groups=g) == ae["USUBJID"].nunique()
            assert Z.ard_get(f, "..ard_hierarchical_overall..", True, stat="N", groups=g) == n_arm
            assert Z.ard_get(f, "..row_count..", groups=g) == len(ae)
            for soc in ae["AEBODSYS"].astype(str).unique():
                ins = ae["AEBODSYS"].astype(str) == soc
                assert Z.ard_get(f, "AEBODSYS", soc, groups=g) == ae.loc[ins, "USUBJID"].nunique()
                assert Z.ard_get(f, "AEBODSYS", soc, stat="N", groups=g) == n_arm
                assert Z.ard_get(f, "..row_count..", groups=dict(g, AEBODSYS=soc)) == ins.sum()
                for pt in ae.loc[ins, "AEDECOD"].astype(str).unique():
                    assert Z.ard_get(f, "AEDECOD", pt, groups=dict(g, AEBODSYS=soc)) == \
                        ae.loc[ins & (ae["AEDECOD"].astype(str) == pt), "USUBJID"].nunique()
        # body systems: the most patients (all columns) first
        socs = list(dict.fromkeys(f.loc[(f["variable"] == "AEBODSYS") & (f["stat_name"] == "n") & ~f["_key"].str.contains("ACTARM"), "variable_level"]))
        n_soc = [adae.loc[adae["AEBODSYS"].astype(str) == s_, "USUBJID"].nunique() for s_ in socs]
        assert n_soc == sorted(n_soc, reverse=True), nm


def test_dst01_ard_study_and_treatment_status_reasons_for_discontinuation(sets):
    """R: test-ard-templates.R › DST01_ARD: study and treatment status, reasons for discontinuation (N: all patients)"""
    for nm, d in sets.items():
        r = run_native("DST01_ARD", d)
        adsl = d["ADSL"]
        for arm in arms(adsl["ARM"]) + [None]:
            g = {"ARM": arm} if arm else {}
            x = adsl[adsl["ARM"].astype(str) == arm] if arm else adsl
            for v in ("EOSSTT", "EOTSTT"):
                if v not in x:
                    continue
                for lv in x[v].dropna().astype(str).unique():
                    assert Z.ard_get(r["flat"], v, lv, groups=g) == (x[v].astype(str) == lv).sum(), (nm, arm, v, lv)
                    # N: all patients, when none lacks the value ({cards} counts the values there: Zeal's
                    # never-dosed patient has no EOTSTT, R's data had no such patient)
                    assert Z.ard_get(r["flat"], v, lv, stat="N", groups=g) == x[v].notna().sum()
            disc = x[x["EOSSTT"].astype(str) == "DISCONTINUED"]
            for why in disc["DCSREAS"].dropna().astype(str).unique():
                assert Z.ard_get(r["flat"], "DCSREAS", why, groups=g) == (disc["DCSREAS"].astype(str) == why).sum()
                assert Z.ard_get(r["flat"], "DCSREAS", why, stat="N", groups=g) == len(x)


# ---- 2. against the ARD translated from the tern code ------------------------------------------------------

def test_each_native_ard_has_the_numbers_of_the_ard_translated_from_its_tern_output(sets):
    """R: test-ard-templates.R › each native ARD has the numbers of the ARD translated from its tern output"""
    stats = {"n", "N", "p", "mean", "sd", "median", "min", "max"}
    for nm, d in sets.items():
        # variables with missing values: tern shows them as "<Missing>" (df_explicit_na()), {cards} leaves
        # them out of N; R's data had none, Zeal's study has some (BMRKR2, EOTSTT): their N and p are not compared
        missing = {c for c in d["ADSL"].columns if d["ADSL"][c].isna().any()}
        nat = {tid: run_native(tid, d) for tid in NATIVE}
        leg = {tid: run_ard_code(cg.cards_code(template_graph(CATALOG[legacy])), d) for tid, legacy in NATIVE.items()}

        def same(tid, fix=lambda f: f, skip=()):
            a = fix(keyed(leg[tid]["flat"]))
            b = keyed(nat[tid]["flat"])
            a = a[~a["variable"].isin(skip) & a["stat"].notna() & a["stat_name"].isin(stats)
                  & ~(a["variable"].isin(missing) & a["stat_name"].isin({"N", "p"}))]
            ka = a["_key"] + "#" + a["variable"] + "#" + a["variable_level"].astype(str) + "#" + a["stat_name"]
            kb = b["_key"] + "#" + b["variable"] + "#" + b["variable_level"].astype(str) + "#" + b["stat_name"]
            common = sorted(set(ka) & set(kb))
            assert common, (nm, tid)
            va = dict(zip(ka, a["stat"]))
            vb = dict(zip(kb, b["stat"]))
            for k in common:
                assert vb[k] == pytest.approx(va[k]), (nm, tid, k)
            return len(common)
        lf = leg["DMT01_ARD"]["flat"]
        n_dmt = sum(lf["stat_name"].isin(stats) & ~(lf["variable"].isin(missing) & lf["stat_name"].isin({"N", "p"})))
        assert same("DMT01_ARD") >= 0.9 * n_dmt
        assert same("AET02_ARD") > 100

        def undisc(f):
            sel = f["variable"] == "DCSREAS"
            f.loc[sel, "_key"] = f.loc[sel, "_key"].str.replace(r"\|?EOSSTT=DISCONTINUED", "", regex=True)
            return f
        assert same("DST01_ARD", undisc, skip=("EOSSTT_hier",)) > 10
        assert same("AET01_ARD") > 30
        adsl = tlgrun.as_pandas(nat["AET01_ARD"]["env"]["adsl"])
        for arm in arms(adsl["ACTARM"]) + [None]:
            g = {"ACTARM": arm} if arm else {}
            assert Z.ard_get(nat["AET01_ARD"]["flat"], "ANY", True, groups=g) == Z.ard_get(leg["AET01_ARD"]["flat"], "..any_record..", True, groups=g)
            assert Z.ard_get(nat["AET01_ARD"]["flat"], "N_AE", stat="sum", groups=g) == Z.ard_get(leg["AET01_ARD"]["flat"], "..row_count..", groups=g)


# ---- 3. against the rtables tables (tern) --------------------------------------------------------------------

def tern_table(tid, data):
    """The body of an rtables table: row labels and cells, by column header."""
    _, tbl = tlgrun.run_code(CATALOG[tid]["code"], data)
    cols = [c.label for c in tbl.cols]
    rows = tbl.to_rows()
    return {"label": [r["label"].strip() for r in rows], "cells": [dict(zip(cols, [c.strip() for c in r["cells"]])) for r in rows], "cols": cols}


def cell_numbers(x):
    return [float(v) for v in re.findall(r"-?[0-9]+(?:\.[0-9]+)?", x)]


def check_count_cell(cell, n, p, info):
    v = cell_numbers(cell)
    assert int(v[0]) == int(n), info
    if n > 0 and len(v) > 1:
        assert abs(v[1] - 100 * p) <= 0.05 + 1e-8, info


def close(shown, value, info):
    assert abs(shown - value) <= 0.05 + 1e-8, info


def col_groups(col, by):
    return {} if col == "All Patients" else {by: col}


def test_dmt01_ard_has_the_numbers_of_the_dmt01_table_cell_by_cell(sets):
    """R: test-ard-templates.R › DMT01_ARD has the numbers of the DMT01 table, cell by cell"""
    labels = {"Age (yr)": "AGE", "Age group": "AGEGR1", "Sex": "SEX", "Ethnicity": "ETHNIC", "Race": "RACE", "Country": "COUNTRY",
              "Continuous biomarker 1": "BMRKR1", "Categorical biomarker 2": "BMRKR2"}
    for nm, d in sets.items():
        t = tern_table("DMT01", d)
        r = run_native("DMT01_ARD", d)
        var, checked = None, 0
        for lab, cells in zip(t["label"], t["cells"]):
            if lab in labels and all(c == "" for c in cells.values()):
                var = labels[lab]
                continue
            if var is None:
                continue
            for col, cell in cells.items():
                g = col_groups(col, "ACTARM")
                if col != "All Patients" and d["ADSL"].loc[(d["ADSL"]["SAFFL"] == "Y") & (d["ADSL"]["ACTARM"].astype(str) == col)].empty:
                    continue  # an arm without patients in the safety population (a factor level): no ARD group
                v = cell_numbers(cell)
                info = (nm, var, lab, col)
                if var in ("AGE", "BMRKR1"):
                    if lab == "n":
                        assert v[0] == Z.ard_get(r["flat"], var, stat="N", groups=g), info
                    elif lab == "Mean (SD)":
                        close(v[0], Z.ard_get(r["flat"], var, stat="mean", groups=g), info)
                        close(v[1], Z.ard_get(r["flat"], var, stat="sd", groups=g), info)
                    elif lab == "Median":
                        close(v[0], Z.ard_get(r["flat"], var, stat="median", groups=g), info)
                    elif lab == "Min - Max":
                        close(v[0], Z.ard_get(r["flat"], var, stat="min", groups=g), info)
                        close(v[1], Z.ard_get(r["flat"], var, stat="max", groups=g), info)
                elif lab == "n":
                    f = r["flat"]
                    lv = f.loc[(f["variable"] == var) & (f["stat_name"] == "N"), "variable_level"].iloc[0]
                    assert v[0] == Z.ard_get(f, var, lv, stat="N", groups=g), info
                else:
                    check_count_cell(cell, Z.ard_get(r["flat"], var, lab, groups=g), Z.ard_get(r["flat"], var, lab, stat="p", groups=g), info)
                checked += 1
        assert checked > 50, nm


def test_aet01_ard_has_the_numbers_of_the_aet01_table_cell_by_cell(sets):
    """R: test-ard-templates.R › AET01_ARD has the numbers of the AET01 table, cell by cell"""
    rows = {"Total number of patients with at least one AE": "ANY", "Total number of AEs": "N_AE", "AE with fatal outcome": "FATAL",
            "Serious AE": "SER", "Serious AE leading to withdrawal from treatment": "SERWD",
            "Serious AE leading to dose modification/interruption": "SERDSM", "Related Serious AE": "RELSER",
            "AE leading to withdrawal from treatment": "WD", "AE leading to dose modification/interruption": "DSM", "Related AE": "REL",
            "Related AE leading to withdrawal from treatment": "RELWD", "Related AE leading to dose modification/interruption": "RELDSM",
            "Severe AE (at greatest intensity)": "SEV"}
    for nm, d in sets.items():
        t = tern_table("AET01", d)
        r = run_native("AET01_ARD", d)
        assert set(rows) <= set(t["label"]), nm
        for lab, f in rows.items():
            cells = t["cells"][t["label"].index(lab)]
            for col, cell in cells.items():
                if col not in ("All Patients",) and d["ADSL"].loc[(d["ADSL"]["SAFFL"] == "Y") & (d["ADSL"]["ACTARM"].astype(str) == col)].empty:
                    continue
                g = col_groups(col, "ACTARM")
                if f == "N_AE":
                    assert cell_numbers(cell)[0] == Z.ard_get(r["flat"], "N_AE", stat="sum", groups=g), (nm, lab, col)
                else:
                    check_count_cell(cell, Z.ard_get(r["flat"], f, True, groups=g), Z.ard_get(r["flat"], f, True, stat="p", groups=g), (nm, lab, col))


def test_aet02_ard_has_the_numbers_of_the_aet02_table_cell_by_cell(sets):
    """R: test-ard-templates.R › AET02_ARD has the numbers of the AET02 table, cell by cell"""
    for nm, d in sets.items():
        t = tern_table("AET02", d)
        r = run_native("AET02_ARD", d)
        adae = tlgrun.as_pandas(r["env"]["adae"])
        socs = set(adae["AEBODSYS"].astype(str))
        soc, checked = None, 0
        for lab, cells in zip(t["label"], t["cells"]):
            if all(c == "" for c in cells.values()):
                if lab in socs:
                    soc = lab
                continue
            for col, cell in cells.items():
                if col != "All Patients" and d["ADSL"].loc[(d["ADSL"]["SAFFL"] == "Y") & (d["ADSL"]["ACTARM"].astype(str) == col)].empty:
                    continue
                g = col_groups(col, "ACTARM")
                info = (nm, soc, lab, col)
                if lab == "Total number of patients with at least one adverse event":
                    if soc is None:
                        n = Z.ard_get(r["flat"], "..ard_hierarchical_overall..", True, groups=g)
                        p = Z.ard_get(r["flat"], "..ard_hierarchical_overall..", True, stat="p", groups=g)
                    else:
                        n = Z.ard_get(r["flat"], "AEBODSYS", soc, groups=g)
                        p = Z.ard_get(r["flat"], "AEBODSYS", soc, stat="p", groups=g)
                    check_count_cell(cell, n, p, info)
                elif lab in ("Overall total number of events", "Total number of events"):
                    gg = g if soc is None else dict(g, AEBODSYS=soc)
                    assert cell_numbers(cell)[0] == Z.ard_get(r["flat"], "..row_count..", groups=gg), info
                else:
                    gg = dict(g, AEBODSYS=soc)
                    check_count_cell(cell, Z.ard_get(r["flat"], "AEDECOD", lab, groups=gg), Z.ard_get(r["flat"], "AEDECOD", lab, stat="p", groups=gg), info)
                checked += 1
        assert checked > 100, nm


def test_dst01_ard_has_the_numbers_of_the_dst01_table_cell_by_cell(sets):
    """R: test-ard-templates.R › DST01_ARD has the numbers of the DST01 table, cell by cell"""
    heads = {"Study status": "EOSSTT", "Treatment status": "EOTSTT", "Reason for study discontinuation": "DCSREAS"}
    for nm, d in sets.items():
        t = tern_table("DST01", d)
        r = run_native("DST01_ARD", d)
        var, checked = None, 0
        for lab, cells in zip(t["label"], t["cells"]):
            if lab in heads:
                var = heads[lab]
                continue
            if var is None or all(c == "" for c in cells.values()):
                continue
            for col, cell in cells.items():
                if lab == "<Missing>":
                    continue  # tern's row of the missing values: {cards} has none (see the test above)
                n = Z.ard_get(r["flat"], var, lab, groups=col_groups(col, "ARM"))
                p = Z.ard_get(r["flat"], var, lab, stat="p", groups=col_groups(col, "ARM"))
                if d["ADSL"][var].isna().any() and var != "DCSREAS":
                    p = n / (len(d["ADSL"]) if col == "All Patients" else (d["ADSL"]["ARM"].astype(str) == col).sum())  # tern: N of all
                check_count_cell(cell, n, p, (nm, var, lab, col))
                checked += 1
        assert checked > 15, nm


def test_the_display_tables_are_made_from_the_ards(sets):
    """R: test-ard-templates.R › the display tables are made from the ARDs ({gtsummary})"""
    d = sets["bundled"]
    for tid in NATIVE:
        r = Z.ard_run(CATALOG[tid]["code"], {k: d[k] for k in CATALOG[tid]["datasets"]})
        assert r["error"] is None and r["display_errors"] == {}
        assert isinstance(r["env"]["result"], gtsummary.GTable)
        html = tlgrun.to_html(r["env"]["result"])
        assert arms(d["ADSL"]["ARM"])[0] in html, tid
