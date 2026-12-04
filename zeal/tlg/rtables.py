# SPDX-License-Identifier: MIT
"""rtables on pandas-free vectors: layouts, build_table(), the table tree,
prune_table(), sort_at_path(), and the text and HTML renderings.

The model follows rtables (Roche's table engine the tern templates build
on): a layout is column splits (nested, with parallel branches such as the
"All Patients" column) and row split vectors (splits, their content rows,
and analyses at the deepest split). build_table() evaluates it on a data
frame; a table is a tree of TableTree (a split, or one of its levels, with
content rows) and ElementaryTable (an analysis) nodes, whose rows hold one
cell per column.

Indentation follows rtables' make_row_df(): a visible label row indents its
table's rows by one, content rows indent the children by one more, and each
node's indent_mod adds to its own indent.
"""
from __future__ import annotations

import html
import math
from dataclasses import dataclass, field

import numpy as np

from . import vec as rv
from .formats import format_value
from .frame import DF
from .vec import RError, V, as_character


# -- layout ---------------------------------------------------------------------------------
@dataclass
class ColSplit:
    kind: str  # var, overall, multivar
    var: str = ""
    ref_group: str | None = None
    split_fun: object = None
    label: str = ""
    vars: list = field(default_factory=list)
    varlabels: list = field(default_factory=list)
    stats: list | None = None  # analyze_vars_in_cols: the stat of each multivar column
    labels_var: str | None = None


@dataclass
class Analysis:
    afun: object  # (CellCtx) -> [RowOut]
    var: str | None
    name: str
    label: str | None
    show_label: str = "default"  # default / visible / hidden
    n_vars: int = 1
    indent_mod: int = 0
    replaces_label: bool = False
    colvars: bool = False


@dataclass
class Content:
    cfun: object  # (CellCtx) -> [RowOut]
    var: str | None = None
    indent_mod: int = 0
    label_fstr: str | None = None


@dataclass
class RowSplit:
    var: str
    split_fun: object = None
    split_label: str = ""
    label_pos: str = "hidden"
    child_labels: str = "default"
    indent_mod: int = 0
    content: Content | None = None
    labels_var: str | None = None
    rowcounts: bool = False


@dataclass
class RowVector:
    splits: list = field(default_factory=list)
    analyses: list = field(default_factory=list)


@dataclass
class Layout:
    col_branches: list = field(default_factory=list)
    vectors: list = field(default_factory=list)
    root_content: Content | None = None
    show_colcounts: bool = False
    colcount_format: str = "(N=xx)"
    title: str = ""
    subtitles: list = field(default_factory=list)
    main_footer: list = field(default_factory=list)
    prov_footer: list = field(default_factory=list)
    topleft: list = field(default_factory=list)
    last: str = ""
    r_class = ("PreDataTableLayouts",)

    def copy(self):
        import copy
        return copy.deepcopy(self)

    # builders (each returns a new layout, as rtables' pipes do)
    def split_cols(self, cs: ColSplit, nested=True):
        out = self.copy()
        if not out.col_branches or not nested:
            out.col_branches.append([cs])
        else:
            out.col_branches[-1].append(cs)
        return out

    def add_overall(self, label):
        out = self.copy()
        out.col_branches.append([ColSplit("overall", label=label)])
        return out

    def split_rows(self, rs: RowSplit, nested=True):
        out = self.copy()
        cur = out.vectors[-1] if out.vectors else None
        if cur is None or cur.analyses or not nested:
            out.vectors.append(RowVector([rs], []))
            depth = 0
        else:
            cur.splits.append(rs)
            depth = len(cur.splits) - 1
        if rs.label_pos == "topleft" and rs.split_label:
            # rtables indents a split's label by its nesting level
            out.topleft.append("  " * depth + rs.split_label)
        out.last = "split"
        return out

    def analyze(self, a: Analysis):
        out = self.copy()
        if not out.vectors:
            out.vectors.append(RowVector([], []))
        out.vectors[-1].analyses.append(a)
        out.last = "analyze"
        return out

    def summarize(self, c: Content):
        out = self.copy()
        cur = out.vectors[-1] if out.vectors else None
        if cur is not None and cur.splits and not cur.analyses:
            cur.splits[-1].content = c
        elif not out.vectors:
            out.root_content = c
        else:
            raise RError("summarize_row_groups() must follow a split_rows_by()")
        out.last = "content"
        return out

    def rowcounts(self):
        out = self.copy()
        cur = out.vectors[-1] if out.vectors else None
        if cur and cur.splits:
            cur.splits[-1].rowcounts = True
        return out


