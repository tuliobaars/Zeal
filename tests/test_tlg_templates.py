# SPDX-License-Identifier: MIT
"""The 139 TLG Catalog templates and the 33 cardinal ones, run in Python by
Zeal's interpreter from their R code, with no R: every one gives its table,
listing or graph; and the numbers are checked against independent
computations (pandas, scipy, statsmodels) on the same data."""
import math

import numpy as np
import pandas as pd
import pytest

from zeal.tlg import data, library, listings, plots, rtables
from zeal.tlg import run as tlgrun
from zeal.tlg.lib import gtsummary
from zeal.tlg.frame import DF


@pytest.fixture(scope="module")
def ds():
    return data.study()


_RESULTS = {}


def result(tid, ds):
    if tid not in _RESULTS:
        t = next((x for x in library.templates() if x["id"] == tid), None)
        code = t["code"] if t else next(x["zeal_code"] for x in library.cardinal()["templates"] if x["id"] == tid)
        _RESULTS[tid] = tlgrun.run_code(code, ds)
    return _RESULTS[tid]


KINDS = {"Table": (rtables.Table, gtsummary.GTable, DF), "Listing": (listings.Listing,), "Graph": (plots.Plot,)}


@pytest.mark.parametrize("t", library.templates(), ids=lambda t: t["id"])
def test_every_tlg_template_runs(t, ds):
    _, res = result(t["id"], ds)
    assert isinstance(res, KINDS[t["type"]]), type(res)
    if isinstance(res, rtables.Table):
        assert res.to_rows() and "NA (NA" not in tlgrun.to_text(res)[:200]
    if isinstance(res, plots.Plot):
        assert tlgrun.to_html(res).count("<svg") >= 1


@pytest.mark.parametrize("t", library.cardinal()["templates"], ids=lambda t: t["id"])
def test_every_cardinal_template_runs(t, ds):
    env, res = result(t["id"], ds)
    kind = "Graph" if t["kind"] == "Figure" else t["kind"]
    assert isinstance(res, KINDS[kind] + (gtsummary.GTable,))
    if t["kind"] != "Figure" and "ard_result" in t["zeal_code"]:
        assert env.get("ard_result") is not None


def test_the_cardinal_adaptations_are_documented():
    c = {t["id"]: t for t in library.cardinal()["templates"]}
    assert all(c[tid]["zeal_notes"] for tid, *_ in library.CARDINAL_ADAPT)
    assert sum(bool(t["zeal_notes"]) for t in c.values()) == 3


# -- the numbers, checked independently ---------------------------------------------------------------
def cells(tbl, label):
    row = next(r for r in tbl.to_rows() if r["label"] == label)
    return row["cells"]


def test_dmt01_against_pandas(ds):
    _, tbl = result("DMT01", ds)
    adsl = ds["ADSL"][ds["ADSL"]["SAFFL"] == "Y"]
    arms = [c.label for c in tbl.cols]
    # ACTARM is a factor (zeal.preprocess, as R's app data): its levels are the columns, the
    # never-dosed subject's "Not Treated" too (no one in the safety population: N = 0), as in R
    assert arms == ["A: Drug X", "B: Placebo", "C: Combination", "Not Treated", "All Patients"]
    assert [c.count for c in tbl.cols[:4]] == [int((adsl["ACTARM"] == a).sum()) for a in arms[:4]]
    assert tbl.cols[3].count == 0
    mean_sd = cells(tbl, "Mean (SD)")[0]
    age = adsl.loc[adsl["ACTARM"] == "A: Drug X", "AGE"].astype(float)
    assert mean_sd == f"{age.mean():.1f} ({age.std():.1f})"
    f = cells(tbl, "F")
    n = int(((adsl["ACTARM"] == "B: Placebo") & (adsl["SEX"] == "F")).sum())
    assert f[1] == f"{n} ({100 * n / (adsl['ACTARM'] == 'B: Placebo').sum():.1f}%)"


def test_aet02_against_pandas(ds):
    _, tbl = result("AET02", ds)
    adsl = ds["ADSL"][ds["ADSL"]["SAFFL"] == "Y"]
    adae = ds["ADAE"][(ds["ADAE"]["SAFFL"] == "Y") & (ds["ADAE"]["ANL01FL"] == "Y")]
    rows = tbl.to_rows()
    n_all = adae["USUBJID"].nunique()
    assert rows[0]["cells"][3] == f"{n_all} ({100 * n_all / len(adsl):.1f}%)"
    assert rows[1]["cells"][3] == str(len(adae))
    # SOCs in decreasing order of patients (all columns summed), each with its terms below
    socs = [r for r in rows if r["kind"] == "label"]
    counts = [adae.loc[adae["AEBODSYS"] == s["label"], "USUBJID"].nunique() for s in socs]
    assert counts == sorted(counts, reverse=True)
    # rtables' indentation: the SOC label at 0, its summary rows at 1, its terms at 1 (indent_mod -1)
    k = rows.index(socs[0])
    assert [rows[k]["indent"], rows[k + 1]["indent"], rows[k + 3]["indent"]] == [0, 1, 1]
    pt = rows[k + 3]
    n = adae[(adae["AEDECOD"] == pt["label"]) & (adae["ACTARM"] == "A: Drug X")]["USUBJID"].nunique()
    na = int((adsl["ACTARM"] == "A: Drug X").sum())
    assert pt["cells"][0] == ("0" if n == 0 else f"{n} ({100 * n / na:.1f}%)")


