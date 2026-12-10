# SPDX-License-Identifier: MIT
"""Offline PostgreSQL 16 adapter & schema-parity tests (no server, no psycopg install required).

A scripted fake ``psycopg`` module records every statement the adapter sends, so
connection setup, transaction/savepoint sequencing, parameter translation and
row handling are verified in any CI. The PG16 DDL is checked statically against
the live SQLite schema. Live-server behaviour is covered in test_storage_backends.py.
"""
from __future__ import annotations

import enum
from pathlib import Path
import re
import subprocess
import sys
import types
from typing import Any

import pytest

from protocol_tracker.db import TrackerDatabase
from protocol_tracker.models import StorageBackendError
from protocol_tracker.storage.migrations import DEFAULT_MIGRATIONS, POSTGRES_SCHEMA_V1, SCHEMA_DDL, SQLITE_SCHEMA_V1

PG_DDL = "\n".join(SCHEMA_DDL["postgres"])
SQLITE_DDL = "\n".join(SCHEMA_DDL["sqlite"])
ALL_VERSIONS = [m.version for m in DEFAULT_MIGRATIONS.migrations]
from protocol_tracker.storage.postgres_backend import PgRow, PostgresBackend

PROJECT_ROOT = Path(__file__).resolve().parent.parent


# ---- fake psycopg driver ----------------------------------------------------------------------------

class _TxStatus(enum.Enum):
    IDLE = 0
    INTRANS = 2


class _FakeError(Exception):
    pass


class _Col:
    def __init__(self, name: str) -> None:
        self.name = name


class _Composed(str):
    pass


class _SQL:
    def __init__(self, template: str) -> None:
        self.template = template

    def format(self, *args: Any) -> _Composed:
        return _Composed(self.template.format(*(str(a) for a in args)))


class _Identifier:
    def __init__(self, name: str) -> None:
        self.name = name

    def __str__(self) -> str:
        return '"' + self.name.replace('"', '""') + '"'


class FakeServer:
    """Minimal server state: enough to open a TrackerDatabase and run the v1 migration."""

    def __init__(self, *, server_version: int = 160004, encoding: bytes = b"UTF8", fail_connect: bool = False) -> None:
        self.server_version = server_version
        self.encoding = encoding
        self.fail_connect = fail_connect
        self.statements: list[tuple[str, tuple[Any, ...] | None]] = []
        self.connect_kwargs: dict[str, Any] = {}
        self.namespaces = {"public"}
        self.schema = "public"
        self.meta: dict[str, str] = {}
        self.next_id = 41
        self.closed = False
        self.tx = _TxStatus.IDLE

    def module(self) -> types.ModuleType:
        mod = types.ModuleType("psycopg")
        mod.Error = _FakeError  # type: ignore[attr-defined]
        mod.sql = types.SimpleNamespace(SQL=_SQL, Identifier=_Identifier)  # type: ignore[attr-defined]
        mod.pq = types.SimpleNamespace(TransactionStatus=_TxStatus)  # type: ignore[attr-defined]
        server = self

        def connect(dsn: str, **kwargs: Any) -> _FakeConn:
            if server.fail_connect:
                raise _FakeError('connection to server at "db" failed: password authentication failed for user "alice"')
            server.connect_kwargs = {"dsn": dsn, **kwargs}
            return _FakeConn(server, kwargs["row_factory"])

        mod.connect = connect  # type: ignore[attr-defined]
        return mod

    def sql_log(self) -> list[str]:
        return [" ".join(s.split()) for s, _ in self.statements]

    def respond(self, sql: str, params: tuple[Any, ...] | None) -> tuple[list[str], list[tuple[Any, ...]]] | None:
        s = " ".join(sql.split())
        if s.startswith("BEGIN"):
            self.tx = _TxStatus.INTRANS
            if "pg_advisory_xact_lock" in s:
                return ["pg_advisory_xact_lock"], [("",)]
            return None
        if s in ("COMMIT", "ROLLBACK"):
            self.tx = _TxStatus.IDLE
            return None
        if s.startswith("SELECT 1 FROM pg_namespace"):
            return ["?column?"], ([(1,)] if params and params[0] in self.namespaces else [])
        if s.startswith("CREATE SCHEMA IF NOT EXISTS"):
            self.namespaces.add(s.split()[-1].strip('"'))
            return None
        if s.startswith("SET search_path TO"):
            self.schema = s.split()[-1].strip('"')
            return None
        if s.startswith("SELECT current_database()"):
            return ["db", "sc"], [("trackerdb", self.schema)]
        if s.startswith("SELECT value FROM meta WHERE key = %s"):
            assert params is not None
            return ["value"], ([(self.meta[params[0]],)] if params[0] in self.meta else [])
        if s.startswith("INSERT INTO meta(key, value)"):
            assert params is not None
            self.meta[params[0]] = params[1]
            return None
        if s.endswith("RETURNING id"):
            self.next_id += 1
            return ["id"], [(self.next_id,)]
        if s.startswith("SELECT pg_advisory_xact_lock"):
            return ["pg_advisory_xact_lock"], [("",)]
        return None


