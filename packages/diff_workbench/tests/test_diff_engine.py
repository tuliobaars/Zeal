# SPDX-License-Identifier: MIT
"""Tests for single-key row/cell diffing and column profiling (v1)."""
from __future__ import annotations

import pytest

from diff_workbench.diff_engine import DiffEngineError, diff_tables, profile_column, profile_table
from diff_workbench.models import DatasetTable


def _sample_tables():
    base = DatasetTable(
        name="ADSL",
        columns=["USUBJID", "AGE", "SEX", "BMIBL", "DTHDTF", "NOTE"],
        rows=[
            {"USUBJID": "S1", "AGE": 45, "SEX": "M", "BMIBL": 24.5, "DTHDTF": "D", "NOTE": "ok"},
            {"USUBJID": "S2", "AGE": 52, "SEX": "F", "BMIBL": 27.1, "DTHDTF": None, "NOTE": "stable"},
            {"USUBJID": "S3", "AGE": 60, "SEX": "M", "BMIBL": 22.0, "DTHDTF": None, "NOTE": "removed"},
        ],
        labels={"USUBJID": "Subject ID", "AGE": "Age", "BMIBL": "Baseline BMI"},
    )
    cand = DatasetTable(
        name="ADSL",
        columns=["USUBJID", "SEX", "AGE", "BMIBL", "DTHDTF", "NOTE", "EXTRA"],
        rows=[
            {"USUBJID": "S1", "SEX": "M", "AGE": 45, "BMIBL": 24.6, "DTHDTF": None, "NOTE": "ok ", "EXTRA": "new"},
            {"USUBJID": "S2", "SEX": "F", "AGE": 52, "BMIBL": 27.1 + 1e-12, "DTHDTF": "M", "NOTE": "stable", "EXTRA": "new"},
            {"USUBJID": "S4", "SEX": "F", "AGE": 33, "BMIBL": 21.0, "DTHDTF": None, "NOTE": "added", "EXTRA": "new"},
        ],
    )
    return base, cand


def test_diff_tables_identical_passes():
    base, _ = _sample_tables()
    res = diff_tables(base, base.copy(), key_column="USUBJID")
    assert res.verdict == "PASS"
    assert res.matched_rows == 3
    assert res.unchanged_rows == 3
    assert res.changed_rows == 0
    assert res.total_cell_diffs == 0
    assert res.column_order_changed is False


def test_diff_tables_detects_row_schema_and_cell_diff_kinds():
    base, cand = _sample_tables()
    res = diff_tables(base, cand, key_column="USUBJID", abs_tol=1e-9)
    assert res.verdict == "FAIL"
    assert res.added_keys == ["S4"]
    assert res.removed_keys == ["S3"]
    assert res.matched_rows == 2
    assert res.changed_rows == 2
    assert res.column_order_changed is True
    assert res.columns_only_candidate == ["EXTRA"]

    # Float noise on S2 BMIBL (1e-12) tolerated; S1 BMIBL (+0.1) flagged
    bmi_var = res.by_variable["BMIBL"]
    assert bmi_var.status == "different"
    assert bmi_var.diff_count == 1
    assert bmi_var.max_abs_delta == pytest.approx(0.1)

    # DTHDTF has 1 null_added (D -> None) and 1 null_removed (None -> M)
    dth_var = res.by_variable["DTHDTF"]
    assert dth_var.null_added == 1
    assert dth_var.null_removed == 1

    # NOTE has whitespace_only diff on S1
    note_var = res.by_variable["NOTE"]
    assert note_var.whitespace_diffs == 1

    # Ignoring whitespace clears NOTE diff
    res_no_ws = diff_tables(base, cand, key_column="USUBJID", ignore_whitespace=True)
    assert res_no_ws.by_variable["NOTE"].status == "equal"


def test_diff_tables_type_mismatch_and_duplicate_keys():
    base = DatasetTable(
        name="T",
        columns=["ID", "FLAG"],
        rows=[{"ID": "1", "FLAG": "Y"}, {"ID": "1", "FLAG": "N"}],
    )
    cand = DatasetTable(
        name="T",
        columns=["ID", "FLAG"],
        rows=[{"ID": "1", "FLAG": True}],
    )
    res = diff_tables(base, cand, key_column="ID")
    assert res.verdict == "FAIL"
    assert res.duplicate_keys_baseline == ["1"]
    assert res.by_variable["FLAG"].type_mismatches == 1


def test_diff_tables_missing_key_raises():
    base = DatasetTable(name="T", columns=["A"], rows=[{"A": 1}])
    cand = DatasetTable(name="T", columns=["A"], rows=[{"A": 1}])
    with pytest.raises(DiffEngineError, match="Key column 'USUBJID' not found"):
        diff_tables(base, cand, key_column="USUBJID")


def test_column_profiling_covers_all_types():
    tbl = DatasetTable(
        name="PROF",
        columns=["INTC", "FLTC", "DATEC", "DTMC", "BOOLC", "TXTC", "EMPTYC"],
        rows=[
            {"INTC": 10, "FLTC": 1.5, "DATEC": "2024-01-01", "DTMC": "2024-01-01T08:00:00", "BOOLC": True, "TXTC": "A", "EMPTYC": None},
            {"INTC": 20, "FLTC": 3.5, "DATEC": "2024-06-15", "DTMC": "2024-06-15T12:30:00", "BOOLC": False, "TXTC": "A", "EMPTYC": None},
            {"INTC": None, "FLTC": 2.5, "DATEC": "2024-03-10", "DTMC": None, "BOOLC": True, "TXTC": "B", "EMPTYC": None},
        ],
    )
    profiles = {p.column: p for p in profile_table(tbl)}
    assert profiles["INTC"].inferred_type == "integer" and profiles["INTC"].value_range == [10, 20]
    assert profiles["INTC"].filled == 2 and profiles["INTC"].missing == 1
    assert profiles["FLTC"].inferred_type == "float" and profiles["FLTC"].value_range == [1.5, 3.5]
    assert profiles["DATEC"].inferred_type == "date" and profiles["DATEC"].value_range == ["2024-01-01", "2024-06-15"]
    assert profiles["DTMC"].inferred_type == "datetime"
    assert profiles["BOOLC"].inferred_type == "boolean"
    assert profiles["TXTC"].inferred_type == "text" and profiles["TXTC"].top_values[0] == ["A", 2]
    assert profiles["EMPTYC"].inferred_type == "empty"
    assert profile_column(tbl, "INTC").distinct == 2
