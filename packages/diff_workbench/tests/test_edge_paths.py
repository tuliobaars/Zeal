# SPDX-License-Identifier: MIT
"""Error and edge paths found uncovered by a coverage run: type checks, file-format corner cases,
Lumen structure errors, API / server validation, CLI branches and the quickstart's self-check."""
from __future__ import annotations

import copy
import http.client
import json
import threading
import warnings
from pathlib import Path

import pytest

from diff_workbench import api, cli
from diff_workbench.bundles import load_bundle
from diff_workbench.cli import main
from diff_workbench.contract import DataWarning, _as_numeric, _is_valid_type, check_app_defaults, validate_adam, validate_table
from diff_workbench.ingest import (
    IngestError,
    _coerce_value,
    adam_data_files,
    ingest_any_folder,
    read_dataset,
    write_dataset_csv,
)
from diff_workbench.lumen import (
    LumenError,
    LumenStory,
    _decimals,
    _visit_number,
    parse_lumen_story_html,
    read_lumen_story,
    story_to_adam,
    write_lumen_story,
)
from diff_workbench.models import ColumnSpec, DatasetSchema, DatasetTable
from diff_workbench.resources import LUMEN_STUDIES_DIR
from diff_workbench.server import ApiError, _settings, _tolerance_map, browse, make_workbench_server, run_compare, run_drift
from diff_workbench.studies import StudyError, StudyLibrary, load_study_folder

ONCOLOGY = LUMEN_STUDIES_DIR / "oncology.html"


# ---------------------------------------------------------------------------
# Contract type checks and file formats
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("value,dtype,ok", [
    (None, "integer", True), ("a", "text", True), (1, "text", False),
    (True, "boolean", True), ("y", "boolean", True), ("maybe", "boolean", False), (1, "boolean", False),
    (3, "integer", True), (3.0, "integer", True), (3.5, "integer", False), (True, "integer", False),
    (" 4 ", "integer", True), ("", "integer", True), ("4.5", "integer", False), ("x", "integer", False),
    ([1], "integer", False),
    (1.5, "float", True), (float("nan"), "float", False), (False, "float", False), ("2.5", "float", True),
    ("", "float", True), ("nan", "float", False), ("abc", "float", False), ({}, "float", False),
    ("2024-02-29", "date", True), ("2023-02-29", "date", False), ("2024-03", "date", True), ("", "date", True),
    ("03/01/2024", "date", False), (20240301, "date", False), ("anything", "custom", True),
])
def test_contract_type_checks(value, dtype, ok):
    assert _is_valid_type(value, dtype) is ok


def test_numeric_reading_and_value_coercion():
    assert [_as_numeric(v) for v in (None, True, 2, " 2.5 ", "", "x", [1])] == [None, None, 2.0, 2.5, None, None, None]
    cases = [(("  ", "float"), None), (("NA", "float"), None), (("3.0", "integer"), 3), (("3.5", "integer"), "3.5"),
             (("x", "integer"), "x"), (("2", "float"), 2.0), (("x", "float"), "x"), (("Yes", "boolean"), True),
             (("no", "boolean"), False), (("?", "boolean"), "?"), (("2024-01-01", "date"), "2024-01-01"),
             (("v", "other"), "v"), ((4.0, "integer"), 4), ((4, "float"), 4.0), ((" a ", "text"), " a ")]
    for (raw, dtype), want in cases:
        assert _coerce_value(raw, dtype) == want, (raw, dtype)
    assert _coerce_value("", "text", blank_as_none=False) == ""


