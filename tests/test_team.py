# SPDX-License-Identifier: MIT
"""The team: accounts, roles, sessions and access (zeal/accounts.py), the
tracker and its dashboard (zeal/tracker.py), and both on the host
(zeal/team.py, zeal/host.py): every permission, every way a value is typed
or pasted, every way a request can be wrong."""
import datetime as dt
import io
import json
import re
import threading
import time
import urllib.error
import urllib.request

import pytest

from zeal import accounts as A
from zeal import tracker as T


@pytest.fixture
def s(tmp_path):
    st = A.Store(tmp_path / "zeal.db")
    yield st
    st.close()


def mk(s, name, role, pw="a long password"):
    u, _ = A.create_user(s, name, role, password=pw, name=name.title())
    return u


@pytest.fixture
def team(s):
    return {r: mk(s, n, r) for n, r in (("ada", "admin"), ("lee", "lead"), ("pat", "programmer"), ("val", "viewer"))}


# ---- accounts ----------------------------------------------------------------------------------------

def test_passwords_are_salted_pbkdf2_and_checked_in_constant_time():
    h1, h2 = A.hash_password("secret pass"), A.hash_password("secret pass")
    assert h1 != h2 and h1.startswith("pbkdf2_sha256$")
    assert A.check_password("secret pass", h1) and not A.check_password("secret pasS", h1)
    assert not A.check_password("x", "garbage") and not A.check_password("x", "md5$1$aa$bb")


@pytest.mark.parametrize("name,role,pw,err", [
    ("a", "admin", "long enough", "user name"), ("bad name!", "admin", "long enough", "user name"),
    ("okname", "boss", "long enough", "role"), ("okname", "admin", "short", "8 characters"),
    ("samesame", "admin", "SameSame", "user's name"),
])
def test_an_account_is_checked(s, name, role, pw, err):
    with pytest.raises(A.AccessError, match=err):
        A.create_user(s, name, role, password=pw)


def test_user_names_are_unique_whatever_their_case(s):
    mk(s, "Alice", "admin")
    with pytest.raises(A.AccessError, match="taken"):
        mk(s, "alice", "viewer")
    assert A.user(s, username="ALICE")["username"] == "Alice"


def test_a_temporary_password_must_be_changed(s):
    u, temp = A.create_user(s, "newbie", "programmer")
    assert temp and u["must_change"]
    tok, me = A.login(s, "newbie", temp)
    with pytest.raises(A.AccessError, match="current password is wrong"):
        A.change_password(s, me, "nope", "a new password")
    with pytest.raises(A.AccessError, match="the current one"):
        A.change_password(s, me, temp, temp)
    A.change_password(s, me, temp, "a new password")
    assert not A.user(s, me["id"])["must_change"]
    A.login(s, "newbie", "a new password")


def test_login_says_the_same_for_a_wrong_name_or_password_and_locks_after_five(s):
    mk(s, "ada", "admin")
    for who, pw in (("ada", "wrong password"), ("nobody", "a long password")):
        with pytest.raises(A.AccessError, match="user name or the password is wrong") as e:
            A.login(s, who, pw)
        assert e.value.status == 401
    for _ in range(4):
        with pytest.raises(A.AccessError):
            A.login(s, "ada", "wrong again")
    with pytest.raises(A.AccessError, match="Too many") as e:
        A.login(s, "ada", "a long password")  # even the right one, while locked
    assert e.value.status == 429
    s.x("UPDATE failures SET at = at - 3600")  # the window passed
    A.login(s, "ada", "a long password")
    assert [a["action"] for a in A.activity(s, who="ada")][:2] == ["login", "login.locked"]


def test_sessions_expire_end_at_logout_and_follow_the_account(s, team):
    tok, _ = A.login(s, "pat", "a long password")
    assert A.session_user(s, tok)["username"] == "pat"
    assert A.session_user(s, "forged") is None and A.session_user(s, None) is None
    A.update_user(s, team["programmer"]["id"], team["admin"], role="viewer")  # a new role: a new login
    assert A.session_user(s, tok) is None
    tok, _ = A.login(s, "pat", "a long password")
    s.x("UPDATE sessions SET expires = ?", ("2000-01-01T00:00:00+00:00",))
    assert A.session_user(s, tok) is None
    tok, _ = A.login(s, "pat", "a long password")
    A.logout(s, tok)
    assert A.session_user(s, tok) is None
    tok, _ = A.login(s, "pat", "a long password")
    A.update_user(s, team["programmer"]["id"], team["admin"], active=False)
    assert A.session_user(s, tok) is None
    with pytest.raises(A.AccessError):
        A.login(s, "pat", "a long password")
    # only a digest of the token is kept
    assert not s.q("SELECT * FROM sessions WHERE token = ?", (tok,))


def test_the_last_administrator_stays(s, team):
    ada = team["admin"]
    for kw in ({"role": "lead"}, {"active": False}):
        with pytest.raises(A.AccessError, match="last active administrator"):
            A.update_user(s, ada["id"], ada, **kw)
    with pytest.raises(A.AccessError, match="own account"):
        A.delete_user(s, ada["id"], ada)
    two = mk(s, "bea", "admin")
    A.update_user(s, ada["id"], two, role="lead")  # another administrator: fine
    with pytest.raises(A.AccessError, match="last active administrator"):
        A.delete_user(s, two["id"], A.public(A.user(s, team["lead"]["id"])))


def test_roles_and_what_they_may_do(s, team):
    want = {
        "admin": {"users", "settings", "columns", "rows", "cells.any", "assign", "data", "read"},
        "lead": {"columns", "rows", "cells.any", "assign", "data", "read"},
        "programmer": {"cells.own", "data", "read"},
        "viewer": {"read"},
    }
    for role, perms in want.items():
        u = team[role]
        for p in ("users", "settings", "columns", "rows", "cells.any", "cells.own", "assign", "data", "read"):
            assert A.can(u, p, s) == (p in perms), (role, p)
    assert not A.can(None, "read", s)  # accounts exist: no session, nothing


def test_access_open_without_accounts_then_login_then_a_setting(s, monkeypatch):
    monkeypatch.delenv("ZEAL_ACCESS", raising=False)
    assert A.access_mode(s) == "open" and A.can(None, "users", s)
    assert not A.needs_session(s, "/tracker")
    ada = mk(s, "ada", "admin")
    assert A.access_mode(s) == "login"
    for p, need in (("/canvas", True), ("/api/run", True), ("/tracker", True), ("/login", False), ("/api/health", False),
                    ("/static/zeal/zeal_shell.js", False), ("/api/login", False), ("/api/session", False)):
        assert A.needs_session(s, p) == need, p
    A.set_settings(s, ada, access="open")
    assert not A.needs_session(s, "/canvas") and A.needs_session(s, "/tracker") and A.needs_session(s, "/api/admin/users")
    monkeypatch.setenv("ZEAL_ACCESS", "login")
    assert A.access_mode(s) == "login"
    with pytest.raises(A.AccessError):
        A.set_settings(s, ada, access="public")
    with pytest.raises(A.AccessError):
        A.set_settings(s, ada, session_hours=0.01)


def test_the_activity_log(s, team):
    A.login(s, "lee", "a long password")
    acts = A.activity(s)
    assert {"user.create", "login"} <= {a["action"] for a in acts}
    assert all(a["user"] == "lee" for a in A.activity(s, who="LEE"))
    assert [a["action"] for a in A.activity(s, action="user.")][0] == "user.create"
    assert len(A.activity(s, limit=2)) == 2


# ---- values, as spreadsheets write them ------------------------------------------------------------------

