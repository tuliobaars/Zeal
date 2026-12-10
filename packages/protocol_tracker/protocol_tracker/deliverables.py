# SPDX-License-Identifier: MIT
"""Deliverable tracking, workflow transitions, CSV import/export, and dashboard analytics.

Adapts Zeal's tracker spreadsheet semantics (`zeal/tracker.py`) into a clean
study-scoped SQLite deliverable tracker with status transition validation,
audit history, milestone linkage, spec linkage, and summary dashboards.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
from typing import Any

from . import catalog as C
from . import specs as SP
from . import studies as ST
from . import auth as AUTH
from .db import TrackerDatabase
from .models import (
    AuditEvent,
    PermissionDeniedError,
    ConflictError,
    DELIVERABLE_TYPES,
    DONE_STATUSES,
    Deliverable,
    NotFoundError,
    PRIORITIES,
    PRIORITY_COLORS,
    QC_COLORS,
    QC_LEVELS,
    RISK_COLORS,
    RISK_LEVELS,
    STATUS_COLORS,
    STATUS_VALUES,
    VALID_STATUS_TRANSITIONS,
    ValidationError,
    match_csv_headers,
    normalize_choice,
    normalize_identifier,
    parse_date,
    utc_now,
    validate_owner_placeholder,
)


#: Statuses that, in multi-user mode, can only be entered through the QC sign-off workflow (qc.py).
QC_CONTROLLED_STATUSES = frozenset({"Ready for QC", "In QC", "QC issues", "Done"})


def _guard_status(db: TrackerDatabase, target: str, *, actor: str, owner: str) -> None:
    """Multi-user mode: lead/owner may move work along, but QC states belong to the sign-off workflow."""
    if not AUTH.multi_user_enabled(db):
        return
    AUTH.require(db, actor, "deliverable.status", owner=owner)
    if target in QC_CONTROLLED_STATUSES:
        raise PermissionDeniedError(
            f"'{target}' can only be reached through the QC sign-off workflow "
            "(submit -> start -> approve/reject); direct status changes are not allowed in multi-user mode."
        )


def _flag_hook(
    db: TrackerDatabase, deliverable_id: int, *, status: str = "", retired: bool = False, actor: str, timestamp: str
) -> None:
    """Workflow hook: let protocol-impact flags resolve themselves (stale -> QC hand-off, reqc -> Done, ...)."""
    from . import protocol_versions as PV  # lazy import: protocol_versions imports this module

    PV.auto_resolve_for_status(db, deliverable_id, status, actor=actor, timestamp=timestamp, retired=retired)


def _row_to_deliverable(row: Any) -> Deliverable:
    return Deliverable(
        id=int(row["id"]),
        study_id=int(row["study_id"]),
        code=row["code"],
        title=row["title"],
        deliverable_type=row["deliverable_type"],
        template_id=row["template_id"],
        topic=row["topic"],
        status=row["status"],
        owner=row["owner"],
        qc_owner=row["qc_owner"],
        qc_level=row["qc_level"],
        priority=row["priority"],
        risk=row["risk"],
        milestone_id=int(row["milestone_id"]) if row["milestone_id"] is not None else None,
        milestone_code=row["milestone_code"] or "",
        due_date=row["due_date"],
        notes=row["notes"],
        position=float(row["position"]),
        deleted=bool(row["deleted"]),
        has_spec=bool(row["has_spec"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        completed_at=row["completed_at"],
    )


_BASE_SELECT = """
SELECT d.*,
       COALESCE(m.code, '') AS milestone_code,
       CASE WHEN s.id IS NOT NULL THEN 1 ELSE 0 END AS has_spec
