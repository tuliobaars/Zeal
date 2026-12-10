# SPDX-License-Identifier: MIT
"""Versioned schema migrations with per-dialect DDL and before/after hooks.

Each :class:`Migration` carries one *step* per SQL dialect: either a native DDL
script (``str``) or a callable ``step(db)`` for data migrations. All pending
migrations run inside one write transaction (SQLite ``BEGIN IMMEDIATE`` /
PostgreSQL transactional DDL under an advisory lock), so concurrent openers
are serialized and a failed upgrade leaves the database untouched.

Extending the schema (e.g. a v2 feature module)::

    from protocol_tracker.storage.migrations import DEFAULT_MIGRATIONS, Migration

    DEFAULT_MIGRATIONS.register(Migration(
        version=2,
        description="QC sign-off table",
        steps={
            "sqlite": "CREATE TABLE IF NOT EXISTS qc_signoffs (...);",
            "postgres": "CREATE TABLE IF NOT EXISTS qc_signoffs (...);",
        },
    ))

or build an isolated registry with ``DEFAULT_MIGRATIONS.copy()`` and pass it
as ``TrackerDatabase(..., migrations=registry)``. Hooks registered with
:meth:`MigrationRegistry.add_hook` run inside the migration transaction.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Callable, Iterable, Literal, Mapping, Union

from ..models import StorageBackendError, TrackerError

if TYPE_CHECKING:  # pragma: no cover
    from ..db import TrackerDatabase

MigrationStep = Union[str, Callable[["TrackerDatabase"], None]]
MigrationHook = Callable[["TrackerDatabase", "Migration"], None]
HookEvent = Literal["before", "after"]


# ---- Bootstrap (meta table must exist before the version can be read) ------------------------------

BOOTSTRAP_SQL: dict[str, str] = {
    "sqlite": "CREATE TABLE IF NOT EXISTS meta (\n    key TEXT PRIMARY KEY,\n    value TEXT NOT NULL\n);",
    "postgres": 'CREATE TABLE IF NOT EXISTS meta (\n    key TEXT COLLATE "C" PRIMARY KEY,\n    value TEXT COLLATE "C" NOT NULL\n);',
}


# ---- v1 schema: SQLite (verbatim from the v1 engine) -----------------------------------------------

SQLITE_SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS studies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    study_code TEXT NOT NULL UNIQUE COLLATE NOCASE,
    title TEXT NOT NULL,
    protocol_version TEXT NOT NULL DEFAULT 'v1.0',
    sponsor TEXT NOT NULL DEFAULT 'Acme Therapeutics',
    therapeutic_area TEXT NOT NULL DEFAULT 'General',
    indication TEXT NOT NULL DEFAULT '',
    phase TEXT NOT NULL DEFAULT 'Phase 3',
    design TEXT NOT NULL DEFAULT '',
    allocation TEXT NOT NULL DEFAULT '1:1',
    investigational_drug TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    target_enrollment INTEGER NOT NULL DEFAULT 200,
    primary_endpoint TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Active',
    profile_key TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS study_arms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    study_id INTEGER NOT NULL REFERENCES studies(id) ON DELETE CASCADE,
    arm_key TEXT NOT NULL,
    label TEXT NOT NULL,
    short TEXT NOT NULL DEFAULT '',
    ratio REAL NOT NULL DEFAULT 1.0,
    rank INTEGER NOT NULL DEFAULT 1,
    UNIQUE(study_id, arm_key)
);

CREATE TABLE IF NOT EXISTS milestones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    study_id INTEGER NOT NULL REFERENCES studies(id) ON DELETE CASCADE,
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    target_date TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Planned',
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(study_id, code)
);

CREATE TABLE IF NOT EXISTS catalog_templates (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    output_type TEXT NOT NULL,
    topic TEXT NOT NULL,
    source_catalog TEXT NOT NULL DEFAULT 'TLG Catalog',
    featured INTEGER NOT NULL DEFAULT 0,
    ard_ready INTEGER NOT NULL DEFAULT 0,
    datasets_json TEXT NOT NULL DEFAULT '[]',
    population TEXT NOT NULL DEFAULT '',
    legacy_id TEXT NOT NULL DEFAULT '',
    default_qc TEXT NOT NULL DEFAULT 'Code review',
    default_priority TEXT NOT NULL DEFAULT 'Medium',
    description TEXT NOT NULL DEFAULT '',
    key_variables_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS deliverables (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    study_id INTEGER NOT NULL REFERENCES studies(id) ON DELETE CASCADE,
    code TEXT NOT NULL,
    title TEXT NOT NULL,
    deliverable_type TEXT NOT NULL DEFAULT 'Table',
    template_id TEXT NOT NULL DEFAULT '',
    topic TEXT NOT NULL DEFAULT 'General',
    status TEXT NOT NULL DEFAULT 'Not started',
    owner TEXT NOT NULL DEFAULT '',
    qc_owner TEXT NOT NULL DEFAULT '',
    qc_level TEXT NOT NULL DEFAULT 'Code review',
    priority TEXT NOT NULL DEFAULT 'Medium',
    risk TEXT NOT NULL DEFAULT 'Low',
    milestone_id INTEGER REFERENCES milestones(id) ON DELETE SET NULL,
    due_date TEXT,
    notes TEXT NOT NULL DEFAULT '',
    position REAL NOT NULL DEFAULT 1.0,
    deleted INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT,
    UNIQUE(study_id, code)
);

CREATE TABLE IF NOT EXISTS deliverable_specs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    deliverable_id INTEGER NOT NULL UNIQUE REFERENCES deliverables(id) ON DELETE CASCADE,
    spec_version TEXT NOT NULL DEFAULT '1.0',
    title TEXT NOT NULL DEFAULT '',
    subtitle TEXT NOT NULL DEFAULT '',
    population TEXT NOT NULL DEFAULT '',
    population_filter TEXT NOT NULL DEFAULT '',
    datasets_json TEXT NOT NULL DEFAULT '[]',
    key_variables_json TEXT NOT NULL DEFAULT '[]',
    analysis_method TEXT NOT NULL DEFAULT '',
    shell_reference TEXT NOT NULL DEFAULT '',
    footnotes_json TEXT NOT NULL DEFAULT '[]',
    ard_enabled INTEGER NOT NULL DEFAULT 0,
    programming_notes TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    updated_by TEXT NOT NULL DEFAULT 'system'
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    actor TEXT NOT NULL DEFAULT 'system',
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    action TEXT NOT NULL,
    field_name TEXT NOT NULL DEFAULT '',
    old_value TEXT,
    new_value TEXT,
    detail TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_deliverables_study ON deliverables(study_id, deleted, position);
CREATE INDEX IF NOT EXISTS idx_deliverables_status ON deliverables(status);
CREATE INDEX IF NOT EXISTS idx_deliverables_template ON deliverables(template_id);
CREATE INDEX IF NOT EXISTS idx_catalog_topic ON catalog_templates(topic);
CREATE INDEX IF NOT EXISTS idx_catalog_type ON catalog_templates(output_type);
CREATE INDEX IF NOT EXISTS idx_audit_entity ON audit_log(entity_type, entity_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_audit_time ON audit_log(timestamp);
"""


