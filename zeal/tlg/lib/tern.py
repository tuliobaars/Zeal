# SPDX-License-Identifier: MIT
"""tern: the analysis functions of the TLG templates (and its data helpers).

Each layout function adds an rtables analysis (or content rows) whose
function computes tern's statistics in one cell: the rows, with tern's
default labels and formats (overridable with .stats / .labels / .formats /
.indent_mods, as in tern).
"""
from __future__ import annotations

import math

import numpy as np
from scipy import stats as sps

from .. import rtables as rt
from .. import stats as st
from .. import vec as rv
from ..formats import fmt_count_fraction, fmt_count_fraction_fixed_dp, fmt_fraction
from ..frame import DF, as_df
from ..rfun import MISSING_ARG, Named, dots_split, r
from ..vec import NULL, RError, RList, V, as_character, as_numeric, is_null
from .base import _flag, _num1, _str1, _v
from .rtables_fns import _lyt

LABELS = {
    "n": "n", "sum": "Sum", "mean": "Mean", "sd": "SD", "se": "SE", "mean_sd": "Mean (SD)", "mean_se": "Mean (SE)",
    "mean_ci": "Mean 95% CI", "mean_sei": "Mean -/+ 1xSE", "mean_sdi": "Mean -/+ 1xSD",
    "mean_pval": "Mean p-value (H0: mean = 0)", "median": "Median", "mad": "Median Absolute Deviation",
    "median_ci": "Median 95% CI", "quantiles": "25% and 75%-ile", "iqr": "IQR", "range": "Min - Max",
    "min": "Minimum", "max": "Maximum", "median_range": "Median (Min - Max)", "cv": "CV (%)",
    "geom_mean": "Geometric Mean", "geom_mean_ci": "Geometric Mean 95% CI", "geom_cv": "CV % Geometric Mean",
    "geom_sd": "Geometric SD", "geom_mean_sd": "Geometric Mean (SD)", "count": "count",
    "count_fraction": "count_fraction", "unique": "Number of patients with at least one event",
    "nonunique": "Number of events", "unique_count": "Number of unique patients",
}
FORMATS = {
    "n": "xx.", "sum": "xx.x", "mean": "xx.x", "sd": "xx.x", "se": "xx.x", "mean_sd": "xx.x (xx.x)",
    "mean_se": "xx.x (xx.x)", "mean_ci": "(xx.xx, xx.xx)", "mean_sei": "(xx.xx, xx.xx)", "mean_sdi": "(xx.xx, xx.xx)",
    "mean_pval": "x.xxxx | (<0.0001)", "median": "xx.x", "mad": "xx.x", "median_ci": "(xx.xx, xx.xx)",
    "quantiles": "xx.x - xx.x", "iqr": "xx.x", "range": "xx.x - xx.x", "min": "xx.x", "max": "xx.x",
    "median_range": "xx.x (xx.x - xx.x)", "cv": "xx.x", "geom_mean": "xx.x", "geom_mean_ci": "(xx.xx, xx.xx)",
    "geom_cv": "xx.x", "geom_sd": "xx.x", "geom_mean_sd": "xx.x (xx.x)", "count": "xx.",
    "count_fraction": fmt_count_fraction_fixed_dp, "fraction": fmt_fraction, "unique": "xx (xx.x%)",
    "nonunique": "xx", "unique_count": "xx",
}
NUMERIC_STATS = ["n", "sum", "mean", "sd", "se", "mean_sd", "mean_se", "mean_ci", "mean_sei", "mean_sdi", "mean_pval",
                 "median", "mad", "median_ci", "quantiles", "iqr", "range", "min", "max", "median_range", "cv",
                 "geom_mean", "geom_mean_ci", "geom_cv", "geom_sd", "geom_mean_sd"]


# -- options -------------------------------------------------------------------------------------
def _named(x):
    if x is None or x is NULL or x is MISSING_ARG:
        return {}
    if isinstance(x, dict):
        return x
    if isinstance(x, RList):
        return {n: v for n, v in x.items()}
    if isinstance(x, V):
        if x.names is None:
            return {"": x}
        return {n: x.take([i]) for i, n in enumerate(x.names)}
    return {}


def _labels_opt(labels):
    out = {}
    for k, v in _named(labels).items():
        out[k] = _str1(v)
    return out


def _formats_opt(formats):
    out = {}
    for k, v in _named(formats).items():
        if isinstance(v, V):
            out[k] = _str1(v)
        else:
            out[k] = _fmt_fn(v)
    return out


def _fmt_fn(v):
    if callable(v) and not hasattr(v, "fn"):
        return v
    name = getattr(v, "name", "")
    if name in FORMAT_FUNCS:
        return FORMAT_FUNCS[name]
    return None


def _indent_opt(indent_mods):
    if indent_mods is None or indent_mods is NULL or indent_mods is MISSING_ARG:
        return {}, 0
    v = _v(indent_mods)
    if v.names:
        return {n: int(x) for n, x in zip(v.names, as_numeric(v).a)}, 0
    return {}, int(_num1(v))


class Opts:
    def __init__(self, stats, default, formats=NULL, labels=NULL, indent_mods=NULL, default_indent=0):
        self.stats = rv.strs(stats) if stats is not None and stats is not NULL and stats is not MISSING_ARG else list(default)
        self.formats = _formats_opt(formats)
        self.labels = _labels_opt(labels)
        self.indents, self.indent_all = _indent_opt(indent_mods)
        if not self.indents and self.indent_all == 0:
            self.indent_all = default_indent

    def fmt(self, stat, default=None):
        return self.formats.get(stat, default if default is not None else FORMATS.get(stat))

    def label(self, stat, default=None):
        return self.labels.get(stat, default if default is not None else LABELS.get(stat, stat))

    def indent(self, stat):
        return self.indents.get(stat, self.indent_all)

    def row(self, stat, value, label=None, fmt=None, name=None):
        if stat in self.labels:
            lab = self.labels[stat]
        elif label is not None:
            lab = label
        else:
            lab = LABELS.get(stat, stat)
        return rt.RowOut(name or stat, value, self.fmt(stat, fmt), lab, self.indent(stat))


def _var_label(df: DF, var):
    v = df.cols.get(var)
    if v is not None and v.attrs.get("label"):
        return v.attrs["label"]
    return var


def _show(show_labels, default="default"):
    return _str1(show_labels, default) if show_labels is not None and show_labels is not NULL else default


def _names_for(vars_, table_names):
    return rv.strs(table_names) if table_names is not NULL and table_names is not None else list(vars_)


# -- data helpers ---------------------------------------------------------------------------------
def sas_na(x: V) -> V:
    if x.t == "chr":
        na = x.na | np.array([not s.strip() for s in x.a], bool)
        return V("chr", x.a, na, x.names, None, dict(x.attrs))
    if x.t == "fct":
        vals = [None if (v is None or not v.strip()) else v for v in x.to_list()]
        levels = [l for l in x.levels if l.strip()]
        out = rv.fct(vals, levels)
        out.attrs = dict(x.attrs)
        return out
    return x


def explicit_na(x: V, label="<Missing>") -> V:
    if x.t == "fct":
        vals = [label if v is None else v for v in x.to_list()]
        levels = list(x.levels) + ([label] if any(v is None for v in x.to_list()) and label not in x.levels else [])
        out = rv.fct(vals, levels)
        out.attrs = dict(x.attrs)
        return out
    if x.t == "chr":
        a = x.a.copy()
        a[x.na] = label
        return V("chr", a, np.zeros(len(x), bool), x.names, None, dict(x.attrs))
    return x


