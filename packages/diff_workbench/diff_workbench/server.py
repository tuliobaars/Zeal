# SPDX-License-Identifier: MIT
"""Local workbench server: the offline app (static files) plus a small JSON API that runs the
comparison engine on local paths or uploaded files.

Everything stays on this machine: the server binds to 127.0.0.1 by default, only answers API
calls whose ``Host`` is local (DNS-rebinding protection) and that carry the ``X-ZDW: 1``
header (a custom header forces a CORS preflight, so other web pages cannot call the API).

API (JSON in / JSON out):

* ``GET  /api/health``                       - version, defaults, capabilities
* ``GET  /api/studies``                      - bundled + user studies
* ``GET  /api/browse?path=DIR``              - folders and data files under DIR
* ``POST /api/upload?session=S&slot=X&name=F`` - raw file body -> stored for this session
* ``POST /api/check-filter``                 - ``{"expression": ...}`` -> columns or error
* ``POST /api/compare``                      - baseline vs candidate -> viewer report payload
* ``POST /api/drift``                        - data cuts -> drift payload
"""
from __future__ import annotations

import functools
import json
import os
import re
import shutil
import tempfile
import time
import traceback
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .bundles import Bundle, input_kind, load_bundle
from .diff_engine import DiffEngineError, NullPolicy
from .lumen import LumenError, is_lumen_story
from .drift import DriftError, load_drift_config, profile_cuts
from .ingest import SUPPORTED_FORMATS, IngestError
from .models import ColumnTolerance, DatasetTable
from .parity import run_bundle_parity, run_parity_check
from .preprocess import infer_numeric_columns, normalize_table
from .report import build_report_payload
from .rules import RulesError, compile_expression, load_rule_packs
from .specs import available_adam_specs, schema_from_adam_spec
from .resources import WEB_DIR, resolve_rule_path
from .studies import StudyError, StudyLibrary

API_HEADER = "X-ZDW"
#: Uploadable files: dataset formats plus Lumen story exports (.html).
UPLOAD_FORMATS = (*SUPPORTED_FORMATS, "html")
MAX_UPLOAD_BYTES = 2 * 1024**3  # 2 GiB per file
_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,120}$")
_SESSION_RE = re.compile(r"^[A-Za-z0-9-]{4,64}$")

#: Settings the app starts with. Numbers are equal within 0.01% (relative), with a tiny absolute
#: floor for values at / near zero; empty text and the usual missing codes count as missing.
DEFAULT_APP_SETTINGS: dict[str, Any] = {
    "rel_tol_percent": 0.01,
    "abs_tol": 1e-9,
    "filter": "",
    "null_policy": {"empty": "na", "zero": "value", "na_vs_na": "equal", "na_values": [".", "NA", "N/A"]},
    "exclude_columns": [],
    "infer_types": True,
    "normalize": True,
    "contracts": True,
    "apply_rules": True,
}


class ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def _version() -> str:
    from . import __version__

    return __version__


# ---------------------------------------------------------------------------
# Request -> engine
# ---------------------------------------------------------------------------


def _settings(raw: dict[str, Any] | None) -> dict[str, Any]:
    cfg = json.loads(json.dumps(DEFAULT_APP_SETTINGS))
    for key, value in (raw or {}).items():
        if key not in cfg and key not in ("rel_tol", "column_tolerances", "dataset_tolerances"):
            raise ApiError(400, f"Unknown setting {key!r}")
        if key == "null_policy" and isinstance(value, dict):
            cfg["null_policy"].update(value)
        else:
            cfg[key] = value
    try:
        rel = float(cfg["rel_tol"]) if "rel_tol" in cfg else float(cfg["rel_tol_percent"]) / 100.0
        abs_tol = float(cfg["abs_tol"] or 0.0)
    except (TypeError, ValueError):
        raise ApiError(400, "Tolerances must be numbers") from None
    if rel < 0 or abs_tol < 0:
        raise ApiError(400, "Tolerances must not be negative")
    cfg["rel_tol"], cfg["abs_tol"] = rel, abs_tol
    pol = cfg["null_policy"]
    try:
        cfg["_null_policy"] = NullPolicy(
            empty=pol.get("empty", "na"), zero=pol.get("zero", "value"), na_vs_na=pol.get("na_vs_na", "equal"),
            na_values=tuple(str(v).strip() for v in (pol.get("na_values") or []) if str(v).strip()),
        )
    except DiffEngineError as exc:
        raise ApiError(400, str(exc)) from None
    if isinstance(cfg["exclude_columns"], str):
        cfg["exclude_columns"] = [c.strip() for c in cfg["exclude_columns"].split(",") if c.strip()]
    return cfg


