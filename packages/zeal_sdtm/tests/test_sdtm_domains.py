# SPDX-License-Identifier: MIT
"""Tests for the 15 extended SDTM domains (DS, MH, DV, CE, HO, CM, SU, PR, VS, EG, PE, QS, SC, IE, SV)."""
from __future__ import annotations

import io
import json
import re
import warnings

import pytest

from zeal_sdtm import adam, blocks, cli, compiler, contracts, fixtures, graph, ingest, runner, sdtm, sdtm_domains, server
from zeal_sdtm.sdtm_domains import DOMAINS, Findings, standardize_result
from zeal_sdtm.table import Table

EXTENDED = ["DS", "MH", "DV", "CE", "HO", "CM", "SU", "PR", "VS", "EG", "PE", "QS", "SC", "IE", "SV"]
ALL_19 = ["DM", "AE", "EX", "LB", *EXTENDED]
#: every SDTM dataset mapped from raw EDC, in output order (SUPPDM follows DM)
ALL_SDTM = ["DM", "SUPPDM", "AE", "EX", "LB", *EXTENDED]
SPEC = json.loads((blocks.SPECS_DIR / "sdtm.json").read_text(encoding="utf-8"))["domains"]
BLOCKS = blocks.all_blocks()


@pytest.fixture(scope="module")
def mapped(raw_edc):
    return sdtm.map_raw_to_sdtm(raw_edc)


@pytest.fixture(scope="module")
def rf(mapped):
    return {r["USUBJID"]: r for r in mapped["DM"].rows()}


def _collect(fn, *args, **kwargs):
    tok, sink = adam.collecting()
    try:
        return fn(*args, **kwargs), sink
    finally:
        adam.stop_collecting(tok)


def _u(mapped, subjid):
    return next(r["USUBJID"] for r in mapped["DM"].rows() if r["SUBJID"] == subjid)


def _set(table, col, i, value):
    t = table.copy()
    vals = list(t[col])
    vals[i] = value
    t[col] = vals
    return t


# ---- catalog, spec and registry --------------------------------------------------------------

def test_fifteen_extended_domains_are_declared_everywhere():
    assert list(DOMAINS) == EXTENDED
    assert sdtm.sdtm_domain_codes() == ALL_19
    assert set(sdtm.raw_edc_files()) == {f"RAW_{d}" for d in ALL_19} | {"RAW_RAND", "RAW_BIOMARKER"}
    assert sdtm.sdtm_dataset_codes() == ALL_SDTM
    for d in EXTENDED:
        assert d in SPEC and SPEC[d]["keys"][:2] == ["STUDYID", "USUBJID"]
        assert f"RAW_{d}" in blocks.DATASET_LABELS and d in blocks.DATASET_LABELS
        assert f"sdtm.{d.lower()}_from_raw" in BLOCKS and f"sdtm.validate_{d.lower()}" in BLOCKS
    assert {g for grp in sdtm_domains.DOMAIN_GROUPS.values() for g in grp} == set(ALL_19) - {"DM"}


@pytest.mark.parametrize("dom", EXTENDED)
def test_block_metadata_and_compiled_name(dom):
    spec = DOMAINS[dom]
    m = BLOCKS[f"sdtm.{dom.lower()}_from_raw"].spec
    v = BLOCKS[f"sdtm.validate_{dom.lower()}"].spec
    assert m["zeal"]["reads"] == [
        {"arg": "data", "domain": f"RAW_{dom}", "vars": list(spec.raw_required)},
        {"arg": "dm", "domain": "DM", "vars": spec.dm_reads},
    ]
    assert m["zeal"]["derives"] == spec.variables and m["zeal"]["dataset"] == [dom] == v["zeal"]["dataset"]
    assert (m["zeal"]["stage"], v["zeal"]["stage"]) == ("start", "finish")
    assert set(v["zeal"]["requires"]) <= set(spec.variables)
    # compiled pipelines call sdtm.<dom>_from_raw: the name must resolve on the sdtm module
    assert getattr(sdtm, f"{dom.lower()}_from_raw") is BLOCKS[m["fn"]].impl
    assert getattr(sdtm, f"validate_{dom.lower()}") is BLOCKS[v["fn"]].impl
    labels = spec.label_map
    assert set(labels) == set(spec.variables)
    for var, label in labels.items():
        assert label != var and len(label) <= 40, (var, label)


# ---- raw EDC generation ----------------------------------------------------------------------

@pytest.mark.parametrize("dom", EXTENDED)
def test_raw_extracts_are_deterministic_independent_streams(dom, raw_edc):
    name = f"RAW_{dom}"
    assert raw_edc[name].columns == list(DOMAINS[dom].raw_required) and raw_edc[name].nrows > 0
    a = fixtures.generate_raw_edc(n_subjects=14, seed=5)
    b = fixtures.generate_raw_edc(n_subjects=14, seed=5)
    assert a[name].equals(b[name])
    # every subject in an extract is a DM subject
    assert {r["SUBJECT_ID"] for r in a[name].rows()} <= {r["SUBJECT_ID"] for r in a["RAW_DM"].rows()}


def test_small_studies_still_map_every_extract():
    for n in (1, 3, 12):
        out = sdtm.map_raw_to_sdtm(fixtures.generate_raw_edc(n_subjects=n, seed=n))
        assert set(out) <= set(ALL_SDTM) and {"DM", "SUPPDM", "AE", "EX", "LB", "DS", "VS", "SV"} <= set(out)
        assert ("IE" in out) == (n >= 2)  # IE has records only for eligibility exceptions


