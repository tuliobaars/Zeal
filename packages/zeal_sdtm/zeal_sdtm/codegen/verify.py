# SPDX-License-Identifier: MIT
"""Double-programming check: compare the datasets of a generated R / SAS program with the Python run.

The R or SAS program writes every named dataset of the pipeline as CSV into a
folder (``ZEAL_OUT_DIR``); ``compare_outputs`` checks them cell by cell against
the Python runner: same columns in the same order, same rows in the same order,
numbers equal (to 1e-9), dates as ``YYYY-MM-DD`` and datetimes as ``YYYY-MM-DDTHH:MM:SS``.
"""
from __future__ import annotations

import datetime as dt
import math
import tempfile
from pathlib import Path
from typing import Any

from .. import fixtures, runner, sdtm
from ..graph import nodes_by_id
from ..table import Table, is_missing


def _expected(v: Any) -> Any:
    if v is None or (isinstance(v, float) and math.isnan(v)) or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, dt.datetime):
        return v.strftime("%Y-%m-%dT%H:%M:%S")
    if isinstance(v, dt.date):
        return v.isoformat()
    return v


def _same(exp: Any, got: Any) -> bool:
    exp = _expected(exp)
    got = None if is_missing(got) else got
    if exp is None or got is None:
        return exp is None and got is None
    if isinstance(exp, bool):
        return str(got).upper() in (("TRUE", "Y") if exp else ("FALSE", "N"))
    if isinstance(exp, (int, float)):
        try:
            g = float(got)
        except ValueError:
            return False
        return math.isclose(float(exp), g, rel_tol=1e-9, abs_tol=1e-9)
    return str(exp) == str(got)


def compare_table(expected: Table, path: str | Path, name: str = "", *, limit: int = 10) -> list[str]:
    """Differences between a Python table and a CSV written by R or SAS (empty when identical)."""
    label = name or Path(path).stem
    p = Path(path)
    if not p.is_file():
        return [f"{label}: no output file {p.name}"]
    got = Table.from_csv(p)
    got_cols = [c.upper() for c in got.columns]
    problems: list[str] = []
    if got_cols != expected.columns:
        missing = [c for c in expected.columns if c not in got_cols]
        extra = [c for c in got_cols if c not in expected.columns]
        problems.append(
            f"{label}: columns differ" + (f"; missing {', '.join(missing)}" if missing else "")
            + (f"; extra {', '.join(extra)}" if extra else "") + ("" if missing or extra else "; order differs")
        )
    if got.nrows != expected.nrows:
        problems.append(f"{label}: {got.nrows} rows, expected {expected.nrows}")
        return problems
    col_of = {c.upper(): c for c in got.columns}
    for c in expected.columns:
        if c not in col_of:
            continue
        ev, gv = expected[c], got[col_of[c]]
        bad = [i for i in range(expected.nrows) if not _same(ev[i], gv[i])]
        if bad:
            i = bad[0]
            problems.append(f"{label}.{c}: {len(bad)} cell(s) differ, e.g. row {i + 1}: expected {_expected(ev[i])!r}, got {gv[i]!r}")
            if len(problems) >= limit:
                break
    return problems


def python_outputs(graph: dict[str, Any], datasets: dict[str, Table]) -> dict[str, Table]:
    """Named datasets of a pipeline run in Python (the names the R / SAS program writes)."""
    res = runner.run(graph, datasets)
    bad = {nid: s.get("error") for nid, s in res.status["nodes"].items() if s["state"] != "ok"}
    if bad:
        raise RuntimeError(f"the Python run failed: {bad}")
    nodes = nodes_by_id(graph)
    out = {n["name"]: res.values[n["id"]] for n in nodes.values() if n.get("name") and n["id"] in res.values}
    rid = res.status.get("result")
    if rid and res.values.get(rid) is not None and not any(res.values[rid] is t for t in out.values()):
        out["result"] = res.values[rid]
    return out