def _tolerance_map(raw: Any) -> dict[str, ColumnTolerance]:
    out: dict[str, ColumnTolerance] = {}
    for col, spec in (raw or {}).items():
        if not isinstance(spec, dict):
            raise ApiError(400, f"Tolerance for {col!r} must be an object with abs_tol / rel_tol")
        try:
            out[str(col)] = ColumnTolerance(abs_tol=spec.get("abs_tol"), rel_tol=spec.get("rel_tol"))
        except ValueError as exc:
            raise ApiError(400, f"Tolerance for {col!r}: {exc}") from None
    return out


def _prepare(table: DatasetTable, cfg: dict[str, Any]) -> DatasetTable:
    """Type columns of files without a bundled spec so numeric tolerances apply."""
    if not cfg.get("infer_types"):
        return table
    spec_cols = {c.name for c in schema_from_adam_spec(table.name).columns} if table.name in available_adam_specs() else set()
    return infer_numeric_columns(table, skip=spec_cols)


def _load_side(path_text: str, dataset: str | None, cfg: dict[str, Any]) -> tuple[str, Any, Bundle]:
    """("table" | "bundle", data, loaded bundle) for a folder, Lumen story or dataset file."""
    path = Path(os.path.expanduser(str(path_text))).resolve()
    blank_as_none = cfg["_null_policy"].empty == "na"
    kind = input_kind(path)
    if kind == "missing":
        raise ApiError(400, f"Not found: {path}")
    if kind == "file":
        loaded = load_bundle(path, name=dataset, blank_as_none=blank_as_none)
        return "table", _prepare(next(iter(loaded.datasets.values())), cfg), loaded
    loaded = load_bundle(path, blank_as_none=blank_as_none)
    # Lumen story data is typed already (JSON numbers); folders of text files get type inference.
    prep = (lambda t: t) if loaded.kind == "lumen" else (lambda t: _prepare(t, cfg))
    if dataset:
        match = {k: v for k, v in loaded.datasets.items() if k.upper() == dataset.upper()}
        if not match:
            raise ApiError(400, f"Dataset {dataset} not found in {path}")
        return "table", prep(next(iter(match.values()))), loaded
    return "bundle", {k: prep(v) for k, v in loaded.datasets.items()}, loaded


def _rule_set(cfg: dict[str, Any], rule_paths: list[str]):
    if not cfg.get("apply_rules") or not rule_paths:
        return None
    return load_rule_packs([resolve_rule_path(p) for p in rule_paths])


