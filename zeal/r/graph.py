# SPDX-License-Identifier: MIT
"""Block graphs and R code, both ways, without R.

A port of Gen 4's R/blocks_graph.R and R/blocks_compile.R:

``graph_from_code(code)``   R code -> graph (graph_from_code())
``graph_deps(graph)``       input, refs and implicit dependencies of each node
``topo_order(nodes, deps)`` dependencies first, then the code's order
``compile_r(graph)``        graph -> the clean R code the canvas shows
                            (compile(mode = "clean")): stacked blocks
                            as one pipe chain, one statement per chain, R's
                            layout at 80 columns, notes as wrapped comments

Both are checked on the 139 templates: the code R wrote for each template
becomes the graph R made of it, and the graph becomes that code again, byte for
byte (tests/test_rgraph.py).
"""
from __future__ import annotations

import re

from .ast import MISSING, Arg, Call, Func, Sym, all_names
from .deparse import deparse, is_syntactic, text
from .parse import ParseError, parse, parse_one

CHAIN_OPS = ("%>%", "+")


def dataset_labels() -> dict:
    from ..tlg.library import dataset_labels as dl
    return dl()


# ---- helpers on expressions ------------------------------------------------------------------


def is_simple_call(e) -> bool:
    """f(x) or pkg::f(x), not an operator, if, function, [ ..."""
    if not isinstance(e, Call):
        return False
    f = e.fn
    if isinstance(f, Sym):
        return bool(f.name) and is_syntactic(f.name)
    return isinstance(f, Call) and f.fname in ("::", ":::")


def assignment_target(e):
    if isinstance(e, Call) and len(e.args) == 2 and e.fname in ("<-", "=") and isinstance(e.args[0].value, Sym):
        return e.args[0].value.name
    return None


def assigned_names(e) -> list[str]:
    out: list[str] = []

    def walk(x):
        if not isinstance(x, Call):
            return
        if x.fname in ("<-", "=", "<<-") and len(x.args) == 2:
            lhs = x.args[0].value
            while isinstance(lhs, Call) and len(lhs.args) >= 1:
                lhs = lhs.args[0].value
            if isinstance(lhs, Sym):
                out.append(lhs.name)
            walk(x.args[1].value)
            return
        for a in x.args:
            if a.value is not MISSING:
                walk(a.value)

    walk(e)
    seen, res = set(), []
    for v in out:
        if v not in seen:
            seen.add(v)
            res.append(v)
    return res


def is_gg_chain(e) -> bool:
    while isinstance(e, Call) and len(e.args) == 2 and e.fname == "+":
        e = e.args[0].value
    if isinstance(e, Call) and len(e.args) == 2 and e.fname == "%>%":
        e = e.args[1].value
    return isinstance(e, Call) and text(e.fn) in ("ggplot", "ggplot2::ggplot")


def flatten_chain(e):
    """a %>% f() %>% g() -> (a, [("%>%", f()), ("%>%", g())]); ggplot(...) + layer."""
    if isinstance(e, Call) and len(e.args) == 2 and e.fname == "%>%":
        head, steps = flatten_chain(e.args[0].value)
        return head, steps + [("%>%", e.args[1].value)]
    if isinstance(e, Call) and len(e.args) == 2 and e.fname == "+" and is_gg_chain(e):
        head, steps = flatten_chain(e.args[0].value)
        return head, steps + [("+", e.args[1].value)]
    return e, []


def statement_notes(parsed) -> list:
    """Comments before (or inside) each statement, joined: statement_notes()."""
    out = [None] * len(parsed.statements)
    if not parsed.comments:
        return out
    prev = 0
    for i, st in enumerate(parsed.statements):
        end = st.line2
        hits = [t for (ln, t) in parsed.comments if prev < ln <= end]
        texts = []
        for t in hits:
            t = re.sub(r"^#+'?\s?", "", t).strip()
            if t and not re.match(r"^-{2,}", t):
                texts.append(t)
        if texts:
            out[i] = " ".join(texts)
        prev = end
    return out


# ---- code -> graph -------------------------------------------------------------------------------


