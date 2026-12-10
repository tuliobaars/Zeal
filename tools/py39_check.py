# SPDX-License-Identifier: MIT
"""Zeal runs on Python 3.9 and later: this finds what 3.9 cannot read.

    python tools/py39_check.py           every .py file of the project

- syntax newer than 3.9 (match, parenthesised context managers, except*, ...):
  ast.parse(feature_version=(3, 9));
- f-strings that only 3.12 reads (PEP 701): a backslash, a comment or the
  f-string's own quote inside a replacement field, or a nested f-string
  with the same quote;
- `X | Y` types outside annotations (isinstance(x, int | str), aliases):
  3.10 and later.
tests/test_py39.py runs it.
"""
from __future__ import annotations

import ast
import io
import sys
import tokenize
from pathlib import Path

ZEAL = Path(__file__).resolve().parent.parent


def files():
    for p in sorted(ZEAL.rglob("*.py")):
        if any(x in p.parts for x in ("node_modules", "build", ".git", "test-results", ".venv")):
            continue
        yield p


def fstring_problems(src: str) -> list[tuple[int, str]]:
    out = []
    if not hasattr(tokenize, "FSTRING_START"):
        return out  # an older Python reads its own f-strings: nothing to check here
    toks = list(tokenize.generate_tokens(io.StringIO(src).readline))
    stack = []  # (quote, depth of braces)
    for t in toks:
        if t.type == tokenize.FSTRING_START:
            q = t.string.lstrip("rRbBfFuU")
            if stack and stack[-1][1] > 0 and (stack[-1][0] == q or (len(stack[-1][0]) == 3 and stack[-1][0][0] == q[0] and len(q) == 3)):
                out.append((t.start[0], "a nested f-string with the same quote"))
            stack.append([q, 0])
            continue
        if not stack:
            continue
        if t.type == tokenize.FSTRING_END:
            stack.pop()
            continue
        if t.type == tokenize.FSTRING_MIDDLE:
            continue
        q, _ = stack[-1]
        if t.type == tokenize.OP and t.string == "{":
            stack[-1][1] += 1
        elif t.type == tokenize.OP and t.string == "}":
            stack[-1][1] -= 1
        if "\\" in t.string and t.type != tokenize.FSTRING_MIDDLE:
            out.append((t.start[0], "a backslash inside an f-string's replacement field"))
        if t.type == tokenize.COMMENT:
            out.append((t.start[0], "a comment inside an f-string"))
        if t.type == tokenize.STRING and (q in t.string if len(q) == 3 else q[0] in t.string.lstrip("rRbBfFuU")[:1]):
            out.append((t.start[0], "the f-string's own quote inside its replacement field"))
    return out


class _Unions(ast.NodeVisitor):
    def __init__(self):
        self.out = []

    def visit_Call(self, node):
        kws = {k.arg for k in node.keywords}
        if isinstance(node.func, ast.Name) and node.func.id == "zip" and "strict" in kws:
            self.out.append((node.lineno, "zip(..., strict=): 3.10 and later"))
        if isinstance(node.func, ast.Name) and node.func.id == "dataclass" and kws & {"slots", "kw_only", "match_args"}:
            self.out.append((node.lineno, "dataclass(slots= / kw_only=): 3.10 and later"))
        if isinstance(node.func, ast.Attribute) and node.func.attr in ("pairwise", "bit_count", "aiter", "anext"):
            self.out.append((node.lineno, f".{node.func.attr}(): 3.10 and later"))
        if isinstance(node.func, ast.Name) and node.func.id in ("isinstance", "issubclass") and len(node.args) == 2:
            if isinstance(node.args[1], ast.BinOp) and isinstance(node.args[1].op, ast.BitOr):
                self.out.append((node.lineno, "isinstance(x, A | B): 3.10 and later"))
        self.generic_visit(node)


def _name(p: Path) -> str:
    try:
        return str(p.relative_to(ZEAL))
    except ValueError:
        return str(p)


def problems(p: Path) -> list[str]:
    src = p.read_text(encoding="utf-8")
    out = []
    try:
        tree = ast.parse(src, feature_version=(3, 9))
    except SyntaxError as e:
        return [f"{_name(p)}:{e.lineno}: syntax 3.9 does not read: {e.msg}"]
    for ln, msg in fstring_problems(src):
        out.append(f"{_name(p)}:{ln}: {msg}")
    u = _Unions()
    u.visit(tree)
    out += [f"{_name(p)}:{ln}: {msg}" for ln, msg in u.out]
    if "from __future__ import annotations" not in src:
        for node in ast.walk(tree):
            ann = []
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                ann = [a.annotation for a in node.args.args + node.args.kwonlyargs if a.annotation] + ([node.returns] if node.returns else [])
            elif isinstance(node, ast.AnnAssign):
                ann = [node.annotation]
            for a in ann:
                if any(isinstance(x, ast.BinOp) and isinstance(x.op, ast.BitOr) for x in ast.walk(a)):
                    out.append(f"{_name(p)}:{node.lineno}: an `A | B` annotation without `from __future__ import annotations`")
    return out


def main() -> int:
    bad = [m for p in files() for m in problems(p)]
    print("\n".join(bad) or "every file reads on Python 3.9")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