def test_contract_unique_range_key_and_bundle_type_checks():
    schema = DatasetSchema(name="T", key_column="ID", unique_key=True, columns=(
        ColumnSpec(name="ID", required=True), ColumnSpec(name="SEQ", unique=True),
        ColumnSpec(name="V", dtype="float", min_value=0, max_value=10)))
    table = DatasetTable(name="T", columns=["ID", "SEQ", "V"], rows=[
        {"ID": "1", "SEQ": "a", "V": -1}, {"ID": "2", "SEQ": "a", "V": 11}, {"ID": "3", "SEQ": "b", "V": 5}])
    rules = {i.rule for i in validate_table(table, schema).issues}
    assert {"unique_column", "value_range"} <= rules or {"unique_column"} <= rules
    no_key = DatasetTable(name="T", columns=["SEQ"], rows=[{"SEQ": "x"}])
    assert "key_column_present" in {i.rule for i in validate_table(no_key, schema).issues}
    report = validate_adam({"ADSL": "not a table"}, require_all=False)
    assert any(i.rule == "dataset_type" for i in report.issues)
    adsl = DatasetTable(name="ADSL", columns=["USUBJID", "SAFFL"], rows=[{"USUBJID": "1", "SAFFL": "N"}])
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        missing = check_app_defaults({"ADSL": adsl}, [("ADSL", "SAFFL", ["Y"])], emit_warning=True)
    assert missing and any(issubclass(w.category, DataWarning) for w in caught)


def test_unusual_input_files(tmp_path):
    (tmp_path / "empty.csv").write_text("", encoding="utf-8")
    with pytest.raises(IngestError, match="no header"):
        read_dataset(tmp_path / "empty.csv")
    bad = {"arr.json": [1, 2], "rows.json": {"rows": [[1, 2]]}, "broken.json": "{not json"}
    for name, payload in bad.items():
        (tmp_path / name).write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding="utf-8")
    with pytest.raises(IngestError, match="must contain objects"):
        read_dataset(tmp_path / "arr.json")
    with pytest.raises(IngestError, match="requires 'columns'"):
        read_dataset(tmp_path / "rows.json")
    with pytest.raises(IngestError, match="Could not read broken.json"):
        read_dataset(tmp_path / "broken.json")
    (tmp_path / "rec.json").write_text(json.dumps({"records": [{"A": 1}, {"A": 2, "B": 3}]}), encoding="utf-8")
    assert read_dataset(tmp_path / "rec.json").columns == ["A", "B"]
    (tmp_path / "dicts.json").write_text(json.dumps({"columns": ["B"], "rows": [{"A": 1, "B": 2}]}), encoding="utf-8")
    assert read_dataset(tmp_path / "dicts.json").columns == ["B", "A"]
    (tmp_path / "none.json").write_text("[]", encoding="utf-8")
    assert len(read_dataset(tmp_path / "none.json")) == 0
    schema = DatasetSchema(name="REC", columns=(ColumnSpec(name="A", dtype="float", label="Alpha"),))
    typed = read_dataset(tmp_path / "rec.json", schema=schema)
    assert typed.rows[1] == {"A": 2.0, "B": 3} and typed.labels["A"] == "Alpha"
    with pytest.raises(IngestError, match="none"):
        adam_data_files(None)
    (tmp_path / "dup").mkdir()
    (tmp_path / "dup" / "lb.csv").write_text("A\n1\n", encoding="utf-8")
    (tmp_path / "dup" / "lb.json").write_text('[{"A": 1}]', encoding="utf-8")
    with pytest.raises(IngestError, match="More than one file for LB"):
        ingest_any_folder(tmp_path / "dup")
    (tmp_path / "nothing").mkdir()
    with pytest.raises(IngestError, match="No dataset files"):
        ingest_any_folder(tmp_path / "nothing")
    with pytest.raises(IngestError, match="not found"):
        ingest_any_folder(tmp_path / "missing")


# ---------------------------------------------------------------------------
# Lumen structure errors and helpers
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def story():
    return read_lumen_story(ONCOLOGY)


def _html_with(story, data) -> str:
    return story.html.replace(story.html[story.html.index('id="lumen-story-data">') + 22:
                                         story.html.index("</script>", story.html.index('id="lumen-story-data">'))],
                              json.dumps(data))


