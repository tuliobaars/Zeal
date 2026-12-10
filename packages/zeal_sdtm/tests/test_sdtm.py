# SPDX-License-Identifier: MIT
"""Tests for the v1 SDTM seed: raw EDC loader and DM / AE mapping scaffold."""
from __future__ import annotations

import pytest

from zeal_sdtm import adam, compiler, contracts, fixtures, graph, runner, sdtm
from zeal_sdtm.table import Table


def test_raw_edc_fixture_generation_is_deterministic(tmp_path):
    m1 = fixtures.write_raw_edc_fixtures(tmp_path / "run1", n_subjects=16, seed=77)
    m2 = fixtures.write_raw_edc_fixtures(tmp_path / "run2", n_subjects=16, seed=77)
    assert m1 == m2
    assert m1["files"]["raw_dm.csv"]["rows"] == 16
    assert m1["files"]["raw_ae.csv"]["rows"] > 0

    loaded = sdtm.load_raw_edc(tmp_path / "run1")
    assert set(loaded) == {"RAW_DM", "RAW_AE"}
    assert loaded["RAW_DM"].nrows == 16


def test_raw_edc_loader_errors(tmp_path):
    with pytest.raises(sdtm.EDCLoadError, match="folder not found"):
        sdtm.load_raw_edc(tmp_path / "missing")

    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    with pytest.raises(sdtm.EDCLoadError, match="raw_dm.csv"):
        sdtm.load_raw_edc(empty_dir)

    (empty_dir / "raw_dm.csv").write_text("STUDY_ID,SITE_ID\nS1,01\n", encoding="utf-8")
    with pytest.raises(sdtm.EDCLoadError, match="missing required raw EDC columns"):
        sdtm.load_raw_edc(empty_dir)

    (empty_dir / "bad.csv").write_text("", encoding="utf-8")
    with pytest.raises(sdtm.EDCLoadError, match="no header columns"):
        sdtm.load_raw_edc_csv(empty_dir / "bad.csv")


def test_dm_mapping_scaffold_normalizes_and_validates(raw_edc):
    dm = sdtm.validate_dm(sdtm.dm_from_raw(raw_edc["RAW_DM"]))
    assert dm.nrows == raw_edc["RAW_DM"].nrows
    assert dm.columns == sdtm.DM_VARIABLES
    assert set(dm["DOMAIN"]) == {"DM"}
    assert set(dm["SEX"]) <= {"F", "M", "U"}
    assert set(dm["AGEU"]) == {"YEARS"}
    assert all(u.startswith("STUDY-001-SITE-") for u in dm["USUBJID"])
    assert dm.labels["USUBJID"] == "Unique Subject Identifier"

    # Study ID override
    dm_override = sdtm.dm_from_raw(raw_edc["RAW_DM"], study_id="CUSTOM-99")
    assert set(dm_override["STUDYID"]) == {"CUSTOM-99"}
    assert all(u.startswith("CUSTOM-99-") for u in dm_override["USUBJID"])


def test_dm_mapping_catches_duplicates_invalid_age_and_ct(raw_edc):
    dup_rows = [raw_edc["RAW_DM"].row(0), raw_edc["RAW_DM"].row(0)]
    dup_tbl = Table.from_records(dup_rows, columns=raw_edc["RAW_DM"].columns)
    with pytest.raises(adam.BlockError, match="duplicate subject keys"):
        sdtm.dm_from_raw(dup_tbl)

    bad_age = Table.from_records([dict(raw_edc["RAW_DM"].row(0), AGE_YRS="forty")], columns=raw_edc["RAW_DM"].columns)
    with pytest.raises(adam.BlockError, match="invalid AGE_YRS"):
        sdtm.dm_from_raw(bad_age)

    bad_sex = Table.from_records([dict(raw_edc["RAW_DM"].row(0), SEX_RAW="INVALID")], columns=raw_edc["RAW_DM"].columns)
    mapped = sdtm.dm_from_raw(bad_sex)
    with pytest.raises(adam.BlockError, match="SEX outside controlled terminology"):
        sdtm.validate_dm(mapped)


def test_ae_mapping_scaffold_links_dm_and_handles_edge_cases(raw_edc):
    mapped = sdtm.map_raw_to_sdtm(raw_edc)
    dm, ae = mapped["DM"], mapped["AE"]
    assert contracts.validate_sdtm(mapped, require_all=True)
    assert ae.columns == sdtm.AE_VARIABLES
    assert set(ae["DOMAIN"]) == {"AE"}
    assert set(ae["AESEV"]) <= {"MILD", "MODERATE", "SEVERE"}
    assert set(ae["AESER"]) <= {"Y", "N"}
    assert set(ae["USUBJID"]) <= set(dm["USUBJID"])

    # Fatal AE not marked serious triggers warning and upgrades AESER to Y
    row0 = dict(raw_edc["RAW_AE"].row(0), FATAL_FLAG="Yes", SERIOUS_FLAG="No")
    orphan = dict(raw_edc["RAW_AE"].row(0), SUBJECT_ID="SUBJ-9999")
    special_ae = Table.from_records([row0, orphan], columns=raw_edc["RAW_AE"].columns)
    tok, sink = adam.collecting()
    try:
        out = sdtm.ae_from_raw(special_ae, dm=dm)
    finally:
        adam.stop_collecting(tok)
    assert out["AESER"][0] == "Y"
    assert any("setting AESER=Y" in w for w in sink)
    assert any("not found in DM" in w for w in sink)


def test_sdtm_study_graph_execution_and_compiled_python(raw_edc, run_sdtm_study):
    st = run_sdtm_study.status["nodes"]
    assert all(v["state"] == "ok" for v in st.values()), st
    code = run_sdtm_study.status["code_python"]
    assert "from zeal_sdtm import sdtm" in code
    env = dict(raw_edc)
    exec(compile(code, "<zeal_sdtm>", "exec"), env)
    assert env["ae"].equals(run_sdtm_study.result)
    dm_node = next(n["id"] for n in graph.sdtm_study_graph()["nodes"] if n.get("fn") == "sdtm.validate_dm")
    assert env["dm"].equals(run_sdtm_study.value(dm_node))
    assert compiler.needs_external(graph.sdtm_study_graph()) == []
