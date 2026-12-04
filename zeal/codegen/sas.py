# SPDX-License-Identifier: MIT
"""The canvas as SAS code: a port of Gen 4's R/blocks_sas.R (sas()).

A translation for SAS users, not a compiler: row-wise steps become one DATA
step, order / unique rows PROC SORT, counts, summaries and joins PROC SQL,
tables PROC SQL / MEANS with PROC TRANSPOSE + PRINT, listings PROC REPORT,
plots PROC SGPLOT / SGPANEL, Kaplan-Meier PROC LIFETEST; everything else a
TODO comment with its R code. Checked byte for byte against the SAS cards R
wrote for the 139 templates (tests/test_codegen.py).
"""
from __future__ import annotations

import math
import re

from ..r import parse, parse_one, text
from ..r.ast import MISSING, Call, Const, Func, Sym
from ..r.deparse import format_real
from ..r.graph import compile_r
from ..r.parse import ParseError
from ..r.values import RVec, r_format, try_evaluate
from ..tlg import library
from . import common as C


class Ctx:
    pass


def sas_name(x) -> str:
    x = str(x)
    return x if re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,31}$", x) else '"' + x.replace('"', '""') + '"n'


def sas_str(x) -> str:
    return '"' + str(x).replace('"', '""') + '"'


def todo(what, r_code=None):
    out = ["/* TODO: " + what]
    if r_code:
        code = "\n".join(r_code) if isinstance(r_code, list) else r_code
        # R's strsplit(): a trailing empty piece is dropped
        lines = code.split("\n")
        if lines and lines[-1] == "":
            lines = lines[:-1]
        out += ["   R: " + ln.replace("*/", "* /") for ln in lines]
    out.append("*/")
    return out


def data_of(i, ctx):
    n = ctx.nodes.get(i)
    if n is None:
        return "work._missing"
    if n["type"] == "dataset":
        return f"{ctx.libname}.{n['dataset'].lower()}"
    ch = ctx.chain_of.get(i)
    return "work." + sas_name(ch["var"] if ch is not None else i)


def r_code(ch, nodes):
    g = {"version": 1, "packages": [], "nodes": list(nodes.values())}
    try:
        code = compile_r(g)["code"]
    except Exception:
        code = ""
    blocks = code.split("\n\n")
    pat = re.compile(r"^(#[^\n]*\n)*" + re.escape(ch["var"]) + " <- ")
    hit = [b for b in blocks if pat.search(b)]
    return hit[-1] if hit else ch["var"]


def call_code(n):
    parts = []
    for x in n.get("args", []):
        v = x.get("value")
        if v is None:
            v = x.get("ref") or ""
        parts.append((x["name"] + " = " if x.get("name") else "") + v)
    return f"{n['fn']}({', '.join(parts)})"


def arg_strings(a, ctx=None):
    """Strings of an argument: "A" or c("A", "B"), or a wire to a c("A", "B") block."""
    if a is None:
        return None
    if a.get("ref") is not None and ctx is not None:
        n = ctx.nodes.get(a["ref"])
        if n and n["type"] == "call" and n["fn"] == "c":
            vals = [C.arg_expr({"code": x.get("value")}) for x in n.get("args", [])]
            if all(C.is_str(v) for v in vals):
                return [v.value for v in vals]
        return None
    e = C.arg_expr(a)
    if C.is_str(e):
        return [e.value]
    if isinstance(e, Call) and e.fname == "c" and all(C.is_str(x.value) for x in e.args):
        return [x.value.value for x in e.args]
    return None


def columns(i, ctx):
    st = ctx.status.get(i) if ctx.status else None
    sch = st.get("schema") if st else None
    if sch is None or isinstance(sch, str):
        return None
    return {c["n"]: c["t"] for c in sch}


def tmp(ctx, base):
    ctx.tmp += 1
    return f"work._{base}{ctx.tmp}"


# ---- expressions --------------------------------------------------------------------------------

BIN = {"==": "=", "!=": "ne", ">": ">", ">=": ">=", "<": "<", "<=": "<=", "&": "and", "&&": "and", "|": "or",
       "||": "or", "+": "+", "-": "-", "*": "*", "/": "/", "^": "**"}
SAME = {"abs": "abs", "sqrt": "sqrt", "exp": "exp", "log": "log", "log10": "log10", "log2": "log2", "floor": "floor",
        "ceiling": "ceil", "toupper": "upcase", "tolower": "lowcase", "trimws": "strip", "nchar": "length", "pmin": "min",
        "pmax": "max", "as.integer": "int", "coalesce": "coalesce"}


def num_text(e: Const) -> str:
    """format(e, scientific = FALSE, trim = TRUE)."""
    if e.value is None:
        return "."
    return r_format(e.value if e.kind == "num" else int(e.value), scientific=False)


