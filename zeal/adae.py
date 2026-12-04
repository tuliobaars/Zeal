# SPDX-License-Identifier: MIT
"""ADaM blocks: ADAE from SDTM AE and ADSL, one derivation per block.

The rules are written in zeal/specs/adae.json (ADaM OCCDS): one record per AE
record, the subject's variables from ADSL, analysis dates with their
imputations, the treatment-emergent flag, the analysis flag Gen 4's AE
tables filter on (ANL01FL), first-occurrence flags and standardised /
customised queries (SMQ, CQ). Conventions as zeal/adam.py.
"""
from __future__ import annotations

import calendar
import datetime as dt

import numpy as np
import pandas as pd

from .adam import BlockError, _blank_to_none, _need, parse_dtc, study_day, warn
from .registry import REF, arg, block, insert, reads

AE_KEEP = ["STUDYID", "USUBJID", "AESEQ", "AETERM", "AELLT", "AEDECOD", "AEHLT", "AEHLGT", "AEBODSYS", "AESOC", "AESEV",
           "AESER", "AEREL", "AEACN", "AEOUT", "AESCONG", "AESDISAB", "AESDTH", "AESHOSP", "AESLIFE", "AESMIE", "AETOXGR",
           "AESTDTC", "AEENDTC"]
ADSL_CARRY = ["SUBJID", "SITEID", "AGE", "AGEGR1", "SEX", "RACE", "ETHNIC", "COUNTRY", "REGION1", "ARM", "ARMCD", "ACTARM",
              "ACTARMCD", "TRT01P", "TRT01A", "TRTSDTM", "TRTSDT", "TRTEDT", "SAFFL", "ITTFL", "STRATA1", "STRATA2",
              "BMRKR1", "BMRKR2"]

SMQ01 = {"prefix": "SMQ01", "name": "Severe cutaneous adverse reactions (SMQ)", "scope": "BROAD", "terms": ["RASH", "PRURITUS"]}
SMQ02 = {"prefix": "SMQ02", "name": "Drug related hepatic disorders (SMQ)", "scope": "NARROW",
         "terms": ["ALANINE AMINOTRANSFERASE INCREASED"]}
CQ01 = {"prefix": "CQ01", "name": "Infections (CQ)", "terms": ["PNEUMONIA", "URINARY TRACT INFECTION", "SEPSIS"]}


@block(
    "adam.adae_from_ae", "ADAE from AE", "adam",
    "Starts ADAE from the adverse events (AE): one row per reported event, with its terms (reported, lowest level, "
    "preferred, body system), severity, seriousness, causality, action and outcome, and its dates as collected.",
    summary="Events of AE",
    reads=[reads("data", "AE", AE_KEEP)],
    derives=AE_KEEP, rows="any", hint="adae", dataset=("ADAE",), stage="start", icon="ae",
)
def adae_from_ae(data):
    _need(data, AE_KEEP, "AE")
    out = data[AE_KEEP].copy()
    if out.duplicated(["STUDYID", "USUBJID", "AESEQ"]).any():
        raise BlockError("AE has more than one record per STUDYID, USUBJID, AESEQ")
    for c in AE_KEEP:
        if c != "AESEQ":
            out[c] = _blank_to_none(out[c])
    out["AESEQ"] = pd.to_numeric(out["AESEQ"]).astype("Int64")
    return out.reset_index(drop=True)


@block(
    "adam.merge_adsl", "Subject data from ADSL", "adam",
    "Adds each subject's variables from ADSL (arm, treatment dates, populations, demographics) to every record "
    "(an event of ADAE, a result of ADLB), matching on USUBJID. Records of subjects not in ADSL keep missing values "
    "(with a warning).",
    summary="Add {vars} from {adsl}",
    args=[arg("adsl", "From (ADSL)", "data", main=True), arg("vars", "Variables", "strings", main=True)],
    insert=insert(adsl=REF, vars=ADSL_CARRY),
    reads=[reads("adsl", "ADSL", ["USUBJID"])],
    requires=["USUBJID"], derives={"arg": "vars"}, dataset=("ADAE", "ADLB"), stage="merge", icon="link",
)
def merge_adsl(data, adsl, vars=tuple(ADSL_CARRY)):
    vars = [vars] if isinstance(vars, str) else list(vars)
    _need(adsl, ["USUBJID"] + vars, "ADSL")
    if adsl["USUBJID"].duplicated().any():
        raise BlockError("ADSL has more than one row per subject")
    keep = data.drop(columns=[c for c in vars if c in data.columns])
    out = keep.merge(adsl[["USUBJID"] + vars], on="USUBJID", how="left", validate="many_to_one")
    orphans = ~data["USUBJID"].isin(set(adsl["USUBJID"]))
    if orphans.any():
        warn(f"{int(orphans.sum())} events of {data.loc[orphans, 'USUBJID'].nunique()} subjects not in ADSL")
    for c in vars:
        if out[c].dtype == object:
            out[c] = out[c].where(out[c].notna(), None)
    return out


