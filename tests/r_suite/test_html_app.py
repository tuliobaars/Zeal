# SPDX-License-Identifier: MIT
"""test-html-app.R: Zeal in one HTML file (zeal.offline): its data (the
study and sample studies as sources), the page self-contained, its canvas
and catalog, its JS engine (zeal_engine.js) against Zeal's {cards} and
Kaplan-Meier, its code writer against Python's, its statistics."""
import json
import re
import shutil
import subprocess

import numpy as np
import pandas as pd
import pytest

from zeal import app, ard as Z, offline, studies
from zeal.codegen import common
from zeal.codegen.deck import template_graph
from zeal.paths import WWW
from zeal.r.graph import compile_r
from zeal.tlg import data as tdata
from zeal.tlg import library, stats
from zeal.tlg import run as tlgrun

NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")
CATALOG = {t["id"]: t for t in library.templates()}


@pytest.fixture(scope="module")
def d():
    s = tdata.study()
    return {k: s[k] for k in ("ADSL", "ADAE", "ADTTE")}


def node(script, stdin=None):
    return json.loads(subprocess.run([NODE, "-e", script], input=stdin, capture_output=True, text=True, check=True).stdout)


def test_the_payload_every_sources_columns_coded(d):
    """R: test-html-app.R › the payload: every source's columns, coded; the outputs with their three codes"""
    sources = [offline.html_source(d, "data", "Bundled")] + offline.study_sources(d, ["oncology", "metabolic"])
    assert [x["key"] for x in sources] == ["data", "oncology", "metabolic"]
    assert sources[0]["label"] == "Bundled" and sources[0].get("study") is None
    assert sources[1]["study"]["title"] == "HORIZON-Lung"
    s = sources[0]
    assert s["n"] == len(d["ADSL"])
    assert {"ARM", "ACTARM", "SAFFL", "AGE", "SEX", "EOSSTT", "DCSREAS"} <= set(s["ADSL"]["cols"])
    arm = s["ADSL"]["cols"]["ARM"]
    assert arm["t"] == "f" and arm["l"] == list(d["ADSL"]["ARM"].cat.categories)
    assert [arm["l"][k] for k in arm["v"]] == list(d["ADSL"]["ARM"].astype(str))
    assert s["ADSL"]["cols"]["AGE"]["v"] == [float(a) for a in d["ADSL"]["AGE"]] or s["ADSL"]["cols"]["AGE"]["v"] == list(d["ADSL"]["AGE"])
    ids = list(d["ADSL"]["USUBJID"])
    assert [ids[k] for k in s["ADAE"]["subject"]] == list(d["ADAE"]["USUBJID"])
    x = offline.html_column(pd.Series(["b", None, "a", "b"]))
    assert x["t"] == "c" and x["l"] == ["a", "b"] and x["v"] == [1, -1, 0, 1]
    assert json.dumps(offline.html_column(pd.Series([5.0])))  # one value stays an array
    assert offline.html_column(pd.Series([5.0]))["v"] == [5.0]
    assert offline.html_column(pd.Series([1.234567891, 2.0]), digits=3)["v"] == [1.23, 2.0]
    assert "ADLB" not in sources[1]  # the app's data carry the other datasets, the sample studies do not
    # the outputs written with {cards}: R v1 (tern), R v2.0, SAS (and Python)
    cd = offline.canvas_data(tdata.study(), ["AET02_ARD"], False, None)
    deck = {c["id"]: c["code"] for c in cd["templates"]["AET02_ARD"]["deck"]}
    assert "basic_table(" in deck["r1"] and "ard_stack_hierarchical(" in deck["r2"] and re.search("proc ", deck["sas"], re.I)
    with pytest.raises(ValueError, match="needs ADAE"):
        offline.html_source({"ADSL": d["ADSL"]})
    with pytest.raises(studies.StudyError, match="Unknown sample study"):
        offline.study_sources(d, ["dermatology"])


