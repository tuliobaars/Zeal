# SPDX-License-Identifier: MIT
"""Protocol/SAP version snapshots, stored diffs, and deliverable impact flags.

* Every import stores a snapshot of the parsed document in ``protocol_versions``
  (deduplicated against the *latest* snapshot of the same study + document type,
  by a content hash that ignores file name/format, so the same content imported as
  .md and .docx is stored once, while a forced downgrade is still recorded).
* When a new version arrives, it is diffed against the previous snapshot
  (:mod:`protocol_tracker.protocol_diff`) and affected deliverables are flagged in
  ``deliverable_flags``: ``stale`` / ``reqc`` / ``schedule`` / ``removed``.
* There is at most one *open* flag per deliverable and type: later amendments merge
  their reasons into it and escalate its severity.
* Flags resolve automatically through the normal workflow (see
  :func:`auto_resolve_for_status`) or manually via :func:`resolve_flags`.
  Workflow status itself is never changed by an import.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import hashlib
import json
from typing import Any, Iterable

from . import auth as AUTH
from . import deliverables as D
from . import specs as SP
from . import studies as ST
from .db import TrackerDatabase
from .models import NotFoundError, ValidationError, utc_now
from .protocol_diff import (
    DeliverableImpact,
    DeliverableView,
    DocumentDiff,
    classify_impact,
    diff_documents,
    study_level_notes,
)
from .protocol_parser import ParsedDocument, normalize_version

FLAG_TYPES = ("stale", "reqc", "schedule", "removed")
FLAG_STATUSES = ("open", "resolved")
_SEVERITY = {"schedule": 0, "minor": 1, "major": 2, "removed": 3}

# Workflow status -> flag types it resolves automatically.
AUTO_RESOLVE: dict[str, tuple[str, ...]] = {
    "Ready for QC": ("stale",),
    "In QC": ("stale",),
    "Done": ("stale", "reqc", "schedule"),
}


# ---- Records ----------------------------------------------------------------------------------------

@dataclass
class VersionRecord:
    id: int
    study_id: int
    document_type: str
    document_version: str
    protocol_version: str
    document_date: str | None
    source_name: str
    source_format: str
    sha256: str
    content_hash: str
    parser_version: str
    imported_at: str
    imported_by: str
    snapshot: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def label(self) -> str:
        return self.document_version if self.document_type == "sap" else self.protocol_version

    def document(self) -> ParsedDocument:
        return ParsedDocument.from_dict(self.snapshot)

    def to_dict(self, *, include_snapshot: bool = False) -> dict[str, Any]:
        data = asdict(self)
        data["label"] = self.label
        if not include_snapshot:
            data.pop("snapshot")
        return data


@dataclass
class Flag:
    id: int
    deliverable_id: int
    deliverable_code: str
    study_id: int
    flag_type: str
    impact: str
    from_version_id: int | None
    to_version_id: int | None
    reasons: list[str]
    status: str
    created_at: str
    created_by: str
    updated_at: str
    resolved_at: str | None
    resolved_by: str
    resolution: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _row_to_version(row: Any, *, with_snapshot: bool = True) -> VersionRecord:
    return VersionRecord(
        id=int(row["id"]),
        study_id=int(row["study_id"]),
        document_type=row["document_type"],
        document_version=row["document_version"],
        protocol_version=row["protocol_version"],
        document_date=row["document_date"],
        source_name=row["source_name"],
        source_format=row["source_format"],
        sha256=row["sha256"],
        content_hash=row["content_hash"],
        parser_version=row["parser_version"],
        imported_at=row["imported_at"],
        imported_by=row["imported_by"],
        snapshot=json.loads(row["snapshot_json"]) if with_snapshot else {},
    )


def _row_to_flag(row: Any) -> Flag:
    return Flag(
        id=int(row["id"]),
        deliverable_id=int(row["deliverable_id"]),
        deliverable_code=row["deliverable_code"],
        study_id=int(row["study_id"]),
        flag_type=row["flag_type"],
        impact=row["impact"],
        from_version_id=int(row["from_version_id"]) if row["from_version_id"] is not None else None,
        to_version_id=int(row["to_version_id"]) if row["to_version_id"] is not None else None,
        reasons=json.loads(row["reasons_json"] or "[]"),
        status=row["status"],
        created_at=row["created_at"],
        created_by=row["created_by"],
        updated_at=row["updated_at"],
        resolved_at=row["resolved_at"],
        resolved_by=row["resolved_by"],
        resolution=row["resolution"],
    )


# ---- Snapshots --------------------------------------------------------------------------------------

def content_hash(doc: ParsedDocument) -> str:
    """Hash of the document *content* (independent of file name, format and parser warnings)."""
    canonical = json.dumps(doc.content_dict(), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def latest_version(db: TrackerDatabase, study_id: int, document_type: str) -> VersionRecord | None:
    row = db.query_one(
        "SELECT * FROM protocol_versions WHERE study_id = ? AND document_type = ? ORDER BY id DESC LIMIT 1",
        (int(study_id), document_type),
    )
    return _row_to_version(row) if row is not None else None


def record_version(
    db: TrackerDatabase, study_id: int, doc: ParsedDocument, *, actor: str = "system"
) -> tuple[VersionRecord | None, VersionRecord | None]:
    """Store ``doc`` unless identical to the latest snapshot. Returns (new record or None, previous record)."""
    previous = latest_version(db, study_id, doc.document_type)
    chash = content_hash(doc)
    if previous is not None and previous.content_hash == chash:
        return None, previous
    now = utc_now()
    with db.tx():
        vid = db.insert(
            "INSERT INTO protocol_versions(study_id, document_type, document_version, protocol_version, document_date, "
            "source_name, source_format, sha256, content_hash, parser_version, snapshot_json, imported_at, imported_by) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(study_id), doc.document_type, doc.document_version, doc.protocol_version, doc.document_date,
                doc.source_name[:240], doc.source_format, doc.sha256, chash, doc.parser_version,
                json.dumps(doc.to_dict(), ensure_ascii=False), now, actor or "system",
            ),
        )
        db.record_audit(
            actor=actor, entity_type="study", entity_id=study_id, action="version_recorded",
            new_value={"version_id": vid, "document_type": doc.document_type, "version": doc.document_version,
                       "protocol_version": doc.protocol_version, "sha256": doc.sha256},
        )
        db.bump_revision()
    return get_version(db, vid), previous


def get_version(db: TrackerDatabase, version_id: int) -> VersionRecord:
    row = db.query_one("SELECT * FROM protocol_versions WHERE id = ?", (int(version_id),))
    if row is None:
        raise NotFoundError(f"Protocol version {version_id} not found.")
    return _row_to_version(row)


def list_versions(db: TrackerDatabase, study_ref: int | str, document_type: str | None = None) -> list[VersionRecord]:
    study = ST.get_study(db, study_ref)
    sql = "SELECT * FROM protocol_versions WHERE study_id = ?"
    params: list[Any] = [study.id]
    if document_type:
        sql += " AND document_type = ?"
        params.append(_doc_type(document_type))
    sql += " ORDER BY id ASC"
    return [_row_to_version(r, with_snapshot=False) for r in db.query(sql, params)]


def _doc_type(value: str) -> str:
    v = str(value or "").strip().lower()
    if v not in ("protocol", "sap"):
        raise ValidationError("Document type must be 'protocol' or 'sap'.")
    return v


def resolve_version(db: TrackerDatabase, study_id: int, document_type: str, ref: int | str) -> VersionRecord:
    """Find a snapshot by id (``#12`` / ``12`` when it belongs to the study) or by version label (``2.0`` / ``v2.0``)."""
    text = str(ref).strip().lstrip("#")
    if text.isdigit():
        row = db.query_one(
            "SELECT * FROM protocol_versions WHERE id = ? AND study_id = ? AND document_type = ?",
            (int(text), int(study_id), document_type),
        )
        if row is not None:
            return _row_to_version(row)
    wanted = normalize_version(text)
    if wanted:
        column = "document_version" if document_type == "sap" else "protocol_version"
        for row in db.query(
            "SELECT * FROM protocol_versions WHERE study_id = ? AND document_type = ? ORDER BY id DESC",
            (int(study_id), document_type),
        ):
            if normalize_version(row[column]) == wanted:
                return _row_to_version(row)
    raise NotFoundError(f"No stored {document_type} version matching '{ref}'.")


# ---- Diff & impact ----------------------------------------------------------------------------------

def deliverable_views(db: TrackerDatabase, study_id: int) -> list[DeliverableView]:
    specs = {s.deliverable_id: s for s in SP.list_specs(db, study_id=study_id)}
    views = []
    for d in D.list_deliverables(db, study_id=study_id):
        spec = specs.get(d.id)
        views.append(
            DeliverableView(
                id=d.id, code=d.code, status=d.status, deliverable_type=d.deliverable_type,
                milestone_code=d.milestone_code,
                population=spec.population if spec else "",
                population_filter=spec.population_filter if spec else "",
                datasets=list(spec.datasets) if spec else [],
            )
        )
    return views


def diff_versions(
    db: TrackerDatabase,
    study_ref: int | str,
    *,
    document_type: str = "protocol",
    from_ref: int | str | None = None,
    to_ref: int | str | None = None,
) -> dict[str, Any]:
    """Diff two stored snapshots (default: the latest against the one before it) with an impact preview."""
    study = ST.get_study(db, study_ref)
    dtype = _doc_type(document_type)
    history = list_versions(db, study.id, dtype)
    if len(history) < 2 and (from_ref is None or to_ref is None):
        raise NotFoundError(
            f"Study {study.study_code} has {len(history)} stored {dtype} version(s); at least two are needed to diff."
        )
    to_rec = resolve_version(db, study.id, dtype, to_ref) if to_ref is not None else get_version(db, history[-1].id)
    if from_ref is not None:
        from_rec = resolve_version(db, study.id, dtype, from_ref)
    else:
        earlier = [v for v in history if v.id < to_rec.id]
        if not earlier:
            raise NotFoundError(f"No stored {dtype} version before #{to_rec.id}.")
        from_rec = get_version(db, earlier[-1].id)
    diff = diff_documents(from_rec.snapshot, to_rec.snapshot)
    impacts = classify_impact(diff, deliverable_views(db, study.id))
    return {
        "study_id": study.id,
        "study_code": study.study_code,
        "from_version": from_rec.to_dict(),
        "to_version": to_rec.to_dict(),
        "diff": diff,
        "impacts": impacts,
        "study_notes": study_level_notes(diff),
    }


# ---- Flags ------------------------------------------------------------------------------------------

_FLAG_SELECT = (
    "SELECT f.*, d.code AS deliverable_code FROM deliverable_flags f "
    "JOIN deliverables d ON d.id = f.deliverable_id"
)


def apply_impacts(
    db: TrackerDatabase,
    study_id: int,
    impacts: Iterable[DeliverableImpact],
    *,
    from_version_id: int | None,
    to_version_id: int | None,
    actor: str = "system",
) -> list[dict[str, Any]]:
    """Raise (or merge into open) flags for each impacted deliverable. Returns what was done."""
    now = utc_now()
    results: list[dict[str, Any]] = []
    with db.tx():
        for im in impacts:
            for flag_type in im.flags:
                impact = {"stale": im.content_level, "reqc": im.content_level}.get(flag_type, flag_type)
                flag_reasons = im.reasons_for(flag_type)
                row = db.query_one(
                    "SELECT * FROM deliverable_flags WHERE deliverable_id = ? AND flag_type = ? AND status = 'open'",
                    (im.deliverable_id, flag_type),
                )
                if row is None:
                    fid = db.insert(
                        "INSERT INTO deliverable_flags(deliverable_id, study_id, flag_type, impact, from_version_id, "
                        "to_version_id, reasons_json, status, created_at, created_by, updated_at) "
                        "VALUES(?, ?, ?, ?, ?, ?, ?, 'open', ?, ?, ?)",
                        (im.deliverable_id, int(study_id), flag_type, impact, from_version_id, to_version_id,
                         json.dumps(flag_reasons, ensure_ascii=False), now, actor or "system", now),
                    )
                    action = "raised"
                else:
                    fid = int(row["id"])
                    reasons = json.loads(row["reasons_json"] or "[]")
                    reasons += [r for r in flag_reasons if r not in reasons]
                    merged_impact = max((row["impact"], impact), key=lambda x: _SEVERITY.get(x, 0))
                    db.execute(
                        "UPDATE deliverable_flags SET impact = ?, to_version_id = ?, reasons_json = ?, updated_at = ? "
                        "WHERE id = ?",
                        (merged_impact, to_version_id, json.dumps(reasons, ensure_ascii=False), now, fid),
                    )
                    action = "merged"
                db.record_audit(
                    actor=actor, entity_type="deliverable", entity_id=im.deliverable_id, action=f"flag_{action}",
                    field_name=flag_type, new_value={"flag_id": fid, "impact": impact, "reasons": flag_reasons},
                    timestamp=now,
                )
                results.append({"flag_id": fid, "deliverable_id": im.deliverable_id, "code": im.code,
                                "flag_type": flag_type, "impact": impact, "action": action})
        if results:
            db.bump_revision()
    return results


def list_flags(
    db: TrackerDatabase,
    *,
    study_ref: int | str | None = None,
    deliverable_id: int | None = None,
    status: str | None = "open",
    flag_type: str | None = None,
    include_deleted: bool = False,
) -> list[Flag]:
    sql = _FLAG_SELECT + (" WHERE 1 = 1" if include_deleted else " WHERE d.deleted = 0")
    params: list[Any] = []
    if study_ref is not None:
        sql += " AND f.study_id = ?"
        params.append(ST.get_study(db, study_ref).id)
    if deliverable_id is not None:
        sql += " AND f.deliverable_id = ?"
        params.append(int(deliverable_id))
    if status and status != "all":
        if status not in FLAG_STATUSES:
            raise ValidationError(f"Flag status must be one of: {', '.join(FLAG_STATUSES)}, all.")
        sql += " AND f.status = ?"
        params.append(status)
    if flag_type:
        if flag_type not in FLAG_TYPES:
            raise ValidationError(f"Flag type must be one of: {', '.join(FLAG_TYPES)}.")
        sql += " AND f.flag_type = ?"
        params.append(flag_type)
    sql += " ORDER BY f.id ASC"
    return [_row_to_flag(r) for r in db.query(sql, params)]


def get_flag(db: TrackerDatabase, flag_id: int) -> Flag:
    row = db.query_one(_FLAG_SELECT + " WHERE f.id = ?", (int(flag_id),))
    if row is None:
        raise NotFoundError(f"Flag {flag_id} not found.")
    return _row_to_flag(row)


def resolve_flags(
    db: TrackerDatabase, flag_ids: Iterable[int], *, actor: str = "system", note: str = ""
) -> list[Flag]:
    """Manually resolve open flags (already-resolved flags are returned unchanged)."""
    ids = [int(f) for f in flag_ids]
    flags = [get_flag(db, fid) for fid in ids]
    for flag in flags:
        owner = D.get_deliverable(db, flag.deliverable_id, include_deleted=True).owner
        AUTH.require(db, actor, "flags.resolve", owner=owner)
    now = utc_now()
    with db.tx():
        changed = False
        for flag in flags:
            if flag.status != "open":
                continue
            _close(db, flag, actor=actor, resolution=note.strip()[:500] or "resolved manually", now=now)
            changed = True
        if changed:
            db.bump_revision()
    return [get_flag(db, fid) for fid in ids]


def _close(db: TrackerDatabase, flag: Flag, *, actor: str, resolution: str, now: str) -> None:
    db.execute(
        "UPDATE deliverable_flags SET status = 'resolved', resolved_at = ?, resolved_by = ?, resolution = ?, "
        "updated_at = ? WHERE id = ?",
        (now, actor or "system", resolution, now, flag.id),
    )
    db.record_audit(
        actor=actor, entity_type="deliverable", entity_id=flag.deliverable_id, action="flag_resolved",
        field_name=flag.flag_type, new_value={"flag_id": flag.id, "resolution": resolution}, timestamp=now,
    )


def auto_resolve_for_status(
    db: TrackerDatabase, deliverable_id: int, new_status: str, *, actor: str, timestamp: str | None = None,
    retired: bool = False,
) -> list[int]:
    """Workflow hook: close flags made obsolete by a status change (or by retiring the deliverable).

    ``stale`` closes when the output is handed to QC, ``reqc``/``schedule`` when it reaches Done,
    and ``removed`` when the deliverable is retired (soft-deleted). Must run inside the caller's transaction.
    """
    types = ("removed",) if retired else AUTO_RESOLVE.get(new_status, ())
    if not types:
        return []
    open_flags = [
        f for f in list_flags(db, deliverable_id=deliverable_id, status="open", include_deleted=True)
        if f.flag_type in types
    ]
    now = timestamp or utc_now()
    reason = "deliverable retired" if retired else f"auto: status changed to {new_status}"
    for flag in open_flags:
        _close(db, flag, actor=actor, resolution=reason, now=now)
    return [f.id for f in open_flags]


def flag_summary(db: TrackerDatabase, study_id: int | None = None) -> dict[str, int]:
    """Open flag counts by type (active deliverables only)."""
    sql = (
        "SELECT f.flag_type AS t, COUNT(*) AS n FROM deliverable_flags f JOIN deliverables d ON d.id = f.deliverable_id "
        "WHERE f.status = 'open' AND d.deleted = 0"
    )
    params: list[Any] = []
    if study_id is not None:
        sql += " AND f.study_id = ?"
        params.append(int(study_id))
    sql += " GROUP BY f.flag_type"
    counts = {t: 0 for t in FLAG_TYPES}
    for r in db.query(sql, params):
        counts[r["t"]] = int(r["n"])
    return counts


# ---- Import integration -----------------------------------------------------------------------------

def record_and_flag(db: TrackerDatabase, study_id: int, doc: ParsedDocument, *, actor: str) -> dict[str, Any]:
    """Called by the importer (inside its transaction): snapshot, diff vs previous, classify, flag."""
    new, previous = record_version(db, study_id, doc, actor=actor)
    result: dict[str, Any] = {
        "recorded": new is not None,
        "version_id": new.id if new else (previous.id if previous else None),
        "previous_version_id": previous.id if previous else None,
        "diff": None,
        "impacts": [],
        "flags": [],
        "study_notes": [],
    }
    if new is None or previous is None:
        return result  # unchanged content, or first (baseline) version
    diff: DocumentDiff = diff_documents(previous.snapshot, new.snapshot)
    impacts = classify_impact(diff, deliverable_views(db, study_id))
    result["diff"] = diff.to_dict()
    result["impacts"] = [im.to_dict() for im in impacts]
    result["study_notes"] = study_level_notes(diff)
    result["flags"] = apply_impacts(db, study_id, impacts, from_version_id=previous.id, to_version_id=new.id,
                                    actor=actor)
    return result
