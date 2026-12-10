# SPDX-License-Identifier: MIT
"""Lumen study-story exports: reading, ADaM conversion, contracts/rules, QC comparisons, CLI and app."""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from diff_workbench import api
from diff_workbench.bundles import input_kind, load_bundle
from diff_workbench.cli import main
from diff_workbench.fixtures import LUMEN_QC_TOLERANCES, generate_lumen_qc_candidate
from diff_workbench.ingest import read_dataset
from diff_workbench.lumen import (
    LUMEN_DATASETS,
    LUMEN_KEYS,
    LumenError,
    arm_code,
    data_fingerprint,
    is_lumen_story,
    lumen_schemas,
    parse_lumen_story_html,
    read_lumen_story,
    story_json_text,
    story_to_adam,
    write_lumen_story,
)
from diff_workbench.resources import LUMEN_RULES_DIR, LUMEN_STUDIES_DIR
from diff_workbench.studies import StudyLibrary

STORIES = sorted(LUMEN_STUDIES_DIR.glob("*.html"))
ONCOLOGY = LUMEN_STUDIES_DIR / "oncology.html"
AREAS = {"cardiology", "immunology", "infectious_disease", "metabolic", "neurology", "oncology",
         "simulated-1500-patients"}


@pytest.fixture(scope="module")
def story():
    return read_lumen_story(ONCOLOGY)


@pytest.fixture(scope="module")
def tables(story):
    return story.to_adam()


@pytest.fixture(scope="module")
def qc(story, tmp_path_factory):
    """The oncology story vs a written copy with the injected QC differences."""
    cand, expected = generate_lumen_qc_candidate(story.data)
    path = write_lumen_story(story, cand, tmp_path_factory.mktemp("lumen") / "candidate.html")
    tols = {f"{ds}.{col}": t for ds, cols in LUMEN_QC_TOLERANCES.items() for col, t in cols.items()}
    result = api.compare(ONCOLOGY, path, tolerances=tols)
    return path, expected, result


# ---------------------------------------------------------------------------
# The bundled demo studies
# ---------------------------------------------------------------------------


def test_the_seven_bundled_story_exports_are_present_and_recognised():
    assert {p.stem for p in STORIES} == AREAS
    assert not list(LUMEN_STUDIES_DIR.parent.rglob("._*")), "macOS AppleDouble files must not be bundled"
    for path in STORIES:
        assert is_lumen_story(path) and input_kind(path) == "lumen"
        assert path.stat().st_size < 2 * 1024**2


def test_every_story_embeds_the_same_study_data_only_the_setup_differs():
    """Finding documented in the README: the exports differ only in meta.setup."""
    stories = [read_lumen_story(p) for p in STORIES]
    assert len({data_fingerprint(s) for s in stories}) == 1
    assert len({data_fingerprint(s, include_setup=True) for s in stories}) == len(stories)
    areas = {p.stem: s.area for p, s in zip(STORIES, stories)}
    assert areas["cardiology"] == "cardiology" and areas["simulated-1500-patients"] == "oncology"
    sim = next(s for p, s in zip(STORIES, stories) if p.stem == "simulated-1500-patients")
    assert sim.meta["setup"] == {"area": "oncology", "source": "simulated", "patients": "1500"}
    assert {s.n_subjects for s in stories} == {400}  # the 1500 patients are simulated in the browser only
    assert {s.study_id for s in stories} == {"AB12345"}
    assert all(s.profiles and "profiles" in s.profiles for s in stories)


def test_writer_reproduces_the_embedded_json_byte_for_byte(story, tmp_path):
    raw = re.search(r'id="lumen-story-data">(.*?)</script>', story.html, re.S).group(1)
    assert story_json_text(story.data) == raw
    out = write_lumen_story(ONCOLOGY, story.data, tmp_path / "copy.html")
    assert out.read_bytes() == ONCOLOGY.read_bytes()


# ---------------------------------------------------------------------------
# ADaM conversion, checked against the raw story data
# ---------------------------------------------------------------------------


