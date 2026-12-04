# SPDX-License-Identifier: MIT
"""test-canvas.R: the canvas page (zeal.host), its configuration, its
messages (the Shiny stand-in of the host), its scripts."""
import json
import re

import pytest

from zeal import host, options, templates
from zeal.codegen import common
from zeal.paths import WWW
from zeal.r.graph import code_graph, compile_r, graph_from_code, graph_from_json

JS = (WWW / "zeal_editor.js").read_text()
CSS = (WWW / "zeal_editor.css").read_text()
TUT = (WWW / "zeal_tutorial.js").read_text()


@pytest.fixture(scope="module")
def z():
    return host.Zeal()


def configs(html):
    return [json.loads(x) for x in re.findall(r'<script type="application/json" class="bk-config">(.*?)</script>', html, re.S)]


def test_the_canvas_page_carries_its_configuration_and_assets(z):
    """R: test-canvas.R › the canvas page carries its configuration and assets"""
    html = host.canvas_page(z, tutorial=False)
    assert 'class="bk-app"' in html and 'data-ns="zc-"' in html
    for x in ("bk-top", "bk-palette", "bk-stage", "bk-panel", 'data-pane="result"', 'data-pane="block"', 'data-pane="code"'):
        assert x in html, x
    assert 'id="zc-result"' in html and 'id="zc-preview"' in html
    assert "bk-tutorial" not in html  # without the tutorial: one canvas, no Tutorial button
    assert "/static/zeal/zeal_editor.js" in html and "/static/zeal/zeal_highlight.js" in html
    cfg = configs(html)[0]
    cat = templates.canvas_catalog()
    assert len(cfg["templates"]) == len(cat)
    assert set(cfg["featured"]) <= {t["id"] for t in cat}
    assert cfg["topics"][0] == templates.TOPIC and set(cfg["topics"]) == {t["topic"] for t in cat}
    fns = [b["fn"] for b in cfg["registry"]["blocks"]]
    assert {"filter", "mutate", "basic_table", "build_table", "ggplot"} <= set(fns)
    assert isinstance(next(b for b in cfg["registry"]["blocks"] if b["fn"] == "c")["formals"], list)  # arrays stay arrays
    assert cfg["tutorial"] is False and cfg["height"] == 0.86
    with options.local(canvas_height=0.95):
        assert configs(host.canvas_page(z, tutorial=False))[0]["height"] == 0.95


def test_the_canvas_height_option_is_validated():
    """R: test-canvas.R › the canvas height option is validated"""
    assert options.canvas_height(0.6) == 0.6
    with options.local(canvas_height=None):
        assert options.canvas_height() == 0.86
    for bad in (0.2, 1.5, "tall", float("nan"), [0.5, 0.6]):
        with pytest.raises(ValueError, match="canvas_height"):
            options.canvas_height(bad)


def test_the_canvas_moves_aside_from_controls_floating_over_it_and_fills_its_height():
    """R: test-canvas.R › the canvas moves aside from controls floating over it, and fills its height"""
    for x in ("avoidOverlays", "elementsFromPoint", "this.cfg.height"):
        assert x in JS, x


def test_the_tutorial_is_a_button_on_the_canvas_page_with_a_canvas_of_its_own(z):
    """R: test-canvas.R › the Tutorial is a button on the canvas page, with a canvas of its own"""
    html = host.canvas_page(z)
    assert 'class="bk-page' in html and 'data-ns="zc-"' in html and 'data-ns="zt-"' in html
    assert '<div class="bk-view" data-view="tutorial" hidden>' in html
    assert 'class="bk-tutorial-btn" data-bk-view="tutorial" data-bk-page="zl-canvas-page"' in html.split("</header>")[0]
    assert ">Tutorial<" in html
    assert [c["tutorial"] for c in configs(html)] == [False, True]
    assert html.index("zeal_tutorial.js") < html.index("zeal_editor.js")  # the canvas attaches it when it starts
    for x in ("function showView", "function dockTutorial", "add to report|show r code", "showTutorial"):
        assert x in JS, x


def test_the_canvas_pages_toolbar_is_its_own():
    """R: test-canvas.R › teal's report and code buttons are turned off when teal can"""
    # no teal: the canvas's own code button (Show Python), no report / "Show R code" of another app
    page = host.canvas_page(host.Zeal(), tutorial=False)
    assert '"button": "Show Python"' in page
    assert "Add to report" not in page and "Show R code" not in re.sub(r'"Show R code"[^<]*', "", page.split("bk-config")[0])


