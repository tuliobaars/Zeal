# SPDX-License-Identifier: MIT
"""{gtsummary}: display tables, made from ARDs (tbl_ard_*) or from data
(tbl_summary, tbl_hierarchical), and the modify_* / stacking helpers the
templates use.

A table (GTable) has columns (label, stat_1 ... stat_k, stat_0 for the
overall column) and a body (rows: variable, row_type, label, indent, one
text per column); gather_ard() returns the ARDs it was made from.
"""
from __future__ import annotations

import html
import math
import re
from dataclasses import dataclass, field

import numpy as np

from ...r.ast import Call, Const, Sym
from .. import vec as rv
from ..frame import DF, as_df
from ..interp import Formula, Lit, lambda_of
from ..rfun import MISSING_ARG, Named, Q, dots_split, r
from ..vec import NULL, RError, RList, V, as_character, as_numeric
from .base import _flag, _num1, _str1, _v
from .cards import (ARD, Fmt, _levels, _lvl, _rows_in, hierarchical_rows, mk, round5, summary_rows,
                    tabulate_rows)
from .dplyr import select_names


@dataclass
class GTable:
    columns: list  # [(key, label)]
    body: list  # [dict(variable, row_type, label, indent, cells: {key: text})]
    ards: dict = field(default_factory=dict)
    footnotes: list = field(default_factory=list)
    spanners: list = field(default_factory=list)
    rebuild: object = None  # (by=None) -> GTable, for add_overall()
    kind: str = "tbl_summary"
    col_info: dict = field(default_factory=dict)  # key -> {level, n}
    r_class = ("gtsummary",)

    def copy(self):
        import copy
        out = copy.copy(self)
        out.columns = list(self.columns)
        out.body = [dict(b, cells=dict(b["cells"])) for b in self.body]
        out.ards = dict(self.ards)
        out.col_info = dict(self.col_info)
        return out

    def r_nrow(self):
        return len(self.body)

    def r_dollar(self, key):
        if key == "table_body":
            return self.body_df()
        return NULL

    def body_df(self) -> DF:
        cols = {"variable": rv.chr_([b["variable"] for b in self.body]),
                "row_type": rv.chr_([b["row_type"] for b in self.body]),
                "label": rv.chr_([b["label"] for b in self.body]),
                "tbl_id1": rv.int_([b.get("tbl_id1", 1) for b in self.body])}
        for k, _ in self.columns[1:]:
            cols[k] = rv.chr_([b["cells"].get(k, "") for b in self.body])
        return DF(cols, len(self.body))

    def to_rows(self):
        return [{"kind": "label" if b["row_type"] == "label" and not any(b["cells"].values()) else "data",
                 "label": b["label"], "indent": b["indent"] // 4 if b["indent"] >= 4 else b["indent"],
                 "cells": [b["cells"].get(k, "") for k, _ in self.columns[1:]]} for b in self.body]

    def __repr__(self):
        return to_text(self)


def md(s):
    """gtsummary headers are markdown: bold and line breaks."""
    if s is None:
        return ""
    return re.sub(r"\*\*(.*?)\*\*", r"\1", str(s)).replace("  \n", " ").replace("\n", " ").strip()


def to_text(t: GTable) -> str:
    heads = [md(l) for _, l in t.columns]
    rows = t.to_rows()
    widths = [len(h) for h in heads]
    for r_ in rows:
        widths[0] = max(widths[0], len("  " * r_["indent"] + r_["label"]))
        for j, c in enumerate(r_["cells"], start=1):
            widths[j] = max(widths[j], len(c))
    lines = ["   ".join(h.center(w) if j else h.ljust(w) for j, (h, w) in enumerate(zip(heads, widths))).rstrip(),
             "—" * (sum(widths) + 3 * (len(widths) - 1))]
    for r_ in rows:
        lab = ("  " * r_["indent"] + r_["label"]).ljust(widths[0])
        lines.append("   ".join([lab] + [c.center(w) for c, w in zip(r_["cells"], widths[1:])]).rstrip())
    for f in t.footnotes:
        lines.append(md(f))
    return "\n".join(lines)


def to_html(t: GTable) -> str:
    e = html.escape
    out = ['<table class="zeal-gt">']
    if t.spanners:
        out.append("<thead><tr><th></th>" + "".join(f'<th colspan="{n}">{e(md(l))}</th>' for l, n in t.spanners) + "</tr>")
    else:
        out.append("<thead>")
    out.append("<tr>" + "".join(f"<th>{_md_html(l)}</th>" for _, l in t.columns) + "</tr></thead><tbody>")
    for r_ in t.to_rows():
        cells = "".join(f"<td>{e(c)}</td>" for c in r_["cells"])
        out.append(f'<tr class="zeal-gt-{r_["kind"]}"><td class="zeal-gt-label" style="padding-left:{0.4 + 1.1 * r_["indent"]:.1f}em">'
                   f'{e(r_["label"])}</td>{cells}</tr>')
    out.append("</tbody>")
    if t.footnotes:
        out.append("<tfoot>" + "".join(f'<tr><td colspan="{len(t.columns)}">{e(md(f))}</td></tr>' for f in t.footnotes) + "</tfoot>")
    out.append("</table>")
    return "".join(out)


