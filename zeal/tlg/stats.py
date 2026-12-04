# SPDX-License-Identifier: MIT
"""The statistics behind the tern analyses, on numpy arrays.

Kaplan-Meier as survival::survfit() (Greenwood variance, "plain" confidence
limits, medians and quantiles with survival's rule for a curve that is flat
at the probability), log-rank (stratified) and Cox regression (Efron ties)
via statsmodels, the binomial intervals of tern (Wald with and without
continuity correction, Wilson, Clopper-Pearson, Agresti-Coull, Jeffreys),
differences of proportions (Wald, CMH weights), the chi-squared and
Cochran-Mantel-Haenszel tests, odds ratios (logistic regression; exact
conditional likelihood for strata, as survival::clogit(method = "exact")),
linear models with emmeans-style least-squares means, and Poisson models.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy import optimize
from scipy import stats as sps
from scipy.special import gammaln


def z_of(conf_level=0.95):
    return float(sps.norm.ppf(1 - (1 - conf_level) / 2))


# -- Kaplan-Meier ----------------------------------------------------------------------------
@dataclass
class KM:
    time: np.ndarray  # distinct times (events or censorings)
    n_risk: np.ndarray
    n_event: np.ndarray
    n_censor: np.ndarray
    surv: np.ndarray
    std_err: np.ndarray  # of S (Greenwood)
    lower: np.ndarray
    upper: np.ndarray


def km(time, event, conf_level=0.95, conf_type="plain") -> KM:
    time = np.asarray(time, float)
    event = np.asarray(event, bool)
    ok = ~np.isnan(time)
    time, event = time[ok], event[ok]
    ut = np.unique(time)
    n_risk = np.array([(time >= t).sum() for t in ut], float)
    n_event = np.array([((time == t) & event).sum() for t in ut], float)
    n_cens = np.array([((time == t) & ~event).sum() for t in ut], float)
    with np.errstate(divide="ignore", invalid="ignore"):
        s = np.cumprod(1 - n_event / n_risk)
        gw = np.cumsum(np.where(n_risk - n_event > 0, n_event / (n_risk * (n_risk - n_event)), 0.0))
    se_log = np.sqrt(gw)  # std.err of log S (survfit's std.err)
    z = z_of(conf_level)
    if conf_type == "plain":
        se = s * se_log
        lo = np.clip(s - z * se, 0, 1)
        hi = np.clip(s + z * se, 0, 1)
    elif conf_type == "log":
        se = s * se_log
        with np.errstate(divide="ignore", invalid="ignore"):
            lo = np.exp(np.log(s) - z * se_log)
            hi = np.minimum(np.exp(np.log(s) + z * se_log), 1)
    else:  # log-log
        se = s * se_log
        with np.errstate(divide="ignore", invalid="ignore"):
            ll = np.log(-np.log(s))
            sel = se_log / np.abs(np.log(s))
            lo = np.exp(-np.exp(ll + z * sel))
            hi = np.exp(-np.exp(ll - z * sel))
    return KM(ut, n_risk, n_event, n_cens, s, se, lo, hi)


def _km_quantile_curve(times, surv, p, tol=np.sqrt(np.finfo(float).eps)):
    """survival's quantile rule: the first time the curve is <= 1 - p; when it
    equals 1 - p on an interval, the midpoint to the next time it drops."""
    target = 1 - p
    below = np.nonzero(surv <= target + tol)[0]
    if not len(below):
        return float("nan")
    i = below[0]
    if abs(surv[i] - target) < tol:
        nxt = np.nonzero(surv < target - tol)[0]
        if len(nxt):
            return (times[i] + times[nxt[0]]) / 2
        return times[i]  # R: stays at the upper end? survival returns the time itself
    return float(times[i])


def km_quantile(k: KM, p=0.5):
    """(estimate, lower, upper) of the p-th quantile of survival time."""
    ev = k.n_event > 0
    t = k.time[ev]
    s = k.surv[ev]
    lo = k.lower[ev]
    hi = k.upper[ev]
    est = _km_quantile_curve(t, s, p)
    # the lower band crosses first: the lower limit of the time; the upper band, the upper
    lower = _km_quantile_curve(t, lo, p)
    upper = _km_quantile_curve(t, hi, p)
    return est, lower, upper


def km_at(k: KM, tp):
    """S(tp), its standard error, the number at risk at tp, CI."""
    idx = np.nonzero(k.time <= tp)[0]
    if not len(idx):
        return 1.0, 0.0, int(k.n_risk[0]) if len(k.n_risk) else 0, 1.0, 1.0
    i = idx[-1]
    # survfit summary(times=): the number at risk at tp is the count with time >= tp
    later = np.nonzero(k.time >= tp)[0]
    nr = int(k.n_risk[later[0]]) if len(later) else 0
    return float(k.surv[i]), float(k.std_err[i]), nr, float(k.lower[i]), float(k.upper[i])


# -- log-rank and Cox --------------------------------------------------------------------------
def logrank(time, event, group, strata=None):
    """Chi-squared statistic and p-value of the (stratified) log-rank test."""
    from statsmodels.duration.survfunc import survdiff
    time = np.asarray(time, float)
    event = np.asarray(event, float)
    group = np.asarray(group)
    if strata is not None:
        stat, p = survdiff(time, event, group, strata=np.asarray(strata))
    else:
        stat, p = survdiff(time, event, group)
    return float(stat), float(p)


def coxph(time, event, X, strata=None, ties="efron", conf_level=0.95):
    """Cox proportional hazards: (coef, se, hr, lcl, ucl, wald p) per column of X,
    the model's log-likelihood and the fitted object."""
    from statsmodels.duration.hazard_regression import PHReg
    X = np.asarray(X, float)
    if X.ndim == 1:
        X = X[:, None]
    mod = PHReg(np.asarray(time, float), X, status=np.asarray(event, float), ties=ties,
                strata=None if strata is None else np.asarray(strata))
    res = mod.fit(disp=False)
    z = z_of(conf_level)
    coef = np.asarray(res.params)
    se = np.asarray(res.bse)
    out = []
    for b, s_ in zip(coef, se):
        p = 2 * (1 - sps.norm.cdf(abs(b / s_))) if s_ > 0 else float("nan")
        out.append(dict(coef=float(b), se=float(s_), hr=math.exp(b), lcl=math.exp(b - z * s_), ucl=math.exp(b + z * s_),
                        pval=float(p)))
    return out, res


