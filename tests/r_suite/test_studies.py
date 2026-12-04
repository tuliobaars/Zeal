# SPDX-License-Identifier: MIT
"""test-studies.R: the six sample studies (zeal.studies): fictitious
studies of six disease areas, built from Zeal's synthetic patients."""
import random

import numpy as np
import pandas as pd
import pytest

from zeal import app, contract, data_source, ingest, pipeline, studies
from zeal.studies import StudyError
from zeal.tlg import data as tdata

STUDIES = studies.studies()


@pytest.fixture(scope="module")
def base():
    return {"datasets": tdata.study(), "meta": {}}


def test_six_sample_studies_one_per_disease_area_each_fully_described():
    """R: test-studies.R › six sample studies, one per disease area, each fully described"""
    assert list(STUDIES) == ["oncology", "cardiology", "neurology", "immunology", "infectious_disease", "metabolic"]
    tab = studies.study_table()
    assert list(tab["title"]) == ["HORIZON-Lung", "CARDIA-HF", "NEUROVISTA-AD", "RESOLVE-RA", "CURE-B", "BALANCE-T2D"]
    for sid, p in STUDIES.items():
        assert len(p["arms"]) == 4, sid
        assert p["reference"] in [a["key"] for a in p["arms"]], sid
        assert {"STRATA1", "STRATA2", "BMRKR1", "BMRKR2"} <= set(p["vars"]), sid
        assert {"status", "reasons"} <= set(p["disposition"]), sid
        assert p["primary_endpoint"] in p["tte"], sid


def test_study_settings_are_completed_and_checked():
    """R: test-studies.R › study settings are completed and checked"""
    s = studies.study_settings("oncology")
    assert s["arms"] == 2 and s["effect"] == "designed" and s["patients"] is None
    assert studies.study_settings(None) is None
    with pytest.raises(StudyError, match="Unknown sample study"):
        studies.study_settings("dermatology")
    with pytest.raises(StudyError, match="between 1 and 4"):
        studies.study_settings({"id": "oncology", "arms": 5})
    with pytest.raises(StudyError, match="effect"):
        studies.study_settings({"id": "oncology", "effect": "huge"})
    with pytest.raises(ingest.IngestError, match="never reshaped"):
        ingest.source_config("parquet", study="oncology")
    assert ingest.source_fingerprint(ingest.source_config("bundled")) != \
        ingest.source_fingerprint(ingest.source_config("bundled", study="oncology"))
    assert app.data_label(ingest.source_config("bundled", study="oncology"), 386) == "HORIZON-Lung (LUM-ONC-301) \u00b7 386 subjects"


def test_every_study_reshapes_the_patients(base):
    """R: test-studies.R › every study reshapes the patients: arms, population, countries, variables, events, disposition"""
    n0 = len(base["datasets"]["ADSL"])
    spec = studies.study_spec()
    for sid, p in STUDIES.items():
        r = studies.study_apply(base, sid)
        d = r["datasets"]
        a = d["ADSL"]
        # size and identifiers: every record belongs to a patient of the study
        assert len(a) == min(n0, p["patients"]), sid
        assert a["USUBJID"].str.startswith(p["id_prefix"] + "-").all(), sid
        assert (a["STUDYID"] == p["study_id"]).all(), sid
        assert not a["USUBJID"].duplicated().any(), sid
        for nm, df in d.items():
            if nm != "ADSL" and "USUBJID" in df:
                assert set(df["USUBJID"].dropna()) <= set(a["USUBJID"]), (sid, nm)
        # arms: the designed ones, with their allocation ratio (within 2 patients a stratum)
        arms = [x for x in p["arms"] if x["rank"] <= p["default_arms"]]
        assert list(a["ARM"].cat.categories) == [x["label"] for x in arms], sid
        ratio = np.array([x.get("ratio") or 1 for x in arms], float)
        counts = a["ARM"].value_counts().reindex([x["label"] for x in arms]).to_numpy()
        assert (np.abs(counts - len(a) * ratio / ratio.sum()) <= 2 * a["STRATA1"].nunique()).all(), sid
        assert list(a["ACTARM"].astype(str)) == list(a["ARM"].astype(str))
        # population and countries
        assert abs(a["AGE"].mean() - p["population"]["age"]["mean"]) <= 0.05 * p["population"]["age"]["mean"], sid
        assert a["AGE"].between(p["population"]["age"]["min"], p["population"]["age"]["max"]).all(), sid
        assert abs((a["SEX"] == "F").mean() - p["population"]["female"]) <= 0.01 * p["population"]["female"] + 1 / len(a), sid
        assert set(p["countries"]) <= set(a["COUNTRY"].cat.categories), sid
        assert list(a["REGION1"].astype(str)) == [spec["regions"][c] for c in a["COUNTRY"].astype(str)], sid
        # the disease's variables, with their labels
        for v in ("STRATA1", "STRATA2", "BMRKR2"):
            assert list(a[v].cat.categories) == p["vars"][v]["levels"], (sid, v)
            assert a.attrs["labels"][v] == p["vars"][v]["label"], (sid, v)
        # ADSL's columns travel to the other datasets
        m = a.set_index("USUBJID")
        ae = d["ADAE"]
        assert list(ae["ACTARM"].astype(str)) == list(m.loc[ae["USUBJID"], "ACTARM"].astype(str)), sid
        assert list(ae["SEX"].astype(str)) == list(m.loc[ae["USUBJID"], "SEX"].astype(str)), sid
        # adverse events: the disease's terms, none of the terms they replace (whatever their case)
        terms = {k.upper(): v for k, v in p["ae"]["terms"].items()}
        new_terms = {v[0].upper() for v in terms.values()}
        upper = set(ae["AEDECOD"].astype(str).str.upper())
        assert not (upper & (set(terms) - new_terms)), sid
        soc_of = {v[0].upper(): v[1].upper() for v in terms.values()}
        hit = ae["AEDECOD"].astype(str).str.upper().isin(soc_of)
        assert list(ae.loc[hit, "AEBODSYS"].astype(str).str.upper()) == [soc_of[t.upper()] for t in ae.loc[hit, "AEDECOD"].astype(str)], sid
        # disposition: the study's reasons; a death is a death everywhere
        reasons = set(p["disposition"]["reasons"]) | {p["disposition"].get("endpoint_reason")}
        assert set(a["DCSREAS"].dropna().astype(str)) <= reasons, sid
        assert list(a["DCSREAS"].isna()) == list(a["EOSSTT"].astype(str) != "DISCONTINUED"), sid
        if "DTHFL" in a:
            assert list(a["DTHFL"].astype(str) == "Y") == list(a["DCSREAS"].astype(str) == "DEATH"), sid
        # the endpoint's label; the study's description
        ep = d["ADTTE"][d["ADTTE"]["PARAMCD"] == p["primary_endpoint"]]
        assert list(ep["PARAM"].astype(str).unique()) == [p["tte"][p["primary_endpoint"]]["label"]], sid
        assert r["meta"]["study"]["title"] == p["title"]
        assert r["meta"]["study"]["reference_arm"] == [x["label"] for x in arms if x["key"] == p["reference"]][0]


