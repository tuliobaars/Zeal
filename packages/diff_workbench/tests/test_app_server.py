# SPDX-License-Identifier: MIT
"""Tests for the local app server API (data loading, settings, studies) and the engine settings behind it."""
from __future__ import annotations

import http.client
import json
import threading
from pathlib import Path

import pytest

from diff_workbench.cli import main
from diff_workbench.diff_engine import DiffEngineError, NullPolicy, diff_tables
from diff_workbench.fixtures import CUT_SCENARIO_ALERTS
from diff_workbench.ingest import write_dataset_csv
from diff_workbench.models import DatasetTable
from diff_workbench.parity import run_parity_check
from diff_workbench.preprocess import infer_numeric_columns
from diff_workbench.report import build_report_payload, render_html
from diff_workbench.server import DEFAULT_APP_SETTINGS, make_workbench_server
from diff_workbench.studies import StudyError, discover_studies, load_study_folder
from diff_workbench.workbench import quickstart_expectations

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    studies = tmp_path_factory.mktemp("studies")
    # a user study (conventional layout) and a broken one
    a = DatasetTable(name="LAB", columns=["ID", "V"], rows=[{"ID": "1", "V": "1.0"}, {"ID": "2", "V": "2.0"}])
    b = DatasetTable(name="LAB", columns=["ID", "V"], rows=[{"ID": "1", "V": "1.00001"}, {"ID": "2", "V": "3.0"}])
    write_dataset_csv(a, studies / "MY-STUDY" / "baseline" / "lab.csv")
    write_dataset_csv(b, studies / "MY-STUDY" / "candidate" / "lab.csv")
    (studies / "BROKEN").mkdir()
    (studies / "BROKEN" / "study.json").write_text('{"baseline": "nope", "candidate": "nope"}', encoding="utf-8")
    srv = make_workbench_server(REPO, port=0, studies=[studies])
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def call(srv, method, path, body=None, *, headers=None, raw=None):
    conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=120)
    hdrs = {"X-ZDW": "1"} if headers is None else headers
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    conn.request(method, path, body=data, headers=hdrs)
    resp = conn.getresponse()
    text = resp.read().decode("utf-8")
    conn.close()
    try:
        return resp.status, json.loads(text)
    except ValueError:
        return resp.status, text


# ---------------------------------------------------------------------------
# Security & plumbing
# ---------------------------------------------------------------------------


def test_api_requires_local_host_and_custom_header(server):
    assert call(server, "GET", "/api/health", headers={})[0] == 403
    assert call(server, "GET", "/api/health", headers={"X-ZDW": "1", "Host": "attacker.example"})[0] == 403
    assert call(server, "OPTIONS", "/api/compare", headers={"Origin": "http://evil"})[0] == 403
    assert call(server, "GET", "/api/nope")[0] == 404
    status, page = call(server, "GET", "/index.html", headers={})
    assert status == 200 and "web/diff_viewer.js" in page  # static files need no header
    status, health = call(server, "GET", "/api/health")
    assert status == 200 and health["defaults"]["rel_tol_percent"] == 0.01
    assert health["defaults"] == DEFAULT_APP_SETTINGS


def test_studies_bundled_and_user(server):
    status, data = call(server, "GET", "/api/studies")
    ids = [s["id"] for s in data["studies"]]
    assert ids[:3] == ["ZEAL-001-SDTM-QC", "STUDY-001-TRANSFER", "STUDY-001-CUTS"]
    assert "MY-STUDY" in ids
    assert any("BROKEN" in p and "does not exist" in p for p in data["problems"])
    mine = next(s for s in data["studies"] if s["id"] == "MY-STUDY")
    assert (mine["kind"], mine["source"]) == ("compare", "user")


def test_browse_lists_folders_and_data_files(server):
    status, data = call(server, "GET", f"/api/browse?path={REPO / 'fixtures'}")
    assert status == 200 and {e["name"] for e in data["entries"]} == {"drift", "rules", "rules_lumen", "sdtm", "studies"}
    sdtm = next(e for e in data["entries"] if e["name"] == "sdtm")
    assert sdtm["data_files"] == 8  # 7 domain CSVs + manifest.json
    status, files = call(server, "GET", f"/api/browse?path={REPO / 'fixtures' / 'sdtm'}")
    assert {e["name"] for e in files["entries"]} >= {"dm.csv", "manifest.json"}
    assert call(server, "GET", "/api/browse?path=/definitely/not/here")[0] == 400


