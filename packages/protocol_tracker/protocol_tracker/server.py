# SPDX-License-Identifier: MIT
"""Offline local HTTP server & REST JSON API for Zeal Protocol Tracker (v1).

Uses Python's standard library ``http.server.ThreadingHTTPServer`` bound to
``127.0.0.1`` with zero external dependencies and zero network calls.
"""
from __future__ import annotations

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import base64
import binascii
from dataclasses import asdict
import json
import mimetypes
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import auth as AUTH
from . import catalog as C
from . import qc as QC
from . import deliverables as D
from . import exporter as E
from . import protocol_import as PI
from . import protocol_diff as PD
from . import protocol_parser as PP
from . import protocol_versions as PV
from . import specs as SP
from . import studies as ST
from . import synthetic as SYN
from .db import TrackerDatabase
from .models import NotFoundError, PermissionDeniedError, TrackerError, ValidationError

from .assets import WEB_DIR  # noqa: E402 - packaged copy or source checkout

EXTRA_MIME_TYPES: dict[str, str] = {
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
}


MAX_BODY_BYTES = 10 * 1024 * 1024


def parse_json_body(raw: bytes) -> dict[str, Any]:
    """Decode a JSON object request body (shared by the stdlib server and the WSGI app)."""
    if not raw:
        return {}
    if len(raw) > MAX_BODY_BYTES:
        raise ValidationError("Request payload exceeds 10 MB limit.")
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValidationError(f"Invalid JSON request body: {exc}") from None
    if not isinstance(parsed, dict):
        raise ValidationError("JSON request body must be an object.")
    return parsed


def resolve_static(static_root: Path, req_path: str) -> Path | None:
    """Map a URL path to a file inside ``static_root`` (``/`` -> index.html); None if outside or missing."""
    rel = req_path.lstrip("/") or "index.html"
    root = static_root.resolve()
    candidate = (root / rel).resolve()
    if not candidate.is_relative_to(root) or not candidate.is_file():  # not a string-prefix check
        return None
    return candidate


def content_type_for(path: Path) -> str:
    return EXTRA_MIME_TYPES.get(path.suffix.lower()) or mimetypes.guess_type(str(path))[0] or "application/octet-stream"


def _first_qs(qs: dict[str, list[str]], key: str) -> str | None:
    vals = qs.get(key)
    return vals[0] if vals else None


def _bool_qs(qs: dict[str, list[str]], key: str) -> bool:
    val = _first_qs(qs, key)
    return str(val or "").strip().lower() in ("1", "true", "yes", "on")


def _int_qs(qs: dict[str, list[str]], key: str) -> int | None:
    val = _first_qs(qs, key)
    if val is None or val == "":
        return None
    try:
        return int(val)
    except ValueError:
        raise ValidationError(f"Query parameter '{key}' must be an integer.") from None


def _document_from_payload(payload: dict[str, Any]) -> PP.ParsedDocument:
    """Parse a Protocol/SAP sent as JSON: {"filename", "content" (text) | "content_base64", "format"?}."""
    filename = str(payload.get("filename") or "document")
    if payload.get("content_base64"):
        try:
            data = base64.b64decode(str(payload["content_base64"]), validate=True)
        except (binascii.Error, ValueError):
            raise ValidationError("content_base64 is not valid base64.") from None
    elif isinstance(payload.get("content"), str):
        data = payload["content"].encode("utf-8")
    else:
        raise ValidationError("Provide the document as 'content' (Markdown text) or 'content_base64' (e.g. .docx).")
    return PP.parse_bytes(data, filename=filename, fmt=payload.get("format"))


def _bearer(headers: dict[str, str]) -> str:
    value = headers.get("authorization", "")
    return value[7:].strip() if value.lower().startswith("bearer ") else ""


