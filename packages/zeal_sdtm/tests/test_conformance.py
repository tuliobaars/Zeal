# SPDX-License-Identifier: MIT
"""SDTM conformance engine: every rule on clean and broken data, the report formats, the
check-sdtm / map-sdtm --conformance commands, and error resilience across the app."""
from __future__ import annotations

import csv
import dataclasses
import json
from pathlib import Path

import pytest

from zeal_sdtm import cli, conformance, fixtures, graph, runner, sdtm, server
from zeal_sdtm.conformance import ERROR, RULES, WARNING, check

RULE_IDS = [r.id for r in RULES]
WEB = Path(__file__).resolve().parents[1] / "web"


@pytest.fixture(scope="module")
def clean(raw_edc):
    """DM, AE, EX and LB mapped from the bundled raw EDC."""
    m = sdtm.map_raw_to_sdtm(raw_edc)
    return {d: m[d] for d in ("DM", "AE", "EX", "LB")}


@pytest.fixture(scope="module")
def clean_report(clean):
    return check(clean)


def _set(data, dom, col, i, value):
    t = data[dom].copy()
    vals = list(t[col])
    vals[i] = value
    t[col] = vals
    data[dom] = t


def _row(data, dom, pred):
    return next(i for i, r in enumerate(data[dom].rows()) if pred(r))


# ---- the catalog -----------------------------------------------------------------------------

def test_catalog_is_well_formed():
    assert len(RULE_IDS) == len(set(RULE_IDS)) == 34
    cat = conformance.rules_catalog()
    assert [r["id"] for r in cat] == RULE_IDS
    for r in cat:
        assert r["severity"] in (ERROR, WARNING) and r["title"] and r["category"]
        assert set(r["domains"]) <= set(conformance.DOMAINS)
        assert set(r["needs"]) <= set(conformance.DOMAINS)
    for d, req in conformance.REQUIRED.items():
        assert set(req) <= set(sdtm.sdtm_domain_spec(d)["vars"]), d


# ---- positive: clean data passes -------------------------------------------------------------

def test_mapped_raw_edc_passes(clean_report):
    r = clean_report
    assert r.ok and r.complete and r.errors == 0
    assert sorted(r.rules_run) == sorted(RULE_IDS) and not r.rules_skipped and not r.rule_errors
    assert r.datasets == {"DM": 24, "AE": 50, "EX": 86, "LB": 267}
    # the only findings: Expected DM reference variables the mapping does not derive yet
    assert {(f.rule, f.variable) for f in r.findings} == {
        ("ZC-STR-002", "RFXSTDTC"), ("ZC-STR-002", "RFXENDTC"), ("ZC-STR-002", "RFPENDTC")}
    assert all(f.severity == WARNING for f in r.findings)


def test_bundled_sdtm_passes(sdtm_data):
    r = check(sdtm_data)
    assert r.ok and r.complete and r.findings == []
    assert set(r.rules_skipped) == {rid for rid in RULE_IDS if rid.startswith("ZC-LB-")}  # no LB bundled
    assert all(v == "no LB dataset" for v in r.rules_skipped.values())


def test_check_raw_edc_maps_then_checks(raw_edc, clean_report):
    report, mapped = conformance.check_raw_edc(raw_edc)
    assert report.summary() == clean_report.summary()
    assert {"DM", "AE", "EX", "LB", "SUPPDM"} <= set(mapped)


# ---- negative: each rule catches what it is about --------------------------------------------

