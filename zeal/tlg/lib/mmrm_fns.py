# SPDX-License-Identifier: MIT
"""tern.mmrm and rbmi as R functions (zeal.tlg.mmrm does the fitting)."""
from __future__ import annotations

import math

import numpy as np
from scipy import stats as sps

from .. import mmrm as M
from .. import plots as P
from .. import rtables as rt
from .. import vec as rv
from ..frame import DF, as_df
from ..rfun import MISSING_ARG, r
from ..vec import NULL, RError, RList, V, as_character, as_numeric
from .base import _flag, _num1, _str1, _v
from .rtables_fns import _lyt


class MMRMResult:
    r_class = ("tern_model",)

    def __init__(self, fit, meta, vars_, conf_level, data):
        self.fit = fit
        self.meta = meta
        self.vars = vars_
        self.conf_level = conf_level
        self.data = data
        self.ls, self.contr = M.lsmeans(fit, meta, conf_level)

    @property
    def ref_level(self):
        return self.meta["arms"][0]

    def r_dollar(self, key):
        if key == "ref_level":
            return rv.chr_([self.ref_level])
        if key == "lsmeans":
            return self.tidy()
        return NULL

    def tidy(self) -> DF:
        arm, visit = self.meta["arm"], self.meta["visit"]
        arms, visits = self.meta["arms"], self.meta["visits"]
        rows = []
        for v in visits:
            for a in arms:
                e = self.ls[(a, v)]
                c = self.contr.get((a, v), {})
                rows.append((a, v, e, c))
        cols = {
            arm: rv.fct([x[0] for x in rows], arms),
            visit: rv.fct([x[1] for x in rows], visits),
            "estimate_est": rv.num([x[2]["estimate"] for x in rows]),
            "se_est": rv.num([x[2]["se"] for x in rows]),
            "df_est": rv.num([x[2]["df"] for x in rows]),
            "lower_cl_est": rv.num([x[2]["lcl"] for x in rows]),
            "upper_cl_est": rv.num([x[2]["ucl"] for x in rows]),
            "n": rv.int_([x[2]["n"] for x in rows]),
            "estimate_contr": rv.num([x[3].get("estimate") for x in rows]),
            "se_contr": rv.num([x[3].get("se") for x in rows]),
            "df_contr": rv.num([x[3].get("df") for x in rows]),
            "lower_cl_contr": rv.num([x[3].get("lcl") for x in rows]),
            "upper_cl_contr": rv.num([x[3].get("ucl") for x in rows]),
            "t_stat": rv.num([x[3].get("t_stat") for x in rows]),
            "p_value": rv.num([x[3].get("p_value") for x in rows]),
            "relative_reduc": rv.num([x[3].get("relative_reduc") for x in rows]),
            "relative_increase": rv.num([x[3].get("relative_increase") for x in rows]),
            "conf_level": rv.num([self.conf_level] * len(rows)),
        }
        return DF(cols, len(rows))


def _vars(x):
    d = x.as_dict() if isinstance(x, RList) else {}
    out = {}
    for k, v in d.items():
        if isinstance(v, V):
            out[k] = rv.strs(v)
        elif isinstance(v, str):
            out[k] = [v]
        elif v is NULL or v is None:
            out[k] = []
        else:
            out[k] = list(v)
    return out


@r("fit_mmrm", "tern.mmrm::fit_mmrm")
def fit_mmrm(vars=NULL, data=NULL, conf_level=0.95, cor_struct="unstructured", weights_emmeans="counterfactual",
             averages_emmeans=NULL, parallel=False, accept_singular=True, method="Satterthwaite", **kw):
    vd = _vars(vars)
    d = as_df(data)
    if _str1(cor_struct, "unstructured") != "unstructured":
        raise RError("fit_mmrm(): Zeal fits the unstructured covariance only")
    des, meta = M.make_design(d, vd["response"][0], vd["arm"][0], vd["visit"][0], vd["id"][0], vd.get("covariates", []))
    f = M.fit(des)
    return MMRMResult(f, meta, vd, _num1(conf_level, 0.95), d)