def dispatch_api(
    db: TrackerDatabase,
    method: str,
    path: str,
    query: dict[str, list[str]],
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    *,
    trusted_user: str | None = None,
) -> tuple[int, Any, dict[str, str]]:
    """Pure Python API router returning (status_code, payload, extra_headers).

    Single-user mode (no users yet): behaves exactly like v1 (``actor`` taken from the body).
    Multi-user mode: every endpoint except health, /api/auth/status|login|bootstrap requires
    ``Authorization: Bearer <token>``; the actor is always the session's user, and a body
    ``actor`` naming someone else is rejected.

    ``trusted_user`` is for embedding (see :mod:`protocol_tracker.wsgi`): a host application
    that already authenticated the request passes the username in-process. It is never read
    from HTTP headers, so it cannot be spoofed by clients.
    """
    payload = dict(body or {})
    hdrs = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    user: AUTH.User | None = None
    claimed = payload.pop("actor", None)
    try:
        multi = AUTH.multi_user_enabled(db)
        token = _bearer(hdrs)
        if method == "GET" and path == "/api/health":
            if multi and not token:
                return 200, {"ok": True, "backend": db.dialect, "multi_user": True, "auth_required": True}, {}
            if multi:
                AUTH.resolve_session(db, token)
            return 200, {"ok": True, "backend": db.dialect, "multi_user": multi, "revision": db.revision(),
                         "counts": db.table_counts()}, {}
        if path.startswith("/api/auth/"):
            return _auth_routes(db, method, path, payload, token, multi, trusted_user)
        if multi and trusted_user:
            user = AUTH.find_user(db, trusted_user)
            if user is None or not user.active:
                raise PermissionDeniedError(f"'{trusted_user}' is not an active user of this tracker.")
            if claimed and str(claimed).strip().lower() != user.username.lower():
                raise PermissionDeniedError(f"{user.username} cannot act on behalf of '{claimed}'.")
            AUTH.require(db, user.username, "read")
        elif multi:
            user = AUTH.resolve_session(db, token)
            if claimed and str(claimed).strip().lower() != user.username.lower():
                raise PermissionDeniedError(f"{user.username} cannot act on behalf of '{claimed}'.")
            AUTH.require(db, user.username, "read")
        if not multi and trusted_user:
            claimed = trusted_user  # single-user mode: attribute changes to the host's user
        return _route(db, method, path, query, payload, user=user, claimed=claimed)
    except PermissionDeniedError as exc:
        db.record_audit(actor=(user.username if user else str(claimed or "anonymous"))[:120], entity_type="auth",
                        entity_id=f"{method} {path}"[:200], action="access_denied", detail=exc.message)
        return exc.status_code, {"error": exc.message}, {}
    except TrackerError as exc:
        return exc.status_code, {"error": exc.message}, {}
    except (ValueError, TypeError, KeyError) as exc:
        return 400, {"error": str(exc)}, {}


def _auth_routes(
    db: TrackerDatabase, method: str, path: str, payload: dict[str, Any], token: str, multi: bool,
    trusted_user: str | None = None,
) -> tuple[int, Any, dict[str, str]]:
    if trusted_user:
        u = AUTH.find_user(db, trusted_user) if multi else None
        if method == "GET" and path in ("/api/auth/status", "/api/auth/me"):
            me = u.to_dict() if u is not None and u.active else None
            return 200, {"multi_user": multi, "bootstrap_available": False, "sso": True, "user": me,
                         "sso_user": trusted_user}, {}
        raise ValidationError("Sign-in is managed by the host application (single sign-on).")
    if method == "GET" and path == "/api/auth/status":
        me = None
        if multi and token:
            try:
                me = AUTH.resolve_session(db, token).to_dict()
            except TrackerError:
                me = None
        return 200, {"multi_user": multi, "bootstrap_available": not multi, "user": me}, {}
    if method == "POST" and path == "/api/auth/bootstrap":
        AUTH.bootstrap(db, username=str(payload.get("username") or ""), password=str(payload.get("password") or ""),
                       display_name=str(payload.get("display_name") or ""))
        tok, user, expires = AUTH.login(db, str(payload.get("username")), str(payload.get("password")))
        return 201, {"token": tok, "user": user.to_dict(), "expires_at": expires}, {}
    if method == "POST" and path == "/api/auth/login":
        if not multi:
            raise ValidationError("Single-user mode: no sign-in needed (bootstrap a lead to enable multi-user mode).")
        tok, user, expires = AUTH.login(db, str(payload.get("username") or ""), str(payload.get("password") or ""))
        return 200, {"token": tok, "user": user.to_dict(), "expires_at": expires}, {}
    me = AUTH.resolve_session(db, token)
    if method == "POST" and path == "/api/auth/logout":
        AUTH.logout(db, token)
        return 200, {"signed_out": True}, {}
    if method == "GET" and path == "/api/auth/me":
        return 200, {"user": me.to_dict()}, {}
    if method == "POST" and path == "/api/auth/password":
        target = str(payload.get("username") or me.username)
        cur = payload.get("current_password")
        AUTH.set_password(db, actor=me.username, username=target, new_password=str(payload.get("new_password") or ""),
                          current_password=None if cur is None else str(cur))
        return 200, {"changed": True, "username": target}, {}
    return 404, {"error": f"Unknown API endpoint: {method} {path}"}, {}


