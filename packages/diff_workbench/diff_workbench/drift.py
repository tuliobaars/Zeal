# SPDX-License-Identifier: MIT
"""Longitudinal data-cut drift profiling (pure stdlib).

Compares successive data cuts of the same study (e.g. IA1 -> IA2 -> FINAL):

* **cohort attrition** - subjects per cut; retained / new / lost subjects; newly discontinued
  subjects (status column, e.g. EOSSTT); attrition rate; subjects per analysis visit;
* **null-rate deltas** - per column missing-value rate and its change;
* **numeric drift** - n, mean, SD, median, min / max / range and the Population Stability
  Index (PSI) per column, optionally per group (e.g. per PARAMCD);
* **categorical shift** - category shares, largest share change, total variation distance,
  categorical PSI, new and disappeared categories;
* **alerts** - thresholds from a YAML file (``--thresholds``) or the built-in defaults.

Every comparison is made against the previous cut and against the first (reference) cut.

PSI = sum((a - e) * ln(a / e)) over bins, where ``e`` / ``a`` are the reference / current
shares. Numeric bins are the reference cut's deciles; empty bins get a share of 1e-4.
Rule of thumb: < 0.1 stable, 0.1-0.25 moderate shift, > 0.25 significant shift.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import math
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .models import DatasetTable
from .preprocess import ISO_DTC_RE, blank_to_none
from .rules import YamlError, load_yaml_file, parse_yaml

PSI_EPSILON = 1e-4


class DriftError(ValueError):
    """Raised for invalid drift inputs or threshold files."""


# ---------------------------------------------------------------------------
# Configuration (profile settings + thresholds)
# ---------------------------------------------------------------------------

COHORT_METRICS = ("attrition_rate", "lost_rate", "lost_subjects", "new_subjects", "discontinued_new",
                  "row_count_rel_change")
NULL_METRICS = ("null_rate", "null_rate_delta")
NUMERIC_METRICS = ("mean_abs_change", "mean_rel_change", "sd_rel_change", "median_rel_change",
                   "range_rel_change", "psi")
CATEGORICAL_METRICS = ("category_shift", "tvd", "category_psi", "new_categories", "lost_categories")
ALL_METRICS = COHORT_METRICS + NULL_METRICS + NUMERIC_METRICS + CATEGORICAL_METRICS
_SEVERITIES = ("error", "warning", "info")
_AGAINST = ("previous", "reference")


@dataclass(frozen=True)
class Threshold:
    id: str
    metric: str
    max: float | None = None
    min: float | None = None
    datasets: tuple[str, ...] | None = None
    columns: tuple[str, ...] | None = None  # None = every column
    against: str = "previous"
    severity: str = "warning"
    description: str = ""

    def applies(self, dataset: str, column: str | None) -> bool:
        if self.datasets is not None and dataset not in self.datasets:
            return False
        return self.columns is None or column is None or column in self.columns

    def violated(self, value: float | None) -> bool:
        if value is None or (isinstance(value, float) and math.isnan(value)):
            return False
        return (self.max is not None and value > self.max) or (self.min is not None and value < self.min)

    def limit_text(self) -> str:
        parts = []
        if self.max is not None:
            parts.append(f"max {self.max:g}")
        if self.min is not None:
            parts.append(f"min {self.min:g}")
        return " / ".join(parts)


@dataclass
class DriftConfig:
    """Profiling settings (``profile:`` section of a thresholds file) and thresholds."""

    name: str = "Built-in drift thresholds"
    subject_column: str = "USUBJID"
    status_column: str = "EOSSTT"
    discontinued_values: tuple[str, ...] = ("DISCONTINUED",)
    visit_column: str = "AVISIT"
    by: dict[str, tuple[str, ...]] = field(default_factory=dict)
    auto_by: tuple[str, ...] = ("PARAMCD",)
    exclude_columns: tuple[str, ...] = ("STUDYID",)
    #: Columns that change by design as follow-up matures between cuts (subject status, end
    #: dates). They are profiled, but only thresholds that name them explicitly alert on them.
    lifecycle_columns: tuple[str, ...] = (
        "EOSSTT", "EOTSTT", "DCSREAS", "DTHFL", "DTHDT", "DTHDTF", "TRTEDT", "TRTDURD", "EOSDT", "LSTALVDT",
    )
    max_categories: int = 30
    psi_bins: int = 10
    min_n: int = 5
    thresholds: tuple[Threshold, ...] = ()
    source: str = "built-in"

    def group_columns(self, dataset: str, table_columns: Sequence[str]) -> tuple[str, ...]:
        if dataset in self.by:
            return tuple(c for c in self.by[dataset] if c in table_columns)
        return tuple(c for c in self.auto_by if c in table_columns)


DEFAULT_THRESHOLDS: tuple[Threshold, ...] = (
    Threshold("COHORT-LOST", "lost_subjects", max=0, severity="error",
              description="Subjects must not disappear between cuts."),
    Threshold("COHORT-ATTRITION", "attrition_rate", max=0.2,
              description="Less than 20% of the previous cut's subjects discontinue or disappear."),
    Threshold("ROWS-SHRINK", "row_count_rel_change", min=0, severity="error",
              description="A later cut never has fewer records."),
    Threshold("NULL-DELTA", "null_rate_delta", max=0.1,
              description="Missing-value rate rises by less than 10 points."),
    Threshold("NUMERIC-PSI", "psi", max=0.25, description="Population Stability Index below 0.25."),
    Threshold("CATEGORY-SHIFT", "category_shift", max=0.15,
              description="No category share moves by 15 points or more."),
)

_TOP_KEYS = {"name", "version", "description", "profile", "defaults", "thresholds"}
_PROFILE_KEYS = {"subject_column", "status_column", "discontinued_values", "visit_column", "by", "auto_by",
                 "exclude_columns", "lifecycle_columns", "max_categories", "psi_bins", "min_n"}
_THRESHOLD_KEYS = {"id", "metric", "max", "min", "dataset", "datasets", "column", "columns", "against",
                   "severity", "description", "enabled"}


def _names(value: Any, where: str, *, upper: bool = False) -> tuple[str, ...] | None:
    if value is None or value == "*":
        return None
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not value or not all(isinstance(v, str) and v.strip() for v in value):
        raise DriftError(f"{where} must be a name or a list of names, got {value!r}")
    return tuple(v.strip().upper() if upper else v.strip() for v in value)


def _limit(value: Any, where: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise DriftError(f"{where} must be a finite number, got {value!r}")
    return float(value)


def load_drift_config(source: str | Path | Mapping[str, Any] | None = None) -> DriftConfig:
    """Load a drift thresholds YAML file (or mapping); None gives the built-in defaults."""
    if source is None:
        return DriftConfig(thresholds=DEFAULT_THRESHOLDS)
    if isinstance(source, Mapping):
        data: Any = dict(source)
        origin = "inline"
    else:
        path = Path(source)
        if not path.is_file():
            raise DriftError(f"Drift thresholds file not found: {path}")
        try:
            data = load_yaml_file(path)
        except YamlError as exc:
            raise DriftError(f"Invalid YAML in {path}: {exc}") from None
        origin = str(path)
    if not isinstance(data, dict):
        raise DriftError(f"{origin}: expected a mapping with 'thresholds'")
    unknown = sorted(set(data) - _TOP_KEYS)
    if unknown:
        raise DriftError(f"{origin}: unknown top-level key(s) {unknown}; allowed: {sorted(_TOP_KEYS)}")

    cfg = DriftConfig(name=str(data.get("name") or Path(origin).stem), source=origin)
    profile = data.get("profile") or {}
    if not isinstance(profile, dict):
        raise DriftError(f"{origin}: 'profile' must be a mapping")
    bad = sorted(set(profile) - _PROFILE_KEYS)
    if bad:
        raise DriftError(f"{origin}: unknown profile key(s) {bad}; allowed: {sorted(_PROFILE_KEYS)}")
    for key in ("subject_column", "status_column", "visit_column"):
        if key in profile:
            if profile[key] is not None and not isinstance(profile[key], str):
                raise DriftError(f"{origin}: profile.{key} must be a column name or null")
            setattr(cfg, key, profile[key] or "")
    if "discontinued_values" in profile:
        cfg.discontinued_values = _names(profile["discontinued_values"], f"{origin}: profile.discontinued_values") or ()
    if "exclude_columns" in profile:
        cfg.exclude_columns = _names(profile["exclude_columns"], f"{origin}: profile.exclude_columns") or ()
    if "lifecycle_columns" in profile:
        cfg.lifecycle_columns = _names(profile["lifecycle_columns"], f"{origin}: profile.lifecycle_columns") or ()
    if "auto_by" in profile:
        cfg.auto_by = _names(profile["auto_by"], f"{origin}: profile.auto_by") or ()
    if "by" in profile:
        by = profile["by"]
        if not isinstance(by, dict):
            raise DriftError(f"{origin}: profile.by must map dataset -> column list")
        cfg.by = {k.upper(): (_names(v, f"{origin}: profile.by.{k}") or ()) for k, v in by.items()}
    for key, low in (("max_categories", 2), ("psi_bins", 2), ("min_n", 1)):
        if key in profile:
            val = profile[key]
            if isinstance(val, bool) or not isinstance(val, int) or val < low:
                raise DriftError(f"{origin}: profile.{key} must be an integer >= {low}")
            setattr(cfg, key, val)

    defaults = data.get("defaults") or {}
    if not isinstance(defaults, dict) or set(defaults) - {"severity", "against"}:
        raise DriftError(f"{origin}: 'defaults' may only set severity and against")
    raw = data.get("thresholds")
    if not isinstance(raw, list) or not raw:
        raise DriftError(f"{origin}: 'thresholds' must be a non-empty list")
    thresholds: list[Threshold] = []
    seen: set[str] = set()
    for idx, entry in enumerate(raw):
        where = f"{origin}: thresholds[{idx}]"
        if not isinstance(entry, dict):
            raise DriftError(f"{where} must be a mapping")
        unknown = sorted(set(entry) - _THRESHOLD_KEYS)
        if unknown:
            raise DriftError(f"{where}: unknown key(s) {unknown}; allowed: {sorted(_THRESHOLD_KEYS)}")
        tid = str(entry.get("id") or "").strip()
        if not tid:
            raise DriftError(f"{where}: 'id' is required")
        where = f"{origin}: threshold {tid!r}"
        if tid in seen:
            raise DriftError(f"{origin}: duplicate threshold id {tid!r}")
        seen.add(tid)
        if entry.get("enabled", True) is False:
            continue
        metric = entry.get("metric")
        if metric not in ALL_METRICS:
            raise DriftError(f"{where}: metric must be one of {', '.join(ALL_METRICS)}, got {metric!r}")
        lo, hi = _limit(entry.get("min"), f"{where}: min"), _limit(entry.get("max"), f"{where}: max")
        if lo is None and hi is None:
            raise DriftError(f"{where}: set max and/or min")
        severity = entry.get("severity", defaults.get("severity", "warning"))
        if severity not in _SEVERITIES:
            raise DriftError(f"{where}: severity must be one of {', '.join(_SEVERITIES)}")
        against = entry.get("against", defaults.get("against", "previous"))
        if against not in _AGAINST:
            raise DriftError(f"{where}: against must be 'previous' or 'reference'")
        if "dataset" in entry and "datasets" in entry:
            raise DriftError(f"{where}: use either 'dataset' or 'datasets'")
        if "column" in entry and "columns" in entry:
            raise DriftError(f"{where}: use either 'column' or 'columns'")
        thresholds.append(Threshold(
            id=tid, metric=metric, max=hi, min=lo, severity=severity, against=against,
            datasets=_names(entry.get("dataset", entry.get("datasets")), f"{where}: dataset", upper=True),
            columns=_names(entry.get("column", entry.get("columns")), f"{where}: column"),
            description=str(entry.get("description") or ""),
        ))
    cfg.thresholds = tuple(thresholds)
    return cfg


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


def _num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return None if isinstance(value, float) and math.isnan(value) else float(value)
    if isinstance(value, str):
        try:
            parsed = float(value.strip())
        except ValueError:
            return None
        return parsed if math.isfinite(parsed) else None
    return None


def numeric_stats(values: Sequence[float]) -> dict[str, float | int | None]:
    if not values:
        return {"n": 0, "mean": None, "sd": None, "median": None, "min": None, "max": None, "range": None}
    lo, hi = min(values), max(values)
    return {
        "n": len(values),
        "mean": statistics.fmean(values),
        "sd": statistics.stdev(values) if len(values) > 1 else None,
        "median": statistics.median(values),
        "min": lo,
        "max": hi,
        "range": hi - lo,
    }


def _rel(new: float | None, old: float | None) -> float | None:
    if new is None or old is None:
        return None
    if old == 0:
        return 0.0 if new == 0 else None
    return abs(new - old) / abs(old)


def _smooth(shares: Sequence[float]) -> list[float]:
    return [max(s, PSI_EPSILON) for s in shares]


def psi_from_shares(expected: Sequence[float], actual: Sequence[float]) -> float:
    """PSI of two share vectors over the same bins (empty bins smoothed to 1e-4)."""
    e, a = _smooth(expected), _smooth(actual)
    return math.fsum((ai - ei) * math.log(ai / ei) for ei, ai in zip(e, a))


def numeric_psi(reference: Sequence[float], current: Sequence[float], *, bins: int = 10) -> float | None:
    """PSI with bins at the reference deciles (``bins`` quantile bins)."""
    if len(reference) < 2 or not current:
        return None
    edges = sorted(set(statistics.quantiles(reference, n=bins, method="inclusive")))

    def shares(values: Sequence[float]) -> list[float]:
        counts = [0] * (len(edges) + 1)
        for v in values:
            lo, hi = 0, len(edges)
            while lo < hi:  # first edge >= v  -> bins are (edge[i-1], edge[i]]
                mid = (lo + hi) // 2
                if edges[mid] < v:
                    lo = mid + 1
                else:
                    hi = mid
            counts[lo] += 1
        return [c / len(values) for c in counts]

    return psi_from_shares(shares(reference), shares(current))


def category_shares(values: Sequence[Any]) -> dict[str, float]:
    present = [str(v) for v in values if v is not None]
    if not present:
        return {}
    counts: dict[str, int] = {}
    for v in present:
        counts[v] = counts.get(v, 0) + 1
    return {k: c / len(present) for k, c in sorted(counts.items())}


def compare_categories(ref: Mapping[str, float], cur: Mapping[str, float]) -> dict[str, Any]:
    cats = sorted(set(ref) | set(cur))
    e = [ref.get(c, 0.0) for c in cats]
    a = [cur.get(c, 0.0) for c in cats]
    diffs = [abs(x - y) for x, y in zip(a, e)]
    return {
        "category_shift": max(diffs, default=0.0),
        "tvd": 0.5 * math.fsum(diffs),
        "category_psi": psi_from_shares(e, a) if ref and cur else None,
        "new_categories": len([c for c in cats if c in cur and c not in ref]),
        "lost_categories": len([c for c in cats if c in ref and c not in cur]),
        "new": [c for c in cats if c in cur and c not in ref],
        "lost": [c for c in cats if c in ref and c not in cur],
    }


# ---------------------------------------------------------------------------
# Profiles
# ---------------------------------------------------------------------------


@dataclass
class DriftAlert:
    id: str
    severity: str
    dataset: str
    metric: str
    value: float | None
    limit: str
    from_cut: str
    to_cut: str
    against: str
    column: str | None = None
    group: dict[str, Any] | None = None
    message: str = ""

    def key(self) -> tuple[Any, ...]:
        group = tuple(sorted((self.group or {}).items()))
        return (self.id, self.dataset, self.column, group, self.from_cut, self.to_cut)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "severity": self.severity, "dataset": self.dataset, "metric": self.metric,
            "column": self.column, "group": self.group, "from_cut": self.from_cut, "to_cut": self.to_cut,
            "against": self.against, "value": self.value, "limit": self.limit, "message": self.message,
        }


@dataclass
class DatasetDrift:
    name: str
    cuts: list[str]
    rows: list[int | None]
    groups_by: list[str] = field(default_factory=list)
    cohort: list[dict[str, Any]] = field(default_factory=list)
    visits: dict[str, list[int]] = field(default_factory=dict)
    nulls: dict[str, list[float | None]] = field(default_factory=dict)
    comparisons: list[dict[str, Any]] = field(default_factory=list)
    numeric: list[dict[str, Any]] = field(default_factory=list)
    categorical: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name, "cuts": list(self.cuts), "rows": list(self.rows), "groups_by": list(self.groups_by),
            "cohort": self.cohort, "visits": self.visits, "nulls": self.nulls, "comparisons": self.comparisons,
            "numeric": self.numeric, "categorical": self.categorical,
        }


@dataclass
class DriftReport:
    title: str
    cuts: list[str]
    datasets: dict[str, DatasetDrift]
    alerts: list[DriftAlert]
    config_name: str
    thresholds: list[dict[str, Any]]
    generated_at: str = ""

    @property
    def verdict(self) -> str:
        sev = {a.severity for a in self.alerts}
        return "FAIL" if "error" in sev else ("WARN" if "warning" in sev else "PASS")

    def to_dict(self) -> dict[str, Any]:
        return {
            "report_kind": "cut_drift",
            "title": self.title,
            "verdict": self.verdict,
            "generated_at": self.generated_at,
            "cuts": list(self.cuts),
            "thresholds_source": self.config_name,
            "thresholds": self.thresholds,
            "alert_count": len(self.alerts),
            "alerts": [a.to_dict() for a in self.alerts],
            "datasets": {k: v.to_dict() for k, v in self.datasets.items()},
        }


def _is_date_like(values: Sequence[Any]) -> bool:
    sample = [v for v in values[:200] if isinstance(v, str)]
    return bool(sample) and all(ISO_DTC_RE.match(s) and len(s) >= 7 for s in sample)


def _classify(cfg: DriftConfig, dataset: str, tables: Sequence[DatasetTable | None]) -> tuple[list[str], list[str]]:
    """Split profiled columns into numeric and categorical (identifiers, dates, high-cardinality text skipped)."""
    columns: list[str] = []
    for t in tables:
        if t is not None:
            columns += [c for c in t.columns if c not in columns]
    skip = set(cfg.exclude_columns) | {cfg.subject_column} | set(cfg.group_columns(dataset, columns))
    numeric, categorical = [], []
    for col in columns:
        if col in skip or col.endswith("SEQ"):
            continue
        values = [blank_to_none(r.get(col)) for t in tables if t is not None and col in t.columns for r in t.rows]
        present = [v for v in values if v is not None]
        if not present or _is_date_like(present):
            continue
        if not col.endswith("ID") and all(_num(v) is not None for v in present):
            numeric.append(col)
        elif len({str(v) for v in present}) <= cfg.max_categories:
            categorical.append(col)
    return numeric, categorical


def _grouped(table: DatasetTable, by: Sequence[str]) -> dict[tuple[Any, ...], list[Mapping[str, Any]]]:
    groups: dict[tuple[Any, ...], list[Mapping[str, Any]]] = {}
    for row in table.rows:
        groups.setdefault(tuple(blank_to_none(row.get(b)) for b in by), []).append(row)
    return groups


def _cohort(cfg: DriftConfig, cuts: Sequence[str], tables: Sequence[DatasetTable | None]) -> list[dict[str, Any]]:
    subj_col, status_col = cfg.subject_column, cfg.status_column
    subjects: list[set[str] | None] = []
    disc: list[set[str] | None] = []
    for t in tables:
        if t is None or subj_col not in t.columns:
            subjects.append(None)
            disc.append(None)
            continue
        subjects.append({str(r[subj_col]) for r in t.rows if blank_to_none(r.get(subj_col)) is not None})
        if status_col and status_col in t.columns:
            disc.append({str(r[subj_col]) for r in t.rows
                         if str(blank_to_none(r.get(status_col)) or "") in cfg.discontinued_values})
        else:
            disc.append(None)
    steps = []
    for i, cut in enumerate(cuts):
        cur = subjects[i]
        step: dict[str, Any] = {"cut": cut, "subjects": len(cur) if cur is not None else None,
                                "discontinued": len(disc[i]) if disc[i] is not None else None}
        for against, j in (("previous", i - 1), ("reference", 0)):
            if i == 0 or j < 0 or cur is None or subjects[j] is None:
                continue
            prev = subjects[j]
            lost = prev - cur
            new_disc = None
            if disc[i] is not None and disc[j] is not None:
                new_disc = len((disc[i] & prev) - disc[j])
            attrition = (len(lost) + (new_disc or 0)) / len(prev) if prev else None
            step[against] = {
                "from_cut": cuts[j], "retained": len(prev & cur), "new_subjects": len(cur - prev),
                "lost_subjects": len(lost), "lost": sorted(lost)[:20],
                "lost_rate": len(lost) / len(prev) if prev else None,
                "discontinued_new": new_disc, "attrition_rate": attrition,
            }
        steps.append(step)
    return steps


def profile_cuts(
    cuts: Sequence[tuple[str, Mapping[str, DatasetTable]]],
    config: DriftConfig | None = None,
    *,
    datasets: Sequence[str] | None = None,
    title: str = "Data-cut drift profile",
) -> DriftReport:
    """Profile drift across two or more data cuts ``[(label, {dataset: table}), ...]``."""
    if len(cuts) < 2:
        raise DriftError("Drift profiling needs at least two data cuts.")
    labels = [label for label, _ in cuts]
    if len(set(labels)) != len(labels):
        raise DriftError(f"Cut labels must be unique, got {labels}")
    cfg = config or load_drift_config(None)
    names = sorted({n.upper() for _, bundle in cuts for n in bundle})
    if datasets:
        wanted = [d.upper() for d in datasets]
        missing = [d for d in wanted if d not in names]
        if missing:
            raise DriftError(f"Dataset(s) {', '.join(missing)} not found in any cut")
        names = wanted

    report = DriftReport(
        title=title, cuts=labels, datasets={}, alerts=[], config_name=cfg.name,
        thresholds=[{"id": t.id, "metric": t.metric, "limit": t.limit_text(), "against": t.against,
                     "severity": t.severity, "datasets": list(t.datasets) if t.datasets else "*",
                     "columns": list(t.columns) if t.columns else "*", "description": t.description}
                    for t in cfg.thresholds],
        generated_at=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    for name in names:
        tables: list[DatasetTable | None] = [
            next((t for n, t in bundle.items() if n.upper() == name), None) for _, bundle in cuts
        ]
        report.datasets[name] = _profile_dataset(cfg, name, labels, tables, report.alerts)
    report.alerts.sort(key=lambda a: ({"error": 0, "warning": 1, "info": 2}[a.severity], a.dataset, a.id,
                                      a.column or "", str(a.group), a.to_cut))
    return report


def _alert(cfg: DriftConfig, alerts: list[DriftAlert], *, metric: str, value: float | None, dataset: str,
           against: str, from_cut: str, to_cut: str, column: str | None = None,
           group: dict[str, Any] | None = None) -> None:
    for th in cfg.thresholds:
        # null_rate is a level, not a change: it ignores `against`
        if th.metric != metric or (metric != "null_rate" and th.against != against) or not th.applies(dataset, column):
            continue
        if column in cfg.lifecycle_columns and (th.columns is None or column not in th.columns):
            continue
        if th.violated(value):
            where = dataset + (f".{column}" if column else "") + (
                " [" + ", ".join(f"{k}={v}" for k, v in group.items()) + "]" if group else "")
            alerts.append(DriftAlert(
                id=th.id, severity=th.severity, dataset=dataset, metric=metric, value=value,
                limit=th.limit_text(), from_cut=from_cut, to_cut=to_cut, against=against, column=column,
                group=group, message=f"{where} {metric}={value:.4g} ({th.limit_text()}) {from_cut} -> {to_cut}",
            ))


def _profile_dataset(cfg: DriftConfig, name: str, labels: list[str], tables: list[DatasetTable | None],
                     alerts: list[DriftAlert]) -> DatasetDrift:
    rows = [len(t) if t is not None else None for t in tables]
    all_cols = [c for t in tables if t is not None for c in t.columns]
    by = list(cfg.group_columns(name, all_cols))
    out = DatasetDrift(name=name, cuts=labels, rows=rows, groups_by=by)
    numeric, categorical = _classify(cfg, name, tables)

    # cohort & visits
    out.cohort = _cohort(cfg, labels, tables)
    for step in out.cohort:
        for against in _AGAINST:
            cmp = step.get(against)
            if cmp:
                for metric in ("attrition_rate", "lost_rate", "lost_subjects", "new_subjects", "discontinued_new"):
                    _alert(cfg, alerts, metric=metric, value=cmp[metric], dataset=name, against=against,
                           from_cut=cmp["from_cut"], to_cut=step["cut"])
    visit_col = cfg.visit_column
    if visit_col and any(t is not None and visit_col in t.columns for t in tables):
        visit_names: list[str] = []
        per_cut: list[dict[str, int]] = []
        for t in tables:
            counts: dict[str, set[str]] = {}
            if t is not None and visit_col in t.columns:
                for r in t.rows:
                    v = blank_to_none(r.get(visit_col))
                    if v is not None:
                        counts.setdefault(str(v), set()).add(str(r.get(cfg.subject_column)))
                        if str(v) not in visit_names:
                            visit_names.append(str(v))
            per_cut.append({k: len(s) for k, s in counts.items()})
        out.visits = {v: [c.get(v, 0) for c in per_cut] for v in visit_names}

    # null rates
    for col in dict.fromkeys(all_cols):
        rates = []
        for t in tables:
            if t is None or col not in t.columns or not t.rows:
                rates.append(None)
            else:
                rates.append(sum(1 for r in t.rows if blank_to_none(r.get(col)) is None) / len(t.rows))
        out.nulls[col] = rates

    # comparisons: row counts, null deltas, dataset presence
    for i in range(1, len(labels)):
        for against, j in (("previous", i - 1), ("reference", 0)):
            entry: dict[str, Any] = {"from_cut": labels[j], "to_cut": labels[i], "against": against}
            if rows[j] is not None and rows[i] is None:
                entry["dataset_missing"] = True
                alerts.append(DriftAlert(
                    id="DATASET-MISSING", severity="error", dataset=name, metric="dataset_missing", value=1.0,
                    limit="present in every later cut", from_cut=labels[j], to_cut=labels[i], against=against,
                    message=f"{name} is present in {labels[j]} but missing in {labels[i]}",
                ))
            if rows[j] and rows[i] is not None:
                entry["row_count_rel_change"] = (rows[i] - rows[j]) / rows[j]
                _alert(cfg, alerts, metric="row_count_rel_change", value=entry["row_count_rel_change"],
                       dataset=name, against=against, from_cut=labels[j], to_cut=labels[i])
            deltas = {}
            for col, rates in out.nulls.items():
                if rates[i] is not None and rates[j] is not None:
                    deltas[col] = rates[i] - rates[j]
                    _alert(cfg, alerts, metric="null_rate_delta", value=deltas[col], dataset=name, column=col,
                           against=against, from_cut=labels[j], to_cut=labels[i])
            entry["null_rate_delta"] = deltas
            out.comparisons.append(entry)
    for i, label in enumerate(labels):
        for col, rates in out.nulls.items():
            if rates[i] is not None and i > 0:
                _alert(cfg, alerts, metric="null_rate", value=rates[i], dataset=name, column=col,
                       against="previous", from_cut=labels[i - 1], to_cut=label)

    # numeric & categorical drift per group
    grouped = [(_grouped(t, by) if t is not None else {}) for t in tables]
    group_keys = sorted({k for g in grouped for k in g}, key=lambda k: tuple((v is not None, str(v)) for v in k))
    for gkey in group_keys:
        group = dict(zip(by, gkey)) if by else None
        for col in numeric:
            values = [[_num(r.get(col)) for r in g.get(gkey, [])] for g in grouped]
            values = [[v for v in vs if v is not None] for vs in values]
            if not any(values):
                continue
            stats = [numeric_stats(vs) if tables[i] is not None else None for i, vs in enumerate(values)]
            cmps = []
            for i in range(1, len(labels)):
                for against, j in (("previous", i - 1), ("reference", 0)):
                    a, b = stats[i], stats[j]
                    if a is None or b is None or not a["n"] or not b["n"]:
                        continue
                    cmp = {
                        "from_cut": labels[j], "to_cut": labels[i], "against": against,
                        "mean_abs_change": abs(a["mean"] - b["mean"]),
                        "mean_rel_change": _rel(a["mean"], b["mean"]),
                        "sd_rel_change": _rel(a["sd"], b["sd"]),
                        "median_rel_change": _rel(a["median"], b["median"]),
                        "range_rel_change": _rel(a["range"], b["range"]),
                        "psi": numeric_psi(values[j], values[i], bins=cfg.psi_bins)
                        if min(len(values[j]), len(values[i])) >= cfg.min_n else None,
                    }
                    cmps.append(cmp)
                    for metric in NUMERIC_METRICS:
                        _alert(cfg, alerts, metric=metric, value=cmp[metric], dataset=name, column=col,
                               group=group, against=against, from_cut=labels[j], to_cut=labels[i])
            out.numeric.append({"column": col, "group": group, "stats": stats, "comparisons": cmps})
        for col in categorical:
            vals = [[blank_to_none(r.get(col)) for r in g.get(gkey, [])] for g in grouped]
            shares = [category_shares(vs) if tables[i] is not None else None for i, vs in enumerate(vals)]
            if not any(shares):
                continue
            cmps = []
            for i in range(1, len(labels)):
                for against, j in (("previous", i - 1), ("reference", 0)):
                    if not shares[i] or not shares[j] or min(len(vals[i]), len(vals[j])) < cfg.min_n:
                        continue
                    cmp = {"from_cut": labels[j], "to_cut": labels[i], "against": against,
                           **compare_categories(shares[j], shares[i])}
                    cmps.append(cmp)
                    for metric in CATEGORICAL_METRICS:
                        _alert(cfg, alerts, metric=metric, value=cmp[metric], dataset=name, column=col,
                               group=group, against=against, from_cut=labels[j], to_cut=labels[i])
            out.categorical.append({"column": col, "group": group, "shares": shares, "comparisons": cmps})
    return out


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def _fmt(v: Any, digits: int = 4) -> str:
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:.{digits}g}"
    return str(v)


def format_drift_report(report: DriftReport, *, max_alerts: int = 25) -> str:
    lines = [f"{report.title} - Verdict: {report.verdict}",
             f"Cuts: {' -> '.join(report.cuts)} | thresholds: {report.config_name} | alerts: {len(report.alerts)}"]
    for name, ds in report.datasets.items():
        rows = " -> ".join(_fmt(r) for r in ds.rows)
        subj = " -> ".join(_fmt(s.get("subjects")) for s in ds.cohort)
        lines.append(f"  {name}: records {rows}; subjects {subj}"
                     + (f"; grouped by {', '.join(ds.groups_by)}" if ds.groups_by else ""))
        for step in ds.cohort[1:]:
            prev = step.get("previous")
            if prev:
                lines.append(
                    f"    {prev['from_cut']} -> {step['cut']}: retained {prev['retained']}, "
                    f"new {prev['new_subjects']}, lost {prev['lost_subjects']}, newly discontinued "
                    f"{_fmt(prev['discontinued_new'])}, attrition {_fmt(prev['attrition_rate'], 3)}"
                )
    for alert in report.alerts[:max_alerts]:
        lines.append(f"  [{alert.severity.upper()}] {alert.id}: {alert.message}")
    if len(report.alerts) > max_alerts:
        lines.append(f"  ... {len(report.alerts) - max_alerts} more alert(s)")
    return "\n".join(lines)


def render_drift_markdown(report: DriftReport) -> str:
    lines = [f"# {report.title}", "", f"- **Verdict:** `{report.verdict}`",
             f"- **Cuts:** {' -> '.join(report.cuts)}", f"- **Thresholds:** {report.config_name}",
             f"- **Alerts:** {len(report.alerts)}", ""]
    lines += ["## Alerts", "", "| Severity | Id | Dataset | Column | Group | Cuts | Metric | Value | Limit |",
              "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for a in report.alerts:
        group = ", ".join(f"{k}={v}" for k, v in (a.group or {}).items())
        lines.append(f"| `{a.severity}` | `{a.id}` | {a.dataset} | {a.column or ''} | {group} | "
                     f"{a.from_cut} -> {a.to_cut} | {a.metric} | {_fmt(a.value)} | {a.limit} |")
    if not report.alerts:
        lines.append("| - | - | - | - | - | - | - | - | - |")
    for name, ds in report.datasets.items():
        lines += ["", f"## {name}", "", "| Cut | Records | Subjects | Retained | New | Lost | Newly discontinued "
                  "| Attrition |", "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
        for step, rows in zip(ds.cohort, ds.rows):
            prev = step.get("previous") or {}
            lines.append(f"| {step['cut']} | {_fmt(rows)} | {_fmt(step.get('subjects'))} | {_fmt(prev.get('retained'))} "
                         f"| {_fmt(prev.get('new_subjects'))} | {_fmt(prev.get('lost_subjects'))} | "
                         f"{_fmt(prev.get('discontinued_new'))} | {_fmt(prev.get('attrition_rate'), 3)} |")
        top = sorted((c | {"column": n["column"], "group": n["group"]} for n in ds.numeric for c in n["comparisons"]
                      if c["against"] == "previous" and c["psi"] is not None), key=lambda c: -c["psi"])[:10]
        if top:
            lines += ["", "| Column | Group | Cuts | Mean change | PSI |", "| --- | --- | --- | ---: | ---: |"]
            for c in top:
                group = ", ".join(f"{k}={v}" for k, v in (c["group"] or {}).items())
                lines.append(f"| {c['column']} | {group} | {c['from_cut']} -> {c['to_cut']} | "
                             f"{_fmt(c['mean_rel_change'], 3)} | {_fmt(c['psi'], 3)} |")
    return "\n".join(lines) + "\n"


def render_drift_html(report: DriftReport) -> str:
    def badge(text: str) -> str:
        cls = {"error": "fail", "FAIL": "fail", "warning": "warn", "WARN": "warn", "PASS": "pass"}.get(text, "info")
        return f'<span class="b {cls}">{html.escape(text)}</span>'

    def spark(values: Sequence[float | None]) -> str:
        pts = [v for v in values if v is not None]
        if len(pts) < 2:
            return ""
        lo, hi = min(pts), max(pts)
        span = (hi - lo) or 1.0
        coords = " ".join(f"{i * 40 / (len(values) - 1):.1f},{18 - (v - lo) / span * 16:.1f}"
                          for i, v in enumerate(values) if v is not None)
        return f'<svg width="44" height="20" viewBox="-2 0 44 20"><polyline fill="none" stroke="#0f766e" stroke-width="2" points="{coords}"/></svg>'

    esc = html.escape
    parts = [f"<h1>{esc(report.title)} {badge(report.verdict)}</h1>",
             f"<p class='s'>Cuts {esc(' → '.join(report.cuts))} · thresholds: {esc(report.config_name)} · "
             f"{len(report.alerts)} alert(s) · generated {esc(report.generated_at)}</p>",
             "<h2>Alerts</h2><table><tr><th>Severity</th><th>Id</th><th>Where</th><th>Cuts</th><th>Metric</th>"
             "<th>Value</th><th>Limit</th></tr>"]
    for a in report.alerts:
        where = a.dataset + (f".{a.column}" if a.column else "") + (
            " [" + ", ".join(f"{k}={v}" for k, v in a.group.items()) + "]" if a.group else "")
        parts.append(f"<tr><td>{badge(a.severity)}</td><td><code>{esc(a.id)}</code></td><td>{esc(where)}</td>"
                     f"<td>{esc(a.from_cut)} → {esc(a.to_cut)}</td><td>{esc(a.metric)}</td>"
                     f"<td>{esc(_fmt(a.value))}</td><td>{esc(a.limit)}</td></tr>")
    if not report.alerts:
        parts.append("<tr><td colspan=7>No thresholds exceeded.</td></tr>")
    parts.append("</table>")
    for name, ds in report.datasets.items():
        parts.append(f"<h2>{esc(name)}</h2><table><tr><th>Cut</th><th>Records</th><th>Subjects</th><th>Retained</th>"
                     "<th>New</th><th>Lost</th><th>Newly discontinued</th><th>Attrition</th></tr>")
        for step, rows in zip(ds.cohort, ds.rows):
            prev = step.get("previous") or {}
            parts.append(f"<tr><td>{esc(step['cut'])}</td><td>{_fmt(rows)}</td><td>{_fmt(step.get('subjects'))}</td>"
                         f"<td>{_fmt(prev.get('retained'))}</td><td>{_fmt(prev.get('new_subjects'))}</td>"
                         f"<td>{_fmt(prev.get('lost_subjects'))}</td><td>{_fmt(prev.get('discontinued_new'))}</td>"
                         f"<td>{_fmt(prev.get('attrition_rate'), 3)}</td></tr>")
        parts.append("</table>")
        if ds.numeric:
            parts.append("<table><tr><th>Numeric column</th><th>Group</th>" + "".join(
                f"<th>Mean {esc(c)}</th>" for c in ds.cuts) + "<th>Trend</th><th>PSI (last vs prev)</th></tr>")
            for n in ds.numeric:
                means = [s["mean"] if s else None for s in n["stats"]]
                last = [c for c in n["comparisons"] if c["against"] == "previous"][-1:] or [{}]
                group = ", ".join(f"{k}={v}" for k, v in (n["group"] or {}).items())
                parts.append(f"<tr><td>{esc(n['column'])}</td><td>{esc(group)}</td>" + "".join(
                    f"<td>{_fmt(m)}</td>" for m in means) + f"<td>{spark(means)}</td>"
                    f"<td>{_fmt(last[0].get('psi'), 3)}</td></tr>")
            parts.append("</table>")
        deltas = [(col, rates) for col, rates in ds.nulls.items()
                  if any(r for r in rates if r is not None)]
        if deltas:
            parts.append("<table><tr><th>Column</th>" + "".join(f"<th>Missing {esc(c)}</th>" for c in ds.cuts)
                         + "</tr>")
            for col, rates in deltas:
                parts.append(f"<tr><td>{esc(col)}</td>" + "".join(
                    f"<td>{'-' if r is None else f'{r:.1%}'}</td>" for r in rates) + "</tr>")
            parts.append("</table>")
    body = "\n".join(parts)
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(report.title)}</title>
<style>
body{{font:14px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;margin:2rem auto;max-width:1200px;padding:0 1rem;color:#1d2b28}}
p.s{{color:#5b6b67}} table{{border-collapse:collapse;width:100%;margin:.6rem 0 1.2rem}}
td,th{{border-bottom:1px solid #dfe7e4;padding:.35rem .5rem;text-align:left;vertical-align:middle}}
code{{background:#f3f7f5;padding:0 .3rem;border-radius:4px}}
.b{{display:inline-block;padding:.05rem .5rem;border-radius:999px;font-weight:600;font-size:12px}}
.pass{{background:#d8f5e6;color:#0d6b3f}} .warn{{background:#fff1cc;color:#7a5600}} .fail{{background:#fde0e0;color:#9b1c1c}} .info{{background:#e6ecff;color:#2c3e91}}
</style></head><body>
{body}
</body></html>
"""


def export_drift_report(report: DriftReport, path: str | Path, fmt: str | None = None) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    kind = fmt or p.suffix.lower().lstrip(".")
    if kind == "json":
        p.write_text(json.dumps(report.to_dict(), indent=2, default=str) + "\n", encoding="utf-8")
    elif kind in ("md", "markdown"):
        p.write_text(render_drift_markdown(report), encoding="utf-8")
    elif kind in ("html", "htm"):
        from .report import render_html  # the full offline viewer (Cut Drift tab)

        p.write_text(render_html(report), encoding="utf-8")
    elif kind == "static-html":
        p.write_text(render_drift_html(report), encoding="utf-8")
    else:
        raise DriftError(f"Unsupported drift report format {kind!r} (json, md, html)")
    return p


def parse_drift_config_text(text: str) -> DriftConfig:
    """Parse a thresholds document from a YAML string."""
    data = parse_yaml(text)
    if not isinstance(data, dict):
        raise DriftError("expected a mapping with 'thresholds'")
    return load_drift_config(data)

