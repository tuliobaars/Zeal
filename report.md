# Zeal (Gen 5): report

Round 5 brings back everything the old app had around the canvas and gives
the canvas a structure. Zeal now runs on **Python 3.9** (checked on a real
CPython 3.9.5), installs with one script, and its top bar carries **Modules**
(every output, by class of output), **Learn** and **Report** on every page.
The rest of the old offline app (Learn ARD, Why ARD, the Visualizations, the
TLG Catalog's output view, the Data Table, the Variable Browser, the 12
exploratory, 15 safety and 9 efficacy modules, the report, the command bar,
the tutorial) is ported to Zeal, on the host and in **`index.html`** at the
root of the project, which also has the pipeline board. The canvas reads
**left to right** in sections (TLG templates) or regions (ADaM pipelines), and
a block snaps into the column of its task. Nothing was removed.

Earlier rounds are in the appendices (A: round 4, B: round 3, C: round 2,
D: round 1). "Gen 4" is the R/Shiny generation Zeal replaces.

## 1. Summary

| Asked | Done | Evidence |
|---|---|---|
| **Python 3.9** (macOS Command Line Tools): `SyntaxError: f-string expression part cannot include a backslash` in `zeal/tlg/listings.py` | Two f-strings used 3.12-only syntax (`listings.py:133`, `host.py:406`); both rewritten. A real CPython 3.9.5 was set up in the sandbox (Ubuntu's `python3.9` packages, wheels for 3.9: pandas 2.2.3, numpy 2.0.2, scipy 1.13.1): the whole suite ran on it, which found **one more 3.9-only failure**, fixed (section 3) | On Python 3.9.5: `compileall` clean, the package imports, **all 2,771 pytest pass** (section 6). `tests/test_py39.py` (614 tests): every file parses with 3.9's grammar, no f-string part 3.9 cannot read, `X | Y` annotations only under `from __future__ import annotations`, the Python Zeal *writes* (code deck, reproducible data code) reads as 3.9; with `ZEAL_PY39=/path/to/python3.9` it also compiles and imports with that interpreter |
| `python3 -m pytest` fails: no pytest | `requirements.txt` (everything, pytest included); `pyproject.toml`: `requires-python >= 3.9`, extras `io`, `test`, `dev`, a `zeal` command; **`setup.sh`** (a `.venv`, pip upgraded first since macOS's Python 3.9 has pip 21, `pip install -e ".[dev]"`, `npm install`, Chromium); README: Setup | `setup.sh` run from a copy of the project (section 6) |
| **Modules in the top bar**, by class of output, each a nested dropdown; a click loads the canvas with that template | **Modules** (on every page): Demographics, Adverse Events, Labs, Vital Signs & ECG, Exposure & Medications, Efficacy, Graphs, Exploratory, Data, ADaM pipelines; each opens a flyout of its outputs (ID and type). A click opens the template **on the canvas** as blocks (ADaM pipelines: **on the board**); *module* opens the classic page (sidebar filters, its population, Add to Report, Show code). Keyboard: arrows, Enter, Esc | `test_frame.py` (every item opens a template, page or module that exists; every Gen 4 module is reachable); Playwright `app.spec.js` |
| **Port the rest of the old offline app**: module menu, Learn ARD, Why ARD, Visualizations, Tutorial, TLG Catalog; the board offline too; the offline Lines | The app's frame is Python (`zeal/frame.py`, `zeal/pages.py`: Gen 4's `html_app.R`, `teaching.R`, `story.R`, `tlg_catalog.R` UI) and its browser side is Gen 4's JavaScript, rebranded (`zeal_app.js`, `zeal_pages.js`, `zeal_ui.js`, `zeal_tlg.js`) with Bootstrap replaced by 200 lines (`zeal_nav.js`). **44 pages**: Canvas, Pipeline board, TLG Catalog, Learn ARD, Why ARD, Visualizations, Data Table, Variable Browser, 12 exploratory, 15 safety, 9 efficacy modules, plus the Report. Every "Show code" is now **Python** (pandas, matplotlib, statsmodels, Zeal); Learn ARD's code tab puts tern, {cards} and Zeal's Python side by side. Offline, the board answers from each pipeline template run at build time (`zeal_offline.js`); the Tutorial is there. On the host: `/app`, fed by `/api/appdata`, `/api/tlg`, `/api/learn` (outputs and ARDs computed in Python) | Playwright `app.spec.js` (4 tests: offline and host); `test_frame.py` (host APIs) |
| Lines did not show; the Lines button did not open | **Both were bugs since round 4**: the wire colours (`--bk-role-*`) were never defined, so every role-coloured wire had `stroke: none` (host and offline); the Lines legend sat on the canvas, whose pointer-down started a pan and swallowed the click. Fixed | Playwright: every wire has a stroke; the legend opens |
| The ADSL canvas and inspector too hard: regions left to right towards the output, snap per task type, as on the board; canvas templates besides block templates | **Regions** (ADaM pipelines on the canvas): a column per step (Sources, Start, Bring in, Dates, Flags, Events, Baseline & groups, Output), a row per dataset (ADSL, ADAE); each step of a dataset is a stack in its column, piped left to right; a block added anywhere goes into its dataset's pipe at its step. **Sections** (TLG templates): **Data → Layout & analyses → Output**; a stack moved or added snaps back into the column of its task (its height in the column is kept). One switch (*Sections* / *Regions*, remembered); off gives the round-4 layout and bands. *Open on the board* takes an ADaM canvas to the board. The inspector says, for every block, where it sits ("Section 3 of 3: Output"), what it reads, takes, gives and who uses it. Canvas templates: the board's gallery (also offline now), the canvas's Templates tab | Playwright `host.spec.js` (regions, sections, snapping, board link, inspector; screenshots `canvas-regions.png`, `canvas-sections.png`) |
| Zeal's palette and complements everywhere; fonts, logo, icons to suit | The ported styles (`zeal_app.css`, 1,700 lines) were recoloured to Zeal's scales: each colour of the old look replaced by the nearest Zeal token (OKLab), greys to the neutral scale. Arms are teal, violet, crimson, mint. The Zeal templates' icons were blank (the canvas had no icon for them, the offline catalog did not carry them): fixed | `test_theme.py`: every hex colour of every style sheet is a Zeal token |
| A light / dark switch, easy to reach | In the top bar of every page, with its word (*Dark* / *Light*), key **T**, and the Appearance panel (also: text size, spacing, accent among mint / teal / violet / crimson, corners, contrast, motion) | Playwright |
| Alternating row colours in the Blocks / Templates lists | The canvas's palette, the board's palette and the Modules menu's rows alternate (a mint tint) | screenshots |
| The offline page's top bar misaligned; align the UI | One row: logo, views, menus, then the command bar, Tutorial, data, Appearance, light / dark; every item on the same centre line | Playwright: the items' vertical centres within 3 px |
| Code pane tabs on two lines, Python included (offline too) | Checked offline: R v1, R v2.0, SAS, **Python / pandas + zeal.tlg**, each label a column | Playwright `app.spec.js` |
| Keep the six sample studies | All six travel in `index.html` (the data badge lists them with the study's own data); the host's Data dialog offers them | `test_index_html.py`: 7 sources |
| Remove the remaining R-related files; keep Zeal R-free | No `.R` file, no R package file, no file named `r_*`, nothing starts R: `zeal/r_build.py` → `zeal/gen4.py`; `zeal/library/r_registry.json` → **`blocks.json`** (the canvas's blocks, Zeal's own: `zeal.registry.registry_base()`); `tests/golden/r_*` → `gen4_*`; `tests/r_suite/` → `tests/parity/`; `tools/r_suite_mapping.py` → `tools/parity_mapping.py`. `python -m zeal tlg AET02` runs the template's **Python script**; `--r` runs its R source through Zeal's interpreter | `tests/test_r_free.py` |
| `index.html` of the app at the project's root; `build/index.html` is Zeal's | **`index.html`** (2.1 MB): the whole app, 178 templates with results and code, the board, Learn ARD's 87 ARDs, the 44 pages, 7 sources. `python -m zeal offline` writes `index.html` by default (all studies). `python -m zeal build` writes `build/index.html`, again only when its sources change (a hash of the code, scripts, styles, library and fixtures) | `test_index_html.py` |

**Tests: 2,823 pass** with `npm test`: **2,770 pytest** (2,140 in round 4; 1 more skipped: the Python 3.9 compile test, which needs `ZEAL_PY39`) and **53 Playwright** (48), in about 22 minutes (the first run also writes `build/index.html`: 2 to 3 minutes). The same suite passes on **Python 3.9.5** (2,771 pytest, the 3.9 compile test included) and on **pandas 3.1.1** (2,770 pytest and 53 Playwright).

## 2. How it fits together

```
            zeal/frame.py (the top bar, the 44 pages)       zeal/pages.py (TLG Catalog, Learn ARD, Why ARD, ...)
                     |                                                  |
     +---------------+-----------------+                                |
     |                                 |                                |
 host: every page's top bar;      offline: index.html (zeal/offline.py) = frame + pages
 /app = the pages                   + the canvas (zeal_standin.js answers it)
   data: /api/appdata               + the board (zeal_offline.js answers it)
   an output: /api/tlg              + data: 7 sources, 178 templates run, 87 ARDs, 6 pipeline runs
   an ARD: /api/learn
     |                                 |
     +---------------+-----------------+
                     |
   www/: zeal_nav.js (menus, tabs, dialogs: Bootstrap's API in 200 lines), zeal_app.js (the
   pages, the filters, the classic modules, the report), zeal_pages.js (charts, Learn ARD,
   Why ARD), zeal_ui.js (command bar, shortcuts, pins, viewer, appearance), zeal_tlg.js,
   zeal_editor.js (the canvas: sections, regions), zeal_board.js, zeal_engine.js (ARDs in the page)
```

The pages compute what moves in the browser (the filters, the charts, the
four native ARDs, the classic modules' tables) and read what the build or the
host computed in Python (the 178 templates' results and code, the ARDs of
Learn ARD, the board's runs).

## 3. Findings

- **Two round-4 bugs hid in the canvas.** The wire colours by role (`--bk-role-rows`, ...) were referenced and never defined, so `stroke: color-mix(... var(--bk-wc) ...)` was invalid and every role wire was drawn with no stroke, on the host too: the "offline lines" the user missed were missing everywhere. The Lines legend never opened: the canvas's pointer-down began a pan. Both are now covered by Playwright.
- **Python 3.9 had one more failure than the syntax error.** pandas 2.2.3 (the last for 3.9) raises `FloatingPointError: overflow` in `to_datetime(unit="D")` on arrays holding NaN with numpy 2.0.2; on 3.12's pandas it passes. Dates are now converted by hand (nanoseconds, NaT from the NA mask). Only a real 3.9 run could find it.
- **A fresh install gets pandas 3, which nothing had run on.** The sandbox's Python had pandas 2.3; `setup.sh` in a clean folder installed pandas 3.1.1 and numpy 2.5.5 (what pip gives Python 3.12 today), and `python -m zeal build` crashed while writing `build/index.html`: pandas 3 keeps text in its own string dtype, where `Series.map` turns a `None` back into NaN and `dtype == object` is false. Six tests failed on pandas 3 for the same reason (dictionaries, CSV dates, fixtures' types). `zeal.compat.is_text()` now takes both dtypes; the suite passes on pandas 2.2 (Python 3.9), 2.3 and 3.1 (Python 3.12). `pandas>=2.0,<4`.
- **Learn ARD has far more ARDs than Gen 4's page.** In Gen 4's index.html, 59 of its 87 table ARDs were errors (R packages missing where it was built); in Zeal's, **79 of 87** are computed (8 remain: models and survival tables whose ARD is partial, or not a table).
- **176 of 178 templates give their result** in `index.html`; the other two are the empty boards, which say "variables of the spec not derived yet" by design.
- **The frame had to drop Bootstrap, not the scripts.** Gen 4's scripts call `bootstrap.Tab`, `bootstrap.Modal` and listen to `shown.bs.tab`; `zeal_nav.js` answers exactly those, so the ported scripts run unchanged in their logic.
- **Sections follow the stacks' tasks.** A stack goes to the section of its furthest task (a data stack ending in a join stays in Data, a layout stack in Layout, `build_table` and its sorts in Output); stacks used by another in the same section sit to its left. For ADaM pipelines a stack is cut wherever the step changes, so a pipeline reads like the board.
- **The licence holder** (LICENSE: "Zeal authors") still needs your confirmation.

## 4. How to run

```sh
cd zeal
./setup.sh && . .venv/bin/activate                 # Python 3.9+, then Node for the browser tests
python -m zeal serve                               # / board · /canvas · /catalog · /app (the pages)
python -m zeal offline                             # index.html: the whole app in one file
python -m zeal tlg AET02                           # a template, by its Python script
python -m pytest -q                                # Python tests (ZEAL_PY39=... also compiles with a Python 3.9)
npm test                                           # build (incl. build/index.html), pytest, Playwright
```

## 5. Files added or changed in this round

- New: `zeal/frame.py`, `zeal/pages.py`, `zeal/tags.py`, `zeal/compat.py` (text columns in pandas 2 and 3); `www/zeal_nav.js`, `zeal_app.js`, `zeal_app.css`, `zeal_pages.js`, `zeal_ui.js`, `zeal_tlg.js`, `zeal_offline.js`, `zeal_apphost.js`; `index.html`; `setup.sh`, `requirements.txt`; tests `test_py39.py`, `test_frame.py`, `test_r_free.py`, `test_index_html.py`, `tests/js/app.spec.js`.
- Changed: `zeal/offline.py` (the frame, the board, Learn ARD, all studies, `index.html` by default, `build_if_needed`), `zeal/host.py` (the top bar on every page, `/app`, `/api/appdata`, `/api/tlg`, `/api/learn`), `zeal/ard.py` (`learn_data()`), `zeal/registry.py` (`registry_base()`), `zeal/__main__.py` (`build/index.html`, `tlg` runs Python), `zeal/tlg/frame.py` (dates on 3.9), `zeal/tlg/listings.py` (3.9), `zeal/adae.py`, `zeal/studies.py`, `zeal/tlg/dictionaries.py`, `zeal/tlg/io.py` (pandas 3); `www/zeal_editor.js` (sections, regions, pipe wires left to right, the board link, the TLG inspector in plain words, the wire colours, the Lines legend, template icons), `zeal_editor.css` / `zeal_canvas.css` / `zeal_board.css` (alternating rows, sections, regions), `zeal_board.js` (`?template=`, `load()`), `zeal_shell.js`; `pyproject.toml` (3.9+, extras, `zeal` command), `package.json` (0.5.0).
- Renamed: see the R row of the summary.
- Screenshots: `docs/app-modules-menu.png`, `app-canvas-aet02.png`, `app-catalog.png`, `app-learn-ard.png`, `app-board.png`, `app-dark.png`, `canvas-sections.png`, `canvas-regions.png` (Playwright writes them to `build/screens/` on every run).

## 6. Environment and checks run this round

- Python 3.12 and **CPython 3.9.5** (Ubuntu focal's `python3.9` packages unpacked in `/tmp`, wheels installed with uv: pandas 2.2.3, numpy 2.0.2, scipy 1.13.1, statsmodels 0.14.6, pyarrow, pyreadstat, openpyxl, jsonschema, pytest 8.4); Node 22, Playwright 1.56.1 with Chromium. No R.
- Python 3.9.5, before the fixes: `compileall` failed on `listings.py` and `host.py`; after: clean; the suite: 2,138 passed, 2 failed (the date overflow); after the fix, both pass on 3.9.
- Python 3.12 with pandas 2.3.3 / numpy 2.3.5 (the sandbox's): `npm test`: 2,770 pytest in 15 min 13 s, 53 Playwright in 3.4 to 5.1 min, all green (one Playwright test was flaky under load, measuring the sections before the canvas had laid them out: it now waits for them).
- Python 3.12 with **pandas 3.1.1 / numpy 2.5.5** (a fresh `setup.sh` in a copy of the project): first `python -m zeal build` crashed and 6 tests failed (section 3); after the fix, `npm test`: 2,770 pytest and 53 Playwright, all green.
- **Python 3.9.5** with pandas 2.2.3 / numpy 2.0.2: 2,771 pytest, all green (with `ZEAL_PY39`: `compileall` and the imports by the 3.9 interpreter).
- `setup.sh` in a clean copy: a `.venv`, Zeal installed editable with its extras, `python -m zeal build` (3 min with `build/index.html`).
- `index.html` (root) and `build/index.html` opened in Chromium from the disk: no page error; every page, the board, the tutorial, the data badge, the command bar, light and dark (Playwright `app.spec.js` on a page of the same build).

## 7. Known gaps and next steps

- **Changed blocks offline** are not run (no Python in a page): the canvas and the board say "not run in this page"; Zeal's host runs them.
- **Files opened offline** (the data badge) are read as CSV; the host reads every format.
- **Wires across sections** still leave a stack from its bottom port when the target is not to its right (a data stack feeding `build_table` draws its wire into the output column's sockets, which is correct but can cross the Layout column).
- **The old teal look** (appearance accents "by section") is replaced by Zeal's four accents.
- **The copyright holder** in LICENSE needs your confirmation.

---

## Appendix A. Round 4

Round 4 made Zeal stand on its own. The old name went from every file, the
R app's last subjects (its data sources, caches, sample studies, app modules)
became Python, and **every one of the R app's 230 tests got a direct Python
counterpart**. The free canvas got regions for ADaM pipelines and an
inspector in plain words; every output exports in every format; the six
sample studies are data sources; all 172 templates are committed as Python.
(Round 5 renamed some of its files: `zeal/library/r_registry.json` is
`zeal/library/blocks.json`, `tests/r_suite/` is `tests/parity/`,
`tests/golden/r_*` are `tests/golden/gen4_*`, `zeal/r_build.py` is `zeal/gen4.py`.)

### A.1 Summary

| Asked | Done | Evidence |
|---|---|---|
| Rewrite the R tests Zeal did not have (teal app, random.cdisc.data generators and dictionaries, R's caches, sample studies): one Python counterpart per R test | `tests/parity/`: one module per R file (20), one test per `test_that()` (230), its docstring naming the R test. Scenario tests (`[%s]`) run on the same four data scenarios as in R. The features they test were built where Zeal lacked them (section 2) | `tests/parity/MAPPING.md`: **230 / 230**. `tests/parity/test_mapping.py` fails if an R test has no counterpart, two, or if the mapping is stale |
| Rename the old package to Zeal everywhere | Assets moved into `zeal/www` under Zeal names, identifiers and message types renamed, the R build's outputs extracted as goldens, the old directory deleted (section 3) | `grep -ri` for the old name finds nothing (also inside `gen4_page.json.gz`). The R goldens still match byte for byte |
| MIT licence | `LICENSE` (MIT, "Zeal authors") in `zeal/` and at the repository root; `COPYRIGHTS` credits Lexend and IBM Plex Mono (OFL) | `test_look.py::test_the_package_mit_license_no_r_no_junk` |
| Regions and an easier inspector for ADSL blocks on the free canvas | Each run of blocks of one step (Sources, Start, Bring in, Dates, Flags, Events, Baseline & groups, Output) is a coloured band behind its stack, named on its left. A block added or dropped on such a stack snaps into its step. The inspector says, in plain words, the step ("Step 4 of 8: Dates"), what the block reads (domain and variables), needs above it, adds and does to the rows | Playwright: bands, snapping, inspector (screenshot `canvas-regions.png`) |
| Zeal's palette, fonts, logo and icons; no old colours or fonts | The 95 KB Bootstrap restyle is replaced by `zeal_base.css` (52 lines: the editor's token names mapped to Zeal's). The editor's and the highlighting's own colours are now Zeal tokens; topic colours come from the mint/teal/violet/crimson scales; the tutorial button uses the three complements | `test_theme.py::test_every_colour_of_the_styles_is_zeals`: every hex colour in `www/*.css` is a Zeal token; no Inter or JetBrains Mono |
| Keep all six sample studies | `zeal/studies.py` (the R app's `R/studies.R`, 725 lines): HORIZON-Lung, CARDIA-HF, NEUROVISTA-AD, RESOLVE-RA, CURE-B, BALANCE-T2D, with arms, allocation, population, countries, disease variables, endpoints and effects, adverse-event terms, disposition. Offered in the Data dialog and `--study` | `test_studies.py` (5 ports) |
| Two-line tab labels in the Code pane, Python included | "R v1 / tern + rtables", "R v2.0 / cards + gtsummary", "SAS / DATA step, PROC SQL, …", "Python / pandas + zeal.tlg" (or "pandas + zeal.adam" for ADaM canvases). The second line follows the canvas | Playwright (layout is a column, Python's second line) |
| Offline index.html in Python, extended | `python -m zeal offline --studies all`: the sample studies travel as data sources, the app's menu is in the payload, and fonts are data URLs only. The full page (178 templates, 7 sources) is 1.5 MB, built in 93 s | `test_html_app.py` (9 ports) |
| No R code left; the 172 templates as Python | No `.R` file in the project. `zeal/library/templates_py/`: 172 scripts plus `index.json` (`python -m zeal templates-py`) | `test_tlg_python.py`: each committed script equals its regenerated form, runs, and gives exactly the interpreter's result |
| Every output exportable | `POST /api/export`: tables and listings as txt, html, csv, xlsx, json and rtf; data and ARDs as csv, xlsx, json, html, txt and parquet; graphs as svg, png and pdf; the code as .py, .R and .sas; **Export all** as one zip (every output in its main formats, the code, the graph, an `index.html`). Buttons in the canvas's result pane and on the board | Playwright downloads `aet02.rtf` and `aet02.zip` |

**Tests: 2,188 pass** with `npm test`: **2,140 pytest** (1,165 in round 3) and **48 Playwright** (44), in about 10 minutes.

### A.2 What the R tests asked for, and what it took

Of the R app's 230 tests, 51 had been "retired" in round 3 because Zeal had no
such subject. Writing a counterpart for each meant building these subjects.

**The data layer** (`zeal/contract.py`, `ingest.py`, `preprocess.py`, `pipeline.py`, `appdata.py`, `data_source.py`, `options.py`):

- **Sources.** `bundled` (the committed study), `synthetic` (N, a seed, generator arguments per dataset such as `{"ADAE": {"max_n_aes": 1}}`; a seed of `None` draws one and keeps it for the session), `parquet` and `files` (a folder of parquet, csv, xpt, sas7bdat, feather, tsv, json or xlsx files, named after their dataset).
- **Checks.** The data contract (11 datasets, their columns, one row per subject) raises one error listing every problem. Subjects missing from ADSL and default selections missing from the data are warnings.
- **Raw vs analysis-ready.** The study's datasets are generated *raw*, as random.cdisc.data's are: ADQS with screening and baseline, ADEX without TDURD, ADAETTE with count records, ADVS with HIGH HIGH / LOW LOW. The R app's pre-processing is ported rule by rule: ADSL text columns become factors, ADLBPCA is derived, ADQS keeps three visits, the AE flags and basket labels (`tern::aesi_label`) are added, ADAETTE gets `is_event` / `n_events`, and TDURD is simulated with R's own generator (`set.seed(1); sample(1:200, n, TRUE)`, bit for bit: 68, 167, 129, 162, 43 as in R).
- **Caches.** Session memory (the last three sources), a disk cache (`zeal_adam.pkl`), signatures over Zeal's version, the source of every data-producing module and the source's files. Data chosen in the dialog skip the disk cache.
- **The data object.** `zeal.build_data()` gives the datasets, their join keys (every dataset a child of ADSL; ADLBPCA's keys) and the **Python code that reproduces them**, which it runs to make the object (the equivalent of teal's "Show R code").

**The app** (`zeal/app.py`): its menu (board, canvas, TLG Catalog, then 15 safety and 9 efficacy analyses, each a TLG Catalog output), their populations (SEX/AGE for all; SAFFL for safety; ITTFL for efficacy), an app cache keyed by data and options, and a page cache per data key.

**The host:**

- **Per-page data.** Every page and API call carries its data key (`?data=<key>`), as the R app's sessions did. The Data dialog has five ways (sample study, bundled, synthetic, folder, upload); it loads, checks and builds before anything changes, then puts the key in the address without a reload. Other tabs keep their data.
- **New page: the TLG Catalog** (`/catalog`): the classic analyses with their population, every output by topic with its ARD chip (native, complete, partial) and "ARD Ready" badge, and a search box.
- **The Tutorial** (8 lessons on a canvas of its own) is back.
- **The R v2.0 card's ARD view** (its display table and its rows) is computed by Zeal's {cards}.
- **The status message** sends each column list once per page.

**Gaps the ports found and fixed** (each had been silent):

1. **`filter_ard_hierarchical()` was a no-op.** AET10's ARD kept every term; it now keeps those in ≥ 5 % of an arm, as tern's table does.
2. **`strata` was ignored** by `ard_summary`, `ard_tabulate` and `ard_tabulate_value`. LBT01's and VST02's ARDs had lost their row groups.
3. **`c(...) & !where(is.numeric)` crashed** column selection. The untyped translation of DMT01 could not run.
4. **`ard_stack_hierarchical(by_stats = )`** was missing. Every translated AE table failed. Now all 139 translations run.
5. **A package given as a string** (`"tern"`, as R's JSON unboxes one-element vectors) would have been read letter by letter by the new package check, marking every block "missing".
6. **An MMRM subgroup with one patient** gave a singular model. It had passed by numerical luck; such a subgroup is now left out.
7. **Date columns with garbage in their missing slots** could overflow when converted to pandas (a flaky failure). Missing values are now taken from the NA mask.
8. **The study build** took 8.9 s (iterrows, MultiIndex look-ups, per-value schema strings). It now takes 5.9 s cold and 0.1 s from the disk cache.

### A.3 The rename

| Old (‹old›: the former package name) | New |
|---|---|
| `inst/www/‹old›_canvas.js / .css` | `www/zeal_editor.js / .css` |
| `‹old›_engine.js`, `‹old›_highlight.*`, `‹old›_tutorial.js` | `zeal_engine.js`, `zeal_highlight.*`, `zeal_tutorial.js` |
| `inst/offline/‹old›_offline.js` | `zeal_standin.js` (`window.ZealStandIn`) |
| `‹old›.css` (Bootstrap restyle) | `zeal_base.css` (token mapping only) |
| `‹old›Canvas`, `‹old›Highlight`, `‹Old›Engine`, `window.‹old›` | `zealCanvas`, `zealHighlight`, `ZealEngine`, `window.Zeal` |
| messages `‹old›-data/graph/status/deck/...`, storage `‹old›:*` | `zeal-*`, `zeal:*` |
| `zeal/‹old›.py` | `zeal/gen4.py` (the R build's registry and page data) |
| the old directory's `index.html` (R-built page) | `tests/golden/gen4_page.json.gz` (its data), `zeal/library/r_registry.json` |
| goldens `‹old›_r.json`, `‹old›_schemas.json` | `gen4_templates.json`, `gen4_schemas.json` |
| `# ‹old› canvas`, `‹old›::tlg_example_data` in code and goldens | `# Zeal canvas`, `zeal::tlg_example_data` (both sides, so byte identity holds) |
| cardinal `‹old›_code` | `original_code` |
| `upstream/` patch, `tools/extract_‹old›.py`, `tests/R_PORT.md`, `test_r_port.py` | removed: the editor is Zeal's own file; replaced by `tests/parity/` |

The old directory (the R-built page, pkgdown site, docs, unused
scripts) is deleted. Prose that means the R app says "Gen 4". R function names
in docstrings lose the old prefix (`html_source()` rather than the prefixed
name). Eight R test names that contained the old name are quoted the same way
in the inventory and the docstrings.

### A.4 Findings

- **R-faithful factors show data edges R's data never had.** Zeal's study has a randomised, never-dosed subject (ACTARM "Not Treated"). Now that ADSL columns are factors, as in R, ACTARM-split safety tables show an empty **"Not Treated (N=0)"** column, as R would with these data. A `droplevels()` step, or splitting on the planned arm, removes it.
- **Native ARDs and tern tables agree where values are present.** DST01_ARD, and DMT01_ARD for BMRKR2, count N over non-missing values (cards). tern shows a "<Missing>" row with N over all patients. Zeal's study has one missing BMRKR2 and a missing EOTSTT (the never-dosed subject); R's data had none. The cell-by-cell parity tests compare these variables on the present values and say so.
- **Sample studies on Zeal's data.** The profiles name random.cdisc.data's decoded AE terms in mixed case; Zeal's AEDECOD is upper case. Terms are matched whatever their case and written in the data's case. Terms Zeal's dictionary lacks (Hypersensitivity, Hypotension, Cerebrovascular accident) are skipped. A study's draws use R's Mersenne-Twister in a generator of its own, so nobody else's random numbers move. Weighted draws invert the cumulated shares, not R's revsort order, so **a study is reproducible in Zeal but not identical to R's**.
- **A sample study has no SDTM.** It reshapes ADaM data (new IDs, arms, countries). The board's SDTM pipelines say so rather than mixing old SDTM with new ADaM.
- **The folder and upload ways are lenient; `ingest_adam()` is strict.** In the dialog, datasets missing from the contract are named in a warning and the templates that need them say so. The API (and the R test) still raises "missing datasets: ADVS".
- **Licence holder.** The MIT notice names "Zeal authors". This assumes Gen 4's authors are Zeal's; **please confirm** (the MIT licence asks copies to keep the original notice).
- **Speed.** The full pytest suite takes 7.5 to 10 min (was 4). The R ports run all 139 templates three more times: blocks vs catalog, the SAS and ARD translations, catalog rendering. `ZEAL_TEST_SCENARIOS=bundled` shortens the data tests.

### A.5 How to run

```sh
cd zeal
python3 -m zeal serve                              # /  board · /canvas  free canvas (Tutorial) · /catalog  TLG Catalog
python3 -m zeal serve --study cardiology           # start on a sample study
python3 -m zeal offline zeal.html --studies all    # one HTML file, no server
python3 -m zeal templates-py                       # rewrite zeal/library/templates_py/
python3 tools/parity_mapping.py                   # rewrite tests/parity/MAPPING.md
npm test                                           # build, pytest, Playwright
```

### A.6 Environment and checks run this round

- Python 3.12 (pandas, numpy, scipy, statsmodels, matplotlib, pyarrow, pyreadstat, openpyxl, jsonschema, pytest), Node 22, Playwright 1.56.1 with Chromium. No R.
- Baseline before any change: 1,165 pytest in 3 min 58 s, 44 Playwright in 3.9 min (round 3's suite, all green).
- After the rename, before the new features: 1,165 pytest and 44 Playwright, all green.
- Final: `npm test` gives 2,140 pytest in 7 min 34 s and 48 Playwright in 2.1 min, all green. `grep -ril` for the old name returns nothing (node_modules and .git aside).

### A.7 Known gaps and next steps

- **The offline page** is the canvas with every template, plus the studies as data sources. The R app's other offline modules (Visualizations, Learn ARD, Why ARD) are not rebuilt. Their JavaScript (pages, charts) was not kept.
- **Exploratory modules** of teal.modules.general (file viewer, distributions, PCA, regression) have no Zeal page. ADLBPCA is there for when one is built.
- **Regions on the free canvas** are bands along each stack. The board's left-to-right lanes remain the fuller view of a pipeline.
- **The copyright holder** in LICENSE needs your confirmation (section 4).

---

## Appendix B. Round 3

Round 3 took Zeal off R: the 139 TLG Catalog templates and the 33 cardinal templates run in Python, the code deck writes R v1, R v2.0, SAS and Python, the offline page and the R test suite were rewritten. File names are as they were then (round 4 renamed them: see section 3).

### B.1 Summary

| Asked | Done | Evidence |
|---|---|---|
| More descriptive canvas lines, a style per connection type (canvas and board) | **Canvas:** each wire has a role taken from the argument it feeds and what its source gives. The roles are rows, N (denominator), layout, merge, reads (source domain), model/ARD, output, value and "uses". Each role has its own colour, dash and arrowhead, a label (e.g. "N 399 · alt_counts_df", "966 rows", "layout"), a tooltip and a legend. **Board:** an SVG layer with three styles (rows along a lane with "1,024 → 966" labels, reads from the source domains, ADSL merged into ADAE) and a legend | 2 Playwright tests (canvas roles and legend; board lines). Screenshots in `build/screens/` |
| Rebuild the canvas from uploaded files or a file path (parquet, sas7bdat, xpt, csv, json, xlsx, …) | `zeal/tlg/io.py` reads parquet, feather, sas7bdat, xpt, csv/tsv, json and xlsx (one dataset per sheet). It keeps variable labels (SAS, XPT, parquet), recognises dates, trims SAS padding and decodes random.cdisc.data placeholder codes. Each file gets ADaM checks. A **Data** dialog in the header takes dropped files, chosen files or a folder path on the machine. A dry run shows the report; then the datasets replace the synthetic ones, and the canvas and board run again | 3 IO tests (every format, labels, checks, templates on the files), 1 host test, 1 Playwright test (upload → the canvas re-runs DMT01 on the new ADSL) |
| R v2 (ARD/cardinal) and SAS outputs for export, also for Zeal ADaM blocks | The code deck (R v1 tern, R v2.0 {cards} + {gtsummary}, SAS) is ported to Python byte for byte, and a **Python** card is added. **Zeal's 20 ADaM blocks** are translated to R (dplyr/tidyr with three date helpers) and SAS (DATA steps, PROC SORT/TRANSPOSE/SQL) with the same rules. For ADaM pipelines, R v2.0 adds an ARD QC of the derived variables. The board's drawer has Python, R and SAS tabs | The 417 R/SAS deck cards of the 139 templates are **identical to R's output**. The ADaM R code parses as R (Zeal's parser). 8 tests |
| Rewrite all of Gen 4's R tests (230) in Python | `tests/R_PORT.md` maps each of the **230** `test_that()` (21 files, including the 20 scenario tests built with `sprintf`). **179 are ported** to named pytest/Playwright tests and **51 are retired** with a reason (Shiny, teal, bslib, R packaging, random.cdisc.data's generators). New Python ports: dictionaries (10), study data properties (6), speed budgets (3) | `tests/test_r_port.py` checks every entry and that every named test file exists |
| Rewrite the R offline generator (`R/html_app.R`) in Python | `zeal/offline.py` / `python -m zeal offline`. It builds one HTML file with Gen 4's canvas and every template (178), with their statuses, results (tables, listings, SVG graphs) and 4-card decks. The payload is deflate + base64, unpacked by `DecompressionStream`, and uses Gen 4's Shiny stand-in. Also ported: `Gen 4_html_column()`, `_source()`, `_read_data()` | R's encoding is reproduced **exactly** for every ADSL/ADAE/ADTTE column of Gen 4's built page. The full page (178 templates) takes 48 s and is 1.4 MB. 6 pytest + 1 Playwright test (opens from `file://`) |
| Adapt all 139 TLG and 33 cardinal templates in Python, runnable | **Zeal's TLG runtime** (`zeal/tlg/`, about 14.5 k lines) is an R interpreter over numpy with **471 R functions** (base, dplyr/tidyr, rtables, tern, tern.mmrm, rbmi, cards, gtsummary, ggplot2, lattice, rlistings). **139/139 and 33/33 templates run**, from their R code and as canvas graphs (node by node, with statuses). Each exports to readable **Python** (`zeal.tlg.api`) that gives the same result | The Python {cards} is **identical to Gen 4's JS engine on R's own data** (all statistics and formats of the 4 ARD outputs). Numbers were checked against statsmodels/scipy/pandas (Cox, log-rank, KM median, CMH, logistic, ANCOVA, Poisson, shift counts, demographics, AE counts). **172/172 Python exports reproduce the interpreter's output exactly** |
| Remove the R files once adapted | `Gen 4/R`, `tests/testthat`, `man`, `vignettes`, `inst/templates`, `DESCRIPTION`, `NAMESPACE`, `renv.lock`, `app.R`, `.Rproj` and `.Rbuildignore` were removed (100 files). What they held now lives in Zeal (see `Gen 4/R_REMOVED.md`). The data contracts are in `zeal/library/contracts.json`. R's *outputs* (the built `index.html`, the pkgdown site) stay as references | No Zeal code or test reads Gen 4's R sources. The suite passes without them |

**Tests: 1,209 pass** with `npm test` (build, **1,165 pytest**, **44 Playwright**) in about 6 minutes. Round 2 had 306.

### B.2 The TLG runtime (`zeal/tlg/`)

**Why an interpreter.** The templates are R code: 108 distinct node functions and 69 more inside arguments. Their graphs keep R on the wire, and the canvas lets users write R arguments and paste R code. Hand-porting 172 templates would have frozen them. Instead, Zeal interprets the R they are written in. A new template, or an edit on the canvas, runs with no new Python.

**Layers.**

- **Parsing.** `zeal/r` (round 3, first part) parses R exactly as R does, including `:=`. It round-trips all 2,919 template arguments and R's code for the 139 templates.
- **`interp.py`: the language.**
  - Lexical scope, closures with lazy promises, R's argument matching (exact, then partial, then positional), `...`, formulas and purrr lambdas.
  - Pipes: `%>%` with the `.` placeholder, and `|>`.
  - Replacement functions, e.g. `x$a[i] <- v`.
  - Data masks: columns in scope, `.data`/`.env`, and `!!name :=`.
  - Functions whose arguments are quoted (dplyr, tidyselect, aes) receive the expression and its environment.
- **`vec.py`, `frame.py`: R's values on numpy.** NA masks; R's integer/double arithmetic; three-valued logic; factors compared by labels; `as.character()` with 15 significant digits. Data frames keep labels and groups and convert to and from pandas (factors are Categoricals).
- **`lib/`: R's functions, by package.**
  - base/stats/utils (about 200);
  - dplyr/tidyr (verbs, joins, pivots, tidyselect with every helper);
  - rtables (layouts, split functions, `build_table`, `prune_table`, `sort_at_path`, scores);
  - tern (about 55 functions: counts, occurrences by grade, abnormalities, incidence rates, proportions and differences, CMH, odds ratios, survival time and timepoints, Cox pairwise and regression, ANCOVA, Poisson, logistic, subgroups);
  - tern.mmrm and rbmi;
  - cards (`ard_stack`, summary, tabulate, tabulate_value, rows, hierarchical, max, sort/bind);
  - gtsummary (`tbl_summary`, `tbl_hierarchical`, `tbl_ard_*`, overall, stack, strata and their `modify_*`);
  - ggplot2 (12 geoms and stats, facets, log scales, themes) and lattice `xyplot`;
  - tern's graphs (`g_km`, `g_forest`, `g_ipp`, `g_lineplot`, `g_mmrm_lsmeans`);
  - rlistings `as_listing`.
- **Statistics (`stats.py`, `mmrm.py`).**
  - Kaplan–Meier as `survfit`: Greenwood variance, plain CI, and survival's quantile rule.
  - Log-rank and Cox (Efron ties) via statsmodels.
  - tern's binomial intervals.
  - CMH test and CMH difference.
  - Exact conditional-likelihood odds ratio, as `clogit(method = "exact")`.
  - OLS with emmeans-style LS means.
  - Poisson and logistic via statsmodels.
  - **MMRM:** REML with an unstructured covariance, optimised on sufficient statistics by missing-data pattern (0.3 s for 400 subjects × 4 visits). **Satterthwaite degrees of freedom** as mmrm computes them: the gradient of each contrast's variance with respect to the covariance parameters, and their covariance from the REML Hessian. On complete balanced data this gives exactly n − 2, as mmrm does.
  - rbmi conditional-mean imputation with jackknife.
  - R's random numbers bit for bit: Mersenne-Twister with R's seeding scramble, and rejection sampling for `sample()`. So the templates that simulate columns (`set.seed(1); sample(...)`) draw what R draws.
- **Rendering.** rtables indentation follows `make_row_df()`: a visible label indents by one, content rows indent the children by one more, and each node's `indent_mod` applies. Top-left split labels are indented by nesting level. tern's formats are used, including `format_count_fraction_fixed_dp` and `x.xxxx | (<0.0001)`. Output is text (as rtables prints it) and HTML. Listings blank repeated keys. Graphs are matplotlib SVG in Zeal's palette.
- **On the canvas.** `zeal/graph.py` now runs every non-Zeal node with the interpreter, node by node. Each node gets a status (kind data/table/listing/plot/layout/value, rows, cols, schema) and is cached like Zeal's blocks. The host returns the result pane's HTML (`zeal-output`) and the selected block's preview. Pasted R code becomes blocks (`graph_from_code`).
- **Python.** `zeal.tlg.api` is every R function under its Python name (`z.filter(ADSL, 'SAFFL == "Y"')`, `z.count_occurrences(lyt, vars="AEDECOD", indent_mods=-1)`). Data-masking arguments are R strings, evaluated with the script's own variables in scope. `pyexport.to_python(graph)` writes one statement per block: constants as Python literals, wires as variables, functions as `z.fn(...)`, and R code nodes through `z.R(...)`.

**Validation.** There are no R results for the tern outputs: Gen 4's build had rendered only 3 of 139 because tern was not installed. So the runtime is checked three ways:

1. **Against Gen 4's JS ARD engine, on R's data.** Gen 4's own tests had checked the engine against {cards}. The app's data source in `index.html` was decoded, the 4 ARD templates were run in Python from their R code, and the engine was run in node. Every statistic agrees (1e-9) and every formatted value is identical (round5): 951 statistics.
2. **Against independent computations (pandas, scipy, statsmodels) on Zeal's data.**
   - DMT01: N, mean (SD), n (%).
   - AET02: root and SOC counts, sort order, rtables indentation.
   - TTET01: KM median, Cox HR, log-rank p.
   - CMHT01: CMH p vs `StratifiedTable`.
   - LGRT02: coefficients and OR vs `smf.logit`.
   - AOVT02: differences and p vs `smf.ols`.
   - RATET01: rate and rate ratio vs the Poisson GLM.
   - LBT13: shift counts.
   - MMRM: recovers a known effect on simulated data.
   - Listings: sort and key blanking.
3. **Export equivalence.** For all 172 templates, the exported Python gives exactly the interpreter's result.

**Differences from R to know about.** These are documented in the code; none of them changes a count or a proportion.

| Where | Zeal | R |
|---|---|---|
| `summarize_coxreg` ties | Efron (statsmodels) | `control_coxreg()`'s default is exact |
| rbmi jackknife | leave-one-out with the covariance held at the full-data REML estimate (β re-estimated by GLS, re-imputed, ANCOVA refitted) | refits the MMRM each time. rbmi's `ancova` with 3 arms is named `trt_<arm>_<visit>` |
| String sort | case-insensitive, then lower before upper | the locale's collation (matches Gen 4's data; R's C locale would differ) |
| NaN vs NA | not distinguished | distinguished |
| gtsummary default digits | percentages as `style_percent` (0 dp ≥ 10 %, 1 dp below); integers without decimals; others 1 dp | `label_style_sigfig` may differ |
| PK tables (`analyze_vars_in_cols`) | 3 significant digits | tern's "auto" formats |
| rtables `label_pos = "topleft"` | indented by nesting | Gen 4's templates already write some labels with leading spaces, so those appear indented twice, as they would in rtables |
| tern `summarize_num_patients` at the root | its children are indented by one (`make_row_df()`'s rule) | R gives the same |
| Graphs | drawn by matplotlib: the same content, in Zeal's style | not pixel-identical to ggplot2 |
| Not supported | `while` / `repeat`, file and system functions, `eval(parse())` (refused by design); a few gtsummary cosmetics (footnotes, alignment) are accepted and ignored | — |

### B.3 The study's data

`zeal/tlg/data.py` builds every dataset the templates read, for Zeal's ADSL subjects:

- ADSL and ADAE come from the ADaM pipelines on the SDTM fixtures. ADSL gains TRT02P/TRT02A; ADAE gains the TMP_ query flags and the subject's disposition and death variables.
- **ADTTE, ADRS, ADLB, ADVS, ADEG, ADQS, ADCM, ADEX and ADAETTE** are synthetic, in the shape of random.cdisc.data: the same PARAMCDs, visits, BDS flags, grades, worst-grade flags (overall and by visit), and Gen 4's contract columns.
- The example datasets are **ADPC, ADPP, ADAB, ADMH and ADHY** (`tlg_example_data()`).
- One seed (PCG64) makes the data reproducible.
- There is a designed treatment effect (A and C better than placebo) and dropouts in ADQS for the MMRM and rbmi.
- The study is built in about 3 s and cached.

Its properties are tested in the spirit of Gen 4's `test-preprocess.R`: the contract columns, one row per subject, AGEGR1, labels, subjects, ADQS visits, CHG, worst flags, CMSEQ, the ADAE flags, and determinism.

**A study's own files** are read by `zeal/tlg/io.py` and loaded through the Data dialog, with `/api/data/files`, `/api/data/path` and `/api/data/reset` behind it. The synthetic ADaMs of the same name are replaced; the SDTM stay for the ADaM pipelines. The cache is keyed by the data's signature, so everything re-runs. `z.datasets(..., source=path)` gives scripts the same files.

### B.4 Code outputs

- **The code deck** (`zeal/codegen/deck.py`): R v1 (tern), R v2.0 ({cards} + {gtsummary}) and SAS, as Gen 4 writes them (byte-identical for the 139 templates), plus **Python**. The card appears in Gen 4's deck UI when the app runs Python (patched).
- **Canvas status.** `code` is now the **R** (the canvas's own card, as in Gen 4), `code_python` is the Python ("Show Python") and `code_sas` is the SAS.
- **Zeal's ADaM blocks in R and SAS** (`zeal/codegen/adam_code.py`). The R uses dplyr/tidyr plus three helpers (ISO 8601 with time imputation and flags, partial dates, study day without day 0). The SAS uses `INPUT()` informats, `PROC SORT`/`TRANSPOSE`/`SQL`, and `INTNX` for month ends. Both follow each block's Python rules: valid doses, last DS record by DSSEQ, treatment-emergence window, first occurrences, half-away rounding of BMI, and the spec's variable order, labels and key check.
- **Mixed graphs** (ADaM blocks, then R blocks) give the ADaM code followed by Gen 4's code of the R blocks, with each ADaM result standing in as a dataset.

### B.5 Lines

- **Canvas** (patch to `zeal_editor.js`/`.css`):
  - The role is computed from the formal the wire feeds:
    - `alt_counts_df`/`denominator` → N;
    - `lyt` → layout;
    - `adsl` → merge;
    - EX/DS/AE/VS → reads;
    - `cards`/`fit`/`object` → model/ARD;
    - otherwise from the source's kind (data → rows; table/listing/plot → output).
  - Each role has its own stroke and dash, an arrowhead marker, a role-coloured label and a `<title>` explaining it.
  - The "uses" (implicit) wires are labelled when selected.
  - The legend is a collapsible "Lines" card on the stage.
- **Board** (`zeal_board.js`/`.css`): an SVG overlay drawn from the cards' positions and redrawn on resize.
  - Solid teal arrows follow a lane, labelled when the row count changes.
  - Dotted lines run from each source domain to the chip of the block that reads it.
  - A dash-dot violet line shows ADSL brought into ADAE.
  - The legend sits in the first lane's header.

### B.6 The offline page in Python (`zeal/offline.py`)

This is a port of `R/html_app.R` for the canvas:

- `Gen 4_html_column()`/`_source()`, with the column contract (`COLUMNS`, `EXTRA_COLUMNS`) checked against the engine's `prepare()`.
- The canvas data (`Gen 4_html_canvas()`): every template run by Zeal, with its statuses, schemas, result HTML and 4-card deck.
- Packing and `read_data()`.
- The page's template: strict CSP, fonts embedded, deflate streams.

The teal frame (modules menu, Learn ARD, Visualizations, the teal-module stand-ins) is not ported; it was R/bslib UI. The page is Zeal's header and canvas.

### B.7 R removed; the R test suite in Python

- **Removed** (100 files): `R/` (36), `tests/testthat` (22), `man/` (20), `vignettes/` (3), `inst/templates/` (2), `app.R`, `DESCRIPTION`, `NAMESPACE`, `renv.lock`, `Gen 4.Rproj`, `.Rbuildignore`.
- **Kept:**
  - `inst/www` and `inst/offline` (the JS/CSS the canvas uses; Zeal's changes are in `upstream/Gen 4-canvas-fixes.patch`, 731 lines);
  - `inst/extdata` (data);
  - R's outputs: `index.html`, used as the golden reference, and the pkgdown `docs/` and `reference/`.
- **Contracts** that were read from R sources are now held by Zeal in `zeal/library/contracts.json`, extracted before removal: `adam_contract()`, `adam_app_defaults()`, `Gen 4_html_columns()` and the AGEGR1 rule. `tools/extract_Gen 4.py` and `tools/r_tests_inventory.py` were the one-off extractors; they need the removed files and are kept for the record.
- **R tests:** see §1 and `tests/R_PORT.md`. The 51 retired tests are:
  - 31 Shiny/teal/bslib;
  - 6 random.cdisc.data generators;
  - 6 teal_data;
  - 5 on Gen 4's six teaching studies;
  - 3 R app caches.

### B.8 Tests

| Suite | Tests | Covers |
|---|---|---|
| test_rgraph | 281 | code → graph → code identical to R for the 139 templates |
| test_tlg_templates | 190 | 139 + 33 templates run; 11 independent numerical checks (incl. MMRM Satterthwaite df); template graphs block by block with valid statuses; adaptations documented |
| test_tlg_python | 173 | the Python export of 172 templates gives exactly the interpreter's result |
| test_codegen | 142 | the 417 deck cards byte-identical to R; the empty and native decks |
| test_rlang | 58 | R parsing and deparsing as R does |
| rounds 1–2 suites | 267 | ADSL, ADAE, fixtures, QC, contracts, schema, units, theme, templates, host |
| test_host | 12 | + TLG templates on the canvas, pasted R code, the Data endpoints, the deck with Python |
| test_tlg_runtime | 10 | vectors, R's RNG, the language, data masks, verbs, what is refused, pandas round trip |
| test_dictionaries | 10 | Gen 4's ae/cm dictionary tests, ported |
| test_adam_code | 8 | R and SAS of every ADaM block; R parses; the ADaM deck; mixed graphs |
| test_offline | 6 | encoding identical to R's; the engine's columns; a page built and read back |
| test_study_data | 6 | the study's datasets (Gen 4's preprocess properties) |
| test_engine_crosscheck | 4 | Python {cards} = Gen 4's JS engine on R's data (951 statistics) |
| test_tlg_io | 3 | every file format, labels, checks, templates on files |
| test_speed | 3 | budgets: templates, cache, data |
| test_r_port | 1 | every one of the 230 R tests mapped |
| Playwright | 44 | + a TLG template on the canvas (table, graph), lines and legend, the Data dialog, the board's lines, the offline page from `file://` |
| **Total** | **1,209** | `npm test`, about 6 min |

### B.9 Findings

1. **Gen 4's own page showed 3 of 139 TLG results.** tern, rtables and gtsummary were not installed where it was built. Zeal now shows all 139 (and the 33 cardinal ones) with no R at all.
2. **Three cardinal templates fail on a study's real ADaM, in R as in Python**, because they assume pharmaverseadam's data:
   - FDA Table 3: `if (!any(TRT01A == "Screen Failure"))` is NA when a randomised subject was never treated.
   - FDA Tables 50 and 51: joining ADSL's `AGEGR1` into an ADAE that already carries it gives `AGEGR1.x`/`.y`.

   Zeal runs adapted code (`zeal_code`, with `zeal_notes` saying why) and keeps Gen 4's `original_code` intact.
3. **63 of the 139 templates failed in Gen 4's build for want of data.** Its app data was a trimmed view (ADSL had 29 columns). The failures were:
   - columns it did not have (e.g. `ONTRTFL` in 11 templates);
   - datasets it did not load (ADCM in 7, ADEX in 6, ADAETTE in 4);
   - example datasets that need random.cdisc.data (ADPP, ADPC, ADAB, ADHY: 35).

   Zeal's study data has all of them, so every template runs.
4. **Some templates' defaults matter.**
   - `summarize_num_patients` at the root pushes the following analyses one level in (rtables' rule); Gen 4's AET02 offsets it with `indent_mod = -1`.
   - `prune_table()` removes groups that hold only content rows (hence Gen 4's note on AET03/AET04).
   - `df_explicit_na()` makes `""` into `<Missing>` (SAS-style blanks). `analyze_vars()` drops `<Missing>` from its counts; `count_occurrences()` does not.
5. **The same number can print differently in two packages, and Zeal keeps both.** 89 of 400 is "89 (22.2%)" in DST01 (tern/rtables: `sprintf`, which rounds half to even on the binary value) and "89 (22.3%)" in FDA Table 5 ({cards}: `round5`, which rounds half away from zero). This matters when a tern table and an ARD are compared.
6. **R's RNG can be reproduced exactly in Python** (set.seed/sample/runif). The simulated columns of LBT05 and of FDA Tables 3, 11, 13, 17, 29, 33, 34, 43, 44 and 45 are R's draws.
7. **A code deck needs R code for ADaM pipelines.** Before this round, the canvas's "R" card showed Python for Zeal graphs. It now shows R, and SAS is available for double programming.

### B.10 Known gaps and next steps

1. **Kenward–Roger** (mmrm's other option) is not implemented; Satterthwaite is.
2. **gtsummary and rtables cosmetics.** Footnotes, column alignment, `modify_missing_symbol`, and paging (`paginate_table`) are accepted but not rendered. RTF/DOCX export (rtables `export_as_rtf`) would be next for submissions.
3. **Offline edits.** The offline page writes R for edited TLG graphs (Gen 4's JS writer). For edited ADaM graphs it writes Python, and the R/SAS translation of ADaM blocks lives only in Python.
4. **The board edits Zeal's ADaM blocks; TLGs are edited on the free canvas.** A "TLG lane" on the board (a region per table stage: population, layout, build, post-process) would be next.
5. **Studies.** Gen 4's six teaching studies (R/studies.R reshaping random.cdisc.data) were retired, not ported. `studies.json` keeps their metadata.
6. **Host scope** is unchanged: local, single user, no authentication. Uploads are held in memory, up to 256 MB per request.

### B.11 How to run

```sh
cd zeal
npm install                                   # @playwright/test, @axe-core/playwright
pip install --user pandas numpy scipy statsmodels matplotlib pyarrow pyreadstat openpyxl jsonschema pytest
python3 -m zeal serve                         # http://127.0.0.1:8765/  board · /canvas (Data: your ADaM files)
python3 -m zeal tlg AET02                     # a TLG template, run by Zeal; --python: its Python
python3 -m zeal offline zeal.html             # every template in one HTML file (48 s, 1.4 MB)
npm test                                      # build + pytest (1,165) + Playwright (44)
git apply zeal/upstream/Gen 4-canvas-fixes.patch   # Gen 4's JS changes, on another checkout
```

### B.12 Files added or changed in this round

```
zeal/r/                      R parser (+ :=), deparser, graphs (first part of the round)
zeal/codegen/                deck (R v1, R v2.0, SAS, Python), ard, sas, adam_code (ADaM blocks in R and SAS)
zeal/tlg/                    vec, frame, interp, rfun, rng, rtables, formats, listings, plots, stats, mmrm,
                             data, io, dictionaries, run, api, pyexport, library; lib/ (base, dplyr, rtables_fns,
                             tern, tern_eff, mmrm_fns, cards, gtsummary, ggplot, zealdata)
zeal/offline.py              the offline page (R/html_app.R in Python)
zeal/library/                registry, 139 templates, cardinal (+ zeal_code), studies, contracts.json
zeal/{graph,host,templates,Gen 4,__main__}.py    every block runs; R/SAS/Python codes; TLG templates,
                             Data endpoints, outputs, deck, pasted code; contracts from JSON
www/                         zeal_shell (Data dialog), zeal_shiny (outputs, re-run on new data), zeal_board
                             (lines, R and SAS tabs), zeal_canvas.css (tables, listings, graphs)
tests/                       14 new test files, R_PORT.md, golden/r_tests.json; js: zeal_offline, host, board
tools/                       extract_Gen 4.py, r_tests_inventory.py (one-off extractors)
Gen 4/                    R sources removed (R_REMOVED.md); inst/www/Gen 4_canvas.{js,css} (line roles,
                             legend, Python card)
upstream/                    Gen 4-canvas-fixes.patch regenerated (all JS/CSS changes)
```

## Appendix C. Round 2

### R2.1. Summary

| Asked | Done | Evidence |
|---|---|---|
| ADAE pipeline | 9 new blocks, 68-variable spec (ADaM OCCDS), fixtures extended. **ADAE 1,024 records × 68 variables** | QC **PASS** on 69,632 values (independent program). 13 hand-derived golden records. Gen 4's JS engine agrees with the ADaM occurrence flags on **every** AET02 count. |
| Python host to replace Shiny | `python -m zeal serve`: stdlib HTTP, the board and Gen 4's canvas, a JSON API, and a Shiny stand-in over HTTP. A per-block cache: a study run takes 0.66 s, an unchanged rerun 0.08 s, one edit 0.51 s | 9 host tests (pages, API, cache, limits, path traversal, nothing evaluated, clients that leave), plus 2 end-to-end tests of the canvas on the host |
| Upstream the five canvas fixes | Applied in `Gen 4/` (6 files, +355 / −18). The patch is in `upstream/` and applies cleanly to the original | 7 tests. Gen 4's behaviour without the new settings is pinned by a test. All 91 string assertions of Gen 4's R tests give the same result before and after |
| Canvas and inspector easier to understand: regions left to right, structure, snapping by task type | **Pipeline board**: 8 regions (Sources → Output) as columns, one lane per dataset. Blocks snap into their own region, and their order is imposed by what each needs. Data inputs are wired automatically. The inspector is in plain language | 15 board tests, including drag-and-snap, refused lanes, the order the structure imposes, and keyboard moves. **No serious or critical axe violations** (WCAG 2 A/AA, light and dark) |
| Canvas templates as well as block templates | 6 canvas templates (study, ADSL, ADSL with age groups at 65, ADAE, two empty boards) in a gallery with a mini-map. Block templates are the palette, grouped by region | Every template runs (the empty ones list what's missing). Gallery test |
| Zeal palette (#91E0B7 + #9B3A43, #39909B, #84579B), font, logo, icons | OKLCH scales from the four seeds (the exact hexes kept), semantic light and dark tokens, and a region colour ramp from teal to mint. Lexend + IBM Plex Mono (bundled, OFL). An SVG logo. A 55-icon set | **76 WCAG contrast checks pass**. The generated CSS is tested to be current |

**Tests: 306 pass** (267 pytest + 39 Playwright) in about 2 minutes with `npm test`. The browser specs were repeated 3× (47 of 48 passed; the one failure was a timing race in the accessibility test, fixed and then 5/5).

### R2.2. ADAE

**Blocks** (stage → block → derives):

- **start**: ADAE from AE. Carries 24 AE variables: terms, MedDRA hierarchy, seriousness criteria, dates as collected.
- **merge**:
  - Subject data from ADSL: 24 ADSL variables, `derives = {arg: "vars"}`.
  - Treatment of the record: `TRTP`, `TRTA`.
- **timing**: Event dates: `ASTDT`/`ASTDTF`, `AENDT`/`AENDTF`, `ASTDY`, `AENDY`, `ADURN`, `ADURU`.
- **flags**:
  - Treatment-emergent: `TRTEMFL`, with a window argument (default 30 days).
  - Analysis flag: `ANL01FL`.
  - First occurrences: `AOCCFL`, `AOCCSFL`, `AOCCPFL`.
- **events**:
  - Standardised query (×2): `SMQ01NAM`/`SC`, `SMQ02NAM`/`SC`, via `derives = {arg: "prefix", suffixes: ["NAM","SC"]}`.
  - Customised query: `CQ01NAM`.
- **finish**: Finish the dataset, now generic: it checks any dataset against `specs/<dataset>.json`.

The rules follow admiral conventions:

- A partial start date is imputed to the 1st of the month or year, **but to the first dose if that falls in the same month or year and later**.
- A partial end date is imputed to the last day.
- Study days have no day 0.
- TEAE: `TRTSDT ≤ ASTDT ≤ TRTEDT + window`, compared as dates.

**Fixtures.** AE gained `AESOC`, the MedDRA-like hierarchy (`AELLT`/`AEHLT`/`AEHLGT`) and the seriousness criteria (`AESCONG` … `AESMIE`), all derived deterministically.

- Pre-treatment and late AEs come from a **separate random stream**, so ADSL's data (and its hand-checked values) didn't move.
- Golden AE records test these edge cases:
  - the day before the first dose;
  - the first dose day;
  - TRTEDT + 30 (included) and TRTEDT + 31 (not);
  - a `YYYY-MM` start in the first-dose month (imputed to TRTSDT);
  - a partial end date;
  - a missing end date;
  - the same preferred term twice;
  - the same body system.

**Crosscheck against Gen 4's ADAE consumers.** These are read from Gen 4's files, extending the ADSL round:

- `adam_contract()$ADAE` (14 columns): all present.
- The engine's `prepare()` (10) and the offline page (11): all present.
- The 30 ADAE columns the 139 templates read: all present except **`TRT02A`**, the second period of a crossover, which this single-period study doesn't have.
- The app's 47-column ADAE: all present except its `TMP_*` preprocessing helpers.

**Through Gen 4's JS engine.** With ADAE encoded in the offline page's format:

- AET01 (safety summary): every patient count, N and AE count equals a plain-JS count from the ADAE rows.
- AET02 (by body system and term): the engine's patients per body system and per term equal the number of `AOCCSFL` and `AOCCPFL` flags. The engine's "counted once" logic and the ADaM occurrence flags agree.

**Bugs found and fixed along the way:**

- **Module/variable clash.** The generated Python said `adae = adae.merge_adsl(adae, …)`: a variable shadowing its module, which fails on the second line. Generated code now calls every block through `adam.<name>`, the canvas's own `fn` name (ADAE blocks are reachable lazily via PEP 562), and `adam` is reserved as a variable.
- **Lost argument.** The graph builder's `call(fn, …, name=…)` swallowed the SMQ block's own `name` argument, so SMQ02 silently carried SMQ01's name. The builder's own keywords are now `var` / `note`.
- **Wrong row check.** The runtime's "one row per subject" check ran for every row-preserving block, which fails for ADAE (many rows per subject). It now applies only to `rows: "subject"`. "Starting" blocks are now recognised by reading their piped input as a source, replacing a hard-coded exception.

### R2.3. The five canvas fixes, in Gen 4

| # | Fix | Where |
|---|---|---|
| 1 | **Icons from the registry.** The registry may carry `icons`. A category, block or template names its `icon`. Before, an unknown category drew an empty icon | `zeal_editor.js`: `glyph()`, `catGlyph()`, `nodeGlyph()` |
| 2 | **The code's language.** `cfg.code = {lang, button, placeholder}`, e.g. "Show Python"; the toolbar tips follow | `zeal_editor.js` |
| 3 | **An argument's own placeholder** instead of "R code". This also benefits Gen 4 (its ARD blocks declare placeholders that were ignored) | `zeal_editor.js` |
| 4 | **Python code of Zeal graphs** in the offline page: `compile(g, packages, {registry})` writes Python for graphs of `zeal.runtime: "python"` blocks. It includes an R-literal reader (never evaluates) and Python's float `repr` | `zeal_standin.js`: `compilePython()`, `readR()` |
| 5 | **`globalThis`** in the UMD wrappers, so `require()` works under ES-module loaders | engine, offline, highlight, pages |

**Verification:**

- **Fix 4 parity.** The JS writer gives **byte-identical** output to `zeal.graph.to_python()` on 14 graphs covering every branch: skipped blocks, R-only blocks, R-code arguments, unwired sockets, branches, mid-stack references (snapshot variables), positional arguments, named vectors, quotes, backslashes, tabs, newlines, non-ASCII, and floats (`65.0`, `1e+21`, `1e-05`, `-0.0`, `2.5e+16`). The 139 Gen 4 templates still compile to R's exact code. The JS literal reader accepts exactly the same 2,053 of 2,809 template arguments as Python's.
- **Unchanged without opt-in.** Without the new settings Gen 4 is unchanged ("Show R code", R placeholders, its own icons); a test pins this.
- **Gen 4's R tests** couldn't run (no R). Instead, every string they assert on in `zeal_editor.js` (91 assertions) was evaluated before and after the patch: no outcome changed, and no `http(s)://` or `eval(` was introduced.
- **The patch** applies cleanly to a fresh clone of the original and reproduces the patched tree.
- **NEWS.md** has an entry, "Gen 4 0.7.1 (development)".

**Near-miss.** The first version of fix 2 put `this.codeText` inside `PART_TIPS`, a module-level object literal where `this` is undefined in strict mode, which would have crashed the canvas on load. It was caught by reading the surrounding code before running anything. The label is now substituted when a tip opens. A second ordering bug, a new line placed before the existing `if (!tip) return;` guard, was fixed the same way.

**Not done (needs R).** The built `index.html` still embeds the pre-fix scripts; rebuild it with `Gen 4_html()`. Gen 4's testthat suite should be run before merging upstream.

### R2.4. The host (`zeal/host.py`)

Standard library only (`http.server`, threaded).

- `GET /` serves the pipeline board; `GET /canvas` serves Gen 4's canvas with the Zeal look.
- `GET /api/config` returns the merged registry (Gen 4's 68 blocks + Zeal's 20), the icons, the stages, the canvas templates and the study.
- `POST /api/run` returns the canvas status, plus, per block, what it adds (filled / missing counts, values or range), where each needed column comes from, and table previews.
- `POST /api/export` returns CSV.
- `POST /shiny/input` is the Shiny stand-in. The canvas's `Shiny.setInputValue()` becomes this POST (`www/zeal_shiny.js`), and the answers are the messages Shiny would send (`zeal-data`, `-graph`, `-status`, and `zeal-code` for "Show Python").
- **The canvas skeleton** that R rendered (`ui_Gen 4_canvas_app()`) is now rendered by Python (`host.skeleton()`).

**Cache.** A block's key is its content plus the keys of everything it depends on, as in `Gen 4_run()`; the store is an LRU of 400 blocks shared across pages. For the study (28 blocks): first run 0.66 s, unchanged 0.08 s, one ADAE edit 0.51 s (21 of 28 cached). The cache and a full run give identical frames (tested).

**Limits:**

- It listens on 127.0.0.1 by default.
- Bodies are JSON, capped at 4 MB (refused from the header with 413).
- Static files are served only from the two folders; raw `../` and `%2e%2e` requests are tested.
- **Nothing a page sends is evaluated.** Arguments are read as R literals, only registered blocks run, and an unknown `fn` such as `os.system` is "needs R". A test sends both and checks that no file appears.

A found bug: a page reloaded during a run made the host print a `BrokenPipeError` traceback. Clients that leave are now dropped quietly (tested).

### R2.5. The pipeline board (`www/zeal_board.js`)

![The study on the board](docs/board-study.png)

**Structure.**

- **Regions** are the registry's stages, left to right: 0 Sources · 1 Start · 2 Bring in · 3 Dates · 4 Flags · 5 Events · 6 Baseline & groups · 7 Output. Each block declares its `zeal.stage` (new in the schema).
- **Lanes.** Each dataset is a lane; the study template has ADSL above ADAE, and ADAE's "Subject data from ADSL" reads the ADSL lane's output.
- **The graph stays Gen 4's v1** and is the source of truth, so the board and the free canvas open the same pipelines.

**Snapping and order.**

- A block dragged anywhere in a lane **snaps into the region of its stage**: its region glows, the others dim, and the lanes it doesn't belong to are hatched and refuse it.
- Within a region, blocks are ordered by what they need (a block needing `TRTEMFL` goes after the one deriving it; stable otherwise).
- **The pipe order is therefore the board's order and cannot be wrong.** Adding "Population flags" before any dates block shows it in error, with "TRTSDT missing"; adding "Treatment dates" (which lands in Dates, to the left) fixes it.
- **Wires are drawn by the board.** A block reading EX is wired to EX; a block reading ADSL is wired to the ADSL lane if there is one, else to the ADSL dataset. Sources appear in the lane's Sources cell, and hovering a card highlights what it reads.

![Dragging: the block's region is the target](docs/board-drag.png)

**The inspector**, in plain words:

- What it does.
- **Uses**: each source, its row count and the variables read.
- **Needs from earlier steps**: each required column and the block it comes from ("TRTSDT from Treatment dates"), or what's missing.
- **Settings**: a switch, a number, a list as tags, a country → region table, a choice. The editors write the R literals the graph carries.
- **Adds**: each variable with its label, a filled bar, and real values or ranges (e.g. `SAFFL: Y 399, N 1`). A click shows the spec's rule.
- **Result**: rows in and out, time or "unchanged", notes and errors.

![The inspector](docs/board-inspector.png)

**Also:**

- **Output drawer**: first 50 rows with labels, and a CSV export. **Python drawer**: the generated script, downloadable.
- Undo and redo; Alt+↑/↓ moves a block within its region; Delete removes it.
- The board persists across reloads. Below 1600 px the palette folds to a rail of region buttons, so the whole pipeline fits at 1440 px.

**Canvas templates.** A gallery (and a welcome screen on an empty board) with a mini-map of blocks per region. **Block templates** are the palette, grouped by region, each marked with the dataset(s) it builds.

![Canvas templates](docs/board-welcome.png)

**Layout issues found and fixed during review:**

- Columns sized by their unwrapped header text, so only three regions showed. Columns now use fixed minimums and share the width.
- The page scrolled away behind the drawer. The shell now has a fixed viewport height.
- Source chips collided with card titles.
- Titles broke mid-word (Chromium has no hyphenation dictionary here); the drag grip is now an overlay to give titles room.
- Animating the grid columns re-laid-out the whole board on every frame; the animation was removed.

**Accessibility:** axe (WCAG 2 A/AA) on the welcome screen, the board with the inspector open, and dark mode. It found three defects, all fixed:

- Dimmed palette items used `opacity`, dropping their text below AA (40 nodes).
- `role="columnheader"` without a grid was invalid ARIA.
- The empty-region hint's text had too little contrast.

### R2.6. The Zeal look

**Palette** (`zeal/theme.py` generates `www/zeal_tokens.css` / `.json`):

- **Scales.** Scales of 11 steps are built in OKLCH from the four seeds. Each seed replaces the step nearest its lightness, so the exact brand hexes are kept: mint is step 300, teal 600, violet 700, crimson 700. Neutrals take the mint's hue at low chroma.
- **Roles:**
  - Mint is the brand fill: primary buttons and lane badges, with dark ink at ≥ 7:1. It's never text in light mode (1.5:1), where the accent text is mint 800.
  - Teal is for data and sources.
  - Violet is for derived variables and notices.
  - Crimson is for errors only.
- **Regions** use a ramp from a blue-leaning teal (hue 225) to a green-leaning mint (hue 145). The closer to the output, the closer to the mint. The first ramp, teal 207 → mint 161, was indistinguishable across 8 columns, so it was widened after a swatch comparison.
- **Checks:** 76 contrast checks, all pass. They cover every text/background pair in light and dark, every category and region colour as text on its tint (the way the canvas and board use them), and the focus ring. The checker itself caught three first-draft failures: the focus ring (2.8:1) and the `layout` and `plot` categories (about 3.65:1 on their tints).

**Fonts.** **Lexend**, a variable font designed for reading ease, which suits "easier to understand", for the interface. **IBM Plex Mono** for variable names and code. Both are OFL, bundled as woff2 (`www/fonts/`, licence included), with no CDN.

**Logo.** A mint mark where the Z is a pipeline: a teal source dot, the flow, and a white output dot. The "zeal" wordmark is drawn as monoline paths, so it needs no font and follows `currentColor` in dark mode (`www/zeal_logo.svg`, `zeal_mark.svg`, the favicon).

**Icons.** 55 icons on a 16 px grid with round 1.6 strokes (`www/zeal_icons.json`), shared by the board and, through fix 1, Gen 4's canvas: categories, regions, every block, and the interface.

**The free canvas in Zeal's look.** `www/zeal_canvas.css` maps the `--tn-*` tokens Gen 4's canvas reads to Zeal's. A first mapping set `--tn-section` (a background) to the teal data colour and turned the palette teal; the section token now maps to a panel tone.

![Dark mode](docs/board-dark.png)

### R2.7. Tests

| Suite | Tests | Covers |
|---|---|---|
| test_rlit | 47 | the R-literal subset and its rejects |
| test_fixtures | 44 | reproducibility, SDTMIG conformance, cross-domain consistency, golden cases |
| test_contract | 32 | registry ↔ spec ↔ signatures for ADSL and ADAE; stages never go backwards |
| test_units | 27 | dates, imputations, study day, rounding, groups |
| test_adae | 25 | 13 golden records, QC, mutations, Gen 4's ADAE contracts |
| test_schema | 19 | the schemas accept Gen 4's artifacts and reject bad ones |
| test_graph | 17 | runtime states, contracts, codegen equivalence, porting inventory |
| test_adsl_golden | 14 | hand-derived ADSL values |
| test_qc | 10 | ADSL QC and mutations |
| test_host | 9 | pages, API, cache, Shiny stand-in, limits, nothing evaluated, clients that leave |
| test_gen4_contract | 9 | Gen 4's ADSL contracts |
| test_templates | 8 | every canvas template |
| test_theme | 6 | brand hexes, 76 contrast checks, generated CSS current |
| board.spec | 15 | the board end to end on the host, including axe |
| canvas.spec | 9 | Gen 4's canvas with Zeal: fixes 1–3, unchanged defaults, literal round trip, edits through Python |
| engine.spec | 7 | the JS engine on Zeal's ADSL and ADAE (DMT01, DST01, AET01, AET02); baseline vs R |
| offline.spec | 6 | fix 4 parity (14 graphs), fix 5, the 139 templates, literal-reader parity |
| host.spec | 2 | the free canvas on the host |
| **Total** | **306** | `npm test`, about 2 min |

### R2.8. Known gaps and next steps

1. **Run Gen 4's R tests and rebuild `index.html`** where R is available, before merging the fixes upstream.
2. **The free canvas lists Gen 4's R blocks** (Filter rows, …). Running them in Zeal shows "needs R". Next is an R-condition → pandas translator for `filter` (the canvas's own condition grammar) and literal-only `mutate`/`select`/`arrange`.
3. **The board edits Zeal blocks only.** A graph with other blocks shows them as "not on the board" and they must be edited on the free canvas. The board and canvas share the graph and can hand it over via the host.
4. **Two R-literal readers** exist in JS (`zeal_standin.js` `readR`, and a smaller one in `zeal_board.js`). They should share a module; graph v2 with typed JSON values would remove both (round-1 recommendation).
5. **One treatment period.** `TRT02A` is absent (crossover studies), and ADAE has no dose at onset and no ATOXGR derivation yet.
6. **Hyphenation.** Titles are sized to avoid mid-word breaks, and `hyphens: auto` applies where the browser has a dictionary.
7. **Host scope.** It's single-process and single-study, with no authentication. It's meant for local use (127.0.0.1); a shared deployment needs auth, TLS and per-user storage.
8. **Next datasets.** ADLB, ADVS and ADTTE follow the same pattern (a spec, blocks by stage, a canvas template, QC, the engine's KM for ADTTE).

### R2.9. How to run

```sh
cd zeal
npm install                              # @playwright/test, @axe-core/playwright
python3 -m venv .venv --system-site-packages && .venv/bin/pip install -e '.[test]'
python3 -m zeal serve                    # http://127.0.0.1:8765/ board · /canvas
npm test                                 # build + pytest + Playwright (the host is started by the config)
python3 -m zeal qc                       # ADSL and ADAE compares
python3 -m zeal theme                    # regenerate the tokens (fails if a contrast check fails)
git apply zeal/upstream/Gen 4-canvas-fixes.patch   # on another Gen 4 checkout
```

### R2.10. Files added or changed in this round

```
zeal/adae.py, specs/adae.json          ADAE blocks and spec
zeal/templates.py                      canvas templates
zeal/host.py, inspect.py               the host; what blocks add and need
zeal/theme.py                          palette, tokens, contrast checks
zeal/codegen_cases.py                  graphs the two Python writers must agree on
zeal/{graph,registry,adam,pipelines,qc,fixtures,Gen 4,__main__}.py   extended
www/zeal_board.{js,css}, zeal_shell.{js,css}, zeal_shiny.js, zeal_canvas.css
www/zeal_tokens.{css,json}, zeal_icons.json, zeal_logo.svg, zeal_mark.svg, fonts/
schema/zeal-block (stage, reads of ADaM, derives suffixes), zeal-registry (icons, stages)
fixtures/sdtm/                         regenerated (AE: hierarchy, criteria, out-of-window and golden AEs)
tests/test_{adae,host,theme,templates}.py, tests/js/{board,host}.spec.js; others extended
upstream/                              the Gen 4 patch and its README
Gen 4/ (applied)                    inst/www/zeal_editor.js, _engine.js, _highlight.js, _pages.js,
                                       inst/offline/zeal_standin.js, NEWS.md
```

## Appendix D. Round 1, in brief (baseline)

- **Environment.** Node 22.21, Playwright 1.56.1 with Chromium 141, Python 3.12, pandas 2.3.3. pytest was installed in round 1. **R is not installed**, so Gen 4's 230 testthat tests can't run here.
- **Names.** The brief's `blockr_canvas.js` is `inst/www/zeal_editor.js`, and `r/blocks_registry.R` is `R/blocks_registry.R`.
- **Without R**, Gen 4's JS code writer reproduces R's code for 139/139 templates, and its ARD engine equals R's ARDs (0 differences on 851 shared statistics). The built `index.html` had 80/139 templates with at least one failing block; four of them fail on ADSL columns that Zeal's ADSL now provides.
- **Wire contracts** the move off R must keep:
  - arguments travel as R source, and 73.1 % of them are plain literals;
  - `jsonlite` unboxing quirks;
  - the canvas needs an R-rendered skeleton;
  - the Shiny messages, and the status `rev` echo;
  - the status and schema format;
  - R's locale sort versus codepoint sort;
  - the UMD `this` bug (now fixed, fix 5).
- **Block schema.** Gen 4's block JSON plus a namespaced `zeal` contract (reads, requires, derives, rows, now stage), enforced at runtime. JSON Schemas accept all of Gen 4's real artifacts.
- **Fixtures, ADSL and QC.** The SDTM fixtures are seeded and byte-reproducible. The ADSL pipeline has 11 blocks and 54 variables, with QC PASS on 21,600 values and 12 golden subjects. It meets every Gen 4 ADSL contract.
- **Porting inventory.** The 139 templates use 108 distinct R functions (most used: `filter`, `df_explicit_na`, `mutate`), about a third of them from the tern/rtables layout family. The recommendation was to port the {cards} ARD path, which the JS engine already covers for four outputs, rather than the layouts.
