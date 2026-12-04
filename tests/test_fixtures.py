# SPDX-License-Identifier: MIT
"""The synthetic SDTM: reproducible, conformant to its spec, consistent
across domains, and carrying every golden edge case."""
import hashlib
import json
import re

import pandas as pd
import pytest

from zeal.compat import is_text

from zeal import fixtures
from zeal.paths import FIXTURES

SPEC = json.loads((fixtures.Path(fixtures.__file__).parent / "specs" / "sdtm.json").read_text())
DOMAINS = SPEC["domains"]
ISO = re.compile(SPEC["iso8601"]["pattern"])


def test_committed_files_are_what_the_generator_writes(tmp_path):
    """Same seed, byte-identical files: the committed fixtures are reproducible."""
    fresh = fixtures.write_sdtm(tmp_path)
    committed = json.loads((FIXTURES / "manifest.json").read_text())
    assert fresh == committed
    for name, meta in committed["files"].items():
        assert hashlib.sha256((FIXTURES / meta["file"]).read_bytes()).hexdigest() == meta["sha256"], name


def test_another_seed_gives_other_data(tmp_path):
    a = fixtures.make_sdtm(1)["DM"]
    b = fixtures.make_sdtm(2)["DM"]
    assert not a["AGE"].equals(b["AGE"])


@pytest.mark.parametrize("domain", list(DOMAINS))
def test_variables_and_order(sdtm, domain):
    assert list(sdtm[domain].columns) == DOMAINS[domain]["vars"]


@pytest.mark.parametrize("domain", list(DOMAINS))
def test_keys_are_unique(sdtm, domain):
    df = sdtm[domain]
    assert not df.duplicated(DOMAINS[domain]["keys"]).any()


@pytest.mark.parametrize("domain", list(DOMAINS))
def test_controlled_terms(sdtm, domain):
    df = sdtm[domain]
    for var, terms in DOMAINS[domain].get("ct", {}).items():
        bad = set(df[var].astype(str)) - set(terms)
        assert not bad, f"{domain}.{var}: {bad}"


@pytest.mark.parametrize("domain", list(DOMAINS))
def test_dtc_are_iso8601(sdtm, domain):
    df = sdtm[domain]
    for c in [c for c in df.columns if c.endswith("DTC")]:
        bad = [v for v in df[c] if v != "" and not ISO.match(v)]
        assert not bad, f"{domain}.{c}: {bad[:3]}"


@pytest.mark.parametrize("domain", [d for d in DOMAINS if d != "SUPPDM"])
def test_domain_and_studyid(sdtm, domain):
    df = sdtm[domain]
    assert set(df["STUDYID"]) == {fixtures.STUDYID}
    assert set(df["DOMAIN"]) == {domain}


@pytest.mark.parametrize("domain", [d for d in DOMAINS if d.endswith("SEQ") or d in ("EX", "DS", "AE", "VS")])
def test_seq_runs_1_to_n_per_subject(sdtm, domain):
    df = sdtm[domain]
    seq = domain + "SEQ"
    for _, g in df.groupby("USUBJID"):
        assert list(g[seq]) == list(range(1, len(g) + 1))


def test_every_subject_is_in_dm(sdtm):
    dm = set(sdtm["DM"]["USUBJID"])
    for d in ("SUPPDM", "EX", "DS", "AE", "VS"):
        assert set(sdtm[d]["USUBJID"]) <= dm, d


def test_study_shape(sdtm):
    dm = sdtm["DM"]
    assert len(dm) == fixtures.N_RANDOMISED + fixtures.N_SCREEN_FAIL
    assert (dm["ARMCD"] == "SCRNFAIL").sum() == fixtures.N_SCREEN_FAIL
    counts = dm.loc[dm["ARMCD"] != "SCRNFAIL", "ARMCD"].value_counts()
    assert set(counts.index) == {"ARM A", "ARM B", "ARM C"}
    assert counts.max() - counts.min() <= 2  # blocks of 3