def test_upload_validation(server):
    ok = call(server, "POST", "/api/upload?session=test1234&slot=baseline&name=adsl.csv", raw=b"USUBJID\nS1\n")
    assert ok[0] == 200 and ok[1]["files"] == ["adsl.csv"] and Path(ok[1]["path"]).is_dir()
    for query, message in (
        ("session=test1234&slot=baseline&name=../x.csv", "must not contain folders"),
        ("session=test1234&slot=baseline&name=x.exe", "Unsupported file"),
        ("session=bad!&slot=baseline&name=x.csv", "Invalid upload"),
        ("session=test1234&slot=root&name=x.csv", "Invalid upload"),
    ):
        status, data = call(server, "POST", f"/api/upload?{query}", raw=b"a\n1\n")
        assert status == 400 and message in data["error"], data


# ---------------------------------------------------------------------------
# Compare & drift
# ---------------------------------------------------------------------------


def test_compare_bundled_studies_match_the_known_outcome(server):
    status, rep = call(server, "POST", "/api/compare", {"study": "STUDY-001-TRANSFER"})
    assert status == 200, rep
    expected = quickstart_expectations(list(rep["datasets"])[0:0] or [d for d in rep["datasets"] if d not in ("ADSL", "ADAE")],
                                       n_subjects=24, seed=20260501)
    for name, entry in rep["datasets"].items():
        got = {(c["key"], c["column"]) for c in entry["diff"]["cell_diffs"]}
        assert got == expected[name]["cells"], name
        assert entry["settings"]["rel_tol"] == pytest.approx(1e-4)  # the app standard: 0.01%
    assert rep["metadata"]["study"] == "STUDY-001-TRANSFER" and rep["metadata"]["settings"]["rel_tol_percent"] == 0.01

    status, qc = call(server, "POST", "/api/compare", {"study": "ZEAL-001-SDTM-QC"})
    assert status == 200 and qc["verdict"] == "FAIL"
    assert [(c["column"]) for c in qc["datasets"]["ADSL"]["diff"]["cell_diffs"]] == ["AGEGR1"]


def test_compare_uploaded_files_with_tolerance_na_filter_and_columns(server):
    base = b"ID,GRP,V,S,Z\n1,A,1.0,a,0\n2,A,2.00001,,5\n3,B,5,x,1\n4,A,7,NA,\n"
    cand = b"ID,GRP,V,S,Z\n1,A,1.0,a,\n2,A,2.0,NA,5\n3,B,6,x,1\n4,A,7,,\n"
    for slot, body in (("baseline", base), ("candidate", cand)):
        assert call(server, "POST", f"/api/upload?session=cmp00001&slot={slot}&name=lab.csv", raw=body)[0] == 200
    up = server.upload_dir / "cmp00001"
    req = {"baseline": str(up / "baseline"), "candidate": str(up / "candidate"), "keys": ["ID"]}

    status, rep = call(server, "POST", "/api/compare", req)  # standard settings
    d = rep["datasets"]["LAB"]["diff"]
    assert {(c["key"], c["column"]) for c in d["cell_diffs"]} == {("3", "V"), ("1", "Z")}
    assert d["by_variable"]["V"]["within_tolerance"] == 1  # 2.00001 vs 2.0 within 0.01%
    assert d["by_variable"]["S"]["na_equalized"] == 2  # "" / NA treated as missing

    strict = dict(req, settings={"rel_tol_percent": 0, "null_policy": {"na_values": []}})
    d = call(server, "POST", "/api/compare", strict)[1]["datasets"]["LAB"]["diff"]
    assert {("2", "V"), ("2", "S"), ("4", "S")} <= {(c["key"], c["column"]) for c in d["cell_diffs"]}

    zero = dict(req, settings={"null_policy": {"zero": "na"}, "exclude_columns": "S"})
    entry = call(server, "POST", "/api/compare", zero)[1]["datasets"]["LAB"]
    assert {(c["key"], c["column"]) for c in entry["diff"]["cell_diffs"]} == {("3", "V")}
    assert "S" not in entry["diff"]["by_variable"] and entry["settings"]["excluded_columns"] == ["S"]

    filtered = dict(req, settings={"filter": 'GRP == "A"'})
    entry = call(server, "POST", "/api/compare", filtered)[1]["datasets"]["LAB"]
    assert entry["settings"]["row_filter"]["baseline_rows_kept"] == 3
    assert entry["verdict"] == "FAIL" and {c["key"] for c in entry["diff"]["cell_diffs"]} == {"1"}

    status, err = call(server, "POST", "/api/compare", dict(req, settings={"filter": "GRP =="}))
    assert status == 400 and "Invalid filter" in err["error"]
    status, err = call(server, "POST", "/api/compare", dict(req, settings={"bogus": 1}))
    assert status == 400 and "Unknown setting" in err["error"]
    status, err = call(server, "POST", "/api/compare", dict(req, settings={"rel_tol_percent": -1}))
    assert status == 400 and "negative" in err["error"]
    status, err = call(server, "POST", "/api/compare", {"baseline": "/nope", "candidate": "/nope"})
    assert status == 400 and "Not found" in err["error"]
    status, err = call(server, "POST", "/api/compare", {})
    assert status == 400 and "Choose a baseline" in err["error"]


