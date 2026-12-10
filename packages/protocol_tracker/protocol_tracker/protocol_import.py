# SPDX-License-Identifier: MIT
"""Import a parsed Protocol/SAP into studies, arms, milestones, deliverables and specs.

Guarantees:

* **Atomic** - the whole import runs in one transaction; any error leaves the database untouched.
* **Dry run** - ``dry_run=True`` performs the real import and then rolls it back, so the
  preview report is exactly what a real import would do.
* **Idempotent** - fields are only written when they differ; re-importing the same document
  reports everything as unchanged and does not bump the revision.
* **Non-destructive** - nothing is deleted. Outputs that a newer SAP no longer lists are
  reported under ``not_in_document``; workflow status, owners and QC assignments are never
  touched by an import.
* **Version-aware** - importing an older protocol/SAP over a newer one is refused unless
  ``force=True``.
* **Versioned & impact-flagged** - each import stores a snapshot in ``protocol_versions``; a new
  version is diffed against the previous one and affected deliverables get stale / re-QC /
  schedule / removed flags (see :mod:`protocol_tracker.protocol_diff`). Dry runs preview this too.
"""
from __future__ import annotations

from typing import Any

from . import catalog as C
from . import deliverables as D
from . import protocol_versions as PV
from . import specs as SP
from . import studies as ST
from . import auth as AUTH
from .db import TrackerDatabase
from .models import (
    CatalogTemplate,
    ConflictError,
    DeliverableSpec,
    NotFoundError,
    ValidationError,
    normalize_identifier,
)
from .protocol_parser import ParsedDocument, ParsedShell, version_tuple

DEFAULT_METHODS = {
    "Table": "Descriptive summary by treatment arm",
    "Graph": "Graphical summary stratified by treatment arm",
    "Listing": "Subject-level data listing sorted by treatment arm and USUBJID",
    "Dataset": "ADaM dataset derivation per CDISC ADaM-IG",
}

# Same truncation limits as studies.register_study, so re-imports compare equal.
_STUDY_FIELD_LIMITS = {
    "title": 200,
    "sponsor": 120,
    "therapeutic_area": 80,
    "indication": 200,
    "design": 240,
    "allocation": 40,
    "investigational_drug": 120,
    "summary": 1000,
    "primary_endpoint": 120,
}


class _DryRunRollback(Exception):
    """Internal signal used to roll back a dry-run import."""


def import_document(
    db: TrackerDatabase,
    doc: ParsedDocument,
    *,
    study_ref: str | int | None = None,
    dry_run: bool = False,
    force: bool = False,
    actor: str = "protocol-import",
) -> dict[str, Any]:
    """Apply a parsed Protocol/SAP to the tracker and return a change report."""
    AUTH.require(db, actor, "protocol.import")
    report: dict[str, Any] = {}

    try:
        with db.tx():
            report = _import(db, doc, study_ref=study_ref, force=force, actor=actor)
            if dry_run:
                raise _DryRunRollback
    except _DryRunRollback:
        pass
    report["dry_run"] = dry_run
    return report


