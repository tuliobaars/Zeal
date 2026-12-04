# SPDX-License-Identifier: MIT
"""{cards}: Analysis Results Datasets (ARD), one statistic per row.

An ARD row: its groups ([(variable, level)]), variable, variable level,
context (summary / tabulate / tabulate_value / hierarchical / attributes /
total_n), stat_name, stat_label, stat (the value) and its formatting
function (cards' defaults: counts without decimals, p as a percentage with
one decimal, the other statistics with one decimal; round5: half away from
zero).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from ...r.ast import Call, Sym
from .. import vec as rv
from ..frame import DF, as_df
from ..interp import Formula, Lit, lambda_of
from ..rfun import MISSING_ARG, Named, Q, dots_split, r
from ..vec import NULL, RError, RList, V, as_character, as_numeric
from .base import _flag, _num1, _str1, _v
from .dplyr import q_of, select_names

INT_STATS = {"n", "N", "N_obs", "N_miss", "N_nonmiss", "n_cum", "N_cum", "count"}
LABELS = {"n": "n", "N": "N", "p": "%", "mean": "Mean", "sd": "SD", "median": "Median", "min": "Min", "max": "Max",
          "sum": "Sum", "p25": "Q1", "p75": "Q3", "var": "Variance", "N_obs": "Vector Length", "N_miss": "N Missing",
          "N_nonmiss": "N Non-missing", "p_miss": "% Missing", "p_nonmiss": "% Non-missing", "label": "Variable Label",
          "class": "Variable Class", "n_cum": "Cumulative N", "p_cum": "Cumulative %"}


def round5(x, digits):
    if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))):
        return x
    p = 10 ** digits
    z = abs(x) * p
    z = math.trunc(z + 0.5 + math.sqrt(2.220446049250313e-16))
    return (z / p) * (-1 if x < 0 else 1)


@dataclass
class Fmt:
    digits: int = 1
    scale: float = 1.0

    def __call__(self, v):
        if v is None:
            return "NA"
        if isinstance(v, bool):
            return "TRUE" if v else "FALSE"
        if isinstance(v, str):
            return v
        if isinstance(v, float) and math.isnan(v):
            return "NA"
        if isinstance(v, float) and math.isinf(v):
            return "Inf" if v > 0 else "-Inf"
        x = round5(float(v) * self.scale, self.digits)
        return f"{x:.{self.digits}f}"


def default_fmt(stat, value, is_int=False):
    if stat in INT_STATS or (is_int and stat in ("min", "max", "sum")):
        return Fmt(0)
    if stat in ("p", "p_miss", "p_nonmiss", "p_cum"):
        return Fmt(1, 100.0)
    if isinstance(value, (int, np.integer)) and not isinstance(value, bool):
        return Fmt(0)
    return Fmt(1)


@dataclass
class Row:
    groups: list
    variable: str
    level: object
    context: str
    stat_name: str
    stat: object
    stat_label: str = ""
    fmt: object = None

    def fmt_value(self):
        f = self.fmt or default_fmt(self.stat_name, self.stat)
        return f(self.stat) if callable(f) else str(self.stat)


@dataclass
class ARD:
    rows: list = field(default_factory=list)
    args: dict = field(default_factory=dict)
    r_class = ("card", "tbl_df", "data.frame")

    def r_nrow(self):
        return len(self.rows)

    def __repr__(self):
        return f"<ARD {len(self.rows)} rows>"

    def as_data_frame(self) -> DF:
        depth = max((len(r_.groups) for r_ in self.rows), default=0)
        cols = {}
        for k in range(depth):
            cols[f"group{k + 1}"] = rv.chr_([r_.groups[k][0] if len(r_.groups) > k else None for r_ in self.rows])
            cols[f"group{k + 1}_level"] = rv.chr_([_lvl(r_.groups[k][1]) if len(r_.groups) > k else None for r_ in self.rows])
        cols["variable"] = rv.chr_([r_.variable for r_ in self.rows])
        cols["variable_level"] = rv.chr_([_lvl(r_.level) for r_ in self.rows])
        cols["context"] = rv.chr_([r_.context for r_ in self.rows])
        cols["stat_name"] = rv.chr_([r_.stat_name for r_ in self.rows])
        cols["stat_label"] = rv.chr_([r_.stat_label for r_ in self.rows])
        cols["stat"] = rv.list_v([r_.stat for r_ in self.rows])
        cols["stat_fmt"] = rv.chr_([r_.fmt_value() for r_ in self.rows])
        cols["..ard_row.."] = rv.list_v(list(self.rows))
        return DF(cols, len(self.rows))

    @staticmethod
    def from_df(df: DF) -> "ARD":
        """An ARD back from its data frame (after dplyr verbs): the rows it
        still has, with the columns' current values."""
        import copy
        rows = []
        depth = 0
        while df.has(f"group{depth + 1}"):
            depth += 1
        src = df.cols.get("..ard_row..")
        for i in range(df.nrow):
            base = src.a[i] if src is not None else None
            r_ = copy.copy(base) if isinstance(base, Row) else Row([], "", None, "", "", None)
            groups = []
            for k in range(depth):
                g = df.cols[f"group{k + 1}"].get(i)
                if g is None:
                    continue
                lvl = base.groups[k][1] if isinstance(base, Row) and len(base.groups) > k and base.groups[k][0] == g else df.cols[f"group{k + 1}_level"].get(i)
                groups.append((g, lvl))
            r_.groups = groups
            for col, attr in (("variable", "variable"), ("context", "context"), ("stat_name", "stat_name"), ("stat_label", "stat_label")):
                if df.has(col):
                    r_.__dict__[attr] = df.cols[col].get(i)
            if df.has("stat"):
                v = df.cols["stat"]
                r_.stat = v.a[i] if v.t == "list" else v.get(i)
                if isinstance(r_.stat, V):
                    r_.stat = rv.py(r_.stat)
            if not isinstance(base, Row) and df.has("variable_level"):
                r_.level = df.cols["variable_level"].get(i)
            if r_.fmt is None:
                r_.fmt = default_fmt(r_.stat_name, r_.stat)
            rows.append(r_)
        return ARD(rows)

    def to_records(self):
        out = []
        for r_ in self.rows:
            d = {}
            for k, (g, l) in enumerate(r_.groups):
                d[f"group{k + 1}"] = g
                d[f"group{k + 1}_level"] = _lvl(l)
            d.update(variable=r_.variable, variable_level=_lvl(r_.level), context=r_.context, stat_name=r_.stat_name,
                     stat_label=r_.stat_label, stat=_json(r_.stat), stat_fmt=r_.fmt_value())
            out.append(d)
        return out


