# SPDX-License-Identifier: MIT
"""The repository for submission: everything Zeal needs to run and to be tested, and nothing that is made
again by running it, in at most 50 MB, no file of 10 MB or more.

    python tools/make_submission.py                 # ../submission/zeal (next to the project, in its repository)
    python tools/make_submission.py OUT --check     # then its smoke test: its own Python runs its ADaM tests
    python tools/make_submission.py OUT --zip       # also OUT.zip, split in parts under 10 MB if it is larger

Left out (made again by npm install, npm test, python -m zeal build / serve): node_modules/, build/,
test-results/, playwright-report/, instance/ (a team's database), __pycache__/, .pytest_cache/, .coverage,
.git/ and this tool's own output. Kept: the code (zeal/, www/, tools/), the data (fixtures/, zeal/library/,
zeal/specs/), the tests and their references (tests/, tests/golden/), the pages built from it (index.html,
demo.html), the documentation and its pictures (README.md, report.md, docs/), the project's files.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ZEAL = Path(__file__).resolve().parents[1]
LIMIT_TOTAL = 50 * 1024 * 1024
LIMIT_FILE = 10 * 1024 * 1024
SKIP_DIRS = {"node_modules", "build", "test-results", "playwright-report", "instance", "__pycache__", ".pytest_cache", ".git",
             "submission", "dist", ".venv", ".ruff_cache"}
SKIP_FILES = {".coverage"}
SKIP_SUFFIXES = (".pyc", ".pyo")


def files(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".coverage"))
        for f in sorted(filenames):
            if f in SKIP_FILES or f.endswith(SKIP_SUFFIXES) or f.startswith(".coverage."):
                continue
            yield Path(dirpath) / f


def make(out: Path) -> dict:
    out = Path(out).resolve()  # inside the project, name it "submission" or "dist" (left out of itself)
    if out.exists():
        shutil.rmtree(out)
    dest = out / "zeal"
    listed = []
    for src in files(ZEAL):
        rel = src.relative_to(ZEAL)
        if out in src.parents:
            continue
        to = dest / rel
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, to)
        listed.append({"path": "zeal/" + rel.as_posix(), "bytes": to.stat().st_size,
                       "sha256": hashlib.sha256(to.read_bytes()).hexdigest()})
    lic = ZEAL.parent / "LICENSE"
    if lic.exists():
        shutil.copy2(lic, out / "LICENSE")
        listed.append({"path": "LICENSE", "bytes": lic.stat().st_size, "sha256": hashlib.sha256(lic.read_bytes()).hexdigest()})
    total = sum(x["bytes"] for x in listed)
    biggest = sorted(listed, key=lambda x: -x["bytes"])[:10]
    report = {"files": len(listed), "bytes": total, "megabytes": round(total / 1024 / 1024, 2),
              "largest": [{"path": x["path"], "megabytes": round(x["bytes"] / 1024 / 1024, 2)} for x in biggest],
              "limits": {"total_mb": 50, "file_mb": 10}, "ok": total <= LIMIT_TOTAL and biggest[0]["bytes"] < LIMIT_FILE}
    (out / "MANIFEST.json").write_text(json.dumps({"summary": report, "files": listed}, indent=1) + "\n")
    (out / "README-SUBMISSION.md").write_text(
        "# Zeal, for submission\n\n"
        f"{report['files']} files, {report['megabytes']} MB; the largest: {report['largest'][0]['path']} "
        f"({report['largest'][0]['megabytes']} MB). Every file is listed with its SHA-256 in MANIFEST.json.\n\n"
        "The whole project, without what running it makes again:\n\n"
        "```sh\ncd zeal\npython3 -m pip install -r requirements.txt    # Python 3.9 or later\n"
        "python3 -m pytest tests/test_adam.py          # the ADaM: derivations, contract, QC diff\n"
        "python3 -m zeal serve                         # http://127.0.0.1:8765/\n"
        "python3 -m zeal demo && python3 -m zeal serve # with the demo team (lee / zeal-demo)\n"
        "npm install && npx playwright install chromium && npm test   # everything (Node 18+)\n```\n\n"
        "index.html and demo.html open in a browser as they are (no server). Left out, and made again by the "
        "commands above: node_modules/, build/, test results, caches, a team's database (instance/).\n")
    return report


def check(out: Path) -> int:
    """The copy works on its own: its ADaM tests and the use-case map run from it (not from the project)."""
    env = dict(os.environ, ZEAL_STATE_DIR=str(out / "zeal" / "build" / "state"), PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_adam.py", "tests/test_use_cases.py",
                        "tests/test_schema.py"], cwd=out / "zeal", env=env)
    r2 = subprocess.run([sys.executable, "-m", "zeal", "qc"], cwd=out / "zeal", env=env, capture_output=True, text=True)
    print(r2.stdout)
    shutil.rmtree(out / "zeal" / "build", ignore_errors=True)
    for d in (out / "zeal").rglob("__pycache__"):
        shutil.rmtree(d, ignore_errors=True)
    return r.returncode or r2.returncode


def zip_parts(out: Path) -> list[Path]:
    """out.zip; if it is 10 MB or more: out.zip.001, .002, ... each under 10 MB (cat them back together)."""
    z = out.with_suffix(".zip")
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for f in sorted(p for p in out.rglob("*") if p.is_file()):
            zf.write(f, f.relative_to(out.parent).as_posix())
    if z.stat().st_size < LIMIT_FILE:
        return [z]
    parts, size = [], 9 * 1024 * 1024
    with open(z, "rb") as fh:
        k = 1
        while chunk := fh.read(size):
            p = Path(f"{z}.{k:03d}")
            p.write_bytes(chunk)
            parts.append(p)
            k += 1
    z.unlink()
    return parts


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    out = Path(args[0]) if args else ZEAL.parent / "submission"
    rep = make(out)
    print(json.dumps(rep, indent=1))
    code = 0 if rep["ok"] else 1
    if "--check" in argv:
        code = code or check(out)
    if "--zip" in argv:
        for p in zip_parts(out):
            print(p, round(p.stat().st_size / 1024 / 1024, 2), "MB")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
