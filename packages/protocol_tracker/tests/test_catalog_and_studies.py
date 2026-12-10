# SPDX-License-Identifier: MIT
"""Tests for TLG catalog browsing/filtering and study/protocol/milestone management."""
from __future__ import annotations

import pytest

from protocol_tracker import catalog, studies
from protocol_tracker.db import TrackerDatabase
from protocol_tracker.models import ConflictError, NotFoundError, ValidationError


class TestCatalogService:
    def test_bundled_catalog_loaded_and_synced(self, db: TrackerDatabase) -> None:
        facets = catalog.catalog_facets(db)
        assert facets["total"] >= 180
        assert facets["featured"] >= 10
        assert facets["ard_ready"] >= 10
        source_names = {s["name"] for s in facets["source_catalogs"]}
        assert {"TLG Catalog", "Cardinal FDA", "ADaM Pipeline", "SDTM Flow"} <= source_names

    def test_catalog_multi_facet_filtering(self, db: TrackerDatabase) -> None:
        ae_tables = catalog.list_templates(db, topic="Adverse Events", output_type="Table")
        assert len(ae_tables) >= 5
        assert all(t.topic == "Adverse Events" and t.output_type == "Table" for t in ae_tables)

        adae_items = catalog.list_templates(db, dataset="ADAE")
        assert len(adae_items) >= 10
        assert all("ADAE" in t.datasets for t in adae_items)

        ard_items = catalog.list_templates(db, ard_only=True)
        assert len(ard_items) >= 10
        assert all(t.ard_ready for t in ard_items)

        search_hits = catalog.list_templates(db, query="Kaplan")
        assert any(t.id == "KMG01" for t in search_hits)

    def test_get_template_case_insensitive_and_not_found(self, db: TrackerDatabase) -> None:
        tpl = catalog.get_template(db, "aet02")
        assert tpl.id == "AET02"
        assert "ADAE" in tpl.datasets
        with pytest.raises(NotFoundError):
            catalog.get_template(db, "NON_EXISTENT_TEMPLATE_999")

    def test_register_custom_template_and_conflict(self, db: TrackerDatabase) -> None:
        created = catalog.register_template(
            db,
            template_id="CUST_PK01",
            title="Custom Pharmacokinetic Summary",
            output_type="Table",
            topic="Pharmacokinetics",
            datasets=["ADSL", "ADPC"],
            key_variables=["USUBJID", "PARAMCD", "AVAL"],
            ard_ready=True,
            actor="biostat@example.com",
        )
        assert created.id == "CUST_PK01"
        assert created.source_catalog == "Custom"
        assert created.datasets == ["ADPC", "ADSL"]

        with pytest.raises(ConflictError):
            catalog.register_template(db, template_id="CUST_PK01", title="Duplicate")

    def test_recommend_for_area(self, db: TrackerDatabase) -> None:
        onc = catalog.recommend_for_area(db, "Oncology")
        assert len(onc) >= 15
        ids = {t.id for t in onc}
        assert {"ZEAL_ADSL", "ZEAL_ADAE", "DMT01", "AET02", "KMG01"} <= ids

        fallback = catalog.recommend_for_area(db, "Unknown Area")
        assert len(fallback) >= 10


class TestStudyAndMilestoneService:
    def test_all_six_bundled_profiles_instantiate(self, db: TrackerDatabase) -> None:
        profiles = studies.list_profiles()
        assert len(profiles) == 6
        for prof in profiles:
            st = studies.register_from_profile(db, prof["profile_key"], actor="test@example.com")
            assert st.study_code == prof["study_code"]
            assert len(st.arms) >= 2
            assert st.sponsor == "Acme Therapeutics"
        assert len(studies.list_studies(db)) == 6

    def test_study_crud_and_validation(self, db: TrackerDatabase) -> None:
        st = studies.register_study(
            db,
            study_code="ACME-NEW-101",
            title="Protocol Alpha",
            protocol_version="v1.2",
            therapeutic_area="Cardiology",
            phase="Phase 2b",
            target_enrollment=250,
            arms=[
                {"key": "active", "label": "Drug X 50 mg", "short": "Drug X", "ratio": 2, "rank": 1},
                {"key": "pbo", "label": "Placebo", "short": "Placebo", "ratio": 1, "rank": 2},
            ],
        )
        assert st.study_code == "ACME-NEW-101"
        assert len(st.arms) == 2

        by_code = studies.get_study(db, "acme-new-101")
        assert by_code.id == st.id

        updated = studies.update_study(
            db,
            st.id,
            protocol_version="v1.3",
            status="Database Lock",
            target_enrollment=300,
            actor="lead@example.com",
        )
        assert updated.protocol_version == "v1.3"
        assert updated.status == "Database Lock"
        assert updated.target_enrollment == 300

        with pytest.raises(ConflictError):
            studies.register_study(db, study_code="ACME-NEW-101", title="Duplicate Code")

        with pytest.raises(ValidationError):
            studies.register_study(db, study_code="ACME-BAD-1", title="Bad Phase", phase="Phase 99")

        res = studies.delete_study(db, st.id)
        assert res["deleted"] is True
        with pytest.raises(NotFoundError):
            studies.get_study(db, st.id)

    def test_milestone_lifecycle(self, db: TrackerDatabase) -> None:
        st = studies.register_from_profile(db, "oncology")
        ms = studies.add_milestone(
            db,
            st.id,
            code="DBL-01",
            name="Primary Database Lock",
            target_date="31/08/2026",
            description="Lock for primary OS readout",
        )
        assert ms.target_date == "2026-08-31"
        assert ms.code == "DBL-01"

        with pytest.raises(ConflictError):
            studies.add_milestone(db, st.id, code="DBL-01", name="Dup", target_date="2026-09-01")

        with pytest.raises(ValidationError):
            studies.add_milestone(db, st.id, code="DBL-02", name="Bad Date", target_date="not-a-date")

        upd = studies.update_milestone(db, ms.id, status="In progress", target_date="2026-09-15")
        assert upd.status == "In progress"
        assert upd.target_date == "2026-09-15"

        assert len(studies.list_milestones(db, st.id)) == 1
        studies.delete_milestone(db, ms.id)
        assert len(studies.list_milestones(db, st.id)) == 0
