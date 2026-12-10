# SPDX-License-Identifier: MIT
"""Tests for offline web/ viewer assets, JS helpers via Node, and pure-stdlib hygiene."""
from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
PKG_DIR = REPO_ROOT / "diff_workbench"
WEB_DIR = REPO_ROOT / "web"

_STDLIB = getattr(sys, "stdlib_module_names", None)
if _STDLIB is None:
    import pkgutil
    _STDLIB = set(sys.builtin_module_names) | {m.name for m in pkgutil.iter_modules()} | {"__future__"}
ALLOWED_STDLIB = set(_STDLIB) | {"diff_workbench"}


def test_package_is_pure_python_stdlib_only():
    py_files = sorted(PKG_DIR.rglob("*.py"))
    assert len(py_files) >= 10
    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top in ALLOWED_STDLIB, f"Non-stdlib import {top!r} in {py_file.name}"
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    top = node.module.split(".")[0]
                    assert top in ALLOWED_STDLIB, f"Non-stdlib import {top!r} in {py_file.name}"


def test_web_assets_exist_and_are_100_percent_offline():
    required = [
        "index.html",
        "diff_viewer.js",
        "diff_viewer.css",
        "zeal_tokens.css",
        "zeal_base.css",
        "zeal_look.css",
        "zeal_mark.svg",
        "sample_report.json",
        "sample_report.js",
    ]
    for name in required:
        assert (WEB_DIR / name).is_file(), f"Missing web asset: {name}"

    for asset in WEB_DIR.iterdir():
        if not asset.is_file():
            continue
        text = asset.read_text(encoding="utf-8")
        urls = [
            u for u in re.findall(r"https?://[^\s\"'<>]+", text)
            if not u.startswith("http://www.w3.org/2000/svg")
        ]
        assert urls == [], f"External URL found in web/{asset.name}: {urls}"

    sample = json.loads((WEB_DIR / "sample_report.json").read_text(encoding="utf-8"))
    assert sample["schema_version"] == "1.0"
    assert "ADSL" in sample["datasets"]
    assert "ADAE" in sample["datasets"]


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")
def test_web_diff_viewer_js_syntax_and_helper_logic():
    js_path = WEB_DIR / "diff_viewer.js"
    chk = subprocess.run(["node", "--check", str(js_path)], capture_output=True, text=True)
    assert chk.returncode == 0, chk.stderr

    sample_path = WEB_DIR / "sample_report.json"
    script = f"""
const assert = require('assert');
const fs = require('fs');
const viewer = require({json.dumps(str(js_path))});
const sample = JSON.parse(fs.readFileSync({json.dumps(str(sample_path))}, 'utf8'));

assert.strictEqual(viewer.escapeHtml('<a & "b">'), '&lt;a &amp; &quot;b&quot;&gt;');
assert.strictEqual(viewer.formatPercent(0.9525), '95.25%');
assert.ok(viewer.badgeClass('PASS').includes('dw-badge-pass'));
assert.ok(viewer.badgeClass('FAIL').includes('dw-badge-fail'));

const state = viewer.createState(sample);
assert.ok(state.activeDataset === 'ADAE' || state.activeDataset === 'ADSL');

const adslDiff = sample.datasets.ADSL.diff;
const onlyDiffVars = viewer.filterVariables(adslDiff.by_variable, 'different', '');
assert.ok(onlyDiffVars.length >= 3);
assert.ok(onlyDiffVars.every(v => v.status !== 'equal'));

const bmiCells = viewer.filterCellDiffs(adslDiff.cell_diffs, {{ column: 'BMIBL' }});
assert.strictEqual(bmiCells.length, 1);

const csv = viewer.cellDiffsToCsv('ADSL', 'USUBJID', bmiCells);
assert.ok(csv.startsWith('dataset,USUBJID,column,kind,baseline,candidate,numeric_delta\\n'));
assert.ok(csv.includes('BMIBL'));
console.log('JS_OK');
"""
    run = subprocess.run(["node", "-e", script], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert "JS_OK" in run.stdout
