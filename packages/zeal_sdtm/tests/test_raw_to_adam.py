# SPDX-License-Identifier: MIT
"""Raw EDC -> SDTM -> ADaM: SUPPDM, DM INVID and AE coding from raw EDC, and ADSL / ADAE built end to end."""
from __future__ import annotations

import datetime as dt
import re
from collections import Counter

import pytest

from zeal_sdtm import adam, blocks, compiler, fixtures, graph, runner, sdtm
from zeal_sdtm.table import Table

BLOCKS = blocks.all_blocks()
SPEC_SUPP = sdtm.sdtm_domain_spec("SUPPDM")


@pytest.fixture(scope="module")
def mapped(raw_edc):
    return sdtm.map_raw_to_sdtm(raw_edc)


@pytest.fixture(scope="module")
def raw_study(raw_edc):
    g = graph.raw_study_graph()
    res = runner.run(g, raw_edc)
    names = {n["name"]: n["id"] for n in g["nodes"] if n.get("name")}
    return g, res, {k: res.value(v) for k, v in names.items()}


def _collect(fn, *args, **kwargs):
    tok, sink = adam.collecting()
    try:
        return fn(*args, **kwargs), sink
    finally:
        adam.stop_collecting(tok)


def _set(table, col, i, value):
    t = table.copy()
    vals = list(t[col])
    vals[i] = value
    t[col] = vals
    return t


# ---- SUPPDM --------------------------------------------------------------------------------

def test_suppdm_from_randomization_and_biomarkers(raw_edc, mapped):
    supp, dm = mapped["SUPPDM"], mapped["DM"]
    assert supp.columns == sdtm.SUPPDM_VARIABLES == SPEC_SUPP["vars"]
    randomized = {r["USUBJID"] for r in dm.rows() if r["ARMCD"] != "SCRNFAIL"}
    assert set(supp["USUBJID"]) == randomized
    counts = Counter(supp["QNAM"])
    assert counts == {"STRATA1": 23, "STRATA2": 23, "BMRKR1": 23, "BMRKR2": 22}  # one BMK2 result missing
    for r in supp.rows():
        meta = SPEC_SUPP["qnams"][r["QNAM"]]
        assert (r["RDOMAIN"], r["QLABEL"], r["QORIG"], r["IDVAR"]) == ("DM", meta["label"], meta["origin"], None)
        if meta.get("values"):
            assert r["QVAL"] in meta["values"]  # "a", " b", "s2", "Medium" were normalized
        else:
            float(r["QVAL"])
    raw_strata = Counter(r["STRATUM_1"] for r in raw_edc["RAW_RAND"].rows())
    assert {"a", " b"} & set(raw_strata)  # the raw extract really is messy
    assert [(r["USUBJID"], r["QNAM"]) for r in supp.rows()] == sorted((r["USUBJID"], r["QNAM"]) for r in supp.rows())


def test_suppdm_mapping_warnings_and_validation(raw_edc, mapped):
    bmk = raw_edc["RAW_BIOMARKER"]
    odd = Table.from_records([dict(bmk.row(0), MARKER="BMK9"), dict(bmk.row(0), SUBJECT_ID="SUBJ-9999")], columns=bmk.columns)
    out, sink = _collect(sdtm.suppdm_from_raw, raw_edc["RAW_RAND"], dm=mapped["DM"], biomarkers=odd)
    assert any("without a SUPPDM QNAM: BMK9" in w for w in sink)
    assert any("not found in DM" in w for w in sink)
    only_rand = sdtm.suppdm_from_raw(raw_edc["RAW_RAND"], dm=mapped["DM"])
    assert set(only_rand["QNAM"]) == {"STRATA1", "STRATA2"}
    with pytest.raises(adam.BlockError, match="RAW_RAND is missing columns: STRATUM_2"):
        sdtm.suppdm_from_raw(raw_edc["RAW_RAND"].drop(["STRATUM_2"]), dm=mapped["DM"])

    supp = mapped["SUPPDM"]
    i = list(supp["QNAM"]).index("BMRKR1")
    j = list(supp["QNAM"]).index("STRATA1")
    for tbl, msg in [
        (_set(supp, "QVAL", i, "high"), "BMRKR1 QVAL is not a number"),
        (_set(supp, "QVAL", j, "D"), "STRATA1 QVAL outside"),
        (_set(supp, "QLABEL", j, "Strata"), "QLABEL of STRATA1 must be"),
        (_set(supp, "QORIG", i, "CRF"), "QORIG of BMRKR1 must be"),
        (_set(supp, "QNAM", j, "STRATUM_ONE"), "QNAM must be at most 8 characters"),
        (_set(supp, "RDOMAIN", j, "AE"), "RDOMAIN outside controlled terminology"),
        (Table.from_records([*supp.rows(), supp.row(0)], columns=supp.columns), "duplicate record"),
    ]:
        with pytest.raises(adam.BlockError, match=msg):
            sdtm.validate_suppdm(tbl)


