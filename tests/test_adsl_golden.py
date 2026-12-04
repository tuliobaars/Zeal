# SPDX-License-Identifier: MIT
"""Golden subjects: expected ADSL values worked out by hand from the SDTM
rows (fixtures/sdtm/, see zeal.fixtures.GOLDEN), not by either program.
A third opinion next to the production program and the QC program."""
import math

import pandas as pd
import pytest

T = pd.Timestamp
NA = None

EXPECTED = {
    # age cut-off inclusive on the upper group; a full row of ordinary values
    "0001": dict(AGE=45, AGEGR1=">=45", TRTSDTM=T("2024-05-28 00:00:00"), TRTSTMF="H", TRTSDT=T("2024-05-28"),
                 TRTEDTM=T("2025-01-13 23:59:59"), TRTETMF="H", TRTDURD=231, RANDDT=T("2024-05-27"), ITTFL="Y", SAFFL="Y",
                 EOTSTT="COMPLETED", EOSSTT="COMPLETED", EOSDT=T("2025-02-10"), EOSDY=259, DCSREAS=NA, DCTREAS=NA,
                 HEIGHTBL=178.2, WEIGHTBL=74.0, BMIBL=23.3, REGION1="North America", STRATA1="C", STRATA2="S1",
                 BMRKR1=3.179, BMRKR2="LOW", TRT01P="B: Placebo", TRT01A="B: Placebo", DTHFL=NA, DTHDT=NA, DTHCAT=NA),
    "0002": dict(AGE=44, AGEGR1="<45"),
    # randomised, never dosed
    "0003": dict(ITTFL="Y", SAFFL="N", TRTSDTM=NA, TRTSDT=NA, TRTDURD=NA, ACTARMCD="NOTTRT", ACTARM="Not Treated",
                 TRT01P="A: Drug X", TRT01A=NA, EOTSTT=NA, DCTREAS=NA, EOSSTT="DISCONTINUED",
                 DCSREAS="WITHDRAWAL BY SUBJECT", EOSDT=T("2024-06-13"), EOSDY=NA),
    # EXDOSE 0 in an active arm first: TRTSDTM is the next valid dose (EXSEQ 2)
    "0004": dict(TRTSDTM=T("2023-10-01 00:00:00"), TRTSTMF="H", TRTEDTM=T("2024-03-16 23:59:59"), TRTDURD=168),
    # a start with a time: kept, no flag (seconds imputed silently); placebo EXDOSE 0 counts
    "0005": dict(TRTSDTM=T("2023-06-12 09:30:00"), TRTSTMF=NA, TRTSDT=T("2023-06-12"),
                 TRTEDTM=T("2025-06-15 23:59:59"), TRTETMF="H", SAFFL="Y"),
    # death after a fatal AE
    "0006": dict(DTHFL="Y", DTHDT=T("2025-06-30"), DTHDTF=NA, DTHADY=393, DTHCAUS="MYOCARDIAL INFARCTION",
                 DTHCAT="ADVERSE EVENT", LDDTHELD=36, LDDTHGR1=">30", EOSSTT="DISCONTINUED", DCSREAS="DEATH",
                 EOTSTT="DISCONTINUED", DCTREAS="DEATH"),
    # death, no fatal AE: the disposition term
    "0007": dict(DTHDT=T("2024-04-30"), DTHCAUS="PROGRESSIVE DISEASE", DTHCAT="PROGRESSIVE DISEASE", LDDTHELD=18,
                 LDDTHGR1="<=30"),
    # partial date of death (2025-04): the 1st, flagged D; the same in EOSDT
    "0008": dict(DTHDTC="2025-04", DTHDT=T("2025-04-01"), DTHDTF="D", DTHCAUS="UNKNOWN", DTHCAT="OTHER",
                 LDDTHELD=54, LDDTHGR1=">30", EOSDT=T("2025-04-01")),
    # no baseline height
    "0009": dict(HEIGHTBL=math.nan, WEIGHTBL=85.4, BMIBL=math.nan),
    # no BMRKR2 in SUPPDM
    "0010": dict(BMRKR2=NA, BMRKR1=5.63, STRATA1="C"),
    # in the study at the cut
    "0011": dict(EOSSTT="ONGOING", EOSDT=NA, DCSREAS=NA, EOTSTT="ONGOING", DCTREAS=NA),
    "0012": dict(EOSSTT="DISCONTINUED", DCSREAS="ADVERSE EVENT", EOTSTT="DISCONTINUED", DCTREAS="ADVERSE EVENT",
                 EOSDT=T("2024-10-01")),
}


def same(a, b):
    if b is None or (isinstance(b, float) and math.isnan(b)):
        return a is None or pd.isna(a)
    if isinstance(b, float):
        return a is not None and not pd.isna(a) and math.isclose(float(a), b, abs_tol=1e-9)
    if isinstance(b, pd.Timestamp):
        return a is not None and not pd.isna(a) and pd.Timestamp(a) == b
    return a == b


@pytest.mark.parametrize("subjid", sorted(EXPECTED))
def test_golden_subject(by_subject, subjid):
    row = by_subject.loc[subjid]
    wrong = {k: (row[k], v) for k, v in EXPECTED[subjid].items() if not same(row[k], v)}
    assert wrong == {}


def test_screen_failures_are_not_in_adsl(adsl, sdtm):
    sf = set(sdtm["DM"].loc[sdtm["DM"]["ARMCD"] == "SCRNFAIL", "USUBJID"])
    assert len(sf) == 20 and not sf & set(adsl["USUBJID"])
    assert len(adsl) == 400


def test_population_counts(adsl):
    assert (adsl["ITTFL"] == "Y").sum() == 400
    assert (adsl["SAFFL"] == "Y").sum() == 399  # 0003 never dosed
    assert (adsl["SAFFL"] == "N").sum() == 1
