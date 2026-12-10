# SPDX-License-Identifier: MIT
"""python -m zeal <command>

  fixtures   (re)write the synthetic SDTM in fixtures/sdtm/
  build      run the ADSL, ADAE and ADLB pipelines on the fixtures; write
             build/: the registry (Zeal's, and merged with Gen 4's blocks), the
             graphs, their status and Python code, the datasets (CSV + JSON
             with metadata), ADSL as a source of the offline page's engine, and
             the QC compare of the three
  qc         print the QC compare (production against the independent program)
  theme      write www/zeal_tokens.css (and .json) from zeal/theme.py
  serve      Zeal's host on http://127.0.0.1:8765/ (--port, --host, --sdtm): the
             pipeline board (/), the canvas (/canvas), the TLG Catalog
             (/catalog) and the app's pages (/app: Learn ARD, Why ARD, the
             Visualizations, the modules, the report); no R, no Shiny
  run        read a graph (JSON, as the canvas sends it: with `rev`) on stdin,
             run it on the fixtures, write its status message on stdout
  offline    Zeal in one HTML file, no server: index.html at the project's root
             (or the file given): the canvas with every template, its results
             and code, the Tutorial, the TLG Catalog and the app's pages
             (zeal/offline.py; --templates, --no-results, --studies, --no-learn)
  demo       a demo team (six accounts, 20 tracker rows with six weeks of
             history): python -m zeal demo [--reset] [--password P]
  demo-page  demo.html: a tour of every feature with its pictures
             (docs/demo/; npm run demo retakes them)
  admin      the team's accounts from a terminal (the first administrator
             without a browser): python -m zeal admin create NAME --role admin
             [--password P] | list | reset NAME | role NAME ROLE | access login|open
  ard        the {cards} code of an rtables program (a file) or of a TLG
             Catalog output (an id): python -m zeal ard my_table.R
  tlg        run a TLG template (its R code, by Zeal's interpreter) and print
             its table / listing: python -m zeal tlg AET02 [--python]
  sdtm       SDTM Studio CLI (raw EDC -> 19 SDTM domains, conformance, offline):
             python -m zeal sdtm ...
  diff       Diff Workbench CLI (ADaM parity, contracts, drift, Lumen stories):
             python -m zeal diff ...
  protocols  Protocol & Deliverable QC Tracker CLI:
             python -m zeal protocols ...
"""
import json
import sys
import time


from . import adam, fixtures, graph, pipelines, qc, registry, schema, r_build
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
    td_reg = r_build.registry()
    _json(BUILD / "registry.zeal.json", registry.registry_client())
    _json(BUILD / "registry.json", registry.registry_client(td_reg))
    for name, gr in (("adsl", pipelines.adsl_graph()), ("study", g)):
        r = res if gr is g else graph.run(gr, sd)
        _json(BUILD / f"{name}.graph.json", gr)
        _json(BUILD / f"{name}.status.json", r.status)
        (BUILD / f"{name}.py").write_text(r.status["code"])
    _dataset_files(adsl, s_adsl, "adsl")
    _dataset_files(adae, s_adae, "adae")
    lab = graph.run(pipelines.adlb_graph(), dict(sd, ADSL=adsl))
    if lab.result is None:
        raise SystemExit(f"the ADLB pipeline failed: {json.dumps(lab.status['nodes'], indent=1, default=str)}")
    adlb, s_adlb = lab.result, adam.spec_of("ADLB")
    _dataset_files(adlb, s_adlb, "adlb")
    _json(BUILD / "adsl.source.json", r_build.encode_source(adsl, spec=s_adsl, adae=adae, adae_spec=s_adae))
    from . import codegen_cases
    _json(BUILD / "codegen.cases.json", codegen_cases.cases())
    _json(BUILD / "datasets.json", [{"name": k, "label": registry.SDTM_LABELS.get(k, k), "rows": int(len(v)), "cols": int(v.shape[1])}
                                   for k, v in sd.items()])
    q_adsl = qc.qc_adsl(FIXTURES)
    cmp = {"ADSL": qc.compare(qc.normalize_prod(adsl, s_adsl), q_adsl, [v["name"] for v in s_adsl["variables"]]),
           "ADAE": qc.compare(qc.normalize_prod(adae, s_adae, key=("USUBJID", "AESEQ")), qc.qc_adae(FIXTURES, q_adsl),
                              [v["name"] for v in s_adae["variables"]]),
           "ADLB": qc.compare(qc.normalize_prod(adlb, s_adlb, key=("USUBJID", "PARAMCD", "LBSEQ")), qc.qc_adlb(FIXTURES, q_adsl),
                              [v["name"] for v in s_adlb["variables"]])}
    _json(BUILD / "qc.json", cmp)
    summary = {"adsl": list(adsl.shape), "adae": list(adae.shape), "adlb": list(adlb.shape), "qc": {k: v["verdict"] for k, v in cmp.items()},
               "seconds": round(time.perf_counter() - t0, 2),
               "schema_errors": {"registry": len(schema.errors("zeal-registry", registry.registry_client(td_reg))),
                                 "graph": len(schema.errors("zeal-graph", g)),
                                 "status": len(schema.errors("zeal-status", res.status))}}
    _json(BUILD / "build.json", summary)
    return summary