def _break(rule_id, d):
    """Mutate the clean datasets ``d`` (a dict of copies) so that ``rule_id`` fires."""
    dm, ae, lb = d["DM"], d["AE"], d["LB"]
    s0001 = dm["USUBJID"][0]
    if rule_id == "ZC-STR-001":
        d["AE"] = ae.drop(["AETERM"])
    elif rule_id == "ZC-STR-002":
        d["AE"] = ae.drop(["AESEV"])
    elif rule_id == "ZC-STR-003":
        _set(d, "AE", "AEDECOD", 0, None)
    elif rule_id == "ZC-STR-004":
        _set(d, "LB", "DOMAIN", 0, "LX")
    elif rule_id == "ZC-STR-005":
        _set(d, "EX", "EXSEQ", 0, 1.5)
    elif rule_id == "ZC-KEY-001":
        assert lb["USUBJID"][1] == lb["USUBJID"][0]
        _set(d, "LB", "LBSEQ", 1, lb["LBSEQ"][0])
    elif rule_id == "ZC-KEY-002":
        _set(d, "AE", "STUDYID", 0, "OTHER-STUDY")
    elif rule_id == "ZC-ISO-001":
        _set(d, "AE", "AESTDTC", 0, "2025-02-30")
    elif rule_id == "ZC-ISO-002":
        _set(d, "DM", "RFSTDTC", 0, "2025-01")
    elif rule_id == "ZC-DAT-001":
        _set(d, "AE", "AESTDTC", 0, "2025-03-10")
        _set(d, "AE", "AEENDTC", 0, "2025-03-09")
    elif rule_id == "ZC-DAT-002":
        _set(d, "EX", "EXENDTC", 0, "2025-01-24")
    elif rule_id == "ZC-DAT-003":
        _set(d, "DM", "RFENDTC", 0, "2025-01-01")
    elif rule_id == "ZC-DAT-004":
        _set(d, "DM", "RFICDTC", 0, "2025-02-01")
    elif rule_id == "ZC-DAT-005":
        _set(d, "DM", "DTHDTC", 0, "2025-01-20")
        _set(d, "DM", "DTHFL", 0, "Y")
    elif rule_id == "ZC-DAT-006":
        _set(d, "EX", "EXSTDTC", 0, "2025-01-20")
    elif rule_id == "ZC-DAT-007":
        _set(d, "DM", "RFSTDTC", 0, "2025-01-26")
    elif rule_id == "ZC-DY-001":
        _set(d, "AE", "AESTDY", 0, 0)
        _set(d, "LB", "LBDY", 0, 5)
    elif rule_id == "ZC-CT-001":
        _set(d, "DM", "SEX", 0, "Male")
    elif rule_id == "ZC-CT-002":
        _set(d, "LB", "LBTEST", 0, "ALT (renamed)")
    elif rule_id == "ZC-XD-001":
        _set(d, "AE", "USUBJID", 0, "NOBODY")
    elif rule_id == "ZC-XD-002":
        untreated = dm["USUBJID"][_row(d, "DM", lambda r: r["ACTARMCD"] == "SCRNFAIL")]
        _set(d, "EX", "USUBJID", 0, untreated)
    elif rule_id == "ZC-XD-003":
        d["EX"] = d["EX"].filter(lambda r: r["USUBJID"] != s0001)
    elif rule_id == "ZC-AE-001":
        i = _row(d, "AE", lambda r: r["AESDTH"] == "Y")
        _set(d, "AE", "AESER", i, "N")
    elif rule_id == "ZC-AE-002":
        _set(d, "AE", "AEOUT", _row(d, "AE", lambda r: r["AESDTH"] == "N"), "FATAL")
    elif rule_id == "ZC-AE-003":
        u = ae["USUBJID"][_row(d, "AE", lambda r: r["AESDTH"] == "Y")]
        _set(d, "DM", "DTHFL", _row(d, "DM", lambda r: r["USUBJID"] == u), None)
    elif rule_id == "ZC-AE-004":
        _set(d, "AE", "AESER", _row(d, "AE", lambda r: r["AESER"] == "N"), "Y")
    elif rule_id == "ZC-AE-005":
        _set(d, "DM", "DTHFL", 0, "Y")
    elif rule_id == "ZC-EX-001":
        _set(d, "EX", "EXDOSE", 0, -5)
        _set(d, "EX", "EXDOSU", 1, None)
    elif rule_id == "ZC-DM-001":
        _set(d, "DM", "AGE", 0, 38.5)
    elif rule_id == "ZC-LB-001":
        _set(d, "LB", "LBORRES", 0, None)
    elif rule_id == "ZC-LB-002":
        _set(d, "LB", "LBSTRESN", 0, 27.0)
    elif rule_id == "ZC-LB-003":
        b = _row(d, "LB", lambda r: r["LBBLFL"] == "Y")
        key = (lb["USUBJID"][b], lb["LBTESTCD"][b])
        j = _row(d, "LB", lambda r: (r["USUBJID"], r["LBTESTCD"]) == key and r["LBBLFL"] != "Y")
        _set(d, "LB", "LBBLFL", j, "Y")
    elif rule_id == "ZC-LB-004":
        _set(d, "LB", "LBNRIND", _row(d, "LB", lambda r: r["LBNRIND"] == "NORMAL"), "HIGH")
    elif rule_id == "ZC-LB-005":
        _set(d, "LB", "LBREASND", _row(d, "LB", lambda r: r["LBSTAT"] == "NOT DONE"), None)
    else:
        raise AssertionError(f"no negative case for {rule_id}")


