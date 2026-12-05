# SPDX-License-Identifier: MIT
"""ADaM blocks: ADLB from SDTM LB and ADSL, one derivation per block.

The rules are written in zeal/specs/adlb.json (ADaM BDS): one record per LB
record, the subject's variables from ADSL, the parameter and its analysis
value in standard (SI) units, the analysis date and study day, analysis
visits by windows of study days (with their target day), the baseline (the
last result on or before the first dose), on-treatment records, reference
range indicators, a toxicity grade (NCI CTCAE v5 for these tests), the
analysis record of each visit, and change from baseline. Conventions as
zeal/adam.py.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .adam import BlockError, _blank_to_none, _need, parse_dtc, study_day, tidy_sdtm, warn
from .registry import arg, block, insert, reads

LB_KEEP = ["STUDYID", "USUBJID", "LBSEQ", "LBTESTCD", "LBTEST", "LBCAT", "LBORRES", "LBORRESU", "LBSTRESC", "LBSTRESN",
           "LBSTRESU", "LBSTNRLO", "LBSTNRHI", "LBNRIND", "LBSTAT", "LBBLFL", "VISITNUM", "VISIT", "LBDTC"]
ADSL_CARRY_LB = ["SUBJID", "SITEID", "AGE", "AGEGR1", "SEX", "RACE", "COUNTRY", "ARM", "ARMCD", "ACTARM", "ACTARMCD",
                 "TRT01P", "TRT01A", "TRTSDT", "TRTEDT", "SAFFL", "ITTFL"]
# analysis visits: their target study day (the window of a visit runs half way to its neighbours')
VISIT_TARGETS = {"WEEK 4": 29, "WEEK 8": 57, "WEEK 12": 85, "WEEK 24": 169, "WEEK 36": 253, "WEEK 48": 337}
# NCI CTCAE v5, as multiples of the normal range's limits: (direction, [lower bounds of grades 1, 2, 3, 4])
#   ALT increased: > ULN - 3 x ULN: 1; > 3 - 5: 2; > 5 - 20: 3; > 20: 4
#   creatinine increased: > ULN - 1.5 x ULN: 1; > 1.5 - 3: 2; > 3 - 6: 3; > 6: 4
#   anemia (hemoglobin, g/L): < LLN - 100: 1; < 100 - 80: 2; < 80: 3 (grade 4: life-threatening, a clinical call)
TOX = {"ALT": ("HI", [1.0, 3.0, 5.0, 20.0]), "CREAT": ("HI", [1.0, 1.5, 3.0, 6.0]), "HGB": ("LO", [None, 100.0, 80.0])}


@block(
    "adam.adlb_from_lb", "ADLB from LB", "adam",
    "Starts ADLB from the laboratory results (LB): one row per result, with its test, category, the result as "
    "collected and in standard units, the normal range, the lab's indicator, the visit and the date. Results not "
    "done are kept (their value is missing).",
    summary="Results of LB",
    reads=[reads("data", "LB", LB_KEEP)],
    derives=LB_KEEP, rows="any", hint="adlb", dataset=("ADLB",), stage="start", icon="lab",
)
def adlb_from_lb(data):
    _need(data, LB_KEEP, "LB")
    out = tidy_sdtm(data[LB_KEEP], "LB").copy()
    if out.duplicated(["STUDYID", "USUBJID", "LBSEQ"]).any():
        raise BlockError("LB has more than one record per STUDYID, USUBJID, LBSEQ")
    for c in LB_KEEP:
        if c in ("LBSEQ", "LBSTRESN", "LBSTNRLO", "LBSTNRHI", "VISITNUM"):
            continue
        out[c] = _blank_to_none(out[c])
    out["LBSEQ"] = pd.to_numeric(out["LBSEQ"]).astype("Int64")
    for c in ("LBSTRESN", "LBSTNRLO", "LBSTNRHI", "VISITNUM"):
        raw = out[c].replace("", None) if out[c].dtype == object else out[c]
        num = pd.to_numeric(raw, errors="coerce")
        bad = raw.notna() & num.isna()
        if bad.any():
            raise BlockError(f"{c} is not a number for {int(bad.sum())} records, e.g. {raw[bad].iloc[0]!r}")
        out[c] = num.astype("float64")
    return out.reset_index(drop=True)


@block(
    "adam.derive_param", "Parameter and value", "adam",
    "The analysis parameter of each result (PARAMCD from the test code; PARAM: the test and its unit), its category, "
    "the analysis value in standard units (AVAL, and AVALC as the lab wrote it: '<5' stays text) and the normal range.",
    summary="PARAM and AVAL from the standard results",
    requires=["LBTESTCD", "LBTEST", "LBCAT", "LBSTRESN", "LBSTRESC", "LBSTRESU", "LBSTNRLO", "LBSTNRHI"],
    derives=["PARAMCD", "PARAM", "PARCAT1", "AVAL", "AVALC", "AVALU", "ANRLO", "ANRHI"], dataset=("ADLB",), stage="merge",
    icon="lab",
)
def derive_param(data):
    out = data.copy()
    out["PARAMCD"] = out["LBTESTCD"].astype(object)
    unit = out["LBSTRESU"].astype(object)
    out["PARAM"] = pd.Series([None if t is None else (f"{t} ({u})" if u else str(t)) for t, u in zip(out["LBTEST"], unit)],
                             index=out.index, dtype=object)
    out["PARCAT1"] = out["LBCAT"].astype(object)
    out["AVAL"] = pd.to_numeric(out["LBSTRESN"]).astype("float64")
    out["AVALC"] = out["LBSTRESC"].astype(object).where(out["LBSTRESC"].notna(), None)
    out["AVALU"] = unit.where(unit.notna(), None)
    out["ANRLO"] = pd.to_numeric(out["LBSTNRLO"]).astype("float64")
    out["ANRHI"] = pd.to_numeric(out["LBSTNRHI"]).astype("float64")
    units = out.groupby("PARAMCD")["AVALU"].nunique()
    if (units > 1).any():
        raise BlockError(f"a parameter has more than one standard unit: {', '.join(units[units > 1].index)}")
    return out


@block(
    "adam.derive_lb_dates", "Result dates", "adam",
    "The analysis date of each result (ADT, from LBDTC; a partial date stays missing) and its study day from the "
    "first dose (ADY, no day 0).",
    summary="ADT and ADY from LBDTC",
    requires=["LBDTC", "TRTSDT"], derives=["ADT", "ADY"], dataset=("ADLB",), stage="timing", icon="dates",
)
def derive_lb_dates(data):
    out = data.copy()
    out["ADT"] = pd.to_datetime([None if p[0] is None else p[0].date() for p in (parse_dtc(x) for x in out["LBDTC"])])
    out["ADY"] = study_day(out["ADT"], pd.to_datetime(out["TRTSDT"]))
    return out


def _windows(targets: dict) -> list[tuple[str, float, int, int]]:
    """(visit, number, first day, last day): a visit's window runs half way to its neighbours' target days."""
    items = sorted(((str(k), int(v)) for k, v in targets.items()), key=lambda kv: kv[1])
    if not items or items[0][1] < 2:
        raise BlockError("the target days are after day 1 (day 1 and before: the baseline)")
    out = []
    for i, (name, t) in enumerate(items):
        lo = 2 if i == 0 else (items[i - 1][1] + t) // 2 + 1
        hi = (t + items[i + 1][1]) // 2 if i + 1 < len(items) else t + (t - (items[i - 1][1] if i else 1)) // 2
        out.append((name, i + 1.0, lo, hi))
    return out


@block(
    "adam.derive_ablfl", "Baseline record", "adam",
    "Flags the baseline of each subject and parameter (ABLFL = Y): the last result with a value on or before the "
    "first dose (by date, then visit number and sequence). A baseline not done leaves the one before it.",
    summary="ABLFL: the last value on or before the first dose",
    requires=["USUBJID", "PARAMCD", "AVAL", "ADT", "TRTSDT", "VISITNUM", "LBSEQ"], derives=["ABLFL"], dataset=("ADLB",),
    stage="flags", icon="first",
)
def derive_ablfl(data):
    out = data.copy()
    adt, trt = pd.to_datetime(out["ADT"]).dt.normalize(), pd.to_datetime(out["TRTSDT"]).dt.normalize()
    pre = out["AVAL"].notna() & adt.notna() & trt.notna() & (adt <= trt)
    cand = out[pre].assign(_adt=adt[pre]).sort_values(["USUBJID", "PARAMCD", "_adt", "VISITNUM", "LBSEQ"], kind="stable")
    last = cand.index[~cand.duplicated(["USUBJID", "PARAMCD"], keep="last")]
    out["ABLFL"] = pd.Series(np.where(out.index.isin(last), "Y", None), index=out.index, dtype=object)
    return out


@block(
    "adam.derive_avisit", "Analysis visits", "adam",
    "Puts each result in an analysis visit by its study day: the baseline record is BASELINE, other results of day 1 "
    "and before SCREENING; after day 1, the visit whose window holds the day (each window runs half way to the next "
    "visit's target day). Unscheduled results join a visit; results beyond the last window have none. The target day "
    "is kept (AWTARGET).",
    summary="AVISIT by study day windows",
    args=[arg("targets", "Visit = target day", "named", main=True)],
    insert=insert(targets=VISIT_TARGETS),
    requires=["ADY", "ABLFL"], derives=["AVISIT", "AVISITN", "AWTARGET"], dataset=("ADLB",), stage="flags", icon="dates",
)
def derive_avisit(data, targets=None):
    targets = dict(VISIT_TARGETS if targets is None else targets)
    wins = _windows(targets)
    out = data.copy()
    vis, num, aw = [], [], []
    for d, bl in zip(out["ADY"], out["ABLFL"]):
        if bl == "Y":
            vis.append("BASELINE")
            num.append(0.0)
            aw.append(1)
        elif d is None or pd.isna(d):
            vis.append(None)
            num.append(math.nan)
            aw.append(None)
        elif d <= 1:
            vis.append("SCREENING")
            num.append(-1.0)
            aw.append(None)
        else:
            w = next((w for w in wins if w[2] <= d <= w[3]), None)
            vis.append(w[0] if w else None)
            num.append(w[1] if w else math.nan)
            aw.append(int(targets[w[0]]) if w else None)
    out["AVISIT"] = pd.Series(vis, index=out.index, dtype=object)
    out["AVISITN"] = pd.Series(num, index=out.index, dtype="float64")
    out["AWTARGET"] = pd.Series(aw, index=out.index, dtype="Int64")
    beyond = out["ADY"].notna() & out["AVISIT"].isna()
    if beyond.any():
        warn(f"{int(beyond.sum())} results after the last window (day {wins[-1][3]}): no analysis visit")
    return out


@block(
    "adam.derive_ontrtfl", "On treatment", "adam",
    "Flags the results taken on treatment (ONTRTFL = Y): from the first dose to the last dose plus the window.",
    summary="ONTRTFL from the first dose to the last + {window?}{?window}{window?! 30} days",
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
    on = a.notna() & s.notna() & (a >= s) & (a <= e)
    out["ONTRTFL"] = pd.Series(np.where(on, "Y", None), index=out.index, dtype=object)
    return out


@block(
    "adam.derive_anrind", "Reference range indicator", "adam",
    "Where each value stands against its normal range (ANRIND): LOW below the lower limit, HIGH above the upper, "
    "NORMAL between them. A value the lab gave as text ('<5') keeps the lab's indicator.",
    summary="ANRIND from AVAL and the normal range",
    requires=["AVAL", "ANRLO", "ANRHI", "LBNRIND"], derives=["ANRIND"], dataset=("ADLB",), stage="flags", icon="range",
)
def derive_anrind(data):
    out = data.copy()
    v, lo, hi = out["AVAL"], out["ANRLO"], out["ANRHI"]
    ind = np.select([v.isna(), lo.notna() & (v < lo), hi.notna() & (v > hi)], ["", "LOW", "HIGH"], "NORMAL")
    lab = out["LBNRIND"].astype(object)
    out["ANRIND"] = pd.Series([(lab.iloc[i] or None) if ind[i] == "" else ind[i] for i in range(len(out))],
                              index=out.index, dtype=object)
    return out


def toxicity_grade(paramcd, aval, anrlo, anrhi):
    """The CTCAE grade of one value ("0" to "4"; None without a value or a rule)."""
    rule = TOX.get(paramcd)
    if rule is None or aval is None or (isinstance(aval, float) and math.isnan(aval)):
        return None
    direction, cuts = rule
    if direction == "HI":
        if anrhi is None or (isinstance(anrhi, float) and math.isnan(anrhi)) or anrhi <= 0:
            return None
        x = aval / anrhi
        return str(sum(1 for c in cuts if x > c))
    if anrlo is None or (isinstance(anrlo, float) and math.isnan(anrlo)):
        return None
    if aval >= anrlo:
        return "0"
    return "3" if aval < cuts[2] else ("2" if aval < cuts[1] else "1")


@block(
    "adam.derive_atoxgr", "Toxicity grade", "adam",
    "The NCI CTCAE v5 grade of each value (ATOXGR, 0 to 4): ALT and creatinine increased by multiples of the upper "
    "limit, anemia by the hemoglobin in g/L. Parameters without a rule have none.",
    summary="ATOXGR by NCI CTCAE v5",
    requires=["PARAMCD", "AVAL", "ANRLO", "ANRHI"], derives=["ATOXGR"], dataset=("ADLB",), stage="events", icon="flags",
)
def derive_atoxgr(data):
    out = data.copy()
    out["ATOXGR"] = pd.Series([toxicity_grade(p, None if pd.isna(a) else float(a), None if pd.isna(lo) else float(lo),
                                              None if pd.isna(hi) else float(hi))
                               for p, a, lo, hi in zip(out["PARAMCD"], out["AVAL"], out["ANRLO"], out["ANRHI"])],
                              index=out.index, dtype=object)
    none = sorted(set(out["PARAMCD"].dropna()) - set(TOX))
    if none:
        warn(f"no toxicity grading for {', '.join(none)}")
    return out


@block(
    "adam.derive_bds_anl01fl", "Analysis record of a visit", "adam",
    "Marks the records the analyses by visit use (ANL01FL = Y): each baseline, and in each post-baseline visit the "
    "on-treatment result with a value nearest the visit's target day (the later one on a tie).",
    summary="ANL01FL: one record per visit",
    requires=["USUBJID", "PARAMCD", "AVISIT", "AVISITN", "AWTARGET", "ADY", "AVAL", "ABLFL", "ONTRTFL", "LBSEQ"],
    derives=["ANL01FL"], dataset=("ADLB",), stage="flags", icon="population",
)
def derive_bds_anl01fl(data):
    out = data.copy()
    post = (out["AVISITN"] > 0) & out["AVAL"].notna() & (out["ONTRTFL"] == "Y") & out["ADY"].notna()
    c = out[post].copy()
    c["_dist"] = (c["ADY"].astype("float64") - c["AWTARGET"].astype("float64")).abs()
    c["_ady"] = -c["ADY"].astype("float64")
    c["_seq"] = -c["LBSEQ"].astype("float64")
    c = c.sort_values(["USUBJID", "PARAMCD", "AVISITN", "_dist", "_ady", "_seq"], kind="stable")
    pick = c.index[~c.duplicated(["USUBJID", "PARAMCD", "AVISITN"])]
    flag = out.index.isin(pick) | (out["ABLFL"] == "Y").to_numpy()
    out["ANL01FL"] = pd.Series(np.where(flag, "Y", None), index=out.index, dtype=object)
    return out


@block(
    "adam.derive_base", "Baseline and change", "adam",
    "Each record gets its subject's baseline for the parameter (BASE, BNRIND, BTOXGR: the ABLFL record's), and the "
    "post-baseline records the change (CHG = AVAL - BASE) and percent change (PCHG).",
    summary="BASE, CHG and PCHG",
    requires=["USUBJID", "PARAMCD", "AVAL", "ABLFL", "AVISITN", "ANRIND", "ATOXGR"],
    derives=["BASE", "BNRIND", "BTOXGR", "CHG", "PCHG"], dataset=("ADLB",), stage="groups", icon="vitals",
)
def derive_base(data):
    out = data.copy()
    bl = out[out["ABLFL"] == "Y"]
    if bl.duplicated(["USUBJID", "PARAMCD"]).any():
        raise BlockError("more than one baseline record (ABLFL) for a subject and parameter")
    key = list(zip(out["USUBJID"], out["PARAMCD"]))
    bkey = list(zip(bl["USUBJID"], bl["PARAMCD"]))
    base = dict(zip(bkey, bl["AVAL"]))
    bnr = dict(zip(bkey, bl["ANRIND"]))
    btox = dict(zip(bkey, bl["ATOXGR"]))
    out["BASE"] = pd.Series([base.get(k, math.nan) for k in key], index=out.index, dtype="float64")
    out["BNRIND"] = pd.Series([bnr.get(k) for k in key], index=out.index, dtype=object)
    out["BTOXGR"] = pd.Series([btox.get(k) for k in key], index=out.index, dtype=object)
    post = out["AVISITN"] > 0
    chg = (out["AVAL"] - out["BASE"]).where(post)
    out["CHG"] = chg.astype("float64")
    out["PCHG"] = (chg / out["BASE"] * 100).where(post & (out["BASE"] != 0)).astype("float64")
    return out
