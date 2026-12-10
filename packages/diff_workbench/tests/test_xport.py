# SPDX-License-Identifier: MIT
"""Tests for the pure-stdlib SAS XPORT v5 reader / writer and XPT-based SDTM folder comparison."""
from __future__ import annotations

import datetime as dt
import math
import random
from pathlib import Path

import pytest

from diff_workbench.fixtures import bundled_sdtm_dir
from diff_workbench.ingest import (
    IngestError,
    ingest_any_folder,
    ingest_folder,
    read_dataset,
    write_dataset_xpt,
)
from diff_workbench.models import DatasetTable
from diff_workbench.parity import infer_default_key, run_bundle_parity
from diff_workbench.xport import XportError, float_to_ibm, ibm_to_float, read_xpt, write_xpt


class TestIbmFloats:
    def test_exact_round_trip(self):
        rng = random.Random(7)
        values = [0.0, 1.0, -1.0, 0.1, 1 / 3, 1e-60, -1e60, 123456789.0, 2 ** 52 + 1.0, math.pi]
        values += [rng.uniform(-1e6, 1e6) for _ in range(3000)] + [10 ** rng.uniform(-70, 70) for _ in range(3000)]
        for v in values:
            assert ibm_to_float(float_to_ibm(v)) == v, v

    def test_known_encodings_and_missing_values(self):
        assert float_to_ibm(1.0) == bytes.fromhex("4110000000000000")
        assert float_to_ibm(-118.625) == bytes.fromhex("C276A00000000000")
        assert ibm_to_float(bytes.fromhex("4110000000000000")) == 1.0
        assert float_to_ibm(None)[:1] == b"." and float_to_ibm(math.nan)[:1] == b"."
        for code in (b".", b"_", b"A", b"Z"):
            assert ibm_to_float(code + b"\x00" * 7) is None
        assert ibm_to_float(float_to_ibm(1234.5)[:4]) == pytest.approx(1234.5)  # truncated 4-byte numeric
        with pytest.raises(XportError, match="infinite"):
            float_to_ibm(math.inf)


class TestReadWrite:
    def test_round_trip_with_labels_unicode_missing(self, tmp_path: Path):
        cols = ["USUBJID", "AGE", "BMIBL", "NOTE", "ALLNULL"]
        rows = [{"USUBJID": f"S-{i:03d}", "AGE": 40 + i, "BMIBL": 20 + i / 7, "NOTE": "é" * (i % 3) or None, "ALLNULL": None}
                for i in range(30)]
        rows[4]["AGE"] = None
        path = write_xpt(cols, rows, tmp_path / "adsl.xpt", name="ADSL", label="Subject-Level", labels={"AGE": "Age"})
        assert path.stat().st_size % 80 == 0
        member = read_xpt(path)
        assert (member["name"], member["label"], member["columns"], member["members"]) == (
            "ADSL", "Subject-Level", cols, ["ADSL"])
        assert member["labels"] == {"AGE": "Age"}
        assert len(member["rows"]) == 30
        for got, want in zip(member["rows"], rows):
            assert got["USUBJID"] == want["USUBJID"] and got["NOTE"] == want["NOTE"] and got["ALLNULL"] is None
            assert got["AGE"] == (None if want["AGE"] is None else float(want["AGE"]))
            assert got["BMIBL"] == want["BMIBL"]

    def test_writer_validation_and_reader_errors(self, tmp_path: Path):
        with pytest.raises(XportError, match="1-8 characters"):
            write_xpt(["TOOLONGNAME"], [{"TOOLONGNAME": 1}], tmp_path / "x.xpt")
        with pytest.raises(XportError, match="200 bytes"):
            write_xpt(["T"], [{"T": "x" * 201}], tmp_path / "x.xpt")
        bad = tmp_path / "bad.xpt"
        bad.write_bytes(b"not an xpt file" * 10)
        with pytest.raises(XportError, match="not a SAS XPORT v5"):
            read_xpt(bad)
        v8 = tmp_path / "v8.xpt"
        v8.write_bytes(b"HEADER RECORD*******LIBV8   HEADER RECORD!!!!!!!000000000000000000000000000000  " * 3)
        with pytest.raises(XportError, match="version 8"):
            read_xpt(v8)
        ok = write_xpt(["A"], [{"A": 1}], tmp_path / "ok.xpt", name="OK")
        with pytest.raises(XportError, match="member 'NOPE' not found"):
            read_xpt(ok, member="NOPE")

    def test_independent_writer_pyreadstat_with_dates(self, tmp_path: Path):
        pyreadstat = pytest.importorskip("pyreadstat")
        pd = pytest.importorskip("pandas")
        frame = pd.DataFrame({
            "USUBJID": ["A1", "A2", "A3"],
            "AVAL": [1.5, None, -2e-7],
            "ADT": [dt.date(2024, 1, 5), dt.date(1959, 12, 31), None],
            "ADTM": [dt.datetime(2024, 1, 5, 8, 30, 15), None, dt.datetime(1960, 1, 1)],
            "TXT": ["x", "", "long text"],
        })
        path = tmp_path / "adlb.xpt"
        pyreadstat.write_xport(frame, str(path), file_format_version=5, table_name="ADLB",
                               column_labels={"AVAL": "Analysis Value"},
                               variable_format={"ADT": "DATE9", "ADTM": "DATETIME20"})
        member = read_xpt(path)
        assert member["name"] == "ADLB" and member["labels"]["AVAL"] == "Analysis Value"
        assert member["rows"] == [
            {"USUBJID": "A1", "AVAL": 1.5, "ADT": "2024-01-05", "ADTM": "2024-01-05T08:30:15", "TXT": "x"},
            {"USUBJID": "A2", "AVAL": None, "ADT": "1959-12-31", "ADTM": None, "TXT": None},
            {"USUBJID": "A3", "AVAL": -2e-07, "ADT": None, "ADTM": "1960-01-01T00:00:00", "TXT": "long text"},
        ]
        raw = read_xpt(path, convert_dates=False)
        assert raw["rows"][0]["ADT"] == (dt.date(2024, 1, 5) - dt.date(1960, 1, 1)).days

    def test_independent_readers_accept_our_files(self, tmp_path: Path):
        pyreadstat = pytest.importorskip("pyreadstat")
        pd = pytest.importorskip("pandas")
        rows = [{"USUBJID": f"S{i}", "AVAL": i * 1.25 if i % 4 else None, "FLAG": "Y" if i % 2 else "N"} for i in range(12)]
        path = write_xpt(["USUBJID", "AVAL", "FLAG"], rows, tmp_path / "adx.xpt", name="ADX", labels={"AVAL": "Value"})
        frame, meta = pyreadstat.read_xport(str(path))
        assert meta.table_name == "ADX" and meta.column_names_to_labels["AVAL"] == "Value"
        assert list(frame["USUBJID"]) == [r["USUBJID"] for r in rows]
        assert [None if math.isnan(v) else v for v in frame["AVAL"]] == [r["AVAL"] for r in rows]
        frame2 = pd.read_sas(str(path), format="xport", encoding="utf-8")
        assert list(frame2["FLAG"]) == [r["FLAG"] for r in rows]