@pytest.mark.parametrize("rule_id", RULE_IDS)
def test_each_rule_fires_on_broken_data(clean, clean_report, rule_id):
    rule = next(r for r in RULES if r.id == rule_id)
    assert not [f for f in clean_report.findings if f.rule == rule_id and rule_id != "ZC-STR-002"]
    d = dict(clean)
    _break(rule_id, d)
    report = check(d)
    hits = [f for f in report.findings if f.rule == rule_id]
    baseline = [f for f in clean_report.findings if f.rule == rule_id]
    assert len(hits) > len(baseline), report.to_text()
    assert all(f.severity == rule.severity for f in hits)
    assert report.complete, report.rule_errors
    assert report.ok == (rule.severity == WARNING and report.errors == 0)
    for f in hits:
        assert f.domain in rule.domains and f.message
        if f.record is not None:
            assert 1 <= f.record <= d[f.domain].nrows


def test_findings_point_at_the_record(clean):
    d = dict(clean)
    _set(d, "AE", "AESTDTC", 3, "2025-02-30")
    f = next(f for f in check(d, rules=["ZC-ISO-001"]).findings)
    row = d["AE"].row(3)
    assert (f.record, f.usubjid, f.seq, f.variable, f.value) == (4, row["USUBJID"], row["AESEQ"], "AESTDTC", "2025-02-30")
    assert "day 30 does not exist in 2025-02" in f.message


def test_study_day_rule_accepts_missing_days_for_partial_dates(clean):
    d = dict(clean)
    _set(d, "AE", "AESTDTC", 0, "2025-03")
    _set(d, "AE", "AESTDY", 0, None)
    assert not check(d, rules=["ZC-DY-001"]).findings
    _set(d, "AE", "AESTDY", 0, 12)
    [f] = check(d, rules=["ZC-DY-001"]).findings
    assert "gives None" in f.message


# ---- report formats --------------------------------------------------------------------------

@pytest.fixture(scope="module")
def broken_report(clean):
    d = dict(clean)
    _set(d, "AE", "AESTDTC", 0, "2025-02-30")
    _set(d, "DM", "SEX", 1, "Male")
    _set(d, "LB", "LBNRIND", 0, "HIGH")
    return check(d)


def test_report_counts_and_summary(broken_report):
    r = broken_report
    assert not r.ok and r.complete
    # the invalid date is reported, and so is the study day that no longer matches it
    assert r.errors == 3 and r.warnings == 4
    assert {f.rule for f in r.findings if f.severity == ERROR} == {"ZC-ISO-001", "ZC-DY-001", "ZC-CT-001"}
    s = r.summary()
    assert s["errors"] == 3 and s["rules_run"] == 34 and s["by_rule"]["ZC-ISO-001"] == {"severity": ERROR, "count": 1, "domains": ["AE"]}