@block(
    "adam.derive_trt_period", "Treatment of the record", "adam",
    "The planned and actual treatment each record is analysed under: with a single treatment period, the "
    "subject's TRT01P and TRT01A.",
    summary="TRTP and TRTA from TRT01P, TRT01A",
    requires=["TRT01P", "TRT01A"], derives=["TRTP", "TRTA"], dataset=("ADAE", "ADLB"), stage="merge", icon="treatment",
)
def derive_trt_period(data):
    out = data.copy()
    out["TRTP"] = out["TRT01P"].astype(object).where(out["TRT01P"].notna(), None)
    out["TRTA"] = out["TRT01A"].astype(object).where(out["TRT01A"].notna(), None)
    return out


def _last_day(y, m):
    return calendar.monthrange(y, m)[1]


def impute_start(dtc, trtsdt):
    """ASTDT, ASTDTF from AESTDTC: a partial date gets the first day of the
    month (flag D) or year (flag M), or the first dose if that falls in the
    same month / year and after it (so an event of the first dose month is not
    put before the first dose)."""
    if dtc is None or (isinstance(dtc, float) and dtc != dtc) or str(dtc).strip() == "":
        return None, None
    d, flag, _ = parse_dtc(dtc, date_imputation="first")
    d = d.date() if d else None
    if flag and trtsdt is not None and not pd.isna(trtsdt):
        t = pd.Timestamp(trtsdt).date()
        same = (t.year == d.year and t.month == d.month) if flag == "D" else t.year == d.year
        if same and t > d:
            d = t
    return d, flag


def impute_end(dtc):
    """AENDT, AENDTF from AEENDTC: a partial date gets the last day of the month
    (D) or year (M)."""
    if dtc is None or (isinstance(dtc, float) and dtc != dtc) or str(dtc).strip() == "":
        return None, None
    s = str(dtc).strip()
    if len(s) >= 10:
        return parse_dtc(s)[0].date(), None
    y = int(s[:4])
    if len(s) == 7:
        m = int(s[5:7])
        return dt.date(y, m, _last_day(y, m)), "D"
    return dt.date(y, 12, 31), "M"


@block(
    "adam.derive_ae_dates", "Event dates", "adam",
    "The start and end of each event as dates, a partial date completed (start: the first day, but not before a "
    "first dose of the same month; end: the last day) and flagged, with study days from the first dose and the "
    "duration in days.",
    summary="Start, end, study days and duration",
    requires=["AESTDTC", "AEENDTC", "TRTSDT"],
    derives=["ASTDT", "ASTDTF", "AENDT", "AENDTF", "ASTDY", "AENDY", "ADURN", "ADURU"],
    dataset=("ADAE",), stage="timing", icon="dates",
)
def derive_ae_dates(data):
    out = data.copy()
    st = [impute_start(a, t) for a, t in zip(out["AESTDTC"], out["TRTSDT"])]
    en = [impute_end(a) for a in out["AEENDTC"]]
    out["ASTDT"] = pd.to_datetime([x[0] for x in st])
    out["ASTDTF"] = pd.Series([x[1] for x in st], index=out.index, dtype=object)
    out["AENDT"] = pd.to_datetime([x[0] for x in en])
    out["AENDTF"] = pd.Series([x[1] for x in en], index=out.index, dtype=object)
    trt = pd.to_datetime(out["TRTSDT"])
    out["ASTDY"] = study_day(out["ASTDT"], trt)
    out["AENDY"] = study_day(out["AENDT"], trt)
    dur = (out["AENDT"] - out["ASTDT"]).dt.days + 1
    if (dur < 1).any():
        warn(f"{int((dur < 1).sum())} events end before they start")
    out["ADURN"] = dur.astype("Int64")
    out["ADURU"] = pd.Series(np.where(out["ADURN"].isna(), None, "DAYS"), index=out.index, dtype=object)
    return out


@block(
    "adam.derive_trtemfl", "Treatment-emergent", "adam",
    "Flags the events that started on or after the first dose and no later than the window after the last dose "
    "(TRTEMFL = Y).",
    summary="TEAE from the first dose to the last + {window?}{?window}{window?! 30} days",
    args=[arg("window", "Days after the last dose", "number", main=True)],
    insert=insert(window=30),
    requires=["ASTDT", "TRTSDT", "TRTEDT"], derives=["TRTEMFL"], dataset=("ADAE",), stage="flags", icon="population",
)
def derive_trtemfl(data, window=30):
    if not isinstance(window, (int, float)) or window < 0:
        raise BlockError("the window is a number of days, 0 or more")
    out = data.copy()
    a = pd.to_datetime(out["ASTDT"]).dt.normalize()
    s = pd.to_datetime(out["TRTSDT"]).dt.normalize()
    e = pd.to_datetime(out["TRTEDT"]).dt.normalize() + pd.Timedelta(days=int(window))
    te = a.notna() & s.notna() & (a >= s) & (a <= e)
    out["TRTEMFL"] = pd.Series(np.where(te, "Y", None), index=out.index, dtype=object)
    return out


