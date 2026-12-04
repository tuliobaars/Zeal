# SPDX-License-Identifier: MIT
"""Zeal runs on Python 3.9 and later (macOS's system Python is 3.9): no file
of the project uses what 3.9 cannot read (tools/py39_check.py), and the
packages it needs install there (requirements.txt, pyproject.toml)."""
import re
import sys
from pathlib import Path

ZEAL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ZEAL / "tools"))
import py39_check  # noqa: E402


def test_every_file_reads_on_python_3_9():
    bad = [m for p in py39_check.files() for m in py39_check.problems(p)]
    assert bad == []


def test_the_checker_finds_what_3_9_cannot_read(tmp_path):
    cases = {
        "match.py": "match x:\n    case 1:\n        pass\n",
        "union.py": "isinstance(1, int | str)\n",
        "zip.py": "zip([1], [2], strict=True)\n",
        "ann.py": "def f(x: int | None):\n    return x\n",
    }
    for name, src in cases.items():
        p = tmp_path / name
        p.write_text(src)
        assert py39_check.problems(p), name
    if sys.version_info >= (3, 12):
        p = tmp_path / "fstring.py"
        p.write_text("x = 1\ny = f\"{'a\\n'.join(['b'])}\"\n")
        assert any("backslash" in m for m in py39_check.problems(p))


def test_python_3_9_is_what_the_project_asks_for():
    toml = (ZEAL / "pyproject.toml").read_text()
    assert 'requires-python = ">=3.9"' in toml
    req = (ZEAL / "requirements.txt").read_text()
    for pkg in ("pandas", "numpy", "scipy", "statsmodels", "matplotlib", "pyarrow", "openpyxl", "jsonschema", "pyreadstat", "pytest"):
        assert re.search(rf"^{pkg}\b", req, re.M), pkg
    # pyreadstat 1.3 has no wheels for 3.9: 3.9 stays on 1.2
    assert 'pyreadstat>=1.2,<1.3; python_version < "3.10"' in req
