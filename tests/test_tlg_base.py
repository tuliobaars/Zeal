# SPDX-License-Identifier: MIT
"""R's base functions in Zeal's interpreter (zeal/tlg/lib/base.py), the
ones the TLG Catalog's templates do not call but R code pasted on the canvas
may: each against what R itself returns (R 4.x, worked out by hand)."""
import math

import numpy as np
import pandas as pd
import pytest

from zeal.tlg import vec as rv
from zeal.tlg.interp import new_interp
from zeal.tlg.vec import RError


@pytest.fixture(scope="module")
def R():
    df = pd.DataFrame({"ID": ["a", "a", "b", "c"], "AVAL": [1.0, 2.0, np.nan, 4.0], "ARM": ["X", "Y", "X", "Y"]})
    it = new_interp({"D": df})
    return lambda code: rv.py(it.run(code))


CASES = [
    # logic
    ("xor(TRUE, c(TRUE, FALSE))", [False, True]), ("isTRUE(c(TRUE, TRUE))", False), ("isTRUE(TRUE)", True),
    ("isFALSE(FALSE)", True), ("isFALSE(NA)", False), ("match(c('b', 'z'), c('a', 'b'))", [2, None]),
    ("match('z', 'a', nomatch = 0L)", 0), ("is.element(2, 1:3)", True),
    # making vectors
    ("vector('list', 2) |> length()", 2), ("character(2)", ["", ""]), ("numeric(2)", [0.0, 0.0]),
    ("logical(1)", False), ("integer(3)", [0, 0, 0]), ("identity(5)", 5.0), ("unlist(list(1, 2:3))", [1.0, 2.0, 3.0]),
    ("rep(c('a', 'b'), times = 2)", ["a", "b", "a", "b"]), ("rep(1:2, each = 2)", [1, 1, 2, 2]), ("rep_len(1:3, 5)", [1, 2, 3, 1, 2]),
    ("seq(2, 10, by = 4)", [2.0, 6.0, 10.0]), ("seq(0, 1, length.out = 3)", [0.0, 0.5, 1.0]), ("seq_len(3)", [1, 2, 3]),
    ("seq_along(c('x', 'y'))", [1, 2]), ("rev(1:3)", [3, 2, 1]),
    # types and attributes
    ("is.character('a')", True), ("is.logical(NA)", True), ("is.null(NULL)", True), ("is.factor(factor('a'))", True),
    ("is.data.frame(D)", True), ("is.function(sum)", True), ("inherits(D, 'data.frame')", True),
    ("class(1L)", "integer"), ("'data.frame' %in% class(D)", True), ("as.logical(c('TRUE', 'no', 'F'))", [True, None, False]),
    ("unname(c(a = 1))", 1.0), ("attr(structure(1, label = 'L'), 'label')", "L"), ("nrow(D)", 4), ("ncol(D)", 3),
    ("dim(D)", [4, 3]), ("levels(factor(c('b', 'a')))", ["a", "b"]), ("complete.cases(D)", [True, True, False, True]),
    ("as.vector(factor('x'))", "x"),
    # text
    ("sprintf('%05.1f|%d|%s|%3s', 3.14159, 7L, 'a', 'b')", "003.1|7|a|  b"), ("sprintf('%.0f%%', 12.5)", "12%"),
    ("sprintf('%s-%d', c('a', 'b'), 1:2)", ["a-1", "b-2"]), ("nchar(c('abc', ''))", [3, 0]),
    ("grep('b', c('ab', 'cd', 'bb'))", [1, 3]), ("grep('b', c('ab', 'cd'), value = TRUE)", "ab"),
    ("grepl('^a', c('ab', 'ba'))", [True, False]), ("sub('a', 'X', 'banana')", "bXnana"), ("gsub('a', 'X', 'banana')", "bXnXnX"),
    ("gsub('(\\\\w+)@', '\\\\1 at ', 'me@x')", "me at x"), ("gsub('.', '-', 'a.b', fixed = TRUE)", "a-b"),
    ("toupper('ab')", "AB"), ("tolower('AB')", "ab"), ("startsWith('ZEAL-1', 'ZEAL')", True), ("endsWith('x.csv', '.csv')", True),
    ("strsplit('a,b,c', ',')[[1]]", ["a", "b", "c"]), ("sQuote('x', FALSE)", "'x'"), ("trimws('  x ')", "x"),
    ("substr('abcdef', 2, 4)", "bcd"), ("paste0('a', 1:2, collapse = '+')", "a1+a2"),
    ("format(3.14159, nsmall = 2)", "3.14159"), ("format(2, nsmall = 2)", "2.00"), ("formatC(3.14159, digits = 2, format = 'f')", "3.14"),
    ("formatC(5, width = 3, flag = '0')", "005"),
    # numbers
    ("signif(123456, 2)", 120000.0), ("prod(1:4)", 24.0), ("median(c(5, 1, 3, NA), na.rm = TRUE)", 3.0), ("median(c(1, 2))", 1.5),
    ("min(c(3, 1, NA), na.rm = TRUE)", 1.0), ("range(c(3, 1, 2))", [1.0, 3.0]), ("pmin(c(1, 5), c(3, 2))", [1.0, 2.0]),
    ("which(c(FALSE, TRUE, NA, TRUE))", [2, 4]), ("which.max(c(1, 3, 2))", 2), ("which.min(c(4, 1, 1))", 2),
    ("quantile(1:5, 0.25, names = FALSE)", 2.0), ("quantile(c(1, 2, 3, 4), c(0.5, 0.9), type = 2, names = FALSE)", [2.5, 4.0]),
    ("IQR(1:5)", 2.0), ("round(qnorm(0.975), 4)", 1.96), ("round(pnorm(1.96), 4)", 0.975), ("round(pchisq(3.84, 1), 3)", 0.95),
    ("sort(c(3, 1, 2), decreasing = TRUE)", [3.0, 2.0, 1.0]), ("sort(c('b', 'a'))", ["a", "b"]), ("order(c(3, 1, 2))", [2, 3, 1]),
    ("order(c('a', 'b', 'a'), c(2, 1, 1))", [3, 1, 2]), ("rank(c(10, 30, 20, 20))", [1.0, 4.0, 2.5, 2.5]),
    ("duplicated(c(1, 2, 1))", [False, False, True]), ("tabulate(c(1, 2, 2, 5))", [1, 2, 0, 0, 1]),
    ("as.vector(table(c('a', 'b', 'a')))", [2, 1]), ("names(table(c('b', 'a', 'b')))", ["a", "b"]),
    ("tail(1:5, 2)", [4, 5]), ("head(letters, 3)", ["a", "b", "c"]), ("setdiff(1:5, c(2, 4))", [1, 3, 5]),
    ("union(c(1, 2), c(2, 3))", [1.0, 2.0, 3.0]), ("intersect(c('a', 'b'), c('b', 'c'))", "b"),
    ("findInterval(c(1.5, 3.2), c(0, 1, 2, 3))", [2, 4]),
    # functions
    ("unlist(Map(function(x, y) x + y, 1:2, 3:4))", [4, 6]), ("do.call(paste, list('a', 'b', sep = '-'))", "a-b"),
    ("Reduce(`+`, 1:4, accumulate = TRUE)", [1, 3, 6, 10]), ("Filter(function(x) x > 1, c(1, 2, 3))", [2.0, 3.0]),
    ("exists('D')", True), ("exists('nothing_here')", False), ("Negate(is.null)(1)", True),
    ("tryCatch(stop('boom'), error = function(e) conditionMessage(e))", "boom"), ("stopifnot(TRUE)", None),
    ("interaction(c('a', 'b'), c('x', 'y')) |> as.character()", ["a.x", "b.y"]),
    # dates
    ("as.numeric(difftime(as.Date('2024-03-01'), as.Date('2024-02-01'), units = 'days'))", 29.0),
    ("format(as.Date('2024-02-29') + 1)", "2024-03-01"), ("class(Sys.Date())", "Date"),
]


@pytest.mark.parametrize("code,want", CASES, ids=[c for c, _ in CASES])
def test_base_function_as_r_returns_it(R, code, want):
    got = R(code)
    if isinstance(want, float) and isinstance(got, float):
        assert math.isclose(got, want, rel_tol=1e-9, abs_tol=1e-9)
    else:
        assert got == want


@pytest.mark.parametrize("code,msg", [
    ("stopifnot(1 == 2)", "^1 == 2 is not TRUE$"), ("stopifnot(c(1, 2) > 1)", "are not all TRUE"), ("stop('my error')", "my error"), ("match.arg('z', c('a', 'b'))", "should be one of"),
    ("sprintf('%d', 1.5)", "invalid format"), ("seq(1, 10, by = -1)", "wrong sign"),
])
def test_errors_as_r_says_them(R, code, msg):
    with pytest.raises(RError, match=msg):
        R(code)
