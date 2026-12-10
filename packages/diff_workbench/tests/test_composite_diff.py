# SPDX-License-Identifier: MIT
"""Composite-key alignment, per-column numeric tolerances, within-tolerance counters and ADLB BDS fixtures."""
from __future__ import annotations

import json
import math
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from diff_workbench.cli import _parse_col_tols, _parse_key_map, _parse_key_spec, main
from diff_workbench.contract import validate_adam, validate_table
from diff_workbench.diff_engine import (
    BDS_KEY_COLUMNS,
    DiffEngineError,
    _values_equal,
    diff_tables,
    format_composite_key,
    normalize_key_columns,
    resolve_tolerances,
)
from diff_workbench.fixtures import (
    ADLB_QC_TOLERANCES,
    ALT_UNIT_ROUND_TRIP,
    generate_adlb_diff_scenario,
    generate_synthetic_adlb,
    generate_synthetic_adsl,
)
from diff_workbench.ingest import read_dataset, write_dataset_csv
from diff_workbench.models import ColumnTolerance, DatasetTable
from diff_workbench.parity import (
    format_diff_report,
    infer_default_key,
    run_bundle_parity,
    run_parity_check,
)
from diff_workbench.report import build_report_payload, render_html, render_markdown
from diff_workbench.specs import schema_from_adam_spec

BDS = ("USUBJID", "PARAMCD", "AVISIT")
COLS = ["USUBJID", "PARAMCD", "AVISIT", "AVAL", "ANRIND"]


def _bds(rows, name="ADLB"):
    return DatasetTable(name=name, columns=list(COLS), rows=[dict(zip(COLS, r)) for r in rows])


@pytest.fixture(scope="module")
def adsl():
    return generate_synthetic_adsl(n_subjects=12)


@pytest.fixture(scope="module")
def adlb_pair(adsl):
    return generate_adlb_diff_scenario(adsl)


def _treated(adsl):
    return [r["USUBJID"] for r in adsl.rows if r.get("TRTSDT")]


# ---------------------------------------------------------------------------
# Composite-key alignment
# ---------------------------------------------------------------------------


