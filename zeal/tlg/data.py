# SPDX-License-Identifier: MIT
"""The study's analysis datasets for the TLG templates.

ADSL and ADAE are Zeal's, built by the pipelines from the synthetic SDTM
(zeal.fixtures); the other ADaMs the templates read are synthetic, drawn for
the same subjects (one seed, numpy's PCG64: the same data on every run):

    ADTTE ADRS ADLB ADVS ADEG ADQS ADCM ADEX ADAETTE     the study's datasets
    ADPC ADPP ADAB ADMH ADHY                             tlg_example_data()

raw_datasets() gives them as collected (the app's data contract, as
random.cdisc.data's); study() gives them analysis-ready (zeal.preprocess),
as the app and the templates use them. bundled_raw() is the committed study,
synthetic_raw(n, seed, args) a fresh one.

They follow the shape of random.cdisc.data (the example data Gen 4's R
templates were written for): the same PARAMCDs, visits, flags and columns,
with a treatment effect (A: Drug X and C: Combination better than
B: Placebo) so that the efficacy outputs have something to show.
"""
from __future__ import annotations

import functools
import math

import numpy as np
import pandas as pd

SEED = 20260502
ADSL_KEEP = ["STUDYID", "USUBJID", "SUBJID", "SITEID", "AGE", "AGEGR1", "SEX", "RACE", "ETHNIC", "COUNTRY", "REGION1",
             "ARM", "ARMCD", "ACTARM", "ACTARMCD", "TRT01P", "TRT01A", "TRT02P", "TRT02A", "SAFFL", "ITTFL",
             "STRATA1", "STRATA2", "BMRKR1", "BMRKR2", "TRTSDTM", "TRTEDTM", "EOSSTT", "DCSREAS", "DTHFL"]
VISITS = [("SCREENING", -1, -14), ("BASELINE", 0, 1), ("WEEK 1 DAY 8", 1, 8), ("WEEK 2 DAY 15", 2, 15),
          ("WEEK 3 DAY 22", 3, 22), ("WEEK 4 DAY 29", 4, 29), ("WEEK 5 DAY 36", 5, 36)]
ARM_EFFECT = {"ARM A": 1.0, "ARM B": 0.0, "ARM C": 1.4}


def _rng(name, seed=SEED):
    return np.random.default_rng([int(seed), sum(ord(c) * (i + 1) for i, c in enumerate(name))])


def _records(df):
    """The rows of a data frame as dicts (what iterrows gave, without its cost)."""
    return df.to_dict("records")


def adsl_adae(sdtm: dict):
    """ADSL and ADAE by Zeal's pipelines on SDTM (a dict of domains)."""
    from .. import graph, pipelines
    res = graph.run(pipelines.study_graph(), sdtm)
    adsl = adae = None
    for nid, v in res.values.items():
        st = res.status["nodes"].get(nid, {})
        if st.get("var") == "adsl":
            adsl = v
        if st.get("var") == "adae":
            adae = v
    if adsl is None or adae is None:
        bad = {k: v.get("error") for k, v in res.status["nodes"].items() if v.get("state") == "error"}
        raise RuntimeError(f"the ADSL / ADAE pipelines do not run on these SDTM data: {bad}")
    return adsl, adae


@functools.lru_cache(maxsize=4)
def zeal_adsl_adae(sdtm_dir=None):
    """ADSL and ADAE from Zeal's pipelines on SDTM (the committed fixtures by default)."""
    from .. import fixtures
    from ..paths import FIXTURES
    return adsl_adae(fixtures.read_sdtm(sdtm_dir or FIXTURES))


def _with_labels(df, labels):
    df.attrs["labels"] = {**df.attrs.get("labels", {}), **labels}
    return df


# the coded ADSL columns and their order (as random.cdisc.data's factors): the
# study reshaping (zeal.studies) renames their levels in this order
ADSL_CODELISTS = {"SEX": ["F", "M"], "STRATA1": ["A", "B", "C"], "STRATA2": ["S1", "S2"], "BMRKR2": ["LOW", "MEDIUM", "HIGH"],
                  "EOSSTT": ["COMPLETED", "DISCONTINUED", "ONGOING"]}


def tlg_adsl(adsl: pd.DataFrame) -> pd.DataFrame:
    """ADSL as collected for the app: the pipeline's, with the few variables
    the catalog also reads (TRT02P/TRT02A, an extension period on the same
    treatment) and the coded columns' orders (attrs["codelists"])."""
    out = adsl.copy()
    out["TRT02P"] = out["TRT01P"]
    out["TRT02A"] = out["TRT01A"]
    out.attrs = dict(adsl.attrs)
    out.attrs["codelists"] = {k: v for k, v in ADSL_CODELISTS.items() if k in out.columns}
    return _with_labels(out, {"TRT02P": "Planned Treatment for Period 02", "TRT02A": "Actual Treatment for Period 02"})


def tlg_adae(adae: pd.DataFrame, adsl: pd.DataFrame) -> pd.DataFrame:
    """ADAE as collected for the app: the pipeline's, with the subject's
    disposition and death variables (used by the FDA tables). The analysis
    flags (TMPFL_*, TMP_SMQ01, ...) are the app's: zeal.preprocess."""
    out = adae.copy()
    extra = [c for c in ["TRT02P", "TRT02A", "EOSSTT", "DCSREAS", "DTHFL", "DTHCAUS", "DTHADY", "TRTEDTM"] if c not in out]
    out = out.merge(adsl[["USUBJID"] + extra], on="USUBJID", how="left")
    out.attrs = dict(adae.attrs)
    return out


def _subjects(adsl):
    keep = [c for c in ADSL_KEEP if c in adsl.columns]
    return adsl[keep].reset_index(drop=True)