def _import(
    db: TrackerDatabase,
    doc: ParsedDocument,
    *,
    study_ref: str | int | None,
    force: bool,
    actor: str,
) -> dict[str, Any]:
    C.ensure_catalog(db)
    warnings = list(doc.warnings)
    revision_before = db.revision()

    # ---- study -----------------------------------------------------------------------------------
    code = str(study_ref).strip() if study_ref not in (None, "") else doc.study_code
    if not code:
        raise ValidationError("The document has no protocol number/study code; pass a study explicitly.")
    if study_ref not in (None, "") and doc.study_code and doc.study_code.upper() != str(study_ref).strip().upper():
        warnings.append(f"Document protocol number {doc.study_code} differs from target study {study_ref}.")
    try:
        study = ST.get_study(db, code)
        study_action = "unchanged"
    except NotFoundError:
        study = None
        study_action = "created"

    changed_fields: list[str] = []
    arms_result: dict[str, list[str]] = {"added": [], "updated": []}
    if study is None:
        if not doc.title:
            raise ValidationError(f"Study {code} does not exist and the document has no title to create it from.")
        study = ST.register_study(
            db,
            study_code=normalize_identifier(code, "study_code"),
            title=doc.title,
            protocol_version=doc.protocol_version or "v1.0",
            sponsor=doc.sponsor or "Acme Therapeutics",
            therapeutic_area=doc.therapeutic_area or "General",
            indication=doc.indication,
            phase=doc.phase or "Phase 3",
            design=doc.design,
            allocation=doc.allocation or "1:1",
            investigational_drug=doc.investigational_drug,
            summary=doc.summary,
            target_enrollment=doc.target_enrollment or 200,
            primary_endpoint=doc.primary_endpoint,
            arms=[_arm_dict(a) for a in doc.arms],
            actor=actor,
        )
        arms_result["added"] = [a.key for a in study.arms]
    else:
        _check_versions(db, doc, study, force, warnings)
        if doc.document_type != "sap":  # a SAP references the protocol; it does not define study metadata
            changes = _study_changes(doc, study)
            if changes:
                study = ST.update_study(db, study.id, actor=actor, **changes)
                changed_fields = sorted(changes)
                study_action = "updated"
            if doc.arms:
                arms_result = ST.upsert_arms(db, study.id, [_arm_dict(a) for a in doc.arms], actor=actor)
                if arms_result["added"] or arms_result["updated"]:
                    study_action = "updated"

    # ---- milestones ------------------------------------------------------------------------------
    ms_report: dict[str, list[str]] = {"created": [], "updated": [], "unchanged": []}
    existing_ms = {m.code.upper(): m for m in ST.list_milestones(db, study.id)}
    for pm in doc.milestones:
        current = existing_ms.get(pm.code.upper())
        if current is None:
            created = ST.add_milestone(db, study.id, code=pm.code, name=pm.name, target_date=pm.target_date,
                                       description=pm.description, actor=actor)
            existing_ms[created.code.upper()] = created
            ms_report["created"].append(created.code)
            continue
        updates: dict[str, Any] = {}
        if current.name != pm.name[:160]:
            updates["name"] = pm.name
        if current.target_date != pm.target_date:
            updates["target_date"] = pm.target_date
        if pm.description and current.description != pm.description[:500]:
            updates["description"] = pm.description
        if updates:
            ST.update_milestone(db, current.id, actor=actor, **updates)
            ms_report["updated"].append(current.code)
        else:
            ms_report["unchanged"].append(current.code)

    # ---- outputs (deliverables + specs) ----------------------------------------------------------
    out_report: dict[str, list[Any]] = {"created": [], "updated": [], "unchanged": [], "skipped": []}
    spec_report: dict[str, list[str]] = {"created": [], "updated": [], "unchanged": []}
    all_existing = {d.code.upper(): d for d in D.list_deliverables(db, study_id=study.id, include_deleted=True)}
    milestone_codes = {m.upper(): m for m in existing_ms}
    for shell in doc.shells:
        current = all_existing.get(shell.code.upper())
        if current is not None and current.deleted:
            out_report["skipped"].append({"code": current.code, "reason": "soft-deleted in tracker; restore it to re-import"})
            continue
        tpl = _template(db, shell, current, warnings)
        milestone = _milestone_for(shell, current, milestone_codes, warnings)
        if current is None:
            deliv = D.create_deliverable(
                db,
                study.id,
                code=shell.code,
                title=shell.title,
                deliverable_type=shell.output_type,
                template_id=tpl.id if tpl else _template_text(shell, current),
                topic=tpl.topic if tpl else "General",
                qc_level=tpl.default_qc if tpl else "Code review",
                priority=tpl.default_priority if tpl else "Medium",
                milestone=milestone,
                notes=f"Imported from {doc.source_name}",
                actor=actor,
            )
            out_report["created"].append(deliv.code)
        else:
            deliv = current
            upd: dict[str, Any] = {}
            if deliv.title != shell.title[:240]:
                upd["title"] = shell.title
            if deliv.deliverable_type != shell.output_type:
                upd["deliverable_type"] = shell.output_type
            new_tid = tpl.id if tpl else _template_text(shell, current)
            if deliv.template_id != new_tid:
                upd["template_id"] = new_tid
            if (deliv.milestone_code or "").upper() != (milestone or "").upper():
                upd["milestone"] = milestone
            if upd:
                deliv = D.update_deliverable(db, deliv.id, actor=actor, **upd)
                out_report["updated"].append(deliv.code)
            else:
                out_report["unchanged"].append(deliv.code)
        spec_action = _sync_spec(db, doc, shell, deliv.id, tpl, actor)
        spec_report[spec_action].append(deliv.code)

    not_in_document: list[str] = []
    if doc.shells:
        listed = {s.code.upper() for s in doc.shells}
        not_in_document = [d.code for d in all_existing.values() if not d.deleted and d.code.upper() not in listed]

    versioning = PV.record_and_flag(db, study.id, doc, actor=actor)

    summary = {
        "source_name": doc.source_name,
        "document_type": doc.document_type,
        "document_version": doc.document_version,
        "protocol_version": doc.protocol_version,
        "sha256": doc.sha256,
    }
    changed = db.revision() != revision_before
    if changed:
        db.record_audit(
            actor=actor,
            entity_type="study",
            entity_id=study.id,
            action="document_import",
            new_value={
                **summary,
                "outputs_created": len(out_report["created"]),
                "outputs_updated": len(out_report["updated"]),
            },
            detail=f"Imported {doc.document_type} {doc.source_name}",
        )
        db.bump_revision()

    return {
        "document": summary,
        "changed": changed,
        "study": {
            "id": study.id,
            "study_code": study.study_code,
            "action": study_action,
            "changed_fields": changed_fields,
            "protocol_version": study.protocol_version,
        },
        "arms": arms_result,
        "milestones": ms_report,
        "deliverables": out_report,
        "specs": spec_report,
        "not_in_document": sorted(not_in_document),
        "version": {
            "recorded": versioning["recorded"],
            "version_id": versioning["version_id"],
            "previous_version_id": versioning["previous_version_id"],
        },
        "diff": versioning["diff"],
        "impact": versioning["impacts"],
        "flags": versioning["flags"],
        "study_notes": versioning["study_notes"],
        "warnings": warnings,
        "revision": db.revision(),
    }


