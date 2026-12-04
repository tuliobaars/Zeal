# SPDX-License-Identifier: MIT
"""Zeal runs on Python 3.9 and later (macOS's Command Line Tools ship 3.9).

Every Python file of the project (the package, its templates as Python, the
tests, the tools) and the Python Zeal writes for the user (the code deck, a
data set's reproducible code) must read as Python 3.9 reads it:

* the grammar of 3.9: no ``match``, no ``except*``, no parenthesised
  context managers (``ast.parse(..., feature_version=(3, 9))``);
* f-strings as 3.9 reads them (PEP 701 came in 3.12): no backslash, no
  comment and no quote of the f-string's own kind inside a ``{...}``;
* annotations with ``X | None`` only in modules that read annotations
  lazily (``from __future__ import annotations``); ``isinstance(x, A | B)``
  nowhere.

With a Python 3.9 at hand (``ZEAL_PY39=/path/to/python3.9``, or
``python3.9`` on the PATH) the files are also compiled by it.
"""
from __future__ import annotations

import ast
import io
import os
import shutil
import subprocess
import sys
import tokenize
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FILES = sorted(p for d in ("zeal", "tests", "tools") for p in (ROOT / d).rglob("*.py") if "__pycache__" not in p.parts)


def test_there_are_files():
    assert len(FILES) > 250


def fstring_problems(src: str) -> list[str]:
    """What Python < 3.12 would not read in the f-strings of `src` (read with
    3.12's tokenizer, which splits f-strings into their parts)."""
    if not hasattr(tokenize, "FSTRING_START"):
        return []  # Python < 3.12 compiles the file itself (test_grammar)
    out = []
    stack = []  # the quotes of the f-strings we are in: '"', "'", '"""', "'''"
    depth = []  # the {...} depth within each
    for t in tokenize.generate_tokens(io.StringIO(src).readline):
        where = f"line {t.start[0]}"
        if t.type == tokenize.FSTRING_START:
            if stack and depth[-1] > 0:
                q = t.string.lstrip("rRfFbBuU")
                if _clash(stack[-1], q):
                    out.append(f"{where}: an f-string inside an f-string, with the same quotes")
            stack.append(t.string.lstrip("rRfFbBuU"))
            depth.append(0)
            continue
        if t.type == tokenize.FSTRING_END:
            stack.pop()
            depth.pop()
            continue
        if not stack:
            continue
        if t.type == tokenize.OP and t.string == "{":
            depth[-1] += 1
        elif t.type == tokenize.OP and t.string == "}":
            depth[-1] -= 1
        elif depth[-1] > 0 and t.type != tokenize.FSTRING_MIDDLE:
            if "\\" in t.string:
                out.append(f"{where}: a backslash inside an f-string's {{...}}: {t.string!r}")
            if t.type == tokenize.COMMENT:
                out.append(f"{where}: a comment inside an f-string's {{...}}")
            if t.type == tokenize.STRING:
                q = t.string.lstrip("rRfFbBuU")
                if _clash(stack[-1], q):
                    out.append(f"{where}: the f-string's own quotes inside its {{...}}: {t.string!r}")
    return out


def _clash(outer: str, inner: str) -> bool:
    if len(outer) == 3:
        return inner.startswith(outer)
    return inner.startswith(outer[0])


def test_fstring_check_finds_what_39_cannot_read():
    assert fstring_problems("x = f'{\"a\"}'\n") == []
    assert fstring_problems('x = f"{\'a\'}"\n') == []
    if hasattr(tokenize, "FSTRING_START"):
        assert fstring_problems('x = f"{\'\\\\n\'.join(y)}"\n')
        assert fstring_problems('x = f"{y["k"]}"\n')
        assert fstring_problems('x = f"""{y["k"]}"""\n') == []


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_grammar(path):
    src = path.read_text(encoding="utf-8")
    ast.parse(src, filename=str(path), feature_version=(3, 9))
    assert fstring_problems(src) == []


def _pep604(node) -> bool:
    return any(isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitOr) for n in ast.walk(node))


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_annotations(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    lazy = any(isinstance(n, ast.ImportFrom) and n.module == "__future__" and any(a.name == "annotations" for a in n.names)
               for n in tree.body)
    bad = []
    for n in ast.walk(tree):
        anns = []
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            a = n.args
            anns = [x.annotation for x in a.posonlyargs + a.args + a.kwonlyargs + [a.vararg, a.kwarg] if x is not None] + [n.returns]
        elif isinstance(n, ast.AnnAssign):
            anns = [n.annotation]
        if not lazy and any(x is not None and _pep604(x) for x in anns):
            bad.append(f"line {n.lineno}: X | Y in an annotation, without `from __future__ import annotations`")
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("isinstance", "issubclass") \
                and len(n.args) == 2 and isinstance(n.args[1], ast.BinOp) and isinstance(n.args[1].op, ast.BitOr):
            bad.append(f"line {n.lineno}: {n.func.id}(x, A | B) (Python 3.10)")
    assert bad == []


def test_generated_python_reads_as_39():
    """The Python Zeal writes: the code deck of templates, a data set's code."""
    from zeal import appdata, fixtures, templates
    from zeal import graph as G
    from zeal.paths import FIXTURES
    from zeal.tlg import data
    datasets = dict(fixtures.read_sdtm(FIXTURES), **data.study())
    codes = []
    for tid in ("ZEAL_ADSL", "ZEAL_STUDY", "AET02", "DMT01", "KMG01"):
        st = G.run(templates.graph_of(tid), datasets).status
        assert st.get("code_python"), tid
        codes.append(st["code_python"])
    codes.append(appdata.build_data(source="synthetic", synthetic={"N": 20, "seed": 1}).code)
    assert len(codes) >= 3
    for code in codes:
        ast.parse(code, feature_version=(3, 9))
        assert fstring_problems(code) == []


def _py39():
    exe = os.environ.get("ZEAL_PY39") or shutil.which("python3.9")
    return exe


@pytest.mark.skipif(not _py39(), reason="no Python 3.9 at hand (ZEAL_PY39=/path/to/python3.9)")
def test_python39_compiles_and_imports():
    exe = _py39()
    r = subprocess.run([exe, "-c", "import sys; print(sys.version_info[:2])"], capture_output=True, text=True)
    assert r.stdout.strip() == "(3, 9)", r.stdout + r.stderr
    r = subprocess.run([exe, "-m", "compileall", "-q", "zeal", "tests", "tools"], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    r = subprocess.run([exe, "-c", "import zeal, zeal.host, zeal.offline, zeal.app, zeal.tlg.api, zeal.adam; print('ok')"],
                       cwd=ROOT, capture_output=True, text=True)
    assert r.stdout.strip().endswith("ok"), r.stdout + r.stderr
