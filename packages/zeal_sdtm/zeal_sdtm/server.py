# SPDX-License-Identifier: MIT
"""Pure-Python local HTTP server, WSGI app and 100% offline static HTML bundle exporter.

Uses only Python's standard library and binds ``127.0.0.1`` by default. Every request goes
through ``dispatch`` (method, path, body -> status, headers, bytes), so the same API runs in
the local ``http.server`` (``create_server``), in any WSGI host (``wsgi_app``, e.g. mounted
inside the main Zeal program) and, precomputed, in the offline bundle (``build_offline_html``).

Endpoints:

    GET  /                       the canvas (index.html); its assets under /web/ and /static/
    GET  /api/config             registry, templates, datasets, views, data problems
    GET  /api/sdtm/preview       mapped SDTM previews (?domains=EX,LB or all; default DM, AE)
    GET  /api/conformance        the SDTM conformance report of DM, AE, EX and LB
    GET  /api/tlg                the tables of the end-to-end pipeline (ZEAL_RAW_TLG)
    GET  /api/manifest           the integration manifest (zeal_sdtm.integration)
    POST /api/run                run a block graph: the zeal-status/1 report with previews
    POST /api/export             one dataset of a graph as CSV or JSON
"""
from __future__ import annotations

import hashlib
import html
import json
import mimetypes
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import parse_qs, urlparse

from . import __version__, blocks, fixtures, graph, runner, sdtm
from .table import Table

MAX_BODY = 4 << 20
#: The template of the study views (conformance and tables).
STUDY_TEMPLATE = "ZEAL_RAW_TLG"
#: Views of the canvas header: id, button label, API path.
VIEWS = [
    {"id": "sdtm", "label": "SDTM Preview", "path": "/api/sdtm/preview"},
    {"id": "conformance", "label": "Conformance", "path": "/api/conformance"},
    {"id": "tlg", "label": "Tables", "path": "/api/tlg"},
]
MAX_FINDINGS_SHOWN = 500


class LRU(OrderedDict):
    """Thread-safe LRU cache for evaluated block values."""

    def __init__(self, size: int = 256) -> None:
        super().__init__()
        self.size = size
        self.lock = threading.Lock()

    def get(self, k: Any, default: Any = None) -> Any:
        with self.lock:
            if not OrderedDict.__contains__(self, k):
                return default
            self.move_to_end(k)
            return OrderedDict.__getitem__(self, k)

    def __setitem__(self, k: Any, v: Any) -> None:
        with self.lock:
            OrderedDict.__setitem__(self, k, v)
            self.move_to_end(k)
            while len(self) > self.size:
                self.popitem(last=False)