def expr(e, agg=False):
    rec = lambda x: expr(x, agg)
    if isinstance(e, Sym):
        if e.name in ("T", "TRUE"):
            return "1"
        if e.name in ("F", "FALSE"):
            return "0"
        return sas_name(e.name)
    if isinstance(e, Const):
        if e.kind == "str":
            return '""' if e.value is None else sas_str(e.value)
        if e.kind == "lgl":
            return "." if e.value is None else ("1" if e.value else "0")
        if e.kind in ("num", "int"):
            return num_text(e)
        return None
    if not isinstance(e, Call):
        return None
    f = e.fn.name if isinstance(e.fn, Sym) else re.sub(r"^.*::", "", text(e.fn))
    args = [a.value for a in e.args]
    nm = [a.name or "" for a in e.args]

    def all_ok(xs):
        return None if any(x is None for x in xs) else xs

    if f == "(":
        x = rec(args[0])
        return None if x is None else f"({x})"
    if f in BIN and len(args) == 2:
        a, b = rec(args[0]), rec(args[1])
        if a is None or b is None:
            return None
        return f"{a} {BIN[f]} {b}"
    if f == "-" and len(args) == 1:
        x = rec(args[0])
        return None if x is None else "-" + x
    if f == "!" and len(args) == 1:
        inner = args[0]
        if isinstance(inner, Call) and inner.fname == "%in%":
            x = sas_in(inner, agg)
            return None if x is None else x.replace(" in (", " not in (", 1)
        if isinstance(inner, Call) and inner.fname == "is.na":
            x = rec(inner.args[0].value)
            return None if x is None else f"not missing({x})"
        x = rec(inner)
        return None if x is None else f"not ({x})"
    if f == "%in%":
        return sas_in(e, agg)
    if f == "%%":
        xs = all_ok([rec(x) for x in args])
        return None if xs is None else f"mod({xs[0]}, {xs[1]})"
    if f == "is.na":
        x = rec(args[0])
        return None if x is None else f"missing({x})"
    if f in ("ifelse", "if_else") and len(args) >= 3:
        xs = all_ok([rec(x) for x in args[:3]])
        if xs is None:
            return None
        char = C.is_str(args[1]) or C.is_str(args[2])
        return "%s(%s, %s, %s)" % ("ifc" if char else "ifn", xs[0], xs[1], xs[2])
    if f in ("paste", "paste0"):
        sep = Const("", "str") if f == "paste0" else (args[nm.index("sep")] if "sep" in nm else Const(" ", "str"))
        parts = [x for x, n_ in zip(args, nm) if n_ not in ("sep", "collapse")]
        xs = all_ok([rec(x) for x in parts])
        if xs is None or not C.is_str(sep):
            return None
        if sep.value:
            return "catx(%s, %s)" % (sas_str(sep.value), ", ".join(xs))
        return "cats(%s)" % ", ".join(xs)
    if f == "substr" and len(args) == 3:
        xs = all_ok([rec(x) for x in args])
        if xs is None:
            return None
        if C.is_num(args[1]) and C.is_num(args[2]):
            ln = float(args[2].value) - float(args[1].value) + 1
            ln = format_real(ln, 15)
        else:
            ln = f"({xs[2]}) - ({xs[1]}) + 1"
        return f"substr({xs[0]}, {xs[1]}, {ln})"
    if f == "grepl" and len(args) >= 2 and C.is_str(args[0]):
        x = rec(args[1])
        if x is None:
            return None
        flags = "i" if "ignore.case" in nm and _is_true_expr(args[nm.index("ignore.case")]) else ""
        return "prxmatch(%s, %s) > 0" % (sas_str("/" + args[0].value.replace("/", "\\/") + "/" + flags), x)
    if f in ("round", "signif") and len(args) >= 1:
        x = rec(args[0])
        digits = float(args[1].value) if len(args) > 1 and C.is_num(args[1]) else 0
        return None if x is None else "round(%s, %s)" % (x, r_format(10 ** -digits, scientific=False))
    if f in SAME:
        xs = all_ok([rec(x) for x, n_ in zip(args, nm) if n_ == ""])
        return None if xs is None else "%s(%s)" % (SAME[f], ", ".join(xs))
    if f in ("factor", "as.factor", "droplevels", "as.vector", "I", "reorder") and args:
        return rec(args[0])
    if f == "as.character":
        x = rec(args[0])
        return None if x is None else f"cats({x})"
    if f in ("as.numeric", "as.double"):
        x = rec(args[0])
        return None if x is None else f"input(cats({x}), best32.)"
    if f == "as.Date" and len(args) == 1:
        x = rec(args[0])
        return None if x is None else f"datepart({x})"
    if f == "day2month":
        x = rec(args[0])
        return None if x is None else f"({x} / 30.4375)"
    if agg:
        sql = {"mean": "mean", "sum": "sum", "min": "min", "max": "max", "sd": "std", "median": "median", "var": "var"}
        if f in sql and args:
            x = rec(args[0])
            return None if x is None else f"{sql[f]}({x})"
        if f == "n" and not args:
            return "count(*)"
        if f == "n_distinct" and len(args) == 1:
            x = rec(args[0])
            return None if x is None else f"count(distinct {x})"
    return None


def _is_true_expr(e):
    return (isinstance(e, Const) and e.kind == "lgl" and e.value is True) or (isinstance(e, Sym) and e.name in ("T", "TRUE"))


def sas_in(e, agg=False):
    x = expr(e.args[0].value, agg)
    rhs = e.args[1].value
    vals = [a.value for a in rhs.args] if isinstance(rhs, Call) and rhs.fname == "c" else [rhs]
    if x is None or not all(C.is_str(v) or C.is_num(v) for v in vals):
        return None
    return x + " in (" + " ".join(expr(v) for v in vals) + ")"


def select(exprs):
    def strings_of(e):
        if C.is_str(e):
            return [e.value]
        if isinstance(e, Call) and e.fname == "c" and all(C.is_str(a.value) for a in e.args):
            return [a.value.value for a in e.args]
        return None
    keep, drop = [], []
    for e in exprs:
        if isinstance(e, Sym):
            keep.append(e.name)
        elif isinstance(e, Call) and e.fname == "-" and len(e.args) == 1 and isinstance(e.args[0].value, Sym):
            drop.append(e.args[0].value.name)
        elif isinstance(e, Call) and e.fname in ("any_of", "all_of") and len(e.args) == 1 and strings_of(e.args[0].value) is not None:
            keep += strings_of(e.args[0].value)
        else:
            return None
    if keep and drop:
        return None
    if drop:
        return ("drop", [sas_name(v) for v in drop])
    return ("keep", [sas_name(v) for v in keep])


