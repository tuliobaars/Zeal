# SPDX-License-Identifier: MIT
"""Node checks of the offline app's pure helpers (web/diff_viewer.js) on real report payloads."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from diff_workbench.drift import load_drift_config, profile_cuts
from diff_workbench.fixtures import ADLB_QC_TOLERANCES, generate_adlb_diff_scenario, generate_synthetic_cuts
from diff_workbench.parity import run_parity_check
from diff_workbench.report import build_report_payload
from diff_workbench.rules import load_rule_packs
from diff_workbench.server import DEFAULT_APP_SETTINGS

REPO = Path(__file__).resolve().parent.parent
VIEWER = REPO / "web" / "diff_viewer.js"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")


@pytest.fixture(scope="module")
def payloads(tmp_path_factory):
    out = tmp_path_factory.mktemp("payloads")
    base, cand = generate_adlb_diff_scenario()
    res = run_parity_check(base, cand, key_column=("USUBJID", "PARAMCD", "AVISIT"), tolerances=ADLB_QC_TOLERANCES,
                           rules=load_rule_packs(REPO / "fixtures" / "rules"), row_filter='PARAMCD != "IGA"')
    drift = profile_cuts(generate_synthetic_cuts(), load_drift_config(REPO / "fixtures" / "drift" / "cut_thresholds.yaml"))
    files = {
        "adlb": build_report_payload(res, drift=drift),
        "drift_only": build_report_payload(drift),
        "drift_raw": drift.to_dict(),  # what `drift --json` writes
        "defaults": DEFAULT_APP_SETTINGS,
    }
    for name, data in files.items():
        (out / f"{name}.json").write_text(json.dumps(data, default=str), encoding="utf-8")
    return out


def run_node(script: str) -> str:
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    return proc.stdout


def test_key_tuples_locations_and_tolerance_badges(payloads):
    out = run_node(f"""
const assert = require('assert');
const v = require({json.dumps(str(VIEWER))});
const rep = require({json.dumps(str(payloads / 'adlb.json'))});
const d = rep.datasets.ADLB.diff;
const keys = v.keyColumnsOf(d);
assert.deepStrictEqual(keys, ['USUBJID', 'PARAMCD', 'AVISIT']);
const cell = d.cell_diffs[0];
const tuple = v.keyTuple(cell, keys);
assert.deepStrictEqual(tuple.map(t => t.column), keys);
assert.strictEqual(tuple[1].value, 'CRP');
assert.ok(v.keyTupleText(tuple).startsWith('USUBJID=STUDY-001-'));
// v1 payload (no key_values): the display key is the single key value
assert.deepStrictEqual(v.keyTuple({{key: 'S1'}}, ['USUBJID']), [{{column: 'USUBJID', value: 'S1'}}]);
const loc = v.mismatchLocations(d.cell_diffs, keys);
assert.deepStrictEqual(loc.PARAMCD, [['CRP', 4]]);
assert.deepStrictEqual(loc.AVISIT, [['WEEK 2 DAY 15', 4]]);

const aval = v.toleranceBadges(d.by_variable.AVAL);
assert.ok(aval[0].text.includes('column tol') && aval[0].text.includes('rel 0.001%'), JSON.stringify(aval));
assert.ok(aval.some(b => b.cls.includes('dw-tol-within') && /≈ \\d+ within tolerance/.test(b.text)));
assert.ok(aval.some(b => b.text.startsWith('max Δ 25')));
assert.strictEqual(v.toleranceBadges(d.by_variable.USUBJID)[0].text, 'tol abs 1e-9');
assert.strictEqual(v.toleranceBadges({{na_equalized: 3}})[0].text, '3 equal via missing-value rule');
assert.strictEqual(v.formatTolPercent(1e-4), '0.01%');
assert.strictEqual(v.formatTolerance(1e-9, 1e-5), 'rel 0.001% · abs 1e-9');
console.log('KEYS_OK');
""")
    assert "KEYS_OK" in out


def test_explanations_of_dataset_variable_row_rules(payloads):
    out = run_node(f"""
const assert = require('assert');
const v = require({json.dumps(str(VIEWER))});
const rep = require({json.dumps(str(payloads / 'adlb.json'))});
const e = rep.datasets.ADLB;
const ds = v.explainDataset(e);
assert.strictEqual(ds.verdict, 'FAIL');
assert.ok(ds.reasons.includes('4 differing values'), ds.reasons.join('|'));
const text = ds.sentences.join(' ');
assert.ok(text.includes('Filter PARAMCD != "IGA" kept'), text);
assert.ok(text.includes('Records are matched on USUBJID + PARAMCD + AVISIT'), text);
assert.ok(text.includes('1 record exists only in the candidate'), text);
assert.ok(/1 matched record differs in 4 values across 4 variables: AVAL \\(1\\)/.test(text), text);
assert.ok(text.includes('only within tolerance'), text);
assert.ok(text.includes('YAML rule finding'), text);

