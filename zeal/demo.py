# SPDX-License-Identifier: MIT
"""A demo team and tracker, and demo.html: Zeal's features on one page.

    python -m zeal demo                  a demo state directory (demo-state/ at the project's root): six
                                         accounts of every role and twenty tasks over five weeks
    python -m zeal demo --serve          ... and the host on it (http://127.0.0.1:8765)
    python -m zeal demo --reset          start the demo over
    python -m zeal demo-page             demo.html at the project's root, from docs/demo/*.png
                                         (tools/demo_shots.js takes them from a demo host)

The demo never touches the team's own state directory (instance/): it has its own.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import html
import json
from pathlib import Path

from . import accounts as A
from . import tracker as T
from .paths import ZEAL

DEMO_STATE = ZEAL / "demo-state"
PASSWORD = "zeal demo 2026"

# six people, every role: (user name, name, role, e-mail)
USERS = [
    ("ada", "Ada Lovelace", "admin", "ada@example.org"),
    ("lee", "Lee Chen", "lead", "lee@example.org"),
    ("pat", "Pat Okafor", "programmer", "pat@example.org"),
    ("sam", "Sam Rivera", "programmer", "sam@example.org"),
    ("kim", "Kim Novak", "programmer", "kim@example.org"),
    ("val", "Val Durand", "viewer", "val@example.org"),
]

# twenty tasks: type, title, output, FL, SL, QC need, status, priority, risk, due (days from today), notes,
# work package, effort (days); "done" rows say how many days ago they were done
TASKS = [
    ("Task", "ADSL: subject level", "ZEAL_ADSL", "pat", "sam", "Independent programming", "Done", "High", "Low", -30, "Double programmed: QC compare PASS, 54 variables", "WP1", 5, 31),
    ("Task", "ADAE: adverse events", "ZEAL_ADAE", "sam", "pat", "Independent programming", "Done", "High", "Medium", -21, "TEAE window 30 days after the last dose", "WP1", 4, 22),
    ("Task", "ADLB: laboratory results", "ZEAL_ADLB", "kim", "pat", "Independent programming", "In QC", "High", "Medium", 2, "Windows per SAP 9.2; grades NCI-CTCAE v5", "WP1", 6, None),
    ("Task", "Demographics (DMT01)", "DMT01", "kim", "sam", "Code review", "Done", "Medium", "Low", -14, "", "WP2", 1, 15),
    ("Task", "Patient disposition (DST01)", "DST01", "sam", "kim", "Code review", "Done", "Medium", "Low", -10, "", "WP2", 1, 9),
    ("Task", "Safety summary (AET01)", "AET01", "pat", "kim", "Independent programming", "Ready for QC", "High", "Low", 1, "", "WP2", 2, None),
    ("Task", "AEs by SOC and term (AET02)", "AET02", "pat", "sam", "Independent programming", "QC issues", "High", "Medium", -2, "QC: 2 terms sorted differently", "WP2", 2, None),
    ("Task", "AE listing (AEL02)", "AEL02", "sam", "pat", "Spot check", "Done", "Low", "Low", -7, "", "WP2", 1, 6),
    ("Task", "Laboratory summary (LBT01)", "LBT01", "kim", "pat", "Independent programming", "In progress", "High", "Medium", 5, "Waits for ADLB's QC", "WP3", 3, None),
    ("Task", "Lab shift table (LBT04)", "LBT04", "kim", "sam", "Spot check", "Not started", "Medium", "Low", 12, "", "WP3", 2, None),
    ("Task", "Time to event (TTET01)", "TTET01", "sam", "kim", "Independent programming", "In progress", "High", "High", 6, "Censoring rules to confirm with the statistician", "WP3", 4, None),
    ("Task", "Kaplan-Meier plot (KMG01)", "KMG01", "sam", "pat", "Code review", "Ready for QC", "Medium", "Medium", 3, "", "WP3", 1, None),
    ("Task", "Forest plot of subgroups (FSTG01)", "FSTG01", "pat", "kim", "Code review", "Not started", "Medium", "Medium", 16, "", "WP3", 2, None),
    ("QC", "Independent ADSL (zeal/qc.py)", "ZEAL_ADSL", "sam", "pat", "Independent programming", "Done", "High", "Low", -29, "The second program: no shared code", "WP1", 2, 28),
    ("QC", "QC of the AE tables", "AET02", "sam", "lee", "Independent programming", "In QC", "High", "Medium", 0, "", "WP2", 2, None),
    ("Risk", "SAP amendment pending", "", "lee", "", "None", "Blocked", "High", "High", -5, "Waiting on the sponsor: affects LBT01 and TTET01", "WP3", None, None),
    ("Risk", "Lab units mixed across sites", "", "kim", "lee", "None", "In progress", "High", "High", 4, "Convert to SI before ADLB (two sites send mg/dL)", "WP1", 1, None),
    ("Risk", "Database lock moved two weeks earlier", "", "lee", "", "None", "Not started", "Medium", "High", 9, "Re-plan WP3", "WP3", None, None),
    ("Issue", "MedDRA version upgrade (26.1 to 27.0)", "", "sam", "pat", "Code review", "Done", "Medium", "Low", -18, "Recode checked: 3 terms moved SOC", "WP2", 1, 17),
    ("Milestone", "Dry run of the TLGs", "", "lee", "", "None", "Not started", "High", "Medium", 20, "All outputs on the dry-run data", "WP3", None, None),
]


def state_dir(path=None) -> Path:
    p = Path(path) if path else DEMO_STATE
    p.mkdir(parents=True, exist_ok=True)
    return p


def seed(s: A.Store, today: dt.date | None = None, reset: bool = False) -> dict:
    """The demo team (USERS, password PASSWORD) and its tracker (TASKS, with the history of five weeks: the
    dashboard's progress, each row's history). Refused on a tracker that has rows, unless `reset`."""
    today = today or dt.date.today()
    T.ensure(s)
    if reset:
        for tbl in ("tracker_history", "tracker_rows", "sessions", "activity", "failures"):
            s.x(f"DELETE FROM {tbl}")
        s.x("DELETE FROM users")
        s.x("DELETE FROM tracker_columns WHERE key NOT IN (" + ",".join("?" * len(T.DEFAULT_COLUMNS)) + ")", tuple(k[0] for k in T.DEFAULT_COLUMNS))
    elif T.rows(s) or A.count(s):
        raise A.AccessError("This state directory has a team or a tracker already: use another one, or --reset.", 400)
    made = {}
    for username, name, role, email in USERS:
        u, _ = A.create_user(s, username, role, password=PASSWORD, name=name, email=email, by="(demo)")
        made[username] = u
    lee = A.public(A.user(s, made["lee"]["id"]))
    wp = T.add_column(s, lee, "Work package", "select", options=["WP1", "WP2", "WP3"], after="notes")["key"]
    eff = T.add_column(s, lee, "Effort (days)", "number", after=wp)["key"]
    items, done_days = [], []
    for (typ, title, out, fl, sl, qc, status, prio, risk, due, notes, w, effort, done_ago) in TASKS:
        d = {"type": typ, "title": title, "fl": fl, "qc": qc, "status": "Not started" if done_ago else status, "priority": prio,
             "risk": risk, "due": (today + dt.timedelta(days=due)).isoformat(), wp: w}
        if out:
            d["output"] = out
        if sl:
            d["sl"] = sl
        if notes:
            d["notes"] = notes
        if effort is not None:
            d[eff] = effort
        items.append(d)
        done_days.append(done_ago)
    res = T.add_rows(s, lee, items)
    # the work of five weeks: each done row set Done by its SL (or FL) on its day; the others' status as now
    start = dt.datetime.combine(today - dt.timedelta(days=35), dt.time(9, 0), dt.timezone.utc)
    s.x("UPDATE tracker_rows SET created = ?, updated = ?", (start.isoformat(timespec="seconds"), start.isoformat(timespec="seconds")))
    s.x("UPDATE tracker_history SET at = ?", (start.isoformat(timespec="seconds"),))
    for r, ago, t in zip(res["rows"], done_days, TASKS):
        if not ago:
            continue
        who = A.public(A.user(s, username=t[4] or t[3]))
        T.set_cells(s, who, [{"row": r["id"], "col": "status", "value": "Done"}])
        at = dt.datetime.combine(today - dt.timedelta(days=ago), dt.time(16, 30), dt.timezone.utc).isoformat(timespec="seconds")
        s.x("UPDATE tracker_history SET at = ? WHERE row_id = ? AND col = 'status' AND action = 'set'", (at, r["id"]))
        s.x("UPDATE tracker_rows SET updated = ? WHERE id = ?", (at, r["id"]))
    A.log(s, "(demo)", "demo.seed", "", {"users": len(USERS), "tasks": len(TASKS)})
    return {"users": [u for u, *_ in USERS], "tasks": len(TASKS), "password": PASSWORD, "state": str(s.path)}


# ---- demo.html ------------------------------------------------------------------------------------------------

# (anchor, title, what it shows, how to try it, screenshot in docs/demo/, the host's page)
FEATURES = [
    ("canvas", "The canvas: blocks, left to right", "Any analysis as blocks laid out as a flow: the columns of their category "
     "(Data, Prepare, Layout, Analyze, Output), a chain per lane, the table on the row of the ADaM it reads. Every block "
     "runs in Python; its result, its code (R, {cards}, SAS, Python) and every export are in the panel.",
     "Canvas > Canvas templates > From SDTM to adverse events (AET02). Drag a block, change an argument: it runs again.",
     "canvas-flow.png", "/canvas?template=ZEAL_SDTM_AET02"),
    ("lanes", "ADaM pipelines in lanes", "ADSL, ADAE and ADLB built from SDTM by Zeal's blocks: one lane per dataset, one "
     "column per step (Sources, Start, Bring in, Dates, Flags, Events, Baseline & groups, Output); a block dropped anywhere "
     "snaps into its step.", "Canvas templates > Safety study with labs: ADSL, ADAE and ADLB.", "canvas-lanes.png",
     "/canvas?template=ZEAL_STUDY_LAB"),
    ("gallery", "Canvas templates", "Ten whole ADaM pipelines and seven flows from SDTM to an output (DMT01, DST01, AET01, "
     "AET02, AET02 as an ARD, AEL02, LBT01).", "Canvas > Canvas templates.", "gallery.png", "/canvas"),
    ("adlb", "ADLB from synthetic SDTM", "Laboratory results (LB) to ADLB: parameters in standard units, analysis "
     "windows, baseline, change, reference range, toxicity grade, shift, the analysis flag per visit; an independent "
     "QC program agrees on all 817,742 values (pytest tests/test_adam.py).", "Canvas templates > ADLB: laboratory results; "
     "the Code tab shows it in R, SAS and Python.", "adlb.png", "/canvas?template=ZEAL_ADLB"),
    ("code", "The code of every canvas", "R v1 (tern), R v2.0 ({cards}), SAS and Python: their names on two or three lines.",
     "The panel's Code tab.", "code.png", "/canvas?template=AET02"),
    ("catalog", "The TLG Catalog", "139 TLG Catalog templates and 33 cardinal ones run in Python; every result exports "
     "(TXT, HTML, RTF, CSV, XLSX, JSON, the code, a ZIP).", "TLG Catalog > search, then open one on the canvas.", "catalog.png", "/catalog"),
    ("learn", "Learn ARD, Why ARD, the modules", "The analysis results datasets row by row, the story of why, the "
     "Visualizations and 38 module pages drawn in the browser.", "Learn > Learn ARD; Modules > any class.", "learn.png",
     "/app#/learn-ard"),
    ("login", "Accounts, roles, a login", "Administrator, lead, programmer, viewer. Logins are sessions in the team's "
     "database: a restart of the host keeps them. HTTPS: --cert and --key.", "Log in as ada, lee, pat, sam, kim or val "
     f"(password: {PASSWORD}).", "login.png", "/login"),
    ("tracker", "The tracker", "A spreadsheet the team shares: tasks, risks, QC needs, FL / SL, status, due dates and any "
     "column; paste from Excel; each row's history; CSV and Excel out.", "Team > Tracker (as lee).", "tracker.png", "/tracker"),
    ("together", "Together on one page", "Who else has the tracker open (their initials), the cell each is on (an outline "
     "in their colour, a pencil when editing). Two edits of one cell: the second sees a card, A (theirs) or B (the first's), "
     "and both are in the history.", "Two browsers, two people, one cell.", "together.png", "/tracker"),
    ("sync", "The tracker offline, and its sync", "The offline page (index.html) carries a copy of the tracker read from the "
     "team's database; changes made there come back to the host as a file, a card per change: A (the copy's) or B (the "
     "host's).", "python -m zeal offline; Team > Tracker in index.html; then the host's Tracker > Sync.", "sync.png", "/tracker"),
    ("dashboard", "The dashboard", "Done, open, late, due this week, waiting for QC, open risks; by status, type, QC need, "
     "priority; risk by priority; done over time; everyone's load as FL and SL; any column by any other.",
     "Team > Dashboard.", "dashboard.png", "/dashboard"),
    ("admin", "The administration", "Accounts and roles, access (every page behind the login, or the team's pages only), "
     "the activity log.", "Team > Administration (as ada).", "admin.png", "/admin"),
    ("appearance", "Appearance: typefaces and weights", "Lexend, Helvetica Neue, a system face or a serif; headings set "
     "apart by their weight (light large titles, medium sections) as well as their size; subtle colours on buttons by "
     "what they do, alternating rows in every table; light or dark.", "The header's Appearance button.", "appearance.png",
     "/canvas"),
    ("dark", "Dark mode", "Every page, its tables and charts.", "The header's switch.", "dark.png", "/dashboard"),
]


def page(shots: Path | None = None, embed: bool = True) -> str:
    """demo.html: every feature, its screenshot (embedded: one file to send), how to try it, its page on a host."""
    shots = Path(shots) if shots else ZEAL / "docs" / "demo"
    css = (ZEAL / "www" / "zeal_tokens.css").read_text(encoding="utf-8")
    from .offline import _fonts
    css = _fonts() + "\n" + "\n".join(line for line in css.splitlines() if "@font-face" not in line)  # Zeal's fonts in the page
    nav = "".join(f'<a href="#{a}">{html.escape(t)}</a>' for a, t, *_ in FEATURES)
    users = "".join(f"<tr><td><code>{u}</code></td><td>{html.escape(n)}</td><td>{r}</td></tr>" for u, n, r, _ in USERS)
    secs = []
    for a, title, what, how, img, href in FEATURES:
        p = shots / img
        if p.exists():
            src = ("data:image/png;base64," + base64.b64encode(p.read_bytes()).decode()) if embed else f"docs/demo/{img}"
            pic = f'<img src="{src}" alt="{html.escape(title)}">'
        else:
            pic = f'<p class="missing">No screenshot yet (tools/demo_shots.js writes docs/demo/{html.escape(img)}).</p>'
        secs.append(f'<section id="{a}"><div class="txt"><h2>{html.escape(title)}</h2><p>{html.escape(what)}</p>'
                    f'<p class="how"><b>Try it</b> {html.escape(how)}</p><p class="live"><a href="http://127.0.0.1:8765{html.escape(href)}">'
                    f'Open on a demo host</a> <small>(python -m zeal demo --serve)</small></p></div><figure>{pic}</figure></section>')
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Zeal: a tour of its features</title>
<style>{css}
body {{ margin: 0; font: 15px/1.55 var(--zl-font); color: var(--zl-ink); background: var(--zl-bg); }}
header.top {{ padding: 48px 6vw 24px; background: linear-gradient(135deg, var(--zl-mint-100), var(--zl-teal-100) 60%, var(--zl-violet-100)); }}
header.top h1 {{ margin: 0; font-size: 44px; font-weight: 300; letter-spacing: -.02em; }}
header.top h1 b {{ font-weight: 700; color: var(--zl-mint-800); }}
header.top p {{ max-width: 70ch; color: var(--zl-ink-2); font-size: 17px; }}
nav.toc {{ position: sticky; top: 0; z-index: 5; display: flex; flex-wrap: wrap; gap: 6px; padding: 10px 6vw; background: color-mix(in srgb, var(--zl-panel) 92%, transparent);
  border-bottom: 1px solid var(--zl-line); backdrop-filter: blur(6px); }}
nav.toc a {{ font-size: 13px; padding: 4px 10px; border-radius: 999px; background: var(--zl-data-soft); color: var(--zl-data-ink); text-decoration: none; }}
nav.toc a:nth-child(3n+2) {{ background: var(--zl-derive-soft); color: var(--zl-derive-ink); }}
nav.toc a:nth-child(3n) {{ background: var(--zl-accent-soft); color: var(--zl-accent-ink); }}
main {{ padding: 10px 6vw 60px; }}
section {{ scroll-margin-top: 130px; display: grid; grid-template-columns: minmax(260px, 1fr) 2.2fr; gap: 28px; align-items: start; padding: 34px 0; border-bottom: 1px solid var(--zl-line); }}
section:nth-child(even) {{ grid-template-columns: 2.2fr minmax(260px, 1fr); }}
section:nth-child(even) .txt {{ order: 2; }}
h2 {{ margin: 0 0 8px; font-size: 26px; font-weight: 400; letter-spacing: -.01em; }}
.how {{ background: var(--zl-panel); border: 1px solid var(--zl-line); border-radius: 10px; padding: 8px 12px; font-size: 14px; }}
.how b {{ color: var(--zl-accent-ink); margin-right: 6px; }}
.live a {{ color: var(--zl-data-ink); font-weight: 600; }}
.live small {{ color: var(--zl-ink-3); }}
figure {{ margin: 0; }}
figure img {{ width: 100%; border-radius: 14px; border: 1px solid var(--zl-line-2); box-shadow: 0 18px 40px rgba(0, 33, 19, .14); background: var(--zl-panel); }}
.missing {{ padding: 60px 20px; text-align: center; border: 2px dashed var(--zl-line-2); border-radius: 14px; color: var(--zl-ink-3); }}
table.users {{ border-collapse: collapse; margin: 8px 0 0; font-size: 14px; background: var(--zl-panel); border-radius: 10px; overflow: hidden; }}
table.users td, table.users th {{ padding: 5px 14px; border-bottom: 1px solid var(--zl-line); text-align: left; }}
table.users tbody tr:nth-child(even) td {{ background: var(--zl-panel-2); }}
pre {{ background: var(--zl-neutral-950); color: var(--zl-mint-200); padding: 12px 16px; border-radius: 10px; overflow: auto; font: 13px var(--zl-mono); }}
@media (max-width: 980px) {{ section, section:nth-child(even) {{ grid-template-columns: 1fr; }} section:nth-child(even) .txt {{ order: 0; }} }}
</style></head><body>
<header class="top"><h1><b>Zeal</b> · a tour</h1>
<p>Clinical analysis block by block, in Python: ADaM pipelines from SDTM, the TLG Catalog, the ARD, and a team's tracker.
Each section below is a feature, what it does and how to try it.</p>
<pre>python -m zeal demo --serve          # six accounts, twenty tasks; http://127.0.0.1:8765
python -m zeal offline               # index.html: the app in one file, with a copy of the tracker
pytest tests/test_adam.py            # every ADaM derivation, contract and QC compare</pre>
<table class="users"><thead><tr><th>User</th><th>Name</th><th>Role</th></tr></thead><tbody>{users}</tbody></table>
<p><small>The demo's password for everyone: <code>{PASSWORD}</code></small></p></header>
<nav class="toc" aria-label="Features">{nav}</nav>
<main>{"".join(secs)}</main>
</body></html>
"""


def write_page(out: Path | None = None, shots: Path | None = None, embed: bool = True) -> Path:
    p = Path(out) if out else ZEAL / "demo.html"
    p.write_text(page(shots, embed), encoding="utf-8")
    return p


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m zeal demo", description="A demo team and tracker (six accounts, twenty tasks)")
    ap.add_argument("--state", default=None, help=f"the demo's state directory (default {DEMO_STATE})")
    ap.add_argument("--reset", action="store_true", help="start the demo over (its accounts and tracker)")
    ap.add_argument("--serve", action="store_true", help="then serve it")
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args(argv)
    d = state_dir(a.state)
    s = A.store(d / "zeal.db")
    try:
        out = seed(s, reset=a.reset)
        print(json.dumps(out, indent=1))
    except A.AccessError as e:
        if not a.serve:
            print(f"refused: {e}")
            return 1
        print(f"(the demo is there already: {d})")
    print("logins: " + ", ".join(u for u, *_ in USERS) + f"; password: {PASSWORD}")
    if a.serve:
        from . import host
        host.main(["--port", str(a.port), "--state", str(d)])
    return 0
