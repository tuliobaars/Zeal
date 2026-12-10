# SPDX-License-Identifier: MIT
"""Route & command inventory: every REST endpoint and CLI subcommand is exercised at least once
(including error paths), so regressions anywhere in the public surface are caught."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from protocol_tracker import auth as A, cli, deliverables as D, server
from protocol_tracker.db import TrackerDatabase
from protocol_tracker.synthetic import synthetic_document


def call(db: TrackerDatabase, method: str, path: str, body: dict | None = None, **query: str) -> tuple[int, Any]:
    status, payload, _ = server.dispatch_api(db, method, path, {k: [v] for k, v in query.items()}, body)
    return status, payload


class TestApiInventory:
    def test_studies_and_milestones(self, db: TrackerDatabase) -> None:
        assert call(db, "POST", "/api/studies", {"profile_key": "oncology"})[0] == 201
        status, body = call(db, "POST", "/api/studies", {"study_code": "INV-1", "title": "Inventory",
                                                         "arms": [{"key": "a", "label": "A"}]})
        assert status == 201 and body["study"]["arms"][0]["key"] == "a"
        assert len(call(db, "GET", "/api/studies", area="Oncology", status="Active", q="onc")[1]["studies"]) == 1
        assert call(db, "GET", "/api/studies/INV-1")[1]["study"]["title"] == "Inventory"
        assert call(db, "PATCH", "/api/studies/INV-1", {"title": "Renamed"})[1]["study"]["title"] == "Renamed"
        assert call(db, "POST", "/api/studies/INV-1/milestones", {"code": "M1", "name": "Lock",
                                                                  "target_date": "2027-01-01"})[0] == 201
        assert [m["code"] for m in call(db, "GET", "/api/studies/INV-1/milestones")[1]["milestones"]] == ["M1"]
        status, body = call(db, "POST", "/api/studies/INV-1/populate", {"auto_spec": True})
        assert status == 201 and body["added"] > 0
        assert call(db, "GET", "/api/studies/INV-1/traceability")[1]["matrix"]
        assert call(db, "DELETE", "/api/studies/INV-1")[1]["deleted"] is True
        assert call(db, "GET", "/api/studies/INV-1")[0] == 404

    def test_catalog(self, db: TrackerDatabase) -> None:
        assert call(db, "GET", "/api/catalog", topic="Adverse Events", featured="1", limit="3")[0] == 200
        assert call(db, "GET", "/api/catalog/facets")[1]["total"] >= 180
        assert call(db, "GET", "/api/catalog/AET02")[1]["template"]["id"] == "AET02"
        assert call(db, "POST", "/api/catalog", {"id": "CUST9", "title": "Custom", "datasets": ["ADSL"]})[0] == 201
        assert call(db, "GET", "/api/catalog", limit="x")[0] == 400  # non-integer query parameter

    def test_deliverables_specs_history_exports(self, db: TrackerDatabase) -> None:
        call(db, "POST", "/api/studies", {"profile_key": "oncology"})
        sid = call(db, "GET", "/api/studies")[1]["studies"][0]["id"]
        assert call(db, "POST", "/api/deliverables", {"title": "x"})[0] == 400  # study required
        status, body = call(db, "POST", "/api/deliverables", {"study_id": sid, "from_template": True,
                                                             "template_id": "DMT01"})
        did = body["deliverable"]["id"]
        assert status == 201 and body["deliverable"]["has_spec"]
        assert call(db, "POST", "/api/deliverables", {"study_id": sid, "code": "P-1", "title": "Plain"})[0] == 201
        assert len(call(db, "GET", "/api/deliverables", study_id=str(sid), status="Not started", type="Table",
                        sort_by="code", sort_dir="desc")[1]["deliverables"]) == 2
        assert call(db, "GET", f"/api/deliverables/{did}")[1]["validation"]["score"] > 0
        assert call(db, "PATCH", f"/api/deliverables/{did}", {"notes": "n"})[1]["deliverable"]["notes"] == "n"
        assert call(db, "GET", f"/api/deliverables/{did}/spec")[1]["spec"] is not None
        assert call(db, "PUT", f"/api/deliverables/{did}/spec", {"population": "Safety Population",
                                                                  "datasets": ["ADSL"]})[0] == 200
        assert call(db, "PUT", f"/api/deliverables/{did}/spec", {"scaffold": True})[0] == 200
        assert "validation" in call(db, "GET", f"/api/deliverables/{did}/validate")[1]
        assert call(db, "DELETE", f"/api/deliverables/{did}/spec")[1]["deleted"] is True
        assert call(db, "POST", f"/api/deliverables/{did}/status", {"status": "In progress"})[0] == 200
        assert call(db, "GET", f"/api/deliverables/{did}/history", limit="5")[1]["history"]
        assert call(db, "DELETE", f"/api/deliverables/{did}")[1]["deleted"] is True
        assert call(db, "POST", f"/api/deliverables/{did}/restore")[1]["deliverable"]["deleted"] is False
        status, body = call(db, "POST", "/api/deliverables/import", {"study_id": sid, "csv": "Code,Title\nC-1,From CSV\n"})
        assert status == 200 and body["created"] == 1
        assert call(db, "POST", "/api/deliverables/import", {"csv": "x"})[0] == 400
        status, csv_text, headers = server.dispatch_api(db, "GET", "/api/deliverables/export.csv", {})
        assert status == 200 and csv_text.startswith("ID,Study ID,Code") and "text/csv" in headers["Content-Type"]
        assert call(db, "GET", "/api/dashboard", study_id=str(sid))[1]["total"] == 3
        assert call(db, "GET", "/api/audit", entity_type="deliverable", limit="3")[1]["audit_log"]
        assert call(db, "GET", "/api/snapshot", study_id=str(sid))[1]["study_filter"] == sid

    def test_unknown_and_malformed(self, db: TrackerDatabase) -> None:
        assert call(db, "GET", "/api/nope")[0] == 404
        assert call(db, "POST", "/api/deliverables/1/qc/teleport")[0] in (400, 404)
        assert call(db, "POST", "/api/qc/findings/1/teleport")[0] in (400, 404)
        assert call(db, "GET", "/api/studies/ACME-X/protocol-versions/abc")[0] in (400, 404)
        assert call(db, "POST", "/api/flags/resolve", {"ids": "1"})[0] == 400
        assert call(db, "GET", "/api/auth/me")[0] == 401


class TestCliInventory:
    @pytest.fixture
    def dbfile(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> str:
        path = str(tmp_path / "inv.db")
        assert cli.main(["--db", path, "seed", "--seed", "7"]) == 0
        capsys.readouterr()
        return path

    def run(self, capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str, str]:
        code = cli.main(list(args))
        out = capsys.readouterr()
        return code, out.out, out.err

    def test_v1_commands(self, dbfile: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        base = ["--db", dbfile]
        assert "ACME-ONC-301" in self.run(capsys, *base, "studies", "list")[1]
        assert json.loads(self.run(capsys, *base, "studies", "show", "ACME-ONC-301")[1])["study_code"] == "ACME-ONC-301"
        assert self.run(capsys, *base, "studies", "create", "--profile", "neurology")[0] == 0
        assert self.run(capsys, *base, "studies", "create", "--code", "CLI-9", "--title", "CLI study")[0] == 0
        code, _, err = self.run(capsys, *base, "studies", "create", "--code", "ONLY-CODE")
        assert code == 2 and "--profile or both" in err
        assert "AET02" in self.run(capsys, *base, "catalog", "list", "-q", "adverse", "--limit", "50")[1]
        assert json.loads(self.run(capsys, *base, "catalog", "show", "AET02")[1])["id"] == "AET02"
        assert json.loads(self.run(capsys, *base, "catalog", "facets")[1])["total"] >= 180
        assert "301-" in self.run(capsys, *base, "deliverables", "list", "--study", "ACME-ONC-301")[1]
        assert json.loads(self.run(capsys, *base, "deliverables", "history", "--id", "1", "--limit", "3")[1])
        csv_file = tmp_path / "in.csv"
        csv_file.write_text("Code,Title\nCSV-1,From file\n", encoding="utf-8")
        assert json.loads(self.run(capsys, *base, "deliverables", "import", "--study", "CLI-9",
                                   "--file", str(csv_file))[1])["created"] == 1
        assert json.loads(self.run(capsys, *base, "specs", "validate", "--study", "ACME-ONC-301")[1])["total_deliverables"]
        code, _, err = self.run(capsys, *base, "specs", "validate")
        assert code == 2 and "Specify --deliverable" in err
        assert json.loads(self.run(capsys, *base, "specs", "traceability", "--study", "ACME-ONC-301")[1])
        assert json.loads(self.run(capsys, *base, "dashboard")[1])["total"] > 0
        for fmt in ("json", "csv"):
            out = tmp_path / f"export.{fmt}"
            assert self.run(capsys, *base, "export", "--format", fmt, "--out", str(out), "--study", "ACME-ONC-301")[0] == 0
            assert out.stat().st_size > 100
        assert self.run(capsys, *base, "--json", "init")[0] == 0
        assert self.run(capsys, *base, "studies", "show", "NOPE-1")[0] == 2

    def test_multi_user_commands(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fast_passwords: None,
                                 capsys: pytest.CaptureFixture[str]) -> None:
        for var in ("PROTOCOL_TRACKER_PASSWORD", "PROTOCOL_TRACKER_USER", "PROTOCOL_TRACKER_NEW_PASSWORD"):
            monkeypatch.delenv(var, raising=False)
        monkeypatch.setattr("sys.stdin.isatty", lambda: False)
        db = str(tmp_path / "mu.db")
        assert self.run(capsys, "--db", db, "--json", "whoami")[1].count('"multi_user": false') == 1
        monkeypatch.setenv("PROTOCOL_TRACKER_NEW_PASSWORD", "lead-pass-123")
        assert self.run(capsys, "--db", db, "users", "bootstrap", "--username", "lead@x.test")[0] == 0
        monkeypatch.setenv("PROTOCOL_TRACKER_PASSWORD", "lead-pass-123")
        lead = ["--db", db, "--user", "lead@x.test"]
        monkeypatch.setenv("PROTOCOL_TRACKER_NEW_PASSWORD", "user-pass-123")
        for name, roles in (("p@x.test", "programmer"), ("v@x.test", "validator")):
            assert self.run(capsys, *lead, "users", "add", name, "--roles", roles)[0] == 0
        assert "v@x.test" in self.run(capsys, *lead, "users", "list")[1]
        assert json.loads(self.run(capsys, *lead, "users", "update", "v@x.test", "--roles", "validator,viewer")[1])["roles"] \
            == ["validator", "viewer"]
        assert self.run(capsys, *lead, "users", "update", "v@x.test", "--activate", "--deactivate")[0] == 2
        assert self.run(capsys, *lead, "users", "passwd", "p@x.test")[0] == 0  # lead reset
        for doc in ("acme_onc_402_protocol_v1.md", "acme_onc_402_sap_v1.md"):
            assert self.run(capsys, *lead, "protocol", "import", str(synthetic_document(doc)))[0] == 0
        with TrackerDatabase(db) as handle:
            D.update_deliverable(handle, 1, actor="lead@x.test", owner="p@x.test", qc_owner="v@x.test")
            D.transition_status(handle, 1, "In progress", actor="p@x.test")
        monkeypatch.setenv("PROTOCOL_TRACKER_PASSWORD", "user-pass-123")
        prog, val = ["--db", db, "--user", "p@x.test"], ["--db", db, "--user", "v@x.test"]
        assert self.run(capsys, *prog, "qc", "submit", "1")[0] == 0
        assert self.run(capsys, *val, "qc", "start", "1")[0] == 0
        finding = json.loads(self.run(capsys, *val, "qc", "finding", "1", "Label typo", "--severity", "minor")[1])
        assert "Blocker" in self.run(capsys, *val, "qc", "status", "1")[1]
        assert self.run(capsys, *val, "qc", "reject", "1", "--comment", "see finding")[0] == 0
        assert self.run(capsys, *prog, "qc", "resolve", str(finding["id"]), "fixed")[0] == 0
        assert self.run(capsys, *val, "qc", "verify", str(finding["id"]), "--reopen", "--comment", "not yet")[0] == 0
        assert self.run(capsys, *prog, "qc", "resolve", str(finding["id"]), "fixed now")[0] == 0
        assert self.run(capsys, *val, "qc", "verify", str(finding["id"]))[0] == 0
        assert self.run(capsys, *prog, "qc", "check", "1", "all", "pass")[0] == 2  # programmer cannot QC
        monkeypatch.setenv("PROTOCOL_TRACKER_NEW_PASSWORD", "changed-pass-9")
        assert self.run(capsys, *prog, "users", "passwd")[0] == 0  # self-service with current password
        with TrackerDatabase(db) as handle:
            assert A.authenticate(handle, "p@x.test", "changed-pass-9").username == "p@x.test"
