# SPDX-License-Identifier: MIT
"""The small rules every derivation leans on."""
import datetime as dt
import math

import pandas as pd
import pytest

from zeal import adam


@pytest.mark.parametrize("s,kw,expect", [
    ("2024-03-05", {}, (dt.datetime(2024, 3, 5), None, "H")),
    ("2024-03-05", {"time": "last"}, (dt.datetime(2024, 3, 5, 23, 59, 59), None, "H")),
    ("2024-03-05T09:30", {}, (dt.datetime(2024, 3, 5, 9, 30), None, None)),
    ("2024-03-05T09:30", {"time": "last"}, (dt.datetime(2024, 3, 5, 9, 30, 59), None, None)),
    ("2024-03-05T09:30:15", {}, (dt.datetime(2024, 3, 5, 9, 30, 15), None, None)),
    ("2024-03", {}, (None, None, None)),
    ("2024-03", {"date_imputation": "first"}, (dt.datetime(2024, 3, 1), "D", "H")),
    ("2024", {"date_imputation": "first"}, (dt.datetime(2024, 1, 1), "M", "H")),
    ("", {}, (None, None, None)),
    (None, {}, (None, None, None)),
    (float("nan"), {}, (None, None, None)),
])
def test_parse_dtc(s, kw, expect):
    assert adam.parse_dtc(s, **kw) == expect


@pytest.mark.parametrize("bad", ["05/03/2024", "2024-3-5", "2024-03-05 09:30", "yesterday"])
def test_parse_dtc_rejects_non_iso(bad):
    with pytest.raises(adam.BlockError):
        adam.parse_dtc(bad)


def test_study_day_has_no_day_zero():
    ref = pd.Series(pd.to_datetime(["2024-01-10"] * 4))
    d = pd.Series(pd.to_datetime(["2024-01-09", "2024-01-10", "2024-01-11", None]))
    assert adam.study_day(d, ref).tolist()[:3] == [-1, 1, 2]
    assert pd.isna(adam.study_day(d, ref).iloc[3])


@pytest.mark.parametrize("x,d,expect", [(2.25, 1, 2.3), (2.35, 1, 2.4), (-2.25, 1, -2.3), (23.25, 1, 23.3),
                                          (0.5, 0, 1.0), (1.5, 0, 2.0), (2.5, 0, 3.0), (23.30324, 1, 23.3)])
def test_round_half_away_from_zero(x, d, expect):
    # Python's round() gives 2.2 for 2.25 (binary) and 2 for 2.5 (banker's): not SAS, not cards
    assert adam.round_half_away(x, d) == expect


def test_age_group_labels():
    assert adam.age_group_labels([45]) == ["<45", ">=45"]
    assert adam.age_group_labels([65, 45]) == ["<45", "45-<65", ">=65"]
    assert adam.age_group_labels([18.5]) == ["<18.5", ">=18.5"]


def test_age_group_boundaries():
    df = pd.DataFrame({"AGE": pd.array([44, 45, 64, 65, None], dtype="Int64")})
    out = adam.derive_age_group(df, cutoffs=[45, 65])
    assert out["AGEGR1"].tolist() == ["<45", "45-<65", "45-<65", ">=65", None]


def test_region_warns_for_unknown_country():
    token, sink = adam.collecting()
    try:
        out = adam.derive_region(pd.DataFrame({"COUNTRY": ["USA", "FRA"]}))
    finally:
        adam.stop_collecting(token)
    assert out["REGION1"].tolist() == ["North America", None]
    assert sink == ["countries without a region: FRA"]