class TestIngestAndSdtm:
    def test_ingest_reads_xpt_files_and_folders(self, tmp_path: Path):
        table = DatasetTable(name="ADSL", columns=["USUBJID", "AGE"], rows=[{"USUBJID": "S1", "AGE": 45}],
                             labels={"AGE": "Age"})
        write_dataset_xpt(table, tmp_path / "adam" / "adsl.xpt")
        got = read_dataset(tmp_path / "adam" / "adsl.xpt")
        assert got.name == "ADSL" and got.rows == [{"USUBJID": "S1", "AGE": 45.0}] and got.labels["AGE"] == "Age"
        assert got.metadata["xpt_member"] == "ADSL"
        assert list(ingest_folder(tmp_path / "adam")) == ["ADSL"]
        write_dataset_xpt(DatasetTable(name="DM", columns=["USUBJID"], rows=[{"USUBJID": "S1"}]), tmp_path / "sdtm" / "dm.xpt")
        (tmp_path / "sdtm" / "manifest.json").write_text("{}", encoding="utf-8")
        with pytest.raises(IngestError):
            ingest_folder(tmp_path / "sdtm")
        assert list(ingest_any_folder(tmp_path / "sdtm")) == ["DM"]

    def test_sdtm_xpt_submission_folders_compare_on_sdtm_keys(self, tmp_path: Path):
        sdtm = bundled_sdtm_dir()
        base = {name: tbl for name, tbl in ingest_any_folder(sdtm).items()}
        for name, tbl in base.items():
            write_dataset_xpt(tbl, tmp_path / "v1" / f"{name.lower()}.xpt")
        cand = {name: tbl.copy() for name, tbl in base.items()}
        lb = cand["LB"].rows[10]
        lb["LBSTRESC"] = "999"
        removed = cand["SUPPDM"].rows.pop(3)
        for name, tbl in cand.items():
            write_dataset_xpt(tbl, tmp_path / "v2" / f"{name.lower()}.xpt")

        b_bundle, c_bundle = ingest_any_folder(tmp_path / "v1"), ingest_any_folder(tmp_path / "v2")
        assert set(b_bundle) == {"AE", "DM", "DS", "EX", "LB", "SUPPDM", "VS"}
        assert infer_default_key(b_bundle["LB"], c_bundle["LB"]) == ("USUBJID", "LBSEQ")
        assert infer_default_key(b_bundle["SUPPDM"], c_bundle["SUPPDM"]) == ("USUBJID", "IDVAR", "IDVARVAL", "QNAM")
        assert infer_default_key(b_bundle["DM"], c_bundle["DM"]) == "USUBJID"
        report = run_bundle_parity(b_bundle, c_bundle, validate_contracts=False)
        lb_diff = report.datasets["LB"].diff
        assert [(c.column, c.candidate) for c in lb_diff.cell_diffs] == [("LBSTRESC", "999")]
        supp = report.datasets["SUPPDM"].diff
        assert len(supp.removed_keys) == 1 and removed["QNAM"] in supp.removed_keys[0]
        for name in ("AE", "DM", "DS", "EX", "VS"):
            assert report.datasets[name].verdict == "PASS", name
            assert not report.datasets[name].diff.duplicate_keys_baseline
