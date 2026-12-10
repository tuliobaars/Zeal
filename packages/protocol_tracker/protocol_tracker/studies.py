# SPDX-License-Identifier: MIT
"""Study & protocol registration, therapeutic profiles, arms, and milestone management.

Ports Zeal's fictitious study metadata structures (`zeal/studies.py` & `studies.json`)
into a clean SQLite-backed study registry with zero external dependencies.
"""
from __future__ import annotations

import functools
import json
from pathlib import Path
from typing import Any

from . import auth as AUTH
from .db import TrackerDatabase
from .models import (
    ConflictError,
    MILESTONE_STATUSES,
    Milestone,
    NotFoundError,
    STUDY_PHASES,
    STUDY_STATUSES,
    Study,
    StudyArm,
    ValidationError,
    normalize_choice,
    normalize_identifier,
    parse_date,
    utc_now,
)

DATA_DIR = Path(__file__).resolve().parent / "data"
PROFILES_FILE = DATA_DIR / "synthetic" / "study_profiles.json"


@functools.lru_cache(maxsize=1)
def load_study_profiles() -> dict[str, Any]:
    """Load the bundled synthetic clinical study profiles."""
    return json.loads(PROFILES_FILE.read_text(encoding="utf-8"))


def list_profiles() -> list[dict[str, Any]]:
    """Return summary descriptors for all bundled synthetic study profiles."""
    profiles = load_study_profiles()["profiles"]
    return [dict(p) for p in profiles.values()]


def get_profile(profile_key: str) -> dict[str, Any]:
    """Return a single synthetic study profile by key."""
    profiles = load_study_profiles()["profiles"]
    key = (profile_key or "").strip().lower()
    if key not in profiles:
        raise NotFoundError(
            f"Unknown study profile '{profile_key}'. Available: {', '.join(sorted(profiles))}."
        )
    return dict(profiles[key])


def _load_arms(db: TrackerDatabase, study_id: int) -> list[StudyArm]:
    rows = db.query(
        "SELECT * FROM study_arms WHERE study_id = ? ORDER BY rank ASC, id ASC",
        (study_id,),
    )
    return [
        StudyArm(
            key=r["arm_key"],
            label=r["label"],
            short=r["short"],
            ratio=float(r["ratio"]),
            rank=int(r["rank"]),
        )
        for r in rows
    ]


def _load_milestones(db: TrackerDatabase, study_id: int) -> list[Milestone]:
    rows = db.query(
        "SELECT * FROM milestones WHERE study_id = ? ORDER BY target_date ASC, id ASC",
        (study_id,),
    )
    return [
        Milestone(
            id=int(r["id"]),
            study_id=int(r["study_id"]),
            code=r["code"],
            name=r["name"],
            target_date=r["target_date"],
            status=r["status"],
            description=r["description"],
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )
        for r in rows
    ]