class TestCompositeKeyAlignment:
    def test_bds_alignment_added_removed_changed(self):
        base = _bds([
            ("S1", "ALT", "BASELINE", 30.0, "NORMAL"),
            ("S1", "ALT", "WEEK 4", 35.0, "NORMAL"),
            ("S1", "CRP", "WEEK 4", 2.0, "NORMAL"),
            ("S2", "ALT", "WEEK 4", 40.0, "NORMAL"),
        ])
        cand = _bds([
            ("S1", "ALT", "BASELINE", 30.0, "NORMAL"),
            ("S1", "ALT", "WEEK 4", 60.0, "HIGH"),
            ("S1", "CRP", "WEEK 4", 2.0, "NORMAL"),
            ("S2", "ALT", "WEEK 8", 41.0, "NORMAL"),
        ])
        res = diff_tables(base, cand, key_column=BDS)
        assert res.verdict == "FAIL"
        assert res.key_column == "USUBJID|PARAMCD|AVISIT"
        assert res.key_columns == ["USUBJID", "PARAMCD", "AVISIT"]
        assert res.is_composite_key
        assert res.matched_rows == 3
        assert res.unchanged_rows == 2
        assert res.changed_rows == 1
        assert res.removed_keys == ["S2|ALT|WEEK 4"]
        assert res.added_keys == ["S2|ALT|WEEK 8"]
        assert {c.column for c in res.cell_diffs} == {"AVAL", "ANRIND"}

        cell = next(c for c in res.cell_diffs if c.column == "AVAL")
        assert cell.key == "S1|ALT|WEEK 4"
        assert dict(cell.key_values) == {"USUBJID": "S1", "PARAMCD": "ALT", "AVISIT": "WEEK 4"}
        assert cell.numeric_delta == pytest.approx(25.0)

        by_status = {r.status: r for r in res.row_diffs}
        assert dict(by_status["added"].key_values)["AVISIT"] == "WEEK 8"
        assert dict(by_status["removed"].key_values)["AVISIT"] == "WEEK 4"

        # Composite examples expose each key component instead of one opaque key.
        ex = res.by_variable["AVAL"].examples[0]
        assert (ex["USUBJID"], ex["PARAMCD"], ex["AVISIT"]) == ("S1", "ALT", "WEEK 4")

        payload = res.to_dict()
        assert payload["key_columns"] == list(BDS)
        assert payload["cell_diffs"][0]["key_values"]["PARAMCD"] == "ALT"
        json.dumps(payload)  # serialisable

    def test_single_element_sequence_equals_string_key(self):
        base = _bds([("S1", "ALT", "W1", 1.0, "NORMAL"), ("S2", "ALT", "W1", 2.0, "NORMAL")])
        cand = _bds([("S1", "ALT", "W1", 1.5, "NORMAL"), ("S3", "ALT", "W1", 2.0, "NORMAL")])
        as_str = diff_tables(base, cand, key_column="USUBJID").to_dict()
        as_list = diff_tables(base, cand, key_column=["USUBJID"]).to_dict()
        assert as_str == as_list
        assert as_str["key_column"] == "USUBJID"
        assert as_str["key_columns"] == ["USUBJID"]

    def test_single_key_on_bds_data_reports_duplicates_composite_does_not(self, adlb_pair):
        base, _ = adlb_pair
        subjects = {r["USUBJID"] for r in base.rows}
        single = diff_tables(base, base.copy(), key_column="USUBJID", include_profiles=False)
        assert single.verdict == "FAIL"
        assert len(single.duplicate_keys_baseline) == len(subjects)

        composite = diff_tables(base, base.copy(), key_column=BDS_KEY_COLUMNS, include_profiles=False)
        assert composite.verdict == "PASS"
        assert composite.duplicate_keys_baseline == []
        assert composite.matched_rows == len(base)

    def test_duplicate_composite_keys_are_flagged(self):
        base = _bds([("S1", "ALT", "WEEK 4", 30.0, "NORMAL")])
        cand = _bds([
            ("S1", "ALT", "WEEK 4", 30.0, "NORMAL"),
            ("S1", "ALT", "WEEK 4", 31.0, "NORMAL"),  # two records in one analysis window
        ])
        res = diff_tables(base, cand, key_column=BDS)
        assert res.verdict == "FAIL"
        assert res.duplicate_keys_candidate == ["S1|ALT|WEEK 4"]
        assert res.total_cell_diffs == 0  # first occurrence kept for comparison

        check = run_parity_check(base, cand, key_column=BDS, validate_contracts=False, normalize=False)
        assert any("duplicate key(s) on USUBJID|PARAMCD|AVISIT" in n for n in check.notes)
        assert "duplicate candidate keys: S1|ALT|WEEK 4" in format_diff_report(check.diff)

    def test_partial_null_component_matches_all_null_key_is_positional(self):
        base = _bds([
            ("S1", "ALT", None, 30.0, "NORMAL"),  # unwindowed record: AVISIT missing
            (None, None, None, 1.0, "NORMAL"),
        ])
        cand = _bds([
            ("S1", "ALT", "", 31.0, "NORMAL"),  # blank string == missing
            ("S9", "ALT", "W1", 5.0, "NORMAL"),
            (None, None, None, 1.0, "NORMAL"),
        ])
        res = diff_tables(base, cand, key_column=BDS)
        assert res.matched_rows == 1
        assert res.cell_diffs[0].key == "S1|ALT|"
        assert dict(res.cell_diffs[0].key_values)["AVISIT"] is None
        # An all-null key gets a positional __NULL_ROW_<idx>__ key (v1 semantics for a
        # null single key), so rows at different positions do not align.
        assert res.removed_keys == ["__NULL_ROW_1__"]
        assert res.added_keys == ["__NULL_ROW_2__", "S9|ALT|W1"]

    def test_all_null_key_rows_align_positionally_like_v1_single_key(self):
        base = _bds([(None, None, None, 1.0, "NORMAL")])
        cand = _bds([(None, None, None, 2.0, "NORMAL")])
        composite = diff_tables(base, cand, key_column=BDS)
        single = diff_tables(base, cand, key_column="USUBJID")
        assert composite.matched_rows == single.matched_rows == 1
        assert composite.cell_diffs[0].key == single.cell_diffs[0].key == "__NULL_ROW_0__"

    def test_separator_inside_values_cannot_collide(self):
        cols = ["A", "B", "V"]
        base = DatasetTable(name="T", columns=cols, rows=[
            {"A": "x|y", "B": "z", "V": 1},
            {"A": "x", "B": "y|z", "V": 2},
            {"A": "x\\", "B": "|z", "V": 3},
        ])
        cand = base.copy()
        res = diff_tables(base, cand, key_column=["A", "B"])
        assert res.verdict == "PASS"
        assert res.matched_rows == 3
        rendered = {format_composite_key(("x|y", "z")), format_composite_key(("x", "y|z")),
                    format_composite_key(("x\\", "|z"))}
        assert len(rendered) == 3

        cand.rows[1]["V"] = 99
        res2 = diff_tables(base, cand, key_column=["A", "B"])
        assert [(dict(c.key_values)["A"], dict(c.key_values)["B"]) for c in res2.cell_diffs] == [("x", "y|z")]

    @pytest.mark.parametrize("seed", range(40))
    def test_randomized_alignment_matches_naive_tuple_reference(self, seed):
        rng = random.Random(seed)
        alphabet = ["a", "b", "|", "\\", "a|b", None, ""]

        def rand_rows(n):
            return [
                {"K1": rng.choice(alphabet), "K2": rng.choice(alphabet), "V": rng.randint(0, 3)}
                for _ in range(n)
            ]

        base = DatasetTable(name="R", columns=["K1", "K2", "V"], rows=rand_rows(rng.randint(0, 14)))
        cand = DatasetTable(name="R", columns=["K1", "K2", "V"], rows=rand_rows(rng.randint(0, 14)))
        res = diff_tables(base, cand, key_column=["K1", "K2"], include_profiles=False)

        def norm(v):
            return None if v in (None, "") else v

        def reference(tbl):
            # Naive tuple-keyed index; all-null keys are positional (v1 semantics).
            first, dups = {}, set()
            for idx, row in enumerate(tbl.rows):
                key = (norm(row["K1"]), norm(row["K2"]))
                if key == (None, None):
                    key = ("__NULL_ROW__", idx)
                if key in first:
                    dups.add(key)
                else:
                    first[key] = row
            return first, dups

        b_ref, b_dups = reference(base)
        c_ref, c_dups = reference(cand)
        matched = set(b_ref) & set(c_ref)
        assert res.matched_rows == len(matched)
        assert len(res.duplicate_keys_baseline) == len(b_dups)
        assert len(res.duplicate_keys_candidate) == len(c_dups)
        assert len(res.removed_keys) == len(set(b_ref) - set(c_ref))
        assert len(res.added_keys) == len(set(c_ref) - set(b_ref))
        expected_changed = {k for k in matched if b_ref[k]["V"] != c_ref[k]["V"]}
        got_changed = set()
        for c in (c for c in res.cell_diffs if c.column == "V"):
            if c.key.startswith("__NULL_ROW_"):
                got_changed.add(("__NULL_ROW__", int(c.key[len("__NULL_ROW_"):-2])))
            else:
                got_changed.add(tuple(norm(v) for _, v in c.key_values))
        assert got_changed == expected_changed

    def test_composite_keys_sort_component_wise_with_nulls_first(self):
        base = _bds([
            ("S1", "CRP", "W1", 1.0, "N"),
            ("S1", "ALT", "W2", 1.0, "N"),
            ("S1", "ALT", None, 1.0, "N"),
            ("S1 B", "ALT", "W1", 1.0, "N"),
        ])
        cand = _bds([])
        res = diff_tables(base, cand, key_column=BDS)
        assert res.removed_keys == ["S1|ALT|", "S1|ALT|W2", "S1|CRP|W1", "S1 B|ALT|W1"]

    @pytest.mark.parametrize(
        "key, message",
        [
            ([], "At least one key column"),
            (("USUBJID", "USUBJID"), "listed more than once"),
            (("USUBJID", ""), "Invalid key column name"),
            (("USUBJID", 3), "Invalid key column name"),
            (42, "Key must be a column name"),
        ],
    )
    def test_invalid_key_specs_raise(self, key, message):
        with pytest.raises(DiffEngineError, match=message):
            normalize_key_columns(key)

    def test_missing_composite_key_columns_are_all_named(self):
        tbl = _bds([("S1", "ALT", "W1", 1.0, "N")])
        with pytest.raises(DiffEngineError, match="Key columns 'PARAMX', 'AVISITZ' not found"):
            diff_tables(tbl, tbl.copy(), key_column=["USUBJID", "PARAMX", "AVISITZ"])
        with pytest.raises(DiffEngineError, match="Key column 'LBSEQ' not found"):
            diff_tables(tbl, tbl.copy(), key_column=["USUBJID", "LBSEQ"])


