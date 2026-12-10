# SPDX-License-Identifier: MIT
"""Tests for pure-stdlib dataset ingestion and serialization."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from diff_workbench.fixtures import generate_synthetic_adsl
from diff_workbench.ingest import (
    IngestError,
    adam_data_files,
    adam_name_from_data_file,
    file_sha256,
    folder_fingerprint,
    ingest_folder,
    read_dataset,
    write_dataset_csv,
    write_dataset_json,
)
from diff_workbench.specs import schema_from_adam_spec


def test_adam_name_from_data_file():
    assert adam_name_from_data_file("adsl.csv") == "ADSL"
    assert adam_name_from_data_file("/tmp/data/adae_adam.json") == "ADAE"
    assert adam_name_from_data_file("ADLBADAM.TSV") == "ADLB"
    assert adam_name_from_data_file("custom_table.csv") == "CUSTOM_TABLE"


def test_csv_roundtrip_and_schema_coercion(tmp_path: Path):
    adsl = generate_synthetic_adsl(n_subjects=8, seed=101)
    csv_path = write_dataset_csv(adsl, tmp_path / "adsl.csv")
    loaded = read_dataset(csv_path, schema=schema_from_adam_spec("ADSL"))

    assert loaded.name == "ADSL"
    assert len(loaded) == 8
    assert loaded.columns == adsl.columns
    assert isinstance(loaded.rows[0]["AGE"], int)
    assert isinstance(loaded.rows[0]["BMIBL"], float)
    assert loaded.rows[2]["TRTSDT"] is None
    assert loaded.labels["USUBJID"] == "Unique Subject Identifier"


def test_tsv_and_whitespace_stripping(tmp_path: Path):
    tsv = tmp_path / "adsl.tsv"
    tsv.write_text("USUBJID\tSEX\tAGE\n  SUBJ-001 \t M \t45\nSUBJ-002\tF\t\n", encoding="utf-8")
    loaded = read_dataset(tsv, strip_whitespace=True)
    assert loaded.rows[0] == {"USUBJID": "SUBJ-001", "SEX": "M", "AGE": "45"}
    assert loaded.rows[1]["AGE"] is None


def test_json_formats_supported(tmp_path: Path):
    # 1. List of records
    p_list = tmp_path / "list.json"
    p_list.write_text(json.dumps([{"USUBJID": "S1", "AGE": 40}, {"USUBJID": "S2", "AGE": 52}]), encoding="utf-8")
    t_list = read_dataset(p_list, name="ADSL")
    assert len(t_list) == 2 and t_list.columns == ["USUBJID", "AGE"]

    # 2. Envelope with row arrays
    p_arr = tmp_path / "rows_arr.json"
    p_arr.write_text(json.dumps({
        "columns": ["USUBJID", "AGE"],
        "rows": [["S1", 40], ["S2", 52]],
        "labels": {"AGE": "Age"},
    }), encoding="utf-8")
    t_arr = read_dataset(p_arr, name="ADSL")
    assert t_arr.rows[1]["AGE"] == 52
    assert t_arr.labels["AGE"] == "Age"

    # 3. Column-oriented dict
    p_col = tmp_path / "cols.json"
    p_col.write_text(json.dumps({"USUBJID": ["S1", "S2"], "AGE": [40, 52]}), encoding="utf-8")
    t_col = read_dataset(p_col, name="ADSL")
    assert t_col.rows[0] == {"USUBJID": "S1", "AGE": 40}

    # 4. Full table roundtrip
    adsl = generate_synthetic_adsl(n_subjects=4, seed=7)
    p_env = write_dataset_json(adsl, tmp_path / "adsl.json")
    t_env = read_dataset(p_env)
    assert len(t_env) == 4 and t_env.name == "ADSL"


def test_ndjson_reading(tmp_path: Path):
    p = tmp_path / "adae.ndjson"
    lines = [
        json.dumps({"USUBJID": "S1", "AESEQ": 1, "AEDECOD": "RASH"}),
        json.dumps({"USUBJID": "S2", "AESEQ": 1, "AEDECOD": "NAUSEA"}),
    ]
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tbl = read_dataset(p)
    assert tbl.name == "ADAE"
    assert len(tbl) == 2
    assert tbl.rows[0]["AEDECOD"] == "RASH"


def test_folder_discovery_and_fingerprint(tmp_path: Path):
    adsl = generate_synthetic_adsl(n_subjects=5, seed=9)
    write_dataset_csv(adsl, tmp_path / "adsl.csv")
    (tmp_path / "notes.csv").write_text("A,B\n1,2\n", encoding="utf-8")

    discovered = adam_data_files(tmp_path)
    assert list(discovered.keys()) == ["ADSL"]

    fp1 = folder_fingerprint(tmp_path)
    assert len(fp1) == 16
    assert len(file_sha256(tmp_path / "adsl.csv")) == 64

    ingested = ingest_folder(tmp_path, schemas={"ADSL": schema_from_adam_spec("ADSL")})
    assert "ADSL" in ingested and len(ingested["ADSL"]) == 5

    # Duplicate dataset name in different formats should raise IngestError
    write_dataset_json(adsl, tmp_path / "adsl_adam.json")
    with pytest.raises(IngestError, match="More than one file"):
        adam_data_files(tmp_path)


def test_ingest_error_cases(tmp_path: Path):
    with pytest.raises(IngestError, match="not found"):
        read_dataset(tmp_path / "missing.csv")

    bad_ext = tmp_path / "adsl.xlsx"
    bad_ext.write_text("dummy", encoding="utf-8")
    with pytest.raises(IngestError, match="Unsupported dataset format"):
        read_dataset(bad_ext)

    bad_json = tmp_path / "bad.json"
    bad_json.write_text(json.dumps({"USUBJID": ["S1", "S2"], "AGE": [40]}), encoding="utf-8")
    with pytest.raises(IngestError, match="unequal column lengths"):
        read_dataset(bad_json)

    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    with pytest.raises(IngestError, match="No ADaM data files"):
        adam_data_files(empty_dir)
