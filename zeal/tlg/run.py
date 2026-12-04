# SPDX-License-Identifier: MIT
"""Running the canvas's R blocks in Python, and showing what they give.

``Evaluator`` evaluates one graph node at a time with the interpreter
(zeal.tlg.interp): its expression is Gen 4's (node_expr(): the call with
its arguments, piped from its input), the values of the blocks above are
bound to internal names, a named block (``adsl <- ...``) to its name too.
zeal.graph.run() hands it every node that is not one of Zeal's ADaM blocks.

``kind_of`` / ``status_of`` describe a value for the canvas (data, table,
listing, plot, layout, value); ``to_html`` / ``to_text`` render it.
"""
from __future__ import annotations

import html
import json

import numpy as np
import pandas as pd

from ..r import parse
from ..r.ast import Sym
from ..r.graph import node_expr
from . import lib  # noqa: F401  (registers the R functions)
from . import listings as L
from . import plots as P
from . import rtables as RT
from . import vec as rv
from .frame import DF
from .interp import _NOT_FOUND, Env, Interp, Lit
from .lib import gtsummary as GT
from .lib.cards import ARD
from .vec import NULL, RError, V


class Evaluator:
    """The interpreter of one run: the datasets, then each block's value."""

    def __init__(self, datasets: dict):
        self.datasets = datasets
        self.interp = Interp(_DatasetEnv(datasets))
        self.env = self.interp.globals

    def value_in(self, v):
        """A value for R: pandas data frames become DF (once)."""
        return _as_r(v)

    def eval_node(self, n: dict, values: dict, var_of=None):
        for k, v in values.items():
            self.env.vars[f".z_{k}"] = _as_r(v)
        var = (lambda j: f".z_{j}") if var_of is None else var_of
        if n.get("type") == "code":
            out = NULL
            for st in parse(n["code"]).statements:
                out = self.interp.eval(st.expr, self.env)
            return out
        inp = None
        if n.get("input") is not None and n["input"] in values:
            inp = Lit(_as_r(values[n["input"]]))
        e = node_expr(n, var, input=inp)
        out = self.interp.eval(e, self.env)
        if n.get("name"):
            self.env.vars[n["name"]] = out
        return out

    def bind(self, name, value):
        self.env.vars[name] = _as_r(value)


class _DatasetEnv(Env):
    """The global environment: the datasets, converted to DF when first read."""

    def __init__(self, datasets):
        super().__init__({}, None, "global")
        self.src = datasets

    def get_local(self, name):
        v = self.vars.get(name, _NOTHING)
        if v is not _NOTHING:
            return v
        if name in self.src:
            d = _as_r(self.src[name])
            self.vars[name] = d
            return d
        return _NOTHING


_NOTHING = _NOT_FOUND
_CACHE: dict = {}


def _as_r(v):
    if isinstance(v, pd.DataFrame):
        k = id(v)
        hit = _CACHE.get(k)
        if hit is not None and hit[0] is v:
            return hit[1]
        d = DF.from_pandas(v)
        if len(_CACHE) > 64:
            _CACHE.clear()
        _CACHE[k] = (v, d)
        return d
    return v


def as_pandas(v):
    """A value for Zeal's Python blocks: DF becomes a pandas data frame."""
    if isinstance(v, DF):
        return v.to_pandas()
    if isinstance(v, ARD):
        return v.as_data_frame().to_pandas()
    return v


# the R packages Zeal's runtime knows (the functions of the 139 + 33 templates, zeal.tlg.lib)
RUNTIME_PACKAGES = {"base", "stats", "utils", "methods", "graphics", "grDevices", "magrittr", "dplyr", "tidyr", "tibble",
                    "forcats", "stringr", "purrr", "lubridate", "tern", "rtables", "formatters", "rlistings", "tern.mmrm",
                    "rbmi", "cards", "cardx", "gtsummary", "ggplot2", "lattice", "nestcolor", "broom", "survival",
                    "random.cdisc.data", "zeal"}


def missing_packages(packages) -> list[str]:
    """The packages of a graph (its library() calls) Zeal's runtime does not know."""
    if isinstance(packages, str):  # one package: a string in the graph's JSON (R unboxes vectors of one)
        packages = [packages]
    return [p for p in (packages or []) if p not in RUNTIME_PACKAGES]


# -- describing values ---------------------------------------------------------------------------
def kind_of(v) -> str:
    if isinstance(v, (pd.DataFrame, DF, ARD)):
        return "data"
    if isinstance(v, L.Listing):
        return "listing"
    if isinstance(v, (RT.Table, GT.GTable)):
        return "table"
    if isinstance(v, RT.Layout) or hasattr(v, "make"):
        return "layout"
    if isinstance(v, P.Plot):
        return "plot"
    return "value"


