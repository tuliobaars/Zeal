# SPDX-License-Identifier: MIT
"""The Python {cards} (zeal.tlg.lib.cards) against Gen 4's JS ARD engine
(zeal_engine.js, which Gen 4's own tests compared with R's
{cards}), on R's data: the app's data source in Gen 4's built page
(index.html, encoded by R's html_source()).

The four ARD templates (DMT01_ARD, AET01_ARD, AET02_ARD, DST01_ARD) run in
Python by Zeal's interpreter from their R code; the engine runs in node on
the same source; every statistic must agree (1e-9), and the formatted value
too (cards' round5)."""
import json
import shutil
import subprocess

import numpy as np
import pandas as pd
import pytest

from zeal import r_build
from zeal.paths import WWW
from zeal.tlg import library
from zeal.tlg import run as tlgrun
from zeal.tlg.lib.cards import ARD

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is needed for the JS engine")
ENGINE = WWW / "zeal_engine.js"


def decode(col):
    if col["t"] == "n":
        return pd.Series([np.nan if v is None else v for v in col["v"]], dtype="Int64" if col.get("i") else "float64")
    lev = col["l"]
    vals = [None if k < 0 else lev[k] for k in col["v"]]
    if col["t"] == "f":
        return pd.Series(pd.Categorical(vals, categories=lev))
    return pd.Series(vals, dtype=object)


@pytest.fixture(scope="module")
def r_source():
    """The app's data as R encoded it (Gen 4's index.html), and as data frames."""
    src = r_build.payload()["sources"][0]
    adsl = pd.DataFrame({k: decode(c) for k, c in src["ADSL"]["cols"].items()})
    adsl["USUBJID"] = [f"S{i:04d}" for i in range(len(adsl))] if "USUBJID" not in src["ADSL"]["cols"] else adsl["USUBJID"]
    adae = pd.DataFrame({k: decode(c) for k, c in src["ADAE"]["cols"].items()})
    adae["USUBJID"] = [adsl["USUBJID"].iloc[s] for s in src["ADAE"]["subject"]]
    for c in ("ACTARM", "ARM"):
        if c in adsl and c not in adae:
            adae[c] = [adsl[c].iloc[s] for s in src["ADAE"]["subject"]]
    adsl.attrs["labels"] = {k: c.get("label") for k, c in src["ADSL"]["cols"].items() if c.get("label")}
    return src, {"ADSL": adsl, "ADAE": adae}


def js_ard(tid, src):
    script = f"""
const E = require({json.dumps(str(ENGINE))});
const src = JSON.parse(require("fs").readFileSync(0, "utf8"));
const res = E.ard({json.dumps(tid)}, src, {{}});
process.stdout.write(JSON.stringify(E.flat(res)));
"""
    out = subprocess.run(["node", "-e", script], input=json.dumps(src), capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def _key(r):
    lvl = r.get("variable_level")
    if lvl in ("True", "true"):
        lvl = "TRUE"
    return (r.get("group1") or "", r.get("group1_level") or "", r.get("group2") or "", r.get("group2_level") or "",
            r["variable"], lvl or "", r["stat_name"])


def py_ard(tid, datasets):
    code = library.template(tid)["code"]
    env, _ = tlgrun.run_code(code, datasets)
    ards = [v for k, v in env.items() if isinstance(v, ARD) and k.startswith("ard_")]
    rows = {}
    for a in ards:
        for r in a.to_records():
            rows.setdefault(_key(r), r)
    return rows


@pytest.mark.parametrize("tid", ["DMT01_ARD", "AET01_ARD", "AET02_ARD", "DST01_ARD"])
def test_python_cards_agree_with_the_js_engine_on_rs_data(tid, r_source):
    src, datasets = r_source
    js = js_ard(tid, src)
    py = py_ard(tid, datasets)
    compared, wrong = 0, []
    for r in js:
        if r["context"] in ("attributes",):
            continue
        k = _key(r)
        p = py.get(k)
        if p is None:
            wrong.append(f"missing in Python: {k}")
            continue
        a, b = p["stat"], r["stat"]
        if isinstance(a, bool):
            a = float(a)
        ok = (a is None and b is None) or (a is not None and b is not None and abs(float(a) - float(b)) <= 1e-9 * max(1, abs(float(b))))
        if not ok:
            wrong.append(f"{k}: Python {a} JS {b}")
        elif p["stat_fmt"] != r["stat_fmt"]:
            wrong.append(f"{k}: formatted Python {p['stat_fmt']} JS {r['stat_fmt']}")
        compared += 1
    assert not wrong, wrong[:10]
    assert compared > {"DMT01_ARD": 300, "AET01_ARD": 100, "AET02_ARD": 200, "DST01_ARD": 50}[tid]