def _route(
    db: TrackerDatabase,
    method: str,
    path: str,
    query: dict[str, list[str]],
    payload: dict[str, Any],
    *,
    user: AUTH.User | None,
    claimed: Any,
) -> tuple[int, Any, dict[str, str]]:
    parts = [p for p in path.strip("/").split("/") if p]

    def who(default: str = "local-user") -> str:
        return user.username if user else str(claimed or default)


    # GET /api/snapshot
    if method == "GET" and path == "/api/snapshot":
        sid = _int_qs(query, "study_id")
        return 200, E.build_snapshot(db, study_id=sid), {}

    # ---- Studies & Milestones ----
    if len(parts) == 2 and parts == ["api", "studies"]:
        if method == "GET":
            items = ST.list_studies(
                db,
                therapeutic_area=_first_qs(query, "area"),
                status=_first_qs(query, "status"),
                query=_first_qs(query, "q"),
            )
            return 200, {"studies": [s.to_dict() for s in items], "profiles": ST.list_profiles()}, {}
        if method == "POST":
            if payload.get("profile_key"):
                study = ST.register_from_profile(
                    db,
                    str(payload["profile_key"]),
                    study_code=payload.get("study_code"),
                    protocol_version=str(payload.get("protocol_version") or "v1.0"),
                    status=str(payload.get("status") or "Active"),
                    actor=who(),
                )
            else:
                study = ST.register_study(
                    db,
                    study_code=str(payload.get("study_code") or ""),
                    title=str(payload.get("title") or ""),
                    protocol_version=str(payload.get("protocol_version") or "v1.0"),
                    sponsor=str(payload.get("sponsor") or "Acme Therapeutics"),
                    therapeutic_area=str(payload.get("therapeutic_area") or "General"),
                    indication=str(payload.get("indication") or ""),
                    phase=str(payload.get("phase") or "Phase 3"),
                    design=str(payload.get("design") or ""),
                    allocation=str(payload.get("allocation") or "1:1"),
                    investigational_drug=str(payload.get("investigational_drug") or ""),
                    summary=str(payload.get("summary") or ""),
                    target_enrollment=int(payload.get("target_enrollment") or 200),
                    primary_endpoint=str(payload.get("primary_endpoint") or ""),
                    status=str(payload.get("status") or "Active"),
                    arms=payload.get("arms"),
                    actor=who(),
                )
            return 201, {"study": study.to_dict()}, {}

    if len(parts) == 3 and parts[:2] == ["api", "studies"]:
        ref = parts[2]
        if method == "GET":
            study = ST.get_study(db, ref)
            return 200, {"study": study.to_dict()}, {}
        if method in ("PATCH", "PUT"):
            actor = who()
            study = ST.update_study(db, ref, actor=actor, **payload)
            return 200, {"study": study.to_dict()}, {}
        if method == "DELETE":
            return 200, ST.delete_study(db, ref, actor=who()), {}

    if len(parts) == 4 and parts[:2] == ["api", "studies"] and parts[3] == "milestones":
        ref = parts[2]
        if method == "GET":
            ms = ST.list_milestones(db, ref)
            return 200, {"milestones": [m.to_dict() for m in ms]}, {}
        if method == "POST":
            ms = ST.add_milestone(
                db,
                ref,
                code=str(payload.get("code") or ""),
                name=str(payload.get("name") or ""),
                target_date=str(payload.get("target_date") or ""),
                status=str(payload.get("status") or "Planned"),
                description=str(payload.get("description") or ""),
                actor=who(),
            )
            return 201, {"milestone": ms.to_dict()}, {}

    if len(parts) == 4 and parts[:2] == ["api", "studies"] and parts[3] == "populate":
        if method == "POST":
            created = D.populate_standard_deliverables(
                db,
                parts[2],
                milestone=payload.get("milestone"),
                auto_spec=bool(payload.get("auto_spec", True)),
                actor=who(),
            )
            return 201, {"added": len(created), "deliverables": [d.to_dict() for d in created]}, {}

    if len(parts) == 4 and parts[:2] == ["api", "studies"] and parts[3] == "traceability":
        if method == "GET":
            study = ST.get_study(db, parts[2])
            return 200, {"study_id": study.id, "matrix": SP.traceability_matrix(db, study.id)}, {}

    # ---- Protocol versions, diffs & impact flags ----
    if len(parts) == 4 and parts[:2] == ["api", "studies"] and parts[3] == "protocol-versions" and method == "GET":
        versions = PV.list_versions(db, parts[2], _first_qs(query, "type"))
        return 200, {"versions": [v.to_dict() for v in versions]}, {}

    if len(parts) == 5 and parts[:2] == ["api", "studies"] and parts[3] == "protocol-versions" and method == "GET":
        study = ST.get_study(db, parts[2])
        if not parts[4].isdigit():
            raise ValidationError("Version id must be numeric.")
        rec = PV.get_version(db, int(parts[4]))
        if rec.study_id != study.id:
            raise NotFoundError(f"Protocol version {parts[4]} not found for study {study.study_code}.")
        return 200, {"version": rec.to_dict(include_snapshot=True)}, {}

    if len(parts) == 4 and parts[:2] == ["api", "studies"] and parts[3] == "protocol-diff" and method == "GET":
        res = PV.diff_versions(
            db, parts[2], document_type=_first_qs(query, "type") or "protocol",
            from_ref=_first_qs(query, "from"), to_ref=_first_qs(query, "to"),
        )
        return 200, {**{k: v for k, v in res.items() if k not in ("diff", "impacts")},
                     "diff": res["diff"].to_dict(), "impacts": [i.to_dict() for i in res["impacts"]]}, {}

    if len(parts) == 4 and parts[:2] == ["api", "studies"] and parts[3] == "flags" and method == "GET":
        flags = PV.list_flags(db, study_ref=parts[2], status=_first_qs(query, "status") or "open",
                              flag_type=_first_qs(query, "type"))
        return 200, {"flags": [f.to_dict() for f in flags], "summary": PV.flag_summary(db, ST.get_study(db, parts[2]).id)}, {}

    if method == "POST" and path == "/api/flags/resolve":
        ids = payload.get("ids") or payload.get("flag_ids") or []
        if not isinstance(ids, list) or not ids:
            raise ValidationError("Provide 'ids': a non-empty list of flag IDs.")
        flags = PV.resolve_flags(db, [int(i) for i in ids], actor=who(),
                                 note=str(payload.get("note") or ""))
        return 200, {"flags": [f.to_dict() for f in flags], "revision": db.revision()}, {}

    if method == "POST" and path == "/api/protocols/diff":
        old, new = payload.get("old"), payload.get("new")
        if not isinstance(old, dict) or not isinstance(new, dict):
            raise ValidationError("Provide 'old' and 'new' documents, each {filename, content | content_base64}.")
        diff = PD.diff_documents(_document_from_payload(old), _document_from_payload(new))
        return 200, {"diff": diff.to_dict()}, {}

    # ---- Protocol / SAP documents ----
    if method == "POST" and path == "/api/protocols/parse":
        return 200, {"document": _document_from_payload(payload).to_dict()}, {}

    if method == "POST" and path == "/api/protocols/import":
        report = PI.import_document(
            db,
            _document_from_payload(payload),
            study_ref=payload.get("study_code") or payload.get("study_id"),
            dry_run=bool(payload.get("dry_run", False)),
            force=bool(payload.get("force", False)),
            actor=who(),
        )
        return 200, report, {}

    # ---- Catalog ----
    if len(parts) == 2 and parts == ["api", "catalog"]:
        if method == "GET":
            items = C.list_templates(
                db,
                query=_first_qs(query, "q"),
                topic=_first_qs(query, "topic"),
                output_type=_first_qs(query, "output_type"),
                source_catalog=_first_qs(query, "source_catalog"),
                dataset=_first_qs(query, "dataset"),
                featured_only=_bool_qs(query, "featured"),
                ard_only=_bool_qs(query, "ard"),
                limit=_int_qs(query, "limit"),
            )
            return 200, {"templates": [t.to_dict() for t in items], "facets": C.catalog_facets(db)}, {}
        if method == "POST":
            tpl = C.register_template(
                db,
                template_id=str(payload.get("id") or payload.get("template_id") or ""),
                title=str(payload.get("title") or ""),
                output_type=str(payload.get("output_type") or "Table"),
                topic=str(payload.get("topic") or "General"),
                source_catalog=str(payload.get("source_catalog") or "Custom"),
                datasets=payload.get("datasets"),
                population=str(payload.get("population") or ""),
                default_qc=str(payload.get("default_qc") or "Code review"),
                default_priority=str(payload.get("default_priority") or "Medium"),
                description=str(payload.get("description") or ""),
                key_variables=payload.get("key_variables"),
                featured=bool(payload.get("featured", False)),
                ard_ready=bool(payload.get("ard_ready", False)),
                actor=who(),
            )
            return 201, {"template": tpl.to_dict()}, {}

    if len(parts) == 3 and parts[:2] == ["api", "catalog"]:
        if method == "GET" and parts[2] == "facets":
            return 200, C.catalog_facets(db), {}
        if method == "GET":
            return 200, {"template": C.get_template(db, parts[2]).to_dict()}, {}

    # ---- Deliverables ----
    if len(parts) == 2 and parts == ["api", "deliverables"]:
        if method == "GET":
            items = D.list_deliverables(
                db,
                study_id=_int_qs(query, "study_id"),
                status=_first_qs(query, "status"),
                deliverable_type=_first_qs(query, "type"),
                topic=_first_qs(query, "topic"),
                owner=_first_qs(query, "owner"),
                priority=_first_qs(query, "priority"),
                risk=_first_qs(query, "risk"),
                milestone_id=_int_qs(query, "milestone_id"),
                query=_first_qs(query, "q"),
                sort_by=_first_qs(query, "sort_by") or "position",
                sort_dir=_first_qs(query, "sort_dir") or "asc",
            )
            return 200, {"deliverables": [d.to_dict() for d in items], "revision": db.revision()}, {}
        if method == "POST":
            study_ref = payload.get("study_id") or payload.get("study_code")
            if not study_ref:
                raise ValidationError("study_id is required to create a deliverable.")
            if payload.get("from_template") and payload.get("template_id"):
                deliv = D.create_from_template(
                    db,
                    study_ref,
                    str(payload["template_id"]),
                    code=payload.get("code"),
                    owner=str(payload.get("owner") or ""),
                    qc_owner=str(payload.get("qc_owner") or ""),
                    milestone=payload.get("milestone_id") or payload.get("milestone"),
                    due_date=payload.get("due_date"),
                    status=str(payload.get("status") or "Not started"),
                    risk=str(payload.get("risk") or "Low"),
                    notes=str(payload.get("notes") or ""),
                    auto_spec=bool(payload.get("auto_spec", True)),
                    actor=who(),
                )
            else:
                deliv = D.create_deliverable(
                    db,
                    study_ref,
                    code=str(payload.get("code") or ""),
                    title=str(payload.get("title") or ""),
                    deliverable_type=str(payload.get("deliverable_type") or "Table"),
                    template_id=str(payload.get("template_id") or ""),
                    topic=str(payload.get("topic") or "General"),
                    status=str(payload.get("status") or "Not started"),
                    owner=str(payload.get("owner") or ""),
                    qc_owner=str(payload.get("qc_owner") or ""),
                    qc_level=str(payload.get("qc_level") or "Code review"),
                    priority=str(payload.get("priority") or "Medium"),
                    risk=str(payload.get("risk") or "Low"),
                    milestone=payload.get("milestone_id") or payload.get("milestone"),
                    due_date=payload.get("due_date"),
                    notes=str(payload.get("notes") or ""),
                    auto_spec=bool(payload.get("auto_spec", False)),
                    actor=who(),
                )
            return 201, {"deliverable": deliv.to_dict(), "revision": db.revision()}, {}

    if path == "/api/deliverables/import" and method == "POST":
        study_ref = payload.get("study_id") or payload.get("study_code")
        if not study_ref:
            raise ValidationError("study_id is required for CSV import.")
        res = D.import_csv(
            db,
            study_ref,
            str(payload.get("csv") or payload.get("text") or ""),
            actor=who("import"),
            auto_spec=bool(payload.get("auto_spec", False)),
        )
        return 200, res, {}

    if path == "/api/deliverables/export.csv" and method == "GET":
        sid = _int_qs(query, "study_id")
        csv_text = D.export_csv_text(db, study_id=sid)
        return 200, csv_text, {
            "Content-Type": "text/csv; charset=utf-8",
            "Content-Disposition": 'attachment; filename="deliverables.csv"',
        }

    if len(parts) == 3 and parts[:2] == ["api", "deliverables"] and parts[2].isdigit():
        did = int(parts[2])
        if method == "GET":
            deliv = D.get_deliverable(db, did)
            spec = SP.get_spec_by_deliverable(db, did)
            report = SP.validate_spec(db, did)
            return 200, {
                "deliverable": deliv.to_dict(),
                "spec": spec.to_dict() if spec else None,
                "validation": report.to_dict(),
                "flags": [f.to_dict() for f in PV.list_flags(db, deliverable_id=did, status="open")],
            }, {}
        if method in ("PATCH", "PUT"):
            actor = who()
            force_status = bool(payload.pop("force_status", False))
            deliv = D.update_deliverable(db, did, actor=actor, force_status=force_status, **payload)
            return 200, {"deliverable": deliv.to_dict(), "revision": db.revision()}, {}
        if method == "DELETE":
            deliv = D.delete_deliverable(db, did, actor=who())
            return 200, {"deleted": True, "deliverable": deliv.to_dict(), "revision": db.revision()}, {}

    if len(parts) == 4 and parts[:2] == ["api", "deliverables"] and parts[2].isdigit():
        did = int(parts[2])
        sub = parts[3]
        if sub == "status" and method == "POST":
            deliv = D.transition_status(
                db,
                did,
                str(payload.get("status") or ""),
                actor=who(),
                note=str(payload.get("note") or ""),
                force=bool(payload.get("force", False)),
            )
            return 200, {"deliverable": deliv.to_dict(), "revision": db.revision()}, {}
        if sub == "history" and method == "GET":
            events = D.list_history(db, did, limit=_int_qs(query, "limit") or 100)
            return 200, {"history": [e.to_dict() for e in events]}, {}
        if sub == "restore" and method == "POST":
            deliv = D.restore_deliverable(db, did, actor=who())
            return 200, {"deliverable": deliv.to_dict(), "revision": db.revision()}, {}
        if sub == "spec":
            if method == "GET":
                spec = SP.get_spec_by_deliverable(db, did)
                return 200, {"spec": spec.to_dict() if spec else None, "validation": SP.validate_spec(db, did).to_dict()}, {}
            if method in ("PUT", "POST"):
                if payload.get("scaffold"):
                    spec = SP.scaffold_spec_from_catalog(
                        db,
                        did,
                        shell_reference=str(payload.get("shell_reference") or ""),
                        actor=who(),
                    )
                else:
                    actor = who()
                    spec = SP.upsert_spec(db, did, actor=actor, **payload)
                return 200, {"spec": spec.to_dict(), "validation": SP.validate_spec(db, did).to_dict()}, {}
            if method == "DELETE":
                return 200, SP.delete_spec(db, did, actor=who()), {}
        if sub == "flags" and method == "GET":
            flags = PV.list_flags(db, deliverable_id=did, status=_first_qs(query, "status") or "all")
            return 200, {"flags": [f.to_dict() for f in flags]}, {}
        if sub == "validate" and method == "GET":
            return 200, {"validation": SP.validate_spec(db, did).to_dict()}, {}

    # ---- Dashboard & Audit ----
    if method == "GET" and path == "/api/dashboard":
        sid = _int_qs(query, "study_id")
        return 200, D.compute_dashboard(db, study_id=sid), {}

    if method == "GET" and path == "/api/audit":
        events = db.list_audit(
            entity_type=_first_qs(query, "entity_type"),
            entity_id=_first_qs(query, "entity_id"),
            limit=_int_qs(query, "limit") or 200,
        )
        return 200, {"audit_log": [e.to_dict() for e in events]}, {}

    # ---- Bundled synthetic Protocol/SAP documents (for manual testing) ----
    if parts == ["api", "synthetic"] and method == "GET":
        return 200, {"documents": SYN.describe_synthetic_documents(), "import_order": list(SYN.IMPORT_ORDER)}, {}
    if len(parts) == 3 and parts[:2] == ["api", "synthetic"] and method == "GET":
        try:
            doc_path = SYN.synthetic_document(parts[2])
        except FileNotFoundError:
            return 404, {"error": f"No synthetic document named '{parts[2]}'."}, {}
        return 200, doc_path.read_bytes(), {
            "Content-Type": SYN.MEDIA_TYPES[doc_path.suffix],
            "Content-Disposition": f'attachment; filename="{doc_path.name}"',
        }

    # ---- Users ----
    if parts == ["api", "users"]:
        if method == "GET":
            return 200, {"users": [u.to_dict() for u in AUTH.list_users(db)], "roles": list(AUTH.ROLES)}, {}
        if method == "POST":
            created = AUTH.create_user(
                db, actor=who(), username=str(payload.get("username") or ""), password=str(payload.get("password") or ""),
                roles=payload.get("roles") or [], display_name=str(payload.get("display_name") or ""),
            )
            return 201, {"user": created.to_dict()}, {}
    if len(parts) == 3 and parts[:2] == ["api", "users"] and method == "PATCH":
        updated = AUTH.update_user(
            db, actor=who(), username=parts[2], roles=payload.get("roles"),
            active=payload.get("active") if "active" in payload else None,
            display_name=payload.get("display_name"),
        )
        return 200, {"user": updated.to_dict()}, {}

    # ---- QC sign-off ----
    if len(parts) == 4 and parts[:2] == ["api", "deliverables"] and parts[2].isdigit() and parts[3] == "qc" \
            and method == "GET":
        return 200, {"qc": QC.qc_status(db, int(parts[2]), username=user.username if user else None)}, {}
    if len(parts) == 5 and parts[:2] == ["api", "deliverables"] and parts[2].isdigit() and parts[3] == "qc" \
            and method == "POST":
        did, action = int(parts[2]), parts[4]
        if action == "submit":
            res = QC.submit(db, did, actor=who(), meaning=str(payload.get("meaning") or QC.PROGRAMMER_MEANING))
        elif action == "start":
            res = QC.start(db, did, actor=who())
        elif action == "check":
            res = QC.check(db, did, str(payload.get("item_key") or ""), str(payload.get("result") or ""),
                           actor=who(), comment=str(payload.get("comment") or ""))
        elif action == "findings":
            f = QC.raise_finding(db, did, actor=who(), severity=str(payload.get("severity") or ""),
                                 description=str(payload.get("description") or ""))
            return 201, {"finding": asdict(f), "qc": QC.qc_status(db, did, username=who())}, {}
        elif action == "reject":
            res = QC.reject(db, did, actor=who(), comment=str(payload.get("comment") or ""))
        elif action == "approve":
            res = QC.approve(db, did, actor=who(), meaning=str(payload.get("meaning") or QC.VALIDATOR_MEANING))
        else:
            return 404, {"error": f"Unknown QC action '{action}'."}, {}
        return 200, {"qc": res, "revision": db.revision()}, {}
    if len(parts) == 5 and parts[:3] == ["api", "qc", "findings"] and parts[3].isdigit() and method == "POST":
        fid, action = int(parts[3]), parts[4]
        if action == "resolve":
            f = QC.resolve_finding(db, fid, actor=who(), resolution=str(payload.get("resolution") or ""))
        elif action in ("close", "reopen"):
            f = QC.close_finding(db, fid, actor=who(), reopen=action == "reopen", comment=str(payload.get("comment") or ""))
        else:
            return 404, {"error": f"Unknown finding action '{action}'."}, {}
        return 200, {"finding": asdict(f), "qc": QC.qc_status(db, f.deliverable_id, username=who())}, {}

    return 404, {"error": f"Unknown API endpoint: {method} {path}"}, {}