def _row_to_study(db: TrackerDatabase, row: Any) -> Study:
    sid = int(row["id"])
    return Study(
        id=sid,
        study_code=row["study_code"],
        title=row["title"],
        protocol_version=row["protocol_version"],
        sponsor=row["sponsor"],
        therapeutic_area=row["therapeutic_area"],
        indication=row["indication"],
        phase=row["phase"],
        design=row["design"],
        allocation=row["allocation"],
        investigational_drug=row["investigational_drug"],
        summary=row["summary"],
        target_enrollment=int(row["target_enrollment"]),
        primary_endpoint=row["primary_endpoint"],
        status=row["status"],
        profile_key=row["profile_key"],
        arms=_load_arms(db, sid),
        milestones=_load_milestones(db, sid),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def register_study(
    db: TrackerDatabase,
    *,
    study_code: str,
    title: str,
    protocol_version: str = "v1.0",
    sponsor: str = "Acme Therapeutics",
    therapeutic_area: str = "General",
    indication: str = "",
    phase: str = "Phase 3",
    design: str = "",
    allocation: str = "1:1",
    investigational_drug: str = "",
    summary: str = "",
    target_enrollment: int = 200,
    primary_endpoint: str = "",
    status: str = "Active",
    profile_key: str = "",
    arms: list[dict[str, Any]] | None = None,
    actor: str = "system",
) -> Study:
    """Register a new clinical study/protocol in SQLite."""
    AUTH.require(db, actor, "study.write")
    code = normalize_identifier(study_code, "study_code").upper()
    clean_title = str(title or "").strip()
    if not clean_title:
        raise ValidationError("Study title cannot be empty.")
    clean_phase = normalize_choice(phase, STUDY_PHASES, "phase", default="Phase 3")
    clean_status = normalize_choice(status, STUDY_STATUSES, "status", default="Active")
    try:
        enrollment = int(target_enrollment)
    except (TypeError, ValueError):
        raise ValidationError("target_enrollment must be a positive integer.") from None
    if enrollment < 1 or enrollment > 100000:
        raise ValidationError("target_enrollment must be between 1 and 100,000.")

    existing = db.query_one("SELECT id FROM studies WHERE LOWER(study_code) = LOWER(?)", (code,))
    if existing is not None:
        raise ConflictError(f"Study '{code}' is already registered.")

    now = utc_now()
    with db.tx():
        study_id = db.insert(
            """
            INSERT INTO studies(
                study_code, title, protocol_version, sponsor, therapeutic_area,
                indication, phase, design, allocation, investigational_drug, summary,
                target_enrollment, primary_endpoint, status, profile_key, created_at, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                code,
                clean_title[:200],
                str(protocol_version or "v1.0").strip()[:40],
                str(sponsor or "Acme Therapeutics").strip()[:120],
                str(therapeutic_area or "General").strip()[:80],
                str(indication or "").strip()[:200],
                clean_phase,
                str(design or "").strip()[:240],
                str(allocation or "1:1").strip()[:40],
                str(investigational_drug or "").strip()[:120],
                str(summary or "").strip()[:1000],
                enrollment,
                str(primary_endpoint or "").strip()[:120],
                clean_status,
                str(profile_key or "").strip()[:64],
                now,
                now,
            ),
        )
        for idx, arm in enumerate(arms or []):
            arm_key = normalize_identifier(arm.get("key") or f"arm_{idx + 1}", "arm.key").lower()
            arm_label = str(arm.get("label") or arm_key).strip()
            db.execute(
                "INSERT INTO study_arms(study_id, arm_key, label, short, ratio, rank) VALUES(?, ?, ?, ?, ?, ?)",
                (
                    study_id,
                    arm_key,
                    arm_label[:160],
                    str(arm.get("short") or arm_label[:32]).strip()[:60],
                    float(arm.get("ratio", 1.0)),
                    int(arm.get("rank", idx + 1)),
                ),
            )
        db.record_audit(
            actor=actor,
            entity_type="study",
            entity_id=study_id,
            action="create",
            new_value={"study_code": code, "title": clean_title, "protocol_version": protocol_version},
        )
        db.bump_revision()
    return get_study(db, study_id)


def register_from_profile(
    db: TrackerDatabase,
    profile_key: str,
    *,
    study_code: str | None = None,
    protocol_version: str = "v1.0",
    status: str = "Active",
    actor: str = "system",
) -> Study:
    """Register a study pre-populated from one of Zeal's bundled synthetic study profiles."""
    prof = get_profile(profile_key)
    default_arms_count = int(prof.get("default_arms", 2))
    arms = [a for a in prof.get("arms", []) if int(a.get("rank", 1)) <= default_arms_count]
    return register_study(
        db,
        study_code=study_code or prof["study_code"],
        title=prof["title"],
        protocol_version=protocol_version,
        sponsor=prof.get("sponsor", "Acme Therapeutics"),
        therapeutic_area=prof["therapeutic_area"],
        indication=prof["indication"],
        phase=prof["phase"],
        design=prof["design"],
        allocation=prof["allocation"],
        investigational_drug=prof["investigational_drug"],
        summary=prof["summary"],
        target_enrollment=int(prof["target_enrollment"]),
        primary_endpoint=prof["primary_endpoint"],
        status=status,
        profile_key=prof["profile_key"],
        arms=arms,
        actor=actor,
    )


def get_study(db: TrackerDatabase, study_ref: int | str) -> Study:
    """Fetch a study by numeric ID or study_code."""
    if isinstance(study_ref, int) or (isinstance(study_ref, str) and study_ref.isdigit()):
        row = db.query_one("SELECT * FROM studies WHERE id = ?", (int(study_ref),))
    else:
        row = db.query_one("SELECT * FROM studies WHERE LOWER(study_code) = LOWER(?)", (str(study_ref).strip(),))
    if row is None:
        raise NotFoundError(f"Study '{study_ref}' not found.")
    return _row_to_study(db, row)


def list_studies(
    db: TrackerDatabase,
    *,
    therapeutic_area: str | None = None,
    status: str | None = None,
    query: str | None = None,
) -> list[Study]:
    """List registered studies with optional area, status, and keyword filters."""
    sql = "SELECT * FROM studies WHERE 1 = 1"
    params: list[Any] = []
    if therapeutic_area:
        sql += " AND LOWER(therapeutic_area) = LOWER(?)"
        params.append(therapeutic_area.strip())
    if status:
        sql += " AND LOWER(status) = LOWER(?)"
        params.append(status.strip())
    sql += " ORDER BY id ASC"
    studies = [_row_to_study(db, r) for r in db.query(sql, params)]
    if query and query.strip():
        needle = query.strip().lower()
        studies = [
            s
            for s in studies
            if needle in s.study_code.lower()
            or needle in s.title.lower()
            or needle in s.therapeutic_area.lower()
            or needle in s.indication.lower()
            or needle in s.investigational_drug.lower()
        ]
    return studies


def update_study(
    db: TrackerDatabase,
    study_ref: int | str,
    *,
    actor: str = "system",
    **changes: Any,
) -> Study:
    """Update mutable metadata fields on a registered study."""
    AUTH.require(db, actor, "study.write")
    study = get_study(db, study_ref)
    allowed = {
        "title",
        "protocol_version",
        "sponsor",
        "therapeutic_area",
        "indication",
        "phase",
        "design",
        "allocation",
        "investigational_drug",
        "summary",
        "target_enrollment",
        "primary_endpoint",
        "status",
    }
    updates: dict[str, Any] = {}
    for key, val in changes.items():
        if key not in allowed or val is None:
            continue
        if key == "phase":
            updates[key] = normalize_choice(val, STUDY_PHASES, "phase")
        elif key == "status":
            updates[key] = normalize_choice(val, STUDY_STATUSES, "status")
        elif key == "target_enrollment":
            enr = int(val)
            if enr < 1 or enr > 100000:
                raise ValidationError("target_enrollment must be between 1 and 100,000.")
            updates[key] = enr
        elif key == "title":
            clean = str(val).strip()
            if not clean:
                raise ValidationError("Study title cannot be empty.")
            updates[key] = clean[:200]
        else:
            updates[key] = str(val).strip()[:1000]

    if not updates:
        return study

    now = utc_now()
    with db.tx():
        set_clause = ", ".join(f"{k} = ?" for k in updates) + ", updated_at = ?"
        db.execute(f"UPDATE studies SET {set_clause} WHERE id = ?", (*updates.values(), now, study.id))
        for k, new_val in updates.items():
            old_val = getattr(study, k)
            if old_val != new_val:
                db.record_audit(
                    actor=actor,
                    entity_type="study",
                    entity_id=study.id,
                    action="update",
                    field_name=k,
                    old_value=old_val,
                    new_value=new_val,
                )
        db.bump_revision()
    return get_study(db, study.id)


def delete_study(db: TrackerDatabase, study_ref: int | str, *, actor: str = "system") -> dict[str, Any]:
    """Delete a study and cascade-remove its arms, milestones, deliverables, and specs."""
    AUTH.require(db, actor, "study.write")
    study = get_study(db, study_ref)
    with db.tx():
        db.execute("DELETE FROM studies WHERE id = ?", (study.id,))
        db.record_audit(
            actor=actor,
            entity_type="study",
            entity_id=study.id,
            action="delete",
            old_value={"study_code": study.study_code, "title": study.title},
        )
        db.bump_revision()
    return {"deleted": True, "id": study.id, "study_code": study.study_code}


def upsert_arms(
    db: TrackerDatabase,
    study_ref: int | str,
    arms: list[dict[str, Any]],
    *,
    actor: str = "system",
) -> dict[str, list[str]]:
    """Add new treatment arms and update label/short/ratio/rank of existing ones (matched by key).

    Non-destructive: arms that are not listed are kept. Returns the added and updated arm keys.
    """
    AUTH.require(db, actor, "study.write")
    study = get_study(db, study_ref)
    existing = {a.key: a for a in study.arms}
    added: list[str] = []
    updated: list[str] = []
    with db.tx():
        for idx, arm in enumerate(arms):
            key = normalize_identifier(arm.get("key") or f"arm_{idx + 1}", "arm.key").lower()
            label = str(arm.get("label") or key).strip()[:160]
            short = str(arm.get("short") or label[:32]).strip()[:60]
            try:
                ratio = float(arm.get("ratio", 1.0))
            except (TypeError, ValueError):
                raise ValidationError(f"Arm '{key}': ratio must be a number.") from None
            if ratio <= 0:
                raise ValidationError(f"Arm '{key}': ratio must be positive.")
            rank = int(arm.get("rank", idx + 1))
            current = existing.get(key)
            if current is None:
                db.execute(
                    "INSERT INTO study_arms(study_id, arm_key, label, short, ratio, rank) VALUES(?, ?, ?, ?, ?, ?)",
                    (study.id, key, label, short, ratio, rank),
                )
                db.record_audit(actor=actor, entity_type="study", entity_id=study.id, action="arm_create",
                                field_name=key, new_value={"label": label, "short": short, "ratio": ratio})
                added.append(key)
            elif (current.label, current.short, current.ratio, current.rank) != (label, short, ratio, rank):
                db.execute(
                    "UPDATE study_arms SET label = ?, short = ?, ratio = ?, rank = ? WHERE study_id = ? AND arm_key = ?",
                    (label, short, ratio, rank, study.id, key),
                )
                db.record_audit(actor=actor, entity_type="study", entity_id=study.id, action="arm_update",
                                field_name=key,
                                old_value={"label": current.label, "short": current.short, "ratio": current.ratio},
                                new_value={"label": label, "short": short, "ratio": ratio})
                updated.append(key)
        if added or updated:
            db.bump_revision()
    return {"added": added, "updated": updated}


# ---- Milestones -------------------------------------------------------------------------------------

def add_milestone(
    db: TrackerDatabase,
    study_ref: int | str,
    *,
    code: str,
    name: str,
    target_date: str,
    status: str = "Planned",
    description: str = "",
    actor: str = "system",
) -> Milestone:
    """Create a target delivery milestone for a study."""
    AUTH.require(db, actor, "study.write")
    study = get_study(db, study_ref)
    clean_code = normalize_identifier(code, "milestone.code").upper()
    clean_name = str(name or "").strip()
    if not clean_name:
        raise ValidationError("Milestone name cannot be empty.")
    parsed_date = parse_date(target_date)
    if not parsed_date:
        raise ValidationError(f"Invalid milestone target_date '{target_date}'. Use YYYY-MM-DD.")
    clean_status = normalize_choice(status, MILESTONE_STATUSES, "milestone.status", default="Planned")

    existing = db.query_one(
        "SELECT id FROM milestones WHERE study_id = ? AND LOWER(code) = LOWER(?)",
        (study.id, clean_code),
    )
    if existing is not None:
        raise ConflictError(f"Milestone '{clean_code}' already exists in study '{study.study_code}'.")

    now = utc_now()
    with db.tx():
        mid = db.insert(
            "INSERT INTO milestones(study_id, code, name, target_date, status, description, created_at, updated_at) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
            (study.id, clean_code, clean_name[:160], parsed_date, clean_status, str(description or "").strip()[:500], now, now),
        )
        db.record_audit(
            actor=actor,
            entity_type="milestone",
            entity_id=mid,
            action="create",
            new_value={"study_id": study.id, "code": clean_code, "target_date": parsed_date},
        )
        db.bump_revision()
    return get_milestone(db, mid)


def get_milestone(db: TrackerDatabase, milestone_id: int) -> Milestone:
    row = db.query_one("SELECT * FROM milestones WHERE id = ?", (int(milestone_id),))
    if row is None:
        raise NotFoundError(f"Milestone {milestone_id} not found.")
    return Milestone(
        id=int(row["id"]),
        study_id=int(row["study_id"]),
        code=row["code"],
        name=row["name"],
        target_date=row["target_date"],
        status=row["status"],
        description=row["description"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def list_milestones(db: TrackerDatabase, study_ref: int | str) -> list[Milestone]:
    study = get_study(db, study_ref)
    return _load_milestones(db, study.id)


def update_milestone(
    db: TrackerDatabase,
    milestone_id: int,
    *,
    actor: str = "system",
    **changes: Any,
) -> Milestone:
    AUTH.require(db, actor, "study.write")
    ms = get_milestone(db, milestone_id)
    updates: dict[str, Any] = {}
    if "name" in changes and changes["name"] is not None:
        clean = str(changes["name"]).strip()
        if not clean:
            raise ValidationError("Milestone name cannot be empty.")
        updates["name"] = clean[:160]
    if "target_date" in changes and changes["target_date"] is not None:
        parsed = parse_date(changes["target_date"])
        if not parsed:
            raise ValidationError(f"Invalid target_date '{changes['target_date']}'.")
        updates["target_date"] = parsed
    if "status" in changes and changes["status"] is not None:
        updates["status"] = normalize_choice(changes["status"], MILESTONE_STATUSES, "milestone.status")
    if "description" in changes and changes["description"] is not None:
        updates["description"] = str(changes["description"]).strip()[:500]
    if not updates:
        return ms
    now = utc_now()
    with db.tx():
        set_clause = ", ".join(f"{k} = ?" for k in updates) + ", updated_at = ?"
        db.execute(f"UPDATE milestones SET {set_clause} WHERE id = ?", (*updates.values(), now, ms.id))
        db.record_audit(
            actor=actor,
            entity_type="milestone",
            entity_id=ms.id,
            action="update",
            new_value=updates,
        )
        db.bump_revision()
    return get_milestone(db, ms.id)


def delete_milestone(db: TrackerDatabase, milestone_id: int, *, actor: str = "system") -> dict[str, Any]:
    AUTH.require(db, actor, "study.write")
    ms = get_milestone(db, milestone_id)
    with db.tx():
        db.execute("DELETE FROM milestones WHERE id = ?", (ms.id,))
        db.record_audit(
            actor=actor,
            entity_type="milestone",
            entity_id=ms.id,
            action="delete",
            old_value={"code": ms.code, "name": ms.name},
        )
        db.bump_revision()
    return {"deleted": True, "id": ms.id, "code": ms.code}
