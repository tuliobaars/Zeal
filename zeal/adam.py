# SPDX-License-Identifier: MIT
"""ADaM blocks: ADSL from SDTM, one derivation per block.

Every function here is a canvas block (see zeal/registry.py): its first
parameter, ``data``, is the block above it (the piped input), the others are
its arguments; a ``data`` argument (``ex``, ``ds``, ...) is a wire from an
SDTM dataset. The rules are written in the ADSL spec (zeal/specs/adsl.json),
variable by variable; each block derives the variables whose ``derived_by``
names it, and nothing else (the executor checks it).

Conventions
  text      Python str, missing = None
  integer   pandas Int64 (nullable)
  float     float64, missing = NaN
  date      datetime64[ns] at midnight; datetime: datetime64[ns]
  study day date - TRTSDT + 1 on or after TRTSDT, date - TRTSDT before (no day 0)
  rounding  half away from zero (as SAS's round() and {cards}' round5)

A block that finds something worth knowing but not fatal (a country without
a region) calls ``warn()``: the canvas shows it on the block.
"""
from __future__ import annotations

import contextvars
import datetime as dt
import json
import math
import re
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import numpy as np
import pandas as pd

from .registry import REF, arg, block, insert, reads

SPECS = Path(__file__).parent / "specs"

# ---- warnings collected per block run (zeal.graph reads them) --------------------------------

_warnings: contextvars.ContextVar[list | None] = contextvars.ContextVar("zeal_warnings", default=None)


def warn(msg: str) -> None:
    sink = _warnings.get()
    if sink is not None:
        sink.append(msg)


def collecting():
    """Context: collect warn() messages; returns (token, list)."""
    sink: list = []
    return _warnings.set(sink), sink


def stop_collecting(token) -> None:
    _warnings.reset(token)


class BlockError(ValueError):
    """A block cannot derive its variables from these data (shown on the block)."""


# ---- helpers -------------------------------------------------------------------------------

_ISO = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2})(?:T(\d{2}):(\d{2})(?::(\d{2}))?)?)?)?$")


def parse_dtc(s, *, time: str = "first", date_imputation: str | None = None):
    """An SDTM --DTC value -> (datetime or None, date flag, time flag).

    time            "first" (00:00:00) or "last" (23:59:59) for a missing time
    date_imputation None: a partial date gives None; "first": impute the
                    first day of the month / year
    flags (ADaM)    date: "D" day imputed, "M" month and day; time: "H" when
                    the whole time was imputed; a time without seconds gets
                    :00 without a flag (as admiral's ignore_seconds_flag)
    """
    if s is None or (isinstance(s, float) and math.isnan(s)) or str(s).strip() == "":
        return None, None, None
    m = _ISO.match(str(s).strip())
    if not m:
        raise BlockError(f"not an ISO 8601 date: {s!r}")
    y, mo, d, hh, mi, ss = m.groups()
    dflag = None
    if d is None:
        if date_imputation != "first":
            return None, None, None
        dflag = "M" if mo is None else "D"
        mo = mo or "01"
        d = "01"
    tflag = None
    if hh is None:
        tflag = "H"
        hh, mi, ss = ("00", "00", "00") if time == "first" else ("23", "59", "59")
    elif ss is None:
        ss = "00" if time == "first" else "59"
    return dt.datetime(int(y), int(mo), int(d), int(hh), int(mi), int(ss)), dflag, tflag


def study_day(date: pd.Series, ref: pd.Series) -> pd.Series:
    """ADaM study day, no day 0."""
    delta = (date.dt.normalize() - ref.dt.normalize()).dt.days
    out = delta.where(delta < 0, delta + 1)
    return out.astype("Int64")


def round_half_away(x: float, digits: int = 0) -> float:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return math.nan
    q = Decimal(1).scaleb(-digits)
    return float(Decimal(repr(x)).quantize(q, rounding=ROUND_HALF_UP))


def _need(df: pd.DataFrame, cols, what: str):
    miss = [c for c in cols if c not in df.columns]
    if miss:
        raise BlockError(f"{what} is missing columns: {', '.join(miss)}")