def run_compare(request: dict[str, Any], library: StudyLibrary | None = None) -> dict[str, Any]:
    """Run a comparison described by an API request; returns the viewer payload."""
    study = library.get(request["study"]) if (library and request.get("study")) else None
    baseline = request.get("baseline") or (study.baseline if study else None)
    candidate = request.get("candidate") or (study.candidate if study else None)
    if not baseline or not candidate:
        raise ApiError(400, "Choose a baseline and a candidate (paths, uploads or a study)")
    cfg = _settings(request.get("settings"))
    dataset = request.get("dataset") or (study.dataset if study else None)
    rule_paths = list(request.get("rules") if request.get("rules") is not None else (study.rules if study else []))
    rules = _rule_set(cfg, rule_paths)
    tolerances = _tolerance_map(cfg.get("column_tolerances"))
    ds_tols = {k.upper(): _tolerance_map(v) for k, v in
               {**(study.tolerances if study else {}), **(cfg.get("dataset_tolerances") or {})}.items()}
    keys = request.get("keys") or (study.keys if study else None) or None  # empty = infer
    key_map = {k.upper(): v for k, v in {**(study.key_map if study else {}), **(request.get("key_map") or {})}.items()}
    common = dict(
        abs_tol=cfg["abs_tol"], rel_tol=cfg["rel_tol"], normalize=bool(cfg["normalize"]),
        validate_contracts=bool(cfg["contracts"]), rules=rules, row_filter=(cfg["filter"] or "").strip() or None,
        null_policy=cfg["_null_policy"], exclude_columns=cfg["exclude_columns"] or None,
    )
    started = time.perf_counter()
    b_kind, b_data, b_loaded = _load_side(baseline, dataset, cfg)
    c_kind, c_data, c_loaded = _load_side(candidate, dataset, cfg)
    # Format-specific keys / contracts (e.g. Lumen stories) unless the request or study sets them.
    key_map = {**b_loaded.key_map, **key_map}
    schemas = b_loaded.schemas or c_loaded.schemas
    if b_kind != c_kind:
        raise ApiError(400, "Baseline and candidate must both be folders or both be single datasets")
    if b_kind == "table":
        if b_data.name != c_data.name:
            c_data.name = b_data.name
        key = keys or key_map.get(b_data.name.upper())
        if not key:
            from .parity import infer_default_key

            key = infer_default_key(b_data, c_data)
        result = run_parity_check(
            b_data, c_data, key_column=key if isinstance(key, str) else tuple(key),
            schema=(schemas or {}).get(b_data.name.upper()),
            tolerances={**tolerances, **ds_tols.get(b_data.name.upper(), {})}, **common,
        )
        report: Any = result
        title = request.get("title") or f"{b_data.name}: {Path(baseline).name} vs {Path(candidate).name}"
    else:
        report = run_bundle_parity(
            b_data, c_data, key_columns={k: tuple(v) if not isinstance(v, str) else v for k, v in key_map.items()},
            default_key=(tuple(keys) if not isinstance(keys, str) else keys) if keys else None,
            tolerances=tolerances, dataset_tolerances=ds_tols, schemas=schemas,
            contract=b_loaded.contract or c_loaded.contract,
            check_defaults=b_loaded.check_defaults and c_loaded.check_defaults, **common,
        )
        title = request.get("title") or f"{Path(baseline).name} vs {Path(candidate).name}"
    payload = build_report_payload(report, title=title)
    payload["metadata"] = {
        **payload.get("metadata", {}),
        "mode": "compare",
        "study": study.id if study else None,
        "sources": {"baseline": str(baseline), "candidate": str(candidate), "dataset": dataset,
                    "baseline_kind": b_loaded.kind, "candidate_kind": c_loaded.kind},
        "settings": {k: v for k, v in cfg.items() if not k.startswith("_")},
        "rule_packs": rule_paths if rules is not None else [],
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "engine_version": _version(),
    }
    return payload


def run_drift(request: dict[str, Any], library: StudyLibrary | None = None) -> dict[str, Any]:
    study = library.get(request["study"]) if (library and request.get("study")) else None
    cuts = request.get("cuts") or (study.cuts if study else [])
    if len(cuts) < 2:
        raise ApiError(400, "Choose at least two data cuts (oldest first)")
    labels = request.get("labels") or (study.cut_labels if study else None) or [Path(c).name for c in cuts]
    if len(labels) != len(cuts):
        raise ApiError(400, "One label per cut is needed")
    thresholds = request.get("thresholds", study.thresholds if study else None)
    cfg = load_drift_config(thresholds or None)
    bundles = []
    for label, cut in zip(labels, cuts):
        path = Path(os.path.expanduser(str(cut))).resolve()
        if input_kind(path) == "missing":
            raise ApiError(400, f"Data cut not found: {path}")
        loaded = load_bundle(path)
        bundles.append((label, {k: normalize_table(v, schema=loaded.schema_for(k) or schema_from_adam_spec(k))
                                for k, v in loaded.datasets.items()}))
    report = profile_cuts(bundles, cfg, datasets=request.get("datasets") or None,
                          title=request.get("title") or (study.title if study else "Data-cut drift profile"))
    payload = build_report_payload(report)
    payload["metadata"].update({"mode": "drift", "study": study.id if study else None,
                                "sources": {"cuts": [str(c) for c in cuts], "labels": labels,
                                            "thresholds": thresholds}})
    return payload


