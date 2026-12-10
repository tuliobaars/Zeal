# SPDX-License-Identifier: MIT
"""WSGI application: embed the tracker (REST API + offline UI) in another Python web app.

Typical use from a host such as the main Zeal program (any WSGI stack works: the stdlib
``wsgiref``, Werkzeug/Flask ``DispatcherMiddleware``, Django, gunicorn, waitress, ...)::

    from protocol_tracker.db import TrackerDatabase
    from protocol_tracker.wsgi import create_app

    tracker = create_app(
        TrackerDatabase("protocol_tracker.db"),
        identity=lambda environ: environ.get("zeal.user"),            # host-authenticated user
        provision=lambda name: zeal_roles_for(name),                   # optional: auto-create users
        embed=True,                                                    # host supplies header & theme
    )
    # mount under /protocols  (the UI uses relative URLs, so any prefix works)

``identity`` is called in-process with the WSGI environ and returns the host's
authenticated username (or None). It is *never* read from client-supplied headers,
so it cannot be spoofed. When it returns a user, no tracker sign-in is needed;
tracker roles still apply (``provision`` may map host roles with
:func:`protocol_tracker.auth.map_roles`).

Also usable standalone: ``gunicorn 'protocol_tracker.wsgi:application'`` with
``PROTOCOL_TRACKER_DB`` (path or postgresql:// URI) in the environment.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import threading
from typing import Any, Callable, Iterable
from urllib.parse import parse_qs

from . import auth as AUTH
from .db import TrackerDatabase
from .models import TrackerError
from .server import WEB_DIR, content_type_for, dispatch_api, parse_json_body, resolve_static

Environ = dict[str, Any]
StartResponse = Callable[..., Any]
IdentityFn = Callable[[Environ], "str | None"]
ProvisionFn = Callable[[str], "Iterable[str] | None"]

_STATUS_TEXT = {200: "OK", 201: "Created", 301: "Moved Permanently", 400: "Bad Request", 401: "Unauthorized",
                403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed", 409: "Conflict",
                413: "Payload Too Large", 500: "Internal Server Error"}


def _status(code: int) -> str:
    return f"{code} {_STATUS_TEXT.get(code, 'OK')}"


def _headers_from_environ(environ: Environ) -> dict[str, str]:
    out = {k[5:].replace("_", "-").lower(): str(v) for k, v in environ.items() if k.startswith("HTTP_")}
    if environ.get("CONTENT_TYPE"):
        out["content-type"] = environ["CONTENT_TYPE"]
    return out


def _embed_snippet() -> bytes:
    return b"<script>window.__TRACKER_EMBED__ = true;</script>"


def create_app(
    db: TrackerDatabase,
    *,
    identity: IdentityFn | None = None,
    provision: ProvisionFn | None = None,
    embed: bool = False,
    static_dir: str | Path | None = None,
) -> Callable[[Environ, StartResponse], Iterable[bytes]]:
    """Build a WSGI callable serving ``/api/*`` and the offline UI under whatever prefix it is mounted at."""
    static_root = Path(static_dir or WEB_DIR).resolve()

    def current_user(environ: Environ) -> str | None:
        if identity is None:
            return None
        name = identity(environ)
        if not name:
            return None
        name = str(name).strip()
        if provision is not None and AUTH.find_user(db, name) is None:
            roles = list(provision(name) or [])
            if roles:
                AUTH.provision_user(db, name, roles, source="sso")
        return name

    def app(environ: Environ, start_response: StartResponse) -> Iterable[bytes]:
        method = str(environ.get("REQUEST_METHOD", "GET")).upper()
        path = environ.get("PATH_INFO", "") or ""
        if path == "":  # mounted at /prefix without a trailing slash: relative URLs need one
            location = (environ.get("SCRIPT_NAME", "") or "") + "/"
            start_response(_status(301), [("Location", location), ("Content-Length", "0")])
            return [b""]
        try:
            if path.startswith("/api/"):
                return _api(environ, start_response, method, path)
            if method not in ("GET", "HEAD"):
                return _json(start_response, 405, {"error": "Method not allowed."})
            target = resolve_static(static_root, path)
            if target is None:
                return _json(start_response, 404, {"error": f"Asset not found: {path}"})
            data = target.read_bytes()
            if embed and target.name == "index.html":
                data = data.replace(b"<head>", b"<head>" + _embed_snippet(), 1)
            start_response(_status(200), [("Content-Type", content_type_for(target)),
                                          ("Content-Length", str(len(data))), ("Cache-Control", "no-store")])
            return [b"" if method == "HEAD" else data]
        except TrackerError as exc:
            return _json(start_response, exc.status_code, {"error": exc.message})

    def _api(environ: Environ, start_response: StartResponse, method: str, path: str) -> Iterable[bytes]:
        body: dict[str, Any] = {}
        if method in ("POST", "PUT", "PATCH"):
            length = int(environ.get("CONTENT_LENGTH") or 0)
            if length > 10 * 1024 * 1024:
                return _json(start_response, 413, {"error": "Request payload exceeds 10 MB limit."})
            body = parse_json_body(environ["wsgi.input"].read(length) if length > 0 else b"")
        query = parse_qs(environ.get("QUERY_STRING", ""))
        user = current_user(environ)
        if identity is not None and user is None:
            return _json(start_response, 401, {"error": "Sign in to the host application first."})
        status, payload, extra = dispatch_api(db, method, path, query, body, headers=_headers_from_environ(environ),
                                              trusted_user=user)
        if isinstance(payload, (str, bytes)):
            ctype = extra.pop("Content-Type", "text/plain; charset=utf-8")
            raw = payload.encode("utf-8") if isinstance(payload, str) else payload
        else:
            ctype = "application/json; charset=utf-8"
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = [("Content-Type", ctype), ("Content-Length", str(len(raw))), ("Cache-Control", "no-store")]
        headers += list(extra.items())
        start_response(_status(status), headers)
        return [raw]

    return app


def _json(start_response: StartResponse, code: int, obj: Any) -> list[bytes]:
    raw = json.dumps(obj).encode("utf-8")
    start_response(_status(code), [("Content-Type", "application/json; charset=utf-8"), ("Content-Length", str(len(raw)))])
    return [raw]


class _LazyApplication:
    """Module-level ``application`` for WSGI servers; opens $PROTOCOL_TRACKER_DB on first request."""

    def __init__(self) -> None:
        self._app: Callable[[Environ, StartResponse], Iterable[bytes]] | None = None
        self._lock = threading.Lock()

    def __call__(self, environ: Environ, start_response: StartResponse) -> Iterable[bytes]:
        if self._app is None:
            with self._lock:
                if self._app is None:
                    target = os.environ.get("PROTOCOL_TRACKER_DB", "tracker.db")
                    options = {"schema": os.environ["PROTOCOL_TRACKER_PG_SCHEMA"]} if os.environ.get(
                        "PROTOCOL_TRACKER_PG_SCHEMA") else {}
                    self._app = create_app(TrackerDatabase(target, **options))
        return self._app(environ, start_response)


application = _LazyApplication()