def test_loader_requires_and_rejects_extended_extracts(tmp_path):
    fixtures.write_raw_edc_fixtures(tmp_path, n_subjects=4, seed=1)
    (tmp_path / "raw_cm.csv").unlink()
    every = sdtm.load_raw_edc(tmp_path, extracts="all")
    assert "RAW_CM" not in every and {"RAW_EX", "RAW_LB", "RAW_VS", "RAW_RAND"} <= set(every)
    # version 1 default: demographics and adverse events (plus what is required)
    assert set(sdtm.load_raw_edc(tmp_path)) == {"RAW_DM", "RAW_AE"}
    assert set(sdtm.load_raw_edc(tmp_path, require=("VS",))) == {"RAW_DM", "RAW_AE", "RAW_VS"}
    assert set(sdtm.load_raw_edc(tmp_path, extracts=("ex", "RAW_LB"))) == {"RAW_DM", "RAW_AE", "RAW_EX", "RAW_LB"}
    with pytest.raises(sdtm.EDCLoadError, match="Unknown raw EDC extract.*RAW_ZZ"):
        sdtm.load_raw_edc(tmp_path, extracts=("ZZ",))
    with pytest.raises(sdtm.EDCLoadError, match="Missing required raw EDC concomitant medications file"):
        sdtm.load_raw_edc(tmp_path, require=("CM",))
    with pytest.raises(sdtm.EDCLoadError, match="Unknown raw EDC extract"):
        sdtm.load_raw_edc(tmp_path, require=("XX",))
    (tmp_path / "raw_vs.csv").write_text("STUDY_ID,SITE_ID,SUBJECT_ID\nS,1,2\n", encoding="utf-8")
    with pytest.raises(sdtm.EDCLoadError, match="raw_vs.csv is missing required raw EDC columns: VISIT_NUM"):
        sdtm.load_raw_edc(tmp_path, extracts="all")
    assert set(sdtm.load_raw_edc(tmp_path)) == {"RAW_DM", "RAW_AE"}  # a broken extract not asked for is not read


# ---- generic mapping invariants (every domain) -----------------------------------------------

@pytest.mark.parametrize("dom", EXTENDED)
def test_mapped_domain_invariants(dom, mapped, rf):
    spec = DOMAINS[dom]
    t = mapped[dom]
    assert t.columns == spec.variables
    assert [c for c in t.columns if c in SPEC[dom]["vars"]] == SPEC[dom]["vars"]
    assert set(t["DOMAIN"]) == {dom}
    assert set(t["USUBJID"]) <= set(rf)
    assert t.attrs["dataset"] == dom and t.labels == spec.label_map

    seq = f"{dom}SEQ"
    if seq in t:
        by: dict[str, list[int]] = {}
        for u, s in zip(t["USUBJID"], t[seq]):
            by.setdefault(u, []).append(s)
        assert all(v == list(range(1, len(v) + 1)) for v in by.values())
    assert not any(t.duplicated(SPEC[dom]["keys"]))

    for col in [c for c in t.columns if c.endswith("DTC")]:
        assert all(sdtm.iso8601_ok(v) for v in t[col]), col
    for dtc, dy in spec.study_days:
        for r in t.rows():
            assert r[dy] == sdtm.sdtm_study_day(r[dtc], rf[r["USUBJID"]]["RFSTDTC"])
            assert r[dy] != 0
    if spec.epoch_from:
        for r in t.rows():
            d = rf[r["USUBJID"]]
            assert r["EPOCH"] == sdtm_domains.epoch_of(r[spec.epoch_from], d["RFSTDTC"], d["RFENDTC"])
    for col, allowed in SPEC[dom].get("ct", {}).items():
        if col in t:
            assert {v for v in t[col] if v is not None} <= set(allowed), col


@pytest.mark.parametrize("dom", EXTENDED)
def test_validation_passes_and_survives_csv_round_trip(dom, mapped, tmp_path):
    validate = BLOCKS[f"sdtm.validate_{dom.lower()}"].impl
    assert validate(mapped[dom]).equals(mapped[dom])
    back = Table.from_csv(mapped[dom].to_csv(tmp_path / f"{dom}.csv"), dataset=dom)
    assert validate(back).nrows == mapped[dom].nrows


@pytest.mark.parametrize("dom", EXTENDED)
def test_validator_rejects_generic_breaks(dom, mapped):
    validate = BLOCKS[f"sdtm.validate_{dom.lower()}"].impl
    t = mapped[dom]
    with pytest.raises(adam.BlockError, match=f"DOMAIN must be '{dom}'"):
        validate(_set(t, "DOMAIN", 0, "ZZ"))
    with pytest.raises(adam.BlockError, match="duplicate record"):
        validate(Table.from_records([t.row(0), *t.rows()], columns=t.columns))
    missing_var = SPEC[dom]["vars"][-1]
    with pytest.raises(adam.BlockError, match=f"{dom} is missing required variables: {missing_var}"):
        validate(t.drop([missing_var]))
    dtc = next(c for c in t.columns if c.endswith("DTC"))
    with pytest.raises(adam.BlockError, match=f"{dtc} is not ISO 8601"):
        validate(_set(t, dtc, 0, "2025-02-30"))
    ct_col = next((c for c, allowed in SPEC[dom]["ct"].items() if c in t and c != "DOMAIN"), None)
    if ct_col:
        with pytest.raises(adam.BlockError, match=f"{ct_col} outside controlled terminology: NOT-A-TERM"):
            validate(_set(t, ct_col, 0, "NOT-A-TERM"))
    req = next(c for c in DOMAINS[dom].required if c not in ("STUDYID", "DOMAIN", "USUBJID"))
    with pytest.raises(adam.BlockError, match=f"{req} is missing"):
        validate(_set(t, req, 0, None))


