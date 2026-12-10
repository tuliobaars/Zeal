# SPDX-License-Identifier: MIT
"""Orchestration helpers: synthetic study bundles with their QC configuration, and the
offline web app samples (homepage report + lazily loaded per-domain samples)."""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .domains import (
    DOMAINS,
    DOMAIN_TOLERANCES,
    HOME_DOMAINS,
    RULES_DIR,
    domain_key_map,
    generate_study_scenario,
    get_domain,
    rule_pack_paths,
)
from .models import DatasetTable, ParityReport
from .parity import run_bundle_parity, run_parity_check
from .report import build_report_payload
from .rules import RuleSet, load_rule_packs

from .resources import DRIFT_THRESHOLDS, PROJECT_ROOT, WEB_DIR  # noqa: E402


def study_rules(domains: Sequence[str]) -> RuleSet | None:
    """Rule packs for ADSL/ADAE + ``domains`` (+ drift), or None without fixtures/rules."""
    paths = [p for p in rule_pack_paths(list(HOME_DOMAINS) + list(domains)) if p.is_file()]
    return load_rule_packs(paths) if paths and RULES_DIR.is_dir() else None


def study_key_map(domains: Sequence[str]) -> dict[str, Any]:
    return {"ADSL": "USUBJID", "ADAE": "RECORD_ID", **domain_key_map([d for d in domains if d not in HOME_DOMAINS])}


def run_study_parity(
    baseline: dict[str, DatasetTable],
    candidate: dict[str, DatasetTable],
    *,
    title: str,
    metadata: dict[str, Any] | None = None,
    rules: RuleSet | None = None,
) -> ParityReport:
    """Bundle parity with each domain's natural key and tolerance profile."""
    names = [n for n in baseline if n in DOMAINS]
    return run_bundle_parity(
        baseline,
        candidate,
        title=title,
        key_columns=study_key_map(names),
        dataset_tolerances={n: DOMAIN_TOLERANCES[n] for n in names if n in DOMAIN_TOLERANCES},
        rules=rules,
        metadata=metadata,
    )


def _js_payload(var: str, key: str | None, payload: Any) -> str:
    safe = json.dumps(payload, default=str).replace("</", "<\\/")
    if key is None:
        return f"// Auto-generated for offline file:// viewing\nwindow.{var} = {safe};\n"
    return (
        "// Auto-generated synthetic domain sample for offline file:// viewing\n"
        f"window.{var} = window.{var} || {{}};\nwindow.{var}[{json.dumps(key)}] = {safe};\n"
    )


