# SPDX-License-Identifier: MIT
"""Tests for schema definitions and ADaM-style data contract validation."""
from __future__ import annotations

import json
import warnings
from pathlib import Path

import pytest

from diff_workbench.contract import (
    ContractError,
    DataWarning,
    check_app_defaults,
    validate_adam,
    validate_schema_definition,
    validate_table,
)
from diff_workbench.fixtures import generate_synthetic_adae, generate_synthetic_adsl
from diff_workbench.models import ColumnSpec, DatasetSchema, DatasetTable
from diff_workbench.specs import (
    available_adam_specs,
    load_schema_file,
    schema_from_adam_spec,
    schema_from_dict,
)


@pytest.mark.parametrize("dataset", available_adam_specs())
def test_bundled_adam_specs_are_well_formed(dataset: str):
    schema = schema_from_adam_spec(dataset)
    issues = validate_schema_definition(schema, enforce_sas_names=True)
    errors = [i for i in issues if i.severity == "error"]
    assert errors == [], errors
    assert len(schema.columns) >= 40


def test_validate_schema_definition_catches_invalid_rules():
    bad_schema = DatasetSchema(
        name="CUSTOM",
        columns=(
            ColumnSpec(name="TOO_LONG_VAR_NAME", label="x" * 45, dtype="unknown", core="Bad"),
            ColumnSpec(name="DUPCOL", dtype="text", core="Req"),
            ColumnSpec(name="DUPCOL", dtype="text", core="Req"),
        ),
    )
    issues = validate_schema_definition(bad_schema, enforce_sas_names=True)
    rules = {i.rule for i in issues}
    assert "sas_variable_name" in rules
    assert "sas_label_length" in rules
    assert "schema_invalid_type" in rules
    assert "schema_invalid_core" in rules
    assert "schema_duplicate_column" in rules


def test_validate_table_passes_clean_synthetic_adsl():
    adsl = generate_synthetic_adsl(n_subjects=15, seed=42)
    report = validate_table(adsl, schema_from_adam_spec("ADSL"))
    assert report.verdict == "PASS"
    assert report.passed is True
    assert report.errors == []


def test_validate_table_catches_missing_cols_dups_types_codelists_and_range():
    schema = DatasetSchema(
        name="ADSL",
        key_column="USUBJID",
        unique_key=True,
        columns=(
            ColumnSpec(name="STUDYID", dtype="text", required=True, nullable=False),
            ColumnSpec(name="USUBJID", dtype="text", required=True, nullable=False, unique=True, pattern=r"^STUDY-\d{3}$"),
            ColumnSpec(name="AGE", dtype="integer", required=True, min_value=0, max_value=120),
            ColumnSpec(name="SEX", dtype="text", required=True, allowed_values=("M", "F")),
            ColumnSpec(name="RANDDT", dtype="date", required=True),
            ColumnSpec(name="REQUIRED_MISSING", dtype="text", required=True),
        ),
    )
    tbl = DatasetTable(
        name="ADSL",
        columns=["STUDYID", "USUBJID", "AGE", "SEX", "RANDDT"],
        rows=[
            {"STUDYID": "S1", "USUBJID": "STUDY-001", "AGE": 45, "SEX": "M", "RANDDT": "2024-05-01"},
            {"STUDYID": None, "USUBJID": "STUDY-001", "AGE": 150, "SEX": "X", "RANDDT": "not-a-date"},
            {"STUDYID": "S1", "USUBJID": "BADKEY", "AGE": "forty", "SEX": "F", "RANDDT": "2024-02-30"},
        ],
    )
    report = validate_table(tbl, schema)
    assert report.verdict == "FAIL"
    rules = {i.rule for i in report.errors}
    assert "required_columns" in rules
    assert "unique_key" in rules
    assert "not_null" in rules
    assert "column_type" in rules
    assert "domain_codelist" in rules
    assert "numeric_range" in rules
    assert "pattern_match" in rules


def test_validate_table_empty_dataset():
    tbl = DatasetTable(name="ADSL", columns=["STUDYID", "USUBJID"], rows=[])
    rep = validate_table(tbl, schema_from_dict({"name": "ADSL", "columns": ["STUDYID", "USUBJID"]}))
    assert rep.verdict == "FAIL"
    assert any(i.rule == "non_empty_dataset" for i in rep.errors)


def test_validate_adam_bundle_orphans_defaults_and_raise_on_error():
    adsl = generate_synthetic_adsl(n_subjects=10, seed=5)
    adae = generate_synthetic_adae(adsl, seed=5)

    # Inject an orphan USUBJID into ADAE not present in ADSL
    orphan_row = dict(adae.rows[0])
    orphan_row["USUBJID"] = "STUDY-001-999-9999"
    orphan_row["RECORD_ID"] = "STUDY-001-999-9999|1"
    adae.rows.append(orphan_row)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        report = validate_adam(
            {"ADSL": adsl, "ADAE": adae},
            require_all=False,
            check_defaults=True,
            emit_warnings=True,
        )
    assert report.verdict == "WARN"
    assert report.orphan_subjects == {"ADAE": 1}
    assert any(issubclass(w.category, DataWarning) for w in caught)

    # Require all datasets -> ContractError when raise_on_error=True
    with pytest.raises(ContractError, match="Missing required datasets"):
        validate_adam({"ADSL": adsl}, require_all=True, raise_on_error=True)


def test_check_app_defaults_reports_missing_values():
    adsl = generate_synthetic_adsl(n_subjects=6, seed=11)
    # Remove ARM C rows so default check flags ARM C
    filtered = adsl.filter_rows(lambda r: r["ARMCD"] != "ARM C")
    missing = check_app_defaults({"ADSL": filtered}, [("ADSL", "ARMCD", ["ARM A", "ARM B", "ARM C"])])
    assert missing == ["ADSL$ARMCD: ARM C"]


def test_custom_json_schema_file_loading(tmp_path: Path):
    schema_path = tmp_path / "custom_schema.json"
    schema_path.write_text(json.dumps({
        "name": "CUSTOM",
        "key_column": "ID",
        "unique_key": True,
        "columns": [
            {"name": "ID", "dtype": "text", "required": True, "nullable": False},
            {"name": "SCORE", "dtype": "float", "min_value": 0.0, "max_value": 100.0},
        ],
    }), encoding="utf-8")
    loaded = load_schema_file(schema_path)
    tbl = DatasetTable(name="CUSTOM", columns=["ID", "SCORE"], rows=[{"ID": "A1", "SCORE": 92.5}])
    rep = validate_table(tbl, loaded)
    assert rep.verdict == "PASS"
