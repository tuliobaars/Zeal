# SPDX-License-Identifier: MIT
"""The study tracker: a spreadsheet of the study's activities (tasks, risks,
QC needs, issues, milestones), shared by the team, its columns as editable
as its cells, and the dashboard made from it.

Columns: a key, a label, a type and, for some types, options:

  text      free text                         number    a number
  date      a day (YYYY-MM-DD)                select    one of the options (each with a colour;
  user      an account (its user name):                  an option may mean "done")
            FL, SL, owner...                  check     yes or no
  link      an address                        output    a canvas template (AET02, ZEAL_ADSL, ...)

The default columns (a new tracker): Type, Title, Output, FL (first line),
SL (second line: QC), QC need, Status, Priority, Risk, Due, Notes. A lead
or an administrator adds, renames, retypes, moves and deletes columns;
"what else he wants" is a column away.

Every change keeps who made it and when (the row's history), and bumps the
tracker's revision: the pages ask for the changes since the one they have
(every few seconds: several people edit at once). A cell changed by someone
else since it was read is a conflict: the change is refused, the page shows
the new value.

Values are read as a spreadsheet writes them (pasting from Excel, Google
Sheets or LibreOffice): numbers with separators, dates as 2024-05-31,
31/05/2024, 31.05.2024, 5/31/2024 (when the day says so), May 31 2024 or
Excel's day numbers; yes/no, x, TRUE; a user by their user name, name or
e-mail; an option whatever its case. A value that does not fit its column is
kept as text and flagged (the page marks it), never lost.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re

from . import accounts as A

TYPES = ("text", "number", "date", "select", "user", "check", "link", "output")
MAX_ROWS = 5000          # rows added (or imported) at once
MAX_NEW_COLUMNS = 60     # columns an import may add at once
KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


def _opt(value, color="", done=False):
    return {"value": value, "color": color, "done": bool(done)}


DEFAULT_COLUMNS = [
    ("type", "Type", "select", [_opt("Task", "teal"), _opt("Risk", "crimson"), _opt("QC", "violet"), _opt("Issue", "crimson"), _opt("Milestone", "mint")], 110),
    ("title", "Title", "text", [], 280),
    ("output", "Output", "output", [], 130),
    ("fl", "FL (first line)", "user", [], 150),
    ("sl", "SL (QC, second line)", "user", [], 150),
    ("qc", "QC need", "select", [_opt("Independent programming", "violet"), _opt("Code review", "teal"), _opt("Spot check", "mint"),
                                 _opt("None", "grey")], 190),
    ("status", "Status", "select", [_opt("Not started", "grey"), _opt("In progress", "teal"), _opt("Ready for QC", "violet"),
                                    _opt("In QC", "violet"), _opt("QC issues", "crimson"), _opt("Done", "mint", True),
                                    _opt("Blocked", "crimson")], 140),
    ("priority", "Priority", "select", [_opt("High", "crimson"), _opt("Medium", "violet"), _opt("Low", "mint")], 110),
    ("risk", "Risk", "select", [_opt("High", "crimson"), _opt("Medium", "violet"), _opt("Low", "mint")], 100),
    ("due", "Due", "date", [], 120),
    ("notes", "Notes", "text", [], 260),
]
COLORS = ("teal", "mint", "violet", "crimson", "grey")


# ---- the store ---------------------------------------------------------------------------------------

def _rev(s: A.Store) -> int:
    r = int(s.meta("tracker_rev", 0)) + 1
    s.set_meta("tracker_rev", r)
    return r


def rev(s: A.Store) -> int:
    return int(s.meta("tracker_rev", 0))


def ensure(s: A.Store) -> None:
    """A new tracker gets the default columns (once)."""
    if s.meta("tracker_ready", False):
        return
    with s.tx():
        if not s.db.execute("SELECT COUNT(*) FROM tracker_columns").fetchone()[0]:
            r = _rev(s)
            for k, (key, label, typ, opts, width) in enumerate(DEFAULT_COLUMNS):
                s.db.execute("INSERT INTO tracker_columns(key, label, type, options, width, position, rev) VALUES(?, ?, ?, ?, ?, ?, ?)",
                             (key, label, typ, json.dumps(opts), width, float(k + 1), r))
        s.set_meta("tracker_ready", True)


def _col(r) -> dict:
    return {"key": r["key"], "label": r["label"], "type": r["type"], "options": json.loads(r["options"] or "[]"), "width": r["width"],
            "position": r["position"], "deleted": bool(r["deleted"])}


def columns(s: A.Store, deleted: bool = False) -> list[dict]:
    ensure(s)
    rows = s.q("SELECT * FROM tracker_columns" + ("" if deleted else " WHERE deleted = 0") + " ORDER BY position")
    return [_col(r) for r in rows]


def _row(r) -> dict:
    return {"id": r["id"], "position": r["position"], "data": json.loads(r["data"] or "{}"), "created": r["created"],
            "created_by": r["created_by"], "updated": r["updated"], "updated_by": r["updated_by"], "rev": r["rev"], "deleted": bool(r["deleted"])}


def rows(s: A.Store, deleted: bool = False) -> list[dict]:
    ensure(s)
    return [_row(r) for r in s.q("SELECT * FROM tracker_rows" + ("" if deleted else " WHERE deleted = 0") + " ORDER BY position, id")]


def row(s: A.Store, rid: int) -> dict | None:
    r = s.q("SELECT * FROM tracker_rows WHERE id = ?", (rid,))
    return _row(r[0]) if r else None


def snapshot(s: A.Store, u: dict | None) -> dict:
    """What the tracker page needs: the columns, the rows, the revision, the users (for the user columns),
    who is asking and what they may do."""
    return {"columns": columns(s), "rows": rows(s), "rev": rev(s), "users": _user_list(s), "me": u, "can": rights(u, s)}


def _user_list(s: A.Store) -> list[dict]:
    return [{"username": x["username"], "name": x["name"], "role": x["role"], "active": x["active"]} for x in A.users(s)]


def changes(s: A.Store, since: int) -> dict:
    """The rows and columns changed since a revision (deleted ones included: the page removes them)."""
    ensure(s)
    rs = [_row(r) for r in s.q("SELECT * FROM tracker_rows WHERE rev > ? ORDER BY position, id", (int(since),))]
    cs = s.q("SELECT COUNT(*) AS n FROM tracker_columns WHERE rev > ?", (int(since),))[0]["n"]
    return {"rev": rev(s), "rows": rs, "columns": columns(s) if cs else None}


# ---- who is on the page: presence (in memory: it lasts as long as a page keeps saying it is there) -------

PRESENCE_TTL = 15.0  # seconds without a word: gone
_PRESENCE: dict[str, dict] = {}
_PRES_LOCK = __import__("threading").Lock()


def touch(client: str, u: dict | None, page: str = "tracker", cell: str | None = None, editing: bool = False,
          now: float | None = None) -> list[dict]:
    """A page says it is there (every few seconds, and when its selection moves): `client` is the page's own
    id (one per browser tab), `cell` "row:col" where its cursor is, `editing` whether it types in it. Returns
    the others on the same page (not this client), newest first."""
    import time as _t
    now = _t.time() if now is None else now
    client = str(client or "")[:64]
    if client:
        with _PRES_LOCK:
            _PRESENCE[client] = {"client": client, "user": _me(u), "name": (u or {}).get("name") or _me(u).title(),
                                 "page": str(page or "tracker")[:32], "cell": (str(cell)[:80] if cell else None),
                                 "editing": bool(editing) and bool(cell), "at": now}
    return present(page, client, now)


def present(page: str, but: str | None = None, now: float | None = None) -> list[dict]:
    import time as _t
    now = _t.time() if now is None else now
    with _PRES_LOCK:
        for k in [k for k, v in _PRESENCE.items() if now - v["at"] > PRESENCE_TTL]:
            del _PRESENCE[k]
        out = [dict(v, seconds=round(now - v["at"], 1)) for k, v in _PRESENCE.items() if v["page"] == page and k != but]
    return sorted(out, key=lambda v: -v["at"])


def online(now: float | None = None) -> list[dict]:
    """Everyone on a team page now (the header's count): one entry per user, their pages."""
    import time as _t
    now = _t.time() if now is None else now
    by: dict[str, dict] = {}
    with _PRES_LOCK:
        for v in _PRESENCE.values():
            if now - v["at"] <= PRESENCE_TTL:
                e = by.setdefault(v["user"], {"user": v["user"], "name": v["name"], "pages": set()})
                e["pages"].add(v["page"])
    return [dict(e, pages=sorted(e["pages"])) for e in sorted(by.values(), key=lambda e: e["name"])]


def rights(u: dict | None, s: A.Store) -> dict:
    open_ = u is None and A.count(s) == 0
    p = A.PERMS["admin"] if open_ else A.PERMS.get((u or {}).get("role"), set())
    return {"columns": "columns" in p, "rows": "rows" in p, "cells": "cells.any" in p or "cells.own" in p, "any": "cells.any" in p,
            "assign": "assign" in p, "read": "read" in p or open_}


def _me(u: dict | None) -> str:
    return (u or {}).get("username") or "anonymous"


def may_edit(u: dict | None, s: A.Store, r: dict, col: dict) -> bool:
    """A lead or an administrator: every cell. A programmer: the cells of the rows assigned to them (a user
    column names them), not the assignments. A viewer: none."""
    rt = rights(u, s)
    if rt["any"]:
        return True
    if not rt["cells"] or col["type"] == "user":
        return False
    me = _me(u).lower()
    users_cols = [c["key"] for c in columns(s) if c["type"] == "user"]
    return any(str(r["data"].get(k) or "").lower() == me for k in users_cols)


# ---- values: as a spreadsheet writes them ---------------------------------------------------------------

MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}