@r("tidy", "broom::tidy", "generics::tidy")
def tidy(x, *dots, conf_level=0.95, **kw):
    if isinstance(x, MMRMResult):
        return x.tidy()
    from .tern_eff import LogisticFit, TidyLogistic, _tidy_logistic
    if isinstance(x, LogisticFit):
        cl = _num1(conf_level, 0.95)
        return TidyLogistic(_tidy_logistic(x, cl), cl)
    raise RError(f"tidy(): no method for {type(x).__name__}")


@r("summarize_lsmeans", "tern.mmrm::summarize_lsmeans")
def summarize_lsmeans(lyt, arms=True, formats=NULL, show_relative="reduction", table_names=NULL, *dots):
    rel = _str1(show_relative, "reduction")

    def af(c):
        d = c.df
        if d.nrow == 0:
            return []

        def g(col):
            v = d.col(col)
            return None if v.na[0] else float(as_numeric(v).a[0])

        lab_rel = "Relative Increase (%)" if rel == "increase" else "Relative Reduction (%)"
        cl = g("conf_level") or 0.95
        rows = [rt.RowOut("n", int(g("n")), "xx.", "n", 0),
                rt.RowOut("adj_mean_se", (g("estimate_est"), g("se_est")), _f3se, "Adjusted Mean (SE)", 0),
                rt.RowOut("adj_mean_ci", (g("lower_cl_est"), g("upper_cl_est")), "(xx.xxx, xx.xxx)",
                          f"{int(cl * 100)}% CI", 1)]
        if c.in_ref_col:
            rows += [rt.RowOut("diff_mean_se", None, _f3se, "Difference in Adjusted Means (SE)", 0),
                     rt.RowOut("diff_mean_ci", None, "(xx.xxx, xx.xxx)", f"{int(cl * 100)}% CI", 1),
                     rt.RowOut("change", None, "xx.x%", lab_rel, 1),
                     rt.RowOut("p_value", None, "x.xxxx | (<0.0001)", "p-value (MMRM)", 1)]
        else:
            relv = g("relative_increase") if rel == "increase" else g("relative_reduc")
            rows += [rt.RowOut("diff_mean_se", (g("estimate_contr"), g("se_contr")), _f3se, "Difference in Adjusted Means (SE)", 0),
                     rt.RowOut("diff_mean_ci", (g("lower_cl_contr"), g("upper_cl_contr")), "(xx.xxx, xx.xxx)",
                               f"{int(cl * 100)}% CI", 1),
                     rt.RowOut("change", relv, "xx.x%", lab_rel, 1),
                     rt.RowOut("p_value", g("p_value"), "x.xxxx | (<0.0001)", "p-value (MMRM)", 1)]
        return rows

    return _lyt(lyt).analyze(rt.Analysis(af, None, "lsmeans", "", "hidden"))


def _f3se(v):
    if v is None or v[0] is None:
        return ""
    return f"{v[0]:.3f} ({v[1]:.3f})"


