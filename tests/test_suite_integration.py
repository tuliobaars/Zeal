# SPDX-License-Identifier: MIT
"""End-to-end integration tests for the unified Zeal Suite:
- Core Zeal + mounted plugins (/sdtm, /diff, /protocols)
- WSGI bridge (GET/POST/PUT/PATCH/DELETE + SCRIPT_NAME injection)
- Zeal SSO + role mapping into protocol_tracker
- Live SDTM Studio -> Zeal ADaM/Canvas bridge
- Live Zeal ADaM -> Independent QC Diff Workbench bridge
- Unified CLI subcommands (python -m zeal sdtm | diff | protocols)
"""
from __future__ import annotations

import io
import json
import subprocess
import sys

import pytest

import zeal
from zeal import accounts, host, options, plugins, shell, wsgi_bridge


def _call_wsgi(app, method="GET", path="/", *, script_name="", query="", body=b"", headers=None, extra=None):
    hdrs = dict(headers or {})
    env = {
        "REQUEST_METHOD": method,
        "SCRIPT_NAME": script_name,
        "PATH_INFO": path,
        "QUERY_STRING": query,
        "CONTENT_TYPE": hdrs.get("Content-Type", ""),
        "CONTENT_LENGTH": str(len(body)) if body else "",
        "SERVER_NAME": "127.0.0.1",
        "SERVER_PORT": "8765",
        "SERVER_PROTOCOL": "HTTP/1.1",
        "REMOTE_ADDR": "127.0.0.1",
        "HTTP_HOST": "127.0.0.1:8765",
        "wsgi.version": (1, 0),
        "wsgi.url_scheme": "http",
        "wsgi.input": io.BytesIO(body),
        "wsgi.errors": sys.stderr,
        "wsgi.multithread": True,
        "wsgi.multiprocess": False,
        "wsgi.run_once": False,
    }
    for k, v in hdrs.items():
        if k.lower() not in ("content-type", "content-length"):
            env["HTTP_" + k.upper().replace("-", "_")] = v
    if extra:
        env.update(extra)
    box = {}

    def start_response(status, resp_headers, exc_info=None):
        box["status"] = int(status.split(" ", 1)[0])
        box["headers"] = dict(resp_headers)
        return lambda _d: None

    chunks = b"".join(bytes(c) for c in app(env, start_response))
    return box["status"], box["headers"], chunks


def test_all_four_packages_import_cleanly():
    import diff_workbench
    import protocol_tracker
    import zeal_sdtm

    assert zeal.__version__ == "0.9.0"
    assert zeal_sdtm.__version__
    assert diff_workbench.__version__
    assert protocol_tracker.__version__


def test_shell_header_and_index_expose_suite_in_host_mode_only():
    host_hdr = shell.header("host")
    for nav in ('data-nav="sdtm"', 'data-nav="diff"', 'data-nav="protocols"', 'href="/sdtm"', 'href="/diff"', 'href="/protocols"'):
        assert nav in host_hdr, nav

    offline_hdr = shell.header("offline")
    assert 'data-menu="suite"' not in offline_hdr

    host_idx = {x["label"]: x["href"] for x in shell.index("host")}
    assert host_idx["SDTM Studio"] == "/sdtm"
    assert host_idx["Diff Workbench"] == "/diff"
    assert host_idx["Protocols & QC"] == "/protocols"


def test_plugin_host_pages_render_iframe_and_preserve_data_key():
    z = host.Zeal()
    for name in ("sdtm", "diff", "protocols"):
        html_doc = host.plugin_page(name, z)
        assert f'src="/_plugins/{name}/"' in html_doc
        assert 'class="zl-plugin-frame"' in html_doc
        assert 'data-nav="board"' in html_doc


def test_sdtm_plugin_wsgi_and_base_injection():
    H = host.Host()
    app = H.suite.get("sdtm")

    st, hdrs, body = _call_wsgi(app, "GET", "/", script_name="/_plugins/sdtm")
    assert st == 200
    assert b'window.__ZEAL_SDTM_BASE__ = "/_plugins/sdtm"' in body

    st, _, cfg_bytes = _call_wsgi(app, "GET", "/api/config", script_name="/_plugins/sdtm")
    assert st == 200
    cfg = json.loads(cfg_bytes)
    assert len(cfg["registry"]["blocks"]) >= 40


