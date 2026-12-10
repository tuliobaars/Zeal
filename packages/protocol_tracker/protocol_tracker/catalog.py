# SPDX-License-Identifier: MIT
"""TLG, Cardinal FDA, ADaM Pipeline, and SDTM Flow template catalog service.

Loads bundled offline catalog metadata from ``protocol_tracker/data/tlg_catalog.json``,
syncs it into SQLite, and provides search, multi-facet filtering, recommendations,
and custom template registration.
"""
from __future__ import annotations

import functools
import json
from pathlib import Path
from typing import Any

from . import auth as AUTH
from .db import TrackerDatabase
from .models import (
    CatalogTemplate,
    ConflictError,
    NotFoundError,
    PRIORITIES,
    QC_LEVELS,
    ValidationError,
    normalize_choice,
    normalize_identifier,
)

DATA_DIR = Path(__file__).resolve().parent / "data"
CATALOG_FILE = DATA_DIR / "tlg_catalog.json"

VALID_OUTPUT_TYPES: tuple[str, ...] = ("Table", "Graph", "Listing", "Dataset", "Flow")
VALID_SOURCE_CATALOGS: tuple[str, ...] = (
    "TLG Catalog",
    "Cardinal FDA",
    "ADaM Pipeline",
    "SDTM Flow",
    "Custom",
)

# Curated core deliverables per therapeutic area (all IDs present in bundled catalog)
AREA_RECOMMENDATIONS: dict[str, tuple[str, ...]] = {
    "Oncology": (
        "ZEAL_ADSL", "ZEAL_ADAE", "ZEAL_ADLB", "DMT01", "DST01", "AET01", "AET02",
        "AET04", "DTHT01", "AEL02", "KMG01", "TTET01", "COXT01", "RSPT01", "FSTG02",
        "LBT01", "EXT01", "DMT01_ARD", "AET02_ARD", "FDA Table 2",
    ),
    "Cardiology": (
        "ZEAL_ADSL", "ZEAL_ADAE", "ZEAL_ADLB", "DMT01", "DST01", "AET01", "AET02",
        "AET03", "DTHT01", "KMG01", "TTET01", "COXT01", "VST01", "EGT01", "EGT02",
        "LBT01", "CMT01A", "DMT01_ARD", "FDA Table 2",
    ),
    "Neurology": (
        "ZEAL_ADSL", "ZEAL_ADAE", "ZEAL_ADLB", "DMT01", "DST01", "AET01", "AET02",
        "AEL02", "MMRMT01", "AOVT01", "LBT01", "VST01", "CMT01A", "MHT01", "EXT01",
    ),
    "Immunology": (
        "ZEAL_ADSL", "ZEAL_ADAE", "ZEAL_ADLB", "DMT01", "DST01", "AET01", "AET02",
        "AET05", "AET10", "RSPT01", "LGRT02", "FSTG01", "LBT01", "LBT07", "AET02_ARD",
    ),
    "Infectious disease": (
        "ZEAL_ADSL", "ZEAL_ADAE", "ZEAL_ADLB", "DMT01", "DST01", "AET01", "AET02",
        "RSPT01", "LBT01", "LBT04", "LBT14", "MNG01", "EXT01", "VST01",
    ),
    "Metabolism": (
        "ZEAL_ADSL", "ZEAL_ADAE", "ZEAL_ADLB", "DMT01", "DST01", "AET01", "AET02",
        "MMRMT01", "AOVT01", "VST01", "VST02", "LBT01", "MNG01", "EXT01", "CMT01A",
    ),
}

DEFAULT_RECOMMENDATIONS: tuple[str, ...] = (
    "ZEAL_ADSL", "ZEAL_ADAE", "DMT01", "DST01", "AET01", "AET02", "AEL02",
    "LBT01", "VST01", "EXT01", "KMG01", "DMT01_ARD", "AET02_ARD",
)


@functools.lru_cache(maxsize=1)
def load_bundled_catalog() -> dict[str, Any]:
    """Read the offline bundled TLG/Cardinal/Pipeline catalog JSON."""
    return json.loads(CATALOG_FILE.read_text(encoding="utf-8"))


def _row_to_template(row: Any) -> CatalogTemplate:
    return CatalogTemplate(
        id=row["id"],
        title=row["title"],
        output_type=row["output_type"],
        topic=row["topic"],
        source_catalog=row["source_catalog"],
        featured=bool(row["featured"]),
        ard_ready=bool(row["ard_ready"]),
        datasets=json.loads(row["datasets_json"] or "[]"),
        population=row["population"],
        legacy_id=row["legacy_id"],
        default_qc=row["default_qc"],
        default_priority=row["default_priority"],
        description=row["description"],
        key_variables=json.loads(row["key_variables_json"] or "[]"),
    )


