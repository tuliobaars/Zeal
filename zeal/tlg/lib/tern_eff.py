# SPDX-License-Identifier: MIT
"""tern's efficacy analyses: time to event (surv_time, coxph_pairwise,
surv_timepoint, summarize_coxreg), ANCOVA, Poisson rates, logistic
regression, subgroup tables and the forest and Kaplan-Meier graphs."""
from __future__ import annotations

import math

import numpy as np
from scipy import stats as sps

from .. import plots as P
from .. import rtables as rt
from .. import stats as st
from .. import vec as rv
from ..formats import format_value
from ..frame import DF, as_df
from ..rfun import MISSING_ARG, r
from ..vec import NULL, RError, RList, V, as_character, as_numeric
from .base import _flag, _num1, _str1, _v
from .rtables_fns import _lyt
from .tern import Opts, _named, _show, _strata, _var_label

PVAL = "x.xxxx | (<0.0001)"


def _ctl(control, defaults):
    out = dict(defaults)
    if isinstance(control, RList):
        for k, v in control.items():
            out[k] = rv.py(v) if isinstance(v, V) else v
    return out


@r("control_coxph", "tern::control_coxph")
def control_coxph(pval_method="log-rank", ties="efron", conf_level=0.95):
    return RList([_str1(pval_method), _str1(ties), _num1(conf_level)], ["pval_method", "ties", "conf_level"])


@r("control_surv_time", "tern::control_surv_time")
def control_surv_time(conf_level=0.95, conf_type="plain", quantiles=None):
    q = rv.as_numeric(_v(quantiles)).a.tolist() if quantiles is not None else [0.25, 0.75]
    return RList([_num1(conf_level), _str1(conf_type), q], ["conf_level", "conf_type", "quantiles"])


@r("control_surv_timepoint", "tern::control_surv_timepoint")
def control_surv_timepoint(conf_level=0.95, conf_type="plain"):
    return RList([_num1(conf_level), _str1(conf_type)], ["conf_level", "conf_type"])


@r("control_coxreg", "tern::control_coxreg")
def control_coxreg(pval_method="wald", ties="exact", conf_level=0.95, interaction=False):
    return RList([_str1(pval_method), _str1(ties), _num1(conf_level), _flag(interaction)],
                 ["pval_method", "ties", "conf_level", "interaction"])


def _tte(df: DF, v, is_event):
    t = as_numeric(df.col(v)).a.astype(float)
    e = rv.as_logical(df.col(is_event))
    ev = (e.a & ~e.na).astype(bool)
    ok = ~np.isnan(t)
    return t[ok], ev[ok]


# -- surv_time --------------------------------------------------------------------------------
@r("surv_time", "tern::surv_time")
def surv_time(lyt, vars, is_event, control=NULL, ref_group_coxph=None, ref_group_km=None, var_labels="Time to Event",
              show_labels="visible", table_names=NULL, na_str=None, nested=True, *dots, section_div=None, stats=NULL,
              formats=NULL, labels=NULL, indent_mods=NULL):
    v = rv.strs(vars)[0]
    ev = _str1(is_event)
    ctl = _ctl(control, {"conf_level": 0.95, "conf_type": "plain", "quantiles": [0.25, 0.75]})
    cl = ctl["conf_level"]
    o = Opts(stats, ["median", "median_ci", "quantiles", "range"], formats, labels, indent_mods)
    q = ctl["quantiles"] if isinstance(ctl["quantiles"], list) else [0.25, 0.75]

    def af(c):
        t, e = _tte(c.df, v, ev)
        k = st.km(t, e, cl, ctl["conf_type"])
        med, lo, hi = st.km_quantile(k, 0.5)
        q1 = st.km_quantile(k, q[0])[0]
        q3 = st.km_quantile(k, q[1])[0]
        rows = []
        vals = {"median": (med, "xx.x", "Median"), "median_ci": ((lo, hi), "(xx.x, xx.x)", f"{int(cl * 100)}% CI"),
                "quantiles": ((q1, q3), "xx.x, xx.x", f"{int(q[0] * 100)}% and {int(q[1] * 100)}%-ile"),
                "range": ((float(t.min()), float(t.max())) if len(t) else (float("nan"), float("nan")), "xx.x to xx.x", "Range"),
                "range_censor": (_rng(t[~e]), "xx.x to xx.x", "Range (censored)"),
                "range_event": (_rng(t[e]), "xx.x to xx.x", "Range (event)")}
        for s in o.stats:
            val, fmt, lab = vals[s]
            rows.append(rt.RowOut(s, val, o.formats.get(s, fmt), o.labels.get(s, lab), o.indent(s)))
        return rows

    return _lyt(lyt).analyze(rt.Analysis(af, v, _str1(table_names) if table_names is not NULL else v,
                                         _str1(var_labels), _show(show_labels, "visible")))


def _rng(x):
    return (float(x.min()), float(x.max())) if len(x) else (float("nan"), float("nan"))


# -- coxph_pairwise --------------------------------------------------------------------------------
def _pair(c: rt.CellCtx, v, ev, strata):
    """The column's and the reference's rows: time, event, group (1: column), strata."""
    t1, e1 = _tte(c.df, v, ev)
    t0, e0 = _tte(c.ref_df, v, ev)
    t = np.r_[t1, t0]
    e = np.r_[e1, e0]
    g = np.r_[np.ones(len(t1)), np.zeros(len(t0))]
    s = None
    if strata:
        s = np.r_[_strata(c.df, strata), _strata(c.ref_df, strata)]
    return t, e, g, s


@r("coxph_pairwise", "tern::coxph_pairwise")
def coxph_pairwise(lyt, vars, is_event, strata=NULL, control=NULL, na_str=None, nested=True, *dots, var_labels="CoxPH",
                   show_labels="visible", table_names=NULL, section_div=None, stats=NULL, formats=NULL, labels=NULL,
                   indent_mods=NULL):
    v = rv.strs(vars)[0]
    ev = _str1(is_event)
    sv = rv.strs(strata) if strata is not NULL else []
    ctl = _ctl(control, {"pval_method": "log-rank", "ties": "efron", "conf_level": 0.95})
    cl = ctl["conf_level"]
    o = Opts(stats, ["pvalue", "hr", "hr_ci"], formats, labels, indent_mods)
    pm = ctl["pval_method"]
    labs = {"pvalue": f"p-value ({pm})", "hr": "Hazard Ratio", "hr_ci": f"{int(cl * 100)}% CI", "n_tot": "Total n",
            "n_tot_events": "Total events"}
    fm = {"pvalue": PVAL, "hr": "xx.xx", "hr_ci": "(xx.xx, xx.xx)", "n_tot": "xx", "n_tot_events": "xx"}

    def af(c):
        if c.in_ref_col or c.ref_df is None:
            return [rt.RowOut(s, None, o.formats.get(s, fm[s]), o.labels.get(s, labs[s]), o.indent(s)) for s in o.stats]
        t, e, g, s = _pair(c, v, ev, sv)
        res, fit = st.coxph(t, e, g, s, ctl["ties"], cl)
        if pm == "log-rank":
            p = st.logrank(t, e, g, s)[1]
        elif pm == "wald":
            p = res[0]["pval"]
        else:  # likelihood
            p = st.cox_lrt_p(t, e, g[:, None], None, s, ctl["ties"])
        vals = {"pvalue": p, "hr": res[0]["hr"], "hr_ci": (res[0]["lcl"], res[0]["ucl"]), "n_tot": len(t),
                "n_tot_events": int(e.sum())}
        return [rt.RowOut(s_, vals[s_], o.formats.get(s_, fm[s_]), o.labels.get(s_, labs[s_]), o.indent(s_)) for s_ in o.stats]

    return _lyt(lyt).analyze(rt.Analysis(af, v, _str1(table_names) if table_names is not NULL else v,
                                         _str1(var_labels), _show(show_labels, "visible")))


