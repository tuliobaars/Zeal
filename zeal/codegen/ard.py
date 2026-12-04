# SPDX-License-Identifier: MIT
"""The canvas as an Analysis Results Dataset: R v2.0, {cards} + {gtsummary}.

A port of Gen 4's R/blocks_ard.R (cards()): the data preparation
is kept as the canvas's R code; a table layout and Build table become one
{cards} call per analysis, bound into one ARD, and a {gtsummary} display
table made from it; listings and plots stay R code; whatever has no {cards}
translation is a TODO with its R code. Checked byte for byte against the
R v2.0 cards R wrote for the 139 templates (tests/test_codegen.py).
"""
from __future__ import annotations

import re

from ..r import parse, parse_one, text
from ..r.ast import MISSING, Arg, Call, Const, Sym, all_names
from ..r.graph import compile_r, flatten_chain, fmt, is_simple_call, node_defines, node_expr, strwrap, arg_name
from ..r.parse import ParseError
from ..r.values import RVec, r_format, try_evaluate
from . import common as C
from .rnames import R_KNOWN

CARDS_FNS = {
    "ard_stack", "ard_stack_hierarchical", "ard_stack_hierarchical_count", "ard_summary", "ard_tabulate",
    "ard_tabulate_value", "ard_tabulate_rows", "ard_hierarchical", "ard_hierarchical_count", "ard_total_n",
    "ard_attributes", "ard_missing", "ard_mvsummary", "ard_complex", "ard_pairwise", "ard_strata",
    "ard_identity", "ard_formals", "ard_continuous", "ard_categorical", "ard_dichotomous",
    "bind_ard", "sort_ard_hierarchical", "filter_ard_hierarchical",
}


class TranslateError(Exception):
    pass


class Ctx:
    pass


# ---- native canvases ----------------------------------------------------------------------------


def _texts_of(n):
    t = n.get("type") or ""
    if t == "call":
        return [n["fn"]] + [a.get("value") or "" for a in n.get("args", [])]
    if t in ("expr", "code"):
        return [n["code"]]
    return []


def _names_in(code):
    try:
        es = parse(code).exprs
    except ParseError:
        return []
    out = []
    for e in es:
        out += all_names(e)
    return out


def is_native(graph) -> bool:
    fns = set()
    for n in graph["nodes"]:
        for tx in _texts_of(n):
            fns |= {re.sub(r"^.*::", "", x) for x in _names_in(tx)}
    return bool(fns & CARDS_FNS) and not (fns & {"basic_table", "build_table", "split_cols_by", "analyze_vars"})


def is_display_expr(e) -> bool:
    return any(re.search(r"^(tbl_ard_|tbl_stack$|tbl_merge$|modify_|as_gt$|gtsummary$)", x) for x in all_names(e))


def native(graph, comp):
    nodes = {n["id"]: n for n in graph["nodes"]}

    def kind(ch):
        words = []
        for m in ch["members"]:
            try:
                e = node_expr(nodes[m], lambda i: i)
                words += all_names(e)
            except Exception:
                pass
        fns = [re.sub(r"^.*::", "", w) for w in words]
        if any(re.search(r"^(tbl_ard_|tbl_stack$|tbl_merge$|modify_|as_gt$)", f) for f in fns):
            return "display"
        if any(f in CARDS_FNS for f in fns):
            return "ard"
        return "other"

    kinds = [kind(ch) for ch in comp["chains"]]
    vars_ = [ch["var"] for ch in comp["chains"]]
    ards = [v for v, k in zip(vars_, kinds) if k == "ard" and v.startswith("ard_")]
    displays = [v for v, k in zip(vars_, kinds) if k == "display"]
    main = "ard_result" if "ard_result" in ards else (ards[-1] if ards else None)
    tables = []
    if main is not None:
        tables = ([{"var": d, "ard": main, "tbl": d, "todo": 0} for d in displays] if displays
                  else [{"var": main, "ard": main, "tbl": None, "todo": 0}])
    title = graph.get("title") or "Untitled canvas"
    head = [f"# Zeal canvas{': ' + graph['template'] if graph.get('template') else ''} \u00b7 {title}",
            "# Written with {cards} (the ARD: every statistic, one row each) and",
            "# {gtsummary} (the display table, made from the ARD).", ""]
    return {"code": "\n".join(head + [comp["code"]]) + "\n", "tables": tables, "todo": 0, "native": True}


# ---- helpers ---------------------------------------------------------------------------------------


def _fn(n):
    return re.sub(r"^.*::", "", n.get("fn") or "")


def _var(i, ctx):
    n = ctx.nodes.get(i)
    if n is None:
        return i
    if n["type"] == "dataset":
        return n["dataset"]
    ch = ctx.chain_of.get(i)
    return ch["var"] if ch is not None and ch["var"] else i


def _name(base, ctx):
    v, k = base, 1
    while v in ctx.taken:
        k += 1
        v = f"{base}_{k}"
    ctx.taken.append(v)
    return v


def _eval_code(code, ctx):
    try:
        e = parse_one(code)
    except ParseError:
        return None
    return try_evaluate(e, ctx.consts)


def _value(a, ctx):
    if a is None:
        return None
    if a.get("ref") is not None:
        return ctx.const_of.get(a["ref"])
    if a.get("code") is not None:
        return _eval_code(a["code"], ctx)
    return None


def _arg(a, name):
    if name in a["named"]:
        return a["named"][name]
    for d in a["dots"]:
        if d.get("name") == name:
            return d
    return None


def _constants(chains, ctx):
    ctx.consts = {}
    ctx.const_of = {}
    for ch in chains:
        if len(ch["members"]) != 1 or not ch["var"]:
            continue
        n = ctx.nodes[ch["members"][0]]
        if n["type"] != "call" or _fn(n) not in ("c", "list", "setNames") or n.get("input") is not None:
            continue
        if any(a.get("ref") is not None for a in n.get("args", [])):
            continue
        try:
            v = try_evaluate(node_expr(n, lambda i: i), ctx.consts)
        except ParseError:
            v = None
        if v is None:
            continue
        ctx.consts[ch["var"]] = v
        ctx.const_of[n["id"]] = v


def fmt_ard(e, width=80, indent=0, col=None):
    """ard_format(): format() plus formulas as `lhs ~ rhs` and c() of
    plain values packed on as few lines as fit."""
    if col is None:
        col = indent
    one = text(e)
    if "\n" not in one and col + len(one) <= width:
        return one
    pad = lambda k: " " * k
    if isinstance(e, Call) and len(e.args) == 2 and e.fname == "<-" and isinstance(e.args[0].value, Sym):
        lhs = text(e.args[0].value) + " <- "
        return lhs + fmt_ard(e.args[1].value, width, indent, col + len(lhs))
    head, steps = flatten_chain(e)
    if steps:
        out = fmt_ard(head, width, indent, col)
        for op, x in steps:
            out += f" {op}\n" + pad(indent + 2) + fmt_ard(x, width, indent + 2)
        return out
    if isinstance(e, Call) and e.fname == "~" and len(e.args) == 2:
        lhs = text(e.args[0].value) + " ~ "
        return lhs + fmt_ard(e.args[1].value, width, indent, col + len(lhs))
    if (isinstance(e, Call) and e.fname == "c" and e.args and all(a.name is None for a in e.args)
            and all(isinstance(a.value, Sym) or (isinstance(a.value, Const) and a.value.kind != "null") for a in e.args)):
        items = [text(a.value) for a in e.args]
        lines, cur = [], ""
        for i, it in enumerate(items):
            piece = it + ("," if i < len(items) - 1 else "")
            if cur and indent + 2 + len(cur) + 1 + len(piece) > width:
                lines.append(cur)
                cur = piece
            else:
                cur = f"{cur} {piece}" if cur else piece
        lines.append(cur)
        return "c(\n" + "\n".join(pad(indent + 2) + ln for ln in lines) + "\n" + pad(indent) + ")"
    if is_simple_call(e) and e.args:
        items = []
        for a in e.args:
            prefix = arg_name(a.name) + " = " if a.name else ""
            v = "" if a.value is MISSING else fmt_ard(a.value, width, indent + 2, indent + 2 + len(prefix))
            items.append(prefix + v)
        return text(e.fn) + "(\n" + ",\n".join(pad(indent + 2) + it for it in items) + "\n" + pad(indent) + ")"
    return fmt(e, width, indent, col)


def _assign(name, value, ctx):
    return fmt_ard(Call(Sym("<-"), [Arg(None, Sym(name)), Arg(None, value)]), ctx.width)


def _comment(txt, ctx):
    return ["# " + ln for ln in strwrap(txt, ctx.width - 2)]


def _todo(what, r_code=None):
    out = ["# TODO: " + what]
    if r_code:
        code = "\n".join(r_code) if isinstance(r_code, list) else r_code
        out += ["#   R: " + ln for ln in code.split("\n")]
    return out


def _call_code(n, ctx=None):
    parts = []
    for x in n.get("args", []):
        value = x.get("value")
        if value is None:
            value = (_var(x["ref"], ctx) if ctx is not None else x["ref"]) if x.get("ref") is not None else ""
        parts.append((x["name"] + " = " if x.get("name") else "") + value)
    return f"{n['fn']}({', '.join(parts)})"


def _r_code(ch, ctx):
    try:
        return _r_chain(ch, ctx, rewrite=False, note=False)
    except Exception:
        return [ch["var"]]


REWRITES = {"df_explicit_na": "tern::df_explicit_na", "var_relabel": "formatters::var_relabel"}


def _r_chain(ch, ctx, rewrite=True, note=True):
    nodes = ctx.nodes
    members = ch["members"]
    first = nodes[members[0]]
    notes = [nodes[m]["note"] for m in members if nodes[m].get("note")] if note else []
    comment = _comment(" ".join(notes), ctx) if notes else []
    if first["type"] == "code":
        exprs = parse(first["code"]).exprs
        for e in exprs:
            ctx.kept += C.fun_names(e)
        return comment + [fmt(e, ctx.width) for e in exprs]
    value = None
    for m in members:
        n = dict(nodes[m])
        has_input = n.get("input") is not None
        if value is None and has_input:
            value = Sym(_var(n["input"], ctx))
        if n.get("off") and has_input:
            continue
        if rewrite and n["type"] == "call":
            if n["fn"] in REWRITES:
                n["fn"] = REWRITES[n["fn"]]
            inner = []
            for x in n.get("args", []):
                if x.get("value") is not None:
                    try:
                        inner += C.fun_names(parse_one(x["value"]))
                    except ParseError:
                        pass
            ctx.kept += [n["fn"]] + inner
        if rewrite and n["type"] == "expr":
            try:
                ctx.kept += C.fun_names(parse_one(n["code"]))
            except ParseError:
                pass
        value = node_expr(n, lambda i: _var(i, ctx), input=value)
    return comment + [fmt(Call(Sym("<-"), [Arg(None, Sym(ch["var"])), Arg(None, value)]), ctx.width)]


def _chain(ch, ctx):
    nodes = ctx.nodes
    members = [m for m in ch["members"] if not nodes[m].get("off") or nodes[m].get("input") is None]
    first = nodes[ch["members"][0]]
    if first["type"] != "call":
        return _r_chain(ch, ctx)
    fns = [_fn(nodes[m]) for m in members]
    if fns[0] == "basic_table":
        if "build_table" not in fns:
            ctx.layouts[ch["var"]] = layout(members, ctx)
            return _comment("%s: a table layout (%s); its statistics are computed with the table that uses it." % (
                ch["var"], ctx.layouts[ch["var"]]["what"]), ctx)
        k = fns.index("build_table")
        spec = layout(members[:k], ctx)
        return table(nodes[members[k]], spec, ch, members[k + 1:], ctx)
    if fns[0] == "build_table":
        return table(first, None, ch, members[1:], ctx)
    if "as_listing" in fns:
        k = fns.index("as_listing")
        n = nodes[members[k]]
        a = C.match_args(n, ctx.registry)
        df = a["named"].get("df")
        data = "the rows above it" if k > 0 else (_var(df["ref"], ctx) if df is not None and df.get("ref") is not None else "its data")
        return ((_r_chain({"var": ch["var"], "members": members[:k]}, ctx) if k > 0 else [])
                + _comment("%s: a listing of %s. A listing shows rows, not statistics: there is no ARD to compute (the rows are the result)." % (ch["var"], data), ctx))
    return _r_chain(ch, ctx)


