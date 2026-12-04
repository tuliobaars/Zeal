# SPDX-License-Identifier: MIT
"""tests/USE_CASES.md stays true: every test it names exists, and every
file of tests serves a use case it lists."""
import re
from pathlib import Path

HERE = Path(__file__).parent
DOC = (HERE / "USE_CASES.md").read_text(encoding="utf-8")
REFS = re.findall(r"\b(py|js):([\w.]+)::([^,|()\n]+?)(?=\s*(?:,|\||\)|\*\*|$))", DOC, flags=re.M)
REFS = [r for r in REFS if r[1] != "FILE"]  # the format's own example


def _js_titles(name):
    src = (HERE / "js" / name).read_text(encoding="utf-8")
    return re.findall(r"""^\s*test\((?:"([^"]*)"|`([^`]*)`)""", src, flags=re.M)


def test_every_reference_is_a_test():
    assert len(REFS) > 250
    missing = []
    for kind, file, name in REFS:
        name = name.strip()
        if kind == "py":
            p = HERE / file
            if not p.exists() or not re.search(rf"^def {re.escape(name)}\(", p.read_text(encoding="utf-8"), flags=re.M):
                missing.append(f"{file}::{name}")
        else:
            p = HERE / "js" / file
            titles = [a or b for a, b in _js_titles(file)] if p.exists() else []
            # a template title (`...${p}`) matches by its fixed start
            if not any(t.startswith(name) or name.startswith(t.split("${")[0]) and "${" in t for t in titles):
                missing.append(f"{file}::{name}")
    assert missing == []


def test_every_test_file_serves_a_use_case():
    named = {f for _, f, _ in REFS}
    files = {p.name for p in HERE.glob("test_*.py")} | {p.name for p in (HERE / "js").glob("*.spec.js")}
    assert files - named == set()
