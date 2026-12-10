# SPDX-License-Identifier: MIT
"""base / stats / utils: the vector functions of R the templates use."""
from __future__ import annotations

import math
import re

import numpy as np
from scipy import stats as sps

from .. import vec as rv
from ..frame import DF
from ..interp import Closure, Formula, PyFunction, lambda_of
from ..rfun import MISSING_ARG, Q, dots_split, r
from ..vec import NULL, RError, RList, V, as_character, as_numeric, as_v, is_null


def _v(x):
    if isinstance(x, V):
        return x
    if x is NULL or x is None:
        return rv.empty("lgl")
    if isinstance(x, RList):
        return rv.combine([_v(v) for v in x.values])
    return as_v(x)


def _flag(x, default=False):
    if x is MISSING_ARG or x is None or x is NULL:
        return default
    return rv.is_true(x)


def _num1(x, default=None):
    if x is MISSING_ARG or x is None or x is NULL:
        return default
    v = as_numeric(_v(x))
    return None if v.na[0] else float(v.a[0])


def _str1(x, default=None):
    if x is MISSING_ARG or x is None or x is NULL:
        return default
    if isinstance(x, str):
        return x
    s = as_character(_v(x))
    return None if len(s) == 0 or s.na[0] else s.a[0]


# -- operators -------------------------------------------------------------------------
def _arith_dispatch(op):
    def f(x, y=MISSING_ARG):
        if y is MISSING_ARG:
            if op == "-":
                return rv.unary_minus(_v(x))
            return _v(x)
        if hasattr(x, "r_add") and op == "+":
            return x.r_add(y)
        return rv.arith(op, _v(x), _v(y))
    return f


for _op in ["+", "-", "*", "/", "^", "%%", "%/%"]:
    r(_op)(_arith_dispatch(_op))


def _cmp(op):
    def f(x, y):
        return rv.compare(op, _v(x), _v(y))
    return f


for _op in ["==", "!=", "<", ">", "<=", ">="]:
    r(_op)(_cmp(_op))


@r("&")
def _and(x, y):
    return rv.logic_and(_v(x), _v(y))


@r("|")
def _or(x, y):
    return rv.logic_or(_v(x), _v(y))


@r("!")
def _not(x):
    return rv.logic_not(_v(x))


@r("xor")
def xor(x, y):
    return rv.logic_and(rv.logic_or(_v(x), _v(y)), rv.logic_not(rv.logic_and(_v(x), _v(y))))


@r("isTRUE")
def isTRUE(x):
    x = _v(x)
    return rv.lgl([len(x) == 1 and x.t == "lgl" and not x.na[0] and bool(x.a[0])])


@r("isFALSE")
def isFALSE(x):
    x = _v(x)
    return rv.lgl([len(x) == 1 and x.t == "lgl" and not x.na[0] and not bool(x.a[0])])


@r("%in%")
def _in(x, table):
    return rv.match_in(_v(x), _v(table))


@r("match")
def match(x, table, nomatch=None):
    out = rv.match(_v(x), _v(table))
    if nomatch is not None and nomatch is not NULL and not _v(nomatch).na[0]:
        fill = int(_num1(nomatch))
        return rv.int_([fill if out.na[k] else int(out.a[k]) for k in range(len(out))])
    return out


@r(":")
def _colon(a, b):
    a, b = _num1(a), _num1(b)
    if a is None or b is None:
        raise RError("NA/NaN argument")
    n = int(math.floor(abs(b - a) + 1e-10)) + 1
    step = 1 if b >= a else -1
    vals = [a + step * i for i in range(n)]
    if float(a).is_integer():
        return rv.int_([int(v) for v in vals])
    return rv.num(vals)


# -- constructors -------------------------------------------------------------------------
@r("c")
def c(*dots):
    parts = dots_split(dots)
    if any(isinstance(v, (RList, Formula, Closure, DF)) or (hasattr(v, "r_list") and not isinstance(v, V)) for _, v in parts):
        vals, names = [], []
        for n, v in parts:
            if isinstance(v, RList):
                for k, x in v.items():
                    vals.append(x)
                    names.append(k if not n else f"{n}.{k}" if k else n)
            else:
                vals.append(v)
                names.append(n or "")
        return RList(vals, names if any(names) else None)
    vs, names = [], []
    for n, v in parts:
        if v is NULL or v is None:
            continue
        vs.append(_v(v))
        names.append(n)
    if not vs:
        return NULL
    return rv.combine(vs, names if any(names) else None)


@r("list")
def list_(*dots):
    parts = dots_split(dots)
    names = [n or "" for n, _ in parts]
    return RList([v for _, v in parts], names if any(names) else None)


@r("vector")
def vector(mode="logical", length=0):
    n = int(_num1(length, 0))
    m = _str1(mode)
    if m == "list":
        return RList([NULL] * n)
    t = {"logical": "lgl", "character": "chr", "numeric": "num", "integer": "int"}.get(m, "lgl")
    return V(t, np.zeros(n, rv._dtype(t)) if t != "chr" else np.array([""] * n, object))


@r("character")
def character(length=0):
    return rv.chr_([""] * int(_num1(length, 0)))


@r("numeric")
def numeric(length=0):
    return rv.num([0.0] * int(_num1(length, 0)))


@r("logical")
def logical(length=0):
    return rv.lgl([False] * int(_num1(length, 0)))


@r("integer")
def integer(length=0):
    return rv.int_([0] * int(_num1(length, 0)))


@r("invisible", "identity", "I", "force", "suppressWarnings", "suppressMessages")
def identity(x=NULL, *rest):
    return x


@r("print", "cat")
def _noop(*dots, **kw):
    return NULL


# the condition classes the running tryCatch() calls catch (innermost last): warning() and message() go
# on as R does (nothing printed on the host) unless one of them has a handler for theirs
_CATCHING = []


class RCondition(Exception):
    """A warning or a message signalled to a tryCatch() that handles it."""

    def __init__(self, cls, msg):
        super().__init__(msg)
        self.cls = cls
        self.msg = msg


def _signal(cls, msg):
    if any(cls in c for c in _CATCHING):
        raise RCondition(cls, msg)


@r("warning")
def warning(*dots, call_=True, immediate_=False):
    msg = "".join(_str1(v, "") for _, v in dots_split(dots))
    _signal("warning", msg)
    return rv.chr_([msg])


@r("message")
def message(*dots, domain=None, appendLF=True):
    msg = "".join(_str1(v, "") for _, v in dots_split(dots)) + ("\n" if appendLF is True or rv.is_true(appendLF) else "")
    _signal("message", msg)
    return NULL


@r("stop")
def stop(*dots, call_=None):
    raise RError("".join(_str1(v, "") for _, v in dots_split(dots)))


@r("stopifnot", ctx=True, quote=("dots",))
def stopifnot(*dots, _ctx=None):
    from ...r import text
    for _, q in dots_split(dots):
        x = rv.as_logical(_v(_ctx.eval(q)))
        if not bool(np.all(x.a & ~x.na)):
            what = text(q.expr) if isinstance(q, Q) else "a condition"
            raise RError(f"{what} {'is' if len(x) == 1 else 'are'} not {'' if len(x) == 1 else 'all '}TRUE")
    return NULL


@r("match.arg")
def match_arg(arg, choices=MISSING_ARG, several_ok=False):
    """match.arg() with its choices given (the formals of the calling function are not read: give choices)."""
    if choices is MISSING_ARG:
        raise RError("match.arg(arg) needs its choices here: match.arg(arg, c(...))")
    ch = rv.strs(_v(choices))
    a = rv.strs(_v(arg)) if arg is not NULL else []
    if not a or a == ch:
        return rv.chr_([ch[0]])
    hits = [c for c in ch if c.startswith(a[0])]
    if len(a) != 1 or len(hits) != 1:
        raise RError(f"'arg' should be one of {', '.join(chr(8220) + c + chr(8221) for c in ch)}")
    return rv.chr_(hits)


@r("library", "require", "requireNamespace", "loadNamespace", ctx=False, quote=("package",))
def library(package=None, *rest, **kw):
    return rv.lgl([True])


@r("set.seed", ctx=True)
def set_seed(seed, kind=None, normal_kind=None, sample_kind=None, _ctx=None):
    _ctx.rng.set_seed(int(_num1(seed)))
    return NULL


@r("sample", ctx=True)
def sample(x, size=MISSING_ARG, replace=False, prob=None, _ctx=None):
    xv = _v(x)
    if len(xv) == 1 and xv.is_numeric() and _num1(xv) >= 1:
        pop = rv.int_(list(range(1, int(_num1(xv)) + 1)))
    else:
        pop = xv
    n = len(pop)
    k = n if size is MISSING_ARG else int(_num1(size))
    idx = _ctx.rng.sample(n, k, _flag(replace))
    out = pop.take([i - 1 for i in idx])
    out.names = None
    return out