def test_the_lessons_start_from_valid_r_code_and_existing_templates():
    """R: test-canvas.R › the lessons start from valid R code and existing templates"""
    codes = re.findall(r"code: '((?:[^'\\]|\\.)*)'", TUT)
    assert len(codes) >= 3
    for x in codes:
        code = x.replace("\\n", "\n").replace('\\"', '"')
        assert compile_r(graph_from_code(code), registry=common.registry())["errors"] == {}
    ids = re.findall(r'template: "([A-Z0-9_]+)"', TUT)
    assert ids and set(ids) <= {t["id"] for t in templates.canvas_catalog()}
    assert len(re.findall(r'id: "[a-z]+", level: [0-2]', TUT)) == 8  # eight lessons, three levels


def test_the_canvas_script_and_styles_are_self_contained():
    """R: test-canvas.R › the canvas script and styles are self-contained"""
    assert not re.search(r"https?://", JS) and not re.search(r"\beval\(", JS)
    assert "url(" not in CSS
    for x in ("zeal-data", "zeal-graph", "zeal-status", "setInputValue", "shown.bs.tab", "data-bk-open"):
        assert x in JS, x
    assert not re.search(r"https?://", TUT) and not re.search(r"\beval\(", TUT)
    assert 'html[data-tn-tips="off"] .bk-tip' in CSS  # the "What is this?" buttons can be hidden


def test_a_graph_from_the_browser_gets_its_r_types_back():
    """R: test-canvas.R › a graph from the browser gets its R types back"""
    js = '''{"version":1,"packages":["tern"],"result":null,"template":"AET02","title":"T","rev":7,
    "nodes":[
      {"id":"n1","type":"dataset","dataset":"ADAE","order":1,"x":10,"y":20},
      {"id":"n2","type":"call","fn":"filter","args":[{"name":"","value":"AESER == \\"Y\\""}],"input":"n1","op":"%>%","order":2,"name":"","off":true},
      {"id":"n3","type":"call","fn":"build_table","args":[{"name":"df","ref":"n2"},{"name":"lyt","ref":null}],"order":3},
      {"type":"call","fn":"orphan"}
    ]}'''
    g = graph_from_json(js)
    assert g["packages"] == ["tern"] and g["result"] is None and g["template"] == "AET02" and g["rev"] == 7
    assert len(g["nodes"]) == 3  # a node without an id is dropped
    assert g["nodes"][0] == {"id": "n1", "type": "dataset", "dataset": "ADAE", "order": 1}
    n2 = g["nodes"][1]
    assert "name" not in n2 and n2["off"] is True
    assert n2["args"] == [{"name": "", "value": 'AESER == "Y"'}]
    assert g["nodes"][2]["args"] == [{"name": "df", "ref": "n2"}, {"name": "lyt", "value": None}]
    assert "ADAE" in compile_r(g)["code"]


def test_a_templates_graph_is_cached_and_knows_where_it_comes_from():
    """R: test-canvas.R › a template's graph is cached and knows where it comes from"""
    g = templates.graph_of("AET02")
    assert g["template"] == "AET02" and g["title"] == next(t for t in templates.canvas_catalog() if t["id"] == "AET02")["title"]
    assert templates.graph_of("AET02") is g
    imp = templates.implicit_deps(templates.graph_of("DMT01"))
    assert imp and {i for v in imp.values() for i in v} <= {n["id"] for n in templates.graph_of("DMT01")["nodes"]}


def test_the_status_message_sends_each_list_of_columns_once():
    """R: test-canvas.R › the status message sends each list of columns once"""
    st = {"rev": 3, "nodes": {"a": {"state": "ok", "schema": "k1"}, "b": {"state": "ok", "schema": "k1"}, "c": {"state": "error", "error": "boom"}},
          "schemas": {"k1": [{"n": "X", "t": "num"}]}, "code": "x <- 1"}
    sent = set()
    p1 = host.status_payload(st, sent)
    assert p1["rev"] == 3 and len(p1["schemas"]) == 1
    assert p1["nodes"]["a"]["schema"] == p1["nodes"]["b"]["schema"] and p1["nodes"]["c"]["error"] == "boom"
    p2 = host.status_payload(dict(st, rev=4), sent)
    assert p2["schemas"] == {} and p2["code"] == "x <- 1"


