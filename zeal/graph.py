# SPDX-License-Identifier: MIT
"""Block graphs without R: run them in Python and write them as Python code.

The graph is Gen 4's (R/blocks_graph.R, version 1): nodes of type
``dataset`` / ``call`` / ``expr`` / ``code``; a call's ``input`` is the block
piped into it; its ``args`` are R code (``value``) or wires (``ref``).

``run(graph, datasets)`` evaluates it block by block, as run() does
(R/blocks_run.R), and answers with the status message the canvas already
understands (``zeal-status``: per node ``state``, ``kind``, ``rows``,
``cols``, ``schema``, ``var``, ``ms``, ``error``, ``warnings``; the columns in
``schemas``, as schema() writes them). Zeal's ADaM blocks run as
Python functions; every other block (dplyr, rtables, tern, cards, ggplot2,
... and R code nodes) runs in Zeal's R interpreter (zeal.tlg), so the 139
TLG templates run without R.

On every Zeal block the runtime enforces the block's contract (see
zeal/registry.py): its SDTM inputs have the variables it reads; its input has
the columns it requires; it returns the rows it promises; it adds no column
it does not declare, and changes no column it does not derive.

``to_python(graph)`` writes the graph as a Python script (the "Show code" of
Zeal); running the script gives the same values as ``run()``
(tests/test_graph.py).
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from . import adam, rlit
from .registry import zeal_blocks

# ---- graph helpers -------------------------------------------------------------------------


def nodes_by_id(graph: dict) -> dict[str, dict]:
    return {n["id"]: n for n in graph.get("nodes", [])}


def deps(node: dict) -> list[str]:
    out = []
    if node.get("input"):
        out.append(node["input"])
    for a in node.get("args") or []:
        if a.get("ref"):
            out.append(a["ref"])
    return out


def topo_order(graph: dict) -> tuple[list[str], list[str]]:
    """Evaluation order, and the nodes in a cycle. Each step takes the ready
    node first in the graph's `order` (then id), as Gen 4's code writer
    does: a stack is finished before the next one starts, so the code reads
    stack by stack."""
    nodes = nodes_by_id(graph)
    pending = {i: [d for d in deps(n) if d in nodes] for i, n in nodes.items()}
    order: list[str] = []
    done: set[str] = set()
    key = lambda i: (nodes[i].get("order", 0), i)
    while True:
        ready = [i for i, ds in pending.items() if i not in done and all(d in done for d in ds)]
        if not ready:
            break
        i = min(ready, key=key)
        order.append(i)
        done.add(i)
    cycle = [i for i in nodes if i not in done]
    return order, cycle


def match_args(node: dict, formals: list[str]) -> dict[str, dict]:
    """Arguments by formal name, as R matches them: names first, then the
    unnamed ones in order of the formals left (the piped input fills the
    first formal)."""
    out: dict[str, dict] = {}
    named = [a for a in node.get("args") or [] if a.get("name")]
    unnamed = [a for a in node.get("args") or [] if not a.get("name")]
    for a in named:
        out[a["name"]] = a
    free = [f for f in formals if f not in out and f != "..."]
    if node.get("input") and free:
        free = free[1:]
    for a, f in zip(unnamed, free):
        out[f] = a
    if len(unnamed) > len(free):
        raise ValueError("too many unnamed arguments")
    return out


# ---- schemas (schema()) -------------------------------------------------------------


def column_type(s: pd.Series) -> str:
    if isinstance(s.dtype, pd.CategoricalDtype):
        return "fct"
    if pd.api.types.is_bool_dtype(s):
        return "lgl"
    if pd.api.types.is_datetime64_any_dtype(s):
        x = s.dropna()
        return "date" if len(x) == 0 or (x == x.dt.normalize()).all() else "dttm"
    if pd.api.types.is_integer_dtype(s):
        return "int"
    if pd.api.types.is_float_dtype(s):
        return "num"
    if pd.api.types.is_object_dtype(s) or pd.api.types.is_string_dtype(s):
        return "chr"
    return "other"


def schema_of(df: pd.DataFrame, labels: dict | None = None, max_levels: int = 200) -> list[dict]:
    """schema(): per column n, l, t, and v (values) or r (range)."""
    labels = labels or {}
    out = []
    for n in df.columns:
        x = df[n]
        t = column_type(x)
        col = {"n": n, "l": labels.get(n), "t": t}
        if t in ("fct", "chr", "lgl"):
            uniq = pd.unique(x.dropna().to_numpy(dtype=object))
            # logical values as R writes them (TRUE / FALSE): the canvas builds R conditions from them
            vals = sorted({("TRUE" if v else "FALSE") if t == "lgl" else str(v) for v in uniq})
            if len(vals) <= max_levels:
                col["v"] = vals
        elif t in ("num", "int") and x.notna().any():
            lo, hi = x.min(), x.max()
            col["r"] = [int(lo), int(hi)] if t == "int" else [float(lo), float(hi)]
        out.append(col)
    return out


def schema_key(schema: list) -> str:
    return hashlib.md5(json.dumps(schema, sort_keys=True, default=str).encode()).hexdigest()


# ---- running ---------------------------------------------------------------------------------


class ContractError(RuntimeError):
    """A block broke its declared contract (a bug in the block, not in the data)."""


@dataclass
class Result:
    status: dict
    values: dict = field(default_factory=dict)
    order: list = field(default_factory=list)

    def value(self, node_id: str):
        return self.values.get(node_id)

    @property
    def result(self):
        return self.values.get(self.status.get("result"))


def _derives(spec: dict, kwargs: dict) -> list[str]:
    """The columns a block declares, resolved with its arguments: a list, or
    {"arg": name} (the argument lists them), or {"arg": name, "suffixes": [...]}
    (the argument is a prefix: SMQ01 -> SMQ01NAM, SMQ01SC)."""
    d = spec["zeal"]["derives"]
    if isinstance(d, dict):
        v = kwargs.get(d["arg"])
        if v is None:
            v = _default(spec, d["arg"])
        names = [v] if isinstance(v, str) else list(v or [])
        if d.get("suffixes"):
            return [n + sfx for n in names for sfx in d["suffixes"]]
        return names
    return list(d)


def _default(spec: dict, name: str):
    import inspect

    fn = zeal_blocks()[spec["fn"]].impl
    p = inspect.signature(fn).parameters.get(name)
    return None if p is None or p.default is inspect.Parameter.empty else p.default


def starts(spec: dict) -> bool:
    """A block that reads its piped input as a source dataset (ADSL from DM,
    ADAE from AE): it makes the rows, so its columns are not 'added'."""
    return any(r["arg"] == spec["formals"][0] for r in spec["zeal"]["reads"])


def _check_contract(spec: dict, inp, kwargs: dict, out) -> None:
    z = spec["zeal"]
    if not isinstance(out, pd.DataFrame):
        raise ContractError(f"{spec['fn']} did not return a data frame")
    rows = z["rows"]
    if rows == "preserve" and inp is not None:
        if len(out) != len(inp):
            raise ContractError(f"{spec['fn']} changed the number of rows ({len(inp)} -> {len(out)}) but promises to keep them")
        if "USUBJID" in inp.columns and "USUBJID" in out.columns and not inp["USUBJID"].reset_index(drop=True).equals(out["USUBJID"].reset_index(drop=True)):
            raise ContractError(f"{spec['fn']} reordered the subjects")
    if rows == "subject" and "USUBJID" in out.columns and out["USUBJID"].duplicated().any():
        raise ContractError(f"{spec['fn']} returned more than one row per subject")
    derives = _derives(spec, kwargs)
    missing = [c for c in derives if c not in out.columns]
    if missing:
        raise ContractError(f"{spec['fn']} declares {', '.join(missing)} but did not derive them")
    if inp is not None and not starts(spec):
        new = [c for c in out.columns if c not in inp.columns]
        undeclared = [c for c in new if c not in derives]
        if undeclared:
            raise ContractError(f"{spec['fn']} added columns it does not declare: {', '.join(undeclared)}")
        if rows == "preserve":
            for c in inp.columns:
                if c in derives or c not in out.columns:
                    continue
                a, b = inp[c].reset_index(drop=True), out[c].reset_index(drop=True)
                if not a.equals(b) and not (a.isna().equals(b.isna()) and a[a.notna()].astype(str).equals(b[b.notna()].astype(str))):
                    raise ContractError(f"{spec['fn']} changed {c}, which it does not derive")


def _node_key(n: dict, up_keys: list[str], data_version: str) -> str:
    """A block's cache key: what it is (function, arguments, bypass) and the
    keys of what it depends on; a dataset: its name and the data's version."""
    sem = {k: n.get(k) for k in ("type", "fn", "args", "off", "dataset", "code", "input")}
    sem["input"] = None  # the input's identity is in up_keys
    if n.get("type") == "dataset":
        sem["version"] = data_version
    return hashlib.sha1(json.dumps([sem, up_keys], sort_keys=True, default=str).encode()).hexdigest()


