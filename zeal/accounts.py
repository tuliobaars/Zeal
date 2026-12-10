# SPDX-License-Identifier: MIT
"""Zeal's team: accounts, roles, sessions, the activity log and the access
settings, kept in one SQLite file (``<state_dir>/zeal.db``; the option
``state_dir``, ``ZEAL_STATE_DIR``; default ``instance/`` in the project).

Roles (each includes what the ones below it can do):

  admin        the accounts (add, change a role, reset a password, turn
               off, delete), the access settings, the activity log; and
               all of the lead's
  lead         the tracker: its columns (add, rename, change, delete), its
               rows (add, delete, import), every cell, the assignments
               (FL, SL); the dashboard
  programmer   the tracker's cells of the rows assigned to them (FL or SL),
               except the assignments; the app's pages and the canvas;
               loading other data (the Data dialog)
  viewer       reads: the app's pages, the canvas, the tracker and the
               dashboard; changes nothing (the Data dialog included)

Access (``access``: the setting, or ``ZEAL_ACCESS``): with no account yet,
Zeal is open (one user, as before) and /admin offers to create the first
administrator (from this machine only). Once there is one: ``login`` (the
default) asks every page and API for a session; ``open`` keeps the analysis
pages open and asks a session for the tracker, the dashboard and the
administration only.

Passwords: PBKDF2-HMAC-SHA256 with a salt of 16 bytes (``ZEAL_PBKDF2_ITER``
iterations, 240,000 by default); sessions: a random token of 32 bytes in an
HttpOnly, SameSite=Lax cookie, its SHA-256 only kept; five failed logins in
15 minutes lock a name for 5 minutes.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
from pathlib import Path

ROLES = ["admin", "lead", "programmer", "viewer"]
ROLE_LABELS = {"admin": "Administrator", "lead": "Lead", "programmer": "Programmer", "viewer": "Viewer"}
PERMS = {
    "admin": {"users", "settings", "activity", "columns", "rows", "cells.any", "assign", "data", "write", "read"},
    "lead": {"activity", "columns", "rows", "cells.any", "assign", "data", "write", "read"},
    "programmer": {"cells.own", "data", "write", "read"},
    "viewer": {"read"},
}
ACCESS_MODES = ("login", "open")
COOKIE = "zeal_session"
USERNAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@-]{1,63}$")
MIN_PASSWORD = 8
LOCK_AFTER, LOCK_WINDOW_S, LOCK_FOR_S = 5, 15 * 60, 5 * 60


class AccessError(Exception):
    """A request the user may not make (HTTP 403), or a wrong input (400)."""

    def __init__(self, message: str, status: int = 403):
        super().__init__(message)
        self.status = status


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def _iterations() -> int:
    return int(os.environ.get("ZEAL_PBKDF2_ITER", "240000"))


def hash_password(password: str, salt: bytes | None = None, iterations: int | None = None) -> str:
    """"pbkdf2_sha256$<iterations>$<salt hex>$<hash hex>"."""
    salt = salt or secrets.token_bytes(16)
    it = iterations or _iterations()
    h = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, it)
    return f"pbkdf2_sha256${it}${salt.hex()}${h.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        algo, it, salt, h = stored.split("$")
    except (ValueError, AttributeError):
        return False
    if algo != "pbkdf2_sha256":
        return False
    got = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), int(it))
    return hmac.compare_digest(got.hex(), h)


def check_new_password(password: str, username: str = "") -> None:
    if not isinstance(password, str) or len(password) < MIN_PASSWORD:
        raise AccessError(f"A password has at least {MIN_PASSWORD} characters.", 400)
    if username and password.lower() == username.lower():
        raise AccessError("A password is not the user's name.", 400)


def temp_password() -> str:
    """A password to give a new user (or after a reset): to be changed at the first login."""
    return secrets.token_urlsafe(9)


def state_dir() -> Path:
    from . import options
    d = options.get().get("state_dir") or os.environ.get("ZEAL_STATE_DIR")
    if not d:
        from .paths import ZEAL
        d = str(ZEAL / "instance")
    p = Path(d).expanduser()
    p.mkdir(parents=True, exist_ok=True)
    return p


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE, name TEXT NOT NULL DEFAULT '',
  email TEXT NOT NULL DEFAULT '', role TEXT NOT NULL, pw TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1,
  must_change INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL, last_login TEXT);
CREATE TABLE IF NOT EXISTS sessions (
  token TEXT PRIMARY KEY, user_id INTEGER NOT NULL, created TEXT NOT NULL, expires TEXT NOT NULL, last_seen TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS activity (
  id INTEGER PRIMARY KEY, at TEXT NOT NULL, user TEXT NOT NULL DEFAULT '', action TEXT NOT NULL,
  target TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS failures (username TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tracker_columns (
  key TEXT PRIMARY KEY, label TEXT NOT NULL, type TEXT NOT NULL, options TEXT NOT NULL DEFAULT '[]',
  width INTEGER NOT NULL DEFAULT 160, position REAL NOT NULL, rev INTEGER NOT NULL DEFAULT 0, deleted INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS tracker_rows (
  id INTEGER PRIMARY KEY, position REAL NOT NULL, data TEXT NOT NULL DEFAULT '{}', created TEXT NOT NULL,
  created_by TEXT NOT NULL DEFAULT '', updated TEXT NOT NULL, updated_by TEXT NOT NULL DEFAULT '',
  rev INTEGER NOT NULL DEFAULT 0, deleted INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS tracker_history (
  id INTEGER PRIMARY KEY, at TEXT NOT NULL, user TEXT NOT NULL, row_id INTEGER, col TEXT NOT NULL DEFAULT '',
  action TEXT NOT NULL, old TEXT, new TEXT);
CREATE INDEX IF NOT EXISTS tracker_rows_rev ON tracker_rows(rev);
CREATE INDEX IF NOT EXISTS activity_at ON activity(at);
"""


