# SPDX-License-Identifier: MIT
"""The canvas pages, the study views (SDTM preview, conformance, tables) and the offline bundle:
the bundle answers every request the server answers, with the same content (parity)."""
from __future__ import annotations

import inspect
import json
import re
import shutil
import subprocess

import pytest

from zeal_sdtm import blocks, graph, server
from zeal_sdtm.blocks import INDEX_HTML, REPO_ROOT, WEB_DIR

HEADER_BUTTONS = ("zl-sdtm-preview-btn", "zl-conformance-btn", "zl-tlg-btn", "zl-theme-toggle")


@pytest.fixture(scope="module")
def state():
    return server.RuntimeState()


@pytest.fixture(scope="module")
def bundle():
    html = server.build_offline_html()
    m = re.search(r"window\.__ZEAL_OFFLINE_SNAPSHOT__ = (.*?);</script>", html, re.S)
    return html, json.loads(m.group(1).replace("<\\/", "</"))


def _get(state, path):
    r = server.dispatch(state, "GET", path)
    assert r.status == 200, (path, r.body[:200])
    return json.loads(r.body)


def _norm(x):
    if isinstance(x, dict):
        return {k: _norm(v) for k, v in x.items() if k not in ("ms", "cached", "seconds")}
    if isinstance(x, list):
        return [_norm(v) for v in x]
    return x


# ---- pages ---------------------------------------------------------------------------------------

def test_root_and_static_index_pages_stay_in_sync():
    root = INDEX_HTML.read_text(encoding="utf-8")
    static = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    assert INDEX_HTML.parent == REPO_ROOT
    assert static == root.replace('href="web/', 'href="/static/').replace('src="web/', 'src="/static/')
    for page, prefix in ((root, "web/"), (static, "/static/")):
        assert not re.search(r"https?://", page) and "@font-face" not in page
        assets = re.findall(r'(?:href|src)="([^"]+)"', page)
        assert len(assets) == 7
        for a in assets:
            assert a.startswith(prefix) and (WEB_DIR / a[len(prefix):]).is_file(), a
        for b in HEADER_BUTTONS:
            assert f'id="{b}"' in page