def _bds(adsl, rows):
    df = pd.DataFrame(rows)
    out = _subjects(adsl).merge(df, on="USUBJID", how="inner")
    return out


def _grade(value, lo, hi, rng_u):
    """An NCI CTCAE-like grade from the distance to the normal range."""
    if value < lo:
        r = (lo - value) / max(lo, 1e-9)
        g = 1 + int(r > 0.15) + int(r > 0.3) + int(r > 0.5)
        return str(-min(g, 4))
    if value > hi:
        r = (value - hi) / max(hi, 1e-9)
        g = 1 + int(r > 0.5) + int(r > 1.0) + int(r > 2.0)
        return str(min(g, 4))
    return "0"


def _lab_like(adsl, params, name, visits=VISITS, pb_minmax=False, extra=None, seed=SEED, effect=1.0):
    """A BDS with AVAL per subject, parameter and visit: baseline flags, change,
    reference ranges and indicators, grades and worst-grade flags."""
    rng = _rng(name, seed)
    rows = []
    subj = _subjects(adsl)
    for s in _records(subj):
        eff = ARM_EFFECT.get(s["ARMCD"], 0.0) * effect
        for p in params:
            base = rng.normal(p["mean"], p["sd"])
            base = max(base, p.get("min", -math.inf))
            recs = []
            for vis, vn, day in visits:
                drift = 0.0 if vn <= 0 else p.get("drift", 0.0) * vn * (1 + eff * p.get("arm", 0.0))
                val = base + drift + rng.normal(0, p["sd"] * p.get("noise", 0.35))
                val = max(val, p.get("min", -math.inf))
                val = round(float(val), p.get("digits", 2))
                jitter = int(rng.integers(0, 2))
                # the baseline is the day of the first dose (day 1), never after it; other visits move a day at most
                recs.append([vis, vn, day if vn == 0 else day + jitter, val])
            base_val = next(r[3] for r in recs if r[0] == "BASELINE")
            for vis, vn, day, val in recs:
                rows.append(dict(USUBJID=s["USUBJID"], PARAMCD=p["cd"], PARAM=p["param"], AVALU=p["unit"],
                                 AVISIT=vis, AVISITN=vn, ADY=day, AVAL=val, BASE=base_val,
                                 ANRLO=p["lo"], ANRHI=p["hi"], **(p.get("cols") or {})))
            if pb_minmax:
                post = [r for r in recs if r[1] > 0]
                for lab, fn in (("POST-BASELINE MINIMUM", min), ("POST-BASELINE MAXIMUM", max)):
                    vis, vn, day, val = fn(post, key=lambda r: r[3])
                    rows.append(dict(USUBJID=s["USUBJID"], PARAMCD=p["cd"], PARAM=p["param"], AVALU=p["unit"],
                                     AVISIT=lab, AVISITN=vn + 10 if lab.endswith("MAXIMUM") else vn + 20, ADY=day,
                                     AVAL=val, BASE=base_val, ANRLO=p["lo"], ANRHI=p["hi"], **(p.get("cols") or {})))
    df = pd.DataFrame(rows)
    df["ABLFL"] = np.where(df["AVISIT"] == "BASELINE", "Y", "")
    df["ONTRTFL"] = np.where(df["AVISITN"] > 0, "Y", "")
    df["CHG"] = np.where(df["AVISITN"] > 0, df["AVAL"] - df["BASE"], np.nan)
    df.loc[df["AVISIT"] == "BASELINE", "CHG"] = 0.0
    df["PCHG"] = np.where(df["BASE"] != 0, df["CHG"] / df["BASE"] * 100, np.nan)
    df["ANRIND"] = np.select([df["AVAL"] < df["ANRLO"], df["AVAL"] > df["ANRHI"]], ["LOW", "HIGH"], "NORMAL")
    bl = df["ABLFL"] == "Y"
    bnr = dict(zip(zip(df.loc[bl, "USUBJID"], df.loc[bl, "PARAMCD"]), df.loc[bl, "ANRIND"]))
    df["BNRIND"] = [bnr.get((u, c), "NORMAL") for u, c in zip(df["USUBJID"], df["PARAMCD"])]
    df["ATOXGR"] = [_grade(v, lo, hi, None) for v, lo, hi in zip(df["AVAL"], df["ANRLO"], df["ANRHI"])]
    btox = dict(zip(zip(df.loc[bl, "USUBJID"], df.loc[bl, "PARAMCD"]), df.loc[bl, "ATOXGR"]))
    df["BTOXGR"] = [btox.get((u, c), "0") for u, c in zip(df["USUBJID"], df["PARAMCD"])]
    # worst post-baseline grade flags (one record per subject, parameter and direction)
    df["WGRLOFL"] = ""
    df["WGRHIFL"] = ""
    post = df[(df["ONTRTFL"] == "Y") & ~df["AVISIT"].str.startswith("POST-BASELINE")]
    g = post["ATOXGR"].astype(int)
    keys = [post["USUBJID"], post["PARAMCD"]]
    df.loc[g.groupby(keys).idxmin().to_numpy(), "WGRLOFL"] = "Y"
    df.loc[g.groupby(keys).idxmax().to_numpy(), "WGRHIFL"] = "Y"
    # the worst grade of each visit (by-visit flags)
    df["WGRLOVFL"] = ""
    df["WGRHIVFL"] = ""
    vkeys = keys + [post["AVISIT"]]
    df.loc[g.groupby(vkeys).idxmin().to_numpy(), "WGRLOVFL"] = "Y"
    df.loc[g.groupby(vkeys).idxmax().to_numpy(), "WGRHIVFL"] = "Y"
    if extra:
        df = extra(df, rng)
    out = _subjects(adsl).merge(df, on="USUBJID", how="inner")
    for col, levels in (("ANRIND", ["LOW", "NORMAL", "HIGH"]), ("BNRIND", ["LOW", "NORMAL", "HIGH"])):
        out[col] = pd.Categorical(out[col], categories=levels)
    grades = ["-4", "-3", "-2", "-1", "0", "1", "2", "3", "4"]
    out["ATOXGR"] = pd.Categorical(out["ATOXGR"], categories=grades)
    out["BTOXGR"] = pd.Categorical(out["BTOXGR"], categories=grades)
    return out