# ---- helpers ----------------------------------------------------------------------------------------

def _arm_dict(arm: Any) -> dict[str, Any]:
    return {"key": arm.key, "label": arm.label, "short": arm.short, "ratio": arm.ratio, "rank": arm.rank}


def _check_versions(db: TrackerDatabase, doc: ParsedDocument, study: Any, force: bool, warnings: list[str]) -> None:
    current = version_tuple(study.protocol_version)
    incoming = version_tuple(doc.protocol_version)
    if doc.document_type == "sap":
        if incoming and current and incoming != current:
            warnings.append(
                f"SAP {doc.document_version or '?'} is based on protocol {doc.protocol_version}, "
                f"but study {study.study_code} is at protocol {study.protocol_version}."
            )
        sap_versions = [version_tuple(s.spec_version) for s in SP.list_specs(db, study_id=study.id)]
        newest = max(sap_versions, default=())
        doc_v = version_tuple(doc.document_version)
        if doc_v and newest and doc_v < newest and not force:
            raise ConflictError(
                f"SAP version {doc.document_version} is older than the specs already imported for "
                f"{study.study_code} (version {'.'.join(map(str, newest))}). Use force to import anyway."
            )
        return
    if incoming and current and incoming < current and not force:
        raise ConflictError(
            f"Document is protocol {doc.protocol_version}, older than study {study.study_code} "
            f"({study.protocol_version}). Use force to import anyway."
        )


def _study_changes(doc: ParsedDocument, study: Any) -> dict[str, Any]:
    desired: dict[str, Any] = {
        "title": doc.title,
        "protocol_version": doc.protocol_version,
        "sponsor": doc.sponsor,
        "therapeutic_area": doc.therapeutic_area,
        "indication": doc.indication,
        "phase": doc.phase,
        "design": doc.design,
        "allocation": doc.allocation,
        "investigational_drug": doc.investigational_drug,
        "summary": doc.summary,
        "target_enrollment": doc.target_enrollment,
        "primary_endpoint": doc.primary_endpoint,
    }
    changes: dict[str, Any] = {}
    for key, value in desired.items():
        if value in (None, ""):
            continue  # the document is silent on this field: keep what the tracker has
        if isinstance(value, str) and key in _STUDY_FIELD_LIMITS:
            value = value.strip()[: _STUDY_FIELD_LIMITS[key]]
        if getattr(study, key) != value:
            changes[key] = value
    return changes


def _template_text(shell: ParsedShell, current: Any) -> str:
    if "template" in shell.provided_fields:
        return shell.template_id
    return current.template_id if current is not None else ""


