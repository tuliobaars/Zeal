# SPDX-License-Identifier: MIT
"""Headless browser tests of the canvas (Playwright + Chromium).

The same checks run against the local server (an ephemeral ``127.0.0.1`` port in a
background thread) and against the exported single-file offline bundle (``file://``):
the board, the SDTM Preview (DM, AE, EX, LB with --SEQ / --DY marked), the Conformance
report and the Tables (TLG) of the raw EDC -> SDTM -> ADaM -> TLG pipeline. A network
guard fails any request that leaves the machine, so both modes are proven 100% offline,
and the two modes must show the same views (offline bundle parity).

Skipped when Playwright or its Chromium is not installed
(``pip install playwright && python -m playwright install chromium``).
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path

import pytest

from zeal_sdtm import compiler, e2e, graph, server, tlg

playwright_api = pytest.importorskip("playwright.sync_api", reason="Playwright is not installed (pip install playwright)")

pytestmark = pytest.mark.ui


# ---- fixtures --------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:  # noqa: BLE001 - no browser binary: skip, do not fail
            pytest.skip(f"Chromium for Playwright is not available: {str(exc).splitlines()[0]}")
        yield b
        b.close()


def _serve(**kwargs):
    httpd = server.create_server("127.0.0.1", 0, **kwargs)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


@pytest.fixture(scope="module")
def live():
    httpd, url = _serve()
    yield url
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture(scope="module")
def offline(tmp_path_factory):
    path = tmp_path_factory.mktemp("offline") / "zeal_sdtm_offline.html"
    path.write_text(server.build_offline_html(), encoding="utf-8")
    return path.as_uri()


@pytest.fixture(scope="module")
def study():
    return e2e.run_study()


class Page:
    """A fresh browser context and page with a network guard and an error log."""

    def __init__(self, browser, base: str):
        self.ctx = browser.new_context(viewport={"width": 1500, "height": 950})
        self.external: list[str] = []
        self.errors: list[str] = []
        allowed = (base.rstrip("/"), "file://", "data:", "blob:", "about:")

        def guard(route):
            if route.request.url.startswith(allowed):
                route.continue_()
            else:
                self.external.append(route.request.url)
                route.abort()

        self.ctx.route("**/*", guard)
        self.page = self.ctx.new_page()
        self.page.on("pageerror", lambda e: self.errors.append(f"pageerror: {e}"))
        self.page.on("console", lambda m: self.errors.append(f"console: {m.text}") if m.type == "error" else None)

    def open(self, url: str) -> "Page":
        self.page.goto(url)
        self.page.wait_for_selector(".zb-card", timeout=20000)
        return self

    def close(self) -> None:
        self.ctx.close()


@pytest.fixture(params=["server", "offline"])
def ui(request, browser, live, offline):
    url = live + "/" if request.param == "server" else offline
    p = Page(browser, live if request.param == "server" else "file://")
    p.mode = request.param
    p.open(url)
    yield p
    assert p.external == [], f"requests left the machine: {p.external}"
    assert p.errors == [], p.errors
    p.close()


def _wait_idle(page):
    page.wait_for_function("() => window.ZealBoard && ZealBoard.state.status && !ZealBoard.state.running", timeout=30000)


def _cells(page, selector: str) -> list[list[str]]:
    return page.eval_on_selector(selector, "t => Array.from(t.tBodies[0].rows).map(r => Array.from(r.cells).map(c => c.textContent))")


# ---- the page --------------------------------------------------------------------------------

def test_homepage_board_and_header(ui):
    pg = ui.page
    badge = pg.inner_text("#zl-study-badge")
    assert badge == ("STUDY-001 · Local host" if ui.mode == "server" else "STUDY-001 · Offline bundle")
    for bid, label in (("#zl-sdtm-preview-btn", "SDTM Preview"), ("#zl-conformance-btn", "Conformance"), ("#zl-tlg-btn", "Tables")):
        assert pg.inner_text(bid) == label
    _wait_idle(pg)
    st = pg.evaluate("ZealBoard.state.g.template")
    assert st == "ZEAL_SDTM_STUDY"  # the homepage: raw EDC -> DM + AE
    states = pg.evaluate("Object.values(ZealBoard.state.status.nodes).map(s => s.state)")
    assert states and set(states) == {"ok"}
    assert pg.evaluate("Zeal.offline") is (ui.mode == "offline")


def test_theme_toggle(ui):
    pg = ui.page
    before = pg.get_attribute("html", "data-zl-theme")
    pg.click("#zl-theme-toggle")
    after = pg.get_attribute("html", "data-zl-theme")
    assert {before, after} == {None, "dark"}


def test_sdtm_preview_dm_ae_then_ex_lb(ui):
    pg = ui.page
    pg.click("#zl-sdtm-preview-btn")
    pg.wait_for_selector("#zl-sdtm-dialog h3")
    heads = pg.locator("#zl-sdtm-dialog h3").all_inner_texts()
    assert heads == ["SDTM DM (Demographics) (24 rows × 21 cols)", "SDTM AE (Adverse Events) (50 rows × 27 cols)"]
    chips = pg.locator("#zl-sdtm-dialog [data-domain]").evaluate_all("bs => bs.map(b => b.dataset.domain)")
    assert chips[:2] == ["EX", "LB"] and chips[-1] == "__all"  # the core domains come first
    for dom, title in (("EX", "SDTM EX (Exposure) (86 rows × 14 cols)"), ("LB", "SDTM LB (Laboratory Test Results) (267 rows × 24 cols)")):
        pg.click(f'#zl-sdtm-dialog [data-domain="{dom}"]')
        pg.wait_for_selector(f"#zl-sdtm-dialog h3:has-text('SDTM {dom} (')")
        assert title in pg.locator("#zl-sdtm-dialog h3").all_inner_texts()
    marked = pg.locator("#zl-sdtm-dialog th.zl-derived").all_inner_texts()
    assert {"AESEQ", "AESTDY", "AEENDY", "EXSEQ", "EXSTDY", "EXENDY", "LBSEQ", "LBDY"} <= set(marked)
    # the --SEQ / --DY values are filled (not the mapping placeholders)
    lb = pg.locator("#zl-sdtm-dialog section:has(h3:has-text('SDTM LB')) table")
    cols = lb.locator("th").all_inner_texts()
    rows = _cells(pg, "#zl-sdtm-dialog section:has(h3:has-text('SDTM LB')) table")
    seq, dy = cols.index("LBSEQ"), cols.index("LBDY")
    assert [r[seq] for r in rows[:3]] == ["1", "2", "3"] and all(r[dy] not in ("·", "0") for r in rows)
    pg.click('#zl-sdtm-dialog [data-domain="__all"]')
    pg.wait_for_function("document.querySelectorAll('#zl-sdtm-dialog h3').length === 20")


def test_conformance_view(ui, study):
    pg = ui.page
    pg.click("#zl-conformance-btn")
    pg.wait_for_selector("#zl-conformance-dialog .zl-verdict")
    verdict = pg.locator("#zl-conformance-dialog .zl-verdict")
    assert verdict.get_attribute("data-verdict") == "PASS"
    text = verdict.inner_text()
    rep = study.conformance
    assert f"{rep.errors} error(s), {rep.warnings} warning(s)" in text and "34 rules run" in text
    assert "DM 24 · AE 50 · EX 86 · LB 267 rows" in text
    rules = _cells(pg, "#zl-conformance-dialog .zl-conf-table")
    assert rules == [["ZC-STR-002", "WARNING", "Expected variables are present", "3", "DM"]]
    findings = _cells(pg, "#zl-conformance-dialog .zl-findings")
    assert sorted(r[6] for r in findings) == ["RFPENDTC", "RFXENDTC", "RFXSTDTC"]
    pg.click('#zl-conformance-dialog [data-filter="ERROR"]')
    assert pg.locator("#zl-conformance-dialog .zl-conf-findings p").inner_text() == "None."
    pg.click('#zl-conformance-dialog [data-filter="WARNING"]')
    assert len(_cells(pg, "#zl-conformance-dialog .zl-findings")) == 3


def test_tables_view_matches_the_pipeline(ui, study):
    pg = ui.page
    pg.click("#zl-tlg-btn")
    pg.wait_for_selector('#zl-tlg-dialog table[data-table="T_DEMOG"]')
    assert pg.get_attribute("#zl-tlg-dialog [data-compiled]", "data-compiled") == "true"
    tabs = pg.locator("#zl-tlg-dialog [data-tab]").evaluate_all("bs => bs.map(b => b.dataset.tab)")
    assert tabs == ["T_DEMOG", "T_AE"]
    for tab in tabs:
        pg.click(f'#zl-tlg-dialog [data-tab="{tab}"]')
        sel = f'#zl-tlg-dialog table[data-table="{tab}"]'
        pg.wait_for_selector(sel)
        want = tlg.display(study.datasets[tab.lower()])
        assert pg.locator(f"{sel} th").all_inner_texts() == want["header"]
        assert _cells(pg, sel) == [r["cells"] for r in want["rows"]]
        assert want["title"] in pg.inner_text(f"{sel} caption")
    header = pg.locator('#zl-tlg-dialog table[data-table="T_AE"] th').all_inner_texts()
    assert header[-1].startswith("Total (N=") and all(re.search(r"\(N=\d+\)$", h) for h in header[1:])


def test_open_the_tlg_pipeline_on_the_board(ui):
    pg = ui.page
    pg.click("#zl-tlg-btn")
    pg.click("#zl-tlg-dialog [data-open-template]")
    pg.wait_for_function("ZealBoard.state.g.template === 'ZEAL_RAW_TLG'")
    _wait_idle(pg)
    lanes = pg.evaluate("ZealBoard.lanesOf(ZealBoard.state.g).lanes.map(L => L.dataset)")
    assert lanes == ["DM", "SUPPDM", "EX", "DS", "AE", "VS", "LB", "ADSL", "ADAE", "T_DEMOG", "T_AE"]
    nodes = pg.evaluate("ZealBoard.state.status.nodes")
    assert len(nodes) == 53 and {s["state"] for s in nodes.values()} == {"ok"}
    g = pg.evaluate("ZealBoard.state.g")
    kinds = {n["fn"]: nodes[n["id"]]["kind"] for n in g["nodes"] if n.get("fn", "").startswith("tlg.")}
    assert kinds == {"tlg.demographics": "table", "tlg.ae_incidence": "table"}
    # the Code drawer: the board as the Python script the compiler writes
    pg.click(".zb-top-right button:has-text('Code')")
    code = pg.eval_on_selector("pre.zb-code", "e => e.textContent")
    assert code == compiler.to_python(graph.raw_tlg_graph())
    assert "t_ae = tlg.ae_incidence(\n    adae,\n    adsl=adsl," in code and "lb = sdtm.derive_seq(" in code


def test_table_block_preview_on_the_board(ui):
    pg = ui.page
    pg.evaluate("ZealBoard.useTemplate('ZEAL_RAW_TLG')")
    _wait_idle(pg)
    card = pg.locator(".zb-card", has_text="AE incidence table")
    card.scroll_into_view_if_needed()
    card.click()
    pg.wait_for_selector(".zb-inspector, .zb-sec", timeout=10000)
    pg.click(".zb-top-right button:has-text('Output')")
    pg.wait_for_function("() => { const c = document.querySelector('.zb-drawer .zb-table th code'); return c && c.textContent === 'ROW'; }",
                         timeout=15000)
    cols = pg.locator(".zb-drawer .zb-table th code").all_inner_texts()
    assert cols[:4] == ["ROW", "SOC", "PT", "LABEL"] and cols[-1] == "TOTAL"


# ---- offline bundle parity ---------------------------------------------------------------------

def _dialog_text(pg, opener: str, dlg: str, ready: str) -> str:
    pg.click(opener)
    pg.wait_for_selector(ready)
    text = pg.inner_text(f"{dlg} .zl-data-body")
    pg.click(f"{dlg} .zl-iconbtn")
    return text


def test_offline_bundle_shows_the_same_views(browser, live, offline):
    texts = {}
    for mode, url, base in (("server", live + "/", live), ("offline", offline, "file://")):
        p = Page(browser, base).open(url)
        try:
            texts[mode] = {
                "conformance": _dialog_text(p.page, "#zl-conformance-btn", "#zl-conformance-dialog", "#zl-conformance-dialog .zl-verdict"),
                "tlg": _dialog_text(p.page, "#zl-tlg-btn", "#zl-tlg-dialog", "#zl-tlg-dialog table.zeal-tlg"),
                "sdtm": _dialog_text(p.page, "#zl-sdtm-preview-btn", "#zl-sdtm-dialog", "#zl-sdtm-dialog h3"),
            }
            assert p.external == [] and p.errors == []
        finally:
            p.close()
    assert texts["server"] == texts["offline"]


def test_offline_runs_unpack_to_the_server_runs(browser, offline):
    """The packed template runs of the bundle, unpacked by the browser, equal the server's answers."""
    state = server.RuntimeState()
    snap = server.offline_snapshot(state)
    tpl = next(t for t in snap["config"]["templates"] if t["id"] == "ZEAL_RAW_TLG")
    p = Page(browser, "file://").open(offline)
    try:
        got = p.page.evaluate("g => Zeal.post('/api/run', {graph: g, rev: 1})", tpl["graph"])
    finally:
        p.close()

    def norm(x):
        if isinstance(x, dict):
            return {k: norm(v) for k, v in x.items() if k not in ("ms", "cached", "seconds")}
        if isinstance(x, list):
            return [norm(v) for v in x]
        return x

    want = json.loads(json.dumps(server.template_run(server.RuntimeState(), tpl["graph"])))
    assert norm(got) == norm(want)


