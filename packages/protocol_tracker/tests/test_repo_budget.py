# SPDX-License-Identifier: MIT
"""Size budget: the whole repository stays under 50 MB and no single file reaches 10 MB.

Counts every file that is tracked or would be added (i.e. not git-ignored) plus the .git
history itself, so generated artifacts (databases, exports, browser downloads, coverage)
cannot silently bloat the repo.
"""
from __future__ import annotations

from pathlib import Path
import shutil
import subprocess

PROJECT = Path(__file__).resolve().parent.parent
MAX_TOTAL = 50 * 1024 * 1024
MAX_FILE = 10 * 1024 * 1024


def _repo_root() -> Path:
    return PROJECT


def _candidate_files(root: Path) -> list[Path]:
    if shutil.which("git") and (root / ".git").exists():
        out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=root,
                             capture_output=True, check=True)
        return [root / p for p in out.stdout.decode("utf-8").split("\0") if p and (root / p).is_file()]
    skip = {".git", "__pycache__", ".pytest_cache", ".venv", "node_modules"}
    return [p for p in root.rglob("*") if p.is_file() and not (set(p.relative_to(root).parts) & skip)]


def test_repository_size_budget() -> None:
    root = _repo_root()
    files = _candidate_files(root)
    assert files, "no files found"
    sizes = {p: p.stat().st_size for p in files}
    biggest, biggest_size = max(sizes.items(), key=lambda kv: kv[1])
    git_dir = root / ".git"
    history = sum(p.stat().st_size for p in git_dir.rglob("*") if p.is_file()) if git_dir.is_dir() else 0
    total = sum(sizes.values()) + history
    assert biggest_size < MAX_FILE, f"{biggest} is {biggest_size / 1e6:.1f} MB (limit 10 MB)"
    assert total < MAX_TOTAL, f"repository is {total / 1e6:.1f} MB (limit 50 MB)"


def test_generated_artifacts_are_ignored() -> None:
    ignore = (PROJECT / ".gitignore").read_text(encoding="utf-8")
    for pattern in ("*.db", "*.db-wal", "tracker.html", "test-results/", "ms-playwright/", ".coverage", "htmlcov/"):
        assert pattern in ignore, pattern
