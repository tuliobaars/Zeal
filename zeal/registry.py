# SPDX-License-Identifier: MIT
"""The block registry, in Python: Gen 4's block schema, extended for ADaM.

Gen 4 describes every block in R (R/blocks_registry.R: ``bk_block()``,
``bk_arg()``) and sends the registry to the browser as JSON
(``registry_client()``: ``{blocks, categories, datasets}``). Zeal
keeps that JSON exactly (the canvas, zeal_editor.js, reads it unchanged)
and adds one namespaced key per block, ``zeal``, which the canvas ignores:

    zeal.runtime   "python": the block runs in the Zeal runtime (zeal.graph)
    zeal.impl      "module:function" of its implementation
    zeal.dataset   the ADaM dataset(s) it builds, e.g. ["ADSL"]
    zeal.reads     SDTM inputs: [{arg, domain, vars}] (arg: a `data` argument)
    zeal.requires  columns the piped input must already have
    zeal.derives   columns the block adds or sets: a list, or {"arg": name}
                   when an argument lists them (merge_supp's qnams)
    zeal.rows      "preserve" (same rows out as in), "subject" (one row per
                   USUBJID out) or "any"
    zeal.version   the block's version (semver), for the audit trail
    zeal.stage     the task it does, which is its region on the pipeline board
                   (left to right): start, merge, timing, flags, events,
                   groups, finish (STAGES)

Blocks also name an ``icon`` (zeal/www/zeal_icons.json); the registry carries
the icons' markup in ``icons`` and each category its ``icon``, which the
canvas draws (zeal_editor.js reads them since the Zeal fixes).

The executor enforces reads / requires / derives / rows on every run
(zeal/graph.py), and tests/test_contract.py checks them against the ADSL
spec (zeal/specs/adsl.json): the registry is a contract, not documentation.

Blocks are declared with the ``@block`` decorator on their implementation, so
metadata and code cannot drift apart.
"""
from __future__ import annotations

import functools

import inspect
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import rlit

SCHEMA_VERSION = "zeal-registry/1"

EDITORS = ("column", "columns", "symbols", "conditions", "assign", "labels", "text", "number", "bool",
           "choice", "strings", "named", "aes", "data", "code")

# Gen 4's categories (R: categories()), in palette order, plus Zeal's
BASE_CATEGORIES = [
    {"id": "data", "label": "Data", "help": "Where the rows come from"},
    {"id": "prep", "label": "Prepare", "help": "Filter, derive, join and reshape rows"},
    {"id": "layout", "label": "Table layout", "help": "Columns and row groups of a table"},
    {"id": "analyze", "label": "Statistics", "help": "What each cell of a table shows"},
    {"id": "output", "label": "Output", "help": "Tables, listings and graphs"},
    {"id": "plot", "label": "Plot layers", "help": "Build a graph layer by layer"},
    {"id": "value", "label": "Values", "help": "Lists of values used by other blocks"},
    {"id": "code", "label": "R code", "help": "Anything else, written in R"},
]
ZEAL_CATEGORIES = [
    {"id": "adam", "label": "ADaM", "help": "Build analysis datasets (ADSL, ADAE, ...) from SDTM, one derivation per block", "icon": "adam"},
]

# The stages of a pipeline, in order: the regions of the pipeline board, left
# to right, from the SDTM sources to the finished dataset.
STAGES = [
    {"id": "source", "label": "Sources", "help": "The SDTM datasets the pipeline reads", "icon": "source"},
    {"id": "start", "label": "Start", "help": "Where the rows come from: one row per subject, or per event", "icon": "start"},
    {"id": "merge", "label": "Bring in", "help": "Columns from other datasets: supplemental qualifiers, subject data, treatments", "icon": "merge"},
    {"id": "timing", "label": "Dates", "help": "Dates, times, study days and durations, with their imputations", "icon": "timing"},
    {"id": "flags", "label": "Flags", "help": "Who and what is analysed: populations, treatment-emergent, first occurrences", "icon": "flags"},
    {"id": "events", "label": "Events", "help": "What happened: disposition, death, queries of terms", "icon": "events"},
    {"id": "groups", "label": "Baseline & groups", "help": "Baseline values and categories: age groups, regions", "icon": "groups"},
    {"id": "finish", "label": "Output", "help": "The dataset checked against its specification", "icon": "finish"},
]
STAGE_IDS = [s_["id"] for s_ in STAGES]

# Dataset labels: Gen 4's ADaM names (R: dataset_labels()) + SDTM domains
SDTM_LABELS = {"DM": "Demographics (SDTM)", "SUPPDM": "Supplemental DM (SDTM)", "EX": "Exposure (SDTM)",
               "DS": "Disposition (SDTM)", "AE": "Adverse events (SDTM)", "VS": "Vital signs (SDTM)"}

# Gen 4's categories get Zeal's icons (the canvas keeps its own when a
# category names none)
CATEGORY_ICONS = {"data": "data", "prep": "prep", "layout": "layout", "analyze": "analyze", "output": "output",
                  "plot": "plot", "value": "value", "code": "code", "adam": "adam"}


def icons() -> dict[str, str]:
    from .paths import ZEAL
    return json.loads((ZEAL / "www" / "zeal_icons.json").read_text())["icons"]


