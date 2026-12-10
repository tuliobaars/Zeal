# SPDX-License-Identifier: MIT
"""Packaging & integration: the wheel ships the app + fixtures and works outside the checkout,
the two app pages stay in sync, and the repository stays small."""
from __future__ import annotations

import fnmatch
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import textwrap
try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib
from pathlib import Path

import pytest

from diff_workbench import resources
from diff_workbench.resources import root_index_html

REPO = Path(__file__).resolve().parent.parent
MB = 1024 * 1024


def test_checkout_layout_is_detected():
    assert resources.IS_CHECKOUT and resources.PROJECT_ROOT == REPO
    assert resources.WEB_DIR == REPO / "web" and resources.APP_DIR == REPO
    assert resources.FIXTURES_DIR == REPO / "fixtures"
    for path in (resources.RULES_DIR, resources.LUMEN_RULES_DIR, resources.SDTM_DIR, resources.LUMEN_STUDIES_DIR):
        assert path.is_dir(), path
    assert resources.DRIFT_THRESHOLDS.is_file() and resources.asset("diff_viewer.js").is_file()


def test_root_index_is_web_index_with_web_prefixed_assets():
    web = (REPO / "web" / "index.html").read_text(encoding="utf-8")
    root = (REPO / "index.html").read_text(encoding="utf-8")
    assert root == root_index_html(web), "regenerate index.html with diff_workbench.resources.root_index_html()"
    assert 'src="web/diff_viewer.js"' in root and 'src="diff_viewer.js"' in web


def test_package_data_patterns_cover_every_asset():
    """Every file under web/ and fixtures/ must match the pyproject package-data globs (else the wheel lacks it)."""
    cfg = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]
    for package, folder in cfg["package-dir"].items():
        patterns = cfg["package-data"][package]
        root = REPO / folder
        for path in root.rglob("*"):
            if path.is_dir() or "__pycache__" in path.parts:
                continue
            rel = path.relative_to(root).as_posix()
            assert any(fnmatch.fnmatchcase(rel, p) and rel.count("/") == p.count("/") for p in patterns), \
                f"{folder}/{rel} is not packaged by {patterns}"


def test_repository_size_limits():
    """Whole repository (incl. .git when present) < 50 MB; no file >= 10 MB."""
    skip_parts = {"__pycache__", ".pytest_cache", "build", "dist", ".venv", "venv", "node_modules"}
    roots = [REPO]
    git = REPO.parent / ".git" if (REPO.parent / ".git").is_dir() else REPO / ".git"
    total, largest = 0, (0, None)
    for root in roots + ([git] if git.is_dir() and git.parent != REPO else []):
        for path in root.rglob("*"):
            if not path.is_file() or skip_parts & set(path.relative_to(root).parts):
                continue
            if path.name.endswith(".egg-info") or any(p.endswith(".egg-info") for p in path.parts):
                continue
            size = path.stat().st_size
            total += size
            if size > largest[0]:
                largest = (size, path)
    assert total < 50 * MB, f"repository is {total / MB:.1f} MB"
    assert largest[0] < 10 * MB, f"{largest[1]} is {largest[0] / MB:.1f} MB"


@pytest.mark.skipif(importlib.util.find_spec("setuptools") is None, reason="building a wheel needs setuptools")
def test_wheel_installs_and_runs_outside_the_checkout(tmp_path):
    dist = tmp_path / "dist"
    src = tmp_path / "src"  # build from a copy: setuptools writes build/ and *.egg-info next to the sources
    shutil.copytree(REPO, src, ignore=shutil.ignore_patterns(
        ".git", "__pycache__", ".pytest_cache", "build", "dist", "*.egg-info", "quickstart_output", "demo_output"))
    build = subprocess.run(
        [sys.executable, "-m", "pip", "wheel", str(src), "--no-deps", "--no-build-isolation", "-w", str(dist), "-q"],
        capture_output=True, text=True, timeout=240, cwd=tmp_path)
    if build.returncode != 0 and "No module named pip" in build.stderr:
        pytest.skip("pip is not available")
    assert build.returncode == 0, build.stderr[-2000:]
    wheel = next(dist.glob("zeal_diff_workbench-*.whl"))
    assert wheel.stat().st_size < 10 * MB
    venv = tmp_path / "venv"
    made = subprocess.run([sys.executable, "-m", "venv", str(venv)], capture_output=True, text=True, timeout=240)
    if made.returncode != 0:
        pytest.skip(f"cannot create a virtual environment: {made.stderr[-300:]}")
    py = venv / ("Scripts" if os.name == "nt" else "bin") / "python"
    inst = subprocess.run([str(py), "-m", "pip", "install", "--no-index", "--no-deps", "-q", str(wheel)],
                          capture_output=True, text=True, timeout=240)
    assert inst.returncode == 0, inst.stderr[-2000:]
    work = tmp_path / "elsewhere"
    work.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "ZDW_WEB_DIR")}
    env["ZDW_CACHE_DIR"] = str(tmp_path / "cache")
    script = textwrap.dedent("""
        import json, threading, urllib.request
        import diff_workbench, diff_workbench.resources as r
        from diff_workbench import api
        from diff_workbench.server import make_workbench_server
        assert "site-packages" in diff_workbench.__file__, diff_workbench.__file__
        assert not r.IS_CHECKOUT and r.WEB_DIR.name == "_web" and r.APP_DIR == r.WEB_DIR
        for p in (r.RULES_DIR, r.LUMEN_RULES_DIR, r.SDTM_DIR, r.LUMEN_STUDIES_DIR):
            assert p.is_dir(), p
        ids = [s["id"] for s in api.list_studies()]
        res = api.validate(r.LUMEN_STUDIES_DIR / "oncology.html", dataset="ADSL")
        srv = make_workbench_server(r.APP_DIR, port=0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        pages = {u: urllib.request.urlopen(base + u).status for u in ("/", "/samples/catalog.js", "/web/diff_viewer.js")}
        req = urllib.request.Request(base + "/api/health", headers={"X-ZDW": "1"})
        health = json.loads(urllib.request.urlopen(req).read())
        srv.shutdown(); srv.server_close()
        print(json.dumps({"ids": ids, "verdict": res.verdict, "pages": pages, "version": health["version"]}))
    """)
    run = subprocess.run([str(py), "-c", script], cwd=work, capture_output=True, text=True, timeout=240, env=env)
    assert run.returncode == 0, run.stderr[-3000:]
    info = json.loads(run.stdout.strip().splitlines()[-1])
    assert info["verdict"] == "PASS" and set(info["pages"].values()) == {200}
    assert "LUMEN-ONCOLOGY-QC" in info["ids"] and "ZEAL-001-SDTM-QC" in info["ids"]
    exe = venv / ("Scripts" if os.name == "nt" else "bin") / "zeal-diff"
    cli = subprocess.run([str(exe), "lumen", "info", str(REPO / "fixtures" / "studies" / "lumen" / "neurology.html"),
                          "--json", "-"], cwd=work, capture_output=True, text=True, timeout=240, env=env)
    assert cli.returncode == 0 and json.loads(cli.stdout)["stories"][0]["area"] == "neurology"
    quick = subprocess.run([str(exe), "quickstart", "--out-dir", "qs", "--subjects", "8", "--domains", "ADLB"],
                           cwd=work, capture_output=True, text=True, timeout=240, env=env)
    assert quick.returncode == 0, quick.stdout[-2000:] + quick.stderr[-2000:]
    summary = json.loads((work / "qs" / "summary.json").read_text())
    assert summary["ok"] == summary["total"]
