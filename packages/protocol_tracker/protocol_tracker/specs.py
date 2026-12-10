# SPDX-License-Identifier: MIT
"""Deliverable specification metadata linkage, validation, and traceability checks.

Each tracked deliverable can link to a structured `DeliverableSpec` capturing its
population, filter expression, source CDISC datasets, key variables, statistical
analysis method, shell reference, footnotes, and ARD flag.
"""
from __future__ import annotations

import json
import re
from typing import Any

from . import catalog as C
from . import auth as AUTH
from .db import TrackerDatabase
from .models import (
    DeliverableSpec,
    KNOWN_CDISC_DATASETS,
    NotFoundError,
    SpecValidationIssue,
    SpecValidationReport,
    ValidationError,
    utc_now,
)

CDISC_VAR_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{0,31}$")
SHELL_REF_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{1,47}$")


def _row_to_spec(row: Any) -> DeliverableSpec:
    return DeliverableSpec(
        id=int(row["id"]),
        deliverable_id=int(row["deliverable_id"]),
        spec_version=row["spec_version"],
        title=row["title"],
        subtitle=row["subtitle"],
        population=row["population"],
        population_filter=row["population_filter"],
        datasets=json.loads(row["datasets_json"] or "[]"),
        key_variables=json.loads(row["key_variables_json"] or "[]"),
        analysis_method=row["analysis_method"],
        shell_reference=row["shell_reference"],
        footnotes=json.loads(row["footnotes_json"] or "[]"),
        ard_enabled=bool(row["ard_enabled"]),
        programming_notes=row["programming_notes"],
        updated_at=row["updated_at"],
        updated_by=row["updated_by"],
    )


def _require_deliverable_row(db: TrackerDatabase, deliverable_id: int) -> Any:
    row = db.query_one(
        "SELECT * FROM deliverables WHERE id = ? AND deleted = 0",
        (int(deliverable_id),),
    )
    if row is None:
        raise NotFoundError(f"Deliverable {deliverable_id} not found.")
    return row


def get_spec_by_deliverable(db: TrackerDatabase, deliverable_id: int) -> DeliverableSpec | None:
    """Return the linked specification for a deliverable, or None if not yet created."""
    row = db.query_one(
        "SELECT * FROM deliverable_specs WHERE deliverable_id = ?",
        (int(deliverable_id),),
    )
    return _row_to_spec(row) if row is not None else None


def get_spec(db: TrackerDatabase, spec_id: int) -> DeliverableSpec:
    """Return a deliverable spec by its own numeric ID."""
    row = db.query_one("SELECT * FROM deliverable_specs WHERE id = ?", (int(spec_id),))
    if row is None:
        raise NotFoundError(f"Specification {spec_id} not found.")
    return _row_to_spec(row)


def list_specs(db: TrackerDatabase, *, study_id: int | None = None) -> list[DeliverableSpec]:
    """List all deliverable specs, optionally restricted to one study."""
    if study_id is not None:
        rows = db.query(
            """
            SELECT s.* FROM deliverable_specs s
            JOIN deliverables d ON d.id = s.deliverable_id
            WHERE d.study_id = ? AND d.deleted = 0
            ORDER BY d.position ASC, d.id ASC
            """,
            (int(study_id),),
        )
    else:
        rows = db.query(
            """
            SELECT s.* FROM deliverable_specs s
            JOIN deliverables d ON d.id = s.deliverable_id
            WHERE d.deleted = 0
            ORDER BY s.deliverable_id ASC
            """
        )
    return [_row_to_spec(r) for r in rows]


def _normalize_list(values: list[str] | str | None, *, upper: bool = False) -> list[str]:
    if values is None:
        return []
    if isinstance(values, str):
        raw = [part.strip() for part in re.split(r"[,;\n]+", values) if part.strip()]
    else:
        raw = [str(v).strip() for v in values if str(v).strip()]
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        val = item.upper() if upper else item
        key = val.lower()
        if key not in seen:
            seen.add(key)
            out.append(val)
    return out


