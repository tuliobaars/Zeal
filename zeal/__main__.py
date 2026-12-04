# SPDX-License-Identifier: MIT
"""python -m zeal <command>

  fixtures   (re)write the synthetic SDTM in fixtures/sdtm/
  build      run the ADSL pipeline on the fixtures; write build/: the registry
             (Zeal's, and with the canvas's blocks), the graph, its status and
             Python code, ADSL (CSV + JSON with metadata), ADSL as a source of
             the offline page, the QC compare, and build/index.html (the whole
             app in one file; written again when its sources change)
  qc         print the QC compare
  theme      write www/zeal_tokens.css (and .json) from zeal/theme.py
  serve      the pipeline board and the free canvas on http://127.0.0.1:8765/
             (--port, --host, --sdtm): Zeal's host, no R, no Shiny
  run        read a graph (JSON, as the canvas sends it: with `rev`) on stdin,
             run it on the fixtures, write its status message on stdout
  offline    Zeal in one HTML file (no server): the whole app, every template on
             the canvas with its results and code, the board, Learn ARD, the
             classic modules, the six sample studies (zeal/offline.py; default
             file index.html; --templates, --studies, --no-results)
  tlg        run a TLG template (its Python script, zeal/library/templates_py)
             and print its table / listing: python -m zeal tlg AET02
             [--code: the script; --r: its R source, by Zeal's R interpreter]
  templates-py  write every template as a Python script
"""
import json
import sys
import time

import pandas as pd

from . import adam, fixtures, graph, pipelines, qc, registry, schema, gen4
from .paths import BUILD, FIXTURES


def _json(path, obj):
    path.write_text(json.dumps(obj, indent=1, default=str, ensure_ascii=False) + "\n")


def _iso(df, spec):
    out = df.copy()
    for v in spec["variables"]:
        if v["type"] == "date":
            out[v["name"]] = out[v["name"]].dt.strftime("%Y-%m-%d")
        elif v["type"] == "datetime":
            out[v["name"]] = out[v["name"]].dt.strftime("%Y-%m-%dT%H:%M:%S")
    return out


def _dataset_files(df, spec, stem):
    _iso(df, spec).to_csv(BUILD / f"{stem}.csv", index=False)
    _json(BUILD / f"{stem}.json", {
        "dataset": spec["dataset"], "label": spec["label"], "keys": spec["keys"],
        "variables": [{k: v[k] for k in ("name", "label", "type")} for v in spec["variables"]],
        "rows": json.loads(_iso(df, spec).to_json(orient="records")),
    })


def build() -> dict:
    BUILD.mkdir(exist_ok=True)
    t0 = time.perf_counter()
    sd = fixtures.read_sdtm(FIXTURES)
    g = pipelines.study_graph()
    res = graph.run(g, sd)
    bad = {i: s for i, s in res.status["nodes"].items() if s["state"] != "ok"}
    if bad:
        raise SystemExit(f"the study pipeline failed: {json.dumps(bad, indent=1)}")
    ids = {n["name"]: n["id"] for n in g["nodes"] if n.get("name")}
    adsl, adae = res.values[ids["adsl"]], res.values[ids["adae"]]
    s_adsl, s_adae = adam.spec_of("ADSL"), adam.spec_of("ADAE")
    td_reg = gen4.registry()
    _json(BUILD / "registry.zeal.json", registry.registry_client())
    _json(BUILD / "registry.json", registry.registry_client(td_reg))
    for name, gr in (("adsl", pipelines.adsl_graph()), ("study", g)):
        r = res if gr is g else graph.run(gr, sd)
        _json(BUILD / f"{name}.graph.json", gr)
        _json(BUILD / f"{name}.status.json", r.status)
        (BUILD / f"{name}.py").write_text(r.status["code"])
    _dataset_files(adsl, s_adsl, "adsl")
    _dataset_files(adae, s_adae, "adae")
    _json(BUILD / "adsl.source.json", gen4.encode_source(adsl, spec=s_adsl, adae=adae, adae_spec=s_adae))
    from . import codegen_cases
    _json(BUILD / "codegen.cases.json", codegen_cases.cases())
    _json(BUILD / "datasets.json", [{"name": k, "label": registry.SDTM_LABELS.get(k, k), "rows": int(len(v)), "cols": int(v.shape[1])}
                                   for k, v in sd.items()])
    q_adsl = qc.qc_adsl(FIXTURES)
    cmp = {"ADSL": qc.compare(qc.normalize_prod(adsl, s_adsl), q_adsl, [v["name"] for v in s_adsl["variables"]]),
           "ADAE": qc.compare(qc.normalize_prod(adae, s_adae, key=("USUBJID", "AESEQ")), qc.qc_adae(FIXTURES, q_adsl),
                              [v["name"] for v in s_adae["variables"]])}
    _json(BUILD / "qc.json", cmp)
    summary = {"adsl": list(adsl.shape), "adae": list(adae.shape), "qc": {k: v["verdict"] for k, v in cmp.items()},
               "seconds": round(time.perf_counter() - t0, 2),
               "schema_errors": {"registry": len(schema.errors("zeal-registry", registry.registry_client(td_reg))),
                                 "graph": len(schema.errors("zeal-graph", g)),
                                 "status": len(schema.errors("zeal-status", res.status))}}
    # the whole app in one file (as index.html at the root of the project): written again when its sources change
    from . import offline
    t1 = time.perf_counter()
    page, written = offline.build_if_needed(BUILD / "index.html")
    summary["index_html"] = {"file": str(page.relative_to(BUILD.parent)), "written": written, "seconds": round(time.perf_counter() - t1, 1)}
    _json(BUILD / "build.json", summary)
    return summary


