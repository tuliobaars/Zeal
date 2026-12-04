# SPDX-License-Identifier: MIT
"""Sample studies: six fictitious studies, one per disease area, built from
Zeal's synthetic patients (the R app's R/studies.R, in Python).

HORIZON-Lung (oncology), CARDIA-HF (cardiology), NEUROVISTA-AD (neurology),
RESOLVE-RA (immunology), CURE-B (infectious disease) and BALANCE-T2D
(metabolism). The profiles (zeal/library/studies.json) say what each study
is; ``study_apply()`` reshapes analysis-ready data into it:

    size         a random subset of the patients (the study's number)
    arms         the study's arms (rank order), re-randomised within STRATA1
                 with the allocation ratio (largest remainder)
    countries    about one per 10 patients: the study's core countries, then
                 a pool by region; region, race (by country / region) and
                 ethnicity (Hispanic share by region) follow
    IDs          STUDYID and USUBJID of the study (LUM-ONC-301, ONC301-...)
    population   age rescaled to the study's mean / SD (and range), the age
                 group at its cut-off, the share of women
    variables    STRATA1, STRATA2, BMRKR1, BMRKR2 become the disease's own
                 (levels and labels, e.g. histology, PD-L1 expression)
    endpoints    time to event: labels, event rate, treatment effects (events
                 censored later, or added); response: labels, responder
                 rate, effects (patients moved up or down a level)
    safety       adverse events: some events of a term removed in some arms,
                 then the terms and body systems of the disease
    measures     lab / vital sign and questionnaire effects growing to the
                 last visit
    disposition  patients with an event of the endpoint leave the study
                 (e.g. death), the others get a status and a reason by weight

Effects can be turned off or scaled ("none", "weaker", "designed",
"stronger"). ADSL's columns travel to every dataset. The result still meets
the app's data contract. The draws use R's generator (zeal.tlg.rng: R's
Mersenne-Twister, sample.int(), runif()) of the study's seed, a generator of
their own: nothing else's random numbers change.
"""
from __future__ import annotations

import functools
import hashlib
import json
import math

import numpy as np
import pandas as pd

from .paths import LIBRARY
from .tlg.rng import RRandom
from .compat import is_text

EFFECTS = {"none": 0.0, "weaker": 0.5, "designed": 1.0, "stronger": 1.5}
DEFAULT_SEED = 20250101
KNOWN_RACES = ["WHITE", "BLACK OR AFRICAN AMERICAN", "ASIAN", "AMERICAN INDIAN OR ALASKA NATIVE", "MULTIPLE",
               "NATIVE HAWAIIAN OR OTHER PACIFIC ISLANDER", "OTHER", "UNKNOWN"]
CARRIED = ["STUDYID", "AGE", "AGEGR1", "SEX", "RACE", "ETHNIC", "COUNTRY", "REGION1", "ARM", "ARMCD", "ACTARM",
           "ACTARMCD", "TRT01P", "TRT01A", "STRATA1", "STRATA2", "BMRKR1", "BMRKR2", "EOSSTT", "DCSREAS", "DTHFL", "DTHCAT"]


class StudyError(ValueError):
    pass


# ---- the profiles ----------------------------------------------------------------------------------

@functools.lru_cache(maxsize=1)
def study_spec() -> dict:
    """The study file: profiles, country pool, regions, race and ethnicity."""
    return json.loads((LIBRARY / "studies.json").read_text(encoding="utf-8"))


def spec_hash() -> str:
    return hashlib.sha1((LIBRARY / "studies.json").read_bytes()).hexdigest()[:16]


def studies() -> dict:
    """{id: profile} of the six studies, in order."""
    return study_spec()["profiles"]


def study_table() -> pd.DataFrame:
    """One row per study: id, title, study ID, area, phase, disease, drug, arms, patients."""
    p = studies()
    return pd.DataFrame({
        "id": list(p), "title": [x["title"] for x in p.values()], "study_id": [x["study_id"] for x in p.values()],
        "area": [x["area"] for x in p.values()], "phase": [x["phase"] for x in p.values()],
        "disease": [x["disease"] for x in p.values()], "drug": [x["drug"] for x in p.values()],
        "arms": [x["default_arms"] for x in p.values()], "patients": [x["patients"] for x in p.values()]})


def study_effects() -> dict:
    return dict(EFFECTS)


def _whole(x) -> bool:
    try:
        return float(x) == round(float(x)) and not isinstance(x, bool)
    except (TypeError, ValueError):
        return False


