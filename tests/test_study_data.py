# SPDX-License-Identifier: MIT
"""The study's analysis datasets (zeal.tlg.data), with the properties
Gen 4's test-preprocess.R checked of its app data: every dataset of the
contract, one row per subject in ADSL, AGEGR1 consistent with AGE, labels
kept, only ADSL's subjects, ADQS post-baseline visits only, ADCM sequences,
ADAE flags consistent, deterministic."""
import pandas as pd
import pytest

from zeal import r_build
from zeal.tlg import data


@pytest.fixture(scope="module")
def s():
    return data.study()


def test_every_dataset_of_the_contract_with_its_columns(s):
    for ds, cols in r_build.adam_contract().items():
        if ds not in s:
            continue
        miss = [c for c in cols if c not in s[ds].columns]
        assert not miss, (ds, miss)
    assert {"ADSL", "ADAE", "ADTTE", "ADRS", "ADLB", "ADVS", "ADEG", "ADQS", "ADCM", "ADEX", "ADAETTE"} <= set(s)


def test_adsl_one_row_per_subject_and_agegr1(s):
    adsl = s["ADSL"]
    assert not adsl["USUBJID"].duplicated().any()
    assert ((adsl["AGE"] < 45) == (adsl["AGEGR1"] == "<45")).all()
    assert adsl.attrs["labels"]["AGE"] == "Age" and len(adsl.attrs["labels"]) > 40


def test_only_adsl_subjects(s):
    ids = set(s["ADSL"]["USUBJID"])
    for k, df in s.items():
        assert set(df["USUBJID"]) <= ids, k


def test_adqs_post_baseline_visits_and_bds_columns(s):
    q = s["ADQS"]
    # the app's ADQS (zeal.preprocess): the three post-baseline analysis visits, AVISITN their place
    assert set(q["AVISIT"].astype(str)) == {"WEEK 1 DAY 8", "WEEK 2 DAY 15", "WEEK 3 DAY 22"}
    assert list(q["AVISITN"].cat.categories) == ["1", "2", "3"] and "BASELINE" not in set(q["AVISIT"].astype(str))
    assert ((q["CHG"] - (q["AVAL"] - q["BASE"])).abs() < 1e-9).all()
    lb = s["ADLB"]
    assert set(lb.loc[lb["ABLFL"] == "Y", "AVISIT"]) == {"BASELINE"}
    assert (lb.groupby(["USUBJID", "PARAMCD"])["WGRHIFL"].apply(lambda x: (x == "Y").sum()) == 1).all()


def test_adcm_sequences_and_adae_flags(s):
    cm = s["ADCM"]
    assert (cm.groupby("USUBJID")["CMSEQ"].apply(lambda x: list(x) == list(range(1, len(x) + 1)))).all()
    ae = s["ADAE"]
    assert (ae["TMP_SMQ01"] == ae["SMQ01NAM"].notna()).all()
    assert set(ae.loc[ae["ANL01FL"] == "Y", "TRTEMFL"]) == {"Y"}


def test_the_data_are_deterministic():
    a = data.make_adtte(data.study()["ADSL"])
    b = data.make_adtte(data.study()["ADSL"])
    pd.testing.assert_frame_equal(a, b)