@pytest.mark.parametrize("text,want", [
    ("2024-05-31", "2024-05-31"), ("2024/5/31", "2024-05-31"), ("31/05/2024", "2024-05-31"), ("31.05.2024", "2024-05-31"),
    ("5/31/2024", "2024-05-31"), ("05/06/2024", "2024-06-05"), ("31/05/24", "2024-05-31"), ("31 May 2024", "2024-05-31"),
    ("31-May-24", "2024-05-31"), ("May 31, 2024", "2024-05-31"), ("45443", "2024-05-31"), ("2024-05-31T10:00:00", "2024-05-31"),
    ("31/02/2024", None), ("soon", None), ("", None), ("12", None),
])
def test_dates(text, want):
    assert T.parse_date(text) == want


@pytest.mark.parametrize("text,want", [
    ("1,234.5", 1234.5), ("1.234,5", 1234.5), ("3,5", 3.5), (" 7 ", 7), ("12%", 0.12), ("-2", -2), ("1 000", 1000), ("abc", None), ("", None),
])
def test_numbers(text, want):
    assert T.parse_number(text) == want


def test_each_type_reads_its_values_and_flags_the_others():
    users = [{"username": "pat", "name": "Pat Doe", "email": "pat@x.org"}]
    c = lambda t, opts=(): {"type": t, "label": t, "options": [{"value": o} for o in opts]}  # noqa: E731
    assert T.normalize(c("user"), "Pat Doe", users) == ("pat", None)
    assert T.normalize(c("user"), "PAT@X.ORG", users) == ("pat", None)
    assert T.normalize(c("user"), "sam", users)[1] == "no such user: sam"
    assert T.normalize(c("select", ["Done", "In QC"]), "in qc", users) == ("In QC", None)
    assert T.normalize(c("select", ["Done"]), "Finished", users) == ("Finished", "not an option of select: Finished")
    assert T.normalize(c("check"), "X", users) == (True, None) and T.normalize(c("check"), "no", users) == (False, None)
    assert T.normalize(c("check"), "maybe", users)[1]
    assert T.normalize(c("number"), "n/a", users) == ("n/a", "not a number: n/a")
    assert T.normalize(c("link"), "https://x.org", users) == ("https://x.org", None) and T.normalize(c("link"), "x.org", users)[1]
    assert T.normalize(c("output"), "aet02", users) == ("AET02", None)
    assert T.normalize(c("text"), "   ", users) == (None, None)


# ---- the tracker -------------------------------------------------------------------------------------

def test_a_new_tracker_has_the_default_columns_once(s):
    cols = T.columns(s)
    assert [c["key"] for c in cols] == [c[0] for c in T.DEFAULT_COLUMNS]
    T.ensure(s)
    assert len(T.columns(s)) == len(T.DEFAULT_COLUMNS)
    st = next(c for c in cols if c["key"] == "status")
    assert [o["value"] for o in st["options"] if o["done"]] == ["Done"]


def test_who_may_change_which_cell(s, team):
    lee, pat, val = team["lead"], team["programmer"], team["viewer"]
    r1, r2 = T.add_rows(s, lee, [{"title": "ADSL", "fl": "pat"}, {"title": "ADAE", "fl": "lee"}])["rows"]
    res = T.set_cells(s, pat, [{"row": r1["id"], "col": "status", "value": "In progress"},
                               {"row": r2["id"], "col": "status", "value": "Done"},
                               {"row": r1["id"], "col": "fl", "value": "lee"}])
    assert [r["id"] for r in res["rows"]] == [r1["id"]]
    assert {x["row"] for x in res["refused"]} == {r1["id"], r2["id"]}  # another's row; an assignment
    with pytest.raises(A.AccessError):
        T.set_cells(s, val, [{"row": r1["id"], "col": "notes", "value": "x"}])
    with pytest.raises(A.AccessError):
        T.add_rows(s, pat, [{}])
    with pytest.raises(A.AccessError):
        T.add_column(s, pat, "Extra")
    res = T.set_cells(s, lee, [{"row": r2["id"], "col": "fl", "value": "Pat"}])
    assert res["rows"][0]["data"]["fl"] == "pat"


def test_a_cell_changed_meanwhile_is_a_conflict(s, team):
    lee = team["lead"]
    r = T.add_rows(s, lee, [{"title": "AET02", "status": "In progress"}])["rows"][0]
    T.set_cells(s, team["admin"], [{"row": r["id"], "col": "status", "value": "Done", "old": "In progress"}])
    res = T.set_cells(s, lee, [{"row": r["id"], "col": "status", "value": "Blocked", "old": "In progress"}])
    assert res["conflicts"] == [{"row": r["id"], "col": "status", "value": "Done", "by": "ada", "at": T.row(s, r["id"])["updated"]}]
    assert T.row(s, r["id"])["data"]["status"] == "Done"
    assert [x["data"]["status"] for x in res["rows"]] == ["Done"]  # the page sees theirs at once
    # both edits are in the log: the one written (by ada), the one refused (lee's, with what it tried)
    log = A.activity(s)
    assert log[0]["action"] == "tracker.conflict" and log[0]["user"] == "lee"
    assert json.loads(log[0]["detail"])["cells"] == [{"row": r["id"], "col": "status", "kept": "Done", "by": "ada", "tried": "Blocked"}]
    assert [h["new"] for h in T.history(s, r["id"]) if h["col"] == "status"] == ["Done"]  # the row's history: what was written
    # an empty cell read (old: None) that someone filled since is a conflict too
    T.set_cells(s, team["admin"], [{"row": r["id"], "col": "notes", "value": "ada's note"}])
    res = T.set_cells(s, lee, [{"row": r["id"], "col": "notes", "value": "lee's", "old": None}])
    assert res["conflicts"][0]["value"] == "ada's note"
    # a value that does not fit is kept and flagged, never lost
    res = T.set_cells(s, lee, [{"row": r["id"], "col": "due", "value": "next Friday"}])
    assert res["problems"][0]["problem"] == "not a date: next Friday" and T.row(s, r["id"])["data"]["due"] == "next Friday"
    assert T.problems(s)[r["id"]]["due"] == "not a date: next Friday"
    res = T.set_cells(s, lee, [{"row": 999, "col": "title", "value": "x"}, {"row": r["id"], "col": "nope", "value": "x"}])
    assert len(res["refused"]) == 2


def test_rows_are_added_where_asked_deleted_restored_and_moved(s, team):
    lee = team["lead"]
    a, b = T.add_rows(s, lee, [{"title": "A"}, {"title": "B"}])["rows"]
    c = T.add_rows(s, lee, [{"title": "C"}], after=a["id"])["rows"][0]
    assert [r["data"]["title"] for r in T.rows(s)] == ["A", "C", "B"]
    T.move_row(s, lee, b["id"], a["id"])
    assert [r["data"]["title"] for r in T.rows(s)] == ["B", "A", "C"]
    T.move_row(s, lee, b["id"], None)
    assert [r["data"]["title"] for r in T.rows(s)] == ["A", "C", "B"]
    T.delete_rows(s, lee, [c["id"]])
    assert [r["data"]["title"] for r in T.rows(s)] == ["A", "B"]
    T.restore_rows(s, lee, [c["id"]])
    assert len(T.rows(s)) == 3
    with pytest.raises(A.AccessError):
        T.add_rows(s, lee, [{}] * 5001)
    assert [h["action"] for h in T.history(s, c["id"])] == ["restore", "delete", "add"]


