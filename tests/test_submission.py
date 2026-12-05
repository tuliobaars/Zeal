# SPDX-License-Identifier: MIT
"""The repository for submission (tools/make_submission.py): at most 50 MB, no file of 10 MB or more,
everything Zeal needs (its code, data, tests and their references, its pages), nothing made again by
running it (node_modules, build, caches, a team's database, .git)."""
import importlib.util
import json
from pathlib import Path

ZEAL = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("make_submission", ZEAL / "tools" / "make_submission.py")
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)


def test_the_submission_is_whole_and_within_its_limits(tmp_path):
    out = tmp_path / "submission"
    rep = M.make(out)
    assert rep["ok"] and rep["bytes"] <= 50 * 1024 * 1024 and rep["largest"][0]["megabytes"] < 10
    root = out / "zeal"
    for must in ("zeal/__main__.py", "zeal/adlb.py", "zeal/qc.py", "www/zeal_editor.js", "www/fonts", "fixtures/sdtm/lb.csv",
                 "zeal/specs/adlb.json", "zeal/library/r_registry.json", "tests/test_adam.py", "tests/golden/r_page.json.gz",
                 "tests/js/dnd.spec.js", "index.html", "demo.html", "README.md", "report.md", "requirements.txt", "package.json",
                 "package-lock.json", "playwright.config.js", "pyproject.toml", "docs/demo", "tools/make_submission.py"):
        assert (root / must).exists(), must
    every = [p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()]
    for never in ("node_modules/", "/build/", "__pycache__/", ".pytest_cache/", "/instance/", ".git/", "test-results/"):
        assert not any(never in "/" + p for p in every), never
    assert not any(p.endswith((".pyc", ".coverage")) for p in every)
    man = json.loads((out / "MANIFEST.json").read_text())
    assert len(man["files"]) == len(every) - 2  # all but MANIFEST.json and README-SUBMISSION.md
    assert ("teal" + "deck") not in "\n".join(every).lower()
