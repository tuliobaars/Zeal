# SPDX-License-Identifier: MIT
"""Core data models for zeal-diff-workbench (pure Python 3.11+ stdlib)."""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Any, Iterator


VALID_TYPES = frozenset({"text", "integer", "float", "date", "datetime", "boolean"})
VALID_CORES = frozenset({"Req", "Cond", "Perm"})
VALID_SEVERITIES = frozenset({"error", "warning", "info"})


@dataclass(frozen=True)
class ColumnSpec:
    """Schema specification for a single dataset column."""

    name: str
    label: str = ""
    dtype: str = "text"
    required: bool = False
    nullable: bool = True
    unique: bool = False
    core: str = "Perm"
    allowed_values: tuple[str, ...] = ()
    min_value: float | None = None
    max_value: float | None = None
    pattern: str | None = None
    origin: str = ""
    rule: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label,
            "dtype": self.dtype,
            "required": self.required,
            "nullable": self.nullable,
            "unique": self.unique,
            "core": self.core,
            "allowed_values": list(self.allowed_values),
            "min_value": self.min_value,
            "max_value": self.max_value,
            "pattern": self.pattern,
            "origin": self.origin,
            "rule": self.rule,
        }


@dataclass(frozen=True)
class DatasetSchema:
    """Schema contract describing a tabular dataset (e.g., ADSL, ADAE, ADLB)."""

    name: str
    label: str = ""
    key_column: str | None = "USUBJID"
    unique_key: bool = False
    columns: tuple[ColumnSpec, ...] = ()
    required_columns: tuple[str, ...] = ()
    standard: str = ""
    description: str = ""

    def column_map(self) -> dict[str, ColumnSpec]:
        return {col.name: col for col in self.columns}

    def all_required_columns(self) -> list[str]:
        seen: dict[str, None] = {}
        for col_name in self.required_columns:
            seen[col_name] = None
        for col in self.columns:
            if col.required:
                seen[col.name] = None
        return list(seen.keys())

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label,
            "key_column": self.key_column,
            "unique_key": self.unique_key,
            "required_columns": list(self.all_required_columns()),
            "columns": [c.to_dict() for c in self.columns],
            "standard": self.standard,
            "description": self.description,
        }


@dataclass
class DatasetTable:
    """Pure-Python in-memory tabular dataset with labels, codelists, and metadata."""

    name: str
    columns: list[str]
    rows: list[dict[str, Any]] = field(default_factory=list)
    labels: dict[str, str] = field(default_factory=dict)
    codelists: dict[str, list[str]] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.columns = list(dict.fromkeys(self.columns))
        normalized_rows: list[dict[str, Any]] = []
        for row in self.rows:
            entry = {col: row.get(col) for col in self.columns}
            for extra_key in row:
                if extra_key not in entry:
                    self.columns.append(extra_key)
                    entry[extra_key] = row[extra_key]
            normalized_rows.append(entry)
        self.rows = normalized_rows

    def __len__(self) -> int:
        return len(self.rows)

    def __iter__(self) -> Iterator[dict[str, Any]]:
        return iter(self.rows)

    def copy(self) -> DatasetTable:
        return DatasetTable(
            name=self.name,
            columns=list(self.columns),
            rows=[dict(r) for r in self.rows],
            labels=dict(self.labels),
            codelists={k: list(v) for k, v in self.codelists.items()},
            metadata=copy.deepcopy(self.metadata),
        )

    def column_values(self, col: str) -> list[Any]:
        if col not in self.columns:
            raise KeyError(f"Column {col!r} not found in dataset {self.name!r}")
        return [row.get(col) for row in self.rows]

    def has_column(self, col: str) -> bool:
        return col in self.columns

    def select(self, cols: list[str]) -> DatasetTable:
        kept = [c for c in cols if c in self.columns]
        return DatasetTable(
            name=self.name,
            columns=kept,
            rows=[{c: r.get(c) for c in kept} for r in self.rows],
            labels={k: v for k, v in self.labels.items() if k in kept},
            codelists={k: list(v) for k, v in self.codelists.items() if k in kept},
            metadata=copy.deepcopy(self.metadata),
        )

    def filter_rows(self, predicate) -> DatasetTable:
        return DatasetTable(
            name=self.name,
            columns=list(self.columns),
            rows=[dict(r) for r in self.rows if predicate(r)],
            labels=dict(self.labels),
            codelists={k: list(v) for k, v in self.codelists.items()},
            metadata=copy.deepcopy(self.metadata),
        )

    def to_records(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.rows]

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "columns": list(self.columns),
            "row_count": len(self.rows),
            "labels": dict(self.labels),
            "codelists": {k: list(v) for k, v in self.codelists.items()},
            "metadata": copy.deepcopy(self.metadata),
            "rows": [dict(r) for r in self.rows],
        }