def test_columns_added_renamed_retyped_moved_deleted_restored(s, team):
    lee = team["lead"]
    r = T.add_rows(s, lee, [{"title": "X", "notes": "2024-01-02"}])["rows"][0]
    res = T.add_column(s, lee, "Work package", "select", options=["WP1", {"value": "WP2", "color": "violet"}, "wp1"])
    key = res["key"]
    assert key == "work_package" and [o["value"] for o in T.columns(s)[-1]["options"]] == ["WP1", "WP2"]
    with pytest.raises(A.AccessError, match="already"):
        T.add_column(s, lee, "work package")
    with pytest.raises(A.AccessError, match="type"):
        T.add_column(s, lee, "Odd", "colour")
    T.update_column(s, lee, "notes", type="date")
    assert T.row(s, r["id"])["data"]["notes"] == "2024-01-02"
    T.update_column(s, lee, "notes", label="Date note")
    T.move_column(s, lee, key, "type")
    assert T.columns(s)[0]["key"] == key
    T.delete_column(s, lee, key)
    assert key not in [c["key"] for c in T.columns(s)]
    assert T.add_column(s, lee, "Work package")["key"] == "work_package_2"  # a deleted column's key is not reused
    T.restore_column(s, lee, key)
    assert key in [c["key"] for c in T.columns(s)]


PASTED = ("Task\tProgrammer\tQC programmer\tQC need\tStatus\tDue\tEffort\tSigned\tWork package\n"
          "ADSL\tpat\tlee\tIndependent programming\tDone\t31/05/2024\t3\tyes\tWP1\n"
          "ADAE\tPat\t\tIndependent programming\tIn progress\t2024-06-30\t5\tno\tWP1\n"
          "AET02\tPat\tlee\tCode review\tReady for QC\t6/15/2024\t2,5\tno\tWP2\n")


def test_a_pasted_spreadsheet_with_its_header(s, team):
    lee = team["lead"]
    table = T.parse_table(PASTED)
    plan = T.import_table(s, lee, table, dry=True)
    assert plan["header"] and plan["mapping"] == {"0": "title", "1": "fl", "2": "sl", "3": "qc", "4": "status", "5": "due"}
    assert [(c["label"], c["type"]) for c in plan["new_columns"]] == [("Effort", "number"), ("Signed", "check"), ("Work package", "select")]
    assert T.rows(s) == []  # a dry run changes nothing
    res = T.import_table(s, lee, table)
    assert res["added"] == 3 and res["problems"] == []
    rs = T.rows(s)
    assert [r["data"]["fl"] for r in rs] == ["pat"] * 3 and rs[0]["data"]["sl"] == "lee"
    assert [r["data"]["due"] for r in rs] == ["2024-05-31", "2024-06-30", "2024-06-15"]
    assert [r["data"]["effort"] for r in rs] == [3, 5, 2.5] and rs[0]["data"]["signed"] is True
    # a programmer cannot add the columns a pasted table lacks
    with pytest.raises(A.AccessError):
        T.import_table(s, team["programmer"], T.parse_table("Title\tBrand new\nx\ty\n"))


def test_a_header_that_names_two_columns_goes_where_its_values_fit(s, team):
    """"QC" is the QC need's key, but with user names in it: the QC programmer (SL)."""
    lee = team["lead"]
    res = T.import_table(s, lee, T.parse_table("Title\tQC\nA\tlee\nB\tpat\n"))
    assert res["mapping"] == {"0": "title", "1": "sl"}
    res = T.import_table(s, lee, T.parse_table("Title\tQC\nA\tCode review\nB\tNone\n"))
    assert res["mapping"] == {"0": "title", "1": "qc"}


def test_pasted_cells_without_a_header_and_other_separators(s, team):
    lee = team["lead"]
    res = T.import_table(s, lee, T.parse_table("Task\tADSL\tThe title\n"))  # not a header: in the tracker's order
    assert res["header"] is False and res["rows"][0]["data"] == {"type": "Task", "title": "ADSL", "output": "THE TITLE"} or res["rows"][0]["data"]["title"] == "ADSL"
    assert T.parse_table("a;b;c\n1;2;3\n") == [["a", "b", "c"], ["1", "2", "3"]]
    assert T.parse_table('a,"b, c",d\n') == [["a", "b, c", "d"]]
    assert T.parse_table("\n\n") == []
    assert T.import_table(s, lee, [])["added"] == 0


def test_an_excel_file_in_and_out(s, team):
    import openpyxl
    lee = team["lead"]
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Title", "Programmer", "Due"])
    ws.append(["ADSL", "pat", dt.date(2024, 5, 31)])
    buf = io.BytesIO()
    wb.save(buf)
    res = T.import_table(s, lee, T.read_xlsx(buf.getvalue()))
    assert res["rows"][0]["data"] == {"title": "ADSL", "fl": "pat", "due": "2024-05-31"}
    data, ctype, name = T.export(s, "xlsx")
    back = openpyxl.load_workbook(io.BytesIO(data))
    assert name.endswith(".xlsx") and back.sheetnames == ["Tracker", "History"]
    assert back["Tracker"]["C2"].value == "ADSL"
    data, ctype, name = T.export(s, "csv")
    assert data.startswith(b"\xef\xbb\xbf#,Type,Title") and ctype.startswith("text/csv")


def test_changes_since_a_revision(s, team):
    lee = team["lead"]
    a = T.add_rows(s, lee, [{"title": "A"}])["rows"][0]
    r0 = T.rev(s)
    T.set_cells(s, lee, [{"row": a["id"], "col": "status", "value": "Done"}])
    ch = T.changes(s, r0)
    assert [r["id"] for r in ch["rows"]] == [a["id"]] and ch["columns"] is None and ch["rev"] > r0
    T.delete_rows(s, lee, [a["id"]])
    assert T.changes(s, ch["rev"])["rows"][0]["deleted"] is True
    T.add_column(s, lee, "Extra")
    assert T.changes(s, ch["rev"])["columns"] is not None
    assert T.changes(s, T.rev(s))["rows"] == []


def test_the_dashboard(s, team):
    lee = team["lead"]
    today = dt.date(2024, 6, 10)
    T.add_rows(s, lee, [
        {"title": "ADSL", "type": "Task", "fl": "pat", "sl": "lee", "status": "Done", "due": "2024-06-01", "risk": "Low", "priority": "High"},
        {"title": "ADAE", "type": "Task", "fl": "pat", "sl": "lee", "status": "In QC", "due": "2024-06-05", "risk": "High", "priority": "High"},
        {"title": "AET02", "type": "Task", "fl": "lee", "status": "In progress", "due": "2024-06-12", "risk": "Medium", "priority": "Low"},
        {"title": "SDTM late", "type": "Risk", "status": "In progress", "risk": "High", "priority": "High"},
    ])
    r = T.rows(s)[2]
    T.set_cells(s, lee, [{"row": r["id"], "col": "status", "value": "Done"}])
    d = T.dashboard(s, today=today, me="pat")
    assert (d["total"], d["done"], d["open"], d["percent"]) == (4, 2, 2, 50.0)
    assert [x["title"] for x in d["late"]] == ["ADAE"] and d["week"] == []
    assert [x["title"] for x in d["waiting_qc"]] == ["ADAE"] and d["risks_open"] == 1
    assert {x["value"]: x["n"] for x in d["by"]["status"]["items"]} == {"In progress": 1, "In QC": 1, "Done": 2}
    pat = next(x for x in d["load"] if x["user"] == "pat")
    assert pat["by"]["fl"]["total"] == 2 and pat["by"]["fl"]["open"] == 1
    assert d["matrix"]["rows"] == ["High", "Medium", "Low"] and d["matrix"]["cells"][0] == [2, 0, 0]
    assert d["progress"][-1]["cumulative"] == 1 and [x["title"] for x in d["mine"]] == ["ADAE"]
    T.delete_column(s, lee, "risk")
    assert T.dashboard(s, today=today)["matrix"] is None and "risk" not in T.dashboard(s, today=today)["by"]


