# SPDX-License-Identifier: MIT
"""Extended SDTM domains mapped from raw EDC with a declarative mapping engine.

Fifteen domains beyond DM / AE / EX / LB, each declared once as a ``DomainSpec``:

- Events: ``DS`` disposition, ``MH`` medical history, ``DV`` protocol deviations,
  ``CE`` clinical events, ``HO`` healthcare encounters.
- Interventions: ``CM`` concomitant medications, ``SU`` substance use, ``PR`` procedures.
- Findings: ``VS`` vital signs, ``EG`` ECG, ``PE`` physical examination,
  ``QS`` questionnaires (PHQ-9), ``SC`` subject characteristics,
  ``IE`` inclusion/exclusion criteria not met.
- Special purpose: ``SV`` subject visits.

Every domain gets the same treatment as EX and LB: a raw EDC extract
(``raw_<dom>.csv``), a ``sdtm.<dom>_from_raw`` mapping block (DM linkage, code-list
normalization, ISO 8601 dates without imputation, ``--SEQ``, ``EPOCH``, ``--DY``
study days with no day 0) and a ``sdtm.validate_<dom>`` block (required
variables, keys, controlled terminology, dates, result / status consistency).
Findings domains additionally convert results to standard units and flag the
baseline (``--BLFL``: last non-missing result on or before ``RFSTDTC``).

The blocks are also reachable as ``zeal_sdtm.sdtm.<name>`` so compiled
pipelines can call ``sdtm.cm_from_raw(...)`` like the DM / AE / EX / LB blocks.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any, Callable

from .adam import BlockError, round_half_away, warn
from .blocks import REF, arg, block, insert, reads
from .sdtm import (
    _CENSORED,
    _UNIT_MAP,
    _ct_problems,
    _dm_index,
    _dtc_parts,
    _dup_key_problem,
    _finish,
    _fmt_number,
    _is_int_like,
    _iso_problems,
    _link_subject,
    _missing_problems,
    _normalize_severity,
    _normalize_yn,
    _number,
    _seq_key,
    _clean_text,
    _clean_upper,
    dtc_on_or_before,
    sdtm_domain_spec,
    sdtm_study_day,
    to_iso8601,
)
from .table import Table, is_missing, to_float

#: DM variables every extended domain reads (linkage, study days, EPOCH).
DOMAIN_DM_VARS = ["STUDYID", "USUBJID", "SITEID", "SUBJID", "RFSTDTC", "RFENDTC"]

IDS = ("STUDY_ID", "SITE_ID", "SUBJECT_ID")

UNITS = dict(_UNIT_MAP)
UNITS.update({
    "CM": "cm", "IN": "in", "INCH": "in", "INCHES": "in",
    "KG": "kg", "LB": "LB", "LBS": "LB", "POUND": "LB", "POUNDS": "LB",
    "MMHG": "mmHg", "BPM": "beats/min", "BEATS/MIN": "beats/min",
    "C": "C", "°C": "C", "DEGC": "C", "F": "F", "°F": "F", "DEGF": "F",
    "MSEC": "msec", "MS": "msec", "SEC": "sec", "S": "sec",
    "ML": "mL", "UG": "ug", "MCG": "ug", "IU": "IU", "PUFF": "PUFF", "PUFFS": "PUFF",
    "PACK": "PACK", "PACKS": "PACK", "CIGARETTE": "CIGARETTE", "CIGARETTES": "CIGARETTE",
    "DRINK": "DRINK", "DRINKS": "DRINK", "CUP": "CUP", "CUPS": "CUP",
})


def codes(mapping: dict[str, Any]) -> dict[str, Any]:
    """Code list with case-insensitive (upper-cased) collected values as keys."""
    return {str(k).upper(): v for k, v in mapping.items()}


# ---- declarative domain specification ------------------------------------------------------

@dataclass(frozen=True)
class Field:
    """One SDTM variable taken from one raw EDC column.

    ``kind``: ``text`` (trimmed), ``upper``, ``yn`` (Y/N, blank stays blank),
    ``iso`` (ISO 8601 date), ``num`` (number), ``unit`` (CDISC unit), ``sev``
    (MILD/MODERATE/SEVERE), ``code`` (case-insensitive ``codes`` lookup) or
    ``const`` (``value``, no raw column).
    """

    var: str
    raw: str | None = None
    kind: str = "text"
    codes: dict[str, Any] | None = None
    value: Any = None


@dataclass(frozen=True)
class Findings:
    """Standard-unit conversion, result coding, not-done status and baseline rules.

    ``conversions``: ``(TESTCD, original unit) -> (standard unit, factor, decimals, offset)``,
    standard value = ``(original + offset) * factor``.
    ``result_codes``: ``TESTCD`` (or ``"*"``) -> ``{collected result: standard result}``.
    """

    conversions: dict[tuple[str, str], tuple[str, float, int, float]] = field(default_factory=dict)
    result_codes: dict[str, dict[str, Any]] = field(default_factory=dict)
    baseline_by: tuple[str, ...] = ()
    baseline: bool = True
    not_done: str | None = "NOT_DONE"
    reason: str | None = "REASON_NOT_DONE"


@dataclass(frozen=True)
class DomainSpec:
    domain: str
    title: str
    cls: str
    raw_required: tuple[str, ...]
    fields: tuple[Field, ...]
    required: tuple[str, ...]
    extras: tuple[str, ...] = ()
    sort: tuple[str, ...] = ()
    rank: dict[str, tuple[str, ...]] = field(default_factory=dict)
    study_days: tuple[tuple[str, str], ...] = ()
    epoch_from: str | None = None
    findings: Findings | None = None
    row_hook: Callable[..., dict[str, Any] | None] | None = None
    table_hook: Callable[..., tuple[list[dict[str, Any]], list[Any]]] | None = None
    checks: Callable[[Table], list[str]] | None = None
    dm_vars: tuple[str, ...] = ()
    labels: dict[str, str] = field(default_factory=dict)
    icon: str = "data"
    about: str = ""

    @property
    def raw_name(self) -> str:
        return f"RAW_{self.domain}"

    @property
    def raw_file(self) -> str:
        return f"raw_{self.domain.lower()}.csv"

    @cached_property
    def spec_vars(self) -> list[str]:
        return list(sdtm_domain_spec(self.domain)["vars"])

    @cached_property
    def variables(self) -> list[str]:
        """SDTMIG Req/Exp variables from ``specs/sdtm.json`` followed by the Permissible extras."""
        return self.spec_vars + [v for v in self.extras if v not in self.spec_vars]

    @property
    def dm_reads(self) -> list[str]:
        return DOMAIN_DM_VARS + [v for v in self.dm_vars if v not in DOMAIN_DM_VARS]

    @cached_property
    def label_map(self) -> dict[str, str]:
        return {v: self.labels.get(v) or _generic_label(self.domain, v) for v in self.variables}


# ---- variable labels -------------------------------------------------------------------------

_COMMON_LABELS = {
    "STUDYID": "Study Identifier",
    "DOMAIN": "Domain Abbreviation",
    "USUBJID": "Unique Subject Identifier",
    "EPOCH": "Epoch",
    "VISITNUM": "Visit Number",
    "VISIT": "Visit Name",
    "VISITDY": "Planned Study Day of Visit",
}

_SUFFIX_LABELS = {
    "SEQ": "Sequence Number",
    "TERM": "Reported Term",
    "DECOD": "Dictionary-Derived Term",
    "BODSYS": "Body System or Organ Class",
    "CAT": "Category",
    "SCAT": "Subcategory",
    "PRESP": "Pre-Specified",
    "OCCUR": "Occurrence",
    "SEV": "Severity/Intensity",
    "TRT": "Reported Name of Drug, Med, or Therapy",
    "CLAS": "Medication Class",
    "INDC": "Indication",
    "DOSE": "Dose per Administration",
    "DOSU": "Dose Units",
    "DOSFRQ": "Dosing Frequency per Interval",
    "ROUTE": "Route of Administration",
    "NCF": "Never/Current/Former Classification",
    "LOC": "Location Used for the Measurement",
    "STDTC": "Start Date/Time",
    "ENDTC": "End Date/Time",
    "STDY": "Study Day of Start",
    "ENDY": "Study Day of End",
    "DTC": "Date/Time of Collection",
    "DY": "Study Day of Collection",
    "ENRTPT": "End Relative to Reference Time Point",
    "ENTPT": "End Reference Time Point",
    "TESTCD": "Test or Examination Short Name",
    "TEST": "Test or Examination Name",
    "ORRES": "Result or Finding in Original Units",
    "ORRESU": "Original Units",
    "STRESC": "Character Result/Finding in Std Format",
    "STRESN": "Numeric Result/Finding in Standard Units",
    "STRESU": "Standard Units",
    "STAT": "Completion Status",
    "REASND": "Reason Not Done",
    "BLFL": "Baseline Flag",
    "DRVFL": "Derived Flag",
    "CLSIG": "Clinically Significant",
    "POS": "Position of Subject During Observation",
    "UPDES": "Description of Unplanned Visit",
}


def _generic_label(domain: str, var: str) -> str:
    if var in _COMMON_LABELS:
        return _COMMON_LABELS[var]
    if var.startswith(domain) and var[len(domain):] in _SUFFIX_LABELS:
        return _SUFFIX_LABELS[var[len(domain):]]
    return var


# ---- mapping engine ------------------------------------------------------------------------

class _Notes:
    """Aggregates per-row data-quality notes into one warning per kind."""

    def __init__(self) -> None:
        self.items: dict[str, set[str]] = {}

    def add(self, what: str, item: Any) -> None:
        self.items.setdefault(what, set()).add(str(item))

    def flush(self, domain: str) -> None:
        for what, items in self.items.items():
            warn(f"{domain}: {len(items)} {what}: {', '.join(sorted(items)[:5])}")


def _convert(f: Field, r: dict[str, Any], usubjid: str, notes: _Notes) -> Any:
    if f.kind == "const":
        return f.value
    raw = r.get(f.raw) if f.raw else None
    if f.kind == "text":
        return _clean_text(raw)
    if f.kind == "upper":
        return _clean_upper(raw)
    if f.kind == "yn":
        return _normalize_yn(raw, allow_blank=True)
    if f.kind == "iso":
        return to_iso8601(raw)
    if f.kind == "sev":
        return _normalize_severity(raw)
    if f.kind == "unit":
        txt = _clean_text(raw)
        return None if txt is None else UNITS.get(txt.upper(), txt)
    if f.kind == "num":
        try:
            return _number(raw)
        except ValueError:
            raise BlockError(f"invalid {f.raw} for subject {usubjid}: {raw!r}") from None
    if f.kind == "code":
        key = _clean_upper(raw)
        if key is None:
            return None
        if key in (f.codes or {}):
            return f.codes[key]
        notes.add(f"{f.var} value(s) not in the mapping code list (kept upper case)", key)
        return key
    raise ValueError(f"unknown field kind {f.kind!r}")


def _safe_float(txt: Any) -> float | None:
    try:
        return to_float(txt)
    except ValueError:
        return None


def standardize_result(
    orres: str, testcd: str | None, unit: str | None, rules: Findings,
) -> tuple[str | None, float | None, str | None, bool]:
    """Return ``(--STRESC, --STRESN, --STRESU, converted)`` for one collected result.

    Numeric results with a known ``(TESTCD, unit)`` conversion are converted (also
    censored results such as ``<5``); coded results (e.g. questionnaire responses)
    take their standard value; other numbers without a unit are kept; character
    results are put in upper case. ``converted`` is ``False`` when a result with a
    unit has no conversion.
    """
    conv = rules.conversions.get((testcd or "", unit or "")) if unit else None
    if conv is not None:
        std_unit, factor, decimals, offset = conv
        num = _safe_float(orres)
        if num is not None:
            val = round_half_away((num + offset) * factor, decimals)
            return _fmt_number(val), val, std_unit, True
        m = _CENSORED.match(orres)
        if m:
            val = round_half_away((float(m.group(2)) + offset) * factor, decimals)
            return f"{m.group(1)}{_fmt_number(val)}", None, std_unit, True
        return orres.upper(), None, None, True
    coded = rules.result_codes.get(testcd or "") or rules.result_codes.get("*") or {}
    if orres.upper() in coded:
        std = coded[orres.upper()]
        if isinstance(std, (int, float)) and not isinstance(std, bool):
            return _fmt_number(std), float(std), None, True
        return str(std), None, None, True
    num = _safe_float(orres)
    if unit is not None:
        return orres, None, None, False
    if num is not None:
        return _fmt_number(num), num, None, True
    return orres.upper(), None, None, True


def _standardize(spec: DomainSpec, rec: dict[str, Any], r: dict[str, Any], notes: _Notes) -> None:
    p, rules = spec.domain, spec.findings
    assert rules is not None
    not_done = bool(rules.not_done) and _normalize_yn(r.get(rules.not_done)) == "Y"
    if not_done:
        rec[f"{p}STAT"] = "NOT DONE"
        rec[f"{p}REASND"] = _clean_text(r.get(rules.reason)) if rules.reason else None
        if rec.get(f"{p}ORRES") is None and f"{p}ORRESU" in rec:
            rec[f"{p}ORRESU"] = None
    orres = rec.get(f"{p}ORRES")
    if orres is None:
        return
    unit = rec.get(f"{p}ORRESU")
    stresc, stresn, stresu, converted = standardize_result(orres, rec.get(f"{p}TESTCD"), unit, rules)
    if not converted:
        notes.add("result(s) without a standard-unit conversion (numeric result left missing)",
                  f"{rec.get(f'{p}TESTCD')} in {unit}")
    rec[f"{p}STRESC"] = stresc
    if f"{p}STRESN" in rec:
        rec[f"{p}STRESN"] = stresn
    if f"{p}STRESU" in rec:
        rec[f"{p}STRESU"] = stresu


def epoch_of(dtc: Any, rfstdtc: Any, rfendtc: Any) -> str | None:
    """EPOCH from a date and the DM reference period: SCREENING / TREATMENT / FOLLOW-UP.

    ``None`` for partial or missing dates (EPOCH is not imputed).
    """
    if _dtc_parts(dtc) is None:
        return None
    if _dtc_parts(rfstdtc) is None or sdtm_study_day(dtc, rfstdtc) < 1:
        return "SCREENING"
    if _dtc_parts(rfendtc) is None or dtc_on_or_before(dtc, rfendtc):
        return "TREATMENT"
    return "FOLLOW-UP"


def _sort_key(spec: DomainSpec, rec: dict[str, Any]) -> tuple[Any, ...]:
    vals: list[Any] = [rec["STUDYID"], rec["USUBJID"]]
    for v in spec.sort:
        x = rec.get(v)
        if v in spec.rank:
            order = spec.rank[v]
            x = order.index(x) if x in order else len(order)
        vals.append(x)
    return _seq_key(*vals)


def _flag_baseline(spec: DomainSpec, recs: list[dict[str, Any]], refs: list[dict[str, Any] | None]) -> None:
    p, rules = spec.domain, spec.findings
    assert rules is not None
    best: dict[tuple[Any, ...], tuple[tuple[Any, ...], int]] = {}
    for i, x in enumerate(recs):
        rf = refs[i].get("RFSTDTC") if refs[i] else None
        if x.get(f"{p}STAT") == "NOT DONE" or is_missing(x.get(f"{p}STRESC")):
            continue
        if not dtc_on_or_before(x.get(f"{p}DTC"), rf):
            continue
        when = _dtc_parts(x.get(f"{p}DTC"))
        visit = x.get("VISITNUM")
        rank = (when[0] if when else dt.datetime.min, visit if visit is not None else -1, i)
        key = (x["STUDYID"], x["USUBJID"], x.get(f"{p}TESTCD"), *[x.get(v) for v in rules.baseline_by])
        if key not in best or rank > best[key][0]:
            best[key] = (rank, i)
    for _, i in best.values():
        recs[i][f"{p}BLFL"] = "Y"


def map_domain(spec: DomainSpec, data: Table, dm: Table) -> Table:
    """Map a raw EDC extract to its SDTM domain following ``spec``."""
    p = spec.domain
    missing = [c for c in spec.raw_required if c not in data]
    if missing:
        raise BlockError(f"{spec.raw_name} is missing columns: {', '.join(missing)}")
    dm_miss = [c for c in spec.dm_reads if c not in dm]
    if dm_miss:
        raise BlockError(f"DM is missing columns: {', '.join(dm_miss)}")

    dm_rows = _dm_index(dm)
    notes = _Notes()
    unmatched: set[str] = set()
    variables = spec.variables
    recs: list[dict[str, Any]] = []
    refs: list[dict[str, Any] | None] = []
    for r in data.rows():
        sid, usubjid, d = _link_subject(r, dm_rows, unmatched)
        rec: dict[str, Any] = dict.fromkeys(variables)
        rec.update(STUDYID=sid, DOMAIN=p, USUBJID=usubjid)
        for f in spec.fields:
            rec[f.var] = _convert(f, r, usubjid, notes)
        if spec.findings is not None:
            _standardize(spec, rec, r, notes)
        if spec.row_hook is not None:
            rec = spec.row_hook(rec, r, d, notes)
            if rec is None:
                continue
        recs.append(rec)
        refs.append(d)

    if spec.table_hook is not None:
        recs, refs = spec.table_hook(recs, refs, notes)

    for rec, d in zip(recs, refs):
        rfst = d.get("RFSTDTC") if d else None
        if spec.epoch_from and rec.get("EPOCH") is None:
            rec["EPOCH"] = epoch_of(rec.get(spec.epoch_from), rfst, d.get("RFENDTC") if d else None)
        for dtc_var, dy_var in spec.study_days:
            rec[dy_var] = sdtm_study_day(rec.get(dtc_var), rfst)

    order = sorted(range(len(recs)), key=lambda i: _sort_key(spec, recs[i]))
    recs = [recs[i] for i in order]
    refs = [refs[i] for i in order]
    seq_var = f"{p}SEQ"
    if seq_var in variables:
        seq: dict[tuple[Any, Any], int] = {}
        for x in recs:
            k = (x["STUDYID"], x["USUBJID"])
            seq[k] = seq.get(k, 0) + 1
            x[seq_var] = seq[k]
    if spec.findings is not None and spec.findings.baseline and f"{p}BLFL" in variables:
        _flag_baseline(spec, recs, refs)

    for u in unmatched:
        notes.add(f"subject(s) in {spec.raw_name} not found in DM", u)
    notes.flush(p)
    return Table.from_records(recs, columns=variables, labels=spec.label_map, dataset=p)


# ---- validation engine ---------------------------------------------------------------------

def validate_domain(spec: DomainSpec, data: Table) -> Table:
    """Validate an SDTM domain against ``specs/sdtm.json`` and the domain's own rules."""
    p = spec.domain
    s = sdtm_domain_spec(p)
    missing = [c for c in s["vars"] if c not in data]
    if missing:
        raise BlockError(f"{p} is missing required variables: {', '.join(missing)}")

    problems: list[str] = []
    bad_dom = sorted({str(v) for v in data["DOMAIN"] if v != p})
    if bad_dom:
        problems.append(f"DOMAIN must be '{p}', found: {', '.join(bad_dom)}")
    problems += _missing_problems(data, [c for c in spec.required if c in data])
    dup = _dup_key_problem(data, s["keys"], p)
    if dup:
        problems.append(dup)

    seq = f"{p}SEQ"
    if seq in data:
        bad = sorted({str(v) for v in data[seq] if not is_missing(v) and not _is_int_like(v)})
        if bad:
            problems.append(f"{seq} must be a whole number: {', '.join(bad[:5])}")
    tcd = f"{p}TESTCD"
    if tcd in data:
        bad = sorted({str(v) for v in data[tcd] if not is_missing(v) and not re.fullmatch(r"[A-Z][A-Z0-9_]{0,7}", str(v))})
        if bad:
            problems.append(f"{tcd} must be at most 8 characters, upper case, starting with a letter: {', '.join(bad[:5])}")

    problems += _iso_problems(data, [c for c in data.columns if c.endswith("DTC")])
    st, en = (f"{p}STDTC", f"{p}ENDTC")
    if st in data and en in data:
        n = sum(1 for a, b in zip(data[st], data[en]) if dtc_on_or_before(a, b) is False)
        if n:
            problems.append(f"{en} is before {st} for {n} record(s)")
    enrtpt = f"{p}ENRTPT"
    if enrtpt in data and en in data:
        n = sum(1 for a, b in zip(data[enrtpt], data[en]) if a == "ONGOING" and not is_missing(b))
        if n:
            problems.append(f"{n} record(s) are ONGOING ({enrtpt}) but have an {en}")

    dose = f"{p}DOSE"
    if dose in data:
        bad_dose = set()
        for v in data[dose]:
            f = _safe_float(v)
            if (f is None and not is_missing(v)) or (f is not None and f < 0):
                bad_dose.add(str(v))
        if bad_dose:
            problems.append(f"{dose} must be a non-negative number: {', '.join(sorted(bad_dose)[:5])}")
        dosu = f"{p}DOSU"
        if dosu in data:
            n = sum(1 for d, u in zip(data[dose], data[dosu]) if not is_missing(d) and is_missing(u))
            if n:
                problems.append(f"{dosu} is missing for {n} record(s) with a {dose}")

    if spec.findings is not None:
        problems += _findings_problems(spec, data)
    problems += _ct_problems(data, s.get("ct", {}))
    if spec.checks is not None:
        problems += spec.checks(data)

    if problems:
        raise BlockError("; ".join(problems))
    return _finish(data, spec.label_map, p)