def _md_html(s):
    s = html.escape(str(s or ""))
    s = re.sub(r"\*\*(.*?)\*\*", r"<b>\1</b>", s)
    return s.replace("  \n", "<br>").replace("\n", "<br>")


# -- selectors (all_continuous() ...) -----------------------------------------------------------------------
def _selectors(types: dict, stat_cols=()):
    def by_type(*kinds):
        return lambda df, ctx, *a, **k: [v for v, t in types.items() if t in kinds and v in df.cols]
    return {
        "all_continuous": by_type("continuous", "continuous2"), "gtsummary::all_continuous": by_type("continuous", "continuous2"),
        "all_continuous2": by_type("continuous2"), "all_categorical": by_type("categorical", "dichotomous"),
        "gtsummary::all_categorical": by_type("categorical", "dichotomous"),
        "all_dichotomous": by_type("dichotomous"), "gtsummary::all_dichotomous": by_type("dichotomous"),
        "all_stat_cols": lambda df, ctx, *a, **k: list(stat_cols),
    }


for _n in ["all_continuous", "all_categorical", "all_dichotomous", "all_stat_cols", "all_continuous2"]:
    r(_n, f"gtsummary::{_n}")(lambda *a, **k: NULL)


def _names_df(names):
    return DF({n: rv.empty("lgl") for n in names}, 0)


def _for_var(arg, var, names, types, ctx, default):
    """A gtsummary per-variable argument: a named list, formulas (selector ~ value), or one value."""
    if arg is None or arg is NULL or arg is MISSING_ARG:
        return default
    items = arg.items() if isinstance(arg, RList) else [(None, arg)]
    out = default
    df = _names_df(names)
    sel = _selectors(types)
    for nm, it in items:
        if isinstance(it, Formula):
            if it.lhs is None:
                vs = names
            else:
                vs = select_names(Q(it.lhs, it.env), df, ctx, extra_selectors=sel, strict=False)
            if var in vs:
                out = ctx.interp.eval(it.rhs, it.env)
        elif nm:
            if nm == var:
                out = it
        else:
            out = it
    return out


def _stat_patterns(v):
    if isinstance(v, V):
        names = v.names
        return [(names[k] if names and names[k] else None, s) for k, s in enumerate(rv.strs(v))]
    if isinstance(v, RList):
        out = []
        for n, x in v.items():
            out.extend(_stat_patterns(x))
        return out
    return []


# -- the display ----------------------------------------------------------------------------------------------
def _index(ard: ARD):
    ix = {}
    for r_ in ard.rows:
        key = (tuple(sorted((g, _lvl(l)) for g, l in r_.groups)), r_.variable, _lvl(r_.level), r_.stat_name)
        ix.setdefault(key, r_)
    return ix


def _fill(pattern, ix, groups, var, level, fmt_override=None):
    def rep(m):
        s = m.group(1)
        key = (tuple(sorted((g, _lvl(l)) for g, l in groups)), var, _lvl(level), s)
        row = ix.get(key)
        if row is None:
            return "NA"
        if fmt_override and s in fmt_override:
            return fmt_override[s](row.stat)
        return row.fmt_value()
    return re.sub(r"\{(\w+)\}", rep, pattern)


def _pattern_label(pattern, ard_rows_for_var):
    labs = {}
    for r_ in ard_rows_for_var:
        labs.setdefault(r_.stat_name, r_.stat_label)
    return re.sub(r"\{(\w+)\}", lambda m: labs.get(m.group(1), m.group(1)), pattern)


def _columns(ard: ARD, by, overall, data_n=None, header="**{level}**  \nN = {n}", overall_label="**Overall**  \nN = {N}"):
    cols = [("label", "**Characteristic**")]
    info = {}
    if by:
        b = by[0]
        levels = []
        for r_ in ard.rows:
            if r_.groups and r_.groups[0][0] == b and r_.groups[0][1] not in levels:
                levels.append(r_.groups[0][1])
        ns = {}
        for r_ in ard.rows:
            if r_.variable == b and not r_.groups and r_.stat_name == "n":
                ns[r_.level] = r_.stat
                if r_.level not in levels:
                    levels.append(r_.level)
        order = [r_.level for r_ in ard.rows if r_.variable == b and not r_.groups and r_.stat_name == "n"]
        if order:
            levels = [l for l in order] + [l for l in levels if l not in order]
        for k, l in enumerate(levels, start=1):
            n = ns.get(l)
            info[f"stat_{k}"] = {"level": l, "n": n, "groups": [(b, l)]}
            cols.append((f"stat_{k}", header.replace("{level}", str(l)).replace("{n}", str(n if n is not None else ""))))
    if overall or not by:
        N = next((r_.stat for r_ in ard.rows if r_.variable == "..ard_total_n.."), None)
        if N is None:
            N = next((r_.stat for r_ in ard.rows if r_.variable == "..ard_hierarchical_overall.." and not r_.groups and r_.stat_name == "N"), None)
        if N is None and data_n is not None:
            N = data_n
        info["stat_0"] = {"level": "Overall", "n": N, "groups": []}
        cols.append(("stat_0", overall_label.replace("{N}", str(N if N is not None else "")).replace("{n}", str(N if N is not None else ""))))
    return cols, info