# ---------------------------------------------------------------------------
# Per-column absolute / relative tolerances
# ---------------------------------------------------------------------------


class TestNumericTolerances:
    def test_values_equal_abs_rel_semantics(self):
        # rel tolerance scales with magnitude: |1000 - 1000.005| = 0.005 <= 1e-5 * 1000.005
        assert _values_equal(1000.0, 1000.005, abs_tol=0.0, rel_tol=1e-5)[0]
        assert not _values_equal(0.001, 0.00101, abs_tol=0.0, rel_tol=1e-5)[0]
        # the larger of abs/rel wins (math.isclose semantics)
        assert _values_equal(0.001, 0.00101, abs_tol=1e-4, rel_tol=1e-5)[0]
        # boundary is inclusive
        assert _values_equal(1.0, 1.5, abs_tol=0.5)[0]
        assert not _values_equal(1.0, 1.5000001, abs_tol=0.5)[0]

    def test_within_tolerance_kind_vs_exact_equality(self):
        assert _values_equal(2.0, 2.0) == (True, "equal", 0.0)
        eq, kind, delta = _values_equal(2.0, 2.0 + 1e-12)
        assert (eq, kind) == (True, "within_tolerance") and delta == pytest.approx(0.0, abs=1e-11)
        assert _values_equal(2, 3, abs_tol=0.5) == (False, "value_changed", 1.0)

    def test_per_column_overrides_and_inheritance(self):
        base = DatasetTable(name="T", columns=["ID", "AVAL", "CHG", "PCHG", "OTHER"], rows=[
            {"ID": "1", "AVAL": 1000.0, "CHG": 0.5, "PCHG": 12.34567, "OTHER": 1.0},
            {"ID": "2", "AVAL": 10.0, "CHG": 0.0, "PCHG": 50.0, "OTHER": 2.0},
        ])
        cand = DatasetTable(name="T", columns=["ID", "AVAL", "CHG", "PCHG", "OTHER"], rows=[
            {"ID": "1", "AVAL": 1000.005, "CHG": 0.5 + 5e-10, "PCHG": 12.3457, "OTHER": 1.0 + 1e-6},
            {"ID": "2", "AVAL": 10.0005, "CHG": 0.0, "PCHG": 50.0, "OTHER": 2.0},
        ])
        res = diff_tables(
            base, cand, key_column="ID",
            tolerances={
                "AVAL": ColumnTolerance(rel_tol=1e-5),   # abs inherits default 1e-9
                "PCHG": {"abs_tol": 1e-4},
                "CHG": {"rel": 1e-3},                    # short key names accepted
            },
        )
        aval = res.by_variable["AVAL"]
        # row 1: 0.005 <= 1e-5*1000.005 -> equal; row 2: 0.0005 > 1e-5*10.0005 -> diff
        assert (aval.diff_count, aval.within_tolerance) == (1, 1)
        assert (aval.abs_tol, aval.rel_tol, aval.tolerance_source) == (1e-9, 1e-5, "column")
        assert res.by_variable["PCHG"].status == "equal"
        assert res.by_variable["PCHG"].within_tolerance == 1
        # CHG 5e-10 absorbed by the inherited default abs_tol
        assert res.by_variable["CHG"].within_tolerance == 1
        # OTHER uses the default 1e-9 and is flagged
        other = res.by_variable["OTHER"]
        assert (other.diff_count, other.tolerance_source) == (1, "default")
        assert res.column_tolerances == {
            "AVAL": {"abs_tol": 1e-9, "rel_tol": 1e-5},
            "PCHG": {"abs_tol": 1e-4, "rel_tol": 0.0},
            "CHG": {"abs_tol": 1e-9, "rel_tol": 1e-3},
        }
        assert res.values_within_tolerance == 3
        d = res.to_dict()
        assert d["tolerances"]["columns"]["PCHG"]["abs_tol"] == 1e-4
        assert d["by_variable"]["AVAL"]["tolerance"] == {"abs_tol": 1e-9, "rel_tol": 1e-5, "source": "column"}
        assert d["values_within_tolerance"] == 3

    def test_global_rel_tol_applies_to_all_numeric_columns(self):
        base = DatasetTable(name="T", columns=["ID", "A", "B"], rows=[{"ID": "1", "A": 100.0, "B": 1e6}])
        cand = DatasetTable(name="T", columns=["ID", "A", "B"], rows=[{"ID": "1", "A": 100.00001, "B": 1e6 + 0.1}])
        assert diff_tables(base, cand, key_column="ID").verdict == "FAIL"
        res = diff_tables(base, cand, key_column="ID", rel_tol=1e-6)
        assert res.verdict == "PASS"
        assert res.values_within_tolerance == 2
        assert res.to_dict()["rel_tol"] == 1e-6

    def test_numeric_strings_compared_numerically_only_on_tolerance_columns(self):
        base = DatasetTable(name="T", columns=["ID", "AVAL", "TXT", "MIX"], rows=[
            {"ID": "1", "AVAL": "24.50", "TXT": "24.50", "MIX": 24.5},
        ])
        cand = DatasetTable(name="T", columns=["ID", "AVAL", "TXT", "MIX"], rows=[
            {"ID": "1", "AVAL": "24.5000001", "TXT": "24.5", "MIX": "24.5"},
        ])
        res = diff_tables(base, cand, key_column="ID",
                          tolerances={"AVAL": {"abs_tol": 1e-6}, "MIX": {"abs_tol": 1e-6}})
        assert res.by_variable["AVAL"].status == "equal"
        assert res.by_variable["AVAL"].within_tolerance == 1
        # No tolerance override -> v1 string semantics
        assert res.by_variable["TXT"].diff_count == 1
        # A number vs. a string is a real type change even with a tolerance
        assert res.by_variable["MIX"].type_mismatches == 1

    def test_non_numeric_text_in_tolerance_column_falls_back_to_text_compare(self):
        base = DatasetTable(name="T", columns=["ID", "AVAL"], rows=[{"ID": "1", "AVAL": "<0.5"}])
        cand = DatasetTable(name="T", columns=["ID", "AVAL"], rows=[{"ID": "1", "AVAL": "<0.50"}])
        res = diff_tables(base, cand, key_column="ID", tolerances={"AVAL": 0.1})
        assert res.cell_diffs[0].kind == "value_changed"

    @pytest.mark.parametrize(
        "spec",
        [
            {"abs_tol": -1.0},
            {"rel_tol": math.nan},
            {"abs_tol": math.inf},
            {"tol": 1e-3},
            {},
            True,
            "0.1",
        ],
    )
    def test_invalid_column_tolerances_raise(self, spec):
        with pytest.raises(DiffEngineError, match="Invalid tolerance for column 'AVAL'"):
            resolve_tolerances({"AVAL": spec})

    @pytest.mark.parametrize("kwargs", [{"abs_tol": -1e-9}, {"rel_tol": -0.1}, {"abs_tol": math.nan}])
    def test_invalid_default_tolerances_raise(self, kwargs):
        tbl = DatasetTable(name="T", columns=["ID"], rows=[{"ID": "1"}])
        with pytest.raises(DiffEngineError, match="must be a finite, non-negative number"):
            diff_tables(tbl, tbl.copy(), key_column="ID", **kwargs)

    def test_column_tolerance_dataclass_validation(self):
        assert ColumnTolerance(rel_tol=1e-6).resolve(1e-9, 0.0) == (1e-9, 1e-6)
        assert ColumnTolerance(abs_tol=0.0, rel_tol=0.0).resolve(1.0, 1.0) == (0.0, 0.0)
        with pytest.raises(ValueError):
            ColumnTolerance(abs_tol=-1)

    def test_unused_tolerance_columns_are_reported(self):
        tbl = DatasetTable(name="T", columns=["ID", "AVAL"], rows=[{"ID": "1", "AVAL": 1.0}])
        res = diff_tables(tbl, tbl.copy(), key_column="ID", tolerances={"AVAl": 0.1, "AVAL": 0.1})
        assert res.verdict == "PASS"
        assert res.unused_tolerance_columns == ["AVAl"]
        assert "AVAl" not in res.column_tolerances

        check = run_parity_check(tbl, tbl.copy(), key_column="ID", tolerances={"AVAl": 0.1},
                                 validate_contracts=False)
        assert check.verdict == "WARN"
        assert any("AVAl" in n for n in check.notes)


