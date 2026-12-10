# SPDX-License-Identifier: MIT
"""Tests for the one-command quickstart and the offline app (root index.html + lazily loaded domains)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from diff_workbench.cli import main
from diff_workbench.domains import DOMAINS, HOME_DOMAINS
from diff_workbench.workbench import write_web_samples

REPO = Path(__file__).resolve().parent.parent
WEB = REPO / "web"


def _external_urls(text: str) -> list[str]:
    return [u for u in re.findall(r"https?://[^\s\"'<>]+", text) if not u.startswith("http://www.w3.org/2000/svg")]


def _js_object(path: Path, var: str):
    """Parse the JSON payload assigned on the last ``window.<var>... = {...};`` line."""
    line = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.startswith(f"window.{var}")][-1]
    return json.loads(line.split(" = ", 1)[1].rstrip().rstrip(";").replace("<\\/", "</"))


def test_quickstart_runs_every_step_and_writes_an_index(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rc = main(["quickstart", "--out-dir", "qs", "--subjects", "12", "--domains", "ADLB,ADEX,ADVS,ADCM,ADTTE"])
    assert rc == 0
    out = tmp_path / "qs"
    result = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    summary = result["steps"]
    titles = [s["title"] for s in summary]
    assert (result["ok"], result["total"]) == (len(summary), len(summary))
    assert any("Diff ADLB on USUBJID+PARAMCD+AVISIT" in t for t in titles)
    # every step ran and found exactly the injected differences ...
    assert [s["status"] for s in summary] == ["OK"] * len(summary)
    assert all("exactly" in s["detail"] for s in summary[1:])
    # ... so the reports themselves carry FAIL verdicts
    assert [s["verdict"] for s in summary[:7]] == ["-", "FAIL", "FAIL", "FAIL", "FAIL", "FAIL", "FAIL"]
    assert all(s["rc"] in (0, 1) for s in summary)
    for step in summary:
        for rel in step["outputs"].values():
            assert (out / rel).exists(), rel
        assert (out / step["log"]).read_text(encoding="utf-8")

    parity = json.loads((out / "parity.json").read_text(encoding="utf-8"))
    assert set(parity["datasets"]) == {"ADSL", "ADAE", "ADLB", "ADEX", "ADVS", "ADCM", "ADTTE"}
    assert parity["datasets"]["ADTTE"]["diff"]["tolerances"]["columns"]["AVAL"]["rel_tol"] == 1e-4
    assert parity["summary"]["rule_violations"] > 0
    adlb = json.loads((out / "diff_adlb.json").read_text(encoding="utf-8"))["datasets"]["ADLB"]["diff"]
    assert adlb["total_cell_diffs"] == 4 and adlb["key_columns"] == ["USUBJID", "PARAMCD", "AVISIT"]

    commands = (out / "commands.sh").read_text(encoding="utf-8").splitlines()
    assert [c for c in commands if c.startswith("python3 -m diff_workbench ")] == [s["command"] for s in summary]
    assert all(str(tmp_path) not in c for c in commands)  # relative, copy-pasteable paths

    index = (out / "index.html").read_text(encoding="utf-8")
    assert f"{len(summary)}/{len(summary)} steps OK" in index
    assert index.count("<tr>") == 1 + len(summary) and "commands.sh" in index  # header + steps and 'href="parity.html"' in index
    assert _external_urls(index) == []


def test_quickstart_commands_script_reproduces_the_run(tmp_path: Path):
    if shutil.which("sh") is None:
        pytest.skip("POSIX shell not available")
    env_py = Path(sys.executable)
    rc = subprocess.run([str(env_py), "-m", "diff_workbench", "quickstart", "--out-dir", "qs", "--subjects", "9",
                         "--domains", "ADLB"], cwd=tmp_path, capture_output=True, text=True,
                        env={"PYTHONPATH": str(REPO), "PATH": "/usr/bin:/bin"})
    assert rc.returncode == 0, rc.stderr
    out = tmp_path / "qs"
    steps = json.loads((out / "summary.json").read_text())["steps"]
    assert all(s["status"] == "OK" for s in steps)
    first = {s["step"]: s["verdict"] for s in steps}
    for p in list(out.glob("*.json")) + list(out.glob("*.html")) + [out / "data"]:
        shutil.rmtree(p) if p.is_dir() else p.unlink()
    script = (out / "commands.sh").read_text().replace("python3 -m", f"{env_py} -m")
    run = subprocess.run(["sh", "-c", script], cwd=tmp_path, capture_output=True, text=True,
                         env={"PYTHONPATH": str(REPO), "PATH": "/usr/bin:/bin"})
    assert run.returncode == 1  # the last command (drift) reports the injected error-level alerts
    for s in steps:
        js = s["outputs"].get("json")
        if js:
            assert json.loads((out / js).read_text())["verdict"] == first[s["step"]], s["title"]


def test_root_index_is_the_offline_app_homepage():
    index = (REPO / "index.html").read_text(encoding="utf-8")
    assert _external_urls(index) == []
    for asset in re.findall(r'(?:src|href)="([^"]+)"', index):
        assert (REPO / asset).is_file(), asset
    assert 'window.__ZDW_ASSET_BASE__ = "web/"' in index
    assert index.index("web/sample_report.js") < index.index("web/diff_viewer.js")
    assert "web/samples/catalog.js" in index
    assert "samples/ad" not in index.replace("samples/catalog.js", "")  # domains are lazy-loaded
    # web/index.html is the same app with same-folder asset paths (what an installed package serves).
    app = (WEB / "index.html").read_text(encoding="utf-8")
    assert _external_urls(app) == []
    for asset in re.findall(r'(?:src|href)="([^"]+)"', app):
        assert (WEB / asset).is_file(), asset
    assert 'window.__ZDW_ASSET_BASE__ = ""' in app


def test_homepage_loads_two_datasets_and_catalog_lists_every_domain():
    sample = json.loads((WEB / "sample_report.json").read_text(encoding="utf-8"))
    assert sorted(sample["datasets"]) == sorted(HOME_DOMAINS)
    assert _js_object(WEB / "sample_report.js", "__SAMPLE_DIFF_REPORT__")["summary"] == sample["summary"]
    catalog = _js_object(WEB / "samples" / "catalog.js", "__ZDW_DOMAIN_CATALOG__")
    assert [c["name"] for c in catalog] == list(DOMAINS)
    assert {c["name"] for c in catalog if c["home"]} == set(HOME_DOMAINS)
    for entry in catalog:
        path = WEB / entry["file"]
        assert path.is_file() and _external_urls(path.read_text(encoding="utf-8")) == []
        payload = _js_object(path, "__ZDW_DOMAIN_SAMPLES__")
        assert payload["dataset"] == entry["name"] and payload["verdict"] == entry["verdict"]
        assert payload["diff"]["key_columns"] == entry["key_columns"]
        assert payload["rules"] is not None


def test_write_web_samples_with_other_home_domains(tmp_path: Path):
    info = write_web_samples(tmp_path, n_subjects=9, seed=3, home_domains=["ADEX", "ADLB"])
    assert info["home"] == ["ADEX", "ADLB"] and len(info["catalog"]) == len(DOMAINS)
    sample = json.loads((tmp_path / "sample_report.json").read_text(encoding="utf-8"))
    assert sorted(sample["datasets"]) == ["ADEX", "ADLB"]
    assert (tmp_path / "samples" / "adsl.js").is_file()


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")
def test_viewer_merges_lazily_loaded_domains():
    script = f"""
