# SPDX-License-Identifier: MIT
"""Deterministic synthetic seed data generator for Zeal Protocol & Deliverable Tracker (v1).

Generates fictitious studies (from bundled profiles), milestones, deliverables
across all workflow statuses, linked spec metadata, and multi-day audit trails
using Python's stdlib ``random.Random(seed)``. Zero PII and 100% offline.
"""
from __future__ import annotations

import datetime as dt
import random
from typing import Any

from . import catalog as C
from . import deliverables as D
from . import specs as SP
from . import studies as ST
from . import auth as AUTH
from .db import TrackerDatabase
from .models import DEFAULT_OWNER_PLACEHOLDERS, RISK_LEVELS, PermissionDeniedError

DEFAULT_SEED = 20250101
DEFAULT_BASE_DATE = dt.date(2026, 6, 15)

SEED_PROFILES_DEFAULT: tuple[str, ...] = ("oncology", "cardiology", "immunology")
SEED_PROFILES_ALL: tuple[str, ...] = (
    "oncology",
    "cardiology",
    "neurology",
    "immunology",
    "infectious_disease",
    "metabolic",
)

MILESTONE_BLUEPRINTS: tuple[tuple[str, str, int, str, str], ...] = (
    ("DMC-01", "Safety DMC Cut 1", -12, "Completed", "Initial safety data monitoring committee package."),
    ("DBL-INT", "Interim Database Lock", 5, "In progress", "Interim efficacy and core safety lock."),
    ("CSR-PRI", "Primary CSR Package", 35, "Planned", "Full Clinical Study Report tables, listings, and graphs."),
    ("FDA-ISS", "Regulatory ISS / ARD Pack", 75, "Planned", "FDA integrated safety and ARD submission package."),
)


def seed_database(
    db: TrackerDatabase,
    *,
    seed: int = DEFAULT_SEED,
    base_date: dt.date = DEFAULT_BASE_DATE,
    include_all_profiles: bool = False,
) -> dict[str, Any]:
    """Deterministically populate the database with catalog, studies, milestones, deliverables, specs, and audit history.

    Idempotent by study_code: if studies already exist, skips already-seeded studies.
    Runs as one atomic transaction (a failed seed leaves nothing behind; one commit instead of hundreds).
    """
    if AUTH.multi_user_enabled(db):
        raise PermissionDeniedError(
            "Seeding synthetic demo data is only available in single-user mode: it fabricates workflow "
            "history (including Done outputs) that would bypass the QC sign-off controls."
        )
    with db.tx():
        return _seed_database(db, seed=seed, base_date=base_date, include_all_profiles=include_all_profiles)


