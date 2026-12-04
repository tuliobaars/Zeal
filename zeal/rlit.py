# SPDX-License-Identifier: MIT
"""R literals: the value syntax of the canvas's graph, read without R.

The canvas (zeal_editor.js) stores every block argument as R source
code, and its editors write a small, fixed subset of R: strings written with
``JSON.stringify`` (``"ACTARM"``), numbers (``45``, ``1e3``, ``2L``),
``TRUE``/``FALSE``/``NULL``/``NA``, vectors and lists (``c("A", "B")``,
``c(unique = "Patients")``, ``list(...)``) and bare column names (``AGE``,
```Age group```).

This module reads exactly that subset into Python values. It never evaluates
code: anything outside the subset raises :class:`RLiteralError`, so a graph
carrying arbitrary R code (an ``expr`` or ``code`` node, a ``mutate()``
expression) is reported as "needs R" rather than guessed at.

``write`` is the inverse for the same subset; ``write(read(x)) == x`` for
everything the canvas's editors produce (tests/test_rlit.py, and the
browser round trip in tests/js/canvas.spec.js).
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from typing import Any

__all__ = ["Sym", "Named", "RLiteralError", "read", "write", "strings", "to_python"]


class RLiteralError(ValueError):
    """The code is not in the literal subset the Zeal runtime reads."""


@dataclass(frozen=True)
class Sym:
    """A bare symbol (a column name): ``AGE`` or ```Age group```."""

    name: str


@dataclass(frozen=True)
class Named:
    """An ordered ``c(a = 1, 2)`` / ``list(...)``: items of (name or "", value)."""

    fn: str
    items: tuple

    def names(self) -> list[str]:
        return [n for n, _ in self.items]

    def values(self) -> list:
        return [v for _, v in self.items]

    def as_dict(self) -> dict:
        return {n: v for n, v in self.items}


_NUM = re.compile(r"-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?L?")
_IDENT = re.compile(r"(?:[A-Za-z]|\.[A-Za-z._])[A-Za-z0-9._]*|\.")
_CONST = {"TRUE": True, "T": True, "FALSE": False, "F": False, "NULL": None}
_NA = {"NA", "NA_character_", "NA_integer_", "NA_real_"}
_VECTOR_FNS = {"c", "list"}


class _P:
    def __init__(self, s: str):
        self.s, self.i = s, 0

    def ws(self):
        while self.i < len(self.s) and self.s[self.i] in " \t\r\n":
            self.i += 1

    def peek(self) -> str:
        self.ws()
        return self.s[self.i] if self.i < len(self.s) else ""

    def fail(self, what: str):
        raise RLiteralError(f"{what} at position {self.i} in {self.s!r}")

    def string(self) -> str:
        q = self.s[self.i]
        j = self.i + 1
        out = []
        while j < len(self.s):
            ch = self.s[j]
            if ch == "\\":
                out.append(self.s[j : j + 2])
                j += 2
                continue
            if ch == q:
                break
            out.append(ch)
            j += 1
        else:
            self.fail("unterminated string")
        body = "".join(out)
        self.i = j + 1
        # the canvas writes JSON.stringify(): JSON escapes; R's \' and \` too
        body = body.replace("\\'", "'").replace("\\`", "`")
        if q == "'":
            body = body.replace('"', '\\"')
        try:
            return json.loads('"' + body + '"')
        except json.JSONDecodeError:
            self.fail("unsupported escape in string")

    def backtick(self) -> Sym:
        j = self.i + 1
        out = []
        while j < len(self.s) and self.s[j] != "`":
            if self.s[j] == "\\" and j + 1 < len(self.s):
                out.append(self.s[j + 1])
                j += 2
                continue
            out.append(self.s[j])
            j += 1
        if j >= len(self.s):
            self.fail("unterminated backtick name")
        self.i = j + 1
        return Sym("".join(out))

    def value(self):
        ch = self.peek()
        if not ch:
            self.fail("missing value")
        if ch in "\"'":
            return self.string()
        if ch == "`":
            return self.backtick()
        m = _NUM.match(self.s, self.i)
        if m and (ch.isdigit() or ch in ".-"):
            # `-` only as a number sign; `.x` is an identifier
            if not (ch == "." and _IDENT.match(self.s, self.i) and not m.group(0)[1:2].isdigit()):
                self.i = m.end()
                t = m.group(0)
                if t.endswith("L"):
                    return int(t[:-1])
                f = float(t)
                return int(f) if re.fullmatch(r"-?\d+", t) else f
        m = _IDENT.match(self.s, self.i)
        if not m:
            self.fail("unexpected character")
        word = m.group(0)
        self.i = m.end()
        if self.peek() == "(":
            if word not in _VECTOR_FNS:
                self.fail(f"function call {word}() is R code, not a literal")
            self.i += 1
            return self.items(word)
        if word in _CONST:
            return _CONST[word]
        if word in _NA:
            return math.nan if word == "NA_real_" else None
        if word in ("Inf", "-Inf"):
            return math.inf
        return Sym(word)

    def items(self, fn: str) -> Named:
        out = []
        if self.peek() == ")":
            self.i += 1
            return Named(fn, tuple())
        while True:
            name = ""
            save = self.i
            self.ws()
            ch = self.peek()
            cand = None
            if ch == "`":
                cand = self.backtick().name
            elif ch == '"':
                cand = self.string()
            else:
                m = _IDENT.match(self.s, self.i)
                if m:
                    cand = m.group(0)
                    self.i = m.end()
            if cand is not None and self.peek() == "=" and self.s[self.i + 1 : self.i + 2] != "=":
                self.i += 1
                name = cand
            else:
                self.i = save
            out.append((name, self.value()))
            ch = self.peek()
            if ch == ",":
                self.i += 1
                continue
            if ch == ")":
                self.i += 1
                return Named(fn, tuple(out))
            self.fail("expected , or )")


def read(code: str | None) -> Any:
    """Read one R literal. Empty / None reads as None (an unset argument)."""
    if code is None:
        return None
    code = str(code)
    if not code.strip():
        return None
    p = _P(code)
    v = p.value()
    if p.peek() != "":
        p.fail("trailing code after the literal")
    return v


def to_python(v: Any) -> Any:
    """A read literal as plain Python: vectors as lists (or dicts, when every
    item is named), symbols as their name."""
    if isinstance(v, Sym):
        return v.name
    if isinstance(v, Named):
        vals = [to_python(x) for x in v.values()]
        names = v.names()
        if names and all(names):
            return dict(zip(names, vals))
        return vals
    return v


def strings(code: str | None) -> list[str] | None:
    """``"a"`` or ``c("a", "b")`` (or bare names) -> ["a", "b"]; like the
    canvas's R.strings(). None if the code is something else."""
    try:
        v = read(code)
    except RLiteralError:
        return None
    if v is None:
        return []
    if isinstance(v, (str, Sym)):
        return [to_python(v)]
    if isinstance(v, Named) and v.fn == "c" and all(isinstance(x, (str, Sym)) for x in v.values()):
        return [to_python(x) for x in v.values()]
    return None


