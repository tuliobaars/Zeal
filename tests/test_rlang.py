# SPDX-License-Identifier: MIT
"""R read and written by Python: the parser, R's deparse(), constants."""
import math

import pytest

from zeal.r import ParseError, parse, parse_one, text
from zeal.r.deparse import deparse, format_real
from zeal.r.values import evaluate, NotConstant
from golden_util import gold


def test_every_argument_of_every_template_round_trips():
    """2,919 argument values and code blocks: parse, then deparse, gives R's own text."""
    vals = []
    for g in gold().values():
        for n in g["graph"]["nodes"]:
            vals += [a["value"] for a in n.get("args", []) if "value" in a]
            if n.get("code"):
                vals.append(n["code"])
    assert len(vals) == 2919
    bad = [v for v in vals if text(parse_one(v)) != v]
    assert bad == []


@pytest.mark.parametrize("code,expected", [
    ("-2^2", "-2^2"), ("a/b", "a/b"), ("a * b", "a * b"), ("x$y", "x$y"), ("x$f(y)", "x$f(y)"),
    ("pkg::f(x)", "pkg::f(x)"), ("a:b", "a:b"), ("!a %in% b", "!a %in% b"), ("x |> f(y)", "f(x, y)"),
    ("\\(x) x + 1", "function(x) x + 1"), ("a -> b", "b <- a"), ("~x", "~x"), ("y ~ x + z", "y ~ x + z"),
    ("x[, 1]", "x[, 1]"), ("x[[\"a\"]]", "x[[\"a\"]]"), ("d[d$x > 1, c(\"a\"), drop = FALSE]", "d[d$x > 1, c(\"a\"), drop = FALSE]"),
    ("`my var` + 1", "`my var` + 1"), ("f(`a b` = 1)", "f(`a b` = 1)"), ("1e5", "1e+05"), ("100000", "1e+05"),
    ("123456", "123456"), ("0.0001", "1e-04"), ("0.001", "0.001"), ("1L", "1L"), ("0x10", "16"),
    ("'single'", "\"single\""), ('"tab\\there"', '"tab\\there"'), ('r"(raw \\ string)"', '"raw \\\\ string"'),
    ("if (a) b else c", "if (a) b else c"), ("function(x, y = 2) x", "function(x, y = 2) x"),
    ("NA_character_", "NA_character_"), ("Inf", "Inf"), ("TRUE", "TRUE"), ("NULL", "NULL"),
])
def test_deparse_like_r(code, expected):
    assert text(parse_one(code)) == expected


def test_braces_and_if_inside_them():
    assert deparse(parse_one("{\n  x <- 1\n  if (a) y else z\n}")) == ["{", "    x <- 1", "    if (a) ", "        y", "    else z", "}"]


def test_long_calls_break_after_a_comma_as_r_does():
    args = ", ".join(f'a{i} = "{"x" * 40}"' for i in range(12))
    lines = text(parse_one(f"list({args})")).split("\n")
    assert len(lines) == 2 and lines[0].endswith(", ") and lines[1].startswith("    ")


@pytest.mark.parametrize("x,s", [(1 / 3, "0.333333333333333"), (2.5e16, "2.5e+16"), (1e15, "1e+15"), (-0.5, "-0.5"),
                                 (100, "100"), (1e-20, "1e-20")])
def test_format_real(x, s):
    assert format_real(x) == s


@pytest.mark.parametrize("bad", ["f(", "x <- ", "a b", "`unclosed", "1 +* 2"])
def test_parse_errors(bad):
    with pytest.raises(ParseError):
        parse_one(bad)


def test_comments_and_lines():
    p = parse("# a note\nx <- 1 # inline\n\ny <- f(\n  2\n)\n")
    assert [(s.line1, s.line2) for s in p.statements] == [(2, 2), (4, 6)]
    assert p.comments == [(1, "# a note"), (2, "# inline")]