def _seed_database(
    db: TrackerDatabase,
    *,
    seed: int,
    base_date: dt.date,
    include_all_profiles: bool,
) -> dict[str, Any]:
    rng = random.Random(int(seed))
    catalog_count = C.sync_bundled_catalog(db)

    profile_keys = SEED_PROFILES_ALL if include_all_profiles else SEED_PROFILES_DEFAULT
    existing_codes = {s.study_code.upper() for s in ST.list_studies(db)}

    primary_owners = list(DEFAULT_OWNER_PLACEHOLDERS[:4])
    qc_owners = list(DEFAULT_OWNER_PLACEHOLDERS[4:])

    studies_created = 0
    milestones_created = 0
    deliverables_created = 0
    specs_created = 0

    for p_idx, pkey in enumerate(profile_keys):
        prof = ST.get_profile(pkey)
        if prof["study_code"].upper() in existing_codes:
            continue

        study_status = "Reporting" if p_idx == 0 else ("Active" if p_idx < 3 else "Planning")
        study = ST.register_from_profile(
            db,
            pkey,
            protocol_version=f"v{1 + (p_idx % 2)}.0",
            status=study_status,
            actor="seed-bot",
        )
        studies_created += 1

        milestones = []
        for code, name, offset_days, ms_status, desc in MILESTONE_BLUEPRINTS:
            ms_date = (base_date + dt.timedelta(days=offset_days + p_idx * 10)).isoformat()
            ms = ST.add_milestone(
                db,
                study.id,
                code=code,
                name=name,
                target_date=ms_date,
                status=ms_status,
                description=desc,
                actor="seed-bot",
            )
            milestones.append(ms)
            milestones_created += 1

        templates = C.recommend_for_area(db, study.therapeutic_area)
        # Keep deterministic subset size (14-18 per study) so dataset is rich yet fast
        chosen_templates = templates[:16]

        for idx, tpl in enumerate(chosen_templates):
            ms = milestones[idx % len(milestones)]
            owner = primary_owners[(idx + p_idx) % len(primary_owners)]
            qc_owner = qc_owners[(idx + p_idx) % len(qc_owners)]
            due_offset = rng.randint(-10, 45)
            due_iso = (base_date + dt.timedelta(days=due_offset)).isoformat()
            risk = rng.choices(list(RISK_LEVELS), weights=[0.18, 0.34, 0.48], k=1)[0]

            # Deterministic status distribution
            bucket = (idx * 7 + p_idx * 3 + rng.randint(0, 2)) % 10
            if bucket in (0, 1, 2):
                target_status = "Done"
            elif bucket in (3, 4):
                target_status = "In progress"
            elif bucket == 5:
                target_status = "Ready for QC"
            elif bucket == 6:
                target_status = "In QC"
            elif bucket == 7:
                target_status = "QC issues"
            elif bucket == 8:
                target_status = "Not started"
            else:
                target_status = "Blocked"

            created_day = base_date - dt.timedelta(days=25 - (idx % 12))
            created_ts = f"{created_day.isoformat()}T09:{10 + (idx % 45):02d}:00+00:00"

            deliv_code = f"{study.study_code.split('-')[-1]}-{tpl.id.replace(' ', '_').upper()}"
            deliv = D.create_deliverable(
                db,
                study.id,
                code=deliv_code,
                title=tpl.title,
                deliverable_type=tpl.output_type if tpl.output_type in ("Table", "Listing", "Graph", "Dataset", "Flow") else "Table",
                template_id=tpl.id,
                topic=tpl.topic,
                status="Not started",
                owner=owner,
                qc_owner=qc_owner,
                qc_level=tpl.default_qc,
                priority=tpl.default_priority,
                risk=risk,
                milestone=ms.id,
                due_date=due_iso,
                notes=tpl.description,
                auto_spec=False,
                actor="seed-bot",
                timestamp=created_ts,
            )
            deliverables_created += 1

            # Replay realistic workflow transitions for audit history & completion trend
            step_path: list[str] = []
            if target_status == "In progress":
                step_path = ["In progress"]
            elif target_status == "Ready for QC":
                step_path = ["In progress", "Ready for QC"]
            elif target_status == "In QC":
                step_path = ["In progress", "Ready for QC", "In QC"]
            elif target_status == "QC issues":
                step_path = ["In progress", "Ready for QC", "In QC", "QC issues"]
            elif target_status == "Done":
                step_path = ["In progress", "Ready for QC", "In QC", "Done"]
            elif target_status == "Blocked":
                step_path = ["In progress", "Blocked"]

            for s_idx, next_st in enumerate(step_path, start=1):
                ev_day = created_day + dt.timedelta(days=s_idx * 3 + (idx % 3))
                ev_ts = f"{ev_day.isoformat()}T{10 + s_idx:02d}:{15 + (idx % 40):02d}:00+00:00"
                actor_name = qc_owner if next_st in ("In QC", "QC issues", "Done") else owner
                D.transition_status(
                    db,
                    deliv.id,
                    next_st,
                    actor=actor_name,
                    note=f"Progressed to {next_st}",
                    timestamp=ev_ts,
                )

            # Link spec metadata to ~85% of deliverables so spec coverage & missing-spec warnings are realistic
            if idx % 7 != 6:
                SP.scaffold_spec_from_catalog(
                    db,
                    deliv.id,
                    shell_reference=f"SAP-{study.study_code}-{idx + 1:02d}",
                    actor=owner,
                )
                specs_created += 1

    db.set_meta("seeded", {"seed": int(seed), "base_date": base_date.isoformat()})
    return {
        "seed": int(seed),
        "catalog_templates": catalog_count,
        "studies_created": studies_created,
        "milestones_created": milestones_created,
        "deliverables_created": deliverables_created,
        "specs_created": specs_created,
    }
