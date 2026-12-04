# SPDX-License-Identifier: MIT
"""test-ae-dictionary.R: readable names for the placeholder AE codes of
random.cdisc.data-style data (zeal.tlg.dictionaries)."""
import warnings

import pandas as pd
import pytest

from zeal.tlg import dictionaries as D


def test_dictionary_names_are_unique_within_each_hierarchy_level():
    """R: test-ae-dictionary.R › dictionary names are unique within each hierarchy level (no merged AE groups)"""
    for depth in {D.code_depth(c) for c in D.AE}:
        names = [v for k, v in D.AE.items() if D.code_depth(k) == depth]
        assert len(names) == len(set(names)), depth


def test_every_coded_term_has_its_parent_levels_in_the_dictionary():
    """R: test-ae-dictionary.R › every coded term has its parent levels in the dictionary"""
    for code in D.AE:
        if D.code_depth(code) > 1:
            assert code.rsplit(".", 1)[0] in D.AE, code


def test_whole_value_codes_are_decoded_at_every_level():
    """R: test-ae-dictionary.R › whole-value codes are decoded at every level"""
    assert D.decode_ae_values(["cl A", "cl B.2", "hlgt C.2.1", "hlt D.1.1.4", "dcd D.1.1.4.2", "llt A.1.1.1.1", "trm A.1.1.1.2"]) == [
        "Gastrointestinal disorders", "Vascular disorders", "Allergic conditions", "Headaches NEC", "Headache", "Diarrhoea", "Nausea"]


def test_unknown_codes_plain_names_and_na_pass_through_unchanged():
    """R: test-ae-dictionary.R › unknown codes, plain names and NA pass through unchanged"""
    assert D.decode_ae_values(["dcd Z.9.9.9.9", "Headache", None, ""]) == ["dcd Z.9.9.9.9", "Headache", None, ""]


def test_codes_embedded_in_basket_names_are_decoded_without_partial_matches():
    """R: test-ae-dictionary.R › codes embedded in basket names are decoded without partial matches"""
    assert D.decode_ae_text(["C.1.1.1.3/B.2.2.3.1 AESI", "Y.9.9.9.9 AESI", "A.1.1.1.12", None]) == [
        "Pneumonia/Hypotension AESI", "Y.9.9.9.9 AESI", "A.1.1.1.12", None]


def test_recoding_keeps_factor_levels_order_na_and_column_labels():
    """R: test-ae-dictionary.R › recoding keeps factor levels order, NA and column labels"""
    f = pd.Series(pd.Categorical(["dcd A.1.1.1.2", "dcd A.1.1.1.1", None], categories=["dcd A.1.1.1.2", "dcd A.1.1.1.1"]))
    out = D.recode_column(f, D.decode_ae_values)
    assert isinstance(out.dtype, pd.CategoricalDtype)
    assert list(out.cat.categories) == ["Nausea", "Diarrhoea"]
    assert out.astype(object).where(out.notna(), None).tolist() == ["Nausea", "Diarrhoea", None]
    ch = pd.Series(["cl A", "cl B", "cl A"], dtype=object)
    assert D.recode_column(ch, D.decode_ae_values).tolist() == ["Gastrointestinal disorders", "Cardiovascular disorders",
                                                                "Gastrointestinal disorders"]
    nums = pd.Series([1, 2, 3])
    assert D.recode_column(nums, D.decode_ae_values).tolist() == [1, 2, 3]
    # labels travel with the data frame: decode_ae_terms keeps them (next test)


def test_decode_ae_terms_recodes_all_ae_columns_and_warns_about_unknown_codes():
    """R: test-ae-dictionary.R › decode_ae_terms recodes all AE columns and warns about unknown codes"""
    adae = pd.DataFrame({"AETERM": ["trm A.1.1.1.1", "trm Q.1.1.1.1"], "AEDECOD": pd.Categorical(["dcd A.1.1.1.1", "dcd Q.1.1.1.1"]),
                         "AEBODSYS": ["cl A.1", "cl Q.1"], "SMQ01NAM": ["C.1.1.1.3/B.2.2.3.1 AESI", None],
                         "OTHER": ["dcd A.1.1.1.1", "x"]})
    adae.attrs["labels"] = {"AEDECOD": "Dictionary-Derived Term"}
    with pytest.warns(UserWarning, match="dcd Q.1.1.1.1"):
        out = D.decode_ae_terms(adae)
    assert out["AETERM"].tolist() == ["Diarrhoea", "trm Q.1.1.1.1"]
    assert out["AEDECOD"].astype(str).tolist() == ["Diarrhoea", "dcd Q.1.1.1.1"]
    assert [None if pd.isna(v) else v for v in out["SMQ01NAM"]] == ["Pneumonia/Hypotension AESI", None]  # NA stays NA (None or NaN: pandas 2 or 3)
    assert out["OTHER"].tolist() == adae["OTHER"].tolist()  # only AE term columns are touched
    assert out.shape == adae.shape
    assert out.attrs["labels"]["AEDECOD"] == "Dictionary-Derived Term"


def test_decode_ae_terms_is_silent_when_every_code_is_known():
    """R: test-ae-dictionary.R › decode_ae_terms is silent when every code is known"""
    adae = pd.DataFrame({"AEDECOD": ["dcd B.1.1.1.1", "dcd D.2.1.5.3"], "AESOC": ["cl B", "cl D"]})
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        out = D.decode_ae_terms(adae)
    assert out["AEDECOD"].tolist() == ["Myocardial infarction", "Fatigue"]


def test_decoding_is_idempotent():
    """R: test-ae-dictionary.R › decoding is idempotent (already-decoded data is left alone)"""
    once = D.decode_ae_terms(pd.DataFrame({"AEDECOD": ["dcd A.1.1.1.1", "dcd C.1.1.1.3"]}))
    assert D.decode_ae_terms(once).equals(once)
