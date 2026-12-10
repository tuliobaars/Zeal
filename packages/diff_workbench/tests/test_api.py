# SPDX-License-Identifier: MIT
"""The Python facade (diff_workbench.api), machine-readable CLI output (--json -) and the app server's
Lumen-story support - the surfaces other programs (e.g. the main Zeal app) integrate with."""
from __future__ import annotations

import http.client
import json
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from diff_workbench import api
from diff_workbench.cli import main
from diff_workbench.fixtures import generate_adlb_diff_scenario, generate_diff_scenario
from diff_workbench.ingest import write_dataset_csv
from diff_workbench.models import ColumnTolerance, DatasetTable
from diff_workbench.resources import BUILTIN_RULE_PACKS, LUMEN_STUDIES_DIR, RULES_DIR, resolve_rule_path
from diff_workbench.server import make_workbench_server

REPO = Path(__file__).resolve().parent.parent
ONCOLOGY = LUMEN_STUDIES_DIR / "oncology.html"


@pytest.fixture(scope="module")
def adlb_pair(tmp_path_factory):
    root = tmp_path_factory.mktemp("adlb")
    base, cand = generate_adlb_diff_scenario()
    return (write_dataset_csv(base, root / "base" / "adlb.csv"), write_dataset_csv(cand, root / "cand" / "adlb.csv"),
            None)


# ---------------------------------------------------------------------------
# Python facade
# ---------------------------------------------------------------------------


def test_compare_two_files_with_composite_key_and_tolerances(adlb_pair, tmp_path):
    base, cand, expected = adlb_pair
    res = api.compare(base, cand, keys="USUBJID+PARAMCD+AVISIT",
                      tolerances={"AVAL": {"abs_tol": 0.01}, "CHG": ColumnTolerance(abs_tol=0.01), "PCHG": 0.01})
    assert res.kind == "compare" and res.verdict == "FAIL" and not res.passed
    diff = res.payload["datasets"]["ADLB"]["diff"]
    assert diff["key_columns"] == ["USUBJID", "PARAMCD", "AVISIT"]
    assert diff["tolerances"]["columns"]["AVAL"]["abs_tol"] == 0.01 and diff["tolerances"]["columns"]["PCHG"]["abs_tol"] == 0.01
    assert res.payload["metadata"]["api_version"] == api.API_VERSION
    for writer, name in ((res.write_json, "r.json"), (res.write_html, "r.html"), (res.write_markdown, "r.md")):
        assert writer(tmp_path / name).stat().st_size > 200
    assert json.loads((tmp_path / "r.json").read_text())["verdict"] == "FAIL"
    assert "window.__DIFF_REPORT__" in (tmp_path / "r.html").read_text()
    assert json.loads(res.to_json())["summary"] == res.payload["summary"]


def test_compare_in_memory_tables_and_bundles():
    b_bundle, c_bundle = generate_diff_scenario(n_subjects=12)
    base, cand = b_bundle["ADSL"], c_bundle["ADSL"]
    same = api.compare(base, base.copy())
    assert same.verdict == "PASS" and same.payload["summary"]["total_cell_diffs"] == 0
    bundle = api.compare({"ADSL": base}, {"ADSL": cand}, key_map={"ADSL": "USUBJID"}, contracts=False)
    assert bundle.verdict == "FAIL" and list(bundle.payload["datasets"]) == ["ADSL"]
    filtered = api.compare(base, cand, where='SEX == "F"', exclude_columns=["AGE"],
                           null_policy={"empty": "na", "zero": "value", "na_vs_na": "equal", "na_values": ("NA",)})
    assert filtered.payload["datasets"]["ADSL"]["settings"]["row_filter"]["expression"] == 'SEX == "F"'


def test_tolerance_and_rule_inputs_are_validated():
    base = generate_diff_scenario(n_subjects=4)[0]["ADSL"]
    with pytest.raises(ValueError, match="unknown keys"):
        api.compare(base, base, tolerances={"AGE": {"absolute": 1}})
    with pytest.raises(ValueError, match="must be a number"):
        api.compare(base, base, tolerances={"AGE": "1"})
    assert resolve_rule_path("lumen") == BUILTIN_RULE_PACKS["lumen"]
    assert resolve_rule_path("synthetic") == RULES_DIR
    assert resolve_rule_path("some/path.yaml") == Path("some/path.yaml")
    res = api.compare(base, base, rules="synthetic")
    assert res.verdict in ("PASS", "WARN")


def test_validate_and_drift_facades(tmp_path):
    base = generate_diff_scenario(n_subjects=6)[0]["ADSL"]
    path = write_dataset_csv(base, tmp_path / "adsl.csv")
    res = api.validate(path, dataset="ADSL")
    assert res.kind == "validate" and res.payload["metadata"]["report_kind"] == "contract_only"
    folder_res = api.validate(tmp_path)
    assert folder_res.payload["baseline_contract"]["checked_datasets"] == ["ADSL"]
    with pytest.raises(ValueError, match="at least two"):
        api.drift([tmp_path])
    with pytest.raises(ValueError, match="one label per cut"):
        api.drift([tmp_path, tmp_path], labels=["A"])
    d = api.drift([{"ADSL": base}, {"ADSL": base}], labels=["IA1", "IA2"])
    assert d.kind == "drift" and d.verdict == "PASS" and d.payload["report_kind"] == "cut_drift"
    assert "Cut Drift" in d.render_html() or "drift" in d.render_html()


