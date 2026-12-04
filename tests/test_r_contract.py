# SPDX-License-Identifier: MIT
"""Crosscheck: the ADSL Zeal builds from SDTM meets every contract Gen 4
already has for ADSL, read from Gen 4's own files:

  adam_contract()$ADSL             R/ingest.R: what the app needs
  adam_app_defaults()              R/ingest.R: values selected by default
  validate_adam()                  R/ingest.R: one row per subject, ...
  preprocess_adsl()                the AGEGR1 rule (R/preprocess.R, held in contracts.json)
  html_columns()$ADSL     R/html_app.R: what the offline page packs
  the engine's prepare()           zeal_engine.js
  the ADSL schema of the app       what the canvas's column pickers offer
  the 139 TLG templates            the ADSL columns they read
"""
import re

import pandas as pd
import pytest

from zeal import graph, r_build

pytestmark = pytest.mark.r_contract


def test_adam_contract_adsl(adsl):
    need = r_build.adam_contract()["ADSL"]
    assert len(need) == 17
    assert [c for c in need if c not in adsl.columns] == []


def test_validate_adam_rules(adsl):
    # validate_adam(): a data.frame with rows, one row per subject, join keys present
    assert len(adsl) > 0
    assert not adsl["USUBJID"].duplicated().any()
    assert {"STUDYID", "USUBJID"} <= set(adsl.columns)


def test_app_default_selections_exist(adsl):
    for ds, var, values in r_build.app_defaults():
        if ds != "ADSL":
            continue
        assert set(values) <= set(adsl[var].dropna()), f"{var}: {values}"


def test_agegr1_rule_is_the_r_apps(adsl):
    """preprocess_adsl(): AGE < 45 ~ "<45", AGE >= 45 ~ ">=45" (read from R/preprocess.R
    into zeal/library/contracts.json before Gen 4's R sources were removed)."""
    rule = r_build.contracts()["agegr1"]
    cut = rule["cut"]
    assert cut == 45
    expect = adsl["AGE"].map(lambda a: rule["below"] if a < cut else rule["from"])
    assert (adsl["AGEGR1"] == expect).all()
    assert set(adsl["AGEGR1"]) == {"<45", ">=45"}


def test_offline_page_and_engine_columns(adsl):
    packed = r_build.html_source_columns()["ADSL"]
    engine = r_build.engine_adsl_columns()
    assert [c for c in packed if c not in adsl.columns] == []
    assert [c for c in engine if c not in adsl.columns] == []


def test_every_column_of_the_apps_adsl(adsl):
    """The 29 columns the app's ADSL has (the canvas's column pickers), with
    compatible types: numbers stay numbers, text stays text."""
    app = r_build.app_adsl_schema()
    assert len(app) == 29
    missing = [c["n"] for c in app if c["n"] not in adsl.columns]
    assert missing == []
    ours = {c["n"]: c["t"] for c in graph.schema_of(adsl)}
    numeric = {"num", "int"}
    clash = {c["n"]: (c["t"], ours[c["n"]]) for c in app if (c["t"] in numeric) != (ours[c["n"]] in numeric)}
    assert clash == {}


def test_template_adsl_columns(adsl):
    """Every ADSL column the TLG templates read; among them those the app's
    own ADSL lacks (AEL04, DSL02, DSUR4, DTHT01 fail on it today)."""
    used = r_build.template_adsl_columns()
    missing = sorted(c for c in used if c not in adsl.columns)
    assert missing == []
    app = {c["n"] for c in r_build.app_adsl_schema()}
    fixed = sorted(c for c in used if c not in app)
    assert fixed == ["DTHADY", "DTHCAUS", "DTHDT", "EOSDT", "EOSDY", "LDDTHELD", "LDDTHGR1", "TRTSDTM"]


def test_templates_that_fail_on_the_bundled_data_for_adsl_reasons():
    """The page's build: which ADSL-rooted blocks failed for a missing column."""
    p = r_build.payload()["canvas"]["templates"]
    failing = {}
    for tid, t in p.items():
        nodes = {n["id"]: n for n in t["graph"]["nodes"]}
        for nid, st in t["status"]["nodes"].items():
            if st.get("state") != "error":
                continue
            n = nodes[nid]
            while n.get("input"):
                n = nodes[n["input"]]
            m = re.search(r"object '(\w+)' not found", st["error"])
            if n.get("dataset") == "ADSL" and m:
                failing[tid] = m.group(1)
    assert failing == {"AEL04": "TRTSDTM", "DSL02": "EOSDT", "DSUR4": "DTHDT", "DTHT01": "LDDTHGR1"}


def test_flags_are_y_n_like_the_apps(adsl):
    # the app filters with SAFFL == "Y" / ITTFL == "Y": text Y / N, never booleans
    for f in ("SAFFL", "ITTFL"):
        assert set(adsl[f]) <= {"Y", "N"}
        assert adsl[f].dtype == object