def _findings_problems(spec: DomainSpec, data: Table) -> list[str]:
    p = spec.domain
    out: list[str] = []
    orres, stat = f"{p}ORRES", f"{p}STAT"
    if orres in data and stat in data:
        nd_with = sum(1 for o, s in zip(data[orres], data[stat]) if not is_missing(s) and not is_missing(o))
        res_no = sum(1 for o, s in zip(data[orres], data[stat]) if is_missing(s) and is_missing(o))
        if nd_with:
            out.append(f"{orres} is filled for {nd_with} record(s) with {stat} NOT DONE")
        if res_no:
            out.append(f"{orres} is missing for {res_no} record(s) without {stat} NOT DONE")
    stresn, stresu = f"{p}STRESN", f"{p}STRESU"
    if stresn in data:
        bad = sorted({str(v) for v in data[stresn] if not is_missing(v) and _safe_float(v) is None})
        if bad:
            out.append(f"{stresn} must be numeric: {', '.join(bad[:5])}")
        if stresu in data:
            n = sum(1 for v, u in zip(data[stresn], data[stresu]) if not is_missing(v) and is_missing(u))
            if n:
                out.append(f"{stresu} is missing for {n} record(s) with a numeric {stresn}")
    blfl = f"{p}BLFL"
    if blfl in data and spec.findings is not None:
        by = [f"{p}TESTCD", *spec.findings.baseline_by]
        counts: dict[tuple[Any, ...], int] = {}
        for i, fl in enumerate(data[blfl]):
            if fl == "Y":
                key = (data["USUBJID"][i], *[data[c][i] for c in by if c in data])
                counts[key] = counts.get(key, 0) + 1
        multi = sorted(k for k, n in counts.items() if n > 1)
        if multi:
            out.append(f"{blfl} is Y more than once for {len(multi)} subject/test(s), e.g. {' '.join(map(str, multi[0]))}")
    return out


