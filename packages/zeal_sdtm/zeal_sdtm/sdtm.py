# SPDX-License-Identifier: MIT
"""SDTM mapping: raw synthetic EDC CSV loader and DM / AE / EX / LB mapping blocks.

Maps raw EDC CSV extracts (``raw_dm.csv``, ``raw_ae.csv``, ``raw_ex.csv``,
``raw_lb.csv``) into CDISC SDTM ``DM`` (Demographics), ``AE`` (Adverse Events),
``EX`` (Exposure) and ``LB`` (Laboratory Test Results) tables.

Scope:
- Raw synthetic EDC CSV loader with schema checks and normalization.
- ``DM`` mapping (plus ``SUPPDM`` from randomization strata and biomarkers) and
  ``AE`` mapping with MedDRA coding and seriousness criteria.
- ``EX`` mapping: treatment/dose/unit normalization, ISO 8601 dates and ``EPOCH``.
- ``LB`` mapping: original -> standard unit conversion, reference-range indicator,
  not-done status and ``LBBLFL`` (last non-missing result on or before ``RFSTDTC``).

``--SEQ`` and ``--DY`` of AE, EX and LB are separate steps (``sdtm.derive_seq`` /
``sdtm.derive_dy`` in ``zeal_sdtm.sdtm_derive``): the mapping blocks sort the records
and leave those variables empty, the validators say which step is missing, and
``map_raw_to_sdtm`` and the canvas lanes chain the steps.

SDTM dates stay as collected: partial ISO 8601 dates are kept, never imputed
(imputation belongs to ADaM: ``adam.derive_dtm``), and ``--DY`` is only derived from
complete dates with no Day 0. Date rules live in ``zeal_sdtm.iso8601``.

The 15 other domains (DS, MH, DV, CE, HO, CM, SU, PR, VS, EG, PE, QS, SC, IE, SV)
are declared in ``zeal_sdtm.sdtm_domains`` and reachable here as ``sdtm.<name>``.
Conformance rules beyond the blocking validators: ``zeal_sdtm.conformance``.
"""
from __future__ import annotations

import calendar
import datetime as dt
import functools
import json
import re
from pathlib import Path
from typing import Any

from . import iso8601
from .adam import BlockError, round_half_away, warn
from .blocks import REF, SPECS_DIR, arg, block, insert, reads
from .table import Table, blank_to_none, is_missing, to_float, to_int


class EDCLoadError(ValueError):
    """Raised when raw EDC CSV inputs are missing, empty, or malformed."""


RAW_DM_REQUIRED = [
    "STUDY_ID", "SITE_ID", "SUBJECT_ID", "AGE_YRS", "SEX_RAW", "RACE_RAW",
    "ETHNIC_RAW", "COUNTRY_ISO3", "PLANNED_ARM_CD", "PLANNED_ARM",
    "ACTUAL_ARM_CD", "ACTUAL_ARM", "CONSENT_DATE", "FIRST_DOSE_DATE",
    "LAST_VISIT_DATE", "DEATH_FLAG", "DEATH_DATE",
]

RAW_AE_REQUIRED = [
    "STUDY_ID", "SITE_ID", "SUBJECT_ID", "VERBATIM_TERM", "PREFERRED_TERM",
    "BODY_SYSTEM", "SEVERITY", "SERIOUS_FLAG", "RELATED_FLAG",
    "ACTION_TAKEN", "OUTCOME", "FATAL_FLAG", "TOX_GRADE",
    "START_DATE", "END_DATE",
]

#: Optional raw DM / AE columns (v1 extracts without them still load and map).
RAW_DM_OPTIONAL = ["INVESTIGATOR_ID"]
RAW_AE_OPTIONAL = [
    "LOWEST_LEVEL_TERM", "HIGH_LEVEL_TERM", "HIGH_LEVEL_GROUP_TERM",
    "SAE_CONGENITAL_ANOMALY", "SAE_DISABILITY", "SAE_HOSPITALIZATION",
    "SAE_LIFE_THREATENING", "SAE_MEDICALLY_IMPORTANT",
]

#: Randomization (IRT) extract: stratification factors -> SUPPDM STRATA1 / STRATA2.
RAW_RAND_REQUIRED = ["STUDY_ID", "SITE_ID", "SUBJECT_ID", "RAND_NUMBER", "RAND_DATE", "STRATUM_1", "STRATUM_2"]
#: External biomarker data transfer (eDT): BMK1 / BMK2 -> SUPPDM BMRKR1 / BMRKR2.
RAW_BIOMARKER_REQUIRED = ["STUDY_ID", "SITE_ID", "SUBJECT_ID", "SAMPLE_DATE", "MARKER", "RESULT"]

RAW_EX_REQUIRED = [
    "STUDY_ID", "SITE_ID", "SUBJECT_ID", "TREATMENT", "DOSE", "DOSE_UNIT",
    "DOSE_FORM", "ROUTE", "START_DATE", "END_DATE",
]

RAW_LB_REQUIRED = [
    "STUDY_ID", "SITE_ID", "SUBJECT_ID", "VISIT_NUM", "VISIT_NAME",
    "COLLECTION_DATE", "TEST_CODE", "TEST_NAME", "CATEGORY", "RESULT",
    "RESULT_UNIT", "REF_LOW", "REF_HIGH", "NOT_DONE", "REASON_NOT_DONE",
]

#: Core raw EDC dataset name -> (file name, required columns). DM is mandatory, AE is
#: required by default, EX and LB are loaded when present. ``raw_edc_files()`` adds
#: the extended domains (``sdtm_domains``).
RAW_EDC_FILES: dict[str, tuple[str, list[str]]] = {
    "RAW_DM": ("raw_dm.csv", RAW_DM_REQUIRED),
    "RAW_AE": ("raw_ae.csv", RAW_AE_REQUIRED),
    "RAW_EX": ("raw_ex.csv", RAW_EX_REQUIRED),
    "RAW_LB": ("raw_lb.csv", RAW_LB_REQUIRED),
    "RAW_RAND": ("raw_rand.csv", RAW_RAND_REQUIRED),
    "RAW_BIOMARKER": ("raw_biomarker.csv", RAW_BIOMARKER_REQUIRED),
}

DM_VARIABLES = [
    "STUDYID", "DOMAIN", "USUBJID", "SUBJID", "SITEID", "INVID",
    "AGE", "AGEU", "SEX", "RACE", "ETHNIC", "COUNTRY",
    "ARMCD", "ARM", "ACTARMCD", "ACTARM",
    "RFICDTC", "RFSTDTC", "RFENDTC", "DTHDTC", "DTHFL",
]

AE_VARIABLES = [
    "STUDYID", "DOMAIN", "USUBJID", "AESEQ",
    "AETERM", "AELLT", "AEDECOD", "AEHLT", "AEHLGT", "AEBODSYS", "AESOC",
    "AESEV", "AESER", "AEREL", "AEACN", "AEOUT",
    "AESCONG", "AESDISAB", "AESDTH", "AESHOSP", "AESLIFE", "AESMIE",
    "AETOXGR", "AESTDTC", "AEENDTC",
    "AESTDY", "AEENDY",
]

#: AE serious criteria -> optional raw column (AESDTH comes from FATAL_FLAG).
AE_SERIOUS_CRITERIA = {
    "AESCONG": "SAE_CONGENITAL_ANOMALY",
    "AESDISAB": "SAE_DISABILITY",
    "AESHOSP": "SAE_HOSPITALIZATION",
    "AESLIFE": "SAE_LIFE_THREATENING",
    "AESMIE": "SAE_MEDICALLY_IMPORTANT",
}

DM_LABELS = {
    "STUDYID": "Study Identifier",
    "DOMAIN": "Domain Abbreviation",
    "USUBJID": "Unique Subject Identifier",
    "SUBJID": "Subject Identifier for the Study",
    "SITEID": "Study Site Identifier",
    "INVID": "Investigator Identifier",
    "AGE": "Age",
    "AGEU": "Age Units",
    "SEX": "Sex",
    "RACE": "Race",
    "ETHNIC": "Ethnicity",
    "COUNTRY": "Country",
    "ARMCD": "Planned Arm Code",
    "ARM": "Description of Planned Arm",
    "ACTARMCD": "Actual Arm Code",
    "ACTARM": "Description of Actual Arm",
    "RFICDTC": "Date/Time of Informed Consent",
    "RFSTDTC": "Subject Reference Start Date/Time",
    "RFENDTC": "Subject Reference End Date/Time",
    "DTHDTC": "Date/Time of Death",
    "DTHFL": "Subject Death Flag",
}

