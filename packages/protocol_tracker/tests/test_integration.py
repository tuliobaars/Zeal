# SPDX-License-Identifier: MIT
"""Integration surfaces for the main Zeal program: WSGI mount, single sign-on, role mapping,
committed-change events, the plugin descriptor, and synthetic-document access (API + CLI)."""
from __future__ import annotations

from collections.abc import Iterator
import base64
import io
import json
from pathlib import Path
import shutil
import threading
try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib
from typing import Any
from urllib.error import HTTPError
import urllib.request as ur
from urllib.request import Request
from wsgiref.simple_server import WSGIRequestHandler, make_server

import pytest

from protocol_tracker import auth as A, cli, deliverables as D, protocol_import as PI, protocol_parser as P
from protocol_tracker import protocol_versions as PV, qc as Q, server, synthetic as SYN, zeal_plugin
from protocol_tracker.db import TrackerDatabase

PROJECT = Path(__file__).resolve().parent.parent
ZEAL_USERS = {"boss": ["admin"], "ana": ["programmer"], "vic": ["validator"], "val2": ["validator"],
              "rita": ["viewer"], "guest": []}


class _Quiet(WSGIRequestHandler):
    def log_message(self, *args: Any) -> None:  # keep test output clean
        return


def zeal_host(tracker: Any) -> Any:
    """A stand-in for the main Zeal program: its own session cookie, the tracker mounted at /protocols."""

    def host(environ: dict[str, Any], start_response: Any) -> Any:
        cookie = environ.get("HTTP_COOKIE", "")
        environ["zeal.user"] = cookie.split("zeal_session=", 1)[1].split(";")[0] if "zeal_session=" in cookie else None
        path = environ.get("PATH_INFO", "")
        if path == "/protocols" or path.startswith("/protocols/"):
            environ["SCRIPT_NAME"] = "/protocols"
            environ["PATH_INFO"] = path[len("/protocols"):]
            return tracker(environ, start_response)
        start_response("200 OK", [("Content-Type", "text/plain")])
        return [b"Zeal home"]

    return host


@pytest.fixture
def mounted(db: TrackerDatabase, fast_passwords: None) -> Iterator[tuple[str, TrackerDatabase]]:
    tracker = zeal_plugin.create_zeal_app(
        db, get_user=lambda environ: environ.get("zeal.user"), get_roles=lambda name: ZEAL_USERS.get(name, [])
    )
    httpd = make_server("127.0.0.1", 0, zeal_host(tracker), handler_class=_Quiet)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}", db
    finally:
        httpd.shutdown()
        httpd.server_close()