@pytest.mark.parametrize("dom", EXTENDED)
def test_mapping_errors(dom, raw_edc, mapped):
    mapper = BLOCKS[f"sdtm.{dom.lower()}_from_raw"].impl
    raw = raw_edc[f"RAW_{dom}"]
    col = DOMAINS[dom].raw_required[-1]
    with pytest.raises(adam.BlockError, match=f"RAW_{dom} is missing columns: {col}"):
        mapper(raw.drop([col]), dm=mapped["DM"])
    with pytest.raises(adam.BlockError, match="DM is missing columns: RFENDTC"):
        mapper(raw, dm=mapped["DM"].drop(["RFENDTC"]))
    orphan = Table.from_records([dict(raw.row(0), SUBJECT_ID="SUBJ-9999")], columns=raw.columns)
    out, sink = _collect(mapper, orphan, dm=mapped["DM"])
    assert any(f"subject(s) in RAW_{dom} not found in DM" in w for w in sink)
    assert all(u.endswith("-SUBJ-9999") for u in out["USUBJID"])  # IE may drop the row (not an exception)


def test_clean_fixtures_only_warn_about_designed_edge_cases(raw_edc):
    _, sink = _collect(sdtm.map_raw_to_sdtm, raw_edc)
    assert sink == ["QS: 1 subject visit(s) without a PHQ-9 total (not all nine items scored): STUDY-001-SITE-02-SUBJ-0002 visit 4"]


# ---- engine helpers ----------------------------------------------------------------------------

def test_standardize_result_and_epoch_rules():
    rules = Findings(
        conversions={("TEMP", "F"): ("C", 5 / 9, 1, -32.0), ("ALT", "U/L"): ("U/L", 1.0, 0, 0.0)},
        result_codes={"INTP": {"ABNORMAL": "ABNORMAL"}, "*": {"SEVERAL DAYS": 1}},
    )
    assert standardize_result("98.6", "TEMP", "F", rules) == ("37", 37.0, "C", True)
    assert standardize_result("<5", "ALT", "U/L", rules) == ("<5", None, "U/L", True)
    assert standardize_result("Abnormal", "INTP", None, rules) == ("ABNORMAL", None, None, True)
    assert standardize_result("Several days", "PHQ901", None, rules) == ("1", 1.0, None, True)
    assert standardize_result("12", "ALT", "mmol/L", rules) == ("12", None, None, False)
    assert standardize_result("7", "SCORE", None, rules) == ("7", 7.0, None, True)
    assert standardize_result("Bachelor's degree", "EDULEVEL", None, rules)[0] == "BACHELOR'S DEGREE"

    ref = ("2025-03-05", "2025-06-30")
    assert sdtm_domains.epoch_of("2025-03-04", *ref) == "SCREENING"
    assert sdtm_domains.epoch_of("2025-03-05", *ref) == "TREATMENT"
    assert sdtm_domains.epoch_of("2025-06-30", *ref) == "TREATMENT"
    assert sdtm_domains.epoch_of("2025-07-01", *ref) == "FOLLOW-UP"
    assert sdtm_domains.epoch_of("2025-07", *ref) is None
    assert sdtm_domains.epoch_of("2025-07-01", None, None) == "SCREENING"


def test_code_lists_numbers_and_uncoded_values(raw_edc, mapped):
    raw = raw_edc["RAW_CM"]
    row = raw.row(0)
    special = Table.from_records([
        dict(row, FREQUENCY="every other day", ROUTE="sc", DOSE_UNIT="MCG"),
    ], columns=raw.columns)
    out, sink = _collect(sdtm.cm_from_raw, special, dm=mapped["DM"])
    assert (out["CMDOSFRQ"][0], out["CMROUTE"][0], out["CMDOSU"][0]) == ("EVERY OTHER DAY", "SUBCUTANEOUS", "ug")
    assert any("CMDOSFRQ value(s) not in the mapping code list" in w for w in sink)
    with pytest.raises(adam.BlockError, match="CMDOSFRQ outside controlled terminology: EVERY OTHER DAY"):
        sdtm.validate_cm(out)
    with pytest.raises(adam.BlockError, match="invalid DOSE for subject"):
        sdtm.cm_from_raw(Table.from_records([dict(row, DOSE="ten")], columns=raw.columns), dm=mapped["DM"])


# ---- events --------------------------------------------------------------------------------

def test_ds_disposition_rules_and_adam_compatibility(mapped, rf):
    ds, dm = mapped["DS"], mapped["DM"]
    for r in ds.rows():
        if r["DSCAT"] == "PROTOCOL MILESTONE" or r["DSDECOD"] == "SCREEN FAILURE" or not rf[r["USUBJID"]]["RFSTDTC"]:
            assert r["EPOCH"] == "SCREENING"
        else:
            assert r["EPOCH"] == ("TREATMENT" if r["DSSCAT"] == "STUDY TREATMENT" else "FOLLOW-UP")
    assert {r["DSDECOD"] for r in ds.rows() if r["DSTERM"].upper().startswith("DEATH DUE TO")} == {"DEATH"}
    scrn = [r for r in ds.rows() if r["USUBJID"] == _u(mapped, "SUBJ-0024")]
    assert [r["DSDECOD"] for r in scrn] == ["INFORMED CONSENT OBTAINED", "SCREEN FAILURE"]

    # mapped DS + EX drive the ADaM population and disposition blocks
    subjects = Table.from_records([{"USUBJID": u} for u in dm["USUBJID"]])
    x = adam.derive_trt_dates(subjects, ex=mapped["EX"])
    x = adam.derive_pop_flags(x, ds=ds)
    x = adam.derive_disposition(x, ds=ds)
    by = {r["USUBJID"]: r for r in x.rows()}
    for u, d in rf.items():
        assert by[u]["ITTFL"] == ("N" if d["ACTARMCD"] == "SCRNFAIL" else "Y")
        assert by[u]["SAFFL"] == ("Y" if d["RFSTDTC"] else "N")
    assert by[_u(mapped, "SUBJ-0009")]["DCSREAS"] == "DEATH"  # died (DM DTHFL)
    assert by[_u(mapped, "SUBJ-0003")]["EOSSTT"] == "ONGOING"  # no end-of-study record yet
    with pytest.raises(adam.BlockError, match="more than one RANDOMIZED record"):
        rnd = next(i for i, d in enumerate(ds["DSDECOD"]) if d == "RANDOMIZED")
        sdtm.validate_ds(Table.from_records([*ds.rows(), dict(ds.row(rnd), DSSEQ=99)], columns=ds.columns))


