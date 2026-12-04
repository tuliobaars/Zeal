# SPDX-License-Identifier: MIT
"""Zeal needs no R: no R file in the project, no R package files, nothing
that starts R, no file named after R.

R remains as a language Zeal reads and writes (the TLG templates'
sources, the R v1 / R v2.0 cards of the code deck, R code pasted on the
canvas): Zeal's own parser and interpreter (zeal/r, zeal/tlg) run it in
Python; every template also exists as a Python script
(zeal/library/templates_py).
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP = {"node_modules", "build", ".venv", "test-results", "__pycache__", ".git"}


def _files():
    for p in ROOT.rglob("*"):
        if p.is_file() and not (set(p.relative_to(ROOT).parts) & SKIP):
            yield p


def test_no_r_files():
    bad = [str(p.relative_to(ROOT)) for p in _files()
           if p.suffix in (".R", ".r", ".Rmd", ".rmd", ".Rproj", ".rds", ".RData", ".rda")
           or p.name in ("DESCRIPTION", "NAMESPACE", "renv.lock", ".Rbuildignore", ".Rprofile")]
    assert bad == []


def test_no_file_named_after_r():
    bad = [str(p.relative_to(ROOT)) for p in _files() if re.match(r"^r_", p.name)]
    assert bad == []


def test_nothing_starts_r():
    pat = re.compile(r"\bRscript\b|subprocess\.[a-z_]+\(\s*\[\s*[\"']R[\"']|shutil\.which\([\"']R(script)?[\"']\)")
    bad = []
    for p in _files():
        if p.suffix in (".py", ".js", ".sh", ".json", ".toml") and p.name != "test_r_free.py":
            if pat.search(p.read_text(encoding="utf-8", errors="ignore")):
                bad.append(str(p.relative_to(ROOT)))
    assert bad == []


def test_every_template_has_its_python():
    from zeal.tlg import library
    have = {p.stem for p in (ROOT / "zeal" / "library" / "templates_py").glob("*.py")}
    assert {t["id"] for t in library.templates()} <= have


def test_gen4s_name_is_nowhere():
    """Gen 4's name is gone from every file (the page's compressed data: tests/test_index_html.py)."""
    old = "teal" + "deck"
    bad = []
    for p in _files():
        if p.suffix in (".png", ".woff2", ".gz", ".pkl", ".parquet", ".xpt", ".sas7bdat", ".xlsx"):
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if old in text.lower():
            bad.append(str(p.relative_to(ROOT)))
    assert bad == []