# ---------------------------------------------------------------------------
# Synthetic ADLB BDS fixtures
# ---------------------------------------------------------------------------


class TestSyntheticAdlb:
    def test_structure_unique_key_and_derivations(self, adsl):
        adlb = generate_synthetic_adlb(adsl)
        treated = _treated(adsl)
        untreated = [r["USUBJID"] for r in adsl.rows if not r.get("TRTSDT")]
        assert untreated, "fixture should include a screened-but-untreated subject"
        assert len(adlb) == len(treated) * 3 * 7 + len(untreated) * 3

        keys = [(r["USUBJID"], r["PARAMCD"], r["AVISIT"]) for r in adlb.rows]
        assert len(keys) == len(set(keys))
        assert {r["PARAMCD"] for r in adlb.rows} == {"ALT", "CRP", "IGA"}

        for row in adlb.rows:
            assert row["ADY"] != 0  # ADaM study day: no day 0
            if row["USUBJID"] in untreated:
                assert row["AVISIT"] == "SCREENING"
                assert row["BASE"] is None and row["ADY"] is None
                continue
            assert (row["ABLFL"] == "Y") == (row["AVISIT"] == "BASELINE")
            if row["AVISITN"] > 0:
                assert row["CHG"] == row["AVAL"] - row["BASE"]
                assert row["PCHG"] == pytest.approx(row["CHG"] / row["BASE"] * 100)
                assert row["ONTRTFL"] == "Y" and row["ANL01FL"] == "Y"
            else:
                assert row["CHG"] is None and row["PCHG"] is None
            lo, hi = row["ANRLO"], row["ANRHI"]
            expected = "LOW" if row["AVAL"] < lo else ("HIGH" if row["AVAL"] > hi else "NORMAL")
            assert row["ANRIND"] == expected

        grades = {r["ATOXGR"] for r in adlb.rows if r["PARAMCD"] == "ALT"}
        assert {"0", "1", "2", "3"} <= grades
        # Exactly one worst-grade record per treated subject for ALT
        worst = [r for r in adlb.rows if r["WGRHIFL"] == "Y"]
        assert len(worst) == len(treated)

    def test_deterministic_for_seed(self, adsl):
        a = generate_synthetic_adlb(adsl, seed=7)
        b = generate_synthetic_adlb(adsl, seed=7)
        c = generate_synthetic_adlb(adsl, seed=8)
        assert a.rows == b.rows
        assert a.rows != c.rows

    def test_passes_adlb_contract_and_app_defaults(self, adsl):
        adlb = generate_synthetic_adlb(adsl)
        single = validate_table(adlb, schema_from_adam_spec("ADLB"))
        assert single.verdict == "PASS", [i.message for i in single.issues]

        bundle = validate_adam({"ADSL": adsl, "ADLB": adlb}, require_all=False)
        assert bundle.errors == []
        assert bundle.missing_defaults == []
        assert bundle.orphan_subjects == {}


