# SPDX-License-Identifier: MIT
"""test-contract.R: the app's data contract (zeal.contract)."""
import warnings

import pandas as pd
import pytest

from zeal import contract
from zeal.contract import ContractError, DataWarning

from .conftest import minimal_raw


def test_minimal_contract_compliant_data_passes_validation():
    """R: test-contract.R › minimal contract-compliant data passes validation"""
    assert contract.validate_adam(minimal_raw()) is True


def test_a_missing_dataset_is_reported_by_name():
    """R: test-contract.R › a missing dataset is reported by name"""
    raw = minimal_raw()
    del raw["ADTTE"]
    with pytest.raises(ContractError, match="missing datasets: ADTTE"):
        contract.validate_adam(raw)


def test_missing_columns_are_reported_per_dataset_all_at_once():
    """R: test-contract.R › missing columns are reported per dataset, all at once"""
    raw = minimal_raw()
    raw["ADAE"] = raw["ADAE"].drop(columns=["AESER"])
    raw["ADLB"] = raw["ADLB"].drop(columns=["AVALU"])
    with pytest.raises(ContractError) as e:
        contract.validate_adam(raw)
    assert "ADAE is missing columns: AESER" in str(e.value)
    assert "ADLB is missing columns: AVALU" in str(e.value)


def test_empty_datasets_and_non_data_frames_are_rejected():
    """R: test-contract.R › empty datasets and non-data.frames are rejected"""
    raw = minimal_raw()
    raw["ADCM"] = raw["ADCM"].iloc[0:0]
    raw["ADEG"] = {"a": 1}
    with pytest.raises(ContractError) as e:
        contract.validate_adam(raw)
    assert "ADCM has no rows" in str(e.value)
    assert "ADEG is not a data.frame" in str(e.value)


def test_adsl_must_have_one_row_per_subject():
    """R: test-contract.R › ADSL must have one row per subject"""
    raw = minimal_raw()
    raw["ADSL"] = pd.concat([raw["ADSL"], raw["ADSL"].iloc[[0]]], ignore_index=True)
    with pytest.raises(ContractError, match="duplicated USUBJID"):
        contract.validate_adam(raw)


def test_subjects_missing_from_adsl_give_a_warning_not_an_error():
    """R: test-contract.R › subjects missing from ADSL give a warning, not an error"""
    raw = minimal_raw()
    raw["ADAE"].loc[0, "USUBJID"] = "NOT-IN-ADSL"
    with pytest.warns(DataWarning, match=r"ADAE \(1\)"):
        assert contract.validate_adam(raw)


def test_extra_datasets_and_extra_columns_are_allowed():
    """R: test-contract.R › extra datasets and extra columns are allowed"""
    raw = minimal_raw()
    raw["ADMH"] = pd.DataFrame({"STUDYID": ["STUDY1"], "USUBJID": ["S01"]})
    raw["ADSL"]["EXTRA"] = 1
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert contract.validate_adam(raw)


def test_contract_columns_include_the_join_keys_for_every_dataset():
    """R: test-contract.R › contract columns include the join keys for every dataset"""
    for ds, cols in contract.adam_contract().items():
        assert {"STUDYID", "USUBJID"} <= set(cols), ds


def test_missing_default_selection_values_are_listed_in_one_warning():
    """R: test-contract.R › missing default-selection values are listed in one warning"""
    raw = minimal_raw()
    with pytest.warns(DataWarning, match="default selections") as rec:
        missing = contract.check_app_defaults(raw)
    assert len(rec) == 1
    assert "ADTTE$PARAMCD: OS" in missing
    assert "ADSL$ARMCD: ARM A, ARM B, ARM C" in missing


def test_no_warning_when_all_default_selection_values_are_present():
    """R: test-contract.R › no warning when all default-selection values are present"""
    raw = minimal_raw(3)
    for ds, col, vals in contract.adam_app_defaults():
        df = raw[ds]
        df[col] = [vals[i % len(vals)] for i in range(len(df))]
        if len(vals) > len(df):
            extra = pd.concat([df.iloc[[0]]] * len(vals), ignore_index=True)
            extra[col] = vals
            df = pd.concat([df, extra], ignore_index=True)
        raw[ds] = df
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert contract.check_app_defaults(raw) == []
