# SPDX-License-Identifier: MIT
"""R values, and the evaluation of constant R code.

The code translators (R v2.0 / {cards}, SAS) read the constants of a canvas:
column names, labels, grade groups, cut points (``c("A", "B")``,
``list(Low = "LOW")``, ``c(-Inf, 18, 65, Inf)``). Gen 4 evaluated them in
an environment of a few pure base functions (``ard_safe_env()``); this is the
same set, on R's vectors:

    RVec(kind, values, names)   kind: chr num int lgl list null

Anything else (a column, a function call outside the set, a formula) is not
a constant: ``evaluate()`` raises ``NotConstant``. Nothing is executed.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .ast import MISSING, Call, Const, Func, Sym
from .deparse import format_real


class NotConstant(ValueError):
    pass


@dataclass
class RVec:
    kind: str
    values: list = field(default_factory=list)
    names: list | None = None

    def __len__(self):
        return len(self.values)

    @property
    def is_character(self):
        return self.kind == "chr"

    @property
    def is_list(self):
        return self.kind == "list"

    @property
    def is_numeric(self):
        return self.kind in ("num", "int")

    def as_dict(self):
        return {n: v for n, v in zip(self.names or [], self.values)}

    def strings(self):
        return [as_character_one(v, self.kind) for v in self.values]


NULL = RVec("null", [], None)
_ORDER = {"null": 0, "lgl": 1, "int": 2, "num": 3, "chr": 4, "list": 5}


def as_character_one(v, kind):
    if v is None:
        return None
    if kind == "lgl":
        return "TRUE" if v else "FALSE"
    if kind == "int":
        return str(int(v))
    if kind == "num":
        return format_real(float(v), 15)
    if isinstance(v, RVec):
        return None
    return str(v)


def _coerce(values, frm, to):
    if frm == to or to == "list":
        return list(values)
    out = []
    for v in values:
        if v is None:
            out.append(None)
        elif to == "chr":
            out.append(as_character_one(v, frm))
        elif to == "num":
            out.append(float(v))
        elif to == "int":
            out.append(int(v))
        else:
            out.append(v)
    return out


def vec(kind, values, names=None):
    return RVec(kind, list(values), list(names) if names is not None else None)


def chr_(values, names=None):
    return vec("chr", values, names)


def from_const(c: Const) -> RVec:
    if c.kind == "null":
        return NULL
    if c.kind == "str":
        return RVec("chr", [c.value])
    if c.kind == "lgl":
        return RVec("lgl", [c.value])
    if c.kind == "int":
        return RVec("int", [c.value])
    if c.kind == "num":
        return RVec("num", [c.value])
    raise NotConstant("complex")


def c_(args: list[tuple[str | None, RVec]]) -> RVec:
    items = [(n, v) for n, v in args if v.kind != "null"]
    if not items:
        return NULL
    kind = max((v.kind for _, v in items), key=lambda k: _ORDER[k])
    values, names, any_name = [], [], False
    for n, v in items:
        vals = list(v.values) if v.kind != "list" or kind == "list" else list(v.values)
        if kind == "list" and v.kind != "list":
            vals = [RVec(v.kind, [x]) for x in v.values]
        else:
            vals = _coerce(vals, v.kind, kind)
        values += vals
        if n:
            any_name = True
            # R: c(a = 1) -> "a"; c(a = c(1, 2)) -> "a1", "a2"; c(a = c(x = 1)) -> "a.x"
            for i in range(len(v)):
                inner = v.names[i] if v.names and v.names[i] else ""
                if inner:
                    names.append(f"{n}.{inner}")
                else:
                    names.append(n if len(v) == 1 else f"{n}{i + 1}")
        elif v.names:
            any_name = True
            names += [x or "" for x in v.names]
        else:
            names += [""] * len(v)
    return RVec(kind, values, names if any_name else None)


def list_(args) -> RVec:
    values = [v for _, v in args]
    names = [n or "" for n, _ in args]
    return RVec("list", values, names if any(names) else None)


def _recycle(a: RVec, b: RVec):
    n = max(len(a), len(b)) if len(a) and len(b) else 0
    return [(a.values[i % len(a)], b.values[i % len(b)]) for i in range(n)]


def _arith(op, a: RVec, b: RVec) -> RVec:
    if not (a.is_numeric or a.kind == "lgl") or not (b.is_numeric or b.kind == "lgl"):
        raise NotConstant("non-numeric argument to binary operator")
    kind = "int" if a.kind in ("int", "lgl") and b.kind in ("int", "lgl") and op in "+-*" else "num"
    out = []
    for x, y in _recycle(a, b):
        if x is None or y is None:
            out.append(None)
            continue
        x, y = float(x), float(y)
        r = {"+": x + y, "-": x - y, "*": x * y}.get(op)
        if op == "/":
            r = x / y if y != 0 else (math.copysign(math.inf, x) if x != 0 else math.nan)
        out.append(int(r) if kind == "int" else r)
    return RVec(kind, out, a.names if len(a) >= len(b) else b.names)


def _cmp(op, a: RVec, b: RVec) -> RVec:
    kind = max(a.kind, b.kind, key=lambda k: _ORDER[k])
    av, bv = _coerce(a.values, a.kind, kind), _coerce(b.values, b.kind, kind)
    A, B = RVec(kind, av), RVec(kind, bv)
    out = []
    for x, y in _recycle(A, B):
        out.append(None if x is None or y is None else (x == y if op == "==" else x != y))
    return RVec("lgl", out)


def _index(x: RVec, i: RVec, double=False) -> RVec:
    if i.kind == "chr":
        names = x.names or []
        pos = [names.index(s) if s in names else None for s in i.values]
    elif i.kind == "lgl":
        pos = [k for k, keep in enumerate(i.values) if keep]
    else:
        idx = [int(v) for v in i.values]
        if idx and all(v < 0 for v in idx):
            drop = {-v - 1 for v in idx}
            pos = [k for k in range(len(x)) if k not in drop]
        else:
            pos = [v - 1 for v in idx if v != 0]
    if double:
        if len(pos) != 1 or pos[0] is None or pos[0] >= len(x):
            raise NotConstant("subscript out of bounds")
        v = x.values[pos[0]]
        return v if isinstance(v, RVec) else RVec(x.kind, [v])
    vals = [x.values[p] if p is not None and p < len(x) else None for p in pos]
    names = [x.names[p] if p is not None and x.names and p < len(x) else "" for p in pos] if x.names else None
    return RVec(x.kind, vals, names)


def _uniq(vals):
    out = []
    for v in vals:
        if v not in out:
            out.append(v)
    return out


def sprintf_(fmt: str, args: list) -> str:
    import re as _re
    out, k = [], 0
    for m in _re.finditer(r"%%|%([-+ 0#]*)(\d*)(?:\.(\d+))?([sdifeEgG])|[^%]+", fmt):
        t = m.group(0)
        if t == "%%":
            out.append("%")
        elif t.startswith("%"):
            a = args[k]
            k += 1
            flags, width, prec, conv = m.group(1), m.group(2), m.group(3), m.group(4)
            spec = "%" + flags + width + ("." + prec if prec else "") + ("d" if conv == "i" else conv)
            if conv == "s":
                out.append(spec % (a if isinstance(a, str) else as_character_one(a, "num" if isinstance(a, float) else "int")))
            else:
                out.append(spec % a)
        else:
            out.append(t)
    return "".join(out)


SAFE_FUNCTIONS = {"c", "list", "[", "[[", "names", "rev", "unique", "setdiff", "union", "intersect", "paste", "paste0",
                  ":", "-", "+", "*", "/", "(", "seq_len", "seq_along", "as.character", "as.numeric", "toupper",
                  "tolower", "sort", "length", "%in%", "!", "==", "!=", "nchar", "sprintf", "I", "setNames"}


def evaluate(e, consts: dict | None = None) -> RVec:
    """The value of constant R code: ard_eval_expr() in Gen 4."""
    consts = consts or {}
    if isinstance(e, Const):
        return from_const(e)
    if isinstance(e, Sym):
        n = e.name
        if n in consts:
            return consts[n]
        if n in ("T", "TRUE"):
            return RVec("lgl", [True])
        if n in ("F", "FALSE"):
            return RVec("lgl", [False])
        if n == "Inf":
            return RVec("num", [math.inf])
        raise NotConstant(f"object '{n}' not found")
    if isinstance(e, Func) or not isinstance(e, Call):
        raise NotConstant("not a constant")
    f = e.fname
    if f not in SAFE_FUNCTIONS:
        raise NotConstant(f"could not find function {f}")
    args = [(a.name, evaluate(a.value, consts)) for a in e.args if a.value is not MISSING]
    pos = [v for n, v in args if not n]
    named = {n: v for n, v in args if n}
    if f == "c":
        return c_(args)
    if f == "list":
        return list_(args)
    if f in ("(", "I"):
        return pos[0]
    if f == "[":
        return _index(pos[0], pos[1])
    if f == "[[":
        return _index(pos[0], pos[1], double=True)
    if f == "names":
        x = pos[0]
        return RVec("chr", list(x.names)) if x.names else NULL
    if f == "setNames":
        x = pos[0]
        nm = pos[1] if len(pos) > 1 else named.get("nm")
        return RVec(x.kind, list(x.values), nm.strings() if nm is not None and nm.kind != "null" else None)
    if f == "rev":
        x = pos[0]
        return RVec(x.kind, x.values[::-1], x.names[::-1] if x.names else None)
    if f == "unique":
        x = pos[0]
        return RVec(x.kind, _uniq(x.values))
    if f in ("setdiff", "union", "intersect"):
        a, b = pos[0], pos[1]
        kind = max(a.kind, b.kind, key=lambda k: _ORDER[k])
        av, bv = _coerce(a.values, a.kind, kind), _coerce(b.values, b.kind, kind)
        r = {"setdiff": [v for v in _uniq(av) if v not in bv], "union": _uniq(av + bv),
             "intersect": [v for v in _uniq(av) if v in bv]}[f]
        return RVec(kind if r or kind != "null" else "lgl", r)
    if f in ("paste", "paste0"):
        sep = "" if f == "paste0" else (named["sep"].values[0] if "sep" in named else " ")
        parts = [v.strings() for v in pos if len(v)]
        if not parts:
            return RVec("chr", [])
        n = max(len(p) for p in parts)
        out = [sep.join("NA" if p[i % len(p)] is None else p[i % len(p)] for p in parts) for i in range(n)]
        if "collapse" in named:
            return RVec("chr", [named["collapse"].values[0].join(out)])
        return RVec("chr", out)
    if f == ":":
        a, b = int(pos[0].values[0]), int(pos[1].values[0])
        return RVec("int", list(range(a, b + 1)) if a <= b else list(range(a, b - 1, -1)))
    if f in ("+", "-", "*", "/"):
        if len(pos) == 1:
            x = pos[0]
            if f == "-":
                return RVec(x.kind if x.kind in ("int", "num") else "int", [None if v is None else -v for v in x.values], x.names)
            return x
        return _arith(f, pos[0], pos[1])
    if f == "seq_len":
        return RVec("int", list(range(1, int(pos[0].values[0]) + 1)))
    if f == "seq_along":
        return RVec("int", list(range(1, len(pos[0]) + 1)))
    if f == "as.character":
        x = pos[0]
        return RVec("chr", x.strings(), x.names if x.kind == "chr" else None)
    if f == "as.numeric":
        x = pos[0]
        return RVec("num", [None if v is None else float(v) for v in x.values])
    if f in ("toupper", "tolower"):
        x = pos[0]
        return RVec("chr", [None if v is None else (v.upper() if f == "toupper" else v.lower()) for v in x.strings()], x.names)
    if f == "sort":
        x = pos[0]
        return RVec(x.kind, sorted(v for v in x.values if v is not None))
    if f == "length":
        return RVec("int", [len(pos[0])])
    if f == "%in%":
        a, b = pos[0], pos[1]
        kind = max(a.kind, b.kind, key=lambda k: _ORDER[k])
        bv = _coerce(b.values, b.kind, kind)
        return RVec("lgl", [v in bv for v in _coerce(a.values, a.kind, kind)])
    if f == "!":
        return RVec("lgl", [None if v is None else not v for v in pos[0].values])
    if f in ("==", "!="):
        return _cmp(f, pos[0], pos[1])
    if f == "nchar":
        return RVec("int", [None if v is None else len(v) for v in pos[0].strings()])
    if f == "sprintf":
        fmtv = pos[0].values
        rest = [v.values for v in pos[1:]]
        n = max([len(fmtv)] + [len(r) for r in rest])
        return RVec("chr", [sprintf_(fmtv[i % len(fmtv)], [r[i % len(r)] for r in rest]) for i in range(n)])
    raise NotConstant(f)


def try_evaluate(e, consts=None):
    try:
        return evaluate(e, consts)
    except (NotConstant, IndexError, KeyError, TypeError, ValueError, ZeroDivisionError):
        return None


def to_expr(v: RVec):
    """An atomic length-one value as a constant expression."""
    x = v.values[0]
    return Const(x, {"chr": "str", "num": "num", "int": "int", "lgl": "lgl"}[v.kind])


def r_format(x: float, scientific: bool | None = None, digits: int = 7) -> str:
    """R's format(x) for one number (trim = TRUE): 7 significant digits; with
    scientific = FALSE never in scientific notation."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "NA"
    if isinstance(x, float) and math.isinf(x):
        return "Inf" if x > 0 else "-Inf"
    if float(x) == int(x) and abs(x) < 1e15 and scientific is False:
        return str(int(x))
    if scientific is False:
        mant, exp = ("%.*e" % (digits - 1, abs(x))).split("e")
        kp = int(exp)
        nsig = len(mant.replace(".", "").rstrip("0") or "0")
        rgt = max(0, nsig - kp - 1)
        return ("-" if x < 0 else "") + ("%.*f" % (rgt, abs(x)))
    return format_real(float(x), digits)
