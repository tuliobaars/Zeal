# SPDX-License-Identifier: MIT
"""Acceptance criteria, one test (group) per criterion.

AC1  Import a synthetic v1 and v2 protocol (.md or .docx) into the tracker.
AC2  View the structured v1-vs-v2 diff with the impacted deliverables flagged.
AC3  A *different* validator must sign off before a deliverable closes as Done.
AC4  PostgreSQL 16 adapter: DDL and query parity with SQLite (offline always; live with a DSN).
AC5  `pytest -q` keeps all 55 original v1 tests, unmodified and passing.
AC6  The headless Playwright UI suite passes against the local server
     (see tests/test_ui_playwright.py::test_acceptance_against_cli_server_process).

These run on SQLite by default and on PostgreSQL with PROTOCOL_TRACKER_TEST_BACKEND=postgres.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any

import pytest

from protocol_tracker import auth as A, deliverables as D, protocol_diff as X, protocol_import as PI
from protocol_tracker import protocol_parser as P, protocol_versions as PV, qc as Q, studies as ST
from protocol_tracker.db import TrackerDatabase
from protocol_tracker.models import ConflictError, PermissionDeniedError
from protocol_tracker.storage import translate_sql
from protocol_tracker.storage.migrations import SCHEMA_DDL
from protocol_tracker.storage.sqlite_backend import SQLiteBackend
from protocol_tracker.synthetic import documents_for, synthetic_document

PROJECT = Path(__file__).resolve().parent.parent
V1_TEST_FILES = ("test_models_and_db.py", "test_catalog_and_studies.py", "test_deliverables_and_workflow.py",
                 "test_specs_and_validation.py", "test_seed_export_cli_server.py")
LEAD, PROG, VAL, VAL2, BOTH = "lead@acme.test", "prog@acme.test", "val@acme.test", "val2@acme.test", "both@acme.test"
PW = "acceptance-pass-1"


def load(db: TrackerDatabase, name: str, actor: str = "lead") -> dict[str, Any]:
    return PI.import_document(db, P.parse_file(synthetic_document(name)), actor=actor)


# ---- AC1 --------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("v1_fmt", "v2_fmt"), [("md", "md"), ("docx", "docx"), ("md", "docx")])
def test_ac1_import_synthetic_v1_and_v2(db: TrackerDatabase, v1_fmt: str, v2_fmt: str) -> None:
    reports = [load(db, f"acme_onc_402_{stem}.{fmt}")
               for stem, fmt in (("protocol_v1", v1_fmt), ("sap_v1", v1_fmt), ("protocol_v2", v2_fmt), ("sap_v2", v2_fmt))]
    assert all(r["changed"] for r in reports)
    study = ST.get_study(db, "ACME-ONC-402")
    assert (study.protocol_version, study.target_enrollment, study.allocation) == ("v2.0", 520, "2:1:1")
    assert [a.key for a in study.arms] == ["zlm_ct", "pbo_ct", "zlm"]
    codes = {d.code for d in D.list_deliverables(db, study_id=study.id)}
    assert {"T-14.2.1.1", "T-14.2.3", "F-14.2.2"} <= codes and len(codes) == 10
    assert [v.label for v in PV.list_versions(db, study.id, "protocol")] == ["v1.0", "v2.0"]
    assert [v.label for v in PV.list_versions(db, study.id, "sap")] == ["1.0", "2.0"]


# ---- AC2 --------------------------------------------------------------------------------------------

def test_ac2_structured_diff_with_impacted_deliverables_flagged(db: TrackerDatabase) -> None:
    for path in documents_for("v1"):
        load(db, path.name)
    started = {"T-14.1.1": ["In progress"], "T-14.3.1": ["In progress", "Ready for QC", "In QC", "Done"]}
    for code, steps in started.items():
        did = D.list_deliverables(db, query=code)[0].id
        for status in steps:
            D.transition_status(db, did, status)
    rep = load(db, "acme_onc_402_protocol_v2.docx")
    diff = rep["diff"]
    assert diff["label"] == "Protocol v1.0 -> v2.0"
    sections = {c["section"] for c in diff["changes"]}
    assert {"metadata", "arms", "endpoints", "milestones", "populations"} <= sections
    arm = next(c for c in diff["changes"] if c["section"] == "arms")
    assert (arm["change"], arm["key"], arm["level"]) == ("added", "zlm", "major")
    impact = {i["code"]: i for i in rep["impact"]}
    assert impact["T-14.1.1"]["flags"] == ["stale", "schedule"]          # in progress: rework + schedule
    assert impact["T-14.3.1"]["flags"] == ["stale", "reqc"]              # was Done: rework + re-QC
    assert impact["T-14.2.1"]["flags"] == ["schedule"]                   # not started: schedule only
    sap = load(db, "acme_onc_402_sap_v2.md")
    assert {c["key"]: c["level"] for c in sap["diff"]["changes"] if c["section"] == "shells"}["F-14.2.2"] == "removed"
    stored = PV.diff_versions(db, "ACME-ONC-402", document_type="sap")
    assert X.render_diff(stored["diff"], stored["impacts"]).count("IMPACT ON DELIVERABLES") == 1
    open_flags = {(f.deliverable_code, f.flag_type) for f in PV.list_flags(db)}
    assert {("T-14.3.1", "reqc"), ("T-14.3.1", "stale"), ("F-14.2.2", "removed")} <= open_flags


# ---- AC3 --------------------------------------------------------------------------------------------

@pytest.fixture
def team(db: TrackerDatabase, fast_passwords: None) -> tuple[TrackerDatabase, int]:
    A.bootstrap(db, username=LEAD, password=PW)
    for name, roles in ((PROG, ["programmer"]), (VAL, ["validator"]), (VAL2, ["validator"]),
                        (BOTH, ["programmer", "validator"])):
        A.create_user(db, actor=LEAD, username=name, password=PW, roles=roles)
    for path in documents_for("v1"):
        load(db, path.name, actor=LEAD)
    did = D.list_deliverables(db, query="T-14.1.1")[0].id
    D.update_deliverable(db, did, actor=LEAD, owner=PROG, qc_owner=VAL)
    D.transition_status(db, did, "In progress", actor=PROG)
    return db, did


def test_ac3_a_different_validator_must_sign_before_done(team: tuple[TrackerDatabase, int]) -> None:
    db, did = team
    # no route to Done without the workflow
    for attempt in (lambda: D.transition_status(db, did, "Done", actor=LEAD, force=True),
                    lambda: D.update_deliverable(db, did, actor=LEAD, status="Done", force_status=True)):
        with pytest.raises(PermissionDeniedError, match="QC sign-off workflow"):
            attempt()
    # one person cannot be owner and validator
    with pytest.raises(PermissionDeniedError, match="Separation of duties"):
        D.update_deliverable(db, did, actor=LEAD, owner=BOTH, qc_owner=BOTH)
    Q.submit(db, did, actor=PROG)
    with pytest.raises(PermissionDeniedError):
        Q.start(db, did, actor=PROG)                      # owner cannot QC own work
    with pytest.raises(PermissionDeniedError, match="assigned validator"):
        Q.start(db, did, actor=VAL2)                      # unassigned validator cannot either
    Q.start(db, did, actor=VAL)
    for item in Q.qc_status(db, did)["checklist"]:
        Q.check(db, did, item["item_key"], "pass", actor=VAL)
    with pytest.raises(PermissionDeniedError):
        Q.approve(db, did, actor=PROG)
    assert D.get_deliverable(db, did).status == "In QC"   # still open until the validator signs
    done = Q.approve(db, did, actor=VAL)
    assert done["status"] == "Done"
    signers = [(s["signer_role"], s["username"]) for s in done["signatures"]]
    assert signers == [("programmer", PROG), ("validator", VAL)] and PROG != VAL


def test_ac3_signer_cannot_validate_even_if_reassigned(team: tuple[TrackerDatabase, int]) -> None:
    db, _ = team
    did = D.list_deliverables(db, query="T-14.1.2")[0].id
    D.update_deliverable(db, did, actor=LEAD, owner=BOTH, qc_owner=VAL2)
    D.transition_status(db, did, "In progress", actor=BOTH)
    Q.submit(db, did, actor=BOTH)
    Q.start(db, did, actor=VAL2)
    db.execute("UPDATE deliverables SET owner = ?, qc_owner = ? WHERE id = ?", (PROG, BOTH, did))  # raw re-assignment
    for item in Q.qc_status(db, did)["checklist"]:
        Q.check(db, did, item["item_key"], "pass", actor=BOTH)
    with pytest.raises(ConflictError, match="programmer who signed cannot also validate"):
        Q.approve(db, did, actor=BOTH)


# ---- AC4 --------------------------------------------------------------------------------------------

_CREATE = re.compile(r"CREATE TABLE IF NOT EXISTS (\w+) \((.*?)\n\);", re.S)


def _ddl_columns(ddl: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for table, body in _CREATE.findall(ddl):
        out[table] = [ln.strip().split()[0] for ln in body.strip().splitlines()
                      if ln.strip() and not ln.strip().upper().startswith(("UNIQUE", "PRIMARY", "CONSTRAINT", "FOREIGN"))]
    return out


def test_ac4_postgres_ddl_parity_offline() -> None:
    lite = _ddl_columns("\n".join(SCHEMA_DDL["sqlite"]))
    pg = _ddl_columns("\n".join(SCHEMA_DDL["postgres"]))
    assert lite == pg and len(pg) == 15
    pg_ddl = "\n".join(SCHEMA_DDL["postgres"])
    assert "AUTOINCREMENT" not in pg_ddl and "COLLATE NOCASE" not in pg_ddl
    sqlite_ddl = "\n".join(SCHEMA_DDL["sqlite"])
    assert pg_ddl.count("GENERATED BY DEFAULT AS IDENTITY") == sqlite_ddl.count("AUTOINCREMENT") == 13  # 15 tables minus meta + catalog_templates (text keys)
    text_cols = re.findall(r"^\s+\w+ TEXT(.*)$", pg_ddl, re.M)
    assert text_cols and all(c.startswith(' COLLATE "C"') for c in text_cols)  # byte ordering like SQLite
    assert " REAL" not in pg_ddl  # 8-byte floats: DOUBLE PRECISION


class _Recorder(SQLiteBackend):
    def __init__(self) -> None:
        super().__init__(":memory:")
        self.sql: set[str] = set()

    def execute(self, sql: str, params: Any = ()) -> Any:
        self.sql.add(sql)
        return super().execute(sql, params)

    def executemany(self, sql: str, seq: Any) -> None:
        self.sql.add(sql)
        super().executemany(sql, seq)

    def insert_returning_id(self, sql: str, params: Any = (), *, id_column: str = "id") -> int:
        self.sql.add(sql)
        return super().insert_returning_id(sql, params, id_column=id_column)


def test_ac4_every_statement_of_the_full_workflow_is_portable(fast_passwords: None) -> None:
    """Run the complete workflow (imports, diffs, flags, users, QC sign-off) and translate every statement."""
    backend = _Recorder()
    db = TrackerDatabase(backend=backend)
    try:
        for path in documents_for("v1"):
            load(db, path.name)
        A.bootstrap(db, username=LEAD, password=PW)
        for name, roles in ((PROG, ["programmer"]), (VAL, ["validator"])):
            A.create_user(db, actor=LEAD, username=name, password=PW, roles=roles)
        token, _, _ = A.login(db, VAL, PW)
        A.resolve_session(db, token)
        did = D.list_deliverables(db, query="T-14.1.1")[0].id
        D.update_deliverable(db, did, actor=LEAD, owner=PROG, qc_owner=VAL)
        D.transition_status(db, did, "In progress", actor=PROG)
        Q.submit(db, did, actor=PROG)
        Q.start(db, did, actor=VAL)
        f = Q.raise_finding(db, did, actor=VAL, severity="minor", description="x")
        Q.reject(db, did, actor=VAL, comment="fix")
        Q.resolve_finding(db, f.id, actor=PROG, resolution="done")
        Q.submit(db, did, actor=PROG)
        Q.start(db, did, actor=VAL)
        Q.close_finding(db, f.id, actor=VAL)
        for item in Q.qc_status(db, did)["checklist"]:
            Q.check(db, did, item["item_key"], "pass", actor=VAL)
        Q.approve(db, did, actor=VAL)
        for path in documents_for("v2")[2:]:
            load(db, path.name, actor=LEAD)
        PV.diff_versions(db, "ACME-ONC-402", document_type="sap")
        flag = PV.list_flags(db)[0]
        PV.resolve_flags(db, [flag.id], actor=LEAD, note="ok")
        A.update_user(db, actor=LEAD, username=PROG, active=False)
        A.logout(db, token)
        from protocol_tracker import exporter
        exporter.build_snapshot(db, include_protocol_diffs=True)
    finally:
        db.close()
    assert len(backend.sql) > 75  # distinct statements: the lint must really have exercised the workflow
    for sql in sorted(backend.sql):
        translate_sql(sql)  # raises StorageBackendError for anything SQLite-only


def test_ac4_live_postgres_parity(db: TrackerDatabase, pg_dsn: str, pg_schema: str, fast_passwords: None) -> None:
    """Same acceptance scenario on SQLite and on a live PostgreSQL 16 schema: identical results."""
    def scenario(target: TrackerDatabase) -> dict[str, Any]:
        for path in documents_for("v1"):
            load(target, path.name)
        did = D.list_deliverables(target, query="T-14.3.1")[0].id
        for status in ("In progress", "Ready for QC"):
            D.transition_status(target, did, status)
        reports = [load(target, p.name) for p in documents_for("v2")[2:]]
        strip = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00")
        return json.loads(strip.sub("<ts>", json.dumps({
            "diffs": [r["diff"] for r in reports],
            "impact": [r["impact"] for r in reports],
            "flags": [f.to_dict() for f in PV.list_flags(target, status="all")],
            "versions": [v.to_dict() for v in PV.list_versions(target, "ACME-ONC-402")],
        }, sort_keys=True)))

    with TrackerDatabase(":memory:") as lite:
        expected = scenario(lite)
    with TrackerDatabase(pg_dsn, backend="postgres", schema=pg_schema) as pg:
        assert pg.dialect == "postgres" and pg.conn.info.server_version >= 160000
        actual = scenario(pg)
    for key in expected:
        assert actual[key] == expected[key], key


# ---- AC5 --------------------------------------------------------------------------------------------

def test_ac5_original_55_v1_tests_are_present_and_unmodified() -> None:
    out = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider",
                          *(f"tests/{f}" for f in V1_TEST_FILES)], cwd=PROJECT, capture_output=True, text=True)
    collected = [ln for ln in out.stdout.splitlines() if "::" in ln]
    assert len(collected) == 55, out.stdout[-500:]
    if shutil.which("git"):
        for name in V1_TEST_FILES:
            rel = f"tests/{name}"
            base = subprocess.run(["git", "log", "--format=%H", "--reverse", "--", rel], cwd=PROJECT,
                                  capture_output=True, text=True)
            first = (base.stdout.split() or [""])[0]
            if not first:
                pytest.skip("no git history available for the v1 baseline")
            original = subprocess.run(["git", "show", f"{first}:./{rel}"], cwd=PROJECT, capture_output=True)
            assert original.returncode == 0 and original.stdout == (PROJECT / rel).read_bytes(), f"{rel} was modified"