def cox_lrt_p(time, event, X_full, X_reduced, strata=None, ties="efron"):
    """Likelihood ratio test between nested Cox models."""
    from statsmodels.duration.hazard_regression import PHReg
    st = None if strata is None else np.asarray(strata)
    f = PHReg(np.asarray(time, float), np.asarray(X_full, float), status=np.asarray(event, float), ties=ties, strata=st).fit(disp=False)
    if X_reduced is None or np.asarray(X_reduced).shape[1] == 0:
        ll0 = PHReg(np.asarray(time, float), np.zeros((len(time), 1)), status=np.asarray(event, float), ties=ties,
                    strata=st).loglike(np.zeros(1))
    else:
        ll0 = PHReg(np.asarray(time, float), np.asarray(X_reduced, float), status=np.asarray(event, float), ties=ties,
                    strata=st).fit(disp=False).llf
    stat = 2 * (f.llf - ll0)
    df = np.asarray(X_full).shape[1] - (0 if X_reduced is None else np.asarray(X_reduced).shape[1])
    return float(1 - sps.chi2.cdf(stat, df))


# -- proportions ----------------------------------------------------------------------------------
PROP_METHOD_LABEL = {
    "waldcc": "Wald, with correction", "wald": "Wald, without correction", "clopper-pearson": "Clopper-Pearson",
    "wilson": "Wilson", "wilsonc": "Wilson, with correction", "agresti-coull": "Agresti-Coull",
    "jeffreys": "Jeffreys", "strat_wilson": "Stratified Wilson", "strat_wilsonc": "Stratified Wilson, with correction",
}