FROM deliverables d
LEFT JOIN milestones m ON m.id = d.milestone_id
LEFT JOIN deliverable_specs s ON s.deliverable_id = d.id
"""


def _resolve_milestone_id(db: TrackerDatabase, study_id: int, milestone: int | str | None) -> int | None:
    if milestone is None or str(milestone).strip() == "":
        return None
    if isinstance(milestone, int) or str(milestone).strip().isdigit():
        row = db.query_one(
            "SELECT id FROM milestones WHERE id = ? AND study_id = ?",
            (int(milestone), int(study_id)),
        )
        if row is None:
            raise ValidationError(f"Milestone {milestone} does not belong to study {study_id}.")
        return int(row["id"])
    row = db.query_one(
        "SELECT id FROM milestones WHERE study_id = ? AND LOWER(code) = LOWER(?)",
        (int(study_id), str(milestone).strip()),
    )
    if row is None:
        raise ValidationError(f"Milestone '{milestone}' not found in study {study_id}.")
    return int(row["id"])


def _next_position(db: TrackerDatabase, study_id: int) -> float:
    row = db.query_one(
        "SELECT COALESCE(MAX(position), 0.0) AS mx FROM deliverables WHERE study_id = ? AND deleted = 0",
        (int(study_id),),
    )
    return float(row["mx"]) + 1.0 if row else 1.0


def create_deliverable(
    db: TrackerDatabase,
    study_ref: int | str,
    *,
    code: str,
    title: str,
    deliverable_type: str = "Table",
    template_id: str = "",
    topic: str = "General",
    status: str = "Not started",
    owner: str = "",
    qc_owner: str = "",
    qc_level: str = "Code review",
    priority: str = "Medium",
    risk: str = "Low",
    milestone: int | str | None = None,
    due_date: str | None = None,
    notes: str = "",
    auto_spec: bool = False,
    actor: str = "system",
    timestamp: str | None = None,
) -> Deliverable:
    """Create a tracked deliverable in a study."""
    AUTH.require(db, actor, "deliverable.create")
    study = ST.get_study(db, study_ref)
    clean_code = normalize_identifier(code, "deliverable.code").upper()
    clean_title = str(title or "").strip()
    if not clean_title:
        raise ValidationError("Deliverable title cannot be empty.")

    clean_type = normalize_choice(deliverable_type, DELIVERABLE_TYPES, "deliverable_type", default="Table")
    clean_status = normalize_choice(status, STATUS_VALUES, "status", default="Not started")
    clean_qc = normalize_choice(qc_level, QC_LEVELS, "qc_level", default="Code review")
    clean_priority = normalize_choice(priority, PRIORITIES, "priority", default="Medium")
    clean_risk = normalize_choice(risk, RISK_LEVELS, "risk", default="Low")
    clean_owner = validate_owner_placeholder(owner)
    clean_qc_owner = validate_owner_placeholder(qc_owner)
    AUTH.validate_assignment(db, clean_owner, clean_qc_owner)
    if AUTH.multi_user_enabled(db) and clean_status in QC_CONTROLLED_STATUSES:
        raise PermissionDeniedError(f"New deliverables cannot start in '{clean_status}' in multi-user mode.")
    milestone_id = _resolve_milestone_id(db, study.id, milestone)

    parsed_due: str | None = None
    if due_date is not None and str(due_date).strip() != "":
        parsed_due = parse_date(due_date)
        if not parsed_due:
            raise ValidationError(f"Invalid due_date '{due_date}'. Expected YYYY-MM-DD or common date format.")

    existing = db.query_one(
        "SELECT id, deleted FROM deliverables WHERE study_id = ? AND LOWER(code) = LOWER(?)",
        (study.id, clean_code),
    )
    if existing is not None:
        raise ConflictError(f"Deliverable code '{clean_code}' already exists in study '{study.study_code}'.")

    now = timestamp or utc_now()
    completed_at = now if clean_status in DONE_STATUSES else None
    pos = _next_position(db, study.id)

    with db.tx():
        did = db.insert(
            """
            INSERT INTO deliverables(
                study_id, code, title, deliverable_type, template_id, topic, status,
                owner, qc_owner, qc_level, priority, risk, milestone_id, due_date,
                notes, position, deleted, created_at, updated_at, completed_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
            """,
            (
                study.id,
                clean_code,
                clean_title[:240],
                clean_type,
                str(template_id or "").strip()[:64],
                str(topic or "General").strip()[:120] or "General",
                clean_status,
                clean_owner,
                clean_qc_owner,
                clean_qc,
                clean_priority,
                clean_risk,
                milestone_id,
                parsed_due,
                str(notes or "").strip()[:4000],
                pos,
                now,
                now,
                completed_at,
            ),
        )
        db.record_audit(
            actor=actor,
            entity_type="deliverable",
            entity_id=did,
            action="create",
            new_value={
                "code": clean_code,
                "title": clean_title,
                "status": clean_status,
                "template_id": str(template_id or "").strip(),
            },
            timestamp=now,
        )
        db.bump_revision()

    if auto_spec:
        SP.scaffold_spec_from_catalog(db, did, actor=actor)
    return get_deliverable(db, did)


def create_from_template(
    db: TrackerDatabase,
    study_ref: int | str,
    template_id: str,
    *,
    code: str | None = None,
    owner: str = "",
    qc_owner: str = "",
    milestone: int | str | None = None,
    due_date: str | None = None,
    status: str = "Not started",
    risk: str = "Low",
    notes: str = "",
    auto_spec: bool = True,
    actor: str = "system",
) -> Deliverable:
    """Instantiate a study deliverable directly from a TLG/Cardinal/Pipeline catalog template."""
    tpl = C.get_template(db, template_id)
    study = ST.get_study(db, study_ref)
    deliv_code = code or tpl.id.replace(" ", "_").upper()
    # Deduplicate code if already used in this study
    if code is None:
        base = deliv_code
        suffix = 2
        while db.query_one(
            "SELECT id FROM deliverables WHERE study_id = ? AND LOWER(code) = LOWER(?)",
            (study.id, deliv_code),
        ):
            deliv_code = f"{base}_{suffix}"
            suffix += 1
    return create_deliverable(
        db,
        study.id,
        code=deliv_code,
        title=tpl.title,
        deliverable_type=tpl.output_type if tpl.output_type in DELIVERABLE_TYPES else "Table",
        template_id=tpl.id,
        topic=tpl.topic,
        status=status,
        owner=owner,
        qc_owner=qc_owner,
        qc_level=tpl.default_qc,
        priority=tpl.default_priority,
        risk=risk,
        milestone=milestone,
        due_date=due_date,
        notes=notes or tpl.description,
        auto_spec=auto_spec,
        actor=actor,
    )


def populate_standard_deliverables(
    db: TrackerDatabase,
    study_ref: int | str,
    *,
    milestone: int | str | None = None,
    auto_spec: bool = True,
    actor: str = "system",
) -> list[Deliverable]:
    """Add recommended catalog deliverables for a study's therapeutic area that are not yet tracked."""
    study = ST.get_study(db, study_ref)
    existing_templates = {
        r["template_id"].upper()
        for r in db.query(
            "SELECT template_id FROM deliverables WHERE study_id = ? AND deleted = 0 AND template_id != ''",
            (study.id,),
        )
    }
    recommended = C.recommend_for_area(db, study.therapeutic_area)
    created: list[Deliverable] = []
    for tpl in recommended:
        if tpl.id.upper() in existing_templates:
            continue
        created.append(
            create_from_template(
                db,
                study.id,
                tpl.id,
                milestone=milestone,
                auto_spec=auto_spec,
                actor=actor,
            )
        )
    return created


def get_deliverable(db: TrackerDatabase, deliverable_id: int, *, include_deleted: bool = False) -> Deliverable:
    sql = _BASE_SELECT + " WHERE d.id = ?" + ("" if include_deleted else " AND d.deleted = 0")
    row = db.query_one(sql, (int(deliverable_id),))
    if row is None:
        raise NotFoundError(f"Deliverable {deliverable_id} not found.")
    return _row_to_deliverable(row)


def list_deliverables(
    db: TrackerDatabase,
    *,
    study_id: int | None = None,
    status: str | None = None,
    deliverable_type: str | None = None,
    topic: str | None = None,
    owner: str | None = None,
    priority: str | None = None,
    risk: str | None = None,
    milestone_id: int | None = None,
    query: str | None = None,
    include_deleted: bool = False,
    sort_by: str = "position",
    sort_dir: str = "asc",
) -> list[Deliverable]:
    """Query deliverables with filtering and sorting."""
    sql = _BASE_SELECT + " WHERE 1 = 1"
    params: list[Any] = []
    if not include_deleted:
        sql += " AND d.deleted = 0"
    if study_id is not None:
        sql += " AND d.study_id = ?"
        params.append(int(study_id))
    if status:
        sql += " AND LOWER(d.status) = LOWER(?)"
        params.append(status.strip())
    if deliverable_type:
        sql += " AND LOWER(d.deliverable_type) = LOWER(?)"
        params.append(deliverable_type.strip())
    if topic:
        sql += " AND LOWER(d.topic) = LOWER(?)"
        params.append(topic.strip())
    if owner:
        sql += " AND (LOWER(d.owner) = LOWER(?) OR LOWER(d.qc_owner) = LOWER(?))"
        params.extend([owner.strip(), owner.strip()])
    if priority:
        sql += " AND LOWER(d.priority) = LOWER(?)"
        params.append(priority.strip())
    if risk:
        sql += " AND LOWER(d.risk) = LOWER(?)"
        params.append(risk.strip())
    if milestone_id is not None:
        sql += " AND d.milestone_id = ?"
        params.append(int(milestone_id))

    sort_map = {
        "position": "d.position",
        "code": "d.code",
        "title": "d.title",
        "status": "d.status",
        "priority": "d.priority",
        "risk": "d.risk",
        "due_date": "COALESCE(d.due_date, '9999-12-31')",
        "updated_at": "d.updated_at",
        "owner": "d.owner",
    }
    col_expr = sort_map.get(sort_by, "d.position")
    direction = "DESC" if str(sort_dir).lower() == "desc" else "ASC"
    sql += f" ORDER BY {col_expr} {direction}, d.id ASC"

    items = [_row_to_deliverable(r) for r in db.query(sql, params)]
    if query and query.strip():
        needle = query.strip().lower()
        items = [
            d
            for d in items
            if needle in d.code.lower()
            or needle in d.title.lower()
            or needle in d.template_id.lower()
            or needle in d.topic.lower()
            or needle in d.owner.lower()
            or needle in d.qc_owner.lower()
            or needle in d.notes.lower()
            or needle in d.milestone_code.lower()
        ]
    return items


def update_deliverable(
    db: TrackerDatabase,
    deliverable_id: int,
    *,
    actor: str = "system",
    force_status: bool = False,
    **changes: Any,
) -> Deliverable:
    """Update fields on an existing deliverable, recording field-level audit events."""
    current = get_deliverable(db, deliverable_id)
    updates: dict[str, Any] = {}
    if AUTH.multi_user_enabled(db):
        assigning = any(changes.get(k) is not None and k in changes for k in ("owner", "qc_owner", "qc_level"))
        editing = any(k not in ("owner", "qc_owner", "qc_level", "status") and k in changes for k in changes)
        if assigning:
            AUTH.require(db, actor, "deliverable.assign")
        if editing:
            AUTH.require(db, actor, "deliverable.edit", owner=current.owner)

    if "title" in changes and changes["title"] is not None:
        clean = str(changes["title"]).strip()
        if not clean:
            raise ValidationError("Deliverable title cannot be empty.")
        updates["title"] = clean[:240]
    if "deliverable_type" in changes and changes["deliverable_type"] is not None:
        updates["deliverable_type"] = normalize_choice(changes["deliverable_type"], DELIVERABLE_TYPES, "deliverable_type")
    if "template_id" in changes and changes["template_id"] is not None:
        updates["template_id"] = str(changes["template_id"]).strip()[:64]
    if "topic" in changes and changes["topic"] is not None:
        updates["topic"] = str(changes["topic"]).strip()[:120] or "General"
    if "owner" in changes and changes["owner"] is not None:
        updates["owner"] = validate_owner_placeholder(changes["owner"])
    if "qc_owner" in changes and changes["qc_owner"] is not None:
        updates["qc_owner"] = validate_owner_placeholder(changes["qc_owner"])
    if "qc_level" in changes and changes["qc_level"] is not None:
        updates["qc_level"] = normalize_choice(changes["qc_level"], QC_LEVELS, "qc_level")
    if "priority" in changes and changes["priority"] is not None:
        updates["priority"] = normalize_choice(changes["priority"], PRIORITIES, "priority")
    if "risk" in changes and changes["risk"] is not None:
        updates["risk"] = normalize_choice(changes["risk"], RISK_LEVELS, "risk")
    if "notes" in changes and changes["notes"] is not None:
        updates["notes"] = str(changes["notes"]).strip()[:4000]
    if "milestone" in changes:
        updates["milestone_id"] = _resolve_milestone_id(db, current.study_id, changes["milestone"])
    elif "milestone_id" in changes:
        updates["milestone_id"] = _resolve_milestone_id(db, current.study_id, changes["milestone_id"])
    if "due_date" in changes:
        raw_due = changes["due_date"]
        if raw_due is None or str(raw_due).strip() == "":
            updates["due_date"] = None
        else:
            parsed = parse_date(raw_due)
            if not parsed:
                raise ValidationError(f"Invalid due_date '{raw_due}'.")
            updates["due_date"] = parsed

    if "owner" in updates or "qc_owner" in updates:
        AUTH.validate_assignment(db, updates.get("owner", current.owner), updates.get("qc_owner", current.qc_owner))

    if "status" in changes and changes["status"] is not None:
        new_status = normalize_choice(changes["status"], STATUS_VALUES, "status")
        if new_status != current.status:
            _guard_status(db, new_status, actor=actor, owner=current.owner)
            if not force_status:
                allowed_next = VALID_STATUS_TRANSITIONS.get(current.status, ())
                if new_status not in allowed_next:
                    raise ValidationError(
                        f"Cannot transition deliverable '{current.code}' from '{current.status}' to '{new_status}'. "
                        f"Allowed next statuses: {', '.join(allowed_next)}."
                    )
            updates["status"] = new_status
            updates["completed_at"] = utc_now() if new_status in DONE_STATUSES else None

    if not updates:
        return current

    now = utc_now()
    with db.tx():
        set_clause = ", ".join(f"{k} = ?" for k in updates) + ", updated_at = ?"
        db.execute(
            f"UPDATE deliverables SET {set_clause} WHERE id = ?",
            (*updates.values(), now, current.id),
        )
        for k, new_val in updates.items():
            if k == "completed_at":
                continue
            old_val = getattr(current, k)
            if old_val != new_val:
                db.record_audit(
                    actor=actor,
                    entity_type="deliverable",
                    entity_id=current.id,
                    action="status_transition" if k == "status" else "update",
                    field_name=k,
                    old_value=old_val,
                    new_value=new_val,
                    detail="forced transition" if (k == "status" and force_status) else "",
                    timestamp=now,
                )
        if "status" in updates:
            _flag_hook(db, current.id, status=updates["status"], actor=actor, timestamp=now)
        db.bump_revision()
    return get_deliverable(db, current.id)


def transition_status(
    db: TrackerDatabase,
    deliverable_id: int,
    new_status: str,
    *,
    actor: str = "system",
    note: str = "",
    force: bool = False,
    timestamp: str | None = None,
) -> Deliverable:
    """Transition a deliverable's workflow status with rule enforcement and audit logging."""
    current = get_deliverable(db, deliverable_id)
    target = normalize_choice(new_status, STATUS_VALUES, "status")
    if target == current.status:
        return current
    if not force:
        allowed = VALID_STATUS_TRANSITIONS.get(current.status, ())
        if target not in allowed:
            raise ValidationError(
                f"Cannot transition '{current.code}' from '{current.status}' to '{target}'. "
                f"Allowed: {', '.join(allowed)}."
            )
    _guard_status(db, target, actor=actor, owner=current.owner)
    return _write_status(db, current, target, actor=actor, note=note, force=force, timestamp=timestamp)


def _write_status(
    db: TrackerDatabase,
    current: Deliverable,
    target: str,
    *,
    actor: str,
    note: str = "",
    force: bool = False,
    timestamp: str | None = None,
) -> Deliverable:
    """Persist a status change (audit + flag hook). Internal: callers must have authorized it."""
    now = timestamp or utc_now()
    completed_at = now if target in DONE_STATUSES else None
    with db.tx():
        db.execute(
            "UPDATE deliverables SET status = ?, updated_at = ?, completed_at = ? WHERE id = ?",
            (target, now, completed_at, current.id),
        )
        db.record_audit(
            actor=actor,
            entity_type="deliverable",
            entity_id=current.id,
            action="status_transition",
            field_name="status",
            old_value=current.status,
            new_value=target,
            detail=note or ("forced" if force else ""),
            timestamp=now,
        )
        _flag_hook(db, current.id, status=target, actor=actor, timestamp=now)
        db.bump_revision()
    return get_deliverable(db, current.id)


def delete_deliverable(db: TrackerDatabase, deliverable_id: int, *, actor: str = "system") -> Deliverable:
    """Soft-delete a deliverable (recoverable via restore_deliverable)."""
    AUTH.require(db, actor, "deliverable.delete")
    current = get_deliverable(db, deliverable_id)
    now = utc_now()
    with db.tx():
        db.execute(
            "UPDATE deliverables SET deleted = 1, updated_at = ? WHERE id = ?",
            (now, current.id),
        )
        db.record_audit(
            actor=actor,
            entity_type="deliverable",
            entity_id=current.id,
            action="delete",
            old_value={"code": current.code, "title": current.title},
            timestamp=now,
        )
        _flag_hook(db, current.id, retired=True, actor=actor, timestamp=now)
        db.bump_revision()
    return get_deliverable(db, current.id, include_deleted=True)


def restore_deliverable(db: TrackerDatabase, deliverable_id: int, *, actor: str = "system") -> Deliverable:
    """Restore a soft-deleted deliverable."""
    AUTH.require(db, actor, "deliverable.delete")
    current = get_deliverable(db, deliverable_id, include_deleted=True)
    if not current.deleted:
        return current
    now = utc_now()
    with db.tx():
        db.execute(
            "UPDATE deliverables SET deleted = 0, updated_at = ? WHERE id = ?",
            (now, current.id),
        )
        db.record_audit(
            actor=actor,
            entity_type="deliverable",
            entity_id=current.id,
            action="restore",
            new_value={"code": current.code, "title": current.title},
            timestamp=now,
        )
        db.bump_revision()
    return get_deliverable(db, current.id)


def list_history(
    db: TrackerDatabase,
    deliverable_id: int | None = None,
    *,
    limit: int = 200,
) -> list[AuditEvent]:
    """Return audit history for one deliverable or across all deliverables."""
    return db.list_audit(
        entity_type="deliverable",
        entity_id=deliverable_id,
        limit=limit,
    )


# ---- CSV / TSV Spreadsheet Import & Export ---------------------------------------------------------

def parse_delimited_table(text: str) -> list[list[str]]:
    """Parse pasted TSV, CSV, or semicolon-delimited text into rows."""
    cleaned = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    if not cleaned.strip():
        return []
    first_line = cleaned.split("\n", 1)[0]
    delim = "\t" if "\t" in cleaned else (";" if first_line.count(";") > first_line.count(",") else ",")
    rows = list(csv.reader(io.StringIO(cleaned), delimiter=delim))
    while rows and not any(cell.strip() for cell in rows[-1]):
        rows.pop()
    return rows


def import_csv(
    db: TrackerDatabase,
    study_ref: int | str,
    text: str,
    *,
    actor: str = "import",
    auto_spec: bool = False,
) -> dict[str, Any]:
    """Import deliverables from CSV/TSV text, mapping headers automatically.

    Existing deliverable codes in the study are updated; new codes are inserted.
    """
    AUTH.require(db, actor, "deliverable.create")
    study = ST.get_study(db, study_ref)
    table = parse_delimited_table(text)
    if len(table) < 2:
        raise ValidationError("CSV/TSV input must include a header row and at least one data row.")

    headers = table[0]
    mapping = match_csv_headers(headers)
    if "title" not in mapping.values() and "code" not in mapping.values():
        raise ValidationError("CSV header must include at least a 'Title' or 'Code'/'Output ID' column.")

    existing_by_code = {
        d.code.upper(): d for d in list_deliverables(db, study_id=study.id, include_deleted=False)
    }
    created_ids: list[int] = []
    updated_ids: list[int] = []
    errors: list[dict[str, Any]] = []

    for row_idx, row in enumerate(table[1:], start=2):
        if not any(cell.strip() for cell in row):
            continue
        rec: dict[str, str] = {}
        for col_idx, field_key in mapping.items():
            if col_idx < len(row):
                rec[field_key] = row[col_idx].strip()

        code_val = rec.get("code") or rec.get("template_id") or f"DELIV-{row_idx - 1:03d}"
        title_val = rec.get("title") or code_val
        try:
            norm_code = normalize_identifier(code_val, "code").upper()
            if norm_code in existing_by_code:
                target = existing_by_code[norm_code]
                patch: dict[str, Any] = {}
                for field_name in (
                    "title",
                    "deliverable_type",
                    "template_id",
                    "topic",
                    "status",
                    "owner",
                    "qc_owner",
                    "qc_level",
                    "priority",
                    "risk",
                    "milestone",
                    "due_date",
                    "notes",
                ):
                    if rec.get(field_name):
                        patch[field_name] = rec[field_name]
                update_deliverable(db, target.id, actor=actor, force_status=True, **patch)
                updated_ids.append(target.id)
            else:
                created = create_deliverable(
                    db,
                    study.id,
                    code=norm_code,
                    title=title_val,
                    deliverable_type=rec.get("deliverable_type") or "Table",
                    template_id=rec.get("template_id") or "",
                    topic=rec.get("topic") or "General",
                    status=rec.get("status") or "Not started",
                    owner=rec.get("owner") or "",
                    qc_owner=rec.get("qc_owner") or "",
                    qc_level=rec.get("qc_level") or "Code review",
                    priority=rec.get("priority") or "Medium",
                    risk=rec.get("risk") or "Low",
                    milestone=rec.get("milestone") or None,
                    due_date=rec.get("due_date") or None,
                    notes=rec.get("notes") or "",
                    auto_spec=auto_spec,
                    actor=actor,
                )
                existing_by_code[created.code.upper()] = created
                created_ids.append(created.id)
        except Exception as exc:  # noqa: BLE001
            errors.append({"row": row_idx, "code": code_val, "error": str(exc)})

    return {
        "study_id": study.id,
        "mapping": {str(k): v for k, v in mapping.items()},
        "created": len(created_ids),
        "updated": len(updated_ids),
        "created_ids": created_ids,
        "updated_ids": updated_ids,
        "errors": errors,
    }


def export_csv_text(db: TrackerDatabase, *, study_id: int | None = None) -> str:
    """Serialize active deliverables into a UTF-8 CSV string."""
    items = list_deliverables(db, study_id=study_id)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "ID",
            "Study ID",
            "Code",
            "Title",
            "Type",
            "Template",
            "Topic",
            "Status",
            "Owner",
            "QC Owner",
            "QC Level",
            "Priority",
            "Risk",
            "Milestone",
            "Due Date",
            "Spec Linked",
            "Notes",
            "Updated At",
        ]
    )
    for d in items:
        writer.writerow(
            [
                d.id,
                d.study_id,
                d.code,
                d.title,
                d.deliverable_type,
                d.template_id,
                d.topic,
                d.status,
                d.owner,
                d.qc_owner,
                d.qc_level,
                d.priority,
                d.risk,
                d.milestone_code,
                d.due_date or "",
                "yes" if d.has_spec else "no",
                d.notes,
                d.updated_at,
            ]
        )
    return buf.getvalue()


