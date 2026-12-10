# SPDX-License-Identifier: MIT
"""Unit tests for the pure-Python Table abstraction."""
from __future__ import annotations

import datetime as dt

import pytest

from zeal_sdtm.table import Table, blank_to_none, column_type, is_missing, schema_key, schema_of, to_float, to_int


def test_table_csv_roundtrip(tmp_path):
    tbl = Table.from_records(
        [
            {"USUBJID": "SUBJ-001", "AGE": 42, "SEX": "M", "NOTE": None},
            {"USUBJID": "SUBJ-002", "AGE": 55, "SEX": "F", "NOTE": "ok"},
        ],
        columns=["USUBJID", "AGE", "SEX", "NOTE"],
        dataset="DM",
    )
    out = tbl.to_csv(tmp_path / "dm.csv")
    reloaded = Table.from_csv(out, dataset="DM")
    assert reloaded.columns == ["USUBJID", "AGE", "SEX", "NOTE"]
    assert reloaded.nrows == 2
    assert reloaded["NOTE"] == [None, "ok"]
    assert reloaded["AGE"] == ["42", "55"]


def test_table_select_drop_filter_sort_dedup():
    tbl = Table.from_records(
        [
            {"ID": "B", "VAL": 2},
            {"ID": "A", "VAL": 3},
            {"ID": "A", "VAL": 1},
        ]
    )
    sorted_tbl = tbl.sort_values(["ID", "VAL"])
    assert sorted_tbl["ID"] == ["A", "A", "B"]
    assert sorted_tbl["VAL"] == [1, 3, 2]
    assert sorted_tbl.duplicated("ID") == [False, True, False]
    assert sorted_tbl.drop_duplicates("ID", keep="first")["VAL"] == [1, 2]
    assert sorted_tbl.drop_duplicates("ID", keep="last")["VAL"] == [3, 2]

    sub = sorted_tbl.filter(lambda r: r["VAL"] >= 2).select(["ID"])
    assert sub.columns == ["ID"]
    assert sub["ID"] == ["A", "B"]
    assert sorted_tbl.drop(["VAL"]).columns == ["ID"]


def test_table_left_join_and_cardinality_checks():
    left = Table.from_records([{"USUBJID": "S1", "A": 1}, {"USUBJID": "S2", "A": 2}])
    right = Table.from_records([{"USUBJID": "S1", "B": "x"}], labels={"B": "Label B"})
    joined = left.left_join(right, on="USUBJID", columns=["B"], validate="one_to_one")
    assert joined["B"] == ["x", None]
    assert joined.labels["B"] == "Label B"

    dup_right = Table.from_records([{"USUBJID": "S1", "B": "x"}, {"USUBJID": "S1", "B": "y"}])
    with pytest.raises(ValueError, match="duplicate key"):
        left.left_join(dup_right, on="USUBJID", validate="one_to_one")


def test_table_schema_and_html_preview():
    tbl = Table.from_records(
        [
            {"INT": 1, "FLT": 1.5, "CHR": "A", "LGL": True, "DT": dt.date(2025, 1, 1), "DTM": dt.datetime(2025, 1, 1, 9, 30)},
            {"INT": 5, "FLT": 2.5, "CHR": "B", "LGL": False, "DT": dt.date(2025, 1, 2), "DTM": dt.datetime(2025, 1, 2, 10, 0)},
        ],
        labels={"INT": "Integer Col"},
    )
    sch = schema_of(tbl)
    by = {c["n"]: c for c in sch}
    assert by["INT"]["t"] == "int" and by["INT"]["r"] == [1, 5] and by["INT"]["l"] == "Integer Col"
    assert by["FLT"]["t"] == "num" and by["FLT"]["r"] == [1.5, 2.5]
    assert by["CHR"]["t"] == "chr" and by["CHR"]["v"] == ["A", "B"]
    assert by["LGL"]["t"] == "lgl" and by["LGL"]["v"] == ["FALSE", "TRUE"]
    assert by["DT"]["t"] == "date"
    assert by["DTM"]["t"] == "dttm"
    assert len(schema_key(sch)) == 32

    html = tbl.to_html_preview(limit=1)
    assert "<table>" in html and "Showing 1 of 2 rows" in html


def test_scalar_coercion_helpers():
    assert is_missing(None) and is_missing("") and is_missing("   ") and is_missing(float("nan"))
    assert not is_missing(0) and not is_missing("A")
    assert blank_to_none("  ") is None and blank_to_none("x") == "x"
    assert to_int("42") == 42 and to_int(42.0) == 42 and to_int("") is None
    assert to_float("3.14") == 3.14 and to_float(None) is None
    with pytest.raises(ValueError):
        to_int("3.5")
    with pytest.raises(ValueError):
        to_int(True)
    with pytest.raises(ValueError):
        to_float(False)
    assert column_type([None, None]) == "chr"
