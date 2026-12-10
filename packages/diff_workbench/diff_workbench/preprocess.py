# SPDX-License-Identifier: MIT
"""Pure-stdlib preprocessing, SDTM/ADaM normalization, and derivation helpers."""
from __future__ import annotations

import datetime as dt
import math
import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from .models import DatasetSchema, DatasetTable

TRIM_RE = re.compile(r"^\s+|\s+$")
ISO_DTC_RE = re.compile(
    r"^(\d{4})(?:-(\d{2})(?:-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?)?)?)?$"
)
CODED_VAR_RE = re.compile(
    r"^(?:SEX|RACE|ETHNIC|COUNTRY|AGEU|DTHFL|SAFFL|ITTFL|A?C?T?ARMCD|RDOMAIN|QNAM|EPOCH"
    r"|AE(?:DECOD|BODSYS|SOC|SEV|SER|REL|ACN|OUT|SCONG|SDISAB|SDTH|SHOSP|SLIFE|SMIE)"
    r"|DS(?:DECOD|CAT|SCAT)|VS(?:TESTCD|BLFL)|LB(?:TESTCD|CAT|NRIND|STAT|BLFL)"
    r"|ANRIND|BNRIND|ABLFL|ONTRTFL|TRTEMFL|ANL01FL)$"
)

QS_POST_BASELINE_VISITS = ("WEEK 1 DAY 8", "WEEK 2 DAY 15", "WEEK 3 DAY 22")
PREPROCESS_ORDER = (
    "ADSL",
    "ADRS",
    "ADLB",
    "ADLBPCA",
    "ADTTE",
    "ADQS",
    "ADAE",
    "ADAETTE",
    "ADEX",
    "ADEG",
    "ADVS",
    "ADCM",
)


def blank_to_none(value: Any) -> Any:
    """Convert empty/whitespace-only strings or NaN floats to None."""
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, str) and value == "":
        return None
    return value


def clean_coded_value(column: str, value: Any, *, extra_coded: set[str] | None = None) -> Any:
    """Trim whitespace and uppercase controlled-terminology columns."""
    if not isinstance(value, str):
        return value
    trimmed = TRIM_RE.sub("", value)
    if trimmed == "":
        return None
    is_coded = bool(CODED_VAR_RE.match(column)) or (extra_coded is not None and column in extra_coded)
    return trimmed.upper() if is_coded else trimmed


