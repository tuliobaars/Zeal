# SPDX-License-Identifier: MIT
"""Mixed models for repeated measures (tern.mmrm) and reference-based
multiple imputation with conditional means (rbmi), on numpy and scipy.

fit(): REML with an unstructured covariance across visits (Cholesky
parametrisation, L-BFGS-B), subjects grouped by their pattern of observed
visits. Least-squares means per arm and visit as emmeans does with
``weights = "equal"`` (factor covariates averaged with equal weights,
numeric ones at their mean). Degrees of freedom: Satterthwaite's, as mmrm
(the gradient of each contrast's variance in the covariance parameters, and
their asymptotic covariance from the REML Hessian, by finite differences).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from scipy import optimize
from scipy import stats as sps


@dataclass
class Design:
    y: np.ndarray  # n_obs
    X: np.ndarray  # n_obs x p
    subj: np.ndarray  # subject index per obs
    visit: np.ndarray  # visit index per obs
    names: list
    n_visits: int
    n_subj: int


@dataclass
class MMRMFit:
    beta: np.ndarray
    vcov: np.ndarray
    sigma: np.ndarray  # T x T
    theta: np.ndarray
    design: Design
    loglik: float
    patterns: dict = field(default_factory=dict)


def _chol(theta, T):
    L = np.zeros((T, T))
    k = 0
    for i in range(T):
        for j in range(i + 1):
            L[i, j] = math.exp(theta[k]) if i == j else theta[k]
            k += 1
    return L


def _patterns(d: Design):
    """{pattern (visit tuple): (X blocks n_s x t x p, y blocks n_s x t, subject ids)}."""
    by_subj: dict = {}
    for i in range(len(d.y)):
        by_subj.setdefault(int(d.subj[i]), []).append(i)
    groups: dict = {}
    for s, idx in by_subj.items():
        idx = sorted(idx, key=lambda i: d.visit[i])
        pat = tuple(int(d.visit[i]) for i in idx)
        groups.setdefault(pat, []).append((s, idx))
    out = {}
    for pat, items in groups.items():
        Xs = np.stack([d.X[idx] for _, idx in items])
        ys = np.stack([d.y[idx] for _, idx in items])
        # sufficient statistics: the likelihood needs only these cross-products
        A = np.einsum("nti,nuj->tuij", Xs, Xs)
        B = np.einsum("nti,nu->tui", Xs, ys)
        C = np.einsum("nt,nu->tu", ys, ys)
        out[pat] = (Xs, ys, [s for s, _ in items], A, B, C)
    return out


def _parts(sigma, patterns, p):
    XtWX = np.zeros((p, p))
    XtWy = np.zeros(p)
    yWy = 0.0
    logdet = 0.0
    for pat, (Xs, ys, _, A, B, C) in patterns.items():
        idx = list(pat)
        S = sigma[np.ix_(idx, idx)]
        try:
            Li = np.linalg.cholesky(S)
        except np.linalg.LinAlgError:
            return None
        W = np.linalg.inv(S)
        n = Xs.shape[0]
        logdet += n * 2 * np.log(np.diag(Li)).sum()
        XtWX += np.einsum("tu,tuij->ij", W, A)
        XtWy += np.einsum("tu,tui->i", W, B)
        yWy += float(np.einsum("tu,tu->", W, C))
    return XtWX, XtWy, yWy, logdet


def _reml(theta, T, patterns, p):
    L = _chol(theta, T)
    sigma = L @ L.T
    parts = _parts(sigma, patterns, p)
    if parts is None:
        return 1e12
    XtWX, XtWy, yWy, logdet = parts
    try:
        cX = np.linalg.cholesky(XtWX)
    except np.linalg.LinAlgError:
        return 1e12
    try:
        beta = np.linalg.solve(XtWX, XtWy)
    except np.linalg.LinAlgError:
        return 1e12
    q = yWy - 2 * beta @ XtWy + beta @ XtWX @ beta
    return 0.5 * (logdet + q + 2 * np.log(np.diag(cX)).sum())


def fit(d: Design, theta0=None) -> MMRMFit:
    T = d.n_visits
    p = d.X.shape[1]
    patterns = _patterns(d)
    if theta0 is None:
        # start: residual variance of OLS, independent visits
        b, *_ = np.linalg.lstsq(d.X, d.y, rcond=None)
        res = d.y - d.X @ b
        sd = float(np.std(res)) or 1.0
        theta0 = []
        for i in range(T):
            for j in range(i + 1):
                theta0.append(math.log(sd) if i == j else 0.0)
        theta0 = np.array(theta0)
    r = optimize.minimize(_reml, theta0, args=(T, patterns, p), method="L-BFGS-B",
                          options={"maxiter": 500, "ftol": 1e-12, "gtol": 1e-7})
    L = _chol(r.x, T)
    sigma = L @ L.T
    XtWX, XtWy, yWy, logdet = _parts(sigma, patterns, p)
    vcov = np.linalg.inv(XtWX)
    beta = vcov @ XtWy
    return MMRMFit(beta, vcov, sigma, r.x, d, -float(r.fun), patterns)


# -- design from a data frame -------------------------------------------------------------------------
def factor_levels(v):
    from . import vec as rv
    if v.t == "fct":
        present = set(rv.as_character(v).where(~v.na).to_list())
        return [l for l in v.levels if l in present]
    return rv.levels_of(v)


def make_design(df, response, arm, visit, subject, covariates):
    """response ~ covariates + arm * visit (tern.mmrm's default formula)."""
    from . import vec as rv
    y = rv.as_numeric(df.col(response)).a.astype(float)
    ok = ~np.isnan(y)
    cols_needed = [arm, visit, subject] + list(covariates)
    for c in cols_needed:
        ok &= ~df.col(c).na
    d = df.where(ok)
    y = y[ok]
    armv = rv.as_character(d.col(arm)).a
    visv = rv.as_character(d.col(visit)).a
    arms = factor_levels(d.col(arm))
    visits = factor_levels(d.col(visit))
    subs = rv.as_character(d.col(subject)).a
    subj_ids = {s: i for i, s in enumerate(dict.fromkeys(subs))}
    cols = [np.ones(len(y))]
    names = ["(Intercept)"]
    cov_info = []
    for c in covariates:
        v = d.col(c)
        if v.t in ("num", "int"):
            x = rv.as_numeric(v).a.astype(float)
            cols.append(x)
            names.append(c)
            cov_info.append(("num", c, float(np.mean(x)), None))
        else:
            lv = factor_levels(v)
            s = rv.as_character(v).a
            for l in lv[1:]:
                cols.append((s == l).astype(float))
                names.append(f"{c}{l}")
            cov_info.append(("fct", c, None, lv))
    for a in arms[1:]:
        cols.append((armv == a).astype(float))
        names.append(f"{arm}{a}")
    for v_ in visits[1:]:
        cols.append((visv == v_).astype(float))
        names.append(f"{visit}{v_}")
    for a in arms[1:]:
        for v_ in visits[1:]:
            cols.append(((armv == a) & (visv == v_)).astype(float))
            names.append(f"{arm}{a}:{visit}{v_}")
    X = np.column_stack(cols)
    vidx = np.array([visits.index(v_) for v_ in visv])
    sidx = np.array([subj_ids[s] for s in subs])
    des = Design(y, X, sidx, vidx, names, len(visits), len(subj_ids))
    meta = dict(arms=arms, visits=visits, cov_info=cov_info, arm=arm, visit=visit, armv=armv, visv=visv, subs=subs,
                data=d)
    return des, meta


def _cov_beta(f: MMRMFit, theta):
    L = _chol(theta, f.design.n_visits)
    parts = _parts(L @ L.T, f.patterns, f.design.X.shape[1])
    if parts is None:
        return None
    try:
        return np.linalg.inv(parts[0])
    except np.linalg.LinAlgError:
        return None


def _theta_cov(f: MMRMFit):
    """The asymptotic covariance of the covariance parameters: the inverse
    Hessian of the REML objective (-log likelihood) at the optimum."""
    if getattr(f, "_acov", None) is not None:
        return f._acov
    th = f.theta
    k = len(th)
    p = f.design.X.shape[1]
    T = f.design.n_visits
    h = 1e-4
    fx = lambda t: _reml(t, T, f.patterns, p)  # noqa: E731
    H = np.zeros((k, k))
    f0 = fx(th)
    for i in range(k):
        for j in range(i, k):
            ei = np.zeros(k)
            ej = np.zeros(k)
            ei[i] = h
            ej[j] = h
            if i == j:
                H[i, i] = (fx(th + ei) - 2 * f0 + fx(th - ei)) / h ** 2
            else:
                H[i, j] = H[j, i] = (fx(th + ei + ej) - fx(th + ei - ej) - fx(th - ei + ej) + fx(th - ei - ej)) / (4 * h * h)
    f._acov = np.linalg.pinv(H)
    return f._acov


def satterthwaite_df(f: MMRMFit, Lrow):
    """Satterthwaite's degrees of freedom of the contrast L beta, as mmrm
    computes them: 2 v^2 / (g' A g), v = L C(theta) L', g its gradient in the
    covariance parameters, A their asymptotic covariance."""
    th = f.theta
    fallback = float(max(f.design.n_subj - np.linalg.matrix_rank(f.design.X), 1))
    v = float(Lrow @ f.vcov @ Lrow)
    if getattr(f, "_dC", None) is None:
        # the derivatives of C(theta) = (X'WX)^-1, once per fit
        h = 1e-5
        f._dC = []
        for i in range(len(th)):
            e = np.zeros(len(th))
            e[i] = h
            a, b = _cov_beta(f, th + e), _cov_beta(f, th - e)
            if a is None or b is None:
                f._dC = False  # a degenerate fit (e.g. a tiny subgroup): no Satterthwaite
                break
            f._dC.append((a - b) / (2 * h))
    if f._dC is False:
        return fallback
    g = np.array([float(Lrow @ d @ Lrow) for d in f._dC])
    den = float(g @ _theta_cov(f) @ g)
    if not np.isfinite(den):
        return fallback
    if den <= 0:
        return fallback
    return max(1.0, 2 * v * v / den)


def lsmeans(f: MMRMFit, meta, conf_level=0.95):
    """{(arm, visit): dict(estimate, se, df, lcl, ucl, n)} and contrasts vs the first arm."""
    names = f.design.names
    arms, visits = meta["arms"], meta["visits"]
    out, contr = {}, {}
    t_cache = {}
    Ls = {}
    for a in arms:
        for v in visits:
            L = np.zeros(len(names))
            L[0] = 1.0
            k = 1
            for kind, c, mean, lv in meta["cov_info"]:
                if kind == "num":
                    L[k] = mean
                    k += 1
                else:
                    for _ in lv[1:]:
                        L[k] = 1.0 / len(lv)
                        k += 1
            for i, nm in enumerate(names):
                if nm == f"{meta['arm']}{a}":
                    L[i] = 1.0
                if nm == f"{meta['visit']}{v}":
                    L[i] = 1.0
                if nm == f"{meta['arm']}{a}:{meta['visit']}{v}":
                    L[i] = 1.0
            Ls[(a, v)] = L
            n = int(((meta["armv"] == a) & (meta["visv"] == v)).sum())
            df = satterthwaite_df(f, L)
            est = float(L @ f.beta)
            se = float(math.sqrt(L @ f.vcov @ L))
            tq = float(sps.t.ppf(1 - (1 - conf_level) / 2, df))
            out[(a, v)] = dict(estimate=est, se=se, df=df, lcl=est - tq * se, ucl=est + tq * se, n=n)
    ref = arms[0]
    for a in arms[1:]:
        for v in visits:
            c = Ls[(a, v)] - Ls[(ref, v)]
            est = float(c @ f.beta)
            se = float(math.sqrt(c @ f.vcov @ c))
            df = satterthwaite_df(f, c)
            tq = float(sps.t.ppf(1 - (1 - conf_level) / 2, df))
            tstat = est / se
            p = float(2 * (1 - sps.t.cdf(abs(tstat), df)))
            ref_est = out[(ref, v)]["estimate"]
            contr[(a, v)] = dict(estimate=est, se=se, df=df, lcl=est - tq * se, ucl=est + tq * se, t_stat=tstat,
                                 p_value=p, relative_reduc=est / ref_est * -1 if ref_est else float("nan"),
                                 relative_increase=est / ref_est if ref_est else float("nan"))
    return out, contr


# -- rbmi: conditional mean imputation ---------------------------------------------------------------------
def impute_plan(f: MMRMFit, meta):
    """What conditional imputation needs per incomplete subject, computed once:
    (subject, full design rows, observed / missing visits, observed values,
    S_mo S_oo^-1)."""
    d = f.design
    T = d.n_visits
    rows = {}
    for i in range(len(d.y)):
        rows.setdefault(int(d.subj[i]), {})[int(d.visit[i])] = i
    visits = meta["visits"]
    names = d.names
    vis_cols = {t: [k for k, nm in enumerate(names) if nm == f"{meta['visit']}{visits[t]}"] for t in range(T)}
    vis_all = [k for k, nm in enumerate(names) if nm.startswith(meta["visit"]) and ":" not in nm]
    inter = []
    for k, nm in enumerate(names):
        if ":" in nm:
            arm_part, vis_part = nm.split(":")
            inter.append((k, names.index(arm_part) if arm_part in names else None,
                          next(t for t in range(T) if vis_part == f"{meta['visit']}{visits[t]}")))
    plan = []
    for s, obs in rows.items():
        if len(obs) == T:
            continue
        base = d.X[next(iter(obs.values()))].copy()
        full = np.tile(base, (T, 1))
        full[:, vis_all] = 0.0
        for t in range(T):
            full[t, vis_cols[t]] = 1.0
            for k, ak, vt in inter:
                full[t, k] = (base[ak] if ak is not None else 0.0) if vt == t else 0.0
        o = sorted(obs)
        m = [t for t in range(T) if t not in obs]
        yo = np.array([d.y[obs[t]] for t in o])
        K = f.sigma[np.ix_(m, o)] @ np.linalg.inv(f.sigma[np.ix_(o, o)]) if o else np.zeros((len(m), 0))
        plan.append((s, full, o, m, yo, K))
    return plan


def conditional_impute(f: MMRMFit, meta, beta=None, plan=None):
    """The data completed with E[y_missing | y_observed] under MAR: {(subject, visit): value}."""
    beta = f.beta if beta is None else beta
    plan = plan if plan is not None else impute_plan(f, meta)
    out = {}
    for s, full, o, m, yo, K in plan:
        mu = full @ beta
        cond = mu[m] + (K @ (yo - mu[o]) if o else 0.0)
        for t, val in zip(m, np.atleast_1d(cond)):
            out[(s, t)] = float(val)
    return out


def _conditional_impute_slow(f: MMRMFit, meta, beta=None):
    """(reference implementation, kept for the tests)"""
    beta = f.beta if beta is None else beta
    d = f.design
    T = d.n_visits
    sigma = f.sigma
    # every subject's full design rows: rebuild from the observed rows (arm and covariates are per subject)
    rows = {}
    for i in range(len(d.y)):
        rows.setdefault(int(d.subj[i]), {})[int(d.visit[i])] = i
    imputed = {}
    visits = meta["visits"]
    names = d.names
    for s, obs in rows.items():
        if len(obs) == T:
            continue
        any_i = next(iter(obs.values()))
        base = d.X[any_i].copy()
        # strip visit and arm:visit columns, rebuild per visit
        full_X = []
        for t in range(T):
            x = base.copy()
            for k, nm in enumerate(names):
                if nm.startswith(meta["visit"]) and ":" not in nm:
                    x[k] = 1.0 if nm == f"{meta['visit']}{visits[t]}" else 0.0
                if ":" in nm:
                    arm_part, vis_part = nm.split(":")
                    armflag = base[names.index(arm_part)] if arm_part in names else 0.0
                    x[k] = armflag if vis_part == f"{meta['visit']}{visits[t]}" else 0.0
            full_X.append(x)
        full_X = np.array(full_X)
        mu = full_X @ beta
        o = sorted(obs)
        m = [t for t in range(T) if t not in obs]
        yo = np.array([d.y[obs[t]] for t in o])
        S_oo = sigma[np.ix_(o, o)]
        S_mo = sigma[np.ix_(m, o)]
        cond = mu[m] + S_mo @ np.linalg.solve(S_oo, yo - mu[o]) if o else mu[m]
        for t, val in zip(m, cond):
            imputed[(s, t)] = float(val)
    return imputed


__all__ = ["Design", "MMRMFit", "fit", "make_design", "lsmeans", "conditional_impute"]