class _NoRedirect(ur.HTTPRedirectHandler):
    """Surface redirects to the test instead of following them."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def http(base: str, method: str, path: str, *, user: str | None = None, body: Any = None,
         headers: dict[str, str] | None = None) -> tuple[int, Any, dict[str, str]]:
    hdrs = dict(headers or {})
    if user:
        hdrs["Cookie"] = f"zeal_session={user}"
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"
    req = Request(base + path, data=data, method=method, headers=hdrs)
    try:
        with ur.build_opener(_NoRedirect).open(req, timeout=10) as res:
            raw, status, rh = res.read(), res.status, dict(res.headers)
    except HTTPError as err:
        raw, status, rh = err.read(), err.code, dict(err.headers)
    ctype = rh.get("Content-Type", "")
    return status, (json.loads(raw) if "json" in ctype and raw else raw), rh


# ---- WSGI mount & single sign-on --------------------------------------------------------------------

class TestWsgiMount:
    def test_static_ui_under_prefix_with_embed_mode(self, mounted: tuple[str, TrackerDatabase]) -> None:
        base, _ = mounted
        status, _, headers = http(base, "GET", "/protocols")
        assert status == 301 and headers["Location"] == "/protocols/"  # relative URLs need the slash
        status, page, _ = http(base, "GET", "/protocols/")
        assert status == 200 and b"window.__TRACKER_EMBED__ = true;" in page and b"zeal_tracker.js" in page
        status, css, headers = http(base, "GET", "/protocols/zeal_tokens.css")
        assert status == 200 and b"--zl-accent" in css and headers["Content-Type"].startswith("text/css")
        assert http(base, "GET", "/protocols/../pyproject.toml")[0] == 404
        assert http(base, "GET", "/")[1] == b"Zeal home"  # the host keeps its own routes

    def test_static_resolution_is_containment_not_prefix(self, tmp_path: Path) -> None:
        root = tmp_path / "web"
        root.mkdir()
        (root / "index.html").write_text("ok")
        sibling = tmp_path / "web-private"
        sibling.mkdir()
        (sibling / "secret.txt").write_text("secret")
        assert server.resolve_static(root, "/") == (root / "index.html").resolve()
        assert server.resolve_static(root, "/../web-private/secret.txt") is None  # v1 string-prefix check allowed this

    def test_sso_provisioning_and_role_mapping(self, mounted: tuple[str, TrackerDatabase]) -> None:
        base, db = mounted
        assert http(base, "GET", "/protocols/api/studies")[0] == 401  # not signed in to Zeal
        status, body, _ = http(base, "GET", "/protocols/api/auth/status", user="boss")
        assert status == 200 and body["sso"] is True and body["user"]["roles"] == ["lead"]
        assert A.multi_user_enabled(db)  # the first provisioned user switched on multi-user mode
        for name, roles in (("ana", ["programmer"]), ("vic", ["validator"]), ("rita", ["viewer"])):
            assert http(base, "GET", "/protocols/api/studies", user=name)[0] == 200
            assert A.get_user(db, name).roles == roles
        status, body, _ = http(base, "GET", "/protocols/api/studies", user="guest")  # Zeal user without a mapped role
        assert status == 403 and A.find_user(db, "guest") is None
        status, body, _ = http(base, "POST", "/protocols/api/studies", user="rita",
                               body={"study_code": "V-1", "title": "viewer cannot write"})
        assert status == 403 and "study.write" in body["error"]
        assert http(base, "POST", "/protocols/api/auth/login", user="ana", body={"username": "boss", "password": "x"})[0] == 400
        status, body, _ = http(base, "POST", "/protocols/api/studies", user="ana",
                               body={"study_code": "S-1", "title": "t", "actor": "boss"})
        assert status == 403 and "cannot act on behalf" in body["error"]
        assert A.get_user(db, "boss").roles == ["lead"]
        provisioned = db.list_audit(action="user_provisioned")
        assert {e.new_value["username"] for e in provisioned} == {"boss", "ana", "vic", "rita"}

    def test_bearer_tokens_cannot_bypass_the_host_login(self, mounted: tuple[str, TrackerDatabase]) -> None:
        base, db = mounted
        http(base, "GET", "/protocols/api/auth/status", user="boss")
        http(base, "GET", "/protocols/api/studies", user="ana")  # provisions ana
        A.set_password(db, actor="boss", username="ana", new_password="password-123")  # lead reset
        token = A.login(db, "ana", "password-123")[0]
        status, _, _ = http(base, "GET", "/protocols/api/studies", headers={"Authorization": f"Bearer {token}"})
        assert status == 401  # no Zeal session -> no access, even with a valid tracker token

    def test_full_flow_through_the_mount(self, mounted: tuple[str, TrackerDatabase]) -> None:
        base, db = mounted
        for name in ("boss", "ana", "vic", "val2"):
            http(base, "GET", "/protocols/api/auth/status", user=name)
        for doc in ("acme_onc_402_protocol_v1.md", "acme_onc_402_sap_v1.docx"):
            status, payload, _ = http(base, "GET", f"/protocols/api/synthetic/{doc}", user="boss")
            assert status == 200 and payload == SYN.synthetic_document(doc).read_bytes()
            body = {"filename": doc}
            if doc.endswith(".md"):
                body["content"] = payload.decode("utf-8")
            else:
                body["content_base64"] = base64.b64encode(payload).decode()
            status, rep, _ = http(base, "POST", "/protocols/api/protocols/import", user="boss", body=body)
            assert status == 200 and rep["changed"], rep
        did = D.list_deliverables(db, query="T-14.1.1")[0].id
        assert http(base, "PATCH", f"/protocols/api/deliverables/{did}", user="boss",
                    body={"owner": "ana", "qc_owner": "vic"})[0] == 200
        assert http(base, "POST", f"/protocols/api/deliverables/{did}/status", user="ana", body={"status": "In progress"})[0] == 200
        assert http(base, "POST", f"/protocols/api/deliverables/{did}/qc/submit", user="ana")[0] == 200
        assert http(base, "POST", f"/protocols/api/deliverables/{did}/qc/start", user="val2")[0] == 403  # not assigned
        assert http(base, "POST", f"/protocols/api/deliverables/{did}/qc/start", user="vic")[0] == 200
        for item in Q.qc_status(db, did)["checklist"]:
            http(base, "POST", f"/protocols/api/deliverables/{did}/qc/check", user="vic",
                 body={"item_key": item["item_key"], "result": "pass"})
        assert http(base, "POST", f"/protocols/api/deliverables/{did}/qc/approve", user="ana")[0] == 403
        status, body, _ = http(base, "POST", f"/protocols/api/deliverables/{did}/qc/approve", user="vic")
        assert status == 200 and body["qc"]["status"] == "Done"
        assert [s["username"] for s in body["qc"]["signatures"]] == ["ana", "vic"]


# ---- events, plugin descriptor ----------------------------------------------------------------------

class TestEventsAndPlugin:
    def test_events_fire_only_for_committed_work(self, db: TrackerDatabase) -> None:
        seen: list[dict[str, Any]] = []
        unsubscribe = zeal_plugin.subscribe(db, seen.append)
        doc = P.parse_file(SYN.synthetic_document("acme_onc_402_protocol_v1.md"))
        PI.import_document(db, doc, dry_run=True)
        assert seen == []  # dry run rolled back: nothing happened
        PI.import_document(db, doc)
        actions = [e["action"] for e in seen]
        assert "create" in actions and "document_import" in actions and "version_recorded" in actions
        seen.clear()
        with db.tx():
            db.record_audit(actor="x", entity_type="t", entity_id=1, action="kept")
            with pytest.raises(RuntimeError):
                with db.tx():
                    db.record_audit(actor="x", entity_type="t", entity_id=2, action="rolled_back")
                    raise RuntimeError
            assert seen == []  # nothing is emitted before the outer commit
        assert [e["action"] for e in seen] == ["kept"]

        def broken(event: dict[str, Any]) -> None:
            raise ValueError("listener bug")

        db.subscribe(broken)
        db.record_audit(actor="x", entity_type="t", entity_id=3, action="still_works")  # must not raise
        assert seen[-1]["action"] == "still_works"
        unsubscribe()
        db.record_audit(actor="x", entity_type="t", entity_id=4, action="after_unsubscribe")
        assert seen[-1]["action"] == "still_works"

    def test_plugin_descriptor_and_entry_point(self) -> None:
        plugin = zeal_plugin.plugin()
        assert plugin["mount"] == "/protocols" and plugin["theme"]["storage_key"] == "zeal:theme"
        assert plugin["role_map"]["admin"] == ["lead"] and "viewer" in plugin["roles"]
        meta = tomllib.loads((PROJECT / "pyproject.toml").read_text(encoding="utf-8"))
        assert meta["project"]["entry-points"]["zeal.plugins"]["protocol_tracker"] == "protocol_tracker.zeal_plugin:plugin"
        assert A.map_roles(["Admin", "viewer", "unknown"]) == ["lead", "viewer"]

    def test_theme_key_is_shared_with_zeal(self) -> None:
        js = (PROJECT / "web" / "zeal_tracker.js").read_text(encoding="utf-8")
        assert 'localStorage.setItem("zeal:theme"' in js and 'ev.key === "zeal:theme"' in js


# ---- synthetic documents: accessible for testing ----------------------------------------------------

class TestSyntheticAccess:
    def test_api_list_and_download(self, db: TrackerDatabase) -> None:
        status, body, _ = server.dispatch_api(db, "GET", "/api/synthetic", {})
        assert status == 200 and len(body["documents"]) == 8
        assert [d["name"] for d in body["documents"]][:2] == ["acme_onc_402_protocol_v1.md", "acme_onc_402_protocol_v1.docx"]
        status, raw, headers = server.dispatch_api(db, "GET", "/api/synthetic/acme_onc_402_sap_v2.docx", {})
        assert status == 200 and raw[:2] == b"PK" and "wordprocessingml" in headers["Content-Type"]
        for bad in ("..%2Fstudy_profiles.json", "../tlg_catalog.json", "README.md", "study_profiles.json"):
            assert server.dispatch_api(db, "GET", f"/api/synthetic/{bad}", {})[0] == 404, bad

    def test_cli_list_export_and_load(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert cli.main(["synthetic", "list"]) == 0
        assert "acme_onc_402_protocol_v1.md" in capsys.readouterr().out
        assert cli.main(["synthetic", "export", str(tmp_path / "docs")]) == 0
        capsys.readouterr()
        assert sorted(p.name for p in (tmp_path / "docs").iterdir()) == sorted(
            [p.name for p in SYN.list_synthetic_documents()] + ["README.md"])
        db_file = str(tmp_path / "s.db")
        assert cli.main(["--db", db_file, "synthetic", "load", "--upto", "v1", "--format", "docx"]) == 0
        loaded = json.loads(capsys.readouterr().out)["loaded"]
        assert [d["document"] for d in loaded] == ["acme_onc_402_protocol_v1.docx", "acme_onc_402_sap_v1.docx"]
        assert cli.main(["--db", db_file, "synthetic", "load"]) == 0
        loaded = json.loads(capsys.readouterr().out)["loaded"]
        # v1 documents are baselines (no flags); v2 moves milestones (schedule) and drops F-14.2.2 (removed)
        assert [d["flags"] > 0 for d in loaded] == [False, False, True, True]
        with TrackerDatabase(db_file) as db:
            assert [v.label for v in PV.list_versions(db, "ACME-ONC-402", "protocol")] == ["v1.0", "v2.0"]


def _call_wsgi(app: Any, method: str, path: str, body: bytes = b"", **extra: Any) -> tuple[str, dict[str, str], bytes]:
    from wsgiref.util import setup_testing_defaults

    environ: dict[str, Any] = {"REQUEST_METHOD": method, "PATH_INFO": path, "wsgi.input": io.BytesIO(body),
                               "CONTENT_LENGTH": str(len(body)), **extra}
    setup_testing_defaults(environ)
    captured: dict[str, Any] = {}

    def start_response(status: str, headers: list[tuple[str, str]]) -> None:
        captured["status"], captured["headers"] = status, dict(headers)

    data = b"".join(app(environ, start_response))
    return captured["status"], captured["headers"], data


def test_wsgi_standalone_application_and_http_semantics(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import protocol_tracker.wsgi as W

    monkeypatch.setenv("PROTOCOL_TRACKER_DB", str(tmp_path / "gunicorn.db"))
    app = W._LazyApplication()  # what `gunicorn protocol_tracker.wsgi:application` uses
    status, headers, body = _call_wsgi(app, "GET", "/api/health")
    assert status.startswith("200") and json.loads(body)["ok"] is True and (tmp_path / "gunicorn.db").exists()
    assert _call_wsgi(app, "HEAD", "/")[2] == b""  # HEAD: headers only
    assert _call_wsgi(app, "POST", "/index.html")[0].startswith("405")
    assert _call_wsgi(app, "GET", "/no-such-asset.css")[0].startswith("404")
    status, _, body = _call_wsgi(app, "POST", "/api/studies", b"{not json")
    assert status.startswith("400") and b"Invalid JSON" in body
    status, _, _ = _call_wsgi(app, "POST", "/api/studies", CONTENT_LENGTH=str(11 * 1024 * 1024))
    assert status.startswith("413")
    status, headers, body = _call_wsgi(app, "GET", "/api/synthetic/acme_onc_402_protocol_v1.md")
    assert status.startswith("200") and headers["Content-Type"].startswith("text/markdown") and body.startswith(b"# ")


def test_installed_wheel_ships_ui_synthetic_docs_and_plugin(tmp_path: Path) -> None:
    """What Zeal gets from `pip install`: UI assets, synthetic docs and the plugin entry point."""
    import subprocess
    import sys

    pytest.importorskip("setuptools")
    wheel_dir, target, outside = tmp_path / "wheel", tmp_path / "site", tmp_path / "elsewhere"
    outside.mkdir()
    # build from a pristine copy: in-tree builds reuse stale build/ artifacts and can hide packaging bugs
    src = tmp_path / "src"
    shutil.copytree(PROJECT, src, ignore=shutil.ignore_patterns(".git", "build", "*.egg-info", "__pycache__",
                                                                 ".pytest_cache", "*.db", "*.db-*"))
    built = subprocess.run([sys.executable, "-m", "pip", "wheel", "-q", "--no-deps", "--no-build-isolation",
                            "-w", str(wheel_dir), str(src)], capture_output=True, text=True)
    if built.returncode != 0:
        pytest.skip(f"cannot build a wheel here: {built.stderr[-300:]}")
    wheel = next(wheel_dir.glob("*.whl"))
    assert wheel.stat().st_size < 1_000_000
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--no-deps", "--target", str(target), str(wheel)],
                   check=True, capture_output=True)
    probe = r'''
import json, io, sys
from importlib.metadata import entry_points
from wsgiref.util import setup_testing_defaults
from protocol_tracker import assets, exporter, synthetic
from protocol_tracker.db import TrackerDatabase
from protocol_tracker.wsgi import create_app
db = TrackerDatabase(":memory:")
html = exporter.render_offline_html(db)
env = {"REQUEST_METHOD": "GET", "PATH_INFO": "/", "wsgi.input": io.BytesIO()}
setup_testing_defaults(env)
status = []
body = b"".join(create_app(db)(env, lambda s, h: status.append(s)))
_all_eps = entry_points()
eps = [e.value for e in (_all_eps.select(group="zeal.plugins") if hasattr(_all_eps, "select") else _all_eps.get("zeal.plugins", ()))]
print(json.dumps({"web": str(assets.WEB_DIR), "ui_in_export": "ProtocolTracker" in html and "ZealCatalog" in html,
                  "index": status[0].startswith("200") and b"zeal_tracker.js" in body,
                  "docs": len(synthetic.list_synthetic_documents()), "plugin": eps}))
'''
    out = subprocess.run([sys.executable, "-c", probe], cwd=outside, capture_output=True, text=True,
                         env={"PYTHONPATH": str(target), "PATH": "/usr/bin:/bin"})
    assert out.returncode == 0, out.stderr[-800:]
    result = json.loads(out.stdout.strip().splitlines()[-1])
    assert result["web"].startswith(str(target)) and result["web"].endswith("protocol_tracker/web")
    assert result["ui_in_export"] and result["index"] and result["docs"] == 8
    assert "protocol_tracker.zeal_plugin:plugin" in result["plugin"]
