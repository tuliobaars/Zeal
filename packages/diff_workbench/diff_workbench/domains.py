# SPDX-License-Identifier: MIT
"""Synthetic ADaM domain catalog: specs, generators, keys, tolerances, rule packs, diff scenarios.

Every *prepared* domain gets the same treatment as ADLB:

* a bundled variable spec (``diff_workbench/data/<name>.json``, >= 40 variables) built from
  :data:`VARIABLES` and the domain's column list (see :func:`build_spec`);
* a deterministic, zero-PII generator aligned to a synthetic ADSL;
* its natural analysis key (single or composite);
* a QC tolerance profile that absorbs the scenario's *expected* numeric noise;
* YAML rule packs in ``fixtures/rules/``;
* a baseline/candidate scenario with controlled differences, whose expected outcome is
  computed by an independent oracle (plain value comparison, not the diff engine).

Scenario mutations (applied when the needed subjects exist; ``T`` = treated subjects):

* ``G1`` genuine value error (derived columns re-derived),
* ``G2`` dropped record,
* ``G3`` re-windowed record (removed + added key) or an added record,
* ``G4`` derivation error that a rule pack catches,
* ``N*`` expected noise (unit round trips, precision) that the tolerance profile absorbs.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import random
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .fixtures import (
    ADLB_QC_TOLERANCES,
    generate_adlb_diff_scenario,
    generate_diff_scenario,
    generate_synthetic_adae,
    generate_synthetic_adlb,
    generate_synthetic_adsl,
)
from .models import ColumnTolerance, DatasetTable
from .preprocess import round_half_away, study_day
from .specs import DATA_DIR, adam_contract

from .resources import RULES_DIR  # noqa: E402  (re-exported)

# ---------------------------------------------------------------------------
# Variable dictionary (label <= 40 chars, type, core)
# ---------------------------------------------------------------------------

VARIABLES: dict[str, tuple[str, str]] = {
    # subject level (from ADSL)
    "STUDYID": ("Study Identifier", "text"),
    "USUBJID": ("Unique Subject Identifier", "text"),
    "SUBJID": ("Subject Identifier for the Study", "text"),
    "SITEID": ("Study Site Identifier", "text"),
    "AGE": ("Age", "integer"),
    "AGEU": ("Age Units", "text"),
    "AGEGR1": ("Pooled Age Group 1", "text"),
    "SEX": ("Sex", "text"),
    "RACE": ("Race", "text"),
    "ETHNIC": ("Ethnicity", "text"),
    "COUNTRY": ("Country", "text"),
    "REGION1": ("Geographic Region 1", "text"),
    "ARM": ("Description of Planned Arm", "text"),
    "ARMCD": ("Planned Arm Code", "text"),
    "ACTARM": ("Description of Actual Arm", "text"),
    "ACTARMCD": ("Actual Arm Code", "text"),
    "TRT01P": ("Planned Treatment for Period 01", "text"),
    "TRT01A": ("Actual Treatment for Period 01", "text"),
    "TRTSDT": ("Date of First Exposure to Treatment", "date"),
    "TRTEDT": ("Date of Last Exposure to Treatment", "date"),
    "RANDDT": ("Date of Randomization", "date"),
    "SAFFL": ("Safety Population Flag", "text"),
    "ITTFL": ("Intent-To-Treat Population Flag", "text"),
    "DTHFL": ("Subject Death Flag", "text"),
    "EOSSTT": ("End of Study Status", "text"),
    "TRTP": ("Planned Treatment", "text"),
    "TRTA": ("Actual Treatment", "text"),
    # BDS
    "PARAMCD": ("Parameter Code", "text"),
    "PARAM": ("Parameter", "text"),
    "PARAMN": ("Parameter (N)", "integer"),
    "PARCAT1": ("Parameter Category 1", "text"),
    "PARCAT2": ("Parameter Category 2", "text"),
    "AVISIT": ("Analysis Visit", "text"),
    "AVISITN": ("Analysis Visit (N)", "float"),
    "ATPT": ("Analysis Timepoint", "text"),
    "ATPTN": ("Analysis Timepoint (N)", "float"),
    "ADT": ("Analysis Date", "date"),
    "ADTM": ("Analysis Datetime", "datetime"),
    "ADY": ("Analysis Relative Day", "integer"),
    "AVAL": ("Analysis Value", "float"),
    "AVALC": ("Analysis Value (C)", "text"),
    "AVALU": ("Analysis Value Unit", "text"),
    "BASE": ("Baseline Value", "float"),
    "CHG": ("Change from Baseline", "float"),
    "PCHG": ("Percent Change from Baseline", "float"),
    "ABLFL": ("Baseline Record Flag", "text"),
    "ABLFL2": ("Baseline Record Flag 2", "text"),
    "ANL01FL": ("Analysis Flag 01", "text"),
    "ONTRTFL": ("On Treatment Record Flag", "text"),
    "ANRLO": ("Analysis Normal Range Lower Limit", "float"),
    "ANRHI": ("Analysis Normal Range Upper Limit", "float"),
    "ANRIND": ("Analysis Reference Range Indicator", "text"),
    "BNRIND": ("Baseline Reference Range Indicator", "text"),
    "DTYPE": ("Derivation Type", "text"),
    "SRCDOM": ("Source Data", "text"),
    "SRCSEQ": ("Source Sequence Number", "integer"),
    "VSPOS": ("Vital Signs Position of Subject", "text"),
    "EGMETHOD": ("Method of ECG Test", "text"),
    "TRLNKID": ("Link ID", "text"),
    "TULOC": ("Location of the Tumor", "text"),
    "RSEVAL": ("Evaluator", "text"),
    "NRELTM": ("Nominal Rel Time from Ref Dose", "float"),
    "ARELTM": ("Actual Rel Time from Ref Dose", "float"),
    "RELTMU": ("Relative Time Unit", "text"),
    "LLOQ": ("Lower Limit of Quantitation", "float"),
    "PPSPEC": ("Specimen Material Type", "text"),
    # time to event
    "CNSR": ("Censor", "integer"),
    "EVNTDESC": ("Event or Censoring Description", "text"),
    "CNSDTDSC": ("Censor Date Description", "text"),
    "STARTDT": ("Time-to-Event Origin Date for Subject", "date"),
    # occurrence data
    "ASTDT": ("Analysis Start Date", "date"),
    "ASTDTF": ("Analysis Start Date Imputation Flag", "text"),
    "AENDT": ("Analysis End Date", "date"),
    "AENDTF": ("Analysis End Date Imputation Flag", "text"),
    "ASTDY": ("Analysis Start Relative Day", "integer"),
    "AENDY": ("Analysis End Relative Day", "integer"),
    "ADURN": ("Analysis Duration (N)", "float"),
    "ADURU": ("Analysis Duration Units", "text"),
    "PREFL": ("Pre-treatment Flag", "text"),
    "FUPFL": ("Follow-up Flag", "text"),
    "AOCCFL": ("1st Occurrence within Subject Flag", "text"),
    "EPOCH": ("Epoch", "text"),
    "CMSEQ": ("Sequence Number", "integer"),
    "CMTRT": ("Reported Name of Drug, Med, or Therapy", "text"),
    "CMDECOD": ("Standardized Medication Name", "text"),
    "ATC2": ("ATC Level 2 Text", "text"),
    "CMCAT": ("Category for Medication", "text"),
    "CMINDC": ("Indication", "text"),
    "CMDOSE": ("Dose per Administration", "float"),
    "CMDOSU": ("Dose Units", "text"),
    "CMROUTE": ("Route of Administration", "text"),
    "MHSEQ": ("Sequence Number", "integer"),
    "MHTERM": ("Reported Term for the Medical History", "text"),
    "MHDECOD": ("Dictionary-Derived Term", "text"),
    "MHBODSYS": ("Body System or Organ Class", "text"),
    "MHCAT": ("Category for Medical History", "text"),
    "MHPRESP": ("Medical History Event Pre-Specified", "text"),
    "MHOCCUR": ("Medical History Occurrence", "text"),
    "MHENRTPT": ("End Relative to Reference Time Point", "text"),
    "DVSEQ": ("Sequence Number", "integer"),
    "DVREFID": ("Reference ID", "text"),
    "DVTERM": ("Protocol Deviation Term", "text"),
    "DVDECOD": ("Protocol Deviation Coded Term", "text"),
    "DVCAT": ("Category for Protocol Deviation", "text"),
    "DVSCAT": ("Subcategory for Protocol Deviation", "text"),
    "PRSEQ": ("Sequence Number", "integer"),
    "PRTRT": ("Reported Name of Procedure", "text"),
    "PRDECOD": ("Standardized Procedure Name", "text"),
    "PRCAT": ("Category", "text"),
    "PRINDC": ("Indication", "text"),
    "PRLOC": ("Location of Procedure", "text"),
    "HOSEQ": ("Sequence Number", "integer"),
    "HOTERM": ("Healthcare Encounter Term", "text"),
    "HODECOD": ("Dictionary-Derived Term", "text"),
    "CESEQ": ("Sequence Number", "integer"),
    "CETERM": ("Reported Term for the Clinical Event", "text"),
    "CEDECOD": ("Dictionary-Derived Term", "text"),
    "CECAT": ("Category for Clinical Event", "text"),
    "CEBODSYS": ("Body System or Organ Class", "text"),
    "CESEV": ("Severity/Intensity", "text"),
}

REQUIRED_CORE = {"STUDYID", "USUBJID", "PARAMCD", "PARAM", "CMSEQ", "MHSEQ", "DVSEQ", "PRSEQ", "HOSEQ", "CESEQ"}

SUBJECT_COLUMNS: tuple[str, ...] = (
    "STUDYID", "USUBJID", "SUBJID", "SITEID", "AGE", "AGEU", "AGEGR1", "SEX", "RACE", "ETHNIC",
    "COUNTRY", "REGION1", "ARM", "ARMCD", "ACTARM", "ACTARMCD", "TRT01P", "TRT01A", "TRTSDT",
    "TRTEDT", "RANDDT", "SAFFL", "ITTFL", "DTHFL", "EOSSTT", "TRTP", "TRTA",
)
_BDS_CORE = (
    "PARAMCD", "PARAM", "PARAMN", "PARCAT1", "AVISIT", "AVISITN", "ADT", "ADY", "AVAL", "AVALU",
    "BASE", "CHG", "PCHG", "ABLFL", "ANL01FL", "ONTRTFL", "SRCDOM", "SRCSEQ",
)
_RANGES = ("ANRLO", "ANRHI", "ANRIND", "BNRIND")
_TTE = (
    "PARAMCD", "PARAM", "PARAMN", "PARCAT1", "AVAL", "AVALU", "CNSR", "EVNTDESC", "CNSDTDSC",
    "STARTDT", "ADT", "SRCDOM", "SRCSEQ",
)

COLUMNS: dict[str, tuple[str, ...]] = {
    "ADVS": SUBJECT_COLUMNS + _BDS_CORE + _RANGES + ("VSPOS",),
    "ADEG": SUBJECT_COLUMNS + _BDS_CORE + _RANGES + ("DTYPE", "EGMETHOD"),
    "ADQS": SUBJECT_COLUMNS + _BDS_CORE + ("ABLFL2",),
    "ADTR": SUBJECT_COLUMNS + _BDS_CORE + ("TRLNKID", "TULOC"),
    "ADRS": SUBJECT_COLUMNS + (
        "PARAMCD", "PARAM", "PARAMN", "PARCAT1", "AVISIT", "AVISITN", "ADT", "ADY", "AVAL", "AVALC",
        "ANL01FL", "ONTRTFL", "RSEVAL", "SRCDOM", "SRCSEQ",
    ),
    "ADEX": SUBJECT_COLUMNS + (
        "PARAMCD", "PARAM", "PARAMN", "PARCAT1", "PARCAT2", "AVISIT", "AVISITN", "ASTDT", "AENDT",
        "ASTDY", "AENDY", "AVAL", "AVALU", "ANL01FL", "SRCDOM", "SRCSEQ",
    ),
    "ADPC": SUBJECT_COLUMNS + (
        "PARAMCD", "PARAM", "PARAMN", "PARCAT1", "AVISIT", "AVISITN", "ATPT", "ATPTN", "NRELTM",
        "ARELTM", "RELTMU", "ADTM", "ADY", "AVAL", "AVALC", "AVALU", "LLOQ", "ANL01FL", "SRCDOM", "SRCSEQ",
    ),
    "ADPP": SUBJECT_COLUMNS + (
        "PARAMCD", "PARAM", "PARAMN", "PARCAT1", "AVISIT", "AVISITN", "ADT", "ADY", "AVAL", "AVALU",
        "ANL01FL", "PPSPEC", "SRCDOM", "SRCSEQ",
    ),
    "ADTTE": SUBJECT_COLUMNS + _TTE,
    "ADAETTE": SUBJECT_COLUMNS + _TTE,
    "ADCM": SUBJECT_COLUMNS + (
        "CMSEQ", "CMTRT", "CMDECOD", "ATC2", "CMCAT", "CMINDC", "CMDOSE", "CMDOSU", "CMROUTE",
        "ASTDT", "ASTDTF", "AENDT", "AENDTF", "ASTDY", "AENDY", "ONTRTFL", "PREFL", "FUPFL", "ANL01FL",
    ),
    "ADMH": SUBJECT_COLUMNS + (
        "MHSEQ", "MHTERM", "MHDECOD", "MHBODSYS", "MHCAT", "MHPRESP", "MHOCCUR", "ASTDT", "ASTDTF",
        "AENDT", "AENDTF", "ASTDY", "AENDY", "MHENRTPT", "ANL01FL",
    ),
    "ADDV": SUBJECT_COLUMNS + (
        "DVSEQ", "DVREFID", "DVTERM", "DVDECOD", "DVCAT", "DVSCAT", "EPOCH", "ASTDT", "ASTDY",
        "AENDT", "AENDY", "ONTRTFL", "ANL01FL",
    ),
    "ADPR": SUBJECT_COLUMNS + (
        "PRSEQ", "PRTRT", "PRDECOD", "PRCAT", "PRINDC", "PRLOC", "ASTDT", "ASTDTF", "AENDT",
        "ASTDY", "AENDY", "ONTRTFL", "PREFL", "ANL01FL",
    ),
    "ADHO": SUBJECT_COLUMNS + (
        "HOSEQ", "HOTERM", "HODECOD", "EPOCH", "ASTDT", "AENDT", "ASTDY", "AENDY", "ADURN", "ADURU",
        "ONTRTFL", "AOCCFL", "ANL01FL",
    ),
    "ADCE": SUBJECT_COLUMNS + (
        "CESEQ", "CETERM", "CEDECOD", "CECAT", "CEBODSYS", "CESEV", "ASTDT", "ASTDTF", "ASTDY",
        "AENDT", "AENDY", "ONTRTFL", "AOCCFL", "ANL01FL",
    ),
}

# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _d(value: str | None) -> dt.date | None:
    return dt.date.fromisoformat(value) if value else None


def _iso(value: dt.date | None) -> str | None:
    return value.isoformat() if value else None


def _on_day(ref: str, day: int) -> str:
    """Calendar date of ADaM study day ``day`` relative to ``ref`` (no day 0)."""
    base = dt.date.fromisoformat(ref)
    return (base + dt.timedelta(days=day - 1 if day > 0 else day)).isoformat()


def _rng(seed: int, name: str) -> random.Random:
    return random.Random(seed * 1009 + sum(ord(c) * (i + 1) for i, c in enumerate(name)))


def _subject(srow: Mapping[str, Any]) -> dict[str, Any]:
    rec = {c: srow.get(c) for c in SUBJECT_COLUMNS if c not in ("TRTP", "TRTA")}
    rec["TRTP"] = srow.get("TRT01P")
    rec["TRTA"] = srow.get("TRT01A")
    return rec


def _ontrt(srow: Mapping[str, Any], date_iso: str | None, window: int = 30) -> str | None:
    start, end = _d(srow.get("TRTSDT")), _d(srow.get("TRTEDT"))
    day = _d(date_iso)
    if start is None or end is None or day is None:
        return None
    return "Y" if start <= day <= end + dt.timedelta(days=window) else None


def _range_ind(aval: float | None, lo: float | None, hi: float | None) -> str | None:
    if aval is None or (lo is None and hi is None):
        return None
    if lo is not None and aval < lo:
        return "LOW"
    if hi is not None and aval > hi:
        return "HIGH"
    return "NORMAL"


def _table(name: str, rows: list[dict[str, Any]], seed: int) -> DatasetTable:
    cols = COLUMNS[name]
    labels = {c: VARIABLES[c][0] for c in cols}
    return DatasetTable(
        name=name,
        columns=list(cols),
        rows=[{c: r.get(c) for c in cols} for r in rows],
        labels=labels,
        metadata={"generator": f"synthetic_{name.lower()}", "seed": seed},
    )


def _treated(adsl: DatasetTable) -> list[dict[str, Any]]:
    return [r for r in adsl.rows if r.get("TRTSDT")]


# ---------------------------------------------------------------------------
# BDS (findings) derivations
# ---------------------------------------------------------------------------


def _derive_bds(rows: list[dict[str, Any]], *, group: Sequence[str] = ("USUBJID", "PARAMCD"),
                ranges: bool = False) -> None:
    """Re-derive ANRIND, BASE, BNRIND, CHG and PCHG in place (ABLFL == 'Y' is the baseline)."""
    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for row in rows:
        if ranges:
            row["ANRIND"] = _range_ind(row["AVAL"], row.get("ANRLO"), row.get("ANRHI"))
        groups.setdefault(tuple(row.get(g) for g in group), []).append(row)
    for recs in groups.values():
        base = next((r for r in recs if r.get("ABLFL") == "Y"), None)
        for r in recs:
            r["BASE"] = base["AVAL"] if base else None
            if ranges:
                r["BNRIND"] = base["ANRIND"] if base else None
            post = r.get("AVISITN") is not None and r["AVISITN"] > 0
            if post and r["BASE"] is not None and r["AVAL"] is not None:
                r["CHG"] = r["AVAL"] - r["BASE"]
                r["PCHG"] = r["CHG"] / r["BASE"] * 100.0 if r["BASE"] else None
            else:
                r["CHG"] = None
                r["PCHG"] = None


@dataclass(frozen=True)
class _Param:
    code: str
    name: str
    unit: str | None
    lo: float | None
    hi: float | None
    mean: float
    sd: float
    clip: tuple[float, float]
    digits: int
    parcat1: str | None = None


def _draw(rng: random.Random, p: _Param, center: float) -> float:
    val = round_half_away(min(max(rng.gauss(center, p.sd * 0.5), p.clip[0]), p.clip[1]), p.digits)
    step = 10 ** -p.digits
    while val in (p.lo, p.hi):  # keep values off range limits so noise cannot flip ANRIND
        val = round_half_away(val + step, p.digits)
    return val


def _bds_findings(
    adsl: DatasetTable,
    seed: int,
    name: str,
    *,
    srcdom: str,
    params: Sequence[_Param],
    visits: Sequence[tuple[str, float, int | None]],
    ranges: bool,
    extra: Callable[[dict[str, Any], _Param], None] | None = None,
    subject_center: Callable[[Mapping[str, Any], _Param, random.Random], float] | None = None,
) -> list[dict[str, Any]]:
    rng = _rng(seed, name)
    rows: list[dict[str, Any]] = []
    for srow in adsl.rows:
        trtsdt = srow.get("TRTSDT")
        if trtsdt:
            dates = {}
            for avisit, _n, target in visits:
                day = target if target is not None else -14 - rng.randint(0, 3)
                jitter = rng.randint(-1, 1) if (target or 0) > 1 else 0
                dates[avisit] = _on_day(trtsdt, day + jitter if day + jitter != 0 else day)
        else:
            if not any(v[0] == "SCREENING" for v in visits):
                continue
            dates = {"SCREENING": (dt.date.fromisoformat(srow["RANDDT"]) - dt.timedelta(days=10)).isoformat()}
        seq = 0
        for pnum, p in enumerate(params, start=1):
            center = subject_center(srow, p, rng) if subject_center else rng.gauss(p.mean, p.sd * 0.6)
            for avisit, avisitn, _target in visits:
                if avisit not in dates:
                    continue
                seq += 1
                adt = dates[avisit]
                rec = _subject(srow)
                rec.update({
                    "PARAMCD": p.code, "PARAM": p.name, "PARAMN": pnum, "PARCAT1": p.parcat1,
                    "AVISIT": avisit, "AVISITN": avisitn, "ADT": adt, "ADY": study_day(adt, trtsdt),
                    "AVAL": _draw(rng, p, center), "AVALU": p.unit,
                    "ABLFL": "Y" if (trtsdt and avisit == "BASELINE") else None,
                    "ANL01FL": "Y" if (trtsdt and avisitn >= 0) else None,
                    "ONTRTFL": _ontrt(srow, adt) if avisitn > 0 else None,
                    "SRCDOM": srcdom, "SRCSEQ": seq,
                })
                if ranges:
                    rec["ANRLO"], rec["ANRHI"] = p.lo, p.hi
                if extra:
                    extra(rec, p)
                rows.append(rec)
    return rows


# ---------------------------------------------------------------------------
# Domain generators
# ---------------------------------------------------------------------------

_VS_VISITS = (("SCREENING", -1.0, None), ("BASELINE", 0.0, 1), ("WEEK 2", 2.0, 15),
              ("WEEK 4", 4.0, 29), ("WEEK 8", 8.0, 57), ("WEEK 12", 12.0, 85))
_VS_PARAMS = (
    _Param("SYSBP", "Systolic Blood Pressure (mmHg)", "mmHg", 90.0, 140.0, 124.0, 12.0, (92.0, 178.0), 0),
    _Param("DIABP", "Diastolic Blood Pressure (mmHg)", "mmHg", 60.0, 90.0, 77.0, 8.0, (52.0, 104.0), 0),
    _Param("PULSE", "Pulse Rate (beats/min)", "beats/min", 60.0, 100.0, 72.0, 9.0, (46.0, 118.0), 0),
    _Param("TEMP", "Temperature (C)", "C", 35.5, 37.5, 36.7, 0.3, (35.8, 38.4), 1),
    _Param("WEIGHT", "Weight (kg)", "kg", None, None, 75.0, 1.5, (40.0, 160.0), 1),
)


def generate_synthetic_advs(adsl: DatasetTable, *, seed: int = 20260501) -> DatasetTable:
    """Vital signs (BDS): 5 parameters x 6 visits; WEIGHT is centred on ADSL WEIGHTBL."""
    def center(srow: Mapping[str, Any], p: _Param, rng: random.Random) -> float:
        if p.code == "WEIGHT" and srow.get("WEIGHTBL"):
            return float(srow["WEIGHTBL"])
        return rng.gauss(p.mean, p.sd * 0.6)

    def extra(rec: dict[str, Any], p: _Param) -> None:
        rec["VSPOS"] = "STANDING" if p.code == "WEIGHT" else "SITTING"

    rows = _bds_findings(adsl, seed, "ADVS", srcdom="VS", params=_VS_PARAMS, visits=_VS_VISITS,
                         ranges=True, extra=extra, subject_center=center)
    _derive_bds(rows, ranges=True)
    return _table("ADVS", rows, seed)


_EG_VISITS = (("SCREENING", -1.0, None), ("BASELINE", 0.0, 1), ("WEEK 4", 4.0, 29),
              ("WEEK 8", 8.0, 57), ("WEEK 12", 12.0, 85))
_EG_PARAMS = (
    _Param("HR", "Heart Rate (beats/min)", "beats/min", 60.0, 100.0, 71.0, 8.0, (48.0, 112.0), 0),
    _Param("QT", "QT Interval (msec)", "msec", 320.0, 450.0, 395.0, 22.0, (330.0, 470.0), 0),
    _Param("QTCF", "QTcF Interval (msec)", "msec", 300.0, 450.0, 410.0, 15.0, (340.0, 470.0), 0),
    _Param("RR", "RR Interval (msec)", "msec", 600.0, 1000.0, 850.0, 90.0, (540.0, 1250.0), 0),
)
_EG_DERIVED = (("POST-BASELINE MINIMUM", 98.0, "MINIMUM", min), ("POST-BASELINE MAXIMUM", 99.0, "MAXIMUM", max))


def _derive_adeg(rows: list[dict[str, Any]]) -> None:
    """Rebuild DTYPE MINIMUM / MAXIMUM post-baseline records, then BDS derivations."""
    rows[:] = [r for r in rows if not r.get("DTYPE")]
    by_key: dict[tuple[Any, Any], list[dict[str, Any]]] = {}
    for r in rows:
        if r.get("AVISITN") is not None and r["AVISITN"] > 0 and r["AVAL"] is not None:
            by_key.setdefault((r["USUBJID"], r["PARAMCD"]), []).append(r)
    derived = []
    for recs in by_key.values():
        for avisit, avisitn, dtype, pick in _EG_DERIVED:
            src = pick(recs, key=lambda r: (r["AVAL"], -r["AVISITN"]))
            rec = dict(src)
            rec.update({"AVISIT": avisit, "AVISITN": avisitn, "DTYPE": dtype, "ANL01FL": "Y"})
            derived.append(rec)
    rows.extend(derived)
    rows.sort(key=lambda r: (r["USUBJID"], r["PARAMN"], r["AVISITN"]))
    _derive_bds(rows, ranges=True)


def generate_synthetic_adeg(adsl: DatasetTable, *, seed: int = 20260501) -> DatasetTable:
    """ECG (BDS): HR/QT/QTCF/RR with derived POST-BASELINE MINIMUM / MAXIMUM records (DTYPE)."""
    rows = _bds_findings(adsl, seed, "ADEG", srcdom="EG", params=_EG_PARAMS, visits=_EG_VISITS, ranges=True,
                         extra=lambda rec, p: rec.update({"DTYPE": None, "EGMETHOD": "12 LEAD STANDARD"}))
    _derive_adeg(rows)
    return _table("ADEG", rows, seed)


_QS_VISITS = (("SCREENING", -1.0, None), ("BASELINE", 0.0, 1), ("WEEK 1 DAY 8", 1.0, 8),
              ("WEEK 2 DAY 15", 2.0, 15), ("WEEK 3 DAY 22", 3.0, 22))
_QS_PARAMS = (
    _Param("FKSI-FWB", "FKSI-19 Functional Well-Being Score", None, None, None, 18.0, 4.0, (2.0, 28.0), 0, "FKSI-19"),
    _Param("FKSI-DRS", "FKSI-19 Disease Related Symptoms Score", None, None, None, 26.0, 5.0, (4.0, 36.0), 0, "FKSI-19"),
    _Param("FKSI-TSE", "FKSI-19 Treatment Side Effects Score", None, None, None, 9.0, 2.0, (1.0, 12.0), 0, "FKSI-19"),
)


def generate_synthetic_adqs(adsl: DatasetTable, *, seed: int = 20260501) -> DatasetTable:
    """Questionnaires (BDS): FKSI-19 subscale scores; ABLFL / ABLFL2 are Y/N as ADQS preprocessing expects."""
    def extra(rec: dict[str, Any], p: _Param) -> None:
        rec["ABLFL"] = "Y" if rec["AVISIT"] == "BASELINE" and rec["TRTSDT"] else "N"
        rec["ABLFL2"] = "Y" if rec["AVISIT"] == "SCREENING" else "N"

    rows = _bds_findings(adsl, seed, "ADQS", srcdom="QS", params=_QS_PARAMS, visits=_QS_VISITS,
                         ranges=False, extra=extra)
    _derive_bds(rows)
    return _table("ADQS", rows, seed)


_TR_VISITS = (("BASELINE", 0.0, -7), ("WEEK 8", 8.0, 57), ("WEEK 16", 16.0, 113), ("WEEK 24", 24.0, 169))
_TULOCS = ("LIVER", "LUNG", "LYMPH NODE", "ADRENAL GLAND", "BONE")


def _derive_adtr(rows: list[dict[str, Any]]) -> None:
    """Rebuild SUMDIAM (sum of target lesion diameters per visit), then BDS derivations."""
    rows[:] = [r for r in rows if r["PARAMCD"] != "SUMDIAM"]
    sums: dict[tuple[Any, Any], list[dict[str, Any]]] = {}
    for r in rows:
        sums.setdefault((r["USUBJID"], r["AVISIT"]), []).append(r)
    for recs in sums.values():
        first = recs[0]
        rec = dict(first)
        rec.update({
            "PARAMCD": "SUMDIAM", "PARAM": "Sum of Target Lesion Diameters (mm)", "PARAMN": 2,
            "TRLNKID": None, "TULOC": None, "SRCSEQ": None,
            "AVAL": round_half_away(math.fsum(r["AVAL"] for r in recs), 1),
        })
        rows.append(rec)
    rows.sort(key=lambda r: (r["USUBJID"], r["PARAMN"], r["TRLNKID"] or "", r["AVISITN"]))
    _derive_bds(rows, group=("USUBJID", "PARAMCD", "TRLNKID"))


def generate_synthetic_adtr(adsl: DatasetTable, *, seed: int = 20260501) -> DatasetTable:
    """Tumor results (BDS): per-lesion longest diameters (LDIAM, TRLNKID) and their SUMDIAM per visit."""
    rng = _rng(seed, "ADTR")
    rows: list[dict[str, Any]] = []
    for srow in _treated(adsl):
        n_les = rng.randint(2, 3)
        response = rng.uniform(-0.6, 0.35)
        seq = 0
        for les in range(1, n_les + 1):
            base_diam = rng.uniform(15.0, 60.0)
            tuloc = _TULOCS[rng.randrange(len(_TULOCS))]
            for avisit, avisitn, day in _TR_VISITS:
                seq += 1
                frac = avisitn / 24.0
                diam = max(0.0, base_diam * (1 + response * frac) * rng.uniform(0.95, 1.05))
                adt = _on_day(srow["TRTSDT"], day)
                rec = _subject(srow)
                rec.update({
                    "PARAMCD": "LDIAM", "PARAM": "Target Lesion Longest Diameter (mm)", "PARAMN": 1,
                    "PARCAT1": "TARGET", "AVISIT": avisit, "AVISITN": avisitn, "ADT": adt,
                    "ADY": study_day(adt, srow["TRTSDT"]), "AVAL": round_half_away(diam, 1), "AVALU": "mm",
                    "ABLFL": "Y" if avisit == "BASELINE" else None, "ANL01FL": "Y",
                    "ONTRTFL": _ontrt(srow, adt) if avisitn > 0 else None,
                    "SRCDOM": "TR", "SRCSEQ": seq, "TRLNKID": f"T{les:02d}", "TULOC": tuloc,
                })
                rows.append(rec)
    _derive_adtr(rows)
    return _table("ADTR", rows, seed)


_RS_CODES = {"CR": 1.0, "PR": 2.0, "SD": 3.0, "PD": 4.0, "NE": 5.0}
_RS_VISITS = (("WEEK 8", 8.0, 57), ("WEEK 16", 16.0, 113), ("WEEK 24", 24.0, 169))
_RS_PARAMS = {
    "OVRINV": ("Overall Response by Investigator", 1),
    "BESRSPI": ("Best Confirmed Overall Response by Inv", 2),
    "INVET": ("Investigator End of Induction Response", 3),
}


def _derive_adrs(rows: list[dict[str, Any]]) -> None:
    """Rebuild BESRSPI (best OVRINV before/at first PD) and INVET (last OVRINV) per subject."""
    rows[:] = [r for r in rows if r["PARAMCD"] == "OVRINV"]
    by_subj: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_subj.setdefault(r["USUBJID"], []).append(r)
    extra = []
    for recs in by_subj.values():
        recs.sort(key=lambda r: r["AVISITN"])
        best = None
        for r in recs:
            if r["AVALC"] != "NE" and (best is None or _RS_CODES[r["AVALC"]] < _RS_CODES[best["AVALC"]]):
                best = r
            if r["AVALC"] == "PD":
                break
        last = recs[-1]
        for code, src, avisit, avisitn in (("BESRSPI", best or last, "OVERALL", 99.0),
                                           ("INVET", last, "END OF INDUCTION", 98.0)):
            rec = dict(src)
            label, pnum = _RS_PARAMS[code]
            rec.update({"PARAMCD": code, "PARAM": label, "PARAMN": pnum, "AVISIT": avisit,
                        "AVISITN": avisitn, "SRCSEQ": None})
            if src is not best and code == "BESRSPI":
                rec.update({"AVALC": "NE", "AVAL": _RS_CODES["NE"]})
            extra.append(rec)
    rows.extend(extra)
    rows.sort(key=lambda r: (r["USUBJID"], r["PARAMN"], r["AVISITN"]))


def _generate_adrs_rows(adsl: DatasetTable, seed: int) -> list[dict[str, Any]]:
    rng = _rng(seed, "ADRS")
    rows: list[dict[str, Any]] = []
    for srow in _treated(adsl):
        state = rng.choice(("PR", "SD", "SD", "CR", "PD"))
        seq = 0
        for avisit, avisitn, day in _RS_VISITS:
            adt = _on_day(srow["TRTSDT"], day + rng.randint(-3, 3))
            seq += 1
            if state != "PD":
                state = rng.choices((state, "PR", "CR", "SD", "PD"), weights=(6, 2, 1, 1, 2))[0]
            rec = _subject(srow)
            rec.update({
                "PARAMCD": "OVRINV", "PARAM": _RS_PARAMS["OVRINV"][0], "PARAMN": 1,
                "PARCAT1": "TUMOR RESPONSE", "AVISIT": avisit, "AVISITN": avisitn, "ADT": adt,
                "ADY": study_day(adt, srow["TRTSDT"]), "AVALC": state, "AVAL": _RS_CODES[state],
                "ANL01FL": "Y", "ONTRTFL": _ontrt(srow, adt, window=60), "RSEVAL": "INVESTIGATOR",
                "SRCDOM": "RS", "SRCSEQ": seq,
            })
            rows.append(rec)
    _derive_adrs(rows)
    return rows


def generate_synthetic_adrs(adsl: DatasetTable, *, seed: int = 20260501) -> DatasetTable:
    """Tumor response (BDS, categorical AVALC): OVRINV per visit, derived BESRSPI and INVET."""
    return _table("ADRS", _generate_adrs_rows(adsl, seed), seed)


_MONTH = 30.4375
_YEAR = 365.25


def generate_synthetic_adtte(adsl: DatasetTable, *, seed: int = 20260501) -> DatasetTable:
    """Time to event (BDS-TTE, months): OS from ADSL deaths, PFS from ADRS progression (same seed)."""
    adrs = _generate_adrs_rows(adsl, seed)
    first_pd: dict[str, str] = {}
    last_assess: dict[str, str] = {}
    for r in sorted((r for r in adrs if r["PARAMCD"] == "OVRINV"), key=lambda r: r["ADT"]):
        last_assess[r["USUBJID"]] = r["ADT"]
        if r["AVALC"] == "PD":
            first_pd.setdefault(r["USUBJID"], r["ADT"])
    rows: list[dict[str, Any]] = []
    for srow in adsl.rows:
        start = srow["RANDDT"]
        alive_dt = _iso(_d(srow.get("TRTEDT")) + dt.timedelta(days=28)) if srow.get("TRTEDT") else \
            _iso(_d(start) + dt.timedelta(days=30))
        death = srow.get("DTHDT") if srow.get("DTHFL") == "Y" else None
        os_event = death is not None
        pfs_candidates = [(d, desc) for d, desc in ((first_pd.get(srow["USUBJID"]), "DISEASE PROGRESSION"),
                                                    (death, "DEATH")) if d]
        if pfs_candidates:
            pfs_dt, pfs_desc = min(pfs_candidates)
            pfs_cnsr, pfs_cdesc = 0, None
        else:
            pfs_dt = last_assess.get(srow["USUBJID"], start)
            pfs_desc = "LAST TUMOR ASSESSMENT" if srow["USUBJID"] in last_assess else "RANDOMIZATION"
            pfs_cnsr, pfs_cdesc = 1, pfs_desc
        for code, label, pnum, adt, cnsr, desc, cdesc, src in (
            ("OS", "Overall Survival (Months)", 1, death or alive_dt, 0 if os_event else 1,
             "DEATH" if os_event else "LAST KNOWN ALIVE", None if os_event else "LAST KNOWN ALIVE DATE", "ADSL"),
            ("PFS", "Progression Free Survival (Months)", 2, pfs_dt, pfs_cnsr, pfs_desc, pfs_cdesc, "ADRS"),
        ):
            rec = _subject(srow)
            rec.update({
                "PARAMCD": code, "PARAM": label, "PARAMN": pnum, "PARCAT1": "EFFICACY",
                "AVAL": (study_day(adt, start) or 1) / _MONTH, "AVALU": "MONTHS", "CNSR": cnsr,
                "EVNTDESC": desc, "CNSDTDSC": cdesc, "STARTDT": start, "ADT": adt,
                "SRCDOM": src, "SRCSEQ": None,
            })
            rows.append(rec)
    return _table("ADTTE", rows, seed)


def generate_synthetic_adaette(adsl: DatasetTable, *, seed: int = 20260501) -> DatasetTable:
    """AE time to event (BDS-TTE, years): time to first grade 3+ TEAE, reporting period, AE count.

    Built from :func:`~diff_workbench.fixtures.generate_synthetic_adae` with the same seed, so it
    is consistent with the study's ADAE.
    """
    adae = generate_synthetic_adae(adsl, seed=seed)
    teae: dict[str, list[dict[str, Any]]] = {}
    for r in adae.rows:
        if r["TRTEMFL"] == "Y":
            teae.setdefault(r["USUBJID"], []).append(r)
    rows: list[dict[str, Any]] = []
    for srow in _treated(adsl):
        start = srow["TRTSDT"]
        end = _iso(_d(srow["TRTEDT"]) + dt.timedelta(days=30))
        events = teae.get(srow["USUBJID"], [])
        severe = sorted(r["ASTDT"] for r in events if int(r["AETOXGR"]) >= 3)
        tte_dt, cnsr = (severe[0], 0) if severe else (end, 1)
        for code, label, pnum, adt, c, desc, cdesc, aval, unit in (
            ("AETTE1", "Time to First Grade 3+ TEAE (Years)", 1, tte_dt, cnsr,
             "GRADE 3+ TEAE" if cnsr == 0 else "END OF AE REPORTING PERIOD",
             None if cnsr == 0 else "END OF AE REPORTING PERIOD", None, "YEARS"),
            ("AEREPTTE", "AE Reporting Period (Years)", 2, end, 0, "END OF AE REPORTING PERIOD", None, None, "YEARS"),
            ("AETOT1", "Number of TEAEs", 3, None, None, None, None, float(len(events)), "EVENTS"),
        ):
            rec = _subject(srow)
            rec.update({
                "PARAMCD": code, "PARAM": label, "PARAMN": pnum, "PARCAT1": "SAFETY",
                "AVAL": aval if aval is not None else study_day(adt, start) / _YEAR, "AVALU": unit,
                "CNSR": c, "EVNTDESC": desc, "CNSDTDSC": cdesc, "STARTDT": start if adt else None,
                "ADT": adt, "SRCDOM": "ADAE", "SRCSEQ": None,
            })
            rows.append(rec)
    return _table("ADAETTE", rows, seed)


_DAILY_DOSE = {"ARM A": 100.0, "ARM B": 0.0, "ARM C": 150.0}
_EX_OVERALL = (("TDOSE", "Total Dose Administered (mg)", "mg", 1), ("DURD", "Duration of Exposure (days)", "days", 2),
               ("AVDDSE", "Average Daily Dose (mg/day)", "mg/day", 3), ("NCYCLE", "Number of Cycles Started", "cycles", 4))


def _derive_adex(rows: list[dict[str, Any]]) -> None:
    """Rebuild the OVERALL exposure parameters from the per-cycle DOSE records."""
    cycles = [r for r in rows if r["PARCAT1"] == "BY CYCLE"]
    overall = {(r["USUBJID"], r["PARAMCD"]): r for r in rows if r["PARCAT1"] == "OVERALL"}
    by_subj: dict[str, list[dict[str, Any]]] = {}
    for r in cycles:
        by_subj.setdefault(r["USUBJID"], []).append(r)
    for subj, recs in by_subj.items():
        tdose = math.fsum(r["AVAL"] for r in recs)
        durd = overall[(subj, "DURD")]["AVAL"]
        overall[(subj, "TDOSE")]["AVAL"] = tdose
        overall[(subj, "AVDDSE")]["AVAL"] = tdose / durd if durd else None
        overall[(subj, "NCYCLE")]["AVAL"] = float(len(recs))


def generate_synthetic_adex(adsl: DatasetTable, *, seed: int = 20260501) -> DatasetTable:
    """Exposure (BDS): per-cycle DOSE records and OVERALL TDOSE / DURD / AVDDSE / NCYCLE.

    Key: USUBJID + PARCAT1 + PARAMCD + AVISIT (AVISIT is null on OVERALL records).
    """
    rng = _rng(seed, "ADEX")
    rows: list[dict[str, Any]] = []
    for srow in _treated(adsl):
        start, end = _d(srow["TRTSDT"]), _d(srow["TRTEDT"])
        daily = _DAILY_DOSE.get(srow["ACTARMCD"], 0.0)
        parcat2 = "Placebo" if daily == 0 else "Drug A"
        seq = 0
        k = 0
        while True:
            c_start = start + dt.timedelta(days=28 * k)
            if c_start > end:
                break
            c_end = min(c_start + dt.timedelta(days=27), end)
            k += 1
            length = (c_end - c_start).days + 1
            holds = min(rng.randint(0, 2), length - 1) if k > 1 else 0  # dose holds, never a whole cycle
            days_on = length - holds
            seq += 1
            rec = _subject(srow)
            rec.update({
                "PARAMCD": "DOSE", "PARAM": "Dose Administered per Cycle (mg)", "PARAMN": 5,
                "PARCAT1": "BY CYCLE", "PARCAT2": parcat2, "AVISIT": f"CYCLE {k}", "AVISITN": float(k),
                "ASTDT": c_start.isoformat(), "AENDT": c_end.isoformat(),
                "ASTDY": study_day(c_start.isoformat(), srow["TRTSDT"]),
                "AENDY": study_day(c_end.isoformat(), srow["TRTSDT"]),
                "AVAL": daily * days_on, "AVALU": "mg", "ANL01FL": "Y", "SRCDOM": "EX", "SRCSEQ": seq,
            })
            rows.append(rec)
        for code, label, unit, pnum in _EX_OVERALL:
            rec = _subject(srow)
            rec.update({
                "PARAMCD": code, "PARAM": label, "PARAMN": pnum, "PARCAT1": "OVERALL", "PARCAT2": parcat2,
                "AVISIT": None, "AVISITN": None, "ASTDT": srow["TRTSDT"], "AENDT": srow["TRTEDT"],
                "ASTDY": 1, "AENDY": study_day(srow["TRTEDT"], srow["TRTSDT"]),
                "AVAL": float((end - start).days + 1) if code == "DURD" else None,
                "AVALU": unit, "ANL01FL": "Y", "SRCDOM": "EX", "SRCSEQ": None,
            })
            rows.append(rec)
    _derive_adex(rows)
    rows.sort(key=lambda r: (r["USUBJID"], r["PARAMN"], r["AVISITN"] or 0))
    return _table("ADEX", rows, seed)


_PC_TIMES = (("PRE-DOSE", 0.0), ("0.5H", 0.5), ("1H", 1.0), ("2H", 2.0), ("4H", 4.0), ("8H", 8.0), ("24H", 24.0))
_PC_VISITS = (("DAY 1", 1.0, 1), ("WEEK 4", 4.0, 29))
_LLOQ = 0.5


def _pc_conc(t: float, dose: float, ka: float, ke: float, vol: float, steady: bool) -> float:
    single = dose * ka / (vol * (ka - ke)) * (math.exp(-ke * t) - math.exp(-ka * t)) * 1000.0
    if not steady:
        return single
    acc_e = 1.0 / (1.0 - math.exp(-ke * 24.0))
    acc_a = 1.0 / (1.0 - math.exp(-ka * 24.0))
    return dose * ka / (vol * (ka - ke)) * (math.exp(-ke * t) * acc_e - math.exp(-ka * t) * acc_a) * 1000.0


def _pk_subjects(adsl: DatasetTable) -> list[dict[str, Any]]:
    return [r for r in _treated(adsl) if _DAILY_DOSE.get(r["ACTARMCD"], 0.0) > 0]


def generate_synthetic_adpc(adsl: DatasetTable, *, seed: int = 20260501) -> DatasetTable:
    """PK concentrations (BDS): one-compartment oral profiles on DAY 1 and at steady state (WEEK 4).

    Active-arm subjects only; samples below LLOQ (0.5 ng/mL) have AVAL missing and AVALC 'BLQ'.
    Key: USUBJID + PARAMCD + AVISIT + ATPT.
    """
    rng = _rng(seed, "ADPC")
    rows: list[dict[str, Any]] = []
    for srow in _pk_subjects(adsl):
        dose = _DAILY_DOSE[srow["ACTARMCD"]]
        ka, ke, vol = rng.uniform(0.8, 1.6), rng.uniform(0.08, 0.15), rng.uniform(40.0, 80.0)
        seq = 0
        for avisit, avisitn, day in _PC_VISITS:
            vdate = _on_day(srow["TRTSDT"], day)
            for atpt, nominal in _PC_TIMES:
                seq += 1
                actual = -0.25 if nominal == 0 else nominal * rng.uniform(0.95, 1.05)
                t_eval = 24.0 if (nominal == 0 and avisit != "DAY 1") else max(actual, 0.0)
                conc = 0.0 if (nominal == 0 and avisit == "DAY 1") else \
                    _pc_conc(t_eval, dose, ka, ke, vol, avisit != "DAY 1") * math.exp(rng.gauss(0, 0.1))
                blq = conc < _LLOQ
                stamp = dt.datetime.fromisoformat(vdate + "T08:00:00") + dt.timedelta(hours=actual)
                rec = _subject(srow)
                rec.update({
                    "PARAMCD": "DRUGX", "PARAM": "Drug X Plasma Concentration (ng/mL)", "PARAMN": 1,
                    "PARCAT1": "PLASMA", "AVISIT": avisit, "AVISITN": avisitn, "ATPT": atpt, "ATPTN": nominal,
                    "NRELTM": nominal, "ARELTM": actual, "RELTMU": "h",
                    "ADTM": stamp.strftime("%Y-%m-%dT%H:%M:%S"),
                    "ADY": study_day(stamp.date().isoformat(), srow["TRTSDT"]),  # 24H falls on the next day
                    "AVAL": None if blq else round_half_away(conc, 3), "AVALC": "BLQ" if blq else None,
                    "AVALU": "ng/mL", "LLOQ": _LLOQ, "ANL01FL": "Y", "SRCDOM": "PC", "SRCSEQ": seq,
                })
                rows.append(rec)
    return _table("ADPC", rows, seed)


_PP_PARAMS = (("CMAX", "Max Concentration (ng/mL)", "ng/mL", 1), ("TMAX", "Time of Max Concentration (h)", "h", 2),
              ("AUCLST", "AUC to Last Nonzero Conc (h*ng/mL)", "h*ng/mL", 3),
              ("TLST", "Time of Last Nonzero Conc (h)", "h", 4), ("CLST", "Last Nonzero Conc (ng/mL)", "ng/mL", 5))


def _pp_from_pc(profile: list[dict[str, Any]]) -> dict[str, float]:
    pts = sorted(((r["ARELTM"], r["AVAL"] or 0.0) for r in profile), key=lambda p: p[0])
    pts = [(max(t, 0.0), c) for t, c in pts]
    cmax_t, cmax = max(pts, key=lambda p: (p[1], -p[0]))
    measurable = [p for p in pts if p[1] > 0]
    tlst, clst = measurable[-1] if measurable else (0.0, 0.0)
    auc = 0.0
    for (t0, c0), (t1, c1) in zip(pts, pts[1:]):
        if t1 > tlst:
            break
        auc += (t1 - t0) * (c0 + c1) / 2.0
    return {"CMAX": cmax, "TMAX": cmax_t, "AUCLST": auc, "TLST": tlst, "CLST": clst}


def generate_synthetic_adpp(adsl: DatasetTable, *, seed: int = 20260501) -> DatasetTable:
    """PK parameters (BDS): non-compartmental CMAX/TMAX/AUCLST/TLST/CLST derived from :func:`generate_synthetic_adpc`."""
    adpc = generate_synthetic_adpc(adsl, seed=seed)
    profiles: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in adpc.rows:
        profiles.setdefault((r["USUBJID"], r["AVISIT"]), []).append(r)
    subj_rows = {r["USUBJID"]: r for r in adsl.rows}
    rows: list[dict[str, Any]] = []
    for (usubjid, avisit), profile in profiles.items():
        srow = subj_rows[usubjid]
        values = _pp_from_pc(profile)
        first = profile[0]
        for code, label, unit, pnum in _PP_PARAMS:
            rec = _subject(srow)
            rec.update({
                "PARAMCD": code, "PARAM": label, "PARAMN": pnum, "PARCAT1": "DRUG X",
                "AVISIT": avisit, "AVISITN": first["AVISITN"], "ADT": first["ADTM"][:10], "ADY": first["ADY"],
                "AVAL": values[code], "AVALU": unit, "ANL01FL": "Y", "PPSPEC": "PLASMA",
                "SRCDOM": "ADPC", "SRCSEQ": None,
            })
            rows.append(rec)
    rows.sort(key=lambda r: (r["USUBJID"], r["AVISITN"], r["PARAMN"]))
    return _table("ADPP", rows, seed)


# ---------------------------------------------------------------------------
# OCCDS (events / interventions)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _OccSpec:
    name: str
    prefix: str
    catalog: tuple[dict[str, Any], ...]
    start_days: tuple[int, int]  # study-day range of ASTDT relative to TRTSDT
    duration: tuple[int, int] | None  # days; None = no end date
    ongoing_rate: float = 0.0
    n_range: tuple[int, int] = (0, 3)
    flags: tuple[str, ...] = ("ONTRTFL",)


_CM_CATALOG = (
    {"CMTRT": "Paracetamol 500mg", "CMDECOD": "PARACETAMOL", "ATC2": "ANALGESICS", "CMINDC": "PAIN",
     "CMDOSE": 500.0, "CMDOSU": "mg", "CMROUTE": "ORAL"},
    {"CMTRT": "Ibuprofen", "CMDECOD": "IBUPROFEN", "ATC2": "ANTIINFLAMMATORY PRODUCTS", "CMINDC": "ARTHRALGIA",
     "CMDOSE": 400.0, "CMDOSU": "mg", "CMROUTE": "ORAL"},
    {"CMTRT": "Omeprazole", "CMDECOD": "OMEPRAZOLE", "ATC2": "DRUGS FOR ACID RELATED DISORDERS", "CMINDC": "GERD",
     "CMDOSE": 20.0, "CMDOSU": "mg", "CMROUTE": "ORAL"},
    {"CMTRT": "Amoxicillin", "CMDECOD": "AMOXICILLIN", "ATC2": "ANTIBACTERIALS FOR SYSTEMIC USE",
     "CMINDC": "PNEUMONIA", "CMDOSE": 875.0, "CMDOSU": "mg", "CMROUTE": "ORAL"},
    {"CMTRT": "Ondansetron", "CMDECOD": "ONDANSETRON", "ATC2": "ANTIEMETICS AND ANTINAUSEANTS",
     "CMINDC": "NAUSEA", "CMDOSE": 8.0, "CMDOSU": "mg", "CMROUTE": "ORAL"},
)
_MH_CATALOG = (
    {"MHTERM": "High blood pressure", "MHDECOD": "HYPERTENSION", "MHBODSYS": "VASCULAR DISORDERS"},
    {"MHTERM": "Type 2 diabetes", "MHDECOD": "TYPE 2 DIABETES MELLITUS", "MHBODSYS": "METABOLISM AND NUTRITION DISORDERS"},
    {"MHTERM": "Asthma", "MHDECOD": "ASTHMA", "MHBODSYS": "RESPIRATORY, THORACIC AND MEDIASTINAL DISORDERS"},
    {"MHTERM": "Appendix removed", "MHDECOD": "APPENDICECTOMY", "MHBODSYS": "SURGICAL AND MEDICAL PROCEDURES"},
    {"MHTERM": "Migraine", "MHDECOD": "MIGRAINE", "MHBODSYS": "NERVOUS SYSTEM DISORDERS"},
)
_DV_CATALOG = (
    {"DVTERM": "Visit outside protocol window", "DVDECOD": "VISIT WINDOW", "DVCAT": "MINOR", "DVSCAT": "VISIT SCHEDULE"},
    {"DVTERM": "Missed study drug doses", "DVDECOD": "STUDY MEDICATION", "DVCAT": "MINOR", "DVSCAT": "COMPLIANCE"},
    {"DVTERM": "Eligibility criterion not met", "DVDECOD": "INCLUSION/EXCLUSION CRITERIA", "DVCAT": "MAJOR",
     "DVSCAT": "ELIGIBILITY"},
    {"DVTERM": "Prohibited medication taken", "DVDECOD": "PROHIBITED MEDICATION", "DVCAT": "MAJOR",
     "DVSCAT": "CONCOMITANT MEDICATION"},
)
_PR_CATALOG = (
    {"PRTRT": "CT scan chest", "PRDECOD": "COMPUTERISED TOMOGRAM THORAX", "PRCAT": "IMAGING", "PRINDC": "TUMOR ASSESSMENT",
     "PRLOC": "CHEST"},
    {"PRTRT": "Blood transfusion", "PRDECOD": "TRANSFUSION", "PRCAT": "THERAPEUTIC", "PRINDC": "ANAEMIA", "PRLOC": None},
    {"PRTRT": "Colonoscopy", "PRDECOD": "COLONOSCOPY", "PRCAT": "DIAGNOSTIC", "PRINDC": "SCREENING", "PRLOC": "COLON"},
    {"PRTRT": "Port placement", "PRDECOD": "CENTRAL VENOUS CATHETERISATION", "PRCAT": "THERAPEUTIC",
     "PRINDC": "VASCULAR ACCESS", "PRLOC": "CHEST"},
)
_HO_CATALOG = (
    {"HOTERM": "Hospital admission", "HODECOD": "HOSPITAL"},
    {"HOTERM": "ICU stay", "HODECOD": "INTENSIVE CARE UNIT"},
    {"HOTERM": "Emergency room visit", "HODECOD": "EMERGENCY ROOM"},
)
_CE_CATALOG = (
    {"CETERM": "Fever", "CEDECOD": "PYREXIA", "CECAT": "INFUSION RELATED SYMPTOMS",
     "CEBODSYS": "GENERAL DISORDERS AND ADMINISTRATION SITE CONDITIONS", "CESEV": "MILD"},
    {"CETERM": "Chills", "CEDECOD": "CHILLS", "CECAT": "INFUSION RELATED SYMPTOMS",
     "CEBODSYS": "GENERAL DISORDERS AND ADMINISTRATION SITE CONDITIONS", "CESEV": "MODERATE"},
    {"CETERM": "Flushing", "CEDECOD": "FLUSHING", "CECAT": "INFUSION RELATED SYMPTOMS", "CEBODSYS": "VASCULAR DISORDERS",
     "CESEV": "MILD"},
)

_OCC_SPECS: dict[str, _OccSpec] = {
    "ADCM": _OccSpec("ADCM", "CM", _CM_CATALOG, (-60, 150), (3, 40), 0.2, (1, 4), ("ONTRTFL", "PREFL", "FUPFL")),
    "ADMH": _OccSpec("ADMH", "MH", _MH_CATALOG, (-3650, -30), (30, 900), 0.5, (1, 3), ()),
    "ADDV": _OccSpec("ADDV", "DV", _DV_CATALOG, (1, 150), (0, 0), 0.0, (0, 2), ("ONTRTFL",)),
    "ADPR": _OccSpec("ADPR", "PR", _PR_CATALOG, (-30, 150), (0, 1), 0.0, (0, 2), ("ONTRTFL", "PREFL")),
    "ADHO": _OccSpec("ADHO", "HO", _HO_CATALOG, (10, 160), (1, 14), 0.0, (0, 2), ("ONTRTFL",)),
    "ADCE": _OccSpec("ADCE", "CE", _CE_CATALOG, (1, 60), (0, 3), 0.0, (0, 3), ("ONTRTFL",)),
}


def _occ_record(spec: _OccSpec, srow: Mapping[str, Any], entry: Mapping[str, Any], seq: int,
                astdt: str, aendt: str | None) -> dict[str, Any]:
    ref = srow.get("TRTSDT")
    rec = _subject(srow)
    rec.update(entry)
    rec.update({
        f"{spec.prefix}SEQ": seq, "ASTDT": astdt, "AENDT": aendt,
        "ASTDY": study_day(astdt, ref), "AENDY": study_day(aendt, ref), "ANL01FL": "Y",
    })
    if "ASTDTF" in COLUMNS[spec.name]:
        rec["ASTDTF"] = None
    if "AENDTF" in COLUMNS[spec.name]:
        rec["AENDTF"] = None
    start, end = _d(srow.get("TRTSDT")), _d(srow.get("TRTEDT"))
    day = _d(astdt)
    if "ONTRTFL" in spec.flags:
        rec["ONTRTFL"] = _ontrt(srow, astdt)
    if "PREFL" in spec.flags:
        rec["PREFL"] = "Y" if start is not None and day < start else None
    if "FUPFL" in spec.flags:
        rec["FUPFL"] = "Y" if end is not None and day > end + dt.timedelta(days=30) else None
    if spec.name == "ADCM":
        rec["CMCAT"] = "GENERAL CONCOMITANT MEDICATION"
    elif spec.name == "ADMH":
        rec.update({"MHCAT": "GENERAL MEDICAL HISTORY", "MHPRESP": None, "MHOCCUR": None,
                    "MHENRTPT": "ONGOING" if aendt is None else "BEFORE"})
    if "EPOCH" in COLUMNS[spec.name]:
        rec["EPOCH"] = "TREATMENT" if rec.get("ONTRTFL") == "Y" else "FOLLOW-UP"
    if spec.name == "ADDV":
        rec["DVREFID"] = f"DV-{srow['SUBJID']}-{seq:02d}"
    elif spec.name == "ADHO":
        rec["ADURN"] = float((_d(aendt) - day).days + 1) if aendt else None
        rec["ADURU"] = "DAYS"
    return rec


def _derive_occ(spec: _OccSpec, rows: list[dict[str, Any]]) -> None:
    if "AOCCFL" not in COLUMNS[spec.name]:
        return
    seen: set[str] = set()
    for r in sorted(rows, key=lambda r: (r["USUBJID"], r["ASTDT"], r[f"{spec.prefix}SEQ"])):
        r["AOCCFL"] = None if r["USUBJID"] in seen else "Y"
        seen.add(r["USUBJID"])


def _generate_occ(name: str, adsl: DatasetTable, seed: int) -> DatasetTable:
    spec = _OCC_SPECS[name]
    rng = _rng(seed, name)
    rows: list[dict[str, Any]] = []
    treated_idx = 0
    for srow in adsl.rows:
        treated = bool(srow.get("TRTSDT"))
        if not treated and spec.name != "ADMH":
            continue
        ref = srow.get("TRTSDT") or srow["RANDDT"]
        lo, hi = spec.n_range
        if treated:
            treated_idx += 1
            lo = max(lo, 1) if treated_idx <= 6 else lo  # scenario subjects always have records
        n = rng.randint(lo, hi)
        events = []
        for _ in range(n):
            entry = spec.catalog[rng.randrange(len(spec.catalog))]
            day = rng.randint(*spec.start_days)
            astdt = _on_day(ref, day if day != 0 else 1)
            if spec.duration is None or rng.random() < spec.ongoing_rate:
                aendt = None
            else:
                aendt = _iso(_d(astdt) + dt.timedelta(days=rng.randint(*spec.duration)))
            events.append((astdt, entry, aendt))
        events.sort(key=lambda e: e[0])
        for seq, (astdt, entry, aendt) in enumerate(events, start=1):
            rows.append(_occ_record(spec, srow, entry, seq, astdt, aendt))
    _derive_occ(spec, rows)
    return _table(name, rows, seed)


def generate_synthetic_adcm(adsl: DatasetTable, *, seed: int = 20260501) -> DatasetTable:
    """Concomitant medications (OCCDS): prior / on-treatment / follow-up flags. Key: USUBJID + CMSEQ."""
    return _generate_occ("ADCM", adsl, seed)


def generate_synthetic_admh(adsl: DatasetTable, *, seed: int = 20260501) -> DatasetTable:
    """Medical history (OCCDS): pre-study conditions, ongoing or ended. Key: USUBJID + MHSEQ."""
    return _generate_occ("ADMH", adsl, seed)


def generate_synthetic_addv(adsl: DatasetTable, *, seed: int = 20260501) -> DatasetTable:
    """Protocol deviations (OCCDS): major / minor deviations. Key: USUBJID + DVSEQ."""
    return _generate_occ("ADDV", adsl, seed)


def generate_synthetic_adpr(adsl: DatasetTable, *, seed: int = 20260501) -> DatasetTable:
    """Procedures (OCCDS): imaging, diagnostic and therapeutic procedures. Key: USUBJID + PRSEQ."""
    return _generate_occ("ADPR", adsl, seed)


def generate_synthetic_adho(adsl: DatasetTable, *, seed: int = 20260501) -> DatasetTable:
    """Healthcare encounters (OCCDS): hospital / ICU / ER stays with durations. Key: USUBJID + HOSEQ."""
    return _generate_occ("ADHO", adsl, seed)


def generate_synthetic_adce(adsl: DatasetTable, *, seed: int = 20260501) -> DatasetTable:
    """Clinical events (OCCDS): infusion-related symptoms. Key: USUBJID + CESEQ."""
    return _generate_occ("ADCE", adsl, seed)


# ---------------------------------------------------------------------------
# Scenarios
# ---------------------------------------------------------------------------

_DRIFT = 0.0166667 * 60.0  # unit round trip with a 6-significant-digit factor (~2e-6 relative)

_BDS_TOLERANCES = {
    "AVAL": ColumnTolerance(rel_tol=1e-5),
    "BASE": ColumnTolerance(rel_tol=1e-5),
    "CHG": ColumnTolerance(rel_tol=1e-5),
    "PCHG": ColumnTolerance(abs_tol=1e-4),
}

#: QC tolerance profile per domain: absorbs exactly the expected noise of its scenario.
DOMAIN_TOLERANCES: dict[str, dict[str, ColumnTolerance]] = {
    "ADLB": dict(ADLB_QC_TOLERANCES),
    "ADVS": dict(_BDS_TOLERANCES),
    "ADEG": dict(_BDS_TOLERANCES),
    "ADTR": dict(_BDS_TOLERANCES),
    "ADQS": {"PCHG": ColumnTolerance(abs_tol=1e-4)},
    "ADRS": {},
    "ADEX": {"AVAL": ColumnTolerance(abs_tol=0.01)},
    "ADTTE": {"AVAL": ColumnTolerance(rel_tol=1e-4)},
    "ADAETTE": {"AVAL": ColumnTolerance(rel_tol=1e-3)},
    "ADPC": {"AVAL": ColumnTolerance(rel_tol=1e-5), "ARELTM": ColumnTolerance(abs_tol=1e-3)},
    "ADPP": {"AVAL": ColumnTolerance(rel_tol=1e-5)},
    **{name: {} for name in ("ADCM", "ADMH", "ADDV", "ADPR", "ADHO", "ADCE")},
}


@dataclass
class DomainScenario:
    """A baseline/candidate pair with its independently computed expected diff outcome."""

    dataset: str
    baseline: DatasetTable
    candidate: DatasetTable
    key_columns: tuple[str, ...]
    tolerances: dict[str, ColumnTolerance]
    expected_cells: set[tuple[str, str]] = field(default_factory=set)
    expected_added: list[str] = field(default_factory=list)
    expected_removed: list[str] = field(default_factory=list)
    expected_rule_failures: set[str] = field(default_factory=set)
    mutations: list[str] = field(default_factory=list)

    def expected_summary(self) -> dict[str, Any]:
        return {
            "cells": sorted(self.expected_cells),
            "added": list(self.expected_added),
            "removed": list(self.expected_removed),
            "rule_failures": sorted(self.expected_rule_failures),
            "mutations": list(self.mutations),
        }


def _pick(rows: Sequence[dict[str, Any]], **match: Any) -> dict[str, Any] | None:
    for r in rows:
        if all(r.get(k) == v for k, v in match.items()):
            return r
    return None


def _same(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return isinstance(a, bool) == isinstance(b, bool) and a == b


def _oracle(scn: DomainScenario, base: DatasetTable, truth: DatasetTable) -> None:
    """Expected diff = plain comparison of baseline vs the genuinely-mutated candidate."""
    from .diff_engine import _index_by_key  # key rendering only; comparison below is independent

    b_idx, _, _ = _index_by_key(base, scn.key_columns)
    t_idx, _, _ = _index_by_key(truth, scn.key_columns)
    scn.expected_removed = sorted(set(b_idx) - set(t_idx))
    scn.expected_added = sorted(set(t_idx) - set(b_idx))
    scn.expected_cells = {
        (k, col)
        for k in set(b_idx) & set(t_idx)
        for col in base.columns
        if not _same(b_idx[k].get(col), t_idx[k].get(col))
    }


def _bds_scenario(
    name: str,
    adsl: DatasetTable,
    seed: int,
    *,
    generate: Callable[..., DatasetTable],
    rederive: Callable[[list[dict[str, Any]]], None],
    key: tuple[str, ...],
    value_param: str,
    value_delta: float,
    noise_param: str | None,
    drop_param: str,
    post_visits: Sequence[str],
    pchg_round: bool = True,
    chg_rule: tuple[str, ...] = ("BDS-CHG", "BDS-PCHG"),
) -> DomainScenario:
    base = generate(adsl, seed=seed)
    cand = base.copy()
    rows = cand.rows
    t = [r["USUBJID"] for r in _treated(adsl)]
    scn = DomainScenario(name, base, cand, key, dict(DOMAIN_TOLERANCES[name]))

    if len(t) > 1 and (r := _pick(rows, USUBJID=t[1], PARAMCD=value_param, AVISIT=post_visits[0])):
        r["AVAL"] = r["AVAL"] + value_delta
        rederive(rows)
        scn.mutations.append(f"G1 value error: {t[1]} {value_param} {post_visits[0]} AVAL {value_delta:+g}")
    if len(t) > 2 and (r := _pick(rows, USUBJID=t[2], PARAMCD=drop_param, AVISIT=post_visits[-1])):
        rows.remove(r)
        rederive(rows)
        scn.mutations.append(f"G2 dropped record: {t[2]} {drop_param} {post_visits[-1]}")
    if len(t) > 3 and (r := _pick(rows, USUBJID=t[3], PARAMCD=value_param, AVISIT=post_visits[1])):
        r["AVISIT"] = "UNSCHEDULED"
        r["AVISITN"] = r["AVISITN"] + 0.1
        rederive(rows)
        scn.mutations.append(f"G3 re-windowed: {t[3]} {value_param} {post_visits[1]} -> UNSCHEDULED")
    if len(t) > 4 and (r := _pick(rows, USUBJID=t[4], PARAMCD=value_param, AVISIT=post_visits[-1])):
        r["CHG"] = r["CHG"] + value_delta / 2
        scn.expected_rule_failures.update(chg_rule)
        scn.mutations.append(f"G4 CHG derived against a stale baseline: {t[4]} {value_param} {post_visits[-1]}")
    _oracle(scn, base, cand)

    if noise_param:
        # AVAL, BASE and CHG scale together (PCHG is scale-free), which keeps derivations
        # consistent without re-deriving - so a G4 error on the same parameter survives.
        for r in rows:
            if r["PARAMCD"] == noise_param:
                for col in ("AVAL", "BASE", "CHG"):
                    if r[col] is not None:
                        r[col] = r[col] * _DRIFT
        scn.mutations.append(f"N1 unit round trip on {noise_param} (relative ~2e-6)")
    if pchg_round:
        for r in rows:
            if r.get("PCHG") is not None:
                r["PCHG"] = round_half_away(r["PCHG"], 4)
        scn.mutations.append("N2 PCHG stored to 4 decimals")
    return scn


def _occ_scenario(name: str, adsl: DatasetTable, seed: int) -> DomainScenario:
    spec = _OCC_SPECS[name]
    seq = f"{spec.prefix}SEQ"
    decod = f"{spec.prefix}DECOD"
    base = _generate_occ(name, adsl, seed)
    cand = base.copy()
    rows = cand.rows
    t = [r["USUBJID"] for r in _treated(adsl)]
    scn = DomainScenario(name, base, cand, ("USUBJID", seq), dict(DOMAIN_TOLERANCES[name]))
    if len(t) > 1 and (r := _pick(rows, USUBJID=t[1], **{seq: 1})):
        alt = next(e for e in spec.catalog if e[decod] != r[decod])
        r.update({k: v for k, v in alt.items() if k != f"{spec.prefix}TERM" and k in r})
        scn.mutations.append(f"G1 recoded: {t[1]} {seq}=1 {decod} -> {alt[decod]}")
    if len(t) > 2:
        subj = [r for r in rows if r["USUBJID"] == t[2]]
        if subj:
            rows.remove(max(subj, key=lambda r: r[seq]))
            scn.mutations.append(f"G2 dropped record: last {seq} of {t[2]}")
    if len(t) > 3:
        srow = _pick(adsl.rows, USUBJID=t[3])
        nxt = max((r[seq] for r in rows if r["USUBJID"] == t[3]), default=0) + 1
        astdt = _on_day(srow["TRTSDT"], max(spec.start_days[0], min(spec.start_days[1], 20)))
        rows.append(_occ_record(spec, srow, spec.catalog[0], nxt, astdt, astdt))
        _derive_occ(spec, rows)
        scn.mutations.append(f"G3 added record: {t[3]} {seq}={nxt}")
    if len(t) > 4 and (r := _pick(rows, USUBJID=t[4], **{seq: 1})) and r["ASTDY"] is not None:
        r["ASTDY"] = r["ASTDY"] + 1
        scn.expected_rule_failures.add("OCC-ASTDY")
        scn.mutations.append(f"G4 ASTDY off by one: {t[4]} {seq}=1")
    _oracle(scn, base, cand)
    return scn


def _tte_scenario(name: str, adsl: DatasetTable, seed: int) -> DomainScenario:
    gen = generate_synthetic_adtte if name == "ADTTE" else generate_synthetic_adaette
    base = gen(adsl, seed=seed)
    cand = base.copy()
    rows = cand.rows
    t = [r["USUBJID"] for r in _treated(adsl)]
    time_params = ("OS", "PFS") if name == "ADTTE" else ("AETTE1", "AEREPTTE")
    unit = _MONTH if name == "ADTTE" else _YEAR
    noisy_unit = 30.44 if name == "ADTTE" else 365.0
    scn = DomainScenario(name, base, cand, ("USUBJID", "PARAMCD"), dict(DOMAIN_TOLERANCES[name]))
    if len(t) > 1 and (r := _pick(rows, USUBJID=t[1], PARAMCD=time_params[0])):
        flipped = 1 - r["CNSR"]
        r.update({"CNSR": flipped,
                  "EVNTDESC": "DEATH" if (flipped == 0 and name == "ADTTE") else
                  ("GRADE 3+ TEAE" if flipped == 0 else "CENSORED AT LAST CONTACT"),
                  "CNSDTDSC": None if flipped == 0 else "CENSORED AT LAST CONTACT"})
        scn.mutations.append(f"G1 censoring flipped: {t[1]} {time_params[0]}")
    if len(t) > 2 and (r := _pick(rows, USUBJID=t[2], PARAMCD=time_params[1])):
        rows.remove(r)
        scn.mutations.append(f"G2 dropped record: {t[2]} {time_params[1]}")
    if len(t) > 3 and (r := _pick(rows, USUBJID=t[3], PARAMCD=time_params[0])):
        r["AVAL"] = r["AVAL"] + (1.0 if name == "ADTTE" else 0.1)
        scn.expected_rule_failures.add(f"{name}-AVAL")
        scn.mutations.append(f"G4 AVAL inconsistent with ADT - STARTDT: {t[3]} {time_params[0]}")
    _oracle(scn, base, cand)
    for r in rows:
        if r["PARAMCD"] in time_params and r["AVAL"] is not None:
            r["AVAL"] = r["AVAL"] * unit / noisy_unit
    scn.mutations.append(f"N1 time unit {unit} vs {noisy_unit} days")
    return scn


def _adrs_scenario(adsl: DatasetTable, seed: int) -> DomainScenario:
    base = generate_synthetic_adrs(adsl, seed=seed)
    cand = base.copy()
    rows = cand.rows
    t = [r["USUBJID"] for r in _treated(adsl)]
    scn = DomainScenario("ADRS", base, cand, ("USUBJID", "PARAMCD", "AVISIT"), dict(DOMAIN_TOLERANCES["ADRS"]))
    if len(t) > 1 and (r := _pick(rows, USUBJID=t[1], PARAMCD="OVRINV", AVISIT="WEEK 8")):
        new = "SD" if r["AVALC"] == "PD" else "PD"
        r.update({"AVALC": new, "AVAL": _RS_CODES[new]})
        _derive_adrs(rows)
        scn.mutations.append(f"G1 response changed: {t[1]} OVRINV WEEK 8 -> {new}")
    if len(t) > 2 and (r := _pick(rows, USUBJID=t[2], PARAMCD="OVRINV", AVISIT="WEEK 24")):
        rows.remove(r)
        _derive_adrs(rows)
        scn.mutations.append(f"G2 dropped record: {t[2]} OVRINV WEEK 24")
    if len(t) > 3 and (r := _pick(rows, USUBJID=t[3], PARAMCD="OVRINV", AVISIT="WEEK 16")):
        r.update({"AVISIT": "UNSCHEDULED", "AVISITN": 16.1})
        _derive_adrs(rows)
        scn.mutations.append(f"G3 re-windowed: {t[3]} OVRINV WEEK 16 -> UNSCHEDULED")
    if len(t) > 4 and (r := _pick(rows, USUBJID=t[4], PARAMCD="OVRINV", AVISIT="WEEK 8")):
        r["AVAL"] = 9.0
        scn.expected_rule_failures.add("ADRS-AVAL")
        scn.mutations.append(f"G4 AVAL code inconsistent with AVALC: {t[4]} OVRINV WEEK 8")
    _oracle(scn, base, cand)
    return scn


def _adex_scenario(adsl: DatasetTable, seed: int) -> DomainScenario:
    base = generate_synthetic_adex(adsl, seed=seed)
    cand = base.copy()
    rows = cand.rows
    t = [r["USUBJID"] for r in _treated(adsl)]
    scn = DomainScenario("ADEX", base, cand, ("USUBJID", "PARCAT1", "PARAMCD", "AVISIT"),
                         dict(DOMAIN_TOLERANCES["ADEX"]))
    if len(t) > 1 and (r := _pick(rows, USUBJID=t[1], PARAMCD="DOSE", AVISIT="CYCLE 2")):
        r["AVAL"] += 500.0
        _derive_adex(rows)
        scn.mutations.append(f"G1 dose error: {t[1]} CYCLE 2 DOSE +500 mg")
    if len(t) > 2:
        cyc = [r for r in rows if r["USUBJID"] == t[2] and r["PARAMCD"] == "DOSE"]
        if len(cyc) > 1:
            rows.remove(max(cyc, key=lambda r: r["AVISITN"]))
            _derive_adex(rows)
            scn.mutations.append(f"G2 dropped record: last cycle of {t[2]}")
    if len(t) > 3 and (r := _pick(rows, USUBJID=t[3], PARAMCD="DOSE", AVISIT="CYCLE 2")):
        r.update({"AVISIT": "UNSCHEDULED", "AVISITN": 2.1})
        _derive_adex(rows)
        scn.mutations.append(f"G3 re-windowed: {t[3]} CYCLE 2 -> UNSCHEDULED")
    if len(t) > 4 and (r := _pick(rows, USUBJID=t[4], PARAMCD="TDOSE")):
        r["AVALU"] = "g"
        scn.expected_rule_failures.add("ADEX-UNIT")
        scn.mutations.append(f"G4 unit error: {t[4]} TDOSE AVALU g")
    _oracle(scn, base, cand)
    for r in rows:
        if r["PARAMCD"] == "AVDDSE" and r["AVAL"] is not None:
            r["AVAL"] = round_half_away(r["AVAL"], 2)
    scn.mutations.append("N1 AVDDSE stored to 2 decimals")
    return scn


def _adpc_scenario(adsl: DatasetTable, seed: int) -> DomainScenario:
    base = generate_synthetic_adpc(adsl, seed=seed)
    cand = base.copy()
    rows = cand.rows
    t = [r["USUBJID"] for r in _pk_subjects(adsl)]
    scn = DomainScenario("ADPC", base, cand, ("USUBJID", "PARAMCD", "AVISIT", "ATPT"),
                         dict(DOMAIN_TOLERANCES["ADPC"]))
    if len(t) > 1 and (r := _pick(rows, USUBJID=t[1], AVISIT="WEEK 4", ATPT="2H")):
        r["AVAL"] = r["AVAL"] * 10
        scn.mutations.append(f"G1 dilution error: {t[1]} WEEK 4 2H AVAL x10")
    if len(t) > 2 and (r := _pick(rows, USUBJID=t[2], AVISIT="DAY 1", ATPT="8H")):
        rows.remove(r)
        scn.mutations.append(f"G2 dropped sample: {t[2]} DAY 1 8H")
    if len(t) > 3 and (r := _pick(rows, USUBJID=t[3], AVISIT="DAY 1", ATPT="4H")):
        r.update({"ATPT": "6H", "ATPTN": 6.0, "NRELTM": 6.0})
        scn.expected_rule_failures.add("ADPC-ARELTM")
        scn.mutations.append(f"G3 nominal time relabelled: {t[3]} DAY 1 4H -> 6H (actual time ~4h)")
    if len(t) > 4 and (r := _pick(rows, USUBJID=t[4], AVISIT="DAY 1", ATPT="1H")) and r["AVAL"] is not None:
        r["AVALC"] = "BLQ"
        scn.expected_rule_failures.add("ADPC-BLQ")
        scn.mutations.append(f"G4 BLQ flag on a quantified sample: {t[4]} DAY 1 1H")
    _oracle(scn, base, cand)
    for r in rows:
        if r["AVAL"] is not None:
            r["AVAL"] = r["AVAL"] * _DRIFT
        r["ARELTM"] = round_half_away(r["ARELTM"], 3)
    scn.mutations.append("N1 concentration unit round trip (~2e-6); N2 ARELTM stored to 3 decimals")
    return scn


def _adpp_scenario(adsl: DatasetTable, seed: int) -> DomainScenario:
    base = generate_synthetic_adpp(adsl, seed=seed)
    cand = base.copy()
    rows = cand.rows
    t = [r["USUBJID"] for r in _pk_subjects(adsl)]
    scn = DomainScenario("ADPP", base, cand, ("USUBJID", "PARAMCD", "AVISIT"), dict(DOMAIN_TOLERANCES["ADPP"]))
    if len(t) > 1 and (r := _pick(rows, USUBJID=t[1], PARAMCD="CMAX", AVISIT="DAY 1")):
        r["AVAL"] = r["AVAL"] * 1.5
        scn.mutations.append(f"G1 transcription error: {t[1]} DAY 1 CMAX x1.5")
    if len(t) > 2 and (r := _pick(rows, USUBJID=t[2], PARAMCD="CLST", AVISIT="WEEK 4")):
        rows.remove(r)
        scn.mutations.append(f"G2 dropped record: {t[2]} WEEK 4 CLST")
    if len(t) > 3 and (r := _pick(rows, USUBJID=t[3], PARAMCD="AUCLST", AVISIT="DAY 1")):
        r.update({"AVISIT": "UNSCHEDULED", "AVISITN": 1.1})
        scn.mutations.append(f"G3 re-windowed: {t[3]} DAY 1 AUCLST -> UNSCHEDULED")
    if len(t) > 4 and (r := _pick(rows, USUBJID=t[4], PARAMCD="TMAX", AVISIT="DAY 1")):
        r["AVALU"] = "min"
        scn.expected_rule_failures.add("ADPP-UNIT")
        scn.mutations.append(f"G4 unit error: {t[4]} DAY 1 TMAX AVALU min")
    _oracle(scn, base, cand)
    for r in rows:
        if r["PARAMCD"] in ("CMAX", "AUCLST", "CLST") and r["AVAL"] is not None:
            r["AVAL"] = r["AVAL"] * _DRIFT
    scn.mutations.append("N1 concentration unit round trip on CMAX / AUCLST / CLST (~2e-6)")
    return scn


def _adlb_scenario(adsl: DatasetTable, seed: int) -> DomainScenario:
    base, cand = generate_adlb_diff_scenario(adsl, seed=seed)
    t = [r["USUBJID"] for r in _treated(adsl)]
    scn = DomainScenario("ADLB", base, cand, ("USUBJID", "PARAMCD", "AVISIT"), dict(DOMAIN_TOLERANCES["ADLB"]))
    if len(t) > 3:
        crp = f"{t[1]}|CRP|WEEK 2 DAY 15"
        scn.expected_cells = {(crp, c) for c in ("AVAL", "CHG", "PCHG", "ANRIND")}
        scn.expected_removed = sorted([f"{t[2]}|IGA|WEEK 5 DAY 36", f"{t[3]}|ALT|WEEK 3 DAY 22"])
        scn.expected_added = [f"{t[3]}|ALT|UNSCHEDULED"]
        scn.expected_rule_failures = {"ADLB-AVISIT"}
    scn.mutations = [
        "G1 CRP transcription error (+25)", "G2 dropped IGA record", "G3 ALT re-windowed to UNSCHEDULED",
        "N1 ALT unit round trip (~2e-6)", "N2 PCHG stored to 4 decimals",
    ]
    return scn


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DomainDefinition:
    name: str
    label: str
    source: str
    structure: str  # ADSL, OCCDS, BDS, BDS-TTE
    key_columns: tuple[str, ...]
    description: str
    generate: Callable[..., DatasetTable]
    scenario: Callable[[DatasetTable, int], DomainScenario] | None
    rule_packs: tuple[str, ...]

    @property
    def tolerances(self) -> dict[str, ColumnTolerance]:
        """QC tolerance profile (absorbs the expected noise of the domain scenario)."""
        return dict(DOMAIN_TOLERANCES.get(self.name, {}))


def _bds_def(name: str, *, generate: Callable[..., DatasetTable], rederive: Callable[[list[dict[str, Any]]], None],
             value_param: str, value_delta: float, noise_param: str | None, drop_param: str,
             post: Sequence[str], key: tuple[str, ...] = ("USUBJID", "PARAMCD", "AVISIT"),
             pchg_round: bool = True) -> Callable[[DatasetTable, int], DomainScenario]:
    def build(adsl: DatasetTable, seed: int) -> DomainScenario:
        return _bds_scenario(name, adsl, seed, generate=generate, rederive=rederive, key=key,
                             value_param=value_param, value_delta=value_delta, noise_param=noise_param,
                             drop_param=drop_param, post_visits=post, pchg_round=pchg_round)
    return build


def _adsl_generate(adsl: DatasetTable, *, seed: int = 20260501) -> DatasetTable:
    return adsl.copy()


def _adae_generate(adsl: DatasetTable, *, seed: int = 20260501) -> DatasetTable:
    return generate_synthetic_adae(adsl, seed=seed)


def _adlb_generate(adsl: DatasetTable, *, seed: int = 20260501) -> DatasetTable:
    return generate_synthetic_adlb(adsl, seed=seed)


_BDS_KEY = ("USUBJID", "PARAMCD", "AVISIT")

DOMAINS: dict[str, DomainDefinition] = {
    d.name: d for d in (
        DomainDefinition("ADSL", "Subject-Level Analysis Dataset", "DM/EX/DS/VS/SUPPDM", "ADSL", ("USUBJID",),
                         "One record per subject.", _adsl_generate, None, ("adsl.yaml",)),
        DomainDefinition("ADAE", "Adverse Events Analysis Dataset", "AE", "OCCDS", ("RECORD_ID",),
                         "One record per adverse event (synthetic RECORD_ID = USUBJID|AESEQ).",
                         _adae_generate, None, ("adae.yaml",)),
        DomainDefinition("ADLB", "Laboratory Analysis Dataset", "LB", "BDS", _BDS_KEY,
                         "Lab results: ALT, CRP, IGA by visit.", _adlb_generate, _adlb_scenario, ("adlb.yaml",)),
        DomainDefinition("ADEX", "Exposure Analysis Dataset", "EX", "BDS", ("USUBJID", "PARCAT1", "PARAMCD", "AVISIT"),
                         "Per-cycle doses and overall exposure (AVISIT null on OVERALL records).",
                         generate_synthetic_adex, lambda a, s: _adex_scenario(a, s), ("adex.yaml",)),
        DomainDefinition("ADVS", "Vital Signs Analysis Dataset", "VS", "BDS", _BDS_KEY,
                         "Blood pressure, pulse, temperature and weight by visit.", generate_synthetic_advs,
                         _bds_def("ADVS", generate=generate_synthetic_advs, rederive=lambda r: _derive_bds(r, ranges=True),
                                  value_param="DIABP", value_delta=25.0, noise_param="SYSBP", drop_param="WEIGHT",
                                  post=("WEEK 2", "WEEK 4", "WEEK 8", "WEEK 12")),
                         ("bds_findings.yaml",)),
        DomainDefinition("ADEG", "ECG Analysis Dataset", "EG", "BDS", _BDS_KEY,
                         "ECG intervals with derived post-baseline minimum / maximum records.",
                         generate_synthetic_adeg,
                         _bds_def("ADEG", generate=generate_synthetic_adeg, rederive=_derive_adeg,
                                  value_param="QT", value_delta=60.0, noise_param="HR", drop_param="RR",
                                  post=("WEEK 4", "WEEK 8", "WEEK 12")),
                         ("bds_findings.yaml",)),
        DomainDefinition("ADQS", "Questionnaire Analysis Dataset", "QS", "BDS", _BDS_KEY,
                         "FKSI-19 subscale scores by visit.", generate_synthetic_adqs,
                         _bds_def("ADQS", generate=generate_synthetic_adqs, rederive=_derive_bds,
                                  value_param="FKSI-DRS", value_delta=5.0, noise_param=None, drop_param="FKSI-TSE",
                                  post=("WEEK 1 DAY 8", "WEEK 2 DAY 15", "WEEK 3 DAY 22")),
                         ("bds_findings.yaml",)),
        DomainDefinition("ADTR", "Tumor Results Analysis Dataset", "TR/TU", "BDS",
                         ("USUBJID", "PARAMCD", "TRLNKID", "AVISIT"),
                         "Target lesion diameters and their sum (TRLNKID null on SUMDIAM).", generate_synthetic_adtr,
                         _bds_def("ADTR", generate=generate_synthetic_adtr, rederive=_derive_adtr,
                                  value_param="LDIAM", value_delta=12.0, noise_param="LDIAM", drop_param="LDIAM",
                                  post=("WEEK 8", "WEEK 16", "WEEK 24"),
                                  key=("USUBJID", "PARAMCD", "TRLNKID", "AVISIT")),
                         ("bds_findings.yaml",)),
        DomainDefinition("ADRS", "Tumor Response Analysis Dataset", "RS", "BDS", _BDS_KEY,
                         "Overall response per visit with derived best and end-of-induction responses.",
                         generate_synthetic_adrs, lambda a, s: _adrs_scenario(a, s), ("adrs.yaml",)),
        DomainDefinition("ADTTE", "Time-to-Event Analysis Dataset", "ADSL/ADRS", "BDS-TTE", ("USUBJID", "PARAMCD"),
                         "Overall and progression-free survival (months).", generate_synthetic_adtte,
                         lambda a, s: _tte_scenario("ADTTE", a, s), ("tte.yaml",)),
        DomainDefinition("ADAETTE", "AE Time-to-Event Analysis Dataset", "ADAE", "BDS-TTE", ("USUBJID", "PARAMCD"),
                         "Time to first grade 3+ TEAE, reporting period and TEAE count.", generate_synthetic_adaette,
                         lambda a, s: _tte_scenario("ADAETTE", a, s), ("tte.yaml",)),
        DomainDefinition("ADPC", "PK Concentrations Analysis Dataset", "PC", "BDS",
                         ("USUBJID", "PARAMCD", "AVISIT", "ATPT"),
                         "Plasma concentrations on DAY 1 and at steady state.", generate_synthetic_adpc,
                         lambda a, s: _adpc_scenario(a, s), ("pk.yaml",)),
        DomainDefinition("ADPP", "PK Parameters Analysis Dataset", "PP", "BDS", _BDS_KEY,
                         "Non-compartmental PK parameters derived from ADPC.", generate_synthetic_adpp,
                         lambda a, s: _adpp_scenario(a, s), ("pk.yaml",)),
    ) + tuple(
        DomainDefinition(name, label, spec.prefix, "OCCDS", ("USUBJID", f"{spec.prefix}SEQ"), desc,
                         (lambda n: (lambda adsl, *, seed=20260501: _generate_occ(n, adsl, seed)))(name),
                         (lambda n: (lambda a, s: _occ_scenario(n, a, s)))(name), ("occds_events.yaml",))
        for name, label, desc, spec in (
            ("ADCM", "Concomitant Medications Analysis Dataset", "Prior, concomitant and follow-up medications.",
             _OCC_SPECS["ADCM"]),
            ("ADMH", "Medical History Analysis Dataset", "Pre-study medical history.", _OCC_SPECS["ADMH"]),
            ("ADDV", "Protocol Deviations Analysis Dataset", "Major and minor protocol deviations.", _OCC_SPECS["ADDV"]),
            ("ADPR", "Procedures Analysis Dataset", "Imaging, diagnostic and therapeutic procedures.", _OCC_SPECS["ADPR"]),
            ("ADHO", "Healthcare Encounters Analysis Dataset", "Hospital, ICU and emergency room stays.",
             _OCC_SPECS["ADHO"]),
            ("ADCE", "Clinical Events Analysis Dataset", "Infusion-related clinical events.", _OCC_SPECS["ADCE"]),
        )
    )
}

#: The two datasets shown by default on the app homepage (v1 behaviour).
HOME_DOMAINS: tuple[str, ...] = ("ADSL", "ADAE")
#: Domains prepared like ADLB: EX and LB plus 15 more.
PREPARED_DOMAINS: tuple[str, ...] = tuple(n for n in DOMAINS if n not in HOME_DOMAINS)
#: The 15 domains added on top of EX (ADEX) and LB (ADLB).
EXTRA_DOMAINS: tuple[str, ...] = tuple(n for n in PREPARED_DOMAINS if n not in ("ADEX", "ADLB"))


def get_domain(name: str) -> DomainDefinition:
    try:
        return DOMAINS[name.strip().upper()]
    except KeyError:
        raise KeyError(f"Unknown domain {name!r}; available: {', '.join(DOMAINS)}") from None


def resolve_domains(spec: str | Sequence[str] | None) -> list[str]:
    """Parse a domain selection: None/'' -> [], 'all' -> every prepared domain, or names."""
    if spec is None or spec == "":
        return []
    items = [s.strip().upper() for s in (spec.split(",") if isinstance(spec, str) else spec) if s.strip()]
    if items == ["ALL"]:
        return list(PREPARED_DOMAINS)
    for item in items:
        get_domain(item)
    return list(dict.fromkeys(items))


def generate_domain(name: str, adsl: DatasetTable | None = None, *, n_subjects: int = 24,
                    seed: int = 20260501) -> DatasetTable:
    """Generate one synthetic domain aligned to ``adsl`` (generated when omitted)."""
    adsl = adsl if adsl is not None else generate_synthetic_adsl(n_subjects=n_subjects, seed=seed)
    return get_domain(name).generate(adsl, seed=seed)


def build_domain_scenario(name: str, adsl: DatasetTable | None = None, *, n_subjects: int = 24,
                          seed: int = 20260501) -> DomainScenario:
    """Build the baseline/candidate scenario of a prepared domain."""
    defn = get_domain(name)
    if defn.scenario is None:
        raise KeyError(f"{defn.name} has no domain scenario (use generate_diff_scenario for ADSL/ADAE)")
    adsl = adsl if adsl is not None else generate_synthetic_adsl(n_subjects=n_subjects, seed=seed)
    return defn.scenario(adsl, seed)


def generate_study_scenario(
    domains: Sequence[str] = (),
    *,
    n_subjects: int = 24,
    seed: int = 20260501,
) -> tuple[dict[str, DatasetTable], dict[str, DatasetTable], dict[str, DomainScenario]]:
    """ADSL + ADAE (v1 scenario) plus the selected prepared domains.

    The v1 ADSL scenario removes one subject and adds another; domain scenarios are built on
    the subjects present in *both* ADSL transfers so they carry no orphan records.
    """
    base, cand = generate_diff_scenario(n_subjects=n_subjects, seed=seed)
    common = {r["USUBJID"] for r in cand["ADSL"].rows}
    shared_adsl = base["ADSL"].filter_rows(lambda r: r["USUBJID"] in common)
    scenarios: dict[str, DomainScenario] = {}
    for name in domains:
        if name in HOME_DOMAINS:
            continue
        scn = build_domain_scenario(name, shared_adsl, seed=seed)
        base[name], cand[name] = scn.baseline, scn.candidate
        scenarios[name] = scn
    return base, cand, scenarios


def domain_key_map(domains: Sequence[str]) -> dict[str, tuple[str, ...]]:
    return {name: get_domain(name).key_columns for name in domains}


def rule_pack_paths(domains: Sequence[str], *, include_drift: bool = True) -> list[Path]:
    names = dict.fromkeys(p for d in domains for p in get_domain(d).rule_packs)
    if include_drift:
        names["drift.yaml"] = None
    return [RULES_DIR / n for n in names]


# ---------------------------------------------------------------------------
# Bundled specs
# ---------------------------------------------------------------------------


def build_spec(name: str) -> dict[str, Any]:
    """Build the bundled JSON variable spec of a generated domain (see data/<name>.json)."""
    defn = get_domain(name)
    contract = set(adam_contract().get(name, []))
    variables = []
    for col in COLUMNS[name]:
        label, dtype = VARIABLES[col]
        core = "Req" if (col in REQUIRED_CORE or col in contract) else "Perm"
        variables.append({"name": col, "label": label, "type": dtype, "core": core, "origin": "Derived"})
    return {
        "dataset": name,
        "label": defn.label,
        "structure": defn.description,
        "class": {"BDS": "BASIC DATA STRUCTURE", "BDS-TTE": "BASIC DATA STRUCTURE",
                  "OCCDS": "OCCURRENCE DATA STRUCTURE"}[defn.structure],
        "keys": list(defn.key_columns),
        "analysis_keys": list(defn.key_columns),
        "source": defn.source,
        "standard": "ADaMIG 1.3 / synthetic zeal-diff-workbench domain",
        "variables": variables,
    }


def write_domain_specs(out_dir: str | Path = DATA_DIR) -> list[Path]:
    """(Re)write data/<name>.json for every generated domain; returns the written paths."""
    written = []
    for name in COLUMNS:
        path = Path(out_dir) / f"{name.lower()}.json"
        path.write_text(json.dumps(build_spec(name), indent=1) + "\n", encoding="utf-8")
        written.append(path)
    return written
