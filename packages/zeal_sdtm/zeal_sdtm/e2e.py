# SPDX-License-Identifier: MIT
"""End to end: raw EDC -> SDTM -> ADaM -> TLG in one run, with its conformance report and checks.

``run_study`` runs the ``ZEAL_RAW_TLG`` pipeline (``graph.raw_tlg_graph``) on raw EDC: seven
SDTM lanes (DM, SUPPDM, EX, DS, AE, VS, LB, with ``--DY`` / ``--SEQ``), ADSL, ADAE and the two
tables. The conformance rules run on the DM, AE, EX and LB the pipeline produced.
``verify_compiled`` executes the compiled Python script (``compiler.to_python``) and compares
every named dataset with the runner, cell by cell. ``write_study`` writes everything to a folder:

    sdtm/dm.csv ... lb.csv       adam/adsl.csv, adae.csv      tlg/t_demog.csv, .txt, .html ...
    conformance.json / .txt      pipeline.py / .R / .sas / .json      study.json (the summary)

    from zeal_sdtm import e2e
    run = e2e.run_study()                       # the bundled raw EDC
    run.ok, run.tables["t_ae"], run.conformance.summary()
    e2e.write_study(run, "out")
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import compiler, conformance, fixtures, graph, runner, tlg
from .table import Table

#: Named outputs of the end-to-end graph by layer.
LAYERS: dict[str, tuple[str, ...]] = {
    "sdtm": ("dm", "suppdm", "ex", "ds", "ae", "vs", "lb"),
    "adam": ("adsl", "adae"),
    "tlg": ("t_demog", "t_ae"),
}
#: SDTM datasets checked by the conformance rules.
CHECKED = ("DM", "AE", "EX", "LB")


@dataclass
class StudyRun:
    """One end-to-end run: the graph, the runner result, every named dataset and the checks."""

    graph: dict[str, Any]
    result: runner.Result
    datasets: dict[str, Table] = field(default_factory=dict)
    conformance: conformance.Report = field(default_factory=conformance.Report)
    problems: list[str] = field(default_factory=list)

    @property
    def failed_nodes(self) -> dict[str, str]:
        nodes = {n["id"]: n for n in self.graph["nodes"]}
        out = {}
        for nid, st in self.result.status["nodes"].items():
            if st["state"] != "ok":
                n = nodes.get(nid, {})
                out[nid] = f"{n.get('fn') or n.get('dataset')}: {st.get('error') or st['state']}"
        return out

    @property
    def ok(self) -> bool:
        """Every block ran, and the conformance check found no ERROR."""
        return not self.failed_nodes and self.conformance.ok and not self.problems

    @property
    def tables(self) -> dict[str, Table]:
        return {k: v for k, v in self.datasets.items() if k in LAYERS["tlg"]}

    def summary(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "template": self.graph.get("template"),
            "nodes": len(self.graph["nodes"]),
            "failed": self.failed_nodes,
            "datasets": {layer: {n: self.datasets[n].nrows for n in names if n in self.datasets}
                         for layer, names in LAYERS.items()},
            "conformance": {k: v for k, v in self.conformance.summary().items() if k != "by_rule"},
            "problems": list(self.problems),
        }


def run_study(raw: dict[str, Table] | None = None, *, raw_dir: str | Path | None = None,
              g: dict[str, Any] | None = None) -> StudyRun:
    """Run the end-to-end pipeline on raw EDC (``raw`` tables, a ``raw_dir`` folder, or the bundled raw EDC)."""
    if raw is None:
        raw = fixtures.read_raw_edc_fixtures(raw_dir)
    g = g or graph.raw_tlg_graph()
    res = runner.run(g, raw)
    named = {n["name"]: n["id"] for n in g["nodes"] if n.get("name")}
    datasets = {name: res.value(nid) for name, nid in named.items() if res.value(nid) is not None}
    checked = {d: datasets[d.lower()] for d in CHECKED if d.lower() in datasets}
    report = conformance.check(checked)
    missing = [d for d in CHECKED if d not in checked]
    if missing:
        report.input_problems.append(f"not produced by the pipeline, so not checked: {', '.join(missing)}")
    return StudyRun(graph=g, result=res, datasets=datasets, conformance=report)  # type: ignore[arg-type]


def verify_compiled(run: StudyRun, raw: dict[str, Table]) -> list[str]:
    """Execute ``compiler.to_python(run.graph)`` on ``raw`` and compare every named dataset with the run."""
    code = compiler.to_python(run.graph)
    env: dict[str, Any] = dict(raw)
    try:
        exec(compile(code, "<zeal_sdtm e2e>", "exec"), env)  # noqa: S102 - our own generated code
    except Exception as exc:  # noqa: BLE001 - report, do not crash
        return [f"the compiled script failed: {type(exc).__name__}: {exc}"]
    problems = []
    for name, table in run.datasets.items():
        got = env.get(name)
        if not isinstance(got, Table):
            problems.append(f"{name}: not made by the compiled script")
        elif not got.equals(table):
            problems.append(f"{name}: the compiled script's dataset differs from the runner's")
    return problems


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def write_study(run: StudyRun, folder: str | Path, *, programs: bool = True) -> dict[str, Any]:
    """Write every dataset, the tables, the conformance report and the programs; return the manifest."""
    from .codegen import to_python_script, to_r, to_sas

    out = Path(folder)
    files: dict[str, dict[str, Any]] = {}

    def put(rel: str, text: str | None = None, table: Table | None = None) -> None:
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if table is not None:
            table.to_csv(p)
        else:
            p.write_text(text or "", encoding="utf-8")
        files[rel] = {"bytes": p.stat().st_size, "sha256": _sha(p)}

    for layer, names in LAYERS.items():
        for name in names:
            t = run.datasets.get(name)
            if t is None:
                continue
            put(f"{layer}/{name}.csv", table=t)
            if layer == "tlg":
                put(f"tlg/{name}.txt", tlg.render_text(t))
                put(f"tlg/{name}.html", "<!doctype html><meta charset=\"utf-8\"><title>" + name + "</title>\n"
                    + tlg.render_html(t) + "\n")
    put("conformance.json", run.conformance.to_json())
    put("conformance.txt", run.conformance.to_text())
    if programs:
        put("pipeline.json", json.dumps(run.graph, indent=1) + "\n")
        put("pipeline.py", to_python_script(run.graph))
        put("pipeline.R", to_r(run.graph))
        put("pipeline.sas", to_sas(run.graph))
    manifest = {**run.summary(), "files": files}
    (out / "study.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest
