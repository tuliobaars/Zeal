# SPDX-License-Identifier: MIT
"""test-tlg-catalog.R: the TLG Catalog (zeal.tlg.library, zeal.templates,
the host's catalog page), its outputs on the data, ARD readiness, the
cardinal catalog."""
import json
import re

import pandas as pd
import pytest

from zeal import app, ard as Z, export, host, templates
from zeal.r.parse import parse
from zeal.tlg import data as tdata
from zeal.tlg import library
from zeal.tlg import run as tlgrun

CATALOG = library.templates()
BY_ID = {t["id"]: t for t in CATALOG}
APP = {"ADSL", "ADRS", "ADLB", "ADLBPCA", "ADTTE", "ADQS", "ADAE", "ADAETTE", "ADEX", "ADEG", "ADVS", "ADCM"}


@pytest.fixture(scope="module")
def z():
    return host.Zeal()


def test_registry_unique_ids_valid_fields_every_topic_has_outputs():
    """R: test-tlg-catalog.R › registry: unique ids, valid fields, every topic has outputs"""
    ids = [t["id"] for t in CATALOG]
    assert len(ids) == len(set(ids)) and len(ids) > 130
    for t in CATALOG:
        assert t["type"] in ("Table", "Listing", "Graph") and t["topic"] in library.topics() and t["title"], t["id"]
        assert isinstance(t["packages"], list)
    assert set(t["topic"] for t in CATALOG) == set(library.topics())


def test_every_outputs_code_parses_and_creates_result():
    """R: test-tlg-catalog.R › every output's code parses and creates `result`"""
    for t in CATALOG:
        parse(t["code"])
        assert re.search(r"(^|\n)\s*result <-", t["code"]), t["id"]


def test_outputs_only_use_app_datasets_or_declared_example_datasets():
    """R: test-tlg-catalog.R › outputs only use app datasets or declared example datasets"""
    for t in CATALOG:
        assert set(t["datasets"]) <= APP, t["id"]
        used = set(re.findall(r'tlg_example_data\("([A-Z]+)"', t["code"]))
        assert used == set(t["example_data"]), t["id"]


def test_catalog_links_point_to_the_stable_tlg_catalog():
    """R: test-tlg-catalog.R › catalog links point to the stable TLG Catalog"""
    assert BY_ID["AET01"]["url"] == "https://insightsengineering.github.io/tlg-catalog/stable/tables/adverse-events/aet01.html"
    assert BY_ID["KMG01"]["url"].endswith("/graphs/efficacy/kmg01.html")
    assert BY_ID["AEL01"]["url"].endswith("/listings/adverse-events/ael01.html")


def test_the_page_lists_every_output_once_grouped_by_topic_tables_first_in_each_topic(z):
    """R: test-tlg-catalog.R › the page lists every output once, grouped by topic, tables first in each topic"""
    entries = templates.tlg_entries()[:len(CATALOG)]
    assert {e["id"] for e in entries} == set(BY_ID)
    for tp in library.topics():
        types = [BY_ID[e["id"]]["type"] for e in entries if e["topic"] == tp]
        assert [("Table", "Listing", "Graph").index(x) for x in types] == sorted(("Table", "Listing", "Graph").index(x) for x in types), tp
    page = host.catalog_page(z)
    shown = re.findall(r'<section class="zl-topic"><h3>(.*?) <small>', page)
    assert [x for x in shown if x in library.topics()] == [t.replace("&", "&amp;") for t in library.topics()]
    for t in CATALOG:
        assert page.count(f'<li data-tlg="{t["id"]}"') == 1, t["id"]
    assert page.count('<section class="zl-topic">') == len({e["topic"] for e in templates.canvas_catalog()})
    assert "TLG Catalog" in page and 'id="zl-catalog-q"' in page


def test_the_tlg_catalog_is_one_module_using_app_datasets_only():
    """R: test-tlg-catalog.R › the TLG Catalog is one module (a single menu entry), using app datasets only"""
    m = [x for x in app.leaves(app.modules()) if x.label == "TLG Catalog"]
    assert len(m) == 1 and m[0].kind == "catalog" and m[0].href == "/catalog" and m[0].datanames == ["all"]


