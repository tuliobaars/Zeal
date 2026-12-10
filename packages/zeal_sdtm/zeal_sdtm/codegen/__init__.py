# SPDX-License-Identifier: MIT
"""Code generation: a Zeal block graph as a standalone R or SAS program.

The Python script (``compiler.to_python``) calls the ``zeal_sdtm`` package. The R and
SAS programs are self-contained: they carry the rules of every block they use
(``zeal_lib.R`` / ``zeal_lib.sas``), so a programmer can run, review, or double
program the pipeline in R or SAS with no Zeal installed.

- R: base R only (no packages), runnable with ``Rscript``.
- SAS: Base SAS (DATA steps, PROC SORT / SQL), one macro per block.

Each program reads its inputs from folders (``ZEAL_RAW_DIR``, ``ZEAL_SDTM_DIR``,
``ZEAL_ADAM_DIR``) and, when ``ZEAL_OUT_DIR`` is set, writes every named dataset
as CSV so the result can be compared with the Python run (``zeal_sdtm.codegen.compare``).
"""
from __future__ import annotations

from .rcode import to_r
from .sascode import to_sas

LANGUAGES = ("python", "r", "sas")

__all__ = ["LANGUAGES", "to_r", "to_sas", "to_code", "to_python_script"]


def to_python_script(graph: dict) -> str:
    """The Python pipeline as a runnable script: reads its inputs from folders (like the R and SAS
    programs) and writes every named dataset to ``ZEAL_OUT_DIR`` when it is set."""
    from ..compiler import plan, to_python
    from .common import input_file

    pl = plan(graph)
    body = to_python(graph).split("\n")
    body = [ln for ln in body[3:]]  # drop the title / datasets comments and the import (repeated below)
    lines = [
        f"# Zeal SDTM: {pl.title}",
        "# Runs with the zeal_sdtm package (pip install -e <zeal-sdtm folder>); inputs and outputs as the R / SAS programs.",
        "import os",
        "from pathlib import Path",
        "",
        "from zeal_sdtm import " + ", ".join(sorted(set(pl.namespaces) | {"sdtm"})),
        "from zeal_sdtm.table import Table",
        "",
        'DIRS = {"raw": Path(os.environ.get("ZEAL_RAW_DIR", "raw_edc")), "sdtm": Path(os.environ.get("ZEAL_SDTM_DIR", "sdtm")),',
        '        "adam": Path(os.environ.get("ZEAL_ADAM_DIR", "adam"))}',
        'OUT_DIR = os.environ.get("ZEAL_OUT_DIR", "")',
        "",
    ]
    for ds in pl.datasets:
        folder, fname = input_file(ds)
        if folder == "raw":
            lines.append(f'{ds} = sdtm.load_raw_edc_csv(DIRS["raw"] / "{fname}", domain_hint="{ds}")')
        else:
            lines.append(f'{ds} = Table.from_csv(DIRS["{folder}"] / "{fname}", dataset="{ds}")')
    lines += body
    outputs = dict(pl.named)
    if pl.result and pl.result not in outputs.values():
        outputs["result"] = pl.result
    lines += ["", "if OUT_DIR:", "    Path(OUT_DIR).mkdir(parents=True, exist_ok=True)"]
    lines += [f'    {var}.to_csv(Path(OUT_DIR) / "{name}.csv")' for name, var in outputs.items()]
    return "\n".join(lines).rstrip() + "\n"


def to_code(graph: dict, lang: str) -> str:
    """Compile ``graph`` to ``lang``: ``python``, ``r`` or ``sas``."""
    from ..compiler import to_python

    lang = lang.lower()
    if lang in ("python", "py"):
        return to_python(graph)
    if lang == "r":
        return to_r(graph)
    if lang == "sas":
        return to_sas(graph)
    raise ValueError(f"unknown language {lang!r}; choose from {', '.join(LANGUAGES)}")