def packages(graph, ctx):
    kept = [k for k in dict.fromkeys(ctx.kept) if "::" not in k]
    own_pk = graph.get("packages") or []
    own_pk = [own_pk] if isinstance(own_pk, str) else list(own_pk)
    own = [p for p in own_pk if p not in ("tern", "rtables", "rlistings", "dplyr")]
    reg_pkgs = [ctx.registry[f].get("pkg") for f in kept if f in ctx.registry]
    if "ggplot2" in reg_pkgs and "ggplot2" not in own:
        own.append("ggplot2")
    known = {f for f, b in ctx.registry.items() if b.get("pkg") in (None, "ggplot2")} | R_KNOWN["base"] | R_KNOWN["dplyr"] | \
        R_KNOWN["stats"] | R_KNOWN["utils"] | R_KNOWN["tidyr"] | (R_KNOWN["ggplot2"] if "ggplot2" in own else set())
    unknown = [f for f in kept if f not in known]
    if unknown and any(p in own_pk for p in ("tern", "rtables")) and "tern" not in own:
        own.append("tern")
    return list(dict.fromkeys(["dplyr"] + own))


# ---- layouts -----------------------------------------------------------------------------------------


def _is_true(v):
    return isinstance(v, RVec) and v.kind == "lgl" and len(v) == 1 and v.values[0] is True


def layout(members, ctx):
    spec = {"cols": [], "col_filters": {}, "overall": None, "colcounts": False, "title": None, "rows": [],
            "row_filters": {}, "row_labels": {}, "colvars": [], "colvar_labels": None, "analyses": [], "todo": []}
    for m in members:
        n = ctx.nodes[m]
        if n.get("off"):
            continue
        fn = _fn(n)
        a = C.match_args(n, ctx.registry)
        val = lambda name: _value(_arg(a, name), ctx)

        def strs(name):
            v = val(name)
            return v.strings() if isinstance(v, RVec) and v.kind == "chr" else None

        def first_str(name):
            s = strs(name)
            return s[0] if s else None

        def add(type_, **kw):
            spec["analyses"].append(dict({"type": type_, "rows": list(spec["rows"]), "row_filters": dict(spec["row_filters"]), "node": m}, **kw))

        if fn == "basic_table":
            spec["colcounts"] = _is_true(val("show_colcounts"))
            spec["title"] = first_str("title")
        elif fn == "split_cols_by":
            v = first_str("var")
            if v is None:
                spec["todo"].append(_call_code(n, ctx))
            if v is not None:
                spec["cols"].append(v)
            f = split_filter(v, _arg(a, "split_fun"), ctx)
            if f is False:
                spec["todo"].append(_call_code(n, ctx))
            elif f is not None:
                spec["col_filters"][v] = f
        elif fn == "add_overall_col":
            spec["overall"] = first_str("label") or "All Patients"
        elif fn == "split_rows_by":
            v = first_str("var")
            if v is None:
                spec["todo"].append(_call_code(n, ctx))
            else:
                spec["rows"].append(v)
                f = split_filter(v, _arg(a, "split_fun"), ctx)
                if f is False:
                    spec["todo"].append(_call_code(n, ctx))
                elif f is not None:
                    spec["row_filters"][v] = f
                lab = first_str("split_label")
                if lab is not None:
                    spec["row_labels"][v] = lab
        elif fn == "split_cols_by_multivar":
            spec["colvars"] = strs("vars") or []
            spec["colvar_labels"] = strs("varlabels")
        elif fn == "summarize_colvars":
            add("describe", vars=spec["colvars"], labels=None, stats=strs(".stats"), stat_labels=val(".labels"), numeric=True)
        elif fn in ("append_topleft", "add_rowcounts", "add_colcounts"):
            pass
        elif fn == "summarize_num_patients":
            stats = strs(".stats") or ["unique", "nonunique", "unique_count"]
            labels = val(".labels")
            add("patients", id=first_str("var") or "USUBJID", unique=any(s in stats for s in ("unique", "unique_count")),
                nonunique="nonunique" in stats,
                labels=dict(zip(labels.names or [], labels.strings())) if isinstance(labels, RVec) and labels.kind == "chr" else {})
        elif fn == "summarize_row_groups":
            add("patients", id="USUBJID", unique=True, nonunique=False, labels={})
        elif fn == "count_occurrences":
            vars_ = strs("vars") or []
            labels = strs("var_labels") or []
            for i, v in enumerate(vars_):
                add("occurrences", var=v, id=first_str("id") or "USUBJID", label=labels[i] if len(labels) > i else None)
            if not vars_:
                spec["todo"].append(_call_code(n, ctx))
        elif fn == "count_patients_with_flags":
            flags = strs("flag_variables")
            if not flags:
                spec["todo"].append(_call_code(n, ctx))
            else:
                fl = strs("flag_labels")
                add("flags", id=first_str("var") or "USUBJID", flags=flags,
                    labels=dict(zip(flags, fl)) if fl is not None and len(fl) == len(flags) else None,
                    heading=first_str("var_labels"))
        elif fn in ("analyze_vars", "analyze_vars_in_cols"):
            vars_ = strs("vars")
            if not vars_:
                spec["todo"].append(_call_code(n, ctx))
            else:
                labels = val("var_labels")
                labels = dict(zip(vars_, labels.strings())) if isinstance(labels, RVec) and labels.kind == "chr" and len(labels) == len(vars_) else None
                add("describe", vars=vars_, labels=labels, stats=strs(".stats"), stat_labels=val(".labels"),
                    numeric=fn == "analyze_vars_in_cols", denom=first_str("denom"))
        elif fn in ("count_occurrences_by_grade", "summarize_occurrences_by_grade"):
            g = first_str("var")
            if g is None:
                spec["todo"].append(_call_code(n, ctx))
            else:
                groups = val("grade_groups")
                add("grade", var=g, id=first_str("id") or "USUBJID",
                    groups=groups if isinstance(groups, RVec) and groups.kind == "list" and len(groups) and groups.names else None)
        elif fn == "count_abnormal":
            v = first_str("var")
            abn = val("abnormal")
            if v is None or not (isinstance(abn, RVec) and abn.kind == "list" and abn.names):
                spec["todo"].append(_call_code(n, ctx))
            else:
                add("abnormal", var=v, abnormal=abn, id="USUBJID", baseline="BNRIND", exclude_base=_is_true(val("exclude_base_abn")))
        else:
            add("todo", code=_call_code(n, ctx), fn=n["fn"])
    parts = []
    if spec["cols"]:
        parts.append("columns by " + " > ".join(spec["cols"]))
    if spec["overall"] is not None:
        parts.append('a total column ("%s")' % spec["overall"])
    if spec["rows"]:
        parts.append("rows by " + " > ".join(spec["rows"]))
    spec["what"] = ", ".join(parts) or "one column"
    return spec