def graph_from_code(code: str, datasets=None) -> dict:
    """graph_from_code(): R code -> graph (version 1)."""
    if isinstance(code, (list, tuple)):
        code = "\n".join(code)
    parsed = parse(code)
    exprs = parsed.exprs
    notes = statement_notes(parsed)
    if datasets is None:
        datasets = set(dataset_labels())
    nodes: dict[str, dict] = {}
    defs: dict[str, str] = {}
    data_nodes: dict[str, str] = {}
    packages: list[str] = []
    counter = [0]

    def new_id():
        counter[0] += 1
        return f"n{counter[0]}"

    def add(node):
        node["order"] = len(nodes) + 1
        nodes[node["id"]] = node
        return node["id"]

    def add_lazy(build):
        """add(f(...)) in R: `node$order <- length(nodes) + 1` is computed before
        the promise `node` is forced, so datasets created while building the node
        (touch_datasets(), arg_of()) come after its order is taken."""
        order = len(nodes) + 1
        node = build()
        node["order"] = order
        nodes[node["id"]] = node
        return node["id"]

    def dataset_node(name):
        if name not in data_nodes:
            data_nodes[name] = add({"id": new_id(), "type": "dataset", "dataset": name})
        return data_nodes[name]

    def touch(e):
        seen = []
        for s in all_names(e):
            if s not in seen:
                seen.append(s)
        for s in seen:
            if s not in defs and s in datasets:
                dataset_node(s)

    def wired(s):
        i = defs.get(s)
        if i is not None and nodes[i]["type"] != "code":
            return i
        return None

    def arg_of(name, value):
        if isinstance(value, Sym):
            s = value.name
            if wired(s) is not None:
                return {"name": name, "ref": wired(s)}
            if s in defs:
                return {"name": name, "value": s}
            if s in datasets:
                return {"name": name, "ref": dataset_node(s)}
        if value is MISSING:
            return {"name": name, "value": ""}
        touch(value)
        return {"name": name, "value": text(value)}

    def call_node(e, input=None, op=None):
        if isinstance(e, Sym):
            e = Call(e, [])
        nid = new_id()  # list(id = new_id(), ..., args = ...): the id first
        args = [arg_of(a.name or "", a.value) for a in e.args]
        n = {"id": nid, "type": "call", "fn": text(e.fn), "args": args}
        if input is not None:
            n["input"] = input
            n["op"] = op
        return n

    def expr_node(e):
        touch(e)
        return {"id": new_id(), "type": "expr", "code": text(e)}

    def code_node(e):
        touch(e)
        return {"id": new_id(), "type": "code", "code": text(e)}

    def head_of(e):
        if isinstance(e, Sym):
            s = e.name
            if wired(s) is not None:
                return wired(s)
            if s not in defs and s in datasets:
                return dataset_node(s)
        node = call_node(e) if is_simple_call(e) else expr_node(e)
        return add(node)

    for i, e in enumerate(exprs):
        note = notes[i]
        if isinstance(e, Call) and e.fname == "library" and len(e.args) == 1 and isinstance(e.args[0].value, Sym):
            p = e.args[0].value.name
            if p not in packages:
                packages.append(p)
            continue
        target = assignment_target(e)
        if target is None:
            nid = add_lazy(lambda: _with_note(code_node(e), note))
            for v in assigned_names(e):
                defs[v] = nid
            continue
        rhs = e.args[1].value
        head, steps = flatten_chain(rhs)
        if steps and all(is_simple_call(x) or isinstance(x, Sym) for _, x in steps):
            before = set(nodes)
            last = head_of(head)
            for op, x in steps:
                last = add_lazy(lambda: call_node(x, input=last, op=op))
            fresh = [k for k in nodes if k not in before and nodes[k]["type"] != "dataset"]
            if note is not None and fresh:
                nodes[fresh[0]]["note"] = note
        elif not steps and is_simple_call(rhs):
            last = add_lazy(lambda: _with_note(call_node(rhs), note))
        else:
            last = add_lazy(lambda: _with_note(expr_node(rhs), note))
        nodes[last]["name"] = target
        defs[target] = last

    named = [n for n in nodes.values() if n.get("name") == "result"]
    return {"version": 1, "packages": packages, "nodes": [_clean(n) for n in nodes.values()],
            "result": named[-1]["id"] if named else None}


def _with_note(n, note):
    if note is not None:
        n["note"] = note
    return n


_KEY_ORDER = ["id", "type", "dataset", "fn", "args", "code", "input", "op", "order", "name", "note"]


