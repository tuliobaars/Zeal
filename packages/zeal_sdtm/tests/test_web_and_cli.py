# SPDX-License-Identifier: MIT
"""Tests for offline web assets, local HTTP server, static HTML export, and CLI."""
from __future__ import annotations

import io
import json
import re

from zeal_sdtm import blocks, cli, graph, server


def test_web_assets_are_present_and_100_percent_offline():
    web = blocks.WEB_DIR
    required = [
        "index.html",
        "zeal_tokens.css",
        "zeal_base.css",
        "zeal_shell.css",
        "zeal_canvas.css",
        "zeal_board.css",
        "zeal_icons.json",
        "zeal_host_bridge.js",
        "zeal_board.js",
    ]
    for fname in required:
        p = web / fname
        assert p.is_file(), f"missing web asset {fname}"
        txt = p.read_text(encoding="utf-8")
        assert not re.search(r"https?://", txt), f"external URL found in {fname}"
        assert "@font-face" not in txt, f"@font-face rule found in {fname}"


def test_runtime_state_and_offline_html_bundle():
    state = server.RuntimeState()
    cfg = state.config_payload()
    assert cfg["registry"]["zeal"]["schema"] == "zeal-registry/1"
    tpl_ids = [t["id"] for t in cfg["templates"]]
    assert "ZEAL_SDTM_STUDY" in tpl_ids and "ZEAL_ADSL" in tpl_ids

    preview = state.sdtm_preview_payload(limit=5)
    assert preview["DM"]["total"] == 24 and len(preview["DM"]["rows"]) == 5
    assert preview["AE"]["total"] > 0 and len(preview["AE"]["rows"]) == 5

    run_res = state.run_payload({"graph": graph.sdtm_study_graph(), "rev": 2, "preview": ["n4", "n6"], "rows": 10})
    assert run_res["rev"] == 2
    assert all(v["state"] == "ok" for v in run_res["nodes"].values())
    assert "n4" in run_res["zeal"]["previews"] and "n6" in run_res["zeal"]["previews"]

    csv_bytes, ctype, fname = state.export_payload({"graph": graph.sdtm_study_graph(), "node": "n4", "format": "csv", "name": "dm"})
    assert ctype.startswith("text/csv") and fname == "dm.csv" and b"USUBJID" in csv_bytes
    json_bytes, jtype, jname = state.export_payload({"graph": graph.sdtm_study_graph(), "node": "n6", "format": "json", "name": "ae"})
    assert jtype.startswith("application/json") and jname == "ae.json" and len(json.loads(json_bytes)) > 0

    offline_html = server.build_offline_html()
    assert "<!doctype html>" in offline_html
    assert "__ZEAL_OFFLINE_SNAPSHOT__" in offline_html
    assert "--zl-accent: #91E0B7" in offline_html
    assert "ZealBoard" in offline_html
    assert not re.search(r"https?://", offline_html)


def _invoke_handler(handler_cls, method: str, path: str, body: bytes = b"") -> tuple[int, dict[str, str], bytes]:
    raw_req = (
        f"{method} {path} HTTP/1.1\r\n"
        f"Host: localhost\r\n"
        f"Content-Length: {len(body)}\r\n"
        f"Content-Type: application/json\r\n"
        f"\r\n"
    ).encode("utf-8") + body

    class _FakeSocket:
        def __init__(self, data: bytes) -> None:
            self._r = io.BytesIO(data)
            self._w = io.BytesIO()

        def makefile(self, mode: str, *_args, **_kwargs):
            return self._r if "r" in mode else self._w

        def sendall(self, data: bytes) -> None:
            self._w.write(data)

    sock = _FakeSocket(raw_req)
    handler_cls(sock, ("127.0.0.1", 0), None)
    raw_resp = sock._w.getvalue()
    head, _, payload = raw_resp.partition(b"\r\n\r\n")
    lines = head.decode("utf-8").split("\r\n")
    status_code = int(lines[0].split(" ", 2)[1])
    headers = {}
    for ln in lines[1:]:
        if ":" in ln:
            k, v = ln.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return status_code, headers, payload


def test_http_handler_endpoints():
    state = server.RuntimeState()
    handler_cls = server.make_handler(state)

    code, _, body = _invoke_handler(handler_cls, "GET", "/")
    assert code == 200 and b"zl-board" in body

    code, _, body = _invoke_handler(handler_cls, "GET", "/api/config")
    cfg = json.loads(body.decode("utf-8"))
    assert code == 200 and len(cfg["templates"]) >= 4

    code, _, body = _invoke_handler(handler_cls, "GET", "/api/sdtm/preview")
    pv = json.loads(body.decode("utf-8"))
    assert code == 200 and pv["DM"]["total"] == 24 and pv["AE"]["total"] > 0

    code, _, body = _invoke_handler(handler_cls, "GET", "/static/zeal_tokens.css")
    assert code == 200 and b"#91E0B7" in body

    # Path traversal blocked
    code, _, _ = _invoke_handler(handler_cls, "GET", "/static/../pyproject.toml")
    assert code == 404

    run_body = json.dumps({"graph": graph.sdtm_study_graph(), "rev": 1, "preview": ["n6"]}).encode("utf-8")
    code, _, body = _invoke_handler(handler_cls, "POST", "/api/run", run_body)
    res = json.loads(body.decode("utf-8"))
    assert code == 200 and res["nodes"]["n6"]["state"] == "ok" and "n6" in res["zeal"]["previews"]

    exp_body = json.dumps({"graph": graph.sdtm_study_graph(), "node": "n4", "format": "csv", "name": "dm"}).encode("utf-8")
    code, hdrs, body = _invoke_handler(handler_cls, "POST", "/api/export", exp_body)
    assert code == 200 and "text/csv" in hdrs["content-type"] and b"USUBJID" in body

    code, _, _ = _invoke_handler(handler_cls, "GET", "/unknown")
    assert code == 404


def test_cli_subcommands(tmp_path, capsys):
    assert cli.main(["generate-fixtures", "--output", str(tmp_path / "edc"), "--subjects", "10", "--seed", "12"]) == 0
    gen_out = json.loads(capsys.readouterr().out)
    assert gen_out["files"]["raw_dm.csv"]["rows"] == 10

    assert cli.main(["map-sdtm", "--input", str(tmp_path / "edc"), "--output", str(tmp_path / "sdtm")]) == 0
    map_out = json.loads(capsys.readouterr().out)
    assert map_out["status"] == "ok" and map_out["domains"]["DM"]["rows"] == 10
    assert (tmp_path / "sdtm" / "dm.csv").is_file() and (tmp_path / "sdtm" / "ae.csv").is_file()

    assert cli.main(["run", "sdtm_study", "--output", str(tmp_path / "ae_out.csv")]) == 0
    run_out = json.loads(capsys.readouterr().out)
    assert run_out["ok"] is True and run_out["rows"] > 0

    assert cli.main(["compile", "sdtm_study", "--output", str(tmp_path / "pipe.py")]) == 0
    assert "from zeal_sdtm import sdtm" in (tmp_path / "pipe.py").read_text(encoding="utf-8")

    assert cli.main(["export-web", "--output", str(tmp_path / "offline.html")]) == 0
    exp_out = json.loads(capsys.readouterr().out)
    assert exp_out["status"] == "ok" and (tmp_path / "offline.html").is_file()
