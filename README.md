# Zeal

Zeal is generation 5 of the clinical analysis deck: ADaM pipelines (ADSL,
ADAE, ADLB) built from SDTM in Python, each checked by an independent QC
program, the 139 TLG Catalog templates and the 33
cardinal (FDA) templates run in Python, on a pipeline board, a block canvas
(every module's blocks in a left-to-right flow of categories; ADaM pipelines
in lanes), a TLG Catalog, and the app's pages: the Modules menu, Learn ARD,
Why ARD, the Visualizations, the exploratory and TLG modules, the report;
and for a team: accounts with roles, a login, an administration page, a
study tracker (a spreadsheet: tasks, risks, QC needs, FL / SL, status,
anything) and its dashboard, shared live on the host and carried by the
offline page as a copy whose changes come back card by card. No R, no
Shiny. MIT licensed. **A tour of every feature: [demo.html](demo.html).**

Brand: mint `#91E0B7` with teal `#39909B`, violet `#84579B` and crimson
`#9B3A43`; Lexend and IBM Plex Mono.

## Install

Python 3.9 or later (macOS's system Python 3.9 works) and, for the browser
tests only, Node 18+.

```sh
python3 -m pip install -r requirements.txt        # pandas, numpy, scipy, statsmodels, matplotlib, pyarrow, openpyxl, jsonschema, pyreadstat, pytest
python3 -m pytest -q                               # the Python tests
python3 -m pytest tests/test_adam.py               # the ADaM layer alone: every derivation, contract and QC compare
npm install && npx playwright install chromium     # the browser tests (optional)
npm test                                           # build, pytest, Playwright (twice for drag and drop: the headless
                                                   # shell, then Chrome's engine in full, new headless mode)
```

On a Python where `pip` installs into the system (a managed Python, or
macOS's without a virtual environment), use a virtual environment first:
`python3 -m venv .venv && . .venv/bin/activate`.

## Run

```sh
python3 -m zeal serve                    # http://127.0.0.1:8765/ : the pipeline board
                                         #   /canvas  the canvas   /catalog  the TLG Catalog
                                         #   /app     Learn ARD, Why ARD, Visualizations, modules, report
python3 -m zeal serve --study oncology   # start on a sample study (also: --source synthetic|parquet|files, --data-dir)
python3 -m zeal offline                  # index.html at the project's root: the app in one file, no server,
                                         #   with a copy of the team's tracker (--state DIR, --no-tracker)
python3 -m zeal demo --serve             # a demo: six accounts of every role, twenty tasks (demo-state/)
python3 -m zeal demo-page                # demo.html: every feature, its screenshot (tools/demo_shots.js takes them)
python3 -m zeal tlg AET02                # a TLG template run by Zeal's interpreter (--python: its Python)
python3 -m zeal ard my_table.R           # the {cards} code of an rtables program (or of a TLG output: AET02)
python3 -m zeal templates-py             # every template as a Python script: zeal/library/templates_py/
python3 -m zeal build                    # ADSL, ADAE, ADLB from fixtures/sdtm into build/, with the QC compares
python3 -m zeal serve --cert c.pem --key k.pem   # HTTPS by Zeal itself (the session cookie is then Secure)
python3 -m zeal admin create ada --role admin    # the team's first administrator, from a terminal (or /login in a browser)
python3 -m zeal admin list | reset NAME | role NAME lead | access login|open
```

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
  is kept and marked, never lost. **Together on one page**: the initials of
  who else has the tracker open, an outline in their colour on the cell each
  is on (a pencil when editing it); a cell someone changed since you read it
  is not overwritten: a card shows yours (A) and theirs (B), keep either,
  and both edits are in the row's history. The page follows the team's
  changes every few seconds.
- **Offline**: the offline page (`index.html`) carries a copy of the
  tracker, read from the team's database when it is built (names and
  roles, no e-mail, no password). Edit it there: your changes stay in that
  browser; **Save my changes** writes them as a file, and the host's
  **Tracker › Sync › Bring in an offline copy's changes** takes the file: a
  card per change, A (the copy's) or B (the host's), the clean ones A by
  default, the conflicts to choose. **Tracker › Sync › A copy for the
  offline page** gives the host's newer copy as a file; **Load the host's
  copy** in the offline page sets your changes on it, a card for each the
  host changed too.
- **`/dashboard`**: done, open, late, due this week, waiting for QC, open
  risks; by status, type, QC need, priority; a risk × priority matrix;
  progress over time; everyone's load as FL and as SL; any column by any
  other; what is yours.
- **`/admin`**: the accounts, access and the session's length, the activity
  log (logins, accounts, the tracker's changes).

The accounts, their sessions (logins survive a restart of the host), the
tracker and the activity log are one SQLite file in the state directory
(`instance/` at the project's root, `ZEAL_STATE_DIR`, or `serve --state`). Passwords:
PBKDF2-SHA256 (240,000 iterations, salted); sessions: an HttpOnly,
SameSite=Lax cookie whose token the host keeps only as a digest; five wrong
passwords lock a name for five minutes; changes need the header `X-Zeal: 1`
(a form of another site cannot send it). HTTPS: `serve --cert --key`, or a
TLS proxy in front of Zeal with `ZEAL_COOKIE_SECURE=1` (the cookie Secure).
Single sign-on (LDAP, OIDC) is not there: the administrator hands out the
accounts.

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
  administration, log out); the Report; **Appearance** (mode; text size;
  **typeface**: Lexend, Helvetica Neue where it is installed, the system's or
  a serif; **headings** bold, or **by weight**: thin large titles, light
  sections, medium sub-sections; the canvas's grid; motion; tips); the light
  / dark switch. Buttons are tinted by what they do (teal: open, data;
  violet: export; crimson: remove; mint: the main action); every table has a
  tinted header and alternate rows.
- **The canvas**: blocks and templates, laid out as a **flow**, left to
  right: any module's blocks in the columns of their category (Data,
  Prepare, Layout, Analyze, Output; only those it uses), Zeal's ADaM blocks
  in **lanes**, one column per step (Sources, Start, Bring in, Dates, Flags,
  Events, Baseline & groups, Output), one lane per dataset, a block snapping
  into its step's column; a table's chain goes on the row of the ADaM it
  reads (the lanes button turns it off: free positions); **Canvas
  templates**: eight whole ADaM pipelines and six flows from SDTM to an
  output (DMT01, DST01, AET01, AET02, AET02 as an ARD, AEL02); the code deck
  (R v1, R v2.0 {cards}, SAS, Python); the result with every export; the
  Tutorial.
- **The app's pages** (`/app` on the host): Learn ARD (the inspector, the
  lessons, the cheat sheet, the cardinal catalog), Why ARD (the story),
  the Visualizations, the Data Table, the Variable Browser, twelve exploratory
  modules, each TLG module's page (its table computed in the browser with
  the sidebar's filters, its way to the canvas), the report; a sidebar with
  the data summary and filters, snapshots, the filter manager, Show code
  (Python and R), hover tools on graphs and tables (expand, download, pin).
- **The offline page** (`index.html`): the same header and pages, the canvas
  with every template, its results and code, the Tutorial, the TLG Catalog,
  the six sample studies and your CSV files as data sources.

## The data

The synthetic SDTM (`fixtures/sdtm`, `zeal.fixtures`): DM, SUPPDM, EX, DS, AE,
VS and LB of a fictitious study, 420 screened subjects and 400 randomised,
reproducible byte for byte, with golden subjects for every edge case of the
rules (a held first dose, a partial death date, a lab not done at day 1, an
unscheduled visit nearer its window's target, ...). Zeal's pipelines make
ADSL (400 rows), ADAE (1,024) and ADLB (14,099) from them; `zeal/qc.py`
makes the same three a second time, without pandas and without Zeal's code,
and compares them value by value (`python -m zeal qc`).

Sources (`zeal.ingest`, the Data dialog and `?data=<key>` addresses):
**bundled** (the committed study: `fixtures/sdtm` → ADSL/ADAE by Zeal's
pipelines, the other datasets drawn for the same subjects), **synthetic** (N
subjects, a seed, generator arguments per dataset), **parquet** / **files** (a
folder of ADaM files: parquet, csv, xpt, sas7bdat, feather, tsv, json, xlsx;
uploads too), and the six **sample studies** (`zeal.studies`: HORIZON-Lung,
CARDIA-HF, NEUROVISTA-AD, RESOLVE-RA, CURE-B, BALANCE-T2D). Raw data are
checked against the data contract (`zeal.contract`), pre-processed
(`zeal.preprocess`), cached (`zeal.pipeline`) and carried with join keys and
reproducible code (`zeal.appdata`).

## Layout

- `zeal/`: ADaM blocks (`adam.py`, `adae.py`, `adlb.py`) and their independent QC (`qc.py`), runtime (`graph.py`), host (`host.py`), the
  header and menu (`shell.py`), the app's pages (`appframe.py`), app and modules (`app.py`),
  data (`ingest.py`, `preprocess.py`, `pipeline.py`, `appdata.py`, `data_source.py`,
  `studies.py`, `contract.py`, `options.py`), exports (`export.py`), ARDs (`ard.py`), QC
  (`qc.py`), palette (`theme.py`), the offline page (`offline.py`), canvas templates
  (`templates.py`, `pipelines.py`), the team (`accounts.py`: accounts, roles, sessions,
  access; `tracker.py`: the tracker, its dashboard, its offline copy and sync; `team.py`:
  their pages, the API, presence), the demo and demo.html (`demo.py`)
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
  `zeal_tracker.js`, `zeal_dashboard.js`, the change cards `zeal_sync.js`, the offline copy
  `zeal_offline_team.js`), the ARD engine, the offline stand-in, the
  highlighting, the tutorial, the Zeal look
- `tests/`: pytest and Playwright; `tests/test_adam.py`: the ADaM layer in one file;
  [USE_CASES.md](tests/USE_CASES.md): every use case, what
  can go wrong with it, the tests that keep it (checked by `tests/test_use_cases.py`);
  `tests/r_suite/`: the R app's 230 tests, one Python
  counterpart each ([MAPPING.md](tests/r_suite/MAPPING.md)); `tests/golden/`: what the R build
  produced (templates, schemas, its offline page's data), the references
- `tools/`: `py39_check.py` (what Python 3.9 cannot read), `r_suite_mapping.py`, `demo_shots.js`
  (demo.html's screenshots, from a demo host)
- [report.md](report.md): what was built, what was found, what is left