def summary_table(ard: ARD, by, ctx, type_=NULL, statistic=NULL, label=NULL, include=None, overall=False,
                  data_n=None, fmt_override=None, missing="no", types_override=None):
    skip = set(by) | {"..ard_total_n..", "..ard_hierarchical_overall.."}
    variables = []
    types = {}
    for r_ in ard.rows:
        if r_.variable in skip or r_.context in ("attributes", "total_n"):
            continue
        if r_.variable not in variables:
            variables.append(r_.variable)
        if r_.context == "summary":
            types.setdefault(r_.variable, "continuous")
        elif r_.context == "tabulate_value":
            types.setdefault(r_.variable, "dichotomous")
        elif r_.context in ("tabulate", "hierarchical"):
            types.setdefault(r_.variable, "categorical")
    if types_override:
        types.update({k: v for k, v in types_override.items() if k in types})
    if include is not None:
        variables = [v for v in include if v in variables]
    for v in variables:
        t = _for_var(type_, v, variables, types, ctx, None)
        if t is not None:
            types[v] = _str1(t)
    labels = {r_.variable: r_.stat for r_ in ard.rows if r_.context == "attributes" and r_.stat_name == "label"}
    cols, info = _columns(ard, by, overall, data_n)
    ix = _index(ard)
    body = []
    for v in variables:
        t = types[v]
        lab = _for_var(label, v, variables, types, ctx, None)
        lab = _str1(lab) if lab is not None else labels.get(v, v)
        default_stat = {"continuous": "{median} ({p25}, {p75})", "continuous2": "{median} ({p25}, {p75})",
                        "categorical": "{n} ({p}%)", "dichotomous": "{n} ({p}%)"}[t]
        st = _for_var(statistic, v, variables, types, ctx, None)
        pats = _stat_patterns(st) if st is not None else [(None, default_stat)]
        vrows = [r_ for r_ in ard.rows if r_.variable == v]
        if t == "continuous":
            cells = {k: _fill(pats[0][1], ix, inf["groups"], v, None, fmt_override) for k, inf in info.items()}
            body.append(dict(variable=v, row_type="label", label=lab, indent=0, cells=cells, var_type=t))
        elif t == "continuous2":
            body.append(dict(variable=v, row_type="label", label=lab, indent=0, cells={}, var_type=t))
            for nm, p in pats:
                cells = {k: _fill(p, ix, inf["groups"], v, None, fmt_override) for k, inf in info.items()}
                body.append(dict(variable=v, row_type="level", label=nm or _pattern_label(p, vrows), indent=4,
                                 cells=cells, var_type=t))
        elif t == "dichotomous":
            lvl = next((r_.level for r_ in vrows if r_.context in ("tabulate_value",)), True)
            cells = {k: _fill(pats[0][1], ix, inf["groups"], v, lvl, fmt_override) for k, inf in info.items()}
            body.append(dict(variable=v, row_type="label", label=lab, indent=0, cells=cells, var_type=t))
        else:
            body.append(dict(variable=v, row_type="label", label=lab, indent=0, cells={}, var_type=t))
            levels = []
            for r_ in vrows:
                if r_.level not in levels and r_.level is not None:
                    levels.append(r_.level)
            for l in levels:
                cells = {k: _fill(pats[0][1], ix, inf["groups"], v, l, fmt_override) for k, inf in info.items()}
                body.append(dict(variable=v, row_type="level", label=_lvl(l), indent=4, cells=cells, var_type=t))
    g = GTable(cols, body, {}, col_info=info)
    g.types = types
    return g


