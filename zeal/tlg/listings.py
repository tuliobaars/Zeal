# SPDX-License-Identifier: MIT
"""rlistings: as_listing(), and the listing's text and HTML renderings.

A listing is a data frame sorted by its key columns; a key value repeated on
consecutive rows is shown once (rlistings' display), columns are headed by
their labels.
"""
from __future__ import annotations

import html
from dataclasses import dataclass, field

import numpy as np

from . import vec as rv
from .frame import DF, as_df
from .rfun import r
from .vec import NULL, RError, V, as_character


def cell_text(v: V, i: int) -> str:
    if v.na[i]:
        return "NA"
    if v.t == "num":
        x = float(v.a[i])
        return rv.fmt_num(x)
    if v.t == "lgl":
        return "TRUE" if v.a[i] else "FALSE"
    return str(v.get(i))


@dataclass
class Listing:
    df: DF
    key_cols: list
    disp_cols: list
    title: str = ""
    subtitles: list = field(default_factory=list)
    main_footer: list = field(default_factory=list)
    r_class = ("listing_df", "tbl_df", "data.frame")

    def r_nrow(self):
        return self.df.nrow

    def headers(self):
        return [self.df.label(c) or c for c in self.cols()]

    def cols(self):
        keys = [c for c in self.key_cols if c in self.df.cols]
        return keys + [c for c in self.disp_cols if c not in keys]

    def rows(self, blank_keys=True):
        cols = self.cols()
        vs = [self.df.cols[c] for c in cols]
        out = []
        prev = None
        nk = len([c for c in self.key_cols if c in self.df.cols])
        for i in range(self.df.nrow):
            cells = [cell_text(v, i) for v in vs]
            shown = list(cells)
            if blank_keys and prev is not None:
                for k in range(nk):
                    if cells[:k + 1] == prev[:k + 1]:
                        shown[k] = ""
                    else:
                        break
            prev = cells
            out.append(shown)
        return out

    def __repr__(self):
        return to_text(self)

    def as_data_frame(self):
        return self.df


def as_listing_df(df, key_cols=(), disp_cols=None, non_disp_cols=None, sort_cols=None, main_title=None,
                  subtitles=None, main_footer=None):
    d = as_df(df)
    keys = [k for k in key_cols]
    for k in keys:
        if k not in d.cols:
            raise RError(f"as_listing(): key column {k} is not in the data")
    disp = list(disp_cols) if disp_cols is not None else [c for c in d.names if c not in (non_disp_cols or [])]
    if non_disp_cols:
        disp = [c for c in disp if c not in non_disp_cols]
    sc = list(sort_cols) if sort_cols is not None else keys
    if sc:
        o = rv.order([d.cols[c] for c in sc])
        d = d.take(o)
    return Listing(d, keys, disp, main_title or "", list(subtitles or []), list(main_footer or []))


@r("as_listing", "rlistings::as_listing")
def as_listing(df, key_cols=NULL, disp_cols=NULL, non_disp_cols=NULL, sort_cols=NULL, unique_rows=False,
               default_formatting=None, col_formatting=None, main_title=NULL, subtitles=NULL, main_footer=NULL,
               prov_footer=NULL, split_into_pages_by_var=None, add_trailing_sep=None, trailing_sep=None):
    keys = rv.strs(key_cols)
    disp = rv.strs(disp_cols) if disp_cols is not NULL else None
    nondisp = rv.strs(non_disp_cols) if non_disp_cols is not NULL else None
    sc = rv.strs(sort_cols) if sort_cols is not NULL else None
    mt = rv.strs(main_title)[0] if main_title is not NULL else None
    return as_listing_df(df, keys, disp, nondisp, sc, mt, rv.strs(subtitles), rv.strs(main_footer))


def to_text(lst: Listing, col_gap=3) -> str:
    heads = lst.headers()
    rows = lst.rows()
    widths = [len(h) for h in heads]
    for r_ in rows:
        for j, c in enumerate(r_):
            widths[j] = max(widths[j], len(c))
    gap = " " * col_gap
    lines = []
    if lst.title:
        lines.extend([lst.title] + lst.subtitles + [""])
    lines.append(gap.join(h.center(w) for h, w in zip(heads, widths)).rstrip())
    lines.append("—" * (sum(widths) + col_gap * (len(widths) - 1)))
    for r_ in rows:
        lines.append(gap.join(c.ljust(w) for c, w in zip(r_, widths)).rstrip())
    return "\n".join(lines)


def to_html(lst: Listing, max_rows=None) -> str:
    e = html.escape
    heads = lst.headers()
    rows = lst.rows()
    nk = len([c for c in lst.key_cols if c in lst.df.cols])
    out = ['<table class="zeal-listing">']
    if lst.title:
        out.append(f"<caption>{e(lst.title)}</caption>")
    out.append("<thead><tr>" + "".join(('<th class="zeal-key">' if j < nk else "<th>") + f"{e(h)}</th>" for j, h in enumerate(heads))
               + "</tr></thead><tbody>")
    shown = rows if max_rows is None else rows[:max_rows]
    for r_ in shown:
        out.append("<tr>" + "".join(('<td class="zeal-key">' if j < nk else "<td>") + f"{e(c)}</td>" for j, c in enumerate(r_)) + "</tr>")
    out.append("</tbody>")
    if max_rows is not None and len(rows) > max_rows:
        out.append(f'<tfoot><tr><td colspan="{len(heads)}">… {len(rows) - max_rows} more rows</td></tr></tfoot>')
    out.append("</table>")
    return "".join(out)


__all__ = ["Listing", "as_listing", "as_listing_df", "to_text", "to_html", "np"]
