# SPDX-License-Identifier: MIT
"""R's parser, for the language the templates and the canvas use.

``parse(text)`` returns the statements (language objects, zeal/r/ast.py) with
their lines, and the comments (what statement_notes() reads from R's
parse data). The grammar and operator precedence are R's (gram.y): `?`, `=`,
`<-`, `->`, `~`, `|| |`, `&& &`, `!`, comparisons, `+ -`, `* /`, `%op%` and
`|>`, `:`, unary `+ -`, `^`, `$ @`, `:: :::`, then calls and indexing. As R's
parser does, ``x |> f(y)`` becomes ``f(x, y)``, ``\\(x)`` becomes
``function(x)`` and ``a -> b`` becomes ``b <- a``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .ast import MISSING, Arg, Call, Const, Func, Sym

KEYWORDS = {"if", "else", "for", "while", "repeat", "function", "break", "next", "in"}
CONSTANTS = {
    "TRUE": Const(True, "lgl"), "FALSE": Const(False, "lgl"), "NULL": Const(None, "null"),
    "NA": Const(None, "lgl"), "NA_integer_": Const(None, "int"), "NA_real_": Const(None, "num"),
    "NA_character_": Const(None, "str"), "Inf": Const(float("inf"), "num"), "NaN": Const(float("nan"), "num"),
}


class ParseError(ValueError):
    def __init__(self, msg, line=None, col=None):
        super().__init__(f"{msg}" + (f" (line {line}, column {col})" if line else ""))
        self.line, self.col = line, col


@dataclass
class Tok:
    kind: str  # num int str sym op kw nl eof const cplx
    value: object
    line: int
    col: int
    end_line: int = 0
    text: str = ""


_NUM = re.compile(r"0[xX][0-9a-fA-F]+[Li]?|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?[Li]?")
_IDENT = re.compile(r"(?:[^\W\d_]|\.(?![0-9]))[\w.]*", re.UNICODE)
_OPS = ["<<-", "->>", ":::", "|>", ":=", "<-", "->", "<=", ">=", "==", "!=", "&&", "||", "::", "[[",
        "+", "-", "*", "/", "^", "<", ">", "!", "&", "|", "~", "?", ":", "=", "$", "@",
        "(", ")", "[", "]", "{", "}", ",", ";", "\\"]
_ESC = {"n": "\n", "t": "\t", "r": "\r", "0": "\0", "a": "\a", "b": "\b", "f": "\f", "v": "\v",
        "\\": "\\", '"': '"', "'": "'", "`": "`", " ": " ", "\n": "\n"}


def _unescape(body: str, line: int) -> str:
    out = []
    i = 0
    while i < len(body):
        c = body[i]
        if c != "\\":
            out.append(c)
            i += 1
            continue
        i += 1
        if i >= len(body):
            raise ParseError("unfinished escape", line)
        e = body[i]
        if e in _ESC:
            out.append(_ESC[e])
            i += 1
        elif e == "x":
            m = re.match(r"[0-9a-fA-F]{1,2}", body[i + 1:])
            out.append(chr(int(m.group(0), 16)))
            i += 1 + len(m.group(0))
        elif e in "uU":
            if body[i + 1:i + 2] == "{":
                j = body.index("}", i)
                out.append(chr(int(body[i + 2:j], 16)))
                i = j + 1
            else:
                m = re.match(r"[0-9a-fA-F]{1,%d}" % (4 if e == "u" else 8), body[i + 1:])
                out.append(chr(int(m.group(0), 16)))
                i += 1 + len(m.group(0))
        elif e in "01234567":
            m = re.match(r"[0-7]{1,3}", body[i:])
            out.append(chr(int(m.group(0), 8)))
            i += len(m.group(0))
        else:
            raise ParseError(f"'\\{e}' is an unrecognized escape", line)
    return "".join(out)


def lex(src: str):
    toks: list[Tok] = []
    comments: list[tuple[int, str]] = []
    i, line, col0 = 0, 1, 0
    n = len(src)
    while i < n:
        c = src[i]
        col = i - col0 + 1
        if c == "\n":
            toks.append(Tok("nl", "\n", line, col))
            line += 1
            col0 = i + 1
            i += 1
            continue
        if c in " \t\r\f":
            i += 1
            continue
        if c == "#":
            j = src.find("\n", i)
            j = n if j < 0 else j
            comments.append((line, src[i:j]))
            i = j
            continue
        # raw strings r"(...)"
        m = re.match(r'[rR](["\'])(-*)([(\[{])', src[i:])
        if m:
            q, dashes, open_ = m.groups()
            close = {"(": ")", "[": "]", "{": "}"}[open_] + dashes + q
            start = i + m.end()
            j = src.find(close, start)
            if j < 0:
                raise ParseError("unfinished raw string", line, col)
            s = src[start:j]
            toks.append(Tok("str", s, line, col, text=src[i:j + len(close)]))
            line += s.count("\n")
            if "\n" in s:
                col0 = start + s.rfind("\n") + 1
            i = j + len(close)
            continue
        if c in "\"'":
            j = i + 1
            while j < n and src[j] != c:
                j += 2 if src[j] == "\\" else 1
            if j >= n:
                raise ParseError("unexpected end of input: unfinished string", line, col)
            raw = src[i + 1:j]
            toks.append(Tok("str", _unescape(raw, line), line, col, text=src[i:j + 1]))
            if "\n" in raw:
                line += raw.count("\n")
                col0 = i + 1 + raw.rfind("\n") + 1
            i = j + 1
            continue
        if c == "`":
            j = i + 1
            while j < n and src[j] != "`":
                j += 2 if src[j] == "\\" else 1
            if j >= n:
                raise ParseError("unfinished backtick name", line, col)
            toks.append(Tok("sym", _unescape(src[i + 1:j], line), line, col, text=src[i:j + 1]))
            i = j + 1
            continue
        if c.isdigit() or (c == "." and i + 1 < n and src[i + 1].isdigit()):
            m = _NUM.match(src, i)
            t = m.group(0)
            i = m.end()
            if t.endswith("i"):
                toks.append(Tok("cplx", complex(0, float(t[:-1])), line, col, text=t))
                continue
            is_int = t.endswith("L")
            body = t[:-1] if is_int else t
            v = float(int(body, 16)) if body.lower().startswith("0x") else float(body)
            if is_int and v.is_integer():
                toks.append(Tok("int", int(v), line, col, text=t))
            else:
                toks.append(Tok("num", v, line, col, text=t))
            continue
        if c == "%":
            j = src.find("%", i + 1)
            if j < 0 or "\n" in src[i:j]:
                raise ParseError("unexpected input: unfinished %operator%", line, col)
            toks.append(Tok("op", src[i:j + 1], line, col))
            i = j + 1
            continue
        m = _IDENT.match(src, i)
        if m:
            w = m.group(0)
            i = m.end()
            if w in KEYWORDS:
                toks.append(Tok("kw", w, line, col))
            elif w in CONSTANTS:
                toks.append(Tok("const", w, line, col))
            else:
                toks.append(Tok("sym", w, line, col, text=w))
            continue
        for op in _OPS:
            if src.startswith(op, i):
                toks.append(Tok("op", op, line, col))
                i += len(op)
                break
        else:
            raise ParseError(f"unexpected input {c!r}", line, col)
    toks.append(Tok("eof", None, line, i - col0 + 1))
    return toks, comments


# binding powers (R's gram.y, low to high)
BIN = {
    "?": (1, "left"), ":=": (4, "right"), "<-": (4, "right"), "<<-": (4, "right"), "=": (5, "right"),
    "->": (6, "left"), "->>": (6, "left"), "~": (7, "left"), "||": (8, "left"), "|": (8, "left"),
    "&&": (9, "left"), "&": (9, "left"),
    "==": (11, "non"), "!=": (11, "non"), "<": (11, "non"), ">": (11, "non"), "<=": (11, "non"), ">=": (11, "non"),
    "+": (12, "left"), "-": (12, "left"), "*": (13, "left"), "/": (13, "left"), "|>": (14, "left"),
    ":": (15, "left"), "^": (17, "right"), "$": (18, "left"), "@": (18, "left"),
    "::": (19, "left"), ":::": (19, "left"),
}
POSTFIX_BP = 20
UNARY_BP = {"-": 16, "+": 16, "!": 10, "~": 7, "?": 1}


@dataclass
class Statement:
    expr: object
    line1: int
    line2: int


@dataclass
class Parsed:
    statements: list = field(default_factory=list)
    comments: list = field(default_factory=list)

    @property
    def exprs(self):
        return [s.expr for s in self.statements]


class _Parser:
    def __init__(self, toks):
        self.t = toks
        self.i = 0
        self.depth = []  # stack of "(" / "[" / "{": newlines are ignored inside ( and [

    def _in_parens(self):
        return bool(self.depth) and self.depth[-1][0] in "(["

    def peek(self, skip_nl=None):
        j = self.i
        skip = self._in_parens() if skip_nl is None else skip_nl
        while skip and self.t[j].kind == "nl":
            j += 1
        return self.t[j]

    def next(self, skip_nl=None):
        skip = self._in_parens() if skip_nl is None else skip_nl
        while skip and self.t[self.i].kind == "nl":
            self.i += 1
        tok = self.t[self.i]
        self.i += 1
        return tok

    def skip_nl(self):
        while self.t[self.i].kind in ("nl",):
            self.i += 1

    def expect(self, kind, value=None, skip_nl=True):
        tok = self.next(skip_nl)
        if tok.kind != kind or (value is not None and tok.value != value):
            raise ParseError(f"unexpected {tok.value!r}, expected {value or kind}", tok.line, tok.col)
        return tok

    # ---- statements
    def program(self):
        out = []
        while True:
            while self.t[self.i].kind == "nl" or (self.t[self.i].kind == "op" and self.t[self.i].value == ";"):
                self.i += 1
            if self.t[self.i].kind == "eof":
                return out
            first = self.t[self.i]
            e = self.expr(0)
            last = self.t[self.i - 1]
            out.append(Statement(e, first.line, last.end_line or last.line))
            nxt = self.t[self.i]
            if nxt.kind not in ("nl", "eof") and not (nxt.kind == "op" and nxt.value == ";"):
                raise ParseError(f"unexpected {nxt.value!r}", nxt.line, nxt.col)

    # ---- expressions
    def expr(self, rbp):
        tok = self.next()
        left = self.nud(tok)
        while True:
            t = self.peek()
            if t.kind == "op" and t.value in ("(", "[", "[["):
                if POSTFIX_BP <= rbp:
                    break
                self.next()
                left = self.postfix(left, t)
                continue
            if t.kind == "op" and t.value == "=" and self.depth and self.depth[-1] in ("(a", "[a"):
                break  # in a call's arguments `=` names an argument
            if t.kind == "op" and t.value in ("$", "@", "::", ":::"):
                # gram.y: `expr $ SYMBOL`, `SYMBOL :: SYMBOL`: the right side is a name
                # (or a string), and what follows (a call, an index) applies to the whole
                bp = BIN[t.value][0]
                if bp <= rbp:
                    break
                self.next()
                r = self.next(False)
                if r.kind == "sym":
                    rhs = Sym(r.value)
                elif r.kind == "str":
                    rhs = Const(r.value, "str") if t.value in ("$", "@") else Sym(r.value)
                elif r.kind == "op" and r.value == "(" and t.value in ("$", "@"):
                    self.depth.append("(")
                    inner = self.expr(0)
                    self.expect("op", ")")
                    self.depth.pop()
                    rhs = Call(Sym("("), [Arg(None, inner)])
                else:
                    raise ParseError(f"unexpected {r.value!r} after {t.value}", r.line, r.col)
                left = Call(Sym(t.value), [Arg(None, left), Arg(None, rhs)])
                continue
            if t.kind == "op" and (t.value in BIN or (t.value.startswith("%") and len(t.value) > 1)):
                bp, assoc = BIN.get(t.value, (14, "left"))  # %op%: with |> (gram.y SPECIAL)
                if bp <= rbp:
                    break
                self.next()
                # a newline may follow a binary operator
                self.skip_nl()
                rhs = self.expr(bp - 1 if assoc == "right" else bp)
                left = self.binary(t, left, rhs)
                continue
            break
        return left

    def binary(self, t, left, rhs):
        op = t.value
        if op in ("->", "->>"):
            return Call(Sym("<-" if op == "->" else "<<-"), [Arg(None, rhs), Arg(None, left)])
        if op == "|>":
            if not isinstance(rhs, Call):
                raise ParseError("The pipe operator requires a function call as RHS", t.line, t.col)
            return Call(rhs.fn, [Arg(None, left)] + rhs.args)
        if op in ("$", "@") and isinstance(rhs, Const) and rhs.kind == "str":
            rhs = rhs  # x$"a" stays a string, as in R
        return Call(Sym(op), [Arg(None, left), Arg(None, rhs)])

    def nud(self, tok):
        k, v = tok.kind, tok.value
        if k == "num":
            return Const(v, "num")
        if k == "int":
            return Const(v, "int")
        if k == "cplx":
            return Const(v, "cplx")
        if k == "str":
            return Const(v, "str")
        if k == "const":
            c = CONSTANTS[v]
            return Const(c.value, c.kind)
        if k == "sym":
            return Sym(v)
        if k == "kw":
            return self.keyword(tok)
        if k == "op":
            if v == "(":
                self.depth.append("(")
                e = self.expr(0)
                self.expect("op", ")")
                self.depth.pop()
                return Call(Sym("("), [Arg(None, e)])
            if v == "{":
                return self.block()
            if v in UNARY_BP:
                self.skip_nl()
                operand = self.expr(UNARY_BP[v])
                return Call(Sym(v), [Arg(None, operand)])
            if v == "\\":
                return self.function(tok)
        raise ParseError(f"unexpected {v!r}", tok.line, tok.col)

    def block(self):
        self.depth.append("{")
        stmts = []
        while True:
            while self.t[self.i].kind == "nl" or (self.t[self.i].kind == "op" and self.t[self.i].value == ";"):
                self.i += 1
            if self.t[self.i].kind == "op" and self.t[self.i].value == "}":
                self.i += 1
                break
            if self.t[self.i].kind == "eof":
                raise ParseError("unexpected end of input: missing }", self.t[self.i].line)
            stmts.append(self.expr(0))
        self.depth.pop()
        return Call(Sym("{"), [Arg(None, s) for s in stmts])

    def keyword(self, tok):
        v = tok.value
        if v == "function":
            return self.function(tok)
        if v == "if":
            self.expect("op", "(")
            self.depth.append("(")
            cond = self.expr(0)
            self.expect("op", ")")
            self.depth.pop()
            self.skip_nl()
            body = self.expr(2)
            # `else` on the next line: only inside braces or parentheses, as in R
            j = self.i
            if self.depth:
                while self.t[j].kind == "nl":
                    j += 1
            if self.t[j].kind == "kw" and self.t[j].value == "else":
                self.i = j + 1
                self.skip_nl()
                alt = self.expr(2)
                return Call(Sym("if"), [Arg(None, cond), Arg(None, body), Arg(None, alt)])
            return Call(Sym("if"), [Arg(None, cond), Arg(None, body)])
        if v == "for":
            self.expect("op", "(")
            self.depth.append("(")
            var = self.expect("sym")
            self.expect("kw", "in")
            seq = self.expr(0)
            self.expect("op", ")")
            self.depth.pop()
            self.skip_nl()
            body = self.expr(2)
            return Call(Sym("for"), [Arg(None, Sym(var.value)), Arg(None, seq), Arg(None, body)])
        if v == "while":
            self.expect("op", "(")
            self.depth.append("(")
            cond = self.expr(0)
            self.expect("op", ")")
            self.depth.pop()
            self.skip_nl()
            return Call(Sym("while"), [Arg(None, cond), Arg(None, self.expr(2))])
        if v == "repeat":
            self.skip_nl()
            return Call(Sym("repeat"), [Arg(None, self.expr(2))])
        if v in ("break", "next"):
            return Call(Sym(v), [])
        raise ParseError(f"unexpected {v!r}", tok.line, tok.col)

    def function(self, tok):
        self.expect("op", "(")
        self.depth.append("(")
        params = []
        if not (self.peek().kind == "op" and self.peek().value == ")"):
            while True:
                name = self.next()
                if name.kind != "sym":
                    raise ParseError("a parameter must be a name", name.line, name.col)
                if self.peek().kind == "op" and self.peek().value == "=":
                    self.next()
                    params.append(Arg(name.value, self.expr(5)))
                else:
                    params.append(Arg(name.value, MISSING))
                t = self.next()
                if t.kind == "op" and t.value == ",":
                    continue
                if t.kind == "op" and t.value == ")":
                    break
                raise ParseError(f"unexpected {t.value!r} in the parameters", t.line, t.col)
        else:
            self.next()
        self.depth.pop()
        self.skip_nl()
        body = self.expr(2)
        return Func(params, body)

    def args(self, close):
        """Arguments up to `close` (")" or "]" / "]]"); empty ones are MISSING."""
        out = []
        t = self.peek()
        if t.kind == "op" and t.value == close[0] and close != "]]":
            self.next()
            return out
        if close == "]]" and t.kind == "op" and t.value == "]":
            self.next()
            self.expect("op", "]")
            return out
        while True:
            t = self.peek()
            name = None
            if t.kind in ("sym", "str") or (t.kind == "const" and t.value == "NULL"):
                # name = value ?
                j = self.i
                while self.t[j].kind == "nl":
                    j += 1
                k = j + 1
                while self.t[k].kind == "nl":
                    k += 1
                if self.t[k].kind == "op" and self.t[k].value == "=":
                    name = t.value if t.kind != "const" else "NULL"
                    self.i = k + 1
            t = self.peek()
            if t.kind == "op" and t.value in (",", close[0]):
                val = MISSING
            else:
                val = self.expr(0)
            out.append(Arg(name, val))
            t = self.next()
            if t.kind == "op" and t.value == ",":
                continue
            if t.kind == "op" and t.value == close[0]:
                if close == "]]":
                    self.expect("op", "]")
                return out
            raise ParseError(f"unexpected {t.value!r}, expected ',' or '{close}'", t.line, t.col)

    def postfix(self, left, tok):
        v = tok.value
        self.depth.append("(a" if v == "(" else "[a")
        if v == "(":
            a = self.args(")")
            self.depth.pop()
            return Call(left, a)
        a = self.args("]" if v == "[" else "]]")
        self.depth.pop()
        return Call(Sym(v), [Arg(None, left)] + a)


def parse(src: str) -> Parsed:
    toks, comments = lex(src)
    # the end line of multi-line string tokens
    for t in toks:
        t.end_line = t.line + (t.text.count("\n") if t.kind == "str" else 0)
    p = _Parser(toks)
    return Parsed(p.program(), comments)


def parse_one(src: str):
    """One expression (a graph's argument or code): ParseError if not exactly one."""
    ps = parse(src).statements
    if len(ps) != 1:
        raise ParseError(f"{len(ps)} expressions where one was expected")
    return ps[0].expr