# ---- DM and AE from raw EDC: the variables ADaM needs --------------------------------------

def test_dm_investigator_and_v1_extracts_without_it(raw_edc, mapped, tmp_path):
    dm = mapped["DM"]
    assert "INVID" in sdtm.DM_VARIABLES and set(dm["INVID"]) == {"INV-01", "INV-02", "INV-03"}
    for r in dm.rows():
        assert r["INVID"][-2:] == r["SITEID"][-2:]
    v1 = raw_edc["RAW_DM"].drop(["INVESTIGATOR_ID"])
    assert set(sdtm.dm_from_raw(v1)["INVID"]) == {None}


def test_ae_sequence_coding_and_serious_criteria(raw_edc, mapped):
    ae, dm = mapped["AE"], mapped["DM"]
    assert ae.columns == sdtm.AE_VARIABLES
    assert [c for c in ae.columns if c in sdtm.sdtm_domain_spec("AE")["vars"]] == sdtm.sdtm_domain_spec("AE")["vars"]
    seqs: dict[str, list[int]] = {}
    for u, s, st in zip(ae["USUBJID"], ae["AESEQ"], ae["AESTDTC"]):
        seqs.setdefault(u, []).append((s, st))
    for rows in seqs.values():
        assert [s for s, _ in rows] == list(range(1, len(rows) + 1))
        assert [st for _, st in rows] == sorted(st for _, st in rows)  # AESEQ follows the start date
    assert all(ae[c][i] for c in ("AELLT", "AEHLT", "AEHLGT") for i in range(ae.nrows))
    pneu = next(r for r in ae.rows() if r["AEDECOD"] == "PNEUMONIA")
    assert (pneu["AELLT"], pneu["AEHLT"], pneu["AEHLGT"]) == (
        "Pneumonia", "Lower respiratory tract and lung infections", "Infections - pathogen unspecified")
    for r in ae.rows():
        flags = [r[c] for c in ("AESCONG", "AESDISAB", "AESDTH", "AESHOSP", "AESLIFE", "AESMIE")]
        assert ("Y" in flags) == (r["AESER"] == "Y")
        if r["AESDTH"] == "Y":
            assert r["AESLIFE"] == "Y" and r["AESHOSP"] == "Y"
    rf = {r["USUBJID"]: r["RFSTDTC"] for r in dm.rows()}
    assert all(r["AESTDY"] == sdtm.sdtm_study_day(r["AESTDTC"], rf[r["USUBJID"]]) for r in ae.rows())


def test_ae_validation_rules_and_v1_extract(raw_edc, mapped):
    ae = mapped["AE"]
    ser = list(ae["AESER"]).index("Y")
    non = list(ae["AESER"]).index("N")
    with pytest.raises(adam.BlockError, match="serious AE\\(s\\) \\(AESER=Y\\) have no serious criterion"):
        sdtm.validate_ae(_set(_set(_set(ae, "AESHOSP", ser, "N"), "AESLIFE", ser, "N"), "AESDTH", ser, "N"))
    with pytest.raises(adam.BlockError, match="non-serious AE\\(s\\) \\(AESER=N\\) have a serious criterion"):
        sdtm.validate_ae(_set(ae, "AESMIE", non, "Y"))
    with pytest.raises(adam.BlockError, match="duplicate record"):
        sdtm.validate_ae(_set(ae, "AESEQ", 1, ae["AESEQ"][0]) if ae["USUBJID"][0] == ae["USUBJID"][1] else None)
    with pytest.raises(adam.BlockError, match="AEENDTC is before AESTDTC"):
        sdtm.validate_ae(_set(ae, "AEENDTC", 0, "2000-01-01"))
    # a v1 raw AE extract (no coding or criteria columns) still maps and validates
    v1 = raw_edc["RAW_AE"].select(sdtm.RAW_AE_REQUIRED)
    mapped_v1 = sdtm.ae_from_raw(v1, dm=mapped["DM"])
    with pytest.raises(adam.BlockError, match=r"AESEQ is missing for \d+ record\(s\) \(add the Sequence numbers step"):
        sdtm.validate_ae(mapped_v1)  # the mapping leaves --SEQ / --DY to the lane's steps
    out = sdtm.validate_ae(sdtm.derive_seq(sdtm.derive_dy(mapped_v1, dm=mapped["DM"], dy=["AESTDY", "AEENDY"]),
                                           seq="AESEQ", by=["AESTDTC", "AEDECOD"]))
    assert set(out["AESHOSP"]) == {None} and set(out["AELLT"]) == {None} and out["AESEQ"][0] == 1


