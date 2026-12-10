# SPDX-License-Identifier: MIT
"""Command-line interface for zeal_sdtm (stdlib argparse only)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Callable, Sequence

from . import __version__, contracts, fixtures, graph, runner, sdtm, server, tlg


def _pipelines() -> dict[str, Callable[[], dict]]:
    out: dict[str, Callable[[], dict]] = {
        "sdtm_study": graph.sdtm_study_graph,
        "sdtm_full": graph.sdtm_full_graph,
        "sdtm_all": graph.sdtm_all_graph,
        "sdtm_events": lambda: graph.sdtm_group_graph("events"),
        "sdtm_interventions": lambda: graph.sdtm_group_graph("interventions"),
        "sdtm_findings": lambda: graph.sdtm_group_graph("findings"),
        "sdtm_dm": graph.sdtm_dm_graph,
        "sdtm_ae": graph.sdtm_ae_graph,
        "sdtm_ex": graph.sdtm_ex_graph,
        "sdtm_lb": graph.sdtm_lb_graph,
    }
    for dom in graph.EXTENDED_DOMAINS:
        out[f"sdtm_{dom.lower()}"] = (lambda d=dom: graph.sdtm_domain_graph(d))
    out.update({"adsl": graph.adsl_graph, "adae": graph.adae_graph, "study": graph.study_graph})
    # end to end from raw EDC: SDTM -> ADSL, -> ADSL + ADAE, -> ADaM + tables (TLG)
    out.update({"raw_adsl": graph.raw_adsl_graph, "raw_study": graph.raw_study_graph, "raw_tlg": graph.raw_tlg_graph,
                "e2e": graph.raw_tlg_graph})
    return out


PIPELINES = list(_pipelines())
#: Single-domain SDTM pipelines that read an SDTM DM dataset (mapped from RAW_DM for the CLI run).
_NEEDS_DM = {"sdtm_ae", "sdtm_ex", "sdtm_lb", *(f"sdtm_{d.lower()}" for d in graph.EXTENDED_DOMAINS)}


def _templates() -> dict[str, dict]:
    return {t["id"]: t for t in graph.templates_catalog()}


def _select_graph(name: str) -> dict:
    """A built-in pipeline (``sdtm_all``, ``adsl``, ...) or a gallery template id (``ZEAL_RAW_STUDY``)."""
    choices = _pipelines()
    if name in choices:
        return choices[name]()
    if name.lower().endswith(".json") and Path(name).is_file():
        return json.loads(Path(name).read_text(encoding="utf-8"))
    templates = _templates()
    if name.upper() in templates:
        return templates[name.upper()]["graph"]
    raise ValueError(f"unknown pipeline {name!r}; choose from {', '.join(sorted(choices))} or a template id "
                     f"({', '.join(sorted(templates))})")


def cmd_map_sdtm(args: argparse.Namespace) -> int:
    from . import conformance

    raw = fixtures.read_raw_edc_fixtures(args.input)
    errors: dict[str, str] = {}
    if args.conformance:
        # map everything that can be mapped; the conformance report says what is wrong
        mapped = sdtm.map_raw_to_sdtm(raw, study_id=args.study_id, validate=False, errors=errors)
    else:
        mapped = sdtm.map_raw_to_sdtm(raw, study_id=args.study_id)
        contracts.validate_sdtm(mapped, contract=contracts.sdtm_contract(tuple(mapped)), require_all=False)
    out_dir = Path(args.output)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = {}
    for dom, tbl in mapped.items():
        path = tbl.to_csv(out_dir / f"{dom.lower()}.csv")
        summary[dom] = {"rows": tbl.nrows, "cols": tbl.ncols, "path": str(path)}
    payload: dict = {"status": "ok", "domains": summary}
    code = 0
    if args.conformance:
        report = conformance.check(mapped)
        for dom, msg in errors.items():
            report.findings.insert(0, conformance.Finding("ZC-MAP-001", conformance.ERROR, dom, f"{dom} could not be mapped: {msg}"))
        report.write(out_dir / "conformance.json")
        report.write(out_dir / "conformance.txt")
        payload["conformance"] = {k: v for k, v in report.summary().items() if k != "by_rule"} | {
            "report": str(out_dir / "conformance.json")}
        payload["status"] = "ok" if report.ok else "errors"
        code = 0 if report.ok else 1
    print(json.dumps(payload, indent=2))
    return code


def cmd_check_sdtm(args: argparse.Namespace) -> int:
    from . import conformance

    if args.list_rules:
        for r in conformance.rules_catalog():
            print(f"{r['id']:<11} {r['severity']:<7} {r['category']:<11} {', '.join(r['domains']):<14} {r['title']}")
        return 0
    domains = [d.strip() for d in args.domains.split(",")] if args.domains else None
    rules = [r.strip() for r in args.rules.split(",")] if args.rules else None
    if args.sdtm:
        report = conformance.check_folder(args.sdtm, domains=domains, rules=rules)
    else:
        try:
            raw = fixtures.read_raw_edc_fixtures(args.raw_edc)
        except sdtm.EDCLoadError as exc:
            report = conformance.check({}, domains=domains, rules=rules)
            report.input_problems.insert(0, str(exc))
        else:
            report, _ = conformance.check_raw_edc(raw, domains=domains, rules=rules)
    text = {"json": report.to_json, "csv": report.to_csv}.get(args.format, report.to_text)()
    sys.stdout.write(text)
    if args.output:
        report.write(args.output)
    if args.fail_on == "never":
        return 0
    failed = report.errors > 0 or (args.fail_on == "warning" and report.warnings > 0)
    return 1 if failed or not report.complete else 0


def cmd_e2e(args: argparse.Namespace) -> int:
    """Raw EDC -> SDTM -> ADaM -> TLG: run, check conformance, verify the compiled Python, write everything."""
    from . import e2e

    out = Path(args.output)
    if args.generate:
        raw_dir = out / "raw_edc"
        fixtures.write_raw_edc_fixtures(raw_dir, n_subjects=args.subjects, seed=args.seed, study_id=args.study_id)
    else:
        raw_dir = Path(args.raw_edc) if args.raw_edc else fixtures.RAW_EDC_DIR
    raw = fixtures.read_raw_edc_fixtures(raw_dir)
    run = e2e.run_study(raw)
    if not args.no_verify:
        problems = e2e.verify_compiled(run, raw)
        run.problems += problems
    manifest = e2e.write_study(run, out)
    report = run.conformance
    failed = bool(run.failed_nodes or run.problems)
    if args.fail_on == "error":
        failed = failed or report.errors > 0
    elif args.fail_on == "warning":
        failed = failed or report.errors > 0 or report.warnings > 0
    payload = {k: v for k, v in manifest.items() if k != "files"}
    payload.update({
        "raw_edc": str(raw_dir),
        "output": str(out),
        "compiled_python_matches_runner": None if args.no_verify else not any("compiled" in p for p in run.problems),
        "files": len(manifest["files"]),
        "status": "failed" if failed else "ok",
    })
    print(json.dumps(payload, indent=2))
    if args.show_tables:
        for name, t in run.tables.items():
            print(f"\n{tlg.render_text(t)}", file=sys.stderr)
    return 1 if failed else 0


def cmd_manifest(args: argparse.Namespace) -> int:
    """The integration manifest for the main Zeal program; --check validates every payload against the schemas."""
    from . import integration

    payload: dict = integration.manifest()
    code = 0
    if args.check:
        problems = integration.check_all(run_templates=not args.quick)
        payload["protocol_check"] = {"ok": not problems, "problems": problems}
        code = 0 if not problems else 1
    text = json.dumps(payload, indent=2) + "\n"
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return code


def cmd_run(args: argparse.Namespace) -> int:
    import tempfile

    from .codegen.verify import prepare_inputs

    g = _select_graph(args.pipeline)
    with tempfile.TemporaryDirectory() as work:
        datasets, _ = prepare_inputs(g, work, raw_dir=args.raw_edc, sdtm_dir=args.sdtm)
    res = runner.run(g, datasets)
    if args.output and res.result is not None:
        res.result.to_csv(args.output)
    ok = all(v["state"] == "ok" for v in res.status["nodes"].values())
    payload = {
        "pipeline": args.pipeline,
        "ok": ok,
        "result": res.status["result"],
        "rows": res.result.nrows if res.result is not None else 0,
        "cols": res.result.ncols if res.result is not None else 0,
    }
    print(json.dumps(payload, indent=2))
    return 0 if ok else 1


def cmd_compile(args: argparse.Namespace) -> int:
    from .codegen import to_code

    g = _select_graph(args.pipeline)
    code = to_code(g, args.lang)
    if args.output:
        Path(args.output).write_text(code, encoding="utf-8")
    else:
        sys.stdout.write(code)
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    from .codegen.verify import verify_outputs, verify_r

    g = _select_graph(args.pipeline)
    # inside a study folder made by `init`, its own inputs are the default
    if args.raw_edc is None and Path("raw_edc").is_dir():
        args.raw_edc = "raw_edc"
    if args.sdtm is None and Path("sdtm").is_dir() and not any(
            n.get("dataset", "").startswith("RAW_") for n in g.get("nodes", [])):
        args.sdtm = "sdtm"
    if args.lang == "r":
        if args.outputs:
            report = verify_outputs(g, args.outputs, raw_dir=args.raw_edc, sdtm_dir=args.sdtm)
        else:
            report = verify_r(g, raw_dir=args.raw_edc, sdtm_dir=args.sdtm)
    else:
        if not args.outputs:
            print("SAS is not run by zeal_sdtm: run the program (compile --lang sas) with ZEAL_OUT_DIR set, "
                  "then pass that folder with --outputs.", file=sys.stderr)
            return 2
        report = verify_outputs(g, args.outputs, raw_dir=args.raw_edc, sdtm_dir=args.sdtm)
    print(json.dumps({"pipeline": args.pipeline, "lang": args.lang, "ok": report["ok"], "problems": report["problems"]}, indent=2))
    if not report["ok"] and report.get("log"):
        print(report["log"][-3000:], file=sys.stderr)
    return 0 if report["ok"] else 1


def cmd_templates(args: argparse.Namespace) -> int:
    rows = [{"id": t["id"], "category": t["category"], "title": t["title"], "lanes": t["lanes"], "blocks": t["blocks"],
             "default": t["default"]} for t in graph.templates_catalog()]
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    for cat in graph.TEMPLATE_CATEGORIES:
        print(f"\n{cat}")
        for r in (r for r in rows if r["category"] == cat):
            star = " (homepage)" if r["default"] else ""
            print(f"  {r['id']:<26} {r['title']}{star}\n  {'':<26} lanes: {', '.join(r['lanes'])}")
    print("\nStart a project from one: python3 -m zeal_sdtm init <folder> --template <id>")
    return 0


def init_project(folder: str | Path, template: str, *, subjects: int = 24, seed: int = 2026,
                 study_id: str = "STUDY-001") -> dict:
    """A ready-to-run study folder from a template: inputs, the pipeline in Python, R and SAS, and a README."""
    from .codegen import to_python_script, to_r, to_sas
    from .codegen.verify import prepare_inputs

    dest = Path(folder)
    if dest.exists() and any(dest.iterdir()):
        raise ValueError(f"{dest} is not empty")
    t = _templates().get(template.upper())
    if t is None:
        raise ValueError(f"unknown template {template!r}; see: python3 -m zeal_sdtm templates")
    g = t["graph"]
    dest.mkdir(parents=True, exist_ok=True)
    raw_dir = dest / "raw_edc"
    if any(n["dataset"].startswith("RAW_") for n in g["nodes"] if n.get("type") == "dataset"):
        fixtures.write_raw_edc_fixtures(raw_dir, n_subjects=subjects, seed=seed, study_id=study_id)
    datasets, _ = prepare_inputs(g, dest, raw_dir=raw_dir if raw_dir.exists() else None)
    (dest / "pipeline.json").write_text(json.dumps(g, indent=1) + "\n", encoding="utf-8")
    (dest / "pipeline.py").write_text(to_python_script(g), encoding="utf-8")
    (dest / "pipeline.R").write_text(to_r(g), encoding="utf-8")
    (dest / "pipeline.sas").write_text(to_sas(g), encoding="utf-8")
    inputs = sorted({n["dataset"] for n in g["nodes"] if n.get("type") == "dataset"})
    readme = f"""# {t['title']}

