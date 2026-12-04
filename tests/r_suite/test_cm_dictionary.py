# SPDX-License-Identifier: MIT
"""test-cm-dictionary.R: concomitant medications, placeholder codes -> real
names (zeal.tlg.dictionaries)."""
import re

import pandas as pd
import pytest

from zeal.tlg import dictionaries as D

from .conftest import scenario, scenarios


def test_every_medication_has_a_distinct_name_a_reported_name_and_a_class():
    """R: test-cm-dictionary.R › every medication has a distinct name, a reported name and a class"""
    d = D.cm_dictionary()
    assert len(d["medication"]) == 9 and len(set(d["medication"].values())) == 9
    assert {k.replace("medname ", "") for k in d["medication"]} == set(d["reported"])
    assert set(d["class"]) == {"medcl A", "medcl B", "medcl C"}
    for k, (lev, width) in enumerate(zip(sorted(d["atc_code"]), (1, 3, 4, 5))):
        codes = d["atc_code"][lev]
        assert len(codes) == 8, lev
        assert all(len(c) == width for c in codes.values()), lev  # WHO ATC codes: 1, 3, 4 and 5 characters
    assert len(set(d["atc_code"]["ATC4CD"].values())) == 8  # the chemical subgroups of the paths are distinct
    flat = " ".join(str(v) for part in d.values() for v in (part.values() if isinstance(part, dict) else [part])
                    for v in (v.values() if isinstance(v, dict) else [v]))
    assert not re.search(r"medname|medcl|ATCCLAS|_[0-9]/", flat)


def test_decoding_keeps_rows_labels_and_factor_ness_unknown_codes_are_kept_with_a_warning():
    """R: test-cm-dictionary.R › decoding keeps rows, labels and factor-ness; unknown codes are kept with a warning"""
    cm = pd.DataFrame({"CMDECOD": pd.Categorical(["medname B_1/4", "medname C_2/2", "PARACETAMOL"]),
                       "CMTRT": ["B_1/4", "C_2/2", "TYLENOL"], "CMCLAS": ["medcl B", "medcl C", "medcl A"],
                       "ATC2": ["ATCCLAS2 B p2", "ATCCLAS2 C p3", "ATCCLAS2 A"], "ATC2CD": ["ATCCLAS2 B p2", "ATCCLAS2 C p3", "ATCCLAS2 A"]})
    cm.attrs["labels"] = {"CMDECOD": "Standardized Medication Name"}
    out = D.decode_cm_terms(cm)
    assert len(out) == 3 and isinstance(out["CMDECOD"].dtype, pd.CategoricalDtype)
    assert out.attrs["labels"]["CMDECOD"] == "Standardized Medication Name"
    assert out["CMDECOD"].astype(str).tolist() == ["ATORVASTATIN", "AMPICILLIN", "PARACETAMOL"]
    assert out["CMTRT"].tolist() == ["LIPITOR", "AMPICILLIN 500MG", "TYLENOL"]
    assert out["CMCLAS"].tolist() == ["LIPID MODIFYING AGENTS", "ANTIBACTERIALS FOR SYSTEMIC USE", "ANTIINFLAMMATORY AGENTS (NSAIDS)"]
    assert out["ATC2"].tolist() == ["LIPID MODIFYING AGENTS", "OPHTHALMOLOGICALS", "ANTIINFLAMMATORY AND ANTIRHEUMATIC PRODUCTS"]
    assert out["ATC2CD"].tolist() == ["C10", "S01", "M01"]
    with pytest.warns(UserWarning, match="medname D_1/1"):
        D.decode_cm_terms(pd.DataFrame({"CMDECOD": ["medname D_1/1"]}))


@pytest.mark.parametrize("sc", scenarios())
def test_adcm_has_real_medication_names_and_as_many_medications_as_before(sc):
    """R: test-cm-dictionary.R › [%s] ADCM has real medication names, and as many medications as before"""
    raw = scenario(sc)["raw"]["ADCM"]
    cm = scenario(sc)["processed"]["datasets"]["ADCM"]
    assert len(cm) == len(raw)
    for col in [c for c in ("CMDECOD", "CMTRT", "CMCLAS", "ATC1", "ATC2", "ATC3", "ATC4") if c in cm]:
        assert not cm[col].astype(str).str.contains(r"medname|medcl|ATCCLAS|^[A-Z]_[0-9]+/[0-9]+$", regex=True).any(), col
    assert cm["CMDECOD"].nunique() == raw["CMDECOD"].nunique()
