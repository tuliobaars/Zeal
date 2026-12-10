# SPDX-License-Identifier: MIT
"""Repository hygiene: size budget (whole repo < 50 MB, every file < 10 MB), headers, whitespace,
no machine paths or external URLs, standard-library-only runtime, and generated artifacts ignored."""
from __future__ import annotations

import ast
import os
import re
import sys
from pathlib import Path

from zeal_sdtm.blocks import REPO_ROOT

#: generated or local folders that are never part of the repository (see .gitignore)
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".ruff_cache", ".venv", "venv", "node_modules", "build", "dist",
             "zeal_out", "zeal_e2e", "test-results", "playwright-report"}
SOURCE = (".py", ".js", ".css", ".R", ".sas", ".mjs")
MB = 1 << 20


def _files(root: Path = REPO_ROOT) -> list[Path]:
    out = []
    for d, dirs, names in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS and not x.endswith(".egg-info")]
        out += [Path(d) / n for n in names if not n.endswith((".pyc", ".pyo")) and not n.endswith("_offline.html")]
    return out


def test_size_budget():
    files = _files()
    sizes = {f: f.stat().st_size for f in files}
    total = sum(sizes.values())
    biggest = max(sizes, key=sizes.get)
    assert total < 50 * MB, f"project files take {total / MB:.1f} MB"
    assert sizes[biggest] < 10 * MB, f"{biggest} is {sizes[biggest] / MB:.1f} MB"
    git = REPO_ROOT / ".git" if (REPO_ROOT / ".git").exists() else REPO_ROOT.parent / ".git"
    if git.is_dir():
        history = sum(f.stat().st_size for f in git.rglob("*") if f.is_file())
        assert total + history < 50 * MB, f"with git history: {(total + history) / MB:.1f} MB"


def test_source_files_have_a_license_header_and_clean_whitespace():
    for f in _files():
        if f.suffix not in SOURCE:
            continue
        text = f.read_text(encoding="utf-8")
        rel = f.relative_to(REPO_ROOT)
        assert "SPDX-License-Identifier: MIT" in text[:300], f"{rel}: no SPDX header"
        assert "\t" not in text, f"{rel}: tab characters"
        bad = [i for i, ln in enumerate(text.splitlines(), 1) if ln != ln.rstrip()]
        assert not bad, f"{rel}: trailing whitespace on lines {bad[:5]}"
        assert text.endswith("\n"), f"{rel}: no final newline"


def test_no_machine_paths_or_external_urls():
    for f in _files():
        if f.suffix not in SOURCE + (".html", ".json", ".toml") or "tests" in f.relative_to(REPO_ROOT).parts:
            continue
        text = f.read_text(encoding="utf-8")
        rel = f.relative_to(REPO_ROOT)
        assert not re.search(r"/(workspace|home/\w+|tmp/webr|Users/\w+)/", text), f"{rel}: a machine-specific path"
        if f.suffix in (".js", ".css", ".html") or rel.parts[0] == "web":
            assert not re.search(r"https?://", text), f"{rel}: an external URL (the canvas must be 100% offline)"


def test_runtime_uses_the_standard_library_only():
    _stdlib = getattr(sys, "stdlib_module_names", None)
    if _stdlib is None:
        import pkgutil
        _stdlib = set(sys.builtin_module_names) | {m.name for m in pkgutil.iter_modules()} | {"__future__"}
    stdlib = set(_stdlib)
    for f in (REPO_ROOT / "zeal_sdtm").rglob("*.py"):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module or ""]
            for n in names:
                top = n.split(".")[0]
                assert top in stdlib or top == "zeal_sdtm", f"{f.relative_to(REPO_ROOT)} imports {n}"


def test_generated_artifacts_are_ignored():
    ignored = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").split()
    for pattern in ("__pycache__/", ".pytest_cache/", "node_modules/", "zeal_out/", "zeal_e2e/", "*_offline.html",
                    "test-results/", "playwright-report/"):
        assert pattern in ignored, pattern
