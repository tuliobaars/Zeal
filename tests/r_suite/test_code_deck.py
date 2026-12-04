# SPDX-License-Identifier: MIT
"""test-code-deck.R: the code deck (zeal.codegen.deck, the canvas's Code
pane): R v1, R v2.0, SAS and Python of the canvas."""
import json
import re
import shutil
import subprocess

import pytest

from zeal import templates
from zeal.codegen import ard, deck, sas
from zeal.codegen.deck import template_graph
from zeal.paths import WWW
from zeal.r.graph import graph_from_code
from zeal.tlg import library

CATALOG = {t["id"]: t for t in library.templates()}


def tpl(tid):
    return template_graph(CATALOG[tid])


def test_a_tern_canvas_r_v1_is_its_code_r_v2_its_cards_translation_sas_its_sas():
    """R: test-code-deck.R › a tern canvas: R v1 is its code, R v2.0 its {cards} translation, SAS its SAS"""
    g = tpl("AET02")
    d = deck.deck(g)
    assert d["native"] is False and d["legacy"] is None
    assert [c["id"] for c in d["cards"]] == ["r1", "r2", "sas"]
    assert [c["label"] for c in d["cards"]] == ["R v1", "R v2.0", "SAS"]
    assert d["cards"][0]["sub"] == "tern + rtables"
    assert "basic_table(show_colcounts = TRUE)" in d["cards"][0]["code"]
    assert d["cards"][0]["code"].startswith("# Zeal canvas: AET02")
    assert d["cards"][1]["code"] == ard.cards_code(g)
    assert "libname adam" in d["cards"][2]["code"]
    assert [c["ext"] for c in d["cards"]] == [".R", "-ard.R", ".sas"]
    # with the Python Zeal runs: a fourth card, its two-line name
    p = deck.deck(g, python="import zeal")["cards"][3]
    assert (p["id"], p["label"], p["sub"], p["ext"]) == ("python", "Python", "pandas + zeal.tlg", ".py")


def test_a_canvas_written_with_cards_r_v2_is_its_code_r_v1_and_sas_those_of_its_tern_output():
    """R: test-code-deck.R › a canvas written with {cards}: R v2.0 is its code, R v1 and SAS those of its tern output"""
    d = deck.deck(tpl("AET02_ARD"))
    assert d["native"] is True and d["legacy"] == "AET02"
    assert (CATALOG["AET02"].get("source") or CATALOG["AET02"]["code"]) in d["cards"][0]["code"]  # its source, as the catalog holds it
    assert d["cards"][0]["code"].startswith("# TLG Catalog AET02")
    assert "ard_stack_hierarchical(" in d["cards"][1]["code"]
    assert "basic_table" not in d["cards"][1]["code"]
    assert d["cards"][2]["code"] == sas.sas_code(tpl("AET02"))
    assert "AET02" in d["cards"][2]["note"]
    # written with {cards}, but no tern output to show
    d2 = deck.deck(graph_from_code("library(cards)\nard_result <- ADSL %>% ard_stack(ard_tabulate(variables = SEX), .by = ARM)"))
    assert d2["native"] is True
    assert "no tern / rtables version" in d2["cards"][0]["code"]


def test_other_canvases_plain_r_is_r_v1_an_empty_canvas_says_so():
    """R: test-code-deck.R › other canvases: plain R is R v1; an empty canvas says so"""
    d = deck.deck(graph_from_code("result <- ADSL %>% count(ARM)"))
    assert d["cards"][0]["sub"] == "R" and d["native"] is False
    e = deck.deck({"version": 1, "nodes": []})
    assert "The canvas is empty" in e["cards"][0]["code"]
    assert e["cards"][2]["code"].startswith("/*")
    # a Zeal ADaM canvas: its pipeline in R, {cards}, SAS and Python (zeal.adam)
    a = deck.deck(templates.graph_of("ZEAL_ADSL"), python="import zeal")
    assert [c["sub"] for c in a["cards"]] == ["dplyr + tidyr", "cards", "DATA step, PROC SORT, TRANSPOSE, SQL", "pandas + zeal.adam"]