def hierarchical_table(ard: ARD, variables, by, ctx, include=None, label=NULL, statistic=NULL, overall_col=False):
    cols, info = _columns(ard, by, overall_col)
    ix = _index(ard)
    include = include or variables
    types = {v: "categorical" for v in variables}
    labels = {}
    st = _for_var(statistic, variables[-1], variables, types, ctx, None)
    pat = _stat_patterns(st)[0][1] if st is not None else "{n} ({p}%)"
    body = []
    overall_rows = [r_ for r_ in ard.rows if r_.variable == "..ard_hierarchical_overall.."]
    if overall_rows:
        lab = _for_var(label, "..ard_hierarchical_overall..", variables + ["..ard_hierarchical_overall.."], types, ctx, None)
        cells = {k: _fill(pat, ix, inf["groups"], "..ard_hierarchical_overall..", True) for k, inf in info.items()}
        body.append(dict(variable="..ard_hierarchical_overall..", row_type="level",
                         label=_str1(lab) if lab is not None else "Number of patients with event", indent=0, cells=cells))
    for v in variables:
        lab = _for_var(label, v, variables, types, ctx, None)
        labels[v] = _str1(lab) if lab is not None else v
    # rows in the ARD's order: each combination of the hierarchy
    seen = []
    by_set = set(by)
    for r_ in ard.rows:
        if r_.context != "hierarchical" or r_.variable not in variables or r_.stat_name != "n":
            continue
        parents = tuple((g, _lvl(l)) for g, l in r_.groups if g not in by_set)
        key = parents + ((r_.variable, _lvl(r_.level)),)
        if key in seen:
            continue
        seen.append(key)
    # depth first: each level followed by the levels below it
    pos = {}
    for k in seen:
        for j in range(1, len(k) + 1):
            pos.setdefault(k[:j], len(pos))
    seen.sort(key=lambda k: tuple(pos.get(k[:j], 10 ** 9) for j in range(1, len(k) + 1)))
    for key in seen:
        depth = len(key) - 1
        var, lvl = key[-1]
        if var not in include and depth == len(variables) - 1:
            continue
        if var not in include:
            # a parent level shown as a header (no counts)
            body.append(dict(variable=var, row_type="label", label=lvl, indent=4 * depth, cells={}))
            continue
        parent_groups = [(g, l) for g, l in key[:-1]]
        cells = {}
        for k, inf in info.items():
            groups = inf["groups"] + [(g, _orig(ard, g, l)) for g, l in parent_groups]
            cells[k] = _fill(pat, ix, groups, var, _orig(ard, var, lvl))
        body.append(dict(variable=var, row_type="level", label=lvl, indent=4 * depth, cells=cells))
    g = GTable(cols, body, {}, kind="tbl_hierarchical", col_info=info)
    g.types = types
    return g


def _orig(ard, var, lvl_text):
    for r_ in ard.rows:
        if r_.variable == var and _lvl(r_.level) == lvl_text:
            return r_.level
        for g, l in r_.groups:
            if g == var and _lvl(l) == lvl_text:
                return l
    return lvl_text


# -- from an ARD ---------------------------------------------------------------------------------------------
def _ard_vars(ctx, q, ard: ARD):
    names = []
    for r_ in ard.rows:
        if r_.variable not in names:
            names.append(r_.variable)
        for g, _ in r_.groups:
            if g not in names:
                names.append(g)
    if q is None or q is NULL or q is MISSING_ARG:
        return None
    return select_names(q, _names_df(names), ctx, strict=False)


@r("tbl_ard_summary", "gtsummary::tbl_ard_summary", quote=("by", "include"), ctx=True)
def tbl_ard_summary(cards, by=None, statistic=NULL, type=NULL, label=NULL, missing="no", missing_text="Unknown",
                    missing_stat="{N_miss}", include=None, overall=False, _ctx=None):
    byv = _ard_vars(_ctx, by, cards) or []
    inc = _ard_vars(_ctx, include, cards)
    t = summary_table(cards, byv, _ctx, type, statistic, label, inc, _flag(overall))
    t.ards = {"tbl_ard_summary": cards}
    return t


@r("tbl_ard_hierarchical", "gtsummary::tbl_ard_hierarchical", quote=("variables", "by", "include"), ctx=True)
def tbl_ard_hierarchical(cards, variables=None, by=None, include=None, statistic=NULL, label=NULL, _ctx=None):
    vs = _ard_vars(_ctx, variables, cards)
    byv = _ard_vars(_ctx, by, cards) or []
    inc = _ard_vars(_ctx, include, cards)
    t = hierarchical_table(cards, vs, byv, _ctx, inc, label, statistic)
    t.ards = {"tbl_ard_hierarchical": cards}
    return t


# -- from data --------------------------------------------------------------------------------------------------
def _var_type(x: V):
    if x.t == "lgl":
        return "dichotomous"
    if x.t in ("num", "int"):
        vals = set(v for v in x.to_list() if v is not None)
        if vals <= {0, 1} and vals:
            return "dichotomous"
        return "continuous"
    return "categorical"


def _gt_formats(d: DF, var):
    """gtsummary's default digits: counts plain, percentages by style_percent,
    continuous statistics by the data (integers: no decimals for min / max / median)."""
    x = d.col(var)
    integer = x.t in ("int",) or (x.t == "num" and np.all(np.mod(as_numeric(x).a[~np.isnan(as_numeric(x).a)], 1) == 0))

    def pct(v):
        if v is None or (isinstance(v, float) and math.isnan(v)):
            return "NA"
        p = v * 100
        if p >= 10:
            return f"{round5(p, 0):.0f}"
        if p >= 0.1:
            return f"{round5(p, 1):.1f}"
        if p > 0:
            return "<0.1"
        return "0"

    def num(d_):
        return lambda v: "NA" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{round5(float(v), d_):.{d_}f}"

    out = {"p": pct, "n": num(0), "N": num(0), "N_nonmiss": num(0), "N_obs": num(0)}
    if integer:
        out.update(mean=num(1), sd=num(1), median=num(0) if True else num(1), min=num(0), max=num(0), p25=num(0), p75=num(0))
    else:
        out.update(mean=num(1), sd=num(1), median=num(1), min=num(1), max=num(1), p25=num(1), p75=num(1))
    return out