def prepare_inputs(
    graph: dict[str, Any],
    workdir: str | Path,
    *,
    raw_dir: str | Path | None = None,
    sdtm_dir: str | Path | None = None,
) -> tuple[dict[str, Table], dict[str, str]]:
    """Write every input dataset of ``graph`` as CSV under ``workdir`` and read them back.

    Raw EDC extracts come from ``raw_dir``; SDTM datasets are mapped from that raw EDC
    when the pipeline starts from raw data, otherwise taken from ``sdtm_dir`` (the bundled
    SDTM by default); ADSL is derived from SDTM when the pipeline reads it. Returns the
    datasets (as the Python runner reads them) and the folders for ``ZEAL_RAW_DIR`` /
    ``ZEAL_SDTM_DIR`` / ``ZEAL_ADAM_DIR``, so Python, R and SAS read identical files.
    """
    work = Path(workdir)
    names = {n["dataset"] for n in graph.get("nodes", []) if n.get("type") == "dataset"}
    raw_src = Path(raw_dir or fixtures.RAW_EDC_DIR)
    dirs = {"raw": str(raw_src), "sdtm": str(work / "sdtm"), "adam": str(work / "adam")}
    out: dict[str, Table] = {}
    raw: dict[str, Table] = {}
    if any(n.startswith("RAW_") for n in names):
        raw = sdtm.load_raw_edc(raw_src, require_ae=False, extracts="all")
        out.update({k: v for k, v in raw.items() if k in names})
    sdtm_names = {n for n in names if not n.startswith(("RAW_", "AD"))}
    needs_sdtm = sdtm_names | ({"DM", "SUPPDM", "EX", "DS", "AE", "VS"} if any(n.startswith("AD") for n in names) else set())
    if needs_sdtm:
        if raw:
            source = sdtm.map_raw_to_sdtm(raw)
        else:
            source = fixtures.read_sdtm_fixtures(sdtm_dir)
        (work / "sdtm").mkdir(parents=True, exist_ok=True)
        for name in needs_sdtm:
            if name in source:
                source[name].to_csv(work / "sdtm" / f"{name.lower()}.csv")
        sdtm_read = {n: Table.from_csv(work / "sdtm" / f"{n.lower()}.csv", dataset=n)
                     for n in needs_sdtm if (work / "sdtm" / f"{n.lower()}.csv").is_file()}
        out.update({k: v for k, v in sdtm_read.items() if k in sdtm_names})
        if any(n.startswith("AD") for n in names):
            from ..graph import adsl_graph

            adsl = runner.run(adsl_graph(), sdtm_read).result
            if adsl is None:
                raise RuntimeError("could not derive ADSL for this pipeline")
            (work / "adam").mkdir(parents=True, exist_ok=True)
            adsl.to_csv(work / "adam" / "adsl.csv")
            out["ADSL"] = Table.from_csv(work / "adam" / "adsl.csv", dataset="ADSL")
    return out, dirs


def compare_outputs(graph: dict[str, Any], out_dir: str | Path, datasets: dict[str, Table]) -> list[str]:
    """Compare every named dataset written to ``out_dir`` with the Python run."""
    problems: list[str] = []
    for name, table in python_outputs(graph, datasets).items():
        problems += compare_table(table, Path(out_dir) / f"{name}.csv", name)
    return problems


def verify_r(graph: dict[str, Any], *, raw_dir: str | Path | None = None,
             sdtm_dir: str | Path | None = None) -> dict[str, Any]:
    """Run the generated R program and compare its datasets with Python: ``{"ok", "problems", "log"}``."""
    from . import to_r
    from .rrun import run_r

    with tempfile.TemporaryDirectory() as work:
        datasets, dirs = prepare_inputs(graph, work, raw_dir=raw_dir, sdtm_dir=sdtm_dir)
        out = Path(work) / "out"
        env = {"ZEAL_RAW_DIR": dirs["raw"], "ZEAL_SDTM_DIR": dirs["sdtm"], "ZEAL_ADAM_DIR": dirs["adam"], "ZEAL_OUT_DIR": str(out)}
        ok, log = run_r(to_r(graph), env)
        if not ok:
            return {"ok": False, "problems": ["the R program failed"], "log": log}
        problems = compare_outputs(graph, out, datasets)
    return {"ok": not problems, "problems": problems, "log": log}


def verify_outputs(graph: dict[str, Any], out_dir: str | Path, *, raw_dir: str | Path | None = None,
                   sdtm_dir: str | Path | None = None) -> dict[str, Any]:
    """Compare datasets written by a program run elsewhere (e.g. the SAS program) with Python."""
    with tempfile.TemporaryDirectory() as work:
        datasets, _ = prepare_inputs(graph, work, raw_dir=raw_dir, sdtm_dir=sdtm_dir)
        problems = compare_outputs(graph, out_dir, datasets)
    return {"ok": not problems, "problems": problems}