def round_half_away(value: float | None, digits: int = 0) -> float | None:
    """Round half away from zero (SAS / ADaM convention)."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    quantum = Decimal(1).scaleb(-digits)
    return float(Decimal(repr(float(value))).quantize(quantum, rounding=ROUND_HALF_UP))


def month_end_iso(year: int, month: int) -> str:
    """Return YYYY-MM-DD for the last calendar day of (year, month)."""
    next_month = dt.date(year + (month == 12), month % 12 + 1, 1)
    return (next_month - dt.timedelta(days=1)).isoformat()


def parse_iso_date(value: Any, *, impute: str | None = None) -> tuple[str | None, str | None]:
    """Parse an ISO 8601 date/datetime string into (YYYY-MM-DD, imputation_flag).

    impute:
      None    -> partial dates return (None, None)
      'first' -> YYYY-MM -> YYYY-MM-01 ('D'), YYYY -> YYYY-01-01 ('M')
      'last'  -> YYYY-MM -> month end ('D'), YYYY -> YYYY-12-31 ('M')
    """
    text = blank_to_none(value)
    if text is None:
        return None, None
    s = str(text).strip()
    match = ISO_DTC_RE.match(s)
    if not match:
        raise ValueError(f"Invalid ISO 8601 date string: {value!r}")
    year, month, day = match.group(1), match.group(2), match.group(3)
    if day is not None:
        dt.date(int(year), int(month), int(day))
        return f"{year}-{month}-{day}", None
    if impute is None:
        return None, None
    if month is not None:
        if impute == "first":
            return f"{year}-{month}-01", "D"
        if impute == "last":
            return month_end_iso(int(year), int(month)), "D"
        raise ValueError(f"Unknown imputation mode: {impute!r}")
    if impute == "first":
        return f"{year}-01-01", "M"
    if impute == "last":
        return f"{year}-12-31", "M"
    raise ValueError(f"Unknown imputation mode: {impute!r}")


def parse_iso_datetime(value: Any, *, end: bool = False) -> tuple[str | None, str | None]:
    """Parse ISO 8601 datetime string -> (YYYY-MM-DDTHH:MM:SS, time_imputation_flag)."""
    text = blank_to_none(value)
    if text is None:
        return None, None
    s = str(text).strip()
    match = ISO_DTC_RE.match(s)
    if not match:
        raise ValueError(f"Invalid ISO 8601 datetime string: {value!r}")
    year, month, day, hour, minute, second = match.groups()
    if day is None:
        return None, None
    dt.date(int(year), int(month), int(day))
    if hour is None:
        suffix = "T23:59:59" if end else "T00:00:00"
        return f"{year}-{month}-{day}{suffix}", "H"
    sec = second if second is not None else ("59" if end else "00")
    dt.datetime(int(year), int(month), int(day), int(hour), int(minute), int(sec))
    return f"{year}-{month}-{day}T{hour}:{minute}:{sec}", None


def days_between(later_iso: str | None, earlier_iso: str | None) -> int | None:
    """Calendar day difference (later - earlier)."""
    if not later_iso or not earlier_iso:
        return None
    d1 = dt.date.fromisoformat(later_iso[:10])
    d2 = dt.date.fromisoformat(earlier_iso[:10])
    return (d1 - d2).days


def study_day(date_iso: str | None, ref_iso: str | None) -> int | None:
    """ADaM study day calculation: no day 0 (date >= ref -> diff + 1, else diff)."""
    diff = days_between(date_iso, ref_iso)
    if diff is None:
        return None
    return diff + 1 if diff >= 0 else diff


def _to_float_or_none(val: Any) -> float | None:
    val = blank_to_none(val)
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    try:
        return float(str(val).strip())
    except ValueError:
        return None


def _to_int_or_none(val: Any) -> int | None:
    fval = _to_float_or_none(val)
    if fval is None:
        return None
    if fval.is_integer():
        return int(fval)
    return None


def _is_text_column(table: DatasetTable, col: str) -> bool:
    vals = [r.get(col) for r in table.rows if blank_to_none(r.get(col)) is not None]
    if not vals:
        return False
    return all(isinstance(v, str) for v in vals[:200])


def adsl_character_vars(adsl: DatasetTable) -> list[str]:
    """Return ADSL columns whose non-null values are strings."""
    return [c for c in adsl.columns if _is_text_column(adsl, c)]


def factor_levels(values: list[Any], explicit_levels: list[str] | None = None) -> list[str]:
    """Build ordered factor levels (explicit codelist first, then sorted observed values)."""
    observed = sorted({str(v) for v in values if blank_to_none(v) is not None})
    levels = list(explicit_levels) if explicit_levels else list(observed)
    for item in observed:
        if item not in levels:
            levels.append(item)
    return levels


def aesi_label(
    values: list[Any],
    scopes: list[Any] | None = None,
    fallback: str | None = None,
) -> str | None:
    """Format an AESI basket label as 'NAME (SCOPE)' when single name/scope present."""
    names = list(dict.fromkeys(str(v) for v in values if blank_to_none(v) is not None))
    if len(names) == 1 and scopes is not None:
        scope_vals = list(dict.fromkeys(str(v) for v in scopes if blank_to_none(v) is not None))
        if len(scope_vals) != 1:
            raise ValueError("AESI basket scope must have exactly one non-empty value")
        return f"{names[0]} ({scope_vals[0]})"
    if len(names) == 1:
        return names[0]
    return fallback


def normalize_table(
    table: DatasetTable,
    *,
    schema: DatasetSchema | None = None,
    trim_strings: bool = True,
    uppercase_coded: bool = True,
    blank_as_none: bool = True,
    canonicalize_numbers: bool = True,
    extra_coded: set[str] | None = None,
) -> DatasetTable:
    """Normalize a DatasetTable for reproducible comparison and contract validation."""
    out = table.copy()
    spec_map = schema.column_map() if schema is not None else {}

    normalized_rows: list[dict[str, Any]] = []
    for row in out.rows:
        new_row: dict[str, Any] = {}
        for col in out.columns:
            val = row.get(col)
            if isinstance(val, str):
                if trim_strings:
                    val = TRIM_RE.sub("", val)
                if blank_as_none and val == "":
                    val = None
                elif uppercase_coded and val is not None:
                    val = clean_coded_value(col, val, extra_coded=extra_coded)
            elif blank_as_none and isinstance(val, float) and math.isnan(val):
                val = None

            spec = spec_map.get(col)
            if val is not None and spec is not None and canonicalize_numbers:
                if spec.dtype == "integer":
                    parsed_int = _to_int_or_none(val)
                    if parsed_int is not None:
                        val = parsed_int
                elif spec.dtype == "float":
                    parsed_flt = _to_float_or_none(val)
                    if parsed_flt is not None:
                        val = parsed_flt
                elif spec.dtype == "date" and isinstance(val, str):
                    try:
                        parsed_date, _ = parse_iso_date(val)
                        if parsed_date is not None:
                            val = parsed_date
                    except ValueError:
                        pass
                elif spec.dtype == "datetime" and isinstance(val, str):
                    try:
                        parsed_dt, _ = parse_iso_datetime(val)
                        if parsed_dt is not None:
                            val = parsed_dt
                    except ValueError:
                        pass
            new_row[col] = val
        normalized_rows.append(new_row)

    out.rows = normalized_rows
    return out


def preprocess_adsl(adsl: DatasetTable, *, age_cutoff: float = 45.0) -> DatasetTable:
    """Derive AGEGR1, normalize blanks/coded terms, and record factor codelists."""
    out = adsl.copy()
    char_vars = adsl_character_vars(out)
    if "AGEGR1" not in out.columns:
        out.columns.append("AGEGR1")
    for row in out.rows:
        age = _to_float_or_none(row.get("AGE"))
        if age is None:
            row["AGEGR1"] = None
        else:
            cut_label = int(age_cutoff) if float(age_cutoff).is_integer() else age_cutoff
            row["AGEGR1"] = f"<{cut_label}" if age < age_cutoff else f">={cut_label}"
        for col in char_vars:
            row[col] = blank_to_none(row.get(col))

    out.labels["AGEGR1"] = "Age Group"
    out.codelists["AGEGR1"] = factor_levels([r.get("AGEGR1") for r in out.rows])
    for col in char_vars:
        if col != "AGEGR1":
            out.codelists[col] = factor_levels(
                [r.get(col) for r in out.rows],
                explicit_levels=out.codelists.get(col),
            )
    out.metadata["adsl_char_vars"] = char_vars
    return out


def preprocess_adae(adae: DatasetTable) -> DatasetTable:
    """Derive analysis flags (TMPFL_SER, TMPFL_REL, TMPFL_GR5) and basket flags."""
    out = adae.copy()
    derived_cols = ["TMPFL_SER", "TMPFL_REL", "TMPFL_GR5", "TMP_SMQ01", "TMP_SMQ02", "TMP_CQ01"]
    for c in derived_cols:
        if c not in out.columns:
            out.columns.append(c)

    for row in out.rows:
        row["TMPFL_SER"] = str(row.get("AESER") or "").strip().upper() == "Y"
        row["TMPFL_REL"] = str(row.get("AEREL") or "").strip().upper() == "Y"
        row["TMPFL_GR5"] = str(row.get("AETOXGR") or "").strip() == "5"
        row["TMP_SMQ01"] = blank_to_none(row.get("SMQ01NAM")) is not None
        row["TMP_SMQ02"] = blank_to_none(row.get("SMQ02NAM")) is not None
        row["TMP_CQ01"] = blank_to_none(row.get("CQ01NAM")) is not None

    out.labels.update({
        "TMPFL_SER": "Serious AE",
        "TMPFL_REL": "Related AE",
        "TMPFL_GR5": "Grade 5 AE",
    })
    for col_flag, nam_col, sc_col in (
        ("TMP_SMQ01", "SMQ01NAM", "SMQ01SC"),
        ("TMP_SMQ02", "SMQ02NAM", "SMQ02SC"),
        ("TMP_CQ01", "CQ01NAM", None),
    ):
        if nam_col in out.columns:
            nam_vals = [r.get(nam_col) for r in out.rows]
            sc_vals = [r.get(sc_col) for r in out.rows] if sc_col and sc_col in out.columns else None
            try:
                lbl = aesi_label(nam_vals, sc_vals, out.labels.get(nam_col))
            except ValueError:
                lbl = out.labels.get(nam_col)
            if lbl:
                out.labels[col_flag] = lbl
    return out


def preprocess_advs(advs: DatasetTable) -> DatasetTable:
    """Derive ONTRTFL and collapse HIGH HIGH / LOW LOW normal-range indicators."""
    out = advs.copy()
    if "ONTRTFL" not in out.columns:
        out.columns.append("ONTRTFL")
    collapse = {"HIGH HIGH": "HIGH", "LOW LOW": "LOW"}
    for row in out.rows:
        avisit = str(row.get("AVISIT") or "").strip().upper()
        row["ONTRTFL"] = "" if avisit in ("SCREENING", "BASELINE") else "Y"
        for col in ("ANRIND", "BNRIND"):
            if col in out.columns:
                raw = blank_to_none(row.get(col))
                row[col] = None if raw is None else collapse.get(str(raw).strip().upper(), str(raw).strip())
    out.labels["ONTRTFL"] = "On Treatment Record Flag"
    return out


def preprocess_adqs(adqs: DatasetTable) -> DatasetTable:
    """Filter ADQS to post-baseline analysis visits and rank AVISITN ordinally."""
    kept_rows: list[dict[str, Any]] = []
    for row in adqs.rows:
        ablfl = blank_to_none(row.get("ABLFL"))
        ablfl2 = blank_to_none(row.get("ABLFL2"))
        avisit = str(row.get("AVISIT") or "").strip()
        if ablfl is None or ablfl2 is None:
            continue
        if str(ablfl) == "Y" or str(ablfl2) == "Y":
            continue
        if avisit in QS_POST_BASELINE_VISITS:
            kept_rows.append(dict(row))

    nums = sorted({
        n for n in (_to_float_or_none(r.get("AVISITN")) for r in kept_rows)
        if n is not None
    })
    rank_map = {val: str(idx + 1) for idx, val in enumerate(nums)}
    for row in kept_rows:
        val = _to_float_or_none(row.get("AVISITN"))
        row["AVISITN"] = rank_map.get(val)

    out = DatasetTable(
        name=adqs.name,
        columns=list(adqs.columns),
        rows=kept_rows,
        labels=dict(adqs.labels),
        codelists=dict(adqs.codelists),
        metadata=dict(adqs.metadata),
    )
    out.codelists["AVISIT"] = factor_levels([r.get("AVISIT") for r in out.rows])
    out.codelists["AVISITN"] = list(rank_map.values())
    return out


def preprocess_adaette(adaette: DatasetTable) -> DatasetTable:
    """Derive is_event and n_events and merge AEREPTTE duration onto TOT records."""
    out = adaette.copy()
    for col in ("is_event", "n_events"):
        if col not in out.columns:
            out.columns.append(col)

    tte_lookup: dict[tuple[Any, Any, Any], Any] = {}
    for row in out.rows:
        if str(row.get("PARAMCD") or "") == "AEREPTTE":
            key = (row.get("USUBJID"), row.get("ARM"), row.get("ARMCD"))
            tte_lookup[key] = row.get("AVAL")

    tot_rows: list[dict[str, Any]] = []
    other_rows: list[dict[str, Any]] = []
    for row in out.rows:
        paramcd = str(row.get("PARAMCD") or "")
        is_tot = "TOT" in paramcd
        cnsr = _to_float_or_none(row.get("CNSR"))
        is_event = bool(is_tot or (cnsr is not None and cnsr == 0.0))
        aval_num = _to_int_or_none(row.get("AVAL"))
        n_events = aval_num if is_tot else int(is_event)
        rec = dict(row)
        rec["is_event"] = is_event
        rec["n_events"] = n_events
        if is_tot:
            key = (rec.get("USUBJID"), rec.get("ARM"), rec.get("ARMCD"))
            rec["AVAL"] = tte_lookup.get(key)
            tot_rows.append(rec)
        else:
            other_rows.append(rec)

    out.rows = tot_rows + other_rows
    out.labels.update({"is_event": "Is an Event", "n_events": "Number of Events"})
    return out


def preprocess_adcm(adcm: DatasetTable) -> DatasetTable:
    """Normalize CMSEQ to integer and trim concomitant medication strings."""
    out = adcm.copy()
    for row in out.rows:
        if "CMSEQ" in out.columns:
            row["CMSEQ"] = _to_int_or_none(row.get("CMSEQ"))
        for col in ("ATC2", "CMDECOD"):
            if col in out.columns and isinstance(row.get(col), str):
                row[col] = TRIM_RE.sub("", row[col]) or None
    return out


def derive_adlbpca(adlb: DatasetTable) -> DatasetTable:
    """Pivot ADLB to wide subject-level format: one column per 'PARAMCD - AVISIT'."""
    keys = ["USUBJID", "STUDYID", "SEX", "ARMCD"]
    pivot_cols: list[str] = []
    seen_cols: set[str] = set()
    row_order: list[tuple[Any, ...]] = []
    grouped: dict[tuple[Any, ...], dict[str, Any]] = {}

    for row in adlb.rows:
        key_tuple = tuple(row.get(k) for k in keys)
        if key_tuple not in grouped:
            row_order.append(key_tuple)
            grouped[key_tuple] = {k: row.get(k) for k in keys}
        col_name = f"{row.get('PARAMCD')} - {row.get('AVISIT')}"
        if col_name not in seen_cols:
            seen_cols.add(col_name)
            pivot_cols.append(col_name)
        if col_name not in grouped[key_tuple]:
            grouped[key_tuple][col_name] = row.get("AVAL")

    all_cols = keys + pivot_cols
    rows = [{c: grouped[k].get(c) for c in all_cols} for k in row_order]
    return DatasetTable(
        name="ADLBPCA",
        columns=all_cols,
        rows=rows,
        labels={k: v for k, v in adlb.labels.items() if k in keys},
        metadata={"derived_from": adlb.name},
    )


def preprocess_bundle(raw: dict[str, DatasetTable], *, age_cutoff: float = 45.0) -> dict[str, Any]:
    """Run ADaM preprocessing across all available datasets in a bundle."""
    processors = {
        "ADSL": lambda: preprocess_adsl(raw["ADSL"], age_cutoff=age_cutoff),
        "ADLB": lambda: raw["ADLB"].copy(),
        "ADRS": lambda: raw["ADRS"].copy(),
        "ADLBPCA": lambda: derive_adlbpca(raw["ADLB"]),
        "ADTTE": lambda: raw["ADTTE"].copy(),
        "ADQS": lambda: preprocess_adqs(raw["ADQS"]),
        "ADAE": lambda: preprocess_adae(raw["ADAE"]),
        "ADAETTE": lambda: preprocess_adaette(raw["ADAETTE"]),
        "ADEX": lambda: raw["ADEX"].copy(),
        "ADEG": lambda: raw["ADEG"].copy(),
        "ADVS": lambda: preprocess_advs(raw["ADVS"]),
        "ADCM": lambda: preprocess_adcm(raw["ADCM"]),
    }
    requires = {"ADLBPCA": "ADLB"}
    datasets: dict[str, DatasetTable] = {}
    for ds in PREPROCESS_ORDER:
        source_ds = requires.get(ds, ds)
        if source_ds in raw:
            datasets[ds] = processors[ds]()
    for name, tbl in raw.items():
        if name not in datasets and name not in processors:
            datasets[name] = tbl.copy()

    adsl_chars = adsl_character_vars(raw["ADSL"]) if "ADSL" in raw else []
    return {
        "datasets": datasets,
        "meta": {
            "adsl_char_vars": adsl_chars,
            "age_cutoff": age_cutoff,
            "processed_datasets": list(datasets.keys()),
        },
    }


_LEADING_ZERO_RE = re.compile(r"^[+-]?0\d")


def infer_numeric_columns(table: DatasetTable, *, skip: set[str] | frozenset[str] = frozenset()) -> DatasetTable:
    """Convert text columns whose every non-missing value is a finite number to numbers.

    Meant for files without a bundled spec (e.g. uploaded CSVs) so numeric tolerances apply.
    Columns in ``skip`` and codes with leading zeros (``"0001"``, site or subject numbers) stay text.
    """
    out = table.copy()
    for col in out.columns:
        if col in skip:
            continue
        values = [r.get(col) for r in out.rows]
        texts = [v for v in values if isinstance(v, str) and v.strip() != ""]
        if not texts or any(not isinstance(v, str) for v in values if v is not None and v != ""):
            continue
        parsed: list[float] = []
        for text in texts:
            t = text.strip()
            if _LEADING_ZERO_RE.match(t):
                break
            try:
                num = float(t)
            except ValueError:
                break
            if not math.isfinite(num):
                break
            parsed.append(num)
        else:
            integral = all(n.is_integer() and "." not in t.strip() and "e" not in t.lower() for n, t in zip(parsed, texts))
            for row in out.rows:
                v = row.get(col)
                if isinstance(v, str):
                    if v.strip() == "":
                        row[col] = None
                    else:
                        num = float(v.strip())
                        row[col] = int(num) if integral else num
    return out
