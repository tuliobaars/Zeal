# SPDX-License-Identifier: MIT
"""Every export of a result (zeal/export.py: the Result pane's buttons, Export all, POST /api/export): a table,
a listing, a graph and a dataset, each in each of its formats, read back by what opens it (a CSV reader,
Excel, a zip, an RTF or PDF reader's signature); the code and the canvas; what cannot be exported, said."""
import io
import json
import zipfile

import openpyxl
import pandas as pd
import pytest

from zeal import export, templates
from zeal.host import Zeal


@pytest.fixture(scope="module")
def z():
    return Zeal()


def result(z, tid):
    g = templates.graph_of(tid)
    st, res = z.run(g)
    return g, st, res, res.values[st["result"]]


@pytest.fixture(scope="module")
def outputs(z):
    return {k: result(z, t) for k, t in (("table", "AET02"), ("listing", "AEL02"), ("plot", "KMG01"), ("data", "ZEAL_ADSL"))}


@pytest.mark.parametrize("what", ["table", "listing", "plot", "data"])
def test_each_kind_in_each_of_its_formats(outputs, what):
    g, st, res, v = outputs[what]
    assert export.kind(v) == what
    fmts = export.formats(v)
    assert fmts and set(export.MAIN[what]) <= set(fmts)
    for fmt in fmts:
        data = export.render(v, fmt)
        assert isinstance(data, bytes) and len(data) > 20, fmt
        if fmt == "csv":
            df = pd.read_csv(io.BytesIO(data))
            assert len(df) > 3 and df.shape[1] > 1
        elif fmt == "xlsx":
            wb = openpyxl.load_workbook(io.BytesIO(data))
            assert wb.worksheets[0].max_row > 3
        elif fmt == "json":
            json.loads(data)
        elif fmt == "html":
            assert data.startswith(b"<!DOCTYPE html>") and b"<table" in data or b"<svg" in data
        elif fmt == "rtf":
            assert data.startswith(b"{\\rtf1") and data.rstrip().endswith(b"}")
        elif fmt == "svg":
            assert data.lstrip().startswith((b"<svg", b"<?xml"))
        elif fmt == "png":
            assert data[:8] == b"\x89PNG\r\n\x1a\n"
        elif fmt == "pdf":
            assert data[:5] == b"%PDF-"
        elif fmt == "txt":
            assert b"\n" in data
        elif fmt == "parquet":
            assert data[:4] == b"PAR1"


def test_a_table_keeps_its_words(outputs):
    v = outputs["table"][3]
    g = export.grid(v)
    assert g["header"] and g["rows"] and any("adverse event" in r["label"].lower() for r in g["rows"])
    assert "Total number of patients with at least one adverse event" in export.render(v, "txt").decode()
    csv = pd.read_csv(io.BytesIO(export.render(v, "csv")))
    assert len(set(csv.columns)) == len(csv.columns)  # the header's labels, made unique
    # RTF escapes what Word would read as markup, and non-ASCII characters as \\u
    assert export._rtf_escape("a{b}\\c é") == "a\\{b\\}\\\\c \\u233?"


def test_what_cannot_be_exported(outputs):
    v = outputs["plot"][3]
    with pytest.raises(export.ExportError, match="cannot be exported as xlsx"):
        export.render(v, "xlsx")


def test_the_export_request(z, outputs):
    g = outputs["table"][0]
    data, ctype, name = export.export(z, {"graph": g, "format": "rtf", "name": "my table/1"})
    assert name == "my_table_1.rtf" and ctype == "application/rtf" and data.startswith(b"{\\rtf1")
    for fmt, sig in (("py", b"from zeal"), ("R", b"library("), ("sas", b"")):
        data, ctype, name = export.export(z, {"graph": g, "format": fmt})
        assert name.endswith("." + fmt) and sig in data
    data, ctype, name = export.export(z, {"graph": g, "format": "graph"})
    assert json.loads(data)["nodes"] == g["nodes"] and name.endswith(".zeal.json")
    node = next(n["id"] for n in g["nodes"] if n.get("type") == "dataset")
    data, _, _ = export.export(z, {"graph": g, "format": "csv", "node": node})
    assert len(pd.read_csv(io.BytesIO(data))) > 100  # another block's value: its rows


@pytest.mark.parametrize("what", ["table", "plot"])
def test_export_all_a_zip_of_everything(z, outputs, what):
    g = outputs[what][0]
    data, ctype, name = export.export(z, {"graph": g, "all": True, "name": "x"})
    assert ctype == "application/zip" and name == "x.zip"
    zf = zipfile.ZipFile(io.BytesIO(data))
    names = zf.namelist()
    assert {"index.html", "README.txt", "graph.zeal.json"} <= set(names)
    assert any(n.startswith("code.") for n in names)
    main = export.MAIN[what]
    assert all(any(n.endswith("." + f) for n in names) for f in main)
    readme = zf.read("README.txt").decode()
    assert "not written" not in readme
    assert zf.read("index.html").startswith(b"<!DOCTYPE html>")