def test_report_text_json_csv(broken_report, tmp_path):
    r = broken_report
    text = r.to_text()
    assert text.startswith("SDTM conformance: FAIL - 3 error(s), 4 warning(s)")
    assert "ERROR   ZC-CT-001" in text and "WARNING ZC-LB-004" in text
    assert text.index("ERROR   ZC-") < text.index("WARNING ZC-")
    doc = json.loads(r.to_json())
    assert doc["summary"]["ok"] is False and len(doc["findings"]) == 7
    assert set(doc) == {"summary", "findings", "rules_skipped", "rule_errors", "input_problems", "truncated"}
    rows = list(csv.DictReader(r.to_csv().splitlines()))
    assert len(rows) == 7 and rows[0].keys() == {"rule", "severity", "domain", "record", "usubjid", "seq", "variable", "value", "message"}
    for name in ("r.json", "r.csv", "sub/r.txt"):
        p = r.write(tmp_path / name)
        assert p.is_file()
    assert json.loads((tmp_path / "r.json").read_text())["summary"]["errors"] == 3
    assert (tmp_path / "sub" / "r.txt").read_text() == text
    assert (tmp_path / "r.csv").read_text().startswith("rule,severity")


# ---- resilience: the engine never raises -----------------------------------------------------

def test_a_failing_rule_is_reported_and_the_others_run(clean, monkeypatch):
    def boom(ctx):
        raise ZeroDivisionError("division by zero")
        yield  # pragma: no cover

    broken = [dataclasses.replace(r, check=boom) if r.id == "ZC-AE-001" else r for r in RULES]
    monkeypatch.setattr(conformance, "RULES", broken)
    report = check(clean)
    assert "ZC-AE-001" in report.rule_errors and "ZeroDivisionError: division by zero" in report.rule_errors["ZC-AE-001"]
    assert len(report.rules_run) == 33 and not report.complete and report.ok
    assert "INCOMPLETE" in report.to_text() and "ZC-AE-001: ZeroDivisionError" in report.to_text()


def test_inputs_that_are_not_tables(clean):
    report = check({"DM": "not a table", "AE": clean["AE"], "lb": None, "XX": 5})
    assert report.input_problems == ["DM is not a table (str); it was not checked", "LB is not a table (NoneType); it was not checked"]
    assert not report.complete and report.datasets == {"AE": 50}
    assert report.rules_skipped["ZC-XD-001"] == "needs DM"
    assert check(None).findings == [] and check({}).rules_run == []
    assert check({}).rules_skipped["ZC-STR-001"] == "no DM / AE / EX / LB dataset"


def test_missing_domains_and_variables_skip_rules(clean):
    ae_only = check({"AE": clean["AE"].drop(["AEOUT"])})
    assert ae_only.rules_skipped["ZC-AE-002"] == "needs AE.AEOUT"
    assert ae_only.rules_skipped["ZC-AE-003"] == "needs DM"
    assert ae_only.rules_skipped["ZC-LB-001"] == "no LB dataset"
    assert "ZC-AE-001" in ae_only.rules_run and ae_only.complete
    assert "Skipped rules:" in ae_only.to_text()


def test_rule_and_domain_selection(clean):
    r = check(clean, rules=["zc-iso-001", "ZC-NOPE-9"], domains=["ae", "lb"])
    assert r.rules_run == ["ZC-ISO-001"] and r.datasets == {"AE": 50, "LB": 267}
    assert r.input_problems == ["unknown rule ZC-NOPE-9"] and not r.complete