@dataclass(frozen=True)
class ContractIssue:
    """A single validation finding (error, warning, or info)."""

    dataset: str
    rule: str
    severity: str
    message: str
    column: str | None = None
    row_index: int | None = None
    key_value: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "dataset": self.dataset,
            "rule": self.rule,
            "severity": self.severity,
            "message": self.message,
            "column": self.column,
            "row_index": self.row_index,
            "key_value": self.key_value,
            "details": dict(self.details),
        }


@dataclass
class ContractReport:
    """Result of validating one or more datasets against schema/ADaM contracts."""

    verdict: str
    checked_datasets: list[str] = field(default_factory=list)
    missing_datasets: list[str] = field(default_factory=list)
    extra_datasets: list[str] = field(default_factory=list)
    issues: list[ContractIssue] = field(default_factory=list)
    missing_defaults: list[str] = field(default_factory=list)
    orphan_subjects: dict[str, int] = field(default_factory=dict)
    dataset_summaries: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def errors(self) -> list[ContractIssue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list[ContractIssue]:
        return [i for i in self.issues if i.severity == "warning"]

    @property
    def passed(self) -> bool:
        return self.verdict in ("PASS", "WARN")

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "passed": self.passed,
            "error_count": len(self.errors),
            "warning_count": len(self.warnings),
            "checked_datasets": list(self.checked_datasets),
            "missing_datasets": list(self.missing_datasets),
            "extra_datasets": list(self.extra_datasets),
            "missing_defaults": list(self.missing_defaults),
            "orphan_subjects": dict(self.orphan_subjects),
            "dataset_summaries": copy.deepcopy(self.dataset_summaries),
            "issues": [i.to_dict() for i in self.issues],
        }


@dataclass(frozen=True)
class ColumnTolerance:
    """Numeric comparison tolerance for one column.

    Two numbers ``a`` and ``b`` are judged equal when
    ``|a - b| <= max(abs_tol, rel_tol * max(|a|, |b|))`` (``math.isclose`` semantics).
    A component left as ``None`` inherits the dataset-level default passed to the diff.
    """

    abs_tol: float | None = None
    rel_tol: float | None = None

    def __post_init__(self) -> None:
        for name in ("abs_tol", "rel_tol"):
            value = getattr(self, name)
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{name} must be a number, got {value!r}")
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"{name} must be a finite, non-negative number, got {value!r}")

    def resolve(self, default_abs: float, default_rel: float) -> tuple[float, float]:
        """Return the effective (abs_tol, rel_tol) pair, inheriting unset components."""
        return (
            float(default_abs if self.abs_tol is None else self.abs_tol),
            float(default_rel if self.rel_tol is None else self.rel_tol),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"abs_tol": self.abs_tol, "rel_tol": self.rel_tol}


