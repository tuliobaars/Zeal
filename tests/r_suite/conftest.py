# SPDX-License-Identifier: MIT
"""The R app's test helpers (its tests/testthat helper), in Python.

The data invariants run on several *different* datasets, so they hold
whatever the data are, not just for one snapshot:

    bundled          Zeal's committed study (fixtures/sdtm, its ADaMs)
    synthetic_small  freshly drawn, 40 subjects, seed 1
    synthetic_alt    freshly drawn, 90 subjects, seed 20240
    parquet          the bundled data written to parquet and read back

ZEAL_TEST_SCENARIOS=bundled runs a subset.
"""
from __future__ import annotations

import os
import tempfile
import warnings

import pandas as pd
import pytest

from zeal import contract, ingest, options, pipeline, preprocess

ALL_SCENARIOS = ["bundled", "synthetic_small", "synthetic_alt", "parquet"]


def scenarios() -> list[str]:
    chosen = os.environ.get("ZEAL_TEST_SCENARIOS", ",".join(ALL_SCENARIOS))
    return [s for s in ALL_SCENARIOS if s in [x.strip() for x in chosen.split(",")]]


_CACHE: dict = {}


def build_scenario(name: str) -> dict:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        if name == "bundled":
            raw = ingest.ingest_adam("bundled")
        elif name == "synthetic_small":
            raw = ingest.ingest_adam("synthetic", synthetic={"N": 40, "seed": 1})
        elif name == "synthetic_alt":
            raw = ingest.ingest_adam("synthetic", synthetic={"N": 90, "seed": 20240})
        elif name == "parquet":
            d = tempfile.mkdtemp(prefix="zeal-parquet-")
            ingest.export_adam_parquet(ingest.ingest_bundled(), d)
            raw = ingest.ingest_adam("parquet", parquet_dir=d)
        else:
            raise KeyError(name)
        processed = preprocess.preprocess_adam(raw)
    return {"raw": raw, "processed": processed, "warnings": [str(w.message) for w in caught]}


def scenario(name: str) -> dict:
    """Memoised scenario data; the test is skipped if it cannot be built
    (the "scenario builds" test reports the actual error)."""
    if name not in _CACHE:
        try:
            _CACHE[name] = build_scenario(name)
        except Exception as e:  # noqa: BLE001 - reported by its own test
            _CACHE[name] = e
    res = _CACHE[name]
    if isinstance(res, Exception):
        pytest.skip(f"scenario '{name}' could not be built: {res}")
    return res


def scenario_error(name: str):
    if name not in _CACHE:
        try:
            _CACHE[name] = build_scenario(name)
        except Exception as e:  # noqa: BLE001
            _CACHE[name] = e
    res = _CACHE[name]
    return res if isinstance(res, Exception) else None


def minimal_raw(n: int = 2) -> dict:
    """Minimal raw data that satisfies the contract (tiny, for fast unit tests)."""
    ids = [f"S{i + 1:02d}" for i in range(n)]
    out = {}
    for ds, cols in contract.adam_contract().items():
        df = pd.DataFrame({c: ["x"] * n for c in cols})
        df["STUDYID"] = "STUDY1"
        df["USUBJID"] = ids
        out[ds] = df
    return out


@pytest.fixture
def local_options(tmp_path):
    """Isolated options and caches for a test: a temporary disk cache, a fresh
    memory cache (restored after), nothing copied to the global environment."""
    saved = dict(pipeline.THE)
    pipeline.THE.clear()
    with options.local(cache_dir=str(tmp_path / "cache"), cache_global=False, refresh_cache=False, use_cache=True,
                       data_source="bundled", synthetic={}, parquet_dir="cache", data_dir=None, study=None,
                       color_mode="light", canvas_height=None, app_cache=True, cache_disk=True,
                       upload_dir=str(tmp_path / "uploads"), data_dialog=True):
        yield tmp_path
    pipeline.THE.clear()
    pipeline.THE.update(saved)


def label_of(df: pd.DataFrame, col: str):
    return (df.attrs.get("labels") or {}).get(col)


def norm(df: pd.DataFrame) -> pd.DataFrame:
    """Values only (R's expect_equal(..., ignore_attr = TRUE)): factors as text,
    every missing value as None, numbers as floats, dates as dates."""
    out = pd.DataFrame(index=range(len(df)))
    for c in df.columns:
        s = df[c].reset_index(drop=True)
        if isinstance(s.dtype, pd.CategoricalDtype):
            s = s.astype(object)
        if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
            s = pd.to_numeric(s, errors="coerce").astype(float)
            out[c] = s
            continue
        if pd.api.types.is_datetime64_any_dtype(s):
            out[c] = s.astype("datetime64[ns]")
            continue
        s = s.astype(object)
        out[c] = s.where(s.notna(), None)
    return out


def assert_same(a: pd.DataFrame, b: pd.DataFrame, what=""):
    pd.testing.assert_frame_equal(norm(a), norm(b), check_dtype=False, obj=what or "data")
