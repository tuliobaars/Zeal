# SPDX-License-Identifier: MIT
"""demo.html: a tour of Zeal, one self-contained page (its pictures in it).

    npm run demo                  # the demo team, the pictures (docs/demo/), then this page
    python -m zeal demo-page      # this page only, from the pictures already in docs/demo/

Each section says what a feature does, shows it (the pictures of
tools/demo_shots.js, taken on a demo host and on the offline page), and how
to try it. The QC numbers are the build's (build/qc.json: python -m zeal
build); the counts of tests are read from the tests themselves.
"""
from __future__ import annotations

import base64
import datetime as dt
import html
import io
import json
import re
from pathlib import Path

from .paths import ZEAL

esc = html.escape
DOCS = ZEAL / "docs" / "demo"

# (id, title, kicker, body HTML, pictures [(file, caption)], try-it lines)
SECTIONS = [
    ("adam", "ADaM from SDTM, block by block", "The canvas",
     "<p>Zeal builds the analysis datasets from the study's SDTM with <b>blocks</b>, one derivation each: ADSL (subjects), "
     "ADAE (adverse events) and, this round, <b>ADLB</b> (laboratory results: SI units, analysis visits by windows of study days, "
     "baseline, on-treatment records, reference ranges, NCI CTCAE v5 grades, change from baseline). The canvas lays any module out "
     "as a <b>flow</b>, left to right: the ADaM steps (Sources, Start, Bring in, Dates, Flags, Events, Baseline &amp; groups, Output), "
     "then the table's own columns (Prepare, Layout, Analyze, Output). Drag blocks from the palette, drop them on a lane: they snap "
     "into their step. Click one: the inspector says what it does, needs and adds.</p>",
     [("01-canvas-flow", "A flow from SDTM to AET02: ADSL and ADAE built from SDTM, then the table that reads them"),
      ("02-canvas-adlb-inspector", "ADLB on the canvas; the toxicity grade block in the inspector")],
     ["python -m zeal serve", "open http://127.0.0.1:8765/canvas › Canvas templates › Laboratory data: ADSL and ADLB"]),
    ("qc", "Is the ADaM right? Derivations, contract, QC", "Double programming",
     "QC_TABLE<p>Every dataset is programmed twice: the pipeline (pandas, the blocks) and an <b>independent QC program</b> "
     "(<code>zeal/qc.py</code>: the standard library only, no shared code), compared value by value like PROC COMPARE. Golden "
     "records worked out by hand cover the edge cases (partial dates, a baseline not done, a value below the limit of "
     "quantification, an unscheduled visit, a follow-up sample). SDTM delivered padded or in lower case (<code>' scrnfail'</code>, "
     "<code>'f '</code>) gives both programs the same datasets: the pipeline trims it by the spec, the QC program by a regular "
     "expression on the variable names (as grep would). One command runs it all:</p>",
     [], ["pytest tests/test_adam.py            # derivations, contract, QC diff: ADSL, ADAE, ADLB",
          "python -m zeal build && python -m zeal qc   # the QC compare of the three datasets"]),
    ("templates", "Canvas templates", "Start from a whole pipeline",
     "<p>Nine ADaM pipelines (the safety study, ADSL variants, ADAE, ADAE on treatment only, laboratory data, empty boards) and seven "
     "<b>flows from SDTM to an output</b> (DMT01, DST01, AET01, AET02, AET02 as an ARD, AEL02, LBT01): one canvas from the SDTM files "
     "to the table. Each flow gives exactly the table its output's template gives.</p>",
     [("04-canvas-templates", "The gallery: ADaM pipelines, and flows from SDTM to an output")], []),
    ("code", "The code, four ways", "R, {cards}, SAS, Python",
     "<p>Every canvas is also code: R v1 (tern + rtables), R v2.0 ({cards} + {gtsummary}: the table as an ARD), SAS (DATA steps and "
     "PROCs) and Python (pandas + zeal). An ADaM pipeline writes the same rules in R and SAS for double programming; the Python is "
     "what runs. The names of the four cards and their libraries now read in full (two by two when the pane is narrow).</p>",
     [("03-canvas-code-deck", "The code deck of AET02: four versions, the same table")], []),
    ("catalog", "The TLG Catalog, Learn ARD, the pipeline board", "Outputs and teaching",
     "<p>139 TLG Catalog templates and 33 cardinal (FDA) ones run in Python, no R. Learn ARD reads any table's Analysis Results "
     "Dataset row by row; Why ARD tells the story with the study's numbers; the pipeline board shows the ADaM pipelines in lanes.</p>",
     [("05-tlg-catalog", "The TLG Catalog: every output, opened on the canvas"), ("06-learn-ard", "Learn ARD"),
      ("07-pipeline-board", "The pipeline board")], []),
    ("team", "A team: accounts, roles, a login", "Multi-user",
     "ROLES_TABLE<p>The first account is the administrator (made from the machine Zeal runs on, or in a terminal). Logins live in "
     "the database with the accounts, the tracker and the activity log (one SQLite file): <b>a restart keeps everyone logged in</b>. "
     "HTTPS without a proxy: <code>python -m zeal serve --cert cert.pem --key key.pem</code> (the session cookie is then Secure).</p>",
     [("08-login", "The login page"), ("12-admin-accounts", "Administration: accounts and roles"),
      ("13-admin-activity", "The activity log")], ["python -m zeal admin create ada --role admin"]),
    ("tracker", "The tracker: a spreadsheet the team shares", "Tasks, risks, QC, FL / SL",
     "<p>Every column editable, any column added (text, number, date, choice, person, yes / no, link, output). Arrows, Enter, Tab, "
     "Ctrl+C / V / Z as in a spreadsheet; <b>paste from Excel or Google Sheets</b> (a header row maps the columns by name; the ones "
     "the tracker lacks become new columns); the tracker's own Excel export comes back as updates. <b>Several people on the page</b>: "
     "their avatars in the bar, their cursor on the cell they are on (its colour, their name; a pencil when they type). A cell changed "
     "by someone since you read it is not overwritten: you see theirs.</p>",
     [("09-tracker-presence", "Lee's tracker: Pat is on the page, typing in the title of ADTTE (his cursor: his colour, his name)"),
      ("10-tracker-paste-import", "A pasted table with its header: the columns by name, a new column for Effort (days)")], []),
    ("dashboard", "The dashboard", "The tracker in charts",
     "<p>Done, open, late, due this week, waiting for QC, open risks; by status, type, QC need and priority; open items by risk and "
     "priority; done over time; everyone's load as first line (FL) and QC (SL); any column by any other. The demo team's six weeks "
     "of work fill it.</p>", [("11-dashboard", "The demo team's dashboard")], []),
    ("offline", "Offline, and back: sync card by card", "No server needed",
     "<p>The offline page (<code>index.html</code>, one file) carries a copy of the tracker read from the team's database when it is "
     "built. Work on it without a host: changes stay in the browser. <b>Sync</b> downloads them as a file; on the host, "
     "Tracker › Sync shows <b>a card per change</b>: A, the offline value; B, the host's now. A cell the host changed meanwhile is a "
     "conflict: nobody chooses for you. The other way round, a newer copy of the host's tracker comes into the offline page the "
     "same way.</p>",
     [("17-offline-tracker", "The tracker on the offline page (a file, no server)"), ("18-offline-sync", "Sync, offline"),
      ("14-sync-cards", "On the host: the offline changes as cards, A or B each; one conflict left to choose"),
      ("19-offline-canvas", "The canvas offline: the flow from SDTM to AET02")],
     ["python -m zeal offline            # index.html, with the state directory's tracker"]),
    ("look", "Your look", "Appearance",
     "<p>Appearance › <b>Font</b>: Lexend, Helvetica Neue (the system's copy: macOS has it) or the system's; › <b>Headings</b>: by weight "
     "(titles light, sections regular, subsections medium, small capitals below), not only by size and bold. Tables read in subtle "
     "alternate rows; buttons carry a quiet colour by kind: actions teal, data and files violet, templates and the team mint, what "
     "deletes crimson. Light, dark or the system's.</p>",
     [("15-appearance-helvetica", "Helvetica Neue with headings by weight"), ("16-tracker-dark", "The tracker, dark")], []),
]


