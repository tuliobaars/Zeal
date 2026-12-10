# SPDX-License-Identifier: MIT
"""Tests for domain models, spreadsheet value parsers, and SQLite persistence."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from protocol_tracker import models, studies
from protocol_tracker.db import SCHEMA_VERSION, TrackerDatabase


class TestSpreadsheetParsers:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("2026-07-15", "2026-07-15"),
            ("2026/7/5", "2026-07-05"),
            ("31/05/2026", "2026-05-31"),
            ("5/31/2026", "2026-05-31"),
            ("31-May-26", "2026-05-31"),
            ("May 31, 2026", "2026-05-31"),
            ("45443", "2024-05-31"),
            (dt.date(2026, 1, 9), "2026-01-09"),
            (dt.datetime(2026, 1, 9, 14, 30), "2026-01-09"),
        ],
    )
    def test_parse_date_valid(self, raw: object, expected: str) -> None:
        assert models.parse_date(raw) == expected

    @pytest.mark.parametrize("raw", [None, "", "   ", "not-a-date", "2026-02-30", True, "99999"])
    def test_parse_date_invalid(self, raw: object) -> None:
        assert models.parse_date(raw) is None

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("42", 42),
            ("1,250", 1250),
            ("1.250,5", 1250.5),
            ("3,14", 3.14),
            ("25%", 0.25),
            (-12.5, -12.5),
        ],
    )
    def test_parse_number_valid(self, raw: object, expected: int | float) -> None:
        assert models.parse_number(raw) == pytest.approx(expected)

    def test_parse_number_invalid(self) -> None:
        assert models.parse_number(True) is None
        assert models.parse_number("") is None
        assert models.parse_number("abc") is None

    def test_parse_bool(self) -> None:
        assert models.parse_bool("YES") is True
        assert models.parse_bool("✓") is True
        assert models.parse_bool("no") is False
        assert models.parse_bool("0") is False
        assert models.parse_bool("maybe") is None

    def test_match_csv_headers_aliases(self) -> None:
        headers = ["Output ID", "Deliverable", "Programmer", "QC", "Due Date", "State"]
        mapping = models.match_csv_headers(headers)
        assert mapping == {
            0: "code",
            1: "title",
            2: "owner",
            3: "qc_level",
            4: "due_date",
            5: "status",
        }

    def test_guess_column_type(self) -> None:
        assert models.guess_column_type(["2026-01-01", "2026-02-15"]) == "date"
        assert models.guess_column_type(["10", "25.5", "1,000"]) == "number"
        assert models.guess_column_type(["yes", "no", "yes"]) == "check"
        assert models.guess_column_type(["High", "Low", "High", "Low", "Medium"]) == "select"
        assert models.guess_column_type([]) == "text"

    def test_normalize_choice_and_identifier(self) -> None:
        assert models.normalize_choice("in progress", models.STATUS_VALUES, "status") == "In progress"
        with pytest.raises(models.ValidationError):
            models.normalize_choice("UnknownStatus", models.STATUS_VALUES, "status")
        assert models.normalize_identifier("ACME-ONC-301", "code") == "ACME-ONC-301"
        with pytest.raises(models.ValidationError):
            models.normalize_identifier("", "code")
        with pytest.raises(models.ValidationError):
            models.normalize_identifier("BAD!CODE$", "code")


class TestSQLitePersistence:
    def test_schema_initialization_and_meta(self, tmp_path: Path) -> None:
        db_file = tmp_path / "state" / "tracker.db"
        with TrackerDatabase(db_file) as database:
            assert database.meta("schema_version") == SCHEMA_VERSION
            assert database.revision() == 0
            assert database.bump_revision() == 1
            database.set_meta("custom_flag", {"enabled": True})

        # Reopen from disk and verify persistence
        with TrackerDatabase(db_file) as reopened:
            assert reopened.revision() == 1
            assert reopened.meta("custom_flag") == {"enabled": True}

    def test_transaction_rollback_and_nested_savepoints(self) -> None:
        with TrackerDatabase(":memory:") as database:
            with pytest.raises(RuntimeError):
                with database.tx():
                    database.set_meta("tx_test", "should_rollback")
                    raise RuntimeError("abort")
            assert database.meta("tx_test") is None

            # Nested transaction rollback preserves outer write
            with database.tx():
                database.set_meta("outer_key", "kept")
                with pytest.raises(ValueError):
                    with database.tx():
                        database.set_meta("inner_key", "rolled_back")
                        raise ValueError("inner abort")
            assert database.meta("outer_key") == "kept"
            assert database.meta("inner_key") is None

    def test_audit_log_recording_and_filtering(self, db: TrackerDatabase) -> None:
        st = studies.register_study(db, study_code="ACME-TST-001", title="Audit Trial", actor="tester@example.com")
        events = db.list_audit(entity_type="study", entity_id=st.id)
        assert len(events) == 1
        assert events[0].actor == "tester@example.com"
        assert events[0].action == "create"
        assert events[0].new_value["study_code"] == "ACME-TST-001"