class RuntimeState:
    """In-memory clinical dataset state and block cache for the local host."""

    def __init__(
        self,
        *,
        raw_edc_dir: str | Path | None = None,
        sdtm_dir: str | Path | None = None,
    ) -> None:
        self.cache = LRU()
        self.datasets: dict[str, Table] = {}
        #: problems with the data found at start-up (the server still starts with what it could load)
        self.data_errors: dict[str, str] = {}
        try:
            self.raw_edc = fixtures.read_raw_edc_fixtures(raw_edc_dir)
        except Exception as exc:  # noqa: BLE001 - a broken raw EDC folder must not stop the server
            self.raw_edc = {}
            self.data_errors["RAW_EDC"] = f"{type(exc).__name__}: {exc}"
        self.mapped_sdtm = sdtm.map_raw_to_sdtm(self.raw_edc, errors=self.data_errors) if self.raw_edc else {}
        self.datasets.update(self.raw_edc)
        sdtm_target = Path(sdtm_dir) if sdtm_dir is not None else fixtures.SDTM_DIR
        try:
            if sdtm_target.is_dir():
                self.datasets.update(fixtures.read_sdtm_fixtures(sdtm_target))
            else:
                self.datasets.update(self.mapped_sdtm)
        except Exception as exc:  # noqa: BLE001
            self.data_errors["SDTM"] = f"{type(exc).__name__}: {exc}"
        self.data_version = f"v{__version__}"
        self._study: Any = None
        self._study_error: str | None = None
        self._study_lock = threading.Lock()

    # ---- the end-to-end study behind the conformance and table views --------------------------

    def study(self) -> Any:
        """The end-to-end run (``zeal_sdtm.e2e.StudyRun``) of the raw EDC, computed once; ``None`` without raw EDC."""
        from . import e2e

        with self._study_lock:
            if self._study is None and self._study_error is None:
                if not self.raw_edc:
                    self._study_error = "no raw EDC: " + self.data_errors.get("RAW_EDC", "nothing loaded")
                else:
                    try:
                        run = e2e.run_study(self.raw_edc)
                        run.problems += e2e.verify_compiled(run, self.raw_edc)
                        self._study = run
                    except Exception as exc:  # noqa: BLE001 - the views report it, the server stays up
                        self._study_error = f"{type(exc).__name__}: {exc}"
            return self._study

    def conformance_payload(self) -> dict[str, Any]:
        """The SDTM conformance report of the DM, AE, EX and LB the end-to-end pipeline produced."""
        from . import conformance

        run = self.study()
        if run is None:
            return {"available": False, "error": self._study_error}
        d = run.conformance.to_dict()
        catalog = {r["id"]: r for r in conformance.rules_catalog()}
        return {
            "available": True,
            "source": f"SDTM DM, AE, EX and LB of the {STUDY_TEMPLATE} pipeline (raw EDC mapped, with --DY / --SEQ)",
            "summary": d["summary"],
            "findings": d["findings"][:MAX_FINDINGS_SHOWN],
            "findings_total": len(d["findings"]),
            "rules": [{k: catalog[r][k] for k in ("id", "title", "severity", "category", "domains")} for r in catalog],
            "rules_skipped": d["rules_skipped"],
            "rule_errors": {k: v.splitlines()[0] for k, v in d["rule_errors"].items()},
            "input_problems": d["input_problems"],
            "truncated": d["truncated"],
        }

    def tlg_payload(self) -> dict[str, Any]:
        """The tables of the end-to-end pipeline, ready to display, and how they were made."""
        from . import tlg

        run = self.study()
        if run is None:
            return {"available": False, "error": self._study_error}
        s = run.summary()
        return {
            "available": True,
            "template": STUDY_TEMPLATE,
            "title": run.graph.get("title"),
            "tables": [tlg.display(t) for t in run.tables.values()],
            "pipeline": {"nodes": s["nodes"], "failed": s["failed"], "datasets": s["datasets"],
                         "compiled_python_matches_runner": not run.problems, "problems": s["problems"]},
        }

    # ---- canvas payloads -------------------------------------------------------------------------

    def config_payload(self, mode: str = "Local host") -> dict[str, Any]:
        return {
            "version": __version__,
            "registry": blocks.registry_client(),
            "templates": graph.templates_catalog(),
            "datasets": {
                k: {"rows": v.nrows, "cols": v.ncols}
                for k, v in sorted(self.datasets.items())
            },
            "study": {"id": "STUDY-001", "mode": mode},
            "homepage": {"template": graph.HOMEPAGE_TEMPLATE, "domains": list(graph.HOMEPAGE_DOMAINS)},
            "views": [dict(v) for v in VIEWS],
            "study_template": STUDY_TEMPLATE,
            "data_errors": dict(self.data_errors),
            "sdtm": [
                {"id": dom, "label": graph.DOMAIN_TITLES.get(dom, dom), "rows": tbl.nrows}
                for dom, tbl in self.mapped_sdtm.items()
            ],
        }

    def sdtm_preview_payload(self, limit: int = 25, domains: Any = None) -> dict[str, Any]:
        """Previews of mapped SDTM domains: the homepage domains (DM, AE) unless ``domains``
        lists others (``["EX", "LB"]``, ``"EX,LB"``) or is ``"all"``."""
        if domains is None:
            wanted = [d for d in graph.HOMEPAGE_DOMAINS if d in self.mapped_sdtm]
        elif isinstance(domains, str) and domains.strip().lower() == "all":
            wanted = list(self.mapped_sdtm)
        else:
            items = domains.split(",") if isinstance(domains, str) else list(domains)
            wanted = [str(d).strip().upper() for d in items if str(d).strip()]
        unknown = [d for d in wanted if d not in self.mapped_sdtm]
        if unknown:
            raise ValueError(f"no mapped SDTM domain: {', '.join(unknown)}")
        return {dom: self.mapped_sdtm[dom].preview(limit=limit) for dom in wanted}

    def run_payload(self, body: dict[str, Any]) -> dict[str, Any]:
        g = body.get("graph") or {}
        rev = int(body.get("rev") or 0)
        want_preview = list(body.get("preview") or [])
        rows_limit = max(1, min(int(body.get("rows") or 50), 500))

        # SDTM templates read the RAW_* extracts; ADaM templates read the SDTM domains
        code = [c for c in (body.get("code") or []) if c in ("r", "sas")]
        res = runner.run(g, self.datasets, rev=rev, cache=self.cache, data_version=self.data_version, code=code)
        info = runner.block_info(g, res)
        previews: dict[str, Any] = {}
        labels = runner.default_labels()
        for nid in want_preview:
            val = res.values.get(nid)
            if isinstance(val, Table):
                previews[nid] = val.preview(limit=rows_limit, labels=labels)
        status = dict(res.status)
        status["zeal"] = dict(status.get("zeal") or {}, blocks=info, previews=previews)
        return status

    def export_payload(self, body: dict[str, Any]) -> tuple[bytes, str, str]:
        g = body.get("graph") or {}
        node_id = body.get("node")
        fmt = str(body.get("format") or "csv").lower()
        name = str(body.get("name") or "export")
        res = runner.run(g, self.datasets, cache=self.cache, data_version=self.data_version)
        val = res.values.get(node_id) if node_id else res.result
        if not isinstance(val, Table):
            raise ValueError(f"node {node_id!r} has no tabular output")
        if fmt == "csv":
            return val.to_csv_string().encode("utf-8"), "text/csv; charset=utf-8", f"{name}.csv"
        if fmt == "json":
            data = json.dumps(val.to_records(json_safe=True), indent=2).encode("utf-8")
            return data, "application/json; charset=utf-8", f"{name}.json"
        raise ValueError(f"unsupported export format {fmt!r}; use 'csv' or 'json'")


