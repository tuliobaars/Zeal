# SPDX-License-Identifier: MIT
"""Run a generated R program with Rscript, or with webR (R in WebAssembly) under Node."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def webr_dist() -> Path | None:
    """The webR distribution folder: ``ZEAL_WEBR_DIR``, or ``node_modules/webr`` nearby."""
    candidates = []
    if os.environ.get("ZEAL_WEBR_DIR"):
        candidates.append(Path(os.environ["ZEAL_WEBR_DIR"]))
    for base in (Path.cwd(), HERE.parent.parent, Path.home()):
        candidates.append(base / "node_modules" / "webr")
    for c in candidates:
        for d in (c / "dist", c):
            if (d / "webr.mjs").is_file() and (d / "R.wasm").is_file():
                return d.resolve()
    return None


def r_engine() -> str | None:
    """``"Rscript"`` when R is installed, ``"webr"`` when Node and webR are available, else ``None``."""
    if shutil.which("Rscript"):
        return "Rscript"
    if shutil.which("node") and webr_dist() is not None:
        return "webr"
    return None


def run_r(code: str, env: dict[str, str], *, timeout: int = 600) -> tuple[bool, str]:
    """Run R ``code`` with environment variables ``env`` (folders). Returns ``(ok, log)``."""
    engine = r_engine()
    if engine is None:
        raise RuntimeError("R is not available: install R (Rscript) or Node.js with `npm install webr`")
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "pipeline.R"
        script.write_text(code, encoding="utf-8")
        log = Path(tmp) / "log.txt"
        if engine == "Rscript":
            proc = subprocess.run(
                ["Rscript", str(script)], env={**os.environ, **env}, capture_output=True, text=True, timeout=timeout,
            )
            return proc.returncode == 0, proc.stdout + proc.stderr
        pairs = [f"{k}={Path(v).resolve()}" for k, v in env.items()]
        proc = subprocess.run(
            ["node", str(HERE / "webr_run.mjs"), str(webr_dist()), str(script.resolve()), str(log.resolve()), *pairs],
            capture_output=True, text=True, timeout=timeout,
        )
        text = log.read_text(encoding="utf-8") if log.exists() else ""
        return proc.returncode == 0, text + proc.stderr
