# SPDX-License-Identifier: MIT
"""Single home for every synthetic (fictitious) artifact shipped with the tracker.

All synthetic files live in ``protocol_tracker/data/synthetic/`` (see its README.md):
demo study profiles used by the seeder, and the ACME-ONC-402 Protocol/SAP documents
(v1 and v2, Markdown and Word) used for parser/import/diff demos and tests.

Ways to get at them without digging through the package:

* CLI: ``protocol_tracker synthetic list | export DIR | load``
* API: ``GET /api/synthetic`` and ``GET /api/synthetic/{name}`` (download)
* UI:  Protocols & Flags -> Import -> "Bundled synthetic examples", or the download list
"""
from __future__ import annotations

from pathlib import Path
import re
import shutil
from typing import Any

SYNTHETIC_DIR = Path(__file__).resolve().parent / "data" / "synthetic"
STUDY_CODE = "ACME-ONC-402"
_NAME_RE = re.compile(r"^acme_onc_402_(protocol|sap)_v(\d+)\.(md|docx)$")
#: Recommended import order: baseline protocol, its SAP, then the amendment and the updated SAP.
IMPORT_ORDER = ("protocol_v1", "sap_v1", "protocol_v2", "sap_v2")
MEDIA_TYPES = {
    ".md": "text/markdown; charset=utf-8",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def synthetic_document(name: str) -> Path:
    """Path of a bundled synthetic document, e.g. ``synthetic_document("acme_onc_402_sap_v2.docx")``."""
    path = (SYNTHETIC_DIR / str(name)).resolve()
    # strict allowlist: only the bundled Protocol/SAP documents (never README, profiles or other files)
    if path.parent != SYNTHETIC_DIR or not _NAME_RE.match(path.name) or not path.is_file():
        raise FileNotFoundError(f"No synthetic document named {name!r} in {SYNTHETIC_DIR}.")
    return path


def list_synthetic_documents() -> list[Path]:
    """All bundled synthetic Protocol/SAP documents (.md and .docx), sorted by name."""
    return sorted(p for p in SYNTHETIC_DIR.iterdir() if _NAME_RE.match(p.name))


def describe_synthetic_documents() -> list[dict[str, Any]]:
    """Metadata for each bundled document, in recommended import order (Markdown before Word)."""
    out = []
    for p in list_synthetic_documents():
        m = _NAME_RE.match(p.name)
        assert m is not None
        kind, version, ext = m.group(1), int(m.group(2)), m.group(3)
        out.append({
            "name": p.name,
            "study_code": STUDY_CODE,
            "document_type": kind,
            "version": f"v{version}",
            "format": "markdown" if ext == "md" else "docx",
            "media_type": MEDIA_TYPES[p.suffix],
            "size": p.stat().st_size,
            "order": IMPORT_ORDER.index(f"{kind}_v{version}") + 1,
        })
    return sorted(out, key=lambda d: (d["order"], d["format"] != "markdown"))


def export_synthetic_documents(dest: str | Path) -> list[Path]:
    """Copy every synthetic document (plus the README) into ``dest`` for manual testing."""
    target = Path(dest)
    target.mkdir(parents=True, exist_ok=True)
    copied = []
    for src in [*list_synthetic_documents(), SYNTHETIC_DIR / "README.md"]:
        copied.append(Path(shutil.copy2(src, target / src.name)))
    return copied


def documents_for(upto: str = "v2", fmt: str = "md") -> list[Path]:
    """Documents to import, in order, up to version ``upto`` (v1 or v2), as Markdown or Word."""
    ext = {"md": "md", "markdown": "md", "docx": "docx"}[fmt]
    limit = int(upto.lstrip("v"))
    names = [f"acme_onc_402_{stem}.{ext}" for stem in IMPORT_ORDER if int(stem[-1]) <= limit]
    return [synthetic_document(n) for n in names]
