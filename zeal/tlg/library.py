# SPDX-License-Identifier: MIT
"""The template library: Gen 4's registry of blocks, its 139 TLG Catalog
templates and the cardinal catalog, as data (zeal/library/*.json, taken over
from the R package when its sources were removed)."""
from __future__ import annotations

import functools
import json
from pathlib import Path

LIB = Path(__file__).resolve().parent.parent / "library"


@functools.lru_cache(maxsize=None)
def _load(name):
    return json.loads((LIB / name).read_text())


def registry() -> dict:
    """The canvas's blocks (zeal.registry.registry_base()): blocks, categories, datasets."""
    return _load("blocks.json")


def registry_by_fn() -> dict:
    return {b["fn"]: b for b in registry()["blocks"]}


def dataset_labels() -> dict:
    return registry()["datasets"]


def templates() -> list[dict]:
    return _load("tlg_templates.json")["templates"]


def template(tid: str) -> dict:
    t = next((t for t in templates() if t["id"] == tid), None)
    if t is None:
        raise KeyError(tid)
    return t


def topics() -> list[str]:
    return _load("tlg_templates.json")["topics"]


def featured() -> list[str]:
    return _load("tlg_templates.json")["featured"]


# Zeal's adaptations of Gen 4's cardinal code (zeal_code): the few places
# where the code assumed pharmaverseadam's data and fails on a study's own
# ADaM (as it would in R). (template id, old, new, why)
CARDINAL_ADAPT = [
    ("FDA Table 3", "is_sf <- adsl$TRT01A == \"Screen Failure\"",
     "is_sf <- adsl$TRT01A %in% \"Screen Failure\"",
     "TRT01A is missing for a randomised subject never treated: %in% instead of == (no NA in if())"),
    ("FDA Table 50", "left_join(adsl |> select(USUBJID, AGEGR1), by = \"USUBJID\")",
     "select(-any_of(\"AGEGR1\")) |>\n  left_join(adsl |> select(USUBJID, AGEGR1), by = \"USUBJID\")",
     "ADAE already carries AGEGR1 (ADSL's variables): the join would make AGEGR1.x / AGEGR1.y"),
    ("FDA Table 51", "left_join(adsl |> select(USUBJID, AGEGR1), by = \"USUBJID\")",
     "select(-any_of(\"AGEGR1\")) |>\n  left_join(adsl |> select(USUBJID, AGEGR1), by = \"USUBJID\")",
     "ADAE already carries AGEGR1 (ADSL's variables): the join would make AGEGR1.x / AGEGR1.y"),
]


@functools.lru_cache(maxsize=1)
def cardinal() -> dict:
    """The cardinal catalog; each template's ``zeal_code`` is the code Zeal runs
    (original_code with CARDINAL_ADAPT applied, ``zeal_notes`` says why)."""
    import copy
    out = copy.deepcopy(_load("cardinal.json"))
    for t in out["templates"]:
        code = t.get("original_code") or ""
        notes = []
        for tid, old, new, why in CARDINAL_ADAPT:
            if tid == t["id"]:
                if old not in code:
                    raise ValueError(f"cardinal adaptation for {tid} no longer applies")
                code = code.replace(old, new)
                notes.append(why)
        t["zeal_code"] = code
        t["zeal_notes"] = notes
    return out


def studies() -> dict:
    return _load("studies.json")