def run(graph: dict, datasets: dict[str, pd.DataFrame], rev: int = 0, labels: dict | None = None,
        cache: dict | None = None, data_version: str = "") -> Result:
    """Evaluate a graph block by block (see the module's doc). With `cache`
    (a dict kept between runs), a block whose key (its code and the keys of
    its inputs) is unchanged is not run again, as run() does; its
    status says `cached`."""
    blocks = zeal_blocks()
    nodes = nodes_by_id(graph)
    order, cycle = topo_order(graph)
    if labels is None:
        labels = {}
        for ds in ("adlb", "adae", "adsl"):  # ADSL's labels win for the variables ADAE and ADLB carry
            labels.update({v["name"]: v["label"] for v in adam.spec_of(ds)["variables"]})
    st: dict[str, dict] = {}
    values: dict[str, Any] = {}
    schemas: dict[str, list] = {}
    for i in cycle:
        st[i] = {"state": "error", "error": "This block is part of a loop: a block cannot depend on itself."}

    ev = None  # the interpreter of the run's R blocks (zeal.tlg), made when first needed

    def evaluator():
        nonlocal ev
        if ev is None:
            from .tlg.run import Evaluator
            ev = Evaluator(datasets)
            for j, x in values.items():
                ev.bind(f".z_{j}", x)
                if nodes.get(j, {}).get("name"):
                    ev.bind(nodes[j]["name"], x)
        return ev

    def ok(i, v, t0, warnings=None, var=None, cacheable=True):
        s = {"state": "ok", "ms": round((time.perf_counter() - t0) * 1000)}
        sch = None
        if isinstance(v, pd.DataFrame):
            sch = schema_of(v, labels)  # noqa: F841
            k = schema_key(sch)
            schemas[k] = sch
            s.update(kind="data", rows=int(len(v)), cols=int(v.shape[1]), schema=k)
        else:
            from .tlg import run as tlgrun
            s.update(tlgrun.describe(v))
            if s["kind"] == "data" and hasattr(v, "cols"):
                sch = tlgrun.schema_of_df(v)
                k = schema_key(sch)
                schemas[k] = sch
                s["schema"] = k
        if var:
            s["var"] = var
        if warnings:
            s["warnings"] = list(warnings)
        st[i] = s
        values[i] = v
        if ev is not None:
            ev.bind(f".z_{i}", v)
            if nodes[i].get("name"):
                ev.bind(nodes[i]["name"], v)
        if cache is not None and i in keys and cacheable:
            cache[keys[i]] = (v, {k: x for k, x in s.items() if k not in ("ms", "var")}, schemas.get(s.get("schema")))

    from .tlg.run import missing_packages
    lacking = missing_packages(graph.get("packages"))
    keys: dict[str, str] = {}
    for i in order:
        n = nodes[i]
        t0 = time.perf_counter()
        if lacking and n.get("type") != "dataset" and not (n.get("type") == "call" and n.get("fn") in blocks):
            # the R code needs packages Zeal's runtime does not have: said on its blocks, not guessed
            st[i] = {"state": "missing", "error": "Needs the package" + ("s " if len(lacking) > 1 else " ")
                     + ", ".join(f"'{p}'" for p in lacking) + ": Zeal's runtime does not have it."}
            continue
        up = [d for d in deps(n) if d in nodes]
        if any(st.get(d, {}).get("state") != "ok" for d in up):
            st[i] = {"state": "blocked"}
            continue
        keys[i] = _node_key(n, [keys.get(d, "") for d in up], data_version)
        hit = cache.get(keys[i]) if cache is not None and n.get("type") != "code" else None
        if hit is not None:
            v, s_cached, sch = hit
            values[i] = v
            st[i] = dict(s_cached, ms=0, cached=True)
            if n.get("name"):
                st[i]["var"] = n["name"]
            if sch:
                schemas[s_cached["schema"]] = sch
            if ev is not None:
                ev.bind(f".z_{i}", v)
                if n.get("name"):
                    ev.bind(n["name"], v)
            continue
        typ = n.get("type")
        if typ == "dataset":
            name = n.get("dataset")
            if name in datasets:
                ok(i, datasets[name], t0, var=name)
            else:
                st[i] = {"state": "error", "error": f"The dataset {name} is not available in this app."}
            continue
        fn = n.get("fn")
        b = blocks.get(fn) if typ == "call" else None
        if typ in ("expr", "code") or (b is None and not n.get("off")):
            # not one of Zeal's ADaM blocks: R, run by Zeal's interpreter; an empty socket is said as such
            # (not the error the function would give on NULL)
            # (the browser's empty socket: ref null, which graph_from_json reads as Gen 4 did, a value NULL)
            empty = [a.get("name") or f"#{k + 1}" for k, a in enumerate(n.get("args") or [])
                     if ("ref" in a and a.get("ref") is None) or ("value" in a and a.get("value") is None)]
            if empty:
                st[i] = {"state": "error", "error": f"Connect a block to {', '.join(empty)}: its wire is empty (drag a block's output onto the socket)."}
                continue
            try:
                out = evaluator().eval_node(n, values)
                if typ == "code":  # a code block defines variables; it gives no value of its own
                    from .tlg.vec import NULL
                    out = NULL
                ok(i, out, t0, var=n.get("name"), cacheable=typ != "code")
                if typ == "code":
                    st[i]["info"] = "no value"
            except Exception as e:  # noqa: BLE001 - the block's error, shown on the block
                from .tlg.vec import RError
                msg = str(e) if isinstance(e, RError) else f"{type(e).__name__}: {e}"
                st[i] = {"state": "error", "error": msg.strip()}
            continue
        if n.get("off"):
            if n.get("input") and n["input"] in values:
                ok(i, values[n["input"]], t0, var=n.get("name"))
            else:
                st[i] = {"state": "blocked"}
            continue
        spec = b.spec
        try:
            m = match_args(n, b.params)
            kwargs = {}
            for f, a in m.items():
                if f not in b.params:
                    raise ValueError(f"{fn}() has no argument {f}")
                if a.get("ref") is not None:
                    from .tlg.run import as_pandas
                    kwargs[f] = as_pandas(values[a["ref"]])
                elif "ref" in a:
                    raise ValueError(f"the wire of {f} is not connected")
                else:
                    try:
                        kwargs[f] = rlit.to_python(rlit.read(a.get("value")))
                    except rlit.RLiteralError as e:
                        raise ValueError(f"argument {f} is R code, not a value Zeal can read ({e})") from None
            inp = None
            if spec["input"]:
                if n.get("input"):
                    from .tlg.run import as_pandas
                    inp = as_pandas(values[n["input"]])
                elif b.params[0] in kwargs:
                    inp = kwargs.pop(b.params[0])
                else:
                    raise ValueError("this block needs a block above it (its input)")
            for r in spec["zeal"]["reads"]:
                src = inp if r["arg"] == b.params[0] else kwargs.get(r["arg"])
                if src is None:
                    if r["arg"] != b.params[0]:
                        raise ValueError(f"connect {r['domain']} to {r['arg']}")
                    continue
                miss = [v for v in r["vars"] if v not in src.columns]
                if miss:
                    raise ValueError(f"{r['domain']} is missing variables: {', '.join(miss)}")
            if inp is not None:
                miss = [c for c in spec["zeal"]["requires"] if c not in inp.columns]
                if miss:
                    raise ValueError(f"the rows above lack {', '.join(miss)}: add the block(s) deriving them first")
            token, sink = adam.collecting()
            try:
                out = b.impl(inp, **kwargs) if spec["input"] else b.impl(**kwargs)
            finally:
                adam.stop_collecting(token)
            _check_contract(spec, inp, kwargs, out)
            ok(i, out, t0, sink, var=n.get("name"))
        except ContractError as e:
            st[i] = {"state": "error", "error": f"Contract broken: {e}"}
        except (adam.BlockError, ValueError, KeyError) as e:
            st[i] = {"state": "error", "error": str(e).strip("'\"")}

    # the result: the graph's choice, else the block named `result`, else the last output nobody uses
    result = graph.get("result")
    if not result or result not in nodes:
        named = [i for i in order if nodes[i].get("name") == "result"]
        sinks = [i for i in order if not any(i in deps(nodes[j]) for j in nodes) and nodes[i].get("type") != "code"]
        result = named[-1] if named else (sinks[-1] if sinks else None)
    try:
        from .codegen.ard import is_native
        native = bool(is_native(graph))
    except Exception:  # noqa: BLE001
        native = False
    status = {"rev": rev, "nodes": st, "result": result, "schemas": schemas, "native": native,
              "code": code_r(graph), "code_python": code_of(graph), "code_sas": code_sas(graph),
              "zeal": {"runtime": "python", "schema": "zeal-status/1"}}
    return Result(status=status, values=values, order=order)