AE_LABELS = {
    "STUDYID": "Study Identifier",
    "DOMAIN": "Domain Abbreviation",
    "USUBJID": "Unique Subject Identifier",
    "AESEQ": "Sequence Number",
    "AETERM": "Reported Term for the Adverse Event",
    "AELLT": "Lowest Level Term",
    "AEDECOD": "Dictionary-Derived Term",
    "AEHLT": "High Level Term",
    "AEHLGT": "High Level Group Term",
    "AEBODSYS": "Body System or Organ Class",
    "AESOC": "Primary System Organ Class",
    "AESEV": "Severity/Intensity",
    "AESER": "Serious Event",
    "AEREL": "Causality",
    "AEACN": "Action Taken with Study Treatment",
    "AEOUT": "Outcome of Adverse Event",
    "AESCONG": "Congenital Anomaly or Birth Defect",
    "AESDISAB": "Persist or Signif Disability/Incapacity",
    "AESDTH": "Results in Death",
    "AESHOSP": "Requires or Prolongs Hospitalization",
    "AESLIFE": "Is Life Threatening",
    "AESMIE": "Other Medically Important Serious Event",
    "AETOXGR": "Standard Toxicity Grade",
    "AESTDTC": "Start Date/Time of Adverse Event",
    "AEENDTC": "End Date/Time of Adverse Event",
    "AESTDY": "Study Day of Start of Adverse Event",
    "AEENDY": "Study Day of End of Adverse Event",
}

SUPPDM_VARIABLES = ["STUDYID", "RDOMAIN", "USUBJID", "IDVAR", "IDVARVAL", "QNAM", "QLABEL", "QVAL", "QORIG"]
SUPPDM_LABELS = {
    "STUDYID": "Study Identifier",
    "RDOMAIN": "Related Domain Abbreviation",
    "USUBJID": "Unique Subject Identifier",
    "IDVAR": "Identifying Variable",
    "IDVARVAL": "Identifying Variable Value",
    "QNAM": "Qualifier Variable Name",
    "QLABEL": "Qualifier Variable Label",
    "QVAL": "Data Value",
    "QORIG": "Origin",
}

#: SDTMIG Req/Exp variables from specs/sdtm.json plus the Permissible study days.
EX_VARIABLES = [
    "STUDYID", "DOMAIN", "USUBJID", "EXSEQ",
    "EXTRT", "EXDOSE", "EXDOSU", "EXDOSFRM", "EXROUTE",
    "EXSTDTC", "EXENDTC", "EPOCH",
    "EXSTDY", "EXENDY",
]

LB_VARIABLES = [
    "STUDYID", "DOMAIN", "USUBJID", "LBSEQ",
    "LBTESTCD", "LBTEST", "LBCAT",
    "LBORRES", "LBORRESU", "LBORNRLO", "LBORNRHI",
    "LBSTRESC", "LBSTRESN", "LBSTRESU", "LBSTNRLO", "LBSTNRHI",
    "LBNRIND", "LBSTAT", "LBREASND", "LBBLFL",
    "VISITNUM", "VISIT", "LBDTC",
    "LBDY",
]

EX_LABELS = {
    "STUDYID": "Study Identifier",
    "DOMAIN": "Domain Abbreviation",
    "USUBJID": "Unique Subject Identifier",
    "EXSEQ": "Sequence Number",
    "EXTRT": "Name of Treatment",
    "EXDOSE": "Dose",
    "EXDOSU": "Dose Units",
    "EXDOSFRM": "Dose Form",
    "EXROUTE": "Route of Administration",
    "EXSTDTC": "Start Date/Time of Treatment",
    "EXENDTC": "End Date/Time of Treatment",
    "EPOCH": "Epoch",
    "EXSTDY": "Study Day of Start of Treatment",
    "EXENDY": "Study Day of End of Treatment",
}

LB_LABELS = {
    "STUDYID": "Study Identifier",
    "DOMAIN": "Domain Abbreviation",
    "USUBJID": "Unique Subject Identifier",
    "LBSEQ": "Sequence Number",
    "LBTESTCD": "Lab Test or Examination Short Name",
    "LBTEST": "Lab Test or Examination Name",
    "LBCAT": "Category for Lab Test",
    "LBORRES": "Result or Finding in Original Units",
    "LBORRESU": "Original Units",
    "LBORNRLO": "Reference Range Lower Limit in Orig Unit",
    "LBORNRHI": "Reference Range Upper Limit in Orig Unit",
    "LBSTRESC": "Character Result/Finding in Std Format",
    "LBSTRESN": "Numeric Result/Finding in Standard Units",
    "LBSTRESU": "Standard Units",
    "LBSTNRLO": "Reference Range Lower Limit-Std Units",
    "LBSTNRHI": "Reference Range Upper Limit-Std Units",
    "LBNRIND": "Reference Range Indicator",
    "LBSTAT": "Completion Status",
    "LBREASND": "Reason Test Not Done",
    "LBBLFL": "Baseline Flag",
    "VISITNUM": "Visit Number",
    "VISIT": "Visit Name",
    "LBDTC": "Date/Time of Specimen Collection",
    "LBDY": "Study Day of Specimen Collection",
}

#: Lab test catalog: LBTESTCD -> (LBTEST, LBCAT).
LB_TESTS: dict[str, tuple[str, str]] = {
    "ALT": ("Alanine Aminotransferase", "CHEMISTRY"),
    "CREAT": ("Creatinine", "CHEMISTRY"),
    "HGB": ("Hemoglobin", "HEMATOLOGY"),
}

#: (LBTESTCD, original unit) -> (standard unit, multiplicative factor, decimals for LBSTRESN).
LB_CONVERSIONS: dict[tuple[str, str], tuple[str, float, int]] = {
    ("ALT", "U/L"): ("U/L", 1.0, 0),
    ("CREAT", "mg/dL"): ("umol/L", 88.42, 1),
    ("CREAT", "umol/L"): ("umol/L", 1.0, 1),
    ("HGB", "g/dL"): ("g/L", 10.0, 0),
    ("HGB", "g/L"): ("g/L", 1.0, 0),
}

#: Case-insensitive spellings of collected units -> CDISC UNIT submission values.
_UNIT_MAP = {
    "U/L": "U/L",
    "MG/DL": "mg/dL",
    "G/DL": "g/dL",
    "G/L": "g/L",
    "UMOL/L": "umol/L",
    "µMOL/L": "umol/L",
    "MG": "mg",
    "MILLIGRAM": "mg",
    "MILLIGRAMS": "mg",
}

#: Actual-arm codes of subjects who must not have exposure records.
_UNTREATED_ARMCD = {"SCRNFAIL", "NOTTRT", "NOTASSGN"}

_SEX_MAP = {
    "M": "M", "MALE": "M",
    "F": "F", "FEMALE": "F",
    "U": "U", "UNKNOWN": "U", "UNDIFFERENTIATED": "U",
}

_YN_MAP = {
    "Y": "Y", "YES": "Y", "TRUE": "Y", "1": "Y",
    "N": "N", "NO": "N", "FALSE": "N", "0": "N",
}

_SEV_MAP = {
    "MILD": "MILD", "GRADE 1": "MILD", "1": "MILD",
    "MODERATE": "MODERATE", "MOD": "MODERATE", "GRADE 2": "MODERATE", "2": "MODERATE",
    "SEVERE": "SEVERE", "SEV": "SEVERE", "GRADE 3": "SEVERE", "3": "SEVERE", "4": "SEVERE", "5": "SEVERE",
}


def _clean_text(val: Any) -> str | None:
    if is_missing(val):
        return None
    return str(val).strip()


def _clean_upper(val: Any) -> str | None:
    txt = _clean_text(val)
    return txt.upper() if txt is not None else None


def _normalize_sex(val: Any) -> str:
    code = _clean_upper(val)
    if code is None:
        return "U"
    return _SEX_MAP.get(code, code)


def _normalize_yn(val: Any, *, allow_blank: bool = False) -> str | None:
    code = _clean_upper(val)
    if code is None:
        return None if allow_blank else "N"
    return _YN_MAP.get(code, code)


def _normalize_severity(val: Any) -> str | None:
    code = _clean_upper(val)
    if code is None:
        return None
    return _SEV_MAP.get(code, code)


def _build_usubjid(study_id: str | None, site_id: str | None, subject_id: str | None) -> str:
    parts = [p for p in (study_id, site_id, subject_id) if p]
    return "-".join(parts)


def _need_raw(table: Table, required: list[str], name: str) -> None:
    missing = [c for c in required if c not in table]
    if missing:
        raise EDCLoadError(f"{name} is missing required raw EDC columns: {', '.join(missing)}")


# ---- Raw EDC CSV loader ----------------------------------------------------------------------

def raw_edc_files() -> dict[str, tuple[str, list[str]]]:
    """All raw EDC extracts: ``{RAW_XX: (file name, required columns)}`` for the 19 mapped domains."""
    from .sdtm_domains import DOMAINS

    out = dict(RAW_EDC_FILES)
    out.update({s.raw_name: (s.raw_file, list(s.raw_required)) for s in DOMAINS.values()})
    return out


def sdtm_domain_codes() -> list[str]:
    """Codes of every SDTM domain mapped from raw EDC, in pipeline order (DM, AE, EX, LB, ...)."""
    from .sdtm_domains import DOMAINS

    return ["DM", "AE", "EX", "LB", *DOMAINS]


def sdtm_dataset_codes() -> list[str]:
    """Every SDTM dataset mapped from raw EDC: the 19 domains plus SUPPDM (after DM)."""
    codes = sdtm_domain_codes()
    return [codes[0], "SUPPDM", *codes[1:]]


