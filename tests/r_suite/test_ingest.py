# SPDX-License-Identifier: MIT
"""test-ingest.R: every data source produces contract-compliant raw data
(zeal.ingest); source selection and settings; parquet folders."""
import logging
import warnings

import pandas as pd
import pytest

from zeal import contract, ingest, options
from zeal.contract import ContractError
from zeal.ingest import IngestError

from .conftest import assert_same, scenario, scenario_error, scenarios


@pytest.mark.parametrize("sc", scenarios())
def test_scenario_builds_without_error(sc):
    """R: test-ingest.R › [%s] scenario builds without error"""
    err = scenario_error(sc)
    assert err is None, str(err)


@pytest.mark.parametrize("sc", scenarios())
def test_raw_data_has_every_contract_dataset_and_column(sc):
    """R: test-ingest.R › [%s] raw data has every contract dataset and column"""
    raw = scenario(sc)["raw"]
    assert set(contract.adam_contract()) <= set(raw)
    assert contract.validate_adam(raw)
    for ds in contract.adam_contract():
        assert isinstance(raw[ds], pd.DataFrame) and len(raw[ds]) > 0, ds


@pytest.mark.parametrize("sc", scenarios())
def test_ingestion_raised_no_contract_or_default_value_warnings(sc):
    """R: test-ingest.R › [%s] ingestion raised no contract or default-value warnings"""
    w = scenario(sc)["warnings"]
    assert [x for x in w if "Subjects without" in x or "default selections" in x] == []


@pytest.mark.parametrize("sc", scenarios())
def test_app_default_selections_exist_in_the_data(sc):
    """R: test-ingest.R › [%s] app default selections exist in the data"""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert contract.check_app_defaults(scenario(sc)["raw"]) == []


def test_unknown_data_source_is_rejected():
    """R: test-ingest.R › unknown data source is rejected"""
    with pytest.raises(IngestError, match="should be one of"):
        ingest.source_config("excel")


def test_synthetic_settings_are_completed_with_defaults_and_validated():
    """R: test-ingest.R › synthetic settings are completed with defaults and validated"""
    s = ingest.synthetic_settings({"N": 50})
    assert s["N"] == 50 and isinstance(s["N"], int)
    assert s["seed"] == 2025
    assert s["args"] == {}
    with pytest.raises(IngestError, match="positive whole number"):
        ingest.synthetic_settings({"N": 0})
    with pytest.raises(IngestError, match="positive whole number"):
        ingest.synthetic_settings({"N": 2.5})
    with pytest.raises(IngestError, match="single number"):
        ingest.synthetic_settings({"seed": "a"})
    with pytest.raises(IngestError, match="Unknown: ADXX"):
        ingest.synthetic_settings({"args": {"ADXX": {}}})


def test_an_na_seed_draws_a_random_seed_once_and_stores_it_for_the_session(caplog):
    """R: test-ingest.R › an NA seed draws a random seed once and stores it for the session"""
    with options.local(synthetic={"N": 10, "seed": None}):
        with caplog.at_level(logging.INFO, logger="zeal.data"):
            s1 = ingest.synthetic_settings(options.get()["synthetic"])
        assert "Random synthetic-data seed" in caplog.text
        assert s1["seed"] is not None
        assert options.get()["synthetic"]["seed"] == s1["seed"]
        s2 = ingest.synthetic_settings(options.get()["synthetic"])
        assert s2["seed"] == s1["seed"]


def test_synthetic_data_honours_n_and_is_reproducible_for_a_given_seed():
    """R: test-ingest.R › synthetic data honours N and is reproducible for a given seed"""
    a = scenario("synthetic_small")["raw"]
    assert len(a["ADSL"]) == 40
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = ingest.ingest_synthetic(ingest.synthetic_settings({"N": 40, "seed": 1}))
    pd.testing.assert_frame_equal(a["ADSL"], b["ADSL"])
    pd.testing.assert_frame_equal(a["ADAE"], b["ADAE"])


def test_different_seeds_give_different_synthetic_data():
    """R: test-ingest.R › different seeds give different synthetic data"""
    a = scenario("synthetic_small")["raw"]["ADSL"]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = ingest.ingest_synthetic(ingest.synthetic_settings({"N": 40, "seed": 2}))["ADSL"]
    assert list(a["AGE"]) != list(b["AGE"])


