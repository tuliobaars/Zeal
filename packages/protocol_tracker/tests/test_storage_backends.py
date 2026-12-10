# SPDX-License-Identifier: MIT
"""Tests for pluggable storage backends, SQL translation, migrations, and transactions.

Backend-agnostic tests always run. PostgreSQL integration tests run when
``PROTOCOL_TRACKER_TEST_PG_DSN`` points at a PostgreSQL 16+ database.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
import re
import sqlite3
import sys
import threading
from typing import Any, Callable

import pytest

from protocol_tracker import catalog, cli, deliverables, exporter, seed, server, studies
from protocol_tracker.db import SCHEMA_SQL, SCHEMA_VERSION, TrackerDatabase
from protocol_tracker.models import ConflictError, StorageBackendError
from protocol_tracker.storage import (
    DEFAULT_MIGRATIONS,
    Migration,
    MigrationRegistry,
    create_backend,
    redact_dsn,
    resolve_backend_name,
    translate_sql,
)
from protocol_tracker.storage.base import split_sql_script
from protocol_tracker.storage.postgres_backend import PgRow, adapt_params
from protocol_tracker.storage.sqlite_backend import SQLiteBackend

V1_TABLES = {
    "meta",
    "studies",
    "study_arms",
    "milestones",
    "catalog_templates",
    "deliverables",
    "deliverable_specs",
    "audit_log",
}
ALL_TABLES = V1_TABLES | {"protocol_versions", "deliverable_flags", "users", "auth_sessions", "qc_signoffs",
                          "qc_checklist_items", "qc_findings"}
LATEST = DEFAULT_MIGRATIONS.latest_version
ALL_VERSIONS = [m.version for m in DEFAULT_MIGRATIONS.migrations]
NEXT = LATEST + 1  # version number for test-only custom migrations


# ---- SQL translation --------------------------------------------------------------------------------

class TestPostgresSqlTranslation:
    def test_placeholders_and_percent_escaping(self) -> None:
        assert translate_sql("SELECT * FROM t WHERE a = ? AND b = ?") == "SELECT * FROM t WHERE a = %s AND b = %s"
        assert translate_sql("SELECT a % 2 FROM t WHERE b = ?") == "SELECT a %% 2 FROM t WHERE b = %s"

    def test_literals_identifiers_and_comments_are_not_rewritten(self) -> None:
        sql = "SELECT '?', 'it''s 100%', \"we?ird\" FROM t -- trailing ?\nWHERE x = ? /* ? */"
        out = translate_sql(sql)
        assert out == "SELECT '?', 'it''s 100%%', \"we?ird\" FROM t -- trailing ?\nWHERE x = %s /* ? */"

    def test_case_functions_on_parameters_are_pinned_to_c_collation(self) -> None:
        out = translate_sql("SELECT id FROM s WHERE LOWER(code) = lower( ? ) AND UPPER(id) = UPPER(?)")
        assert out == (
            'SELECT id FROM s WHERE LOWER(code) = lower(CAST(%s AS TEXT) COLLATE "C") '
            'AND UPPER(id) = UPPER(CAST(%s AS TEXT) COLLATE "C")'
        )

    def test_postgres_casts_are_allowed(self) -> None:
        assert translate_sql("SELECT ?::text") == "SELECT %s::text"

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT id FROM studies WHERE study_code = ? COLLATE NOCASE",
            "PRAGMA foreign_keys=ON",
            "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
            "INSERT OR IGNORE INTO meta(key, value) VALUES(?, ?)",
            "BEGIN IMMEDIATE",
            "SELECT * FROM t WHERE id = ?1",
            "SELECT * FROM t WHERE id = :id",
        ],
    )
    def test_sqlite_only_constructs_are_rejected_clearly(self, sql: str) -> None:
        with pytest.raises(StorageBackendError, match="Unsupported SQL for PostgreSQL"):
            translate_sql(sql)

    def test_unterminated_literal_is_rejected(self) -> None:
        with pytest.raises(StorageBackendError, match="Unterminated"):
            translate_sql("SELECT 'oops FROM t")

    def test_adapt_params_stores_bools_like_sqlite(self) -> None:
        assert adapt_params([True, False, 1, "x", None, 1.5]) == (1, 0, 1, "x", None, 1.5)

    def test_split_sql_script_respects_quotes_and_comments(self) -> None:
        script = "CREATE TABLE a (x TEXT DEFAULT ';');\n-- c; d\nCREATE INDEX i ON a(x); /* ; */ "
        assert list(split_sql_script(script)) == [
            "CREATE TABLE a (x TEXT DEFAULT ';')",
            "CREATE INDEX i ON a(x)",
        ]


class _RecordingSQLiteBackend(SQLiteBackend):
    """SQLite backend that records every portable-dialect statement it runs."""

    def __init__(self) -> None:
        super().__init__(":memory:")
        self.statements: set[str] = set()

    def execute(self, sql: str, params: Any = ()) -> Any:
        self.statements.add(sql)
        return super().execute(sql, params)

    def insert_returning_id(self, sql: str, params: Any = (), *, id_column: str = "id") -> int:
        self.statements.add(sql)
        return super().insert_returning_id(sql, params, id_column=id_column)


def test_every_domain_statement_is_portable_to_postgres(tmp_path: Path) -> None:
    """Portability lint: run the full v1 workflow on SQLite and translate every statement issued."""
    backend = _RecordingSQLiteBackend()
    with TrackerDatabase(backend=backend) as db:
        seed.seed_database(db, seed=7, base_date=dt.date(2026, 6, 15))
        st = studies.get_study(db, "acme-onc-301")
        studies.update_study(db, st.id, title="Renamed", target_enrollment=321)
        ms = studies.add_milestone(db, st.id, code="X-1", name="Extra", target_date="2026-09-01")
        studies.update_milestone(db, ms.id, status="At risk")
        catalog.register_template(db, template_id="CUST01", title="Custom", datasets=["ADSL"])
        d = deliverables.create_from_template(db, st.id, "AET02", milestone="x-1")
        deliverables.update_deliverable(db, d.id, owner="prog-01@example.com", due_date="2026-08-01")
        deliverables.transition_status(db, d.id, "In progress")
        deliverables.delete_deliverable(db, d.id)
        deliverables.restore_deliverable(db, d.id)
        deliverables.import_csv(db, st.id, "Code,Title,Status\nIMP-1,Imported,In progress\n")
        for sort_by in ("position", "code", "due_date", "owner"):
            deliverables.list_deliverables(db, study_id=st.id, status="in progress", topic="x",
                                           owner="a@b.c", priority="High", risk="Low", sort_by=sort_by)
        studies.list_studies(db, therapeutic_area="Oncology", status="Active")
        catalog.list_templates(db, topic="Adverse Events", output_type="Table", source_catalog="x",
                               featured_only=True, ard_only=True)
        exporter.build_snapshot(db)
        server.dispatch_api(db, "GET", "/api/health", {})
        server.dispatch_api(db, "GET", "/api/audit", {"entity_type": ["deliverable"], "entity_id": ["1"]})
        studies.delete_milestone(db, ms.id)
        studies.delete_study(db, st.id)
    assert len(backend.statements) > 40
    for sql in sorted(backend.statements):
        translated = translate_sql(sql)
        assert "COLLATE NOCASE" not in translated.upper()


# ---- backend selection & helpers --------------------------------------------------------------------

class TestBackendSelection:
    def test_resolve_backend_name(self) -> None:
        assert resolve_backend_name("tracker.db") == "sqlite"
        assert resolve_backend_name(":memory:", "auto") == "sqlite"
        assert resolve_backend_name("postgresql://u@h/db") == "postgres"
        assert resolve_backend_name("postgres://u@h/db") == "postgres"
        assert resolve_backend_name("host=h dbname=d", "postgresql") == "postgres"
        assert resolve_backend_name("x.db", "SQLite3") == "sqlite"
        with pytest.raises(StorageBackendError, match="Unknown storage backend"):
            resolve_backend_name("x.db", "oracle")

    def test_invalid_backend_combinations(self) -> None:
        with pytest.raises(StorageBackendError, match="cannot be opened with the sqlite backend"):
            create_backend("postgresql://u@h/db", "sqlite")
        with pytest.raises(StorageBackendError, match="Unsupported option"):
            create_backend(":memory:", "sqlite", schema="x")

    @pytest.mark.parametrize(
        ("dsn", "expected"),
        [
            ("postgresql://alice:s3cr%40t@db.local:5432/tracker", "postgresql://alice@db.local:5432/tracker"),
            ("postgres://alice@db.local/tracker?sslmode=require", "postgres://alice@db.local/tracker?sslmode=require"),
            ("postgresql://db.local/t?password=s3cret&sslmode=require", "postgresql://db.local/t?password=***&sslmode=require"),
            ("host=db user=alice password=s3cret dbname=t", "host=db user=alice password=*** dbname=t"),
            ("host=db password='s3 cret' dbname=t", "host=db password=*** dbname=t"),
        ],
    )
    def test_redact_dsn(self, dsn: str, expected: str) -> None:
        assert redact_dsn(dsn) == expected

    def test_missing_psycopg_gives_install_hint(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setitem(sys.modules, "psycopg", None)  # makes `import psycopg` raise ImportError
        with pytest.raises(StorageBackendError, match=r"zeal-protocol-tracker\[postgres\]"):
            TrackerDatabase("postgresql://u@127.0.0.1:1/db")

    def test_pg_row_behaves_like_sqlite_row(self) -> None:
        row = PgRow(("id", "Code", "id"), {"id": 0, "Code": 1, "code": 1}, (7, "T-1", 9))
        assert row["id"] == 7 and row[0] == 7 and row[-1] == 9
        assert row["Code"] == "T-1" and row["CODE".lower()] == "T-1" and row["CoDe"] == "T-1"
        assert row.keys() == ["id", "Code", "id"]
        assert list(row) == [7, "T-1", 9] and len(row) == 3
        with pytest.raises(IndexError):
            row["missing"]

    def test_sqlite_facade_attributes_preserved(self, tmp_path: Path) -> None:
        with TrackerDatabase(tmp_path / "a.db") as db:
            assert db.dialect == "sqlite"
            assert db.is_memory is False and db.path == tmp_path / "a.db"
            assert db.describe() == str(tmp_path / "a.db")
            assert isinstance(db.conn, sqlite3.Connection)
            assert db.conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
            assert db.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
            new_id = db.insert("INSERT INTO audit_log(timestamp, entity_type, entity_id, action) VALUES(?, ?, ?, ?)",
                               ("2026-01-01T00:00:00+00:00", "x", "1", "create"))
            assert new_id == 1
        assert SCHEMA_SQL.lstrip().startswith("CREATE TABLE IF NOT EXISTS meta")


# ---- migrations (SQLite) ----------------------------------------------------------------------------

def _custom_registry(step: Any = None, **hooks: list[Any]) -> MigrationRegistry:
    reg = DEFAULT_MIGRATIONS.copy()
    reg.register(
        Migration(
            version=NEXT,
            description="qc signoffs",
            steps={"sqlite": step if step is not None else
                   "CREATE TABLE IF NOT EXISTS qc_signoffs (id INTEGER PRIMARY KEY AUTOINCREMENT, note TEXT);"},
        )
    )
    for fn in hooks.get("before", []):
        reg.add_hook("before", fn)
    for fn in hooks.get("after", []):
        reg.add_hook("after", fn)
    return reg


class TestMigrations:
    def test_fresh_and_reopened_database(self, tmp_path: Path) -> None:
        path = tmp_path / "m.db"
        with TrackerDatabase(path) as db:
            assert db.applied_migrations == ALL_VERSIONS == list(range(1, LATEST + 1))
            assert db.meta("schema_version") == SCHEMA_VERSION == LATEST
            assert db.backend.table_names() == ALL_TABLES
        with TrackerDatabase(path) as db:
            assert db.applied_migrations == []

    def test_existing_v1_engine_database_is_upgraded_in_place(self, tmp_path: Path) -> None:
        path = tmp_path / "legacy_v1.db"
        raw = sqlite3.connect(path)
        raw.executescript(SCHEMA_SQL)
        raw.execute("INSERT INTO meta(key, value) VALUES('schema_version', '1'), ('revision', '7')")
        raw.execute(
            "INSERT INTO studies(study_code, title, created_at, updated_at) VALUES('OLD-001', 'Legacy', 'a', 'b')"
        )
        raw.commit()
        raw.close()
        with TrackerDatabase(path) as db:
            assert db.applied_migrations == ALL_VERSIONS[1:]  # only newer migrations run; v1 data untouched
            assert db.meta("schema_version") == LATEST
            assert db.revision() == 7
            assert studies.get_study(db, "old-001").title == "Legacy"
            assert {"protocol_versions", "deliverable_flags"} <= db.backend.table_names()
        with TrackerDatabase(path) as db:
            assert db.applied_migrations == []

    def test_custom_migration_runs_once_with_hooks(self, tmp_path: Path) -> None:
        path = tmp_path / "hooks.db"
        calls: list[tuple[str, int, Any]] = []

        def before(db: TrackerDatabase, m: Migration) -> None:
            calls.append(("before", m.version, db.meta("schema_version")))

        def after(db: TrackerDatabase, m: Migration) -> None:
            calls.append(("after", m.version, db.meta("schema_version")))

        reg = _custom_registry(before=[before], after=[after])
        with TrackerDatabase(path, migrations=reg) as db:
            assert db.applied_migrations == [*ALL_VERSIONS, NEXT]
            assert "qc_signoffs" in db.backend.table_names()
            assert db.meta("schema_version") == NEXT
        expected: list[tuple[str, int, Any]] = []
        prev: Any = None
        for v in [*ALL_VERSIONS, NEXT]:
            expected += [("before", v, prev), ("after", v, v)]
            prev = v
        assert calls == expected
        with TrackerDatabase(path, migrations=reg) as db:
            assert db.applied_migrations == []
        assert "qc_signoffs" not in {m.description for m in DEFAULT_MIGRATIONS.migrations}
        assert DEFAULT_MIGRATIONS.latest_version == LATEST

    def test_newer_schema_is_refused(self, tmp_path: Path) -> None:
        path = tmp_path / "newer.db"
        TrackerDatabase(path, migrations=_custom_registry()).close()
        with pytest.raises(StorageBackendError, match="newer than this build supports"):
            TrackerDatabase(path)

    def test_failed_migration_rolls_back_atomically(self, tmp_path: Path) -> None:
        path = tmp_path / "fail.db"
        TrackerDatabase(path).close()

        def broken(db: TrackerDatabase) -> None:
            db.backend.executescript("CREATE TABLE half_done (id INTEGER);")
            db.set_meta("half", True)
            raise RuntimeError("boom")

        with pytest.raises(StorageBackendError, match=rf"migration {NEXT} \(qc signoffs\) failed on sqlite: boom"):
            TrackerDatabase(path, migrations=_custom_registry(step=broken))
        with TrackerDatabase(path) as db:
            assert db.meta("schema_version") == LATEST
            assert db.meta("half") is None
            assert "half_done" not in db.backend.table_names()

    def test_missing_dialect_step_is_reported(self) -> None:
        reg = DEFAULT_MIGRATIONS.copy()
        reg.register(Migration(version=NEXT, description="pg only", steps={"postgres": "SELECT 1;"}))
        with pytest.raises(StorageBackendError, match="no implementation for the 'sqlite' backend"):
            TrackerDatabase(":memory:", migrations=reg)

    def test_registry_validation(self) -> None:
        reg = DEFAULT_MIGRATIONS.copy()
        with pytest.raises(ValueError, match="already registered"):
            reg.register(Migration(version=1, description="dup", steps={"sqlite": ""}))
        with pytest.raises(ValueError, match="positive integer"):
            Migration(version=0, description="bad", steps={"sqlite": ""})
        with pytest.raises(ValueError, match="no dialect steps"):
            Migration(version=3, description="empty")
        with pytest.raises(ValueError, match="'before' or 'after'"):
            reg.add_hook("during", lambda db, m: None)  # type: ignore[arg-type]


# ---- transaction manager robustness (SQLite) --------------------------------------------------------

class _FlakySQLiteBackend(SQLiteBackend):
    def __init__(self) -> None:
        super().__init__(":memory:")
        self.fail_begin = False
        self.fail_commit = False

    def begin(self) -> None:
        if self.fail_begin:
            self.fail_begin = False
            raise sqlite3.OperationalError("database is locked")
        super().begin()

    def commit(self) -> None:
        if self.fail_commit:
            self.fail_commit = False
            raise sqlite3.OperationalError("database is locked")
        super().commit()


class TestTransactionRobustness:
    def test_failed_begin_releases_lock(self) -> None:
        backend = _FlakySQLiteBackend()
        with TrackerDatabase(backend=backend) as db:
            backend.fail_begin = True
            with pytest.raises(sqlite3.OperationalError):
                with db.tx():
                    pass  # pragma: no cover
            acquired: list[bool] = []

            def probe() -> None:
                ok = db.lock.acquire(timeout=1)
                acquired.append(ok)
                if ok:
                    db.lock.release()

            t = threading.Thread(target=probe)
            t.start()
            t.join()
            assert acquired == [True], "lock leaked after a failed BEGIN"
            assert db._tx_depth == 0
            with db.tx():  # and the handle is still fully usable
                db.set_meta("after", 1)

    def test_failed_commit_rolls_back_and_leaves_no_open_transaction(self) -> None:
        backend = _FlakySQLiteBackend()
        with TrackerDatabase(backend=backend) as db:
            backend.fail_commit = True
            with pytest.raises(sqlite3.OperationalError):
                with db.tx():
                    db.set_meta("lost", 1)
            assert not backend.in_transaction
            assert db.meta("lost") is None
            with db.tx():  # v1 would fail here with "cannot start a transaction within a transaction"
                db.set_meta("ok", 1)
            assert db.meta("ok") == 1

    def test_bump_revision_is_transactional(self) -> None:
        with TrackerDatabase(":memory:") as db:
            with pytest.raises(RuntimeError):
                with db.tx():
                    db.bump_revision()
                    raise RuntimeError("abort")
            assert db.revision() == 0
            assert db.bump_revision() == 1


# ---- CLI --------------------------------------------------------------------------------------------

class TestCLIBackendOptions:
    def test_explicit_sqlite_backend_and_describe(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        db_file = str(tmp_path / "b.db")
        assert cli.main(["--db", db_file, "--backend", "sqlite", "--json", "init"]) == 0
        out = json.loads(capsys.readouterr().out)
        assert out["db"] == db_file and out["backend"] == "sqlite"

    def test_env_var_default(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                             capsys: pytest.CaptureFixture[str]) -> None:
        db_file = str(tmp_path / "env.db")
        monkeypatch.setenv(cli.DB_ENV_VAR, db_file)
        assert cli.main(["--json", "init"]) == 0
        assert json.loads(capsys.readouterr().out)["db"] == db_file

    def test_pg_schema_rejected_for_sqlite(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert cli.main(["--db", str(tmp_path / "c.db"), "--pg-schema", "x", "init"]) == 2
        assert "Unsupported option" in capsys.readouterr().err

    def test_connection_error_never_leaks_password(self, capsys: pytest.CaptureFixture[str]) -> None:
        pytest.importorskip("psycopg")
        code = cli.main(["--db", "postgresql://alice:TopSecret99@127.0.0.1:1/tracker", "studies", "list"])
        err = capsys.readouterr().err
        assert code == 2
        assert "Could not connect to PostgreSQL at postgresql://alice@127.0.0.1:1/tracker" in err
        assert "TopSecret99" not in err


# ---- PostgreSQL integration -------------------------------------------------------------------------

@pytest.fixture
def pg_db(pg_db_factory: Callable[..., TrackerDatabase]) -> TrackerDatabase:
    return pg_db_factory()


class TestPostgresBackend:
    def test_server_checks_and_describe(self, pg_db: TrackerDatabase, pg_schema: str) -> None:
        assert pg_db.dialect == "postgres"
        assert pg_db.conn.info.server_version >= 160000
        assert pg_db.describe().endswith(f"(schema={pg_schema})")
        assert pg_db.applied_migrations == ALL_VERSIONS
        assert pg_db.meta("schema_version") == SCHEMA_VERSION

    def test_schema_parity_with_sqlite(self, pg_db: TrackerDatabase) -> None:
        with TrackerDatabase(":memory:") as lite:
            assert lite.backend.table_names() == pg_db.backend.table_names() == ALL_TABLES
            for table in sorted(ALL_TABLES):
                assert pg_db.backend.column_names(table) == lite.backend.column_names(table), table

    def test_column_types_and_collations_preserve_sqlite_semantics(self, pg_db: TrackerDatabase) -> None:
        """Locale-independent guard: REAL must be 8-byte and every TEXT column must sort like SQLite BINARY."""
        expected_pg = {"INTEGER": {"bigint", "integer"}, "REAL": {"double precision"}, "TEXT": {"text"}}
        with TrackerDatabase(":memory:") as lite:
            for table in sorted(ALL_TABLES):
                declared = {r["name"]: r["type"].upper() for r in lite.query(f'PRAGMA table_info("{table}")')}
                rows = pg_db.query(
                    "SELECT column_name, data_type, collation_name FROM information_schema.columns "
                    "WHERE table_schema = current_schema() AND table_name = ?",
                    (table,),
                )
                for r in rows:
                    col = f"{table}.{r['column_name']}"
                    assert r["data_type"] in expected_pg[declared[r["column_name"]]], col
                    if r["data_type"] == "text":
                        assert r["collation_name"] == "C", f"{col} must be COLLATE \"C\""
        st = studies.register_study(pg_db, study_code="FLT-1", title="f", arms=[{"key": "a", "ratio": 1.1}])
        assert studies.get_study(pg_db, st.id).arms[0].ratio == 1.1  # float4 would give 1.100000023841858

    def test_reopen_persists_and_skips_migrations(self, pg_db_factory: Callable[..., TrackerDatabase]) -> None:
        first = pg_db_factory()
        first.bump_revision()
        first.set_meta("flag", {"a": [1, "ü"]})
        first.close()
        second = pg_db_factory()
        assert second.applied_migrations == []
        assert second.revision() == 1
        assert second.meta("flag") == {"a": [1, "ü"]}

    def test_case_insensitive_study_code_uniqueness_is_enforced_by_schema(self, pg_db: TrackerDatabase) -> None:
        import psycopg

        studies.register_study(pg_db, study_code="ACME-PG-001", title="PG")
        with pytest.raises(ConflictError):
            studies.register_study(pg_db, study_code="acme-pg-001", title="dup")
        with pytest.raises(psycopg.errors.UniqueViolation):
            with pg_db.tx():
                pg_db.execute(
                    "INSERT INTO studies(study_code, title, created_at, updated_at) VALUES(?, ?, ?, ?)",
                    ("Acme-Pg-001", "raw dup", "t", "t"),
                )
        assert studies.get_study(pg_db, "AcMe-Pg-001").title == "PG"

    def test_text_semantics_match_sqlite(self, pg_db: TrackerDatabase) -> None:
        def run(db: TrackerDatabase) -> dict[str, Any]:
            catalog.sync_bundled_catalog(db)
            st = studies.register_study(db, study_code="TXT-1", title="Ä", therapeutic_area="Ärzte")
            for code, title in (("c-1", "Zeta"), ("C-2", "alpha"), ("C-3", "Beta"), ("C-4", "Érable")):
                deliverables.create_deliverable(db, st.id, code=code, title=title, topic=title)
            return {
                "title_order": [d.title for d in deliverables.list_deliverables(db, study_id=st.id, sort_by="title")],
                "area_exact": len(studies.list_studies(db, therapeutic_area="ÄRZTE")),
                "area_ascii_fold_only": len(studies.list_studies(db, therapeutic_area="ärzte")),
                "topic_ci": [d.code for d in deliverables.list_deliverables(db, topic="ZETA")],
                "catalog_order": [t.id for t in catalog.list_templates(db)][:25],
                "pct": db.query_one("SELECT '100%' AS p, ? AS q", ("50%",))["p"],
            }

        with TrackerDatabase(":memory:") as lite:
            expected = run(lite)
        assert expected["title_order"] == ["Beta", "Zeta", "alpha", "Érable"]
        assert run(pg_db) == expected

    def test_nested_savepoint_recovers_from_statement_error(self, pg_db: TrackerDatabase) -> None:
        import psycopg

        with pg_db.tx():
            pg_db.set_meta("outer", 1)
            with pytest.raises(psycopg.errors.UniqueViolation):
                with pg_db.tx():
                    pg_db.execute("INSERT INTO meta(key, value) VALUES(?, ?)", ("outer", "2"))
            pg_db.set_meta("after_inner_failure", True)  # outer transaction must still be usable
        assert pg_db.meta("outer") == 1
        assert pg_db.meta("after_inner_failure") is True

    def test_rollback_and_bool_params(self, pg_db: TrackerDatabase) -> None:
        with pytest.raises(RuntimeError):
            with pg_db.tx():
                pg_db.set_meta("gone", 1)
                raise RuntimeError("abort")
        assert pg_db.meta("gone") is None
        catalog.sync_bundled_catalog(pg_db)
        catalog.register_template(pg_db, template_id="PGB1", title="Bool", featured=True)
        row = pg_db.query_one("SELECT featured FROM catalog_templates WHERE id = ?", ("PGB1",))
        assert row["featured"] == 1
        pg_db.execute("UPDATE catalog_templates SET ard_ready = ? WHERE id = ?", (True, "PGB1"))
        assert pg_db.query_one("SELECT ard_ready FROM catalog_templates WHERE id = ?", ("PGB1",))[0] == 1

    def test_insert_returning_id_guards(self, pg_db: TrackerDatabase) -> None:
        with pytest.raises(StorageBackendError):
            pg_db.insert("UPDATE meta SET value = ? WHERE key = ?", ("1", "x"))
        assert pg_db.insert(
            "INSERT INTO audit_log(timestamp, entity_type, entity_id, action) VALUES(?, ?, ?, ?)",
            ("t", "x", "1", "create"),
        ) == 1

    def test_writers_are_serialized_across_connections(self, pg_db_factory: Callable[..., TrackerDatabase]) -> None:
        a, b = pg_db_factory(), pg_db_factory()
        done = threading.Event()

        def writer() -> None:
            b.bump_revision()
            done.set()

        with a.tx():
            first = a.bump_revision()
            t = threading.Thread(target=writer)
            t.start()
            assert not done.wait(0.5), "second writer must wait for the first transaction"
        t.join(timeout=10)
        assert done.is_set()
        assert first == 1 and a.revision() == b.revision() == 2

    def test_concurrent_openers_migrate_exactly_once(self, pg_dsn: str, pg_schema: str) -> None:
        results: list[Any] = []
        barrier = threading.Barrier(3)

        def opener() -> None:
            barrier.wait()
            try:
                db = TrackerDatabase(pg_dsn, backend="postgres", schema=pg_schema)
                results.append(db.applied_migrations)
                db.close()
            except Exception as exc:  # noqa: BLE001
                results.append(exc)

        threads = [threading.Thread(target=opener) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        assert sorted(results, key=len) == [[], [], ALL_VERSIONS], results

    def test_custom_postgres_migration_and_hooks(self, pg_dsn: str, pg_schema: str) -> None:
        seen: list[int] = []
        reg = DEFAULT_MIGRATIONS.copy()
        reg.register(Migration(version=NEXT, description="pg index", steps={
            "sqlite": "CREATE INDEX IF NOT EXISTS idx_x ON audit_log(actor);",
            "postgres": "CREATE INDEX IF NOT EXISTS idx_x ON audit_log(actor);",
        }))
        reg.add_hook("after", lambda db, m: seen.append(m.version))
        with TrackerDatabase(pg_dsn, backend="postgres", schema=pg_schema, migrations=reg) as db:
            assert db.applied_migrations == [*ALL_VERSIONS, NEXT] and seen == [*ALL_VERSIONS, NEXT]
            assert db.query_one("SELECT COUNT(*) AS n FROM pg_indexes WHERE indexname = 'idx_x'")["n"] == 1

    def test_v1_postgres_database_is_upgraded_in_place(self, pg_dsn: str, pg_schema: str) -> None:
        from protocol_tracker.storage.migrations import BASE_SCHEMA_V1

        with TrackerDatabase(pg_dsn, backend="postgres", schema=pg_schema,
                             migrations=MigrationRegistry([BASE_SCHEMA_V1])) as old:  # what a v1 build created
            # raw SQL, like the v1 engine wrote it (today's domain code expects the latest schema)
            old.insert("INSERT INTO studies(study_code, title, created_at, updated_at) VALUES(?, ?, ?, ?)",
                       ("PG-OLD-1", "Legacy PG", "t", "t"))
            assert old.meta("schema_version") == 1 and "protocol_versions" not in old.backend.table_names()
        with TrackerDatabase(pg_dsn, backend="postgres", schema=pg_schema) as db:
            assert db.applied_migrations == ALL_VERSIONS[1:] and db.meta("schema_version") == LATEST
            assert studies.get_study(db, "pg-old-1").title == "Legacy PG"
            assert db.backend.table_names() == ALL_TABLES

    def test_invalid_schema_name_rejected(self, pg_dsn: str) -> None:
        with pytest.raises(StorageBackendError, match="Invalid PostgreSQL schema name"):
            TrackerDatabase(pg_dsn, backend="postgres", schema="bad;name")

    def test_seeded_snapshot_parity_with_sqlite(self, pg_db: TrackerDatabase) -> None:
        ts = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$")

        def normalized(db: TrackerDatabase) -> Any:
            seed.seed_database(db, seed=20250101, base_date=dt.date(2026, 6, 15))
            snap = exporter.build_snapshot(db, today=dt.date(2026, 6, 15))
            snap.pop("exported_at")

            def norm(o: Any) -> Any:
                if isinstance(o, dict):
                    return {k: norm(v) for k, v in o.items()}
                if isinstance(o, list):
                    return [norm(v) for v in o]
                return "<ts>" if isinstance(o, str) and ts.match(o) else o

            return norm(snap)

        with TrackerDatabase(":memory:") as lite:
            expected = normalized(lite)
        actual = normalized(pg_db)
        assert actual.keys() == expected.keys()
        for key in expected:
            assert actual[key] == expected[key], f"snapshot section {key!r} differs between sqlite and postgres"

    def test_cli_against_postgres(self, pg_dsn: str, pg_schema: str, capsys: pytest.CaptureFixture[str]) -> None:
        assert cli.main(["--db", pg_dsn, "--backend", "postgres", "--pg-schema", pg_schema, "--json", "init"]) == 0
        out = json.loads(capsys.readouterr().out)
        assert out["backend"] == "postgres" and out["catalog_templates"] >= 180
        assert cli.main(["--db", pg_dsn, "--backend", "postgres", "--pg-schema", pg_schema, "--json",
                         "studies", "create", "--profile", "oncology"]) == 0
        created = json.loads(capsys.readouterr().out)
        assert created["study_code"]
        with TrackerDatabase(pg_dsn, backend="postgres", schema=pg_schema) as db:
            status, body, _ = server.dispatch_api(db, "GET", "/api/health", {})
        assert status == 200 and body["backend"] == "postgres" and body["counts"]["studies"] == 1

