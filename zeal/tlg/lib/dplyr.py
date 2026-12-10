# SPDX-License-Identifier: MIT
"""dplyr and tidyr verbs (and tidyselect), with data masking."""
from __future__ import annotations

import numpy as np

from ...r import parse
from ...r.ast import Call, Const, Sym
from .. import vec as rv
from ..frame import DF, as_df
from ..interp import Formula, Lit, lambda_of
from ..rfun import MISSING_ARG, Named, Q, dots_split, r
from ..vec import NULL, RError, RList, V, as_character, is_null
from .base import _flag, _num1, _str1, _v


# -- helpers ------------------------------------------------------------------------------------
def q_of(x, ctx=None):
    """A quoted argument: Q, or a string of R code (from Python)."""
    if isinstance(x, Q):
        return x
    if isinstance(x, str):
        return Q(parse(x).statements[0].expr, ctx.env if ctx else None)
    return Q(Lit(x), ctx.env if ctx else None)


def _df(x):
    if isinstance(x, DF):
        return x
    return as_df(x)


def _keep_ard(fn):
    """A verb on an ARD (cards) answers an ARD: the rows it keeps, updated."""
    import functools

    @functools.wraps(fn)
    def w(data, *a, **k):
        out = fn(data, *a, **k)
        if hasattr(data, "from_df") and isinstance(out, DF) and out.has("..ard_row.."):
            return type(data).from_df(out)
        return out
    return w


def scatter(parts, n, like=None):
    """Per-group results [(rows, V)] as one vector of n values."""
    parts = [(idx, v) for idx, v in parts]
    vs = [v for _, v in parts if v is not NULL]
    if not vs:
        return NULL
    if all(v.t == "fct" for v in vs):
        levels = []
        for v in vs:
            for l in v.levels:
                if l not in levels:
                    levels.append(l)
        vals = [None] * n
        for idx, v in parts:
            vv = rv.rep_len(v, len(idx))
            for k, i in enumerate(idx):
                vals[i] = vv.get(k)
        out = rv.fct(vals, levels)
        out.attrs = dict(vs[0].attrs)
        return out
    t = rv.common_type([v.t for v in vs]) if len({v.t for v in vs}) > 1 else vs[0].t
    if t in ("date", "dttm"):
        a = np.full(n, np.nan)
        for idx, v in parts:
            a[idx] = rv.rep_len(v, len(idx)).a
        return V(t, a)
    out = rv.na_of(t, n)
    a, na = out.a.copy(), out.na.copy()
    for idx, v in parts:
        vv = rv.coerce(rv.rep_len(v, len(idx)), t)
        a[idx] = vv.a
        na[idx] = vv.na
    if t == "num":
        a = a.astype(np.float64)
    res = V(t, a, na, None, None, dict(vs[0].attrs))
    return res


class Spliced:
    """What across() and pick() return inside a verb: several columns."""

    def __init__(self, cols: dict):
        self.cols = cols


def _dot_name(n, q):
    if n:
        return n
    e = q.expr if isinstance(q, Q) else q
    from ...r import text
    return text(e)


def _walrus(q: Q, ctx):
    """``!!name := value`` / ``"name" := value``: (name, value expression)."""
    e = q.expr
    if isinstance(e, Call) and e.fname == ":=":
        lhs, rhs = e.args[0].value, e.args[1].value
        if isinstance(lhs, Call) and lhs.fname == "!" and isinstance(lhs.args[0].value, Call) and lhs.args[0].value.fname == "!":
            name = _str1(ctx.eval(lhs.args[0].value.args[0].value, q.env))
        elif isinstance(lhs, Sym):
            name = lhs.name
        elif isinstance(lhs, Const):
            name = str(lhs.value)
        else:
            name = _str1(ctx.eval(lhs, q.env))
        return name, Q(rhs, q.env)
    return None, q


def _groups_of(df: DF, by, ctx):
    if by is not None and by is not MISSING_ARG and not is_null(by):
        cols = select_names(by, df, ctx)
        return cols
    return list(df.groups)


# -- tidyselect --------------------------------------------------------------------------------------
SELECTORS = {}


def selector(name):
    def deco(fn):
        SELECTORS[name] = fn
        return fn
    return deco


