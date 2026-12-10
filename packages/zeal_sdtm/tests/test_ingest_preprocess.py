# SPDX-License-Identifier: MIT
"""Tests for clinical data ingestion and ADaM pre-processing."""
from __future__ import annotations

import pytest

from zeal_sdtm import fixtures, ingest, preprocess


def test_source_config_and_synthetic_settings(tmp_path):
    assert ingest.source_config("bundled") == {"source": "bundled"}
    syn = ingest.source_config("synthetic", synthetic={"N": 12, "seed": 42})
    assert syn == {"source": "synthetic", "synthetic": {"N": 12, "seed": 42}}
    assert "synthetic" in ingest.source_fingerprint(syn)

    with pytest.raises(ingest.IngestError, match="one of"):
        ingest.source_config("unknown")
    with pytest.raises(ingest.IngestError, match="needs a folder"):
        ingest.source_config("csv")
    with pytest.raises(ingest.IngestError, match="positive whole number"):
        ingest.synthetic_settings({"N": 0})


def test_ingest_sdtm_modes(tmp_path):
    bundled = ingest.ingest_sdtm("bundled")
    assert {"DM", "AE", "EX", "DS", "VS", "SUPPDM"} <= set(bundled)

    synthetic = ingest.ingest_sdtm("synthetic", synthetic={"N": 10, "seed": 99})
    assert set(synthetic) == {"DM", "AE"}
    assert synthetic["DM"].nrows == 10

    fixtures.write_raw_edc_fixtures(tmp_path / "edc", n_subjects=12, seed=101)
    from_raw = ingest.ingest_sdtm("raw_edc", data_dir=tmp_path / "edc")
    assert from_raw["DM"].nrows == 12
    assert from_raw["AE"].nrows > 0
    assert "raw_edc" in ingest.source_fingerprint(ingest.source_config("raw_edc", data_dir=tmp_path / "edc"))


def test_ingest_adam_and_csv_folder(tmp_path):
    adam_ds = ingest.ingest_adam("bundled")
    assert set(adam_ds) == {"ADSL", "ADAE"}
    assert adam_ds["ADSL"].nrows == 400
    assert adam_ds["ADAE"].nrows == 1024

    adam_ds["ADSL"].to_csv(tmp_path / "adsl.csv")
    adam_ds["ADAE"].to_csv(tmp_path / "adae_adam.csv")
    assert ingest.adam_name_from_file("adae_adam.csv") == "ADAE"
    reloaded = ingest.ingest_adam("csv", data_dir=tmp_path)
    assert reloaded["ADSL"].nrows == 400
    assert reloaded["ADAE"].nrows == 1024


def test_preprocess_adsl_and_adae(run_adsl, run_study):
    res = preprocess.preprocess_adam({"ADSL": run_adsl.result, "ADAE": run_study.result})
    adsl = res["datasets"]["ADSL"]
    adae = res["datasets"]["ADAE"]

    assert "AGEGR1" in adsl and set(adsl["AGEGR1"]) == {"<45", ">=45"}
    assert "SEX" in res["meta"]["adsl_char_vars"]
    assert adsl.labels["AGEGR1"] == "Age Group"

    for col in ("TMPFL_SER", "TMPFL_REL", "TMPFL_GR5", "TMP_SMQ01", "TMP_SMQ02", "TMP_CQ01"):
        assert col in adae
    assert adae.labels["TMPFL_SER"] == "Serious AE"
    assert "BROAD" in adae.labels["TMP_SMQ01"]
    assert preprocess.aesi_label(["Basket A", None], ["NARROW", None]) == "Basket A (NARROW)"
    with pytest.raises(ValueError, match="one value"):
        preprocess.aesi_label(["Basket A", "Basket A"], ["BROAD", "NARROW"])
