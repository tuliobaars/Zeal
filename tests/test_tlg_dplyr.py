# SPDX-License-Identifier: MIT
"""dplyr and tidyr in Zeal's interpreter (zeal/tlg/lib/dplyr.py), the verbs
and helpers the TLG templates use little or not at all, as R code pasted on
the canvas uses them: each against what dplyr 1.1 / tidyr 1.3 return."""
import math

import numpy as np
import pandas as pd
import pytest

from zeal.tlg import vec as rv
from zeal.tlg.frame import DF
from zeal.tlg.interp import new_interp
from zeal.tlg.vec import RError


@pytest.fixture(scope="module")
def R():
    d = pd.DataFrame({"USUBJID": ["s1", "s1", "s2", "s3", "s3", "s3"], "ARM": ["A", "A", "B", "A", "A", "A"],
                      "AVISITN": [1, 2, 1, 1, 2, 3], "AVAL": [1.0, 2.0, np.nan, 4.0, 5.0, 6.0],
                      "BASE_X": [1.0, 1.0, 3.0, 4.0, 4.0, 4.0], "CHG_X": [0.0, 1.0, np.nan, 0.0, 1.0, 2.0]})
    it = new_interp({"D": d})

    def run(code):
        v = it.run(code)
        return v.to_pandas() if isinstance(v, DF) else rv.py(v)
    return run


def test_window_functions(R):
    out = R("D %>% group_by(USUBJID) %>% mutate(first = first(AVAL), last = last(AVAL), second = nth(AVAL, 2), "
            "k = row_number(), prev = lag(AVAL), nxt = lead(AVAL)) %>% ungroup()")
    s3 = out[out["USUBJID"] == "s3"]
    assert s3["first"].tolist() == [4.0, 4.0, 4.0] and s3["last"].tolist() == [6.0, 6.0, 6.0] and s3["second"].tolist() == [5.0] * 3
    assert s3["k"].tolist() == [1, 2, 3] and math.isnan(s3["prev"].iloc[0]) and s3["nxt"].tolist()[:2] == [5.0, 6.0]
    assert R("n_distinct(D$USUBJID)") == 3 and R("D %>% summarise(n = n_distinct(ARM)) %>% pull(n)") == 2


def test_selection_helpers_rename_relocate(R):
    assert list(R("D %>% select(ends_with('_X'))").columns) == ["BASE_X", "CHG_X"]
    assert list(R("D %>% select(contains('VIS'))").columns) == ["AVISITN"]
    assert list(R("D %>% select(matches('^A'))").columns) == ["ARM", "AVISITN", "AVAL"]
    assert list(R("D %>% rename(VISIT = AVISITN) %>% select(VISIT)").columns) == ["VISIT"]
    assert list(R("D %>% relocate(AVAL, .before = USUBJID)").columns)[:2] == ["AVAL", "USUBJID"]
    assert R("D %>% pull(ARM) %>% unique()") == ["A", "B"]
    assert R("D %>% mutate(k = ncol(pick(ARM, AVAL))) %>% pull(k)") == [2] * 6


def test_counts(R):
    assert R("D %>% add_count(USUBJID) %>% pull(n)") == [2, 2, 1, 3, 3, 3]
    t = R("D %>% group_by(ARM) %>% tally()")
    assert t.set_index("ARM")["n"].to_dict() == {"A": 5, "B": 1}


def test_tidyr_shapes_and_missing_values(R):
    long = R("D %>% select(USUBJID, AVISITN, BASE_X, CHG_X) %>% pivot_longer(c(BASE_X, CHG_X), names_to = 'what', values_to = 'v')")
    assert len(long) == 12 and set(long["what"]) == {"BASE_X", "CHG_X"}
    assert R("D %>% replace_na(list(AVAL = 0)) %>% pull(AVAL)") == [1.0, 2.0, 0.0, 4.0, 5.0, 6.0]
    assert len(R("D %>% drop_na(AVAL)")) == 5
    # fill: the last value seen, down the rows; within each subject it stays missing (nothing before it)
    assert R("D %>% fill(AVAL) %>% pull(AVAL)") == [1.0, 2.0, 2.0, 4.0, 5.0, 6.0]
    assert R("D %>% group_by(USUBJID) %>% fill(AVAL) %>% ungroup() %>% pull(AVAL)")[2] is None
    assert R("D %>% fill(AVAL, .direction = 'up') %>% pull(AVAL)")[2] == 4.0
    both = R("bind_cols(D %>% select(USUBJID), D %>% select(ARM))")
    assert list(both.columns) == ["USUBJID", "ARM"] and len(both) == 6


def test_the_language_for_loops_namespaces_and_super_assignment(R):
    assert R("s <- 0; for (i in 1:4) s <- s + i; s") == 10.0
    assert R("dplyr::n_distinct(c(1, 1, 2))") == 2
    assert R("k <- 1; f <- function() k <<- 5; f(); k") == 5.0
    with pytest.raises(RError, match="not an exported object"):
        R("dplyr::nothing_like_this(1)")
    with pytest.raises(RError, match="loops are not supported"):
        R("while (TRUE) 1")