def study_settings(x) -> dict | None:
    """The settings of a sample study, completed and checked: None (no study),
    a study id ("oncology") or {id, arms, allocation, patients, effect, seed}."""
    if x is None or x is False or (isinstance(x, str) and not x):
        return None
    if isinstance(x, str):
        x = {"id": x}
    if not isinstance(x, dict) or x.get("id") is None:
        raise StudyError("study must be a study id or a dict with `id`.")
    profiles = studies()
    if not isinstance(x["id"], str) or x["id"] not in profiles:
        raise StudyError(f"Unknown sample study '{x['id']}': use one of {', '.join(profiles)}.")
    p = profiles[x["id"]]
    arms = x.get("arms")
    arms = p["default_arms"] if arms in (None, "") else arms
    if not _whole(arms) or not 1 <= int(float(arms)) <= len(p["arms"]):
        raise StudyError(f"study arms must be between 1 and {len(p['arms'])}.")
    allocation = x.get("allocation") or "design"
    if allocation not in ("design", "equal", "2:1"):
        raise StudyError('study allocation must be "design", "equal" or "2:1".')
    effect = x.get("effect") or "designed"
    if effect not in EFFECTS:
        raise StudyError(f"study effect must be one of: {', '.join(EFFECTS)}.")
    patients = x.get("patients")
    if patients is not None:
        if not _whole(patients) or float(patients) < 10:
            raise StudyError("study patients must be a whole number, at least 10.")
        patients = int(float(patients))
    seed = x.get("seed")
    seed = DEFAULT_SEED if seed is None else int(float(seed))
    return {"id": x["id"], "arms": int(float(arms)), "allocation": allocation, "patients": patients, "effect": effect, "seed": seed}


# ---- drawing (R's generator, R's algorithms) ------------------------------------------------------------

def allocate(w, n: int) -> list[int]:
    """Counts proportional to the weights, summing to n (largest remainder)."""
    w = [float(x) for x in w]
    tot = sum(w)
    raw = [x / tot * n for x in w]
    cnt = [math.floor(r) for r in raw]
    left = n - sum(cnt)
    if left > 0:
        order = sorted(range(len(w)), key=lambda i: -(raw[i] - cnt[i]))  # R's order(): stable
        for i in order[:left]:
            cnt[i] += 1
    return [int(c) for c in cnt]


def pick(rng: RRandom, ix, m):
    """A random subset of round(m) of ix (within 0 and len(ix))."""
    ix = list(ix)
    k = max(0, min(len(ix), int(_rround(m))))
    if not k:
        return []
    return [ix[j - 1] for j in rng.sample(len(ix), k)]


def _rround(x) -> float:
    return float(np.round(x))  # R's round(): half to even


def draw(rng: RRandom, w: dict):
    """One name drawn by weight (R: sample.int(n, 1, prob = w): the weights in
    decreasing order, then the first whose cumulated share passes a uniform)."""
    names = list(w)
    p = np.array([float(w[k]) for k in names])
    p = p / p.sum()
    order = sorted(range(len(p)), key=lambda i: -p[i])
    u = rng.unif_rand()
    mass = 0.0
    for i in order:
        mass += p[i]
        if u <= mass:
            return names[i]
    return names[order[-1]]


def countries(prof: dict, pool: dict, count: int) -> list[str]:
    """The study's countries: its core countries, then the pool by region (weighted round-robin)."""
    core = list(prof["countries"])
    if count <= len(core):
        return core[:count]
    out = list(core)
    queues = [[c for c in pool[r] if c not in out] for r in prof["extend"]]
    turn = [3, 2, 2, 1, 1]
    while True:
        added = False
        for q in range(len(queues)):
            for _ in range(turn[min(q, len(turn) - 1)]):
                if len(out) >= count or not queues[q]:
                    break
                out.append(queues[q].pop(0))
                added = True
        if not added or len(out) >= count:
            break
    return out


def signif(x, digits=4):
    """R's signif()."""
    def one(v):
        if v is None or (isinstance(v, float) and not math.isfinite(v)) or pd.isna(v) or v == 0:
            return v
        return float(np.round(v, digits - 1 - int(math.floor(math.log10(abs(v))))))
    if isinstance(x, (pd.Series, np.ndarray, list)):
        return np.array([one(float(v)) if not pd.isna(v) else np.nan for v in x], dtype=float)
    return one(x)


def _factor(values, levels, like: pd.Series | None = None) -> pd.Series:
    s = pd.Categorical([None if v is None or (isinstance(v, float) and v != v) else v for v in values], categories=list(levels))
    return pd.Series(s, index=like.index if like is not None else None)


