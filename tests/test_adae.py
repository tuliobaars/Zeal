# SPDX-License-Identifier: MIT
"""ADAE: golden records worked out by hand, the independent QC program, and
every contract Gen 4 has for ADAE."""
import math

import pandas as pd
import pytest

from zeal import graph, pipelines, qc, gen4
from zeal.paths import FIXTURES

T = pd.Timestamp
U = "ZEAL-001-101-"

EXPECTED = {
    # 0001: TRTSDT 2024-05-28, TRTEDT 2025-01-13 (+30 = 2025-02-12)
    ("0001", 3): dict(AEDECOD="COUGH", ASTDT=T("2024-05-27"), ASTDY=-1, TRTEMFL=None, ANL01FL=None, AOCCFL=None),
    ("0001", 4): dict(AEDECOD="NAUSEA", ASTDT=T("2024-05-28"), ASTDY=1, ADURN=3, ADURU="DAYS", TRTEMFL="Y", ANL01FL="Y",
                      AOCCFL="Y", AOCCSFL="Y", AOCCPFL="Y"),
    ("0001", 5): dict(AEDECOD="FATIGUE", ASTDT=T("2025-02-12"), TRTEMFL="Y", AOCCFL=None, AOCCPFL="Y"),
    ("0001", 6): dict(AEDECOD="PYREXIA", ASTDT=T("2025-02-13"), TRTEMFL=None, AOCCPFL=None),
    # 0002: TRTSDT 2024-05-17
    ("0002", 3): dict(AEDECOD="RASH", AESTDTC="2024-05", ASTDT=T("2024-05-17"), ASTDTF="D", ASTDY=1, AENDT=T("2024-05-27"),
                      AENDTF=None, ADURN=11, TRTEMFL="Y", SMQ01NAM="Severe cutaneous adverse reactions (SMQ)", SMQ01SC="BROAD",
                      SMQ02NAM=None, CQ01NAM=None),
    ("0002", 4): dict(AEDECOD="BACK PAIN", ASTDT=T("2024-07-01"), ASTDTF="D", AENDT=T("2024-08-31"), AENDTF="D", ADURN=62,
                      ASTDY=46, TRTEMFL="Y"),
    ("0002", 5): dict(AEDECOD="DIZZINESS", AENDT=None, AENDY=None, ADURN=None, ADURU=None, ASTDY=21, TRTEMFL="Y"),
    # 0005: TRTSDTM 2023-06-12T09:30 and an AE on 2023-06-12
    ("0005", 6): dict(AEDECOD="VOMITING", ASTDT=T("2023-06-12"), ASTDY=1, TRTEMFL="Y", AOCCFL="Y", AOCCPFL="Y"),
    ("0005", 4): dict(AEDECOD="VOMITING", TRTEMFL="Y", AOCCPFL=None),
    # 0009: HEADACHE on 03-09 (seq 3) and 04-08 (seq 2); DIZZINESS 03-24, same SOC
    ("0009", 3): dict(AEDECOD="HEADACHE", AOCCFL="Y", AOCCSFL="Y", AOCCPFL="Y"),
    ("0009", 2): dict(AEDECOD="HEADACHE", AOCCFL=None, AOCCSFL=None, AOCCPFL=None),
    ("0009", 4): dict(AEDECOD="DIZZINESS", AOCCFL=None, AOCCSFL=None, AOCCPFL="Y"),
    ("0009", 1): dict(AEDECOD="RASH", AOCCSFL="Y", AOCCPFL="Y", TRTA="A: Drug X", TRTP="A: Drug X"),
}


def same(a, b):
    if b is None:
        return a is None or pd.isna(a)
    if isinstance(b, pd.Timestamp):
        return a is not None and not pd.isna(a) and pd.Timestamp(a) == b
    if isinstance(b, float):
        return math.isclose(float(a), b)
    return a == b


@pytest.mark.parametrize("key", sorted(EXPECTED))
def test_golden_record(adae, key):
    subj, seq = key
    row = adae[(adae["USUBJID"] == U + subj) & (adae["AESEQ"] == seq)]
    assert len(row) == 1
    row = row.iloc[0]
    wrong = {k: (row[k], v) for k, v in EXPECTED[key].items() if not same(row[k], v)}
    assert wrong == {}


