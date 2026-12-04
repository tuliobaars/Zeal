# SPDX-License-Identifier: MIT
"""R's outputs for the 139 templates (tests/golden/, from Gen 4's built page):
the references the Python ports are checked against, byte for byte."""
import functools
import json
from pathlib import Path

GOLD = Path(__file__).parent / "golden"


@functools.lru_cache(maxsize=1)
def gold():
    return json.loads((GOLD / "gen4_templates.json").read_text())


@functools.lru_cache(maxsize=1)
def schemas():
    return json.loads((GOLD / "gen4_schemas.json").read_text())["schemas"]


def status_of(tid):
    """The status of the template's blocks in R's run, with their schemas (column types)."""
    out = {}
    for k, s in gold()[tid]["status"].items():
        s = dict(s)
        if isinstance(s.get("schema"), str):
            s["schema"] = schemas().get(s["schema"])
        out[k] = s
    return out


IDS = list(json.loads((GOLD / "gen4_templates.json").read_text()))