@r("g_mmrm_lsmeans", "tern.mmrm::g_mmrm_lsmeans")
def g_mmrm_lsmeans(object, select=NULL, titles=NULL, xlab=NULL, ylab=NULL, width=0.6, show_pval=True, **kw):
    sel = rv.strs(select) if select is not NULL else ["estimates", "contrasts"]
    res: MMRMResult = object
    arms, visits = res.meta["arms"], res.meta["visits"]
    xl = _str1(xlab, "Visit") if xlab is not NULL else "Visit"
    yl = _str1(ylab, "Estimate") if ylab is not NULL else "Estimate"

    def draw(plt, width_, height):
        fig, axes = plt.subplots(len(sel), 1, figsize=(width_, height * (1 if len(sel) == 1 else 1.5)), squeeze=False)
        for pi, what in enumerate(sel):
            ax = axes[pi][0]
            groups = arms if what == "estimates" else arms[1:]
            n = len(groups)
            for k, a in enumerate(groups):
                src = res.ls if what == "estimates" else res.contr
                xs = np.arange(len(visits)) + (k - (n - 1) / 2) * 0.12
                est = [src[(a, v)]["estimate"] for v in visits]
                lo = [src[(a, v)]["lcl"] for v in visits]
                hi = [src[(a, v)]["ucl"] for v in visits]
                col = P.PALETTE[(k + (0 if what == "estimates" else 1)) % len(P.PALETTE)]
                ax.errorbar(xs, est, yerr=[np.array(est) - lo, np.array(hi) - est], fmt="o", color=col, capsize=3,
                            label=a if what == "estimates" else f"{a} vs {arms[0]}")
                if what == "contrasts" and _flag(show_pval, True):
                    for x, v in zip(xs, visits):
                        ax.text(x, res.contr[(a, v)]["ucl"], f"p={res.contr[(a, v)]['p_value']:.3f}", fontsize=6,
                                ha="center", va="bottom")
            if what == "contrasts":
                ax.axhline(0, color="#77807B", linestyle="--", linewidth=1)
            ax.set_xticks(range(len(visits)))
            ax.set_xticklabels(visits, fontsize=8)
            ax.set_title("Adjusted mean of each arm" if what == "estimates" else "Difference in adjusted means vs control",
                         loc="left", fontsize=10)
            ax.set_ylabel(yl)
            P.style(ax)
            ax.legend(frameon=False, fontsize=7)
        axes[-1][0].set_xlabel(xl)
        fig.tight_layout()
        return fig

    return P.Figure(draw, "MMRM least-squares means", "mmrm")


@r("extract_mmrm_subgroups", "tern.mmrm::extract_mmrm_subgroups")
def extract_mmrm_subgroups(fit, visit, subgroups=NULL, groups_lists=NULL, treatment_arm=NULL, label_all="All Patients"):
    res: MMRMResult = fit
    vis = _str1(visit)
    subs = rv.strs(subgroups)
    d = res.data
    vd = res.vars
    arms = res.meta["arms"]
    erows, crows = [], []

    def one(df, var, level, var_label):
        covs = [c for c in vd.get("covariates", []) if len(M.factor_levels(df.col(c))) > 1 or df.col(c).t in ("num", "int")]
        des, meta = M.make_design(df, vd["response"][0], vd["arm"][0], vd["visit"][0], vd["id"][0], covs)
        if var != "ALL" and np.linalg.matrix_rank(des.X) < des.X.shape[1]:
            return  # a subgroup too small for the model (e.g. one patient, one arm): left out, as it cannot be estimated
        f = M.fit(des)
        ls, contr = M.lsmeans(f, meta, res.conf_level)
        for a in arms:
            if (a, vis) in ls:
                erows.append((a, ls[(a, vis)]["n"], ls[(a, vis)]["estimate"], level, var, var_label))
        for a in arms[1:]:
            if (a, vis) in contr:
                c = contr[(a, vis)]
                crows.append((c["estimate"], c["lcl"], c["ucl"], c["p_value"], level, var, var_label))

    one(d, "ALL", _str1(label_all, "All Patients"), _str1(label_all, "All Patients"))
    for sg in subs:
        x = d.col(sg)
        lab = x.attrs.get("label") or sg
        s = as_character(x)
        for l in M.factor_levels(x):
            m = np.array([(not s.na[i]) and s.a[i] == l for i in range(len(s))], bool)
            one(d.where(m), sg, l, lab)
    est = DF({"arm": rv.chr_([r_[0] for r_ in erows]), "n": rv.int_([r_[1] for r_ in erows]),
              "lsmean": rv.num([r_[2] for r_ in erows]), "subgroup": rv.chr_([r_[3] for r_ in erows]),
              "var": rv.chr_([r_[4] for r_ in erows]), "var_label": rv.chr_([r_[5] for r_ in erows])})
    con = DF({"diff": rv.num([r_[0] for r_ in crows]), "lcl": rv.num([r_[1] for r_ in crows]),
              "ucl": rv.num([r_[2] for r_ in crows]), "pval": rv.num([r_[3] for r_ in crows]),
              "subgroup": rv.chr_([r_[4] for r_ in crows]), "var": rv.chr_([r_[5] for r_ in crows]),
              "var_label": rv.chr_([r_[6] for r_ in crows])})
    return RList([est, con], ["estimates", "contrasts"])