# ---------------------------------------------------------------------------
# ADLB scenario: composite key + tolerances end to end
# ---------------------------------------------------------------------------


class TestAdlbParityScenario:
    def test_default_tolerance_flags_expected_noise(self, adsl, adlb_pair):
        base, cand = adlb_pair
        res = diff_tables(base, cand, key_column=BDS_KEY_COLUMNS, include_profiles=False)
        assert res.verdict == "FAIL"
        alt_matched = sum(
            1 for r in base.rows
            if r["PARAMCD"] == "ALT" and not (r["USUBJID"] == _treated(adsl)[3] and r["AVISIT"] == "WEEK 3 DAY 22")
        )
        # every matched ALT AVAL drifted, plus the CRP transcription error
        assert res.by_variable["AVAL"].diff_count == alt_matched + 1
        assert res.by_variable["PCHG"].diff_count > 100
        assert res.by_variable["PCHG"].max_abs_delta > 1000  # the genuine CRP error dominates

    def test_qc_tolerances_leave_only_genuine_differences(self, adsl, adlb_pair):
        base, cand = adlb_pair
        treated = _treated(adsl)
        res = diff_tables(base, cand, key_column=BDS_KEY_COLUMNS, tolerances=ADLB_QC_TOLERANCES)
        assert res.verdict == "FAIL"
        crp_key = f"{treated[1]}|CRP|WEEK 2 DAY 15"
        assert {(c.key, c.column) for c in res.cell_diffs} == {
            (crp_key, "AVAL"), (crp_key, "CHG"), (crp_key, "PCHG"), (crp_key, "ANRIND"),
        }
        assert res.changed_rows == 1
        assert res.removed_keys == sorted([
            f"{treated[2]}|IGA|WEEK 5 DAY 36",
            f"{treated[3]}|ALT|WEEK 3 DAY 22",
        ])
        assert res.added_keys == [f"{treated[3]}|ALT|UNSCHEDULED"]
        # Every matched ALT record drifted and every drift was absorbed (not bit-identical).
        matched_alt = [
            r for r in base.rows
            if r["PARAMCD"] == "ALT" and not (r["USUBJID"] == treated[3] and r["AVISIT"] == "WEEK 3 DAY 22")
        ]
        assert res.by_variable["AVAL"].within_tolerance == len(matched_alt)
        assert res.by_variable["BASE"].status == "equal"
        assert res.by_variable["BASE"].within_tolerance == sum(1 for r in matched_alt if r["BASE"] is not None)
        assert res.by_variable["CHG"].within_tolerance == sum(1 for r in matched_alt if r["CHG"] is not None)
        assert res.values_within_tolerance > 300

    def test_relative_tolerance_needed_for_scaled_drift(self, adlb_pair):
        base, cand = adlb_pair
        drift = ALT_UNIT_ROUND_TRIP - 1.0
        assert 1e-6 < drift < 1e-5

        too_tight = diff_tables(base, cand, key_column=BDS, tolerances={"AVAL": {"rel_tol": 1e-6}},
                                include_profiles=False)
        assert too_tight.by_variable["AVAL"].diff_count > 1

        # A fixed absolute tolerance sized for normal ALT (~30 U/L) misses the elevated
        # values (up to ~300 U/L) whose absolute drift is ~10x larger.
        abs_only = diff_tables(base, cand, key_column=BDS, tolerances={"AVAL": {"abs_tol": 1e-4}},
                               include_profiles=False)
        flagged = [c for c in abs_only.cell_diffs if c.column == "AVAL" and dict(c.key_values)["PARAMCD"] == "ALT"]
        assert flagged and all(c.baseline > 55.0 for c in flagged)

        rel_ok = diff_tables(base, cand, key_column=BDS, tolerances={"AVAL": {"rel_tol": 1e-5}},
                             include_profiles=False)
        assert rel_ok.by_variable["AVAL"].diff_count == 1  # only the genuine CRP error

    def test_run_parity_check_normalizes_and_applies_tolerances(self, adlb_pair):
        base, cand = adlb_pair
        res = run_parity_check(base, cand, key_column=BDS, tolerances=ADLB_QC_TOLERANCES)
        assert res.verdict == "FAIL"
        assert res.diff.total_cell_diffs == 4
        assert res.candidate_contract is not None and res.candidate_contract.verdict == "PASS"
        text = format_diff_report(res.diff)
        assert "key=USUBJID|PARAMCD|AVISIT" in text
        assert "PCHG abs=0.0001" in text
        assert "values equal within tolerance" in text

    def test_csv_roundtrip_with_untyped_strings(self, tmp_path: Path, adlb_pair):
        base, cand = adlb_pair
        b = read_dataset(write_dataset_csv(base, tmp_path / "b" / "adlb.csv"))
        c = read_dataset(write_dataset_csv(cand, tmp_path / "c" / "adlb.csv"))
        assert isinstance(b.rows[0]["AVAL"], str)  # raw CSV: untyped
        # Without normalization tolerance columns are still compared numerically.
        res = run_parity_check(b, c, key_column=BDS, tolerances=ADLB_QC_TOLERANCES,
                               normalize=False, validate_contracts=False)
        assert res.diff.total_cell_diffs == 4
        # With ADLB spec normalization (default) the result is identical.
        res_norm = run_parity_check(b, c, key_column=BDS, tolerances=ADLB_QC_TOLERANCES)
        assert res_norm.diff.total_cell_diffs == 4


