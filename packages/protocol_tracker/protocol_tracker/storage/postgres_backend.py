# SPDX-License-Identifier: MIT
"""PostgreSQL 16 storage backend (optional; requires ``psycopg`` 3).

Install with ``pip install 'zeal-protocol-tracker[postgres]'``.

Design notes
------------
* **Parameter translation** – portable ``?`` placeholders become psycopg ``%s``;
  literal ``%`` is escaped to ``%%``. String literals, quoted identifiers and
  comments are respected. SQLite-only constructs are rejected with a clear
  :class:`StorageBackendError` instead of surfacing as cryptic syntax errors.
* **SQLite text semantics** – all TEXT columns are declared ``COLLATE "C"`` so
  ``ORDER BY`` uses byte/code-point order exactly like SQLite's BINARY
  collation, and ``LOWER(?)`` / ``UPPER(?)`` parameters are pinned to ``"C"``
  so case folding is ASCII-only on *both* sides of a comparison (SQLite's
  built-in ``LOWER`` is ASCII-only too). Without the pin, a database whose
  default collation is e.g. ``en_US.UTF-8`` would fold ``'Ä'`` on the parameter
  side only, and non-ASCII values would never match themselves.
* **Transactions** – the connection runs in autocommit mode; the tracker's
  reentrant transaction manager issues ``BEGIN`` / ``SAVEPOINT`` /
  ``RELEASE`` / ``ROLLBACK TO``. Each top-level transaction takes a
  transaction-scoped advisory lock (per database + schema) so writers are
  serialized exactly like SQLite ``BEGIN IMMEDIATE``; read-modify-write code
  such as ``bump_revision()`` stays race-free across processes.
* **Rows** – :class:`PgRow` mirrors ``sqlite3.Row`` (key *and* index access,
  ``keys()``), so domain code is backend-agnostic.
"""
from __future__ import annotations

import functools
import hashlib
import re
from typing import Any, Iterable, Iterator, Sequence
from urllib.parse import urlsplit, urlunsplit

from ..models import StorageBackendError
from .base import Params, StorageBackend

MIN_SERVER_VERSION = 160000  # PostgreSQL 16
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")


# ---- DSN helpers ------------------------------------------------------------------------------------

def is_postgres_dsn(target: Any) -> bool:
    """True if ``target`` looks like a PostgreSQL connection URI."""
    return isinstance(target, str) and target.strip().lower().startswith(("postgresql://", "postgres://"))


def redact_dsn(dsn: str) -> str:
    """Return ``dsn`` with any password removed (URI or ``key=value`` form)."""
    text = str(dsn).strip()
    if is_postgres_dsn(text):
        parts = urlsplit(text)
        netloc = parts.netloc
        if "@" in netloc:
            userinfo, hostinfo = netloc.rsplit("@", 1)
            user = userinfo.split(":", 1)[0]
            netloc = f"{user}@{hostinfo}" if user else hostinfo
        query = re.sub(r"(?i)(^|&)password=[^&]*", r"\1password=***", parts.query)
        return urlunsplit((parts.scheme, netloc, parts.path, query, ""))
    return re.sub(r"(?i)\bpassword\s*=\s*('(?:[^'\\]|\\.)*'|\S+)", "password=***", text)


# ---- SQL translation (portable dialect -> psycopg/PostgreSQL) ---------------------------------------

_UNSUPPORTED: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bCOLLATE\s+NOCASE\b", re.I), "COLLATE NOCASE is SQLite-only; compare with LOWER(col) = LOWER(?)"),
    (re.compile(r"^\s*PRAGMA\b", re.I), "PRAGMA statements are SQLite-only"),
    (re.compile(r"\bAUTOINCREMENT\b", re.I), "AUTOINCREMENT is SQLite DDL; use a dialect-specific migration"),
    (re.compile(r"\bINSERT\s+OR\s+\w+", re.I), "INSERT OR REPLACE/IGNORE is SQLite-only; use INSERT ... ON CONFLICT"),
    (re.compile(r"\bBEGIN\s+(IMMEDIATE|EXCLUSIVE|DEFERRED)\b", re.I), "use db.tx() for transactions"),
    (re.compile(r"\?\d"), "numbered ?NNN placeholders are not portable; use plain ?"),
    (re.compile(r"(?<![:\w]):[A-Za-z_]\w*"), "named :param placeholders are not portable; use plain ?"),
)
_PIN_CASE_FN = re.compile(r"\b(LOWER|UPPER)\s*\(\s*\?\s*\)", re.I)