@r("tbl_summary", "gtsummary::tbl_summary", quote=("by", "include"), ctx=True)
def tbl_summary(data, by=None, label=NULL, statistic=NULL, digits=NULL, type=NULL, value=NULL, missing="ifany",
                missing_text="Unknown", missing_stat="{N_miss}", sort=NULL, percent=NULL, include=None, _ctx=None):
    d = as_df(data)
    byv = select_names(by, d, _ctx) if by is not None else []
    inc = select_names(include, d, _ctx) if include is not None else [n for n in d.names if n not in byv]
    inc = [v for v in inc if v not in byv]
    types = {v: _var_type(d.col(v)) for v in inc}
    for v in inc:
        t = _for_var(type, v, inc, types, _ctx, None)
        if t is not None:
            types[v] = _str1(t)
    rows = []
    for v in inc:
        if types[v] in ("continuous", "continuous2"):
            st = _for_var(statistic, v, inc, types, _ctx, None)
            pats = _stat_patterns(st) if st is not None else [(None, "{median} ({p25}, {p75})")]
            names = []
            for _, p in pats:
                names.extend(m for m in re.findall(r"\{(\w+)\}", p) if m not in names)
            names = ["N_nonmiss" if n == "N_nonmiss" else n for n in names]
            from .cards import StatSpec
            spec = StatSpec([n if n != "N_nonmiss" else "N" for n in names])
            rr = summary_rows(d, [v], byv, _ctx, None)
            rows.extend(r_ for r_ in rr)
            # N_nonmiss
            for groups, idx in _groups(d, byv):
                x = d.col(v).take(idx)
                rows.append(mk(groups, v, None, "summary", "N_nonmiss", int((~x.na).sum()), "N Non-missing"))
        elif types[v] == "dichotomous":
            x = d.col(v)
            vv = _for_var(value, v, inc, types, _ctx, None)
            target = rv.py(vv) if vv is not None else (True if x.t == "lgl" else 1)
            for groups, idx in _groups(d, byv):
                vals = [x.get(int(i)) for i in idx]
                nonmiss = [y for y in vals if y is not None]
                n = sum(1 for y in nonmiss if y == target)
                for s, val in (("n", n), ("N", len(nonmiss)), ("p", n / len(nonmiss) if nonmiss else None)):
                    rows.append(mk(groups, v, target, "tabulate_value", s, val))
        else:
            rows.extend(tabulate_rows(d, [v], byv, _ctx))
    for b in byv:
        rows.extend(tabulate_rows(d, [b], [], _ctx))
    rows.append(mk([], "..ard_total_n..", None, "total_n", "N", d.nrow))
    for v in inc:
        rows.append(mk([], v, None, "attributes", "label", d.label(v) or v, "Variable Label", lambda x: str(x)))
    ard = ARD(rows, {"by": byv})
    fmts = {}
    for v in inc:
        fmts.update(_gt_formats(d, v))
    default_stat = NULL
    t = summary_table(ard, byv, _ctx, NULL, statistic if statistic is not NULL else default_stat, label, inc, False,
                      d.nrow, _gt_formats(d, inc[0]) if inc else None, types_override=types)
    # per-variable formats
    _refill(t, ard, d, byv, _ctx, statistic, label, inc, types)
    t.ards = {"tbl_summary": ard}
    t.rebuild = lambda: tbl_summary(d, None, label, statistic, digits, type, value, missing, missing_text,
                                    missing_stat, sort, percent, Q(Lit(rv.chr_(inc)), None), _ctx=_ctx)
    t.header = "**{level}**  \nN = {n}"
    return t


def _refill(t: GTable, ard, d, byv, ctx, statistic, label, inc, types):
    ix = _index(ard)
    for b in t.body:
        v = b["variable"]
        if v not in types:
            continue
        f = _gt_formats(d, v)
        tp = types[v]
        default_stat = "{median} ({p25}, {p75})" if tp.startswith("continuous") else "{n} ({p}%)"
        st = _for_var(statistic, v, inc, types, ctx, None)
        pats = _stat_patterns(st) if st is not None else [(None, default_stat)]
        if tp == "continuous2" and b["row_type"] == "level":
            pat = next((p for nm, p in pats if (nm or _pattern_label(p, [r_ for r_ in ard.rows if r_.variable == v])) == b["label"]), pats[0][1])
            b["cells"] = {k: _fill(pat, ix, inf["groups"], v, None, f) for k, inf in t.col_info.items()}
        elif tp == "continuous" and b["row_type"] == "label":
            b["cells"] = {k: _fill(pats[0][1], ix, inf["groups"], v, None, f) for k, inf in t.col_info.items()}
        elif tp == "categorical" and b["row_type"] == "level":
            lvl = _orig(ard, v, b["label"])
            b["cells"] = {k: _fill(pats[0][1], ix, inf["groups"], v, lvl, f) for k, inf in t.col_info.items()}
        elif tp == "dichotomous":
            lvl = next((r_.level for r_ in ard.rows if r_.variable == v and r_.context == "tabulate_value"), True)
            b["cells"] = {k: _fill(pats[0][1], ix, inf["groups"], v, lvl, f) for k, inf in t.col_info.items()}