# -- surv_timepoint -----------------------------------------------------------------------------------
@r("surv_timepoint", "tern::surv_timepoint")
def surv_timepoint(lyt, vars, time_point, is_event, control=NULL, method="both", na_str=None, nested=True, *dots,
                   table_names_suffix="", var_labels="Time", show_labels="visible", section_div=None, stats=NULL,
                   formats=NULL, labels=NULL, indent_mods=NULL):
    v = rv.strs(vars)[0]
    ev = _str1(is_event)
    tps = as_numeric(_v(time_point)).a.tolist()
    ctl = _ctl(control, {"conf_level": 0.95, "conf_type": "plain"})
    cl = ctl["conf_level"]
    meth = _str1(method, "both")
    vl = _str1(var_labels, "Time")
    out = _lyt(lyt)
    for tp in tps:
        tp_lab = f"{rv.fmt_num(tp)} {vl}"
        if meth in ("surv", "both"):
            def af(c, tp=tp):
                t, e = _tte(c.df, v, ev)
                k = st.km(t, e, cl, ctl["conf_type"])
                s_, se, nr, lo, hi = st.km_at(k, tp)
                return [rt.RowOut("pt_at_risk", nr, "xx", "Patients remaining at risk", 0),
                        rt.RowOut("event_free_rate", s_ * 100, "xx.xx", "Event Free Rate (%)", 0),
                        rt.RowOut("rate_se", se * 100, "xx.xx", "Standard Error of Event Free Rate", 0),
                        rt.RowOut("rate_ci", (lo * 100, hi * 100), "(xx.xx, xx.xx)", f"{int(cl * 100)}% CI", 0)]
            out = out.analyze(rt.Analysis(_select(af, o_stats(stats, ["pt_at_risk", "event_free_rate", "rate_ci"])), v,
                                          f"surv_{rv.fmt_num(tp)}", tp_lab, "visible"))
        if meth in ("surv_diff", "both"):
            def af2(c, tp=tp):
                if c.in_ref_col or c.ref_df is None:
                    return [rt.RowOut("rate_diff", None, "xx.xx", "Difference in Event Free Rate", 0),
                            rt.RowOut("rate_diff_ci", None, "(xx.xx, xx.xx)", f"{int(cl * 100)}% CI", 1),
                            rt.RowOut("ztest_pval", None, PVAL, "p-value (Z-test)", 1)]
                t1, e1 = _tte(c.df, v, ev)
                t0, e0 = _tte(c.ref_df, v, ev)
                s1, se1, *_ = st.km_at(st.km(t1, e1, cl), tp)
                s0, se0, *_ = st.km_at(st.km(t0, e0, cl), tp)
                d = (s1 - s0) * 100
                se = math.sqrt(se1 ** 2 + se0 ** 2) * 100
                z = st.z_of(cl)
                p = 2 * (1 - sps.norm.cdf(abs(d / se))) if se > 0 else float("nan")
                return [rt.RowOut("rate_diff", d, "xx.xx", "Difference in Event Free Rate", 0),
                        rt.RowOut("rate_diff_ci", (d - z * se, d + z * se), "(xx.xx, xx.xx)", f"{int(cl * 100)}% CI", 1),
                        rt.RowOut("ztest_pval", p, PVAL, "p-value (Z-test)", 1)]
            out = out.analyze(rt.Analysis(af2, v, f"surv_diff_{rv.fmt_num(tp)}", tp_lab, "hidden", indent_mod=1))
    return out


def o_stats(stats, default):
    return rv.strs(stats) if stats is not NULL and stats is not None else default


def _select(af, keep):
    def f(c):
        return [r_ for r_ in af(c) if r_.name in keep]
    return f


# -- summarize_coxreg ------------------------------------------------------------------------------------
def _design(df: DF, terms, ref_levels=None):
    """The model matrix columns for terms (numeric as is, factors as treatment dummies)."""
    cols, names, info = [], [], []
    for tname in terms:
        x = df.col(tname)
        if x.t in ("num", "int", "lgl"):
            cols.append(as_numeric(x).a.astype(float))
            names.append(tname)
            info.append((tname, None, None))
        else:
            f = x if x.t == "fct" else rv.factor(x)
            lv = [l for l in f.levels if (as_character(f).a == l).any()]
            ref = (ref_levels or {}).get(tname, lv[0])
            s = as_character(f)
            for l in lv:
                if l == ref:
                    continue
                cols.append(np.array([(not s.na[i]) and s.a[i] == l for i in range(len(s))], float))
                names.append(f"{tname}{l}")
                info.append((tname, l, ref))
    X = np.column_stack(cols) if cols else np.zeros((df.nrow, 0))
    return X, names, info