def load_raw_edc_csv(path: str | Path, domain_hint: str | None = None) -> Table:
    """Load a single raw synthetic EDC CSV file into a ``Table``.

    When the dataset name (``domain_hint`` or the file stem, upper-cased) is a
    known raw EDC extract (``RAW_DM``, ``RAW_AE``, ``RAW_EX``, ``RAW_LB``, ``RAW_CM``, ...)
    its required columns are checked.
    """
    p = Path(path)
    if not p.is_file():
        raise EDCLoadError(f"Raw EDC CSV file not found: {p}")
    name = (domain_hint or p.stem).upper()
    table = Table.from_csv(p, dataset=name)
    if table.ncols == 0:
        raise EDCLoadError(f"Raw EDC CSV file has no header columns: {p.name}")
    if table.nrows == 0:
        raise EDCLoadError(f"Raw EDC CSV file has no data rows: {p.name}")
    known = raw_edc_files()
    if name in known:
        _need_raw(table, known[name][1], p.name)
    return table


def load_raw_edc(
    folder: str | Path,
    *,
    require_ae: bool = True,
    require_ex: bool = False,
    require_lb: bool = False,
    require: tuple[str, ...] | list[str] = (),
    extracts: str | tuple[str, ...] | list[str] = "v1",
) -> dict[str, Table]:
    """Load raw EDC extracts from ``folder``.

    ``raw_dm.csv`` is always required and ``raw_ae.csv`` is required unless
    ``require_ae=False``; ``require_ex`` / ``require_lb`` or ``require=("CM", "VS")``
    make other extracts mandatory.

    ``extracts`` says which optional extracts to load: ``"v1"`` (the default, as in
    version 1: demographics and adverse events only, plus the required ones),
    ``"all"`` (every known extract present: ``raw_ex.csv``, ``raw_lb.csv``,
    ``raw_cm.csv``, ...) or a list of names (``("EX", "LB")``). The study loaders
    (``fixtures.read_raw_edc_fixtures``, ``ingest.ingest_raw_edc``, the CLI and the
    server) load them all.
    """
    from .sdtm_domains import DOMAINS

    root = Path(folder)
    if not root.is_dir():
        raise EDCLoadError(f"Raw EDC folder not found: {root}")
    must = {"RAW_DM"} | {f"RAW_{d.upper().removeprefix('RAW_')}" for d in require}
    must |= {n for n, flag in (("RAW_AE", require_ae), ("RAW_EX", require_ex), ("RAW_LB", require_lb)) if flag}
    what = {"RAW_DM": "demographics", "RAW_AE": "adverse events", "RAW_EX": "exposure", "RAW_LB": "laboratory",
            "RAW_RAND": "randomization", "RAW_BIOMARKER": "biomarker"}
    what.update({sp.raw_name: sp.title.lower() for sp in DOMAINS.values()})
    files = raw_edc_files()
    unknown = sorted(must - set(files))
    if unknown:
        raise EDCLoadError(f"Unknown raw EDC extract(s): {', '.join(unknown)}")
    if isinstance(extracts, str) and extracts.lower() == "all":
        wanted = set(files)
    elif isinstance(extracts, str) and extracts.lower() == "v1":
        wanted = {"RAW_DM", "RAW_AE"}
    else:
        names = [extracts] if isinstance(extracts, str) else list(extracts)
        wanted = {f"RAW_{str(d).upper().removeprefix('RAW_')}" for d in names} | {"RAW_DM", "RAW_AE"}
        bad = sorted(wanted - set(files))
        if bad:
            raise EDCLoadError(f"Unknown raw EDC extract(s): {', '.join(bad)}")
    wanted |= must
    out: dict[str, Table] = {}
    for name, (fname, _) in files.items():
        path = root / fname
        if path.is_file() and name in wanted:
            out[name] = load_raw_edc_csv(path, domain_hint=name)
        elif name in must:
            raise EDCLoadError(f"Missing required raw EDC {what[name]} file: {path}")
    return out


# ---- shared SDTM helpers (spec, ISO 8601 dates, numbers, DM linkage) -------------------------

@functools.lru_cache(maxsize=1)
def _sdtm_spec_text() -> str:
    return (SPECS_DIR / "sdtm.json").read_text(encoding="utf-8")


def sdtm_domain_spec(domain: str) -> dict[str, Any]:
    """Return a fresh copy of the ``specs/sdtm.json`` entry for one SDTM domain."""
    return json.loads(_sdtm_spec_text())["domains"][domain.upper()]


@functools.lru_cache(maxsize=1)
def _iso_regex() -> re.Pattern[str]:
    return re.compile(json.loads(_sdtm_spec_text())["iso8601"]["pattern"])


_MONTHS = {m.upper(): i for i, m in enumerate(calendar.month_abbr) if m}
_UNK_DAY = {"UN", "UK", "UNK", "XX"}
_UNK_MONTH = {"UNK", "UN", "UK", "XXX"}
# DDMONYYYY / DD-MON-YYYY / DD MON YYYY with optional HH:MM[:SS]; UN/UNK day or month -> partial date
_DMY = re.compile(
    r"^(\d{1,2}|UNK?|UK|XX)[-/ ]?([A-Z]{3}|UNK?|UK|XXX)[-/ ]?(\d{4})"
    r"(?:[ T:](\d{2}):(\d{2})(?::(\d{2}))?)?$",
    re.I,
)


def to_iso8601(val: Any) -> str | None:
    """Normalize a collected raw EDC date to an SDTM ISO 8601 ``--DTC`` string.

    ISO 8601 text (complete or partial) is kept as is (a space before the time
    becomes ``T``). ``DDMONYYYY`` style dates (``05MAR2025``, ``05-Mar-2025 09:30``)
    are converted, with ``UN``/``UNK`` day or month giving a partial date
    (``UNMAR2025`` -> ``2025-03``). Partial dates are never imputed. Text that
    cannot be read is returned unchanged so SDTM validation reports it.
    """
    txt = _clean_text(val)
    if txt is None:
        return None
    iso_like = re.sub(r"^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2})", r"\1T\2", txt)
    if _iso_regex().match(iso_like):
        return iso_like
    m = _DMY.match(txt)
    if not m:
        return txt
    day, mon, year, hh, mi, ss = m.groups()
    mon_u, day_u = mon.upper(), day.upper()
    if mon_u in _UNK_MONTH:
        return year
    if mon_u not in _MONTHS:
        return txt
    out = f"{year}-{_MONTHS[mon_u]:02d}"
    if day_u in _UNK_DAY:
        return out
    out += f"-{int(day):02d}"
    if hh is not None:
        out += f"T{hh}:{mi}" + (f":{ss}" if ss is not None else "")
    return out


def iso8601_ok(val: Any) -> bool:
    """True if ``val`` is missing or a calendar-valid complete/partial ISO 8601 date(time)."""
    return iso8601.is_valid(val)


def _dtc_parts(val: Any) -> tuple[dt.datetime, bool] | None:
    """``(datetime, has_time)`` for a complete, valid ISO 8601 date; ``None`` if partial/invalid."""
    p = iso8601.parse_or_none(val)
    if p is None or not p.has_date:
        return None
    return iso8601.impute(p.text, date=None, time="first").value, p.has_time  # type: ignore[return-value]


def sdtm_study_day(dtc: Any, ref: Any) -> int | None:
    """SDTM ``--DY`` from a ``--DTC`` and ``RFSTDTC``: no day 0, complete dates only.

    Uses the same rule as ADaM (``adam.study_day_scalar``) so SDTM and ADaM study
    days agree; partial or invalid dates give ``None`` instead of being imputed.
    """
    return iso8601.study_day(dtc, ref)


def dtc_on_or_before(dtc: Any, ref: Any) -> bool | None:
    """Compare two ``--DTC`` values; ``None`` when either is partial/invalid/missing.

    Dates are compared as dates; on the same day the times are compared only when
    both carry a time (a date-only collection on the reference day counts as on/before).
    """
    return iso8601.on_or_before(dtc, ref)


def _number(val: Any) -> int | float | None:
    """Parse a collected numeric value: ``int`` when whole, else ``float``; raises ``ValueError``."""
    f = to_float(val)
    if f is None:
        return None
    if f != f or f in (float("inf"), float("-inf")):
        raise ValueError(f"not a finite number: {val!r}")
    return int(f) if f.is_integer() else f


def _fmt_number(x: float | int | None) -> str | None:
    if x is None:
        return None
    return str(int(x)) if float(x).is_integer() else f"{x:.10g}"


def _dm_index(dm: Table) -> dict[tuple[str | None, str | None], dict[str, Any]]:
    """Index DM by ``(SITEID, SUBJID)`` for linking raw EDC rows to ``USUBJID``."""
    out: dict[tuple[str | None, str | None], dict[str, Any]] = {}
    for r in dm.rows():
        out[(_clean_upper(r["SITEID"]), _clean_upper(r["SUBJID"]))] = r
    return out


def _link_subject(
    r: dict[str, Any],
    dm_rows: dict[tuple[str | None, str | None], dict[str, Any]],
    unmatched: set[str],
) -> tuple[str | None, str, dict[str, Any] | None]:
    """Return ``(STUDYID, USUBJID, DM row)`` for one raw EDC row (DM values win when linked)."""
    sid = _clean_upper(r["STUDY_ID"])
    site = _clean_upper(r["SITE_ID"])
    subjid = _clean_upper(r["SUBJECT_ID"])
    d = dm_rows.get((site, subjid))
    if d is None:
        usubjid = _build_usubjid(sid, site, subjid)
        unmatched.add(usubjid)
        return sid, usubjid, None
    return (_clean_text(d.get("STUDYID")) or sid), str(d["USUBJID"]), d