# ---- v1 schema: PostgreSQL 16 ----------------------------------------------------------------------
# Column order and names mirror SQLITE_SCHEMA_V1 exactly. Type mapping:
#   INTEGER PRIMARY KEY AUTOINCREMENT -> BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY
#   INTEGER (FK / counters)           -> BIGINT (SQLite integers are 64-bit)
#   INTEGER 0/1 flags                 -> INTEGER (portable SQL compares with 0/1 literals)
#   REAL                              -> DOUBLE PRECISION (SQLite REAL is 8-byte; PG REAL is 4-byte)
#   TEXT                              -> TEXT COLLATE "C" (byte order == SQLite BINARY collation)
#   UNIQUE ... COLLATE NOCASE         -> UNIQUE index on LOWER(col) (ASCII folding under "C")
# Extra: idx_deliverables_milestone, because PostgreSQL does not index FK columns and
# ON DELETE SET NULL from milestones would otherwise scan deliverables.
# Dates/timestamps intentionally stay ISO-8601 TEXT so values round-trip byte-identically.

POSTGRES_SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT COLLATE "C" PRIMARY KEY,
    value TEXT COLLATE "C" NOT NULL
);

CREATE TABLE IF NOT EXISTS studies (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    study_code TEXT COLLATE "C" NOT NULL,
    title TEXT COLLATE "C" NOT NULL,
    protocol_version TEXT COLLATE "C" NOT NULL DEFAULT 'v1.0',
    sponsor TEXT COLLATE "C" NOT NULL DEFAULT 'Acme Therapeutics',
    therapeutic_area TEXT COLLATE "C" NOT NULL DEFAULT 'General',
    indication TEXT COLLATE "C" NOT NULL DEFAULT '',
    phase TEXT COLLATE "C" NOT NULL DEFAULT 'Phase 3',
    design TEXT COLLATE "C" NOT NULL DEFAULT '',
    allocation TEXT COLLATE "C" NOT NULL DEFAULT '1:1',
    investigational_drug TEXT COLLATE "C" NOT NULL DEFAULT '',
    summary TEXT COLLATE "C" NOT NULL DEFAULT '',
    target_enrollment BIGINT NOT NULL DEFAULT 200,
    primary_endpoint TEXT COLLATE "C" NOT NULL DEFAULT '',
    status TEXT COLLATE "C" NOT NULL DEFAULT 'Active',
    profile_key TEXT COLLATE "C" NOT NULL DEFAULT '',
    created_at TEXT COLLATE "C" NOT NULL,
    updated_at TEXT COLLATE "C" NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_studies_study_code_nocase ON studies (LOWER(study_code));

CREATE TABLE IF NOT EXISTS study_arms (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    study_id BIGINT NOT NULL REFERENCES studies(id) ON DELETE CASCADE,
    arm_key TEXT COLLATE "C" NOT NULL,
    label TEXT COLLATE "C" NOT NULL,
    short TEXT COLLATE "C" NOT NULL DEFAULT '',
    ratio DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    rank BIGINT NOT NULL DEFAULT 1,
    UNIQUE (study_id, arm_key)
);

CREATE TABLE IF NOT EXISTS milestones (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    study_id BIGINT NOT NULL REFERENCES studies(id) ON DELETE CASCADE,
    code TEXT COLLATE "C" NOT NULL,
    name TEXT COLLATE "C" NOT NULL,
    target_date TEXT COLLATE "C" NOT NULL,
    status TEXT COLLATE "C" NOT NULL DEFAULT 'Planned',
    description TEXT COLLATE "C" NOT NULL DEFAULT '',
    created_at TEXT COLLATE "C" NOT NULL,
    updated_at TEXT COLLATE "C" NOT NULL,
    UNIQUE (study_id, code)
);

CREATE TABLE IF NOT EXISTS catalog_templates (
    id TEXT COLLATE "C" PRIMARY KEY,
    title TEXT COLLATE "C" NOT NULL,
    output_type TEXT COLLATE "C" NOT NULL,
    topic TEXT COLLATE "C" NOT NULL,
    source_catalog TEXT COLLATE "C" NOT NULL DEFAULT 'TLG Catalog',
    featured INTEGER NOT NULL DEFAULT 0,
    ard_ready INTEGER NOT NULL DEFAULT 0,
    datasets_json TEXT COLLATE "C" NOT NULL DEFAULT '[]',
    population TEXT COLLATE "C" NOT NULL DEFAULT '',
    legacy_id TEXT COLLATE "C" NOT NULL DEFAULT '',
    default_qc TEXT COLLATE "C" NOT NULL DEFAULT 'Code review',
    default_priority TEXT COLLATE "C" NOT NULL DEFAULT 'Medium',
    description TEXT COLLATE "C" NOT NULL DEFAULT '',
    key_variables_json TEXT COLLATE "C" NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS deliverables (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    study_id BIGINT NOT NULL REFERENCES studies(id) ON DELETE CASCADE,
    code TEXT COLLATE "C" NOT NULL,
    title TEXT COLLATE "C" NOT NULL,
    deliverable_type TEXT COLLATE "C" NOT NULL DEFAULT 'Table',
    template_id TEXT COLLATE "C" NOT NULL DEFAULT '',
    topic TEXT COLLATE "C" NOT NULL DEFAULT 'General',
    status TEXT COLLATE "C" NOT NULL DEFAULT 'Not started',
    owner TEXT COLLATE "C" NOT NULL DEFAULT '',
    qc_owner TEXT COLLATE "C" NOT NULL DEFAULT '',
    qc_level TEXT COLLATE "C" NOT NULL DEFAULT 'Code review',
    priority TEXT COLLATE "C" NOT NULL DEFAULT 'Medium',
    risk TEXT COLLATE "C" NOT NULL DEFAULT 'Low',
    milestone_id BIGINT REFERENCES milestones(id) ON DELETE SET NULL,
    due_date TEXT COLLATE "C",
    notes TEXT COLLATE "C" NOT NULL DEFAULT '',
    position DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    deleted INTEGER NOT NULL DEFAULT 0,
    created_at TEXT COLLATE "C" NOT NULL,
    updated_at TEXT COLLATE "C" NOT NULL,
    completed_at TEXT COLLATE "C",
    UNIQUE (study_id, code)
);

CREATE TABLE IF NOT EXISTS deliverable_specs (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    deliverable_id BIGINT NOT NULL UNIQUE REFERENCES deliverables(id) ON DELETE CASCADE,
    spec_version TEXT COLLATE "C" NOT NULL DEFAULT '1.0',
    title TEXT COLLATE "C" NOT NULL DEFAULT '',
    subtitle TEXT COLLATE "C" NOT NULL DEFAULT '',
    population TEXT COLLATE "C" NOT NULL DEFAULT '',
    population_filter TEXT COLLATE "C" NOT NULL DEFAULT '',
    datasets_json TEXT COLLATE "C" NOT NULL DEFAULT '[]',
    key_variables_json TEXT COLLATE "C" NOT NULL DEFAULT '[]',
    analysis_method TEXT COLLATE "C" NOT NULL DEFAULT '',
    shell_reference TEXT COLLATE "C" NOT NULL DEFAULT '',
    footnotes_json TEXT COLLATE "C" NOT NULL DEFAULT '[]',
    ard_enabled INTEGER NOT NULL DEFAULT 0,
    programming_notes TEXT COLLATE "C" NOT NULL DEFAULT '',
    updated_at TEXT COLLATE "C" NOT NULL,
    updated_by TEXT COLLATE "C" NOT NULL DEFAULT 'system'
);

CREATE TABLE IF NOT EXISTS audit_log (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    timestamp TEXT COLLATE "C" NOT NULL,
    actor TEXT COLLATE "C" NOT NULL DEFAULT 'system',
    entity_type TEXT COLLATE "C" NOT NULL,
    entity_id TEXT COLLATE "C" NOT NULL,
    action TEXT COLLATE "C" NOT NULL,
    field_name TEXT COLLATE "C" NOT NULL DEFAULT '',
    old_value TEXT COLLATE "C",
    new_value TEXT COLLATE "C",
    detail TEXT COLLATE "C" NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_deliverables_study ON deliverables(study_id, deleted, position);
CREATE INDEX IF NOT EXISTS idx_deliverables_status ON deliverables(status);
CREATE INDEX IF NOT EXISTS idx_deliverables_template ON deliverables(template_id);
CREATE INDEX IF NOT EXISTS idx_deliverables_milestone ON deliverables(milestone_id);
CREATE INDEX IF NOT EXISTS idx_catalog_topic ON catalog_templates(topic);
CREATE INDEX IF NOT EXISTS idx_catalog_type ON catalog_templates(output_type);
CREATE INDEX IF NOT EXISTS idx_audit_entity ON audit_log(entity_type, entity_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_audit_time ON audit_log(timestamp);
"""


# ---- Migration model & registry --------------------------------------------------------------------

@dataclass(frozen=True)
class Migration:
    """One schema version step with per-dialect implementations."""

    version: int
    description: str
    steps: Mapping[str, MigrationStep] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.version, int) or self.version < 1:
            raise ValueError(f"Migration version must be a positive integer, got {self.version!r}.")
        if not self.steps:
            raise ValueError(f"Migration {self.version} defines no dialect steps.")

    def step_for(self, dialect: str) -> MigrationStep:
        try:
            return self.steps[dialect]
        except KeyError:
            raise StorageBackendError(
                f"Migration {self.version} ({self.description}) has no implementation for the "
                f"'{dialect}' backend (available: {', '.join(sorted(self.steps))})."
            ) from None


class MigrationRegistry:
    """Ordered collection of migrations plus before/after hooks."""

    def __init__(
        self,
        migrations: Iterable[Migration] = (),
        *,
        before: Iterable[MigrationHook] = (),
        after: Iterable[MigrationHook] = (),
    ) -> None:
        self._migrations: dict[int, Migration] = {}
        self._hooks: dict[str, list[MigrationHook]] = {"before": list(before), "after": list(after)}
        for m in migrations:
            self.register(m)

    # registration
    def register(self, migration: Migration) -> Migration:
        if migration.version in self._migrations:
            raise ValueError(f"Migration version {migration.version} is already registered.")
        self._migrations[migration.version] = migration
        return migration

    def add_hook(self, event: HookEvent, hook: MigrationHook) -> MigrationHook:
        if event not in self._hooks:
            raise ValueError("Hook event must be 'before' or 'after'.")
        self._hooks[event].append(hook)
        return hook

    def copy(self) -> "MigrationRegistry":
        return MigrationRegistry(
            self._migrations.values(), before=self._hooks["before"], after=self._hooks["after"]
        )

    # queries
    @property
    def migrations(self) -> list[Migration]:
        return [self._migrations[v] for v in sorted(self._migrations)]

    @property
    def latest_version(self) -> int:
        return max(self._migrations, default=0)

    def pending(self, current_version: int) -> list[Migration]:
        return [m for m in self.migrations if m.version > current_version]

    # execution
    def apply(self, db: "TrackerDatabase") -> list[int]:
        """Bring ``db`` up to :attr:`latest_version`; returns the versions applied."""
        backend = db.backend
        dialect = backend.dialect
        if dialect not in BOOTSTRAP_SQL:
            raise StorageBackendError(f"No bootstrap DDL for dialect '{dialect}'.")
        applied: list[int] = []
        with db.tx():
            backend.lock_for_migration()
            backend.executescript(BOOTSTRAP_SQL[dialect])
            current = int(db.meta("schema_version", 0) or 0)
            latest = self.latest_version
            if current > latest:
                raise StorageBackendError(
                    f"Database schema version {current} is newer than this build supports ({latest}); "
                    "upgrade protocol_tracker before opening it."
                )
            for migration in self.pending(current):
                step = migration.step_for(dialect)  # fail before running anything for this version
                try:
                    for hook in self._hooks["before"]:
                        hook(db, migration)
                    if isinstance(step, str):
                        backend.executescript(step)
                    else:
                        step(db)
                    db.set_meta("schema_version", migration.version)
                    for hook in self._hooks["after"]:
                        hook(db, migration)
                except TrackerError:
                    raise
                except Exception as exc:
                    raise StorageBackendError(
                        f"Schema migration {migration.version} ({migration.description}) failed on "
                        f"{dialect}: {exc}"
                    ) from exc
                applied.append(migration.version)
            if db.meta("revision") is None:
                db.set_meta("revision", 0)
        return applied


BASE_SCHEMA_V1 = Migration(
    version=1,
    description="v1 baseline: studies, arms, milestones, catalog, deliverables, specs, audit log",
    steps={"sqlite": SQLITE_SCHEMA_V1, "postgres": POSTGRES_SCHEMA_V1},
)


# ---- v2 schema: protocol version snapshots + deliverable impact flags ------------------------------

SQLITE_SCHEMA_V2 = """
CREATE TABLE IF NOT EXISTS protocol_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    study_id INTEGER NOT NULL REFERENCES studies(id) ON DELETE CASCADE,
    document_type TEXT NOT NULL,
    document_version TEXT NOT NULL DEFAULT '',
    protocol_version TEXT NOT NULL DEFAULT '',
    document_date TEXT,
    source_name TEXT NOT NULL DEFAULT '',
    source_format TEXT NOT NULL DEFAULT '',
    sha256 TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    parser_version TEXT NOT NULL DEFAULT '',
    snapshot_json TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    imported_by TEXT NOT NULL DEFAULT 'system'
);

CREATE TABLE IF NOT EXISTS deliverable_flags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    deliverable_id INTEGER NOT NULL REFERENCES deliverables(id) ON DELETE CASCADE,
    study_id INTEGER NOT NULL REFERENCES studies(id) ON DELETE CASCADE,
    flag_type TEXT NOT NULL,
    impact TEXT NOT NULL,
    from_version_id INTEGER REFERENCES protocol_versions(id) ON DELETE SET NULL,
    to_version_id INTEGER REFERENCES protocol_versions(id) ON DELETE SET NULL,
    reasons_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL,
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_at TEXT NOT NULL,
    resolved_at TEXT,
    resolved_by TEXT NOT NULL DEFAULT '',
    resolution TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_protocol_versions_study ON protocol_versions(study_id, document_type, id);
CREATE INDEX IF NOT EXISTS idx_flags_deliverable ON deliverable_flags(deliverable_id, status);
CREATE INDEX IF NOT EXISTS idx_flags_study ON deliverable_flags(study_id, status);
"""

POSTGRES_SCHEMA_V2 = """
CREATE TABLE IF NOT EXISTS protocol_versions (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    study_id BIGINT NOT NULL REFERENCES studies(id) ON DELETE CASCADE,
    document_type TEXT COLLATE "C" NOT NULL,
    document_version TEXT COLLATE "C" NOT NULL DEFAULT '',
    protocol_version TEXT COLLATE "C" NOT NULL DEFAULT '',
    document_date TEXT COLLATE "C",
    source_name TEXT COLLATE "C" NOT NULL DEFAULT '',
    source_format TEXT COLLATE "C" NOT NULL DEFAULT '',
    sha256 TEXT COLLATE "C" NOT NULL,
    content_hash TEXT COLLATE "C" NOT NULL,
    parser_version TEXT COLLATE "C" NOT NULL DEFAULT '',
    snapshot_json TEXT COLLATE "C" NOT NULL,
    imported_at TEXT COLLATE "C" NOT NULL,
    imported_by TEXT COLLATE "C" NOT NULL DEFAULT 'system'
);

CREATE TABLE IF NOT EXISTS deliverable_flags (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    deliverable_id BIGINT NOT NULL REFERENCES deliverables(id) ON DELETE CASCADE,
    study_id BIGINT NOT NULL REFERENCES studies(id) ON DELETE CASCADE,
    flag_type TEXT COLLATE "C" NOT NULL,
    impact TEXT COLLATE "C" NOT NULL,
    from_version_id BIGINT REFERENCES protocol_versions(id) ON DELETE SET NULL,
    to_version_id BIGINT REFERENCES protocol_versions(id) ON DELETE SET NULL,
    reasons_json TEXT COLLATE "C" NOT NULL DEFAULT '[]',
    status TEXT COLLATE "C" NOT NULL DEFAULT 'open',
    created_at TEXT COLLATE "C" NOT NULL,
    created_by TEXT COLLATE "C" NOT NULL DEFAULT 'system',
    updated_at TEXT COLLATE "C" NOT NULL,
    resolved_at TEXT COLLATE "C",
    resolved_by TEXT COLLATE "C" NOT NULL DEFAULT '',
    resolution TEXT COLLATE "C" NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_protocol_versions_study ON protocol_versions(study_id, document_type, id);
CREATE INDEX IF NOT EXISTS idx_flags_deliverable ON deliverable_flags(deliverable_id, status);
CREATE INDEX IF NOT EXISTS idx_flags_study ON deliverable_flags(study_id, status);
CREATE INDEX IF NOT EXISTS idx_flags_from_version ON deliverable_flags(from_version_id);
CREATE INDEX IF NOT EXISTS idx_flags_to_version ON deliverable_flags(to_version_id);
"""

PROTOCOL_VERSIONING_V2 = Migration(
    version=2,
    description="protocol_versions snapshots and deliverable_flags (stale / re-QC impact flags)",
    steps={"sqlite": SQLITE_SCHEMA_V2, "postgres": POSTGRES_SCHEMA_V2},
)


# ---- v3 schema: users, sessions and QC sign-off (signatures, checklist items, findings) -------------

SQLITE_SCHEMA_V3 = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name TEXT NOT NULL DEFAULT '',
    roles TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    password_hash TEXT NOT NULL,
    password_changed_at TEXT NOT NULL,
    failed_logins INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT,
    last_login_at TEXT,
    created_at TEXT NOT NULL,
    created_by TEXT NOT NULL DEFAULT 'system',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS auth_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    client TEXT NOT NULL DEFAULT 'api',
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT
);

CREATE TABLE IF NOT EXISTS qc_signoffs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    deliverable_id INTEGER NOT NULL REFERENCES deliverables(id) ON DELETE CASCADE,
    cycle INTEGER NOT NULL,
    signer_role TEXT NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id),
    username TEXT NOT NULL,
    meaning TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    spec_version TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'valid',
    signed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS qc_checklist_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    deliverable_id INTEGER NOT NULL REFERENCES deliverables(id) ON DELETE CASCADE,
    cycle INTEGER NOT NULL,
    item_key TEXT NOT NULL,
    text TEXT NOT NULL,
    result TEXT NOT NULL DEFAULT 'pending',
    comment TEXT NOT NULL DEFAULT '',
    checked_by TEXT NOT NULL DEFAULT '',
    checked_at TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(deliverable_id, cycle, item_key)
);

CREATE TABLE IF NOT EXISTS qc_findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    deliverable_id INTEGER NOT NULL REFERENCES deliverables(id) ON DELETE CASCADE,
    cycle INTEGER NOT NULL,
    severity TEXT NOT NULL,
    description TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    raised_by TEXT NOT NULL,
    raised_at TEXT NOT NULL,
    resolution TEXT NOT NULL DEFAULT '',
    resolved_by TEXT NOT NULL DEFAULT '',
    resolved_at TEXT,
    closed_by TEXT NOT NULL DEFAULT '',
    closed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_sessions_user ON auth_sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_signoffs_deliverable ON qc_signoffs(deliverable_id, cycle);
CREATE INDEX IF NOT EXISTS idx_findings_deliverable ON qc_findings(deliverable_id, status);
"""

POSTGRES_SCHEMA_V3 = """
CREATE TABLE IF NOT EXISTS users (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    username TEXT COLLATE "C" NOT NULL,
    display_name TEXT COLLATE "C" NOT NULL DEFAULT '',
    roles TEXT COLLATE "C" NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    password_hash TEXT COLLATE "C" NOT NULL,
    password_changed_at TEXT COLLATE "C" NOT NULL,
    failed_logins BIGINT NOT NULL DEFAULT 0,
    locked_until TEXT COLLATE "C",
    last_login_at TEXT COLLATE "C",
    created_at TEXT COLLATE "C" NOT NULL,
    created_by TEXT COLLATE "C" NOT NULL DEFAULT 'system',
    updated_at TEXT COLLATE "C" NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_users_username_nocase ON users (LOWER(username));

CREATE TABLE IF NOT EXISTS auth_sessions (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT COLLATE "C" NOT NULL UNIQUE,
    client TEXT COLLATE "C" NOT NULL DEFAULT 'api',
    created_at TEXT COLLATE "C" NOT NULL,
    expires_at TEXT COLLATE "C" NOT NULL,
    revoked_at TEXT COLLATE "C"
);

CREATE TABLE IF NOT EXISTS qc_signoffs (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    deliverable_id BIGINT NOT NULL REFERENCES deliverables(id) ON DELETE CASCADE,
    cycle BIGINT NOT NULL,
    signer_role TEXT COLLATE "C" NOT NULL,
    user_id BIGINT NOT NULL REFERENCES users(id),
    username TEXT COLLATE "C" NOT NULL,
    meaning TEXT COLLATE "C" NOT NULL,
    content_hash TEXT COLLATE "C" NOT NULL,
    spec_version TEXT COLLATE "C" NOT NULL DEFAULT '',
    status TEXT COLLATE "C" NOT NULL DEFAULT 'valid',
    signed_at TEXT COLLATE "C" NOT NULL
);

CREATE TABLE IF NOT EXISTS qc_checklist_items (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    deliverable_id BIGINT NOT NULL REFERENCES deliverables(id) ON DELETE CASCADE,
    cycle BIGINT NOT NULL,
    item_key TEXT COLLATE "C" NOT NULL,
    text TEXT COLLATE "C" NOT NULL,
    result TEXT COLLATE "C" NOT NULL DEFAULT 'pending',
    comment TEXT COLLATE "C" NOT NULL DEFAULT '',
    checked_by TEXT COLLATE "C" NOT NULL DEFAULT '',
    checked_at TEXT COLLATE "C",
    created_at TEXT COLLATE "C" NOT NULL,
    UNIQUE (deliverable_id, cycle, item_key)
);

CREATE TABLE IF NOT EXISTS qc_findings (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    deliverable_id BIGINT NOT NULL REFERENCES deliverables(id) ON DELETE CASCADE,
    cycle BIGINT NOT NULL,
    severity TEXT COLLATE "C" NOT NULL,
    description TEXT COLLATE "C" NOT NULL,
    status TEXT COLLATE "C" NOT NULL DEFAULT 'open',
    raised_by TEXT COLLATE "C" NOT NULL,
    raised_at TEXT COLLATE "C" NOT NULL,
    resolution TEXT COLLATE "C" NOT NULL DEFAULT '',
    resolved_by TEXT COLLATE "C" NOT NULL DEFAULT '',
    resolved_at TEXT COLLATE "C",
    closed_by TEXT COLLATE "C" NOT NULL DEFAULT '',
    closed_at TEXT COLLATE "C"
);

CREATE INDEX IF NOT EXISTS idx_sessions_user ON auth_sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_signoffs_deliverable ON qc_signoffs(deliverable_id, cycle);
CREATE INDEX IF NOT EXISTS idx_signoffs_user ON qc_signoffs(user_id);
CREATE INDEX IF NOT EXISTS idx_findings_deliverable ON qc_findings(deliverable_id, status);
"""

QC_SIGNOFF_V3 = Migration(
    version=3,
    description="users, auth_sessions and QC sign-off (qc_signoffs, qc_checklist_items, qc_findings)",
    steps={"sqlite": SQLITE_SCHEMA_V3, "postgres": POSTGRES_SCHEMA_V3},
)

#: Native DDL per dialect for every built-in migration, in order (used by parity checks and docs).
SCHEMA_DDL: dict[str, tuple[str, ...]] = {
    "sqlite": (SQLITE_SCHEMA_V1, SQLITE_SCHEMA_V2, SQLITE_SCHEMA_V3),
    "postgres": (POSTGRES_SCHEMA_V1, POSTGRES_SCHEMA_V2, POSTGRES_SCHEMA_V3),
}

#: Process-wide default registry used by ``TrackerDatabase`` unless ``migrations=`` is given.
DEFAULT_MIGRATIONS = MigrationRegistry([BASE_SCHEMA_V1, PROTOCOL_VERSIONING_V2, QC_SIGNOFF_V3])
