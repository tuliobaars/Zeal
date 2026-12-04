# SPDX-License-Identifier: MIT
"""test-teal-data.R: the app's data object (zeal.appdata: what teal_data
was to the R app): datasets, join keys, reproducible code."""
import pandas as pd
import pytest

from zeal import appdata, pipeline
from zeal.ingest import IngestError

APP = ["ADSL", "ADRS", "ADLB", "ADLBPCA", "ADTTE", "ADQS", "ADAE", "ADAETTE", "ADEX", "ADEG", "ADVS", "ADCM"]


def test_build_data_returns_the_data_object_with_every_dataset(local_options):
    """R: test-teal-data.R › build_data returns teal_data with every dataset"""
    data = appdata.build_data(cache_global=False)
    assert isinstance(data, appdata.ZealData)
    assert set(APP) <= set(data.names())
    assert "ADRS_EFF" not in data.names()  # the Efficacy modules' subset is gone
    cached = pipeline.THE["data_cache"]
    for ds in APP:
        pd.testing.assert_frame_equal(data[ds], cached["datasets"][ds], obj=ds)
    assert isinstance(data.meta["adsl_char_vars"], list)
    assert data.source["source"] == "bundled"


def test_join_keys_every_dataset_is_a_child_of_adsl_incl_the_derived_adlbpca():
    """R: test-teal-data.R › join keys: every dataset is a child of ADSL (incl. the derived ADLBPCA)"""
    jk = appdata.join_keys()
    for ds in APP[1:]:
        assert jk.parents[ds] == "ADSL", ds
    assert set(jk["ADSL", "ADLBPCA"]) == {"STUDYID", "USUBJID"}
    assert "ADRS_EFF" not in jk.names()


def test_primary_keys_of_the_derived_and_subject_level_datasets_are_unique_in_the_data(local_options):
    """R: test-teal-data.R › primary keys of the derived and subject-level datasets are unique in the data"""
    data = appdata.build_data(cache_global=False)
    for ds in ("ADSL", "ADLBPCA"):
        keys = data.join_keys[ds, ds]
        assert keys, ds
        assert not data[ds][keys].duplicated().any(), ds


def test_reproducible_code_safe_package_order_resolved_source_settings(local_options):
    """R: test-teal-data.R › reproducible code: safe package order, resolved source settings"""
    code = appdata.build_data(source="synthetic", synthetic={"N": 30, "seed": 11}).code
    assert "zeal.load_data(" in code
    assert "source='synthetic'" in code
    assert "'seed': 11" in code
    assert "cache_global=False" in code
    # what the code needs comes first: the imports, then the data
    assert code.index("import zeal") < code.index("zeal.load_data(")


def test_the_show_code_output_reproduces_the_apps_data_in_a_fresh_environment(local_options):
    """R: test-teal-data.R › the 'Show R code' output reproduces the app's data in a fresh environment"""
    data = appdata.build_data()
    env = {}
    exec(compile(data.code, "<data code>", "exec"), env)  # noqa: S102
    for ds in APP:
        pd.testing.assert_frame_equal(env[ds], data[ds], obj=ds)


def test_data_errors_surface_with_their_real_message_not_as_a_join_keys_error(local_options, tmp_path):
    """R: test-teal-data.R › data errors surface with their real message (not as a join_keys error)"""
    with pytest.raises(IngestError, match="Parquet folder not found"):
        appdata.build_data(source="parquet", parquet_dir=tmp_path / "no-such-folder")