def arg(name: str, label: str | None = None, editor: str = "code", choices=None, help: str | None = None,
        dots: bool = False, placeholder: str | None = None, main: bool = False, advanced: bool = False) -> dict:
    """bk_arg(): one argument's editor. Unset fields are left out, as in R."""
    if editor not in EDITORS:
        raise ValueError(f"unknown editor {editor!r}")
    out = {"name": name, "label": label or name, "editor": editor}
    if choices is not None:
        out["choices"] = list(choices)
    if help:
        out["help"] = help
    if dots:
        out["dots"] = True
    if placeholder:
        out["placeholder"] = placeholder
    if main:
        out["main"] = True
    if advanced:
        out["advanced"] = True
    return out


REF = object()  # an insert value: an empty wire (R: list(ref = NULL))


def insert(**kw) -> list:
    """bk_insert(): argument values of a block dropped from the palette, as R
    code; REF for an empty wire socket. Python values are written as R literals."""
    out = []
    for k, v in kw.items():
        if v is REF:
            out.append({"name": k, "ref": None})
        else:
            out.append({"name": k, "value": v.code if isinstance(v, Code) else rlit.write(v)})
    return out


@dataclass(frozen=True)
class Code:
    """An insert value given as R code as is (not written as a literal)."""

    code: str


@dataclass
class Block:
    spec: dict
    impl: Callable
    params: list = field(default_factory=list)


_BLOCKS: dict[str, Block] = {}


def block(fn: str, label: str, cat: str, help: str, *, summary: str | None = None, input: bool = True,
          args: list | None = None, insert: list | None = None, palette: bool = True, hint: str | None = None,
          dataset=("ADSL",), reads: list | None = None, requires: list | None = None, derives=None,
          rows: str = "preserve", version: str = "0.1.0", stage: str = "events", icon: str | None = None):
    """Declare a Zeal block on its implementation (see the module's doc).

    ``formals`` are taken from the function's signature: the piped input
    first (``data``), then its arguments in order, as R's formals()."""
    def deco(f: Callable):
        sig = inspect.signature(f)
        formals = list(sig.parameters)
        if stage not in STAGE_IDS or stage == "source":
            raise ValueError(f"{fn}: unknown stage {stage!r}")
        spec = {
            "fn": fn, "label": label, "cat": cat, "help": help,
            **({"summary": summary} if summary else {}),
            "input": bool(input), "formals": formals, "args": list(args or []),
            **({"insert": insert} if insert else {}),
            "palette": bool(palette),
            **({"hint": hint} if hint else {}),
            **({"icon": icon} if icon else {}),
            "zeal": {
                "runtime": "python", "impl": f"{f.__module__}:{f.__name__}", "dataset": list(dataset),
                "reads": list(reads or []), "requires": list(requires or []),
                "derives": derives if isinstance(derives, dict) else list(derives or []),
                "rows": rows, "version": version, "stage": stage,
            },
        }
        if fn in _BLOCKS:
            raise ValueError(f"block {fn} declared twice")
        _BLOCKS[fn] = Block(spec=spec, impl=f, params=formals)
        f.zeal_block = spec
        return f
    return deco


def reads(arg_name: str, domain: str, vars: list[str]) -> dict:
    return {"arg": arg_name, "domain": domain, "vars": list(vars)}


def zeal_blocks() -> dict[str, Block]:
    from . import adae, adam  # noqa: F401  (declares the blocks)
    return dict(_BLOCKS)


def load_json(path: Path) -> Any:
    return json.loads(Path(path).read_text())


@functools.lru_cache(maxsize=1)
def registry_base() -> dict:
    """The blocks of the TLG canvas (data, prepare, layout, analyze, output,
    plot, value, code: 68 blocks, their categories and the datasets' labels),
    as Zeal keeps them: zeal/library/blocks.json (Gen 4's block schema, which
    the canvas reads unchanged). Zeal's ADaM blocks are added by
    registry_client()."""
    from .paths import LIBRARY
    return load_json(LIBRARY / BASE_FILE)


BASE_FILE = "blocks.json"


def registry_client(base: dict | None = None) -> dict:
    """The registry for the browser: {blocks, categories, datasets, icons, zeal}.

    With ``base`` (the canvas's blocks: registry_base()), Zeal's ADaM
    blocks are added to them: the canvas then offers both. Without it,
    Zeal's alone."""
    zb = [b.spec for b in zeal_blocks().values()]
    datasets = dict(SDTM_LABELS)
    cats = [dict(c, icon=CATEGORY_ICONS[c["id"]]) for c in BASE_CATEGORIES] + list(ZEAL_CATEGORIES)
    blocks = list(zb)
    if base:
        taken = {b["fn"] for b in base["blocks"]}
        clash = taken & {b["fn"] for b in zb}
        if clash:
            raise ValueError(f"Zeal blocks clash with Gen 4's: {sorted(clash)}")
        blocks = list(base["blocks"]) + blocks
        datasets = {**base.get("datasets", {}), **datasets}
        have = {c["id"] for c in base.get("categories", [])}
        cats = [dict(c, icon=CATEGORY_ICONS.get(c["id"], c.get("icon"))) if c["id"] in CATEGORY_ICONS else c
                for c in base.get("categories", [])] + [c for c in ZEAL_CATEGORIES if c["id"] not in have]
    return {"blocks": blocks, "categories": cats, "datasets": datasets, "icons": icons(),
            "zeal": {"schema": SCHEMA_VERSION, "blocks": [b["fn"] for b in zb], "stages": STAGES}}