def prop_ci(x, n, method="waldcc", conf_level=0.95):
    if n == 0:
        return float("nan"), float("nan")
    p = x / n
    z = z_of(conf_level)
    a = 1 - conf_level
    if method in ("wald", "waldcc"):
        cc = 1 / (2 * n) if method == "waldcc" else 0.0
        se = math.sqrt(p * (1 - p) / n)
        return max(0.0, p - z * se - cc), min(1.0, p + z * se + cc)
    if method == "clopper-pearson":
        lo = 0.0 if x == 0 else float(sps.beta.ppf(a / 2, x, n - x + 1))
        hi = 1.0 if x == n else float(sps.beta.ppf(1 - a / 2, x + 1, n - x))
        return lo, hi
    if method in ("wilson", "wilsonc"):
        if method == "wilson":
            den = 1 + z * z / n
            c = (p + z * z / (2 * n)) / den
            h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
            return max(0.0, c - h), min(1.0, c + h)
        # prop.test(correct = TRUE)
        yates = min(0.5, abs(x - n * p))
        z22n = z * z / (2 * n)
        p_c = p + 0.5 / n
        p_u = (p_c + z22n + z * math.sqrt(p_c * (1 - p_c) / n + z22n / (2 * n))) / (1 + 2 * z22n) if p_c < 1 else 1.0
        p_c = p - 0.5 / n
        p_l = (p_c + z22n - z * math.sqrt(p_c * (1 - p_c) / n + z22n / (2 * n))) / (1 + 2 * z22n) if p_c > 0 else 0.0
        del yates
        return max(0.0, p_l), min(1.0, p_u)
    if method == "agresti-coull":
        nt = n + z * z
        pt = (x + z * z / 2) / nt
        h = z * math.sqrt(pt * (1 - pt) / nt)
        return max(0.0, pt - h), min(1.0, pt + h)
    if method == "jeffreys":
        lo = 0.0 if x == 0 else float(sps.beta.ppf(a / 2, x + 0.5, n - x + 0.5))
        hi = 1.0 if x == n else float(sps.beta.ppf(1 - a / 2, x + 0.5, n - x + 0.5))
        return lo, hi
    raise ValueError(f"unknown method {method}")


def prop_diff_wald(x1, n1, x2, n2, conf_level=0.95, correct=True):
    """Difference p1 - p2 with the Wald interval (continuity correction: tern's waldcc)."""
    p1, p2 = x1 / n1, x2 / n2
    d = p1 - p2
    se = math.sqrt(p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2)
    cc = 0.5 * (1 / n1 + 1 / n2) if correct else 0.0
    z = z_of(conf_level)
    return d, max(-1.0, d - z * se - cc), min(1.0, d + z * se + cc)


def prop_diff_cmh(rsp, grp, strata, conf_level=0.95):
    """tern::prop_diff_cmh(): CMH-weighted difference (grp True minus False)."""
    rsp = np.asarray(rsp, bool)
    grp = np.asarray(grp, bool)
    strata = np.asarray(strata)
    num = 0.0
    wsum = 0.0
    var = 0.0
    for s in np.unique(strata):
        m = strata == s
        a = rsp[m & grp]
        b = rsp[m & ~grp]
        n1, n2 = len(a), len(b)
        if n1 == 0 or n2 == 0:
            continue
        p1, p2 = a.mean(), b.mean()
        w = n1 * n2 / (n1 + n2)
        num += w * (p1 - p2)
        wsum += w
        var += w * w * (p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2)
    if wsum == 0:
        return float("nan"), float("nan"), float("nan")
    d = num / wsum
    se = math.sqrt(var) / wsum
    z = z_of(conf_level)
    return d, d - z * se, d + z * se


def chisq_2x2(x1, n1, x2, n2):
    """prop.test(correct = FALSE)'s p-value (Pearson's chi-squared)."""
    tab = np.array([[x1, n1 - x1], [x2, n2 - x2]], float)
    tot = tab.sum()
    exp = tab.sum(1, keepdims=True) * tab.sum(0, keepdims=True) / tot
    with np.errstate(divide="ignore", invalid="ignore"):
        stat = np.nansum((tab - exp) ** 2 / exp)
    return float(1 - sps.chi2.cdf(stat, 1))