@r("df_explicit_na", "tern::df_explicit_na")
def df_explicit_na(data, omit_columns=NULL, char_as_factor=True, logical_as_factor=False, na_level="<Missing>"):
    if not isinstance(data, DF) and hasattr(data, "rows"):
        return data  # a model's tidy table (already explicit)
    df = as_df(data)
    omit = set(rv.strs(omit_columns))
    lvl = _str1(na_level, "<Missing>")
    cols = {}
    for k, x in df.cols.items():
        if k in omit:
            cols[k] = x
            continue
        do_char = x.t == "chr" and _flag(char_as_factor, True)
        do_lgl = x.t == "lgl" and _flag(logical_as_factor)
        xi = as_character(x) if do_lgl else x
        if xi.t in ("fct", "chr"):
            label = x.attrs.get("label")
            xi = explicit_na(sas_na(xi), lvl)
            if do_char or do_lgl:
                vals = rv.strs(xi)
                uniq = sorted({v for v in vals if v != lvl}, key=rv.sort_key_str)
                if lvl in vals:
                    uniq.append(lvl)
                xi = rv.fct(vals, uniq)
            if label:
                xi.attrs["label"] = label
            cols[k] = xi
        else:
            cols[k] = x
    return DF(cols, df.nrow, df.groups)


@r("var_relabel", "formatters::var_relabel", "tern::var_relabel")
def var_relabel(x, *dots):
    df = as_df(x)
    out = df.copy()
    for name, val in dots_split(dots):
        if name not in out.cols:
            raise RError(f"var_relabel(): no column {name}")
        v = out.cols[name].copy()
        v.attrs["label"] = _str1(val)
        out.cols[name] = v
    return out


@r("obj_label", "formatters::obj_label")
def obj_label(x):
    if isinstance(x, V):
        return rv.chr_([x.attrs.get("label")])
    return NULL


@r("with_label", "formatters::with_label")
def with_label(x, label):
    out = _v(x).copy()
    out.attrs["label"] = _str1(label)
    return out


@r("explicit_na", "tern::explicit_na")
def explicit_na_(x, label="<Missing>"):
    return explicit_na(_v(x), _str1(label, "<Missing>"))


@r("sas_na", "tern::sas_na")
def sas_na_(x, empty=True, whitespaces=True):
    return sas_na(_v(x))


ONCO_RSP = {"CR": "Complete Response (CR)", "PR": "Partial Response (PR)", "SD": "Stable Disease (SD)",
            "NON CR/PD": "Non-CR or Non-PD (NON CR/PD)", "PD": "Progressive Disease (PD)",
            "NE": "Not Evaluable (NE)", "Missing": "Missing", "NE/Missing": "Missing or unevaluable"}


@r("d_onco_rsp_label", "tern::d_onco_rsp_label")
def d_onco_rsp_label(x):
    s = rv.strs(x)
    return rv.fct([ONCO_RSP.get(v, v) for v in s], [ONCO_RSP.get(v, v) for v in dict.fromkeys(s)])


# -- numeric / factor summaries ----------------------------------------------------------------------------
def summary_numeric(x: np.ndarray, conf_level=0.95):
    x = x[~np.isnan(x)]
    n = len(x)
    out = {"n": n}
    if n == 0:
        nan = float("nan")
        out.update(sum=nan, mean=nan, sd=nan, se=nan, mean_sd=(nan, nan), mean_se=(nan, nan), mean_ci=(nan, nan),
                   mean_sei=(nan, nan), mean_sdi=(nan, nan), mean_pval=nan, median=nan, mad=nan,
                   median_ci=(nan, nan), quantiles=(nan, nan), iqr=nan, range=(nan, nan), min=nan, max=nan,
                   median_range=(nan, nan, nan), cv=nan, geom_mean=nan, geom_mean_ci=(nan, nan), geom_cv=nan,
                   geom_sd=nan, geom_mean_sd=(nan, nan))
        return out
    mean = float(np.mean(x))
    sd = float(np.std(x, ddof=1)) if n > 1 else float("nan")
    se = sd / math.sqrt(n) if n > 1 else float("nan")
    t = float(sps.t.ppf(1 - (1 - conf_level) / 2, n - 1)) if n > 1 else float("nan")
    med = float(np.median(x))
    q1, q3 = (float(np.quantile(x, 0.25, method="averaged_inverted_cdf")) if False else _quantile_type2(x, 0.25),
              _quantile_type2(x, 0.75))
    mn, mx = float(np.min(x)), float(np.max(x))
    pos = x.copy()
    pos[pos <= 0] = np.nan
    if np.isnan(pos).any():
        gmean = gsd = gcv = float("nan")
        gci = (float("nan"), float("nan"))
    else:
        lx = np.log(pos)
        gmean = float(np.exp(np.mean(lx)))
        lsd = float(np.std(lx, ddof=1)) if n > 1 else float("nan")
        gsd = float(np.exp(lsd)) if n > 1 else float("nan")
        gcv = float(np.sqrt(np.exp(lsd ** 2) - 1) * 100) if n > 1 else float("nan")
        gci = (float(np.exp(np.mean(lx) - t * lsd / math.sqrt(n))), float(np.exp(np.mean(lx) + t * lsd / math.sqrt(n)))) if n > 1 else (float("nan"), float("nan"))
    pval = float(2 * (1 - sps.t.cdf(abs(mean / se), n - 1))) if n > 1 and se > 0 else float("nan")
    out.update(
        sum=float(np.sum(x)), mean=mean, sd=sd, se=se, mean_sd=(mean, sd), mean_se=(mean, se),
        mean_ci=(mean - t * se, mean + t * se) if n > 1 else (float("nan"), float("nan")),
        mean_sei=(mean - se, mean + se), mean_sdi=(mean - sd, mean + sd), mean_pval=pval,
        median=med, mad=float(np.median(np.abs(x - med))), median_ci=_median_ci(x, conf_level),
        quantiles=(q1, q3), iqr=q3 - q1, range=(mn, mx), min=mn, max=mx, median_range=(med, mn, mx),
        cv=sd / mean * 100 if mean != 0 else float("nan"), geom_mean=gmean, geom_mean_ci=gci, geom_cv=gcv,
        geom_sd=gsd, geom_mean_sd=(gmean, gsd),
    )
    return out


def _quantile_type2(x, p):
    """stats::quantile(type = 2) (tern's quantiles)."""
    xs = np.sort(x)
    n = len(xs)
    j = math.floor(n * p)
    g = n * p - j
    if g > 0:
        return float(xs[min(j, n - 1)])
    return float((xs[max(j - 1, 0)] + xs[min(j, n - 1)]) / 2)


def _median_ci(x, conf_level):
    n = len(x)
    xs = np.sort(x)
    k = int(sps.binom.ppf((1 - conf_level) / 2, n, 0.5))
    if k < 1 or n - k + 1 > n:
        return (float("nan"), float("nan"))
    return (float(xs[k - 1]), float(xs[n - k]))


def _num_array(x: V):
    return as_numeric(x).a.astype(float)


def _factor_of(x: V):
    if x.t == "fct":
        return x
    if x.t == "lgl":
        return x
    return rv.factor(x)


def _summary_rows(x: V, o: Opts, denom, c: rt.CellCtx, var_label=None):
    rows = []
    if x.t in ("int", "num"):
        s = summary_numeric(_num_array(x))
        for stat in o.stats:
            if stat in s:
                rows.append(o.row(stat, s[stat]))
        return rows
    if x.t == "lgl":
        xv = x.where(~x.na)
        n = len(xv)
        cnt = int(xv.a.sum())
        d = _denom(denom, n, c)
        for stat in o.stats:
            if stat == "n":
                rows.append(o.row("n", n))
            elif stat == "count":
                rows.append(o.row("count", cnt))
            elif stat == "count_fraction":
                rows.append(o.row("count_fraction", (cnt, cnt / d if d else 0.0), label="TRUE"))
        return rows
    f = _factor_of(x)
    vals = [v for v in f.to_list() if v is not None and v != "<Missing>"]
    levels = [l for l in f.levels if l != "<Missing>"]
    n = len(vals)
    d = _denom(denom, n, c)
    counts = {l: 0 for l in levels}
    for v in vals:
        counts[v] = counts.get(v, 0) + 1
    for stat in o.stats:
        if stat == "n":
            rows.append(o.row("n", n))
        elif stat in ("count_fraction", "count", "fraction", "count_fraction_fixed_dp"):
            for l in levels:
                cnt = counts[l]
                val = (cnt, cnt / d if d else 0.0) if stat != "count" else cnt
                rows.append(rt.RowOut(f"{stat}.{l}", val, o.fmt(stat), l, o.indent(stat)))
    return rows


