# SPDX-License-Identifier: MIT
"""Storage backend contract for the Zeal Protocol Tracker.

Every backend speaks the *portable SQL dialect* used throughout the domain
modules (``studies.py``, ``deliverables.py``, ``specs.py``, ``catalog.py``):

* ``?`` positional placeholders (never named/numbered styles),
* case-insensitive matching written as ``LOWER(col) = LOWER(?)``
  (not ``COLLATE NOCASE``), with ASCII-only case folding on every backend,
* new surrogate keys obtained via :meth:`StorageBackend.insert_returning_id`
  (never ``cursor.lastrowid``),
* ``INSERT ... ON CONFLICT(col) DO UPDATE SET col = excluded.col`` upserts,
* INTEGER 0/1 flags and ISO-8601 TEXT dates/timestamps.

Backends translate that dialect to their native SQL. Transaction control is
exposed as primitive operations (begin/commit/rollback/savepoints) so the
reentrant :class:`~protocol_tracker.db.TrackerDatabase` transaction manager
works identically on every backend.

Semantic note for backend authors and callers: in PostgreSQL a failed
statement aborts the *enclosing* transaction (SQLite only undoes the failed
statement). Never catch a database error inside ``with db.tx():`` and keep
issuing statements; wrap the risky part in a nested ``db.tx()`` instead,
which maps to a savepoint and is rolled back cleanly on both backends.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Iterable, Protocol, Sequence


Params = Sequence[Any]


class ExecResult(Protocol):
    """Minimal cursor-like result returned by :meth:`StorageBackend.execute`."""

    rowcount: int
    lastrowid: int | None

    def fetchone(self) -> Any: ...

    def fetchall(self) -> list[Any]: ...


class StorageBackend(ABC):
    """Abstract storage engine. One instance owns one DB-API connection.

    Backends are *not* internally locked; :class:`TrackerDatabase` serializes
    access with its reentrant lock.
    """

    #: Registry name, e.g. ``"sqlite"`` or ``"postgres"``.
    name: str = ""
    #: SQL dialect key used to select migration scripts.
    dialect: str = ""

    # ---- lifecycle -------------------------------------------------------------------------------
    @abstractmethod
    def close(self) -> None:
        """Close the underlying connection."""

    @property
    @abstractmethod
    def raw_connection(self) -> Any:
        """The underlying driver connection (escape hatch; avoid in domain code)."""

    @abstractmethod
    def describe(self) -> str:
        """Human-readable, credential-free description of the storage target."""

    # ---- statements ------------------------------------------------------------------------------
    @abstractmethod
    def execute(self, sql: str, params: Params = ()) -> ExecResult:
        """Execute one portable-dialect statement and return a cursor-like result."""

    def query(self, sql: str, params: Params = ()) -> list[Any]:
        return self.execute(sql, params).fetchall()

    def query_one(self, sql: str, params: Params = ()) -> Any | None:
        return self.execute(sql, params).fetchone()

    def executemany(self, sql: str, seq_of_params: Iterable[Params]) -> None:
        """Execute one statement for many parameter rows (backends may batch/pipeline)."""
        for params in seq_of_params:
            self.execute(sql, params)

    @abstractmethod
    def insert_returning_id(self, sql: str, params: Params = (), *, id_column: str = "id") -> int:
        """Execute a single-row INSERT and return the generated surrogate key."""

    @abstractmethod
    def executescript(self, script: str) -> None:
        """Execute a multi-statement *native-dialect* script (DDL), honouring any open transaction."""

    # ---- transaction primitives ------------------------------------------------------------------
    @abstractmethod
    def begin(self) -> None:
        """Start a write transaction (writers are serialized, like SQLite ``BEGIN IMMEDIATE``)."""

    @abstractmethod
    def commit(self) -> None: ...

    @abstractmethod
    def rollback(self) -> None: ...

    def lock_for_migration(self) -> None:
        """Inside an open transaction, block concurrent schema migrations.

        Default: no-op, for backends whose ``begin`` already serializes writers (SQLite ``BEGIN IMMEDIATE``).
        """
        return None

    def savepoint(self, name: str) -> None:
        self.execute(f"SAVEPOINT {name}")

    def release_savepoint(self, name: str) -> None:
        self.execute(f"RELEASE SAVEPOINT {name}")

    def rollback_to_savepoint(self, name: str) -> None:
        self.execute(f"ROLLBACK TO SAVEPOINT {name}")

    # ---- introspection ---------------------------------------------------------------------------
    @abstractmethod
    def table_names(self) -> set[str]:
        """Names of user tables visible to this connection."""

    @abstractmethod
    def column_names(self, table: str) -> list[str]:
        """Column names of ``table`` in declaration order."""


def split_sql_script(script: str) -> Iterable[str]:
    """Split a DDL script into statements on ``;`` outside quotes and comments."""
    buf: list[str] = []
    i, n = 0, len(script)
    while i < n:
        ch = script[i]
        if ch in ("'", '"'):
            end = i + 1
            while end < n:
                if script[end] == ch:
                    if end + 1 < n and script[end + 1] == ch:
                        end += 2
                        continue
                    break
                end += 1
            buf.append(script[i : end + 1])
            i = end + 1
            continue
        if script.startswith("--", i):
            end = script.find("\n", i)
            end = n if end == -1 else end
            i = end
            continue
        if script.startswith("/*", i):
            end = script.find("*/", i + 2)
            i = n if end == -1 else end + 2
            continue
        if ch == ";":
            stmt = "".join(buf).strip()
            if stmt:
                yield stmt
            buf = []
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        yield tail
