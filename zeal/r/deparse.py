# SPDX-License-Identifier: MIT
"""R's deparse(), as R writes code (src/main/deparse.c).

What Gen 4 stores and compares is R's text of an expression
(``deparse(e, width.cutoff = 500L, backtick = TRUE)``), so this follows R's
rules exactly where the templates need it:

* operators: ``a + b``, ``a == b``, ``a %in% b``, ``a <- b`` spaced; ``a/b``,
  ``a^b``, ``a:b``, ``a$b``, ``pkg::f``, ``a%%b`` not; unary ``-x``, ``!x``,
  ``~x``
* numbers: 15 significant digits, fixed or scientific notation whichever is
  narrower (``1e+05``, ``123456``, ``0.001``, ``1e-04``), integers with ``L``
* strings in double quotes with R's escapes; names in backticks when not
  syntactic
* ``{`` on lines of their own, indented by 4 spaces (2 beyond the 4th level)
* a line longer than the cut-off breaks after the comma of an argument, the
  rest indented (``", \\n    "``), as R does (it counts bytes)
"""
from __future__ import annotations

import math
import re

from .ast import MISSING, Call, Const, Func, Sym

RESERVED = {"if", "else", "repeat", "while", "function", "for", "next", "break", "TRUE", "FALSE", "NULL",
            "Inf", "NaN", "NA", "NA_integer_", "NA_real_", "NA_character_", "in"}
_SYNTACTIC = re.compile(r"^((?:[^\W\d_]|\.(?![0-9]))[\w.]*|\.)$", re.UNICODE)

# binary operators written without spaces (deparse.c: PP_BINARY2, PP_DOLLAR)
NOSPACE = {"/", "^", ":", "%%", "%/%", "$", "@", "::", ":::"}
BINARY = {"+", "-", "*", "/", "^", "==", "!=", "<", ">", "<=", ">=", "&", "|", "&&", "||", ":", "~",
          "<-", "<<-", "=", ":=", "$", "@", "::", ":::", "%%", "%/%", "?"}
UNARY = {"-", "+", "!", "~", "?"}


def is_syntactic(name: str) -> bool:
    return bool(_SYNTACTIC.match(name)) and name not in RESERVED


def quote_name(name: str, backtick: bool = True) -> str:
    if not backtick or is_syntactic(name):
        return name
    return "`" + name.replace("\\", "\\\\").replace("`", "\\`") + "`"


def encode_string(s: str) -> str:
    out = ['"']
    for ch in s:
        o = ord(ch)
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\a":
            out.append("\\a")
        elif ch == "\b":
            out.append("\\b")
        elif ch == "\f":
            out.append("\\f")
        elif ch == "\v":
            out.append("\\v")
        elif ch == "\0":
            out.append("\\0")
        elif o < 0x20 or o == 0x7F:
            out.append("\\%03o" % o)
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def format_real(x: float, digits: int = 15) -> str:
    """R's formatReal() for one number (scipen = 0)."""
    if math.isnan(x):
        return "NaN"
    if math.isinf(x):
        return "Inf" if x > 0 else "-Inf"
    if x == 0:
        return "0"
    neg = x < 0
    a = abs(x)
    mant, exp = ("%.*e" % (digits - 1, a)).split("e")
    kp = int(exp)
    digs = mant.replace(".", "").rstrip("0") or "0"
    nsig = len(digs)
    # fixed notation
    if kp >= 0:
        rgt = max(0, nsig - kp - 1)
        left = kp + 1
    else:
        rgt = nsig - kp - 1
        left = 1
    w_fixed = neg + left + (rgt + 1 if rgt > 0 else 0)
    w_sci = neg + (nsig + 1 if nsig > 1 else nsig) + (5 if abs(kp) >= 100 else 4)
    if w_fixed <= w_sci:
        return ("-" if neg else "") + ("%.*f" % (rgt, a))
    m = digs[0] + ("." + digs[1:] if nsig > 1 else "")
    return ("-" if neg else "") + m + "e" + ("-" if kp < 0 else "+") + ("%02d" % abs(kp))


def format_const(c: Const) -> str:
    k, v = c.kind, c.value
    if k == "null":
        return "NULL"
    if v is None:
        return {"lgl": "NA", "int": "NA_integer_", "num": "NA_real_", "str": "NA_character_"}.get(k, "NA")
    if k == "lgl":
        return "TRUE" if v else "FALSE"
    if k == "int":
        return f"{v}L"
    if k == "num":
        return format_real(float(v))
    if k == "str":
        return encode_string(v)
    if k == "cplx":
        return format_real(v.imag) + "i" if v.real == 0 else f"{format_real(v.real)}+{format_real(v.imag)}i"
    raise ValueError(k)


