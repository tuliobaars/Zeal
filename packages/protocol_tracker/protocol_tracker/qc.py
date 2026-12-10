# SPDX-License-Identifier: MIT
"""Multi-user Programmer / Validator QC sign-off workflow.

Only available in multi-user mode (see :mod:`protocol_tracker.auth`). In that mode the
QC-controlled statuses (Ready for QC, In QC, QC issues, Done) can only be reached here:

=================  ===============================  ============================================
Action             Who                              Effect
=================  ===============================  ============================================
``submit``         owner (programmer role)          programmer e-signature for a new QC cycle;
                                                    In progress / QC issues -> Ready for QC
``start``          assigned validator               creates the cycle checklist; -> In QC
``check``          assigned validator               checklist item -> pass / fail / na
``raise_finding``  assigned validator               finding (minor / major / critical) is open
``resolve_finding`` owner                           open -> resolved (with resolution text)
``close_finding``  assigned validator               resolved -> closed (verified) or reopened
``reject``         assigned validator               In QC -> QC issues (cycle fails)
``approve``        assigned validator               validator e-signature; In QC -> Done
=================  ===============================  ============================================

Separation of duties: the validator must hold the validator role, be the deliverable's
assigned QC owner, and be neither its owner nor the programmer who signed the cycle.

Dual-signature gate for Done (``approve``) - all must hold, otherwise every blocker is reported:

1. status is In QC and a valid programmer signature exists for the current cycle;
2. the deliverable + spec content is unchanged since the programmer signed (content hash);
3. every checklist item of the cycle is pass or n/a;
4. every finding (any cycle) is closed;
5. no open ``stale`` impact flag (a protocol change invalidated the submitted work).

Signatures record who, when, the role, the meaning statement and the content hash signed.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
from typing import Any

from . import auth as AUTH
from . import deliverables as D
from . import specs as SP
from .db import TrackerDatabase
from .models import ConflictError, Deliverable, NotFoundError, PermissionDeniedError, ValidationError, utc_now

SEVERITIES = ("minor", "major", "critical")
RESULTS = ("pass", "fail", "na")
PROGRAMMER_MEANING = "I confirm this output was programmed to the linked specification and is ready for independent QC."
VALIDATOR_MEANING = "I confirm I independently validated this output and it is approved for delivery."

_COMMON_CHECKS = (
    ("spec_match", "Output matches the linked specification (population, datasets, method)"),
    ("shell_match", "Titles, footnotes, labels and layout match the shell"),
    ("numbers_verified", "Counts, denominators and statistics verified"),
    ("log_clean", "Program log reviewed: no errors, warnings or notes of concern"),
    ("arms_order", "Treatment arms, ordering and totals are correct"),
)
_TYPE_CHECKS = {
    "Listing": (("sort_vars", "Sort order and all required variables are present"),),
    "Graph": (("axes_legend", "Axes, scales and legends are correct"),),
    "Dataset": (("derivations", "Derivations match the ADaM specification"),
                ("attributes", "Variable names, labels, types and lengths are correct")),
}
_LEVEL_CHECKS = {
    "Independent programming": (("double_programming", "Independent program output compared: 0 unexplained differences"),),
}


def checklist_template(deliverable_type: str, qc_level: str) -> list[tuple[str, str]]:
    return [*_COMMON_CHECKS, *_TYPE_CHECKS.get(deliverable_type, ()), *_LEVEL_CHECKS.get(qc_level, ())]


# ---- Records ----------------------------------------------------------------------------------------

@dataclass
class Signature:
    id: int
    deliverable_id: int
    cycle: int
    signer_role: str
    username: str
    meaning: str
    content_hash: str
    spec_version: str
    status: str
    signed_at: str


@dataclass
class ChecklistItem:
    id: int
    cycle: int
    item_key: str
    text: str
    result: str
    comment: str
    checked_by: str
    checked_at: str | None


@dataclass
class Finding:
    id: int
    deliverable_id: int
    cycle: int
    severity: str
    description: str
    status: str
    raised_by: str
    raised_at: str
    resolution: str
    resolved_by: str
    resolved_at: str | None
    closed_by: str
    closed_at: str | None


def _sig(row: Any) -> Signature:
    return Signature(int(row["id"]), int(row["deliverable_id"]), int(row["cycle"]), row["signer_role"], row["username"],
                     row["meaning"], row["content_hash"], row["spec_version"], row["status"], row["signed_at"])


def _item(row: Any) -> ChecklistItem:
    return ChecklistItem(int(row["id"]), int(row["cycle"]), row["item_key"], row["text"], row["result"], row["comment"],
                         row["checked_by"], row["checked_at"])


def _finding(row: Any) -> Finding:
    return Finding(int(row["id"]), int(row["deliverable_id"]), int(row["cycle"]), row["severity"], row["description"],
                   row["status"], row["raised_by"], row["raised_at"], row["resolution"], row["resolved_by"],
                   row["resolved_at"], row["closed_by"], row["closed_at"])


# ---- Helpers ----------------------------------------------------------------------------------------

def content_hash(db: TrackerDatabase, deliverable: Deliverable) -> str:
    """Fingerprint of what a signature covers: deliverable definition + linked spec content."""
    spec = SP.get_spec_by_deliverable(db, deliverable.id)
    payload = {
        "deliverable": {k: getattr(deliverable, k) for k in ("code", "title", "deliverable_type", "template_id", "topic")},
        "spec": None if spec is None else {
            k: getattr(spec, k) for k in ("spec_version", "title", "subtitle", "population", "population_filter",
                                          "datasets", "key_variables", "analysis_method", "shell_reference",
                                          "footnotes", "ard_enabled", "programming_notes")
        },
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _require_multi_user(db: TrackerDatabase) -> None:
    if not AUTH.multi_user_enabled(db):
        raise ValidationError("QC sign-off needs multi-user mode: create the first lead with 'users bootstrap'.")


def current_cycle(db: TrackerDatabase, deliverable_id: int) -> int:
    row = db.query_one(
        "SELECT MAX(cycle) AS c FROM qc_signoffs WHERE deliverable_id = ? AND signer_role = 'programmer'",
        (int(deliverable_id),),
    )
    return int(row["c"]) if row and row["c"] is not None else 0


def signatures(db: TrackerDatabase, deliverable_id: int, cycle: int | None = None) -> list[Signature]:
    sql = "SELECT * FROM qc_signoffs WHERE deliverable_id = ?"
    params: list[Any] = [int(deliverable_id)]
    if cycle is not None:
        sql += " AND cycle = ?"
        params.append(int(cycle))
    return [_sig(r) for r in db.query(sql + " ORDER BY id ASC", params)]


def checklist(db: TrackerDatabase, deliverable_id: int, cycle: int) -> list[ChecklistItem]:
    return [_item(r) for r in db.query(
        "SELECT * FROM qc_checklist_items WHERE deliverable_id = ? AND cycle = ? ORDER BY id ASC",
        (int(deliverable_id), int(cycle)),
    )]


def findings(db: TrackerDatabase, deliverable_id: int) -> list[Finding]:
    return [_finding(r) for r in db.query(
        "SELECT * FROM qc_findings WHERE deliverable_id = ? ORDER BY id ASC", (int(deliverable_id),)
    )]


def get_finding(db: TrackerDatabase, finding_id: int) -> Finding:
    row = db.query_one("SELECT * FROM qc_findings WHERE id = ?", (int(finding_id),))
    if row is None:
        raise NotFoundError(f"QC finding {finding_id} not found.")
    return _finding(row)


def _require_owner(db: TrackerDatabase, actor: str, d: Deliverable, what: str) -> AUTH.User:
    user = AUTH._require_user(db, actor)  # noqa: SLF001 - same package
    if not user.has_role("programmer") or user.username.lower() != (d.owner or "").lower():
        raise PermissionDeniedError(f"Only the owner of {d.code} ({d.owner or 'unassigned'}) with the programmer role can {what}.")
    return user


def _require_validator(db: TrackerDatabase, actor: str, d: Deliverable, what: str) -> AUTH.User:
    user = AUTH._require_user(db, actor)  # noqa: SLF001 - same package
    if not user.has_role("validator"):
        raise PermissionDeniedError(f"{user.username} needs the validator role to {what}.")
    if (d.owner or "").lower() == user.username.lower():
        raise PermissionDeniedError(f"Separation of duties: {user.username} owns {d.code} and cannot {what}.")
    if (d.qc_owner or "").lower() != user.username.lower():
        raise PermissionDeniedError(
            f"Only the assigned validator of {d.code} ({d.qc_owner or 'unassigned'}) can {what}; ask a lead to assign you."
        )
    return user


def _require_status(d: Deliverable, *allowed: str) -> None:
    if d.status not in allowed:
        raise ConflictError(f"{d.code} is '{d.status}'; this QC action requires: {', '.join(allowed)}.")


def _sign(db: TrackerDatabase, d: Deliverable, cycle: int, role: str, user: AUTH.User, meaning: str) -> int:
    spec = SP.get_spec_by_deliverable(db, d.id)
    now = utc_now()
    sid = db.insert(
        "INSERT INTO qc_signoffs(deliverable_id, cycle, signer_role, user_id, username, meaning, content_hash, "
        "spec_version, status, signed_at) VALUES(?, ?, ?, ?, ?, ?, ?, ?, 'valid', ?)",
        (d.id, cycle, role, user.id, user.username, meaning, content_hash(db, d), spec.spec_version if spec else "", now),
    )
    db.record_audit(actor=user.username, entity_type="deliverable", entity_id=d.id, action="qc_signature",
                    field_name=role, new_value={"signature_id": sid, "cycle": cycle, "meaning": meaning}, timestamp=now)
    return sid


# ---- Status & gate ----------------------------------------------------------------------------------

def gate_blockers(db: TrackerDatabase, d: Deliverable, validator: str | None = None) -> list[str]:
    """Why the deliverable cannot be approved now (empty list = dual-signature gate is open)."""
    blockers: list[str] = []
    if d.status != "In QC":
        blockers.append(f"status is '{d.status}', must be 'In QC'")
    cycle = current_cycle(db, d.id)
    prog = [s for s in signatures(db, d.id, cycle) if s.signer_role == "programmer" and s.status == "valid"]
    if not cycle or not prog:
        blockers.append("no valid programmer signature for the current QC cycle")
    else:
        if prog[-1].content_hash != content_hash(db, d):
            blockers.append("deliverable or spec changed after the programmer signed; the owner must resubmit")
        if validator and prog[-1].username.lower() == validator.lower():
            blockers.append("separation of duties: the programmer who signed cannot also validate")
    items = checklist(db, d.id, cycle) if cycle else []
    if not items:
        blockers.append("QC checklist has not been started for this cycle")
    pending = [i.item_key for i in items if i.result == "pending"]
    failed = [i.item_key for i in items if i.result == "fail"]
    if pending:
        blockers.append(f"checklist items not yet checked: {', '.join(pending)}")
    if failed:
        blockers.append(f"checklist items failed: {', '.join(failed)}")
    unclosed = [f for f in findings(db, d.id) if f.status != "closed"]
    if unclosed:
        blockers.append(f"{len(unclosed)} QC finding(s) not closed: " + ", ".join(f"#{f.id} ({f.status})" for f in unclosed))
    from . import protocol_versions as PV  # lazy: protocol_versions imports deliverables

    if PV.list_flags(db, deliverable_id=d.id, status="open", flag_type="stale"):
        blockers.append("open 'stale' impact flag: a protocol/SAP change must be incorporated and resubmitted")
    return blockers


def available_actions(db: TrackerDatabase, d: Deliverable, username: str | None) -> list[str]:
    """Actions the given user could take now (drives the UI; every action is re-checked server-side)."""
    if not username or not AUTH.multi_user_enabled(db):
        return []
    user = AUTH.find_user(db, username)
    if user is None or not user.active:
        return []
    me = user.username.lower()
    is_owner = user.has_role("programmer") and me == (d.owner or "").lower()
    is_validator = user.has_role("validator") and me == (d.qc_owner or "").lower() and me != (d.owner or "").lower()
    out: list[str] = []
    if is_owner and d.status in ("In progress", "QC issues"):
        out.append("submit")
    if is_owner and any(f.status == "open" for f in findings(db, d.id)):
        out.append("resolve_finding")
    if is_validator and d.status == "Ready for QC":
        out.append("start")
    if is_validator and d.status == "In QC":
        out += ["check", "raise_finding", "close_finding", "reject"]
        if not gate_blockers(db, d, user.username):
            out.append("approve")
    return out


def qc_status(db: TrackerDatabase, deliverable_id: int, *, username: str | None = None) -> dict[str, Any]:
    d = D.get_deliverable(db, deliverable_id)
    cycle = current_cycle(db, d.id)
    return {
        "deliverable_id": d.id,
        "code": d.code,
        "status": d.status,
        "owner": d.owner,
        "qc_owner": d.qc_owner,
        "multi_user": AUTH.multi_user_enabled(db),
        "cycle": cycle,
        "signatures": [asdict(s) for s in signatures(db, d.id)],
        "checklist": [asdict(i) for i in checklist(db, d.id, cycle)] if cycle else [],
        "findings": [asdict(f) for f in findings(db, d.id)],
        "gate_blockers": gate_blockers(db, d, username) if d.status == "In QC" else [],
        "actions": available_actions(db, d, username),
    }


# ---- Actions ----------------------------------------------------------------------------------------

def submit(db: TrackerDatabase, deliverable_id: int, *, actor: str, meaning: str = PROGRAMMER_MEANING) -> dict[str, Any]:
    _require_multi_user(db)
    d = D.get_deliverable(db, deliverable_id)
    user = _require_owner(db, actor, d, "submit it for QC")
    _require_status(d, "In progress", "QC issues")
    if not d.qc_owner:
        raise ValidationError(f"{d.code} has no assigned validator; a lead must assign a QC owner first.")
    open_findings = [f.id for f in findings(db, d.id) if f.status == "open"]
    if open_findings:
        raise ConflictError(f"Resolve open QC finding(s) {', '.join(f'#{i}' for i in open_findings)} before resubmitting.")
    with db.tx():
        cycle = current_cycle(db, d.id) + 1
        _sign(db, d, cycle, "programmer", user, meaning.strip() or PROGRAMMER_MEANING)
        D._write_status(db, d, "Ready for QC", actor=user.username, note=f"QC cycle {cycle} submitted")  # noqa: SLF001
    return qc_status(db, d.id, username=user.username)


def start(db: TrackerDatabase, deliverable_id: int, *, actor: str) -> dict[str, Any]:
    _require_multi_user(db)
    d = D.get_deliverable(db, deliverable_id)
    user = _require_validator(db, actor, d, "start QC")
    _require_status(d, "Ready for QC")
    cycle = current_cycle(db, d.id)
    now = utc_now()
    with db.tx():
        if not checklist(db, d.id, cycle):
            for key, text in checklist_template(d.deliverable_type, d.qc_level):
                db.execute(
                    "INSERT INTO qc_checklist_items(deliverable_id, cycle, item_key, text, created_at) VALUES(?, ?, ?, ?, ?)",
                    (d.id, cycle, key, text, now),
                )
        D._write_status(db, d, "In QC", actor=user.username, note=f"QC cycle {cycle} started")  # noqa: SLF001
    return qc_status(db, d.id, username=user.username)


def check(db: TrackerDatabase, deliverable_id: int, item_key: str, result: str, *, actor: str,
          comment: str = "") -> dict[str, Any]:
    _require_multi_user(db)
    d = D.get_deliverable(db, deliverable_id)
    user = _require_validator(db, actor, d, "record checklist results")
    _require_status(d, "In QC")
    res = str(result or "").strip().lower()
    if res not in RESULTS:
        raise ValidationError(f"Checklist result must be one of: {', '.join(RESULTS)}.")
    if res == "fail" and not comment.strip():
        raise ValidationError("A failed checklist item needs a comment.")
    cycle = current_cycle(db, d.id)
    items = {i.item_key: i for i in checklist(db, d.id, cycle)}
    if item_key not in items:
        raise NotFoundError(f"Checklist item '{item_key}' not found for {d.code} cycle {cycle}.")
    now = utc_now()
    with db.tx():
        db.execute(
            "UPDATE qc_checklist_items SET result = ?, comment = ?, checked_by = ?, checked_at = ? WHERE id = ?",
            (res, comment.strip()[:1000], user.username, now, items[item_key].id),
        )
        db.record_audit(actor=user.username, entity_type="deliverable", entity_id=d.id, action="qc_check",
                        field_name=item_key, old_value=items[item_key].result, new_value=res, detail=comment[:500],
                        timestamp=now)
        db.bump_revision()
    return qc_status(db, d.id, username=user.username)


def raise_finding(db: TrackerDatabase, deliverable_id: int, *, actor: str, severity: str,
                  description: str) -> Finding:
    _require_multi_user(db)
    d = D.get_deliverable(db, deliverable_id)
    user = _require_validator(db, actor, d, "raise QC findings")
    _require_status(d, "In QC")
    sev = str(severity or "").strip().lower()
    if sev not in SEVERITIES:
        raise ValidationError(f"Severity must be one of: {', '.join(SEVERITIES)}.")
    text = str(description or "").strip()
    if not text:
        raise ValidationError("A finding needs a description.")
    now = utc_now()
    with db.tx():
        fid = db.insert(
            "INSERT INTO qc_findings(deliverable_id, cycle, severity, description, status, raised_by, raised_at) "
            "VALUES(?, ?, ?, ?, 'open', ?, ?)",
            (d.id, current_cycle(db, d.id), sev, text[:2000], user.username, now),
        )
        db.record_audit(actor=user.username, entity_type="deliverable", entity_id=d.id, action="qc_finding_raised",
                        new_value={"finding_id": fid, "severity": sev, "description": text[:500]}, timestamp=now)
        db.bump_revision()
    return get_finding(db, fid)


def resolve_finding(db: TrackerDatabase, finding_id: int, *, actor: str, resolution: str) -> Finding:
    _require_multi_user(db)
    f = get_finding(db, finding_id)
    d = D.get_deliverable(db, f.deliverable_id)
    user = _require_owner(db, actor, d, "resolve its QC findings")
    if f.status != "open":
        raise ConflictError(f"Finding #{f.id} is '{f.status}', only open findings can be resolved.")
    text = str(resolution or "").strip()
    if not text:
        raise ValidationError("Describe how the finding was resolved.")
    now = utc_now()
    with db.tx():
        db.execute("UPDATE qc_findings SET status = 'resolved', resolution = ?, resolved_by = ?, resolved_at = ? WHERE id = ?",
                   (text[:2000], user.username, now, f.id))
        db.record_audit(actor=user.username, entity_type="deliverable", entity_id=d.id, action="qc_finding_resolved",
                        new_value={"finding_id": f.id, "resolution": text[:500]}, timestamp=now)
        db.bump_revision()
    return get_finding(db, f.id)


def close_finding(db: TrackerDatabase, finding_id: int, *, actor: str, reopen: bool = False,
                  comment: str = "") -> Finding:
    """Validator verifies a resolved finding (closed) or sends it back (open)."""
    _require_multi_user(db)
    f = get_finding(db, finding_id)
    d = D.get_deliverable(db, f.deliverable_id)
    user = _require_validator(db, actor, d, "verify QC findings")
    if f.status != "resolved":
        raise ConflictError(f"Finding #{f.id} is '{f.status}'; only resolved findings can be verified or reopened.")
    now = utc_now()
    with db.tx():
        if reopen:
            db.execute("UPDATE qc_findings SET status = 'open', resolution = ?, resolved_by = '', resolved_at = NULL "
                       "WHERE id = ?", (f"{f.resolution}\n[reopened by {user.username}] {comment}".strip()[:2000], f.id))
        else:
            db.execute("UPDATE qc_findings SET status = 'closed', closed_by = ?, closed_at = ? WHERE id = ?",
                       (user.username, now, f.id))
        db.record_audit(actor=user.username, entity_type="deliverable", entity_id=d.id,
                        action="qc_finding_reopened" if reopen else "qc_finding_closed",
                        new_value={"finding_id": f.id}, detail=comment[:500], timestamp=now)
        db.bump_revision()
    return get_finding(db, f.id)


def reject(db: TrackerDatabase, deliverable_id: int, *, actor: str, comment: str) -> dict[str, Any]:
    _require_multi_user(db)
    d = D.get_deliverable(db, deliverable_id)
    user = _require_validator(db, actor, d, "reject it")
    _require_status(d, "In QC")
    text = str(comment or "").strip()
    if not text:
        raise ValidationError("Rejecting needs a comment for the programmer.")
    cycle = current_cycle(db, d.id)
    with db.tx():
        db.execute("UPDATE qc_signoffs SET status = 'superseded' WHERE deliverable_id = ? AND cycle = ? AND status = 'valid'",
                   (d.id, cycle))
        D._write_status(db, d, "QC issues", actor=user.username, note=f"QC cycle {cycle} rejected: {text[:300]}")  # noqa: SLF001
    return qc_status(db, d.id, username=user.username)


def approve(db: TrackerDatabase, deliverable_id: int, *, actor: str, meaning: str = VALIDATOR_MEANING) -> dict[str, Any]:
    """Validator e-signature: the dual-signature gate for In QC -> Done."""
    _require_multi_user(db)
    d = D.get_deliverable(db, deliverable_id)
    user = _require_validator(db, actor, d, "approve it")
    blockers = gate_blockers(db, d, user.username)
    if blockers:
        raise ConflictError(f"Cannot approve {d.code}: " + "; ".join(blockers) + ".")
    cycle = current_cycle(db, d.id)
    with db.tx():
        sid = _sign(db, d, cycle, "validator", user, meaning.strip() or VALIDATOR_MEANING)
        prog = [s for s in signatures(db, d.id, cycle) if s.signer_role == "programmer" and s.status == "valid"][-1]
        D._write_status(db, d, "Done", actor=user.username,  # noqa: SLF001
                        note=f"QC cycle {cycle} approved: signatures #{prog.id} ({prog.username}) + #{sid} ({user.username})")
    return qc_status(db, d.id, username=user.username)


def summary_for_study(db: TrackerDatabase, study_id: int | None = None) -> dict[int, dict[str, Any]]:
    """Compact per-deliverable QC summary (3 queries) for snapshots and the offline export."""
    where, params = ("", []) if study_id is None else (" WHERE d.study_id = ?", [int(study_id)])
    out: dict[int, dict[str, Any]] = {}
    for r in db.query("SELECT s.* FROM qc_signoffs s JOIN deliverables d ON d.id = s.deliverable_id" + where +
                      " ORDER BY s.id ASC", params):
        entry = out.setdefault(int(r["deliverable_id"]), {"cycle": 0, "signatures": [], "open_findings": 0})
        entry["cycle"] = max(entry["cycle"], int(r["cycle"]))
        entry["signatures"].append({"role": r["signer_role"], "username": r["username"], "cycle": int(r["cycle"]),
                                    "status": r["status"], "signed_at": r["signed_at"]})
    for r in db.query("SELECT f.deliverable_id AS did, COUNT(*) AS n FROM qc_findings f JOIN deliverables d ON "
                      "d.id = f.deliverable_id" + where + (" AND" if where else " WHERE") +
                      " f.status <> 'closed' GROUP BY f.deliverable_id", params):
        out.setdefault(int(r["did"]), {"cycle": 0, "signatures": [], "open_findings": 0})["open_findings"] = int(r["n"])
    return out
