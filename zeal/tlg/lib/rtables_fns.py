# SPDX-License-Identifier: MIT
"""rtables' layout verbs, split functions, build_table(), prune_table(),
sort_at_path() and the scoring functions, as R functions."""
from __future__ import annotations

import numpy as np

from .. import rtables as rt
from .. import vec as rv
from ..frame import DF, as_df
from ..interp import Closure, Formula, PyFunction
from ..rfun import MISSING_ARG, dots_split, r
from ..vec import NULL, RError, RList, V, as_character, is_null
from .base import _flag, _num1, _str1, _v


# -- split functions ------------------------------------------------------------------------
class SplitFun:
    def __init__(self, kind, **kw):
        self.kind = kind
        self.kw = kw

    def __repr__(self):
        return f"<split_fun {self.kind}>"


def apply_split_fun(sf, masks, x, rows, n):
    """masks: [(key, label, mask)] of the split; rows: the parent's rows."""
    if isinstance(sf, (list, tuple)):
        for s in sf:
            masks = apply_split_fun(s, masks, x, rows, n)
        return masks
    if not isinstance(sf, SplitFun):
        return masks
    rows = np.ones(n, bool) if rows is None else rows
    if sf.kind == "drop":
        return [(k, l, m) for k, l, m in masks if (m & rows).any()]
    if sf.kind == "keep":
        keep = sf.kw["only"]
        byk = {k: (k, l, m) for k, l, m in masks}
        out = []
        for k in keep:
            if k in byk:
                out.append(byk[k])
            elif sf.kw.get("strict", True):
                out.append((k, k, np.zeros(n, bool)))
        return out
    if sf.kind == "remove":
        excl = set(sf.kw["excl"])
        return [(k, l, m) for k, l, m in masks if k not in excl]
    if sf.kind == "overall":
        label = sf.kw["label"]
        ov = ("__overall__", label, np.ones(n, bool))
        return [ov] + masks if sf.kw.get("first", True) else masks + [ov]
    if sf.kind == "trim":
        return [(k, l, m) for k, l, m in masks if (m & rows).any()]
    return masks


@r("drop_split_levels", "rtables::drop_split_levels")
def drop_split_levels(df=None, spl=None, vals=None, labels=None, trim=None):
    return SplitFun("drop")


DROP = SplitFun("drop")


@r("keep_split_levels", "rtables::keep_split_levels")
def keep_split_levels(only, reorder=True):
    return SplitFun("keep", only=rv.strs(only))


@r("remove_split_levels", "rtables::remove_split_levels")
def remove_split_levels(excl):
    return SplitFun("remove", excl=rv.strs(excl))


@r("add_overall_level", "rtables::add_overall_level")
def add_overall_level(valname="Overall", label=None, extra_args=None, first=True, trim=False):
    return SplitFun("overall", label=_str1(label) if label is not None else _str1(valname), first=_flag(first, True))


@r("trim_levels_in_group")
def trim_levels_in_group(innervar, drop_outlevs=True):
    return SplitFun("trim")


def _sf(split_fun):
    if split_fun is None or split_fun is NULL or split_fun is MISSING_ARG:
        return None
    if isinstance(split_fun, RList):
        return [_sf(v) for v in split_fun.values]
    if isinstance(split_fun, (Closure, PyFunction)):
        name = getattr(split_fun, "name", "")
        raise RError(f"custom split functions are not supported ({name})")
    if hasattr(split_fun, "fn") and getattr(split_fun, "name", "") == "drop_split_levels":
        return DROP
    return split_fun


def _lyt(lyt):
    if isinstance(lyt, rt.Layout):
        return lyt
    if lyt is None or lyt is NULL or lyt is MISSING_ARG:
        return rt.Layout()
    raise RError("the first argument must be a layout (basic_table())")


# -- layout verbs -------------------------------------------------------------------------
@r("basic_table", "rtables::basic_table")
def basic_table(title="", subtitles=NULL, main_footer=NULL, prov_footer=NULL, show_colcounts=False,
                colcount_format="(N=xx)", header_section_div=None, top_level_section_div=None, inset=0):
    lyt = rt.Layout()
    lyt.title = _str1(title, "") or ""
    lyt.subtitles = rv.strs(subtitles)
    lyt.main_footer = rv.strs(main_footer)
    lyt.prov_footer = rv.strs(prov_footer)
    lyt.show_colcounts = _flag(show_colcounts)
    lyt.colcount_format = _str1(colcount_format, "(N=xx)")
    return lyt


@r("split_cols_by", "rtables::split_cols_by")
def split_cols_by(lyt, var, labels_var=None, split_label=None, split_fun=NULL, format=None, nested=True,
                  child_labels="default", extra_args=None, ref_group=NULL, show_colcounts=False,
                  colcount_format=None):
    cs = rt.ColSplit("var", var=_str1(var), ref_group=_str1(ref_group) if ref_group is not NULL else None,
                     split_fun=_sf(split_fun), label=_str1(split_label, "") or "",
                     labels_var=_str1(labels_var) if labels_var is not None else None)
    return _lyt(lyt).split_cols(cs, _flag(nested, True))