def test_mh_partial_dates_ongoing_and_post_dose_warning(raw_edc, mapped):
    mh = mapped["MH"]
    raw_years = [r for r in raw_edc["RAW_MH"].rows() if r["START_DATE"] and r["START_DATE"].startswith("UN-UNK-")]
    assert raw_years and all(sdtm.to_iso8601(r["START_DATE"]) == r["START_DATE"][-4:] for r in raw_years)
    assert {len(v) for v in mh["MHSTDTC"] if v} >= {4, 7, 10}  # year, year-month and full dates are kept
    for r in mh.rows():
        assert (r["MHENRTPT"] == "ONGOING") == (r["MHENTPT"] == "SCREENING")
        if r["MHENRTPT"] == "ONGOING":
            assert r["MHENDTC"] is None
    assert {r["MHCAT"] for r in mh.rows() if r["MHDECOD"] == "RHEUMATOID ARTHRITIS"} == {"PRIMARY DIAGNOSIS"}
    with pytest.raises(adam.BlockError, match="ONGOING \\(MHENRTPT\\) but have an MHENDTC"):
        i = list(mh["MHENRTPT"]).index("ONGOING")
        sdtm.validate_mh(_set(mh, "MHENDTC", i, "2020-01-01"))
    late = Table.from_records([dict(raw_edc["RAW_MH"].row(0), START_DATE="2030-01-01")], columns=raw_edc["RAW_MH"].columns)
    _, sink = _collect(sdtm.mh_from_raw, late, dm=mapped["DM"])
    assert any("starting on or after RFSTDTC" in w for w in sink)


def test_dv_ce_ho_cross_domain_consistency(raw_edc, mapped):
    dv, ce, ho = mapped["DV"], mapped["CE"], mapped["HO"]
    s2 = [r for r in dv.rows() if r["USUBJID"] == _u(mapped, "SUBJ-0002") and r["DVCAT"] == "ELIGIBILITY"]
    assert len(s2) == 1 and s2[0]["DVSCAT"] == "MAJOR" and "EX02" in s2[0]["DVTERM"]

    for r in ce.rows():
        if r["CEOCCUR"] == "N":
            assert r["CESEV"] is None and r["CESTDTC"] is None and r["EPOCH"] is None
        if r["CEPRESP"] != "Y":
            assert r["CEOCCUR"] is None
    assert {r["CEOCCUR"] for r in ce.rows() if r["CEPRESP"] == "Y"} == {"Y", "N"}
    with pytest.raises(adam.BlockError, match="CEOCCUR N have a severity or start date"):
        i = list(ce["CEOCCUR"]).index("N")
        sdtm.validate_ce(_set(ce, "CESEV", i, "MILD"))

    spontaneous = dict(raw_edc["RAW_CE"].row(0), PRESPECIFIED="", OCCURRED="Yes", START_DATE="2025-03-01")
    out = sdtm.ce_from_raw(Table.from_records([spontaneous], columns=raw_edc["RAW_CE"].columns), dm=mapped["DM"])
    assert (out["CEPRESP"][0], out["CEOCCUR"][0]) == (None, None)  # occurrence only for pre-specified events

    serious = [r for r in raw_edc["RAW_AE"].rows() if r["SERIOUS_FLAG"] == "Yes"]
    admits = {(r["USUBJID"], r["HOSTDTC"]) for r in ho.rows() if r["HODECOD"] != "EMERGENCY ROOM"}
    assert len(admits) == len({(r["SUBJECT_ID"], r["START_DATE"]) for r in serious})
    icu = [r for r in ho.rows() if r["HODECOD"] == "INTENSIVE CARE UNIT"]
    assert icu and all(r["HOENDTC"] is None for r in icu)
    assert len(icu) == sum(1 for r in serious if r["FATAL_FLAG"] == "Yes")


# ---- interventions ---------------------------------------------------------------------------

def test_cm_normalization_ongoing_and_links_to_history(mapped):
    cm, mh = mapped["CM"], mapped["MH"]
    assert set(cm["CMROUTE"]) <= set(SPEC["CM"]["ct"]["CMROUTE"]) and "RESPIRATORY (INHALATION)" in set(cm["CMROUTE"])
    assert {"QD", "BID", "TID", "PRN", "QW"} <= set(cm["CMDOSFRQ"])
    for r in cm.rows():
        if r["CMENRTPT"] == "ONGOING":
            assert r["CMENDTC"] is None and r["CMENTPT"] == "END OF STUDY"
    # every subject with rheumatoid arthritis (primary diagnosis, ongoing) takes methotrexate
    ra = {r["USUBJID"] for r in mh.rows() if r["MHDECOD"] == "RHEUMATOID ARTHRITIS"}
    mtx = {r["USUBJID"] for r in cm.rows() if r["CMDECOD"] == "METHOTREXATE" and r["CMENRTPT"] == "ONGOING"}
    assert ra == mtx
    with pytest.raises(adam.BlockError, match="CMDOSE must be a non-negative number"):
        sdtm.validate_cm(_set(cm, "CMDOSE", 0, -1))


