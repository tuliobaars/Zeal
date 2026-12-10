# SPDX-License-Identifier: MIT
"""Schema and ADaM-style data contract validation (pure Python stdlib)."""
from __future__ import annotations

import datetime as dt
import re
import warnings
from typing import Any

from .models import (
    VALID_CORES,
    VALID_TYPES,
    ContractIssue,
    ContractReport,
    DatasetSchema,
    DatasetTable,
)
from .preprocess import ISO_DTC_RE, blank_to_none
from .specs import adam_app_defaults, adam_contract, available_adam_specs, schema_from_adam_spec

SAS_VAR_NAME_RE = re.compile(r"^[A-Z][A-Z0-9]{0,7}$")


class ContractError(ValueError):
    """Raised when datasets fail required data contract checks."""


class DataWarning(UserWarning):
    """Non-fatal data quality or default-selection warning."""


def _is_valid_type(value: Any, dtype: str) -> bool:
    if value is None:
        return True
    if dtype == "text":
        return isinstance(value, str)
    if dtype == "boolean":
        if isinstance(value, bool):
            return True
        if isinstance(value, str):
            return value.strip().lower() in ("true", "false", "y", "n", "0", "1")
        return False
    if dtype == "integer":
        if isinstance(value, bool):
            return False
        if isinstance(value, int):
            return True
        if isinstance(value, float):
            return value.is_integer()
        if isinstance(value, str):
            s = value.strip()
            if not s:
                return True
            try:
                f = float(s)
                return f.is_integer()
            except ValueError:
                return False
        return False
    if dtype == "float":
        if isinstance(value, bool):
            return False
        if isinstance(value, (int, float)):
            return value == value  # not NaN
        if isinstance(value, str):
            s = value.strip()
            if not s:
                return True
            try:
                f = float(s)
                return f == f
            except ValueError:
                return False
        return False
    if dtype in ("date", "datetime"):
        if not isinstance(value, str):
            return False
        s = value.strip()
        if not s:
            return True
        m = ISO_DTC_RE.match(s)
        if not m:
            return False
        year, month, day = m.group(1), m.group(2), m.group(3)
        if day is not None:
            try:
                dt.date(int(year), int(month), int(day))
            except ValueError:
                return False
        return True
    return True