def test_output_kinds_are_recognised():
    """R: test-tlg-catalog.R › output kinds are recognised"""
    assert Z.tlg_kind(pd.DataFrame({"a": [1]})) == "data"
    _, v = tlgrun.run_code('result <- "x"', {})
    assert Z.tlg_kind(v) == "value"
    _, p = tlgrun.run_code("result <- ggplot(data.frame(a = 1), aes(a, a)) + geom_point()", {})
    assert Z.tlg_kind(p) == "plot"


def test_tlg_example_data_keeps_the_patients_of_adsl():
    """R: test-tlg-catalog.R › tlg_example_data() keeps the patients of adsl"""
    adsl = tdata.study()["ADSL"].head(25)
    admh = tdata.example_data("ADMH", adsl)
    assert len(admh) > 0 and set(admh["USUBJID"]) <= set(adsl["USUBJID"])
    assert len(tdata.example_data("ADMH", pd.DataFrame({"USUBJID": ["NOT-A-SUBJECT"]}))) == len(tdata.example_data("ADMH"))
    with pytest.raises(KeyError, match="no example dataset"):
        tdata.example_data("ADXX")


def test_a_catalog_page_serves_the_selected_output_and_its_code(z):
    """R: test-tlg-catalog.R › a catalog page serves the selected output and its code"""
    page = host.catalog_page(z)
    assert 'href="/canvas?template=DMT01"' in page  # it opens on the canvas as blocks
    g = z.shiny("zc-template", "DMT01")[0]["message"]["graph"]
    msgs = z.shiny("zc-graph", json.dumps(dict(g, rev=1)))
    st = msgs[0]["message"]
    assert st["nodes"][st["result"]]["kind"] == "table" and "<table" in msgs[1]["message"]["html"]
    assert "build_table(lyt, df = adsl)" in st["code"] and "z.build_table(lyt, df=adsl)" in st["code_python"]
    assert 'class="zl-chip-ard zl-chip-ard-full"' in page  # its ARD chip


def test_the_outputs_box_has_its_tools_the_ard_chip_says_how_complete_it_is():
    """R: test-tlg-catalog.R › the output's box has the slot of teal's buttons; the ARD chip says how complete it is"""
    assert Z.coverage(BY_ID["AET02"])["status"] == "full"
    assert Z.coverage(BY_ID["COXT01"])["status"] == "partial"
    assert Z.coverage(BY_ID["AEL02"])["status"] == "none"
    assert Z.chip({"status": "none"}) == ""
    assert "partial" in Z.chip({"status": "partial", "todo": 2})
    # the result's tools: every output can be exported (tables: txt, html, csv, xlsx, json, rtf)
    assert export.formats(tlgrun.run_code(BY_ID["AET02"]["code"], tdata.study())[1]) == export.TABLE_FORMATS


@pytest.mark.parametrize("t", CATALOG, ids=lambda t: t["id"])
def test_every_catalog_output_renders_on_the_bundled_data(t):
    """R: test-tlg-catalog.R › every catalog output renders on the bundled data"""
    expected = {"Table": ("table", "data", "gtsummary", "ard"), "Listing": ("listing",), "Graph": ("plot",)}
    _, res = tlgrun.run_code(t["code"], tdata.study())
    assert Z.tlg_kind(res) in expected[t["type"]]
    assert tlgrun.to_html(res)


def test_ard_ready_the_templates_with_a_native_version_and_only_them_get_the_badge():
    """R: test-tlg-catalog.R › ARD Ready: the templates with a native version, and only them, get the badge"""
    ready = Z.ard_ready_ids()
    assert list(ready.values()) == ["DMT01", "AET01", "AET02", "DST01"]
    assert list(ready) == ["DMT01_ARD", "AET01_ARD", "AET02_ARD", "DST01_ARD"]
    b = Z.ready_badge(BY_ID["AET02"], long=True)
    assert 'class="tn-ard-ready"' in b and "ARD Ready \u00b7 AET02_ARD" in b
    assert Z.ready_badge(BY_ID["AET03"]) == "" and Z.ready_badge(BY_ID["AET02_ARD"]) == ""
    assert Z.topic_class("Adverse Events") == "tn-topic tn-topic-adverse-events"
    assert Z.topic_class("ARD \u00b7 cards + gtsummary") == "tn-topic tn-topic-ard-cards-gtsummary"