def _denom(denom, n, c):
    if denom == "N_col":
        return c.N_col
    if denom == "N_row":
        return c.N_row
    return n


# -- analyze_vars ----------------------------------------------------------------------------------------
@r("analyze_vars", "tern::analyze_vars")
def analyze_vars(lyt, vars, var_labels=NULL, na_str=None, na_rm=True, nested=True, show_labels="default",
                 table_names=NULL, section_div=None, *dots, stats=NULL, stat_names=NULL, formats=NULL, labels=NULL,
                 indent_mods=NULL, compare_with_ref_group=False, denom="n", conf_level=0.95):
    vs = rv.strs(vars)
    vl = rv.named_strs(var_labels) if var_labels is not NULL else {}
    names = _names_for(vs, table_names)
    o = Opts(stats, ["n", "mean_sd", "median", "range", "count_fraction"], formats, labels, indent_mods)
    dn = _str1(denom, "n")
    out = _lyt(lyt)
    for k, (v, nm) in enumerate(zip(vs, names)):
        if vl:
            lab = vl.get(v) if v in vl else list(vl.values())[k] if k < len(vl) else None
        else:
            lab = None

        def af(c, v=v):
            x = c.df.col(v)
            return _summary_rows(x, o, dn, c)

        label = lab if lab is not None else None
        a = rt.Analysis(af, v, nm, label, _show(show_labels), len(vs))
        if label is None:
            a.label = _LabelFrom(v)
        out = out.analyze(a)
    return out


class _LabelFrom(str):
    """A variable's label, resolved at build time from the data (var_labels default)."""

    def __new__(cls, var):
        s = super().__new__(cls, var)
        s.var = var
        return s


@r("summarize_vars", "tern::summarize_vars")
def summarize_vars(*a, **k):
    return analyze_vars(*a, **k)


@r("summarize_colvars", "tern::summarize_colvars")
def summarize_colvars(lyt, na_str=None, *dots, stats=NULL, formats=NULL, labels=NULL, indent_mods=NULL):
    o = Opts(stats, ["n", "mean_sd", "median", "range", "count_fraction"], formats, labels, indent_mods)

    def af(c):
        x = c.df.col(c.col.multivar)
        return _summary_rows(x, o, "n", c)

    return _lyt(lyt).analyze(rt.Analysis(af, None, "colvars", "", "hidden", 1, colvars=True))


@r("analyze_vars_in_cols", "tern::analyze_vars_in_cols")
def analyze_vars_in_cols(lyt, vars, *dots, do_summarize_row_groups=False, split_col_vars=True, imp_rule=None,
                         avalcat_var="AVALCAT1", cache=False, row_labels=None, stats=NULL, labels=NULL,
                         formats=NULL, na_str=None, nested=True, conf_level=0.95):
    vs = rv.strs(vars)
    o = Opts(stats, ["n", "mean", "sd", "se", "cv", "geom_cv"], formats, labels, NULL)
    labs = [o.label(s) for s in o.stats]
    var = vs[0]
    cs = rt.ColSplit("multivar", vars=[var] * len(o.stats), varlabels=labs, stats=list(o.stats))
    out = _lyt(lyt).split_cols(cs, True)

    def af(c):
        x = _num_array(c.df.col(var))
        s = summary_numeric(x, _num1(conf_level, 0.95))
        stat = c.col.stat
        val = s.get(stat)
        if stat in o.formats:
            fmt = o.formats[stat]
        elif stat == "n":
            fmt = "xx."
        elif stat in ("cv", "geom_cv"):
            fmt = "xx.x"
        elif isinstance(val, tuple):
            fmt = "(" + ", ".join(["%s"] * len(val)) + ")"
            fmt = (lambda v: "(" + ", ".join(_pk_fmt(x) for x in v) + ")")
        else:
            fmt = _pk_fmt
        return [rt.RowOut("row", val, fmt, c.labelstr or var)]

    a = rt.Analysis(af, var, var, "", "hidden", 1, replaces_label=True)
    return out.analyze(a)


def _pk_fmt(v):
    """tern's "auto"-like PK format: 3 significant digits."""
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "NA"
    if v == 0:
        return "0"
    d = max(0, 2 - int(math.floor(math.log10(abs(v)))))
    return f"{v:.{d}f}"


@r("summarize_change", "tern::summarize_change")
def summarize_change(lyt, vars, variables, na_str=None, nested=True, *dots, show_labels="default",
                     table_names=NULL, section_div=None, stats=NULL, formats=NULL, labels=NULL, indent_mods=NULL):
    vs = rv.strs(vars)
    varis = variables.as_dict() if isinstance(variables, RList) else {}
    value = _str1(varis.get("value"))
    bflag = _str1(varis.get("baseline_flag"))
    o = Opts(stats, ["n", "mean_sd", "median", "range"], formats, labels, indent_mods)
    out = _lyt(lyt)
    for v, nm in zip(vs, _names_for(vs, table_names)):
        def af(c, v=v):
            fl = rv.as_logical(c.df.col(bflag))
            is_bl = bool(len(fl)) and bool(np.all(fl.a & ~fl.na))
            x = c.df.col(value if is_bl else v)
            return _summary_rows(x, o, "n", c)
        out = out.analyze(rt.Analysis(af, v, nm, _LabelFrom(v), _show(show_labels), len(vs)))
    return out


# -- patients / occurrences ----------------------------------------------------------------------------------
def _unique_ids(df: DF, var):
    x = as_character(df.col(var))
    return {x.a[i] for i in range(len(x)) if not x.na[i]}


@r("summarize_num_patients", "tern::summarize_num_patients")
def summarize_num_patients(lyt, var, required=NULL, count_by=NULL, unique_count_suffix=True, na_str=None,
                           nested=True, *dots, riskdiff=False, stats=NULL, formats=NULL, labels=NULL,
                           indent_mods=NULL):
    v = _str1(var)
    o = Opts(stats, ["unique", "nonunique", "unique_count"], formats, labels, indent_mods)
    suffix = _flag(unique_count_suffix, True)

    def cf(c):
        ids = _unique_ids(c.df, v)
        x = c.df.col(v)
        nonunique = int((~x.na).sum())
        rows = []
        for s in o.stats:
            if s == "unique":
                rows.append(o.row("unique", (len(ids), len(ids) / c.N_col if c.N_col else 0.0)))
            elif s == "nonunique":
                rows.append(o.row("nonunique", nonunique))
            elif s == "unique_count":
                lab = o.labels.get("unique_count", (c.labelstr + " (n)") if suffix else c.labelstr)
                rows.append(rt.RowOut("unique_count", len(ids), o.fmt("unique_count"), lab, o.indent("unique_count")))
        return rows

    return _lyt(lyt).summarize(rt.Content(cf, v, 0))