# -- columns --------------------------------------------------------------------------------
@dataclass
class ColLeaf:
    path: list  # [(split var, value, label)]
    mask: np.ndarray
    alt_mask: np.ndarray | None
    multivar: str | None = None
    multivar_index: int = 0
    stat: str | None = None
    ref_mask: np.ndarray | None = None  # the reference column of the innermost ref split
    is_ref: bool = False
    count: int | None = None
    labels: list = field(default_factory=list)

    @property
    def label(self):
        return self.labels[-1] if self.labels else ""


def _split_levels(x: V, split_fun, rows=None):
    """The values a split takes on x (restricted to rows), in order:
    [(value key, label, mask)]."""
    from .lib import rtables_fns as rf
    xs = as_character(x)
    n = len(x)
    if x.t == "fct":
        levels = list(x.levels)
    else:
        sub = xs if rows is None else xs.where(rows)
        levels = sorted({sub.a[i] for i in range(len(sub)) if not sub.na[i]}, key=rv.sort_key_str)
    masks = []
    for l in levels:
        masks.append((l, l, np.array([(not xs.na[i]) and xs.a[i] == l for i in range(n)], bool)))
    if split_fun is not None:
        masks = rf.apply_split_fun(split_fun, masks, x, rows, n)
    return masks


def build_columns(lyt: Layout, df: DF, alt: DF | None):
    leaves = []
    n = df.nrow
    na = alt.nrow if alt is not None else None
    if not lyt.col_branches:
        leaves.append(ColLeaf([], np.ones(n, bool), np.ones(na, bool) if alt is not None else None, labels=["all obs"]))
    for branch in lyt.col_branches:
        cur = [ColLeaf([], np.ones(n, bool), np.ones(na, bool) if alt is not None else None)]
        for cs in branch:
            nxt = []
            for leaf in cur:
                if cs.kind == "overall":
                    nxt.append(ColLeaf(leaf.path + [("", cs.label, cs.label)], leaf.mask.copy(),
                                       None if leaf.alt_mask is None else leaf.alt_mask.copy(),
                                       labels=leaf.labels + [cs.label]))
                elif cs.kind == "multivar":
                    for k, (v, lab) in enumerate(zip(cs.vars, cs.varlabels)):
                        nxt.append(ColLeaf(leaf.path + [("multivars", v, lab)], leaf.mask, leaf.alt_mask, multivar=v,
                                           multivar_index=k, stat=(cs.stats[k] if cs.stats else None),
                                           ref_mask=leaf.ref_mask, is_ref=leaf.is_ref,
                                           labels=leaf.labels + [lab]))
                else:
                    x = df.col(cs.var)
                    lv = _split_levels(x, cs.split_fun, leaf.mask)
                    alt_x = alt.cols.get(cs.var) if alt is not None else None
                    ref_mask = None
                    if cs.ref_group is not None:
                        for key, lab, m in lv:
                            if key == cs.ref_group:
                                ref_mask = leaf.mask & m
                        if ref_mask is None:
                            raise RError(f"ref_group '{cs.ref_group}' is not a level of {cs.var}")
                    for key, lab, m in lv:
                        am = None
                        if alt is not None:
                            if alt_x is None:
                                raise RError(f"alt_counts_df does not have the column split variable {cs.var}")
                            if key == "__overall__":
                                am = leaf.alt_mask.copy()
                            else:
                                axs = as_character(alt_x)
                                am = leaf.alt_mask & np.array([(not axs.na[i]) and axs.a[i] == key for i in range(alt.nrow)], bool)
                        nxt.append(ColLeaf(leaf.path + [(cs.var, key, lab)], leaf.mask & m, am,
                                           ref_mask=ref_mask if ref_mask is not None else leaf.ref_mask,
                                           is_ref=(key == cs.ref_group) if cs.ref_group is not None else leaf.is_ref,
                                           labels=leaf.labels + [lab]))
            cur = nxt
        leaves.extend(cur)
    for leaf in leaves:
        leaf.count = int(leaf.alt_mask.sum()) if leaf.alt_mask is not None else int(leaf.mask.sum())
    return leaves


# -- table tree ---------------------------------------------------------------------------------
@dataclass
class RowOut:
    """What an analysis returns for one row, in one column."""

    name: str
    value: object
    fmt: object = None
    label: str | None = None
    indent_mod: int = 0


