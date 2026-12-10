# SPDX-License-Identifier: MIT
"""zeal/r/values.py: the constants of a canvas (column names, labels, cut
points) evaluated as R evaluates them, by the code translators (R v2.0, SAS).
Each expected value is what R 4.x prints for the same code; anything that is
not a constant (a column, another function) is refused, never run."""
import math

import pytest

from zeal.r.parse import parse_one
from zeal.r.values import NULL, NotConstant, RVec, evaluate, r_format, sprintf_, try_evaluate


def ev(src, consts=None):
    return evaluate(parse_one(src), consts)


CASES = [
    # (R code, kind, values, names)
    ('c("A", "B")', "chr", ["A", "B"], None),
    ("c(1L, 2L)", "int", [1, 2], None),
    ("c(1, 2L)", "num", [1.0, 2.0], None),
    ("c(TRUE, 2L)", "int", [1, 2], None),
    ('c(1, "a")', "chr", ["1", "a"], None),
    ('c(TRUE, "a")', "chr", ["TRUE", "a"], None),
    ("c(a = 1)", "num", [1.0], ["a"]),
    ("c(a = c(1, 2))", "num", [1.0, 2.0], ["a1", "a2"]),
    ("c(a = c(x = 1))", "num", [1.0], ["a.x"]),
    ("c(c(x = 1), 2)", "num", [1.0, 2.0], ["x", ""]),
    ("c(NULL, NULL)", "null", [], None),
    ("c(-Inf, 18, 65, Inf)", "num", [-math.inf, 18.0, 65.0, math.inf], None),
    ("c(1, NA)", "num", [1.0, None], None),
    ("rev(c(a = 1, b = 2))", "num", [2.0, 1.0], ["b", "a"]),
    ("unique(c(2, 1, 2))", "num", [2.0, 1.0], None),
    ('setdiff(c("a", "b", "a"), "b")', "chr", ["a"], None),
    ("union(c(1, 2), c(2, 3))", "num", [1.0, 2.0, 3.0], None),
    ("intersect(c(1, 2, 3), c(3, 1))", "num", [1.0, 3.0], None),
    ('paste("a", 1:2)', "chr", ["a 1", "a 2"], None),
    ('paste("a", "b", sep = "-")', "chr", ["a-b"], None),
    ('paste0("x", c("a", "b"), collapse = "+")', "chr", ["xa+xb"], None),
    ('paste0("v", NA)', "chr", ["vNA"], None),
    ("paste0()", "chr", [], None),
    ("3:1", "int", [3, 2, 1], None),
    ("1:3 * 2L", "int", [2, 4, 6], None),
    ("1:2 / 2L", "num", [0.5, 1.0], None),
    ("1 / 0", "num", [math.inf], None),
    ("-1 / 0", "num", [-math.inf], None),
    ("c(a = 1, b = 2) + 1", "num", [2.0, 3.0], ["a", "b"]),
    ("-c(1L, 2L)", "int", [-1, -2], None),
    ("-TRUE", "int", [-1], None),
    ("+5", "num", [5.0], None),
    ("(2)", "num", [2.0], None),
    ("I(2)", "num", [2.0], None),
    ("seq_len(3)", "int", [1, 2, 3], None),
    ('seq_along(c("a", "b"))', "int", [1, 2], None),
    ("as.character(c(1.5, 2))", "chr", ["1.5", "2"], None),
    ("as.character(c(TRUE, NA))", "chr", ["TRUE", None], None),
    ('as.numeric(c("1", "2.5"))', "num", [1.0, 2.5], None),
    ('toupper(c(a = "x"))', "chr", ["X"], ["a"]),
    ('tolower("AbC")', "chr", ["abc"], None),
    ("sort(c(3, NA, 1))", "num", [1.0, 3.0], None),
    ('length(c("a", "b", "c"))', "int", [3], None),
    ('c("a", "z") %in% c("a", "b")', "lgl", [True, False], None),
    ("!c(TRUE, NA)", "lgl", [False, None], None),
    ('c("a", "b") == "a"', "lgl", [True, False], None),
    ("c(1, 2) != 2L", "lgl", [True, False], None),
    ('nchar(c("ab", "abc"))', "int", [2, 3], None),
    ('sprintf("%s: %d", c("a", "b"), 1:2)', "chr", ["a: 1", "b: 2"], None),
    ('sprintf("%5.1f%%", 12.345)', "chr", [" 12.3%"], None),
    ('sprintf("%i", 3L)', "chr", ["3"], None),
    ('sprintf("%s", 1.5)', "chr", ["1.5"], None),
    ('names(c(a = 1, b = 2))', "chr", ["a", "b"], None),
    ("names(c(1, 2))", "null", [], None),
    ('setNames(1:2, c("x", "y"))', "int", [1, 2], ["x", "y"]),
    ("setNames(1:2, NULL)", "int", [1, 2], None),
    ('c(a = 1, b = 2)["b"]', "num", [2.0], ["b"]),
    ("c(10, 20, 30)[-1]", "num", [20.0, 30.0], None),
    ("c(10, 20, 30)[c(TRUE, FALSE, TRUE)]", "num", [10.0, 30.0], None),
    ("c(10, 20)[c(0, 2)]", "num", [20.0], None),
    ("c(10, 20)[3]", "num", [None], None),
    ('list(Low = "LOW", High = "HIGH")[["High"]]', "chr", ["HIGH"], None),
    ("c(10, 20)[[2]]", "num", [20.0], None),
    ("T", "lgl", [True], None),
    ("F", "lgl", [False], None),
    ("NULL", "null", [], None),
]


