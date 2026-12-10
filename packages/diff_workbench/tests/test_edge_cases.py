# SPDX-License-Identifier: MIT
"""Comprehensive v1 edge-case tests for preprocessing, contracts, diffing, ingest, and reporting."""
from __future__ import annotations

import math
from pathlib import Path

import pytest

from diff_workbench.contract import (
    ContractError,
    check_app_defaults,
    validate_schema_definition,
    validate_table,
)
from diff_workbench.diff_engine import diff_tables, profile_column, profile_table
from diff_workbench.ingest import (
    IngestError,
    adam_name_from_data_file,
    folder_fingerprint,
    read_dataset,
    write_dataset_csv,
    write_dataset_json,
)
from diff_workbench.models import ColumnSpec, DatasetSchema, DatasetTable
from diff_workbench.preprocess import (
    aesi_label,
    blank_to_none,
    clean_coded_value,
    days_between,
    factor_levels,
    month_end_iso,
    normalize_table,
    parse_iso_date,
    parse_iso_datetime,
    round_half_away,
    study_day,
)
from diff_workbench.report import build_report_payload, render_html, render_markdown


class TestPreprocessEdgeCases:
    def test_round_half_away_positive_negative_and_zero(self) -> None:
        assert round_half_away(2.5, 0) == 3.0
        assert round_half_away(3.5, 0) == 4.0
        assert round_half_away(-2.5, 0) == -3.0
        assert round_half_away(1.235, 2) == pytest.approx(1.24)
        assert round_half_away(-1.235, 2) == pytest.approx(-1.24)
        assert round_half_away(0.0, 2) == 0.0

    def test_month_end_iso_leap_and_non_leap_years(self) -> None:
        assert month_end_iso(2024, 2) == "2024-02-29"
        assert month_end_iso(2025, 2) == "2025-02-28"
        assert month_end_iso(2025, 4) == "2025-04-30"
        assert month_end_iso(2025, 12) == "2025-12-31"

    def test_iso_date_and_datetime_parsing_variants(self) -> None:
        assert parse_iso_date("2024-05-12") == ("2024-05-12", None)
        assert parse_iso_date("2024-05-12T08:30:00") == ("2024-05-12", None)
        assert parse_iso_date("2024-05", impute="first") == ("2024-05-01", "D")
        assert parse_iso_date("2024-02", impute="last") == ("2024-02-29", "D")
        assert parse_iso_date("2024", impute="last") == ("2024-12-31", "M")
        assert parse_iso_date(None) == (None, None)
        assert parse_iso_datetime("2024-05-12T08:30:45") == ("2024-05-12T08:30:45", None)
        assert parse_iso_datetime("2024-05-12") == ("2024-05-12T00:00:00", "H")
        assert parse_iso_datetime("2024-05-12", end=True) == ("2024-05-12T23:59:59", "H")
        assert parse_iso_datetime("") == (None, None)

    def test_cdisc_study_day_has_no_day_zero(self) -> None:
        assert study_day("2024-05-10", "2024-05-10") == 1
        assert study_day("2024-05-11", "2024-05-10") == 2
        assert study_day("2024-05-09", "2024-05-10") == -1
        assert study_day("2024-05-01", "2024-05-10") == -9
        assert study_day(None, "2024-05-10") is None
        assert study_day("2024-05-10", None) is None
        assert days_between("2024-05-15", "2024-05-10") == 5
        assert days_between("2024-05-10", "2024-05-15") == -5

    def test_blank_cleaning_coded_values_and_factor_levels(self) -> None:
        assert blank_to_none("") is None
        assert blank_to_none(None) is None
        assert blank_to_none(math.nan) is None
        assert blank_to_none("ok") == "ok"
        assert clean_coded_value("SEX", " m ") == "M"
        assert clean_coded_value("COUNTRY", "usa") == "USA"
        assert clean_coded_value("NOTE", "   ") is None
        assert factor_levels(["B", "A", "B", None], explicit_levels=["A", "C"]) == ["A", "C", "B"]
        assert aesi_label(["Rash", "Rash"], ["BROAD"], fallback="AESI") == "Rash (BROAD)"
        assert aesi_label([], [], fallback="Fallback AESI") == "Fallback AESI"

    def test_normalize_table_strips_blanks_and_preserves_shape(self) -> None:
        tbl = DatasetTable(
            name="ADSL",
            columns=["USUBJID", "SEX", "NOTE"],
            rows=[
                {"USUBJID": "S1", "SEX": " f ", "NOTE": "   "},
                {"USUBJID": "S2", "SEX": "", "NOTE": "valid"},
            ],
        )
        norm = normalize_table(tbl)
        assert len(norm.rows) == 2
        assert norm.rows[0]["NOTE"] is None
        assert norm.rows[0]["SEX"] == "F"
        assert norm.rows[1]["SEX"] is None


