# SPDX-License-Identifier: MIT
"""Static JSON, CSV, and self-contained offline HTML exporters for Zeal Protocol Tracker (v1).

The static HTML bundle embeds Zeal's CSS tokens & stylesheets, modular vanilla JS,
and an inline JSON payload (`window.__TRACKER_DATA__`) with zero external CDN links.
"""
from __future__ import annotations

import datetime as dt
import html
import json
from pathlib import Path
from typing import Any

from . import auth as AUTH
from . import catalog as C
from . import deliverables as D
from . import protocol_versions as PV
from . import qc as QC
from . import specs as SP
from . import studies as ST
from .db import TrackerDatabase
from .models import (
    DELIVERABLE_TYPES,
    PRIORITIES,
    QC_LEVELS,
    RISK_LEVELS,
    STATUS_OPTIONS,
    VALID_STATUS_TRANSITIONS,
    utc_now,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
from .assets import WEB_DIR  # noqa: E402 - packaged copy or source checkout

SNAPSHOT_FORMAT = "zeal-protocol-tracker/1"


def build_snapshot(
    db: TrackerDatabase,
    *,
    study_id: int | None = None,
    today: dt.date | None = None,
    include_protocol_diffs: bool = False,
) -> dict[str, Any]:
    """Build a complete JSON-serializable state snapshot for API or static offline export.

    ``include_protocol_diffs`` adds the latest stored v1-vs-v2 diff per study and document type
    (used by the static export, which cannot call the API; the live UI fetches diffs on demand).
    """
    C.ensure_catalog(db)
    studies_list = ST.list_studies(db)
    if study_id is not None:
        studies_list = [s for s in studies_list if s.id == int(study_id)]

    delivs = D.list_deliverables(db, study_id=study_id)
    specs_list = SP.list_specs(db, study_id=study_id)
    specs_by_deliv = {sp.deliverable_id: sp.to_dict() for sp in specs_list}

    validation_by_deliv = {
        d.id: SP.validate_spec(db, d.id).to_dict()
        for d in delivs
    }

    catalog_items = [t.to_dict() for t in C.list_templates(db)]
    facets = C.catalog_facets(db)
    dash = D.compute_dashboard(db, study_id=study_id, today=today)
    history = [e.to_dict() for e in db.list_audit(limit=250)]

    return {
        "format": SNAPSHOT_FORMAT,
        "exported_at": utc_now(),
        "revision": db.revision(),
        "study_filter": study_id,
        "meta": {
            "status_options": list(STATUS_OPTIONS),
            "valid_transitions": {k: list(v) for k, v in VALID_STATUS_TRANSITIONS.items()},
            "deliverable_types": list(DELIVERABLE_TYPES),
            "qc_levels": list(QC_LEVELS),
            "priorities": list(PRIORITIES),
            "risk_levels": list(RISK_LEVELS),
        },
        "studies": [s.to_dict() for s in studies_list],
        "profiles": ST.list_profiles(),
        "catalog": catalog_items,
        "catalog_facets": facets,
        "deliverables": [d.to_dict() for d in delivs],
        "specs": specs_by_deliv,
        "validations": validation_by_deliv,
        "dashboard": dash,
        "audit_log": history,
        "multi_user": AUTH.multi_user_enabled(db),
        "users": [
            {k: v for k, v in u.to_dict().items() if k in ("username", "display_name", "roles", "active")}
            for u in AUTH.list_users(db)
        ],
        "qc": {str(k): v for k, v in QC.summary_for_study(db, study_id).items()},
        "flags": [f.to_dict() for f in PV.list_flags(db, study_ref=study_id, status="open")],
        "protocol_versions": {
            str(s.id): [v.to_dict() for v in PV.list_versions(db, s.id)] for s in studies_list
        },
        "protocol_diffs": _protocol_diffs(db, studies_list) if include_protocol_diffs else {},
    }


def _protocol_diffs(db: TrackerDatabase, studies_list: list[Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for st in studies_list:
        for dtype in ("protocol", "sap"):
            if len(PV.list_versions(db, st.id, dtype)) < 2:
                continue
            res = PV.diff_versions(db, st.id, document_type=dtype)
            out.setdefault(str(st.id), {})[dtype] = {
                "from_version": res["from_version"],
                "to_version": res["to_version"],
                "diff": res["diff"].to_dict(),
                "impacts": [i.to_dict() for i in res["impacts"]],
            }
    return out


def export_json(
    db: TrackerDatabase,
    output_path: str | Path,
    *,
    study_id: int | None = None,
    today: dt.date | None = None,
    indent: int = 2,
) -> Path:
    """Write a complete JSON snapshot to disk."""
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    payload = build_snapshot(db, study_id=study_id, today=today)
    dest.write_text(json.dumps(payload, indent=indent, ensure_ascii=False) + "\n", encoding="utf-8")
    return dest


def export_csv(
    db: TrackerDatabase,
    output_path: str | Path,
    *,
    study_id: int | None = None,
) -> Path:
    """Write deliverables as UTF-8 CSV to disk."""
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    csv_text = D.export_csv_text(db, study_id=study_id)
    dest.write_text(csv_text, encoding="utf-8")
    return dest


def _read_web_asset(filename: str) -> str:
    asset = WEB_DIR / filename
    if not asset.exists():
        return ""
    return asset.read_text(encoding="utf-8")


def _safe_json_for_script(obj: Any) -> str:
    """Escape `</` sequences so JSON can be safely embedded inside `<script>` tags."""
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


def render_offline_html(
    db: TrackerDatabase,
    *,
    study_id: int | None = None,
    title: str = "Zeal Protocol & Deliverable Tracker (Offline Bundle)",
    today: dt.date | None = None,
) -> str:
    """Render a 100% self-contained single-file offline HTML application with inline data."""
    payload = build_snapshot(db, study_id=study_id, today=today, include_protocol_diffs=True)
    index_html = _read_web_asset("index.html")

    # Strip @font-face relative woff2 rules for standalone portable single-file HTML
    # so browsers cleanly use system fonts without broken relative file refs.
    tokens_css = "\n".join(
        line for line in _read_web_asset("zeal_tokens.css").splitlines()
        if not line.strip().startswith("@font-face")
    )
    combined_css = "\n\n".join(
        part
        for part in (
            tokens_css,
            _read_web_asset("zeal_base.css"),
            _read_web_asset("zeal_board.css"),
            _read_web_asset("zeal_team.css"),
        )
        if part.strip()
    )
    combined_js = "\n\n".join(
        part
        for part in (
            _read_web_asset("zeal_catalog.js"),
            _read_web_asset("zeal_dashboard.js"),
            _read_web_asset("zeal_tracker.js"),
        )
        if part.strip()
    )

    body_content = ""
    if "<body" in index_html and "</body>" in index_html:
        start = index_html.index(">", index_html.index("<body")) + 1
        end = index_html.rindex("</body>")
        raw_body = index_html[start:end]
        # Strip external <script src=...> tags from body
        lines = [
            ln for ln in raw_body.splitlines()
            if '<script src="' not in ln and "<script src='" not in ln
        ]
        body_content = "\n".join(lines)
    else:
        body_content = '<div id="pt-app" class="pt-app"></div>'

    data_json = _safe_json_for_script(payload)
    safe_title = html.escape(title)

    return (
        "<!DOCTYPE html>\n"
        '<html lang="en" data-zl-theme="light">\n'
        "<head>\n"
        '  <meta charset="utf-8">\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"  <title>{safe_title}</title>\n"
        "  <style>\n"
        f"{combined_css}\n"
        "  </style>\n"
        "</head>\n"
        "<body>\n"
        f"{body_content}\n"
        "  <script>\n"
        f"window.__TRACKER_MODE__ = 'static';\n"
        f"window.__TRACKER_DATA__ = {data_json};\n"
        "  </script>\n"
        "  <script>\n"
        f"{combined_js}\n"
        "  </script>\n"
        "</body>\n"
        "</html>\n"
    )


def export_html(
    db: TrackerDatabase,
    output_path: str | Path,
    *,
    study_id: int | None = None,
    title: str = "Zeal Protocol & Deliverable Tracker (Offline Bundle)",
    today: dt.date | None = None,
) -> Path:
    """Write a self-contained single-file offline HTML bundle to disk."""
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    rendered = render_offline_html(db, study_id=study_id, title=title, today=today)
    dest.write_text(rendered, encoding="utf-8")
    return dest