def browse(path_text: str | None) -> dict[str, Any]:
    path = Path(os.path.expanduser(path_text)).resolve() if path_text else Path.cwd().resolve()
    if path.is_file():
        path = path.parent
    if not path.is_dir():
        raise ApiError(400, f"Folder not found: {path}")
    entries = []
    try:
        children = sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    except PermissionError:
        raise ApiError(403, f"Permission denied: {path}") from None
    for child in children:
        if child.name.startswith("."):
            continue
        try:
            if child.is_dir():
                data_files = sum(1 for p in child.iterdir() if p.is_file()
                                 and p.suffix.lower().lstrip(".") in SUPPORTED_FORMATS)
                entries.append({"name": child.name, "path": str(child), "type": "dir", "data_files": data_files})
            elif child.suffix.lower().lstrip(".") in SUPPORTED_FORMATS:
                entries.append({"name": child.name, "path": str(child), "type": "file",
                                "size": child.stat().st_size})
            elif child.suffix.lower() in (".html", ".htm") and is_lumen_story(child):
                entries.append({"name": child.name, "path": str(child), "type": "file", "format": "lumen",
                                "size": child.stat().st_size})
        except OSError:
            continue
    return {"path": str(path), "parent": str(path.parent) if path.parent != path else None,
            "entries": entries, "formats": list(SUPPORTED_FORMATS)}


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------


class WorkbenchServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], handler: Any, *, library: StudyLibrary, upload_dir: Path,
                 api: bool = True) -> None:
        super().__init__(address, handler)
        self.library = library
        self.upload_dir = upload_dir
        self.api_enabled = api

    def server_close(self) -> None:
        super().server_close()
        shutil.rmtree(self.upload_dir, ignore_errors=True)

    def handle_error(self, request: Any, client_address: Any) -> None:
        """A browser that closes the page mid-request is normal: no traceback for that."""
        import sys

        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            return
        super().handle_error(request, client_address)