def test_user_study_and_filter_check(server):
    status, rep = call(server, "POST", "/api/compare", {"study": "MY-STUDY", "settings": {"apply_rules": False}})
    d = rep["datasets"]["LAB"]["diff"]
    assert status == 200 and [(c["key"], c["column"]) for c in d["cell_diffs"]] == [("2", "V")]
    assert call(server, "POST", "/api/check-filter", {"expression": 'A > 1 and B in ("x",)'})[1] == {
        "ok": True, "columns": ["A", "B"], "expression": 'A > 1 and B in ("x",)'}
    assert call(server, "POST", "/api/check-filter", {"expression": "open('x')"})[1]["ok"] is False


def test_drift_study_and_explicit_cuts(server):
    status, rep = call(server, "POST", "/api/drift", {"study": "STUDY-001-CUTS"})
    assert status == 200 and rep["report_kind"] == "cut_drift"
    got = {(a["id"], a["dataset"], a["column"], tuple(sorted((a["group"] or {}).items())), a["from_cut"], a["to_cut"])
           for a in rep["drift"]["alerts"]}
    assert got == CUT_SCENARIO_ALERTS
    study = next(s for s in call(server, "GET", "/api/studies")[1]["studies"] if s["id"] == "STUDY-001-CUTS")
    status, rep = call(server, "POST", "/api/drift", {"cuts": study["cuts"][:2], "labels": ["A", "B"]})
    assert status == 200 and rep["drift"]["cuts"] == ["A", "B"]
    assert call(server, "POST", "/api/drift", {"cuts": study["cuts"][:1]})[0] == 400


# ---------------------------------------------------------------------------
# Engine settings, studies and report payloads (no server)
# ---------------------------------------------------------------------------


def test_null_policy_semantics():
    base = DatasetTable(name="T", columns=["ID", "V"], rows=[{"ID": str(i), "V": v} for i, v in enumerate(["", 0, None, "NA", " "])])
    cand = DatasetTable(name="T", columns=["ID", "V"], rows=[{"ID": str(i), "V": v} for i, v in enumerate([None, None, None, None, None])])
    assert diff_tables(base, cand, key_column="ID").total_cell_diffs == 4  # v1 semantics without a policy
    res = diff_tables(base, cand, key_column="ID", null_policy=NullPolicy(na_values=("NA",)))
    assert [c.key for c in res.cell_diffs] == ["1"] and res.by_variable["V"].na_equalized == 3
    assert diff_tables(base, cand, key_column="ID", null_policy=NullPolicy(zero="na", na_values=("NA",))).total_cell_diffs == 0
    diff = diff_tables(base, cand, key_column="ID", null_policy=NullPolicy(na_vs_na="different", na_values=("NA",)))
    assert {c.kind for c in diff.cell_diffs} == {"both_missing", "null_added"}
    kept = diff_tables(base, cand, key_column="ID", null_policy=NullPolicy(empty="value"))
    assert {c.key for c in kept.cell_diffs} == {"0", "1", "3", "4"}
    with pytest.raises(DiffEngineError, match="NullPolicy.zero"):
        NullPolicy(zero="maybe")


def test_filter_notes_are_informational_and_settings_recorded():
    t = DatasetTable(name="T", columns=["ID", "G"], rows=[{"ID": "1", "G": "A"}, {"ID": "2", "G": "B"}])
    res = run_parity_check(t, t.copy(), key_column="ID", row_filter='G == "A"', validate_contracts=False)
    assert res.verdict == "PASS" and res.notes[0].startswith("Filter 'G == \"A\"' kept 1 of 2")
    skipped = run_parity_check(t, t.copy(), key_column="ID", row_filter="PARAMCD == 'X'", validate_contracts=False)
    assert skipped.verdict == "PASS" and skipped.settings["row_filter"]["applied"] is False
    assert res.to_dict()["settings"]["row_filter"]["baseline_rows_kept"] == 1