def parse_date(v) -> str | None:
    """A day from what people type or paste; None when it is not one."""
    if v is None:
        return None
    if isinstance(v, (dt.date, dt.datetime)):
        return v.strftime("%Y-%m-%d")
    t = str(v).strip()
    if not t:
        return None
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[T ].*)?", t)
    if m:
        y, mo, d = int(m[1]), int(m[2]), int(m[3])
        return _ymd(y, mo, d)
    m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})", t)
    if m:
        a, b, y = int(m[1]), int(m[2]), int(m[3])
        y = y + 2000 if y < 100 else y
        # day first (31/05/2024, 31.05.2024) unless the day cannot be first (5/31/2024)
        if a > 12 >= b:
            return _ymd(y, b, a)
        if b > 12 >= a:
            return _ymd(y, a, b)
        return _ymd(y, b, a)
    m = re.fullmatch(r"(\d{1,2})[ -]([A-Za-z]{3,9})\.?[ ,\-]*(\d{2,4})", t)  # 31 May 2024, 31-May-24
    if m and m[2][:3].lower() in MONTHS:
        y = int(m[3])
        return _ymd(y + 2000 if y < 100 else y, MONTHS[m[2][:3].lower()], int(m[1]))
    m = re.fullmatch(r"([A-Za-z]{3,9})\.? (\d{1,2}),? (\d{4})", t)  # May 31, 2024
    if m and m[1][:3].lower() in MONTHS:
        return _ymd(int(m[3]), MONTHS[m[1][:3].lower()], int(m[2]))
    m = re.fullmatch(r"\d{4,5}(?:\.0+)?", t)  # Excel's day number (1900 system)
    if m:
        n = int(float(t))
        if 20000 < n < 80000:
            return (dt.date(1899, 12, 30) + dt.timedelta(days=n)).isoformat()
    return None


def _ymd(y, m, d):
    try:
        return dt.date(y, m, d).isoformat()
    except ValueError:
        return None


def parse_number(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v
    t = str(v or "").strip().replace("\u00a0", "").replace(" ", "")
    if not t:
        return None
    pct = t.endswith("%")
    t = t.rstrip("%")
    if re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?", t):
        t = t.replace(",", "")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+(,\d+)?", t):
        t = t.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"-?\d+,\d+", t):
        t = t.replace(",", ".")
    try:
        x = float(t)
    except ValueError:
        return None
    x = x / 100 if pct else x
    return int(x) if x == int(x) and abs(x) < 1e15 and not pct else x


TRUE = {"yes", "y", "true", "1", "x", "\u2713", "\u2714", "done", "oui", "ja", "sim", "si"}
FALSE = {"no", "n", "false", "0", "", "-", "non", "nein", "nao", "não"}


def normalize(col: dict, value, users: list[dict]):
    """(the value to keep, a problem or None): a value read into its column's type."""
    if value is None:
        return None, None
    if isinstance(value, str):
        value = value.strip()
    if value == "":
        return None, None
    t = col["type"]
    if t == "number":
        x = parse_number(value)
        return (x, None) if x is not None else (str(value), f"not a number: {value}")
    if t == "date":
        d = parse_date(value)
        return (d, None) if d else (str(value), f"not a date: {value}")
    if t == "check":
        low = str(value).strip().lower()
        if low in TRUE or value is True:
            return True, None
        if low in FALSE or value is False:
            return False, None
        return str(value), f"not yes or no: {value}"
    if t == "select":
        low = str(value).lower()
        for o in col["options"]:
            if o["value"].lower() == low:
                return o["value"], None
        return str(value), f"not an option of {col['label']}: {value}"
    if t == "user":
        low = str(value).lower()
        for x in users:
            if low in (x["username"].lower(), (x.get("name") or "").lower(), (x.get("email") or "").lower()):
                return x["username"], None
        return str(value), f"no such user: {value}"
    if t == "link":
        v = str(value)
        if re.match(r"^(https?://|mailto:|/)", v):
            return v, None
        return v, f"not an address: {v}"
    if t == "output":
        return str(value).strip().upper() if re.fullmatch(r"[A-Za-z0-9_]+", str(value).strip()) else str(value), None
    return str(value)[:10000], None