def _lvl(v):
    if v is None:
        return None
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, float):
        return rv.fmt_num(v)
    return str(v)


def _json(v):
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating,)):
        return float(v)
    return v


def mk(groups, variable, level, context, stat_name, stat, label=None, fmt=None, is_int=False):
    return Row(list(groups), variable, level, context, stat_name, stat, label or LABELS.get(stat_name, stat_name),
               fmt or default_fmt(stat_name, stat, is_int))


# -- helpers -------------------------------------------------------------------------------------------
def _levels(x: V):
    if x.t == "fct":
        return list(x.levels)
    if x.t == "lgl":
        vals = set(x.where(~x.na).to_list())
        return [v for v in (False, True) if v in vals]
    u = rv.unique_values(x)
    u = u.where(~u.na)
    return u.take(rv.order([u])).to_list()


def _values(x: V):
    return x.to_list()


def _by_groups(df: DF, by: list, levels_from: DF | None = None, strata: list | None = None):
    """[(groups [(var, level)], row positions)] for every combination of by
    levels (all of them) and of strata values (those observed), as cards."""
    strata = [x for x in (strata or []) if x not in (by or [])]
    if not by and not strata:
        return [([], np.arange(df.nrow))]
    src = levels_from or df
    combos = [[]]
    for b in by or []:
        lv = _levels(src.col(b)) if src.has(b) else _levels(df.col(b))
        combos = [c + [(b, l)] for c in combos for l in lv]
    cols = {b: _values(df.col(b)) for b in list(by or []) + strata}
    if strata:
        lvls = {x: _levels(df.col(x)) for x in strata}
        seen = list(dict.fromkeys(tuple(cols[x][i] for x in strata) for i in range(df.nrow)))
        seen = [t for t in seen if not any(v is None for v in t)]
        seen.sort(key=lambda t: tuple(lvls[x].index(v) if v in lvls[x] else 10 ** 6 for x, v in zip(strata, t)))
        combos = [c + list(zip(strata, t)) for c in combos for t in seen]
    out = []
    for c in combos:
        idx = [i for i in range(df.nrow) if all(cols[b][i] == l for b, l in c)]
        out.append((c, np.array(idx, np.int64)))
    return out


