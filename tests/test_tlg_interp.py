# SPDX-License-Identifier: MIT
"""The R language in Zeal's interpreter (zeal/tlg/interp.py), as pasted code
uses it beyond the TLG Catalog's templates: loops, `break` and `next`,
`switch()`, closures and their environments (`<<-`), argument matching
(exact, partial, positional, `...`), defaults evaluated lazily, `tryCatch()`,
`on.exit()`, recursion, `Recall`, replacement functions (`names<-`), `if`
with NA. Each answer is R's (R 4.x)."""
import pytest

from zeal.tlg import vec as rv
from zeal.tlg.interp import new_interp
from zeal.tlg.vec import RError


@pytest.fixture()
def R():
    it = new_interp({})
    return lambda code: rv.py(it.run(code))


PROGRAMS = [
    # loops
    ("s <- 0; for (i in 1:10) { if (i %% 2 == 0) next; if (i > 7) break; s <- s + i }; s", 16.0),
    ("x <- c(); for (v in list(1, 'a', TRUE)) x <- c(x, class(v)); x", ["numeric", "character", "logical"]),
    ("n <- 0; for (i in seq_len(0)) n <- n + 1; n", 0.0),
    ("for (i in 1:3) {}; i", 3),
    # switch
    ("switch('b', a = 1, b = 2, 3)", 2.0),
    ("switch('z', a = 1, b = 2, 3)", 3.0),
    ("switch('a', a = , b = 'ab', 'other')", "ab"),
    ("switch(2, 'x', 'y', 'z')", "y"),
    ("switch(2, a = 'x', b = 'y')", "y"),
    ("is.null(switch(4, 'x', 'y'))", True),
    ("is.null(switch('z', a = 1))", True),
    # functions: defaults, lazy evaluation, matching
    ("f <- function(x, y = x * 2) { x <- 10; y }; f(1)", 20.0),
    ("f <- function(value, verbose = FALSE) value; f(verb = TRUE, 3)", 3.0),
    ("f <- function(a, b) a - b; f(b = 1, 5)", 4.0),
    ("f <- function(...) length(list(...)); f(1, 2, 3)", 3),
    ("f <- function(...) names(list(...)); f(a = 1, 2)", ["a", ""]),
    ("f <- function(x, ...) g(...); g <- function(y, z = 0) y + z; f(1, 2, z = 3)", 5.0),
    ("f <- function(x) missing(x); f()", True),
    ("f <- function(n) if (n <= 1) 1 else n * f(n - 1); f(5)", 120.0),
    ("f <- function() { return(1); 2 }; f()", 1.0),
    ("f <- function(x) invisible(x + 1); f(1)", 2.0),
    ("(function(x) x^2)(3)", 9.0),
    ("sq <- \\(x) x^2; sq(4)", 16.0),
    ("do.call(paste, list('a', 'b', sep = '-'))", "a-b"),
    ("Map(function(a, b) a + b, 1:2, 3:4) |> unlist()", [4, 6]),
    # closures and environments
    ("make <- function() { n <- 0; function() { n <<- n + 1; n } }; k <- make(); k(); k(); k()", 3.0),
    ("x <- 1; f <- function() { x <- 2; g <- function() x; g() }; f()", 2.0),
    ("x <- 1; f <- function() x <<- 5; f(); x", 5.0),
    ("f <- function() { y <<- 'global' }; f(); y", "global"),
    ("x <- 1; local({ x <- 2 }); x", 1.0),
    ("exists('nope')", False),
    ("a <- 1; exists('a')", True),
    ("assign('z', 9); z", 9.0),
    ("get('pi')", 3.141592653589793),
    ("x <- 1; f <- function() { x <<- 2; x }; f()", 2.0),
    ("is.finite(c(1, Inf, NA, -Inf))", [True, False, False, False]),
    ("is.infinite(c(1, Inf, NA, -Inf))", [False, True, False, True]),
    # conditions
    ("tryCatch(stop('boom'), error = function(e) conditionMessage(e))", "boom"),
    ("tryCatch(warning('w!'), warning = function(w) paste('caught', conditionMessage(w)))", "caught w!"),
    ("out <- c(); tryCatch({ out <- c(out, 'body') }, finally = { out <- c(out, 'finally') }); out", ["body", "finally"]),
    ("r <- try(sqrt(4), silent = TRUE); r", 2.0),
    ("r <- try(stop('bad'), silent = TRUE); as.character(r)", "Error : bad\n"),
    ("inherits(try(stop('x'), silent = TRUE), 'try-error')", True),
    ("tryCatch(message('note'), message = function(m) conditionMessage(m))", "note\n"),
    ("tryCatch({ warning('w'); 'reached' }, error = function(e) 'error')", "reached"),
    ("tryCatch(stop('e'), warning = function(w) 'w', error = function(e) class(e)[2])", "error"),
    ("tryCatch(tryCatch(warning('inner'), error = function(e) 'no'), warning = function(w) 'outer')", "outer"),
    ("n <- 0; tryCatch(stop('x'), error = function(e) n <<- 1, finally = n <<- n + 10); n", 11.0),
    ("warning('not caught'); 'goes on'", "goes on"),
    ("TRUE && NA", None),
    ("NA && FALSE", False),
    ("NA || TRUE", True),
    ("FALSE || NA", None),
    ("suppressWarnings(as.numeric('a'))", None),
    # if, NA, vectors of conditions
    ("if (length(integer(0))) 'some' else 'none'", "none"),
    ("x <- if (FALSE) 1; is.null(x)", True),
    ("ifelse(c(1, NA, 3) > 2, 'hi', 'lo')", ["lo", None, "hi"]),
    ("FALSE && stop('not evaluated')", False),
    ("TRUE || stop('not evaluated')", True),
    # replacement functions and indexing
    ("x <- 1:3; names(x) <- c('a', 'b', 'c'); x[['b']]", 2),
    ("x <- c(a = 1); x['b'] <- 2; names(x)", ["a", "b"]),
    ("x <- c(a = 1, b = 5); x['c'] <- 2; x", {"a": 1.0, "b": 5.0, "c": 2.0}),
    ("x <- 1:2; x['k'] <- 3L; names(x)", ["", "", "k"]),
    ("l <- list(a = 1, b = 2); l[['b']] <- NULL; names(l)", "a"),
    ("l <- list(); l$k <- 'v'; l[['n']] <- 2; names(l)", ["k", "n"]),
    ("x <- 1:5; x[x > 3] <- 0L; x", [1, 2, 3, 0, 0]),
    ("m <- list(a = list(b = 1)); m$a$b <- 2; m$a$b", 2.0),
    ("x <- 1:3; x[5] <- 9L; x", [1, 2, 3, None, 9]),
    ("l <- list(a = 1, b = 2); l$a <- NULL; names(l)", "b"),
    # vapply / sapply / lapply
    ("sapply(1:3, function(i) i * 10)", [10.0, 20.0, 30.0]),
    ("vapply(c('a', 'bb'), nchar, integer(1)) |> unname()", [1, 2]),
    ("unlist(lapply(list(a = 1, b = 2), function(v) v + 1))", {"a": 2.0, "b": 3.0}),
    ("Filter(function(v) v > 1, c(1, 2, 3))", [2.0, 3.0]),
    ("Reduce(`+`, 1:4)", 10),
]