def test_javascript_parses():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is not installed")
    for js in sorted(WEB_DIR.glob("*.js")):
        proc = subprocess.run([node, "--check", str(js)], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr


def test_editors_show_the_real_defaults():
    """The board's editors cannot see Python defaults: a bool / choice argument whose default is not
    empty must be written by the block's insert (else the editor shows it off / unset)."""
    for fn, b in blocks.all_blocks().items():
        sig = inspect.signature(b.impl).parameters
        inserted = {i["name"] for i in b.spec.get("insert", [])}
        for a in b.spec["args"]:
            d = sig[a["name"]].default
            if a["editor"] in ("bool", "choice") and d not in (inspect.Parameter.empty, None, False):
                assert a["name"] in inserted, f"{fn}: {a['name']} defaults to {d!r}"


# ---- views ---------------------------------------------------------------------------------------

def test_config_lists_the_views(state):
    cfg = _get(state, "/api/config")
    assert [v["id"] for v in cfg["views"]] == ["sdtm", "conformance", "tlg"]
    assert cfg["study_template"] == "ZEAL_RAW_TLG"
    assert [d["id"] for d in cfg["sdtm"]][:5] == ["DM", "SUPPDM", "AE", "EX", "LB"]
    assert cfg["data_errors"] == {}


def test_sdtm_preview_view(state):
    assert set(_get(state, "/api/sdtm/preview")) == {"DM", "AE"}
    pv = _get(state, "/api/sdtm/preview?domains=ex,LB")
    assert list(pv) == ["EX", "LB"] and pv["LB"]["total"] == 267 and len(pv["LB"]["rows"]) == 25
    cols = [c["n"] for c in pv["LB"]["columns"]]
    assert {"LBSEQ", "LBDY"} <= set(cols)
    assert all(r[cols.index("LBSEQ")] is not None for r in pv["LB"]["rows"])
    assert len(_get(state, "/api/sdtm/preview?domains=all")) == 20
    r = server.dispatch(state, "GET", "/api/sdtm/preview?domains=XX")
    assert r.status == 404 and "no mapped SDTM domain: XX" in json.loads(r.body)["error"]


def test_conformance_view(state):
    c = _get(state, "/api/conformance")
    assert c["available"] and c["summary"]["ok"] and c["summary"]["warnings"] == 3
    assert c["findings_total"] == len(c["findings"]) == 3
    assert len(c["rules"]) == 34 and {r["severity"] for r in c["rules"]} == {"ERROR", "WARNING"}
    assert c["rule_errors"] == {} and c["input_problems"] == []


def test_tlg_view(state):
    t = _get(state, "/api/tlg")
    assert t["available"] and t["template"] == "ZEAL_RAW_TLG"
    assert [x["id"] for x in t["tables"]] == ["T_DEMOG", "T_AE"]
    assert t["pipeline"]["compiled_python_matches_runner"] is True and t["pipeline"]["failed"] == {}
    ae = t["tables"][1]
    assert ae["header"][0] == "System organ class / Preferred term" and ae["rows"][1]["cells"][0] == "Subjects with at least one TEAE"
    assert [r["indent"] for r in ae["rows"]][:4] == [0, 0, 0, 1]


def test_views_without_raw_edc(tmp_path):
    st = server.RuntimeState(raw_edc_dir=tmp_path / "missing")
    for path in ("/api/conformance", "/api/tlg"):
        v = _get(st, path)
        assert v["available"] is False and "Raw EDC folder not found" in v["error"]
    assert "RAW_EDC" in _get(st, "/api/config")["data_errors"]


def test_views_report_an_internal_failure(monkeypatch):
    from zeal_sdtm import e2e

    st = server.RuntimeState()
    monkeypatch.setattr(e2e, "run_study", lambda raw: 1 / 0)
    v = _get(st, "/api/tlg")
    assert v == {"available": False, "error": "ZeroDivisionError: division by zero"}
    assert _get(st, "/api/conformance")["available"] is False


# ---- the offline bundle --------------------------------------------------------------------------

def test_bundle_is_the_index_page_with_everything_inlined(bundle):
    html, snap = bundle
    assert html.startswith("<!doctype html>") and "STUDY-001 &middot; Offline bundle" in html
    for b in HEADER_BUTTONS:
        assert f'id="{b}"' in html
    assert not re.search(r"https?://", html) and "@font-face" not in html
    assert '<link rel="stylesheet"' not in html and "<script src=" not in html
    for f in server.CSS_FILES + server.JS_FILES:
        assert (WEB_DIR / f).read_text(encoding="utf-8") in html, f
    assert set(snap) == {"config", "runs", "blobs", "schemas", "sdtm_preview", "views"}
    assert len(html.encode("utf-8")) < 8_000_000  # well under the 10 MB per-file budget


def test_bundle_answers_like_the_server(bundle, state):
    _, snap = bundle
    assert snap["views"]["conformance"] == _get(state, "/api/conformance")
    assert snap["views"]["tlg"] == _get(state, "/api/tlg")
    for dom, pv in snap["sdtm_preview"].items():
        assert pv == _get(state, f"/api/sdtm/preview?domains={dom}")[dom], dom
    cfg = _get(state, "/api/config")
    assert snap["config"] == dict(cfg, study={"id": "STUDY-001", "mode": "Offline bundle"})


def test_bundle_runs_unpack_to_the_server_runs(bundle):
    _, snap = bundle
    fresh = server.RuntimeState()
    assert set(snap["runs"]) == {t["id"] for t in graph.templates_catalog()}
    for t in snap["config"]["templates"]:
        got = server.unpack_run(snap, snap["runs"][t["id"]])
        want = json.loads(json.dumps(server.template_run(fresh, t["graph"])))
        assert _norm(got) == _norm(want), t["id"]
        assert {s["state"] for s in got["nodes"].values()} == {"ok"}, t["id"]


def test_packing_deduplicates(bundle):
    _, snap = bundle
    runs = snap["runs"]
    refs = [p["$blob"] for r in runs.values() for p in r["zeal"]["previews"].values()]
    assert len(set(refs)) < len(refs)  # previews shared across templates are stored once
    assert all(isinstance(r["code_python"], dict) and r["code_python"]["$blob"] in snap["blobs"] for r in runs.values())
    assert all(r["code"] == r["code_python"] for r in runs.values())