@r("runif", ctx=True)
def runif(n, min=0, max=1, _ctx=None):
    return rv.num(_ctx.rng.runif(int(_num1(n)), _num1(min), _num1(max)))


# -- type conversion ----------------------------------------------------------------------
@r("as.character")
def as_character_(x, *rest):
    if isinstance(x, RList):
        return rv.chr_([_str1(v) for v in x.values])
    if isinstance(x, Formula):
        return rv.chr_(["~", str(x)])
    out = as_character(_v(x))
    return out.copy(names=None, attrs={})


@r("as.numeric", "as.double")
def as_numeric_(x, *rest):
    if isinstance(x, RList):
        return rv.num([_num1(v) for v in x.values])
    out = as_numeric(_v(x))
    return out.copy(names=None, attrs={})


@r("as.integer")
def as_integer_(x, *rest):
    return rv.as_integer(_v(x)).copy(names=None, attrs={})


@r("as.logical")
def as_logical_(x, *rest):
    return rv.as_logical(_v(x)).copy(names=None, attrs={})


@r("as.vector")
def as_vector(x, mode="any"):
    if isinstance(x, RList):
        return x
    xv = _v(x)
    # an atomic vector loses every attribute, its names too; a factor becomes its labels
    return (as_character(xv) if xv.t == "fct" else xv).copy(attrs={}, names=None)


@r("as.list")
def as_list(x, *rest):
    if isinstance(x, RList):
        return x
    if isinstance(x, DF):
        return RList(list(x.cols.values()), x.names)
    xv = _v(x)
    return RList([xv.take([k]).copy(names=None) for k in range(len(xv))], xv.names)


@r("unlist")
def unlist(x, recursive=True, use_names=True):
    if isinstance(x, RList):
        parts = []
        names = []
        for n, v in x.items():
            if isinstance(v, RList):
                v = unlist(v)
            if v is NULL:
                continue
            vv = _v(v)
            parts.append(vv)
            names.append(n)
        if not parts:
            return NULL
        return rv.combine(parts, names if _flag(use_names, True) and any(names) else None)
    return x


@r("factor", "as.factor", "forcats::as_factor")
def factor(x=MISSING_ARG, levels=MISSING_ARG, labels=MISSING_ARG, exclude=MISSING_ARG, ordered=False):
    if x is MISSING_ARG:
        x = rv.empty("chr")
    xv = _v(x)
    lv = None if levels is MISSING_ARG else rv.strs(levels)
    lb = None if labels is MISSING_ARG else rv.strs(labels)
    if lv is not None and xv.t in ("num", "int") and levels is not MISSING_ARG:
        # numeric levels: compare as numbers formatted like as.character
        lv = as_character(_v(levels)).to_list()
    out = rv.factor(xv, lv, lb)
    if "label" in xv.attrs:
        out.attrs["label"] = xv.attrs["label"]
    return out


@r("droplevels")
def droplevels(x, *rest):
    if isinstance(x, DF):
        return DF({k: rv.droplevels(v) for k, v in x.cols.items()}, x.nrow, x.groups)
    return rv.droplevels(_v(x))


@r("levels")
def levels(x):
    x = _v(x)
    if x.t != "fct":
        return NULL
    return rv.chr_(x.levels)


@r("levels<-")
def levels_set(x, value):
    x = _v(x)
    new = rv.strs(value)
    if x.t != "fct":
        return rv.factor(x, None, new)
    return rv.factor(x, x.levels, new)


@r("nlevels")
def nlevels(x):
    x = _v(x)
    return rv.int_([len(x.levels) if x.t == "fct" else 0])


@r("is.factor")
def is_factor(x):
    return rv.lgl([isinstance(x, V) and x.t == "fct"])


@r("is.character")
def is_character(x):
    return rv.lgl([isinstance(x, V) and x.t == "chr"])


@r("is.numeric")
def is_numeric(x):
    return rv.lgl([isinstance(x, V) and x.t in ("int", "num")])


@r("is.logical")
def is_logical(x):
    return rv.lgl([isinstance(x, V) and x.t == "lgl"])


@r("is.null")
def is_null_(x):
    return rv.lgl([is_null(x)])


@r("is.data.frame")
def is_data_frame(x):
    return rv.lgl([isinstance(x, DF)])


@r("is.function")
def is_function(x):
    return rv.lgl([isinstance(x, (Closure, PyFunction)) or hasattr(x, "fn")])


@r("inherits")
def inherits(x, what, which=False):
    cls = r_class(x)
    return rv.lgl([any(w in cls for w in rv.strs(what))])


def r_class(x):
    if isinstance(x, DF):
        return ["tbl_df", "tbl", "data.frame"]
    if isinstance(x, V) and "class" in x.attrs:
        return rv.strs(x.attrs["class"])
    if isinstance(x, V):
        return {"lgl": ["logical"], "int": ["integer"], "num": ["numeric"], "chr": ["character"],
                "fct": ["factor"], "date": ["Date"], "dttm": ["POSIXct", "POSIXt"], "list": ["list"]}[x.t]
    if isinstance(x, RList):
        return list(x.attrs.get("class", [])) + ["list"]
    if isinstance(x, Formula):
        return ["formula"]
    if hasattr(x, "r_class"):
        return list(x.r_class)
    return ["function"] if callable(x) else ["unknown"]


@r("class")
def class_(x):
    return rv.chr_(r_class(x))


@r("is.na")
def is_na(x):
    if isinstance(x, DF):
        raise RError("is.na() on a data frame is not supported")
    if isinstance(x, RList):
        return rv.lgl([is_null(v) or (isinstance(v, V) and len(v) == 1 and bool(v.na[0])) for v in x.values])
    x = _v(x)
    out = V("lgl", x.na.copy() | (np.isnan(x.a) if x.t in ("num",) else False), np.zeros(len(x), bool), x.names)
    return out


@r("is.finite")
def is_finite(x):
    x = _v(x)
    ok = ~x.na & (np.isfinite(x.a) if x.t == "num" else np.ones(len(x), bool)) if x.t in ("num", "int", "lgl") else np.zeros(len(x), bool)
    return V("lgl", ok, np.zeros(len(x), bool), x.names)


@r("is.infinite")
def is_infinite(x):
    x = _v(x)
    inf = (np.isinf(x.a) & ~x.na) if x.t == "num" else np.zeros(len(x), bool)
    return V("lgl", inf, np.zeros(len(x), bool), x.names)


@r("anyNA")
def anyNA(x, recursive=False):
    return rv.lgl([bool(is_na(x).a.any())])


@r("complete.cases")
def complete_cases(*dots):
    parts = [v for _, v in dots_split(dots)]
    masks = []
    for p in parts:
        if isinstance(p, DF):
            for v in p.cols.values():
                masks.append(~v.na)
        else:
            masks.append(~_v(p).na)
    return rv.lgl(np.logical_and.reduce(masks).tolist())


@r("ifelse")
def ifelse(test, yes, no):
    t = rv.as_logical(_v(test))
    n = len(t)
    y = _v(yes)
    nn = _v(no)
    if y.t == "fct":
        y = as_character(y)
    if nn.t == "fct":
        nn = as_character(nn)
    tt = rv.common_type([y.t, nn.t]) if len(y) and len(nn) else (y.t if len(y) else nn.t)
    if not t.a.any() and not t.na.all():
        tt = nn.t if tt != nn.t and not (t.a | t.na).any() else tt
    yv = rv.coerce(rv.rep_len(y, n), tt) if len(y) else rv.na_of(tt, n)
    nv = rv.coerce(rv.rep_len(nn, n), tt) if len(nn) else rv.na_of(tt, n)
    a = np.where(t.a, yv.a, nv.a)
    na = np.where(t.a, yv.na, nv.na) | t.na
    if tt in ("num",):
        a = a.astype(np.float64)
        a[na] = np.nan
    out = V(tt, a, na, t.names)
    return out


@r("if_else", "dplyr::if_else")
def if_else(condition, true, false, missing=NULL, ptype=NULL, size=NULL):
    t = rv.as_logical(_v(condition))
    y, nn = _v(true), _v(false)
    n = len(t)
    if y.t == "fct" or nn.t == "fct":
        levels = []
        for v in (y, nn):
            if v.t == "fct":
                for l in v.levels:
                    if l not in levels:
                        levels.append(l)
        yy = rv.rep_len(as_character(y) if len(y) else rv.na_of("chr", 1), n)
        no = rv.rep_len(as_character(nn) if len(nn) else rv.na_of("chr", 1), n)
        vals = [yy.get(i) if t.a[i] else (None if t.na[i] else no.get(i)) for i in range(n)]
        return rv.fct(vals, levels)
    out = ifelse(t, y, nn)
    if missing is not NULL and missing is not None:
        m = rv.rep_len(rv.coerce(_v(missing), out.t), n)
        out.a = np.where(t.na, m.a, out.a)
        out.na = np.where(t.na, m.na, out.na)
    return out