@dataclass
class DataRow:
    name: str
    label: str
    cells: list  # values per column
    fmts: list
    indent_mod: int = 0
    content: bool = False
    kind: str = "data"

    def texts(self):
        return [format_value(v, f) for v, f in zip(self.cells, self.fmts)]


@dataclass
class LabelRow:
    name: str
    label: str
    kind: str = "label"


@dataclass
class TableNode:
    """A TableTree (split or level, with content rows and children) or an
    ElementaryTable (analysis: rows)."""

    name: str
    label: str
    label_visible: bool = False
    indent_mod: int = 0
    content: list = field(default_factory=list)
    children: list = field(default_factory=list)  # TableNode or DataRow
    elementary: bool = False
    split_var: str | None = None
    level: object = None


@dataclass
class Table:
    root: TableNode
    cols: list  # ColLeaf
    col_splits: list
    show_colcounts: bool
    colcount_format: str = "(N=xx)"
    title: str = ""
    subtitles: list = field(default_factory=list)
    main_footer: list = field(default_factory=list)
    prov_footer: list = field(default_factory=list)
    topleft: list = field(default_factory=list)
    r_class = ("TableTree", "VTableTree")

    def r_nrow(self):
        return len(self.flat())

    # -- flat rows (rtables make_row_df) --------------------------------------------------
    def flat(self):
        out = []

        def node(n: TableNode, indent: int, is_root=False):
            indent = indent + n.indent_mod
            if n.label_visible and not is_root:
                out.append(("label", n.label, indent, None, n))
                indent += 1
            if n.content:
                cind = indent
                for r in n.content:
                    out.append(("content", r.label, max(cind + r.indent_mod, 0), r, n))
                indent = cind + 1
            for k in n.children:
                if isinstance(k, TableNode):
                    node(k, indent)
                else:
                    out.append(("data", k.label, max(indent + k.indent_mod, 0), k, n))

        node(self.root, 0, True)
        return out

    def to_rows(self):
        """[{label, indent, kind, cells: [text]}]"""
        rows = []
        for kind, label, indent, r, _ in self.flat():
            rows.append({"kind": kind, "label": label, "indent": indent,
                         "cells": r.texts() if r is not None else [""] * len(self.cols)})
        return rows

    def header(self):
        """Header rows: [[(label, span)]], the column count row, top-left lines."""
        depth = max((len(c.labels) for c in self.cols), default=0)
        rows = []
        for d in range(depth):
            row = []
            prev = None
            for c in self.cols:
                off = depth - len(c.labels)
                lab = c.labels[d - off] if d - off >= 0 else ("" if d < depth - 1 else "")
                key = tuple(c.labels[:d - off + 1]) if d - off >= 0 else ("__blank__", id(c))
                if prev is not None and prev[0] == key and d < depth - 1:
                    row[-1] = (row[-1][0], row[-1][1] + 1)
                else:
                    row.append((lab, 1))
                prev = (key,)
            rows.append(row)
        counts = [format_value(c.count, self.colcount_format) for c in self.cols] if self.show_colcounts else None
        return rows, counts

    def col_labels(self):
        return [c.label for c in self.cols]

    def __repr__(self):
        return to_text(self)

    def as_data_frame(self):
        rows = self.to_rows()
        from .vec import chr_
        cols = {"label": chr_([r["label"] for r in rows])}
        for j, c in enumerate(self.cols):
            cols[" / ".join(c.labels) or f"col{j + 1}"] = chr_([r["cells"][j] for r in rows])
        return DF(cols)


# -- cell contexts -------------------------------------------------------------------------------
@dataclass
class CellCtx:
    df: DF  # the cell's rows
    col: ColLeaf
    var: str | None
    N_col: int
    N_row: int
    row_df: DF  # the row split's rows, all columns
    full_df: DF
    row_mask: np.ndarray
    alt_df: DF | None
    labelstr: str = ""
    path: list = field(default_factory=list)  # [(split var, value)]
    parent_masks: list = field(default_factory=list)
    col_index: int = 0
    ncols: int = 1

    @property
    def in_ref_col(self):
        return self.col.is_ref

    @property
    def ref_df(self):
        if self.col.ref_mask is None:
            return None
        return self.full_df.where(self.row_mask & self.col.ref_mask)

    @property
    def col_df(self):
        """The column's rows of the whole data (no row split)."""
        return self.full_df.where(self.col.mask)

    @property
    def alt_col_df(self):
        if self.alt_df is None:
            return None
        return self.alt_df.where(self.col.alt_mask)

    def parent_df(self, level):
        """The rows of the split at ``level`` (0: the first split), in this column."""
        m = self.parent_masks[level] if level < len(self.parent_masks) else self.row_mask
        return self.full_df.where(m & self.col.mask)


