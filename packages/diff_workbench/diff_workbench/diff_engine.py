# SPDX-License-Identifier: MIT
"""Pure-stdlib keyed row/cell diff engine and column profiler.

v1 aligned rows on a single key column. v2 adds composite-key alignment (e.g. the
ADaM BDS natural key ``USUBJID + PARAMCD + AVISIT``) and per-column absolute/relative
numeric tolerances. Single-key calls produce exactly the v1 output.
"""
from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Union

from .models import (
    CellDiff,
    ColumnProfile,
    ColumnTolerance,
    DatasetDiffResult,
    DatasetTable,
    RowDiff,
    VariableDiffSummary,
)
from .preprocess import ISO_DTC_RE, blank_to_none

#: Separator used to render composite key values (and composite key column names).
KEY_SEPARATOR = "|"

#: Natural alignment key for ADaM BDS datasets such as ADLB / ADVS / ADQS.
BDS_KEY_COLUMNS: tuple[str, ...] = ("USUBJID", "PARAMCD", "AVISIT")

KeySpec = Union[str, Sequence[str]]
ToleranceSpec = Union[ColumnTolerance, Mapping[str, Any], int, float]


class DiffEngineError(ValueError):
    """Raised when tables cannot be aligned for keyed diffing."""


@dataclass(frozen=True)
class NullPolicy:
    """How missing, empty and zero values are treated when comparing cells.

    * ``empty``: ``"na"`` - blank / whitespace-only text counts as missing; ``"value"`` - kept as text.
    * ``zero``: ``"value"`` - 0 is a number; ``"na"`` - 0 counts as missing (so 0 == missing).
    * ``na_vs_na``: ``"equal"`` - two missing values match; ``"different"`` - they are reported.
    * ``na_values``: extra text codes meaning missing, e.g. ``("NA", ".", "N/A")``.

    Without a policy (``null_policy=None``) the engine keeps its v1 semantics.
    """

    empty: str = "na"
    zero: str = "value"
    na_vs_na: str = "equal"
    na_values: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name, allowed in (("empty", ("na", "value")), ("zero", ("value", "na")),
                              ("na_vs_na", ("equal", "different"))):
            if getattr(self, name) not in allowed:
                raise DiffEngineError(f"NullPolicy.{name} must be one of {allowed}, got {getattr(self, name)!r}")

    def canon(self, value: Any) -> Any:
        """Value as compared: missing-like values become None."""
        if value is None or (isinstance(value, float) and math.isnan(value)):
            return None
        if isinstance(value, str):
            stripped = value.strip()
            if (self.empty == "na" and stripped == "") or stripped in self.na_values:
                return None
            if self.zero == "na":
                try:
                    if float(stripped) == 0:
                        return None
                except ValueError:
                    pass
            return value
        if self.zero == "na" and not isinstance(value, bool) and isinstance(value, (int, float)) and value == 0:
            return None
        return value

    def to_dict(self) -> dict[str, Any]:
        return {"empty": self.empty, "zero": self.zero, "na_vs_na": self.na_vs_na,
                "na_values": list(self.na_values)}


def _is_number(value: Any) -> bool:
    if isinstance(value, bool) or value is None:
        return False
    return isinstance(value, (int, float)) and not (isinstance(value, float) and math.isnan(value))


def _coerce_numeric(value: Any) -> float | None:
    if _is_number(value):
        return float(value)
    return None


def _parse_numeric_text(value: str) -> float | None:
    """Parse a numeric-looking string to a finite float (None if not numeric)."""
    try:
        parsed = float(value.strip())
    except ValueError:
        return None
    return parsed if math.isfinite(parsed) else None