def upsert_spec(
    db: TrackerDatabase,
    deliverable_id: int,
    *,
    spec_version: str = "1.0",
    title: str | None = None,
    subtitle: str = "",
    population: str = "",
    population_filter: str = "",
    datasets: list[str] | str | None = None,
    key_variables: list[str] | str | None = None,
    analysis_method: str = "",
    shell_reference: str = "",
    footnotes: list[str] | str | None = None,
    ard_enabled: bool = False,
    programming_notes: str = "",
    actor: str = "system",
) -> DeliverableSpec:
    """Create or update the linked specification metadata for a deliverable."""
    deliv = _require_deliverable_row(db, deliverable_id)
    AUTH.require(db, actor, "spec.write", owner=deliv["owner"])
    existing = get_spec_by_deliverable(db, deliverable_id)

    clean_version = str(spec_version or (existing.spec_version if existing else "1.0")).strip()[:32]
    if not clean_version:
        raise ValidationError("spec_version cannot be empty.")
    clean_title = str(title if title is not None else (existing.title if existing else deliv["title"])).strip()[:240]
    clean_datasets = _normalize_list(
        datasets if datasets is not None else (existing.datasets if existing else []),
        upper=True,
    )
    clean_vars = _normalize_list(
        key_variables if key_variables is not None else (existing.key_variables if existing else []),
        upper=True,
    )
    clean_footnotes = _normalize_list(
        footnotes if footnotes is not None else (existing.footnotes if existing else []),
        upper=False,
    )

    now = utc_now()
    with db.tx():
        db.execute(
            """
            INSERT INTO deliverable_specs(
                deliverable_id, spec_version, title, subtitle, population,
                population_filter, datasets_json, key_variables_json, analysis_method,
                shell_reference, footnotes_json, ard_enabled, programming_notes,
                updated_at, updated_by
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(deliverable_id) DO UPDATE SET
                spec_version = excluded.spec_version,
                title = excluded.title,
                subtitle = excluded.subtitle,
                population = excluded.population,
                population_filter = excluded.population_filter,
                datasets_json = excluded.datasets_json,
                key_variables_json = excluded.key_variables_json,
                analysis_method = excluded.analysis_method,
                shell_reference = excluded.shell_reference,
                footnotes_json = excluded.footnotes_json,
                ard_enabled = excluded.ard_enabled,
                programming_notes = excluded.programming_notes,
                updated_at = excluded.updated_at,
                updated_by = excluded.updated_by
            """,
            (
                int(deliverable_id),
                clean_version,
                clean_title,
                str(subtitle or "").strip()[:240],
                str(population or "").strip()[:160],
                str(population_filter or "").strip()[:240],
                json.dumps(clean_datasets),
                json.dumps(clean_vars),
                str(analysis_method or "").strip()[:500],
                str(shell_reference or "").strip()[:64],
                json.dumps(clean_footnotes),
                1 if ard_enabled else 0,
                str(programming_notes or "").strip()[:2000],
                now,
                actor or "system",
            ),
        )
        db.record_audit(
            actor=actor,
            entity_type="spec",
            entity_id=deliverable_id,
            action="update" if existing else "create",
            new_value={
                "spec_version": clean_version,
                "datasets": clean_datasets,
                "shell_reference": str(shell_reference or "").strip(),
            },
        )
        db.bump_revision()
    spec = get_spec_by_deliverable(db, deliverable_id)
    assert spec is not None
    return spec


def scaffold_spec_from_catalog(
    db: TrackerDatabase,
    deliverable_id: int,
    *,
    shell_reference: str = "",
    actor: str = "system",
) -> DeliverableSpec:
    """Create an initial spec pre-populated from the deliverable's linked catalog template."""
    deliv = _require_deliverable_row(db, deliverable_id)
    tid = deliv["template_id"]
    datasets = ["ADSL"]
    population = "Safety Population"
    pop_filter = 'SAFFL == "Y"'
    key_vars = ["USUBJID", "ACTARM", "SAFFL"]
    method = "Descriptive summary by treatment arm"
    ard = False
    notes = ""

    if tid:
        try:
            tpl = C.get_template(db, tid)
            datasets = list(tpl.datasets) or ["ADSL"]
            population = tpl.population or population
            if "ITTFL" in population:
                pop_filter = 'ITTFL == "Y"'
            elif "All Randomized" in population:
                pop_filter = 'RANDFL == "Y"'
            elif "All Screened" in population:
                pop_filter = "USUBJID IS NOT NULL"
            if tpl.key_variables:
                key_vars = list(tpl.key_variables)
            ard = tpl.ard_ready
            notes = tpl.description
            if tpl.output_type == "Graph":
                method = "Graphical summary stratified by treatment arm"
            elif tpl.output_type == "Listing":
                method = "Subject-level data listing sorted by treatment arm and USUBJID"
            elif tpl.output_type == "Dataset":
                method = "ADaM dataset derivation per CDISC ADaM-IG"
        except NotFoundError:
            pass

    shell_ref = shell_reference or f"SHELL-{deliv['code']}"
    return upsert_spec(
        db,
        deliverable_id,
        spec_version="1.0",
        title=deliv["title"],
        subtitle=f"{population} ({deliv['code']})",
        population=population,
        population_filter=pop_filter,
        datasets=datasets,
        key_variables=key_vars,
        analysis_method=method,
        shell_reference=shell_ref,
        footnotes=[
            f"Population: {population}.",
            "Percentages are based on the number of subjects in each treatment arm.",
        ],
        ard_enabled=ard,
        programming_notes=notes,
        actor=actor,
    )


