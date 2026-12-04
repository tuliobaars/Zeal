# SPDX-License-Identifier: MIT
"""The team's pages and API on Zeal's host (zeal/accounts.py: accounts and
access; zeal/tracker.py: the tracker and its dashboard):

  /login       log in (the first time: create the administrator, from this
               machine)                        /logout
  /account     your password (a new account changes its temporary one)
  /admin       the accounts (add, role, turn off, reset a password, delete),
               access (login for every page, or for the team's pages only;
               how long a session lasts), the activity log
  /tracker     the study tracker: a spreadsheet (tasks, risks, QC needs,
               FL, SL, status, anything else), pasting from a spreadsheet
  /dashboard   the tracker in charts: progress, status, load, QC, risks

The API (JSON): /api/session, /api/login, /api/logout, /api/setup,
/api/account/password, /api/admin/..., /api/tracker/..., /api/dashboard.
Requests that change something need the header ``X-Zeal: 1`` (the pages
send it; a form of another site cannot).
"""
from __future__ import annotations

import base64
import html as _html
import json

from . import accounts as A
from . import tracker as T

esc = _html.escape
LOCAL = ("127.0.0.1", "::1", "localhost")


def _pages_css():
    return ["/static/zeal/zeal_team.css"]


def login_page(next_: str = "/", setup: bool = False) -> str:
    from .host import _page
    nxt = esc(next_ if next_.startswith("/") and not next_.startswith("//") else "/")
    if setup:
        body = ('<div class="zt-auth"><form class="zt-card zt-login" id="zt-setup" autocomplete="on">'
                '<h1>Create the administrator</h1><p>Zeal has no account yet. The first one administers the others: it adds '
                'them, gives them a role (lead, programmer, viewer) and decides who sees what.</p>'
                '<label>User name<input name="username" required autocomplete="username" minlength="2"></label>'
                '<label>Name<input name="name" autocomplete="name"></label>'
                '<label>Password<input name="password" type="password" required minlength="8" autocomplete="new-password"></label>'
                '<label>Password, again<input name="password2" type="password" required minlength="8" autocomplete="new-password"></label>'
                f'<input type="hidden" name="next" value="{nxt}"><button class="zl-btn zl-btn-primary" type="submit">Create and log in</button>'
                '<p class="zt-msg" role="status"></p></form></div>')
    else:
        body = ('<div class="zt-auth"><form class="zt-card zt-login" id="zt-login" autocomplete="on">'
                '<h1>Log in</h1><p>Zeal, your team\'s study workspace.</p>'
                '<label>User name<input name="username" required autocomplete="username" autofocus></label>'
                '<label>Password<input name="password" type="password" required autocomplete="current-password"></label>'
                f'<input type="hidden" name="next" value="{nxt}"><button class="zl-btn zl-btn-primary" type="submit">Log in</button>'
                '<p class="zt-msg" role="status"></p></form></div>')
    return _page("Log in", body, ["/static/zeal/zeal_team.js"], _pages_css(), {"page": "login", "team": "login"}, None)


def account_page(key=None) -> str:
    from .host import _page
    body = ('<div class="zt-auth"><form class="zt-card zt-login" id="zt-password" autocomplete="on">'
            '<h1>Your password</h1><p class="zt-first" hidden>This account has a temporary password: choose your own to go on.</p>'
            '<label>Current password<input name="old" type="password" required autocomplete="current-password"></label>'
            '<label>New password<input name="new" type="password" required minlength="8" autocomplete="new-password"></label>'
            '<label>New password, again<input name="new2" type="password" required minlength="8" autocomplete="new-password"></label>'
            '<button class="zl-btn zl-btn-primary" type="submit">Change the password</button><p class="zt-msg" role="status"></p></form></div>')
    return _page("My account", body, ["/static/zeal/zeal_team.js"], _pages_css(), {"page": "account", "team": "account"}, key)


def admin_page(key=None) -> str:
    from .host import _page
    body = ('<div class="zt-page" id="zt-admin"><div class="zt-head"><h1>Administration</h1><p>The team\'s accounts and roles, who sees what, '
            'and what everyone did.</p></div><div class="zl-tabs" role="tablist">'
            '<button type="button" class="zl-tab" role="tab" data-tab="users" aria-selected="true">Accounts</button>'
            '<button type="button" class="zl-tab" role="tab" data-tab="access" aria-selected="false">Access</button>'
            '<button type="button" class="zl-tab" role="tab" data-tab="activity" aria-selected="false">Activity</button></div>'
            '<div class="zt-tabpane" data-pane="users"></div><div class="zt-tabpane" data-pane="access" hidden></div>'
            '<div class="zt-tabpane" data-pane="activity" hidden></div></div>')
    return _page("Administration", body, ["/static/zeal/zeal_team.js"], _pages_css(), {"page": "admin", "team": "admin"}, key)