def test_v1_raw_folder_still_maps(tmp_path):
    v1 = tmp_path / "v1"
    v1.mkdir()
    for name, cols in (("raw_dm.csv", sdtm.RAW_DM_REQUIRED), ("raw_ae.csv", sdtm.RAW_AE_REQUIRED)):
        Table.from_csv(fixtures.RAW_EDC_DIR / name).select(cols).to_csv(v1 / name)
    out = sdtm.map_raw_to_sdtm(sdtm.load_raw_edc(v1))
    assert set(out) == {"DM", "AE"}


# ---- raw EDC -> ADSL -> ADAE ---------------------------------------------------------------

def test_raw_study_runs_end_to_end_and_traces_back_to_raw(raw_edc, raw_study):
    g, res, named = raw_study
    assert all(s["state"] == "ok" for s in res.status["nodes"].values()), res.status["nodes"]
    assert set(named) == {"dm", "suppdm", "ex", "ds", "ae", "vs", "adsl", "adae"}
    adsl, adae, dm = named["adsl"], named["adae"], named["dm"]
    assert adsl.columns == [v["name"] for v in adam.spec_of("ADSL")["variables"]]
    assert adae.columns == [v["name"] for v in adam.spec_of("ADAE")["variables"]]
    assert adsl.nrows == sum(1 for a in dm["ARMCD"] if a != "SCRNFAIL")

    by = {r["USUBJID"]: r for r in adsl.rows()}
    raw_rand = {r["SUBJECT_ID"]: r for r in raw_edc["RAW_RAND"].rows()}
    raw_dm = {r["SUBJECT_ID"]: r for r in raw_edc["RAW_DM"].rows()}
    for u, r in by.items():
        subj = "-".join(u.split("-")[-2:])
        rr = raw_rand[subj]
        assert r["STRATA1"] == rr["STRATUM_1"].strip().upper() and r["STRATA2"] == rr["STRATUM_2"].strip().upper()
        assert r["RANDDT"] == dt.date.fromisoformat(rr["RAND_DATE"])
        first = raw_dm[subj]["FIRST_DOSE_DATE"]
        assert r["TRTSDT"] == (dt.date.fromisoformat(first) if first else None)
        assert r["SAFFL"] == ("Y" if first else "N") and r["ITTFL"] == "Y"
        assert r["INVID"] == raw_dm[subj]["INVESTIGATOR_ID"]
    s1 = by["STUDY-001-SITE-01-SUBJ-0001"]
    assert s1["TRTSDTM"] == dt.datetime(2025, 1, 25, 9, 30) and s1["TRTSTMF"] is None  # dose time from RAW_EX
    assert isinstance(s1["BMRKR1"], float) and s1["HEIGHTBL"] and s1["BMIBL"]
    assert by["STUDY-001-SITE-01-SUBJ-0010"]["BMRKR2"] is None  # no BMK2 result
    dead = [r for r in adsl.rows() if r["DTHFL"] == "Y"]
    assert dead and all(r["DTHCAT"] == "ADVERSE EVENT" and r["DCSREAS"] == "DEATH" for r in dead)
    assert by["STUDY-001-SITE-03-SUBJ-0003"]["EOSSTT"] == "ONGOING"

    # ADAE: the safety population; the never-dosed subject's AE is removed with a warning
    nottrt = next(r["USUBJID"] for r in dm.rows() if r["ACTARMCD"] == "NOTTRT")
    assert nottrt not in set(adae["USUBJID"]) and nottrt in set(named["ae"]["USUBJID"])
    assert adae.nrows == named["ae"].nrows - sum(1 for u in named["ae"]["USUBJID"] if u == nottrt)
    keep = next(n["id"] for n in g["nodes"] if n.get("fn") == "adam.keep_population")
    assert res.status["nodes"][keep]["warnings"] == ["1 records of 1 subjects outside the population (SAFFL not Y) removed"]
    assert set(adae["TRTA"]) <= set(adsl["TRT01A"]) - {None}


def test_raw_adsl_with_screen_failures(raw_edc):
    t = next(t for t in graph.templates_catalog() if t["id"] == "ZEAL_RAW_ADSL_ALL")
    adsl = runner.run(t["graph"], raw_edc).result
    assert adsl.nrows == 24
    sf = next(r for r in adsl.rows() if r["ARMCD"] == "SCRNFAIL")
    assert (sf["ITTFL"], sf["SAFFL"], sf["EOSSTT"], sf["DCSREAS"]) == ("N", "N", "DISCONTINUED", "SCREEN FAILURE")