def test_screen_failures_have_no_treatment(sdtm):
    sf = set(sdtm["DM"].loc[sdtm["DM"]["ARMCD"] == "SCRNFAIL", "USUBJID"])
    assert not sf & set(sdtm["EX"]["USUBJID"])
    assert not sf & set(sdtm["AE"]["USUBJID"])


def test_rfxstdtc_is_the_first_exposure(sdtm):
    ex = sdtm["EX"].groupby("USUBJID")["EXSTDTC"].min()
    dm = sdtm["DM"].set_index("USUBJID")
    treated = dm.loc[dm["RFXSTDTC"] != ""]
    assert (treated["RFXSTDTC"] == ex.reindex(treated.index)).all()


def test_deaths_agree_between_dm_and_ds(sdtm):
    dm_dead = set(sdtm["DM"].loc[sdtm["DM"]["DTHFL"] == "Y", "USUBJID"])
    ds = sdtm["DS"]
    ds_dead = set(ds.loc[(ds["DSDECOD"] == "DEATH") & (ds["DSSCAT"] == "STUDY PARTICIPATION"), "USUBJID"])
    assert dm_dead == ds_dead
    assert len(dm_dead) >= 3


def test_fatal_aes_only_for_deaths(sdtm):
    fatal = set(sdtm["AE"].loc[sdtm["AE"]["AESDTH"] == "Y", "USUBJID"])
    dead = set(sdtm["DM"].loc[sdtm["DM"]["DTHFL"] == "Y", "USUBJID"])
    assert fatal <= dead
    assert (sdtm["AE"].loc[sdtm["AE"]["AESDTH"] == "Y", "AEOUT"] == "FATAL").all()


def test_dose_dates_are_ordered(sdtm):
    ex = sdtm["EX"]
    assert (ex["EXSTDTC"].str[:10] <= ex["EXENDTC"].str[:10]).all()


def test_golden_subjects_carry_their_edge_case(sdtm):
    dm = sdtm["DM"].set_index("SUBJID")
    ex, ds, vs, supp = sdtm["EX"], sdtm["DS"], sdtm["VS"], sdtm["SUPPDM"]
    u = lambda s: dm.loc[s, "USUBJID"]
    assert dm.loc["0001", "AGE"] == 45 and dm.loc["0002", "AGE"] == 44
    assert dm.loc["0003", "ACTARMCD"] == "NOTTRT" and u("0003") not in set(ex["USUBJID"])
    e4 = ex[ex["USUBJID"] == u("0004")].sort_values("EXSEQ")
    assert dm.loc["0004", "ARMCD"] == "ARM A" and e4.iloc[0]["EXDOSE"] == 0 and e4.iloc[1]["EXDOSE"] > 0
    assert ex[ex["USUBJID"] == u("0005")].iloc[0]["EXSTDTC"].endswith("T09:30")
    assert len(dm.loc["0008", "DTHDTC"]) == 7  # YYYY-MM
    assert not ((vs["USUBJID"] == u("0009")) & (vs["VSTESTCD"] == "HEIGHT")).any()
    assert not ((supp["USUBJID"] == u("0010")) & (supp["QNAM"] == "BMRKR2")).any()
    eos = ds[(ds["DSSCAT"] == "STUDY PARTICIPATION")]
    assert u("0011") not in set(eos["USUBJID"])
    assert eos.loc[eos["USUBJID"] == u("0012"), "DSDECOD"].tolist() == ["ADVERSE EVENT"]
    manifest = json.loads((FIXTURES / "manifest.json").read_text())
    assert set(manifest["golden"]) == {f"{fixtures.STUDYID}-101-{k}" for k in fixtures.GOLDEN}


def test_read_sdtm_types(sdtm):
    assert pd.api.types.is_numeric_dtype(sdtm["DM"]["AGE"])
    assert pd.api.types.is_numeric_dtype(sdtm["EX"]["EXDOSE"])
    assert is_text(sdtm["DM"]["DTHFL"])  # text stays text, '' = missing
