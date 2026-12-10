# SPDX-License-Identifier: MIT
"""Unit tests for the pure-Python R-literal reader/writer."""
from __future__ import annotations

import math

import pytest

from zeal_sdtm import rlit


@pytest.mark.parametrize(
    "text,expected",
    [
        ('"ACTARM"', "ACTARM"),
        ("'single'", "single"),
        ("45", 45),
        ("2L", 2),
        ("3.5", 3.5),
        ("-1.25e2", -125.0),
        ("TRUE", True),
        ("FALSE", False),
        ("NULL", None),
        ("NA", None),
        ('c("A", "B")', ["A", "B"]),
        ('c(USA = "North America", GBR = "Europe")', {"USA": "North America", "GBR": "Europe"}),
        ("list(a = 1, b = TRUE)", {"a": 1, "b": True}),
        ("AGE", "AGE"),
        ("`Age group`", "Age group"),
        ("", None),
        (None, None),
    ],
)
def test_read_and_to_python(text, expected):
    assert rlit.to_python(rlit.read(text)) == expected


def test_na_real_and_roundtrip():
    assert math.isnan(rlit.read("NA_real_"))
    for val in [None, True, False, 45, 2.5, "hello", ["A", "B"], {"USA": "North America"}]:
        encoded = rlit.write(val)
        assert rlit.to_python(rlit.read(encoded)) == val
    assert rlit.write(rlit.Sym("Age group")) == "`Age group`"
    assert rlit.strings('c("X", "Y")') == ["X", "Y"]
    assert rlit.strings('"X"') == ["X"]
    assert rlit.strings("seq(1, 5)") is None


@pytest.mark.parametrize("bad", ["seq(40, 70, by = 10)", '"unterminated', "1 + 2", "`unterminated", "c(1, 2"])
def test_rejects_non_literal_r_code(bad):
    with pytest.raises(rlit.RLiteralError):
        rlit.read(bad)