# ---- failures are shown, not thrown ------------------------------------------------------------

def test_server_with_broken_raw_edc_still_serves_the_page(browser, tmp_path):
    httpd, url = _serve(raw_edc_dir=tmp_path / "missing")
    p = Page(browser, url)
    try:
        p.page.goto(url + "/")
        p.page.wait_for_selector("#zl-study-badge:has-text('Local host')")
        p.page.click("#zl-conformance-btn")
        p.page.wait_for_selector("#zl-conformance-dialog .zl-view-sub:has-text('No report')")
        p.page.click("#zl-conformance-dialog .zl-iconbtn")
        p.page.click("#zl-tlg-btn")
        p.page.wait_for_selector("#zl-tlg-dialog .zl-view-sub:has-text('No tables')")
        assert "Raw EDC folder not found" in p.page.inner_text("#zl-tlg-dialog .zl-view-sub")
        assert p.external == [] and not [e for e in p.errors if "pageerror" in e]
    finally:
        p.close()
        httpd.shutdown()
        httpd.server_close()


def test_unreachable_host_explains_how_to_start(browser, live):
    p = Page(browser, live)
    try:
        p.page.route("**/api/config", lambda r: r.fulfill(status=500, body='{"error": "boom"}', content_type="application/json"))
        p.page.goto(live + "/")
        p.page.wait_for_selector(".zl-not-served")
        assert "python3 -m zeal_sdtm quickstart" in p.page.inner_text(".zl-not-served")
    finally:
        p.close()


