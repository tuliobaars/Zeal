# SPDX-License-Identifier: MIT
"""The app's data contract (the R app's R/ingest.R, in Python).

``adam_contract()`` lists the datasets and columns the app needs from any
data source (raw, before pre-processing); ``validate_adam()`` checks raw data
against it and raises one ``ContractError`` naming every problem: missing
datasets or columns, empty datasets, objects that are not data frames, an
ADSL with more than one row per subject. Subjects missing from ADSL only
give a warning (``DataWarning``).

``adam_app_defaults()`` lists the values the app selects by default (e.g.
``PARAMCD == "OS"``); ``check_app_defaults()`` warns about the ones the data
lack. The contract itself is data (zeal/library/contracts.json).
"""
from __future__ import annotations

import warnings

import pandas as pd

from . import r_build


class ContractError(ValueError):
    """The data do not meet the app's data contract."""


class DataWarning(UserWarning):
    """Something about the data worth saying, that does not stop them."""


def adam_contract() -> dict[str, list[str]]:
    """{dataset: the columns the app needs}."""
    return {k: list(v) for k, v in r_build.adam_contract().items()}


def adam_app_defaults() -> list[tuple[str, str, list[str]]]:
    """[(dataset, column, values the app selects by default)]."""
    return [(d, c, list(v)) for d, c, v in r_build.app_defaults()]


def validate_adam(raw: dict, contract: dict | None = None, require_all: bool = True) -> bool:
    """True, or ContractError with every problem. `require_all=False`: the
    datasets there must meet the contract, missing ones are allowed."""
    contract = adam_contract() if contract is None else contract
    problems = []
    missing = [d for d in contract if d not in raw]
    if missing and require_all:
        problems.append("missing datasets: " + ", ".join(missing))
    for ds in [d for d in contract if d in raw]:
        x = raw[ds]
        if not isinstance(x, pd.DataFrame):
            problems.append(f"{ds} is not a data.frame")
            continue
        if len(x) == 0:
            problems.append(f"{ds} has no rows")
        cols = [c for c in contract[ds] if c not in x.columns]
        if cols:
            problems.append(f"{ds} is missing columns: {', '.join(cols)}")
    adsl = raw.get("ADSL")
    if isinstance(adsl, pd.DataFrame) and "USUBJID" in adsl.columns and adsl["USUBJID"].duplicated().any():
        problems.append("ADSL has duplicated USUBJID values (must be one row per subject)")
    if problems:
        raise ContractError("The ADaM data does not meet the app's data contract:\n  - " + "\n  - ".join(problems))
    # subjects without an ADSL record: the ADSL-based filters drop them (a warning: it can be legitimate)
    if isinstance(adsl, pd.DataFrame) and "USUBJID" in adsl.columns:
        ids = set(adsl["USUBJID"].astype(str))
        orphans = {}
        for ds in contract:
            if ds == "ADSL" or not isinstance(raw.get(ds), pd.DataFrame) or "USUBJID" not in raw[ds].columns:
                continue
            n = len(set(raw[ds]["USUBJID"].dropna().astype(str)) - ids)
            if n:
                orphans[ds] = n
        if orphans:
            warnings.warn("Subjects without an ADSL record: " + ", ".join(f"{k} ({v})" for k, v in orphans.items()),
                          DataWarning, stacklevel=2)
    return True


def check_app_defaults(raw: dict, defaults=None) -> list[str]:
    """The default selections the data lack ("ADTTE$PARAMCD: OS"), said in one warning."""
    defaults = adam_app_defaults() if defaults is None else defaults
    missing = []
    for ds, col, values in defaults:
        df = raw.get(ds)
        have = set() if not isinstance(df, pd.DataFrame) or col not in df.columns else set(df[col].dropna().astype(str))
        absent = [v for v in values if v not in have]
        if absent:
            missing.append(f"{ds}${col}: {', '.join(absent)}")
    if missing:
        warnings.warn("Values used as default selections in the app are not in the data: " + "; ".join(missing),
                      DataWarning, stacklevel=2)
    return missing