def _one_per_subject(df: pd.DataFrame, what: str):
    dup = df["USUBJID"][df["USUBJID"].duplicated()].unique()
    if len(dup):
        raise BlockError(f"{what}: {len(dup)} subjects have more than one record, e.g. {dup[0]}")


def _blank_to_none(s: pd.Series) -> pd.Series:
    return s.where(~(s.isna() | (s.astype(str).str.strip() == "")), None).astype(object)


_EDGES = re.compile(r"^\s+|\s+$")  # leading and trailing blanks (spaces, tabs, non-breaking spaces)
_SDTM_CODED: dict[str, list] = {}


def sdtm_coded(domain: str) -> list[str]:
    """The variables of an SDTM domain that hold controlled terms (zeal/specs/sdtm.json, "coded")."""
    if not _SDTM_CODED:
        spec = json.loads((SPECS / "sdtm.json").read_text())["domains"]
        _SDTM_CODED.update({k: list(v.get("coded", [])) for k, v in spec.items()})
    return _SDTM_CODED.get(str(domain).upper(), [])


def tidy_sdtm(df: pd.DataFrame, domain: str) -> pd.DataFrame:
    """SDTM as delivered is sometimes padded (' M', 'ARM A ') or in lower case ('scrnfail'): every text value
    trimmed, and the controlled terms (sdtm_coded()) in upper case, before a block compares them. What it changed
    is said on the block (a warning), never silently: the data are not what the spec says they should be."""
    if df is None or not isinstance(df, pd.DataFrame):
        return df
    coded = set(sdtm_coded(domain))
    out, changed = None, {}
    for c in df.columns:
        s = df[c]
        if s.dtype != object:
            continue
        is_text = s.map(lambda v: isinstance(v, str))
        if not is_text.any():
            continue
        txt = s[is_text].str.replace(_EDGES, "", regex=True)
        if c in coded:
            txt = txt.str.upper()
        diff = txt != s[is_text]
        if diff.any():
            if out is None:
                out = df.copy()
            out.loc[txt.index[diff], c] = txt[diff]
            changed[c] = int(diff.sum())
    if changed:
        warn(f"{domain}: {sum(changed.values())} values trimmed or put in upper case ({', '.join(sorted(changed))})")
    return df if out is None else out