@r("split_cols_by_multivar", "rtables::split_cols_by_multivar")
def split_cols_by_multivar(lyt, vars, split_fun=None, varlabels=NULL, varnames=None, nested=True, extra_args=None):
    vs = rv.strs(vars)
    labels = rv.strs(varlabels) if varlabels is not NULL else vs
    return _lyt(lyt).split_cols(rt.ColSplit("multivar", vars=vs, varlabels=labels), _flag(nested, True))


@r("add_overall_col", "rtables::add_overall_col")
def add_overall_col(lyt, label, extra_args=None):
    return _lyt(lyt).add_overall(_str1(label))


@r("add_colcounts", "rtables::add_colcounts")
def add_colcounts(lyt, format="(N=xx)"):
    out = _lyt(lyt).copy()
    out.show_colcounts = True
    out.colcount_format = _str1(format, "(N=xx)")
    return out


@r("add_rowcounts", "rtables::add_rowcounts")
def add_rowcounts(lyt, format="(N=xx)", alt_counts=False):
    return _lyt(lyt).rowcounts()


@r("split_rows_by", "rtables::split_rows_by")
def split_rows_by(lyt, var, labels_var=None, split_label=None, split_fun=NULL, parent_name=None, format=None,
                  na_str=None, nested=True, child_labels="default", label_pos="hidden", indent_mod=0,
                  page_by=False, page_prefix=None, section_div=None):
    v = _str1(var)
    rs = rt.RowSplit(v, _sf(split_fun), _str1(split_label, v) if split_label is not None else v,
                     _str1(label_pos, "hidden"), _str1(child_labels, "default"), int(_num1(indent_mod, 0)),
                     labels_var=_str1(labels_var) if labels_var is not None else None)
    return _lyt(lyt).split_rows(rs, _flag(nested, True))


@r("append_topleft", "rtables::append_topleft")
def append_topleft(lyt, newlines):
    out = _lyt(lyt).copy()
    out.topleft.extend(rv.strs(newlines))
    return out


@r("summarize_row_groups", "rtables::summarize_row_groups")
def summarize_row_groups(lyt, var="", label_fstr="%s", format="xx (xx.x%)", na_str="-", cfun=NULL,
                         indent_mod=0, extra_args=None):
    fstr = _str1(label_fstr, "%s")

    def cfun_(c):
        n = c.df.nrow
        lab = fstr.replace("%s", c.labelstr)
        return [rt.RowOut(lab, (n, n / c.N_col if c.N_col else float("nan")), _str1(format, "xx (xx.x%)"), lab)]

    return _lyt(lyt).summarize(rt.Content(cfun_, None, int(_num1(indent_mod, 0)), fstr))


@r("analyze", "rtables::analyze", ctx=True)
def analyze(lyt, vars, afun=NULL, var_labels=NULL, table_names=NULL, format=None, na_str=None, nested=True,
            inclNAs=False, extra_args=NULL, show_labels="default", indent_mod=0, section_div=None, _ctx=None):
    out = _lyt(lyt)
    vs = rv.strs(vars)
    labels = rv.strs(var_labels) if var_labels is not NULL else vs
    names = rv.strs(table_names) if table_names is not NULL else vs
    fmt = _str1(format) if format is not None else None
    for v, lab, nm in zip(vs, labels, names):
        def af(c, v=v):
            x = c.df.col(v) if c.df.has(v) else None
            if afun is NULL:
                n = len(x.where(~x.na)) if x is not None else 0
                return [rt.RowOut("n", n, fmt or "xx", "n")]
            res = _ctx.call(afun, x if x is not None else c.df)
            return _rowouts(res, fmt)
        out = out.analyze(rt.Analysis(af, v, nm, lab, _str1(show_labels, "default"), len(vs), int(_num1(indent_mod, 0))))
    return out


def _rowouts(res, fmt):
    if isinstance(res, RList):
        out = []
        for k, (n, v) in enumerate(res.items()):
            out.append(rt.RowOut(n or str(k + 1), rv.py(v), fmt, n or str(k + 1)))
        return out
    if isinstance(res, V):
        vals = res.to_list()
        if res.names:
            return [rt.RowOut(n, v, fmt, n) for n, v in zip(res.names, vals)]
        return [rt.RowOut("value", vals[0] if len(vals) == 1 else vals, fmt, "")]
    if isinstance(res, list) and res and isinstance(res[0], rt.RowOut):
        return res
    return [rt.RowOut("value", res, fmt, "")]


@r("in_rows", "rtables::in_rows")
def in_rows(*dots, _list=NULL, _names=NULL, _labels=NULL, _formats=NULL):
    vals = dots_split(dots)
    return RList([v for _, v in vals], [n for n, _ in vals])


@r("rcell", "rtables::rcell")
def rcell(x, format=None, colspan=1, label=None):
    return x


# -- build / post-process -----------------------------------------------------------------------
@r("build_table", "rtables::build_table")
def build_table(lyt, df, alt_counts_df=NULL, col_counts=NULL, col_total=None, topleft=None, hsep=None):
    if hasattr(lyt, "make"):
        return lyt.make(df if not isinstance(df, DF) and hasattr(df, "rows") else as_df(df))
    d = as_df(df)
    alt = as_df(alt_counts_df) if alt_counts_df is not NULL and alt_counts_df is not None else None
    return rt.build_table(_lyt(lyt), d, alt)