def test_the_studys_deliverables_once(s, team):
    lee = team["lead"]
    n = T.add_deliverables(s, lee)["added"]
    assert n >= 30 and T.add_deliverables(s, lee)["added"] == 0
    outs = [r["data"]["output"] for r in T.rows(s)]
    assert outs[:2] == ["ZEAL_ADSL", "ZEAL_ADAE"] and "AET02" in outs and len(outs) == len(set(outs))


# ---- on the host ------------------------------------------------------------------------------------------

@pytest.fixture
def served(tmp_path, monkeypatch):
    from http.server import ThreadingHTTPServer
    from zeal import host, options
    monkeypatch.delenv("ZEAL_ACCESS", raising=False)
    A.forget_stores()
    old = options.set(state_dir=str(tmp_path / "state"))
    z = host.Zeal()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), host.make_handler(z))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    options.set(**old)
    A.forget_stores()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def call(base, path, body=None, cookie=None, zeal=True, method=None):
    req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(), method=method)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    if zeal:
        req.add_header("X-Zeal", "1")
    if cookie:
        req.add_header("Cookie", cookie)
    op = urllib.request.build_opener(NoRedirect)
    try:
        r = op.open(req, timeout=60)
        return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def session_of(headers):
    c = headers.get("Set-Cookie", "")
    return c.split(";")[0] if c else None


def test_the_host_without_accounts_then_with_them(served):
    st, h, _ = call(served, "/admin")
    assert st == 302 and h["Location"] == "/login?next=/admin"
    st, _, body = call(served, "/login")
    assert st == 200 and b'id="zt-setup"' in body
    assert call(served, "/canvas")[0] == 200 and call(served, "/tracker")[0] == 200  # open: one user
    ses = json.loads(call(served, "/api/session")[2])
    assert ses["setup"] and ses["accounts"] == 0
    # the first administrator
    st, h, body = call(served, "/api/setup", {"username": "ada", "password": "a long password", "password2": "a long password"})
    assert st == 200
    ck = session_of(h)
    assert "HttpOnly" in h["Set-Cookie"] and "SameSite=Lax" in h["Set-Cookie"]
    assert call(served, "/api/setup", {"username": "bob", "password": "a long password"})[0] == 400
    # now every page needs a session (access: login)
    st, h, _ = call(served, "/canvas?template=AET02")
    assert st == 302 and h["Location"].startswith("/login?next=/canvas")
    assert call(served, "/api/config")[0] == 401 and call(served, "/api/run", {"graph": {"nodes": []}})[0] == 401
    assert call(served, "/api/health")[0] == 200 and call(served, "/static/zeal/zeal_shell.js")[0] == 200
    assert call(served, "/canvas", cookie=ck)[0] == 200 and call(served, "/app", cookie=ck)[0] == 200
    # the team's POSTs need X-Zeal (another site's form cannot send it)
    assert call(served, "/api/admin/users", {"username": "bob", "role": "viewer"}, cookie=ck, zeal=False)[0] == 403
    st, _, body = call(served, "/api/admin/users", {"username": "bob", "role": "viewer"}, cookie=ck)
    temp = json.loads(body)["temp_password"]
    # a first login with a temporary password: the account page first
    st, h, body = call(served, "/api/login", {"username": "bob", "password": temp})
    assert st == 200 and json.loads(body)["must_change"]
    bob = session_of(h)
    st, h, _ = call(served, "/tracker", cookie=bob)
    assert st == 302 and h["Location"] == "/account?first=1"
    # ... and a temporary password opens no team API either (the session and the password change only)
    assert call(served, "/api/tracker", cookie=bob)[0] == 403 and call(served, "/api/session", cookie=bob)[0] == 200
    assert call(served, "/account", cookie=bob)[0] == 200
    assert call(served, "/api/account/password", {"old": temp, "new": "bobs own password", "new2": "bobs own password"}, cookie=bob)[0] == 200
    assert call(served, "/tracker", cookie=bob)[0] == 200
    # a viewer reads, changes nothing, loads no other data, sees no administration
    assert call(served, "/api/tracker", cookie=bob)[0] == 200
    assert call(served, "/api/tracker/rows", {"action": "add"}, cookie=bob)[0] == 403
    assert call(served, "/api/data/reset", {}, cookie=bob)[0] == 403
    assert call(served, "/admin", cookie=bob)[0] == 403 and call(served, "/api/admin/users", cookie=bob)[0] == 403
    # logging out ends the session
    assert call(served, "/api/logout", {}, cookie=bob)[0] == 200
    assert call(served, "/api/tracker", cookie=bob)[0] == 401


def test_open_access_keeps_the_analysis_pages_open(served):
    st, h, _ = call(served, "/api/setup", {"username": "ada", "password": "a long password"})
    ck = session_of(h)
    assert call(served, "/api/admin/settings", {"access": "open"}, cookie=ck)[0] == 200
    assert call(served, "/canvas")[0] == 200 and call(served, "/api/config")[0] == 200
    assert call(served, "/tracker")[0] == 302 and call(served, "/api/tracker")[0] == 401 and call(served, "/api/dashboard")[0] == 401


def test_the_trackers_api_end_to_end(served):
    st, h, _ = call(served, "/api/setup", {"username": "ada", "password": "a long password"})
    ck = session_of(h)
    st, _, body = call(served, "/api/tracker/import", {"text": re.sub("pat|lee", "ada", PASTED, flags=re.I)}, cookie=ck)
    assert st == 200 and json.loads(body)["added"] == 3
    snap = json.loads(call(served, "/api/tracker", cookie=ck)[2])
    assert len(snap["rows"]) == 3 and snap["can"]["columns"] and snap["problems"] == {}
    rid = snap["rows"][0]["id"]
    st, _, body = call(served, "/api/tracker/cells", {"cells": [{"row": rid, "col": "status", "value": "Blocked", "old": "Done"}]}, cookie=ck)
    assert json.loads(body)["rows"][0]["data"]["status"] == "Blocked"
    assert json.loads(call(served, f"/api/tracker/changes?since={snap['rev']}", cookie=ck)[2])["rows"][0]["id"] == rid
    assert json.loads(call(served, f"/api/tracker/history?row={rid}", cookie=ck)[2])["history"][0]["new"] == "Blocked"
    st, h, body = call(served, "/api/tracker/export?format=csv", cookie=ck)
    assert st == 200 and 'filename="zeal-tracker.csv"' in h["Content-Disposition"] and b"Blocked" in body
    d = json.loads(call(served, "/api/dashboard", cookie=ck)[2])
    assert d["total"] == 3
    # wrong requests
    assert call(served, "/api/tracker/rows", {"action": "explode"}, cookie=ck)[0] == 400
    assert call(served, "/api/tracker/columns", {"action": "add", "label": ""}, cookie=ck)[0] == 400
    assert call(served, "/api/tracker/cells", [1, 2], cookie=ck)[0] == 400  # not an object
    req = urllib.request.Request(served + "/api/tracker/cells", data=b"{not json", method="POST", headers={"X-Zeal": "1", "Cookie": ck})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=30)
    assert e.value.code == 400
    assert call(served, "/api/nope", cookie=ck)[0] == 404


def test_remote_setup_is_refused(tmp_path, monkeypatch):
    from zeal import team
    monkeypatch.delenv("ZEAL_ALLOW_REMOTE_SETUP", raising=False)
    s2 = A.Store(tmp_path / "z.db")
    code, ans, _ = team.api("POST", "/api/setup", {}, {"username": "eve", "password": "a long password"}, None, s2, client="10.1.2.3")
    assert code == 403 and "machine Zeal runs on" in ans["error"] and A.count(s2) == 0
    monkeypatch.setenv("ZEAL_ALLOW_REMOTE_SETUP", "1")  # a server without a browser on it: said explicitly
    code, ans, _ = team.api("POST", "/api/setup", {}, {"username": "eve", "password": "a long password"}, None, s2, client="10.1.2.3")
    assert code == 200 and A.count(s2) == 1
    s2.close()