def split_filter(var, split_fun, ctx):
    """None (all rows), a condition, or False (no translation)."""
    if split_fun is None or var is None:
        return None
    e = None
    if split_fun.get("code") is not None:
        try:
            e = parse_one(split_fun["code"])
        except ParseError:
            e = None
    if e is None:
        return False
    if isinstance(e, Sym) and e.name in ("drop_split_levels", "rtables::drop_split_levels"):
        return None
    if isinstance(e, Call):
        f = re.sub(r"^.*::", "", text(e.fn))
        lv = try_evaluate(e.args[0].value, ctx.consts) if e.args else None
        if f in ("keep_split_levels", "remove_split_levels") and isinstance(lv, RVec) and lv.kind == "chr":
            test = Call(Sym("%in%"), [Arg(None, Sym(var)), Arg(None, C.strings_expr(lv.strings()))])
            return test if f == "keep_split_levels" else Call(Sym("!"), [Arg(None, test)])
    return False


def data_expr(data, filters):
    fs = [f for f in filters if f is not None]
    if not fs:
        return data
    return C.pipe(data, Call(parse_one("dplyr::filter"), [Arg(None, f) for f in fs]))


# ---- tables -----------------------------------------------------------------------------------------


def table(n, spec, ch, tail, ctx):
    a = C.match_args(n, ctx.registry)
    lyt = a["named"].get("lyt") or {}
    df = a["named"].get("df") or {}
    if spec is None:
        lyt_id = lyt.get("ref") or n.get("input")
        lch = ctx.chain_of.get(lyt_id) if lyt_id is not None else None
        spec = ctx.layouts.get(lch["var"]) if lch is not None else None
    if spec is None or (df.get("ref") is None and df.get("code") is None):
        ctx.todo += 1
        return _todo("a table whose layout or rows are not blocks", _r_code(ch, ctx))
    df_expr = Sym(_var(df["ref"], ctx)) if df.get("ref") is not None else parse_one(df["code"])
    alt = a["named"].get("alt_counts_df") or {}
    n_expr = Sym(_var(alt["ref"], ctx)) if alt.get("ref") is not None else (parse_one(alt["code"]) if alt.get("code") is not None else df_expr)
    df_name, n_name = text(df_expr), text(n_expr)
    base = ch["var"]
    t = {"var": base, "ard": _name("ard_" + base, ctx), "tbl": _name("tbl_" + base, ctx), "df": df_name, "n": n_name,
         "df_id": df.get("ref"), "cols": spec["cols"], "overall": spec["overall"], "col_filters": spec["col_filters"], "todo": 0}
    t["df_expr"] = data_expr(df_expr, list(spec["col_filters"].values()))
    t["n_expr"] = data_expr(n_expr, list(spec["col_filters"].values()))
    t["by"] = C.cols_expr(spec["cols"]) if spec["cols"] else None
    want_n = len(spec["cols"]) > 0
    tailed = tail_(sections(spec, t, ctx), tail, ctx)
    secs = tailed["sections"]
    out = ["# ---- %s: the table as an ARD %s" % (base, "-" * max(3, ctx.width - 27 - len(base)))]
    out += _comment("%s: %s; the rows of %s%s." % (base, spec["what"], df_name,
                                                  ", the column counts (N) of %s" % n_name if df_name != n_name else ""), ctx)
    if spec["title"] is not None:
        out += _comment("Title: %s" % spec["title"], ctx)
    for x in spec["todo"] + tailed["todo"]:
        out += _todo("a table step without a {cards} translation", x)
        t["todo"] += 1
    vars_ = []
    n_var = None
    if want_n:
        n_var = _name(t["ard"] + "_n", ctx)
        n_call = C.r_call("cards::ard_tabulate", t["n_expr"], variables=t["by"])
        if spec["overall"] is not None:
            n_call = C.r_call("cards::bind_ard", n_call, C.r_call("cards::ard_total_n", t["n_expr"]))
        out += _comment("Column counts (N): the rows of %s per %s%s." % (n_name, " and ".join(spec["cols"]),
                                                                         ", and in all" if spec["overall"] is not None else ""), ctx)
        out += [_assign(n_var, n_call, ctx)]
        vars_.append(n_var)
    k = 0
    for i, s in enumerate(secs):
        if s["kind"] == "todo":
            out += _todo(s["what"], s.get("code"))
            t["todo"] += 1
            continue
        k += 1
        s["var"] = _name("%s_%d" % (t["ard"], k), ctx)
        out += _comment(s["what"], ctx) + (_comment(s["note"], ctx) if s.get("note") else []) + [_assign(s["var"], s["expr"], ctx)]
        vars_.append(s["var"])
        if s.get("partial"):
            t["todo"] += 1
    ctx.todo += t["todo"]
    if not vars_:
        out += _comment("Nothing in this table has a {cards} translation yet.", ctx)
    else:
        out += [""] + _comment("The ARD of %s: every statistic, one row each." % base, ctx)
        value = Sym(vars_[0]) if len(vars_) == 1 else Call(parse_one("cards::bind_ard"), [Arg(None, Sym(v)) for v in vars_])
        out += [_assign(t["ard"], value, ctx)]
        out += display(secs, t, n_var, ctx)
    t["sections"] = [{k: s.get(k) for k in ("kind", "what", "var")} for s in secs]
    ctx.tables.append(t)
    return out