def _set(x: pd.Series, rows, value) -> pd.Series:
    """x[rows] <- value, for text and factors alike (new levels added; unused dropped)."""
    rows = list(rows)
    vals = list(value) if isinstance(value, (list, tuple, np.ndarray, pd.Series)) else [value] * len(rows)
    if isinstance(x.dtype, pd.CategoricalDtype):
        y = x.astype(object).copy()
        y.iloc[rows] = vals
        lev = list(x.cat.categories) + [v for v in dict.fromkeys(vals) if v is not None and v not in list(x.cat.categories)]
        used = set(y.dropna())
        return pd.Series(pd.Categorical(y, categories=[l for l in lev if l in used]), index=x.index)
    y = x.copy()
    if len(rows):
        y.iloc[rows] = vals
    return y


def _labels(df, **kw):
    lab = dict(df.attrs.get("labels") or {})
    lab.update({k: v for k, v in kw.items() if v is not None})
    df.attrs["labels"] = lab


# ---- the reshaping ---------------------------------------------------------------------------------

def study_apply(result: dict, settings) -> dict:
    """The analysis-ready data ({"datasets", "meta"}) turned into a sample
    study: the datasets reshaped and meta["study"] (title, IDs, disease,
    design, arms, showcase effects)."""
    settings = study_settings(settings)
    if settings is None:
        return result
    return _reshape(result, settings, RRandom(settings["seed"]))


