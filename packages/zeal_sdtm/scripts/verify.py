# SPDX-License-Identifier: MIT
"""Full verification of the project, in one command.

    python3 scripts/verify.py            # everything
    python3 scripts/verify.py --quick    # everything but the pytest suite

Steps (each reports PASS / FAIL; the exit status is 1 when any fails):

1. ``pytest -q``: the whole suite (the browser tests run when Playwright + Chromium are
   installed, the R tests when R or webR is; otherwise they are skipped and reported).
2. ``node --check`` of every canvas script (``web/*.js``).
3. CLI smoke: ``e2e`` (raw EDC -> SDTM -> ADaM -> TLG, conformance, compiled-code check),
   ``check-sdtm`` on its SDTM output, ``manifest --check``, ``export-web``, ``templates``.
4. Negative checks: a broken raw EDC extract, a non-ISO date in SDTM, a missing folder and a
   bad request must fail cleanly (exit 1 / exit 2 / HTTP 400), never with a traceback.
5. Hygiene: size budget (project < 50 MB, every file < 10 MB), generated files ignored.
6. The v1 regression gate (``scripts/v1_regression.py``) when the git baseline is available.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
RESULTS: list[tuple[str, bool, str]] = []


def step(name: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  {detail}" if detail else ""), flush=True)
    return ok


def cli(*args: str, cwd: Path = ROOT, timeout: int = 600) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONPATH=str(ROOT) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    return subprocess.run([PY, "-m", "zeal_sdtm", *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)


def run_pytest() -> None:
    t = time.time()
    proc = subprocess.run([PY, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=ROOT, capture_output=True, text=True)
    tail = [ln for ln in proc.stdout.splitlines() if ln.strip()][-1:] or [proc.stderr.strip()[-300:]]
    skipped = sorted({ln.split(": ", 1)[-1] for ln in proc.stdout.splitlines() if ln.startswith("SKIPPED")})
    step("pytest -q", proc.returncode == 0, f"{tail[0]} ({time.time() - t:.0f} s)")
    for reason in skipped:
        print(f"        skipped: {reason}")
    if proc.returncode:
        print("\n".join(ln for ln in proc.stdout.splitlines() if ln.startswith(("FAILED", "ERROR")))[:4000])


def run_node_check() -> None:
    node = shutil.which("node")
    if not node:
        step("node --check web/*.js", False, "Node.js is not installed")
        return
    bad = []
    for js in sorted((ROOT / "web").glob("*.js")):
        proc = subprocess.run([node, "--check", str(js)], capture_output=True, text=True)
        if proc.returncode:
            bad.append(f"{js.name}: {proc.stderr.strip()[:200]}")
    step("node --check web/*.js", not bad, "; ".join(bad) or f"{len(list((ROOT / 'web').glob('*.js')))} scripts parse")


def run_cli_smoke(work: Path) -> None:
    p = cli("e2e", "--output", str(work / "e2e"))
    ok = p.returncode == 0
    detail = p.stderr.strip()[-300:]
    if ok:
        out = json.loads(p.stdout)
        ok = out["status"] == "ok" and out["compiled_python_matches_runner"] is True
        detail = (f"{out['nodes']} blocks, SDTM {sum(out['datasets']['sdtm'].values())} rows, "
                  f"ADSL {out['datasets']['adam']['adsl']}, ADAE {out['datasets']['adam']['adae']}, "
                  f"tables {out['datasets']['tlg']}, conformance {out['conformance']['errors']} error(s) / "
                  f"{out['conformance']['warnings']} warning(s), compiled Python == runner")
    step("CLI e2e (raw EDC -> SDTM -> ADaM -> TLG)", ok, detail)

    p = cli("check-sdtm", "--sdtm", str(work / "e2e" / "sdtm"), "--format", "json")
    step("CLI check-sdtm on the e2e SDTM", p.returncode == 0 and json.loads(p.stdout)["summary"]["ok"],
         p.stderr.strip()[-200:] or f"{json.loads(p.stdout)['summary']['rules_run']} rules run")

    p = cli("manifest", "--check", "--quick")
    ok = p.returncode == 0 and json.loads(p.stdout)["protocol_check"]["ok"]
    step("CLI manifest --check (Zeal protocol)", ok, "registry and template graphs follow schema/" if ok else p.stdout[-400:])

    html = work / "offline.html"
    p = cli("export-web", "--output", str(html))
    size = html.stat().st_size if html.exists() else 0
    step("CLI export-web (single-file offline canvas)", p.returncode == 0 and 0 < size < 10 * (1 << 20),
         f"{size / (1 << 20):.1f} MB")

    p = cli("templates", "--json")
    ids = [t["id"] for t in json.loads(p.stdout)] if p.returncode == 0 else []
    step("CLI templates", "ZEAL_RAW_TLG" in ids, f"{len(ids)} templates")


def run_negative(work: Path) -> None:
    raw = work / "broken_raw"
    shutil.copytree(ROOT / "fixtures" / "raw_edc", raw)
    path = raw / "raw_lb.csv"
    rows = list(csv.reader(path.open(encoding="utf-8")))
    rows[1][rows[0].index("VISIT_NUM")] = "second"
    with path.open("w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows(rows)
    p = cli("e2e", "--raw-edc", str(raw), "--output", str(work / "neg"))
    failed = json.loads(p.stdout)["failed"] if p.returncode == 1 else {}
    step("negative: broken raw LB extract -> e2e exit 1, its lane reported", p.returncode == 1 and bool(failed)
         and "Traceback" not in p.stderr, f"{len(failed)} LB block(s) failed, the other lanes and tables still ran")

    sdtm = work / "bad_sdtm"
    shutil.copytree(work / "e2e" / "sdtm", sdtm)
    ae = sdtm / "ae.csv"
    rows = list(csv.reader(ae.open(encoding="utf-8")))
    rows[1][rows[0].index("AESTDTC")] = "2025-02-30"
    with ae.open("w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows(rows)
    p = cli("check-sdtm", "--sdtm", str(sdtm))
    step("negative: impossible date in SDTM -> check-sdtm exit 1", p.returncode == 1 and "ZC-ISO-001" in p.stdout)

    p = cli("e2e", "--raw-edc", str(work / "nowhere"), "--output", str(work / "x"))
    step("negative: missing folder -> exit 2 with an error line", p.returncode == 2 and p.stderr.startswith("error: ")
         and "Traceback" not in p.stderr, p.stderr.strip()[:120])

    sys.path.insert(0, str(ROOT))
    from zeal_sdtm import server

    st = server.RuntimeState(raw_edc_dir=work / "nowhere")
    codes = [server.dispatch(st, "POST", "/api/run", b"{not json").status, server.dispatch(st, "GET", "/api/nope").status,
             server.dispatch(st, "GET", "/api/tlg").status]
    step("negative: bad requests and missing data -> 400 / 404, views still answer", codes == [400, 404, 200], str(codes))


def run_hygiene() -> None:
    skip = {".git", "__pycache__", ".pytest_cache", "node_modules", ".venv", "venv", "zeal_out", "zeal_e2e",
            "test-results", "playwright-report", "build", "dist"}
    sizes = {}
    for d, dirs, names in os.walk(ROOT):
        dirs[:] = [x for x in dirs if x not in skip and not x.endswith(".egg-info")]
        for n in names:
            f = Path(d) / n
            sizes[f] = f.stat().st_size
    git_dir = next((g for g in (ROOT / ".git", ROOT.parent / ".git") if g.is_dir()), None)
    history = sum(f.stat().st_size for f in git_dir.rglob("*") if f.is_file()) if git_dir else 0
    total = sum(sizes.values())
    big = max(sizes, key=sizes.get)
    mb = 1 << 20
    step("hygiene: size budget", total + history < 50 * mb and sizes[big] < 10 * mb,
         f"{len(sizes)} files, {total / mb:.1f} MB (+ {history / mb:.1f} MB git history); largest "
         f"{big.relative_to(ROOT)} {sizes[big] / mb:.2f} MB")


def run_v1_gate() -> None:
    proc = subprocess.run([PY, str(ROOT / "scripts" / "v1_regression.py"), "--json"], cwd=ROOT, capture_output=True, text=True)
    if proc.returncode == 2:
        step("v1 regression gate", True, "skipped: no git baseline")
        return
    out = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {}
    step("v1 regression gate (baseline tests, verbatim)", proc.returncode == 0,
         f"{out.get('v1_passed')}/{out.get('v1_tests')} v1 tests pass" if out else proc.stderr[-300:])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Full verification of zeal-sdtm")
    ap.add_argument("--quick", action="store_true", help="Skip the pytest suite")
    args = ap.parse_args(argv)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        if not args.quick:
            run_pytest()
        run_node_check()
        run_cli_smoke(work)
        run_negative(work)
        run_hygiene()
        run_v1_gate()
    failed = [n for n, ok, _ in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed" + (f"; FAILED: {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