def _vars(ctx, q, df, default=None):
    if q is None or q is MISSING_ARG or q is NULL:
        return list(default or [])
    return select_names(q, df, ctx)


class StatSpec:
    """The statistics of a variable: names and functions (None: built in)."""

    def __init__(self, names, fns=None):
        self.names = list(names)
        self.fns = fns or {}


@r("continuous_summary_fns", "cards::continuous_summary_fns")
def continuous_summary_fns(summaries=NULL, other_stats=NULL):
    names = rv.strs(summaries) if summaries is not NULL else ["N", "mean", "sd", "median", "p25", "p75", "min", "max"]
    fns = {}
    if isinstance(other_stats, RList):
        for k, f in other_stats.items():
            fns[k] = f
            names.append(k)
    return StatSpec(names, fns)


def _stat_for(spec_arg, var, df, ctx, default, selectors=None):
    """A statistic= argument (formula list: everything() ~ ...) for var."""
    if spec_arg is None or spec_arg is NULL or spec_arg is MISSING_ARG:
        return default
    items = spec_arg.values if isinstance(spec_arg, RList) and not isinstance(spec_arg, StatSpec) else [spec_arg]
    names = spec_arg.names if isinstance(spec_arg, RList) else None
    out = default
    for k, it in enumerate(items):
        if isinstance(it, Formula):
            if it.lhs is None:
                sel = df.names
            else:
                sel = select_names(Q(it.lhs, it.env), df, ctx, extra_selectors=selectors, strict=False)
            if var in sel:
                out = ctx.interp.eval(it.rhs, it.env)
        elif names and names[k] == var:
            out = it
    return out


def _num_stat(name, x: np.ndarray, fns, ctx):
    if name in fns:
        f = fns[name]
        from ..interp import Closure
        v = ctx.call(lambda_of(f) if isinstance(f, Formula) else f, rv.num(x.tolist()))
        return rv.py(v)
    n = len(x)
    if name == "N":
        return n
    if n == 0:
        return None
    if name == "mean":
        return float(np.mean(x))
    if name == "sd":
        return float(np.std(x, ddof=1)) if n > 1 else None
    if name == "var":
        return float(np.var(x, ddof=1)) if n > 1 else None
    if name == "median":
        return float(np.median(x))
    if name == "p25":
        return float(np.quantile(x, 0.25, method="inverted_cdf")) if False else _q2(x, 0.25)
    if name == "p75":
        return _q2(x, 0.75)
    if name == "min":
        return float(np.min(x))
    if name == "max":
        return float(np.max(x))
    if name == "sum":
        return float(np.sum(x))
    if name == "N_obs":
        return n
    raise RError(f"unknown statistic {name}")


def _q2(x, p):
    """quantile(type = 2), cards' default."""
    xs = np.sort(x)
    n = len(xs)
    j = math.floor(n * p)
    g = n * p - j
    if g > 0:
        return float(xs[min(j, n - 1)])
    return float((xs[max(j - 1, 0)] + xs[min(j, n - 1)]) / 2)