def test_every_template_has_a_status_on_the_way_to_the_ard():
    """R: test-tlg-catalog.R › every template has a status on the way to the ARD"""
    st = Z.ard_status()
    assert list(st["id"]) == [t["id"] for t in CATALOG]
    assert set(st["status"]) <= {"native", "ready", "full", "partial", "none"}
    assert set(st.loc[st["status"] == "ready", "id"]) == {"DMT01", "AET01", "AET02", "DST01"}
    assert st.loc[st["id"] == "DST01", "native"].iloc[0] == "DST01_ARD"
    assert (st.loc[st["type"] != "Table", "status"] == "none").all()
    assert st.loc[st["status"] == "native", "id"].str.endswith("_ARD").all()


def test_the_cardinal_catalog_fda_and_roche_templates_with_full_offline_specifications():
    """R: test-tlg-catalog.R › the cardinal catalog: FDA and Roche templates with full offline specifications"""
    card = library.cardinal()["templates"]
    assert len(card) > 30 and len({c["id"] for c in card}) == len(card)
    assert all(c["kind"] in ("Table", "Figure") for c in card)
    fda = [c for c in card if c["id"].startswith("FDA ")]
    assert all(re.match(r"^make_(table|fig)_[0-9]+$", c["fn"]) for c in fda)
    assert [c["id"] for c in fda] == [f"FDA {c['kind']} {c['number']}" for c in fda]
    assert "Roche LBT01" in {c["id"] for c in card}
    assert {i for c in card for i in c["tlg"]} <= set(BY_ID)
    assert "DMT01" in next(c for c in card if c["id"] == "FDA Table 2")["tlg"]
    assert sum(bool(c["in_quarto_catalog"]) for c in card) == 27
    for c in card:
        assert c["code"] and c["original_code"] and c["zeal_code"] and c["population"] and c["packages"], c["id"]


def test_the_cardinal_catalog_comes_from_zeals_library():
    """R: test-tlg-catalog.R › with cardinal installed, its catalog comes from the package"""
    # no R packages: the catalog is Zeal's own data (zeal/library/cardinal.json), adapted where Zeal's data differ
    c = library.cardinal()
    assert c["templates"] and all("zeal_code" in t for t in c["templates"])
    assert {tid for tid, *_ in library.CARDINAL_ADAPT} <= {t["id"] for t in c["templates"]}
    assert {t["id"] for t in templates.canvas_catalog()} >= {t["id"] for t in c["templates"]}


def test_the_ard_of_an_output_its_rows_its_sentence_its_export(z):
    """R: test-tlg-catalog.R › Learn ARD: the dashboard, its inspector's data, the cheat sheet"""
    r = Z.ard_run(Z.ard_code("AET02"), tdata.study(), display=False)
    flat = Z.ard_flat(r["env"]["ard_result"])
    assert Z.sentence(flat.iloc[0].to_dict()).startswith("For ")
    assert Z.ard_csv(flat).splitlines()[0].startswith("group1,group1_level,")
    assert export.render(r["env"]["ard_result"], "csv").decode().count("\n") == len(flat) + 1


def test_one_output_as_a_module_of_its_own(z):
    """R: test-tlg-catalog.R › one output as a module of its own (the efficacy modules): its page, without the list"""
    m = next(x for x in app.leaves(app.modules()) if x.label == "Kaplan Meier Plot")
    assert m.kind == "tlg" and m.tlg == "KMG01" and m.href == "/canvas?template=KMG01"
    page = host.catalog_page(z)
    assert 'data-mod="kaplan-meier-plot" data-tlg="KMG01"' in page