def cut(target, e):
    args = [a.value for a in e.args]
    nm = [a.name or "" for a in e.args]

    def get(name, pos):
        if name in nm:
            return args[nm.index(name)]
        if len(args) >= pos and nm[pos - 1] == "":
            return args[pos - 1]
        return None

    xe = get("x", 1)
    x = expr(xe) if xe is not None else None
    b = get("breaks", 2)
    breaks = try_evaluate(b) if b is not None else None
    lab = get("labels", 3)
    labels = try_evaluate(lab) if lab is not None else None
    r = get("right", 99)
    right = not (isinstance(r, Const) and r.kind == "lgl" and r.value is False) and not (isinstance(r, Sym) and r.name in ("F", "FALSE"))
    if x is None or not (isinstance(breaks, RVec) and breaks.is_numeric) or len(breaks) < 2:
        return None
    bv = [float(v) for v in breaks.values]
    k = len(bv) - 1
    asch = lambda v: format_real(v, 15) if not math.isinf(v) else ("Inf" if v > 0 else "-Inf")
    if labels is None:
        labels_s = [("(%s,%s]" if right else "[%s,%s)") % (asch(bv[i]), asch(bv[i + 1])) for i in range(k)]
    else:
        labels_s = labels.strings()
    if len(labels_s) != k:
        return None
    num = lambda v: r_format(v, scientific=False)
    out = ["  select;"]
    for i in range(k):
        lo, hi = bv[i], bv[i + 1]
        cond = []
        if math.isfinite(lo):
            cond.append("%s %s %s" % (num(lo), "<" if right else "<=", x))
        if math.isfinite(hi):
            cond.append("%s %s %s" % (x, "<=" if right else "<", num(hi)))
        c = " and ".join(cond) if cond else f"not missing({x})"
        out.append("    when (not missing(%s) and %s) %s = %s;" % (x, c, target, sas_str(labels_s[i])))
    return out + ["    otherwise %s = \"\";" % target, "  end;"]


def assign(name, e):
    target = sas_name(name)
    if isinstance(e, Call) and e.fname == "cut":
        return cut(target, e)
    if isinstance(e, Call) and e.fname == "case_when":
        out = ["  select;"]
        for a in e.args:
            cl = a.value
            if not (isinstance(cl, Call) and cl.fname == "~"):
                return None
            if len(cl.args) != 2:
                return None
            val = expr(cl.args[1].value)
            if val is None:
                return None
            lhs = cl.args[0].value
            if _is_true_expr(lhs):
                out.append(f"    otherwise {target} = {val};")
            else:
                cond = expr(lhs)
                if cond is None:
                    return None
                out.append(f"    when ({cond}) {target} = {val};")
        if not any("otherwise" in x for x in out):
            out.append("    otherwise;")
        return out + ["  end;"]
    x = expr(e)
    if x is None:
        return None
    tests = {"==", "!=", ">", ">=", "<", "<=", "&", "|", "&&", "||", "%in%", "!", "is.na"}
    if isinstance(e, Call) and isinstance(e.fn, Sym) and e.fn.name in tests:
        x = f"({x})"
    return [f"  {target} = {x};"]


# ---- chains ------------------------------------------------------------------------------------


def chain(ch, ctx):
    nodes = ctx.nodes
    members = [m for m in ch["members"] if not nodes[m].get("off") or nodes[m].get("input") is None]
    first = nodes[ch["members"][0]]
    target = "work." + sas_name(ch["var"])
    if first["type"] in ("code", "expr"):
        return todo("R code, no SAS translation", first["code"] if first["type"] == "code" else f"{ch['var']} <- {first['code']}")
    head_fn = C.fn_base(first.get("fn"))
    if head_fn == "basic_table":
        ctx.layouts[ch["var"]] = layout(members, ctx)
        return ["/* %s: a table layout (%s); see the table that uses it. */" % (ch["var"], ctx.layouts[ch["var"]]["what"])]
    gg = [k for k, m in enumerate(members) if nodes[m].get("fn") == "ggplot"]
    out = []
    src = data_of(first["input"], ctx) if first.get("input") is not None else None
    if gg:
        k = gg[0]
        pre = members[:k]
        if pre and first.get("input") is None:
            hd = head(first, target, ctx)
            out += hd["code"]
            src = hd["data"]
            pre = pre[1:]
        if pre:
            res = steps(pre, src, target, ctx)
            out += res["code"]
            src = res["data"]
        return out + plot(members[k:], src, ctx)
    stps = members
    if first.get("input") is None:
        hd = head(first, target, ctx)
        out += hd["code"]
        src = hd["data"]
        stps = members[1:]
        if hd.get("final"):
            rest = [nodes[m].get("fn") or "" for m in stps]
            if rest:
                out += table_tail(rest)
            return out
    if not stps:
        if src is not None and src != target:
            out += [f"data {target};", f"  set {src};", "run;"]
        return out
    return out + steps(stps, src, target, ctx)["code"]


def head(n, target, ctx):
    fn = C.fn_base(n.get("fn"))
    a = C.match_args(n, ctx.registry)
    ref_or = lambda x: data_of(x["ref"], ctx) if x is not None and x.get("ref") is not None else None
    if fn == "build_table":
        return {"code": table(n, a, target, ctx), "data": target, "final": True}
    if fn == "as_listing":
        df = a["named"].get("df")
        return {"code": listing(ref_or(df) or "work._missing", a, ctx, df.get("ref") if df else None), "data": target, "final": True}
    if fn == "ggplot":
        return {"code": [], "data": None}
    if fn == "c":
        vals = [C.arg_expr({"code": x.get("value")}) for x in n.get("args", [])]
        ok = bool(vals) and all(C.is_str(v) or C.is_num(v) for v in vals)
        name = re.sub(r"^work\.", "", target)
        vs = [v.value if C.is_str(v) else format_real(float(v.value), 15) if v.kind == "num" else str(v.value) for v in vals] if ok else []
        return {"code": ["%%let %s = %s;  /* values used by the blocks below */" % (name, " ".join(vs))] if ok
                else todo("a list of values without SAS translation", None), "data": target, "final": True}
    if fn == "g_km":
        df = a["named"].get("df")
        return {"code": km(ref_or(df) or "work._missing", a["named"].get("variables")), "data": target, "final": True}
    if fn == "tlg_example_data":
        ds = (arg_strings(a["named"].get("dataset")) or ["ADXX"])[0]
        subj = ref_or(a["named"].get("adsl"))
        code = ["/* %s: not loaded by the app (the R code uses the random.cdisc.data example); your study's %s: */" % (ds, ds)]
        if subj is not None:
            code += ["proc sql;", "  create table %s as select * from %s.%s" % (target, ctx.libname, ds.lower()),
                     "  where USUBJID in (select USUBJID from %s);" % subj, "quit;"]
        else:
            code += [f"data {target};", f"  set {ctx.libname}.{ds.lower()};", "run;"]
        return {"code": code, "data": target}
    if fn == "bind_rows":
        sets = [ref_or(d) for d in a["dots"]]
        if any(s is None for s in sets):
            return {"code": todo("stacking rows of data that are not blocks", None), "data": target}
        return {"code": [f"data {target};", "  set %s;" % " ".join(sets), "run;"], "data": target}
    return {"code": todo("%s() has no SAS translation" % n["fn"], call_code(n)), "data": target, "final": False}


