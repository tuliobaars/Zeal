# SPDX-License-Identifier: MIT
"""Zeal's R interpreter and its vectors (zeal.tlg.interp, zeal.tlg.vec):
R's semantics the templates rely on, and what it refuses to run."""
import math

import numpy as np
import pandas as pd
import pytest

from zeal.tlg import vec as rv
from zeal.tlg.frame import DF
from zeal.tlg.interp import new_interp
from zeal.tlg.rng import RRandom
from zeal.tlg.vec import RError


@pytest.fixture()
def R():
    df = pd.DataFrame({"ID": ["a", "a", "b", "c", "c", "c"], "ARM": ["X", "X", "Y", "X", "X", "X"],
                       "AVAL": [1.0, 2.0, np.nan, 4.0, 5.0, 6.0], "FL": ["Y", "N", "Y", "Y", None, "Y"]})
    df.attrs["labels"] = {"AVAL": "Analysis Value"}
    it = new_interp({"D": df})
    return lambda code: it.run(code)


def py(x):
    return rv.py(x)


# -- vectors ----------------------------------------------------------------------------------
def test_na_propagates_and_logic_is_three_valued(R):
    assert py(R("c(1, NA, 3) + 1")) == [2.0, None, 4.0]
    assert py(R("NA & FALSE")) is False and py(R("NA | TRUE")) is True and py(R("NA & TRUE")) is None
    assert py(R("c(1L, 2L) + 1L")) == [2, 3] and R("c(1L, 2L) + 1L").t == "int"
    assert R("5L / 2L").t == "num" and py(R("5L %/% 2L")) == 2 and py(R("-7 %% 3")) == 2.0
    assert py(R('c("a", NA) == "a"')) == [True, None]


def test_as_character_has_rs_digits(R):
    assert py(R("as.character(c(1, 0.1 + 0.2, 1/3, 1e5, 123456.7))")) == ["1", "0.3", "0.333333333333333", "1e+05", "123456.7"]
    assert py(R("paste(1:3, c('a', NA, 'c'), sep = '-')")) == ["1-a", "2-NA", "3-c"]


def test_factors(R):
    assert py(R('levels(factor(c("b", "a", "b")))')) == ["a", "b"]
    assert py(R('as.integer(factor(c("b", "a"), levels = c("b", "a")))')) == [1, 2]
    assert py(R('factor(c("x", "y"), levels = c("x", "y"), labels = c("X", "Y")) == "Y"')) == [False, True]
    assert py(R('levels(droplevels(factor(c("a", "b"))[1]))')) == "a"
    assert py(R('levels(cut(c(1, 5, 10), breaks = c(0, 5, Inf), labels = c("low", "high")))')) == ["low", "high"]
    assert py(R('as.character(cut(c(0, 5, 10), breaks = c(0, 5, 10), right = FALSE))')) == ["[0,5)", "[5,10)", None]


def test_rs_random_numbers_bit_for_bit():
    """set.seed() / sample() / runif() as R (>= 3.6, Mersenne-Twister, rejection sampling)."""
    r = RRandom(1)
    assert r.sample(10, 1) == [9]
    r.set_seed(42)
    assert r.sample(10, 10) == [1, 5, 10, 8, 2, 4, 6, 9, 7, 3]
    r.set_seed(123)
    assert r.sample(100, 5) == [31, 79, 51, 14, 67]
    r.set_seed(1)
    assert [round(x, 7) for x in r.runif(3)] == [0.2655087, 0.3721239, 0.5728534]


# -- the language -------------------------------------------------------------------------------
def test_closures_pipes_and_replacement(R):
    assert py(R("f <- function(x, y = x * 2) x + y; f(3)")) == 9.0
    assert py(R("add <- function(n) function(x) x + n; add(10)(5)")) == 15.0
    assert py(R("c(1, 4, 9) %>% sqrt()")) == [1.0, 2.0, 3.0]
    assert py(R("c(1, 4, 9) |> sqrt()")) == [1.0, 2.0, 3.0]
    assert py(R('x <- c(a = 1, b = 2); x["b"] <- 20; x')) == {"a": 1.0, "b": 20.0}
    assert py(R("l <- list(); l$k <- 3; l$k")) == 3.0
    assert py(R("sapply(1:3, function(i) i^2)")) == [1.0, 4.0, 9.0]
    assert py(R("sapply(1:3, \\(i) i + 1)")) == [2.0, 3.0, 4.0]
    assert py(R("if (length(1:3) > 2) 'yes' else 'no'")) == "yes"
    assert py(R("switch('b', a = 1, b = 2)")) == 2.0


