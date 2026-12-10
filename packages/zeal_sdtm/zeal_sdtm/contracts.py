# SPDX-License-Identifier: MIT
"""Clinical data contracts for ADaM and SDTM datasets (pure Python stdlib).

Validates tables against required datasets, required columns, non-emptiness,
key uniqueness, and default selection values.
"""
from __future__ import annotations

import json
import warnings
from typing import Any

from .blocks import SPECS_DIR
from .sdtm import iso8601_ok
from .table import Table, is_missing


class ContractError(ValueError):
    """The datasets do not satisfy the clinical data contract."""


class DataWarning(UserWarning):
    """Non-fatal clinical data quality warning."""


def _load_contracts() -> dict[str, Any]:
    return json.loads((SPECS_DIR / "contracts.json").read_text(encoding="utf-8"))


def _load_sdtm_spec() -> dict[str, Any]:
    return json.loads((SPECS_DIR / "sdtm.json").read_text(encoding="utf-8"))


def adam_contract() -> dict[str, list[str]]:
    """Return ``{dataset: [required columns]}`` for ADaM datasets."""
    return {k: list(v) for k, v in _load_contracts()["adam_contract"].items()}


def adam_app_defaults() -> list[tuple[str, str, list[str]]]:
    """Return ``[(dataset, column, [default_values])]``."""
    return [(d, c, list(v)) for d, c, v in _load_contracts()["app_defaults"]]


def sdtm_contract(domains: tuple[str, ...] = ("DM", "AE")) -> dict[str, list[str]]:
    """Return ``{domain: [required core variables]}`` for SDTM domains.

    DM and AE use the v1 core lists; other domains (EX, LB, DS, VS, SUPPDM) use
    the SDTMIG Req/Exp variables listed in ``specs/sdtm.json``.
    """
    spec = _load_sdtm_spec()["domains"]
    core_required = {
        "DM": ["STUDYID", "DOMAIN", "USUBJID", "SUBJID", "SITEID", "AGE", "AGEU", "SEX", "RACE", "COUNTRY", "ARMCD", "ARM"],
        "AE": ["STUDYID", "DOMAIN", "USUBJID", "AETERM", "AEDECOD", "AEBODSYS", "AESEV", "AESER", "AESTDTC"],
    }
    out: dict[str, list[str]] = {}
    for dom in domains:
        d = dom.upper()
        if d in core_required:
            out[d] = list(core_required[d])
        elif d in spec:
            out[d] = list(spec[d]["vars"])
    return out


def validate_sdtm(
    datasets: dict[str, Any],
    contract: dict[str, list[str]] | None = None,
    require_all: bool = True,
) -> bool:
    """Validate SDTM tables against core domain contracts.

    Checks presence, non-emptiness, required variables, DOMAIN values, key
    uniqueness (spec ``keys``, when all key variables are present), controlled
    terminology, and ISO 8601 ``--DTC`` values. Subjects in other domains without
    a DM record raise a ``DataWarning``.
    """
    spec = _load_sdtm_spec()["domains"]
    contract = sdtm_contract() if contract is None else contract
    problems: list[str] = []
    missing = [d for d in contract if d not in datasets]
    if missing and require_all:
        problems.append("missing SDTM domains: " + ", ".join(missing))

    for dom in [d for d in contract if d in datasets]:
        tbl = datasets[dom]
        if not isinstance(tbl, Table):
            problems.append(f"{dom} is not a Table")
            continue
        if tbl.nrows == 0:
            problems.append(f"{dom} has no rows")
        cols = [c for c in contract[dom] if c not in tbl]
        if cols:
            problems.append(f"{dom} is missing columns: {', '.join(cols)}")
        if "DOMAIN" in tbl:
            bad_dom = sorted({str(v) for v in tbl["DOMAIN"] if v != dom})
            if bad_dom:
                problems.append(f"{dom} has unexpected DOMAIN values: {', '.join(bad_dom)}")
        if dom == "DM" and "USUBJID" in tbl and any(tbl.duplicated("USUBJID")):
            problems.append("DM has duplicated USUBJID values (must be one row per subject)")
        if dom in spec and dom != "DM":
            keys = spec[dom].get("keys", [])
            if keys and all(k in tbl for k in keys) and any(tbl.duplicated(keys)):
                problems.append(f"{dom} has duplicated {' + '.join(keys)} keys")
        for col in [c for c in tbl.columns if c.endswith("DTC")]:
            bad = sorted({str(v) for v in tbl[col] if not iso8601_ok(v)})
            if bad:
                problems.append(f"{dom}.{col} has values that are not ISO 8601: {', '.join(bad[:5])}")
        if dom in spec:
            ct = spec[dom].get("ct", {})
            for col, allowed in ct.items():
                if col not in tbl:
                    continue
                allowed_set = set(allowed)
                bad = sorted({str(v) for v in tbl[col] if not is_missing(v) and str(v) not in allowed_set})
                if bad:
                    problems.append(f"{dom}.{col} has values outside controlled terminology: {', '.join(bad[:5])}")

    if problems:
        raise ContractError("SDTM data does not meet the domain contract:\n  - " + "\n  - ".join(problems))

    dm = datasets.get("DM")
    if isinstance(dm, Table) and "USUBJID" in dm:
        dm_ids = {str(u) for u in dm["USUBJID"] if not is_missing(u)}
        for dom in [d for d in contract if d != "DM"]:
            tbl = datasets.get(dom)
            if not isinstance(tbl, Table) or "USUBJID" not in tbl:
                continue
            orphans = {str(u) for u in tbl["USUBJID"] if not is_missing(u)} - dm_ids
            if orphans:
                warnings.warn(
                    f"Subjects in {dom} without a DM record: {len(orphans)}",
                    DataWarning,
                    stacklevel=2,
                )
    return True


