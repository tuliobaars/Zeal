# Zeal (Gen 5): report

Round 8 gets Zeal ready to hand in. **Every test was run**, on Python 3.12 and on Python 3.9.2, with
Playwright in two Chromium builds. **Coverage is now measured on both sides and was raised**: the
Python from 86 % to **91.6 %** of its statements, the pages' scripts from 71.3 % to **79.3 %** of their
code. The new tests found **four more bugs**, all fixed (numbers 21 to 24): two sets of R
interpreter answers unlike R's, a paste dialog that never closed, and a stale code card on the offline
page. **The Gen 4 R package is gone from the tree**, together with the
Python and JavaScript that nothing called. Every file that still has "R" in its name was checked: each is
used by the runtime or the tests, so it stays. No feature was removed. **A copy to hand in**,
`../submission/zeal/`, holds all of Zeal in **27.0 MB**, largest file 3.7 MB (the limits were 50 MB and
10 MB). A new tool makes the copy and a test checks it.

Earlier rounds are in the appendices (A: round 7, B: round 6, C: round 5, D: round 4, E: round 3,
F: round 2, G: round 1). "Gen 4" is the R/Shiny generation Zeal replaces.

## 1. Summary

| Asked | Done | Evidence |
|---|---|---|
| Run all tests; make sure there is good coverage | **All green.** `npm test` runs the build, then pytest, then Playwright. Python 3.12: **2,753 pytest** and **117 Playwright** (103 in the headless shell, 14 again in the full Chromium build). Python 3.9.2: **2,753 passed**. **Coverage, Python** (pytest-cov, `npm run coverage:py`): **91.6 %** of 22,908 statements (86 % at the start of the round). The modules that were lowest are now: `__main__` 0 → 96 %, `export` 31 → 94 %, `r/values` 53 → 97 %, `tlg/lib/base` 59 → 83 %, `tlg/formats` 70 → 94 %, `tlg/interp` 74 → 89 %, `codegen_cases` and `templates_py` 0 / 67 → 100 %. **Coverage, the pages' scripts** (`npm run coverage:js`, new: V8 coverage of every page the browser tests open, plus the scripts Node runs): **79.3 %** of `www/zeal_*.js` (71.3 % at the first measurement). The offline stand-in went from 47.5 to 79.5 %, the app's pages from 56 to 89.5 %, the tutorial from 63 to 73.5 %, the editor from 66 to 76.5 % | `build/coverage.json`, `build/js-coverage.json`; section 2 |
| Remove R defunct code and artifacts not used (keep all features) | **The Gen 4 R package** (the baseline commit's only directory: 150 files, 56,489 lines, 8 MB of R, Rd, vignettes, renv lock, its own offline page) is deleted from the working tree; it stays in git history. Nothing in Zeal read it (every test passes without it). **Dead code, Python**: 12 functions that nothing called: `studies.study_effects`, `ingest.data_sources`, `host._q`, `registry.load_json`, `mmrm._conditional_impute_slow`, `interp._sp_function` and `_sp_bang`, `formats.fmt_fraction_fixed_dp`, `fmt_xx_sig` and `fmt_auto`, `r/values.to_expr`, `r/ast.is_call`. Unused imports were removed across the package (autoflake); imports kept for their side effects stay, marked. **Dead code, JavaScript**: `zeal_board.js` `exportCsv`, `zeal_app.js` `armVar`. **Kept, on purpose**: every file with R in its name is used (section 3) | section 3; `git status` (the deletion, staged) |
| A ≤ 50 MB version of the repo with full functionality, largest file < 10 MB, inside the main one | **`/workspace/submission/zeal/`**: 473 files, **27.0 MB**, largest `demo.html` 3.7 MB, with `SUBMISSION.md` beside it (what is in it, what is left out and how each part is made again, how to run and test, the sizes, a SHA-256 of the copy). Made by **`python3 tools/make_submission.py`**, which fails over either limit. It leaves out only what the commands make again: `node_modules/` (`npm install`), `build/` (`python -m zeal build`, the tests), caches, coverage data, test results. **Checked by running it**: the copy, unpacked elsewhere, ran `npm install` then `npm test`, all green (2,753 pytest, 117 Playwright) | `tests/test_submission.py` (3 tests); section 5 |

## 2. Coverage

**How it is measured.** Python: `npm run coverage:py` (pytest-cov; `COVERAGE_CORE=sysmon` on 3.12
keeps the run at about 22 minutes, close to a plain run's 20). Subprocesses are not counted, so the command line is
now also tested in-process (`tests/test_cli.py`). JavaScript: `npm run coverage:js` runs Playwright
with `ZEAL_JS_COVERAGE=1`. `tests/js/fixtures.js` (every spec now imports its `test` from there)
collects the V8 coverage of each page; `NODE_V8_COVERAGE` collects the scripts the tests load in Node
(the ARD engine, the code writer). `tools/js_coverage.js` adds them up per file: the share of each
file's non-blank characters that ran.

| Python module (lowest at the start) | Start | Now |
|---|---|---|
| `__main__.py` (the command line) | 0 % | 95.8 % |
| `codegen_cases.py` | 0 % | 100 % |
| `export.py` (every export format) | 30.5 % | 94.1 % |
| `r/values.py` (a canvas's constants, as R evaluates them) | 52.7 % | 97.3 % |
| `tlg/lib/base.py` (base R for pasted code) | 58.6 % | 82.7 % |
| `tlg/templates_py.py` | 66.7 % | 100 % |
| `tlg/formats.py` | 69.6 % | 93.9 % |
| `tlg/lib/dplyr.py` | 71.7 % | 82.8 % |
| `tlg/interp.py` (the R language) | 74.0 % | 89.4 % |
| `demo.py` | 75.3 % | 97.8 % |
| `host.py`, `offline.py` | 88.6 %, 88.8 % | 92.4 %, 95.3 % |
| **All of `zeal/`** | **85.9 %** | **91.6 %** |

The ADaM and QC modules were already high and still are: `adam.py` 94 %, `adae.py` 93 %, `adlb.py` 95 %,
`qc.py` 96 %. Lowest now: `tlg/lib/rtables_fns.py` 68 % (rtables helpers the 139 templates never call)
and `tlg/stats.py` 81 % (statistical tests no template uses).

| Script (`www/`) | First measured | Now |
|---|---|---|
| `zeal_standin.js` (the offline page's canvas) | 47.5 % | 79.5 % |
| `zeal_pages.js` (Learn ARD, the Visualizations, Why ARD) | 56 % | 89.5 % |
| `zeal_tutorial.js` | 63 % | 73.5 % |
| `zeal_editor.js` (the canvas) | 66 % | 76.5 % |
| `zeal_tracker.js` | 75 % | 79.4 % |
| `zeal_tools.js`, `zeal_app.js` | 70 %, 74 % | 69.9 %, 73.7 % |
| the others (engine, board, shell, team, dashboard, catalog, highlight, host) | | 80 to 99 % |
| **All of `www/zeal_*.js`** | **71.3 %** | **79.3 %** |

What raised it:
- **Python**: `test_cli.py` (every command, in-process), `test_export.py` (every format of a table, a
  listing, a graph, data and an ARD), `test_tlg_base.py` (115 base R functions against R's answers),
  `test_tlg_dplyr.py`, `test_tlg_formats.py`, `test_tlg_interp.py` (the R language: 89 programs and
  error cases), `test_r_values.py` (88 constants).
- **Browser**: `editor.spec.js` (paste R code, the code deck, export / import, title, help, zoom, undo,
  a block's menu) and `pages.spec.js` (the six Visualizations, Learn ARD's tabs and practice, the
  tutorial's lesson card, the offline canvas changed).

## 3. R code and artifacts: removed, and kept

| What | Decision | Why |
|---|---|---|
| The Gen 4 R package (R/, inst/, man/, tests/, vignettes, renv.lock, its offline page) | **Removed** (staged deletion) | Zeal does not read it; every use was replaced in rounds 1 to 6 |
| `tests/golden/r_*.json` | Kept | What Gen 4's R build produced: the references the Python runtime is compared with (templates, schemas, the offline page's data) |
| `zeal/r_build.py`, `zeal/library/r_registry.json` | Kept | The block registry and contracts the canvas loads at run time (R-named because the blocks write R code) |
| `zeal/r/` (parser, deparser, graphs), `zeal/tlg/` (the interpreter of the templates' R) | Kept | The canvas writes and reads R; the 139 TLG templates are R code, run by Python |
| `tests/r_suite/`, `tools/r_suite_mapping.py` | Kept | Python counterparts of Gen 4's 230 R tests, and the map `test_mapping` checks |
| Python with no caller (12 functions), unused imports; 2 JS functions | **Removed** | Listed in section 1 |

## 4. Tests added, bugs found

Tests added: 361 pytest (`test_cli` 9, `test_export` 7, `test_tlg_base` 115, `test_tlg_dplyr` 5,
`test_tlg_formats` 45, `test_tlg_interp` 89, `test_r_values` 88, `test_submission` 3, and one
assertion in `test_host`) and 8 Playwright (`editor.spec.js` 4, `pages.spec.js` 4).
`tests/USE_CASES.md` has 5 new use cases and names every new test.

| # | Bug | Test |
|---|---|---|
| 21 | Zeal's R interpreter answered unlike R in ten base functions: `match(nomatch =)`, `as.vector()` of a factor, `format(nsmall =)`, `formatC(width =, flag =)`, `quantile(type =, names =)`, `Reduce(accumulate =)`, `Negate()`, `stopifnot()`'s message, `sprintf("%d", 1.5)`, `seq()` of the wrong sign; `tidyr::fill()`, `match.arg()`, `conditionMessage()` were missing | `test_tlg_base.py`, `test_tlg_dplyr.py` |
| 22 | R code pasted on the host's canvas became blocks, but its dialog never closed (the host's answer lacked `"source": "code"`) | `test_host.py::test_r_code_pasted_into_the_canvas`, `editor.spec.js` |
| 23 | On the offline page, a changed Zeal (Python) canvas kept the template's old Python in its Python card; the new Python was in the R v1 card | `pages.spec.js` the offline canvas changed |
| 24 | The interpreter, as a language: `tryCatch()` ran `finally` before the expression and never called a `warning =` or `message =` handler. `x["new"] <- v` overwrote the last element. `l$a <- NULL` kept `a`. `<<-` from the top level assigned nothing. `switch(2, …)` took the first branch. `TRUE && NA` raised an error, and `if (c(TRUE, FALSE))` used the first value. `get`, `assign`, `try`, `is.finite` and `is.infinite` were missing | `test_tlg_interp.py` |

None of these changed a TLG Catalog output: the 139 templates still match Gen 4's R results
(`test_tlg_templates.py`).

## 5. The copy to hand in

```sh
python3 tools/make_submission.py          # -> ../submission/zeal/ and ../submission/SUBMISSION.md
cd ../submission/zeal
python3 -m pip install -r requirements.txt
npm install && npx playwright install chromium
npm test
```

| | |
|---|---|
| Files | 473 |
| Total | **27.0 MB** (limit 50 MB); the repository's `zeal/` is 36 MB without `build/` and `node_modules/` (its caches), 250 MB with them |
| Largest file | `demo.html`, 3.7 MB (limit 10 MB); then `index.html` 2.0 MB, `tests/golden/r_templates.json` 1.4 MB |
| By directory | `docs/` 11.6 MB (the reports' pictures), top level 5.8 MB (`demo.html`, `index.html`, `report.md`, …), `zeal/` 3.1 MB, `tests/` 3.0 MB, `fixtures/` 2.3 MB, `www/` 1.1 MB |
| Left out | `node_modules/`, `build/`, `__pycache__/`, `.pytest_cache/`, `.coverage*`, `test-results/`, `instance/`: each made again by `npm install`, `python -m zeal build` or the tests |
| Checked | Copied to a fresh directory: `npm install`, then `npm test`: **2,753 pytest and 117 Playwright passed**, nothing else installed |

`make_submission.py` writes the copy again whenever it runs (after a change, run it again); it refuses to
write inside `zeal/` itself. No zip is made: a zip of the copy is about 17 MB, over the 10 MB
per-file limit. Zip the folder only if the place you hand it in to accepts a file that size.

## 6. How to run, environment, checks

```sh
cd zeal
python3 -m pip install -r requirements.txt
npm install && npx playwright install chromium
npm test                       # build + pytest + Playwright
npm run coverage:py            # build/coverage.json
npm run coverage:js            # build/js-coverage.json
python3 tools/make_submission.py
```

- Python 3.12.3 and **Python 3.9.2**; Node 22; Playwright 1.56.1 with Chromium 141 (headless shell and
  full build). No R.
- Start of the round: round 7's suite, 2,392 pytest and 109 Playwright, all green.
- End of the round: `npm test`: **2,753 pytest (16 min) and 117 Playwright (7 min; 103 in the headless shell,
  14 again in the full Chromium build)**, all green. That is 361 pytest and 8 browser tests more than
  round 7. **Python 3.9.2**: **2,753 passed** (18 min). The copy to hand in: the same, from a fresh
  directory. `index.html` and `demo.html` were rebuilt (version 0.8.0; the offline page with the
  stand-in's fix, and the demo team's tracker).
- Version 0.8.0.

## 7. Known gaps and next steps

- **Coverage**: the rtables helpers and statistical tests the templates never call
  (`rtables_fns.py` 68 %, `stats.py` 81 %); on the browser side, the expand, download and pin tools
  (`zeal_tools.js` 70 %) and the app's less used settings. Adding tests there is the next step; what
  is left are mostly error branches.
- **The R interpreter** refuses `while` and `repeat` (pasted code runs on the host; a loop that may not
  end is not accepted) and has no `on.exit()`. `NaN` and `NA` are one missing value, so there is no `is.nan()`.
- From round 7: Google Chrome itself is not in the test matrix (no root here), single sign-on is
  missing, presence is polled, the offline sync goes through a file, ADLB has no worst-grade flags.

---

## Appendix A. Round 7

Round 7 makes the ADaM its own checkable unit and gives the team a demo.
**`pytest tests/test_adam.py`** runs every derivation, contract and QC diff
test of ADSL, ADAE and, new this round, **ADLB** (built from a new SDTM LB
domain by ten new blocks and programmed a second time by the independent QC
program). The QC program and the pipeline now read **padded or lower-case
SDTM** the same way: the pipeline trims the values and upper-cases the
controlled terms listed in the spec; the QC program finds those variables
with a regular expression on their names. The tracker shows **who else is on
the page** and which cell they are on, and now works **on the offline page**,
synced back **card by card** (A or B). Logins were already kept in the
database: this round proves it with a test. Zeal also serves **HTTPS** on its
own now.
**`python -m zeal demo`** seeds six accounts and 20 tasks, and
**[demo.html](demo.html)** tours every feature with its pictures.
The look changes too:
- tables have subtly alternating rows;
- buttons are tinted by what they do;
- you can pick **Helvetica Neue** with **headings set by weight** (Appearance);
- the code pane's labels are shown in full.

Canvas drag and drop is tested by hand-driven gestures in two Chromium builds.
Google Chrome itself could not be installed here: no root, and no download
access.



### A.1 Summary

| Asked | Done | Evidence |
|---|---|---|
| Be able to run `pytest tests/test_adam.py` to check all derivation, contract and QC diff tests | **`tests/test_adam.py`**: 95 tests in about a minute, in five parts. 1. **SDTM in**: the LB domain against its spec; padded, lower-case SDTM. 2. **Derivations**: the golden records of ADSL, ADAE and ADLB; the rules one by one (windows, CTCAE grades, baseline, the analysis record of a visit); the blocks' arguments. 3. **Contract**: every spec variable derived by exactly the block it names; each dataset equal to its spec (names, order, types, labels, codelists, keys); the Finish block refusing what is not the spec; the canvas's Python giving the same ADLB; the R and SAS of the lab pipeline. 4. **QC diff**: production equals the independent program value by value for the three datasets (21,600 + 69,632 + 449,875 values), on the fixtures, on padded lower-case SDTM and on another seed and size; six ADLB mistakes caught by the compare. 5. **Sensible data** (below) | `pytest tests/test_adam.py`: 95 passed; `python -m zeal build` → QC PASS for ADSL, ADAE and ADLB |
| Check if we can produce sensible synthetic ADaM (ADSL, ADAE, ADLB) | **Yes, and now ADLB from SDTM too.** The fixtures gained an **LB** domain on its own random stream (the other domains are byte-identical). It has ALT, creatinine and hemoglobin: results in the original unit and in SI (creatinine mg/dL → µmol/L, hemoglobin g/dL → g/L), the lab's ranges by sex and its indicator. Samples come at screening, on day 1, at weeks 4 to 48 while on treatment, and at a follow-up; Drug X and the combination raise ALT, the combination lowers hemoglobin a little. Six golden cases are built in: a value below the limit of quantification, a never-dosed subject, an unscheduled sample, ALT at 4 × the upper limit, a day-1 sample not done, a follow-up 35 days after the last dose. **ADLB** is built by 10 new blocks (A.2), checked against its spec (61 variables) and by a QC program of its own. **Plausibility tests** cover the data from the pipelines and the TLG Catalog's analysis study (ADSL, ADAE, ADLB): clinical ranges, units, flags against dates, one baseline never after the first dose, CHG = AVAL − BASE, ANRIND against its range, under 20 % abnormal, the arms' expected signals (ALT rises on Drug X and more on the combination, not on placebo; men's hemoglobin > women's). They found the analysis study's lab, vital-sign and ECG **baselines dated day 2 for half the subjects**; fixed. Also found, kept as is because the TLG outputs are compared with R's: 36 CRP values at the generator's 0.1 floor, and IgA high in 32 % (a teal-style generator) | `test_adam.py` parts 1 and 5; `docs/demo/02-canvas-adlb-inspector.png` |
| The independent QC program reads ARMCD and SEX as written; on padded or lower-case SDTM it disagrees with the pipeline. Use a grep regular expression | Done. The QC program now reads every value through `TRIM = ^\s+\|\s+$`; variables whose **names** match a pattern of the controlled terms (`SEX`, `A?C?T?ARMCD`, `AE(DECOD\|SER\|SEV…)`, `DS(DECOD\|CAT\|SCAT)`, `LB(TESTCD\|NRIND…)`, …) are upper-cased, as a grep over the names would find them. **One correction to the premise:** the pipeline did not trim either; it compared `ARMCD != "SCRNFAIL"` as written. It now tidies every SDTM input it reads (`adam.tidy_sdtm`, driven by the spec's new `coded` lists) and says on the block what it changed. A test keeps the QC pattern and the spec's lists naming the same variables. On a padded, half lower-case copy of the fixtures, the pipeline gives **identical** ADSL / ADAE / ADLB, and QC passes for all three. The code deck's R and SAS tidy the same way (`zeal_tidy()`, `strip` / `upcase`) | `test_adam.py::test_padded_lower_case_sdtm_gives_the_qc_program_the_same_datasets`, `…_pipeline_the_same_datasets`, `test_the_qc_pattern_and_the_spec_name_the_same_coded_variables` |
| Populate 20 sample tasks across 6 users with different access levels, so the dashboard is fuller | **`python -m zeal demo`**: six accounts (Ada administrator, Lee lead, Pat, Sam and Kim programmers, Val viewer; password `zeal-demo`). The tracker gets **20 rows**: 15 tasks (5 ADaM datasets, 10 TLGs), 2 risks, 1 QC task and 2 milestones, with FL / SL across the team, QC needs, priorities, risks, due dates relative to today (two late, seven due this week), a work package and an effort column. It also gets **six weeks of history**: each task moved through its statuses by its own programmer and QC programmer, so "Done over time" climbs and every chart has data. Refused on a database already in use (`--reset` starts again) | `test_team.py::test_the_demo_team`, `test_the_demo_command`; `docs/demo/11-dashboard.png` |
| Build a demo.html showcasing all features | **[demo.html](demo.html)** (3.8 MB, one file, pictures inside). Ten feature sections cover the canvas and ADLB, the QC (with the build's numbers), the templates, the code, the TLG Catalog and Learn ARD, the team, the tracker, the dashboard, the offline page and sync, and the look; then quality and "run the demo" (commands, accounts). Each section has its pictures (19, click to enlarge) and how to try it. **`npm run demo`** retakes everything: it seeds a demo team, builds an offline page carrying its tracker, starts a host, drives two browsers (Lee and Pat on the tracker at once, a sync with a conflict) and builds the page | `test_team.py::test_the_demo_page`; `tools/demo.js`, `tools/demo_shots.js`, `zeal/demo_page.py` |
| Check that the canvas works in Chrome: drag and drop of blocks etc. | **`tests/js/dnd.spec.js`**, all with real mouse gestures (the canvas uses pointer events). It covers: a dataset dragged from the palette; blocks dropped under it to make a pipe of three; a block dropped far away making its own stack; a stack moved by its head, every member following; a block pulled out (the pipe closes up), then Undo; Shift + drag taking the block's tail; a wire drawn from an output port to a socket; a Zeal block dropped at the left of the ADLB lane snapping into its step (Events, between the analysis flag and the baseline); Enter on a palette block. Run **twice**: in Chromium's headless shell, and in the **full Chromium 141 build** (Playwright's `chromium` channel, the code base Google Chrome 141 ships). The canvas's own harness also runs in both. *Google Chrome itself is not tested*: installing it needs root and a download from dl.google.com, which this sandbox refuses (only package registries are reachable) | Playwright `dnd.spec.js` and `canvas.spec.js` in projects `chromium` and `chrome`: all green |
| Canvas › Result, Block, Code: the lower text of each language still messy; add a third line | The cards' libraries ran on one line and were cut ("cards + gtsu…", "DATA step, …"). They now wrap up to three lines under the name, and when the pane is narrow (under 560 px) the four cards go two by two, so each reads in full: "DATA step, PROC SQL, MEANS, REPORT". The coach above them said "three versions … and SAS"; it now names the four, Python included | Playwright `layout.spec.js` "the code pane" (no label cut at 1,600, 1,366 and 1,180 px; the coach) |
| A colour scheme: alternate colours for tables, subtle colour on buttons (too white), a palette per kind of component | `www/zeal_look.css`, loaded last on every page, host and offline. **Tables**: every data table gets subtle teal-tinted alternate rows, a tinted header and a hover row; the tracker and the admin tables follow. **Buttons by kind**: plain actions teal-tinted; data and files violet (Import, Export, Sync, Data, the result's exports, Add to report); templates and the team mint (Canvas templates, Templates, New, the Team button); destructive actions crimson. The main action of a place stays solid mint. Dark mode has its own inks. Zeal's tokens only (the theme test checks) | Playwright "tables in subtle alternate rows; buttons coloured by kind"; `docs/demo/*` |
| Fonts: a more elegant one (Helvetica Neue), its weights for the hierarchy (h1, h2, …), in the Appearance menu | **Appearance › Font**: Lexend (default), Helvetica Neue, or the system's font; each option is drawn in its own face. **Appearance › Headings**: Auto, Bold, or By weight. By weight means h1 Light 300, larger, tighter; h2 Regular; h3 Medium; h4 small capitals; KPIs light; labels medium. Auto uses By weight with Helvetica Neue. The choice is kept and applied before the page paints. Helvetica Neue is a licensed font: Zeal does not bundle it. It uses the system's copy (macOS and iOS have it) and falls back to Helvetica, Arial or Liberation Sans; the sandbox's pictures show that fallback | Playwright "Appearance: a font (Helvetica Neue) and headings by weight, kept across pages"; `docs/demo/15-appearance-helvetica.png` |
| "Logins are held in memory: a restart logs everyone out." Users, tracker and log saved to disk: use a small DB | **Not how Zeal works (since round 6):** sessions are rows of the same SQLite file as the users, the tracker and the activity log (`zeal.db`), stored as SHA-256 digests. A restart keeps everyone logged in; a test now proves it (a new store on the same file knows the session, the rows and the log) | `test_team.py::test_sessions_live_in_the_database_a_restart_keeps_everyone_logged_in` |
| No HTTPS or single sign-on: for a networked team, a TLS proxy | Kept the proxy advice and added **HTTPS in Zeal itself**: `python -m zeal serve --cert cert.pem --key key.pem`. It allows TLS 1.2 and up and marks the session cookie Secure. Each connection's handshake runs in its own thread with a deadline, so a client that connects and says nothing holds up nobody. Single sign-on is still not there (A.6) | `test_team.py::test_https` (a self-signed certificate, a silent client, plain HTTP refused) |
| "Two people edit the same cell within 4 s: the later edit wins; both are in the log." Indicate the multi-user state on the page | **The later edit does not win in Zeal.** A change carries the value it was read with; if the cell changed since, the change is refused and its author sees the other person's value. Until now only the written edit was logged. **Now both are**: the refused one as `tracker.conflict`, with what it tried, over whose value. **On the page**: the tracker's bar shows the avatars of the others who have it open. Their cursor is drawn on the cell they are on, in their colour with their name, and a pencil while they type. Starting to type in a cell someone else is editing warns you first. The dashboard shows who else is looking, and the header's Team menu says who is online. Presence is in memory: a page that says nothing for 15 s is gone | `test_team.py::test_a_cell_changed_meanwhile_is_a_conflict`, `test_presence_who_else_is_on_the_page`, `test_presence_over_the_api`; Playwright "several people on the tracker"; `docs/demo/09-tracker-presence.png` |
| The offline page has no tracker or users: read from the DB and sync, choosing the version to keep change by change (A or B, as small cards) | `python -m zeal offline` now **reads the tracker from the team's database**: the state directory's, a given `zeal.db`, or the host's JSON export. It carries no e-mails and no passwords. The offline page gets a **Tracker** menu, the **tracker** (cells and new rows editable; changes kept in the browser, counted in a banner) and its **dashboard**, computed from the copy plus those changes. **Sync** has two directions. **Out:** your changes download as a file; on the host, Tracker › Sync opens it as **a card per change**, A the offline value and B the host's now, each with who and when. A cell the host changed meanwhile is a **conflict** with no default; "All A", "All B" and "Write the A's" finish it. **In:** a newer copy of the host's tracker (Export › For the offline page) comes into the offline page as the same cards. Your rights apply: a programmer's file writes their own rows' cells only, the rest is refused and said | `test_team.py::test_the_offline_copy_and_its_changes_back_card_by_card`, `…_over_the_api`, `test_the_offline_page_carries_the_tracker_read_from_the_database`; Playwright (host and offline); `docs/demo/14-sync-cards.png`, `17-offline-tracker.png`, `18-offline-sync.png` |
| Revise and crosscheck the whole test suite; keep all features | `tests/USE_CASES.md`: **61 use cases** (49 in round 6), 410 references to 381 tests; bugs 16 to 20 added (A.4). Nothing removed. Tests changed only where a count changed: the gallery (16 cards: 9 + 7), the board's templates (+ ADLB), the host's datasets (+ LB) | A.6 |

### A.2 ADLB: the pipeline

`zeal/adlb.py` and `zeal/specs/adlb.json` (61 variables, BDS). The lanes read left to right:

| Step | Block | Derives |
|---|---|---|
| Start | ADLB from LB | the LB variables, tidied; numbers as numbers |
| Bring in | Subject data from ADSL · Treatment of the record · Parameter and value | SUBJID … ITTFL · TRTP, TRTA · PARAMCD, PARAM ("Creatinine (umol/L)"), PARCAT1, AVAL (SI), AVALC ("<5" stays text), AVALU, ANRLO, ANRHI |
| Dates | Result dates | ADT, ADY (no day 0) |
| Flags | Baseline record · Analysis visits · On treatment · Reference range indicator · Analysis record of a visit | ABLFL (the last value on or before the first dose; a day 1 not done leaves the one before) · AVISIT / AVISITN / AWTARGET (BASELINE, SCREENING, windows half way between target days 29, 57, 85, 169, 253, 337; an argument) · ONTRTFL (first dose to last + 30 days; an argument) · ANRIND (the lab's indicator for a value given as text) · ANL01FL (each baseline; per visit, the on-treatment value nearest the target day, the later one on a tie) |
| Events | Toxicity grade | ATOXGR (NCI CTCAE v5: ALT and creatinine increased by multiples of the ULN, anemia by hemoglobin in g/L) |
| Baseline & groups | Baseline and change | BASE, BNRIND, BTOXGR, CHG and PCHG (post-baseline only) |
| Output | Finish the dataset | the spec: names, order, types, labels, codelists, keys |

The QC program (`qc.qc_adlb`) re-derives all of it with the standard library: its own window arithmetic, its own grading, its own baseline. The R and SAS cards write the windows out (`ADY >= 44 & ADY <= 71 ~ "WEEK 8"`). The template **Laboratory data: ADSL and ADLB** (`ZEAL_ADLB`) and the flow **From SDTM to laboratory values by visit (LBT01)** put it on the canvas. The TLG Catalog's LBT01 and LBT04 run on this ADLB as they are; LBT07, LBT13 and LBT14 need teal's worst-grade flags, which this ADLB does not derive.

### A.3 The tracker with several people, offline and back

- **Presence** (`tracker.touch / present / online`, `/api/tracker/presence`): each page sends the host its cell and whether it is typing, with every sync (4 s) and when its cursor moves. Each page gets back the others on the same page. Presence lives in memory; sessions, rows and logs are in the database.
- **Conflicts**: unchanged rule (the value read, compared at write time); now in the activity log both ways.
- **The offline copy** (`tracker.offline_snapshot`, format `zeal-tracker/1`): read by `python -m zeal offline`, or exported by the host (Export › For the offline page).
- **The offline changes** (format `zeal-tracker-changes/1`: cell changes with the value they replaced, new rows): kept in `localStorage` by `www/zeal_local.js`. That file answers the tracker's and the dashboard's requests on the offline page (`zeal_shell.js` routes them there), so the tracker and the dashboard scripts are the host's, unchanged.
- **Cards** (`tracker.sync_plan`, `sync_apply`, `/api/tracker/sync`; `window.zealSync.cards`): the same component on both sides.

### A.4 The test suite, reviewed (again)

New this round:
- `tests/test_adam.py` (95 tests);
- 10 tests in `test_team.py` (restart, HTTPS, presence ×2, sync ×2, the offline page, demo ×3), and the conflict log checked in an existing one;
- `tests/js/dnd.spec.js` (5 tests × 2 builds);
- 3 tests in `layout.spec.js`: appearance, tables and buttons, the code pane;
- 2 in `team.spec.js`: presence, sync cards;
- 2 in `zeal_offline.spec.js`: the offline tracker, a newer copy.

Bugs found:

| # | Bug | Test |
|---|---|---|
| 16 | The QC program **and the pipeline** compared controlled terms as written: padded or lower-case SDTM ('scrnfail ') could make them disagree | `test_adam.py` padded tests |
| 17 | The data cache's fingerprint left out the derivations (`adam.py`, `adae.py`): a changed rule could serve yesterday's ADaM from the cache | `test_adam.py::test_a_changed_rule_is_changed_data` |
| 18 | The analysis study's lab, vital-sign and ECG baselines were on day 2, after the first dose, for half the subjects | `test_adam.py::test_the_tlg_studys_adam_makes_sense` |
| 19 | The code deck's coach counted three versions of four; the cards' libraries were cut | `layout.spec.js` the code pane |
| 20 | The dashboard linked `/tracker`: broken on the offline page | `zeal_offline.spec.js` the offline tracker |

### A.5 How to run, environment, checks

```sh
cd zeal
python3 -m pip install -r requirements.txt
python3 -m pytest tests/test_adam.py               # the ADaM: derivations, contract, QC diff (about a minute)
python3 -m zeal demo && python3 -m zeal serve      # the demo team: log in as lee / zeal-demo
python3 -m zeal offline                            # index.html, with the state directory's tracker
npm install && npx playwright install chromium && npm test
npm run demo                                       # demo.html, its pictures retaken
```

- Python 3.12.3 and **Python 3.9.2**; Node 22; Playwright 1.56.1 with Chromium 141, in the headless shell and the full build. No R.
- `index.html` (2.1 MB) was built with the demo team's tracker (`python -m zeal offline --tracker build/demo-state/zeal.db`). Run `python -m zeal offline` on your own state directory and the page carries your team's tracker instead.
- Baseline this round: round 6's suite: 2,264 pytest and 83 Playwright, green.
- Final, Python 3.12: `npm test`: **2,392 pytest (20 min) and 109 Playwright (8 min; 95 in the headless shell, 14 again in the full Chromium build)**, all green: 128 pytest and 26 browser tests more than round 6. **Python 3.9.2**: **2,392 passed** (23 min). `pytest tests/test_adam.py`: 95 passed in about a minute.

### A.6 Known gaps and next steps

- **Google Chrome** itself is not in the test matrix: the sandbox cannot install it. The full Chromium 141 build runs the canvas tests instead. On a machine with Chrome, add `channel: "chrome"` to the `chrome` project of `playwright.config.js`.
- **Single sign-on** (OIDC, LDAP) is still missing; `accounts.login()` is where it would go.
- **Presence** is polled (every 4 s, with a ping when the cursor moves), not pushed.
- The **offline sync goes through a file**: the offline page, opened from disk, cannot call the host (no cookies from a file page, by design). A page served by the host could sync directly.
- **ADLB covers three tests**, not teal's worst-grade flags (WGRLOFL / WGRHIFL), so LBT07, LBT13 and LBT14 do not run on it yet.
- **Helvetica Neue** is not bundled (licence). Where the system lacks it, the fallback is Helvetica, Arial or Liberation Sans.
- From earlier rounds: the lanes are wide; `pip install .` does not install a working Zeal (run it from its folder).

---

## Appendix B. Round 6

Round 6 gives Zeal a team. **Accounts with four roles, a login and an
administration page**; a **study tracker**, a spreadsheet the team shares
(tasks, risks, QC needs, FL / SL assignments, status, due dates and any
column a lead adds), that takes what is **pasted from Excel, Google Sheets or
LibreOffice** (or a CSV / Excel file, or its own export edited in Excel);
and a **dashboard** drawn from it. The canvas now lays **every module's
blocks out as a flow, left to right, in the columns of their category**
(Data, Prepare, Layout, Analyze, Output), ADaM steps first when a pipeline
is on it; the gallery has **fourteen canvas templates**, six of them whole
flows from SDTM to an output. The **test suite was reviewed use case by use
case** (`tests/USE_CASES.md`, checked by a test): the new tests of fail
points and screen widths found **fifteen bugs**, all fixed. Nothing was
removed.

### B.1 Summary

| Asked | Done | Evidence |
|---|---|---|
| More canvas templates | **14** (were 6): two more ADaM pipelines (*ADSL: every screened subject*, screen failures kept; *ADAE: treatment-emergent on treatment only*, window 0) and **six flows from SDTM to an output**: demographics (DMT01), disposition (DST01), the safety summary (AET01), AEs by SOC and term (AET02, featured), AET02 as an ARD ({cards}), the AE listing (AEL02). A flow is the pipeline that builds ADSL (and ADAE) from SDTM, then the TLG Catalog's blocks reading them: one canvas from the SDTM files to the table. The gallery has two sections (ADaM pipelines, From SDTM to an output) with each flow's output named on its card; the Modules menu has a class of its own for them (11 classes, 71 items); the TLG Catalog lists them under "Zeal · from SDTM to an output" | `test_templates.py`: every template runs; **each flow gives exactly its output template's result on the flow's own ADSL / ADAE**; cached templates are not shared between pages. Playwright: the gallery (8 + 6 cards), a flow on the host and offline (`docs/r6-gallery.png`, `r6-canvas-flow-sdtm-aet02.png`) |
| Opening a module: its blocks fitted into categories, left to right; "Trello mode, but less rigid" | **The flow layout** (host and offline, on by default): the canvas is divided into columns, left to right, of the categories its blocks use (**Data, Prepare, Layout, Analyze, Output**), and, when Zeal's ADaM blocks are on it, first the eight ADaM steps (Sources ... Output). Each chain of blocks is a lane (named on its left: `adsl`, `lyt`, `result`, ...); a block goes into its category's column, never left of the block before it (a `split_rows_by` after an analysis stays with it: the chain reads left to right). Lanes share a row when their columns do not overlap (first fit), so **a table's chain goes on the row of the ADaM it reads**. What is less rigid than Trello: columns exist only for what the canvas uses; a block can be dragged anywhere and stays where dropped (a new lane) or snaps into its chain; the Lanes button turns the layout off for free positions; the connectors between columns have their own line ("flow") in the legend | Playwright `flow on the canvas` (AET02: columns Data → Output in order, every block at or right of its category, chains never going left, flow connectors drawn, lanes off and on) and `flow from SDTM to an output` (the ADaM steps then the table's, the table on ADSL's row); offline: the same (`docs/r6-canvas-flow-aet02.png`, `r6-canvas-flow-sdtm-aet02.png`) |
| Multi-user, with access levels; an administration page behind a login | **Accounts and roles** (administrator, lead, programmer, viewer; section 2), **a login** (`/login`; the first account is the administrator, made from the machine Zeal runs on, or `python -m zeal admin create`), **access**: every page behind the login (default) or the team's pages only, **`/admin`**: accounts (add with a password or a temporary one shown once, edit, role, turn off, reset a password, delete), access and a session's length, the activity log (filtered by person and action). The header has a **Team** menu (who is logged in, the tracker, the dashboard, the administration, log out); the offline page has none | `test_team.py` (64 tests), `test_failpoints.py`, Playwright `team.spec.js` (12 tests: setup in the browser, the team added, access switched, each role's limits, log out) (`docs/r6-login.png`, `r6-admin.png`, `r6-admin-activity.png`, `r6-team-menu.png`) |
| A tracker of activities: spreadsheet-like, totally editable fields (tasks, risks, QC need, FL / SL assignment to users, status, anything else) | **`/tracker`**: columns Type (Task, Risk, QC, Issue, Milestone), Title, Output (a template: a link to it on the canvas), FL, SL (the team's people), QC need, Status (seven, "Done" counting as done), Priority, Risk, Due, Notes. **Every column can be renamed, retyped** (text, number, date, choice with coloured options, person, yes / no, link, output), **moved, widened, deleted (and restored); any column can be added.** Editing as in a spreadsheet: select, type over, Enter / F2, Tab, arrows, Shift for a range, Delete, Ctrl+C (for a spreadsheet), Ctrl+V, Ctrl+Z; a row's menu (history, insert, duplicate, move, delete with Undo); search, "Mine", filters by value, sorting; the study's deliverables in one click (ADSL, ADAE and every analysis of the Modules menu). **Values of the wrong type are kept and marked**, never lost. **Two people, one cell**: a cell changed by someone since you read it is not overwritten; you see theirs. The page follows the team's changes (every 4 s) | Playwright `the lead fills the tracker`, `two people, one cell`, `a programmer`, `a viewer`; `test_team.py` (types, rights, conflicts, rows, columns, history, changes since a revision) (`docs/r6-tracker.png`, `r6-tracker-dark.png`) |
| A dashboard from it | **`/dashboard`**: done (a ring), open, late, due in 7 days, waiting for QC, open risks; by status, type, QC need, priority; open items by risk and priority; done over time; **everyone's load as FL and as SL** (by status); **any column by any other** (the columns a lead added included); lists of what is late, due this week, waiting for QC, yours. Refreshed every 15 s | `test_team.py::test_the_dashboard`, Playwright `the dashboard` (`docs/r6-dashboard.png`) |
| Paste from an existing spreadsheet | **Ctrl+V on the grid**, or **Import** (paste, or a CSV / Excel file). A pasted table with a header row is **imported by its column names**, with the usual names of a tracker (*Programmer* → FL, *QC programmer* / *Validator* → SL, *Task* → Title, *Deadline* → Due, ...; a header that could be two columns goes to the one its values fit: *QC* holding people's names is the SL, holding "Code review" the QC need); the columns the tracker lacks **become new columns, their types guessed** from the values; a preview first (the mapping, the new columns). Cells without a header go over the selection; one value over a range fills it. Dates as people write them (31/05/2024, 5/31/2024, 31-May-24, Excel's day numbers), numbers with a decimal comma, yes / no in several languages' habits. **The tracker's own export, edited in Excel, comes back as updates** of the rows its `#` column names | `test_team.py` (`a pasted spreadsheet with its header`, `a header that names two columns`, `pasted cells without a header`, `an excel file in and out`, `the tracker's export edited in excel comes back as updates`), Playwright (a header pasted as text and as a spreadsheet's HTML, a CSV file through the Import panel) (`docs/r6-tracker-import.png`) |
| Revise and crosscheck the whole test suite for all use cases, breakpoints and fail points | **`tests/USE_CASES.md`**: 8 areas, 49 use cases, for each what can go wrong and the tests that keep it (350 references to 329 tests); `tests/test_use_cases.py` fails when a reference is not a test or a test file serves no use case. New: **`test_failpoints.py`** (what clients send wrong: lengths, bodies, cookies, queries, canvases, exports, data, tracker imports; each answered with the right status, the host still serving, nothing left half done), **`layout.spec.js`** (the header at 14 widths from 1,024 to 1,920 px on 9 pages, host, offline and logged in), the flow, team and offline tests above. **Fifteen bugs found** (section 4), each fixed with its test | `tests/USE_CASES.md`; section 4 |
| Keep all features, only add | Every page and feature of round 5 is where it was. Existing tests changed only where this round changed what they count: the catalog's search for "aet02" finds 5 (the two flows added), the lines' legend has 9 entries ("flow"), the gallery 14 cards, the menu 71 items | `npm test`: section 6 |

Screens (1,440 × 900, in `docs/`): the login (`r6-login.png`), the tracker
(`r6-tracker.png`, dark: `r6-tracker-dark.png`), a pasted table's import
preview (`r6-tracker-import.png`), the dashboard (`r6-dashboard.png`), the
administration (`r6-admin.png`, `r6-admin-activity.png`), the Team menu
(`r6-team-menu.png`), the flow layout (`r6-canvas-flow-aet02.png`,
`r6-canvas-flow-sdtm-aet02.png`), the gallery (`r6-gallery.png`) and the
Modules menu's flows (`r6-modules-flows.png`).

### B.2 The team

**Storage.** One SQLite file, `zeal.db`, in the state directory (`instance/`
at the project's root, or `ZEAL_STATE_DIR`; git-ignored), in WAL mode, with
the accounts, sessions, the activity log, settings and the tracker (columns,
rows, their history). `zeal/accounts.py` (accounts, roles, sessions, access),
`zeal/tracker.py` (the tracker, imports, exports, the dashboard),
`zeal/team.py` (the pages and the API), `zeal/host.py` (the gate in front of
every route); `www/zeal_team.js`, `zeal_tracker.js`, `zeal_dashboard.js`,
`zeal_team.css`.

**Roles.**

| | administrator | lead | programmer | viewer |
|---|:-:|:-:|:-:|:-:|
| read every page, the tracker, the dashboard | ✓ | ✓ | ✓ | ✓ |
| change the cells of the rows assigned to them (FL or SL) | ✓ | ✓ | ✓ | |
| change any cell; assign FL and SL | ✓ | ✓ | | |
| add, delete, move rows; import | ✓ | ✓ | | |
| add, rename, retype, delete columns | ✓ | ✓ | | |
| load other data (the Data dialog) | ✓ | ✓ | ✓ | |
| accounts, roles, access, the activity log | ✓ | | | |

**Access.** With no account the host is one person's (open, as in round 5).
The first account is the administrator: made on `/login` only from the
machine Zeal runs on (`ZEAL_ALLOW_REMOTE_SETUP=1` for a server without a
browser) or with `python -m zeal admin create`. Then: **login** (every page
and API behind a session; the default) or **open** (the analysis pages open,
the tracker, the dashboard and the administration behind a session);
`ZEAL_ACCESS` where Zeal runs wins over the setting.

**Security.** Passwords: PBKDF2-SHA256, 240,000 iterations, a salt each,
compared in constant time; at least 8 characters, not the user's name. A
temporary password (made by the administrator or the terminal) opens the
password page only, until changed. Sessions: a random token in an HttpOnly,
SameSite=Lax cookie (`ZEAL_COOKIE_SECURE=1` adds Secure behind HTTPS),
stored as its SHA-256 digest, ending at logout, at their length (12 h by
default), when the account is turned off, deleted or its role changed.
Login says the same for a wrong name and a wrong password; five failures in
15 minutes lock the name for five minutes (429). Every change needs the
header `X-Zeal: 1`, which a form or an image of another site cannot send.
The last active administrator cannot be demoted, turned off or deleted.
Redirects after login go to this host only. The activity log keeps logins,
failures, account changes, settings and the tracker's changes.

**The tracker's rules.** A change carries the value the page read; a cell
changed since is a conflict: refused, the current value sent back and shown
(a toast says by whom). Cells are checked per cell: a programmer's paste
over rows not theirs changes theirs and says how many were refused. Rows
and columns deleted are kept (restorable); every change is in the row's
history (who, when, before, after). The Excel export has a History sheet.
Limits: 20,000 cells, 5,000 rows, 60 new columns at once.

**The API** (JSON; `X-Zeal: 1` on every POST): `/api/session`, `/api/login`,
`/api/logout`, `/api/setup`, `/api/account/password`;
`/api/admin/users` (+ `/update`, `/reset`, `/delete`), `/api/admin/settings`,
`/api/admin/activity`; `/api/tracker` (+ `/changes?since=`, `/history`,
`/export?format=csv|xlsx`, `/cells`, `/rows`, `/columns`, `/import`),
`/api/dashboard`. The terminal: `python -m zeal admin list | create NAME
[--role R] [--password P] | reset NAME | role NAME ROLE | access login|open`.

### B.3 The flow layout

`www/zeal_editor.js`: with lanes on (Zeal's blocks on the canvas, or the
host's and offline page's `flow` setting; never in the Tutorial; off when
turned off), the canvas computes **columns** (Zeal's eight steps when its
blocks are there, then the analysis categories the canvas uses: Data,
Prepare, Layout, Analyze, Output, each block by its category in the
registry), **lanes** (a dataset block read by others is a source, drawn in
the first column of the lane that reads it; every chain of blocks is a lane;
Zeal's lanes first, then by position), and **rows**: each lane spans the
columns from its first block to its last; lanes whose spans do not overlap
share a row (first fit), which puts a table's chain after the pipeline that
builds its data. Within a chain a block's column never goes left of the
block before it. Columns carry their colour and name in the sticky bar on
top; lanes their name; an empty ADaM step a "+ step" place. Arrange resets
the positions to the layout; fit keeps the canvas at 45 % at least (55 %
with ADaM lanes). Lines from column to column are drawn as "flow".

### B.4 The test suite, reviewed

`tests/USE_CASES.md` lists every use case by area (the data; ADaM blocks and
QC; the graph runtime; TLGs and ARDs; the canvas and the board; the app's
pages and the offline page; the team; fail points and breakpoints), what can
go wrong with each, and the tests that keep it. Writing it showed what no
test covered: the requests a client gets wrong, screen widths, the CLI, the
administration's API, the tracker's round trip through Excel, the offline
flow. The tests written for those found:

| # | Bug | Test |
|---|---|---|
| 1 | The Team menu never opened: the header wired its menus for two button classes, not the Team button's | `team.spec.js` the Team menu |
| 2 | Typing over a tracker cell put the first key last ("enamedR"): the editor's caret was at the start | `team.spec.js` the lead fills the tracker |
| 3 | An empty cell someone filled meanwhile was overwritten: JSON drops `undefined`, so no "read" value was sent and the host saw no conflict; the conflict's value was not sent back either | `test_team.py` conflict, `team.spec.js` two people, one cell |
| 4 | The tracker could miss the team's changes: the page took its own change's revision as its own, skipping others' changes in between | `team.spec.js` two people, one cell |
| 5 | `31-May-24` was not a date (a character range `[ -,]` in the pattern) | `test_team.py::test_dates` |
| 6 | A Content-Length that is not a number killed the request's thread (no answer); a negative one made the host read until the client hung up; JSON nested past Python's recursion limit, the same | `test_failpoints.py` |
| 7 | A file that is not an Excel workbook imported into the tracker: a 500; text that is not base64: read as nothing (200, 0 rows) | `test_failpoints.py` |
| 8 | A header with a name twice left half an import (the first new column made, then an error) | `test_failpoints.py` |
| 9 | The tracker's export took any format for CSV; the Title column could be deleted | `test_failpoints.py` |
| 10 | A temporary password opened the team's API (only its pages were redirected) | `test_team.py` host |
| 11 | `python -m zeal admin` printed a traceback for a refusal | `test_team.py::test_the_admin_command_in_a_terminal` |
| 12 | At 1,560 to 1,780 px the canvas page's header overlapped (the Tutorial button and the Team menu) | `layout.spec.js` |
| 13 | The tracker's own export imported back added every row again (and columns "#", "Updated", "Updated by"); unchanged cells of rows a programmer may not change were reported as refused | `test_team.py` export edited in Excel |
| 14 | The Data dialog's drop zone and the header's menus shared a class: the drop zone was drawn as a floating menu, the Team menu's items centred | `host.spec.js` Data dialog, `team.spec.js` Team menu |
| 15 | The light / dark switch did nothing until the host's configuration had arrived: a click right after a page opened was lost (found by a full run in which the Jump bar's test failed once) | `app.spec.js` the Jump bar |

Also fixed while testing: a flaky drag in the lanes test (it dragged while
the blocks were being redrawn after a run); the dashboard's ring had no
visible track.

Line coverage of the team's modules and the host by `test_team.py`,
`test_failpoints.py`, `test_host.py` and `test_use_cases.py` (pytest only;
the browser tests add the pages' paths): `accounts.py` 98 %, `tracker.py`
95 %, `team.py` 91 %, `host.py` 82 % (what is left in the host: the Shiny
stand-in's code pane and outputs, the app pages' data (`/api/app/*`), the
synthetic source, the eviction of old data keys; covered by
`tests/r_suite/`, `test_app_pages.py` and the browser tests). Coverage of the whole suite was
not measured: under `coverage` the TLG suite runs for hours.

### B.5 Findings

- **Two pages of one team is a concurrency problem first.** The tracker's conflict rule (a cell carries the value it was read with) is what makes a shared spreadsheet safe without locks; bugs 3 and 4 were both in how the page kept that value and its revision.
- **What people paste is rarely what a program expects**: headers named after a team's habits, dates in three orders, decimal commas, the first row of data taken for a header, a column twice. Each has a rule and a test; what does not fit is kept and marked rather than refused.
- **The header is a shared resource.** Each round adds a button; the breakpoints that hide labels are now tested at 14 widths on every page, logged in or not.
- **A class name shared by two components** (`zl-drop`) had been wrong since round 5 without a failing test; only a screenshot showed it. The new assertions check the layout, not only the presence.

### B.6 How to run, environment, checks

```sh
cd zeal
python3 -m pip install -r requirements.txt         # Python 3.9 or later
python3 -m zeal serve                              # /  board · /canvas · /catalog · /app · /tracker · /dashboard · /admin
python3 -m zeal admin create ada --role admin      # or: /login in a browser on this machine
python3 -m zeal offline                            # index.html at the root (npm run offline)
npm install && npx playwright install chromium && npm test
```

- Python 3.12.3 (pandas 2.3.3, numpy 2.3.5) and **Python 3.9.2** (pandas 2.3.3, numpy 2.0.2), Node 22, Playwright 1.56.1 with Chromium. No R.
- Baseline this round: round 5's suite, 2,157 pytest and 59 Playwright, all green.
- Final, Python 3.12: `npm test`: **2,264 pytest (18 min) and 83 Playwright (7 min)**, all green (107 pytest and 24 Playwright tests more than round 5). **Python 3.9.2**: **2,264 passed** (20 min). After the last fix (bug 15, a script of the header) the browser suite and the page, theme, offline and use-case tests ran again: green.

### B.7 Known gaps and next steps

- **One tracker per host** (per state directory): a study per Zeal host. Several studies on one host need a study column (any team can add one now) or trackers by study (next).
- **The page polls** every 4 s (the dashboard every 15 s); no push. Fine for a team; a larger one would want server-sent events.
- **No single sign-on, no e-mail**: the administrator resets passwords and hands over the temporary one. LDAP / OIDC would go in `accounts.py` behind `login()`.
- **Zeal serves plain HTTP**: across machines, put it behind an HTTPS proxy and set `ZEAL_COOKIE_SECURE=1`.
- **`pip install .` installs the `zeal` package without its subpackages and the `www/` assets**: Zeal runs from its folder (`python -m zeal ...`), as the README says. A wheel with the assets is a packaging task of its own.
- From round 5, still open: the lanes are wide (an ADaM pipeline is about 2,500 px at 100 %); the offline canvas shows what the build ran and runs nothing new.

## Appendix C. Round 5

Round 5 puts back what the offline page had lost and gives every page one
shell. **The old offline app is ported**: the Modules menu, Learn ARD, Why
ARD, the Visualizations, the Data Table, the Variable Browser, twelve
exploratory modules, each TLG module's page, the report, the snapshot and
filter managers, the Jump bar, the Appearance panel, the tools over graphs
and tables, and the Tutorial. They run **on the host (`/app`) and in the
offline page**, with the same header. The offline page is now `index.html`
at the project's root. The canvas lays ADaM pipelines out **in lanes, left
to right, one column per step**, and has a **Canvas templates** gallery.
Zeal now **runs on Python 3.9**: the whole suite passes on 3.9.2, and
`pip install -r requirements.txt` is the installation.

### C.1 Summary

| Asked | Done | Evidence |
|---|---|---|
| Python 3.9 (macOS's system Python); the f-string SyntaxError in `tlg/listings.py`; no pytest | f-strings 3.9 cannot read fixed (`tlg/listings.py`, `host.py`). `requirements.txt` with ranges that install on 3.9 to today (pandas ≥1.5 <3, numpy ≥1.23 <3, ...; pyreadstat stays on 1.2 for 3.9, which has no 1.3 wheels). `pyproject.toml`: `requires-python = ">=3.9"`, the same dependencies. `tools/py39_check.py` finds what 3.9 cannot read (syntax, 3.12 f-strings, `X \| Y` outside annotations, `zip(strict=)`, ...). A pandas 2.3 + numpy 2.0 crash that only 3.9's versions hit was fixed (section 3) | **The full suite on Python 3.9.2**: 2,157 passed (sections 3 and 6). `tests/test_py39.py` runs the checker on every file and checks `requirements.txt` and `pyproject.toml` |
| The canvas for ADSL/ADaM pipelines: sections, left to right, blocks snapping into their task's column; an easier inspector | **Lanes**: with Zeal's blocks on it, the canvas is divided into eight columns (Sources, Start, Bring in, Dates, Flags, Events, Baseline & groups, Output), left to right: the nearer the output, the further right. One lane per pipeline (ADSL, ADAE), named on its left; its sources (SDTM, or ADSL for ADAE) in the first column. A block sits in its step's column; blocks of one step stack in it; a pipe joins the columns. The steps' names are a bar on top that stays readable at any zoom (a click pans to the column). Dragging a block: it follows the pointer; dropped on a lane it snaps into its step's column; dropped apart it starts a lane of its own. An empty step of a lane is a "+ Dates" place: a menu of that step's blocks for that dataset. "Lanes" in the bar turns them off (free positions) and on. The inspector says what the block does: its step, **its lane and column**, what comes before and after it, what it reads, needs, adds and does to the rows | Playwright `lanes on the free canvas`: columns in order, x increasing from Start to Output, two blocks of one step in one column, a drag to another column snapping back, the inspector's words, lanes off and on (`docs/r5-canvas-lanes.png`, `r5-canvas-inspector.png`) |
| Canvas templates, besides block templates | A **Canvas templates** gallery on the canvas (button in its bar, and the empty canvas): the six whole pipelines as cards (their datasets, blocks, a strip of blocks per step) and eight featured outputs. One click opens it in lanes. On the host and offline | Playwright `canvas templates` (`docs/r5-canvas-gallery.png`, `r5-canvas-empty.png`) |
| Palette, font, logo, icons consistent everywhere, the offline page included | Every new style uses Zeal's tokens (the ported Gen 4 styles were converted: Bootstrap variables to tokens, old hexes to the nearest token, the story's stage to Zeal's night: mint, teal, violet, crimson). The offline page embeds Lexend and IBM Plex Mono (its @font-face rules were wrong: they named the fonts after files that do not exist), Zeal's logo and a favicon. No Inter, no JetBrains, no old colour | `test_theme.py::test_every_colour_of_the_styles_is_zeals` over the new `zeal_app.css` and `zeal_shell.css`; the offline page's CSS has no font file URL (`test_html_app.py`) |
| Keep all sample studies, also in the offline page | The offline page carries the six studies as data sources by default (`--studies all`); its Data dialog lists them with the study's own data and "Your files" (CSV). The host's Data dialog is unchanged (five ways) | Playwright offline: the Data dialog, HORIZON-Lung chosen, the header says LUM-ONC-301 (`docs/r5-offline-data.png`) |
| Code pane: two-line tab labels, Python included (also offline) | Kept; checked offline too (R v1 / tern + rtables, ..., Python / pandas + zeal.tlg) | Playwright host and offline |
| The offline page's top bar was misaligned | The offline page has the host's header (zeal/shell.py): one row, one height, items that give way to icons when the window is narrower (1,720 / 1,540 / 1,380 / 1,240 px steps) | Playwright offline: every header item inside the 56 px bar; screenshots at 1,440 px |
| A Modules menu in the top bar, grouped by class, nested, each item loading the canvas with its template's blocks | **Modules** (every page): 10 classes (Demographics, Adverse Events, Labs, Vital Signs & ECG, Exposure & Medications, Efficacy, ARD · cards + gtsummary, ADaM Pipelines, Exploratory, Visualizations) on the left, the class's items beside them (63 in all): hover or arrows to move, Enter to open. A TLG item opens the canvas with the template's blocks (`/canvas?template=AET01`, offline `#/canvas?template=AET01`); a small table icon opens its **module page** (its table computed in the browser with the sidebar's filters, teal-like); exploratory items open their module pages; visualization items open that view | Playwright `the Modules menu` (AE Summary opens AET01 on the canvas and its table); offline: ADaM Pipelines opens the study in lanes (`docs/r5-header-modules.png`) |
| An easily accessible dark/light toggle | A switch in the header of every page (sun / moon, `role="switch"`), and Mode (Light, Dark, System) in the Appearance panel; kept in the browser, applied before the page paints | Playwright: the switch toggles `data-zl-theme` and `aria-checked` (`docs/r5-app-viz-dark.png`, `r5-canvas-dark.png`) |
| Alternating subtle row colours in the palette's lists | Blocks and Templates rows alternate a mint tint (a neutral one in dark mode); also the menus, the Jump bar, the data sources | Playwright: two rows have different backgrounds |
| Port the rest of the old offline app, in the offline page and on the host: module menu, Learn ARD, Why ARD, Visualizations, Tutorial, all of it; Lines and the Tutorial must work offline | Gen 4's pages script and offline app script, ported (renamed, restyled, without Bootstrap: native dialogs and Zeal's router), their markup rewritten in Python (`zeal/appframe.py`: Learn ARD from R/teaching.R, Why ARD from R/story.R). On the host: `/app` and its data (`/api/app/data`, `/api/app/learn`, `/api/app/tlg`). Offline: every page in the file, every table's ARD precomputed. Section 2 lists the pages and tools. **The Lines legend did not open, on the host either**: the canvas's pan took the click (fixed). The Tutorial is in the offline page (its lessons' code read into blocks at build time) | Playwright: every one of the 42 app pages draws without an error on the host; Learn ARD reads a tern table's ARD from the host; offline: Learn ARD, the Visualizations, the Tutorial, the Lines legend, the Data dialog. `tests/test_app_pages.py` (14 tests) |
| The offline app generated as `index.html` in the project root; no stale boilerplate in build/ | `python -m zeal offline` writes `index.html` at the root (`npm run offline`); build/ has no old offline pages (the stale ones, which still carried the old name on their canvas, were removed; the tests write `build/zeal-offline-test.html`) | `test_the_offline_page_is_index_html_at_the_root_by_default`; `index.html`: 1.8 MB, 178 templates, 7 sources, 87 ARDs, built in 2 min |
| Keep the project strictly R-free; document what is still R-shaped | No R file, no R runtime, no R package. What keeps R's syntax, and why, is in section 4 | `test_look.py::test_the_package_mit_license_no_r_no_junk` |
| Do not remove features; check visually; keep `npm test` green | Every page and feature of round 4 is where it was (board, canvas, catalog, Data dialog, exports, Tutorial); screenshots of every page (`docs/r5-*.png`) | **`npm test`: 2,157 pytest and 59 Playwright, all green** (section 6) |

### C.2 The app's pages and tools, on the host and offline

| Page or tool | What it does | Code |
|---|---|---|
| Header | logo, Modules, Pipeline board (host), Canvas, TLG Catalog, Visualizations, Learn (Learn ARD, Why ARD, Tutorial), Jump, Tutorial (on the canvas), the study and Data, the Report, Appearance, light/dark | `zeal/shell.py`, `www/zeal_shell.js` |
| Jump bar (Ctrl/Cmd+K or /) | finds any view, module or template (all 178), and actions (light or dark, Data, Appearance, shortcuts); ? shows the shortcuts | `zeal_shell.js` |
| Appearance | Mode (light, dark, system), text size of the pages, the canvas's dot grid, motion, "What is this?" tips | `zeal_shell.js` |
| Learn ARD | where the migration stands (4 ARD Ready, 4 written with cards, 54 complete, 27 partial), the ARD inspector (rows, each read back in a sentence, the tern code next to the cards code, practice questions), six lessons, the cheat sheet, the columns of an ARD, the cardinal catalog (33 FDA templates, search, categories) | `zeal/appframe.py` (`learn_ui`, `learn_data`), `www/zeal_pages.js` |
| Why ARD | the story: one number's two lives (scenes that follow the scroll), side by side, SAS's ODS OUTPUT, what stays and changes, objections, the standard shelf, how to start; its numbers are the study's (AET02's first rows) | `appframe.why_ui`, `zeal_pages.js` |
| Visualizations | Kaplan-Meier curves (parameters, medians, numbers at risk), adverse events, severity by body system, age by arm, disposition, enrolment | `zeal_pages.js` |
| Data Table, Variable Browser, File viewer | every dataset row by row (search, pages), each variable's distribution, the datasets as CSV files | `www/zeal_app.js` |
| Exploratory | Missing Data, Distribution, Outliers, Association, Bivariate Plots, Regression, Response Plot, Scatterplot Matrix, Scatterplot, Table Choices, Principal Component Analysis: each with its encodings | `zeal_app.js` |
| TLG module pages (24) | the safety tables computed in the browser (AE Summary and AE by Term: the {cards} engine, as AET01_ARD / AET02_ARD), the efficacy outputs as the TLG Catalog computes them; each with "Open in Canvas" and "Its ARD"; the population they start on (SAFFL, ITTFL) | `zeal_app.js`, `appframe.bridge` |
| Sidebar | the active data (obs and subjects per dataset), the filters (SEX, AGE, any ADSL column), the page's population; hidden with `\` | `zeal_app.js` |
| Show code | Python (pandas, statsmodels, matplotlib, or the template's Python) and R | `zeal_app.js` |
| Report | Add to report on every page and on the canvas's result; Report › Preview, Download (HTML), Reset; a count in the header | `zeal_app.js`, `zeal_shell.js` (the store), `zeal_editor.js` |
| Snapshot and Filter managers | keep and restore the filters; every page's filters in one table | `zeal_app.js` |
| Tools over graphs and tables | hover: Expand (a viewer: zoom, pan, fit, 1:1), SVG, PNG, Pin; tables: Copy (for a spreadsheet), CSV, Pin; P shows the pins; two pins side by side | `www/zeal_tools.js` |
| Data (offline) | the study's data, the six sample studies, your CSV files | `zeal_app.js` |

The host's `/app` page gets its data from the host: the study's datasets
coded column by column (1.9 MB, gzipped when the browser accepts it), a
table's ARD computed on request, a TLG output's code and result on request
(cached). The offline page carries the same, computed when it is built.

Screens (1,440 × 900, in `docs/`): the canvas in lanes (`r5-canvas-lanes.png`), its inspector
(`r5-canvas-inspector.png`), the Canvas templates gallery (`r5-canvas-gallery.png`) and the empty
canvas (`r5-canvas-empty.png`), the Modules menu (`r5-header-modules.png`), Learn ARD
(`r5-app-learn-ard.png`), Why ARD (`r5-app-why-ard.png`), a TLG module page (`r5-app-module.png`),
an exploratory module (`r5-app-explore.png`), dark mode (`r5-app-viz-dark.png`,
`r5-canvas-dark.png`), the TLG Catalog (`r5-catalog.png`), the board (`r5-board.png`); offline:
the canvas (`r5-offline-canvas.png`), Learn ARD (`r5-offline-learn-ard.png`), the Data dialog with
the sample studies (`r5-offline-data.png`), the Tutorial (`r5-offline-tutorial.png`), a module
(`r5-offline-module.png`).

### C.3 Python 3.9

Zeal was written on 3.12. To test 3.9 without a package manager for it,
Debian bullseye's python3.9 (3.9.2) packages were unpacked and a virtual
environment made with `uv`; `uv pip install -r requirements.txt` resolved
pandas 2.3.3, numpy 2.0.2, scipy 1.13.1, statsmodels 0.14.6, pyarrow 21,
pyreadstat 1.2.8 (1.3.8 has no 3.9 wheels: pip would have tried to compile
it, hence the marker in `requirements.txt`).

- **What 3.9 could not read**: two f-strings with a backslash or quotes inside their braces (3.12 syntax). `tools/py39_check.py` now checks every file (also for `match`, `X | Y` types outside annotations, `zip(strict=)`, dataclass slots, `pairwise`); `vermin` agrees: minimum 3.9.
- **What only 3.9's library versions hit**: converting a date column with missing values to pandas raised `FloatingPointError: overflow` inside pandas 2.3's unit conversion with numpy 2.0 (the missing slots hold garbage, and pandas multiplies before it masks). The conversion now computes nanoseconds itself and masks first (`zeal/tlg/frame.py`).
- **Result**: `python -m pytest` on Python 3.9.2: **2,140 passed in 12 min** (round 4's suite with the fix), then **2,157 passed in 11 min** with this round's code and tests.

### C.4 What is still R-shaped, and why

There is no R runtime, no R file and no R package in the project. What keeps R's *syntax*:

| What | Why it stays |
|---|---|
| `zeal/r/` (parser, deparser, graphs) | The canvas reads the TLG templates and pasted code, which are R code, into blocks, and writes the deck's R cards. It is a reader and writer of text, in Python |
| `zeal/tlg/` (interpreter, `lib/`: R's functions by package) | The 139 TLG Catalog and 33 cardinal templates are R programs; Zeal runs them in Python. Each is also committed as a Python script (`zeal/library/templates_py/`) |
| `zeal/codegen/` | The code deck offers R v1 (tern), R v2.0 ({cards}) and SAS next to Python, for users who submit in R or SAS |
| `zeal/library/r_registry.json` | The canvas's blocks (dplyr, tern, cards, ...): their names are R functions because the templates call them |
| `tests/golden/r_*.json(.gz)` | What the R build produced (templates, schemas, its offline page's data, its test inventory): the references Zeal's results are compared with |
| `tests/r_suite/` | The R app's 230 tests, one Python counterpart each |
| The app pages' "Show code" | Python first; R as the second tab (as teal wrote it) |

### C.5 Findings

- **The offline page in build/ was a stale round 3 build.** It still carried the old name on its canvas, asked for fonts from files (blocked by its own content policy) and had the misaligned bar you saw. It is gone; `index.html` is built from the current code.
- **The Lines legend never opened**, on the host or offline: the canvas started a pan on pointer-down and took the click. The legend, the lanes' bar and the empty steps are now left alone by the pan.
- **The canvas's Tutorial button hid Zeal's own "Add to report" buttons.** Gen 4's code hid teal's buttons of those names and docked the Tutorial button there. With the app's pages in the same page as the canvas, it hid Zeal's. It now ignores Zeal's header and pages.
- **A dragged block jumped**: the drag's offset was taken after the block left its stack, so it landed away from the pointer. The offset is now taken before.
- **Ported features lost in rounds 3 and 4** (the offline modules, the Jump bar, the Appearance panel, pins and the viewer, the report) had been dropped because their JavaScript was teal- and Bootstrap-bound. They are back without Bootstrap: the pages use native dialogs, Zeal's router (`#/route`) and Zeal's controls.
- **Why ARD's numbers were Gen 4's data** (122 (91.0%) ...). They are now computed from the study (110 of 133 on A: Drug X, ...).
- **Learn ARD counts 33 cardinal templates**, Gen 4 said 37: Zeal's `cardinal.json` has 33 (the list Gen 4 shipped; the four others came from the installed R package).
- **Licence holder**: still "Zeal authors" (round 4's question stands).

### C.6 How to run, environment, checks

```sh
cd zeal
python3 -m pip install -r requirements.txt         # Python 3.9 or later
python3 -m zeal serve                              # /  board · /canvas · /catalog · /app (Learn ARD, Why ARD, Visualizations, modules, report)
python3 -m zeal offline                            # index.html at the root (npm run offline)
npm install && npx playwright install chromium && npm test
```

- Python 3.12.3 (pandas 2.3.3, numpy 2.3.5) and **Python 3.9.2** (pandas 2.3.3, numpy 2.0.2), Node 22, Playwright 1.56.1 with Chromium. No R.
- Baseline this round: round 4's suite, 2,140 pytest and 48 Playwright, all green.
- Final, Python 3.12: `npm test`: **2,157 pytest (11 min) and 59 Playwright (3 min)**, all green. Python 3.9.2 (pandas 2.3.3, numpy 2.0.2): **2,157 passed** (11 min).

### C.7 Known gaps and next steps

- **The canvas's lanes are wide**: eight columns need about 2,500 px at 100 %. The canvas opens at 55 % on the sources; the bar of steps stays readable and pans. The full-screen button (or the board) gives the whole pipeline at once.
- **The offline canvas runs nothing new**: a changed block says that Zeal's host runs it (as in round 4). The app's pages offline compute what the browser can (the four {cards} outputs, the modules, the visualizations); other tables' ARDs and results are those of the build.
- **Module pages draw Gen 4's versions** of the teal modules (the same defaults); their numbers come from the page's own code, not the TLG runtime, except where the page shows the template's result.
- **Text size** applies to the app's pages and the catalog, not to the canvas (its own zoom).
- **Gen 4's TLG Catalog page** showed each output's result in the page; Zeal's TLG Catalog opens each output on the canvas (its result pane has the result, every export and the code), and the module pages show the classic analyses' results.

## Appendix D. Round 4

Round 4 makes Zeal stand on its own. The old name is gone from every file, the
R app's last subjects (its data sources, caches, sample studies, app modules)
are now Python, and **every one of the R app's 230 tests has a direct Python
counterpart**. The free canvas gets regions for ADaM pipelines and an
inspector in plain words; every output exports in every format; the six
sample studies are data sources; all 172 templates are committed as Python.

(Its earlier rounds: appendices E, F and G.)

### D.1 Summary

| Asked | Done | Evidence |
|---|---|---|
| Rewrite the R tests Zeal did not have (teal app, random.cdisc.data generators and dictionaries, R's caches, sample studies): one Python counterpart per R test | `tests/r_suite/`: one module per R file (20), one test per `test_that()` (230), its docstring naming the R test. Scenario tests (`[%s]`) run on the same four data scenarios as in R. The features they test were built where Zeal lacked them (section 2) | `tests/r_suite/MAPPING.md`: **230 / 230**. `tests/r_suite/test_mapping.py` fails if an R test has no counterpart, two, or if the mapping is stale |
| Rename the old package to Zeal everywhere | Assets moved into `zeal/www` under Zeal names, identifiers and message types renamed, the R build's outputs extracted as goldens, the old directory deleted (section 3) | `grep -ri` for the old name finds nothing (also inside `r_page.json.gz`). The R goldens still match byte for byte |
| MIT licence | `LICENSE` (MIT, "Zeal authors") in `zeal/` and at the repository root; `COPYRIGHTS` credits Lexend and IBM Plex Mono (OFL) | `test_look.py::test_the_package_mit_license_no_r_no_junk` |
| Regions and an easier inspector for ADSL blocks on the free canvas | Each run of blocks of one step (Sources, Start, Bring in, Dates, Flags, Events, Baseline & groups, Output) is a coloured band behind its stack, named on its left. A block added or dropped on such a stack snaps into its step. The inspector says, in plain words, the step ("Step 4 of 8: Dates"), what the block reads (domain and variables), needs above it, adds and does to the rows | Playwright: bands, snapping, inspector (screenshot `canvas-regions.png`) |
| Zeal's palette, fonts, logo and icons; no old colours or fonts | The 95 KB Bootstrap restyle is replaced by `zeal_base.css` (52 lines: the editor's token names mapped to Zeal's). The editor's and the highlighting's own colours are now Zeal tokens; topic colours come from the mint/teal/violet/crimson scales; the tutorial button uses the three complements | `test_theme.py::test_every_colour_of_the_styles_is_zeals`: every hex colour in `www/*.css` is a Zeal token; no Inter or JetBrains Mono |
| Keep all six sample studies | `zeal/studies.py` (the R app's `R/studies.R`, 725 lines): HORIZON-Lung, CARDIA-HF, NEUROVISTA-AD, RESOLVE-RA, CURE-B, BALANCE-T2D, with arms, allocation, population, countries, disease variables, endpoints and effects, adverse-event terms, disposition. Offered in the Data dialog and `--study` | `test_studies.py` (5 ports) |
| Two-line tab labels in the Code pane, Python included | "R v1 / tern + rtables", "R v2.0 / cards + gtsummary", "SAS / DATA step, PROC SQL, …", "Python / pandas + zeal.tlg" (or "pandas + zeal.adam" for ADaM canvases). The second line follows the canvas | Playwright (layout is a column, Python's second line) |
| Offline index.html in Python, extended | `python -m zeal offline --studies all`: the sample studies travel as data sources, the app's menu is in the payload, and fonts are data URLs only. The full page (178 templates, 7 sources) is 1.5 MB, built in 93 s | `test_html_app.py` (9 ports) |
| No R code left; the 172 templates as Python | No `.R` file in the project. `zeal/library/templates_py/`: 172 scripts plus `index.json` (`python -m zeal templates-py`) | `test_tlg_python.py`: each committed script equals its regenerated form, runs, and gives exactly the interpreter's result |
| Every output exportable | `POST /api/export`: tables and listings as txt, html, csv, xlsx, json and rtf; data and ARDs as csv, xlsx, json, html, txt and parquet; graphs as svg, png and pdf; the code as .py, .R and .sas; **Export all** as one zip (every output in its main formats, the code, the graph, an `index.html`). Buttons in the canvas's result pane and on the board | Playwright downloads `aet02.rtf` and `aet02.zip` |

**Tests: 2,188 pass** with `npm test`: **2,140 pytest** (1,165 in round 3) and **48 Playwright** (44), in about 10 minutes.

### D.2 What the R tests asked for, and what it took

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

### D.3 The rename

| Old (‹old›: the former package name) | New |
|---|---|
| `inst/www/‹old›_canvas.js / .css` | `www/zeal_editor.js / .css` |
| `‹old›_engine.js`, `‹old›_highlight.*`, `‹old›_tutorial.js` | `zeal_engine.js`, `zeal_highlight.*`, `zeal_tutorial.js` |
| `inst/offline/‹old›_offline.js` | `zeal_standin.js` (`window.ZealStandIn`) |
| `‹old›.css` (Bootstrap restyle) | `zeal_base.css` (token mapping only) |
| `‹old›Canvas`, `‹old›Highlight`, `‹Old›Engine`, `window.‹old›` | `zealCanvas`, `zealHighlight`, `ZealEngine`, `window.Zeal` |
| messages `‹old›-data/graph/status/deck/...`, storage `‹old›:*` | `zeal-*`, `zeal:*` |
| `zeal/‹old›.py` | `zeal/r_build.py` (the R build's registry and page data) |
| the old directory's `index.html` (R-built page) | `tests/golden/r_page.json.gz` (its data), `zeal/library/r_registry.json` |
| goldens `‹old›_r.json`, `‹old›_schemas.json` | `r_templates.json`, `r_schemas.json` |
| `# ‹old› canvas`, `‹old›::tlg_example_data` in code and goldens | `# Zeal canvas`, `zeal::tlg_example_data` (both sides, so byte identity holds) |
| cardinal `‹old›_code` | `original_code` |
| `upstream/` patch, `tools/extract_‹old›.py`, `tests/R_PORT.md`, `test_r_port.py` | removed: the editor is Zeal's own file; replaced by `tests/r_suite/` |

The old directory (the R-built page, pkgdown site, docs, unused
scripts) is deleted. Prose that means the R app says "Gen 4". R function names
in docstrings lose the old prefix (`html_source()` rather than the prefixed
name). Eight R test names that contained the old name are quoted the same way
in the inventory and the docstrings.

### D.4 Findings

- **R-faithful factors show data edges R's data never had.** Zeal's study has a randomised, never-dosed subject (ACTARM "Not Treated"). Now that ADSL columns are factors, as in R, ACTARM-split safety tables show an empty **"Not Treated (N=0)"** column, as R would with these data. A `droplevels()` step, or splitting on the planned arm, removes it.
- **Native ARDs and tern tables agree where values are present.** DST01_ARD, and DMT01_ARD for BMRKR2, count N over non-missing values (cards). tern shows a "<Missing>" row with N over all patients. Zeal's study has one missing BMRKR2 and a missing EOTSTT (the never-dosed subject); R's data had none. The cell-by-cell parity tests compare these variables on the present values and say so.
- **Sample studies on Zeal's data.** The profiles name random.cdisc.data's decoded AE terms in mixed case; Zeal's AEDECOD is upper case. Terms are matched whatever their case and written in the data's case. Terms Zeal's dictionary lacks (Hypersensitivity, Hypotension, Cerebrovascular accident) are skipped. A study's draws use R's Mersenne-Twister in a generator of its own, so nobody else's random numbers move. Weighted draws invert the cumulated shares, not R's revsort order, so **a study is reproducible in Zeal but not identical to R's**.
- **A sample study has no SDTM.** It reshapes ADaM data (new IDs, arms, countries). The board's SDTM pipelines say so rather than mixing old SDTM with new ADaM.
- **The folder and upload ways are lenient; `ingest_adam()` is strict.** In the dialog, datasets missing from the contract are named in a warning and the templates that need them say so. The API (and the R test) still raises "missing datasets: ADVS".
- **Licence holder.** The MIT notice names "Zeal authors". This assumes Gen 4's authors are Zeal's; **please confirm** (the MIT licence asks copies to keep the original notice).
- **Speed.** The full pytest suite takes 7.5 to 10 min (was 4). The R ports run all 139 templates three more times: blocks vs catalog, the SAS and ARD translations, catalog rendering. `ZEAL_TEST_SCENARIOS=bundled` shortens the data tests.

### D.5 How to run

```sh
cd zeal
python3 -m zeal serve                              # /  board · /canvas  free canvas (Tutorial) · /catalog  TLG Catalog
python3 -m zeal serve --study cardiology           # start on a sample study
python3 -m zeal offline zeal.html --studies all    # one HTML file, no server
python3 -m zeal templates-py                       # rewrite zeal/library/templates_py/
python3 tools/r_suite_mapping.py                   # rewrite tests/r_suite/MAPPING.md
npm test                                           # build, pytest, Playwright
```

### D.6 Environment and checks run this round

- Python 3.12 (pandas, numpy, scipy, statsmodels, matplotlib, pyarrow, pyreadstat, openpyxl, jsonschema, pytest), Node 22, Playwright 1.56.1 with Chromium. No R.
- Baseline before any change: 1,165 pytest in 3 min 58 s, 44 Playwright in 3.9 min (round 3's suite, all green).
- After the rename, before the new features: 1,165 pytest and 44 Playwright, all green.
- Final: `npm test` gives 2,140 pytest in 7 min 34 s and 48 Playwright in 2.1 min, all green. `grep -ril` for the old name returns nothing (node_modules and .git aside).

### D.7 Known gaps and next steps

- **The offline page** is the canvas with every template, plus the studies as data sources. The R app's other offline modules (Visualizations, Learn ARD, Why ARD) are not rebuilt. Their JavaScript (pages, charts) was not kept.
- **Exploratory modules** of teal.modules.general (file viewer, distributions, PCA, regression) have no Zeal page. ADLBPCA is there for when one is built.
- **Regions on the free canvas** are bands along each stack. The board's left-to-right lanes remain the fuller view of a pipeline.
- **The copyright holder** in LICENSE needs your confirmation (section 4).

---

---

## Appendix E. Round 3

Round 3 took Zeal off R: the 139 TLG Catalog templates and the 33 cardinal templates run in Python, the code deck writes R v1, R v2.0, SAS and Python, the offline page and the R test suite were rewritten. File names are as they were then (round 4 renamed them: see section 3).

### E.1 Summary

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

### E.2 The TLG runtime (`zeal/tlg/`)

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

### E.3 The study's data

`zeal/tlg/data.py` builds every dataset the templates read, for Zeal's ADSL subjects:

- ADSL and ADAE come from the ADaM pipelines on the SDTM fixtures. ADSL gains TRT02P/TRT02A; ADAE gains the TMP_ query flags and the subject's disposition and death variables.
- **ADTTE, ADRS, ADLB, ADVS, ADEG, ADQS, ADCM, ADEX and ADAETTE** are synthetic, in the shape of random.cdisc.data: the same PARAMCDs, visits, BDS flags, grades, worst-grade flags (overall and by visit), and Gen 4's contract columns.
- The example datasets are **ADPC, ADPP, ADAB, ADMH and ADHY** (`tlg_example_data()`).
- One seed (PCG64) makes the data reproducible.
- There is a designed treatment effect (A and C better than placebo) and dropouts in ADQS for the MMRM and rbmi.
- The study is built in about 3 s and cached.

Its properties are tested in the spirit of Gen 4's `test-preprocess.R`: the contract columns, one row per subject, AGEGR1, labels, subjects, ADQS visits, CHG, worst flags, CMSEQ, the ADAE flags, and determinism.

**A study's own files** are read by `zeal/tlg/io.py` and loaded through the Data dialog, with `/api/data/files`, `/api/data/path` and `/api/data/reset` behind it. The synthetic ADaMs of the same name are replaced; the SDTM stay for the ADaM pipelines. The cache is keyed by the data's signature, so everything re-runs. `z.datasets(..., source=path)` gives scripts the same files.

### E.4 Code outputs

- **The code deck** (`zeal/codegen/deck.py`): R v1 (tern), R v2.0 ({cards} + {gtsummary}) and SAS, as Gen 4 writes them (byte-identical for the 139 templates), plus **Python**. The card appears in Gen 4's deck UI when the app runs Python (patched).
- **Canvas status.** `code` is now the **R** (the canvas's own card, as in Gen 4), `code_python` is the Python ("Show Python") and `code_sas` is the SAS.
- **Zeal's ADaM blocks in R and SAS** (`zeal/codegen/adam_code.py`). The R uses dplyr/tidyr plus three helpers (ISO 8601 with time imputation and flags, partial dates, study day without day 0). The SAS uses `INPUT()` informats, `PROC SORT`/`TRANSPOSE`/`SQL`, and `INTNX` for month ends. Both follow each block's Python rules: valid doses, last DS record by DSSEQ, treatment-emergence window, first occurrences, half-away rounding of BMI, and the spec's variable order, labels and key check.
- **Mixed graphs** (ADaM blocks, then R blocks) give the ADaM code followed by Gen 4's code of the R blocks, with each ADaM result standing in as a dataset.

### E.5 Lines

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

### E.6 The offline page in Python (`zeal/offline.py`)

This is a port of `R/html_app.R` for the canvas:

- `Gen 4_html_column()`/`_source()`, with the column contract (`COLUMNS`, `EXTRA_COLUMNS`) checked against the engine's `prepare()`.
- The canvas data (`Gen 4_html_canvas()`): every template run by Zeal, with its statuses, schemas, result HTML and 4-card deck.
- Packing and `read_data()`.
- The page's template: strict CSP, fonts embedded, deflate streams.

The teal frame (modules menu, Learn ARD, Visualizations, the teal-module stand-ins) is not ported; it was R/bslib UI. The page is Zeal's header and canvas.

### E.7 R removed; the R test suite in Python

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

### E.8 Tests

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

### E.9 Findings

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

### E.10 Known gaps and next steps

1. **Kenward–Roger** (mmrm's other option) is not implemented; Satterthwaite is.
2. **gtsummary and rtables cosmetics.** Footnotes, column alignment, `modify_missing_symbol`, and paging (`paginate_table`) are accepted but not rendered. RTF/DOCX export (rtables `export_as_rtf`) would be next for submissions.
3. **Offline edits.** The offline page writes R for edited TLG graphs (Gen 4's JS writer). For edited ADaM graphs it writes Python, and the R/SAS translation of ADaM blocks lives only in Python.
4. **The board edits Zeal's ADaM blocks; TLGs are edited on the free canvas.** A "TLG lane" on the board (a region per table stage: population, layout, build, post-process) would be next.
5. **Studies.** Gen 4's six teaching studies (R/studies.R reshaping random.cdisc.data) were retired, not ported. `studies.json` keeps their metadata.
6. **Host scope** is unchanged: local, single user, no authentication. Uploads are held in memory, up to 256 MB per request.

### E.11 How to run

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

### E.12 Files added or changed in this round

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

## Appendix F. Round 2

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
| test_r_contract | 9 | Gen 4's ADSL contracts |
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

## Appendix G. Round 1, in brief (baseline)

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