@block(
    "adam.derive_anl01fl", "Analysis flag", "adam",
    "Marks the records the analyses use (ANL01FL = Y): those with the chosen flag, by default the treatment-emergent "
    "events. Gen 4's adverse event tables keep ANL01FL = Y.",
    summary="ANL01FL where {flag?}{?flag}{flag?!TRTEMFL} is Y",
    args=[arg("flag", "From the flag", "choice", choices=['"TRTEMFL"'], main=True)],
    insert=insert(flag="TRTEMFL"),
    requires=["TRTEMFL"], derives=["ANL01FL"], dataset=("ADAE",), stage="flags", icon="population",
)
def derive_anl01fl(data, flag="TRTEMFL"):
    if flag not in data.columns:
        raise BlockError(f"no column {flag} to take the analysis flag from")
    out = data.copy()
    out["ANL01FL"] = pd.Series(np.where(out[flag] == "Y", "Y", None), index=out.index, dtype=object)
    return out


@block(
    "adam.derive_occurrence", "First occurrences", "adam",
    "Among the treatment-emergent events, in order of start (then AESEQ), flags each subject's first event, first "
    "event of each body system and first event of each preferred term, for counting patients once.",
    summary="AOCCFL, AOCCSFL, AOCCPFL",
    requires=["TRTEMFL", "ASTDT", "AESEQ", "AEBODSYS", "AEDECOD"], derives=["AOCCFL", "AOCCSFL", "AOCCPFL"],
    dataset=("ADAE",), stage="flags", icon="first",
)
def derive_occurrence(data):
    out = data.copy()
    te = out[out["TRTEMFL"] == "Y"].sort_values(["USUBJID", "ASTDT", "AESEQ"], kind="stable", na_position="last")
    for name, keys in (("AOCCFL", ["USUBJID"]), ("AOCCSFL", ["USUBJID", "AEBODSYS"]), ("AOCCPFL", ["USUBJID", "AEBODSYS", "AEDECOD"])):
        first = te.index[~te.duplicated(keys)]
        out[name] = pd.Series(None, index=out.index, dtype=object)
        out.loc[first, name] = "Y"
    return out


def _query(data, prefix, name, terms, scope=None):
    terms = [terms] if isinstance(terms, str) else list(terms or [])
    if not terms:
        raise BlockError("the query has no terms")
    hit = data["AEDECOD"].isin(terms)
    unseen = sorted(set(terms) - set(data["AEDECOD"].dropna()))
    if unseen:
        warn(f"terms of {prefix} not in the data: {', '.join(unseen)}")
    out = data.copy()
    out[prefix + "NAM"] = pd.Series(np.where(hit, name, None), index=out.index, dtype=object)
    if scope is not None:
        out[prefix + "SC"] = pd.Series(np.where(hit, scope, None), index=out.index, dtype=object)
    return out


@block(
    "adam.derive_smq", "Standardised query (SMQ)", "adam",
    "Marks the events whose preferred term belongs to a standardised MedDRA query: the query's name and scope "
    "(broad or narrow) on those events.",
    summary="{prefix}: {name}",
    args=[arg("prefix", "Variables", "choice", choices=['"SMQ01"', '"SMQ02"', '"SMQ03"'], main=True),
          arg("name", "Query", "text", main=True),
          arg("scope", "Scope", "choice", choices=['"BROAD"', '"NARROW"']),
          arg("terms", "Preferred terms", "strings")],
    insert=insert(prefix=SMQ01["prefix"], name=SMQ01["name"], scope=SMQ01["scope"], terms=SMQ01["terms"]),
    requires=["AEDECOD"], derives={"arg": "prefix", "suffixes": ["NAM", "SC"]}, dataset=("ADAE",), stage="events", icon="query",
)
def derive_smq(data, prefix="SMQ01", name=SMQ01["name"], scope="BROAD", terms=tuple(SMQ01["terms"])):
    if scope not in ("BROAD", "NARROW"):
        raise BlockError("the scope is BROAD or NARROW")
    return _query(data, prefix, name, terms, scope)


@block(
    "adam.derive_cq", "Customised query (CQ)", "adam",
    "Marks the events whose preferred term belongs to a query of the study's own (a customised query): its name on "
    "those events.",
    summary="{prefix}: {name}",
    args=[arg("prefix", "Variable", "choice", choices=['"CQ01"', '"CQ02"'], main=True),
          arg("name", "Query", "text", main=True), arg("terms", "Preferred terms", "strings")],
    insert=insert(prefix=CQ01["prefix"], name=CQ01["name"], terms=CQ01["terms"]),
    requires=["AEDECOD"], derives={"arg": "prefix", "suffixes": ["NAM"]}, dataset=("ADAE",), stage="events", icon="query",
)
def derive_cq(data, prefix="CQ01", name=CQ01["name"], terms=tuple(CQ01["terms"])):
    return _query(data, prefix, name, terms)
