# SPDX-License-Identifier: MIT
"""Pre-processing: the raw ADaM datasets (zeal.ingest) made analysis-ready
for the app, as the R app's R/preprocess.R did (the teal.gallery templates'
derivations, one function per dataset):

    ADSL     AGEGR1 (<45, >=45, "Age Group"); text columns become factors
             (pandas categoricals: a codelist's order where the data has one,
             else sorted, as R's factor()); meta["adsl_char_vars"] lists them
    ADLBPCA  wide lab data: one row per subject, one column per lab x visit
    ADQS     the three post-baseline analysis visits; AVISIT and AVISITN as
             factors
    ADAE     readable names (zeal.tlg.dictionaries), the analysis flags
             TMPFL_SER / _REL / _GR5 and the basket flags TMP_SMQ01 / 02,
             TMP_CQ01 (labelled as tern::aesi_label() does)
    ADAETTE  is_event, n_events; the count records get the time at risk
    ADEX     the overall parameters; TDURD simulated (R's
             set.seed(1, kind = "Mersenne-Twister"); sample(1:200, n, TRUE):
             zeal.tlg.rng, bit for bit)
    ADVS     HIGH HIGH / LOW LOW grouped with HIGH / LOW; ONTRTFL
    ADCM     readable names and ATC classes; CMSEQ an integer

Labels travel in ``df.attrs["labels"]``. Datasets the raw data lack are left
out (a folder of the study's own files may have only some).
"""
from __future__ import annotations

import pandas as pd

from .tlg import dictionaries
from .tlg.rng import RRandom

DATASETS = ["ADSL", "ADRS", "ADLB", "ADLBPCA", "ADTTE", "ADQS", "ADAE", "ADAETTE", "ADEX", "ADEG", "ADVS", "ADCM"]
QS_VISITS = ["WEEK 1 DAY 8", "WEEK 2 DAY 15", "WEEK 3 DAY 22"]


def labels_of(df: pd.DataFrame) -> dict:
    return dict(df.attrs.get("labels") or {})


def _with(df: pd.DataFrame, like: pd.DataFrame | None = None, labels: dict | None = None) -> pd.DataFrame:
    """df with the attributes (labels) of `like`, plus `labels`."""
    attrs = dict(like.attrs) if like is not None else dict(df.attrs)
    lab = {k: v for k, v in dict(attrs.get("labels") or {}).items() if k in df.columns}
    lab.update(labels or {})
    attrs["labels"] = lab
    df.attrs = attrs
    return df


def preprocess_adam(raw: dict) -> dict:
    """{"datasets": the analysis-ready datasets, "meta": {"adsl_char_vars": [...]}}."""
    steps = {
        "ADSL": lambda: preprocess_adsl(raw["ADSL"]),
        "ADLB": lambda: raw["ADLB"],
        "ADRS": lambda: raw["ADRS"],
        "ADLBPCA": lambda: derive_adlbpca(raw["ADLB"]),
        "ADTTE": lambda: raw["ADTTE"],
        "ADQS": lambda: preprocess_adqs(raw["ADQS"]),
        "ADAE": lambda: preprocess_adae(raw["ADAE"]),
        "ADAETTE": lambda: preprocess_adaette(raw["ADAETTE"]),
        "ADEX": lambda: preprocess_adex(raw["ADEX"]),
        "ADEG": lambda: raw["ADEG"],
        "ADVS": lambda: preprocess_advs(raw["ADVS"]),
        "ADCM": lambda: preprocess_adcm(raw["ADCM"]),
    }
    need = {"ADLBPCA": "ADLB"}
    out = {}
    for name in DATASETS:
        if need.get(name, name) in raw:
            out[name] = steps[name]()
    for name, df in raw.items():  # datasets the app does not pre-process: as they are
        if name not in out and name not in steps:
            out[name] = df
    return {"datasets": out, "meta": {"adsl_char_vars": adsl_character_vars(raw["ADSL"]) if "ADSL" in raw else []}}


# ---- ADSL -----------------------------------------------------------------------------------------

def _is_text(s: pd.Series) -> bool:
    if isinstance(s.dtype, pd.CategoricalDtype):
        return False
    if pd.api.types.is_string_dtype(s.dtype) and not pd.api.types.is_object_dtype(s.dtype):
        return True
    if not pd.api.types.is_object_dtype(s.dtype):
        return False
    vals = s.dropna()
    return bool(len(vals)) and all(isinstance(v, str) for v in vals.iloc[:200])


def adsl_character_vars(adsl: pd.DataFrame) -> list[str]:
    """The ADSL columns that are text (R: character), before they become factors."""
    return [c for c in adsl.columns if _is_text(adsl[c])]