const va = v.explainVariable(e, 'AVAL');
assert.ok(va.headline.startsWith('AVAL differs in 1 record out of'), va.headline);
assert.ok(va.sentences.some(s => s.includes('column-specific tolerance of rel 0.001%')), va.sentences.join('|'));
assert.strictEqual(va.mismatches.length, 1);
assert.deepStrictEqual(va.locations.PARAMCD, [['CRP', 1]]);
assert.ok(v.explainVariable(e, 'NOPE').headline.includes('not part'));

const changed = e.diff.row_diffs.find(r => r.status === 'changed');
const er = v.explainRow(e, changed);
assert.ok(er.headline.startsWith('4 values differ for USUBJID='), er.headline);
const f = er.fields.find(x => x.column === 'AVAL');
assert.ok(f.changed && f.kind === 'value_changed' && f.delta === 25);
assert.ok(er.fields.find(x => x.column === 'USUBJID').isKey);
const added = e.diff.row_diffs.find(r => r.status === 'added');
assert.ok(v.explainRow(e, added).headline.startsWith('This record exists only in the candidate'));

const viol = v.ruleFindingsList(e, 'violations');
assert.ok(viol.length >= 1 && viol.every(x => x.status === 'fail' || x.status === 'error'));
const all = v.ruleFindingsList(e, 'all');
assert.ok(all.length > viol.length && ['fail', 'error'].includes(all[0].status));
assert.ok(v.collectContractIssues(rep, e).some(i => i.rule.startsWith('rule:')));
console.log('EXPLAIN_OK');
""")
    assert "EXPLAIN_OK" in out


def test_cut_drift_trends_and_alert_explanations(payloads):
    out = run_node(f"""
const assert = require('assert');
const v = require({json.dumps(str(VIEWER))});
const rep = require({json.dumps(str(payloads / 'adlb.json'))});
const only = require({json.dumps(str(payloads / 'drift_only.json'))});
assert.deepStrictEqual(v.trendBars([1, 2, null, 4]).map(b => b.pct), [25, 50, 0, 100]);
assert.deepStrictEqual(v.trendBars([0, 0]).map(b => b.pct), [0, 0]);
const svg = v.sparklineSvg([1, null, 3], 84, 24);
assert.ok(svg.startsWith('<svg') && svg.includes('<polyline') && (svg.match(/<circle/g) || []).length === 2);
assert.strictEqual(v.sparklineSvg([5]), '');
const steps = v.cohortSteps(rep.drift.datasets.ADSL);
assert.deepStrictEqual(steps.map(s => s.cut), ['IA1', 'IA2', 'FINAL']);
assert.strictEqual(steps[2].lost, 1);
assert.ok(steps[2].attrition > 0.15 && steps[2].retainedPct > 0 && steps[2].retainedPct <= 100);
const lost = rep.drift.alerts.find(a => a.id === 'COHORT-LOST' && a.dataset === 'ADSL');
const ex = v.explainDriftAlert(rep.drift, lost);
assert.ok(ex.sentences.some(s => s.startsWith('Subjects lost: STUDY-001-')), ex.sentences.join('|'));
const psi = rep.drift.alerts.find(a => a.id === 'LAB-PSI');
const ep = v.explainDriftAlert(rep.drift, psi);
assert.strictEqual(ep.profile.kind, 'numeric');
assert.ok(ep.sentences.some(s => s.startsWith('Per cut - IA1: mean')), ep.sentences.join('|'));
const code = rep.drift.alerts.find(a => a.id === 'ADSL-CODELIST');
assert.ok(v.explainDriftAlert(rep.drift, code).sentences.some(s => s.includes('BLACK OR AFRICAN AMERICAN')));
// a drift-only report opens on the Cut Drift tab
const st = v.createState(only, []);
assert.strictEqual(st.activeTab, 'drift');
assert.strictEqual(st.activeDataset, null);
assert.strictEqual(only.report_kind, 'cut_drift');
console.log('DRIFT_OK');
""")
    assert "DRIFT_OK" in out


def test_settings_requests_export_and_routing(payloads):
    out = run_node(f"""
const assert = require('assert');
const v = require({json.dumps(str(VIEWER))});
const serverDefaults = require({json.dumps(str(payloads / 'defaults.json'))});
const d = v.defaultSettings();
const p = v.settingsPayload(d);
// the app and the local engine agree on the standard settings (0.01% relative tolerance, ...)
assert.strictEqual(p.rel_tol_percent, serverDefaults.rel_tol_percent);
assert.strictEqual(p.abs_tol, serverDefaults.abs_tol);
assert.deepStrictEqual(p.null_policy, serverDefaults.null_policy);
assert.strictEqual(p.rel_tol_percent, 0.01);

const tol = v.parseColumnTolerances('AVAL = 0.5%\\nCHG = abs 0.01, rel 1e-5\\n# comment\\nADTTE.AVAL: 0.1%\\nbad line\\nX = abs -1');
assert.deepStrictEqual(tol.columns.AVAL, {{rel_tol: 0.005}});
assert.deepStrictEqual(tol.columns.CHG, {{abs_tol: 0.01, rel_tol: 1e-5}});
assert.deepStrictEqual(tol.datasets.ADTTE.AVAL, {{rel_tol: 0.001}});
assert.strictEqual(tol.errors.length, 2);

