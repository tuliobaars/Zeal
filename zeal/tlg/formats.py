# SPDX-License-Identifier: MIT
"""formatters' format strings (rtables cells) and tern's format functions.

``format_value(x, "xx (xx.x%)")`` as formatters::format_value() does it:
sprintf rounding (IEC: round half to even on the binary value), ``NA`` for a
missing value, percentages multiplied by 100.
"""
from __future__ import annotations

import math
import re

NA_STR = "NA"


def _is_na(v):
    return v is None or (isinstance(v, float) and math.isnan(v))


def _num(v, d):
    if _is_na(v):
        return NA_STR
    if isinstance(v, float) and math.isinf(v):
        return "Inf" if v > 0 else "-Inf"
    return f"{float(v):.{d}f}"


def _xx(v):
    """'xx': the value as R prints it (integers plain, doubles 7 significant digits)."""
    if _is_na(v):
        return NA_STR
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if v.is_integer() and abs(v) < 1e15:
            return str(int(v))
        s = f"{v:.7g}"
        if "e" in s:
            m, e = s.split("e")
            e = int(e)
            return f"{m}e{'+' if e >= 0 else '-'}{abs(e):02d}"
        return s
    return str(v)


_PAT = re.compile(r"xx(\.x*)?")


def _dec(tok):
    m = re.fullmatch(r"xx(\.(x*))?", tok)
    if not m:
        return None
    if m.group(1) is None:
        return -1  # plain xx
    return len(m.group(2))


# single-value formats
def _single(v, fmt):
    if fmt == "xx":
        return _xx(v)
    if fmt == "xx.":
        return _num(v, 0)
    m = re.fullmatch(r"xx\.(x+)", fmt)
    if m:
        return _num(v, len(m.group(1)))
    m = re.fullmatch(r"xx(?:\.(x+))?%", fmt)
    if m:
        if _is_na(v):
            return NA_STR
        return _num(v * 100, len(m.group(1) or "")) + "%"
    if fmt == "x.xxxx | (<0.0001)":
        if _is_na(v):
            return NA_STR
        return "<0.0001" if v < 0.0001 else f"{v:.4f}"
    if fmt == "(N=xx)":
        return f"(N={_xx(v)})"
    if fmt == "N=xx":
        return f"N={_xx(v)}"
    if fmt == "xx.x (xx.x%)" or fmt == "xx (xx.x%)":
        pass
    return None


def format_value(x, fmt, na_str=NA_STR):
    """A cell's text: x a number or a sequence of numbers; fmt a format string,
    a Python callable, or None (as.character)."""
    if x is None:
        return ""
    if callable(fmt):
        return fmt(x)
    vals = list(x) if isinstance(x, (list, tuple)) else [x]
    if fmt is None:
        if len(vals) == 1:
            v = vals[0]
            return na_str if _is_na(v) else (_xx(v) if not isinstance(v, str) else v)
        return ", ".join(na_str if _is_na(v) else _xx(v) for v in vals)
    if len(vals) == 1:
        s = _single(vals[0], fmt)
        if s is not None:
            return na_str if (s == NA_STR) else s
    # multi-value: replace each token in order
    if all(_is_na(v) for v in vals) and len(vals) > 0:
        return na_str
    if fmt == "xx (xx.x%)" or fmt == "xx (xx%)" or fmt == "xx (xx.xx%)" or fmt == "xx. (xx.x%)":
        d = {"xx (xx.x%)": 1, "xx (xx%)": 0, "xx (xx.xx%)": 2, "xx. (xx.x%)": 1}[fmt]
        n = vals[0]
        p = vals[1] if len(vals) > 1 else None
        return f"{_xx(n) if fmt != 'xx. (xx.x%)' else _num(n, 0)} ({_num(p * 100 if not _is_na(p) else p, d)}%)"
    if fmt == "xx / xx (xx.x%)":
        num, den = vals[0], vals[1]
        p = vals[2] if len(vals) > 2 else (num / den if den else float("nan"))
        return f"{_xx(num)}/{_xx(den)} ({_num(p * 100, 1)}%)" if not _is_na(p) else f"{_xx(num)}/{_xx(den)} (NA%)"
    if fmt == "xx.xx (xx.xx - xx.xx)":
        return f"{_num(vals[0], 2)} ({_num(vals[1], 2)} - {_num(vals[2], 2)})"
    if fmt == "xx.x to xx.x":
        return f"{_num(vals[0], 1)} to {_num(vals[1], 1)}"
    out = []
    i = 0
    k = 0
    for m in re.finditer(r"xx(?:\.x*)?", fmt):
        out.append(fmt[i:m.start()])
        tok = m.group(0)
        d = _dec(tok)
        v = vals[k] if k < len(vals) else None
        k += 1
        if tok == "xx.":
            out.append(_num(v, 0))
        elif d == -1:
            out.append(_xx(v))
        else:
            out.append(_num(v, d))
        i = m.end()
    out.append(fmt[i:])
    s = "".join(out)
    # percentages in the format: the values are fractions
    return s


def fmt_count_fraction(x):
    """tern::format_count_fraction(): "xx (xx.x%)"; 0 shows "0"."""
    n, p = x[0], x[1]
    if _is_na(n):
        return NA_STR
    if n == 0:
        return "0"
    return f"{_xx(n)} ({_num(p * 100, 1)}%)"


def fmt_count_fraction_fixed_dp(x):
    """tern::format_count_fraction_fixed_dp(): as above; 100% without decimals."""
    n, p = x[0], x[1]
    if _is_na(n):
        return NA_STR
    if n == 0:
        return "0"
    if p == 1:
        return f"{_xx(n)} (100%)"
    return f"{_xx(n)} ({_num(p * 100, 1)}%)"


def fmt_fraction(x):
    """tern::format_fraction(): "num/denom (xx.x%)"."""
    num, den = x[0], x[1]
    if _is_na(num) or _is_na(den):
        return NA_STR
    if den == 0:
        return f"{_xx(num)}/{_xx(den)}"
    return f"{_xx(num)}/{_xx(den)} ({_num(num / den * 100, 1)}%)"


def fmt_fraction_fixed_dp(x):
    num, den = x[0], x[1]
    if den == 0 or _is_na(den):
        return f"{_xx(num)}/{_xx(den)}"
    if num == den:
        return f"{_xx(num)}/{_xx(den)} (100%)"
    return f"{_xx(num)}/{_xx(den)} ({_num(num / den * 100, 1)}%)"


def fmt_xx_sig(digits):
    def f(x):
        v = x[0] if isinstance(x, (list, tuple)) else x
        if _is_na(v):
            return NA_STR
        return f"{v:.{digits}g}"
    return f


def fmt_auto(v, digits=1):
    return _num(v, digits)
