# Zeal Diff Workbench (v2)

A standalone, **100% offline**, pure Python 3.11+ standard-library workbench for clinical and ADaM-style datasets. It covers:

- dataset ingestion;
- data contract validation and custom YAML rule packs;
- preprocessing and normalization;
- single- and composite-key row/cell diffing with per-column numeric tolerances;
- double-programming parity checks;
- interactive HTML/JSON reporting;
- Lumen "study story" exports (`.html`) read as ADaM datasets (7 demo studies bundled);
- a stable Python API, JSON-on-stdout CLI and local HTTP API for embedding in the main Zeal program.

## Quickstart (one command)

```bash
python3 -m diff_workbench quickstart
```

This generates a synthetic study and runs every workbench command on it. The study has a baseline and a candidate transfer of ADSL, ADAE and 17 more ADaM datasets, plus three longitudinal data cuts.

The candidate transfer and the later data cuts contain **known, injected errors**. Each step therefore checks that the workbench finds *exactly* those errors, and prints `OK`:

```
  [4] Diff ADSL on its single key (USUBJID)
      OK  report verdict FAIL (expected) - found exactly the injected differences in 1 dataset(s): 3 cell(s), +1/-1 record(s), 2 rule violation(s)
  ...
Quickstart: 8/8 steps OK - every injected difference was found and nothing else was flagged.
```

A report verdict of `FAIL` is the expected result: it means the tool caught the planted errors. A step only shows `UNEXPECTED` (exit code 1) when the findings differ from the injected ones, and `ERROR` (exit code 2) when a command fails.

| # | Step | Equivalent command |
| --- | --- | --- |
| 1 | Generate the synthetic study (transfers + data cuts) | `demo --data-only --cuts --domains ...` |
| 2 | Validate one dataset against its contract + YAML rules | `validate .../adsl.csv --dataset ADSL --rules fixtures/rules` |
| 3 | Validate a whole folder | `validate .../candidate --rules fixtures/rules` |
| 4 | Diff ADSL on its single key | `diff ... --key USUBJID` |
| 5 | Diff ADLB on a composite key with per-column tolerances | `diff ... --keys USUBJID,PARAMCD,AVISIT --col-tol AVAL:rel=1e-05 ...` |
| 6 | Folder parity: every dataset, natural keys, tolerances, rules, drift | `parity baseline candidate --key-map ... --rules fixtures/rules` |
| 7 | SDTM double programming (independent QC ADSL vs production ADSL) | `sdtm-parity fixtures/sdtm .../production_adsl.csv` |
| 8 | Longitudinal drift across data cuts IA1 -> IA2 -> FINAL | `drift cuts/IA1 cuts/IA2 cuts/FINAL --thresholds fixtures/drift/cut_thresholds.yaml` |

The output goes to `quickstart_output/`:

- `index.html`: an overview page linking every report;
- `summary.json`: the result of each step;
- `commands.sh`: the exact individual commands, ready to re-run or adapt to your own data;
- `logs/`: one log per step.

Options: `--out-dir DIR`, `--subjects N`, `--seed N`, `--domains all|ADLB,ADEX,...|""`, `--no-sdtm`.

### Using the app with your own data

```bash
python3 -m diff_workbench serve --open                        # app + local engine on http://127.0.0.1:8765/
python3 -m diff_workbench serve --studies /path/to/studies    # also list your study folders
```