def test_conversion_produces_the_eight_adam_datasets(tables, story):
    assert list(tables) == list(LUMEN_DATASETS)
    d = story.data
    assert len(tables["ADSL"]) == 400
    assert len(tables["ADAE"]) == len(d["ae"]["subj"])
    assert len(tables["ADTTE"]) == 400 * len(d["tte"])
    assert len(tables["ADRS"]) == 400 * len(d["rsp"])
    by_domain = {"Lab": "ADLB", "Vital sign": "ADVS", "ECG": "ADEG"}
    for domain, ds in by_domain.items():
        assert len(tables[ds]) == sum(len(m["subj"]) for m in d["meas"] if m["domain"] == domain)
    assert len(tables["ADQS"]) == sum(len(q["subj"]) for q in d["qs"])
    for name, table in tables.items():
        assert table.columns[:2] == ["STUDYID", "USUBJID"]
        assert table.metadata["source_format"] == "lumen-story"
        keys = LUMEN_KEYS[name]
        keys = (keys,) if isinstance(keys, str) else keys
        seen = {tuple(r[k] for k in keys) for r in table.rows}
        assert len(seen) == len(table), f"{name}: natural key {keys} is not unique"


def test_adsl_arms_flags_and_categories(tables, story):
    subjects = story.data["subjects"]
    arms = story.data["arms"]
    assert arm_code("A: Drug X", 0) == "ARM A" and arm_code("Placebo", 1) == "ARM 2"
    for i, row in enumerate(tables["ADSL"].rows):
        assert row["USUBJID"] == subjects["id"][i]
        assert row["ARM"] == arms[subjects["arm"][i]] and row["ARMCD"] == "ARM " + row["ARM"][0]
        assert row["ACTARM"] == arms[subjects["actarm"][i]]
        assert row["SAFFL"] == ("Y" if subjects["saf"][i] else "N")
        for name, var in subjects["vars"].items():
            raw = var["values"][i]
            want = raw if var["type"] == "num" or raw is None else var["levels"][raw]
            assert row[name] == want
    assert sum(r["DCSREAS"] is None for r in tables["ADSL"].rows) == 123


def test_tte_response_and_adverse_events(tables, story):
    d = story.data
    os_rows = [r for r in tables["ADTTE"].rows if r["PARAMCD"] == "OS"]
    assert [r["CNSR"] for r in os_rows] == [1 - e for e in d["tte"][0]["event"]]
    assert {r["AVALU"] for r in os_rows} == {"DAYS"}
    best = [r for r in tables["ADRS"].rows if r["PARAMCD"] == "BESRSPI"]
    cats = d["rsp"][0]["cats"]
    assert [r["AVALC"] for r in best] == [cats[v] for v in d["rsp"][0]["values"]]
    assert all((r["RSPFL"] == "Y") == (r["AVALC"] in ("CR", "PR")) for r in best)
    ae = tables["ADAE"].rows
    assert all(r["AESEQ"] >= 1 for r in ae)
    assert sum(r["AEACN"] == "DRUG WITHDRAWN" for r in ae) == sum(d["ae"]["withdrawn"])
    assert [r["AETOXGR"] for r in ae] == [str(g) for g in d["ae"]["grade"]]
    first_subject = [r for r in ae if r["USUBJID"] == ae[0]["USUBJID"]]
    assert [r["AESEQ"] for r in first_subject] == list(range(1, len(first_subject) + 1))