# ---- one dispatcher for every transport -----------------------------------------------------

@dataclass
class Response:
    status: int
    body: bytes
    content_type: str = "application/json; charset=utf-8"
    headers: dict[str, str] = field(default_factory=dict)

    @classmethod
    def json(cls, status: int, obj: Any) -> "Response":
        return cls(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"))


def _static(path: str, web_dir: Path, index_html: Path) -> Response | None:
    if path in ("/", "/index.html"):
        return Response(200, index_html.read_bytes(), "text/html; charset=utf-8")
    prefix = next((p for p in ("/static/", "/web/") if path.startswith(p)), None)
    if prefix is None:
        return None
    target = (web_dir / path[len(prefix):]).resolve()
    if not str(target).startswith(str(web_dir.resolve())) or not target.is_file():
        return Response.json(404, {"error": "static asset not found"})
    ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
        ctype += "; charset=utf-8"
    return Response(200, target.read_bytes(), ctype)


def dispatch(
    state: RuntimeState,
    method: str,
    target: str,
    body: bytes = b"",
    *,
    web_dir: Path = blocks.WEB_DIR,
    index_html: Path = blocks.INDEX_HTML,
) -> Response:
    """Answer one request. Never raises: bad requests are 400, unknown paths 404, failures 500 (JSON)."""
    parsed = urlparse(target)
    path = parsed.path
    try:
        if method in ("GET", "HEAD"):
            static = _static(path, web_dir, index_html)
            if static is not None:
                return static
            query = parse_qs(parsed.query)
            if path == "/api/config":
                return Response.json(200, state.config_payload())
            if path == "/api/sdtm/preview":
                try:
                    return Response.json(200, state.sdtm_preview_payload(domains=query["domains"][0] if "domains" in query else None))
                except ValueError as exc:
                    return Response.json(404, {"error": str(exc)})
            if path == "/api/conformance":
                return Response.json(200, state.conformance_payload())
            if path == "/api/tlg":
                return Response.json(200, state.tlg_payload())
            if path == "/api/manifest":
                from .integration import manifest

                return Response.json(200, manifest())
            return Response.json(404, {"error": f"not found: {path}"})
        if method == "POST":
            try:
                if len(body) > MAX_BODY:
                    raise ValueError("request body exceeds 4 MB limit")
                req = json.loads(body.decode("utf-8") or "{}") if body else {}
                if not isinstance(req, dict):
                    raise ValueError("the request body must be a JSON object")
                if path == "/api/run":
                    return Response.json(200, state.run_payload(req))
                if path == "/api/export":
                    data, ctype, filename = state.export_payload(req)
                    return Response(200, data, ctype, {"Content-Disposition": f'attachment; filename="{filename}"'})
                return Response.json(404, {"error": f"not found: {path}"})
            except (ValueError, KeyError, TypeError) as exc:
                return Response.json(400, {"error": str(exc)})
        return Response.json(405, {"error": f"method {method} not allowed"})
    except Exception as exc:  # noqa: BLE001 - answer the request, keep the server up
        return Response.json(500, {"error": f"{type(exc).__name__}: {exc}"})


def make_handler(state: RuntimeState, web_dir: Path = blocks.WEB_DIR, index_html: Path = blocks.INDEX_HTML):
    """Create a ``BaseHTTPRequestHandler`` bound to ``state``, the root ``index.html`` and ``web_dir`` assets.

    ``/`` serves the project-root ``index.html``; its assets are served from ``web_dir``
    under ``/web/`` (and the older ``/static/`` prefix).
    """

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _answer(self, method: str) -> None:
            try:
                body = b""
                if method == "POST":
                    length = int(self.headers.get("Content-Length") or "0")
                    body = self.rfile.read(min(length, MAX_BODY + 1)) if length > 0 else b""
                    if length > MAX_BODY:
                        body = b" " * (MAX_BODY + 1)
                r = dispatch(state, method, self.path, body, web_dir=web_dir, index_html=index_html)
            except Exception as exc:  # noqa: BLE001 - e.g. a bad Content-Length
                r = Response.json(400, {"error": f"{type(exc).__name__}: {exc}"})
            try:
                self.send_response(r.status)
                self.send_header("Content-Type", r.content_type)
                self.send_header("Content-Length", str(len(r.body)))
                for k, v in r.headers.items():
                    self.send_header(k, v)
                self.end_headers()
                if method != "HEAD":
                    self.wfile.write(r.body)
            except Exception:  # noqa: BLE001 - the client went away
                pass

        def do_GET(self) -> None:  # noqa: N802
            self._answer("GET")

        def do_HEAD(self) -> None:  # noqa: N802
            self._answer("HEAD")

        def do_POST(self) -> None:  # noqa: N802
            self._answer("POST")

    return Handler


_REASONS = {200: "OK", 400: "Bad Request", 404: "Not Found", 405: "Method Not Allowed", 500: "Internal Server Error"}


def wsgi_app(
    state: RuntimeState | None = None,
    *,
    web_dir: Path = blocks.WEB_DIR,
    index_html: Path = blocks.INDEX_HTML,
) -> Callable[[dict[str, Any], Callable[..., Any]], Iterable[bytes]]:
    """The same API as a WSGI application, to mount inside another program (e.g. the main Zeal host).

    ``SCRIPT_NAME`` is honoured, so it works under a prefix such as ``/sdtm``.
    """
    st = state if state is not None else RuntimeState()

    def app(environ: dict[str, Any], start_response: Callable[..., Any]) -> Iterable[bytes]:
        method = environ.get("REQUEST_METHOD", "GET").upper()
        path = environ.get("PATH_INFO", "") or "/"
        qs = environ.get("QUERY_STRING", "")
        body = b""
        if method == "POST":
            try:
                length = int(environ.get("CONTENT_LENGTH") or 0)
            except ValueError:
                length = 0
            body = environ["wsgi.input"].read(min(length, MAX_BODY + 1)) if length > 0 else b""
        r = dispatch(st, method, path + (f"?{qs}" if qs else ""), body, web_dir=web_dir, index_html=index_html)
        script_name = (environ.get("SCRIPT_NAME") or "").rstrip("/")
        resp_body = r.body
        if script_name and r.status == 200 and r.content_type.startswith("text/html") and b"</head>" in resp_body:
            inject = f'  <script>window.__ZEAL_SDTM_BASE__ = {json.dumps(script_name)};</script>\n'.encode("utf-8")
            resp_body = resp_body.replace(b"</head>", inject + b"</head>", 1)
        headers = [("Content-Type", r.content_type), ("Content-Length", str(len(resp_body))), *r.headers.items()]
        start_response(f"{r.status} {_REASONS.get(r.status, 'OK')}", headers)
        return [b"" if method == "HEAD" else resp_body]

    return app


def create_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    *,
    raw_edc_dir: str | Path | None = None,
    sdtm_dir: str | Path | None = None,
) -> ThreadingHTTPServer:
    """Create a configured ``ThreadingHTTPServer`` ready for ``serve_forever()``."""
    state = RuntimeState(raw_edc_dir=raw_edc_dir, sdtm_dir=sdtm_dir)
    return ThreadingHTTPServer((host, port), make_handler(state))