def _values_equal(
    a: Any,
    b: Any,
    *,
    abs_tol: float = 1e-9,
    rel_tol: float = 0.0,
    ignore_whitespace: bool = False,
    coerce_numeric_strings: bool = False,
) -> tuple[bool, str, float | None]:
    """Compare two cell values and return (equal, diff_kind, numeric_delta).

    Numbers are equal when ``|a - b| <= max(abs_tol, rel_tol * max(|a|, |b|))``.
    Numbers that differ but fall inside the tolerance return kind ``"within_tolerance"``
    (still ``equal=True``). When ``coerce_numeric_strings`` is set and *both* values are
    numeric strings (e.g. an untyped CSV column), they are compared as numbers; a string
    vs. number pair is still reported as ``type_changed``.
    """
    a_norm = None if (isinstance(a, float) and math.isnan(a)) else a
    b_norm = None if (isinstance(b, float) and math.isnan(b)) else b

    if a_norm is None and b_norm is None:
        return True, "equal", None
    if a_norm is None and b_norm is not None:
        return False, "null_removed", None
    if a_norm is not None and b_norm is None:
        return False, "null_added", None

    fa: float | None = None
    fb: float | None = None
    if _is_number(a_norm) and _is_number(b_norm):
        fa, fb = float(a_norm), float(b_norm)
    elif coerce_numeric_strings and isinstance(a_norm, str) and isinstance(b_norm, str):
        fa, fb = _parse_numeric_text(a_norm), _parse_numeric_text(b_norm)
        if fa is None or fb is None:
            fa = fb = None

    if fa is not None and fb is not None:
        if fa == fb:
            return True, "equal", 0.0
        delta = round(fb - fa, 12)
        if math.isclose(fa, fb, rel_tol=rel_tol, abs_tol=abs_tol):
            return True, "within_tolerance", delta
        return False, "value_changed", delta

    if isinstance(a_norm, bool) != isinstance(b_norm, bool):
        return False, "type_changed", None

    if isinstance(a_norm, str) and isinstance(b_norm, str):
        if a_norm == b_norm:
            return True, "equal", None
        if a_norm.strip() == b_norm.strip():
            if ignore_whitespace:
                return True, "equal", None
            return False, "whitespace_only", None
        return False, "value_changed", None

    if type(a_norm) is not type(b_norm):
        return False, "type_changed", None

    if a_norm == b_norm:
        return True, "equal", None
    return False, "value_changed", None


def profile_column(table: DatasetTable, column: str, *, top_k: int = 5) -> ColumnProfile:
    """Compute a summary profile for one column (filled, missing, distinct, range/top values)."""
    raw_vals = table.column_values(column)
    non_null = [v for v in raw_vals if blank_to_none(v) is not None]
    filled = len(non_null)
    missing = len(raw_vals) - filled
    label = table.labels.get(column, "")

    if not non_null:
        return ColumnProfile(
            column=column,
            label=label,
            filled=0,
            missing=missing,
            distinct=0,
            inferred_type="empty",
        )

    if all(_is_number(v) for v in non_null):
        nums = [float(v) for v in non_null]
        is_int = all(isinstance(v, int) and not isinstance(v, bool) for v in non_null)
        min_v: Any = int(min(nums)) if is_int else min(nums)
        max_v: Any = int(max(nums)) if is_int else max(nums)
        return ColumnProfile(
            column=column,
            label=label,
            filled=filled,
            missing=missing,
            distinct=len(set(nums)),
            inferred_type="integer" if is_int else "float",
            value_range=[min_v, max_v],
        )

    if all(isinstance(v, bool) for v in non_null):
        counts = Counter(non_null)
        return ColumnProfile(
            column=column,
            label=label,
            filled=filled,
            missing=missing,
            distinct=len(counts),
            inferred_type="boolean",
            top_values=[[str(k), c] for k, c in counts.most_common(top_k)],
        )

    str_vals = [str(v) for v in non_null]
    if all(ISO_DTC_RE.match(s) and len(s) >= 10 for s in str_vals[:200]):
        inferred = "datetime" if any("T" in s for s in str_vals[:200]) else "date"
        return ColumnProfile(
            column=column,
            label=label,
            filled=filled,
            missing=missing,
            distinct=len(set(str_vals)),
            inferred_type=inferred,
            value_range=[min(str_vals), max(str_vals)],
        )

    counts = Counter(str_vals)
    return ColumnProfile(
        column=column,
        label=label,
        filled=filled,
        missing=missing,
        distinct=len(counts),
        inferred_type="text",
        top_values=[[k, c] for k, c in counts.most_common(top_k)],
    )


def profile_table(table: DatasetTable, *, top_k: int = 5) -> list[ColumnProfile]:
    """Compute ColumnProfile for every column in a DatasetTable."""
    return [profile_column(table, col, top_k=top_k) for col in table.columns]