def tracker_page(key=None) -> str:
    from .host import _page
    body = '<div class="zt-page zt-tracker-page" id="zt-tracker"><div class="zt-boot">Opening the tracker\u2026</div></div>'
    return _page("Tracker", body, ["/static/zeal/zeal_sync.js", "/static/zeal/zeal_tracker.js"], _pages_css(), {"page": "tracker", "team": "tracker"}, key)


def dashboard_page(key=None) -> str:
    from .host import _page
    body = '<div class="zt-page" id="zt-dashboard"><div class="zt-boot">Opening the dashboard\u2026</div></div>'
    return _page("Dashboard", body, ["/static/zeal/zeal_dashboard.js"], _pages_css(), {"page": "dashboard", "team": "dashboard"}, key)


PAGES = {"/login": "login", "/account": "account", "/admin": "admin", "/tracker": "tracker", "/dashboard": "dashboard"}


def page(path: str, query: dict, user: dict | None, s: A.Store, key=None) -> tuple[int, str, dict]:
    """(status, HTML, headers) of a team page; a redirect where a session or a role is missing."""
    if path == "/login":
        if user is not None:
            return 302, "", {"Location": _safe_next(query.get("next", "/"))}
        return 200, login_page(query.get("next", "/"), setup=A.count(s) == 0), {}
    if path == "/admin" and A.count(s) == 0:
        return 302, "", {"Location": "/login?next=/admin"}
    if user is None and A.count(s):
        return 302, "", {"Location": "/login?next=" + path}
    if path == "/admin" and not A.can(user, "users", s):
        return 403, _forbidden("the administration (an administrator's)"), {}
    return 200, {"account": account_page, "admin": admin_page, "tracker": tracker_page, "dashboard": dashboard_page}[PAGES[path]](key), {}


def _forbidden(what: str) -> str:
    from .host import _page
    return _page("Not for your role", f'<div class="zt-auth"><div class="zt-card"><h1>Not for your role</h1><p>This page is {esc(what)}.</p>'
                 '<p><a class="zl-btn" href="/">Back</a></p></div></div>', [], _pages_css(), {"page": "forbidden"}, None)


def _safe_next(n: str) -> str:
    return n if isinstance(n, str) and n.startswith("/") and not n.startswith("//") else "/"


def _secure() -> str:
    """"; Secure" behind HTTPS (a proxy in front of Zeal): ZEAL_COOKIE_SECURE=1."""
    import os
    return "; Secure" if os.environ.get("ZEAL_COOKIE_SECURE") == "1" else ""


def cookie(token: str, hours: float) -> str:
    return f"{A.COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={int(hours * 3600)}{_secure()}"


def clear_cookie() -> str:
    return f"{A.COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0{_secure()}"


def api(method: str, path: str, query: dict, body: dict, user: dict | None, s: A.Store, client: str = "",
        token: str | None = None) -> tuple[int, object, dict]:
    """(status, answer, headers) of a team API call. Raises nothing: errors are answers."""
    try:
        return _api(method, path, query, body, user, s, client, token)
    except A.AccessError as e:
        return e.status, {"error": str(e)}, {}
    except (ValueError, TypeError, KeyError) as e:
        return 400, {"error": str(e).strip("'\"")}, {}
    except Exception as e:  # noqa: BLE001 - said to the page; the host goes on
        import logging
        logging.getLogger("zeal.team").exception("team API %s %s", method, path)
        return 500, {"error": f"{type(e).__name__}: {e}"}, {}


def _need(u, perm, s):
    if u is None and A.count(s):
        raise A.AccessError("Log in first.", 401)
    if not A.can(u, perm, s):
        raise A.AccessError("Your role cannot do this.")