const s = Object.assign(v.defaultSettings(), {{ filter: 'SAFFL == "Y"', exclude_columns: 'DTHDTF, LBSEQ', column_tolerances: 'AVAL = 1%' }});
s.null_policy = {{ empty: 'value', zero: 'na', na_vs_na: 'different', na_values: 'NA, .' }};
const req = v.buildCompareRequest({{ baseline: '/b', candidate: '/c', dataset: 'adlb', keys: 'USUBJID+PARAMCD, AVISIT', rules: 'a.yaml, rules/' }}, s);
assert.deepStrictEqual(req.keys, ['USUBJID', 'PARAMCD', 'AVISIT']);
assert.strictEqual(req.dataset, 'ADLB');
assert.deepStrictEqual(req.rules, ['a.yaml', 'rules/']);
assert.deepStrictEqual(req.settings.exclude_columns, ['DTHDTF', 'LBSEQ']);
assert.deepStrictEqual(req.settings.null_policy, {{ empty: 'value', zero: 'na', na_vs_na: 'different', na_values: ['NA', '.'] }});
assert.deepStrictEqual(req.settings.column_tolerances, {{ AVAL: {{ rel_tol: 0.01 }} }});
const summary = v.settingsSummary(s);
assert.ok(summary.includes('numbers equal within 0.01%') && summary.includes('rows where SAFFL == "Y"') &&
          summary.includes('zero = missing') && summary.includes('excluding DTHDTF, LBSEQ'), summary);
assert.deepStrictEqual(v.buildDriftRequest({{ study: 'X', cuts: ['', ''] }}), {{ study: 'X' }});
assert.deepStrictEqual(v.buildDriftRequest({{ cuts: ['/a', '/b', ''], labels: 'IA1, IA2', thresholds: 't.yaml' }}),
                       {{ cuts: ['/a', '/b'], labels: ['IA1', 'IA2'], thresholds: 't.yaml' }});

const rep = require({json.dumps(str(payloads / 'adlb.json'))});
assert.strictEqual(v.reportFilename({{ title: 'ADLB: a vs b!' }}), 'zeal-diff-adlb-a-vs-b.json');
assert.deepStrictEqual(JSON.parse(v.exportReportJson(rep)), rep);
assert.strictEqual(v.validateReportPayload(rep), null);
assert.ok(v.validateReportPayload([1, 2]).startsWith('Not a report'));
assert.ok(v.validateReportPayload({{ foo: 1 }}).startsWith('Not a workbench report'));

// `drift --json` documents import as drift payloads; viewer payloads pass through unchanged
const raw = require({json.dumps(str(payloads / 'drift_raw.json'))});
const wrapped = v.normalizeImportedReport(raw);
const native = require({json.dumps(str(payloads / 'drift_only.json'))});
assert.strictEqual(wrapped.report_kind, 'cut_drift');
assert.deepStrictEqual(wrapped.drift, raw);
assert.deepStrictEqual(Object.keys(wrapped.summary).sort(), Object.keys(native.summary).sort());
assert.strictEqual(wrapped.summary.drift_alerts, native.summary.drift_alerts);
assert.strictEqual(v.normalizeImportedReport(rep), rep);
assert.strictEqual(v.validateReportPayload(wrapped), null);

const det = {{ type: 'row', ds: 'ADLB', id: 'S1|ALT|WEEK 4' }};
assert.deepStrictEqual(v.decodeDetail(v.encodeDetail(det)), det);
assert.strictEqual(v.decodeDetail('#other'), null);

const cells = rep.datasets.ADLB.diff.cell_diffs;
assert.strictEqual(v.filterCellDiffs(cells, {{ hidden: {{ AVAL: true }} }}).length, cells.length - 1);
assert.strictEqual(v.filterCellDiffs(cells, {{ query: 'week 2 day 15' }}).length, cells.length);
const within = v.filterVariables(rep.datasets.ADLB.diff.by_variable, 'tolerance', '');
assert.ok(within.length >= 3 && within.every(x => x.within_tolerance > 0));
assert.deepStrictEqual(v.visibleColumns(['A', 'B', 'C'], {{ B: true }}), ['A', 'C']);
const st = v.createState(rep, []);
assert.strictEqual(st.page, 'results');
assert.strictEqual(st.activeTab, 'overview');
assert.strictEqual(v.createState(null, []).page, 'data');
console.log('SETTINGS_OK');
""")
    assert "SETTINGS_OK" in out


def test_regenerated_sample_has_two_datasets_and_cut_drift():
    sample = json.loads((REPO / "web" / "sample_report.json").read_text(encoding="utf-8"))
    assert sorted(sample["datasets"]) == ["ADAE", "ADSL"]
    assert sample["drift"]["cuts"] == ["IA1", "IA2", "FINAL"]
    assert sample["summary"]["drift_alerts"] == len(sample["drift"]["alerts"]) == 7
    adsl = sample["datasets"]["ADSL"]
    assert adsl["settings"]["key_columns"] == ["USUBJID"]
    assert adsl["rules"]["violation_count"] == 2
    assert all("key_values" in c for c in adsl["diff"]["cell_diffs"])
