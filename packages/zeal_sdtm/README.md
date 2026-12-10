# zeal-sdtm

Standalone, 100% offline, pure-Python (standard library only) clinical pipeline block-graph runtime: raw EDC → 19 CDISC SDTM domains and SUPPDM → ADaM ADSL and ADAE → tables (TLG), with SDTM conformance checks, on a visual pipeline canvas, with every pipeline also written out as a **standalone R or SAS program** for double programming. It speaks the Zeal protocol (`schema/`), so its blocks, templates and API plug into the main Zeal program.

## Quick Start

One command does everything: it generates the raw EDC extracts, maps and validates every SDTM dataset, builds ADSL, ADAE and the tables from them, checks SDTM conformance, writes that pipeline in Python, R and SAS, exports the offline canvas, and serves the app. Run it from the project folder (or anywhere after `python3 -m pip install -e .`):

```bash
python3 -m zeal_sdtm quickstart
```

Then open `127.0.0.1:8765` in your browser (add `--open` to open it for you). Every artifact is written to `./zeal_out/`:

| Path | What |
| --- | --- |
| `zeal_out/raw_edc/` | 21 synthetic raw EDC extracts (`raw_dm.csv` ... `raw_sv.csv`, IRT `raw_rand.csv`, `raw_biomarker.csv`) |
| `zeal_out/sdtm/` | 19 validated SDTM domains and SUPPDM (`dm.csv` ... `sv.csv`) |
| `zeal_out/adam/` | ADSL and ADAE built from that raw EDC |
| `zeal_out/tlg/` | Table 14.1.1 demographics and Table 14.3.1 TEAEs by SOC / PT (`.csv`, `.txt`) |
| `zeal_out/conformance.json`, `.txt` | The SDTM conformance report of DM, AE, EX and LB |
| `zeal_out/pipeline.py`, `.R`, `.sas` | The raw EDC → SDTM → ADaM → TLG pipeline in Python, base R and SAS |
| `zeal_out/zeal_sdtm_offline.html` | Single-file offline canvas (no server needed) |

Options: `--no-serve` (build and exit, e.g. in CI), `--output DIR`, `--subjects N`, `--seed S`, `--study-id ID`, `--port P`.

The homepage (`index.html`, in the project root) opens the DM + AE pipeline. The header has three study views, the same in the served app and in the offline file:

- **SDTM Preview**: DM and AE first, then EX, LB and every other domain on a click; `--SEQ` and `--DY` columns are marked.
- **Conformance**: the report of DM, AE, EX and LB (verdict, findings by rule, every finding with its row, `USUBJID` and `--SEQ`, filters by severity).
- **Tables**: the two tables of the end-to-end pipeline, with a button that opens that pipeline on the board.

**Canvas templates** lists the pipelines, and the **Code** drawer shows the board as Python, R or SAS. Opening `index.html` straight from disk shows how to start the server.

## End to end: raw EDC → SDTM → ADaM → TLG

`ZEAL_RAW_TLG` (`graph.raw_tlg_graph()`) chains every layer in one board of 53 blocks in 11 lanes:

1. **SDTM**: seven lanes mapped from raw EDC: DM, SUPPDM, EX, DS, AE, VS and LB. AE, EX and LB run the Study days and Sequence numbers steps.
2. **ADaM**: ADSL, then ADAE.
3. **Tables**: `tlg.demographics` (Table 14.1.1) and `tlg.ae_incidence` (Table 14.3.1).

Every dataset is a named output: `dm` … `lb`, `adsl`, `adae`, `t_demog`, `t_ae`.

```bash
python3 -m zeal_sdtm e2e --output study_out                    # the bundled raw EDC
python3 -m zeal_sdtm e2e --generate --subjects 60 --seed 7     # a new synthetic study
python3 -m zeal_sdtm run e2e                                   # just run it (also: raw_tlg, ZEAL_RAW_TLG)
python3 -m zeal_sdtm compile e2e --lang r                      # the same pipeline in base R (or python, sas)
```