def select_vars(q, df: DF, ctx, extra_selectors=None, allow_rename=True, strict=True):
    """tidyselect: [(new name, column)]."""
    if q is None or q is MISSING_ARG:
        return []
    if isinstance(q, (list, tuple)):
        out = []
        for x in q:
            for p in select_vars(x, df, ctx, extra_selectors, allow_rename, strict):
                if p not in out:
                    out.append(p)
        return out
    if isinstance(q, str):
        if q in df.cols:
            return [(q, q)]
        q = q_of(q, ctx)
    if isinstance(q, V):
        return [(s, s) for s in _names_or_positions(q, df, strict)]
    if not isinstance(q, Q):
        q = Q(Lit(q), ctx.env if ctx else None)
    sels = dict(SELECTORS)
    if extra_selectors:
        sels.update(extra_selectors)
    names = df.names

    def ev(e):
        if isinstance(e, Lit):
            return [(s, s) for s in _names_or_positions(_v(e.value), df, strict)]
        if isinstance(e, Sym):
            if e.name in df.cols:
                return [(e.name, e.name)]
            try:
                val = ctx.eval(e, q.env)
            except RError:
                if strict:
                    raise RError(f"Column `{e.name}` doesn't exist.")
                return []
            return [(s, s) for s in _names_or_positions(_v(val), df, strict)]
        if isinstance(e, Const):
            if e.kind == "str":
                if e.value not in df.cols and strict:
                    raise RError(f"Column `{e.value}` doesn't exist.")
                return [(e.value, e.value)] if e.value in df.cols else []
            if e.kind in ("num", "int"):
                k = int(e.value)
                return [(names[k - 1], names[k - 1])]
        if isinstance(e, Call):
            fn = e.fname
            if fn is None and isinstance(e.fn, Call) and e.fn.fname == "::":
                fn = e.fn.args[1].value.name
            if fn == "c":
                out = []
                for a in e.args:
                    part = ev(a.value)
                    if a.name and len(part) == 1:
                        part = [(a.name, part[0][1])]
                    for p in part:
                        if p not in out:
                            out.append(p)
                return out
            if fn in ("-", "!") and len(e.args) == 1:
                return ("exclude", ev(e.args[0].value))
            if fn == ":":
                a = ev(e.args[0].value)
                b = ev(e.args[1].value)
                ia, ib = names.index(a[0][1]), names.index(b[0][1])
                rng = names[ia:ib + 1] if ia <= ib else names[ib:ia + 1][::-1]
                return [(s, s) for s in rng]
            if fn == "(":
                return ev(e.args[0].value)
            def pos(res):
                # !x: every column but those of x
                if isinstance(res, tuple):
                    excl = {s for _, s in res[1]}
                    return [(s, s) for s in names if s not in excl]
                return res
            if fn in ("&",):
                a = dict((s, s) for _, s in pos(ev(e.args[0].value)))
                b = [p for p in pos(ev(e.args[1].value)) if p[1] in a]
                return b
            if fn in ("|",):
                out = list(pos(ev(e.args[0].value)))
                for p in pos(ev(e.args[1].value)):
                    if p not in out:
                        out.append(p)
                return out
            if fn in sels:
                args = [ctx.eval(a.value, q.env) for a in e.args if a.value is not None]
                kw = {a.name: ctx.eval(a.value, q.env) for a in e.args if a.name}
                pos = [ctx.eval(a.value, q.env) for a in e.args if not a.name]
                del args
                return [(s, s) for s in sels[fn](df, ctx, *pos, **kw)]
            val = ctx.eval(e, q.env)
            return [(s, s) for s in _names_or_positions(_v(val), df, strict)]
        val = ctx.eval(e, q.env)
        return [(s, s) for s in _names_or_positions(_v(val), df, strict)]

    expr = q.expr
    # a top-level c() with exclusions: start from everything when the first is one
    parts = expr.args if isinstance(expr, Call) and expr.fname == "c" else [None]
    if parts == [None]:
        res = ev(expr)
        if isinstance(res, tuple):
            excl = {s for _, s in res[1]}
            return [(s, s) for s in names if s not in excl]
        return res
    out = []
    first = True
    for a in parts:
        res = ev(a.value)
        if isinstance(res, tuple):
            if first:
                out = [(s, s) for s in names]
            excl = {s for _, s in res[1]}
            out = [p for p in out if p[1] not in excl]
        else:
            if a.name and len(res) == 1:
                res = [(a.name, res[0][1])]
            for p in res:
                if p not in out:
                    out.append(p)
        first = False
    return out


def _names_or_positions(v: V, df: DF, strict=True):
    if v.t in ("chr", "fct"):
        out = []
        for s in rv.strs(v):
            if s not in df.cols:
                if strict:
                    raise RError(f"Column `{s}` doesn't exist.")
                continue
            out.append(s)
        return out
    if v.t in ("int", "num"):
        return [df.names[int(k) - 1] for k in v.to_list() if k is not None]
    if v.t == "lgl" and len(v) == len(df.cols):
        return [n for n, m in zip(df.names, v.to_list()) if m]
    return []


def select_names(q, df, ctx, **kw):
    return [s for _, s in select_vars(q, df, ctx, **kw)]


@selector("everything")
def _everything(df, ctx, *a, **k):
    return list(df.names)


@selector("last_col")
def _last_col(df, ctx, offset=None, *a):
    return [df.names[-1]]


@selector("starts_with")
def _starts_with(df, ctx, match, ignore_case=None, **k):
    pats = rv.strs(match)
    ic = _flag(ignore_case, True)
    return [n for n in df.names if any((n.lower().startswith(p.lower()) if ic else n.startswith(p)) for p in pats)]


@selector("ends_with")
def _ends_with(df, ctx, match, ignore_case=None, **k):
    pats = rv.strs(match)
    ic = _flag(ignore_case, True)
    return [n for n in df.names if any((n.lower().endswith(p.lower()) if ic else n.endswith(p)) for p in pats)]


@selector("contains")
def _contains(df, ctx, match, ignore_case=None, **k):
    pats = rv.strs(match)
    ic = _flag(ignore_case, True)
    return [n for n in df.names if any((p.lower() in n.lower()) if ic else (p in n) for p in pats)]


@selector("matches")
def _matches(df, ctx, match, ignore_case=None, **k):
    import re
    rx = re.compile(_str1(match), re.I if _flag(ignore_case, True) else 0)
    return [n for n in df.names if rx.search(n)]


@selector("any_of")
def _any_of(df, ctx, x, vars=None, **k):
    return [s for s in rv.strs(x) if s in df.cols]


@selector("all_of")
def _all_of(df, ctx, x, **k):
    out = []
    for s in rv.strs(x):
        if s not in df.cols:
            raise RError(f"Can't subset columns that don't exist: `{s}`")
        out.append(s)
    return out


@selector("where")
def _where(df, ctx, fn, **k):
    f = lambda_of(fn) if isinstance(fn, Formula) else fn
    return [n for n in df.names if rv.is_true(ctx.call(f, df.cols[n]))]


@selector("num_range")
def _num_range(df, ctx, prefix, range_, **k):
    p = _str1(prefix)
    return [f"{p}{int(i)}" for i in rv.as_numeric(_v(range_)).a if f"{p}{int(i)}" in df.cols]


for _nm in list(SELECTORS):
    SELECTORS[f"dplyr::{_nm}"] = SELECTORS[_nm]
    SELECTORS[f"tidyselect::{_nm}"] = SELECTORS[_nm]


@r("everything", "starts_with", "ends_with", "contains", "matches", "last_col", "dplyr::everything",
   "tidyselect::everything", "dplyr::starts_with", "dplyr::contains")
def _selector_outside(*a, **k):
    # a selection helper evaluated where no selection happens (e.g. an argument
    # Zeal does not use): nothing is selected
    return NULL


@r("any_of", "all_of", "dplyr::any_of", "dplyr::all_of", "tidyselect::all_of", "tidyselect::any_of")
def _of_outside(x, *a, **k):
    # all_of(x) evaluated outside a selection (e.g. tbl_summary(by = all_of("TRT01A"))): the names
    return _v(x)