# ---- block metadata helpers ----------------------------------------------------------------

def _map_meta(spec: DomainSpec) -> dict[str, Any]:
    p = spec.domain
    return dict(
        fn=f"sdtm.{p.lower()}_from_raw",
        label=f"Map raw EDC to SDTM {p}",
        cat="sdtm",
        help=f"Maps raw EDC {spec.title.lower()} ({spec.raw_name}) into CDISC SDTM {p}: links USUBJID against DM, "
             f"{spec.about} Dates become ISO 8601 (partial dates kept, never imputed).",
        summary=f"SDTM {p} from {spec.raw_name} linked to {{dm}}",
        args=[arg("dm", "Demographics (DM)", "data", main=True)],
        insert=insert(dm=REF),
        reads=[reads("data", spec.raw_name, list(spec.raw_required)), reads("dm", "DM", spec.dm_reads)],
        derives=spec.variables, rows="any", hint=p.lower(), dataset=(p,), stage="start", icon=spec.icon,
    )


def _validate_meta(spec: DomainSpec) -> dict[str, Any]:
    p = spec.domain
    return dict(
        fn=f"sdtm.validate_{p.lower()}",
        label=f"Validate SDTM {p}",
        cat="sdtm",
        help=f"Checks SDTM {p} ({spec.title}): required variables, DOMAIN='{p}', unique keys, ISO 8601 dates, "
             f"controlled terminology and {p}-specific consistency rules.",
        summary=f"Check {p} keys, dates & controlled terms",
        requires=list(spec.required), derives=[], hint=p.lower(), dataset=(p,), stage="finish", icon="finish",
    )


def _visit_fields(p: str, date_col: str) -> tuple[Field, ...]:
    return (
        Field("VISITNUM", "VISIT_NUM", "num"),
        Field("VISIT", "VISIT_NAME", "upper"),
        Field(f"{p}DTC", date_col, "iso"),
    )


# ---- DS: disposition -----------------------------------------------------------------------

DS_DECODE = codes({
    "INFORMED CONSENT OBTAINED": "INFORMED CONSENT OBTAINED", "INFORMED CONSENT": "INFORMED CONSENT OBTAINED",
    "RANDOMIZED": "RANDOMIZED", "RANDOMISED": "RANDOMIZED",
    "COMPLETED": "COMPLETED", "ADVERSE EVENT": "ADVERSE EVENT", "DEATH": "DEATH",
    "LACK OF EFFICACY": "LACK OF EFFICACY", "LOST TO FOLLOW-UP": "LOST TO FOLLOW-UP",
    "PHYSICIAN DECISION": "PHYSICIAN DECISION", "PROTOCOL VIOLATION": "PROTOCOL VIOLATION",
    "SCREEN FAILURE": "SCREEN FAILURE", "WITHDRAWAL BY SUBJECT": "WITHDRAWAL BY SUBJECT",
    "STUDY TERMINATED BY SPONSOR": "STUDY TERMINATED BY SPONSOR",
})


def _ds_row(rec: dict[str, Any], r: dict[str, Any], d: dict[str, Any] | None, notes: _Notes) -> dict[str, Any]:
    term = (rec["DSTERM"] or "").upper()
    decod = DS_DECODE.get(term)
    if decod is None:
        for prefix, value in (("DEATH DUE TO", "DEATH"), ("SCREEN FAILURE", "SCREEN FAILURE")):
            if term.startswith(prefix):
                decod = value
        if decod is None and term:
            notes.add("DSTERM value(s) without a standard DSDECOD (kept upper case)", term)
            decod = term
    rec["DSDECOD"] = decod
    rfst = d.get("RFSTDTC") if d else None
    if rec["DSCAT"] == "PROTOCOL MILESTONE" or decod == "SCREEN FAILURE" or not rfst:
        rec["EPOCH"] = "SCREENING"
    elif rec["DSSCAT"] == "STUDY TREATMENT":
        rec["EPOCH"] = "TREATMENT"
    else:
        rec["EPOCH"] = "FOLLOW-UP"
    return rec


def _ds_checks(data: Table) -> list[str]:
    out: list[str] = []
    counts: dict[tuple[Any, Any], int] = {}
    no_scat = 0
    for u, cat, scat, dec in zip(data["USUBJID"], data["DSCAT"], data["DSSCAT"], data["DSDECOD"]):
        if cat == "DISPOSITION EVENT":
            if is_missing(scat):
                no_scat += 1
            else:
                counts[(u, scat)] = counts.get((u, scat), 0) + 1
        if dec == "RANDOMIZED":
            counts[(u, "RANDOMIZED")] = counts.get((u, "RANDOMIZED"), 0) + 1
    if no_scat:
        out.append(f"DSSCAT is missing for {no_scat} DISPOSITION EVENT record(s)")
    multi = sorted(k for k, n in counts.items() if n > 1)
    if multi:
        out.append(f"{len(multi)} subject(s) have more than one {multi[0][1]} record, e.g. {multi[0][0]}")
    return out