def test_keep_population_block(raw_study):
    _, _, named = raw_study
    adae = named["adae"]
    itt, sink = _collect(adam.keep_population, adae, flag="ITTFL")
    assert itt.nrows == adae.nrows and sink == []
    with pytest.raises(adam.BlockError, match="no column RANDFL"):
        adam.keep_population(adae, flag="RANDFL")
    spec = BLOCKS["adam.keep_population"].spec
    assert spec["zeal"]["rows"] == "any" and spec["zeal"]["stage"] == "flags" and spec["zeal"]["derives"] == []


def test_finish_blocks_may_conform_types_but_not_values(sdtm_data, tmp_path):
    adsl = runner.run(graph.adsl_graph(), sdtm_data).result
    adsl.to_csv(tmp_path / "adsl.csv")
    data = dict(sdtm_data, ADSL=Table.from_csv(tmp_path / "adsl.csv", dataset="ADSL"))
    res = runner.run(graph.adae_graph(), data)  # ADSL from CSV: finalize turns TRTSDTM text back into datetimes
    assert all(s["state"] == "ok" for s in res.status["nodes"].values()), res.status["nodes"]
    assert runner._same_values(["2024-05-28T09:30:00", "45", None], [dt.datetime(2024, 5, 28, 9, 30), 45, ""])
    assert not runner._same_values(["2024-05-28"], [dt.date(2024, 5, 29)])


def test_start_blocks_begin_their_own_variable_and_lane():
    code = compiler.to_python(graph.raw_study_graph())
    assert "dm = sdtm.validate_dm(dm)\n" in code and "adsl = adam.adsl_from_dm(dm, screen_failures=False)" in code
    assert "adae = adam.adae_from_ae(ae)" in code
    assert len(re.findall(r"^dm = ", code, re.M)) == 2  # DM is never overwritten by the ADSL stack
    js = (blocks.WEB_DIR / "zeal_board.js").read_text(encoding="utf-8")
    assert 'stageOf(m[below[cur][0]]) !== "start"' in js


# ---- templates -----------------------------------------------------------------------------

TEMPLATES = graph.templates_catalog()


def test_template_catalog_shape():
    ids = [t["id"] for t in TEMPLATES]
    assert len(ids) == len(set(ids)) == 18
    assert [t["id"] for t in TEMPLATES if t["default"]] == ["ZEAL_SDTM_STUDY"]
    cats = [t["category"] for t in TEMPLATES]
    assert cats == sorted(cats, key=graph.TEMPLATE_CATEGORIES.index)  # grouped, in gallery order
    assert set(cats) == set(graph.TEMPLATE_CATEGORIES)
    assert {"ZEAL_RAW_STUDY", "ZEAL_RAW_ADSL", "ZEAL_SDTM_FLOW", "ZEAL_SDTM_SAFETY", "ZEAL_SDTM_BASELINE",
            "ZEAL_ADSL_AGES", "ZEAL_ADAE_STRICT"} <= set(ids)
    for t in TEMPLATES:
        assert t["graph"]["template"] == t["id"] and t["description"] and graph.validate_graph(t["graph"]) == []
    js = (blocks.WEB_DIR / "zeal_board.js").read_text(encoding="utf-8")
    assert "zb-gallery-cat" in js and 'text: "R"' in js and 'text: "SAS"' in js


@pytest.mark.parametrize("tid", [t["id"] for t in TEMPLATES])
def test_every_template_runs_clean(tid, raw_edc, sdtm_data):
    t = next(x for x in TEMPLATES if x["id"] == tid)
    data = raw_edc if any(s.startswith("RAW_") for s in t["sources"]) else sdtm_data
    res = runner.run(t["graph"], data)
    assert all(s["state"] == "ok" for s in res.status["nodes"].values()), res.status["nodes"]


def test_template_variants_change_results(sdtm_data):
    cat = {t["id"]: t for t in TEMPLATES}
    ages = runner.run(cat["ZEAL_ADSL_AGES"]["graph"], sdtm_data).result
    assert set(ages["AGEGR1"]) == {"<45", "45-<65", ">=65"}
    assert {v for v in ages["LDDTHGR1"] if v} <= {"<=60", ">60"}
    strict = runner.run(cat["ZEAL_ADAE_STRICT"]["graph"], sdtm_data).result
    default = runner.run(cat["ZEAL_STUDY"]["graph"], sdtm_data).result
    te = lambda t: sum(1 for v in t["TRTEMFL"] if v == "Y")  # noqa: E731
    assert te(strict) < te(default)
    for r in strict.rows():
        if r["TRTEMFL"] == "Y":
            assert r["ASTDT"] <= r["TRTEDT"]  # no post-treatment window