BDS_LABELS = {
    "PARAMCD": "Parameter Code", "PARAM": "Parameter", "AVISIT": "Analysis Visit", "AVISITN": "Analysis Visit (N)",
    "ADY": "Analysis Relative Day", "AVAL": "Analysis Value", "AVALC": "Analysis Value (C)", "AVALU": "Analysis Value Unit",
    "BASE": "Baseline Value", "BASEC": "Baseline Value (C)", "CHG": "Change from Baseline",
    "PCHG": "Percent Change from Baseline", "ABLFL": "Baseline Record Flag", "ONTRTFL": "On Treatment Record Flag",
    "ANRLO": "Analysis Normal Range Lower Limit", "ANRHI": "Analysis Normal Range Upper Limit",
    "ANRIND": "Analysis Reference Range Indicator", "BNRIND": "Baseline Reference Range Indicator",
    "ATOXGR": "Analysis Toxicity Grade", "BTOXGR": "Baseline Toxicity Grade", "WGRLOFL": "Worst Low Grade Flag",
    "WGRHIFL": "Worst High Grade Flag", "WGRLOVFL": "Worst Low Grade Flag within Visit",
    "WGRHIVFL": "Worst High Grade Flag within Visit", "CNSR": "Censor", "LBCAT": "Category for Lab Test",
    "LBSTRESC": "Character Result/Finding in Std Format",
}


def make_adlb(adsl, seed=SEED, effect=1.0):
    params = [
        dict(cd="ALT", param="Alanine Aminotransferase Measurement", unit="U/L", mean=25, sd=9, lo=7, hi=40, min=1,
             drift=1.2, arm=0.8, cols={"LBCAT": "CHEMISTRY"}),
        dict(cd="CRP", param="C-Reactive Protein Measurement", unit="mg/L", mean=6, sd=2.5, lo=3, hi=10, min=0.1,
             drift=-0.1, arm=1.0, cols={"LBCAT": "IMMUNOLOGY"}),
        dict(cd="IGA", param="Immunoglobulin A Measurement", unit="g/L", mean=2.4, sd=0.9, lo=0.8, hi=3, min=0.05,
             drift=0.05, arm=0.5, cols={"LBCAT": "IMMUNOLOGY"}),
    ]

    def extra(df, rng):
        df["LBSTRESC"] = df["AVAL"].map(lambda v: f"{v:g}")
        return df
    return _lab_like(adsl, params, "ADLB", extra=extra, seed=seed, effect=effect)


def make_advs(adsl, seed=SEED, effect=1.0):
    params = [
        dict(cd="DIABP", param="Diastolic Blood Pressure", unit="mmHg", mean=78, sd=9, lo=60, hi=90, min=35, drift=-0.6, arm=0.6, digits=0),
        dict(cd="SYSBP", param="Systolic Blood Pressure", unit="mmHg", mean=126, sd=14, lo=90, hi=140, min=70, drift=-1.0, arm=0.6, digits=0),
        dict(cd="PULSE", param="Pulse Rate", unit="beats/min", mean=72, sd=10, lo=60, hi=100, min=35, drift=0.2, arm=0.2, digits=0),
        dict(cd="RESP", param="Respiratory Rate", unit="breaths/min", mean=16, sd=2.5, lo=12, hi=20, min=6, digits=0),
        dict(cd="TEMP", param="Temperature", unit="C", mean=36.7, sd=0.35, lo=36.1, hi=37.5, min=34, digits=1),
        dict(cd="WEIGHT", param="Weight", unit="kg", mean=74, sd=14, lo=40, hi=120, min=35, drift=-0.2, arm=0.4, digits=1),
    ]
    df = _lab_like(adsl, params, "ADVS", seed=seed, effect=effect)
    # as collected: the extreme values are HIGH HIGH / LOW LOW (the app groups
    # them with HIGH / LOW: zeal.preprocess); no on-treatment flag yet
    span = df["ANRHI"] - df["ANRLO"]
    levels = ["LOW LOW", "LOW", "NORMAL", "HIGH", "HIGH HIGH"]
    far = np.select([df["AVAL"] < df["ANRLO"] - 0.25 * span, df["AVAL"] > df["ANRHI"] + 0.25 * span], ["LOW LOW", "HIGH HIGH"], "")
    anr = np.where(far != "", far, df["ANRIND"].astype(str))
    df["ANRIND"] = pd.Categorical(anr, categories=levels)
    bl = (df["ABLFL"] == "Y").to_numpy()
    base = dict(zip(zip(df["USUBJID"][bl], df["PARAMCD"][bl]), anr[bl]))
    df["BNRIND"] = pd.Categorical([base.get((u, c), "NORMAL") for u, c in zip(df["USUBJID"], df["PARAMCD"])], categories=levels)
    return df.drop(columns=["ONTRTFL"])