def summary_rows(df, variables, by, ctx, statistic=None, fmt_fun=None, stat_label=None, levels_from=None, strata=None):
    rows = []
    default = StatSpec(["N", "mean", "sd", "median", "p25", "p75", "min", "max"])
    for groups, idx in _by_groups(df, by, levels_from, strata):
        for v in variables:
            x = df.col(v)
            xn = as_numeric(x).a[idx] if x.t != "chr" else np.array([])
            xn = xn[~np.isnan(xn)] if len(xn) else xn
            spec = _stat_for(statistic, v, df, ctx, default)
            if isinstance(spec, RList):
                spec = StatSpec(spec.names or [], {n: f for n, f in spec.items()})
            elif isinstance(spec, V):
                spec = StatSpec(rv.strs(spec))
            is_int = x.t in ("int", "lgl")
            fmts = _stat_for(fmt_fun, v, df, ctx, None)
            labs = _stat_for(stat_label, v, df, ctx, None)
            for s in spec.names:
                val = _num_stat(s, xn, spec.fns, ctx)
                if is_int and s in ("min", "max", "sum") and val is not None:
                    val = int(val)
                if is_int and s == "median" and val is not None and len(xn) % 2 == 1:
                    val = int(val)
                f = None
                if isinstance(fmts, RList):
                    fv = fmts.get(s)
                    if fv is not None:
                        f = _fmt_of(fv)
                lab = None
                if isinstance(labs, RList):
                    lv = labs.get(s)
                    if lv is not None:
                        lab = _str1(lv)
                rows.append(mk(groups, v, None, "summary", s, val, lab, f, is_int))
    return rows


def _fmt_of(v):
    if isinstance(v, Fmt):
        return v
    if isinstance(v, V) and v.is_numeric():
        return Fmt(int(_num1(v)))
    if callable(v):
        return v
    return None


def tabulate_rows(df, variables, by, ctx, denominator=None, statistic=None, levels_from=None, context="tabulate", strata=None):
    rows = []
    for groups, idx in _by_groups(df, by, levels_from, strata):
        for v in variables:
            x = df.col(v)
            vals = [x.get(int(i)) for i in idx]
            spec = _stat_for(statistic, v, df, ctx, ["n", "N", "p"])
            names = rv.strs(spec) if isinstance(spec, V) else list(spec)
            if denominator is not None:
                N = _rows_in(denominator, groups)
            else:
                N = sum(1 for y in vals if y is not None)
            for lv in _levels(x):
                n = sum(1 for y in vals if y == lv)
                for s in names:
                    val = {"n": n, "N": N, "p": (n / N if N else None)}.get(s)
                    rows.append(mk(groups, v, lv, context, s, val))
    return rows


def _rows_in(den: DF, groups):
    m = np.ones(den.nrow, bool)
    for g, l in groups:
        if den.has(g):
            col = den.col(g).to_list()
            m &= np.array([c == l for c in col], bool)
    return int(m.sum())


def _denominator(den):
    if den is None or den is NULL or den is MISSING_ARG:
        return None
    if isinstance(den, (DF,)):
        return den
    if hasattr(den, "cols"):
        return den
    return None


# -- R functions ------------------------------------------------------------------------------------------
def _with_data_by(call_q: Q, data, by, ctx):
    """Evaluate an ard_*() call of ard_stack() with its data and .by."""
    from ...r.ast import Arg
    e = call_q.expr
    if not isinstance(e, Call):
        raise RError("ard_stack() takes ard_*() calls")
    args = [Arg(None, Lit(data))] + [a for a in e.args]
    if by is not None and not any(a.name == "by" for a in e.args):
        args.append(Arg("by", Lit(rv.chr_(by)) if by else Lit(NULL)))
    return ctx.interp.eval(Call(e.fn, args), call_q.env)


@r("ard_stack", "cards::ard_stack", quote=("dots", "by"), ctx=True)
def ard_stack(data, *dots, by=None, overall=False, missing=False, attributes=False, total_n=False, shuffle=False,
              by_stats=True, _ctx=None):
    d = as_df(data)
    byv = _vars(_ctx, by, d)
    out = []
    used = []
    for q in dots:
        res = _with_data_by(q, d, byv, _ctx)
        out.extend(res.rows)
        used.extend(v for v in dict.fromkeys(r_.variable for r_ in res.rows) if v not in used)
    if _flag(overall) and byv:
        for q in dots:
            res = _with_data_by(q, d, [], _ctx)
            out.extend(res.rows)
    if byv and _flag(by_stats, True):
        out.extend(tabulate_rows(d, byv, [], _ctx))
    if _flag(attributes):
        out.extend(_attributes(d, used + byv))
    if _flag(total_n):
        out.append(mk([], "..ard_total_n..", None, "total_n", "N", d.nrow))
    return ARD(out, {"by": byv})