DS = DomainSpec(
    "DS", "Disposition", "events",
    raw_required=(*IDS, "EVENT_TERM", "EVENT_TYPE", "PHASE", "EVENT_DATE"),
    fields=(
        Field("DSTERM", "EVENT_TERM", "text"),
        Field("DSCAT", "EVENT_TYPE", "code", codes({
            "MILESTONE": "PROTOCOL MILESTONE", "PROTOCOL MILESTONE": "PROTOCOL MILESTONE",
            "DISPOSITION": "DISPOSITION EVENT", "DISPOSITION EVENT": "DISPOSITION EVENT",
        })),
        Field("DSSCAT", "PHASE", "code", codes({
            "TREATMENT": "STUDY TREATMENT", "STUDY TREATMENT": "STUDY TREATMENT",
            "STUDY": "STUDY PARTICIPATION", "STUDY PARTICIPATION": "STUDY PARTICIPATION",
        })),
        Field("DSSTDTC", "EVENT_DATE", "iso"),
    ),
    required=("STUDYID", "DOMAIN", "USUBJID", "DSSEQ", "DSTERM", "DSDECOD", "DSCAT", "DSSTDTC"),
    extras=("DSSTDY",),
    sort=("DSSTDTC", "DSCAT", "DSSCAT"),
    rank={"DSCAT": ("PROTOCOL MILESTONE", "DISPOSITION EVENT"), "DSSCAT": (None, "STUDY TREATMENT", "STUDY PARTICIPATION")},
    study_days=(("DSSTDTC", "DSSTDY"),),
    row_hook=_ds_row, checks=_ds_checks,
    labels={"DSTERM": "Reported Term for the Disposition Event", "DSDECOD": "Standardized Disposition Term",
            "DSCAT": "Category for Disposition Event", "DSSCAT": "Subcategory for Disposition Event",
            "DSSTDTC": "Start Date/Time of Disposition Event", "DSSTDY": "Study Day of Start of Disposition Event"},
    icon="disposition",
    about="codes the disposition term (DSDECOD), category and subcategory, derives EPOCH, DSSEQ and DSSTDY.",
)


# ---- MH: medical history -------------------------------------------------------------------

def _mh_row(rec: dict[str, Any], r: dict[str, Any], d: dict[str, Any] | None, notes: _Notes) -> dict[str, Any]:
    ongoing = _normalize_yn(r.get("ONGOING"), allow_blank=True) == "Y"
    rec["MHENRTPT"] = "ONGOING" if ongoing else None
    rec["MHENTPT"] = "SCREENING" if ongoing else None
    rf = d.get("RFSTDTC") if d else None
    if dtc_on_or_before(rf, rec["MHSTDTC"]):
        notes.add("medical history record(s) starting on or after RFSTDTC (should they be AEs?)", rec["USUBJID"])
    return rec


MH = DomainSpec(
    "MH", "Medical History", "events",
    raw_required=(*IDS, "CONDITION", "PREFERRED_TERM", "BODY_SYSTEM", "CATEGORY", "START_DATE", "END_DATE", "ONGOING"),
    fields=(
        Field("MHTERM", "CONDITION", "text"),
        Field("MHDECOD", "PREFERRED_TERM", "upper"),
        Field("MHBODSYS", "BODY_SYSTEM", "upper"),
        Field("MHCAT", "CATEGORY", "code", codes({
            "GENERAL": "GENERAL MEDICAL HISTORY", "GENERAL MEDICAL HISTORY": "GENERAL MEDICAL HISTORY",
            "PRIMARY DIAGNOSIS": "PRIMARY DIAGNOSIS", "PRIMARY": "PRIMARY DIAGNOSIS",
        })),
        Field("MHSTDTC", "START_DATE", "iso"),
        Field("MHENDTC", "END_DATE", "iso"),
    ),
    required=("STUDYID", "DOMAIN", "USUBJID", "MHSEQ", "MHTERM", "MHDECOD", "MHCAT"),
    extras=("MHSTDY", "MHENDY"),
    sort=("MHCAT", "MHSTDTC", "MHDECOD"),
    rank={"MHCAT": ("PRIMARY DIAGNOSIS", "GENERAL MEDICAL HISTORY")},
    study_days=(("MHSTDTC", "MHSTDY"), ("MHENDTC", "MHENDY")),
    row_hook=_mh_row,
    labels={"MHTERM": "Reported Term for the Medical History", "MHCAT": "Category for Medical History",
            "MHSTDTC": "Start Date/Time of Medical History Event", "MHENDTC": "End Date/Time of Medical History Event",
            "MHSTDY": "Study Day of Start of Medical History", "MHENDY": "Study Day of End of Medical History"},
    icon="file",
    about="normalizes the coded term, body system and category, sets MHENRTPT/MHENTPT for ongoing conditions, MHSEQ and study days.",
)


# ---- DV: protocol deviations ---------------------------------------------------------------

DV = DomainSpec(
    "DV", "Protocol Deviations", "events",
    raw_required=(*IDS, "DEVIATION", "DEV_CATEGORY", "SEVERITY", "START_DATE"),
    fields=(
        Field("DVTERM", "DEVIATION", "text"),
        Field("DVCAT", "DEV_CATEGORY", "code", codes({
            "ELIGIBILITY": "ELIGIBILITY", "INCLUSION/EXCLUSION": "ELIGIBILITY",
            "VISIT SCHEDULE": "VISIT SCHEDULE", "VISIT WINDOW": "VISIT SCHEDULE",
            "STUDY DRUG": "STUDY DRUG", "DOSING": "STUDY DRUG",
            "PROHIBITED MEDICATION": "CONCOMITANT MEDICATION", "CONCOMITANT MEDICATION": "CONCOMITANT MEDICATION",
            "PROCEDURE": "STUDY PROCEDURE", "STUDY PROCEDURE": "STUDY PROCEDURE",
        })),
        Field("DVSCAT", "SEVERITY", "code", codes({"MAJOR": "MAJOR", "IMPORTANT": "MAJOR", "MINOR": "MINOR"})),
        Field("DVSTDTC", "START_DATE", "iso"),
    ),
    required=("STUDYID", "DOMAIN", "USUBJID", "DVSEQ", "DVTERM", "DVCAT", "DVSTDTC"),
    extras=("DVSTDY",),
    sort=("DVSTDTC", "DVCAT"),
    study_days=(("DVSTDTC", "DVSTDY"),),
    epoch_from="DVSTDTC",
    labels={"DVTERM": "Protocol Deviation Term", "DVCAT": "Category for Protocol Deviation",
            "DVSCAT": "Subcategory for Protocol Deviation", "DVSTDTC": "Start Date/Time of Deviation",
            "DVSTDY": "Study Day of Start of Deviation"},
    icon="warning",
    about="codes category (DVCAT) and major/minor (DVSCAT), derives EPOCH, DVSEQ and DVSTDY.",
)


# ---- CE: clinical events -------------------------------------------------------------------

def _ce_row(rec: dict[str, Any], r: dict[str, Any], d: dict[str, Any] | None, notes: _Notes) -> dict[str, Any]:
    rec["CEPRESP"] = "Y" if rec["CEPRESP"] == "Y" else None
    if rec["CEPRESP"] != "Y":
        rec["CEOCCUR"] = None  # occurrence is only collected for pre-specified events
    return rec


def _ce_checks(data: Table) -> list[str]:
    out: list[str] = []
    occ_no_presp = sum(1 for p, o in zip(data["CEPRESP"], data["CEOCCUR"]) if p != "Y" and not is_missing(o))
    presp_no_occ = sum(1 for p, o in zip(data["CEPRESP"], data["CEOCCUR"]) if p == "Y" and is_missing(o))
    not_occ_data = sum(
        1 for o, sev, st in zip(data["CEOCCUR"], data["CESEV"], data["CESTDTC"])
        if o == "N" and (not is_missing(sev) or not is_missing(st))
    )
    if occ_no_presp:
        out.append(f"CEOCCUR is filled for {occ_no_presp} record(s) that are not pre-specified (CEPRESP)")
    if presp_no_occ:
        out.append(f"CEOCCUR is missing for {presp_no_occ} pre-specified record(s)")
    if not_occ_data:
        out.append(f"{not_occ_data} record(s) with CEOCCUR N have a severity or start date")
    return out


CE = DomainSpec(
    "CE", "Clinical Events", "events",
    raw_required=(*IDS, "EVENT_TERM", "PREFERRED_TERM", "CATEGORY", "PRESPECIFIED", "OCCURRED", "SEVERITY", "START_DATE", "END_DATE"),
    fields=(
        Field("CETERM", "EVENT_TERM", "text"),
        Field("CEDECOD", "PREFERRED_TERM", "upper"),
        Field("CECAT", "CATEGORY", "upper"),
        Field("CEPRESP", "PRESPECIFIED", "yn"),
        Field("CEOCCUR", "OCCURRED", "yn"),
        Field("CESEV", "SEVERITY", "sev"),
        Field("CESTDTC", "START_DATE", "iso"),
        Field("CEENDTC", "END_DATE", "iso"),
    ),
    required=("STUDYID", "DOMAIN", "USUBJID", "CESEQ", "CETERM", "CEDECOD"),
    extras=("CESTDY", "CEENDY"),
    sort=("CEDECOD", "CESTDTC"),
    study_days=(("CESTDTC", "CESTDY"), ("CEENDTC", "CEENDY")),
    epoch_from="CESTDTC",
    row_hook=_ce_row, checks=_ce_checks,
    labels={"CETERM": "Reported Term for the Clinical Event", "CECAT": "Category for Clinical Event",
            "CESTDTC": "Start Date/Time of Clinical Event", "CEENDTC": "End Date/Time of Clinical Event",
            "CESTDY": "Study Day of Start of Clinical Event", "CEENDY": "Study Day of End of Clinical Event"},
    icon="events",
    about="sets CEPRESP/CEOCCUR for pre-specified events, normalizes severity, derives EPOCH, CESEQ and study days.",
)