def make_adeg(adsl, seed=SEED, effect=1.0):
    params = [
        dict(cd="HR", param="Heart Rate", unit="beats/min", mean=72, sd=10, lo=60, hi=100, min=35, drift=0.3, arm=0.4, digits=0),
        dict(cd="QT", param="QT Duration", unit="msec", mean=420, sd=25, lo=350, hi=450, min=300, drift=3.0, arm=1.0, digits=0),
        dict(cd="RR", param="RR Duration", unit="msec", mean=850, sd=110, lo=600, hi=1200, min=400, digits=0),
    ]
    df = _lab_like(adsl, params, "ADEG", pb_minmax=True, seed=seed, effect=effect)
    # the qualitative interpretation (ECGINTP): NORMAL / ABNORMAL per visit
    rng = _rng("ADEG-INTP", seed)
    rows = []
    for s in _records(_subjects(adsl)):
        p_abn = 0.12 + 0.08 * ARM_EFFECT.get(s["ARMCD"], 0) * effect
        base = "ABNORMAL" if rng.random() < 0.1 else "NORMAL"
        for vis, vn, day in VISITS:
            val = base if vn == 0 else ("ABNORMAL" if rng.random() < p_abn else "NORMAL")
            rows.append(dict(USUBJID=s["USUBJID"], PARAMCD="ECGINTP", PARAM="ECG Interpretation", AVALU="",
                             AVISIT=vis, AVISITN=vn, ADY=day, AVALC=val, BASEC=base,
                             ABLFL="Y" if vn == 0 else "", ONTRTFL="Y" if vn > 0 else ""))
    intp = _bds(adsl, rows)
    out = pd.concat([df, intp], ignore_index=True)
    for col in ("ANRIND", "BNRIND"):
        out[col] = pd.Categorical(out[col], categories=["LOW", "NORMAL", "HIGH"])
    grades = ["-4", "-3", "-2", "-1", "0", "1", "2", "3", "4"]
    out["ATOXGR"] = pd.Categorical(out["ATOXGR"], categories=grades)
    out["BTOXGR"] = pd.Categorical(out["BTOXGR"], categories=grades)
    return out


def make_adqs(adsl, seed=SEED, effect=1.0, dropout=0.12):
    """Questionnaires, every visit as collected: screening (a second
    baseline, ABLFL2), baseline (ABLFL) and weeks 1 to 4; the app keeps the
    analysis visits (zeal.preprocess). `dropout`: the share who stop
    answering after week 2 (grows by 4 points a week)."""
    rng = _rng("ADQS", seed)
    rng_scr = _rng("ADQS-SCREENING", seed)
    params = [("FKSI-FWB", "Function/Well-Being (GF1,GF3,GF7)", 20, 4), ("FKSI-TSE", "Treatment Side Effects (GP2,C5,GP5)", 12, 3),
              ("FATIGI", "Fatigue Interference", 18, 5), ("FKSIALL", "FKSI-19 All Questions", 55, 9),
              ("BFIALL", "BFI All Questions", 40, 8)]
    visits = [("BASELINE", 0), ("WEEK 1 DAY 8", 1), ("WEEK 2 DAY 15", 2), ("WEEK 3 DAY 22", 3), ("WEEK 4 DAY 29", 4)]
    rows = []
    for s in _records(_subjects(adsl)):
        eff = ARM_EFFECT.get(s["ARMCD"], 0.0) * effect
        strat = {"A": 0.0, "B": 0.6, "C": 1.2}.get(s["STRATA1"], 0.0)
        drop = rng.random()
        for cd, param, mean, sd in params:
            base = round(float(rng.normal(mean, sd)), 2)
            subj = rng.normal(0, sd * 0.4)
            rows.append(dict(USUBJID=s["USUBJID"], PARAMCD=cd, PARAM=param, AVISIT="SCREENING", AVISITN=-1, ADY=-7,
                             AVAL=round(float(base + rng_scr.normal(0, sd * 0.3)), 2), BASE=base, ABLFL="", ABLFL2="Y"))
            for vis, vn in visits:
                if vn >= 3 and drop < dropout + 0.04 * vn:
                    continue  # dropped out
                val = base if vn == 0 else round(float(base + subj + vn * (0.4 + 0.9 * eff) + strat + rng.normal(0, sd * 0.45)), 2)
                rows.append(dict(USUBJID=s["USUBJID"], PARAMCD=cd, PARAM=param, AVISIT=vis, AVISITN=vn, ADY=1 + 7 * vn,
                                 AVAL=val, BASE=base, ABLFL="Y" if vn == 0 else "", ABLFL2=""))
    df = _bds(adsl, rows)
    df["CHG"] = np.where(df["AVISITN"] > 0, df["AVAL"] - df["BASE"], np.nan)
    df.loc[df["AVISITN"] == 0, "CHG"] = 0.0
    df["PCHG"] = df["CHG"] / df["BASE"] * 100
    return df


def make_adtte(adsl, seed=SEED, effect=1.0):
    rng = _rng("ADTTE", seed)
    rows = []
    rsp = {}
    for s in _records(_subjects(adsl)):
        eff = ARM_EFFECT.get(s["ARMCD"], 0.0) * effect
        hr = math.exp(-0.35 * eff + (0.25 if s["BMRKR2"] == "HIGH" else 0) + (0.15 if s["SEX"] == "M" else 0))
        cens = rng.uniform(200, 1100)
        for cd, param, scale in (("OS", "Overall Survival", 900), ("PFS", "Progression Free Survival", 420),
                                 ("EFS", "Event Free Survival", 380)):
            t = rng.exponential(scale / hr)
            ev = t <= cens
            rows.append(dict(USUBJID=s["USUBJID"], PARAMCD=cd, PARAM=param, AVAL=round(float(min(t, cens)), 2),
                             AVALU="DAYS", CNSR=0 if ev else 1,
                             EVNTDESC="Death" if cd == "OS" and ev else ("Disease Progression" if ev else ""),
                             CNSDTDSC="" if ev else "Last Tumor Assessment"))
        responder = rng.random() < 0.35 + 0.15 * eff
        rsp[s["USUBJID"]] = responder
        if responder:
            t = rng.exponential(300 / hr)
            c = rng.uniform(60, 700)
            rows.append(dict(USUBJID=s["USUBJID"], PARAMCD="CRSD", PARAM="Duration of Confirmed Response",
                             AVAL=round(float(min(t, c)), 2), AVALU="DAYS", CNSR=0 if t <= c else 1,
                             EVNTDESC="Disease Progression" if t <= c else "", CNSDTDSC="" if t <= c else "Last Tumor Assessment"))
        years = rng.uniform(0.6, 2.5)
        n = int(rng.poisson(years * (1.6 - 0.35 * eff)))
        rows.append(dict(USUBJID=s["USUBJID"], PARAMCD="TNE", PARAM="Total Number of Exacerbations", AVAL=float(n),
                         AVALU="COUNT", CNSR=0, lgTMATRSK=round(math.log(years), 6), EVNTDESC="", CNSDTDSC=""))
    df = _bds(adsl, rows)
    return df


