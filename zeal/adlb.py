# SPDX-License-Identifier: MIT
"""ADaM blocks: ADLB from SDTM LB and ADSL, one derivation per block.

The rules are written in zeal/specs/adlb.json (ADaM BDS): one record per LB
record; the parameter (PARAMCD, PARAM) and its analysis value in standard
units; the subject's variables from ADSL; the analysis date, study day and
visit window; the on-treatment and analysis flags; the reference range
indicator and the toxicity grade; the baseline (the last non-missing value on
or before the first dose day), the change from it, the shift. Conventions as
zeal/adam.py.

Analysis windows (AVISIT from the study day, not from the visit collected):

  BASELINE  day 1 or before   the latest non-missing value is the baseline
  WEEK 2    days 2 to 21      target day 15
  WEEK 4    days 22 to 42     target day 29
  WEEK 8    days 43 to 70     target day 57
  WEEK 12   days 71 to 126    target day 85
  WEEK 24   days 127 to 210   target day 169
  WEEK 36   days 211 to 294   target day 253
  WEEK 48   days 295 to 378   target day 337

Of several records of one window, the analysis record (ANL01FL) is the one
nearest the target day (the later of two as near, then the higher LBSEQ).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .adam import BlockError, _blank_to_none, _need, parse_dtc, study_day, warn
from .registry import arg, block, insert, reads

LB_KEEP = ["STUDYID", "USUBJID", "LBSEQ", "LBTESTCD", "LBTEST", "LBCAT", "LBORRES", "LBORRESU", "LBSTRESN", "LBSTRESU",
           "LBSTNRLO", "LBSTNRHI", "LBNRIND", "LBSTAT", "LBBLFL", "VISITNUM", "VISIT", "LBDTC"]
LB_NUMERIC = ("LBSEQ", "LBSTRESN", "LBSTNRLO", "LBSTNRHI", "VISITNUM")
ADSL_CARRY_LB = ["SUBJID", "SITEID", "AGE", "AGEGR1", "SEX", "RACE", "ARM", "ARMCD", "ACTARM", "ACTARMCD", "TRT01P",
                 "TRT01A", "TRTSDT", "TRTEDT", "SAFFL", "ITTFL"]
PARAM_ORDER = ["ALT", "AST", "BILI", "CREAT", "HGB"]

# (AVISIT, AVISITN, first study day, last study day, target day); the baseline window: day 1 or before
WINDOWS = [("WEEK 2", 2, 2, 21, 15), ("WEEK 4", 4, 22, 42, 29), ("WEEK 8", 8, 43, 70, 57), ("WEEK 12", 12, 71, 126, 85),
           ("WEEK 24", 24, 127, 210, 169), ("WEEK 36", 36, 211, 294, 253), ("WEEK 48", 48, 295, 378, 337)]

# toxicity grades (a simplified NCI-CTCAE v5): above the upper limit (multiples of ANRHI, grades 1 to 4), or below
# the lower limit (HGB, g/L: negative grades, as Gen 4's lab tables write them)
TOX_HIGH = {"ALT": (1, 3, 5, 20), "AST": (1, 3, 5, 20), "BILI": (1, 1.5, 3, 10), "CREAT": (1, 1.5, 3, 6)}
TOX_LOW = {"HGB": (100.0, 80.0)}  # grade -1 below ANRLO, -2 below 100 g/L, -3 below 80 g/L


@block(
    "adam.adlb_from_lb", "ADLB from LB", "adam",
    "Starts ADLB from the laboratory results (LB): one row per result, with its test, category, the result as "
    "collected and in standard units with its normal range, the visit and date as collected.",
    summary="Results of LB",
    reads=[reads("data", "LB", LB_KEEP)],
    derives=LB_KEEP, rows="any", hint="adlb", dataset=("ADLB",), stage="start", icon="lab",
)
def adlb_from_lb(data):
    _need(data, LB_KEEP, "LB")
    out = data[LB_KEEP].copy()
    if out.duplicated(["STUDYID", "USUBJID", "LBSEQ"]).any():
        raise BlockError("LB has more than one record per STUDYID, USUBJID, LBSEQ")
    for c in LB_KEEP:
        if c in LB_NUMERIC:
            out[c] = pd.to_numeric(out[c])
        else:
            out[c] = _blank_to_none(out[c])
    out["LBSEQ"] = out["LBSEQ"].astype("Int64")
    return out.reset_index(drop=True)


@block(
    "adam.derive_param", "Parameters", "adam",
    "The analysis parameter of each result: PARAMCD from the test code, PARAM the test's name with its standard "
    "unit, PARAMN in the order given, PARCAT1 the category; AVAL the result in standard units, ANRLO and ANRHI its "
    "normal range.",
    summary="PARAMCD, PARAM, AVAL from {order?}{?order}{order?!the tests}",
    args=[arg("order", "Parameters in order", "strings", main=True)],
    insert=insert(order=PARAM_ORDER),
    requires=["LBTESTCD", "LBTEST", "LBCAT", "LBSTRESN", "LBSTRESU", "LBSTNRLO", "LBSTNRHI"],
    derives=["PARAMCD", "PARAM", "PARAMN", "PARCAT1", "AVAL", "ANRLO", "ANRHI"], dataset=("ADLB",), stage="start", icon="lab",
)
def derive_param(data, order=tuple(PARAM_ORDER)):
    order = [order] if isinstance(order, str) else list(order or [])
    out = data.copy()
    codes = sorted(set(out["LBTESTCD"].dropna()))
    rank = {c: i + 1 for i, c in enumerate(order)}
    for c in codes:
        if c not in rank:
            rank[c] = len(rank) + 1
    units = {}
    for c, u in zip(out["LBTESTCD"], out["LBSTRESU"]):
        if u is not None and u == u:
            units.setdefault(c, set()).add(u)
    mixed = {c: u for c, u in units.items() if len(u) > 1}
    if mixed:
        raise BlockError("a test with more than one standard unit: " + ", ".join(f"{c} ({', '.join(sorted(u))})" for c, u in mixed.items()))
    unit = {c: next(iter(u)) for c, u in units.items()}
    out["PARAMCD"] = out["LBTESTCD"].astype(object)
    out["PARAM"] = [None if t is None else (f"{t} ({unit[c]})" if c in unit else t) for c, t in zip(out["LBTESTCD"], out["LBTEST"])]
    out["PARAMN"] = pd.array([rank.get(c) for c in out["LBTESTCD"]], dtype="Int64")
    out["PARCAT1"] = out["LBCAT"].astype(object)
    out["AVAL"] = pd.to_numeric(out["LBSTRESN"]).astype("float64")
    out["ANRLO"] = pd.to_numeric(out["LBSTNRLO"]).astype("float64")
    out["ANRHI"] = pd.to_numeric(out["LBSTNRHI"]).astype("float64")
    return out


def window_of(ady):
    """(AVISIT, AVISITN, target day) of a study day; (None, None, None) outside every window."""
    if ady is None or ady is pd.NA or (isinstance(ady, float) and ady != ady):
        return None, None, None
    if ady <= 1:
        return "BASELINE", 0, 1
    for name, n, lo, hi, target in WINDOWS:
        if lo <= ady <= hi:
            return name, n, target
    return None, None, None


@block(
    "adam.derive_lb_dates", "Analysis dates and visits", "adam",
    "The date of each result (ADT, from LBDTC; a partial date is not a date), its study day from the first dose "
    "(ADY) and its analysis visit by the study's windows (AVISIT, AVISITN): day 1 or before is BASELINE, then WEEK 2 "
    "(days 2 to 21), WEEK 4 (22 to 42), ... WEEK 48 (295 to 378).",
    summary="ADT, ADY, AVISIT by windows",
    requires=["LBDTC", "TRTSDT"], derives=["ADT", "ADY", "AVISIT", "AVISITN"], dataset=("ADLB",), stage="timing", icon="dates",
)
def derive_lb_dates(data):
    out = data.copy()
    adt = []
    for v in out["LBDTC"]:
        d = parse_dtc(v)[0] if v is not None and str(v)[:10].count("-") == 2 and len(str(v)) >= 10 else None
        adt.append(d.date() if d else None)
    out["ADT"] = pd.to_datetime(pd.Series(adt, index=out.index, dtype=object))
    out["ADY"] = study_day(out["ADT"], pd.to_datetime(out["TRTSDT"]))
    w = [window_of(None if pd.isna(x) else int(x)) for x in out["ADY"]]
    out["AVISIT"] = pd.Series([x[0] for x in w], index=out.index, dtype=object)
    out["AVISITN"] = pd.array([x[1] for x in w], dtype="Int64")
    late = out["ADY"].notna() & out["AVISIT"].isna()
    if late.any():
        warn(f"{int(late.sum())} results after the last window (day 378): no analysis visit")
    return out


@block(
    "adam.derive_ontrtfl", "On treatment", "adam",
    "Flags the results taken after the first dose day and no later than the window after the last dose "
    "(ONTRTFL = Y).",
    summary="On treatment: after the first dose to the last + {window?}{?window}{window?! 30} days",
    args=[arg("window", "Days after the last dose", "number", main=True)],
    insert=insert(window=30),
    requires=["ADT", "TRTSDT", "TRTEDT"], derives=["ONTRTFL"], dataset=("ADLB",), stage="flags", icon="population",
)
def derive_ontrtfl(data, window=30):
    if not isinstance(window, (int, float)) or window < 0:
        raise BlockError("the window is a number of days, 0 or more")
    out = data.copy()
    a = pd.to_datetime(out["ADT"]).dt.normalize()
    s = pd.to_datetime(out["TRTSDT"]).dt.normalize()
    e = pd.to_datetime(out["TRTEDT"]).dt.normalize() + pd.Timedelta(days=int(window))
    on = a.notna() & s.notna() & (a > s) & (a <= e)
    out["ONTRTFL"] = pd.Series(np.where(on, "Y", None), index=out.index, dtype=object)
    return out


@block(
    "adam.derive_lb_anl01fl", "Analysis record per visit", "adam",
    "Marks one record per subject, parameter and analysis visit (ANL01FL = Y), among those with a value: at BASELINE "
    "the latest on or before the first dose day; in a later window the one nearest its target day (the later of "
    "two as near).",
    summary="ANL01FL: one record per visit window",
    requires=["PARAMCD", "AVAL", "ADT", "ADY", "AVISIT", "LBSEQ", "TRTSDT"], derives=["ANL01FL"], dataset=("ADLB",),
    stage="flags", icon="first",
)
def derive_lb_anl01fl(data):
    out = data.copy()
    targets = {"BASELINE": None, **{w[0]: w[4] for w in WINDOWS}}
    ok = out["AVAL"].notna() & out["ADT"].notna() & out["AVISIT"].notna()
    base = ok & (out["AVISIT"] == "BASELINE") & (pd.to_datetime(out["ADT"]) <= pd.to_datetime(out["TRTSDT"]))
    post = ok & (out["AVISIT"] != "BASELINE")
    flag = pd.Series(None, index=out.index, dtype=object)
    b = out[base].sort_values(["USUBJID", "PARAMCD", "ADT", "LBSEQ"], kind="stable")
    flag.loc[b.index[~b.duplicated(["USUBJID", "PARAMCD"], keep="last")]] = "Y"
    p = out[post].copy()
    if len(p):
        p["_dist"] = (p["ADY"].astype("float64") - p["AVISIT"].map(targets).astype("float64")).abs()
        p["_negady"] = -p["ADY"].astype("float64")
        p["_negseq"] = -p["LBSEQ"].astype("float64")
        p = p.sort_values(["USUBJID", "PARAMCD", "AVISIT", "_dist", "_negady", "_negseq"], kind="stable")
        flag.loc[p.index[~p.duplicated(["USUBJID", "PARAMCD", "AVISIT"])]] = "Y"
    out["ANL01FL"] = flag
    return out


@block(
    "adam.derive_anrind", "Reference range indicator", "adam",
    "Each value against its normal range: LOW below ANRLO, HIGH above ANRHI, NORMAL within (a value on a limit is "
    "NORMAL); missing when the value or the range is.",
    summary="ANRIND from AVAL, ANRLO, ANRHI",
    requires=["AVAL", "ANRLO", "ANRHI"], derives=["ANRIND"], dataset=("ADLB",), stage="events", icon="flags",
)
def derive_anrind(data):
    out = data.copy()
    v, lo, hi = out["AVAL"], out["ANRLO"], out["ANRHI"]
    known = v.notna() & lo.notna() & hi.notna()
    ind = np.select([v < lo, v > hi], ["LOW", "HIGH"], "NORMAL")
    out["ANRIND"] = pd.Series(np.where(known, ind, None), index=out.index, dtype=object)
    return out


def tox_grade(paramcd, aval, anrlo, anrhi):
    """ATOXGR of one value: "0" to "4" above the upper limit, "-1" to "-3" below the lower one (HGB); None if unknown."""
    if aval is None or aval != aval:
        return None
    if paramcd in TOX_HIGH:
        if anrhi is None or anrhi != anrhi or anrhi <= 0:
            return None
        r = aval / anrhi
        g1, g2, g3, g4 = TOX_HIGH[paramcd]
        return "4" if r > g4 else "3" if r > g3 else "2" if r > g2 else "1" if r > g1 else "0"
    if paramcd in TOX_LOW:
        if anrlo is None or anrlo != anrlo:
            return None
        c2, c3 = TOX_LOW[paramcd]
        return "-3" if aval < c3 else "-2" if aval < c2 else "-1" if aval < anrlo else "0"
    return None


@block(
    "adam.derive_lb_toxgr", "Toxicity grade", "adam",
    "The toxicity grade of each value (ATOXGR, a simplified NCI-CTCAE): for ALT and AST above 1, 3, 5 and 20 times "
    "the upper limit, bilirubin 1, 1.5, 3 and 10 times, creatinine 1, 1.5, 3 and 6 times (grades 1 to 4); "
    "hemoglobin below the lower limit, 100 and 80 g/L (grades -1 to -3); 0 otherwise.",
    summary="ATOXGR (NCI-CTCAE, simplified)",
    requires=["PARAMCD", "AVAL", "ANRLO", "ANRHI"], derives=["ATOXGR"], dataset=("ADLB",), stage="events", icon="warning",
)
def derive_lb_toxgr(data):
    out = data.copy()
    out["ATOXGR"] = pd.Series([tox_grade(c, v, lo, hi) for c, v, lo, hi in zip(out["PARAMCD"], out["AVAL"], out["ANRLO"], out["ANRHI"])],
                              index=out.index, dtype=object)
    return out


@block(
    "adam.derive_lb_baseline", "Baseline", "adam",
    "Each subject's baseline of each parameter: the latest non-missing value on or before the first dose day "
    "(ABLFL = Y; of two on one day, the higher LBSEQ). BASE, BNRIND and BTOXGR are its value, range indicator and "
    "grade, on every record of the parameter.",
    summary="ABLFL, BASE, BNRIND, BTOXGR",
    requires=["PARAMCD", "AVAL", "ADT", "TRTSDT", "LBSEQ", "ANRIND", "ATOXGR"], derives=["ABLFL", "BASE", "BNRIND", "BTOXGR"],
    dataset=("ADLB",), stage="groups", icon="groups",
)
def derive_lb_baseline(data):
    out = data.copy()
    cand = out["AVAL"].notna() & out["ADT"].notna() & out["TRTSDT"].notna() & \
        (pd.to_datetime(out["ADT"]) <= pd.to_datetime(out["TRTSDT"]))
    b = out[cand].sort_values(["USUBJID", "PARAMCD", "ADT", "LBSEQ"], kind="stable")
    b = b[~b.duplicated(["USUBJID", "PARAMCD"], keep="last")]
    out["ABLFL"] = pd.Series(None, index=out.index, dtype=object)
    out.loc[b.index, "ABLFL"] = "Y"
    key = b.set_index(["USUBJID", "PARAMCD"])
    idx = pd.MultiIndex.from_arrays([out["USUBJID"], out["PARAMCD"]])
    out["BASE"] = key["AVAL"].reindex(idx).to_numpy(dtype="float64")
    out["BNRIND"] = pd.Series(key["ANRIND"].reindex(idx).to_numpy(), index=out.index, dtype=object)
    out["BTOXGR"] = pd.Series(key["ATOXGR"].reindex(idx).to_numpy(), index=out.index, dtype=object)
    for c in ("BNRIND", "BTOXGR"):
        out[c] = out[c].where(out[c].notna(), None)
    nob = out.loc[out["TRTSDT"].notna(), ["USUBJID", "PARAMCD"]].drop_duplicates()
    miss = len(nob) - len(b.merge(nob, on=["USUBJID", "PARAMCD"]))
    if miss > 0:
        warn(f"{miss} subject-parameters of treated subjects without a baseline value")
    return out


@block(
    "adam.derive_chg", "Change from baseline", "adam",
    "The change from baseline (CHG = AVAL - BASE) and the percent change (PCHG = CHG / BASE x 100, unless BASE is 0) "
    "of the results after the first dose day; missing on the baseline and before.",
    summary="CHG, PCHG after baseline",
    requires=["AVAL", "BASE", "ADT", "TRTSDT"], derives=["CHG", "PCHG"], dataset=("ADLB",), stage="groups", icon="analyze",
)
def derive_chg(data):
    out = data.copy()
    post = pd.to_datetime(out["ADT"]) > pd.to_datetime(out["TRTSDT"])
    chg = (out["AVAL"] - out["BASE"]).where(post)
    out["CHG"] = chg.astype("float64")
    base = out["BASE"].where(out["BASE"] != 0)
    out["PCHG"] = (chg / base * 100).astype("float64")
    return out


@block(
    "adam.derive_shift", "Shift from baseline", "adam",
    "The shift of each result after the first dose day from the baseline's range indicator: SHIFT1 = "
    "'<BNRIND> to <ANRIND>' (e.g. 'NORMAL to HIGH').",
    summary="SHIFT1: BNRIND to ANRIND",
    requires=["BNRIND", "ANRIND", "ADT", "TRTSDT"], derives=["SHIFT1"], dataset=("ADLB",), stage="groups", icon="arrow",
)
def derive_shift(data):
    out = data.copy()
    post = (pd.to_datetime(out["ADT"]) > pd.to_datetime(out["TRTSDT"])) & out["BNRIND"].notna() & out["ANRIND"].notna()
    out["SHIFT1"] = pd.Series([f"{b} to {a}" if p else None for p, b, a in zip(post, out["BNRIND"], out["ANRIND"])],
                              index=out.index, dtype=object)
    return out


ADLB_BLOCKS = {"adlb_from_lb", "derive_param", "derive_lb_dates", "derive_ontrtfl", "derive_lb_anl01fl", "derive_anrind",
               "derive_lb_toxgr", "derive_lb_baseline", "derive_chg", "derive_shift"}
