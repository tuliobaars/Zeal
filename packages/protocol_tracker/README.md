# Zeal Protocol & Deliverable Tracker (v1)

An offline-first, SQLite-backed (optionally PostgreSQL 16) clinical study protocol, TLG template catalog, deliverable workflow, and specification metadata tracker built with **pure Python 3.11+ standard library** (`sqlite3`, `http.server`, `argparse`) and **vanilla JS/HTML/CSS** preserving Zeal's design tokens and visual language.

## Features (v1)

- **Study & Protocol Registry (`protocol_tracker/studies.py`)**: Register clinical studies with protocol versions, therapeutic areas, phases, treatment arms, target enrollment, and delivery milestones—either manually or from 6 bundled synthetic therapeutic profiles (`oncology`, `cardiology`, `neurology`, `immunology`, `infectious_disease`, `metabolic`).
- **Offline TLG Template Catalog (`protocol_tracker/catalog.py`)**: Browse and filter 186 bundled offline templates across the TLG Catalog, Cardinal FDA tables/figures, ADaM Pipelines, and SDTM-to-Output Flows by topic, output type, required CDISC dataset, source catalog, featured flag, ARD readiness, or keyword search. Register custom templates into SQLite.
- **Deliverable Workflow & Audit History (`protocol_tracker/deliverables.py`)**: Track study deliverables with validated status transitions (`Not started` → `In progress` → `Ready for QC` → `In QC` → `QC issues` / `Done` / `Blocked`), owner placeholders, milestones, due dates, soft delete/restore, spreadsheet-style CSV/TSV import & export, and field-level audit trails.
- **Specification Linkage & Validation (`protocol_tracker/specs.py`)**: Attach structured `DeliverableSpec` metadata (population, filter expression, CDISC datasets, key variables, analysis method, shell reference, footnotes, ARD flag), validate readiness scores (0–100) against CDISC rules and catalog expectations, and generate study traceability matrices.
- **Deterministic Synthetic Seeding (`protocol_tracker/seed.py`)**: Populate reproducible demo studies, milestones, deliverables, specs, and historical transition events using Python's `random.Random(seed)`.
- **Static Export & Local Offline UI (`protocol_tracker/exporter.py`, `protocol_tracker/server.py`, `web/`)**:
  - Export JSON snapshots, CSV tables, or a 100% self-contained single-file offline HTML bundle.
  - Serve the interactive frontend locally on `127.0.0.1` with live SQLite REST API (`/api/*`), light/dark Zeal theme tokens, interactive deliverable spreadsheet, TLG catalog browser, spec inspector, and SVG dashboard charts.

## Quick Start

Zero third-party Python packages are required at runtime (Python 3.11+ stdlib only). One command sets everything up:

```bash
python3 -m protocol_tracker quickstart
```

This creates `tracker.db`, loads the 186-template TLG catalog, seeds three demo studies (only if the database is empty, so existing work is never touched), prints a per-study summary (outputs, % done, late, in QC, spec readiness), writes a self-contained `tracker.html`, and serves the UI at http://127.0.0.1:8765. Options: `--open` (launch a browser), `--no-serve` (prepare and export only), `--port 0` (any free port), `--out FILE`. After `pip install .` the same command is available as `protocol-tracker quickstart`.

Explore individual features from another terminal:

```bash
python3 -m protocol_tracker catalog list --dataset ADAE --limit 10
python3 -m protocol_tracker deliverables list --study ACME-ONC-301
python3 -m protocol_tracker specs validate --study ACME-ONC-301
python3 -m protocol_tracker export --format html --out tracker.html
python3 -m protocol_tracker protocol import protocol_tracker/data/synthetic/acme_onc_402_protocol_v1.docx
```

## Protocol & SAP Import

`protocol_tracker/protocol_parser.py` reads Protocols and Statistical Analysis Plans from **Markdown (`.md`) or Word (`.docx`)** using only the standard library, and `protocol_tracker/protocol_import.py` applies them to the tracker.

```bash
python3 -m protocol_tracker protocol parse  sap_v2.docx            # show what is extracted (no database access)
python3 -m protocol_tracker protocol import protocol_v1.md --dry-run
python3 -m protocol_tracker protocol import protocol_v1.md         # creates/updates study, arms, milestones
python3 -m protocol_tracker protocol import sap_v1.docx            # creates/updates deliverables + specs
```