def make_adrs(adsl, seed=SEED, effect=1.0):
    rng = _rng("ADRS", seed)
    rows = []
    codes = {"CR": 1, "PR": 2, "SD": 3, "PD": 4, "NE": 5}
    for s in _records(_subjects(adsl)):
        eff = ARM_EFFECT.get(s["ARMCD"], 0.0) * effect
        p = np.array([0.14 + 0.08 * eff, 0.22 + 0.08 * eff, 0.3, 0.26 - 0.1 * eff, 0.08])
        p = np.clip(p, 0.02, None)
        p = p / p.sum()
        for cd, param in (("BESRSPI", "Best Confirmed Overall Response by Investigator"),
                          ("INVET", "Investigator End Of Induction Response")):
            v = list(codes)[int(rng.choice(5, p=p))]
            rows.append(dict(USUBJID=s["USUBJID"], PARAMCD=cd, PARAM=param, AVALC=v, AVAL=codes[v],
                             AVISIT="END OF INDUCTION"))
    return _bds(adsl, rows)


CM_DRUGS = [  # CMDECOD, CMCLAS, ATC1, ATC2, ATC3, route, unit
    ("PARACETAMOL", "ANALGESICS", "NERVOUS SYSTEM", "ANALGESICS", "OTHER ANALGESICS AND ANTIPYRETICS", "ORAL", "mg"),
    ("IBUPROFEN", "ANTIINFLAMMATORY", "MUSCULO-SKELETAL SYSTEM", "ANTIINFLAMMATORY AND ANTIRHEUMATIC PRODUCTS", "NON-STEROIDS", "ORAL", "mg"),
    ("OMEPRAZOLE", "ANTACIDS", "ALIMENTARY TRACT AND METABOLISM", "DRUGS FOR ACID RELATED DISORDERS", "PROTON PUMP INHIBITORS", "ORAL", "mg"),
    ("AMOXICILLIN", "ANTIBIOTICS", "ANTIINFECTIVES FOR SYSTEMIC USE", "ANTIBACTERIALS FOR SYSTEMIC USE", "BETA-LACTAM ANTIBACTERIALS, PENICILLINS", "ORAL", "mg"),
    ("AMLODIPINE", "ANTIHYPERTENSIVES", "CARDIOVASCULAR SYSTEM", "CALCIUM CHANNEL BLOCKERS", "SELECTIVE CALCIUM CHANNEL BLOCKERS", "ORAL", "mg"),
    ("METFORMIN", "ANTIDIABETICS", "ALIMENTARY TRACT AND METABOLISM", "DRUGS USED IN DIABETES", "BLOOD GLUCOSE LOWERING DRUGS", "ORAL", "mg"),
    ("ATORVASTATIN", "LIPID MODIFYING AGENTS", "CARDIOVASCULAR SYSTEM", "LIPID MODIFYING AGENTS", "HMG COA REDUCTASE INHIBITORS", "ORAL", "mg"),
    ("CETIRIZINE", "ANTIHISTAMINES", "RESPIRATORY SYSTEM", "ANTIHISTAMINES FOR SYSTEMIC USE", "PIPERAZINE DERIVATIVES", "ORAL", "mg"),
    ("ONDANSETRON", "ANTIEMETICS", "ALIMENTARY TRACT AND METABOLISM", "ANTIEMETICS AND ANTINAUSEANTS", "SEROTONIN ANTAGONISTS", "INTRAVENOUS", "mg"),
    ("DEXAMETHASONE", "CORTICOSTEROIDS", "SYSTEMIC HORMONAL PREPARATIONS", "CORTICOSTEROIDS FOR SYSTEMIC USE", "GLUCOCORTICOIDS", "ORAL", "mg"),
]


def make_adcm(adsl, seed=SEED, max_n_cms=None):
    rng = _rng("ADCM", seed)
    rows = []
    for s in _records(_subjects(adsl)):
        n = int(rng.poisson(2.2))
        if max_n_cms is not None:
            n = min(n, int(max_n_cms))
        for k in range(n):
            d = CM_DRUGS[int(rng.integers(0, len(CM_DRUGS)))]
            st_ = int(rng.integers(-60, 300))
            prior = st_ < 1 and rng.random() < 0.5
            rows.append(dict(USUBJID=s["USUBJID"], CMSEQ=k + 1, CMDECOD=d[0], CMTRT=d[0].title(), CMCLAS=d[1],
                             ATC1=d[2], ATC2=d[3], ATC3=d[4], CMROUTE=d[5], CMDOSU=d[6],
                             CMDOSE=float(rng.choice([5, 10, 20, 40, 500])), CMDOSFRQ=str(rng.choice(["QD", "BID", "PRN"])),
                             ASTDY=st_, AENDY=st_ + int(rng.integers(1, 60)),
                             ATIREL="PRIOR" if prior else "CONCOMITANT"))
    return _bds(adsl, rows)