def _rows_for(fun, ctxs):
    """Evaluate fun in every column; the rows (by name, in the first column's
    order) with one cell per column."""
    per_col = [fun(c) for c in ctxs]
    names = []
    labels = {}
    fmts = {}
    inds = {}
    for rows in per_col:
        for r in rows:
            if r.name not in labels:
                names.append(r.name)
                labels[r.name] = r.label if r.label is not None else r.name
                inds[r.name] = r.indent_mod
    out = []
    for nm in names:
        cells, fs = [], []
        for rows in per_col:
            hit = next((r for r in rows if r.name == nm), None)
            cells.append(hit.value if hit is not None else None)
            fs.append(hit.fmt if hit is not None else None)
        out.append(DataRow(nm, labels[nm], cells, fs, inds[nm]))
    return out


def build_table(lyt: Layout, df: DF, alt_counts_df: DF | None = None) -> Table:
    cols = build_columns(lyt, df, alt_counts_df)
    n = df.nrow
    root = TableNode("root", lyt.title or "", False)
    all_rows = np.ones(n, bool)

    def ctxs(row_mask, var, labelstr, path, parents):
        out = []
        row_df = df.where(row_mask)
        for j, c in enumerate(cols):
            m = row_mask & c.mask
            cell = df.where(m)
            v = c.multivar or var
            out.append(CellCtx(cell, c, v, c.count, int(row_mask.sum()), row_df, df, row_mask,
                               alt_counts_df, labelstr, path, parents, j, len(cols)))
        return out

    if lyt.root_content is not None:
        root.content = _content_rows(lyt.root_content, ctxs(all_rows, lyt.root_content.var, "", [], []))

    for vec in lyt.vectors:
        root.children.extend(_build_vector(vec, 0, all_rows, [], [], df, ctxs))
    return Table(root, cols, lyt.col_branches, lyt.show_colcounts, lyt.colcount_format, lyt.title,
                 list(lyt.subtitles), list(lyt.main_footer), list(lyt.prov_footer), list(lyt.topleft))


def _content_rows(content: Content, cs):
    rows = _rows_for(content.cfun, cs)
    for r in rows:
        r.content = True
        r.indent_mod += content.indent_mod
    return rows


def _build_vector(vec: RowVector, i, row_mask, path, parents, df, ctxs):
    if i < len(vec.splits):
        s = vec.splits[i]
        x = df.col(s.var)
        levels = _split_levels(x, s.split_fun, row_mask)
        split_node = TableNode(s.var, s.split_label or s.var, s.label_pos == "visible", s.indent_mod, split_var=s.var)
        for key, lab, m in levels:
            lm = row_mask & m
            label = lab
            if s.labels_var:
                lv = as_character(df.col(s.labels_var)).where(lm)
                label = lv.get(0) if len(lv) else lab
            if s.rowcounts:
                label = f"{label} (N={int(lm.sum())})"
            level = TableNode(str(key), label, False, 0, split_var=s.var, level=key)
            p2 = path + [(s.var, key)]
            par2 = parents + [lm]
            if s.content is not None:
                level.content = _content_rows(s.content, ctxs(lm, s.content.var, label, p2, par2))
            kids = _build_vector(vec, i + 1, lm, p2, par2, df, ctxs)
            level.children = kids
            replaced = i == len(vec.splits) - 1 and any(a.replaces_label for a in vec.analyses)
            if s.child_labels == "visible":
                level.label_visible = True
            elif s.child_labels == "hidden" or replaced:
                level.label_visible = False
            else:
                level.label_visible = not level.content
            split_node.children.append(level)
        return [split_node]
    out = []
    labelstr = ""
    if path:
        # the innermost level's label
        labelstr = str(path[-1][1])
    for a in vec.analyses:
        cs = ctxs(row_mask, a.var, labelstr, path, parents)
        if a.replaces_label and path:
            for c in cs:
                c.labelstr = _level_label(df, vec.splits[-1], path[-1][1], row_mask)
        rows = _rows_for(a.afun, cs)
        for r in rows:
            r.indent_mod += 0
        visible = a.show_label == "visible" or (a.show_label == "default" and a.n_vars > 1)
        label = a.label if a.label is not None else (a.var or a.name)
        if hasattr(label, "var"):
            label = df.label(label.var) or label.var
        node = TableNode(a.name, str(label), visible, a.indent_mod, elementary=True)
        node.children = rows
        out.append(node)
    return out