# ---------------------------------------------------------------------------
# Bundle parity: key inference and tolerance scoping
# ---------------------------------------------------------------------------


class TestBundleParity:
    def test_infer_default_key(self):
        adsl = DatasetTable(name="ADSL", columns=["USUBJID", "AGE"])
        adae = DatasetTable(name="ADAE", columns=["RECORD_ID", "USUBJID"])
        adlb = DatasetTable(name="ADLB", columns=["USUBJID", "PARAMCD", "AVISIT", "AVAL"])
        adtte = DatasetTable(name="ADTTE", columns=["USUBJID", "PARAMCD", "AVAL"])
        assert infer_default_key(adsl, adsl) == "USUBJID"
        assert infer_default_key(adae, adae) == "RECORD_ID"
        assert infer_default_key(adlb, adlb) == ("USUBJID", "PARAMCD", "AVISIT")
        assert infer_default_key(adtte, adtte) == ("USUBJID", "PARAMCD")
        assert infer_default_key(adlb, adtte) == ("USUBJID", "PARAMCD")

    def test_bundle_infers_bds_key_and_scopes_tolerances(self, adsl, adlb_pair):
        base_adlb, cand_adlb = adlb_pair
        report = run_bundle_parity(
            {"ADSL": adsl, "ADLB": base_adlb},
            {"ADSL": adsl.copy(), "ADLB": cand_adlb},
            key_columns={"ADSL": "USUBJID"},
            tolerances=ADLB_QC_TOLERANCES,
        )
        adlb_res = report.datasets["ADLB"]
        assert adlb_res.diff.key_columns == list(BDS_KEY_COLUMNS)
        assert adlb_res.diff.total_cell_diffs == 4
        # ADLB-only tolerance columns must not produce "unused tolerance" noise on ADSL
        assert report.datasets["ADSL"].verdict == "PASS"
        assert report.datasets["ADSL"].diff.unused_tolerance_columns == []
        assert "unused_tolerance_columns" not in report.metadata
        assert report.summary_metrics()["total_values_within_tolerance"] > 300

    def test_bundle_self_parity_passes_and_unused_tolerance_warns(self, adsl):
        adlb = generate_synthetic_adlb(adsl)
        bundle = {"ADSL": adsl, "ADLB": adlb}
        clean = run_bundle_parity(bundle, {k: v.copy() for k, v in bundle.items()},
                                  key_columns={"ADLB": "USUBJID+PARAMCD+AVISIT".split("+")})
        assert {k: r.verdict for k, r in clean.datasets.items()} == {"ADSL": "PASS", "ADLB": "PASS"}

        typo = run_bundle_parity(bundle, {k: v.copy() for k, v in bundle.items()},
                                 tolerances={"AVALL": 0.1})
        assert typo.metadata["unused_tolerance_columns"] == ["AVALL"]
        assert typo.verdict in ("WARN", "FAIL")
        assert all(r.verdict == "PASS" for r in typo.datasets.values())


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