def _attributes(d, vars_):
    out = []
    for v in vars_:
        if not d.has(v):
            continue
        out.append(Row([], v, None, "attributes", "label", d.label(v) or v, "Variable Label", lambda x: str(x)))
        cls = {"fct": "factor", "chr": "character", "num": "numeric", "int": "integer", "lgl": "logical"}.get(d.col(v).t, "character")
        out.append(Row([], v, None, "attributes", "class", cls, "Variable Class", lambda x: str(x)))
    return out


@r("ard_summary", "cards::ard_summary", "ard_continuous", "cards::ard_continuous", quote=("variables", "by", "strata"), ctx=True)
def ard_summary(data, variables=None, by=None, strata=None, statistic=NULL, fmt_fun=NULL, stat_label=NULL,
                fmt_fn=NULL, _ctx=None):
    d = as_df(data)
    vs = _vars(_ctx, variables, d)
    byv = _by_list(by, d, _ctx)
    sv = _vars(_ctx, strata, d) if strata is not None else []
    return ARD(summary_rows(d, vs, byv, _ctx, statistic, fmt_fun if fmt_fun is not NULL else fmt_fn, stat_label, strata=sv))


def _by_list(by, d, ctx):
    if isinstance(by, Q) and isinstance(by.expr, Lit):
        v = by.expr.value
        return rv.strs(v) if v is not NULL else []
    return _vars(ctx, by, d)


@r("ard_tabulate", "cards::ard_tabulate", "ard_categorical", "cards::ard_categorical", quote=("variables", "by", "strata"), ctx=True)
def ard_tabulate(data, variables=None, by=None, strata=None, statistic=NULL, denominator=NULL, fmt_fun=NULL,
                 stat_label=NULL, _ctx=None):
    d = as_df(data)
    vs = _vars(_ctx, variables, d)
    byv = _by_list(by, d, _ctx)
    den = _denominator(denominator) if not isinstance(denominator, V) else None
    sv = _vars(_ctx, strata, d) if strata is not None else []
    rows = tabulate_rows(d, vs, byv, _ctx, den, statistic, strata=sv)
    if isinstance(stat_label, (RList, Formula)):
        for r_ in rows:
            lab = _stat_for(stat_label, r_.variable, d, _ctx, None)
            if isinstance(lab, RList) and lab.get(r_.stat_name) is not None:
                r_.stat_label = _str1(lab.get(r_.stat_name))
    return ARD(rows)


@r("ard_tabulate_value", "cards::ard_tabulate_value", "ard_dichotomous", "cards::ard_dichotomous",
   quote=("variables", "by", "strata"), ctx=True)
def ard_tabulate_value(data, variables=None, by=None, strata=None, value=NULL, statistic=NULL, denominator=NULL,
                       fmt_fun=NULL, stat_label=NULL, _ctx=None):
    d = as_df(data)
    vs = _vars(_ctx, variables, d)
    byv = _by_list(by, d, _ctx)
    den = _denominator(denominator)
    sv = _vars(_ctx, strata, d) if strata is not None else []
    rows = []
    for groups, idx in _by_groups(d, byv, None, sv):
        for v in vs:
            x = d.col(v)
            val = _stat_for(value, v, d, _ctx, None)
            target = rv.py(val) if val is not None else (_levels(x)[-1] if _levels(x) else True)
            vals = [x.get(int(i)) for i in idx]
            nonmiss = [y for y in vals if y is not None]
            n = sum(1 for y in nonmiss if y == target)
            N = _rows_in(den, groups) if den is not None else len(nonmiss)
            spec = _stat_for(statistic, v, d, _ctx, ["n", "N", "p"])
            names = rv.strs(spec) if isinstance(spec, V) else list(spec)
            for s in names:
                rows.append(mk(groups, v, target, "tabulate_value", s, {"n": n, "N": N, "p": n / N if N else None}[s]))
    return ARD(rows)