@pytest.mark.parametrize("src,kind,values,names", CASES, ids=[c[0] for c in CASES])
def test_a_constant_as_r_evaluates_it(src, kind, values, names):
    v = ev(src)
    assert v.kind == kind
    assert v.values == values
    assert v.names == names


def test_lists_and_their_helpers():
    v = ev('list(Low = "LOW", 2)')
    assert v.is_list and not v.is_character and not v.is_numeric
    assert v.names == ["Low", ""]
    assert [x.values for x in v.values] == [["LOW"], [2.0]]
    assert ev("list(1, 2)").names is None
    # c() of a list and a vector: a list
    m = ev('c(list(a = 1), b = "x")')
    assert m.kind == "list" and m.names == ["a", "b"]
    assert ev('c(x = "A", y = "B")').as_dict() == {"x": "A", "y": "B"}
    assert ev("c(1.5, NA, 3L)").strings() == ["1.5", None, "3"]
    assert ev("c(TRUE, FALSE)").strings() == ["TRUE", "FALSE"]
    assert len(NULL) == 0 and ev("1:4").is_numeric


def test_constants_given_by_the_canvas():
    cuts = RVec("num", [18.0, 65.0])
    assert ev("c(-Inf, cuts, Inf)", {"cuts": cuts}).values == [-math.inf, 18.0, 65.0, math.inf]


@pytest.mark.parametrize("src,why", [
    ("AGE", "object 'AGE' not found"),
    ("mean(x)", "could not find function mean"),
    ("function(x) x", "not a constant"),
    ('"a" + 1', "non-numeric"),
    ("c(1, 2)[[5]]", "out of bounds"),
    ("system('ls')", "could not find function system"),
])
def test_what_is_not_a_constant_is_refused_never_run(src, why):
    with pytest.raises(NotConstant, match=why):
        ev(src)
    assert try_evaluate(parse_one(src)) is None


def test_complex_numbers_are_not_constants_here():
    assert try_evaluate(parse_one("1i")) is None


@pytest.mark.parametrize("x,kw,want", [
    (1234567.891, {}, "1234568"),
    (0.1 + 0.2, {}, "0.3"),
    (1e-20, {}, "1e-20"),
    (1e-20, {"scientific": False}, "0.00000000000000000001"),
    (123456789012.0, {"scientific": False}, "123456789012"),
    (-2.5, {"scientific": False}, "-2.5"),
    (1 / 3, {"scientific": False}, "0.3333333"),
    (float("nan"), {}, "NA"),
    (None, {}, "NA"),
    (math.inf, {}, "Inf"),
    (-math.inf, {}, "-Inf"),
    (3.14159, {"digits": 3}, "3.14"),
])
def test_r_format_of_one_number(x, kw, want):
    assert r_format(x, **kw) == want


def test_sprintf_of_one_value():
    assert sprintf_("%%d %-4s|", ["ab"]) == "%d ab  |"
    assert sprintf_("%05.2f", [3.14159]) == "03.14"
    assert sprintf_("%e", [12345.678]) == "1.234568e+04"
