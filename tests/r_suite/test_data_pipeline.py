# SPDX-License-Identifier: MIT
"""test-data-pipeline.R: the caches of the data pipeline (zeal.pipeline):
session memory, disk, a fresh build; signatures."""
import logging
import pickle
import time

import pandas as pd
import pytest

from zeal import ingest, options, pipeline

from .conftest import assert_same


def load_quiet(caplog, **kw):
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="zeal.data"):
        res = pipeline.load_data(**kw)
    return res, caplog.text


def same_datasets(a, b):
    assert list(a) == list(b)
    for k in a:
        pd.testing.assert_frame_equal(a[k], b[k], obj=k)


def test_first_load_builds_from_the_source_then_memory_then_disk_cache(local_options, caplog):
    """R: test-data-pipeline.R › first load builds from the source, then memory, then disk cache"""
    cache_dir = options.get()["cache_dir"]
    mem = {}
    first, msg = load_quiet(caplog, memory_env=mem, cache_dir=cache_dir)
    assert "bundled source (fresh" in msg
    assert (local_options / "cache" / "zeal_adam.pkl").exists()
    assert "data_cache" in mem
    second, msg = load_quiet(caplog, memory_env=mem, cache_dir=cache_dir)
    assert "session memory cache" in msg
    same_datasets(second["datasets"], first["datasets"])
    third, msg = load_quiet(caplog, memory_env={}, cache_dir=cache_dir)
    assert "disk cache" in msg
    same_datasets(third["datasets"], first["datasets"])


def test_the_default_memory_cache_lives_in_the_package_not_the_global_environment(local_options, caplog):
    """R: test-data-pipeline.R › the default memory cache lives in the package, not the Global Environment"""
    import __main__
    before = set(vars(__main__))
    load_quiet(caplog)
    assert "data_cache" in pipeline.THE
    assert set(vars(__main__)) - before == set()


def test_result_carries_datasets_metadata_source_settings_and_signature(local_options, caplog):
    """R: test-data-pipeline.R › result carries datasets, metadata, source settings and signature"""
    res, _ = load_quiet(caplog, memory_env={})
    assert set(res) == {"datasets", "meta", "source", "signature", "created"}
    assert res["source"]["source"] == "bundled"
    assert res["signature"] == pipeline.data_signature(ingest.source_config("bundled"))


def test_refresh_true_rebuilds_even_with_a_valid_cache(local_options, caplog):
    """R: test-data-pipeline.R › refresh = TRUE rebuilds even with a valid cache"""
    mem = {}
    load_quiet(caplog, memory_env=mem)
    _, msg = load_quiet(caplog, memory_env=mem, refresh=True)
    assert "fresh" in msg


def test_use_cache_false_neither_reads_nor_writes_caches(local_options, caplog, tmp_path):
    """R: test-data-pipeline.R › use_cache = FALSE neither reads nor writes caches"""
    cache_dir = tmp_path / "other"
    mem = {}
    _, msg = load_quiet(caplog, memory_env=mem, cache_dir=cache_dir, use_cache=False)
    assert "fresh" in msg
    assert not (cache_dir / "zeal_adam.pkl").exists()
    assert "data_cache" not in mem


def test_a_corrupted_cache_file_is_ignored_and_rebuilt(local_options, caplog):
    """R: test-data-pipeline.R › a corrupted cache file is ignored and rebuilt"""
    cache_dir = local_options / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    (cache_dir / "zeal_adam.pkl").write_text("not a pickle file")
    _, msg = load_quiet(caplog, memory_env={}, cache_dir=cache_dir)
    assert "fresh" in msg
    with open(cache_dir / "zeal_adam.pkl", "rb") as f:
        assert isinstance(pickle.load(f), dict)


def test_a_stale_cache_different_signature_is_not_used(local_options, caplog):
    """R: test-data-pipeline.R › a stale cache (different signature) is not used"""
    cache_dir = local_options / "cache"
    mem = {}
    load_quiet(caplog, memory_env=mem, cache_dir=cache_dir)
    stale = dict(mem["data_cache"], signature="old")
    mem["data_cache"] = stale
    mem["data_caches"] = {"old": stale}  # the recent sources are kept by signature: stale too
    with open(cache_dir / "zeal_adam.pkl", "wb") as f:
        pickle.dump(stale, f)
    _, msg = load_quiet(caplog, memory_env=mem, cache_dir=cache_dir)
    assert "fresh" in msg