def make_adex(adsl, seed=SEED):
    """Exposure as collected: per drug, the overall number of doses and total
    dose, and the dose of each dosing interval. The overall duration (TDURD)
    is not collected: the app simulates it (zeal.preprocess)."""
    rng = _rng("ADEX", seed)
    rows = []
    for s in _records(_subjects(adsl)):
        dur = int(max(1, rng.gamma(3.0, 70)))
        drugs = {"ARM A": [("Drug A", 200)], "ARM B": [("Drug A", 0)], "ARM C": [("Drug A", 200), ("Drug B", 100)]}.get(s["ARMCD"], [])
        for drug, dose in drugs:
            nd = max(1, int(dur * rng.uniform(0.85, 1.0)))
            rows.append(dict(USUBJID=s["USUBJID"], PARCAT1="OVERALL", PARCAT2=drug, PARAMCD="TNDOSE",
                             PARAM="Total number of doses administered", AVAL=float(nd), AVALU=" "))
            rows.append(dict(USUBJID=s["USUBJID"], PARCAT1="OVERALL", PARCAT2=drug, PARAMCD="TDOSE",
                             PARAM="Total dose administered", AVAL=float(nd * dose), AVALU="mg"))
            rows.append(dict(USUBJID=s["USUBJID"], PARCAT1="INDIVIDUAL", PARCAT2=drug, PARAMCD="DOSE",
                             PARAM="Dose administered during constant dosing interval", AVAL=float(dose), AVALU="mg"))
    return _bds(adsl, rows)


def make_adaette(adsl, adae=None, seed=SEED, effect=1.0):
    """Time to adverse events as collected: the time to the first event of
    each category (AETTE1-3), the number of events (AETOT1-3: AVAL is the
    count), the time to the end of the reporting period (AEREPTTE) and
    Hy's law times. The app adds is_event / n_events (zeal.preprocess)."""
    rng = _rng("ADAETTE", seed)
    rows = []
    for s in _records(_subjects(adsl)):
        eff = ARM_EFFECT.get(s["ARMCD"], 0.0) * effect
        years = float(rng.uniform(0.4, 2.8))
        for k, rate in ((1, 0.9), (2, 0.5), (3, 0.25)):
            t = rng.exponential(1 / (rate * (1 + 0.2 * eff)))
            ev = t <= years
            rows.append(dict(USUBJID=s["USUBJID"], PARAMCD=f"AETTE{k}", PARAM=f"Time to first occurrence of any adverse event category {k}",
                             AVAL=round(min(t, years), 4), AVALU="YEARS", CNSR=0 if ev else 1))
            cnt = int(rng.poisson(rate * (1 + 0.2 * eff) * years))
            rows.append(dict(USUBJID=s["USUBJID"], PARAMCD=f"AETOT{k}", PARAM=f"Number of occurrences of any adverse event category {k}",
                             AVAL=float(cnt), AVALU="COUNT", CNSR=np.nan))
        rows.append(dict(USUBJID=s["USUBJID"], PARAMCD="AEREPTTE", PARAM="Time to end of AE reporting period",
                         AVAL=round(years, 4), AVALU="YEARS", CNSR=0))
        for cd, param, rate in (("HYSTTEUL", "Time to Hy's Law Elevation in relation to ULN", 0.12),
                                ("HYSTTEBL", "Time to Hy's Law Elevation in relation to Baseline", 0.15)):
            t = rng.exponential(365 / (rate * (1 + 0.3 * eff)))
            c = years * 365
            rows.append(dict(USUBJID=s["USUBJID"], PARAMCD=cd, PARAM=param, AVAL=round(min(t, c), 1), AVALU="DAYS",
                             CNSR=0 if t <= c else 1))
    return _bds(adsl, rows)


# -- example datasets (tlg_example_data) ------------------------------------------------------
PK_TIMES = [0, 0.5, 1, 1.5, 2, 3, 4, 8, 12, 24]


def make_adpc(adsl):
    rng = _rng("ADPC")
    rows = []
    for s in _records(_subjects(adsl)):
        if s["ARMCD"] == "ARM B":
            continue
        ka, ke = rng.lognormal(math.log(1.2), 0.2), rng.lognormal(math.log(0.12), 0.2)
        dose = 200
        vd = rng.lognormal(math.log(30), 0.25)
        for day, vis in ((1, "Day 1"), (2, "Day 2")):
            for t in PK_TIMES:
                c = 0.0 if t == 0 else dose / vd * ka / (ka - ke) * (math.exp(-ke * t) - math.exp(-ka * t))
                rows.append(dict(USUBJID=s["USUBJID"], PARAMCD="DRUGX", PARAM="Plasma Drug X", AVAL=round(c * rng.lognormal(0, 0.08), 3),
                                 AVALU="ug/mL", NFRLT=float(t + 24 * (day - 1)), AFRLT=round(t + 24 * (day - 1) + rng.uniform(0, .1), 2),
                                 AVISIT=vis, PCSPEC="PLASMA"))
            for t in (0, 4, 8, 12, 24):
                amt = 0.0 if t == 0 else dose * 0.3 * (1 - math.exp(-ke * t)) * rng.uniform(0.1, 0.3)
                rows.append(dict(USUBJID=s["USUBJID"], PARAMCD="DRUGXU", PARAM="Urine Drug X", AVAL=round(amt, 3),
                                 AVALU="mg", NFRLT=float(t + 24 * (day - 1)), AFRLT=float(t + 24 * (day - 1)), AVISIT=vis, PCSPEC="URINE"))
    return _bds(adsl, rows)