def test_shape(adae, sdtm):
    assert len(adae) == len(sdtm["AE"])
    assert not adae.duplicated(["STUDYID", "USUBJID", "AESEQ"]).any()
    # one AOCCFL per subject with a TEAE
    te = adae[adae["TRTEMFL"] == "Y"]
    assert (adae["AOCCFL"] == "Y").sum() == te["USUBJID"].nunique()
    assert (adae["ANL01FL"] == "Y").equals(adae["TRTEMFL"] == "Y")


def test_production_equals_qc(adae, adae_spec):
    q = qc.qc_adae(FIXTURES, qc.qc_adsl(FIXTURES))
    r = qc.compare(qc.normalize_prod(adae, adae_spec, key=("USUBJID", "AESEQ")), q, [v["name"] for v in adae_spec["variables"]])
    assert r["verdict"] == "PASS", qc.compare_report(r)
    assert r["values_compared"] == len(adae) * 68


@pytest.mark.parametrize("mutate,var", [
    (lambda d: d.assign(TRTEMFL=d["TRTEMFL"].where(d["ASTDY"] != 1, None)), "TRTEMFL"),   # the first dose day excluded
    (lambda d: d.assign(ASTDT=d["ASTDT"].where(d["ASTDTF"].isna(), d["ASTDT"] - pd.Timedelta(days=1))), "ASTDT"),
    (lambda d: d.assign(AOCCPFL=d["AOCCFL"]), "AOCCPFL"),
])
def test_qc_catches(adae, adae_spec, mutate, var):
    q = qc.qc_adae(FIXTURES, qc.qc_adsl(FIXTURES))
    r = qc.compare(qc.normalize_prod(mutate(adae.copy()), adae_spec, key=("USUBJID", "AESEQ")), q, [var])
    assert r["verdict"] == "FAIL"


def test_adae_alone_equals_adae_in_the_study(sdtm, adsl, adae):
    res = graph.run(pipelines.adae_graph(), dict(sdtm, ADSL=adsl))
    pd.testing.assert_frame_equal(res.result, adae)


def test_window_argument(sdtm, adsl):
    res = graph.run(pipelines.adae_graph(window=0), dict(sdtm, ADSL=adsl))
    a = res.result
    # window 0: FATIGUE at TRTEDT + 30 of 0001 is no longer treatment-emergent
    assert a.loc[(a["USUBJID"] == U + "0001") & (a["AESEQ"] == 5), "TRTEMFL"].isna().all()


# ---- Gen 4's contracts for ADAE ------------------------------------------------------------

pytestmark_g4 = pytest.mark.gen4_contract


@pytest.mark.gen4_contract
def test_adam_contract_adae(adae):
    need = gen4.adam_contract()["ADAE"]
    assert [c for c in need if c not in adae.columns] == []


@pytest.mark.gen4_contract
def test_engine_and_page_columns(adae):
    for cols in (gen4.engine_columns("ADAE"), gen4.html_source_columns()["ADAE"]):
        assert [c for c in cols if c not in adae.columns] == []


@pytest.mark.gen4_contract
def test_template_adae_columns(adae):
    used = gen4.template_columns("ADAE")
    missing = sorted(c for c in used if c not in adae.columns)
    # TRT02A: the second period's treatment, of crossover studies (AEL02_ED); this study has one period
    assert missing == ["TRT02A"]
    assert len(used) == 30


@pytest.mark.gen4_contract
def test_app_adae_schema(adae):
    """The app's ADAE (47 columns): all but its preprocessing helpers (TMP_*)."""
    app = [c["n"] for c in gen4.app_schema("ADAE")]
    assert len(app) == 47
    missing = [c for c in app if c not in adae.columns]
    assert missing == ["TMP_SMQ01", "TMP_SMQ02", "TMP_CQ01"]


@pytest.mark.gen4_contract
def test_flags_are_text_y_like_the_apps(adae):
    # Gen 4's AE tables filter ANL01FL == "Y" and SAFFL == "Y"
    assert set(adae["ANL01FL"].dropna()) == {"Y"}
    assert set(adae["SAFFL"].dropna()) <= {"Y", "N"}
