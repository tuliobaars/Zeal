# SPDX-License-Identifier: MIT
"""Pluggable storage backends for the Zeal Protocol Tracker.

Built-in backends:

* ``sqlite`` (default) – stdlib ``sqlite3``; target is a file path or ``:memory:``.
* ``postgres`` – PostgreSQL 16+ via optional ``psycopg`` 3; target is a
  ``postgresql://`` URI or libpq ``key=value`` DSN.

Third-party backends can be added with :func:`register_backend`.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from ..models import StorageBackendError
from .base import ExecResult, StorageBackend
from .migrations import DEFAULT_MIGRATIONS, Migration, MigrationRegistry
from .postgres_backend import PostgresBackend, is_postgres_dsn, redact_dsn, translate_sql
from .sqlite_backend import SQLiteBackend

BackendFactory = Callable[..., StorageBackend]

_BACKENDS: dict[str, BackendFactory] = {
    "sqlite": SQLiteBackend,
    "postgres": PostgresBackend,
}
_ALIASES: dict[str, str] = {
    "sqlite3": "sqlite",
    "postgresql": "postgres",
    "pg": "postgres",
    "pg16": "postgres",
}


def register_backend(name: str, factory: BackendFactory, *, aliases: tuple[str, ...] = ()) -> None:
    """Register a storage backend factory ``factory(target, **options) -> StorageBackend``."""
    key = name.strip().lower()
    _BACKENDS[key] = factory
    for alias in aliases:
        _ALIASES[alias.strip().lower()] = key


def available_backends() -> list[str]:
    return sorted(_BACKENDS)


def resolve_backend_name(target: str | Path, backend: str | None = None) -> str:
    """Pick a backend name: explicit ``backend`` wins, otherwise infer from ``target``."""
    if backend is None or str(backend).strip().lower() in ("", "auto"):
        return "postgres" if is_postgres_dsn(str(target)) else "sqlite"
    key = str(backend).strip().lower()
    key = _ALIASES.get(key, key)
    if key not in _BACKENDS:
        raise StorageBackendError(
            f"Unknown storage backend '{backend}'. Available: {', '.join(available_backends())}."
        )
    return key


def create_backend(target: str | Path, backend: str | None = None, **options: Any) -> StorageBackend:
    """Instantiate the storage backend for ``target``."""
    name = resolve_backend_name(target, backend)
    if name == "sqlite" and is_postgres_dsn(str(target)):
        raise StorageBackendError("A postgresql:// URI cannot be opened with the sqlite backend.")
    if name == "sqlite" and options:
        raise StorageBackendError(f"Unsupported option(s) for sqlite backend: {', '.join(sorted(options))}.")
    return _BACKENDS[name](str(target), **options)


__all__ = [
    "DEFAULT_MIGRATIONS",
    "ExecResult",
    "Migration",
    "MigrationRegistry",
    "PostgresBackend",
    "SQLiteBackend",
    "StorageBackend",
    "available_backends",
    "create_backend",
    "is_postgres_dsn",
    "redact_dsn",
    "register_backend",
    "resolve_backend_name",
    "translate_sql",
]