def test_su_never_current_former_rules(mapped):
    su = mapped["SU"]
    for r in su.rows():
        if r["SUNCF"] == "NEVER":
            assert r["SUDOSE"] is None and r["SUSTDTC"] is None
        if r["SUNCF"] == "CURRENT":
            assert r["SUENDTC"] is None
    assert {r["SUCAT"]: r["SUDOSU"] for r in su.rows() if r["SUDOSU"]} == {"TOBACCO": "PACK", "ALCOHOL": "DRINK", "CAFFEINE": "CUP"}
    never = list(su["SUNCF"]).index("NEVER")
    with pytest.raises(adam.BlockError, match="NEVER record\\(s\\) have a dose"):
        sdtm.validate_su(_set(su, "SUDOSE", never, 1))
    cur = list(su["SUNCF"]).index("CURRENT")
    with pytest.raises(adam.BlockError, match="CURRENT record\\(s\\) have an end date"):
        sdtm.validate_su(_set(su, "SUENDTC", cur, "2024"))


def test_pr_procedures_follow_adverse_events(raw_edc, mapped):
    pr = mapped["PR"]
    assert set(pr["PRLOC"]) == {"CHEST", "KNEE"}  # "Chest" / "chest" normalized
    ae_starts = {
        (r["SUBJECT_ID"], r["START_DATE"], r["VERBATIM_TERM"])
        for r in raw_edc["RAW_AE"].rows() if r["PREFERRED_TERM"] in ("PNEUMONIA", "COUGH", "ARTHRALGIA")
    }
    for r in pr.rows():
        subjid = "-".join(r["USUBJID"].split("-")[-2:])
        if r["PRINDC"] == "Screening":
            assert r["EPOCH"] == "SCREENING" and r["PRDECOD"] == "CHEST X-RAY"
        else:  # done for an AE, on the AE start date, with the AE as indication
            assert (subjid, r["PRSTDTC"], r["PRINDC"]) in ae_starts
            assert r["EPOCH"] == "TREATMENT"


# ---- findings --------------------------------------------------------------------------------

def test_vs_units_baseline_and_adam_baseline_vitals(raw_edc, mapped):
    vs = mapped["VS"]
    imperial = [r for r in vs.rows() if r["VSORRESU"] in ("in", "LB", "F")]
    assert imperial and all(r["USUBJID"].split("-")[-3] == "03" for r in imperial)
    for r in imperial:
        conv = DOMAINS["VS"].findings.conversions[(r["VSTESTCD"], r["VSORRESU"])]
        assert r["VSSTRESU"] == conv[0]
        assert r["VSSTRESN"] == adam.round_half_away((float(r["VSORRES"]) + conv[3]) * conv[1], conv[2])
    assert set(vs["VSSTRESU"]) - {None} == {"cm", "kg", "mmHg", "beats/min", "C"}
    assert "beats/min" in set(vs["VSORRESU"])  # "bpm" normalized

    s3 = [r for r in vs.rows() if r["USUBJID"] == _u(mapped, "SUBJ-0003") and r["VSTESTCD"] == "SYSBP"]
    assert [r["VISIT"] for r in s3 if r["VSBLFL"] == "Y"] == ["SCREENING"]
    assert next(r for r in s3 if r["VISIT"] == "DAY 1")["VSSTAT"] == "NOT DONE"

    subjects = Table.from_records([{"USUBJID": u} for u in mapped["DM"]["USUBJID"]])
    bl = {r["USUBJID"]: r for r in adam.derive_baseline_vitals(subjects, vs=vs).rows()}
    for r in vs.rows():
        if r["VSTESTCD"] == "HEIGHT" and r["VSBLFL"] == "Y":
            assert bl[r["USUBJID"]]["HEIGHTBL"] == r["VSSTRESN"]
    assert all(v["BMIBL"] is not None for u, v in bl.items() if v["WEIGHTBL"] is not None)


def test_not_done_clears_result_units_and_flags_conflicts(raw_edc, mapped):
    raw = raw_edc["RAW_VS"]
    base = next(r for r in raw.rows() if r["NOT_DONE"] != "Y" and r["UNIT"])
    rows = [
        dict(base, RESULT="", UNIT=base["UNIT"], NOT_DONE="Yes", REASON_NOT_DONE="Subject refused"),
        dict(base, NOT_DONE="Y", REASON_NOT_DONE="Entered in error", VISIT_NUM="9"),  # result AND not done
    ]
    out = sdtm.vs_from_raw(Table.from_records(rows, columns=raw.columns), dm=mapped["DM"])
    nd = out.row(0) if out["VISITNUM"][0] != 9 else out.row(1)
    assert (nd["VSSTAT"], nd["VSREASND"], nd["VSORRES"], nd["VSORRESU"], nd["VSSTRESN"]) == (
        "NOT DONE", "Subject refused", None, None, None)
    with pytest.raises(adam.BlockError, match=r"VSORRES is filled for 1 record\(s\) with VSSTAT NOT DONE"):
        sdtm.validate_vs(out)


