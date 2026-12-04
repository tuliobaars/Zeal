# SPDX-License-Identifier: MIT
"""ggplot2 and lattice, as R functions (drawn by zeal.tlg.plots)."""
from __future__ import annotations

import numpy as np

from ...r.ast import Call, Sym
from .. import plots as P
from .. import vec as rv
from ..frame import as_df
from ..interp import Formula
from ..rfun import MISSING_ARG, Named, Q, dots_split, r
from ..vec import NULL, RError, RList, V, as_character, as_numeric
from .base import _flag, _num1, _str1, _v


class _Blank:
    def __repr__(self):
        return "element_blank()"


BLANK = _Blank()


@r("aes", "ggplot2::aes", quote=("dots", "x", "y"))
def aes(x=None, y=None, *dots):
    m = {}
    if x is not None:
        m["x"] = x
    if y is not None:
        m["y"] = y
    for d in dots:
        if isinstance(d, Named):
            m[_aes_name(d.name)] = d.value
    return P.Aes(m)


def _aes_name(n):
    return {"color": "colour", "col": "colour"}.get(n, n)


@r("ggplot", "ggplot2::ggplot", ctx=True)
def ggplot(data=NULL, mapping=NULL, *dots, _ctx=None):
    if isinstance(data, P.Aes):
        data, mapping = NULL, data
    return P.GG(None if data is NULL else as_df(data), mapping if isinstance(mapping, P.Aes) else P.Aes({}), _ctx)


def _params(dots, kw):
    out = {}
    for n, v in dots_split(dots):
        if n:
            out[n] = _param_value(v)
    for k, v in kw.items():
        if v is not None and v is not NULL and v is not MISSING_ARG:
            out[k.replace("_", ".") if k.startswith("outlier") else k] = _param_value(v)
    return out


def _param_value(v):
    if isinstance(v, V):
        x = rv.py(v)
        return rcolor(x) if isinstance(x, str) else x
    return v


def rcolor(x):
    """R's colour names that matplotlib does not know (grey0..grey100)."""
    import re as _re
    m = _re.fullmatch(r"gr[ae]y(\d{1,3})", x)
    if m:
        k = round(int(m.group(1)) * 255 / 100)
        return f"#{k:02x}{k:02x}{k:02x}"
    return x


def _layer(geom):
    def f(mapping=NULL, data=NULL, *dots, position=None, **kw):
        m = mapping if isinstance(mapping, P.Aes) else None
        params = _params(dots, kw)
        if isinstance(position, P.PositionDodge):
            params["position"] = position
        elif isinstance(position, V) and _str1(position) == "dodge":
            params["position"] = P.PositionDodge(0.9)
        return P.Layer(geom, params, m, None if data is NULL else data)
    return f


for _g, _names in [("line", ["geom_line"]), ("point", ["geom_point"]), ("col", ["geom_col", "geom_bar"]),
                   ("boxplot", ["geom_boxplot"]), ("errorbar", ["geom_errorbar"]), ("step", ["geom_step"])]:
    for _n in _names:
        r(_n, f"ggplot2::{_n}")(_layer(_g))


@r("geom_vline", "ggplot2::geom_vline")
def geom_vline(mapping=NULL, data=NULL, *dots, xintercept=0, linetype=None, colour=None, color=None, linewidth=None):
    return P.Layer("vline", {"xintercept": _num1(xintercept, 0), "colour": rcolor(_str1(colour or color)) if (colour or color) else "#77807B"})


@r("geom_hline", "ggplot2::geom_hline")
def geom_hline(mapping=NULL, data=NULL, *dots, yintercept=0, linetype=None, colour=None, color=None, linewidth=None):
    return P.Layer("hline", {"yintercept": _num1(yintercept, 0), "colour": rcolor(_str1(colour or color)) if (colour or color) else "#77807B"})


@r("stat_summary", "ggplot2::stat_summary")
def stat_summary(mapping=NULL, data=NULL, *dots, geom="pointrange", fun=NULL, fun_data=NULL, position=None, **kw):
    g = _str1(geom, "point")
    params = _params(dots, kw)
    if isinstance(position, P.PositionDodge):
        params["position"] = position
    kind = "summary_errorbar" if g == "errorbar" else "summary_point"
    return P.Layer(kind, params, mapping if isinstance(mapping, P.Aes) else None)


@r("position_dodge", "ggplot2::position_dodge")
def position_dodge(width=0.9, preserve=None):
    return P.PositionDodge(_num1(width, 0.9))


@r("facet_wrap", "ggplot2::facet_wrap")
def facet_wrap(facets, nrow=None, ncol=None, scales="fixed", *dots):
    var = None
    if isinstance(facets, Formula):
        e = facets.rhs
        var = e.name if isinstance(e, Sym) else None
    elif isinstance(facets, V):
        var = _str1(facets)
    if var is None:
        raise RError("facet_wrap(): one facetting variable (~VAR) is supported")
    return P.Facet(var, _str1(scales, "fixed"), int(_num1(ncol)) if ncol is not None else None)


@r("facet_grid", "ggplot2::facet_grid")
def facet_grid(rows=None, cols=None, scales="fixed", *dots):
    f = rows if isinstance(rows, Formula) else cols
    e = f.rhs if isinstance(f, Formula) else None
    if isinstance(e, Call) and e.fname == "." and False:
        pass
    var = e.name if isinstance(e, Sym) and e.name != "." else (f.lhs.name if isinstance(f, Formula) and isinstance(f.lhs, Sym) else None)
    return P.Facet(var, _str1(scales, "fixed"))


@r("scale_y_log10", "ggplot2::scale_y_log10")
def scale_y_log10(*dots, **kw):
    return P.Component("scale", {"y": "log10"})