@r("case_when", "dplyr::case_when", ctx=True)
def case_when(*dots, default=NULL, _ctx=None):
    formulas = [v for n, v in dots_split(dots)]
    mask = _ctx.current_mask
    n = mask.size if mask is not None else None
    conds, vals = [], []
    for f in formulas:
        if not isinstance(f, Formula):
            raise RError("case_when() needs two-sided formulas")
        c_ = rv.as_logical(_v(_ctx.interp.eval(f.lhs, f.env)))
        v_ = _v(_ctx.interp.eval(f.rhs, f.env))
        conds.append(c_)
        vals.append(v_)
    if n is None:
        n = max((len(c_) for c_ in conds), default=0)
    types = [v.t for v in vals] + ([_v(default).t] if default is not NULL else [])
    tt = rv.common_type(types)
    out = rv.na_of(tt, n)
    a, na = out.a.copy(), out.na.copy()
    done = np.zeros(n, bool)
    for c_, v_ in zip(conds, vals):
        cc = rv.rep_len(c_, n)
        hit = cc.a & ~cc.na & ~done
        vv = rv.coerce(rv.rep_len(v_ if v_.t != "fct" else as_character(v_), n), tt)
        a[hit] = vv.a[hit]
        na[hit] = vv.na[hit]
        done |= hit
    if default is not NULL:
        dv = rv.coerce(rv.rep_len(_v(default), n), tt)
        rest = ~done
        a[rest] = dv.a[rest]
        na[rest] = dv.na[rest]
    return V(tt, a, na)


@r("coalesce", "dplyr::coalesce")
def coalesce(*dots):
    vs = [_v(v) for _, v in dots_split(dots)]
    if not vs:
        return NULL
    n = max(len(v) for v in vs)
    base = vs[0]
    tt = base.t if base.t != "fct" else "fct"
    if tt == "fct":
        out = rv.rep_len(base, n).copy()
        for v in vs[1:]:
            vv = rv.rep_len(as_character(v), n)
            vals = [out.get(i) if not out.na[i] else vv.get(i) for i in range(n)]
            out = rv.fct(vals, base.levels + [x for x in set(vals) if x is not None and x not in base.levels])
        return out
    types = [v.t for v in vs]
    tt = rv.common_type(types) if base.t not in ("int",) or any(t in ("num",) for t in types) else "int"
    if base.t == "int" and all(t in ("int", "lgl") for t in types):
        tt = "int"
    if base.t == "lgl" and all(t == "lgl" for t in types):
        tt = "lgl"
    out = rv.coerce(rv.rep_len(base, n), tt).copy()
    a, na = out.a.copy(), out.na.copy()
    for v in vs[1:]:
        vv = rv.coerce(rv.rep_len(v, n), tt)
        fill = na & ~vv.na
        a[fill] = vv.a[fill]
        na[fill] = False
    if tt == "num":
        a = a.astype(np.float64)
        a[na] = np.nan
    res = V(tt, a, na, base.names, base.levels, dict(base.attrs))
    return res


# -- names / attributes ----------------------------------------------------------------------
@r("names")
def names(x):
    if isinstance(x, DF):
        return rv.chr_(x.names)
    if isinstance(x, RList):
        return rv.chr_(x.names) if x.names else NULL
    if isinstance(x, V):
        return rv.chr_(x.names) if x.names is not None else NULL
    return NULL


@r("names<-")
def names_set(x, value):
    new = rv.strs(value) if value is not NULL else None
    if isinstance(x, DF):
        return DF({n: v for n, v in zip(new, x.cols.values())}, x.nrow)
    if isinstance(x, RList):
        return RList(list(x.values), new)
    out = _v(x).copy()
    out.names = new
    return out


@r("setNames", "stats::setNames", "rlang::set_names")
def setNames(object=NULL, nm=NULL):
    return names_set(object, nm)


@r("unname")
def unname(x, force=False):
    if isinstance(x, RList):
        return RList(list(x.values))
    if isinstance(x, V):
        return x.copy(names=None)
    return x


@r("attr")
def attr(x, which, exact=False):
    w = _str1(which)
    if isinstance(x, V):
        if w == "names":
            return names(x)
        v = x.attrs.get(w)
        return NULL if v is None else as_v(v)
    if isinstance(x, RList):
        v = x.attrs.get(w)
        return NULL if v is None else as_v(v)
    return NULL


@r("attr<-")
def attr_set(x, which, value):
    w = _str1(which)
    if isinstance(x, V):
        out = x.copy()
        if value is NULL:
            out.attrs.pop(w, None)
        else:
            out.attrs[w] = _str1(value) if w == "label" else value
        return out
    return x


@r("structure")
def structure(data, *dots):
    out = data
    for n, v in dots_split(dots):
        out = attr_set(out, n, v)
    return out


@r("length")
def length(x):
    if isinstance(x, DF):
        return rv.int_([len(x.cols)])
    if x is NULL:
        return rv.int_([0])
    if isinstance(x, (V, RList)):
        return rv.int_([len(x)])
    return rv.int_([1])


@r("nrow", "NROW")
def nrow(x):
    if isinstance(x, DF):
        return rv.int_([x.nrow])
    if hasattr(x, "r_nrow"):
        return rv.int_([x.r_nrow()])
    if isinstance(x, V):
        return rv.int_([len(x)]) if True else NULL
    return NULL


@r("ncol", "NCOL")
def ncol(x):
    if isinstance(x, DF):
        return rv.int_([len(x.cols)])
    return NULL


@r("dim")
def dim(x):
    if isinstance(x, DF):
        return rv.int_([x.nrow, len(x.cols)])
    return NULL


# -- indexing ----------------------------------------------------------------------------------
def _index_positions(i, n, names=None, allow_extend=False):
    """An R index (positive, negative, logical, character) as 0-based positions."""
    iv = _v(i)
    if iv.t == "lgl":
        m = rv.rep_len(iv, n) if len(iv) and len(iv) <= n else iv
        out = []
        for k in range(len(m)):
            if m.na[k]:
                out.append(-1)
            elif m.a[k]:
                out.append(k)
        return out
    if iv.t in ("chr", "fct"):
        s = as_character(iv)
        pos = {}
        for k, nm in enumerate(names or []):
            pos.setdefault(nm, k)
        return [pos.get(s.a[k], -1) if not s.na[k] else -1 for k in range(len(s))]
    nv = as_numeric(iv)
    vals = [None if nv.na[k] else int(nv.a[k]) for k in range(len(nv))]
    if any(v is not None and v < 0 for v in vals):
        drop = {-v - 1 for v in vals if v is not None and v < 0}
        return [k for k in range(n) if k not in drop]
    return [(v - 1 if v is not None else -1) for v in vals if v != 0]


@r("[")
def subset1(x, *idx, drop=True, exact=True):
    idx = list(idx)
    if isinstance(x, DF):
        if len(idx) == 1:
            # df["col"] / df[c("a", "b")]: columns
            cols = _df_col_positions(x, idx[0])
            return DF({x.names[k]: x.cols[x.names[k]] for k in cols}, x.nrow)
        ri, ci = idx[0], idx[1] if len(idx) > 1 else MISSING_ARG
        out = x
        if ri is not MISSING_ARG:
            pos = _index_positions(ri, x.nrow, None)
            out = out.take(pos)
        if ci is not MISSING_ARG:
            cols = _df_col_positions(out, ci)
            out = DF({out.names[k]: out.cols[out.names[k]] for k in cols}, out.nrow)
            if len(cols) == 1 and _flag(drop, True):
                return out.cols[out.names[0]]
        return out
    if isinstance(x, RList):
        if not idx or idx[0] is MISSING_ARG:
            return x
        pos = _index_positions(idx[0], len(x), x.names)
        vals = [x.values[p] if 0 <= p < len(x) else NULL for p in pos]
        nms = [x.names[p] if x.names and 0 <= p < len(x) else "" for p in pos] if x.names else None
        return RList(vals, nms)
    xv = _v(x)
    if not idx or idx[0] is MISSING_ARG:
        return xv
    pos = _index_positions(idx[0], len(xv), xv.names)
    out = xv.take(pos)
    out.attrs = {k: v for k, v in xv.attrs.items() if k == "label"} if xv.t != "fct" else dict(xv.attrs)
    return out


def _df_col_positions(df, ci):
    civ = _v(ci)
    if civ.t in ("chr", "fct"):
        out = []
        for s in rv.strs(civ):
            if s not in df.cols:
                raise RError(f"undefined columns selected: {s}")
            out.append(df.names.index(s))
        return out
    return [p for p in _index_positions(civ, len(df.cols), df.names)]