@r("analyze_num_patients", "tern::analyze_num_patients")
def analyze_num_patients(lyt, vars, required=NULL, count_by=NULL, unique_count_suffix=True, na_str=None,
                         nested=True, *dots, show_labels="hidden", riskdiff=False, stats=NULL, formats=NULL,
                         labels=NULL, indent_mods=NULL):
    v = rv.strs(vars)[0]
    o = Opts(stats, ["unique", "nonunique", "unique_count"], formats, labels, indent_mods)

    def af(c):
        ids = _unique_ids(c.df, v)
        x = c.df.col(v)
        out = []
        for s in o.stats:
            if s == "unique":
                out.append(o.row("unique", (len(ids), len(ids) / c.N_col if c.N_col else 0.0)))
            elif s == "nonunique":
                out.append(o.row("nonunique", int((~x.na).sum())))
            elif s == "unique_count":
                out.append(o.row("unique_count", len(ids)))
        return out

    return _lyt(lyt).analyze(rt.Analysis(af, v, v, v, _show(show_labels, "hidden")))


@r("count_patients_with_flags", "tern::count_patients_with_flags")
def count_patients_with_flags(lyt, var, flag_variables, flag_labels=NULL, var_labels=NULL, show_labels="hidden",
                              riskdiff=False, na_str=None, nested=True, *dots, table_names=NULL, section_div=None,
                              stats=NULL, formats=NULL, labels=NULL, indent_mods=NULL, denom="N_col"):
    v = _str1(var)
    fv = rv.strs(flag_variables)
    fl = rv.strs(flag_labels) if flag_labels is not NULL else None
    if fv and flag_variables.names if isinstance(flag_variables, V) else False:
        fl = fl or list(flag_variables.names)
    o = Opts(stats, ["count_fraction"], formats, labels, indent_mods)
    dn = _str1(denom, "N_col")
    vl = _str1(var_labels) if var_labels is not NULL else v
    tn = _str1(table_names) if table_names is not NULL else v

    def af(c):
        out = []
        for k, f in enumerate(fv):
            x = rv.as_logical(c.df.col(f))
            ids = as_character(c.df.col(v))
            hit = {ids.a[i] for i in range(len(ids)) if x.a[i] and not x.na[i] and not ids.na[i]}
            n = len(hit)
            d = c.N_col if dn == "N_col" else len(_unique_ids(c.df, v)) if dn == "n" else c.N_row
            lab = fl[k] if fl else _var_label(c.full_df, f)
            for s in o.stats:
                val = (n, n / d if d else 0.0) if s != "count" else n
                out.append(rt.RowOut(f"{f}", val, o.fmt(s, fmt_count_fraction_fixed_dp) if s == "count_fraction" else o.fmt(s), lab, o.indent(s)))
        return out

    return _lyt(lyt).analyze(rt.Analysis(af, v, tn, vl, _show(show_labels, "hidden")))


@r("count_occurrences", "tern::count_occurrences")
def count_occurrences(lyt, vars, id="USUBJID", drop=True, var_labels=NULL, show_labels="hidden", riskdiff=False,
                      na_str=None, nested=True, *dots, table_names=NULL, section_div=None, stats=NULL, formats=NULL,
                      labels=NULL, indent_mods=NULL, denom="N_col"):
    vs = rv.strs(vars)
    idv = _str1(id, "USUBJID")
    o = Opts(stats, ["count_fraction_fixed_dp"], formats, labels, indent_mods)
    vl = rv.strs(var_labels) if var_labels is not NULL else vs
    names = _names_for(vs, table_names)
    dr = _flag(drop, True)
    dn = _str1(denom, "N_col")
    out = _lyt(lyt)
    for v, lab, nm in zip(vs, vl, names):
        def af(c, v=v):
            x = c.df.col(v)
            xr = c.row_df.col(v)
            if x.t == "fct":
                levels = list(x.levels)
                if dr:
                    present = set(as_character(xr).where(~xr.na).to_list())
                    levels = [l for l in levels if l in present]
            else:
                levels = rv.levels_of(xr)
            xs = as_character(x)
            ids = as_character(c.df.col(idv))
            d = c.N_col if dn == "N_col" else len(_unique_ids(c.df, idv)) if dn == "n" else c.N_row
            rows = []
            for l in levels:
                hit = {ids.a[i] for i in range(len(xs)) if not xs.na[i] and xs.a[i] == l}
                n = len(hit)
                for s in o.stats:
                    if s in ("count_fraction", "count_fraction_fixed_dp"):
                        val = (n, n / d if d else 0.0)
                        f = o.formats.get(s, fmt_count_fraction_fixed_dp if s == "count_fraction_fixed_dp" else fmt_count_fraction)
                    elif s == "count":
                        val, f = n, o.fmt("count", "xx")
                    elif s == "fraction":
                        val, f = (n, d), o.fmt("fraction", fmt_fraction)
                    else:
                        continue
                    rows.append(rt.RowOut(f"{l}", val, f, l, o.indent(s)))
            return rows
        out = out.analyze(rt.Analysis(af, v, nm, lab, _show(show_labels, "hidden"), len(vs)))
    return out


def _grade_rows(c: rt.CellCtx, var, groups: dict, idv, o: Opts, remove_single=True, only_grade_groups=False):
    x = c.df.col(var)
    f = x if x.t == "fct" else rv.factor(x)
    levels = [l for l in f.levels]
    # each patient's highest grade (the last level) in the cell
    ids = as_character(c.df.col(idv))
    best = {}
    for i in range(len(f)):
        if f.na[i] or ids.na[i]:
            continue
        code = int(f.a[i])
        pid = ids.a[i]
        if pid not in best or code > best[pid]:
            best[pid] = code
    counts = {l: 0 for l in levels}
    for code in best.values():
        counts[levels[code]] += 1
    grp_counts = {g: sum(counts.get(l, 0) for l in members) for g, members in groups.items()}
    # order: each grade after the last group that holds it; grades in no group at the end
    last_grp = {}
    for g, members in groups.items():
        for l in members:
            last_grp[l] = g
    order = []
    for g, members in groups.items():
        order.append(("grp", g))
        if only_grade_groups:
            continue
        for l in levels:
            if last_grp.get(l) == g:
                if remove_single and len(members) == 1 and members[0] == l:
                    continue
                order.append(("lvl", l))
    if not only_grade_groups:
        for l in levels:
            if l not in last_grp:
                order.append(("lvl", l))
    d = c.N_col
    rows = []
    for kind, name in order:
        n = grp_counts[name] if kind == "grp" else counts.get(name, 0)
        if kind == "lvl" and name == "<Missing>" and n == 0:
            continue
        rows.append(rt.RowOut(name, (n, n / d if d else 0.0), o.fmt("count_fraction", fmt_count_fraction_fixed_dp), name,
                              o.indent("count_fraction")))
    return rows


def _grade_groups(grade_groups):
    if grade_groups is NULL or grade_groups is None:
        return {}
    return {n: rv.strs(v) for n, v in grade_groups.items()}


@r("count_occurrences_by_grade", "tern::count_occurrences_by_grade")
def count_occurrences_by_grade(lyt, var, id="USUBJID", grade_groups=NULL, remove_single=True, only_grade_groups=False,
                               var_labels=NULL, show_labels="default", riskdiff=False, na_str=None, nested=True, *dots,
                               table_names=NULL, section_div=None, stats=NULL, formats=NULL, labels=NULL,
                               indent_mods=NULL):
    v = _str1(var)
    gg = _grade_groups(grade_groups)
    o = Opts(stats, ["count_fraction"], formats, labels, indent_mods)
    idv = _str1(id, "USUBJID")

    def af(c):
        return _grade_rows(c, v, gg, idv, o, _flag(remove_single, True), _flag(only_grade_groups))

    return _lyt(lyt).analyze(rt.Analysis(af, v, _str1(table_names) if table_names is not NULL else v,
                                         _str1(var_labels) if var_labels is not NULL else v, _show(show_labels, "default")))