@r("ard_tabulate_rows", "cards::ard_tabulate_rows", quote=("by", "strata"), ctx=True)
def ard_tabulate_rows(data, by=None, strata=None, _ctx=None):
    d = as_df(data)
    byv = _by_list(by, d, _ctx)
    sv = _vars(_ctx, strata, d)
    rows = []
    for groups, idx in _by_groups(d, byv):
        if not sv:
            rows.append(mk(groups, "..row_count..", True, "tabulate_value", "n", len(idx)))
            continue
        x = d.col(sv[0])
        vals = [x.get(int(i)) for i in idx]
        for lv in [l for l in _levels(x) if l in set(x.to_list())]:
            rows.append(mk(groups + [(sv[0], lv)], "..row_count..", True, "tabulate_value", "n",
                           sum(1 for y in vals if y == lv)))
    return ARD(rows)


@r("ard_total_n", "cards::ard_total_n")
def ard_total_n(data):
    d = as_df(data)
    return ARD([mk([], "..ard_total_n..", None, "total_n", "N", d.nrow)])


@r("ard_attributes", "cards::ard_attributes", quote=("variables",), ctx=True)
def ard_attributes(data, variables=None, label=NULL, _ctx=None):
    d = as_df(data)
    return ARD(_attributes(d, _vars(_ctx, variables, d, d.names)))


def hierarchical_rows(data: DF, variables, by, id_, denominator: DF | None, ctx, overall=False, over_variables=False,
                      include=None, statistic=None, by_stats=True):
    """ard_stack_hierarchical(): subjects with at least one record at every
    level (by_stats: also the counts of the `by` variables in the denominator)."""
    rows = []
    den = denominator
    include = include or variables
    if den is not None and by and by_stats:
        for b in by:
            rows.extend(tabulate_rows(den, [b], [], ctx))
    ids = as_character(data.col(id_)).to_list()
    vcols = {v: data.col(v).to_list() for v in variables}

    def group_rows(by_sel):
        lv_src = den if den is not None else data
        return _by_groups(data, by_sel, lv_src)

    def add_level(groups, idx, N):
        out = []
        # each prefix of the hierarchy
        seen_paths = []
        for i in range(len(data.col(variables[0]))):
            path = tuple(vcols[v][i] for v in variables)
            if path not in seen_paths:
                seen_paths.append(path)
        del seen_paths
        idxset = set(idx.tolist())
        # level k combinations observed in the whole data (every group gets them, 0 if absent)
        for k, v in enumerate(variables):
            combos = []
            for i in range(data.nrow):
                key = tuple(vcols[u][i] for u in variables[:k + 1])
                if any(x is None for x in key):
                    continue
                if key not in combos:
                    combos.append(key)
            if v not in include:
                continue
            lvls = {u: _levels(data.col(u)) for u in variables[:k + 1]}
            combos.sort(key=lambda key: tuple(lvls[u].index(key[j]) if key[j] in lvls[u] else 10 ** 6
                                              for j, u in enumerate(variables[:k + 1])))
            for key in combos:
                subj = {ids[i] for i in idxset if tuple(vcols[u][i] for u in variables[:k + 1]) == key}
                n = len(subj)
                g = groups + [(variables[j], key[j]) for j in range(k)]
                out.append(mk(g, v, key[k], "hierarchical", "n", n))
                out.append(mk(g, v, key[k], "hierarchical", "N", N))
                out.append(mk(g, v, key[k], "hierarchical", "p", n / N if N else None))
        return out

    for groups, idx in group_rows(by):
        N = _rows_in(den, groups) if den is not None else len(set(ids[i] for i in idx))
        if over_variables:
            n = len({ids[i] for i in idx})
            rows.append(mk(groups, "..ard_hierarchical_overall..", True, "hierarchical", "n", n))
            rows.append(mk(groups, "..ard_hierarchical_overall..", True, "hierarchical", "N", N))
            rows.append(mk(groups, "..ard_hierarchical_overall..", True, "hierarchical", "p", n / N if N else None))
        rows.extend(add_level(groups, idx, N))
    if overall and by:
        idx = np.arange(data.nrow)
        N = den.nrow if den is not None else len(set(ids))
        if over_variables:
            n = len(set(ids))
            rows.append(mk([], "..ard_hierarchical_overall..", True, "hierarchical", "n", n))
            rows.append(mk([], "..ard_hierarchical_overall..", True, "hierarchical", "N", N))
            rows.append(mk([], "..ard_hierarchical_overall..", True, "hierarchical", "p", n / N if N else None))
        rows.extend(add_level([], idx, N))
    return rows


