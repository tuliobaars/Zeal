# SPDX-License-Identifier: MIT
"""Shared by the code writers (R v2.0 / {cards}, SAS): arguments matched to
a function's formals, constant values, a canvas's compile."""
from __future__ import annotations

import re

from ..r import parse_one, text
from ..r.ast import MISSING, Arg, Call, Const, Sym
from ..r.parse import ParseError
from ..tlg import library


def registry():
    return library.registry_by_fn()


def fn_base(fn: str | None) -> str:
    return re.sub(r"^.*::", "", fn or "")


def match_args(n: dict, reg: dict | None = None) -> dict:
    """sas_args(): the arguments of a call node matched to its formals:
    {named: {formal: {ref|code}}, dots: [{ref|code, name}]}."""
    reg = reg if reg is not None else registry()
    spec = reg.get(n.get("fn")) or {}
    formals = list(spec.get("formals") or [])
    if isinstance(spec.get("formals"), str):
        formals = [spec["formals"]]
    if n.get("input") is not None and spec.get("op") != "+" and formals and formals[0] != "...":
        formals = formals[1:]
    named: dict = {}
    dots: list = []
    pos = [f for f in formals if f != "..."]
    used: list = []
    stop_at = formals.index("...") if "..." in formals else None
    for a in n.get("args") or []:
        val = {"ref": a["ref"]} if a.get("ref") is not None else {"code": a.get("value")}
        nm = a.get("name") or ""
        if nm and nm != "..." and (nm in formals or "..." not in formals):
            named[nm] = val
            used.append(nm)
        elif not nm:
            free = [f for f in pos if f not in used]
            free = [f for f in free if stop_at is None or formals.index(f) < stop_at]
            if free:
                named[free[0]] = val
                used.append(free[0])
            else:
                dots.append(dict(val, name=""))
        else:
            dots.append(dict(val, name=nm))
    return {"named": named, "dots": dots}


def arg_expr(a):
    """sas_arg_expr(): the expression of an argument's code (None if absent / not R)."""
    if a is None or a.get("code") is None:
        return None
    try:
        return parse_one(a["code"])
    except ParseError:
        return None


def is_str(e) -> bool:
    return isinstance(e, Const) and e.kind == "str"


def is_num(e) -> bool:
    return isinstance(e, Const) and e.kind in ("num", "int")


def r_call(fn: str, *args, **kwargs) -> Call:
    """ard_call(): fn(...) leaving out None arguments; values given as Python
    strings / bools / numbers become R constants."""
    out = []
    for a in args:
        if a is not None:
            out.append(Arg(None, as_expr(a)))
    for k, v in kwargs.items():
        if v is not None:
            out.append(Arg(k, as_expr(v)))
    return Call(parse_one(fn), out)


def r_call_items(fn: str, items) -> Call:
    """A call from (name, value) pairs in order (None values left out)."""
    return Call(parse_one(fn), [Arg(n, as_expr(v)) for n, v in items if v is not None])


def as_expr(v):
    if isinstance(v, (Call, Sym, Const)) or v is MISSING:
        return v
    if isinstance(v, bool):
        return Const(v, "lgl")
    if isinstance(v, int):
        return Const(v, "int")
    if isinstance(v, float):
        return Const(v, "num")
    if isinstance(v, str):
        return Const(v, "str")
    if v is None:
        return Const(None, "lgl")
    return v


def cols_expr(x: list[str]):
    """ard_cols(): c(A, B) or A."""
    x = list(dict.fromkeys(str(v) for v in x))
    if len(x) == 1:
        return Sym(x[0])
    return Call(Sym("c"), [Arg(None, Sym(v)) for v in x])


def strings_expr(x: list[str]):
    """ard_strings(): "A" or c("A", "B")."""
    x = [str(v) for v in x]
    if len(x) == 1:
        return Const(x[0], "str")
    return Call(Sym("c"), [Arg(None, Const(v, "str")) for v in x])


def pipe(x, f):
    return Call(Sym("%>%"), [Arg(None, x), Arg(None, f)])


def fun_names(e) -> list[str]:
    """ard_fun_names(): the functions an expression calls ("pkg::f" as is)."""
    out: list[str] = []

    def walk(x):
        if not isinstance(x, Call):
            return
        f = x.fn
        if isinstance(f, Sym):
            out.append(f.name)
        elif isinstance(f, Call) and f.fname in ("::", ":::"):
            out.append(text(f))
        else:
            walk(f)
        for a in x.args:
            if a.value is not MISSING:
                walk(a.value)

    walk(e)
    return list(dict.fromkeys(out))
