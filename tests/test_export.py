# SPDX-License-Identifier: MIT
"""Every output, in every format it takes (zeal/export.py, the host's
POST /api/export): a table, a listing, a graph, an ADaM dataset, an ARD;
the canvas's code; the whole canvas as a zip. Each file is what its
extension says (a workbook is a zip with a sheet, a PNG starts as one...),
and what cannot be is refused with a reason."""
import io
import json
import zipfile

import pandas as pd
import pytest

from zeal import export, host, pipelines
from zeal.templates import graph_of

MAGIC = {"xlsx": b"PK", "png": b"\x89PNG", "pdf": b"%PDF", "parquet": b"PAR1", "rtf": b"{\\rtf"}


@pytest.fixture(scope="module")
def z():
    return host.Zeal()


@pytest.fixture(scope="module")
def outputs(z):
    out = {}
    for name, g in (("table", graph_of("AET02")), ("listing", graph_of("AEL02")), ("plot", graph_of("KMG01")),
                    ("ard", graph_of("AET02_ARD")), ("data", pipelines.adsl_graph())):
        st, res = z.run(g)
        out[name] = (g, st, res, res.values[st["result"]] if name != "ard" else None)
    # the ARD: the block that gives it (an ard_* call), not the table built from it
    g, st, res, _ = out["ard"]
    ard_id = next(i for i, v in res.values.items() if type(v).__name__ == "ARD")
    out["ard"] = (g, st, res, res.values[ard_id])
    return out


@pytest.mark.parametrize("name,kind", [("table", "table"), ("listing", "listing"), ("plot", "plot"), ("data", "data"), ("ard", "data")])
def test_every_format_of_every_kind(outputs, name, kind):
    v = outputs[name][3]
    assert export.kind(v) == kind
    fmts = export.formats(v)
    assert fmts == {"table": export.TABLE_FORMATS, "listing": export.TABLE_FORMATS, "plot": export.PLOT_FORMATS,
                    "data": export.DATA_FORMATS}[kind]
    for fmt in fmts:
        b = export.render(v, fmt)
        assert len(b) > 50, fmt
        if fmt in MAGIC:
            assert b.startswith(MAGIC[fmt]), fmt
        if fmt == "json":
            json.loads(b)
        if fmt == "svg":
            assert b"<svg" in b[:400]
        if fmt == "html":
            assert b.startswith(b"<!DOCTYPE html>")
        if fmt == "xlsx":
            df = pd.read_excel(io.BytesIO(b))
            assert len(df) > 0
        if fmt == "parquet":
            assert len(pd.read_parquet(io.BytesIO(b))) == len(export._pandas(v))
        if fmt == "csv" and kind == "data":
            assert len(pd.read_csv(io.BytesIO(b))) == len(export._pandas(v))
    for bad in ("docx", "png" if kind != "plot" else "csv"):
        with pytest.raises(export.ExportError, match="cannot be exported as"):
            export.render(v, bad)


def test_a_table_as_a_grid_and_rtf(outputs):
    v = outputs["table"][3]
    g = export.grid(v)
    assert g["header"] and g["rows"] and g["rows"][0]["cells"]
    rtf = export.rtf(g).decode("latin-1")
    assert rtf.startswith("{\\rtf1") and "\\trowd" in rtf and rtf.rstrip().endswith("}")
    assert export._rtf_escape("é{}\\") == "\\u233?\\{\\}\\\\"
    flat = export._flat(g)
    assert list(flat.columns)[0] == "label" or flat.columns[0]
    with pytest.raises(export.ExportError, match="not a table"):
        export.grid(outputs["plot"][3])


def test_the_hosts_export_and_the_canvas_as_a_zip(z, outputs):
    g, st, res, _ = outputs["table"]
    data, ctype, name = export.export(z, {"graph": g, "format": "txt", "name": "my table!"})
    assert ctype.startswith("text/plain") and name == "my_table.txt" and b"Total number of patients" in data
    for fmt, key in (("py", "code_python"), ("R", "code"), ("sas", "code_sas")):
        data, ctype, name = export.export(z, {"graph": g, "format": fmt})
        assert data.decode() == st[key] and name == f"AET02.{fmt}"
    data, _, name = export.export(z, {"graph": g, "format": "graph"})
    assert json.loads(data) == g and name == "AET02.zeal.json"
    data, ctype, name = export.export(z, {"graph": g, "format": "zip"})
    assert ctype == "application/zip" and name == "AET02.zip"
    zf = zipfile.ZipFile(io.BytesIO(data))
    names = zf.namelist()
    assert {"index.html", "README.txt", "graph.zeal.json", "code.py", "code.R", "code.sas"} <= set(names)
    assert any(n.endswith(".rtf") for n in names) and any(n.endswith(".xlsx") for n in names)
    assert "Exported by Zeal" in zf.read("index.html").decode()
    # a plot's zip: its SVG and PNG
    gp = outputs["plot"][0]
    names = zipfile.ZipFile(io.BytesIO(export.export(z, {"graph": gp, "all": True})[0])).namelist()
    assert any(n.endswith(".png") for n in names) and any(n.endswith(".svg") for n in names)
    with pytest.raises(export.ExportError, match="gives nothing"):
        export.export(z, {"graph": g, "format": "csv", "node": "nope"})
    assert export._safe("") == "output" and export._safe("a b/c") == "a_b_c"
