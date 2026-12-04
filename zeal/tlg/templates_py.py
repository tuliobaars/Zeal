# SPDX-License-Identifier: MIT
"""Every template as a Python script (zeal/library/templates_py/): the 139
TLG Catalog outputs and the 33 cardinal ones, written from their blocks by
zeal.tlg.pyexport. Each runs on its own (``python zeal/library/templates_py/AET02.py``
prints the table, on Zeal's study) and gives exactly what the R code gives
in Zeal's interpreter (tests/test_tlg_python.py).

    python -m zeal templates-py     (re)writes them, and their index.json
"""
from __future__ import annotations

import json
import re

from ..paths import LIBRARY
from . import library, pyexport

FOLDER = LIBRARY / "templates_py"


def file_of(tid: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]+", "_", tid).strip("_") + ".py"


def cases() -> list[tuple[str, dict | None, str]]:
    """(id, graph or None, R code) of every template: the catalog's, then the cardinal ones (Zeal's code)."""
    out = [(t["id"], t["graph"], t["code"]) for t in library.templates()]
    out += [(t["id"], None, t["zeal_code"]) for t in library.cardinal()["templates"]]
    return out


def script(tid: str, graph: dict | None, code: str) -> str:
    from ..r.graph import graph_from_code
    return pyexport.to_python(graph or graph_from_code(code), tid)


def write() -> dict:
    FOLDER.mkdir(parents=True, exist_ok=True)
    index = {}
    for tid, g, code in cases():
        f = file_of(tid)
        (FOLDER / f).write_text("# SPDX-License-Identifier: MIT\n" + script(tid, g, code), encoding="utf-8")
        index[tid] = f
    (FOLDER / "index.json").write_text(json.dumps(index, indent=1) + "\n", encoding="utf-8")
    return index