def sections(spec, t, ctx):
    an = spec["analyses"]
    secs = []
    key_of = lambda *xs: "\u0001".join(str(x) for x in _flat(xs))

    def find(key):
        for j, s in enumerate(secs):
            if s.get("key") == key:
                return j
        return None

    def hier_for(i):
        rows = an[i]["rows"]
        for j in range(len(an)):
            if j < i or an[j]["type"] != "occurrences":
                continue
            h = an[j]["rows"] + [an[j]["var"]]
            if len(h) > len(rows) and h[:len(rows)] == rows:
                return {"h": h, "filters": an[j]["row_filters"], "id": an[j]["id"]}
        return None

    for i, x in enumerate(an):
        if x["type"] == "occurrences":
            h = x["rows"] + [x["var"]]
            key = key_of("hier", h)
            if find(key) is None:
                labels = {r: spec["row_labels"][r] for r in x["rows"] if r in spec["row_labels"]}
                if x.get("label") is not None:
                    labels[x["var"]] = x["label"]
                secs.append({"kind": "hier", "key": key, "h": h, "filters": x["row_filters"], "id": x["id"], "over": False, "labels": labels})
            continue
        if x["type"] == "patients":
            target = hier_for(i)
            if x.get("unique"):
                if target is not None:
                    key = key_of("hier", target["h"])
                    j = find(key)
                    if j is None:
                        secs.append({"kind": "hier", "key": key, "h": target["h"], "filters": target["filters"], "id": x["id"], "over": False,
                                     "labels": {r: spec["row_labels"][r] for r in target["h"] if r in spec["row_labels"]}})
                        j = len(secs) - 1
                    if not x["rows"]:
                        secs[j]["over"] = True
                        lab = (x.get("labels") or {}).get("unique")
                        secs[j]["over_label"] = lab if lab is not None else secs[j].get("over_label")
                elif x["rows"]:
                    key = key_of("hier", x["rows"])
                    if find(key) is None:
                        secs.append({"kind": "hier", "key": key, "h": x["rows"], "filters": x["row_filters"], "id": x["id"], "over": False,
                                     "labels": {r: spec["row_labels"][r] for r in x["rows"] if r in spec["row_labels"]}})
                else:
                    secs.append({"kind": "any", "key": key_of("any", i + 1), "id": x["id"], "label": (x.get("labels") or {}).get("unique")})
            if x.get("nonunique"):
                base = target["h"] if target is not None else x["rows"]
                key = key_of("records", base[0] if base else "")
                j = find(key)
                if j is None:
                    secs.append({"kind": "records", "key": key, "base": base, "depths": [len(x["rows"])],
                                 "filters": target["filters"] if target is not None else x["row_filters"],
                                 "label": (x.get("labels") or {}).get("nonunique")})
                else:
                    secs[j]["depths"].append(len(x["rows"]))
            continue
        s = {k: v for k, v in x.items() if k != "type"}
        s["kind"] = x["type"]
        s["key"] = key_of(x["type"], i + 1)
        secs.append(s)
    return [section(s, t, ctx) for s in secs]


def _flat(xs):
    out = []
    for x in xs:
        if isinstance(x, (list, tuple)):
            out += _flat(x)
        else:
            out.append(x)
    return out


EVERYTHING_TRUE = "everything() ~ TRUE"


