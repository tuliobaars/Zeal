# SPDX-License-Identifier: MIT
"""The R literal subset: what the canvas's editors write, read without R."""
import math

import pytest

from zeal import rlit, r_build
from zeal.rlit import Named, RLiteralError, Sym


@pytest.mark.parametrize("code,value", [
    ('"ACTARM"', "ACTARM"),
    ("'single'", "single"),
    ('"with \\"quotes\\" and \\\\ and \\u00e9"', 'with "quotes" and \\ and \u00e9'),
    ("45", 45), ("2L", 2), ("-1.5e3", -1500.0), (".5", 0.5), ("TRUE", True), ("F", False),
    ("NULL", None), ("NA", None),
    ("AGE", Sym("AGE")), ("`Age group`", Sym("Age group")),
    ('c("A", "B")', Named("c", (("", "A"), ("", "B")))),
    ('c(unique = "Patients", `non unique` = "Events")', Named("c", (("unique", "Patients"), ("non unique", "Events")))),
    ("list(a = c(1, 2), b = \"x\")", Named("list", (("a", Named("c", (("", 1), ("", 2)))), ("b", "x")))),
    ("c()", Named("c", ())),
    ("", None), ("   ", None),
])
def test_read(code, value):
    assert rlit.read(code) == value


def test_na_real():
    assert math.isnan(rlit.read("NA_real_"))


@pytest.mark.parametrize("code", [
    'SAFFL == "Y"', "mean(AVAL)", "x + 1", "c(1,", '"abc', "c(1 2)", "AGE >= 45", "function(x) x",
    "everything() ~ TRUE", "c(a = mean(x))", "1:5",
])
def test_r_code_is_rejected_not_guessed(code):
    with pytest.raises(RLiteralError):
        rlit.read(code)


@pytest.mark.parametrize("value", [
    "ACTARM", 'quote " backslash \\ newline \n tab \t', "\u00e9\u00e8 \u2265 <45", 45, -3, 0.1, 1e-7, True, False, None,
    ["A", "B"], {"unique": "Patients", "non unique": "x"}, {"USA": "North America", "GBR": "Europe"},
])
def test_write_read_round_trip(value):
    back = rlit.to_python(rlit.read(rlit.write(value)))
    assert back == value


def test_one_value_vector_is_a_scalar_as_the_canvas_writes_it():
    # the canvas's R.vec(["x"]) is "\"x\"", not c("x"): readers must take both
    assert rlit.write(["x"]) == '"x"'
    assert rlit.strings('"x"') == ["x"] and rlit.strings('c("x")') == ["x"]


def test_strings_like_the_canvas():
    assert rlit.strings('c("A", "B")') == ["A", "B"]
    assert rlit.strings("c(AGE, SEX)") == ["AGE", "SEX"]
    assert rlit.strings("") == []
    assert rlit.strings("c(1, 2)") is None
    assert rlit.strings("paste0(x)") is None


@pytest.mark.r_contract
def test_how_much_of_the_r_templates_is_literal():
    """Of every argument in Gen 4's 139 templates, the share this reader
    can take without R (the rest is R code: conditions, expressions). Pinned
    so the report's number stays true."""
    p = r_build.payload()
    total = literal = 0
    for t in p["canvas"]["templates"].values():
        for n in t["graph"]["nodes"]:
            for a in n.get("args") or []:
                if "value" not in a:
                    continue
                total += 1
                try:
                    rlit.read(a["value"])
                    literal += 1
                except RLiteralError:
                    pass
    assert total == 2809
    share = literal / total
    print(f"literal arguments: {literal} of {total} ({share:.1%})")
    assert 0.5 < share < 0.9