# -- rbmi -------------------------------------------------------------------------------------------------------
@r("set_vars", "rbmi::set_vars")
def set_vars(subjid="USUBJID", visit="VISIT", outcome="CHANGE", group="GROUP", covariates=NULL, strata=NULL,
             strategy="strategy"):
    return RList([_str1(subjid), _str1(visit), _str1(outcome), _str1(group), rv.strs(covariates), rv.strs(strata)],
                 ["subjid", "visit", "outcome", "group", "covariates", "strata"])


@r("method_condmean", "rbmi::method_condmean")
def method_condmean(covariance="us", threshold=0.01, same_cov=True, REML=True, type="bootstrap", n_samples=None):
    return RList([_str1(type, "bootstrap")], ["type"])


class RbmiDraws:
    r_class = ("draws",)

    def __init__(self, data, vars_, method, fit, meta):
        self.data = data
        self.vars = vars_
        self.method = method
        self.fit = fit
        self.meta = meta


@r("draws", "rbmi::draws")
def draws(data, data_ice=NULL, vars=NULL, method=NULL, ncores=1, quiet=False):
    vd = _vars(vars)
    d = as_df(data)
    des, meta = M.make_design(d, vd["outcome"][0], vd["group"][0], vd["visit"][0], vd["subjid"][0],
                              vd.get("covariates", []))
    f = M.fit(des)
    return RbmiDraws(d, vd, method, f, meta)


class RbmiImpute:
    r_class = ("imputation",)

    def __init__(self, draws_obj, references):
        self.draws = draws_obj
        self.references = references


@r("impute", "rbmi::impute")
def impute(draws, references=NULL, update_strategy=NULL, strategies=NULL):
    return RbmiImpute(draws, rv.named_strs(references))


@r("ancova", "rbmi::ancova")
def rbmi_ancova(data, vars, visits=NULL, weights="counterfactual"):
    raise RError("rbmi::ancova is used through analyse()")


class RbmiAnalysis:
    r_class = ("analysis",)

    def __init__(self, estimates, jack):
        self.estimates = estimates  # {parameter: value}
        self.jack = jack  # {parameter: [leave-one-out values]}


def _complete(dr: RbmiDraws, beta=None, drop=None):
    """Every subject at every visit: the observed values, the missing ones at
    their conditional mean (MAR: no intercurrent events given)."""
    d = dr.fit.design
    meta = dr.meta
    if getattr(dr, "plan", None) is None:
        dr.plan = M.impute_plan(dr.fit, meta)
    imp = M.conditional_impute(dr.fit, meta, beta, dr.plan)
    visits = meta["visits"]
    subs = list(dict.fromkeys(meta["subs"]))
    T = len(visits)
    Y = np.full((len(subs), T), np.nan)
    for i in range(len(d.y)):
        Y[int(d.subj[i]), int(d.visit[i])] = d.y[i]
    for (s, t), v in imp.items():
        Y[s, t] = v
    if drop is not None:
        Y = np.delete(Y, drop, axis=0)
    return Y


def _subject_covariates(dr: RbmiDraws):
    """Per subject: group and covariates (from the first row of each subject)."""
    vd = dr.vars
    data = dr.meta["data"]
    subs = as_character(data.col(vd["subjid"][0])).a
    first = {}
    for i, s in enumerate(subs):
        first.setdefault(s, i)
    order = list(dict.fromkeys(subs))
    idx = [first[s] for s in order]
    sub = data.take(idx)
    return sub


def _ancova_visits(Y, sub: DF, vd, arms):
    """rbmi::ancova: at each visit, lm(outcome ~ group + covariates); the treatment
    effects and the least-squares means (counterfactual weights)."""
    grp = as_character(sub.col(vd["group"][0])).a
    cols = [np.ones(sub.nrow)]
    for a in arms[1:]:
        cols.append((grp == a).astype(float))
    for c in vd.get("covariates", []):
        v = sub.col(c)
        if v.t in ("num", "int"):
            cols.append(as_numeric(v).a.astype(float))
        else:
            lv = M.factor_levels(v)
            s = as_character(v).a
            for l in lv[1:]:
                cols.append((s == l).astype(float))
    X = np.column_stack(cols)
    xbar = X.mean(axis=0)
    out = {}
    for t in range(Y.shape[1]):
        y = Y[:, t]
        b, *_ = np.linalg.lstsq(X, y, rcond=None)
        out[t] = b, xbar
    return out