def steps(stps, src, target, ctx):
    nodes = ctx.nodes
    st = {"out": [], "stmts": [], "keep": None, "cur": src}
    groups = []

    def flush(final=False):
        if not st["stmts"] and st["keep"] is None and (st["cur"] == target or not final):
            return
        kp = ""
        if st["keep"] is not None:
            kp = "(%s=%s)" % (st["keep"][0], " ".join(st["keep"][1]))
        st["out"] += [f"data {target}{kp};", "  set %s;" % (st["cur"] or "work._missing")] + st["stmts"] + ["run;"]
        st["stmts"] = []
        st["keep"] = None
        st["cur"] = target

    prev = nodes[stps[0]].get("input") if stps else None
    for i in stps:
        data_id = prev
        prev = i
        n = nodes[i]
        if n.get("off"):
            continue
        fn = C.fn_base(n.get("fn"))
        a = C.match_args(n, ctx.registry)
        dots_expr = [C.arg_expr(d) for d in a["dots"]]
        dots_syms = [e.name if isinstance(e, Sym) else None for e in dots_expr]

        def td(why):
            flush()
            st["out"] += todo(why, call_code(n))

        cur = st["cur"]
        if fn == "filter":
            conds = [expr(e) if e is not None else None for e in dots_expr]
            if any(c is None for c in conds):
                td("a condition without SAS translation")
                continue
            if len(conds) > 1:
                conds = [f"({c})" if " or " in c else c for c in conds]
            if conds:
                st["stmts"].append("  if %s;" % " and ".join(conds))
        elif fn in ("mutate", "transmute"):
            lines, ok, kept = [], True, []
            for k, d in enumerate(a["dots"]):
                nm = d.get("name") or ""
                if not nm:
                    if isinstance(dots_expr[k], Sym):
                        kept.append(dots_expr[k].name)
                        continue
                    ok = False
                    continue
                kept.append(nm)
                ln = assign(nm, dots_expr[k]) if dots_expr[k] is not None else None
                if ln is None:
                    ok = False
                else:
                    lines += ln
            if not ok:
                td("a new column without SAS translation")
                continue
            if st["keep"] is not None:
                flush()
            st["stmts"] += lines
            if fn == "transmute":
                st["keep"] = ("keep", [sas_name(v) for v in kept])
        elif fn == "select":
            sel = select(dots_expr) if all(e is not None for e in dots_expr) else None
            if sel is None:
                td("a column selection without SAS translation")
                continue
            if st["keep"] is not None:
                flush()
            st["keep"] = sel
        elif fn == "var_relabel":
            for d in a["dots"]:
                s = C.arg_expr(d)
                if C.is_str(s):
                    st["stmts"].append("  label %s = %s;" % (sas_name(d["name"]), sas_str(s.value)))
        elif fn == "df_explicit_na":
            st["stmts"] += ["  /* missing text values shown as <Missing> */", "  array _chars _character_;",
                            '  do over _chars; if missing(_chars) then _chars = "<Missing>"; end;']
        elif fn == "arrange":
            by = []
            for e in dots_expr:
                if isinstance(e, Sym):
                    by.append(sas_name(e.name))
                elif isinstance(e, Call) and e.fname == "desc" and e.args and isinstance(e.args[0].value, Sym):
                    by.append("descending " + sas_name(e.args[0].value.name))
                else:
                    by.append(None)
            if any(b is None for b in by):
                td("an order without SAS translation")
                continue
            flush()
            st["out"] += [f"proc sort data={st['cur']} out={target};", "  by %s;" % " ".join(by), "run;"]
            st["cur"] = target
        elif fn == "distinct":
            flush()
            if not dots_syms:
                st["out"] += [f"proc sort data={st['cur']} out={target} noduprecs;", "  by _all_;", "run;"]
            elif any(s is None for s in dots_syms):
                td("unique rows of expressions")
                continue
            else:
                cols = [sas_name(s) for s in dots_syms]
                st["out"] += ["proc sort data=%s(keep=%s) out=%s nodupkey;" % (st["cur"], " ".join(cols), target), "  by %s;" % " ".join(cols), "run;"]
            st["cur"] = target
        elif fn == "group_by":
            if any(s is None for s in dots_syms):
                td("groups of expressions")
                continue
            groups = [sas_name(s) for s in dots_syms]
        elif fn == "ungroup":
            groups = []
        elif fn == "count":
            if any(s is None for s in dots_syms):
                td("counts by expressions")
                continue
            by = groups + [sas_name(s) for s in dots_syms]
            nm = (arg_strings(a["named"].get("name")) or ["n"])[0]
            flush()
            st["out"] += ["proc sql;", f"  create table {target} as",
                          "  select %scount(*) as %s" % (", ".join(by) + ", " if by else "", sas_name(nm)),
                          "  from %s%s;" % (st["cur"], " group by " + ", ".join(by) if by else ""), "quit;"]
            st["cur"] = target
        elif fn == "summarise":
            items = []
            for k, d in enumerate(a["dots"]):
                x = expr(dots_expr[k], agg=True) if dots_expr[k] is not None else None
                items.append(None if x is None else "%s as %s" % (x, sas_name(d.get("name") or "")))
            if any(x is None for x in items):
                td("a summary without SAS translation")
                continue
            flush()
            st["out"] += ["proc sql;", f"  create table {target} as", "  select %s" % ", ".join(groups + items),
                          "  from %s%s;" % (st["cur"], " group by " + ", ".join(groups) if groups else ""), "quit;"]
            st["cur"] = target
            groups = []
        elif fn in ("left_join", "semi_join"):
            y = a["named"].get("y") or {}
            by = arg_strings(a["named"].get("by"), ctx)
            inline = inline_data(C.arg_expr(y), ctx) if y.get("ref") is None else None
            if (y.get("ref") is None and inline is None) or by is None:
                td("a join of data that is not a block, or without key columns")
                continue
            flush()
            if inline is not None:
                st["out"] += inline["code"]
            other = inline["data"] if inline is not None else data_of(y["ref"], ctx)
            on = " and ".join("a.%s = b.%s" % (sas_name(b), sas_name(b)) for b in by)
            st["out"] += ["proc sql;", f"  create table {target} as"]
            if fn == "left_join":
                st["out"] += ["  select a.*, b.*", "  from %s as a left join %s as b on %s;" % (st["cur"], other, on)]
            else:
                st["out"] += ["  select a.*", "  from %s as a where exists (select 1 from %s as b where %s);" % (st["cur"], other, on)]
            st["out"].append("quit;")
            st["cur"] = target
        elif fn == "bind_rows":
            sets = [data_of(d["ref"], ctx) if d.get("ref") is not None else None for d in a["dots"]]
            if any(s is None for s in sets):
                td("stacking rows of data that are not blocks")
                continue
            flush()
            st["out"] += [f"data {target};", "  set %s;" % " ".join([st["cur"]] + sets), "run;"]
            st["cur"] = target
        elif fn == "head":
            kk = C.arg_expr(a["named"].get("n") or (a["dots"][0] if a["dots"] else None))
            flush()
            st["out"] += [f"data {target};", "  set %s(obs=%s);" % (st["cur"], num_text(kk) if C.is_num(kk) else 6), "run;"]
            st["cur"] = target
        elif fn == "as_listing":
            flush()
            st["out"] += listing(st["cur"], a, ctx, data_id)
            st["cur"] = target
        elif fn == "build_table":
            flush()
            st["out"] += todo("a table built from a piped layout", None)
            st["cur"] = target
        else:
            td("%s() has no SAS translation" % n["fn"])
    flush(final=True)
    return {"code": st["out"], "data": st["cur"]}


