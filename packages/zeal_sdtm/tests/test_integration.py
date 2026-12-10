# SPDX-License-Identifier: MIT
"""Integration with the main Zeal program: every payload follows the Zeal protocol (schema/),
the plugin manifest and entry point, and the API mounted as a WSGI app."""
from __future__ import annotations

import copy
import io
import json
import threading
try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib
import urllib.error
import urllib.request
from wsgiref.simple_server import WSGIRequestHandler, make_server
from wsgiref.util import setup_testing_defaults

import pytest

from zeal_sdtm import blocks, graph, integration, protocol, server
from zeal_sdtm.blocks import REPO_ROOT

REGISTRY = blocks.registry_client()


# ---- the validator -------------------------------------------------------------------------------

def test_validator_keywords():
    assert protocol.validate({"version": 1, "nodes": []}, "zeal-graph") == []
    bad = {"version": 2, "nodes": [{"id": "x1", "type": "call"}]}
    problems = protocol.validate(bad, "zeal-graph")
    assert "$.version: must be 1, not 2" in problems
    assert any("x1" in p and "does not match" in p for p in problems)          # pattern via $ref
    assert any("missing 'fn'" in p for p in problems)                          # if / then
    arg_both = {"version": 1, "nodes": [{"id": "n1", "type": "call", "fn": "f", "args": [{"name": "a", "value": "1", "ref": "n2"}]}]}
    assert any("oneOf" in p for p in protocol.validate(arg_both, "zeal-graph"))
    assert any("expected array" in p for p in protocol.validate({"version": 1, "nodes": {}}, "zeal-graph"))
    with pytest.raises(protocol.ProtocolError, match="unknown schema"):
        protocol.schema("zeal-nope")
    with pytest.raises(protocol.ProtocolError, match="not a valid zeal-graph"):
        protocol.check(bad, "zeal-graph")


def test_validator_agrees_with_jsonschema():
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    docs = {f"{n}.schema.json": protocol.schema(n) for n in protocol.SCHEMAS}
    reg = referencing.Registry().with_resources(
        [(k, referencing.Resource.from_contents(v, default_specification=referencing.jsonschema.DRAFT202012)) for k, v in docs.items()])
    broken = copy.deepcopy(REGISTRY)
    broken["blocks"][0]["cat"] = "nope"
    broken["blocks"][1]["zeal"]["dataset"] = ["adsl"]
    broken["blocks"][2]["zeal"]["reads"] = [{"arg": "data", "domain": "DM", "vars": ["TOO_LONG_NAME"]}]
    for name, doc in (("zeal-registry", REGISTRY), ("zeal-registry", broken),
                      ("zeal-graph", graph.raw_tlg_graph()), ("zeal-graph", {"version": 3, "nodes": [{}]})):
        v = jsonschema.Draft202012Validator(docs[f"{name}.schema.json"], registry=reg)
        assert len(list(v.iter_errors(doc))) == 0 if not protocol.validate(doc, name) else list(v.iter_errors(doc))


# ---- the payloads --------------------------------------------------------------------------------

def test_registry_follows_the_protocol():
    assert protocol.validate(REGISTRY, "zeal-registry") == []
    assert integration.registry() == REGISTRY
    cats = {b["cat"] for b in REGISTRY["blocks"]}
    assert cats == {"sdtm", "adam", "analyze"} and {c["id"] for c in REGISTRY["categories"]} == cats
    for b in REGISTRY["blocks"]:
        assert protocol.validate(b, "zeal-block") == [], b["fn"]