def as_factor(s: pd.Series, levels=None) -> pd.Series:
    """R's factor(): levels sorted (or as given), missing stays missing ('' too)."""
    vals = s.astype(object).where(s.notna(), None)
    vals = vals.where(vals != "", None)
    seen = sorted({v for v in vals if v is not None})
    lev = [x for x in (levels or seen)]
    lev += [x for x in seen if x not in lev]
    return pd.Series(pd.Categorical(vals, categories=lev), index=s.index, name=s.name)


def preprocess_adsl(adsl: pd.DataFrame, cut: float = 45) -> pd.DataFrame:
    labels = labels_of(adsl)
    char_vars = adsl_character_vars(adsl)
    out = adsl.copy()
    age = pd.to_numeric(out["AGE"], errors="coerce")
    grp = pd.Series([None if pd.isna(a) else ("<45" if a < cut else ">=45") for a in age], index=out.index, dtype=object)
    out["AGEGR1"] = as_factor(grp)
    for c in char_vars:
        if c != "AGEGR1":
            out[c] = as_factor(out[c], levels=(adsl.attrs.get("codelists") or {}).get(c))
    return _with(out, adsl, {"AGEGR1": "Age Group"})


# ---- exploratory: wide lab data -------------------------------------------------------------------

def derive_adlbpca(adlb: pd.DataFrame) -> pd.DataFrame:
    """One row per USUBJID, STUDYID, SEX, ARMCD; one column per PARAMCD x AVISIT
    ("ALT - WEEK 5 DAY 36"), in the order they first appear (tidyr::pivot_wider())."""
    keys = ["USUBJID", "STUDYID", "SEX", "ARMCD"]
    d = adlb[keys + ["AVAL", "AVISIT", "PARAMCD"]].copy()
    for k in keys + ["AVISIT", "PARAMCD"]:
        d[k] = d[k].astype(object)
    d["_col"] = d["PARAMCD"].astype(str) + " - " + d["AVISIT"].astype(str)
    cols = list(dict.fromkeys(d["_col"]))
    rows = list(dict.fromkeys(map(tuple, d[keys].itertuples(index=False, name=None))))
    wide = d.pivot_table(index=keys, columns="_col", values="AVAL", aggfunc="first", dropna=False, observed=True)
    wide = wide.reindex(pd.MultiIndex.from_tuples(rows, names=keys))[cols].reset_index()
    wide.columns.name = None
    return _with(wide, adlb)


# ---- questionnaires -------------------------------------------------------------------------------

def preprocess_adqs(adqs: pd.DataFrame) -> pd.DataFrame:
    keep = (adqs["ABLFL"].astype(str) != "Y") & (adqs["ABLFL2"].astype(str) != "Y") & adqs["ABLFL"].notna() & adqs["ABLFL2"].notna()
    out = adqs[keep & adqs["AVISIT"].astype(str).isin(QS_VISITS)].reset_index(drop=True)
    out["AVISIT"] = as_factor(out["AVISIT"].astype(str))
    # rank(AVISITN) |> as.factor() |> as.numeric() |> as.factor(): the visit's place, 1, 2, 3, as a factor
    n = pd.to_numeric(out["AVISITN"].astype(str))
    order = {v: str(i + 1) for i, v in enumerate(sorted(n.dropna().unique()))}
    out["AVISITN"] = pd.Series(pd.Categorical([order.get(v) for v in n], categories=list(order.values())), index=out.index)
    return _with(out, adqs)


# ---- safety ---------------------------------------------------------------------------------------

def preprocess_adaette(adaette: pd.DataFrame) -> pd.DataFrame:
    x = adaette.copy()
    tot = x["PARAMCD"].astype(str).str.contains("TOT", regex=False)
    x["is_event"] = tot | (x["CNSR"] == 0)
    x["n_events"] = pd.array([int(a) if t else int(e) for t, a, e in zip(tot, x["AVAL"], x["is_event"])], dtype="Int64")
    ae = x[tot].drop(columns=["AVAL"])
    oth = x[~tot]
    tte = x[x["PARAMCD"].astype(str) == "AEREPTTE"][["USUBJID", "ARM", "ARMCD", "AVAL"]]
    by = ["USUBJID", "ARM", "ARMCD"]
    ae = ae.astype({k: object for k in by}).merge(tte.astype({k: object for k in by}), on=by, how="outer", sort=False)
    # R's full_join: the rows of x in their order, then the new ones of y
    out = pd.concat([ae, oth.astype({k: object for k in by})[ae.columns]], ignore_index=True)
    out["is_event"] = out["is_event"].astype("boolean")
    for k in by:
        if isinstance(adaette[k].dtype, pd.CategoricalDtype):
            out[k] = pd.Categorical(out[k], categories=adaette[k].cat.categories)
    return _with(out, adaette, {"is_event": "Is an Event", "n_events": "Number of Events"})