def make_adpp(adsl):
    rng = _rng("ADPP")
    params = [("CMAX", "Max Conc", "ug/mL", 5.0, "Plasma"), ("AUCIFO", "AUC Infinity Obs", "h*ug/mL", 45.0, "Plasma"),
              ("TMAX", "Time of CMAX", "hr", 2.0, "Plasma"), ("LAMZHL", "Half-Life Lambda z", "hr", 6.0, "Plasma"),
              ("CL", "Total CL Obs", "L/hr", 4.5, "Plasma"),
              ("RCAMINT", "Amt Rec from T1 to T2", "mg", 18.0, "Urine"), ("RENALCL", "Renal CL", "L/hr", 1.4, "Urine"),
              ("RENALCLD", "Renal CL Norm by Dose", "L/hr/mg", 0.007, "Urine")]
    rows = []
    for s in _records(_subjects(adsl)):
        if s["ARMCD"] == "ARM B":
            continue
        f = 1.15 if s["ARMCD"] == "ARM C" else 1.0
        for day, vis in ((1, "Day 1"), (2, "Day 2")):
            for cd, param, unit, mean, spec in params:
                rows.append(dict(USUBJID=s["USUBJID"], PARAMCD=cd, PARAM=param, AVAL=round(mean * f * rng.lognormal(0, 0.25), 4),
                                 AVALU=unit, AVISIT=vis, PPSPEC=spec))
    return _bds(adsl, rows)


def make_adab(adsl):
    rng = _rng("ADAB")
    rows = []
    params = [("R1800000", "ADA interpreted per sample result"), ("RESULT1", "Baseline ADA"),
              ("ADASTAT1", "Treatment Emergent ADA"), ("INDUCD1", "Treatment induced ADA"),
              ("ENHANCD1", "Treatment enhanced ADA"), ("PERSADA1", "Persistent ADA"), ("TRANADA1", "Transient ADA"),
              ("R1800001", "NAb interpreted per sample result"), ("ADAPREV1", "ADA prevalence (baseline)")]
    for s in _records(_subjects(adsl)):
        if s["ARMCD"] == "ARM B":
            continue
        pos_base = rng.random() < 0.08
        emergent = rng.random() < 0.18
        for vis, day in (("Day 1", 1), ("Day 15", 15), ("Day 29", 29)):
            pos = pos_base if vis == "Day 1" else (emergent and rng.random() < 0.8)
            rows.append(dict(USUBJID=s["USUBJID"], PARAMCD=params[0][0], PARAM=params[0][1], AVALC="POSITIVE" if pos else "NEGATIVE",
                             AVAL=float(rng.lognormal(3, 1)) if pos else np.nan, AVALU="titer", AVISIT=vis))
            rows.append(dict(USUBJID=s["USUBJID"], PARAMCD=params[7][0], PARAM=params[7][1],
                             AVALC="POSITIVE" if pos and rng.random() < 0.4 else "NEGATIVE", AVAL=np.nan, AVALU="", AVISIT=vis))
        flags = {"RESULT1": pos_base, "ADASTAT1": emergent, "INDUCD1": emergent and not pos_base,
                 "ENHANCD1": emergent and pos_base, "PERSADA1": emergent and rng.random() < 0.5,
                 "TRANADA1": emergent and rng.random() < 0.5, "ADAPREV1": pos_base}
        for cd, param in params:
            if cd in flags:
                rows.append(dict(USUBJID=s["USUBJID"], PARAMCD=cd, PARAM=param, AVALC="Y" if flags[cd] else "N",
                                 AVAL=float(flags[cd]), AVALU="", AVISIT="Day 29"))
    return _bds(adsl, rows)


MH_TERMS = [("Hypertension", "VASCULAR DISORDERS"), ("Type 2 diabetes mellitus", "METABOLISM AND NUTRITION DISORDERS"),
            ("Asthma", "RESPIRATORY, THORACIC AND MEDIASTINAL DISORDERS"), ("Osteoarthritis", "MUSCULOSKELETAL AND CONNECTIVE TISSUE DISORDERS"),
            ("Depression", "PSYCHIATRIC DISORDERS"), ("Hypothyroidism", "ENDOCRINE DISORDERS"),
            ("Gastrooesophageal reflux disease", "GASTROINTESTINAL DISORDERS"), ("Migraine", "NERVOUS SYSTEM DISORDERS")]


def make_admh(adsl):
    rng = _rng("ADMH")
    rows = []
    for s in _records(_subjects(adsl)):
        for k in range(int(rng.poisson(1.4))):
            term, soc = MH_TERMS[int(rng.integers(0, len(MH_TERMS)))]
            st_ = int(-rng.integers(30, 3000))
            rows.append(dict(USUBJID=s["USUBJID"], MHSEQ=k + 1, MHTERM=term, MHDECOD=term.upper(), MHBODSYS=soc,
                             ASTDY=st_, AENDY=np.nan if rng.random() < 0.7 else st_ + int(rng.integers(10, 500)),
                             ATIREL="PRIOR" if rng.random() < 0.8 else "PRIOR_CONCOMITANT"))
    return _bds(adsl, rows)