# -- masking verbs -------------------------------------------------------------------------------------
def _eval_dots(ctx, df: DF, dots, by_cols, sequential=True, allow_splice=True):
    """mutate()'s evaluation: per group, in order, each new column visible to
    the next. Returns the new data frame."""
    out = df
    groups = out.group_index(by_cols) if by_cols else None
    for d in dots:
        name, q = (d.name, d.value) if isinstance(d, Named) else (None, d)
        q = q_of(q, ctx)
        wname, q = _walrus(q, ctx)
        name = wname or name
        if groups is None or len(groups) == 1 and not by_cols:
            val = ctx.mask(q, out)
            results = [(np.arange(out.nrow), val)]
        else:
            results = []
            for key, idx in groups:
                val = ctx.mask(q, out, idx, group_key=dict(zip(by_cols, key)))
                results.append((idx, val))
        first = results[0][1] if results else NULL
        if isinstance(first, Spliced):
            names = list(first.cols)
            for nm in names:
                parts = [(idx, v.cols[nm]) for idx, v in results]
                col = scatter(parts, out.nrow) if len(parts) > 1 else rv.rep_len(parts[0][1], out.nrow) if out.nrow else parts[0][1]
                out = out.set(nm, col)
            continue
        if isinstance(first, DF) and not name:
            for nm in first.names:
                parts = [(idx, v.cols[nm]) for idx, v in results]
                out = out.set(nm, scatter(parts, out.nrow))
            continue
        if not name:
            name = _dot_name(None, q)
        if first is NULL and all(v is NULL for _, v in results):
            cols = dict(out.cols)
            cols.pop(name, None)
            out = DF(cols, out.nrow, out.groups)
            continue
        if isinstance(first, RList):
            vals = [None] * out.nrow
            for idx, v in results:
                for k, i in enumerate(idx):
                    vals[i] = v.values[k % len(v.values)] if len(v.values) else NULL
            out = out.set(name, rv.list_v(vals))
            continue
        for idx, v in results:
            if isinstance(v, V) and len(v) not in (1, len(idx)):
                raise RError(f"`{name}` must be size {len(idx)} or 1, not {len(v)}.")
        col = scatter(results, out.nrow) if len(results) > 1 else (
            rv.rep_len(_v(results[0][1]), out.nrow) if results else rv.empty("lgl"))
        if isinstance(col, V):
            col = col.copy(names=None)
        out = out.set(name, col)
    return out


@r("mutate", "dplyr::mutate", quote=("dots", "by"), ctx=True)
@_keep_ard
def mutate(data, *dots, by=None, keep="all", before=None, after=None, _ctx=None):
    df = _df(data)
    by_cols = _groups_of(df, by, _ctx)
    out = _eval_dots(_ctx, df, dots, by_cols if (df.groups or by is not None) else [])
    if df.rowwise:
        pass
    k = _str1(keep, "all") if not isinstance(keep, Q) else "all"
    if k == "none":
        new = [(_walrus(q_of(d.value if isinstance(d, Named) else d, _ctx), _ctx)[0] or (d.name if isinstance(d, Named) else None)) for d in dots]
        cols = {n: out.cols[n] for n in list(df.groups) + [n for n in out.names if n in new or n not in df.cols]}
        out = DF(cols, out.nrow, df.groups)
    out.groups = list(df.groups)
    out.rowwise = df.rowwise
    return out


@r("transmute", "dplyr::transmute", quote=("dots",), ctx=True)
def transmute(data, *dots, _ctx=None):
    df = _df(data)
    out = _eval_dots(_ctx, df, dots, df.groups)
    names = []
    for d in dots:
        q = q_of(d.value if isinstance(d, Named) else d, _ctx)
        wn, q2 = _walrus(q, _ctx)
        nm = wn or (d.name if isinstance(d, Named) else _dot_name(None, q))
        names.append(nm)
    keep = list(df.groups) + [n for n in names if n not in df.groups]
    return DF({n: out.cols[n] for n in keep if n in out.cols}, out.nrow, df.groups)


@r("filter", "dplyr::filter", quote=("dots", "by"), ctx=True)
@_keep_ard
def filter_(data, *dots, by=None, preserve=False, _ctx=None):
    df = _df(data)
    if not dots:
        return df
    by_cols = _groups_of(df, by, _ctx)
    keep = np.zeros(df.nrow, bool)
    groups = df.group_index(by_cols) if by_cols else [((), None)]
    for key, idx in groups:
        m = np.ones(df.nrow if idx is None else len(idx), bool)
        for d in dots:
            q = q_of(d.value if isinstance(d, Named) else d, _ctx)
            if isinstance(d, Named):
                raise RError(f"We detected a named input ({d.name} = ...). Did you mean `{d.name} == ...`?")
            val = _ctx.mask(q, df, idx)
            if isinstance(val, DF):
                for c in val.cols.values():
                    m &= rv.truthy_mask(c)
                continue
            v = _v(val)
            if len(v) == 1:
                m &= bool(rv.truthy_mask(v)[0])
            else:
                if len(v) != len(m):
                    raise RError(f"..1 must be of size {len(m)} or 1, not size {len(v)}.")
                m &= rv.truthy_mask(v)
        if idx is None:
            keep = m
        else:
            keep[idx[m]] = True
    return df.where(keep)


@r("summarise", "summarize", "dplyr::summarise", "dplyr::summarize", quote=("dots", "by"), ctx=True)
def summarise(data, *dots, by=None, groups=None, _ctx=None):
    df = _df(data)
    by_cols = _groups_of(df, by, _ctx)
    gidx = df.group_index(by_cols) if by_cols else [((), np.arange(df.nrow))]
    rows_cols = []  # per group: dict name -> V
    for key, idx in gidx:
        sub = df.take(idx)
        sub.groups = []
        res = {}
        cur = sub
        for d in dots:
            q = q_of(d.value if isinstance(d, Named) else d, _ctx)
            wn, q = _walrus(q, _ctx)
            name = wn or (d.name if isinstance(d, Named) else None)
            val = _ctx.mask(q, cur, None, extra={k: v for k, v in res.items()}, group_key=dict(zip(by_cols, key)))
            if isinstance(val, Spliced):
                for k2, v2 in val.cols.items():
                    res[k2] = _v(v2)
                continue
            if isinstance(val, DF):
                for k2, v2 in val.cols.items():
                    res[k2] = v2
                continue
            if not name:
                name = _dot_name(None, q)
            res[name] = val if isinstance(val, V) else (rv.list_v([val]) if not isinstance(val, RList) else rv.list_v(val.values))
        rows_cols.append((key, res))
    names = []
    for _, res in rows_cols:
        for k in res:
            if k not in names:
                names.append(k)
    cols = {}
    sizes = [max([len(res[k]) for k in res] + [1]) if res else 1 for _, res in rows_cols]
    for bi, b in enumerate(by_cols):
        src = df.cols[b]
        vals = []
        for (key, res), sz in zip(rows_cols, sizes):
            vals.extend([key[bi]] * sz)
        if src.t == "fct":
            cols[b] = rv.fct(vals, src.levels)
        else:
            cols[b] = rv.coerce(rv.as_v(vals), src.t) if vals else rv.empty(src.t)
            if src.t in ("date", "dttm"):
                cols[b] = _date_back(vals, src.t)
        cols[b].attrs = dict(src.attrs)
    for k in names:
        parts = []
        pos = 0
        for (key, res), sz in zip(rows_cols, sizes):
            v = res.get(k, rv.na_of("lgl"))
            parts.append((np.arange(pos, pos + sz), v))
            pos += sz
        cols[k] = scatter(parts, pos) if parts else rv.empty("lgl")
    out = DF(cols, sum(sizes) if rows_cols else 0)
    g = _str1(groups, None) if groups is not None else None
    if by is None and df.groups:
        if g == "keep":
            out.groups = list(df.groups)
        elif g in (None, "drop_last"):
            out.groups = list(df.groups[:-1])
    return out