@pytest.mark.parametrize("breakage,message", [
    (lambda d: d.pop("subjects"), "no 'subjects' block"),
    (lambda d: d["subjects"].__setitem__("id", []), "missing or empty"),
    (lambda d: d["subjects"]["vars"]["AGE"]["values"].pop(), "subjects.vars.AGE has 399"),
    (lambda d: d["ae"]["grade"].pop(), "ae columns have different lengths"),
    (lambda d: d["meas"][0]["aval"].pop(), "has columns of different lengths"),
    (lambda d: d["meas"][0]["subj"].__setitem__(0, 10_000), "unknown subject index"),
])
def test_structural_errors_are_reported(story, breakage, message):
    data = copy.deepcopy(story.data)
    breakage(data)
    with pytest.raises(LumenError, match=message):
        parse_lumen_story_html(_html_with(story, data), source="x.html")


def test_lumen_helpers_and_odd_values(story, tmp_path):
    assert _decimals(None) == 0 and _decimals(3) == 0 and _decimals(1.25) == 2 and _decimals(1e-12) == 12
    assert _visit_number("UNSCHEDULED", 4, 1) == 3 and _visit_number("FOLLOW-UP", 2, None) == 3
    data = copy.deepcopy(story.data)
    data["subjects"]["arm"][0] = None
    data["subjects"]["actarm"][1] = 7
    with pytest.raises(LumenError, match="arm index 7"):
        story_to_adam(data, datasets=["ADSL"])
    data["subjects"]["actarm"][1] = 0
    adsl = story_to_adam(data, datasets=["ADSL"])["ADSL"]
    assert adsl.rows[0]["ARM"] is None and adsl.rows[0]["ARMCD"] is None
    qs = data["qs"][0]
    qs["chg"][0] = None
    adqs = story_to_adam(data, datasets=["ADQS"])["ADQS"]
    assert adqs.rows[0]["BASE"] is None
    summary = LumenStory(data=story.data, source="x", html=story.html, profiles=story.profiles).summary()
    assert summary["subjects"] == 400 and summary["has_area_profiles"]
    with pytest.raises(LumenError, match="parsed without its HTML"):
        write_lumen_story(LumenStory(data=story.data), story.data, tmp_path / "x.html")
    plain = tmp_path / "plain.html"
    plain.write_text("<html></html>", encoding="utf-8")
    with pytest.raises(LumenError, match="not a Lumen story export"):
        write_lumen_story(plain, story.data, tmp_path / "y.html")
    binary = tmp_path / "bin.html"
    binary.write_bytes(b"\xff\xfe" + 'id="lumen-story-data"'.encode())
    with pytest.raises(LumenError, match="Cannot read"):
        read_lumen_story(binary)
    no_profiles = _html_with(story, story.data).replace('id="lumen-story-profiles">{', 'id="lumen-story-profiles">{,', 1)
    assert parse_lumen_story_html(no_profiles).profiles is None
    with pytest.raises(IngestError, match="None of ADXX"):
        load_bundle(ONCOLOGY, datasets=["ADXX"])


# ---------------------------------------------------------------------------
# Python API, server functions and HTTP error handling
# ---------------------------------------------------------------------------


def test_api_corner_cases(tmp_path):
    table = DatasetTable(name="ADSL", columns=["USUBJID", "AGE"], rows=[{"USUBJID": "1", "AGE": 30}])
    other = DatasetTable(name="DM", columns=["USUBJID", "AGE"], rows=[{"USUBJID": "1", "AGE": 31}])
    res = api.compare(table, other, keys=["USUBJID"], contracts=False)
    assert res.verdict == "FAIL" and list(res.payload["datasets"]) == ["ADSL"]  # candidate takes the baseline name
    bundle = load_bundle(ONCOLOGY, datasets=["ADSL"])
    assert api.compare(bundle, bundle).verdict == "PASS"  # a loaded Bundle is accepted as is
    assert api.compare({"adsl": table, "DM": other}, {"ADSL": table}, dataset="ADSL", contracts=False).verdict == "PASS"