# ---- HO: healthcare encounters -------------------------------------------------------------

HO = DomainSpec(
    "HO", "Healthcare Encounters", "events",
    raw_required=(*IDS, "ENCOUNTER", "ADMIT_DATE", "DISCHARGE_DATE"),
    fields=(
        Field("HOTERM", "ENCOUNTER", "text"),
        Field("HODECOD", "ENCOUNTER", "code", codes({
            "HOSPITALIZATION": "HOSPITAL", "HOSPITALISATION": "HOSPITAL", "HOSPITAL ADMISSION": "HOSPITAL",
            "INPATIENT STAY": "HOSPITAL", "HOSPITAL": "HOSPITAL",
            "ICU": "INTENSIVE CARE UNIT", "ICU STAY": "INTENSIVE CARE UNIT", "INTENSIVE CARE": "INTENSIVE CARE UNIT",
            "INTENSIVE CARE UNIT": "INTENSIVE CARE UNIT",
            "ER VISIT": "EMERGENCY ROOM", "EMERGENCY ROOM VISIT": "EMERGENCY ROOM", "EMERGENCY ROOM": "EMERGENCY ROOM",
        })),
        Field("HOSTDTC", "ADMIT_DATE", "iso"),
        Field("HOENDTC", "DISCHARGE_DATE", "iso"),
    ),
    required=("STUDYID", "DOMAIN", "USUBJID", "HOSEQ", "HOTERM", "HODECOD", "HOSTDTC"),
    extras=("HOSTDY", "HOENDY"),
    sort=("HOSTDTC", "HODECOD"),
    study_days=(("HOSTDTC", "HOSTDY"), ("HOENDTC", "HOENDY")),
    epoch_from="HOSTDTC",
    labels={"HOTERM": "Healthcare Encounter Term", "HODECOD": "Dictionary-Derived Term",
            "HOSTDTC": "Start Date/Time of Healthcare Encounter", "HOENDTC": "End Date/Time of Healthcare Encounter",
            "HOSTDY": "Study Day of Start of Encounter", "HOENDY": "Study Day of End of Encounter"},
    icon="link",
    about="codes the encounter type (HODECOD), derives EPOCH, HOSEQ and admission / discharge study days.",
)


# ---- CM: concomitant medications -----------------------------------------------------------

FREQUENCIES = codes({
    "QD": "QD", "OD": "QD", "DAILY": "QD", "ONCE DAILY": "QD",
    "BID": "BID", "TWICE DAILY": "BID", "TID": "TID", "THREE TIMES DAILY": "TID",
    "QID": "QID", "FOUR TIMES DAILY": "QID", "PRN": "PRN", "AS NEEDED": "PRN",
    "QW": "QW", "WEEKLY": "QW", "ONCE WEEKLY": "QW", "ONCE": "ONCE", "SINGLE DOSE": "ONCE",
})
ROUTES = codes({
    "PO": "ORAL", "ORAL": "ORAL", "IV": "INTRAVENOUS", "INTRAVENOUS": "INTRAVENOUS",
    "SC": "SUBCUTANEOUS", "SUBCUTANEOUS": "SUBCUTANEOUS", "TOPICAL": "TOPICAL",
    "INHALED": "RESPIRATORY (INHALATION)", "INHALATION": "RESPIRATORY (INHALATION)",
    "RESPIRATORY (INHALATION)": "RESPIRATORY (INHALATION)",
})


def _cm_row(rec: dict[str, Any], r: dict[str, Any], d: dict[str, Any] | None, notes: _Notes) -> dict[str, Any]:
    ongoing = _normalize_yn(r.get("ONGOING"), allow_blank=True) == "Y"
    rec["CMENRTPT"] = "ONGOING" if ongoing else None
    rec["CMENTPT"] = "END OF STUDY" if ongoing else None
    return rec


CM = DomainSpec(
    "CM", "Concomitant Medications", "interventions",
    raw_required=(*IDS, "MEDICATION", "STANDARD_NAME", "DRUG_CLASS", "INDICATION", "DOSE", "DOSE_UNIT",
                  "FREQUENCY", "ROUTE", "START_DATE", "END_DATE", "ONGOING"),
    fields=(
        Field("CMTRT", "MEDICATION", "text"),
        Field("CMDECOD", "STANDARD_NAME", "upper"),
        Field("CMCLAS", "DRUG_CLASS", "upper"),
        Field("CMINDC", "INDICATION", "text"),
        Field("CMDOSE", "DOSE", "num"),
        Field("CMDOSU", "DOSE_UNIT", "unit"),
        Field("CMDOSFRQ", "FREQUENCY", "code", FREQUENCIES),
        Field("CMROUTE", "ROUTE", "code", ROUTES),
        Field("CMSTDTC", "START_DATE", "iso"),
        Field("CMENDTC", "END_DATE", "iso"),
    ),
    required=("STUDYID", "DOMAIN", "USUBJID", "CMSEQ", "CMTRT", "CMDECOD"),
    extras=("CMSTDY", "CMENDY"),
    sort=("CMSTDTC", "CMDECOD"),
    study_days=(("CMSTDTC", "CMSTDY"), ("CMENDTC", "CMENDY")),
    row_hook=_cm_row,
    labels={"CMDECOD": "Standardized Medication Name", "CMSTDTC": "Start Date/Time of Medication",
            "CMENDTC": "End Date/Time of Medication", "CMSTDY": "Study Day of Start of Medication",
            "CMENDY": "Study Day of End of Medication"},
    icon="treatment",
    about="normalizes dose unit, frequency (CMDOSFRQ) and route (CMROUTE), sets CMENRTPT/CMENTPT for ongoing medications, CMSEQ and study days.",
)


# ---- SU: substance use ---------------------------------------------------------------------

def _su_checks(data: Table) -> list[str]:
    out: list[str] = []
    never = sum(
        1 for ncf, dose, st in zip(data["SUNCF"], data["SUDOSE"], data["SUSTDTC"])
        if ncf == "NEVER" and (not is_missing(dose) or not is_missing(st))
    )
    current_end = sum(1 for ncf, en in zip(data["SUNCF"], data["SUENDTC"]) if ncf == "CURRENT" and not is_missing(en))
    if never:
        out.append(f"{never} NEVER record(s) have a dose or start date")
    if current_end:
        out.append(f"{current_end} CURRENT record(s) have an end date")
    return out


SU = DomainSpec(
    "SU", "Substance Use", "interventions",
    raw_required=(*IDS, "SUBSTANCE", "USE_STATUS", "AMOUNT", "AMOUNT_UNIT", "FREQUENCY", "START_DATE", "END_DATE", "COLLECTION_DATE"),
    fields=(
        Field("SUTRT", "SUBSTANCE", "upper"),
        Field("SUCAT", "SUBSTANCE", "code", codes({
            "CIGARETTES": "TOBACCO", "CIGARS": "TOBACCO", "TOBACCO": "TOBACCO", "E-CIGARETTES": "TOBACCO",
            "ALCOHOL": "ALCOHOL", "BEER": "ALCOHOL", "WINE": "ALCOHOL", "SPIRITS": "ALCOHOL",
            "COFFEE": "CAFFEINE", "TEA": "CAFFEINE", "CAFFEINE": "CAFFEINE",
        })),
        Field("SUNCF", "USE_STATUS", "code", codes({
            "NEVER": "NEVER", "CURRENT": "CURRENT", "FORMER": "FORMER", "PAST": "FORMER", "EX": "FORMER",
        })),
        Field("SUDOSE", "AMOUNT", "num"),
        Field("SUDOSU", "AMOUNT_UNIT", "unit"),
        Field("SUDOSFRQ", "FREQUENCY", "code", codes({
            "PER DAY": "PER DAY", "DAILY": "PER DAY", "/DAY": "PER DAY",
            "PER WEEK": "PER WEEK", "WEEKLY": "PER WEEK", "/WEEK": "PER WEEK",
        })),
        Field("SUSTDTC", "START_DATE", "iso"),
        Field("SUENDTC", "END_DATE", "iso"),
        Field("SUDTC", "COLLECTION_DATE", "iso"),
    ),
    required=("STUDYID", "DOMAIN", "USUBJID", "SUSEQ", "SUTRT", "SUCAT", "SUNCF"),
    extras=("SUDY",),
    sort=("SUCAT", "SUTRT"),
    rank={"SUCAT": ("TOBACCO", "ALCOHOL", "CAFFEINE")},
    study_days=(("SUDTC", "SUDY"),),
    checks=_su_checks,
    labels={"SUTRT": "Reported Name of Substance", "SUCAT": "Category for Substance Use",
            "SUDOSE": "Substance Use Consumption", "SUDOSU": "Consumption Units",
            "SUDOSFRQ": "Use Frequency Per Interval", "SUSTDTC": "Start Date/Time of Substance Use",
            "SUENDTC": "End Date/Time of Substance Use"},
    icon="value",
    about="codes the substance category (SUCAT) and never/current/former status (SUNCF), normalizes units and frequency, SUSEQ and SUDY.",
)