class TestCli:
    def test_parse_helpers(self):
        assert _parse_key_spec("USUBJID") == "USUBJID"
        assert _parse_key_spec("USUBJID, PARAMCD ,AVISIT") == ("USUBJID", "PARAMCD", "AVISIT")
        assert _parse_key_spec("USUBJID+PARAMCD+AVISIT") == ("USUBJID", "PARAMCD", "AVISIT")
        with pytest.raises(ValueError):
            _parse_key_spec("USUBJID,,AVISIT")

        assert _parse_key_map("adsl=USUBJID,ADLB=USUBJID+PARAMCD+AVISIT") == {
            "ADSL": "USUBJID",
            "ADLB": ("USUBJID", "PARAMCD", "AVISIT"),
        }

        tols = _parse_col_tols(["AVAL:rel=1e-6", "PCHG:abs=1e-4,rel=0", "CHG:ABS=0.01"])
        assert tols == {
            "AVAL": ColumnTolerance(rel_tol=1e-6),
            "PCHG": ColumnTolerance(abs_tol=1e-4, rel_tol=0.0),
            "CHG": ColumnTolerance(abs_tol=0.01),
        }
        for bad in (["AVAL"], ["AVAL:"], ["AVAL:foo=1"], ["AVAL:abs=x"], ["AVAL:abs=1,abs=2"],
                    ["AVAL:abs=1", "AVAL:rel=1"], ["AVAL:abs=-1"], [":abs=1"]):
            with pytest.raises(ValueError):
                _parse_col_tols(bad)

    def test_cli_diff_composite_key_with_column_tolerances(self, tmp_path: Path, adsl, adlb_pair):
        base, cand = adlb_pair
        b_csv = write_dataset_csv(base, tmp_path / "base_adlb.csv")
        c_csv = write_dataset_csv(cand, tmp_path / "cand_adlb.csv")

        assert main(["diff", str(b_csv), str(b_csv), "--dataset", "ADLB",
                     "--key", "USUBJID,PARAMCD,AVISIT"]) == 0

        j_out = tmp_path / "adlb_diff.json"
        md_out = tmp_path / "adlb_diff.md"
        rc = main([
            "diff", str(b_csv), str(c_csv), "--dataset", "ADLB",
            "--key", "USUBJID+PARAMCD+AVISIT",
            "--col-tol", "AVAL:rel=1e-5", "--col-tol", "BASE:rel=1e-5",
            "--col-tol", "CHG:rel=1e-5", "--col-tol", "PCHG:abs=1e-4",
            "--json", str(j_out), "--md", str(md_out),
        ])
        assert rc == 1
        payload = json.loads(j_out.read_text(encoding="utf-8"))
        ds = payload["datasets"]["ADLB"]["diff"]
        assert ds["key_columns"] == ["USUBJID", "PARAMCD", "AVISIT"]
        assert ds["total_cell_diffs"] == 4
        assert ds["rows"]["added"] == 1 and ds["rows"]["removed"] == 2
        assert ds["tolerances"]["columns"]["PCHG"] == {"abs_tol": 1e-4, "rel_tol": 0.0}
        assert all(c["key_values"]["PARAMCD"] == "CRP" for c in ds["cell_diffs"])
        assert "Tolerances: default abs=1e-09" in md_out.read_text(encoding="utf-8")

    def test_cli_diff_bad_options_exit_2(self, tmp_path: Path, adlb_pair):
        base, _ = adlb_pair
        b_csv = write_dataset_csv(base, tmp_path / "adlb.csv")
        assert main(["diff", str(b_csv), str(b_csv), "--key", "USUBJID,NOPE"]) == 2
        assert main(["diff", str(b_csv), str(b_csv), "--col-tol", "AVAL:abs=-1"]) == 2
        assert main(["diff", str(b_csv), str(b_csv), "--col-tol", "AVAL=1e-3"]) == 2
        assert main(["diff", str(b_csv), str(b_csv), "--rel-tol", "-0.5"]) == 2

    def test_cli_parity_with_composite_key_map(self, tmp_path: Path, adsl, adlb_pair):
        base, cand = adlb_pair
        for folder, tbl in (("base", base), ("cand", cand)):
            write_dataset_csv(adsl, tmp_path / folder / "adsl.csv")
            write_dataset_csv(tbl, tmp_path / folder / "adlb.csv")
        j_out = tmp_path / "parity.json"
        rc = main([
            "parity", str(tmp_path / "base"), str(tmp_path / "cand"),
            "--key-map", "ADSL=USUBJID,ADLB=USUBJID+PARAMCD+AVISIT",
            "--col-tol", "AVAL:rel=1e-5", "--col-tol", "BASE:rel=1e-5",
            "--col-tol", "CHG:rel=1e-5", "--col-tol", "PCHG:abs=1e-4",
            "--json", str(j_out),
        ])
        assert rc == 1
        payload = json.loads(j_out.read_text(encoding="utf-8"))
        assert payload["datasets"]["ADSL"]["verdict"] == "PASS"
        assert payload["datasets"]["ADLB"]["diff"]["total_cell_diffs"] == 4
        assert payload["summary"]["total_values_within_tolerance"] > 300

        assert main(["parity", str(tmp_path / "base"), str(tmp_path / "cand"), "--key-map", "ADLB"]) == 2

    def test_cli_demo_defaults_to_adsl_adae_and_adds_adlb_on_request(self, tmp_path: Path):
        out = tmp_path / "demo"
        assert main(["demo", "--out-dir", str(out), "--subjects", "12", "--seed", "5"]) == 0
        payload = json.loads((out / "report.json").read_text(encoding="utf-8"))
        assert set(payload["datasets"]) == {"ADSL", "ADAE"}

        out2 = tmp_path / "demo_adlb"
        assert main(["demo", "--out-dir", str(out2), "--subjects", "12", "--seed", "5", "--domains", "ADLB"]) == 0
        assert (out2 / "baseline" / "adlb.csv").is_file()
        payload2 = json.loads((out2 / "report.json").read_text(encoding="utf-8"))
        adlb = payload2["datasets"]["ADLB"]["diff"]
        assert set(payload2["datasets"]) == {"ADSL", "ADAE", "ADLB"}
        assert adlb["key_columns"] == ["USUBJID", "PARAMCD", "AVISIT"]
        assert adlb["total_cell_diffs"] == 4


# ---------------------------------------------------------------------------
# Report + offline viewer
# ---------------------------------------------------------------------------