@r("summarize_coxreg", "tern::summarize_coxreg")
def summarize_coxreg(lyt, variables, control=NULL, at=NULL, multivar=False, common_var="STUDYID", *dots,
                     stats=NULL, formats=NULL, varlabels=NULL, pval_method="wald", na_str=None, section_div=None):
    vd = {k: rv.strs(v) if isinstance(v, V) else v for k, v in variables.items()}
    tv, evv, arm = vd["time"][0], vd["event"][0], vd["arm"][0]
    covs = vd.get("covariates", [])
    ctl = _ctl(control, {"pval_method": "wald", "ties": "exact", "conf_level": 0.95})
    cl = ctl["conf_level"]
    mv = _flag(multivar)

    def build(df: DF):
        t = as_numeric(df.col(tv)).a.astype(float)
        e = as_numeric(df.col(evv)).a.astype(float)
        armf = df.col(arm)
        levels = armf.levels if armf.t == "fct" else rv.levels_of(armf)
        ref = levels[0]
        rows = []
        n = df.nrow
        if not mv:
            X, names, info = _design(df, [arm])
            res, _ = st.coxph(t, e, X, None, "efron", cl)
            rows.append(("Treatment:", 0, None))
            for (term, lvl, rf), rr in zip(info, res):
                rows.append((f"{lvl} vs control ({rf})", 1, {"n": n, "hr": rr["hr"], "ci": (rr["lcl"], rr["ucl"]), "pval": rr["pval"]}))
            rows.append(("Covariate:", 0, None))
            for cv in covs:
                X, names, info = _design(df, [arm, cv])
                res, _ = st.coxph(t, e, X, None, "efron", cl)
                rr = res[0]
                rows.append((_var_label(df, cv), 1, {"n": n, "hr": rr["hr"], "ci": (rr["lcl"], rr["ucl"]), "pval": rr["pval"]}))
            return rows, ["n", "hr", "ci", "pval"]
        X, names, info = _design(df, [arm] + list(covs))
        res, fit = st.coxph(t, e, X, None, "efron", cl)
        rows.append(("Treatment:", 0, None))
        groups = [(arm, "Treatment")] + [(cv, "Covariate") for cv in covs]
        shown_cov = False
        for term, section in groups:
            idx = [k for k, inf in enumerate(info) if inf[0] == term]
            if section == "Covariate" and not shown_cov:
                rows.append(("Covariate:", 0, None))
                shown_cov = True
            lab = _var_label(df, term)
            if len(idx) == 1 and info[idx[0]][1] is None:
                rr = res[idx[0]]
                rows.append((lab, 1, {"hr": rr["hr"], "ci": (rr["lcl"], rr["ucl"]), "pval": rr["pval"]}))
                continue
            # overall p-value of the factor (Wald)
            b = np.asarray(fit.params)[idx]
            V_ = np.asarray(fit.cov_params())[np.ix_(idx, idx)]
            chi = float(b @ np.linalg.solve(V_, b))
            p_all = float(1 - sps.chi2.cdf(chi, len(idx)))
            rows.append((f"{lab} (reference = {info[idx[0]][2]})", 1, {"pval": p_all}))
            for k in idx:
                rr = res[k]
                rows.append((info[k][1], 2, {"hr": rr["hr"], "ci": (rr["lcl"], rr["ucl"]), "pval": rr["pval"]}))
        return rows, ["hr", "ci", "pval"]

    return _StaticLayout(lyt, build, {"n": ("n", "xx"), "hr": ("Hazard Ratio", "xx.xx"),
                                      "ci": (f"{int(cl * 100)}% CI", "(xx.xx, xx.xx)"), "pval": ("p-value", PVAL)})


class _StaticLayout:
    """A layout whose table is made directly from the data (tern's model
    tables: one column per statistic, rows from the fitted model)."""

    r_class = ("PreDataTableLayouts",)

    def __init__(self, lyt, build, stat_cols, title=""):
        base = _lyt(lyt)
        self.base = base
        self.build = build
        self.stat_cols = stat_cols
        self.topleft = list(base.topleft)

    def make(self, df: DF, alt=None) -> rt.Table:
        rows, stats = self.build(df)
        cols = [rt.ColLeaf([], np.ones(1, bool), None, labels=[self.stat_cols[s][0]]) for s in stats]
        root = rt.TableNode("root", "")
        for label, indent, vals in rows:
            if vals is None:
                node = rt.DataRow(label, label, [None] * len(stats), [None] * len(stats), indent)
            else:
                node = rt.DataRow(label, label, [vals.get(s) for s in stats], [self.stat_cols[s][1] for s in stats], indent)
            root.children.append(node)
        return rt.Table(root, cols, [], False, topleft=self.topleft)


# -- ANCOVA ------------------------------------------------------------------------------------------------
def ancova(df: DF, y, arm, covariates, conf_level=0.95):
    """lm(y ~ arm + covariates) and emmeans-style LS means per arm level:
    {level: (n, lsmean, se)}, {level: (diff, lcl, ucl, p)} vs the first level."""
    keep = ~np.isnan(as_numeric(df.col(y)).a.astype(float))
    for cv in covariates:
        for part in cv.split("*"):
            c = df.col(part.strip())
            keep &= ~c.na
            if c.t == "num":
                keep &= ~np.isnan(c.a)
    d = df.where(keep)
    yv = as_numeric(d.col(y)).a.astype(float)
    af = d.col(arm)
    levels = [l for l in (af.levels if af.t == "fct" else rv.levels_of(af))]
    present = [l for l in levels if (as_character(af).a == l).any()]
    s = as_character(af)
    A = np.column_stack([np.array([s.a[i] == l for i in range(len(s))], float) for l in present])  # cell means coding
    cols = [A]
    names = [f"arm:{l}" for l in present]
    means = {}
    terms = []  # (kind, name, values for lsmeans)
    for cv in covariates:
        if "*" in cv:
            a_, b_ = [p.strip() for p in cv.split("*")]
            other = b_ if a_ == arm else a_
            xv = as_numeric(d.col(other)).a.astype(float)
            for k, l in enumerate(present[1:], start=1):
                cols.append((A[:, k] * xv)[:, None])
                names.append(f"{l}:{other}")
                terms.append(("inter", other, l))
            continue
        c = d.col(cv)
        if c.t in ("num", "int"):
            xv = as_numeric(c).a.astype(float)
            cols.append(xv[:, None])
            names.append(cv)
            means[cv] = float(np.mean(xv))
            terms.append(("num", cv, None))
        else:
            f = c if c.t == "fct" else rv.factor(c)
            lv = [l for l in f.levels if (as_character(f).a == l).any()]
            fs = as_character(f)
            D = np.column_stack([np.array([fs.a[i] == l for i in range(len(fs))], float) for l in lv[1:]]) if len(lv) > 1 else np.zeros((d.nrow, 0))
            cols.append(D)
            names.extend([f"{cv}{l}" for l in lv[1:]])
            terms.append(("fct", cv, len(lv)))
    X = np.column_stack(cols)
    fit = st.ols(X, yv)
    # the LS mean of a level: its cell coefficient + covariates at the mean (numeric) or averaged (factors, equal weights)
    L = {}
    for k, l in enumerate(present):
        row = np.zeros(X.shape[1])
        row[k] = 1.0
        pos = len(present)
        for kind, nm, extra in terms:
            if kind == "num":
                row[pos] = means[nm]
                pos += 1
            elif kind == "fct":
                nl = extra
                row[pos:pos + nl - 1] = 1.0 / nl
                pos += nl - 1
            else:  # interaction arm:level x numeric (the mean of the numeric)
                xm = float(np.mean(as_numeric(d.col(nm)).a.astype(float)))
                if extra == l:
                    row[pos] = xm
                pos += 1
        L[l] = row
    out = {}
    t = float(sps.t.ppf(1 - (1 - conf_level) / 2, fit.df_resid))
    for l in present:
        est = float(L[l] @ fit.coef)
        se = float(math.sqrt(L[l] @ fit.vcov @ L[l]))
        out[l] = (int((as_character(af).a == l).sum()), est, se)
    diffs = {}
    ref = present[0]
    for l in present[1:]:
        c_ = L[l] - L[ref]
        dd = float(c_ @ fit.coef)
        se = float(math.sqrt(c_ @ fit.vcov @ c_))
        p = float(2 * (1 - sps.t.cdf(abs(dd / se), fit.df_resid)))
        diffs[l] = (dd, dd - t * se, dd + t * se, p)
    return out, diffs, ref