def _level_label(df, split, key, mask):
    return str(key)


# -- pruning and sorting -----------------------------------------------------------------------------
def _cell_numbers(v):
    if v is None:
        return []
    if isinstance(v, (list, tuple)):
        out = []
        for x in v:
            out.extend(_cell_numbers(x))
        return out
    if isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, bool):
        return [float(v)]
    if isinstance(v, bool):
        return [float(v)]
    return [math.nan]


def all_zero_or_na(row: DataRow) -> bool:
    vals = []
    for c in row.cells:
        vals.extend(_cell_numbers(c))
    return all((math.isnan(v) or v == 0) for v in vals)


def content_all_zeros_nas(node: TableNode) -> bool:
    if not node.content:
        return False
    return all(all_zero_or_na(r) for r in node.content)


def prune_empty_level(x) -> bool:
    if isinstance(x, DataRow):
        return all_zero_or_na(x)
    if content_all_zeros_nas(x):
        return True
    return len(x.children) == 0


def prune(node, prune_func=prune_empty_level, stop_depth=None, depth=0):
    if stop_depth is not None and depth > stop_depth:
        return node
    if isinstance(node, DataRow):
        return None if prune_func(node) else node
    kids = [k for k in node.children if not prune_func(k)]
    kids = [prune(k, prune_func, stop_depth, depth + 1) for k in kids]
    kids = [k for k in kids if k is not None]
    if not kids:
        return None
    import copy
    out = copy.copy(node)
    out.children = kids
    return out


def prune_table(tt: Table, prune_func=None, stop_depth=None) -> Table | None:
    import copy
    pf = prune_func or prune_empty_level
    root = prune(tt.root, pf, stop_depth)
    out = copy.copy(tt)
    if root is None:
        root = TableNode("root", tt.root.label)
        root.content = list(tt.root.content)
    out.root = root
    return out


def _find_children(node: TableNode, path):
    """The nodes at path below node ("*": every child)."""
    if not path:
        return [node]
    head, rest = path[0], path[1:]
    out = []
    for k in node.children:
        if isinstance(k, TableNode) and (head == "*" or k.name == head):
            out.extend(_find_children(k, rest))
    return out


def sort_at_path(tt: Table, path, scorefun, decreasing=None, na_pos="omit") -> Table:
    import copy
    out = copy.deepcopy(tt)
    path = list(path)
    if path and path[0] == "root":
        path = path[1:]
    targets = _find_children(out.root, path)
    if not targets:
        raise RError(f"sort_at_path(): no table at path {'/'.join(path)}")
    for t in targets:
        scores = [scorefun(k) for k in t.children]
        dec = True if decreasing is None else decreasing
        if scores and isinstance(scores[0], str) and decreasing is None:
            dec = False
        keys = [(s if s is not None and not (isinstance(s, float) and math.isnan(s)) else None) for s in scores]
        idx = list(range(len(keys)))
        valid = [i for i in idx if keys[i] is not None]
        nas = [i for i in idx if keys[i] is None]
        valid.sort(key=lambda i: keys[i], reverse=dec)
        if dec:
            # R's order(decreasing = TRUE) keeps ties in their original order
            valid = _stable_desc(valid, keys)
        order = valid + ([] if na_pos == "omit" else nas)
        t.children = [t.children[i] for i in order]
    return out


def _stable_desc(idx, keys):
    return sorted(idx, key=lambda i: (-keys[i] if isinstance(keys[i], (int, float)) else keys[i], i))


def cont_n_allcols(node) -> float:
    if not isinstance(node, TableNode) or not node.content:
        raise RError("cont_n_allcols(): this table has no content rows (summarize_row_groups())")
    r = node.content[0]
    return float(sum(_first(v) for v in r.cells))


def cont_n_onecol(j):
    def f(node):
        r = node.content[0]
        return float(_first(r.cells[j - 1]))
    return f


def _first(v):
    if v is None:
        return 0.0
    if isinstance(v, (list, tuple)):
        return _first(v[0]) if v else 0.0
    try:
        x = float(v)
        return 0.0 if math.isnan(x) else x
    except (TypeError, ValueError):
        return 0.0


def score_occurrences(row) -> float:
    if isinstance(row, TableNode):
        return cont_n_allcols(row)
    return float(sum(_first(v) for v in row.cells))