def _seq_key(*vals: Any) -> tuple[Any, ...]:
    """Sort key with missing values last (strings compared as text, numbers as numbers)."""
    out: list[Any] = []
    for v in vals:
        out.append((1, "") if is_missing(v) else (0, v))
    return tuple(out)


def _ct_problems(data: Table, ct: dict[str, list[str]]) -> list[str]:
    problems: list[str] = []
    for col, allowed in ct.items():
        if col not in data:
            continue
        allowed_set = set(allowed)
        bad = sorted({str(v) for v in data[col] if not is_missing(v) and str(v) not in allowed_set})
        if bad:
            problems.append(f"{col} outside controlled terminology: {', '.join(bad[:5])}")
    return problems


def _missing_problems(data: Table, cols: list[str]) -> list[str]:
    out: list[str] = []
    for c in cols:
        n = sum(1 for v in data[c] if is_missing(v))
        if n:
            out.append(f"{c} is missing for {n} record(s)")
    return out


def _dup_key_problem(data: Table, keys: list[str], domain: str) -> str | None:
    dups = data.duplicated(keys)
    if any(dups):
        first = next(i for i, d in enumerate(dups) if d)
        example = "/".join(str(data[k][first]) for k in keys)
        return f"{domain} has {sum(dups)} duplicate record(s) for {' + '.join(keys)}, e.g. {example}"
    return None


def _iso_problems(data: Table, cols: list[str]) -> list[str]:
    out: list[str] = []
    for c in cols:
        if c not in data:
            continue
        bad = sorted({str(v) for v in data[c] if not iso8601_ok(v)})
        if bad:
            out.append(f"{c} is not ISO 8601: {', '.join(bad[:5])}")
    return out


# ---- SDTM DM mapping & validation blocks -----------------------------------------------------

@block(
    "sdtm.dm_from_raw", "Map raw EDC to SDTM DM", "sdtm",
    "Maps raw EDC subject demographics (RAW_DM) into an initial CDISC SDTM DM table: "
    "constructs USUBJID, normalizes SEX/RACE/ETHNIC/COUNTRY/DTHFL, and retains collected dates.",
    summary="SDTM DM from RAW_DM{study_id?, study }{?study_id}",
    args=[arg("study_id", "Study ID override", "text", placeholder="STUDY-001", advanced=True)],
    insert=insert(),
    reads=[reads("data", "RAW_DM", RAW_DM_REQUIRED)],
    derives=DM_VARIABLES, rows="subject", hint="dm", dataset=("DM",), stage="start", icon="subjects",
)
def dm_from_raw(data: Table, study_id: str | None = None) -> Table:
    missing = [c for c in RAW_DM_REQUIRED if c not in data]
    if missing:
        raise BlockError(f"RAW_DM is missing columns: {', '.join(missing)}")

    rows: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    dup_ids: list[str] = []
    for r in data.rows():
        sid = _clean_upper(study_id) if not is_missing(study_id) else _clean_upper(r["STUDY_ID"])
        site = _clean_upper(r["SITE_ID"])
        subjid = _clean_upper(r["SUBJECT_ID"])
        usubjid = _build_usubjid(sid, site, subjid)
        if usubjid in seen_ids:
            dup_ids.append(usubjid)
        seen_ids.add(usubjid)

        try:
            age = to_int(r["AGE_YRS"])
        except ValueError:
            raise BlockError(f"invalid AGE_YRS for subject {usubjid}: {r['AGE_YRS']!r}") from None

        dthfl_raw = _normalize_yn(r["DEATH_FLAG"], allow_blank=True)
        dthfl = "Y" if dthfl_raw == "Y" else None
        dthdtc = _clean_text(r["DEATH_DATE"])
        if dthdtc and dthfl != "Y":
            warn(f"subject {usubjid} has DEATH_DATE without DEATH_FLAG=Y")

        rows.append({
            "STUDYID": sid,
            "DOMAIN": "DM",
            "USUBJID": usubjid,
            "SUBJID": subjid,
            "SITEID": site,
            "INVID": _clean_upper(r.get("INVESTIGATOR_ID")),
            "AGE": age,
            "AGEU": "YEARS" if age is not None else None,
            "SEX": _normalize_sex(r["SEX_RAW"]),
            "RACE": _clean_upper(r["RACE_RAW"]),
            "ETHNIC": _clean_upper(r["ETHNIC_RAW"]),
            "COUNTRY": _clean_upper(r["COUNTRY_ISO3"]),
            "ARMCD": _clean_upper(r["PLANNED_ARM_CD"]),
            "ARM": _clean_text(r["PLANNED_ARM"]),
            "ACTARMCD": _clean_upper(r["ACTUAL_ARM_CD"]),
            "ACTARM": _clean_text(r["ACTUAL_ARM"]),
            "RFICDTC": _clean_text(r["CONSENT_DATE"]),
            "RFSTDTC": _clean_text(r["FIRST_DOSE_DATE"]),
            "RFENDTC": _clean_text(r["LAST_VISIT_DATE"]),
            "DTHDTC": dthdtc,
            "DTHFL": dthfl,
        })

    if dup_ids:
        raise BlockError(f"RAW_DM has duplicate subject keys: {', '.join(sorted(set(dup_ids))[:5])}")
    return Table.from_records(rows, columns=DM_VARIABLES, labels=DM_LABELS, dataset="DM")


@block(
    "sdtm.validate_dm", "Validate SDTM DM", "sdtm",
    "Checks v1 SDTM DM requirements: unique STUDYID/USUBJID, DOMAIN='DM', required variables, "
    "and controlled terminology for SEX, AGEU, RACE, ETHNIC, and DTHFL.",
    summary="Check DM keys & controlled terms",
    requires=["STUDYID", "DOMAIN", "USUBJID", "SUBJID", "SEX", "AGE", "AGEU", "COUNTRY"],
    derives=[], hint="dm", dataset=("DM",), stage="finish", icon="finish",
)
def validate_dm(data: Table) -> Table:
    spec = json.loads((SPECS_DIR / "sdtm.json").read_text(encoding="utf-8"))["domains"]["DM"]
    missing = [c for c in ("STUDYID", "DOMAIN", "USUBJID", "SUBJID", "SITEID", "SEX", "RACE", "ARMCD", "ARM") if c not in data]
    if missing:
        raise BlockError(f"DM is missing required variables: {', '.join(missing)}")
    if any(data.duplicated(["STUDYID", "USUBJID"])):
        raise BlockError("DM has more than one record per STUDYID + USUBJID")

    problems: list[str] = []
    bad_dom = sorted({str(v) for v in data["DOMAIN"] if v != "DM"})
    if bad_dom:
        problems.append(f"DOMAIN must be 'DM', found: {', '.join(bad_dom)}")

    ct = spec.get("ct", {})
    for col, allowed in ct.items():
        if col not in data:
            continue
        allowed_set = set(allowed)
        bad = sorted({str(v) for v in data[col] if not is_missing(v) and str(v) not in allowed_set})
        if bad:
            problems.append(f"{col} outside controlled terminology: {', '.join(bad[:5])}")

    if problems:
        raise BlockError("; ".join(problems))

    out = data.copy()
    out.attrs["labels"] = {k: v for k, v in DM_LABELS.items() if k in out}
    out.attrs["dataset"] = "DM"
    return out


# ---- SDTM AE mapping & validation blocks -----------------------------------------------------