@r("summarize_ancova", "tern::summarize_ancova")
def summarize_ancova(lyt, vars, variables, conf_level=0.95, interaction_y=False, interaction_item=NULL, var_labels=NULL,
                     na_str=None, nested=True, *dots, show_labels="visible", table_names=NULL, section_div=None,
                     stats=NULL, formats=NULL, labels=NULL, indent_mods=NULL):
    v = rv.strs(vars)[0]
    vd = variables.as_dict()
    arm = _str1(vd["arm"])
    covs = rv.strs(vd.get("covariates", NULL)) if vd.get("covariates") not in (None, NULL) else []
    cl = _num1(conf_level, 0.95)
    o = Opts(stats, ["n", "lsmean", "lsmean_diff", "lsmean_diff_ci", "pval"], formats, labels, indent_mods)
    labs = {"n": "n", "lsmean": "Adjusted Mean", "lsmean_diff": "Difference in Adjusted Means",
            "lsmean_diff_ci": f"{int(cl * 100)}% CI", "pval": "p-value"}
    fm = {"n": "xx", "lsmean": "xx.xx", "lsmean_diff": "xx.xx", "lsmean_diff_ci": "(xx.xx, xx.xx)", "pval": PVAL}
    ind = {"lsmean_diff_ci": 1, "pval": 1}

    def af(c):
        res, diffs, ref = ancova(c.row_df, v, arm, covs, cl)
        level = c.col.path[-1][1] if c.col.path else None
        n, est, se = res.get(level, (0, float("nan"), float("nan")))
        d = diffs.get(level)
        vals = {"n": n, "lsmean": est, "lsmean_diff": d[0] if d else None,
                "lsmean_diff_ci": (d[1], d[2]) if d else None, "pval": d[3] if d else None}
        return [rt.RowOut(s, vals[s], o.formats.get(s, fm[s]), o.labels.get(s, labs[s]),
                          o.indents.get(s, ind.get(s, 0) + o.indent_all)) for s in o.stats]

    return _lyt(lyt).analyze(rt.Analysis(af, v, _str1(table_names) if table_names is not NULL else v,
                                         _str1(var_labels) if var_labels is not NULL else v, _show(show_labels, "visible")))


# -- Poisson rates -----------------------------------------------------------------------------------------
@r("summarize_glm_count", "tern::summarize_glm_count")
def summarize_glm_count(lyt, vars, variables, distribution="poisson", conf_level=0.95, rate_mean_method="emmeans",
                        weights=NULL, scale=1, var_labels=NULL, na_str=None, nested=True, *dots, show_labels="visible",
                        table_names=NULL, section_div=None, stats=NULL, formats=NULL, labels=NULL, indent_mods=NULL):
    v = rv.strs(vars)[0]
    vd = variables.as_dict()
    arm = _str1(vd["arm"])
    off = _str1(vd.get("offset")) if vd.get("offset") not in (None, NULL) else None
    covs = rv.strs(vd.get("covariates", NULL)) if vd.get("covariates") not in (None, NULL) else []
    cl = _num1(conf_level, 0.95)
    z = st.z_of(cl)
    o = Opts(stats, ["n", "rate", "rate_ci", "rate_ratio", "rate_ratio_ci", "pval"], formats, labels, indent_mods)
    labs = {"n": "n", "rate": "Adjusted Rate", "rate_se": "Standard Error", "rate_ci": f"{int(cl * 100)}% CI",
            "rate_ratio": "Adjusted Rate Ratio", "rate_ratio_ci": f"{int(cl * 100)}% CI", "pval": "p-value"}
    fm = {"n": "xx", "rate": "xx.xxxx", "rate_se": "xx.xxxx", "rate_ci": "(xx.xxxx, xx.xxxx)", "rate_ratio": "xx.xxxx",
          "rate_ratio_ci": "(xx.xxxx, xx.xxxx)", "pval": PVAL}

    def af(c):
        d = c.row_df
        y = as_numeric(d.col(v)).a.astype(float)
        X, names, info = _design(d, [arm] + covs)
        X = np.column_stack([np.ones(d.nrow), X])
        offset = as_numeric(d.col(off)).a.astype(float) if off else None
        fit = st.poisson_glm(X, y, offset)
        beta = np.asarray(fit.params)
        V_ = np.asarray(fit.cov_params())
        armf = d.col(arm)
        levels = [l for l in (armf.levels if armf.t == "fct" else rv.levels_of(armf)) if (as_character(armf).a == l).any()]
        level = c.col.path[-1][1] if c.col.path else levels[0]
        Lrow = np.zeros(len(beta))
        Lrow[0] = 1.0
        # covariates at their means (numeric) / averaged dummies
        for k, (term, lvl, ref) in enumerate(info, start=1):
            if term == arm:
                Lrow[k] = 1.0 if lvl == level else 0.0
            else:
                Lrow[k] = float(np.mean(X[:, k]))
        lp = float(Lrow @ beta)
        se = float(math.sqrt(Lrow @ V_ @ Lrow))
        rate = math.exp(lp)
        vals = {"n": c.df.nrow, "rate": rate, "rate_se": rate * se, "rate_ci": (math.exp(lp - z * se), math.exp(lp + z * se)),
                "rate_ratio": None, "rate_ratio_ci": None, "pval": None}
        if not c.in_ref_col and level != levels[0]:
            k = next(i for i, inf in enumerate(info, start=1) if inf[0] == arm and inf[1] == level)
            b, s_ = beta[k], math.sqrt(V_[k, k])
            vals.update(rate_ratio=math.exp(b), rate_ratio_ci=(math.exp(b - z * s_), math.exp(b + z * s_)),
                        pval=float(2 * (1 - sps.norm.cdf(abs(b / s_)))))
        return [rt.RowOut(s, vals[s], o.formats.get(s, fm[s]), o.labels.get(s, labs[s]), o.indent(s)) for s in o.stats]

    return _lyt(lyt).analyze(rt.Analysis(af, v, _str1(table_names) if table_names is not NULL else v,
                                         _str1(var_labels) if var_labels is not NULL else v, _show(show_labels, "visible")))


# -- logistic regression --------------------------------------------------------------------------------------
class LogisticFit:
    r_class = ("glm", "lm")

    def __init__(self, df, response, arm, covariates, interaction=None):
        self.df = df
        self.response = response
        self.arm = arm
        self.covariates = covariates
        terms = [arm] + list(covariates)
        self.terms = terms
        X, names, info = _design(df, terms)
        y = as_numeric(df.col(response)).a.astype(float)
        ok = ~np.isnan(y) & ~np.isnan(X).any(axis=1)
        self.n = int(ok.sum())
        self.X = np.column_stack([np.ones(ok.sum()), X[ok]])
        self.y = y[ok]
        self.info = info
        self.fit = st.logistic(self.X, self.y)
        self.ok = ok


