# SPDX-License-Identifier: MIT
"""One loader for every kind of study input the workbench accepts.

``load_bundle(path)`` returns the datasets of

* a folder of ADaM files (``adsl.csv``, ``adlb.xpt``, ...), or of any dataset files
  (e.g. SDTM ``dm.csv``) when it holds no ADaM-named files;
* a Lumen study-story export (``*.html``, see :mod:`diff_workbench.lumen`), converted to
  ADaM-style datasets together with story-specific contracts and natural keys;
* a single dataset file (CSV, TSV, JSON, NDJSON, SAS XPORT).

The CLI (``diff``, ``validate``, ``parity``, ``drift``), the app server and the Python API all
load their inputs through here, so each accepts the same inputs.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Tuple, Union

from .ingest import IngestError, ingest_any_folder, ingest_folder, read_dataset
from .lumen import LUMEN_KEYS, LumenStory, is_lumen_story, lumen_schemas, read_lumen_story
from .models import DatasetSchema, DatasetTable

KeySpec = Union[str, Tuple[str, ...]]


@dataclass
class Bundle:
    """Datasets loaded from one input, plus format-specific contracts and keys."""

    datasets: dict[str, DatasetTable]
    kind: str  # "adam-folder" | "folder" | "lumen" | "file"
    source: str
    schemas: dict[str, DatasetSchema] | None = None
    key_map: dict[str, KeySpec] = field(default_factory=dict)
    story: LumenStory | None = None

    @property
    def contract(self) -> dict[str, list[str]] | None:
        """Bundle-level dataset contract: Zeal's ADaM contract (None) or, for Lumen stories,
        exactly the datasets the story provides (their columns are checked by ``schemas``)."""
        return {name: [] for name in self.datasets} if self.kind == "lumen" else None

    @property
    def check_defaults(self) -> bool:
        """Zeal's app-default selections only apply to Zeal ADaM data."""
        return self.kind != "lumen"

    @property
    def label(self) -> str:
        return Path(self.source).name or self.source

    def schema_for(self, dataset: str) -> DatasetSchema | None:
        return (self.schemas or {}).get(dataset.upper())

    def only(self, dataset: str) -> DatasetTable:
        """The one dataset named ``dataset`` (case-insensitive)."""
        for name, table in self.datasets.items():
            if name.upper() == dataset.upper():
                return table
        raise IngestError(f"Dataset {dataset.upper()} not found in {self.source} "
                          f"(available: {', '.join(self.datasets) or 'none'})")


def input_kind(path: str | Path) -> str:
    """``folder``, ``lumen``, ``file`` or ``missing``."""
    p = Path(path).expanduser()
    if p.is_dir():
        return "folder"
    if is_lumen_story(p):
        return "lumen"
    return "file" if p.is_file() else "missing"


def load_bundle(path: str | Path, *, datasets: Iterable[str] | None = None, name: str | None = None,
                schema: DatasetSchema | None = None, blank_as_none: bool = True) -> Bundle:
    """Load a folder, Lumen story or dataset file (see module docs).

    ``datasets`` keeps only those datasets; ``name`` / ``schema`` apply to single files.
    """
    p = Path(path).expanduser()
    wanted = {d.strip().upper() for d in datasets if d.strip()} if datasets else None
    kind = input_kind(p)
    if kind == "missing":
        raise IngestError(f"Not found: {p}")
    if kind == "folder":
        try:
            tables = ingest_folder(p, blank_as_none=blank_as_none)
            found = "adam-folder"
        except IngestError:
            tables = ingest_any_folder(p)  # e.g. SDTM domains or uploads with other names
            found = "folder"
        bundle = Bundle(datasets=tables, kind=found, source=str(p))
    elif kind == "lumen":
        story = read_lumen_story(p)
        tables = story.to_adam(datasets=wanted)
        bundle = Bundle(datasets=tables, kind="lumen", source=str(p), schemas=lumen_schemas(tables),
                        key_map={k: v for k, v in LUMEN_KEYS.items() if k in tables}, story=story)
    else:
        table = read_dataset(p, name=name.upper() if name else None, schema=schema, blank_as_none=blank_as_none)
        bundle = Bundle(datasets={table.name: table}, kind="file", source=str(p))
    if wanted is not None:
        bundle.datasets = {k: v for k, v in bundle.datasets.items() if k.upper() in wanted}
        if not bundle.datasets:
            raise IngestError(f"None of {', '.join(sorted(wanted))} found in {p}")
    return bundle
