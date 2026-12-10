# SPDX-License-Identifier: MIT
"""python -m zeal <command>, in this process (the other tests run some of
them as subprocesses, which coverage does not see): what each command
writes, prints and returns; what it says when it is not understood."""
import io
import json

from zeal import __main__ as M


def run(capsys, *args, stdin=None, monkeypatch=None):
    if stdin is not None:
        monkeypatch.setattr(M.sys, "stdin", io.StringIO(stdin))
    code = M.main(["zeal", *args])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_build_and_qc(capsys):
    code, out, _ = run(capsys, "build")
    summary = json.loads(out)
    assert code == 0 and summary["qc"] == {"ADSL": "PASS", "ADAE": "PASS", "ADLB": "PASS"}
    assert summary["adlb"] == [7375, 61] and summary["schema_errors"] == {"registry": 0, "graph": 0, "status": 0}
    for f in ("registry.zeal.json", "registry.json", "adsl.graph.json", "study.status.json", "adsl.csv", "adae.json",
              "adlb.csv", "adsl.source.json", "codegen.cases.json", "datasets.json", "qc.json", "build.json"):
        assert (M.BUILD / f).stat().st_size > 0, f
    code, out, _ = run(capsys, "qc")
    assert code == 0 and out.count("QC compare: PASS") == 3 and "ADLB" in out


def test_fixtures_are_rewritten_where_asked(capsys, monkeypatch, tmp_path):
    monkeypatch.setattr(M, "FIXTURES", tmp_path)
    code, out, _ = run(capsys, "fixtures")
    assert code == 0 and json.loads(out) == {"DM": 420, "SUPPDM": 1599, "EX": 6873, "DS": 1491, "AE": 1024, "VS": 1930, "LB": 7375}
    from zeal.paths import FIXTURES
    committed = json.loads((FIXTURES / "manifest.json").read_text())
    assert json.loads((tmp_path / "manifest.json").read_text()) == committed


def test_run_reads_a_graph_on_stdin(capsys, monkeypatch):
    from zeal import pipelines
    g = dict(pipelines.adsl_graph(), rev=7)
    code, out, _ = run(capsys, "run", stdin=json.dumps(g), monkeypatch=monkeypatch)
    st = json.loads(out)
    assert code == 0 and st["rev"] == 7 and all(b["state"] == "ok" for b in st["nodes"].values())


def test_tlg_and_ard(capsys):
    code, out, _ = run(capsys, "tlg", "AET02")
    assert code == 0 and "Total number of patients with at least one adverse event" in out
    code, out, _ = run(capsys, "tlg", "AET02", "--python")
    assert code == 0 and out.startswith("#") and "import" in out
    code, out, _ = run(capsys, "tlg", "FDA Table 2")  # a cardinal template (its zeal code)
    assert code == 0 and out.strip()
    code, out, _ = run(capsys, "ard", "AET02")
    assert code == 0 and "ard_stack_hierarchical" in out
    code, out, _ = run(capsys, "ard")
    assert code == 2 and "python -m zeal ard" in out


def test_templates_py_and_theme_write_where_asked(capsys, monkeypatch, tmp_path):
    from zeal import paths
    from zeal.tlg import templates_py
    monkeypatch.setattr(templates_py, "FOLDER", tmp_path / "templates_py")
    code, out, _ = run(capsys, "templates-py")
    n = int(out.split()[0])
    assert code == 0 and n > 150 and len(list((tmp_path / "templates_py").glob("*.py"))) >= n
    (tmp_path / "www").mkdir()
    monkeypatch.setattr(paths, "ZEAL", tmp_path)
    code, out, _ = run(capsys, "theme")
    assert code == 0 and "0 failing" in out and (tmp_path / "www" / "zeal_tokens.css").stat().st_size > 0


def test_the_team_commands_in_this_process(capsys, tmp_path):
    from zeal import accounts as A
    from zeal import options
    A.forget_stores()
    old = options.set(state_dir=str(tmp_path))
    try:
        assert run(capsys, "demo")[0] == 0
        assert run(capsys, "demo")[0] == 1  # refused: in use
        code, out, _ = run(capsys, "demo", "--reset", "--password", "another one")
        assert code == 0 and "password: another one" in out
        code, out, _ = run(capsys, "admin", "list")
        assert code == 0 and "6 accounts" in out
        assert run(capsys, "admin", "create", "zed", "--role", "viewer", "--password", "a long password")[0] == 0
        assert run(capsys, "admin", "reset", "zed")[0] == 0 and run(capsys, "admin", "reset", "nobody")[0] == 1
        assert run(capsys, "admin", "role", "zed", "lead")[0] == 0 and run(capsys, "admin", "role", "nobody", "lead")[0] == 1
        assert run(capsys, "admin", "access", "open")[0] == 0 and run(capsys, "admin", "access", "weird")[0] == 1
        code, _, err = run(capsys, "admin", "create", "ZED", "--password", "a long password")
        assert code == 1 and "taken" in err
        assert run(capsys, "admin", "frobnicate")[0] == 2
    finally:
        options.set(**old)
        A.forget_stores()


def test_demo_page_and_offline_to_a_file(capsys, tmp_path):
    code, out, _ = run(capsys, "demo-page", str(tmp_path / "demo.html"))
    assert code == 0 and (tmp_path / "demo.html").stat().st_size > 10000
    code, out, _ = run(capsys, "offline", str(tmp_path / "o.html"), "--templates", "AET02", "--studies", "none", "--no-learn",
                       "--no-results", "--tracker", "none")
    assert code == 0 and (tmp_path / "o.html").stat().st_size > 100000
    assert "zl-tracker-snapshot" not in (tmp_path / "o.html").read_text()[:2000]


def test_an_unknown_command_prints_the_usage(capsys):
    code, out, _ = run(capsys, "frobnicate")
    assert code == 2 and "python -m zeal <command>" in out


def test_serve_parses_its_arguments(monkeypatch):
    """serve: its options reach the host (the host itself is tested in test_host.py)."""
    from zeal import host, options
    seen = {}

    class Fake:
        server_address = ("127.0.0.1", 1)

        def serve_forever(self):
            raise KeyboardInterrupt

    monkeypatch.setattr(host, "serve", lambda h, p, s, certfile=None, keyfile=None: seen.update(h=h, p=p, cert=certfile) or Fake())
    old = options.get()
    try:
        assert M.main(["zeal", "serve", "--port", "9999", "--study", "oncology", "--cert", "c.pem", "--key", "k.pem"]) == 0
    finally:
        options.set(**{k: old[k] for k in ("study", "data_source", "data_dir")})
    assert seen == {"h": "127.0.0.1", "p": 9999, "cert": "c.pem"}

