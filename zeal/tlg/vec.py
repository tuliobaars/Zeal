# SPDX-License-Identifier: MIT
"""R's atomic vectors on numpy: the values the TLG runtime computes with.

    V(t, a, na, names, levels, attrs)

    t       lgl int num chr fct date dttm list
    a       the values (numpy): bool, int64, float64, object (str), int64 codes
            (fct, 0-based), float64 days (date) or seconds (dttm), object (list)
    na      the NA mask (bool array)
    names   the element names, or None
    levels  a factor's levels
    attrs   other attributes (label)

R's semantics where the templates depend on them: NA propagates through
arithmetic and comparisons, ``&``/``|`` are three-valued, a factor compares
by its labels, vectors recycle, integer arithmetic stays integer (except
``/`` and ``^``), ``as.character()`` of a double has 15 significant digits.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from ..r.deparse import format_real

ORDER = {"lgl": 0, "int": 1, "num": 2, "chr": 3, "list": 4}
EPOCH = np.datetime64("1970-01-01", "D")


class RError(Exception):
    """An error of the R code (R's stop()): the message the user sees."""


class V:
    __slots__ = ("t", "a", "na", "names", "levels", "attrs")

    def __init__(self, t, a, na=None, names=None, levels=None, attrs=None):
        self.t = t
        self.a = a
        if na is None:
            if t in ("num", "date", "dttm"):
                na = np.isnan(a) if len(a) else np.zeros(0, bool)
            else:
                na = np.zeros(len(a), bool)
        self.na = na
        self.names = names
        self.levels = levels
        self.attrs = attrs if attrs is not None else {}

    # -- basics ------------------------------------------------------------
    def __len__(self):
        return len(self.a)

    def __repr__(self):
        vals = self.to_list()[:8]
        return f"V<{self.t}>{vals}{'...' if len(self) > 8 else ''}"

    @property
    def label(self):
        return self.attrs.get("label")

    def copy(self, **kw):
        d = dict(t=self.t, a=self.a, na=self.na, names=self.names, levels=self.levels, attrs=dict(self.attrs))
        d.update(kw)
        return V(**d)

    def is_numeric(self):
        return self.t in ("int", "num")

    def get(self, i):
        """The i-th value as Python (None for NA)."""
        if self.na[i]:
            return None
        x = self.a[i]
        if self.t == "lgl":
            return bool(x)
        if self.t == "int":
            return int(x)
        if self.t in ("num",):
            return float(x)
        if self.t == "fct":
            return self.levels[int(x)]
        if self.t == "date":
            return str(EPOCH + np.timedelta64(int(math.floor(x)), "D"))
        if self.t == "dttm":
            return str(np.datetime64(int(x), "s")).replace("T", " ")
        return x

    def to_list(self):
        return [self.get(i) for i in range(len(self))]

    def strings(self):
        """as.character(), as Python strings (None for NA)."""
        return as_character(self).to_list()

    def scalar(self):
        if len(self) == 0:
            return None
        return self.get(0)

    def take(self, idx):
        """x[idx] with 0-based positions; -1 (or out of range) gives NA."""
        idx = np.asarray(idx, dtype=np.int64)
        n = len(self)
        bad = (idx < 0) | (idx >= n)
        safe = np.where(bad, 0, idx) if n else np.zeros(len(idx), np.int64)
        if n:
            a = self.a[safe]
            na = self.na[safe] | bad
        else:
            a = np.array([na_value(self.t)] * len(idx), dtype=self.a.dtype if len(self.a) else _dtype(self.t))
            na = np.ones(len(idx), bool)
        if bad.any():
            a = a.copy()
            if self.t in ("num", "date", "dttm"):
                a[bad] = np.nan
            elif self.t == "fct":
                a[bad] = -1
        names = None
        if self.names is not None:
            names = [self.names[i] if not b else "<NA>" for i, b in zip(safe.tolist(), bad.tolist())]
        return V(self.t, a, na, names, self.levels, dict(self.attrs))

    def where(self, mask):
        mask = np.asarray(mask, bool)
        return self.take(np.nonzero(mask)[0])


def _dtype(t):
    return {"lgl": bool, "int": np.int64, "num": np.float64, "chr": object, "fct": np.int64,
            "date": np.float64, "dttm": np.float64, "list": object}[t]


def na_value(t):
    return {"lgl": False, "int": 0, "num": np.nan, "chr": "", "fct": -1, "date": np.nan,
            "dttm": np.nan, "list": None}[t]


# -- constructors ---------------------------------------------------------------
def lgl(values, names=None):
    vals = list(values)
    na = np.array([v is None or (isinstance(v, float) and math.isnan(v)) for v in vals], bool)
    a = np.array([bool(v) if not m else False for v, m in zip(vals, na)], bool)
    return V("lgl", a, na, names)


def int_(values, names=None):
    vals = list(values)
    na = np.array([v is None or (isinstance(v, float) and math.isnan(v)) for v in vals], bool)
    a = np.array([int(v) if not m else 0 for v, m in zip(vals, na)], np.int64)
    return V("int", a, na, names)


def num(values, names=None):
    vals = list(values)
    a = np.array([np.nan if v is None else float(v) for v in vals], np.float64)
    return V("num", a, None, names)


def chr_(values, names=None):
    vals = list(values)
    na = np.array([v is None for v in vals], bool)
    a = np.empty(len(vals), object)
    for i, v in enumerate(vals):
        a[i] = "" if v is None else str(v)
    return V("chr", a, na, names)


def fct(values, levels=None, names=None):
    vals = list(values)
    if levels is None:
        levels = sorted({v for v in vals if v is not None}, key=sort_key_str)
    pos = {l: i for i, l in enumerate(levels)}
    codes = np.array([pos.get(v, -1) if v is not None else -1 for v in vals], np.int64)
    return V("fct", codes, codes < 0, names, list(levels))


def list_v(values, names=None):
    a = np.empty(len(values), object)
    for i, v in enumerate(values):
        a[i] = v
    return V("list", a, np.zeros(len(values), bool), names)


def empty(t="lgl"):
    return V(t, np.zeros(0, _dtype(t)), np.zeros(0, bool), None, [] if t == "fct" else None)


def na_of(t, n=1, levels=None):
    a = np.full(n, na_value(t), dtype=_dtype(t))
    return V(t, a, np.ones(n, bool), None, levels)


def rep_len(x: V, n):
    if len(x) == n:
        return x
    if len(x) == 0:
        return na_of(x.t if x.t != "list" else "lgl", n, x.levels)
    idx = np.arange(n) % len(x)
    out = x.take(idx)
    out.names = None
    return out


def scalar(v):
    """A Python value as a length-1 vector."""
    return as_v(v)


def as_v(v):
    """Python values (scalars, lists) as vectors; vectors pass through."""
    if isinstance(v, V):
        return v
    if v is None:
        return empty("lgl")
    if isinstance(v, (bool, np.bool_)):
        return lgl([bool(v)])
    if isinstance(v, (int, np.integer)):
        return int_([int(v)])
    if isinstance(v, (float, np.floating)):
        return num([float(v)])
    if isinstance(v, str):
        return chr_([v])
    if isinstance(v, dict):
        vals = list(v.values())
        out = as_v(vals)
        out.names = [str(k) for k in v]
        return out
    if isinstance(v, (list, tuple, np.ndarray)):
        vals = list(v)
        if not vals:
            return empty("lgl")
        kinds = set()
        for x in vals:
            if x is None:
                continue
            if isinstance(x, (bool, np.bool_)):
                kinds.add("lgl")
            elif isinstance(x, (int, np.integer)):
                kinds.add("int")
            elif isinstance(x, (float, np.floating)):
                kinds.add("num")
            elif isinstance(x, str):
                kinds.add("chr")
            else:
                return list_v(vals)
        if not kinds:
            return na_of("lgl", len(vals))
        t = max(kinds, key=lambda k: ORDER[k])
        if t == "chr":
            return chr_([None if x is None else (x if isinstance(x, str) else as_character(as_v(x)).get(0)) for x in vals])
        if t == "num":
            return num(vals)
        if t == "int":
            return int_(vals)
        return lgl(vals)
    raise RError(f"cannot make a vector of {type(v).__name__}")


# -- coercion ---------------------------------------------------------------------
def fmt_num(x: float) -> str:
    if math.isnan(x):
        return "NaN"
    if math.isinf(x):
        return "Inf" if x > 0 else "-Inf"
    return format_real(float(x), 15)


def as_character(x: V) -> V:
    if x.t == "chr":
        return x
    n = len(x)
    out = np.empty(n, object)
    if x.t == "lgl":
        for i in range(n):
            out[i] = "TRUE" if x.a[i] else "FALSE"
    elif x.t == "int":
        for i in range(n):
            out[i] = str(int(x.a[i]))
    elif x.t == "num":
        for i in range(n):
            out[i] = "" if x.na[i] else fmt_num(float(x.a[i]))
    elif x.t == "fct":
        for i in range(n):
            out[i] = "" if x.na[i] else x.levels[int(x.a[i])]
    elif x.t in ("date", "dttm"):
        for i in range(n):
            out[i] = "" if x.na[i] else x.get(i)
    elif x.t == "list":
        for i in range(n):
            v = x.a[i]
            out[i] = as_character(as_v(v)).get(0) if isinstance(v, (V, int, float, str, bool)) else str(v)
    na = x.na.copy()
    if x.t == "num":
        na = x.na & ~np.isnan(x.a) | np.isnan(x.a)
        # NaN prints "NaN" in R's as.character, but is.na(): keep NA mask
    return V("chr", out, na, x.names, None, {})


def as_numeric(x: V) -> V:
    if x.t == "num":
        return x.copy(attrs={})
    if x.t in ("lgl", "int"):
        a = x.a.astype(np.float64)
        a[x.na] = np.nan
        return V("num", a, None, x.names)
    if x.t == "fct":
        a = x.a.astype(np.float64)
        a[x.na] = np.nan
        return V("num", a + 1, None, x.names)
    if x.t in ("date", "dttm"):
        return V("num", x.a.copy(), None, x.names)
    if x.t == "chr":
        vals = []
        for i in range(len(x)):
            if x.na[i]:
                vals.append(None)
                continue
            s = x.a[i].strip()
            try:
                vals.append(float(s))
            except ValueError:
                if s in ("Inf", "inf"):
                    vals.append(math.inf)
                elif s == "-Inf":
                    vals.append(-math.inf)
                else:
                    vals.append(None)
        return num(vals, x.names)
    if x.t == "list":
        return num([as_numeric(as_v(v)).scalar() for v in x.a], x.names)
    raise RError("cannot coerce to numeric")


def as_integer(x: V) -> V:
    if x.t == "int":
        return x.copy(attrs={})
    if x.t == "fct":
        return V("int", x.a + 1, x.na.copy(), x.names)
    n = as_numeric(x)
    na = np.isnan(n.a)
    a = np.where(na, 0, np.trunc(np.where(na, 0, n.a))).astype(np.int64)
    return V("int", a, na, x.names)


def as_logical(x: V) -> V:
    if x.t == "lgl":
        return x.copy(attrs={})
    if x.t in ("int", "num"):
        a = x.a != 0
        return V("lgl", np.asarray(a, bool), x.na | (np.isnan(x.a) if x.t == "num" else x.na), x.names)
    if x.t in ("chr", "fct"):
        s = as_character(x)
        vals = []
        for i in range(len(s)):
            v = None if s.na[i] else s.a[i]
            vals.append(True if v in ("TRUE", "true", "T", "True") else False if v in ("FALSE", "false", "F", "False") else None)
        return lgl(vals, x.names)
    if x.t == "list":
        return lgl([as_logical(as_v(v)).scalar() for v in x.a], x.names)
    raise RError("cannot coerce to logical")


def coerce(x: V, t: str) -> V:
    if x.t == t:
        return x
    if t == "chr":
        return as_character(x)
    if t == "num":
        return as_numeric(x)
    if t == "int":
        return as_integer(x)
    if t == "lgl":
        return as_logical(x)
    if t == "list":
        return list_v([x.get(i) for i in range(len(x))], x.names)
    raise RError(f"cannot coerce {x.t} to {t}")


def common_type(ts):
    ts = [("chr" if t == "fct" else "num" if t in ("date", "dttm") else t) for t in ts]
    return max(ts, key=lambda t: ORDER[t]) if ts else "lgl"


def combine(vs: list[V], names_list=None) -> V:
    """c(...): the common type; factors become their labels unless all are factors."""
    vs = [v for v in vs if v is not None]
    if not vs:
        return empty("lgl")
    ts = {v.t for v in vs}
    if ts == {"fct"}:
        levels = []
        for v in vs:
            for l in v.levels:
                if l not in levels:
                    levels.append(l)
        vals = [x for v in vs for x in v.to_list()]
        out = fct(vals, levels)
    elif ts <= {"date"} and ts:
        a = np.concatenate([v.a for v in vs])
        out = V("date", a)
    elif ts <= {"dttm"} and ts:
        a = np.concatenate([v.a for v in vs])
        out = V("dttm", a)
    else:
        t = common_type([v.t for v in vs])
        if t == "list":
            vals = []
            for v in vs:
                vals.extend(v.a.tolist() if v.t == "list" else [v.take([i]) for i in range(len(v))])
            out = list_v(vals)
        else:
            cs = [coerce(v if v.t != "fct" else as_character(v), t) for v in vs]
            a = np.concatenate([c.a for c in cs]) if cs else np.zeros(0, _dtype(t))
            na = np.concatenate([c.na for c in cs])
            out = V(t, a.astype(_dtype(t)) if t != "chr" else a, na)
    if any(v.names is not None for v in vs) or names_list:
        names = []
        for k, v in enumerate(vs):
            base = names_list[k] if names_list else None
            if v.names is not None:
                for nm in v.names:
                    names.append(f"{base}.{nm}" if base and nm else (nm or base or ""))
            elif base:
                names.extend([base] if len(v) == 1 else [f"{base}{i + 1}" for i in range(len(v))])
            else:
                names.extend([""] * len(v))
        out.names = names
    return out


# -- operators ----------------------------------------------------------------------
def _recycle2(x: V, y: V):
    n = max(len(x), len(y)) if len(x) and len(y) else 0
    return rep_len(x, n), rep_len(y, n), n


def arith(op: str, x: V, y: V) -> V:
    if x.t in ("date", "dttm") or y.t in ("date", "dttm"):
        return _date_arith(op, x, y)
    if x.t in ("chr", "fct") or y.t in ("chr", "fct"):
        raise RError("non-numeric argument to binary operator")
    names = x.names if len(x) >= len(y) else y.names
    x, y, n = _recycle2(x, y)
    na = x.na | y.na
    both_int = x.t in ("int", "lgl") and y.t in ("int", "lgl")
    xa = x.a.astype(np.float64)
    ya = y.a.astype(np.float64)
    with np.errstate(all="ignore"):
        if op == "+":
            r = xa + ya
        elif op == "-":
            r = xa - ya
        elif op == "*":
            r = xa * ya
        elif op == "/":
            r = xa / ya
            both_int = False
        elif op == "^":
            r = np.power(xa, ya)
            both_int = False
        elif op == "%%":
            r = np.mod(xa, ya)
            if both_int:
                na = na | (ya == 0)
        elif op == "%/%":
            r = np.floor_divide(xa, ya)
            if both_int:
                na = na | (ya == 0)
        else:
            raise RError(f"unknown operator {op}")
    if both_int:
        r = np.where(na, 0, r)
        return V("int", r.astype(np.int64), na, names)
    r = np.where(na & ~np.isnan(r), np.nan, r)
    r[na] = np.nan
    return V("num", r, None, names)


def _date_arith(op, x, y):
    if op == "-" and x.t == y.t and x.t in ("date", "dttm"):
        x2, y2, n = _recycle2(x, y)
        d = x2.a - y2.a
        if x.t == "dttm":
            d = d / 86400.0
        out = V("num", d)
        out.attrs["units"] = "days"
        return out
    if x.t in ("date", "dttm") and op in ("+", "-"):
        x2, y2, n = _recycle2(x, as_numeric(y))
        r = x2.a + y2.a if op == "+" else x2.a - y2.a
        return V(x.t, r)
    if y.t in ("date", "dttm") and op == "+":
        return _date_arith(op, y, x)
    return arith(op, as_numeric(x), as_numeric(y))


def unary_minus(x: V) -> V:
    if x.t in ("int", "lgl"):
        return V("int", -x.a.astype(np.int64), x.na.copy(), x.names)
    n = as_numeric(x)
    return V("num", -n.a, None, x.names)


def _cmp_values(x: V, y: V):
    """The two sides of a comparison, on a common footing."""
    if x.t == "fct" or y.t == "fct" or x.t == "chr" or y.t == "chr":
        if x.t in ("date", "dttm"):
            x = as_character(x)
        if y.t in ("date", "dttm"):
            y = as_character(y)
        return as_character(x), as_character(y), "chr"
    if x.t in ("date", "dttm") or y.t in ("date", "dttm"):
        return as_numeric(x), as_numeric(y), "num"
    return as_numeric(x), as_numeric(y), "num"


def compare(op: str, x: V, y: V) -> V:
    names = x.names if len(x) >= len(y) else y.names
    x, y, kind = _cmp_values(x, y)
    x, y, n = _recycle2(x, y)
    na = x.na | y.na
    if kind == "chr":
        xa, ya = x.a, y.a
        if op in ("==", "!="):
            r = np.array([a == b for a, b in zip(xa, ya)], bool) if n else np.zeros(0, bool)
            if op == "!=":
                r = ~r
        else:
            keys_x = [sort_key_str(s) for s in xa]
            keys_y = [sort_key_str(s) for s in ya]
            f = {"<": lambda a, b: a < b, ">": lambda a, b: a > b, "<=": lambda a, b: a <= b, ">=": lambda a, b: a >= b}[op]
            r = np.array([f(a, b) for a, b in zip(keys_x, keys_y)], bool) if n else np.zeros(0, bool)
    else:
        with np.errstate(invalid="ignore"):
            r = {"==": np.equal, "!=": np.not_equal, "<": np.less, ">": np.greater,
                 "<=": np.less_equal, ">=": np.greater_equal}[op](x.a, y.a)
        r = np.asarray(r, bool)
    r = np.where(na, False, r)
    return V("lgl", r, na, names)


def logic_and(x: V, y: V) -> V:
    x, y = as_logical(x), as_logical(y)
    x, y, n = _recycle2(x, y)
    false_x = ~x.na & ~x.a
    false_y = ~y.na & ~y.a
    res_false = false_x | false_y
    na = ~res_false & (x.na | y.na)
    a = ~res_false & ~na
    return V("lgl", a, na)


def logic_or(x: V, y: V) -> V:
    x, y = as_logical(x), as_logical(y)
    x, y, n = _recycle2(x, y)
    true_x = ~x.na & x.a
    true_y = ~y.na & y.a
    res_true = true_x | true_y
    na = ~res_true & (x.na | y.na)
    return V("lgl", res_true, na)


def logic_not(x: V) -> V:
    if x.t in ("int", "num"):
        x = as_logical(x)
    if x.t != "lgl":
        raise RError("invalid argument type")
    return V("lgl", ~x.a & ~x.na, x.na.copy(), x.names)


def match_in(x: V, table: V) -> V:
    """x %in% table."""
    if x.t in ("chr", "fct") or table.t in ("chr", "fct"):
        xs = as_character(x)
        ts = as_character(table)
        tset = {None if ts.na[i] else ts.a[i] for i in range(len(ts))}
        r = [((None if xs.na[i] else xs.a[i]) in tset) for i in range(len(xs))]
    else:
        xn = as_numeric(x)
        tn = as_numeric(table)
        tset = {None if tn.na[i] else float(tn.a[i]) for i in range(len(tn))}
        r = [((None if xn.na[i] else float(xn.a[i])) in tset) for i in range(len(xn))]
    return V("lgl", np.array(r, bool), np.zeros(len(r), bool))


def match(x: V, table: V) -> V:
    xs, ts = as_character(x), as_character(table)
    pos = {}
    for i in range(len(ts)):
        k = None if ts.na[i] else ts.a[i]
        pos.setdefault(k, i + 1)
    return int_([pos.get(None if xs.na[i] else xs.a[i]) for i in range(len(xs))])


# -- sorting -------------------------------------------------------------------------
def sort_key_str(s):
    """R's sort order for strings in the C.UTF-8 / en_US collation, approximated:
    case-insensitive first, lower case before upper case on ties."""
    if s is None:
        return (1, "", "")
    return (0, s.casefold(), s.swapcase())


def order_keys(x: V, decreasing=False):
    """Sort keys of x (NA last, as R's order())."""
    n = len(x)
    if x.t == "fct":
        k = x.a.astype(np.float64)
    elif x.t in ("chr",):
        # rank strings
        vals = [None if x.na[i] else x.a[i] for i in range(n)]
        uniq = sorted({v for v in vals if v is not None}, key=sort_key_str)
        r = {v: i for i, v in enumerate(uniq)}
        k = np.array([r[v] if v is not None else np.nan for v in vals], np.float64)
    elif x.t == "list":
        k = np.zeros(n)
    else:
        k = as_numeric(x).a.astype(np.float64)
    na = x.na | np.isnan(k)
    k = np.where(na, 0.0, k)
    if decreasing:
        k = -k
    return k, na


def order(keys: list[V], decreasing=None):
    """R's order(...): stable, NA last."""
    n = len(keys[0]) if keys else 0
    if decreasing is None:
        decreasing = [False] * len(keys)
    cols = []
    for x, d in zip(keys, decreasing):
        k, na = order_keys(x, d)
        cols.append((na.astype(np.int8), k))
    # np.lexsort: last key is primary
    arrays = []
    for na, k in reversed(cols):
        arrays.append(k)
        arrays.append(na)
    if not arrays:
        return np.arange(n)
    return np.lexsort(arrays)


def unique_values(x: V) -> V:
    seen = set()
    idx = []
    for i in range(len(x)):
        k = None if x.na[i] else (x.a[i] if x.t != "num" else float(x.a[i]))
        if k not in seen:
            seen.add(k)
            idx.append(i)
    out = x.take(idx)
    out.names = None
    return out


def levels_of(x: V) -> list:
    """The groups a split takes: a factor's levels, else the sorted unique values."""
    if x.t == "fct":
        return list(x.levels)
    s = as_character(x)
    vals = {s.a[i] for i in range(len(s)) if not s.na[i]}
    if x.t in ("int", "num", "lgl"):
        u = unique_values(x).where(~unique_values(x).na)
        o = order([u])
        return as_character(u.take(o)).to_list()
    return sorted(vals, key=sort_key_str)


def factor(x: V, levels=None, labels=None, exclude_na=True) -> V:
    if levels is None:
        if x.t == "fct":
            levels = list(x.levels)
        else:
            u = unique_values(x)
            u = u.where(~u.na)
            u = u.take(order([u]))
            levels = as_character(u).to_list()
    s = as_character(x) if x.t != "fct" else as_character(x)
    lv = [str(l) for l in levels]
    pos = {l: i for i, l in enumerate(lv)}
    codes = np.array([pos.get(s.a[i], -1) if not s.na[i] else -1 for i in range(len(s))], np.int64)
    out_levels = lv
    if labels is not None:
        labels = [str(l) for l in labels]
        if len(labels) == 1 and len(lv) > 1:
            labels = [f"{labels[0]}{i + 1}" for i in range(len(lv))]
        # duplicated labels merge levels
        uniq = []
        for l in labels:
            if l not in uniq:
                uniq.append(l)
        remap = np.array([uniq.index(l) for l in labels] + [-1], np.int64)
        codes = remap[np.where(codes < 0, len(labels), codes)]
        out_levels = uniq
    return V("fct", codes, codes < 0, x.names, out_levels, dict(x.attrs))


def droplevels(x: V) -> V:
    if x.t != "fct":
        return x
    used = sorted(set(int(c) for c in x.a[~x.na]))
    remap = {c: i for i, c in enumerate(used)}
    codes = np.array([remap.get(int(c), -1) for c in x.a], np.int64)
    return V("fct", codes, codes < 0, x.names, [x.levels[c] for c in used], dict(x.attrs))


def is_true(x) -> bool:
    """if (x): one TRUE or FALSE."""
    x = as_v(x)
    if len(x) == 0:
        raise RError("argument is of length zero")
    x1 = as_logical(x.take([0])) if x.t != "lgl" else x.take([0])
    if x1.na[0]:
        raise RError("missing value where TRUE/FALSE needed")
    return bool(x1.a[0])


def truthy_mask(x: V) -> np.ndarray:
    """filter()'s rows: TRUE (NA and FALSE dropped)."""
    x = as_logical(x) if x.t != "lgl" else x
    return x.a & ~x.na


def from_dates(values, kind="date"):
    """datetime64 (numpy / pandas) as date (days) or dttm (seconds)."""
    arr = np.asarray(values, dtype="datetime64[ns]")
    nat = np.isnat(arr)
    if kind == "date":
        a = arr.astype("datetime64[D]").astype(np.float64)
    else:
        a = arr.astype("datetime64[s]").astype(np.float64)
    a[nat] = np.nan
    return V(kind, a)


def parse_dates(strings: V) -> V:
    out = []
    for i in range(len(strings)):
        if strings.na[i] or not strings.a[i]:
            out.append(np.nan)
            continue
        s = str(strings.a[i])[:10]
        try:
            out.append(float(np.datetime64(s, "D").astype(np.int64)))
        except ValueError:
            out.append(np.nan)
    return V("date", np.array(out, np.float64))


@dataclass
class RList:
    """An R list: values (anything) and names."""

    values: list = field(default_factory=list)
    names: list | None = None
    attrs: dict = field(default_factory=dict)

    def __len__(self):
        return len(self.values)

    def get(self, name, default=None):
        if self.names is None:
            return default
        try:
            return self.values[self.names.index(name)]
        except ValueError:
            return default

    def as_dict(self):
        return {n: v for n, v in zip(self.names or [""] * len(self.values), self.values)}

    def items(self):
        return list(zip(self.names or [""] * len(self.values), self.values))


class _Null:
    _inst = None

    def __new__(cls):
        if cls._inst is None:
            cls._inst = super().__new__(cls)
        return cls._inst

    def __repr__(self):
        return "NULL"

    def __len__(self):
        return 0

    def __bool__(self):
        return False


NULL = _Null()


def is_null(x):
    return x is None or x is NULL


def py(x):
    """An R value as plain Python: a scalar for length-1 vectors, lists otherwise."""
    if isinstance(x, V):
        if x.names is not None and len(x) > 0 and any(x.names):
            return {n: x.get(i) for i, n in enumerate(x.names)}
        vals = x.to_list()
        return vals[0] if len(vals) == 1 else vals
    if isinstance(x, RList):
        if x.names and any(x.names):
            return {n: py(v) for n, v in zip(x.names, x.values)}
        return [py(v) for v in x.values]
    if x is NULL:
        return None
    return x


def strs(x) -> list[str]:
    """A character vector (or a Python str / list) as a list of str."""
    if x is None or x is NULL:
        return []
    if isinstance(x, str):
        return [x]
    if isinstance(x, V):
        return [s for s in as_character(x).to_list()]
    if isinstance(x, RList):
        out = []
        for v in x.values:
            out.extend(strs(v))
        return out
    return [str(v) for v in x]


def named_strs(x) -> dict:
    """c(a = "x", b = "y") as {a: x, b: y} (unnamed elements keyed by position)."""
    if x is None or x is NULL:
        return {}
    if isinstance(x, dict):
        return {k: str(v) for k, v in x.items()}
    if isinstance(x, V):
        s = as_character(x).to_list()
        names = x.names or [""] * len(s)
        return {(n or str(i)): v for i, (n, v) in enumerate(zip(names, s))}
    if isinstance(x, RList):
        return {(n or str(i)): strs(v)[0] if strs(v) else None for i, (n, v) in enumerate(x.items())}
    if isinstance(x, str):
        return {"0": x}
    return {str(i): str(v) for i, v in enumerate(x)}