class _Buf:
    def __init__(self, cutoff: int, backtick: bool):
        self.lines: list[str] = []
        self.cur: list[str] = []
        self.len = 0
        self.indent = 0
        self.cutoff = cutoff
        self.backtick = backtick
        self.startline = True
        self.incurly = 0
        self.inlist = 0

    def write(self, s: str):
        if self.startline:
            self.startline = False
            tab = "".join("    " if i <= 4 else "  " for i in range(1, self.indent + 1))
            self.cur.append(tab)
            self.len += len(tab)
        self.cur.append(s)
        self.len += len(s.encode("utf-8"))

    def writeline(self):
        self.lines.append("".join(self.cur))
        self.cur = []
        self.len = 0
        self.startline = True

    def linebreak(self, state: list):
        if self.len > self.cutoff:
            if not state[0]:
                state[0] = True
                self.indent += 1
            self.writeline()

    # ---- the writer
    def dep(self, e):
        if e is MISSING:
            return
        if isinstance(e, Const):
            self.write(format_const(e))
        elif isinstance(e, Sym):
            self.write(quote_name(e.name, self.backtick))
        elif isinstance(e, Func):
            self.write("function(")
            self.args(e.params, formals=True)
            self.write(") ")
            self.dep(e.body)
        elif isinstance(e, Call):
            self.call(e)
        else:
            raise TypeError(type(e).__name__)

    def args(self, args, formals=False):
        state = [False]
        for i, a in enumerate(args):
            if a.name is not None:
                self.write(quote_name(a.name, self.backtick))
                if formals:
                    if a.value is not MISSING:
                        self.write(" = ")
                        self.dep(a.value)
                else:
                    self.write(" = ")
                    self.dep(a.value)
            else:
                self.dep(a.value)
            if i < len(args) - 1:
                self.write(", ")
                self.linebreak(state)
        if state[0]:
            self.indent -= 1

    def call(self, e: Call):
        f = e.fn
        name = f.name if isinstance(f, Sym) else None
        args = e.args
        n = len(args)
        if name == "{":
            self.incurly += 1
            self.write("{")
            self.indent += 1
            self.writeline()
            for a in args:
                self.dep(a.value)
                self.writeline()
            self.indent -= 1
            self.write("}")
            self.incurly -= 1
            return
        if name == "(" and n == 1:
            self.write("(")
            self.dep(args[0].value)
            self.write(")")
            return
        if name == "if" and n in (2, 3):
            self.write("if (")
            self.dep(args[0].value)
            self.write(") ")
            if self.incurly and not self.inlist:
                # deparse.c PP_IF in braces: a body without braces on its own line
                ahead = isinstance(args[1].value, Call) and args[1].value.fname == "{"
                if not ahead:
                    self.writeline()
                    self.indent += 1
                self.dep(args[1].value)
                if n == 3:
                    if not ahead:
                        self.writeline()
                        self.indent -= 1
                    else:
                        self.write(" ")
                    self.write("else ")
                    self.dep(args[2].value)
                elif not ahead:
                    self.indent -= 1
                return
            self.dep(args[1].value)
            if n == 3:
                self.write(" else ")
                self.dep(args[2].value)
            return
        if name == "for" and n == 3:
            self.write("for (")
            self.dep(args[0].value)
            self.write(" in ")
            self.dep(args[1].value)
            self.write(") ")
            self.dep(args[2].value)
            return
        if name == "while" and n == 2:
            self.write("while (")
            self.dep(args[0].value)
            self.write(") ")
            self.dep(args[1].value)
            return
        if name == "repeat" and n == 1:
            self.write("repeat ")
            self.dep(args[0].value)
            return
        if name in ("break", "next") and n == 0:
            self.write(name)
            return
        if name in ("[", "[[") and n >= 1 and args[0].name is None:
            self.dep(args[0].value)
            self.write(name)
            self.args(args[1:])
            self.write("]" if name == "[" else "]]")
            return
        if name is not None and all(a.name is None for a in args):
            is_pct = name.startswith("%") and name.endswith("%") and len(name) >= 2
            if n == 2 and (name in BINARY or is_pct):
                lhs, rhs = args[0].value, args[1].value
                self._operand(lhs)
                if name in ("$", "@"):
                    self.write(name)
                    if isinstance(rhs, Sym):
                        self.write(quote_name(rhs.name, self.backtick))
                    else:
                        self.dep(rhs)
                    return
                if name in NOSPACE:
                    self.write(name)
                    self._operand(rhs)
                    return
                self.write(f" {name} ")
                if name in ("<-", "<<-", "=", "?"):
                    self._operand(rhs)
                    return
                # deparse.c PP_BINARY and %op%: a line break may follow the operator
                state = [False]
                self.linebreak(state)
                self._operand(rhs)
                if state[0]:
                    self.indent -= 1
                return
            if n == 1 and name in UNARY:
                self.write(name)
                self._operand(args[0].value)
                return
        # a function call
        if isinstance(f, Func):
            self.write("(")
            self.dep(f)
            self.write(")")
        elif isinstance(f, Sym):
            self.write(quote_name(f.name, self.backtick))
        else:
            self.dep(f)
        self.write("(")
        self.args(args)
        self.write(")")

    def _operand(self, x):
        if isinstance(x, Func):
            self.write("(")
            self.dep(x)
            self.write(")")
        else:
            self.dep(x)


def deparse(e, width_cutoff: int = 60, backtick: bool = True) -> list[str]:
    """R's deparse(): the lines of the code of `e`."""
    b = _Buf(width_cutoff, backtick)
    b.dep(e)
    b.writeline()
    return b.lines


def text(e) -> str:
    """text(): paste(deparse(e, width.cutoff = 500L, backtick = TRUE), collapse = "\\n")."""
    return "\n".join(deparse(e, 500, True))