def test_per_dataset_arguments_reach_the_generator():
    """R: test-ingest.R › per-dataset arguments reach the generator"""
    s = ingest.synthetic_settings({"N": 20, "seed": 3, "args": {"ADAE": {"max_n_aes": 1}}})
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        raw = ingest.ingest_synthetic(s)
    assert raw["ADAE"]["USUBJID"].value_counts().max() <= 1
    with pytest.raises(IngestError, match="unknown"):
        ingest.synthetic_settings({"args": {"ADAE": {"max_aes": 1}}})


def test_dataset_names_are_derived_from_parquet_file_names():
    """R: test-ingest.R › dataset names are derived from parquet file names"""
    assert ingest.adam_name_from_file(["adsl.parquet", "ADAE.parquet", "adlb_adam.parquet", "x/y/adtte.PARQUET", "adam.parquet"]) == \
        ["ADSL", "ADAE", "ADLB", "ADTTE", ""]


def test_only_adam_parquet_files_are_picked_up_from_the_folder(tmp_path):
    """R: test-ingest.R › only ADaM parquet files are picked up from the folder"""
    for f in ["adsl.parquet", "adae_adam.parquet", "notes.txt", "summary.parquet", "adam.parquet", "zeal_adam.pkl"]:
        (tmp_path / f).touch()
    assert set(ingest.adam_parquet_files(tmp_path)) == {"ADSL", "ADAE"}


def test_parquet_folder_problems_give_clear_errors(tmp_path):
    """R: test-ingest.R › parquet folder problems give clear errors"""
    with pytest.raises(IngestError, match="folder not found"):
        ingest.adam_parquet_files(tmp_path / "does-not-exist")
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(IngestError, match="No ADaM parquet files"):
        ingest.adam_parquet_files(empty)
    dup = tmp_path / "dup"
    dup.mkdir()
    (dup / "adsl.parquet").touch()
    (dup / "adsl_adam.parquet").touch()
    with pytest.raises(IngestError, match="More than one parquet file for: ADSL"):
        ingest.adam_parquet_files(dup)


def test_parquet_round_trip_preserves_the_data(tmp_path):
    """R: test-ingest.R › parquet round trip preserves the data"""
    raw = ingest.ingest_bundled()
    ingest.export_adam_parquet(raw, tmp_path)
    with pytest.raises(IngestError, match="already exist"):
        ingest.export_adam_parquet(raw, tmp_path)
    back = ingest.ingest_parquet(tmp_path)
    assert set(back) == set(raw)
    for ds in raw:
        assert back[ds].shape == raw[ds].shape, ds
        assert list(back[ds].columns) == list(raw[ds].columns), ds
        assert_same(raw[ds], back[ds], ds)
        assert back[ds].attrs.get("labels") == {k: v for k, v in (raw[ds].attrs.get("labels") or {}).items() if v}, ds


def test_a_parquet_folder_missing_a_required_dataset_fails_the_contract(tmp_path):
    """R: test-ingest.R › a parquet folder missing a required dataset fails the contract"""
    raw = ingest.ingest_bundled()
    ingest.export_adam_parquet({k: v for k, v in raw.items() if k != "ADVS"}, tmp_path)
    with pytest.raises(ContractError, match="missing datasets: ADVS"):
        ingest.ingest_adam("parquet", parquet_dir=tmp_path)


def test_extra_parquet_datasets_are_reported_and_ignored(tmp_path, caplog):
    """R: test-ingest.R › extra parquet datasets are reported and ignored"""
    raw = ingest.ingest_bundled()
    extra = raw["ADSL"].iloc[:5][["STUDYID", "USUBJID"]].copy()
    ingest.export_adam_parquet(dict(raw, ADXTRA=extra), tmp_path)
    with caplog.at_level(logging.INFO, logger="zeal.data"):
        out = ingest.ingest_adam("parquet", parquet_dir=tmp_path)
    assert "not used by the app: ADXTRA" in caplog.text
    assert "ADXTRA" in out


def test_a_missing_arrow_package_gives_install_instructions():
    """R: test-ingest.R › a missing arrow package gives install instructions"""
    with pytest.raises(IngestError, match="pip install pyarrow"):
        ingest.require_arrow(available=False)
    ingest.require_arrow(available=True)
