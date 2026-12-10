# SPDX-License-Identifier: MIT
"""Tests for raw EDC exposure / laboratory extracts and the SDTM EX / LB mapping blocks."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import shutil
import warnings

import pytest

from zeal_sdtm import adam, blocks, cli, compiler, contracts, fixtures, graph, ingest, runner, sdtm, server
from zeal_sdtm.table import Table

BLOCKS = blocks.all_blocks()
SPEC = json.loads((blocks.SPECS_DIR / "sdtm.json").read_text(encoding="utf-8"))["domains"]
NEW_PIPELINES = {
    "EX": graph.sdtm_ex_graph,
    "LB": graph.sdtm_lb_graph,
    "FULL": graph.sdtm_full_graph,
}


@pytest.fixture(scope="module")
def mapped(raw_edc):
    return sdtm.map_raw_to_sdtm(raw_edc)


@pytest.fixture(scope="module")
def run_full(raw_edc):
    return runner.run(graph.sdtm_full_graph(), raw_edc)


def _collect(fn, *args, **kwargs):
    tok, sink = adam.collecting()
    try:
        return fn(*args, **kwargs), sink
    finally:
        adam.stop_collecting(tok)


def _one(table, **where):
    rows = [r for r in table.rows() if all(r[k] == v for k, v in where.items())]
    assert len(rows) == 1, (where, len(rows))
    return rows[0]


def _usubjid(dm, subjid):
    return _one(dm, SUBJID=subjid)["USUBJID"]


# ---- raw EDC generation & loading ------------------------------------------------------------

def test_bundled_raw_edc_matches_generator_and_dm_ae_are_unchanged(tmp_path):
    manifest = fixtures.write_raw_edc_fixtures(tmp_path)
    bundled = json.loads((fixtures.RAW_EDC_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert manifest == bundled
    assert len(manifest["files"]) == 21
    for fname in manifest["files"]:
        assert (tmp_path / fname).read_bytes() == (fixtures.RAW_EDC_DIR / fname).read_bytes(), fname
    # every other extract has its own random stream: the v1 columns of RAW_DM / RAW_AE never changed
    # (later rounds only added columns: INVESTIGATOR_ID, MedDRA coding, serious criteria)
    raw = sdtm.load_raw_edc(tmp_path)
    for name, cols, sha in (("RAW_DM", sdtm.RAW_DM_REQUIRED, "cb9af3d7fbf186ef"), ("RAW_AE", sdtm.RAW_AE_REQUIRED, "65376267eb44cd86")):
        rows = [[r[c] or "" for c in cols] for r in raw[name].rows()]
        assert hashlib.sha256(repr(rows).encode()).hexdigest()[:16] == sha, name


def test_generated_ex_lb_are_deterministic_and_cover_treated_subjects():
    a = fixtures.generate_raw_edc(n_subjects=15, seed=5)
    b = fixtures.generate_raw_edc(n_subjects=15, seed=5)
    c = fixtures.generate_raw_edc(n_subjects=15, seed=6)
    for k in ("RAW_EX", "RAW_LB"):
        assert a[k].equals(b[k])
        assert not a[k].equals(c[k])
    assert a["RAW_EX"].columns == sdtm.RAW_EX_REQUIRED
    assert a["RAW_LB"].columns == sdtm.RAW_LB_REQUIRED
    treated = {r["SUBJECT_ID"] for r in a["RAW_DM"].rows() if r["FIRST_DOSE_DATE"]}
    assert {r["SUBJECT_ID"] for r in a["RAW_EX"].rows()} == treated
    assert {r["SUBJECT_ID"] for r in a["RAW_LB"].rows()} == {r["SUBJECT_ID"] for r in a["RAW_DM"].rows()}
    # One subject still maps end to end
    one = sdtm.map_raw_to_sdtm(fixtures.generate_raw_edc(n_subjects=1, seed=1))
    assert {"DM", "AE", "EX", "LB"} <= set(one)


def test_raw_edc_loader_ex_lb_optional_and_required(tmp_path, raw_edc):
    # A v1 folder (DM + AE only) still loads and maps to DM + AE only
    v1 = tmp_path / "v1"
    v1.mkdir()
    for f in ("raw_dm.csv", "raw_ae.csv"):
        shutil.copy(fixtures.RAW_EDC_DIR / f, v1 / f)
    loaded = sdtm.load_raw_edc(v1)
    assert set(loaded) == {"RAW_DM", "RAW_AE"}
    assert set(sdtm.map_raw_to_sdtm(loaded)) == {"DM", "AE"}
    with pytest.raises(sdtm.EDCLoadError, match="exposure file"):
        sdtm.load_raw_edc(v1, require_ex=True)
    with pytest.raises(sdtm.EDCLoadError, match="laboratory file"):
        sdtm.load_raw_edc(v1, require_lb=True)

    (v1 / "raw_ex.csv").write_text("STUDY_ID,SITE_ID,SUBJECT_ID,TREATMENT\nS,1,2,X\n", encoding="utf-8")
    with pytest.raises(sdtm.EDCLoadError, match="raw_ex.csv is missing required raw EDC columns: DOSE"):
        sdtm.load_raw_edc(v1, extracts="all")
    (v1 / "raw_ex.csv").unlink()
    (v1 / "raw_lb.csv").write_text(",".join(sdtm.RAW_LB_REQUIRED) + "\n", encoding="utf-8")
    with pytest.raises(sdtm.EDCLoadError, match="no data rows"):
        sdtm.load_raw_edc(v1, extracts=["LB"])

    assert {"RAW_DM", "RAW_AE", "RAW_EX", "RAW_LB"} <= set(raw_edc)


def test_clean_fixtures_map_without_warnings(raw_edc, mapped):
    for fn, key in ((sdtm.ex_from_raw, "RAW_EX"), (sdtm.lb_from_raw, "RAW_LB")):
        _, sink = _collect(fn, raw_edc[key], dm=mapped["DM"])
        assert sink == [], (key, sink)


# ---- ISO 8601 and study day helpers ----------------------------------------------------------

@pytest.mark.parametrize("raw, iso", [
    ("2025-03-05", "2025-03-05"),
    ("2025-03", "2025-03"),
    ("2025", "2025"),
    ("2025-03-05T09:30", "2025-03-05T09:30"),
    ("2025-03-05 09:30:15", "2025-03-05T09:30:15"),
    ("05MAR2025", "2025-03-05"),
    ("5-Mar-2025", "2025-03-05"),
    ("05 mar 2025 14:05", "2025-03-05T14:05"),
    ("UNMAR2025", "2025-03"),
    ("UN-UNK-2025", "2025"),
    ("  ", None),
    (None, None),
    ("03/05/2025", "03/05/2025"),  # ambiguous: left as is for validation to report
])
def test_to_iso8601(raw, iso):
    assert sdtm.to_iso8601(raw) == iso


def test_iso8601_ok_and_study_day_alignment_with_adam():
    assert sdtm.iso8601_ok("2024-02-29") and sdtm.iso8601_ok("2025-06") and sdtm.iso8601_ok(None)
    for bad in ("2025-02-29", "2025-13", "2025-01-01T24:00", "2025-1-5", "05MAR2025"):
        assert not sdtm.iso8601_ok(bad), bad
    ref = "2025-03-05"
    for d, want in (("2025-03-04", -1), ("2025-03-05", 1), ("2025-03-06", 2), ("2025-03-05T23:00", 1)):
        assert sdtm.sdtm_study_day(d, ref) == want == adam.study_day_scalar(d, ref)
    assert sdtm.sdtm_study_day("2025-03", ref) is None  # partial: never imputed in SDTM
    assert sdtm.sdtm_study_day("2025-02-30", ref) is None
    assert sdtm.sdtm_study_day("2025-03-05", None) is None
    assert sdtm.dtc_on_or_before("2025-03-05", "2025-03-05T09:00") is True
    assert sdtm.dtc_on_or_before("2025-03-05T10:00", "2025-03-05T09:00") is False
    assert sdtm.dtc_on_or_before("2025-03-05T08:00", "2025-03-05T09:00") is True
    assert sdtm.dtc_on_or_before("2025-03", "2025-03-05") is None


# ---- EX mapping ------------------------------------------------------------------------------

def test_ex_mapping_structure_and_sequence(mapped, raw_edc):
    ex, dm = mapped["EX"], mapped["DM"]
    assert ex.columns == sdtm.EX_VARIABLES
    assert [c for c in ex.columns if c in SPEC["EX"]["vars"]] == SPEC["EX"]["vars"]
    assert ex.nrows == raw_edc["RAW_EX"].nrows
    assert set(ex["DOMAIN"]) == {"EX"} and set(ex["EPOCH"]) == {"TREATMENT"}
    assert set(ex["EXDOSU"]) == {"mg"}  # mg / MG / Milligram normalized
    assert set(ex["EXROUTE"]) == {"ORAL"} and set(ex["EXDOSFRM"]) == {"TABLET"}
    assert set(ex["EXTRT"]) == {"DRUG X", "DRUG Y", "PLACEBO"}
    assert all(isinstance(v, int) for v in ex["EXDOSE"])
    assert ex.labels["EXSEQ"] == "Sequence Number"

    by_subj: dict[str, list[int]] = {}
    for u, s in zip(ex["USUBJID"], ex["EXSEQ"]):
        by_subj.setdefault(u, []).append(s)
    assert all(seqs == list(range(1, len(seqs) + 1)) for seqs in by_subj.values())

    untreated = {r["USUBJID"] for r in dm.rows() if r["ACTARMCD"] in ("NOTTRT", "SCRNFAIL")}
    assert untreated and not untreated & set(ex["USUBJID"])
    assert set(ex["USUBJID"]) <= set(dm["USUBJID"])

    rf = {r["USUBJID"]: r["RFSTDTC"] for r in dm.rows()}
    for r in ex.rows():
        assert r["EXSTDY"] == adam.study_day_scalar(r["EXSTDTC"], rf[r["USUBJID"]])
        assert r["EXSTDY"] >= 1
    # first EXSTDY of every treated subject is day 1 (RFSTDTC = first dose)
    assert {r["EXSTDY"] for r in ex.rows() if r["EXSEQ"] == 1} == {1}


def test_ex_edge_cases_time_partial_dates_and_combination_arm(mapped):
    ex, dm = mapped["EX"], mapped["DM"]
    s1 = _one(ex, USUBJID=_usubjid(dm, "SUBJ-0001"), EXSEQ=1)
    assert s1["EXSTDTC"].endswith("T09:30") and s1["EXSTDY"] == 1

    s4 = [r for r in ex.rows() if r["USUBJID"] == _usubjid(dm, "SUBJ-0004")]
    assert len(s4[-1]["EXENDTC"]) == 7 and s4[-1]["EXENDY"] is None  # YYYY-MM kept, no imputation
    assert all(r["EXENDY"] is not None for r in s4[:-1])

    s3 = [r for r in ex.rows() if r["USUBJID"] == _usubjid(dm, "SUBJ-0003")]
    assert {r["EXTRT"] for r in s3} == {"DRUG X", "DRUG Y"}  # ARM C: one record per treatment
    assert [r["EXSTDTC"] for r in s3] == sorted(r["EXSTDTC"] for r in s3)


def test_ex_mapping_errors_and_warnings(raw_edc, mapped):
    dm = mapped["DM"]
    cols = raw_edc["RAW_EX"].columns
    row = raw_edc["RAW_EX"].row(0)

    with pytest.raises(adam.BlockError, match="invalid DOSE"):
        sdtm.ex_from_raw(Table.from_records([dict(row, DOSE="ten")], columns=cols), dm=dm)
    with pytest.raises(adam.BlockError, match="RAW_EX is missing columns: ROUTE"):
        sdtm.ex_from_raw(raw_edc["RAW_EX"].drop(["ROUTE"]), dm=dm)

    nottrt = _one(dm, ACTARMCD="NOTTRT")
    special = Table.from_records([
        dict(row, SUBJECT_ID="SUBJ-9999"),
        dict(row, SITE_ID=nottrt["SITEID"], SUBJECT_ID=nottrt["SUBJID"]),
        dict(row, START_DATE="01JAN2025", END_DATE="UNFEB2025"),
    ], columns=cols)
    out, sink = _collect(sdtm.ex_from_raw, special, dm=dm)
    out = sdtm.derive_dy(out, dm=dm, dy=["EXSTDY", "EXENDY"])
    assert any("not found in DM" in w for w in sink)
    assert any("not treated in DM" in w for w in sink)
    assert any("before RFSTDTC" in w for w in sink)
    early = _one(out, EXSTDTC="2025-01-01")
    assert early["EXENDTC"] == "2025-02" and early["EXSTDY"] < 0 and early["EXENDY"] is None


def test_validate_ex_rejects_nonconformant_records(mapped):
    ex = mapped["EX"]

    def broken(**changes):
        t = ex.copy()
        for col, val in changes.items():
            vals = list(t[col])
            vals[0] = val
            t[col] = vals
        return t

    cases = [
        (dict(EXDOSE=-5), "non-negative"),
        (dict(EXDOSE="abc"), "non-negative"),
        (dict(EXDOSU="g"), "EXDOSU outside controlled terminology: g"),
        (dict(EPOCH="SCREENING"), "EPOCH outside controlled terminology"),
        (dict(DOMAIN="XX"), "DOMAIN must be 'EX'"),
        (dict(EXSTDTC="2025-02-30"), "EXSTDTC is not ISO 8601"),
        (dict(EXSTDTC=None), "EXSTDTC is missing"),
        (dict(EXENDTC="2000-01-01"), "EXENDTC is before EXSTDTC"),
        (dict(EXSEQ=2), "duplicate record"),
        (dict(EXSEQ="1.5"), "EXSEQ must be a whole number"),
        (dict(EXDOSU=None), "EXDOSU is missing"),
    ]
    for changes, msg in cases:
        with pytest.raises(adam.BlockError, match=msg):
            sdtm.validate_ex(broken(**changes))
    with pytest.raises(adam.BlockError, match="EX is missing required variables: EPOCH"):
        sdtm.validate_ex(ex.drop(["EPOCH"]))
    # a partial end date is allowed (and is not compared with the start)
    assert sdtm.validate_ex(broken(EXENDTC="2025")).nrows == ex.nrows


# ---- LB mapping ------------------------------------------------------------------------------

def test_lb_mapping_structure_units_and_reference_ranges(mapped, raw_edc):
    lb, dm = mapped["LB"], mapped["DM"]
    assert lb.columns == sdtm.LB_VARIABLES
    assert [c for c in lb.columns if c in SPEC["LB"]["vars"]] == SPEC["LB"]["vars"]
    assert lb.nrows == raw_edc["RAW_LB"].nrows
    assert set(lb["DOMAIN"]) == {"LB"}
    assert set(lb["LBTESTCD"]) == {"ALT", "CREAT", "HGB"}  # lower-case raw codes normalized
    assert {(r["LBTESTCD"], r["LBCAT"]) for r in lb.rows()} == {
        ("ALT", "CHEMISTRY"), ("CREAT", "CHEMISTRY"), ("HGB", "HEMATOLOGY")
    }
    assert set(lb["LBORRESU"]) - {None} == {"U/L", "mg/dL", "g/dL"}  # u/L, MG/DL, G/DL normalized
    assert set(lb["LBSTRESU"]) - {None} == {"U/L", "umol/L", "g/L"}

    seqs: dict[str, list[int]] = {}
    for u, s in zip(lb["USUBJID"], lb["LBSEQ"]):
        seqs.setdefault(u, []).append(s)
    assert all(v == list(range(1, len(v) + 1)) for v in seqs.values())

    for r in lb.rows():
        if r["LBSTRESN"] is None:
            continue
        conv = sdtm.LB_CONVERSIONS[(r["LBTESTCD"], r["LBORRESU"])]
        assert r["LBSTRESU"] == conv[0]
        assert r["LBSTRESN"] == adam.round_half_away(float(r["LBORRES"]) * conv[1], conv[2])
        assert r["LBSTRESC"] == sdtm._fmt_number(r["LBSTRESN"])
        lo, hi = r["LBSTNRLO"], r["LBSTNRHI"]
        want = "LOW" if r["LBSTRESN"] < lo else "HIGH" if r["LBSTRESN"] > hi else "NORMAL"
        assert r["LBNRIND"] == want
    assert {"LOW", "NORMAL", "HIGH"} <= set(lb["LBNRIND"])

    creat = next(r for r in lb.rows() if r["LBTESTCD"] == "CREAT" and r["LBORRES"] == "0.66")
    assert (creat["LBSTRESN"], creat["LBSTNRLO"], creat["LBSTNRHI"]) == (58.4, 53.1, 114.9)

    rf = {r["USUBJID"]: r["RFSTDTC"] for r in dm.rows()}
    assert all(r["LBDY"] == sdtm.sdtm_study_day(r["LBDTC"], rf[r["USUBJID"]]) for r in lb.rows())
    assert 0 not in set(lb["LBDY"])


def test_lb_baseline_flag_rules(mapped):
    lb, dm = mapped["LB"], mapped["DM"]
    rf = {r["USUBJID"]: r["RFSTDTC"] for r in dm.rows()}
    treated = {u for u, d in rf.items() if d}

    flagged = [(r["USUBJID"], r["LBTESTCD"]) for r in lb.rows() if r["LBBLFL"] == "Y"]
    assert len(flagged) == len(set(flagged)) == len(treated) * 3
    for r in lb.rows():
        if r["LBBLFL"] == "Y":
            assert sdtm.dtc_on_or_before(r["LBDTC"], rf[r["USUBJID"]]) and r["LBSTAT"] is None
            assert r["LBDY"] <= 1
    # untreated subjects (no RFSTDTC) have screening labs but no baseline
    untreated = set(rf) - treated
    assert untreated and all(r["LBBLFL"] is None for r in lb.rows() if r["USUBJID"] in untreated)

    # Day 1 is the usual baseline (collected on the first dose date, counts as pre-dose)
    s5 = _one(lb, USUBJID=_usubjid(dm, "SUBJ-0005"), LBTESTCD="HGB", LBBLFL="Y")
    assert s5["VISIT"] == "DAY 1" and s5["LBDY"] == 1

    # SUBJ-0002: Day 1 ALT not done -> baseline falls back to the screening result
    s2 = [r for r in lb.rows() if r["USUBJID"] == _usubjid(dm, "SUBJ-0002") and r["LBTESTCD"] == "ALT"]
    nd = next(r for r in s2 if r["VISIT"] == "DAY 1")
    assert nd["LBSTAT"] == "NOT DONE" and nd["LBREASND"] == "SAMPLE HEMOLYZED"
    assert nd["LBORRES"] is None and nd["LBORRESU"] is None and nd["LBNRIND"] is None
    assert [r["VISIT"] for r in s2 if r["LBBLFL"] == "Y"] == ["SCREENING"]


def test_lb_censored_result_and_ddmonyyyy_dates(mapped, raw_edc):
    lb, dm = mapped["LB"], mapped["DM"]
    s3 = _one(lb, USUBJID=_usubjid(dm, "SUBJ-0003"), LBTESTCD="ALT", VISIT="WEEK 4")
    assert (s3["LBORRES"], s3["LBSTRESC"], s3["LBSTRESN"], s3["LBNRIND"]) == ("<5", "<5", None, None)

    raw5 = [r for r in raw_edc["RAW_LB"].rows() if r["SUBJECT_ID"] == "SUBJ-0005" and r["VISIT_NAME"] == "Week 4"]
    assert raw5 and all(r["COLLECTION_DATE"][2:5].isalpha() for r in raw5)
    s5 = [r for r in lb.rows() if r["USUBJID"] == _usubjid(dm, "SUBJ-0005") and r["VISIT"] == "WEEK 4"]
    assert all(sdtm.iso8601_ok(r["LBDTC"]) and r["LBDY"] == 29 for r in s5)

    # a censored CREAT result is converted with its comparator
    assert sdtm._lb_standardize("CREAT", "<0.2", "mg/dL", "0.6", "1.3")[:3] == ("<17.7", None, "umol/L")


def test_lb_same_day_times_unknown_units_and_errors(raw_edc, mapped):
    dm_rec = dict(mapped["DM"].row(0), RFSTDTC="2025-03-05T09:00")
    dm = Table.from_records([dm_rec], columns=mapped["DM"].columns)
    base = dict(
        STUDY_ID="STUDY-001", SITE_ID=dm_rec["SITEID"], SUBJECT_ID=dm_rec["SUBJID"], VISIT_NUM="2",
        VISIT_NAME="Day 1", TEST_CODE="ALT", TEST_NAME="", CATEGORY="", RESULT="20", RESULT_UNIT="U/L",
        REF_LOW="7", REF_HIGH="56", NOT_DONE="", REASON_NOT_DONE="",
    )
    raw = Table.from_records([
        dict(base, COLLECTION_DATE="2025-03-05T08:00", RESULT="21"),
        dict(base, COLLECTION_DATE="2025-03-05T10:00", RESULT="99", VISIT_NUM="2.1"),  # post-dose
        dict(base, TEST_CODE="HGB", COLLECTION_DATE="2025-03-05", RESULT="13", RESULT_UNIT="mmol/L"),
    ], columns=sdtm.RAW_LB_REQUIRED)
    out, sink = _collect(sdtm.lb_from_raw, raw, dm=dm)
    alt = [r for r in out.rows() if r["LBTESTCD"] == "ALT"]
    assert [(r["LBORRES"], r["LBBLFL"], r["VISITNUM"]) for r in alt] == [("21", "Y", 2), ("99", None, 2.1)]
    assert alt[0]["LBTEST"] == "Alanine Aminotransferase" and alt[0]["LBCAT"] == "CHEMISTRY"  # catalog defaults
    hgb = _one(out, LBTESTCD="HGB")
    assert (hgb["LBSTRESC"], hgb["LBSTRESN"], hgb["LBSTRESU"]) == ("13", None, None)
    assert any("no standard-unit conversion for HGB in mmol/L" in w for w in sink)
    with pytest.raises(adam.BlockError, match="LBORRESU outside controlled terminology: mmol/L"):
        sdtm.validate_lb(out)

    with pytest.raises(adam.BlockError, match="invalid VISIT_NUM"):
        sdtm.lb_from_raw(Table.from_records([dict(base, COLLECTION_DATE="2025", VISIT_NUM="V2")]), dm=dm)


def test_validate_lb_rejects_nonconformant_records(mapped):
    lb = mapped["LB"]
    nd = next(i for i, s in enumerate(lb["LBSTAT"]) if s == "NOT DONE")
    bl = [i for i, f in enumerate(lb["LBBLFL"]) if f == "Y"]

    def broken(i=0, **changes):
        t = lb.copy()
        for col, val in changes.items():
            vals = list(t[col])
            vals[i] = val
            t[col] = vals
        return t

    cases = [
        (broken(nd, LBORRES="12"), "LBORRES is filled for 1 record"),
        (broken(LBORRES=None), "LBORRES is missing for 1 record"),
        (broken(LBSTRESN="high"), "LBSTRESN must be numeric"),
        (broken(LBSTRESU=None), "LBSTRESU is missing"),
        (broken(LBTESTCD="GLUC"), "LBTESTCD outside controlled terminology: GLUC"),
        (broken(LBTESTCD="ALANINEAMINO"), "at most 8 characters"),
        (broken(LBNRIND="ABNORMAL"), "LBNRIND outside controlled terminology"),
        (broken(LBDTC="2025-13-01"), "LBDTC is not ISO 8601"),
        (broken(DOMAIN="LX"), "DOMAIN must be 'LB'"),
        (broken(LBSEQ=2), "duplicate record"),
        (broken(bl[0] + 1, LBBLFL="Y"), "LBBLFL is Y more than once"),
    ]
    for tbl, msg in cases:
        with pytest.raises(adam.BlockError, match=msg):
            sdtm.validate_lb(tbl)
    with pytest.raises(adam.BlockError, match="LB is missing required variables: LBREASND"):
        sdtm.validate_lb(lb.drop(["LBREASND"]))


def test_ex_lb_survive_csv_round_trip(mapped, tmp_path):
    """Validation accepts EX / LB read back from CSV (all values as text)."""
    for dom, check in (("EX", sdtm.validate_ex), ("LB", sdtm.validate_lb)):
        back = Table.from_csv(mapped[dom].to_csv(tmp_path / f"{dom.lower()}.csv"), dataset=dom)
        assert check(back).nrows == mapped[dom].nrows
    reread = {d: Table.from_csv(mapped[d].to_csv(tmp_path / f"{d}.csv"), dataset=d) for d in mapped}
    assert contracts.validate_sdtm(reread, contract=contracts.sdtm_contract(tuple(reread)))


# ---- SDTM contracts --------------------------------------------------------------------------

def test_sdtm_contract_for_ex_lb(mapped):
    contract = contracts.sdtm_contract(("DM", "AE", "EX", "LB"))
    assert contract["EX"] == SPEC["EX"]["vars"] and contract["LB"] == SPEC["LB"]["vars"]
    assert contracts.validate_sdtm(mapped, contract=contract, require_all=True)

    dup_ex = Table.from_records([mapped["EX"].row(0), mapped["EX"].row(0)], columns=mapped["EX"].columns)
    with pytest.raises(contracts.ContractError, match="EX has duplicated STUDYID \\+ USUBJID \\+ EXSEQ"):
        contracts.validate_sdtm(dict(mapped, EX=dup_ex), contract=contract)

    bad_lb = mapped["LB"].copy()
    bad_lb["LBDTC"] = ["05MAR2025"] + list(bad_lb["LBDTC"][1:])
    with pytest.raises(contracts.ContractError, match="LB.LBDTC has values that are not ISO 8601: 05MAR2025"):
        contracts.validate_sdtm(dict(mapped, LB=bad_lb), contract=contract)

    with pytest.raises(contracts.ContractError, match="missing SDTM domains: LB"):
        contracts.validate_sdtm({k: v for k, v in mapped.items() if k != "LB"}, contract=contract)

    orphan = Table.from_records([dict(mapped["LB"].row(0), USUBJID="STUDY-001-SITE-99-SUBJ-9999")])
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        contracts.validate_sdtm(dict(mapped, LB=orphan), contract=contract)
    assert any("Subjects in LB without a DM record" in str(w.message) for w in caught)


# ---- block graph, compiler and templates -----------------------------------------------------

@pytest.mark.parametrize("name", sorted(NEW_PIPELINES))
def test_new_pipelines_keep_stage_order_and_requires(name):
    have: set[str] = set()
    stages: list[int] = []
    lane_have: dict[str, set[str]] = {}
    g = NEW_PIPELINES[name]()
    assert graph.validate_graph(g) == []
    nodes = graph.nodes_by_id(g)
    for n in g["nodes"]:
        if n.get("type") != "call":
            continue
        spec = BLOCKS[n["fn"]].spec
        upstream = nodes[n["input"]]
        have = set() if upstream.get("type") == "dataset" else lane_have[n["input"]]
        stages.append(blocks.STAGE_IDS.index(spec["zeal"]["stage"]))
        missing = set(spec["zeal"]["requires"]) - have
        assert not missing, f"{n['fn']} needs {missing}"
        lane_have[n["id"]] = have | set(spec["zeal"]["derives"])
    # stages never go backwards within a lane: start -> finish pairs
    assert all(a <= b for a, b in zip(stages[::2], stages[1::2]))


def test_full_graph_runs_and_compiles_to_identical_python(raw_edc, run_full, mapped):
    st = run_full.status["nodes"]
    assert all(v["state"] == "ok" for v in st.values()), st
    g = graph.sdtm_full_graph()
    by_var = {n["name"]: n["id"] for n in g["nodes"] if n.get("name")}
    assert set(by_var) == {"dm", "ae", "ex", "lb"}
    assert run_full.status["result"] == by_var["lb"]
    for dom in ("DM", "AE", "EX", "LB"):
        assert run_full.value(by_var[dom.lower()]).equals(mapped[dom]), dom

    code = run_full.status["code_python"]
    assert compiler.needs_external(g) == []
    env = dict(raw_edc)
    exec(compile(code, "<zeal_sdtm>", "exec"), env)
    for var in ("dm", "ae", "ex", "lb"):
        assert env[var].equals(run_full.value(by_var[var])), var

    info = runner.block_info(g, run_full)
    ex_map = next(n["id"] for n in g["nodes"] if n.get("fn") == "sdtm.ex_from_raw")
    assert info[ex_map]["rows_in"] == raw_edc["RAW_EX"].nrows
    assert {a["name"] for a in info[ex_map]["adds"]} == set(sdtm.EX_VARIABLES)


def test_single_domain_graphs_and_unwired_dm(raw_edc, mapped):
    data = dict(raw_edc, DM=mapped["DM"])
    for make, dom in ((graph.sdtm_ex_graph, "EX"), (graph.sdtm_lb_graph, "LB")):
        res = runner.run(make(), data)
        assert all(v["state"] == "ok" for v in res.status["nodes"].values())
        assert res.result.equals(mapped[dom])

    g = graph.sdtm_lb_graph()
    lb_node = next(n for n in g["nodes"] if n.get("fn") == "sdtm.lb_from_raw")
    lb_node["args"] = [{"name": "dm", "ref": None}]
    assert "not connected" in runner.run(g, data).status["nodes"][lb_node["id"]]["error"]

    no_rf = dict(data, DM=mapped["DM"].drop(["RFSTDTC"]))
    st = runner.run(graph.sdtm_ex_graph(), no_rf).status["nodes"]
    assert any(v.get("error") == "DM is missing variables: RFSTDTC" for v in st.values())


def test_templates_catalog_and_registry_include_ex_lb():
    cat = {t["id"]: t for t in graph.templates_catalog()}
    full = cat["ZEAL_SDTM_FULL"]
    assert full["lanes"] == ["DM", "AE", "EX", "LB"]
    assert full["sources"] == ["RAW_DM", "RAW_AE", "RAW_EX", "RAW_LB"]
    # each of the AE, EX and LB lanes: mapping, --DY step, --SEQ step, validation
    assert full["stages"] == {"start": 4, "timing": 3, "finish": 7} and full["blocks"] == 14
    reg = blocks.registry_client()
    assert {"sdtm.ex_from_raw", "sdtm.validate_ex", "sdtm.lb_from_raw", "sdtm.validate_lb"} <= set(reg["zeal"]["blocks"])
    assert {"RAW_EX", "RAW_LB", "EX", "LB"} <= set(reg["datasets"])
    labels = runner.default_labels()
    assert labels["LBSTRESN"] == "Numeric Result/Finding in Standard Units" and labels["EXTRT"] == "Name of Treatment"


# ---- SDTM -> ADaM consistency ----------------------------------------------------------------

def test_mapped_ex_feeds_adam_treatment_dates(mapped):
    """ADaM TRTSDT from mapped EX agrees with DM RFSTDTC, including the collected dose time."""
    dm, ex = mapped["DM"], mapped["EX"]
    subjects = Table.from_records([{"USUBJID": u} for u in dm["USUBJID"]])
    out = adam.derive_trt_dates(subjects, ex=ex)
    rf = {r["USUBJID"]: r["RFSTDTC"] for r in dm.rows()}
    for r in out.rows():
        want = dt.date.fromisoformat(rf[r["USUBJID"]]) if rf[r["USUBJID"]] else None
        assert r["TRTSDT"] == want, r["USUBJID"]
    s1 = _one(out, USUBJID=_usubjid(dm, "SUBJ-0001"))
    assert s1["TRTSDTM"] == dt.datetime.combine(s1["TRTSDT"], dt.time(9, 30)) and s1["TRTSTMF"] is None


# ---- CLI, ingestion and local server ---------------------------------------------------------

def test_cli_ingest_and_server_cover_ex_lb(tmp_path, capsys):
    assert cli.main(["generate-fixtures", "--output", str(tmp_path / "edc"), "--subjects", "8", "--seed", "3"]) == 0
    gen = json.loads(capsys.readouterr().out)
    assert gen["files"]["raw_ex.csv"]["rows"] > 0 and gen["files"]["raw_lb.csv"]["rows"] > 0

    assert cli.main(["map-sdtm", "--input", str(tmp_path / "edc"), "--output", str(tmp_path / "sdtm")]) == 0
    out = json.loads(capsys.readouterr().out)
    assert {"DM", "AE", "EX", "LB"} <= set(out["domains"])
    assert (tmp_path / "sdtm" / "ex.csv").is_file() and (tmp_path / "sdtm" / "lb.csv").is_file()

    for pipe in ("sdtm_full", "sdtm_ex", "sdtm_lb"):
        assert cli.main(["run", pipe, "--raw-edc", str(tmp_path / "edc")]) == 0
        res = json.loads(capsys.readouterr().out)
        assert res["ok"] is True and res["rows"] > 0, pipe
    assert cli.main(["compile", "sdtm_full", "--output", str(tmp_path / "full.py")]) == 0
    assert "sdtm.lb_from_raw(" in (tmp_path / "full.py").read_text(encoding="utf-8")

    from_raw = ingest.ingest_sdtm("raw_edc", data_dir=tmp_path / "edc")
    assert {"DM", "AE", "EX", "LB"} <= set(from_raw)
    csv_in = ingest.ingest_sdtm("csv", data_dir=tmp_path / "sdtm")
    assert set(csv_in) == set(from_raw) and csv_in["LB"].nrows == from_raw["LB"].nrows

    state = server.RuntimeState(raw_edc_dir=tmp_path / "edc")
    pv = state.sdtm_preview_payload(limit=3, domains=["EX", "LB"])
    assert set(pv) == {"EX", "LB"} and len(pv["LB"]["rows"]) == 3
    full = next(t for t in state.config_payload()["templates"] if t["id"] == "ZEAL_SDTM_FULL")
    run = state.run_payload({"graph": full["graph"], "rev": 1, "preview": ["n12"]})
    assert all(v["state"] == "ok" for v in run["nodes"].values()) and "n12" in run["zeal"]["previews"]