@block(
    "sdtm.ae_from_raw", "Map raw EDC to SDTM AE", "sdtm",
    "Maps raw EDC adverse events (RAW_AE) into CDISC SDTM AE in record order: links USUBJID against DM, normalizes "
    "severity, flags and coded terms (MedDRA LLT/PT/HLT/HLGT/SOC) and serious criteria. AESEQ and AESTDY / AEENDY "
    "are left empty for the lane's --DY and --SEQ steps.",
    summary="SDTM AE from RAW_AE linked to {dm}",
    args=[arg("dm", "Demographics (DM)", "data", main=True)],
    insert=insert(dm=REF),
    reads=[
        reads("data", "RAW_AE", RAW_AE_REQUIRED),
        reads("dm", "DM", ["STUDYID", "USUBJID", "SITEID", "SUBJID", "RFSTDTC"]),
    ],
    derives=AE_VARIABLES, rows="any", hint="ae", dataset=("AE",), stage="start", icon="ae",
)
def ae_from_raw(data: Table, dm: Table) -> Table:
    missing = [c for c in RAW_AE_REQUIRED if c not in data]
    if missing:
        raise BlockError(f"RAW_AE is missing columns: {', '.join(missing)}")
    dm_miss = [c for c in ("USUBJID", "SITEID", "SUBJID") if c not in dm]
    if dm_miss:
        raise BlockError(f"DM is missing columns: {', '.join(dm_miss)}")

    dm_lookup: dict[tuple[str | None, str | None], dict[str, Any]] = {}
    for r in dm.rows():
        key = (_clean_upper(r["SITEID"]), _clean_upper(r["SUBJID"]))
        dm_lookup[key] = r

    has_criteria = any(col in data for col in AE_SERIOUS_CRITERIA.values())
    rows: list[dict[str, Any]] = []
    unmatched: set[str] = set()
    for r in data.rows():
        sid = _clean_upper(r["STUDY_ID"])
        site = _clean_upper(r["SITE_ID"])
        subjid = _clean_upper(r["SUBJECT_ID"])
        d = dm_lookup.get((site, subjid))
        if d is None:
            usubjid = _build_usubjid(sid, site, subjid)
            unmatched.add(usubjid)
        else:
            usubjid = str(d["USUBJID"])

        bodsys = _clean_upper(r["BODY_SYSTEM"])
        aesdth = _normalize_yn(r["FATAL_FLAG"])
        aeser = _normalize_yn(r["SERIOUS_FLAG"])
        if aesdth == "Y" and aeser != "Y":
            warn(f"fatal AE for {usubjid} was not marked serious; setting AESER=Y")
            aeser = "Y"
        criteria = {
            var: (_normalize_yn(r.get(col)) if has_criteria else None)
            for var, col in AE_SERIOUS_CRITERIA.items()
        }
        stdtc = _clean_text(r["START_DATE"])
        endtc = _clean_text(r["END_DATE"])

        rows.append({
            "STUDYID": sid,
            "DOMAIN": "AE",
            "USUBJID": usubjid,
            "AESEQ": None,
            "AETERM": _clean_text(r["VERBATIM_TERM"]),
            "AELLT": _clean_text(r.get("LOWEST_LEVEL_TERM")),
            "AEDECOD": _clean_upper(r["PREFERRED_TERM"]),
            "AEHLT": _clean_text(r.get("HIGH_LEVEL_TERM")),
            "AEHLGT": _clean_text(r.get("HIGH_LEVEL_GROUP_TERM")),
            "AEBODSYS": bodsys,
            "AESOC": bodsys,
            "AESEV": _normalize_severity(r["SEVERITY"]),
            "AESER": aeser,
            "AEREL": _normalize_yn(r["RELATED_FLAG"]),
            "AEACN": _clean_upper(r["ACTION_TAKEN"]),
            "AEOUT": _clean_upper(r["OUTCOME"]),
            "AESCONG": criteria["AESCONG"],
            "AESDISAB": criteria["AESDISAB"],
            "AESDTH": aesdth,
            "AESHOSP": criteria["AESHOSP"],
            "AESLIFE": criteria["AESLIFE"],
            "AESMIE": criteria["AESMIE"],
            "AETOXGR": _clean_text(r["TOX_GRADE"]),
            "AESTDTC": stdtc,
            "AEENDTC": endtc,
            "AESTDY": None,  # sdtm.derive_dy
            "AEENDY": None,
        })

    # SDTM record order: by subject, start date, dictionary term (raw order breaks ties);
    # AESEQ is numbered by the sdtm.derive_seq step of the lane
    rows.sort(key=lambda x: _seq_key(x["STUDYID"], x["USUBJID"], x["AESTDTC"], x["AEDECOD"]))

    if unmatched:
        warn(f"{len(unmatched)} subject(s) in RAW_AE not found in DM: {', '.join(sorted(unmatched)[:5])}")
    return Table.from_records(rows, columns=AE_VARIABLES, labels=AE_LABELS, dataset="AE")


@block(
    "sdtm.validate_ae", "Validate SDTM AE", "sdtm",
    "Checks v1 SDTM AE requirements: DOMAIN='AE', required core variables, "
    "and controlled terminology for AESEV, AESER, AESDTH, AEACN, and AEOUT.",
    summary="Check AE terms & controlled lists",
    requires=["STUDYID", "DOMAIN", "USUBJID", "AETERM", "AEDECOD", "AESEV", "AESER", "AESTDTC"],
    derives=[], hint="ae", dataset=("AE",), stage="finish", icon="finish",
)
def validate_ae(data: Table) -> Table:
    spec = json.loads((SPECS_DIR / "sdtm.json").read_text(encoding="utf-8"))["domains"]["AE"]
    missing = [c for c in ("STUDYID", "DOMAIN", "USUBJID", "AETERM", "AEDECOD", "AEBODSYS", "AESEV", "AESER", "AESTDTC") if c not in data]
    if missing:
        raise BlockError(f"AE is missing required variables: {', '.join(missing)}")

    problems: list[str] = []
    bad_dom = sorted({str(v) for v in data["DOMAIN"] if v != "AE"})
    if bad_dom:
        problems.append(f"DOMAIN must be 'AE', found: {', '.join(bad_dom)}")

    for req in ("STUDYID", "USUBJID", "AETERM", "AEDECOD"):
        na_n = sum(1 for v in data[req] if is_missing(v))
        if na_n:
            problems.append(f"{req} is missing for {na_n} record(s)")

    ct = spec.get("ct", {})
    for col, allowed in ct.items():
        if col not in data:
            continue
        allowed_set = set(allowed)
        bad = sorted({str(v) for v in data[col] if not is_missing(v) and str(v) not in allowed_set})
        if bad:
            problems.append(f"{col} outside controlled terminology: {', '.join(bad[:5])}")

    if "AESEQ" in data:
        n_seq = sum(1 for v in data["AESEQ"] if is_missing(v))
        if n_seq:
            problems.append(f"AESEQ is missing for {n_seq} record(s) (add the Sequence numbers step, sdtm.derive_seq)")
        else:
            dup = _dup_key_problem(data, spec["keys"], "AE")
            if dup:
                problems.append(dup)
    problems += _iso_problems(data, ["AESTDTC", "AEENDTC"])
    n_rev = sum(1 for a, b in zip(data["AESTDTC"], data["AEENDTC"] if "AEENDTC" in data else []) if dtc_on_or_before(a, b) is False)
    if n_rev:
        problems.append(f"AEENDTC is before AESTDTC for {n_rev} record(s)")
    crit = [c for c in (*AE_SERIOUS_CRITERIA, "AESDTH") if c in data]
    if len(crit) == len(AE_SERIOUS_CRITERIA) + 1 and any(not is_missing(v) for c in AE_SERIOUS_CRITERIA for v in data[c]):
        no_crit = yes_crit = 0
        for i, ser in enumerate(data["AESER"]):
            flags = [data[c][i] for c in crit]
            if ser == "Y" and "Y" not in flags:
                no_crit += 1
            if ser == "N" and "Y" in flags:
                yes_crit += 1
        if no_crit:
            problems.append(f"{no_crit} serious AE(s) (AESER=Y) have no serious criterion set to Y")
        if yes_crit:
            problems.append(f"{yes_crit} non-serious AE(s) (AESER=N) have a serious criterion set to Y")

    if problems:
        raise BlockError("; ".join(problems))

    out = data.copy()
    out.attrs["labels"] = {k: v for k, v in AE_LABELS.items() if k in out}
    out.attrs["dataset"] = "AE"
    return out


# ---- SDTM EX mapping & validation blocks -----------------------------------------------------

EX_DM_VARS = ["STUDYID", "USUBJID", "SITEID", "SUBJID", "RFSTDTC"]


def _normalize_unit(val: Any) -> str | None:
    txt = _clean_text(val)
    if txt is None:
        return None
    return _UNIT_MAP.get(txt.upper(), txt)


@block(
    "sdtm.ex_from_raw", "Map raw EDC to SDTM EX", "sdtm",
    "Maps raw EDC exposure (RAW_EX) into CDISC SDTM EX in record order: links USUBJID against DM, normalizes "
    "treatment, dose, unit, form and route, converts dates to ISO 8601 (partial dates kept, never imputed) "
    "and sets EPOCH. EXSEQ and EXSTDY / EXENDY are left empty for the lane's --DY and --SEQ steps.",
    summary="SDTM EX from RAW_EX linked to {dm}",
    args=[arg("dm", "Demographics (DM)", "data", main=True)],
    insert=insert(dm=REF),
    reads=[
        reads("data", "RAW_EX", RAW_EX_REQUIRED),
        reads("dm", "DM", EX_DM_VARS),
    ],
    derives=EX_VARIABLES, rows="any", hint="ex", dataset=("EX",), stage="start", icon="treatment",
)
def ex_from_raw(data: Table, dm: Table) -> Table:
    missing = [c for c in RAW_EX_REQUIRED if c not in data]
    if missing:
        raise BlockError(f"RAW_EX is missing columns: {', '.join(missing)}")
    dm_miss = [c for c in EX_DM_VARS if c not in dm]
    if dm_miss:
        raise BlockError(f"DM is missing columns: {', '.join(dm_miss)}")

    dm_rows = _dm_index(dm)
    unmatched: set[str] = set()
    untreated: set[str] = set()
    before_ref: set[str] = set()
    recs: list[dict[str, Any]] = []
    for r in data.rows():
        sid, usubjid, d = _link_subject(r, dm_rows, unmatched)
        rfstdtc = d.get("RFSTDTC") if d else None
        if d is not None and _clean_upper(d.get("ACTARMCD")) in _UNTREATED_ARMCD:
            untreated.add(usubjid)
        try:
            dose = _number(r["DOSE"])
        except ValueError:
            raise BlockError(f"invalid DOSE for subject {usubjid}: {r['DOSE']!r}") from None
        stdtc = to_iso8601(r["START_DATE"])
        endtc = to_iso8601(r["END_DATE"])
        exstdy = sdtm_study_day(stdtc, rfstdtc)
        if exstdy is not None and exstdy < 1:
            before_ref.add(usubjid)
        recs.append({
            "STUDYID": sid,
            "DOMAIN": "EX",
            "USUBJID": usubjid,
            "EXSEQ": None,
            "EXTRT": _clean_upper(r["TREATMENT"]),
            "EXDOSE": dose,
            "EXDOSU": _normalize_unit(r["DOSE_UNIT"]),
            "EXDOSFRM": _clean_upper(r["DOSE_FORM"]),
            "EXROUTE": _clean_upper(r["ROUTE"]),
            "EXSTDTC": stdtc,
            "EXENDTC": endtc,
            "EPOCH": "TREATMENT",
            "EXSTDY": None,  # sdtm.derive_dy
            "EXENDY": None,
        })

    # SDTM record order; EXSEQ is numbered by the sdtm.derive_seq step of the lane
    recs.sort(key=lambda x: _seq_key(x["STUDYID"], x["USUBJID"], x["EXSTDTC"], x["EXTRT"], x["EXENDTC"]))

    if unmatched:
        warn(f"{len(unmatched)} subject(s) in RAW_EX not found in DM: {', '.join(sorted(unmatched)[:5])}")
    if untreated:
        warn(f"{len(untreated)} subject(s) with exposure records are not treated in DM (ACTARMCD): "
             f"{', '.join(sorted(untreated)[:5])}")
    if before_ref:
        warn(f"{len(before_ref)} subject(s) have exposure starting before RFSTDTC: {', '.join(sorted(before_ref)[:5])}")
    return Table.from_records(recs, columns=EX_VARIABLES, labels=EX_LABELS, dataset="EX")