def _date_back(vals, t):
    a = []
    for v in vals:
        if v is None:
            a.append(np.nan)
        elif t == "date":
            a.append(float(np.datetime64(v, "D").astype(np.int64)))
        else:
            a.append(float(np.datetime64(v.replace(" ", "T"), "s").astype(np.int64)))
    return V(t, np.array(a, np.float64))


@r("reframe", "dplyr::reframe", quote=("dots", "by"), ctx=True)
def reframe(data, *dots, by=None, _ctx=None):
    return summarise(data, *dots, by=by, groups="drop", _ctx=_ctx)


@r("n", "dplyr::n", ctx=True)
def n_(_ctx=None):
    m = _ctx.current_mask
    if m is None:
        raise RError("n() must only be used inside data-masking verbs")
    return rv.int_([m.size])


@r("cur_group_id", ctx=True)
def cur_group_id(_ctx=None):
    return rv.int_([1])


@r("n_distinct", "dplyr::n_distinct")
def n_distinct(*dots, na_rm=False):
    vs = [_v(v) for _, v in dots_split(dots)]
    keys = set()
    for k in range(len(vs[0])):
        key = tuple(v.get(k) for v in vs)
        if _flag(na_rm) and any(x is None for x in key):
            continue
        keys.add(key)
    return rv.int_([len(keys)])


@r("first", "dplyr::first")
def first(x, order_by=None, default=None, na_rm=False):
    xv = _v(x)
    if len(xv) == 0:
        return rv.na_of(xv.t if xv.t != "list" else "lgl", 1, xv.levels)
    out = xv.take([0])
    out.names = None
    return out


@r("last", "dplyr::last")
def last(x, order_by=None, default=None, na_rm=False):
    xv = _v(x)
    if len(xv) == 0:
        return rv.na_of(xv.t, 1, xv.levels)
    out = xv.take([len(xv) - 1])
    out.names = None
    return out


@r("nth", "dplyr::nth")
def nth(x, n):
    xv = _v(x)
    k = int(_num1(n))
    return xv.take([k - 1 if k > 0 else len(xv) + k])


@r("row_number", "dplyr::row_number", ctx=True)
def row_number(x=MISSING_ARG, _ctx=None):
    if x is MISSING_ARG:
        m = _ctx.current_mask
        return rv.int_(list(range(1, m.size + 1)))
    xv = _v(x)
    o = rv.order([xv])
    out = np.empty(len(xv), np.int64)
    out[o] = np.arange(1, len(xv) + 1)
    return rv.int_(out.tolist())


@r("lag", "dplyr::lag")
def lag(x, n=1, default=None):
    xv = _v(x)
    k = int(_num1(n, 1))
    idx = [-1] * min(k, len(xv)) + list(range(0, max(len(xv) - k, 0)))
    return xv.take(idx)


@r("lead", "dplyr::lead")
def lead(x, n=1, default=None):
    xv = _v(x)
    k = int(_num1(n, 1))
    idx = list(range(k, len(xv))) + [-1] * min(k, len(xv))
    return xv.take(idx)


@r("between", "dplyr::between")
def between(x, left, right):
    return rv.logic_and(rv.compare(">=", _v(x), _v(left)), rv.compare("<=", _v(x), _v(right)))


@r("desc", "dplyr::desc")
def desc(x):
    xv = _v(x)
    k, na = rv.order_keys(xv, False)
    out = V("num", np.where(na, np.nan, -k))
    return out


@r("across", "dplyr::across", quote=("cols",), ctx=True)
def across(cols=MISSING_ARG, fns=NULL, *dots, names=NULL, unpack=False, _ctx=None):
    m = _ctx.current_mask
    if m is None:
        raise RError("across() must be used inside a data-masking verb")
    df = m.df
    sub_names = select_names(cols if cols is not MISSING_ARG else "everything()", df, _ctx)
    group_cols = set()
    out = {}
    if isinstance(fns, RList):
        fn_items = fns.items()
    elif fns is NULL or fns is None:
        fn_items = [("", None)]
    else:
        fn_items = [("", fns)]
    for nm in sub_names:
        if nm in group_cols:
            continue
        x = m.column(nm)
        for fname, f in fn_items:
            if f is None:
                val = x
            else:
                fn = lambda_of(f) if isinstance(f, Formula) else f
                val = _ctx.call(fn, x)
            if names is not NULL and names is not None:
                key = _str1(names).replace("{.col}", nm).replace("{col}", nm).replace("{.fn}", fname).replace("{fn}", fname)
            else:
                key = nm if not fname else f"{nm}_{fname}"
            out[key] = _v(val) if not isinstance(val, V) else val
    return Spliced(out)


@r("pick", "dplyr::pick", quote=("dots",), ctx=True)
def pick(*dots, _ctx=None):
    m = _ctx.current_mask
    names = []
    for d in dots:
        names.extend(select_names(d, m.df, _ctx))
    return DF({n: m.column(n) for n in names})