def test_eg_seconds_interpretation_and_not_done(mapped):
    eg = mapped["EG"]
    site2 = [r for r in eg.rows() if r["EGORRESU"] == "sec"]
    assert site2 and all(r["EGSTRESU"] == "msec" and r["EGSTRESN"] == round(float(r["EGORRES"]) * 1000) for r in site2)
    assert set(eg["EGSTRESC"][i] for i, t in enumerate(eg["EGTESTCD"]) if t == "INTP") <= {"NORMAL", "ABNORMAL"}
    for r in eg.rows():
        if r["EGTESTCD"] == "INTP" and r["EGSTRESC"] == "ABNORMAL":
            qtcf = next(x for x in eg.rows() if x["USUBJID"] == r["USUBJID"] and x["VISITNUM"] == r["VISITNUM"] and x["EGTESTCD"] == "QTCFAG")
            assert qtcf["EGSTRESN"] is None or qtcf["EGSTRESN"] > 440
    nd = [r for r in eg.rows() if r["EGSTAT"] == "NOT DONE"]
    assert [(r["USUBJID"], r["EGTESTCD"], r["VISIT"]) for r in nd] == [(_u(mapped, "SUBJ-0004"), "QTCFAG", "WEEK 4")]
    assert all(r["EGDTC"][10:11] == "T" for r in eg.rows())  # ECG collected with a time


def test_pe_findings_clinical_significance_and_baseline_per_location(mapped):
    pe = mapped["PE"]
    for r in pe.rows():
        if r["PESTRESC"] == "ABNORMAL":
            assert r["PECLSIG"] in ("Y", "N") and r["PEORRES"] not in ("NORMAL", None)
        else:
            assert r["PECLSIG"] is None and r["PEORRES"] == "NORMAL"
    flags = {(r["USUBJID"], r["PELOC"]) for r in pe.rows() if r["PEBLFL"] == "Y"}
    treated = {u for u, d in {r["USUBJID"]: r for r in mapped["DM"].rows()}.items() if d["RFSTDTC"]}
    assert flags == {(u, loc) for u in treated for loc in SPEC["PE"]["ct"]["PELOC"]}
    abn = list(pe["PESTRESC"]).index("ABNORMAL")
    with pytest.raises(adam.BlockError, match="PECLSIG is missing for 1 ABNORMAL"):
        sdtm.validate_pe(_set(pe, "PECLSIG", abn, None))


def test_qs_scores_totals_and_tampering(mapped):
    qs = mapped["QS"]
    items = [r for r in qs.rows() if r["QSTESTCD"] != "PHQ9TOT"]
    assert all(r["QSSTRESN"] in (0.0, 1.0, 2.0, 3.0) for r in items if r["QSSTAT"] is None)
    totals = [r for r in qs.rows() if r["QSTESTCD"] == "PHQ9TOT"]
    assert totals and all(r["QSDRVFL"] == "Y" for r in totals)
    assert all(r["QSDRVFL"] is None for r in items)
    for t in totals:
        visit_items = [r["QSSTRESN"] for r in items if r["USUBJID"] == t["USUBJID"] and r["VISITNUM"] == t["VISITNUM"]]
        assert len(visit_items) == 9 and t["QSSTRESN"] == sum(visit_items)
    s2 = _u(mapped, "SUBJ-0002")
    assert not [t for t in totals if t["USUBJID"] == s2 and t["VISITNUM"] == 4]
    assert [t["QSBLFL"] for t in totals if t["VISITNUM"] == 2] == ["Y"] * sum(1 for t in totals if t["VISITNUM"] == 2)
    i = list(qs["QSTESTCD"]).index("PHQ9TOT")
    with pytest.raises(adam.BlockError, match="PHQ-9 total does not equal the sum"):
        sdtm.validate_qs(_set(_set(qs, "QSSTRESN", i, 99.0), "QSORRES", i, "99"))


def test_sc_childbearing_potential_only_for_women(raw_edc, mapped):
    sc, dm = mapped["SC"], {r["USUBJID"]: r for r in mapped["DM"].rows()}
    cp = [r for r in sc.rows() if r["SCTESTCD"] == "CHILDPOT"]
    assert cp and all(dm[r["USUBJID"]]["SEX"] == "F" and r["SCSTRESC"] in ("Y", "N") for r in cp)
    assert {r["SCTESTCD"] for r in sc.rows()} == {"EDULEVEL", "MARISTAT", "CHILDPOT"}
    male = next(r for r in raw_edc["RAW_DM"].rows() if r["SEX_RAW"] in ("M", "Male"))
    row = dict(raw_edc["RAW_SC"].row(0), SITE_ID=male["SITE_ID"], SUBJECT_ID=male["SUBJECT_ID"],
               CHARACTERISTIC="Childbearing potential", RESULT="No")
    _, sink = _collect(sdtm.sc_from_raw, Table.from_records([row], columns=raw_edc["RAW_SC"].columns), dm=mapped["DM"])
    assert any("male subject(s) with a childbearing potential record" in w for w in sink)
    with pytest.raises(adam.BlockError, match="more than one record per subject and SCTESTCD"):
        sdtm.validate_sc(Table.from_records([*sc.rows(), dict(sc.row(0), SCSEQ=99)], columns=sc.columns))


def test_ie_keeps_only_exceptions(raw_edc, mapped):
    ie = mapped["IE"]
    assert raw_edc["RAW_IE"].nrows == 4 * mapped["DM"].nrows
    got = sorted((r["USUBJID"], r["IETESTCD"], r["IECAT"], r["IEORRES"]) for r in ie.rows())
    assert got == sorted([
        (_u(mapped, "SUBJ-0002"), "EX02", "EXCLUSION", "Y"),
        (_u(mapped, "SUBJ-0024"), "IN02", "INCLUSION", "N"),
    ])
    assert set(ie["EPOCH"]) == {"SCREENING"}
    with pytest.raises(adam.BlockError, match="not exceptions"):
        sdtm.validate_ie(_set(ie, "IEORRES", 0, "N") if ie["IECAT"][0] == "EXCLUSION" else _set(ie, "IEORRES", 0, "Y"))


