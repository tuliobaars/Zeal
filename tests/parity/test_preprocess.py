# SPDX-License-Identifier: MIT
"""test-preprocess.R: properties the pre-processing (zeal.preprocess) must
satisfy for any valid input data, on every data scenario."""
import re
import warnings

import pandas as pd
import pytest

from zeal.compat import is_text

from zeal import preprocess
from zeal.tlg import dictionaries

from .conftest import assert_same, label_of, scenario, scenarios

APP = {"ADSL", "ADRS", "ADLB", "ADLBPCA", "ADTTE", "ADQS", "ADAE", "ADAETTE", "ADEX", "ADEG", "ADVS", "ADCM"}


@pytest.mark.parametrize("sc", scenarios())
def test_output_has_exactly_the_datasets_the_app_expects(sc):
    """R: test-preprocess.R › [%s] output has exactly the datasets the app expects"""
    out = scenario(sc)["processed"]
    assert set(out["datasets"]) == APP
    assert all(isinstance(d, pd.DataFrame) for d in out["datasets"].values())
    assert isinstance(out["meta"]["adsl_char_vars"], list) and all(isinstance(x, str) for x in out["meta"]["adsl_char_vars"])


@pytest.mark.parametrize("sc", scenarios())
def test_pre_processing_raised_no_warnings(sc):
    """R: test-preprocess.R › [%s] pre-processing raised no warnings"""
    assert [w for w in scenario(sc)["warnings"] if "AE codes" in w] == []


@pytest.mark.parametrize("sc", scenarios())
def test_adsl_one_row_per_subject_agegr1_consistent_with_age_no_character_columns(sc):
    """R: test-preprocess.R › [%s] ADSL: one row per subject, AGEGR1 consistent with AGE, no character columns"""
    raw = scenario(sc)["raw"]["ADSL"]
    adsl = scenario(sc)["processed"]["datasets"]["ADSL"]
    assert len(adsl) == len(raw)
    assert not adsl["USUBJID"].duplicated().any()
    assert isinstance(adsl["AGEGR1"].dtype, pd.CategoricalDtype)
    assert set(adsl["AGEGR1"].cat.categories) <= {"<45", ">=45"}
    has = adsl["AGE"].notna()
    assert list(adsl.loc[has, "AGEGR1"].astype(str)) == ["<45" if a < 45 else ">=45" for a in adsl.loc[has, "AGE"]]
    assert preprocess.adsl_character_vars(adsl) == []
    assert label_of(adsl, "AGEGR1") == "Age Group"
    assert scenario(sc)["processed"]["meta"]["adsl_char_vars"] == preprocess.adsl_character_vars(raw)


@pytest.mark.parametrize("sc", scenarios())
def test_adsl_column_labels_survive_pre_processing(sc):
    """R: test-preprocess.R › [%s] ADSL: column labels survive pre-processing"""
    raw = scenario(sc)["raw"]["ADSL"]
    adsl = scenario(sc)["processed"]["datasets"]["ADSL"]
    for col in raw.columns:
        if label_of(raw, col) and col != "AGEGR1":
            assert label_of(adsl, col) == label_of(raw, col), col


@pytest.mark.parametrize("sc", scenarios())
def test_adrs_unchanged_no_efficacy_subset_any_more(sc):
    """R: test-preprocess.R › [%s] ADRS unchanged; no efficacy subset any more"""
    raw = scenario(sc)["raw"]["ADRS"]
    ds = scenario(sc)["processed"]["datasets"]
    assert ds["ADRS"] is raw
    assert "ADRS_EFF" not in ds