@r("summarize_occurrences_by_grade", "tern::summarize_occurrences_by_grade")
def summarize_occurrences_by_grade(lyt, var, id="USUBJID", grade_groups=NULL, remove_single=True,
                                   only_grade_groups=False, riskdiff=False, na_str=None, *dots, stats=NULL,
                                   formats=NULL, labels=NULL, indent_mods=NULL):
    v = _str1(var)
    gg = _grade_groups(grade_groups)
    o = Opts(stats, ["count_fraction"], formats, labels, indent_mods)
    idv = _str1(id, "USUBJID")

    def cf(c):
        return _grade_rows(c, v, gg, idv, o, _flag(remove_single, True), _flag(only_grade_groups))

    return _lyt(lyt).summarize(rt.Content(cf, v, 0))


# -- incidence rate ---------------------------------------------------------------------------------------------
@r("control_incidence_rate", "tern::control_incidence_rate")
def control_incidence_rate(conf_level=0.95, conf_type="normal", input_time_unit="year", num_pt_year=100):
    return RList([_num1(conf_level, .95), _str1(conf_type, "normal"), _str1(input_time_unit, "year"),
                  _num1(num_pt_year, 100)], ["conf_level", "conf_type", "input_time_unit", "num_pt_year"])


@r("estimate_incidence_rate", "tern::estimate_incidence_rate")
def estimate_incidence_rate(lyt, vars, n_events, id_var="USUBJID", control=NULL, na_str=None, nested=True, *dots,
                            summarize=False, label_fmt=None, show_labels="hidden", table_names=NULL, section_div=None,
                            stats=NULL, formats=NULL, labels=NULL, indent_mods=NULL):
    v = rv.strs(vars)[0]
    ne = _str1(n_events)
    ctl = control.as_dict() if isinstance(control, RList) else {}
    cl = _num1(ctl.get("conf_level"), 0.95)
    unit = _str1(ctl.get("input_time_unit"), "year")
    per = _num1(ctl.get("num_pt_year"), 100)
    ctype = _str1(ctl.get("conf_type"), "normal")
    o = Opts(stats, ["person_years", "n_events", "rate", "rate_ci"], formats, labels, indent_mods)
    f = {"day": 1 / 365.25, "week": 7 / 365.25, "month": 1 / 12, "year": 1.0}[unit]
    z = st.z_of(cl)
    per_lab = f"{int(per) if float(per).is_integer() else per}"

    def af(c):
        t = _num_array(c.df.col(v))
        e = _num_array(c.df.col(ne))
        py = float(np.nansum(t)) * f
        ev = float(np.nansum(e))
        rate = ev / py * per if py > 0 else float("nan")
        if ctype == "normal":
            se = math.sqrt(ev) / py * per if py > 0 else float("nan")
            ci = (rate - z * se, rate + z * se)
        elif ctype == "normal_log":
            se = 1 / math.sqrt(ev) if ev > 0 else float("nan")
            ci = (math.exp(math.log(rate) - z * se), math.exp(math.log(rate) + z * se)) if ev > 0 else (float("nan"),) * 2
        else:  # exact (Poisson)
            lo = sps.chi2.ppf((1 - cl) / 2, 2 * ev) / 2 if ev > 0 else 0.0
            hi = sps.chi2.ppf(1 - (1 - cl) / 2, 2 * ev + 2) / 2
            ci = (lo / py * per, hi / py * per)
        labs = {"person_years": "Total patient-years at risk", "n_events": "Number of adverse events observed",
                "rate": f"AE rate per {per_lab} patient-years", "rate_ci": f"{int(cl * 100)}% CI"}
        fm = {"person_years": "xx.x", "n_events": "xx", "rate": "xx.xx", "rate_ci": "(xx.xx, xx.xx)"}
        vals = {"person_years": py, "n_events": int(ev), "rate": rate, "rate_ci": ci}
        return [rt.RowOut(s, vals[s], o.formats.get(s, fm[s]), o.labels.get(s, labs[s]), o.indent(s)) for s in o.stats]

    return _lyt(lyt).analyze(rt.Analysis(af, v, _str1(table_names) if table_names is not NULL else v, v,
                                         _show(show_labels, "hidden")))


# -- abnormalities -----------------------------------------------------------------------------------------------
def _abn_dict(abnormal):
    if isinstance(abnormal, RList):
        return {n: rv.strs(v) for n, v in abnormal.items()}
    if isinstance(abnormal, V):
        return {n: [v] for n, v in zip(abnormal.names or rv.strs(abnormal), rv.strs(abnormal))}
    return {}


def _ids_where(df: DF, idv, mask):
    ids = as_character(df.col(idv))
    return {ids.a[i] for i in range(df.nrow) if mask[i] and not ids.na[i]}


@r("count_abnormal", "tern::count_abnormal")
def count_abnormal(lyt, var, abnormal=NULL, variables=NULL, exclude_base_abn=False, na_str=None, nested=True, *dots,
                   table_names=NULL, section_div=None, stats=NULL, formats=NULL, labels=NULL, indent_mods=NULL):
    v = _str1(var)
    ab = _abn_dict(abnormal)
    varis = variables.as_dict() if isinstance(variables, RList) else {}
    idv = _str1(varis.get("id"), "USUBJID")
    base = _str1(varis.get("baseline"), "BNRIND")
    excl = _flag(exclude_base_abn)
    o = Opts(stats, ["fraction"], formats, labels, indent_mods)

    def af(c):
        x = as_character(c.df.col(v))
        b = as_character(c.df.col(base)) if c.df.has(base) else None
        rows = []
        all_ids = _ids_where(c.df, idv, ~x.na)
        for name, codes in ab.items():
            hit = _ids_where(c.df, idv, np.array([(not x.na[i]) and x.a[i] in codes for i in range(len(x))], bool))
            denom_ids = all_ids
            if excl and b is not None:
                base_abn = _ids_where(c.df, idv, np.array([(not b.na[i]) and b.a[i] in codes for i in range(len(b))], bool))
                hit = hit - base_abn
                denom_ids = all_ids - base_abn
            rows.append(rt.RowOut(name, (len(hit), len(denom_ids)), o.fmt("fraction", fmt_fraction), name, o.indent("fraction")))
        return rows

    return _lyt(lyt).analyze(rt.Analysis(af, v, _str1(table_names) if table_names is not NULL else v, v, "hidden"))


@r("count_abnormal_by_baseline", "tern::count_abnormal_by_baseline")
def count_abnormal_by_baseline(lyt, var, abnormal, variables=NULL, na_str=None, nested=True, *dots, table_names=NULL,
                               section_div=None, stats=NULL, formats=NULL, labels=NULL, indent_mods=NULL):
    v = _str1(var)
    ab = _abn_dict(abnormal)
    varis = variables.as_dict() if isinstance(variables, RList) else {}
    idv = _str1(varis.get("id"), "USUBJID")
    base = _str1(varis.get("baseline"), "BNRIND")
    o = Opts(stats, ["fraction"], formats, labels, indent_mods)
    out = _lyt(lyt)
    for name, codes in ab.items():
        def af(c, name=name, codes=codes):
            x = as_character(c.df.col(v))
            b = as_character(c.df.col(base))
            base_abn = _ids_where(c.df, idv, np.array([(not b.na[i]) and b.a[i] in codes for i in range(len(b))], bool))
            base_any = _ids_where(c.df, idv, ~b.na)
            post = _ids_where(c.df, idv, np.array([(not x.na[i]) and x.a[i] in codes for i in range(len(x))], bool))
            not_abn = base_any - base_abn
            low = name.lower()
            return [
                rt.RowOut("not_abnormal", (len(post & not_abn), len(not_abn)), fmt_fraction, f"Not {low}", 0),
                rt.RowOut("abnormal", (len(post & base_abn), len(base_abn)), fmt_fraction, name, 0),
                rt.RowOut("total", (len(post & base_any), len(base_any)), fmt_fraction, "Total", 0),
            ]
        out = out.analyze(rt.Analysis(af, v, name, name, "visible", len(ab)))
    return out


