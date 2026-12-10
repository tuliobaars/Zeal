# SPDX-License-Identifier: MIT
"""Tests for importing parsed Protocols/SAPs into studies, deliverables and specs (+ API/CLI)."""
from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest

from protocol_tracker.synthetic import SYNTHETIC_DIR

from protocol_tracker import cli, deliverables as D, protocol_import as PI, protocol_parser as PP, server
from protocol_tracker import specs as SP, studies as ST
from protocol_tracker.db import TrackerDatabase
from protocol_tracker.models import ConflictError, NotFoundError, ValidationError

FIXTURES = SYNTHETIC_DIR


def doc(name: str, ext: str = "md") -> PP.ParsedDocument:
    return PP.parse_file(FIXTURES / f"acme_onc_402_{name}.{ext}")


def imp(db: TrackerDatabase, name: str, ext: str = "md", **kw: object) -> dict:
    return PI.import_document(db, doc(name, ext), **kw)  # type: ignore[arg-type]


def state(db: TrackerDatabase) -> tuple:
    return db.revision(), db.table_counts()


class TestImportLifecycle:
    def test_protocol_then_sap_then_amendments(self, db: TrackerDatabase) -> None:
        r = imp(db, "protocol_v1", "docx")
        assert r["study"]["action"] == "created" and r["arms"]["added"] == ["zlm_ct", "pbo_ct"]
        assert r["milestones"]["created"] == ["FPI", "IA1", "DBL", "CSR"]
        st = ST.get_study(db, "ACME-ONC-402")
        assert (st.protocol_version, st.phase, st.allocation, st.target_enrollment) == ("v1.0", "Phase 3", "2:1", 450)
        assert st.primary_endpoint.startswith("Overall survival (OS)")

        r = imp(db, "sap_v1")
        assert r["deliverables"]["created"] == ["T-14.1.1", "T-14.1.2", "T-14.2.1", "T-14.2.2", "T-14.3.1",
                                                "F-14.2.1", "F-14.2.2", "L-16.2.7"]
        os_ = D.list_deliverables(db, study_id=st.id, query="T-14.2.1")[0]
        assert (os_.deliverable_type, os_.template_id, os_.topic, os_.milestone_code, os_.status) == (
            "Table", "TTET01", "Efficacy", "DBL", "Not started")
        spec = SP.get_spec_by_deliverable(db, os_.id)
        assert spec is not None
        assert (spec.population, spec.population_filter, spec.spec_version) == ("Intent-to-Treat Population", 'ITTFL == "Y"', "1.0")
        assert spec.datasets == ["ADTTE", "ADSL"] and spec.analysis_method.startswith("Stratified log-rank")
        assert SP.validate_study_specs(db, st.id)["valid_specs"] == 8

        r = imp(db, "protocol_v2", "docx")
        assert r["study"]["changed_fields"] == ["allocation", "protocol_version", "summary", "target_enrollment"]
        assert r["arms"] == {"added": ["zlm"], "updated": []}
        assert r["milestones"]["updated"] == ["IA1", "DBL", "CSR"]
        assert ST.get_study(db, st.id).target_enrollment == 520

        r = imp(db, "sap_v2")
        assert r["deliverables"]["created"] == ["T-14.2.1.1", "T-14.2.3"]
        assert r["deliverables"]["updated"] == ["T-14.3.1"]
        assert r["specs"]["updated"] == ["T-14.3.1"] and len(r["specs"]["unchanged"]) == 6
        assert r["not_in_document"] == ["F-14.2.2"]
        assert D.list_deliverables(db, study_id=st.id, query="F-14.2.2")  # reported, never deleted
        pp = SP.get_spec_by_deliverable(db, D.list_deliverables(db, study_id=st.id, query="T-14.2.1.1")[0].id)
        assert pp is not None and (pp.population_filter, pp.spec_version) == ('PPROTFL == "Y"', "2.0")
        unchanged = SP.get_spec_by_deliverable(db, os_.id)
        assert unchanged is not None and unchanged.spec_version == "1.0"  # spec_version = SAP version of last change
        custom = D.list_deliverables(db, study_id=st.id, query="T-14.2.3")[0]
        assert custom.template_id == "" and custom.topic == "General"

    @pytest.mark.parametrize("name", ["protocol_v1", "sap_v1"])
    def test_reimport_is_idempotent_across_formats(self, db: TrackerDatabase, name: str) -> None:
        if name == "sap_v1":
            imp(db, "protocol_v1")
        imp(db, name, "md")
        before = state(db)
        r = imp(db, name, "docx")
        assert r["changed"] is False and state(db) == before
        assert not r["deliverables"]["created"] and not r["deliverables"]["updated"]
        assert not r["specs"]["created"] and not r["specs"]["updated"]

    def test_dry_run_changes_nothing_and_predicts_real_run(self, db: TrackerDatabase) -> None:
        before = state(db)
        dry = imp(db, "protocol_v1", dry_run=True)
        assert dry["dry_run"] is True and state(db) == before
        with pytest.raises(NotFoundError):
            ST.get_study(db, "ACME-ONC-402")
        real = imp(db, "protocol_v1")
        for key in ("arms", "milestones", "deliverables", "specs", "not_in_document", "changed"):
            assert dry[key] == real[key], key
        dry_sap = imp(db, "sap_v1", dry_run=True)
        assert len(dry_sap["deliverables"]["created"]) == 8 and D.list_deliverables(db, query="T-14") == []

    def test_workflow_fields_survive_reimport(self, db: TrackerDatabase) -> None:
        imp(db, "protocol_v1")
        imp(db, "sap_v1")
        st = ST.get_study(db, "ACME-ONC-402")
        ae = D.list_deliverables(db, study_id=st.id, query="T-14.3.1")[0]
        D.update_deliverable(db, ae.id, owner="prog-01@example.com", qc_owner="qc-01@example.com",
                             priority="High", notes="manual note")
        D.transition_status(db, ae.id, "In progress")
        imp(db, "protocol_v2")
        imp(db, "sap_v2")
        after = D.get_deliverable(db, ae.id)
        assert after.title.startswith("Treatment-Emergent Adverse Events by System Organ Class")
        assert (after.status, after.owner, after.qc_owner, after.priority, after.notes) == (
            "In progress", "prog-01@example.com", "qc-01@example.com", "High", "manual note")

    def test_version_guards_and_force(self, db: TrackerDatabase) -> None:
        imp(db, "protocol_v2")
        with pytest.raises(ConflictError, match="older than study"):
            imp(db, "protocol_v1")
        imp(db, "sap_v2")
        with pytest.raises(ConflictError, match="SAP version 1.0 is older"):
            imp(db, "sap_v1")
        forced = imp(db, "protocol_v1", force=True)
        assert forced["study"]["protocol_version"] == "v1.0"

    def test_sap_mismatch_warning_and_sap_only_study_creation(self, db: TrackerDatabase) -> None:
        r = imp(db, "sap_v2")  # no protocol imported yet: study is created from SAP metadata
        assert r["study"]["action"] == "created" and r["study"]["protocol_version"] == "v2.0"
        imp(db, "protocol_v2")
        ST.update_study(db, "ACME-ONC-402", protocol_version="v3.0")
        r = imp(db, "sap_v2")
        assert any("based on protocol v2.0" in w and "v3.0" in w for w in r["warnings"])
        # a SAP references the protocol; it must never rewrite study metadata
        assert r["study"]["action"] == "unchanged" and ST.get_study(db, "ACME-ONC-402").protocol_version == "v3.0"

    def test_soft_deleted_outputs_are_skipped_not_resurrected(self, db: TrackerDatabase) -> None:
        imp(db, "protocol_v1")
        imp(db, "sap_v1")
        lst = D.list_deliverables(db, query="L-16.2.7")[0]
        D.delete_deliverable(db, lst.id)
        r = imp(db, "sap_v2")
        assert {"code": "L-16.2.7", "reason": "soft-deleted in tracker; restore it to re-import"} in r["deliverables"]["skipped"]
        assert D.get_deliverable(db, lst.id, include_deleted=True).deleted

    def test_failure_mid_import_rolls_back_everything(self, db: TrackerDatabase, monkeypatch: pytest.MonkeyPatch) -> None:
        imp(db, "protocol_v1")
        before = state(db)
        calls = {"n": 0}
        real_upsert = SP.upsert_spec

        def flaky(*args: object, **kwargs: object) -> object:
            calls["n"] += 1
            if calls["n"] == 4:
                raise ValidationError("boom on 4th spec")
            return real_upsert(*args, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(SP, "upsert_spec", flaky)
        with pytest.raises(ValidationError, match="boom"):
            imp(db, "sap_v1")
        assert state(db) == before and D.list_deliverables(db, query="T-14") == []

    def test_audit_provenance_and_study_override(self, db: TrackerDatabase) -> None:
        ST.register_study(db, study_code="ACME-ALT-1", title="Alt")
        d = doc("protocol_v1")
        r = PI.import_document(db, d, study_ref="ACME-ALT-1", actor="alice@example.com")
        assert any("differs from target study ACME-ALT-1" in w for w in r["warnings"])
        ev = db.list_audit(entity_type="study", entity_id=r["study"]["id"], action="document_import")
        assert len(ev) == 1 and ev[0].actor == "alice@example.com"
        assert ev[0].new_value["sha256"] == d.sha256 and ev[0].new_value["document_type"] == "protocol"

    def test_unknown_template_and_milestone_are_warnings(self, db: TrackerDatabase) -> None:
        imp(db, "protocol_v1")
        text = (FIXTURES / "acme_onc_402_sap_v1.md").read_text(encoding="utf-8")
        text = text.replace("| DST01 |", "| NOPE99 |").replace("| IA1 | Counts", "| XYZ | Counts")
        r = PI.import_document(db, PP.parse_markdown(text, source_name="edited.md"))
        joined = " ".join(r["warnings"])
        assert "template 'NOPE99' is not in the catalog" in joined
        assert "milestone 'XYZ' is not defined" in joined
        d1 = D.list_deliverables(db, query="T-14.1.1")[0]
        assert d1.template_id == "NOPE99" and d1.milestone_code == ""

    def test_document_without_code_needs_explicit_study(self, db: TrackerDatabase) -> None:
        with pytest.raises(ValidationError, match="no protocol number"):
            PI.import_document(db, PP.parse_markdown("# Protocol\n\nTitle: x\n"))


class TestProtocolApi:
    def test_parse_and_import_endpoints(self, db: TrackerDatabase) -> None:
        md = (FIXTURES / "acme_onc_402_protocol_v1.md").read_text(encoding="utf-8")
        status, body, _ = server.dispatch_api(db, "POST", "/api/protocols/parse", {}, {"filename": "p.md", "content": md})
        assert status == 200 and body["document"]["study_code"] == "ACME-ONC-402"
        assert body["document"]["populations"][0]["filter_expression"] == 'ITTFL == "Y"'

        docx = base64.b64encode((FIXTURES / "acme_onc_402_sap_v1.docx").read_bytes()).decode()
        status, body, _ = server.dispatch_api(db, "POST", "/api/protocols/parse", {}, {"filename": "s.docx", "content_base64": docx})
        assert status == 200 and len(body["document"]["shells"]) == 8

        status, body, _ = server.dispatch_api(db, "POST", "/api/protocols/import", {},
                                              {"filename": "p.md", "content": md, "dry_run": True})
        assert status == 200 and body["dry_run"] is True and body["study"]["action"] == "created"
        status, body, _ = server.dispatch_api(db, "POST", "/api/protocols/import", {}, {"filename": "p.md", "content": md})
        assert status == 200 and body["changed"] is True
        status, body, _ = server.dispatch_api(db, "POST", "/api/protocols/import", {},
                                              {"filename": "s.docx", "content_base64": docx, "actor": "web"})
        assert status == 200 and len(body["deliverables"]["created"]) == 8

    @pytest.mark.parametrize(
        ("payload", "message"),
        [
            ({"filename": "x.docx", "content_base64": "not base64!!"}, "not valid base64"),
            ({"filename": "x.md"}, "Provide the document"),
            ({"filename": "x.doc", "content_base64": base64.b64encode(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 8).decode()},
             "Legacy binary .doc"),
        ],
    )
    def test_bad_payloads(self, db: TrackerDatabase, payload: dict, message: str) -> None:
        status, body, _ = server.dispatch_api(db, "POST", "/api/protocols/parse", {}, payload)
        assert status == 400 and message in body["error"]

    def test_version_conflict_is_409(self, db: TrackerDatabase) -> None:
        v2 = (FIXTURES / "acme_onc_402_protocol_v2.md").read_text(encoding="utf-8")
        v1 = (FIXTURES / "acme_onc_402_protocol_v1.md").read_text(encoding="utf-8")
        server.dispatch_api(db, "POST", "/api/protocols/import", {}, {"filename": "v2.md", "content": v2})
        status, body, _ = server.dispatch_api(db, "POST", "/api/protocols/import", {}, {"filename": "v1.md", "content": v1})
        assert status == 409 and "older than study" in body["error"]


class TestProtocolCli:
    def test_parse_never_touches_a_database(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                            capsys: pytest.CaptureFixture[str]) -> None:
        monkeypatch.chdir(tmp_path)
        assert cli.main(["--json", "protocol", "parse", str(FIXTURES / "acme_onc_402_sap_v2.docx")]) == 0
        out = json.loads(capsys.readouterr().out)
        assert out["document_type"] == "sap" and len(out["shells"]) == 9
        assert list(tmp_path.iterdir()) == []  # no tracker.db created

    def test_import_flow(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        db_file = str(tmp_path / "t.db")
        base = ["--db", db_file]
        assert cli.main([*base, "protocol", "import", str(FIXTURES / "acme_onc_402_protocol_v2.md")]) == 0
        assert "Arms         added 3 (zlm_ct, pbo_ct, zlm)" in capsys.readouterr().out
        assert cli.main([*base, "--json", "protocol", "import", str(FIXTURES / "acme_onc_402_sap_v2.docx"), "--dry-run"]) == 0
        rep = json.loads(capsys.readouterr().out)
        assert rep["dry_run"] is True and len(rep["deliverables"]["created"]) == 9
        assert cli.main([*base, "protocol", "import", str(FIXTURES / "acme_onc_402_protocol_v1.md")]) == 2
        assert "older than study" in capsys.readouterr().err
        assert cli.main([*base, "protocol", "import", str(FIXTURES / "acme_onc_402_protocol_v1.md"), "--force"]) == 0
        assert "imported" in capsys.readouterr().out


class TestQuickstart:
    def test_quickstart_prepares_and_is_idempotent(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        db_file, html = str(tmp_path / "qs.db"), tmp_path / "qs.html"
        assert cli.main(["--db", db_file, "--json", "quickstart", "--no-serve", "--out", str(html)]) == 0
        first = json.loads(capsys.readouterr().out)
        assert first["seeded"] is True and len(first["studies"]) == 3 and first["catalog_templates"] >= 180
        assert html.exists() and html.stat().st_size > 20000
        assert all(s["deliverables"] > 0 for s in first["studies"])
        assert cli.main(["--db", db_file, "quickstart", "--no-serve", "--out", str(html)]) == 0
        text = capsys.readouterr().out
        assert "Existing data kept" in text and "ACME-ONC-301" in text and "Explore further" in text

    def test_quickstart_serves_after_preparing(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                               capsys: pytest.CaptureFixture[str]) -> None:
        served: dict[str, object] = {}

        class FakeServer:
            server_address = ("127.0.0.1", 54321)

            def serve_forever(self) -> None:
                served["studies"] = server.dispatch_api(served["db"], "GET", "/api/studies", {})[1]["studies"]  # type: ignore[arg-type]
                raise KeyboardInterrupt

            def server_close(self) -> None:
                served["closed"] = True

        def fake_create(db: TrackerDatabase, **kw: object) -> FakeServer:
            served["db"], served["kw"] = db, kw
            return FakeServer()

        monkeypatch.setattr(cli.SRV, "create_server", fake_create)
        assert cli.main(["--db", str(tmp_path / "s.db"), "quickstart", "--out", str(tmp_path / "s.html"), "--port", "0"]) == 0
        assert served["kw"] == {"host": "127.0.0.1", "port": 0} and served["closed"] is True
        assert len(served["studies"]) == 3  # type: ignore[arg-type]
        assert "listening offline at http://127.0.0.1:54321" in capsys.readouterr().out
