# Zeal

Zeal is generation 5 of the clinical analysis deck: ADaM pipelines (ADSL, ADAE)
built from SDTM in Python, the 139 TLG Catalog templates and the 33 cardinal
(FDA) templates run in Python, on a structured pipeline board, a block canvas
(in sections, left to right) and the app's pages (TLG Catalog, Learn ARD, Why
ARD, Visualizations, the classic modules, the report). No R, no Shiny. MIT
licensed.

Brand: mint `#91E0B7` with teal `#39909B`, violet `#84579B` and crimson
`#9B3A43`; Lexend and IBM Plex Mono.

**Open [`index.html`](index.html)** (in this folder) in a browser: the whole app in
one file, no server, no install (every template with its result and code, the
board, the pages, the six sample studies, the tutorial).

## Setup

Python **3.9 or later** (macOS's Command Line Tools Python 3.9 works) and, for the
browser tests, Node 18 or later. Tested with Python 3.9 (pandas 2.2, numpy 2.0) and
Python 3.12 (pandas 2.3 with numpy 2.3, and pandas 3.1 with numpy 2.5).

```sh
./setup.sh                   # .venv with Zeal and its dependencies (pip install -e ".[dev]"), then npm install + Chromium
. .venv/bin/activate
```

or by hand:

```sh
python3 -m venv .venv && . .venv/bin/activate
python -m pip install --upgrade pip        # macOS's Python 3.9 comes with pip 21: too old for pyproject.toml
python -m pip install -e ".[dev]"          # or: python -m pip install -r requirements.txt
npm install && npx playwright install chromium
```

`python3 -m pytest` needs pytest: it is in `requirements.txt` and in the `test` /
`dev` extras (`pyproject.toml`). Run the commands below inside the activated
environment (`npm test` calls `python3`: the environment's).

## Run

```sh
python -m zeal serve                    # http://127.0.0.1:8765/  board · /canvas · /catalog · /app (the pages)
python -m zeal serve --study oncology   # start on a sample study (also: --source synthetic|parquet|files, --data-dir)
python -m zeal offline                  # index.html: the whole app in one file (--templates, --studies, --no-results)
python -m zeal tlg AET02                # a TLG template, run by its Python script (--code: the script; --r: its R source)
python -m zeal templates-py             # every template as a Python script: zeal/library/templates_py/
python -m zeal build                    # ADSL + ADAE from fixtures/sdtm into build/, the QC compare, build/index.html
python -m pytest -q                     # the Python tests (incl. tests/parity)
npm test                                # build, pytest, Playwright
```

```python
import zeal
res = zeal.load_data(study="cardiology")            # the analysis-ready datasets (cached: memory, disk)
data = zeal.build_data(source="synthetic", synthetic={"N": 200, "seed": 7})
print(data.code)                                     # the Python that draws the same data again
data.join_keys["ADSL", "ADAE"]                       # ['STUDYID', 'USUBJID']
```

## The app

The top bar (the same on every page of the host and in `index.html`): the three
views, **Pipeline board**, **Canvas**, **TLG Catalog**; **Modules**, every output
by class (Demographics, Adverse Events, Labs, Vital Signs & ECG, Exposure &
Medications, Efficacy, Graphs, Exploratory, Data, ADaM pipelines), each class a
flyout of its outputs: a click opens the output's template on the canvas as
blocks, *module* opens its classic page (filters in the sidebar, Add to Report,
Show code); **Learn** (Learn ARD, Why ARD, the Tutorial); **Report**; then the
command bar (Ctrl K), the Tutorial, the data, Appearance and the light / dark
switch (T).

- **Pipeline board**: an ADaM pipeline as regions left to right (Sources, Start,
  Bring in, Dates, Flags, Events, Baseline & groups, Output), a lane per dataset;
  a block snaps into the region of its task; block templates and canvas templates.
- **Canvas**: blocks, wires and the code deck (Python, R v1, R v2.0, SAS). With
  *Sections* on (the default) a TLG template reads left to right, **Data →
  Layout & analyses → Output**, and a stack snaps into the column of its task;
  an ADaM pipeline gets its steps as columns (*Regions*) and *Open on the board*.
  The inspector says where a block sits, what it reads, gives and who uses it.
- **The pages** (`/app` on the host): the TLG Catalog (every output, its result,
  code and ARD), Learn ARD (the ARD inspector, lessons, cheat sheet, cardinal),
  Why ARD, the Visualizations, Data Table, Variable Browser, the exploratory,
  safety and efficacy modules, the report.

## The data

Sources (`zeal.ingest`, the app's Data dialog and `?data=<key>` addresses):
**bundled** (the committed study: `fixtures/sdtm` → ADSL/ADAE by Zeal's pipelines,
the other datasets drawn for the same subjects), **synthetic** (N subjects, a
seed, generator arguments per dataset), **parquet** / **files** (a folder of
ADaM files: parquet, csv, xpt, sas7bdat, feather, tsv, json, xlsx; uploads
too), and the six **sample studies** (`zeal.studies`: HORIZON-Lung,
CARDIA-HF, NEUROVISTA-AD, RESOLVE-RA, CURE-B, BALANCE-T2D; all six in `index.html`).
Raw data are checked against the data contract (`zeal.contract`), pre-processed
(`zeal.preprocess`), cached (`zeal.pipeline`) and carried with join keys and
reproducible code (`zeal.appdata`).

## No R

No R is installed, run or needed: no `.R` file is left (`tests/test_r_free.py`).
R stays a *language* Zeal reads and writes: the TLG templates' sources and the R
cards of the code deck, run by Zeal's own R interpreter in Python; every template
also exists as a Python script (`zeal/library/templates_py/`), which
`python -m zeal tlg` runs. Gen 4's outputs are kept as references for the
contract tests (`tests/golden/gen4_*`, `zeal/gen4.py`, `tests/parity/`).

## Layout

- `index.html`: the whole app, offline (`python -m zeal offline`)
- `zeal/`: ADaM blocks (`adam.py`, `adae.py`), runtime (`graph.py`), host (`host.py`), the app's
  frame and pages (`frame.py`, `pages.py`, `tags.py`), app and modules (`app.py`), data
  (`ingest.py`, `preprocess.py`, `pipeline.py`, `appdata.py`, `data_source.py`, `studies.py`,
  `contract.py`, `options.py`), exports (`export.py`), ARDs (`ard.py`), QC (`qc.py`), palette
  (`theme.py`), the offline page (`offline.py`), Gen 4's contracts (`gen4.py`)
- `zeal/tlg/`: the TLG runtime (R's functions by package in `lib/`, statistics, tables, listings,
  graphs), the study's datasets, reading ADaM files, the Python API and export
- `zeal/r/`: R code read and written exactly as R does (parser, deparser, graphs, compile)
- `zeal/codegen/`: the code deck: R v1 (tern), R v2.0 ({cards}), SAS, Python
- `zeal/library/`: the canvas's blocks (`blocks.json`), templates (also as Python:
  `templates_py/`), the cardinal catalog, the sample studies, the data contracts
- `www/`: the block editor (`zeal_editor.*`), the board, the top bar and pages (`zeal_nav.js`,
  `zeal_app.*`, `zeal_pages.js`, `zeal_ui.js`, `zeal_tlg.js`), the shell, the ARD engine, the
  offline stand-ins (`zeal_standin.js`, `zeal_offline.js`), the highlighting, the tutorial, the look
- `tests/`: pytest and Playwright (`tests/js`); `tests/parity/`: Gen 4's 230 tests, one Python
  counterpart each ([MAPPING.md](tests/parity/MAPPING.md)); `tests/golden/`: what Gen 4 produced
- `setup.sh`, `requirements.txt`, `pyproject.toml`: the environment
- [report.md](report.md): what was built, what was found, what is left