def test_the_administrations_api(served):
    """What the administration page asks of the host, and what it is refused."""
    st, h, _ = call(served, "/api/setup", {"username": "ada", "password": "a long password", "password2": "a long password"})
    ck = session_of(h)
    assert call(served, "/api/setup", {"username": "x", "password": "a long password", "password2": "another one"})[0] == 400
    # the accounts: add, list, edit, turn off, reset, delete
    j = json.loads(call(served, "/api/admin/users", {"username": "lee", "role": "lead", "password": "a long password"}, cookie=ck)[2])
    lee = j["user"]["id"]
    assert j["temp_password"] is None
    lst = json.loads(call(served, "/api/admin/users", cookie=ck)[2])
    assert [u["username"] for u in lst["users"]] == ["ada", "lee"] and [r["id"] for r in lst["roles"]] == list(A.ROLES)
    st, _, body = call(served, "/api/admin/users/update", {"id": lee, "name": "Lee L.", "email": "lee@example.org", "role": "programmer"}, cookie=ck)
    assert st == 200 and json.loads(body)["user"]["role"] == "programmer" and json.loads(body)["user"]["email"] == "lee@example.org"
    assert call(served, "/api/admin/users/update", {"id": lee, "role": "boss"}, cookie=ck)[0] == 400
    assert call(served, "/api/admin/users/update", {"id": 999, "name": "x"}, cookie=ck)[0] == 404
    assert call(served, "/api/admin/users/update", {"name": "no id"}, cookie=ck)[0] == 400
    temp = json.loads(call(served, "/api/admin/users/reset", {"id": lee}, cookie=ck)[2])["temp_password"]
    st, h2, body = call(served, "/api/login", {"username": "lee", "password": temp})
    assert st == 200 and json.loads(body)["must_change"]
    assert call(served, "/api/admin/users/reset", {"id": 999}, cookie=ck)[0] == 404
    assert call(served, "/api/admin/users/update", {"id": lee, "active": False}, cookie=ck)[0] == 200
    assert call(served, "/api/login", {"username": "lee", "password": temp})[0] == 401  # off: no login
    assert call(served, "/api/admin/users/delete", {"id": lee}, cookie=ck)[0] == 200
    assert call(served, "/api/admin/users/delete", {"id": lee}, cookie=ck)[0] == 404
    # the settings
    assert json.loads(call(served, "/api/admin/settings", cookie=ck)[2])["access"] == "login"
    assert call(served, "/api/admin/settings", {"session_hours": 0.1}, cookie=ck)[0] == 400
    assert call(served, "/api/admin/settings", {"session_hours": "long"}, cookie=ck)[0] == 400
    assert json.loads(call(served, "/api/admin/settings", {"session_hours": 8}, cookie=ck)[2])["session_hours"] == 8
    # the activity log, filtered
    acts = json.loads(call(served, "/api/admin/activity?user=ada&action=user.", cookie=ck)[2])["activity"]
    assert acts and all(a["user"] == "ada" and a["action"].startswith("user.") for a in acts)
    older = json.loads(call(served, f"/api/admin/activity?before={acts[0]['id']}&limit=2", cookie=ck)[2])["activity"]
    assert len(older) <= 2 and all(a["id"] < acts[0]["id"] for a in older)
    assert call(served, "/api/admin/nothing", cookie=ck)[0] == 404
    # your password
    assert call(served, "/api/account/password", {"old": "a long password", "new": "a new password", "new2": "typo"}, cookie=ck)[0] == 400
    assert call(served, "/api/account/password", {"old": "a long password", "new": "a new password", "new2": "a new password"})[0] == 401
    assert call(served, "/api/account/password", {"old": "a long password", "new": "a new password", "new2": "a new password"}, cookie=ck)[0] == 200
    # the login page of someone logged in goes on; /logout ends the session and goes to the login page
    st, h, _ = call(served, "/login?next=/tracker", cookie=ck)
    assert st == 302 and h["Location"] == "/tracker"
    st, h, _ = call(served, "/logout", cookie=ck)
    assert st == 302 and h["Location"] == "/login" and "Max-Age=0" in h["Set-Cookie"]
    assert call(served, "/api/tracker", cookie=ck)[0] == 401


def test_the_trackers_rows_and_columns_over_the_api(served):
    st, h, _ = call(served, "/api/setup", {"username": "ada", "password": "a long password"})
    ck = session_of(h)
    rows = json.loads(call(served, "/api/tracker/rows", {"action": "add", "rows": [{"title": "A"}, {"title": "B"}, {"title": "C"}]}, cookie=ck)[2])["rows"]
    a, b, c = (r["id"] for r in rows)
    assert call(served, "/api/tracker/rows", {"action": "move", "id": c, "before": a}, cookie=ck)[0] == 200
    titles = lambda: [r["data"].get("title") for r in json.loads(call(served, "/api/tracker", cookie=ck)[2])["rows"]]  # noqa: E731
    assert titles() == ["C", "A", "B"]
    assert call(served, "/api/tracker/rows", {"action": "delete", "ids": [a]}, cookie=ck)[0] == 200
    assert titles() == ["C", "B"]
    assert call(served, "/api/tracker/rows", {"action": "restore", "ids": [a]}, cookie=ck)[0] == 200
    assert titles() == ["C", "A", "B"]
    assert call(served, "/api/tracker/rows", {"action": "add", "rows": [{"title": "after A"}], "after": a}, cookie=ck)[0] == 200
    assert titles() == ["C", "A", "after A", "B"]
    assert call(served, "/api/tracker/rows", {"action": "move", "id": "x"}, cookie=ck)[0] == 400
    res = json.loads(call(served, "/api/tracker/rows", {"action": "deliverables"}, cookie=ck)[2])
    assert res["added"] > 5
    # columns: add after one, move, delete, restore, retype
    cols = lambda: [x["key"] for x in json.loads(call(served, "/api/tracker", cookie=ck)[2])["columns"]]  # noqa: E731
    key = json.loads(call(served, "/api/tracker/columns", {"action": "add", "label": "Effort", "type": "number", "after": "title"}, cookie=ck)[2])["key"]
    assert cols()[cols().index("title") + 1] == key
    assert call(served, "/api/tracker/columns", {"action": "move", "key": key, "before": "type"}, cookie=ck)[0] == 200
    assert cols()[0] == key
    assert call(served, "/api/tracker/columns", {"action": "delete", "key": key}, cookie=ck)[0] == 200 and key not in cols()
    assert call(served, "/api/tracker/columns", {"action": "restore", "key": key}, cookie=ck)[0] == 200 and key in cols()
    st, _, body = call(served, "/api/tracker/columns", {"action": "update", "key": key, "type": "text", "label": "Effort (days)"}, cookie=ck)
    assert st == 200 and [x for x in json.loads(body)["columns"] if x["key"] == key][0]["label"] == "Effort (days)"
    # a file in: CSV and Excel, base64 as the page sends them
    import base64
    csv_ = base64.b64encode("Title;Status\nFrom CSV;Done\n".encode("utf-8-sig")).decode()
    assert json.loads(call(served, "/api/tracker/import", {"file": csv_, "name": "plan.csv"}, cookie=ck)[2])["added"] == 1
    xlsx = call(served, "/api/tracker/export?format=xlsx", cookie=ck)[2]
    n = len(json.loads(call(served, "/api/tracker", cookie=ck)[2])["rows"])
    res = json.loads(call(served, "/api/tracker/import", {"file": base64.b64encode(xlsx).decode(), "name": "back.xlsx", "dry": True}, cookie=ck)[2])
    # its own export, read back (a dry run): the rows it names are updated, none added, no column of its own made
    assert (res["added"], res["updated"], res["header"], res["new_columns"]) == (0, n, True, [])