# ---- the offline bundle ---------------------------------------------------------------------

CODE_KEYS = ("code", "code_python", "code_r", "code_sas")


def _blob(blobs: dict[str, Any], value: Any) -> str:
    key = hashlib.sha1(json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
    blobs.setdefault(key, value)
    return key


def pack_run(run: dict[str, Any], blobs: dict[str, Any], schemas: dict[str, Any]) -> dict[str, Any]:
    """A run status with its code, schemas and previews moved to shared stores (the templates repeat them)."""
    r = dict(run)
    for k in CODE_KEYS:
        if isinstance(r.get(k), str):
            r[k] = {"$blob": _blob(blobs, r[k])}
    sch = r.get("schemas") or {}
    schemas.update(sch)
    r["schemas"] = {"$keys": sorted(sch)}
    z = dict(r.get("zeal") or {})
    z["previews"] = {nid: {"$blob": _blob(blobs, pv)} for nid, pv in (z.get("previews") or {}).items()}
    r["zeal"] = z
    return r


def unpack_run(snapshot: dict[str, Any], run: dict[str, Any]) -> dict[str, Any]:
    """The inverse of ``pack_run`` (``zeal_host_bridge.js`` does the same in the browser)."""
    blobs, schemas = snapshot.get("blobs", {}), snapshot.get("schemas", {})
    r = json.loads(json.dumps(run))
    for k in CODE_KEYS:
        if isinstance(r.get(k), dict) and "$blob" in r[k]:
            r[k] = blobs[r[k]["$blob"]]
    if isinstance(r.get("schemas"), dict) and "$keys" in r["schemas"]:
        r["schemas"] = {k: schemas[k] for k in r["schemas"]["$keys"]}
    pv = (r.get("zeal") or {}).get("previews") or {}
    for nid, p in list(pv.items()):
        if isinstance(p, dict) and "$blob" in p:
            pv[nid] = blobs[p["$blob"]]
    return r


def template_run(state: RuntimeState, g: dict[str, Any]) -> dict[str, Any]:
    """The precomputed run of a template in the offline bundle: every block gets a short preview, the
    datasets a lane ends with 50 rows, and the R and SAS programs."""
    all_ids = [n["id"] for n in g["nodes"]]
    try:
        run = state.run_payload({"graph": g, "rev": 1, "preview": all_ids, "rows": 15, "code": ["r", "sas"]})
        named = [n["id"] for n in g["nodes"] if n.get("name")]
        full = state.run_payload({"graph": g, "rev": 1, "preview": named, "rows": 50})
        run["zeal"]["previews"].update(full["zeal"]["previews"])
    except Exception as exc:  # noqa: BLE001 - one template must not break the bundle
        run = {"rev": 1, "nodes": {nid: {"state": "error", "error": f"{type(exc).__name__}: {exc}"} for nid in all_ids},
               "result": None, "schemas": {}, "zeal": {"blocks": {}, "previews": {}}}
    return run


def offline_snapshot(state: RuntimeState) -> dict[str, Any]:
    """Everything the canvas asks the server for, precomputed: config, template runs, previews and views."""
    config = state.config_payload(mode="Offline bundle")
    blobs: dict[str, Any] = {}
    schemas: dict[str, Any] = {}
    runs = {tpl["id"]: pack_run(template_run(state, tpl["graph"]), blobs, schemas) for tpl in config["templates"]}
    return {
        "config": config,
        "runs": runs,
        "blobs": blobs,
        "schemas": schemas,
        "sdtm_preview": state.sdtm_preview_payload(limit=25, domains="all"),
        "views": {"conformance": state.conformance_payload(), "tlg": state.tlg_payload()},
    }


CSS_FILES = ("zeal_tokens.css", "zeal_base.css", "zeal_shell.css", "zeal_canvas.css", "zeal_board.css")
JS_FILES = ("zeal_host_bridge.js", "zeal_board.js")


def build_offline_html(
    *,
    raw_edc_dir: str | Path | None = None,
    sdtm_dir: str | Path | None = None,
) -> str:
    """Build a 100% self-contained offline HTML bundle: ``index.html`` with its CSS and JS inlined and
    the snapshot of every server answer (``offline_snapshot``), so the page works from disk."""
    web = blocks.WEB_DIR
    state = RuntimeState(raw_edc_dir=raw_edc_dir, sdtm_dir=sdtm_dir)
    snapshot = offline_snapshot(state)
    css_blob = "\n".join((web / f).read_text(encoding="utf-8") for f in CSS_FILES)
    js_blob = "\n".join((web / f).read_text(encoding="utf-8") for f in JS_FILES)
    snap_json = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

    page = blocks.INDEX_HTML.read_text(encoding="utf-8")
    page = re.sub(r"[ \t]*<link rel=\"stylesheet\" href=\"web/[^\"]+\">\n", "", page)
    page = re.sub(r"[ \t]*<script src=\"web/[^\"]+\"></script>\n", "", page)
    page = re.sub(r"<title>.*?</title>", lambda m: f"<title>{html.escape('Zeal SDTM — Offline Clinical Pipeline Canvas')}</title>", page)
    page = page.replace("STUDY-001 &middot; Offline</span>", "STUDY-001 &middot; Offline bundle</span>")
    head_extra = f"  <style>\n{css_blob}\n  </style>\n"
    body_extra = (f"  <script>window.__ZEAL_OFFLINE_SNAPSHOT__ = {snap_json};</script>\n"
                  f"  <script>\n{js_blob}\n  </script>\n")
    page = page.replace("</head>", head_extra + "</head>", 1)
    page = page.replace("</body>", body_extra + "</body>", 1)
    return page