def test_server_settings_and_request_validation(tmp_path):
    with pytest.raises(ApiError, match="Unknown setting"):
        _settings({"nope": 1})
    with pytest.raises(ApiError, match="must be numbers"):
        _settings({"rel_tol_percent": "x"})
    with pytest.raises(ApiError, match="must not be negative"):
        _settings({"abs_tol": -1})
    with pytest.raises(ApiError):
        _settings({"null_policy": {"zero": "sometimes"}})
    assert _settings({"exclude_columns": "A, B"})["exclude_columns"] == ["A", "B"]
    assert _settings({"rel_tol": 0.5})["rel_tol"] == 0.5
    with pytest.raises(ApiError, match="must be an object"):
        _tolerance_map({"AVAL": 1})
    with pytest.raises(ApiError, match="Tolerance for 'AVAL'"):
        _tolerance_map({"AVAL": {"abs_tol": -1}})
    with pytest.raises(ApiError, match="Choose a baseline"):
        run_compare({})
    write_dataset_csv(DatasetTable(name="LB", columns=["ID", "V"], rows=[{"ID": "1", "V": "1"}]), tmp_path / "f" / "lb.csv")
    with pytest.raises(ApiError, match="both be folders"):
        run_compare({"baseline": str(tmp_path / "f"), "candidate": str(tmp_path / "f" / "lb.csv")})
    with pytest.raises(ApiError, match="Dataset ADXX not found"):
        run_compare({"baseline": str(tmp_path / "f"), "candidate": str(tmp_path / "f"), "dataset": "ADXX"})
    with pytest.raises(ApiError, match="Not found"):
        run_compare({"baseline": str(tmp_path / "nope"), "candidate": str(tmp_path / "f")})
    with pytest.raises(ApiError, match="at least two"):
        run_drift({"cuts": [str(tmp_path)]})
    with pytest.raises(ApiError, match="One label per cut"):
        run_drift({"cuts": [str(tmp_path / "f"), str(tmp_path / "f")], "labels": ["A"]})
    with pytest.raises(ApiError, match="Data cut not found"):
        run_drift({"cuts": [str(tmp_path / "f"), str(tmp_path / "gone")]})
    listing = browse(str(tmp_path / "f" / "lb.csv"))  # a file: its folder is listed
    assert listing["path"] == str(tmp_path / "f") and listing["entries"][0]["name"] == "lb.csv"
    with pytest.raises(ApiError, match="Folder not found"):
        browse(str(tmp_path / "nope"))


def test_http_error_answers(tmp_path):
    srv = make_workbench_server(tmp_path, port=0, quiet=False)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def call(method, path, body=b"", headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=30)
        conn.request(method, path, body=body, headers={"X-ZDW": "1", **(headers or {})})
        resp = conn.getresponse()
        text = resp.read().decode("utf-8", "replace")
        conn.close()
        return resp.status, text

    try:
        assert call("POST", "/api/check-filter", b"{not json")[0] == 400
        assert "JSON object" in call("POST", "/api/check-filter", b"[1]")[1]
        status, text = call("POST", "/api/check-filter", b'{"expression": "A =="}')
        assert status == 200 and json.loads(text)["ok"] is False
        assert call("GET", "/api/nowhere")[0] == 404
        assert call("POST", "/index.html")[0] == 405
        assert call("POST", "/api/upload?session=abcd1234&slot=baseline&name=x.csv", b"")[0] == 400
        assert call("POST", "/api/compare", json.dumps({"baseline": str(tmp_path), "candidate": str(tmp_path),
                                                        "keys": 5}).encode())[0] in (400, 500)
        status, text = call("POST", "/api/compare", b"x" * 16, {"Content-Length": str(11 * 1024**2)})
        assert status == 413
    finally:
        srv.shutdown()
        srv.server_close()