def test_cache_global_copies_every_dataset_clear_cache_removes_them(local_options, caplog):
    """R: test-data-pipeline.R › cache_global copies every dataset; clear_cache removes them"""
    cache_dir = local_options / "cache"
    mem, glob = {}, {}
    res, msg = load_quiet(caplog, memory_env=mem, global_env=glob, cache_dir=cache_dir, cache_global=True)
    assert "available in the global environment" in msg
    for ds, df in res["datasets"].items():
        assert glob[ds] is df, ds
    pipeline.clear_cache(cache_dir=cache_dir, remove_global_datasets=True, global_env=glob, memory_env=mem)
    assert glob == {} and mem == {}
    assert not (cache_dir / "zeal_adam.pkl").exists()


def test_the_cache_signature_tracks_code_and_data_source_changes():
    """R: test-data-pipeline.R › the cache signature tracks code and data-source changes"""
    bundled = pipeline.data_signature(ingest.source_config("bundled"))
    assert bundled == pipeline.data_signature(ingest.source_config("bundled"))
    s1 = pipeline.data_signature(ingest.source_config("synthetic", {"N": 50, "seed": 1}))
    s2 = pipeline.data_signature(ingest.source_config("synthetic", {"N": 50, "seed": 2}))
    s3 = pipeline.data_signature(ingest.source_config("synthetic", {"N": 60, "seed": 1}))
    assert len({bundled, s1, s2, s3}) == 4
    # a change in the data-producing code gives a different fingerprint
    assert bundled != pipeline.data_signature(ingest.source_config("bundled"), code="changed code")


def test_the_code_fingerprint_covers_the_pipeline_functions_and_is_stable():
    """R: test-data-pipeline.R › the code fingerprint covers the pipeline functions and is stable"""
    assert pipeline.code_fingerprint() == pipeline.code_fingerprint()
    assert isinstance(pipeline.code_fingerprint(), str)


def test_the_parquet_signature_changes_when_a_file_is_added_or_modified(tmp_path):
    """R: test-data-pipeline.R › the parquet signature changes when a file is added or modified"""
    (tmp_path / "adsl.parquet").write_text("a")
    cfg = ingest.source_config("parquet", parquet_dir=tmp_path)
    before = pipeline.data_signature(cfg)
    assert before == pipeline.data_signature(cfg)
    (tmp_path / "adae.parquet").write_text("b")
    added = pipeline.data_signature(cfg)
    assert before != added
    time.sleep(0.01)
    (tmp_path / "adsl.parquet").write_text("longer content")
    modified = pipeline.data_signature(cfg)
    assert added != modified
    # non-ADaM files in the folder do not invalidate the cache
    (tmp_path / "notes.txt").write_text("ignored")
    assert pipeline.data_signature(cfg) == modified


def test_synthetic_source_runs_end_to_end_through_the_pipeline(local_options, caplog):
    """R: test-data-pipeline.R › synthetic source runs end-to-end through the pipeline"""
    res, msg = load_quiet(caplog, source="synthetic", synthetic={"N": 30, "seed": 11}, memory_env={})
    assert "synthetic source" in msg
    assert len(res["datasets"]["ADSL"]) == 30
    assert res["source"]["synthetic"]["seed"] == 11


def test_parquet_source_runs_end_to_end_through_the_pipeline(local_options, caplog, tmp_path):
    """R: test-data-pipeline.R › parquet source runs end-to-end through the pipeline"""
    d = tmp_path / "pq"
    ingest.export_adam_parquet(ingest.ingest_bundled(), d)
    res, msg = load_quiet(caplog, source="parquet", parquet_dir=d, memory_env={})
    assert "parquet source" in msg
    direct, _ = load_quiet(caplog, source="bundled", memory_env={}, use_cache=False)
    for ds in direct["datasets"]:
        assert_same(res["datasets"][ds], direct["datasets"][ds], ds)
