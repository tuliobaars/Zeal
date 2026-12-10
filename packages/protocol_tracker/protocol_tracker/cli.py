# SPDX-License-Identifier: MIT
"""Command-line interface for Zeal Protocol & Deliverable Tracker (v1).

Usage:
    python3 -m protocol_tracker quickstart          # init + seed demo + summary + HTML export + serve
    python3 -m protocol_tracker --db tracker.db seed
    python3 -m protocol_tracker --db tracker.db studies list
    python3 -m protocol_tracker --db tracker.db catalog list --topic "Adverse Events"
    python3 -m protocol_tracker --db tracker.db deliverables list --study ACME-ONC-301
    python3 -m protocol_tracker --db tracker.db specs validate --study ACME-ONC-301
    python3 -m protocol_tracker --db tracker.db dashboard
    python3 -m protocol_tracker --db tracker.db export --format html --out tracker.html
    python3 -m protocol_tracker --db tracker.db serve --port 8765
    python3 -m protocol_tracker protocol parse protocol.docx
    python3 -m protocol_tracker protocol import sap_v2.md --dry-run
    python3 -m protocol_tracker protocol diff --study ACME-ONC-402 --type sap
    python3 -m protocol_tracker flags list --study ACME-ONC-402

PostgreSQL 16 backend (requires ``pip install 'zeal-protocol-tracker[postgres]'``):
    python3 -m protocol_tracker --db postgresql://tracker@dbhost/tracker --pg-schema acme seed
    PROTOCOL_TRACKER_DB=postgresql://tracker@dbhost/tracker python3 -m protocol_tracker studies list

Prefer PGPASSWORD / ~/.pgpass (or the PROTOCOL_TRACKER_DB variable) over putting a
password in --db, where it is visible in the process list.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import errno
import getpass
import json
import os
from pathlib import Path
import sys
from typing import Any
import webbrowser

from . import auth as AUTH
from . import catalog as C
from . import deliverables as D
from . import exporter as E
from . import protocol_import as PI
from . import protocol_diff as PD
from . import protocol_parser as PP
from . import protocol_versions as PV
from . import qc as QC
from . import seed as SD
from . import server as SRV
from . import specs as SP
from . import studies as ST
from .db import TrackerDatabase
from .models import AuthenticationError, PermissionDeniedError, TrackerError
from .storage import available_backends
from . import synthetic as SYN
from .synthetic import SYNTHETIC_DIR

DEFAULT_DB_PATH = "tracker.db"
DB_ENV_VAR = "PROTOCOL_TRACKER_DB"
USER_ENV_VAR = "PROTOCOL_TRACKER_USER"
PASSWORD_ENV_VAR = "PROTOCOL_TRACKER_PASSWORD"
NEW_PASSWORD_ENV_VAR = "PROTOCOL_TRACKER_NEW_PASSWORD"


def _emit(data: Any, *, as_json: bool = False) -> None:
    if as_json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return
    if isinstance(data, str):
        print(data)
    else:
        print(json.dumps(data, indent=2, ensure_ascii=False))


def _serve(db: TrackerDatabase, host: str, port: int, *, open_browser: bool = False) -> int:
    """Run the local HTTP server until Ctrl+C (shared by `serve` and `quickstart`)."""
    try:
        httpd = SRV.create_server(db, host=host, port=port)
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE:
            print(f"Error: port {port} is already in use. Re-run with --port <n> (or --port 0 for any free port).",
                  file=sys.stderr)
            return 1
        raise
    url = f"http://{host}:{httpd.server_address[1]}"
    print(f"Zeal Protocol Tracker listening offline at {url}", flush=True)
    print("Press Ctrl+C to stop.", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


def _read_secret(env_var: str, prompt: str, *, confirm: bool = False) -> str:
    """Secrets come from an environment variable or an interactive prompt, never from argv."""
    value = os.environ.get(env_var)
    if value:
        return value
    if not sys.stdin.isatty():
        raise AuthenticationError(f"No password available: set {env_var} or run interactively.")
    first = getpass.getpass(prompt)
    if confirm and getpass.getpass("Repeat: ") != first:
        raise AuthenticationError("Passwords do not match.")
    return first


def _cli_authenticate(db: TrackerDatabase, args: argparse.Namespace) -> AUTH.User | None:
    """Multi-user mode: every database command needs --user (or $PROTOCOL_TRACKER_USER) and its password."""
    if not AUTH.multi_user_enabled(db):
        return None
    username = args.user or os.environ.get(USER_ENV_VAR, "")
    if not username:
        raise AuthenticationError(
            f"This tracker is in multi-user mode: pass --user NAME (or set {USER_ENV_VAR}) and provide the "
            f"password via {PASSWORD_ENV_VAR} or the interactive prompt."
        )
    password = _read_secret(PASSWORD_ENV_VAR, f"Password for {username}: ")
    return AUTH.authenticate(db, username, password, client="cli")


def _print_qc(st: dict[str, Any]) -> None:
    print(f"{st['code']}  status {st['status']}  QC cycle {st['cycle'] or '-'}  owner {st['owner'] or '-'}  "
          f"validator {st['qc_owner'] or '-'}")
    for sig in st["signatures"]:
        print(f"  Signature  #{sig['id']} cycle {sig['cycle']} {sig['signer_role']:<10} {sig['username']} "
              f"{sig['signed_at']} [{sig['status']}]")
    for item in st["checklist"]:
        print(f"  Check      {item['result']:<7} {item['item_key']:<20} {item['text']}")
    for f in st["findings"]:
        print(f"  Finding    #{f['id']} {f['severity']:<8} {f['status']:<8} {f['description']}")
    for b in st["gate_blockers"]:
        print(f"  Blocker    {b}")
    if st["actions"]:
        print(f"  You can    {', '.join(st['actions'])}")


def run_quickstart(db: TrackerDatabase, *, html_out: str | Path) -> dict[str, Any]:
    """Prepare a ready-to-use tracker: catalog, demo data (only if empty), summary, offline HTML export."""
    catalog_count = C.catalog_facets(db)["total"]
    seeded = None
    if not ST.list_studies(db) and not AUTH.multi_user_enabled(db):
        seeded = SD.seed_database(db)
    study_rows = []
    for st in ST.list_studies(db):
        dash = D.compute_dashboard(db, study_id=st.id)
        specs = SP.validate_study_specs(db, st.id)
        study_rows.append(
            {
                "study_code": st.study_code,
                "title": st.title,
                "deliverables": dash["total"],
                "percent_done": dash["percent"],
                "late": dash["late_count"],
                "waiting_qc": dash["waiting_qc_count"],
                "valid_specs": specs["valid_specs"],
                "average_readiness": specs["average_score"],
            }
        )
    html_path = E.export_html(db, html_out)
    return {
        "db": db.describe(),
        "backend": db.dialect,
        "schema_version": db.meta("schema_version"),
        "catalog_templates": catalog_count,
        "seeded": seeded is not None,
        "multi_user": AUTH.multi_user_enabled(db),
        "seed_result": seeded,
        "studies": study_rows,
        "html_export": str(html_path),
    }


def _print_quickstart(summary: dict[str, Any], db_arg: str) -> None:
    print(f"✓ Database      {summary['db']} ({summary['backend']}, schema v{summary['schema_version']})")
    print(f"✓ TLG catalog   {summary['catalog_templates']} offline templates")
    if summary["seeded"]:
        r = summary["seed_result"]
        print(f"✓ Demo data     seeded {r['studies_created']} studies, {r['deliverables_created']} deliverables, "
              f"{r['specs_created']} specs")
    elif summary.get("multi_user") and not summary["studies"]:
        print("✓ Multi-user mode: demo seeding skipped (import a protocol/SAP or register studies as a lead)")
    else:
        print("✓ Existing data kept (database already has studies; nothing was seeded)")
    print()
    print(f"  {'STUDY':<14} {'OUTPUTS':>7} {'DONE':>6} {'LATE':>5} {'IN QC':>6} {'SPECS OK':>9} {'READINESS':>9}")
    for s in summary["studies"]:
        specs_ok = f"{s['valid_specs']}/{s['deliverables']}"
        print(f"  {s['study_code']:<14} {s['deliverables']:>7} {s['percent_done']:>5}% {s['late']:>5} "
              f"{s['waiting_qc']:>6} {specs_ok:>9} {s['average_readiness']:>9}")
    print()
    print(f"✓ Offline HTML  {summary['html_export']}  (open in any browser, no server needed)")
    db_flag = "" if db_arg == DEFAULT_DB_PATH else f" --db {db_arg}"
    first = summary["studies"][0]["study_code"] if summary["studies"] else "<STUDY>"
    print()
    print("Explore further (in another terminal):")
    print(f"  python3 -m protocol_tracker{db_flag} catalog list --dataset ADAE --limit 10")
    print(f"  python3 -m protocol_tracker{db_flag} deliverables list --study {first}")
    print(f"  python3 -m protocol_tracker{db_flag} specs validate --study {first}")
    print(f"  python3 -m protocol_tracker{db_flag} protocol import {SYNTHETIC_DIR / 'acme_onc_402_protocol_v1.md'}")
    print(f"  (synthetic Protocol/SAP v1 & v2 documents for the versioning demo: {SYNTHETIC_DIR})")
    print()


def _print_parsed(doc: PP.ParsedDocument) -> None:
    print(f"{doc.source_name}  [{doc.source_format}, {doc.document_type}]  sha256 {doc.sha256[:12]}")
    print(f"  Study        {doc.study_code or '?'}  protocol {doc.protocol_version or '?'}"
          f"  document v{doc.document_version or '?'}  {doc.document_date or ''}")
    print(f"  Title        {doc.title[:100]}")
    details = [doc.phase, doc.therapeutic_area, doc.indication]
    print(f"  Design       {' | '.join(d for d in details if d) or '-'}")
    if doc.target_enrollment or doc.allocation:
        print(f"  Enrollment   {doc.target_enrollment or '?'}  allocation {doc.allocation or '?'}")
    for a in doc.arms:
        print(f"  Arm          {a.key:<12} {a.label}  (ratio {a.ratio:g})")
    for e in doc.endpoints:
        print(f"  Endpoint     {e.kind:<11} {e.text[:90]}")
    for m in doc.milestones:
        print(f"  Milestone    {m.code:<8} {m.target_date}  {m.name}")
    for p in doc.populations:
        print(f"  Population   {p.flag or '-':<8} {p.name}")
    if doc.datasets:
        print(f"  Datasets     {', '.join(doc.datasets)}")
    for s in doc.shells:
        print(f"  Output       {s.code:<12} {s.output_type:<8} {s.template_id or '-':<8} {s.population or '-':<10} {s.title[:60]}")
    for w in doc.warnings:
        print(f"  Warning      {w}")


def _print_import(rep: dict[str, Any]) -> None:
    mode = "DRY RUN - nothing was saved" if rep["dry_run"] else ("imported" if rep["changed"] else "no changes")
    st = rep["study"]
    print(f"{rep['document']['source_name']}: {mode}")
    print(f"  Study        {st['study_code']} ({st['action']}"
          f"{': ' + ', '.join(st['changed_fields']) if st['changed_fields'] else ''}) protocol {st['protocol_version']}")
    for label, key in (("Arms", "arms"), ("Milestones", "milestones"), ("Outputs", "deliverables"), ("Specs", "specs")):
        parts = []
        for action, items in rep[key].items():
            if items:
                names = [i["code"] if isinstance(i, dict) else i for i in items]
                parts.append(f"{action} {len(items)}" + (f" ({', '.join(names)})" if action != "unchanged" else ""))
        print(f"  {label:<12} {'; '.join(parts) or '-'}")
    if rep["not_in_document"]:
        print(f"  Not in doc   {', '.join(rep['not_in_document'])} (kept; review or delete manually)")
    ver = rep.get("version") or {}
    if ver.get("recorded"):
        prev = f" (previous #{ver['previous_version_id']})" if ver.get("previous_version_id") else " (baseline)"
        print(f"  Version      stored snapshot #{ver['version_id']}{prev}")
    elif ver.get("version_id"):
        print(f"  Version      identical to stored snapshot #{ver['version_id']}")
    if rep.get("diff"):
        summary = ", ".join(f"{sec} {sum(v.values())}" for sec, v in rep["diff"]["summary"].items())
        print(f"  Changes      {rep['diff']['label']}: {summary}")
    for im in rep.get("impact") or []:
        flags = ", ".join(im["flags"]) or "no flag (not started)"
        print(f"  Impact       {im['code']:<12} {im['status']:<13} {im['level']:<8} {flags}")
    for w in rep["warnings"]:
        print(f"  Warning      {w}")


def _print_flags(flags: list[PV.Flag]) -> None:
    if not flags:
        print("No flags.")
    for f in flags:
        state = f.status if f.status == "open" else f"resolved by {f.resolved_by}: {f.resolution}"
        print(f"#{f.id:<5} {f.deliverable_code:<14} {f.flag_type:<9} {f.impact:<8} {state}")
        for r in f.reasons:
            print(f"         - {r}")


def _resolve_study_id(db: TrackerDatabase, study_ref: str | None) -> int | None:
    if not study_ref:
        return None
    return ST.get_study(db, study_ref).id


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="protocol-tracker",
        description="Zeal Protocol & Deliverable Tracker (v1) — offline SQLite/PostgreSQL clinical TLG tracker",
    )
    parser.add_argument(
        "--db",
        default=os.environ.get(DB_ENV_VAR) or DEFAULT_DB_PATH,
        help=f"SQLite file path or PostgreSQL URI/DSN (default: ${DB_ENV_VAR} or {DEFAULT_DB_PATH})",
    )
    parser.add_argument(
        "--backend",
        default="auto",
        choices=("auto", *available_backends()),
        help="Storage backend (default: auto = postgres for postgresql:// URIs, else sqlite)",
    )
    parser.add_argument("--pg-schema", default=None, help="PostgreSQL schema to use/create (postgres backend only)")
    parser.add_argument(
        "--user",
        default=None,
        help=f"Acting user in multi-user mode (default: ${USER_ENV_VAR}); password via ${PASSWORD_ENV_VAR} or prompt",
    )
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")

    sub = parser.add_subparsers(dest="command", required=True)

    # init
    sub.add_parser("init", help="Initialize SQLite database and sync bundled TLG catalog")

    # seed
    p_seed = sub.add_parser("seed", help="Populate database with deterministic synthetic studies and deliverables")
    p_seed.add_argument("--seed", type=int, default=SD.DEFAULT_SEED, help="Deterministic RNG seed")
    p_seed.add_argument("--all-profiles", action="store_true", help="Seed all 6 therapeutic study profiles")

    # studies
    p_studies = sub.add_parser("studies", help="Manage clinical studies and milestones")
    st_sub = p_studies.add_subparsers(dest="studies_cmd", required=True)

    p_st_list = st_sub.add_parser("list", help="List registered studies")
    p_st_list.add_argument("--area", help="Filter by therapeutic area")
    p_st_list.add_argument("--status", help="Filter by study status")
    p_st_list.add_argument("-q", "--query", help="Keyword filter")

    p_st_show = st_sub.add_parser("show", help="Show study details")
    p_st_show.add_argument("study", help="Study ID or study_code")

    p_st_create = st_sub.add_parser("create", help="Register a new study or instantiate from profile")
    p_st_create.add_argument("--profile", help="Register from bundled synthetic profile key (e.g. oncology)")
    p_st_create.add_argument("--code", help="Study code (e.g. ACME-ONC-301)")
    p_st_create.add_argument("--title", help="Study title")
    p_st_create.add_argument("--area", default="General", help="Therapeutic area")
    p_st_create.add_argument("--phase", default="Phase 3", help="Clinical phase")
    p_st_create.add_argument("--protocol-version", default="v1.0", help="Protocol version")

    # catalog
    p_cat = sub.add_parser("catalog", help="Browse and filter the offline TLG/Cardinal/Pipeline catalog")
    cat_sub = p_cat.add_subparsers(dest="catalog_cmd", required=True)

    p_cat_list = cat_sub.add_parser("list", help="Filter catalog templates")
    p_cat_list.add_argument("-q", "--query", help="Keyword search")
    p_cat_list.add_argument("--topic", help="Filter by topic")
    p_cat_list.add_argument("--type", dest="output_type", help="Filter by output type (Table, Graph, Listing, Dataset, Flow)")
    p_cat_list.add_argument("--dataset", help="Filter by required CDISC dataset (e.g. ADAE)")
    p_cat_list.add_argument("--source", dest="source_catalog", help="Filter by source catalog")
    p_cat_list.add_argument("--featured", action="store_true", help="Show featured templates only")
    p_cat_list.add_argument("--ard", action="store_true", help="Show ARD-ready templates only")
    p_cat_list.add_argument("--limit", type=int, help="Maximum rows to display")

    p_cat_show = cat_sub.add_parser("show", help="Show a catalog template by ID")
    p_cat_show.add_argument("template_id", help="Template identifier (e.g. AET02)")

    cat_sub.add_parser("facets", help="Show catalog facet counts")

    # deliverables
    p_del = sub.add_parser("deliverables", help="Manage tracked study deliverables")
    del_sub = p_del.add_subparsers(dest="deliv_cmd", required=True)

    p_del_list = del_sub.add_parser("list", help="List tracked deliverables")
    p_del_list.add_argument("--study", help="Filter by study ID or code")
    p_del_list.add_argument("--status", help="Filter by status")
    p_del_list.add_argument("--owner", help="Filter by owner placeholder")
    p_del_list.add_argument("-q", "--query", help="Search deliverables")

    p_del_create = del_sub.add_parser("create", help="Create a deliverable")
    p_del_create.add_argument("--study", required=True, help="Study ID or code")
    p_del_create.add_argument("--code", required=True, help="Deliverable code (e.g. T-14.1.1)")
    p_del_create.add_argument("--title", required=True, help="Deliverable title")
    p_del_create.add_argument("--type", dest="deliverable_type", default="Table", help="Deliverable type")
    p_del_create.add_argument("--template", default="", help="Linked catalog template ID")
    p_del_create.add_argument("--owner", default="", help="Owner placeholder")
    p_del_create.add_argument("--due", dest="due_date", help="Due date (YYYY-MM-DD)")
    p_del_create.add_argument("--auto-spec", action="store_true", help="Auto-scaffold specification metadata")

    p_del_status = del_sub.add_parser("status", help="Transition deliverable status")
    p_del_status.add_argument("deliverable_id", type=int, help="Deliverable numeric ID")
    p_del_status.add_argument("new_status", help="Target workflow status")
    p_del_status.add_argument("--actor", default=None, help="Actor name (single-user mode only; default cli-user)")
    p_del_status.add_argument("--note", default="", help="Transition note")
    p_del_status.add_argument("--force", action="store_true", help="Force transition bypassing workflow rules")

    p_del_hist = del_sub.add_parser("history", help="Show audit history")
    p_del_hist.add_argument("--id", dest="deliverable_id", type=int, help="Deliverable numeric ID")
    p_del_hist.add_argument("--limit", type=int, default=50, help="Max events")

    p_del_imp = del_sub.add_parser("import", help="Import deliverables from CSV/TSV file")
    p_del_imp.add_argument("--study", required=True, help="Study ID or code")
    p_del_imp.add_argument("--file", required=True, help="Path to CSV/TSV file")

    # specs
    p_spec = sub.add_parser("specs", help="Inspect and validate deliverable specifications")
    sp_sub = p_spec.add_subparsers(dest="spec_cmd", required=True)

    p_sp_val = sp_sub.add_parser("validate", help="Validate spec metadata for a deliverable or study")
    p_sp_val.add_argument("--deliverable", type=int, help="Deliverable numeric ID")
    p_sp_val.add_argument("--study", help="Study ID or code")

    p_sp_tr = sp_sub.add_parser("traceability", help="Show deliverable-to-spec traceability matrix")
    p_sp_tr.add_argument("--study", required=True, help="Study ID or code")

    # dashboard
    p_dash = sub.add_parser("dashboard", help="Compute study/portfolio dashboard metrics")
    p_dash.add_argument("--study", help="Filter by study ID or code")

    # export
    p_exp = sub.add_parser("export", help="Export static JSON, CSV, or offline HTML bundle")
    p_exp.add_argument("--format", choices=("json", "csv", "html"), default="json", help="Export format")
    p_exp.add_argument("--out", required=True, help="Output file path")
    p_exp.add_argument("--study", help="Optional study ID or code filter")

    # serve
    p_srv = sub.add_parser("serve", help="Start the local offline HTTP server")
    p_srv.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    p_srv.add_argument("--port", type=int, default=8765, help="Port number (default: 8765)")
    p_srv.add_argument("--seed", action="store_true", help="Seed synthetic data if database is empty")
    p_srv.add_argument("--open", dest="open_browser", action="store_true", help="Open the UI in a web browser")

    # protocol / SAP documents
    p_doc = sub.add_parser("protocol", help="Parse or import Protocol/SAP documents (.md or .docx)")
    doc_sub = p_doc.add_subparsers(dest="protocol_cmd", required=True)
    p_doc_parse = doc_sub.add_parser("parse", help="Show what would be extracted (no database access)")
    p_doc_parse.add_argument("file", help="Path to a .md or .docx Protocol/SAP")
    p_doc_imp = doc_sub.add_parser("import", help="Import into studies, arms, milestones, deliverables and specs")
    p_doc_imp.add_argument("file", help="Path to a .md or .docx Protocol/SAP")
    p_doc_imp.add_argument("--study", help="Target study code/ID (default: the document's protocol number)")
    p_doc_imp.add_argument("--dry-run", action="store_true", help="Report the changes, then roll them back")
    p_doc_imp.add_argument("--force", action="store_true", help="Allow importing an older protocol/SAP version")
    p_doc_imp.add_argument("--actor", default=None, help="Actor name (single-user mode only; default cli-import)")
    p_doc_ver = doc_sub.add_parser("versions", help="List stored Protocol/SAP version snapshots for a study")
    p_doc_ver.add_argument("--study", required=True, help="Study code or ID")
    p_doc_ver.add_argument("--type", dest="doc_type", choices=("protocol", "sap"), help="Document type filter")
    p_doc_diff = doc_sub.add_parser(
        "diff",
        help="Diff two document files (OLD NEW, no database) or two stored versions of a study (--study)",
    )
    p_doc_diff.add_argument("files", nargs="*", metavar="FILE", help="OLD and NEW document files")
    p_doc_diff.add_argument("--study", help="Diff stored versions of this study instead of files")
    p_doc_diff.add_argument("--type", dest="doc_type", choices=("protocol", "sap"), default="protocol",
                            help="Stored document type (default: protocol)")
    p_doc_diff.add_argument("--from", dest="from_ref", help="From version (label like 1.0, or #id); default: previous")
    p_doc_diff.add_argument("--to", dest="to_ref", help="To version (label or #id); default: latest")

    # impact flags
    p_flags = sub.add_parser("flags", help="List or resolve stale / re-QC / schedule / removed impact flags")
    fl_sub = p_flags.add_subparsers(dest="flags_cmd", required=True)
    p_fl_list = fl_sub.add_parser("list", help="List flags")
    p_fl_list.add_argument("--study", help="Study code or ID")
    p_fl_list.add_argument("--deliverable", type=int, help="Deliverable numeric ID")
    p_fl_list.add_argument("--status", default="open", choices=("open", "resolved", "all"))
    p_fl_list.add_argument("--type", dest="flag_type", choices=PV.FLAG_TYPES)
    p_fl_res = fl_sub.add_parser("resolve", help="Resolve flags manually")
    p_fl_res.add_argument("flag_ids", type=int, nargs="+", help="Flag IDs")
    p_fl_res.add_argument("--note", default="", help="Resolution note (recorded in the audit log)")
    p_fl_res.add_argument("--actor", default=None, help="Actor name (single-user mode only; default cli-user)")

    # users & authentication
    p_users = sub.add_parser("users", help="Manage users and roles (multi-user mode)")
    us_sub = p_users.add_subparsers(dest="users_cmd", required=True)
    p_us_boot = us_sub.add_parser("bootstrap", help="Create the first lead and enable multi-user mode (one time)")
    p_us_boot.add_argument("--username", required=True, help="Lead username, e.g. lead@example.com")
    p_us_boot.add_argument("--display-name", default="", help="Display name")
    us_sub.add_parser("list", help="List users and roles")
    p_us_add = us_sub.add_parser("add", help="Create a user (lead only); password via $PROTOCOL_TRACKER_NEW_PASSWORD or prompt")
    p_us_add.add_argument("username")
    p_us_add.add_argument("--roles", required=True, help="Comma-separated: programmer,validator,lead")
    p_us_add.add_argument("--display-name", default="")
    p_us_upd = us_sub.add_parser("update", help="Change roles or activation (lead only)")
    p_us_upd.add_argument("username")
    p_us_upd.add_argument("--roles", help="Comma-separated roles")
    p_us_upd.add_argument("--deactivate", action="store_true")
    p_us_upd.add_argument("--activate", action="store_true")
    p_us_pw = us_sub.add_parser("passwd", help="Change your password, or reset another user's (lead)")
    p_us_pw.add_argument("username", nargs="?", help="User to reset (default: yourself)")
    sub.add_parser("whoami", help="Show the authenticated user")

    # QC sign-off
    p_qc = sub.add_parser("qc", help="Programmer / validator QC sign-off workflow (multi-user mode)")
    qc_sub = p_qc.add_subparsers(dest="qc_cmd", required=True)
    for name, helptext in (("status", "Show signatures, checklist, findings and gate blockers"),
                           ("submit", "Owner: sign and submit for QC (new QC cycle)"),
                           ("start", "Assigned validator: start QC (creates checklist)"),
                           ("approve", "Assigned validator: sign and approve (dual-signature gate -> Done)")):
        qp = qc_sub.add_parser(name, help=helptext)
        qp.add_argument("deliverable_id", type=int)
    p_qc_chk = qc_sub.add_parser("check", help="Validator: record a checklist result")
    p_qc_chk.add_argument("deliverable_id", type=int)
    p_qc_chk.add_argument("item_key", help="Checklist item key, or 'all'")
    p_qc_chk.add_argument("result", choices=QC.RESULTS)
    p_qc_chk.add_argument("--comment", default="")
    p_qc_find = qc_sub.add_parser("finding", help="Validator: raise a QC finding")
    p_qc_find.add_argument("deliverable_id", type=int)
    p_qc_find.add_argument("description")
    p_qc_find.add_argument("--severity", choices=QC.SEVERITIES, default="major")
    p_qc_res = qc_sub.add_parser("resolve", help="Owner: resolve a finding")
    p_qc_res.add_argument("finding_id", type=int)
    p_qc_res.add_argument("resolution")
    p_qc_ver = qc_sub.add_parser("verify", help="Validator: close (verify) a resolved finding, or --reopen it")
    p_qc_ver.add_argument("finding_id", type=int)
    p_qc_ver.add_argument("--reopen", action="store_true")
    p_qc_ver.add_argument("--comment", default="")
    p_qc_rej = qc_sub.add_parser("reject", help="Validator: reject (In QC -> QC issues)")
    p_qc_rej.add_argument("deliverable_id", type=int)
    p_qc_rej.add_argument("--comment", required=True)

    # synthetic test documents
    p_syn = sub.add_parser("synthetic", help="Bundled synthetic Protocol/SAP documents for testing")
    syn_sub = p_syn.add_subparsers(dest="synthetic_cmd", required=True)
    syn_sub.add_parser("list", help="List the bundled documents and their import order")
    p_syn_exp = syn_sub.add_parser("export", help="Copy the documents into a folder (no database needed)")
    p_syn_exp.add_argument("dest", help="Destination folder")
    p_syn_load = syn_sub.add_parser("load", help="Import the documents in order (protocol v1, SAP v1, protocol v2, SAP v2)")
    p_syn_load.add_argument("--upto", choices=("v1", "v2"), default="v2", help="Stop after v1 to import v2 yourself")
    p_syn_load.add_argument("--format", dest="doc_format", choices=("md", "docx"), default="md")

    # quickstart
    p_qs = sub.add_parser(
        "quickstart",
        help="One step: create DB, load catalog, seed demo data if empty, summarize, export HTML, serve UI",
    )
    p_qs.add_argument("--out", default="tracker.html", help="Offline HTML bundle path (default: tracker.html)")
    p_qs.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    p_qs.add_argument("--port", type=int, default=8765, help="Port number (default: 8765; 0 = any free port)")
    p_qs.add_argument("--no-serve", dest="serve", action="store_false", help="Prepare and export only; do not start the server")
    p_qs.add_argument("--open", dest="open_browser", action="store_true", help="Open the UI in a web browser")

    return parser


def _dispatch(db: TrackerDatabase, args: argparse.Namespace, actor_for: Any) -> int:
    """Run one database-backed CLI command (authentication already done by main())."""
    if args.command == "init":
        count = C.sync_bundled_catalog(db)
        _emit(
            {"initialized": True, "db": db.describe(), "backend": db.dialect, "catalog_templates": count},
            as_json=args.as_json,
        )
        return 0

    if args.command == "seed":
        res = SD.seed_database(db, seed=args.seed, include_all_profiles=args.all_profiles)
        _emit(res, as_json=args.as_json)
        return 0

    if args.command == "studies":
        if args.studies_cmd == "list":
            items = ST.list_studies(db, therapeutic_area=args.area, status=args.status, query=args.query)
            if args.as_json:
                _emit([s.to_dict() for s in items], as_json=True)
            else:
                for s in items:
                    print(f"[{s.id}] {s.study_code:<14} {s.title:<18} {s.therapeutic_area:<18} {s.phase:<8} ({s.status})")
            return 0
        if args.studies_cmd == "show":
            _emit(ST.get_study(db, args.study).to_dict(), as_json=True)
            return 0
        if args.studies_cmd == "create":
            if args.profile:
                st = ST.register_from_profile(
                    db,
                    args.profile,
                    study_code=args.code,
                    protocol_version=args.protocol_version,
                    actor=actor_for("cli-user"),
                )
            else:
                if not args.code or not args.title:
                    raise TrackerError("Provide either --profile or both --code and --title.")
                st = ST.register_study(
                    db,
                    study_code=args.code,
                    title=args.title,
                    therapeutic_area=args.area,
                    phase=args.phase,
                    protocol_version=args.protocol_version,
                    actor=actor_for("cli-user"),
                )
            _emit(st.to_dict(), as_json=True)
            return 0

    if args.command == "catalog":
        if args.catalog_cmd == "list":
            items = C.list_templates(
                db,
                query=args.query,
                topic=args.topic,
                output_type=args.output_type,
                source_catalog=args.source_catalog,
                dataset=args.dataset,
                featured_only=args.featured,
                ard_only=args.ard,
                limit=args.limit,
            )
            if args.as_json:
                _emit([t.to_dict() for t in items], as_json=True)
            else:
                for t in items:
                    ds = ",".join(t.datasets)
                    print(f"{t.id:<20} {t.output_type:<8} {t.topic:<30} [{ds}] {t.title}")
            return 0
        if args.catalog_cmd == "show":
            _emit(C.get_template(db, args.template_id).to_dict(), as_json=True)
            return 0
        if args.catalog_cmd == "facets":
            _emit(C.catalog_facets(db), as_json=True)
            return 0

    if args.command == "deliverables":
        if args.deliv_cmd == "list":
            sid = _resolve_study_id(db, args.study)
            items = D.list_deliverables(db, study_id=sid, status=args.status, owner=args.owner, query=args.query)
            if args.as_json:
                _emit([d.to_dict() for d in items], as_json=True)
            else:
                for d in items:
                    print(f"#{d.id:<4} {d.code:<22} {d.status:<14} {d.priority:<7} {d.owner or '-':<24} {d.title}")
            return 0
        if args.deliv_cmd == "create":
            d = D.create_deliverable(
                db,
                args.study,
                code=args.code,
                title=args.title,
                deliverable_type=args.deliverable_type,
                template_id=args.template,
                owner=args.owner,
                due_date=args.due_date,
                auto_spec=args.auto_spec,
                actor=actor_for("cli-user"),
            )
            _emit(d.to_dict(), as_json=True)
            return 0
        if args.deliv_cmd == "status":
            d = D.transition_status(
                db,
                args.deliverable_id,
                args.new_status,
                actor=actor_for("cli-user", args.actor),
                note=args.note,
                force=args.force,
            )
            _emit(d.to_dict(), as_json=True)
            return 0
        if args.deliv_cmd == "history":
            evs = D.list_history(db, args.deliverable_id, limit=args.limit)
            _emit([e.to_dict() for e in evs], as_json=True)
            return 0
        if args.deliv_cmd == "import":
            text = Path(args.file).read_text(encoding="utf-8")
            res = D.import_csv(db, args.study, text, actor=actor_for("cli-import"))
            _emit(res, as_json=True)
            return 0

    if args.command == "specs":
        if args.spec_cmd == "validate":
            if args.deliverable is not None:
                _emit(SP.validate_spec(db, args.deliverable).to_dict(), as_json=True)
                return 0
            if args.study:
                sid = _resolve_study_id(db, args.study)
                assert sid is not None
                _emit(SP.validate_study_specs(db, sid), as_json=True)
                return 0
            raise TrackerError("Specify --deliverable <id> or --study <code>.")
        if args.spec_cmd == "traceability":
            sid = _resolve_study_id(db, args.study)
            assert sid is not None
            _emit(SP.traceability_matrix(db, sid), as_json=True)
            return 0

    if args.command == "dashboard":
        sid = _resolve_study_id(db, args.study)
        _emit(D.compute_dashboard(db, study_id=sid), as_json=True)
        return 0

    if args.command == "export":
        sid = _resolve_study_id(db, args.study)
        if args.format == "json":
            out = E.export_json(db, args.out, study_id=sid)
        elif args.format == "csv":
            out = E.export_csv(db, args.out, study_id=sid)
        else:
            out = E.export_html(db, args.out, study_id=sid)
        _emit({"exported": str(out), "format": args.format}, as_json=args.as_json)
        return 0

    if args.command == "serve":
        C.ensure_catalog(db)
        if args.seed and not ST.list_studies(db):
            SD.seed_database(db)
        return _serve(db, args.host, args.port, open_browser=args.open_browser)

    if args.command == "protocol" and args.protocol_cmd == "import":
        report = PI.import_document(
            db,
            PP.parse_file(args.file),
            study_ref=args.study,
            dry_run=args.dry_run,
            force=args.force,
            actor=actor_for("cli-import", args.actor),
        )
        if args.as_json:
            _emit(report, as_json=True)
        else:
            _print_import(report)
        return 0

    if args.command == "protocol" and args.protocol_cmd == "versions":
        versions = PV.list_versions(db, args.study, args.doc_type)
        if args.as_json:
            _emit([v.to_dict() for v in versions], as_json=True)
        elif not versions:
            print("No stored versions.")
        else:
            for v in versions:
                print(f"#{v.id:<4} {v.document_type:<8} {v.label or '?':<6} protocol {v.protocol_version or '?':<6} "
                      f"{v.document_date or '':<10}  {v.source_name}  ({v.imported_at} by {v.imported_by})")
        return 0

    if args.command == "protocol" and args.protocol_cmd == "diff":
        if args.files:
            raise TrackerError("Use either two files or --study, not both.")
        res = PV.diff_versions(db, args.study, document_type=args.doc_type,
                               from_ref=args.from_ref, to_ref=args.to_ref)
        if args.as_json:
            _emit({**{k: v for k, v in res.items() if k not in ("diff", "impacts")},
                   "diff": res["diff"].to_dict(), "impacts": [i.to_dict() for i in res["impacts"]]},
                  as_json=True)
        else:
            print(f"{res['study_code']}: #{res['from_version']['id']} -> #{res['to_version']['id']} "
                  "(impact shown against current deliverables)")
            print(PD.render_diff(res["diff"], res["impacts"]))
        return 0

    if args.command == "flags":
        if args.flags_cmd == "list":
            flags = PV.list_flags(db, study_ref=args.study, deliverable_id=args.deliverable,
                                  status=args.status, flag_type=args.flag_type)
        else:
            flags = PV.resolve_flags(db, args.flag_ids, actor=actor_for("cli-user", args.actor), note=args.note)
        if args.as_json:
            _emit([f.to_dict() for f in flags], as_json=True)
        else:
            _print_flags(flags)
        return 0

    if args.command == "users":
        if args.users_cmd == "bootstrap":
            pw = _read_secret(NEW_PASSWORD_ENV_VAR, f"New password for {args.username}: ", confirm=True)
            user = AUTH.bootstrap(db, username=args.username, password=pw, display_name=args.display_name)
            _emit({"multi_user": True, "lead": user.to_dict()}, as_json=True)
            return 0
        if args.users_cmd == "list":
            users = AUTH.list_users(db)
            if args.as_json:
                _emit([u.to_dict() for u in users], as_json=True)
            else:
                for u in users:
                    print(f"{u.username:<32} {','.join(u.roles):<28} {'active' if u.active else 'INACTIVE'}")
            return 0
        if args.users_cmd == "add":
            pw = _read_secret(NEW_PASSWORD_ENV_VAR, f"Password for new user {args.username}: ", confirm=True)
            user = AUTH.create_user(db, actor=actor_for("cli-user"), username=args.username, password=pw,
                                    roles=args.roles.split(","), display_name=args.display_name)
            _emit(user.to_dict(), as_json=True)
            return 0
        if args.users_cmd == "update":
            if args.activate and args.deactivate:
                raise TrackerError("Use either --activate or --deactivate.")
            active = True if args.activate else (False if args.deactivate else None)
            user = AUTH.update_user(db, actor=actor_for("cli-user"), username=args.username,
                                    roles=args.roles.split(",") if args.roles else None, active=active)
            _emit(user.to_dict(), as_json=True)
            return 0
        if args.users_cmd == "passwd":
            me = actor_for("cli-user")
            target = args.username or me
            current = os.environ.get(PASSWORD_ENV_VAR) if target.lower() == me.lower() else None
            pw = _read_secret(NEW_PASSWORD_ENV_VAR, f"New password for {target}: ", confirm=True)
            AUTH.set_password(db, actor=me, username=target, new_password=pw, current_password=current)
            _emit({"changed": True, "username": target}, as_json=True)
            return 0

    if args.command == "whoami":
        if not AUTH.multi_user_enabled(db):
            _emit({"multi_user": False, "user": None}, as_json=True)
        else:
            _emit({"multi_user": True, "user": AUTH.get_user(db, actor_for("cli-user")).to_dict()}, as_json=True)
        return 0

    if args.command == "qc":
        me = actor_for("cli-user")
        if args.qc_cmd == "status":
            st = QC.qc_status(db, args.deliverable_id, username=me)
        elif args.qc_cmd == "submit":
            st = QC.submit(db, args.deliverable_id, actor=me)
        elif args.qc_cmd == "start":
            st = QC.start(db, args.deliverable_id, actor=me)
        elif args.qc_cmd == "approve":
            st = QC.approve(db, args.deliverable_id, actor=me)
        elif args.qc_cmd == "reject":
            st = QC.reject(db, args.deliverable_id, actor=me, comment=args.comment)
        elif args.qc_cmd == "check":
            keys = ([i["item_key"] for i in QC.qc_status(db, args.deliverable_id, username=me)["checklist"]]
                    if args.item_key == "all" else [args.item_key])
            st = {}
            for key in keys:
                st = QC.check(db, args.deliverable_id, key, args.result, actor=me, comment=args.comment)
            if not keys:
                raise TrackerError("No checklist items: start QC first.")
        else:
            if args.qc_cmd == "finding":
                f = QC.raise_finding(db, args.deliverable_id, actor=me, severity=args.severity,
                                     description=args.description)
            elif args.qc_cmd == "resolve":
                f = QC.resolve_finding(db, args.finding_id, actor=me, resolution=args.resolution)
            else:
                f = QC.close_finding(db, args.finding_id, actor=me, reopen=args.reopen, comment=args.comment)
            _emit(asdict(f), as_json=True)
            return 0
        if args.as_json:
            _emit(st, as_json=True)
        else:
            _print_qc(st)
        return 0

    if args.command == "synthetic" and args.synthetic_cmd == "load":
        results = []
        for path in SYN.documents_for(args.upto, args.doc_format):
            rep = PI.import_document(db, PP.parse_file(path), actor=actor_for("cli-import"))
            results.append({"document": path.name, "changed": rep["changed"], "flags": len(rep["flags"]),
                            "outputs_created": len(rep["deliverables"]["created"])})
        _emit({"study": SYN.STUDY_CODE, "loaded": results}, as_json=True)
        return 0

    if args.command == "quickstart":
        summary = run_quickstart(db, html_out=args.out)
        if args.as_json:
            _emit(summary, as_json=True)
        else:
            _print_quickstart(summary, args.db)
        if not args.serve:
            return 0
        return _serve(db, args.host, args.port, open_browser=args.open_browser)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "protocol" and args.protocol_cmd == "parse":
            parsed = PP.parse_file(args.file)  # pure parsing: never creates or opens a database
            if args.as_json:
                _emit(parsed.to_dict(), as_json=True)
            else:
                _print_parsed(parsed)
            return 0
        if args.command == "synthetic" and args.synthetic_cmd in ("list", "export"):
            if args.synthetic_cmd == "list":
                docs = SYN.describe_synthetic_documents()
                if args.as_json:
                    _emit(docs, as_json=True)
                else:
                    print(f"Synthetic documents in {SYNTHETIC_DIR}:")
                    for d in docs:
                        print(f"  {d['order']}. {d['name']:<34} {d['document_type']:<9} {d['version']}  "
                              f"{d['format']:<8} {d['size']:>6} bytes")
                return 0
            copied = SYN.export_synthetic_documents(args.dest)
            _emit({"exported": [str(p) for p in copied]}, as_json=True)
            return 0
        if args.command == "protocol" and args.protocol_cmd == "diff" and not args.study:
            if len(args.files) != 2:
                raise TrackerError("Give two files (OLD NEW), or --study CODE to diff stored versions.")
            diff = PD.diff_documents(PP.parse_file(args.files[0]), PP.parse_file(args.files[1]))
            _emit(diff.to_dict(), as_json=True) if args.as_json else print(PD.render_diff(diff))
            return 0

        backend_options = {"schema": args.pg_schema} if args.pg_schema else {}
        with TrackerDatabase(args.db, backend=args.backend, **backend_options) as db:
            session = _cli_authenticate(db, args)

            def actor_for(default: str, explicit: str | None = None) -> str:
                if session is None:
                    return explicit or default
                if explicit and explicit.lower() != session.username.lower():
                    raise PermissionDeniedError(f"{session.username} cannot act on behalf of '{explicit}'.")
                return session.username

            try:
                return _dispatch(db, args, actor_for)
            except PermissionDeniedError as exc:
                db.record_audit(actor=session.username if session else "cli", entity_type="auth",
                                entity_id=f"cli {args.command}", action="access_denied", detail=exc.message)
                raise

    except TrackerError as exc:
        print(f"Error: {exc.message}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"I/O Error: {exc}", file=sys.stderr)
        return 1
    return 0