def test_index_from_disk_without_a_server(browser):
    """index.html opened as a file (no server, no snapshot) explains how to start, without external requests."""
    p = Page(browser, "file://")
    try:
        p.page.goto(Path(server.blocks.INDEX_HTML).as_uri())
        p.page.wait_for_selector(".zl-not-served")
        assert p.external == []
    finally:
        p.close()


# ---- the commands users run ----------------------------------------------------------------------

def test_serve_and_export_web_commands(browser, tmp_path):
    """``python -m zeal_sdtm serve`` (a real process on a free port) and the file ``export-web`` writes."""
    import os
    import socket
    import subprocess
    import sys
    import time
    import urllib.request

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = dict(os.environ, PYTHONPATH=str(server.blocks.REPO_ROOT))
    proc = subprocess.Popen([sys.executable, "-m", "zeal_sdtm", "serve", "--host", "127.0.0.1", "--port", str(port)],
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(base + "/api/manifest", timeout=1).read()
                break
            except OSError:
                time.sleep(0.2)
        html = tmp_path / "canvas.html"
        out = subprocess.run([sys.executable, "-m", "zeal_sdtm", "export-web", "--output", str(html)],
                             env=env, capture_output=True, text=True, timeout=300)
        assert out.returncode == 0, out.stderr
        for url, guard in ((base + "/", base), (html.as_uri(), "file://")):
            p = Page(browser, guard).open(url)
            try:
                p.page.click("#zl-tlg-btn")
                p.page.wait_for_selector('#zl-tlg-dialog table[data-table="T_DEMOG"]')
                p.page.click('#zl-tlg-dialog [data-tab="T_AE"]')
                row = _cells(p.page, '#zl-tlg-dialog table[data-table="T_AE"]')[1]
                assert row[0] == "Subjects with at least one TEAE" and row[-1] == "21 (95.5)"
                assert p.external == [] and p.errors == []
            finally:
                p.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)