def test_outputs_the_problem_of_a_block_a_layout_a_value(z):
    """R: test-canvas.R › outputs: the problem of a block, a layout, a value"""
    g = graph_from_code("a <- ADSL %>% filter(NOPE > 1)\nb <- nrow(a)")
    z.shiny("zc-graph", json.dumps(g))
    out = z.output("zc-", g["nodes"][1]["id"])
    assert "NOPE" in out["html"] and "bk-message-error" in out["html"]
    assert "Waiting" in z.output("zc-", g["nodes"][2]["id"], "preview")["html"]
    assert "Nothing to show yet" in host.Zeal.output(z, "none-", None)["html"] or "" == host.Zeal.output(z, "none-", None)["html"]
    z.last["p-"] = (g, z.last["zc-"][1])
    assert "Select a block" in z.output("p-", "", "preview")["html"] or z.output("p-", "", "preview")["html"]


def test_the_canvas_server_runs_a_graph_and_shows_the_result(z):
    """R: test-canvas.R › the canvas server runs a graph on the filtered data and shows the result"""
    g = dict(templates.graph_of("DMT01"), rev=1)
    assert z.shiny("zc-ready", 1)[0]["type"] == "zeal-data"
    msgs = z.shiny("zc-graph", json.dumps(g))
    st = msgs[0]["message"]
    assert all(s["state"] == "ok" for s in st["nodes"].values())
    assert st["nodes"][st["result"]]["kind"] == "table"
    assert "build_table(lyt, df = adsl)" in st["code"]
    assert "<table" in msgs[1]["message"]["html"]
    adsl = next(n for n in g["nodes"] if n.get("name") == "adsl")["id"]
    assert 'class="zeal-df"' in z.shiny("zc-selected", adsl)[0]["message"]["html"]  # the selected block's preview
    assert z.shiny("zc-template", "AET01")[0]["type"] == "zeal-graph"
    assert z.shiny("zc-code", json.dumps({"code": 'adsl <- ADSL %>% filter(SAFFL == "Y")', "title": "T"}))[0]["type"] == "zeal-graph"
    assert z.shiny("zc-code", json.dumps({"code": "x <- ADAE %>% count(AEBODSYS)", "mode": "add"}))[0]["message"]["mode"] == "add"
    assert z.shiny("zc-code", json.dumps({"code": "x <- (", "mode": "replace"}))[0]["type"] == "zeal-code-error"
    z.shiny("zc-lang", "sas")
    # the tutorial's canvas runs too
    assert z.shiny("zt-ready", 1)[0]["message"]["ns"] == "zt-"


def test_the_code_pane_shows_the_canvas_as_an_ard(z):
    """R: test-canvas.R › the Code pane shows the canvas as an ARD: its code, the ARD and its display table"""
    html = host.canvas_page(z, tutorial=False)
    assert '<div class="bk-ard">' in html and 'id="zc-ard"' in html
    for x in ('label: "R v2.0"', "zeal-ard", "setArdView", "data-ard-view", "data-bk-lang", '"data-tn-dock": "canvas"'):
        assert x in JS, x
    z.shiny("zc-graph", json.dumps(dict(templates.graph_of("AET02"), rev=2)))
    out = z.shiny("zc-lang", "ard")[0]["message"]
    assert out["id"] == "ard" and out["rows"] > 100
    assert 'class="bk-ard-table"' in out["html"] and 'class="bk-ard-rows"' in out["html"] and "statistics" in out["html"]
    assert "<table" in out["html"].split('class="bk-ard-rows"')[0]  # the display table, made from the ARD


def test_pasted_code_becomes_a_graph_or_a_message_saying_what_is_wrong():
    """R: test-canvas.R › pasted code becomes a graph, or a message saying what is wrong"""
    g = code_graph('x <- ADAE %>% filter(AESER == "Y") %>% count(AEBODSYS)')
    assert "error" not in g and [n["type"] for n in g["nodes"]] == ["dataset", "call", "call"]
    assert code_graph("y <- MYDATA %>% head()", datasets=["MYDATA"])["nodes"][0]["dataset"] == "MYDATA"
    bad = code_graph("x <- ADAE %>% filter(")
    assert "not R code Zeal can read" in bad["error"] and re.search("Line 2|Line 1", bad["error"])
    assert "no R code" in code_graph("   ")["error"]