def normalize_key_columns(key: KeySpec) -> tuple[str, ...]:
    """Validate a key spec (one column name or a sequence of names) as a tuple of columns."""
    if isinstance(key, str):
        cols: tuple[Any, ...] = (key,)
    elif isinstance(key, Sequence):
        cols = tuple(key)
    else:
        raise DiffEngineError(f"Key must be a column name or a sequence of column names, got {key!r}.")
    if not cols:
        raise DiffEngineError("At least one key column is required.")
    for col in cols:
        if not isinstance(col, str) or not col.strip():
            raise DiffEngineError(f"Invalid key column name {col!r}.")
    dups = sorted({c for c in cols if cols.count(c) > 1})
    if dups:
        raise DiffEngineError(f"Key column(s) listed more than once: {', '.join(dups)}.")
    return cols


def resolve_key_argument(
    key_column: KeySpec | None,
    key_columns: Sequence[str] | None,
    *,
    default: KeySpec = "USUBJID",
) -> tuple[str, ...]:
    """Resolve the ``key_column`` / ``key_columns`` aliases into a validated key tuple.

    ``key_columns`` is the explicit multi-column spelling; passing both is allowed only
    when they name the same columns.
    """
    if key_columns is not None:
        if isinstance(key_columns, str):
            raise DiffEngineError("key_columns must be a sequence of column names; use key_column for one column.")
        cols = normalize_key_columns(key_columns)
        if key_column is not None and normalize_key_columns(key_column) != cols:
            raise DiffEngineError(
                f"Conflicting keys: key_column={key_column!r} and key_columns={list(key_columns)!r}."
            )
        return cols
    return normalize_key_columns(default if key_column is None else key_column)


def key_display_name(key_columns: Sequence[str]) -> str:
    """Display name for a key: the column itself, or ``A|B|C`` for a composite key."""
    return KEY_SEPARATOR.join(key_columns)


def _escape_key_part(part: str) -> str:
    return part.replace("\\", "\\\\").replace(KEY_SEPARATOR, "\\" + KEY_SEPARATOR)


def format_composite_key(components: Sequence[str | None]) -> str:
    """Render composite key components as one unambiguous string.

    Components are joined with ``|``; a literal ``|`` or ``\\`` inside a value is
    backslash-escaped and a null component renders as an empty segment (blank strings
    are already normalised to null), so distinct key tuples never share a rendering.
    """
    return KEY_SEPARATOR.join("" if c is None else _escape_key_part(c) for c in components)


def _key_component(value: Any) -> str | None:
    raw = blank_to_none(value)
    return None if raw is None else str(raw)


def _index_by_key(
    table: DatasetTable,
    key_columns: Sequence[str],
) -> tuple[dict[str, dict[str, Any]], list[str], dict[str, tuple[str | None, ...]]]:
    """Index rows by one or more key columns.

    Returns ``(index_map, duplicate_keys, components)`` where keys are display strings.
    A row whose key components are *all* null has no usable key and gets the positional
    key ``__NULL_ROW_<row index>__`` (v1 single-key behaviour, kept for compatibility):
    it can only align with a null-key row at the same row index of the other table.
    In a composite key, a null component alongside non-null ones is a legitimate value
    (e.g. a BDS record with missing AVISIT) and is matched like any other value. The
    first occurrence of a duplicated key is kept for comparison.
    """
    missing = [c for c in key_columns if c not in table.columns]
    if missing:
        available = ", ".join(table.columns[:12])
        if len(missing) == 1:
            raise DiffEngineError(
                f"Key column {missing[0]!r} not found in dataset {table.name!r} "
                f"(available: {available})."
            )
        raise DiffEngineError(
            f"Key columns {', '.join(repr(c) for c in missing)} not found in dataset "
            f"{table.name!r} (available: {available})."
        )

    composite = len(key_columns) > 1
    indexed: dict[str, dict[str, Any]] = {}
    components: dict[str, tuple[str | None, ...]] = {}
    duplicates: list[str] = []
    seen_dups: set[str] = set()
    for idx, row in enumerate(table.rows):
        parts = tuple(_key_component(row.get(c)) for c in key_columns)
        if all(p is None for p in parts):
            key_str = f"__NULL_ROW_{idx}__"
        elif composite:
            key_str = format_composite_key(parts)
        else:
            key_str = parts[0]  # type: ignore[assignment]
        if key_str in indexed:
            if key_str not in seen_dups:
                seen_dups.add(key_str)
                duplicates.append(key_str)
        else:
            indexed[key_str] = row
            components[key_str] = parts
    return indexed, duplicates, components


