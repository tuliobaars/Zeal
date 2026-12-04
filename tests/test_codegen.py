# SPDX-License-Identifier: MIT
"""R v2.0 ({cards} + {gtsummary}) and SAS: the code deck, byte for byte as R
wrote it for the 139 templates (417 cards)."""
import pytest

from zeal.codegen import ard, deck, sas
from zeal.codegen import common as C
from zeal.tlg import library
from golden_util import IDS, gold, status_of


@pytest.mark.parametrize("tid", IDS)
def test_deck(tid):
    g = gold()[tid]
    d = deck.deck(g["graph"], status=status_of(tid), reg=C.registry())
    assert d["native"] == bool(g.get("native"))
    for card in d["cards"]:
        ref = g["deck"][card["id"]]
        assert (card["code"], card["sub"], card["note"]) == (ref["code"], ref["sub"], ref["note"]), card["id"]


def test_the_column_types_matter():
    """Numbers are summarised, categories counted: without the run's types the
    {cards} code decides when it runs (where(is.numeric))."""
    g = gold()["DMT01"]["graph"]
    with_types = ard.cards_code(g, status=status_of("DMT01"))
    without = ard.cards_code(g)
    assert "where(is.numeric)" in without and "where(is.numeric)" not in with_types


def test_what_has_no_translation_is_a_todo_never_dropped():
    g = gold()["COXT01"]["graph"]
    code = ard.cards_code(g, status=status_of("COXT01"))
    assert "# TODO:" in code and "coxph_pairwise" in code or "summarize_coxreg" in code
    s = sas.sas_code(g, status=status_of("COXT01"))
    assert "/* TODO:" in s


def test_empty_canvas():
    d = deck.deck({"version": 1, "nodes": []})
    assert [c["code"][:24] for c in d["cards"]] == ["# The canvas is empty: s"] * 2 + ["/* The canvas is empty: "]