def inline_data(e, ctx):
    def data_of_name(x):
        if not isinstance(x, Sym):
            return None
        v = x.name
        if v in ctx.vars:
            return "work." + sas_name(v)
        if v.upper() in library.dataset_labels():
            return f"{ctx.libname}.{v.lower()}"
        return None
    if e is None:
        return None
    direct = data_of_name(e)
    if direct is not None:
        return {"code": [], "data": direct}
    if not (isinstance(e, Call) and e.fname == "count"):
        return None
    args = [a.value for a in e.args]
    nm = [a.name or "" for a in e.args]
    src = data_of_name(args[0]) if args else None
    by = [x for x, n_ in zip(args[1:], nm[1:]) if n_ == ""]
    if src is None or not all(isinstance(b, Sym) for b in by):
        return None
    by = [sas_name(b.name) for b in by]
    cnt = args[nm.index("name")].value if "name" in nm and C.is_str(args[nm.index("name")]) else "n"
    t = tmp(ctx, "count")
    return {"data": t, "code": ["proc sql;", f"  create table {t} as", "  select %s" % ", ".join(by + ["count(*) as %s" % sas_name(cnt)]),
                                "  from %s%s;" % (src, " group by " + ", ".join(by) if by else ""), "quit;"]}


def table_tail(fns):
    notes = {"prune_table": "rows where every count is zero are left out",
             "sort_at_path": "row groups are sorted by their counts, largest first"}
    known = [k for k in notes if k in fns]
    if not known:
        return []
    return ["/* In the R table, %s. */" % "; ".join(notes[k] for k in known)]


# ---- tables -------------------------------------------------------------------------------------


def layout(members, ctx):
    spec = {"col": None, "overall": None, "rows": [], "analyses": [], "todo": [], "colvars": []}
    for m in members:
        n = ctx.nodes[m]
        if n.get("off"):
            continue
        fn = C.fn_base(n.get("fn"))
        a = C.match_args(n, ctx.registry)
        strs = lambda name: arg_strings(a["named"].get(name), ctx)

        def first_str(name):
            s = strs(name)
            return s[0] if s else None

        def add(type_, **kw):
            spec["analyses"].append(dict({"type": type_, "rows": list(spec["rows"])}, **kw))

        if fn in ("basic_table", "append_topleft", "summarize_row_groups"):
            pass
        elif fn == "split_cols_by":
            spec["col"] = first_str("var")
        elif fn == "add_overall_col":
            spec["overall"] = first_str("label") or "All Patients"
        elif fn == "split_rows_by":
            v = first_str("var")
            if v is not None:
                spec["rows"].append(v)
        elif fn == "split_cols_by_multivar":
            spec["colvars"] = strs("vars") or []
        elif fn == "summarize_colvars":
            add("colvars", vars=spec["colvars"])
        elif fn == "summarize_num_patients":
            add("patients", id=first_str("var") or "USUBJID")
        elif fn == "count_occurrences":
            add("occurrences", vars=strs("vars") or [], id=first_str("id") or "USUBJID")
        elif fn == "analyze_vars":
            add("describe", vars=strs("vars") or [])
        elif fn == "count_patients_with_flags":
            add("flags", id=first_str("var") or "USUBJID", flags=strs("flag_variables") or [])
        elif fn in ("count_occurrences_by_grade", "summarize_occurrences_by_grade"):
            add("grade", var=first_str("var"), id=first_str("id") or "USUBJID")
        else:
            spec["todo"].append(n["fn"])
    parts = []
    if spec["col"] is not None:
        parts.append("columns by " + spec["col"])
    if spec["overall"] is not None:
        parts.append('a "%s" column' % spec["overall"])
    if spec["colvars"]:
        parts.append("statistics of %s side by side" % " and ".join(spec["colvars"]))
    if spec["rows"]:
        parts.append("rows by " + " > ".join(spec["rows"]))
    spec["what"] = ", ".join(parts) or "one column"
    return spec