class WorkbenchHandler(SimpleHTTPRequestHandler):
    server: WorkbenchServer
    quiet = True
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript",
                      ".json": "application/json", ".md": "text/markdown; charset=utf-8",
                      ".sh": "text/plain; charset=utf-8", ".log": "text/plain; charset=utf-8",
                      ".yaml": "text/plain; charset=utf-8"}

    def log_message(self, fmt: str, *args: Any) -> None:
        if not self.quiet:
            super().log_message(fmt, *args)

    # -- plumbing ------------------------------------------------------------
    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _trusted(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0].strip("[]").lower()
        return host in ("127.0.0.1", "localhost", "::1") and self.headers.get(API_HEADER) == "1"

    def _json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length > 10 * 1024**2:
            raise ApiError(413, "Request body too large")
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            raise ApiError(400, "Request body must be JSON") from None
        if not isinstance(data, dict):
            raise ApiError(400, "Request body must be a JSON object")
        return data

    def _dispatch(self, method: str) -> None:
        if not self.server.api_enabled:
            if method == "GET" and urlparse(self.path).path.rstrip("/") == "/api/health":
                # Static mode (serve --no-api): say so with a 200, so the app shows "viewer only"
                # without a failed request in the browser console.
                self._send_json(200, {"ok": False, "api": False, "version": _version()})
            else:
                self._send_json(404, {"error": "API disabled"})
            return
        if not self._trusted():
            self._send_json(403, {"error": f"API calls must come from this machine with the {API_HEADER} header"})
            return
        url = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        route = (method, url.path.rstrip("/"))
        try:
            if route == ("GET", "/api/health"):
                result: Any = {"ok": True, "version": _version(), "defaults": DEFAULT_APP_SETTINGS,
                               "formats": list(SUPPORTED_FORMATS), "upload_formats": list(UPLOAD_FORMATS),
                          "inputs": ["folder", "dataset file", "lumen story (.html)"], "cwd": str(Path.cwd())}
            elif route == ("GET", "/api/studies"):
                studies, problems = self.server.library.studies()
                result = {"studies": [s.to_dict() for s in studies], "problems": problems,
                          "roots": [str(r) for r in self.server.library.user_roots]}
            elif route == ("GET", "/api/browse"):
                result = browse(query.get("path"))
            elif route == ("POST", "/api/upload"):
                result = self._upload(query)
            elif route == ("POST", "/api/check-filter"):
                body = self._json_body()
                try:
                    expr = compile_expression(body.get("expression", ""))
                    result = {"ok": True, "columns": list(expr.columns), "expression": expr.source}
                except RulesError as exc:
                    result = {"ok": False, "error": str(exc)}
            elif route == ("POST", "/api/compare"):
                result = run_compare(self._json_body(), self.server.library)
            elif route == ("POST", "/api/drift"):
                result = run_drift(self._json_body(), self.server.library)
            else:
                raise ApiError(404, f"No API route {method} {url.path}")
        except ApiError as exc:
            self._send_json(exc.status, {"error": str(exc)})
        except (IngestError, DiffEngineError, DriftError, RulesError, StudyError, LumenError, ValueError, KeyError,
                FileNotFoundError, PermissionError) as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001 - report unexpected failures to the local user
            self._send_json(500, {"error": f"{type(exc).__name__}: {exc}", "trace": traceback.format_exc()[-2000:]})
        else:
            self._send_json(200, result)

    def _upload(self, query: dict[str, str]) -> dict[str, Any]:
        session, slot, name = query.get("session", ""), query.get("slot", ""), query.get("name", "")
        if name != Path(name).name or "\\" in name:
            raise ApiError(400, "Upload file names must not contain folders")
        valid_slot = slot in ("baseline", "candidate") or re.match(r"^cut\d{1,2}$", slot) is not None
        if not _SESSION_RE.match(session) or not valid_slot:
            raise ApiError(400, "Invalid upload session or slot")
        ext = name.lower().rsplit(".", 1)[-1]
        if not _SAFE_NAME_RE.match(name) or ext not in UPLOAD_FORMATS:
            raise ApiError(400, f"Unsupported file {name!r}; supported: {', '.join(UPLOAD_FORMATS)}")
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_UPLOAD_BYTES:
            raise ApiError(413 if length else 400, "Empty or too large upload")
        folder = self.server.upload_dir / session / slot
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / name
        remaining = length
        with target.open("wb") as fh:
            while remaining > 0:
                chunk = self.rfile.read(min(remaining, 1024 * 1024))
                if not chunk:
                    break
                fh.write(chunk)
                remaining -= len(chunk)
        if remaining:
            target.unlink(missing_ok=True)
            raise ApiError(400, "Upload interrupted")
        if ext == "html":
            if not is_lumen_story(target):
                target.unlink(missing_ok=True)
                raise ApiError(400, f"{name} is not a Lumen story export (only those .html files can be compared)")
            # A story holds a whole study: the slot path is the story file itself.
            return {"path": str(target), "file": name, "bytes": length, "files": [name], "format": "lumen"}
        files = sorted(p.name for p in folder.iterdir() if p.is_file())
        return {"path": str(folder), "file": name, "bytes": length, "files": files}

    def translate_path(self, path: str) -> str:
        """``/web/...`` falls back to the packaged app assets when the served folder has no ``web/``
        (e.g. ``serve --dir reports/`` or an installed wheel), so app links work everywhere."""
        url_path = urlparse(path).path
        if url_path.startswith("/web/") and not Path(self.directory, "web").is_dir():
            inner = super().translate_path(path[len("/web"):])  # sanitised: no '..' escapes
            return str(WEB_DIR / os.path.relpath(inner, self.directory))
        return super().translate_path(path)

    # -- verbs -------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/api/"):
            self._dispatch("GET")
        else:
            super().do_GET()

    def do_POST(self) -> None:  # noqa: N802
        if self.path.startswith("/api/"):
            self._dispatch("POST")
        else:
            self.send_error(405)

    def do_OPTIONS(self) -> None:  # noqa: N802 - never grant cross-origin preflights
        self.send_error(403)


def _study_library(user_roots: list[str | Path] | None = None, cache_dir: str | Path | None = None) -> StudyLibrary:
    """The study library; bundled studies are materialised in ``cache_dir`` (default: a temp folder,
    or ``$ZDW_CACHE_DIR``)."""
    cache = Path(cache_dir) if cache_dir else (
        Path(os.environ.get("ZDW_CACHE_DIR") or (Path(tempfile.gettempdir()) / "zdw-study-cache")) / f"v{_version()}")
    return StudyLibrary(cache, list(user_roots or []))


