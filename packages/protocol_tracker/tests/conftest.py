# SPDX-License-Identifier: MIT
"""Shared pytest fixtures for Zeal Protocol & Deliverable Tracker (v1).

Backend selection for the ``db`` / ``seeded_db`` / ``live_server`` fixtures:

* default: in-memory SQLite (the v1 behaviour);
* ``PROTOCOL_TRACKER_TEST_BACKEND=postgres`` plus
  ``PROTOCOL_TRACKER_TEST_PG_DSN=postgresql://user@host/db`` runs the same
  tests against PostgreSQL, each test in its own throwaway schema.

``PROTOCOL_TRACKER_TEST_PG_DSN`` alone enables the PostgreSQL-specific tests
in ``test_storage_backends.py`` without switching the shared fixtures.
"""
from __future__ import annotations

from contextlib import contextmanager
import datetime as dt
import os
from pathlib import Path
import threading
from typing import Callable, Iterator
import uuid

import pytest

from protocol_tracker import catalog, seed, server
from protocol_tracker.db import TrackerDatabase

PG_DSN = os.environ.get("PROTOCOL_TRACKER_TEST_PG_DSN", "").strip()
TEST_BACKEND = os.environ.get("PROTOCOL_TRACKER_TEST_BACKEND", "sqlite").strip().lower() or "sqlite"


def _drop_pg_schema(schema: str) -> None:
    import psycopg

    with psycopg.connect(PG_DSN, autocommit=True) as conn:
        conn.execute(psycopg.sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(psycopg.sql.Identifier(schema)))


@contextmanager
def pg_schema_scope() -> Iterator[str]:
    """Yield a unique PostgreSQL schema name and drop the schema afterwards."""
    schema = f"pt_test_{uuid.uuid4().hex[:12]}"
    try:
        yield schema
    finally:
        _drop_pg_schema(schema)


@contextmanager
def _fixture_database() -> Iterator[TrackerDatabase]:
    if TEST_BACKEND in ("postgres", "postgresql", "pg"):
        if not PG_DSN:
            pytest.fail("PROTOCOL_TRACKER_TEST_BACKEND=postgres requires PROTOCOL_TRACKER_TEST_PG_DSN.")
        with pg_schema_scope() as schema:
            database = TrackerDatabase(PG_DSN, backend="postgres", schema=schema)
            try:
                yield database
            finally:
                database.close()
        return
    database = TrackerDatabase(":memory:")
    try:
        yield database
    finally:
        database.close()


@pytest.fixture
def db() -> Iterator[TrackerDatabase]:
    """Fresh database (in-memory SQLite by default) with catalog synced."""
    with _fixture_database() as database:
        catalog.sync_bundled_catalog(database)
        yield database


@pytest.fixture
def seeded_db() -> Iterator[TrackerDatabase]:
    """Database (in-memory SQLite by default) deterministically seeded with studies & deliverables."""
    with _fixture_database() as database:
        seed.seed_database(database, seed=20250101, base_date=dt.date(2026, 6, 15))
        yield database


@pytest.fixture
def pg_dsn() -> str:
    """PostgreSQL DSN for backend-specific tests; skips when not configured."""
    if not PG_DSN:
        pytest.skip("Set PROTOCOL_TRACKER_TEST_PG_DSN to run PostgreSQL integration tests.")
    pytest.importorskip("psycopg")
    return PG_DSN


@pytest.fixture
def pg_schema(pg_dsn: str) -> Iterator[str]:
    """Unique throwaway PostgreSQL schema name (dropped after the test)."""
    with pg_schema_scope() as schema:
        yield schema


@pytest.fixture
def pg_db_factory(pg_dsn: str, pg_schema: str) -> Iterator[Callable[..., TrackerDatabase]]:
    """Open additional TrackerDatabase handles on the same throwaway schema (all closed afterwards)."""
    opened: list[TrackerDatabase] = []

    def factory(**kwargs: object) -> TrackerDatabase:
        database = TrackerDatabase(pg_dsn, backend="postgres", schema=pg_schema, **kwargs)
        opened.append(database)
        return database

    try:
        yield factory
    finally:
        for database in opened:
            try:
                database.close()
            except Exception:  # noqa: BLE001
                pass


@pytest.fixture
def file_db(tmp_path: Path) -> Iterator[Path]:
    """On-disk SQLite database path pre-seeded for persistence and CLI tests."""
    db_path = tmp_path / "protocol_tracker.db"
    with TrackerDatabase(db_path) as database:
        seed.seed_database(database, seed=20250101, base_date=dt.date(2026, 6, 15))
    yield db_path


@pytest.fixture
def live_server(seeded_db: TrackerDatabase) -> Iterator[tuple[str, TrackerDatabase]]:
    """Start a local offline ThreadingHTTPServer bound to an ephemeral loopback port."""
    httpd = server.create_server(seeded_db, host="127.0.0.1", port=0)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}", seeded_db
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2.0)


@pytest.fixture
def fast_passwords(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test-only: cheap PBKDF2 so suites that create many users stay fast (production uses 600k)."""
    from protocol_tracker import auth

    monkeypatch.setattr(auth, "PBKDF2_ITERATIONS", 1_000)