def table(n, a, target, ctx):
    lyt = a["named"].get("lyt") or {}
    df = a["named"].get("df") or {}
    if lyt.get("ref") is None or df.get("ref") is None:
        return todo("a table whose layout or rows are not blocks", None)
    lch = ctx.chain_of.get(lyt["ref"])
    spec = ctx.layouts.get(lch["var"]) if lch is not None else None
    if spec is None:
        return todo("a table whose layout is not a table layout stack", None)
    rows_data = data_of(df["ref"], ctx)
    alt = a["named"].get("alt_counts_df") or {}
    n_data = data_of(alt["ref"], ctx) if alt.get("ref") is not None else rows_data
    types = columns(df["ref"], ctx)
    col = spec["col"]
    base = re.sub(r"^work\.", "", target)
    rows_t = f"work._{base}_rows"
    n_t = f"work._{base}_n"

    def twice(frm, to):
        out = [f"data {to};"]
        if col is not None and spec["overall"] is not None:
            out.append("  length %s $ 200;" % sas_name(col))
        out += [f"  set {frm};", "  output;"]
        if col is not None and spec["overall"] is not None:
            out += ["  %s = %s;" % (sas_name(col), sas_str(spec["overall"])), "  output;"]
        return out + ["run;"]

    colv = sas_name(col) if col is not None else None
    out = ["/* ---- Table %s: %s; the rows from %s, N from %s ---- */" % (base, spec["what"], rows_data, n_data)]
    if spec["overall"] is not None:
        out.append('/* every row once per column, and once more for "%s" */' % spec["overall"])
    out += twice(rows_data, rows_t) + twice(n_data, n_t + "_src")
    out += ["proc sql;", "  create table %s as select %scount(distinct USUBJID) as N" % (n_t, colv + ", " if colv else ""),
            "  from %s_src%s;" % (n_t, " group by " + colv if colv else ""), "quit;"]
    if spec["todo"]:
        out += todo("layout blocks without SAS translation: " + ", ".join(spec["todo"]), None)
    for k, an in enumerate(spec["analyses"], start=1):
        res = f"work._{base}_{k}"
        grp = [sas_name(r) for r in an["rows"]]

        def by_cols(extra=(), *more):
            v = grp + list(extra) + ([colv] if colv else [])
            items = ["a." + x for x in v] + [x for x in more]
            return ", ".join(x for x in items if x)

        join_n = "from %s as a left join %s as b on %s" % (rows_t, n_t, "a.%s = b.%s" % (colv, colv) if colv else "1 = 1")
        pct = lambda what: "calculated %s / b.N * 100 as pct_%s format=5.1" % (what, what)
        t = an["type"]
        if t == "patients":
            body = ["/* patients with at least one record, and the number of records%s */" % (" by " + " > ".join(an["rows"]) if grp else ""),
                    "proc sql;", f"  create table {res} as",
                    "  select %s" % by_cols((), "count(distinct a.%s) as patients" % sas_name(an["id"]), pct("patients"), "count(*) as records"),
                    "  " + join_n, "  group by %s;" % by_cols((), "b.N"), "quit;"]
        elif t == "occurrences":
            body = []
            for v in an["vars"]:
                body += ["/* patients per %s%s */" % (v, " within " + " > ".join(an["rows"]) if grp else ""),
                         "proc sql;", f"  create table {res} as",
                         "  select %s" % by_cols([sas_name(v)], "count(distinct a.%s) as patients" % sas_name(an["id"]), pct("patients")),
                         "  " + join_n, "  group by %s;" % by_cols([sas_name(v)], "b.N"), "quit;"]
        elif t == "flags":
            body = ["/* patients with at least one record where the flag is true */", "proc sql;", f"  create table {res} as",
                    "  select %s" % by_cols((), *["count(distinct case when a.%s = 1 then a.%s end) as %s" % (sas_name(f), sas_name(an["id"]), sas_name(f)) for f in an["flags"]]),
                    "  " + join_n, "  group by %s;" % by_cols((), "b.N"), "quit;"]
        elif t == "grade":
            body = ["/* patients by their worst %s */" % an["var"], "proc sql;", f"  create table {res}_worst as",
                    "  select %s" % by_cols((), "a." + sas_name(an["id"]), "max(a.%s) as worst" % sas_name(an["var"])),
                    f"  from {rows_t} as a", "  group by %s;" % by_cols((), "a." + sas_name(an["id"])),
                    f"  create table {res} as",
                    "  select %s" % by_cols((), "a.worst as %s" % sas_name(an["var"]), "count(*) as patients", pct("patients")),
                    "  from %s_worst as a left join %s as b on %s" % (res, n_t, "a.%s = b.%s" % (colv, colv) if colv else "1 = 1"),
                    "  group by %s;" % by_cols((), "a.worst", "b.N"), "quit;"]
        elif t == "colvars":
            body = ["/* %s: n, mean, SD, median, range%s */" % (", ".join(an["vars"]), " by " + " > ".join(an["rows"]) if grp else ""),
                    f"proc means data={rows_t} n mean std median min max maxdec=2 nway;"]
            if grp or colv:
                body.append("  class %s;" % " ".join(grp + ([colv] if colv else [])))
            body += ["  var %s;" % " ".join(sas_name(v) for v in an["vars"]),
                     f"  output out={res}(drop=_type_ _freq_) n= mean= std= median= min= max= / autoname;", "run;"]
        elif t == "describe":
            vars_ = an["vars"]
            num = [v for v in vars_ if types is not None and v in types and types[v] in ("num", "int")]
            cat = [v for v in dict.fromkeys(vars_) if v not in num]
            body = []
            if num:
                body += ["/* %s: n, mean, SD, median, range */" % ", ".join(num),
                         f"proc means data={rows_t} n mean std median min max maxdec=1 nway;"]
                if grp or colv:
                    body.append("  class %s;" % " ".join(grp + ([colv] if colv else [])))
                body += ["  var %s;" % " ".join(sas_name(v) for v in num),
                         f"  output out={res}_num(drop=_type_ _freq_) n= mean= std= median= min= max= / autoname;", "run;"]
            for v in cat:
                body += ["/* %s: counts and percentages */" % v, "proc sql;", f"  create table {res}_{v} as",
                         "  select %s" % by_cols([sas_name(v)], "count(*) as n", "calculated n / b.N * 100 as pct format=5.1"),
                         "  " + join_n, "  group by %s;" % by_cols([sas_name(v)], "b.N"), "quit;"]
        else:
            body = []
        if t == "describe":
            shown = []
        elif t in ("colvars", "flags"):
            shown = [f"proc print data={res} noobs label; run;"]
        else:
            extra = an["vars"] if t == "occurrences" else ([an["var"]] if t == "grade" else [])
            shown = show(res, an["rows"] + extra, col)
        out += body + shown
    return out