def test_report_payload_markdown_and_html_for_composite_diff(adlb_pair):
    base, cand = adlb_pair
    res = run_parity_check(base, cand, key_column=BDS, tolerances=ADLB_QC_TOLERANCES)
    payload = build_report_payload(res)
    assert payload["schema_version"] == "1.0"  # additive, backward-compatible payload
    diff = payload["datasets"]["ADLB"]["diff"]
    assert diff["key_column"] == "USUBJID|PARAMCD|AVISIT"
    assert diff["row_diffs"][0]["key_values"]

    md = render_markdown(res)
    assert "Key: `USUBJID|PARAMCD|AVISIT`" in md
    assert "`PCHG` abs=0.0001 rel=0" in md

    html_text = render_html(res)
    assert "window.__DIFF_REPORT__ =" in html_text
    assert "toleranceSummary" in html_text


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")
def test_viewer_js_composite_csv_and_tolerance_summary(tmp_path: Path, adlb_pair):
    base, cand = adlb_pair
    res = run_parity_check(base, cand, key_column=BDS, tolerances=ADLB_QC_TOLERANCES)
    payload_path = tmp_path / "payload.json"
    payload_path.write_text(json.dumps(build_report_payload(res), default=str), encoding="utf-8")
    js_path = Path(__file__).resolve().parent.parent / "web" / "diff_viewer.js"
    script = f"""
const assert = require('assert');
const fs = require('fs');
const viewer = require({json.dumps(str(js_path))});
const report = JSON.parse(fs.readFileSync({json.dumps(str(payload_path))}, 'utf8'));
const diff = report.datasets.ADLB.diff;

const csv = viewer.cellDiffsToCsv('ADLB', diff.key_column, diff.cell_diffs, diff.key_columns);
const lines = csv.trim().split('\\n');
assert.strictEqual(lines[0], 'dataset,USUBJID,PARAMCD,AVISIT,column,kind,baseline,candidate,numeric_delta');
assert.strictEqual(lines.length, 5);
assert.ok(lines[1].includes(',CRP,WEEK 2 DAY 15,'));

// v1 call signature is unchanged (single key column, opaque key string)
const v1csv = viewer.cellDiffsToCsv('ADLB', diff.key_column, diff.cell_diffs);
assert.ok(v1csv.startsWith('dataset,USUBJID|PARAMCD|AVISIT,column,'));

const tol = viewer.toleranceSummary(diff);
assert.ok(tol.startsWith('tol: abs 1e-9'), tol);
assert.ok(tol.includes('4 column overrides (AVAL, BASE, CHG, PCHG)'), tol);
assert.strictEqual(viewer.toleranceSummary({{ abs_tol: 1e-9 }}), 'tol: abs 1e-9');

const state = viewer.createState(report);
assert.strictEqual(state.activeDataset, 'ADLB');
console.log('JS_V2_OK');
"""
    run = subprocess.run(["node", "-e", script], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert "JS_V2_OK" in run.stdout


# ---------------------------------------------------------------------------
# key_columns / --keys aliases
# ---------------------------------------------------------------------------


class TestKeyColumnsAliases:
    def test_key_columns_kwarg_equals_key_column_sequence(self, adlb_pair):
        base, cand = adlb_pair
        a = diff_tables(base, cand, key_columns=list(BDS), tolerances=ADLB_QC_TOLERANCES, include_profiles=False)
        b = diff_tables(base, cand, key_column=BDS, tolerances=ADLB_QC_TOLERANCES, include_profiles=False)
        assert a.to_dict() == b.to_dict()
        # Both spellings together are fine when they agree, an error when they do not.
        diff_tables(base, cand, key_column=list(BDS), key_columns=BDS, include_profiles=False)
        with pytest.raises(DiffEngineError, match="Conflicting keys"):
            diff_tables(base, cand, key_column="USUBJID", key_columns=BDS)
        with pytest.raises(DiffEngineError, match="must be a sequence"):
            diff_tables(base, cand, key_columns="USUBJID")

    def test_default_key_is_still_usubjid(self):
        base = _bds([("S1", "ALT", "W1", 1.0, "N")])
        assert diff_tables(base, base.copy()).key_columns == ["USUBJID"]

    def test_run_parity_check_key_columns_alias(self, adlb_pair):
        base, cand = adlb_pair
        res = run_parity_check(base, cand, key_columns=BDS, tolerances=ADLB_QC_TOLERANCES)
        assert res.diff.key_columns == list(BDS)
        assert res.diff.total_cell_diffs == 4

    def test_bundle_default_key_overrides_inference(self, adsl, adlb_pair):
        base, cand = adlb_pair
        report = run_bundle_parity({"ADLB": base}, {"ADLB": cand}, default_key="USUBJID",
                                   validate_contracts=False)
        assert report.datasets["ADLB"].diff.key_columns == ["USUBJID"]
        assert report.datasets["ADLB"].diff.duplicate_keys_baseline

    def test_cli_keys_flag(self, tmp_path: Path, adlb_pair):
        base, cand = adlb_pair
        b_csv = write_dataset_csv(base, tmp_path / "b" / "adlb.csv")
        c_csv = write_dataset_csv(cand, tmp_path / "c" / "adlb.csv")
        out = tmp_path / "keys.json"
        rc = main(["diff", str(b_csv), str(c_csv), "--dataset", "ADLB", "--keys", "USUBJID,PARAMCD,AVISIT",
                   "--col-tol", "AVAL:rel=1e-5", "--col-tol", "BASE:rel=1e-5", "--col-tol", "CHG:rel=1e-5",
                   "--col-tol", "PCHG:abs=1e-4", "--json", str(out)])
        assert rc == 1
        diff = json.loads(out.read_text(encoding="utf-8"))["datasets"]["ADLB"]["diff"]
        assert diff["key_columns"] == list(BDS) and diff["total_cell_diffs"] == 4
        # --key and --keys are mutually exclusive (argparse usage error)
        with pytest.raises(SystemExit):
            main(["diff", str(b_csv), str(c_csv), "--key", "USUBJID", "--keys", "USUBJID,PARAMCD"])

        out2 = tmp_path / "parity.json"
        rc = main(["parity", str(tmp_path / "b"), str(tmp_path / "c"), "--keys", "USUBJID+PARAMCD+AVISIT",
                   "--no-contract", "--json", str(out2)])
        assert rc == 1
        payload = json.loads(out2.read_text(encoding="utf-8"))
        assert payload["datasets"]["ADLB"]["diff"]["key_columns"] == list(BDS)