{t['description']}

Started from the Zeal template `{t['id']}` ({t['category']}). Inputs: {', '.join(inputs)}.

| File | What |
| --- | --- |
| `pipeline.py` | The pipeline in Python (needs the `zeal_sdtm` package) |
| `pipeline.R` | The same pipeline in base R, no packages |
| `pipeline.sas` | The same pipeline in Base SAS |
| `pipeline.json` | The block graph (what the canvas edits) |
| `raw_edc/`, `sdtm/`, `adam/` | Input datasets (CSV) |

## Run it

Each program reads its inputs from `raw_edc/`, `sdtm/` and `adam/` (or the folders in
`ZEAL_RAW_DIR`, `ZEAL_SDTM_DIR`, `ZEAL_ADAM_DIR`) and, when `ZEAL_OUT_DIR` is set,
writes every dataset it builds as CSV there:

```bash
ZEAL_OUT_DIR=out_py  python3 pipeline.py
ZEAL_OUT_DIR=out_r   Rscript pipeline.R
ZEAL_OUT_DIR=out_sas sas pipeline.sas        # or %include it in a SAS session after %let / options
```

## Check that R and SAS agree with Python (double programming)

```bash
python3 -m zeal_sdtm verify pipeline.json --lang r                      # runs R and compares cell by cell
python3 -m zeal_sdtm verify pipeline.json --lang sas --outputs out_sas  # compares the SAS outputs
```