def test_data_masking_and_pronouns(R):
    out = R('D %>% filter(FL == "Y", !is.na(AVAL)) %>% mutate(TWO = AVAL * 2, THREE = TWO + AVAL)')
    assert py(out.col("THREE")) == [3.0, 12.0, 18.0]
    assert out.label("AVAL") == "Analysis Value"  # labels go through the verbs
    out = R('D %>% mutate(.data[["AVAL"]] + 1)')
    assert out.nrow == 6
    v = "NEW"
    del v
    assert R('nm <- "NEW"; D %>% mutate(!!nm := 1)').has("NEW")


def test_grouped_verbs(R):
    s = R("D %>% group_by(ID) %>% summarise(n = n(), m = mean(AVAL, na.rm = TRUE), .groups = 'drop')")
    assert py(s.col("ID")) == ["a", "b", "c"] and py(s.col("n")) == [2, 1, 3] and py(s.col("m"))[2] == 5.0
    assert py(s.col("m"))[1] is None  # NaN (no value): Zeal does not tell NaN from NA
    m = R("D %>% group_by(ID) %>% mutate(k = row_number(), tot = sum(AVAL)) %>% ungroup()")
    assert py(m.col("k")) == [1, 2, 1, 1, 2, 3]
    c = R('D %>% count(ARM, name = "N")')
    assert py(c.col("N")) == [5, 1]
    assert py(R("D %>% distinct(ID) %>% pull(ID)")) == ["a", "b", "c"]
    assert py(R("D %>% slice_max(AVAL, n = 1, by = ID, with_ties = FALSE) %>% pull(AVAL)")) == [2.0, 6.0]


def test_joins_and_reshaping(R):
    j = R('left_join(D, tibble(ID = c("a", "c"), Z = c(10, 30)), by = "ID")')
    assert j.nrow == 6 and py(j.col("Z"))[2] is None
    assert R('semi_join(D, tibble(ID = "b"), by = "ID")').nrow == 1
    assert R('anti_join(D, tibble(ID = "b"), by = "ID")').nrow == 5
    w = R('D %>% mutate(K = paste0("v", row_number())) %>% select(ID, K, AVAL) %>% pivot_wider(names_from = K, values_from = AVAL)')
    assert w.names[:2] == ["ID", "v1"] and w.nrow == 3
    b = R('bind_rows(tibble(A = 1), tibble(B = "x"))')
    assert b.names == ["A", "B"] and b.nrow == 2


def test_what_is_not_run():
    """Only the runtime's pure functions exist: no system, files, eval(parse()), loops without bound."""
    it = new_interp({})
    for code in ['system("echo x")', 'file.remove("x")', 'eval(parse(text = "1"))', 'readLines("/etc/passwd")',
                 'Sys.setenv(A = 1)', 'while (TRUE) 1', 'repeat 1', 'source("x.R")', 'download.file("http://x", "y")']:
        with pytest.raises(RError):
            it.run(code)
    with pytest.raises(RError, match="too deeply"):
        it.run("f <- function(n) f(n + 1); f(1)")


def test_frames_round_trip_pandas():
    df = pd.DataFrame({"A": pd.Categorical(["x", None, "y"], categories=["y", "x"]), "B": pd.array([1, None, 3], dtype="Int64"),
                       "C": [True, False, None], "D": pd.to_datetime(["2024-01-02", None, "2024-03-04"]), "E": ["u", None, "w"]})
    d = DF.from_pandas(df)
    assert [d.cols[k].t for k in "ABCDE"] == ["fct", "int", "lgl", "date", "chr"]
    back = d.to_pandas()
    assert list(back["A"].cat.categories) == ["y", "x"] and back["B"].isna().tolist() == [False, True, False]
    assert str(back["D"].iloc[2].date()) == "2024-03-04"