def _km_median(t, e):
    t, e = np.asarray(t, float), np.asarray(e, bool)
    s = 1.0
    for u in np.unique(t):
        d = ((t == u) & e).sum()
        n = (t >= u).sum()
        s *= 1 - d / n
        if s <= 0.5 + 1e-12:
            return u
    return math.nan


def test_ttet01_survival_against_independent_code(ds):
    from statsmodels.duration.hazard_regression import PHReg
    from statsmodels.duration.survfunc import survdiff
    _, tbl = result("TTET01", ds)
    tte = ds["ADTTE"][(ds["ADTTE"]["ITTFL"] == "Y") & (ds["ADTTE"]["PARAMCD"] == "OS")]
    t = tte["AVAL"] / 30.4375
    e = tte["CNSR"] == 0
    a = tte["ARM"] == "A: Drug X"
    b = tte["ARM"] == "B: Placebo"
    med = _km_median(t[a], e[a])
    assert cells(tbl, "Median")[0] == (f"{med:.1f}" if med == med else "NA")
    m = a | b
    fit = PHReg(t[m].to_numpy(), a[m].astype(float).to_numpy()[:, None], status=e[m].astype(float).to_numpy(), ties="efron").fit()
    assert cells(tbl, "Hazard Ratio")[0] == f"{math.exp(fit.params[0]):.2f}"
    p = survdiff(t[m].to_numpy(), e[m].astype(float).to_numpy(), a[m].astype(int).to_numpy())[1]
    assert cells(tbl, "p-value (log-rank)")[0] == f"{p:.4f}"


def test_cmht01_cmh_against_statsmodels(ds):
    from statsmodels.stats.contingency_tables import StratifiedTable
    _, tbl = result("CMHT01", ds)
    rs = ds["ADRS"][(ds["ADRS"]["ITTFL"] == "Y") & (ds["ADRS"]["PARAMCD"] == "BESRSPI")]
    rs = rs[rs["ARM"].isin(["A: Drug X", "B: Placebo"])]
    rsp = rs["AVALC"].isin(["CR", "PR"])
    tables = []
    for _, g in rs.assign(rsp=rsp).groupby(["STRATA1", "STRATA2"]):
        tab = pd.crosstab(g["ARM"] == "A: Drug X", g["rsp"]).reindex(index=[True, False], columns=[True, False], fill_value=0)
        tables.append(tab.to_numpy())
    p = StratifiedTable(tables).test_null_odds(correction=False).pvalue
    assert cells(tbl, "p-value (Cochran-Mantel-Haenszel Test)")[0] == f"{p:.4f}"


def test_lgrt02_logistic_against_statsmodels(ds):
    import statsmodels.formula.api as smf
    _, tbl = result("LGRT02", ds)
    rs = ds["ADRS"][(ds["ADRS"]["ITTFL"] == "Y") & (ds["ADRS"]["PARAMCD"] == "BESRSPI") & ds["ADRS"]["ARMCD"].isin(["ARM A", "ARM B"])].copy()
    rs["Response"] = rs["AVALC"].isin(["CR", "PR"]).astype(int)
    fit = smf.logit("Response ~ C(ARMCD, Treatment('ARM B')) + AGE + C(SEX)", rs.assign(AGE=rs["AGE"].astype(float))).fit(disp=0)
    row = next(r for r in tbl.to_rows() if r["label"].startswith("ARM A"))
    assert row["cells"][1] == f"{fit.params.iloc[1]:.3f}" and row["cells"][3] == f"{math.exp(fit.params.iloc[1]):.2f}"


def test_aovt02_ancova_against_statsmodels(ds):
    import statsmodels.formula.api as smf
    _, tbl = result("AOVT02", ds)
    q = ds["ADQS"][(ds["ADQS"]["ITTFL"] == "Y") & (ds["ADQS"]["AVISIT"] == "WEEK 1 DAY 8") & (ds["ADQS"]["PARAMCD"] == "FKSI-FWB")]
    fit = smf.ols("CHG ~ C(ARMCD, Treatment('ARM B')) + BASE + C(STRATA1)", q).fit()
    diff = cells(tbl, "Difference in adjusted means (vs. ARM B)")
    assert diff[1] == f"{fit.params.iloc[1]:.2f}" and diff[2] == f"{fit.params.iloc[2]:.2f}"
    assert cells(tbl, "p-value")[1] == f"{fit.pvalues.iloc[1]:.4f}"


