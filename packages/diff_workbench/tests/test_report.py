# SPDX-License-Identifier: MIT
"""Tests for JSON, Markdown, and 100% self-contained offline HTML report export."""
from __future__ import annotations

import json
import re
from pathlib import Path

from diff_workbench.contract import validate_table
from diff_workbench.diff_engine import diff_tables
from diff_workbench.fixtures import generate_diff_scenario, generate_synthetic_adsl
from diff_workbench.parity import run_bundle_parity, run_parity_check
from diff_workbench.report import (
    build_report_payload,
    export_html,
    export_json,
    export_markdown,
    render_html,
    render_markdown,
)
from diff_workbench.specs import schema_from_adam_spec


def test_build_report_payload_supports_all_report_types():
    base, cand = generate_diff_scenario(n_subjects=12, seed=31)
    bundle_rep = run_bundle_parity(base, cand, key_columns={"ADSL": "USUBJID", "ADAE": "RECORD_ID"})
    p1 = build_report_payload(bundle_rep)
    assert p1["schema_version"] == "1.0"
    assert set(p1["datasets"].keys()) == {"ADSL", "ADAE"}

    single_check = run_parity_check(base["ADSL"], cand["ADSL"], key_column="USUBJID")
    p2 = build_report_payload(single_check)
    assert list(p2["datasets"].keys()) == ["ADSL"]

    raw_diff = diff_tables(base["ADSL"], cand["ADSL"], key_column="USUBJID")
    p3 = build_report_payload(raw_diff, title="Custom Diff Title")
    assert p3["title"] == "Custom Diff Title"
    assert list(p3["datasets"].keys()) == ["ADSL"]

    contract_rep = validate_table(generate_synthetic_adsl(n_subjects=8, seed=3), schema_from_adam_spec("ADSL"))
    p4 = build_report_payload(contract_rep)
    assert p4["verdict"] == "PASS"
    assert p4["baseline_contract"]["verdict"] == "PASS"


def test_export_json_markdown_and_offline_html(tmp_path: Path):
    base, cand = generate_diff_scenario(n_subjects=14, seed=41)
    report = run_bundle_parity(
        base,
        cand,
        title="Offline Parity Report <test>",
        key_columns={"ADSL": "USUBJID", "ADAE": "RECORD_ID"},
    )

    json_path = export_json(report, tmp_path / "out" / "report.json")
    parsed = json.loads(json_path.read_text(encoding="utf-8"))
    assert parsed["title"] == "Offline Parity Report <test>"
    assert parsed["summary"]["dataset_count"] == 2

    md_path = export_markdown(report, tmp_path / "out" / "report.md")
    md_text = md_path.read_text(encoding="utf-8")
    assert "# Offline Parity Report <test>" in md_text
    assert "## ADSL" in md_text
    assert "## ADAE" in md_text

    html_path = export_html(report, tmp_path / "out" / "report.html")
    html_text = html_path.read_text(encoding="utf-8")
    assert "<!DOCTYPE html>" in html_text
    assert "Offline Parity Report &lt;test&gt;" in html_text
    assert "window.__DIFF_REPORT__ =" in html_text
    assert "--zl-mint-300: #91E0B7;" in html_text
    assert "ZealDiffViewer" in html_text

    # Strict 100% offline guarantee: no external http(s) links (ignore XML SVG namespace)
    external_urls = [
        u for u in re.findall(r"https?://[^\s\"'<>]+", html_text)
        if not u.startswith("http://www.w3.org/2000/svg")
    ]
    assert external_urls == [], f"Unexpected external URLs in HTML report: {external_urls}"


def test_render_html_safely_escapes_script_closing_tags():
    base = generate_synthetic_adsl(n_subjects=3, seed=5)
    cand = base.copy()
    cand.rows[0]["ARM"] = "</script><script>alert(1)</script>"
    diff = diff_tables(base, cand, key_column="USUBJID")
    html_text = render_html(diff)
    assert "</script><script>alert(1)</script>" not in html_text
    assert "<\\/script>" in html_text

    md = render_markdown(diff)
    assert "`ARM`" in md