def test_bds_baseline_change_and_reference_ranges(tables, story):
    alt = next(m for m in story.data["meas"] if m["code"] == "ALT")
    rows = [r for r in tables["ADLB"].rows if r["PARAMCD"] == "ALT"]
    base_by_subject = {alt["subj"][i]: alt["aval"][i] for i in range(len(alt["subj"])) if alt["visit"][i] == alt["base"]}
    ids = story.data["subjects"]["id"]
    for i, row in enumerate(rows):
        assert row["AVAL"] == alt["aval"][i] and row["CHG"] == alt["chg"][i]
        assert row["AVISIT"] == alt["visits"][alt["visit"][i]]
        assert row["BASE"] == base_by_subject.get(alt["subj"][i])
        assert row["USUBJID"] == ids[alt["subj"][i]]
        assert (row["ABLFL"] == "Y") == (row["AVISIT"] == "BASELINE")
        assert row["ANRIND"] == {-1: "LOW", 0: "NORMAL", 1: "HIGH"}[alt["nr"][i]]
        assert (row["ANRLO"], row["ANRHI"]) == (alt["lo"], alt["hi"])
    assert {r["AVISITN"] for r in rows} == {-1, 0, 1, 2, 3, 4, 5}
    weight = [r for r in tables["ADVS"].rows if r["PARAMCD"] == "WEIGHT"]
    assert weight and all(r["ANRIND"] is None for r in weight)  # the story has no range for WEIGHT
    qs = tables["ADQS"].rows
    assert all(r["ABLFL"] is None for r in qs) and "ANRIND" not in tables["ADQS"].columns
    assert all(abs(r["BASE"] - (r["AVAL"] - r["CHG"])) < 1e-9 for r in qs)


def test_story_contracts_and_lumen_rule_pack_pass_on_every_bundled_story():
    # All eight datasets of one story; the subject-level datasets of every story (the embedded data is
    # identical anyway - see the fingerprint test - so this keeps the suite fast).
    for path in STORIES:
        full = path == ONCOLOGY
        res = api.validate(path, dataset=None if full else "ADSL")
        contract = res.payload["baseline_contract"]
        assert res.verdict == "PASS" and contract["issues"] == [], (path.name, contract["issues"][:3])
        if full:
            assert sorted(contract["checked_datasets"]) == sorted(LUMEN_DATASETS)
    schemas = lumen_schemas(story_to_adam(read_lumen_story(ONCOLOGY), datasets=["ADSL", "ADAE"]))
    dtypes = {c.name: c.dtype for c in schemas["ADAE"].columns}
    assert dtypes["AESEQ"] == "integer" and dtypes["AEDECOD"] == "text"
    assert schemas["ADSL"].unique_key and schemas["ADSL"].key_column == "USUBJID"


def test_rule_pack_catches_a_broken_derivation(story, tmp_path):
    broken = copy.deepcopy(story.data)
    eos = broken["subjects"]["vars"]["EOSSTT"]
    reasons = broken["subjects"]["vars"]["DCSREAS"]["values"]
    i = next(i for i, r in enumerate(reasons) if r is not None)  # a discontinued subject ...
    eos["values"][i] = eos["levels"].index("COMPLETED")  # ... now "completed" but still with a reason
    path = write_lumen_story(story, broken, tmp_path / "broken.html")
    res = api.validate(path, dataset="ADSL")
    failing = [x for x in res.payload["baseline_contract"]["issues"] if "LUMEN-ADSL-DCSREAS" in json.dumps(x)]
    assert res.verdict == "FAIL" and len(failing) == 1
    assert api.validate(path, dataset="ADSL", default_rules=False).verdict == "PASS"


def test_malformed_stories_are_rejected_with_clear_errors(story, tmp_path):
    with pytest.raises(LumenError, match="not a Lumen story"):
        parse_lumen_story_html("<html><body>hello</body></html>")
    bad_json = ONCOLOGY.read_text(encoding="utf-8").replace('id="lumen-story-data">{', 'id="lumen-story-data">{,', 1)
    with pytest.raises(LumenError, match="not valid JSON"):
        parse_lumen_story_html(bad_json)
    short = copy.deepcopy(story.data)
    short["subjects"]["arm"].pop()
    with pytest.raises(LumenError, match="subjects.arm has 399 values"):
        write_lumen_story(story, short, tmp_path / "x.html")
    dup = copy.deepcopy(story.data)
    dup["subjects"]["id"][1] = dup["subjects"]["id"][0]
    with pytest.raises(LumenError, match="duplicate"):
        write_lumen_story(story, dup, tmp_path / "x.html")
    bad_level = copy.deepcopy(story.data)
    bad_level["subjects"]["vars"]["SEX"]["values"][0] = 99
    with pytest.raises(LumenError, match="outside levels"):
        story_to_adam(bad_level, datasets=["ADSL"])
    plain = tmp_path / "page.html"
    plain.write_text("<html></html>", encoding="utf-8")
    assert not is_lumen_story(plain) and input_kind(plain) == "file"
    assert not is_lumen_story(tmp_path / "missing.html")


