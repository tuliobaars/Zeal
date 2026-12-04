# SPDX-License-Identifier: MIT
"""A study's own ADaM files (zeal.tlg.io): every format, labels kept, the
checks reported; the templates run on what was read."""
import pandas as pd
import pytest

from zeal.tlg import data, io
from zeal.tlg import run as tlgrun
from zeal.tlg import library


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    d = tmp_path_factory.mktemp("adam")
    s = data.study()
    io.write_parquet(s["ADSL"], d / "adsl.parquet")
    ae = s["ADAE"][[c for c in s["ADAE"].columns if len(c) <= 8]].copy()
    ae.attrs = dict(s["ADAE"].attrs)
    io.write_xpt(ae, d / "adae.xpt", "ADAE")
    s["ADTTE"].to_csv(d / "adtte.csv", index=False)
    s["ADRS"].to_json(d / "adrs.json", orient="records", date_format="iso")
    with pd.ExcelWriter(d / "study.xlsx") as w:
        s["ADQS"].head(300).to_excel(w, sheet_name="ADQS", index=False)
        s["ADEX"].head(300).to_excel(w, sheet_name="ADEX", index=False)
    (d / "README.md").write_text("not data")
    return d, s


def test_every_format_is_read_with_its_labels(folder):
    d, s = folder
    res = io.read_adams(d)
    assert sorted(res.datasets) == ["ADAE", "ADEX", "ADQS", "ADRS", "ADSL", "ADTTE"]
    rep = {r["name"]: r for r in res.report}
    assert {r["format"] for r in res.report} == {"parquet", "xpt", "csv", "json", "xlsx"}
    assert rep["ADSL"]["labels"] == len(s["ADSL"].attrs["labels"]) and rep["ADAE"]["labels"] > 40  # parquet, xpt keep labels
    assert res.datasets["ADSL"].attrs["labels"]["AGE"] == "Age"
    assert pd.api.types.is_datetime64_any_dtype(res.datasets["ADSL"]["TRTSDT"])
    assert len(res.datasets["ADTTE"]) == len(s["ADTTE"])
    assert all(r["ok"] for r in res.report)


def test_checks_and_errors(tmp_path):
    (tmp_path / "adsl.csv").write_text("USUBJID,AGE\n1,30\n1,31\n")
    (tmp_path / "adlb.csv").write_text("A,B\n1,2\n")
    (tmp_path / "x.rds").write_bytes(b"\x00")
    res = io.read_files([(p.name, p.read_bytes()) for p in tmp_path.iterdir()])
    rep = {r["file"]: r for r in res.report}
    assert not rep["adsl.csv"]["ok"] and any(c["check"] == "one row per subject" and not c["ok"] for c in rep["adsl.csv"]["checks"])
    assert not rep["adlb.csv"]["ok"] and "not a format" in rep["x.rds"]["error"]
    assert res.datasets == {}
    with pytest.raises(io.ReadError):
        io.read_adams(tmp_path / "nothing")


def test_templates_run_on_the_files(folder):
    d, s = folder
    res = io.read_adams(d)
    _, tbl = tlgrun.run_code(library.template("DMT01")["code"], res.datasets)
    _, ref = tlgrun.run_code(library.template("DMT01")["code"], s)
    assert tlgrun.to_text(tbl) == tlgrun.to_text(ref)
