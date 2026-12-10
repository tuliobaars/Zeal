# SPDX-License-Identifier: MIT
"""Tests for pure-stdlib preprocessing, date/study-day helpers, and ADaM derivations."""
from __future__ import annotations

import pytest

from diff_workbench.fixtures import generate_synthetic_adae, generate_synthetic_adsl
from diff_workbench.models import DatasetTable
from diff_workbench.preprocess import (
    aesi_label,
    clean_coded_value,
    derive_adlbpca,
    normalize_table,
    parse_iso_date,
    parse_iso_datetime,
    preprocess_adae,
    preprocess_adaette,
    preprocess_adcm,
    preprocess_adqs,
    preprocess_adsl,
    preprocess_advs,
    preprocess_bundle,
    round_half_away,
    study_day,
)
from diff_workbench.specs import schema_from_adam_spec


def test_clean_coded_and_date_imputation():
    assert clean_coded_value("SEX", " f ") == "F"
    assert clean_coded_value("ARMCD", " arm a ") == "ARM A"
    assert clean_coded_value("AETERM", "  Mild Headache ") == "Mild Headache"
    assert clean_coded_value("SEX", "   ") is None

    assert parse_iso_date("2024-05-28") == ("2024-05-28", None)
    assert parse_iso_date("2024-04", impute="first") == ("2024-04-01", "D")
    assert parse_iso_date("2024-02", impute="last") == ("2024-02-29", "D")  # leap year
    assert parse_iso_date("2024", impute="first") == ("2024-01-01", "M")
    assert parse_iso_date("2024", impute="last") == ("2024-12-31", "M")
    assert parse_iso_date("2024-04", impute=None) == (None, None)

    assert parse_iso_datetime("2024-05-01", end=False) == ("2024-05-01T00:00:00", "H")
    assert parse_iso_datetime("2024-05-01", end=True) == ("2024-05-01T23:59:59", "H")
    assert parse_iso_datetime("2024-05-01T09:30", end=False) == ("2024-05-01T09:30:00", None)


def test_study_day_has_no_day_zero_and_round_half_away():
    assert study_day("2024-05-01", "2024-05-01") == 1
    assert study_day("2024-04-30", "2024-05-01") == -1
    assert study_day("2024-05-02", "2024-05-01") == 2
    assert study_day(None, "2024-05-01") is None

    assert round_half_away(2.25, 1) == 2.3
    assert round_half_away(2.35, 1) == 2.4
    assert round_half_away(None, 1) is None


def test_normalize_table_trims_uppercases_and_coerces_types():
    raw = DatasetTable(
        name="ADSL",
        columns=["USUBJID", "SEX", "AGE", "BMIBL", "TRTSDT"],
        rows=[
            {"USUBJID": " SUBJ-001 ", "SEX": " m ", "AGE": "45", "BMIBL": "24.5", "TRTSDT": "2024-05-01T08:00"},
            {"USUBJID": "SUBJ-002", "SEX": "   ", "AGE": "", "BMIBL": None, "TRTSDT": ""},
        ],
    )
    norm = normalize_table(raw, schema=schema_from_adam_spec("ADSL"))
    assert norm.rows[0] == {
        "USUBJID": "SUBJ-001",
        "SEX": "M",
        "AGE": 45,
        "BMIBL": 24.5,
        "TRTSDT": "2024-05-01",
    }
    assert norm.rows[1]["SEX"] is None
    assert norm.rows[1]["AGE"] is None


def test_preprocess_adsl_derives_agegr1_and_codelists():
    adsl = generate_synthetic_adsl(n_subjects=6, seed=12)
    out = preprocess_adsl(adsl, age_cutoff=50)
    assert out.labels["AGEGR1"] == "Age Group"
    for row in out.rows:
        expected = "<50" if row["AGE"] < 50 else ">=50"
        assert row["AGEGR1"] == expected
    assert "AGEGR1" in out.codelists
    assert "SEX" in out.metadata["adsl_char_vars"]


def test_preprocess_adae_flags_and_aesi_label():
    adsl = generate_synthetic_adsl(n_subjects=6, seed=13)
    adae = generate_synthetic_adae(adsl, seed=13)
    out = preprocess_adae(adae)
    for col in ("TMPFL_SER", "TMPFL_REL", "TMPFL_GR5", "TMP_SMQ01", "TMP_SMQ02", "TMP_CQ01"):
        assert col in out.columns
    assert out.labels["TMPFL_SER"] == "Serious AE"
    assert aesi_label(["Rash Basket", None], ["BROAD", ""]) == "Rash Basket (BROAD)"
    assert aesi_label(["Infections", None], None) == "Infections"
    with pytest.raises(ValueError, match="exactly one"):
        aesi_label(["Basket"], ["BROAD", "NARROW"])


