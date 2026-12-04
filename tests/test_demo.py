# SPDX-License-Identifier: MIT
"""The demo (zeal/demo.py): six accounts of every role and twenty tasks over five weeks, a dashboard that has
something to show, never over the team's own state; demo.html, every feature with its picture."""
import datetime as dt
import os
import subprocess
import sys

import pytest

from zeal import accounts as A
from zeal import demo
from zeal import tracker as T


@pytest.fixture
def s(tmp_path):
    st = A.Store(tmp_path / "zeal.db")
    yield st
    st.close()


def test_six_people_of_every_role_and_twenty_tasks(s):
    out = demo.seed(s, today=dt.date(2026, 12, 4))
    assert out["tasks"] == 20 and out["users"] == ["ada", "lee", "pat", "sam", "kim", "val"]
    roles = {u["username"]: u["role"] for u in A.users(s)}
    assert roles == {"ada": "admin", "lee": "lead", "pat": "programmer", "sam": "programmer", "kim": "programmer", "val": "viewer"}
    A.login(s, "val", demo.PASSWORD)  # the demo's password opens every account
    rs = T.rows(s)
    assert len(rs) == 20 and len({r["data"]["title"] for r in rs}) == 20
    assert {r["data"]["type"] for r in rs} == {"Task", "QC", "Risk", "Issue", "Milestone"}
    cols = [c["label"] for c in T.columns(s)]
    assert "Work package" in cols and "Effort (days)" in cols
    assert T.problems(s) == {}  # every value fits its column


def test_the_demo_dashboard_has_something_in_every_chart(s):
    today = dt.date(2026, 12, 4)
    demo.seed(s, today=today)
    d = T.dashboard(s, today=today, me="sam")
    assert (d["total"], d["done"]) == (20, 7)
    assert len(d["late"]) >= 2 and len(d["week"]) >= 4 and len(d["waiting_qc"]) >= 4 and d["risks_open"] == 3
    assert len(d["progress"]) == 7 and d["progress"][-1]["cumulative"] == 7  # done over five weeks, day by day
    assert d["progress"][0]["day"] < d["progress"][-1]["day"] <= today.isoformat()
    assert {x["user"] for x in d["load"]} == {"pat", "sam", "kim", "lee"}
    assert {i["value"] for i in d["by"]["status"]["items"]} == {"Not started", "In progress", "Ready for QC", "In QC", "QC issues", "Done", "Blocked"}
    assert d["matrix"] and sum(map(sum, d["matrix"]["cells"])) == 13
    assert d["mine"]


def test_the_demo_never_writes_over_a_team(s):
    A.create_user(s, "real", "admin", password="a long password")
    with pytest.raises(A.AccessError, match="already"):
        demo.seed(s)
    demo.seed(s, reset=True)  # asked for: the demo's, from scratch
    assert A.user(s, username="real") is None and len(T.rows(s)) == 20
    demo.seed(s, reset=True)  # twice: the same demo
    assert len(T.rows(s)) == 20 and A.count(s) == 6


def test_the_demo_command(tmp_path):
    env = dict(os.environ, ZEAL_PBKDF2_ITER="2000")
    r = subprocess.run([sys.executable, "-m", "zeal", "demo", "--state", str(tmp_path)], capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 0 and '"tasks": 20' in r.stdout and demo.PASSWORD in r.stdout
    r = subprocess.run([sys.executable, "-m", "zeal", "demo", "--state", str(tmp_path)], capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 1 and "refused" in r.stdout
    assert demo.DEMO_STATE.name == "demo-state"  # not instance/: the team's own stays untouched


def test_demo_html_shows_every_feature(tmp_path):
    shots = tmp_path / "shots"
    shots.mkdir()
    (shots / "tracker.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 20)
    html = demo.page(shots)
    for anchor, title, *_ in demo.FEATURES:
        assert f'id="{anchor}"' in html and f'href="#{anchor}"' in html
    assert html.count("data:image/png;base64,") == 1 and html.count('class="missing"') == len(demo.FEATURES) - 1
    assert "@font-face" in html and "Lexend" in html  # Zeal's look, in the page
    assert demo.PASSWORD in html and all(u in html for u, *_ in demo.USERS)
    out = demo.write_page(tmp_path / "demo.html", shots)
    assert out.read_text(encoding="utf-8") == html


def test_the_committed_demo_html_has_every_screenshot():
    from zeal.paths import ZEAL
    p = ZEAL / "demo.html"
    if not p.exists():
        pytest.skip("demo.html not built (python -m zeal demo-page)")
    html = p.read_text(encoding="utf-8")
    assert html.count("data:image/png;base64,") == len(demo.FEATURES) and 'class="missing"' not in html