@r("ard_stack_hierarchical", "cards::ard_stack_hierarchical", quote=("variables", "by", "id", "include"), ctx=True)
def ard_stack_hierarchical(data, variables=None, by=None, id=None, denominator=NULL, include=None, statistic=NULL,
                           overall=False, over_variables=False, attributes=False, total_n=False, shuffle=False,
                           by_stats=True, _ctx=None):
    d = as_df(data)
    vs = _vars(_ctx, variables, d)
    byv = _vars(_ctx, by, d)
    idv = _vars(_ctx, id, d)[0]
    den = _denominator(denominator)
    inc = _vars(_ctx, include, d) if include is not None else None
    rows = hierarchical_rows(d, vs, byv, idv, den, _ctx, _flag(overall), _flag(over_variables), inc,
                             by_stats=_flag(by_stats, True))
    if _flag(total_n):
        rows.append(mk([], "..ard_total_n..", None, "total_n", "N", den.nrow if den is not None else d.nrow))
    return ARD(rows, {"variables": vs, "by": byv})


@r("ard_tabulate_max", "cards::ard_tabulate_max", quote=("variables", "by", "id"), ctx=True)
def ard_tabulate_max(data, variables=None, id=None, by=None, statistic=NULL, denominator=NULL, quiet=False, _ctx=None):
    d = as_df(data)
    vs = _vars(_ctx, variables, d)
    byv = _vars(_ctx, by, d)
    idv = _vars(_ctx, id, d)[0]
    den = _denominator(denominator)
    rows = []
    ids = as_character(d.col(idv)).to_list()
    for v in vs:
        x = d.col(v)
        f = x if x.t == "fct" else rv.factor(x)
        codes = f.a
        best = {}
        for i in range(d.nrow):
            if f.na[i]:
                continue
            key = (ids[i],) + tuple(d.col(b).get(i) for b in byv)
            best[key] = max(best.get(key, -1), int(codes[i]))
        for groups, idx in _by_groups(d, byv, den):
            N = _rows_in(den, groups) if den is not None else len({ids[i] for i in idx})
            gvals = tuple(l for _, l in groups)
            for k, lv in enumerate(f.levels):
                n = sum(1 for key, c in best.items() if c == k and key[1:] == gvals)
                rows.append(mk(groups, v, lv, "tabulate", "n", n))
                rows.append(mk(groups, v, lv, "tabulate", "N", N))
                rows.append(mk(groups, v, lv, "tabulate", "p", n / N if N else None))
    if den is not None and byv:
        rows.extend(tabulate_rows(den, byv, [], _ctx))
    return ARD(rows)


@r("bind_ard", "cards::bind_ard")
def bind_ard(*dots, update=False, order=False, quiet=False):
    out = []
    for _, v in dots_split(dots):
        if isinstance(v, ARD):
            out.extend(v.rows)
        elif isinstance(v, RList):
            for x in v.values:
                if isinstance(x, ARD):
                    out.extend(x.rows)
    # duplicates (same group, variable, level, statistic): the first is kept
    seen = set()
    uniq = []
    for r_ in out:
        k = (tuple((g, _lvl(l)) for g, l in r_.groups), r_.variable, _lvl(r_.level), r_.context, r_.stat_name)
        if k in seen:
            continue
        seen.add(k)
        uniq.append(r_)
    return ARD(uniq)


@r("sort_ard_hierarchical", "cards::sort_ard_hierarchical")
def sort_ard_hierarchical(x, sort=NULL):
    mode = "descending"
    if isinstance(sort, Formula):
        mode = _sort_mode(sort)
    elif isinstance(sort, V):
        mode = _str1(sort)
    return ARD(_sort_hier(x.rows, mode), x.args)


def _sort_mode(f: Formula):
    rhs = f.rhs
    from ...r.ast import Const
    if isinstance(rhs, Const):
        return rhs.value
    return "descending"