def _reshape(result: dict, settings: dict, rng: RRandom) -> dict:
    spec = study_spec()
    prof = spec["profiles"][settings["id"]]
    g = EFFECTS[settings["effect"]]
    ds = {k: v.copy() for k, v in result["datasets"].items()}
    for k, v in result["datasets"].items():
        ds[k].attrs = json.loads(json.dumps(v.attrs, default=str))
    adsl = ds.get("ADSL")
    if adsl is None or not len(adsl):
        raise StudyError("A sample study needs ADSL.")

    # ---- size: a random subset of the patients
    target = min(len(adsl), settings["patients"] or prof["patients"])
    if target < len(adsl):
        keep = sorted(pick(rng, range(len(adsl)), target))
        attrs = adsl.attrs
        adsl = adsl.iloc[keep].reset_index(drop=True)
        adsl.attrs = attrs
    n = len(adsl)
    old_id = [str(u) for u in adsl["USUBJID"]]

    # ---- arms: re-randomised within STRATA1, with the allocation ratio
    arms = [a for a in prof["arms"] if a["rank"] <= settings["arms"]]
    keys = [a["key"] for a in arms]
    by_key = {a["key"]: a for a in prof["arms"]}
    ratio = [1.0 if settings["allocation"] == "equal" else
             ((1.0 if a["key"] == prof["reference"] else 2.0) if settings["allocation"] == "2:1" else float(a.get("ratio") or 1))
             for a in arms]
    strata = [("(missing)" if v is None or (isinstance(v, float) and v != v) else str(v)) for v in
              (adsl["STRATA1"].astype(object) if "STRATA1" in adsl else ["all"] * n)]
    arm = [0] * n
    for st in dict.fromkeys(strata):
        ix = [i for i, s in enumerate(strata) if s == st]
        ix = [ix[j - 1] for j in rng.sample(len(ix), len(ix))]
        perm = rng.sample(len(keys), len(keys))
        cnt = allocate([ratio[p - 1] for p in perm], len(ix))
        seq = [p for p, c in zip(perm, cnt) for _ in range(c)]
        for i, a in zip(ix, seq):
            arm[i] = a
    key = [keys[a - 1] for a in arm]
    labels = [a["label"] for a in arms]

    def eff(spec_, k, kind="value"):
        if spec_ is None:
            return None
        a = by_key[k]
        v = spec_.get(k)
        st = 1.0
        if v is None and a.get("like") and spec_.get(a["like"]) is not None:
            v = spec_[a["like"]]
            st = a["strength"]
        if v is None:
            return None
        st = st * g
        return v ** st if kind == "k" else v * st

    arm_lab = [labels[a - 1] for a in arm]
    adsl["ARM"] = _factor(arm_lab, labels, adsl)
    adsl["ARMCD"] = _factor([k.upper() for k in key], [k.upper() for k in keys], adsl)
    adsl["ACTARM"] = _factor(arm_lab, labels, adsl)
    adsl["ACTARMCD"] = _factor([k.upper() for k in key], [k.upper() for k in keys], adsl)
    for v in ("TRT01P", "TRT01A", "TRT02P", "TRT02A"):
        if v in adsl:
            adsl[v] = _factor(arm_lab, labels, adsl)
    _labels(adsl, ARM="Description of Planned Arm", ARMCD="Planned Arm Code", ACTARM="Description of Actual Arm",
            ACTARMCD="Actual Arm Code")

    # ---- countries, region, race, ethnicity
    n_country = max(1, min(n, math.ceil(n / 10) + math.floor(rng.unif_rand() * 3)))
    ctry = countries(prof, spec["pool"], n_country)
    core = list(prof["countries"])
    core_min = min(prof["countries"].values())
    w = [prof["countries"][c] if c in prof["countries"] else core_min * 0.85 * 0.95 ** (q + 1 - len(core))
         for q, c in enumerate(ctry)]
    cnt = allocate(w, n)
    for i in [i for i, c in enumerate(cnt) if c == 0]:
        big = max(range(len(cnt)), key=lambda j: (cnt[j], -j))
        cnt[big] -= 1
        cnt[i] += 1
    country = [None] * n
    order = [j - 1 for j in rng.sample(n, n)]
    seq = [c for c, k in zip(ctry, cnt) for _ in range(k)]
    for i, c in zip(order, seq):
        country[i] = c
    region = [spec["regions"].get(c, "Other") for c in country]
    race = [draw(rng, spec["race"]["countries"].get(country[q]) or spec["race"]["regions"][region[q]]) for q in range(n)]
    adsl["COUNTRY"] = _factor(country, ctry, adsl)
    adsl["REGION1"] = _factor(region, sorted(set(region)), adsl)
    adsl["RACE"] = _factor(race, [r for r in KNOWN_RACES if r in race], adsl)
    _labels(adsl, REGION1="Geographic Region 1")
    if "ETHNIC" in adsl:
        u = rng.runif(n)
        p_hisp = [spec["hispanic"].get(r, 0.02) for r in region]
        eth = ["HISPANIC OR LATINO" if uu < ph else ("NOT REPORTED" if uu < ph + 0.02 else "NOT HISPANIC OR LATINO")
               for uu, ph in zip(u, p_hisp)]
        adsl["ETHNIC"] = _factor(eth, [e for e in ("HISPANIC OR LATINO", "NOT HISPANIC OR LATINO", "NOT REPORTED") if e in eth], adsl)
    new_id = [f"{prof['id_prefix']}-{c}-{i + 1:04d}" for i, c in enumerate(country)]
    id_of = dict(zip(old_id, new_id))
    key_of = dict(zip(old_id, key))
    adsl["STUDYID"] = prof["study_id"]
    adsl["USUBJID"] = new_id

    # ---- population: age, age group, share of women
    pop = prof.get("population") or {}
    if pop.get("age") and pd.api.types.is_numeric_dtype(adsl["AGE"]):
        x = adsl["AGE"].astype(float)
        m, s = x.mean(), x.std()
        if not np.isfinite(s) or s == 0:
            s = 1.0
        a = pop["age"]
        adsl["AGE"] = np.round(np.minimum(a["max"], np.maximum(a["min"], a["mean"] + (x - m) / s * a["sd"]))).astype(float)
        if pop.get("age_cut") is not None:
            cut = pop["age_cut"]
            adsl["AGEGR1"] = _factor([None if pd.isna(v) else (f">={cut}" if v >= cut else f"<{cut}") for v in adsl["AGE"]],
                                     [f"<{cut}", f">={cut}"], adsl)
            _labels(adsl, AGEGR1="Age Group")
    if pop.get("female") is not None and "SEX" in adsl:
        fem = set(pick(rng, range(n), pop["female"] * n))
        adsl["SEX"] = _factor(["F" if i in fem else "M" for i in range(n)], ["F", "M"], adsl)

    # ---- the disease's variables
    for v, vs in (prof.get("vars") or {}).items():
        if v not in adsl:
            continue
        x = adsl[v]
        if isinstance(x.dtype, pd.CategoricalDtype) and vs.get("levels") and len(vs["levels"]) == len(x.cat.categories):
            x = x.cat.rename_categories(list(vs["levels"]))
        elif pd.api.types.is_numeric_dtype(x) and vs.get("scale") is not None:
            x = pd.Series(signif(x.astype(float) * vs["scale"] + (vs.get("shift") or 0), 4), index=x.index)
        adsl[v] = x
        _labels(adsl, **{v: vs["label"]})

    # ---- the study's length
    scale = prof.get("time_scale") or 1
    if "ADTTE" in ds and scale != 1:
        ds["ADTTE"]["AVAL"] = np.round(ds["ADTTE"]["AVAL"] * scale, 2)
    if "ADAE" in ds and scale != 1:
        for v in ("ASTDY", "AENDY"):
            if v in ds["ADAE"]:
                ds["ADAE"][v] = np.round(ds["ADAE"][v].astype(float) * scale)

    # the datasets of the patients kept
    kept = set(old_id)
    for nm in [k for k in ds if k != "ADSL"]:
        if "USUBJID" in ds[nm]:
            attrs = ds[nm].attrs
            ds[nm] = ds[nm][ds[nm]["USUBJID"].astype(str).isin(kept)].reset_index(drop=True)
            ds[nm].attrs = attrs

    if "ADTTE" in ds:
        ds["ADTTE"] = _tte(ds["ADTTE"], prof, keys, key_of, eff, rng)

    # ---- disposition: the endpoint's events leave the study, the others by share
    dsp = prof.get("disposition")
    if dsp and "EOSSTT" in adsl:
        def draw_reason(q):
            wt = dict(dsp["reasons"])
            for r, sp in (dsp.get("arm_factor") or {}).items():
                a = by_key[key[q]]
                f = sp.get(key[q])
                s0 = 1.0
                if f is None and a.get("like") and sp.get(a["like"]) is not None:
                    f = sp[a["like"]]
                    s0 = a["strength"]
                if f is not None and r in wt:
                    wt[r] = wt[r] * max(0.05, 1 + (f - 1) * s0 * g)
            return draw(rng, wt)
        status = [None] * n
        reason = [None] * n
        if "ADTTE" in ds and dsp.get("endpoint"):
            ep = ds["ADTTE"][ds["ADTTE"]["PARAMCD"].astype(str) == dsp["endpoint"]]
            died = set(ep.loc[ep["CNSR"] == 0, "USUBJID"].astype(str))
            for q in [i for i, u in enumerate(old_id) if u in died]:
                status[q] = "DISCONTINUED"
                reason[q] = dsp.get("endpoint_reason") or draw_reason(q)
        for i in range(n):
            if status[i] is None:
                status[i] = draw(rng, dsp["status"])
        for i in range(n):
            if status[i] == "DISCONTINUED" and reason[i] is None:
                reason[i] = draw_reason(i)
        adsl["EOSSTT"] = _factor(status, [s for s in ("COMPLETED", "ONGOING", "DISCONTINUED") if s in status], adsl)
        reasons = list(dict.fromkeys(([dsp["endpoint_reason"]] if dsp.get("endpoint_reason") else []) + list(dsp["reasons"])))
        adsl["DCSREAS"] = _factor(reason, [r for r in reasons if r in reason], adsl)
        if "DTHFL" in adsl:
            dead = [r == "DEATH" for r in reason]
            adsl["DTHFL"] = _factor(["Y" if d else "N" for d in dead], ["N", "Y"], adsl)
            if "DTHCAT" in adsl:
                old = adsl["DTHCAT"].astype(object)
                vals = [(("PROGRESSIVE DISEASE" if (o is None or (isinstance(o, float) and o != o)) else o) if d else None)
                        for d, o in zip(dead, old)]
                adsl["DTHCAT"] = _factor(vals, sorted({v for v in vals if v is not None}), adsl)

    if "ADRS" in ds:
        ds["ADRS"] = _response(ds["ADRS"], prof, keys, key_of, eff, rng)
    if "ADAE" in ds:
        ds["ADAE"] = _ae(ds["ADAE"], prof, keys, key_of, by_key, g, rng)
    for nm in ("ADLB", "ADVS", "ADEG"):
        if nm in ds:
            ds[nm] = _ramp(ds[nm], prof.get("meas"), key_of, eff, "mult")
    if "ADQS" in ds:
        ds["ADQS"] = _ramp(ds["ADQS"], prof.get("qs"), key_of, eff, "add", relabel=True)

    # ---- ADSL's columns travel to every dataset; the study's IDs
    carried = [c for c in CARRIED if c in adsl]
    pos = {u: i for i, u in enumerate(old_id)}
    for nm in [k for k in ds if k != "ADSL"]:
        x = ds[nm]
        if "USUBJID" not in x:
            continue
        at = np.array([pos.get(str(u), -1) for u in x["USUBJID"]], dtype=int)
        miss = at < 0
        for v in [c for c in carried if c in x.columns]:
            col = adsl[v]
            if isinstance(col.dtype, pd.CategoricalDtype):
                codes = np.where(miss, -1, col.cat.codes.to_numpy()[np.where(miss, 0, at)])
                x[v] = pd.Categorical.from_codes(codes, categories=col.cat.categories)
            else:
                vals = col.to_numpy(dtype=object)[np.where(miss, 0, at)]
                vals[miss] = None
                x[v] = pd.Series(vals, index=x.index).astype(col.dtype) if not is_text(col) else vals
        x["USUBJID"] = [id_of.get(str(u)) for u in x["USUBJID"]]
        ds[nm] = x.reset_index(drop=True)
    ds["ADSL"] = adsl.reset_index(drop=True)
    if "ADLBPCA" in ds and "ADLB" in ds:
        from .preprocess import derive_adlbpca
        ds["ADLBPCA"] = derive_adlbpca(ds["ADLB"])

    design = prof["design"]
    import re
    design = re.sub(r"Randomised [0-9:]+", "Randomised " + ":".join(_num(r) for r in ratio), design)
    if settings["arms"] != prof["default_arms"]:
        design = design.replace(", dose-ranging", "")

    def label_of(k):
        return labels[keys.index(k)] if k in keys else None
    out = dict(result)
    out["datasets"] = ds
    out["meta"] = dict(result.get("meta") or {})
    out["meta"]["study"] = {
        "id": settings["id"], "title": prof["title"], "study_id": prof["study_id"], "area": prof["area"],
        "disease": prof["disease"], "phase": prof["phase"], "design": design, "allocation": ":".join(_num(r) for r in ratio),
        "drug": prof["drug"], "subtitle": prof.get("subtitle"), "arms": labels, "arm_short": [a["short"] for a in arms],
        "reference_arm": label_of(prof["reference"]), "focus_arm": label_of(prof["focus"]), "n": n, "n_countries": len(ctry),
        "showcase": "No treatment effects were added: the treatments do not differ, apart from chance." if g == 0 else list(prof.get("showcase") or []),
        "settings": settings,
    }
    return out