def code_r(graph: dict) -> str:
    """The graph as R (the canvas's R card): Zeal's ADaM blocks translated
    (zeal.codegen.adam_code), the R blocks as Gen 4 writes them."""
    try:
        from .codegen import adam_code
        from .r.graph import compile_r
        if adam_code.has_zeal_blocks(graph):
            rest = adam_code.rest_graph(graph)
            code = adam_code.r_code(graph)
            if any(n["type"] != "dataset" for n in rest["nodes"]):
                code += "\n# The R blocks, on the datasets above\n" + compile_r(rest)["code"]
            return code
        return compile_r(graph)["code"]
    except Exception as e:  # noqa: BLE001 - a graph being edited
        return f"# The R code of this canvas could not be written: {e}\n"


def code_sas(graph: dict) -> str:
    """The graph as SAS: Zeal's ADaM blocks (zeal.codegen.adam_code), the R
    blocks as Gen 4's SAS writer translates them (zeal.codegen.sas)."""
    try:
        from .codegen import adam_code, sas
        if adam_code.has_zeal_blocks(graph):
            rest = adam_code.rest_graph(graph)
            code = adam_code.sas_code(graph)
            if any(n["type"] != "dataset" for n in rest["nodes"]):
                code += "\n/* The R blocks, in SAS */\n" + sas.sas_code(rest)
            return code
        return sas.sas_code(graph)
    except Exception as e:  # noqa: BLE001
        return f"/* The SAS code of this canvas could not be written: {e} */\n"