# ---- Dashboard Analytics (adapted from zeal/tracker.py dashboard()) --------------------------------

def _open_flag_counts(db: TrackerDatabase, study_id: int | None) -> dict[str, int]:
    from . import protocol_versions as PV  # lazy import: protocol_versions imports this module

    return PV.flag_summary(db, study_id)


def compute_dashboard(
    db: TrackerDatabase,
    *,
    study_id: int | None = None,
    today: dt.date | None = None,
) -> dict[str, Any]:
    """Compute tracker KPIs, breakdowns, owner workload, risk matrix, and completion trend."""
    ref_day = today or dt.date.today()
    today_iso = ref_day.isoformat()
    week_iso = (ref_day + dt.timedelta(days=7)).isoformat()
    items = list_deliverables(db, study_id=study_id)

    total = len(items)
    done_items = [d for d in items if d.status in DONE_STATUSES]
    done_count = len(done_items)
    open_count = total - done_count
    percent = round(100.0 * done_count / total, 1) if total else 0.0

    def is_done(d: Deliverable) -> bool:
        return d.status in DONE_STATUSES

    def brief(d: Deliverable) -> dict[str, Any]:
        return {
            "id": d.id,
            "study_id": d.study_id,
            "code": d.code,
            "title": d.title,
            "type": d.deliverable_type,
            "status": d.status,
            "due_date": d.due_date,
            "owner": d.owner,
            "qc_owner": d.qc_owner,
            "milestone": d.milestone_code,
            "priority": d.priority,
            "risk": d.risk,
        }

    late = sorted(
        [d for d in items if not is_done(d) and d.due_date and d.due_date < today_iso],
        key=lambda x: x.due_date or "",
    )
    due_week = sorted(
        [d for d in items if not is_done(d) and d.due_date and today_iso <= d.due_date <= week_iso],
        key=lambda x: x.due_date or "",
    )
    waiting_qc = [d for d in items if d.status in ("Ready for QC", "In QC")]
    blocked = [d for d in items if d.status == "Blocked"]
    high_risk_open = [d for d in items if not is_done(d) and d.risk == "High"]

    def count_breakdown(
        attr: str,
        order: tuple[str, ...] = (),
        color_map: dict[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        counts: dict[str, int] = {}
        for d in items:
            raw = getattr(d, attr)
            key = str(raw) if raw not in (None, "") else "(unassigned)"
            counts[key] = counts.get(key, 0) + 1
        ordered_keys = (
            [k for k in order if k in counts]
            + sorted([k for k in counts if k not in order and k != "(unassigned)"])
            + (["(unassigned)"] if "(unassigned)" in counts else [])
        )
        return [
            {
                "value": k,
                "count": counts[k],
                "color": (color_map or {}).get(k, ""),
            }
            for k in ordered_keys
        ]

    # Risk x Priority heatmap for open deliverables
    matrix_cells = [
        [
            sum(1 for d in items if not is_done(d) and d.risk == r_lvl and d.priority == p_lvl)
            for p_lvl in PRIORITIES
        ]
        for r_lvl in RISK_LEVELS
    ]

    # Owner workload (primary owner and QC placeholder)
    owners = sorted({p for d in items for p in (d.owner, d.qc_owner) if p})
    workload: list[dict[str, Any]] = []
    for person in owners:
        as_owner = [d for d in items if d.owner == person]
        as_qc = [d for d in items if d.qc_owner == person]
        workload.append(
            {
                "owner": person,
                "primary": {
                    "total": len(as_owner),
                    "open": sum(1 for d in as_owner if not is_done(d)),
                    "by_status": {
                        st: sum(1 for d in as_owner if d.status == st)
                        for st in STATUS_VALUES
                        if any(d.status == st for d in as_owner)
                    },
                },
                "qc": {
                    "total": len(as_qc),
                    "open": sum(1 for d in as_qc if not is_done(d)),
                    "by_status": {
                        st: sum(1 for d in as_qc if d.status == st)
                        for st in STATUS_VALUES
                        if any(d.status == st for d in as_qc)
                    },
                },
            }
        )

    # Cumulative completion progress over time from audit log
    active_ids = {str(d.id) for d in items}
    by_day: dict[str, int] = {}
    for ev in reversed(db.list_audit(entity_type="deliverable", limit=5000)):
        if ev.entity_id not in active_ids:
            continue
        if ev.action == "status_transition" and ev.new_value in DONE_STATUSES and ev.old_value not in DONE_STATUSES:
            day = ev.timestamp[:10]
            by_day[day] = by_day.get(day, 0) + 1
        elif ev.action == "create" and isinstance(ev.new_value, dict) and ev.new_value.get("status") in DONE_STATUSES:
            day = ev.timestamp[:10]
            by_day[day] = by_day.get(day, 0) + 1

    progress: list[dict[str, Any]] = []
    cumulative = 0
    for day in sorted(by_day):
        cumulative += by_day[day]
        progress.append({"day": day, "done": by_day[day], "cumulative": cumulative})

    spec_linked = sum(1 for d in items if d.has_spec)
    spec_coverage_pct = round(100.0 * spec_linked / total, 1) if total else 0.0

    return {
        "study_id": study_id,
        "today": today_iso,
        "total": total,
        "done": done_count,
        "open": open_count,
        "percent": percent,
        "spec_linked": spec_linked,
        "spec_coverage_pct": spec_coverage_pct,
        "late_count": len(late),
        "week_count": len(due_week),
        "waiting_qc_count": len(waiting_qc),
        "blocked_count": len(blocked),
        "high_risk_open_count": len(high_risk_open),
        "late": [brief(d) for d in late],
        "due_week": [brief(d) for d in due_week],
        "waiting_qc": [brief(d) for d in waiting_qc],
        "blocked": [brief(d) for d in blocked],
        "by": {
            "status": count_breakdown("status", STATUS_VALUES, STATUS_COLORS),
            "type": count_breakdown("deliverable_type", DELIVERABLE_TYPES),
            "topic": count_breakdown("topic"),
            "qc_level": count_breakdown("qc_level", QC_LEVELS, QC_COLORS),
            "priority": count_breakdown("priority", PRIORITIES, PRIORITY_COLORS),
            "risk": count_breakdown("risk", RISK_LEVELS, RISK_COLORS),
            "milestone": count_breakdown("milestone_code"),
        },
        "risk_matrix": {
            "rows": list(RISK_LEVELS),
            "cols": list(PRIORITIES),
            "cells": matrix_cells,
        },
        "workload": workload,
        "progress": progress,
        "flags": _open_flag_counts(db, study_id),
    }
