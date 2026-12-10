# SPDX-License-Identifier: MIT
"""SQLite storage backend (default). Pure stdlib ``sqlite3``.

Behaviour is identical to the v1 engine: WAL journal for on-disk files,
foreign-key enforcement, autocommit connection with explicit
``BEGIN IMMEDIATE`` write transactions, and ``sqlite3.Row`` rows.
"""
from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import Iterable

from .base import Params, StorageBackend, split_sql_script


class SQLiteBackend(StorageBackend):
    name = "sqlite"
    dialect = "sqlite"

    def __init__(self, path: str | Path = ":memory:") -> None:
        self.path_str = str(path)
        self.is_memory = self.path_str == ":memory:"
        self.path = None if self.is_memory else Path(self.path_str)
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(
            self.path_str,
            check_same_thread=False,
            isolation_level=None,
        )
        self._conn.row_factory = sqlite3.Row
        if not self.is_memory:
            self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")

    # ---- lifecycle -------------------------------------------------------------------------------
    def close(self) -> None:
        self._conn.close()

    @property
    def raw_connection(self) -> sqlite3.Connection:
        return self._conn

    def describe(self) -> str:
        return self.path_str

    # ---- statements ------------------------------------------------------------------------------
    def execute(self, sql: str, params: Params = ()) -> sqlite3.Cursor:
        return self._conn.execute(sql, params)

    def executemany(self, sql: str, seq_of_params: Iterable[Params]) -> None:
        self._conn.executemany(sql, seq_of_params)

    def insert_returning_id(self, sql: str, params: Params = (), *, id_column: str = "id") -> int:
        cur = self._conn.execute(sql, params)
        return int(cur.lastrowid or 0)

    def executescript(self, script: str) -> None:
        # sqlite3's executescript() issues an implicit COMMIT first, which would break
        # atomic migrations; run the statements one by one on the open transaction instead.
        for stmt in split_sql_script(script):
            self._conn.execute(stmt)

    # ---- transactions ----------------------------------------------------------------------------
    def begin(self) -> None:
        self._conn.execute("BEGIN IMMEDIATE")

    def commit(self) -> None:
        self._conn.execute("COMMIT")

    def rollback(self) -> None:
        self._conn.execute("ROLLBACK")

    @property
    def in_transaction(self) -> bool:
        return self._conn.in_transaction

    # ---- introspection ---------------------------------------------------------------------------
    def table_names(self) -> set[str]:
        rows = self._conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        return {r["name"] for r in rows}

    def column_names(self, table: str) -> list[str]:
        if table not in self.table_names():
            return []
        return [r["name"] for r in self._conn.execute(f'PRAGMA table_info("{table}")').fetchall()]

    def __repr__(self) -> str:
        return f"SQLiteBackend({self.path_str!r})"