def problems(s: A.Store) -> dict:
    """Every cell that does not fit its column: {row id: {column: problem}}."""
    us = _user_list(s) + [{"username": u["username"], "name": u["name"], "email": u["email"]} for u in A.users(s)]
    out: dict = {}
    cols = columns(s)
    for r in rows(s):
        for c in cols:
            v = r["data"].get(c["key"])
            if v is None:
                continue
            _, p = normalize(c, v if not isinstance(v, (bool, int, float)) or c["type"] in ("number", "check") else v, us)
            if p:
                out.setdefault(r["id"], {})[c["key"]] = p
    return out


# ---- changing it ----------------------------------------------------------------------------------------

def _history(s: A.Store, u: dict | None, rid, col, action, old, new):
    s.db.execute("INSERT INTO tracker_history(at, user, row_id, col, action, old, new) VALUES(?, ?, ?, ?, ?, ?, ?)",
                 (A.now(), _me(u), rid, col or "", action, None if old is None else json.dumps(old), None if new is None else json.dumps(new)))


def set_cells(s: A.Store, u: dict | None, cells: list[dict]) -> dict:
    """Cells changed: [{row, col, value, old?}]. `old`: the value the page read; if the cell has changed since
    (someone else), the change is a conflict (refused, the new value sent back). Returns {rev, rows, conflicts,
    refused, problems}."""
    if not rights(u, s)["cells"]:
        raise A.AccessError("Your role cannot change the tracker.")
    if len(cells) > 20000:
        raise A.AccessError("Too many cells at once (20,000 at most).", 400)
    cols = {c["key"]: c for c in columns(s)}
    us = [{"username": x["username"], "name": x["name"], "email": x["email"]} for x in A.users(s)]
    touched, conflicts, refused, probs = {}, [], [], []
    with s.tx():
        r = _rev(s)
        for ch in cells:
            rid, key = ch.get("row"), ch.get("col")
            col = cols.get(key)
            cur = row(s, int(rid)) if isinstance(rid, (int, str)) and str(rid).isdigit() else None
            if col is None or cur is None or cur["deleted"]:
                refused.append({"row": rid, "col": key, "why": "no such row or column"})
                continue
            before = cur["data"].get(key)
            if normalize(col, ch.get("value"), us)[0] == before:
                continue  # nothing to change (a pasted or imported row as it is): neither refused nor logged
            if not may_edit(u, s, cur, col):
                refused.append({"row": rid, "col": key, "why": "your role cannot change this cell"})
                continue
            if "old" in ch and ch["old"] != before and not (ch["old"] in (None, "") and before in (None, "")):
                conflicts.append({"row": cur["id"], "col": key, "value": before, "by": cur["updated_by"], "at": cur["updated"]})
                continue
            value, p = normalize(col, ch.get("value"), us)
            if p:
                probs.append({"row": cur["id"], "col": key, "problem": p})
            if value == before:
                continue
            data = dict(cur["data"])
            if value is None:
                data.pop(key, None)
            else:
                data[key] = value
            s.db.execute("UPDATE tracker_rows SET data = ?, updated = ?, updated_by = ?, rev = ? WHERE id = ?",
                         (json.dumps(data), A.now(), _me(u), r, cur["id"]))
            _history(s, u, cur["id"], key, "set", before, value)
            touched[cur["id"]] = True
    if touched:
        A.log(s, _me(u), "tracker.cells", "", {"rows": len(touched), "cells": len(cells) - len(conflicts) - len(refused)})
    if conflicts:  # the edit that did not win is in the log too: who tried what, over whose value
        A.log(s, _me(u), "tracker.conflict", "", {"cells": [{"row": c["row"], "col": c["col"], "kept": c["value"], "by": c["by"],
                                                              "tried": next((ch.get("value") for ch in cells if str(ch.get("row")) == str(c["row"])
                                                                             and ch.get("col") == c["col"]), None)} for c in conflicts[:50]]})
    # the rows changed, and those of a conflict (their value now, to be seen)
    back = list(touched) + [c["row"] for c in conflicts if c["row"] not in touched]
    return {"rev": rev(s), "rows": [row(s, i) for i in dict.fromkeys(back)], "conflicts": conflicts, "refused": refused,
            "problems": probs}


def add_rows(s: A.Store, u: dict | None, items: list[dict], after: int | None = None) -> dict:
    """New rows (each {column key: value}); after a row, else at the end."""
    if not rights(u, s)["rows"]:
        raise A.AccessError("Your role cannot add rows to the tracker (a lead or an administrator can).")
    if len(items) > MAX_ROWS:
        raise A.AccessError(f"Too many rows at once ({MAX_ROWS:,} at most).", 400)
    cols = {c["key"]: c for c in columns(s)}
    us = [{"username": x["username"], "name": x["name"], "email": x["email"]} for x in A.users(s)]
    made, probs = [], []
    with s.tx():
        r = _rev(s)
        positions = [x[0] for x in s.db.execute("SELECT position FROM tracker_rows WHERE deleted = 0 ORDER BY position").fetchall()]
        if after is not None:
            ap = s.db.execute("SELECT position FROM tracker_rows WHERE id = ?", (after,)).fetchone()
            start = ap[0] if ap else (positions[-1] if positions else 0.0)
            nxt = [p for p in positions if p > start]
            end = nxt[0] if nxt else start + len(items) + 1
        else:
            start = positions[-1] if positions else 0.0
            end = start + len(items) + 1
        step = (end - start) / (len(items) + 1)
        for k, item in enumerate(items):
            data = {}
            for key, v in (item or {}).items():
                if key not in cols:
                    continue
                val, p = normalize(cols[key], v, us)
                if val is not None:
                    data[key] = val
                if p:
                    probs.append({"index": k, "col": key, "problem": p})
            t = A.now()
            cur = s.db.execute("INSERT INTO tracker_rows(position, data, created, created_by, updated, updated_by, rev) VALUES(?, ?, ?, ?, ?, ?, ?)",
                               (start + step * (k + 1), json.dumps(data), t, _me(u), t, _me(u), r))
            _history(s, u, cur.lastrowid, "", "add", None, data)
            made.append(cur.lastrowid)
    A.log(s, _me(u), "tracker.rows.add", "", {"rows": len(made)})
    return {"rev": rev(s), "rows": [row(s, i) for i in made], "problems": probs}


