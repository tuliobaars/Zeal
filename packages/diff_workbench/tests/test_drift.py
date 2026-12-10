# SPDX-License-Identifier: MIT
"""Tests for longitudinal data-cut drift profiling (diff_workbench.drift)."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pytest

from diff_workbench.cli import main
from diff_workbench.drift import (
    DEFAULT_THRESHOLDS,
    DriftError,
    category_shares,
    compare_categories,
    export_drift_report,
    format_drift_report,
    load_drift_config,
    numeric_psi,
    numeric_stats,
    parse_drift_config_text,
    profile_cuts,
    psi_from_shares,
    render_drift_html,
    render_drift_markdown,
)
from diff_workbench.fixtures import CUT_DATES, CUT_SCENARIO, CUT_SCENARIO_ALERTS, generate_synthetic_cuts
from diff_workbench.models import DatasetTable

REPO = Path(__file__).resolve().parent.parent
THRESHOLDS = REPO / "fixtures" / "drift" / "cut_thresholds.yaml"


def alert_keys(report):
    return {(a.id, a.dataset, a.column, tuple(sorted((a.group or {}).items())), a.from_cut, a.to_cut)
            for a in report.alerts}


def table(name, rows):
    cols = list(dict.fromkeys(c for r in rows for c in r))
    return DatasetTable(name=name, columns=cols, rows=rows)


def config(**thresholds_and_profile):
    profile = thresholds_and_profile.pop("profile", {})
    return load_drift_config({"name": "t", "profile": profile, "thresholds": thresholds_and_profile["thresholds"]})


# ---------------------------------------------------------------------------
# Metric math
# ---------------------------------------------------------------------------


class TestMetrics:
    def test_psi_known_values(self):
        assert psi_from_shares([0.5, 0.5], [0.5, 0.5]) == 0
        expected = (0.9 - 0.5) * math.log(0.9 / 0.5) + (0.1 - 0.5) * math.log(0.1 / 0.5)
        assert psi_from_shares([0.5, 0.5], [0.9, 0.1]) == pytest.approx(expected)
        # empty bins are smoothed to 1e-4 instead of dividing by zero
        assert psi_from_shares([1.0, 0.0], [0.0, 1.0]) == pytest.approx(2 * (1 - 1e-4) * math.log(1 / 1e-4))

    def test_numeric_psi_uses_reference_deciles(self):
        ref = [float(i) for i in range(100)]
        assert numeric_psi(ref, ref) == pytest.approx(0.0)
        assert numeric_psi(ref, [v + 2 for v in ref]) < 0.1  # small shift: stable
        assert numeric_psi(ref, [v * 3 for v in ref]) > 0.25  # large shift: significant
        assert numeric_psi([1.0], ref) is None
        assert numeric_psi(ref, []) is None
        assert numeric_psi([5.0] * 20, [5.0] * 20) == pytest.approx(0.0)  # constant reference

    def test_numeric_stats_and_categories(self):
        st = numeric_stats([1.0, 2.0, 3.0, 10.0])
        assert st == {"n": 4, "mean": 4.0, "sd": pytest.approx(4.0824829), "median": 2.5, "min": 1.0,
                      "max": 10.0, "range": 9.0}
        assert numeric_stats([])["mean"] is None and numeric_stats([2.0])["sd"] is None
        assert category_shares(["A", "A", "B", None]) == {"A": 2 / 3, "B": 1 / 3}
        cmp = compare_categories({"A": 0.5, "B": 0.5}, {"A": 0.2, "B": 0.6, "C": 0.2})
        assert cmp["category_shift"] == pytest.approx(0.3)
        assert cmp["tvd"] == pytest.approx(0.3)
        assert (cmp["new_categories"], cmp["lost_categories"], cmp["new"]) == (1, 0, ["C"])
        assert compare_categories({"A": 1.0}, {"B": 1.0})["lost"] == ["A"]


# ---------------------------------------------------------------------------
# Profiling on hand-made cuts
# ---------------------------------------------------------------------------


def _adsl(subjects: dict[str, str], country: dict[str, str] | None = None):
    return table("ADSL", [{"USUBJID": s, "EOSSTT": st, "AGE": 40 + i, "COUNTRY": (country or {}).get(s, "USA"),
                           "TRTSDT": "2024-01-01"} for i, (s, st) in enumerate(subjects.items())])


class TestProfiling:
    def test_cohort_attrition_against_previous_and_reference(self):
        cuts = [
            ("C1", {"ADSL": _adsl({"S1": "ONGOING", "S2": "ONGOING", "S3": "ONGOING", "S4": "ONGOING"})}),
            ("C2", {"ADSL": _adsl({"S1": "ONGOING", "S2": "DISCONTINUED", "S3": "ONGOING", "S4": "COMPLETED",
                                   "S5": "ONGOING"})}),
            ("C3", {"ADSL": _adsl({"S1": "DISCONTINUED", "S2": "DISCONTINUED", "S4": "COMPLETED", "S5": "ONGOING"})}),
        ]
        rep = profile_cuts(cuts, load_drift_config(None))
        steps = rep.datasets["ADSL"].cohort
        assert [s["subjects"] for s in steps] == [4, 5, 4]
        assert [s["discontinued"] for s in steps] == [0, 1, 2]
        c2 = steps[1]["previous"]
        assert (c2["retained"], c2["new_subjects"], c2["lost_subjects"], c2["discontinued_new"]) == (4, 1, 0, 1)
        assert c2["attrition_rate"] == pytest.approx(1 / 4)  # completion is not attrition
        c3 = steps[2]["previous"]
        assert (c3["lost_subjects"], c3["lost"], c3["discontinued_new"]) == (1, ["S3"], 1)
        assert c3["attrition_rate"] == pytest.approx(2 / 5)
        ref = steps[2]["reference"]
        assert (ref["from_cut"], ref["lost_subjects"], ref["discontinued_new"]) == ("C1", 1, 2)
        ids = {(a.id, a.to_cut) for a in rep.alerts}
        assert ("COHORT-LOST", "C3") in ids and ("COHORT-ATTRITION", "C2") in ids
        assert ("COHORT-ATTRITION", "C3") in ids and ("ROWS-SHRINK", "C3") in ids
        assert rep.verdict == "FAIL"

    def test_nulls_rows_groups_and_dataset_missing(self):
        lb1 = table("ADLB", [{"USUBJID": f"S{i}", "PARAMCD": p, "AVAL": float(i), "AVISIT": "W1", "LBSEQ": i}
                             for i in range(10) for p in ("ALT", "CRP")])
        lb2 = table("ADLB", [dict(r, AVAL=None if (r["PARAMCD"] == "CRP" and r["LBSEQ"] < 5) else r["AVAL"])
                             for r in lb1.rows])
        cuts = [("A", {"ADSL": _adsl({"S1": "ONGOING"}), "ADLB": lb1}), ("B", {"ADLB": lb2})]
        rep = profile_cuts(cuts, load_drift_config(None))
        lb = rep.datasets["ADLB"]
        assert lb.groups_by == ["PARAMCD"]
        assert lb.nulls["AVAL"] == [0.0, 0.25]
        assert lb.comparisons[0]["null_rate_delta"]["AVAL"] == pytest.approx(0.25)
        assert lb.comparisons[0]["row_count_rel_change"] == 0
        groups = {n["group"]["PARAMCD"]: n for n in lb.numeric if n["column"] == "AVAL"}
        assert groups["CRP"]["stats"][1]["n"] == 5 and groups["ALT"]["stats"][1]["n"] == 10
        assert all(n["column"] != "LBSEQ" for n in lb.numeric)  # *SEQ never profiled
        assert lb.visits == {"W1": [10, 10]}
        assert {(a.id, a.dataset, a.column) for a in rep.alerts} >= {
            ("DATASET-MISSING", "ADSL", None), ("NULL-DELTA", "ADLB", "AVAL")}

    def test_column_classification(self):
        rows = [{"USUBJID": f"S{i}", "SITEID": "101", "ADT": f"2024-01-{i + 1:02d}", "AVAL": str(i * 1.5),
                 "FLAG": "Y" if i % 2 else "N", "FREE": f"note {i}", "AESEQ": i} for i in range(40)]
        rep = profile_cuts([("A", {"X": table("X", rows)}), ("B", {"X": table("X", rows)})],
                           load_drift_config({"thresholds": [{"id": "T", "metric": "psi", "max": 1}],
                                              "profile": {"max_categories": 10}}))
        ds = rep.datasets["X"]
        assert [n["column"] for n in ds.numeric] == ["AVAL"]  # numeric strings count as numeric
        assert [c["column"] for c in ds.categorical] == ["SITEID", "FLAG"]  # *ID is categorical
        assert rep.alerts == [] and rep.verdict == "PASS"

    def test_lifecycle_columns_only_alert_when_named(self):
        c1 = table("ADSL", [{"USUBJID": f"S{i}", "EOSSTT": "ONGOING"} for i in range(10)])
        c2 = table("ADSL", [{"USUBJID": f"S{i}", "EOSSTT": "COMPLETED"} for i in range(10)])
        cuts = [("A", {"ADSL": c1}), ("B", {"ADSL": c2})]
        generic = config(thresholds=[{"id": "MIX", "metric": "category_shift", "max": 0.1}])
        assert profile_cuts(cuts, generic).alerts == []
        named = config(thresholds=[{"id": "MIX", "metric": "category_shift", "column": "EOSSTT", "max": 0.1}])
        assert [a.column for a in profile_cuts(cuts, named).alerts] == ["EOSSTT"]

    def test_against_reference_and_min_thresholds(self):
        cuts = [(f"C{i}", {"ADSL": _adsl({f"S{j}": "ONGOING" for j in range(10 + i)})}) for i in range(3)]
        for c in cuts:
            for r in c[1]["ADSL"].rows:
                r["AGE"] = 40 + int(c[0][1]) * 3
        cfg = config(thresholds=[
            {"id": "AGE-PREV", "metric": "mean_abs_change", "column": "AGE", "max": 4},
            {"id": "AGE-REF", "metric": "mean_abs_change", "column": "AGE", "max": 4, "against": "reference"},
            {"id": "GROWTH", "metric": "new_subjects", "min": 1, "severity": "info"},
            {"id": "NULL-LEVEL", "metric": "null_rate", "column": "AGE", "max": 0.5, "against": "reference"},
        ])
        rep = profile_cuts(cuts, cfg)
        assert {(a.id, a.from_cut, a.to_cut) for a in rep.alerts} == {("AGE-REF", "C0", "C2")}
        assert rep.verdict == "WARN"

    def test_input_validation(self):
        one = [("A", {"ADSL": _adsl({"S1": "ONGOING"})})]
        with pytest.raises(DriftError, match="at least two"):
            profile_cuts(one)
        with pytest.raises(DriftError, match="unique"):
            profile_cuts(one + one)
        with pytest.raises(DriftError, match="not found in any cut"):
            profile_cuts(one + [("B", one[0][1])], datasets=["ADXX"])


# ---------------------------------------------------------------------------
# Threshold files
# ---------------------------------------------------------------------------


class TestThresholdConfig:
    def test_shipped_file_and_builtin_defaults(self):
        cfg = load_drift_config(THRESHOLDS)
        assert cfg.by == {"ADLB": ("PARAMCD",)} and cfg.status_column == "EOSSTT"
        assert {t.id for t in cfg.thresholds} >= {"COHORT-LOST", "LAB-PSI", "LAB-MISSING", "ADSL-CODELIST"}
        assert all(t.severity in ("error", "warning", "info") for t in cfg.thresholds)
        default = load_drift_config(None)
        assert default.thresholds == DEFAULT_THRESHOLDS and default.source == "built-in"

    @pytest.mark.parametrize(
        "doc, message",
        [
            ("thresholds: []", "non-empty list"),
            ("thresholds:\n- {id: A, metric: psi}", "set max and/or min"),
            ("thresholds:\n- {id: A, metric: nope, max: 1}", "metric must be one of"),
            ("thresholds:\n- {metric: psi, max: 1}", "'id' is required"),
            ("thresholds:\n- {id: A, metric: psi, max: 1, severity: fatal}", "severity"),
            ("thresholds:\n- {id: A, metric: psi, max: 1, against: first}", "against"),
            ("thresholds:\n- {id: A, metric: psi, max: 1, colum: AVAL}", "unknown key"),
            ("thresholds:\n- {id: A, metric: psi, max: one}", "finite number"),
            ("thresholds:\n- {id: A, metric: psi, max: 1}\n- {id: A, metric: tvd, max: 1}", "duplicate"),
            ("thresholds:\n- {id: A, metric: psi, max: 1, column: X, columns: [Y]}", "either 'column'"),
            ("profile: {bins: 3}\nthresholds:\n- {id: A, metric: psi, max: 1}", "unknown profile key"),
            ("profile: {psi_bins: 1}\nthresholds:\n- {id: A, metric: psi, max: 1}", "psi_bins"),
            ("profile: {by: [PARAMCD]}\nthresholds:\n- {id: A, metric: psi, max: 1}", "profile.by"),
            ("extra: 1\nthresholds:\n- {id: A, metric: psi, max: 1}", "unknown top-level"),
            ("defaults: {sev: x}\nthresholds:\n- {id: A, metric: psi, max: 1}", "defaults"),
        ],
    )
    def test_invalid_threshold_files(self, doc, message):
        with pytest.raises(DriftError, match=message):
            parse_drift_config_text(doc)

    def test_disabled_thresholds_and_missing_file(self, tmp_path: Path):
        cfg = parse_drift_config_text("thresholds:\n- {id: A, metric: psi, max: 1, enabled: false}\n"
                                      "- {id: B, metric: tvd, max: 1}")
        assert [t.id for t in cfg.thresholds] == ["B"]
        with pytest.raises(DriftError, match="not found"):
            load_drift_config(tmp_path / "missing.yaml")
        bad = tmp_path / "bad.yaml"
        bad.write_text("thresholds: [\n", encoding="utf-8")
        with pytest.raises(DriftError, match="Invalid YAML"):
            load_drift_config(bad)


# ---------------------------------------------------------------------------
# Synthetic three-cut study
# ---------------------------------------------------------------------------


class TestSyntheticCuts:
    def test_cuts_are_consistent_snapshots(self):
        cuts = generate_synthetic_cuts()
        assert [label for label, _ in cuts] == list(CUT_DATES) and len(CUT_SCENARIO) == 5
        assert generate_synthetic_cuts()[1][1]["ADLB"].rows == cuts[1][1]["ADLB"].rows  # deterministic
        subjects = [{r["USUBJID"] for r in b["ADSL"].rows} for _, b in cuts]
        assert subjects[0] < subjects[1] and len(subjects[1] - subjects[2]) == 1
        for (label, bundle) in cuts:
            cutoff = CUT_DATES[label]
            assert all(r["RANDDT"] <= cutoff for r in bundle["ADSL"].rows)
            assert all(r["ADT"] <= cutoff for r in bundle["ADLB"].rows)
            assert {r["USUBJID"] for r in bundle["ADLB"].rows} <= {r["USUBJID"] for r in bundle["ADSL"].rows}
            assert all(r["TRTEDT"] is None or r["TRTEDT"] <= cutoff for r in bundle["ADSL"].rows)
        races = [{r["RACE"] for r in b["ADSL"].rows} for _, b in cuts]
        assert "AFRICAN AMERICAN" in races[2] and "AFRICAN AMERICAN" not in races[1]
        alt = [[r["AVAL"] for r in b["ADLB"].rows if r["PARAMCD"] == "ALT"] for _, b in cuts]
        assert max(alt[2]) < 6 < min(alt[1])  # FINAL in ukat/L (max 308/60), earlier cuts in U/L (min 8)

    @pytest.mark.parametrize("seed, n_subjects", [(20260501, 48), (1, 48), (7, 60), (99, 80), (12345, 120)])
    def test_shipped_thresholds_raise_exactly_the_injected_drift(self, seed, n_subjects):
        report = profile_cuts(generate_synthetic_cuts(seed=seed, n_subjects=n_subjects), load_drift_config(THRESHOLDS))
        assert alert_keys(report) == CUT_SCENARIO_ALERTS
        assert report.verdict == "FAIL"

    def test_builtin_defaults_still_catch_the_big_problems(self):
        report = profile_cuts(generate_synthetic_cuts())
        ids = {(a.id, a.dataset) for a in report.alerts}
        assert {("COHORT-LOST", "ADSL"), ("COHORT-LOST", "ADLB"), ("NUMERIC-PSI", "ADLB"),
                ("COHORT-ATTRITION", "ADSL")} <= ids

    def test_reports_render_offline(self, tmp_path: Path):
        report = profile_cuts(generate_synthetic_cuts(), load_drift_config(THRESHOLDS))
        payload = json.loads(json.dumps(report.to_dict()))
        assert payload["report_kind"] == "cut_drift" and payload["alert_count"] == len(CUT_SCENARIO_ALERTS)
        assert payload["datasets"]["ADLB"]["groups_by"] == ["PARAMCD"]
        text = format_drift_report(report)
        assert "Verdict: FAIL" in text and "IA2 -> FINAL" in text
        md = render_drift_markdown(report)
        assert "| `error` | `COHORT-LOST` |" in md
        page = render_drift_html(report)
        assert "<svg" in page and "LAB-PSI" in page
        assert [u for u in re.findall(r"https?://[^\s\"'<>]+", page) if "w3.org" not in u] == []
        for ext in ("json", "md", "html"):
            assert export_drift_report(report, tmp_path / f"drift.{ext}").is_file()
        with pytest.raises(DriftError, match="Unsupported"):
            export_drift_report(report, tmp_path / "drift.xlsx")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def test_cli_drift_on_demo_cuts(tmp_path: Path):
    assert main(["demo", "--out-dir", str(tmp_path), "--data-only", "--cuts"]) == 0
    cuts = [str(tmp_path / "cuts" / label) for label in CUT_DATES]
    out = tmp_path / "drift.json"
    rc = main(["drift", *cuts, "--thresholds", str(THRESHOLDS), "--json", str(out),
               "--html", str(tmp_path / "drift.html"), "--md", str(tmp_path / "drift.md")])
    assert rc == 1  # error-severity alerts
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["cuts"] == list(CUT_DATES)
    got = {(a["id"], a["dataset"], a["column"], tuple(sorted((a["group"] or {}).items())), a["from_cut"], a["to_cut"])
           for a in payload["alerts"]}
    assert got == CUT_SCENARIO_ALERTS
    assert (tmp_path / "drift.html").is_file() and (tmp_path / "drift.md").is_file()

    # single dataset files, custom labels, grouping override and dataset filter
    files = [str(tmp_path / "cuts" / label / "adlb.csv") for label in CUT_DATES]
    out2 = tmp_path / "adlb_drift.json"
    rc = main(["drift", *files, "--labels", "A,B,C", "--by", "ADLB=PARAMCD+AVISIT", "--json", str(out2)])
    assert rc == 1
    data = json.loads(out2.read_text(encoding="utf-8"))
    assert data["cuts"] == ["A", "B", "C"] and list(data["datasets"]) == ["ADLB"]
    assert data["datasets"]["ADLB"]["groups_by"] == ["PARAMCD", "AVISIT"]
    rc = main(["drift", *cuts[:2], "--datasets", "ADSL", "--json", str(out2)])
    assert list(json.loads(out2.read_text(encoding="utf-8"))["datasets"]) == ["ADSL"]

    # usage errors -> exit 2
    assert main(["drift", cuts[0]]) == 2
    assert main(["drift", *cuts, "--labels", "A,B"]) == 2
    assert main(["drift", *cuts, "--thresholds", str(tmp_path / "none.yaml")]) == 2
    assert main(["drift", cuts[0], str(tmp_path / "nope")]) == 2
