# SPDX-License-Identifier: MIT
"""A canvas graph (R blocks) written as Python that calls zeal.tlg.api.

One statement per block, in the order of Gen 4's code (a chain of piped
blocks is one variable, reassigned at each step). Arguments become Python
values where they are constants (``c("A", "B")`` -> ``["A", "B"]``,
``list(Low = "LOW")`` -> ``{"Low": "LOW"}``), references to other blocks
become their variables, R functions used as values become ``z.fn("...")``,
and expressions (dplyr's data masking, formulas, tidyselect) stay R code in a
string, which the API evaluates. R code blocks go through ``z.R()``.

Running the script gives the same values as running the graph
(tests/test_tlg_python.py checks every template).
"""
from __future__ import annotations

import keyword
import re

from ..r import parse_one, text
from ..r.ast import MISSING, Call, Const, Sym
from ..r.graph import compile_r, graph_deps, topo_order
from ..r.values import NotConstant, RVec, evaluate
from . import lib  # noqa: F401  (registers the R functions)
from .rfun import BUILTINS, pyname

HEADER = "from zeal.tlg import api as z\n"


def py_str(s: str) -> str:
    if '"' in s and "'" not in s:
        return "'" + s.replace("\\", "\\\\").replace("\n", "\\n") + "'"
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def py_ident(name: str) -> str:
    n = re.sub(r"[^0-9A-Za-z_]", "_", name)
    if not n or n[0].isdigit():
        n = "v_" + n
    if keyword.iskeyword(n) or n in ("z",):
        n += "_"
    return n


def rvec_py(v: RVec) -> str:
    def one(x, kind):
        if x is None:
            return "None"
        if kind == "lgl":
            return "True" if x else "False"
        if kind == "int":
            return str(int(x))
        if kind == "num":
            f = float(x)
            if f != f:
                return "float('nan')"
            if f in (float("inf"), float("-inf")):
                return "float('inf')" if f > 0 else "-float('inf')"
            return repr(int(f)) + ".0" if f.is_integer() and abs(f) < 1e15 else repr(f)
        if kind == "chr":
            return py_str(str(x))
        if kind == "list":
            return rvec_py(x) if isinstance(x, RVec) else "None"
        return repr(x)

    if v.kind == "null":
        return "None"
    items = [one(x, v.kind) for x in v.values]
    if v.names and any(v.names):
        return "{" + ", ".join(f"{py_str(n or str(i + 1))}: {it}" for i, (n, it) in enumerate(zip(v.names, items))) + "}"
    if len(items) == 1 and v.kind != "list":
        return items[0]
    return "[" + ", ".join(items) + "]"


def fn_attr(name: str) -> str | None:
    """The api attribute of an R function (dots as underscores), if unambiguous."""
    base = name.split("::")[-1]
    cand = base.replace(".", "_")
    if not cand.isidentifier() or keyword.iskeyword(cand):
        return None
    from .api import r_name
    if r_name(cand) == base or r_name(cand) == name:
        return cand
    return None