def _num(x) -> str:
    return str(int(x)) if float(x) == int(x) else str(x)


def _tte(adtte, prof, keys, key_of, eff, rng):
    """Time to event: labels, event rate, effects (k > 1: events censored later, hazard
    ratio about 1/k; k < 1: events added)."""
    adtte = adtte.copy()
    for cd in [c for c in (prof.get("tte") or {}) if c in set(adtte["PARAMCD"].astype(str))]:
        sp = prof["tte"][cd]
        rows = np.flatnonzero((adtte["PARAMCD"].astype(str) == cd).to_numpy())
        if sp.get("label") and "PARAM" in adtte:
            adtte["PARAM"] = _set(adtte["PARAM"], rows, sp["label"])
        time = adtte["AVAL"].to_numpy(dtype=float)[rows].copy()
        cnsr = adtte["CNSR"].to_numpy(dtype=float)[rows]
        event = cnsr == 0
        k_of = [key_of.get(str(u)) for u in adtte["USUBJID"].iloc[rows]]
        ok = ~np.isnan(time) & ~np.isnan(cnsr)

        def follow_up(t, pool):
            later = np.flatnonzero(pool >= t)
            if not len(later):
                return t
            j = min(len(later), max(1, math.ceil(rng.unif_rand() * len(later))))
            return pool[later[j - 1]]

        def pool0():
            return np.sort(time[ok & ~event])

        def censor_later(ix, pool):
            for q in ix:
                time[q] = _rround2(follow_up(time[q], pool))
                event[q] = False

        if sp.get("rate") is not None:
            obs = event[ok].sum() / max(1, ok.sum())
            if obs > sp["rate"]:
                pl = pool0()
                for a in keys:
                    ev = [i for i in range(len(rows)) if ok[i] and k_of[i] == a and event[i]]
                    censor_later(pick(rng, ev, len(ev) * (1 - sp["rate"] / obs)), pl)
        pool = pool0()
        for a in keys:
            k = eff(sp.get("effect"), a, "k")
            if k is None or k == 1:
                continue
            ev = [i for i in range(len(rows)) if ok[i] and k_of[i] == a and event[i]]
            if k > 1 and len(pool):
                censor_later(pick(rng, ev, len(ev) * (1 - 1 / k)), pool)
            elif k < 1:
                add = pick(rng, [i for i in range(len(rows)) if ok[i] and k_of[i] == a and not event[i]], len(ev) * (1 / k - 1))
                u = rng.runif(len(add))
                for q, uu in zip(add, u):
                    time[q] = _rround2(time[q] * (0.1 + 0.9 * uu))
                    event[q] = True
        av = adtte["AVAL"].to_numpy(dtype=float).copy()
        av[rows] = time
        adtte["AVAL"] = av
        cn = adtte["CNSR"].to_numpy(dtype=float).copy()
        cn[rows] = np.where(event, 0, 1)
        adtte["CNSR"] = cn if adtte["CNSR"].isna().any() else cn.astype(int)
    return adtte


