# SPDX-License-Identifier: MIT
"""Tests for deliverable specification linkage, metadata validation, and traceability."""
from __future__ import annotations

from protocol_tracker import deliverables as D
from protocol_tracker import specs as SP
from protocol_tracker import studies as ST
from protocol_tracker.db import TrackerDatabase


class TestSpecificationValidation:
    def test_missing_spec_reports_error_and_zero_score(self, db: TrackerDatabase) -> None:
        st = ST.register_from_profile(db, "oncology")
        d = D.create_deliverable(db, st.id, code="T-01", title="Unlinked Table", template_id="AET02")
        report = SP.validate_spec(db, d.id)
        assert report.valid is False
        assert report.score == 0
        assert report.issues[0].code == "SPEC_MISSING"

    def test_scaffold_from_catalog_produces_valid_high_score_spec(self, db: TrackerDatabase) -> None:
        st = ST.register_from_profile(db, "oncology")
        d = D.create_from_template(db, st.id, "AET02_ARD", auto_spec=True)
        spec = SP.get_spec_by_deliverable(db, d.id)
        assert spec is not None
        assert spec.ard_enabled is True
        assert "ADAE" in spec.datasets
        assert "ADSL" in spec.datasets

        report = SP.validate_spec(db, d.id)
        assert report.valid is True
        assert report.score == 100
        assert report.issues == []

    def test_validation_detects_errors_and_warnings(self, db: TrackerDatabase) -> None:
        st = ST.register_from_profile(db, "cardiology")
        d = D.create_from_template(db, st.id, "AET02_ARD", auto_spec=False)

        SP.upsert_spec(
            db,
            d.id,
            spec_version="0.9",
            title="",
            population="",
            population_filter='(SAFFL == "Y"',  # unbalanced parenthesis
            datasets=["ADSL", "CUSTOM_XYZ"],  # missing ADAE from AET02_ARD + unknown dataset
            key_variables=["USUBJID", "123_BAD_VAR"],  # invalid CDISC variable
            analysis_method="",
            shell_reference="",
            footnotes=[],
            ard_enabled=False,  # mismatch with ARD template
        )

        report = SP.validate_spec(db, d.id)
        codes = {i.code for i in report.issues}
        assert report.valid is False
        assert "TITLE_EMPTY" in codes
        assert "POPULATION_MISSING" in codes
        assert "METHOD_MISSING" in codes
        assert "FILTER_UNBALANCED_PARENS" in codes
        assert "INVALID_VARIABLE_NAME" in codes
        assert "UNKNOWN_CDISC_DATASET" in codes
        assert "CATALOG_DATASET_MISMATCH" in codes
        assert "ARD_FLAG_MISMATCH" in codes
        assert "SHELL_REF_MISSING" in codes
        assert "FOOTNOTES_EMPTY" in codes
        assert 0 <= report.score < 50

    def test_study_spec_validation_and_traceability_matrix(self, seeded_db: TrackerDatabase) -> None:
        st = ST.list_studies(seeded_db)[0]
        summary = SP.validate_study_specs(seeded_db, st.id)
        assert summary["total_deliverables"] >= 10
        assert summary["valid_specs"] >= 10
        assert summary["missing_specs"] >= 1
        assert 50.0 < summary["average_score"] < 100.0

        matrix = SP.traceability_matrix(seeded_db, st.id)
        assert len(matrix) == summary["total_deliverables"]
        linked_rows = [r for r in matrix if r["spec_linked"]]
        assert len(linked_rows) == summary["total_deliverables"] - summary["missing_specs"]
        assert all(r["shell_reference"].startswith("SAP-") for r in linked_rows)

    def test_delete_spec(self, db: TrackerDatabase) -> None:
        st = ST.register_from_profile(db, "oncology")
        d = D.create_from_template(db, st.id, "DMT01", auto_spec=True)
        assert SP.get_spec_by_deliverable(db, d.id) is not None
        res = SP.delete_spec(db, d.id)
        assert res["deleted"] is True
        assert SP.get_spec_by_deliverable(db, d.id) is None