def _template(db: TrackerDatabase, shell: ParsedShell, current: Any, warnings: list[str]) -> CatalogTemplate | None:
    tid = _template_text(shell, current)
    if not tid:
        return None
    try:
        return C.get_template(db, tid)
    except NotFoundError:
        warnings.append(f"Output {shell.code}: template '{tid}' is not in the catalog; stored as-is.")
        return None


def _milestone_for(shell: ParsedShell, current: Any, known: dict[str, str], warnings: list[str]) -> str | None:
    keep = (current.milestone_code or None) if current is not None else None
    if "milestone" not in shell.provided_fields:
        return keep
    if not shell.milestone:
        return None  # column present but empty: the document says "no milestone"
    code = known.get(shell.milestone.strip().upper())
    if code is None:
        warnings.append(f"Output {shell.code}: milestone '{shell.milestone}' is not defined for this study; not linked.")
        return keep
    return code


def _sync_spec(
    db: TrackerDatabase,
    doc: ParsedDocument,
    shell: ParsedShell,
    deliverable_id: int,
    tpl: CatalogTemplate | None,
    actor: str,
) -> str:
    existing: DeliverableSpec | None = SP.get_spec_by_deliverable(db, deliverable_id)
    provided = set(shell.provided_fields)
    pop = doc.find_population(shell.population) if shell.population else None

    if "population" in provided and shell.population:
        population = pop.name if pop else shell.population
        population_filter = pop.filter_expression if pop else (existing.population_filter if existing else "")
    elif existing:
        population, population_filter = existing.population, existing.population_filter
    else:
        population = tpl.population if tpl else ""
        population_filter = ""

    # Non-empty document values win; otherwise keep the tracker's value, then template/defaults.
    datasets = shell.datasets or (existing.datasets if existing else []) or (list(tpl.datasets) if tpl else [])
    method = (shell.method or (existing.analysis_method if existing else "")
              or DEFAULT_METHODS.get(shell.output_type, DEFAULT_METHODS["Table"]))
    shell_ref = shell.shell_reference or (existing.shell_reference if existing else "") or shell.code
    # Footnotes: a present-but-empty column is authoritative ("no footnotes").
    if "footnotes" in provided:
        footnotes = list(shell.footnotes)
    else:
        footnotes = list(existing.footnotes) if existing else []

    if existing is not None and existing.key_variables:
        key_variables = list(existing.key_variables)
    elif tpl and tpl.key_variables:
        key_variables = list(tpl.key_variables)
    else:
        key_variables = ["USUBJID", "TRT01A"] + ([pop.flag] if pop and pop.flag else [])

    desired = {
        "title": shell.title,
        "subtitle": existing.subtitle if existing else (f"{population} ({shell.code})" if population else shell.code),
        "population": population,
        "population_filter": population_filter,
        "datasets": datasets,
        "key_variables": key_variables,
        "analysis_method": method,
        "shell_reference": shell_ref,
        "footnotes": footnotes,
        "ard_enabled": existing.ard_enabled if existing else bool(tpl and tpl.ard_ready),
        "programming_notes": existing.programming_notes if existing else f"Imported from {doc.source_name}",
    }
    if existing is not None and _spec_equal(existing, desired):
        return "unchanged"
    SP.upsert_spec(
        db,
        deliverable_id,
        spec_version=doc.document_version or (existing.spec_version if existing else "1.0"),
        actor=actor,
        **desired,
    )
    return "updated" if existing is not None else "created"


def _spec_equal(spec: DeliverableSpec, desired: dict[str, Any]) -> bool:
    """Compare using upsert_spec's own normalization so unchanged documents never rewrite specs."""
    norm = SP._normalize_list  # noqa: SLF001 - same package; single source of truth for list normalization
    return (
        spec.title == str(desired["title"]).strip()[:240]
        and spec.subtitle == str(desired["subtitle"]).strip()[:240]
        and spec.population == str(desired["population"]).strip()[:160]
        and spec.population_filter == str(desired["population_filter"]).strip()[:240]
        and spec.datasets == norm(desired["datasets"], upper=True)
        and spec.key_variables == norm(desired["key_variables"], upper=True)
        and spec.analysis_method == str(desired["analysis_method"]).strip()[:500]
        and spec.shell_reference == str(desired["shell_reference"]).strip()[:64]
        and spec.footnotes == norm(desired["footnotes"])
        and spec.ard_enabled == bool(desired["ard_enabled"])
        and spec.programming_notes == str(desired["programming_notes"]).strip()[:2000]
    )
