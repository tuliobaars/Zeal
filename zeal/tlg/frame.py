# SPDX-License-Identifier: MIT
"""R's data frames (tibbles) on the vectors of vec.py.

    DF(cols, nrow, groups, rowwise)

Columns keep their label (``attrs["label"]``, what var_relabel() sets and
rtables shows); a grouped frame (group_by()) keeps its grouping columns.
Conversion from and to pandas: factors are pandas Categoricals, labels are
``df.attrs["labels"]`` (Zeal's convention).
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .vec import (NULL, RError, RList, V, as_character, as_v, chr_, empty, fct, from_dates, int_, lgl,
                  list_v, num, order, rep_len)


class DF:
    __slots__ = ("cols", "nrow", "groups", "rowwise", "attrs")

    def __init__(self, cols: dict | None = None, nrow: int | None = None, groups=None, rowwise=False, attrs=None):
        self.cols = dict(cols or {})
        if nrow is None:
            nrow = len(next(iter(self.cols.values()))) if self.cols else 0
        self.nrow = nrow
        self.groups = list(groups or [])
        self.rowwise = rowwise
        self.attrs = dict(attrs or {})

    def __repr__(self):
        return f"DF[{self.nrow} x {len(self.cols)}]({', '.join(list(self.cols)[:12])})"

    def __len__(self):
        return self.nrow

    @property
    def names(self):
        return list(self.cols)

    def col(self, name) -> V:
        try:
            return self.cols[name]
        except KeyError:
            raise RError(f"Column `{name}` doesn't exist.") from None

    def has(self, name):
        return name in self.cols

    def copy(self, **kw):
        d = dict(cols=dict(self.cols), nrow=self.nrow, groups=list(self.groups), rowwise=self.rowwise,
                 attrs=dict(self.attrs))
        d.update(kw)
        return DF(**d)

    def take(self, idx) -> "DF":
        idx = np.asarray(idx, np.int64)
        cols = {}
        for k, v in self.cols.items():
            x = v.take(idx)
            x.names = None
            cols[k] = x
        return DF(cols, len(idx), self.groups, self.rowwise, self.attrs)

    def where(self, mask) -> "DF":
        return self.take(np.nonzero(np.asarray(mask, bool))[0])

    def set(self, name, v: V) -> "DF":
        out = self.copy()
        v = v if len(v) == self.nrow or not self.cols else rep_len(v, self.nrow)
        if len(v) != self.nrow and self.cols:
            raise RError(f"`{name}` must be size {self.nrow} or 1, not {len(v)}.")
        if name in out.cols and "label" in out.cols[name].attrs and "label" not in v.attrs:
            v = v.copy()
            v.attrs["label"] = out.cols[name].attrs["label"]
        if not out.cols:
            out.nrow = len(v)
        out.cols[name] = v
        return out

    def labels(self):
        return {k: v.attrs.get("label") for k, v in self.cols.items()}

    def label(self, name):
        v = self.cols.get(name)
        return v.attrs.get("label") if v is not None else None

    def row(self, i) -> dict:
        return {k: v.get(i) for k, v in self.cols.items()}

    # -- groups -----------------------------------------------------------------
    def group_index(self, by: list[str] | None = None, drop_na=False, sort=True):
        """[(key tuple, row positions)] in R's group order (sorted, NA last);
        factor groups in level order (empty levels left out)."""
        by = self.groups if by is None else by
        if not by:
            return [((), np.arange(self.nrow))]
        return group_rows(self, by, sort=sort)

    # -- pandas ------------------------------------------------------------------
    @staticmethod
    def from_pandas(df: pd.DataFrame) -> "DF":
        labels = dict(df.attrs.get("labels") or {})
        cols = {}
        for name in df.columns:
            v = from_series(df[name], str(name))
            if labels.get(name):
                v.attrs["label"] = labels[name]
            cols[str(name)] = v
        return DF(cols, len(df))

    def to_pandas(self) -> pd.DataFrame:
        data = {}
        for k, v in self.cols.items():
            data[k] = to_series(v)
        out = pd.DataFrame(data, index=range(self.nrow))
        out.attrs["labels"] = {k: v.attrs["label"] for k, v in self.cols.items() if v.attrs.get("label")}
        return out


def group_rows(df: DF, by: list[str], sort=True):
    keys = [df.col(b) for b in by]
    n = df.nrow
    if n == 0:
        return []
    o = order(keys) if sort else np.arange(n)
    # codes per key
    out = {}
    seq = []
    for i in o.tolist():
        k = tuple(None if kv.na[i] else kv.get(i) for kv in keys)
        if k not in out:
            out[k] = []
            seq.append(k)
        out[k].append(i)
    return [(k, np.array(sorted(out[k]) if sort else out[k], np.int64)) for k in seq]


def from_series(s: pd.Series, name="") -> V:
    if isinstance(s.dtype, pd.CategoricalDtype):
        cats = [str(c) for c in s.cat.categories]
        codes = s.cat.codes.to_numpy().astype(np.int64)
        return V("fct", codes, codes < 0, None, cats)
    if pd.api.types.is_bool_dtype(s.dtype):
        if s.dtype == object or str(s.dtype) == "boolean":
            vals = [None if (v is None or v is pd.NA or (isinstance(v, float) and math.isnan(v))) else bool(v) for v in s]
            return lgl(vals)
        return V("lgl", s.to_numpy().astype(bool), np.zeros(len(s), bool))
    if pd.api.types.is_datetime64_any_dtype(s.dtype):
        kind = "dttm" if name.endswith("DTM") or _has_time(s) else "date"
        return from_dates(s.to_numpy(dtype="datetime64[ns]"), kind)
    if pd.api.types.is_integer_dtype(s.dtype):
        if str(s.dtype) in ("Int64", "Int32", "Int16", "Int8"):
            na = s.isna().to_numpy()
            a = s.fillna(0).to_numpy().astype(np.int64)
            return V("int", a, na)
        return V("int", s.to_numpy().astype(np.int64), np.zeros(len(s), bool))
    if pd.api.types.is_float_dtype(s.dtype):
        return V("num", s.to_numpy(dtype=np.float64, na_value=np.nan))
    # object: strings, bools with NA, dates as objects, mixed
    vals = s.tolist()
    non_na = [v for v in vals if not _isna(v)]
    if non_na and all(isinstance(v, (bool, np.bool_)) for v in non_na):
        return lgl([None if _isna(v) else bool(v) for v in vals])
    if non_na and all(isinstance(v, (int, np.integer)) and not isinstance(v, bool) for v in non_na):
        return int_([None if _isna(v) else int(v) for v in vals])
    if non_na and all(isinstance(v, (float, int, np.floating, np.integer)) and not isinstance(v, bool) for v in non_na):
        return num([None if _isna(v) else float(v) for v in vals])
    if non_na and all(hasattr(v, "year") and hasattr(v, "month") for v in non_na):
        return from_dates(pd.to_datetime(pd.Series(vals)).to_numpy(dtype="datetime64[ns]"), "date")
    return chr_([None if _isna(v) else str(v) for v in vals])


def _has_time(s):
    t = s.dropna()
    if not len(t):
        return False
    return bool(((t.dt.hour != 0) | (t.dt.minute != 0) | (t.dt.second != 0)).any())


def _isna(v):
    if v is None or v is pd.NA or v is pd.NaT:
        return True
    if isinstance(v, float) and math.isnan(v):
        return True
    return False


def to_series(v: V) -> pd.Series:
    if v.t == "fct":
        return pd.Series(pd.Categorical.from_codes(np.where(v.na, -1, v.a), categories=v.levels))
    if v.t == "lgl":
        if v.na.any():
            return pd.Series([None if v.na[i] else bool(v.a[i]) for i in range(len(v))], dtype=object)
        return pd.Series(v.a.astype(bool))
    if v.t == "int":
        if v.na.any():
            return pd.Series(pd.array([None if v.na[i] else int(v.a[i]) for i in range(len(v))], dtype="Int64"))
        return pd.Series(v.a.astype(np.int64))
    if v.t == "num":
        return pd.Series(v.a.astype(np.float64))
    if v.t in ("date", "dttm"):
        # missing values by their mask (what an NA slot holds is not a date); out of range: missing
        # (as nanoseconds, by hand: pandas 2.2's to_datetime(unit=) trips over NaN on some numpy builds)
        a = np.asarray(v.a, dtype=float)
        bad = np.asarray(v.na, bool) | ~np.isfinite(a) | (np.abs(np.nan_to_num(a)) > (1e5 if v.t == "date" else 9e9))
        with np.errstate(all="ignore"):
            ns = np.rint(np.where(bad, 0.0, a) * (86400e9 if v.t == "date" else 1e9)).astype(np.int64)
        out = ns.view("datetime64[ns]").copy()
        out[bad] = np.datetime64("NaT")
        return pd.Series(out)
    if v.t == "chr":
        return pd.Series([None if v.na[i] else v.a[i] for i in range(len(v))], dtype=object)
    return pd.Series(list(v.a), dtype=object)


def as_df(x) -> DF:
    if isinstance(x, DF):
        return x
    if hasattr(x, "as_data_frame"):
        return x.as_data_frame()
    if isinstance(x, pd.DataFrame):
        return DF.from_pandas(x)
    if isinstance(x, RList):
        cols = {}
        n = max((len(as_v(v)) for v in x.values), default=0)
        for k, v in x.items():
            cols[k] = rep_len(as_v(v), n)
        return DF(cols, n)
    if isinstance(x, dict):
        return DF({k: as_v(v) for k, v in x.items()})
    raise RError(f"cannot make a data frame of {type(x).__name__}")