def _rround2(x):
    return float(np.round(x, 2))


def _response(adrs, prof, keys, key_of, eff, rng):
    adrs = adrs.copy()
    for cd in [c for c in (prof.get("rsp") or {}) if c in set(adrs["PARAMCD"].astype(str))]:
        sp = prof["rsp"][cd]
        rows = np.flatnonzero((adrs["PARAMCD"].astype(str) == cd).to_numpy())
        if sp.get("name") and "PARAM" in adrs:
            adrs["PARAM"] = _set(adrs["PARAM"], rows, sp["name"])
        val = [None if pd.isna(v) else str(v) for v in adrs["AVALC"].iloc[rows]]
        if not {"PR", "SD"} <= set(val):
            continue
        k_of = [key_of.get(str(u)) for u in adrs["USUBJID"].iloc[rows]]

        def is_r(v):
            return v is not None and v in ("CR", "PR")
        if sp.get("rate") is not None:
            nn = [v for v in val if v is not None]
            obs = sum(is_r(v) for v in nn) / max(1, len(nn))
            for a in keys:
                r = [i for i in range(len(val)) if k_of[i] == a and val[i] is not None]
                if obs > sp["rate"]:
                    rs = [i for i in r if is_r(val[i])]
                    for q in pick(rng, rs, len(rs) * (1 - sp["rate"] / obs)):
                        val[q] = "SD"
                elif obs < sp["rate"] and obs < 1:
                    non = [i for i in r if val[i] in ("SD", "PD")]
                    for q in pick(rng, non, len(r) * (sp["rate"] - obs) / (1 - obs)):
                        val[q] = "PR"
        down = {"CR": "PR", "PR": "SD", "SD": "PD"}
        for a in keys:
            e = eff(sp.get("effect"), a, "share")
            if e is None or e == 0:
                continue
            r = [i for i in range(len(val)) if k_of[i] == a and val[i] is not None]
            chosen = pick(rng, r, len(r) * min(0.95, abs(e)))
            promote = set(pick(rng, chosen, len(chosen) / 3))
            for q in chosen:
                cur = val[q]
                if e > 0:
                    val[q] = "PR" if cur in ("PD", "SD") else ("CR" if cur == "PR" and q in promote else cur)
                else:
                    val[q] = down.get(cur, cur)
        # AVAL follows AVALC, with the coding the data already had
        code = {}
        for c, v in zip(adrs["AVALC"].iloc[rows].astype(str), adrs["AVAL"].iloc[rows]):
            code.setdefault(c, v)
        new_aval = [code.get(v) for v in val]
        adrs["AVALC"] = _set(adrs["AVALC"], rows, val)
        if all(v is not None and not pd.isna(v) for v in new_aval):
            av = adrs["AVAL"].to_numpy(dtype=float).copy()
            av[rows] = new_aval
            adrs["AVAL"] = av
    return adrs