@r("count_abnormal_by_marked", "tern::count_abnormal_by_marked")
def count_abnormal_by_marked(lyt, var, category=NULL, variables=NULL, na_str=None, nested=True, *dots,
                             table_names=NULL, section_div=None, stats=NULL, formats=NULL, labels=NULL,
                             indent_mods=NULL):
    v = _str1(var)
    varis = variables.as_dict() if isinstance(variables, RList) else {}
    idv = _str1(varis.get("id"), "USUBJID")
    cat = {"single": "SINGLE", "last_replicated": ["LAST", "REPLICATED"]}
    if isinstance(category, RList):
        cat = {n: rv.strs(x) for n, x in category.items()}
    o = Opts(stats, ["count_fraction"], formats, labels, indent_mods)

    def af(c):
        x = as_character(c.df.col(v))
        denom = len(_ids_where(c.df, idv, np.ones(c.df.nrow, bool)))
        single_c = cat.get("single", "SINGLE")
        single_c = [single_c] if isinstance(single_c, str) else single_c
        lr = cat.get("last_replicated", ["LAST", "REPLICATED"])
        lr_ids = _ids_where(c.df, idv, np.array([(not x.na[i]) and x.a[i] in lr for i in range(len(x))], bool))
        single_ids = _ids_where(c.df, idv, np.array([(not x.na[i]) and x.a[i] in single_c for i in range(len(x))], bool)) - lr_ids
        any_ids = lr_ids | single_ids
        f = o.fmt("count_fraction", fmt_count_fraction)
        return [
            rt.RowOut("single", (len(single_ids), len(single_ids) / denom if denom else 0.0), f, "Single, not last", 0),
            rt.RowOut("last_replicated", (len(lr_ids), len(lr_ids) / denom if denom else 0.0), f, "Last or replicated", 0),
            rt.RowOut("any_abnormal", (len(any_ids), len(any_ids) / denom if denom else 0.0), f, "Any Abnormality", 0),
        ]

    return _lyt(lyt).analyze(rt.Analysis(af, v, v, v, "hidden"))


@r("h_adlb_abnormal_by_worst_grade", "tern::h_adlb_abnormal_by_worst_grade")
def h_adlb_abnormal_by_worst_grade(adlb, atoxgr="ATOXGR", avisit="AVISIT", worst_flag_low=NULL, worst_flag_high=NULL):
    df = as_df(adlb)
    wl = _named(worst_flag_low) or {"WGRLOFL": rv.chr_(["Y"])}
    wh = _named(worst_flag_high) or {"WGRHIFL": rv.chr_(["Y"])}
    (lo_var, lo_val), = [(k, _str1(v)) for k, v in wl.items()]
    (hi_var, hi_val), = [(k, _str1(v)) for k, v in wh.items()]
    g = as_character(df.col(_str1(atoxgr, "ATOXGR")))
    vis = as_character(df.col(_str1(avisit, "AVISIT")))
    lo = as_character(df.col(lo_var))
    hi = as_character(df.col(hi_var))
    keep = []
    dirs = []
    anl = []
    for i in range(df.nrow):
        if vis.get(i) in ("SCREENING", "BASELINE"):
            continue
        is_lo = lo.get(i) == lo_val
        is_hi = hi.get(i) == hi_val
        if not (is_lo or is_hi):
            continue
        gr = g.get(i)
        if gr in ("-1", "-2", "-3", "-4") and is_lo:
            d = "LOW"
        elif gr == "0":
            d = "ZERO"
        elif gr in ("1", "2", "3", "4") and is_hi:
            d = "HIGH"
        else:
            d = "NONE"
        keep.append(i)
        dirs.append(d)
        anl.append(gr.lstrip("-") if gr is not None else None)
    out = df.take(keep)
    out = out.set("GRADE_DIR", rv.fct(dirs, ["LOW", "ZERO", "HIGH", "NONE"]))
    out = out.set("GRADE_ANL", rv.fct(anl, ["0", "1", "2", "3", "4"]))
    keepc = [c for c in ["STUDYID", "USUBJID", "ARM", "ARMCD", "ACTARM", "ACTARMCD", "SEX", "PARAM", "PARAMCD", "AVISIT",
                         "ATOXGR", "GRADE_DIR", "GRADE_ANL"] if out.has(c)]
    return DF({c: out.cols[c] for c in keepc}, out.nrow)


@r("count_abnormal_by_worst_grade", "tern::count_abnormal_by_worst_grade")
def count_abnormal_by_worst_grade(lyt, var, variables=NULL, na_str=None, nested=True, *dots, table_names=NULL,
                                  section_div=None, stats=NULL, formats=NULL, labels=NULL, indent_mods=NULL):
    v = _str1(var)
    varis = variables.as_dict() if isinstance(variables, RList) else {}
    idv = _str1(varis.get("id"), "USUBJID")
    param = _str1(varis.get("param"), "PARAM")
    o = Opts(stats, ["count_fraction"], formats, labels, indent_mods)

    def af(c):
        # the denominator: the patients with a result for the parameter (both directions), in the column
        pdf = c.parent_df(0) if c.parent_masks else c.df
        denom = len(_ids_where(pdf, idv, np.ones(pdf.nrow, bool)))
        x = as_character(c.df.col(v))
        ids = as_character(c.df.col(idv))
        worst = {}
        for i in range(len(x)):
            if x.na[i] or ids.na[i]:
                continue
            g = int(x.a[i])
            worst[ids.a[i]] = max(worst.get(ids.a[i], 0), g)
        rows = []
        f = o.fmt("count_fraction", fmt_count_fraction)
        for g in ["1", "2", "3", "4"]:
            n = sum(1 for w in worst.values() if w == int(g))
            rows.append(rt.RowOut(g, (n, n / denom if denom else 0.0), f, g, 0))
        n = sum(1 for w in worst.values() if w >= 1)
        rows.append(rt.RowOut("Any", (n, n / denom if denom else 0.0), f, "Any", 0))
        return rows

    return _lyt(lyt).analyze(rt.Analysis(af, v, v, v, "hidden"))


@r("h_adlb_worsen", "tern::h_adlb_worsen")
def h_adlb_worsen(adlb, worst_flag_low=NULL, worst_flag_high=NULL, direction_var=None):
    df = as_df(adlb)
    dv = as_character(df.col(_str1(direction_var)))
    parts = []
    wl = _named(worst_flag_low)
    wh = _named(worst_flag_high)
    if wl:
        (k, val), = [(k, _str1(v)) for k, v in wl.items()]
        f = as_character(df.col(k))
        idx = [i for i in range(df.nrow) if f.get(i) == val and dv.get(i) in ("B", "L")]
        sub = df.take(idx)
        parts.append(sub.set(_str1(direction_var), rv.chr_(["Low"] * len(idx))))
    if wh:
        (k, val), = [(k, _str1(v)) for k, v in wh.items()]
        f = as_character(df.col(k))
        idx = [i for i in range(df.nrow) if f.get(i) == val and dv.get(i) in ("B", "H")]
        sub = df.take(idx)
        parts.append(sub.set(_str1(direction_var), rv.chr_(["High"] * len(idx))))
    from .dplyr import bind_rows
    out = bind_rows(*parts)
    d = out.col(_str1(direction_var))
    out = out.set(_str1(direction_var), rv.fct(d.to_list(), ["Low", "High"]))
    return out