def write_web_samples(
    web_dir: str | Path = WEB_DIR,
    *,
    n_subjects: int = 24,
    seed: int = 20260501,
    home_domains: Sequence[str] = HOME_DOMAINS,
) -> dict[str, Any]:
    """Write the app's homepage sample and lazily-loadable samples for every catalog domain.

    * ``sample_report.json`` / ``sample_report.js`` - the homepage report (``home_domains``,
      by default the two v1 datasets ADSL and ADAE);
    * ``samples/catalog.js`` - the list of all domains the app can add on demand;
    * ``samples/<name>.js`` - one parity result per domain (key, tolerances, rules applied).
    """
    web = Path(web_dir)
    samples_dir = web / "samples"
    samples_dir.mkdir(parents=True, exist_ok=True)
    prepared = [n for n in DOMAINS if n not in ("ADSL", "ADAE")]
    base, cand, _ = generate_study_scenario(prepared, n_subjects=n_subjects, seed=seed)
    rules = study_rules(prepared)

    home = [d.upper() for d in home_domains]
    home_report = run_study_parity(
        {d: base[d] for d in home},
        {d: cand[d] for d in home},
        title="Synthetic Study Parity Walkthrough (STUDY-001)",
        rules=rules,
        metadata={"mode": "synthetic_demo", "subjects": n_subjects, "seed": seed, "home_domains": home},
    )
    from .drift import load_drift_config, profile_cuts
    from .fixtures import generate_synthetic_cuts

    thresholds = DRIFT_THRESHOLDS
    drift = profile_cuts(generate_synthetic_cuts(seed=seed),
                         load_drift_config(thresholds if thresholds.is_file() else None),
                         title="STUDY-001 data cuts IA1 -> IA2 -> FINAL")
    payload = build_report_payload(home_report, drift=drift)
    (web / "sample_report.json").write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
    (web / "sample_report.js").write_text(_js_payload("__SAMPLE_DIFF_REPORT__", None, payload), encoding="utf-8")

    catalog = []
    for name, defn in DOMAINS.items():
        result = run_parity_check(
            base[name],
            cand[name],
            key_column=defn.key_columns[0] if len(defn.key_columns) == 1 else defn.key_columns,
            tolerances=DOMAIN_TOLERANCES.get(name, {}),
            rules=rules,
        )
        rel = f"samples/{name.lower()}.js"
        (web / rel).write_text(_js_payload("__ZDW_DOMAIN_SAMPLES__", name, result.to_dict()), encoding="utf-8")
        catalog.append({
            "name": name,
            "label": defn.label,
            "structure": defn.structure,
            "source": defn.source,
            "key_columns": list(defn.key_columns),
            "description": defn.description,
            "file": rel,
            "verdict": result.verdict,
            "rows": result.diff.baseline_rows,
            "home": name in home,
        })
    (samples_dir / "catalog.js").write_text(_js_payload("__ZDW_DOMAIN_CATALOG__", None, catalog), encoding="utf-8")
    return {"home": home, "catalog": [c["name"] for c in catalog]}


def domain_tolerance_flags(domains: Sequence[str], *, qualified: bool) -> list[str]:
    """``--col-tol`` arguments reproducing the domains' tolerance profiles."""
    flags: list[str] = []
    for name in domains:
        for col, tol in DOMAIN_TOLERANCES.get(name, {}).items():
            parts = []
            if tol.abs_tol is not None:
                parts.append(f"abs={tol.abs_tol:g}")
            if tol.rel_tol is not None:
                parts.append(f"rel={tol.rel_tol:g}")
            target = f"{name}.{col}" if qualified else col
            flags += ["--col-tol", f"{target}:{','.join(parts)}"]
    return flags


def key_map_argument(domains: Sequence[str]) -> str:
    return ",".join(f"{n}={'+'.join(get_domain(n).key_columns)}" for n in domains)


# ---------------------------------------------------------------------------
# Quickstart expectations: what every step must find on the synthetic study
# ---------------------------------------------------------------------------

#: Candidate-side rule violations injected by the v1 ADSL/ADAE scenario.
_V1_RULE_FAILURES = {"ADSL": {"ADSL-AGEGR1", "ADSL-BMIBL"}, "ADAE": set()}


def _v1_expected(base: DatasetTable, cand: DatasetTable, key: str) -> dict[str, Any]:
    """Independent oracle for the v1 ADSL/ADAE scenario (numbers equal within 1e-9)."""
    from .diff_engine import _index_by_key

    def same(a: Any, b: Any) -> bool:
        if a is None or b is None:
            return a is None and b is None
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
            return abs(float(a) - float(b)) <= 1e-9
        return a == b

    b_idx, _, _ = _index_by_key(base, (key,))
    c_idx, _, _ = _index_by_key(cand, (key,))
    return {
        "cells": {(k, col) for k in set(b_idx) & set(c_idx) for col in base.columns
                  if col in cand.columns and not same(b_idx[k].get(col), c_idx[k].get(col))},
        "added": sorted(set(c_idx) - set(b_idx)),
        "removed": sorted(set(b_idx) - set(c_idx)),
    }