class _FakeCursor:
    def __init__(self, server: FakeServer, row_factory: Any) -> None:
        self._server = server
        self._row_factory = row_factory
        self.description: list[_Col] | None = None
        self.rowcount = -1
        self._rows: list[Any] = []

    def execute(self, query: Any, params: Any = None) -> _FakeCursor:
        sql = str(query)
        frozen = tuple(params) if params is not None else None
        self._server.statements.append((sql, frozen))
        result = self._server.respond(sql, frozen)
        if result is None:
            self.description, self._rows, self.rowcount = None, [], 1
        else:
            cols, rows = result
            self.description = [_Col(c) for c in cols]
            maker = self._row_factory(self)
            self._rows = [maker(r) for r in rows]
            self.rowcount = len(rows)
        return self

    def executemany(self, query: Any, seq: list[Any]) -> None:
        self._server.statements.append((str(query), ("<many>", *[tuple(p) for p in seq])))

    def fetchone(self) -> Any:
        return self._rows.pop(0) if self._rows else None

    def fetchall(self) -> list[Any]:
        rows, self._rows = self._rows, []
        return rows

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *exc: Any) -> None:
        return None


class _FakeConn:
    def __init__(self, server: FakeServer, row_factory: Any) -> None:
        self._server = server
        self._row_factory = row_factory
        self.info = types.SimpleNamespace(
            server_version=server.server_version,
            parameter_status=lambda name: server.encoding if name == "server_encoding" else None,
        )

    def execute(self, query: Any, params: Any = None) -> _FakeCursor:
        self.info.transaction_status = self._server.tx
        cur = _FakeCursor(self._server, self._row_factory).execute(query, params)
        self.info.transaction_status = self._server.tx
        return cur

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self._server, self._row_factory)

    def close(self) -> None:
        self._server.closed = True


@pytest.fixture
def fake_pg(monkeypatch: pytest.MonkeyPatch) -> FakeServer:
    server = FakeServer()
    monkeypatch.setitem(sys.modules, "psycopg", server.module())
    return server


def _install(monkeypatch: pytest.MonkeyPatch, **kwargs: Any) -> FakeServer:
    server = FakeServer(**kwargs)
    monkeypatch.setitem(sys.modules, "psycopg", server.module())
    return server


DSN = "postgresql://alice:TopSecret@db.example:5432/tracker"


# ---- connection setup & server checks ---------------------------------------------------------------