def _groups(d, byv):
    from .cards import _by_groups
    return _by_groups(d, byv)


@r("tbl_hierarchical", "gtsummary::tbl_hierarchical", quote=("variables", "by", "id", "include"), ctx=True)
def tbl_hierarchical(data, variables=None, id=None, denominator=NULL, by=None, include=None, statistic=NULL,
                     overall_row=False, label=NULL, digits=NULL, _ctx=None):
    d = as_df(data)
    vs = select_names(variables, d, _ctx)
    byv = select_names(by, d, _ctx) if by is not None else []
    idv = select_names(id, d, _ctx)[0]
    den = as_df(denominator) if denominator is not NULL and denominator is not None else None
    inc = select_names(include, d, _ctx) if include is not None else vs
    rows = hierarchical_rows(d, vs, byv, idv, den, _ctx, False, _flag(overall_row), inc)
    if den is not None:
        rows.append(mk([], "..ard_total_n..", None, "total_n", "N", den.nrow))
    ard = ARD(rows, {"variables": vs, "by": byv})
    t = hierarchical_table(ard, vs, byv, _ctx, inc, label, statistic)
    t.ards = {"tbl_hierarchical": ard}
    t.rebuild = lambda: tbl_hierarchical(d, Q(Lit(rv.chr_(vs)), None), Q(Lit(rv.chr_([idv])), None), denominator, None,
                                         Q(Lit(rv.chr_(inc)), None), statistic, overall_row, label, _ctx=_ctx)
    return t


@r("add_overall", "gtsummary::add_overall")
def add_overall(x, last=False, col_label=NULL, statistic=NULL, digits=NULL):
    if x.rebuild is None:
        return x
    ov = x.rebuild()
    out = x.copy()
    N = ov.col_info.get("stat_0", {}).get("n")
    lab = _str1(col_label, "**Overall**  \nN = {N}") if col_label is not NULL else "**Overall**  \nN = {N}"
    lab = lab.replace("{N}", str(N)).replace("{n}", str(N))
    ovmap = {(b["variable"], b["label"]): b["cells"].get("stat_0", "") for b in ov.body}
    for b in out.body:
        b["cells"]["stat_0"] = ovmap.get((b["variable"], b["label"]), "")
    col = ("stat_0", lab)
    out.columns = out.columns + [col] if _flag(last) else [out.columns[0], col] + out.columns[1:]
    out.col_info["stat_0"] = {"level": "Overall", "n": N, "groups": []}
    out.ards = dict(x.ards, add_overall=ov.ards.get(next(iter(ov.ards), ""), ARD()))
    return out


@r("tbl_stack", "gtsummary::tbl_stack")
def tbl_stack(tbls, group_header=NULL, quiet=False, tbl_ids=None):
    items = tbls.values if isinstance(tbls, RList) else [tbls]
    items = [t for t in items if isinstance(t, GTable)]
    if not items:
        raise RError("tbl_stack() needs gtsummary tables")
    base = items[0].copy()
    cols = list(base.columns)
    keys = [k for k, _ in cols]
    body = []
    ards = {}
    for k, t in enumerate(items, start=1):
        for c in t.columns:
            if c[0] not in keys:
                cols.append(c)
                keys.append(c[0])
        for b in t.body:
            body.append(dict(b, cells=dict(b["cells"]), tbl_id1=k))
        for nm, a in t.ards.items():
            ards.setdefault(nm, a)
    base.columns = cols
    base.body = body
    base.ards = ards
    base.kind = "tbl_stack"
    base.rebuild = None
    return base


@r("tbl_strata", "gtsummary::tbl_strata", quote=("strata",), ctx=True)
def tbl_strata(data, strata=None, _tbl_fun=None, *dots, tbl_fun=None, _sep=", ", _combine_with="tbl_merge",
               _header="**{strata}**", _ctx=None, **kw):
    d = as_df(data)
    sv = select_names(strata, d, _ctx)
    fn = tbl_fun if tbl_fun is not None else _tbl_fun
    if fn is None:
        fn = kw.get(".tbl_fun")
    f = lambda_of(fn) if isinstance(fn, Formula) else fn
    x = d.col(sv[0])
    levels = [l for l in _levels(x) if l in set(x.to_list())]
    parts = []
    for l in levels:
        sub = d.where(np.array([v == l for v in x.to_list()], bool))
        parts.append((l, _ctx.call(f, sub)))
    return _merge(parts)


def _merge(parts):
    """Strata side by side: each stratum's columns, headed by the stratum."""
    first = parts[0][1].copy()
    cols = [first.columns[0]]
    spanners = [("", 1)]
    rows = {}
    order = []
    for k, (lvl, t) in enumerate(parts):
        keys = [(f"{c}_{k + 1}", lab) for c, lab in t.columns[1:]]
        cols.extend(keys)
        spanners.append((str(lvl), len(keys)))
        for b in t.body:
            key = (b["variable"], b["label"], b["row_type"])
            if key not in rows:
                rows[key] = dict(b, cells={})
                order.append(key)
            for (c, _), (c2, _) in zip(t.columns[1:], keys):
                rows[key]["cells"][c2] = b["cells"].get(c, "")
    first.columns = cols
    first.body = [rows[k] for k in order]
    first.spanners = spanners
    first.kind = "tbl_strata"
    first.ards = {k: a for _, t in parts for k, a in t.ards.items()}
    first.parts = parts
    return first