def test_garbage_values_become_findings_not_crashes(clean):
    d = dict(clean)
    garbage = [{"a": 1}, [1, 2], 12345, float("nan"), True, b"bytes", "   ", object()]
    for i, g in enumerate(garbage):
        for dom, col in (("DM", "AGE"), ("DM", "RFSTDTC"), ("AE", "AESTDTC"), ("AE", "AESER"), ("AE", "AESTDY"),
                         ("EX", "EXDOSE"), ("EX", "EXSEQ"), ("LB", "LBSTRESN"), ("LB", "LBDTC"), ("LB", "USUBJID")):
            _set(d, dom, col, i, g)
    report = check(d)
    assert report.complete, report.rule_errors
    assert report.errors > 20
    report.to_json(), report.to_csv(), report.to_text()


def test_findings_are_truncated_per_rule(clean):
    d = dict(clean)
    d["LB"] = d["LB"].assign(DOMAIN=["XX"] * d["LB"].nrows)
    r = check(d, rules=["ZC-STR-004"], max_findings=5)
    assert len(r.findings) == 5 and r.truncated == {"ZC-STR-004": 262}
    assert "(+ 262 more not listed)" in r.to_text(examples=5)


def test_check_folder(tmp_path, clean):
    assert conformance.check_folder(fixtures.SDTM_DIR).ok
    missing = conformance.check_folder(tmp_path / "nope")
    assert missing.input_problems == [f"SDTM folder not found: {tmp_path / 'nope'}"] and not missing.complete
    empty = conformance.check_folder(tmp_path)
    assert empty.input_problems and "no dm.csv" in empty.input_problems[0]
    for d, t in clean.items():
        t.to_csv(tmp_path / f"{d.lower()}.csv")
    (tmp_path / "ex.csv").write_bytes(b"\xff\xfe\x00broken")
    r = conformance.check_folder(tmp_path)
    assert any(p.startswith("ex.csv could not be read") for p in r.input_problems)
    assert set(r.datasets) == {"DM", "AE", "LB"} and not r.complete


def _broken_lb_raw(tmp_path):
    raw = tmp_path / "raw"
    fixtures.write_raw_edc_fixtures(raw)
    p = raw / "raw_lb.csv"
    rows = list(csv.reader(p.open()))
    rows[1][rows[0].index("VISIT_NUM")] = "second"
    csv.writer(p.open("w", newline="")).writerows(rows)
    return raw


def test_mapping_failures_become_findings(tmp_path):
    raw = fixtures.read_raw_edc_fixtures(_broken_lb_raw(tmp_path))
    with pytest.raises(sdtm.BlockError, match="invalid VISIT_NUM"):
        sdtm.map_raw_to_sdtm(raw)
    errors: dict[str, str] = {}
    mapped = sdtm.map_raw_to_sdtm(raw, errors=errors)
    assert set(errors) == {"LB"} and "invalid VISIT_NUM" in errors["LB"] and "LB" not in mapped and "AE" in mapped
    report, _ = conformance.check_raw_edc(raw)
    assert report.findings[0].rule == "ZC-MAP-001" and report.findings[0].domain == "LB"
    assert not report.ok and report.rules_skipped["ZC-LB-001"] == "no LB dataset"


def test_map_without_validation_skips_the_validators(raw_edc, monkeypatch):
    def reject(data):
        raise sdtm.BlockError("LB rejected by its validator")

    monkeypatch.setattr(sdtm, "validate_lb", reject)
    with pytest.raises(sdtm.BlockError, match="LB rejected"):
        sdtm.map_raw_to_sdtm(raw_edc)
    unvalidated = sdtm.map_raw_to_sdtm(raw_edc, validate=False)
    assert unvalidated["LB"].nrows == 267
    errors: dict[str, str] = {}
    resilient = sdtm.map_raw_to_sdtm(raw_edc, errors=errors)
    assert errors == {"LB": "LB rejected by its validator"} and "LB" not in resilient and "EX" in resilient


# ---- CLI -------------------------------------------------------------------------------------