@r("[[")
def subset2(x, i, j=MISSING_ARG, exact=True):
    from ..interp import Pronoun
    if isinstance(x, Pronoun):
        return x.get(_str1(i))
    if isinstance(x, DF):
        if j is not MISSING_ARG:
            col = subset2(x, j)
            return subset1(col, i)
        key = _v(i)
        if key.t in ("chr", "fct"):
            name = _str1(key)
            if name not in x.cols:
                return NULL
            return x.cols[name]
        return x.cols[x.names[int(_num1(key)) - 1]]
    if isinstance(x, RList):
        key = _v(i)
        if key.t in ("chr", "fct"):
            v = x.get(_str1(key), None)
            return NULL if v is None else v
        k = int(_num1(key)) - 1
        if not 0 <= k < len(x):
            raise RError("subscript out of bounds")
        return x.values[k]
    if hasattr(x, "r_dollar"):
        return x.r_dollar(_str1(i))
    xv = _v(x)
    key = _v(i)
    if key.t in ("chr", "fct"):
        pos = _index_positions(key, len(xv), xv.names)
    else:
        pos = [int(_num1(key)) - 1]
    if not pos or not 0 <= pos[0] < len(xv):
        raise RError("subscript out of bounds")
    out = xv.take(pos[:1])
    out.names = None
    return out


@r("[<-")
def subset1_set(x, *idx, value=NULL):
    idx = list(idx)
    if isinstance(x, DF):
        if len(idx) == 2:
            ri, ci = idx
            cols = [x.names[k] for k in _df_col_positions(x, ci)] if ci is not MISSING_ARG else x.names
            out = x
            for cn in cols:
                out = out.set(cn, subset1_set(out.cols[cn], ri, value=value))
            return out
        raise RError("unsupported data frame assignment")
    if isinstance(x, RList):
        pos = _index_positions(idx[0], len(x), x.names)
        vals = list(x.values)
        for p in pos:
            vals[p] = value
        return RList(vals, x.names)
    xv = _v(x)
    val = _v(value)
    names = list(xv.names) if xv.names is not None else None
    if not idx or idx[0] is MISSING_ARG:
        pos = list(range(len(xv)))
    else:
        iv = _v(idx[0])
        if iv.t in ("chr", "fct"):
            # R: x["new"] <- v appends an element of that name
            names = names if names is not None else [""] * len(xv)
            pos = []
            for nm in rv.strs(iv):
                if nm in names:
                    pos.append(names.index(nm))
                else:
                    names.append(nm)
                    pos.append(len(names) - 1)
        else:
            pos = _index_positions(iv, len(xv), xv.names)
    if not pos:
        return xv
    n_new = max(len(xv), max(pos) + 1)
    if names is not None and len(names) < n_new:
        names = names + [""] * (n_new - len(names))
    if xv.t == "fct":
        vals = xv.to_list() + [None] * (n_new - len(xv))
        vv = rv.rep_len(as_character(val), len(pos))
        levels = list(xv.levels)
        for k, p in enumerate(pos):
            v = vv.get(k)
            if v is not None and v not in levels:
                raise RError("invalid factor level, NA generated")
            vals[p] = v
        out = rv.fct(vals, levels)
        out.attrs = dict(xv.attrs)
        out.names = names
        return out
    tt = rv.common_type([xv.t, val.t]) if len(xv) else val.t
    base = rv.coerce(xv, tt) if xv.t != tt else xv
    a = np.concatenate([base.a, np.full(n_new - len(xv), rv.na_value(tt), dtype=base.a.dtype)]) if n_new > len(xv) else base.a.copy()
    na = np.concatenate([base.na, np.ones(n_new - len(xv), bool)]) if n_new > len(xv) else base.na.copy()
    vv = rv.coerce(rv.rep_len(val if val.t != "fct" else as_character(val), len(pos)), tt)
    for k, p in enumerate(pos):
        a[p] = vv.a[k]
        na[p] = vv.na[k]
    return V(tt, a, na, names, None, dict(xv.attrs))


@r("[[<-")
def subset2_set(x, i, value=NULL):
    if isinstance(x, DF):
        name = _str1(i)
        if value is NULL:
            cols = dict(x.cols)
            cols.pop(name, None)
            return DF(cols, x.nrow, x.groups)
        return x.set(name, _v(value))
    if isinstance(x, RList):
        key = _v(i)
        vals = list(x.values)
        names_ = list(x.names) if x.names else [""] * len(vals)
        if key.t in ("chr", "fct"):
            nm = _str1(key)
            if value is NULL:
                # R: x[["a"]] <- NULL (and x$a <- NULL) removes the element
                if nm in names_:
                    k = names_.index(nm)
                    del vals[k], names_[k]
            elif nm in names_:
                vals[names_.index(nm)] = value
            else:
                vals.append(value)
                names_.append(nm)
        elif value is NULL:
            k = int(_num1(key)) - 1
            if 0 <= k < len(vals):
                del vals[k], names_[k]
        else:
            k = int(_num1(key)) - 1
            while len(vals) <= k:
                vals.append(NULL)
                names_.append("")
            vals[k] = value
        return RList(vals, names_ if any(names_) else None)
    return subset1_set(x, i, value=value)


@r("$<-")
def dollar_set(x, name, value):
    if isinstance(x, DF):
        if value is NULL:
            cols = dict(x.cols)
            cols.pop(name, None)
            return DF(cols, x.nrow, x.groups)
        return x.set(name, _v(value))
    if isinstance(x, RList):
        return subset2_set(x, rv.chr_([name]), value)
    if x is NULL:
        return RList([value], [name])
    raise RError("invalid $<- target")


# -- strings -------------------------------------------------------------------------------------
def _recycle_strs(parts):
    n = max((len(p) for p in parts), default=0)
    if any(len(p) == 0 for p in parts):
        parts = [p for p in parts if len(p)]
        n = max((len(p) for p in parts), default=0)
    return [[p[k % len(p)] for k in range(n)] for p in parts], n


def _paste_strs(x):
    """paste() turns NA into "NA"."""
    if isinstance(x, RList):
        return [_str1(v) if _str1(v) is not None else "NA" for v in x.values]
    v = _v(x)
    s = as_character(v)
    return ["NA" if s.na[k] else s.a[k] for k in range(len(s))]


@r("paste")
def paste(*dots, sep=" ", collapse=NULL, recycle0=False):
    parts = [_paste_strs(v) for _, v in dots_split(dots) if v is not NULL]
    sep_ = _str1(sep, " ")
    rec, n = _recycle_strs(parts)
    out = [sep_.join(p[k] for p in rec) for k in range(n)]
    if collapse is not NULL and collapse is not None:
        return rv.chr_([_str1(collapse).join(out)])
    return rv.chr_(out)


@r("paste0")
def paste0(*dots, collapse=NULL, recycle0=False):
    return paste(*dots, sep="", collapse=collapse)


def _sprintf_one(fmt, args):
    out = []
    i = 0
    ai = 0
    spec = re.compile(r"%(\d+\$)?([-+ 0#]*)(\*|\d+)?(?:\.(\d+))?([sdifeEgGxX%])")
    for m in spec.finditer(fmt):
        out.append(fmt[i:m.start()])
        i = m.end()
        if m.group(5) == "%":
            out.append("%")
            continue
        if m.group(1):
            idx = int(m.group(1)[:-1]) - 1
        else:
            idx = ai
            ai += 1
        v = args[idx]
        conv = m.group(5)
        flags = m.group(2) or ""
        width = m.group(3) or ""
        prec = m.group(4)
        pyfmt = "%" + flags + width + ("." + prec if prec is not None else "") + conv
        if v is None:
            out.append(("%" + flags.replace("0", "") + width + "s") % "NA")
            continue
        if conv == "s":
            if isinstance(v, float):
                v = rv.fmt_num(v)
            out.append(pyfmt % str(v))
        elif conv in "di":
            if isinstance(v, float) and not float(v).is_integer():
                raise RError(f"invalid format '%{conv}'; use format %f, %e, %g or %a for numeric objects")
            out.append(pyfmt % int(v))
        else:
            out.append(pyfmt % float(v))
    out.append(fmt[i:])
    return "".join(out)


@r("sprintf", "gettextf")
def sprintf(fmt, *dots):
    fmts = rv.strs(fmt)
    args = []
    for _, v in dots_split(dots):
        vv = _v(v)
        args.append([vv.get(k) if vv.t != "fct" else as_character(vv).get(k) for k in range(len(vv))])
    n = max([len(fmts)] + [len(a) for a in args]) if args else len(fmts)
    if any(len(a) == 0 for a in args):
        return rv.chr_([])
    out = []
    for k in range(n):
        out.append(_sprintf_one(fmts[k % len(fmts)], [a[k % len(a)] for a in args]))
    return rv.chr_(out)