def section(s, t, ctx):
    by = t["by"]
    overall = t["overall"] is not None and by is not None

    def stacked(calls, attributes=False):
        if len(calls) == 1 and not overall and not attributes:
            cl = calls[0]
            if by is None:
                return cl
            args = list(cl.args)
            at = next((k + 1 for k, a in enumerate(args) if a.name == "variables"), 0)
            args = args[:at] + [Arg("by", by)] + args[at:]
            return Call(cl.fn, args)
        opts = [(".by", by), (".overall", True if overall else None), (".attributes", True if attributes else None),
                (".by_stats", False if by is not None else None)]
        return Call(parse_one("cards::ard_stack"), [Arg(None, c) for c in calls] + [Arg(k, C.as_expr(v)) for k, v in opts if v is not None])

    strata = lambda rows: C.cols_expr(rows) if rows else None
    et = lambda: parse_one(EVERYTHING_TRUE)
    data_for = lambda filters: data_expr(t["df_expr"], list(filters.values()) if isinstance(filters, dict) else filters)
    k = s["kind"]
    if k == "hier":
        s["what"] = "Patients with at least one record%s by %s (each patient counted once per row; N: %s)." % (
            ", in all and" if s.get("over") else ",", " > ".join(s["h"]), t["n"])
        s["expr"] = C.r_call_items("cards::ard_stack_hierarchical", [
            (None, data_for(s["filters"])), ("variables", C.cols_expr(s["h"])), ("by", by), ("id", Sym(s["id"])),
            ("denominator", t["n_expr"]), ("overall", True if overall else None), ("over_variables", True if s.get("over") else None),
            ("by_stats", False if by is not None else None)])
    elif k == "records":
        depths = sorted(set(s["depths"]))
        depths = [d for d in depths if d <= len(s["base"])]
        where = ["in all" if d == 0 else "by " + " > ".join(s["base"][:d]) for d in depths]
        s["what"] = "Number of records (%s)." % ", ".join(where)
        calls = [C.r_call_items("cards::ard_tabulate_rows", [("strata", C.cols_expr(s["base"][:d]) if d > 0 else None)]) for d in depths]
        s["expr"] = C.pipe(data_for(s["filters"]), stacked(calls))
    elif k == "any":
        s["what"] = "Patients with at least one record (one row per patient; N: %s)." % t["n"]
        distinct = Call(parse_one("dplyr::distinct"), [Arg(None, Sym(v)) for v in [s["id"]] + t["cols"]])
        steps = [distinct, C.r_call_items("dplyr::mutate", [("..any_record..", True)]),
                 stacked([C.r_call_items("cards::ard_tabulate_value", [("variables", Sym("..any_record..")), ("value", et()),
                                                                       ("denominator", t["n_expr"])])])]
        e = t["df_expr"]
        for st in steps:
            e = C.pipe(e, st)
        s["expr"] = e
    elif k == "flags":
        s["what"] = "Patients with at least one record where the flag is TRUE (one row per patient; N: %s): %s." % (t["n"], ", ".join(s["flags"]))
        flags = C.cols_expr(s["flags"])
        per_patient = C.r_call_items("dplyr::summarise", [
            (None, C.r_call("dplyr::across", flags, parse_one("~any(.x, na.rm = TRUE)"))),
            (".by", C.cols_expr([s["id"]] + t["cols"] + s["rows"]))])
        counts = C.pipe(C.pipe(data_for(s["row_filters"]), per_patient), stacked([C.r_call_items("cards::ard_tabulate_value", [
            ("variables", flags), ("strata", strata(s["rows"])), ("value", et()), ("denominator", t["n_expr"])])]))
        s["expr"] = C.r_call("cards::bind_ard", counts, C.r_call("cards::ard_attributes", t["df_expr"], variables=flags))
    elif k == "describe":
        st = stats(s.get("stats"))
        vars_ = s["vars"]
        types = columns(t["df_id"] or "", ctx)
        typed = bool(s.get("numeric")) or types is not None
        if s.get("numeric"):
            num = list(vars_)
        elif typed:
            num = [v for v in vars_ if v in types and types[v] in ("num", "int")]
        else:
            num = list(vars_)
        cat = [] if s.get("numeric") else ([v for v in vars_ if v not in num] if typed else list(vars_))

        def pick(v, numeric):
            if typed:
                return C.cols_expr(v)
            return Call(Sym("&"), [Arg(None, C.cols_expr(v)), Arg(None, parse_one("where(is.numeric)" if numeric else "!where(is.numeric)"))])

        calls = []
        if num and st["continuous"]:
            calls.append(C.r_call_items("cards::ard_summary", [("variables", pick(num, True)), ("strata", strata(s["rows"])),
                                                               ("statistic", Call(Sym("~"), [Arg(None, parse_one("everything()")), Arg(None, st["fns"])]))]))
        if cat and st["categorical"]:
            dn = s.get("denom") or "n"
            denom = None
            if dn == "N_col":
                denom = C.r_call("dplyr::select", t["n_expr"], C.cols_expr(t["cols"])) if t["cols"] else Call(Sym("nrow"), [Arg(None, t["n_expr"])])
            elif dn == "N_row":
                denom = C.r_call("dplyr::select", t["df_expr"], C.cols_expr(s["rows"])) if s["rows"] else Call(Sym("nrow"), [Arg(None, t["df_expr"])])
            statistic = None if set(st["categorical"]) == {"n", "N", "p"} else Call(Sym("~"), [Arg(None, parse_one("everything()")), Arg(None, C.strings_expr(st["categorical"]))])
            calls.append(C.r_call_items("cards::ard_tabulate", [("variables", pick(cat, False)), ("strata", strata(s["rows"])),
                                                                ("statistic", statistic), ("denominator", denom)]))
        shown = st["continuous"] + (["counts (%s)" % ", ".join(st["categorical"])] if cat else [])
        s["what"] = "Statistics of %s%s: %s." % (", ".join(vars_), " within each " + " > ".join(s["rows"]) if s["rows"] else "", ", ".join(shown))
        if st["todo"]:
            s["note"] = "Not computed (no {cards} statistic of that name yet): %s." % ", ".join(st["todo"])
            s["partial"] = True
        s["stat_list"] = st
        if not calls:
            s["kind"] = "todo"
            s["code"] = "(no statistics to compute)"
            return s
        s["expr"] = C.pipe(data_for(s["row_filters"]), stacked(calls, attributes=not s["rows"]))
    elif k == "grade":
        g = s["var"]
        s["what"] = "Patients by their worst %s%s (one row per patient; N: %s)." % (g, " within each " + " > ".join(s["rows"]) if s["rows"] else "", t["n"])
        steps = [C.r_call_items("dplyr::slice_max", [(None, Sym(g)), ("by", C.cols_expr([s["id"]] + s["rows"])), ("n", 1), ("with_ties", False)])]
        calls = [C.r_call_items("cards::ard_tabulate", [("variables", Sym(g)), ("strata", strata(s["rows"])), ("denominator", t["n_expr"])])]
        if s.get("groups") is not None:
            grp = s["groups"]
            tests = [Arg(nm, Call(Sym("%in%"), [Arg(None, Sym(g)), Arg(None, C.strings_expr(v.strings()))])) for nm, v in zip(grp.names, grp.values)]
            steps.append(Call(parse_one("dplyr::mutate"), tests))
            calls.append(C.r_call_items("cards::ard_tabulate_value", [("variables", C.cols_expr(grp.names)), ("strata", strata(s["rows"])),
                                                                      ("value", et()), ("denominator", t["n_expr"])]))
            s["what"] += " Grade groups: %s." % ", ".join(grp.names)
        e = data_for(s["row_filters"])
        for st_ in steps + [stacked(calls)]:
            e = C.pipe(e, st_)
        s["expr"] = e
    elif k == "abnormal":
        v = s["var"]
        abn = s["abnormal"]
        levels = " / ".join(abn.names)
        s["what"] = "Patients with at least one %s value of %s, among the patients with a record%s (one row per patient).%s" % (
            levels, v, " within each " + " > ".join(s["rows"]) if s["rows"] else "",
            " Patients already %s at baseline (%s) are left out of that count (NA)." % (levels, s["baseline"]) if s.get("exclude_base") else "")
        tests = []
        for nm, vals in zip(abn.names, abn.values):
            hit = Call(Sym("any"), [Arg(None, Call(Sym("%in%"), [Arg(None, Sym(v)), Arg(None, C.strings_expr(vals.strings()))]))])
            if s.get("exclude_base"):
                hit = C.r_call("dplyr::if_else", Call(Sym("any"), [Arg(None, Call(Sym("%in%"), [Arg(None, Sym(s["baseline"])), Arg(None, C.strings_expr(vals.strings()))]))]),
                               Const(None, "lgl"), hit)
            tests.append(Arg(nm, hit))
        per_patient = Call(parse_one("dplyr::summarise"), tests + [Arg(".by", C.cols_expr([s["id"]] + t["cols"] + s["rows"]))])
        s["expr"] = C.pipe(C.pipe(data_for(s["row_filters"]), per_patient), stacked([C.r_call_items("cards::ard_tabulate_value", [
            ("variables", C.cols_expr(abn.names)), ("strata", strata(s["rows"])), ("value", et())])]))
    elif k == "todo":
        s["what"] = "%s() has no {cards} translation yet ({cardx} has ARD functions for many models and tests)" % s["fn"]
    return s


