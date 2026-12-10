# SPDX-License-Identifier: MIT
"""Tests for independent SDTM->ADaM derivations and PROC COMPARE parity checks."""
from __future__ import annotations

import pytest

from diff_workbench.fixtures import bundled_sdtm_dir, generate_diff_scenario
from diff_workbench.parity import (
    derive_qc_adae,
    derive_qc_adsl,
    format_diff_report,
    format_parity_report,
    run_bundle_parity,
    run_parity_check,
)


@pytest.fixture(scope="module")
def sdtm_adsl():
    sdtm = bundled_sdtm_dir()
    assert sdtm is not None, "Bundled fixtures/sdtm directory expected"
    return derive_qc_adsl(sdtm)


def test_derive_qc_adsl_matches_golden_cases(sdtm_adsl):
    assert len(sdtm_adsl) == 400
    assert len(sdtm_adsl.columns) == 54
    by_id = {r["USUBJID"]: r for r in sdtm_adsl.rows}

    # Golden subject checks documented in fixtures/sdtm/manifest.json
    assert by_id["ZEAL-001-101-0001"]["AGE"] == 45
    assert by_id["ZEAL-001-101-0001"]["AGEGR1"] == ">=45"
    assert by_id["ZEAL-001-101-0002"]["AGE"] == 44
    assert by_id["ZEAL-001-101-0002"]["AGEGR1"] == "<45"
    assert by_id["ZEAL-001-101-0003"]["ITTFL"] == "Y"
    assert by_id["ZEAL-001-101-0003"]["SAFFL"] == "N"
    assert by_id["ZEAL-001-101-0003"]["TRTSDTM"] is None
    assert by_id["ZEAL-001-101-0005"]["TRTSTMF"] is None
    assert by_id["ZEAL-001-101-0005"]["TRTETMF"] == "H"
    assert by_id["ZEAL-001-101-0006"]["DTHCAT"] == "ADVERSE EVENT"
    assert by_id["ZEAL-001-101-0007"]["DTHCAT"] == "PROGRESSIVE DISEASE"
    assert by_id["ZEAL-001-101-0008"]["DTHDTF"] == "D"
    assert by_id["ZEAL-001-101-0009"]["HEIGHTBL"] is None
    assert by_id["ZEAL-001-101-0009"]["BMIBL"] is None
    assert by_id["ZEAL-001-101-0011"]["EOSSTT"] == "ONGOING"
    assert by_id["ZEAL-001-101-0012"]["EOSSTT"] == "DISCONTINUED"


def test_derive_qc_adae_from_sdtm(sdtm_adsl):
    sdtm = bundled_sdtm_dir()
    adae = derive_qc_adae(sdtm, sdtm_adsl)
    assert len(adae) == 1024
    assert "RECORD_ID" in adae.columns
    assert "TRTEMFL" in adae.columns
    # Self-parity must pass cleanly
    res = run_parity_check(adae, adae.copy(), key_column="RECORD_ID", validate_contracts=False)
    assert res.verdict == "PASS"
    assert res.diff.total_cell_diffs == 0


def test_parity_self_check_passes_on_400_subjects(sdtm_adsl):
    res = run_parity_check(sdtm_adsl, sdtm_adsl.copy(), key_column="USUBJID")
    assert res.verdict == "PASS", format_diff_report(res.diff)
    assert res.diff.values_compared == 400 * 54


def _mutate_bmi(tbl):
    t = tbl.copy()
    t.rows[5]["BMIBL"] = round(float(t.rows[5]["BMIBL"]) + 0.05, 2)
    return t


def _mutate_time_one_sec(tbl):
    t = tbl.copy()
    t.rows[7]["TRTSDTM"] = t.rows[7]["TRTSDTM"][:-2] + "01"
    return t


def _mutate_drop_dthdtf(tbl):
    t = tbl.copy()
    for r in t.rows:
        r["DTHDTF"] = None
    return t


def _mutate_age_cutoff(tbl):
    t = tbl.copy()
    for r in t.rows:
        if r["AGE"] is not None:
            r["AGEGR1"] = "<45" if r["AGE"] <= 45 else ">=45"
    return t


def _mutate_saffl_bool(tbl):
    t = tbl.copy()
    for r in t.rows:
        r["SAFFL"] = (r["SAFFL"] == "Y")
    return t


def _mutate_study_day_zero(tbl):
    t = tbl.copy()
    for r in t.rows:
        if r["EOSDY"] is not None:
            r["EOSDY"] = r["EOSDY"] - 1
    return t


MUTATIONS = {
    "bmi_off_by_0.05": (_mutate_bmi, {"BMIBL": 1}),
    "time_one_second_late": (_mutate_time_one_sec, {"TRTSDTM": 1}),
    "imputation_flag_lost": (_mutate_drop_dthdtf, {"DTHDTF": 1}),
    "age_cutoff_le_45": (_mutate_age_cutoff, {"AGEGR1": None}),
    "saffl_as_booleans": (_mutate_saffl_bool, {"SAFFL": 400}),
    "study_day_with_zero": (_mutate_study_day_zero, {"EOSDY": None}),
}


@pytest.mark.parametrize("name", list(MUTATIONS))
def test_parity_catches_qc_mutations(sdtm_adsl, name):
    mutate, expect = MUTATIONS[name]
    cand = mutate(sdtm_adsl)
    res = run_parity_check(sdtm_adsl, cand, key_column="USUBJID", validate_contracts=False)
    assert res.verdict == "FAIL"
    bad = {v: s.diff_count for v, s in res.diff.by_variable.items() if s.status != "equal"}
    assert set(bad) == set(expect)
    for var, expected_n in expect.items():
        if expected_n is not None:
            assert bad[var] == expected_n


def test_parity_tolerates_float_noise_and_catches_missing_subject_or_column(sdtm_adsl):
    noisy = sdtm_adsl.copy()
    for r in noisy.rows:
        if r["BMRKR1"] is not None:
            r["BMRKR1"] = float(r["BMRKR1"]) + 1e-12
    res_ok = run_parity_check(sdtm_adsl, noisy, key_column="USUBJID", validate_contracts=False)
    assert res_ok.verdict == "PASS"

    dropped_row = sdtm_adsl.copy()
    first_id = dropped_row.rows.pop(0)["USUBJID"]
    res_miss_row = run_parity_check(sdtm_adsl, dropped_row, key_column="USUBJID", validate_contracts=False)
    assert res_miss_row.verdict == "FAIL"
    assert res_miss_row.diff.removed_keys == [first_id]

    dropped_col = sdtm_adsl.select([c for c in sdtm_adsl.columns if c != "BMIBL"])
    res_miss_col = run_parity_check(sdtm_adsl, dropped_col, key_column="USUBJID", validate_contracts=False)
    assert res_miss_col.diff.by_variable["BMIBL"].status == "missing_in_candidate"


def test_bundle_parity_and_text_report():
    base, cand = generate_diff_scenario(n_subjects=16, seed=77)
    report = run_bundle_parity(
        base,
        cand,
        title="Synthetic Bundle Parity",
        key_columns={"ADSL": "USUBJID", "ADAE": "RECORD_ID"},
    )
    assert report.verdict == "FAIL"
    metrics = report.summary_metrics()
    assert metrics["dataset_count"] == 2
    assert metrics["total_cell_diffs"] > 0

    text = format_parity_report(report)
    assert "Synthetic Bundle Parity" in text
    assert "Parity compare [ADSL]" in text
    assert "Parity compare [ADAE]" in text