# ---- PR: procedures ------------------------------------------------------------------------

PR = DomainSpec(
    "PR", "Procedures", "interventions",
    raw_required=(*IDS, "PROCEDURE", "STANDARD_NAME", "INDICATION", "LOCATION", "PROC_DATE"),
    fields=(
        Field("PRTRT", "PROCEDURE", "text"),
        Field("PRDECOD", "STANDARD_NAME", "upper"),
        Field("PRINDC", "INDICATION", "text"),
        Field("PRLOC", "LOCATION", "upper"),
        Field("PRSTDTC", "PROC_DATE", "iso"),
    ),
    required=("STUDYID", "DOMAIN", "USUBJID", "PRSEQ", "PRTRT", "PRSTDTC"),
    extras=("PRSTDY",),
    sort=("PRSTDTC", "PRDECOD"),
    study_days=(("PRSTDTC", "PRSTDY"),),
    epoch_from="PRSTDTC",
    labels={"PRTRT": "Reported Name of Procedure", "PRDECOD": "Standardized Procedure Name",
            "PRLOC": "Location of Procedure", "PRSTDTC": "Start Date/Time of Procedure",
            "PRSTDY": "Study Day of Start of Procedure"},
    icon="analyze",
    about="normalizes the standard procedure name and location, derives EPOCH, PRSEQ and PRSTDY.",
)


# ---- VS: vital signs -----------------------------------------------------------------------

VS_TESTS = {
    "HEIGHT": "Height", "WEIGHT": "Weight", "SYSBP": "Systolic Blood Pressure",
    "DIABP": "Diastolic Blood Pressure", "PULSE": "Pulse Rate", "TEMP": "Temperature",
}

VS = DomainSpec(
    "VS", "Vital Signs", "findings",
    raw_required=(*IDS, "VISIT_NUM", "VISIT_NAME", "MEASURE_DATE", "TEST_CODE", "TEST_NAME", "RESULT", "UNIT",
                  "POSITION", "NOT_DONE", "REASON_NOT_DONE"),
    fields=(
        Field("VSTESTCD", "TEST_CODE", "upper"),
        Field("VSTEST", "TEST_NAME", "text"),
        Field("VSPOS", "POSITION", "upper"),
        Field("VSORRES", "RESULT", "text"),
        Field("VSORRESU", "UNIT", "unit"),
        *_visit_fields("VS", "MEASURE_DATE"),
    ),
    required=("STUDYID", "DOMAIN", "USUBJID", "VSSEQ", "VSTESTCD", "VSTEST"),
    extras=("VSPOS", "VSSTRESC", "VSSTAT", "VSREASND", "VSDY"),
    sort=("VSTESTCD", "VISITNUM", "VSDTC"),
    study_days=(("VSDTC", "VSDY"),),
    findings=Findings(conversions={
        ("HEIGHT", "cm"): ("cm", 1.0, 1, 0.0), ("HEIGHT", "in"): ("cm", 2.54, 1, 0.0),
        ("WEIGHT", "kg"): ("kg", 1.0, 1, 0.0), ("WEIGHT", "LB"): ("kg", 0.45359237, 1, 0.0),
        ("SYSBP", "mmHg"): ("mmHg", 1.0, 0, 0.0), ("DIABP", "mmHg"): ("mmHg", 1.0, 0, 0.0),
        ("PULSE", "beats/min"): ("beats/min", 1.0, 0, 0.0),
        ("TEMP", "C"): ("C", 1.0, 1, 0.0), ("TEMP", "F"): ("C", 5.0 / 9.0, 1, -32.0),
    }),
    labels={"VSTESTCD": "Vital Signs Test Short Name", "VSTEST": "Vital Signs Test Name",
            "VSDTC": "Date/Time of Measurements", "VSDY": "Study Day of Vital Signs"},
    icon="vitals",
    about="converts results to standard units (in/LB/F to cm/kg/C), sets VSSTAT for measurements not done, "
          "VSSEQ, VSDY and VSBLFL on the last non-missing result on or before RFSTDTC.",
)


# ---- EG: ECG -------------------------------------------------------------------------------

EG = DomainSpec(
    "EG", "ECG Test Results", "findings",
    raw_required=(*IDS, "VISIT_NUM", "VISIT_NAME", "ECG_DATE", "TEST_CODE", "TEST_NAME", "RESULT", "UNIT",
                  "NOT_DONE", "REASON_NOT_DONE"),
    fields=(
        Field("EGTESTCD", "TEST_CODE", "upper"),
        Field("EGTEST", "TEST_NAME", "text"),
        Field("EGORRES", "RESULT", "text"),
        Field("EGORRESU", "UNIT", "unit"),
        *_visit_fields("EG", "ECG_DATE"),
    ),
    required=("STUDYID", "DOMAIN", "USUBJID", "EGSEQ", "EGTESTCD", "EGTEST"),
    extras=("EGDY",),
    sort=("EGTESTCD", "VISITNUM", "EGDTC"),
    study_days=(("EGDTC", "EGDY"),),
    findings=Findings(
        conversions={
            **{(t, "msec"): ("msec", 1.0, 0, 0.0) for t in ("PRAG", "QRSAG", "QTAG", "QTCFAG")},
            **{(t, "sec"): ("msec", 1000.0, 0, 0.0) for t in ("PRAG", "QRSAG", "QTAG", "QTCFAG")},
            ("EGHRMN", "beats/min"): ("beats/min", 1.0, 0, 0.0),
        },
        result_codes={"INTP": codes({"NORMAL": "NORMAL", "ABNORMAL": "ABNORMAL"})},
    ),
    labels={"EGTESTCD": "ECG Test or Examination Short Name", "EGTEST": "ECG Test or Examination Name",
            "EGDTC": "Date/Time of ECG", "EGDY": "Study Day of ECG"},
    icon="plot",
    about="converts intervals to msec, codes the interpretation (INTP), sets EGSTAT for ECGs not done, "
          "EGSEQ, EGDY and EGBLFL on the last non-missing result on or before RFSTDTC.",
)


# ---- PE: physical examination --------------------------------------------------------------

def _pe_row(rec: dict[str, Any], r: dict[str, Any], d: dict[str, Any] | None, notes: _Notes) -> dict[str, Any]:
    if rec["PESTAT"] == "NOT DONE":
        rec["PEORRES"] = rec["PESTRESC"] = rec["PECLSIG"] = None
        return rec
    status = _clean_upper(r.get("RESULT"))
    if status == "NORMAL":
        rec["PEORRES"], rec["PESTRESC"], rec["PECLSIG"] = "NORMAL", "NORMAL", None
    elif status == "ABNORMAL":
        rec["PEORRES"] = _clean_text(r.get("FINDING")) or "ABNORMAL"
        rec["PESTRESC"] = "ABNORMAL"
        rec["PECLSIG"] = _normalize_yn(r.get("CLIN_SIG"), allow_blank=True)
    elif status is not None:
        notes.add("examination result(s) neither Normal nor Abnormal", status)
        rec["PEORRES"] = rec["PESTRESC"] = status
    return rec


def _pe_checks(data: Table) -> list[str]:
    out: list[str] = []
    no_sig = sum(1 for s, c in zip(data["PESTRESC"], data["PECLSIG"]) if s == "ABNORMAL" and is_missing(c))
    sig_normal = sum(1 for s, c in zip(data["PESTRESC"], data["PECLSIG"]) if s == "NORMAL" and not is_missing(c))
    if no_sig:
        out.append(f"PECLSIG is missing for {no_sig} ABNORMAL finding(s)")
    if sig_normal:
        out.append(f"PECLSIG is filled for {sig_normal} NORMAL finding(s)")
    return out


PE = DomainSpec(
    "PE", "Physical Examination", "findings",
    raw_required=(*IDS, "VISIT_NUM", "VISIT_NAME", "EXAM_DATE", "BODY_SYSTEM", "RESULT", "FINDING", "CLIN_SIG",
                  "NOT_DONE", "REASON_NOT_DONE"),
    fields=(
        Field("PETESTCD", value="PHYSEXAM", kind="const"),
        Field("PETEST", value="Physical Examination", kind="const"),
        Field("PELOC", "BODY_SYSTEM", "code", codes({
            "SKIN": "SKIN", "DERMATOLOGICAL": "SKIN", "HEART": "HEART", "CARDIOVASCULAR": "HEART",
            "LUNG": "LUNG", "LUNGS": "LUNG", "RESPIRATORY": "LUNG", "ABDOMEN": "ABDOMEN", "ABDOMINAL": "ABDOMEN",
            "NEUROLOGICAL": "NERVOUS SYSTEM", "NERVOUS SYSTEM": "NERVOUS SYSTEM",
        })),
        Field("PEORRES", "RESULT", "text"),
        *_visit_fields("PE", "EXAM_DATE"),
    ),
    required=("STUDYID", "DOMAIN", "USUBJID", "PESEQ", "PETESTCD", "PETEST", "PELOC"),
    extras=("PEDY",),
    sort=("PELOC", "VISITNUM", "PEDTC"),
    study_days=(("PEDTC", "PEDY"),),
    findings=Findings(baseline_by=("PELOC",)),
    row_hook=_pe_row, checks=_pe_checks,
    labels={"PETEST": "Body System Examined", "PEDTC": "Date/Time of Examination", "PEDY": "Study Day of Examination",
            "PELOC": "Location of Physical Exam Finding"},
    icon="eye",
    about="records each body system as PHYSEXAM by location (PELOC) with the finding text, NORMAL/ABNORMAL and clinical "
          "significance, PESEQ, PEDY and PEBLFL per location.",
)


