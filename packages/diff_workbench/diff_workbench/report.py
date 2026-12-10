# SPDX-License-Identifier: MIT
"""JSON, Markdown, and 100% self-contained offline HTML report generation."""
from __future__ import annotations

import datetime as dt
import html
import json
from pathlib import Path
from typing import Any, Union

from .drift import DriftReport, render_drift_markdown
from .models import (
    ContractReport,
    DatasetDiffResult,
    ParityCheckResult,
    ParityReport,
)

from .resources import WEB_DIR  # noqa: E402


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


#: Per-dataset caps on detail records in a report payload. Counts, variable summaries and
#: profiles are always complete; only the per-cell / per-record detail lists are capped so a
#: report stays small no matter how large the compared data is (see ``diff["truncated"]``).
MAX_CELL_DIFFS = 5000
MAX_ROW_DIFFS = 2000

ReportLike = Union[ParityReport, ParityCheckResult, DatasetDiffResult, ContractReport, DriftReport]


def _cap_details(payload: dict[str, Any], max_cell_diffs: int | None, max_row_diffs: int | None) -> None:
    for entry in payload.get("datasets", {}).values():
        diff = entry.get("diff") or {}
        truncated = {}
        for key, cap in (("cell_diffs", max_cell_diffs), ("row_diffs", max_row_diffs)):
            items = diff.get(key) or []
            if cap is not None and len(items) > cap:
                truncated[key] = {"shown": cap, "total": len(items)}
                diff[key] = items[:cap]
        if truncated:
            diff["truncated"] = truncated


def _drift_payload(drift: DriftReport, title: str | None) -> dict[str, Any]:
    data = drift.to_dict()
    return {
        "schema_version": "1.0",
        "report_kind": "cut_drift",
        "title": title or drift.title,
        "verdict": drift.verdict,
        "generated_at": drift.generated_at or _now_iso(),
        "summary": {
            "dataset_count": 0, "passing_datasets": 0, "failing_datasets": 0, "total_rows_baseline": 0,
            "total_rows_candidate": 0, "total_values_compared": 0, "total_cell_diffs": 0, "total_added_rows": 0,
            "total_removed_rows": 0, "total_changed_rows": 0, "drift_alerts": len(drift.alerts),
            "drift_cuts": len(drift.cuts),
        },
        "metadata": {"report_kind": "cut_drift"},
        "baseline_contract": None,
        "candidate_contract": None,
        "datasets": {},
        "drift": data,
    }


def build_report_payload(
    report: ReportLike,
    *,
    title: str | None = None,
    drift: DriftReport | None = None,
    max_cell_diffs: int | None = MAX_CELL_DIFFS,
    max_row_diffs: int | None = MAX_ROW_DIFFS,
) -> dict[str, Any]:
    """Normalize any workbench result into the canonical viewer JSON payload.

    ``drift`` attaches a data-cut drift report (shown in the viewer's Cut Drift tab); a
    :class:`~diff_workbench.drift.DriftReport` on its own gives a drift-only payload.
    Per-dataset cell / record detail lists are capped (``max_cell_diffs`` / ``max_row_diffs``,
    None = unlimited); all counts stay exact.
    """
    if isinstance(report, DriftReport):
        return _drift_payload(report, title)
    payload = _build_core(report, title=title)
    _cap_details(payload, max_cell_diffs, max_row_diffs)
    if drift is not None:
        payload["drift"] = drift.to_dict()
        payload["summary"]["drift_alerts"] = len(drift.alerts)
    return payload