@r("select", "dplyr::select", quote=("dots",), ctx=True)
@_keep_ard
def select(data, *dots, _ctx=None):
    df = _df(data)
    pairs = []
    for d in dots:
        q = d.value if isinstance(d, Named) else d
        res = select_vars(q, df, _ctx)
        if isinstance(d, Named) and len(res) == 1:
            res = [(d.name, res[0][1])]
        for p in res:
            if p not in pairs:
                pairs.append(p)
    # exclusions written as separate arguments: select(-USUBJID)
    if dots and all(_is_negative(d) for d in dots):
        excl = set()
        for d in dots:
            excl |= {s for _, s in select_vars(Q(d.expr.args[0].value, d.env) if isinstance(d, Q) else d, df, _ctx)}
        pairs = [(n, n) for n in df.names if n not in excl]
    missing_groups = [g for g in df.groups if g not in [s for _, s in pairs]]
    pairs = [(g, g) for g in missing_groups] + pairs
    cols = {}
    for new, old in pairs:
        v = df.cols[old]
        cols[new] = v
    return DF(cols, df.nrow, df.groups)


def _is_negative(d):
    q = d.value if isinstance(d, Named) else d
    return isinstance(q, Q) and isinstance(q.expr, Call) and q.expr.fname in ("-", "!") and len(q.expr.args) == 1


@r("rename", "dplyr::rename", quote=("dots",), ctx=True)
@_keep_ard
def rename(data, *dots, _ctx=None):
    df = _df(data)
    mapping = {}
    for d in dots:
        if not isinstance(d, Named):
            continue
        old = select_names(d.value, df, _ctx)[0]
        mapping[old] = d.name
    cols = {mapping.get(k, k): v for k, v in df.cols.items()}
    return DF(cols, df.nrow, [mapping.get(g, g) for g in df.groups])


@r("relocate", "dplyr::relocate", quote=("dots", "before", "after"), ctx=True)
def relocate(data, *dots, before=None, after=None, _ctx=None):
    df = _df(data)
    moved = []
    for d in dots:
        moved.extend(select_names(d, df, _ctx))
    rest = [n for n in df.names if n not in moved]
    if before is not None:
        b = select_names(before, df, _ctx)[0]
        i = rest.index(b)
        order_ = rest[:i] + moved + rest[i:]
    elif after is not None:
        a = select_names(after, df, _ctx)[-1]
        i = rest.index(a) + 1
        order_ = rest[:i] + moved + rest[i:]
    else:
        order_ = moved + rest
    return DF({n: df.cols[n] for n in order_}, df.nrow, df.groups)


@r("arrange", "dplyr::arrange", quote=("dots",), ctx=True)
@_keep_ard
def arrange(data, *dots, by_group=False, _ctx=None):
    df = _df(data)
    keys = []
    for d in dots:
        q = q_of(d.value if isinstance(d, Named) else d, _ctx)
        val = _ctx.mask(q, df)
        if isinstance(val, Spliced):
            keys.extend(val.cols.values())
        elif isinstance(val, DF):
            keys.extend(val.cols.values())
        else:
            keys.append(rv.rep_len(_v(val), df.nrow))
    if not keys:
        return df
    o = rv.order(keys)
    return df.take(o)


@r("distinct", "dplyr::distinct", quote=("dots",), ctx=True)
@_keep_ard
def distinct(data, *dots, keep_all=False, _ctx=None):
    df = _df(data)
    if not dots:
        return distinct_rows(df, df.names)
    work = df
    names = []
    for d in dots:
        q = d.value if isinstance(d, Named) else d
        q = q_of(q, _ctx)
        if isinstance(q.expr, Sym) and q.expr.name in df.cols and not isinstance(d, Named):
            names.append(q.expr.name)
            continue
        res = _eval_dots(_ctx, work, [d], [])
        nm = d.name if isinstance(d, Named) else _dot_name(None, q)
        work = res
        names.append(nm)
    out = distinct_rows(work, names, keep_all=_flag(keep_all))
    return out


def distinct_rows(df: DF, names, keep_all=False):
    seen = set()
    idx = []
    cols = [df.cols[n] for n in names]
    for i in range(df.nrow):
        k = tuple(c.get(i) for c in cols)
        if k not in seen:
            seen.add(k)
            idx.append(i)
    out = df.take(idx)
    if not keep_all:
        out = DF({n: out.cols[n] for n in (list(df.groups) + [n for n in names if n not in df.groups])}, out.nrow, df.groups)
    return out


@r("count", "dplyr::count", quote=("dots", "wt"), ctx=True)
def count(x, *dots, wt=None, sort=False, name=None, _ctx=None):
    df = _df(x)
    work = df
    by = list(df.groups)
    for d in dots:
        q = q_of(d.value if isinstance(d, Named) else d, _ctx)
        if isinstance(q.expr, Sym) and q.expr.name in df.cols and not isinstance(d, Named):
            by.append(q.expr.name)
        else:
            work = _eval_dots(_ctx, work, [d], [])
            by.append(d.name if isinstance(d, Named) else _dot_name(None, q))
    nm = _str1(name, "n") if name is not None else "n"
    gidx = work.group_index(by) if by else [((), np.arange(work.nrow))]
    cols = {}
    for bi, b in enumerate(by):
        src = work.cols[b]
        vals = [k[bi] for k, _ in gidx]
        cols[b] = rv.fct(vals, src.levels) if src.t == "fct" else rv.coerce(rv.as_v(vals), src.t) if vals else rv.empty(src.t)
        cols[b].attrs = dict(src.attrs)
    if wt is not None:
        counts = []
        for _, idx in gidx:
            w = _v(_ctx.mask(wt, work, idx))
            counts.append(float(np.nansum(rv.as_numeric(w).a)))
        cols[nm] = rv.num(counts)
    else:
        cols[nm] = rv.int_([len(idx) for _, idx in gidx])
    out = DF(cols, len(gidx), df.groups)
    if _flag(sort):
        o = rv.order([cols[nm]], [True])
        out = out.take(o)
    return out


@r("add_count", "dplyr::add_count", quote=("dots",), ctx=True)
def add_count(x, *dots, name=None, _ctx=None):
    df = _df(x)
    by = [q_of(d, _ctx).expr.name for d in dots]
    nm = _str1(name, "n") if name is not None else "n"
    counts = np.zeros(df.nrow, np.int64)
    for _, idx in df.group_index(by):
        counts[idx] = len(idx)
    return df.set(nm, rv.int_(counts.tolist()))