def test_diff_plugin_wsgi_exposes_zeal_active_qc_and_compares():
    H = host.Host()
    app = H.suite.get("diff")

    st, _, html_body = _call_wsgi(app, "GET", "/", script_name="/_plugins/diff")
    assert st == 200
    assert b'window.__ZDW_API_BASE__ = "/_plugins/diff"' in html_body

    st, _, studies_bytes = _call_wsgi(
        app, "GET", "/api/studies", script_name="/_plugins/diff",
        headers={"X-ZDW": "1"}, extra={"zeal.active": H.default, "zeal.trusted": True},
    )
    assert st == 200
    studies = json.loads(studies_bytes)["studies"]
    assert studies[0]["id"] == plugins.ZEAL_ACTIVE_QC_STUDY_ID

    req_body = json.dumps({"study": plugins.ZEAL_ACTIVE_QC_STUDY_ID}).encode("utf-8")
    st, _, cmp_bytes = _call_wsgi(
        app, "POST", "/api/compare", script_name="/_plugins/diff",
        body=req_body, headers={"Content-Type": "application/json", "X-ZDW": "1"},
        extra={"zeal.active": H.default, "zeal.trusted": True},
    )
    assert st == 200
    report = json.loads(cmp_bytes)
    assert report["summary"]["dataset_count"] == 3
    assert report["summary"]["total_cell_diffs"] == 0
    assert report["summary"]["total_added_rows"] == 0
    assert report["summary"]["total_removed_rows"] == 0
    assert report["summary"]["total_values_compared"] > 100000


def test_protocols_plugin_sso_open_and_authenticated(tmp_path, monkeypatch):
    monkeypatch.setenv("ZEAL_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("ZEAL_PBKDF2_ITER", "1000")
    with options.local(state_dir=str(tmp_path)):
        accounts.forget_stores()
        try:
            H = host.Host()
            app = H.suite.get("protocols")

            # Open mode (no Zeal accounts yet): auto-authenticates as local admin -> lead
            st, _, html_body = _call_wsgi(app, "GET", "/", script_name="/_plugins/protocols")
            assert st == 200
            assert b"<!doctype html>" in html_body.lower() or b"<html" in html_body.lower()

            st, _, me_bytes = _call_wsgi(app, "GET", "/api/auth/me", script_name="/_plugins/protocols")
            assert st == 200
            me = json.loads(me_bytes)
            assert me["user"]["username"] == "local"

            # Enable Zeal accounts: unauthenticated fails with 401; Zeal SSO user auto-provisions with mapped role
            s = accounts.store()
            created = accounts.create_user(s, "alice", "programmer", "SecretPass123!", name="Alice Dev")
            u = created[0] if isinstance(created, tuple) else created
            st, _, _ = _call_wsgi(app, "GET", "/api/auth/me", script_name="/_plugins/protocols")
            assert st == 401

            st, _, me_bytes = _call_wsgi(
                app, "GET", "/api/auth/me", script_name="/_plugins/protocols",
                extra={"zeal.user": u},
            )
            assert st == 200
            me2 = json.loads(me_bytes)
            assert me2["user"]["username"] == "alice"
            assert "programmer" in me2["user"]["roles"]
            assert (tmp_path / "protocol_tracker.db").is_file()
        finally:
            accounts.forget_stores()


def test_sdtm_to_zeal_bridge_loads_study_and_derives_adams():
    H = host.Host()
    res = plugins.load_sdtm_into_host(H, H.suite.sdtm_state())
    assert res["ok"] is True
    assert res["key"]
    assert res["url"] == f"/canvas?data={res['key']}"
    assert {"DM", "AE", "EX", "LB"} <= set(res["domains"])
    assert {"ADSL", "ADAE", "ADLB"} <= set(res["adams"])
    assert res["subjects"] > 0

    # Verify Host.zeal(key) resolves the newly loaded study cleanly
    z_loaded, lost = H.zeal(res["key"])
    assert not lost
    assert "ADSL" in z_loaded.adams
    assert "ADAE" in z_loaded.adams


def test_wsgi_bridge_helper_streams_headers_and_body():
    class FakeHandler:
        path = "/_plugins/sdtm/api/health?foo=1"
        headers = {"Host": "127.0.0.1:8765"}
        client_address = ("127.0.0.1", 50000)
        protocol_version = "HTTP/1.1"
        server = None

        def __init__(self):
            self.code = None
            self.resp_headers = []
            self.wfile = io.BytesIO()

        def send_response(self, code):
            self.code = code

        def send_header(self, k, v):
            self.resp_headers.append((k, v))

        def end_headers(self):
            pass

    def simple_app(env, start_response):
        assert env["SCRIPT_NAME"] == "/_plugins/demo"
        assert env["PATH_INFO"] == "/ping"
        assert env["QUERY_STRING"] == "foo=1"
        start_response("200 OK", [("Content-Type", "application/json")])
        return [b'{"pong":true}']

    fh = FakeHandler()
    wsgi_bridge.run_wsgi(fh, simple_app, method="GET", script_name="/_plugins/demo", path_info="/ping")
    assert fh.code == 200
    assert fh.wfile.getvalue() == b'{"pong":true}'


@pytest.mark.parametrize("subcmd", ["sdtm", "diff", "protocols"])
def test_unified_cli_subcommands_help(subcmd):
    proc = subprocess.run(
        [sys.executable, "-m", "zeal", subcmd, "--help"],
        capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    assert "usage" in (proc.stdout + proc.stderr).lower()