def test_cli_comparison_flags(tmp_path: Path):
    b = write_dataset_csv(DatasetTable(name="LAB", columns=["ID", "G", "V"], rows=[
        {"ID": "1", "G": "A", "V": "0"}, {"ID": "2", "G": "B", "V": "NA"}]), tmp_path / "b" / "lab.csv")
    c = write_dataset_csv(DatasetTable(name="LAB", columns=["ID", "G", "V"], rows=[
        {"ID": "1", "G": "A", "V": ""}, {"ID": "2", "G": "B", "V": "9"}]), tmp_path / "c" / "lab.csv")
    out = tmp_path / "o.json"
    assert main(["diff", str(b), str(c), "--key", "ID", "--json", str(out)]) == 1
    assert main(["diff", str(b), str(c), "--key", "ID", "--zero", "na", "--where", 'G == "A"', "--json", str(out)]) == 0
    entry = json.loads(out.read_text(encoding="utf-8"))["datasets"]["LAB"]
    assert entry["settings"]["null_policy"]["zero"] == "na" and entry["settings"]["row_filter"]["applied"]
    assert main(["diff", str(b), str(c), "--key", "ID", "--exclude-columns", "V", "--json", str(out)]) == 0
    assert main(["diff", str(b), str(c), "--key", "ID", "--where", "G ==", "--json", str(out)]) == 2


def test_infer_numeric_columns_keeps_codes_as_text():
    t = DatasetTable(name="X", columns=["SUBJID", "N", "F", "T", "MIX"], rows=[
        {"SUBJID": "0001", "N": "3", "F": "2.5", "T": "a", "MIX": "1"},
        {"SUBJID": "0002", "N": " ", "F": "1e3", "T": "b", "MIX": "x"}])
    out = infer_numeric_columns(t, skip={"F"})
    assert [r["SUBJID"] for r in out.rows] == ["0001", "0002"]
    assert [r["N"] for r in out.rows] == [3, None] and [r["F"] for r in out.rows] == ["2.5", "1e3"]
    assert [r["MIX"] for r in out.rows] == ["1", "x"]
    assert infer_numeric_columns(t).rows[1]["F"] == 1000.0


def test_study_folder_loading(tmp_path: Path):
    (tmp_path / "s1" / "v1").mkdir(parents=True)
    (tmp_path / "s1" / "v2").mkdir()
    (tmp_path / "s1" / "study.json").write_text(json.dumps({
        "title": "S one", "baseline": "v1", "candidate": "v2", "key_map": {"adlb": ["USUBJID", "PARAMCD"]},
    }), encoding="utf-8")
    study = load_study_folder(tmp_path / "s1")
    assert (study.id, study.kind, study.key_map) == ("s1", "compare", {"ADLB": ["USUBJID", "PARAMCD"]})
    (tmp_path / "s2" / "cuts" / "A").mkdir(parents=True)
    (tmp_path / "s2" / "cuts" / "B").mkdir()
    assert load_study_folder(tmp_path / "s2").cut_labels == ["A", "B"]
    assert load_study_folder(tmp_path / "s1" / "v1") is None
    (tmp_path / "s3").mkdir()
    (tmp_path / "s3" / "study.json").write_text("{bad json", encoding="utf-8")
    with pytest.raises(StudyError, match="invalid JSON"):
        load_study_folder(tmp_path / "s3")
    studies, problems = discover_studies([tmp_path, tmp_path / "missing"])
    assert {s.id for s in studies} == {"s1", "s2"} and len(problems) == 2


def test_report_payload_caps_details_but_keeps_counts():
    rows_b = [{"ID": str(i), "V": i} for i in range(50)]
    rows_c = [{"ID": str(i), "V": i + 1} for i in range(50)]
    res = diff_tables(DatasetTable(name="T", columns=["ID", "V"], rows=rows_b),
                      DatasetTable(name="T", columns=["ID", "V"], rows=rows_c), key_column="ID")
    payload = build_report_payload(res, max_cell_diffs=10, max_row_diffs=5)
    diff = payload["datasets"]["T"]["diff"]
    assert len(diff["cell_diffs"]) == 10 and len(diff["row_diffs"]) == 5
    assert diff["truncated"] == {"cell_diffs": {"shown": 10, "total": 50}, "row_diffs": {"shown": 5, "total": 50}}
    assert diff["total_cell_diffs"] == 50 and diff["by_variable"]["V"]["diff_count"] == 50
    assert "truncated" not in build_report_payload(res)["datasets"]["T"]["diff"]
    page = render_html(res)
    assert "btn-export-json" in page and "Import JSON" in page