def test_schema_extension_only_widens():
    """Narrowed back to the original protocol, the ADaM blocks (Zeal's own kind) still validate: the
    extension adds SDTM and TLG without changing what was valid before."""
    strict = copy.deepcopy(protocol.schema("zeal-block"))
    strict["properties"]["cat"]["enum"].remove("sdtm")
    z = strict["$defs"]["zeal"]["properties"]
    z["dataset"]["items"]["pattern"] = "^AD[A-Z0-9]{1,6}$"
    z["reads"]["items"]["properties"]["domain"]["pattern"] = "^((SUPP)?[A-Z]{2}|AD[A-Z0-9]{1,6})$"
    for k in ("if", "then", "else"):
        del z["reads"]["items"][k]
    z["reads"]["items"]["properties"]["vars"]["items"] = {"type": "string", "pattern": "^[A-Z][A-Z0-9]{0,7}$"}
    adam_blocks = [b for b in REGISTRY["blocks"] if b["cat"] == "adam"]
    assert len(adam_blocks) >= 20
    for b in adam_blocks:
        assert protocol._errors(b, strict, strict, "$") == [], b["fn"]
    sdtm_block = next(b for b in REGISTRY["blocks"] if b["fn"] == "sdtm.dm_from_raw")
    assert protocol._errors(sdtm_block, strict, strict, "$")  # what needed the extension


@pytest.mark.parametrize("change,problem", [
    (lambda b: b.update(cat="tables"), "is not one of"),
    (lambda b: b["zeal"].update(dataset=["TDEMOG"]), "does not match"),
    (lambda b: b["zeal"].update(reads=[{"arg": "data", "domain": "RAW_DM", "vars": ["study_id"]}]), "does not match"),
    (lambda b: b["zeal"].update(reads=[{"arg": "data", "domain": "DM", "vars": ["STUDY_ID"]}]), "does not match"),
    (lambda b: b["zeal"].update(derives=["TOOLONGNAME"]), "matches 0 of oneOf"),
    (lambda b: b.update(extra=1), "unexpected key 'extra'"),
])
def test_the_extension_still_rejects(change, problem):
    b = copy.deepcopy(next(x for x in REGISTRY["blocks"] if x["fn"] == "tlg.demographics"))
    change(b)
    assert any(problem in p for p in protocol.validate(b, "zeal-block"))


def test_templates_and_run_statuses_follow_the_protocol():
    assert integration.check_all() == {}
    ids = [t["id"] for t in integration.templates()]
    assert "ZEAL_RAW_TLG" in ids
    status = integration.run(graph.sdtm_study_graph(), rev=4)
    assert status["rev"] == 4 and {s["state"] for s in status["nodes"].values()} == {"ok"}
    with pytest.raises(protocol.ProtocolError):
        integration.run({"version": 1, "nodes": [{"id": "bad id", "type": "call"}]})
    failing = integration.run({"version": 1, "nodes": [{"id": "n1", "type": "call", "fn": "sdtm.nope", "args": []}]})
    assert failing["nodes"]["n1"]["state"] == "error"  # errors are valid statuses too


def test_server_payloads_follow_the_protocol():
    state = server.RuntimeState()
    cfg = state.config_payload()
    assert protocol.validate(cfg["registry"], "zeal-registry") == []
    run = state.run_payload({"graph": graph.raw_tlg_graph(), "rev": 2, "preview": ["n52"], "code": ["r"]})
    assert protocol.validate(run, "zeal-status") == []


# ---- manifest and entry point --------------------------------------------------------------------

def test_manifest():
    m = integration.manifest()
    assert m["id"] == "zeal-sdtm" and m["runtime"] == "python"
    assert m["protocol"] == {"graph": 1, "registry": "zeal-registry/1", "status": "zeal-status/1",
                             "schemas": [f"schema/{n}.schema.json" for n in protocol.SCHEMAS]}
    assert m["blocks"] == [b["fn"] for b in REGISTRY["blocks"]]
    assert {"tlg.demographics", "tlg.ae_incidence", "sdtm.derive_seq", "sdtm.derive_dy"} <= set(m["blocks"])
    assert m["study_template"] == "ZEAL_RAW_TLG"
    for path in m["protocol"]["schemas"] + [m["web"]["index"], m["web"]["static_index"]]:
        assert (REPO_ROOT / path).is_file(), path
    for ref in m["entry_points"].values():
        mod, fn = ref.split(":")
        assert callable(getattr(__import__(mod, fromlist=[fn]), fn))
    state = server.RuntimeState()
    for path in m["http"]["GET"]:
        if "<" in path:
            path = path.replace("<asset>", "zeal_board.js")
        assert server.dispatch(state, "GET", path).status == 200, path