def _merge(data: pd.DataFrame, right: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    """Left join per subject: `right` has USUBJID and `cols`, one row per subject.
    Replaces the columns if the input already has them (a block run twice)."""
    keep = data.drop(columns=[c for c in cols if c in data.columns])
    out = keep.merge(right[["USUBJID"] + cols], on="USUBJID", how="left", validate="one_to_one")
    return out


def adsl_spec() -> dict:
    return json.loads((SPECS / "adsl.json").read_text())


DM_KEEP = ["STUDYID", "USUBJID", "SUBJID", "SITEID", "INVID", "AGE", "AGEU", "SEX", "RACE", "ETHNIC", "COUNTRY",
           "ARM", "ARMCD", "ACTARM", "ACTARMCD", "RFSTDTC", "RFENDTC", "RFICDTC", "DTHDTC", "DTHFL"]

# ---- blocks --------------------------------------------------------------------------------


@block(
    "adam.adsl_from_dm", "ADSL from DM", "adam",
    "Starts ADSL from the demographics (DM): one row per subject, with its identifiers, age, sex, race, country and arms. "
    "Screen failures are left out unless you keep them.",
    summary="Subjects of DM{screen_failures?, with screen failures}",
    args=[arg("screen_failures", "Keep screen failures", "bool", main=True)],
    insert=insert(screen_failures=False),
    reads=[reads("data", "DM", DM_KEEP)],
    derives=DM_KEEP, rows="subject", hint="adsl", stage="start", icon="subjects"
)
def adsl_from_dm(data, screen_failures=False):
    _need(data, DM_KEEP, "DM")
    data = tidy_sdtm(data, "DM")
    _one_per_subject(data, "DM")
    out = data.copy()
    if not screen_failures:
        out = out[out["ARMCD"] != "SCRNFAIL"]
    out = out[DM_KEEP].reset_index(drop=True)
    for c in DM_KEEP:
        if c != "AGE":
            out[c] = _blank_to_none(out[c])
    out["AGE"] = pd.to_numeric(out["AGE"]).astype("Int64")
    return out


@block(
    "adam.merge_supp", "Supplemental qualifiers", "adam",
    "Adds variables kept in a SUPP-- dataset (e.g. stratification factors in SUPPDM): one column per QNAM, "
    "its value from QVAL. Columns listed as numbers are read as numbers.",
    summary="Add {qnams} from {supp}",
    args=[arg("supp", "From (SUPP--)", "data", main=True), arg("qnams", "Variables (QNAM)", "strings", main=True),
          arg("numeric", "As numbers", "strings", advanced=True)],
    insert=insert(supp=REF, qnams=["STRATA1", "STRATA2", "BMRKR1", "BMRKR2"], numeric=["BMRKR1"]),
    reads=[reads("supp", "SUPPDM", ["USUBJID", "RDOMAIN", "QNAM", "QVAL"])],
    requires=["USUBJID"], derives={"arg": "qnams"}, stage="merge", icon="supp"
)
def merge_supp(data, supp, qnams=("STRATA1", "STRATA2", "BMRKR1", "BMRKR2"), numeric=("BMRKR1",)):
    qnams = [qnams] if isinstance(qnams, str) else list(qnams)
    numeric = [numeric] if isinstance(numeric, str) else list(numeric or [])
    _need(supp, ["USUBJID", "QNAM", "QVAL"], "The SUPP-- dataset")
    supp = tidy_sdtm(supp, "SUPPDM")
    s = supp[supp["QNAM"].isin(qnams)]
    if "RDOMAIN" in s.columns and len(s):
        doms = set(s["RDOMAIN"])
        if doms - {"DM"}:
            raise BlockError(f"SUPP-- records are not for DM: RDOMAIN {sorted(doms - {'DM'})}")
    dup = s.duplicated(["USUBJID", "QNAM"])
    if dup.any():
        r = s[dup].iloc[0]
        raise BlockError(f"more than one {r['QNAM']} for {r['USUBJID']}")
    wide = s.pivot(index="USUBJID", columns="QNAM", values="QVAL").reset_index()
    for q in qnams:
        if q not in wide.columns:
            wide[q] = None
            warn(f"no {q} records in the SUPP-- dataset")
    for q in qnams:
        wide[q] = _blank_to_none(wide[q])
        if q in numeric:
            num = pd.to_numeric(wide[q], errors="coerce")
            bad = wide[q].notna() & num.isna()
            if bad.any():
                raise BlockError(f"{q} is not a number for {int(bad.sum())} subjects, e.g. {wide.loc[bad, q].iloc[0]!r}")
            wide[q] = num.astype("float64")
    return _merge(data, wide, qnams)


@block(
    "adam.derive_trt_vars", "Treatment variables", "adam",
    "The planned and actual treatment of the (single) period: TRT01P from the planned arm, TRT01A from the actual arm "
    "(missing for subjects not treated).",
    summary="TRT01P from ARM, TRT01A from ACTARM",
    requires=["ARM", "ACTARM", "ACTARMCD"], derives=["TRT01P", "TRT01A"], stage="merge", icon="treatment"
)
def derive_trt_vars(data):
    out = data.copy()
    out["TRT01P"] = out["ARM"].astype(object)
    untreated = out["ACTARMCD"].isin(["NOTTRT", "SCRNFAIL", "NOTASSGN"]) | out["ACTARMCD"].isna()
    out["TRT01A"] = out["ACTARM"].astype(object).where(~untreated, None)
    return out


EX_VARS = ["USUBJID", "EXTRT", "EXDOSE", "EXSTDTC", "EXENDTC"]


@block(
    "adam.derive_trt_dates", "Treatment dates", "adam",
    "First and last dose of each subject from the exposure records (EX) with a valid dose (a dose above 0, or placebo), "
    "with the duration of treatment. A date without a time starts at 00:00:00 and ends at 23:59:59 (flag H).",
    summary="First and last dose from {ex}",
    args=[arg("ex", "Exposure (EX)", "data", main=True)],
    insert=insert(ex=REF),
    reads=[reads("ex", "EX", EX_VARS)],
    requires=["USUBJID"],
    derives=["TRTSDTM", "TRTSTMF", "TRTSDT", "TRTEDTM", "TRTETMF", "TRTEDT", "TRTDURD"], stage="timing", icon="dates"
)
def derive_trt_dates(data, ex):
    _need(ex, EX_VARS, "EX")
    ex = tidy_sdtm(ex, "EX")
    dose = pd.to_numeric(ex["EXDOSE"], errors="coerce")
    valid = (dose > 0) | ((dose == 0) & ex["EXTRT"].astype(str).str.upper().str.contains("PLACEBO"))
    e = ex[valid]
    rows = []
    for usubjid, g in e.groupby("USUBJID", sort=False):
        starts = [parse_dtc(x, time="first") for x in g["EXSTDTC"]]
        ends = [parse_dtc(en if str(en).strip() else st, time="last") for st, en in zip(g["EXSTDTC"], g["EXENDTC"])]
        starts = [s for s in starts if s[0] is not None]
        ends = [x for x in ends if x[0] is not None]
        first = min(starts, key=lambda s: (s[0], s[2] is not None)) if starts else (None, None, None)
        last = max(ends, key=lambda s: (s[0], s[2] is None)) if ends else (None, None, None)
        rows.append({"USUBJID": usubjid, "TRTSDTM": first[0], "TRTSTMF": first[2], "TRTEDTM": last[0], "TRTETMF": last[2]})
    t = pd.DataFrame(rows, columns=["USUBJID", "TRTSDTM", "TRTSTMF", "TRTEDTM", "TRTETMF"])
    t["TRTSDTM"] = pd.to_datetime(t["TRTSDTM"])
    t["TRTEDTM"] = pd.to_datetime(t["TRTEDTM"])
    t["TRTSDT"] = t["TRTSDTM"].dt.normalize()
    t["TRTEDT"] = t["TRTEDTM"].dt.normalize()
    t["TRTDURD"] = ((t["TRTEDT"] - t["TRTSDT"]).dt.days + 1).astype("Int64")
    cols = ["TRTSDTM", "TRTSTMF", "TRTSDT", "TRTEDTM", "TRTETMF", "TRTEDT", "TRTDURD"]
    out = _merge(data, t, cols)
    for c in ("TRTSTMF", "TRTETMF"):
        out[c] = out[c].astype(object).where(out[c].notna(), None)
    for c in ("TRTSDTM", "TRTSDT", "TRTEDTM", "TRTEDT"):
        out[c] = pd.to_datetime(out[c])
    out["TRTDURD"] = out["TRTDURD"].astype("Int64")
    return out


DS_VARS = ["USUBJID", "DSSEQ", "DSDECOD", "DSTERM", "DSCAT", "DSSCAT", "DSSTDTC"]


def _ds_last(ds: pd.DataFrame, mask: pd.Series, what: str) -> pd.DataFrame:
    """The last record per subject (by DSSEQ) among `mask`; warns on several."""
    d = ds[mask].copy()
    d["_seq"] = pd.to_numeric(d["DSSEQ"], errors="coerce")
    n = d.groupby("USUBJID")["_seq"].transform("size")
    if (n > 1).any():
        warn(f"{int((n > 1).sum())} {what} records for subjects with several: the last (by DSSEQ) is used")
    return d.sort_values(["USUBJID", "_seq"]).groupby("USUBJID", as_index=False).tail(1)


def _date_first(x):
    v, _, _ = parse_dtc(x, date_imputation="first")
    return v


@block(
    "adam.derive_pop_flags", "Population flags", "adam",
    "The analysis populations: intent-to-treat (ITTFL, randomised: a RANDOMIZED record in DS) and safety "
    "(SAFFL, at least one valid dose: TRTSDT), with the date of randomisation.",
    summary="ITTFL and SAFFL, randomisation from {ds}",
    args=[arg("ds", "Disposition (DS)", "data", main=True)],
    insert=insert(ds=REF),
    reads=[reads("ds", "DS", ["USUBJID", "DSDECOD", "DSCAT", "DSSTDTC"])],
    requires=["USUBJID", "TRTSDT"], derives=["RANDDT", "ITTFL", "SAFFL"], stage="flags", icon="population"
)
def derive_pop_flags(data, ds):
    _need(ds, ["USUBJID", "DSDECOD", "DSCAT", "DSSTDTC", "DSSEQ"], "DS")
    ds = tidy_sdtm(ds, "DS")
    r = _ds_last(ds, (ds["DSDECOD"] == "RANDOMIZED") & (ds["DSCAT"] == "PROTOCOL MILESTONE"), "RANDOMIZED")
    r = r.assign(RANDDT=pd.to_datetime([_date_first(x) for x in r["DSSTDTC"]]))
    out = _merge(data, r, ["RANDDT"])
    out["RANDDT"] = pd.to_datetime(out["RANDDT"])
    out["ITTFL"] = np.where(out["RANDDT"].notna(), "Y", "N").astype(object)
    out["SAFFL"] = np.where(out["TRTSDT"].notna(), "Y", "N").astype(object)
    return out


@block(
    "adam.derive_disposition", "Disposition", "adam",
    "End of treatment and end of study from the disposition events (DS): completed, discontinued (with the reason) "
    "or ongoing, with the date and study day of the end of study.",
    summary="End of treatment and of study from {ds}",
    args=[arg("ds", "Disposition (DS)", "data", main=True)],
    insert=insert(ds=REF),
    reads=[reads("ds", "DS", DS_VARS)],
    requires=["USUBJID", "TRTSDT"],
    derives=["EOTSTT", "DCTREAS", "EOSSTT", "EOSDT", "EOSDY", "DCSREAS"], stage="events", icon="disposition"
)
def derive_disposition(data, ds):
    _need(ds, DS_VARS, "DS")
    ds = tidy_sdtm(ds, "DS")
    ev = ds["DSCAT"] == "DISPOSITION EVENT"
    eot = _ds_last(ds, ev & (ds["DSSCAT"] == "STUDY TREATMENT"), "end-of-treatment")
    eos = _ds_last(ds, ev & (ds["DSSCAT"] == "STUDY PARTICIPATION"), "end-of-study")
    status = lambda dec: np.where(dec == "COMPLETED", "COMPLETED", "DISCONTINUED")
    eot = eot.assign(EOTSTT=status(eot["DSDECOD"]),
                     DCTREAS=eot["DSDECOD"].where(eot["DSDECOD"] != "COMPLETED", None))
    eos = eos.assign(EOSSTT=status(eos["DSDECOD"]),
                     DCSREAS=eos["DSDECOD"].where(eos["DSDECOD"] != "COMPLETED", None),
                     EOSDT=pd.to_datetime([_date_first(x) for x in eos["DSSTDTC"]]))
    out = _merge(data, eot, ["EOTSTT", "DCTREAS"])
    out = _merge(out, eos, ["EOSSTT", "DCSREAS", "EOSDT"])
    treated = out["TRTSDT"].notna()
    out["EOTSTT"] = out["EOTSTT"].where(out["EOTSTT"].notna(), np.where(treated, "ONGOING", None)).astype(object)
    out["EOSSTT"] = out["EOSSTT"].where(out["EOSSTT"].notna(), "ONGOING").astype(object)
    for c in ("DCTREAS", "DCSREAS"):
        out[c] = out[c].astype(object).where(out[c].notna(), None)
    out["EOSDT"] = pd.to_datetime(out["EOSDT"])
    out["EOSDY"] = study_day(out["EOSDT"], out["TRTSDT"])
    return out[[c for c in out.columns if c not in ("EOTSTT", "DCTREAS", "EOSSTT", "EOSDT", "EOSDY", "DCSREAS")]
               + ["EOTSTT", "DCTREAS", "EOSSTT", "EOSDT", "EOSDY", "DCSREAS"]]


@block(
    "adam.derive_death", "Death", "adam",
    "For subjects who died (DTHFL): the date of death (a partial date imputed to the first day, flagged), its study day, "
    "the cause (a fatal adverse event, else the disposition term) and its category, and the days from the last dose.",
    summary="Death variables from {ae} and {ds}{days?, last dose groups at }{?days}",
    args=[arg("ae", "Adverse events (AE)", "data", main=True), arg("ds", "Disposition (DS)", "data", main=True),
          arg("days", "Days from last dose: cut-off", "number", advanced=True)],
    insert=insert(ae=REF, ds=REF),
    reads=[reads("ae", "AE", ["USUBJID", "AEDECOD", "AESDTH", "AESTDTC"]),
           reads("ds", "DS", ["USUBJID", "DSDECOD", "DSTERM", "DSSCAT"])],
    requires=["USUBJID", "DTHFL", "DTHDTC", "TRTSDT", "TRTEDT"],
    derives=["DTHDT", "DTHDTF", "DTHADY", "DTHCAUS", "DTHCAT", "LDDTHELD", "LDDTHGR1"], stage="events", icon="death"
)
def derive_death(data, ae, ds, days=30):
    _need(ae, ["USUBJID", "AEDECOD", "AESDTH", "AESTDTC"], "AE")
    _need(ds, ["USUBJID", "DSDECOD", "DSTERM", "DSSCAT", "DSSEQ"], "DS")
    ae, ds = tidy_sdtm(ae, "AE"), tidy_sdtm(ds, "DS")
    days = int(days)
    out = data.copy()
    parsed = [parse_dtc(x, date_imputation="first") for x in out["DTHDTC"]]
    out["DTHDT"] = pd.to_datetime([p[0] for p in parsed])
    out["DTHDTF"] = pd.Series([p[1] for p in parsed], index=out.index, dtype=object)
    dead = out["DTHFL"] == "Y"
    if (out["DTHDT"].notna() & ~dead).any():
        warn(f"{int((out['DTHDT'].notna() & ~dead).sum())} subjects have a date of death but DTHFL is not Y")
    out["DTHADY"] = study_day(out["DTHDT"], out["TRTSDT"])
    fatal = ae[ae["AESDTH"] == "Y"].sort_values(["USUBJID", "AESTDTC"]).groupby("USUBJID").tail(1)
    fatal_cause = dict(zip(fatal["USUBJID"], fatal["AEDECOD"]))
    dsd = _ds_last(ds, (ds["DSDECOD"] == "DEATH") & (ds["DSSCAT"] == "STUDY PARTICIPATION"), "death")
    ds_cause = {u: re.sub(r"^DEATH DUE TO ", "", t) for u, t in zip(dsd["USUBJID"], dsd["DSTERM"])}
    caus, cat = [], []
    for u, d in zip(out["USUBJID"], dead):
        if not d:
            caus.append(None)
            cat.append(None)
        elif u in fatal_cause:
            caus.append(fatal_cause[u])
            cat.append("ADVERSE EVENT")
        else:
            c = ds_cause.get(u)
            caus.append(c)
            cat.append("PROGRESSIVE DISEASE" if c and "PROGRESSIVE DISEASE" in c else "OTHER")
    out["DTHCAUS"] = pd.Series(caus, index=out.index, dtype=object)
    out["DTHCAT"] = pd.Series(cat, index=out.index, dtype=object)
    eld = (out["DTHDT"] - out["TRTEDT"]).dt.days
    out["LDDTHELD"] = eld.astype("Int64")
    out["LDDTHGR1"] = pd.Series(np.where(eld.isna(), None, np.where(eld <= days, f"<={days}", f">{days}")),
                                index=out.index, dtype=object)
    return out


@block(
    "adam.derive_baseline_vitals", "Baseline height and weight", "adam",
    "Baseline height and weight from the vital signs (VS records flagged VSBLFL = Y), and the body mass index.",
    summary="Height, weight and BMI at baseline from {vs}",
    args=[arg("vs", "Vital signs (VS)", "data", main=True)],
    insert=insert(vs=REF),
    reads=[reads("vs", "VS", ["USUBJID", "VSTESTCD", "VSSTRESN", "VSBLFL"])],
    requires=["USUBJID"], derives=["HEIGHTBL", "WEIGHTBL", "BMIBL"], stage="groups", icon="vitals"
)
def derive_baseline_vitals(data, vs):
    _need(vs, ["USUBJID", "VSTESTCD", "VSSTRESN", "VSBLFL"], "VS")
    vs = tidy_sdtm(vs, "VS")
    b = vs[(vs["VSBLFL"] == "Y") & vs["VSTESTCD"].isin(["HEIGHT", "WEIGHT"])]
    dup = b.duplicated(["USUBJID", "VSTESTCD"])
    if dup.any():
        r = b[dup].iloc[0]
        raise BlockError(f"more than one baseline {r['VSTESTCD']} for {r['USUBJID']}")
    w = b.pivot(index="USUBJID", columns="VSTESTCD", values="VSSTRESN").reset_index()
    for t in ("HEIGHT", "WEIGHT"):
        if t not in w.columns:
            w[t] = np.nan
    w = w.rename(columns={"HEIGHT": "HEIGHTBL", "WEIGHT": "WEIGHTBL"})
    w["HEIGHTBL"] = pd.to_numeric(w["HEIGHTBL"]).astype("float64")
    w["WEIGHTBL"] = pd.to_numeric(w["WEIGHTBL"]).astype("float64")
    w["BMIBL"] = [round_half_away(wt / (ht / 100) ** 2, 1) if ht == ht and wt == wt and ht > 0 else math.nan
                  for ht, wt in zip(w["HEIGHTBL"], w["WEIGHTBL"])]
    return _merge(data, w, ["HEIGHTBL", "WEIGHTBL", "BMIBL"])


def age_group_labels(cutoffs) -> list[str]:
    c = sorted(float(x) for x in cutoffs)
    fmt = lambda x: str(int(x)) if float(x).is_integer() else str(x)
    labels = [f"<{fmt(c[0])}"]
    for lo, hi in zip(c, c[1:]):
        labels.append(f"{fmt(lo)}-<{fmt(hi)}")
    labels.append(f">={fmt(c[-1])}")
    return labels


@block(
    "adam.derive_age_group", "Age group", "adam",
    "Groups the age (AGE) at the cut-offs: below the first, between two, at or above the last "
    "(Gen 4's default: <45 and >=45; many studies use 65).",
    summary="AGEGR1 at {cutoffs}",
    args=[arg("cutoffs", "Cut-offs (years)", "code", main=True, placeholder="45 or c(45, 65)")],
    insert=insert(cutoffs=45),
    requires=["AGE"], derives=["AGEGR1"], stage="groups", icon="age"
)
def derive_age_group(data, cutoffs=45):
    cuts = [cutoffs] if isinstance(cutoffs, (int, float)) else list(cutoffs)
    if not cuts or any(not isinstance(x, (int, float)) for x in cuts):
        raise BlockError("cut-offs must be numbers, e.g. 45 or c(45, 65)")
    cuts = sorted(cuts)
    labels = age_group_labels(cuts)
    out = data.copy()
    age = pd.to_numeric(out["AGE"]).astype("float64")
    idx = np.searchsorted(np.array(cuts, dtype=float), age.to_numpy(dtype=float, na_value=np.nan), side="right")
    out["AGEGR1"] = pd.Series([None if a != a else labels[i] for a, i in zip(age, idx)], index=out.index, dtype=object)
    return out


REGIONS = {"USA": "North America", "CAN": "North America", "BRA": "South America", "GBR": "Europe", "CHE": "Europe",
           "CHN": "Asia", "JPN": "Asia", "PAK": "Asia", "NGA": "Africa", "RUS": "Eurasia"}


@block(
    "adam.derive_region", "Geographic region", "adam",
    "The region of each subject's country (COUNTRY, ISO 3166 alpha-3), from a table you can edit: country = region.",
    summary="REGION1 from COUNTRY",
    args=[arg("mapping", "Country = region", "named", main=True)],
    insert=insert(mapping=REGIONS),
    requires=["COUNTRY"], derives=["REGION1"], stage="groups", icon="globe"
)
def derive_region(data, mapping=None):
    mapping = dict(REGIONS if mapping is None else mapping)
    out = data.copy()
    out["REGION1"] = out["COUNTRY"].map(mapping).astype(object)
    out["REGION1"] = out["REGION1"].where(out["REGION1"].notna(), None)
    miss = sorted(set(out.loc[out["REGION1"].isna() & out["COUNTRY"].notna(), "COUNTRY"]))
    if miss:
        warn(f"countries without a region: {', '.join(miss)}")
    return out


_PD_TYPES = {"text": object, "integer": "Int64", "float": "float64", "date": "datetime64[ns]", "datetime": "datetime64[ns]"}


@block(
    "adam.finalize", "Finish the dataset", "adam",
    "Checks the dataset against its specification and finishes it: every variable of the spec present, with its type "
    "and label, in the spec's order; one record per key; values within their codelists; required values present. "
    "Other columns (helpers) are dropped.",
    summary="{dataset} as specified",
    args=[arg("dataset", "Dataset", "choice", choices=['"ADSL"', '"ADAE"', '"ADLB"'], main=True)],
    insert=insert(dataset="ADSL"),
    requires=["STUDYID", "USUBJID"], derives=[], hint="adsl", dataset=("ADSL", "ADAE", "ADLB"), stage="finish", icon="finish",
)
def finalize(data, dataset="ADSL"):
    path = SPECS / f"{str(dataset).lower()}.json"
    if not re.fullmatch(r"AD[A-Z0-9]{1,6}", str(dataset)) or not path.exists():
        raise BlockError(f"no specification for {dataset} (zeal/specs/)")
    spec = json.loads(path.read_text())
    names = [v["name"] for v in spec["variables"]]
    miss = [n for n in names if n not in data.columns]
    if miss:
        raise BlockError(f"variables of the spec not derived yet: {', '.join(miss)} (add their blocks above)")
    out = data[names].copy()
    if out.duplicated(spec["keys"]).any():
        raise BlockError(f"more than one record per {' + '.join(spec['keys'])}")
    problems = []
    for v in spec["variables"]:
        n, t = v["name"], v["type"]
        if t in ("date", "datetime"):
            out[n] = pd.to_datetime(out[n])
            if t == "date" and (out[n].dropna() != out[n].dropna().dt.normalize()).any():
                problems.append(f"{n} has times but is a date")
        elif t == "integer":
            num = pd.to_numeric(out[n])
            if (num.dropna() % 1 != 0).any():
                problems.append(f"{n} is not whole numbers")
            out[n] = num.astype("Int64")
        elif t == "float":
            out[n] = pd.to_numeric(out[n]).astype("float64")
        else:
            out[n] = out[n].astype(object).where(out[n].notna(), None)
        if v.get("codelist"):
            bad = sorted(set(out[n].dropna()) - set(v["codelist"]))
            if bad:
                problems.append(f"{n} has values outside its codelist: {', '.join(map(str, bad[:5]))}")
        if v["core"] == "Req" and out[n].isna().any():
            problems.append(f"{n} is required but missing for {int(out[n].isna().sum())} records")
    if problems:
        raise BlockError("; ".join(problems))
    out.attrs["labels"] = {v["name"]: v["label"] for v in spec["variables"]}
    out.attrs["dataset"] = dataset
    return out.reset_index(drop=True)


def spec_of(dataset: str) -> dict:
    return json.loads((SPECS / f"{dataset.lower()}.json").read_text())



# Every ADaM block is reachable as adam.<name>, as the canvas names it
# (fn "adam.merge_adsl"): the generated code only imports this module.
# The ADAE blocks live in zeal/adae.py (which imports this module): looked up lazily.
_ADAE_BLOCKS = {"adae_from_ae", "merge_adsl", "derive_trt_period", "derive_ae_dates", "derive_trtemfl",
                "derive_anl01fl", "derive_occurrence", "derive_smq", "derive_cq"}


_ADLB_BLOCKS = {"adlb_from_lb", "derive_param", "derive_lb_dates", "derive_avisit", "derive_ablfl", "derive_ontrtfl",
                "derive_anrind", "derive_atoxgr", "derive_bds_anl01fl", "derive_base"}


def __getattr__(name):
    if name in _ADAE_BLOCKS:
        from . import adae
        return getattr(adae, name)
    if name in _ADLB_BLOCKS:
        from . import adlb
        return getattr(adlb, name)
    raise AttributeError(f"module 'zeal.adam' has no attribute {name!r}")