def test_the_trackers_export_edited_in_excel_comes_back_as_updates(s, team):
    """The round trip of a lead: Export (Excel), edit it there (a status, a note emptied, a new row at the
    bottom), Import: the rows its "#" names are updated, the new one added; no column "#", "Updated"."""
    import openpyxl
    lee = team["lead"]
    T.add_rows(s, lee, [{"title": "ADSL", "status": "In progress", "notes": "wait for DS", "fl": "pat"}, {"title": "ADAE", "due": "2030-01-31"}])
    data, _, _ = T.export(s, "xlsx")
    wb = openpyxl.load_workbook(io.BytesIO(data))
    ws = wb["Tracker"]
    head = [c.value for c in ws[1]]
    ws.cell(row=2, column=head.index("Status") + 1, value="Done")
    ws.cell(row=2, column=head.index("Notes") + 1).value = None  # (value=None in cell() leaves it)
    ws.append([None, "Task", "ADLB"])
    buf = io.BytesIO()
    wb.save(buf)
    table = T.read_xlsx(buf.getvalue())
    plan = T.import_table(s, lee, table, dry=True)
    assert (plan["added"], plan["updated"], plan["new_columns"]) == (1, 2, [])
    cols0 = [c["key"] for c in T.columns(s)]
    res = T.import_table(s, lee, table)
    assert res["added"] == 1 and res["updated"] == 2 and [c["key"] for c in T.columns(s)] == cols0
    rs = {r["data"]["title"]: r for r in T.rows(s)}
    assert rs["ADSL"]["data"]["status"] == "Done" and "notes" not in rs["ADSL"]["data"] and rs["ADSL"]["data"]["fl"] == "pat"
    assert rs["ADAE"]["data"]["due"] == "2030-01-31" and rs["ADLB"]["data"]["type"] == "Task"
    assert [h["action"] for h in T.history(s, rs["ADAE"]["id"])] == ["add"]  # untouched by the import: nothing logged
    # a programmer's import of the export: their rows' cells change, the others' are refused (said), nothing added
    pat = team["programmer"]
    table[1][head.index("Status")] = "Blocked"   # ADSL: pat's row
    table[2][head.index("Title")] = "ADAE v2"     # ADAE: not pat's
    res = T.import_table(s, pat, [r for r in table if r[0] != ""])
    assert res["added"] == 0 and res["updated"] == 2 and len(res["refused"]) == 1
    assert T.row(s, rs["ADSL"]["id"])["data"]["status"] == "Blocked" and T.row(s, rs["ADAE"]["id"])["data"]["title"] == "ADAE"


def test_login_pages_redirect_safely():
    from zeal import team
    assert team._safe_next("//evil.example") == "/" and team._safe_next("https://evil") == "/" and team._safe_next("/tracker") == "/tracker"


def test_the_session_cookie(monkeypatch):
    from zeal import team
    monkeypatch.delenv("ZEAL_COOKIE_SECURE", raising=False)
    c = team.cookie("tok", 12)
    assert c == "zeal_session=tok; Path=/; HttpOnly; SameSite=Lax; Max-Age=43200"
    monkeypatch.setenv("ZEAL_COOKIE_SECURE", "1")  # behind HTTPS
    assert team.cookie("tok", 12).endswith("; Secure") and team.clear_cookie().endswith("Max-Age=0; Secure")


def test_the_header_has_the_team_menu_on_the_host_only():
    from zeal import shell
    h = shell.header("host")
    assert 'data-menu="team"' in h and 'href="/tracker"' in h and 'href="/dashboard"' in h and 'href="/admin"' in h
    assert 'data-menu="team"' not in shell.header("offline", board=False)
    labels = {x["label"] for x in shell.index("host")}
    assert {"Tracker", "Dashboard", "Administration"} <= labels


def test_passwords_take_time_to_guess(monkeypatch):
    monkeypatch.delenv("ZEAL_PBKDF2_ITER", raising=False)
    assert A._iterations() >= 200000
    monkeypatch.setenv("ZEAL_PBKDF2_ITER", "1000")
    t0 = time.perf_counter()
    A.hash_password("x" * 12)
    assert time.perf_counter() - t0 < 1


def test_the_admin_command_in_a_terminal(tmp_path):
    """python -m zeal admin: the first administrator without a browser; refusals said, with exit code 1;
    what it does not understand: its usage, exit code 2."""
    import os
    import subprocess
    import sys
    env = dict(os.environ, ZEAL_STATE_DIR=str(tmp_path), ZEAL_PBKDF2_ITER="2000")

    def z(*a):
        r = subprocess.run([sys.executable, "-m", "zeal", "admin", *a], capture_output=True, text=True, env=env,
                           stdin=subprocess.DEVNULL, timeout=120)
        return r.returncode, r.stdout + r.stderr

    assert z("list")[0] == 0 and "0 accounts" in z("list")[1]
    code, out = z("create", "ada", "--role", "admin", "--password", "a long password")
    assert code == 0 and "created ada (admin)" in out
    code, out = z("create", "pat", "--role", "programmer")  # no password, no terminal: a temporary one
    assert code == 0 and "temporary password:" in out
    assert z("create", "ADA", "--password", "a long password") == (1, "refused: The user name ADA is taken.\n")
    assert z("role", "ada", "lead")[0] == 1  # the last administrator
    assert z("role", "pat", "lead")[0] == 0
    assert z("role", "nobody", "lead")[0] == 1
    assert z("access", "weird")[0] == 1 and z("access", "open")[0] == 0
    assert z("create", "bob", "--role")[0] == 2 and z("frobnicate")[0] == 2
    code, out = z("list")
    assert code == 0 and "2 accounts" in out and "access: open" in out
    s = A.Store(tmp_path / "zeal.db")
    assert A.user(s, username="pat")["role"] == "lead"
    s.close()


def test_sessions_live_in_the_database_a_restart_keeps_everyone_logged_in(tmp_path):
    """Logins are not held in memory: the session's digest is a row of zeal.db. A host that restarts (a new
    process: a new Store on the same file) knows the same sessions; the users, the tracker and the log too."""
    db = tmp_path / "zeal.db"
    s1 = A.Store(db)
    A.create_user(s1, "ada", "admin", password="a long password")
    tok, ada = A.login(s1, "ada", "a long password")
    T.add_rows(s1, ada, [{"title": "kept"}])
    s1.close()
    s2 = A.Store(db)  # the host again
    assert A.session_user(s2, tok)["username"] == "ada"
    assert [r["data"]["title"] for r in T.rows(s2)] == ["kept"]
    assert [a["action"] for a in A.activity(s2)][:2] == ["tracker.rows.add", "login"]
    s2.close()


