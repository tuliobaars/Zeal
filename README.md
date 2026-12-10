# Zeal

**The pure-Python clinical programming suite—from raw EDC and SDTM to ADaM pipelines, independent QC, 139 TLG & 33 FDA Cardinal templates, 4-language live code, and a single offline HTML file.**

No R. No Shiny server. Python 3.9+ and MIT licensed. Open **[demo.html](https://tuliobaars.github.io/Zeal/demo.html)** for a guided visual tour, or launch the entire suite in one command with `python3 -m zeal serve`.

![Zeal visual SDTM to ADaM to TLG canvas](docs/demo/01-canvas-flow.png)

---

## Why Zeal beats `teal`

`teal` is a great exploratory viewer *after* your ADaM datasets already exist—provided every user has an R + Shiny server running. **Zeal replaces the entire fragmented toolchain** with one fast, zero-R platform that covers the full clinical submission lifecycle.

| Capability | `teal` (R / Shiny) | **Zeal (Pure Python 3.9+)** |
|---|---|---|
| **Runtime & Infra** | Requires R, Shiny Server / Posit Connect, and heavy Bioconductor/CRAN stacks | **Pure Python 3.9+** — runs locally, on any VM, or in CI with zero R or Shiny |
| **Offline Delivery** | Server-bound; cannot open an interactive app from disk | **Single `index.html`** — full canvas, TLG Catalog, Learn ARD, 6 studies, CSV upload & offline tracker sync |
| **Lifecycle Coverage** | Post-ADaM exploratory views only | **End-to-end suite** — SDTM Studio (`/sdtm`) → ADaM Pipeline Lanes (`ADSL`/`ADAE`/`ADLB`) → Independent QC & Diff (`/diff`) → 139 TLGs & 33 FDA Cardinal outputs → Protocols (`/protocols`) |
| **Code Generation** | R only (single dialect) | **4-language live Code Deck** — **R v1 (`tern`)**, **R v2.0 (`{cards}`)**, **SAS**, and **Python** side by side |
| **Independent QC** | Manual external scripts | **Built-in independent QC program** (`zeal qc`) + live Production-vs-QC Diff Workbench & data-cut drift profiler |
| **Team & Governance** | No built-in tracker, roles, or study management | **Multi-user host out of the box** — RBAC accounts, live-cursor `/tracker` spreadsheet with Excel paste, `/dashboard`, audit log & offline card-by-card sync |

---

## Architecture

![Zeal Architecture](docs/images/architecture.svg)

---

## Key Capabilities

### 1. Visual ADaM Pipeline Lanes & 4-Language Code Deck

Build `ADSL`, `ADAE`, and `ADLB` in structured left-to-right **lanes** (*Sources → Start → Bring in → Dates → Flags → Events → Baseline & groups → Output*) or wire any of 16 built-in end-to-end flows from SDTM to final table. Every block inspects its live output and emits runnable **Python**, **R v1 (`tern`)**, **R v2.0 (`{cards}`)**, and **SAS** in real time.

| ADaM Inspector & QC Checks | 4-Language Live Code Deck |
|---|---|
| ![ADaM inspector & QC checks](docs/demo/02-canvas-adlb-inspector.png) | ![Multi-language code deck](docs/demo/03-canvas-code-deck.png) |

### 2. 139 TLG Templates, 33 FDA Cardinal Outputs & Learn ARD

Run the entire TLG Catalog and FDA Standard Safety Tables natively in Python/NumPy without installing R. Inspect every statistic row-by-row as an **Analysis Results Dataset (ARD)**, migrate legacy `rtables`/`tern` scripts via `python3 -m zeal ard`, and onboard programmers with interactive **Learn ARD** lessons.

| 139 TLG Catalog & 33 FDA Cardinal Templates | Interactive Learn ARD Workbench |
|---|---|
| ![TLG Catalog & Cardinal FDA templates](docs/demo/05-tlg-catalog.png) | ![Learn ARD interactive workbench](docs/demo/06-learn-ard.png) |

### 3. Unified Clinical Suite & Multi-User Team Host

One process (`python3 -m zeal serve`) mounts three companion clinical tools alongside Zeal's collaborative **Study Tracker** (`/tracker`), **Dashboard** (`/dashboard`), and **Admin** (`/admin`)—all sharing one port, `Ctrl/Cmd+K` Jump bar, Light/Dark theming, and SQLite SSO:

- **SDTM Studio (`/sdtm`)** — Visually map raw EDC to 19 CDISC SDTM domains + `SUPPDM`, validate conformance, generate R/SAS code, and click **Send SDTM to Zeal →** to derive ADaM and jump straight onto the Canvas.
- **Diff Workbench (`/diff`)** — Pure-stdlib dataset diffing, ADaM contract validation, multi-cut drift profiling, and live **Production ADaM vs. Independent QC** parity checks.
- **Protocols & QC (`/protocols`)** — Protocol parser, 186-template catalog, spec traceability, and QC sign-off workflow.
- **Team Tracker (`/tracker`)** — Spreadsheet-grade deliverable tracking with live cursors, Excel/Sheets paste, role-based access (`admin`, `lead`, `programmer`, `viewer`), and offline card-by-card conflict sync.

| SDTM Studio (`/sdtm`) + Send to Zeal | Diff Workbench (`/diff`) + Live QC |
|---|---|
| ![SDTM Studio inside Zeal](docs/demo/suite-sdtm.png) | ![Diff Workbench inside Zeal](docs/demo/suite-diff.png) |

| Protocols & QC (`/protocols`) + SSO | Collaborative Study Tracker (Dark Mode) |
|---|---|
| ![Protocols & QC inside Zeal](docs/demo/suite-protocols.png) | ![Deliverable tracker (dark mode)](docs/demo/16-tracker-dark.png) |

---

## Quick Start

Requires **Python 3.9+** (Node 18+ only if running Playwright browser tests).

```sh
python3 -m venv .venv && . .venv/bin/activate
python3 -m pip install -r requirements.txt

# Launch the full Zeal Suite at http://127.0.0.1:8765/
python3 -m zeal serve

# Or explore immediately with a pre-seeded demo team (6 accounts, password: zeal-demo)
python3 -m zeal demo && python3 -m zeal serve
```

Common workflows:

```sh
python3 -m zeal build          # derive ADSL, ADAE, ADLB from fixtures/sdtm + run QC compare
python3 -m zeal qc             # verify production ADaM against independent QC program
python3 -m zeal tlg AET02      # run any TLG template in Python (--python to emit script)
python3 -m zeal ard my_table.R # convert an rtables script (or AET02) to {cards}
python3 -m zeal offline        # build standalone, zero-server index.html
python3 -m pytest -q           # run the Python test suite
```

Or use Zeal directly from Python:

```python
import zeal

res = zeal.load_data(study="cardiology")
data = zeal.build_data(source="synthetic", synthetic={"N": 200, "seed": 7})
print(data.code)                 # reproducible Python code
data.join_keys["ADSL", "ADAE"]   # ['STUDYID', 'USUBJID']
```

---

## Documentation

- **[demo.html](https://tuliobaars.github.io/Zeal/demo.htmll)** — Interactive visual tour of every Zeal feature
- **[Team Host, Study Tracker & Offline Sync](docs/TEAM_AND_TRACKER.md)** — RBAC roles, live cursors, Excel paste, `/dashboard`, security, and offline card sync
- **[Pages, Canvas & Data Sources](docs/PAGES_AND_DATA.md)** — Canvas lanes, `/app` modules, Unified Suite bridges, data contracts, and 6 sample studies
- **[Development, CLI & Layout](docs/DEVELOPMENT.md)** — Full CLI reference, test & coverage commands, package architecture, and submission checks
- **[Engineering Report](report.md)** — Detailed build log, verification findings, and roadmap

---

## License

MIT — Brand palette: mint `#91E0B7`, teal `#39909B`, violet `#84579B`, crimson `#9B3A43`; Lexend & IBM Plex Mono.