@dataclass(frozen=True)
class CellDiff:
    """Single cell difference for a matched key across baseline and candidate."""

    key: str
    column: str
    baseline: Any
    candidate: Any
    kind: str  # value_changed, type_changed, null_added, null_removed, whitespace_only
    numeric_delta: float | None = None
    # Structured key components, e.g. (("USUBJID", "S1"), ("PARAMCD", "ALT"), ("AVISIT", "WEEK 4")).
    key_values: tuple[tuple[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "key_values": dict(self.key_values),
            "column": self.column,
            "baseline": self.baseline,
            "candidate": self.candidate,
            "kind": self.kind,
            "numeric_delta": self.numeric_delta,
        }


@dataclass(frozen=True)
class RowDiff:
    """Row-level diff entry for added, removed, or modified records."""

    key: str
    status: str  # added, removed, changed
    changed_columns: tuple[str, ...] = ()
    cell_diffs: tuple[CellDiff, ...] = ()
    baseline_row: dict[str, Any] | None = None
    candidate_row: dict[str, Any] | None = None
    key_values: tuple[tuple[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "key_values": dict(self.key_values),
            "status": self.status,
            "changed_columns": list(self.changed_columns),
            "cell_diffs": [c.to_dict() for c in self.cell_diffs],
            "baseline_row": dict(self.baseline_row) if self.baseline_row is not None else None,
            "candidate_row": dict(self.candidate_row) if self.candidate_row is not None else None,
        }


@dataclass
class VariableDiffSummary:
    """Per-variable comparison scorecard across matched rows."""

    column: str
    label: str
    status: str  # equal, different, missing_in_baseline, missing_in_candidate
    compared_count: int = 0
    equal_count: int = 0
    diff_count: int = 0
    null_added: int = 0
    null_removed: int = 0
    type_mismatches: int = 0
    whitespace_diffs: int = 0
    max_abs_delta: float | None = None
    examples: list[dict[str, Any]] = field(default_factory=list)
    # Numeric values that were not bit-identical but were judged equal within tolerance.
    within_tolerance: int = 0
    # Effective numeric tolerance applied to this column (None when not compared).
    abs_tol: float | None = None
    rel_tol: float | None = None
    tolerance_source: str = "default"  # default, column
    # Values that matched only because of the NullPolicy (e.g. "" vs missing, 0 vs missing).
    na_equalized: int = 0

    @property
    def match_rate(self) -> float:
        if self.compared_count == 0:
            return 1.0 if self.status == "equal" else 0.0
        return round(self.equal_count / self.compared_count, 6)

    def to_dict(self) -> dict[str, Any]:
        return {
            "column": self.column,
            "label": self.label,
            "status": self.status,
            "compared_count": self.compared_count,
            "equal_count": self.equal_count,
            "diff_count": self.diff_count,
            "match_rate": self.match_rate,
            "null_added": self.null_added,
            "null_removed": self.null_removed,
            "type_mismatches": self.type_mismatches,
            "whitespace_diffs": self.whitespace_diffs,
            "max_abs_delta": self.max_abs_delta,
            "within_tolerance": self.within_tolerance,
            "na_equalized": self.na_equalized,
            "tolerance": {
                "abs_tol": self.abs_tol,
                "rel_tol": self.rel_tol,
                "source": self.tolerance_source,
            },
            "examples": list(self.examples),
        }


@dataclass
class ColumnProfile:
    """Summary profile for a single column (adapted from Zeal's inspector)."""

    column: str
    label: str
    filled: int
    missing: int
    distinct: int
    inferred_type: str
    value_range: list[Any] | None = None
    top_values: list[list[Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "column": self.column,
            "label": self.label,
            "filled": self.filled,
            "missing": self.missing,
            "distinct": self.distinct,
            "inferred_type": self.inferred_type,
            "range": list(self.value_range) if self.value_range is not None else None,
            "top_values": [list(item) for item in self.top_values],
        }


@dataclass
class DatasetDiffResult:
    """Complete keyed comparison result between baseline and candidate tables.

    ``key_column`` is the display name of the alignment key: the column name for a
    single key (v1) or the ``|``-joined column names for a composite key.
    ``key_columns`` always holds the structured list of key columns.
    """

    dataset: str
    key_column: str
    verdict: str  # PASS, FAIL
    baseline_rows: int
    candidate_rows: int
    matched_rows: int
    unchanged_rows: int
    changed_rows: int
    added_keys: list[str]
    removed_keys: list[str]
    duplicate_keys_baseline: list[str]
    duplicate_keys_candidate: list[str]
    columns_in_both: list[str]
    columns_only_baseline: list[str]
    columns_only_candidate: list[str]
    column_order_changed: bool
    values_compared: int
    total_cell_diffs: int
    abs_tol: float
    by_variable: dict[str, VariableDiffSummary] = field(default_factory=dict)
    row_diffs: list[RowDiff] = field(default_factory=list)
    cell_diffs: list[CellDiff] = field(default_factory=list)
    baseline_profiles: list[ColumnProfile] = field(default_factory=list)
    candidate_profiles: list[ColumnProfile] = field(default_factory=list)
    key_columns: list[str] = field(default_factory=list)
    rel_tol: float = 0.0
    # Effective per-column overrides: {column: {"abs_tol": float, "rel_tol": float}}
    column_tolerances: dict[str, dict[str, float]] = field(default_factory=dict)
    # Tolerance overrides naming columns present in neither table (likely typos).
    unused_tolerance_columns: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.key_columns:
            self.key_columns = [self.key_column]

    @property
    def is_composite_key(self) -> bool:
        return len(self.key_columns) > 1

    @property
    def values_within_tolerance(self) -> int:
        return sum(v.within_tolerance for v in self.by_variable.values())

    def to_dict(self) -> dict[str, Any]:
        equal_vars = sum(1 for v in self.by_variable.values() if v.status == "equal")
        unequal_vars = len(self.by_variable) - equal_vars
        return {
            "dataset": self.dataset,
            "key_column": self.key_column,
            "key_columns": list(self.key_columns),
            "verdict": self.verdict,
            "abs_tol": self.abs_tol,
            "rel_tol": self.rel_tol,
            "tolerances": {
                "default": {"abs_tol": self.abs_tol, "rel_tol": self.rel_tol},
                "columns": copy.deepcopy(self.column_tolerances),
                "unused_columns": list(self.unused_tolerance_columns),
            },
            "rows": {
                "baseline": self.baseline_rows,
                "candidate": self.candidate_rows,
                "matched": self.matched_rows,
                "unchanged": self.unchanged_rows,
                "changed": self.changed_rows,
                "added": len(self.added_keys),
                "removed": len(self.removed_keys),
                "added_keys": list(self.added_keys),
                "removed_keys": list(self.removed_keys),
                "duplicate_keys_baseline": list(self.duplicate_keys_baseline),
                "duplicate_keys_candidate": list(self.duplicate_keys_candidate),
            },
            "schema": {
                "in_both": list(self.columns_in_both),
                "only_baseline": list(self.columns_only_baseline),
                "only_candidate": list(self.columns_only_candidate),
                "order_changed": self.column_order_changed,
            },
            "variables": {
                "compared": len(self.by_variable),
                "equal": equal_vars,
                "unequal": unequal_vars,
            },
            "values_compared": self.values_compared,
            "values_within_tolerance": self.values_within_tolerance,
            "total_cell_diffs": self.total_cell_diffs,
            "by_variable": {k: v.to_dict() for k, v in self.by_variable.items()},
            "row_diffs": [r.to_dict() for r in self.row_diffs],
            "cell_diffs": [c.to_dict() for c in self.cell_diffs],
            "profiles": {
                "baseline": [p.to_dict() for p in self.baseline_profiles],
                "candidate": [p.to_dict() for p in self.candidate_profiles],
            },
        }


RULE_STATUSES = ("pass", "fail", "error", "not_applicable")


@dataclass
class RuleFinding:
    """Outcome of one YAML rule on one dataset (and side) - see :mod:`diff_workbench.rules`."""

    rule_id: str
    rule_type: str  # cross_column, conditional, tolerance, drift
    dataset: str
    severity: str  # error, warning, info
    status: str  # pass, fail, error, not_applicable
    side: str = "dataset"  # dataset, baseline, candidate, comparison
    message: str = ""
    description: str = ""
    pack: str = ""
    checked: int = 0  # rows (or drift groups) in scope
    failed: int = 0  # rows (or groups) violating the rule
    skipped: int = 0  # rows whose result was unknown because of nulls (on_null: skip)
    errors: int = 0  # rows whose evaluation raised (e.g. text used in arithmetic)
    examples: list[dict[str, Any]] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)

    @property
    def is_violation(self) -> bool:
        return self.status in ("fail", "error")

    @property
    def effective_severity(self) -> str:
        """Rules that cannot be evaluated are always treated as errors (fail-safe)."""
        return "error" if self.status == "error" else self.severity

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "rule_type": self.rule_type,
            "dataset": self.dataset,
            "side": self.side,
            "severity": self.severity,
            "effective_severity": self.effective_severity,
            "status": self.status,
            "message": self.message,
            "description": self.description,
            "pack": self.pack,
            "checked": self.checked,
            "failed": self.failed,
            "skipped": self.skipped,
            "errors": self.errors,
            "examples": copy.deepcopy(self.examples),
            "details": copy.deepcopy(self.details),
        }


@dataclass
class RulesReport:
    """All rule findings of one evaluation run."""

    packs: list[str] = field(default_factory=list)
    findings: list[RuleFinding] = field(default_factory=list)

    @property
    def violations(self) -> list[RuleFinding]:
        return [f for f in self.findings if f.is_violation]

    @property
    def verdict(self) -> str:
        sev = {f.effective_severity for f in self.violations}
        if "error" in sev:
            return "FAIL"
        if "warning" in sev:
            return "WARN"
        return "PASS"

    def status_counts(self) -> dict[str, int]:
        counts = {s: 0 for s in RULE_STATUSES}
        for f in self.findings:
            counts[f.status] = counts.get(f.status, 0) + 1
        return counts

    def for_dataset(self, dataset: str) -> RulesReport:
        return RulesReport(
            packs=list(self.packs),
            findings=[f for f in self.findings if f.dataset == dataset],
        )

    def to_contract_issues(self) -> list[ContractIssue]:
        """Map violations to ContractIssues (rule name ``rule:<id>``) for contract reports."""
        issues: list[ContractIssue] = []
        for f in self.violations:
            issues.append(ContractIssue(
                dataset=f.dataset,
                rule=f"rule:{f.rule_id}",
                severity=f.effective_severity,
                message=f.message,
                column=None,
                details={
                    "rule_type": f.rule_type,
                    "side": f.side,
                    "status": f.status,
                    "checked": f.checked,
                    "failed": f.failed,
                    "errors": f.errors,
                    "examples": copy.deepcopy(f.examples),
                    **copy.deepcopy(f.details),
                },
            ))
        return issues

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "packs": list(self.packs),
            "counts": self.status_counts(),
            "violation_count": len(self.violations),
            "findings": [f.to_dict() for f in self.findings],
        }