def test_the_deck_on_the_page_the_code_panes_cards():
    """R: test-code-deck.R › the deck on the page: the Code pane's three swipeable cards, written by R only while shown"""
    js = (WWW / "zeal_editor.js").read_text()
    css = (WWW / "zeal_editor.css").read_text()
    for x in ('this.input("deck", on)', '"zeal-deck", route("onDeck")', "Editor.prototype.deckGo", "Editor.prototype.deckDrag",
              "setPointerCapture", '"ArrowRight"', "bk-deck-tap-prev", "bk-deck-bar", "Editor.prototype.openCompare",
              'label: "R v1"', 'label: "R v2.0"', 'label: "SAS"', 'label: "Python"', "CARDS_NATIVE", "zealHighlight",
              "bk-deck-pager", "Editor.prototype.deckCoach", "zeal:deck-coach", "swipe the card"):
        assert x in js, x
    assert '["code", "code", "Code"]' not in js  # one place for the code: no deck in the palette
    for x in ('.bk-deck-card[data-pos="1"]', ".bk-deck-stamp", ".bk-deck-fill", ".bk-deck-what", ".bk-compare-cols",
              "prefers-reduced-motion", ".bk-deck-pager", ".bk-deck-coach", "bk-deck-peek",
              # the tabs' names on two lines: the language, then what it is written with
              ".bk-deck-bar-label { display: flex; flex-direction: column;", '.bk-deck-bar[data-card="python"]'):
        assert x in css, x
    # the host writes the deck only while it is shown; native {cards} canvases are said so
    from zeal import host
    src = (WWW.parent / "zeal" / "host.py").read_text()
    assert 'if self.deck_on.get(ns):' in src and "D.deck(" in src
    assert ard.is_native(tpl("DMT01_ARD")) and not ard.is_native(tpl("DMT01"))


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_highlighting_colour_by_package_family_the_lines_that_make_the_table_marked():
    """R: test-code-deck.R › the highlighting: colour by package family, the lines that make the table marked"""
    js = (WWW / "zeal_highlight.js").read_text()
    css = (WWW / "zeal_highlight.css").read_text()
    for x in ("tn-hl-tern", "tn-hl-cards", "tn-hl-dplyr", "tn-ln-key", "tn-hl-todo"):
        assert x in css, x
    assert "window.zealHighlight" in js
    for x in (".tn-topic-adverse-events", ".tn-topic-demography", ".tn-topic-efficacy", 'html[data-theme="dark"] .tn-topic-adverse-events',
              ".tn-topic-dot", ".tn-ard-ready", ".tn-zebra tbody tr:nth-child(even)"):
        assert x in css, x
    for tp in {t["topic"] for t in library.templates()}:
        cls = "tn-topic-" + re.sub(r"^-+|-+$", "", re.sub(r"[^a-z0-9]+", "-", tp.lower()))
        assert f".{cls} {{" in css, tp
    code = "lyt <- basic_table() %>% analyze_vars(\"AGE\")\nard <- cards::ard_stack(ADSL) # TODO"
    out = subprocess.run(["node", "-e", f"const H = require({json.dumps(str(WWW / 'zeal_highlight.js'))});"
                          f"process.stdout.write(H.html({json.dumps(code)}, 'r'))"], capture_output=True, text=True, check=True).stdout
    assert '<span class="tn-ln tn-ln-key">lyt' in out
    assert '<span class="tn-hl-tern">basic_table</span>' in out
    assert '<span class="tn-hl-ns">cards::</span><span class="tn-hl-cards">ard_stack</span>' in out
    assert '<span class="tn-hl-data">ADSL</span>' in out
    assert '<span class="tn-hl-todo">TODO</span>' in out