def _admin(args) -> int:
    """python -m zeal admin ...: the accounts of the state directory (ZEAL_STATE_DIR). 0: done; 1: refused (said
    why: a name taken, the last administrator, ...); 2: not understood (the usage)."""
    from . import accounts as A
    try:
        return _admin_do(args)
    except A.AccessError as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    except (IndexError, ValueError):
        print(__doc__)
        return 2


def _admin_do(args) -> int:
    import getpass
    from . import accounts as A
    s = A.store()
    system = {"id": 0, "username": "(terminal)"}
    if not args or args[0] == "list":
        for u in A.users(s):
            print(f"{u['username']:<20} {u['role']:<11} {'active' if u['active'] else 'off':<7} {u['name']}")
        print(f"{A.count(s)} accounts in {s.path}; access: {A.access_mode(s)}")
        return 0
    if args[0] == "create" and len(args) >= 2:
        role = args[args.index("--role") + 1] if "--role" in args else "admin"
        pw = args[args.index("--password") + 1] if "--password" in args else None
        if pw is None and sys.stdin.isatty():
            pw = getpass.getpass("Password (empty: a temporary one): ") or None
        u, temp = A.create_user(s, args[1], role, password=pw, by="(terminal)")
        print(f"created {u['username']} ({u['role']})" + (f"; temporary password: {temp}" if temp else ""))
        return 0
    if args[0] == "reset" and len(args) >= 2:
        u = A.user(s, username=args[1])
        if u is None:
            print("no such user")
            return 1
        print("temporary password:", A.reset_password(s, u["id"], system))
        return 0
    if args[0] == "role" and len(args) >= 3:
        u = A.user(s, username=args[1])
        if u is None:
            print("no such user")
            return 1
        print(A.update_user(s, u["id"], system, role=args[2]))
        return 0
    if args[0] == "access" and len(args) >= 2:
        print(A.set_settings(s, system, access=args[1]))
        return 0
    print(__doc__)
    return 2


def main(argv):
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
        from .tlg import data, library, pyexport, run as tlgrun
        tid = argv[2] if len(argv) > 2 else "DMT01"
        t = next((x for x in library.templates() if x["id"] == tid), None)
        code = t["code"] if t else next(x["zeal_code"] for x in library.cardinal()["templates"] if x["id"] == tid)
        if "--python" in argv:
            from .templates import graph_of
            print(pyexport.to_python(graph_of(tid), tid))
            return 0
        _, res = tlgrun.run_code(code, data.study())
        print(tlgrun.to_text(res))
    elif cmd == "admin":
        return _admin(argv[2:])
    elif cmd == "demo":
        from . import demo
        return demo.main(argv[2:])
    elif cmd == "demo-page":
        from . import demo_page
        return demo_page.main(argv[2:])
    elif cmd == "ard":
        from . import ard
        if len(argv) < 3:
            print("python -m zeal ard <my_table.R | AET02>: the {cards} code of an rtables program or a TLG Catalog output")
            return 2
        print(ard.ard_code(argv[2]))
    elif cmd == "templates-py":
        from .tlg import templates_py
        idx = templates_py.write()
        print(f"{len(idx)} templates written as Python to {templates_py.FOLDER}")
    elif cmd == "sdtm":
        from .paths import ensure_suite_paths
        ensure_suite_paths()
        from zeal_sdtm import cli as sdtm_cli
        return int(sdtm_cli.main(argv[2:]) or 0)
    elif cmd == "diff":
        from .paths import ensure_suite_paths
        ensure_suite_paths()
        from diff_workbench import cli as diff_cli
        return int(diff_cli.main(argv[2:]) or 0)
    elif cmd == "protocols":
        from .paths import ensure_suite_paths
        ensure_suite_paths()
        from protocol_tracker import cli as proto_cli
        return int(proto_cli.main(argv[2:]) or 0)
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