def _tidy_logistic(m: LogisticFit, conf_level=0.95):
    z = st.z_of(conf_level)
    beta = np.asarray(m.fit.params)
    V_ = np.asarray(m.fit.cov_params())
    rows = []
    df = m.df.where(m.ok)
    for term in m.terms:
        idx = [k for k, inf in enumerate(m.info, start=1) if inf[0] == term]
        lab = _var_label(df, term)
        x = df.col(term)
        if len(idx) == 1 and m.info[idx[0] - 1][1] is None:
            k = idx[0]
            b, s_ = beta[k], math.sqrt(V_[k, k])
            rows.append(dict(term=term, term_label=lab, level=None, df=1, estimate=b, std_error=s_, odds_ratio=math.exp(b),
                             ci=(math.exp(b - z * s_), math.exp(b + z * s_)), pvalue=float(2 * (1 - sps.norm.cdf(abs(b / s_)))),
                             kind="term"))
            continue
        b = beta[idx]
        Vs = V_[np.ix_(idx, idx)]
        chi = float(b @ np.linalg.solve(Vs, b))
        p_all = float(1 - sps.chi2.cdf(chi, len(idx)))
        rows.append(dict(term=term, term_label=lab, level=None, df=len(idx), pvalue=p_all, kind="variable"))
        s = as_character(x)
        ref = m.info[idx[0] - 1][2]
        rows.append(dict(term=term, term_label=lab, level=f"Reference {ref}, n = {int((s.a == ref).sum())}", kind="reference"))
        for k in idx:
            lvl = m.info[k - 1][1]
            bb, s_ = beta[k], math.sqrt(V_[k, k])
            rows.append(dict(term=term, term_label=lab, level=f"{lvl}, n = {int((s.a == lvl).sum())}", df=1, estimate=bb,
                             std_error=s_, odds_ratio=math.exp(bb), ci=(math.exp(bb - z * s_), math.exp(bb + z * s_)),
                             pvalue=float(2 * (1 - sps.norm.cdf(abs(bb / s_)))), kind="level"))
    return rows


class TidyLogistic:
    r_class = ("tbl_df", "data.frame")

    def __init__(self, rows, conf_level):
        self.rows = rows
        self.conf_level = conf_level

    def as_df(self):
        from ..vec import chr_, num
        keys = ["term", "term_label", "level", "df", "estimate", "std_error", "odds_ratio", "pvalue"]
        cols = {}
        for k in keys:
            vals = [r_.get(k) for r_ in self.rows]
            cols[k] = chr_(vals) if k in ("term", "term_label", "level") else num(vals)
        cols["lcl"] = num([r_.get("ci", (None, None))[0] for r_ in self.rows])
        cols["ucl"] = num([r_.get("ci", (None, None))[1] for r_ in self.rows])
        return DF(cols, len(self.rows))


@r("fit_logistic", "tern::fit_logistic")
def fit_logistic(data, variables=NULL, response_definition="response", include_interactions=None):
    vd = variables.as_dict()
    return LogisticFit(as_df(data), _str1(vd["response"]), _str1(vd["arm"]),
                       rv.strs(vd.get("covariates", NULL)) if vd.get("covariates") not in (None, NULL) else [])


@r("summarize_logistic", "tern::summarize_logistic")
def summarize_logistic(lyt, conf_level=0.95, drop_and_remove_str="", na_str=None, *dots):
    cl = _num1(conf_level, 0.95)

    def build(df):
        rows = df.rows if isinstance(df, TidyLogistic) else []
        out = []
        for r_ in rows:
            if r_["kind"] == "reference":
                out.append((r_["level"], 1, {}))
            elif r_["kind"] == "variable":
                out.append((r_["term_label"], 0, {"df": r_["df"], "pvalue": r_["pvalue"]}))
            elif r_["kind"] == "level":
                out.append((r_["level"], 1, {k: r_[k] for k in ("df", "estimate", "std_error", "odds_ratio", "ci", "pvalue")}))
            else:
                out.append((r_["term_label"], 0, {k: r_[k] for k in ("df", "estimate", "std_error", "odds_ratio", "ci", "pvalue")}))
        return out, ["df", "estimate", "std_error", "odds_ratio", "ci", "pvalue"]

    return _StaticLayout(lyt, build, {"df": ("Degrees of Freedom", "xx"), "estimate": ("Parameter Estimate", "xx.xxx"),
                                      "std_error": ("Standard Error", "xx.xxx"), "odds_ratio": ("Odds Ratio", "xx.xx"),
                                      "ci": (f"Wald {int(cl * 100)}% CI", "(xx.xx, xx.xx)"), "pvalue": ("p-value", PVAL)})


# -- subgroups --------------------------------------------------------------------------------------------------
class Subgroups:
    """extract_rsp_subgroups() / extract_survival_subgroups(): per subgroup and arm."""

    r_class = ("list",)

    def __init__(self, kind, rows, arms):
        self.kind = kind
        self.rows = rows  # [{label, indent, var, level, per_arm: {arm: {...}}, n_tot, est, lcl, ucl}]
        self.arms = arms

    def r_dollar(self, key):
        return NULL


def _subgroup_sets(df: DF, subgroups):
    out = [("All Patients", 0, "ALL", "All Patients", np.ones(df.nrow, bool))]
    for sg in subgroups:
        x = df.col(sg)
        lab = _var_label(df, sg)
        levels = x.levels if x.t == "fct" else rv.levels_of(x)
        s = as_character(x)
        out.append((lab, 0, sg, None, None))
        for l in levels:
            m = np.array([(not s.na[i]) and s.a[i] == l for i in range(len(s))], bool)
            if m.any():
                out.append((l, 1, sg, l, m))
    return out


@r("extract_rsp_subgroups", "tern::extract_rsp_subgroups")
def extract_rsp_subgroups(variables, data, groups_lists=NULL, conf_level=0.95, method=NULL, label_all="All Patients"):
    vd = variables.as_dict()
    rsp, arm = _str1(vd["rsp"]), _str1(vd["arm"])
    subs = rv.strs(vd.get("subgroups", NULL))
    df = as_df(data)
    armf = df.col(arm)
    arms = [l for l in (armf.levels if armf.t == "fct" else rv.levels_of(armf))]
    rows = []
    for label, indent, var, level, m in _subgroup_sets(df, subs):
        if m is None:
            rows.append(dict(label=label, indent=0, var=var, header=True))
            continue
        sub = df.where(m)
        a = as_character(sub.col(arm))
        x = rv.as_logical(sub.col(rsp))
        xa = x.a & ~x.na
        per = {}
        for arm_l in arms:
            am = a.a == arm_l
            n = int(am.sum())
            k = int(xa[am].sum())
            per[arm_l] = dict(n=n, n_rsp=k, prop=k / n if n else float("nan"))
        grp = a.a == arms[1] if len(arms) > 1 else np.zeros(len(a), bool)
        use = (a.a == arms[0]) | grp
        orr, lo, hi = st.odds_ratio_glm(xa[use], grp[use], _num1(conf_level, 0.95))
        rows.append(dict(label=label, indent=indent, var=var, level=level, per=per, n_tot=int(use.sum()), est=orr, lcl=lo, ucl=hi))
    return Subgroups("rsp", rows, arms)


