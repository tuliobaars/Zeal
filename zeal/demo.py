# SPDX-License-Identifier: MIT
"""A demo team: six accounts (one of each role, three programmers) and a
study tracker of 20 tasks, risks, QC items and milestones with six weeks of
history, so that every page (the tracker, the dashboard, the administration,
the activity log) has something to show.

    python -m zeal demo                 # into the state directory (instance/ or ZEAL_STATE_DIR)
    python -m zeal demo --reset         # start again (the state directory's database is replaced)
    python -m zeal demo --password P    # the six accounts' password (default: zeal-demo)

The dates are relative to today: a few tasks are late, a few due this week,
and "Done over time" climbs over the last six weeks.
"""
from __future__ import annotations

import datetime as dt
import json

from . import accounts as A
from . import tracker as T

PASSWORD = "zeal-demo"
TEAM = [  # username, name, role, e-mail
    ("ada", "Ada Lovelace", "admin", "ada@example.org"),
    ("lee", "Lee Chen", "lead", "lee@example.org"),
    ("pat", "Pat Okafor", "programmer", "pat@example.org"),
    ("sam", "Sam Rivera", "programmer", "sam@example.org"),
    ("kim", "Kim Novak", "programmer", "kim@example.org"),
    ("val", "Val Durand", "viewer", "val@example.org"),
]
FLOW = ["Not started", "In progress", "Ready for QC", "In QC", "Done"]

# type, title, output, FL, SL, QC need, final status, priority, risk, due (days from today), WP, effort, notes
TASKS = [
    ("Task", "ADSL: subject level", "ZEAL_ADSL", "pat", "sam", "Independent programming", "Done", "High", "Low", -21, "WP1", 5,
     "Double programmed; the QC compare is clean (400 x 54)"),
    ("Task", "ADAE: adverse events", "ZEAL_ADAE", "sam", "pat", "Independent programming", "Done", "High", "Medium", -14, "WP1", 4,
     "TEAE window: 30 days after the last dose"),
    ("Task", "ADLB: laboratory", "ZEAL_ADLB", "kim", "pat", "Independent programming", "In QC", "High", "Medium", 2, "WP1", 6,
     "CTCAE v5 grades; SI units"),
    ("Task", "ADTTE: time to event", "", "pat", "kim", "Independent programming", "In progress", "Medium", "High", 9, "WP1", 4,
     "Censoring rules waiting on the SAP amendment"),
    ("Task", "ADCM: concomitant medications", "", "sam", "kim", "Code review", "Ready for QC", "Low", "Low", 5, "WP1", 2, ""),
    ("Task", "Demographics (DMT01)", "DMT01", "kim", "sam", "Code review", "Done", "Medium", "Low", -10, "WP2", 1, ""),
    ("Task", "Disposition (DST01)", "DST01", "sam", "kim", "Spot check", "Done", "Medium", "Low", -8, "WP2", 1, ""),
    ("Task", "Safety summary (AET01)", "AET01", "pat", "kim", "Independent programming", "Done", "High", "Low", -5, "WP2", 2, ""),
    ("Task", "AEs by SOC and term (AET02)", "AET02", "pat", "sam", "Independent programming", "QC issues", "High", "Medium", -2, "WP2", 2,
     "QC: two preferred terms counted twice in one subject; fix in ADAE AOCCPFL?"),
    ("Task", "AEs by grade (AET04)", "AET04", "kim", "pat", "Independent programming", "In progress", "High", "Medium", 4, "WP2", 2, ""),
    ("Task", "Lab values by visit (LBT01)", "LBT01", "kim", "sam", "Code review", "Not started", "Medium", "Low", 12, "WP2", 2, ""),
    ("Task", "Lab shifts (LBT04)", "LBT04", "sam", "kim", "Code review", "Not started", "Medium", "Medium", 16, "WP2", 2, ""),
    ("Task", "Kaplan-Meier plot (KMG01)", "KMG01", "pat", "kim", "Independent programming", "Ready for QC", "Medium", "Medium", 3, "WP3", 3, ""),
    ("Task", "Time to event table (TTET01)", "TTET01", "sam", "pat", "Independent programming", "In progress", "Medium", "High", 6, "WP3", 3,
     "Stratified log-rank; strata from SUPPDM"),
    ("Task", "Listing of AEs (AEL02)", "AEL02", "kim", "sam", "Spot check", "Done", "Low", "Low", -12, "WP3", 1, ""),
    ("Risk", "SAP amendment not signed", "", "lee", "", "", "Blocked", "High", "High", -1, "WP3", 0,
     "ADTTE and TTET01 wait for the censoring rules"),
    ("Risk", "Lab units mixed across two sites", "", "kim", "", "", "In progress", "High", "High", 1, "WP1", 1,
     "Sites 302 and 501 send creatinine in mg/dL: converted to umol/L in LB"),
    ("QC", "Re-run QC of ADSL after the data cut", "ZEAL_ADSL", "sam", "pat", "Independent programming", "Ready for QC", "Medium", "Low", 7, "WP1", 1, ""),
    ("Milestone", "Dry run of the TLG package", "", "lee", "", "", "In progress", "High", "Medium", 10, "WP3", 0, "All WP2 outputs in Done"),
    ("Milestone", "Database lock", "", "lee", "", "", "Not started", "High", "High", 24, "", 0, ""),
]


def _iso(d: dt.datetime) -> str:
    return d.replace(microsecond=0).isoformat()


