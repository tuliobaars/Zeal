# SPDX-License-Identifier: MIT
"""Tests for deliverable CRUD, status transitions, CSV import/export, and dashboard metrics."""
from __future__ import annotations

import datetime as dt

import pytest

from protocol_tracker import deliverables as D
from protocol_tracker import specs as SP
from protocol_tracker import studies as ST
from protocol_tracker.db import TrackerDatabase
from protocol_tracker.models import ConflictError, NotFoundError, ValidationError


class TestDeliverableLifecycle:
    def test_create_from_template_and_deduplication(self, db: TrackerDatabase) -> None:
        st = ST.register_from_profile(db, "oncology")
        ms = ST.add_milestone(db, st.id, code="CSR-01", name="CSR Lock", target_date="2026-09-01")

        d1 = D.create_from_template(
            db,
            st.id,
            "AET02",
            owner="prog-01@example.com",
            qc_owner="qc-01@example.com",
            milestone=ms.id,
            due_date="2026-08-15",
            auto_spec=True,
        )
        assert d1.code == "AET02"
        assert d1.template_id == "AET02"
        assert d1.milestone_code == "CSR-01"
        assert d1.has_spec is True
        assert SP.get_spec_by_deliverable(db, d1.id) is not None

        # Second instantiation without explicit code auto-deduplicates code
        d2 = D.create_from_template(db, st.id, "AET02", auto_spec=False)
        assert d2.code == "AET02_2"
        assert d2.has_spec is False

        with pytest.raises(ConflictError):
            D.create_deliverable(db, st.id, code="AET02", title="Duplicate Code")

    def test_populate_standard_deliverables_idempotent(self, db: TrackerDatabase) -> None:
        st = ST.register_from_profile(db, "cardiology")
        first = D.populate_standard_deliverables(db, st.id, auto_spec=True)
        assert len(first) >= 15
        second = D.populate_standard_deliverables(db, st.id, auto_spec=True)
        assert second == []

    def test_workflow_status_transitions_and_audit_history(self, db: TrackerDatabase) -> None:
        st = ST.register_from_profile(db, "immunology")
        d = D.create_deliverable(
            db,
            st.id,
            code="T-14.1.1",
            title="Demographics Summary",
            owner="prog-01@example.com",
        )
        assert d.status == "Not started"
        assert d.completed_at is None

        # Invalid jump directly from Not started -> In QC is rejected
        with pytest.raises(ValidationError):
            D.transition_status(db, d.id, "In QC")

        # Valid progression
        d = D.transition_status(db, d.id, "In progress", actor="prog-01@example.com")
        d = D.transition_status(db, d.id, "Ready for QC", actor="prog-01@example.com")
        d = D.transition_status(db, d.id, "In QC", actor="qc-01@example.com")
        d = D.transition_status(db, d.id, "QC issues", actor="qc-01@example.com", note="Footnote mismatch")
        d = D.transition_status(db, d.id, "In progress", actor="prog-01@example.com")
        d = D.transition_status(db, d.id, "Ready for QC", actor="prog-01@example.com")
        d = D.transition_status(db, d.id, "In QC", actor="qc-01@example.com")
        d = D.transition_status(db, d.id, "Done", actor="qc-01@example.com")
        assert d.status == "Done"
        assert d.completed_at is not None

        # Force override works even for non-adjacent transition
        d = D.transition_status(db, d.id, "Blocked", actor="lead@example.com", force=True)
        assert d.status == "Blocked"
        assert d.completed_at is None

        history = D.list_history(db, d.id)
        assert len(history) == 10  # 1 create + 9 transitions
        assert history[0].action == "status_transition"
        assert history[0].new_value == "Blocked"

    def test_update_soft_delete_and_restore(self, db: TrackerDatabase) -> None:
        st = ST.register_from_profile(db, "metabolic")
        d = D.create_deliverable(db, st.id, code="L-16.2.1", title="AE Listing", deliverable_type="Listing")
        upd = D.update_deliverable(
            db,
            d.id,
            title="Adverse Events Data Listing",
            priority="High",
            risk="Medium",
            due_date="15/10/2026",
            owner="prog-02@example.com",
        )
        assert upd.title == "Adverse Events Data Listing"
        assert upd.priority == "High"
        assert upd.due_date == "2026-10-15"

        deleted = D.delete_deliverable(db, d.id)
        assert deleted.deleted is True
        with pytest.raises(NotFoundError):
            D.get_deliverable(db, d.id)

        restored = D.restore_deliverable(db, d.id)
        assert restored.deleted is False
        assert D.get_deliverable(db, d.id).code == "L-16.2.1"

    def test_csv_import_and_export_roundtrip(self, db: TrackerDatabase) -> None:
        st = ST.register_from_profile(db, "neurology")
        ST.add_milestone(db, st.id, code="CSR-01", name="Primary CSR", target_date="2026-10-01")

        tsv = "\n".join(
            [
                "Output ID\tDeliverable\tType\tTemplate\tProgrammer\tPriority\tMilestone\tDue Date\tState",
                "T-14.1.1\tDemographics Table\tTable\tDMT01\tprog-01@example.com\tHigh\tCSR-01\t2026-09-10\tIn progress",
                "F-14.2.1\tSurvival Plot\tGraph\tKMG01\tprog-02@example.com\tMedium\tCSR-01\t15/09/2026\tNot started",
            ]
        )
        res = D.import_csv(db, st.id, tsv, auto_spec=True)
        assert res["created"] == 2
        assert res["updated"] == 0
        assert res["errors"] == []

        # Re-importing with modified status updates existing row rather than duplicating
        csv_update = "Code,Title,Status\nT-14.1.1,Demographics Table (Updated),Done\n"
        res2 = D.import_csv(db, st.id, csv_update)
        assert res2["created"] == 0
        assert res2["updated"] == 1

        exported = D.export_csv_text(db, study_id=st.id)
        assert "T-14.1.1" in exported
        assert "Demographics Table (Updated)" in exported
        assert "F-14.2.1" in exported

    def test_dashboard_metrics_and_lists(self, seeded_db: TrackerDatabase) -> None:
        dash = D.compute_dashboard(seeded_db, today=dt.date(2026, 6, 15))
        assert dash["total"] >= 40
        assert dash["done"] > 0
        assert dash["open"] == dash["total"] - dash["done"]
        assert 0.0 <= dash["percent"] <= 100.0
        assert dash["spec_coverage_pct"] > 50.0
        assert len(dash["by"]["status"]) >= 4
        assert len(dash["workload"]) >= 3
        assert len(dash["progress"]) >= 1
        assert dash["risk_matrix"]["rows"] == ["High", "Medium", "Low"]
        assert dash["risk_matrix"]["cols"] == ["High", "Medium", "Low"]