@block(
    "sdtm.validate_ex", "Validate SDTM EX", "sdtm",
    "Checks SDTM EX requirements: required variables, DOMAIN='EX', unique STUDYID/USUBJID/EXSEQ, "
    "non-negative numeric EXDOSE, ISO 8601 EXSTDTC/EXENDTC with end not before start, "
    "and controlled terminology for EXDOSU and EPOCH.",
    summary="Check EX keys, doses, dates & controlled terms",
    requires=["STUDYID", "DOMAIN", "USUBJID", "EXSEQ", "EXTRT", "EXDOSE", "EXDOSU", "EXSTDTC", "EPOCH"],
    derives=[], hint="ex", dataset=("EX",), stage="finish", icon="finish",
)
def validate_ex(data: Table) -> Table:
    spec = sdtm_domain_spec("EX")
    missing = [c for c in spec["vars"] if c not in data]
    if missing:
        raise BlockError(f"EX is missing required variables: {', '.join(missing)}")

    problems: list[str] = []
    bad_dom = sorted({str(v) for v in data["DOMAIN"] if v != "EX"})
    if bad_dom:
        problems.append(f"DOMAIN must be 'EX', found: {', '.join(bad_dom)}")
    problems += _missing_problems(data, ["STUDYID", "USUBJID", "EXTRT", "EXSTDTC"])
    n_seq = sum(1 for v in data["EXSEQ"] if is_missing(v))
    if n_seq:
        problems.append(f"EXSEQ is missing for {n_seq} record(s) (add the Sequence numbers step, sdtm.derive_seq)")
    else:
        dup = _dup_key_problem(data, spec["keys"], "EX")
        if dup:
            problems.append(dup)

    bad_seq = sorted({str(v) for v in data["EXSEQ"] if not is_missing(v) and not _is_int_like(v)})
    if bad_seq:
        problems.append(f"EXSEQ must be a whole number: {', '.join(bad_seq[:5])}")
    bad_dose: set[str] = set()
    for v in data["EXDOSE"]:
        try:
            f = to_float(v)
        except ValueError:
            bad_dose.add(str(v))
            continue
        if f is not None and (f != f or f < 0):
            bad_dose.add(str(v))
    if bad_dose:
        problems.append(f"EXDOSE must be a non-negative number: {', '.join(sorted(bad_dose)[:5])}")
    no_unit = sum(1 for d, u in zip(data["EXDOSE"], data["EXDOSU"]) if not is_missing(d) and is_missing(u))
    if no_unit:
        problems.append(f"EXDOSU is missing for {no_unit} record(s) with an EXDOSE")

    problems += _iso_problems(data, ["EXSTDTC", "EXENDTC"])
    reversed_ = [
        str(u) for u, st, en in zip(data["USUBJID"], data["EXSTDTC"], data["EXENDTC"])
        if dtc_on_or_before(st, en) is False
    ]
    if reversed_:
        problems.append(f"EXENDTC is before EXSTDTC for {len(reversed_)} record(s), e.g. {reversed_[0]}")
    problems += _ct_problems(data, spec.get("ct", {}))

    if problems:
        raise BlockError("; ".join(problems))
    return _finish(data, EX_LABELS, "EX")


# ---- SDTM LB mapping & validation blocks -----------------------------------------------------

LB_DM_VARS = ["STUDYID", "USUBJID", "SITEID", "SUBJID", "RFSTDTC"]

_CENSORED = re.compile(r"^\s*(<=|>=|<|>)\s*([-+]?\d+(?:\.\d+)?)\s*$")


def _is_int_like(v: Any) -> bool:
    try:
        return to_int(v) is not None
    except ValueError:
        return False


def _finish(data: Table, labels: dict[str, str], dataset: str) -> Table:
    out = data.copy()
    out.attrs["labels"] = {k: v for k, v in labels.items() if k in out}
    out.attrs["dataset"] = dataset
    return out


def _lb_standardize(
    testcd: str | None, orres: str | None, orresu: str | None, lo: str | None, hi: str | None,
) -> tuple[str | None, float | None, str | None, float | None, float | None, bool]:
    """Return ``(LBSTRESC, LBSTRESN, LBSTRESU, LBSTNRLO, LBSTNRHI, converted)`` for one result."""
    conv = LB_CONVERSIONS.get((testcd or "", orresu or ""))
    if orres is None:
        return None, None, None, None, None, True
    if conv is None:
        return orres, None, None, None, None, False
    unit, factor, decimals = conv

    def std(x: Any) -> float | None:
        try:
            f = to_float(x)
        except ValueError:
            return None
        return None if f is None else round_half_away(f * factor, decimals)

    try:
        num = to_float(orres)
    except ValueError:
        num = None
    if num is not None:
        stresn = round_half_away(num * factor, decimals)
        stresc = _fmt_number(stresn)
    else:
        m = _CENSORED.match(orres)
        stresn = None
        stresc = f"{m.group(1)}{_fmt_number(std(m.group(2)))}" if m else orres
    return stresc, stresn, unit, std(lo), std(hi), True


def _nrind(stresn: float | None, lo: float | None, hi: float | None) -> str | None:
    if stresn is None or (lo is None and hi is None):
        return None
    if lo is not None and stresn < lo:
        return "LOW"
    if hi is not None and stresn > hi:
        return "HIGH"
    return "NORMAL"


