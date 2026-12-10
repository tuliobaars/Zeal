# SPDX-License-Identifier: MIT
"""Security & audit tests for multi-user auth, role enforcement and the dual-signature QC workflow."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable
from urllib.request import Request, urlopen
from urllib.error import HTTPError

import pytest

from protocol_tracker import auth as A, cli, deliverables as D, protocol_import as PI, protocol_parser as P
from protocol_tracker import protocol_versions as PV, qc as Q, seed, server, specs as SP, studies as ST
from protocol_tracker.db import TrackerDatabase
from protocol_tracker.models import (
    AuthenticationError,
    ConflictError,
    PermissionDeniedError,
    ValidationError,
)
from protocol_tracker.synthetic import synthetic_document

LEAD, PROG, PROG2, VAL, VAL2, BOTH = (
    "lead@acme.test", "prog@acme.test", "prog2@acme.test", "val@acme.test", "val2@acme.test", "both@acme.test")
PW = "correct-horse-1"


class Team:
    def __init__(self, db: TrackerDatabase) -> None:
        self.db = db
        A.bootstrap(db, username=LEAD, password=PW)
        for name, roles in ((PROG, ["programmer"]), (PROG2, ["programmer"]), (VAL, ["validator"]),
                            (VAL2, ["validator"]), (BOTH, ["programmer", "validator"])):
            A.create_user(db, actor=LEAD, username=name, password=PW, roles=roles)
        for doc in ("protocol_v1.md", "sap_v1.md"):
            PI.import_document(db, P.parse_file(synthetic_document(f"acme_onc_402_{doc}")), actor=LEAD)
        self.did = self.code("T-14.1.1")
        D.update_deliverable(db, self.did, actor=LEAD, owner=PROG, qc_owner=VAL)
        D.transition_status(db, self.did, "In progress", actor=PROG)

    def code(self, code: str) -> int:
        return D.list_deliverables(self.db, query=code)[0].id

    def status(self, did: int | None = None) -> str:
        return D.get_deliverable(self.db, did or self.did).status

    def to_in_qc(self, did: int | None = None) -> None:
        Q.submit(self.db, did or self.did, actor=PROG)
        Q.start(self.db, did or self.did, actor=VAL)

    def pass_all(self, did: int | None = None) -> None:
        for item in Q.qc_status(self.db, did or self.did)["checklist"]:
            Q.check(self.db, did or self.did, item["item_key"], "pass", actor=VAL)


@pytest.fixture
def team(db: TrackerDatabase, fast_passwords: None) -> Team:
    return Team(db)


def denied(fn: Callable[[], Any], exc: type[Exception] = PermissionDeniedError, match: str | None = None) -> str:
    with pytest.raises(exc, match=match) as info:
        fn()
    return str(info.value)


# ---- mode, users, credentials -----------------------------------------------------------------------

class TestUsersAndCredentials:
    def test_single_user_mode_until_bootstrap(self, db: TrackerDatabase, fast_passwords: None) -> None:
        assert A.multi_user_enabled(db) is False
        assert A.require(db, "anyone", "study.write") is None  # v1 behaviour
        lead = A.bootstrap(db, username=LEAD, password=PW, display_name="Lead")
        assert lead.roles == ["lead"] and A.multi_user_enabled(db)
        denied(lambda: A.bootstrap(db, username="x@acme.test", password=PW), ConflictError, "already enabled")
        denied(lambda: A.require(db, "anyone", "read"), match="not an active user")
        events = db.list_audit(action="multi_user_enabled")
        assert len(events) == 1 and events[0].new_value == {"first_lead": LEAD}

    def test_password_storage_and_policy(self, team: Team) -> None:
        row = team.db.query_one("SELECT password_hash FROM users WHERE username = ?", (PROG,))
        assert row["password_hash"].startswith("pbkdf2_sha256$1000$") and PW not in row["password_hash"]
        assert A.verify_password(PW, row["password_hash"]) and not A.verify_password(PW + "x", row["password_hash"])
        denied(lambda: A.create_user(team.db, actor=LEAD, username="short@x.test", password="short", roles=["programmer"]),
               ValidationError, "at least 10")
        denied(lambda: A.create_user(team.db, actor=LEAD, username="same-as-pass", password="same-as-pass",
                                     roles=["programmer"]), ValidationError, "differ from the username")
        denied(lambda: A.create_user(team.db, actor=LEAD, username="PROG@ACME.TEST", password=PW, roles=["programmer"]),
               ConflictError, "already exists")
        denied(lambda: A.create_user(team.db, actor=LEAD, username="x@x.test", password=PW, roles=["admin"]),
               ValidationError, "Unknown role")
        denied(lambda: A.create_user(team.db, actor=LEAD, username="bad name!", password=PW, roles=["lead"]),
               ValidationError, "Username")
        denied(lambda: A.create_user(team.db, actor=PROG, username="x@x.test", password=PW, roles=["lead"]),
               match="users.manage")

    def test_last_lead_is_protected_and_deactivation_revokes_access(self, team: Team) -> None:
        denied(lambda: A.update_user(team.db, actor=LEAD, username=LEAD, active=False), ConflictError, "last active lead")
        denied(lambda: A.update_user(team.db, actor=LEAD, username=LEAD, roles=["programmer"]), ConflictError)
        token, _, _ = A.login(team.db, PROG2, PW)
        A.update_user(team.db, actor=LEAD, username=PROG2, active=False)
        denied(lambda: A.resolve_session(team.db, token), AuthenticationError, "invalid|deactivated")
        denied(lambda: A.login(team.db, PROG2, PW), AuthenticationError, "deactivated")
        denied(lambda: A.require(team.db, PROG2, "read"), match="not an active user")
        A.update_user(team.db, actor=LEAD, username=PROG2, active=True)
        denied(lambda: A.resolve_session(team.db, token), AuthenticationError)  # old sessions stay revoked
        assert A.login(team.db, PROG2, PW)[1].username == PROG2

    def test_sessions_are_hashed_revocable_and_expire(self, team: Team) -> None:
        token, user, expires = A.login(team.db, VAL, PW)
        assert token.startswith("ptk_") and user.username == VAL and expires > user.created_at
        assert team.db.query_one("SELECT COUNT(*) AS n FROM auth_sessions WHERE token_hash = ?", (token,))["n"] == 0
        assert A.resolve_session(team.db, token).username == VAL
        denied(lambda: A.resolve_session(team.db, token + "x"), AuthenticationError)
        denied(lambda: A.resolve_session(team.db, ""), AuthenticationError, "required")
        team.db.execute("UPDATE auth_sessions SET expires_at = '2000-01-01T00:00:00+00:00'")
        denied(lambda: A.resolve_session(team.db, token), AuthenticationError, "expired")
        token2, _, _ = A.login(team.db, VAL, PW)
        A.logout(team.db, token2)
        denied(lambda: A.resolve_session(team.db, token2), AuthenticationError, "signed out")

    def test_failed_logins_are_audited_and_lock_the_account(self, team: Team) -> None:
        denied(lambda: A.login(team.db, "ghost@acme.test", PW), AuthenticationError, "Invalid username or password")
        for _ in range(A.MAX_FAILED_LOGINS):
            denied(lambda: A.login(team.db, PROG, "wrong-password"), AuthenticationError, "Invalid username or password")
        denied(lambda: A.login(team.db, PROG, PW), AuthenticationError, "locked")  # right password, still locked
        reasons = [e.detail for e in team.db.list_audit(action="login_failed")]
        assert "unknown user" in reasons and "account locked" in reasons
        assert any("(account locked)" in r for r in reasons)
        team.db.execute("UPDATE users SET locked_until = '2000-01-01T00:00:00+00:00' WHERE username = ?", (PROG,))
        assert A.login(team.db, PROG, PW)[1].username == PROG

    def test_password_changes(self, team: Team) -> None:
        token, _, _ = A.login(team.db, PROG, PW)
        denied(lambda: A.set_password(team.db, actor=PROG, username=PROG, new_password="new-password-9"),
               AuthenticationError, "Current password")
        A.set_password(team.db, actor=PROG, username=PROG, new_password="new-password-9", current_password=PW)
        denied(lambda: A.resolve_session(team.db, token), AuthenticationError)  # sessions revoked
        denied(lambda: A.set_password(team.db, actor=VAL, username=PROG, new_password="hijack-pass-1"),
               match="users.manage")
        A.set_password(team.db, actor=LEAD, username=PROG, new_password="reset-by-lead-1")
        assert A.login(team.db, PROG, "reset-by-lead-1")[1].username == PROG
        lead_change = lambda: A.set_password(team.db, actor=LEAD, username=LEAD, new_password="other-pass-123")  # noqa: E731
        denied(lead_change, AuthenticationError, "Current password")  # no self-reset without the current password


# ---- role enforcement -------------------------------------------------------------------------------

class TestRoleEnforcement:
    def test_lead_only_operations(self, team: Team) -> None:
        doc = P.parse_file(synthetic_document("acme_onc_402_sap_v2.md"))
        for who in (PROG, VAL):
            denied(lambda who=who: PI.import_document(team.db, doc, actor=who), match="protocol.import")
            denied(lambda who=who: ST.register_study(team.db, study_code="X-1", title="x", actor=who), match="study.write")
            denied(lambda who=who: D.create_deliverable(team.db, "ACME-ONC-402", code="N-1", title="n", actor=who),
                   match="deliverable.create")
            denied(lambda who=who: D.delete_deliverable(team.db, team.did, actor=who), match="deliverable.delete")
            denied(lambda who=who: D.import_csv(team.db, "ACME-ONC-402", "Code,Title\nX-9,x\n", actor=who))
        denied(lambda: ST.register_study(team.db, study_code="X-1", title="x", actor="system"), match="not an active user")

    def test_owner_may_edit_but_not_assign(self, team: Team) -> None:
        D.update_deliverable(team.db, team.did, actor=PROG, notes="programming notes")
        SP.upsert_spec(team.db, team.did, actor=PROG, population="Intent-to-Treat Population", datasets=["ADSL"],
                       analysis_method="Counts")
        denied(lambda: D.update_deliverable(team.db, team.did, actor=PROG, qc_owner=VAL2), match="deliverable.assign")
        denied(lambda: D.update_deliverable(team.db, team.did, actor=PROG2, notes="not mine"), match="deliverable.edit")
        denied(lambda: SP.upsert_spec(team.db, team.did, actor=VAL, population="x"), match="spec.write")
        denied(lambda: D.transition_status(team.db, team.did, "Blocked", actor=PROG2), match="deliverable.status")

    def test_assignment_rules(self, team: Team) -> None:
        did = team.code("T-14.1.2")
        denied(lambda: D.update_deliverable(team.db, did, actor=LEAD, owner=VAL), ValidationError, "programmer role")
        denied(lambda: D.update_deliverable(team.db, did, actor=LEAD, qc_owner=PROG), ValidationError, "validator role")
        denied(lambda: D.update_deliverable(team.db, did, actor=LEAD, owner="nobody@acme.test"), ValidationError)
        denied(lambda: D.update_deliverable(team.db, did, actor=LEAD, owner=BOTH, qc_owner=BOTH),
               match="Separation of duties")
        D.update_deliverable(team.db, did, actor=LEAD, owner=BOTH, qc_owner=VAL2)
        denied(lambda: D.update_deliverable(team.db, did, actor=LEAD, qc_owner=BOTH), match="Separation of duties")

    def test_flag_resolution_by_owner_or_lead_only(self, team: Team) -> None:
        PI.import_document(team.db, P.parse_file(synthetic_document("acme_onc_402_protocol_v2.md")), actor=LEAD)
        flag = PV.list_flags(team.db, deliverable_id=team.did)[0]
        denied(lambda: PV.resolve_flags(team.db, [flag.id], actor=VAL), match="flags.resolve")
        assert PV.resolve_flags(team.db, [flag.id], actor=PROG)[0].status == "resolved"

    def test_seeding_is_refused_in_multi_user_mode(self, team: Team) -> None:
        denied(lambda: seed.seed_database(team.db), match="single-user mode")


# ---- QC workflow & the dual-signature gate ----------------------------------------------------------

class TestQCWorkflow:
    def test_happy_path_dual_signature(self, team: Team) -> None:
        st = Q.submit(team.db, team.did, actor=PROG)
        assert (st["status"], st["cycle"]) == ("Ready for QC", 1)
        st = Q.start(team.db, team.did, actor=VAL)
        assert st["status"] == "In QC" and [i["item_key"] for i in st["checklist"]] == [
            "spec_match", "shell_match", "numbers_verified", "log_clean", "arms_order"]
        team.pass_all()
        st = Q.qc_status(team.db, team.did, username=VAL)
        assert st["gate_blockers"] == [] and "approve" in st["actions"]
        st = Q.approve(team.db, team.did, actor=VAL)
        assert st["status"] == "Done"
        sigs = st["signatures"]
        assert [(s["signer_role"], s["username"], s["cycle"], s["status"]) for s in sigs] == [
            ("programmer", PROG, 1, "valid"), ("validator", VAL, 1, "valid")]
        assert sigs[0]["content_hash"] == sigs[1]["content_hash"] and sigs[0]["meaning"] == Q.PROGRAMMER_MEANING
        actions = [e.action for e in reversed(team.db.list_audit(entity_type="deliverable", entity_id=team.did))]
        for expected in ("qc_signature", "status_transition", "qc_check"):
            assert expected in actions
        assert actions.count("qc_signature") == 2
        done = [e for e in team.db.list_audit(entity_type="deliverable", entity_id=team.did, action="status_transition")
                if e.new_value == "Done"][0]
        assert done.actor == VAL and "signatures #" in done.detail

    @pytest.mark.parametrize("how", ["transition", "forced_transition", "update", "forced_update"])
    def test_done_cannot_be_reached_directly(self, team: Team, how: str) -> None:
        team.to_in_qc()
        team.pass_all()
        calls = {
            "transition": lambda: D.transition_status(team.db, team.did, "Done", actor=LEAD),
            "forced_transition": lambda: D.transition_status(team.db, team.did, "Done", actor=LEAD, force=True),
            "update": lambda: D.update_deliverable(team.db, team.did, actor=LEAD, status="Done"),
            "forced_update": lambda: D.update_deliverable(team.db, team.did, actor=LEAD, status="Done", force_status=True),
        }
        denied(calls[how], match="QC sign-off workflow")
        assert team.status() == "In QC"

    def test_other_bypass_routes(self, team: Team) -> None:
        denied(lambda: D.transition_status(team.db, team.did, "Ready for QC", actor=PROG), match="QC sign-off")
        denied(lambda: D.create_deliverable(team.db, "ACME-ONC-402", code="N-2", title="n", status="Done", actor=LEAD),
               match="cannot start in 'Done'")
        res = D.import_csv(team.db, "ACME-ONC-402", "Code,Title,Status\nT-14.1.2,Demo,Done\n", actor=LEAD)
        assert res["updated"] == 0 and "QC sign-off workflow" in res["errors"][0]["error"]
        assert D.get_deliverable(team.db, team.code("T-14.1.2")).status == "Not started"

    def test_separation_of_duties(self, team: Team) -> None:
        denied(lambda: Q.submit(team.db, team.did, actor=VAL), match="Only the owner")
        denied(lambda: Q.submit(team.db, team.did, actor=LEAD), match="Only the owner")
        Q.submit(team.db, team.did, actor=PROG)
        denied(lambda: Q.start(team.db, team.did, actor=PROG), match="validator role")
        denied(lambda: Q.start(team.db, team.did, actor=VAL2), match="Only the assigned validator")
        Q.start(team.db, team.did, actor=VAL)
        team.pass_all()
        denied(lambda: Q.approve(team.db, team.did, actor=VAL2), match="Only the assigned validator")
        denied(lambda: Q.approve(team.db, team.did, actor=LEAD), match="validator role")
        # The programmer who signed is re-assigned as validator by a lead (BOTH signs, then swaps roles):
        did = team.code("T-14.1.2")
        D.update_deliverable(team.db, did, actor=LEAD, owner=BOTH, qc_owner=VAL2)
        D.transition_status(team.db, did, "In progress", actor=BOTH)
        Q.submit(team.db, did, actor=BOTH)
        Q.start(team.db, did, actor=VAL2)
        team.db.execute("UPDATE deliverables SET owner = ?, qc_owner = ? WHERE id = ?", (PROG2, BOTH, did))
        for item in Q.qc_status(team.db, did)["checklist"]:
            Q.check(team.db, did, item["item_key"], "pass", actor=BOTH)
        msg = denied(lambda: Q.approve(team.db, did, actor=BOTH), ConflictError)
        assert "programmer who signed cannot also validate" in msg

    def test_sod_holds_even_for_legacy_or_raw_edited_assignments(self, team: Team) -> None:
        did = team.code("T-14.1.2")
        D.update_deliverable(team.db, did, actor=LEAD, owner=BOTH, qc_owner=VAL2)
        D.transition_status(team.db, did, "In progress", actor=BOTH)
        Q.submit(team.db, did, actor=BOTH)
        # bypass the assignment rules (legacy data / direct database edit): owner == validator
        team.db.execute("UPDATE deliverables SET qc_owner = ? WHERE id = ?", (BOTH, did))
        denied(lambda: Q.start(team.db, did, actor=BOTH), match="Separation of duties")
        assert Q.qc_status(team.db, did, username=BOTH)["actions"] == []

    def test_gate_blockers(self, team: Team) -> None:
        team.to_in_qc()
        msg = denied(lambda: Q.approve(team.db, team.did, actor=VAL), ConflictError)
        assert "checklist items not yet checked" in msg
        team.pass_all()
        Q.check(team.db, team.did, "log_clean", "fail", actor=VAL, comment="WARNING in log")
        assert "checklist items failed: log_clean" in denied(lambda: Q.approve(team.db, team.did, actor=VAL), ConflictError)
        denied(lambda: Q.check(team.db, team.did, "log_clean", "fail", actor=VAL), ValidationError, "needs a comment")
        Q.check(team.db, team.did, "log_clean", "na", actor=VAL)
        f = Q.raise_finding(team.db, team.did, actor=VAL, severity="major", description="Wrong denominator")
        assert "not closed: #%d (open)" % f.id in denied(lambda: Q.approve(team.db, team.did, actor=VAL), ConflictError)
        D.update_deliverable(team.db, team.did, actor=PROG, title="Participant Disposition (edited)")
        msg = denied(lambda: Q.approve(team.db, team.did, actor=VAL), ConflictError)
        assert "changed after the programmer signed" in msg

    def test_reject_rework_and_findings_lifecycle(self, team: Team) -> None:
        team.to_in_qc()
        f = Q.raise_finding(team.db, team.did, actor=VAL, severity="minor", description="Typo in footnote")
        denied(lambda: Q.resolve_finding(team.db, f.id, actor=VAL, resolution="x"), match="Only the owner")
        denied(lambda: Q.reject(team.db, team.did, actor=VAL, comment=""), ValidationError)
        st = Q.reject(team.db, team.did, actor=VAL, comment="See finding")
        assert st["status"] == "QC issues" and st["signatures"][0]["status"] == "superseded"
        denied(lambda: Q.submit(team.db, team.did, actor=PROG), ConflictError, "Resolve open QC finding")
        Q.resolve_finding(team.db, f.id, actor=PROG, resolution="Fixed")
        st = Q.submit(team.db, team.did, actor=PROG)
        assert st["cycle"] == 2
        Q.start(team.db, team.did, actor=VAL)
        team.pass_all()
        assert "(resolved)" in denied(lambda: Q.approve(team.db, team.did, actor=VAL), ConflictError)
        Q.close_finding(team.db, f.id, actor=VAL, reopen=True, comment="still there")
        assert Q.get_finding(team.db, f.id).status == "open"
        Q.resolve_finding(team.db, f.id, actor=PROG, resolution="Really fixed")
        Q.close_finding(team.db, f.id, actor=VAL)
        assert Q.approve(team.db, team.did, actor=VAL)["status"] == "Done"
        D.transition_status(team.db, team.did, "In progress", actor=PROG)  # reopening is allowed
        assert Q.submit(team.db, team.did, actor=PROG)["cycle"] == 3

    def test_protocol_change_during_qc_blocks_approval(self, team: Team) -> None:
        team.to_in_qc()
        team.pass_all()
        PI.import_document(team.db, P.parse_file(synthetic_document("acme_onc_402_protocol_v2.md")), actor=LEAD)
        assert {f.flag_type for f in PV.list_flags(team.db, deliverable_id=team.did)} >= {"stale", "reqc"}
        assert "open 'stale' impact flag" in denied(lambda: Q.approve(team.db, team.did, actor=VAL), ConflictError)
        D.transition_status(team.db, team.did, "In progress", actor=PROG)
        Q.submit(team.db, team.did, actor=PROG)  # resubmission clears 'stale'
        Q.start(team.db, team.did, actor=VAL)
        team.pass_all()
        Q.approve(team.db, team.did, actor=VAL)  # approval clears 'reqc'
        assert [f for f in PV.list_flags(team.db, deliverable_id=team.did) if f.flag_type in ("stale", "reqc")] == []

    def test_checklist_templates(self) -> None:
        keys = lambda t, lvl="Code review": [k for k, _ in Q.checklist_template(t, lvl)]  # noqa: E731
        assert "sort_vars" in keys("Listing") and "axes_legend" in keys("Graph")
        assert {"derivations", "attributes"} <= set(keys("Dataset"))
        assert "double_programming" in keys("Table", "Independent programming")

    def test_qc_requires_multi_user_mode(self, db: TrackerDatabase) -> None:
        denied(lambda: Q.submit(db, 1, actor="x"), ValidationError, "multi-user mode")


# ---- API --------------------------------------------------------------------------------------------

def call(db: TrackerDatabase, method: str, path: str, body: dict | None = None, token: str | None = None,
         query: dict | None = None) -> tuple[int, Any]:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    status, payload, _ = server.dispatch_api(db, method, path, query or {}, body, headers=headers)
    return status, payload


class TestApiAuth:
    def test_single_user_api_is_unchanged(self, db: TrackerDatabase) -> None:
        status, body = call(db, "GET", "/api/auth/status")
        assert status == 200 and body == {"multi_user": False, "bootstrap_available": True, "user": None}
        assert call(db, "GET", "/api/studies")[0] == 200

    def test_bootstrap_login_and_bearer(self, db: TrackerDatabase, fast_passwords: None) -> None:
        status, body = call(db, "POST", "/api/auth/bootstrap", {"username": LEAD, "password": PW})
        assert status == 201 and body["user"]["roles"] == ["lead"]
        lead_token = body["token"]
        assert call(db, "POST", "/api/auth/bootstrap", {"username": "x@x.test", "password": PW})[0] == 409
        status, body = call(db, "GET", "/api/health")
        assert body == {"ok": True, "backend": db.dialect, "multi_user": True, "auth_required": True}
        for path in ("/api/snapshot", "/api/studies", "/api/users", "/api/deliverables"):
            assert call(db, "GET", path)[0] == 401, path
        assert call(db, "GET", "/api/studies", token="ptk_forged")[0] == 401
        assert call(db, "GET", "/api/studies", token=lead_token)[0] == 200
        assert call(db, "POST", "/api/auth/login", {"username": LEAD, "password": "nope"})[0] == 401
        status, body = call(db, "GET", "/api/auth/status", token=lead_token)
        assert body["user"]["username"] == LEAD
        assert call(db, "POST", "/api/auth/logout", token=lead_token)[0] == 200
        assert call(db, "GET", "/api/studies", token=lead_token)[0] == 401

    def test_roles_spoofing_and_audit_over_api(self, team: Team) -> None:
        tok = {u: A.login(team.db, u, PW)[0] for u in (LEAD, PROG, VAL)}
        status, body = call(team.db, "POST", "/api/users", {"username": "n@acme.test", "password": PW,
                                                             "roles": ["validator"]}, token=tok[PROG])
        assert status == 403 and "users.manage" in body["error"]
        status, body = call(team.db, "POST", f"/api/deliverables/{team.did}/status",
                            {"status": "Blocked", "actor": LEAD}, token=tok[PROG])
        assert status == 403 and "cannot act on behalf of" in body["error"]
        denials = team.db.list_audit(action="access_denied")
        assert {e.actor for e in denials} == {PROG} and len(denials) == 2
        status, body = call(team.db, "POST", f"/api/deliverables/{team.did}/status", {"status": "Done"}, token=tok[LEAD])
        assert status == 403 and "QC sign-off workflow" in body["error"]
        status, body = call(team.db, "POST", "/api/users", {"username": "n@acme.test", "password": PW,
                                                             "roles": ["validator"]}, token=tok[LEAD])
        assert status == 201
        status, body = call(team.db, "GET", "/api/users", token=tok[VAL])
        assert status == 200 and all("password" not in json.dumps(u) for u in body["users"])

    def test_qc_flow_over_api(self, team: Team) -> None:
        tok = {u: A.login(team.db, u, PW)[0] for u in (PROG, VAL)}
        base = f"/api/deliverables/{team.did}/qc"
        status, body = call(team.db, "GET", base, token=tok[PROG])
        assert status == 200 and body["qc"]["actions"] == ["submit"]
        assert call(team.db, "POST", base + "/submit", token=tok[VAL])[0] == 403
        assert call(team.db, "POST", base + "/submit", token=tok[PROG])[0] == 200
        status, body = call(team.db, "POST", base + "/start", token=tok[VAL])
        assert status == 200 and body["qc"]["status"] == "In QC"
        status, body = call(team.db, "POST", base + "/findings", {"severity": "minor", "description": "Label"},
                            token=tok[VAL])
        fid = body["finding"]["id"]
        assert status == 201
        assert call(team.db, "POST", base + "/approve", token=tok[VAL])[0] == 409
        for item in body["qc"]["checklist"]:
            assert call(team.db, "POST", base + "/check", {"item_key": item["item_key"], "result": "pass"},
                        token=tok[VAL])[0] == 200
        assert call(team.db, "POST", f"/api/qc/findings/{fid}/resolve", {"resolution": "ok"}, token=tok[VAL])[0] == 403
        assert call(team.db, "POST", f"/api/qc/findings/{fid}/resolve", {"resolution": "ok"}, token=tok[PROG])[0] == 200
        assert call(team.db, "POST", f"/api/qc/findings/{fid}/close", token=tok[VAL])[0] == 200
        status, body = call(team.db, "POST", base + "/approve", token=tok[VAL])
        assert status == 200 and body["qc"]["status"] == "Done"

    def test_http_host_header_guard(self, team: Team) -> None:
        httpd = server.create_server(team.db, host="127.0.0.1", port=0)
        import threading

        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            port = httpd.server_address[1]
            req = Request(f"http://127.0.0.1:{port}/api/health", headers={"Host": "evil.example:80"})
            with pytest.raises(HTTPError) as info:
                urlopen(req, timeout=5)
            assert info.value.code == 403
            with urlopen(f"http://127.0.0.1:{port}/api/health", timeout=5) as res:
                assert json.loads(res.read())["auth_required"] is True
            with urlopen(f"http://localhost:{port}/api/auth/status", timeout=5) as res:
                assert json.loads(res.read())["multi_user"] is True
        finally:
            httpd.shutdown()
            httpd.server_close()


def test_host_allowed_rules() -> None:
    ok = server._host_allowed  # noqa: SLF001
    assert ok("127.0.0.1:8765", "127.0.0.1") and ok("localhost:8765", "127.0.0.1") and ok("[::1]:8765", "127.0.0.1")
    assert not ok("evil.example", "127.0.0.1") and not ok("127.0.0.1.evil.example:80", "127.0.0.1")
    assert not ok("", "127.0.0.1")
    assert ok("10.0.0.5:8765", "0.0.0.0")  # not loopback-bound: the operator chose LAN exposure


# ---- CLI --------------------------------------------------------------------------------------------

class TestCliAuth:
    def test_cli_multi_user_flow(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fast_passwords: None,
                                 capsys: pytest.CaptureFixture[str]) -> None:
        db_file = str(tmp_path / "t.db")
        base = ["--db", db_file]
        for var in ("PROTOCOL_TRACKER_PASSWORD", "PROTOCOL_TRACKER_USER", "PROTOCOL_TRACKER_NEW_PASSWORD"):
            monkeypatch.delenv(var, raising=False)  # never inherit credentials from the developer's shell
        monkeypatch.setattr("sys.stdin.isatty", lambda: False)
        monkeypatch.setenv("PROTOCOL_TRACKER_NEW_PASSWORD", PW)
        assert cli.main([*base, "users", "bootstrap", "--username", LEAD]) == 0
        capsys.readouterr()
        assert cli.main([*base, "studies", "list"]) == 2
        assert "multi-user mode" in capsys.readouterr().err
        assert cli.main([*base, "--user", LEAD, "studies", "list"]) == 2  # no password available
        assert "PROTOCOL_TRACKER_PASSWORD" in capsys.readouterr().err
        monkeypatch.setenv("PROTOCOL_TRACKER_PASSWORD", "wrong-password")
        assert cli.main([*base, "--user", LEAD, "studies", "list"]) == 2
        monkeypatch.setenv("PROTOCOL_TRACKER_PASSWORD", PW)
        for user, roles in ((PROG, "programmer"), (VAL, "validator")):
            assert cli.main([*base, "--user", LEAD, "users", "add", user, "--roles", roles]) == 0
        assert cli.main([*base, "--user", LEAD, "--json", "whoami"]) == 0
        capsys.readouterr()
        assert cli.main([*base, "--user", PROG, "users", "add", "x@x.test", "--roles", "lead"]) == 2
        assert "users.manage" in capsys.readouterr().err
        assert cli.main([*base, "--user", LEAD, "seed"]) == 2
        for doc in ("protocol_v1.md", "sap_v1.md"):
            path = str(synthetic_document(f"acme_onc_402_{doc}"))
            assert cli.main([*base, "--user", LEAD, "protocol", "import", path]) == 0
        assert cli.main([*base, "--user", LEAD, "deliverables", "status", "1", "Blocked", "--actor", PROG]) == 2
        assert "cannot act on behalf" in capsys.readouterr().err
        with TrackerDatabase(db_file) as db:
            D.update_deliverable(db, 1, actor=LEAD, owner=PROG, qc_owner=VAL)
            D.transition_status(db, 1, "In progress", actor=PROG)
            reasons = [e.detail for e in db.list_audit(action="login_failed")]
            assert reasons == ["bad password"]
            assert {e.entity_id for e in db.list_audit(action="access_denied")} == {"cli users", "cli deliverables", "cli seed"}
        capsys.readouterr()
        steps = [(PROG, ["qc", "submit", "1"]), (VAL, ["qc", "start", "1"]), (VAL, ["qc", "check", "1", "all", "pass"]),
                 (VAL, ["--json", "qc", "approve", "1"])]
        for user, args in steps:
            assert cli.main([*base, "--user", user, *args]) == 0, args
        out = capsys.readouterr().out
        approved = json.loads(out[out.rindex('{\n  "deliverable_id"'):])
        assert approved["status"] == "Done"
        with TrackerDatabase(db_file) as db:
            assert D.get_deliverable(db, 1).status == "Done"
            assert [s.signer_role for s in Q.signatures(db, 1)] == ["programmer", "validator"]
