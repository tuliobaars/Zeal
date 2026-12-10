# SPDX-License-Identifier: MIT
"""Pure-Python tabular dataset abstraction (stdlib only, zero pandas/numpy).

``Table`` stores columnar lists plus lightweight metadata (``labels``,
``dataset``, ``codelists``) and provides the operations needed by SDTM and ADaM
blocks: CSV/JSON I/O, filtering, sorting, deduplication, left joins with
cardinality validation, wide pivoting, schema inspection, and HTML previews.
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import html
import io
import json
import math
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence


def is_missing(value: Any) -> bool:
    """Return True if ``value`` represents a missing clinical data value."""
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    if isinstance(value, str) and value.strip() == "":
        return True
    return False


def blank_to_none(value: Any) -> Any:
    """Convert missing / whitespace-only strings to ``None``."""
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, str):
        return None if value.strip() == "" else value
    return value


def to_int(value: Any) -> int | None:
    """Parse an integer value or return None if missing; raise ValueError if invalid."""
    if is_missing(value):
        return None
    if isinstance(value, bool):
        raise ValueError(f"cannot coerce bool {value!r} to integer")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not value.is_integer():
            raise ValueError(f"not a whole number: {value!r}")
        return int(value)
    text = str(value).strip()
    try:
        return int(text)
    except ValueError:
        f = float(text)
        if not f.is_integer():
            raise ValueError(f"not a whole number: {value!r}")
        return int(f)


def to_float(value: Any) -> float | None:
    """Parse a float value or return None if missing; raise ValueError if invalid."""
    if is_missing(value):
        return None
    if isinstance(value, bool):
        raise ValueError(f"cannot coerce bool {value!r} to float")
    if isinstance(value, (int, float)):
        return float(value)
    return float(str(value).strip())


def format_cell(value: Any) -> Any:
    """Serialize a cell value to a JSON-safe scalar (None, str, int, float, bool)."""
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, dt.datetime):
        if value.hour == 0 and value.minute == 0 and value.second == 0 and value.microsecond == 0:
            return value.strftime("%Y-%m-%dT00:00:00")
        return value.strftime("%Y-%m-%dT%H:%M:%S")
    if isinstance(value, dt.date):
        return value.isoformat()
    return value


def _values_equal(a: Any, b: Any) -> bool:
    if a is None and b is None:
        return True
    if isinstance(a, float) and isinstance(b, float) and math.isnan(a) and math.isnan(b):
        return True
    if a is None or b is None:
        return False
    return a == b


def _sort_key(value: Any) -> tuple[int, Any]:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return (1, "")
    if isinstance(value, dt.datetime):
        return (0, value.isoformat())
    if isinstance(value, dt.date):
        return (0, value.isoformat())
    return (0, value)


class Table:
    """Column-oriented pure-Python data table with clinical dataset metadata."""

    def __init__(
        self,
        columns: Sequence[str] | None = None,
        data: dict[str, list[Any]] | None = None,
        *,
        labels: dict[str, str] | None = None,
        dataset: str | None = None,
        codelists: dict[str, list[str]] | None = None,
    ) -> None:
        cols = list(columns) if columns is not None else (list(data.keys()) if data else [])
        raw_data = data or {}
        lengths = {len(raw_data[c]) for c in cols if c in raw_data}
        if len(lengths) > 1:
            raise ValueError(f"column length mismatch: {sorted(lengths)}")
        nrows = next(iter(lengths)) if lengths else 0
        self._columns: list[str] = cols
        self._data: dict[str, list[Any]] = {
            c: list(raw_data[c]) if c in raw_data else [None] * nrows for c in cols
        }
        self._nrows: int = nrows
        self.attrs: dict[str, Any] = {
            "labels": dict(labels or {}),
            "codelists": {k: list(v) for k, v in (codelists or {}).items()},
        }
        if dataset:
            self.attrs["dataset"] = dataset

    @classmethod
    def from_records(
        cls,
        records: Iterable[dict[str, Any]],
        columns: Sequence[str] | None = None,
        *,
        labels: dict[str, str] | None = None,
        dataset: str | None = None,
        codelists: dict[str, list[str]] | None = None,
    ) -> Table:
        rows = list(records)
        if columns is None:
            seen: dict[str, None] = {}
            for r in rows:
                for k in r.keys():
                    seen.setdefault(k, None)
            cols = list(seen.keys())
        else:
            cols = list(columns)
        col_data: dict[str, list[Any]] = {c: [r.get(c) for r in rows] for c in cols}
        return cls(cols, col_data, labels=labels, dataset=dataset, codelists=codelists)

    @classmethod
    def from_csv(
        cls,
        path: str | Path,
        *,
        dataset: str | None = None,
        strip_empty_rows: bool = True,
    ) -> Table:
        p = Path(path)
        with p.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            if reader.fieldnames is None:
                return cls([], {}, dataset=dataset)
            cols = [c.strip() for c in reader.fieldnames if c is not None]
            raw_cols = list(reader.fieldnames)
            rows: list[dict[str, Any]] = []
            for raw in reader:
                row = {}
                all_empty = True
                for orig, clean in zip(raw_cols, cols):
                    val = raw.get(orig)
                    if val is not None and val != "":
                        all_empty = False
                    row[clean] = None if val in (None, "") else val
                if strip_empty_rows and all_empty:
                    continue
                rows.append(row)
        return cls.from_records(rows, columns=cols, dataset=dataset)

    def to_csv_string(self) -> str:
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(self._columns)
        for i in range(self._nrows):
            writer.writerow([
                "" if self._data[c][i] is None or (isinstance(self._data[c][i], float) and math.isnan(self._data[c][i]))
                else format_cell(self._data[c][i])
                for c in self._columns
            ])
        return buf.getvalue()

    def to_csv(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(self.to_csv_string(), encoding="utf-8")
        return p

    @property
    def columns(self) -> list[str]:
        return list(self._columns)

    @property
    def nrows(self) -> int:
        return self._nrows

    @property
    def ncols(self) -> int:
        return len(self._columns)

    @property
    def labels(self) -> dict[str, str]:
        return self.attrs.setdefault("labels", {})

    def __len__(self) -> int:
        return self._nrows

    def __contains__(self, col: str) -> bool:
        return col in self._data

    def __getitem__(self, col: str) -> list[Any]:
        return self._data[col]

    def __setitem__(self, col: str, values: Sequence[Any]) -> None:
        vals = list(values)
        if len(vals) != self._nrows and (self._columns or self._nrows > 0):
            raise ValueError(f"column {col!r} length {len(vals)} != table rows {self._nrows}")
        if not self._columns and self._nrows == 0:
            self._nrows = len(vals)
        if col not in self._data:
            self._columns.append(col)
        self._data[col] = vals

    def copy(self) -> Table:
        return Table(
            self._columns,
            {c: list(self._data[c]) for c in self._columns},
            labels=dict(self.attrs.get("labels") or {}),
            dataset=self.attrs.get("dataset"),
            codelists=dict(self.attrs.get("codelists") or {}),
        )

    def row(self, index: int) -> dict[str, Any]:
        return {c: self._data[c][index] for c in self._columns}

    def rows(self) -> list[dict[str, Any]]:
        return [{c: self._data[c][i] for c in self._columns} for i in range(self._nrows)]

    def to_records(self, json_safe: bool = False) -> list[dict[str, Any]]:
        if not json_safe:
            return self.rows()
        return [{c: format_cell(self._data[c][i]) for c in self._columns} for i in range(self._nrows)]

    def select(self, columns: Sequence[str]) -> Table:
        cols = list(columns)
        missing = [c for c in cols if c not in self._data]
        if missing:
            raise KeyError(f"missing columns: {', '.join(missing)}")
        labels = {k: v for k, v in (self.attrs.get("labels") or {}).items() if k in cols}
        codelists = {k: list(v) for k, v in (self.attrs.get("codelists") or {}).items() if k in cols}
        return Table(
            cols,
            {c: list(self._data[c]) for c in cols},
            labels=labels,
            dataset=self.attrs.get("dataset"),
            codelists=codelists,
        )

    def drop(self, columns: Sequence[str]) -> Table:
        drop_set = set(columns)
        keep = [c for c in self._columns if c not in drop_set]
        return self.select(keep)

    def assign(self, **kwargs: Sequence[Any] | Any) -> Table:
        out = self.copy()
        for col, val in kwargs.items():
            if isinstance(val, list) and len(val) == out._nrows:
                out[col] = val
            elif callable(val):
                out[col] = [val(out.row(i)) for i in range(out._nrows)]
            else:
                out[col] = [val] * out._nrows
        return out

    def filter_indices(self, indices: Iterable[int]) -> Table:
        idx = list(indices)
        return Table(
            self._columns,
            {c: [self._data[c][i] for i in idx] for c in self._columns},
            labels=dict(self.attrs.get("labels") or {}),
            dataset=self.attrs.get("dataset"),
            codelists=dict(self.attrs.get("codelists") or {}),
        )

    def filter(self, predicate: Callable[[dict[str, Any]], bool]) -> Table:
        keep = [i for i in range(self._nrows) if predicate(self.row(i))]
        return self.filter_indices(keep)

    def sort_values(self, by: Sequence[str] | str, ascending: bool = True) -> Table:
        keys = [by] if isinstance(by, str) else list(by)
        order = sorted(
            range(self._nrows),
            key=lambda i: tuple(_sort_key(self._data[k][i]) for k in keys),
            reverse=not ascending,
        )
        return self.filter_indices(order)

    def duplicated(self, subset: Sequence[str] | str) -> list[bool]:
        keys = [subset] if isinstance(subset, str) else list(subset)
        seen: set[tuple[Any, ...]] = set()
        flags: list[bool] = []
        for i in range(self._nrows):
            k = tuple(format_cell(self._data[c][i]) for c in keys)
            if k in seen:
                flags.append(True)
            else:
                seen.add(k)
                flags.append(False)
        return flags

    def drop_duplicates(self, subset: Sequence[str] | str, keep: str = "first") -> Table:
        keys = [subset] if isinstance(subset, str) else list(subset)
        if keep == "first":
            dups = self.duplicated(keys)
            return self.filter_indices(i for i, d in enumerate(dups) if not d)
        if keep == "last":
            last_idx: dict[tuple[Any, ...], int] = {}
            for i in range(self._nrows):
                k = tuple(format_cell(self._data[c][i]) for c in keys)
                last_idx[k] = i
            keep_set = set(last_idx.values())
            return self.filter_indices(i for i in range(self._nrows) if i in keep_set)
        raise ValueError(f"unsupported keep={keep!r}")

    def left_join(
        self,
        right: Table,
        on: str,
        columns: Sequence[str] | None = None,
        *,
        validate: str | None = None,
    ) -> Table:
        right_cols = [c for c in (right.columns if columns is None else list(columns)) if c != on]
        lookup: dict[Any, list[int]] = {}
        for j in range(right.nrows):
            k = right._data[on][j]
            lookup.setdefault(k, []).append(j)
        if validate in ("one_to_one", "many_to_one"):
            for k, idxs in lookup.items():
                if len(idxs) > 1:
                    raise ValueError(f"right table has duplicate key {on}={k!r}")
        if validate == "one_to_one":
            if any(self.duplicated(on)):
                raise ValueError(f"left table has duplicate key {on!r}")

        base = self.drop([c for c in right_cols if c in self._data])
        out_data: dict[str, list[Any]] = {c: list(base._data[c]) for c in base._columns}
        for c in right_cols:
            out_data[c] = []
        for i in range(base._nrows):
            k = base._data[on][i]
            hit = lookup.get(k)
            if hit:
                j = hit[0]
                for c in right_cols:
                    out_data[c].append(right._data[c][j])
            else:
                for c in right_cols:
                    out_data[c].append(None)
        labels = dict(self.attrs.get("labels") or {})
        for c in right_cols:
            if c in (right.attrs.get("labels") or {}):
                labels[c] = right.attrs["labels"][c]
        return Table(
            base._columns + right_cols,
            out_data,
            labels=labels,
            dataset=self.attrs.get("dataset"),
            codelists=dict(self.attrs.get("codelists") or {}),
        )

    def column_equals(self, col: str, other: Table) -> bool:
        if self._nrows != other._nrows:
            return False
        a = self._data[col]
        b = other._data[col]
        for x, y in zip(a, b):
            if _values_equal(x, y):
                continue
            if x is None or y is None:
                return False
            if str(x) != str(y):
                return False
        return True

    def equals(self, other: Table) -> bool:
        if self._columns != other._columns or self._nrows != other._nrows:
            return False
        return all(self.column_equals(c, other) for c in self._columns)

    def preview(self, limit: int = 50, labels: dict[str, str] | None = None) -> dict[str, Any]:
        lab = dict(self.attrs.get("labels") or {})
        if labels:
            for k, v in labels.items():
                lab.setdefault(k, v)
        n = min(limit, self._nrows)
        return {
            "total": self._nrows,
            "columns": [{"n": c, "l": lab.get(c)} for c in self._columns],
            "rows": [[format_cell(self._data[c][i]) for c in self._columns] for i in range(n)],
        }

    def to_html_preview(self, limit: int = 50) -> str:
        pv = self.preview(limit=limit)
        head = "".join(
            f"<th title=\"{html.escape(c['l'] or '')}\">{html.escape(c['n'])}</th>"
            for c in pv["columns"]
        )
        body_rows = []
        for r in pv["rows"]:
            tds = "".join(
                f"<td>{'' if v is None else html.escape(str(v))}</td>"
                for v in r
            )
            body_rows.append(f"<tr>{tds}</tr>")
        more = (
            f"<p class=\"zeal-more\">Showing {len(pv['rows'])} of {pv['total']} rows.</p>"
            if pv["total"] > len(pv["rows"]) else ""
        )
        return (
            "<div class=\"zeal-df\"><table>"
            f"<thead><tr>{head}</tr></thead>"
            f"<tbody>{''.join(body_rows)}</tbody>"
            f"</table>{more}</div>"
        )

    def __repr__(self) -> str:
        ds = self.attrs.get("dataset") or "Table"
        return f"<{ds} {self._nrows}x{len(self._columns)} cols={self._columns[:6]!r}>"


def column_type(values: Sequence[Any]) -> str:
    """Infer Zeal schema type token (int, num, chr, lgl, date, dttm, other)."""
    non_null = [v for v in values if v is not None and not (isinstance(v, float) and math.isnan(v))]
    if not non_null:
        return "chr"
    if all(isinstance(v, bool) for v in non_null):
        return "lgl"
    if all(isinstance(v, dt.datetime) for v in non_null):
        if all(v.hour == 0 and v.minute == 0 and v.second == 0 and v.microsecond == 0 for v in non_null):
            return "date"
        return "dttm"
    if all(isinstance(v, dt.date) and not isinstance(v, dt.datetime) for v in non_null):
        return "date"
    if all(isinstance(v, int) and not isinstance(v, bool) for v in non_null):
        return "int"
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in non_null):
        return "num"
    if all(isinstance(v, str) for v in non_null):
        return "chr"
    return "other"


def schema_of(table: Table, labels: dict[str, str] | None = None, max_levels: int = 200) -> list[dict[str, Any]]:
    """Build Zeal schema list: per column n, l, t, and v (values) or r (range)."""
    lab = dict(labels or {})
    lab.update(table.attrs.get("labels") or {})
    out: list[dict[str, Any]] = []
    for name in table.columns:
        vals = table[name]
        t = column_type(vals)
        col: dict[str, Any] = {"n": name, "l": lab.get(name), "t": t}
        non_null = [v for v in vals if v is not None and not (isinstance(v, float) and math.isnan(v))]
        if t in ("chr", "lgl"):
            uniq = sorted({("TRUE" if v else "FALSE") if t == "lgl" else str(v) for v in non_null})
            if len(uniq) <= max_levels:
                col["v"] = uniq
        elif t in ("int", "num") and non_null:
            lo, hi = min(non_null), max(non_null)
            col["r"] = [int(lo), int(hi)] if t == "int" else [float(lo), float(hi)]
        out.append(col)
    return out


def schema_key(schema: list[dict[str, Any]]) -> str:
    """Stable MD5 key for a schema descriptor."""
    return hashlib.md5(json.dumps(schema, sort_keys=True, default=str).encode("utf-8")).hexdigest()