@r("extract_survival_subgroups", "tern::extract_survival_subgroups")
def extract_survival_subgroups(variables, data, groups_lists=NULL, control=NULL, label_all="All Patients"):
    vd = variables.as_dict()
    tte, ev, arm = _str1(vd["tte"]), _str1(vd["is_event"]), _str1(vd["arm"])
    subs = rv.strs(vd.get("subgroups", NULL))
    df = as_df(data)
    armf = df.col(arm)
    arms = [l for l in (armf.levels if armf.t == "fct" else rv.levels_of(armf))]
    rows = []
    for label, indent, var, level, m in _subgroup_sets(df, subs):
        if m is None:
            rows.append(dict(label=label, indent=0, var=var, header=True))
            continue
        sub = df.where(m)
        a = as_character(sub.col(arm))
        t, e = _tte(sub, tte, ev)
        per = {}
        for arm_l in arms:
            am = a.a == arm_l
            k = st.km(t[am], e[am])
            per[arm_l] = dict(n=int(am.sum()), n_events=int(e[am].sum()), median=st.km_quantile(k, 0.5)[0] if am.any() else float("nan"))
        g = (a.a == arms[1]).astype(float)
        use = (a.a == arms[0]) | (a.a == arms[1])
        try:
            res, _ = st.coxph(t[use], e[use], g[use], None, "efron")
            est, lo, hi = res[0]["hr"], res[0]["lcl"], res[0]["ucl"]
        except Exception:
            est = lo = hi = float("nan")
        rows.append(dict(label=label, indent=indent, var=var, level=level, per=per, n_tot=int(use.sum()),
                         n_tot_events=int(e[use].sum()), est=est, lcl=lo, ucl=hi))
    return Subgroups("survival", rows, arms)


def _subgroup_table(sg: Subgroups, vars_, time_unit="Months"):
    if sg.kind == "rsp":
        per_keys = [("n", "n", "xx"), ("n_rsp", "Responders", "xx"), ("prop", "Response (%)", "xx.x%")]
        tot = [("n_tot", "Total n", "xx")]
        eff = [("or", "Odds Ratio", "xx.xx"), ("ci", "95% CI", "(xx.xx, xx.xx)")]
    else:
        per_keys = [("n", "n", "xx"), ("n_events", "Events", "xx"), ("median", f"Median ({time_unit})", "xx.x")]
        tot = [("n_tot_events", "Total Events", "xx"), ("n_tot", "Total n", "xx")]
        eff = [("hr", "Hazard Ratio", "xx.xx"), ("ci", "95% Wald CI", "(xx.xx, xx.xx)")]
    cols = []
    spec = []
    for k, lab, fmt in tot:
        if k in vars_:
            cols.append(rt.ColLeaf([], np.ones(1, bool), None, labels=["", lab]))
            spec.append(("tot", k, fmt))
    for a in sg.arms:
        for k, lab, fmt in per_keys:
            if k in vars_:
                cols.append(rt.ColLeaf([("arm", a, a)], np.ones(1, bool), None, labels=[a, lab]))
                spec.append(("arm", (a, k), fmt))
    for k, lab, fmt in eff:
        if k in vars_:
            cols.append(rt.ColLeaf([], np.ones(1, bool), None, labels=["", lab]))
            spec.append(("eff", k, fmt))
    root = rt.TableNode("root", "")
    forest = []
    for row in sg.rows:
        if row.get("header"):
            root.children.append(rt.DataRow(row["label"], row["label"], [None] * len(spec), [None] * len(spec), 0))
            forest.append(None)
            continue
        cells, fmts = [], []
        for kind, k, fmt in spec:
            if kind == "tot":
                cells.append(row[k])
            elif kind == "arm":
                a, kk = k
                cells.append(row["per"][a][kk])
            else:
                cells.append(row["est"] if k in ("or", "hr") else (row["lcl"], row["ucl"]))
            fmts.append(fmt)
        root.children.append(rt.DataRow(row["label"], row["label"], cells, fmts, row["indent"]))
        forest.append((row["est"], row["lcl"], row["ucl"]))
    tbl = rt.Table(root, cols, [], False)
    tbl.forest = dict(rows=forest, xlab="Odds Ratio" if sg.kind == "rsp" else "Hazard Ratio",
                      arms=sg.arms, kind=sg.kind)
    return tbl


@r("tabulate_rsp_subgroups", "tern::tabulate_rsp_subgroups")
def tabulate_rsp_subgroups(lyt, df, vars=NULL, groups_lists=NULL, label_all="All Patients", riskdiff=NULL, na_str=None):
    v = rv.strs(vars) if vars is not NULL else ["n_tot", "n", "prop", "or", "ci"]
    return _subgroup_table(df, v)


@r("tabulate_survival_subgroups", "tern::tabulate_survival_subgroups")
def tabulate_survival_subgroups(lyt, df, vars=NULL, groups_lists=NULL, label_all="All Patients", time_unit=NULL,
                                riskdiff=NULL, na_str=None):
    v = rv.strs(vars) if vars is not NULL else ["n_tot_events", "n_events", "median", "hr", "ci"]
    return _subgroup_table(df, v, _str1(time_unit, "Months") if time_unit is not NULL else "Months")