def _case_like(existing: pd.Series, value: str) -> str:
    """A new value written as the column writes its values (all upper case, or as given)."""
    vals = [str(v) for v in existing.dropna().unique()[:50]]
    return value.upper() if vals and all(v == v.upper() for v in vals) else value


def _ae(adae, prof, keys, key_of, by_key, g, rng):
    """Fewer events of a term in some arms, then the disease's terms and body
    systems (terms matched whatever their case; written in the data's case)."""
    sp = prof.get("ae")
    if not sp or "AEDECOD" not in adae:
        return adae
    term = [str(t) if not pd.isna(t) else None for t in adae["AEDECOD"]]
    upper = [t.upper() if t else None for t in term]
    subj = [str(u) for u in adae["USUBJID"]]
    keep = [True] * len(adae)
    for e in sp.get("effects") or []:
        rows = [i for i, t in enumerate(upper) if t == e["term"].upper()]
        if not rows:
            continue
        pats = list(dict.fromkeys(subj[i] for i in rows))
        gone = []
        for a in keys:
            q = (e.get("drop") or {}).get(a)
            ar = by_key[a]
            if q is None and ar.get("like"):
                q = (e["drop"].get(prof["reference"]) or 0) * (1 - ar["strength"]) + (e["drop"].get(ar["like"]) or 0) * ar["strength"]
            if q is None:
                continue
            q = min(0.95, max(0.0, q * g))
            mine = [p for p in pats if key_of.get(p) == a]
            gone += pick(rng, mine, len(mine) * q)
        gone = set(gone)
        for i in rows:
            if subj[i] in gone:
                keep[i] = False
    attrs = adae.attrs
    adae = adae[keep].reset_index(drop=True)
    adae.attrs = attrs
    upper = [t for t, k in zip(upper, keep) if k]
    terms = {k.upper(): v for k, v in (sp.get("terms") or {}).items()}
    mapped = [t in terms for t in upper]
    where = [i for i, m in enumerate(mapped) if m]
    for v in ("AEDECOD", "AETERM", "AELLT", "AEHLT"):
        if v in adae:
            adae[v] = _set(adae[v], where, [_case_like(adae[v], terms[upper[i]][0]) for i in where])
    for v in ("AEBODSYS", "AESOC", "AEHLGT"):
        if v in adae:
            adae[v] = _set(adae[v], where, [_case_like(adae[v], terms[upper[i]][1]) for i in where])
    return adae


