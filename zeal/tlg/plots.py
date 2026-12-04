# SPDX-License-Identifier: MIT
"""Graphs: a ggplot2 subset, lattice's xyplot(), and tern's g_* graphs,
drawn with matplotlib as SVG in Zeal's colours.

ggplot() builds a plot object layer by layer (``+``); nothing is drawn until
the plot is rendered (``render_svg``). The geoms the templates use: line,
point, col, boxplot, errorbar, step, vline, stat_summary (mean / mean CI),
with facet_wrap(), dodging, log scales, labs() and the minimal / bw themes.
"""
from __future__ import annotations

import io
import math
from dataclasses import dataclass, field

import numpy as np

from . import vec as rv
from .frame import DF, as_df
from .vec import RError, V, as_character, as_numeric

PALETTE = ["#39909B", "#84579B", "#4E8C6D", "#B85E63", "#1F6F79", "#AE86C3", "#7DC7A1", "#5E6561"]
MINT, INK = "#91E0B7", "#2C3530"


def _mpl():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    matplotlib.rcParams["svg.hashsalt"] = "zeal"
    matplotlib.rcParams["svg.fonttype"] = "none"
    matplotlib.rcParams["font.family"] = ["DejaVu Sans"]
    return plt


def fig_png(fig) -> bytes:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", dpi=90)
    _mpl().close(fig)
    return buf.getvalue()


def fig_svg(fig) -> str:
    buf = io.StringIO()
    fig.savefig(buf, format="svg", bbox_inches="tight", metadata={"Date": None, "Creator": "Zeal"})
    _mpl().close(fig)
    s = buf.getvalue()
    i = s.find("<svg")
    return s[i:] if i >= 0 else s


class Plot:
    """Anything that renders to SVG."""

    r_class = ("gg", "ggplot")
    title = ""

    def render_svg(self, width=8.0, height=5.0) -> str:  # pragma: no cover - abstract
        raise NotImplementedError

    def __repr__(self):
        return f"<{type(self).__name__} {self.title!r}>"


# -- ggplot ---------------------------------------------------------------------------------------
@dataclass
class Aes:
    mapping: dict  # aesthetic -> Q / str


@dataclass
class Layer:
    geom: str
    params: dict = field(default_factory=dict)
    mapping: Aes | None = None
    data: object = None


@dataclass
class Facet:
    var: str
    scales: str = "fixed"
    ncol: int | None = None


@dataclass
class Component:
    kind: str  # labs, theme, scale, coord
    params: dict = field(default_factory=dict)


@dataclass
class PositionDodge:
    width: float = 0.9