@r("g_forest", "tern::g_forest")
def g_forest(tbl, col_x=None, col_ci=None, vline=1, forest_header=None, xlim=None, logx=True, x_at=None, width_row_lbls=None,
             width_columns=None, lbl_col_padding=0, rel_width_forest=0.25, font_size=12, col_symbol_size=None,
             col=None, ggtheme=None, as_list=False):
    fo = getattr(tbl, "forest", None)
    if fo is None:
        raise RError("g_forest(): the table has no estimates (use tabulate_rsp_subgroups() / tabulate_survival_subgroups())")
    rows = tbl.to_rows()

    def draw(plt, width, height):
        n = len(rows)
        fig = plt.figure(figsize=(max(width, 12), max(height, 0.34 * n + 1.8)))
        gs = fig.add_gridspec(1, 2, width_ratios=[3.2, 1.2], wspace=0.02)
        axt = fig.add_subplot(gs[0])
        axf = fig.add_subplot(gs[1])
        axt.axis("off")
        cols = tbl.cols
        ncol = len(cols)
        x0 = 0.30
        xs = [x0 + (1 - x0) * (j + 0.5) / ncol for j in range(ncol)]
        for ax in (axt, axf):
            ax.set_ylim(n - 0.5, -2.2)
        axt.set_xlim(0, 1)
        axf.patch.set_alpha(0)
        # spanning headers (the arms) and the column headers, wrapped
        spans = {}
        for j, c in enumerate(cols):
            top = c.labels[0] if len(c.labels) > 1 else ""
            if top:
                spans.setdefault(top, []).append(xs[j])
        for top, pos in spans.items():
            axt.text(sum(pos) / len(pos), -1.75, top, ha="center", va="center", fontsize=8.5, fontweight="bold", color=P.INK)
            axt.plot([min(pos) - 0.02, max(pos) + 0.02], [-1.45, -1.45], color="#AEB7B2", linewidth=0.8)
        for j, c in enumerate(cols):
            lab = c.label.replace(" (", "\n(") if "(" in c.label else (c.label.replace(" ", "\n", 1) if len(c.label) > 8 else c.label)
            axt.text(xs[j], -0.8, lab, ha="center", va="center", fontsize=7.5, fontweight="bold", color=P.INK)
        for i, r_ in enumerate(rows):
            axt.text(0.005 + 0.02 * r_["indent"], i, r_["label"], ha="left", va="center", fontsize=8.5,
                     fontweight="bold" if r_["indent"] == 0 else "normal", color=P.INK)
            for j, c in enumerate(r_["cells"]):
                axt.text(xs[j], i, c, ha="center", va="center", fontsize=7.5, color="#434D47")
        ests = [(i, f) for i, f in enumerate(fo["rows"]) if f is not None and all(np.isfinite(x) for x in f)]
        for i, (est, lo, hi) in ests:
            axf.plot([lo, hi], [i, i], color=P.PALETTE[0], linewidth=1.4)
            axf.scatter([est], [i], color=P.PALETTE[1], s=22, zorder=3)
        axf.axvline(1.0, color="#77807B", linestyle="--", linewidth=1)
        if ests:
            lo_all = min(f[1] for _, f in ests)
            hi_all = max(f[2] for _, f in ests)
            axf.set_xscale("log")
            axf.set_xlim(max(lo_all * 0.8, 1e-3), hi_all * 1.25)
            from matplotlib.ticker import FixedLocator, NullLocator
            ticks = [t for t in (0.1, 0.25, 0.5, 1, 2, 4, 10) if lo_all * 0.8 <= t <= hi_all * 1.25]
            axf.xaxis.set_major_locator(FixedLocator(ticks))
            axf.xaxis.set_minor_locator(NullLocator())
            axf.set_xticklabels([f"{t:g}" for t in ticks])
        axf.set_yticks([])
        axf.set_xlabel(fo["xlab"], fontsize=9)
        arms = fo["arms"]
        if len(arms) > 1:
            # odds ratio > 1 favours the treatment; hazard ratio < 1 does
            left, right = (arms[0], arms[1]) if fo["kind"] == "rsp" else (arms[1], arms[0])
            axf.text(0.02, -1.6, f"{left}\nbetter", transform=axf.get_yaxis_transform(), fontsize=7, ha="left", va="center")
            axf.text(0.98, -1.6, f"{right}\nbetter", transform=axf.get_yaxis_transform(), fontsize=7, ha="right", va="center")
        for s_ in ("top", "right", "left"):
            axf.spines[s_].set_visible(False)
        return fig

    return P.Figure(draw, "Forest plot", "forest", tbl)


# -- Kaplan-Meier -----------------------------------------------------------------------------------------------
@r("g_km", "tern::g_km")
def g_km(df, variables, control_surv=NULL, col=NULL, xlab="Days", ylab="Survival Probability", title=NULL,
         annot_coxph=False, annot_surv_med=True, *dots, **kw):
    d = as_df(df)
    vd = variables.as_dict()
    tte, ev, arm = _str1(vd["tte"]), _str1(vd["is_event"]), _str1(vd["arm"])
    armf = d.col(arm)
    arms = [l for l in (armf.levels if armf.t == "fct" else rv.levels_of(armf)) if (as_character(armf).a == l).any()]
    a = as_character(armf)
    t, e = _tte(d, tte, ev)
    xl = _str1(xlab, "Days")
    yl = _str1(ylab, "Survival Probability")
    ttl = _str1(title, "") if title is not NULL else ""
    curves = {}
    for l in arms:
        m = a.a == l
        curves[l] = st.km(t[m], e[m])
    cox = []
    if _flag(annot_coxph):
        for l in arms[1:]:
            m = (a.a == arms[0]) | (a.a == l)
            g = (a.a[m] == l).astype(float)
            res, _ = st.coxph(t[m], e[m], g, None, "efron")
            p = st.logrank(t[m], e[m], g)[1]
            cox.append((f"{l} vs. {arms[0]}", res[0]["hr"], res[0]["lcl"], res[0]["ucl"], p))

    def draw(plt, width, height):
        fig = plt.figure(figsize=(width, height + 1.4))
        gs = fig.add_gridspec(2, 1, height_ratios=[4, 1.1], hspace=0.35)
        ax = fig.add_subplot(gs[0])
        axr = fig.add_subplot(gs[1])
        tmax = float(np.nanmax(t)) if len(t) else 1.0
        for k, l in enumerate(arms):
            km_ = curves[l]
            xs = np.r_[0, km_.time]
            ys = np.r_[1, km_.surv]
            col_ = P.PALETTE[k % len(P.PALETTE)]
            ax.step(xs, ys, where="post", color=col_, label=l, linewidth=1.5)
            cz = km_.n_censor > 0
            ax.scatter(km_.time[cz], km_.surv[cz], marker="+", color=col_, s=22, zorder=3)
        ax.set_ylim(0, 1.02)
        ax.set_xlim(0, tmax * 1.02)
        ax.set_ylabel(yl)
        ax.set_xlabel(xl)
        P.style(ax)
        ax.legend(frameon=False, loc="lower left", fontsize=8)
        if ttl:
            ax.set_title(ttl, loc="left")
        if _flag(annot_surv_med, True):
            lines = ["        N   Median   95% CI"]
            for l in arms:
                km_ = curves[l]
                med, lo, hi = st.km_quantile(km_, 0.5)
                n = int(km_.n_risk[0]) if len(km_.n_risk) else 0
                lines.append(f"{l[:14]:<14} {n:>4} {format_value(med, 'xx.x'):>7}   {format_value((lo, hi), '(xx.x, xx.x)')}")
            ax.text(0.99, 0.98, "\n".join(lines), transform=ax.transAxes, ha="right", va="top", fontsize=7,
                    family="DejaVu Sans Mono", bbox=dict(facecolor="white", edgecolor="#D9E2DD"))
        if cox:
            lines = ["                 HR    95% CI        p-value (log-rank)"]
            for lab, hr, lo, hi, p in cox:
                lines.append(f"{lab[:18]:<18} {hr:5.2f} ({lo:.2f}, {hi:.2f})  {format_value(p, PVAL)}")
            ax.text(0.99, 0.03, "\n".join(lines), transform=ax.transAxes, ha="right", va="bottom", fontsize=7,
                    family="DejaVu Sans Mono", bbox=dict(facecolor="white", edgecolor="#D9E2DD"))
        # numbers at risk
        ticks = ax.get_xticks()
        ticks = [x for x in ticks if 0 <= x <= tmax * 1.02]
        axr.set_xlim(ax.get_xlim())
        axr.set_ylim(len(arms) - 0.5, -0.5)
        for k, l in enumerate(arms):
            tt = t[a.a == l]
            for x in ticks:
                axr.text(x, k, str(int((tt >= x).sum())), ha="center", va="center", fontsize=7)
        axr.set_yticks(range(len(arms)))
        axr.set_yticklabels(arms, fontsize=7)
        axr.tick_params(axis="y", length=0, pad=14)
        axr.set_xticks(ticks)
        axr.tick_params(labelsize=7)
        axr.set_title("Patients at risk", fontsize=8, loc="left")
        for s in ("top", "right", "left"):
            axr.spines[s].set_visible(False)
        return fig

    return P.Figure(draw, ttl or "Kaplan-Meier plot", "km")