@block(
    "sdtm.lb_from_raw", "Map raw EDC to SDTM LB", "sdtm",
    "Maps raw EDC laboratory results (RAW_LB) into CDISC SDTM LB: links USUBJID against DM, normalizes "
    "test codes, categories and units, converts results and reference ranges to standard units, derives "
    "LBNRIND, LBSTAT/LBREASND for tests not done and LBBLFL on the last non-missing result on or before "
    "RFSTDTC. LBSEQ and LBDY are left empty for the lane's --DY and --SEQ steps.",
    summary="SDTM LB from RAW_LB linked to {dm}",
    args=[arg("dm", "Demographics (DM)", "data", main=True)],
    insert=insert(dm=REF),
    reads=[
        reads("data", "RAW_LB", RAW_LB_REQUIRED),
        reads("dm", "DM", LB_DM_VARS),
    ],
    derives=LB_VARIABLES, rows="any", hint="lb", dataset=("LB",), stage="start", icon="lab",
)
def lb_from_raw(data: Table, dm: Table) -> Table:
    missing = [c for c in RAW_LB_REQUIRED if c not in data]
    if missing:
        raise BlockError(f"RAW_LB is missing columns: {', '.join(missing)}")
    dm_miss = [c for c in LB_DM_VARS if c not in dm]
    if dm_miss:
        raise BlockError(f"DM is missing columns: {', '.join(dm_miss)}")

    dm_rows = _dm_index(dm)
    unmatched: set[str] = set()
    no_conv: set[str] = set()
    recs: list[dict[str, Any]] = []
    refs: list[Any] = []
    for r in data.rows():
        sid, usubjid, d = _link_subject(r, dm_rows, unmatched)
        rfstdtc = d.get("RFSTDTC") if d else None
        testcd = _clean_upper(r["TEST_CODE"])
        default_test, default_cat = LB_TESTS.get(testcd or "", (None, None))
        try:
            visitnum = _number(r["VISIT_NUM"])
        except ValueError:
            raise BlockError(f"invalid VISIT_NUM for subject {usubjid}: {r['VISIT_NUM']!r}") from None

        not_done = _normalize_yn(r["NOT_DONE"]) == "Y"
        orres = _clean_text(r["RESULT"])
        if not_done and orres is None:
            orresu = lo = hi = None
        else:
            orresu = _normalize_unit(r["RESULT_UNIT"])
            lo, hi = _clean_text(r["REF_LOW"]), _clean_text(r["REF_HIGH"])
        stresc, stresn, stresu, stlo, sthi, converted = _lb_standardize(testcd, orres, orresu, lo, hi)
        if not converted:
            no_conv.add(f"{testcd} in {orresu}")
        lbdtc = to_iso8601(r["COLLECTION_DATE"])
        recs.append({
            "STUDYID": sid,
            "DOMAIN": "LB",
            "USUBJID": usubjid,
            "LBSEQ": None,
            "LBTESTCD": testcd,
            "LBTEST": _clean_text(r["TEST_NAME"]) or default_test,
            "LBCAT": _clean_upper(r["CATEGORY"]) or default_cat,
            "LBORRES": orres,
            "LBORRESU": orresu,
            "LBORNRLO": lo,
            "LBORNRHI": hi,
            "LBSTRESC": stresc,
            "LBSTRESN": stresn,
            "LBSTRESU": stresu,
            "LBSTNRLO": stlo,
            "LBSTNRHI": sthi,
            "LBNRIND": _nrind(stresn, stlo, sthi),
            "LBSTAT": "NOT DONE" if not_done else None,
            "LBREASND": _clean_text(r["REASON_NOT_DONE"]) if not_done else None,
            "LBBLFL": None,
            "VISITNUM": visitnum,
            "VISIT": _clean_upper(r["VISIT_NAME"]),
            "LBDTC": lbdtc,
            "LBDY": None,  # sdtm.derive_dy
        })
        refs.append(rfstdtc)

    order = sorted(
        range(len(recs)),
        key=lambda i: _seq_key(
            recs[i]["STUDYID"], recs[i]["USUBJID"], recs[i]["LBCAT"], recs[i]["LBTESTCD"],
            recs[i]["VISITNUM"], recs[i]["LBDTC"],
        ),
    )
    recs = [recs[i] for i in order]
    refs = [refs[i] for i in order]

    best: dict[tuple[Any, Any, Any], tuple[tuple[Any, ...], int]] = {}
    for i, x in enumerate(recs):
        # Baseline: last non-missing result on or before the reference start (RFSTDTC)
        if x["LBSTAT"] == "NOT DONE" or is_missing(x["LBSTRESC"]) or not dtc_on_or_before(x["LBDTC"], refs[i]):
            continue
        when = _dtc_parts(x["LBDTC"])
        rank = (when[0] if when else dt.datetime.min, x["VISITNUM"] if x["VISITNUM"] is not None else -1, i)
        bk = (x["STUDYID"], x["USUBJID"], x["LBTESTCD"])
        if bk not in best or rank > best[bk][0]:
            best[bk] = (rank, i)
    for _, i in best.values():
        recs[i]["LBBLFL"] = "Y"

    if unmatched:
        warn(f"{len(unmatched)} subject(s) in RAW_LB not found in DM: {', '.join(sorted(unmatched)[:5])}")
    if no_conv:
        warn(f"no standard-unit conversion for {', '.join(sorted(no_conv)[:5])}: LBSTRESN left missing")
    return Table.from_records(recs, columns=LB_VARIABLES, labels=LB_LABELS, dataset="LB")


@block(
    "sdtm.validate_lb", "Validate SDTM LB", "sdtm",
    "Checks SDTM LB requirements: required variables, DOMAIN='LB', unique STUDYID/USUBJID/LBSEQ, "
    "ISO 8601 LBDTC, result / LBSTAT consistency, numeric LBSTRESN with LBSTRESU, one baseline per "
    "subject and test, and controlled terminology for LBTESTCD, LBCAT, units, LBNRIND, LBSTAT and LBBLFL.",
    summary="Check LB keys, results, baseline & controlled terms",
    requires=["STUDYID", "DOMAIN", "USUBJID", "LBSEQ", "LBTESTCD", "LBTEST", "LBORRES", "LBSTRESN", "LBSTAT", "LBDTC"],
    derives=[], hint="lb", dataset=("LB",), stage="finish", icon="finish",
)
def validate_lb(data: Table) -> Table:
    spec = sdtm_domain_spec("LB")
    missing = [c for c in spec["vars"] if c not in data]
    if missing:
        raise BlockError(f"LB is missing required variables: {', '.join(missing)}")

    problems: list[str] = []
    bad_dom = sorted({str(v) for v in data["DOMAIN"] if v != "LB"})
    if bad_dom:
        problems.append(f"DOMAIN must be 'LB', found: {', '.join(bad_dom)}")
    problems += _missing_problems(data, ["STUDYID", "USUBJID", "LBTESTCD", "LBTEST"])
    n_seq = sum(1 for v in data["LBSEQ"] if is_missing(v))
    if n_seq:
        problems.append(f"LBSEQ is missing for {n_seq} record(s) (add the Sequence numbers step, sdtm.derive_seq)")
    else:
        dup = _dup_key_problem(data, spec["keys"], "LB")
        if dup:
            problems.append(dup)

    bad_seq = sorted({str(v) for v in data["LBSEQ"] if not is_missing(v) and not _is_int_like(v)})
    if bad_seq:
        problems.append(f"LBSEQ must be a whole number: {', '.join(bad_seq[:5])}")
    bad_cd = sorted({str(v) for v in data["LBTESTCD"] if not is_missing(v) and not re.fullmatch(r"[A-Z][A-Z0-9_]{0,7}", str(v))})
    if bad_cd:
        problems.append(f"LBTESTCD must be at most 8 characters, upper case, starting with a letter: {', '.join(bad_cd[:5])}")

    nd_with_result = 0
    result_no_status = 0
    num_no_unit = 0
    bad_num: set[str] = set()
    for orres, stat, stresn, stresu in zip(data["LBORRES"], data["LBSTAT"], data["LBSTRESN"], data["LBSTRESU"]):
        done = is_missing(stat)
        if not done and not is_missing(orres):
            nd_with_result += 1
        if done and is_missing(orres):
            result_no_status += 1
        try:
            f = to_float(stresn)
        except ValueError:
            bad_num.add(str(stresn))
            continue
        if f is not None and is_missing(stresu):
            num_no_unit += 1
    if nd_with_result:
        problems.append(f"LBORRES is filled for {nd_with_result} record(s) with LBSTAT NOT DONE")
    if result_no_status:
        problems.append(f"LBORRES is missing for {result_no_status} record(s) without LBSTAT NOT DONE")
    if bad_num:
        problems.append(f"LBSTRESN must be numeric: {', '.join(sorted(bad_num)[:5])}")
    if num_no_unit:
        problems.append(f"LBSTRESU is missing for {num_no_unit} record(s) with a numeric LBSTRESN")

    bl: dict[tuple[str, str], int] = {}
    for u, cd, fl in zip(data["USUBJID"], data["LBTESTCD"], data["LBBLFL"]):
        if fl == "Y":
            bl[(str(u), str(cd))] = bl.get((str(u), str(cd)), 0) + 1
    multi = sorted(k for k, n in bl.items() if n > 1)
    if multi:
        problems.append(f"LBBLFL is Y more than once for {len(multi)} subject/test(s), e.g. {multi[0][0]} {multi[0][1]}")

    problems += _iso_problems(data, ["LBDTC"])
    problems += _ct_problems(data, spec.get("ct", {}))

    if problems:
        raise BlockError("; ".join(problems))
    return _finish(data, LB_LABELS, "LB")


# ---- SDTM SUPPDM mapping & validation blocks --------------------------------------------------

SUPPDM_DM_VARS = ["STUDYID", "USUBJID", "SITEID", "SUBJID"]
#: Raw source -> QNAM: stratification from randomization (IRT), biomarkers from the eDT file.
SUPPDM_SOURCES = {"STRATUM_1": "STRATA1", "STRATUM_2": "STRATA2", "BMK1": "BMRKR1", "BMK2": "BMRKR2"}


def _qnam_meta() -> dict[str, dict[str, Any]]:
    return sdtm_domain_spec("SUPPDM").get("qnams", {})