`e2e` runs the pipeline and checks SDTM conformance on the DM, AE, EX and LB it produced. It also executes the compiled Python script (`compiler.to_python`) and checks that every named dataset equals the runner's. It writes `sdtm/`, `adam/`, `tlg/` (CSV, text and HTML), `conformance.json` / `.txt`, `pipeline.py` / `.R` / `.sas` / `.json` and `study.json` (the summary, with checksums).

It exits with 1 in three cases:
- a block failed;
- the compiled script differs from the runner;
- conformance found ERRORs. Use `--fail-on warning` to also fail on warnings, or `--fail-on never` to ignore findings.

A broken extract fails only its own lane: the other lanes and the tables still run, and the report says what was not checked. In Python: `zeal_sdtm.e2e.run_study()`, `verify_compiled()`, `write_study()`.

The tables (`zeal_sdtm/tlg.py`, category `analyze`, status kind `table`):

- **`tlg.demographics`** (ADSL): one column per arm (`TRT1`, `TRT2`, ... in arm-name order) and `TOTAL`. Headers carry `N`, and the first row repeats it. For numeric variables: n, Mean (SD), Median, Q1, Q3 (R's type-7 quantiles), Min, Max. For the others: n (%) per value, then Missing. Population flag, variables, labels, total and decimals are arguments.
- **`tlg.ae_incidence`** (ADAE with ADSL for the denominators): subjects with at least one TEAE, then each system organ class and its preferred terms, each subject counted once per line. Lines are ordered most frequent first (or alphabetically), with ties broken by name. Uncoded terms are `UNCODED`, and events outside the population are not counted (with a note).
- Percentages are rounded half away from zero, and a count of 0 prints as `0`. `tlg.render_text` / `render_html` print a table.

The R program reproduces both tables cell by cell (verified with webR on the bundled study, a generated 40-subject study, and the 400-subject bundled SDTM with other arguments). The SAS macros are generated and lint-checked.

## Start a study from a template

18 canvas templates, in four groups, are starting points you can open on the canvas or scaffold as a folder:

| Group | Templates |
| --- | --- |
| Start here | `ZEAL_SDTM_STUDY` raw EDC → DM + AE (homepage), `ZEAL_SDTM_DM` |
| End to end | `ZEAL_RAW_STUDY` raw EDC → SDTM → ADSL + ADAE, `ZEAL_RAW_TLG` raw EDC → SDTM → ADaM → tables, `ZEAL_RAW_ADSL`, `ZEAL_RAW_ADSL_ALL` (screen failures kept) |
| SDTM | `ZEAL_SDTM_FULL` (DM, AE, EX, LB), `ZEAL_SDTM_ALL` (all 20), `ZEAL_SDTM_FLOW` (DS, IE, DV, SV), `ZEAL_SDTM_SAFETY` (AE, CM, HO, LB, VS, EG), `ZEAL_SDTM_BASELINE` (SUPPDM, MH, SU, SC, VS), events / interventions / findings |
| ADaM | `ZEAL_ADSL`, `ZEAL_STUDY` (ADSL + ADAE from the bundled SDTM), `ZEAL_ADSL_AGES` (age groups at 45 and 65, 60-day death window), `ZEAL_ADAE_STRICT` (no post-treatment window, ITT population) |

```bash
python3 -m zeal_sdtm templates                                # list them
python3 -m zeal_sdtm init my-study --template ZEAL_RAW_STUDY   # data + pipeline.py / .R / .sas + README
python3 -m zeal_sdtm run ZEAL_SDTM_SAFETY                      # run any template (or sdtm_all, adsl, ...)
```

## Python, R and SAS

`compile --lang python|r|sas` writes any pipeline or template as code:

- **Python** calls the `zeal_sdtm` blocks.
- **R** is a standalone **base R** program (no packages; `Rscript pipeline.R`), carrying the rules of every block it uses.
- **SAS** is a standalone Base SAS program (DATA steps, PROC SORT / SQL / FCMP; one macro per block, generated macros for the controlled terminology, code lists and specifications).

Each program reads its inputs from `ZEAL_RAW_DIR` / `ZEAL_SDTM_DIR` / `ZEAL_ADAM_DIR` and writes every dataset it builds as CSV to `ZEAL_OUT_DIR`. `verify` is the double-programming check: it compares those datasets with the Python run, cell by cell (same columns and order, same rows and order, same values):

```bash
python3 -m zeal_sdtm verify ZEAL_RAW_STUDY --lang r                        # runs R, then compares
python3 -m zeal_sdtm compile ZEAL_RAW_STUDY --lang sas --output study.sas  # run in SAS with ZEAL_OUT_DIR=sas_out
python3 -m zeal_sdtm verify ZEAL_RAW_STUDY --lang sas --outputs sas_out    # compares the SAS datasets
```

`verify --lang r` runs `Rscript` when R is installed, or R compiled to WebAssembly (webR) under Node.js (`npm install webr`). The generated R has been verified this way on every template: identical datasets to Python. SAS is not available to this project's test suite: the SAS programs are generated from the same rules and checked statically (every block implemented, structure, a linter for macro / DO-END / quoting / LENGTH mistakes), and `verify --lang sas` is the check to run on your SAS system.

### Individual commands

```bash
python3 -m zeal_sdtm generate-fixtures --output fixtures/raw_edc   # raw EDC extracts
python3 -m zeal_sdtm map-sdtm --output /tmp/sdtm_out               # one CSV per SDTM dataset
python3 -m zeal_sdtm map-sdtm --output /tmp/sdtm_out --conformance # map what can be mapped, report the rest
python3 -m zeal_sdtm check-sdtm                                     # conformance report (see below)
python3 -m zeal_sdtm e2e --output study_out                         # raw EDC -> SDTM -> ADaM -> TLG, checked
python3 -m zeal_sdtm manifest --check                               # the Zeal integration manifest, validated
python3 -m zeal_sdtm export-web --output canvas.html
python3 -m zeal_sdtm serve                                          # 127.0.0.1:8765
```

## SDTM domains

| Class | Domains |
| --- | --- |
| Special purpose | `DM` Demographics (+ `SUPPDM` strata and biomarkers), `SV` Subject Visits |
| Events | `AE` Adverse Events, `DS` Disposition, `MH` Medical History, `DV` Protocol Deviations, `CE` Clinical Events, `HO` Healthcare Encounters |
| Interventions | `EX` Exposure, `CM` Concomitant Medications, `SU` Substance Use, `PR` Procedures |
| Findings | `LB` Laboratory, `VS` Vital Signs, `EG` ECG, `PE` Physical Examination, `QS` Questionnaires (PHQ-9), `SC` Subject Characteristics, `IE` Inclusion/Exclusion Criteria Not Met |

Every domain has a raw EDC extract, a `sdtm.<dom>_from_raw` mapping block, a `sdtm.validate_<dom>` block, an entry in `zeal_sdtm/specs/sdtm.json` (Req/Exp variables, keys, controlled terminology), labels, and a lane in the canvas templates.

- **Mapping**: links `USUBJID` to DM, normalizes collected values to controlled terms (units, frequencies, routes, categories, Y/N), converts dates to ISO 8601 (`DDMONYYYY`, `UN-UNK-2015` and the like; partial dates are kept, never imputed), and derives `EPOCH`, `--SEQ` and `--DY` study days (no day 0, complete dates only, same rule as ADaM's `adam.study_day_scalar`). For AE, EX and LB, `--SEQ` and `--DY` are their own steps (below).
- **Findings**: results are converted to standard units (for example in/lb/°F to cm/kg/°C, seconds to msec, mg/dL to µmol/L, including censored results such as `<5`); `--STAT`/`--REASND` are set for tests not done; `--BLFL` flags the last non-missing result on or before `RFSTDTC`; LB also derives `LBNRIND`; QS scores PHQ-9 items and derives the total (`QSDRVFL=Y`).
- **Validation**: required variables, `DOMAIN`, key uniqueness, controlled terminology, ISO 8601 dates, end-not-before-start, ongoing-without-end-date, result/status consistency, one baseline per subject and test, and domain rules (for example IE holds only exceptions, a PHQ-9 total equals its items, unscheduled visits need `SVUPDES`).
- **Consistency**: the synthetic extracts agree with each other (visit dates follow the lab schedule, hospital stays follow serious AEs, prior medications follow medical history, disposition and randomization follow DM and exposure).

## Dates, study days and sequence numbers

`zeal_sdtm/iso8601.py` holds the date rules used by SDTM and ADaM, and by the generated R and SAS:

- **Validation**: `YYYY`, `YYYY-MM`, `YYYY-MM-DD`, `YYYY-MM-DDThh:mm[:ss]`, calendar-checked (`2025-02-30`, `2025-13`, `T24:00` are rejected with the reason).
- **Study days**: `date - RFSTDTC + 1` on or after `RFSTDTC`, `date - RFSTDTC` before it, so there is no Day 0 (the day before the first dose is Day -1). Only complete dates get a study day; times do not count.
- **Imputation (ADaM only)**: `impute(value, date="first" | "mid" | "last" | None, time="first" | "last", min_date=, max_date=)`. Partial dates go to the 1st / 15th / last day of the month (Jan 1 / Jun 30 / Dec 31 of a year, with leap years); missing times to `00:00:00` or `23:59:59`. A bound is applied only when it falls inside the partial period (an AE collected as `2025-03` in the month of a first dose on March 10 starts on March 10, not March 1). `--DTF` flags the imputed date part (`M`, `D`) and `--TMF` the time part (`H`, `M`, `S`).

Canvas steps:

| Block | Stage | What it does |
| --- | --- | --- |
| `sdtm.derive_dy` (Study days) | timing | `AESTDY`/`AEENDY`, `EXSTDY`/`EXENDY`, `LBDY` from the matching `--DTC` and `DM.RFSTDTC`; warns about subjects not in DM, stops on duplicate DM records |
| `sdtm.derive_seq` (Sequence numbers) | finish | `--SEQ` = 1..n within `STUDYID`/`USUBJID` by sort keys (AE: `AESTDTC`, `AEDECOD`; EX: `EXSTDTC`, `EXTRT`, `EXENDTC`; LB: `LBCAT`, `LBTESTCD`, `VISITNUM`, `LBDTC`); missing keys last, ties in record order, rows never reordered |
| `adam.derive_dtm` (Date/time with imputation) | timing | `{prefix}DTM`, `{prefix}DTF`, `{prefix}TMF` from a `--DTC`, with optional not-before / not-after variables |

The AE, EX and LB mapping blocks sort the records and leave `--SEQ` / `--DY` empty. The lanes, `map_raw_to_sdtm` and every template add the two steps. Without `derive_seq`, the validator stops with `AESEQ is missing ... (add the Sequence numbers step, sdtm.derive_seq)`. The 15 engine domains still derive both inside their mapping.

## Conformance checks

`zeal_sdtm/conformance.py` is a rule engine for DM, AE, EX and LB. It has 34 rules in the catalog (`check-sdtm --list-rules`), each an ERROR or a WARNING: Required / Expected variables, `DOMAIN`, `--SEQ`, key uniqueness, one `STUDYID`, ISO 8601, complete `RFSTDTC`, date order (AE, EX, reference period, consent before first dose, nothing after death, `RFSTDTC` = first dose), study days that match their dates, controlled terminology, code/name pairs, every subject in DM, exposure only for treated subjects, fatal/serious consistency across AE and DM, doses, age, and LB result/status/standard units/baseline/range indicator/reason not done.

```bash
python3 -m zeal_sdtm check-sdtm                               # bundled raw EDC, mapped then checked
python3 -m zeal_sdtm check-sdtm --sdtm /tmp/sdtm_out --format json --output report.json
python3 -m zeal_sdtm check-sdtm --rules ZC-DY-001,ZC-ISO-001 --fail-on warning
```

```python
from zeal_sdtm import conformance
report = conformance.check({"DM": dm, "AE": ae, "EX": ex, "LB": lb})
report.ok, report.errors, report.warnings, report.complete
print(report.to_text()); report.write("report.csv")   # .json / .csv / text
```

Findings name the rule, the record (1-based row), `USUBJID`, `--SEQ`, the variable and its value. The engine never raises:

- Inputs that are not tables are reported.
- A rule whose domain or variables are absent is skipped, and the report gives the reason.
- A rule that fails is recorded under `rule_errors` while the other rules still run. `report.complete` is then false.
- Findings are capped per rule (`max_findings`), with the overflow counted.

`check-sdtm` exits with 0 on pass, and with 1 on ERROR findings (`--fail-on warning` also fails on warnings, `never` always returns 0) or on an incomplete check. The mapped bundled raw EDC passes with 3 warnings: DM does not derive the Expected `RFXSTDTC`, `RFXENDTC` and `RFPENDTC` yet.

## Raw EDC to ADaM

ADSL and ADAE can be built from raw EDC, with no bundled SDTM in between (`ZEAL_RAW_STUDY`, `ZEAL_RAW_ADSL`):

- **SUPPDM** comes from the randomization (IRT) extract, stratification factors `STRATA1` / `STRATA2`, and the biomarker data transfer, `BMRKR1` / `BMRKR2` (`sdtm.suppdm_from_raw`, `sdtm.validate_suppdm`; QLABEL, QORIG and value lists in `specs/sdtm.json`).
- **DM** carries `INVID`; **AE** carries `AESEQ`, the MedDRA hierarchy (LLT / HLT / HLGT) and the serious criteria, with a check that `AESER = Y` exactly when a criterion is `Y`. Raw extracts without these optional columns still load and map.
- **ADAE** keeps the safety population (`adam.keep_population`, `SAFFL = Y` by default): adverse events of randomized subjects who were never dosed are removed with a warning.

DM, AE, EX and LB live in `zeal_sdtm/sdtm.py`. The 15 other domains are declared as `DomainSpec`s in `zeal_sdtm/sdtm_domains.py` (one generic mapping / validation engine plus small per-domain hooks), with their raw EDC generators in `zeal_sdtm/fixtures_domains.py`.

## Architecture

- **Zero third-party runtime dependencies**: Python 3.11+ standard library only.
- **Block graph engine** (`blocks`, `graph`, `compiler`, `runner`): declarative `@block` registry with strict runtime contracts (`reads`, `requires`, `derives`, row-count preservation, immutability of non-derived columns); a compiler to standalone Python whose output matches `runner.run()`; node caching and `zeal-status/1` payloads.
- **Contracts, ingestion, preprocessing** (`contracts`, `ingest`, `preprocess`): SDTM and ADaM contract checks; bundled / synthetic / raw EDC / CSV ingestion; ADaM preprocessing helpers.
- **Offline canvas** (`index.html`, `web/`, `zeal_sdtm.server`): Zeal's block-board JS and design tokens, with no external fonts or CDN URLs. It is served locally, or exported as one self-contained HTML file.
  - Every request goes through one `dispatch()` (the local server, the WSGI app and the tests use it).
  - The offline file is `index.html` with its assets inlined, plus a snapshot of every server answer. Code, schemas and previews that templates share are stored once: 4.8 MB for 18 templates instead of 7.4 MB for 17.
  - Data tables are zebra-striped, with a hover highlight, in light and dark themes.
- **Pipelines in one place** (`e2e`, `tlg`, `integration`): the end-to-end run with its checks, the table blocks, and the plugin surface for the main Zeal program.
- **Error resilience**:
  - A block that fails in an unexpected way marks only its own node (`"internal": true`); the other blocks and lanes still run.
  - The server answers 500 (JSON) instead of dropping the connection, and starts even when the raw EDC folder or one domain is broken. The problems are listed under `data_errors` in `/api/config`.
  - The CLI prints `error: ...` and exits with 2 for bad inputs, and exits with 3 for unexpected failures (`ZEAL_DEBUG=1` prints the traceback).

## Integrating with Zeal

The payloads follow the Zeal protocol in `schema/`:

- block graphs (version 1);
- the `zeal-registry/1` registry of blocks;
- `zeal-status/1` run reports.

`zeal_sdtm/protocol.py` validates them with the standard library. Its answers match the `jsonschema` package. The test suite validates the registry, every template graph and every template's run status.

The schema extension for SDTM and TLG is backward compatible: it only widens, so everything that was valid stays valid.
- It adds the category `sdtm`. Tables use Zeal's existing `analyze`.
- It allows SDTM domains and `T_*` tables as lane datasets.
- It allows `RAW_*` extracts in `reads`, whose variables are raw column names. SDTM and ADaM reads keep the 8-character SAS V5 rule.

Three ways in:

- **Python plugin**: entry point group `zeal.plugins` → `zeal_sdtm.integration:manifest`. `integration.registry()`, `templates()` and `run(graph, datasets)` return schema-checked payloads.
- **Mounted API**: `zeal_sdtm.server.wsgi_app()` is the whole canvas API as a WSGI app. It is the same `dispatch()` the local server uses, and it works under any prefix. Endpoints:
  - `GET /api/config`, `/api/sdtm/preview`, `/api/conformance`, `/api/tlg`, `/api/manifest`;
  - `POST /api/run`, `/api/export`.
- **Files**: `web/index.html` is the canvas for a `/static/` mount (the root `index.html` uses `web/`). `export-web` writes the single-file offline canvas.

`python3 -m zeal_sdtm manifest --check` prints the manifest (blocks, templates, endpoints, entry points) and validates every payload.

## Compatibility with version 1

The version 1 entry points keep their results. The full study is asked for explicitly:

- **`sdtm.load_raw_edc(folder)`** still loads demographics and adverse events. Use `extracts="all"` (or `("EX", "LB")`) for more. The study loaders (`fixtures.read_raw_edc_fixtures`, `ingest.ingest_raw_edc`, the CLI and the server) load every extract.
- **`ingest.ingest_sdtm("synthetic", synthetic={"N": 10, "seed": 99})`** still gives DM and AE. Add `"domains": "all"` (or a list) for more.
- **`web/index.html`** is still there, with `/static/` assets.

`scripts/v1_regression.py` runs the version 1 test suite, unchanged from the first commit, against the current code: all 86 v1 tests pass. When parametrized over the new blocks, the v1 block-contract test gives 42 more items. Forty of them fail only its hard-coded list of v1 lanes (DM, AE, ADSL, ADAE), so the live copy of that test (`tests/test_contracts.py`) lists the new lanes.

## Running Tests

```bash
python3 -m pip install pytest   # or: python3 -m pip install -e ".[test]"
python3 -m pytest -q
python3 scripts/verify.py       # everything: pytest, node --check, CLI smoke, negative checks, size budget, v1 gate
```

- **R tests** run the generated programs and compare them with Python. They need `Rscript`, or Node.js with webR (`npm install webr` in the project folder, or `ZEAL_WEBR_DIR=<...>/node_modules/webr/dist`). Without either, they are skipped.
- **Browser tests** (`tests/test_ui_playwright.py`, marker `ui`) drive headless Chromium against a local server on an ephemeral `127.0.0.1` port and against the exported offline file:
  - the board and the three views (DM/AE/EX/LB with `--SEQ`/`--DY`, conformance, the tables cell by cell against Python);
  - opening the end-to-end pipeline, where the Code drawer must equal `compiler.to_python()`;
  - failure pages.

  A network guard fails any request that leaves the machine, and both modes must show identical views. They need `pip install playwright` and `python -m playwright install chromium` (or `pip install -e ".[ui]"`); otherwise they are skipped.
- **Repository hygiene** (`tests/test_hygiene.py`): the project stays under 50 MB with every file under 10 MB (today about 3 MB; the largest file is `fixtures/sdtm/ex.csv`, 0.6 MB). It also checks license headers, whitespace, no external URLs in the canvas, a standard-library-only runtime, and that generated files are git-ignored.

## Scope Boundaries

Covered:
- the pure-Python block runtime;
- raw EDC loading for 21 extracts;
- SDTM mapping and validation for 19 domains and SUPPDM;
- ADSL and ADAE from raw EDC or SDTM;
- two summary tables: demographics, and AE incidence by SOC / PT;
- the end-to-end raw EDC → TLG pipeline;
- the conformance rules for DM, AE, EX and LB;
- every pipeline as Python, as standalone base R (verified identical) and as standalone SAS (generated and statically checked).

Not yet covered:
- conformance rules for the 15 engine domains (they have their blocking validators);
- ADaM datasets beyond `ADSL`/`ADAE` (`ADLB`, `ADVS`, `ADEX`, ...), so no lab or vital-sign tables;
- listings and figures;
- RTF / PDF output of the tables (text, HTML and CSV only).

SDTM partial dates are kept as collected; imputation belongs to ADaM.