def _str_map(x, f):
    s = as_character(_v(x))
    return rv.chr_([None if s.na[k] else f(s.a[k]) for k in range(len(s))])


@r("toupper")
def toupper(x):
    return _str_map(x, str.upper)


@r("tolower")
def tolower(x):
    return _str_map(x, str.lower)


@r("trimws")
def trimws(x, which="both", whitespace="[ \t\r\n]"):
    w = _str1(which, "both")
    f = {"both": str.strip, "left": str.lstrip, "right": str.rstrip}[w]
    return _str_map(x, f)


@r("substr", "substring")
def substr(x, start, stop=1000000):
    s = as_character(_v(x))
    st = as_numeric(rv.rep_len(_v(start), len(s)))
    sp = as_numeric(rv.rep_len(_v(stop), len(s)))
    out = []
    for k in range(len(s)):
        if s.na[k]:
            out.append(None)
            continue
        a, b = int(st.a[k]), int(sp.a[k])
        out.append(s.a[k][max(a, 1) - 1:max(b, 0)])
    return rv.chr_(out)


@r("nchar")
def nchar(x, type="chars"):
    s = as_character(_v(x))
    return rv.int_([2 if s.na[k] else len(s.a[k]) for k in range(len(s))])


def _rx(pattern, ignore_case=False, fixed=False, perl=False):
    if fixed:
        return re.compile(re.escape(pattern), re.I if ignore_case else 0)
    p = pattern.replace("[[:space:]]", r"\s").replace("[[:digit:]]", r"\d").replace("[[:alpha:]]", "[A-Za-z]")
    p = p.replace("[[:upper:]]", "[A-Z]").replace("[[:lower:]]", "[a-z]").replace("[[:punct:]]", r"[^\w\s]")
    return re.compile(p, re.I if ignore_case else 0)


@r("grepl")
def grepl(pattern, x, ignore_case=False, perl=False, fixed=False, useBytes=False):
    rx = _rx(_str1(pattern), _flag(ignore_case), _flag(fixed), _flag(perl))
    s = as_character(_v(x))
    return rv.lgl([False if s.na[k] else bool(rx.search(s.a[k])) for k in range(len(s))])


@r("grep")
def grep(pattern, x, ignore_case=False, perl=False, value=False, fixed=False):
    rx = _rx(_str1(pattern), _flag(ignore_case), _flag(fixed))
    s = as_character(_v(x))
    hits = [k for k in range(len(s)) if not s.na[k] and rx.search(s.a[k])]
    if _flag(value):
        return rv.chr_([s.a[k] for k in hits])
    return rv.int_([k + 1 for k in hits])


def _r_repl(repl):
    return re.sub(r"\\(\d)", r"\\g<\1>", repl)


@r("sub")
def sub(pattern, replacement, x, ignore_case=False, perl=False, fixed=False):
    rx = _rx(_str1(pattern), _flag(ignore_case), _flag(fixed))
    rep = _str1(replacement)
    rep = rep if _flag(fixed) else _r_repl(rep)
    return _str_map(x, lambda s: rx.sub(rep if not _flag(fixed) else rep.replace("\\", "\\\\"), s, count=1))


@r("gsub")
def gsub(pattern, replacement, x, ignore_case=False, perl=False, fixed=False):
    rx = _rx(_str1(pattern), _flag(ignore_case), _flag(fixed))
    rep = _str1(replacement)
    rep = rep if _flag(fixed) else _r_repl(rep)
    return _str_map(x, lambda s: rx.sub(rep if not _flag(fixed) else rep.replace("\\", "\\\\"), s))


@r("startsWith")
def startsWith(x, prefix):
    s = as_character(_v(x))
    p = _str1(prefix)
    return rv.lgl([None if s.na[k] else s.a[k].startswith(p) for k in range(len(s))])


@r("endsWith")
def endsWith(x, suffix):
    s = as_character(_v(x))
    p = _str1(suffix)
    return rv.lgl([None if s.na[k] else s.a[k].endswith(p) for k in range(len(s))])


@r("strsplit")
def strsplit(x, split, fixed=False):
    rx = _rx(_str1(split), fixed=_flag(fixed))
    s = as_character(_v(x))
    return RList([rv.chr_(rx.split(s.a[k])) if not s.na[k] else rv.na_of("chr") for k in range(len(s))])


@r("sQuote", "dQuote", "shQuote")
def squote(x, q=False):
    return _str_map(x, lambda s: f"'{s}'")


@r("format")
def format_(x, *rest, nsmall=0, digits=None, big_mark="", width=None, justify="left", trim=False):
    xv = _v(x)
    if xv.t == "num":
        ns = int(_num1(nsmall, 0))
        out = []
        for k in range(len(xv)):
            if xv.na[k]:
                out.append("NA")
            else:
                v = float(xv.a[k])
                # R: 7 significant digits, then at least nsmall decimals
                s = rv.fmt_num(v)
                if ns and "e" not in s and len(s.split(".")[1] if "." in s else "") < ns:
                    s = f"{v:.{ns}f}"
                out.append(s)
        return rv.chr_(out)
    if xv.t in ("date", "dttm"):
        return as_character(xv)
    return as_character(xv)


@r("formatC")
def formatC(x, digits=None, format=None, width=0, flag=""):
    xv = as_numeric(_v(x))
    d = int(_num1(digits, 0)) if digits is not None else None
    f = _str1(format, "g")
    out = []
    for k in range(len(xv)):
        v = xv.a[k]
        if xv.na[k]:
            out.append("NA")
        elif f == "f":
            out.append(f"{v:.{d or 0}f}")
        elif f == "d":
            out.append(str(int(round(v))))
        else:
            out.append(f"{v:.{d or 6}g}")
    # width and flag: "0" pads numbers with zeros, "-" justifies left, else spaces on the left
    w, fl = int(_num1(width, 0)), _str1(flag, "") or ""
    if w:
        for k, s in enumerate(out):
            if len(s) >= w or s == "NA":
                continue
            if "-" in fl:
                out[k] = s.ljust(w)
            elif "0" in fl:
                neg = s.startswith("-")
                out[k] = ("-" if neg else "") + s[1 if neg else 0:].rjust(w - neg, "0")
            else:
                out[k] = s.rjust(w)
    return rv.chr_(out)


# -- math ---------------------------------------------------------------------------------------
def _math(fn, keep_int=False):
    def f(x, *rest, **kw):
        xv = _v(x)
        n = as_numeric(xv)
        with np.errstate(all="ignore"):
            out = V("num", fn(n.a), None, xv.names)
        return out
    return f


for _name, _fn in [("sqrt", np.sqrt), ("exp", np.exp), ("log10", np.log10), ("log2", np.log2),
                   ("abs", np.abs), ("floor", np.floor), ("ceiling", np.ceil), ("trunc", np.trunc),
                   ("log1p", np.log1p), ("expm1", np.expm1), ("sign", np.sign)]:
    r(_name)(_math(_fn))


@r("log")
def log(x, base=math.e):
    n = as_numeric(_v(x))
    b = _num1(base, math.e)
    with np.errstate(all="ignore"):
        return V("num", np.log(n.a) / (math.log(b) if b != math.e else 1.0))


def r_round(values: np.ndarray, digits: int) -> np.ndarray:
    """R's round(): half to even on the decimal representation (R >= 4.0.0)."""
    out = np.empty_like(values, dtype=np.float64)
    for k, v in enumerate(values):
        if math.isnan(v) or math.isinf(v):
            out[k] = v
            continue
        out[k] = _round_one(float(v), digits)
    return out


def _round_one(x, d):
    # R 4's algorithm: the candidates from a long double multiplication, pick the
    # closest representable; Python's round() (correctly rounded, half-even on
    # the exact binary value) agrees on nearly all inputs
    if d > 15:
        return x
    return round(x, d)


@r("round")
def round_(x, digits=0):
    xv = _v(x)
    d = int(_num1(digits, 0))
    if xv.t == "int":
        return xv
    n = as_numeric(xv)
    return V("num", r_round(n.a, d), None, xv.names, None, {k: v for k, v in xv.attrs.items() if k == "label"})


@r("signif")
def signif(x, digits=6):
    n = as_numeric(_v(x))
    d = int(_num1(digits, 6))
    out = []
    for v in n.a:
        if math.isnan(v) or v == 0:
            out.append(v)
        else:
            out.append(round(v, d - int(math.floor(math.log10(abs(v)))) - 1))
    return rv.num(out)


def _numeric_values(dots, na_rm):
    vals = []
    for _, v in dots_split(dots):
        if isinstance(v, RList):
            v = unlist(v)
        vv = _v(v)
        if vv.t == "fct":
            raise RError("'Summary' not meaningful for factors")
        vals.append(vv)
    allv = rv.combine(vals) if vals else rv.empty("num")
    if allv.t == "chr":
        return allv, None
    n = as_numeric(allv)
    mask = n.na | np.isnan(n.a)
    if na_rm:
        return n.a[~mask], False
    return n.a, bool(mask.any())