def schema_of_df(d: DF, max_levels=200) -> list:
    out = []
    for name, v in d.cols.items():
        t = {"lgl": "lgl", "int": "int", "num": "num", "chr": "chr", "fct": "fct", "date": "date", "dttm": "dttm",
             "list": "other"}[v.t]
        col = {"n": name, "l": v.attrs.get("label"), "t": t}
        if t in ("fct",):
            col["v"] = list(v.levels)[:max_levels]
        elif t in ("chr", "lgl"):
            vals = sorted({str(x) for x in rv.as_character(v).where(~v.na).to_list()})
            if len(vals) <= max_levels:
                col["v"] = vals
        elif t in ("num", "int"):
            a = rv.as_numeric(v).a
            a = a[~np.isnan(a)]
            if len(a):
                col["r"] = [int(a.min()), int(a.max())] if t == "int" else [float(a.min()), float(a.max())]
        out.append(col)
    return out


def describe(v) -> dict:
    """The status fields of a value (kind, rows, cols, info)."""
    k = kind_of(v)
    if isinstance(v, DF):
        return {"kind": "data", "rows": v.nrow, "cols": len(v.cols)}
    if isinstance(v, ARD):
        return {"kind": "data", "rows": len(v.rows), "cols": 8, "info": "ARD"}
    if isinstance(v, L.Listing):
        return {"kind": "listing", "rows": v.df.nrow, "cols": len(v.cols())}
    if isinstance(v, RT.Table):
        return {"kind": "table", "rows": len(v.flat()), "cols": len(v.cols)}
    if isinstance(v, GT.GTable):
        return {"kind": "table", "rows": len(v.body), "cols": len(v.columns) - 1}
    if k == "layout":
        return {"kind": "layout"}
    if k == "plot":
        return {"kind": "plot"}
    return {"kind": "value", "info": _info(v)}


def _info(v):
    if isinstance(v, V):
        vals = v.to_list()
        if len(vals) == 1:
            return repr(vals[0]) if isinstance(vals[0], str) else str(vals[0])
        return f"{len(vals)} values: " + ", ".join(str(x) for x in vals[:6]) + ("…" if len(vals) > 6 else "")
    if v is NULL:
        return "NULL"
    from .vec import RList
    if isinstance(v, RList):
        names = [n for n in (v.names or []) if n]
        return "list: " + ", ".join(names[:6]) + ("…" if len(names) > 6 else "") if names else f"list of {len(v)}"
    return type(v).__name__


# -- rendering --------------------------------------------------------------------------------------
def df_html(d: DF, rows=50) -> str:
    e = html.escape
    n = min(d.nrow, rows)
    head = "".join(f'<th title="{e(d.label(c) or "")}">{e(c)}</th>' for c in d.names)
    body = []
    for i in range(n):
        body.append("<tr>" + "".join(f"<td>{e(L.cell_text(v, i))}</td>" for v in d.cols.values()) + "</tr>")
    more = f'<p class="zeal-more">{d.nrow - n} more rows</p>' if d.nrow > n else ""
    return f'<div class="zeal-df"><table><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table>{more}</div>'


def to_html(v, rows=50) -> str:
    if isinstance(v, pd.DataFrame):
        v = _as_r(v)
    if isinstance(v, DF):
        return df_html(v, rows)
    if isinstance(v, ARD):
        return df_html(v.as_data_frame().copy(cols={k: x for k, x in v.as_data_frame().cols.items() if k != "..ard_row.."}), rows)
    if isinstance(v, RT.Table):
        return RT.to_html(v)
    if isinstance(v, GT.GTable):
        return GT.to_html(v)
    if isinstance(v, L.Listing):
        return L.to_html(v, max_rows=max(rows, 200))
    if isinstance(v, P.Plot):
        return f'<figure class="zeal-plot">{P.render(v)}</figure>'
    if kind_of(v) == "layout":
        return '<p class="zeal-note">A table layout: connect it to build_table() to see the table.</p>'
    return f"<pre>{html.escape(_info(v))}</pre>"


def to_text(v) -> str:
    if isinstance(v, pd.DataFrame):
        v = _as_r(v)
    if isinstance(v, RT.Table):
        return RT.to_text(v)
    if isinstance(v, GT.GTable):
        return GT.to_text(v)
    if isinstance(v, L.Listing):
        return L.to_text(v)
    if isinstance(v, DF):
        return v.to_pandas().to_string()
    if isinstance(v, ARD):
        return to_text(v.as_data_frame())
    if isinstance(v, P.Plot):
        return f"<plot: {v.title}>"
    return _info(v)


def run_code(code: str, datasets: dict):
    """Run R code (a template's) on the datasets: (the environment's variables, `result`)."""
    ev = Evaluator(datasets)
    ev.interp.run(code, ev.env)
    return ev.env.vars, ev.env.vars.get("result")


__all__ = ["Evaluator", "kind_of", "describe", "to_html", "to_text", "run_code", "schema_of_df", "as_pandas",
           "RError", "json", "Sym"]