const assert = require('assert');
const viewer = require({json.dumps(str(WEB / 'diff_viewer.js'))});
global.window = {{}};
const fs = require('fs');
eval(fs.readFileSync({json.dumps(str(WEB / 'sample_report.js'))}, 'utf8'));
eval(fs.readFileSync({json.dumps(str(WEB / 'samples' / 'catalog.js'))}, 'utf8'));
eval(fs.readFileSync({json.dumps(str(WEB / 'samples' / 'adpc.js'))}, 'utf8'));
const home = window.__SAMPLE_DIFF_REPORT__;
const catalog = window.__ZDW_DOMAIN_CATALOG__;
const state = viewer.createState(home, catalog);
assert.deepStrictEqual(Object.keys(home.datasets).sort(), ['ADAE', 'ADSL']);
assert.strictEqual(viewer.availableDomains(state).length, catalog.length - 2);
assert.strictEqual(viewer.createState(home, []).catalog.length, 0);  // user-loaded reports: no picker

const adpc = window.__ZDW_DOMAIN_SAMPLES__.ADPC;
const merged = viewer.mergeDomainEntry(home, 'ADPC', adpc);
assert.strictEqual(merged.summary.dataset_count, home.summary.dataset_count + 1);
assert.strictEqual(merged.summary.total_cell_diffs, home.summary.total_cell_diffs + adpc.diff.total_cell_diffs);
assert.strictEqual(merged.summary.rule_violations, home.summary.rule_violations + adpc.rules.violation_count);
assert.strictEqual(merged.verdict, 'FAIL');
assert.ok(!('ADPC' in home.datasets));  // pure: input untouched
const again = viewer.mergeDomainEntry(merged, 'ADPC', adpc);  // re-adding replaces, not double counts
assert.deepStrictEqual(again.summary, merged.summary);
assert.strictEqual(viewer.worstVerdict('PASS', 'WARN'), 'WARN');
assert.strictEqual(viewer.worstVerdict('FAIL', 'WARN'), 'FAIL');