def code_of(graph: dict) -> str:
    """The graph as Python: Zeal's ADaM blocks alone as plain adam.* calls
    (to_python(), the offline page writes the same); with R blocks, through
    zeal.tlg.api (zeal.tlg.pyexport)."""
    if any(x["what"] in ("r-code", "no-implementation") for x in needs_r(graph)):
        from .tlg import pyexport
        try:
            return pyexport.to_python(graph)
        except Exception as e:  # noqa: BLE001 - a graph being edited
            return f"# the Python of this canvas could not be written: {e}\n"
    return to_python(graph)


def needs_r(graph: dict) -> list[dict]:
    """The nodes that are R rather than Zeal's Python ADaM blocks, without
    running anything: R code nodes, calls of R functions (run by Zeal's R
    interpreter, zeal.tlg), and arguments of Zeal blocks that are R code
    rather than literals (an error on the block)."""
    blocks = zeal_blocks()
    out = []
    for n in graph.get("nodes", []):
        t = n.get("type")
        if t in ("expr", "code"):
            out.append({"id": n["id"], "what": "r-code", "fn": None})
        elif t == "call":
            if n.get("fn") not in blocks:
                out.append({"id": n["id"], "what": "no-implementation", "fn": n.get("fn")})
            else:
                for a in n.get("args") or []:
                    if "value" in a:
                        try:
                            rlit.read(a["value"])
                        except rlit.RLiteralError:
                            out.append({"id": n["id"], "what": "r-argument", "fn": n.get("fn"), "arg": a.get("name")})
    return out