def _build_core(report: ReportLike, *, title: str | None) -> dict[str, Any]:
    if isinstance(report, ParityReport):
        payload = report.to_dict()
        if title:
            payload["title"] = title
        return payload

    if isinstance(report, ParityCheckResult):
        wrapped = ParityReport(
            title=title or f"Parity Report — {report.dataset}",
            verdict=report.verdict,
            generated_at=_now_iso(),
            datasets={report.dataset: report},
            baseline_contract=report.baseline_contract,
            candidate_contract=report.candidate_contract,
        )
        return wrapped.to_dict()

    if isinstance(report, DatasetDiffResult):
        check = ParityCheckResult(
            dataset=report.dataset,
            verdict=report.verdict,
            diff=report,
        )
        wrapped = ParityReport(
            title=title or f"Dataset Diff — {report.dataset}",
            verdict=report.verdict,
            generated_at=_now_iso(),
            datasets={report.dataset: check},
        )
        return wrapped.to_dict()

    if isinstance(report, ContractReport):
        return {
            "schema_version": "1.0",
            "title": title or "Data Contract Validation Report",
            "verdict": report.verdict,
            "generated_at": _now_iso(),
            "summary": {
                "dataset_count": len(report.checked_datasets),
                "passing_datasets": sum(
                    1 for s in report.dataset_summaries.values() if s.get("verdict") == "PASS"
                ),
                "failing_datasets": sum(
                    1 for s in report.dataset_summaries.values() if s.get("verdict") != "PASS"
                ),
                "total_rows_baseline": sum(
                    int(s.get("rows", 0)) for s in report.dataset_summaries.values()
                ),
                "total_rows_candidate": 0,
                "total_values_compared": 0,
                "total_cell_diffs": 0,
                "total_added_rows": 0,
                "total_removed_rows": 0,
                "total_changed_rows": 0,
            },
            "metadata": {"report_kind": "contract_only"},
            "baseline_contract": report.to_dict(),
            "candidate_contract": None,
            "datasets": {},
        }

    raise TypeError(f"Unsupported report object: {type(report).__name__}")


def export_json(
    report: ReportLike,
    path: str | Path,
    *,
    title: str | None = None,
) -> Path:
    """Write the normalized report payload to a UTF-8 JSON file."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = build_report_payload(report, title=title)
    p.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
    return p


def render_markdown(
    report: ReportLike,
    *,
    title: str | None = None,
) -> str:
    """Render a concise Markdown report for terminal/docs review."""
    if isinstance(report, DriftReport):
        return render_drift_markdown(report)
    payload = build_report_payload(report, title=title)
    summary = payload["summary"]
    lines = [
        f"# {payload['title']}",
        "",
        f"- **Verdict:** `{payload['verdict']}`",
        f"- **Generated:** `{payload['generated_at']}`",
        f"- **Datasets:** {summary['dataset_count']} ({summary['passing_datasets']} PASS, {summary['failing_datasets']} non-PASS)",
        f"- **Values compared:** {summary['total_values_compared']:,}",
        f"- **Cell differences:** {summary['total_cell_diffs']:,}",
        f"- **Rows:** +{summary['total_added_rows']} added / -{summary['total_removed_rows']} removed / ~{summary['total_changed_rows']} changed",
        "",
    ]

    for ds_name, ds_entry in payload.get("datasets", {}).items():
        diff = ds_entry["diff"]
        rows = diff["rows"]
        vars_meta = diff["variables"]
        lines.extend([
            f"## {ds_name} (`{ds_entry['verdict']}`)",
            "",
            (
                f"Key: `{diff['key_column']}` | Baseline rows: {rows['baseline']} | "
                f"Candidate rows: {rows['candidate']} | Matched: {rows['matched']} | "
                f"Equal variables: {vars_meta['equal']}/{vars_meta['compared']}"
            ),
        ])
        tol_cols = (diff.get("tolerances") or {}).get("columns") or {}
        if tol_cols or diff.get("rel_tol"):
            overrides = "; ".join(
                f"`{col}` abs={t['abs_tol']:g} rel={t['rel_tol']:g}" for col, t in tol_cols.items()
            )
            lines.extend([
                "",
                (
                    f"Tolerances: default abs={diff['abs_tol']:g} rel={diff.get('rel_tol') or 0:g}"
                    + (f"; {overrides}" if overrides else "")
                    + f" | Values equal within tolerance: {diff.get('values_within_tolerance', 0):,}"
                ),
            ])
        lines.extend([
            "",
            "| Variable | Status | Diffs | Match Rate | Max Abs Delta |",
            "| --- | --- | ---: | ---: | ---: |",
        ])
        for vname, vinfo in diff["by_variable"].items():
            if vinfo["status"] == "equal":
                continue
            rate_pct = f"{vinfo['match_rate'] * 100:.2f}%"
            delta_s = "" if vinfo["max_abs_delta"] is None else f"{vinfo['max_abs_delta']:.6g}"
            lines.append(
                f"| `{vname}` | `{vinfo['status']}` | {vinfo['diff_count']} | {rate_pct} | {delta_s} |"
            )
        if all(v["status"] == "equal" for v in diff["by_variable"].values()):
            lines.append("| *(all variables equal)* | `equal` | 0 | 100.00% | |")
        lines.append("")

        rules = ds_entry.get("rules")
        if rules:
            counts = rules["counts"]
            lines.extend([
                f"### Rules (`{rules['verdict']}`)",
                "",
                (
                    f"{counts['pass']} pass, {counts['fail']} fail, {counts['error']} error, "
                    f"{counts['not_applicable']} not applicable - packs: {', '.join(rules['packs'])}"
                ),
                "",
            ])
            violations = [f for f in rules["findings"] if f["status"] in ("fail", "error")]
            if violations:
                lines.extend(["| Rule | Type | Side | Severity | Result |", "| --- | --- | --- | --- | --- |"])
                for f in violations:
                    msg = str(f["message"]).replace("|", "\\|")
                    lines.append(
                        f"| `{f['rule_id']}` | {f['rule_type']} | {f['side']} | `{f['effective_severity']}` | {msg} |"
                    )
                lines.append("")

    for label, key in (("Baseline Contract", "baseline_contract"), ("Candidate Contract", "candidate_contract")):
        c = payload.get(key)
        if c and c.get("issues"):
            lines.extend([
                f"## {label} (`{c['verdict']}`)",
                "",
                "| Dataset | Severity | Rule | Message |",
                "| --- | --- | --- | --- |",
            ])
            for issue in c["issues"]:
                lines.append(
                    f"| `{issue['dataset']}` | `{issue['severity']}` | `{issue['rule']}` | {issue['message']} |"
                )
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def export_markdown(
    report: ReportLike,
    path: str | Path,
    *,
    title: str | None = None,
) -> Path:
    """Write a Markdown summary report to disk."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(render_markdown(report, title=title), encoding="utf-8")
    return p


