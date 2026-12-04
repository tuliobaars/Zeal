# SPDX-License-Identifier: MIT
"""The tracker's copy in the offline page (www/zeal_offline_team.js) reads values and counts the dashboard as the
host does (zeal/tracker.py): the same cases through both, in node and in Python. A copy edited offline gives, on
the host, what the page showed; the offline page's build carries the copy (zeal/offline.py tracker_copy())."""
import datetime as dt
import json
import shutil
import subprocess

import pytest

from zeal import accounts as A
from zeal import demo, offline
from zeal import tracker as T
from zeal.paths import WWW

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node runs the offline page's script")
SCRIPT = WWW / "zeal_offline_team.js"


def node(snapshot, program: str):
    """Run zeal_offline_team.js in node (a window of its own, localStorage in memory) with a copy, then `program`."""
    js = f"""
global.window = {{ ZealOfflineBoot: {{ tracker: JSON.parse(require("fs").readFileSync(0, "utf8")) }} }};
const store = {{}};
global.localStorage = {{ getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => {{ store[k] = String(v); }}, removeItem: (k) => {{ delete store[k]; }} }};
require({json.dumps(str(SCRIPT))});
const T = window.ZealOfflineTeam;
(async () => {{ const out = await (async () => {{ {program} }})(); process.stdout.write(JSON.stringify(out)); }})().catch((e) => {{ console.error(e); process.exit(1); }});
"""
    r = subprocess.run(["node", "-e", js], input=json.dumps(snapshot), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@pytest.fixture(scope="module")
def demo_copy(tmp_path_factory):
    s = A.Store(tmp_path_factory.mktemp("demo") / "zeal.db")
    demo.seed(s, today=dt.date.today())
    yield s, T.export_snapshot(s)
    s.close()


CASES = {
    "date": ["2024-05-31", "2024/5/31", "31/05/2024", "31.05.2024", "5/31/2024", "05/06/2024", "31/05/24", "31 May 2024", "31-May-24",
             "May 31, 2024", "45443", "2024-05-31T10:00:00", "31/02/2024", "soon", "", "12", " 2024-01-02 "],
    "number": ["3", "2,5", "1.234,5", "1,234.5", "-7", "12%", "1e3", "abc", "", " 4 "],
    "check": ["yes", "Y", "x", "done", "oui", "no", "N", "-", "nein", "maybe", "TRUE", "false"],
    "select": ["done", "Done", "IN QC", "whatever"],
    "user": ["pat", "PAT", "Pat Okafor", "pat@example.org", "nobody"],
    "link": ["https://example.org", "mailto:a@b.c", "/tracker", "example.org"],
    "output": ["aet02", "AET02 ", "not an id!"],
    "text": ["  spaced  ", "x" * 20],
}


def test_values_are_read_alike_offline_and_on_the_host(demo_copy):
    s, snap = demo_copy
    cols = {t: {"key": t, "label": t.title(), "type": t, "options": []} for t in CASES}  # every type, also those the demo has no column of
    cols.update({c["type"]: c for c in snap["columns"]})
    cols["select"] = next(c for c in snap["columns"] if c["key"] == "status")
    users = [{"username": u["username"], "name": u["name"], "email": u["username"] + "@example.org"} for u in snap["users"]]
    cases = [(t, v) for t, vs in CASES.items() for v in vs]
    js = node(snap, f"const cols = {json.dumps(cols)}, users = {json.dumps(users)};"
                    f"return {json.dumps(cases)}.map(([t, v]) => T.normalize(cols[t], v, users));")
    py = [list(T.normalize(cols[t], v, users)) for t, v in cases]
    diff = [(c, a, b) for c, a, b in zip(cases, js, py) if a != b]
    assert diff == [], diff


def test_the_dashboard_counts_alike_offline_and_on_the_host(demo_copy):
    s, snap = demo_copy
    py = T.dashboard(s, me="offline")
    js = node(snap, "return T.dashboard();")
    for k in ("total", "done", "open", "percent", "risks_open", "matrix", "progress", "groupable"):
        assert js[k] == py[k], k
    for k in ("late", "week", "waiting_qc"):
        assert [x["id"] for x in js[k]] == [x["id"] for x in py[k]], k
    assert js["by"] == py["by"]
    assert js["load"] == py["load"]


def test_an_offline_edit_comes_back_as_the_host_reads_it(demo_copy, tmp_path):
    """Edits made in the offline page (its script, in node) saved as a file, then brought in on the host: the
    values the page showed are the values the host keeps."""
    s, snap = demo_copy
    rid = snap["rows"][3]["id"]
    out = node(snap, f"""
      await T.call("POST", "/api/offline/me", {{ username: "kim" }});
      await T.call("POST", "/api/tracker/cells", {{ cells: [{{ row: {rid}, col: "due", value: "31/12/2030" }}, {{ row: {rid}, col: "status", value: "in qc" }}] }});
      const r = await T.call("POST", "/api/tracker/rows", {{ action: "add", rows: [{{ title: "From the train", status: "done" }}] }});
      await T.call("POST", "/api/tracker/cells", {{ cells: [{{ row: r.rows[0].id, col: "fl", value: "Kim Novak" }}] }});
      const view = await T.call("GET", "/api/tracker");
      return {{ file: await T.call("GET", "/api/offline/changes"), row: view.rows.find((x) => x.id === {rid}).data, added: view.rows.find((x) => x.id < 0).data }};
    """)
    f = out["file"]
    assert f["kind"] == "zeal-tracker-changes" and f["by"]["username"] == "kim" and f["instance"] == snap["instance"]
    assert [c["kind"] for c in f["changes"]] == ["cell", "cell", "row"]
    assert out["row"]["due"] == "2030-12-31" and out["row"]["status"] == "In QC"  # read offline as the host reads
    assert out["added"] == {"title": "From the train", "status": "Done", "fl": "kim"}
    lee = A.public(A.user(s, username="lee"))
    res = T.sync_apply(s, lee, f, None)
    assert (res["cells"], res["rows"]) == (2, 1)
    assert {k: T.row(s, rid)["data"][k] for k in ("due", "status")} == {"due": "2030-12-31", "status": "In QC"}
    assert any(r["data"] == {"title": "From the train", "status": "Done", "fl": "kim"} for r in T.rows(s))


def test_the_offline_build_reads_the_teams_database(tmp_path, monkeypatch):
    s = A.Store(tmp_path / "zeal.db")
    demo.seed(s)
    s.close()
    copy = offline.tracker_copy(str(tmp_path))
    assert copy["kind"] == "zeal-tracker" and len(copy["rows"]) == 20 and copy["instance"] != "local"
    assert all("email" not in u and "pw" not in u for u in copy["users"])
    empty = offline.tracker_copy(str(tmp_path / "none"))
    assert empty["instance"] == "local" and empty["rows"] == [] and len(empty["columns"]) == 11
    assert not (tmp_path / "none" / "zeal.db").exists()  # reading is not creating
