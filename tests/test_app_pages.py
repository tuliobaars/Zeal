# SPDX-License-Identifier: MIT
"""The header every page has (zeal/shell.py: the Modules menu, the views,
Learn, the Jump bar's index), the app's pages drawn in the browser
(zeal/appframe.py: Learn ARD, Why ARD, the Visualizations, the modules, the
report), the host's /app page and its data, and the offline page
(index.html) built with them."""
import json
import re
import threading
import urllib.request

import pytest

from zeal import appframe, host, offline, shell, templates
from zeal.paths import WWW, ZEAL

APP_JS = (WWW / "zeal_app.js").read_text()


# ---- the Modules menu -----------------------------------------------------------------------------

def test_the_modules_menu_groups_the_analyses_by_class():
    m = shell.menu()
    labels = [c["label"] for c in m]
    for c in ("Demographics", "Adverse Events", "Labs", "Vital Signs & ECG", "Exposure & Medications", "Efficacy",
              "ARD · cards + gtsummary", "ADaM Pipelines", "Exploratory", "Visualizations"):
        assert c in labels
    ids = {t["id"] for t in templates.canvas_catalog()}
    for c in m:
        assert c["items"], c["label"]
        for it in c["items"]:
            if it["kind"] in ("tlg", "pipeline"):
                assert it["id"] in ids, it  # every item opens a template that exists
    # the classic analyses of the app are all there, each with its template
    from zeal import app as zapp
    menu_ids = {it.get("id") for c in m for it in c["items"]}
    assert set(zapp.classic_tlg().values()) <= menu_ids


def test_every_module_page_is_drawn_by_the_browser():
    """Each page of the menu's modules has its drawing in zeal_app.js (T.register)."""
    registered = set(re.findall(r'T\.register\("([a-z0-9-]+)"', APP_JS))
    registered |= set(re.findall(r'\["([a-z0-9-]+)", "[A-Z0-9_]+", "[^"]+"\]', APP_JS))  # the efficacy modules
    pages = shell.module_pages()
    assert len(pages) >= 35
    assert {p["slug"] for p in pages} <= registered
    pops = {p["slug"]: p["population"] for p in pages}
    assert pops["ae-summary"] == "safety" and pops["mmrm"] == "efficacy" and pops["distribution"] is None


def test_links_on_the_host_and_offline():
    assert shell.link("board") == "/" and shell.link("canvas") == "/canvas" and shell.link("catalog") == "/catalog"
    assert shell.link("learn-ard") == "/app#/learn-ard"
    assert shell.link("canvas?template=AET02", key="abc") == "/canvas?data=abc&template=AET02"
    assert shell.link("tutorial") == "/canvas#tutorial"
    assert shell.link("m/distribution", "offline") == "#/m/distribution"
    it = {"kind": "tlg", "id": "AET01", "label": "AE Summary", "module": "ae-summary"}
    assert shell.item_link(it) == "/canvas?template=AET01" and shell.item_link(it, "offline") == "#/canvas?template=AET01"
    assert shell.item_link({"kind": "viz", "viz": "km"}, "offline") == "#/visualizations/km"


def test_the_header_is_the_same_on_the_host_and_offline():
    h = shell.header("host", titles={"AET01": "Safety Summary"})
    for x in ('class="zl-header"', 'class="zl-brand"', 'class="zl-logo"', 'data-menu="modules"', 'class="zl-mega"', 'data-nav="board"',
              'data-nav="canvas"', 'data-nav="catalog"', 'data-nav="visualizations"', 'data-menu="learn"', 'data-nav="learn-ard"',
              'data-nav="why-ard"', 'data-nav="tutorial"', 'data-act="jump"', 'id="zl-study"', 'id="zl-data-btn"', 'data-menu="report"',
              'id="zl-theme"', 'role="switch"', "Safety Summary"):
        assert x in h, x
    o = shell.header("offline", board=False)
    assert 'data-nav="board"' not in o and 'href="#/canvas"' in o and 'href="#/learn-ard"' in o and 'id="zl-theme"' in o
    assert 'href="/' not in o.replace('href="/static', "")  # no link to a host


def test_the_jump_bar_finds_views_modules_and_every_template():
    cat = templates.canvas_catalog()
    idx = shell.index("host", None, cat)
    labels = {x["label"] for x in idx}
    assert {"Canvas", "Learn ARD", "Why ARD", "Visualizations", "AE Summary", "Distribution"} <= labels
    assert {t["id"] for t in cat} <= labels | {x["sub"] for x in idx}
    assert all(x["href"] for x in idx)
    assert not any(x["label"] == "Pipeline board" for x in shell.index("offline", None, cat))


# ---- the app's pages ---------------------------------------------------------------------------------

def test_learn_ard_page():
    h = appframe.learn_ui()
    assert 'class="tn-learn"' in h and 'data-ns="learn-"' in h
    assert '<option value="AET02_ARD" selected>' in h
    for x in ("tn-learn-kpis", "Where the migration stands", "ARD inspector", "tn-learn-body", "Reading a row", "Lessons",
              "Cheat sheet", "The columns of an ARD", "The cardinal catalog", "tn-learn-search", 'data-learn-cat=""'):
        assert x in h, x
    assert len(re.findall(r'class="tn-learn-lesson"', h)) == 6
    assert len(re.findall(r"<tr data-category=", h)) == len(appframe.cardinal())