def delete_spec(db: TrackerDatabase, deliverable_id: int, *, actor: str = "system") -> dict[str, Any]:
    """Delete a specification linked to a deliverable."""
    deliv = _require_deliverable_row(db, deliverable_id)
    AUTH.require(db, actor, "spec.write", owner=deliv["owner"])
    spec = get_spec_by_deliverable(db, deliverable_id)
    if spec is None:
        raise NotFoundError(f"No specification linked to deliverable {deliverable_id}.")
    with db.tx():
        db.execute("DELETE FROM deliverable_specs WHERE deliverable_id = ?", (int(deliverable_id),))
        db.record_audit(
            actor=actor,
            entity_type="spec",
            entity_id=deliverable_id,
            action="delete",
            old_value={"spec_version": spec.spec_version, "shell_reference": spec.shell_reference},
        )
        db.bump_revision()
    return {"deleted": True, "deliverable_id": int(deliverable_id)}


def validate_spec(db: TrackerDatabase, deliverable_id: int) -> SpecValidationReport:
    """Validate a deliverable's linked specification metadata and compute a readiness score."""
    deliv = _require_deliverable_row(db, deliverable_id)
    spec = get_spec_by_deliverable(db, deliverable_id)
    issues: list[SpecValidationIssue] = []

    if spec is None:
        issues.append(
            SpecValidationIssue(
                severity="error",
                field="spec",
                code="SPEC_MISSING",
                message="No specification metadata linked to this deliverable.",
            )
        )
        return SpecValidationReport(
            deliverable_id=int(deliverable_id),
            deliverable_code=deliv["code"],
            valid=False,
            score=0,
            issues=issues,
        )

    score = 100

    if not spec.title.strip():
        issues.append(SpecValidationIssue("error", "title", "TITLE_EMPTY", "Specification title is required."))
        score -= 20

    if not spec.population.strip():
        issues.append(SpecValidationIssue("error", "population", "POPULATION_MISSING", "Analysis population is required."))
        score -= 20

    if not spec.datasets:
        issues.append(SpecValidationIssue("error", "datasets", "DATASETS_EMPTY", "At least one source CDISC dataset is required."))
        score -= 25
    else:
        unknown_ds = [d for d in spec.datasets if d.upper() not in KNOWN_CDISC_DATASETS]
        if unknown_ds:
            issues.append(
                SpecValidationIssue(
                    "warning",
                    "datasets",
                    "UNKNOWN_CDISC_DATASET",
                    f"Non-standard CDISC dataset name(s): {', '.join(unknown_ds)}.",
                )
            )
            score -= 5

    if not spec.analysis_method.strip():
        issues.append(
            SpecValidationIssue(
                "error",
                "analysis_method",
                "METHOD_MISSING",
                "Analysis method / derivation description is required.",
            )
        )
        score -= 15

    if not spec.shell_reference.strip():
        issues.append(
            SpecValidationIssue(
                "warning",
                "shell_reference",
                "SHELL_REF_MISSING",
                "Shell reference identifier is not populated.",
            )
        )
        score -= 10
    elif not SHELL_REF_PATTERN.fullmatch(spec.shell_reference.strip()):
        issues.append(
            SpecValidationIssue(
                "warning",
                "shell_reference",
                "SHELL_REF_FORMAT",
                f"Shell reference '{spec.shell_reference}' contains unusual characters.",
            )
        )
        score -= 5

    if not spec.population_filter.strip():
        issues.append(
            SpecValidationIssue(
                "warning",
                "population_filter",
                "FILTER_MISSING",
                "Executable population filter expression is missing.",
            )
        )
        score -= 5
    elif spec.population_filter.count("(") != spec.population_filter.count(")"):
        issues.append(
            SpecValidationIssue(
                "error",
                "population_filter",
                "FILTER_UNBALANCED_PARENS",
                "Population filter expression has unbalanced parentheses.",
            )
        )
        score -= 15

    bad_vars = [v for v in spec.key_variables if not CDISC_VAR_PATTERN.fullmatch(v)]
    if bad_vars:
        issues.append(
            SpecValidationIssue(
                "error",
                "key_variables",
                "INVALID_VARIABLE_NAME",
                f"Invalid CDISC variable identifier(s): {', '.join(bad_vars)}.",
            )
        )
        score -= 10
    elif not spec.key_variables:
        issues.append(
            SpecValidationIssue(
                "warning",
                "key_variables",
                "KEY_VARS_EMPTY",
                "No key analysis variables listed.",
            )
        )
        score -= 5

    if not spec.footnotes:
        issues.append(
            SpecValidationIssue(
                "warning",
                "footnotes",
                "FOOTNOTES_EMPTY",
                "No table/figure footnotes documented.",
            )
        )
        score -= 5

    # Cross-check against linked catalog template if present
    template_id = deliv["template_id"]
    if template_id:
        try:
            tpl = C.get_template(db, template_id)
            spec_ds = {d.upper() for d in spec.datasets}
            missing_tpl_ds = [d for d in tpl.datasets if d.upper() not in spec_ds]
            if missing_tpl_ds:
                issues.append(
                    SpecValidationIssue(
                        "warning",
                        "datasets",
                        "CATALOG_DATASET_MISMATCH",
                        f"Template '{tpl.id}' expects dataset(s) not listed in spec: {', '.join(missing_tpl_ds)}.",
                    )
                )
                score -= 10
            if tpl.ard_ready and not spec.ard_enabled:
                issues.append(
                    SpecValidationIssue(
                        "warning",
                        "ard_enabled",
                        "ARD_FLAG_MISMATCH",
                        f"Linked template '{tpl.id}' is ARD-ready, but spec ard_enabled is False.",
                    )
                )
                score -= 5
        except NotFoundError:
            issues.append(
                SpecValidationIssue(
                    "warning",
                    "template_id",
                    "TEMPLATE_UNLINKED",
                    f"Deliverable references unknown catalog template '{template_id}'.",
                )
            )
            score -= 5

    score = max(0, min(100, score))
    has_errors = any(i.severity == "error" for i in issues)
    return SpecValidationReport(
        deliverable_id=int(deliverable_id),
        deliverable_code=deliv["code"],
        valid=not has_errors,
        score=score,
        issues=issues,
    )