def _str(s: str) -> str:
    # the canvas's R.str(): JSON.stringify(String(s)); JSON escapes are valid R
    return json.dumps(s, ensure_ascii=False)


def _name(n: str) -> str:
    return n if re.fullmatch(r"[A-Za-z.][A-Za-z0-9._]*", n) else "`" + n.replace("`", "\\`") + "`"


def write(v: Any) -> str:
    """Python value -> R literal, as the canvas's editors write it."""
    if v is None:
        return "NULL"
    if v is True:
        return "TRUE"
    if v is False:
        return "FALSE"
    if isinstance(v, Sym):
        return _name(v.name)
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if math.isnan(v):
            return "NA_real_"
        return repr(v) if not v.is_integer() else str(int(v))
    if isinstance(v, str):
        return _str(v)
    if isinstance(v, Named):
        return v.fn + "(" + ", ".join((_name(n) + " = " if n else "") + write(x) for n, x in v.items) + ")"
    if isinstance(v, dict):
        return "c(" + ", ".join(_name(k) + " = " + write(x) for k, x in v.items()) + ")"
    if isinstance(v, (list, tuple)):
        if len(v) == 1:
            return write(v[0])
        return "c(" + ", ".join(write(x) for x in v) + ")"
    raise RLiteralError(f"cannot write {type(v).__name__} as an R literal")
