# SPDX-License-Identifier: MIT
"""Zeal's host: the pages, the API the board uses, the Shiny stand-in the
canvas uses, and its limits (no path outside its folders, JSON only,
bounded bodies, nothing evaluated)."""
import json
import socket
import threading
import urllib.error
import urllib.request

import pytest

from zeal import host, pipelines, schema


@pytest.fixture(scope="module")
def server():
    httpd = host.serve("127.0.0.1", 0)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def get(url):
    with urllib.request.urlopen(url) as r:
        return r.status, r.headers, r.read()


def post(url, body, raw=None):
    data = raw if raw is not None else json.dumps(body).encode()
    req = urllib.request.Request(url, data, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def raw_get(base, path):
    """A request line sent as is (urllib would normalise ../)."""
    port = int(base.rsplit(":", 1)[1])
    with socket.create_connection(("127.0.0.1", port)) as s:
        s.sendall(f"GET {path} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n".encode())
        data = b""
        while chunk := s.recv(65536):
            data += chunk
    return int(data.split(b" ", 2)[1])


def test_pages(server):
    st, h, body = get(server + "/")
    assert st == 200 and "text/html" in h["Content-Type"]
    html = body.decode()
    assert 'id="zl-board"' in html and "zeal_board.js" in html and 'class="zl-logo"' in html
    st, _, body = get(server + "/canvas")
    html = body.decode()
    assert 'class="bk-app"' in html and "zeal_editor.js" in html and "zeal_shiny.js" in html
    cfg = json.loads(html.split('class="bk-config">', 1)[1].split("</script>", 1)[0])
    assert cfg["code"]["button"] == "Show Python"
    assert {t["id"] for t in cfg["templates"]} >= {"ZEAL_STUDY", "ZEAL_ADSL", "ZEAL_ADAE"}
    assert schema.errors("zeal-registry", cfg["registry"]) == []


def test_config(server):
    _, _, body = get(server + "/api/config")
    c = json.loads(body)
    assert schema.errors("zeal-registry", c["registry"]) == []
    assert [s["id"] for s in c["registry"]["zeal"]["stages"]][0] == "source"
    sdtm = {"DM", "SUPPDM", "EX", "DS", "AE", "VS", "LB"}  # LB: round 7 (ADLB)
    adams = {"ADSL", "ADAE", "ADTTE", "ADRS", "ADLB", "ADLBPCA", "ADVS", "ADEG", "ADQS", "ADCM", "ADEX", "ADAETTE"}
    assert {d["name"] for d in c["datasets"]} == sdtm | adams
    assert c["study"] == {"id": "ZEAL-001", "subjects": 400, "screened": 420, "cutoff": "2025-06-30"}
    for t in c["templates"]:
        assert schema.errors("zeal-graph", t["graph"]) == []


def test_run_and_cache(server):
    g = pipelines.study_graph()
    st, s = post(server + "/api/run", {"graph": g, "rev": 7, "preview": ["n17"]})
    assert st == 200 and s["rev"] == 7
    assert all(x["state"] == "ok" for x in s["nodes"].values())
    assert schema.errors("zeal-status", s) == []
    pv = s["zeal"]["previews"]["n17"]
    assert pv["total"] == 400 and len(pv["rows"]) == 50 and pv["columns"][0] == {"n": "STUDYID", "l": "Study Identifier"}
    trt = next(n["id"] for n in g["nodes"] if n.get("fn") == "adam.derive_trt_dates")
    info = s["zeal"]["blocks"][trt]
    assert [a["name"] for a in info["adds"]] == ["TRTSDTM", "TRTSTMF", "TRTSDT", "TRTEDTM", "TRTETMF", "TRTEDT", "TRTDURD"]
    assert info["rows_in"] == 400
    # a second run: every block from the cache
    _, s2 = post(server + "/api/run", {"graph": g, "rev": 8})
    assert all(x.get("cached") for x in s2["nodes"].values() if x["state"] == "ok")


def test_needs_are_traced(server):
    g = pipelines.adsl_graph()
    _, s = post(server + "/api/run", {"graph": g})
    flags = next(n["id"] for n in g["nodes"] if n.get("fn") == "adam.derive_pop_flags")
    trt = next(n["id"] for n in g["nodes"] if n.get("fn") == "adam.derive_trt_dates")
    needs = {x["name"]: x for x in s["zeal"]["blocks"][flags]["needs"]}
    assert needs["TRTSDT"] == {"name": "TRTSDT", "from": trt, "ok": True}


def test_export_csv(server):
    g = pipelines.adsl_graph()
    req = urllib.request.Request(server + "/api/export", json.dumps({"graph": g, "node": g["result"], "name": "adsl"}).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        text = r.read().decode()
        assert 'filename="adsl.csv"' in r.headers["Content-Disposition"]
    lines = text.strip().split("\n")
    assert len(lines) == 401 and lines[0].startswith("STUDYID,USUBJID,SUBJID")


def test_shiny_stand_in(server):
    _, r = post(server + "/shiny/input", {"name": "zc-ready", "value": 1})
    assert r["messages"][0]["type"] == "zeal-data" and r["messages"][0]["message"]["ns"] == "zc-"
    _, r = post(server + "/shiny/input", {"name": "zc-template", "value": "ZEAL_ADAE"})
    m = r["messages"][0]
    assert m["type"] == "zeal-graph" and m["message"]["graph"]["template"] == "ZEAL_ADAE"
    g = dict(pipelines.adsl_graph(), rev=3)
    _, r = post(server + "/shiny/input", {"name": "zc-graph", "value": json.dumps(g)})
    m = r["messages"][0]
    assert m["type"] == "zeal-status" and m["message"]["rev"] == 3 and "zeal" not in m["message"]
    assert "from zeal import adam" in m["message"]["code_python"]
    assert "library(dplyr)" in m["message"]["code"]  # the canvas's R card: the same rules, in R
    _, r = post(server + "/shiny/input", {"name": "zc-show_code", "value": 1})
    assert r["messages"] == [{"type": "zeal-code", "message": {"ns": "zc-"}}]
    _, r = post(server + "/shiny/input", {"name": "zc-deck", "value": True})
    d = r["messages"][0]
    assert d["type"] == "zeal-deck" and [c["id"] for c in d["message"]["cards"]] == ["r1", "r2", "sas", "python"]
    assert "from zeal import adam" in d["message"]["cards"][3]["code"]


def test_tlg_templates_on_the_canvas(server):
    """A TLG Catalog template on the canvas: its graph, every block run by Zeal
    (no R), the result pane (HTML of the table) and a block's preview."""
    _, r = post(server + "/shiny/input", {"name": "zc-template", "value": "AET02"})
    g = r["messages"][0]["message"]["graph"]
    assert g["template"] == "AET02"
    _, r = post(server + "/shiny/input", {"name": "zc-graph", "value": json.dumps(dict(g, rev=1))})
    st, out = r["messages"][0]["message"], r["messages"][1]
    assert all(s["state"] == "ok" for s in st["nodes"].values())
    assert st["nodes"][st["result"]]["kind"] == "table"
    assert out["type"] == "zeal-output" and out["message"]["id"] == "result"
    assert '<table class="zeal-rtable">' in out["message"]["html"] and "Body System or Organ Class" in out["message"]["html"]
    assert "z.build_table(" in st["code_python"] and "from zeal.tlg import api as z" in st["code_python"]
    assert "result <- build_table(lyt, df = adae, alt_counts_df = adsl)" in st["code"]
    _, r = post(server + "/shiny/input", {"name": "zc-selected", "value": "n3"})
    p = r["messages"][0]["message"]
    assert p["id"] == "preview" and p["kind"] == "data" and '<div class="zeal-df">' in p["html"]
    # a graph template and a cardinal one
    _, r = post(server + "/shiny/input", {"name": "zc-template", "value": "KMG01"})
    _, r = post(server + "/shiny/input", {"name": "zc-graph", "value": json.dumps(r["messages"][0]["message"]["graph"])})
    assert "<svg" in r["messages"][1]["message"]["html"]
    _, r = post(server + "/shiny/input", {"name": "zc-template", "value": "FDA Table 2"})
    _, r = post(server + "/shiny/input", {"name": "zc-graph", "value": json.dumps(r["messages"][0]["message"]["graph"])})
    assert '<table class="zeal-gt">' in r["messages"][1]["message"]["html"]


def test_r_code_pasted_into_the_canvas(server):
    code = 'adsl <- ADSL %>% filter(SAFFL == "Y")\nresult <- adsl %>% count(ARM)'
    _, r = post(server + "/shiny/input", {"name": "zc-code", "value": json.dumps({"code": code, "mode": "replace"})})
    g = r["messages"][0]["message"]["graph"]
    assert [n.get("fn") for n in g["nodes"] if n["type"] == "call"] == ["filter", "count"]
    _, r = post(server + "/shiny/input", {"name": "zc-code", "value": json.dumps({"code": "x <- (", "mode": "replace"})})
    assert r["messages"][0]["type"] == "zeal-code-error"


def test_the_studys_own_adams(server, tmp_path):
    """The Data dialog: files (base64) or a folder; a dry run reports, then the
    page gets a key (?data=...) whose data are the study's own; the canvas
    runs on them; the app's own data are untouched."""
    import base64
    from zeal.tlg import data, io
    s = data.study()
    adsl = s["ADSL"][s["ADSL"]["ARM"] != "B: Placebo"].reset_index(drop=True)
    adsl.attrs = dict(s["ADSL"].attrs)
    io.write_parquet(adsl, tmp_path / "adsl.parquet")
    (tmp_path / "notes.md").write_text("not data")
    (tmp_path / "bad.csv").write_text("A,B\n1,2\n")
    files = [{"name": f.name, "data": base64.b64encode(f.read_bytes()).decode()} for f in tmp_path.iterdir()]
    st, r = post(server + "/api/data/files", {"files": files, "dry": True})
    rep = {x["file"]: x for x in r["report"]}
    assert rep["adsl.parquet"]["ok"] and rep["adsl.parquet"]["rows"] == len(adsl) and rep["adsl.parquet"]["labels"] > 40
    assert not rep["bad.csv"]["ok"] and "not a format" in rep["notes.md"]["error"]
    st, info = post(server + "/api/data/path", {"path": str(tmp_path)})
    assert info["source"]["kind"] == "files" and info["key"]
    assert next(d for d in info["datasets"] if d["name"] == "ADSL")["rows"] == len(adsl)
    assert any("not in these data" in r["note"] for r in info["source"]["report"])  # only ADSL: the others are said missing
    key = info["key"]
    g = {"version": 1, "nodes": [{"id": "n1", "type": "dataset", "dataset": "ADSL"},
                                 {"id": "n2", "type": "call", "fn": "count", "args": [{"name": "", "value": "ARM"}],
                                  "input": "n1", "op": "%>%"}], "result": "n2"}
    _, res = post(server + f"/api/output?data={key}", {"graph": g})
    assert "B: Placebo" not in res["html"] and "A: Drug X" in res["html"]
    _, res = post(server + "/api/output", {"graph": g})  # the app's own data: unchanged
    assert "B: Placebo" in res["html"]
    st, info = post(server + "/api/data/reset", {})
    assert info["source"]["kind"] == "bundled" and info["key"] is None
    st, r = post(server + "/api/data/path", {"path": str(tmp_path / "nothing")})
    assert st == 400 and "no such folder" in r["error"]


def test_the_data_dialog_loads_a_sample_study(server):
    """Sample study in the dialog: its key, its data (no SDTM: reshaped ADaM
    data), the catalog and canvas pages of that key."""
    st, info = post(server + "/api/data/source", {"kind": "study", "input": {"study": "metabolic", "patients": "120", "effect": "none"}})
    assert st == 200 and info["source"]["kind"] == "study" and info["source"]["label"].startswith("BALANCE-T2D")
    key = info["key"]
    _, _, body = get(server + f"/api/config?data={key}")
    c = json.loads(body)
    assert c["study"]["subjects"] == 120 and "DM" not in {d["name"] for d in c["datasets"]}
    _, _, page = get(server + f"/catalog?data={key}")
    assert f"data={key}" in page.decode() and "BALANCE-T2D" in page.decode()
    st, r = post(server + "/api/data/source", {"kind": "study", "input": {"patients": "5"}})
    assert st == 400 and "at least 10" in r["error"]
    _, _, body = get(server + "/api/config?data=unknownkey")
    assert json.loads(body)["lost"] is True


def test_limits(server):
    assert raw_get(server, "/static/zeal/../zeal/host.py") == 404
    assert raw_get(server, "/static/zeal/%2e%2e/zeal/host.py") == 404
    assert raw_get(server, "/static/zeal/../../zeal/paths.py") == 404
    assert raw_get(server, "/static/zeal/zeal_tokens.css") == 200
    st, r = post(server + "/api/run", None, raw=b"{not json")
    assert st == 400 and r["error"] == "not JSON"
    st, r = post(server + "/api/run", {"graph": {"nodes": "x"}})
    assert st == 400
    # too large: refused from the header, before reading the body
    port = int(server.rsplit(":", 1)[1])
    with socket.create_connection(("127.0.0.1", port)) as s:
        s.sendall(f"POST /api/run HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
                  f"Content-Length: {host.MAX_BODY + 1}\r\nConnection: close\r\n\r\n".encode())
        assert s.recv(64).split(b" ")[1] == b"413"


def test_nothing_a_page_sends_is_evaluated(server, tmp_path):
    """R code in an argument of a Zeal block is reported on the block, never
    run; an unknown function is an error of the interpreter (it knows only
    the runtime's pure functions), never looked up in Python or the system."""
    marker = tmp_path / "pwned"
    g = pipelines.adsl_graph()
    age = next(n for n in g["nodes"] if n.get("fn") == "adam.derive_age_group")
    age["args"][0]["value"] = f'system("touch {marker}")'
    g["nodes"].append({"id": "n99", "type": "call", "fn": "os.system", "args": [{"name": "", "value": f'"touch {marker}"'}], "order": 99})
    _, s = post(server + "/api/run", {"graph": g})
    assert s["nodes"][age["id"]]["state"] == "error" and "R code" in s["nodes"][age["id"]]["error"]
    assert s["nodes"]["n99"]["state"] == "error" and 'could not find function "os.system"' in s["nodes"]["n99"]["error"]
    # R's own system(), file and eval(parse()) are not in the interpreter either
    g["nodes"].append({"id": "n98", "type": "code", "code": f'system("touch {marker}")', "order": 98})
    g["nodes"].append({"id": "n97", "type": "code", "code": f'eval(parse(text = "system(\'touch {marker}\')"))', "order": 97})
    g["nodes"].append({"id": "n96", "type": "code", "code": f'writeLines("x", "{marker}")', "order": 96})
    _, s = post(server + "/api/run", {"graph": g})
    for k in ("n96", "n97", "n98"):
        assert s["nodes"][k]["state"] == "error" and "could not find function" in s["nodes"][k]["error"]
    assert not marker.exists()


def test_a_client_that_leaves_is_not_an_error(server, capfd):
    """A page reloaded while its run is on its way: the host drops the answer quietly."""
    port = int(server.rsplit(":", 1)[1])
    body = json.dumps({"graph": pipelines.study_graph(), "rev": 1}).encode()
    s = socket.create_connection(("127.0.0.1", port))
    s.sendall(b"POST /api/run HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: "
              + str(len(body)).encode() + b"\r\n\r\n" + body)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\x01\x00\x00\x00\x00\x00\x00\x00")
    s.close()  # gone before the answer
    import time
    time.sleep(1.5)
    st, _, _ = get(server + "/api/health")
    assert st == 200
    assert "Traceback" not in capfd.readouterr().err


def test_the_tour_is_served(server):
    """demo.html (python -m zeal demo-page) at /demo, when it is built."""
    from zeal.paths import ZEAL
    if not (ZEAL / "demo.html").exists():
        pytest.skip("demo.html not built")
    st, h, body = get(server + "/demo")
    assert st == 200 and b"Zeal</b> \xc2\xb7 a tour" in body and h["Content-Type"].startswith("text/html")