@r("tally", "dplyr::tally")
def tally(x, wt=None, sort=False, name=None):
    df = _df(x)
    gidx = df.group_index()
    cols = {}
    for bi, b in enumerate(df.groups):
        src = df.cols[b]
        vals = [k[bi] for k, _ in gidx]
        cols[b] = rv.fct(vals, src.levels) if src.t == "fct" else rv.as_v(vals)
    cols[_str1(name, "n") if name else "n"] = rv.int_([len(i) for _, i in gidx])
    return DF(cols, len(gidx))


@r("group_by", "dplyr::group_by", quote=("dots",), ctx=True)
def group_by(data, *dots, add=False, drop=True, _ctx=None):
    df = _df(data)
    out = df
    names = []
    for d in dots:
        q = q_of(d.value if isinstance(d, Named) else d, _ctx)
        if isinstance(q.expr, Sym) and q.expr.name in df.cols and not isinstance(d, Named):
            names.append(q.expr.name)
        elif isinstance(q.expr, Call) and q.expr.fname in ("across", "pick", "all_of", "any_of", "c"):
            inner = q.expr.args[0].value if q.expr.fname in ("across", "pick") else q.expr
            names.extend(select_names(Q(inner, q.env), df, _ctx))
        else:
            out = _eval_dots(_ctx, out, [d], [])
            names.append(d.name if isinstance(d, Named) else _dot_name(None, q))
    out = out.copy()
    out.groups = (list(df.groups) if _flag(add) else []) + names
    return out


@r("ungroup", "dplyr::ungroup")
def ungroup(x, *dots):
    df = _df(x)
    out = df.copy()
    out.groups = []
    out.rowwise = False
    return out


@r("rowwise", "dplyr::rowwise")
def rowwise(data, *dots):
    df = _df(data)
    out = df.copy()
    out.groups = ["..row.."]
    out.cols = dict(df.cols)
    out.cols["..row.."] = rv.int_(list(range(df.nrow)))
    out.rowwise = True
    return out


@r("slice", "dplyr::slice", quote=("dots",), ctx=True)
def slice_(data, *dots, by=None, _ctx=None):
    df = _df(data)
    keep = []
    for key, idx in df.group_index():
        sel = []
        for d in dots:
            val = _v(_ctx.mask(q_of(d, _ctx), df, idx))
            pos = [int(v) for v in rv.as_numeric(val).a if not np.isnan(v)]
            if pos and all(p < 0 for p in pos):
                drop = {-p - 1 for p in pos}
                sel.extend(k for k in range(len(idx)) if k not in drop)
            else:
                sel.extend(p - 1 for p in pos if 0 < p <= len(idx))
        keep.extend(idx[sel].tolist())
    return df.take(sorted(keep) if not df.groups else keep)


def _slice_n(df, n, prop, by, ctx, pick):
    by_cols = _groups_of(df, by, ctx)
    keep = []
    for key, idx in df.group_index(by_cols):
        k = int(_num1(n, 1)) if n is not None and n is not MISSING_ARG else (
            int(np.floor(_num1(prop) * len(idx))) if prop is not None else 1)
        keep.extend(pick(idx, k))
    return df.take(keep)


@r("slice_head", "dplyr::slice_head", quote=("by",), ctx=True)
@_keep_ard
def slice_head(data, n=None, prop=None, by=None, _ctx=None):
    return _slice_n(_df(data), n, prop, by, _ctx, lambda idx, k: idx[:k].tolist())


@r("slice_tail", "dplyr::slice_tail", quote=("by",), ctx=True)
@_keep_ard
def slice_tail(data, n=None, prop=None, by=None, _ctx=None):
    return _slice_n(_df(data), n, prop, by, _ctx, lambda idx, k: idx[max(len(idx) - k, 0):].tolist())


def _slice_by_value(data, order_by, n, prop, by, with_ties, ctx, decreasing):
    df = _df(data)
    by_cols = _groups_of(df, by, ctx)
    keep = []
    for key, idx in df.group_index(by_cols):
        vals = _v(ctx.mask(order_by, df, idx))
        k = int(_num1(n, 1)) if n is not None else 1
        o = rv.order([vals], [decreasing])
        o = [i for i in o.tolist() if not vals.na[i]]
        chosen = o[:k]
        if _flag(with_ties, True) and chosen:
            lastv = vals.get(chosen[-1])
            chosen += [i for i in o[k:] if vals.get(i) == lastv]
        keep.extend(idx[chosen].tolist())
    return df.take(keep)


@r("slice_max", "dplyr::slice_max", quote=("order_by", "by"), ctx=True)
def slice_max(data, order_by, *dots, n=None, prop=None, by=None, with_ties=True, na_rm=False, _ctx=None):
    return _slice_by_value(data, order_by, n, prop, by, with_ties, _ctx, True)


@r("slice_min", "dplyr::slice_min", quote=("order_by", "by"), ctx=True)
def slice_min(data, order_by, *dots, n=None, prop=None, by=None, with_ties=True, na_rm=False, _ctx=None):
    return _slice_by_value(data, order_by, n, prop, by, with_ties, _ctx, False)


@r("pull", "dplyr::pull", quote=("var",), ctx=True)
def pull(data, var=None, name=None, _ctx=None):
    df = _df(data)
    if var is None or var is MISSING_ARG:
        return df.cols[df.names[-1]]
    q = q_of(var, _ctx)
    e = q.expr
    if isinstance(e, Sym) and e.name in df.cols:
        return df.cols[e.name]
    if isinstance(e, Const) and e.kind == "str":
        return df.col(e.value)
    if isinstance(e, Const) and e.kind in ("num", "int"):
        k = int(e.value)
        return df.cols[df.names[k - 1 if k > 0 else len(df.names) + k]]
    if isinstance(e, Call) and e.fname == "-" and isinstance(e.args[0].value, Const):
        k = int(e.args[0].value.value)
        return df.cols[df.names[len(df.names) - k]]
    val = _ctx.mask(q, df)
    return val


# -- joins -----------------------------------------------------------------------------------------------
def _join_keys(x: DF, y: DF, by):
    if by is None or by is NULL or by is MISSING_ARG:
        common = [n for n in x.names if n in y.cols]
        return common, common
    if isinstance(by, RList):
        by = _v(by)
    if isinstance(by, V):
        s = rv.strs(by)
        names = by.names or [""] * len(s)
        xs = [(n or v) for n, v in zip(names, s)]
        return xs, s
    if isinstance(by, str):
        return [by], [by]
    raise RError("unsupported `by`")