def test_sv_visits_match_lab_visits(mapped):
    sv, lb = mapped["SV"], mapped["LB"]
    lab_visits = {(r["USUBJID"], r["VISITNUM"], r["LBDTC"][:10]) for r in lb.rows()}
    sched = {(r["USUBJID"], r["VISITNUM"], r["SVSTDTC"]) for r in sv.rows() if r["SVUPDES"] is None}
    assert sched == lab_visits
    for r in sv.rows():
        if r["SVUPDES"]:
            assert r["VISITDY"] is None and not float(r["VISITNUM"]).is_integer()
        else:
            assert r["VISITDY"] == sdtm_domains.VISIT_PLAN[int(r["VISITNUM"])]
        assert r["SVENDTC"] == r["SVSTDTC"]
    uns = next(i for i, d in enumerate(sv["SVUPDES"]) if d)
    with pytest.raises(adam.BlockError, match="SVUPDES is missing for 1 unscheduled"):
        sdtm.validate_sv(_set(sv, "SVUPDES", uns, None))


# ---- contracts, graphs, templates ------------------------------------------------------------

def test_sdtm_contract_across_all_19_domains(mapped):
    contract = contracts.sdtm_contract(tuple(ALL_19))
    assert set(contract) == set(ALL_19)
    assert contracts.validate_sdtm(mapped, contract=contract, require_all=True)
    bad = dict(mapped, CM=_set(mapped["CM"], "CMSTDTC", 0, "12/03/2025"))
    with pytest.raises(contracts.ContractError, match="CM.CMSTDTC has values that are not ISO 8601"):
        contracts.validate_sdtm(bad, contract=contract)
    orphan = Table.from_records([dict(mapped["VS"].row(0), USUBJID="STUDY-001-SITE-09-SUBJ-0999")])
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        contracts.validate_sdtm(dict(mapped, VS=orphan), contract=contract)
    assert any("Subjects in VS without a DM record" in str(w.message) for w in caught)


def _lane_checks(g):
    assert graph.validate_graph(g) == []
    nodes = graph.nodes_by_id(g)
    have: dict[str, set[str]] = {}
    for n in g["nodes"]:
        if n.get("type") != "call":
            continue
        spec = BLOCKS[n["fn"]].spec
        up = nodes[n["input"]]
        prev = set() if up.get("type") == "dataset" else have[n["input"]]
        assert not set(spec["zeal"]["requires"]) - prev, n["fn"]
        if up.get("type") != "dataset":
            up_stage = BLOCKS[up["fn"]].spec["zeal"]["stage"]
            assert blocks.STAGE_IDS.index(up_stage) <= blocks.STAGE_IDS.index(spec["zeal"]["stage"])
        have[n["id"]] = prev | set(spec["zeal"]["derives"])


def test_all_domain_graph_runs_and_compiles_to_identical_python(raw_edc, mapped):
    g = graph.sdtm_all_graph()
    _lane_checks(g)
    res = runner.run(g, raw_edc)
    assert all(v["state"] == "ok" for v in res.status["nodes"].values()), res.status["nodes"]
    by_var = {n["name"]: n["id"] for n in g["nodes"] if n.get("name")}
    assert set(by_var) == {d.lower() for d in ALL_SDTM}
    for d in ALL_SDTM:
        assert res.value(by_var[d.lower()]).equals(mapped[d]), d
    env = dict(raw_edc)
    exec(compile(res.status["code_python"], "<zeal_sdtm>", "exec"), env)
    for d in ALL_SDTM:
        assert env[d.lower()].equals(mapped[d]), d
    assert compiler.needs_external(g) == []


@pytest.mark.parametrize("group", ["events", "interventions", "findings"])
def test_group_and_single_domain_graphs(group, raw_edc, mapped):
    g = graph.sdtm_group_graph(group)
    _lane_checks(g)
    res = runner.run(g, raw_edc)
    assert all(v["state"] == "ok" for v in res.status["nodes"].values())
    for dom in sdtm_domains.DOMAIN_GROUPS[group]:
        if dom in DOMAINS:
            single = graph.sdtm_domain_graph(dom)
            _lane_checks(single)
            out = runner.run(single, dict(raw_edc, DM=mapped["DM"]))
            assert out.result.equals(mapped[dom]), dom


def test_templates_keep_dm_ae_as_the_homepage_default():
    cat = {t["id"]: t for t in graph.templates_catalog()}
    defaults = [t for t in cat.values() if t["default"]]
    assert [t["id"] for t in defaults] == ["ZEAL_SDTM_STUDY"] == [graph.HOMEPAGE_TEMPLATE]
    assert defaults[0]["lanes"] == ["DM", "AE"] and list(graph.HOMEPAGE_DOMAINS) == ["DM", "AE"]
    assert list(cat)[0] == "ZEAL_SDTM_STUDY"  # also first, for boards that ignore the flag
    assert cat["ZEAL_SDTM_ALL"]["lanes"] == ALL_SDTM and cat["ZEAL_SDTM_ALL"]["blocks"] == 46  # + --DY / --SEQ steps of AE, EX, LB
    assert cat["ZEAL_SDTM_ALL"]["sources"] == ["RAW_DM", "RAW_RAND", "RAW_BIOMARKER", *[f"RAW_{d}" for d in ALL_19[1:]]]
    for grp in ("EVENTS", "INTERVENTIONS", "FINDINGS"):
        assert cat[f"ZEAL_SDTM_{grp}"]["lanes"][0] == "DM" and not cat[f"ZEAL_SDTM_{grp}"]["default"]


# ---- server, homepage, CLI -------------------------------------------------------------------