@r("sum")
def sum_(*dots, na_rm=False):
    vals = [v for _, v in dots_split(dots)]
    all_int = all(isinstance(v, V) and v.t in ("int", "lgl") for v in vals)
    a, has_na = _numeric_values(dots, _flag(na_rm))
    if has_na:
        return rv.na_of("int" if all_int else "num")
    s = float(np.sum(a)) if len(a) else 0.0
    return rv.int_([int(s)]) if all_int else rv.num([s])


@r("prod")
def prod(*dots, na_rm=False):
    a, has_na = _numeric_values(dots, _flag(na_rm))
    return rv.num([float(np.prod(a)) if not has_na else np.nan])


@r("mean")
def mean(x, *rest, na_rm=False, trim=0):
    xv = _v(x)
    if xv.t in ("chr", "fct"):
        return rv.na_of("num")
    n = as_numeric(xv)
    mask = np.isnan(n.a)
    if mask.any() and not _flag(na_rm):
        return rv.num([None])
    a = n.a[~mask]
    if not len(a):
        return rv.num([np.nan])
    return rv.num([float(np.mean(a))])


@r("median", "stats::median")
def median(x, na_rm=False, *rest):
    n = as_numeric(_v(x))
    mask = np.isnan(n.a)
    if mask.any() and not _flag(na_rm):
        return rv.num([None])
    a = n.a[~mask]
    return rv.num([float(np.median(a)) if len(a) else None])


@r("var", "stats::var")
def var(x, y=NULL, na_rm=False):
    n = as_numeric(_v(x))
    mask = np.isnan(n.a)
    if mask.any() and not _flag(na_rm):
        return rv.num([None])
    a = n.a[~mask]
    return rv.num([float(np.var(a, ddof=1)) if len(a) > 1 else None])


@r("sd", "stats::sd")
def sd(x, na_rm=False):
    v = var(x, na_rm=na_rm)
    return rv.num([math.sqrt(v.a[0]) if not v.na[0] else None])


def _minmax(dots, na_rm, fn, empty_val):
    vals = [v for _, v in dots_split(dots)]
    all_int = all(isinstance(v, V) and v.t in ("int", "lgl") for v in vals)
    if any(isinstance(v, V) and v.t == "chr" for v in vals):
        s = rv.combine([_v(v) for v in vals])
        vv = [s.a[k] for k in range(len(s)) if not s.na[k]]
        return rv.chr_([fn(vv, key=rv.sort_key_str)]) if vv else rv.na_of("chr")
    if any(isinstance(v, V) and v.t in ("date", "dttm") for v in vals):
        s = rv.combine([_v(v) for v in vals])
        ok = s.a[~np.isnan(s.a)]
        return V(s.t, np.array([fn(ok) if len(ok) else np.nan]))
    a, has_na = _numeric_values(dots, _flag(na_rm))
    if has_na:
        return rv.na_of("int" if all_int else "num")
    if not len(a):
        return rv.num([empty_val])
    val = float(fn(a))
    return rv.int_([int(val)]) if all_int else rv.num([val])


@r("max")
def max_(*dots, na_rm=False):
    return _minmax(dots, na_rm, max, -math.inf)


@r("min")
def min_(*dots, na_rm=False):
    return _minmax(dots, na_rm, min, math.inf)


@r("range")
def range_(*dots, na_rm=False):
    return rv.combine([min_(*dots, na_rm=na_rm), max_(*dots, na_rm=na_rm)])


@r("pmax")
def pmax(*dots, na_rm=False):
    vs = [as_numeric(_v(v)) for _, v in dots_split(dots)]
    n = max(len(v) for v in vs)
    a = np.vstack([rv.rep_len(v, n).a for v in vs])
    with np.errstate(all="ignore"):
        out = np.nanmax(a, axis=0) if _flag(na_rm) else np.max(a, axis=0)
    return rv.num(out.tolist())


@r("pmin")
def pmin(*dots, na_rm=False):
    vs = [as_numeric(_v(v)) for _, v in dots_split(dots)]
    n = max(len(v) for v in vs)
    a = np.vstack([rv.rep_len(v, n).a for v in vs])
    with np.errstate(all="ignore"):
        out = np.nanmin(a, axis=0) if _flag(na_rm) else np.min(a, axis=0)
    return rv.num(out.tolist())


@r("any")
def any_(*dots, na_rm=False):
    vs = [rv.as_logical(_v(v)) for _, v in dots_split(dots)]
    allv = rv.combine(vs) if vs else rv.empty("lgl")
    if (allv.a & ~allv.na).any():
        return rv.lgl([True])
    if allv.na.any() and not _flag(na_rm):
        return rv.lgl([None])
    return rv.lgl([False])


@r("all")
def all_(*dots, na_rm=False):
    vs = [rv.as_logical(_v(v)) for _, v in dots_split(dots)]
    allv = rv.combine(vs) if vs else rv.empty("lgl")
    if (~allv.a & ~allv.na).any():
        return rv.lgl([False])
    if allv.na.any() and not _flag(na_rm):
        return rv.lgl([None])
    return rv.lgl([True])


@r("cumsum")
def cumsum(x):
    xv = _v(x)
    n = as_numeric(xv)
    out = np.cumsum(n.a)
    if xv.t in ("int", "lgl"):
        na = np.isnan(out)
        return V("int", np.where(na, 0, out).astype(np.int64), na)
    return rv.num(out.tolist())


@r("which")
def which(x, arr_ind=False, use_names=True):
    xv = rv.as_logical(_v(x))
    return rv.int_([k + 1 for k in range(len(xv)) if xv.a[k] and not xv.na[k]])


@r("which.max")
def which_max(x):
    n = as_numeric(_v(x))
    return rv.int_([int(np.nanargmax(n.a)) + 1]) if len(n) else rv.empty("int")


@r("which.min")
def which_min(x):
    n = as_numeric(_v(x))
    return rv.int_([int(np.nanargmin(n.a)) + 1]) if len(n) else rv.empty("int")


@r("quantile", "stats::quantile")
def quantile(x, probs=None, na_rm=False, type=7, names=True):
    n = as_numeric(_v(x))
    if not _flag(na_rm) and np.isnan(n.a).any():
        raise RError("missing values and NaN's not allowed if 'na.rm' is FALSE")
    a = n.a[~np.isnan(n.a)]
    p = as_numeric(_v(probs)).a if probs is not None else np.array([0, .25, .5, .75, 1])
    # Hyndman and Fan's nine types, as R numbers them
    methods = {1: "inverted_cdf", 2: "averaged_inverted_cdf", 3: "closest_observation", 4: "interpolated_inverted_cdf",
               5: "hazen", 6: "weibull", 7: "linear", 8: "median_unbiased", 9: "normal_unbiased"}
    tp = int(_num1(type, 7))
    if tp not in methods:
        raise RError("'type' must be one of 1 to 9")
    out = np.quantile(a, p, method=methods[tp]) if len(a) else np.full(len(p), np.nan)
    return rv.num(out.tolist(), [f"{rv.fmt_num(q * 100)}%" for q in p] if _flag(names, True) else None)


@r("IQR")
def IQR(x, na_rm=False):
    q = quantile(x, rv.num([0.25, 0.75]), na_rm=na_rm)
    return rv.num([q.a[1] - q.a[0]])


# distributions
@r("qt")
def qt(p, df, lower_tail=True):
    pv = as_numeric(_v(p))
    dv = rv.rep_len(as_numeric(_v(df)), len(pv))
    out = sps.t.ppf(pv.a if _flag(lower_tail, True) else 1 - pv.a, dv.a)
    return rv.num(out.tolist())


@r("qnorm")
def qnorm(p, mean=0, sd=1, lower_tail=True):
    pv = as_numeric(_v(p))
    out = sps.norm.ppf(pv.a if _flag(lower_tail, True) else 1 - pv.a, _num1(mean, 0), _num1(sd, 1))
    return rv.num(out.tolist())


@r("pnorm")
def pnorm(q, mean=0, sd=1, lower_tail=True):
    qv = as_numeric(_v(q))
    out = sps.norm.cdf(qv.a, _num1(mean, 0), _num1(sd, 1))
    return rv.num((out if _flag(lower_tail, True) else 1 - out).tolist())


@r("pt")
def pt(q, df, lower_tail=True):
    qv = as_numeric(_v(q))
    out = sps.t.cdf(qv.a, _num1(df))
    return rv.num((out if _flag(lower_tail, True) else 1 - out).tolist())


