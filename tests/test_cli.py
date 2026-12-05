# SPDX-License-Identifier: MIT
"""python -m zeal <command>: every command, run as the terminal would (zeal/__main__.py main()), its output
and its exit code; what it writes goes to a temporary place (the fixtures, the theme, the templates as
Python, the offline page), and what it writes must equal what the project holds."""
import io
import json
import sys

import pytest

from zeal import __main__ as M


def run(capsys, *args, stdin=None, monkeypatch=None):
    if stdin is not None:
        monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
    code = M.main(["zeal", *args])
    out = capsys.readouterr()
    return code, out.out + out.err


def test_usage_when_the_command_is_unknown(capsys):
    code, out = run(capsys, "frobnicate")
    assert code == 2 and "python -m zeal <command>" in out and "demo-page" in out


def test_build_and_qc(capsys):
    code, out = run(capsys, "build")
    s = json.loads(out)
    assert code == 0 and s["qc"] == {"ADSL": "PASS", "ADAE": "PASS", "ADLB": "PASS"}
    assert s["adsl"] == [400, 54] and s["adlb"][1] == 61 and s["schema_errors"] == {"registry": 0, "graph": 0, "status": 0}
    code, out = run(capsys, "qc")
    assert code == 0 and out.count("QC compare: PASS") == 3 and "ADLB" in out


def test_fixtures_rewrites_the_same_files(capsys, monkeypatch, tmp_path):
    monkeypatch.setattr(M, "FIXTURES", tmp_path)
    code, out = run(capsys, "fixtures")
    assert code == 0 and json.loads(out)["LB"] == 7375
    from zeal.paths import FIXTURES
    assert json.loads((tmp_path / "manifest.json").read_text()) == json.loads((FIXTURES / "manifest.json").read_text())


def test_run_a_graph_from_stdin(capsys, monkeypatch):
    from zeal import pipelines
    g = dict(pipelines.adsl_graph(), rev=7)
    code, out = run(capsys, "run", stdin=json.dumps(g), monkeypatch=monkeypatch)
    st = json.loads(out)
    assert code == 0 and st["rev"] == 7 and all(n["state"] == "ok" for n in st["nodes"].values())


def test_tlg_and_ard(capsys):
    code, out = run(capsys, "tlg", "AET02")
    assert code == 0 and "Total number of patients with at least one adverse event" in out
    code, out = run(capsys, "tlg", "AET02", "--python")
    assert code == 0 and "import" in out and "zeal" in out
    code, out = run(capsys, "tlg", "FDA Table 2")  # a cardinal template, by its id
    assert code == 0 and out.strip()
    code, out = run(capsys, "ard", "AET02")
    assert code == 0 and "ard_stack" in out
    assert run(capsys, "ard")[0] == 2


def test_theme_writes_what_the_project_holds(capsys, monkeypatch, tmp_path):
    from zeal import paths
    (tmp_path / "www").mkdir()
    monkeypatch.setattr(paths, "ZEAL", tmp_path)
    code, out = run(capsys, "theme")
    assert code == 0 and "0 failing" in out
    for f in ("zeal_tokens.css", "zeal_tokens.json"):
        assert (tmp_path / "www" / f).read_text() == (M.BUILD.parent / "www" / f).read_text(), f


def test_templates_as_python_write_what_the_project_holds(capsys, monkeypatch, tmp_path):
    from zeal.tlg import templates_py
    real = templates_py.FOLDER
    monkeypatch.setattr(templates_py, "FOLDER", tmp_path)
    code, out = run(capsys, "templates-py")
    assert code == 0 and "templates written as Python" in out
    idx = json.loads((tmp_path / "index.json").read_text())
    assert idx == json.loads((real / "index.json").read_text())
    for f in list(tmp_path.glob("*.py"))[:25]:
        assert f.read_text() == (real / f.name).read_text(), f.name


def test_offline_writes_a_page(capsys, tmp_path):
    page = tmp_path / "o.html"
    code, out = run(capsys, "offline", str(page), "--templates", "AET02", "--studies", "none", "--no-learn", "--tracker", "none")
    assert code == 0 and page.exists() and "MB) in" in out
    assert page.read_text().startswith("<!DOCTYPE html>")


def test_serve_starts_the_host(capsys, monkeypatch):
    from zeal import host
    started = {}

    class Fake:
        server_address = ("127.0.0.1", 9)

        def serve_forever(self):
            raise KeyboardInterrupt

    monkeypatch.setattr(host, "serve", lambda *a, **k: started.update(args=a, kw=k) or Fake())
    code, out = run(capsys, "serve", "--port", "9", "--study", "oncology")
    assert code == 0 and "http://127.0.0.1:9/" in out and started["args"][1] == 9
    code, out = run(capsys, "serve", "--port", "9", "--cert", "c.pem", "--key", "k.pem")
    assert "https://127.0.0.1:9/" in out and started["kw"] == {"certfile": "c.pem", "keyfile": "k.pem"}
    from zeal import options
    options.set(study=None)


def test_demo_page(capsys, tmp_path):
    code, out = run(capsys, "demo-page", str(tmp_path / "d.html"))
    assert code == 0 and (tmp_path / "d.html").exists()


@pytest.mark.parametrize("args,want", [(("admin", "list"), 0), (("admin", "frobnicate"), 2)])
def test_admin_in_process(capsys, args, want):
    assert run(capsys, *args)[0] == want