def test_preprocess_advs_adqs_adaette_adcm_and_adlbpca():
    advs = DatasetTable(
        name="ADVS",
        columns=["USUBJID", "AVISIT", "ANRIND", "BNRIND"],
        rows=[
            {"USUBJID": "S1", "AVISIT": "BASELINE", "ANRIND": "HIGH HIGH", "BNRIND": "LOW LOW"},
            {"USUBJID": "S1", "AVISIT": "WEEK 4", "ANRIND": "NORMAL", "BNRIND": "HIGH HIGH"},
        ],
    )
    p_vs = preprocess_advs(advs)
    assert p_vs.rows[0]["ONTRTFL"] == ""
    assert p_vs.rows[1]["ONTRTFL"] == "Y"
    assert p_vs.rows[0]["ANRIND"] == "HIGH"
    assert p_vs.rows[0]["BNRIND"] == "LOW"

    adqs = DatasetTable(
        name="ADQS",
        columns=["USUBJID", "AVISIT", "AVISITN", "ABLFL", "ABLFL2"],
        rows=[
            {"USUBJID": "S1", "AVISIT": "BASELINE", "AVISITN": 0, "ABLFL": "Y", "ABLFL2": "N"},
            {"USUBJID": "S1", "AVISIT": "WEEK 1 DAY 8", "AVISITN": 10, "ABLFL": "N", "ABLFL2": "N"},
            {"USUBJID": "S1", "AVISIT": "WEEK 3 DAY 22", "AVISITN": 30, "ABLFL": "N", "ABLFL2": "N"},
        ],
    )
    p_qs = preprocess_adqs(adqs)
    assert len(p_qs) == 2
    assert [r["AVISITN"] for r in p_qs.rows] == ["1", "2"]

    adaette = DatasetTable(
        name="ADAETTE",
        columns=["USUBJID", "ARM", "ARMCD", "PARAMCD", "AVAL", "CNSR"],
        rows=[
            {"USUBJID": "S1", "ARM": "A", "ARMCD": "ARM A", "PARAMCD": "AEREPTTE", "AVAL": 120.0, "CNSR": 1},
            {"USUBJID": "S1", "ARM": "A", "ARMCD": "ARM A", "PARAMCD": "AETOT1", "AVAL": 3, "CNSR": 0},
        ],
    )
    p_tte = preprocess_adaette(adaette)
    tot = next(r for r in p_tte.rows if r["PARAMCD"] == "AETOT1")
    assert tot["is_event"] is True and tot["n_events"] == 3 and tot["AVAL"] == 120.0

    adcm = DatasetTable(
        name="ADCM",
        columns=["USUBJID", "CMSEQ", "ATC2", "CMDECOD"],
        rows=[{"USUBJID": "S1", "CMSEQ": "4", "ATC2": " ANALGESICS ", "CMDECOD": " ASPIRIN "}],
    )
    p_cm = preprocess_adcm(adcm)
    assert p_cm.rows[0]["CMSEQ"] == 4
    assert p_cm.rows[0]["CMDECOD"] == "ASPIRIN"

    adlb = DatasetTable(
        name="ADLB",
        columns=["USUBJID", "STUDYID", "SEX", "ARMCD", "PARAMCD", "AVISIT", "AVAL"],
        rows=[
            {"USUBJID": "S1", "STUDYID": "ST1", "SEX": "M", "ARMCD": "ARM A", "PARAMCD": "ALT", "AVISIT": "WEEK 4", "AVAL": 22.0},
            {"USUBJID": "S1", "STUDYID": "ST1", "SEX": "M", "ARMCD": "ARM A", "PARAMCD": "HGB", "AVISIT": "WEEK 4", "AVAL": 135.0},
        ],
    )
    wide = derive_adlbpca(adlb)
    assert wide.name == "ADLBPCA"
    assert len(wide) == 1
    assert wide.rows[0]["ALT - WEEK 4"] == 22.0
    assert wide.rows[0]["HGB - WEEK 4"] == 135.0

    bundle = preprocess_bundle({"ADSL": generate_synthetic_adsl(n_subjects=4, seed=2), "ADLB": adlb, "ADVS": advs})
    assert "ADLBPCA" in bundle["datasets"]
    assert "ADSL" in bundle["datasets"]