@r("tbl_strata_nested_stack", "gtsummary::tbl_strata_nested_stack", quote=("strata",), ctx=True)
def tbl_strata_nested_stack(data, strata=None, _tbl_fun=None, *dots, tbl_fun=None, quiet=False, _ctx=None, **kw):
    d = as_df(data)
    sv = select_names(strata, d, _ctx)
    fn = tbl_fun if tbl_fun is not None else (_tbl_fun if _tbl_fun is not None else kw.get(".tbl_fun"))
    f = lambda_of(fn) if isinstance(fn, Formula) else fn
    from .cards import _by_groups
    out = None
    body = []
    prev = None
    for groups, idx in _by_groups(d, sv):
        if not len(idx):
            continue
        sub = d.take(idx)
        t = _ctx.call(f, sub)
        if out is None:
            out = t.copy()
        changed = False
        for k, (g, l) in enumerate(groups):
            changed = changed or prev is None or prev[k] != (g, l)
            if changed:
                body.append(dict(variable=g, row_type="label", label=str(l), indent=4 * k, cells={}))
        prev = groups
        for b in t.body:
            body.append(dict(b, cells=dict(b["cells"]), indent=b["indent"] + 4 * len(groups)))
    if out is None:
        raise RError("tbl_strata_nested_stack(): no data")
    out.body = body
    out.kind = "tbl_strata_nested_stack"
    return out


# -- modify ----------------------------------------------------------------------------------------------------
def _cols_sel(t: GTable, q, ctx):
    keys = [k for k, _ in t.columns]
    if q is None or q is NULL or q is MISSING_ARG:
        return keys
    df = _names_df(keys)
    return select_names(q, df, ctx, extra_selectors=_selectors({}, keys[1:]), strict=False)


def _rows_sel(t: GTable, q, ctx):
    if q is None or q is NULL or q is MISSING_ARG:
        return [True] * len(t.body)
    body = t.body_df()
    v = ctx.mask(q, body)
    return [bool(x) for x in rv.truthy_mask(rv.rep_len(_v(v), body.nrow))]


@r("modify_header", "gtsummary::modify_header", ctx=True)
def modify_header(x, *dots, text_interpret="md", quiet=None, update=None, _ctx=None):
    out = x.copy()
    keys = [k for k, _ in out.columns]
    for name, v in dots_split(dots):
        if isinstance(v, Formula):
            lhs = v.lhs
            sel = select_names(Q(lhs, v.env), _names_df(keys), _ctx, extra_selectors=_selectors({}, keys[1:]), strict=False)
            val = _str1(_ctx.interp.eval(v.rhs, v.env))
            targets = sel
        else:
            targets = [name if name in keys or name != (getattr(out, "col_names", [None])[0]) else "label"]
            val = _str1(v)
        for k in targets:
            for i, (ck, lab) in enumerate(out.columns):
                if ck == k:
                    info = out.col_info.get(k, {})
                    txt = val.replace("{level}", str(info.get("level", ""))).replace("{n}", str(info.get("n", ""))).replace(
                        "{N}", str(info.get("n", "")))
                    out.columns[i] = (ck, txt)
    return out


@r("modify_indent", "gtsummary::modify_indent", quote=("columns", "rows"), ctx=True)
def modify_indent(x, columns=None, rows=None, indent=4, double_indent=None, undo=None, _ctx=None):
    out = x.copy()
    sel = _rows_sel(out, rows, _ctx)
    ind = int(_num1(indent, 4))
    for b, s in zip(out.body, sel):
        if s:
            b["indent"] = ind
    return out


@r("modify_table_body", "gtsummary::modify_table_body", ctx=True)
def modify_table_body(x, fun, *dots, _ctx=None):
    out = x.copy()
    body = out.body_df()
    f = lambda_of(fun) if isinstance(fun, Formula) else fun
    res = _ctx.call(f, body)
    if isinstance(res, DF):
        keep = as_character(res.col("label")).to_list() if res.has("label") else None
        vars_ = as_character(res.col("variable")).to_list() if res.has("variable") else None
        if keep is not None:
            pairs = list(zip(vars_, keep)) if vars_ else None
            out.body = [b for b in out.body if (b["variable"], b["label"]) in pairs] if pairs else out.body
    return out


@r("modify_post_fmt_fun", "gtsummary::modify_post_fmt_fun", quote=("columns", "rows"), ctx=True)
def modify_post_fmt_fun(x, fmt_fun, columns=None, rows=None, _ctx=None):
    out = x.copy()
    keys = _cols_sel(out, columns, _ctx)
    f = lambda_of(fmt_fun) if isinstance(fmt_fun, Formula) else fmt_fun
    for b in out.body:
        for k in keys:
            if k in b["cells"]:
                b["cells"][k] = _str1(_ctx.call(f, rv.chr_([b["cells"][k]])))
    return out