def delete_rows(s: A.Store, u: dict | None, ids: list[int]) -> dict:
    if not rights(u, s)["rows"]:
        raise A.AccessError("Your role cannot delete rows of the tracker.")
    gone = []
    with s.tx():
        r = _rev(s)
        for i in ids:
            cur = row(s, int(i))
            if cur is None or cur["deleted"]:
                continue
            s.db.execute("UPDATE tracker_rows SET deleted = 1, rev = ?, updated = ?, updated_by = ? WHERE id = ?", (r, A.now(), _me(u), cur["id"]))
            _history(s, u, cur["id"], "", "delete", cur["data"], None)
            gone.append(cur["id"])
    A.log(s, _me(u), "tracker.rows.delete", "", {"rows": gone})
    return {"rev": rev(s), "rows": [row(s, i) for i in gone]}


def restore_rows(s: A.Store, u: dict | None, ids: list[int]) -> dict:
    if not rights(u, s)["rows"]:
        raise A.AccessError("Your role cannot restore rows of the tracker.")
    back = []
    with s.tx():
        r = _rev(s)
        for i in ids:
            cur = row(s, int(i))
            if cur is None or not cur["deleted"]:
                continue
            s.db.execute("UPDATE tracker_rows SET deleted = 0, rev = ?, updated = ?, updated_by = ? WHERE id = ?", (r, A.now(), _me(u), cur["id"]))
            _history(s, u, cur["id"], "", "restore", None, cur["data"])
            back.append(cur["id"])
    A.log(s, _me(u), "tracker.rows.restore", "", {"rows": back})
    return {"rev": rev(s), "rows": [row(s, i) for i in back]}


def move_row(s: A.Store, u: dict | None, rid: int, before: int | None) -> dict:
    """A row moved before another (None: to the end)."""
    if not rights(u, s)["rows"]:
        raise A.AccessError("Your role cannot move rows of the tracker.")
    with s.tx():
        r = _rev(s)
        pos = [(x[0], x[1]) for x in s.db.execute("SELECT id, position FROM tracker_rows WHERE deleted = 0 AND id != ? ORDER BY position", (rid,))]
        if before is None:
            p = (pos[-1][1] + 1) if pos else 1.0
        else:
            k = next((i for i, (x, _) in enumerate(pos) if x == before), None)
            if k is None:
                raise A.AccessError("No such row.", 404)
            p = (pos[k - 1][1] + pos[k][1]) / 2 if k else pos[k][1] - 1
        s.db.execute("UPDATE tracker_rows SET position = ?, rev = ? WHERE id = ?", (p, r, rid))
    return {"rev": rev(s), "rows": [row(s, rid)]}


def _new_key(s: A.Store, label: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:30] or "column"
    if not base[0].isalpha():
        base = "c_" + base
    have = {c["key"] for c in columns(s, deleted=True)}
    key, k = base, 2
    while key in have:
        key, k = f"{base}_{k}", k + 1
    return key


def _clean_options(opts) -> list[dict]:
    out, seen = [], set()
    for o in opts or []:
        if isinstance(o, str):
            o = {"value": o}
        v = str(o.get("value", "")).strip()
        if not v or v.lower() in seen:
            continue
        seen.add(v.lower())
        out.append({"value": v[:80], "color": o.get("color") if o.get("color") in COLORS else "", "done": bool(o.get("done"))})
    return out


def add_column(s: A.Store, u: dict | None, label: str, typ: str = "text", options=None, width: int = 160, after: str | None = None) -> dict:
    if not rights(u, s)["columns"]:
        raise A.AccessError("Your role cannot change the tracker's columns (a lead or an administrator can).")
    label = (label or "").strip()
    if not label:
        raise A.AccessError("A column has a name.", 400)
    if typ not in TYPES:
        raise A.AccessError(f"A column's type is one of {', '.join(TYPES)}.", 400)
    if any(c["label"].lower() == label.lower() for c in columns(s)):
        raise A.AccessError(f"There is a column {label} already.", 400)
    key = _new_key(s, label)
    cols = columns(s)
    if after:
        k = next((i for i, c in enumerate(cols) if c["key"] == after), len(cols) - 1)
        nxt = cols[k + 1]["position"] if k + 1 < len(cols) else cols[k]["position"] + 2
        pos = (cols[k]["position"] + nxt) / 2
    else:
        pos = (cols[-1]["position"] + 1) if cols else 1.0
    with s.tx():
        r = _rev(s)
        s.db.execute("INSERT INTO tracker_columns(key, label, type, options, width, position, rev) VALUES(?, ?, ?, ?, ?, ?, ?)",
                     (key, label[:80], typ, json.dumps(_clean_options(options)), max(60, min(int(width or 160), 800)), pos, r))
        _history(s, u, None, key, "column.add", None, {"label": label, "type": typ})
    A.log(s, _me(u), "tracker.column.add", label, {"type": typ})
    return {"rev": rev(s), "columns": columns(s), "key": key}


def update_column(s: A.Store, u: dict | None, key: str, **kw) -> dict:
    if not rights(u, s)["columns"]:
        raise A.AccessError("Your role cannot change the tracker's columns.")
    cols = {c["key"]: c for c in columns(s)}
    if key not in cols:
        raise A.AccessError("No such column.", 404)
    c = cols[key]
    fields = {}
    if "label" in kw:
        lab = str(kw["label"] or "").strip()
        if not lab:
            raise A.AccessError("A column has a name.", 400)
        if any(o["label"].lower() == lab.lower() and o["key"] != key for o in cols.values()):
            raise A.AccessError(f"There is a column {lab} already.", 400)
        fields["label"] = lab[:80]
    if "type" in kw:
        if kw["type"] not in TYPES:
            raise A.AccessError(f"A column's type is one of {', '.join(TYPES)}.", 400)
        fields["type"] = kw["type"]
    if "options" in kw:
        fields["options"] = json.dumps(_clean_options(kw["options"]))
    if "width" in kw:
        fields["width"] = max(60, min(int(kw["width"]), 800))
    if "position" in kw:
        fields["position"] = float(kw["position"])
    if not fields:
        return {"rev": rev(s), "columns": columns(s)}
    with s.tx():
        r = _rev(s)
        s.db.execute("UPDATE tracker_columns SET " + ", ".join(f"{k} = ?" for k in fields) + ", rev = ? WHERE key = ?", (*fields.values(), r, key))
        _history(s, u, None, key, "column.update", {k: c.get(k) for k in fields}, {k: (json.loads(v) if k == "options" else v) for k, v in fields.items()})
        # a new type: the values are read again into it (a problem is flagged, nothing is lost)
        if "type" in fields and fields["type"] != c["type"] or "options" in fields:
            newc = _col(s.db.execute("SELECT * FROM tracker_columns WHERE key = ?", (key,)).fetchone())
            us = [{"username": x["username"], "name": x["name"], "email": x["email"]} for x in A.users(s)]
            for rr in rows(s):
                v = rr["data"].get(key)
                if v is None:
                    continue
                nv, _ = normalize(newc, v if not isinstance(v, bool) else ("yes" if v else "no"), us)
                if nv != v:
                    data = dict(rr["data"])
                    data[key] = nv
                    s.db.execute("UPDATE tracker_rows SET data = ?, rev = ? WHERE id = ?", (json.dumps(data), r, rr["id"]))
    A.log(s, _me(u), "tracker.column.update", c["label"], {k: v for k, v in fields.items() if k != "options"})
    return {"rev": rev(s), "columns": columns(s)}


