# Zeal

Zeal is generation 5 of the clinical analysis deck: ADaM pipelines (ADSL,
ADAE, ADLB) built from SDTM in Python and checked by an independent QC program, the 139 TLG Catalog templates and the 33
cardinal (FDA) templates run in Python, on a pipeline board, a block canvas
(every module's blocks in a left-to-right flow of categories; ADaM pipelines
in lanes), a TLG Catalog, and the app's pages: the Modules menu, Learn ARD,
Why ARD, the Visualizations, the exploratory and TLG modules, the report;
and for a team: accounts with roles, a login, an administration page, a
study tracker (a spreadsheet: tasks, risks, QC needs, FL / SL, status,
anything; several people on it at once) and its dashboard, also on the
offline page, synced back card by card. No R, no Shiny. MIT licensed.
**[demo.html](demo.html)** is a tour of every feature, with its pictures.

Brand: mint `#91E0B7` with teal `#39909B`, violet `#84579B` and crimson
`#9B3A43`; Lexend and IBM Plex Mono.

## Feature Tour

| | | |
|---|---|---|
| ![Visual SDTM to ADaM to TLG canvas](docs/demo/01-canvas-flow.png)<br>**Visual SDTM → ADaM → TLG canvas** | ![ADaM inspector & QC checks](docs/demo/02-canvas-adlb-inspector.png)<br>**ADaM inspector & QC checks** | ![Multi-language code deck](docs/demo/03-canvas-code-deck.png)<br>**Code deck (Python, R, SAS)** |
| ![TLG Catalog & Cardinal FDA templates](docs/demo/05-tlg-catalog.png)<br>**139 TLG Catalog & FDA templates** | ![Learn ARD interactive workbench](docs/demo/06-learn-ard.png)<br>**Interactive Learn ARD** | ![Deliverable tracker (dark mode)](docs/demo/16-tracker-dark.png)<br>**Study deliverable tracker (dark)** |
| ![SDTM Studio inside Zeal](docs/demo/suite-sdtm.png)<br>**SDTM Studio (`/sdtm`) + Send to Zeal** | ![Diff Workbench inside Zeal](docs/demo/suite-diff.png)<br>**Diff Workbench (`/diff`) + Live QC** | ![Protocols & QC inside Zeal](docs/demo/suite-protocols.png)<br>**Protocols & QC (`/protocols`) + SSO** |

## Install