def _img(name: str, max_w: int = 1440) -> str | None:
    p = DOCS / f"{name}.png"
    if not p.exists():
        return None
    from PIL import Image
    im = Image.open(p).convert("RGB")
    if im.width > max_w:
        im = im.resize((max_w, round(im.height * max_w / im.width)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=80, optimize=True, progressive=True)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def _qc_table() -> str:
    f = ZEAL / "build" / "qc.json"
    if not f.exists():
        from .__main__ import build
        build()
    qc = json.loads(f.read_text())
    rows = "".join(f"<tr><td><b>{esc(ds)}</b></td><td>{r['subjects']['production']:,}</td><td>{r['subjects']['qc']:,}</td>"
                   f"<td>{r['variables']['equal']} / {r['variables']['compared']}</td><td>{r['values_compared']:,}</td>"
                   f"<td><span class='pill {'ok' if r['verdict'] == 'PASS' else 'bad'}'>{esc(r['verdict'])}</span></td></tr>"
                   for ds, r in qc.items())
    return ("<table class='data'><thead><tr><th>Dataset</th><th>Records (production)</th><th>Records (QC)</th><th>Variables equal</th>"
            f"<th>Values compared</th><th>Verdict</th></tr></thead><tbody>{rows}</tbody></table>")


def _roles_table() -> str:
    rows = [("Administrator", "everything: accounts, roles, access, the activity log; all a lead may"),
            ("Lead", "the tracker's columns and rows, every cell, the assignments (FL, SL), imports, sync"),
            ("Programmer", "the cells of the rows assigned to them (FL or SL), not the assignments"),
            ("Viewer", "reads everything, changes nothing")]
    return ("<table class='data'><thead><tr><th>Role</th><th>May</th></tr></thead><tbody>"
            + "".join(f"<tr><td><b>{a}</b></td><td>{b}</td></tr>" for a, b in rows) + "</tbody></table>")


def _tests() -> dict:
    t = ZEAL / "tests"
    py = sum(len(re.findall(r"^def test_", f.read_text(encoding="utf-8"), flags=re.M)) for f in t.rglob("test_*.py"))
    js = sum(len(re.findall(r"^\s*test\(", f.read_text(encoding="utf-8"), flags=re.M)) for f in (t / "js").glob("*.spec.js"))
    uc = len([ln for ln in (t / "USE_CASES.md").read_text(encoding="utf-8").splitlines() if ln.startswith("| ") and not ln.startswith("| Use case")])
    return {"py": py, "js": js, "use_cases": uc}


def build_page(out: Path | None = None) -> Path:
    from . import __version__
    from .demo import PASSWORD, TEAM
    from .offline import _fonts
    nav, body = [], []
    for sid, title, kicker, text, pics, tries in SECTIONS:
        text = text.replace("QC_TABLE", _qc_table()).replace("ROLES_TABLE", _roles_table())
        figs = []
        for name, cap in pics:
            src = _img(name)
            if src:
                figs.append(f"<figure><img src='{src}' alt='{esc(cap)}' loading='lazy'><figcaption>{esc(cap)}</figcaption></figure>")
            else:
                figs.append(f"<figure class='missing'><div>picture {esc(name)} not taken yet: npm run demo</div><figcaption>{esc(cap)}</figcaption></figure>")
        tryit = ("<div class='try'><b>Try it</b><pre>" + esc("\n".join(tries)) + "</pre></div>") if tries else ""
        nav.append(f"<a href='#{sid}'>{esc(title)}</a>")
        body.append(f"<section id='{sid}'><p class='kicker'>{esc(kicker)}</p><h2>{esc(title)}</h2>{text}{tryit}"
                    f"<div class='figs{' one' if len(figs) == 1 else ''}'>{''.join(figs)}</div></section>")
    t = _tests()
    accounts = "".join(f"<tr><td><code>{u}</code></td><td>{esc(n)}</td><td>{r}</td></tr>" for u, n, r, _ in TEAM)
    run = (f"<section id='run'><p class='kicker'>Run the demo</p><h2>Your own demo team</h2>"
           "<pre>python3 -m pip install -r requirements.txt\npython3 -m zeal demo          # six accounts, 20 tracker rows, six weeks of history\n"
           "python3 -m zeal serve         # http://127.0.0.1:8765/  (log in as one of the accounts below)\n"
           "python3 -m zeal offline       # index.html: the app in one file, with the tracker\nnpm run demo                   # this page again, its pictures retaken</pre>"
           f"<table class='data'><thead><tr><th>User name</th><th>Name</th><th>Role</th></tr></thead><tbody>{accounts}</tbody></table>"
           f"<p>Password of the demo accounts: <code>{esc(PASSWORD)}</code>.</p></section>")
    quality = (f"<section id='quality'><p class='kicker'>Quality</p><h2>Tested, use case by use case</h2>"
               f"<div class='kpis'><div><b>{t['py']:,}</b><span>pytest functions</span></div><div><b>{t['js']}</b><span>browser tests</span></div>"
               f"<div><b>{t['use_cases']}</b><span>use cases mapped to tests</span></div><div><b>3.9 – 3.12</b><span>Python</span></div></div>"
               "<p><code>tests/USE_CASES.md</code> lists every use case, what can go wrong with it and the tests that keep it; a test checks "
               "the list. The browser tests run in Chromium's headless shell and the canvas's again in the full Chromium build "
               "(drag and drop of blocks, stacks, wires, lanes). See <code>report.md</code>.</p></section>")
    nav.append("<a href='#quality'>Quality</a><a href='#run'>Run the demo</a>")
    logo = (ZEAL / "www" / "zeal_mark.svg").read_text(encoding="utf-8")
    page = TEMPLATE.replace("{{FONTS}}", _fonts()).replace("{{NAV}}", "".join(nav)).replace("{{BODY}}", "".join(body) + quality + run)
    page = page.replace("{{VERSION}}", esc(__version__)).replace("{{DATE}}", dt.date.today().isoformat()).replace("{{LOGO}}", logo)
    p = Path(out) if out else ZEAL / "demo.html"
    p.write_text(page, encoding="utf-8")
    return p


TEMPLATE = """<!DOCTYPE html>
<!-- SPDX-License-Identifier: MIT -->
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="Zeal {{VERSION}}: python -m zeal demo-page">
<title>Zeal: a tour</title>
<style>
{{FONTS}}
:root { --mint: #91E0B7; --teal: #39909B; --violet: #84579B; --crimson: #9B3A43; --ink: #141D18; --ink2: #434D47; --ink3: #5E6561;
  --bg: #E8F1EC; --panel: #FFFFFF; --panel2: #F4FDF7; --line: #D9E2DD; --tealdark: #1F6F79; }
* { box-sizing: border-box; }
html { scroll-behavior: smooth; }
body { margin: 0; font: 400 16px/1.6 "Lexend", system-ui, sans-serif; color: var(--ink); background: var(--bg); }
header.top { position: sticky; top: 0; z-index: 5; display: flex; align-items: center; gap: 18px; padding: 10px 28px; background: color-mix(in srgb, var(--panel) 92%, transparent);
  backdrop-filter: blur(8px); border-bottom: 1px solid var(--line); }
header.top .brand { display: flex; align-items: center; gap: 10px; font-weight: 600; font-size: 20px; color: var(--ink); text-decoration: none; }
header.top .brand svg { width: 30px; height: 30px; }
header.top nav { display: flex; gap: 4px; flex-wrap: wrap; font-size: 13px; }
header.top nav a { padding: 4px 10px; border-radius: 999px; color: var(--ink2); text-decoration: none; background: color-mix(in srgb, var(--teal) 8%, transparent); }
header.top nav a:hover { background: color-mix(in srgb, var(--mint) 45%, transparent); color: var(--ink); }
.hero { padding: 56px 28px 28px; max-width: 1180px; margin: 0 auto; }
.hero h1 { font-size: 46px; line-height: 1.1; font-weight: 300; letter-spacing: -.02em; margin: 0 0 12px; }
.hero h1 b { font-weight: 600; color: var(--tealdark); }
.hero p { font-size: 19px; color: var(--ink2); max-width: 880px; }
.swatches { display: flex; gap: 8px; margin-top: 14px; }
.swatches i { width: 34px; height: 14px; border-radius: 999px; display: inline-block; }
main { max-width: 1180px; margin: 0 auto; padding: 0 28px 80px; }
section { scroll-margin-top: 112px; background: var(--panel); border: 1px solid var(--line); border-radius: 18px; padding: 28px 30px; margin: 22px 0; box-shadow: 0 10px 30px rgba(0, 33, 19, .05); }
.kicker { margin: 0; font-size: 12px; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; color: var(--violet); }
h2 { margin: 4px 0 10px; font-size: 30px; font-weight: 400; letter-spacing: -.01em; }
code, pre { font-family: "IBM Plex Mono", ui-monospace, monospace; font-size: 13.5px; }
code { background: color-mix(in srgb, var(--teal) 9%, transparent); padding: 1px 5px; border-radius: 5px; }
pre { background: #141D18; color: #E8F1EC; padding: 14px 16px; border-radius: 12px; overflow: auto; }
.try { margin: 12px 0; }
.try b { font-size: 12px; letter-spacing: .08em; text-transform: uppercase; color: var(--tealdark); }
.figs { display: grid; grid-template-columns: repeat(2, 1fr); gap: 16px; margin-top: 16px; }
.figs.one { grid-template-columns: 1fr; }
figure { margin: 0; }
figure img { width: 100%; border-radius: 12px; border: 1px solid var(--line); box-shadow: 0 8px 24px rgba(0, 33, 19, .10); cursor: zoom-in; display: block; }
figcaption { font-size: 13px; color: var(--ink3); margin-top: 6px; }
figure.missing div { aspect-ratio: 16 / 10; display: grid; place-items: center; border: 2px dashed var(--line); border-radius: 12px; color: var(--ink3); }
table.data { border-collapse: collapse; width: 100%; margin: 10px 0 14px; font-size: 14px; }
table.data th { text-align: left; background: color-mix(in srgb, var(--teal) 12%, var(--panel)); padding: 8px 10px; font-weight: 500; }
table.data td { padding: 7px 10px; border-top: 1px solid var(--line); }
table.data tbody tr:nth-child(even) td { background: color-mix(in srgb, var(--teal) 5%, transparent); }
.pill { padding: 1px 10px; border-radius: 999px; font-weight: 600; font-size: 12px; }
.pill.ok { background: color-mix(in srgb, var(--mint) 55%, var(--panel)); color: #1E4A33; }
.pill.bad { background: color-mix(in srgb, var(--crimson) 20%, var(--panel)); color: var(--crimson); }
.kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin: 10px 0 12px; }
.kpis div { border: 1px solid var(--line); border-radius: 14px; padding: 14px; background: var(--panel2); }
.kpis b { display: block; font-size: 30px; font-weight: 300; color: var(--tealdark); }
.kpis span { font-size: 13px; color: var(--ink3); }
footer { text-align: center; font-size: 13px; color: var(--ink3); padding: 20px; }
.lightbox { position: fixed; inset: 0; background: rgba(20, 29, 24, .86); display: grid; place-items: center; z-index: 20; cursor: zoom-out; padding: 24px; }
.lightbox img { max-width: 96vw; max-height: 92vh; border-radius: 10px; }
@media (max-width: 900px) { .figs { grid-template-columns: 1fr; } .kpis { grid-template-columns: repeat(2, 1fr); } .hero h1 { font-size: 34px; } }
</style>
</head>
<body>
<header class="top"><a class="brand" href="#">{{LOGO}}<span>zeal</span></a><nav>{{NAV}}</nav></header>
<div class="hero">
<h1>Zeal: <b>ADaM pipelines</b>, tables and a <b>team</b>, in one place.</h1>
<p>Generation 5 of the clinical analysis deck: ADSL, ADAE and ADLB built from SDTM with blocks, checked by an independent QC
program; 139 TLG Catalog outputs run in Python; accounts, a shared tracker and its dashboard; and the whole app in one
offline file that syncs back. No R, no Shiny.</p>
<div class="swatches"><i style="background:#91E0B7"></i><i style="background:#39909B"></i><i style="background:#84579B"></i><i style="background:#9B3A43"></i></div>
</div>
<main>{{BODY}}</main>
<footer>Zeal {{VERSION}} · this page was made on {{DATE}} by <code>python -m zeal demo-page</code> · MIT</footer>
<script>
document.addEventListener("click", function (e) {
  var img = e.target.closest("figure img");
  if (img) { var b = document.createElement("div"); b.className = "lightbox"; b.innerHTML = "<img alt=''>"; b.firstChild.src = img.src;
    b.addEventListener("click", function () { b.remove(); }); document.body.appendChild(b); }
});
document.addEventListener("keydown", function (e) { if (e.key === "Escape") { var b = document.querySelector(".lightbox"); if (b) b.remove(); } });
</script>
</body>
</html>
"""


def main(argv: list[str]) -> int:
    p = build_page(argv[0] if argv else None)
    missing = [n for _, _, _, _, pics, _ in SECTIONS for n, _ in pics if not (DOCS / f"{n}.png").exists()]
    print(f"{p} ({p.stat().st_size / 1e6:.1f} MB)" + (f"; {len(missing)} pictures missing (npm run demo takes them)" if missing else ""))
    return 0