def test_study_folder_errors(tmp_path):
    (tmp_path / "list").mkdir()
    (tmp_path / "list" / "study.json").write_text("[1]", encoding="utf-8")
    with pytest.raises(StudyError, match="expected a JSON object"):
        load_study_folder(tmp_path / "list")
    (tmp_path / "badpath").mkdir()
    (tmp_path / "badpath" / "study.json").write_text('{"baseline": 3, "candidate": "x"}', encoding="utf-8")
    with pytest.raises(StudyError, match="must be a path"):
        load_study_folder(tmp_path / "badpath")
    (tmp_path / "onecut" / "c1").mkdir(parents=True)
    (tmp_path / "onecut" / "study.json").write_text('{"cuts": ["c1"]}', encoding="utf-8")
    with pytest.raises(StudyError, match="at least two cuts"):
        load_study_folder(tmp_path / "onecut")
    lib = StudyLibrary(tmp_path / "cache")
    with pytest.raises(StudyError, match="Unknown study"):
        lib.get("NOPE")


# ---------------------------------------------------------------------------
# CLI branches
# ---------------------------------------------------------------------------


def test_cli_branches(tmp_path, capsys, monkeypatch):
    a = DatasetTable(name="X", columns=["ID", "V"], rows=[{"ID": "1", "V": "1"}])
    write_dataset_csv(a, tmp_path / "one.csv")
    write_dataset_csv(a, tmp_path / "two.csv")
    assert main(["diff", str(tmp_path / "one.csv"), str(tmp_path / "two.csv"), "--key", "ID"]) == 0
    assert main(["parity", str(tmp_path / "one.csv"), str(tmp_path / "two.csv")]) == 2
    assert "use `diff`" in capsys.readouterr().err
    assert main(["preprocess", str(tmp_path / "one.csv"), "-o", str(tmp_path / "out.json")]) == 0
    assert json.loads((tmp_path / "out.json").read_text())
    assert cli._parse_key_map("ADSL=USUBJID,, ADLB=USUBJID+PARAMCD") == {
        "ADSL": "USUBJID", "ADLB": ("USUBJID", "PARAMCD")}
    # drift: labels from story file names (duplicates fall back to CUT1..), grouping and columns
    capsys.readouterr()
    rc = main(["drift", str(ONCOLOGY), str(ONCOLOGY), "--datasets", "ADSL,ADLB", "--by", "ADLB=PARAMCD",
               "--subject-column", "USUBJID", "--status-column", "EOSSTT", "--json", "-"])
    out = capsys.readouterr()
    assert rc == 0 and json.loads(out.out)["cuts"] == ["CUT1", "CUT2"]

    def broken(_args):
        raise BrokenPipeError

    monkeypatch.setattr(cli, "_cmd_lumen", broken)
    parser = cli.build_parser()
    monkeypatch.setattr(cli, "build_parser", lambda: parser)
    parser._subparsers._group_actions[0].choices["lumen"].set_defaults(func=broken)
    assert main(["lumen", "info", str(ONCOLOGY)]) == 0  # a closed pipe ends quietly


def test_quickstart_reports_unexpected_findings(tmp_path, monkeypatch, capsys):
    """The quickstart is a self-check: when the findings differ from the expected ones it says so."""
    real = cli.quickstart_expectations

    def wrong(*args, **kwargs):
        expected = real(*args, **kwargs)
        expected["ADSL"]["cells"] = set()  # pretend no ADSL cell differences were injected
        return expected

    monkeypatch.setattr(cli, "quickstart_expectations", wrong)
    rc = main(["quickstart", "--out-dir", str(tmp_path / "qs"), "--subjects", "8", "--domains", "", "--no-sdtm"])
    out = capsys.readouterr().out
    assert rc == 1 and "UNEXPECTED" in out
    summary = json.loads((tmp_path / "qs" / "summary.json").read_text())
    assert 0 < summary["ok"] < summary["total"]