# -- rendering ----------------------------------------------------------------------------------------
def _cells_width(tt, rows, counts):
    ncol = len(tt.cols)
    widths = [0] * ncol
    hdr, _ = tt.header()
    for r in rows:
        for j, t in enumerate(r["cells"]):
            widths[j] = max(widths[j], len(t))
    if counts:
        for j, t in enumerate(counts):
            widths[j] = max(widths[j], len(t))
    # spanning labels: leaves' labels
    for j, c in enumerate(tt.cols):
        widths[j] = max(widths[j], len(c.label))
    return widths


def to_text(tt: Table, col_gap=3) -> str:
    rows = tt.to_rows()
    hdr, counts = tt.header()
    widths = _cells_width(tt, rows, counts)
    label_w = max([len("  " * r["indent"] + r["label"]) for r in rows] + [len(t) for t in tt.topleft] + [0])
    gap = " " * col_gap
    lines = []
    if tt.title:
        lines.append(tt.title)
        lines.extend(tt.subtitles)
        lines.append("")
    nhdr = len(hdr) + (1 if counts else 0)
    tl = [""] * max(nhdr - len(tt.topleft), 0) + list(tt.topleft[-nhdr:] if nhdr else [])
    hdr_lines = []
    for d, row in enumerate(hdr):
        parts = []
        j = 0
        for lab, span in row:
            w = sum(widths[j:j + span]) + col_gap * (span - 1)
            parts.append(lab.center(w))
            j += span
        hdr_lines.append(gap.join(parts))
    if counts:
        hdr_lines.append(gap.join(t.center(w) for t, w in zip(counts, widths)))
    if len(tt.topleft) > len(hdr_lines):
        extra = len(tt.topleft) - len(hdr_lines)
        hdr_lines = [""] * extra + hdr_lines
        tl = list(tt.topleft)
    for k, h in enumerate(hdr_lines):
        left = tl[k] if k < len(tl) else ""
        lines.append((left.ljust(label_w) + gap + h).rstrip())
    total = label_w + sum(widths) + col_gap * len(widths)
    lines.append("—" * total)
    for r in rows:
        lab = ("  " * r["indent"] + r["label"]).ljust(label_w)
        cells = gap.join(t.center(w) for t, w in zip(r["cells"], widths))
        lines.append((lab + gap + cells).rstrip())
    if tt.main_footer or tt.prov_footer:
        lines.append("—" * total)
        lines.append("")
        lines.extend(tt.main_footer)
        lines.extend(tt.prov_footer)
    return "\n".join(lines)


def to_html(tt: Table) -> str:
    rows = tt.to_rows()
    hdr, counts = tt.header()
    e = html.escape
    out = ['<table class="zeal-rtable">']
    if tt.title:
        out.append(f"<caption>{e(tt.title)}</caption>")
    out.append("<thead>")
    nh = len(hdr) + (1 if counts else 0)
    tl = [""] * max(nh - len(tt.topleft), 0) + list(tt.topleft[-nh:] if nh else [])
    for k, row in enumerate(hdr):
        cells = "".join(f'<th colspan="{s}">{e(l)}</th>' if s > 1 else f"<th>{e(l)}</th>" for l, s in row)
        left = tl[k] if k < len(tl) else ""
        out.append(f'<tr><th class="zeal-rt-topleft">{_pre(left)}</th>{cells}</tr>')
    if counts:
        left = tl[len(hdr)] if len(hdr) < len(tl) else ""
        out.append(f'<tr class="zeal-rt-counts"><th class="zeal-rt-topleft">{_pre(left)}</th>'
                   + "".join(f"<th>{e(c)}</th>" for c in counts) + "</tr>")
    out.append("</thead><tbody>")
    for r in rows:
        cls = f"zeal-rt-{r['kind']}"
        lab = f'<td class="zeal-rt-label" style="padding-left:{0.4 + 1.1 * r["indent"]:.1f}em">{e(r["label"])}</td>'
        cells = "".join(f"<td>{e(c)}</td>" for c in r["cells"])
        out.append(f'<tr class="{cls}">{lab}{cells}</tr>')
    out.append("</tbody>")
    if tt.main_footer or tt.prov_footer:
        out.append("<tfoot>" + "".join(f'<tr><td colspan="{len(tt.cols) + 1}">{e(f)}</td></tr>'
                                       for f in tt.main_footer + tt.prov_footer) + "</tfoot>")
    out.append("</table>")
    return "".join(out)


def _pre(s):
    s = html.escape(s)
    n = len(s) - len(s.lstrip(" "))
    return "&nbsp;" * n + s.lstrip(" ")
