# SPDX-License-Identifier: MIT
"""Regenerate the synthetic .docx Protocol/SAP documents from their Markdown sources.

Uses two independent real-world producers so the stdlib DOCX reader is tested against
genuine Word-compatible output rather than a hand-rolled writer:

* ``*_v1.docx`` - pandoc (Markdown -> DOCX)
* ``*_v2.docx`` - pandoc, then re-saved by LibreOffice Writer (different XML flavour:
  split runs, rsids, explicit table layout, LibreOffice style definitions)

Requires ``pandoc`` and ``soffice`` on PATH. Not needed to run the tests; the generated
files are committed. Usage: ``python3 protocol_tracker/data/synthetic/build_docx.py``
"""
from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent


def build() -> None:
    for md in sorted(HERE.glob("acme_onc_402_*.md")):
        out = md.with_suffix(".docx")
        with tempfile.TemporaryDirectory() as tmp:
            pandoc_out = Path(tmp) / out.name
            subprocess.run(["pandoc", str(md), "-f", "gfm", "-o", str(pandoc_out)], check=True)
            if md.stem.endswith("_v2"):
                lo_dir = Path(tmp) / "lo"
                subprocess.run(
                    ["soffice", "--headless", "--convert-to", "docx:MS Word 2007 XML", "--outdir", str(lo_dir), str(pandoc_out)],
                    check=True, capture_output=True, timeout=180,
                )
                shutil.copyfile(lo_dir / out.name, out)
            else:
                shutil.copyfile(pandoc_out, out)
        print(f"wrote {out.name} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    build()