Python 3.9 or later (macOS's system Python 3.9 works) and, for the browser
tests only, Node 18+.

```sh
python3 -m pip install -r requirements.txt        # pandas, numpy, scipy, statsmodels, matplotlib, pyarrow, openpyxl, jsonschema, pyreadstat, pytest
python3 -m pytest -q                               # the Python tests
python3 -m pytest tests/test_adam.py               # the ADaM alone: derivations, contract, QC diff (ADSL, ADAE, ADLB)
npm install && npx playwright install chromium     # the browser tests (optional)
npm test                                           # build, pytest, Playwright
npm run coverage:py                                # pytest with line coverage (at least 88 %; the terminal commands measured too)
npm run coverage:js                                # the browser tests with the coverage of www/*.js (at least 65 %)
npm run submission                                 # ../submission: the repository for submission (50 MB at most, every file under 10 MB), checked
```

On a Python where `pip` installs into the system (a managed Python, or
macOS's without a virtual environment), use a virtual environment first:
`python3 -m venv .venv && . .venv/bin/activate`.

## Run

```sh
python3 -m zeal serve                    # http://127.0.0.1:8765/ : the pipeline board
                                         #   /canvas  the canvas   /catalog  the TLG Catalog
                                         #   /app     Learn ARD, Why ARD, Visualizations, modules, report
                                         #   /sdtm    SDTM Studio  /diff  Diff Workbench  /protocols  Protocols & QC
python3 -m zeal sdtm --help              # SDTM Studio CLI (raw EDC -> 19 SDTM domains, conformance, offline HTML)
python3 -m zeal diff --help              # Diff Workbench CLI (ADaM parity, contracts, data-cut drift, Lumen stories)
python3 -m zeal protocols --help         # Protocols & QC Tracker CLI (protocols, specs, deliverables, audit trail)
python3 -m zeal serve --study oncology   # start on a sample study (also: --source synthetic|parquet|files, --data-dir)
python3 -m zeal offline                  # index.html at the project's root: the app in one file, no server
                                         #   with the team's tracker from the state directory (--tracker zeal.db|x.json|none)
python3 -m zeal tlg AET02                # a TLG template run by Zeal's interpreter (--python: its Python)
python3 -m zeal ard my_table.R           # the {cards} code of an rtables program (or of a TLG output: AET02)
python3 -m zeal templates-py             # every template as a Python script: zeal/library/templates_py/
python3 -m zeal build                    # ADSL, ADAE, ADLB from fixtures/sdtm into build/, with the QC compare
python3 -m zeal qc                       # the QC compare: production against the independent program, per dataset
python3 -m zeal serve --cert cert.pem --key key.pem   # HTTPS (the session cookie is then Secure)
python3 -m zeal demo [--reset]           # a demo team: six accounts (password zeal-demo), 20 tracker rows, six weeks of history
npm run demo                             # demo.html: the demo team's pictures taken, the tour rebuilt
python3 -m zeal admin create ada --role admin    # the team's first administrator, from a terminal (or /login in a browser)
python3 -m zeal admin list | reset NAME | role NAME lead | access login|open
```

### Unified Zeal Suite (`/sdtm`, `/diff`, `/protocols`)

Running `python3 -m zeal serve` mounts all three companion clinical programming tools in-process on the same port under the **Suite** menu (and `Ctrl/Cmd+K` Jump bar) with shared Light/Dark theming and Zeal single sign-on:

- **SDTM Studio (`/sdtm`, `packages/zeal_sdtm`)** — Pure-Python visual block canvas for mapping raw EDC to 19 CDISC SDTM domains + `SUPPDM`, SDTM conformance checks, and R/SAS code generation. Includes a one-click **Send SDTM to Zeal →** bridge (`POST /api/sdtm/send-to-zeal`) that derives `ADSL`, `ADAE`, and `ADLB` and opens the mapped study directly on Zeal's Canvas (`/canvas?data=<key>`).
- **Diff Workbench (`/diff`, `packages/diff_workbench`)** — Pure-stdlib dataset diff engine, ADaM contract validator, YAML rule packs, multi-cut drift profiler, and Lumen story comparator. Includes a live **Active Zeal Study: Production ADaM vs. Independent QC** study (`POST /api/diff/zeal-qc`) comparing Zeal's active production derivations against its independent QC implementation.
- **Protocols & QC (`/protocols`, `packages/protocol_tracker`)** — SQLite-backed clinical trial protocol parser, 186-template TLG catalog, specification traceability, and QC sign-off workflow. Shares Zeal's login session via `ZEAL_ROLE_MAP` (`admin`/`lead` → `lead`, `programmer` → `programmer`, `viewer` → `viewer`) and persists in `instance/protocol_tracker.db` alongside `instance/zeal.db` (while keeping Zeal's `/tracker` spreadsheet intact).

### A team on one host

With no account, the host is one person's: every page is open, the tracker
too. The first account is the **administrator** (made on `/login` from the
machine Zeal runs on, or with `python -m zeal admin create`); from then on
everyone logs in. The administrator adds accounts (`/admin`: a password, or a
temporary one shown once and changed at the first login), gives each a
**role** and chooses **access**:

| Role | May |
|---|---|
| administrator | everything: accounts, roles, access, the activity log; all a lead may |
| lead | the tracker's columns and rows, every cell, the assignments (FL, SL), imports; loading other data |
| programmer | the cells of the tracker's rows assigned to them (FL or SL), not the assignments; the analysis pages, the canvas; loading other data |
| viewer | reads everything, changes nothing |

Access: **every page** behind the login (the default), or **the team's pages
only** (the tracker, the dashboard, the administration; the analysis pages
stay open). `ZEAL_ACCESS=login|open` where Zeal runs wins over the setting.

- **`/tracker`**: a spreadsheet the team shares: type, title, output (a
  template: a link to it on the canvas), FL, SL, QC need, status, priority,
  risk, due, notes, and any column a lead adds (text, number, date, choice,
  person, yes / no, link, output). Arrows, Enter, Tab, Delete, Ctrl+C / V /
  Z as in a spreadsheet; **paste from Excel, Google Sheets, LibreOffice** (a
  header row maps its columns by name: *Programmer* → FL, *QC programmer* →
  SL, ...; those the tracker lacks become new columns), or import a CSV /
  Excel file; the tracker's own export, edited in Excel, comes back as
  updates of its rows. Search, "Mine", filters, sorting, each row's history,
  Export (CSV, Excel with the history). A value that does not fit its column
  is kept and marked, never lost; a cell someone changed since you read it is
  not overwritten (you see theirs). The page follows the team's changes
  every few seconds.
- **Several people at once**: each tracker page shows who else has it open
  (avatars in its bar) and where their cursor is (their colour and name on
  the cell; a pencil while they type); the header's Team menu says who is
  online. A cell changed by someone since you read it is not overwritten
  (you see theirs; your try is in the activity log).
- **Offline and back**: the offline page carries the tracker read from the
  team's database when it is built; changes made there stay in the browser.
  Sync downloads them; on the host, Tracker › Sync shows a card per change:
  A, the offline value, or B, the host's now (a cell the host changed
  meanwhile is a conflict: you choose). A newer copy of the host's tracker
  (Export › For the offline page) comes into the offline page the same way.