def make_workbench_server(
    directory: str | Path,
    host: str = "127.0.0.1",
    port: int = 8765,
    *,
    studies: list[str | Path] | None = None,
    quiet: bool = True,
    api: bool = True,
) -> WorkbenchServer:
    """Create the app server (static files from ``directory`` + JSON API). Port 0 = any free port."""
    work = Path(tempfile.mkdtemp(prefix="zdw-server-"))
    library = _study_library(studies)
    handler = functools.partial(type("Handler", (WorkbenchHandler,), {"quiet": quiet}), directory=str(directory))
    return WorkbenchServer((host, port), handler, library=library, upload_dir=work / "uploads", api=api)


def plugin() -> dict[str, Any]:
    """Entry-point descriptor (``zeal.plugins``) for mounting inside the main Zeal host."""
    return {
        "id": "diff-workbench",
        "title": "Diff Workbench",
        "version": _version(),
        "mount": "/diff",
        "nav": {"label": "Diff Workbench", "href": "/diff", "icon": "compare"},
        "factory": "diff_workbench.server:wsgi_app",
    }


_WSGI_REASONS = {
    200: "OK",
    400: "Bad Request",
    403: "Forbidden",
    404: "Not Found",
    405: "Method Not Allowed",
    413: "Payload Too Large",
    500: "Internal Server Error",
}
_MIME = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".woff2": "font/woff2",
}