@r("pchisq")
def pchisq(q, df, lower_tail=True):
    qv = as_numeric(_v(q))
    out = sps.chi2.cdf(qv.a, _num1(df))
    return rv.num((out if _flag(lower_tail, True) else 1 - out).tolist())


# -- vectors -------------------------------------------------------------------------------------
@r("rep")
def rep(x, times=MISSING_ARG, each=1, length_out=MISSING_ARG):
    xv = _v(x) if not isinstance(x, RList) else x
    if isinstance(xv, RList):
        vals = list(xv.values) * int(_num1(times, 1))
        return RList(vals)
    e = int(_num1(each, 1))
    idx = np.repeat(np.arange(len(xv)), e)
    if times is not MISSING_ARG:
        t = as_numeric(_v(times))
        if len(t) == 1:
            idx = np.tile(idx, int(t.a[0]))
        else:
            idx = np.repeat(idx, t.a.astype(int))
    if length_out is not MISSING_ARG:
        lo = int(_num1(length_out))
        idx = np.resize(idx, lo) if len(idx) else idx
    out = xv.take(idx)
    out.names = None
    return out


@r("rep_len")
def rep_len_(x, length_out):
    return rv.rep_len(_v(x), int(_num1(length_out)))


@r("rev")
def rev(x):
    if isinstance(x, RList):
        return RList(list(reversed(x.values)), list(reversed(x.names)) if x.names else None)
    xv = _v(x)
    return xv.take(np.arange(len(xv))[::-1])


@r("sort")
def sort(x, decreasing=False, na_last=None):
    xv = _v(x)
    keep = xv.where(~xv.na)
    o = rv.order([keep], [_flag(decreasing)])
    return keep.take(o)


@r("order")
def order(*dots, decreasing=False, na_last=True, method=None):
    keys = [_v(v) for _, v in dots_split(dots)]
    dec = _flag(decreasing)
    o = rv.order(keys, [dec] * len(keys))
    return rv.int_((o + 1).tolist())


@r("rank")
def rank(x, ties_method="average", na_last=True):
    n = as_numeric(_v(x))
    return rv.num(sps.rankdata(n.a, method="average").tolist())


@r("unique")
def unique(x, *rest):
    if isinstance(x, DF):
        from .dplyr import distinct_rows
        return distinct_rows(x, x.names)
    xv = _v(x)
    out = rv.unique_values(xv)
    return out


@r("duplicated")
def duplicated(x, *rest):
    xv = _v(x)
    seen = set()
    out = []
    for k in range(len(xv)):
        key = xv.get(k)
        out.append(key in seen)
        seen.add(key)
    return rv.lgl(out)


@r("table")
def table(*dots, useNA="no"):
    parts = [_v(v) for _, v in dots_split(dots)]
    x = parts[0]
    lv = rv.levels_of(x)
    s = as_character(x)
    counts = {l: 0 for l in lv}
    for k in range(len(s)):
        if not s.na[k]:
            counts[s.a[k]] = counts.get(s.a[k], 0) + 1
    return rv.int_(list(counts.values()), list(counts.keys()))


@r("tabulate")
def tabulate(bin, nbins=None):
    b = as_numeric(_v(bin))
    nb = int(_num1(nbins, max(b.a) if len(b) else 0))
    out = [0] * nb
    for v in b.a:
        if not math.isnan(v) and 1 <= v <= nb:
            out[int(v) - 1] += 1
    return rv.int_(out)


@r("head", "utils::head")
def head(x, n=6):
    k = int(_num1(n, 6))
    size = x.nrow if isinstance(x, DF) else len(x)
    k = k if k >= 0 else max(size + k, 0)
    k = min(k, size)
    if isinstance(x, DF):
        return x.take(np.arange(k))
    if isinstance(x, RList):
        return RList(x.values[:k], x.names[:k] if x.names else None)
    return _v(x).take(np.arange(k))


@r("tail", "utils::tail")
def tail(x, n=6):
    k = int(_num1(n, 6))
    size = x.nrow if isinstance(x, DF) else len(x)
    k = min(k if k >= 0 else max(size + k, 0), size)
    if isinstance(x, DF):
        return x.take(np.arange(size - k, size))
    return _v(x).take(np.arange(size - k, size))


@r("seq_len")
def seq_len(length_out):
    return rv.int_(list(range(1, int(_num1(length_out)) + 1)))


@r("seq_along")
def seq_along(along_with):
    n = len(along_with) if not isinstance(along_with, DF) else len(along_with.cols)
    return rv.int_(list(range(1, n + 1)))


@r("seq")
def seq(from_=1, to=MISSING_ARG, by=MISSING_ARG, length_out=MISSING_ARG, along_with=MISSING_ARG):
    a = _num1(from_, 1)
    if to is MISSING_ARG and by is MISSING_ARG and length_out is MISSING_ARG:
        return _colon(rv.num([1]), rv.num([a]))
    b = _num1(to)
    if length_out is not MISSING_ARG:
        n = int(_num1(length_out))
        return rv.num(np.linspace(a, b, n).tolist())
    step = _num1(by, 1.0 if b >= a else -1.0)
    if step == 0 or (b - a) * step < 0:
        raise RError("wrong sign in 'by' argument")
    n = int(math.floor((b - a) / step + 1e-10)) + 1
    vals = [a + k * step for k in range(n)]
    if all(float(v).is_integer() for v in vals) and isinstance(from_, V) and from_.t == "int":
        return rv.int_([int(v) for v in vals])
    return rv.num(vals)


@r("setdiff")
def setdiff(x, y):
    xv, yv = _v(x), _v(y)
    ys = set(rv.strs(yv))
    u = rv.unique_values(xv)
    return u.where(np.array([s not in ys for s in rv.strs(u)], bool))


@r("union")
def union(x, y):
    return rv.unique_values(rv.combine([_v(x), _v(y)]))


@r("intersect")
def intersect(x, y):
    xv, yv = _v(x), _v(y)
    ys = set(rv.strs(yv))
    u = rv.unique_values(xv)
    return u.where(np.array([s in ys for s in rv.strs(u)], bool))


@r("cut")
def cut(x, breaks, labels=NULL, include_lowest=False, right=True, ordered_result=False):
    xv = as_numeric(_v(x))
    b = as_numeric(_v(breaks)).a
    rt = _flag(right, True)
    inc = _flag(include_lowest)
    nb = len(b) - 1
    if labels is NULL or labels is None or (isinstance(labels, V) and labels.t == "lgl" and len(labels) == 1):
        def f(v):
            return rv.fmt_num(v)
        labs = [(f"({f(b[k])},{f(b[k + 1])}]" if rt else f"[{f(b[k])},{f(b[k + 1])})") for k in range(nb)]
    else:
        labs = rv.strs(labels)
    codes = []
    for v in xv.a:
        if math.isnan(v):
            codes.append(-1)
            continue
        c_ = -1
        for k in range(nb):
            lo, hi = b[k], b[k + 1]
            if rt:
                ok = (lo < v <= hi) or (inc and k == 0 and v == lo)
            else:
                ok = (lo <= v < hi) or (inc and k == nb - 1 and v == hi)
            if ok:
                c_ = k
                break
        codes.append(c_)
    codes = np.array(codes, np.int64)
    return V("fct", codes, codes < 0, None, labs)


@r("findInterval")
def findInterval(x, vec):
    xv = as_numeric(_v(x)).a
    b = as_numeric(_v(vec)).a
    return rv.int_(np.searchsorted(b, xv, side="right").tolist())


# -- apply family ------------------------------------------------------------------------------
def _items(x):
    if isinstance(x, RList):
        return list(x.values), x.names
    if isinstance(x, DF):
        return list(x.cols.values()), x.names
    xv = _v(x)
    return [xv.take([k]).copy(names=None) for k in range(len(xv))], xv.names


@r("lapply", "purrr::map", "map", ctx=True)
def lapply(X, FUN, *dots, _ctx=None):
    items, names_ = _items(X)
    f = lambda_of(FUN) if isinstance(FUN, Formula) else FUN
    extra = [v for _, v in dots_split(dots)]
    out = [_ctx.call(f, it, *extra) for it in items]
    return RList(out, names_)


@r("sapply", "vapply", "purrr::map_chr", "map_chr", "purrr::map_dbl", "map_dbl", "purrr::map_lgl", "map_lgl", ctx=True)
def sapply(X, FUN, *dots, FUN_VALUE=None, USE_NAMES=True, simplify=True, _ctx=None):
    res = lapply(X, FUN, *dots, _ctx=_ctx)
    if all(isinstance(v, V) and len(v) == 1 for v in res.values) and res.values:
        out = rv.combine(res.values)
        names_ = res.names
        if names_ is None and isinstance(X, V) and X.t == "chr" and _flag(USE_NAMES, True):
            names_ = rv.strs(X)
        out.names = names_
        return out
    return res