def seed(s: A.Store, today: dt.date | None = None, password: str = PASSWORD) -> dict:
    """The demo team and tracker in an empty store (ValueError if it has accounts or rows already)."""
    if A.count(s) or T.rows(s):
        raise ValueError("the store has accounts or tracker rows already: seed an empty one (python -m zeal demo --reset)")
    today = today or dt.date.today()
    start = dt.datetime.combine(today - dt.timedelta(days=42), dt.time(9, 0), tzinfo=dt.timezone.utc)
    users = {}
    for un, name, role, email in TEAM:
        u, _ = A.create_user(s, un, role, password=password, name=name, email=email, by="(demo)")
        users[un] = A.public(A.user(s, u["id"]))
    lee = users["lee"]
    T.ensure(s)
    wp = T.add_column(s, lee, "Work package", "select", options=["WP1", "WP2", "WP3"], after="output")["key"]
    eff = T.add_column(s, lee, "Effort (days)", "number", after=wp)["key"]
    items = []
    for typ, title, out, fl, sl, qcn, _st, prio, risk, due, pkg, days, notes in TASKS:
        d = {"type": typ, "title": title, "status": "Not started", "priority": prio, "risk": risk,
             "due": (today + dt.timedelta(days=due)).isoformat()}
        for k, v in (("output", out), ("fl", fl), ("sl", sl), ("qc", qcn), (wp, pkg), (eff, days), ("notes", notes)):
            if v not in ("", None):
                d[k] = v
        items.append(d)
    rows = T.add_rows(s, lee, items)["rows"]
    _restamp(s, "add", start, start + dt.timedelta(hours=2))
    s.x("UPDATE tracker_history SET at = ? WHERE row_id IS NULL", (_iso(start - dt.timedelta(hours=1)),))  # the columns
    # six weeks of work: each task moves through the statuses, by its programmer (FL) and its QC programmer (SL)
    for k, (row, task) in enumerate(zip(rows, TASKS)):
        final = task[6]
        fl, sl = task[3], task[4]
        if final in FLOW:
            steps = FLOW[1:FLOW.index(final) + 1]
        elif final == "QC issues":
            steps = ["In progress", "Ready for QC", "In QC", "QC issues"]
        else:  # Blocked
            steps = ["In progress", "Blocked"]
        done_at = min(today - dt.timedelta(days=1), today + dt.timedelta(days=task[9] - 1))
        span = max(len(steps), (done_at - (start.date() + dt.timedelta(days=2))).days)
        for i, st in enumerate(steps):
            who = users.get(sl if st in ("In QC", "Done", "QC issues") and sl else fl) or lee
            if who["role"] == "viewer":
                who = lee
            when = dt.datetime.combine(start.date() + dt.timedelta(days=2 + (i + 1) * span // len(steps)),
                                       dt.time(10 + (k % 7), 5 * (i % 12)), tzinfo=dt.timezone.utc)
            when = min(when, dt.datetime.combine(today, dt.time(8, 30), tzinfo=dt.timezone.utc) - dt.timedelta(minutes=k))
            prev = T.row(s, row["id"])["data"].get("status")
            res = T.set_cells(s, who, [{"row": row["id"], "col": "status", "value": st, "old": prev}])
            if res["refused"]:  # a programmer who is not on the row: their lead does it
                T.set_cells(s, lee, [{"row": row["id"], "col": "status", "value": st, "old": prev}])
            _restamp_last(s, row["id"], when)
    # the activity of a team: logins over the weeks
    for k, (un, *_rest) in enumerate(TEAM):
        for w in range(6):
            at = start + dt.timedelta(days=w * 7 + k, hours=k)
            s.x("INSERT INTO activity(at, user, action, target, detail) VALUES(?, ?, ?, ?, ?)",
                (_iso(at), un, "login", "", json.dumps({"demo": True})))
    return {"users": [u for u, *_ in TEAM], "password": password, "rows": len(rows), "columns": len(T.columns(s))}


def _restamp(s: A.Store, action: str, first: dt.datetime, last: dt.datetime) -> None:
    s.x("UPDATE tracker_history SET at = ? WHERE action = ?", (_iso(first), action))
    s.x("UPDATE tracker_rows SET created = ?, updated = ?", (_iso(first), _iso(last)))


def _restamp_last(s: A.Store, row_id: int, when: dt.datetime) -> None:
    h = s.q("SELECT id FROM tracker_history WHERE row_id = ? ORDER BY id DESC LIMIT 1", (row_id,))
    if h:
        s.x("UPDATE tracker_history SET at = ? WHERE id = ?", (_iso(when), h[0]["id"]))
    s.x("UPDATE tracker_rows SET updated = ? WHERE id = ?", (_iso(when), row_id))


def main(argv: list[str]) -> int:
    import os
    from pathlib import Path
    password = argv[argv.index("--password") + 1] if "--password" in argv else PASSWORD
    s = A.store()
    if "--reset" in argv:
        path = Path(s.path)
        s.close()
        A.forget_stores()
        for suffix in ("", "-wal", "-shm"):
            p = Path(str(path) + suffix)
            if p.exists():
                os.remove(p)
        s = A.store()
    try:
        out = seed(s, password=password)
    except (ValueError, A.AccessError) as e:
        print(f"refused: {e}")
        return 1
    print(f"Demo team in {s.path}: {', '.join(out['users'])} (password: {out['password']}); "
          f"{out['rows']} tracker rows, {out['columns']} columns. Start the host: python -m zeal serve")
    return 0