def _index_by_single_key(
    table: DatasetTable,
    key_column: str,
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Index rows by a single key column; return (index_map, duplicate_keys). (v1 API)"""
    indexed, duplicates, _ = _index_by_key(table, (key_column,))
    return indexed, duplicates


def _sorted_keys(
    keys: set[str],
    components: Mapping[str, tuple[str | None, ...]],
    composite: bool,
) -> list[str]:
    """Single keys sort as strings (v1); composite keys sort component-wise, nulls first."""
    if not composite:
        return sorted(keys)

    def sort_key(k: str) -> tuple[Any, ...]:
        parts = components[k]
        return (tuple((0, "") if p is None else (1, p) for p in parts), k)

    return sorted(keys, key=sort_key)


def _coerce_tolerance(column: str, spec: ToleranceSpec) -> ColumnTolerance:
    if isinstance(spec, ColumnTolerance):
        return spec
    try:
        if isinstance(spec, Mapping):
            unknown = set(spec) - {"abs", "abs_tol", "rel", "rel_tol"}
            if unknown:
                raise ValueError(f"unknown key(s) {sorted(unknown)}; use 'abs_tol' and/or 'rel_tol'")
            abs_v = spec.get("abs_tol", spec.get("abs"))
            rel_v = spec.get("rel_tol", spec.get("rel"))
            if abs_v is None and rel_v is None:
                raise ValueError("specify 'abs_tol' and/or 'rel_tol'")
            return ColumnTolerance(abs_tol=abs_v, rel_tol=rel_v)
        if isinstance(spec, (int, float)) and not isinstance(spec, bool):
            return ColumnTolerance(abs_tol=float(spec))
        raise ValueError(f"unsupported tolerance spec {spec!r}")
    except ValueError as exc:
        raise DiffEngineError(f"Invalid tolerance for column {column!r}: {exc}") from exc


def resolve_tolerances(
    tolerances: Mapping[str, ToleranceSpec] | None,
    *,
    abs_tol: float = 1e-9,
    rel_tol: float = 0.0,
) -> dict[str, tuple[float, float]]:
    """Validate defaults and per-column specs; return {column: (abs_tol, rel_tol)} overrides.

    A per-column spec may be a :class:`ColumnTolerance`, a mapping with ``abs_tol``/``rel_tol``
    (or ``abs``/``rel``), or a bare number (absolute tolerance). Unset components inherit
    the dataset-level ``abs_tol`` / ``rel_tol``.
    """
    for name, value in (("abs_tol", abs_tol), ("rel_tol", rel_tol)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise DiffEngineError(f"{name} must be a finite, non-negative number, got {value!r}.")
    out: dict[str, tuple[float, float]] = {}
    for column, spec in (tolerances or {}).items():
        out[str(column)] = _coerce_tolerance(str(column), spec).resolve(abs_tol, rel_tol)
    return out


def diff_tables(
    baseline: DatasetTable,
    candidate: DatasetTable,
    *,
    key_column: KeySpec | None = None,
    variables: list[str] | None = None,
    abs_tol: float = 1e-9,
    rel_tol: float = 0.0,
    tolerances: Mapping[str, ToleranceSpec] | None = None,
    ignore_whitespace: bool = False,
    max_examples: int = 5,
    include_profiles: bool = True,
    key_columns: Sequence[str] | None = None,
    null_policy: NullPolicy | None = None,
) -> DatasetDiffResult:
    """Compare two DatasetTables aligned on a single or composite key.

    Args:
        key_column: One key column (v1, default ``USUBJID``) or a sequence of columns
            forming a composite key, e.g. ``("USUBJID", "PARAMCD", "AVISIT")``.
        key_columns: Explicit multi-column alias of ``key_column``.
        abs_tol / rel_tol: Default numeric tolerances for every column.
        tolerances: Per-column overrides, e.g.
            ``{"AVAL": {"rel_tol": 1e-6}, "PCHG": ColumnTolerance(abs_tol=1e-4)}``.
            Columns with an override are compared numerically even when both values
            are numeric strings (untyped CSV input).
        null_policy: Treatment of missing / empty / zero values (see :class:`NullPolicy`).
            Values that match only because of the policy are counted per variable as
            ``na_equalized``.
    """
    key_cols = resolve_key_argument(key_column, key_columns)
    composite = len(key_cols) > 1
    key_name = key_display_name(key_cols)
    col_tols = resolve_tolerances(tolerances, abs_tol=abs_tol, rel_tol=rel_tol)

    base_idx, base_dups, base_parts = _index_by_key(baseline, key_cols)
    cand_idx, cand_dups, cand_parts = _index_by_key(candidate, key_cols)
    all_parts = {**cand_parts, **base_parts}

    base_cols = list(baseline.columns)
    cand_cols = list(candidate.columns)
    base_col_set = set(base_cols)
    cand_col_set = set(cand_cols)

    cols_in_both = [c for c in base_cols if c in cand_col_set]
    cols_only_base = [c for c in base_cols if c not in cand_col_set]
    cols_only_cand = [c for c in cand_cols if c not in base_col_set]
    cand_common_order = [c for c in cand_cols if c in base_col_set]
    column_order_changed = cols_in_both != cand_common_order

    unused_tol_cols = [c for c in col_tols if c not in base_col_set and c not in cand_col_set]

    if variables is None:
        ordered_vars = list(dict.fromkeys(base_cols + cand_cols))
    else:
        ordered_vars = list(dict.fromkeys(variables))

    base_keys = set(base_idx.keys())
    cand_keys = set(cand_idx.keys())
    removed_keys = _sorted_keys(base_keys - cand_keys, all_parts, composite)
    added_keys = _sorted_keys(cand_keys - base_keys, all_parts, composite)
    matched_keys = _sorted_keys(base_keys & cand_keys, all_parts, composite)

    def key_values_of(row: dict[str, Any]) -> tuple[tuple[str, Any], ...]:
        return tuple((c, row.get(c)) for c in key_cols)

    merged_labels = dict(baseline.labels)
    for k, v in candidate.labels.items():
        merged_labels.setdefault(k, v)

    by_variable: dict[str, VariableDiffSummary] = {}
    for col in ordered_vars:
        in_b = col in base_col_set
        in_c = col in cand_col_set
        if not in_b and not in_c:
            by_variable[col] = VariableDiffSummary(
                column=col,
                label=merged_labels.get(col, ""),
                status="missing_in_both",
            )
        elif not in_b:
            by_variable[col] = VariableDiffSummary(
                column=col,
                label=merged_labels.get(col, ""),
                status="missing_in_baseline",
            )
        elif not in_c:
            by_variable[col] = VariableDiffSummary(
                column=col,
                label=merged_labels.get(col, ""),
                status="missing_in_candidate",
            )
        else:
            eff_abs, eff_rel = col_tols.get(col, (abs_tol, rel_tol))
            by_variable[col] = VariableDiffSummary(
                column=col,
                label=merged_labels.get(col, ""),
                status="equal",
                compared_count=len(matched_keys),
                equal_count=len(matched_keys),
                abs_tol=eff_abs,
                rel_tol=eff_rel,
                tolerance_source="column" if col in col_tols else "default",
            )

    compare_cols = [c for c in ordered_vars if c in base_col_set and c in cand_col_set]
    row_diffs: list[RowDiff] = []
    all_cell_diffs: list[CellDiff] = []
    changed_rows = 0

    for k in removed_keys:
        row_diffs.append(RowDiff(
            key=k,
            status="removed",
            baseline_row=dict(base_idx[k]),
            candidate_row=None,
            key_values=key_values_of(base_idx[k]),
        ))

    for k in added_keys:
        row_diffs.append(RowDiff(
            key=k,
            status="added",
            baseline_row=None,
            candidate_row=dict(cand_idx[k]),
            key_values=key_values_of(cand_idx[k]),
        ))

    for k in matched_keys:
        b_row = base_idx[k]
        c_row = cand_idx[k]
        kv = key_values_of(b_row)
        row_cell_diffs: list[CellDiff] = []
        changed_cols: list[str] = []

        for col in compare_cols:
            b_val = b_row.get(col)
            c_val = c_row.get(col)
            col_abs, col_rel = col_tols.get(col, (abs_tol, rel_tol))
            b_cmp, c_cmp = b_val, c_val
            if null_policy is not None:
                b_cmp, c_cmp = null_policy.canon(b_val), null_policy.canon(c_val)
            if null_policy is not None and b_cmp is None and c_cmp is None:
                if null_policy.na_vs_na == "different":
                    equal, kind, delta = False, "both_missing", None
                else:
                    equal, kind, delta = True, "equal", None
                    if b_val is not c_val and not (b_val is None and c_val is None):
                        by_variable[col].na_equalized += 1
            else:
                equal, kind, delta = _values_equal(
                    b_cmp,
                    c_cmp,
                    abs_tol=col_abs,
                    rel_tol=col_rel,
                    ignore_whitespace=ignore_whitespace,
                    coerce_numeric_strings=col in col_tols,
                )
            if equal:
                if kind == "within_tolerance":
                    by_variable[col].within_tolerance += 1
                continue

            cell = CellDiff(
                key=k,
                column=col,
                baseline=b_val,
                candidate=c_val,
                kind=kind,
                numeric_delta=delta,
                key_values=kv,
            )
            row_cell_diffs.append(cell)
            all_cell_diffs.append(cell)
            changed_cols.append(col)

            summary = by_variable[col]
            summary.status = "different"
            summary.diff_count += 1
            summary.equal_count -= 1
            if kind == "null_added":
                summary.null_added += 1
            elif kind == "null_removed":
                summary.null_removed += 1
            elif kind == "type_changed":
                summary.type_mismatches += 1
            elif kind == "whitespace_only":
                summary.whitespace_diffs += 1
            if delta is not None:
                abs_d = abs(delta)
                if summary.max_abs_delta is None or abs_d > summary.max_abs_delta:
                    summary.max_abs_delta = abs_d
            if len(summary.examples) < max_examples:
                example_key: dict[str, Any] = dict(kv) if composite else {key_name: k}
                summary.examples.append({
                    **example_key,
                    "baseline": b_val,
                    "candidate": c_val,
                    "kind": kind,
                    "delta": delta,
                })

        if row_cell_diffs:
            changed_rows += 1
            row_diffs.append(RowDiff(
                key=k,
                status="changed",
                changed_columns=tuple(changed_cols),
                cell_diffs=tuple(row_cell_diffs),
                baseline_row=dict(b_row),
                candidate_row=dict(c_row),
                key_values=kv,
            ))

    unchanged_rows = len(matched_keys) - changed_rows
    values_compared = len(matched_keys) * len(compare_cols)
    unequal_vars = sum(1 for v in by_variable.values() if v.status != "equal")

    passed = (
        unequal_vars == 0
        and not added_keys
        and not removed_keys
        and not base_dups
        and not cand_dups
    )

    return DatasetDiffResult(
        dataset=baseline.name or candidate.name,
        key_column=key_name,
        verdict="PASS" if passed else "FAIL",
        baseline_rows=len(baseline),
        candidate_rows=len(candidate),
        matched_rows=len(matched_keys),
        unchanged_rows=unchanged_rows,
        changed_rows=changed_rows,
        added_keys=added_keys,
        removed_keys=removed_keys,
        duplicate_keys_baseline=base_dups,
        duplicate_keys_candidate=cand_dups,
        columns_in_both=cols_in_both,
        columns_only_baseline=cols_only_base,
        columns_only_candidate=cols_only_cand,
        column_order_changed=column_order_changed,
        values_compared=values_compared,
        total_cell_diffs=len(all_cell_diffs),
        abs_tol=abs_tol,
        by_variable=by_variable,
        row_diffs=row_diffs,
        cell_diffs=all_cell_diffs,
        baseline_profiles=profile_table(baseline) if include_profiles else [],
        candidate_profiles=profile_table(candidate) if include_profiles else [],
        key_columns=list(key_cols),
        rel_tol=rel_tol,
        column_tolerances={c: {"abs_tol": a, "rel_tol": r} for c, (a, r) in col_tols.items() if c not in unused_tol_cols},
        unused_tolerance_columns=unused_tol_cols,
    )