@pytest.mark.parametrize("code,values,names", [
    ('c(a = 1, b = c(2, 3))', [1.0, 2.0, 3.0], ["a", "b1", "b2"]),
    ('setNames(c("x", "y"), c("A", "B"))', ["x", "y"], ["A", "B"]),
    ('paste0("SMQ", 1:2)', ["SMQ1", "SMQ2"], None),
    ('rev(c("a", "b"))', ["b", "a"], None),
    ('c(-Inf, 18, Inf)', [-math.inf, 18.0, math.inf], None),
])
def test_constants(code, values, names):
    v = evaluate(parse_one(code))
    assert v.values == values and v.names == names


@pytest.mark.parametrize("code", ["AGE + 1", "mean(x)", "system('ls')", "y ~ x"])
def test_only_constants_are_evaluated(code):
    with pytest.raises(NotConstant):
        evaluate(parse_one(code))


# ---- R constants evaluated (zeal.r.values): what the code deck reads of an argument without R ------------

from zeal.r.parse import parse_one  # noqa: E402
from zeal.r.values import NotConstant, evaluate, try_evaluate  # noqa: E402


@pytest.mark.parametrize("code,kind,values,names", [
    ("c(a = 1, b = 2) * 2", "num", [2.0, 4.0], ["a", "b"]),
    ("1:3 + 1L", "int", [2, 3, 4], None),
    ("c(1, NA) - 1", "num", [0.0, None], None),
    ("10 / c(2, 4)", "num", [5.0, 2.5], None),
    ("-c(1L, 2L)", "int", [-1, -2], None),
    ("3:1", "int", [3, 2, 1], None),
    ("c('a', 'b') == 'a'", "lgl", [True, False], None),
    ("c(1, 2) != 2", "lgl", [True, False], None),
    ("!c(TRUE, NA)", "lgl", [False, None], None),
    ("c('x', 'y') %in% c('y')", "lgl", [False, True], None),
    ("unique(c(1, 2, 2, 3, 1))", "num", [1.0, 2.0, 3.0], None),
    ("rev(c(a = 1, b = 2))", "num", [2.0, 1.0], ["b", "a"]),
    ("setdiff(c('a', 'b', 'c'), 'b')", "chr", ["a", "c"], None),
    ("union(c(1, 2), c(2, 3))", "num", [1.0, 2.0, 3.0], None),
    ("intersect(1:5, c(2, 9))", "num", [2.0], None),
    ("paste('A', 1:2)", "chr", ["A 1", "A 2"], None),
    ("paste0('x', c('a', 'b'), collapse = '+')", "chr", ["xa+xb"], None),
    ("paste(c('a', NA), sep = '-')", "chr", ["a", "NA"], None),
    ("seq_len(3)", "int", [1, 2, 3], None),
    ("seq_along(c('a', 'b'))", "int", [1, 2], None),
    ("as.character(c(1.5, 2))", "chr", ["1.5", "2"], None),
    ("as.numeric(c(1L, NA))", "num", [1.0, None], None),
    ("toupper(c('a', 'B'))", "chr", ["A", "B"], None),
    ("sort(c(3, 1, NA, 2))", "num", [1.0, 2.0, 3.0], None),
    ("length(c(1, 2, 3))", "int", [3], None),
    ("nchar(c('abc', ''))", "int", [3, 0], None),
    ("sprintf('%s = %d', c('n', 'm'), 3L)", "chr", ["n = 3", "m = 3"], None),
    ("sprintf('%.1f%%', 12.345)", "chr", ["12.3%"], None),
    ("c(x = 1, y = 2)['y']", "num", [2.0], ["y"]),
])
def test_constants_are_evaluated_like_r(code, kind, values, names):
    v = evaluate(parse_one(code))
    assert (v.kind, v.values) == (kind, values)
    if names is not None:
        assert v.names == names


def test_what_is_not_a_constant_is_said():
    with pytest.raises(NotConstant):
        evaluate(parse_one("mean(AGE)"))
    assert try_evaluate(parse_one("ADSL$AGE + 1")) is None
    assert evaluate(parse_one("n + 1"), {"n": evaluate(parse_one("2L"))}).values == [3]