@r("add_stat_label", "gtsummary::add_stat_label", ctx=True)
def add_stat_label(x, location=NULL, label=NULL, _ctx=None):
    return x


@r("add_variable_group_header", "gtsummary::add_variable_group_header", quote=("variables",), ctx=True)
def add_variable_group_header(x, header, variables=None, indent=4, _ctx=None):
    out = x.copy()
    vs = [b["variable"] for b in out.body]
    sel = select_names(variables, _names_df(list(dict.fromkeys(vs))), _ctx,
                       extra_selectors=_selectors(getattr(x, "types", {})), strict=False)
    body = []
    done = False
    for b in out.body:
        if b["variable"] in sel and not done:
            body.append(dict(variable="..group..", row_type="label", label=_str1(header), indent=0, cells={}))
            done = True
        if b["variable"] in sel:
            b = dict(b, indent=b["indent"] + int(_num1(indent, 4)))
        body.append(b)
    out.body = body
    return out


@r("modify_footnote_header", "gtsummary::modify_footnote_header")
def modify_footnote_header(x, footnote=NULL, columns=None, replace=True, text_interpret="md"):
    out = x.copy()
    out.footnotes = [_str1(footnote)] if footnote is not NULL else out.footnotes
    return out


@r("remove_footnote_header", "gtsummary::remove_footnote_header", "modify_missing_symbol",
   "gtsummary::modify_missing_symbol", "modify_column_alignment", "gtsummary::modify_column_alignment",
   "modify_spanning_header", "gtsummary::modify_spanning_header", "bold_labels", "gtsummary::bold_labels",
   "italicize_levels", "modify_caption", "gtsummary::modify_caption", quote=("dots",))
def _cosmetic(x, *dots):
    # presentation only (footnotes, alignment, missing symbols): Zeal's HTML keeps its own
    return x


@r("sort_hierarchical", "gtsummary::sort_hierarchical")
def sort_hierarchical(x, sort="descending"):
    out = x.copy()

    def score(b):
        tot = 0
        for c in b["cells"].values():
            m = re.match(r"\s*(\d+)", c or "")
            tot += int(m.group(1)) if m else 0
        return tot

    # sort level rows within their parent (stable), keeping the overall row first
    head = [b for b in out.body if b["variable"] == "..ard_hierarchical_overall.."]
    rest = [b for b in out.body if b["variable"] != "..ard_hierarchical_overall.."]
    blocks = []
    for b in rest:
        if b["indent"] == min((r_["indent"] for r_ in rest), default=0):
            blocks.append([b])
        elif blocks:
            blocks[-1].append(b)
        else:
            blocks.append([b])
    blocks.sort(key=lambda bl: -score(bl[0]))
    for bl in blocks:
        kids = sorted(bl[1:], key=lambda b: -score(b))
        bl[1:] = kids
    out.body = head + [b for bl in blocks for b in bl]
    return out


@r("filter_hierarchical", "gtsummary::filter_hierarchical", quote=("filter",), ctx=True)
def filter_hierarchical(x, filter=None, keep_empty=False, var=None, _ctx=None):
    out = x.copy()
    ard = next(iter(x.ards.values()), None)
    if ard is None:
        return out
    keep = []
    for b in out.body:
        if b["row_type"] != "level" or b["variable"] == "..ard_hierarchical_overall..":
            keep.append(b)
            continue
        ns = [r_.stat for r_ in ard.rows if r_.variable == b["variable"] and _lvl(r_.level) == b["label"] and r_.stat_name == "n" and r_.groups]
        Ns = [r_.stat for r_ in ard.rows if r_.variable == b["variable"] and _lvl(r_.level) == b["label"] and r_.stat_name == "N" and r_.groups]
        df = DF({"n": rv.num(ns), "N": rv.num(Ns)}, len(ns))
        v = _ctx.mask(filter, df)
        if rv.is_true(v):
            keep.append(b)
    out.body = keep
    return out


@r("gather_ard", "gtsummary::gather_ard")
def gather_ard(x):
    if isinstance(x, GTable) and getattr(x, "parts", None):
        return RList([RList(list(t.ards.values()), list(t.ards.keys())) for _, t in x.parts])
    return RList(list(x.ards.values()), list(x.ards.keys()))


@r("as_gtsummary", "gtsummary::as_gtsummary")
def as_gtsummary(table_body, *dots):
    d = as_df(table_body)
    cols = [("label", d.names[0])] + [(n, n) for n in d.names[1:]]
    body = []
    for i in range(d.nrow):
        cells = {n: _cell_text(d.cols[n], i) for n in d.names[1:]}
        body.append(dict(variable=d.names[0], row_type="level", label=_cell_text(d.cols[d.names[0]], i), indent=0,
                         cells=cells))
    cols = [(d.names[0], d.names[0])] + cols[1:]
    t = GTable([("label", d.names[0])] + [(n, n) for n in d.names[1:]], body, {}, kind="as_gtsummary")
    t.col_names = d.names
    return t


def _cell_text(v, i):
    from ..listings import cell_text
    return cell_text(v, i)


__all__ = ["GTable", "to_text", "to_html"]
