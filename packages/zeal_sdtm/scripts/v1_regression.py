# SPDX-License-Identifier: MIT
"""Regression gate: the version-1 test suite, unchanged, against the current code.

Takes the baseline commit (default: the repository's first commit), collects the IDs of its
test items with the baseline code (the "v1 tests"), then runs the baseline test files,
verbatim, with the current ``zeal_sdtm`` on the path. Every v1 test item must pass. Items
that only exist because the current registry has more blocks (parametrized tests) are
reported separately: they are new tests, not v1 ones.

    python3 scripts/v1_regression.py [--rev <commit>] [--json]

Exit status: 0 when every v1 item passes, 1 otherwise, 2 when git or the baseline is missing.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tarfile
import tempfile
from io import BytesIO
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]


def git(*args: str, cwd: Path = PROJECT) -> bytes:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True).stdout


def extract(rev: str, prefix: str, dest: Path, top: Path, sub: str = "") -> None:
    """Extract ``<prefix><sub>`` of ``rev`` into ``dest`` (without the prefix)."""
    data = git("archive", "--format=tar", rev, f"{prefix}{sub}" or ".", cwd=top)
    with tarfile.open(fileobj=BytesIO(data)) as tar:
        for m in tar.getmembers():
            if not m.name.startswith(prefix):
                continue
            m.name = m.name[len(prefix):]
            if m.name:
                tar.extract(m, dest, filter="data")


def pytest_items(tests: Path, pythonpath: Path, *, run: bool) -> dict[str, str]:
    """``{test id: outcome}`` of the tests in ``tests`` with ``pythonpath`` first on the path."""
    env = dict(os.environ, PYTHONPATH=str(pythonpath), PYTHONDONTWRITEBYTECODE="1")
    report = tests.parent / ("run.txt" if run else "collect.txt")
    args = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", "-rA", str(tests.name)]
    if not run:
        args.append("--collect-only")
    proc = subprocess.run(args, cwd=tests.parent, env=env, capture_output=True, text=True)
    report.write_text(proc.stdout + proc.stderr, encoding="utf-8")
    out: dict[str, str] = {}
    for line in proc.stdout.splitlines():
        if run:
            for outcome in ("PASSED", "FAILED", "ERROR", "SKIPPED"):
                if line.startswith(outcome + " "):
                    tid = line[len(outcome) + 1:].split(" - ")[0].strip()
                    out[tid] = outcome
        elif "::" in line and not line.startswith(("=", " ")):
            out[line.strip()] = "collected"
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--rev", default=None, help="Baseline commit (default: the first commit)")
    p.add_argument("--json", action="store_true", help="Print the result as JSON")
    args = p.parse_args(argv)
    try:
        top = Path(git("rev-parse", "--show-toplevel").decode().strip())
        rev = args.rev or git("rev-list", "--max-parents=0", "HEAD").decode().split()[-1]
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"no git baseline: {exc}", file=sys.stderr)
        return 2
    prefix = str(PROJECT.relative_to(top)).replace(os.sep, "/")
    prefix = "" if prefix == "." else prefix + "/"
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "baseline"
        v1 = Path(tmp) / "v1" / "tests"
        base.mkdir()
        v1.parent.mkdir()
        extract(rev, prefix, base, top)
        extract(rev, prefix, v1.parent, top, "tests")
        ids = pytest_items(base / "tests", base, run=False)
        if not ids:
            print("the baseline collected no tests", file=sys.stderr)
            return 2
        results = pytest_items(v1, PROJECT, run=True)
    v1_results = {tid: results.get(tid, "NOT RUN") for tid in ids}
    failed = {tid: r for tid, r in v1_results.items() if r != "PASSED"}
    extra = {tid: r for tid, r in results.items() if tid not in ids}
    summary = {
        "baseline": rev[:12],
        "v1_tests": len(ids),
        "v1_passed": sum(1 for r in v1_results.values() if r == "PASSED"),
        "v1_failed": failed,
        "new_parametrized_items": {"count": len(extra), "passed": sum(1 for r in extra.values() if r == "PASSED")},
        "ok": not failed,
    }
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print(f"v1 baseline {summary['baseline']}: {summary['v1_passed']}/{summary['v1_tests']} v1 tests pass"
              + ("" if not failed else f"; FAILED: {', '.join(sorted(failed))}"))
        print(f"({len(extra)} further items come from parametrizing v1 tests over the new blocks; "
              f"{summary['new_parametrized_items']['passed']} of them pass the v1 assertions unchanged)")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