STAT_MAP = {"n": ["N"], "mean_sd": ["mean", "sd"], "mean": ["mean"], "sd": ["sd"], "median": ["median"], "range": ["min", "max"],
            "min": ["min"], "max": ["max"], "quantiles": ["p25", "p75"], "iqr": ["p25", "p75"], "median_range": ["median", "min", "max"],
            "se": ["se"], "cv": ["cv"], "geom_mean": ["geom_mean"], "geom_cv": ["geom_cv"], "mean_ci": ["mean", "sd"], "sum": ["sum"]}
STAT_EXTRA = {
    "se": "function(x) stats::sd(x) / sqrt(length(x))",
    "cv": "function(x) stats::sd(x) / mean(x) * 100",
    "geom_mean": "function(x) if (length(x) && all(x > 0)) exp(mean(log(x))) else NA_real_",
    "geom_cv": "function(x) if (length(x) > 1 && all(x > 0)) sqrt(exp(stats::sd(log(x))^2) - 1) * 100 else NA_real_",
    "sum": "function(x) sum(x)",
}
BUILTIN = ["N", "mean", "sd", "median", "p25", "p75", "min", "max"]


def stats(st=None):
    """ard_stats(): tern statistics as {cards} statistics."""
    if st is None:
        st = ["n", "mean_sd", "median", "range", "count_fraction"]
    cont = list(dict.fromkeys(x for s in st if s in STAT_MAP for x in STAT_MAP[s]))
    cat = list(dict.fromkeys((["n", "N", "p"] if "count_fraction" in st else []) + (["n"] if "count" in st else [])
                             + (["n", "N", "p"] if "count_fraction_fixed_dp" in st else [])))
    todo = [s for s in st if s not in STAT_MAP and s not in ("count_fraction", "count", "count_fraction_fixed_dp")]
    others = [x for x in cont if x in STAT_EXTRA]
    builtin = [x for x in cont if x in BUILTIN]
    items = [("summaries", C.strings_expr(builtin) if builtin else parse_one("character(0)"))]
    if others:
        items.append(("other_stats", Call(Sym("list"), [Arg(x, parse_one(STAT_EXTRA[x])) for x in others])))
    return {"continuous": cont, "fns": C.r_call_items("cards::continuous_summary_fns", items), "categorical": cat, "todo": todo}


def columns(i, ctx):
    """sas_columns(): column types of a node's data, from the run's status."""
    st = ctx.status.get(i) if ctx.status else None
    sch = st.get("schema") if st else None
    if sch is None or isinstance(sch, str):
        return None
    return {c["n"]: c["t"] for c in sch}


def tail_(secs, tail, ctx):
    hier = [j for j, s in enumerate(secs) if s["kind"] == "hier"]
    sorts = {}
    filt = None
    todo = []
    for m in tail:
        n = ctx.nodes[m]
        if n.get("off"):
            continue
        fn = _fn(n)
        a = C.match_args(n, ctx.registry)
        if fn == "prune_table":
            rule = _arg(a, "prune_func") or (a["dots"][0] if a["dots"] else None)
            if rule is None:
                continue
            try:
                e = parse_one(rule.get("code") or "")
            except ParseError:
                e = None
            f = prune_filter(e, ctx)
            if f is None or not hier:
                todo.append(_call_code(n, ctx))
            else:
                filt = f
            continue
        if fn == "sort_at_path":
            pv = _value(_arg(a, "path"), ctx)
            path = [p for p in (pv.strings() if isinstance(pv, RVec) else []) if p != "*"]
            dv = _value(_arg(a, "decreasing"), ctx)
            decreasing = not (isinstance(dv, RVec) and dv.kind == "lgl" and len(dv) == 1 and dv.values[0] is False)
            if not path:
                todo.append(_call_code(n, ctx))
            for v in path:
                sorts[v] = "descending" if decreasing else "alphanumeric"
            continue
        todo.append(_call_code(n, ctx))
    for j in hier:
        h = secs[j]["h"]
        if sorts and any(v in sorts for v in h):
            how = [Call(Sym("~"), [Arg(None, Sym(v)), Arg(None, Const(sorts.get(v, "alphanumeric"), "str"))]) for v in h]
            secs[j]["expr"] = C.pipe(secs[j]["expr"], C.r_call("cards::sort_ard_hierarchical", sort=Call(Sym("list"), [Arg(None, x) for x in how])))
            secs[j]["what"] += " Sorted by the number of patients: %s." % ", ".join(v for v in h if v in sorts)
        if filt is not None:
            secs[j]["expr"] = C.pipe(secs[j]["expr"], C.r_call("cards::filter_ard_hierarchical", filt["expr"]))
            secs[j]["what"] += " " + filt["what"]
    return {"sections": secs, "todo": todo}


def prune_filter(e, ctx):
    if not (isinstance(e, Call) and re.sub(r"^.*::", "", text(e.fn)) == "keep_rows" and len(e.args) == 1):
        return None
    inner = e.args[0].value
    if not isinstance(inner, Call):
        return None
    f = re.sub(r"^.*::", "", text(inner.fn))
    args = inner.args
    at = next((a.value for a in args if a.name == "atleast"), None)
    if at is None and args:
        at = args[0].value
    x = try_evaluate(at, ctx.consts) if at is not None else None
    if not (isinstance(x, RVec) and x.is_numeric and len(x)):
        return None
    v = x.values[0]
    if f == "has_fraction_in_any_col":
        return {"expr": Call(Sym(">="), [Arg(None, Sym("p")), Arg(None, Const(v, x.kind))]),
                "what": "Only the rows with at least %s%% of the patients in some column." % r_format(100 * v)}
    if f == "has_count_in_any_col":
        return {"expr": Call(Sym(">="), [Arg(None, Sym("n")), Arg(None, Const(v, x.kind))]),
                "what": "Only the rows with at least %s patients in some column." % r_format(v)}
    return None