_LOOPBACK_NAMES = {"127.0.0.1", "localhost", "::1", "[::1]"}


def _host_allowed(host_header: str, bound_host: str) -> bool:
    """DNS-rebinding guard: a loopback-bound server only answers requests addressed to a loopback name."""
    if bound_host not in _LOOPBACK_NAMES:
        return True
    host = (host_header or "").strip().lower()
    if host.startswith("["):
        name = host.split("]")[0] + "]"
    else:
        name = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    return name in _LOOPBACK_NAMES


def create_server(
    db: TrackerDatabase,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    web_dir: Path | None = None,
) -> ThreadingHTTPServer:
    """Create a configured local offline ThreadingHTTPServer instance."""
    static_root = (web_dir or WEB_DIR).resolve()

    class TrackerHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # Silence default stderr spam; tests and CLI remain clean
            return

        def _send_bytes(self, status: int, data: bytes, content_type: str, extra: dict[str, str] | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _send_json(self, status: int, obj: Any, extra: dict[str, str] | None = None) -> None:
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self._send_bytes(status, raw, "application/json; charset=utf-8", extra)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            if length > MAX_BODY_BYTES:
                raise ValidationError("Request payload exceeds 10 MB limit.")
            return parse_json_body(self.rfile.read(length))

        def _serve_static(self, req_path: str) -> None:
            candidate = resolve_static(static_root, req_path)
            if candidate is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Asset not found: {req_path}"})
                return
            self._send_bytes(200, candidate.read_bytes(), content_type_for(candidate))

        def _handle(self, method: str) -> None:
            parsed = urlparse(self.path)
            req_path = parsed.path
            qs = parse_qs(parsed.query)
            if req_path.startswith("/api/"):
                if not _host_allowed(self.headers.get("Host", ""), host):
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Host header not allowed (DNS rebinding protection)."})
                    return
                try:
                    body = self._read_json_body() if method in ("POST", "PUT", "PATCH") else {}
                except TrackerError as exc:
                    self._send_json(exc.status_code, {"error": exc.message})
                    return
                status, ans, extra = dispatch_api(db, method, req_path, qs, body, headers=dict(self.headers.items()))
                if isinstance(ans, (str, bytes)):
                    ctype = extra.pop("Content-Type", "text/plain; charset=utf-8")
                    raw = ans.encode("utf-8") if isinstance(ans, str) else ans
                    self._send_bytes(status, raw, ctype, extra)
                else:
                    self._send_json(status, ans, extra)
                return
            if method == "GET":
                self._serve_static(req_path)
                return
            self._send_json(HTTPStatus.METHOD_NOT_ALLOWED, {"error": "Method not allowed."})

        def do_GET(self) -> None:  # noqa: N802
            self._handle("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._handle("POST")

        def do_PUT(self) -> None:  # noqa: N802
            self._handle("PUT")

        def do_PATCH(self) -> None:  # noqa: N802
            self._handle("PATCH")

        def do_DELETE(self) -> None:  # noqa: N802
            self._handle("DELETE")

    return ThreadingHTTPServer((host, int(port)), TrackerHandler)