def sync_bundled_catalog(db: TrackerDatabase) -> int:
    """Insert or refresh all bundled offline templates into SQLite. Returns count synced."""
    payload = load_bundled_catalog()
    items = payload.get("templates", [])
    with db.tx():
        db.executemany(
            """
            INSERT INTO catalog_templates(
                id, title, output_type, topic, source_catalog, featured, ard_ready,
                datasets_json, population, legacy_id, default_qc, default_priority,
                description, key_variables_json
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                title = excluded.title,
                output_type = excluded.output_type,
                topic = excluded.topic,
                source_catalog = excluded.source_catalog,
                featured = excluded.featured,
                ard_ready = excluded.ard_ready,
                datasets_json = excluded.datasets_json,
                population = excluded.population,
                legacy_id = excluded.legacy_id,
                default_qc = excluded.default_qc,
                default_priority = excluded.default_priority,
                description = excluded.description,
                key_variables_json = excluded.key_variables_json
            """,
            [
                (
                    t["id"],
                    t["title"],
                    t["output_type"],
                    t["topic"],
                    t.get("source_catalog", "TLG Catalog"),
                    1 if t.get("featured") else 0,
                    1 if t.get("ard_ready") else 0,
                    json.dumps(t.get("datasets") or []),
                    t.get("population", ""),
                    t.get("legacy_id", ""),
                    t.get("default_qc", "Code review"),
                    t.get("default_priority", "Medium"),
                    t.get("description", ""),
                    json.dumps(t.get("key_variables") or []),
                )
                for t in items
            ],
        )
        db.set_meta("catalog_synced", True)
    return len(items)


def ensure_catalog(db: TrackerDatabase) -> None:
    """Ensure the catalog table has been populated with the bundled catalog.

    The check runs once per database handle: templates are never deleted, so once the
    catalog is populated *and committed* it stays populated. Inside a transaction the
    result is not memoized, because the surrounding transaction may still roll back.
    """
    if getattr(db, "_catalog_ready", False):
        return
    row = db.query_one("SELECT COUNT(*) AS n FROM catalog_templates")
    if row is None or int(row["n"]) == 0:
        sync_bundled_catalog(db)
    if not db.in_transaction:
        db._catalog_ready = True


def get_template(db: TrackerDatabase, template_id: str) -> CatalogTemplate:
    """Fetch a single catalog template by ID (case-insensitive fallback)."""
    ensure_catalog(db)
    row = db.query_one("SELECT * FROM catalog_templates WHERE id = ?", (template_id,))
    if row is None:
        row = db.query_one(
            "SELECT * FROM catalog_templates WHERE UPPER(id) = UPPER(?)",
            (template_id,),
        )
    if row is None:
        raise NotFoundError(f"Catalog template '{template_id}' not found.")
    return _row_to_template(row)


def list_templates(
    db: TrackerDatabase,
    *,
    query: str | None = None,
    topic: str | None = None,
    output_type: str | None = None,
    source_catalog: str | None = None,
    dataset: str | None = None,
    featured_only: bool = False,
    ard_only: bool = False,
    limit: int | None = None,
) -> list[CatalogTemplate]:
    """Browse and filter catalog templates across multiple facets."""
    ensure_catalog(db)
    sql = "SELECT * FROM catalog_templates WHERE 1 = 1"
    params: list[Any] = []
    if topic:
        sql += " AND LOWER(topic) = LOWER(?)"
        params.append(topic.strip())
    if output_type:
        sql += " AND LOWER(output_type) = LOWER(?)"
        params.append(output_type.strip())
    if source_catalog:
        sql += " AND LOWER(source_catalog) = LOWER(?)"
        params.append(source_catalog.strip())
    if featured_only:
        sql += " AND featured = 1"
    if ard_only:
        sql += " AND ard_ready = 1"
    sql += " ORDER BY featured DESC, topic ASC, id ASC"

    templates = [_row_to_template(r) for r in db.query(sql, params)]
    if dataset:
        target_ds = dataset.strip().upper()
        templates = [t for t in templates if target_ds in {d.upper() for d in t.datasets}]
    if query and query.strip():
        needle = query.strip().lower()
        templates = [
            t
            for t in templates
            if needle in t.id.lower()
            or needle in t.title.lower()
            or needle in t.topic.lower()
            or needle in t.description.lower()
            or any(needle in d.lower() for d in t.datasets)
        ]
    if limit is not None and limit > 0:
        return templates[:limit]
    return templates


