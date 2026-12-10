# SPDX-License-Identifier: MIT
"""Storage engine facade for Zeal Protocol & Deliverable Tracker.

``TrackerDatabase`` provides reentrant locking, atomic (savepoint-nested)
transactions, schema migrations, a revision counter, and audit logging on top
of a pluggable :mod:`protocol_tracker.storage` backend:

* ``sqlite`` (default) – single-file SQLite with WAL + foreign keys, stdlib only::

      TrackerDatabase("tracker.db")          # or ":memory:"

* ``postgres`` – PostgreSQL 16+ (optional ``psycopg`` 3)::

      TrackerDatabase("postgresql://user@host/db", schema="tracker")
      TrackerDatabase("host=db dbname=tracker", backend="postgres")

Domain modules issue portable SQL (see :mod:`protocol_tracker.storage.base`).
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
import threading
from typing import Any

from .models import AuditEvent, utc_now
from .storage import create_backend
from .storage.base import ExecResult, StorageBackend
from .storage.migrations import DEFAULT_MIGRATIONS, SQLITE_SCHEMA_V1, MigrationRegistry

log = logging.getLogger(__name__)

#: Schema version produced by the default migration registry.
SCHEMA_VERSION = DEFAULT_MIGRATIONS.latest_version

#: v1 SQLite DDL (kept for backwards compatibility; PostgreSQL DDL lives in storage.migrations).
SCHEMA_SQL = SQLITE_SCHEMA_V1


class _Transaction:
    """Reentrant transaction context manager.

    The outermost level opens a serialized write transaction on the backend
    (SQLite ``BEGIN IMMEDIATE``; PostgreSQL ``BEGIN`` + advisory lock); nested
    levels use savepoints so an inner failure rolls back only its own work.
    """

    def __init__(self, db: TrackerDatabase) -> None:
        self._db = db
        self._nested = False
        self._event_mark = 0

    def __enter__(self) -> TrackerDatabase:
        db = self._db
        db.lock.acquire()
        try:
            if db._tx_depth == 0:
                db.backend.begin()
                db._pending_events = []
            else:
                self._nested = True
                db.backend.savepoint(f"sp_{db._tx_depth}")
            self._event_mark = len(db._pending_events)
        except BaseException:
            db.lock.release()
            raise
        db._tx_depth += 1
        return db

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> bool:
        db = self._db
        backend = db.backend
        committed: list[dict[str, Any]] = []
        try:
            db._tx_depth -= 1
            if self._nested:
                sp = f"sp_{db._tx_depth}"
                if exc_type is not None:
                    del db._pending_events[self._event_mark:]  # events of rolled-back work never fire
                    self._quiet(backend.rollback_to_savepoint, sp)
                    self._quiet(backend.release_savepoint, sp)
                else:
                    backend.release_savepoint(sp)
            elif exc_type is not None:
                db._pending_events = []
                self._quiet(backend.rollback)
            else:
                try:
                    backend.commit()
                except BaseException:
                    # e.g. SQLITE_BUSY or a deferred constraint: never leave the transaction open.
                    db._pending_events = []
                    self._quiet(backend.rollback)
                    raise
                committed, db._pending_events = db._pending_events, []
        finally:
            db.lock.release()
        if committed:
            db._emit(committed)
        return False

    @staticmethod
    def _quiet(fn: Any, *args: Any) -> None:
        """Run a cleanup step without masking the exception already propagating."""
        try:
            fn(*args)
        except Exception:  # noqa: BLE001
            log.warning("Transaction cleanup step %s failed", getattr(fn, "__name__", fn), exc_info=True)


class TrackerDatabase:
    """Database handle for studies, catalog templates, deliverables, specs, and audit log."""

    def __init__(
        self,
        path: str | Path = ":memory:",
        *,
        backend: str | StorageBackend | None = None,
        migrations: MigrationRegistry | None = None,
        **backend_options: Any,
    ) -> None:
        """Open (and migrate) a tracker database.

        Args:
            path: SQLite file path / ``":memory:"``, or a PostgreSQL DSN/URI.
            backend: ``"sqlite"``, ``"postgres"``, ``"auto"``/``None`` (infer from ``path``),
                or a ready-made :class:`StorageBackend` instance.
            migrations: Migration registry to apply (default: ``DEFAULT_MIGRATIONS``).
            **backend_options: Backend-specific options, e.g. ``schema="tracker"`` for postgres.
        """
        if isinstance(backend, StorageBackend):
            if backend_options:
                raise TypeError("backend_options cannot be combined with a StorageBackend instance.")
            self.backend = backend
        else:
            self.backend = create_backend(path, backend, **backend_options)
        self.path_str: str = getattr(self.backend, "path_str", "")
        self.is_memory = bool(getattr(self.backend, "is_memory", False))
        self.path: Path | None = getattr(self.backend, "path", None)
        self.lock = threading.RLock()
        self._tx_depth = 0
        self._listeners: list[Any] = []
        self._pending_events: list[dict[str, Any]] = []
        self.migrations = migrations if migrations is not None else DEFAULT_MIGRATIONS
        try:
            self.applied_migrations = self.migrations.apply(self)
        except BaseException:
            self.backend.close()
            raise

    # ---- backend info ----------------------------------------------------------------------------
    @property
    def dialect(self) -> str:
        """SQL dialect of the active backend (``"sqlite"`` or ``"postgres"``)."""
        return self.backend.dialect

    @property
    def conn(self) -> Any:
        """Underlying driver connection (backwards-compatible escape hatch)."""
        return self.backend.raw_connection

    def describe(self) -> str:
        """Credential-free description of the storage target (safe to log/print)."""
        return self.backend.describe()

    def __enter__(self) -> TrackerDatabase:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> bool:
        self.close()
        return False

    # ---- statements ------------------------------------------------------------------------------
    def tx(self) -> _Transaction:
        return _Transaction(self)

    def query(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> list[Any]:
        with self.lock:
            return self.backend.query(sql, params)

    def query_one(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> Any | None:
        with self.lock:
            return self.backend.query_one(sql, params)

    def execute(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> ExecResult:
        with self.lock:
            return self.backend.execute(sql, params)

    def executemany(self, sql: str, seq_of_params: Any) -> None:
        """Execute one statement for many parameter rows (batched/pipelined where supported)."""
        with self.lock:
            self.backend.executemany(sql, seq_of_params)

    @property
    def in_transaction(self) -> bool:
        """True while inside ``with db.tx():`` on this handle."""
        return self._tx_depth > 0

    # ---- committed-change events (integration hook) ---------------------------------------------
    def subscribe(self, listener: Any) -> Any:
        """Call ``listener(event: dict)`` for every audit event *after* its transaction commits.

        Events of rolled-back work (including dry-run imports and failed savepoints) never fire.
        Listener exceptions are logged and never break the tracker. Returns an unsubscribe function.
        """
        self._listeners.append(listener)

        def unsubscribe() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return unsubscribe

    def _emit(self, events: list[dict[str, Any]]) -> None:
        for event in events:
            for listener in list(self._listeners):
                try:
                    listener(dict(event))
                except Exception:  # noqa: BLE001
                    log.warning("Tracker event listener %r failed", listener, exc_info=True)

    def insert(self, sql: str, params: tuple[Any, ...] | list[Any] = (), *, id_column: str = "id") -> int:
        """Execute a single-row INSERT and return the generated surrogate key (portable ``lastrowid``)."""
        with self.lock:
            return self.backend.insert_returning_id(sql, params, id_column=id_column)

    def meta(self, key: str, default: Any = None) -> Any:
        row = self.query_one("SELECT value FROM meta WHERE key = ?", (key,))
        if row is None:
            return default
        return json.loads(row["value"])

    def set_meta(self, key: str, value: Any) -> None:
        self.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, json.dumps(value)),
        )

    def revision(self) -> int:
        return int(self.meta("revision", 0))

    def bump_revision(self) -> int:
        with self.tx():  # atomic read-modify-write on every backend, even when called standalone
            next_rev = self.revision() + 1
            self.set_meta("revision", next_rev)
            return next_rev

    def record_audit(
        self,
        *,
        actor: str,
        entity_type: str,
        entity_id: int | str,
        action: str,
        field_name: str = "",
        old_value: Any = None,
        new_value: Any = None,
        detail: str = "",
        timestamp: str | None = None,
    ) -> int:
        ts = timestamp or utc_now()
        event_id = self.insert(
            "INSERT INTO audit_log(timestamp, actor, entity_type, entity_id, action, field_name, old_value, new_value, detail) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                ts,
                actor or "system",
                entity_type,
                str(entity_id),
                action,
                field_name,
                None if old_value is None else json.dumps(old_value, ensure_ascii=False),
                None if new_value is None else json.dumps(new_value, ensure_ascii=False),
                detail[:2000],
            ),
        )
        if self._listeners:
            event = {"id": event_id, "timestamp": ts, "actor": actor or "system", "entity_type": entity_type,
                     "entity_id": str(entity_id), "action": action, "field_name": field_name,
                     "old_value": old_value, "new_value": new_value, "detail": detail[:2000]}
            if self._tx_depth > 0:
                self._pending_events.append(event)
            else:
                self._emit([event])
        return event_id

    def list_audit(
        self,
        *,
        entity_type: str | None = None,
        entity_id: int | str | None = None,
        action: str | None = None,
        limit: int = 200,
    ) -> list[AuditEvent]:
        sql = "SELECT * FROM audit_log WHERE 1 = 1"
        params: list[Any] = []
        if entity_type:
            sql += " AND entity_type = ?"
            params.append(entity_type)
        if entity_id is not None:
            sql += " AND entity_id = ?"
            params.append(str(entity_id))
        if action:
            sql += " AND action = ?"
            params.append(action)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(max(1, min(int(limit), 5000)))
        rows = self.query(sql, params)
        events: list[AuditEvent] = []
        for row in rows:
            events.append(
                AuditEvent(
                    id=row["id"],
                    timestamp=row["timestamp"],
                    actor=row["actor"],
                    entity_type=row["entity_type"],
                    entity_id=row["entity_id"],
                    action=row["action"],
                    field_name=row["field_name"],
                    old_value=json.loads(row["old_value"]) if row["old_value"] is not None else None,
                    new_value=json.loads(row["new_value"]) if row["new_value"] is not None else None,
                    detail=row["detail"],
                )
            )
        return events

    def table_counts(self) -> dict[str, int]:
        tables = (
            "studies",
            "study_arms",
            "milestones",
            "catalog_templates",
            "deliverables",
            "deliverable_specs",
            "protocol_versions",
            "deliverable_flags",
            "audit_log",
        )
        return {
            name: int(self.query_one(f"SELECT COUNT(*) AS n FROM {name}")["n"])
            for name in tables
        }

    def close(self) -> None:
        with self.lock:
            self.backend.close()