# ---- Python code -------------------------------------------------------------------------------
# Written so that zeal_standin.js can write the very same text (its
# compilePython(), tests/js/offline.spec.js): literals as JSON-like Python,
# one variable per stack, widths counted in characters.


def py_literal(v) -> str:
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


def to_python(graph: dict) -> str:
    """The graph as a Python script: one variable per stack, as Gen 4's
    clean R code (compile()) has one per pipe chain."""
    blocks = zeal_blocks()
    nodes = nodes_by_id(graph)
    order, _ = topo_order(graph)
    pipe_consumers: dict[str, list[str]] = {}
    for i in order:
        n = nodes[i]
        if n.get("input") in nodes:
            pipe_consumers.setdefault(n["input"], []).append(i)
    refd = {a["ref"] for n in nodes.values() for a in n.get("args") or [] if a.get("ref")}

    def continues(i):
        src = nodes[i].get("input")
        return src in nodes and nodes[src].get("type") == "call" and pipe_consumers.get(src) == [i]

    def stack_end(i):
        while pipe_consumers.get(i) and len(pipe_consumers[i]) == 1 and continues(pipe_consumers[i][0]):
            i = pipe_consumers[i][0]
        return i

    # the module the blocks are called through (fn "adam.x" -> adam.x(...)) is not a variable
    used: set[str] = {"adam"} | {n["dataset"] for n in nodes.values() if n.get("type") == "dataset"}
    var_of: dict[str, str] = {n["id"]: n["dataset"] for n in nodes.values() if n.get("type") == "dataset"}
    for i in order:
        n = nodes[i]
        if n.get("type") == "dataset":
            continue
        if continues(i):
            var_of[i] = var_of[n["input"]]
            continue
        end = nodes[stack_end(i)]
        spec = blocks.get(end.get("fn"))
        base = end.get("name") or (spec.spec.get("hint") if spec else None) or f"x_{i}"
        name, k = base, 2
        while name in used:
            name, k = f"{base}_{k}", k + 1
        used.add(name)
        var_of[i] = name

    datasets = sorted({n["dataset"] for n in nodes.values() if n.get("type") == "dataset"})
    lines = [f"# Zeal: {graph.get('title') or 'canvas'}",
             "# The datasets (" + ", ".join(datasets) + ") come from the runtime, e.g. zeal.fixtures.read_sdtm().",
             "from zeal import adam", ""]
    snap: dict[str, str] = {}
    for i in order:
        n = nodes[i]
        typ = n.get("type")
        if typ == "dataset":
            continue
        if typ in ("expr", "code"):
            first = (n.get("code") or "").split("\n")[0]
            lines.append(f"# needs R (not translated): {first}")
            continue
        target = var_of[i]
        if n.get("note"):
            lines.append("# " + n["note"])
        b = blocks.get(n.get("fn"))
        if n.get("off"):
            lines.append(f"# skipped: {n.get('fn')}()")
            src = n.get("input")
            if src in var_of and var_of[src] != target:
                lines.append(f"{target} = {snap.get(src, var_of[src])}")
            continue
        if b is None:
            lines.append(f"# needs R: {n.get('fn')}() has no Zeal implementation yet")
            continue
        parts = []
        if n.get("input") in var_of:
            parts.append(snap.get(n["input"], var_of[n["input"]]))
        try:
            m = match_args(n, b.params)
        except ValueError:
            m = {}
        for f in b.params:
            a = m.get(f)
            if a is None:
                continue
            if a.get("ref"):
                parts.append(f"{f}={snap.get(a['ref'], var_of.get(a['ref'], a['ref']))}")
            elif "ref" in a:
                parts.append(f"{f}=None  # not connected")
            else:
                try:
                    parts.append(f"{f}={py_literal(rlit.to_python(rlit.read(a.get('value'))))}")
                except rlit.RLiteralError:
                    parts.append(f"{f}=None  # R code: {json.dumps(a.get('value'), ensure_ascii=False)}")
        call = f"{n['fn']}(" + ", ".join(parts) + ")"
        if len(target) + len(call) + 3 <= 100 and not any("#" in p for p in parts):
            lines.append(f"{target} = {call}")
        else:
            lines.append(f"{target} = {n['fn']}(\n    " + ",\n    ".join(parts) + "\n)")
        if i in refd and stack_end(i) != i:
            snap[i] = f"{target}_{i}"
            lines.append(f"{snap[i]} = {target}")
    return "\n".join(lines).rstrip() + "\n"
