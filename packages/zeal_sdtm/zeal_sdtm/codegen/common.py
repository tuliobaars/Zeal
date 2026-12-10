# SPDX-License-Identifier: MIT
"""Shared pieces of the R and SAS code generators: library sections, input files, metadata."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..blocks import SPECS_DIR

HERE = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Section:
    name: str
    needs: tuple[str, ...]
    text: str


@lru_cache(maxsize=None)
def library(filename: str, marker: str) -> dict[str, Section]:
    """Parse a block library into sections: ``<marker> name needs...`` starts a section."""
    text = (HERE / filename).read_text(encoding="utf-8")
    out: dict[str, Section] = {}
    cur: tuple[str, tuple[str, ...]] | None = None
    buf: list[str] = []
    pat = re.compile(r"^" + re.escape(marker) + r"\s+(\S+)(.*?)(?:\s*\*/)?\s*$")
    for line in text.splitlines():
        m = pat.match(line)
        if m:
            if cur:
                out[cur[0]] = Section(cur[0], cur[1], "\n".join(buf).strip("\n"))
            cur = (m.group(1), tuple(m.group(2).split()))
            buf = []
        elif cur:
            buf.append(line)
    if cur:
        out[cur[0]] = Section(cur[0], cur[1], "\n".join(buf).strip("\n"))
    return out


def closure(sections: dict[str, Section], wanted: list[str]) -> list[str]:
    """Sections needed by ``wanted`` (dependencies first, library order kept)."""
    need: set[str] = set()

    def visit(name: str) -> None:
        if name in need:
            return
        if name not in sections:
            raise KeyError(f"no library section {name!r}")
        need.add(name)
        for d in sections[name].needs:
            visit(d)

    for w in wanted:
        visit(w)
    return [n for n in sections if n in need]


def input_file(dataset: str) -> tuple[str, str]:
    """Folder variable and file name of an input dataset: RAW_DM -> (raw, raw_dm.csv), DM -> (sdtm, dm.csv)."""
    name = dataset.upper()
    if name.startswith("RAW_"):
        return "raw", f"{name.lower()}.csv"
    if name.startswith("AD"):
        return "adam", f"{name.lower()}.csv"
    return "sdtm", f"{name.lower()}.csv"


@lru_cache(maxsize=None)
def sdtm_spec() -> dict[str, Any]:
    return json.loads((SPECS_DIR / "sdtm.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def adam_spec(dataset: str) -> dict[str, Any]:
    return json.loads((SPECS_DIR / f"{dataset.lower()}.json").read_text(encoding="utf-8"))


def raw_columns() -> dict[str, list[str]]:
    from ..sdtm import raw_edc_files

    return {name: list(cols) for name, (_, cols) in raw_edc_files().items()}


def hook_names(spec: Any) -> dict[str, str | None]:
    """Library names of a DomainSpec's hooks: ``_ds_row`` -> ``zl_hook_ds``, ``_ds_checks`` -> ``zl_check_ds``."""
    d = spec.domain.lower()
    return {
        "row_hook": f"zl_hook_{d}" if spec.row_hook else None,
        "table_hook": f"zl_hook_{d}" if spec.table_hook else None,
        "checks": f"zl_check_{d}" if spec.checks else None,
    }