def validate_adam(
    raw: dict[str, Any],
    contract: dict[str, list[str]] | None = None,
    require_all: bool = True,
) -> bool:
    """Validate ADaM tables against the app's data contract."""
    contract = adam_contract() if contract is None else contract
    problems: list[str] = []
    missing = [d for d in contract if d not in raw]
    if missing and require_all:
        problems.append("missing datasets: " + ", ".join(missing))

    for ds in [d for d in contract if d in raw]:
        x = raw[ds]
        if not isinstance(x, Table):
            problems.append(f"{ds} is not a Table")
            continue
        if x.nrows == 0:
            problems.append(f"{ds} has no rows")
        cols = [c for c in contract[ds] if c not in x]
        if cols:
            problems.append(f"{ds} is missing columns: {', '.join(cols)}")

    adsl = raw.get("ADSL")
    if isinstance(adsl, Table) and "USUBJID" in adsl and any(adsl.duplicated("USUBJID")):
        problems.append("ADSL has duplicated USUBJID values (must be one row per subject)")

    if problems:
        raise ContractError("The ADaM data does not meet the app's data contract:\n  - " + "\n  - ".join(problems))

    if isinstance(adsl, Table) and "USUBJID" in adsl:
        ids = {str(v) for v in adsl["USUBJID"] if not is_missing(v)}
        orphans: dict[str, int] = {}
        for ds in contract:
            tbl = raw.get(ds)
            if ds == "ADSL" or not isinstance(tbl, Table) or "USUBJID" not in tbl:
                continue
            n = len({str(v) for v in tbl["USUBJID"] if not is_missing(v)} - ids)
            if n:
                orphans[ds] = n
        if orphans:
            warnings.warn(
                "Subjects without an ADSL record: " + ", ".join(f"{k} ({v})" for k, v in orphans.items()),
                DataWarning,
                stacklevel=2,
            )
    return True


def check_app_defaults(
    raw: dict[str, Any],
    defaults: list[tuple[str, str, list[str]]] | None = None,
) -> list[str]:
    """Warn if default selections expected by the UI are missing from the datasets."""
    defaults = adam_app_defaults() if defaults is None else defaults
    missing: list[str] = []
    for ds, col, values in defaults:
        tbl = raw.get(ds)
        have = (
            set()
            if not isinstance(tbl, Table) or col not in tbl
            else {str(v) for v in tbl[col] if not is_missing(v)}
        )
        absent = [v for v in values if v not in have]
        if absent:
            missing.append(f"{ds}${col}: {', '.join(absent)}")
    if missing:
        warnings.warn(
            "Values used as default selections in the app are not in the data: " + "; ".join(missing),
            DataWarning,
            stacklevel=2,
        )
    return missing
