# SPDX-License-Identifier: MIT
"""Tests for the zero-install test runner (tests/run_tests.py, `selftest`) and the `serve` command."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import textwrap
import threading
import urllib.request
from pathlib import Path

from diff_workbench.cli import main
from diff_workbench.workbench import make_server

REPO = Path(__file__).resolve().parent.parent
RUNNER = REPO / "tests" / "run_tests.py"

SAMPLE_TESTS = textwrap.dedent('''
    import os
    import pytest

    LOG = []

    pytestmark = [pytest.mark.slowish]

    @pytest.fixture(scope="module")
    def made(tmp_path_factory):
        folder = tmp_path_factory.mktemp("data")
        (folder / "x.txt").write_text("x")
        return folder

    def test_tmp_path_factory(made, tmp_path_factory):
        assert (made / "x.txt").read_text() == "x"
        assert made.parent == tmp_path_factory.getbasetemp() or made.parent.parent == tmp_path_factory.getbasetemp()

    @pytest.fixture(scope="module")
    def shared():
        LOG.append("module-setup")
        yield {"n": 0}
        LOG.append("module-teardown")

    @pytest.fixture
    def counter(shared):
        shared["n"] += 1
        yield shared["n"]
        LOG.append("function-teardown")

    def test_fixtures_cache_by_scope(counter, shared):
        assert counter == shared["n"]
        assert LOG.count("module-setup") == 1

    def test_fixture_teardown_ran(counter):
        assert "function-teardown" in LOG

    @pytest.mark.parametrize("a, b", [(1, 2), (3, 4)])
    @pytest.mark.parametrize("c", ["x", None])
    def test_stacked_parametrize(a, b, c):
        assert b == a + 1

    @pytest.mark.parametrize("k", [1, 2])
    class TestClassParams:
        @pytest.mark.parametrize("m", [10])
        def test_method(self, k, m):
            assert m == 10 and k in (1, 2)

    def test_raises_and_approx():
        with pytest.raises(ValueError, match="bad v") as err:
            raise ValueError("bad value")
        assert "value" in str(err.value)
        assert 0.1 + 0.2 == pytest.approx(0.3)
        assert 1.0 == pytest.approx(1.05, abs=0.1)
        assert not (1.0 == pytest.approx(1.05, abs=0.01))
        try:
            with pytest.raises(KeyError):
                pass
        except BaseException as exc:  # pytest's "DID NOT RAISE" is an outcome, not an AssertionError
            assert "DID NOT RAISE" in str(exc)
        else:
            raise AssertionError("raises() accepted a missing exception")

    def test_monkeypatch_and_tmp_path(monkeypatch, tmp_path):
        before = os.getcwd()
        monkeypatch.chdir(tmp_path)
        assert os.getcwd() == str(tmp_path)
        (tmp_path / "f.txt").write_text("ok")
        assert before != str(tmp_path)

    def test_cwd_restored_after_monkeypatch():
        assert not os.getcwd().startswith("/tmp/zdw-tests-")

    @pytest.mark.skipif(True, reason="always skipped")
    def test_skipif():
        raise AssertionError("must not run")

    def test_importorskip():
        pytest.importorskip("surely_not_a_module_xyz")

    def test_expected_failure_one():
        assert 1 == 2

    def test_expected_failure_two():
        print("diagnostic output")
        raise RuntimeError("boom")
''')


def _run(*args: str, cwd: Path = REPO) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(RUNNER), "--shim", *args], cwd=cwd, capture_output=True, text=True)


def _summary(stdout: str) -> dict[str, int]:
    line = stdout.strip().splitlines()[-1]
    return {k: int(v) for v, k in re.findall(r"(\d+) (passed|failed|skipped)", line)}


def test_shim_implements_the_pytest_subset(tmp_path: Path):
    test_file = tmp_path / "test_sample.py"
    test_file.write_text(SAMPLE_TESTS, encoding="utf-8")
    run = _run(str(test_file))
    assert run.returncode == 1, run.stdout + run.stderr
    # factory + 2 fixture tests + 4 stacked + 2 class-parametrized + 3 others passed; skipif + importorskip skipped
    assert _summary(run.stdout) == {"passed": 12, "failed": 2, "skipped": 2}
    assert "FAILED test_sample.py::test_expected_failure_one" in run.stdout
    assert "RuntimeError: boom" in run.stdout and "diagnostic output" in run.stdout
    assert "test_sample.py::test_stacked_parametrize[1-2-x]" not in run.stdout  # passes are quiet

    verbose = _run(str(test_file), "-v", "-k", "stacked or (TestClass and not 10-2)")
    assert verbose.returncode == 0
    assert "test_sample.py::test_stacked_parametrize[1-2-None] PASSED" in verbose.stdout
    assert "test_sample.py::TestClassParams::test_method[10-1] PASSED" in verbose.stdout
    assert _summary(verbose.stdout) == {"passed": 5}

    first = _run(str(test_file), "-x", "-k", "failure")
    assert _summary(first.stdout) == {"failed": 1}
    none = _run(str(test_file), "-k", "nothing_matches_this")
    assert none.returncode == 1 and "no tests ran" in none.stdout


def test_shim_and_real_pytest_agree_on_the_sample(tmp_path: Path):
    try:
        import pytest  # noqa: F401
    except ImportError:
        return  # nothing to compare against
    if getattr(pytest, "__version__", "").endswith("stdlib-shim"):
        return
    test_file = tmp_path / "test_sample.py"
    test_file.write_text(SAMPLE_TESTS, encoding="utf-8")
    real = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(test_file)],
                          cwd=tmp_path, capture_output=True, text=True)
    shim = _run(str(test_file))
    assert _summary(real.stdout) == _summary(shim.stdout) == {"passed": 12, "failed": 2, "skipped": 2}


def test_shim_matches_pytest_on_a_real_test_file():
    run = _run("tests/test_diff_engine.py", "tests/test_contract.py", "-v")
    assert run.returncode == 0, run.stdout[-3000:]
    ids = re.findall(r"^(tests/\S+) PASSED$", run.stdout, re.M)
    assert "tests/test_contract.py::test_bundled_adam_specs_are_well_formed[ADSL]" in ids
    assert len(ids) == _summary(run.stdout)["passed"] >= 30


def test_selftest_cli_delegates_to_the_runner(tmp_path: Path):
    test_file = tmp_path / "test_tiny.py"
    test_file.write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    proc = subprocess.run([sys.executable, "-m", "diff_workbench", "selftest", str(test_file), "--shim"],
                          cwd=REPO, capture_output=True, text=True)
    assert proc.returncode == 0 and "1 passed" in proc.stdout


def test_make_server_serves_the_app_and_reports():
    server = make_server(REPO, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}/"
        with urllib.request.urlopen(base + "index.html") as resp:
            assert resp.status == 200 and b"web/diff_viewer.js" in resp.read()
        with urllib.request.urlopen(base + "web/samples/catalog.js") as resp:
            assert resp.headers["Content-Type"].startswith("text/javascript")
        with urllib.request.urlopen(base + "web/sample_report.json") as resp:
            assert set(json.loads(resp.read())["datasets"]) == {"ADSL", "ADAE"}
    finally:
        server.shutdown()
        server.server_close()


def test_serve_command_rejects_missing_directory(tmp_path: Path):
    assert main(["serve", "--dir", str(tmp_path / "missing")]) == 2


def test_shim_applies_module_level_pytestmark(tmp_path: Path):
    test_file = tmp_path / "test_marked.py"
    test_file.write_text(
        "import pytest\npytestmark = pytest.mark.skipif(True, reason='module skipped')\n\n"
        "def test_a():\n    raise AssertionError('must not run')\n\n"
        "class TestB:\n    def test_b(self):\n        raise AssertionError('must not run')\n",
        encoding="utf-8")
    run = _run(str(test_file))
    assert run.returncode == 0 and _summary(run.stdout) == {"skipped": 2}
    assert "module skipped" in run.stdout