def make_adhy(adsl):
    rng = _rng("ADHY")
    crit = [("ALTASTUL", "ALT or AST >3xULN"), ("ALTUL3", "ALT >3xULN"), ("ASTUL3", "AST >3xULN"),
            ("BILIUL2", "BILI >2xULN"), ("HYSLAWUL", "Hy's Law: ALT or AST >3xULN and BILI >2xULN"),
            ("ALTASTBL", "ALT or AST >3x Baseline"), ("BILIBL2", "BILI >2x Baseline"),
            ("HYSLAWBL", "Hy's Law: ALT or AST >3x Baseline and BILI >2x Baseline")]
    rows = []
    for s in _records(_subjects(adsl)):
        eff = ARM_EFFECT.get(s["ARMCD"], 0.0)
        for vis in ("WEEK 1 DAY 8", "WEEK 2 DAY 15", "WEEK 3 DAY 22", "WEEK 4 DAY 29"):
            for cd, param in crit:
                p = 0.05 + 0.03 * eff if "Hy" not in param else 0.015 + 0.01 * eff
                rows.append(dict(USUBJID=s["USUBJID"], PARAMCD=cd, PARAM=param, AVALC="Y" if rng.random() < p else "N",
                                 AVISIT=vis))
    return _bds(adsl, rows)


EXAMPLES = {"ADPC": make_adpc, "ADPP": make_adpp, "ADAB": make_adab, "ADMH": make_admh, "ADHY": make_adhy}


# the raw datasets of the app's data contract, and what draws each one (its
# arguments: zeal.ingest's synthetic settings, `args` per dataset)
RAW = ["ADSL", "ADAE", "ADAETTE", "ADCM", "ADEG", "ADEX", "ADLB", "ADQS", "ADRS", "ADTTE", "ADVS"]
GENERATORS = {"ADAETTE": make_adaette, "ADCM": make_adcm, "ADEG": make_adeg, "ADEX": make_adex, "ADLB": make_adlb,
              "ADQS": make_adqs, "ADRS": make_adrs, "ADTTE": make_adtte, "ADVS": make_advs}
# ADSL and ADAE come from SDTM (zeal.fixtures.make_sdtm: its arguments)
SDTM_ARGS = {"ADSL": {"n_screen_fail"}, "ADAE": {"max_n_aes"}}


def generator_args() -> dict[str, set]:
    """The arguments each raw dataset's generator takes (besides the seed)."""
    import inspect
    out = {k: set(v) for k, v in SDTM_ARGS.items()}
    for k, f in GENERATORS.items():
        out[k] = {n for n in inspect.signature(f).parameters if n not in ("adsl", "adae", "seed")}
    return out


def raw_datasets(adsl0: pd.DataFrame, adae0: pd.DataFrame, seed: int = SEED, args: dict | None = None) -> dict:
    """The study's raw ADaM datasets (the data contract's 11), from its ADSL
    and ADAE: the others drawn for the same subjects with `seed`, each
    generator with its `args`."""
    args = args or {}
    adsl = tlg_adsl(adsl0)
    adae = tlg_adae(adae0, adsl)
    out = {"ADSL": adsl, "ADAE": adae}
    for k in RAW[2:]:
        kw = dict(args.get(k) or {})
        out[k] = GENERATORS[k](adsl, seed=seed, **kw) if k != "ADAETTE" else make_adaette(adsl, adae, seed=seed, **kw)
    labels = dict(adsl.attrs.get("labels") or {})
    for k, df in out.items():
        if k in ("ADSL", "ADAE"):
            continue
        df.attrs["labels"] = {**{c: labels.get(c) for c in df.columns if labels.get(c)}, **{c: l for c, l in BDS_LABELS.items() if c in df.columns}}
        df.attrs["dataset"] = k
    return {k: out[k] for k in RAW}


@functools.lru_cache(maxsize=2)
def bundled_raw(sdtm_dir=None) -> dict:
    """The raw datasets of the committed study (zeal.ingest's "bundled" source)."""
    adsl0, adae0 = zeal_adsl_adae(str(sdtm_dir) if sdtm_dir else None)
    return raw_datasets(adsl0, adae0)


def synthetic_raw(n: int, seed: int, args: dict | None = None) -> dict:
    """Raw datasets of a freshly drawn study: `n` subjects (SDTM, then Zeal's
    pipelines), `seed` for every draw (zeal.ingest's "synthetic" source)."""
    from .. import fixtures
    args = args or {}
    sdtm = fixtures.make_sdtm(seed, n=n, **(args.get("ADSL") or {}), **(args.get("ADAE") or {}))
    adsl0, adae0 = adsl_adae(sdtm)
    return raw_datasets(adsl0, adae0, seed=seed, args={k: v for k, v in args.items() if k not in SDTM_ARGS})


@functools.lru_cache(maxsize=4)
def study(sdtm_dir=None) -> dict:
    """Every analysis dataset of the study: {name: pandas DataFrame} (labels
    in attrs): the raw datasets, pre-processed as the app does
    (zeal.preprocess)."""
    from .. import preprocess
    return preprocess.preprocess_adam(bundled_raw(sdtm_dir))["datasets"]


@functools.lru_cache(maxsize=8)
def _example_full(name):
    adsl = study()["ADSL"]
    df = EXAMPLES[name](adsl)
    labels = dict(adsl.attrs.get("labels") or {})
    df.attrs["labels"] = {**{c: labels.get(c) for c in df.columns if labels.get(c)}, **{c: l for c, l in BDS_LABELS.items() if c in df.columns}}
    return df


def example_data(name: str, adsl=None) -> pd.DataFrame:
    """tlg_example_data(): the example dataset, restricted to adsl's subjects
    (all of it when none match, as Gen 4's)."""
    key = name.upper()
    if key not in EXAMPLES:
        raise KeyError(f"no example dataset {name!r} (have {', '.join(EXAMPLES)})")
    df = _example_full(key)
    if adsl is not None and "USUBJID" in adsl.columns:
        keep = df["USUBJID"].isin(set(adsl["USUBJID"].astype(str)))
        if keep.any():
            out = df[keep].reset_index(drop=True)
            out.attrs = dict(df.attrs)
            return out
    return df