def test_the_page_is_one_self_contained_file(tmp_path):
    """R: test-html-app.R › the page is one self-contained file: fonts, data, frame, styles and scripts inside, nothing fetched"""
    f = offline.build(tmp_path / "p.html", ids=["AET02", "DMT01", "KMG01"], title="My <study>", studies=["cardiology"])
    html = f.read_text()
    assert "<title>My &lt;study&gt;</title>" in html
    assert "src:url(data:font/woff2;base64," in html and "default-src 'none'" in html and "{{" not in html
    assert not re.search(r'<(script|link|img)[^>]+(src|href)="(https?:)?//', html)
    a = offline.read_data(f, "assets")
    js = "\n".join(a["js"])
    for x in ("root.ZealStandIn", "root.zealHighlight", "window.zealCanvas", "window.ZealOffline"):
        assert x in js, x
    at = lambda x: next(i for i, c in enumerate(a["js"]) if x in c)  # noqa: E731
    assert at("root.ZealStandIn") < at("window.zealCanvas = {") and "window.ZealOffline" in a["js"][-1]  # the stand-in before the canvas, the page last
    assert at("window.Zeal =") < at("window.ZealApp =")  # the shell (views, header) before the app's pages
    for x in ("--zl-accent", ".zl-header", ".bk-app", ".tn-topic-adverse-events"):
        assert x in a["css"], x
    assert "@import" not in a["css"] and not re.search(r"url\((?![\"']?data:)[^)]*\.(woff2?|ttf|otf)", a["css"])
    assert 'class="zl-header"' in a["frame"] and 'data-ns="canvas-main-"' in a["frame"]
    data = offline.read_data(f)
    assert [s["key"] for s in data["sources"]] == ["data", "cardiology"] and data["sources"][1]["study"]["title"] == "CARDIA-HF"
    assert data["modules"] == app.module_tree()
    assert {"PARAMCD", "AVAL", "CNSR"} <= set(data["sources"][0]["ADTTE"]["cols"])


def test_every_module_of_the_menu_has_its_version_in_the_page(tmp_path):
    """R: test-html-app.R › every module of the page has its version: the app's own UI, or the page's"""
    classic = list(app.classic_tlg().values())
    cd = offline.canvas_data(tdata.study(), classic, False, None)
    # the classic analyses: their TLG Catalog outputs, as blocks on the page's canvas
    assert set(classic) <= set(cd["templates"])
    assert {m.label for m in app.leaves(app.modules()) if m.kind != "tlg"} == {"Pipeline board", "Free canvas", "TLG Catalog"}
    js = (WWW / "zeal_standin.js").read_text()
    for x in ("loadTemplate", "zeal-graph", "zeal-status", "zeal-deck"):
        assert x in js or x in (WWW / "zeal_editor.js").read_text(), x


def test_the_pages_canvas_and_tlg_catalog(d):
    """R: test-html-app.R › the page's canvas and TLG Catalog: every template as blocks, what they gave, their code; the result where it could run"""
    ids = ["AET02", "AET02_ARD", "DMT01"]
    cv = offline.canvas_data(tdata.study(), ids, True, None)
    assert list(cv["templates"]) == ids and [c["id"] for c in cv["catalog"]] == ids
    t = cv["templates"]["AET02"]
    assert t["graph"]["template"] == "AET02"
    assert set(t["status"]["nodes"]) == {n["id"] for n in t["graph"]["nodes"]}
    assert t["status"]["code"] == compile_r(t["graph"], registry=common.registry())["code"]
    assert [c["id"] for c in t["deck"]] == ["r1", "r2", "sas", "python"]
    assert all(s["state"] == "ok" for s in t["status"]["nodes"].values())
    assert cv["tlg"]["AET02"]["ok"] and "<table" in cv["tlg"]["AET02"]["output"]
    assert cv["templates"]["AET02_ARD"]["status"]["native"] is True
    st = offline.offline_state({"state": "missing", "error": "Needs the package 'tern'"})
    assert st["state"] == "offline"
    assert offline.offline_state({"state": "error", "error": 'could not find function "basic_table"'})["error"] == \
        "not run in this page (basic_table() needs its package)"
    assert offline.offline_state({"state": "ok", "kind": "data"})["state"] == "ok"