@r("count_abnormal_lab_worsen_by_baseline", "tern::count_abnormal_lab_worsen_by_baseline")
def count_abnormal_lab_worsen_by_baseline(lyt, var="ATOXGR", variables=NULL, na_str=None, nested=True, *dots,
                                          table_names=NULL, section_div=None, stats=NULL, formats=NULL, labels=NULL,
                                          indent_mods=NULL):
    v = _str1(var)
    varis = variables.as_dict() if isinstance(variables, RList) else {}
    idv = _str1(varis.get("id"), "USUBJID")
    bv = _str1(varis.get("baseline_var"), "BTOXGR")
    dv = _str1(varis.get("direction_var"), "GRADDR")

    def af(c):
        if not c.df.nrow:
            return [rt.RowOut(g, (0, 0), fmt_fraction, g, 0) for g in ["1", "2", "3", "4", "Any"]]
        direction = as_character(c.df.col(dv)).get(0)
        sign = -1 if direction == "Low" else 1
        a = as_character(c.df.col(v))
        b = as_character(c.df.col(bv))
        ids = as_character(c.df.col(idv))
        worst, base = {}, {}
        for i in range(c.df.nrow):
            pid = ids.get(i)
            ag = _grade_int(a.get(i)) * sign
            bg = _grade_int(b.get(i)) * sign
            worst[pid] = max(worst.get(pid, 0), max(ag, 0))
            base[pid] = max(base.get(pid, 0), max(bg, 0))
        rows = []
        for g in [1, 2, 3, 4]:
            den = [p for p in worst if base[p] < g]
            num = [p for p in den if worst[p] == g]
            rows.append(rt.RowOut(str(g), (len(num), len(den)), fmt_fraction, str(g), 0))
        den = [p for p in worst if base[p] < 4]
        num = [p for p in den if worst[p] > base[p]]
        rows.append(rt.RowOut("Any", (len(num), len(den)), fmt_fraction, "Any", 0))
        return rows

    return _lyt(lyt).analyze(rt.Analysis(af, v, v, v, "hidden"))


def _grade_int(s):
    try:
        return int(s)
    except (TypeError, ValueError):
        return 0


# -- response ------------------------------------------------------------------------------------------------------
def _rsp_array(df, v):
    x = rv.as_logical(df.col(v))
    return (x.a & ~x.na)


@r("estimate_proportion", "tern::estimate_proportion")
def estimate_proportion(lyt, vars, variables=NULL, method="waldcc", weights=None, max_iterations=50,
                        conf_level=0.95, show_labels="hidden", table_names=NULL, na_str=None, nested=True, *dots,
                        section_div=None, stats=NULL, formats=NULL, labels=NULL, indent_mods=NULL):
    v = rv.strs(vars)[0]
    m = _str1(method, "waldcc")
    cl = _num1(conf_level, 0.95)
    o = Opts(stats, ["n_prop", "prop_ci"], formats, labels, indent_mods)

    def af(c):
        x = _rsp_array(c.df, v)
        n = len(x)
        k = int(x.sum())
        lo, hi = st.prop_ci(k, n, m, cl)
        out = []
        for s in o.stats:
            if s == "n_prop":
                out.append(rt.RowOut("n_prop", (k, k / n if n else 0.0), o.formats.get(s, "xx (xx.x%)"),
                                     o.labels.get(s, "Responders"), o.indent(s)))
            elif s == "prop_ci":
                out.append(rt.RowOut("prop_ci", (lo * 100, hi * 100), o.formats.get(s, "(xx.x, xx.x)"),
                                     o.labels.get(s, f"{int(cl * 100)}% CI ({st.PROP_METHOD_LABEL[m]})"), o.indent(s)))
        return out

    return _lyt(lyt).analyze(rt.Analysis(af, v, _str1(table_names) if table_names is not NULL else v, v,
                                         _show(show_labels, "hidden")))


def _strata(df, names):
    if not names:
        return None
    parts = [as_character(df.col(s)) for s in names]
    return np.array(["|".join(p.a[i] if not p.na[i] else "NA" for p in parts) for i in range(df.nrow)], object)


def _strata_names(variables):
    if isinstance(variables, RList):
        return rv.strs(variables.get("strata", NULL))
    return []


@r("estimate_proportion_diff", "tern::estimate_proportion_diff")
def estimate_proportion_diff(lyt, vars, variables=NULL, conf_level=0.95, method="waldcc", weights_method="cmh",
                             var_labels=NULL, show_labels="hidden", table_names=NULL, na_str=None, nested=True, *dots,
                             section_div=None, stats=NULL, formats=NULL, labels=NULL, indent_mods=NULL):
    v = rv.strs(vars)[0]
    m = _str1(method, "waldcc")
    cl = _num1(conf_level, 0.95)
    strata = _strata_names(variables)
    o = Opts(stats, ["diff", "diff_ci"], formats, labels, indent_mods, 1 if False else 0)
    meth_lab = {"waldcc": "Wald, with correction", "wald": "Wald, without correction", "cmh": "CMH, without correction",
                "newcombe": "Newcombe, without correction", "newcombecc": "Newcombe, with correction",
                "ha": "Anderson-Hauck", "strat_newcombe": "Stratified Newcombe, without correction"}[m]

    def af(c):
        if c.in_ref_col or c.ref_df is None:
            return [rt.RowOut("diff", None, "xx.x", o.labels.get("diff", "Difference in Response rate (%)"), o.indent("diff")),
                    rt.RowOut("diff_ci", None, "(xx.x, xx.x)", o.labels.get("diff_ci", f"{int(cl * 100)}% CI ({meth_lab})"),
                              o.indent("diff_ci"))]
        x1 = _rsp_array(c.df, v)
        x2 = _rsp_array(c.ref_df, v)
        if m == "cmh":
            both = _concat_df(c.df, c.ref_df)
            grp = np.r_[np.ones(len(x1), bool), np.zeros(len(x2), bool)]
            d, lo, hi = st.prop_diff_cmh(np.r_[x1, x2], grp, _strata(both, strata), cl)
        else:
            d, lo, hi = st.prop_diff_wald(int(x1.sum()), len(x1), int(x2.sum()), len(x2), cl, m == "waldcc")
        return [rt.RowOut("diff", d * 100, o.formats.get("diff", "xx.x"), o.labels.get("diff", "Difference in Response rate (%)"),
                          o.indent("diff")),
                rt.RowOut("diff_ci", (lo * 100, hi * 100), o.formats.get("diff_ci", "(xx.x, xx.x)"),
                          o.labels.get("diff_ci", f"{int(cl * 100)}% CI ({meth_lab})"), o.indent("diff_ci"))]

    return _lyt(lyt).analyze(rt.Analysis(af, v, _str1(table_names) if table_names is not NULL else v,
                                         _str1(var_labels) if var_labels is not NULL else v, _show(show_labels, "hidden")))


def _concat_df(a: DF, b: DF) -> DF:
    from .dplyr import bind_rows
    return bind_rows(a, b)


@r("test_proportion_diff", "tern::test_proportion_diff")
def test_proportion_diff(lyt, vars, variables=NULL, method="chisq", var_labels=NULL, na_str=None, nested=True, *dots,
                         show_labels="hidden", table_names=NULL, section_div=None, stats=NULL, formats=NULL,
                         labels=NULL, indent_mods=NULL):
    v = rv.strs(vars)[0]
    m = _str1(method, "chisq")
    strata = _strata_names(variables)
    o = Opts(stats, ["pval"], formats, labels, indent_mods, 1)
    lab = {"chisq": "p-value (Chi-Squared Test)", "cmh": "p-value (Cochran-Mantel-Haenszel Test)",
           "fisher": "p-value (Fisher's Exact Test)", "schouten": "p-value (Chi-Squared Test with Schouten Correction)"}[m]

    def af(c):
        if c.in_ref_col or c.ref_df is None:
            return [rt.RowOut("pval", None, "x.xxxx | (<0.0001)", o.labels.get("pval", lab), o.indent("pval"))]
        x1 = _rsp_array(c.df, v)
        x2 = _rsp_array(c.ref_df, v)
        if m == "cmh":
            both = _concat_df(c.df, c.ref_df)
            grp = np.r_[np.ones(len(x1), bool), np.zeros(len(x2), bool)]
            p = st.cmh_test(np.r_[x1, x2], grp, _strata(both, strata))
        elif m == "fisher":
            p = float(sps.fisher_exact([[x1.sum(), len(x1) - x1.sum()], [x2.sum(), len(x2) - x2.sum()]])[1])
        else:
            p = st.chisq_2x2(int(x1.sum()), len(x1), int(x2.sum()), len(x2))
        return [rt.RowOut("pval", p, o.formats.get("pval", "x.xxxx | (<0.0001)"), o.labels.get("pval", lab), o.indent("pval"))]

    return _lyt(lyt).analyze(rt.Analysis(af, v, _str1(table_names) if table_names is not NULL else v,
                                         _str1(var_labels) if var_labels is not NULL else v, _show(show_labels, "hidden")))


