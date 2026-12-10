# SPDX-License-Identifier: MIT
"""Block graph to pure-Python code compiler (ported from Zeal graph.py)."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from . import rlit
from .blocks import all_blocks
from .graph import match_args, nodes_by_id, topo_order


def py_literal(v: Any) -> str:
    """Format a Python scalar/container as canonical Python source text."""
    if v is None:
        return "None"
    if v is True:
        return "True"
    if v is False:
        return "False"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if v != v:
            return 'float("nan")'
        if v in (float("inf"), float("-inf")):
            return 'float("inf")' if v > 0 else '-float("inf")'
        return repr(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, dict):
        return "{" + ", ".join(f"{py_literal(k)}: {py_literal(x)}" for k, x in v.items()) + "}"
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(py_literal(x) for x in v) + "]"
    raise TypeError(type(v).__name__)


def needs_external(graph: dict[str, Any]) -> list[dict[str, Any]]:
    """List any nodes that are not executable by pure-Python Zeal SDTM/ADaM blocks."""
    blocks = all_blocks()
    out: list[dict[str, Any]] = []
    for n in graph.get("nodes", []):
        t = n.get("type")
        if t in ("expr", "code"):
            out.append({"id": n["id"], "what": "raw-code", "fn": None})
        elif t == "call":
            if n.get("fn") not in blocks:
                out.append({"id": n["id"], "what": "no-implementation", "fn": n.get("fn")})
            else:
                for a in n.get("args") or []:
                    if "value" in a:
                        try:
                            rlit.read(a["value"])
                        except rlit.RLiteralError:
                            out.append({"id": n["id"], "what": "invalid-argument", "fn": n.get("fn"), "arg": a.get("name")})
    return out


def starts(spec: dict[str, Any]) -> bool:
    """True if the block reads its piped input as a source dataset (it starts a lane)."""
    return any(r["arg"] == spec["formals"][0] for r in spec["zeal"]["reads"])


@dataclass
class Arg:
    """One bound argument of a compiled call: a piped input, a wired dataset, or a literal value."""

    formal: str
    kind: str  # "input" | "ref" | "value" | "unconnected" | "nonliteral"
    var: str | None = None
    value: Any = None
    raw: str | None = None  # the R literal text stored in the graph


@dataclass
class Step:
    """One statement of a compiled pipeline (language-neutral)."""

    node: str
    kind: str  # "call" | "skip" | "unimplemented" | "rawcode"
    target: str = ""
    fn: str = ""
    args: list[Arg] = field(default_factory=list)
    note: str | None = None
    source: str | None = None  # skipped block: the variable it passes through
    snapshot: str | None = None  # variable copied after this step (it is wired elsewhere)
    code: str = ""


@dataclass
class Plan:
    """Variable naming and call order shared by the Python, R and SAS code generators."""

    title: str
    namespaces: list[str]
    datasets: list[str]
    steps: list[Step]
    var_of: dict[str, str]
    named: dict[str, str]  # graph node name (dm, adsl, ...) -> variable holding its value
    result: str | None


def plan(graph: dict[str, Any]) -> Plan:
    """Resolve a Zeal version-1 block graph into ordered, named statements."""
    blocks = all_blocks()
    nodes = nodes_by_id(graph)
    order, _ = topo_order(graph)

    pipe_consumers: dict[str, list[str]] = {}
    for nid in order:
        n = nodes[nid]
        if n.get("input") in nodes:
            pipe_consumers.setdefault(n["input"], []).append(nid)
    refd = {a["ref"] for n in nodes.values() for a in n.get("args") or [] if a.get("ref")}

    def continues(nid: str) -> bool:
        """True when ``nid`` keeps building the variable of the block above it; a block that starts
        a dataset (e.g. ``adam.adsl_from_dm`` piped from ``sdtm.validate_dm``) gets its own variable."""
        src = nodes[nid].get("input")
        b = blocks.get(nodes[nid].get("fn") or "")
        if b is not None and starts(b.spec):
            return False
        return src in nodes and nodes[src].get("type") == "call" and pipe_consumers.get(src) == [nid]

    def stack_end(nid: str) -> str:
        cur = nid
        while pipe_consumers.get(cur) and len(pipe_consumers[cur]) == 1 and continues(pipe_consumers[cur][0]):
            cur = pipe_consumers[cur][0]
        return cur

    namespaces = sorted({
        n["fn"].split(".", 1)[0]
        for n in nodes.values()
        if n.get("type") == "call" and "." in (n.get("fn") or "") and n.get("fn") in blocks
    })
    if not namespaces:
        namespaces = ["sdtm", "adam"]

    used: set[str] = set(namespaces) | {
        n["dataset"] for n in nodes.values() if n.get("type") == "dataset"
    }
    var_of: dict[str, str] = {
        n["id"]: n["dataset"] for n in nodes.values() if n.get("type") == "dataset"
    }

    for nid in order:
        n = nodes[nid]
        if n.get("type") == "dataset":
            continue
        if continues(nid):
            var_of[nid] = var_of[n["input"]]
            continue
        end = nodes[stack_end(nid)]
        spec = blocks.get(end.get("fn") or "")
        base = end.get("name") or (spec.spec.get("hint") if spec else None) or f"x_{nid}"
        name, k = base, 2
        while name in used:
            name, k = f"{base}_{k}", k + 1
        used.add(name)
        var_of[nid] = name

    datasets = sorted({n["dataset"] for n in nodes.values() if n.get("type") == "dataset"})
    steps: list[Step] = []
    snap: dict[str, str] = {}
    for nid in order:
        n = nodes[nid]
        typ = n.get("type")
        if typ == "dataset":
            continue
        if typ in ("expr", "code"):
            steps.append(Step(nid, "rawcode", code=(n.get("code") or "").split("\n")[0]))
            continue
        target = var_of[nid]
        fn = n.get("fn") or ""
        b = blocks.get(fn)
        if n.get("off"):
            src = n.get("input")
            source = snap.get(src, var_of[src]) if src in var_of and var_of[src] != target else None
            steps.append(Step(nid, "skip", target=target, fn=fn, note=n.get("note"), source=source))
            continue
        if b is None:
            steps.append(Step(nid, "unimplemented", target=target, fn=fn, note=n.get("note")))
            continue

        bound: list[Arg] = []
        if n.get("input") in var_of:
            bound.append(Arg(b.params[0], "input", var=snap.get(n["input"], var_of[n["input"]])))
        try:
            matched = match_args(n, b.params)
        except ValueError:
            matched = {}
        for formal in b.params:
            a = matched.get(formal)
            if a is None:
                continue
            if a.get("ref"):
                bound.append(Arg(formal, "ref", var=snap.get(a["ref"], var_of.get(a["ref"], a["ref"]))))
            elif "ref" in a:
                bound.append(Arg(formal, "unconnected"))
            else:
                try:
                    bound.append(Arg(formal, "value", value=rlit.to_python(rlit.read(a.get("value"))), raw=a.get("value")))
                except rlit.RLiteralError:
                    bound.append(Arg(formal, "nonliteral", raw=a.get("value")))
        step = Step(nid, "call", target=target, fn=fn, args=bound, note=n.get("note"))
        if nid in refd and stack_end(nid) != nid:
            step.snapshot = snap[nid] = f"{target}_{nid}"
        steps.append(step)

    named = {n["name"]: snap.get(n["id"], var_of[n["id"]]) for n in nodes.values() if n.get("name") and n["id"] in var_of}
    res = graph.get("result")
    return Plan(
        title=graph.get("title") or "canvas",
        namespaces=namespaces,
        datasets=datasets,
        steps=steps,
        var_of=var_of,
        named=named,
        result=var_of.get(res) if res else None,
    )


def to_python(graph: dict[str, Any]) -> str:
    """Compile a Zeal version-1 block graph into a runnable pure-Python script."""
    pl = plan(graph)
    lines = [
        f"# Zeal SDTM: {pl.title}",
        "# Datasets (" + ", ".join(pl.datasets) + ") are supplied by zeal_sdtm.fixtures or zeal_sdtm.ingest.",
        "from zeal_sdtm import " + ", ".join(pl.namespaces),
        "",
    ]
    for st in pl.steps:
        if st.kind == "rawcode":
            lines.append(f"# unsupported raw code node: {st.code}")
            continue
        if st.note:
            lines.append("# " + st.note)
        if st.kind == "skip":
            lines.append(f"# skipped: {st.fn}()")
            if st.source:
                lines.append(f"{st.target} = {st.source}")
            continue
        if st.kind == "unimplemented":
            lines.append(f"# unimplemented block: {st.fn}()")
            continue
        parts: list[str] = []
        for a in st.args:
            if a.kind == "input":
                parts.append(a.var or "")
            elif a.kind == "ref":
                parts.append(f"{a.formal}={a.var}")
            elif a.kind == "unconnected":
                parts.append(f"{a.formal}=None  # not connected")
            elif a.kind == "value":
                parts.append(f"{a.formal}={py_literal(a.value)}")
            else:
                parts.append(f"{a.formal}=None  # non-literal argument: {json.dumps(a.raw, ensure_ascii=False)}")
        call = f"{st.fn}(" + ", ".join(parts) + ")"
        if len(st.target) + len(call) + 3 <= 100 and not any("#" in p for p in parts):
            lines.append(f"{st.target} = {call}")
        else:
            lines.append(f"{st.target} = {st.fn}(\n    " + ",\n    ".join(parts) + "\n)")
        if st.snapshot:
            lines.append(f"{st.snapshot} = {st.target}")

    return "\n".join(lines).rstrip() + "\n"