def preprocess_adex(adex: pd.DataFrame) -> pd.DataFrame:
    """TDURD, not collected, simulated as R did it: set.seed(1); one value of
    1..200 per subject (the first record of each), then the overall
    parameters only."""
    rng = RRandom(1)
    first = adex.drop_duplicates("USUBJID", keep="first").copy()
    idx = rng.sample(200, len(first), replace=True)
    first["PARAMCD"] = "TDURD"
    first["PARAM"] = "Overall duration (days)"
    first["AVAL"] = [float(i) for i in idx]  # sample.int(): 1-based, the values of 1:200
    first["AVALU"] = "Days"
    first["PARCAT1"] = "OVERALL"
    out = pd.concat([first, adex], ignore_index=True)
    out = out[(out["PARCAT1"].astype(str) == "OVERALL") & out["PARAMCD"].astype(str).isin(["TDOSE", "TNDOSE", "TDURD"])]
    return _with(out.reset_index(drop=True), adex)


def preprocess_advs(advs: pd.DataFrame) -> pd.DataFrame:
    out = advs.copy()
    out["ONTRTFL"] = ["" if v in ("SCREENING", "BASELINE") else "Y" for v in out["AVISIT"].astype(str)]
    group = {"HIGH HIGH": "HIGH", "LOW LOW": "LOW"}
    for c in ("ANRIND", "BNRIND"):
        out[c] = pd.Series([None if pd.isna(v) else group.get(str(v), str(v)) for v in out[c].astype(object)], index=out.index, dtype=object)
    return _with(out, advs, {"ONTRTFL": "On Treatment Record Flag"})


def preprocess_adcm(adcm: pd.DataFrame) -> pd.DataFrame:
    out = dictionaries.decode_cm_terms(adcm)
    out["CMSEQ"] = pd.array([None if pd.isna(v) else int(v) for v in out["CMSEQ"]], dtype="Int64")
    return _with(out, adcm)


def aesi_label(aesi: pd.Series, scope: pd.Series | None = None, label: str | None = None) -> str | None:
    """tern::aesi_label(): "NAME (SCOPE)" when the basket has one name (and
    one scope), the name alone without a scope, else the column's label."""
    names = [v for v in dict.fromkeys(aesi.dropna().astype(str)) if v != ""]
    if len(names) == 1 and scope is not None:
        scopes = [v for v in dict.fromkeys(scope.dropna().astype(str)) if v != ""]
        if len(scopes) != 1:
            raise ValueError("the basket's scope must be one value")
        return f"{names[0]} ({scopes[0]})"
    if len(names) == 1:
        return names[0]
    return label


def preprocess_adae(adae: pd.DataFrame) -> pd.DataFrame:
    import warnings
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        out = dictionaries.decode_ae_terms(adae)
    for w in caught:  # said once, by the caller's warning filters
        warnings.warn(str(w.message), stacklevel=2)
    lab = labels_of(adae)
    out["TMPFL_SER"] = out["AESER"].astype(str) == "Y"
    out["TMPFL_REL"] = out["AEREL"].astype(str) == "Y"
    out["TMPFL_GR5"] = out["AETOXGR"].astype(str) == "5"
    out["TMP_SMQ01"] = out["SMQ01NAM"].notna() & (out["SMQ01NAM"].astype(str) != "")
    out["TMP_SMQ02"] = out["SMQ02NAM"].notna() & (out["SMQ02NAM"].astype(str) != "")
    out["TMP_CQ01"] = out["CQ01NAM"].notna() & (out["CQ01NAM"].astype(str) != "")
    blank = lambda s: s.where(s.astype(str) != "", None)  # noqa: E731 - SAS's "" is missing
    return _with(out, adae, {
        "TMPFL_SER": "Serious AE", "TMPFL_REL": "Related AE", "TMPFL_GR5": "Grade 5 AE",
        "TMP_SMQ01": aesi_label(blank(adae["SMQ01NAM"]), blank(adae["SMQ01SC"]), lab.get("SMQ01NAM")),
        "TMP_SMQ02": aesi_label(blank(adae["SMQ02NAM"]), blank(adae["SMQ02SC"]), lab.get("SMQ02NAM")),
        "TMP_CQ01": aesi_label(blank(adae["CQ01NAM"]), None, lab.get("CQ01NAM")),
    })