def _clean(n):
    """node_clean(): no empty fields; R's order of the fields."""
    out = {k: n[k] for k in _KEY_ORDER if k in n and n[k] is not None}
    for k, v in n.items():
        if k not in out and v is not None:
            out[k] = v
    return out


# ---- dependencies ---------------------------------------------------------------------------------


def node_defines(node) -> list[str]:
    t = node.get("type")
    if t == "code":
        try:
            ps = parse(node["code"]).exprs
        except ParseError:
            return []
        out = []
        for e in ps:
            for v in assigned_names(e):
                if v not in out:
                    out.append(v)
        return out
    if t == "dataset":
        return [node["dataset"]]
    return [node["name"]] if node.get("name") else []


def node_symbols(node) -> list[str]:
    t = node.get("type")
    if t == "call":
        texts = [node.get("fn", "")] + [a["value"] for a in node.get("args", []) if a.get("value") is not None]
    elif t in ("expr", "code"):
        texts = [node.get("code", "")]
    else:
        texts = []
    out: list[str] = []
    for tx in texts:
        try:
            es = parse(tx).exprs
        except ParseError:
            continue
        for e in es:
            out += all_names(e)
    seen, res = set(), []
    for v in out:
        if v not in seen:
            seen.add(v)
            res.append(v)
    return res


def graph_deps(graph) -> dict:
    nodes = graph["nodes"]
    ids = [n["id"] for n in nodes]
    order = [n.get("order") for n in nodes]
    order = [o if o is not None else i + 1 for i, o in enumerate(order)]
    defines = [node_defines(n) for n in nodes]
    out = {}
    for i, n in enumerate(nodes):
        refs = [a["ref"] for a in n.get("args", []) if a.get("ref")]
        implicit = []
        for s in node_symbols(n):
            who = [j for j, d in enumerate(defines) if s in d and ids[j] != n["id"]]
            if not who:
                continue
            before = [j for j in who if order[j] < order[i]]
            pick = max(before, key=lambda j: order[j]) if before else min(who, key=lambda j: order[j])
            implicit.append(ids[pick])
        uniq_refs = []
        for r in refs:
            if r not in uniq_refs and r in ids:
                uniq_refs.append(r)
        imp = []
        for r in implicit:
            if r not in imp and r != n.get("input") and r not in uniq_refs:
                imp.append(r)
        out[n["id"]] = {"input": n.get("input"), "refs": uniq_refs, "implicit": imp}
    return out


def topo_order(nodes: dict, deps: dict):
    ids = list(deps)
    raw = {i: nodes[i].get("order") for i in ids}
    mx = max([o for o in raw.values() if o is not None] + [0])
    k = 0
    ordv = {}
    for i in ids:
        if raw[i] is None:
            k += 1
            ordv[i] = mx + k
        else:
            ordv[i] = raw[i]
    need = {i: [x for x in dict.fromkeys([deps[i]["input"]] + deps[i]["refs"] + deps[i]["implicit"]) if x in deps] for i in ids}
    done, out, left = set(), [], list(ids)
    while left:
        ready = [i for i in left if all(x in done for x in need[i])]
        if not ready:
            break
        pick = min(ready, key=lambda i: ordv[i])
        out.append(pick)
        done.add(pick)
        left.remove(pick)
    return out, left


def consumers(deps):
    out = {i: {"id": [], "via": []} for i in deps}
    for i, d in deps.items():
        for frm, via in [(d["input"], "pipe")] + [(r, "ref") for r in d["refs"]] + [(r, "implicit") for r in d["implicit"]]:
            if frm is not None and frm in out:
                out[frm]["id"].append(i)
                out[frm]["via"].append(via)
    return out


def auto_name(nid, nodes):
    seen = []
    n = nodes[nid]
    while n.get("input") and n["input"] not in seen and n["input"] in nodes:
        seen.append(n["input"])
        n = nodes[n["input"]]
    if n.get("type") == "dataset":
        return n["dataset"].lower()
    fn = re.sub(r"^.*::", "", n.get("fn") or "")
    return {"basic_table": "lyt", "build_table": "tbl", "as_listing": "lst", "ggplot": "plot", "c": "values"}.get(
        fn, re.sub(r"[^A-Za-z0-9_.]", "_", fn) if fn else "x")