class TestContractEdgeCases:
    def test_validate_schema_definition_rejects_bad_schema(self) -> None:
        bad_schema = DatasetSchema(
            name="BAD",
            columns=(
                ColumnSpec(name="ID", dtype="unknown_type", required=True),
                ColumnSpec(name="ID", dtype="text", required=False),
            ),
            key_column="MISSING_KEY",
        )
        issues = validate_schema_definition(bad_schema)
        assert len(issues) >= 2

    def test_validate_table_checks_required_nulls_types_allowed_values_and_uniqueness(self) -> None:
        schema = DatasetSchema(
            name="MINI",
            columns=(
                ColumnSpec(name="USUBJID", dtype="text", required=True, nullable=False, unique=True),
                ColumnSpec(name="AGE", dtype="integer", required=True, nullable=True, min_value=18, max_value=99),
                ColumnSpec(name="SEX", dtype="text", required=True, nullable=False, allowed_values=("M", "F")),
            ),
            key_column="USUBJID",
            unique_key=True,
        )
        table = DatasetTable(
            name="MINI",
            columns=["USUBJID", "AGE", "SEX"],
            rows=[
                {"USUBJID": "S1", "AGE": 45, "SEX": "M"},
                {"USUBJID": "S1", "AGE": 120, "SEX": "X"},
                {"USUBJID": None, "AGE": "bad", "SEX": "F"},
            ],
        )
        report = validate_table(table, schema)
        assert report.passed is False
        assert len(report.issues) >= 3

    def test_check_app_defaults_flags_missing_dataset_and_columns(self) -> None:
        adsl = DatasetTable(name="ADSL", columns=["USUBJID", "ARM"], rows=[{"USUBJID": "S1", "ARM": "A"}])
        issues = check_app_defaults(
            {"ADSL": adsl},
            defaults=[("ADSL", "SAFFL", ["Y"]), ("ADAE", "USUBJID", ["S1"])],
        )
        assert len(issues) >= 2


class TestDiffEngineIngestAndReportEdgeCases:
    def test_diff_tables_numeric_tolerances_and_nan_equality(self) -> None:
        base = DatasetTable(
            name="NUM",
            columns=["ID", "VAL", "RATIO"],
            rows=[
                {"ID": "1", "VAL": 100.0, "RATIO": math.nan},
                {"ID": "2", "VAL": 50.0, "RATIO": 0.5},
            ],
        )
        cand = DatasetTable(
            name="NUM",
            columns=["ID", "VAL", "RATIO"],
            rows=[
                {"ID": "1", "VAL": 100.005, "RATIO": math.nan},
                {"ID": "2", "VAL": 50.0001, "RATIO": 0.5},
            ],
        )
        tight = diff_tables(base, cand, key_column="ID", abs_tol=1e-6)
        assert tight.verdict == "FAIL"
        assert tight.by_variable["VAL"].diff_count == 2
        assert tight.by_variable["RATIO"].diff_count == 0

        relaxed = diff_tables(base, cand, key_column="ID", abs_tol=0.01)
        assert relaxed.verdict == "PASS"
        assert relaxed.total_cell_diffs == 0

    def test_diff_tables_empty_datasets_and_profiles(self) -> None:
        empty_a = DatasetTable(name="EMPTY", columns=["USUBJID", "AGE"], rows=[])
        empty_b = DatasetTable(name="EMPTY", columns=["USUBJID", "AGE"], rows=[])
        res = diff_tables(empty_a, empty_b, key_column="USUBJID")
        assert res.verdict == "PASS"
        assert res.matched_rows == 0
        profs = profile_table(empty_a)
        assert len(profs) == 2
        assert profile_column(empty_a, "AGE").inferred_type == "empty"

    def test_ingest_csv_json_roundtrip_and_fingerprint_stability(self, tmp_path: Path) -> None:
        tbl = DatasetTable(
            name="ADSL",
            columns=["USUBJID", "AGE", "SEX", "BMIBL"],
            rows=[
                {"USUBJID": "ZEAL-001-101-0001", "AGE": 45, "SEX": "M", "BMIBL": 24.5},
                {"USUBJID": "ZEAL-001-101-0002", "AGE": 52, "SEX": "F", "BMIBL": None},
            ],
        )
        csv_dir = tmp_path / "csv_dir"
        json_dir = tmp_path / "json_dir"
        csv_dir.mkdir()
        json_dir.mkdir()
        csv_file = csv_dir / "adsl.csv"
        json_file = json_dir / "adsl.json"
        write_dataset_csv(tbl, csv_file)
        write_dataset_json(tbl, json_file)

        reloaded_csv = read_dataset(csv_file)
        reloaded_json = read_dataset(json_file)
        assert len(reloaded_csv.rows) == 2
        assert len(reloaded_json.rows) == 2
        assert reloaded_json.rows[0]["AGE"] == 45
        assert adam_name_from_data_file(csv_file) == "ADSL"

        fp1 = folder_fingerprint(csv_dir)
        fp2 = folder_fingerprint(csv_dir)
        assert fp1 == fp2 and len(fp1) >= 16

        bad_file = tmp_path / "unsupported.xml"
        bad_file.write_text("<xml/>", encoding="utf-8")
        with pytest.raises(IngestError):
            read_dataset(bad_file)

    def test_report_markdown_and_html_escape_special_characters(self) -> None:
        base = DatasetTable(
            name="ADSL",
            columns=["USUBJID", "NOTE"],
            rows=[{"USUBJID": "S1", "NOTE": "<script>alert(1)</script>"}],
        )
        cand = DatasetTable(
            name="ADSL",
            columns=["USUBJID", "NOTE"],
            rows=[{"USUBJID": "S1", "NOTE": "safe value"}],
        )
        diff_res = diff_tables(base, cand, key_column="USUBJID")
        payload = build_report_payload(diff_res, title="Escape <Check>")
        assert payload["title"] == "Escape <Check>"
        md = render_markdown(diff_res, title="Escape <Check>")
        html = render_html(diff_res, title="Escape <Check>")
        assert "ADSL" in md
        assert "<script>alert(1)</script>" not in html
        assert "Escape" in html