@r("analyse", "rbmi::analyse", ctx=False)
def analyse(imputations, fun=NULL, delta=NULL, *dots, vars=NULL, ncores=1):
    imp: RbmiImpute = imputations
    dr = imp.draws
    vd = dr.vars
    arms = dr.meta["arms"]
    visits = dr.meta["visits"]
    sub = _subject_covariates(dr)

    def params(Y, s):
        res = _ancova_visits(Y, s, vd, arms)
        out = {}
        for t, (b, xbar) in res.items():
            v = visits[t]
            base = float(xbar @ b - sum(xbar[1:len(arms)] * b[1:len(arms)]))
            out[f"lsm_ref_{v}"] = base
            for k, a in enumerate(arms[1:], start=1):
                suffix = v if len(arms) == 2 else f"{a}_{v}"
                out[f"trt_{suffix}"] = float(b[k])
                out[f"lsm_alt_{suffix}"] = base + float(b[k])
        return out

    est = params(_complete(dr), sub)
    jack = {k: [] for k in est}
    if _str1(dr.method.get("type"), "bootstrap") == "jackknife":
        # leave one subject out: beta re-estimated (GLS, covariance at the full-data
        # estimate), the others' missing values re-imputed, ANCOVA refitted
        f = dr.fit
        d = f.design
        W = {pat: np.linalg.inv(f.sigma[np.ix_(pat, pat)]) for pat in f.patterns}
        XtWX = np.linalg.inv(f.vcov)
        XtWy = XtWX @ f.beta
        contrib = {}
        for pat, (Xs, ys, sids, *_rest) in f.patterns.items():
            Wp = W[pat]
            for k, s in enumerate(sids):
                A = Xs[k].T @ Wp @ Xs[k]
                bvec = Xs[k].T @ Wp @ ys[k]
                contrib[s] = (A, bvec)
        n = d.n_subj
        for s in range(n):
            A, bvec = contrib[s]
            beta_s = np.linalg.solve(XtWX - A, XtWy - bvec)
            Y = _complete(dr, beta_s, drop=s)
            ps = params(Y, sub.take([i for i in range(sub.nrow) if i != s]))
            for k2, v in ps.items():
                jack[k2].append(v)
    return RbmiAnalysis(est, jack)


class RbmiPool:
    r_class = ("pool",)

    def __init__(self, rows):
        self.rows = rows

    def as_data_frame(self):
        return DF({"parameter": rv.chr_([r_[0] for r_ in self.rows]), "est": rv.num([r_[1] for r_ in self.rows]),
                   "se": rv.num([r_[2] for r_ in self.rows]), "lci": rv.num([r_[3] for r_ in self.rows]),
                   "uci": rv.num([r_[4] for r_ in self.rows]), "pval": rv.num([r_[5] for r_ in self.rows])})


@r("pool", "rbmi::pool")
def pool(results, conf_level=0.95, alternative="two.sided", type="percentile"):
    res: RbmiAnalysis = results
    z = float(sps.norm.ppf(1 - (1 - _num1(conf_level, 0.95)) / 2))
    rows = []
    for k, est in res.estimates.items():
        js = np.array(res.jack.get(k, []))
        if len(js) > 1:
            n = len(js)
            se = math.sqrt((n - 1) / n * float(np.sum((js - js.mean()) ** 2)))
        else:
            se = float("nan")
        p = float(2 * (1 - sps.norm.cdf(abs(est / se)))) if se and se == se and se > 0 else float("nan")
        rows.append((k, est, se, est - z * se, est + z * se, p))
    return RbmiPool(rows)


__all__ = ["MMRMResult"]