# -- individual patient plot / line plot ---------------------------------------------------------------------------
@r("g_ipp", "tern::g_ipp")
def g_ipp(df, xvar, yvar, xlab, ylab, id_var="USUBJID", title="Individual Patient Plots", subtitle="",
          caption=None, add_baseline_hline=False, yvar_baseline="BASE", ggtheme=None, plotting_choices="all_in_one",
          max_obs_per_plot=4, col=None):
    d = as_df(df)
    xv, yvv, idv = _str1(xvar), _str1(yvar), _str1(id_var, "USUBJID")
    xf = d.col(xv)
    levels = xf.levels if xf.t == "fct" else rv.levels_of(xf)
    ttl = _str1(title, "")

    def draw(plt, width, height):
        fig, ax = plt.subplots(figsize=(width, height))
        ids = as_character(d.col(idv))
        xs_all = as_character(xf)
        y = as_numeric(d.col(yvv)).a
        for k, pid in enumerate(rv.levels_of(d.col(idv))):
            m = ids.a == pid
            pos = np.array([levels.index(s) for s in xs_all.a[m]])
            o = np.argsort(pos)
            col_ = P.PALETTE[k % len(P.PALETTE)]
            ax.plot(pos[o], y[m][o], "-o", color=col_, markersize=3, linewidth=1, label=pid)
            if _flag(add_baseline_hline) and d.has(_str1(yvar_baseline, "BASE")):
                b = as_numeric(d.col(_str1(yvar_baseline, "BASE"))).a[m]
                if len(b) and not np.isnan(b[0]):
                    ax.axhline(b[0], color=col_, linestyle=":", linewidth=0.8)
        ax.set_xticks(range(len(levels)))
        ax.set_xticklabels(levels, rotation=30, ha="right", fontsize=8)
        ax.set_xlabel(_str1(xlab, xv))
        ax.set_ylabel(_str1(ylab, yvv))
        ax.set_title(ttl, loc="left")
        P.style(ax)
        ax.legend(frameon=False, fontsize=7, ncol=2, loc="upper left", bbox_to_anchor=(1.0, 1.0))
        fig.tight_layout()
        return fig

    return P.Figure(draw, ttl, "ipp")


@r("control_lineplot_vars", "tern::control_lineplot_vars", "variables_lineplot")
def control_lineplot_vars(x="AVISIT", y="AVAL", group_var="ARM", facet_var=NULL, paramcd="PARAMCD", y_unit="AVALU",
                          subject_var="USUBJID"):
    return RList([_str1(x), _str1(y), _str1(group_var), _str1(paramcd), _str1(y_unit), _str1(subject_var)],
                 ["x", "y", "group_var", "paramcd", "y_unit", "subject_var"])


@r("g_lineplot", "tern::g_lineplot")
def g_lineplot(df, alt_counts_df=NULL, variables=NULL, mid="mean", interval="mean_ci", whiskers=NULL, table=NULL,
               sfun=None, denom=None, title=NULL, subtitle=None, caption=None, xlab=NULL, ylab=NULL, *dots, **kw):
    d = as_df(df)
    vd = variables.as_dict() if isinstance(variables, RList) else {"x": "AVISIT", "y": "AVAL", "group_var": "ARM"}
    xv, yv, gv = _str1(vd.get("x"), "AVISIT"), _str1(vd.get("y"), "AVAL"), _str1(vd.get("group_var"), "ARM")
    ttl = _str1(title, "") if title is not NULL else ""
    xf = d.col(xv)
    levels = [l for l in (xf.levels if xf.t == "fct" else rv.levels_of(xf)) if (as_character(xf).a == l).any()]
    gf = d.col(gv)
    groups = [l for l in (gf.levels if gf.t == "fct" else rv.levels_of(gf)) if (as_character(gf).a == l).any()]
    unit = ""
    if d.has("AVALU"):
        u = as_character(d.col("AVALU")).where(~d.col("AVALU").na)
        unit = u.get(0) if len(u) else ""
    param = ""
    if d.has("PARAMCD"):
        p_ = as_character(d.col("PARAMCD"))
        param = p_.get(0) if len(p_) else ""

    def draw(plt, width, height):
        fig = plt.figure(figsize=(width, height + 1.0))
        gs = fig.add_gridspec(2, 1, height_ratios=[4, 1], hspace=0.3)
        ax = fig.add_subplot(gs[0])
        axn = fig.add_subplot(gs[1])
        xs = as_character(xf)
        gs_ = as_character(gf)
        y = as_numeric(d.col(yv)).a
        ng = len(groups)
        for k, g in enumerate(groups):
            pts, los, his, ns = [], [], [], []
            for l in levels:
                vals = y[(xs.a == l) & (gs_.a == g)]
                vals = vals[~np.isnan(vals)]
                n = len(vals)
                mu = float(np.mean(vals)) if n else np.nan
                if n > 1:
                    se = float(np.std(vals, ddof=1)) / math.sqrt(n)
                    tq = float(sps.t.ppf(0.975, n - 1))
                    lo, hi = mu - tq * se, mu + tq * se
                else:
                    lo = hi = mu
                pts.append(mu)
                los.append(lo)
                his.append(hi)
                ns.append(n)
            off = (k - (ng - 1) / 2) * 0.12
            xx = np.arange(len(levels)) + off
            col_ = P.PALETTE[k % len(P.PALETTE)]
            ax.errorbar(xx, pts, yerr=[np.array(pts) - np.array(los), np.array(his) - np.array(pts)], fmt="-o",
                        color=col_, capsize=3, markersize=4, label=g)
            for j, n in enumerate(ns):
                axn.text(j, k, str(n), ha="center", va="center", fontsize=7)
        ax.set_xticks(range(len(levels)))
        ax.set_xticklabels(levels, rotation=25, ha="right", fontsize=8)
        ax.set_ylabel(f"{param} Mean 95% CI" + (f" ({unit})" if unit else ""))
        ax.set_title(ttl, loc="left")
        P.style(ax)
        ax.legend(frameon=False, fontsize=8)
        axn.set_xlim(ax.get_xlim())
        axn.set_ylim(len(groups) - 0.5, -0.5)
        axn.set_yticks(range(len(groups)))
        axn.set_yticklabels(groups, fontsize=7)
        axn.set_xticks([])
        axn.set_title("n", fontsize=8, loc="left")
        for s in ("top", "right", "bottom", "left"):
            axn.spines[s].set_visible(False)
        return fig

    return P.Figure(draw, ttl, "lineplot")


__all__ = ["ancova", "Subgroups", "LogisticFit", "_named"]
