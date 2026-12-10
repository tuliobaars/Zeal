# SPDX-License-Identifier: MIT
"""Tests for the synthetic ADaM domain catalog: ADEX and ADLB plus 15 more prepared domains."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from diff_workbench.cli import main
from diff_workbench.contract import validate_adam, validate_table
from diff_workbench.diff_engine import diff_tables
from diff_workbench.domains import (
    COLUMNS,
    DOMAIN_TOLERANCES,
    DOMAINS,
    EXTRA_DOMAINS,
    HOME_DOMAINS,
    PREPARED_DOMAINS,
    build_domain_scenario,
    build_spec,
    generate_domain,
    generate_study_scenario,
    get_domain,
    resolve_domains,
    rule_pack_paths,
)
from diff_workbench.fixtures import generate_synthetic_adsl
from diff_workbench.ingest import read_dataset, write_dataset_csv
from diff_workbench.parity import infer_default_key, run_parity_check
from diff_workbench.preprocess import preprocess_bundle
from diff_workbench.rules import evaluate_rules, load_rule_packs
from diff_workbench.specs import DATA_DIR, analysis_key, available_adam_specs, load_adam_spec_raw, schema_from_adam_spec

REPO = Path(__file__).resolve().parent.parent
RULES = load_rule_packs(REPO / "fixtures" / "rules")


@pytest.fixture(scope="module")
def adsl():
    return generate_synthetic_adsl(n_subjects=24)


@pytest.fixture(scope="module")
def scenarios(adsl):
    return {name: build_domain_scenario(name, adsl) for name in PREPARED_DOMAINS}


def test_catalog_shape():
    assert HOME_DOMAINS == ("ADSL", "ADAE")
    assert {"ADEX", "ADLB"} <= set(PREPARED_DOMAINS)
    assert len(EXTRA_DOMAINS) == 15
    assert set(PREPARED_DOMAINS) == {"ADEX", "ADLB", *EXTRA_DOMAINS}
    assert set(DOMAINS) == {*HOME_DOMAINS, *PREPARED_DOMAINS}
    assert resolve_domains("all") == list(PREPARED_DOMAINS)
    assert resolve_domains("adlb, ADVS,ADLB") == ["ADLB", "ADVS"]
    assert resolve_domains("") == [] and resolve_domains(None) == []
    with pytest.raises(KeyError, match="Unknown domain"):
        resolve_domains("ADXX")
    for name in DOMAINS:
        for pack in get_domain(name).rule_packs:
            assert (REPO / "fixtures" / "rules" / pack).is_file(), pack
    assert all(p.is_file() for p in rule_pack_paths(list(DOMAINS)))


@pytest.mark.parametrize("name", sorted(COLUMNS))
def test_bundled_spec_matches_generator_definition(name, adsl):
    assert json.loads((DATA_DIR / f"{name.lower()}.json").read_text(encoding="utf-8")) == build_spec(name)
    assert name in available_adam_specs()
    table = generate_domain(name, adsl)
    spec_vars = [v["name"] for v in load_adam_spec_raw(name)["variables"]]
    assert table.columns == spec_vars and len(spec_vars) >= 40
    assert analysis_key(name) == get_domain(name).key_columns
    assert all(table.labels[c] for c in table.columns)


@pytest.mark.parametrize("name", PREPARED_DOMAINS)
class TestPreparedDomain:
    def test_generator_is_deterministic_with_unique_key(self, name, adsl):
        a = generate_domain(name, adsl, seed=3)
        b = generate_domain(name, adsl, seed=3)
        assert a.rows == b.rows and len(a) > 0
        if name not in ("ADCM", "ADMH", "ADDV", "ADPR", "ADHO", "ADCE"):
            assert generate_domain(name, adsl, seed=4).rows != a.rows
        key = get_domain(name).key_columns
        res = diff_tables(a, b, key_columns=key, include_profiles=False)
        assert res.verdict == "PASS" and res.duplicate_keys_baseline == [] and res.matched_rows == len(a)
        subjects = {r["USUBJID"] for r in adsl.rows}
        assert {r["USUBJID"] for r in a.rows} <= subjects

    def test_contract_types_and_app_defaults(self, name, adsl):
        table = generate_domain(name, adsl)
        single = validate_table(table, schema_from_adam_spec(name))
        assert single.verdict == "PASS", [i.message for i in single.issues]
        bundle = validate_adam({"ADSL": adsl, name: table}, require_all=False)
        assert bundle.errors == []
        assert name in bundle.checked_datasets
        assert [i for i in bundle.issues if i.rule != "optional_datasets_missing"] == []

    def test_scenario_tolerances_absorb_exactly_the_noise(self, name, scenarios):
        scn = scenarios[name]
        assert scn.mutations and scn.key_columns == get_domain(name).key_columns
        assert scn.tolerances == DOMAIN_TOLERANCES[name]
        res = diff_tables(scn.baseline, scn.candidate, key_columns=scn.key_columns, tolerances=scn.tolerances,
                          include_profiles=False)
        assert {(c.key, c.column) for c in res.cell_diffs} == scn.expected_cells
        assert res.added_keys == scn.expected_added
        assert res.removed_keys == scn.expected_removed
        assert res.duplicate_keys_candidate == []
        assert res.verdict == "FAIL" and scn.expected_cells and (scn.expected_added or scn.expected_removed)
        assert res.unused_tolerance_columns == []

        raw = diff_tables(scn.baseline, scn.candidate, key_columns=scn.key_columns, include_profiles=False)
        noisy = any(m.startswith("N") for m in scn.mutations)
        assert (raw.total_cell_diffs > res.total_cell_diffs) == noisy
        assert res.values_within_tolerance > 0 if noisy else True

    def test_rule_packs_pass_baseline_and_catch_the_derivation_error(self, name, scenarios):
        scn = scenarios[name]
        assert scn.expected_rule_failures
        base = evaluate_rules(RULES, {name: scn.baseline})
        assert base.violations == [], [f.message for f in base.violations]
        cand = evaluate_rules(RULES, {name: scn.candidate})
        assert {f.rule_id for f in cand.violations} == scn.expected_rule_failures
        assert any(f.status == "pass" for f in base.findings if f.dataset == name)

    def test_csv_round_trip_parity_matches_oracle(self, name, scenarios, tmp_path: Path):
        scn = scenarios[name]
        b = read_dataset(write_dataset_csv(scn.baseline, tmp_path / "b" / f"{name.lower()}.csv"))
        c = read_dataset(write_dataset_csv(scn.candidate, tmp_path / "c" / f"{name.lower()}.csv"))
        assert infer_default_key(b, c) == (scn.key_columns if len(scn.key_columns) > 1 else scn.key_columns[0])
        res = run_parity_check(b, c, key_columns=scn.key_columns, tolerances=scn.tolerances, rules=RULES)
        assert {(x.key, x.column) for x in res.diff.cell_diffs} == scn.expected_cells
        assert res.diff.added_keys == scn.expected_added and res.diff.removed_keys == scn.expected_removed
        assert {f.rule_id for f in res.rules.violations if f.side == "candidate"} == scn.expected_rule_failures
        assert not [f for f in res.rules.violations if f.side == "baseline"]


@pytest.mark.parametrize("n_subjects, seed", [(6, 1), (9, 77), (40, 20260501)])
def test_scenarios_hold_for_other_cohorts(n_subjects, seed):
    adsl = generate_synthetic_adsl(n_subjects=n_subjects, seed=seed)
    for name in PREPARED_DOMAINS:
        scn = build_domain_scenario(name, adsl, seed=seed)
        res = diff_tables(scn.baseline, scn.candidate, key_columns=scn.key_columns, tolerances=scn.tolerances,
                          include_profiles=False)
        assert {(c.key, c.column) for c in res.cell_diffs} == scn.expected_cells, name
        assert (res.added_keys, res.removed_keys) == (scn.expected_added, scn.expected_removed), name
        assert evaluate_rules(RULES, {name: scn.baseline}).violations == [], name
        assert {f.rule_id for f in evaluate_rules(RULES, {name: scn.candidate}).violations} == \
            scn.expected_rule_failures, name


def test_cross_domain_consistency(adsl):
    adrs = generate_domain("ADRS", adsl)
    adtte = generate_domain("ADTTE", adsl)
    first_pd = {}
    for r in sorted(adrs.rows, key=lambda r: r["ADT"]):
        if r["PARAMCD"] == "OVRINV" and r["AVALC"] == "PD":
            first_pd.setdefault(r["USUBJID"], r["ADT"])
    for r in adtte.rows:
        if r["PARAMCD"] == "PFS" and r["EVNTDESC"] == "DISEASE PROGRESSION":
            assert r["ADT"] == first_pd[r["USUBJID"]]
    adpc = generate_domain("ADPC", adsl)
    adpp = generate_domain("ADPP", adsl)
    for r in adpp.rows:
        if r["PARAMCD"] == "CMAX":
            profile = [x["AVAL"] or 0.0 for x in adpc.rows if x["USUBJID"] == r["USUBJID"] and x["AVISIT"] == r["AVISIT"]]
            assert r["AVAL"] == max(profile)
    advs = generate_domain("ADVS", adsl)
    weights = {r["USUBJID"]: r["WEIGHTBL"] for r in adsl.rows}
    for r in advs.rows:
        if r["PARAMCD"] == "WEIGHT" and r["ABLFL"] == "Y":
            assert abs(r["AVAL"] - weights[r["USUBJID"]]) < 5


def test_study_scenario_and_preprocessing_bundle():
    base, cand, scns = generate_study_scenario(list(PREPARED_DOMAINS), n_subjects=12)
    assert set(base) == set(cand) == set(DOMAINS) and set(scns) == set(PREPARED_DOMAINS)
    report = validate_adam(cand, require_all=False)
    orphans = report.orphan_subjects
    assert set(orphans) <= {"ADAE"}  # only the v1 ADAE scenario keeps a subject that left ADSL
    bundle = preprocess_bundle(base)
    assert {"ADQS", "ADAETTE", "ADVS", "ADCM", "ADLBPCA"} <= set(bundle["datasets"])
    assert len(bundle["datasets"]["ADQS"]) > 0  # post-baseline FKSI visits survive ADQS preprocessing
    assert all(r["is_event"] for r in bundle["datasets"]["ADAETTE"].rows if r["PARAMCD"] == "AETOT1")


def test_cli_parity_on_all_domains_uses_spec_keys_by_default(tmp_path: Path):
    assert main(["demo", "--out-dir", str(tmp_path), "--subjects", "12", "--domains", "all", "--data-only"]) == 0
    out = tmp_path / "parity.json"
    rc = main(["parity", str(tmp_path / "baseline"), str(tmp_path / "candidate"), "--no-contract",
               "--col-tol", "ADTTE.AVAL:rel=1e-4", "--json", str(out)])
    assert rc == 1
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert len(payload["datasets"]) == len(DOMAINS)
    for name in PREPARED_DOMAINS:
        diff = payload["datasets"][name]["diff"]
        assert diff["key_columns"] == list(get_domain(name).key_columns), name
        assert diff["rows"]["duplicate_keys_baseline"] == [], name
    adtte = payload["datasets"]["ADTTE"]["diff"]
    assert adtte["tolerances"]["columns"] == {"AVAL": {"abs_tol": 1e-9, "rel_tol": 1e-4}}
    assert payload["datasets"]["ADEX"]["diff"]["tolerances"]["columns"] == {}  # ADTTE-only qualifier