- **`/dashboard`**: done, open, late, due this week, waiting for QC, open
  risks; by status, type, QC need, priority; a risk × priority matrix;
  progress over time; everyone's load as FL and as SL; any column by any
  other; what is yours.
- **`/admin`**: the accounts, access and the session's length, the activity
  log (logins, accounts, the tracker's changes).

Logins are not held in memory: sessions are rows of the same database, so a
restart keeps everyone logged in. The accounts and the tracker are one SQLite file in the state directory
(`instance/` at the project's root, or `ZEAL_STATE_DIR`). Passwords:
PBKDF2-SHA256 (240,000 iterations, salted); sessions: an HttpOnly,
SameSite=Lax cookie whose token the host keeps only as a digest; five wrong
passwords lock a name for five minutes; changes need the header `X-Zeal: 1`
(a form of another site cannot send it). Behind HTTPS (a proxy in front
of Zeal), `ZEAL_COOKIE_SECURE=1` marks the cookie Secure.

```python
import zeal
res = zeal.load_data(study="cardiology")            # the analysis-ready datasets (cached: memory, disk)
data = zeal.build_data(source="synthetic", synthetic={"N": 200, "seed": 7})
print(data.code)                                     # the Python that draws the same data again
data.join_keys["ADSL", "ADAE"]                       # ['STUDYID', 'USUBJID']
```

## What is on the pages

- **The header** (every page, host and offline): the logo; **Modules**, a
  nested menu of the analyses by class (Demographics, Adverse Events, Labs,
  Vital Signs & ECG, Exposure & Medications, Efficacy, ARD, ADaM Pipelines,
  Exploratory, Visualizations) whose items open the canvas with the
  template's blocks (or the module's page); the views (Pipeline board,
  Canvas, TLG Catalog, Visualizations, Learn: Learn ARD, Why ARD, Tutorial);
  the **Jump** bar (Ctrl/Cmd+K); the study and its Data dialog; **Team**
  (host only: who is logged in, the tracker, the dashboard, the
  administration, log out; offline: the tracker's copy and its Sync); the
  Report; **Appearance** (light, dark or the system's; text size; the font:
  Lexend, Helvetica Neue or the system's; headings by weight or in bold; the
  canvas's grid; motion; tips); the light / dark switch. Tables read in
  subtle alternate rows; buttons carry a quiet colour by kind (actions teal,
  data and files violet, templates and the team mint, deleting crimson).
- **The canvas**: blocks and templates, laid out as a **flow**, left to
  right: any module's blocks in the columns of their category (Data,
  Prepare, Layout, Analyze, Output; only those it uses), Zeal's ADaM blocks
  in **lanes**, one column per step (Sources, Start, Bring in, Dates, Flags,
  Events, Baseline & groups, Output), one lane per dataset, a block snapping
  into its step's column; a table's chain goes on the row of the ADaM it
  reads (the lanes button turns it off: free positions); **Canvas
  templates**: nine whole ADaM pipelines (laboratory data, ADLB, among them)
  and seven flows from SDTM to an output (DMT01, DST01, AET01, AET02, AET02
  as an ARD, AEL02, LBT01); the code deck (R v1, R v2.0 {cards}, SAS,
  Python: their names and libraries in full); the result with every
  export; the Tutorial. Blocks are dragged from the palette, dropped under
  one another (a pipe), moved by their head, pulled out (with Shift: with
  what is under them), wired by hand (tested in the full Chromium build).
- **The app's pages** (`/app` on the host): Learn ARD (the inspector, the
  lessons, the cheat sheet, the cardinal catalog), Why ARD (the story),
  the Visualizations, the Data Table, the Variable Browser, twelve exploratory
  modules, each TLG module's page (its table computed in the browser with
  the sidebar's filters, its way to the canvas), the report; a sidebar with
  the data summary and filters, snapshots, the filter manager, Show code
  (Python and R), hover tools on graphs and tables (expand, download, pin).
- **The offline page** (`index.html`): the same header and pages, the canvas
  with every template, its results and code, the Tutorial, the TLG Catalog,
  the six sample studies and your CSV files as data sources; the team's
  tracker and its dashboard, a copy read from the database, synced back
  card by card.

## The data

Sources (`zeal.ingest`, the Data dialog and `?data=<key>` addresses):
**bundled** (the committed study: `fixtures/sdtm`, DM, SUPPDM, EX, DS, AE,
VS and LB → ADSL/ADAE by Zeal's pipelines, the other datasets drawn for the
same subjects; ADLB from LB on the canvas and in `build/`), **synthetic** (N
subjects, a seed, generator arguments per dataset), **parquet** / **files** (a
folder of ADaM files: parquet, csv, xpt, sas7bdat, feather, tsv, json, xlsx;
uploads too), and the six **sample studies** (`zeal.studies`: HORIZON-Lung,
CARDIA-HF, NEUROVISTA-AD, RESOLVE-RA, CURE-B, BALANCE-T2D). Raw data are
checked against the data contract (`zeal.contract`), pre-processed
(`zeal.preprocess`), cached (`zeal.pipeline`) and carried with join keys and
reproducible code (`zeal.appdata`).

## Layout

- `zeal/`: ADaM blocks (`adam.py`, `adae.py`, `adlb.py`; SDTM read trimmed, controlled terms in
  upper case: `adam.tidy_sdtm`), the independent QC program (`qc.py`), the demo team and page
  (`demo.py`, `demo_page.py`), runtime (`graph.py`), host (`host.py`), the
  header and menu (`shell.py`), the app's pages (`appframe.py`), app and modules (`app.py`),
  data (`ingest.py`, `preprocess.py`, `pipeline.py`, `appdata.py`, `data_source.py`,
  `studies.py`, `contract.py`, `options.py`), exports (`export.py`), ARDs (`ard.py`), QC
  (`qc.py`), palette (`theme.py`), the offline page (`offline.py`), canvas templates
  (`templates.py`, `pipelines.py`), the team (`accounts.py`: accounts, roles, sessions,
  access; `tracker.py`: the tracker and its dashboard; `team.py`: their pages and API)
- `zeal/tlg/`: the TLG runtime: an interpreter of the templates' R syntax over numpy, R's
  functions by package (`lib/`), statistics, tables, listings, graphs, the study's datasets
  (`data.py`), reading ADaM files (`io.py`), the Python API and export (`api.py`,
  `pyexport.py`, `templates_py.py`)
- `zeal/r/`: R syntax read and written as R does (parser, deparser, graphs): how the canvas
  reads the templates and pasted code, and writes the R cards of the code deck
- `zeal/codegen/`: the code deck: R v1 (tern), R v2.0 ({cards}), SAS, Python
- `zeal/library/`: the block registry, templates (also as Python: `templates_py/`), the
  cardinal catalog, the sample studies, the data contracts, as data
- `www/`: the block editor (`zeal_editor.*`), the board, the shell (header, menus, views,
  Jump bar, Data dialog: `zeal_shell.*`), the app's pages (`zeal_app.*`, `zeal_pages.js`),
  the tools over graphs and tables (`zeal_tools.js`), the team's pages (`zeal_team.*`,
  `zeal_tracker.js`, `zeal_dashboard.js`; offline: `zeal_local.js`), the ARD engine, the
  offline stand-in, the highlighting, the tutorial, the Zeal look (`zeal_look.css`: fonts,
  headings by weight, tables, buttons by kind)
- `tests/`: pytest and Playwright; [USE_CASES.md](tests/USE_CASES.md): every use case, what
  can go wrong with it, the tests that keep it (checked by `tests/test_use_cases.py`);
  `tests/r_suite/`: the R app's 230 tests, one Python
  counterpart each ([MAPPING.md](tests/r_suite/MAPPING.md)); `tests/golden/`: what the R build
  produced (templates, schemas, its offline page's data), the references
- `tools/`: `py39_check.py` (what Python 3.9 cannot read), `r_suite_mapping.py`, `demo.js` and
  `demo_shots.js` (`npm run demo`: the pictures of demo.html), `js_coverage.js` (the scripts' coverage),
  `make_submission.py` (the repository for submission)
- [report.md](report.md): what was built, what was found, what is left
