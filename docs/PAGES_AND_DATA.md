# Pages, Canvas & Data Sources

## Workspace Pages

Every page (both live host and standalone `index.html`) shares a consistent top header and keyboard-first navigation:

- **Global Header**: Logo; **Modules** nested menu organized by clinical class (Demographics, Adverse Events, Labs, Vital Signs & ECG, Exposure & Medications, Efficacy, ARD, ADaM Pipelines, Exploratory, Visualizations); view switcher (Pipeline Board, Canvas, TLG Catalog, Visualizations, Learn ARD, Why ARD, Tutorial); **Suite** menu (`/sdtm`, `/diff`, `/protocols`); **Jump** bar (`Ctrl/Cmd+K`); active study & Data dialog; **Team** menu; **Report** builder; **Appearance** panel (Light/Dark/System, text size, Lexend / Helvetica Neue / System fonts, weight vs. bold headings, canvas grid, motion, tips); and quick theme toggle.
- **Visual System**: Subtle alternating table rows and semantic button colors across Zeal's brand palette—teal (`#39909B`) for actions, violet (`#84579B`) for data & files, mint (`#91E0B7`) for templates & team, crimson (`#9B3A43`) for destructive actions.

### Block Canvas (`/canvas`) & Pipeline Board (`/`)

- **Left-to-right flow**: Any module's blocks align automatically into category columns (*Data*, *Prepare*, *Layout*, *Analyze*, *Output*).
- **ADaM Pipeline Lanes**: ADaM blocks snap into structured lanes—one column per derivation stage (*Sources*, *Start*, *Bring in*, *Dates*, *Flags*, *Events*, *Baseline & groups*, *Output*) and one horizontal lane per dataset—with output table chains aligned to the ADaM dataset they consume. Toggle lanes off anytime for free-form layout.
- **Built-in Templates**: Nine complete ADaM pipelines (including `ADSL`, `ADAE`, and `ADLB`) plus seven end-to-end SDTM-to-output flows (`DMT01`, `DST01`, `AET01`, `AET02`, `AET02` ARD, `AEL02`, `LBT01`).
- **4-Language Code Deck**: View live, runnable code in **R v1 (`tern`)**, **R v2.0 (`{cards}`)**, **SAS**, and **Python** with full package names and exportable artifacts.
- **Direct manipulation**: Drag blocks from the palette, drop to pipe, drag heads to reposition, `Shift`-drag to pull downstream chains, wire ports manually, and learn interactively with the built-in Tutorial.

| Pipeline board | Canvas templates |
|---|---|
| ![Pipeline board](demo/07-pipeline-board.png) | ![Canvas templates](demo/04-canvas-templates.png) |

### Analysis App (`/app`) & Offline Page (`index.html`)

- **`/app`**: Learn ARD (interactive ARD inspector, lessons, cheat sheet, 33 FDA Cardinal templates), Why ARD story, Visualizations, Data Table, Variable Browser, 12 exploratory modules, per-TLG module pages with live sidebar filtering, Report builder, snapshots, Filter Manager, Show Code (Python & R), and hover tools (expand, download, pin).
- **Offline `index.html`**: Bundles the full header, Canvas with every template, Code Deck, Tutorial, TLG Catalog, 6 sample studies, browser-side CSV upload, and the offline Team Tracker + Sync workflow—all in a single portable HTML file.

| Offline canvas | Appearance & typography controls |
|---|---|
| ![Offline canvas](demo/19-offline-canvas.png) | ![Appearance settings](demo/15-appearance-helvetica.png) |

---

## Unified Zeal Suite (`/sdtm`, `/diff`, `/protocols`)

`python3 -m zeal serve` mounts all three companion clinical programming tools in-process on the same port under the **Suite** menu and `Ctrl/Cmd+K` Jump bar:

1. **SDTM Studio (`/sdtm`, `packages/zeal_sdtm`)**: Pure-Python visual block canvas mapping raw EDC tables to 19 CDISC SDTM domains + `SUPPDM`, with SDTM conformance checks and R/SAS code generation. One-click **Send SDTM to Zeal →** (`POST /api/sdtm/send-to-zeal`) derives `ADSL`, `ADAE`, and `ADLB` and opens the resulting study directly on `/canvas?data=<key>`.
2. **Diff Workbench (`/diff`, `packages/diff_workbench`)**: Pure-stdlib dataset diff engine, ADaM contract validator, YAML rule packs, multi-cut drift profiler, and Lumen story comparator. Includes a live **Active Zeal Study: Production ADaM vs. Independent QC** mode (`POST /api/diff/zeal-qc`).
3. **Protocols & QC (`/protocols`, `packages/protocol_tracker`)**: SQLite-backed protocol parser, 186-template TLG catalog, specification traceability, and QC sign-off workflow with Zeal SSO.

---

## Data Sources & Python API

Zeal supports four data sources via `zeal.ingest`, the header **Data** dialog, CLI flags (`--study`, `--source`, `--data-dir`), or `?data=<key>` URL parameters:

| Source | Description |
|---|---|
| **Bundled** | Committed SDTM fixtures (`fixtures/sdtm`: `DM`, `SUPPDM`, `EX`, `DS`, `AE`, `VS`, `LB`) derived into `ADSL`/`ADAE`/`ADLB` by Zeal's own pipelines |
| **Synthetic** | On-the-fly synthetic cohort generator with configurable `N`, `seed`, and per-dataset parameters |
| **Parquet / Files** | Local folder or browser upload of ADaM files (`parquet`, `csv`, `xpt`, `sas7bdat`, `feather`, `tsv`, `json`, `xlsx`) |
| **6 Sample Studies** | `HORIZON-Lung` (oncology), `CARDIA-HF` (cardiology), `NEUROVISTA-AD` (neurology), `RESOLVE-RA` (immunology), `CURE-B` (infectious disease), `BALANCE-T2D` (metabolism) via `zeal.studies` |

Every source is validated against the data contract (`zeal.contract`), pre-processed (`zeal.preprocess`), cached in memory and on disk (`zeal.pipeline`), and returned with join keys and reproducible Python code (`zeal.appdata`):

```python
import zeal

res = zeal.load_data(study="cardiology")
data = zeal.build_data(source="synthetic", synthetic={"N": 200, "seed": 7})
print(data.code)                     # reproducible Python snippet
data.join_keys["ADSL", "ADAE"]       # ['STUDYID', 'USUBJID']
```