@pytest.mark.parametrize("sc", scenarios())
def test_adlbpca_one_row_per_subject_one_column_per_lab_x_visit(sc):
    """R: test-preprocess.R › [%s] ADLBPCA: one row per subject, one column per lab x visit"""
    adlb = scenario(sc)["raw"]["ADLB"]
    pca = scenario(sc)["processed"]["datasets"]["ADLBPCA"]
    keys = ["USUBJID", "STUDYID", "SEX", "ARMCD"]
    assert len(pca) == len(adlb[keys].astype(str).drop_duplicates())
    combos = set(adlb["PARAMCD"].astype(str) + " - " + adlb["AVISIT"].astype(str))
    assert set(pca.columns) - set(keys) == combos
    # the columns the PCA module selects by default
    assert {"ALT - WEEK 5 DAY 36", "CRP - WEEK 5 DAY 36", "IGA - WEEK 5 DAY 36"} <= set(pca.columns)


@pytest.mark.parametrize("sc", scenarios())
def test_adqs_only_the_3_post_baseline_analysis_visits(sc):
    """R: test-preprocess.R › [%s] ADQS: only the 3 post-baseline analysis visits"""
    adqs = scenario(sc)["processed"]["datasets"]["ADQS"]
    assert len(adqs) > 0
    assert set(adqs["AVISIT"].astype(str)) <= {"WEEK 1 DAY 8", "WEEK 2 DAY 15", "WEEK 3 DAY 22"}
    assert ((adqs["ABLFL"] != "Y") & (adqs["ABLFL2"] != "Y")).all()
    assert isinstance(adqs["AVISIT"].dtype, pd.CategoricalDtype)
    assert isinstance(adqs["AVISITN"].dtype, pd.CategoricalDtype)


@pytest.mark.parametrize("sc", scenarios())
def test_adaette_event_flags_and_counts_follow_the_template_rules(sc):
    """R: test-preprocess.R › [%s] ADAETTE: event flags and counts follow the template rules"""
    raw = scenario(sc)["raw"]["ADAETTE"]
    x = scenario(sc)["processed"]["datasets"]["ADAETTE"]
    assert str(x["is_event"].dtype) in ("bool", "boolean")
    assert pd.api.types.is_integer_dtype(x["n_events"])
    tot = x["PARAMCD"].astype(str).str.contains("TOT", regex=False) & x["PARAMCD"].notna()
    assert x.loc[tot, "is_event"].all()
    assert list(x.loc[~tot & x["PARAMCD"].notna(), "is_event"]) == list(x.loc[~tot & x["PARAMCD"].notna(), "CNSR"] == 0)
    assert list(x.loc[~tot & x["PARAMCD"].notna(), "n_events"]) == [int(e) for e in x.loc[~tot & x["PARAMCD"].notna(), "is_event"]]
    # non-"TOT" records pass through unchanged in number (rows the full join may add have no PARAMCD)
    assert int((~tot & x["PARAMCD"].notna()).sum()) == int((~raw["PARAMCD"].astype(str).str.contains("TOT", regex=False)).sum())
    assert label_of(x, "is_event") == "Is an Event"
    assert label_of(x, "n_events") == "Number of Events"


@pytest.mark.parametrize("sc", scenarios())
def test_adex_overall_parameters_only_simulated_tdurd_is_valid_and_reproducible(sc):
    """R: test-preprocess.R › [%s] ADEX: overall parameters only, simulated TDURD is valid and reproducible"""
    raw = scenario(sc)["raw"]["ADEX"]
    x = scenario(sc)["processed"]["datasets"]["ADEX"]
    assert (x["PARCAT1"] == "OVERALL").all()
    assert set(x["PARAMCD"]) <= {"TDOSE", "TNDOSE", "TDURD"}
    tdurd = x[x["PARAMCD"] == "TDURD"]
    assert len(tdurd) == raw["USUBJID"].nunique()
    assert not tdurd["USUBJID"].duplicated().any()
    assert ((tdurd["AVAL"] >= 1) & (tdurd["AVAL"] <= 200) & (tdurd["AVAL"] == tdurd["AVAL"].round())).all()
    assert_same(preprocess.preprocess_adex(raw), x)
    # R's set.seed(1); sample(1:200, n, TRUE), bit for bit: its first values are R's
    assert list(tdurd["AVAL"][:5]) == [68, 167, 129, 162, 43]


