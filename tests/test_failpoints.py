# SPDX-License-Identifier: MIT
"""Fail points: what a page, a script or a person can send wrong, and what
Zeal answers. Every case says a clear error with the right status and the
host goes on serving (the last check of each test); nothing is left half
done (an import that fails adds no column); nothing crashes a thread.

Found by the round-6 review of the suite (tests/USE_CASES.md, "Fail points"):
a Content-Length that is not a number (a 500, the handler's thread died),
a negative one (the host read until the client hung up), JSON nested past
Python's recursion limit, a file that is not an Excel workbook given to the
tracker's import (a 500), a header with a name twice (half an import: the
first new column made, then an error), a paste whose first row is data
taken for a header of 200 new columns."""
import base64
import json
import socket
import threading
import urllib.error
import urllib.request

import pytest

from zeal import accounts as A
from zeal import host, options
from zeal import tracker as T


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    A.forget_stores()
    old = options.set(state_dir=str(tmp_path_factory.mktemp("state")))
    httpd = host.serve("127.0.0.1", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    options.set(**old)
    A.forget_stores()


def raw(base, head: str, body: bytes = b"", wait=10.0) -> tuple[int, bytes]:
    """A request sent byte for byte (urllib would fix what is wrong in it)."""
    port = int(base.rsplit(":", 1)[1])
    with socket.create_connection(("127.0.0.1", port), timeout=wait) as s:
        s.sendall(head.encode() + b"\r\n\r\n" + body)
        data = b""
        try:
            while chunk := s.recv(65536):
                data += chunk
        except socket.timeout:
            pass
    if not data:
        return 0, b""
    status = int(data.split(b" ", 2)[1])
    return status, data.split(b"\r\n\r\n", 1)[-1]


def call(base, path, body=None, method=None, headers=None):
    req = urllib.request.Request(base + path, data=None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode()),
                                 method=method, headers=dict({"Content-Type": "application/json", "X-Zeal": "1"}, **(headers or {})))
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def alive(base):
    st, body = call(base, "/api/health")
    assert st == 200 and json.loads(body)["ok"]


def err(body: bytes) -> str:
    return json.loads(body)["error"]


# ---- the request itself ------------------------------------------------------------------------------

@pytest.mark.parametrize("length", ["abc", "-5", "1e3", ""])
def test_a_content_length_that_is_no_length(base, length):
    head = f"POST /api/run HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: {length}\r\nConnection: close"
    st, body = raw(base, head, b'{"graph": {"nodes": []}}', wait=5)
    if length == "":
        assert st in (200, 400)  # no length: an empty body (the host reads nothing)
    else:
        assert st == 400 and "Content-Length" in err(body)
    alive(base)


def test_bodies_that_are_not_a_json_object(base):
    for data, want in ((b"[1, 2]", "a request is a JSON object"), (b'"text"', "a request is a JSON object"),
                       (b"\xff\xfe\x00", "not JSON"), (b"[" * 100000 + b"]" * 100000, "not JSON"), (b"{bad", "not JSON")):
        st, body = call(base, "/api/run", data)
        assert (st, err(body)) == (400, want), data[:10]
    alive(base)


def test_unknown_routes_and_methods(base):
    assert call(base, "/api/nothing")[0] == 404
    assert call(base, "/api/nothing", {})[0] == 404
    assert call(base, "/api/app/tlg?id=NOPE")[0] == 404
    assert call(base, "/api/tracker/nothing", {})[0] == 404
    assert call(base, "/api/admin/nothing")[0] == 404
    assert call(base, "/api/tracker/rows", {"action": "explode"})[0] == 400
    assert call(base, "/api/tracker/columns", {"action": "explode"})[0] == 400
    alive(base)


def test_a_cookie_that_is_not_one(base):
    for ck in ("zeal_session=\x7f\x01", "a=b; ; ;=", "zeal_session=" + "x" * 5000, '"unbalanced'):
        st, _ = call(base, "/api/session", headers={"Cookie": ck})
        assert st == 200
    alive(base)


def test_query_values_of_the_wrong_kind(base):
    assert call(base, "/api/tracker/changes?since=abc")[0] == 400
    assert call(base, "/api/tracker/history?row=abc")[0] == 400
    assert call(base, "/api/tracker/export?format=pdf")[0] == 400
    st, body = call(base, "/api/tracker/history?limit=-1")
    assert st == 200
    alive(base)