See [The app](#the-app-load-compare-explain) below. The generated reports (`quickstart_output/*.html`) also open directly from disk, as read-only viewers.

### Running the tests (no installation needed)

```bash
python3 -m diff_workbench selftest          # or: python3 tests/run_tests.py
python3 -m diff_workbench selftest -k drift -x -v
```

If pytest is installed, it is used as-is. Otherwise a bundled standard-library runner (`tests/run_tests.py`) runs the same suite. It implements the pytest features the tests use: fixtures, parametrize, `raises`, `approx`, skips, `tmp_path`, `capsys` and `monkeypatch`, plus `-k`, `-x` and `-v`.

To use pytest itself where system Python blocks `pip install` (PEP 668):

```bash
python3 -m venv .venv && .venv/bin/python -m pip install pytest
.venv/bin/python -m pytest -q
```

## Highlights

- **Zero runtime dependencies**: pure Python 3.11+ standard library (`csv`, `json`, `datetime`, `decimal`, `argparse`, `dataclasses`, `ast`, `math`, `re`, `statistics`).
- **Contracts** (`diff_workbench.contract`):
  - Bundled ADaM contracts and variable specs for 19 datasets, plus custom JSON schemas.
  - Required column, type, key, non-null, codelist, bounds and SAS naming checks.
  - Orphan `USUBJID` and default-filter checks.
- **YAML rule packs** (`diff_workbench.rules`): a stdlib YAML parser and a sandboxed expression language. Four rule types:
  - cross-column;
  - conditional;
  - tolerance;
  - baseline-vs-candidate drift.

  Packs run via `validate`, `diff` and `parity` (`--rules`).
- **Keyed diff & parity** (`diff_workbench.diff_engine`, `diff_workbench.parity`):
  - single or composite keys, with duplicate-key detection;
  - per-column absolute/relative tolerances with "equal within tolerance" counters;
  - cell-level diff kinds;
  - column profiles;
  - independent SDTM-to-ADSL/ADAE derivations for `PROC COMPARE`-style double programming.
- **Synthetic domain catalog** (`diff_workbench.domains`): EX and LB (ADEX, ADLB) plus 15 more domains. Each has:
  - a bundled spec and a deterministic generator;
  - its natural key and a tolerance profile;
  - rule packs;
  - a baseline/candidate scenario whose expected outcome is independently computed.
- **Longitudinal data-cut drift** (`diff_workbench.drift`): compares cuts such as IA1 -> IA2 -> FINAL. It reports:
  - cohort attrition;
  - null-rate deltas;
  - numeric mean/SD/median/range and PSI drift;
  - categorical distribution shift;
  - YAML threshold alerts.

  Run it with `drift`.
- **Offline app with a local engine** (`serve`):
  - **Data:** load data from paths, folder browsing or uploads, or from the study library.
  - **Settings:** tolerance (0.01% standard), filter condition, and missing / empty / zero treatment.
  - **Results:** clickable blocks that explain what happened and where, composite-key tuples, tolerance badges, YAML rule findings, a column chooser, a Cut Drift tab with SVG/CSS trends, and JSON import / export.

## Project Layout

```
zeal-diff-workbench/
├── index.html               # The offline app (homepage: ADSL + ADAE; other domains on demand)
│                            #   = web/index.html with "web/" asset paths (kept in sync by a test)
├── diff_workbench/          # Pure Python 3.11+ stdlib package
│   ├── data/                # Bundled ADaM contracts & variable specs (JSON, 19 datasets)
│   ├── models.py            # Dataclasses & DatasetTable
│   ├── specs.py             # ADaM contract & custom JSON schema loaders
│   ├── ingest.py            # CSV, TSV, JSON, NDJSON readers/writers & discovery
│   ├── preprocess.py        # Normalization, ISO date/study-day & ADaM derivations
│   ├── contract.py          # Contract & schema validation engine
│   ├── diff_engine.py       # Single/composite-key row/cell diffing, tolerances & profiler
│   ├── rules.py             # Stdlib YAML parser, rule expressions & rule evaluator
│   ├── parity.py            # Independent SDTM->ADSL/ADAE & parity runner
│   ├── fixtures.py          # Zero-PII synthetic ADSL/ADAE/ADLB generators & diff scenarios
│   ├── domains.py           # Domain catalog: specs, generators, keys, tolerances, scenarios
│   ├── drift.py             # Longitudinal data-cut drift profiling & YAML threshold alerts
│   ├── workbench.py         # Study-level orchestration, quickstart checks, web samples
│   ├── server.py            # Local app server: static files + JSON API (compare, drift, upload, browse)
│   ├── studies.py           # Study library: bundled example studies + your study folders
│   ├── xport.py             # SAS XPORT v5 (.xpt) reader / writer
│   ├── lumen.py             # Lumen study-story exports (.html) <-> ADaM datasets, story contracts
│   ├── bundles.py           # One loader for folders, Lumen stories and dataset files
│   ├── api.py               # Stable Python facade: compare / validate / drift / studies
│   ├── resources.py         # Asset paths for a checkout or an installed wheel
│   ├── report.py            # JSON, Markdown, and self-contained offline HTML export
│   └── cli.py               # CLI entry point (`python3 -m diff_workbench`)
├── web/                     # The app page (index.html), viewer JS/CSS, homepage sample, samples/
├── fixtures/sdtm/           # Synthetic SDTM CSV fixtures for double-programming parity
├── fixtures/rules/          # Sample synthetic YAML rule packs (`--rules synthetic`)
├── fixtures/rules_lumen/    # Rule pack for Lumen story data (`--rules lumen`)
├── fixtures/studies/lumen/  # 7 Lumen story exports (demo studies, ~1.1 MB each)
├── fixtures/drift/          # Sample drift thresholds for data cuts
└── tests/                   # Test suite (+ run_tests.py: runs it without pytest)
```

## Individual commands

```bash
# synthetic data (+ a bundle parity report unless --data-only); --domains all adds every prepared domain
python3 -m diff_workbench demo --out-dir demo_output --subjects 24 --domains ADLB,ADEX

# validate a file, a folder or a Lumen story (contracts + optional YAML rules; --rules synthetic|lumen|PATH)
python3 -m diff_workbench validate candidate/adsl.csv --dataset ADSL --rules fixtures/rules
python3 -m diff_workbench validate candidate_folder/ --rules fixtures/rules --json out/contract.json \
  --html out/contract.html --md out/contract.md

# diff two files: single key (--key) or composite key (--keys / --key A,B,C / A+B+C)
python3 -m diff_workbench diff baseline/adsl.csv candidate/adsl.csv --key USUBJID --html out/adsl.html
python3 -m diff_workbench diff baseline/adlb.csv candidate/adlb.csv --dataset ADLB \
  --keys USUBJID,PARAMCD,AVISIT \
  --col-tol AVAL:rel=1e-5 --col-tol CHG:rel=1e-5 --col-tol PCHG:abs=1e-4 \
  --rules fixtures/rules/adlb.yaml --html out/adlb.html

# comparison settings (diff and parity): filter, missing / empty / zero treatment, columns
python3 -m diff_workbench diff baseline/adlb.csv candidate/adlb.csv --where 'PARAMCD in ("ALT", "CRP")' \
  --rel-tol 0.0001 --na-values "NA,.,N/A" --empty na --zero value --na-vs-na equal --exclude-columns LBSEQ

# folder parity; datasets not in --key-map use --keys, or else their spec's natural key
python3 -m diff_workbench parity baseline_dir/ candidate_dir/ \
  --key-map ADSL=USUBJID,ADAE=RECORD_ID,ADLB=USUBJID+PARAMCD+AVISIT \
  --col-tol ADTTE.AVAL:rel=1e-4 --col-tol ADLB.AVAL:rel=1e-5 \
  --rules fixtures/rules --html out/parity.html

# independent SDTM-to-ADSL double programming
python3 -m diff_workbench sdtm-parity fixtures/sdtm candidate/adsl.csv --html out/adsl_qc.html

# longitudinal drift across data cuts (folders of ADaM files or single dataset files, oldest first)
python3 -m diff_workbench demo --out-dir demo_output --data-only --cuts      # synthetic IA1/IA2/FINAL cuts
python3 -m diff_workbench drift demo_output/cuts/IA1 demo_output/cuts/IA2 demo_output/cuts/FINAL \
  --thresholds fixtures/drift/cut_thresholds.yaml --html out/drift.html

# Lumen study-story exports: what they contain, export as ADaM files, compare (see "Lumen study stories")
python3 -m diff_workbench lumen info fixtures/studies/lumen/*.html
python3 -m diff_workbench lumen export fixtures/studies/lumen/oncology.html --out adam/ --format xpt
python3 -m diff_workbench parity fixtures/studies/lumen/oncology.html other_story.html --html out/story.html

# machine-readable output: "--json -" prints the JSON report on stdout (the text summary goes to stderr)
python3 -m diff_workbench diff baseline/adsl.csv candidate/adsl.csv --json - | jq .verdict

# view reports over local HTTP, and run the tests without installing anything
python3 -m diff_workbench serve --open
python3 -m diff_workbench selftest
```

Every reporting command (`diff`, `validate`, `parity`, `drift`, and `sdtm-parity` without `--md`) writes `--json`, `--html` (self-contained single file) and/or `--md` reports; `--json -` writes the JSON to standard output. Exit codes:

- `0`: PASS or WARN;
- `1`: FAIL (`drift`: an error-level alert);
- `2`: usage or input error.

## Composite keys & numeric tolerances

```python
from diff_workbench import ColumnTolerance, diff_tables, generate_adlb_diff_scenario

base, cand = generate_adlb_diff_scenario()
res = diff_tables(
    base, cand,
    key_columns=["USUBJID", "PARAMCD", "AVISIT"],   # or key_column="USUBJID" (v1)
    tolerances={
        "AVAL": ColumnTolerance(rel_tol=1e-5),       # unset abs_tol inherits abs_tol=1e-9
        "PCHG": {"abs_tol": 1e-4},
    },
)
res.key_column                 # "USUBJID|PARAMCD|AVISIT" (display name)
res.key_columns                # ["USUBJID", "PARAMCD", "AVISIT"]
res.cell_diffs[0].key_values   # (("USUBJID", ...), ("PARAMCD", "CRP"), ("AVISIT", "WEEK 2 DAY 15"))
res.values_within_tolerance    # non-identical numbers judged equal
```

- **Keys:** `key_column` takes one column (v1 output unchanged) or a sequence. `key_columns=` is the explicit multi-column alias.
  - Composite key values render as `A|B|C`. A `|` or `\` inside a value is backslash-escaped, so distinct keys never collide.
  - Composite keys sort component-wise, with nulls first.
- **Null key components:** a null component next to non-null ones (e.g. a BDS record without `AVISIT`, an ADEX OVERALL record, an ADTR SUMDIAM record) is matched as a value.
  - A row whose key components are *all* null keeps v1's positional `__NULL_ROW_<row index>__` key.
- **Duplicate keys:** reported (verdict FAIL); the first occurrence is compared. Real BDS data can hold several records per window. Filter to `ANL01FL = "Y"` or extend the key with `ADT`/`LBSEQ`.
- **Tolerance rule:** equal when `|a - b| <= max(abs_tol, rel_tol * max(|a|, |b|))` (`math.isclose`). Defaults are `abs_tol=1e-9, rel_tol=0`.
  - A column with its own tolerance compares *numeric strings* numerically (untyped CSV). A number vs. a string stays `type_changed`.
  - Tolerances naming a column that is not in the data are listed as `unused_tolerance_columns`, making the verdict at least WARN.
- **Per-dataset tolerances:** in bundles, `--col-tol DATASET.COLUMN:...` (or `dataset_tolerances=`) scopes a tolerance to one dataset. This matters because `AVAL` means days in one dataset and U/L in another.
- **JSON payload:** new fields are additive (`key_columns`, `key_values`, `rel_tol`, `tolerances`, `within_tolerance`, `rules`), so `schema_version` stays `1.0`.

## YAML rule packs

Rule packs are plain YAML files; see `fixtures/rules/` for ten synthetic examples. Use `--rules` with a file or a folder; it is repeatable.

```yaml
name: ADLB BDS derivation checks
defaults:
  dataset: ADLB          # or datasets: [ADVS, ADEG]; omit to apply to every dataset
  severity: error        # error | warning | info
rules:
  - id: ADLB-CHG
    type: tolerance      # actual ~= expected within abs_tol / rel_tol
    where: AVISITN > 0
    actual: CHG
    expected: AVAL - BASE
    abs_tol: 1.0e-9
  - id: ADLB-ABLFL
    type: conditional    # when -> then (optional otherwise)
    when: AVISIT == "BASELINE"
    then: ABLFL == "Y"
    otherwise: ABLFL is None
  - id: ADLB-ADY
    type: cross_column   # row-level assertion across columns
    assert: ADY == study_day(ADT, TRTSDT)
  - id: DRIFT-ADLB-MEAN
    type: drift          # baseline vs candidate (diff / parity only)
    metric: mean         # row_count mean median std min max sum null_rate distinct_count category_share
    column: AVAL
    by: [PARAMCD]
    max_rel_change: 0.05 # and/or max_abs_change
```

Common options are `description`, `message`, `on_null` (`skip` | `fail` | `pass`), `max_failures`, `enabled` and `tags`. Unknown keys, bad expressions and duplicate ids are rejected when a pack is loaded.

**YAML support:** the parser handles YAML 1.2 block and flow collections, quoted, plain and block scalars, and comments. `Y`, `N`, `yes` and `no` stay strings, and `1e-5` is a float. Anchors, aliases, tags and multiple documents are rejected with a line number.

**Expressions** use Python syntax, but they are interpreted from a whitelisted AST (never `eval`'d).

- Available:
  - column names, plus `col("ODD NAME")`;
  - literals, arithmetic and comparisons (including chains);
  - `and`, `or`, `not`, `in`, `is None`, and `x if c else y`;
  - the functions `abs round min max len upper lower strip substr coalesce is_null not_null num text date days study_day isclose matches` (`substr(x, start[, length])` is 1-based like SAS/R).
- Null handling:
  - `==` / `!=` treat null as a value (`null == "Y"` is false).
  - Ordering comparisons and arithmetic return unknown on null; unknown rows are skipped unless `on_null` says otherwise.
  - `and` / `or` use three-valued logic.
  - Division by zero yields null.
  - Blank column values are null, but a literal `''` is a value.
- Numeric strings are compared and computed numerically; ISO dates compare correctly.

In `validate`, rule violations become contract issues (`rule:<id>`). In `diff` and `parity`, rules run on both sides plus drift; they drive the verdict and appear in the reports and the app's Contracts tab.

## Domain catalog

EX and LB are prepared as `ADEX` and `ADLB`, plus 15 more domains. Every prepared domain has:

- a bundled spec (`diff_workbench/data/<name>.json`, at least 40 variables);
- a deterministic zero-PII generator aligned to ADSL;
- its natural key, used by default in folder parity;
- a QC tolerance profile;
- rule packs;
- a baseline/candidate scenario.

Each scenario injects the following mutations:

- `G1`: a genuine value error (with derived columns re-derived);
- `G2`: a dropped record;
- `G3`: a re-windowed or added record;
- `G4`: a derivation error that only the rule pack explains;
- `N*`: expected noise, such as unit round trips or stored precision.

The expected diff is computed by an independent oracle. The tests assert that each tolerance profile absorbs *exactly* the noise, and that the rule packs pass on the baseline and flag exactly the injected derivation error.

| Dataset | Structure | Source | Natural key | QC tolerance profile | Rule packs |
| --- | --- | --- | --- | --- | --- |
| `ADSL` (homepage) | ADSL | DM/EX/DS/VS/SUPPDM | `USUBJID` | - | `adsl.yaml` |
| `ADAE` (homepage) | OCCDS | AE | `RECORD_ID` | - | `adae.yaml` |
| `ADLB` | BDS | LB | `USUBJID+PARAMCD+AVISIT` | `AVAL` rel 1e-05, `BASE` rel 1e-05, `CHG` rel 1e-05, `PCHG` abs 0.0001 | `adlb.yaml` |
| `ADEX` | BDS | EX | `USUBJID+PARCAT1+PARAMCD+AVISIT` | `AVAL` abs 0.01 | `adex.yaml` |
| `ADVS` | BDS | VS | `USUBJID+PARAMCD+AVISIT` | `AVAL` rel 1e-05, `BASE` rel 1e-05, `CHG` rel 1e-05, `PCHG` abs 0.0001 | `bds_findings.yaml` |
| `ADEG` | BDS | EG | `USUBJID+PARAMCD+AVISIT` | `AVAL` rel 1e-05, `BASE` rel 1e-05, `CHG` rel 1e-05, `PCHG` abs 0.0001 | `bds_findings.yaml` |
| `ADQS` | BDS | QS | `USUBJID+PARAMCD+AVISIT` | `PCHG` abs 0.0001 | `bds_findings.yaml` |
| `ADTR` | BDS | TR/TU | `USUBJID+PARAMCD+TRLNKID+AVISIT` | `AVAL` rel 1e-05, `BASE` rel 1e-05, `CHG` rel 1e-05, `PCHG` abs 0.0001 | `bds_findings.yaml` |
| `ADRS` | BDS | RS | `USUBJID+PARAMCD+AVISIT` | - | `adrs.yaml` |
| `ADTTE` | BDS-TTE | ADSL/ADRS | `USUBJID+PARAMCD` | `AVAL` rel 0.0001 | `tte.yaml` |
| `ADAETTE` | BDS-TTE | ADAE | `USUBJID+PARAMCD` | `AVAL` rel 0.001 | `tte.yaml` |
| `ADPC` | BDS | PC | `USUBJID+PARAMCD+AVISIT+ATPT` | `AVAL` rel 1e-05, `ARELTM` abs 0.001 | `pk.yaml` |
| `ADPP` | BDS | PP | `USUBJID+PARAMCD+AVISIT` | `AVAL` rel 1e-05 | `pk.yaml` |
| `ADCM` | OCCDS | CM | `USUBJID+CMSEQ` | - | `occds_events.yaml` |
| `ADMH` | OCCDS | MH | `USUBJID+MHSEQ` | - | `occds_events.yaml` |
| `ADDV` | OCCDS | DV | `USUBJID+DVSEQ` | - | `occds_events.yaml` |
| `ADPR` | OCCDS | PR | `USUBJID+PRSEQ` | - | `occds_events.yaml` |
| `ADHO` | OCCDS | HO | `USUBJID+HOSEQ` | - | `occds_events.yaml` |
| `ADCE` | OCCDS | CE | `USUBJID+CESEQ` | - | `occds_events.yaml` |

```python
from diff_workbench import build_domain_scenario, diff_tables

scn = build_domain_scenario("ADTR")            # baseline, candidate, key, tolerances, expectations
res = diff_tables(scn.baseline, scn.candidate, key_columns=scn.key_columns, tolerances=scn.tolerances)
assert {(c.key, c.column) for c in res.cell_diffs} == scn.expected_cells
```

## Longitudinal data-cut drift

`drift` compares two or more data cuts of the same study, oldest first, against the previous cut and against the first (reference) cut.

| Area | What is measured | Threshold metrics |
| --- | --- | --- |
| Cohort | subjects per cut; retained / new / lost subjects; newly discontinued (status column, default `EOSSTT`); attrition = (lost + newly discontinued) / previous subjects; subjects per `AVISIT` | `lost_subjects`, `lost_rate`, `attrition_rate`, `new_subjects`, `discontinued_new`, `row_count_rel_change` |
| Missing values | per-column null rate and its change | `null_rate`, `null_rate_delta` |
| Numeric | n, mean, SD, median, min/max/range, PSI (per group, e.g. per `PARAMCD`) | `mean_abs_change`, `mean_rel_change`, `sd_rel_change`, `median_rel_change`, `range_rel_change`, `psi` |
| Categorical | category shares, largest share change, total variation distance, PSI, new/lost categories | `category_shift`, `tvd`, `category_psi`, `new_categories`, `lost_categories` |

**PSI** is Σ (a − e) · ln(a / e). The bins are the reference cut's deciles, and empty bins get a share of 1e-4. As a rule of thumb, < 0.1 is stable, 0.1–0.25 is a moderate shift and > 0.25 is significant.

**Excluded from automatic alerts:**

- Identifier (`*SEQ`), date and high-cardinality text columns are not profiled.
- *Lifecycle* columns (`EOSSTT`, `TRTEDT`, `DTHFL`, …) change by design as follow-up matures. They are profiled, but only thresholds that name them explicitly raise alerts.

A thresholds file configures both profiling and alerts; see `fixtures/drift/cut_thresholds.yaml`:

```yaml
profile:
  status_column: EOSSTT
  discontinued_values: [DISCONTINUED]
  by: {ADLB: [PARAMCD]}           # numeric drift per lab parameter
defaults: {severity: warning, against: previous}   # or against: reference (first cut)
thresholds:
  - {id: COHORT-LOST, metric: lost_subjects, max: 0, severity: error}
  - {id: LAB-PSI, metric: psi, dataset: ADLB, column: AVAL, max: 0.25}
  - {id: ADSL-CODELIST, metric: lost_categories, dataset: ADSL, columns: [RACE], max: 0, severity: error}
```

Without `--thresholds`, built-in defaults apply: lost subjects, attrition > 20%, shrinking record counts, null-rate rises > 10 points, PSI > 0.25, and category shifts > 15 points.

`generate_synthetic_cuts()` builds three cuts (IA1, IA2, FINAL) of a 48-subject study. On top of the natural enrollment growth, it injects:

- one subject whose data is removed;
- 15% withdrawals;
- an ALT unit error in the FINAL transfer;
- lost CRP samples;
- a RACE codelist change.

The shipped thresholds raise exactly these alerts (`CUT_SCENARIO_ALERTS`), and the tests check that across seeds and cohort sizes.

## Lumen study stories (demo studies)

`fixtures/studies/lumen/` holds seven **Lumen "study story" exports**: `cardiology`, `immunology`,
`infectious_disease`, `metabolic`, `neurology`, `oncology` and `simulated-1500-patients` (`.html`,
~1.1 MB each; the `__MACOSX/` AppleDouble files of the upload were dropped). A story is one
self-contained page; its study data is embedded as JSON in
`<script type="application/json" id="lumen-story-data">`, in a compact columnar layout whose study,
variables and parameters match the `random.cdisc.data` demo study (study `AB12345`, arms
`A: Drug X`, `B: Placebo`, `C: Combination`; OS/PFS/EFS/CRSD, BESRSPI/INVET, ALT/CRP/IGA, ...).
`diff_workbench.lumen` reads it back into ADaM datasets:

| Dataset | From the story | Key |
| --- | --- | --- |
| ADSL | subjects: `ARM`/`ARMCD` (`A: Drug X` → `ARM A`), `ACTARM`/`ACTARMCD`, `SAFFL`/`ITTFL`, AGE, AGEGR1, SEX, RACE, COUNTRY, REGION1, STRATA1/2, BMRKR1/2, EOSSTT, DCSREAS, DTHFL | USUBJID |
| ADAE | adverse events: AEDECOD, AEBODSYS, AETOXGR (or AESEV), AESER, AEREL, AEACN (`DRUG WITHDRAWN`), ASTDY, AENDY; AESEQ numbers a subject's events | USUBJID + AESEQ |
| ADTTE | OS, PFS, EFS, CRSD: AVAL (days), `CNSR = 1 - event` | USUBJID + PARAMCD |
| ADRS | BESRSPI, INVET: AVALC, AVAL (category position), RSPFL | USUBJID + PARAMCD |
| ADLB / ADVS / ADEG | Lab / Vital sign / ECG measurements by visit: AVAL, BASE (AVAL at the baseline visit), CHG, ABLFL, ANRLO/ANRHI, ANRIND (LOW/NORMAL/HIGH) | USUBJID + PARAMCD + AVISIT |
| ADQS | questionnaire scores (no baseline visit in the story, so `BASE = AVAL - CHG`) | USUBJID + PARAMCD + AVISIT |

Story datasets are checked against **story contracts** (the columns, types and codelists the
story defines) instead of Zeal's much richer ADaM specs, and - unless `--no-default-rules` - against
the built-in rule pack `lumen` (`fixtures/rules_lumen/lumen_story.yaml`: ARMCD/AGEGR1/DCSREAS
derivations, AE day order, CNSR values, `CHG ≈ AVAL - BASE`, baseline records, ANRIND vs the
normal range, responder flags). All seven stories pass.

```bash
python3 -m diff_workbench lumen info fixtures/studies/lumen/*.html          # summary + identical-data check
python3 -m diff_workbench lumen export fixtures/studies/lumen/oncology.html --out adam/ --format csv|json|xpt
python3 -m diff_workbench validate fixtures/studies/lumen/oncology.html --html out/validate.html
python3 -m diff_workbench parity   fixtures/studies/lumen/oncology.html fixtures/studies/lumen/neurology.html
python3 -m diff_workbench diff     story_a.html story_b.html --dataset ADLB     # one dataset of two stories
python3 -m diff_workbench drift    cut1_story.html cut2_story.html              # stories as data cuts
```

Stories work everywhere a folder works: `parity`, `validate`, `drift`, the app's Data page (paths,
**Browse…** marks them "Lumen story", **Upload…** accepts them) and the Python API.

**Finding: the seven bundled exports embed the same data.** Their embedded study data is
byte-for-byte identical (`lumen info` prints one data fingerprint); they differ only in
`meta.setup` (`{"area": "cardiology"}`, …; `simulated-1500-patients` has
`{"area": "oncology", "source": "simulated", "patients": "1500"}` yet embeds the same 400
subjects). The therapeutic-area flavour is produced by Lumen's in-browser study engine, which
re-simulates patients from the profiles in `<script id="lumen-story-profiles">` when the page is
opened. That client-side data is not in the file, so it cannot be compared here. Hence the bundled
studies `LUMEN-CARDIOLOGY` … `LUMEN-SIMULATED-1500-PATIENTS` (each area story vs the oncology story)
**PASS** with zero differences, and **`LUMEN-ONCOLOGY-QC`** shows what a real QC finding looks like:
the oncology story vs a copy (written with `lumen.write_lumen_story`) with one AGEGR1 error, one ALT
value +0.5 U/L with an unchanged CHG, one missing adverse event, one flipped OS event, one missing
PULSE record and CRP noise of 1e-7 (relative) that the study's ADLB tolerance (1e-6) absorbs. The
comparison finds exactly these - and the rule pack flags the AGEGR1 and CHG derivations.

## The app: load, compare, explain

The app is `index.html` in the project root (the same page as `web/index.html`, which an installed package serves). It runs in two modes:

| Opened as | What you can do |
| --- | --- |
| `python3 -m diff_workbench serve --open` (recommended) | Everything: pick a study, browse local folders, upload files, set tolerance, filters and missing-value treatment, run comparisons and drift profiles, explore and export. |
| a file (`index.html`, or any generated `report.html`) | Read-only viewer: explore a report, import another report JSON, export JSON / CSV. |

**1 · Data**

- **Study:** pick a study from the library. Choosing one fills in its paths, keys, tolerances and rule packs.
- **Paths:** type or browse to a **folder** of datasets (ADaM `adsl.csv` …, SDTM `dm.xpt` …) or a **single file** for the baseline and the candidate. Files are read where they are; nothing is copied.
- **Upload:** **Upload…** copies files into a temporary session folder, which is deleted when the server stops.
- **Compare options:** optionally set the dataset, key columns (blank = automatic) and YAML rule packs.
- **Drift mode:** the **Data-cut drift** mode takes two or more cuts (oldest first) plus a thresholds file.

**2 · Settings**

- **Tolerance:** numbers are equal when they differ by at most **0.01 %** (relative, the standard) or by a small absolute amount for values near zero. You can also set per-column overrides (`AVAL = 0.5%`, `CHG = abs 0.01`, `ADTTE.AVAL = 0.1%`).
- **Filter condition:** for example `SAFFL == "Y" and PARAMCD in ("ALT", "CRP")`. **Check** validates it. Only matching rows are compared on both sides; datasets without those columns are compared in full, and the report says so.
- **Missing values:**
  - empty text is either missing or a value;
  - zero is either a number or treated as missing (`0 = NA`);
  - missing vs missing is either equal or a difference;
  - extra missing codes, e.g. `. , NA, N/A`.

  Values that match *only* because of these choices are counted and shown.
- **Columns:** leave columns out of the comparison. Options: contract checks, YAML rules, and reading numbers in files that have no bundled spec.

**3 · Results**

- **Clickable blocks:** every block, row and alert opens a detail page. Each page explains in plain words what happened and lists where the mismatches are: per key component (e.g. by PARAMCD / AVISIT), per variable, and record by record side by side. Back closes it.
- **Tables:** composite keys show as one column per key part. Variables carry tolerance badges (tolerance used, values equal only within tolerance, matches via the missing-value rule, largest Δ). A **Columns** dropdown selects or deselects the columns shown.
- **Tabs:** Rules (YAML findings with examples), Contracts, Column Profiles, and Cut Drift (alerts, cohort bars, mean trends with sparklines, category shares, missing-value bars).
- **Export / Import JSON** saves or reloads the full report, including the settings used. **Export CSV** saves the cell differences.

When the app is opened on the bundled sample (synthetic STUDY-001: ADSL + ADAE plus a data-cut drift), a banner says so and links to the Data page. The other 17 synthetic domains can be added with **+ Add domain**.

### Study library

`serve` lists these bundled example studies:

| Study | Data |
| --- | --- |
| `ZEAL-001-SDTM-QC` | The bundled SDTM study (`fixtures/sdtm`, 400 subjects): ADSL derived independently from SDTM vs a production ADSL with one injected error |
| `STUDY-001-TRANSFER` | Synthetic ADaM transfer, 19 datasets, with injected differences |
| `STUDY-001-CUTS` | Synthetic data cuts IA1 → IA2 → FINAL with injected drift |
| `LUMEN-ONCOLOGY-QC` | The oncology Lumen story vs a copy with known injected differences (see below) |
| `LUMEN-<AREA>` (6) | The oncology story vs the cardiology, immunology, infectious_disease, metabolic, neurology and simulated-1500-patients stories: **PASS**, the embedded data is identical |

Add your own studies with `serve --studies DIR`. Each sub-folder of `DIR` is a study:

- a study folder either holds `baseline/` + `candidate/` sub-folders (and/or `cuts/<label>/`), or a `study.json` manifest like this:

```json
{
  "title": "ABC-123 ADaM re-run",
  "baseline": "adam_2024_06", "candidate": "adam_2024_09",
  "key_map": {"ADLB": ["USUBJID", "PARAMCD", "AVISIT"]},
  "tolerances": {"ADLB": {"AVAL": {"rel_tol": 1e-5}}},
  "rules": ["rules"],
  "cuts": ["cuts/IA1", "cuts/IA2", "cuts/FINAL"], "thresholds": "drift_thresholds.yaml"
}
```

### Formats, scale and what the app loads

- **Inputs:** CSV, TSV, JSON, NDJSON, **SAS XPORT v5 (`.xpt`)** and **Lumen story exports (`.html`)**, which hold a whole study and are read as eight ADaM datasets. The XPT reader is pure standard library: IBM floats, SAS missing values `.`/`.A`–`.Z`, and date/datetime formats become ISO text. Folders of SDTM domains load too.
- **Automatic keys:**
  - ADaM datasets use their spec's natural key;
  - SDTM domains use `USUBJID + --SEQ`;
  - SUPP-- datasets use `USUBJID + IDVAR + IDVARVAL + QNAM`.
- **Parquet is not supported.** Reading it needs compression codecs (Snappy/Zstd) and Thrift decoding that the standard library does not provide, so it would break the zero-dependency design. Export to XPT or CSV instead.
- **What the browser loads:** a **report**, never the datasets. It contains counts, per-variable summaries, profiles and capped detail lists: at most 5,000 cell differences and 2,000 records per dataset, with exact totals and a "listed N of M" note.
- **Memory:** the engine holds the datasets being compared in memory. That suits typical SDTM/ADaM study sizes (up to millions of rows), but not a 100 GB dataset set.

## Integrating with Zeal (Python, CLI, HTTP, R)

The workbench installs as a regular package; the web app, rule packs, SDTM fixtures and Lumen
stories ship inside it (`diff_workbench/_web`, `diff_workbench/_fixtures`; `diff_workbench.resources`
finds them in a checkout or an installed wheel). Still zero runtime dependencies.

```bash
pip install ./zeal-diff-workbench        # or build a wheel: pip wheel ./zeal-diff-workbench --no-deps
zeal-diff quickstart                     # the console script = python3 -m diff_workbench
zeal-diff serve --open                   # serves the packaged app (web/index.html) + local engine
```

**Python API** (`diff_workbench.api`, versioned by `api.API_VERSION`; defaults match the CLI, i.e.
strict equality `abs_tol=1e-9, rel_tol=0`):

```python
from diff_workbench import api

res = api.compare("adam_v1/", "adam_v2/",                       # folders, Lumen stories, files or {name: DatasetTable}
                  key_map={"ADLB": "USUBJID+PARAMCD+AVISIT"},
                  tolerances={"ADLB.AVAL": {"rel_tol": 1e-6}, "CHG": {"abs_tol": 1e-4}},
                  rules="synthetic", where='SAFFL == "Y"')
res.verdict                      # "PASS" | "WARN" | "FAIL"
res.payload["summary"]           # the viewer JSON payload (also res.to_json())
res.write_html("parity.html")    # self-contained offline report; write_json / write_markdown too

api.validate("fixtures/studies/lumen/oncology.html")             # contracts + the lumen rule pack
api.drift(["cuts/IA1", "cuts/IA2", "cuts/FINAL"], thresholds="fixtures/drift/cut_thresholds.yaml")
api.load_study("story.html").datasets["ADSL"]                     # DatasetTable objects
api.list_studies(); api.run_study("LUMEN-ONCOLOGY-QC")            # the app's study library (app settings)
```

**CLI as a subprocess:** `--json -` writes exactly one JSON document to stdout (human-readable text
goes to stderr); exit code 0 = PASS/WARN, 1 = FAIL, 2 = usage/input error.

**HTTP API** (`serve`; local only: binds 127.0.0.1, accepts only local `Host` headers and requires the
header `X-ZDW: 1`, which also blocks cross-site calls from other web pages):

| Endpoint | Body / query | Answer |
| --- | --- | --- |
| `GET /api/health` | | `{"ok": true, "version", "defaults", "formats", "upload_formats", "inputs"}` (`serve --no-api`: `{"ok": false}`) |
| `GET /api/studies` | | `{"studies": [...], "problems": [...]}` |
| `GET /api/browse?path=DIR` | | folders, data files and Lumen stories under DIR |
| `POST /api/upload?session=S&slot=baseline\|candidate\|cutN&name=F` | raw file bytes | `{"path": ...}` to use as baseline / candidate / cut |
| `POST /api/check-filter` | `{"expression": "SAFFL == \"Y\""}` | `{"ok": true, "columns": ["SAFFL"]}` or `{"ok": false, "error"}` |
| `POST /api/compare` | see below | the viewer payload (`verdict`, `summary`, `datasets`, `metadata`) |
| `POST /api/drift` | `{"cuts": [...], "labels": [...], "thresholds": "...", "datasets": [...]}` or `{"study": ID}` | drift payload (`report_kind: "cut_drift"`) |

```json
POST /api/compare
{"baseline": "/data/adam_v1", "candidate": "/data/story_v2.html", "dataset": "ADLB",
 "keys": ["USUBJID", "PARAMCD", "AVISIT"], "rules": ["lumen"],
 "settings": {"rel_tol_percent": 0.01, "abs_tol": 1e-9, "filter": "AVISITN > 0",
              "null_policy": {"empty": "na", "zero": "value", "na_vs_na": "equal", "na_values": [".", "NA"]},
              "exclude_columns": ["LBSEQ"], "column_tolerances": {"AVAL": {"rel_tol": 1e-5}},
              "dataset_tolerances": {"ADTTE": {"AVAL": {"abs_tol": 0.01}}}}}
```

Note the app's standard tolerance is **0.01 % relative**, while the CLI and the Python API default
to strict equality (`--tol 1e-9`, `--rel-tol 0`) - pass the tolerance you want explicitly when
results must match across entry points.

**R** (not tested here - no R installation was available): call the CLI and read its JSON, or use
the Python API through `reticulate`.

```r
out <- system2("python3", c("-m", "diff_workbench", "parity", "adam_v1", "adam_v2", "--json", "-"),
               stdout = TRUE, stderr = FALSE)
report <- jsonlite::fromJSON(paste(out, collapse = "\n"), simplifyVector = FALSE)
report$verdict; report$summary$total_cell_diffs

api <- reticulate::import("diff_workbench.api")
res <- api$compare("adam_v1", "adam_v2", tolerances = list("ADLB.AVAL" = list(rel_tol = 1e-6)))
res$verdict; res$write_html("parity.html")
```

## Running Tests

```bash
python3 -m diff_workbench selftest       # no installation needed; uses pytest when available
```

See [Running the tests](#running-the-tests-no-installation-needed) for options. The JavaScript tests run when Node.js is installed. The YAML differential tests run when PyYAML is installed (test-only; the package never imports it). `tests/test_packaging.py` builds a wheel and installs it into a fresh virtual environment when `setuptools` is available.

**Browser tests** (`tests/test_ui_playwright.py`) drive the app and every kind of CLI-exported report
in headless Chromium: dataset pills, tabs, filters and search, the `/` and Escape keys, theme, CSV /
JSON export downloads, JSON import, detail drawers with Back, the column chooser, rules, cut drift,
lazily loaded domains, the Data page (studies, compare, drift, browse, upload) and Settings page
(filter check, tolerances, missing values, apply, reset) against a local engine, and offline
`file://` reports. Every page must produce **no console error** and **no request leaving the
machine**. They need the `playwright` package and a Chromium:

```bash
pip install pytest playwright
python -m playwright install chromium               # Playwright's own browser, or ...
export ZDW_CHROMIUM=/usr/bin/chromium               # ... any local Chromium / Chrome executable
python -m pytest tests/test_ui_playwright.py -q
```

Without a usable browser these tests are skipped with the instructions above.

## License

MIT License — see [LICENSE](LICENSE).
