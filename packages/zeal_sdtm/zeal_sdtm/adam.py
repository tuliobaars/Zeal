# SPDX-License-Identifier: MIT
"""Pure-Python ADaM derivation blocks (ADSL and ADAE) on ``Table``.

Every decorated function is a Zeal pipeline block: its first parameter ``data``
is the piped table from the upstream block, and dataset-typed arguments
(``supp``, ``ex``, ``ds``, ``ae``, ``vs``, ``adsl``) are wired inputs.
"""
from __future__ import annotations

import contextvars
import datetime as dt
import json
import math
import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from . import iso8601
from .blocks import REF, SPECS_DIR, arg, block, insert, reads
from .table import Table, blank_to_none, is_missing, to_float, to_int

# ---- per-block warning sink (read by zeal_sdtm.runner) ---------------------------------------

_warnings: contextvars.ContextVar[list[str] | None] = contextvars.ContextVar("zeal_sdtm_warnings", default=None)


def warn(msg: str) -> None:
    sink = _warnings.get()
    if sink is not None:
        sink.append(msg)


def collecting() -> tuple[contextvars.Token[list[str] | None], list[str]]:
    sink: list[str] = []
    return _warnings.set(sink), sink


def stop_collecting(token: contextvars.Token[list[str] | None]) -> None:
    _warnings.reset(token)


class BlockError(ValueError):
    """A block cannot derive its variables from the provided clinical data."""


# ---- date, rounding, and SDTM tidying helpers ------------------------------------------------

_ISO = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2})(?:T(\d{2}):(\d{2})(?::(\d{2}))?)?)?)?$")
_EDGES = re.compile(r"^\s+|\s+$")
_SDTM_CODED: dict[str, list[str]] = {}


def parse_dtc(
    s: Any,
    *,
    time: str = "first",
    date_imputation: str | None = None,
) -> tuple[dt.datetime | None, str | None, str | None]:
    """Parse an SDTM ``--DTC`` string into ``(datetime | None, date_flag, time_flag)``.

    Partial dates are imputed only with ``date_imputation`` (``first``, ``mid`` or ``last``);
    the flags follow ``zeal_sdtm.iso8601.impute`` (imputed seconds are not flagged here).
    """
    try:
        r = iso8601.impute(s, date=date_imputation, time=time, flag_seconds=False)
    except iso8601.Iso8601Error as exc:
        raise BlockError(f"not an ISO 8601 date: {exc}") from None
    return r.value, r.dtf, r.tmf


def _as_date(v: Any) -> dt.date | None:
    if v is None:
        return None
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    if isinstance(v, str) and v.strip():
        d, _, _ = parse_dtc(v)
        return d.date() if d else None
    return None


def study_day_scalar(value: Any, ref: Any) -> int | None:
    """ADaM relative study day (no day 0)."""
    d = _as_date(value)
    r = _as_date(ref)
    if d is None or r is None:
        return None
    delta = (d - r).days
    return delta + 1 if delta >= 0 else delta


def study_day(dates: list[Any], refs: list[Any]) -> list[int | None]:
    """Vectorized study day computation over two equal-length sequences."""
    return [study_day_scalar(d, r) for d, r in zip(dates, refs)]


