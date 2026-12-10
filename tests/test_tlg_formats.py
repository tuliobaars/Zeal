# SPDX-License-Identifier: MIT
"""rtables' format strings and tern's format functions (zeal/tlg/formats.py),
as formatters::format_value() and tern write them."""
import math

import pytest

from zeal.tlg import formats as F

NA = float("nan")


@pytest.mark.parametrize("x,fmt,want", [
    (3, "xx", "3"), (2.5, "xx", "2.5"), (1 / 3, "xx", "0.3333333"), (1e-8, "xx", "1e-08"), (True, "xx", "TRUE"),
    (2.45, "xx.", "2"), (2.46, "xx.x", "2.5"), (2.4567, "xx.xx", "2.46"), (0.123, "xx%", "12%"), (0.1234, "xx.x%", "12.3%"),
    (0.00001, "x.xxxx | (<0.0001)", "<0.0001"), (0.0123, "x.xxxx | (<0.0001)", "0.0123"), (12, "(N=xx)", "(N=12)"), (12, "N=xx", "N=12"),
    ([3, 0.25], "xx (xx.x%)", "3 (25.0%)"), ([3, 0.25], "xx (xx%)", "3 (25%)"), ([3, 0.2512], "xx (xx.xx%)", "3 (25.12%)"),
    ([3.0, 0.25], "xx. (xx.x%)", "3 (25.0%)"), ([1, 4], "xx / xx (xx.x%)", "1/4 (25.0%)"), ([1, 4, 0.5], "xx / xx (xx.x%)", "1/4 (50.0%)"),
    ([0, 0], "xx / xx (xx.x%)", "0/0 (NA%)"), ([1.234, 0.5, 2.1], "xx.xx (xx.xx - xx.xx)", "1.23 (0.50 - 2.10)"),
    ([1.26, 9.81], "xx.x to xx.x", "1.3 to 9.8"), ([1.2, 3.45], "xx.x (xx.xx)", "1.2 (3.45)"), ([2, 7], "xx - xx", "2 - 7"),
    (NA, "xx.x", "NA"), ([NA, NA], "xx.x (xx.x)", "NA"), (None, "xx", ""), ("text", None, "text"), ([1, 2], None, "1, 2"),
    (NA, None, "NA"), (float("inf"), "xx.x", "Inf"), (-float("inf"), "xx.x", "-Inf"),
])
def test_format_value(x, fmt, want):
    assert F.format_value(x, fmt) == want


def test_na_string_and_callables():
    assert F.format_value(NA, "xx.x", na_str="-") == "-"
    assert F.format_value([2, 0.5], lambda v: f"<{v[0]}>") == "<2>"


@pytest.mark.parametrize("fn,x,want", [
    (F.fmt_count_fraction, [3, 0.5], "3 (50.0%)"), (F.fmt_count_fraction, [0, 0], "0"), (F.fmt_count_fraction, [NA, 0.1], "NA"),
    (F.fmt_count_fraction_fixed_dp, [4, 1.0], "4 (100%)"), (F.fmt_count_fraction_fixed_dp, [2, 0.5], "2 (50.0%)"),
    (F.fmt_count_fraction_fixed_dp, [0, 0], "0"), (F.fmt_count_fraction_fixed_dp, [NA, 1], "NA"),
    (F.fmt_fraction, [1, 3], "1/3 (33.3%)"), (F.fmt_fraction, [1, 0], "1/0"), (F.fmt_fraction, [NA, 3], "NA"),
])
def test_tern_format_functions(fn, x, want):
    assert fn(x) == want


def test_r_prints_numbers_as_r_does():
    assert F._xx(1e20) == "1e+20" and F._xx(123456.7) == "123456.7" and F._xx(-0.5) == "-0.5"
    assert F._dec("xx") == -1 and F._dec("xx.xx") == 2 and F._dec("yy") is None
    assert math.isnan(NA) and F._is_na(None) and F._is_na(NA) and not F._is_na(0)