Inputs were generated with seed {seed} for {subjects} subjects (study {study_id}).
"""
    (dest / "README.md").write_text(readme, encoding="utf-8")
    return {"folder": str(dest), "template": t["id"], "inputs": inputs,
            "files": sorted(str(p.relative_to(dest)) for p in dest.rglob("*") if p.is_file())}


def cmd_init(args: argparse.Namespace) -> int:
    info = init_project(args.folder, args.template, subjects=args.subjects, seed=args.seed, study_id=args.study_id)
    print(json.dumps({k: v for k, v in info.items() if k != "files"} | {"files": len(info["files"])}, indent=2))
    return 0


def cmd_generate_fixtures(args: argparse.Namespace) -> int:
    manifest = fixtures.write_raw_edc_fixtures(
        args.output,
        n_subjects=args.subjects,
        seed=args.seed,
        study_id=args.study_id,
    )
    print(json.dumps(manifest, indent=2))
    return 0


def cmd_export_web(args: argparse.Namespace) -> int:
    html_text = server.build_offline_html(raw_edc_dir=args.raw_edc, sdtm_dir=args.sdtm)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html_text, encoding="utf-8")
    print(json.dumps({"status": "ok", "output": str(out), "bytes": len(html_text.encode("utf-8"))}))
    return 0


def quickstart(
    output: str | Path = "zeal_out",
    *,
    subjects: int = 24,
    seed: int = 2026,
    study_id: str = "STUDY-001",
    log: Callable[[str], None] = print,
) -> dict:
    """Generate raw EDC, map and validate every SDTM dataset, build ADSL and ADAE and the tables (TLG) from
    it, check SDTM conformance, write the end-to-end pipeline in Python, R and SAS, and export the offline
    canvas. Returns a summary; every artifact is written under ``output``."""
    from . import e2e
    from .codegen import to_python_script, to_r, to_sas

    out = Path(output)
    raw_dir, sdtm_dir, adam_dir, tlg_dir = out / "raw_edc", out / "sdtm", out / "adam", out / "tlg"
    summary: dict = {"output": str(out.resolve())}

    manifest = fixtures.write_raw_edc_fixtures(raw_dir, n_subjects=subjects, seed=seed, study_id=study_id)
    summary["raw_edc"] = {"folder": str(raw_dir), "files": len(manifest["files"])}
    log(f"[1/6] Generated {len(manifest['files'])} raw EDC extracts for {subjects} subjects -> {raw_dir}")

    raw = fixtures.read_raw_edc_fixtures(raw_dir)
    mapped = sdtm.map_raw_to_sdtm(raw)
    contracts.validate_sdtm(mapped, contract=contracts.sdtm_contract(tuple(mapped)), require_all=True)
    for dom, tbl in mapped.items():
        tbl.to_csv(sdtm_dir / f"{dom.lower()}.csv")
    summary["sdtm"] = {"folder": str(sdtm_dir), "domains": {d: t.nrows for d, t in mapped.items()}}
    log(f"[2/6] Mapped and validated {len(mapped)} SDTM datasets ({', '.join(mapped)}) -> {sdtm_dir}")

    runs = {}
    for name in ("sdtm_study", "sdtm_all", "raw_study"):
        res = runner.run(_select_graph(name), raw)
        runs[name] = all(v["state"] == "ok" for v in res.status["nodes"].values())
    study = e2e.run_study(raw)
    runs["raw_tlg"] = not study.failed_nodes
    adam_rows = {}
    for name in ("adsl", "adae"):
        tbl = study.datasets.get(name)
        if tbl is not None:
            tbl.to_csv(adam_dir / f"{name}.csv")
            adam_rows[name.upper()] = tbl.nrows
    summary["pipelines"] = runs
    summary["adam"] = {"folder": str(adam_dir), "datasets": adam_rows}
    log("[3/6] Ran pipelines: " + ", ".join(f"{k} {'ok' if v else 'FAILED'}" for k, v in runs.items())
        + f"; ADSL {adam_rows.get('ADSL', 0)} subjects, ADAE {adam_rows.get('ADAE', 0)} events -> {adam_dir}")

    tlg_dir.mkdir(parents=True, exist_ok=True)
    for name, t in study.tables.items():
        t.to_csv(tlg_dir / f"{name}.csv")
        (tlg_dir / f"{name}.txt").write_text(tlg.render_text(t), encoding="utf-8")
    study.conformance.write(out / "conformance.json")
    study.conformance.write(out / "conformance.txt")
    rep = study.conformance
    summary["tlg"] = {"folder": str(tlg_dir), "tables": {n: t.nrows for n, t in study.tables.items()}}
    summary["conformance"] = {"ok": rep.ok, "errors": rep.errors, "warnings": rep.warnings,
                              "report": str(out / "conformance.json")}
    log(f"[4/6] Tables {', '.join(study.tables)} -> {tlg_dir}; SDTM conformance "
        f"{'PASS' if rep.ok else 'FAIL'} ({rep.errors} error(s), {rep.warnings} warning(s)) -> {out}/conformance.txt")

    g = study.graph
    programs = {"pipeline.py": to_python_script(g), "pipeline.R": to_r(g), "pipeline.sas": to_sas(g)}
    for fname, code in programs.items():
        (out / fname).write_text(code, encoding="utf-8")
    summary["programs"] = sorted(str(out / f) for f in programs)
    log(f"[5/6] Wrote the raw EDC -> SDTM -> ADaM -> TLG pipeline as Python, R and SAS -> {out}/pipeline.{{py,R,sas}}")

    html_path = out / "zeal_sdtm_offline.html"
    html_path.write_text(server.build_offline_html(raw_edc_dir=raw_dir), encoding="utf-8")
    summary["offline_html"] = str(html_path)
    log(f"[6/6] Exported the offline canvas -> {html_path}")
    summary["ok"] = all(runs.values()) and rep.ok
    return summary


def cmd_quickstart(args: argparse.Namespace) -> int:
    summary = quickstart(args.output, subjects=args.subjects, seed=args.seed, study_id=args.study_id)
    if not summary["ok"]:
        print("Quickstart finished with pipeline errors; see the summary above.")
        return 1
    if args.no_serve:
        print(json.dumps(summary, indent=2))
        return 0
    httpd = server.create_server(host=args.host, port=args.port, raw_edc_dir=Path(args.output) / "raw_edc")
    url = f"http://{args.host}:{args.port}/"
    print(f"Serving the canvas at {url} (Ctrl+C to stop)")
    if args.open:
        import webbrowser

        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    httpd = server.create_server(
        host=args.host,
        port=args.port,
        raw_edc_dir=args.raw_edc,
        sdtm_dir=args.sdtm,
    )
    print(f"zeal_sdtm v{__version__} listening on {args.host}:{args.port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="zeal_sdtm", description="Pure-Python clinical SDTM & ADaM block-graph runtime")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    p_qs = sub.add_parser("quickstart", help="One command: generate raw EDC, map all SDTM domains, run, compile, export, serve")
    p_qs.add_argument("--output", default="zeal_out", help="Folder for every artifact (default: ./zeal_out)")
    p_qs.add_argument("--subjects", type=int, default=24, help="Number of synthetic subjects")
    p_qs.add_argument("--seed", type=int, default=2026, help="Random seed")
    p_qs.add_argument("--study-id", default="STUDY-001", help="Study identifier")
    p_qs.add_argument("--host", default="127.0.0.1")
    p_qs.add_argument("--port", type=int, default=8765)
    p_qs.add_argument("--no-serve", action="store_true", help="Build the artifacts and exit without starting the server")
    p_qs.add_argument("--open", action="store_true", help="Open the canvas in the default browser")
    p_qs.set_defaults(func=cmd_quickstart)

    p_map = sub.add_parser("map-sdtm", help="Map raw EDC CSVs to validated SDTM CSVs (all 19 domains present)")
    p_map.add_argument("--input", default=None, help="Raw EDC folder (default: fixtures/raw_edc)")
    p_map.add_argument("--output", required=True, help="Output folder for dm.csv, ae.csv, ... (one CSV per SDTM domain)")
    p_map.add_argument("--study-id", default=None, help="Optional STUDYID override")
    p_map.add_argument("--conformance", action="store_true",
                       help="Run the conformance rules instead of stopping at the first invalid domain; writes "
                            "conformance.json / .txt next to the CSVs and exits with 1 when there are ERROR findings")
    p_map.set_defaults(func=cmd_map_sdtm)

    p_chk = sub.add_parser("check-sdtm", help="SDTM conformance check: ERROR / WARNING findings for DM, AE, EX and LB")
    src = p_chk.add_mutually_exclusive_group()
    src.add_argument("--sdtm", default=None, help="Folder of SDTM CSVs (dm.csv, ae.csv, ex.csv, lb.csv)")
    src.add_argument("--raw-edc", default=None, help="Raw EDC folder: mapped to SDTM, then checked (default: the bundled raw EDC)")
    p_chk.add_argument("--domains", default=None, help="Comma-separated domains to check (default DM,AE,EX,LB)")
    p_chk.add_argument("--rules", default=None, help="Comma-separated rule ids to run (default: all)")
    p_chk.add_argument("--format", choices=["text", "json", "csv"], default="text")
    p_chk.add_argument("--output", default=None, help="Also write the report (.json, .csv or text by suffix)")
    p_chk.add_argument("--fail-on", choices=["error", "warning", "never"], default="error",
                       help="Exit with 1 on ERROR findings (default), on any finding, or never")
    p_chk.add_argument("--list-rules", action="store_true", help="List the rule catalog and exit")
    p_chk.set_defaults(func=cmd_check_sdtm)

    p_e2e = sub.add_parser("e2e", help="Raw EDC -> SDTM -> ADaM -> TLG: run, conformance, compiled-code check, write all")
    p_e2e.add_argument("--output", default="zeal_e2e", help="Folder for sdtm/, adam/, tlg/, conformance and programs")
    src_e2e = p_e2e.add_mutually_exclusive_group()
    src_e2e.add_argument("--raw-edc", default=None, help="Raw EDC folder (default: the bundled raw EDC)")
    src_e2e.add_argument("--generate", action="store_true", help="Generate a new synthetic raw EDC into OUTPUT/raw_edc first")
    p_e2e.add_argument("--subjects", type=int, default=24, help="With --generate: number of subjects")
    p_e2e.add_argument("--seed", type=int, default=2026, help="With --generate: random seed")
    p_e2e.add_argument("--study-id", default="STUDY-001", help="With --generate: study identifier")
    p_e2e.add_argument("--fail-on", choices=["error", "warning", "never"], default="error",
                       help="Exit with 1 on conformance ERRORs (default), on any finding, or only when a block fails")
    p_e2e.add_argument("--no-verify", action="store_true", help="Skip running the compiled Python script")
    p_e2e.add_argument("--show-tables", action="store_true", help="Also print the tables (to stderr)")
    p_e2e.set_defaults(func=cmd_e2e)

    p_man = sub.add_parser("manifest", help="Integration manifest for the main Zeal program (blocks, templates, API)")
    p_man.add_argument("--check", action="store_true",
                       help="Validate the registry, every template graph and its run status against schema/ (exit 1 if not)")
    p_man.add_argument("--quick", action="store_true", help="With --check: skip running the templates")
    p_man.add_argument("--output", default=None, help="Also write the manifest to this file")
    p_man.set_defaults(func=cmd_manifest)

    p_run = sub.add_parser("run", help="Run a built-in pipeline or gallery template")
    p_run.add_argument("pipeline", help="sdtm_all, adsl, ... or a template id such as ZEAL_RAW_STUDY")
    p_run.add_argument("--raw-edc", default=None, help="Raw EDC folder")
    p_run.add_argument("--sdtm", default=None, help="SDTM CSV folder")
    p_run.add_argument("--output", default=None, help="Optional CSV output path")
    p_run.set_defaults(func=cmd_run)

    p_comp = sub.add_parser("compile", help="Compile a pipeline to Python, or to a standalone R or SAS program")
    p_comp.add_argument("pipeline", help="sdtm_all, adsl, ... or a template id such as ZEAL_RAW_STUDY")
    p_comp.add_argument("--lang", choices=["python", "r", "sas"], default="python", help="Target language (default python)")
    p_comp.add_argument("--output", default=None, help="Optional output path")
    p_comp.set_defaults(func=cmd_compile)

    p_ver = sub.add_parser("verify", help="Double programming check: compare the R or SAS program's datasets with Python")
    p_ver.add_argument("pipeline", help="sdtm_all, adsl, ... a template id, or a pipeline.json file")
    p_ver.add_argument("--lang", choices=["r", "sas"], default="r")
    p_ver.add_argument("--outputs", default=None, help="Folder of CSVs written by the program (required for SAS)")
    p_ver.add_argument("--raw-edc", default=None, help="Raw EDC folder")
    p_ver.add_argument("--sdtm", default=None, help="SDTM CSV folder")
    p_ver.set_defaults(func=cmd_verify)

    p_tpl = sub.add_parser("templates", help="List the canvas templates (starting points for a study)")
    p_tpl.add_argument("--json", action="store_true")
    p_tpl.set_defaults(func=cmd_templates)

    p_init = sub.add_parser("init", help="Start a study folder from a template: data plus the pipeline in Python, R and SAS")
    p_init.add_argument("folder")
    p_init.add_argument("--template", default="ZEAL_RAW_STUDY", help="Template id (see: templates); default ZEAL_RAW_STUDY")
    p_init.add_argument("--subjects", type=int, default=24)
    p_init.add_argument("--seed", type=int, default=2026)
    p_init.add_argument("--study-id", default="STUDY-001")
    p_init.set_defaults(func=cmd_init)

    p_gen = sub.add_parser("generate-fixtures", help="Generate deterministic synthetic raw EDC fixtures (19 extracts)")
    p_gen.add_argument("--output", default=str(fixtures.RAW_EDC_DIR), help="Destination folder")
    p_gen.add_argument("--subjects", type=int, default=24, help="Number of subjects")
    p_gen.add_argument("--seed", type=int, default=2026, help="Random seed")
    p_gen.add_argument("--study-id", default="STUDY-001", help="Study identifier")
    p_gen.set_defaults(func=cmd_generate_fixtures)

    p_exp = sub.add_parser("export-web", help="Export a standalone offline single-file HTML canvas bundle")
    p_exp.add_argument("--output", required=True, help="Output HTML file path")
    p_exp.add_argument("--raw-edc", default=None, help="Raw EDC folder")
    p_exp.add_argument("--sdtm", default=None, help="SDTM CSV folder")
    p_exp.set_defaults(func=cmd_export_web)

    p_srv = sub.add_parser("serve", help="Start the local offline HTTP canvas server")
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8765)
    p_srv.add_argument("--raw-edc", default=None)
    p_srv.add_argument("--sdtm", default=None)
    p_srv.set_defaults(func=cmd_serve)

    return p


def main(argv: Sequence[str] | None = None) -> int:
    """Run one command. Problems with the inputs exit with 2 and an ``error:`` line; unexpected
    failures exit with 3 (``ZEAL_DEBUG=1`` shows the traceback) instead of a raw stack trace."""
    import os
    import traceback

    from .adam import BlockError
    from .contracts import ContractError
    from .ingest import IngestError

    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        return 130
    except (BlockError, ContractError, IngestError, sdtm.EDCLoadError, ValueError, KeyError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - report, do not crash with a stack trace
        print(f"internal error in '{args.command}': {type(exc).__name__}: {exc} (set ZEAL_DEBUG=1 for details)", file=sys.stderr)
        if os.environ.get("ZEAL_DEBUG"):
            traceback.print_exc()
        return 3