@pytest.mark.parametrize("code,want", PROGRAMS, ids=[c for c, _ in PROGRAMS])
def test_a_program_gives_what_r_gives(R, code, want):
    got = R(code)
    if isinstance(want, float) and isinstance(got, float):
        assert got == pytest.approx(want)
    else:
        assert got == want


@pytest.mark.parametrize("code,msg", [
    ("stop('my message')", "my message"),
    ("undefined_fn(1)", 'could not find function "undefined_fn"'),
    ("f <- function(x) x; f(1, 2)", "unused argument"),
    ("f <- function(x) x; f(y = 2)", "unused argument"),
    ("f <- function(x) x; f()", "x"),
    ("nope + 1", "nope"),
    ("if (NA) 1", "missing value"),
    ("if (c(TRUE, FALSE)) 1", "length"),
    ("f <- function() f(); f()", "nested too deeply|infinite recursion|too deep"),
    ("1(2)", "non-function|attempt to apply"),
    # loops that may not end are refused (the host runs pasted code): for, or vectorised code
    ("i <- 0; while (TRUE) { i <- i + 1; if (i >= 5) break }; i", "`while` loops are not supported"),
    ("repeat { break }", "`repeat` loops are not supported"),
    ("f <- function() { on.exit(cat('bye')); 1 }; f()", 'could not find function "on.exit"'),
    ("c(TRUE, TRUE) && TRUE", "length = 2"),
    ("get('nope')", "object 'nope' not found"),
])
def test_an_error_says_what_r_says(R, code, msg):
    with pytest.raises(RError, match=msg):
        R(code)