# ---- the canvas's API ----------------------------------------------------------------------------------

@pytest.mark.parametrize("body,status", [
    ({"graph": None}, 400), ({"graph": {"nodes": [{"id": "a", "type": "call", "fn": "adam.nope"}]}}, 200),
    ({"graph": {"nodes": [], "edges": "x"}}, 200), ({"graph": {"nodes": []}, "rows": "many"}, 400),
    ({"graph": {"nodes": []}, "rev": "r1"}, 400),
])
def test_a_canvas_that_makes_no_sense(base, body, status):
    st, out = call(base, "/api/run", body)
    assert st == status, out[:200]
    if st == 200:
        nodes = json.loads(out)["nodes"]
        assert all(b.get("state") != "ok" for b in nodes.values())  # an unknown block is said on the block, never run
    alive(base)


@pytest.mark.parametrize("body,needle", [
    ({"graph": {"nodes": []}, "format": "csv"}, "gives nothing"),
    ({"graph": {"nodes": []}, "format": "csv", "node": "n99"}, "gives nothing"),
])
def test_an_export_of_nothing(base, body, needle):
    st, out = call(base, "/api/export", body)
    assert st == 400 and needle in err(out)
    alive(base)


def test_the_data_dialog_with_what_is_not_data(base, tmp_path):
    st, out = call(base, "/api/data/path", {"path": str(tmp_path / "nowhere"), "dry": True})
    assert st == 400
    st, out = call(base, "/api/data/files", {"files": [{"name": "adsl.csv", "data": "!!not base64!!"}], "dry": True})
    assert st == 400
    st, out = call(base, "/api/data/files", {"files": [{"name": "adsl.sas7bdat", "data": base64.b64encode(b"not SAS").decode()}], "dry": True})
    assert st in (200, 400)
    if st == 200:
        assert "adsl" in json.dumps(json.loads(out)["report"]).lower()  # the report says what is wrong with it
    st, out = call(base, "/api/data/source", {"kind": "nonsense", "input": {}})
    assert st == 400
    alive(base)


# ---- the tracker -----------------------------------------------------------------------------------------

def test_an_import_of_what_is_not_a_table(base):
    for body, needle in (({"file": base64.b64encode(b"PK\x03\x04 broken zip").decode(), "name": "plan.xlsx"}, "not an Excel workbook"),
                         ({"file": "@@@", "name": "plan.csv"}, ""),  # not base64: refused, not read as nothing
                         ({"table": "a string"}, "list of rows"), ({"table": [1, 2, 3]}, "list of rows"),
                         ({"table": [["a"]] * (T.MAX_ROWS + 5)}, "Too many rows")):
        st, out = call(base, "/api/tracker/import", body)
        assert st == 400, (body.get("name"), out[:200])
        assert needle in err(out)
    alive(base)


def test_an_import_with_a_name_twice_makes_both_columns_or_none(base):
    cols0 = json.loads(call(base, "/api/tracker")[1])["columns"]
    text = "Title\tBudget\tBudget\tNotes\tStatus\nA\t1\t2\tn\tDone\n"
    st, out = call(base, "/api/tracker/import", {"text": text})
    assert st == 200, out
    res = json.loads(out)
    assert [c["label"] for c in res["new_columns"]] == ["Budget", "Budget (2)"]
    cols = json.loads(call(base, "/api/tracker")[1])["columns"]
    assert len(cols) == len(cols0) + 2
    # the same header again: its names are the tracker's now, mapped, nothing new
    st, out = call(base, "/api/tracker/import", {"text": "Title\tBudget\tBudget (2)\nB\t3\t4\n"})
    assert st == 200 and json.loads(out)["new_columns"] == []
    alive(base)


def test_a_first_row_of_data_is_not_taken_for_a_header_of_many_columns(base):
    cols0 = len(json.loads(call(base, "/api/tracker")[1])["columns"])
    wide = "\t".join(f"Col {i}" for i in range(T.MAX_NEW_COLUMNS + 10)) + "\n" + "\t".join("x" for _ in range(T.MAX_NEW_COLUMNS + 10))
    st, out = call(base, "/api/tracker/import", {"text": wide, "header": True})
    assert st == 400 and "at most at once" in err(out)
    assert len(json.loads(call(base, "/api/tracker")[1])["columns"]) == cols0  # nothing half done
    alive(base)


