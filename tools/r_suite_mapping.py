# SPDX-License-Identifier: MIT
"""The R app's test suite (tests/testthat: 230 test_that() in 20 files) and
their Python counterparts (tests/r_suite/: one module per R file, one test
per test_that, its docstring "R: <file> › <test name>").

    python tools/r_suite_mapping.py          writes tests/r_suite/MAPPING.md
    python tools/r_suite_mapping.py --check  says whether it is up to date

The R inventory (tests/golden/r_inventory.json) was read from the R sources
before they were removed; tests/r_suite/test_mapping.py fails if any R test
has no counterpart, or two, or if MAPPING.md is out of date.
"""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

ZEAL = Path(__file__).resolve().parent.parent
SUITE = ZEAL / "tests" / "r_suite"
INVENTORY = ZEAL / "tests" / "golden" / "r_inventory.json"
SEP = " \u203a "

# what each R file's counterpart checks, on what (one line per R file)
NOTES = {
    "test-ae-dictionary.R": "zeal.tlg.dictionaries: the same checks, one for one",
    "test-app.R": "zeal.app (modules, populations, the app cache), zeal.host (the pages)",
    "test-ard-templates.R": "zeal.ard + the {cards} runtime (zeal.tlg.lib.cards) on the bundled study and a sample study; tern tables cell by cell",
    "test-ard.R": "zeal.codegen.ard (the {cards} translation), zeal.ard (running it), the numbers recomputed with pandas",
    "test-blocks.R": "zeal.r.graph (code <-> graph, compile clean / debug, problems), zeal.graph (running blocks, caches), the registry",
    "test-canvas.R": "zeal.host's canvas page and Shiny stand-in, zeal_editor.js, zeal_tutorial.js",
    "test-cm-dictionary.R": "zeal.tlg.dictionaries, on every data scenario",
    "test-code-deck.R": "zeal.codegen.deck (R v1, R v2.0, SAS, Python), zeal_editor.js, zeal_highlight.js (node)",
    "test-contract.R": "zeal.contract",
    "test-data-pipeline.R": "zeal.pipeline: memory and disk caches, signatures",
    "test-data-source.R": "zeal.ingest (files), zeal.data_source (the Data dialog, uploads, ?data= keys), zeal.app.fast_ui",
    "test-html-app.R": "zeal.offline (the page, its sources incl. sample studies), zeal_engine.js and zeal_standin.js (node) against Python",
    "test-ingest.R": "zeal.ingest on four data scenarios (bundled, synthetic x2, parquet)",
    "test-look.R": "Zeal's look: tokens (zeal.theme), assets, header, options, icons, licence",
    "test-preprocess.R": "zeal.preprocess on four data scenarios",
    "test-sas.R": "zeal.codegen.sas",
    "test-speed.R": "zeal.app (page cache, app key), zeal.pipeline.clear_cache",
    "test-studies.R": "zeal.studies: the six sample studies",
    "test-teal-data.R": "zeal.appdata: datasets, join keys, reproducible Python code",
    "test-tlg-catalog.R": "zeal.tlg.library, the catalog page, zeal.ard (coverage, ARD Ready), the cardinal catalog",
}


def counterparts() -> dict:
    """{(file, test): [python test ids]} from the docstrings of tests/r_suite."""
    out: dict = {}
    for f in sorted(SUITE.glob("test_*.py")):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                doc = ast.get_docstring(node) or ""
                first = doc.split("\n", 1)[0]
                if first.startswith("R: ") and SEP in first:
                    rf, name = first[3:].split(SEP, 1)
                    out.setdefault((rf, name), []).append(f"tests/r_suite/{f.name}::{node.name}")
    return out


def markdown() -> str:
    inv = json.loads(INVENTORY.read_text(encoding="utf-8"))
    cp = counterparts()
    files = list(dict.fromkeys(r["file"] for r in inv))
    lines = ["# The R app's tests, in Python", "",
             f"The R app's test suite (`tests/testthat`: {len(inv)} `test_that()` in {len(files)} files) was removed with its R "
             "sources. Every R test has one direct Python counterpart in `tests/r_suite/`: one module per R file, one test per "
             "`test_that()`, its docstring naming the R test (`R: <file> \u203a <test name>`). Tests that ran once per data "
             "scenario in R (`[%s]`) are parametrised over the same four scenarios.", "",
             "`tests/r_suite/test_mapping.py` fails when an R test has no counterpart (or two), when a counterpart names an R "
             "test that does not exist, and when this file is out of date (`python tools/r_suite_mapping.py` writes it).", "",
             f"**{sum(1 for r in inv if (r['file'], r['test']) in cp)} / {len(inv)} R tests have their Python counterpart.**", ""]
    for rf in files:
        rows = [r for r in inv if r["file"] == rf]
        lines += [f"## {rf} ({len(rows)})", "", f"On: {NOTES.get(rf, '')}", "", "| R test | Python test |", "|---|---|"]
        for r in rows:
            py = cp.get((rf, r["test"]), [])
            cell = "<br>".join(f"`{p.split('::')[1]}`" for p in py) or "**none**"
            lines.append(f"| {r['test'].replace('|', '&#124;')} | {cell} |")
        lines.append("")
    return "\n".join(lines)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    md = markdown()
    target = SUITE / "MAPPING.md"
    if "--check" in argv:
        ok = target.exists() and target.read_text(encoding="utf-8") == md
        print("MAPPING.md is up to date" if ok else "MAPPING.md is out of date: python tools/r_suite_mapping.py")
        return 0 if ok else 1
    target.write_text(md, encoding="utf-8")
    print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