# ---- QS: questionnaires (PHQ-9) ------------------------------------------------------------

PHQ9_ITEMS = {
    "PHQ901": "PHQ9-Little Interest or Pleasure",
    "PHQ902": "PHQ9-Feeling Down or Depressed",
    "PHQ903": "PHQ9-Trouble Sleeping",
    "PHQ904": "PHQ9-Feeling Tired",
    "PHQ905": "PHQ9-Poor Appetite or Overeating",
    "PHQ906": "PHQ9-Feeling Bad About Yourself",
    "PHQ907": "PHQ9-Trouble Concentrating",
    "PHQ908": "PHQ9-Moving or Speaking Slowly",
    "PHQ909": "PHQ9-Thoughts of Self-Harm",
}
PHQ9_TOTAL = ("PHQ9TOT", "PHQ9-Total Score")
PHQ9_SCORES = codes({
    "NOT AT ALL": 0, "SEVERAL DAYS": 1, "MORE THAN HALF THE DAYS": 2, "NEARLY EVERY DAY": 3,
    "0": 0, "1": 1, "2": 2, "3": 3,
})


def _qs_totals(recs: list[dict[str, Any]], refs: list[Any], notes: _Notes) -> tuple[list[dict[str, Any]], list[Any]]:
    """Add one derived PHQ-9 total (QSDRVFL=Y) per subject and visit with all nine items scored."""
    groups: dict[tuple[Any, ...], list[int]] = {}
    for i, x in enumerate(recs):
        if x["QSCAT"] == "PHQ-9" and x["QSTESTCD"] in PHQ9_ITEMS:
            groups.setdefault((x["STUDYID"], x["USUBJID"], x["VISITNUM"]), []).append(i)
    for key, idx in groups.items():
        scores = {recs[i]["QSTESTCD"]: recs[i]["QSSTRESN"] for i in idx}
        if set(scores) != set(PHQ9_ITEMS) or any(v is None for v in scores.values()):
            notes.add("subject visit(s) without a PHQ-9 total (not all nine items scored)", f"{key[1]} visit {key[2]}")
            continue
        first = recs[idx[0]]
        total = float(sum(scores.values()))
        rec = dict.fromkeys(first)
        rec.update(
            STUDYID=first["STUDYID"], DOMAIN="QS", USUBJID=first["USUBJID"],
            QSTESTCD=PHQ9_TOTAL[0], QSTEST=PHQ9_TOTAL[1], QSCAT="PHQ-9",
            QSORRES=_fmt_number(total), QSSTRESC=_fmt_number(total), QSSTRESN=total, QSDRVFL="Y",
            VISITNUM=first["VISITNUM"], VISIT=first["VISIT"], QSDTC=first["QSDTC"],
        )
        recs.append(rec)
        refs.append(refs[idx[0]])
    return recs, refs


def _qs_checks(data: Table) -> list[str]:
    out: list[str] = []
    items: dict[tuple[Any, Any], float] = {}
    totals: dict[tuple[Any, Any], float | None] = {}
    bad_drv = 0
    for u, v, cd, n, drv in zip(data["USUBJID"], data["VISITNUM"], data["QSTESTCD"], data["QSSTRESN"], data["QSDRVFL"]):
        key = (u, str(v))
        if cd == PHQ9_TOTAL[0]:
            totals[key] = _safe_float(n)
            bad_drv += drv != "Y"
        else:
            bad_drv += drv == "Y"
            f = _safe_float(n)
            if f is not None:
                items[key] = items.get(key, 0.0) + f
    wrong = sorted(k for k, t in totals.items() if t is None or abs(items.get(k, 0.0) - t) > 1e-9)
    if wrong:
        out.append(f"PHQ-9 total does not equal the sum of its items for {len(wrong)} visit(s), e.g. {wrong[0][0]}")
    if bad_drv:
        out.append(f"QSDRVFL must be Y exactly on derived totals ({bad_drv} record(s) differ)")
    return out


QS = DomainSpec(
    "QS", "Questionnaires", "findings",
    raw_required=(*IDS, "VISIT_NUM", "VISIT_NAME", "QS_DATE", "QUESTIONNAIRE", "ITEM_CODE", "ITEM_TEXT", "RESPONSE",
                  "NOT_DONE", "REASON_NOT_DONE"),
    fields=(
        Field("QSTESTCD", "ITEM_CODE", "upper"),
        Field("QSTEST", "ITEM_TEXT", "text"),
        Field("QSCAT", "QUESTIONNAIRE", "upper"),
        Field("QSORRES", "RESPONSE", "text"),
        *_visit_fields("QS", "QS_DATE"),
    ),
    required=("STUDYID", "DOMAIN", "USUBJID", "QSSEQ", "QSTESTCD", "QSTEST", "QSCAT"),
    extras=("QSDY",),
    sort=("QSCAT", "VISITNUM", "QSTESTCD"),
    study_days=(("QSDTC", "QSDY"),),
    findings=Findings(result_codes={"*": PHQ9_SCORES}),
    table_hook=_qs_totals, checks=_qs_checks,
    labels={"QSTESTCD": "Question Short Name", "QSTEST": "Question Name", "QSCAT": "Category of Question",
            "QSDTC": "Date/Time of Finding", "QSDY": "Study Day of Finding"},
    icon="query",
    about="scores PHQ-9 responses 0-3 (QSSTRESN), derives the total score (QSDRVFL=Y) when all nine items are answered, "
          "QSSEQ, QSDY and QSBLFL.",
)


# ---- SC: subject characteristics -----------------------------------------------------------

SC_TESTS = {"EDULEVEL": "Level of Education Attained", "MARISTAT": "Marital Status", "CHILDPOT": "Childbearing Potential"}


def _sc_row(rec: dict[str, Any], r: dict[str, Any], d: dict[str, Any] | None, notes: _Notes) -> dict[str, Any]:
    rec["SCTEST"] = SC_TESTS.get(rec["SCTESTCD"] or "", rec["SCTEST"])
    if rec["SCTESTCD"] == "CHILDPOT" and d is not None and d.get("SEX") == "M":
        notes.add("male subject(s) with a childbearing potential record", rec["USUBJID"])
    return rec


def _sc_checks(data: Table) -> list[str]:
    dups = data.duplicated(["USUBJID", "SCTESTCD"])
    if not any(dups):
        return []
    i = dups.index(True)
    return [f"SC has more than one record per subject and SCTESTCD, e.g. {data['USUBJID'][i]} {data['SCTESTCD'][i]}"]


SC = DomainSpec(
    "SC", "Subject Characteristics", "findings",
    raw_required=(*IDS, "CHARACTERISTIC", "RESULT", "COLLECTION_DATE"),
    fields=(
        Field("SCTESTCD", "CHARACTERISTIC", "code", codes({
            "EDUCATION": "EDULEVEL", "EDUCATION LEVEL": "EDULEVEL", "HIGHEST EDUCATION LEVEL": "EDULEVEL",
            "MARITAL STATUS": "MARISTAT", "CHILDBEARING POTENTIAL": "CHILDPOT",
        })),
        Field("SCTEST", "CHARACTERISTIC", "text"),
        Field("SCORRES", "RESULT", "text"),
        Field("SCDTC", "COLLECTION_DATE", "iso"),
    ),
    required=("STUDYID", "DOMAIN", "USUBJID", "SCSEQ", "SCTESTCD", "SCTEST", "SCORRES"),
    extras=("SCDY",),
    sort=("SCTESTCD",),
    study_days=(("SCDTC", "SCDY"),),
    findings=Findings(
        result_codes={"CHILDPOT": codes({"YES": "Y", "Y": "Y", "NO": "N", "N": "N"})},
        baseline=False, not_done=None, reason=None,
    ),
    row_hook=_sc_row, checks=_sc_checks, dm_vars=("SEX",),
    labels={"SCTESTCD": "Subject Characteristic Short Name", "SCTEST": "Subject Characteristic",
            "SCDTC": "Date/Time of Collection", "SCDY": "Study Day of Collection"},
    icon="users",
    about="codes each characteristic (SCTESTCD), standardizes results (Y/N for childbearing potential), SCSEQ and SCDY.",
)


# ---- IE: inclusion / exclusion criteria not met --------------------------------------------

def _ie_row(rec: dict[str, Any], r: dict[str, Any], d: dict[str, Any] | None, notes: _Notes) -> dict[str, Any] | None:
    # IE holds only exceptions: an inclusion criterion answered N or an exclusion criterion answered Y
    answer = rec["IEORRES"]
    if (rec["IECAT"], answer) not in (("INCLUSION", "N"), ("EXCLUSION", "Y")):
        if answer not in ("Y", "N"):
            notes.add("criteria without a Y/N answer", f"{rec['USUBJID']} {rec['IETESTCD']}")
        return None
    rec["IESTRESC"] = answer
    return rec