@block(
    "sdtm.suppdm_from_raw", "Map raw EDC to SDTM SUPPDM", "sdtm",
    "Builds SUPPDM (supplemental qualifiers for DM) from the randomization (IRT) extract, stratification "
    "factors STRATA1 / STRATA2, and the biomarker data transfer, BMRKR1 / BMRKR2: one record per subject and "
    "QNAM with QLABEL and QORIG from the specification.",
    summary="SDTM SUPPDM from RAW_RAND and {biomarkers}, linked to {dm}",
    args=[
        arg("dm", "Demographics (DM)", "data", main=True),
        arg("biomarkers", "Biomarker transfer (RAW_BIOMARKER)", "data", main=True),
    ],
    insert=insert(dm=REF, biomarkers=REF),
    reads=[
        reads("data", "RAW_RAND", RAW_RAND_REQUIRED),
        reads("dm", "DM", SUPPDM_DM_VARS),
        reads("biomarkers", "RAW_BIOMARKER", RAW_BIOMARKER_REQUIRED),
    ],
    derives=SUPPDM_VARIABLES, rows="any", hint="suppdm", dataset=("SUPPDM",), stage="start", icon="supp",
)
def suppdm_from_raw(data: Table, dm: Table, biomarkers: Table | None = None) -> Table:
    missing = [c for c in RAW_RAND_REQUIRED if c not in data]
    if missing:
        raise BlockError(f"RAW_RAND is missing columns: {', '.join(missing)}")
    if biomarkers is not None:
        miss_b = [c for c in RAW_BIOMARKER_REQUIRED if c not in biomarkers]
        if miss_b:
            raise BlockError(f"RAW_BIOMARKER is missing columns: {', '.join(miss_b)}")
    dm_miss = [c for c in SUPPDM_DM_VARS if c not in dm]
    if dm_miss:
        raise BlockError(f"DM is missing columns: {', '.join(dm_miss)}")

    meta = _qnam_meta()
    dm_rows = _dm_index(dm)
    unmatched: set[str] = set()
    unknown: set[str] = set()
    recs: list[dict[str, Any]] = []

    def add(sid: str | None, usubjid: str, qnam: str, value: Any) -> None:
        val = _clean_text(value)
        if val is None:
            return
        q = meta.get(qnam, {})
        if q.get("type") == "text":
            val = val.upper()
        recs.append({
            "STUDYID": sid, "RDOMAIN": "DM", "USUBJID": usubjid, "IDVAR": None, "IDVARVAL": None,
            "QNAM": qnam, "QLABEL": q.get("label"), "QVAL": val, "QORIG": q.get("origin"),
        })

    for r in data.rows():
        sid, usubjid, _ = _link_subject(r, dm_rows, unmatched)
        add(sid, usubjid, SUPPDM_SOURCES["STRATUM_1"], r["STRATUM_1"])
        add(sid, usubjid, SUPPDM_SOURCES["STRATUM_2"], r["STRATUM_2"])
    for r in (biomarkers.rows() if biomarkers is not None else []):
        sid, usubjid, _ = _link_subject(r, dm_rows, unmatched)
        marker = _clean_upper(r["MARKER"])
        if marker not in SUPPDM_SOURCES:
            unknown.add(str(marker))
            continue
        add(sid, usubjid, SUPPDM_SOURCES[marker], r["RESULT"])

    recs.sort(key=lambda x: _seq_key(x["STUDYID"], x["USUBJID"], x["QNAM"]))
    if unmatched:
        warn(f"{len(unmatched)} subject(s) in RAW_RAND / RAW_BIOMARKER not found in DM: {', '.join(sorted(unmatched)[:5])}")
    if unknown:
        warn(f"biomarker(s) without a SUPPDM QNAM: {', '.join(sorted(unknown))}")
    return Table.from_records(recs, columns=SUPPDM_VARIABLES, labels=SUPPDM_LABELS, dataset="SUPPDM")


@block(
    "sdtm.validate_suppdm", "Validate SDTM SUPPDM", "sdtm",
    "Checks SUPPDM: required variables, RDOMAIN='DM', one record per STUDYID/USUBJID/QNAM, QNAM at most 8 "
    "characters, QLABEL and QORIG as specified, numeric QVAL for numeric qualifiers and QVAL in each "
    "qualifier's value list.",
    summary="Check SUPPDM keys, labels & values",
    requires=["STUDYID", "RDOMAIN", "USUBJID", "QNAM", "QLABEL", "QVAL"],
    derives=[], hint="suppdm", dataset=("SUPPDM",), stage="finish", icon="finish",
)
def validate_suppdm(data: Table) -> Table:
    spec = sdtm_domain_spec("SUPPDM")
    missing = [c for c in spec["vars"] if c not in data]
    if missing:
        raise BlockError(f"SUPPDM is missing required variables: {', '.join(missing)}")
    problems = _missing_problems(data, ["STUDYID", "USUBJID", "QNAM", "QLABEL", "QVAL"])
    dup = _dup_key_problem(data, spec["keys"], "SUPPDM")
    if dup:
        problems.append(dup)
    bad_q = sorted({str(v) for v in data["QNAM"] if not is_missing(v) and not re.fullmatch(r"[A-Z][A-Z0-9_]{0,7}", str(v))})
    if bad_q:
        problems.append(f"QNAM must be at most 8 characters, upper case, starting with a letter: {', '.join(bad_q[:5])}")
    meta = spec.get("qnams", {})
    for r in data.rows():
        q = meta.get(r["QNAM"])
        if q is None:
            continue
        if r["QLABEL"] != q["label"]:
            problems.append(f"QLABEL of {r['QNAM']} must be {q['label']!r}")
        if q.get("origin") and r["QORIG"] != q["origin"]:
            problems.append(f"QORIG of {r['QNAM']} must be {q['origin']!r}")
        if q.get("type") == "float":
            try:
                to_float(r["QVAL"])
            except ValueError:
                problems.append(f"{r['QNAM']} QVAL is not a number: {r['QVAL']!r}")
        elif q.get("values") and r["QVAL"] not in q["values"]:
            problems.append(f"{r['QNAM']} QVAL outside {q['values']}: {r['QVAL']!r}")
    problems += _ct_problems(data, spec.get("ct", {}))
    if problems:
        raise BlockError("; ".join(dict.fromkeys(problems)))
    return _finish(data, SUPPDM_LABELS, "SUPPDM")


# ---- Convenience entry point -----------------------------------------------------------------

def map_raw_to_sdtm(
    raw_edc: dict[str, Table],
    *,
    study_id: str | None = None,
    validate: bool = True,
    errors: dict[str, str] | None = None,
) -> dict[str, Table]:
    """Map loaded raw EDC tables to SDTM domains.

    ``RAW_DM`` is required and gives ``DM``; every other extract present
    (``RAW_RAND`` / ``RAW_BIOMARKER``, ``RAW_AE``, ``RAW_EX``, ``RAW_LB`` and the 15
    extended domains) gives its domain, linked to the mapped DM. AE, EX and LB go
    through the ``--DY`` and ``--SEQ`` steps. Domains that end up with no records
    are left out.

    ``validate=False`` skips the validation blocks (e.g. to report problems with the
    conformance engine instead). With an ``errors`` dictionary the mapping is
    resilient: a domain that fails is left out and ``errors[domain]`` says why,
    while every other domain is still mapped.
    """
    from .sdtm_derive import DY_VARS, SEQ_KEYS, derive_dy, derive_seq
    from .sdtm_domains import BLOCKS, DOMAINS

    def keep(x: Table, validator: Any) -> Table:
        return validator(x) if validate else x

    def attempt(dom: str, fn: Any) -> Table | None:
        if errors is None:
            return fn()
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - one domain must not stop the others
            errors[dom] = f"{type(exc).__name__}: {exc}" if not isinstance(exc, (BlockError, ValueError)) else str(exc)
            return None

    if "RAW_DM" not in raw_edc:
        if errors is None:
            raise EDCLoadError("raw_edc must include RAW_DM")
        errors["DM"] = "raw_edc must include RAW_DM"
        return {}
    dm = attempt("DM", lambda: keep(dm_from_raw(raw_edc["RAW_DM"], study_id=study_id), validate_dm))
    if dm is None:
        for name in raw_edc:
            if name != "RAW_DM":
                errors.setdefault(name.removeprefix("RAW_"), "not mapped: DM could not be mapped")  # type: ignore[union-attr]
        return {}
    out: dict[str, Table] = {"DM": dm}
    if "RAW_RAND" in raw_edc:
        t = attempt("SUPPDM", lambda: keep(suppdm_from_raw(raw_edc["RAW_RAND"], dm=dm, biomarkers=raw_edc.get("RAW_BIOMARKER")),
                                           validate_suppdm))
        if t is not None:
            out["SUPPDM"] = t

    for dom, mapper, validator in (("AE", ae_from_raw, validate_ae), ("EX", ex_from_raw, validate_ex),
                                   ("LB", lb_from_raw, validate_lb)):
        if f"RAW_{dom}" in raw_edc:
            def run(dom: str = dom, mapper: Any = mapper, validator: Any = validator) -> Table:
                x = mapper(raw_edc[f"RAW_{dom}"], dm=dm)
                x = derive_dy(x, dm=dm, dy=DY_VARS[dom])
                x = derive_seq(x, seq=f"{dom}SEQ", by=SEQ_KEYS[dom])
                return keep(x, validator)
            t = attempt(dom, run)
            if t is not None:
                out[dom] = t

    for dom, spec in DOMAINS.items():
        if spec.raw_name not in raw_edc:
            continue
        mapper, validator = BLOCKS[dom]
        t = attempt(dom, lambda mapper=mapper, validator=validator, spec=spec: keep(mapper(raw_edc[spec.raw_name], dm=dm), validator))
        if t is not None and t.nrows:  # SDTM does not submit empty domains (e.g. IE when every criterion is met)
            out[dom] = t
    return out


def __getattr__(name: str) -> Any:
    """Expose the derivation steps (``sdtm.derive_seq``, ``sdtm.derive_dy``) and the extended-domain
    blocks (``sdtm.cm_from_raw``, ``sdtm.validate_vs``, ...).

    They live in ``zeal_sdtm.sdtm_derive`` / ``zeal_sdtm.sdtm_domains`` (which import the helpers above); this
    lazy module attribute hook (PEP 562) lets compiled pipelines call them through
    ``from zeal_sdtm import sdtm`` without a circular import.
    """
    if name.startswith("__"):
        raise AttributeError(name)
    from . import sdtm_derive, sdtm_domains

    for mod in (sdtm_derive, sdtm_domains):
        if hasattr(mod, name):
            return getattr(mod, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