def _segments(sql: str) -> Iterator[tuple[bool, str]]:
    """Yield (is_code, text) chunks, separating quoted literals/identifiers and comments from code."""
    i, n, start = 0, len(sql), 0
    while i < n:
        ch = sql[i]
        if ch in ("'", '"'):
            if i > start:
                yield True, sql[start:i]
            end = i + 1
            while end < n:
                if sql[end] == ch:
                    if end + 1 < n and sql[end + 1] == ch:
                        end += 2
                        continue
                    break
                end += 1
            if end >= n:
                raise StorageBackendError(f"Unterminated quoted string in SQL: {sql[:120]!r}")
            yield False, sql[i : end + 1]
            i = start = end + 1
            continue
        if sql.startswith("--", i) or sql.startswith("/*", i):
            if i > start:
                yield True, sql[start:i]
            if sql.startswith("--", i):
                end = sql.find("\n", i)
                end = n if end == -1 else end
            else:
                end = sql.find("*/", i + 2)
                end = n if end == -1 else end + 2
            yield False, sql[i:end]
            i = start = end
            continue
        i += 1
    if start < n:
        yield True, sql[start:]


@functools.lru_cache(maxsize=1024)
def translate_sql(sql: str) -> str:
    """Translate one portable-dialect statement into psycopg-ready PostgreSQL."""
    out: list[str] = []
    for is_code, text in _segments(sql):
        if is_code:
            for pattern, hint in _UNSUPPORTED:
                if pattern.search(text):
                    raise StorageBackendError(f"Unsupported SQL for PostgreSQL backend ({hint}): {sql.strip()[:160]!r}")
            text = _PIN_CASE_FN.sub(lambda m: f'{m.group(1)}(CAST(? AS TEXT) COLLATE "C")', text)
            text = text.replace("%", "%%").replace("?", "%s")
        else:
            text = text.replace("%", "%%")
        out.append(text)
    return "".join(out)


def adapt_params(params: Params) -> tuple[Any, ...]:
    """Coerce Python values the way sqlite3 stores them (bool -> 0/1 INTEGER)."""
    return tuple(int(p) if isinstance(p, bool) else p for p in (params or ()))


# ---- Rows & results ---------------------------------------------------------------------------------

class PgRow(Sequence[Any]):
    """Immutable row supporting ``row["col"]``, ``row[0]``, ``keys()`` like ``sqlite3.Row``."""

    __slots__ = ("_names", "_index", "_values")

    def __init__(self, names: tuple[str, ...], index: dict[str, int], values: Sequence[Any]) -> None:
        self._names = names
        self._index = index
        self._values = tuple(values)

    def __getitem__(self, key: Any) -> Any:  # type: ignore[override]
        if isinstance(key, str):
            pos = self._index.get(key)
            if pos is None:
                pos = self._index.get(key.lower())  # sqlite3.Row keys are case-insensitive
            if pos is None:
                raise IndexError(f"No item with that key: {key!r}")
            return self._values[pos]
        return self._values[key]

    def __len__(self) -> int:
        return len(self._values)

    def __iter__(self) -> Iterator[Any]:
        return iter(self._values)

    def keys(self) -> list[str]:
        return list(self._names)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, PgRow):
            return self._names == other._names and self._values == other._values
        return NotImplemented

    def __hash__(self) -> int:
        return hash((self._names, self._values))

    def __repr__(self) -> str:
        return f"PgRow({dict(zip(self._names, self._values))!r})"


def _pg_row_factory(cursor: Any) -> Any:
    names = tuple(col.name for col in (cursor.description or []))
    index: dict[str, int] = {}
    for pos, name in enumerate(names):
        index.setdefault(name, pos)  # first occurrence wins, like sqlite3.Row
        index.setdefault(name.lower(), pos)

    def make_row(values: Sequence[Any]) -> PgRow:
        return PgRow(names, index, values)

    return make_row