def _sort_hier(rows, mode):
    """Hierarchical rows: at each level, the levels by their overall count
    (descending) or alphanumerically; the other rows keep their place."""
    if mode != "descending":
        return rows
    # scores: n summed over the by groups
    by_vars = {r_.variable for r_ in rows if r_.context == "tabulate" and not r_.groups}
    score = {}
    for r_ in rows:
        if r_.context == "hierarchical" and r_.stat_name == "n":
            parent = tuple((g, _lvl(l)) for g, l in r_.groups if g not in by_vars)
            key = (parent, r_.variable, _lvl(r_.level))
            score[key] = score.get(key, 0) + (r_.stat or 0)

    def key_of(r_):
        parent = tuple((g, _lvl(l)) for g, l in r_.groups if g not in by_vars)
        return parent, r_.variable, _lvl(r_.level)

    hier = [r_ for r_ in rows if r_.context == "hierarchical" and r_.variable != "..ard_hierarchical_overall.."]
    other = [r_ for r_ in rows if not (r_.context == "hierarchical" and r_.variable != "..ard_hierarchical_overall..")]

    def path_score(r_):
        parent, var, lvl = key_of(r_)
        parts = []
        for k in range(len(parent)):
            pk = (parent[:k], parent[k][0], parent[k][1])
            parts.append((-score.get(pk, 0), parent[k][1]))
        parts.append((-score.get((parent, var, lvl), 0), lvl))
        return parts

    hier.sort(key=path_score)
    return other + hier


@r("filter_ard_hierarchical", "cards::filter_ard_hierarchical", quote=("filter",), ctx=True)
def filter_ard_hierarchical(x, filter=None, keep_empty=False, _ctx=None):
    """cards::filter_ard_hierarchical(): the levels of the innermost hierarchy
    variable kept where the filter (on n, N, p) holds in any `by` group (the
    overall statistics do not count); without keep_empty, the outer levels
    left with no inner level go too."""
    if filter is None or not isinstance(x, ARD):
        return x
    from .dplyr import q_of
    variables = list(x.args.get("variables") or [])
    by = list(x.args.get("by") or [])
    if not variables:
        return x
    inner = variables[-1]
    q = q_of(filter, _ctx)
    stats: dict = {}
    for r_ in x.rows:
        if r_.variable != inner:
            continue
        bykey = tuple((g, l) for g, l in r_.groups if g in by)
        if not bykey:
            continue  # the overall column
        key = (tuple((g, l) for g, l in r_.groups if g not in by), r_.level)
        stats.setdefault(key, {}).setdefault(bykey, {})[r_.stat_name] = r_.stat
    keep = set()
    for key, per in stats.items():
        cols = {k: rv.num([float(v[k]) if v.get(k) is not None and v.get(k) == v.get(k) else None for v in per.values()])
                for k in ("n", "N", "p")}
        df = DF(cols, len(per))
        m = rv.truthy_mask(_v(_ctx.mask(q, df, None)))
        if bool(np.any(m)):
            keep.add(key)
    rows = [r_ for r_ in x.rows if r_.variable != inner or
            (tuple((g, l) for g, l in r_.groups if g not in by), r_.level) in keep]
    if not _flag(keep_empty) and len(variables) > 1:
        # outer levels with no inner level left
        alive = {tuple(l for g, l in r_.groups if g not in by) for r_ in rows if r_.variable == inner}
        outer = variables[:-1]
        rows = [r_ for r_ in rows if r_.variable not in outer or
                any(path[:len([g for g, _ in r_.groups if g not in by]) + 1] ==
                    tuple(l for g, l in r_.groups if g not in by) + (r_.level,) for path in alive)]
    return ARD(rows, x.args)


@r("tidy_ard_row_order", "cards::tidy_ard_row_order", "tidy_ard_column_order", "cards::tidy_ard_column_order")
def tidy_ard_row_order(x, *dots):
    return x


@r("label_round", "cards::label_round")
def label_round(digits=1, scale=1, width=None):
    return Fmt(int(_num1(digits, 1)), _num1(scale, 1.0))


@r("apply_fmt_fun", "cards::apply_fmt_fun", "apply_fmt_fn")
def apply_fmt_fun(x, replace=False):
    return x


__all__ = ["ARD", "Row", "mk", "hierarchical_rows", "summary_rows", "tabulate_rows", "Fmt", "round5"]
