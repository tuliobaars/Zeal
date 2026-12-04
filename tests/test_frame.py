# SPDX-License-Identifier: MIT
"""The app's frame (zeal/frame.py) and its pages (zeal/pages.py): the top
bar's Modules (the outputs by class of output), Learn and Report menus, the
pages behind it (Gen 4's offline page, ported), the same on the host (/app)
and offline."""
from __future__ import annotations

import json
import re
import threading
import urllib.request

import pytest

from zeal import frame as F
from zeal import pages as P

OLD_NAME = "teal" + "deck"  # Gen 4's name: none of it is left


def test_the_modules_menu_is_by_class_of_output():
    groups = F.module_menu()
    assert [g["label"] for g in groups] == ["Demographics", "Adverse Events", "Labs", "Vital Signs & ECG", "Exposure & Medications",
                                            "Efficacy", "Graphs", "Exploratory", "Data", "ADaM pipelines"]
    assert all(g["items"] for g in groups)
    assert len({g["id"] for g in groups}) == len(groups)


def test_every_item_of_the_menu_opens_something_that_exists():
    from zeal import templates
    from zeal.tlg import library
    ids = {t["id"] for t in library.templates()}
    leaves = {p[-1] for p in F.paths(F.app_tree("offline"))}
    for g in F.module_menu():
        for it in g["items"]:
            assert it["tlg"] or it["board"] or it["page"], it
            if it["tlg"]:
                assert it["tlg"] in ids, it
            if it["board"]:
                assert templates.by_id(it["board"]) is not None, it
            for k in ("module", "page"):
                if it[k]:
                    assert it[k] in leaves, it


def test_every_classic_module_is_in_the_menu():
    """Gen 4's Module menu had 43 modules; each is reachable from the new one
    (its output on the canvas, its classic page)."""
    from zeal.app import classic_tlg
    menu_modules = {it["module"] for g in F.module_menu() for it in g["items"] if it["module"]}
    menu_pages = {it["page"] for g in F.module_menu() for it in g["items"] if it["page"]}
    assert set(classic_tlg()) <= menu_modules
    assert set(F.EXPLORATORY) <= menu_pages
    assert {"Data Table", "Variable Browser", "Visualizations"} <= menu_pages


def test_the_pages_of_the_frame():
    tree = F.app_tree("offline")
    ps = F.paths(tree)
    assert ["Canvas"] in ps and ["Pipeline board"] in ps and ["Learn ARD"] in ps and ["Why ARD"] in ps
    assert ["Exploratory Analysis", "Distribution"] in ps
    assert ["Safety Analysis", "Adverse Events", "AE Summary"] in ps
    assert ["Efficacy Analysis", "Kaplan Meier Plot"] in ps
    host = F.paths(F.app_tree("host"))
    assert ["Canvas"] not in host and ["Pipeline board"] not in host  # pages of their own on the host
    assert len(ps) == 44 and len(host) == 42  # Gen 4: 43 (with the Canvas); Zeal adds the board


def test_the_frame_markup():
    html = F.frame("offline", data_label="Zeal study \u00b7 400 subjects", logo="<svg></svg>")
    ids = re.findall(r'<div class="tab-pane[^"]*" id="([^"]+)"', html)
    assert len(ids) == len(set(ids)) == 45  # every page and the report
    # each page has its hidden trigger (the router, the command bar); each menu entry a page or a template
    for pid in ids:
        assert f'data-bs-target="#{pid}"' in html
    for go in set(re.findall(r'data-za-go="#([^"]+)"', html)):
        assert go in ids, go
    assert 'data-zl-menu="modules"' in html and 'data-zl-menu="learn"' in html and 'data-zl-menu="report"' in html
    assert 'id="zl-theme"' in html and "zl-theme-label" in html  # the light / dark switch, with its word
    assert 'data-tn-action="palette"' in html  # the command bar
    assert 'data-bk-open="AET02"' in html and 'data-zb-open="ZEAL_ADSL"' in html
    idx = json.loads(re.search(r'<script type="application/json" id="tn-index">(.*?)</script>', html, re.S).group(1))
    assert len(idx["modules"]) == 44 and len(idx["tlg"]) == 139


def test_the_host_frame_links_to_its_pages():
    h = str(F.header("host", key="abc", logo=""))
    assert 'href="/canvas?template=AET02&amp;data=abc"' in h
    assert 'href="/?template=ZEAL_ADSL&amp;data=abc"' in h
    assert 'href="/app?data=abc#/safety-analysis/adverse-events/ae-summary"' in h
    assert 'href="/app?data=abc#/learn-ard"' in h


def test_the_tlg_catalog_page():
    html = str(P.tlg_catalog())
    assert len(re.findall(r'class="tn-tlg-item( active)?"', html)) == 139
    assert 'id="tlg-header"' in html and 'id="tlg-output"' in html
    h = str(P.tlg_header(P.entry("AET02")))
    assert "ARD Ready" in h and 'data-bk-open="AET02"' in h and "Show code" in h and "tlg-show_ard" in h


def test_learn_ard_and_why_ard():
    html = str(P.learn_ard())
    assert "ARD inspector" in html and "Lessons" in html and "Cheat sheet" in html and "The cardinal catalog" in html
    assert html.count('class="tn-learn-lesson"') == 6
    assert html.count('data-learn-pick="') >= 87
    assert "Python" in html  # the inspector's code: tern, cards, and Zeal's Python
    why = str(P.why_ard())
    assert why.count('class="tn-story-chapter"') == 7 and "zeal.ard.ard_code()" in why
    assert OLD_NAME not in (html + why).lower()


def test_the_classic_modules_bridge():
    b = str(P.bridge("AET01"))
    assert "The new way" in b and 'data-bk-open="AET01"' in b and 'data-tn-learn="AET01"' in b and "ARD Ready" in b


# ---- on the host: /app and its data ------------------------------------------------------------------


@pytest.fixture(scope="module")
def server():
    from zeal import host
    httpd = host.serve(port=0)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def _get(url):
    with urllib.request.urlopen(url, timeout=120) as r:
        return r.status, r.read()


def test_the_app_page_of_the_host(server):
    st, body = _get(server + "/app")
    html = body.decode()
    assert st == 200 and 'id="za-m-learn-ard"' in html and "zeal_apphost.js" in html and "zeal_ui.js" in html
    assert 'id="za-m-canvas"' not in html  # the canvas is a page of its own
    for page in ("/", "/canvas", "/catalog"):
        st, body = _get(server + page)
        assert st == 200 and b'data-zl-menu="modules"' in body and b"zeal_nav.js" in body


def test_the_apps_data_an_output_an_ard(server):
    st, body = _get(server + "/api/appdata")
    d = json.loads(body)
    assert d["host"] and d["sources"][0]["ADSL"]["n"] == 400 and "ADLB" in d["sources"][0]
    assert len(d["modules"]) > 8 and d["filters"]["global"] == ["SEX", "AGE"]
    st, body = _get(server + "/api/tlg?id=AET02")
    t = json.loads(body)
    assert t["ok"] and '<table class="zeal-rtable">' in t["output"] and "ARD Ready" in t["header"]
    assert [c["id"] for c in t["deck"]] == ["r1", "r2", "sas", "python"]
    st, body = _get(server + "/api/learn?id=AET02")
    a = json.loads(body)
    assert a["error"] is None and a["n"] > 100 and "stat_name" in a["rows"]["cols"]
    assert a["code"]["r1"] and a["code"]["r2"] and "z." in a["code"]["py"]
    with pytest.raises(urllib.error.HTTPError):
        _get(server + "/api/tlg?id=NOPE")