def _as_numeric(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        try:
            return float(s)
        except ValueError:
            return None
    return None


def validate_schema_definition(schema: DatasetSchema, *, enforce_sas_names: bool = True) -> list[ContractIssue]:
    """Validate that a DatasetSchema itself is well-formed (mirrors Zeal's spec checks)."""
    issues: list[ContractIssue] = []
    seen: set[str] = set()
    for col in schema.columns:
        if col.name in seen:
            issues.append(ContractIssue(
                dataset=schema.name,
                rule="schema_duplicate_column",
                severity="error",
                column=col.name,
                message=f"Duplicate column definition '{col.name}' in schema {schema.name}.",
            ))
        seen.add(col.name)
        if enforce_sas_names and not SAS_VAR_NAME_RE.fullmatch(col.name):
            issues.append(ContractIssue(
                dataset=schema.name,
                rule="sas_variable_name",
                severity="error",
                column=col.name,
                message=f"Variable '{col.name}' does not match SAS 8-char uppercase rule.",
            ))
        if col.label and len(col.label) > 40:
            issues.append(ContractIssue(
                dataset=schema.name,
                rule="sas_label_length",
                severity="warning",
                column=col.name,
                message=f"Variable '{col.name}' label exceeds 40 characters ({len(col.label)}).",
            ))
        if col.dtype not in VALID_TYPES:
            issues.append(ContractIssue(
                dataset=schema.name,
                rule="schema_invalid_type",
                severity="error",
                column=col.name,
                message=f"Variable '{col.name}' has unsupported type {col.dtype!r}.",
            ))
        if col.core not in VALID_CORES:
            issues.append(ContractIssue(
                dataset=schema.name,
                rule="schema_invalid_core",
                severity="error",
                column=col.name,
                message=f"Variable '{col.name}' has invalid core flag {col.core!r}.",
            ))
    return issues


def validate_table(
    table: DatasetTable,
    schema: DatasetSchema | None = None,
    *,
    allow_empty: bool = False,
    max_examples_per_rule: int = 5,
    strict_types: bool = True,
) -> ContractReport:
    """Validate a single DatasetTable against a DatasetSchema."""
    ds_name = table.name
    active_schema = schema or schema_from_adam_spec(ds_name)
    issues: list[ContractIssue] = []

    if len(table) == 0 and not allow_empty:
        issues.append(ContractIssue(
            dataset=ds_name,
            rule="non_empty_dataset",
            severity="error",
            message=f"{ds_name} has no rows.",
        ))

    req_cols = active_schema.all_required_columns()
    missing_cols = [c for c in req_cols if c not in table.columns]
    if missing_cols:
        issues.append(ContractIssue(
            dataset=ds_name,
            rule="required_columns",
            severity="error",
            message=f"{ds_name} is missing required columns: {', '.join(missing_cols)}",
            details={"missing_columns": missing_cols},
        ))

    key_col = active_schema.key_column
    if active_schema.unique_key and key_col:
        if key_col not in table.columns:
            issues.append(ContractIssue(
                dataset=ds_name,
                rule="key_column_present",
                severity="error",
                column=key_col,
                message=f"{ds_name} is missing primary key column '{key_col}'.",
            ))
        else:
            seen_keys: dict[str, int] = {}
            dup_keys: list[str] = []
            for idx, row in enumerate(table.rows):
                val = blank_to_none(row.get(key_col))
                if val is None:
                    issues.append(ContractIssue(
                        dataset=ds_name,
                        rule="key_not_null",
                        severity="error",
                        column=key_col,
                        row_index=idx,
                        message=f"{ds_name} row {idx} has missing key '{key_col}'.",
                    ))
                    continue
                sval = str(val)
                if sval in seen_keys:
                    dup_keys.append(sval)
                else:
                    seen_keys[sval] = idx
            if dup_keys:
                unique_dups = sorted(set(dup_keys))
                issues.append(ContractIssue(
                    dataset=ds_name,
                    rule="unique_key",
                    severity="error",
                    column=key_col,
                    message=f"{ds_name} has duplicated {key_col} values ({len(unique_dups)} keys; e.g. {', '.join(unique_dups[:5])}).",
                    details={"duplicates": unique_dups[:max_examples_per_rule], "total_duplicate_keys": len(unique_dups)},
                ))

    col_specs = active_schema.column_map()
    for col_name, spec in col_specs.items():
        if col_name not in table.columns:
            continue

        null_rows: list[int] = []
        type_bad: list[tuple[int, Any]] = []
        codelist_bad: list[tuple[int, Any]] = []
        range_bad: list[tuple[int, Any]] = []
        pattern_bad: list[tuple[int, Any]] = []
        seen_vals: set[str] = set()
        dup_vals: set[str] = set()
        compiled_pat = re.compile(spec.pattern) if spec.pattern else None

        for idx, row in enumerate(table.rows):
            val = blank_to_none(row.get(col_name))
            if val is None:
                if not spec.nullable:
                    null_rows.append(idx)
                continue

            if spec.unique and not (active_schema.unique_key and col_name == key_col):
                sv = str(val)
                if sv in seen_vals:
                    dup_vals.add(sv)
                else:
                    seen_vals.add(sv)

            if strict_types and not _is_valid_type(val, spec.dtype):
                type_bad.append((idx, val))
                continue

            if spec.allowed_values:
                if str(val) not in spec.allowed_values:
                    codelist_bad.append((idx, val))

            if spec.min_value is not None or spec.max_value is not None:
                num = _as_numeric(val)
                if num is not None:
                    if spec.min_value is not None and num < spec.min_value:
                        range_bad.append((idx, val))
                    elif spec.max_value is not None and num > spec.max_value:
                        range_bad.append((idx, val))

            if compiled_pat is not None and not compiled_pat.fullmatch(str(val)):
                pattern_bad.append((idx, val))

        if null_rows:
            issues.append(ContractIssue(
                dataset=ds_name,
                rule="not_null",
                severity="error",
                column=col_name,
                row_index=null_rows[0],
                message=f"{ds_name}.{col_name} has {len(null_rows)} missing values where non-null is required.",
                details={"row_indices": null_rows[:max_examples_per_rule], "count": len(null_rows)},
            ))

        if dup_vals:
            sorted_dups = sorted(dup_vals)
            issues.append(ContractIssue(
                dataset=ds_name,
                rule="unique_column",
                severity="error",
                column=col_name,
                message=f"{ds_name}.{col_name} has duplicated values: {', '.join(sorted_dups[:5])}.",
                details={"duplicates": sorted_dups[:max_examples_per_rule], "count": len(sorted_dups)},
            ))

        if type_bad:
            samples = [{"row": i, "value": v} for i, v in type_bad[:max_examples_per_rule]]
            issues.append(ContractIssue(
                dataset=ds_name,
                rule="column_type",
                severity="error",
                column=col_name,
                row_index=type_bad[0][0],
                message=f"{ds_name}.{col_name} has {len(type_bad)} value(s) failing type '{spec.dtype}'.",
                details={"expected_type": spec.dtype, "count": len(type_bad), "examples": samples},
            ))

        if codelist_bad:
            bad_unique = sorted({str(v) for _, v in codelist_bad})
            issues.append(ContractIssue(
                dataset=ds_name,
                rule="domain_codelist",
                severity="error",
                column=col_name,
                row_index=codelist_bad[0][0],
                message=(
                    f"{ds_name}.{col_name} has {len(codelist_bad)} value(s) outside allowed codelist "
                    f"{list(spec.allowed_values)} (found: {', '.join(bad_unique[:5])})."
                ),
                details={"allowed": list(spec.allowed_values), "unexpected": bad_unique[:max_examples_per_rule], "count": len(codelist_bad)},
            ))

        if range_bad:
            samples = [{"row": i, "value": v} for i, v in range_bad[:max_examples_per_rule]]
            issues.append(ContractIssue(
                dataset=ds_name,
                rule="numeric_range",
                severity="error",
                column=col_name,
                row_index=range_bad[0][0],
                message=(
                    f"{ds_name}.{col_name} has {len(range_bad)} value(s) outside range "
                    f"[{spec.min_value}, {spec.max_value}]."
                ),
                details={"min": spec.min_value, "max": spec.max_value, "count": len(range_bad), "examples": samples},
            ))

        if pattern_bad:
            samples = [{"row": i, "value": v} for i, v in pattern_bad[:max_examples_per_rule]]
            issues.append(ContractIssue(
                dataset=ds_name,
                rule="pattern_match",
                severity="error",
                column=col_name,
                row_index=pattern_bad[0][0],
                message=f"{ds_name}.{col_name} has {len(pattern_bad)} value(s) failing pattern {spec.pattern!r}.",
                details={"pattern": spec.pattern, "count": len(pattern_bad), "examples": samples},
            ))

    has_errors = any(i.severity == "error" for i in issues)
    has_warnings = any(i.severity == "warning" for i in issues)
    verdict = "FAIL" if has_errors else ("WARN" if has_warnings else "PASS")
    return ContractReport(
        verdict=verdict,
        checked_datasets=[ds_name],
        issues=issues,
        dataset_summaries={
            ds_name: {
                "rows": len(table),
                "columns": len(table.columns),
                "errors": sum(1 for i in issues if i.severity == "error"),
                "warnings": sum(1 for i in issues if i.severity == "warning"),
                "verdict": verdict,
            }
        },
    )


def check_app_defaults(
    datasets: dict[str, DatasetTable],
    defaults: list[tuple[str, str, list[str]]] | None = None,
    *,
    emit_warning: bool = False,
) -> list[str]:
    """Check whether expected default filter values exist in the loaded datasets."""
    targets = adam_app_defaults() if defaults is None else defaults
    missing: list[str] = []
    for ds_name, col_name, expected_values in targets:
        tbl = datasets.get(ds_name)
        if not isinstance(tbl, DatasetTable) or col_name not in tbl.columns:
            have: set[str] = set()
        else:
            have = {
                str(v)
                for v in tbl.column_values(col_name)
                if blank_to_none(v) is not None
            }
        absent = [v for v in expected_values if v not in have]
        if absent:
            missing.append(f"{ds_name}${col_name}: {', '.join(absent)}")
    if missing and emit_warning:
        warnings.warn(
            "Values used as default selections are not in the data: " + "; ".join(missing),
            DataWarning,
            stacklevel=2,
        )
    return missing


def validate_adam(
    datasets: dict[str, DatasetTable],
    *,
    contract: dict[str, list[str]] | None = None,
    schemas: dict[str, DatasetSchema] | None = None,
    require_all: bool = True,
    check_defaults: bool = True,
    strict_types: bool = True,
    raise_on_error: bool = False,
    emit_warnings: bool = False,
) -> ContractReport:
    """Validate a bundle of ADaM DatasetTables against required contracts & domain rules."""
    req_contract = adam_contract() if contract is None else contract
    issues: list[ContractIssue] = []
    summaries: dict[str, dict[str, Any]] = {}

    missing_ds = [d for d in req_contract if d not in datasets]
    extra_ds = [d for d in datasets if d not in req_contract]

    if missing_ds and require_all:
        issues.append(ContractIssue(
            dataset="BUNDLE",
            rule="missing_datasets",
            severity="error",
            message="Missing required datasets: " + ", ".join(missing_ds),
            details={"missing_datasets": missing_ds},
        ))
    elif missing_ds:
        issues.append(ContractIssue(
            dataset="BUNDLE",
            rule="optional_datasets_missing",
            severity="warning",
            message="Optional contract datasets not present: " + ", ".join(missing_ds),
            details={"missing_datasets": missing_ds},
        ))

    checked: list[str] = []
    for ds_name in req_contract:
        if ds_name not in datasets:
            continue
        checked.append(ds_name)
        tbl = datasets[ds_name]
        if not isinstance(tbl, DatasetTable):
            issues.append(ContractIssue(
                dataset=ds_name,
                rule="dataset_type",
                severity="error",
                message=f"{ds_name} is not a DatasetTable.",
            ))
            continue

        # Merge contract required columns into schema
        ds_schema = (schemas or {}).get(ds_name)
        if ds_schema is None:
            base = schema_from_adam_spec(ds_name)
            ds_schema = DatasetSchema(
                name=ds_name,
                label=base.label,
                key_column=base.key_column,
                unique_key=base.unique_key,
                columns=base.columns,
                required_columns=tuple(req_contract[ds_name]),
                standard=base.standard,
                description=base.description,
            )

        sub_report = validate_table(tbl, ds_schema, strict_types=strict_types)
        issues.extend(sub_report.issues)
        summaries[ds_name] = sub_report.dataset_summaries[ds_name]

    # Datasets outside the contract that have a bundled variable spec (e.g. ADPC, ADCM)
    # are validated as optional datasets against that spec.
    bundled = set(available_adam_specs())
    for ds_name, tbl in datasets.items():
        if ds_name in req_contract or ds_name not in bundled or not isinstance(tbl, DatasetTable):
            continue
        ds_schema = (schemas or {}).get(ds_name) or schema_from_adam_spec(ds_name)
        sub_report = validate_table(tbl, ds_schema, strict_types=strict_types)
        issues.extend(sub_report.issues)
        summaries[ds_name] = sub_report.dataset_summaries[ds_name]
        checked.append(ds_name)

    # Cross-dataset referential integrity: orphan subjects without an ADSL record
    orphans: dict[str, int] = {}
    adsl = datasets.get("ADSL")
    if isinstance(adsl, DatasetTable) and "USUBJID" in adsl.columns:
        adsl_ids = {
            str(v) for v in adsl.column_values("USUBJID") if blank_to_none(v) is not None
        }
        for ds_name, tbl in datasets.items():
            if ds_name == "ADSL" or not isinstance(tbl, DatasetTable) or "USUBJID" not in tbl.columns:
                continue
            ds_ids = {
                str(v) for v in tbl.column_values("USUBJID") if blank_to_none(v) is not None
            }
            orphan_ids = sorted(ds_ids - adsl_ids)
            if orphan_ids:
                orphans[ds_name] = len(orphan_ids)
                issues.append(ContractIssue(
                    dataset=ds_name,
                    rule="orphan_subjects",
                    severity="warning",
                    column="USUBJID",
                    message=f"{ds_name} contains {len(orphan_ids)} USUBJID(s) not present in ADSL.",
                    details={"count": len(orphan_ids), "examples": orphan_ids[:5]},
                ))
        if orphans and emit_warnings:
            warnings.warn(
                "Subjects without an ADSL record: "
                + ", ".join(f"{k} ({v})" for k, v in orphans.items()),
                DataWarning,
                stacklevel=2,
            )

    missing_defaults: list[str] = []
    if check_defaults:
        relevant_defaults = [
            d for d in adam_app_defaults() if require_all or d[0] in datasets
        ]
        missing_defaults = check_app_defaults(
            datasets, relevant_defaults, emit_warning=emit_warnings
        )
        for item in missing_defaults:
            ds_part = item.split("$", 1)[0]
            issues.append(ContractIssue(
                dataset=ds_part,
                rule="app_default_missing",
                severity="warning",
                message=f"Expected default selection missing: {item}",
            ))

    has_errors = any(i.severity == "error" for i in issues)
    has_warnings = any(i.severity == "warning" for i in issues)
    verdict = "FAIL" if has_errors else ("WARN" if has_warnings else "PASS")

    report = ContractReport(
        verdict=verdict,
        checked_datasets=checked,
        missing_datasets=missing_ds,
        extra_datasets=extra_ds,
        issues=issues,
        missing_defaults=missing_defaults,
        orphan_subjects=orphans,
        dataset_summaries=summaries,
    )

    if raise_on_error and has_errors:
        err_lines = [i.message for i in report.errors]
        raise ContractError(
            "The ADaM data does not meet the data contract:\n  - "
            + "\n  - ".join(err_lines)
        )
    return report