def test_ratet01_poisson_against_statsmodels(ds):
    import statsmodels.api as sm
    import statsmodels.formula.api as smf
    _, tbl = result("RATET01", ds)
    d = ds["ADTTE"][(ds["ADTTE"]["ITTFL"] == "Y") & (ds["ADTTE"]["PARAMCD"] == "TNE")]
    fit = smf.glm("AVAL ~ C(ARM, Treatment('B: Placebo'))", d, family=sm.families.Poisson(), offset=d["lgTMATRSK"]).fit()
    rr = cells(tbl, "Adjusted Rate Ratio")
    assert rr[1] == f"{math.exp(fit.params.iloc[1]):.4f}"
    assert cells(tbl, "Adjusted Rate")[0] == f"{math.exp(fit.params.iloc[0]):.4f}"


def test_lbt13_shift_counts_against_pandas(ds):
    _, tbl = result("LBT13", ds)
    lb = ds["ADLB"][(ds["ADLB"]["SAFFL"] == "Y") & (ds["ADLB"]["WGRHIFL"] == "Y")]
    lb = lb[lb["PARAMCD"] == "ALT"]
    a = lb[lb["ACTARM"] == "A: Drug X"]
    n = int(((a["BTOXGR"].astype(str) == "0") & (a["ATOXGR"].astype(str) == "1")).sum())
    rows = tbl.to_rows()
    k = next(i for i, r in enumerate(rows) if r["label"] == "0" and r["kind"] == "content")
    one = next(r for r in rows[k + 1:] if r["label"] == "1")
    assert one["cells"][0].split(" ")[0] == str(n)


def test_mmrm_recovers_a_known_effect():
    """REML with an unstructured covariance: on simulated data with a known arm
    effect, the least-squares difference is close to it and inside its CI."""
    from zeal.tlg import mmrm
    rng = np.random.default_rng(7)
    rows = []
    for s in range(300):
        arm = "B" if s % 2 else "A"
        u = rng.normal(0, 2)
        for v in range(4):
            if v == 3 and rng.random() < 0.2:
                continue
            rows.append(dict(USUBJID=f"S{s}", ARM=arm, VIS=f"V{v}", Y=10 + v + (1.5 * v if arm == "A" else 0) + u + rng.normal(0, 1)))
    d = DF.from_pandas(pd.DataFrame(rows).assign(ARM=lambda x: pd.Categorical(x["ARM"], ["B", "A"])))
    des, meta = mmrm.make_design(d, "Y", "ARM", "VIS", "USUBJID", [])
    f = mmrm.fit(des)
    _, contr = mmrm.lsmeans(f, meta)
    c = contr[("A", "V3")]
    assert abs(c["estimate"] - 4.5) < 0.6 and c["lcl"] < 4.5 < c["ucl"]
    assert abs(f.sigma[0, 1] - 4.0) < 1.5  # the subject effect's variance, shared by the visits


def test_listing_sorted_by_keys_with_repeats_blanked(ds):
    _, lst = result("AEL02", ds)
    adae = ds["ADAE"][ds["ADAE"]["SAFFL"] == "Y"]
    assert lst.df.nrow == len(adae)
    rows = lst.rows()
    assert rows[0][0] and rows[1][0] == ""  # the treatment, shown once
    arms = [r[0] for r in rows if r[0]]
    assert arms == sorted(arms)


def test_mmrm_satterthwaite_degrees_of_freedom():
    """Complete, balanced data, two arms, no covariates: Satterthwaite's df of
    a visit's contrast is the two-sample t's, n - 2 (as mmrm gives)."""
    from zeal.tlg import mmrm
    rng = np.random.default_rng(3)
    rows = []
    for s in range(200):
        arm = "B" if s % 2 else "A"
        u = rng.normal(0, 2)
        for v in range(3):
            rows.append(dict(USUBJID=f"S{s}", ARM=arm, VIS=f"V{v}", Y=10 + v + (arm == "A") + u + rng.normal(0, 1)))
    d = DF.from_pandas(pd.DataFrame(rows).assign(ARM=lambda x: pd.Categorical(x["ARM"], ["B", "A"])))
    des, meta = mmrm.make_design(d, "Y", "ARM", "VIS", "USUBJID", [])
    _, contr = mmrm.lsmeans(mmrm.fit(des), meta)
    assert all(abs(c["df"] - 198) < 0.05 for c in contr.values())


@pytest.mark.parametrize("tid", ["AET02", "KMG01", "AEL01", "DMT01_ARD", "MMRMT01", "LBT09"])
def test_template_graphs_run_block_by_block_with_valid_statuses(tid, ds):
    """On the canvas: every block of the template's graph ok, the status as
    the canvas reads it (zeal-status schema), the result of the right kind."""
    from zeal import graph, schema
    t = library.template(tid)
    res = graph.run(t["graph"], ds)
    st = res.status
    assert all(s["state"] == "ok" for s in st["nodes"].values())
    assert schema.errors("zeal-status", st) == []
    assert st["nodes"][st["result"]]["kind"] == {"Table": "table", "Listing": "listing", "Graph": "plot"}[t["type"]]
    assert "<-" in st["code"] and "z." in st["code_python"] and st["code_sas"]