def display(secs, t, n_var, ctx):
    tables, notes = [], []
    single_by = len(t["cols"]) <= 1
    by = t["by"]
    overall = t["overall"] is not None and by is not None
    hier_overall = [False]

    def with_n(v):
        v = v if not isinstance(v, str) else Sym(v)
        return C.r_call("cards::bind_ard", Sym(n_var), v) if n_var is not None else v

    def labels_list(x):
        items = [(k, v) for k, v in x if isinstance(v, str) and v]
        return Call(Sym("list"), [Arg(k, Const(v, "str")) for k, v in items]) if items else None

    for s in secs:
        if s.get("var") is None:
            continue
        kd = s["kind"]
        e = None
        if kd == "hier":
            labs = ([("..ard_hierarchical_overall..", s.get("over_label") or "Patients with at least one record")] if s.get("over") else []) + list(s["labels"].items())
            if overall:
                hier_overall[0] = True
                rows = C.r_call("dplyr::filter", Sym(s["var"]), Call(Sym("%in%"), [Arg(None, Sym("group1")), Arg(None, Const(t["cols"][0], "str"))]))
            else:
                rows = Sym(s["var"])
            e = C.r_call_items("gtsummary::tbl_ard_hierarchical", [("cards", with_n(rows)), ("variables", C.cols_expr(s["h"])), ("by", by),
                                                                   ("label", labels_list(labs))])
        elif kd == "any":
            e = C.r_call_items("gtsummary::tbl_ard_summary", [("cards", with_n(s["var"])), ("by", by),
                                                              ("label", labels_list([("..any_record..", s.get("label") or "Patients with at least one record")])),
                                                              ("overall", True if overall else None)])
        elif kd == "flags":
            if not s["rows"]:
                e = C.r_call_items("gtsummary::tbl_ard_summary", [("cards", with_n(s["var"])), ("by", by),
                                                                  ("label", labels_list(list((s.get("labels") or {}).items()))),
                                                                  ("overall", True if overall else None)])
        elif kd == "describe":
            if not s["rows"]:
                st = s["stat_list"]
                cont = display_stats(st["continuous"])
                stat_arg = []
                if cont:
                    stat_arg.append(Call(Sym("~"), [Arg(None, parse_one("gtsummary::all_continuous()")), Arg(None, C.strings_expr(cont))]))
                if st["categorical"]:
                    stat_arg.append(Call(Sym("~"), [Arg(None, parse_one("gtsummary::all_categorical()")),
                                                    Arg(None, Const("{n}" if st["categorical"] == ["n"] else "{n} ({p}%)", "str"))]))
                e = C.r_call_items("gtsummary::tbl_ard_summary", [
                    ("cards", with_n(s["var"])), ("by", by),
                    ("type", parse_one('gtsummary::all_continuous() ~ "continuous2"') if len(cont) > 1 else None),
                    ("statistic", Call(Sym("list"), [Arg(None, x) for x in stat_arg]) if stat_arg else None),
                    ("label", labels_list(list((s.get("labels") or {}).items()))),
                    ("overall", True if overall else None)])
        if e is None or not single_by:
            notes.append(kd)
            continue
        tables.append(e)
    if not tables:
        return [""] + _comment("%s: no {gtsummary} display for these statistics yet (row groups, nested columns or counts by grade); the ARD above holds them all." % t["var"], ctx)
    value = tables[0] if len(tables) == 1 else C.r_call("gtsummary::tbl_stack", Call(Sym("list"), [Arg(None, x) for x in tables]))
    msg = "The display table, made from the ARD with {gtsummary}"
    if notes:
        msg += " (" + ", ".join(dict.fromkeys(notes)) + ": in the ARD only)"
    msg += "."
    if hier_overall[0]:
        msg += ' The hierarchies are shown by %s; their "%s" statistics are in the ARD.' % (t["cols"][0], t["overall"])
    return [""] + _comment(msg, ctx) + [_assign(t["tbl"], value, ctx)]


def display_stats(st):
    out = []
    if "N" in st:
        out.append("{N}")
    if "mean" in st and "sd" in st:
        out.append("{mean} ({sd})")
    elif "mean" in st:
        out.append("{mean}")
    if "median" in st:
        out.append("{median}")
    if "p25" in st and "p75" in st:
        out.append("{p25}, {p75}")
    if "min" in st and "max" in st:
        out.append("{min}, {max}")
    for x in ("se", "cv", "geom_mean", "geom_cv", "sum"):
        if x in st:
            out.append("{" + x + "}")
    return out


# ---- the translation -----------------------------------------------------------------------------


def translate(graph, status=None, width=80, reg=None):
    """cards_translate(): {code, tables, todo}."""
    reg = reg if reg is not None else C.registry()
    comp = compile_r(graph, registry=reg)
    if is_native(graph):
        return native(graph, comp)
    ctx = Ctx()
    ctx.nodes = {n["id"]: n for n in graph["nodes"]}
    ctx.status = status or {}
    ctx.width = width
    ctx.registry = reg
    ctx.chain_of = {m: ch for ch in comp["chains"] for m in ch["members"]}
    ctx.layouts = {}
    ctx.tables = []
    ctx.todo = 0
    ctx.kept = []
    taken = [ch["var"] for ch in comp["chains"]]
    for n in ctx.nodes.values():
        taken += node_defines(n)
    ctx.taken = list(dict.fromkeys(taken))
    _constants(comp["chains"], ctx)
    body = []
    for ch in comp["chains"]:
        first = ctx.nodes[ch["members"][0]]
        if first["type"] == "dataset":
            continue
        try:
            part = _chain(ch, ctx)
        except (TranslateError, KeyError, IndexError, TypeError, ValueError, AttributeError, ParseError) as e:
            ctx.todo += 1
            part = _todo("this step could not be translated (%s)" % e, _r_code(ch, ctx))
        if part:
            body += part + [""]
    title = graph.get("title") or "Untitled canvas"
    pk = packages(graph, ctx)
    head = [f"# Zeal canvas{': ' + graph['template'] if graph.get('template') else ''} \u00b7 {title}",
            "# As an Analysis Results Dataset (ARD): {cards} computes every statistic of",
            "# the tables as one row of a data frame (ard_*), {gtsummary} shows it as a",
            "# table (tbl_*). The data preparation is the canvas's own R code. The",
            "# datasets (ADSL, ADAE, ...) come from the app: \"Show R code\" gives the",
            "# code that loads them."]
    if ctx.todo > 0:
        head.append("# %d step(s) have no {cards} translation yet: see the TODO comments." % ctx.todo)
    head += ["", *[f"library({p})" for p in pk], ""]
    code = "\n".join(head + body)
    code = re.sub(r"\n+$", "\n", code)
    return {"code": code, "tables": ctx.tables, "todo": ctx.todo}


def cards_code(graph, status=None, width=80, reg=None) -> str:
    return translate(graph, status, width, reg)["code"]