@dataclass
class ParityCheckResult:
    """Combined contract + diff parity outcome for one dataset."""

    dataset: str
    verdict: str  # PASS, WARN, FAIL
    diff: DatasetDiffResult
    baseline_contract: ContractReport | None = None
    candidate_contract: ContractReport | None = None
    notes: list[str] = field(default_factory=list)
    rules: RulesReport | None = None
    # How the comparison was run (keys, tolerances, filter, NA treatment, columns).
    settings: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "dataset": self.dataset,
            "verdict": self.verdict,
            "settings": copy.deepcopy(self.settings),
            "diff": self.diff.to_dict(),
            "baseline_contract": self.baseline_contract.to_dict() if self.baseline_contract else None,
            "candidate_contract": self.candidate_contract.to_dict() if self.candidate_contract else None,
            "notes": list(self.notes),
            "rules": self.rules.to_dict() if self.rules else None,
        }


@dataclass
class ParityReport:
    """Multi-dataset parity report ready for CLI, JSON, and HTML export."""

    title: str
    verdict: str  # PASS, WARN, FAIL
    generated_at: str
    datasets: dict[str, ParityCheckResult] = field(default_factory=dict)
    baseline_contract: ContractReport | None = None
    candidate_contract: ContractReport | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def summary_metrics(self) -> dict[str, Any]:
        total_rows_baseline = sum(r.diff.baseline_rows for r in self.datasets.values())
        total_rows_candidate = sum(r.diff.candidate_rows for r in self.datasets.values())
        total_values_compared = sum(r.diff.values_compared for r in self.datasets.values())
        total_cell_diffs = sum(r.diff.total_cell_diffs for r in self.datasets.values())
        total_within_tol = sum(r.diff.values_within_tolerance for r in self.datasets.values())
        total_added = sum(len(r.diff.added_keys) for r in self.datasets.values())
        total_removed = sum(len(r.diff.removed_keys) for r in self.datasets.values())
        total_changed_rows = sum(r.diff.changed_rows for r in self.datasets.values())
        passing_datasets = sum(1 for r in self.datasets.values() if r.verdict == "PASS")
        rule_findings = [f for r in self.datasets.values() if r.rules for f in r.rules.findings]
        return {
            "dataset_count": len(self.datasets),
            "passing_datasets": passing_datasets,
            "failing_datasets": len(self.datasets) - passing_datasets,
            "total_rows_baseline": total_rows_baseline,
            "total_rows_candidate": total_rows_candidate,
            "total_values_compared": total_values_compared,
            "total_cell_diffs": total_cell_diffs,
            "total_values_within_tolerance": total_within_tol,
            "total_added_rows": total_added,
            "total_removed_rows": total_removed,
            "total_changed_rows": total_changed_rows,
            "rules_evaluated": sum(1 for f in rule_findings if f.status != "not_applicable"),
            "rule_violations": sum(1 for f in rule_findings if f.is_violation),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": "1.0",
            "title": self.title,
            "verdict": self.verdict,
            "generated_at": self.generated_at,
            "summary": self.summary_metrics(),
            "metadata": copy.deepcopy(self.metadata),
            "baseline_contract": self.baseline_contract.to_dict() if self.baseline_contract else None,
            "candidate_contract": self.candidate_contract.to_dict() if self.candidate_contract else None,
            "datasets": {k: v.to_dict() for k, v in self.datasets.items()},
        }
