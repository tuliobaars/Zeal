# Development, CLI Reference & Repository Layout

## CLI Reference

```sh
# Server & Suite
python3 -m zeal serve                              # http://127.0.0.1:8765/ (all views + /sdtm, /diff, /protocols)
python3 -m zeal serve --study oncology             # launch with a sample study (--source synthetic|parquet|files, --data-dir)
python3 -m zeal serve --cert cert.pem --key key.pem  # serve over HTTPS (marks session cookies Secure)

# Companion Suite CLIs
python3 -m zeal sdtm --help                        # SDTM Studio CLI (raw EDC -> 19 SDTM domains, conformance, offline HTML)
python3 -m zeal diff --help                        # Diff Workbench CLI (ADaM parity, contracts, data-cut drift, Lumen stories)
python3 -m zeal protocols --help                   # Protocols & QC Tracker CLI (protocols, specs, deliverables, audit trail)

# ADaM Pipelines, QC & TLG Engine
python3 -m zeal build                              # build ADSL, ADAE, ADLB from fixtures/sdtm into build/ + QC compare
python3 -m zeal qc                                 # compare production ADaM vs. independent QC per dataset
python3 -m zeal tlg AET02                          # run a TLG template via Zeal's interpreter (--python for Python output)
python3 -m zeal ard my_table.R                     # translate an rtables program or TLG ID (e.g. AET02) to {cards}
python3 -m zeal templates-py                       # export every template as a Python script to zeal/library/templates_py/

# Offline Bundle, Demo & Admin
python3 -m zeal offline                            # build standalone index.html (--tracker zeal.db|x.json|none)
python3 -m zeal demo [--reset]                     # seed demo team: 6 accounts (password: zeal-demo), 20 rows, 6 weeks history
npm run demo                                       # capture demo screenshots and rebuild demo.html
python3 -m zeal admin create ada --role admin      # create first administrator from CLI
python3 -m zeal admin list | reset NAME | role NAME lead | access login|open
```

---

## Testing, Coverage & Submission

Requires **Python 3.9+** (macOS system Python 3.9 supported) and optionally **Node 18+** for Playwright browser tests.

```sh
python3 -m venv .venv && . .venv/bin/activate      # recommended on managed Python installs
python3 -m pip install -r requirements.txt         # pandas, numpy, scipy, statsmodels, matplotlib, pyarrow, openpyxl, jsonschema, pyreadstat, pytest

python3 -m pytest -q                               # full Python test suite
python3 -m pytest tests/test_adam.py               # ADaM derivations, data contract & independent QC diff (ADSL, ADAE, ADLB)

npm install && npx playwright install chromium     # browser tests (optional)
npm test                                           # build, pytest, and Playwright end-to-end tests
npm run coverage:py                                # Python line coverage (>= 88%, including CLI commands)
npm run coverage:js                                # browser JS coverage of www/*.js (>= 65%)
npm run submission                                 # package & verify ../submission (<= 50 MB total, < 10 MB per file)
```

---

## Repository Layout

| Path | Purpose |
|---|---|
| `zeal/` | Core Python package: ADaM derivations (`adam.py`, `adae.py`, `adlb.py`, `adam.tidy_sdtm`), independent QC (`qc.py`), graph runtime (`graph.py`), HTTP host & shell (`host.py`, `shell.py`, `appframe.py`, `app.py`), data pipeline (`ingest.py`, `preprocess.py`, `pipeline.py`, `appdata.py`, `data_source.py`, `studies.py`, `contract.py`, `options.py`), exports (`export.py`, `offline.py`), ARDs (`ard.py`), theme (`theme.py`), templates (`templates.py`, `pipelines.py`), team & tracker (`accounts.py`, `tracker.py`, `team.py`), demo seeding (`demo.py`, `demo_page.py`) |
| `zeal/tlg/` | Pure-Python TLG runtime: R-syntax interpreter over NumPy, package function shims (`lib/`), stats/tables/listings/graphs, dataset loader (`data.py`, `io.py`), Python API & template exporter (`api.py`, `pyexport.py`, `templates_py.py`) |
| `zeal/r/` | R syntax parser, deparser, and AST/graph converter powering bidirectional canvas ↔ R code editing |
| `zeal/codegen/` | 4-language live Code Deck generator: R v1 (`tern`), R v2.0 (`{cards}`), SAS, and Python |
| `zeal/library/` | Declarative block registry, TLG templates (`templates_py/`), 33 FDA Cardinal templates, sample studies, and data contracts |
| `packages/` | In-process suite apps mounted by `zeal serve`: `zeal_sdtm` (`/sdtm`), `diff_workbench` (`/diff`), and `protocol_tracker` (`/protocols`) |
| `www/` | Front-end assets: block editor (`zeal_editor.*`), board, shell & Jump bar (`zeal_shell.*`), app views (`zeal_app.*`, `zeal_pages.js`), output tools (`zeal_tools.js`), team & tracker (`zeal_team.*`, `zeal_tracker.js`, `zeal_dashboard.js`, `zeal_local.js`), ARD engine, offline stand-in, highlighting, tutorial, and Zeal theme (`zeal_look.css`) |
| `tests/` | Pytest & Playwright suites; [USE_CASES.md](../tests/USE_CASES.md) (verified by `tests/test_use_cases.py`); `tests/r_suite/` (230 ported R tests mapped in [MAPPING.md](../tests/r_suite/MAPPING.md)); `tests/golden/` reference outputs |
| `tools/` | `py39_check.py`, `r_suite_mapping.py`, `demo.js`, `demo_shots.js`, `js_coverage.js`, `make_submission.py` |
| [report.md](../report.md) | Engineering report: what was built, verified findings, and remaining items |