def show(res, rows, col):
    if col is None:
        return [f"proc print data={res} noobs label; run;"]
    by = " ".join(sas_name(r) for r in rows)
    out = ["proc sort data=%s; by %s; run;" % (res, by if by else sas_name(col)), f"proc transpose data={res} out={res}_wide(drop=_name_);"]
    if by:
        out.append(f"  by {by};")
    return out + ["  id %s;" % sas_name(col), "  var patients;", "run;", f"proc print data={res}_wide noobs label; run;"]


# ---- listings, plots, survival ---------------------------------------------------------------------


def listing(data, a, ctx, data_id=None):
    keys = arg_strings(a["named"].get("key_cols"), ctx) or ["USUBJID"]
    disp = arg_strings(a["named"].get("disp_cols"), ctx)
    if disp is None and data_id is not None:
        cols = columns(data_id, ctx)
        disp = list(cols) if cols is not None else None
    cols = list(dict.fromkeys(keys + (disp or [])))
    title = arg_strings(a["named"].get("main_title"))
    out = ["/* the listing: key columns shown once per group */"]
    if title:
        out.append("title %s;" % sas_str(title[0]))
    out.append("proc report data=%s nowd headline split='|';" % data)
    if disp:
        out.append("  column %s;" % " ".join(sas_name(c) for c in cols))
    out += ["  define %s / order;" % sas_name(k) for k in keys]
    out.append("run;")
    if title:
        out.append("title;")
    return out


def km(data, variables):
    e = C.arg_expr(variables)
    v = {a.name: a.value for a in e.args} if isinstance(e, Call) and e.fname == "list" else {}
    name_of = lambda x, d: x.value if C.is_str(x) else (x.name if isinstance(x, Sym) else d) if x is not None else d
    tte = name_of(v.get("tte"), "AVAL")
    event = name_of(v.get("is_event"), "is_event")
    arm = v.get("arm")
    out = ["/* Kaplan-Meier estimates and plot, with the numbers at risk */",
           "proc lifetest data=%s plots=survival(atrisk);" % data, "  time %s * %s(0);" % (sas_name(tte), sas_name(event))]
    if arm is not None:
        out.append("  strata %s;" % sas_name(name_of(arm, "")))
    return out + ["run;"]