def main(argv=None):
    if argv is None:
        argv = sys.argv
    cmd = argv[1] if len(argv) > 1 else "build"
    if cmd == "fixtures":
        m = fixtures.write_sdtm(FIXTURES)
        print(json.dumps({k: v["rows"] for k, v in m["files"].items()}))
    elif cmd == "build":
        print(json.dumps(build()))
    elif cmd == "serve":
        from . import host
        host.main(argv[2:])
    elif cmd == "run":
        g = json.loads(sys.stdin.read())
        res = graph.run(g, fixtures.read_sdtm(FIXTURES), rev=int(g.get("rev", 0)))
        sys.stdout.write(json.dumps(res.status, default=str))
    elif cmd == "qc":
        build()
        cmp = json.loads((BUILD / "qc.json").read_text())
        for ds, r in cmp.items():
            print(ds, qc.compare_report(r))
        return 0 if all(r["verdict"] == "PASS" for r in cmp.values()) else 1
    elif cmd == "offline":
        from . import offline
        offline.main(argv[2:])
    elif cmd == "tlg":
        # a TLG template: its Python script (zeal/library/templates_py), run; --code: the script;
        # --r: its R source instead, read and run by Zeal's R interpreter (no R installed)
        from .tlg import data, library, pyexport, run as tlgrun
        tid = argv[2] if len(argv) > 2 and not argv[2].startswith("--") else "DMT01"
        t = next((x for x in library.templates() if x["id"] == tid), None)
        code = t["code"] if t else next(x["zeal_code"] for x in library.cardinal()["templates"] if x["id"] == tid)
        script = __import__("pathlib").Path(__file__).parent / "library" / "templates_py" / f"{tid}.py"
        if "--python" in argv or "--code" in argv:
            print(script.read_text() if script.is_file() else pyexport.to_python(__import__("zeal.templates", fromlist=["graph_of"]).graph_of(tid), tid))
            return 0
        if "--r" not in argv and script.is_file():
            import runpy
            runpy.run_path(str(script), run_name="__main__")
            return 0
        _, res = tlgrun.run_code(code, data.study())
        print(tlgrun.to_text(res))
    elif cmd == "templates-py":
        from .tlg import templates_py
        idx = templates_py.write()
        print(f"{len(idx)} templates written as Python to {templates_py.FOLDER}")
    elif cmd == "theme":
        from . import theme
        from .paths import ZEAL
        d = theme.write(ZEAL / "www")
        bad = [c for c in d["checks"] if not c["ok"]]
        print(f"{len(d['checks'])} contrast checks, {len(bad)} failing")
        return 1 if bad else 0
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