class _PgResult:
    """Cursor-like wrapper: sqlite3 semantics for fetch on non-SELECT statements."""

    __slots__ = ("_cur", "lastrowid")

    def __init__(self, cur: Any, lastrowid: int | None = None) -> None:
        self._cur = cur
        self.lastrowid = lastrowid

    @property
    def rowcount(self) -> int:
        return int(self._cur.rowcount)

    @property
    def description(self) -> Any:
        return self._cur.description

    def fetchone(self) -> PgRow | None:
        return self._cur.fetchone() if self._cur.description is not None else None

    def fetchall(self) -> list[PgRow]:
        return self._cur.fetchall() if self._cur.description is not None else []

    def __iter__(self) -> Iterator[PgRow]:
        return iter(self.fetchall())


# ---- Backend ----------------------------------------------------------------------------------------

def _import_psycopg() -> Any:
    try:
        import psycopg  # noqa: PLC0415
    except ImportError as exc:
        raise StorageBackendError(
            "The PostgreSQL backend requires psycopg 3. Install it with: "
            "pip install 'zeal-protocol-tracker[postgres]'  (or: pip install 'psycopg[binary]')"
        ) from exc
    return psycopg


def _validate_identifier(value: str, what: str) -> str:
    if not _IDENT_RE.fullmatch(value or ""):
        raise StorageBackendError(
            f"Invalid PostgreSQL {what} {value!r}: use letters, digits and underscores (max 63, not starting with a digit)."
        )
    return value