class Writer:
    def __init__(self, graph: dict):
        self.graph = graph
        self.nodes = {n["id"]: n for n in graph["nodes"]}
        self.known: dict[str, str] = {}  # R variable -> Python variable

    def var(self, rname: str) -> str:
        if rname not in self.known:
            self.known[rname] = py_ident(rname)
        return self.known[rname]

    # -- arguments ---------------------------------------------------------------------
    def arg(self, e, quoted: bool) -> str:
        if e is MISSING:
            return "None"
        if quoted:
            return py_str(text(e))
        try:
            v = evaluate(e, {})
            return rvec_py(v)
        except (NotConstant, Exception):
            pass
        if isinstance(e, Sym):
            if e.name in self.known:
                return self.known[e.name]
            if e.name in BUILTINS:
                return f"z.fn({py_str(e.name)})"
            return f"z.R({py_str(e.name)})"
        if isinstance(e, Call) and e.fname in BUILTINS and e.fname not in ("~", "c", "list", "$", "[", "[[", ":"):
            return self.call(e)
        if isinstance(e, Call) and e.fname in ("list", "c") and all(a.value is not MISSING for a in e.args):
            parts = [(a.name, self.arg(a.value, False)) for a in e.args]
            if all(n for n, _ in parts):
                return "{" + ", ".join(f"{py_str(n)}: {v}" for n, v in parts) + "}"
            if not any(n for n, _ in parts) and e.fname == "list":
                return "[" + ", ".join(v for _, v in parts) + "]"
        return f"z.R({py_str(text(e))})"

    def call(self, e: Call, first=None) -> str:
        name = e.fname
        if name is None and isinstance(e.fn, Call) and e.fn.fname == "::":
            name = e.fn.args[1].value.name
        b = BUILTINS.get(name)
        attr = fn_attr(name) if b is not None else None
        if b is None or attr is None:
            src = text(e) if first is None else None
            if src is not None:
                return f"z.R({py_str(src)})"
            return f"z.R({py_str(text(e))})"
        pos_names = [p.name for p in b.params if p.kind == p.POSITIONAL_OR_KEYWORD]
        formals = [p.name for p in b.params]
        # R matches the named arguments first, then the others by position: the
        # same in Python with the positional ones written first
        positional, named = [], []
        if first is not None:
            positional.append(first)
        taken = {pyname(a.name) for a in e.args if a.name and pyname(a.name) in formals}
        free = [p for p in pos_names if p not in taken]
        pi = 1 if first is not None else 0
        dot_names = [a.name for a in e.args if a.name and pyname(a.name) not in formals]
        # names Python cannot take as keywords (repeated, not identifiers): every
        # named argument of ... goes as z.arg(), in order
        as_args = len(set(dot_names)) < len(dot_names) or any(
            not n.isidentifier() or keyword.iskeyword(n) or n in formals or n.startswith("_") for n in dot_names)
        for a in e.args:
            if a.name:
                pn = pyname(a.name)
                is_formal = pn in formals
                quoted = b.quotes(pn) if is_formal else b.quotes(b.var_pos)
                val = self.arg(a.value, quoted)
                if is_formal:
                    named.append(f"{pn}={val}")
                elif not as_args:
                    named.append(f"{a.name}={val}")
                else:
                    positional.append(f"z.arg({py_str(a.name)}, {val})")
            else:
                target = free[pi] if pi < len(free) else b.var_pos
                pi += 1
                positional.append(self.arg(a.value, b.quotes(target) if target else False))
        return f"z.{attr}({', '.join(positional + named)})"

    # -- nodes ---------------------------------------------------------------------------
    def zeal_block(self, n: dict, b, input_var, var_of) -> str:
        """One of Zeal's ADaM blocks: adam.fn(input, arg=literal, ...), as zeal.graph.to_python()."""
        from .. import rlit
        from ..graph import match_args, py_literal
        parts = [input_var] if input_var is not None else []
        try:
            m = match_args(n, b.params)
        except ValueError:
            m = {}
        for f in b.params:
            a = m.get(f)
            if a is None:
                continue
            if a.get("ref"):
                parts.append(f"{f}={var_of(a['ref'])}")
            else:
                try:
                    parts.append(f"{f}={py_literal(rlit.to_python(rlit.read(a.get('value'))))}")
                except rlit.RLiteralError:
                    parts.append(f"{f}=None  # R code: {a.get('value')}")
        self.uses_adam = True
        return f"{n['fn']}({', '.join(parts)})"

    def node_call(self, n: dict, input_var: str | None, var_of) -> str:
        from ..registry import zeal_blocks
        b = zeal_blocks().get(n.get("fn")) if n.get("type") == "call" else None
        if b is not None:
            return self.zeal_block(n, b, input_var, var_of)
        if n.get("type") != "call":
            from ..r.graph import node_expr
            inp = Sym(input_var) if input_var is not None else None
            return f"z.R({py_str(text(node_expr(n, var_of, input=inp)))})"
        fn = parse_one(n["fn"])
        args = []
        from ..r.ast import Arg
        for a in n.get("args", []):
            if a.get("ref") is not None:
                args.append(Arg(a.get("name") or None, Sym(var_of(a["ref"]))))
            else:
                args.append(Arg(a.get("name") or None, MISSING if a.get("value") == "" else parse_one(a["value"])))
        e = Call(fn, args)
        if n.get("op") == "+" and input_var is not None:
            return f"{input_var} + {self.call(e)}"
        return self.call(e, first=input_var)

    def write(self, title: str = "", datasets_note: str = "") -> str:
        comp = compile_r(self.graph)
        order = comp["order"]
        var_r = comp["vars"]
        lines = ["# Zeal: " + (title or self.graph.get("title") or "a canvas"),
                 "# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.",
                 HEADER.rstrip(), ""]
        dsets = [n["dataset"] for n in self.graph["nodes"] if n["type"] == "dataset"]
        dsets = list(dict.fromkeys(dsets))
        if dsets:
            names = ", ".join(py_ident(d) for d in dsets)
            args = ", ".join(py_str(d) for d in dsets)
            lines.append(f"{names}{',' if len(dsets) == 1 else ''} = z.datasets({args})" if len(dsets) > 1
                         else f"{names} = z.datasets({args})")
            lines.append("")
            for d in dsets:
                self.known[d] = py_ident(d)
        # R variables defined anywhere (named blocks, code) are Python variables
        for n in self.graph["nodes"]:
            if n.get("name"):
                self.var(n["name"])
        for c in comp["chains"]:
            if c["var"]:
                self.var(c["var"])
        code_defs = {}
        for n in self.graph["nodes"]:
            if n["type"] == "code":
                from ..r.graph import node_defines
                for d in node_defines(n):
                    code_defs[d] = self.var(d)

        def var_of(i):
            return self.var(var_r[i]) if var_r.get(i) else self.var(f".{i}")

        for ch in comp["chains"]:
            members = ch["members"]
            first = self.nodes[members[0]]
            if first["type"] == "dataset":
                continue
            notes = [self.nodes[m].get("note") for m in members if self.nodes[m].get("note")]
            for t in notes:
                lines.append("# " + t.replace("\n", " "))
            if first["type"] == "code":
                lines.append(f"z.R({py_str(first['code'])})")
                lines.append("")
                continue
            target = self.var(ch["var"])
            cur = None
            for m in members:
                n = self.nodes[m]
                if n.get("off"):
                    continue
                inp = None
                if n.get("input") is not None:
                    inp = cur if cur is not None else var_of(n["input"])
                lines.append(f"{target} = {self.node_call(n, inp, var_of)}")
                cur = target
            lines.append("")
        res = self.graph.get("result")
        if res and var_r.get(res):
            lines.append(f"print(z.text({self.var(var_r[res])}))")
        if getattr(self, "uses_adam", False):
            lines.insert(lines.index(HEADER.rstrip()), "from zeal import adam")
        return "\n".join(lines).rstrip() + "\n"


def to_python(graph: dict, title: str = "") -> str:
    return Writer(graph).write(title)


__all__ = ["to_python", "Writer", "graph_deps", "topo_order", "Const"]