class TestConnectionSetup:
    def test_connect_options_encoding_and_schema(self, fake_pg: FakeServer) -> None:
        backend = PostgresBackend(DSN, schema="acme")
        kw = fake_pg.connect_kwargs
        assert kw["dsn"] == DSN and kw["autocommit"] is True
        assert kw["application_name"] == "protocol_tracker" and kw["connect_timeout"] == 10
        log = fake_pg.sql_log()
        assert "SET client_encoding TO 'UTF8'" in log
        assert 'CREATE SCHEMA IF NOT EXISTS "acme"' in log
        assert log.index('CREATE SCHEMA IF NOT EXISTS "acme"') < log.index('SET search_path TO "acme"')
        assert backend.schema == "acme" and backend.database == "trackerdb"
        assert backend.describe() == "postgresql://alice@db.example:5432/tracker (schema=acme)"

    def test_concurrent_schema_creation_race_is_tolerated(self, fake_pg: FakeServer) -> None:
        real = fake_pg.respond

        def racing(sql: str, params: Any) -> Any:
            if sql.startswith("CREATE SCHEMA"):
                fake_pg.namespaces.add("acme")  # another process created it first ...
                raise _FakeError('duplicate key value violates unique constraint "pg_namespace_nspname_index"')
            return real(sql, params)

        fake_pg.respond = racing  # type: ignore[method-assign]
        backend = PostgresBackend(DSN, schema="acme")  # ... which is success for us
        assert backend.schema == "acme"

    def test_schema_creation_failure_is_reported(self, fake_pg: FakeServer) -> None:
        real = fake_pg.respond

        def denied(sql: str, params: Any) -> Any:
            if sql.startswith("CREATE SCHEMA"):
                raise _FakeError("permission denied for database trackerdb")
            return real(sql, params)

        fake_pg.respond = denied  # type: ignore[method-assign]
        with pytest.raises(StorageBackendError, match="Cannot create PostgreSQL schema 'acme': permission denied"):
            PostgresBackend(DSN, schema="acme")
        assert fake_pg.closed

    def test_existing_schema_is_not_recreated(self, fake_pg: FakeServer) -> None:
        fake_pg.namespaces.add("acme")
        PostgresBackend(DSN, schema="acme")
        assert not any(s.startswith("CREATE SCHEMA") for s in fake_pg.sql_log())

    def test_old_server_rejected_and_connection_closed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        server = _install(monkeypatch, server_version=150007)
        with pytest.raises(StorageBackendError, match=r"15\.7 is not supported.*PostgreSQL 16"):
            PostgresBackend(DSN)
        assert server.closed

    def test_non_utf8_database_rejected_and_connection_closed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        server = _install(monkeypatch, encoding=b"SQL_ASCII")
        with pytest.raises(StorageBackendError, match="encoding is SQL_ASCII; the tracker requires UTF8"):
            PostgresBackend(DSN)
        assert server.closed

    def test_connect_failure_is_wrapped_and_redacted(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _install(monkeypatch, fail_connect=True)
        with pytest.raises(StorageBackendError) as info:
            PostgresBackend(DSN)
        assert "Could not connect to PostgreSQL at postgresql://alice@db.example:5432/tracker" in str(info.value)
        assert "TopSecret" not in str(info.value)

    @pytest.mark.parametrize("schema", ["bad;name", "1abc", "a" * 64, 'x"y'])
    def test_invalid_schema_names(self, fake_pg: FakeServer, schema: str) -> None:
        with pytest.raises(StorageBackendError, match="Invalid PostgreSQL schema name"):
            PostgresBackend(DSN, schema=schema)
        assert fake_pg.closed


# ---- facade + transactions over the fake driver -----------------------------------------------------

class TestTransactionsAndStatements:
    def test_open_runs_all_migrations_in_one_locked_transaction(self, fake_pg: FakeServer) -> None:
        db = TrackerDatabase(DSN, schema="acme")
        assert db.dialect == "postgres" and db.applied_migrations == ALL_VERSIONS
        log = fake_pg.sql_log()
        begin = next(i for i, s in enumerate(log) if s.startswith("BEGIN"))
        assert log[begin].startswith("BEGIN ISOLATION LEVEL READ COMMITTED; SELECT pg_advisory_xact_lock(")
        raw = [sql for sql, _ in fake_pg.statements]
        ddl = [raw.index(script) for script in SCHEMA_DDL["postgres"]]  # native DDL sent verbatim
        assert begin < ddl[0] < ddl[-1] < log.index("COMMIT")  # in migration order, inside one transaction
        assert all(fake_pg.statements[i][1] is None for i in ddl)  # no params -> simple protocol, multi-statement
        assert fake_pg.meta == {"schema_version": str(ALL_VERSIONS[-1]), "revision": "0"}

    def test_nested_savepoints_commit_and_rollback_sequence(self, fake_pg: FakeServer) -> None:
        db = TrackerDatabase(DSN)
        fake_pg.statements.clear()
        with db.tx():
            db.execute("UPDATE studies SET title = ? WHERE id = ?", ("t", 1))
            with pytest.raises(ValueError):
                with db.tx():
                    db.execute("DELETE FROM studies WHERE id = ?", (2,))
                    raise ValueError("inner")
        log = fake_pg.sql_log()
        assert log[0].startswith("BEGIN")
        assert log[1:] == [
            "UPDATE studies SET title = %s WHERE id = %s",
            "SAVEPOINT sp_1",
            "DELETE FROM studies WHERE id = %s",
            "ROLLBACK TO SAVEPOINT sp_1",
            "RELEASE SAVEPOINT sp_1",
            "COMMIT",
        ]
        fake_pg.statements.clear()
        with pytest.raises(RuntimeError):
            with db.tx():
                raise RuntimeError("outer")
        assert fake_pg.sql_log()[-1] == "ROLLBACK"

    def test_serialize_writes_false_uses_plain_begin(self, fake_pg: FakeServer) -> None:
        db = TrackerDatabase(DSN, serialize_writes=False)
        fake_pg.statements.clear()
        with db.tx():
            pass
        assert fake_pg.sql_log() == ["BEGIN ISOLATION LEVEL READ COMMITTED", "COMMIT"]

    def test_insert_returning_id_translation_and_param_adaptation(self, fake_pg: FakeServer) -> None:
        db = TrackerDatabase(DSN)
        new_id = db.insert(
            "INSERT INTO catalog_templates(id, featured, title) VALUES(?, ?, ?);",
            ("X1", True, "50% done"),
        )
        sql, params = fake_pg.statements[-1]
        assert sql == "INSERT INTO catalog_templates(id, featured, title) VALUES(%s, %s, %s) RETURNING id"
        assert params == ("X1", 1, "50% done")
        assert type(params[1]) is int  # True == 1 in Python, so check the type sqlite3 would store
        assert new_id == fake_pg.next_id

    def test_executemany_is_translated_and_batched(self, fake_pg: FakeServer) -> None:
        db = TrackerDatabase(DSN)
        db.executemany("UPDATE t SET a = ? WHERE b = LOWER(?)", [(True, "X"), (False, "Y")])
        sql, params = fake_pg.statements[-1]
        assert sql == 'UPDATE t SET a = %s WHERE b = LOWER(CAST(%s AS TEXT) COLLATE "C")'
        assert params == ("<many>", (1, "X"), (0, "Y"))
        assert [type(p[0]) for p in params[1:]] == [int, int]

    def test_rows_and_non_select_results(self, fake_pg: FakeServer) -> None:
        db = TrackerDatabase(DSN)
        db.set_meta("flag", {"a": 1})
        row = db.query_one("SELECT value FROM meta WHERE key = ?", ("flag",))
        assert isinstance(row, PgRow) and row["value"] == row[0] == '{"a": 1}' and row.keys() == ["value"]
        assert db.meta("flag") == {"a": 1}
        result = db.execute("UPDATE meta SET value = ? WHERE key = ?", ("1", "x"))
        assert result.fetchone() is None and result.fetchall() == [] and result.lastrowid is None

    def test_sqlite_only_sql_never_reaches_the_server(self, fake_pg: FakeServer) -> None:
        db = TrackerDatabase(DSN)
        before = len(fake_pg.statements)
        with pytest.raises(StorageBackendError, match="COLLATE NOCASE"):
            db.query("SELECT * FROM studies WHERE study_code = ? COLLATE NOCASE", ("x",))
        assert len(fake_pg.statements) == before


def test_importing_package_does_not_load_psycopg() -> None:
    """Optional driver loader: SQLite users never import (or need) psycopg."""
    code = (
        "import sys, protocol_tracker, protocol_tracker.cli, protocol_tracker.server;"
        "from protocol_tracker.db import TrackerDatabase; TrackerDatabase(':memory:').close();"
        "print('psycopg' in sys.modules)"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=PROJECT_ROOT, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"


# ---- static PG16 DDL parity -------------------------------------------------------------------------

_CREATE_RE = re.compile(r"CREATE TABLE IF NOT EXISTS (\w+) \((.*?)\n\);", re.S)


def _pg_tables() -> dict[str, list[tuple[str, str]]]:
    tables: dict[str, list[tuple[str, str]]] = {}
    for name, body in _CREATE_RE.findall(PG_DDL):
        cols = []
        for line in body.strip().splitlines():
            line = line.strip().rstrip(",")
            if not line or line.upper().startswith(("UNIQUE", "PRIMARY KEY", "CONSTRAINT", "FOREIGN KEY")):
                continue
            col, rest = line.split(" ", 1)
            cols.append((col, rest))
        tables[name] = cols
    return tables


def _fk_actions(ddl: str) -> set[tuple[str, str, str]]:
    out = set()
    for table, body in _CREATE_RE.findall(ddl):
        for m in re.finditer(r"^\s*(\w+) [^\n]*REFERENCES (\w+)\(id\) (ON DELETE (?:CASCADE|SET NULL))", body, re.M):
            out.add((f"{table}.{m.group(1)}", m.group(2), m.group(3)))
    return out


class TestStaticSchemaParity:
    def test_tables_columns_and_order_match_sqlite(self) -> None:
        pg = _pg_tables()
        with TrackerDatabase(":memory:") as lite:
            assert set(pg) == lite.backend.table_names()
            for table, cols in pg.items():
                assert [c for c, _ in cols] == lite.backend.column_names(table), table

    def test_type_mapping_and_c_collation(self) -> None:
        pg = _pg_tables()
        expected = {"INTEGER": ("BIGINT", "INTEGER"), "REAL": ("DOUBLE PRECISION",), "TEXT": ('TEXT COLLATE "C"',)}
        with TrackerDatabase(":memory:") as lite:
            for table, cols in pg.items():
                declared = {r["name"]: r["type"].upper() for r in lite.query(f'PRAGMA table_info("{table}")')}
                for col, rest in cols:
                    assert rest.startswith(expected[declared[col]]), f"{table}.{col}: {rest}"

    def test_identity_keys_fk_actions_and_nocase_uniqueness(self) -> None:
        pg = _pg_tables()
        for table, cols in pg.items():
            first_col, first_def = cols[0]
            if first_def.startswith("BIGINT"):
                assert first_col == "id" and "GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY" in first_def, table
        assert _fk_actions(PG_DDL) == _fk_actions(SQLITE_DDL) != set()
        assert ("deliverable_flags.to_version_id", "protocol_versions", "ON DELETE SET NULL") in _fk_actions(PG_DDL)
        assert "UNIQUE COLLATE NOCASE" in SQLITE_SCHEMA_V1
        assert "CREATE UNIQUE INDEX IF NOT EXISTS ux_studies_study_code_nocase ON studies (LOWER(study_code));" in POSTGRES_SCHEMA_V1

    def test_every_sqlite_index_exists_in_postgres(self) -> None:
        names = set(re.findall(r"CREATE (?:UNIQUE )?INDEX IF NOT EXISTS (\w+)", SQLITE_DDL))
        pg_names = set(re.findall(r"CREATE (?:UNIQUE )?INDEX IF NOT EXISTS (\w+)", PG_DDL))
        assert names and names <= pg_names