# ---------------------------------------------------------------------------
# Comparisons: identical stories PASS, the QC copy shows exactly the injected differences
# ---------------------------------------------------------------------------


def test_story_vs_itself_and_vs_other_area_exports_pass():
    assert api.compare(ONCOLOGY, ONCOLOGY, dataset="ADSL").verdict == "PASS"
    res = api.compare(ONCOLOGY, LUMEN_STUDIES_DIR / "metabolic.html")
    assert res.verdict == "PASS"
    summary = res.payload["summary"]
    assert summary["dataset_count"] == 8 and summary["total_cell_diffs"] == 0
    assert summary["total_added_rows"] == summary["total_removed_rows"] == 0
    assert res.payload["metadata"]["baseline_kind"] == "lumen"


def _keys_of(row_or_cell, key_cols):
    return tuple(str(row_or_cell["key_values"][k]) for k in key_cols)


def test_qc_copy_shows_exactly_the_injected_differences(qc):
    _, expected, res = qc
    assert res.verdict == "FAIL"
    datasets = res.payload["datasets"]
    for ds, entry in datasets.items():
        diff = entry["diff"]
        key_cols = diff["key_columns"]
        want = expected.get(ds, {"cells": set(), "removed": [], "rules": set()})
        cells = {(_keys_of(c, key_cols), c["column"]) for c in diff["cell_diffs"]}
        assert cells == {(tuple(str(x) for x in k), col) for k, col in want["cells"]}, ds
        removed = [_keys_of(r, key_cols) for r in diff["row_diffs"] if r["status"] == "removed"]
        assert removed == [tuple(str(x) for x in k) for k in want["removed"]], ds
        assert not [r for r in diff["row_diffs"] if r["status"] == "added"], ds
        failed = {f["rule_id"] for f in (entry.get("rules") or {}).get("findings", []) if f["status"] == "fail"
                  and f["side"] == "candidate"}
        assert not [f for f in (entry.get("rules") or {}).get("findings", []) if f["status"] == "fail"
                    and f["side"] == "baseline"], ds
        assert failed == want["rules"], ds
    noise = expected["noise"]
    adlb = datasets["ADLB"]["diff"]
    assert adlb["by_variable"]["BASE"]["diff_count"] == 0
    assert adlb["values_within_tolerance"] >= noise["records"]  # CRP noise is equal within rel 1e-6


def test_qc_noise_is_flagged_without_the_tolerance(qc):
    path, expected, _ = qc
    strict = api.compare(ONCOLOGY, path, dataset="ADLB", where='PARAMCD == "CRP"', default_rules=False)
    by_var = strict.payload["datasets"]["ADLB"]["diff"]["by_variable"]
    assert by_var["AVAL"]["diff_count"] == expected["noise"]["records"]
    assert by_var["BASE"]["diff_count"] > 0


def test_drift_between_story_and_qc_copy_flags_lost_records(qc):
    path, _, _ = qc
    res = api.drift([ONCOLOGY, path], datasets=["ADAE", "ADVS", "ADSL"])
    alerts = {(a["id"], a["dataset"]) for a in res.payload["drift"]["alerts"]}
    assert alerts == {("ROWS-SHRINK", "ADAE"), ("ROWS-SHRINK", "ADVS")}
    assert res.payload["drift"]["cuts"][0] == "oncology"


# ---------------------------------------------------------------------------
# CLI, bundles and the study library
# ---------------------------------------------------------------------------


def test_cli_lumen_info_reports_identical_data(capsys):
    assert main(["lumen", "info", *map(str, STORIES[:3]), "--json", "-"]) == 0
    out = capsys.readouterr()
    payload = json.loads(out.out)
    assert len(payload["stories"]) == 3 and len(payload["identical_groups"]) == 1
    assert "All stories embed the same study data" in out.err