@pytest.mark.parametrize("cells", [
    [{"row": "abc", "col": "title", "value": "x"}], [{"row": None, "col": None}], [{"row": 10 ** 12, "col": "title", "value": "x"}],
    [{"row": 1, "col": "title", "value": {"nested": [1, 2]}}], [{"row": 1, "col": "due", "value": "x" * 100000}],
])
def test_cells_that_cannot_be(base, cells):
    call(base, "/api/tracker/rows", {"action": "add", "rows": [{"title": "row one"}]})
    st, out = call(base, "/api/tracker/cells", {"cells": cells})
    assert st in (200, 400), out[:200]
    if st == 200:
        res = json.loads(out)
        assert len(res["refused"]) + len(res["problems"]) + len(res["rows"]) >= 1
    alive(base)


def test_a_column_that_cannot_be(base):
    for body, needle in (({"action": "add", "label": "", "type": "text"}, "has a name"),
                         ({"action": "add", "label": "X", "type": "pdf"}, "type is one of"),
                         ({"action": "update", "key": "nope", "label": "Y"}, ""),
                         ({"action": "delete", "key": "title"}, ""),
                         ({"action": "add", "label": "W", "type": "text", "width": "wide"}, "")):
        st, out = call(base, "/api/tracker/columns", body)
        assert st in (400, 404), (body, out[:200])
        assert needle in err(out)
    alive(base)


def test_the_tracker_after_all_that_is_whole(base):
    """After every wrong request above: the tracker reads, exports, and its dashboard adds up."""
    snap = json.loads(call(base, "/api/tracker")[1])
    d = json.loads(call(base, "/api/dashboard")[1])
    assert d["total"] == len(snap["rows"]) and d["done"] + d["open"] == d["total"]
    assert call(base, "/api/tracker/export?format=csv")[0] == 200
    assert call(base, "/api/tracker/export?format=xlsx")[0] == 200
    T.read_xlsx(call(base, "/api/tracker/export?format=xlsx")[1])  # what it exports, it reads back


# ---- round 7: sync, presence, HTTPS ---------------------------------------------------------------------------

def test_sync_of_what_is_not_changes(base):
    for body, want in (({"payload": "x"}, 400), ({"payload": {"changes": "x"}}, 400), ({"payload": {"changes": [1]}}, 400),
                       ({"dry": True, "payload": {"changes": [{"id": "c"}] * 20001}}, 400)):
        assert call(base, "/api/tracker/sync", body)[0] == want, str(body)[:60]
    plan = json.loads(call(base, "/api/tracker/sync", {"dry": True, "payload": {"changes": [
        {"id": "a", "kind": "explode"}, {"id": "b", "kind": "cell", "row": "abc", "col": "title", "value": "x"},
        {"id": "c", "kind": "cell", "row": 10 ** 9, "col": "title", "value": "x"},
        {"id": "d", "kind": "cell", "row": 1, "col": "no_such_column", "value": "x"},
        {"id": "e", "kind": "delete", "row": None}, {"id": "f", "kind": "row", "data": "not a dict"}]}})[1])
    assert [c["status"] for c in plan["cards"]] == ["refused", "gone", "gone", "gone", "gone", "new"]
    res = json.loads(call(base, "/api/tracker/sync", {"payload": {"changes": [{"id": "f", "kind": "row", "data": "x"}]}, "choices": "junk"})[1])
    assert res["rows"] == 1  # a row of nothing: added empty, said
    alive(base)


def test_presence_takes_what_it_is_given(base):
    for body in ({}, {"tab": "x" * 5000, "page": ["no"], "cell": "A1"}, {"tab": 7, "cell": {"row": {"x": 1}, "col": 5}, "editing": "yes"}):
        st, out = call(base, "/api/presence", body)
        assert st == 200 and "here" in json.loads(out)
    assert call(base, "/api/presence")[0] == 200
    alive(base)


def test_https_with_a_certificate_that_is_not_one(tmp_path):
    import subprocess
    import sys
    bad = tmp_path / "cert.pem"
    bad.write_text("not a certificate")
    for args, want in ((["--cert", str(bad), "--key", str(bad)], "could not start"), (["--cert", str(tmp_path / "none.pem")], "could not start"),
                       (["--key", str(bad)], "needs --cert")):
        r = subprocess.run([sys.executable, "-m", "zeal", "serve", "--port", "0", *args], capture_output=True, text=True, timeout=120)
        assert r.returncode != 0 and want in (r.stdout + r.stderr), (args, r.stderr[-300:])