# ---- graph -> clean R code ---------------------------------------------------------------------


def strwrap(txt: str, width: int) -> list[str]:
    """R's strwrap(x, width): lines of at most width - 1 characters."""
    words = txt.split()
    lines, cur = [], ""
    for w in words:
        if not cur:
            cur = w
        elif len(cur) + 1 + len(w) > width - 1:
            lines.append(cur)
            cur = w
        else:
            cur += " " + w
    if cur or not lines:
        lines.append(cur)
    return lines


def node_expr(n, var, input=None):
    """node_expr(): a node's value as an expression."""
    if n["type"] == "dataset":
        return Sym(n["dataset"])
    if input is None and n.get("input") is not None:
        input = Sym(var(n["input"]))
    if n.get("off") and input is not None:
        return input
    if n["type"] == "call":
        args = []
        for a in n.get("args", []):
            v = Sym(var(a["ref"])) if a.get("ref") is not None else (MISSING if a.get("value") == "" else parse_one(a["value"]))
            args.append(Arg(a.get("name") or None, v))
        own = Call(parse_one(n["fn"]), args)
    else:
        own = parse_one(n["code"])
    if input is None:
        return own
    return Call(Sym(n.get("op") or "%>%"), [Arg(None, input), Arg(None, own)])


def arg_name(name):
    return name if is_syntactic(name) or name == "..." else "`" + name.replace("`", "\\`") + "`"


def fmt(e, width=80, indent=0, col=None):
    """format(): one line when it fits, else chains one step a line and
    calls one argument a line, recursively; anything else R's layout."""
    if col is None:
        col = indent
    one = text(e)
    if "\n" not in one and col + len(one) <= width:
        return one
    pad = lambda k: " " * k
    if isinstance(e, Call) and len(e.args) == 2 and e.fname == "<-" and isinstance(e.args[0].value, Sym):
        lhs = text(e.args[0].value) + " <- "
        return lhs + fmt(e.args[1].value, width, indent, col + len(lhs))
    head, steps = flatten_chain(e)
    if steps:
        out = fmt(head, width, indent, col)
        for op, x in steps:
            out += f" {op}\n" + pad(indent + 2) + fmt(x, width, indent + 2)
        return out
    if is_simple_call(e) and len(e.args) > 0:
        items = []
        for a in e.args:
            prefix = arg_name(a.name) + " = " if a.name else ""
            v = "" if a.value is MISSING else fmt(a.value, width, indent + 2, indent + 2 + len(prefix))
            items.append(prefix + v)
        return text(e.fn) + "(\n" + ",\n".join(pad(indent + 2) + it for it in items) + "\n" + pad(indent) + ")"
    lines = "\n".join(deparse(e, max(40, width - indent))).split("\n")
    return "\n".join([lines[0]] + [pad(indent) + x for x in lines[1:]])


def graph_packages(graph, registry=None) -> list[str]:
    pk = graph.get("packages") or []
    pk = [pk] if isinstance(pk, str) else list(pk)
    used = []
    for n in graph["nodes"]:
        if n.get("type") == "call" and registry and n.get("fn") in registry and registry[n["fn"]].get("pkg"):
            used.append(registry[n["fn"]]["pkg"])
    out = []
    for p in pk + used:
        if p not in out:
            out.append(p)
    return out