@r("estimate_odds_ratio", "tern::estimate_odds_ratio")
def estimate_odds_ratio(lyt, vars, variables=NULL, conf_level=0.95, groups_list=NULL, method="exact", na_str=None,
                        nested=True, *dots, show_labels="hidden", table_names=NULL, var_labels=NULL, section_div=None,
                        stats=NULL, formats=NULL, labels=NULL, indent_mods=NULL):
    v = rv.strs(vars)[0]
    cl = _num1(conf_level, 0.95)
    strata = _strata_names(variables)
    o = Opts(stats, ["or_ci"], formats, labels, indent_mods)

    def af(c):
        lab = o.labels.get("or_ci", f"Odds Ratio ({int(cl * 100)}% CI)")
        if c.in_ref_col or c.ref_df is None:
            return [rt.RowOut("or_ci", None, "xx.xx (xx.xx - xx.xx)", lab, o.indent("or_ci"))]
        x1 = _rsp_array(c.df, v)
        x2 = _rsp_array(c.ref_df, v)
        grp = np.r_[np.ones(len(x1), bool), np.zeros(len(x2), bool)]
        rsp = np.r_[x1, x2]
        if strata:
            both = _concat_df(c.df, c.ref_df)
            orr, lo, hi = st.odds_ratio_clogit(rsp, grp, _strata(both, strata), cl)
        else:
            orr, lo, hi = st.odds_ratio_glm(rsp, grp, cl)
        return [rt.RowOut("or_ci", (orr, lo, hi), o.formats.get("or_ci", "xx.xx (xx.xx - xx.xx)"), lab, o.indent("or_ci"))]

    return _lyt(lyt).analyze(rt.Analysis(af, v, _str1(table_names) if table_names is not NULL else v, v,
                                         _show(show_labels, "hidden")))


@r("estimate_multinomial_response", "tern::estimate_multinomial_response")
def estimate_multinomial_response(lyt, var, conf_level=0.95, method="waldcc", na_str=None, nested=True, *dots,
                                  show_labels="hidden", table_names=NULL, section_div=None, stats=NULL, formats=NULL,
                                  labels=NULL, indent_mods=NULL):
    v = _str1(var)
    cl = _num1(conf_level, 0.95)
    m = _str1(method, "waldcc")
    out = _lyt(lyt)

    def make(level):
        def af(c):
            x = c.df.col(v)
            s = as_character(x)
            n = len(s)
            k = int(sum(1 for i in range(n) if not s.na[i] and s.a[i] == level))
            lo, hi = st.prop_ci(k, n, m, cl)
            return [rt.RowOut("n_prop", (k, k / n if n else 0.0), "xx (xx.x%)", ONCO_RSP.get(level, level), 0),
                    rt.RowOut("prop_ci", (lo * 100, hi * 100), "(xx.x, xx.x)",
                              f"{int(cl * 100)}% CI ({st.PROP_METHOD_LABEL[m]})", 1)]
        return af

    # the levels are known at build time from the data: one analysis that expands
    def af_all(c):
        x = c.full_df.col(v)
        levels = x.levels if x.t == "fct" else rv.levels_of(x)
        rows = []
        for l in levels:
            for r_ in make(l)(c):
                r_.name = f"{l}.{r_.name}"
                rows.append(r_)
        return rows

    return out.analyze(rt.Analysis(af_all, v, _str1(table_names) if table_names is not NULL else v, v,
                                   _show(show_labels, "hidden")))


# -- exposure --------------------------------------------------------------------------------------------------------
@r("analyze_patients_exposure_in_cols", "tern::analyze_patients_exposure_in_cols")
def analyze_patients_exposure_in_cols(lyt, var=None, ex_var="AVAL", id="USUBJID", add_total_level=False,
                                      custom_label=NULL, col_split=True, na_str=None, *dots, stats=NULL,
                                      labels=NULL, indent_mods=NULL):
    v = _str1(var) if var is not None else None
    exv = _str1(ex_var, "AVAL")
    idv = _str1(id, "USUBJID")
    o = Opts(stats, ["n_patients", "sum_exposure"], NULL, labels, indent_mods)
    labs = {"n_patients": "Patients", "sum_exposure": "Person time"}
    out = _lyt(lyt)
    if _flag(col_split, True):
        out = out.split_cols(rt.ColSplit("multivar", vars=[exv] * len(o.stats),
                                         varlabels=[o.labels.get(s, labs[s]) for s in o.stats], stats=list(o.stats)), True)
    total_label = _str1(custom_label) if custom_label is not NULL else "Total patients numbers/person time"

    def af(c):
        x = c.df.col(v)
        levels = x.levels if x.t == "fct" else rv.levels_of(x)
        xs = as_character(x)
        ids = as_character(c.df.col(idv))
        ex = _num_array(c.df.col(exv))
        rows = []
        items = [(l, np.array([(not xs.na[i]) and xs.a[i] == l for i in range(len(xs))], bool)) for l in levels]
        if _flag(add_total_level):
            items.append((total_label, np.ones(len(xs), bool)))
        for l, m in items:
            pts = {ids.a[i] for i in range(len(ids)) if m[i] and not ids.na[i]}
            if c.col.stat == "sum_exposure":
                val, f = float(np.nansum(ex[m])), "xx"
            else:
                val, f = (len(pts), len(pts) / c.N_col if c.N_col else 0.0), "xx (xx.x%)"
            rows.append(rt.RowOut(l, val, f, l, 0))
        return rows

    return out.analyze(rt.Analysis(af, v, v, v, "hidden"))


@r("stat_mean_ci", "tern::stat_mean_ci")
def stat_mean_ci(x, conf_level=0.95, na_rm=True, n_min=2, gg_helper=True, geom_mean=False):
    a = _num_array(_v(x))
    a = a[~np.isnan(a)]
    n = len(a)
    m = float(np.mean(a)) if n else float("nan")
    if n < 2:
        lo = hi = float("nan")
    else:
        se = float(np.std(a, ddof=1)) / math.sqrt(n)
        t = float(sps.t.ppf(1 - (1 - _num1(conf_level, .95)) / 2, n - 1))
        lo, hi = m - t * se, m + t * se
    if _flag(gg_helper, True):
        return DF({"y": rv.num([m]), "ymin": rv.num([lo]), "ymax": rv.num([hi])}, 1)
    return rv.num([m, lo, hi], ["mean", "mean_ci_lwr", "mean_ci_upr"])


@r("stat_median_ci", "tern::stat_median_ci")
def stat_median_ci(x, conf_level=0.95, na_rm=True, gg_helper=True):
    a = _num_array(_v(x))
    a = a[~np.isnan(a)]
    lo, hi = _median_ci(a, _num1(conf_level, .95)) if len(a) else (float("nan"), float("nan"))
    return DF({"y": rv.num([float(np.median(a)) if len(a) else None]), "ymin": rv.num([lo]), "ymax": rv.num([hi])}, 1)


FORMAT_FUNCS = {"format_count_fraction": fmt_count_fraction, "format_count_fraction_fixed_dp": fmt_count_fraction_fixed_dp,
                "format_fraction": fmt_fraction}


for _nm, _f in list(FORMAT_FUNCS.items()):
    r(_nm, f"tern::{_nm}")(lambda x, _f=_f: rv.chr_([_f(rv.py(x))]))