def move_column(s: A.Store, u: dict | None, key: str, before: str | None) -> dict:
    cols = columns(s)
    others = [c for c in cols if c["key"] != key]
    if before is None:
        pos = others[-1]["position"] + 1 if others else 1.0
    else:
        k = next((i for i, c in enumerate(others) if c["key"] == before), None)
        if k is None:
            raise A.AccessError("No such column.", 404)
        pos = (others[k - 1]["position"] + others[k]["position"]) / 2 if k else others[k]["position"] - 1
    return update_column(s, u, key, position=pos)


def delete_column(s: A.Store, u: dict | None, key: str) -> dict:
    """A column deleted: hidden with its values (restorable from the history's side, never lost)."""
    if not rights(u, s)["columns"]:
        raise A.AccessError("Your role cannot change the tracker's columns.")
    c = next((c for c in columns(s) if c["key"] == key), None)
    if c is None:
        raise A.AccessError("No such column.", 404)
    if key == "title":
        raise A.AccessError("The Title column names the rows (the dashboard's lists, the history): rename it instead.", 400)
    with s.tx():
        r = _rev(s)
        s.db.execute("UPDATE tracker_columns SET deleted = 1, rev = ? WHERE key = ?", (r, key))
        _history(s, u, None, key, "column.delete", {"label": c["label"]}, None)
    A.log(s, _me(u), "tracker.column.delete", c["label"])
    return {"rev": rev(s), "columns": columns(s)}


def restore_column(s: A.Store, u: dict | None, key: str) -> dict:
    if not rights(u, s)["columns"]:
        raise A.AccessError("Your role cannot change the tracker's columns.")
    with s.tx():
        r = _rev(s)
        s.db.execute("UPDATE tracker_columns SET deleted = 0, rev = ? WHERE key = ?", (r, key))
    return {"rev": rev(s), "columns": columns(s)}


def history(s: A.Store, rid: int | None = None, limit: int = 200) -> list[dict]:
    sql = "SELECT * FROM tracker_history" + (" WHERE row_id = ?" if rid is not None else "") + " ORDER BY id DESC LIMIT ?"
    args = ((rid,) if rid is not None else ()) + (max(1, min(int(limit), 5000)),)
    out = []
    for r in s.q(sql, args):
        d = dict(r)
        d["old"] = json.loads(d["old"]) if d["old"] is not None else None
        d["new"] = json.loads(d["new"]) if d["new"] is not None else None
        out.append(d)
    return out


# ---- a spreadsheet in: pasted cells, a CSV or Excel file -------------------------------------------------

def parse_table(text: str) -> list[list[str]]:
    """Pasted or read text as rows of cells: tab-separated (what spreadsheets copy), else CSV or semicolons."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        return []
    first = text.split("\n", 1)[0]
    delim = "\t" if "\t" in text else (";" if first.count(";") > first.count(",") else ",")
    rows_ = list(csv.reader(io.StringIO(text), delimiter=delim))
    while rows_ and not any(c.strip() for c in rows_[-1]):
        rows_.pop()
    return rows_


def read_xlsx(data: bytes) -> list[list[str]]:
    """The first sheet's cells (dates as YYYY-MM-DD); ValueError when it is not an Excel workbook."""
    import zipfile
    import openpyxl
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except (zipfile.BadZipFile, KeyError, OSError, ValueError) as e:
        raise ValueError(f"not an Excel workbook (.xlsx): {type(e).__name__}") from None
    if not wb.worksheets:
        raise ValueError("the workbook has no sheet")
    ws = wb.worksheets[0]
    out = []
    for r in ws.iter_rows(values_only=True):
        if len(out) > MAX_ROWS + 1:
            raise ValueError(f"too many rows ({MAX_ROWS:,} at most at once)")
        out.append(["" if v is None else (v.strftime("%Y-%m-%d") if isinstance(v, (dt.date, dt.datetime)) else str(v)) for v in r])
    while out and not any(str(c).strip() for c in out[-1]):
        out.pop()
    return out


def _norm_label(x: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(x).lower())


ALIASES = {"fl": ["firstline", "firstlineprogrammer", "programmer", "primary", "owner", "developer", "1stline", "flprogrammer"],
           "sl": ["secondline", "qcprogrammer", "qc", "validator", "reviewer", "2ndline", "slprogrammer", "qcer"],
           "qc": ["qcneed", "qclevel", "qcmethod", "validation", "validationlevel", "qctype"],
           "title": ["task", "name", "description", "activity", "item", "deliverable"],
           "due": ["duedate", "deadline", "date", "targetdate"],
           "output": ["outputid", "tlg", "tlgid", "tableid", "program", "templateid"],
           "status": ["state", "progress"], "notes": ["comments", "comment", "remarks"], "risk": ["risklevel", "riskscore"],
           "type": ["category", "kind"], "priority": ["prio"]}


def match_header(cols: list[dict], header: list[str]) -> dict:
    """{index of the pasted column: column key} by label, key or a usual alias (FL: "Programmer", SL: "QC", ...)."""
    out = {}
    taken = set()
    for i, h in enumerate(header):
        n = _norm_label(h)
        if not n:
            continue
        hit = next((c["key"] for c in cols if c["key"] not in taken and (_norm_label(c["label"]) == n or c["key"] == n)), None)
        if hit is None:
            hit = next((c["key"] for c in cols if c["key"] not in taken and n in ALIASES.get(c["key"], [])), None)
        if hit is None:
            hit = next((c["key"] for c in cols if c["key"] not in taken and _norm_label(c["label"]).startswith(n) and len(n) >= 3), None)
        if hit:
            out[i] = hit
            taken.add(hit)
    return out


def looks_like_header(cols: list[dict], first: list[str]) -> bool:
    """A first pasted row that names columns (at least half of its filled cells, and two of them, or its only
    one, match a column's name or an alias) is a header."""
    m = match_header(cols, first)
    filled = [c for c in first if str(c).strip()]
    return bool(filled) and len(m) >= max(1, min(2, len(filled))) and len(m) >= len(filled) / 2


