# SPDX-License-Identifier: MIT
"""Built-in ADaM data contracts, variable specifications, and JSON schema loaders."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import ColumnSpec, DatasetSchema

DATA_DIR = Path(__file__).parent / "data"

_CACHE: dict[str, Any] = {}


def _load_json_asset(filename: str) -> dict[str, Any]:
    if filename not in _CACHE:
        path = DATA_DIR / filename
        _CACHE[filename] = json.loads(path.read_text(encoding="utf-8"))
    return _CACHE[filename]


def adam_contract() -> dict[str, list[str]]:
    """Return {dataset: [required columns]} from the bundled ADaM contract."""
    raw = _load_json_asset("contracts.json")["adam_contract"]
    return {ds: list(cols) for ds, cols in raw.items()}


def adam_app_defaults() -> list[tuple[str, str, list[str]]]:
    """Return [(dataset, column, expected default values)] from contracts.json."""
    raw = _load_json_asset("contracts.json")["app_defaults"]
    return [(ds, col, list(vals)) for ds, col, vals in raw]


def html_preview_columns() -> dict[str, list[str]]:
    """Return default preview column order for common ADaM datasets."""
    raw = _load_json_asset("contracts.json").get("html_columns", {})
    return {ds: list(cols) for ds, cols in raw.items()}


def age_group_config() -> dict[str, Any]:
    """Return the default AGEGR1 cut configuration."""
    return dict(_load_json_asset("contracts.json").get("agegr1", {"cut": 45, "below": "<45", "from": ">=45"}))


def load_adam_spec_raw(dataset: str) -> dict[str, Any]:
    """Load the raw JSON variable specification for ADSL, ADAE, or ADLB."""
    name = dataset.strip().lower()
    filename = f"{name}.json"
    path = DATA_DIR / filename
    if not path.exists():
        raise KeyError(f"No bundled ADaM spec for dataset {dataset!r}")
    return _load_json_asset(filename)


def available_adam_specs() -> list[str]:
    """Return sorted dataset names that have full bundled ADaM variable specs."""
    return sorted(p.stem.upper() for p in DATA_DIR.glob("ad*.json"))


def analysis_key(dataset: str) -> tuple[str, ...] | None:
    """Natural analysis key of a bundled dataset spec (``analysis_keys``), if declared."""
    try:
        raw = load_adam_spec_raw(dataset)
    except KeyError:
        return None
    keys = raw.get("analysis_keys")
    return tuple(keys) if keys else None


def builtin_domain_codelists() -> dict[str, dict[str, tuple[str, ...]]]:
    """Controlled terminology hints for standard ADaM columns."""
    return {
        "ADSL": {
            "SEX": ("M", "F", "U", "UNDIFFERENTIATED"),
            "SAFFL": ("Y", "N"),
            "ITTFL": ("Y", "N"),
            "DTHFL": ("Y", "N"),
            "EOSSTT": ("COMPLETED", "DISCONTINUED", "ONGOING"),
            "EOTSTT": ("COMPLETED", "DISCONTINUED", "ONGOING"),
        },
        "ADAE": {
            "AESER": ("Y", "N"),
            "AEREL": ("Y", "N"),
            "TRTEMFL": ("Y", "N"),
            "ANL01FL": ("Y", "N"),
            "AETOXGR": ("1", "2", "3", "4", "5"),
        },
        "ADLB": {
            "ANRIND": ("LOW", "NORMAL", "HIGH"),
            "BNRIND": ("LOW", "NORMAL", "HIGH"),
            "ABLFL": ("Y", "N"),
            "ANL01FL": ("Y", "N"),
            "ONTRTFL": ("Y", "N"),
        },
    }


def schema_from_adam_spec(dataset: str) -> DatasetSchema:
    """Build a DatasetSchema from a bundled ADaM spec JSON and contracts.json."""
    ds = dataset.strip().upper()
    contract_cols = set(adam_contract().get(ds, []))
    codelists = builtin_domain_codelists().get(ds, {})

    try:
        raw = load_adam_spec_raw(ds)
    except KeyError:
        cols = tuple(
            ColumnSpec(name=c, required=True, dtype="text", core="Req")
            for c in adam_contract().get(ds, [])
        )
        return DatasetSchema(
            name=ds,
            label=f"{ds} Analysis Dataset",
            key_column="USUBJID",
            unique_key=(ds == "ADSL"),
            columns=cols,
            required_columns=tuple(adam_contract().get(ds, [])),
        )

    columns: list[ColumnSpec] = []
    for var in raw.get("variables", []):
        vname = var["name"]
        core = var.get("core", "Perm")
        required = vname in contract_cols or core == "Req"
        min_val = 0.0 if vname == "AGE" else None
        max_val = 130.0 if vname == "AGE" else None
        columns.append(
            ColumnSpec(
                name=vname,
                label=var.get("label", ""),
                dtype=var.get("type", "text"),
                required=required,
                nullable=(vname not in ("STUDYID", "USUBJID")),
                unique=(ds == "ADSL" and vname == "USUBJID"),
                core=core,
                allowed_values=codelists.get(vname, ()),
                min_value=min_val,
                max_value=max_val,
                origin=var.get("origin", ""),
                rule=var.get("rule", ""),
            )
        )

    return DatasetSchema(
        name=ds,
        label=raw.get("label", ds),
        key_column="USUBJID" if ds == "ADSL" else (raw.get("keys") or ["USUBJID"])[-1],
        unique_key=(ds == "ADSL"),
        columns=tuple(columns),
        required_columns=tuple(adam_contract().get(ds, [])),
        standard=raw.get("standard", ""),
        description=raw.get("structure", ""),
    )


def schema_from_dict(data: dict[str, Any]) -> DatasetSchema:
    """Parse a DatasetSchema from a plain JSON/dict schema definition."""
    name = str(data.get("name") or data.get("dataset") or "DATASET").upper()
    cols: list[ColumnSpec] = []
    raw_cols = data.get("columns") or data.get("variables") or []
    for entry in raw_cols:
        if isinstance(entry, str):
            cols.append(ColumnSpec(name=entry, required=True))
            continue
        allowed = tuple(str(v) for v in (entry.get("allowed_values") or ()))
        cols.append(
            ColumnSpec(
                name=str(entry["name"]),
                label=str(entry.get("label", "")),
                dtype=str(entry.get("dtype") or entry.get("type") or "text"),
                required=bool(entry.get("required", entry.get("core") == "Req")),
                nullable=bool(entry.get("nullable", True)),
                unique=bool(entry.get("unique", False)),
                core=str(entry.get("core", "Perm")),
                allowed_values=allowed,
                min_value=entry.get("min_value"),
                max_value=entry.get("max_value"),
                pattern=entry.get("pattern"),
                origin=str(entry.get("origin", "")),
                rule=str(entry.get("rule", "")),
            )
        )
    req_cols = tuple(str(c) for c in (data.get("required_columns") or ()))
    return DatasetSchema(
        name=name,
        label=str(data.get("label", name)),
        key_column=data.get("key_column", "USUBJID"),
        unique_key=bool(data.get("unique_key", False)),
        columns=tuple(cols),
        required_columns=req_cols,
        standard=str(data.get("standard", "")),
        description=str(data.get("description", "")),
    )


def load_schema_file(path: str | Path) -> DatasetSchema:
    """Load a custom DatasetSchema from a JSON file."""
    p = Path(path)
    payload = json.loads(p.read_text(encoding="utf-8"))
    return schema_from_dict(payload)


def variable_labels_map(dataset: str | None = None) -> dict[str, str]:
    """Return {column_name: label} for one ADaM dataset or merged across all bundled specs."""
    out: dict[str, str] = {}
    targets = [dataset.upper()] if dataset else available_adam_specs()
    for ds in targets:
        try:
            raw = load_adam_spec_raw(ds)
        except KeyError:
            continue
        for var in raw.get("variables", []):
            out.setdefault(var["name"], var.get("label", ""))
    return out