def test_study_library_facade(tmp_path):
    ids = [s["id"] for s in api.list_studies(cache_dir=tmp_path)]
    assert ids[:3] == ["ZEAL-001-SDTM-QC", "STUDY-001-TRANSFER", "STUDY-001-CUTS"]
    res = api.run_study("ZEAL-001-SDTM-QC", cache_dir=tmp_path)
    assert res.verdict == "FAIL" and res.report is None
    assert res.write_html(tmp_path / "qc.html").is_file()
    with pytest.raises(ValueError, match="Markdown needs"):
        res.write_markdown(tmp_path / "qc.md")
    cuts = api.run_study("STUDY-001-CUTS", cache_dir=tmp_path)
    assert cuts.kind == "drift" and cuts.payload["drift"]["alerts"]
    assert api.load_study(ONCOLOGY, datasets=["ADSL"]).kind == "lumen"


# ---------------------------------------------------------------------------
# CLI: --json - keeps stdout machine-readable
# ---------------------------------------------------------------------------


def _run_cli(args, cwd=REPO):
    return subprocess.run([sys.executable, "-m", "diff_workbench", *args], cwd=cwd, capture_output=True, text=True,
                          timeout=240)


def test_json_to_stdout_for_every_reporting_command(adlb_pair, tmp_path):
    base, cand, _ = adlb_pair
    write_dataset_csv(DatasetTable(name="ADSL", columns=["USUBJID", "AGE"], rows=[{"USUBJID": "S1", "AGE": "40"}]),
                      tmp_path / "cut1" / "adsl.csv")
    write_dataset_csv(DatasetTable(name="ADSL", columns=["USUBJID", "AGE"], rows=[{"USUBJID": "S1", "AGE": "41"}]),
                      tmp_path / "cut2" / "adsl.csv")
    commands = {
        "diff": ["diff", str(base), str(cand), "--keys", "USUBJID,PARAMCD,AVISIT", "--json", "-"],
        "validate": ["validate", str(cand), "--dataset", "ADLB", "--json", "-"],
        "parity": ["parity", str(Path(base).parent), str(Path(cand).parent), "--json", "-"],
        "drift": ["drift", str(tmp_path / "cut1"), str(tmp_path / "cut2"), "--json", "-"],
        "lumen": ["lumen", "info", str(ONCOLOGY), "--json", "-"],
    }
    for name, argv in commands.items():
        run = _run_cli(argv)
        assert run.returncode in (0, 1), (name, run.stderr[-500:])
        payload = json.loads(run.stdout)  # stdout is exactly one JSON document
        assert isinstance(payload, dict), name
        assert "written to" not in run.stdout
        assert run.stderr.strip(), f"{name}: the human summary should go to stderr"
    sdtm = _run_cli(["sdtm-parity", str(REPO / "fixtures" / "sdtm"), str(base), "--json", "-"])
    assert sdtm.returncode == 2 or json.loads(sdtm.stdout)  # ADLB is not an ADSL: a clean error or JSON


def test_json_to_file_still_prints_the_v1_message(adlb_pair, tmp_path, capsys):
    base, cand, _ = adlb_pair
    rc = main(["diff", str(base), str(cand), "--keys", "USUBJID,PARAMCD,AVISIT", "--json", str(tmp_path / "o.json")])
    assert rc == 1 and f"JSON report written to: {tmp_path / 'o.json'}" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# App server: Lumen stories can be browsed, uploaded and compared
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    srv = make_workbench_server(REPO, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def _call(srv, method, path, body=None, raw=None):
    conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=180)
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    conn.request(method, path, body=data, headers={"X-ZDW": "1"})
    resp = conn.getresponse()
    text = resp.read().decode("utf-8")
    conn.close()
    return resp.status, json.loads(text)


def test_server_lists_uploads_and_compares_lumen_stories(server):
    status, health = _call(server, "GET", "/api/health")
    assert "html" in health["upload_formats"] and "lumen story (.html)" in health["inputs"]
    status, listing = _call(server, "GET", f"/api/browse?path={LUMEN_STUDIES_DIR}")
    assert {e["format"] for e in listing["entries"]} == {"lumen"} and len(listing["entries"]) == 7
    status, up = _call(server, "POST", "/api/upload?session=lumen1&slot=candidate&name=story.html",
                       raw=ONCOLOGY.read_bytes())
    assert status == 200 and up["format"] == "lumen" and up["path"].endswith("story.html")
    status, bad = _call(server, "POST", "/api/upload?session=lumen1&slot=baseline&name=page.html",
                        raw=b"<html><body>not a story</body></html>")
    assert status == 400 and "not a Lumen story" in bad["error"]
    status, rep = _call(server, "POST", "/api/compare",
                        {"baseline": str(ONCOLOGY), "candidate": up["path"], "dataset": "ADTTE"})
    assert status == 200 and rep["verdict"] == "PASS", rep.get("error")
    assert rep["metadata"]["sources"]["baseline_kind"] == "lumen"
    assert rep["datasets"]["ADTTE"]["diff"]["key_columns"] == ["USUBJID", "PARAMCD"]
    status, drift = _call(server, "POST", "/api/drift", {"cuts": [str(ONCOLOGY), up["path"]],
                                                         "labels": ["A", "B"], "datasets": ["ADSL"]})
    assert status == 200 and drift["drift"]["alerts"] == []


def test_server_serves_web_assets_under_web_for_any_folder(tmp_path):
    (tmp_path / "report.html").write_text("<html></html>", encoding="utf-8")
    srv = make_workbench_server(tmp_path, port=0, api=False)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
        for path, want in (("/web/diff_viewer.js", 200), ("/report.html", 200), ("/web/../../etc/passwd", 404),
                           ("/web/nope.js", 404)):
            conn.request("GET", path)
            resp = conn.getresponse()
            resp.read()
            assert resp.status == want, path
        conn.close()
    finally:
        srv.shutdown()
        srv.server_close()
