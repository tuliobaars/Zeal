# SPDX-License-Identifier: MIT
"""ADaM pre-processing in pure Python (ported from Zeal preprocess.py).

Derives analysis-ready helper columns and metadata for ADSL and ADAE without
third-party dataframe libraries.
"""
from __future__ import annotations

from typing import Any

from .table import Table, is_missing, to_float


def labels_of(table: Table) -> dict[str, str]:
    return dict(table.attrs.get("labels") or {})


def _with_labels(table: Table, source: Table, extra: dict[str, str | None] | None = None) -> Table:
    lab = {k: v for k, v in labels_of(source).items() if k in table}
    for k, v in (extra or {}).items():
        if v is not None:
            lab[k] = v
    table.attrs["labels"] = lab
    return table


def _is_text_column(values: list[Any]) -> bool:
    non_null = [v for v in values if not is_missing(v)]
    return bool(non_null) and all(isinstance(v, str) for v in non_null[:200])


def adsl_character_vars(adsl: Table) -> list[str]:
    """Return ADSL column names whose non-missing values are strings."""
    return [c for c in adsl.columns if _is_text_column(adsl[c])]


def factor_levels(values: list[Any], levels: list[str] | None = None) -> list[str]:
    """Compute sorted factor levels (preserving any declared codelist order)."""
    seen = sorted({str(v) for v in values if not is_missing(v)})
    ordered = [x for x in (levels or seen)]
    ordered += [x for x in seen if x not in ordered]
    return ordered


def preprocess_adsl(adsl: Table, cut: float = 45.0) -> Table:
    """Derive AGEGR1 and record factor codelists on character columns."""
    char_vars = adsl_character_vars(adsl)
    out = adsl.copy()
    cut_label = str(int(cut)) if float(cut).is_integer() else str(cut)
    groups: list[str | None] = []
    for raw in out["AGE"]:
        age = to_float(raw)
        if age is None:
            groups.append(None)
        else:
            groups.append(f"<{cut_label}" if age < cut else f">={cut_label}")
    out["AGEGR1"] = groups
    codelists = dict(out.attrs.get("codelists") or {})
    codelists["AGEGR1"] = factor_levels(groups)
    for col in char_vars:
        if col != "AGEGR1":
            codelists[col] = factor_levels(out[col], levels=codelists.get(col))
    out.attrs["codelists"] = codelists
    return _with_labels(out, adsl, {"AGEGR1": "Age Group"})


def aesi_label(
    aesi: list[Any],
    scope: list[Any] | None = None,
    label: str | None = None,
) -> str | None:
    """Compute AESI flag label: 'NAME (SCOPE)', 'NAME', or fallback column label."""
    names = list(dict.fromkeys(str(v) for v in aesi if not is_missing(v)))
    if len(names) == 1 and scope is not None:
        scopes = list(dict.fromkeys(str(v) for v in scope if not is_missing(v)))
        if len(scopes) != 1:
            raise ValueError("the basket's scope must be one value")
        return f"{names[0]} ({scopes[0]})"
    if len(names) == 1:
        return names[0]
    return label


def preprocess_adae(adae: Table) -> Table:
    """Derive convenience boolean analysis flags (TMPFL_SER/REL/GR5, TMP_SMQ01/02, TMP_CQ01)."""
    out = adae.copy()
    lab = labels_of(adae)
    out["TMPFL_SER"] = [v == "Y" for v in out["AESER"]]
    out["TMPFL_REL"] = [v == "Y" for v in out["AEREL"]]
    out["TMPFL_GR5"] = [str(v) == "5" for v in out["AETOXGR"]]

    extra_labels: dict[str, str | None] = {
        "TMPFL_SER": "Serious AE",
        "TMPFL_REL": "Related AE",
        "TMPFL_GR5": "Grade 5 AE",
    }
    if "SMQ01NAM" in out:
        out["TMP_SMQ01"] = [not is_missing(v) for v in out["SMQ01NAM"]]
        extra_labels["TMP_SMQ01"] = aesi_label(
            out["SMQ01NAM"],
            out["SMQ01SC"] if "SMQ01SC" in out else None,
            lab.get("SMQ01NAM"),
        )
    if "SMQ02NAM" in out:
        out["TMP_SMQ02"] = [not is_missing(v) for v in out["SMQ02NAM"]]
        extra_labels["TMP_SMQ02"] = aesi_label(
            out["SMQ02NAM"],
            out["SMQ02SC"] if "SMQ02SC" in out else None,
            lab.get("SMQ02NAM"),
        )
    if "CQ01NAM" in out:
        out["TMP_CQ01"] = [not is_missing(v) for v in out["CQ01NAM"]]
        extra_labels["TMP_CQ01"] = aesi_label(out["CQ01NAM"], None, lab.get("CQ01NAM"))
    return _with_labels(out, adae, extra_labels)


def preprocess_adam(raw: dict[str, Table]) -> dict[str, Any]:
    """Preprocess available ADaM tables and return ``{'datasets': ..., 'meta': ...}``."""
    out: dict[str, Table] = {}
    if "ADSL" in raw:
        out["ADSL"] = preprocess_adsl(raw["ADSL"])
    if "ADAE" in raw:
        out["ADAE"] = preprocess_adae(raw["ADAE"])
    for name, tbl in raw.items():
        if name not in out:
            out[name] = tbl.copy()
    return {
        "datasets": out,
        "meta": {
            "adsl_char_vars": adsl_character_vars(raw["ADSL"]) if "ADSL" in raw else [],
        },
    }