class PostgresBackend(StorageBackend):
    name = "postgres"
    dialect = "postgres"

    def __init__(
        self,
        dsn: str,
        *,
        schema: str | None = None,
        serialize_writes: bool = True,
        connect_timeout: int = 10,
        application_name: str = "protocol_tracker",
        **connect_kwargs: Any,
    ) -> None:
        psycopg = _import_psycopg()
        self._psycopg = psycopg
        self._display = redact_dsn(dsn)
        self.serialize_writes = serialize_writes
        try:
            self._conn = psycopg.connect(
                dsn,
                autocommit=True,
                row_factory=_pg_row_factory,
                connect_timeout=connect_timeout,
                application_name=application_name,
                **connect_kwargs,
            )
        except psycopg.Error as exc:
            raise StorageBackendError(f"Could not connect to PostgreSQL at {self._display}: {exc}") from exc
        try:
            self._check_server()
            self._conn.execute("SET client_encoding TO 'UTF8'")
            if schema:
                self._use_schema(_validate_identifier(schema, "schema name"))
            row = self._conn.execute("SELECT current_database() AS db, current_schema() AS sc").fetchone()
            if row is None or row["sc"] is None:
                raise StorageBackendError(
                    "No usable schema on the PostgreSQL search_path; pass schema=... (CLI: --pg-schema)."
                )
            self.database = str(row["db"])
            self.schema = str(row["sc"])
            self._lock_key = self._advisory_key(f"protocol_tracker:{self.database}:{self.schema}")
        except BaseException:
            self._conn.close()
            raise

    # ---- setup helpers ---------------------------------------------------------------------------
    def _check_server(self) -> None:
        version = int(self._conn.info.server_version)
        if version < MIN_SERVER_VERSION:
            raise StorageBackendError(
                f"PostgreSQL server {version // 10000}.{version % 10000} is not supported; "
                "the postgres backend targets PostgreSQL 16 or newer."
            )
        raw_enc = self._conn.info.parameter_status("server_encoding") or b""
        enc = raw_enc.decode("ascii", "replace") if isinstance(raw_enc, bytes) else str(raw_enc)
        if enc.upper() not in ("UTF8", "UTF-8"):
            raise StorageBackendError(
                f"PostgreSQL database encoding is {enc}; the tracker requires UTF8. Create the database with: "
                "CREATE DATABASE <name> ENCODING 'UTF8' TEMPLATE template0;"
            )

    def _use_schema(self, schema: str) -> None:
        sql_mod = self._psycopg.sql
        ident = sql_mod.Identifier(schema)
        def exists() -> bool:
            return self._conn.execute("SELECT 1 FROM pg_namespace WHERE nspname = %s", (schema,)).fetchone() is not None

        if not exists():
            try:
                self._conn.execute(sql_mod.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(ident))
            except self._psycopg.Error as exc:
                # CREATE SCHEMA IF NOT EXISTS is not concurrency-safe: a process opening the same new
                # schema at the same moment can win the race (unique violation on pg_namespace).
                # That is success for us; anything else (e.g. missing privilege) is a real error.
                if not exists():
                    raise StorageBackendError(f"Cannot create PostgreSQL schema {schema!r}: {exc}") from exc
        self._conn.execute(sql_mod.SQL("SET search_path TO {}").format(ident))

    @staticmethod
    def _advisory_key(text: str) -> int:
        # Stable across processes (unlike hash()), folded into PostgreSQL's signed bigint range.
        return int.from_bytes(hashlib.blake2b(text.encode("utf-8"), digest_size=8).digest(), "big", signed=True)

    # ---- lifecycle -------------------------------------------------------------------------------
    def close(self) -> None:
        self._conn.close()

    @property
    def raw_connection(self) -> Any:
        return self._conn

    def describe(self) -> str:
        return f"{self._display} (schema={self.schema})"

    # ---- statements ------------------------------------------------------------------------------
    def execute(self, sql: str, params: Params = ()) -> _PgResult:
        cur = self._conn.execute(translate_sql(sql), adapt_params(params))
        return _PgResult(cur)

    def executemany(self, sql: str, seq_of_params: Iterable[Params]) -> None:
        # psycopg 3 pipelines executemany(): one network round trip per batch, not per row.
        with self._conn.cursor() as cur:
            cur.executemany(translate_sql(sql), [adapt_params(p) for p in seq_of_params])

    def insert_returning_id(self, sql: str, params: Params = (), *, id_column: str = "id") -> int:
        stmt = sql.strip().rstrip(";")
        if not stmt[:6].upper() == "INSERT" or re.search(r"\bRETURNING\b", stmt, re.I):
            raise StorageBackendError("insert_returning_id() expects a single INSERT without RETURNING.")
        col = _validate_identifier(id_column, "column name")
        cur = self._conn.execute(translate_sql(f"{stmt} RETURNING {col}"), adapt_params(params))
        row = cur.fetchone()
        if row is None:
            raise StorageBackendError("INSERT ... RETURNING produced no row.")
        return int(row[0])

    def executescript(self, script: str) -> None:
        # Native PostgreSQL DDL (no parameters -> simple query protocol, multi-statement allowed).
        self._conn.execute(script)

    # ---- transactions ----------------------------------------------------------------------------
    def begin(self) -> None:
        if not self.serialize_writes:
            self._conn.execute("BEGIN ISOLATION LEVEL READ COMMITTED")
            return
        # One round trip: the key is an int we computed, so inlining it is injection-safe.
        try:
            self._conn.execute(
                f"BEGIN ISOLATION LEVEL READ COMMITTED; SELECT pg_advisory_xact_lock({int(self._lock_key)})"
            )
        except BaseException:
            if self.in_transaction:
                self._conn.execute("ROLLBACK")
            raise

    def lock_for_migration(self) -> None:
        # Advisory locks are reentrant within a transaction, so this is safe even if begin() locked.
        self._conn.execute("SELECT pg_advisory_xact_lock(%s)", (self._lock_key,))

    def commit(self) -> None:
        self._conn.execute("COMMIT")

    def rollback(self) -> None:
        self._conn.execute("ROLLBACK")

    @property
    def in_transaction(self) -> bool:
        status = self._conn.info.transaction_status
        return status != self._psycopg.pq.TransactionStatus.IDLE

    # ---- introspection ---------------------------------------------------------------------------
    def table_names(self) -> set[str]:
        rows = self._conn.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'"
        ).fetchall()
        return {r["table_name"] for r in rows}

    def column_names(self, table: str) -> list[str]:
        rows = self._conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = %s ORDER BY ordinal_position",
            (table,),
        ).fetchall()
        return [r["column_name"] for r in rows]

    def __repr__(self) -> str:
        return f"PostgresBackend({self.describe()!r})"
