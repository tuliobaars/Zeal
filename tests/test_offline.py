# SPDX-License-Identifier: MIT
"""The offline page in Python (zeal/offline.py, Gen 4's R/html_app.R):
its data encoding against what R wrote in Gen 4's built page, its
column contract against Gen 4's JS engine, and a page built and read back."""
import re

import pandas as pd
import pytest

from zeal.paths import WWW
from zeal import offline, r_build


def decode(col):
    if col["t"] == "n":
        return pd.Series(col["v"], dtype="Int64" if col.get("i") else "float64")
    vals = [None if k < 0 else col["l"][k] for k in col["v"]]
    if col["t"] == "f":
        return pd.Series(pd.Categorical(vals, categories=col["l"]))
    return pd.Series(vals, dtype=object)


@pytest.mark.parametrize("ds", ["ADSL", "ADAE", "ADTTE"])
def test_html_column_encodes_as_r_did(ds):
    """R's html_column() output (Gen 4's index.html), decoded and
    encoded again by the Python port: the same JSON, levels in R's order."""
    src = r_build.payload()["sources"][0]
    for name, col in src[ds]["cols"].items():
        again = offline.html_column(decode(col), label=col.get("label"))
        assert again == col, name


def test_the_columns_are_the_engines():
    """The columns the page sends (offline.COLUMNS) are those Gen 4's engine
    reads (its prepare()) and R sent (html_columns())."""
    js = (WWW / "zeal_engine.js").read_text()
    body = js[js.index("function prepare("):js.index("var OUTPUTS")]
    lists = re.findall(r"frame\(src\.(ADSL|ADAE), \[([^\]]*)\]", body)
    for ds, cols in lists:
        used = [c.strip().strip('"') for c in cols.split(",") if c.strip().strip('"') != "USUBJID_"]
        assert set(used) <= set(offline.COLUMNS[ds]), ds
    src = r_build.payload()["sources"][0]
    for ds in ("ADSL", "ADAE", "ADTTE"):
        assert set(src[ds]["cols"]) == set(offline.COLUMNS[ds]), ds


def test_pack_and_read_back(tmp_path):
    obj = {"a": [1, 2.5, None], "b": "é<script>"}
    assert __import__("json").loads(__import__("zlib").decompress(__import__("base64").b64decode(offline.pack(obj)))) == obj
    p = tmp_path / "page.html"
    p.write_text('<script type="application/octet-stream" id="zl-data" data-encoding="deflate-base64">%s</script>' % offline.pack(obj))
    assert offline.read_data(p) == obj


def test_a_page_built_and_read_back(tmp_path):
    p = offline.build(tmp_path / "z.html", ids=["ZEAL_ADSL", "AET02", "KMG01"])
    html = p.read_text()
    assert html.startswith("<!DOCTYPE html>") and "Content-Security-Policy" in html and "{{" not in html
    d = offline.read_data(p)
    a = offline.read_data(p, "assets")
    t = d["canvas"]["templates"]
    assert set(t) == {"ZEAL_ADSL", "AET02", "KMG01"}
    assert all(s["state"] == "ok" for s in t["AET02"]["status"]["nodes"].values())
    assert [c["id"] for c in t["AET02"]["deck"]] == ["r1", "r2", "sas", "python"]
    assert "result <- build_table(lyt, df = adae, alt_counts_df = adsl)" in t["AET02"]["status"]["code"]
    assert '<table class="zeal-rtable">' in d["canvas"]["tlg"]["AET02"]["output"]
    assert "<svg" in d["canvas"]["tlg"]["KMG01"]["output"]
    assert d["sources"][0]["ADSL"]["n"] == 400 and "ADLB" in d["sources"][0]
    assert "canvas-main-app" in a["frame"] and any("ZealStandIn" in j for j in a["js"])