@needs_node
def test_the_pages_canvas_without_python_the_code_of_any_graph_as_python_and_r_write_it():
    """R: test-html-app.R › the page's canvas without R: the code of any graph as R writes it; changed blocks not run"""
    reg = common.registry()
    graphs = [{"graph": template_graph(t), "code": compile_r(template_graph(t), registry=reg)["code"]} for t in CATALOG.values()]
    script = f"""
const O = require({json.dumps(str(WWW / "zeal_standin.js"))});
const G = JSON.parse(require("fs").readFileSync(0, "utf8"));
const norm = (c) => String(c).split("\\n").filter((l) => !/^\\s*#/.test(l)).join("\\n").replace(/\\s+/g, "");
const diff = G.filter((x) => norm(O.compile(x.graph, x.graph.packages)) !== norm(x.code)).map((x) => x.graph.template);
process.stdout.write(JSON.stringify({{n: G.length, different: diff}}));
"""
    res = node(script, json.dumps(graphs))
    assert res["n"] == len(CATALOG) and res["different"] == []


@needs_node
def test_the_pages_engine_computes_the_ards_of_cards_statistic_by_statistic_with_the_filters(d):
    """R: test-html-app.R › the page's engine computes the ARDs of {cards}, statistic by statistic, with the filters"""
    srcs = {"data": d}
    for sid in ("cardiology", "oncology"):
        srcs[sid] = studies.study_apply({"datasets": d, "meta": {}}, sid)["datasets"]
    payload = [offline.html_source(v, k) for k, v in srcs.items()]
    checked = 0
    for src, (key, ds) in zip(payload, srcs.items()):
        a = ds["ADSL"]
        region = a["REGION1"].astype(str).value_counts().index[0]
        arms2 = [x for x in a["ARM"].cat.categories if x in set(a["ARM"].astype(str))][:2]
        scen = {"none": {}, "women": {"sex": ["F"], "age": [30, 60]}, "arms": {"arms": arms2, "region": [region]}}
        for sc, f in scen.items():
            keep = np.ones(len(a), bool)
            if "arms" in f:
                keep &= a["ARM"].astype(str).isin(f["arms"]).to_numpy()
            if "sex" in f:
                keep &= a["SEX"].astype(str).isin(f["sex"]).to_numpy()
            if "region" in f:
                keep &= a["REGION1"].astype(str).isin(f["region"]).to_numpy()
            if "age" in f:
                keep &= (a["AGE"].notna() & a["AGE"].between(*f["age"])).to_numpy()
            sub = {"ADSL": a[keep].reset_index(drop=True), "ADAE": ds["ADAE"][ds["ADAE"]["USUBJID"].isin(a.loc[keep, "USUBJID"])].reset_index(drop=True)}
            for tid in ("DMT01_ARD", "AET02_ARD"):
                r = Z.ard_run(CATALOG[tid]["code"], sub, display=False)
                if r["error"]:
                    continue
                py = Z.ard_flat(r["env"]["ard_result"])
                js = pd.DataFrame(node(f"""
const E = require({json.dumps(str(WWW / "zeal_engine.js"))});
const src = JSON.parse(require("fs").readFileSync(0, "utf8"));
process.stdout.write(JSON.stringify(E.flat(E.ard({json.dumps(tid)}, src, {json.dumps(f)}))));
""", json.dumps(src)))
                gc = [c for c in py.columns if c.startswith("group") and not c.endswith("_level")]
                key = lambda df: df.apply(lambda r_: "|".join(sorted(f"{r_[g]}={r_[g + '_level']}" for g in gc if g in df and r_[g] is not None and r_[g] == r_[g]))  # noqa: E731
                                           + "#" + str(r_["variable"]) + "#" + str(r_["variable_level"]) + "#" + r_["stat_name"], axis=1)
                pv = dict(zip(key(py), py["stat"]))
                jv = dict(zip(key(js), js["stat"]))
                nums = ("#n", "#N", "#p", "#mean", "#sd", "#median", "#min", "#max")
                common_ = [k for k in pv if k in jv and k.endswith(nums) and pv[k] is not None and not (isinstance(pv[k], float) and pv[k] != pv[k])]
                for k in common_:
                    assert jv[k] == pytest.approx(pv[k]), (key, sc, tid, k)
                checked += len(common_)
    assert checked > 2000


