# SPDX-License-Identifier: MIT
"""Stable Python facade for embedding the workbench in other programs (e.g. the main Zeal app).

Every function takes paths (folders, Lumen story ``.html`` files, dataset files) or already
loaded :class:`~diff_workbench.models.DatasetTable` objects and returns a :class:`Result`:
the verdict, the engine report object and the JSON payload the offline viewer renders.
Defaults match the CLI (strict numeric equality: ``abs_tol=1e-9``, ``rel_tol=0``).

>>> from diff_workbench import api
>>> res = api.compare("adam_v1/", "adam_v2/", tolerances={"ADLB.AVAL": {"rel_tol": 1e-6}})
>>> res.verdict, res.payload["summary"]["total_cell_diffs"]
>>> res.write_html("parity.html")

This module is the supported integration surface: its function signatures and the payload
keys ``verdict``, ``summary``, ``datasets``, ``drift`` follow semantic versioning of the
package (see ``API_VERSION``).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from .bundles import Bundle, input_kind, load_bundle
from .contract import validate_adam, validate_table
from .diff_engine import NullPolicy
from .drift import DriftReport, load_drift_config, profile_cuts
from .lumen import LUMEN_KEYS
from .models import ColumnTolerance, DatasetTable
from .parity import infer_default_key, run_bundle_parity, run_parity_check
from .preprocess import normalize_table
from .report import build_report_payload, render_markdown, render_payload_html
from .resources import LUMEN_RULES_DIR, resolve_rule_path
from .rules import RuleSet, evaluate_rules, load_rule_packs, merge_rules_into_contract
from .specs import schema_from_adam_spec

API_VERSION = "1.0"

PathOrTables = "str | Path | DatasetTable | Mapping[str, DatasetTable]"
ToleranceInput = Mapping[str, "ColumnTolerance | Mapping[str, float] | float"]


@dataclass
class Result:
    """Outcome of :func:`compare`, :func:`validate` or :func:`drift`."""

    kind: str  # "compare" | "validate" | "drift"
    verdict: str  # PASS | WARN | FAIL
    report: Any = field(repr=False)
    payload: dict[str, Any] = field(repr=False)

    @property
    def passed(self) -> bool:
        return self.verdict != "FAIL"

    def to_json(self, **kwargs: Any) -> str:
        return json.dumps(self.payload, default=str, **({"indent": 2} | kwargs))

    def write_json(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(self.to_json() + "\n", encoding="utf-8")
        return p

    def render_html(self) -> str:
        """Self-contained offline HTML report (the workbench viewer with this result embedded)."""
        return render_payload_html(self.payload)

    def write_html(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(self.render_html(), encoding="utf-8")
        return p

    def write_markdown(self, path: str | Path) -> Path:
        if self.report is None:
            raise ValueError("Markdown needs the engine report; results of run_study() offer JSON and HTML")
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_markdown(self.report, title=self.payload.get("title")), encoding="utf-8")
        return p


def _tolerances(raw: ToleranceInput | None) -> tuple[dict[str, ColumnTolerance], dict[str, dict[str, ColumnTolerance]]]:
    """``{"AVAL": {"rel_tol": 1e-6}, "ADTTE.AVAL": 0.01, "CHG": ColumnTolerance(...)}`` ->
    (global, per-dataset). A bare number is an absolute tolerance."""
    global_tols: dict[str, ColumnTolerance] = {}
    per_ds: dict[str, dict[str, ColumnTolerance]] = {}
    for name, spec in (raw or {}).items():
        if isinstance(spec, ColumnTolerance):
            tol = spec
        elif isinstance(spec, (int, float)) and not isinstance(spec, bool):
            tol = ColumnTolerance(abs_tol=float(spec))
        elif isinstance(spec, Mapping):
            unknown = set(spec) - {"abs_tol", "rel_tol", "abs", "rel"}
            if unknown:
                raise ValueError(f"Tolerance for {name!r}: unknown keys {sorted(unknown)}")
            tol = ColumnTolerance(abs_tol=spec.get("abs_tol", spec.get("abs")), rel_tol=spec.get("rel_tol", spec.get("rel")))
        else:
            raise ValueError(f"Tolerance for {name!r} must be a number, a mapping or a ColumnTolerance")
        ds, dot, col = str(name).partition(".")
        if dot and ds.isupper() and col:
            per_ds.setdefault(ds, {})[col] = tol
        else:
            global_tols[str(name)] = tol
    return global_tols, per_ds


def _rules(rules: Any) -> RuleSet | None:
    if rules is None or isinstance(rules, RuleSet):
        return rules
    if isinstance(rules, (str, Path)):
        rules = [rules]
    return load_rule_packs([resolve_rule_path(r) for r in rules])


def _bundle(source: Any, datasets: Sequence[str] | None = None) -> Bundle:
    if isinstance(source, Bundle):
        return source
    if isinstance(source, DatasetTable):
        return Bundle(datasets={source.name: source}, kind="file", source=source.name)
    if isinstance(source, Mapping):
        tables = {str(k).upper(): v for k, v in source.items()}
        if datasets:
            tables = {k: v for k, v in tables.items() if k in {d.upper() for d in datasets}}
        return Bundle(datasets=tables, kind="adam-folder", source="<tables>")
    return load_bundle(source, datasets=datasets)


def _key(spec: Any) -> str | tuple[str, ...]:
    if isinstance(spec, str):
        parts = [p.strip() for p in spec.replace("+", ",").split(",") if p.strip()]
        return parts[0] if len(parts) == 1 else tuple(parts)
    return tuple(spec)


def compare(
    baseline: Any,
    candidate: Any,
    *,
    dataset: str | None = None,
    keys: str | Sequence[str] | None = None,
    key_map: Mapping[str, str | Sequence[str]] | None = None,
    tolerances: ToleranceInput | None = None,
    abs_tol: float = 1e-9,
    rel_tol: float = 0.0,
    rules: Any = None,
    where: str | None = None,
    exclude_columns: Sequence[str] | None = None,
    null_policy: NullPolicy | Mapping[str, Any] | None = None,
    normalize: bool = True,
    contracts: bool = True,
    default_rules: bool = True,
    title: str | None = None,
) -> Result:
    """Compare baseline vs candidate: two folders / Lumen stories / table mappings (every common
    dataset), or one dataset (two files, or ``dataset=`` picked from folders / stories).

    ``keys`` overrides the key for all datasets, ``key_map`` per dataset; otherwise the natural
    key is inferred (e.g. ``USUBJID+PARAMCD+AVISIT`` for ADLB). ``tolerances`` maps columns (or
    ``DATASET.COLUMN``) to ``{"abs_tol": .., "rel_tol": ..}``. ``rules`` are YAML pack paths or
    built-in names (``"synthetic"``, ``"lumen"``); Lumen stories get the ``lumen`` pack unless
    ``default_rules=False``.
    """
    b = _bundle(baseline, [dataset] if dataset else None)
    c = _bundle(candidate, [dataset] if dataset else None)
    global_tols, per_ds = _tolerances(tolerances)
    ruleset = _rules(rules)
    if ruleset is None and default_rules and "lumen" in (b.kind, c.kind) and LUMEN_RULES_DIR.is_dir():
        ruleset = load_rule_packs([LUMEN_RULES_DIR])
    policy = NullPolicy(**dict(null_policy)) if isinstance(null_policy, Mapping) else null_policy
    common: dict[str, Any] = dict(abs_tol=abs_tol, rel_tol=rel_tol, normalize=normalize, validate_contracts=contracts,
                                  rules=ruleset, row_filter=where, null_policy=policy,
                                  exclude_columns=list(exclude_columns) if exclude_columns else None)
    kmap = {**b.key_map, **{k.upper(): _key(v) for k, v in (key_map or {}).items()}}
    schemas = b.schemas or c.schemas
    single = dataset is not None or (b.kind == "file" and c.kind == "file")
    if single:
        b_tab = b.only(dataset) if dataset else next(iter(b.datasets.values()))
        c_tab = c.only(dataset) if dataset else next(iter(c.datasets.values()))
        if c_tab.name != b_tab.name:
            c_tab = DatasetTable(name=b_tab.name, columns=c_tab.columns, rows=c_tab.rows, labels=c_tab.labels,
                                 codelists=c_tab.codelists, metadata=c_tab.metadata)
        key = _key(keys) if keys else kmap.get(b_tab.name.upper()) or infer_default_key(b_tab, c_tab)
        report: Any = run_parity_check(
            b_tab, c_tab, key_column=key, schema=(schemas or {}).get(b_tab.name.upper()),
            tolerances={**global_tols, **per_ds.get(b_tab.name.upper(), {})}, **common)
    else:
        report = run_bundle_parity(
            b.datasets, c.datasets, title=title or f"{b.label} vs {c.label}", key_columns=kmap,
            default_key=_key(keys) if keys else None, tolerances=global_tols, dataset_tolerances=per_ds,
            schemas=schemas, contract=b.contract or c.contract, check_defaults=b.check_defaults and c.check_defaults,
            metadata={"baseline": b.source, "candidate": c.source, "baseline_kind": b.kind, "candidate_kind": c.kind},
            **common)
    payload = build_report_payload(report, title=title)
    payload.setdefault("metadata", {})["api_version"] = API_VERSION
    return Result(kind="compare", verdict=report.verdict, report=report, payload=payload)


def validate(
    target: Any,
    *,
    dataset: str | None = None,
    rules: Any = None,
    default_rules: bool = True,
    require_all: bool = False,
    title: str | None = None,
) -> Result:
    """Validate a folder, Lumen story, dataset file or tables against their contracts (+ rules)."""
    if isinstance(target, (str, Path)) and input_kind(target) == "file":
        bundle = load_bundle(target, name=dataset)  # --dataset names a single file's dataset
    else:
        bundle = _bundle(target, [dataset] if dataset else None)
    ruleset = _rules(rules)
    if ruleset is None and default_rules and bundle.kind == "lumen" and LUMEN_RULES_DIR.is_dir():
        ruleset = load_rule_packs([LUMEN_RULES_DIR])
    if len(bundle.datasets) == 1 and bundle.kind == "file":
        table = next(iter(bundle.datasets.values()))
        schema = schema_from_adam_spec(table.name)
        report = validate_table(table, schema)
        schemas = {table.name: schema}
    else:
        report = validate_adam(bundle.datasets, contract=bundle.contract, schemas=bundle.schemas,
                               require_all=require_all, check_defaults=bundle.check_defaults)
        schemas = bundle.schemas or {n: schema_from_adam_spec(n) for n in bundle.datasets}
    if ruleset is not None:
        typed = {n: normalize_table(t, schema=schemas.get(n)) for n, t in bundle.datasets.items()}
        report = merge_rules_into_contract(report, evaluate_rules(ruleset, typed))
    payload = build_report_payload(report, title=title or f"Validation - {bundle.label}")
    payload.setdefault("metadata", {})["api_version"] = API_VERSION
    return Result(kind="validate", verdict=report.verdict, report=report, payload=payload)


def drift(
    cuts: Sequence[Any],
    *,
    labels: Sequence[str] | None = None,
    thresholds: str | Path | Mapping[str, Any] | None = None,
    datasets: Sequence[str] | None = None,
    title: str | None = None,
) -> Result:
    """Profile drift across data cuts (oldest first): folders, Lumen stories or table mappings."""
    if len(cuts) < 2:
        raise ValueError("drift needs at least two data cuts (oldest first)")
    names = list(labels) if labels else [
        (Path(str(c)).stem if isinstance(c, (str, Path)) else f"CUT{i + 1}") for i, c in enumerate(cuts)]
    if len(names) != len(cuts):
        raise ValueError("one label per cut is needed")
    loaded = []
    for label, cut in zip(names, cuts):
        b = _bundle(cut, datasets)
        loaded.append((label, {k: normalize_table(v, schema=b.schema_for(k) or schema_from_adam_spec(k))
                               for k, v in b.datasets.items()}))
    report: DriftReport = profile_cuts(loaded, load_drift_config(thresholds),
                                       datasets=[d.upper() for d in datasets] if datasets else None,
                                       title=title or "Data-cut drift profile")
    payload = build_report_payload(report)
    payload.setdefault("metadata", {})["api_version"] = API_VERSION
    return Result(kind="drift", verdict=report.verdict, report=report, payload=payload)


def load_study(path: str | Path, *, datasets: Sequence[str] | None = None) -> Bundle:
    """Load a folder, Lumen story export or dataset file as a :class:`~diff_workbench.bundles.Bundle`."""
    return load_bundle(path, datasets=datasets)


def list_studies(user_roots: Sequence[str | Path] | None = None, *, cache_dir: str | Path | None = None,
                 ) -> list[dict[str, Any]]:
    """Bundled example studies (+ user study folders) as dictionaries."""
    from .server import _study_library

    studies, _ = _study_library(user_roots, cache_dir).studies()
    return [s.to_dict() for s in studies]


def run_study(study_id: str, *, user_roots: Sequence[str | Path] | None = None,
              cache_dir: str | Path | None = None, settings: Mapping[str, Any] | None = None,
              dataset: str | None = None) -> Result:
    """Run a library study (``compare`` or ``cuts``) with the app's settings (see ``serve``);
    ``dataset`` limits a compare study to one dataset."""
    from .server import _study_library, run_compare, run_drift

    library = _study_library(user_roots, cache_dir)
    study = library.get(study_id)
    if study.kind == "cuts":
        payload = run_drift({"study": study_id}, library)
    else:
        request: dict[str, Any] = {"study": study_id, "settings": dict(settings or {})}
        if dataset:
            request["dataset"] = dataset
        payload = run_compare(request, library)
    return Result(kind="drift" if study.kind == "cuts" else "compare", verdict=payload["verdict"], report=None,
                  payload=payload)


__all__ = ["API_VERSION", "Result", "compare", "validate", "drift", "load_study", "list_studies", "run_study",
           "LUMEN_KEYS"]