def cmh_test(rsp, grp, strata):
    """mantelhaen.test(correct = FALSE) on 2 x 2 x K tables: the p-value."""
    rsp = np.asarray(rsp, bool)
    grp = np.asarray(grp, bool)
    strata = np.asarray(strata)
    num = 0.0
    var = 0.0
    for s in np.unique(strata):
        m = strata == s
        a = float((rsp & grp & m).sum())
        n1 = float((grp & m).sum())
        n2 = float((~grp & m).sum())
        m1 = float((rsp & m).sum())
        t = n1 + n2
        if t < 2:
            continue
        num += a - n1 * m1 / t
        var += n1 * n2 * m1 * (t - m1) / (t * t * (t - 1))
    if var == 0:
        return float("nan")
    stat = num * num / var
    return float(1 - sps.chi2.cdf(stat, 1))


def odds_ratio_glm(rsp, grp, conf_level=0.95):
    """glm(rsp ~ grp, binomial): the odds ratio of grp and its Wald interval."""
    rsp = np.asarray(rsp, float)
    grp = np.asarray(grp, float)
    a = ((rsp == 1) & (grp == 1)).sum()
    b = ((rsp == 0) & (grp == 1)).sum()
    c = ((rsp == 1) & (grp == 0)).sum()
    d = ((rsp == 0) & (grp == 0)).sum()
    if min(a, b, c, d) == 0:
        return float("nan"), float("nan"), float("nan")
    lor = math.log(a * d / (b * c))
    se = math.sqrt(1 / a + 1 / b + 1 / c + 1 / d)
    z = z_of(conf_level)
    return math.exp(lor), math.exp(lor - z * se), math.exp(lor + z * se)


def _lchoose(n, k):
    return gammaln(n + 1) - gammaln(k + 1) - gammaln(n - k + 1)


def odds_ratio_clogit(rsp, grp, strata, conf_level=0.95):
    """The conditional maximum likelihood odds ratio (exact, by strata), as
    survival::clogit(method = "exact") for a binary exposure."""
    rsp = np.asarray(rsp, bool)
    grp = np.asarray(grp, bool)
    strata = np.asarray(strata)
    tables = []
    for s in np.unique(strata):
        m = strata == s
        n1 = int((grp & m).sum())
        n0 = int((~grp & m).sum())
        mm = int((rsp & m).sum())
        a = int((rsp & grp & m).sum())
        lo, hi = max(0, mm - n0), min(n1, mm)
        if lo == hi:
            continue
        ks = np.arange(lo, hi + 1)
        w = _lchoose(n1, ks) + _lchoose(n0, mm - ks)
        tables.append((a, ks, w))
    if not tables:
        return float("nan"), float("nan"), float("nan")

    def negll(psi):
        ll = 0.0
        for a, ks, w in tables:
            t = w + psi * ks
            ll += psi * a - np.logaddexp.reduce(t)
        return -ll

    def info(psi):
        tot = 0.0
        for a, ks, w in tables:
            t = w + psi * ks
            p = np.exp(t - np.logaddexp.reduce(t))
            mu = (p * ks).sum()
            tot += (p * ks * ks).sum() - mu * mu
        return tot

    r = optimize.minimize_scalar(negll, bounds=(-20, 20), method="bounded", options={"xatol": 1e-10})
    psi = float(r.x)
    se = 1 / math.sqrt(info(psi))
    z = z_of(conf_level)
    return math.exp(psi), math.exp(psi - z * se), math.exp(psi + z * se)


# -- linear models -----------------------------------------------------------------------------------
@dataclass
class LM:
    coef: np.ndarray
    vcov: np.ndarray
    df_resid: int
    sigma: float
    names: list


def ols(X, y, names=None) -> LM:
    X = np.asarray(X, float)
    y = np.asarray(y, float)
    XtX_inv = np.linalg.pinv(X.T @ X)
    b = XtX_inv @ X.T @ y
    res = y - X @ b
    rank = np.linalg.matrix_rank(X)
    dfr = len(y) - rank
    s2 = float(res @ res / dfr) if dfr > 0 else float("nan")
    return LM(b, XtX_inv * s2, dfr, math.sqrt(s2) if s2 == s2 else s2, names or [])


def poisson_glm(X, y, offset=None):
    import statsmodels.api as sm
    m = sm.GLM(np.asarray(y, float), np.asarray(X, float), family=sm.families.Poisson(),
               offset=None if offset is None else np.asarray(offset, float))
    return m.fit()


def logistic(X, y):
    import statsmodels.api as sm
    return sm.Logit(np.asarray(y, float), np.asarray(X, float)).fit(disp=False, method="newton", maxiter=100)