@pytest.mark.parametrize("sc", scenarios())
def test_advs_abnormality_grades_collapsed_on_treatment_flag_derived(sc):
    """R: test-preprocess.R › [%s] ADVS: abnormality grades collapsed, on-treatment flag derived"""
    x = scenario(sc)["processed"]["datasets"]["ADVS"]
    assert is_text(x["ANRIND"]) and all(isinstance(v, str) for v in x["ANRIND"].dropna())
    assert not ({"HIGH HIGH", "LOW LOW"} & (set(x["ANRIND"]) | set(x["BNRIND"])))
    assert list(x["ONTRTFL"] == "") == list(x["AVISIT"].astype(str).isin(["SCREENING", "BASELINE"]))
    raw = scenario(sc)["raw"]["ADVS"]
    assert {"HIGH HIGH", "LOW LOW"} & set(raw["ANRIND"].astype(str))  # the raw data had them to collapse


@pytest.mark.parametrize("sc", scenarios())
def test_adcm_cmseq_is_an_integer_sequence(sc):
    """R: test-preprocess.R › [%s] ADCM: CMSEQ is an integer sequence"""
    raw = scenario(sc)["raw"]["ADCM"]
    x = scenario(sc)["processed"]["datasets"]["ADCM"]
    assert pd.api.types.is_integer_dtype(x["CMSEQ"])
    assert list(x["CMSEQ"]) == [int(v) for v in raw["CMSEQ"]]


@pytest.mark.parametrize("sc", scenarios())
def test_adae_flags_match_their_source_columns(sc):
    """R: test-preprocess.R › [%s] ADAE: flags match their source columns"""
    x = scenario(sc)["processed"]["datasets"]["ADAE"]
    assert list(x["TMPFL_SER"]) == list(x["AESER"] == "Y")
    assert list(x["TMPFL_REL"]) == list(x["AEREL"] == "Y")
    assert list(x["TMPFL_GR5"]) == list(x["AETOXGR"].astype(str) == "5")
    for flag, col in (("TMP_SMQ01", "SMQ01NAM"), ("TMP_SMQ02", "SMQ02NAM"), ("TMP_CQ01", "CQ01NAM")):
        assert list(x[flag]) == list(x[col].notna() & (x[col].astype(str) != "")), flag
    assert label_of(x, "TMPFL_SER") == "Serious AE"


@pytest.mark.parametrize("sc", scenarios())
def test_adae_names_replace_codes_without_merging_or_losing_records(sc):
    """R: test-preprocess.R › [%s] ADAE: names replace codes without merging or losing records"""
    raw = scenario(sc)["raw"]["ADAE"]
    x = scenario(sc)["processed"]["datasets"]["ADAE"]
    assert len(x) == len(raw)
    for col in ("AETERM", "AEDECOD", "AEBODSYS", "AESOC"):
        assert x[col].nunique() == raw[col].nunique(), col
        assert list(x[col].isna()) == list(raw[col].isna()), col
        assert not any(dictionaries.AE_CODE.match(str(v)) for v in x[col].dropna()), col


@pytest.mark.parametrize("sc", scenarios())
def test_all_analysis_datasets_only_contain_adsl_subjects(sc):
    """R: test-preprocess.R › [%s] all analysis datasets only contain ADSL subjects"""
    ds = scenario(sc)["processed"]["datasets"]
    ids = set(ds["ADSL"]["USUBJID"].astype(str))
    for nm, df in ds.items():
        if nm != "ADSL":
            assert set(df["USUBJID"].dropna().astype(str)) <= ids, nm


@pytest.mark.parametrize("sc", scenarios())
def test_pre_processing_is_deterministic(sc):
    """R: test-preprocess.R › [%s] pre-processing is deterministic"""
    raw = scenario(sc)["raw"]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        again = preprocess.preprocess_adam(raw)
    first = scenario(sc)["processed"]
    assert again["meta"] == first["meta"]
    for nm in first["datasets"]:
        pd.testing.assert_frame_equal(again["datasets"][nm], first["datasets"][nm], obj=nm)
        assert again["datasets"][nm].attrs == first["datasets"][nm].attrs, nm