def node_problem(n, ids, nodes, registry=None):
    """What prevents a block from being compiled (None if nothing): node_problem()."""
    if n.get("input") is not None and n["input"] not in ids:
        return "Its input block is missing: connect it below another block."
    spec = (registry or {}).get(n.get("fn")) if n.get("type") == "call" and n.get("fn") else None
    spec = spec or {}
    if n.get("input") is None and spec.get("input") and spec.get("op") != "+":
        # the data can also be given as the first argument, wired to a block: ggplot(adsl, ...)
        formals = list(spec.get("formals") or [])
        first = formals[0] if formals else None
        args = n.get("args") or []
        given = bool(args) and ((not (args[0].get("name") or "") and args[0].get("ref") is not None)
                                or any(a.get("name") == first for a in args))
        if not given:
            return "Place this block below another block: it works on the result of the block above."
    if n.get("input") is None and spec.get("op") == "+":
        return "Place this layer below a Plot block: it is added to the plot above."
    if n.get("input") is not None and nodes.get(n["input"], {}).get("type") == "code":
        return "A code block has no output: connect this block to another block."

    def check(txt, what):
        if txt is None or not str(txt).strip():
            return f"{what} is empty."
        try:
            es = parse(txt).exprs
        except ParseError as e:
            return f"{what} is not valid R code: {e}"
        if len(es) != 1:
            return f"{what} must be a single R expression."
        return None
    t = n.get("type")
    if t == "dataset":
        return None if n.get("dataset") else "Choose a dataset."
    if t == "call":
        try:
            ok = is_simple_call(parse_one((n.get("fn") or "") + "()"))
        except ParseError:
            ok = False
        if not n.get("fn") or not ok:
            return f"'{n.get('fn') or ''}' is not a function name."
        for a in n.get("args") or []:
            what = f"Setting '{a['name']}'" if a.get("name") else "A setting"
            if a.get("ref") is not None:
                if a["ref"] not in ids:
                    return f"{what} is connected to a block that no longer exists."
                if nodes[a["ref"]].get("type") == "code":
                    return f"{what} is connected to a code block, which has no output."
                continue
            if a.get("value") is None:
                return f"{what} is not connected: connect a block to it."
            msg = check(a["value"], what)
            if msg:
                return msg
        return None
    if t == "expr":
        return check(n.get("code"), "The expression")
    if t == "code":
        if not str(n.get("code") or "").strip():
            return "The code is empty."
        try:
            parse(n["code"])
        except ParseError as e:
            return f"The code is not valid R code: {e}"
        return None
    return f"Unknown block type '{t or ''}'."


def compile_r(graph, width: int = 80, registry=None, mode: str = "clean") -> dict:
    """compile(graph, mode): "clean" {code, order, chains, vars, errors,
    failed}: the code users read; "debug" {order, errors, failed, steps}: one
    statement per block (.bk_<id> <- ...), to run the graph block by block."""
    nodes = {n["id"]: n for n in graph["nodes"]}
    ids = list(nodes)
    deps = graph_deps(graph)
    errors = {}
    for n in graph["nodes"]:
        msg = node_problem(n, ids, nodes, registry)
        if msg:
            errors[n["id"]] = msg
    order, _cycle = topo_order(nodes, deps)
    for i in _cycle:
        errors[i] = "This block is part of a loop: a block cannot depend on itself."
    # a block whose input or references failed cannot be built either
    failed = list(errors)
    for i in order:
        d = deps[i]
        up = [d["input"]] + d["refs"] + d["implicit"]
        if i not in failed and any(u in failed for u in up if u):
            failed.append(i)
    if mode == "debug":
        def debug_var(i):
            n = nodes[i]
            return n["dataset"] if n.get("type") == "dataset" else f".bk_{i}"
        steps = []
        for i in order:
            n = nodes[i]
            if i in failed or n.get("type") == "dataset":
                continue
            if n.get("type") == "code":
                exprs = list(parse(n["code"]).exprs)
                assigns = node_defines(n)
            else:
                value = node_expr(n, debug_var)
                exprs = [Call(Sym("<-"), [Arg(None, Sym(debug_var(i))), Arg(None, value)])]
                if n.get("name"):
                    exprs.append(Call(Sym("<-"), [Arg(None, Sym(n["name"])), Arg(None, Sym(debug_var(i)))]))
                assigns = [debug_var(i)] + ([n["name"]] if n.get("name") else [])
            steps.append({"id": i, "exprs": exprs, "assigns": list(dict.fromkeys(assigns)),
                          "text": "\n".join(text(e) for e in exprs)})
        return {"code": None, "order": order, "errors": errors, "failed": failed, "steps": steps}
    cons = consumers(deps)

    def continues(i):
        n = nodes[i]
        x = n.get("input")
        if x is None or x not in nodes or nodes[x]["type"] == "dataset":
            return False
        if nodes[x]["type"] == "code" or n["type"] == "code":
            return False
        if nodes[x].get("name"):
            return False
        c = cons[x]
        return len(c["id"]) == 1 and c["id"][0] == i and c["via"][0] == "pipe" and graph.get("result") != x

    chain_of: dict[str, int] = {}
    chains: list[list[str]] = []
    for i in order:
        if i in failed:
            continue
        if continues(i) and nodes[i]["input"] in chain_of:
            k = chain_of[nodes[i]["input"]]
            chains[k].append(i)
        else:
            k = len(chains)
            chains.append([i])
        chain_of[i] = k
    taken = []
    for n in nodes.values():
        taken += node_defines(n)
        if n.get("dataset"):
            taken.append(n["dataset"])
    taken = list(dict.fromkeys(taken))
    chain_var = [""] * len(chains)
    for k, members in enumerate(chains):
        first = nodes[members[0]]
        if first["type"] == "dataset":
            chain_var[k] = first["dataset"]
            continue
        if first["type"] == "code":
            continue
        named = [nodes[m]["name"] for m in reversed(members) if nodes[m].get("name")]
        if named:
            chain_var[k] = named[0]
        else:
            base = auto_name(members[0], nodes)
            v, j = base, 1
            while v in taken:
                j += 1
                v = f"{base}_{j}"
            taken.append(v)
            chain_var[k] = v
    var = lambda i: chain_var[chain_of[i]]
    statements = []
    for k, members in enumerate(chains):
        first = nodes[members[0]]
        if first["type"] == "dataset":
            continue
        notes = [nodes[m]["note"] for m in members if nodes[m].get("note")]
        comment = "\n".join("# " + ln for t in notes for ln in strwrap(t, width - 2)) if notes else None
        if first["type"] == "code":
            body = [fmt(e, width) for e in parse(first["code"]).exprs]
            body = "\n".join(body)
        else:
            value = None
            for m in members:
                n = nodes[m]
                has_input = n.get("input") is not None
                if value is None and has_input:
                    value = Sym(var(n["input"]))
                if n.get("off") and has_input:
                    continue
                value = node_expr(n, var, input=value)
            body = fmt(Call(Sym("<-"), [Arg(None, Sym(chain_var[k])), Arg(None, value)]), width)
        statements.append("\n".join([x for x in (comment, body) if x is not None]))
    pk = graph_packages(graph, registry)
    head = "\n".join([f"library({p})" for p in pk] + [""]) if pk else None
    code = "\n".join([x for x in (head, "\n\n".join(statements)) if x is not None])
    return {"code": code, "order": order, "failed": failed, "errors": errors,
            "vars": {i: var(i) for i in order if i in chain_of},
            "chains": [{"var": chain_var[k], "members": m} for k, m in enumerate(chains)]}