def guess_type(values: list[str]) -> str:
    """A new column's type from its pasted values."""
    vs = [v for v in values if str(v).strip()]
    if not vs:
        return "text"
    if all(parse_date(v) for v in vs) and not all(re.fullmatch(r"\d+", str(v).strip()) for v in vs):
        return "date"
    if all(parse_number(v) is not None for v in vs):
        return "number"
    low = {str(v).strip().lower() for v in vs}
    if low <= (TRUE | FALSE) and len(low) <= 3:
        return "check"
    if len(low) <= max(6, len(vs) // 4) and all(len(str(v)) <= 40 for v in vs):
        return "select"
    return "text"


def _fit(col: dict, values: list[str], us: list[dict]) -> float:
    vs = [v for v in values if str(v).strip()]
    if not vs:
        return 1.0
    return sum(1 for v in vs if normalize(col, v, us)[1] is None) / len(vs)


def _refine(cols: list[dict], head: list[str], body: list[list[str]], m: dict, s: A.Store) -> dict:
    """A header that names two columns ("QC": the QC need, or the QC programmer): the one its values fit."""
    us = [{"username": x["username"], "name": x["name"], "email": x["email"]} for x in A.users(s)]
    by = {c["key"]: c for c in cols}
    taken = set(m.values())
    out = dict(m)
    for i, key in m.items():
        vals = [r[i] for r in body if i < len(r)]
        if _fit(by[key], vals, us) >= 0.5:
            continue
        n = _norm_label(head[i])
        best = None
        for c in cols:
            if c["key"] in taken or n not in ALIASES.get(c["key"], []) + [_norm_label(c["label"]), c["key"]]:
                continue
            f = _fit(c, vals, us)
            if f >= 0.8 and (best is None or f > best[0]):
                best = (f, c["key"])
        if best:
            taken.discard(key)
            taken.add(best[1])
            out[i] = best[1]
    return out


def import_table(s: A.Store, u: dict | None, table: list[list[str]], header: bool | None = None, create: bool = True,
                 mapping: dict | None = None, dry: bool = False) -> dict:
    """A spreadsheet's rows in the tracker, as new rows. The first row is a header when it names columns (or
    `header`); its columns map by name (and aliases); those it does not know become new columns (`create`, a
    lead or an administrator: their types guessed from the values). `dry`: what would happen, nothing done.

    The tracker's own export comes back in: its "#" column names the rows, which are updated (not added
    again); its "Updated" and "Updated by" columns are the host's, left out."""
    if not isinstance(table, list) or not all(isinstance(r, (list, tuple)) for r in table):
        raise A.AccessError("A table is a list of rows, each a list of cells.", 400)
    table = [list(map(lambda c: "" if c is None else str(c), r)) for r in table if any(str(c or "").strip() for c in r)]
    if len(table) > MAX_ROWS + 1:
        raise A.AccessError(f"Too many rows at once ({MAX_ROWS:,} at most).", 400)
    if not table:
        return {"added": 0, "columns": [], "mapping": {}, "rows": [], "problems": [], "new_columns": []}
    cols = columns(s)
    has_header = looks_like_header(cols, table[0]) if header is None else bool(header)
    head = table[0] if has_header else []
    body = table[1:] if has_header else table
    width = max(len(r) for r in table)
    if mapping is not None:
        m = {int(k): v for k, v in mapping.items() if v}
    elif has_header:
        m = _refine(cols, head, body, match_header(cols, head), s)
    else:
        # no header: the pasted columns in the tracker's order (the ones people see)
        m = {i: c["key"] for i, c in enumerate(cols[:width])}
    # the export's own columns: "#" (the row), "Updated", "Updated by" (the host's)
    meta = {i: _norm_label(h) or "#" for i, h in enumerate(head) if str(h).strip() == "#" or _norm_label(h) in ("updated", "updatedby")}
    id_col = next((i for i, k in meta.items() if k == "#"), None)
    for i in meta:
        m.pop(i, None)
    existing = {}
    if id_col is not None:
        ids = {int(r[id_col]) for r in body if id_col < len(r) and str(r[id_col]).strip().isdigit()}
        existing = {x["id"]: x for x in rows(s) if x["id"] in ids}
    is_update = [id_col is not None and id_col < len(r) and str(r[id_col]).strip().isdigit() and int(r[id_col]) in existing
                 for r in body]
    new_cols = []
    if has_header and create and mapping is None:
        for i, h in enumerate(head):
            if i in m or i in meta or not str(h).strip():
                continue
            new_cols.append({"index": i, "label": str(h).strip(), "type": guess_type([r[i] if i < len(r) else "" for r in body])})
        # a name twice (in the table, or a column's the header did not map): "Notes", "Notes (2)"
        seen = {c["label"].lower() for c in cols}
        for nc in new_cols:
            base, k = nc["label"][:120], 2
            while nc["label"].lower() in seen:
                nc["label"], k = f"{base} ({k})", k + 1
            seen.add(nc["label"].lower())
        if len(new_cols) > MAX_NEW_COLUMNS:
            raise A.AccessError(f"The table has {len(new_cols)} columns the tracker lacks ({MAX_NEW_COLUMNS} at most at once): "
                                "is its first row the header?", 400)
    n_upd = sum(is_update)
    if dry:
        return {"header": has_header, "mapping": {str(k): v for k, v in m.items()}, "new_columns": new_cols,
                "added": len(body) - n_upd, "updated": n_upd, "labels": {c["key"]: c["label"] for c in cols}}
    if new_cols:
        if not rights(u, s)["columns"]:
            raise A.AccessError("The pasted table has columns the tracker does not have, and your role cannot add columns.")
        for nc in new_cols:
            vals = [r[nc["index"]] for r in body if nc["index"] < len(r)]
            opts = sorted({v.strip() for v in vals if v.strip()}) if nc["type"] == "select" else None
            res = add_column(s, u, nc["label"], nc["type"], options=opts)
            m[nc["index"]] = res["key"]
    items = [{m[i]: r[i] for i in m if i < len(r)} for r, upd in zip(body, is_update) if not upd]
    res = add_rows(s, u, items) if items else {"rows": [], "problems": []}
    # the rows it names: their cells set (an empty cell empties it; unchanged ones stay as they are)
    changed, refused = [], []
    if n_upd:
        cells = []
        for r, upd in zip(body, is_update):
            if upd:
                rid = int(r[id_col])
                cells += [{"row": rid, "col": m[i], "value": r[i] if i < len(r) and r[i].strip() else None} for i in m]
        out = set_cells(s, u, cells)
        changed, refused = out["rows"], out["refused"]
    A.log(s, _me(u), "tracker.import", "", {"rows": len(items), "updated": n_upd, "new_columns": [c["label"] for c in new_cols]})
    return {"added": len(items), "updated": n_upd, "changed": changed, "refused": refused, "header": has_header,
            "mapping": {str(k): v for k, v in m.items()}, "new_columns": new_cols, "rows": res["rows"],
            "problems": res["problems"], "columns": columns(s), "rev": rev(s)}


# ---- the offline page: a copy of the tracker, and its changes back, card by card --------------------------

SNAPSHOT_FORMAT = "zeal-tracker/1"
CHANGES_FORMAT = "zeal-tracker-changes/1"


def offline_snapshot(s: A.Store) -> dict:
    """The tracker for the offline page (python -m zeal offline reads it from the database; the host exports it
    as JSON): the columns, the rows, the people's names (no e-mail, no password), the revision, the dashboard."""
    return {"format": SNAPSHOT_FORMAT, "rev": rev(s), "exported": A.now(), "columns": columns(s), "rows": rows(s),
            "users": [{"username": x["username"], "name": x["name"], "role": x["role"], "active": x["active"]} for x in A.users(s)],
            "dashboard": dashboard(s)}


def _last_change(s: A.Store, rid: int, key: str) -> dict:
    h = s.q("SELECT at, user FROM tracker_history WHERE row_id = ? AND col = ? AND action = 'set' ORDER BY id DESC LIMIT 1", (rid, key))
    return {"by": h[0]["user"], "at": h[0]["at"]} if h else {}


def _changeset(cs) -> list[dict]:
    if not isinstance(cs, dict) or cs.get("format") != CHANGES_FORMAT or not isinstance(cs.get("changes"), list):
        raise A.AccessError(f"Not a file of the offline page's changes (format {CHANGES_FORMAT}).", 400)
    if len(cs["changes"]) > MAX_ROWS:
        raise A.AccessError(f"Too many changes at once ({MAX_ROWS:,} at most).", 400)
    out = []
    for i, ch in enumerate(cs["changes"]):
        if not isinstance(ch, dict) or ch.get("kind") not in ("cell", "row"):
            raise A.AccessError(f"Change {i + 1} is neither a cell nor a row.", 400)
        out.append(dict(ch, id=str(i)))
    return out


def sync_plan(s: A.Store, u: dict | None, cs: dict) -> dict:
    """The offline page's changes as cards, one per change: A, the offline value; B, the host's now. A cell the
    host changed since the offline copy was made (its value is no longer the one the copy had) is a conflict:
    nobody chose for you. A cell whose two values agree needs no choice."""
    changes = _changeset(cs)
    cols = {c["key"]: c for c in columns(s)}
    us = [{"username": x["username"], "name": x["name"], "email": x["email"]} for x in A.users(s)]
    cards = []
    for ch in changes:
        if ch["kind"] == "row":
            data = {k: v for k, v in (ch.get("data") or {}).items() if k in cols}
            cards.append({"id": ch["id"], "kind": "row", "title": str(data.get("title") or "(no title)"),
                          "a": {"value": data, "by": ch.get("by"), "at": ch.get("at")}, "b": None, "conflict": False,
                          "same": False, "choice": "A", "may": rights(u, s)["rows"]})
            continue
        rid, key = ch.get("row"), ch.get("col")
        cur = row(s, int(rid)) if str(rid).lstrip("-").isdigit() else None
        col = cols.get(key)
        card = {"id": ch["id"], "kind": "cell", "row": rid, "col": key, "label": col["label"] if col else key,
                "title": (cur or {}).get("data", {}).get("title", "") if cur else "",
                "a": {"value": ch.get("value"), "by": ch.get("by"), "at": ch.get("at")}}
        if cur is None or cur["deleted"] or col is None:
            card.update(b=None, conflict=True, same=False, choice="B", may=False,
                        why="the row or the column is no longer on the host")
            cards.append(card)
            continue
        host = cur["data"].get(key)
        a_norm = normalize(col, ch.get("value"), us)[0]
        old_norm = normalize(col, ch.get("old"), us)[0]
        conflict = old_norm != host and not (old_norm in (None, "") and host in (None, ""))
        same = a_norm == host
        card.update(b=dict({"value": host}, **_last_change(s, cur["id"], key)), conflict=conflict and not same, same=same,
                    choice="B" if same else (None if conflict else "A"), may=may_edit(u, s, cur, col))
        cards.append(card)
    return {"cards": cards, "base_rev": cs.get("base_rev"), "host_rev": rev(s),
            "counts": {"cells": sum(1 for c in cards if c["kind"] == "cell"), "rows": sum(1 for c in cards if c["kind"] == "row"),
                       "conflicts": sum(1 for c in cards if c.get("conflict")), "same": sum(1 for c in cards if c.get("same"))}}


def sync_apply(s: A.Store, u: dict | None, cs: dict, choices: dict) -> dict:
    """What was chosen: A (the offline value) is written over the host's, B (the host's) is kept. A conflict
    left without a choice keeps the host's. Every change written is in the history under who applied it."""
    plan = {c["id"]: c for c in sync_plan(s, u, cs)["cards"]}
    choices = {str(k): v for k, v in (choices or {}).items()}
    cells, new_rows, kept = [], [], 0
    for cid, card in plan.items():
        pick = choices.get(cid, card.get("choice"))
        if pick != "A" or card.get("same"):
            kept += 1
            continue
        if card["kind"] == "row":
            new_rows.append(card["a"]["value"])
        elif card.get("b") is not None:
            cells.append({"row": int(card["row"]), "col": card["col"], "value": card["a"]["value"], "old": card["b"]["value"]})
    res = set_cells(s, u, cells) if cells else {"rows": [], "refused": [], "conflicts": [], "problems": []}
    added = add_rows(s, u, new_rows) if new_rows else {"rows": [], "problems": []}
    A.log(s, _me(u), "tracker.sync", "", {"cells": len(cells) - len(res["refused"]) - len(res["conflicts"]),
                                         "rows": len(added["rows"]), "kept": kept})
    return {"written": len(cells) - len(res["refused"]) - len(res["conflicts"]), "added": len(added["rows"]), "kept": kept,
            "refused": res["refused"], "conflicts": res["conflicts"], "problems": res["problems"] + added["problems"],
            "rows": res["rows"] + added["rows"], "rev": rev(s)}


def export(s: A.Store, fmt: str = "csv") -> tuple[bytes, str, str]:
    """(the file, its media type, its name): the tracker as CSV or Excel, with its history sheet in Excel; JSON:
    the copy the offline page reads (offline_snapshot())."""
    if fmt == "json":
        return (json.dumps(offline_snapshot(s), default=str, ensure_ascii=False).encode("utf-8"), "application/json",
                "zeal-tracker.json")
    if fmt not in ("csv", "xlsx"):
        raise ValueError(f"the tracker exports as csv, xlsx or json, not {fmt}")
    cols = columns(s)
    rs = rows(s)
    head = ["#"] + [c["label"] for c in cols] + ["Updated", "Updated by"]
    body = [[r["id"]] + [_cell_text(r["data"].get(c["key"])) for c in cols] + [r["updated"], r["updated_by"]] for r in rs]
    if fmt == "xlsx":
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Tracker"
        ws.append(head)
        for b in body:
            ws.append(b)
        hs = wb.create_sheet("History")
        hs.append(["When", "Who", "Row", "Column", "Action", "Before", "After"])
        for h in history(s, limit=5000):
            hs.append([h["at"], h["user"], h["row_id"], h["col"], h["action"], json.dumps(h["old"]), json.dumps(h["new"])])
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "zeal-tracker.xlsx"
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(head)
    w.writerows(body)
    return buf.getvalue().encode("utf-8-sig"), "text/csv; charset=utf-8", "zeal-tracker.csv"


def _cell_text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "yes" if v else "no"
    return str(v)


# ---- the dashboard ------------------------------------------------------------------------------------------

def dashboard(s: A.Store, today: dt.date | None = None, me: str | None = None) -> dict:
    """Counts from the tracker: by status, type, QC need, priority, risk; each person's load as FL and SL (by
    status); what is late, due this week, waiting for QC; progress over time (rows done by day, from the
    history); a 'risk matrix' (risk by priority). Built from the columns there are (a column removed: its
    chart goes)."""
    today = today or dt.date.today()
    cols = {c["key"]: c for c in columns(s)}
    rs = rows(s)

    def done_values(key="status"):
        c = cols.get(key)
        return {o["value"] for o in (c or {}).get("options", []) if o.get("done")}
    done = done_values()

    def is_done(r):
        return r["data"].get("status") in done

    def count_by(key):
        c = cols.get(key)
        if not c:
            return None
        order = [o["value"] for o in c.get("options", [])] if c["type"] == "select" else []
        counts: dict = {}
        for r in rs:
            v = r["data"].get(key)
            counts[v if v not in (None, "") else "(empty)"] = counts.get(v if v not in (None, "") else "(empty)", 0) + 1
        keys = [o for o in order if o in counts] + sorted([k for k in counts if k not in order and k != "(empty)"], key=str) + (["(empty)"] if "(empty)" in counts else [])
        colors = {o["value"]: o.get("color", "") for o in c.get("options", [])}
        return {"key": key, "label": c["label"], "items": [{"value": k, "n": counts[k], "color": colors.get(k, "")} for k in keys]}

    def due_of(r):
        return parse_date(r["data"].get("due")) if "due" in cols else None
    late = [r for r in rs if not is_done(r) and due_of(r) and due_of(r) < today.isoformat()]
    week = [r for r in rs if not is_done(r) and due_of(r) and today.isoformat() <= due_of(r) <= (today + dt.timedelta(days=7)).isoformat()]
    waiting_qc = [r for r in rs if str(r["data"].get("status", "")).lower() in ("ready for qc", "in qc")]
    load = []
    user_cols = [c for c in cols.values() if c["type"] == "user"]
    status_order = [o["value"] for o in cols.get("status", {}).get("options", [])]
    people = sorted({str(r["data"].get(c["key"])) for r in rs for c in user_cols if r["data"].get(c["key"])})
    for p in people:
        entry = {"user": p, "by": {}}
        for c in user_cols:
            mine = [r for r in rs if r["data"].get(c["key"]) == p]
            entry["by"][c["key"]] = {"total": len(mine), "open": sum(1 for r in mine if not is_done(r)),
                                     "status": {st: sum(1 for r in mine if r["data"].get("status") == st) for st in status_order if any(r["data"].get("status") == st for r in mine)}}
        load.append(entry)
    # progress: rows reaching a done status, by day (from the history)
    by_day: dict = {}
    for h in reversed(history(s, limit=5000)):
        if h["col"] == "status" and h["action"] == "set" and h["new"] in done and h["old"] not in done:
            d = h["at"][:10]
            by_day[d] = by_day.get(d, 0) + 1
    progress, total = [], 0
    for d in sorted(by_day):
        total += by_day[d]
        progress.append({"day": d, "done": by_day[d], "cumulative": total})
    matrix = None
    if "risk" in cols and "priority" in cols:
        rv = [o["value"] for o in cols["risk"]["options"]]
        pv = [o["value"] for o in cols["priority"]["options"]]
        matrix = {"rows": rv, "cols": pv, "cells": [[sum(1 for r in rs if r["data"].get("risk") == a and r["data"].get("priority") == b and not is_done(r)) for b in pv] for a in rv]}
    brief = lambda r: {"id": r["id"], "title": r["data"].get("title", ""), "due": due_of(r), "status": r["data"].get("status"),  # noqa: E731
                       "fl": r["data"].get("fl"), "sl": r["data"].get("sl"), "type": r["data"].get("type")}
    mine = [brief(r) for r in rs if me and any(r["data"].get(c["key"]) == me for c in user_cols) and not is_done(r)]
    n = len(rs)
    ndone = sum(1 for r in rs if is_done(r))
    return {
        "total": n, "done": ndone, "percent": round(100 * ndone / n, 1) if n else 0.0, "open": n - ndone,
        "late": [brief(r) for r in sorted(late, key=due_of)], "week": [brief(r) for r in sorted(week, key=due_of)],
        "waiting_qc": [brief(r) for r in waiting_qc], "mine": mine,
        "risks_open": sum(1 for r in rs if r["data"].get("type") == "Risk" and not is_done(r)),
        "by": {k: count_by(k) for k in ("status", "type", "qc", "priority", "risk") if k in cols},
        "load": load, "progress": progress, "matrix": matrix, "today": today.isoformat(),
        "groupable": [{"key": c["key"], "label": c["label"]} for c in cols.values() if c["type"] in ("select", "user", "check", "output")],
    }


def deliverables() -> list[dict]:
    """The study's usual deliverables: the ADaM datasets Zeal builds, then the analyses of the Modules menu
    (their TLG Catalog outputs), each a task with its QC need (datasets: independent programming)."""
    from . import shell
    out = [{"type": "Task", "title": "ADSL: subject level", "output": "ZEAL_ADSL", "qc": "Independent programming", "status": "Not started", "priority": "High"},
           {"type": "Task", "title": "ADAE: adverse events", "output": "ZEAL_ADAE", "qc": "Independent programming", "status": "Not started", "priority": "High"}]
    seen = {"ZEAL_ADSL", "ZEAL_ADAE"}
    for c in shell.menu():
        for it in c["items"]:
            if it["kind"] != "tlg" or it["id"] in seen:
                continue
            seen.add(it["id"])
            out.append({"type": "Task", "title": f"{it['label']} ({c['label']})", "output": it["id"],
                        "qc": "Code review" if it["id"].endswith("_ARD") else "Independent programming" if c["id"] in ("efficacy", "adverse-events") else "Spot check",
                        "status": "Not started", "priority": "High" if c["id"] in ("efficacy", "adverse-events", "demographics") else "Medium"})
    return out


def add_deliverables(s: A.Store, u: dict | None) -> dict:
    """The deliverables the tracker does not have yet (by their output), as new rows."""
    have = {str(r["data"].get("output", "")).upper() for r in rows(s)}
    cols = {c["key"] for c in columns(s)}
    new = [{k: v for k, v in d.items() if k in cols} for d in deliverables() if d["output"] not in have]
    if not new:
        return {"rev": rev(s), "rows": [], "problems": [], "added": 0}
    res = add_rows(s, u, new)
    res["added"] = len(new)
    return res