const withAdpc = Object.assign({{}}, state, {{ report: merged }});
assert.ok(!viewer.availableDomains(withAdpc).some(c => c.name === 'ADPC'));
const issues = viewer.collectContractIssues(merged, adpc);
assert.ok(issues.some(i => i.rule === 'rule:ADPC-BLQ' && i.scope === 'Rules (candidate)'));
const csv = viewer.cellDiffsToCsv('ADPC', adpc.diff.key_column, adpc.diff.cell_diffs, adpc.diff.key_columns);
assert.ok(csv.startsWith('dataset,USUBJID,PARAMCD,AVISIT,ATPT,column,'));
console.log('APP_OK');
"""
    run = subprocess.run(["node", "-e", script], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert "APP_OK" in run.stdout


def test_quickstart_checks_flag_real_discrepancies():
    from diff_workbench.workbench import check_parity_report, check_validation_report, quickstart_expectations

    expected = quickstart_expectations(["ADLB"], n_subjects=24, seed=20260501)
    adsl = expected["ADSL"]
    payload = {"datasets": {"ADSL": {
        "diff": {"cell_diffs": [{"key": k, "column": c} for k, c in adsl["cells"]],
                 "rows": {"added_keys": adsl["added"], "removed_keys": adsl["removed"]}},
        "rules": {"findings": [{"rule_id": r, "status": "fail", "side": "candidate"} for r in adsl["rules"]]},
    }}}
    ok, detail = check_parity_report(payload, expected)
    assert ok and "exactly the injected differences" in detail

    missed = json.loads(json.dumps(payload))
    missed["datasets"]["ADSL"]["diff"]["cell_diffs"].pop()  # a difference the tool failed to report
    ok, detail = check_parity_report(missed, expected)
    assert not ok and "ADSL cell diffs: missing" in detail

    noisy = json.loads(json.dumps(payload))
    noisy["datasets"]["ADSL"]["rules"]["findings"].append({"rule_id": "X", "status": "fail", "side": "baseline"})
    ok, detail = check_parity_report(noisy, expected)
    assert not ok and "baseline violates X" in detail

    contract = {"baseline_contract": {"issues": [{"dataset": "ADSL", "rule": f"rule:{r}"} for r in adsl["rules"]]}}
    assert check_validation_report(contract, expected, ["ADSL"])[0]
    contract["baseline_contract"]["issues"].append({"dataset": "ADSL", "rule": "rule:EXTRA"})
    ok, detail = check_validation_report(contract, expected, ["ADSL"])
    assert not ok and "EXTRA" in detail