def _api(method, path, query, body, user, s, client, token):
    if path == "/api/session":
        return 200, {"user": user, "accounts": A.count(s), "access": A.access_mode(s), "setup": A.count(s) == 0,
                     "local": client in LOCAL, "can": sorted(A.PERMS.get((user or {}).get("role"), set())) if user else
                     (sorted(A.PERMS["admin"]) if not A.count(s) else [])}, {}
    if method == "POST" and path == "/api/login":
        tok, u = A.login(s, str(body.get("username", "")), str(body.get("password", "")))
        return 200, {"user": u, "next": _safe_next(body.get("next", "/")), "must_change": u["must_change"]}, {"Set-Cookie": cookie(tok, A.session_hours(s))}
    if method == "POST" and path == "/api/logout":
        A.logout(s, token)
        return 200, {"ok": True}, {"Set-Cookie": clear_cookie()}
    if method == "POST" and path == "/api/setup":
        import os
        if A.count(s):
            raise A.AccessError("There are accounts already: log in.", 400)
        if client not in LOCAL and os.environ.get("ZEAL_ALLOW_REMOTE_SETUP") != "1":
            raise A.AccessError("The first administrator is made from the machine Zeal runs on (or set ZEAL_ALLOW_REMOTE_SETUP=1).")
        if str(body.get("password", "")) != str(body.get("password2", body.get("password", ""))):
            raise A.AccessError("The two passwords differ.", 400)
        A.create_user(s, str(body.get("username", "")), "admin", password=str(body.get("password", "")), name=str(body.get("name", "")))
        tok, u = A.login(s, str(body.get("username", "")), str(body.get("password", "")))
        A.log(s, u["username"], "setup")
        return 200, {"user": u, "next": _safe_next(body.get("next", "/"))}, {"Set-Cookie": cookie(tok, A.session_hours(s))}
    if method == "POST" and path == "/api/account/password":
        if user is None:
            raise A.AccessError("Log in first.", 401)
        if str(body.get("new", "")) != str(body.get("new2", body.get("new", ""))):
            raise A.AccessError("The two new passwords differ.", 400)
        A.change_password(s, user, str(body.get("old", "")), str(body.get("new", "")))
        return 200, {"ok": True, "user": A.public(A.user(s, user["id"]))}, {}

    # ---- administration
    if path.startswith("/api/admin/"):
        if path == "/api/admin/activity":
            _need(user, "activity", s)
            return 200, {"activity": A.activity(s, int(query.get("limit", 200)), query.get("user") or None, query.get("action") or None,
                                                int(query["before"]) if query.get("before") else None)}, {}
        _need(user, "users" if "users" in path else "settings", s)
        if path == "/api/admin/users" and method == "GET":
            return 200, {"users": A.users(s), "roles": [{"id": r, "label": A.ROLE_LABELS[r], "can": sorted(A.PERMS[r])} for r in A.ROLES]}, {}
        if path == "/api/admin/users" and method == "POST":
            u, temp = A.create_user(s, str(body.get("username", "")), str(body.get("role", "programmer")),
                                    password=body.get("password") or None, name=str(body.get("name", "")), email=str(body.get("email", "")),
                                    by=user["username"])
            return 200, {"user": u, "temp_password": temp}, {}
        if path == "/api/admin/users/update" and method == "POST":
            kw = {k: body[k] for k in ("name", "email", "role", "active") if k in body}
            return 200, {"user": A.update_user(s, int(body["id"]), user, **kw)}, {}
        if path == "/api/admin/users/reset" and method == "POST":
            return 200, {"temp_password": A.reset_password(s, int(body["id"]), user)}, {}
        if path == "/api/admin/users/delete" and method == "POST":
            A.delete_user(s, int(body["id"]), user)
            return 200, {"ok": True}, {}
        if path == "/api/admin/settings":
            if method == "POST":
                return 200, A.set_settings(s, user, body.get("access"), body.get("session_hours")), {}
            return 200, A.settings(s), {}
        return 404, {"error": "not found"}, {}

    # ---- who is here (the same page, a cell): kept in memory, for seconds
    if path == "/api/presence":
        _need(user, "read", s)
        if method == "POST":
            return 200, presence_beat(user, body), {}
        return 200, {"online": present(user, None)}, {}

    # ---- the tracker
    if path.startswith("/api/tracker") or path == "/api/dashboard":
        _need(user, "read", s)
        if path == "/api/tracker" and method == "GET":
            d = T.snapshot(s, user)
            d["problems"] = T.problems(s)
            return 200, d, {}
        if path == "/api/tracker/changes":
            return 200, T.changes(s, int(query.get("since", 0))), {}
        if path == "/api/tracker/history":
            return 200, {"history": T.history(s, int(query["row"]) if query.get("row") else None, int(query.get("limit", 200)))}, {}
        if path == "/api/tracker/snapshot":
            snap = T.export_snapshot(s, user)
            return 200, (json_body(snap), "application/json; charset=utf-8"), {
                "Content-Disposition": f'attachment; filename="zeal-tracker-{snap["instance"]}-r{snap["rev"]}.json"'}
        if path == "/api/tracker/export":
            data, ctype, name = T.export(s, query.get("format", "csv"))
            return 200, (data, ctype), {"Content-Disposition": f'attachment; filename="{name}"'}
        if path == "/api/dashboard":
            return 200, T.dashboard(s, me=(user or {}).get("username")), {}
        if method != "POST":
            return 404, {"error": "not found"}, {}
        if path == "/api/tracker/cells":
            return 200, T.set_cells(s, user, list(body.get("cells") or [])), {}
        if path == "/api/tracker/rows":
            act = body.get("action", "add")
            if act == "add":
                return 200, T.add_rows(s, user, list(body.get("rows") or [{}]), body.get("after")), {}
            if act == "delete":
                return 200, T.delete_rows(s, user, list(body.get("ids") or [])), {}
            if act == "restore":
                return 200, T.restore_rows(s, user, list(body.get("ids") or [])), {}
            if act == "move":
                return 200, T.move_row(s, user, int(body["id"]), body.get("before")), {}
            if act == "deliverables":
                return 200, T.add_deliverables(s, user), {}
            raise A.AccessError(f"Unknown action {act}.", 400)
        if path == "/api/tracker/columns":
            act = body.get("action", "add")
            if act == "add":
                return 200, T.add_column(s, user, str(body.get("label", "")), str(body.get("type", "text")), body.get("options"),
                                         int(body.get("width") or 160), body.get("after")), {}
            if act == "update":
                kw = {k: body[k] for k in ("label", "type", "options", "width") if k in body}
                return 200, T.update_column(s, user, str(body.get("key", "")), **kw), {}
            if act == "move":
                return 200, T.move_column(s, user, str(body.get("key", "")), body.get("before")), {}
            if act == "delete":
                return 200, T.delete_column(s, user, str(body.get("key", ""))), {}
            if act == "restore":
                return 200, T.restore_column(s, user, str(body.get("key", ""))), {}
            raise A.AccessError(f"Unknown action {act}.", 400)
        if path == "/api/tracker/sync":
            payload = body.get("payload", body)
            if not isinstance(payload, dict):
                raise A.AccessError("Not a file of changes (the offline page's Save my changes).", 400)
            if body.get("dry"):
                return 200, T.sync_plan(s, user, payload), {}
            return 200, T.sync_apply(s, user, payload, body.get("choices") if isinstance(body.get("choices"), dict) else None), {}
        if path == "/api/tracker/import":
            if body.get("file"):
                raw = base64.b64decode(body["file"], validate=True)  # binascii.Error (a ValueError): 400
                name = str(body.get("name", "")).lower()
                table = T.read_xlsx(raw) if name.endswith((".xlsx", ".xlsm")) else T.parse_table(raw.decode("utf-8-sig", errors="replace"))
            elif "table" in body:
                table = body["table"]
            else:
                table = T.parse_table(str(body.get("text", "")))
            return 200, T.import_table(s, user, table, body.get("header"), bool(body.get("create", True)), body.get("mapping"),
                                       bool(body.get("dry"))), {}
    return 404, {"error": "not found"}, {}