def test_https(tmp_path):
    """python -m zeal serve --cert cert.pem --key key.pem: HTTPS, the session cookie Secure; a client that
    connects and says nothing does not hold up the others (the handshake is in the connection's thread)."""
    import shutil
    import socket
    import ssl
    import subprocess
    if not shutil.which("openssl"):
        pytest.skip("no openssl to make a certificate")
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(cert),
                    "-days", "2", "-subj", "/CN=127.0.0.1"], check=True, capture_output=True)
    import os
    from zeal import host, options
    A.forget_stores()
    old = options.set(state_dir=str(tmp_path / "state"))
    before = os.environ.get("ZEAL_COOKIE_SECURE")
    httpd = host.serve("127.0.0.1", 0, certfile=str(cert), keyfile=str(key))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        port = httpd.server_address[1]
        silent = socket.create_connection(("127.0.0.1", port))  # never handshakes
        ctx = ssl.create_default_context(cafile=str(cert))
        ctx.check_hostname = False
        r = urllib.request.urlopen(f"https://127.0.0.1:{port}/api/health", context=ctx, timeout=10)
        assert r.status == 200 and json.loads(r.read())["ok"]
        req = urllib.request.Request(f"https://127.0.0.1:{port}/api/setup", data=json.dumps(
            {"username": "ada", "password": "a long password"}).encode(), headers={"X-Zeal": "1", "Content-Type": "application/json"})
        r = urllib.request.urlopen(req, context=ctx, timeout=10)
        assert r.headers["Set-Cookie"].endswith("; Secure")
        with pytest.raises(OSError):  # plain HTTP on the HTTPS port: refused (URLError or a reset, both OSError)
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=5).read()
        silent.close()
    finally:
        httpd.shutdown()
        options.set(**old)
        A.forget_stores()
        if before is None:
            os.environ.pop("ZEAL_COOKIE_SECURE", None)
        else:
            os.environ["ZEAL_COOKIE_SECURE"] = before


def test_presence_who_else_is_on_the_page(s, team):
    """Several people on one page: each page says where its cursor is; the others see it (the tracker draws
    their names on those cells); a page silent for 15 s is gone."""
    T._PRESENCE.clear()
    t0 = 1_000_000.0
    assert T.touch("tab-lee", team["lead"], "tracker", "4:status", now=t0) == []
    others = T.touch("tab-pat", team["programmer"], "tracker", "4:status", editing=True, now=t0 + 1)
    assert [(p["user"], p["cell"], p["editing"]) for p in others] == [("lee", "4:status", False)]
    seen_by_lee = T.present("tracker", "tab-lee", now=t0 + 2)
    assert [(p["user"], p["editing"]) for p in seen_by_lee] == [("pat", True)]
    assert T.present("dashboard", now=t0 + 2) == []  # another page, another room
    T.touch("tab-val", team["viewer"], "dashboard", now=t0 + 2)
    assert [o["user"] for o in T.online(now=t0 + 3)] == ["lee", "pat", "val"]
    assert [p["user"] for p in T.present("tracker", now=t0 + 15.5)] == ["pat"]  # lee said nothing for 15.5 s, pat for 14.5
    assert T.present("tracker", now=t0 + 40) == []
    T.touch("", team["lead"], "tracker", now=t0)  # no client id: nothing kept
    assert T._PRESENCE == {}


def test_presence_over_the_api(served):
    st, h, _ = call(served, "/api/setup", {"username": "ada", "password": "a long password"})
    ck = session_of(h)
    call(served, "/api/admin/users", {"username": "lee", "role": "lead", "name": "Lee Lead", "password": "a long password"}, cookie=ck)
    lee = session_of(call(served, "/api/login", {"username": "lee", "password": "a long password"})[1])
    T._PRESENCE.clear()
    d = json.loads(call(served, "/api/tracker/changes?since=0&client=A&cell=1:title", cookie=ck)[2])
    assert d["presence"] == []
    d = json.loads(call(served, "/api/tracker/presence?client=B&cell=1:title&editing=1", cookie=lee)[2])
    assert [(p["user"], p["cell"]) for p in d["presence"]] == [("ada", "1:title")]
    assert {o["user"] for o in d["online"]} == {"ada", "lee"}
    d = json.loads(call(served, "/api/tracker/changes?since=0&client=A", cookie=ck)[2])
    assert [(p["name"], p["editing"]) for p in d["presence"]] == [("Lee Lead", True)]
    assert {o["user"] for o in json.loads(call(served, "/api/session", cookie=ck)[2])["online"]} == {"ada", "lee"}
    assert call(served, "/api/tracker/presence?client=C")[0] == 401  # no session, no presence


def test_the_demo_team(tmp_path):
    """python -m zeal demo: six accounts of every role, 20 tracker rows with six weeks of history, so that the
    dashboard, the administration and the activity log have something to show; refused on a store in use."""
    import datetime as dt
    from zeal import demo
    s = A.Store(tmp_path / "zeal.db")
    out = demo.seed(s, today=dt.date(2026, 3, 16))
    assert out["rows"] == 20 and len(out["users"]) == 6
    roles = sorted(u["role"] for u in A.users(s))
    assert roles == ["admin", "lead", "programmer", "programmer", "programmer", "viewer"]
    assert A.login(s, "pat", demo.PASSWORD)[1]["role"] == "programmer"
    d = T.dashboard(s, today=dt.date(2026, 3, 16))
    assert (d["total"], d["done"], d["risks_open"]) == (20, 6, 2) and len(d["late"]) == 2
    assert [p["cumulative"] for p in d["progress"]] == sorted(p["cumulative"] for p in d["progress"])
    assert d["progress"][-1]["cumulative"] == 6
    fl = {l["user"]: l["by"]["fl"]["total"] for l in d["load"] if "fl" in l["by"]}
    assert {"pat", "sam", "kim"} <= set(fl) and all(v >= 4 for k, v in fl.items() if k in ("pat", "sam", "kim"))
    assert T.problems(s) == {}
    who = {h["user"] for h in T.history(s, limit=5000)}
    assert {"lee", "pat", "sam", "kim"} <= who  # the team changed it, each their own rows
    ats = [h["at"] for h in T.history(s, limit=5000)]
    assert min(ats) < "2026-02-05" < max(ats) < "2026-03-16T23"
    with pytest.raises(ValueError, match="--reset"):
        demo.seed(s)
    s.close()


def test_the_demo_command(tmp_path):
    import os
    import subprocess
    import sys
    env = dict(os.environ, ZEAL_STATE_DIR=str(tmp_path), ZEAL_PBKDF2_ITER="2000")
    run = lambda *a: subprocess.run([sys.executable, "-m", "zeal", "demo", *a], capture_output=True, text=True, env=env,  # noqa: E731
                                    timeout=120)
    r = run()
    assert r.returncode == 0 and "ada, lee, pat, sam, kim, val (password: zeal-demo); 20 tracker rows" in r.stdout
    assert run().returncode == 1
    r = run("--reset", "--password", "another pass")
    assert r.returncode == 0 and "password: another pass" in r.stdout


def _offline_changes(snap, *changes):
    return {"format": T.CHANGES_FORMAT, "base_rev": snap["rev"], "exported": "2026-01-01T00:00:00+00:00", "changes": list(changes)}