- **Extracted:** study metadata (protocol number, title, version, date, phase, sponsor, area, indication, product, design, enrollment, randomization), arms, primary/secondary/exploratory endpoints, milestones, analysis populations (flags become filters such as `ITTFL == "Y"`), CDISC datasets, and TLG shells (output ID, title, type, catalog template, population, datasets, milestone, method, shell, footnotes). Headings are matched by meaning ("9.1 Analysis Populations", "Analysis Sets"), and both tables and bullet lists are understood. Anything that cannot be read becomes a warning, not an error.
- **Import guarantees:** atomic (all or nothing); `--dry-run` performs the import and rolls it back, so the preview is exact; idempotent (re-importing the same document changes nothing); non-destructive (outputs missing from a newer SAP are reported, never deleted; status, owners and QC assignments are never changed); version-aware (an older protocol/SAP is refused unless `--force`). A SAP never rewrites study metadata, and each import is recorded in the audit log with the document's SHA-256.
- **Word support:** heading styles are recognized by name or outline level (so localized Word works), plus tracked changes (insertions kept, deletions dropped), content controls, and merged table cells. DOCX files are size-limited and DOCTYPE/entity declarations are rejected. Legacy `.doc` and PDF files are refused with a clear message.
- **API:** `POST /api/protocols/parse` and `POST /api/protocols/import` with `{"filename", "content"}` (Markdown text) or `{"filename", "content_base64"}` (e.g. `.docx`), plus `dry_run`, `force`, `study_code`, `actor` for import.
- **Synthetic documents:** see [Synthetic Data](#synthetic-data). In the UI, the import dialog has a **bundled synthetic examples** picker, and the Protocols view lists every document for download.

## Protocol Versioning & Impact Flags

Every import stores a **snapshot** of the parsed document (`protocol_versions` table). When a new version of a study's protocol or SAP is imported, it is **diffed** against the previous snapshot (`protocol_tracker/protocol_diff.py`), and every change is **classified** by its impact on tracked deliverables. The deliverables it reaches get **flags**:

| Flag | Raised when | Resolves automatically |
|---|---|---|
| `stale` | content changed (population, datasets, template, type, method, title, footnotes, arms) and work has started | when the output is handed to QC (Ready for QC / In QC / Done) |
| `reqc` | content changed and the output had already reached Ready for QC, In QC or Done | at Done (QC sign-off) |
| `schedule` | a linked milestone moved or was removed, and the output is not Done | at Done |
| `removed` | the output is no longer in the new SAP (or was renumbered) | when the deliverable is retired (deleted) |

Workflow status is never changed by an import. Flags are advisory, audited, can be resolved manually with a note, and a later amendment merges into an open flag instead of duplicating it. The diff matches items by natural key and then by fallbacks, so renumbered outputs and reworded endpoints show up as *modified*. It also compares semantically: "ITT" and "Intent-to-Treat Population" count as the same population, and dataset order doesn't matter. The full rule table is in the `protocol_diff.py` docstring.

```bash
python3 -m protocol_tracker protocol import protocol_v2.docx --dry-run   # previews diff, impact and flags
python3 -m protocol_tracker protocol versions --study ACME-ONC-402
python3 -m protocol_tracker protocol diff --study ACME-ONC-402 --type sap [--from 1.0 --to 2.0]
python3 -m protocol_tracker protocol diff old_protocol.md new_protocol.docx     # two files, no database
python3 -m protocol_tracker flags list --study ACME-ONC-402 [--type reqc] [--status all]
python3 -m protocol_tracker flags resolve 12 13 --note "Reviewed: no change to output"
```

API: `GET /api/studies/{code}/protocol-versions[/{id}]`, `GET /api/studies/{code}/protocol-diff?type=sap&from=&to=`, `POST /api/protocols/diff` (`{"old": doc, "new": doc}`), `GET /api/studies/{code}/flags?status=&type=`, `GET /api/deliverables/{id}/flags`, `POST /api/flags/resolve` (`{"ids": [...], "note"}`). Deliverable detail responses include their open `flags`, and the dashboard includes open-flag counts.

## Synthetic Data

All synthetic (fictitious) files live in one place: **`protocol_tracker/data/synthetic/`** (see its `README.md`). They ship with the package and are reachable from code via `protocol_tracker.synthetic`:

- `study_profiles.json`: the 6 demo study profiles used by `seed` / `quickstart`
- `acme_onc_402_{protocol,sap}_v{1,2}.{md,docx}`: a Protocol and SAP with a realistic amendment (new arm, larger sample size, new endpoint and population, moved milestones, outputs added, retitled and dropped)
- `build_docx.py`: regenerates the Word files from the Markdown sources with pandoc and LibreOffice (two independent producers)

Easy access for testing, without digging into the package:

```bash
python3 -m protocol_tracker synthetic list              # the 8 documents, in recommended import order
python3 -m protocol_tracker synthetic export ./examples # copy them anywhere (no database needed)
python3 -m protocol_tracker synthetic load --upto v1    # import protocol v1 + SAP v1, then import v2 yourself
python3 -m protocol_tracker synthetic load              # import v1 and v2 (Markdown; --format docx for Word)
```

API: `GET /api/synthetic` (list) and `GET /api/synthetic/{name}` (download; a strict allowlist of the 8 documents).

## Integrating with the Main Zeal Program

The tracker already speaks Zeal's design language: the same generated tokens (`zeal_tokens.css` from `python -m zeal theme`), the `data-zl-theme` attribute, the shared `zeal:theme` storage key (dark mode follows Zeal), and Zeal's team role names. `protocol_tracker/zeal_plugin.py` and `protocol_tracker/wsgi.py` add what a host needs to run it in-process:

```python
from protocol_tracker import zeal_plugin

tracker = zeal_plugin.create_zeal_app(
    "protocol_tracker.db",                                   # or a postgresql:// URI (schema=...)
    get_user=lambda environ: zeal_session_user(environ),     # Zeal's authenticated user -> single sign-on
    get_roles=lambda username: zeal_roles_of(username),      # Zeal roles, mapped on first sight
)
# Mount `tracker` at zeal_plugin.PLUGIN["mount"] ("/protocols") with any WSGI dispatcher,
# add PLUGIN["nav"] to Zeal's navigation, and optionally:
zeal_plugin.subscribe(db, lambda event: zeal_notify(event))  # committed status/QC/flag events
```

- **Mounting:** a WSGI app that works under any prefix (the UI uses relative URLs). The host's routes are untouched. For standalone use, run `gunicorn protocol_tracker.wsgi:application` with `PROTOCOL_TRACKER_DB`.
- **Single sign-on:** Zeal's user is passed in-process (never read from client headers, so it cannot be spoofed).
  - With `get_user` set, requests without a Zeal session get 401, and tracker bearer tokens cannot bypass the host login.
  - Role mapping: admin/lead → `lead`, programmer → `programmer`, validator/qc → `validator`, viewer → `viewer` (read-only).
  - Unmapped Zeal users are refused.
- **Embed mode:** Zeal renders the brand, theme toggle and login. The tracker shows the signed-in user "via host".
- **Events:** listeners fire only after a transaction commits; dry runs and rolled-back work never notify.
- **Discovery:** `pyproject.toml` publishes a `zeal.plugins` entry point (`protocol_tracker.zeal_plugin:plugin`). That group name is a proposal: point Zeal's plugin loader at it, or import `zeal_plugin` directly.

`tests/test_integration.py` mounts the tracker under `/protocols` inside a stand-in Zeal host (its own cookie session) and runs the full flow through it. `test_ui_playwright.py` also does this in a browser.


## Multi-User QC Sign-Off

Out of the box the tracker is **single-user** (the v1 behaviour: no accounts, free-text actor). Creating the first lead switches it to **multi-user mode**, which cannot be switched off again:

```bash
python3 -m protocol_tracker users bootstrap --username lead@example.com          # asks for a password
export PROTOCOL_TRACKER_USER=lead@example.com                                   # password via prompt or
python3 -m protocol_tracker users add prog-01@example.com --roles programmer    #   $PROTOCOL_TRACKER_PASSWORD
python3 -m protocol_tracker users add qc-01@example.com --roles validator
```

Or use **Enable multi-user…** in the web UI header.

| Role | Can |
|---|---|
| `lead` | studies, milestones, catalog, protocol imports, deliverable creation/deletion, owner & validator assignment, users |
| `programmer` | edit and spec the deliverables they own, move them along (In progress / Blocked), sign and submit for QC, resolve findings |
| `validator` | for deliverables they are the assigned QC owner of: start QC, checklist, findings, reject, approve |
| `viewer` | read everything, change nothing (mirrors Zeal's viewer role) |

**Workflow:**
1. The owner runs `qc submit`, which records a programmer e-signature and moves the output to Ready for QC.
2. The assigned validator runs `qc start`; this creates a checklist for the deliverable type and QC level and moves it to In QC.
3. The validator records checklist results (`qc check`) and raises findings (`qc finding`).
4. The output then either goes back to the programmer (`qc reject`, which moves it to QC issues; the owner resolves findings, the validator verifies them), or the validator runs `qc approve`, which records the second signature and marks it Done.

**Controls** are enforced in the domain layer, so the API, CLI, CSV import and protocol import are all covered:
- **Separation of duties:**
  - the validator must hold the validator role and be the assigned QC owner;
  - the validator can be neither the owner nor the programmer who signed;
  - a lead cannot assign one person to both roles.
- **Dual-signature gate for Done:**
  - Ready for QC, In QC, QC issues and Done are reachable *only* through the sign-off workflow (no direct status changes, no `force`, no CSV/API shortcut);
  - `approve` needs a valid programmer signature for the current cycle, unchanged content (the signature covers a hash of the deliverable and its spec), every checklist item passed or N/A, every finding closed, and no open `stale` impact flag.
- **Authentication:**
  - PBKDF2-SHA256 passwords; API bearer sessions stored only as hashes, with a 12 h expiry;
  - lockout after 5 failed attempts;
  - a body `actor` or CLI `--actor` naming someone else is rejected;
  - a loopback-bound server refuses non-loopback `Host` headers (DNS-rebinding protection);
  - demo seeding is refused in multi-user mode.
- **Audit:** logins and failed logins, access denials, user changes, signatures, checklist results, findings and every status change are recorded in the audit log.

Threat model: these are procedural controls and attribution for a local tool. Anyone who can write the SQLite file, or who holds the PostgreSQL credentials, can bypass them, so protect the database accordingly.

## Web UI

The offline UI (`python3 -m protocol_tracker serve`) adds:
- **Protocols & Flags**:
  - import a Protocol/SAP (.md/.docx) with a mandatory dry-run preview;
  - stored versions;
  - a v1-vs-v2 **diff viewer** (sections, semantic levels, day shifts, impact on deliverables);
  - open impact flags with audited resolution.
- **Actor switcher** (header): enable multi-user mode, sign in (several local actors per tab, in `sessionStorage`), switch actor, manage users, change password.
- **QC Sign-Off panel** in the deliverable drawer:
  - signatures and the checklist;
  - findings (raise / resolve / verify / reopen);
  - gate blockers;
  - role-aware actions (submit, start, approve & sign, reject);
  - lead assignment of owner and validator.

The static export (`export --format html`) stays a single self-contained file: it includes versions, the latest diffs, flags and signatures read-only, and makes no network requests.

## Storage Backends

The tracker runs on a pluggable storage layer (`protocol_tracker/storage/`). SQLite remains the zero-dependency default; PostgreSQL 16+ is optional.

| Backend | Target | Requirements |
|---|---|---|
| `sqlite` (default) | file path or `:memory:` | Python stdlib only |
| `postgres` | `postgresql://` URI or libpq `key=value` DSN | PostgreSQL ≥ 16, UTF8 database, `pip install 'zeal-protocol-tracker[postgres]'` |

```bash
# Backend is inferred from --db (postgresql:// => postgres); --pg-schema isolates a tracker in its own schema
python3 -m protocol_tracker --db postgresql://tracker@dbhost/tracker --pg-schema acme seed
# Keep credentials out of the process list: use PGPASSWORD / ~/.pgpass, or the env var default for --db
export PROTOCOL_TRACKER_DB=postgresql://tracker@dbhost/tracker
python3 -m protocol_tracker --pg-schema acme serve
```

```python
from protocol_tracker import TrackerDatabase
db = TrackerDatabase("tracker.db")                                           # SQLite
db = TrackerDatabase("postgresql://tracker@dbhost/tracker", schema="acme")   # PostgreSQL 16
```

**Behavioural parity.** Domain modules issue one portable SQL dialect (`?` placeholders, `LOWER(col) = LOWER(?)` for case-insensitive matches, `db.insert()` instead of `lastrowid`). The PostgreSQL adapter translates it and keeps SQLite semantics: `TEXT COLLATE "C"` columns (byte-order sorting), ASCII-only case folding, `DOUBLE PRECISION` for SQLite `REAL`, a case-insensitive unique index on `studies.study_code`, and an advisory lock per transaction that serializes writers like SQLite `BEGIN IMMEDIATE`. Nested `db.tx()` blocks map to savepoints on both backends. One difference to know about: in PostgreSQL a failed statement aborts the enclosing transaction. To recover from an expected database error, wrap it in a nested `db.tx()` rather than catching it inside the outer block.

**Schema migrations.** `protocol_tracker/storage/migrations.py` holds versioned migrations with per-dialect DDL (or callables) and `before`/`after` hooks. Pending migrations run atomically on open. Concurrent openers are serialized, and a database whose schema is newer than the installed code is refused. Built-in versions: **1** is the v1 baseline; **2** adds `protocol_versions` and `deliverable_flags`; **3** adds `users`, `auth_sessions`, `qc_signoffs`, `qc_checklist_items` and `qc_findings`. Existing v1 databases (SQLite or PostgreSQL) are upgraded in place the first time they are opened, and their data is untouched. To extend the schema, register the next version, e.g. `Migration(version=4, ..., steps={"sqlite": ..., "postgres": ...})`, on `DEFAULT_MIGRATIONS` (or on a `.copy()` passed as `TrackerDatabase(..., migrations=...)`).

## Verify Everything

One command runs the whole suite once and reports the acceptance checklist:

```bash
python3 scripts/verify.py                 # add --coverage for line+branch coverage
PROTOCOL_TRACKER_TEST_PG_DSN=postgresql://postgres@127.0.0.1:5432/tracker_test python3 scripts/verify.py
```

```text
  [PASS] All tests (pytest -q)                                286 passed
  [PASS] AC1 import synthetic v1 + v2 (.md/.docx)             3 passed
  [PASS] AC2 structured diff + impacted deliverables flagged  1 passed
  [PASS] AC3 a different validator must sign before Done      2 passed
  [PASS] AC4 PostgreSQL 16 DDL/query parity (offline)         2 passed
  [PASS] AC4 PostgreSQL 16 parity (live server)               17 passed
  [PASS] AC5 the 55 original v1 tests pass, unmodified        55/55 v1 tests passed
  [PASS] AC6 headless Playwright UI suite vs local server     8 passed
  [PASS] Zeal integration (WSGI mount, SSO, events)           12 passed
  [PASS] Repo size budget (<50 MB, files <10 MB)              2 passed
```

Skipped checks (no Playwright/Chromium, no PostgreSQL DSN) are reported as SKIP, never as PASS. `tests/test_acceptance.py` maps one test group to each criterion. The AC6 browser test drives the real `python -m protocol_tracker serve` process.

## Running Tests

```bash
python3 -m pytest -q

# Offline PG adapter tests (fake driver + static DDL parity) always run; live ones need a server:
export PROTOCOL_TRACKER_TEST_PG_DSN=postgresql://postgres@127.0.0.1:5432/tracker_test
python3 -m pytest -q tests/test_storage_backends.py
# Run the entire suite (db/seeded_db/live_server fixtures) against PostgreSQL
PROTOCOL_TRACKER_TEST_BACKEND=postgres python3 -m pytest -q

# Headless browser E2E (skipped automatically when Playwright/Chromium are missing)
pip install playwright && python3 -m playwright install chromium
python3 -m pytest -q tests/test_ui_playwright.py
```

## Architecture

```text
protocol_tracker/
  __init__.py          Public API exports
  __main__.py          python3 -m protocol_tracker entry point
  models.py            Dataclasses, workflow rules, spreadsheet value parsers
  db.py                Thread-safe storage facade (reentrant savepoint tx, migrations, revision, audit log)
  storage/
    base.py            Backend contract & portable SQL dialect rules
    sqlite_backend.py  Default stdlib SQLite backend (WAL, foreign keys, BEGIN IMMEDIATE)
    postgres_backend.py PostgreSQL 16 adapter (SQL translation, sqlite3.Row-compatible rows, advisory-lock tx)
    migrations.py      Versioned per-dialect schema migrations with before/after hooks
  catalog.py           Bundled TLG/Cardinal/Pipeline catalog & multi-facet queries
  studies.py           Study/protocol registry, arms, and milestone management
  deliverables.py      Deliverable CRUD, status transitions, CSV I/O, dashboard
  specs.py             Specification metadata linkage, validator, traceability matrix
  protocol_parser.py   Stdlib Markdown/DOCX Protocol & SAP parser (metadata, arms, endpoints, shells, ...)
  protocol_import.py   Atomic, idempotent, dry-run-able import of parsed documents into the tracker
  protocol_diff.py     Pure v1-vs-v2 diff engine + deliverable impact classification
  auth.py              Users, roles, PBKDF2 passwords, sessions, lockout, permission checks
  qc.py                Programmer/validator QC sign-off: signatures, checklist, findings, Done gate
  protocol_versions.py Version snapshots, stored diffs, stale/re-QC/schedule/removed flags
  synthetic.py         The bundled synthetic files: paths, metadata, export, ordered loading
  wsgi.py              Embeddable WSGI app (any prefix, host single sign-on, embed mode)
  zeal_plugin.py       Zeal integration: plugin descriptor, create_zeal_app, event subscription
  seed.py              Deterministic synthetic study/deliverable seeder
  exporter.py          JSON, CSV, and self-contained offline HTML exporter
  server.py            Local 127.0.0.1 ThreadingHTTPServer & REST JSON API
  cli.py               argparse CLI
  data/
    tlg_catalog.json   186 offline TLG/Cardinal/Pipeline template definitions
    synthetic/         ALL synthetic files: study profiles + ACME-ONC-402 Protocol/SAP v1 & v2 (.md/.docx)
web/
  index.html           Offline single-page Protocol Tracker shell
  zeal_tokens.css      Zeal design tokens (light & dark mode, local woff2 fonts)
  zeal_base.css        Zeal base typography & reduced-motion tokens
  zeal_board.css       Zeal board/card/inspector styles
  zeal_team.css        Tracker spreadsheet, dashboard charts, and shell styles
  zeal_catalog.js      TLG Catalog browser & facet filter controller
  zeal_dashboard.js    SVG progress ring, KPIs, risk matrix, and workload charts
  zeal_tracker.js      Main deliverable tracker, spec drawer, and live/static bridge
  fonts/               Bundled SIL OFL Lexend & IBM Plex Mono .woff2 fonts
tests/
  conftest.py
  test_models_and_db.py
  test_catalog_and_studies.py
  test_deliverables_and_workflow.py
  test_specs_and_validation.py
  test_seed_export_cli_server.py
  test_storage_backends.py
  test_postgres_adapter_offline.py
  test_protocol_parser.py
  test_protocol_import.py
  test_protocol_diff.py
  test_qc_workflow.py            Auth, roles, separation of duties, Done gate, API/CLI security, audit
  test_ui_playwright.py          Headless Chromium E2E: import, diff viewer, flags, QC sign-off, static export,
                                 Zeal embedding, and AC6 against the real CLI server process
  test_acceptance.py             One test group per acceptance criterion (AC1-AC5)
  test_integration.py            WSGI mount, SSO + role mapping, events, plugin descriptor, synthetic access
  test_api_cli_inventory.py      Every REST route and CLI subcommand, including error paths
  test_repo_budget.py            Whole repo < 50 MB, no file >= 10 MB, artifacts git-ignored
scripts/
  verify.py                      One-command acceptance checklist (+ --coverage)
```

## Not included (yet)

- Single sign-on / LDAP: accounts are local to the tracker database.
- Formal 21 CFR Part 11 validation: the e-signatures record signer, time, meaning and a content hash, but the system has not been validated for regulated use.
- Tamper-evident (hash-chained) audit log, and connection pooling for many concurrent PostgreSQL users.