def _ramp(x, specs, key_of, eff, kind, relabel=False):
    """Effects growing to the last visit: relative ("mult", lab and vital
    signs) or in points ("add", questionnaires)."""
    if not specs or not {"PARAMCD", "AVAL", "USUBJID"} <= set(x.columns):
        return x
    x = x.copy()
    for cd in [c for c in specs if c in set(x["PARAMCD"].astype(str))]:
        sp = specs[cd]
        rows = np.flatnonzero((x["PARAMCD"].astype(str) == cd).to_numpy())
        if relabel and sp.get("label") and "PARAM" in x:
            x["PARAM"] = _set(x["PARAM"], rows, sp["label"])
        if sp.get("effect") is None:
            continue
        vis = pd.to_numeric(x["AVISITN"].iloc[rows].astype(str), errors="coerce").to_numpy() if "AVISITN" in x else np.arange(1, len(rows) + 1, dtype=float)
        visits = sorted(set(v for v in vis if not np.isnan(v)))
        pos = np.array([visits.index(v) if not np.isnan(v) else np.nan for v in vis], dtype=float)
        base = visits.index(0) if 0 in visits else -1
        nv = len(visits)
        wv = np.maximum(0, (pos - base) / (nv - 1 - base)) if nv - 1 > base else 0 * pos
        f = np.array([eff(sp["effect"], key_of.get(str(u))) or 0 for u in x["USUBJID"].iloc[rows]], dtype=float)
        old = x["AVAL"].to_numpy(dtype=float)[rows]
        new = old * (1 + f * wv) if kind == "mult" else old + f * wv
        new = np.where(np.isnan(old), old, signif(new, 4))
        av = x["AVAL"].to_numpy(dtype=float).copy()
        av[rows] = new
        x["AVAL"] = av
        if "CHG" in x:
            chg = x["CHG"].to_numpy(dtype=float).copy()
            c = chg[rows]
            chg[rows] = np.where(np.isnan(c), c, signif(c + new - old, 4))
            x["CHG"] = chg
        if {"PCHG", "BASE"} <= set(x.columns):
            b = x["BASE"].to_numpy(dtype=float)[rows]
            pc = x["PCHG"].to_numpy(dtype=float).copy()
            c = x["CHG"].to_numpy(dtype=float)[rows]
            with np.errstate(divide="ignore", invalid="ignore"):
                pc[rows] = np.where(np.isnan(b) | (b == 0) | np.isnan(c), pc[rows], 100 * c / b)
            x["PCHG"] = pc
        if {"ANRIND", "ANRLO", "ANRHI"} <= set(x.columns):
            lo = x["ANRLO"].to_numpy(dtype=float)[rows]
            hi = x["ANRHI"].to_numpy(dtype=float)[rows]
            nr = [None if np.isnan(v) else ("LOW" if v < l else ("HIGH" if v > h else "NORMAL")) for v, l, h in zip(new, lo, hi)]
            col = x["ANRIND"]
            y = col.astype(object).copy()
            for r, v in zip(rows, nr):
                if v is not None:
                    y.iloc[r] = v
            if isinstance(col.dtype, pd.CategoricalDtype):
                lev = list(col.cat.categories) + [v for v in dict.fromkeys(y.dropna()) if v not in list(col.cat.categories)]
                x["ANRIND"] = pd.Categorical(y, categories=lev)
            else:
                x["ANRIND"] = y
    return x