def test_entry_point_is_declared():
    py = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert py["project"]["entry-points"]["zeal.plugins"] == {"sdtm": "zeal_sdtm.integration:manifest"}
    assert py["project"]["dependencies"] == []  # standard library only


def test_cli_manifest(capsys, tmp_path):
    from zeal_sdtm import cli

    assert cli.main(["manifest", "--check", "--quick", "--output", str(tmp_path / "m.json")]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["protocol_check"] == {"ok": True, "problems": {}}
    assert json.loads((tmp_path / "m.json").read_text())["id"] == "zeal-sdtm"


# ---- WSGI ------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def app():
    return server.wsgi_app(server.RuntimeState())


def _call(app, method, path, body=b"", query=""):
    env: dict = {}
    setup_testing_defaults(env)
    env.update(REQUEST_METHOD=method, PATH_INFO=path, QUERY_STRING=query, CONTENT_LENGTH=str(len(body)),
               **{"wsgi.input": io.BytesIO(body)})
    seen = {}

    def start_response(status, headers):
        seen["status"], seen["headers"] = status, dict(headers)

    data = b"".join(app(env, start_response))
    return seen["status"], seen["headers"], data


def test_wsgi_app(app):
    status, headers, body = _call(app, "GET", "/api/config")
    assert status == "200 OK" and headers["Content-Type"].startswith("application/json")
    assert json.loads(body)["study_template"] == "ZEAL_RAW_TLG"
    status, _, body = _call(app, "GET", "/api/sdtm/preview", query="domains=EX,LB")
    assert status == "200 OK" and set(json.loads(body)) == {"EX", "LB"}
    req = json.dumps({"graph": graph.sdtm_full_graph(), "rev": 9}).encode()
    status, _, body = _call(app, "POST", "/api/run", req)
    st = json.loads(body)
    assert status == "200 OK" and st["rev"] == 9 and protocol.validate(st, "zeal-status") == []
    status, headers, body = _call(app, "HEAD", "/")
    assert status == "200 OK" and body == b"" and int(headers["Content-Length"]) > 1000
    assert _call(app, "POST", "/api/run", b"{nope")[0] == "400 Bad Request"
    assert _call(app, "GET", "/api/nope")[0] == "404 Not Found"
    assert _call(app, "DELETE", "/api/config")[0] == "405 Method Not Allowed"
    assert _call(app, "GET", "/static/../pyproject.toml")[0] == "404 Not Found"


def test_wsgi_app_in_a_real_server():
    """Mounted in the standard library's WSGI server on an ephemeral port, as a host program would."""

    class Quiet(WSGIRequestHandler):
        def log_message(self, *args):
            pass

    httpd = make_server("127.0.0.1", 0, server.wsgi_app(server.RuntimeState()), handler_class=Quiet)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        with urllib.request.urlopen(base + "/api/tlg") as r:
            tl = json.loads(r.read())
        assert [t["id"] for t in tl["tables"]] == ["T_DEMOG", "T_AE"]
        with urllib.request.urlopen(base + "/api/conformance") as r:
            assert json.loads(r.read())["summary"]["ok"] is True
        with urllib.request.urlopen(base + "/web/index.html") as r:
            assert b"/static/zeal_board.js" in r.read()
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(urllib.request.Request(base + "/api/run", data=b"[1]", method="POST"))
        assert e.value.code == 400
    finally:
        httpd.shutdown()
        httpd.server_close()