def catalog_facets(db: TrackerDatabase) -> dict[str, Any]:
    """Return facet counts (topics, output_types, source_catalogs, datasets, totals)."""
    ensure_catalog(db)
    all_items = list_templates(db)
    topics: dict[str, int] = {}
    output_types: dict[str, int] = {}
    sources: dict[str, int] = {}
    datasets: dict[str, int] = {}
    featured_count = 0
    ard_count = 0
    for item in all_items:
        topics[item.topic] = topics.get(item.topic, 0) + 1
        output_types[item.output_type] = output_types.get(item.output_type, 0) + 1
        sources[item.source_catalog] = sources.get(item.source_catalog, 0) + 1
        for ds in item.datasets:
            datasets[ds] = datasets.get(ds, 0) + 1
        if item.featured:
            featured_count += 1
        if item.ard_ready:
            ard_count += 1
    return {
        "total": len(all_items),
        "featured": featured_count,
        "ard_ready": ard_count,
        "topics": [{"name": k, "count": topics[k]} for k in sorted(topics)],
        "output_types": [{"name": k, "count": output_types[k]} for k in sorted(output_types)],
        "source_catalogs": [{"name": k, "count": sources[k]} for k in sorted(sources)],
        "datasets": [{"name": k, "count": datasets[k]} for k in sorted(datasets)],
    }


def register_template(
    db: TrackerDatabase,
    *,
    template_id: str,
    title: str,
    output_type: str = "Table",
    topic: str = "General",
    source_catalog: str = "Custom",
    datasets: list[str] | None = None,
    population: str = 'Safety Population (SAFFL == "Y")',
    default_qc: str = "Code review",
    default_priority: str = "Medium",
    description: str = "",
    key_variables: list[str] | None = None,
    featured: bool = False,
    ard_ready: bool = False,
    legacy_id: str = "",
    actor: str = "system",
) -> CatalogTemplate:
    """Register a custom template in the SQLite catalog."""
    AUTH.require(db, actor, "catalog.write")
    ensure_catalog(db)
    tid = normalize_identifier(template_id, "template_id")
    clean_title = str(title or "").strip()
    if not clean_title:
        raise ValidationError("Template title cannot be empty.")
    clean_type = normalize_choice(output_type, VALID_OUTPUT_TYPES, "output_type")
    clean_source = normalize_choice(source_catalog, VALID_SOURCE_CATALOGS, "source_catalog", default="Custom")
    clean_qc = normalize_choice(default_qc, QC_LEVELS, "default_qc", default="Code review")
    clean_priority = normalize_choice(default_priority, PRIORITIES, "default_priority", default="Medium")
    clean_topic = str(topic or "General").strip() or "General"
    clean_datasets = sorted({str(d).strip().upper() for d in (datasets or ["ADSL"]) if str(d).strip()})
    clean_vars = [str(v).strip().upper() for v in (key_variables or []) if str(v).strip()]

    existing = db.query_one("SELECT id FROM catalog_templates WHERE UPPER(id) = UPPER(?)", (tid,))
    if existing is not None:
        raise ConflictError(f"Catalog template '{tid}' already exists.")

    with db.tx():
        db.execute(
            """
            INSERT INTO catalog_templates(
                id, title, output_type, topic, source_catalog, featured, ard_ready,
                datasets_json, population, legacy_id, default_qc, default_priority,
                description, key_variables_json
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tid,
                clean_title[:240],
                clean_type,
                clean_topic[:120],
                clean_source,
                1 if featured else 0,
                1 if ard_ready else 0,
                json.dumps(clean_datasets),
                str(population or "").strip()[:240],
                str(legacy_id or "").strip()[:64],
                clean_qc,
                clean_priority,
                str(description or "").strip()[:2000],
                json.dumps(clean_vars),
            ),
        )
        db.record_audit(
            actor=actor,
            entity_type="catalog_template",
            entity_id=tid,
            action="create",
            new_value={"id": tid, "title": clean_title, "topic": clean_topic},
        )
        db.bump_revision()
    return get_template(db, tid)


def recommend_for_area(db: TrackerDatabase, therapeutic_area: str) -> list[CatalogTemplate]:
    """Return recommended catalog templates for a clinical therapeutic area."""
    ensure_catalog(db)
    area_key = next(
        (k for k in AREA_RECOMMENDATIONS if k.lower() == (therapeutic_area or "").strip().lower()),
        None,
    )
    ids = AREA_RECOMMENDATIONS.get(area_key, DEFAULT_RECOMMENDATIONS) if area_key else DEFAULT_RECOMMENDATIONS
    out: list[CatalogTemplate] = []
    for tid in ids:
        try:
            out.append(get_template(db, tid))
        except NotFoundError:
            continue
    return out