def is_team_api(path: str) -> bool:
    return path in ("/api/session", "/api/login", "/api/logout", "/api/setup", "/api/presence") or path.startswith(
        ("/api/account", "/api/admin", "/api/tracker", "/api/dashboard"))


# ---- presence: who has which page open, which cell selected or in edit (the tracker shows them) ---------
import threading as _threading
import time as _time

PRESENCE_TTL = 20.0  # seconds: a page that stopped beating is gone
_PRESENCE: dict = {}
_PLOCK = _threading.Lock()


def _purge(now):
    for k in [k for k, v in _PRESENCE.items() if now - v["seen"] > PRESENCE_TTL]:
        del _PRESENCE[k]


def presence_beat(user: dict | None, body: dict) -> dict:
    """A page says it is there (every few seconds): its tab, page, the cell selected and whether it is in edit.
    Returns the others on the same page ("here") and everyone on a page of the host ("online")."""
    tab = str(body.get("tab") or "")[:40] or "tab"
    page = str(body.get("page") or "")[:40]
    cell = body.get("cell") if isinstance(body.get("cell"), dict) else None
    if cell is not None:
        cell = {"row": cell.get("row"), "col": str(cell.get("col") or "")[:40]}
    who = (user or {}).get("username") or "guest"
    now = _time.time()
    with _PLOCK:
        _purge(now)
        _PRESENCE[(who, tab)] = {"username": who, "name": (user or {}).get("name") or ("Guest" if who == "guest" else who),
                                 "tab": tab, "page": page, "cell": cell, "editing": bool(body.get("editing")) and cell is not None,
                                 "seen": now}
    return {"here": present(user, page, tab), "online": present(user, None, tab)}


def present(user: dict | None, page: str | None, tab: str | None = None) -> list[dict]:
    """The others (not this tab) on `page` (None: on any page), one entry per person and tab, newest first."""
    now = _time.time()
    with _PLOCK:
        _purge(now)
        out = [dict({k: v for k, v in p.items() if k != "seen"}, ago=round(now - p["seen"], 1))
               for (who, t), p in _PRESENCE.items() if t != tab and (page is None or p["page"] == page)]
    return sorted(out, key=lambda p: p["ago"])


def json_body(obj) -> bytes:
    return json.dumps(obj, default=str, allow_nan=False).encode()