def _read_web_asset(filename: str) -> str:
    path = WEB_DIR / filename
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8")


def render_html(
    report: ReportLike,
    *,
    title: str | None = None,
) -> str:
    """Render a 100% self-contained single-file offline HTML report."""
    return render_payload_html(build_report_payload(report, title=title))


def render_payload_html(payload: dict[str, Any]) -> str:
    """The offline viewer page with an already built report ``payload`` embedded."""
    safe_title = html.escape(str(payload["title"]))
    safe_json = json.dumps(payload, default=str).replace("</", "<\\/")

    tokens_css = _read_web_asset("zeal_tokens.css")
    base_css = _read_web_asset("zeal_base.css")
    look_css = _read_web_asset("zeal_look.css")
    viewer_css = _read_web_asset("diff_viewer.css")
    viewer_js = _read_web_asset("diff_viewer.js").replace("</script>", "<\\/script>")
    mark_svg = _read_web_asset("zeal_mark.svg").strip()

    combined_css = "\n".join(part for part in (tokens_css, base_css, look_css, viewer_css) if part)

    return f"""<!DOCTYPE html>
<html lang="en" data-zl-theme="light">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{safe_title} — Zeal Diff Workbench</title>
  <style>
{combined_css}
  </style>
</head>
<body>
  <div id="app" class="dw-shell" data-embedded="true">
    <header class="dw-topbar">
      <div class="dw-brand">
        <span class="dw-mark" aria-hidden="true">{mark_svg}</span>
        <div>
          <h1 id="report-title">{safe_title}</h1>
          <p class="dw-subtitle" id="report-meta">Offline Clinical Dataset Diff &amp; Parity Report</p>
        </div>
      </div>
      <div class="dw-actions">
        <span id="overall-verdict" class="dw-badge">LOADING</span>
        <label class="zl-btn dw-file-btn" data-act="import">
          Import JSON
          <input type="file" id="json-file-input" accept=".json,application/json" hidden>
        </label>
        <button type="button" class="zl-btn" id="btn-export-json" data-act="export-json" title="Download this report as JSON">Export JSON</button>
        <button type="button" class="zl-btn" id="btn-export-csv" data-act="export">Export Diffs CSV</button>
        <button type="button" class="zl-btn" id="btn-theme" title="Toggle light or dark theme">Dark Theme</button>
      </div>
    </header>
    <main id="workbench-root" class="dw-main"></main>
    <footer class="dw-footer">
      <span>Zeal Diff Workbench (v2) &middot; 100% Offline Self-Contained Report</span>
      <span id="footer-stats"></span>
    </footer>
  </div>
  <script>
window.__DIFF_REPORT__ = {safe_json};
  </script>
  <script>
{viewer_js}
  </script>
</body>
</html>
"""


def export_html(
    report: ReportLike,
    path: str | Path,
    *,
    title: str | None = None,
) -> Path:
    """Write a self-contained offline HTML diff report to disk."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(render_html(report, title=title), encoding="utf-8")
    return p