@pytest.mark.parametrize("fmt", ["csv", "json", "xpt"])
def test_cli_lumen_export_writes_readable_adam_files(tmp_path, fmt, capsys):
    out = tmp_path / fmt
    assert main(["lumen", "export", str(ONCOLOGY), "--out", str(out), "--format", fmt, "--datasets", "ADSL,ADTTE"]) == 0
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["datasets"] == ["ADSL", "ADTTE"] and manifest["keys"]["ADTTE"] == ["USUBJID", "PARAMCD"]
    adtte = read_dataset(out / f"adtte.{fmt}")
    assert len(adtte) == 1600 and {"PARAMCD", "AVAL", "CNSR"} <= set(adtte.columns)
    # The exported folder is a regular ADaM folder: it compares clean against the story itself.
    assert main(["parity", str(ONCOLOGY), str(out), "--datasets", "ADSL,ADTTE", "--no-contract",
                 "--no-default-rules"]) == 0


def test_cli_validate_diff_and_parity_on_stories(tmp_path, capsys):
    assert main(["validate", str(ONCOLOGY), "--dataset", "ADSL,ADLB", "--json", str(tmp_path / "v.json"),
                 "--html", str(tmp_path / "v.html"), "--md", str(tmp_path / "v.md")]) == 0
    assert json.loads((tmp_path / "v.json").read_text())["verdict"] == "PASS"
    assert "lumen-story" not in (tmp_path / "v.html").read_text()[:200] and (tmp_path / "v.md").is_file()
    capsys.readouterr()
    assert main(["diff", str(ONCOLOGY), str(ONCOLOGY)]) == 2
    assert "choose one with --dataset" in capsys.readouterr().err
    assert main(["diff", str(ONCOLOGY), str(LUMEN_STUDIES_DIR / "neurology.html"), "--dataset", "adae",
                 "--json", "-"]) == 0
    out = capsys.readouterr()
    payload = json.loads(out.out)
    assert payload["datasets"]["ADAE"]["diff"]["key_columns"] == ["USUBJID", "AESEQ"]
    assert "Parity compare [ADAE]" in out.err
    assert main(["parity", str(ONCOLOGY), str(tmp_path)]) == 2  # an empty folder has no datasets


def test_bundle_loader_handles_folders_stories_and_files(tmp_path):
    b = load_bundle(ONCOLOGY, datasets=["adsl"])
    assert b.kind == "lumen" and list(b.datasets) == ["ADSL"] and b.key_map == {"ADSL": "USUBJID"}
    assert b.contract == {"ADSL": []} and b.check_defaults is False and b.story is not None
    from diff_workbench.ingest import IngestError

    with pytest.raises(IngestError, match="not found"):
        b.only("ADXX")
    with pytest.raises(IngestError, match="Not found"):
        load_bundle(tmp_path / "nope")


def test_bundled_lumen_studies_in_the_library(tmp_path):
    lib = StudyLibrary(tmp_path / "cache")
    studies = {s.id: s for s in lib.studies()[0]}
    lumen = {k for k in studies if k.startswith("LUMEN-")}
    assert lumen == {"LUMEN-ONCOLOGY-QC"} | {f"LUMEN-{a.upper()}" for a in AREAS - {"oncology"}}
    qc_study = studies["LUMEN-ONCOLOGY-QC"]
    assert Path(qc_study.candidate).is_file() and is_lumen_story(qc_study.candidate)
    assert qc_study.key_map["ADAE"] == ["USUBJID", "AESEQ"] and qc_study.rules == [str(LUMEN_RULES_DIR)]
    assert qc_study.tolerances == {"ADLB": {"AVAL": {"rel_tol": 1e-6}, "BASE": {"rel_tol": 1e-6}}}
    res = api.run_study("LUMEN-NEUROLOGY", cache_dir=tmp_path / "cache", settings={"rel_tol_percent": 0},
                        dataset="ADTTE")
    assert res.verdict == "PASS" and list(res.payload["datasets"]) == ["ADTTE"]
    assert res.payload["datasets"]["ADTTE"]["diff"]["key_columns"] == ["USUBJID", "PARAMCD"]