def _ie_checks(data: Table) -> list[str]:
    bad = sum(
        1 for cat, res in zip(data["IECAT"], data["IEORRES"])
        if (cat, res) not in (("INCLUSION", "N"), ("EXCLUSION", "Y"))
    )
    return [f"{bad} record(s) are not exceptions (INCLUSION must be N, EXCLUSION must be Y)"] if bad else []


IE = DomainSpec(
    "IE", "Inclusion/Exclusion Criteria Not Met", "findings",
    raw_required=(*IDS, "CRITERION_ID", "CRITERION_TEXT", "CRITERION_TYPE", "ANSWER", "ASSESSMENT_DATE"),
    fields=(
        Field("IETESTCD", "CRITERION_ID", "upper"),
        Field("IETEST", "CRITERION_TEXT", "text"),
        Field("IECAT", "CRITERION_TYPE", "code", codes({
            "INCLUSION": "INCLUSION", "INC": "INCLUSION", "EXCLUSION": "EXCLUSION", "EXC": "EXCLUSION",
        })),
        Field("IEORRES", "ANSWER", "yn"),
        Field("EPOCH", value="SCREENING", kind="const"),
        Field("IEDTC", "ASSESSMENT_DATE", "iso"),
    ),
    required=("STUDYID", "DOMAIN", "USUBJID", "IESEQ", "IETESTCD", "IETEST", "IECAT", "IEORRES"),
    extras=("IEDY",),
    sort=("IECAT", "IETESTCD"),
    rank={"IECAT": ("INCLUSION", "EXCLUSION")},
    study_days=(("IEDTC", "IEDY"),),
    row_hook=_ie_row, checks=_ie_checks,
    labels={"IETESTCD": "Inclusion/Exclusion Criterion Short Name", "IETEST": "Inclusion/Exclusion Criterion",
            "IECAT": "Inclusion/Exclusion Category", "IEORRES": "I/E Criterion Original Result",
            "IESTRESC": "I/E Criterion Result in Std Format", "IEDTC": "Date/Time of Collection"},
    icon="check",
    about="keeps only the criteria not met (inclusion answered N, exclusion answered Y), IESEQ, EPOCH and IEDY.",
)


# ---- SV: subject visits --------------------------------------------------------------------

#: Planned study day of each scheduled visit (VISITDY).
VISIT_PLAN = {1: -7, 2: 1, 3: 29, 4: 57}


def _sv_row(rec: dict[str, Any], r: dict[str, Any], d: dict[str, Any] | None, notes: _Notes) -> dict[str, Any]:
    unscheduled = _normalize_yn(r.get("UNSCHEDULED"), allow_blank=True) == "Y"
    vnum = rec["VISITNUM"]
    rec["SVENDTC"] = rec["SVSTDTC"]
    if unscheduled:
        rec["VISITDY"] = None
        rec["SVUPDES"] = _clean_text(r.get("VISIT_REASON"))
    else:
        rec["VISITDY"] = VISIT_PLAN.get(int(vnum)) if isinstance(vnum, (int, float)) and float(vnum).is_integer() else None
        if rec["VISITDY"] is None:
            notes.add("scheduled visit(s) not in the visit plan", f"{rec['VISIT']} ({vnum})")
    return rec


def _sv_checks(data: Table) -> list[str]:
    out: list[str] = []
    no_desc = sum(
        1 for v, desc in zip(data["VISITNUM"], data["SVUPDES"])
        if _safe_float(v) is not None and not float(_safe_float(v)).is_integer() and is_missing(desc)
    )
    if no_desc:
        out.append(f"SVUPDES is missing for {no_desc} unscheduled visit(s)")
    return out


SV = DomainSpec(
    "SV", "Subject Visits", "special",
    raw_required=(*IDS, "VISIT_NUM", "VISIT_NAME", "VISIT_DATE", "UNSCHEDULED", "VISIT_REASON"),
    fields=(
        Field("VISITNUM", "VISIT_NUM", "num"),
        Field("VISIT", "VISIT_NAME", "upper"),
        Field("SVSTDTC", "VISIT_DATE", "iso"),
    ),
    required=("STUDYID", "DOMAIN", "USUBJID", "VISITNUM", "VISIT", "SVSTDTC"),
    extras=("SVSTDY", "SVENDY"),
    sort=("VISITNUM",),
    study_days=(("SVSTDTC", "SVSTDY"), ("SVENDTC", "SVENDY")),
    epoch_from="SVSTDTC",
    row_hook=_sv_row, checks=_sv_checks,
    labels={"SVSTDTC": "Start Date/Time of Visit", "SVENDTC": "End Date/Time of Visit",
            "SVSTDY": "Study Day of Start of Visit", "SVENDY": "Study Day of End of Visit"},
    icon="dates",
    about="one record per subject visit with the planned day (VISITDY), a description for unscheduled visits, EPOCH and study days.",
)


#: Extended domains in catalog order.
DOMAINS: dict[str, DomainSpec] = {s.domain: s for s in (DS, MH, DV, CE, HO, CM, SU, PR, VS, EG, PE, QS, SC, IE, SV)}

#: Domains grouped by SDTM general observation class (including DM / AE / EX / LB lanes).
DOMAIN_GROUPS: dict[str, tuple[str, ...]] = {
    "events": ("AE", "DS", "MH", "DV", "CE", "HO", "SV"),
    "interventions": ("EX", "CM", "SU", "PR"),
    "findings": ("LB", "VS", "EG", "PE", "QS", "SC", "IE"),
}


# ---- blocks ----------------------------------------------------------------------------------

@block(**_map_meta(DS))
def ds_from_raw(data: Table, dm: Table) -> Table:
    return map_domain(DS, data, dm)


@block(**_validate_meta(DS))
def validate_ds(data: Table) -> Table:
    return validate_domain(DS, data)


@block(**_map_meta(MH))
def mh_from_raw(data: Table, dm: Table) -> Table:
    return map_domain(MH, data, dm)


@block(**_validate_meta(MH))
def validate_mh(data: Table) -> Table:
    return validate_domain(MH, data)


@block(**_map_meta(DV))
def dv_from_raw(data: Table, dm: Table) -> Table:
    return map_domain(DV, data, dm)


@block(**_validate_meta(DV))
def validate_dv(data: Table) -> Table:
    return validate_domain(DV, data)


@block(**_map_meta(CE))
def ce_from_raw(data: Table, dm: Table) -> Table:
    return map_domain(CE, data, dm)


@block(**_validate_meta(CE))
def validate_ce(data: Table) -> Table:
    return validate_domain(CE, data)


@block(**_map_meta(HO))
def ho_from_raw(data: Table, dm: Table) -> Table:
    return map_domain(HO, data, dm)


@block(**_validate_meta(HO))
def validate_ho(data: Table) -> Table:
    return validate_domain(HO, data)


@block(**_map_meta(CM))
def cm_from_raw(data: Table, dm: Table) -> Table:
    return map_domain(CM, data, dm)


@block(**_validate_meta(CM))
def validate_cm(data: Table) -> Table:
    return validate_domain(CM, data)


@block(**_map_meta(SU))
def su_from_raw(data: Table, dm: Table) -> Table:
    return map_domain(SU, data, dm)


@block(**_validate_meta(SU))
def validate_su(data: Table) -> Table:
    return validate_domain(SU, data)


@block(**_map_meta(PR))
def pr_from_raw(data: Table, dm: Table) -> Table:
    return map_domain(PR, data, dm)


@block(**_validate_meta(PR))
def validate_pr(data: Table) -> Table:
    return validate_domain(PR, data)


@block(**_map_meta(VS))
def vs_from_raw(data: Table, dm: Table) -> Table:
    return map_domain(VS, data, dm)


@block(**_validate_meta(VS))
def validate_vs(data: Table) -> Table:
    return validate_domain(VS, data)


@block(**_map_meta(EG))
def eg_from_raw(data: Table, dm: Table) -> Table:
    return map_domain(EG, data, dm)


@block(**_validate_meta(EG))
def validate_eg(data: Table) -> Table:
    return validate_domain(EG, data)


@block(**_map_meta(PE))
def pe_from_raw(data: Table, dm: Table) -> Table:
    return map_domain(PE, data, dm)


@block(**_validate_meta(PE))
def validate_pe(data: Table) -> Table:
    return validate_domain(PE, data)


@block(**_map_meta(QS))
def qs_from_raw(data: Table, dm: Table) -> Table:
    return map_domain(QS, data, dm)


@block(**_validate_meta(QS))
def validate_qs(data: Table) -> Table:
    return validate_domain(QS, data)


@block(**_map_meta(SC))
def sc_from_raw(data: Table, dm: Table) -> Table:
    return map_domain(SC, data, dm)


@block(**_validate_meta(SC))
def validate_sc(data: Table) -> Table:
    return validate_domain(SC, data)


@block(**_map_meta(IE))
def ie_from_raw(data: Table, dm: Table) -> Table:
    return map_domain(IE, data, dm)


@block(**_validate_meta(IE))
def validate_ie(data: Table) -> Table:
    return validate_domain(IE, data)


@block(**_map_meta(SV))
def sv_from_raw(data: Table, dm: Table) -> Table:
    return map_domain(SV, data, dm)


@block(**_validate_meta(SV))
def validate_sv(data: Table) -> Table:
    return validate_domain(SV, data)


#: Domain -> (mapping block, validation block).
BLOCKS: dict[str, tuple[Callable[[Table, Table], Table], Callable[[Table], Table]]] = {
    d: (globals()[f"{d.lower()}_from_raw"], globals()[f"validate_{d.lower()}"]) for d in DOMAINS
}