def _key_tuples(df, cols):
    vs = [df.cols[c] for c in cols]
    strs_ = [as_character(v) for v in vs]
    return [tuple(None if s.na[i] else s.a[i] for s in strs_) for i in range(df.nrow)]


def _join(x, y, by, how, suffix=(".x", ".y")):
    x, y = _df(x), _df(y)
    xk, yk = _join_keys(x, y, by)
    yindex = {}
    for i, k in enumerate(_key_tuples(y, yk)):
        yindex.setdefault(k, []).append(i)
    xi, yi = [], []
    matched_y = set()
    for i, k in enumerate(_key_tuples(x, xk)):
        hits = yindex.get(k)
        if hits:
            for j in hits:
                xi.append(i)
                yi.append(j)
                matched_y.add(j)
        elif how in ("left", "full"):
            xi.append(i)
            yi.append(-1)
    if how in ("right", "full"):
        for j in range(y.nrow):
            if j not in matched_y:
                xi.append(-1)
                yi.append(j)
    cols = {}
    ycols = [n for n in y.names if n not in yk]
    sx, sy = suffix
    for n in x.names:
        v = x.cols[n].take(xi)
        v.names = None
        if n in xk and how in ("right", "full"):
            yv = y.cols[yk[xk.index(n)]].take(yi)
            fill = np.array([i < 0 for i in xi], bool)
            if fill.any():
                v = _fill_from(v, yv, fill)
        name = n + sx if (n in ycols and n not in xk) else n
        cols[name] = v
    for n in ycols:
        v = y.cols[n].take(yi)
        v.names = None
        name = n + sy if n in x.cols and n not in xk else n
        cols[name] = v
    return DF(cols, len(xi), x.groups)


def _fill_from(v, yv, fill):
    vals = v.to_list()
    yvals = yv.to_list()
    for k in np.nonzero(fill)[0]:
        vals[k] = yvals[k]
    if v.t == "fct":
        return rv.fct(vals, v.levels + [l for l in (yv.levels or []) if l not in v.levels])
    return rv.coerce(rv.as_v(vals), v.t) if v.t not in ("date", "dttm") else v


@r("left_join", "dplyr::left_join")
def left_join(x, y, by=None, copy=False, suffix=None, *dots, keep=None, relationship=None, multiple=None, na_matches=None):
    sfx = tuple(rv.strs(suffix)) if suffix is not None and suffix is not NULL else (".x", ".y")
    return _join(x, y, by, "left", sfx)


@r("inner_join", "dplyr::inner_join")
def inner_join(x, y, by=None, copy=False, suffix=None, *dots, keep=None, relationship=None, multiple=None):
    sfx = tuple(rv.strs(suffix)) if suffix is not None and suffix is not NULL else (".x", ".y")
    return _join(x, y, by, "inner", sfx)


@r("right_join", "dplyr::right_join")
def right_join(x, y, by=None, copy=False, suffix=None, *dots, keep=None, relationship=None):
    sfx = tuple(rv.strs(suffix)) if suffix is not None and suffix is not NULL else (".x", ".y")
    return _join(x, y, by, "right", sfx)


@r("full_join", "dplyr::full_join")
def full_join(x, y, by=None, copy=False, suffix=None, *dots, keep=None, relationship=None):
    sfx = tuple(rv.strs(suffix)) if suffix is not None and suffix is not NULL else (".x", ".y")
    return _join(x, y, by, "full", sfx)


@r("semi_join", "dplyr::semi_join")
def semi_join(x, y, by=None, copy=False, *dots, na_matches=None):
    x, y = _df(x), _df(y)
    xk, yk = _join_keys(x, y, by)
    ys = set(_key_tuples(y, yk))
    return x.where(np.array([k in ys for k in _key_tuples(x, xk)], bool))


@r("anti_join", "dplyr::anti_join")
def anti_join(x, y, by=None, copy=False, *dots, na_matches=None):
    x, y = _df(x), _df(y)
    xk, yk = _join_keys(x, y, by)
    ys = set(_key_tuples(y, yk))
    return x.where(np.array([k not in ys for k in _key_tuples(x, xk)], bool))


@r("bind_rows", "dplyr::bind_rows", "rbind")
def bind_rows(*dots, id=None):
    dfs = []
    for _, v in dots_split(dots):
        if isinstance(v, RList):
            dfs.extend(_df(x) for x in v.values if x is not NULL)
        elif v is not NULL and v is not None:
            dfs.append(_df(v))
    if not dfs:
        return DF({}, 0)
    names = []
    for d in dfs:
        for n in d.names:
            if n not in names:
                names.append(n)
    total = sum(d.nrow for d in dfs)
    cols = {}
    for n in names:
        parts = []
        pos = 0
        for d in dfs:
            v = d.cols.get(n)
            if v is None:
                first_t = next((dd.cols[n].t for dd in dfs if n in dd.cols), "lgl")
                v = rv.na_of(first_t if first_t != "fct" else "chr", d.nrow)
            parts.append((np.arange(pos, pos + d.nrow), v))
            pos += d.nrow
        vs = [p[1] for p in parts]
        if any(v.t == "fct" for v in vs) and not all(v.t == "fct" for v in vs if not v.na.all()):
            parts = [(i, as_character(v) if v.t == "fct" else v) for i, v in parts]
        col = scatter(parts, total) if parts else rv.empty("lgl")
        src = next((d.cols[n] for d in dfs if n in d.cols), None)
        if src is not None and "label" in src.attrs:
            col.attrs["label"] = src.attrs["label"]
        cols[n] = col
    return DF(cols, total)


@r("bind_cols", "dplyr::bind_cols", "cbind")
def bind_cols(*dots):
    cols = {}
    n = None
    for name, v in dots_split(dots):
        if isinstance(v, DF):
            cols.update(v.cols)
            n = v.nrow
        else:
            vv = _v(v)
            cols[name or f"V{len(cols) + 1}"] = vv
            n = len(vv)
    return DF(cols, n)


@r("tibble", "tibble::tibble", "data.frame", "tibble::tribble", "data_frame", quote=(), ctx=False)
def tibble(*dots, stringsAsFactors=False, check_names=True):
    cols = {}
    n = 0
    for name, v in dots_split(dots):
        if isinstance(v, DF):
            cols.update(v.cols)
            n = max(n, v.nrow)
            continue
        vv = _v(v)
        cols[name or f"V{len(cols) + 1}"] = vv
        n = max(n, len(vv))
    return DF({k: rv.rep_len(v, n) for k, v in cols.items()}, n)