def round_half_away(x: float | None, digits: int = 0) -> float | None:
    """Round half away from zero (SAS / CDISC convention)."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    q = Decimal(1).scaleb(-digits)
    return float(Decimal(repr(float(x))).quantize(q, rounding=ROUND_HALF_UP))


def _need(table: Table, cols: list[str], what: str) -> None:
    miss = [c for c in cols if c not in table]
    if miss:
        raise BlockError(f"{what} is missing columns: {', '.join(miss)}")


def _one_per_subject(table: Table, what: str) -> None:
    dups = table.duplicated("USUBJID")
    dup_ids = [u for u, is_d in zip(table["USUBJID"], dups) if is_d]
    if dup_ids:
        uniq = list(dict.fromkeys(dup_ids))
        raise BlockError(f"{what}: {len(uniq)} subjects have more than one record, e.g. {uniq[0]}")


def sdtm_coded(domain: str) -> list[str]:
    """Return the controlled-term variable names for an SDTM domain."""
    if not _SDTM_CODED:
        spec = json.loads((SPECS_DIR / "sdtm.json").read_text(encoding="utf-8"))["domains"]
        _SDTM_CODED.update({k: list(v.get("coded", [])) for k, v in spec.items()})
    return _SDTM_CODED.get(str(domain).upper(), [])


def tidy_sdtm(table: Table, domain: str) -> Table:
    """Trim leading/trailing whitespace and uppercase controlled terms, warning on changes."""
    if not isinstance(table, Table):
        return table
    coded = set(sdtm_coded(domain))
    out: Table | None = None
    changed: dict[str, int] = {}
    for col in table.columns:
        vals = table[col]
        new_vals: list[Any] | None = None
        diff_count = 0
        for idx, v in enumerate(vals):
            if not isinstance(v, str):
                continue
            cleaned = _EDGES.sub("", v)
            if col in coded:
                cleaned = cleaned.upper()
            if cleaned != v:
                if new_vals is None:
                    new_vals = list(vals)
                new_vals[idx] = cleaned
                diff_count += 1
        if new_vals is not None:
            if out is None:
                out = table.copy()
            out[col] = new_vals
            changed[col] = diff_count
    if changed:
        warn(f"{domain}: {sum(changed.values())} values trimmed or put in upper case ({', '.join(sorted(changed))})")
    return table if out is None else out


def spec_of(dataset: str) -> dict[str, Any]:
    """Load the JSON variable specification for an ADaM dataset (ADSL, ADAE)."""
    path = SPECS_DIR / f"{dataset.lower()}.json"
    if not path.exists():
        raise BlockError(f"no specification for {dataset}")
    return json.loads(path.read_text(encoding="utf-8"))


def adsl_spec() -> dict[str, Any]:
    return spec_of("ADSL")


# ---- ADSL blocks -----------------------------------------------------------------------------

DM_KEEP = [
    "STUDYID", "USUBJID", "SUBJID", "SITEID", "INVID", "AGE", "AGEU", "SEX", "RACE", "ETHNIC",
    "COUNTRY", "ARM", "ARMCD", "ACTARM", "ACTARMCD", "RFSTDTC", "RFENDTC", "RFICDTC", "DTHDTC", "DTHFL",
]


@block(
    "adam.adsl_from_dm", "ADSL from DM", "adam",
    "Starts ADSL from demographics (DM): one row per subject with identifiers, age, sex, race, country, and arms. "
    "Screen failures are excluded unless kept.",
    summary="Subjects of DM{screen_failures?, with screen failures}",
    args=[arg("screen_failures", "Keep screen failures", "bool", main=True)],
    insert=insert(screen_failures=False),
    reads=[reads("data", "DM", DM_KEEP)],
    derives=DM_KEEP, rows="subject", hint="adsl", stage="start", icon="subjects",
)
def adsl_from_dm(data: Table, screen_failures: bool = False) -> Table:
    _need(data, DM_KEEP, "DM")
    clean = tidy_sdtm(data, "DM")
    _one_per_subject(clean, "DM")
    if not screen_failures:
        clean = clean.filter(lambda r: r["ARMCD"] != "SCRNFAIL")
    out = clean.select(DM_KEEP)
    for c in DM_KEEP:
        if c == "AGE":
            out[c] = [to_int(v) for v in out[c]]
        else:
            out[c] = [blank_to_none(v) for v in out[c]]
    return out


@block(
    "adam.merge_supp", "Supplemental qualifiers", "adam",
    "Adds variables stored in SUPP-- (e.g. stratification factors in SUPPDM): one column per QNAM from QVAL.",
    summary="Add {qnams} from {supp}",
    args=[
        arg("supp", "From (SUPP--)", "data", main=True),
        arg("qnams", "Variables (QNAM)", "strings", main=True),
        arg("numeric", "As numbers", "strings", advanced=True),
    ],
    insert=insert(supp=REF, qnams=["STRATA1", "STRATA2", "BMRKR1", "BMRKR2"], numeric=["BMRKR1"]),
    reads=[reads("supp", "SUPPDM", ["USUBJID", "RDOMAIN", "QNAM", "QVAL"])],
    requires=["USUBJID"], derives={"arg": "qnams"}, stage="merge", icon="supp",
)
def merge_supp(
    data: Table,
    supp: Table,
    qnams: Any = ("STRATA1", "STRATA2", "BMRKR1", "BMRKR2"),
    numeric: Any = ("BMRKR1",),
) -> Table:
    q_list = [qnams] if isinstance(qnams, str) else list(qnams)
    num_set = {numeric} if isinstance(numeric, str) else set(numeric or [])
    _need(supp, ["USUBJID", "QNAM", "QVAL"], "The SUPP-- dataset")
    clean = tidy_sdtm(supp, "SUPPDM")
    q_set = set(q_list)
    filtered = clean.filter(lambda r: r["QNAM"] in q_set)
    if "RDOMAIN" in filtered and filtered.nrows:
        doms = {v for v in filtered["RDOMAIN"] if not is_missing(v)}
        extra = sorted(doms - {"DM"})
        if extra:
            raise BlockError(f"SUPP-- records are not for DM: RDOMAIN {extra}")

    by_subj: dict[Any, dict[str, Any]] = {}
    seen_q: set[str] = set()
    for r in filtered.rows():
        u, q, val = r["USUBJID"], r["QNAM"], blank_to_none(r["QVAL"])
        seen_q.add(q)
        rec = by_subj.setdefault(u, {"USUBJID": u})
        if q in rec:
            raise BlockError(f"more than one {q} for {u}")
        rec[q] = val

    for q in q_list:
        if q not in seen_q:
            warn(f"no {q} records in the SUPP-- dataset")

    wide_rows: list[dict[str, Any]] = []
    for u, rec in by_subj.items():
        row = {"USUBJID": u}
        for q in q_list:
            v = rec.get(q)
            if q in num_set and v is not None:
                try:
                    v = to_float(v)
                except ValueError:
                    raise BlockError(f"{q} is not a number for {u}: {v!r}") from None
            row[q] = v
        wide_rows.append(row)

    wide = Table.from_records(wide_rows, columns=["USUBJID"] + q_list)
    return data.left_join(wide, on="USUBJID", columns=q_list, validate="one_to_one")


@block(
    "adam.derive_trt_vars", "Treatment variables", "adam",
    "Planned and actual treatment for Period 01: TRT01P from ARM, TRT01A from ACTARM (missing if untreated).",
    summary="TRT01P from ARM, TRT01A from ACTARM",
    requires=["ARM", "ACTARM", "ACTARMCD"], derives=["TRT01P", "TRT01A"], stage="merge", icon="treatment",
)
def derive_trt_vars(data: Table) -> Table:
    out = data.copy()
    untreated_codes = {"NOTTRT", "SCRNFAIL", "NOTASSGN"}
    out["TRT01P"] = [blank_to_none(v) for v in out["ARM"]]
    out["TRT01A"] = [
        None if (is_missing(cd) or cd in untreated_codes) else blank_to_none(arm)
        for arm, cd in zip(out["ACTARM"], out["ACTARMCD"])
    ]
    return out


EX_VARS = ["USUBJID", "EXTRT", "EXDOSE", "EXSTDTC", "EXENDTC"]


@block(
    "adam.derive_trt_dates", "Treatment dates", "adam",
    "First and last exposure datetimes/dates and duration from EX records with valid dose (> 0 or placebo).",
    summary="First and last dose from {ex}",
    args=[arg("ex", "Exposure (EX)", "data", main=True)],
    insert=insert(ex=REF),
    reads=[reads("ex", "EX", EX_VARS)],
    requires=["USUBJID"],
    derives=["TRTSDTM", "TRTSTMF", "TRTSDT", "TRTEDTM", "TRTETMF", "TRTEDT", "TRTDURD"],
    stage="timing", icon="dates",
)
def derive_trt_dates(data: Table, ex: Table) -> Table:
    _need(ex, EX_VARS, "EX")
    clean = tidy_sdtm(ex, "EX")
    grouped: dict[Any, list[dict[str, Any]]] = {}
    for r in clean.rows():
        try:
            dose = to_float(r["EXDOSE"])
        except ValueError:
            dose = None
        trt = str(r["EXTRT"] or "").upper()
        if dose is not None and (dose > 0 or (dose == 0 and "PLACEBO" in trt)):
            grouped.setdefault(r["USUBJID"], []).append(r)

    rows: list[dict[str, Any]] = []
    for u, recs in grouped.items():
        starts = [parse_dtc(r["EXSTDTC"], time="first") for r in recs]
        ends = [
            parse_dtc(r["EXENDTC"] if not is_missing(r["EXENDTC"]) else r["EXSTDTC"], time="last")
            for r in recs
        ]
        starts = [s for s in starts if s[0] is not None]
        ends = [e for e in ends if e[0] is not None]
        first = min(starts, key=lambda s: (s[0], s[2] is not None)) if starts else (None, None, None)
        last = max(ends, key=lambda e: (e[0], e[2] is None)) if ends else (None, None, None)
        s_dt = first[0].date() if first[0] else None
        e_dt = last[0].date() if last[0] else None
        dur = (e_dt - s_dt).days + 1 if (s_dt is not None and e_dt is not None) else None
        rows.append({
            "USUBJID": u,
            "TRTSDTM": first[0],
            "TRTSTMF": first[2],
            "TRTSDT": s_dt,
            "TRTEDTM": last[0],
            "TRTETMF": last[2],
            "TRTEDT": e_dt,
            "TRTDURD": dur,
        })
    cols = ["TRTSDTM", "TRTSTMF", "TRTSDT", "TRTEDTM", "TRTETMF", "TRTEDT", "TRTDURD"]
    right = Table.from_records(rows, columns=["USUBJID"] + cols)
    return data.left_join(right, on="USUBJID", columns=cols, validate="one_to_one")


DS_VARS = ["USUBJID", "DSSEQ", "DSDECOD", "DSTERM", "DSCAT", "DSSCAT", "DSSTDTC"]


def _ds_last(ds: Table, predicate, what: str) -> dict[Any, dict[str, Any]]:
    grouped: dict[Any, list[tuple[float, dict[str, Any]]]] = {}
    for r in ds.rows():
        if not predicate(r):
            continue
        try:
            seq = to_float(r.get("DSSEQ"))
        except ValueError:
            seq = None
        grouped.setdefault(r["USUBJID"], []).append((float("inf") if seq is None else seq, r))
    multi = sum(len(v) for v in grouped.values() if len(v) > 1)
    if multi:
        warn(f"{multi} {what} records for subjects with several: the last (by DSSEQ) is used")
    return {u: max(items, key=lambda p: p[0])[1] for u, items in grouped.items()}


def _date_first(val: Any) -> dt.date | None:
    d, _, _ = parse_dtc(val, date_imputation="first")
    return d.date() if d else None


@block(
    "adam.derive_pop_flags", "Population flags", "adam",
    "Derives ITTFL (randomised in DS), SAFFL (treated: non-missing TRTSDT), and RANDDT.",
    summary="ITTFL and SAFFL, randomisation from {ds}",
    args=[arg("ds", "Disposition (DS)", "data", main=True)],
    insert=insert(ds=REF),
    reads=[reads("ds", "DS", ["USUBJID", "DSDECOD", "DSCAT", "DSSTDTC"])],
    requires=["USUBJID", "TRTSDT"], derives=["RANDDT", "ITTFL", "SAFFL"], stage="flags", icon="population",
)
def derive_pop_flags(data: Table, ds: Table) -> Table:
    _need(ds, ["USUBJID", "DSDECOD", "DSCAT", "DSSTDTC", "DSSEQ"], "DS")
    clean = tidy_sdtm(ds, "DS")
    rand = _ds_last(
        clean,
        lambda r: r["DSDECOD"] == "RANDOMIZED" and r["DSCAT"] == "PROTOCOL MILESTONE",
        "RANDOMIZED",
    )
    out = data.copy()
    randdt = [_date_first(rand[u]["DSSTDTC"]) if u in rand else None for u in out["USUBJID"]]
    out["RANDDT"] = randdt
    out["ITTFL"] = ["Y" if d is not None else "N" for d in randdt]
    out["SAFFL"] = ["Y" if t is not None else "N" for t in out["TRTSDT"]]
    return out


@block(
    "adam.derive_disposition", "Disposition", "adam",
    "End of treatment and end of study status, discontinuation reasons, EOSDT and EOSDY from DS.",
    summary="End of treatment and of study from {ds}",
    args=[arg("ds", "Disposition (DS)", "data", main=True)],
    insert=insert(ds=REF),
    reads=[reads("ds", "DS", DS_VARS)],
    requires=["USUBJID", "TRTSDT"],
    derives=["EOTSTT", "DCTREAS", "EOSSTT", "EOSDT", "EOSDY", "DCSREAS"],
    stage="events", icon="disposition",
)
def derive_disposition(data: Table, ds: Table) -> Table:
    _need(ds, DS_VARS, "DS")
    clean = tidy_sdtm(ds, "DS")
    eot = _ds_last(clean, lambda r: r["DSCAT"] == "DISPOSITION EVENT" and r["DSSCAT"] == "STUDY TREATMENT", "end-of-treatment")
    eos = _ds_last(clean, lambda r: r["DSCAT"] == "DISPOSITION EVENT" and r["DSSCAT"] == "STUDY PARTICIPATION", "end-of-study")

    out = data.copy()
    eotstt, dctreas, eosstt, eosdt, dcsreas = [], [], [], [], []
    for u, trtsdt in zip(out["USUBJID"], out["TRTSDT"]):
        if u in eot:
            dec = eot[u]["DSDECOD"]
            eotstt.append("COMPLETED" if dec == "COMPLETED" else "DISCONTINUED")
            dctreas.append(None if dec == "COMPLETED" else dec)
        else:
            eotstt.append("ONGOING" if trtsdt is not None else None)
            dctreas.append(None)
        if u in eos:
            dec = eos[u]["DSDECOD"]
            eosstt.append("COMPLETED" if dec == "COMPLETED" else "DISCONTINUED")
            dcsreas.append(None if dec == "COMPLETED" else dec)
            eosdt.append(_date_first(eos[u]["DSSTDTC"]))
        else:
            eosstt.append("ONGOING")
            dcsreas.append(None)
            eosdt.append(None)

    out["EOTSTT"] = eotstt
    out["DCTREAS"] = dctreas
    out["EOSSTT"] = eosstt
    out["EOSDT"] = eosdt
    out["EOSDY"] = study_day(eosdt, out["TRTSDT"])
    out["DCSREAS"] = dcsreas
    return out


@block(
    "adam.derive_death", "Death", "adam",
    "Derives date of death, imputation flag, study day, cause/category from AE & DS, and elapsed days from last dose.",
    summary="Death variables from {ae} and {ds}{days?, last dose groups at }{?days}",
    args=[
        arg("ae", "Adverse events (AE)", "data", main=True),
        arg("ds", "Disposition (DS)", "data", main=True),
        arg("days", "Days from last dose: cut-off", "number", advanced=True),
    ],
    insert=insert(ae=REF, ds=REF),
    reads=[
        reads("ae", "AE", ["USUBJID", "AEDECOD", "AESDTH", "AESTDTC"]),
        reads("ds", "DS", ["USUBJID", "DSDECOD", "DSTERM", "DSSCAT"]),
    ],
    requires=["USUBJID", "DTHFL", "DTHDTC", "TRTSDT", "TRTEDT"],
    derives=["DTHDT", "DTHDTF", "DTHADY", "DTHCAUS", "DTHCAT", "LDDTHELD", "LDDTHGR1"],
    stage="events", icon="death",
)
def derive_death(data: Table, ae: Table, ds: Table, days: int = 30) -> Table:
    _need(ae, ["USUBJID", "AEDECOD", "AESDTH", "AESTDTC"], "AE")
    _need(ds, ["USUBJID", "DSDECOD", "DSTERM", "DSSCAT", "DSSEQ"], "DS")
    ae_c = tidy_sdtm(ae, "AE")
    ds_c = tidy_sdtm(ds, "DS")
    cutoff = int(days)

    fatal_cause: dict[Any, str | None] = {}
    fatal_rows = ae_c.filter(lambda r: r["AESDTH"] == "Y").sort_values(["USUBJID", "AESTDTC"])
    for r in fatal_rows.rows():
        fatal_cause[r["USUBJID"]] = r["AEDECOD"]

    dsd = _ds_last(ds_c, lambda r: r["DSDECOD"] == "DEATH" and r["DSSCAT"] == "STUDY PARTICIPATION", "death")
    ds_cause = {u: re.sub(r"^DEATH DUE TO ", "", str(r["DSTERM"] or "")) for u, r in dsd.items()}

    out = data.copy()
    dthdt: list[dt.date | None] = []
    dthdtf: list[str | None] = []
    dthcaus: list[str | None] = []
    dthcat: list[str | None] = []
    lddtheld: list[int | None] = []
    lddthgr1: list[str | None] = []
    unflagged = 0

    for u, fl, dtc, trtedt in zip(out["USUBJID"], out["DTHFL"], out["DTHDTC"], out["TRTEDT"]):
        parsed, flag, _ = parse_dtc(dtc, date_imputation="first")
        d = parsed.date() if parsed else None
        dthdt.append(d)
        dthdtf.append(flag)
        dead = fl == "Y"
        if d is not None and not dead:
            unflagged += 1
        if not dead:
            dthcaus.append(None)
            dthcat.append(None)
        elif u in fatal_cause:
            dthcaus.append(fatal_cause[u])
            dthcat.append("ADVERSE EVENT")
        else:
            cause = ds_cause.get(u)
            dthcaus.append(cause)
            dthcat.append("PROGRESSIVE DISEASE" if cause and "PROGRESSIVE DISEASE" in cause else "OTHER")
        ed = _as_date(trtedt)
        if d is not None and ed is not None:
            eld = (d - ed).days
            lddtheld.append(eld)
            lddthgr1.append(f"<={cutoff}" if eld <= cutoff else f">{cutoff}")
        else:
            lddtheld.append(None)
            lddthgr1.append(None)

    if unflagged:
        warn(f"{unflagged} subjects have a date of death but DTHFL is not Y")
    out["DTHDT"] = dthdt
    out["DTHDTF"] = dthdtf
    out["DTHADY"] = study_day(dthdt, out["TRTSDT"])
    out["DTHCAUS"] = dthcaus
    out["DTHCAT"] = dthcat
    out["LDDTHELD"] = lddtheld
    out["LDDTHGR1"] = lddthgr1
    return out


@block(
    "adam.derive_baseline_vitals", "Baseline height and weight", "adam",
    "Derives baseline height (cm), weight (kg), and BMI from VS records with VSBLFL = Y.",
    summary="Height, weight and BMI at baseline from {vs}",
    args=[arg("vs", "Vital signs (VS)", "data", main=True)],
    insert=insert(vs=REF),
    reads=[reads("vs", "VS", ["USUBJID", "VSTESTCD", "VSSTRESN", "VSBLFL"])],
    requires=["USUBJID"], derives=["HEIGHTBL", "WEIGHTBL", "BMIBL"], stage="groups", icon="vitals",
)
def derive_baseline_vitals(data: Table, vs: Table) -> Table:
    _need(vs, ["USUBJID", "VSTESTCD", "VSSTRESN", "VSBLFL"], "VS")
    clean = tidy_sdtm(vs, "VS")
    by_subj: dict[Any, dict[str, float | None]] = {}
    for r in clean.rows():
        if r["VSBLFL"] != "Y" or r["VSTESTCD"] not in ("HEIGHT", "WEIGHT"):
            continue
        rec = by_subj.setdefault(r["USUBJID"], {})
        if r["VSTESTCD"] in rec:
            raise BlockError(f"more than one baseline {r['VSTESTCD']} for {r['USUBJID']}")
        rec[r["VSTESTCD"]] = to_float(r["VSSTRESN"])

    out = data.copy()
    hbl, wbl, bmi = [], [], []
    for u in out["USUBJID"]:
        rec = by_subj.get(u, {})
        ht = rec.get("HEIGHT")
        wt = rec.get("WEIGHT")
        hbl.append(ht)
        wbl.append(wt)
        if ht is not None and wt is not None and ht > 0:
            bmi.append(round_half_away(wt / ((ht / 100.0) ** 2), 1))
        else:
            bmi.append(None)
    out["HEIGHTBL"] = hbl
    out["WEIGHTBL"] = wbl
    out["BMIBL"] = bmi
    return out


def age_group_labels(cutoffs: list[float]) -> list[str]:
    c = sorted(float(x) for x in cutoffs)

    def fmt(x: float) -> str:
        return str(int(x)) if float(x).is_integer() else str(x)

    labels = [f"<{fmt(c[0])}"]
    for lo, hi in zip(c, c[1:]):
        labels.append(f"{fmt(lo)}-<{fmt(hi)}")
    labels.append(f">={fmt(c[-1])}")
    return labels


@block(
    "adam.derive_age_group", "Age group", "adam",
    "Groups AGE at cut-offs (default 45: '<45', '>=45'; multi-cut example: c(45, 65)).",
    summary="AGEGR1 at {cutoffs}",
    args=[arg("cutoffs", "Cut-offs (years)", "code", main=True, placeholder="45 or c(45, 65)")],
    insert=insert(cutoffs=45),
    requires=["AGE"], derives=["AGEGR1"], stage="groups", icon="age",
)
def derive_age_group(data: Table, cutoffs: Any = 45) -> Table:
    cuts = [cutoffs] if isinstance(cutoffs, (int, float)) and not isinstance(cutoffs, bool) else list(cutoffs)
    if not cuts or any(not isinstance(x, (int, float)) or isinstance(x, bool) for x in cuts):
        raise BlockError("cut-offs must be numbers, e.g. 45 or c(45, 65)")
    cuts = sorted(float(x) for x in cuts)
    labels = age_group_labels(cuts)
    out = data.copy()
    groups: list[str | None] = []
    for raw in out["AGE"]:
        age = to_float(raw)
        if age is None:
            groups.append(None)
            continue
        idx = 0
        while idx < len(cuts) and age >= cuts[idx]:
            idx += 1
        groups.append(labels[idx])
    out["AGEGR1"] = groups
    return out


REGIONS = {
    "USA": "North America", "CAN": "North America", "BRA": "South America",
    "GBR": "Europe", "CHE": "Europe", "DEU": "Europe",
    "CHN": "Asia", "JPN": "Asia", "PAK": "Asia",
    "NGA": "Africa", "RUS": "Eurasia",
}


@block(
    "adam.derive_region", "Geographic region", "adam",
    "Maps ISO 3166 alpha-3 COUNTRY to REGION1 using an editable mapping table.",
    summary="REGION1 from COUNTRY",
    args=[arg("mapping", "Country = region", "named", main=True)],
    insert=insert(mapping=REGIONS),
    requires=["COUNTRY"], derives=["REGION1"], stage="groups", icon="globe",
)
def derive_region(data: Table, mapping: dict[str, str] | None = None) -> Table:
    m = dict(REGIONS if mapping is None else mapping)
    out = data.copy()
    res: list[str | None] = []
    unmapped: set[str] = set()
    for c in out["COUNTRY"]:
        if is_missing(c):
            res.append(None)
        elif c in m:
            res.append(m[c])
        else:
            res.append(None)
            unmapped.add(str(c))
    if unmapped:
        warn(f"countries without a region: {', '.join(sorted(unmapped))}")
    out["REGION1"] = res
    return out


# ---- ADAE blocks -----------------------------------------------------------------------------

AE_KEEP = [
    "STUDYID", "USUBJID", "AESEQ", "AETERM", "AELLT", "AEDECOD", "AEHLT", "AEHLGT",
    "AEBODSYS", "AESOC", "AESEV", "AESER", "AEREL", "AEACN", "AEOUT",
    "AESCONG", "AESDISAB", "AESDTH", "AESHOSP", "AESLIFE", "AESMIE", "AETOXGR",
    "AESTDTC", "AEENDTC",
]

ADSL_CARRY = [
    "SUBJID", "SITEID", "AGE", "AGEGR1", "SEX", "RACE", "ETHNIC", "COUNTRY", "REGION1",
    "ARM", "ARMCD", "ACTARM", "ACTARMCD", "TRT01P", "TRT01A", "TRTSDTM", "TRTSDT",
    "TRTEDT", "SAFFL", "ITTFL", "STRATA1", "STRATA2", "BMRKR1", "BMRKR2",
]

SMQ01 = {"prefix": "SMQ01", "name": "Severe cutaneous adverse reactions (SMQ)", "scope": "BROAD", "terms": ["RASH", "PRURITUS"]}
SMQ02 = {"prefix": "SMQ02", "name": "Drug related hepatic disorders (SMQ)", "scope": "NARROW", "terms": ["ALANINE AMINOTRANSFERASE INCREASED"]}
CQ01 = {"prefix": "CQ01", "name": "Infections (CQ)", "terms": ["PNEUMONIA", "URINARY TRACT INFECTION", "SEPSIS"]}


@block(
    "adam.adae_from_ae", "ADAE from AE", "adam",
    "Starts ADAE from SDTM AE: one row per adverse event with terms, severity, seriousness, causality, and dates.",
    summary="Events of AE",
    reads=[reads("data", "AE", AE_KEEP)],
    derives=AE_KEEP, rows="any", hint="adae", dataset=("ADAE",), stage="start", icon="ae",
)
def adae_from_ae(data: Table) -> Table:
    _need(data, AE_KEEP, "AE")
    out = tidy_sdtm(data.select(AE_KEEP), "AE")
    if any(out.duplicated(["STUDYID", "USUBJID", "AESEQ"])):
        raise BlockError("AE has more than one record per STUDYID, USUBJID, AESEQ")
    for c in AE_KEEP:
        if c == "AESEQ":
            out[c] = [to_int(v) for v in out[c]]
        else:
            out[c] = [blank_to_none(v) for v in out[c]]
    return out


@block(
    "adam.merge_adsl", "Subject data from ADSL", "adam",
    "Merges subject-level variables from ADSL onto each event record by USUBJID.",
    summary="Add {vars} from {adsl}",
    args=[arg("adsl", "From (ADSL)", "data", main=True), arg("vars", "Variables", "strings", main=True)],
    insert=insert(adsl=REF, vars=ADSL_CARRY),
    reads=[reads("adsl", "ADSL", ["USUBJID"])],
    requires=["USUBJID"], derives={"arg": "vars"}, dataset=("ADAE",), stage="merge", icon="link",
)
def merge_adsl(data: Table, adsl: Table, vars: Any = tuple(ADSL_CARRY)) -> Table:
    v_list = [vars] if isinstance(vars, str) else list(vars)
    _need(adsl, ["USUBJID"] + v_list, "ADSL")
    if any(adsl.duplicated("USUBJID")):
        raise BlockError("ADSL has more than one row per subject")
    known = set(adsl["USUBJID"])
    orphan_subjs = {u for u in data["USUBJID"] if u not in known}
    if orphan_subjs:
        orphan_rows = sum(1 for u in data["USUBJID"] if u not in known)
        warn(f"{orphan_rows} records of {len(orphan_subjs)} subjects not in ADSL")
    return data.left_join(adsl, on="USUBJID", columns=v_list, validate="many_to_one")


@block(
    "adam.derive_trt_period", "Treatment of the record", "adam",
    "Assigns planned and actual record treatment (TRTP, TRTA) from TRT01P and TRT01A.",
    summary="TRTP and TRTA from TRT01P, TRT01A",
    requires=["TRT01P", "TRT01A"], derives=["TRTP", "TRTA"], dataset=("ADAE",), stage="merge", icon="treatment",
)
def derive_trt_period(data: Table) -> Table:
    out = data.copy()
    out["TRTP"] = [blank_to_none(v) for v in out["TRT01P"]]
    out["TRTA"] = [blank_to_none(v) for v in out["TRT01A"]]
    return out


def impute_start(dtc: Any, trtsdt: Any) -> tuple[dt.date | None, str | None]:
    """Impute a partial AE start date to the first day, not before TRTSDT when TRTSDT falls in that month / year."""
    try:
        r = iso8601.impute(dtc, date="first", min_date=_as_date(trtsdt))
    except iso8601.Iso8601Error as exc:
        raise BlockError(f"not an ISO 8601 date: {exc}") from None
    return r.date, r.dtf


def impute_end(dtc: Any) -> tuple[dt.date | None, str | None]:
    """Impute a partial AE end date to the last day of the month (D) or year (M)."""
    try:
        r = iso8601.impute(dtc, date="last")
    except iso8601.Iso8601Error as exc:
        raise BlockError(f"not an ISO 8601 date: {exc}") from None
    return r.date, r.dtf


@block(
    "adam.derive_dtm", "Date/time with imputation (--DTM, --DTF, --TMF)", "adam",
    "Turns an ISO 8601 --DTC into an analysis datetime. Partial dates are imputed to the first, middle or last "
    "day (or month), never before / after a bound variable that falls in the partial period; missing times to "
    "the start or end of the day. --DTF flags the imputed date part (M month, D day), --TMF the time part "
    "(H hour, M minute, S second).",
    summary="{prefix}DTM from {dtc}",
    args=[
        arg("dtc", "Date/time (--DTC)", "column", main=True),
        arg("prefix", "Variable prefix", "text", main=True, placeholder="AST"),
        arg("date", "Partial dates", "choice", choices=['"first"', '"mid"', '"last"', '"none"']),
        arg("time", "Missing times", "choice", choices=['"first"', '"last"']),
        arg("min_var", "Not before (date variable)", "column", advanced=True),
        arg("max_var", "Not after (date variable)", "column", advanced=True),
        arg("flag_seconds", "Flag imputed seconds (S)", "bool", advanced=True),
    ],
    insert=insert(dtc="AESTDTC", prefix="AST", date="first", time="first", flag_seconds=True),
    requires=["USUBJID"], derives={"arg": "prefix", "suffixes": ["DTM", "DTF", "TMF"]},
    dataset=("ADAE", "ADSL"), stage="timing", icon="dates",
)
def derive_dtm(
    data: Table,
    dtc: str = "AESTDTC",
    prefix: str = "AST",
    date: str = "first",
    time: str = "first",
    min_var: str | None = None,
    max_var: str | None = None,
    flag_seconds: bool = True,
) -> Table:
    if not re.fullmatch(r"[A-Z][A-Z0-9]{0,4}", str(prefix)):
        raise BlockError(f"{prefix!r} is not a variable prefix (1 to 5 upper-case letters or digits, e.g. AST)")
    if date not in ("first", "mid", "last", "none"):
        raise BlockError("partial dates are imputed to the first, mid or last day, or none")
    if time not in ("first", "last"):
        raise BlockError("missing times are imputed to the first or last second of the day")
    for col in (dtc, min_var, max_var):
        if col is not None and col not in data:
            raise BlockError(f"no column {col}")
    lo = [_as_date(v) for v in data[min_var]] if min_var else [None] * data.nrows
    hi = [_as_date(v) for v in data[max_var]] if max_var else [None] * data.nrows
    dtm: list[dt.datetime | None] = []
    dtf: list[str | None] = []
    tmf: list[str | None] = []
    for value, a, b in zip(data[dtc], lo, hi):
        try:
            r = iso8601.impute(value, date=None if date == "none" else date, time=time,
                               min_date=a, max_date=b, flag_seconds=bool(flag_seconds))
        except iso8601.Iso8601Error as exc:
            raise BlockError(f"{dtc} is not ISO 8601: {exc}") from None
        dtm.append(r.value)
        dtf.append(r.dtf)
        tmf.append(r.tmf)
    out = data.copy()
    out[f"{prefix}DTM"] = dtm
    out[f"{prefix}DTF"] = dtf
    out[f"{prefix}TMF"] = tmf
    return out


@block(
    "adam.derive_ae_dates", "Event dates", "adam",
    "Derives ASTDT/ASTDTF, AENDT/AENDTF, ASTDY, AENDY, ADURN, and ADURU.",
    summary="Start, end, study days and duration",
    requires=["AESTDTC", "AEENDTC", "TRTSDT"],
    derives=["ASTDT", "ASTDTF", "AENDT", "AENDTF", "ASTDY", "AENDY", "ADURN", "ADURU"],
    dataset=("ADAE",), stage="timing", icon="dates",
)
def derive_ae_dates(data: Table) -> Table:
    out = data.copy()
    astdt, astdtf, aendt, aendtf, adurn, aduru = [], [], [], [], [], []
    neg_count = 0
    for s_raw, e_raw, trtsdt in zip(out["AESTDTC"], out["AEENDTC"], out["TRTSDT"]):
        sd, sf = impute_start(s_raw, trtsdt)
        ed, ef = impute_end(e_raw)
        astdt.append(sd)
        astdtf.append(sf)
        aendt.append(ed)
        aendtf.append(ef)
        if sd is not None and ed is not None:
            dur = (ed - sd).days + 1
            if dur < 1:
                neg_count += 1
            adurn.append(dur)
            aduru.append("DAYS")
        else:
            adurn.append(None)
            aduru.append(None)
    if neg_count:
        warn(f"{neg_count} events end before they start")
    out["ASTDT"] = astdt
    out["ASTDTF"] = astdtf
    out["AENDT"] = aendt
    out["AENDTF"] = aendtf
    out["ASTDY"] = study_day(astdt, out["TRTSDT"])
    out["AENDY"] = study_day(aendt, out["TRTSDT"])
    out["ADURN"] = adurn
    out["ADURU"] = aduru
    return out


@block(
    "adam.keep_population", "Analysis population", "adam",
    "Keeps the records of subjects in an ADSL population (flag = Y, default the safety population SAFFL), "
    "e.g. drops adverse events of randomized subjects who were never dosed.",
    summary="Records of subjects with {flag?}{?flag}{flag?!SAFFL} = Y",
    args=[arg("flag", "Population flag", "choice", choices=['"SAFFL"', '"ITTFL"'], main=True)],
    insert=insert(flag="SAFFL"),
    requires=["USUBJID"], derives=[], rows="any", dataset=("ADAE",), stage="flags", icon="population",
)
def keep_population(data: Table, flag: str = "SAFFL") -> Table:
    if flag not in data:
        raise BlockError(f"no column {flag}: carry it from ADSL first (Subject data from ADSL)")
    keep = [i for i, v in enumerate(data[flag]) if v == "Y"]
    dropped = data.nrows - len(keep)
    if dropped:
        subjects = {data["USUBJID"][i] for i in range(data.nrows) if data[flag][i] != "Y"}
        warn(f"{dropped} records of {len(subjects)} subjects outside the population ({flag} not Y) removed")
    return data.filter_indices(keep)


@block(
    "adam.derive_trtemfl", "Treatment-emergent", "adam",
    "Flags events starting on or after first dose and within window days after last dose (TRTEMFL = Y).",
    summary="TEAE from the first dose to the last + {window?}{?window}{window?! 30} days",
    args=[arg("window", "Days after the last dose", "number", main=True)],
    insert=insert(window=30),
    requires=["ASTDT", "TRTSDT", "TRTEDT"], derives=["TRTEMFL"], dataset=("ADAE",), stage="flags", icon="population",
)
def derive_trtemfl(data: Table, window: int = 30) -> Table:
    if not isinstance(window, (int, float)) or isinstance(window, bool) or window < 0:
        raise BlockError("the window is a number of days, 0 or more")
    w = dt.timedelta(days=int(window))
    out = data.copy()
    flags: list[str | None] = []
    for a, s, e in zip(out["ASTDT"], out["TRTSDT"], out["TRTEDT"]):
        ad, sd, ed = _as_date(a), _as_date(s), _as_date(e)
        if ad is not None and sd is not None and ed is not None and sd <= ad <= ed + w:
            flags.append("Y")
        else:
            flags.append(None)
    out["TRTEMFL"] = flags
    return out


@block(
    "adam.derive_anl01fl", "Analysis flag", "adam",
    "Marks analysis records (ANL01FL = Y) from a chosen flag column (default TRTEMFL).",
    summary="ANL01FL where {flag?}{?flag}{flag?!TRTEMFL} is Y",
    args=[arg("flag", "From the flag", "choice", choices=['"TRTEMFL"'], main=True)],
    insert=insert(flag="TRTEMFL"),
    requires=["TRTEMFL"], derives=["ANL01FL"], dataset=("ADAE",), stage="flags", icon="population",
)
def derive_anl01fl(data: Table, flag: str = "TRTEMFL") -> Table:
    if flag not in data:
        raise BlockError(f"no column {flag} to take the analysis flag from")
    out = data.copy()
    out["ANL01FL"] = ["Y" if v == "Y" else None for v in out[flag]]
    return out


@block(
    "adam.derive_occurrence", "First occurrences", "adam",
    "Flags first treatment-emergent event overall (AOCCFL), per body system (AOCCSFL), and per preferred term (AOCCPFL).",
    summary="AOCCFL, AOCCSFL, AOCCPFL",
    requires=["TRTEMFL", "ASTDT", "AESEQ", "AEBODSYS", "AEDECOD"],
    derives=["AOCCFL", "AOCCSFL", "AOCCPFL"],
    dataset=("ADAE",), stage="flags", icon="first",
)
def derive_occurrence(data: Table) -> Table:
    out = data.copy()
    te_indices = [i for i, v in enumerate(out["TRTEMFL"]) if v == "Y"]

    def order_key(i: int):
        d = _as_date(out["ASTDT"][i])
        seq = out["AESEQ"][i]
        return (
            str(out["USUBJID"][i] or ""),
            (0, d.isoformat()) if d is not None else (1, ""),
            (0, seq) if seq is not None else (1, 0),
            i,
        )

    te_sorted = sorted(te_indices, key=order_key)
    for col, key_cols in (
        ("AOCCFL", ("USUBJID",)),
        ("AOCCSFL", ("USUBJID", "AEBODSYS")),
        ("AOCCPFL", ("USUBJID", "AEBODSYS", "AEDECOD")),
    ):
        seen: set[tuple[Any, ...]] = set()
        vals: list[str | None] = [None] * out.nrows
        for i in te_sorted:
            k = tuple(out[c][i] for c in key_cols)
            if k not in seen:
                seen.add(k)
                vals[i] = "Y"
        out[col] = vals
    return out


def _query(data: Table, prefix: str, name: str, terms: Any, scope: str | None = None) -> Table:
    t_list = [terms] if isinstance(terms, str) else list(terms or [])
    if not t_list:
        raise BlockError("the query has no terms")
    t_set = set(t_list)
    present = {v for v in data["AEDECOD"] if v is not None}
    unseen = sorted(t_set - present)
    if unseen:
        warn(f"terms of {prefix} not in the data: {', '.join(unseen)}")
    out = data.copy()
    out[prefix + "NAM"] = [name if v in t_set else None for v in out["AEDECOD"]]
    if scope is not None:
        out[prefix + "SC"] = [scope if v in t_set else None for v in out["AEDECOD"]]
    return out


@block(
    "adam.derive_smq", "Standardised query (SMQ)", "adam",
    "Flags adverse events whose AEDECOD belongs to a Standardised MedDRA Query.",
    summary="{prefix}: {name}",
    args=[
        arg("prefix", "Variables", "choice", choices=['"SMQ01"', '"SMQ02"', '"SMQ03"'], main=True),
        arg("name", "Query", "text", main=True),
        arg("scope", "Scope", "choice", choices=['"BROAD"', '"NARROW"']),
        arg("terms", "Preferred terms", "strings"),
    ],
    insert=insert(prefix=SMQ01["prefix"], name=SMQ01["name"], scope=SMQ01["scope"], terms=SMQ01["terms"]),
    requires=["AEDECOD"], derives={"arg": "prefix", "suffixes": ["NAM", "SC"]},
    dataset=("ADAE",), stage="events", icon="query",
)
def derive_smq(
    data: Table,
    prefix: str = "SMQ01",
    name: str = SMQ01["name"],
    scope: str = "BROAD",
    terms: Any = tuple(SMQ01["terms"]),
) -> Table:
    if scope not in ("BROAD", "NARROW"):
        raise BlockError("the scope is BROAD or NARROW")
    return _query(data, prefix, name, terms, scope)


@block(
    "adam.derive_cq", "Customised query (CQ)", "adam",
    "Flags adverse events whose AEDECOD belongs to a study-specific Customised Query.",
    summary="{prefix}: {name}",
    args=[
        arg("prefix", "Variable", "choice", choices=['"CQ01"', '"CQ02"'], main=True),
        arg("name", "Query", "text", main=True),
        arg("terms", "Preferred terms", "strings"),
    ],
    insert=insert(prefix=CQ01["prefix"], name=CQ01["name"], terms=CQ01["terms"]),
    requires=["AEDECOD"], derives={"arg": "prefix", "suffixes": ["NAM"]},
    dataset=("ADAE",), stage="events", icon="query",
)
def derive_cq(
    data: Table,
    prefix: str = "CQ01",
    name: str = CQ01["name"],
    terms: Any = tuple(CQ01["terms"]),
) -> Table:
    return _query(data, prefix, name, terms)


# ---- Finalize block --------------------------------------------------------------------------

@block(
    "adam.finalize", "Finish the dataset", "adam",
    "Validates an ADaM dataset against its JSON specification: required variables, key uniqueness, "
    "types, codelists, and variable labels in spec order.",
    summary="{dataset} as specified",
    args=[arg("dataset", "Dataset", "choice", choices=['"ADSL"', '"ADAE"'], main=True)],
    insert=insert(dataset="ADSL"),
    requires=["STUDYID", "USUBJID"], derives=[], hint="adsl",
    dataset=("ADSL", "ADAE"), stage="finish", icon="finish",
)
def finalize(data: Table, dataset: str = "ADSL") -> Table:
    ds_name = str(dataset).upper()
    path = SPECS_DIR / f"{ds_name.lower()}.json"
    if not re.fullmatch(r"AD[A-Z0-9]{1,6}", ds_name) or not path.exists():
        raise BlockError(f"no specification for {dataset}")
    spec = json.loads(path.read_text(encoding="utf-8"))
    names = [v["name"] for v in spec["variables"]]
    miss = [n for n in names if n not in data]
    if miss:
        raise BlockError(f"variables of the spec not derived yet: {', '.join(miss)} (add their blocks above)")
    out = data.select(names)
    if any(out.duplicated(spec["keys"])):
        raise BlockError(f"more than one record per {' + '.join(spec['keys'])}")

    problems: list[str] = []
    for v in spec["variables"]:
        n, t = v["name"], v["type"]
        vals = out[n]
        coerced: list[Any] = []
        if t == "date":
            for x in vals:
                if is_missing(x):
                    coerced.append(None)
                elif isinstance(x, dt.datetime):
                    if x.hour or x.minute or x.second:
                        problems.append(f"{n} has times but is a date")
                        break
                    coerced.append(x.date())
                elif isinstance(x, dt.date):
                    coerced.append(x)
                else:
                    d, _, _ = parse_dtc(x)
                    coerced.append(d.date() if d else None)
            else:
                out[n] = coerced
        elif t == "datetime":
            for x in vals:
                if is_missing(x):
                    coerced.append(None)
                elif isinstance(x, dt.datetime):
                    coerced.append(x)
                elif isinstance(x, dt.date):
                    coerced.append(dt.datetime(x.year, x.month, x.day))
                else:
                    d, _, _ = parse_dtc(x)
                    coerced.append(d)
            out[n] = coerced
        elif t == "integer":
            try:
                out[n] = [to_int(x) for x in vals]
            except ValueError:
                problems.append(f"{n} is not whole numbers")
        elif t == "float":
            try:
                out[n] = [to_float(x) for x in vals]
            except ValueError:
                problems.append(f"{n} is not numeric")
        else:
            out[n] = [blank_to_none(x) for x in vals]

        if v.get("codelist"):
            allowed = set(v["codelist"])
            bad = sorted({str(x) for x in out[n] if x is not None and x not in allowed})
            if bad:
                problems.append(f"{n} has values outside its codelist: {', '.join(bad[:5])}")
        if v["core"] == "Req":
            na_count = sum(1 for x in out[n] if is_missing(x))
            if na_count:
                problems.append(f"{n} is required but missing for {na_count} records")

    if problems:
        raise BlockError("; ".join(problems))
    out.attrs["labels"] = {v["name"]: v["label"] for v in spec["variables"]}
    out.attrs["dataset"] = ds_name
    return out