def test_why_ard_page_uses_the_studys_numbers():
    from zeal.tlg import data
    d = data.study()
    s = appframe.story_numbers(d)
    adsl = d["ADSL"]
    assert s["N"] == int((adsl["ACTARM"].astype(str) == s["arms"][0][0]).sum())
    h = appframe.why_ui(datasets=d)
    assert "Your tables are data." in h and h.count('class="tn-story-chapter"') == 7
    assert f"n = {s['n']}, N = {s['N']}" in h
    assert "python -m zeal ard" in h


def test_learn_data_of_a_table_and_of_a_graph():
    from zeal.tlg import data
    d = data.study()
    x = appframe.learn_data("AET02", d)
    assert x["error"] is None and x["n"] > 100
    assert {"group1", "variable", "stat_name", "stat"} <= set(x["rows"]["cols"])
    assert len(x["rows"]["data"]["stat"]) == min(x["n"], 1500)
    g = appframe.learn_data("KMG01", d)
    assert g["rows"] is None and g["error"]
    assert appframe.learn_data("NOPE", d)["error"] == "No such output."


def test_the_panes():
    p = appframe.panes()
    for r in ("learn-ard", "why-ard", "visualizations", "report", "m/distribution", "m/ae-summary", "m/mmrm", "m/data-table"):
        assert f'data-route="{r}"' in p, r
    assert p.count('class="za-side"') == p.count('<section class="za-pane ') - 2  # Why ARD and the report have no sidebar
    assert 'data-bk-open="AET01"' in p and 'data-tn-learn="AET01"' in p  # a TLG module's way to the canvas and to its ARD
    assert "za-pop-safety" in p and "za-pop-efficacy" in p


# ---- the host's /app page and its data ------------------------------------------------------------------

@pytest.fixture(scope="module")
def served():
    from http.server import ThreadingHTTPServer
    z = host.Zeal()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), host.make_handler(z))
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _get(url):
    with urllib.request.urlopen(url, timeout=120) as r:
        return r.read().decode()


def test_the_app_page_and_its_data(served):
    page = _get(served + "/app")
    assert 'id="za-app"' in page and "/static/zeal/zeal_app.js" in page and "/static/zeal/zeal_apphost.js" in page
    assert 'data-route="learn-ard"' in page and 'class="zl-header"' in page
    d = json.loads(_get(served + "/api/app/data"))
    assert d["sources"][0]["ADSL"]["n"] == 400 and "ADLB" in d["sources"][0]
    assert d["filters"]["global"] == ["SEX", "AGE"]
    assert {m["slug"] for m in d["pages"]} >= {"distribution", "ae-summary"}
    learn = json.loads(_get(served + "/api/app/learn?id=AET02"))
    assert learn["n"] > 100 and learn["rows"]["cols"]
    t = json.loads(_get(served + "/api/app/tlg?id=DMT01"))
    assert t["ok"] and "<table" in t["output"] and [c["id"] for c in t["deck"]] == ["r1", "r2", "sas", "python"]
    with pytest.raises(urllib.error.HTTPError):
        _get(served + "/api/app/tlg?id=NOPE")


def test_every_page_has_the_header(served):
    for path in ("/", "/canvas", "/catalog", "/app"):
        page = _get(served + path)
        assert 'data-menu="modules"' in page and 'id="zl-theme"' in page and '"index": [' in page, path


# ---- the offline page ---------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def page(tmp_path_factory):
    p = tmp_path_factory.mktemp("offline") / "page.html"
    offline.build(p, ids=["ZEAL_ADSL", "AET02", "DMT01_ARD"], studies=["oncology"], learn=False)
    return p


def test_the_offline_page_is_the_app(page):
    a = offline.read_data(page, "assets")
    f = a["frame"]
    for x in ('class="zl-header"', 'data-mode="offline"', 'data-menu="modules"', 'class="bk-tutorial-btn"', 'data-route="canvas"',
              'data-route="catalog"', 'data-route="learn-ard"', 'data-route="why-ard"', 'data-route="visualizations"',
              'data-route="m/distribution"', 'data-ns="canvas-main-"', 'data-ns="canvas-tutorial-"', 'class="zl-catalog"'):
        assert x in f, x
    assert a["boot"]["offline"] and a["boot"]["icons"]["search"] and a["boot"]["index"]
    js = "\n".join(a["js"])
    for x in ("window.ZealApp", "window.ZealPages", "window.ZealStandIn", "window.ZealEngine", "window.zealCanvas", "window.Zeal ="):
        assert x in js, x
    assert ".tn-learn" in a["css"] and ".za-pane" in a["css"] and ".bk-lane-col" in a["css"] and ".zl-mega" in a["css"]


def test_the_offline_pages_data(page):
    d = offline.read_data(page)
    assert [s["key"] for s in d["sources"]] == ["data", "oncology"]
    assert d["sources"][1]["study"]["title"] == "HORIZON-Lung"
    assert set(d["canvas"]["templates"]) == {"ZEAL_ADSL", "AET02", "DMT01_ARD"}
    # the Tutorial's lessons start from code the build read into blocks
    assert d["canvas"]["codes"] and all(v["graph"]["nodes"] for v in d["canvas"]["codes"].values())
    assert d["learn"]["ards"] == {}


def test_the_offline_page_is_index_html_at_the_root_by_default(monkeypatch):
    import inspect
    src = inspect.getsource(offline.build)
    assert 'ZEAL / "index.html"' in src
    ap = offline.main.__code__.co_consts
    assert any(isinstance(c, str) and "index.html" in c for c in ap)
    assert (ZEAL / "index.html").name == "index.html"