def test_cli_check_sdtm_default_passes(capsys):
    assert cli.main(["check-sdtm"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("SDTM conformance: PASS - 0 error(s), 3 warning(s)")
    assert cli.main(["check-sdtm", "--fail-on", "warning"]) == 1
    capsys.readouterr()
    assert cli.main(["check-sdtm", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["summary"]["warnings"] == 3


def test_cli_check_sdtm_folder_formats_and_exit_codes(tmp_path, capsys, clean):
    d = dict(clean)
    _set(d, "AE", "AESTDTC", 0, "2025-02-30")
    folder = tmp_path / "sdtm"
    folder.mkdir()
    for name, t in d.items():
        t.to_csv(folder / f"{name.lower()}.csv")
    assert cli.main(["check-sdtm", "--sdtm", str(folder), "--format", "csv", "--output", str(tmp_path / "rep.json")]) == 1
    out = capsys.readouterr().out
    assert out.startswith("rule,severity") and "ZC-ISO-001,ERROR,AE,1," in out
    assert json.loads((tmp_path / "rep.json").read_text())["summary"]["errors"] == 2  # ISO-001 + DY-001
    assert cli.main(["check-sdtm", "--sdtm", str(folder), "--fail-on", "never"]) == 0
    capsys.readouterr()
    assert cli.main(["check-sdtm", "--sdtm", str(folder), "--rules", "ZC-DAT-001,ZC-CT-001"]) == 0
    assert "Rules: 2 run" in capsys.readouterr().out
    assert cli.main(["check-sdtm", "--sdtm", str(folder), "--domains", "DM"]) == 0
    capsys.readouterr()


def test_cli_check_sdtm_bad_inputs_fail_cleanly(tmp_path, capsys):
    assert cli.main(["check-sdtm", "--sdtm", str(tmp_path / "nope")]) == 1
    assert "input problem: SDTM folder not found" in capsys.readouterr().out
    assert cli.main(["check-sdtm", "--raw-edc", str(tmp_path / "nope")]) == 1
    assert "input problem:" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        cli.main(["check-sdtm", "--sdtm", "a", "--raw-edc", "b"])  # one source at a time
    capsys.readouterr()


def test_cli_list_rules(capsys):
    assert cli.main(["check-sdtm", "--list-rules"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 34 and lines[0].startswith("ZC-STR-001  ERROR")


def test_cli_map_sdtm_conformance(tmp_path, capsys):
    assert cli.main(["map-sdtm", "--output", str(tmp_path / "ok"), "--conformance"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "ok" and out["conformance"]["errors"] == 0 and out["conformance"]["warnings"] == 3
    assert (tmp_path / "ok" / "conformance.json").is_file() and (tmp_path / "ok" / "conformance.txt").is_file()

    raw = _broken_lb_raw(tmp_path)
    assert cli.main(["map-sdtm", "--input", str(raw), "--output", str(tmp_path / "bad"), "--conformance"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "errors" and "LB" not in out["domains"] and "AE" in out["domains"]
    rep = json.loads((tmp_path / "bad" / "conformance.json").read_text())
    assert rep["findings"][0]["rule"] == "ZC-MAP-001"
    # without --conformance the first invalid domain stops the command with a clean error
    assert cli.main(["map-sdtm", "--input", str(raw), "--output", str(tmp_path / "bad2")]) == 2
    assert capsys.readouterr().err.startswith("error: ")


def test_cli_unexpected_errors_exit_3(monkeypatch, capsys):
    def boom(*args, **kwargs):
        raise ZeroDivisionError("nope")

    monkeypatch.setattr(conformance, "check_raw_edc", boom)
    assert cli.main(["check-sdtm"]) == 3
    err = capsys.readouterr().err
    assert "internal error in 'check-sdtm': ZeroDivisionError: nope (set ZEAL_DEBUG=1" in err and "Traceback" not in err
    monkeypatch.setenv("ZEAL_DEBUG", "1")
    assert cli.main(["check-sdtm"]) == 3
    assert "Traceback" in capsys.readouterr().err


# ---- resilience elsewhere in the app ---------------------------------------------------------

def test_runner_contains_unexpected_block_failures(raw_edc, monkeypatch):
    from zeal_sdtm import blocks

    b = blocks.all_blocks()["sdtm.validate_ae"]

    def boom(data):
        raise ZeroDivisionError("division by zero")

    monkeypatch.setattr(b, "impl", boom)
    g = graph.sdtm_study_graph()
    res = runner.run(g, raw_edc)
    nodes = res.status["nodes"]
    bad = [n for n in g["nodes"] if n.get("fn") == "sdtm.validate_ae"][0]["id"]
    assert nodes[bad]["state"] == "error" and nodes[bad]["internal"] is True
    assert "internal error in sdtm.validate_ae: ZeroDivisionError" in nodes[bad]["error"]
    dm_nodes = [n["id"] for n in g["nodes"] if n.get("fn", "").endswith(("dm_from_raw", "validate_dm"))]
    assert all(nodes[i]["state"] == "ok" for i in dm_nodes)  # the DM lane is not affected
    assert res.status["code_python"]


def _invoke(handler_cls, method, path, body=b""):
    import io

    raw = (f"{method} {path} HTTP/1.1\r\nHost: localhost\r\nContent-Length: {len(body)}\r\n"
           "Content-Type: application/json\r\n\r\n").encode() + body

    class _Sock:
        def __init__(self):
            self.r, self.w = io.BytesIO(raw), io.BytesIO()

        def makefile(self, mode, *a, **k):
            return self.r if "r" in mode else self.w

        def sendall(self, data):
            self.w.write(data)

    s = _Sock()
    handler_cls(s, ("127.0.0.1", 0), None)
    head, _, payload = s.w.getvalue().partition(b"\r\n\r\n")
    return int(head.split(b" ", 2)[1]), payload


def test_server_answers_500_instead_of_dying(monkeypatch):
    state = server.RuntimeState()
    handler = server.make_handler(state)
    monkeypatch.setattr(state, "config_payload", lambda *a, **k: 1 / 0)
    code, body = _invoke(handler, "GET", "/api/config")
    assert code == 500 and "ZeroDivisionError" in json.loads(body)["error"]
    monkeypatch.setattr(state, "run_payload", lambda body: int(None))
    code, body = _invoke(handler, "POST", "/api/run", b'{"graph": {}}')
    assert code == 400  # bad request bodies (TypeError / ValueError / KeyError) stay 400
    code, body = _invoke(handler, "POST", "/api/run", b'{not json')
    assert code == 400
    monkeypatch.setattr(state, "run_payload", lambda body: 1 / 0)
    code, body = _invoke(handler, "POST", "/api/run", b'{"graph": {}}')
    assert code == 500 and "ZeroDivisionError" in json.loads(body)["error"]
    code, _ = _invoke(handler, "GET", "/")  # still serving
    assert code == 200


def test_server_starts_with_broken_data(tmp_path):
    state = server.RuntimeState(raw_edc_dir=tmp_path / "missing", sdtm_dir=tmp_path / "missing_sdtm")
    assert "RAW_EDC" in state.data_errors and state.raw_edc == {} and state.mapped_sdtm == {}
    assert state.config_payload()["data_errors"]["RAW_EDC"]
    state = server.RuntimeState(raw_edc_dir=_broken_lb_raw(tmp_path))
    assert set(state.data_errors) == {"LB"} and "DM" in state.mapped_sdtm and "LB" not in state.mapped_sdtm


# ---- table striping --------------------------------------------------------------------------

def test_tables_are_zebra_striped():
    board = (WEB / "zeal_board.css").read_text(encoding="utf-8")
    canvas = (WEB / "zeal_canvas.css").read_text(encoding="utf-8")
    assert ".zb-table tbody tr:nth-child(even) td" in board and ".zb-table tbody tr:hover td" in board
    assert ".zeal-df tbody tr:nth-child(even) td" in canvas
    html = server.build_offline_html()
    assert "tr:nth-child(even)" in html
