#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""One-command verification of the acceptance checklist.

Runs the whole pytest suite once (optionally under coverage), then reports each criterion:

    python3 scripts/verify.py                 # SQLite + offline PG parity + UI (if Playwright is installed)
    PROTOCOL_TRACKER_TEST_PG_DSN=postgresql://user@host/db python3 scripts/verify.py   # + live PostgreSQL 16
    python3 scripts/verify.py --coverage      # + line/branch coverage (needs `pip install coverage`)

Exit code 0 only if every criterion that could run passed (skips are reported, not hidden).
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

PROJECT = Path(__file__).resolve().parent.parent
V1_FILES = ("test_models_and_db", "test_catalog_and_studies", "test_deliverables_and_workflow",
            "test_specs_and_validation", "test_seed_export_cli_server")


def run_suite(coverage: bool) -> tuple[int, list[dict[str, str]], str]:
    junit = Path(tempfile.mkdtemp()) / "junit.xml"
    base = ["-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={junit}"]
    cmd = [sys.executable, "-m", "coverage", "run", "--branch", "--source=protocol_tracker", *base] if coverage \
        else [sys.executable, *base]
    proc = subprocess.run(cmd, cwd=PROJECT, capture_output=True, text=True)
    if not junit.exists():
        sys.exit(f"pytest did not produce results:\n{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}")
    cases = []
    for tc in ET.parse(junit).getroot().iter("testcase"):
        outcome = "passed"
        for tag in ("failure", "error", "skipped"):
            node = tc.find(tag)
            if node is not None:
                outcome = {"failure": "failed", "error": "failed", "skipped": "skipped"}[tag]
                reason = node.get("message", "")
                break
        else:
            reason = ""
        cases.append({"file": tc.get("classname", "").split(".")[-2] if "." in tc.get("classname", "") else tc.get("classname", ""),
                      "classname": tc.get("classname", ""), "name": tc.get("name", ""), "outcome": outcome, "reason": reason})
    return proc.returncode, cases, proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else ""


def module_of(case: dict[str, str]) -> str:
    for part in case["classname"].split("."):
        if part.startswith("test_"):
            return part
    return case["classname"]


def summarize(cases: list[dict[str, str]], predicate: object) -> tuple[int, int, int, list[str]]:
    sel = [c for c in cases if predicate(c)]  # type: ignore[operator]
    passed = sum(c["outcome"] == "passed" for c in sel)
    failed = [f"{c['name']}: {c['reason'][:120]}" for c in sel if c["outcome"] == "failed"]
    skipped = sum(c["outcome"] == "skipped" for c in sel)
    return passed, len(failed), skipped, failed


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--coverage", action="store_true", help="measure coverage (requires the 'coverage' package)")
    args = ap.parse_args()
    print(f"Running the full suite in {PROJECT} ...", flush=True)
    code, cases, tail = run_suite(args.coverage)
    print(f"pytest: {tail}\n")
    live_pg = bool(os.environ.get("PROTOCOL_TRACKER_TEST_PG_DSN"))
    checks = [
        ("All tests (pytest -q)", lambda c: True, None),
        ("AC1 import synthetic v1 + v2 (.md/.docx)", lambda c: "test_ac1" in c["name"], None),
        ("AC2 structured diff + impacted deliverables flagged", lambda c: "test_ac2" in c["name"], None),
        ("AC3 a different validator must sign before Done", lambda c: "test_ac3" in c["name"], None),
        ("AC4 PostgreSQL 16 DDL/query parity (offline)", lambda c: "test_ac4" in c["name"] and "live" not in c["name"], None),
        ("AC4 PostgreSQL 16 parity (live server)", lambda c: "test_ac4_live" in c["name"] or
         (module_of(c) == "test_storage_backends" and "TestPostgresBackend" in c["classname"]), "needs DSN"),
        ("AC5 the 55 original v1 tests pass, unmodified", lambda c: module_of(c) in V1_FILES or "test_ac5" in c["name"], None),
        ("AC6 headless Playwright UI suite vs local server", lambda c: module_of(c) == "test_ui_playwright", "needs Playwright"),
        ("Zeal integration (WSGI mount, SSO, events)", lambda c: module_of(c) == "test_integration", None),
        ("Repo size budget (<50 MB, files <10 MB)", lambda c: module_of(c) == "test_repo_budget", None),
    ]
    ok = True
    width = max(len(c[0]) for c in checks)
    for label, pred, optional in checks:
        passed, failed, skipped, failures = summarize(cases, pred)
        if label.startswith("AC5"):
            v1_passed = sum(1 for c in cases if module_of(c) in V1_FILES and c["outcome"] == "passed")
            good = failed == 0 and v1_passed == 55
            detail = f"{v1_passed}/55 v1 tests passed" + ("" if failed == 0 else f", {failed} failed")
        elif passed == 0 and skipped and optional:
            good, detail = True, f"SKIPPED ({optional}): {skipped} test(s)"
        else:
            good = failed == 0 and passed > 0 and not (skipped and not optional and label.startswith("AC"))
            detail = f"{passed} passed" + (f", {failed} FAILED" if failed else "") + (f", {skipped} skipped" if skipped else "")
        mark = "PASS" if good and "SKIPPED" not in detail else ("SKIP" if good else "FAIL")
        print(f"  [{mark}] {label:<{width}}  {detail}")
        for f in failures[:5]:
            print(f"         - {f}")
        ok &= good
    if not live_pg:
        print("\n  Live PostgreSQL checks were skipped: set PROTOCOL_TRACKER_TEST_PG_DSN to a PostgreSQL 16 database.")
    if args.coverage:
        rep = subprocess.run([sys.executable, "-m", "coverage", "report", "--skip-empty"], cwd=PROJECT,
                             capture_output=True, text=True)
        total = [ln for ln in rep.stdout.splitlines() if ln.startswith("TOTAL")]
        print(f"\n  Coverage (line + branch): {total[0].split()[-1] if total else 'n/a'}")
    print("\nRESULT:", "ALL CHECKS PASSED" if ok and code == 0 else "SOME CHECKS FAILED")
    return 0 if ok and code == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