class GG(Plot):
    r_class = ("gg", "ggplot")

    def __init__(self, data, mapping, ctx):
        self.data = as_df(data) if data is not None else None
        self.mapping = mapping or Aes({})
        self.layers: list[Layer] = []
        self.facet: Facet | None = None
        self.labels: dict = {}
        self.theme: dict = {"base": "minimal"}
        self.scales: dict = {}
        self.ctx = ctx

    @property
    def title(self):
        return self.labels.get("title", "")

    def __add__(self, comp):
        return self.r_add(comp)

    def r_add(self, comp):
        import copy
        out = copy.copy(self)
        out.layers = list(self.layers)
        out.labels = dict(self.labels)
        out.theme = dict(self.theme)
        out.scales = dict(self.scales)
        if isinstance(comp, Layer):
            out.layers.append(comp)
        elif isinstance(comp, Facet):
            out.facet = comp
        elif isinstance(comp, Component):
            if comp.kind == "labs":
                out.labels.update(comp.params)
            elif comp.kind == "theme":
                out.theme.update(comp.params)
            elif comp.kind == "scale":
                out.scales.update(comp.params)
        elif isinstance(comp, list):
            for c in comp:
                out = out.r_add(c)
        elif comp is None:
            pass
        else:
            raise RError(f"cannot add {type(comp).__name__} to a ggplot")
        return out

    # -- evaluation -------------------------------------------------------------------
    def _eval(self, df: DF, mapping: dict):
        out = {}
        for k, q in mapping.items():
            if q is None:
                continue
            if isinstance(q, str):
                if df.has(q):
                    out[k] = df.col(q)
                    continue
            v = self.ctx.mask(q, df)
            out[k] = rv.rep_len(v, df.nrow) if isinstance(v, V) else v
        return out

    def _layer_aes(self, layer: Layer, df: DF):
        m = dict(self.mapping.mapping)
        if layer.mapping is not None:
            m.update(layer.mapping.mapping)
        return self._eval(df, m)

    def render_svg(self, width=8.0, height=5.0) -> str:
        plt = _mpl()
        data = self.data
        if self.facet is not None:
            fv = as_character(data.col(self.facet.var))
            panels = [l for l in (data.col(self.facet.var).levels if data.col(self.facet.var).t == "fct" else rv.levels_of(data.col(self.facet.var)))
                      if (fv.a == l).any()]
        else:
            panels = [None]
        n = len(panels)
        ncol = self.facet.ncol if self.facet and self.facet.ncol else (1 if n == 1 else min(3, math.ceil(math.sqrt(n))))
        nrow = math.ceil(n / ncol)
        free_y = self.facet is not None and self.facet.scales in ("free_y", "free")
        fig, axes = plt.subplots(nrow, ncol, figsize=(width, max(height, 2.6 * nrow) if nrow > 1 else height),
                                 squeeze=False, sharey=not free_y)
        legend = {}
        # discrete axes: the same categories in every panel
        whole = {}
        for layer in self.layers:
            a = self._layer_aes(layer, data if layer.data is None else as_df(layer.data))
            for k in ("x", "y"):
                if k in a and isinstance(a[k], V) and a[k].t in ("chr", "fct") and k not in whole:
                    whole[k] = rv.levels_of(a[k]) if a[k].t != "fct" else [l for l in a[k].levels if l in set(as_character(a[k]).to_list())]
        for pi, panel in enumerate(panels):
            ax = axes[pi // ncol][pi % ncol]
            sub = data if panel is None else data.where(as_character(data.col(self.facet.var)).a == panel)
            for layer in self.layers:
                ld = sub if layer.data is None else as_df(layer.data)
                a = self._layer_aes(layer, ld)
                _draw_layer(ax, layer, a, whole, legend, self)
            if panel is not None:
                ax.set_title(str(panel), fontsize=10, color=INK)
            _style_axes(ax, self.theme)
            if "y" in self.scales and self.scales["y"] == "log10":
                ax.set_yscale("log")
            if "x" in self.scales and self.scales["x"] == "log10":
                ax.set_xscale("log")
            for k, setter, ticks in (("x", ax.set_xticks, ax.set_xticklabels), ("y", ax.set_yticks, ax.set_yticklabels)):
                if k in whole:
                    setter(range(len(whole[k])))
                    if self.theme.get(f"axis.text.{k}") == "blank":
                        ticks([])
                    else:
                        ticks(whole[k], rotation=self.theme.get(f"axis.text.{k}.angle", 0),
                              ha="right" if self.theme.get(f"axis.text.{k}.angle") else "center")
            if "x" not in whole and self.theme.get("axis.text.x") == "blank":
                ax.set_xticklabels([])
            if "x" in whole and self.theme.get("axis.text.x.angle"):
                pass
        for k in range(n, nrow * ncol):
            axes[k // ncol][k % ncol].set_visible(False)
        xl = self.labels.get("x", _default_label(self.mapping.mapping.get("x")))
        yl = self.labels.get("y", _default_label(self.mapping.mapping.get("y")))
        for ax in axes[-1]:
            if xl is not None:
                ax.set_xlabel(xl)
        for row in axes:
            if yl is not None:
                row[0].set_ylabel(yl)
        if self.labels.get("title"):
            fig.suptitle(self.labels["title"], fontsize=12, color=INK, x=0.02, ha="left")
        pos = self.theme.get("legend.position", "right")
        if legend and pos != "none":
            handles = list(legend.values())
            title = None
            for k in ("colour", "color", "fill"):
                if k in self.labels:
                    title = self.labels[k]
                    break
            if title is None:
                for k in ("colour", "color", "fill"):
                    if k in self.mapping.mapping:
                        title = _default_label(self.mapping.mapping[k])
                        break
            if self.theme.get("legend.title") == "blank":
                title = None
            if pos == "bottom":
                fig.legend(handles, list(legend.keys()), title=title, loc="lower center", ncol=min(len(handles), 4),
                           frameon=False, bbox_to_anchor=(0.5, -0.08))
            else:
                fig.legend(handles, list(legend.keys()), title=title, loc="center left", frameon=False,
                           bbox_to_anchor=(1.0, 0.5))
        fig.tight_layout()
        return fig_svg(fig)


def _default_label(q):
    if q is None:
        return None
    if isinstance(q, str):
        return q
    from ..r import text
    try:
        return text(q.expr)
    except Exception:
        return None


def _style_axes(ax, theme):
    base = theme.get("base", "minimal")
    for s in ("top", "right"):
        ax.spines[s].set_visible(base == "bw")
    for s in ("left", "bottom"):
        ax.spines[s].set_visible(base == "bw")
    ax.grid(True, color="#D9E2DD", linewidth=0.6)
    ax.set_axisbelow(True)
    ax.tick_params(colors="#434D47", labelsize=9)


def _groups(a, keys=("colour", "color", "fill", "group")):
    """Group rows by the first grouping aesthetic present: [(label, mask, colour key)]."""
    n = None
    for k in ("x", "y"):
        if k in a and isinstance(a[k], V):
            n = len(a[k])
    gkeys = [k for k in keys if k in a and isinstance(a[k], V)]
    if not gkeys or n is None:
        return [(None, np.ones(n or 0, bool), None)]
    ck = next((k for k in ("colour", "color", "fill") if k in a), None)
    g = a[gkeys[-1]] if "group" in gkeys else a[gkeys[0]]
    levels = g.levels if g.t == "fct" else rv.levels_of(g)
    s = as_character(g)
    out = []
    for l in levels:
        m = np.array([(not s.na[i]) and s.a[i] == l for i in range(len(s))], bool)
        if m.any():
            col = None
            if ck is not None:
                cs = as_character(a[ck]).where(m)
                col = cs.get(0) if len(cs) else None
            out.append((l, m, col))
    return out


def _color_map(plot, a):
    ck = next((k for k in ("colour", "color", "fill") if k in a and isinstance(a[k], V)), None)
    if ck is None:
        return {}
    v = a[ck]
    levels = v.levels if v.t == "fct" else rv.levels_of(v)
    return {l: PALETTE[i % len(PALETTE)] for i, l in enumerate(levels)}


def _pos(vals: V, whole_levels):
    if vals.t in ("chr", "fct"):
        s = as_character(vals)
        idx = {l: i for i, l in enumerate(whole_levels)}
        return np.array([idx.get(s.a[i], np.nan) if not s.na[i] else np.nan for i in range(len(s))], float)
    return as_numeric(vals).a.astype(float)


def _draw_layer(ax, layer: Layer, a: dict, whole: dict, legend: dict, plot: GG):
    g = layer.geom
    p = layer.params
    cmap = _color_map(plot, a)
    fixed_col = p.get("colour") or p.get("color")
    fixed_fill = p.get("fill")
    alpha = float(p.get("alpha", 1.0))
    x = _pos(a["x"], whole.get("x", [])) if "x" in a and isinstance(a.get("x"), V) else None
    y = _pos(a["y"], whole.get("y", [])) if "y" in a and isinstance(a.get("y"), V) else None
    groups = _groups(a)
    ng = len(groups)
    dodge = p.get("position")
    dw = dodge.width if isinstance(dodge, PositionDodge) else None

    def offset(k):
        if dw is None or ng <= 1:
            return 0.0
        return (k - (ng - 1) / 2) * dw / ng

    def colour(label, default=None):
        return cmap.get(label, default or fixed_col or PALETTE[0])

    if g == "vline":
        ax.axvline(float(p.get("xintercept", 0)), color=p.get("colour", "#77807B"), linestyle="--", linewidth=1)
        return
    if g == "hline":
        ax.axhline(float(p.get("yintercept", 0)), color=p.get("colour", "#77807B"), linestyle="--", linewidth=1)
        return
    for k, (label, m, _) in enumerate(groups):
        col = fixed_col or colour(label)
        fcol = fixed_fill or colour(label)
        xo = (x[m] + offset(k)) if x is not None else None
        yo = y[m] if y is not None else None
        if g in ("line", "step"):
            o = np.argsort(xo, kind="stable")
            if g == "line":
                h, = ax.plot(xo[o], yo[o], color=col, alpha=alpha, linewidth=float(p.get("linewidth", 1.4)))
            else:
                h, = ax.step(xo[o], yo[o], where="post", color=col, alpha=alpha)
        elif g == "point":
            h = ax.scatter(xo, yo, s=(float(p.get("size", 1.5)) * 6) ** 1.3, color=col, alpha=alpha, zorder=3,
                           marker="D" if p.get("shape") in (23, "23") else "o",
                           edgecolors=INK if p.get("shape") in (23, "23") else "none")
        elif g == "col":
            w = float(p.get("width", 0.9))
            if "y" in whole and "x" not in whole:  # horizontal bars
                bw = w / max(ng, 1) if dw else w
                h = ax.barh(yo + offset(k) if dw else yo, xo if dw is None else x[m], height=bw, color=fcol, alpha=alpha)
            else:
                bw = w / max(ng, 1) if dw else w
                h = ax.bar(xo, yo, width=bw, color=fcol, alpha=alpha)
        elif g == "boxplot":
            w = float(p.get("width", 0.75))
            bw = w / max(ng, 1) if ng > 1 else w
            cats = sorted({int(v) for v in x[m] if not np.isnan(v)}) if x is not None else [0]
            data_, pos_ = [], []
            for cix in cats:
                mm = m & (np.round(x) == cix) if x is not None else m
                vals = y[mm]
                vals = vals[~np.isnan(vals)]
                if len(vals):
                    data_.append(vals)
                    pos_.append(cix + (offset(k) if ng > 1 else 0))
            if data_:
                bp = ax.boxplot(data_, positions=pos_, widths=bw * 0.9, patch_artist=True, manage_ticks=False,
                                flierprops=dict(markersize=float(p.get("outlier.size", 1.5)) * 2, markerfacecolor=fcol,
                                                markeredgecolor="none"),
                                medianprops=dict(color=INK))
                for b in bp["boxes"]:
                    b.set_facecolor(fcol)
                    b.set_alpha(0.85)
                h = bp["boxes"][0]
            else:
                h = None
        elif g == "errorbar":
            if p.get("orientation") == "y" or ("xmin" in a and "xmax" in a):
                lo = as_numeric(a["xmin"]).a[m]
                hi = as_numeric(a["xmax"]).a[m]
                h = ax.errorbar((lo + hi) / 2, yo, xerr=[(lo + hi) / 2 - lo, hi - (lo + hi) / 2], fmt="none", ecolor=col, capsize=3)
            else:
                lo = as_numeric(a["ymin"]).a[m]
                hi = as_numeric(a["ymax"]).a[m]
                mid = (lo + hi) / 2
                h = ax.errorbar(np.asarray(xo, float), np.asarray(mid, float), yerr=np.vstack([mid - lo, hi - mid]), fmt="none",
                                ecolor=col, capsize=3, alpha=alpha)
        elif g in ("summary_point", "summary_errorbar"):
            cats = sorted({float(v) for v in x[m] if not np.isnan(v)})
            xs, ms, los, his = [], [], [], []
            for cx in cats:
                vals = y[m & (x == cx)]
                vals = vals[~np.isnan(vals)]
                if not len(vals):
                    continue
                mu = float(np.mean(vals))
                if len(vals) > 1:
                    from scipy import stats as sps
                    se = float(np.std(vals, ddof=1)) / math.sqrt(len(vals))
                    t = float(sps.t.ppf(0.975, len(vals) - 1))
                    lo, hi = mu - t * se, mu + t * se
                else:
                    lo = hi = mu
                xs.append(cx + offset(k))
                ms.append(mu)
                los.append(lo)
                his.append(hi)
            xs, ms, los, his = map(np.array, (xs, ms, los, his))
            if g == "summary_point":
                h = ax.scatter(xs, ms, s=(float(p.get("size", 2)) * 6) ** 1.3, zorder=4,
                               color=p.get("fill", col) if p.get("fill") else col,
                               marker="D" if p.get("shape") in (23, "23") else "o", edgecolors=INK)
            else:
                h = ax.errorbar(np.asarray(xs, float), (los + his) / 2, yerr=np.vstack([(los + his) / 2 - los, his - (los + his) / 2]), fmt="none",
                                ecolor=col, capsize=4, linewidth=float(p.get("linewidth", 1)))
        else:
            raise RError(f"geom_{g}() is not supported")
        if label is not None and h is not None and label not in legend and cmap:
            legend[label] = h


# -- figures drawn directly (tern's g_*, lattice) ---------------------------------------------------
class Figure(Plot):
    """A graph drawn by a Python function (tern's g_km, g_forest, ...)."""

    r_class = ("gtable", "gTree", "grob")

    def __init__(self, draw, title="", kind="figure", data=None):
        self.draw = draw
        self._title = title
        self.kind = kind
        self.data = data

    @property
    def title(self):
        return self._title

    def render_svg(self, width=8.0, height=5.0) -> str:
        plt = _mpl()
        fig = self.draw(plt, width, height)
        return fig_svg(fig)


def style(ax):
    _style_axes(ax, {"base": "minimal"})


def render(obj, width=8.0, height=5.0) -> str:
    if isinstance(obj, Plot):
        return obj.render_svg(width, height)
    raise RError(f"not a graph: {type(obj).__name__}")


def render_png(obj, width=8.0, height=5.0) -> bytes:
    """The graph as PNG (previews, the report's figures)."""
    import unittest.mock as _m
    with _m.patch(__name__ + ".fig_svg", fig_png):
        return obj.render_svg(width, height)


__all__ = ["GG", "Aes", "Layer", "Facet", "Component", "PositionDodge", "Figure", "Plot", "render", "PALETTE",
           "style", "fig_svg", "DF", "V"]