@r("as.data.frame", "as_tibble", "tibble::as_tibble", "data.frame.as")
def as_data_frame(x, *rest, stringsAsFactors=False):
    if isinstance(x, DF):
        out = x.copy()
        out.groups = []
        return out
    if hasattr(x, "as_data_frame"):
        return x.as_data_frame()
    return as_df(x)


# -- tidyr -------------------------------------------------------------------------------------------------
@r("pivot_wider", "tidyr::pivot_wider", quote=("id_cols", "names_from", "values_from"), ctx=True)
def pivot_wider(data, id_cols=None, names_from=None, values_from=None, *dots, id_expand=False,
                names_prefix="", names_sep="_", values_fill=NULL, values_fn=NULL, _ctx=None):
    df = _df(data)
    nf = select_names(names_from if names_from is not None else "name", df, _ctx)
    vf = select_names(values_from if values_from is not None else "value", df, _ctx)
    ids = select_names(id_cols, df, _ctx) if id_cols is not None else [n for n in df.names if n not in nf + vf]
    prefix = _str1(names_prefix, "") or ""
    keycols = [as_character(df.cols[c]) for c in nf]
    new_names = []
    labels = []
    for i in range(df.nrow):
        nm = prefix + names_sep.join(k.a[i] if not k.na[i] else "NA" for k in keycols) if True else ""
        labels.append(nm)
        if nm not in new_names:
            new_names.append(nm)
    if df.cols[nf[0]].t == "fct" and len(nf) == 1:
        used = set(new_names)
        new_names = [prefix + l for l in df.cols[nf[0]].levels if prefix + l in used]
    id_keys = _key_tuples(df, ids) if ids else [()] * df.nrow
    order_keys = []
    rows = {}
    for i, k in enumerate(id_keys):
        if k not in rows:
            rows[k] = i
            order_keys.append(k)
    first_rows = [rows[k] for k in order_keys]
    out = df.take(first_rows)
    cols = {c: out.cols[c] for c in ids}
    cells = {}
    for i, (k, nm) in enumerate(zip(id_keys, labels)):
        cells.setdefault((k, nm), []).append(i)
    for v_name in vf:
        src = df.cols[v_name]
        for nm in new_names:
            col_name = nm if len(vf) == 1 else f"{v_name}{names_sep}{nm}"
            vals_idx = []
            for k in order_keys:
                hit = cells.get((k, nm))
                vals_idx.append(hit[0] if hit else -1)
            col = src.take(vals_idx)
            col.names = None
            col.attrs = {}
            if values_fill is not NULL and values_fill is not None:
                fill = _v(values_fill)
                if isinstance(values_fill, RList):
                    fill = _v(values_fill.values[0])
                col = _fill_na(col, fill)
            cols[col_name] = col
    return DF(cols, len(order_keys))


def _fill_na(col, fill):
    if not col.na.any():
        return col
    t = col.t
    fv = rv.coerce(fill, t) if t not in ("fct",) else fill
    a, na = col.a.copy(), col.na.copy()
    a[na] = fv.a[0]
    na[:] = False
    return V(t, a, na, None, col.levels)


@r("pivot_longer", "tidyr::pivot_longer", quote=("cols",), ctx=True)
def pivot_longer(data, cols, *dots, names_to="name", values_to="value", _ctx=None):
    df = _df(data)
    pc = select_names(cols, df, _ctx)
    ids = [n for n in df.names if n not in pc]
    nt, vt = _str1(names_to, "name"), _str1(values_to, "value")
    idx = np.repeat(np.arange(df.nrow), len(pc))
    out = {c: df.cols[c].take(idx) for c in ids}
    out[nt] = rv.chr_(pc * df.nrow)
    vals = [df.cols[c] for c in pc]
    t = rv.common_type([v.t for v in vals])
    parts = []
    for k, c in enumerate(pc):
        parts.append((np.arange(k, df.nrow * len(pc), len(pc)), rv.coerce(vals[k] if vals[k].t != "fct" else as_character(vals[k]), t)))
    out[vt] = scatter(parts, df.nrow * len(pc))
    return DF(out, df.nrow * len(pc))


@r("replace_na", "tidyr::replace_na")
def replace_na(data, replace=NULL):
    if isinstance(data, DF):
        out = data
        for k, v in (replace.items() if isinstance(replace, RList) else []):
            out = out.set(k, _fill_na(out.cols[k], _v(v)))
        return out
    return _fill_na(_v(data), _v(replace))


@r("drop_na", "tidyr::drop_na", quote=("dots",), ctx=True)
def drop_na(data, *dots, _ctx=None):
    df = _df(data)
    cols = []
    for d in dots:
        cols.extend(select_names(d, df, _ctx))
    cols = cols or df.names
    keep = np.ones(df.nrow, bool)
    for c in cols:
        keep &= ~df.cols[c].na
    return df.where(keep)


@r("fill", "tidyr::fill", quote=("dots",), ctx=True)
def fill(data, *dots, _ctx=None):
    """tidyr::fill(): missing values take the last value seen (.direction = "down"), the next ("up"), or one then
    the other ("downup", "updown"), within each group."""
    df = _df(data)
    direction = "down"
    cols = []
    for d in dots:
        if isinstance(d, Named) and d.name == ".direction":
            direction = rv.strs(_v(_ctx.eval(d.value)))[0]
            continue
        cols.extend(select_names(d, df, _ctx))
    ways = {"down": ["down"], "up": ["up"], "downup": ["down", "up"], "updown": ["up", "down"]}.get(direction)
    if ways is None:
        raise RError('`.direction` must be one of "down", "up", "downup" or "updown"')
    out = df
    for c in cols:
        col = out.cols[c]
        a, na = col.a.copy(), col.na.copy()
        for _, idx in df.group_index():
            for way in ways:
                last = None
                for i in (idx.tolist() if way == "down" else idx.tolist()[::-1]):
                    if not na[i]:
                        last = i
                    elif last is not None:
                        a[i], na[i] = a[last], False
        out = out.set(c, col.copy(a=a, na=na))
    return out


@r("complete", "tidyr::complete")
def complete(data, *dots):
    return data