def validate_study_specs(db: TrackerDatabase, study_id: int) -> dict[str, Any]:
    """Run specification validation across all active deliverables of a study."""
    rows = db.query(
        "SELECT id FROM deliverables WHERE study_id = ? AND deleted = 0 ORDER BY position ASC, id ASC",
        (int(study_id),),
    )
    reports = [validate_spec(db, int(r["id"])) for r in rows]
    total = len(reports)
    valid_count = sum(1 for r in reports if r.valid)
    missing_count = sum(
        1 for r in reports if any(i.code == "SPEC_MISSING" for i in r.issues)
    )
    avg_score = round(sum(r.score for r in reports) / total, 1) if total else 0.0
    return {
        "study_id": int(study_id),
        "total_deliverables": total,
        "valid_specs": valid_count,
        "missing_specs": missing_count,
        "average_score": avg_score,
        "reports": [r.to_dict() for r in reports],
    }


def traceability_matrix(db: TrackerDatabase, study_id: int) -> list[dict[str, Any]]:
    """Build a deliverable -> template -> datasets -> shell -> validation traceability table."""
    rows = db.query(
        """
        SELECT d.id, d.code, d.title, d.deliverable_type, d.template_id, d.status,
               m.code AS milestone_code,
               s.spec_version, s.shell_reference, s.population, s.datasets_json, s.ard_enabled
        FROM deliverables d
        LEFT JOIN milestones m ON m.id = d.milestone_id
        LEFT JOIN deliverable_specs s ON s.deliverable_id = d.id
        WHERE d.study_id = ? AND d.deleted = 0
        ORDER BY d.position ASC, d.id ASC
        """,
        (int(study_id),),
    )
    matrix: list[dict[str, Any]] = []
    for r in rows:
        report = validate_spec(db, int(r["id"]))
        matrix.append(
            {
                "deliverable_id": int(r["id"]),
                "code": r["code"],
                "title": r["title"],
                "type": r["deliverable_type"],
                "template_id": r["template_id"],
                "milestone": r["milestone_code"] or "",
                "status": r["status"],
                "spec_linked": r["spec_version"] is not None,
                "spec_version": r["spec_version"] or "",
                "shell_reference": r["shell_reference"] or "",
                "population": r["population"] or "",
                "datasets": json.loads(r["datasets_json"] or "[]") if r["datasets_json"] else [],
                "ard_enabled": bool(r["ard_enabled"]),
                "valid": report.valid,
                "readiness_score": report.score,
                "error_count": sum(1 for i in report.issues if i.severity == "error"),
                "warning_count": sum(1 for i in report.issues if i.severity == "warning"),
            }
        )
    return matrix