class Store:
    """The team's database: one SQLite file, one connection, one lock (the host's threads share it)."""

    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path else state_dir() / "zeal.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        with self.lock:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA foreign_keys=ON")
            self.db.executescript(SCHEMA)

    def q(self, sql: str, args=()) -> list:
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def x(self, sql: str, args=()):
        with self.lock:
            return self.db.execute(sql, args)

    def tx(self):
        """A transaction (with its lock): `with store.tx(): ...`."""
        return _Tx(self)

    def meta(self, key: str, default=None):
        r = self.q("SELECT value FROM meta WHERE key = ?", (key,))
        return json.loads(r[0]["value"]) if r else default

    def set_meta(self, key: str, value) -> None:
        self.x("INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, json.dumps(value)))

    def close(self):
        with self.lock:
            self.db.close()


class _Tx:
    def __init__(self, s: Store):
        self.s = s

    def __enter__(self):
        self.s.lock.acquire()
        self.s.db.execute("BEGIN IMMEDIATE")
        return self.s

    def __exit__(self, et, ev, tb):
        try:
            self.s.db.execute("ROLLBACK" if et else "COMMIT")
        finally:
            self.s.lock.release()
        return False


_STORES: dict = {}
_STORES_LOCK = threading.Lock()


def store(path: Path | str | None = None) -> Store:
    """The store of the state directory (one per file, kept)."""
    p = str(Path(path) if path else state_dir() / "zeal.db")
    with _STORES_LOCK:
        if p not in _STORES:
            _STORES[p] = Store(p)
        return _STORES[p]


def forget_stores() -> None:
    """Close every store (tests: a new state directory)."""
    with _STORES_LOCK:
        for s in _STORES.values():
            try:
                s.close()
            except Exception:  # noqa: BLE001
                pass
        _STORES.clear()


# ---- the accounts ----------------------------------------------------------------------------------

def public(u) -> dict | None:
    """A user as the pages see them (no password)."""
    if u is None:
        return None
    d = dict(u)
    return {"id": d["id"], "username": d["username"], "name": d["name"] or d["username"], "email": d["email"], "role": d["role"],
            "role_label": ROLE_LABELS.get(d["role"], d["role"]), "active": bool(d["active"]), "must_change": bool(d["must_change"]),
            "created": d["created"], "last_login": d["last_login"]}


def count(s: Store) -> int:
    return s.q("SELECT COUNT(*) AS n FROM users")[0]["n"]


def users(s: Store) -> list[dict]:
    return [public(u) for u in s.q("SELECT * FROM users ORDER BY username COLLATE NOCASE")]


def user(s: Store, uid: int | None = None, username: str | None = None):
    if uid is not None:
        r = s.q("SELECT * FROM users WHERE id = ?", (uid,))
    else:
        r = s.q("SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username or "",))
    return r[0] if r else None


def log(s: Store, who: str, action: str, target: str = "", detail="") -> None:
    """One line of the activity log."""
    if not isinstance(detail, str):
        detail = json.dumps(detail, default=str)
    s.x("INSERT INTO activity(at, user, action, target, detail) VALUES(?, ?, ?, ?, ?)", (now(), who or "", action, target or "", detail[:4000]))


def activity(s: Store, limit: int = 200, who: str | None = None, action: str | None = None, before: int | None = None) -> list[dict]:
    sql, args = "SELECT * FROM activity WHERE 1 = 1", []
    if who:
        sql += " AND user = ? COLLATE NOCASE"
        args.append(who)
    if action:
        sql += " AND action LIKE ?"
        args.append(action + "%")
    if before:
        sql += " AND id < ?"
        args.append(before)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(max(1, min(int(limit), 2000)))
    return [dict(r) for r in s.q(sql, args)]


def create_user(s: Store, username: str, role: str, password: str | None = None, name: str = "", email: str = "",
                by: str = "", must_change: bool | None = None) -> tuple[dict, str | None]:
    """A new account; without a password, a temporary one (returned, to be changed at the first login)."""
    username = (username or "").strip()
    if not USERNAME.match(username):
        raise AccessError("A user name has 2 to 64 letters, digits, dots, dashes, underscores or @, starting with a letter or digit.", 400)
    if role not in ROLES:
        raise AccessError(f"A role is one of {', '.join(ROLES)}.", 400)
    if user(s, username=username) is not None:
        raise AccessError(f"The user name {username} is taken.", 400)
    temp = None
    if password is None:
        temp = password = temp_password()
        must_change = True if must_change is None else must_change
    else:
        check_new_password(password, username)
    s.x("INSERT INTO users(username, name, email, role, pw, active, must_change, created) VALUES(?, ?, ?, ?, ?, 1, ?, ?)",
        (username, (name or "").strip()[:120], (email or "").strip()[:200], role, hash_password(password), 1 if must_change else 0, now()))
    u = user(s, username=username)
    log(s, by or username, "user.create", username, {"role": role})
    return public(u), temp


def update_user(s: Store, uid: int, by_user: dict, **kw) -> dict:
    u = user(s, uid)
    if u is None:
        raise AccessError("No such user.", 404)
    fields = {}
    if "name" in kw:
        fields["name"] = str(kw["name"] or "").strip()[:120]
    if "email" in kw:
        fields["email"] = str(kw["email"] or "").strip()[:200]
    if "role" in kw:
        if kw["role"] not in ROLES:
            raise AccessError(f"A role is one of {', '.join(ROLES)}.", 400)
        fields["role"] = kw["role"]
    if "active" in kw:
        fields["active"] = 1 if kw["active"] else 0
    # the last active administrator stays one
    if u["role"] == "admin" and (fields.get("role", "admin") != "admin" or fields.get("active", 1) == 0):
        others = s.q("SELECT COUNT(*) AS n FROM users WHERE role = 'admin' AND active = 1 AND id != ?", (uid,))[0]["n"]
        if not others:
            raise AccessError("The last active administrator keeps the role (add another one first).", 400)
    if fields:
        s.x("UPDATE users SET " + ", ".join(f"{k} = ?" for k in fields) + " WHERE id = ?", (*fields.values(), uid))
        if fields.get("active") == 0 or "role" in fields:
            s.x("DELETE FROM sessions WHERE user_id = ?", (uid,))
        log(s, by_user["username"], "user.update", u["username"], fields)
    return public(user(s, uid))


def reset_password(s: Store, uid: int, by_user: dict) -> str:
    u = user(s, uid)
    if u is None:
        raise AccessError("No such user.", 404)
    temp = temp_password()
    s.x("UPDATE users SET pw = ?, must_change = 1 WHERE id = ?", (hash_password(temp), uid))
    s.x("DELETE FROM sessions WHERE user_id = ?", (uid,))
    log(s, by_user["username"], "user.reset_password", u["username"])
    return temp


def delete_user(s: Store, uid: int, by_user: dict) -> None:
    u = user(s, uid)
    if u is None:
        raise AccessError("No such user.", 404)
    if u["id"] == by_user["id"]:
        raise AccessError("You cannot delete your own account.", 400)
    if u["role"] == "admin" and not s.q("SELECT COUNT(*) AS n FROM users WHERE role = 'admin' AND active = 1 AND id != ?", (uid,))[0]["n"]:
        raise AccessError("The last active administrator cannot be deleted.", 400)
    s.x("DELETE FROM sessions WHERE user_id = ?", (uid,))
    s.x("DELETE FROM users WHERE id = ?", (uid,))
    log(s, by_user["username"], "user.delete", u["username"])


def change_password(s: Store, u: dict, old: str, new: str) -> None:
    row = user(s, u["id"])
    if row is None or not check_password(old or "", row["pw"]):
        raise AccessError("The current password is wrong.", 400)
    check_new_password(new, row["username"])
    if check_password(new, row["pw"]):
        raise AccessError("The new password is the current one.", 400)
    s.x("UPDATE users SET pw = ?, must_change = 0 WHERE id = ?", (hash_password(new), u["id"]))
    log(s, row["username"], "user.password")


# ---- sessions -----------------------------------------------------------------------------------------

def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def session_hours(s: Store) -> float:
    return float(s.meta("session_hours", 12))


def locked(s: Store, username: str) -> bool:
    import time
    t = time.time()
    s.x("DELETE FROM failures WHERE at < ?", (t - LOCK_WINDOW_S,))
    rows = s.q("SELECT at FROM failures WHERE username = ? COLLATE NOCASE ORDER BY at DESC", (username,))
    return len(rows) >= LOCK_AFTER and t - rows[0]["at"] < LOCK_FOR_S


def login(s: Store, username: str, password: str) -> tuple[str, dict]:
    """(the session's token, the user): a wrong name or password says the same."""
    import time
    username = (username or "").strip()
    if locked(s, username):
        log(s, username, "login.locked")
        raise AccessError("Too many failed logins: try again in a few minutes.", 429)
    u = user(s, username=username)
    if u is None or not u["active"] or not check_password(password or "", u["pw"]):
        s.x("INSERT INTO failures(username, at) VALUES(?, ?)", (username, time.time()))
        log(s, username, "login.failed")
        raise AccessError("The user name or the password is wrong.", 401)
    s.x("DELETE FROM failures WHERE username = ? COLLATE NOCASE", (username,))
    token = secrets.token_urlsafe(32)
    t0 = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    exp = t0 + dt.timedelta(hours=session_hours(s))
    s.x("INSERT INTO sessions(token, user_id, created, expires, last_seen) VALUES(?, ?, ?, ?, ?)",
        (_digest(token), u["id"], t0.isoformat(), exp.isoformat(), t0.isoformat()))
    s.x("UPDATE users SET last_login = ? WHERE id = ?", (t0.isoformat(), u["id"]))
    log(s, u["username"], "login")
    return token, public(user(s, u["id"]))


def session_user(s: Store, token: str | None) -> dict | None:
    """The user of a session token (None: no session, expired, or the account turned off)."""
    if not token:
        return None
    r = s.q("SELECT * FROM sessions WHERE token = ?", (_digest(token),))
    if not r:
        return None
    if r[0]["expires"] < now():
        s.x("DELETE FROM sessions WHERE token = ?", (_digest(token),))
        return None
    u = user(s, r[0]["user_id"])
    if u is None or not u["active"]:
        return None
    s.x("UPDATE sessions SET last_seen = ? WHERE token = ?", (now(), _digest(token)))
    return public(u)


def logout(s: Store, token: str | None) -> None:
    if token:
        r = s.q("SELECT user_id FROM sessions WHERE token = ?", (_digest(token),))
        s.x("DELETE FROM sessions WHERE token = ?", (_digest(token),))
        if r:
            u = user(s, r[0]["user_id"])
            if u is not None:
                log(s, u["username"], "logout")


# ---- access -------------------------------------------------------------------------------------------

def access_mode(s: Store) -> str:
    """"open" while there is no account; then the setting (ZEAL_ACCESS first)."""
    if not count(s):
        return "open"
    env = os.environ.get("ZEAL_ACCESS")
    if env in ACCESS_MODES:
        return env
    m = s.meta("access", "login")
    return m if m in ACCESS_MODES else "login"


def settings(s: Store) -> dict:
    return {"access": s.meta("access", "login"), "session_hours": session_hours(s), "env_access": os.environ.get("ZEAL_ACCESS") or None}


def set_settings(s: Store, by_user: dict, access: str | None = None, session_hours: float | None = None) -> dict:
    if access is not None:
        if access not in ACCESS_MODES:
            raise AccessError(f"Access is one of {', '.join(ACCESS_MODES)}.", 400)
        s.set_meta("access", access)
    if session_hours is not None:
        h = float(session_hours)
        if not 0.25 <= h <= 24 * 30:
            raise AccessError("A session lasts between 15 minutes and 30 days.", 400)
        s.set_meta("session_hours", h)
    log(s, by_user["username"], "settings", "", {"access": access, "session_hours": session_hours})
    return settings(s)


def can(u: dict | None, perm: str, s: Store | None = None) -> bool:
    """Whether a user (None: no session) may do something. With no account yet, everything is open."""
    if u is None:
        return s is not None and count(s) == 0
    return perm in PERMS.get(u["role"], set())


TEAM_PATHS = ("/tracker", "/dashboard", "/admin", "/account", "/protocols", "/_plugins/protocols",
              "/api/tracker", "/api/admin", "/api/account", "/api/dashboard")
PUBLIC_PATHS = ("/login", "/logout", "/api/login", "/api/logout", "/api/session", "/api/setup", "/api/health")


def needs_session(s: Store, path: str) -> bool:
    """Whether a page or an API call needs a session (see the module's docstring)."""
    if path in PUBLIC_PATHS or path.startswith("/static/"):
        return False
    if not count(s):
        return False
    if path.startswith(TEAM_PATHS):
        return True
    return access_mode(s) == "login"