def _get(handler_cls, path):
    raw = f"GET {path} HTTP/1.1\r\nHost: localhost\r\nContent-Length: 0\r\n\r\n".encode()

    class _Sock:
        def __init__(self):
            self.r, self.w = io.BytesIO(raw), io.BytesIO()

        def makefile(self, mode, *a, **k):
            return self.r if "r" in mode else self.w

        def sendall(self, data):
            self.w.write(data)

    s = _Sock()
    handler_cls(s, ("127.0.0.1", 0), None)
    head, _, body = s.w.getvalue().partition(b"\r\n\r\n")
    return int(head.split(b" ", 2)[1]), body


def test_homepage_loads_only_dm_and_ae_by_default():
    state = server.RuntimeState()
    cfg = state.config_payload()
    assert cfg["homepage"] == {"template": "ZEAL_SDTM_STUDY", "domains": ["DM", "AE"]}
    assert [d["id"] for d in cfg["sdtm"]] == ALL_SDTM and all(d["rows"] > 0 for d in cfg["sdtm"])
    assert set(state.sdtm_preview_payload()) == {"DM", "AE"}
    assert set(state.sdtm_preview_payload(domains="cm, vs")) == {"CM", "VS"}
    assert list(state.sdtm_preview_payload(domains="all")) == ALL_SDTM
    with pytest.raises(ValueError, match="no mapped SDTM domain: XX"):
        state.sdtm_preview_payload(domains=["XX"])

    h = server.make_handler(state)
    code, body = _get(h, "/")
    assert code == 200 and body == blocks.INDEX_HTML.read_bytes()
    code, body = _get(h, "/api/sdtm/preview")
    assert code == 200 and set(json.loads(body)) == {"DM", "AE"}
    code, body = _get(h, "/api/sdtm/preview?domains=EG,QS")
    assert code == 200 and set(json.loads(body)) == {"EG", "QS"}
    assert _get(h, "/api/sdtm/preview?domains=all")[0] == 200
    assert _get(h, "/api/sdtm/preview?domains=ZZ")[0] == 404
    for asset in re.findall(r'(?:href|src)="(web/[^"]+)"', blocks.INDEX_HTML.read_text(encoding="utf-8")):
        assert _get(h, "/" + asset)[0] == 200
    assert _get(h, "/static/zeal_board.js")[0] == 200
    assert _get(h, "/web/../pyproject.toml")[0] == 404

    js = (blocks.WEB_DIR / "zeal_host_bridge.js").read_text(encoding="utf-8")
    assert "CONFIG.homepage.domains" in js and "/api/sdtm/preview?domains=" in js
    assert "t.default" in (blocks.WEB_DIR / "zeal_board.js").read_text(encoding="utf-8")


def test_offline_bundle_has_every_domain_on_demand():
    html_text = server.build_offline_html()
    snap = json.loads(re.search(r"__ZEAL_OFFLINE_SNAPSHOT__ = (\{.*?\});</script>", html_text, re.S).group(1).replace("<\\/", "</"))
    assert list(snap["sdtm_preview"]) == ALL_SDTM
    assert snap["config"]["homepage"]["domains"] == ["DM", "AE"]
    assert {"ZEAL_SDTM_ALL", "ZEAL_SDTM_FINDINGS"} <= set(snap["runs"])
    assert all(v["state"] == "ok" for v in snap["runs"]["ZEAL_SDTM_ALL"]["nodes"].values())


def test_cli_pipelines_and_quickstart(tmp_path, capsys, monkeypatch):
    for pipe in ("sdtm_cm", "sdtm_qs", "sdtm_findings", "sdtm_all"):
        assert pipe in cli.PIPELINES
        assert cli.main(["run", pipe]) == 0
        assert json.loads(capsys.readouterr().out)["ok"] is True
    assert cli.main(["compile", "sdtm_all", "--output", str(tmp_path / "all.py")]) == 0
    code = (tmp_path / "all.py").read_text(encoding="utf-8")
    assert all(f"sdtm.{d.lower()}_from_raw(" in code for d in ALL_SDTM)

    out = tmp_path / "qs"
    assert cli.main(["quickstart", "--output", str(out), "--subjects", "12", "--seed", "7", "--no-serve"]) == 0
    printed = capsys.readouterr().out
    assert "[6/6]" in printed
    summary = json.loads(printed[printed.index("\n{") + 1:])
    assert summary["ok"] is True
    assert summary["pipelines"] == {"sdtm_study": True, "sdtm_all": True, "raw_study": True, "raw_tlg": True}
    assert summary["tlg"]["tables"]["t_ae"] > 2 and (out / "tlg" / "t_demog.txt").is_file()
    assert summary["conformance"]["errors"] == 0 and (out / "conformance.txt").is_file()
    assert summary["adam"]["datasets"]["ADSL"] == 11 and (out / "adam" / "adae.csv").is_file()
    assert sorted(p.name for p in (out / "sdtm").glob("*.csv")) == sorted(f"{d.lower()}.csv" for d in ALL_SDTM)
    assert len(list((out / "raw_edc").glob("raw_*.csv"))) == 21
    assert (out / "zeal_sdtm_offline.html").is_file()
    for f in ("pipeline.py", "pipeline.R", "pipeline.sas"):
        assert (out / f).is_file()
    monkeypatch.chdir(out)
    monkeypatch.setenv("ZEAL_OUT_DIR", "check")
    exec(compile((out / "pipeline.py").read_text(encoding="utf-8"), "pipeline.py", "exec"), {"__name__": "__main__"})
    assert Table.from_csv(out / "check" / "adsl.csv").nrows == 11
    assert Table.from_csv(out / "check" / "t_ae.csv").equals(Table.from_csv(out / "tlg" / "t_ae.csv"))

    csv_in = ingest.ingest_sdtm("csv", data_dir=out / "sdtm")
    assert set(csv_in) == set(ALL_SDTM)