class PruneFun:
    def __init__(self, fn, name=""):
        self.fn = fn
        self.name = name

    def __call__(self, x):
        return self.fn(x)


@r("prune_table", "rtables::prune_table")
def prune_table(tt, prune_func=NULL, stop_depth=NULL, depth=0):
    pf = None
    if prune_func is not NULL and prune_func is not None:
        pf = prune_func.fn if isinstance(prune_func, PruneFun) else prune_func
        if hasattr(prune_func, "fn") and not isinstance(prune_func, PruneFun):
            pf = None
    sd = int(_num1(stop_depth)) if stop_depth is not NULL else None
    return rt.prune_table(tt, pf, sd)


@r("keep_rows", "rtables::keep_rows")
def keep_rows(row_condition):
    cond = row_condition.fn if isinstance(row_condition, PruneFun) else row_condition

    def pf(x):
        if not isinstance(x, rt.DataRow):
            return False
        return not cond(x)

    return PruneFun(pf, "keep_rows")


@r("keep_content_rows", "rtables::keep_content_rows")
def keep_content_rows(content_row_condition):
    cond = content_row_condition.fn if isinstance(content_row_condition, PruneFun) else content_row_condition

    def pf(x):
        if isinstance(x, rt.TableNode) and x.content:
            return not cond(x)
        return False

    return PruneFun(pf, "keep_content_rows")


@r("has_fraction_in_any_col", "tern::has_fraction_in_any_col")
def has_fraction_in_any_col(atleast, *dots, col_names=NULL, col_indices=NULL):
    a = _num1(atleast)

    def cond(row):
        fr = []
        for v in row.cells:
            if isinstance(v, (list, tuple)) and len(v) > 1 and v[1] is not None:
                fr.append(float(v[1]))
            else:
                fr.append(0.0)
        return any(f >= a for f in fr)

    return PruneFun(cond, "has_fraction_in_any_col")


@r("has_count_in_any_col", "tern::has_count_in_any_col")
def has_count_in_any_col(atleast, *dots):
    a = _num1(atleast)

    def cond(row):
        return any(rt._first(v) >= a for v in row.cells)

    return PruneFun(cond, "has_count_in_any_col")


@r("all_zero_or_na", "rtables::all_zero_or_na")
def all_zero_or_na_(tr):
    return rv.lgl([rt.all_zero_or_na(tr)])


@r("sort_at_path", "rtables::sort_at_path")
def sort_at_path(tt, path, scorefun, decreasing=NULL, na_pos="omit", **kw):
    fn = scorefun.fn if isinstance(scorefun, PruneFun) else scorefun
    if hasattr(fn, "fn") and not callable(fn):
        fn = fn.fn
    if isinstance(fn, rv.V):
        raise RError("scorefun must be a function")
    dec = None if decreasing is NULL or decreasing is None else _flag(decreasing)
    return rt.sort_at_path(tt, rv.strs(path), _as_score(fn), dec, _str1(na_pos, "omit"))


def _as_score(fn):
    from ..rfun import Builtin
    if isinstance(fn, Builtin):
        return lambda x: fn.fn(x)
    return fn


@r("cont_n_allcols", "rtables::cont_n_allcols")
def cont_n_allcols(tt):
    return rt.cont_n_allcols(tt)


@r("cont_n_onecol", "rtables::cont_n_onecol")
def cont_n_onecol(j):
    return PruneFun(rt.cont_n_onecol(int(_num1(j))), "cont_n_onecol")


@r("score_occurrences", "tern::score_occurrences")
def score_occurrences(table_row):
    return rt.score_occurrences(table_row)


@r("score_occurrences_cols", "tern::score_occurrences_cols")
def score_occurrences_cols(*dots, col_names=NULL, col_indices=NULL):
    idx = [int(i) - 1 for i in rv.as_numeric(_v(col_indices)).a] if col_indices is not NULL else None

    def f(row):
        cells = row.cells if idx is None else [row.cells[i] for i in idx]
        return float(sum(rt._first(v) for v in cells))

    return PruneFun(f, "score_occurrences_cols")


@r("table_shell", "rtables::table_shell")
def table_shell(tt):
    return tt


@r("main_footer<-")
def main_footer_set(obj, value):
    import copy
    out = copy.copy(obj)
    out.main_footer = rv.strs(value)
    return out


@r("main_title<-")
def main_title_set(obj, value):
    import copy
    out = copy.copy(obj)
    out.title = _str1(value)
    return out


@r("row_paths_summary", "col_paths_summary", "formatters::var_labels", "var_labels")
def var_labels(x, fill=False):
    if isinstance(x, DF):
        labs = [(v.attrs.get("label") or (k if _flag(fill) else None)) for k, v in x.cols.items()]
        return rv.chr_(labs, x.names)
    return NULL


__all__ = ["apply_split_fun", "SplitFun", "PruneFun"]