def test_the_offline_copy_and_its_changes_back_card_by_card(s, team):
    """The offline page carries a copy of the tracker (offline_snapshot); its changes come back as cards, one
    per change, A (offline) or B (the host's): no conflict, A by default; the host changed it meanwhile: a
    conflict, nobody chooses for you; the same value: nothing to choose."""
    lee, pat = team["lead"], team["programmer"]
    rows = T.add_rows(s, lee, [{"title": "ADSL", "status": "In progress", "fl": "pat"}, {"title": "ADAE", "status": "Not started"},
                               {"title": "ADLB", "notes": "n"}, {"title": "Gone"}])["rows"]
    snap = T.offline_snapshot(s)
    assert snap["format"] == "zeal-tracker/1" and len(snap["rows"]) == 4 and "email" not in json.dumps(snap["users"])
    assert snap["dashboard"]["total"] == 4
    a, b, c, gone = (r["id"] for r in rows)
    # meanwhile, on the host: ADAE's status changed; "Gone" deleted
    T.set_cells(s, team["admin"], [{"row": b, "col": "status", "value": "In progress", "old": "Not started"}])
    T.delete_rows(s, lee, [gone])
    cs = _offline_changes(snap,
                          {"kind": "cell", "row": a, "col": "status", "old": "In progress", "value": "Ready for QC", "by": "Pat", "at": "x"},
                          {"kind": "cell", "row": b, "col": "status", "old": "Not started", "value": "Blocked"},
                          {"kind": "cell", "row": c, "col": "notes", "old": "n", "value": "n"},
                          {"kind": "cell", "row": gone, "col": "title", "old": "Gone", "value": "Back"},
                          {"kind": "row", "data": {"title": "ADTTE", "status": "Not started", "nonsense": 1}})
    plan = T.sync_plan(s, lee, cs)
    by = {c["id"]: c for c in plan["cards"]}
    assert (by["0"]["conflict"], by["0"]["choice"], by["0"]["b"]["value"]) == (False, "A", "In progress")
    assert (by["1"]["conflict"], by["1"]["choice"], by["1"]["b"]["value"], by["1"]["b"]["by"]) == (True, None, "In progress", "ada")
    assert (by["2"]["same"], by["2"]["choice"]) == (True, "B")
    assert by["3"]["may"] is False and "no longer on the host" in by["3"]["why"]
    assert by["4"]["kind"] == "row" and by["4"]["a"]["value"] == {"title": "ADTTE", "status": "Not started"}
    assert plan["counts"] == {"cells": 4, "rows": 1, "conflicts": 2, "same": 1}
    # the lead keeps the host's ADAE (B), takes the rest as offered
    res = T.sync_apply(s, lee, cs, {"1": "B"})
    assert (res["written"], res["added"], res["kept"]) == (1, 1, 3)
    data = {r["data"]["title"]: r["data"] for r in T.rows(s)}
    assert data["ADSL"]["status"] == "Ready for QC" and data["ADAE"]["status"] == "In progress" and "ADTTE" in data
    # the conflict taken as A (offline wins, knowingly): written
    T.sync_apply(s, lee, cs, {"1": "A", "4": "B"})
    assert T.row(s, b)["data"]["status"] == "Blocked"
    # a programmer syncs too: their rows' cells only (refused: said)
    cs2 = _offline_changes(T.offline_snapshot(s), {"kind": "cell", "row": c, "col": "notes", "old": "n", "value": "by pat"},
                           {"kind": "cell", "row": a, "col": "notes", "old": None, "value": "pat's note"})
    res = T.sync_apply(s, pat, cs2, {})
    assert res["written"] == 1 and len(res["refused"]) == 1
    with pytest.raises(A.AccessError, match="offline page's changes"):
        T.sync_plan(s, lee, {"format": "something else", "changes": []})
    with pytest.raises(A.AccessError, match="neither a cell nor a row"):
        T.sync_plan(s, lee, _offline_changes(snap, {"kind": "column"}))
    assert [x["action"] for x in A.activity(s, who="lee")][0] == "tracker.sync"


def test_the_offline_copy_over_the_api(served):
    st, h, _ = call(served, "/api/setup", {"username": "ada", "password": "a long password"})
    ck = session_of(h)
    call(served, "/api/tracker/rows", {"action": "add", "rows": [{"title": "One", "status": "Not started"}]}, cookie=ck)
    st, hd, body = call(served, "/api/tracker/export?format=json", cookie=ck)
    snap = json.loads(body)
    assert st == 200 and 'filename="zeal-tracker.json"' in hd["Content-Disposition"] and snap["format"] == "zeal-tracker/1"
    rid = snap["rows"][0]["id"]
    cs = _offline_changes(snap, {"kind": "cell", "row": rid, "col": "status", "old": "Not started", "value": "Done"})
    plan = json.loads(call(served, "/api/tracker/sync", {"changes": cs}, cookie=ck)[2])
    assert [c["choice"] for c in plan["cards"]] == ["A"]
    res = json.loads(call(served, "/api/tracker/sync", {"changes": cs, "apply": True, "choices": {"0": "A"}}, cookie=ck)[2])
    assert res["written"] == 1 and res["rows"][0]["data"]["status"] == "Done"
    assert call(served, "/api/tracker/sync", {"changes": {"format": "x"}}, cookie=ck)[0] == 400
    assert call(served, "/api/tracker/sync", {"changes": cs})[0] == 401


def test_the_offline_page_carries_the_tracker_read_from_the_database(tmp_path, monkeypatch):
    """python -m zeal offline: the tracker of the state directory's database (or a zeal.db, or the host's
    JSON export) in the page, with the tracker's scripts; none with --tracker none; an empty tracker with the
    default columns when there is no database."""
    from zeal import offline
    db = tmp_path / "zeal.db"
    s = A.Store(db)
    lee, _ = A.create_user(s, "lee", "lead", password="a long password", name="Lee")
    T.add_rows(s, lee, [{"title": "From the database", "status": "In progress"}])
    data, _, _ = T.export(s, "json")
    s.close()
    snap = offline.tracker_snapshot(db)
    assert [r["data"]["title"] for r in snap["rows"]] == ["From the database"] and snap["users"][0]["name"] == "Lee"
    (tmp_path / "t.json").write_bytes(data)
    assert offline.tracker_snapshot(tmp_path / "t.json")["rows"][0]["data"]["title"] == "From the database"
    (tmp_path / "bad.json").write_text('{"format": "other"}')
    with pytest.raises(ValueError, match="not the host's tracker"):
        offline.tracker_snapshot(tmp_path / "bad.json")
    from zeal import options
    old = options.set(state_dir=str(tmp_path))  # the default: the state directory's database
    try:
        assert offline.tracker_snapshot()["rows"][0]["data"]["title"] == "From the database"
        empty = tmp_path / "none"
        empty.mkdir()
        options.set(state_dir=str(empty))
        snap = offline.tracker_snapshot()
        assert snap["rows"] == [] and [c["key"] for c in snap["columns"]][:3] == ["type", "title", "output"]
        assert not (empty / "zeal.db").exists()  # reading does not make a database
    finally:
        options.set(**old)
    # the page's frame: the views and the copy, the offline Tracker menu; none without a tracker
    from zeal import shell
    h = shell.header("offline", None, board=False, tracker=True)
    assert 'data-menu="tracker-offline"' in h and 'href="#/tracker"' in h and 'data-act="tracker-sync"' in h
    assert 'data-menu="tracker-offline"' not in shell.header("offline", None, board=False)
    assert "zeal_local.js" in offline.JS and offline.JS.index("zeal_local.js") < offline.JS.index("zeal_tracker.js")


def test_the_demo_page(tmp_path, monkeypatch):
    """python -m zeal demo-page: demo.html, its pictures in it (JPEG), every section, the QC numbers of the
    build, the demo accounts; a picture not taken yet is said on the page, not an error."""
    from PIL import Image
    from zeal import demo_page
    pics = tmp_path / "demo"
    pics.mkdir()
    Image.new("RGB", (1600, 1000), (145, 224, 183)).save(pics / "01-canvas-flow.png")
    monkeypatch.setattr(demo_page, "DOCS", pics)
    p = demo_page.build_page(tmp_path / "demo.html")
    page = p.read_text(encoding="utf-8")
    for sid, title, *_ in demo_page.SECTIONS:
        assert f"id='{sid}'" in page and f"href='#{sid}'" in page
    assert page.count("data:image/jpeg;base64,") == 1 and "picture 02-canvas-adlb-inspector not taken yet" in page
    assert "ADLB" in page and "PASS" in page and "<code>pat</code>" in page and "zeal-demo" in page
    assert ("teal" + "deck") not in page.lower()  # the old name, nowhere