# ---- graphs from the browser, code pasted into the canvas ---------------------------------------------


def graph_from_json(txt) -> dict:
    """A graph sent by the browser, with R's types back (graph_from_json()):
    nodes without an id dropped, "" is no name, a wire to nothing is an
    argument without value, the canvas's layout (x, y) left out."""
    import json as _json
    g = _json.loads(txt) if isinstance(txt, (str, bytes)) else dict(txt)
    pk = g.get("packages") or []
    out = {"version": int(g.get("version") or 1), "packages": [pk] if isinstance(pk, str) else list(pk),
           "result": g.get("result") or None, "template": g.get("template"), "title": g.get("title"), "rev": g.get("rev"),
           "nodes": []}
    for n in g.get("nodes") or []:
        if not isinstance(n, dict) or not n.get("id"):
            continue
        m = {k: v for k, v in n.items() if k not in ("x", "y")}
        if not m.get("name"):
            m.pop("name", None)
        if "args" in m:
            m["args"] = [({"name": a.get("name") or "", "ref": a["ref"]} if a.get("ref") else
                          {"name": a.get("name") or "", "value": a.get("value")}) for a in m.get("args") or []]
        if not m.get("off"):
            m.pop("off", None)
        out["nodes"].append(_clean(m))
    return {k: v for k, v in out.items() if v is not None or k == "result"}


def code_graph(code: str, datasets=None) -> dict:
    """R code pasted into the canvas: its graph, or {error} saying what is wrong."""
    if not str(code or "").strip():
        return {"error": "There is no R code to read: paste or write some."}
    try:
        g = graph_from_code(code, datasets=(set(dataset_labels()) | set(datasets or [])) if datasets is not None else None)
    except ParseError as e:
        return {"error": f"This is not R code Zeal can read: {e}".replace("(line ", "(Line ")}
    if not g["nodes"]:
        return {"error": "There is no R code to read: paste or write some."}
    return g