@needs_node
def test_the_pages_kaplan_meier_curves_the_numbers_and_medians(d):
    """R: test-html-app.R › the page's Kaplan-Meier curves: the numbers and medians of survival::survfit()"""
    srcs = {"data": d, "oncology": studies.study_apply({"datasets": d, "meta": {}}, "oncology")["datasets"]}
    payload = [offline.html_source(v, k) for k, v in srcs.items()]
    out = node(f"""
const E = require({json.dumps(str(WWW / "zeal_engine.js"))});
const P = JSON.parse(require("fs").readFileSync(0, "utf8"));
const out = [];
for (const s of P) {{ const pc = s.ADTTE.cols.PARAMCD; for (const p of [].concat(pc.l)) {{ const k = E.km(s, {{}}, p, "ARM"); if (k) k.arms.forEach((a) => out.push({{source: s.key, param: p, arm: a.arm, n: a.n, events: a.events, median: a.median}})); }} }}
process.stdout.write(JSON.stringify(out));
""", json.dumps(payload))
    assert len(out) > 5
    for row in out:
        s = srcs[row["source"]]
        tte = s["ADTTE"][s["ADTTE"]["PARAMCD"].astype(str) == row["param"]]
        arm = tte["USUBJID"].map(dict(zip(s["ADSL"]["USUBJID"], s["ADSL"]["ARM"].astype(str))))
        x = tte[(arm == row["arm"]) & tte["AVAL"].notna()]
        assert row["n"] == len(x) and row["events"] == int((x["CNSR"] == 0).sum())
        med = stats.km_quantile(stats.km(x["AVAL"].to_numpy(float), (1 - x["CNSR"]).to_numpy(float)), 0.5)
        med = med[0] if isinstance(med, tuple) else med
        if med is None or med != med:
            assert row["median"] is None
        else:
            assert row["median"] == pytest.approx(med)


def test_the_statistics_zeals_runtime_computes_ols_and_pt_numbers():
    """R: test-html-app.R › the page's statistics (its exploratory modules): lm(), pt() and prcomp()'s numbers"""
    from scipy import stats as sps
    rng = np.random.default_rng(3)
    n = 60
    x = rng.normal(size=n)
    g = rng.choice(["a", "b", "c"], n)
    y = 1 + 2 * x + (g == "b") - 0.5 * (g == "c") + rng.normal(size=n)
    X = np.column_stack([np.ones(n), x, g == "b", g == "c"]).astype(float)
    fit = stats.ols(X, y, ["(Intercept)", "x", "gb", "gc"])
    beta = np.linalg.solve(X.T @ X, X.T @ y)
    resid = y - X @ beta
    sigma = np.sqrt(resid @ resid / (n - 4))
    se = sigma * np.sqrt(np.diag(np.linalg.inv(X.T @ X)))
    assert np.asarray(fit.coef, float) == pytest.approx(beta, rel=1e-8)
    assert np.sqrt(np.diag(fit.vcov)) == pytest.approx(se, rel=1e-8)
    assert fit.sigma == pytest.approx(sigma, rel=1e-10) and fit.df_resid == n - 4
    # pt(): R's values
    _, p1 = tlgrun.run_code("result <- pt(2, 10)", {})
    _, p2 = tlgrun.run_code("result <- pt(-1.3, 4)", {})
    assert tlgrun.as_pandas(p1).to_list()[0] == pytest.approx(sps.t.cdf(2, 10), abs=1e-10) == pytest.approx(0.963306, abs=1e-6)
    assert tlgrun.as_pandas(p2).to_list()[0] == pytest.approx(sps.t.cdf(-1.3, 4), abs=1e-10)


def test_a_row_of_an_ard_read_back_the_shared_files():
    """R: test-html-app.R › the pages drawn in the browser (the app and the page): a row of an ARD read back, the shared files"""
    assert Z.sentence({"group1": "ACTARM", "group1_level": "B: Placebo", "variable": "AEBODSYS", "variable_level": "cl A",
                       "stat_name": "p", "stat": 0.25, "stat_fmt": "25.0"}) == \
        "For ACTARM = B: Placebo, the proportion n / N of AEBODSYS at cl A is 0.25 (shown as 25.0)."
    assert Z.sentence({"variable": "AGE", "variable_level": None, "stat_name": "mean", "stat": 34.5, "stat_fmt": None}) == \
        "For all the patients, the mean of AGE is 34.5 (shown as 34.5)."
    flat = pd.DataFrame({"variable": ["AGE", "SEX"], "stat": [1, 2]})
    assert Z.ard_csv(flat).startswith("variable,stat\nAGE,1\n")
    # the shared files: the engine and the highlighting load in the page and in node alike
    for f in ("zeal_engine.js", "zeal_highlight.js", "zeal_standin.js"):
        assert (WWW / f).exists(), f