def plot(members, data, ctx):
    nodes = ctx.nodes
    gg = nodes[members[0]]
    a = C.match_args(gg, ctx.registry)
    if data is None:
        d = a["named"].get("data") or {}
        data = data_of(d["ref"], ctx) if d.get("ref") is not None else "work._missing"

    def aes_of(code):
        try:
            e = parse_one(code) if code else None
        except ParseError:
            e = None
        if not (isinstance(e, Call) and e.fname == "aes"):
            return {}
        out = {}
        k = 0
        for arg in e.args:
            nm = arg.name or ""
            if nm == "":
                nm = ["x", "y"][k] if k < 2 else ""
                k += 1
            if nm == "color":
                nm = "colour"
            out.setdefault(nm, arg.value)
        return out

    mcode = (a["named"].get("mapping") or {}).get("code") or (a["dots"][0].get("code") if a["dots"] else None) or ""
    mapping = aes_of(mcode)
    types = columns(gg.get("input") or (a["named"].get("data") or {}).get("ref") or "", ctx)

    def var(e):
        if e is None:
            return None
        if isinstance(e, Sym):
            return sas_name(e.name)
        if isinstance(e, Call) and len(e.args) >= 1 and isinstance(e.args[0].value, Sym):
            return sas_name(e.args[0].value.name)
        return None

    def is_num(e):
        v = var(e)
        return v is not None and types is not None and types.get(re.sub(r'"|n$', "", v)) in ("num", "int")

    x, y = var(mapping.get("x")), var(mapping.get("y"))
    group = var(mapping.get("fill") or mapping.get("colour") or mapping.get("group"))
    grp = f" group={group}" if group is not None else ""
    stmts, opts, panel, tds = [], [], None, []
    for m in members[1:]:
        n = nodes[m]
        if n.get("off"):
            continue
        fn = C.fn_base(n.get("fn"))
        la = C.match_args(n, ctx.registry)
        lcode = (la["named"].get("mapping") or {}).get("code") or (la["dots"][0].get("code") if la["dots"] and not la["dots"][0].get("name") else None) or ""
        lmap = aes_of(lcode)
        if fn == "geom_histogram":
            stmts.append("  histogram %s /%s transparency=0.3;" % (x or y, grp))
        elif fn == "geom_bar":
            stmts.append("  vbar %s /%s;" % (x, grp))
        elif fn == "geom_col":
            my = mapping.get("y")
            reo = isinstance(my, Call) and my.fname == "reorder"
            horizontal = (my is not None and not is_num(my) and is_num(mapping.get("x"))) or reo
            order = " categoryorder=respdesc" if reo else ""
            stmts.append("  hbar %s / response=%s%s groupdisplay=cluster%s;" % (y, x, grp, order) if horizontal
                         else "  vbar %s / response=%s%s groupdisplay=cluster;" % (x, y, grp))
        elif fn == "geom_point":
            stmts.append("  scatter x=%s y=%s /%s;" % (x, y, grp))
        elif fn == "geom_line":
            stmts.append("  series x=%s y=%s /%s;" % (x, y, grp))
        elif fn == "geom_boxplot":
            stmts.append("  vbox %s / category=%s%s;" % (y, x, grp))
        elif fn == "geom_errorbar":
            lo = var(lmap.get("ymin") or lmap.get("xmin"))
            hi = var(lmap.get("ymax") or lmap.get("xmax"))
            stmts.append("  highlow y=%s low=%s high=%s;" % (y, lo, hi) if lmap.get("xmin") is not None else "  highlow x=%s low=%s high=%s;" % (x, lo, hi))
        elif fn == "geom_vline":
            stmts.append("  refline %s / axis=x lineattrs=(pattern=dash);" % ((la["named"].get("xintercept") or {}).get("code") or "0"))
        elif fn == "geom_hline":
            stmts.append("  refline %s / axis=y lineattrs=(pattern=dash);" % ((la["named"].get("yintercept") or {}).get("code") or "0"))
        elif fn == "facet_wrap":
            f = C.arg_expr(la["named"].get("facets") or (la["dots"][0] if la["dots"] else None))
            if isinstance(f, Call) and f.fname == "~":
                panel = var(f.args[-1].value)
        elif fn == "labs":
            def s_(k):
                v = arg_strings(la["named"].get(k))
                return v[0] if v else None
            if s_("title") is not None:
                opts.append("title %s;" % sas_str(s_("title")))
            if s_("x") is not None:
                stmts.append("  %s label=%s;" % ("colaxis" if panel is not None else "xaxis", sas_str(s_("x"))))
            if s_("y") is not None:
                stmts.append("  %s label=%s;" % ("rowaxis" if panel is not None else "yaxis", sas_str(s_("y"))))
        elif fn == "scale_y_log10":
            stmts.append("  yaxis type=log logbase=10;")
        elif fn in ("theme_minimal", "theme", "theme_bw", "theme_classic"):
            pass
        else:
            tds.append(n["fn"])
    if panel is not None:
        proc = [f"proc sgpanel data={data};", "  panelby %s / novarname;" % panel]
    else:
        proc = [f"proc sgplot data={data};"]
    stmts = [re.sub(r"^  xaxis ", "  colaxis " if panel is not None else "  xaxis ", s) for s in stmts]
    out = ["/* the plot */"] + opts + proc + stmts
    if tds:
        out.append("  /* TODO: layers without SAS translation: %s */" % ", ".join(tds))
    out.append("run;")
    if opts:
        out.append("title;")
    return out


# ---- the translation ------------------------------------------------------------------------------


def _all_vars(e, out):
    if isinstance(e, Sym):
        out.append(e.name)
    elif isinstance(e, Call):
        if not isinstance(e.fn, Sym):
            _all_vars(e.fn, out)
        for a in e.args:
            if a.value is not MISSING:
                _all_vars(a.value, out)
    elif isinstance(e, Func):
        _all_vars(e.body, out)


def sas_code(graph, status=None, libname="adam", reg=None) -> str:
    """sas(): the SAS code of a graph."""
    reg = reg if reg is not None else C.registry()
    comp = compile_r(graph, registry=reg)
    ctx = Ctx()
    ctx.nodes = {n["id"]: n for n in graph["nodes"]}
    ctx.chain_of = {m: ch for ch in comp["chains"] for m in ch["members"]}
    ctx.layouts = {}
    ctx.libname = libname
    ctx.status = status or {}
    ctx.tmp = 0
    ctx.registry = reg
    ctx.vars = [ch["var"] for ch in comp["chains"]]
    out = ["/* Zeal canvas, translated to SAS.",
           "   The ADaM datasets are read from the library ADAM; each step writes a WORK",
           "   dataset named as in the R code. Steps without a SAS equivalent are marked",
           "   TODO with their R code. Check the results against the R output. */",
           '%s "path/to/adam";  /* TODO: the folder of the ADaM datasets */' % ("libname " + libname),
           "options validvarname=any;", ""]
    for ch in comp["chains"]:
        first = ctx.nodes[ch["members"][0]]
        if first["type"] == "dataset":
            continue
        try:
            part = chain(ch, ctx)
        except (KeyError, IndexError, TypeError, ValueError, AttributeError, ParseError) as e:
            part = todo("this step could not be translated (%s)" % e, r_code(ch, ctx.nodes))
        if part:
            out += part + [""]
    # SAS names ignore case: n and N would be one and the same column
    vs = []
    try:
        for e in parse(comp["code"]).exprs:
            _all_vars(e, vs)
    except ParseError:
        vs = []
    labels = library.dataset_labels()
    vs = [v for v in dict.fromkeys(vs) if v.upper() not in labels]
    groups = {}
    for v in vs:
        groups.setdefault(v.lower(), []).append(v)
    clash = [groups[k] for k in sorted(groups) if len(groups[k]) > 1]
    if clash:
        out.append("/* NOTE: SAS names ignore case, so %s are the same name in SAS: rename one of them. */" %
                   "; ".join(" and ".join(v) for v in clash))
    return "\n".join(out)