def quickstart_expectations(domains: Sequence[str], *, n_subjects: int, seed: int) -> dict[str, dict[str, Any]]:
    """Expected diff and rule outcome per dataset of the synthetic quickstart study."""
    base, cand, scenarios = generate_study_scenario(list(domains), n_subjects=n_subjects, seed=seed)
    expected: dict[str, dict[str, Any]] = {}
    for name, key in (("ADSL", "USUBJID"), ("ADAE", "RECORD_ID")):
        expected[name] = {**_v1_expected(base[name], cand[name], key), "rules": set(_V1_RULE_FAILURES[name])}
    for name, scn in scenarios.items():
        expected[name] = {
            "cells": set(scn.expected_cells),
            "added": list(scn.expected_added),
            "removed": list(scn.expected_removed),
            "rules": set(scn.expected_rule_failures),
        }
    return expected


def _fmt_set(items: Any, limit: int = 4) -> str:
    items = sorted(items, key=str)
    text = ", ".join(str(i) for i in items[:limit])
    return text + (f" (+{len(items) - limit} more)" if len(items) > limit else "")


def check_validation_report(payload: Mapping[str, Any], expected: Mapping[str, Mapping[str, Any]],
                            datasets: Sequence[str]) -> tuple[bool, str]:
    """A validate report must flag exactly the injected rule violations of ``datasets``."""
    issues = (payload.get("baseline_contract") or {}).get("issues", [])
    got = {(i["dataset"], i["rule"][5:]) for i in issues if str(i.get("rule", "")).startswith("rule:")}
    want = {(ds, r) for ds in datasets for r in expected[ds]["rules"]}
    if got == want:
        return True, f"flagged exactly the {len(want)} injected rule violation(s)"
    return False, f"rule violations missing: {_fmt_set(want - got) or '-'}; unexpected: {_fmt_set(got - want) or '-'}"


def check_parity_report(payload: Mapping[str, Any], expected: Mapping[str, Mapping[str, Any]]) -> tuple[bool, str]:
    """A diff/parity report must find exactly the injected differences and candidate rule violations."""
    problems: list[str] = []
    cells = added = removed = rules = 0
    for name, entry in payload.get("datasets", {}).items():
        want = expected.get(name)
        if want is None:
            problems.append(f"{name}: no expectation")
            continue
        diff = entry["diff"]
        got_cells = {(c["key"], c["column"]) for c in diff["cell_diffs"]}
        findings = (entry.get("rules") or {}).get("findings", [])
        violated = [f for f in findings if f["status"] in ("fail", "error")]
        got_rules = {f["rule_id"] for f in violated if f["side"] in ("candidate", "dataset")}
        baseline_bad = {f["rule_id"] for f in violated if f["side"] == "baseline"}
        checks = (
            ("cell diffs", got_cells, want["cells"]),
            ("added keys", set(diff["rows"]["added_keys"]), set(want["added"])),
            ("removed keys", set(diff["rows"]["removed_keys"]), set(want["removed"])),
            ("rule violations", got_rules, want["rules"] if entry.get("rules") else set()),
        )
        for label, got, exp in checks:
            if got != exp:
                problems.append(f"{name} {label}: missing {_fmt_set(exp - got) or '-'}, "
                                f"unexpected {_fmt_set(got - exp) or '-'}")
        if baseline_bad:
            problems.append(f"{name}: baseline violates {_fmt_set(baseline_bad)}")
        cells += len(got_cells)
        added += len(diff["rows"]["added_keys"])
        removed += len(diff["rows"]["removed_keys"])
        rules += len(got_rules)
    if problems:
        return False, "; ".join(problems[:4]) + (f" (+{len(problems) - 4} more)" if len(problems) > 4 else "")
    n = len(payload.get("datasets", {}))
    return True, (f"found exactly the injected differences in {n} dataset(s): {cells} cell(s), "
                  f"+{added}/-{removed} record(s), {rules} rule violation(s)")


# ---------------------------------------------------------------------------
# Local web server (stdlib http.server) for the app and generated reports
# ---------------------------------------------------------------------------

def make_server(directory: str | Path, host: str = "127.0.0.1", port: int = 8765, *, quiet: bool = True,
                studies: list[str | Path] | None = None, api: bool = True):
    """The app server: static files from ``directory`` plus the local JSON API (see :mod:`.server`)."""
    from .server import make_workbench_server

    return make_workbench_server(directory, host, port, studies=studies, quiet=quiet, api=api)