@r("scale_x_log10", "ggplot2::scale_x_log10")
def scale_x_log10(*dots, **kw):
    return P.Component("scale", {"x": "log10"})


@r("scale_colour_manual", "scale_color_manual", "scale_fill_manual", "scale_x_continuous", "scale_y_continuous",
   "scale_x_discrete", "scale_y_discrete", "coord_cartesian", "guides")
def _scale_noop(*dots, **kw):
    return P.Component("scale", {})


@r("labs", "ggplot2::labs")
def labs(*dots, **kw):
    out = {}
    for n, v in dots_split(dots):
        out[_aes_name(n)] = None if v is NULL else _str1(v)
    for k, v in kw.items():
        out[_aes_name(k)] = None if v is NULL else _str1(v)
    return P.Component("labs", out)


@r("xlab", "ggplot2::xlab")
def xlab(label):
    return P.Component("labs", {"x": _str1(label)})


@r("ylab", "ggplot2::ylab")
def ylab(label):
    return P.Component("labs", {"y": _str1(label)})


@r("ggtitle", "ggplot2::ggtitle")
def ggtitle(label, subtitle=None):
    return P.Component("labs", {"title": _str1(label)})


@r("theme_minimal", "ggplot2::theme_minimal")
def theme_minimal(base_size=11, base_family=""):
    return P.Component("theme", {"base": "minimal", "base_size": _num1(base_size, 11)})


@r("theme_bw", "ggplot2::theme_bw", "theme_classic", "theme_light")
def theme_bw(base_size=11, base_family=""):
    return P.Component("theme", {"base": "bw", "base_size": _num1(base_size, 11)})


@r("element_blank", "ggplot2::element_blank")
def element_blank():
    return BLANK


@r("element_text", "ggplot2::element_text")
def element_text(*dots, angle=0, hjust=None, vjust=None, size=None, face=None, colour=None):
    return {"angle": _num1(angle, 0)}


@r("theme", "ggplot2::theme")
def theme(*dots):
    out = {}
    for n, v in dots_split(dots):
        if v is BLANK:
            out[n] = "blank"
        elif isinstance(v, dict):
            out[n + ".angle"] = v.get("angle", 0)
        elif isinstance(v, V):
            out[n] = _str1(v)
    return P.Component("theme", out)


@r("reorder", "stats::reorder")
def reorder(x, X, FUN=None, *dots):
    xv = _v(x)
    xn = as_numeric(_v(X)).a
    s = as_character(xv)
    groups = {}
    for i in range(len(s)):
        if s.na[i]:
            continue
        groups.setdefault(s.a[i], []).append(xn[i])
    scores = {k: float(np.nanmean(v)) for k, v in groups.items()}
    levels = sorted(scores, key=lambda k: (scores[k], rv.sort_key_str(k)))
    return rv.factor(xv, levels)


# -- lattice ------------------------------------------------------------------------------------------
@r("xyplot", "lattice::xyplot", quote=("groups",), ctx=True)
def xyplot(x, data=NULL, *dots, groups=None, type="p", scales=NULL, auto_key=NULL, xlab=NULL, ylab=NULL, main=NULL,
           _ctx=None):
    if not isinstance(x, Formula):
        raise RError("xyplot() needs a formula y ~ x | panel")
    df = as_df(data)
    rhs = x.rhs
    panel_var = None
    if isinstance(rhs, Call) and rhs.fname == "|":
        panel_var = rhs.args[1].value.name
        rhs = rhs.args[0].value
    yv = as_numeric(_ctx.mask(Q(x.lhs, x.env), df)).a
    xv = as_numeric(_ctx.mask(Q(rhs, x.env), df)).a
    gv = as_character(_ctx.mask(groups, df)) if groups is not None else None
    pv = as_character(df.col(panel_var)) if panel_var else None
    types = rv.strs(type)
    free = False
    if isinstance(scales, RList):
        yy = scales.get("y")
        if isinstance(yy, RList) and _str1(yy.get("relation"), "same") == "free":
            free = True
    title = _str1(main, "") if main is not NULL else ""
    xl = _str1(xlab, "") if xlab is not NULL else ""
    yl = _str1(ylab, "") if ylab is not NULL else ""

    def draw(plt, width, height):
        panels = rv.levels_of(df.col(panel_var)) if panel_var else [None]
        fig, axes = plt.subplots(1, len(panels), figsize=(width, height), squeeze=False, sharey=not free)
        glevels = rv.levels_of(_ctx.mask(groups, df)) if groups is not None else [None]
        handles = {}
        for k, pnl in enumerate(panels):
            ax = axes[0][k]
            pm = np.ones(len(yv), bool) if pnl is None else (pv.a == pnl)
            for gi, g in enumerate(glevels):
                m = pm & (np.ones(len(yv), bool) if g is None else (gv.a == g))
                o = np.argsort(xv[m], kind="stable")
                col = P.PALETTE[gi % len(P.PALETTE)]
                style = "-o" if ("b" in types or "o" in types) else ("-" if "l" in types else "o")
                h, = ax.plot(xv[m][o], yv[m][o], style, color=col, markersize=4)
                handles[g] = h
            if pnl is not None:
                ax.set_title(pnl, fontsize=10)
            P.style(ax)
            ax.set_xlabel(xl)
        axes[0][0].set_ylabel(yl)
        if title:
            fig.suptitle(title, x=0.02, ha="left")
        if groups is not None:
            fig.legend(list(handles.values()), [str(h) for h in handles], loc="lower center",
                       ncol=min(3, len(handles)), frameon=False, bbox_to_anchor=(0.5, -0.05))
        fig.tight_layout()
        return fig

    return P.Figure(draw, title, "lattice")


__all__ = ["BLANK"]