@r("Map", "mapply", ctx=True)
def Map(f, *dots, _ctx=None):
    lists = [_items(v)[0] for _, v in dots_split(dots)]
    n = max(len(l) for l in lists)
    fn = lambda_of(f) if isinstance(f, Formula) else f
    out = [_ctx.call(fn, *[l[k % len(l)] for l in lists]) for k in range(n)]
    return RList(out, _items(dots_split(dots)[0][1])[1])


@r("do.call", ctx=True)
def do_call(what, args, quote=False, envir=None, _ctx=None):
    f = what
    if isinstance(what, V):
        from ..interp import Env
        f = Env().lookup_fn(_str1(what))
    items = args.items() if isinstance(args, RList) else [(None, args)]
    from ..interp import Lit
    from ...r.ast import Arg
    return _ctx.interp.apply(f, [Arg(n or None, Lit(v)) for n, v in items], _ctx.env)


@r("Reduce", ctx=True)
def Reduce(f, x, accumulate=False, _ctx=None):
    items, _ = _items(x)
    if not items:
        return NULL
    acc = items[0]
    seen = [acc]
    for it in items[1:]:
        acc = _ctx.call(f, acc, it)
        seen.append(acc)
    if not _flag(accumulate):
        return acc
    # every step; one value each: simplified to a vector, as R's simplify = TRUE does
    if all(isinstance(s, V) and len(s) == 1 for s in seen):
        return rv.combine([s for s in seen], None)
    return RList(seen, None)


@r("Filter", ctx=True)
def Filter(f, x, _ctx=None):
    items, names_ = _items(x)
    keep = [k for k, it in enumerate(items) if rv.is_true(_ctx.call(f, it))]
    if isinstance(x, RList):
        return RList([items[k] for k in keep], [names_[k] for k in keep] if names_ else None)
    return _v(x).take(keep)


@r("exists", ctx=True)
def exists(x, *rest, _ctx=None):
    return rv.lgl([_ctx.env.has(_str1(x))])


@r("Sys.Date")
def sys_date():
    return rv.parse_dates(rv.chr_(["2025-01-01"]))


# -- dates ------------------------------------------------------------------------------------------
@r("as.Date", "lubridate::as_date", "as_date")
def as_Date(x, *rest, format=None, origin=None, tz=None):
    xv = _v(x)
    if xv.t == "date":
        return xv.copy(attrs={})
    if xv.t == "dttm":
        return V("date", np.floor(xv.a / 86400.0))
    if xv.t in ("chr", "fct"):
        return rv.parse_dates(as_character(xv))
    if xv.t in ("num", "int"):
        return V("date", as_numeric(xv).a)
    raise RError("do not know how to convert to Date")


@r("as.POSIXct")
def as_POSIXct(x, *rest, tz=None, format=None):
    xv = _v(x)
    if xv.t == "date":
        return V("dttm", xv.a * 86400.0)
    return xv


@r("difftime")
def difftime(time1, time2, units="days"):
    a, b = _v(time1), _v(time2)
    return rv.arith("-", a, b)


@r("lubridate::interval", "interval")
def interval(start, end):
    s, e = _v(start), _v(end)
    sa = s.a / (86400.0 if s.t == "dttm" else 1.0)
    ea = e.a / (86400.0 if e.t == "dttm" else 1.0)
    out = rv.num((ea - sa).tolist())
    out.attrs["interval"] = True
    out.attrs["start_days"] = sa
    return out


@r("lubridate::duration", "duration")
def duration(num=0, units="seconds"):
    n = as_numeric(_v(num))
    u = _str1(units, "seconds")
    days = n.a * {"seconds": 1 / 86400, "days": 1.0, "weeks": 7.0, "years": 365.25, "months": 365.25 / 12}.get(u, 1.0)
    out = rv.num(days.tolist())
    out.attrs["interval"] = True
    return out


@r("time_length", "lubridate::time_length")
def time_length(x, unit="days"):
    return _as_num_units(_v(x), _str1(unit, "days"))


def _as_num_units(xv, unit):
    days = as_numeric(xv).a
    f = {"days": 1.0, "day": 1.0, "weeks": 1 / 7, "months": 12 / 365.25, "month": 12 / 365.25,
         "years": 1 / 365.25, "year": 1 / 365.25, "hours": 24.0, "seconds": 86400.0}.get(unit, 1.0)
    if unit in ("months", "month") and "start_days" in xv.attrs:
        # lubridate: months of an interval are calendar months
        out = []
        for s, d in zip(xv.attrs["start_days"], days):
            if math.isnan(s) or math.isnan(d):
                out.append(np.nan)
                continue
            out.append(_calendar_months(s, s + d))
        return rv.num(out)
    return rv.num((days * f).tolist())


def _calendar_months(s_days, e_days):
    s = np.datetime64(int(math.floor(s_days)), "D").astype(object)
    e = np.datetime64(int(math.floor(e_days)), "D").astype(object)
    months = (e.year - s.year) * 12 + (e.month - s.month)
    import calendar
    import datetime as dt

    def add_months(d, m):
        y, mo = divmod(d.month - 1 + m, 12)
        y += d.year
        mo += 1
        day = min(d.day, calendar.monthrange(y, mo)[1])
        return dt.date(y, mo, day)

    anchor = add_months(s, months)
    if anchor > e:
        months -= 1
        anchor = add_months(s, months)
    nxt = add_months(s, months + 1)
    frac = (e - anchor).days / max((nxt - anchor).days, 1)
    return months + frac


@r("day2month")
def day2month(x):
    n = as_numeric(_v(x))
    out = V("num", n.a / 30.4375, None, n.names)
    out.attrs = {k: v for k, v in _v(x).attrs.items() if k == "label"}
    return out


# -- misc ------------------------------------------------------------------------------------------
@r("Negate", ctx=True)
def Negate(f, _ctx=None):
    return PyFunction(lambda *a, **k: rv.logic_not(_v(_ctx.call(f, *a, **k))))


@r("conditionMessage")
def conditionMessage(c):
    if isinstance(c, RList):
        for k, v in c.items():
            if k == "message":
                return v
    raise RError("no 'message' in this condition")


def _condition(msg, cls):
    out = RList([rv.chr_([msg]), NULL], ["message", "call"])
    out.attrs["class"] = ({"error": ["simpleError", "error", "condition"], "warning": ["simpleWarning", "warning", "condition"],
                                  "message": ["simpleMessage", "message", "condition"]}[cls])
    return out


@r("tryCatch", ctx=True, quote=("expr", "finally_"))
def tryCatch(expr=NULL, *dots, error=NULL, warning=NULL, message=NULL, finally_=NULL, _ctx=None):
    """R's tryCatch(): the handlers of error, warning and message; finally, after the expression
    (whatever happened)."""
    handlers = {"error": error, "warning": warning, "message": message}
    catching = {k for k in ("warning", "message") if handlers[k] is not NULL}
    try:
        _CATCHING.append(catching)
        try:
            return _ctx.eval(expr) if isinstance(expr, Q) else expr
        finally:
            _CATCHING.pop()
    except RCondition as c:
        if c.cls not in catching:
            raise
        return _ctx.call(handlers[c.cls], _condition(c.msg, c.cls))
    except RError as e:
        if error is NULL:
            raise
        return _ctx.call(error, _condition(str(e), "error"))
    finally:
        if isinstance(finally_, Q):
            _ctx.eval(finally_)


@r("try", ctx=True, quote=("expr",))
def try_(expr=NULL, silent=False, outFile=None, _ctx=None):
    """R's try(): the value, or the error as a string of class "try-error"."""
    try:
        return _ctx.eval(expr) if isinstance(expr, Q) else expr
    except RError as e:
        out = rv.chr_([f"Error : {e}\n"])
        out.attrs["class"] = rv.chr_(["try-error"])
        out.attrs["condition"] = _condition(str(e), "error")
        return out


@r("get", ctx=True)
def get(x, *rest, envir=None, mode="any", inherits=True, ifnotfound=NULL, _ctx=None):
    name = _str1(x)
    if not _ctx.env.has(name):
        raise RError(f"object '{name}' not found")
    return _ctx.eval(name)


@r("assign", ctx=True)
def assign(x, value, *rest, pos=None, envir=None, inherits=False, _ctx=None):
    _ctx.env.assign(_str1(x), value)
    return value


@r("is.element")
def is_element(el, table):
    return rv.match_in(_v(el), _v(table))


@r("interaction")
def interaction(*dots, sep="."):
    parts = [as_character(_v(v)) for _, v in dots_split(dots)]
    return rv.factor(paste(*parts, sep=sep))


@r("environment", "globalenv", "emptyenv", ctx=True)
def environment(*a, _ctx=None):
    return _ctx.env


@r("Sys.time")
def sys_time():
    return V("dttm", np.array([0.0]))


__all__ = ["Q"]