def wsgi_app(
    *,
    studies: list[str | Path] | None = None,
    upload_dir: Path | None = None,
    extra_studies: Any = None,
    on_compare_study: Any = None,
) -> Any:
    """Stdlib WSGI application for mounting Diff Workbench inside another host (e.g. Zeal)."""
    library = _study_library(studies)
    uploads = Path(upload_dir) if upload_dir else Path(tempfile.mkdtemp(prefix="zdw-wsgi-")) / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    web_root = WEB_DIR.resolve()

    def _json_resp(start_response: Any, status: int, payload: Any, method: str = "GET") -> list[bytes]:
        body = json.dumps(payload, default=str).encode("utf-8")
        hdrs = [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
        ]
        start_response(f"{status} {_WSGI_REASONS.get(status, 'OK')}", hdrs)
        return [b"" if method == "HEAD" else body]

    def _read_body(environ: dict[str, Any], limit: int) -> bytes:
        try:
            length = int(environ.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = 0
        if length < 0 or length > limit:
            raise ApiError(413, "Request body too large")
        return environ["wsgi.input"].read(length) if length > 0 else b""

    def _handle_upload(environ: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
        session, slot, name = query.get("session", ""), query.get("slot", ""), query.get("name", "")
        if name != Path(name).name or "\\" in name:
            raise ApiError(400, "Upload file names must not contain folders")
        valid_slot = slot in ("baseline", "candidate") or re.match(r"^cut\d{1,2}$", slot) is not None
        if not _SESSION_RE.match(session) or not valid_slot:
            raise ApiError(400, "Invalid upload session or slot")
        ext = name.lower().rsplit(".", 1)[-1]
        if not _SAFE_NAME_RE.match(name) or ext not in UPLOAD_FORMATS:
            raise ApiError(400, f"Unsupported file {name!r}; supported: {', '.join(UPLOAD_FORMATS)}")
        raw = _read_body(environ, MAX_UPLOAD_BYTES)
        if not raw:
            raise ApiError(400, "Empty upload")
        folder = uploads / session / slot
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / name
        target.write_bytes(raw)
        if ext == "html":
            if not is_lumen_story(target):
                target.unlink(missing_ok=True)
                raise ApiError(400, f"{name} is not a Lumen story export (only those .html files can be compared)")
            return {"path": str(target), "file": name, "bytes": len(raw), "files": [name], "format": "lumen"}
        files = sorted(p.name for p in folder.iterdir() if p.is_file())
        return {"path": str(folder), "file": name, "bytes": len(raw), "files": files}

    def app(environ: dict[str, Any], start_response: Any) -> list[bytes]:
        method = environ.get("REQUEST_METHOD", "GET").upper()
        path = environ.get("PATH_INFO") or "/"
        qs = environ.get("QUERY_STRING", "")
        script_name = (environ.get("SCRIPT_NAME") or "").rstrip("/")

        if path.startswith("/api/"):
            if method == "OPTIONS":
                return _json_resp(start_response, 403, {"error": "Cross-origin preflights are not allowed"})
            if environ.get("HTTP_X_ZDW") != "1" and not environ.get("zeal.trusted"):
                return _json_resp(start_response, 403, {"error": f"API calls must include {API_HEADER}: 1"})
            query = {k: v[0] for k, v in parse_qs(qs).items()}
            route = (method, path.rstrip("/"))
            try:
                if route == ("GET", "/api/health"):
                    res: Any = {
                        "ok": True,
                        "version": _version(),
                        "defaults": DEFAULT_APP_SETTINGS,
                        "formats": list(SUPPORTED_FORMATS),
                        "upload_formats": list(UPLOAD_FORMATS),
                        "inputs": ["folder", "dataset file", "lumen story (.html)"],
                        "cwd": str(Path.cwd()),
                    }
                elif route == ("GET", "/api/studies"):
                    found, problems = library.studies()
                    items = [s.to_dict() for s in found]
                    if extra_studies is not None:
                        extras = extra_studies(environ) if callable(extra_studies) else list(extra_studies)
                        items = list(extras) + items
                    res = {"studies": items, "problems": problems, "roots": [str(r) for r in library.user_roots]}
                elif route == ("GET", "/api/browse"):
                    res = browse(query.get("path"))
                elif route == ("POST", "/api/upload"):
                    res = _handle_upload(environ, query)
                elif route == ("POST", "/api/check-filter"):
                    body = json.loads(_read_body(environ, 10 * 1024**2) or b"{}")
                    try:
                        expr = compile_expression(body.get("expression", ""))
                        res = {"ok": True, "columns": list(expr.columns), "expression": expr.source}
                    except RulesError as exc:
                        res = {"ok": False, "error": str(exc)}
                elif route == ("POST", "/api/compare"):
                    body = json.loads(_read_body(environ, 10 * 1024**2) or b"{}")
                    if on_compare_study is not None:
                        custom = on_compare_study(body, environ)
                        res = custom if custom is not None else run_compare(body, library)
                    else:
                        res = run_compare(body, library)
                elif route == ("POST", "/api/drift"):
                    body = json.loads(_read_body(environ, 10 * 1024**2) or b"{}")
                    res = run_drift(body, library)
                else:
                    raise ApiError(404, f"No API route {method} {path}")
            except ApiError as exc:
                return _json_resp(start_response, exc.status, {"error": str(exc)}, method)
            except (IngestError, DiffEngineError, DriftError, RulesError, StudyError, LumenError, ValueError, KeyError,
                    FileNotFoundError, PermissionError) as exc:
                return _json_resp(start_response, 400, {"error": str(exc)}, method)
            except Exception as exc:  # noqa: BLE001
                return _json_resp(start_response, 500, {"error": f"{type(exc).__name__}: {exc}",
                                                        "trace": traceback.format_exc()[-2000:]}, method)
            return _json_resp(start_response, 200, res, method)

        if method not in ("GET", "HEAD"):
            return _json_resp(start_response, 405, {"error": "Method not allowed"}, method)

        rel = path.lstrip("/")
        if rel.startswith("web/"):
            rel = rel[4:]
        if not rel:
            rel = "index.html"
        target = (web_root / rel).resolve()
        if not str(target).startswith(str(web_root)) or not target.is_file():
            return _json_resp(start_response, 404, {"error": "Not found"}, method)
        data = target.read_bytes()
        ctype = _MIME.get(target.suffix.lower(), "application/octet-stream")
        if rel == "index.html" and script_name:
            inject = (
                f'  <script>window.__ZDW_API_BASE__ = {json.dumps(script_name)}; '
                f'window.__ZDW_ASSET_BASE__ = {json.dumps(script_name + "/")};</script>\n'
            ).encode("utf-8")
            data = data.replace(b"</head>", inject + b"</head>", 1)
        hdrs = [("Content-Type", ctype), ("Content-Length", str(len(data))), ("Cache-Control", "no-store")]
        start_response("200 OK", hdrs)
        return [b"" if method == "HEAD" else data]

    return app