def test_designed_effects_show_no_effects_reproducible_rng_untouched(base):
    """R: test-studies.R › designed effects show; no effects: the arms differ by chance only; reproducible, RNG untouched"""
    def arm_events(r):
        ep = r["datasets"]["ADTTE"]
        ep = ep[ep["PARAMCD"] == "OS"]
        return (ep["CNSR"] == 0).groupby(ep["ARM"].astype(str)).mean()
    designed = studies.study_apply(base, {"id": "oncology", "seed": 7})
    ev = arm_events(designed)
    st = designed["meta"]["study"]
    assert ev[st["focus_arm"]] < ev[st["reference_arm"]]
    # diarrhoea is removed for some placebo patients: less frequent there
    ae, a = designed["datasets"]["ADAE"], designed["datasets"]["ADSL"]
    had = a["USUBJID"].isin(ae.loc[ae["AEDECOD"].astype(str).str.upper() == "DIARRHOEA", "USUBJID"])
    share = had.groupby(a["ACTARM"].astype(str)).mean()
    assert share[st["reference_arm"]] < share[st["focus_arm"]]
    # without effects, no adverse event is removed (the same seed: the same patients)
    none = studies.study_apply(base, {"id": "oncology", "seed": 7, "effect": "none"})
    assert "No treatment effects" in none["meta"]["study"]["showcase"]
    assert len(none["datasets"]["ADAE"]) > len(designed["datasets"]["ADAE"])
    # the same seed, the same study; nobody else's random numbers change
    random.seed(1)
    np.random.seed(1)
    before = (random.random(), np.random.random())
    random.seed(1)
    np.random.seed(1)
    again = studies.study_apply(base, {"id": "oncology", "seed": 7})
    assert (random.random(), np.random.random()) == before
    pd.testing.assert_frame_equal(again["datasets"]["ADSL"], designed["datasets"]["ADSL"])
    # other arms and patients
    three = studies.study_apply(base, {"id": "oncology", "arms": 3, "patients": 150, "allocation": "equal"})
    t = three["datasets"]["ADSL"]
    assert len(t["ARM"].cat.categories) == 3 and len(t) == 150
    assert (abs(t["ARM"].value_counts() - 50) <= 3).all()


def test_the_pipeline_builds_a_sample_study_without_touching_the_disk_cache(local_options):
    """R: test-studies.R › the pipeline builds a sample study, without touching the disk cache of the app's data"""
    res = pipeline.load_data("bundled", study="neurology", use_cache=False)
    assert res["meta"]["study"]["title"] == "NEUROVISTA-AD"
    assert res["source"]["study"]["id"] == "neurology"
    assert contract.validate_adam({k: v for k, v in res["datasets"].items() if k in contract.adam_contract()})
    assert res["datasets"]["ADAE"]["USUBJID"].str.startswith("NEU303-").all()
    assert not (local_options / "cache" / "zeal_adam.pkl").exists()
