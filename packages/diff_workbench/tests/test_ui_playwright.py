# SPDX-License-Identifier: MIT
"""Real-browser tests (Playwright + Chromium) of the web app and the CLI-exported HTML reports.

Every page must run with **zero console errors / uncaught exceptions** and make **no request
outside this machine** (only ``127.0.0.1`` / ``localhost``, ``file:``, ``data:`` and ``blob:``
URLs) across the v1 interactions (dataset pills, tabs, filters & search, ``/`` and Escape keys,
theme, CSV / JSON export, JSON import) and the v2 ones (detail drawers with Back, column chooser,
rules, cut drift, lazily loaded domains, the Data / Settings pages against the local engine, Lumen
studies, offline ``file://`` reports).

Browser: ``$ZDW_CHROMIUM`` (path to a Chromium / Chrome executable), else the browser installed
by ``python -m playwright install chromium``; without either the tests are skipped with these
instructions. They need the ``playwright`` Python package (``pip install playwright``).
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from diff_workbench.cli import main
from diff_workbench.fixtures import LUMEN_QC_TOLERANCES, generate_lumen_qc_candidate
from diff_workbench.lumen import read_lumen_story, write_lumen_story
from diff_workbench.resources import LUMEN_STUDIES_DIR, RULES_DIR, SDTM_DIR
from diff_workbench.server import make_workbench_server
from diff_workbench.workbench import domain_tolerance_flags

sync_api = pytest.importorskip("playwright.sync_api", reason="pip install playwright  (browser tests)")

REPO = Path(__file__).resolve().parent.parent
INSTRUCTIONS = (
    "No Chromium for Playwright: set ZDW_CHROMIUM=/path/to/chromium (or chrome), or run "
    "`python -m playwright install chromium`. "
)
TIMEOUT = 30_000  # ms, for ordinary UI waits
RUN_TIMEOUT = 180_000  # ms, for engine runs (a full Lumen story compare takes ~10 s)


# ---------------------------------------------------------------------------
# Browser, servers and reports
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def browser():
    exe = os.environ.get("ZDW_CHROMIUM") or None
    if exe and not Path(exe).is_file():
        pytest.skip(f"ZDW_CHROMIUM={exe} does not exist. " + INSTRUCTIONS)
    pw = sync_api.sync_playwright().start()
    try:
        chromium = pw.chromium.launch(executable_path=exe, headless=True, args=["--no-sandbox", "--disable-gpu"])
    except Exception as exc:  # noqa: BLE001 - any launch problem means "no usable browser here"
        pw.stop()
        pytest.skip(INSTRUCTIONS + f"({type(exc).__name__}: {str(exc).splitlines()[0][:200]})")
    yield chromium
    chromium.close()
    pw.stop()


def _serve(directory: Path, **kwargs):
    srv = make_workbench_server(directory, port=0, **kwargs)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.fixture(scope="module")
def app_server(tmp_path_factory):
    """The app (project root index.html + web/) with the local engine API and bundled studies."""
    os.environ.setdefault("ZDW_CACHE_DIR", str(tmp_path_factory.mktemp("study-cache")))
    srv = _serve(REPO)
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


@pytest.fixture(scope="module")
def reports(tmp_path_factory):
    """CLI-exported self-contained HTML reports of every kind (+ their JSON)."""
    out = tmp_path_factory.mktemp("reports")
    data = out / "data"
    base, cand = data / "baseline", data / "candidate"
    rules = ["--rules", str(RULES_DIR)]
    assert main(["demo", "--out-dir", str(data), "--subjects", "16", "--domains", "ADLB", "--data-only", "--cuts",
                 "--cut-subjects", "24"]) == 0
    runs = {
        "diff_adsl": ["diff", str(base / "adsl.csv"), str(cand / "adsl.csv"), "--dataset", "ADSL", "--key", "USUBJID",
                      *rules],
        "diff_adlb": ["diff", str(base / "adlb.csv"), str(cand / "adlb.csv"), "--dataset", "ADLB",
                      "--keys", "USUBJID,PARAMCD,AVISIT", *domain_tolerance_flags(["ADLB"], qualified=False), *rules],
        "parity": ["parity", str(base), str(cand), "--key-map", "ADSL=USUBJID,ADAE=RECORD_ID", *rules,
                   "--md", str(out / "parity.md")],
        "drift": ["drift", *(str(data / "cuts" / c) for c in ("IA1", "IA2", "FINAL")),
                  "--thresholds", str(REPO / "fixtures" / "drift" / "cut_thresholds.yaml")],
        "sdtm": ["sdtm-parity", str(SDTM_DIR), str(data / "production_adsl.csv")],
        "validate": ["validate", str(cand), *rules],
    }
    story = read_lumen_story(LUMEN_STUDIES_DIR / "oncology.html")
    qc, _ = generate_lumen_qc_candidate(story.data)
    qc_path = write_lumen_story(story, qc, out / "oncology_qc.html")
    tol = [f"--col-tol={ds}.{col}:rel={t.rel_tol}" for ds, cols in LUMEN_QC_TOLERANCES.items() for col, t in cols.items()]
    runs["lumen"] = ["parity", str(LUMEN_STUDIES_DIR / "oncology.html"), str(qc_path), *tol]
    paths = {}
    for name, argv in runs.items():
        html, js = out / f"{name}.html", out / f"{name}.json"
        rc = main([*argv, "--html", str(html), "--json", str(js)])
        assert rc in (0, 1) and html.is_file() and js.is_file(), name
        paths[name] = html
    assert json.loads((out / "lumen.json").read_text())["verdict"] == "FAIL"
    return paths


@pytest.fixture(scope="module")
def reports_server(reports):
    """A plain static server (no API) for the exported reports."""
    folder = next(iter(reports.values())).parent
    srv = _serve(folder, api=False)
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


class Watch:
    """Collects console errors, page errors and every request leaving this machine."""

    def __init__(self, page):
        self.page = page
        self.errors: list[str] = []
        self.external: list[str] = []
        self.requests: list[str] = []
        self.expected: list[tuple[str, int]] = []
        page.on("console", lambda m: self.errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: self.errors.append(f"pageerror: {e}"))
        page.on("request", self._seen)
        page.on("requestfailed", lambda r: self.errors.append(f"request failed: {r.url} {r.failure}")
                if not r.url.startswith("blob:") else None)
        page.route("**/*", self._route)

    @staticmethod
    def _local(url: str) -> bool:
        parts = urlsplit(url)
        return parts.scheme in ("file", "data", "blob", "about") or parts.hostname in ("127.0.0.1", "localhost")

    def _seen(self, request) -> None:
        self.requests.append(request.url)
        if not self._local(request.url):
            self.external.append(request.url)

    def _route(self, route) -> None:
        if self._local(route.request.url):
            route.continue_()
        else:
            self.external.append(route.request.url)
            route.abort()

    def expect_error(self, text: str, count: int = 1) -> None:
        """A negative-path step deliberately triggers ``count`` console errors containing ``text``
        (Chromium logs every HTTP 4xx answer as "Failed to load resource")."""
        self.expected.append((text, count))

    def check(self) -> None:
        errors = list(self.errors)
        for text, count in self.expected:
            hits = [e for e in errors if text in e]
            assert len(hits) == count, f"expected {count} console error(s) with {text!r}, got {hits}"
            errors = [e for e in errors if text not in e]
        assert errors == [], errors
        assert self.external == [], f"requests outside this machine: {self.external}"


@pytest.fixture
def page(browser):
    context = browser.new_context(accept_downloads=True, viewport={"width": 1400, "height": 1000})
    context.set_default_timeout(TIMEOUT)
    pg = context.new_page()
    watch = Watch(pg)
    pg.watch = watch
    yield pg
    watch.check()
    context.close()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def pills(page):
    return page.locator(".dw-pill[data-action=ds]")


def tab(page, name):
    page.click(f".dw-tab[data-tab={name}]")
    assert "is-active" in page.get_attribute(f".dw-tab[data-tab={name}]", "class")


def visit_every_pill_and_tab(page) -> int:
    """Click every dataset pill and, for each, every tab; returns the number of views rendered."""
    views = 0
    names = pills(page).all_inner_texts() or [None]
    for name in names:
        if name:
            page.click(f'.dw-pill[data-ds="{name.strip()}"]')
        for t in page.locator(".dw-tab[data-action=tab]").evaluate_all("els => els.map(e => e.dataset.tab)"):
            tab(page, t)
            assert page.locator("#workbench-root section, #workbench-root .dw-panel").count() > 0
            views += 1
    return views


def wait_idle(page):
    page.wait_for_function("!document.querySelector('.dw-banner-busy')", timeout=RUN_TIMEOUT)
    assert page.locator(".dw-banner-error").count() == 0, page.inner_text(".dw-banner-error")


def open_app(page, base, path="/index.html"):
    page.goto(base + path)
    page.wait_for_selector(".dw-engine-on")  # the local engine answered /api/health
    page.wait_for_function("document.getElementById('overall-verdict').textContent !== 'LOADING'")


def go(page, name):
    page.click(f".dw-pagebtn[data-page={name}]")
    if name == "data" and page.locator(".dw-engine-on").count():
        # the study list arrives after /api/health (first use materialises the studies)
        page.wait_for_function("document.querySelectorAll('select[data-bind=\"sources.study\"] option').length > 1",
                               timeout=RUN_TIMEOUT)


# ---------------------------------------------------------------------------
# The app homepage (bundled sample report)
# ---------------------------------------------------------------------------


def test_homepage_pills_tabs_filters_search_keys_and_theme(page, app_server):
    open_app(page, app_server)
    assert page.inner_text("#overall-verdict") == "FAIL"
    assert sorted(t.strip() for t in pills(page).all_inner_texts()) == ["ADAE", "ADSL"]
    assert visit_every_pill_and_tab(page) >= 14

    page.click('.dw-pill[data-ds="ADSL"]')
    tab(page, "variables")
    all_rows = page.locator("tr[data-detail=variable]").count()
    page.select_option('select[data-bind="varStatusFilter"]', "different")
    differing = page.locator("tr[data-detail=variable]").count()
    assert 0 < differing < all_rows
    page.select_option('select[data-bind="varStatusFilter"]', "all")

    # v1 keyboard shortcuts: "/" focuses the search box, Escape clears and leaves it
    page.click("#report-title")
    page.keyboard.press("/")
    assert page.evaluate("document.activeElement.getAttribute('data-bind')") == "varQuery"
    page.keyboard.type("AGE")
    assert 0 < page.locator("tr[data-detail=variable]").count() < all_rows
    page.keyboard.press("Escape")
    assert page.input_value('input[data-bind="varQuery"]') == ""
    assert page.evaluate("document.activeElement.tagName") == "BODY"
    assert page.locator("tr[data-detail=variable]").count() == all_rows

    tab(page, "cells")
    cells = page.locator("tr[data-detail=row]").count()
    assert cells > 0
    page.fill('input[data-bind="cellQuery"]', "zzz-no-such-value")
    assert page.locator("tr[data-detail=row]").count() == 0 and page.locator(".dw-empty").count() == 1
    page.fill('input[data-bind="cellQuery"]', "")
    kinds = page.locator('select[data-bind="cellKind"] option').evaluate_all("os => os.map(o => o.value)")
    page.select_option('select[data-bind="cellKind"]', kinds[1])
    page.select_option('select[data-bind="cellKind"]', "")
    assert page.locator("tr[data-detail=row]").count() == cells

    tab(page, "rows")
    page.select_option('select[data-bind="rowStatusFilter"]', "changed")
    statuses = set(page.locator("tr[data-detail=row] .dw-badge, tr[data-detail=row] span[class*=badge]").all_inner_texts())
    assert statuses <= {"changed", "CHANGED"}

    tab(page, "rules")
    page.select_option('select[data-bind="ruleFilter"]', "all")
    assert page.locator("#workbench-root tr").count() > 1

    page.click("#btn-theme")
    assert page.get_attribute("html", "data-zl-theme") == "dark" and page.inner_text("#btn-theme") == "Light Theme"
    page.click("#btn-theme")
    assert page.get_attribute("html", "data-zl-theme") == "light"


def test_homepage_exports_and_json_import(page, app_server, reports, tmp_path):
    open_app(page, app_server)
    page.click('.dw-pill[data-ds="ADSL"]')
    with page.expect_download() as dl:
        page.click("#btn-export-csv")
    csv_text = Path(dl.value.path()).read_text(encoding="utf-8")
    assert dl.value.suggested_filename == "adsl_cell_diffs.csv"
    assert csv_text.splitlines()[0].startswith("dataset,USUBJID,column,kind,baseline,candidate")
    with page.expect_download() as dl:
        page.click("#btn-export-json")
    exported = json.loads(Path(dl.value.path()).read_text(encoding="utf-8"))
    assert exported["verdict"] == "FAIL" and set(exported["datasets"]) >= {"ADSL", "ADAE"}

    # Import a CLI report (composite-key ADLB diff) ...
    page.set_input_files("#json-file-input", str(reports["diff_adlb"].with_suffix(".json")))
    page.wait_for_selector('.dw-pill[data-ds="ADLB"]')
    assert pills(page).all_inner_texts() == ["ADLB"]
    tab(page, "cells")
    headers = page.locator("thead th.dw-keycol").all_inner_texts()
    assert headers == ["USUBJID", "PARAMCD", "AVISIT"]
    # ... and the file just exported from the app (round trip)
    again = tmp_path / "again.json"
    again.write_text(json.dumps(exported), encoding="utf-8")
    page.set_input_files("#json-file-input", str(again))
    page.wait_for_selector('.dw-pill[data-ds="ADAE"]')
    # A file that is not a workbench report is refused with a message, not an exception
    bad = tmp_path / "bad.json"
    bad.write_text('{"hello": 1}', encoding="utf-8")
    page.set_input_files("#json-file-input", str(bad))
    page.wait_for_selector(".dw-banner-error")


def test_detail_drawers_back_button_and_column_chooser(page, app_server):
    open_app(page, app_server)
    page.click('.dw-pill[data-ds="ADSL"]')
    tab(page, "variables")
    page.locator("tr[data-detail=variable]").first.click()
    page.wait_for_selector(".dw-drawer")
    assert page.evaluate("location.hash").startswith("#detail/variable/ADSL/")
    page.go_back()
    page.wait_for_selector(".dw-drawer", state="detached")

    tab(page, "cells")
    page.locator("tr[data-detail=row]").first.click()
    page.wait_for_selector(".dw-drawer")
    assert page.evaluate("location.hash").startswith("#detail/row/ADSL/")
    page.click("[data-action=close-detail]")
    page.wait_for_selector(".dw-drawer", state="detached")
    assert page.evaluate("location.hash") == ""
    page.locator("tr[data-detail=row]").first.click()
    page.keyboard.press("Escape")
    page.wait_for_selector(".dw-drawer", state="detached")

    # Deep link: opening the URL with a detail hash shows the drawer directly
    page.locator("tr[data-detail=row]").first.click()
    url = page.url
    page.goto(app_server + "/index.html")
    page.goto(url)
    page.wait_for_selector(".dw-drawer")
    page.click("[data-action=close-detail]")

    tab(page, "variables")
    summary = page.locator("details.dw-colpick summary")
    total = int(summary.inner_text().split("/")[1].rstrip(")"))
    summary.click()
    first = page.locator("input[data-action=col-toggle]").first
    column = first.get_attribute("data-col")
    first.uncheck()
    assert page.locator("details.dw-colpick summary").inner_text() == f"Columns ({total - 1}/{total})"
    assert page.locator(f'tr[data-detail=variable][data-id="{column}"]').count() == 0
    page.click("[data-action=col-diff]")
    shown = int(page.locator("details.dw-colpick summary").inner_text().split("(")[1].split("/")[0])
    assert 0 < shown < total
    page.click("[data-action=col-all]")
    assert page.locator("details.dw-colpick summary").inner_text() == f"Columns ({total}/{total})"


def test_cut_drift_tab_alerts_and_lazy_domains(page, app_server):
    open_app(page, app_server)
    tab(page, "drift")
    alerts = page.locator("tr[data-detail=alert]")
    assert alerts.count() > 0
    alerts.first.click()
    page.wait_for_selector(".dw-drawer")
    page.keyboard.press("Escape")
    for ds in page.locator("[data-action=drift-ds]").evaluate_all("els => els.map(e => e.dataset.ds)"):
        page.click(f'[data-action=drift-ds][data-ds="{ds}"]')

    options = page.locator("#domain-add option").evaluate_all("os => os.map(o => o.value)")
    assert "ADLB" in options and "__all__" in options
    page.select_option("#domain-add", "ADLB")
    page.wait_for_selector('.dw-pill[data-ds="ADLB"]')
    assert any(u.endswith("/web/samples/adlb.js") for u in page.watch.requests)
    page.click('.dw-pill[data-ds="ADLB"]')
    tab(page, "cells")
    assert page.locator("thead th.dw-keycol").all_inner_texts() == ["USUBJID", "PARAMCD", "AVISIT"]
    page.select_option("#domain-add", "__all__")
    page.wait_for_function("document.querySelectorAll('.dw-pill[data-action=ds]').length >= 19")
    assert page.locator("#domain-add").count() == 0  # everything is loaded


def test_app_page_inside_web_folder_works_the_same(page, app_server):
    """web/index.html (what an installed package serves) uses same-folder asset paths."""
    open_app(page, app_server, "/web/index.html")
    page.select_option("#domain-add", "ADVS")
    page.wait_for_selector('.dw-pill[data-ds="ADVS"]')
    assert any(u.endswith("/web/samples/advs.js") for u in page.watch.requests)


# ---------------------------------------------------------------------------
# Data & Settings pages with the local engine
# ---------------------------------------------------------------------------


def test_data_page_studies_compare_and_drift(page, app_server):
    open_app(page, app_server)
    go(page, "data")
    studies = page.locator('select[data-bind="sources.study"] option').evaluate_all("os => os.map(o => o.value)")
    assert {"ZEAL-001-SDTM-QC", "STUDY-001-CUTS", "LUMEN-ONCOLOGY-QC", "LUMEN-NEUROLOGY"} <= set(studies)

    page.select_option('select[data-bind="sources.study"]', "ZEAL-001-SDTM-QC")
    assert page.input_value('input[data-bind="sources.baseline"]').endswith("qc_adsl.csv")
    page.click("[data-action=run-compare]")
    wait_idle(page)
    page.wait_for_selector('.dw-pill[data-ds="ADSL"]')
    assert page.inner_text("#overall-verdict") == "FAIL"
    tab(page, "cells")
    assert page.locator("tr[data-detail=row] td.dw-mono").all_inner_texts().count("AGEGR1") == 1

    go(page, "data")
    page.select_option('select[data-bind="sources.study"]', "STUDY-001-CUTS")
    assert "is-active" in page.get_attribute('[data-action=mode][data-mode="drift"]', "class")
    page.click("[data-action=run-drift]")
    wait_idle(page)
    page.wait_for_selector("tr[data-detail=alert]")
    assert page.inner_text("#overall-verdict") == "FAIL"

    go(page, "data")
    page.select_option('select[data-bind="sources.study"]', "LUMEN-ONCOLOGY-QC")
    page.fill('input[data-bind="sources.dataset"]', "ADTTE")
    page.click("[data-action=run-compare]")
    wait_idle(page)
    page.wait_for_selector('.dw-pill[data-ds="ADTTE"]')
    tab(page, "cells")
    assert page.locator("thead th.dw-keycol").all_inner_texts() == ["USUBJID", "PARAMCD"]
    assert page.locator("tr[data-detail=row]").count() == 1  # the flipped OS event


def test_data_page_lumen_study_full_compare(page, app_server):
    open_app(page, app_server)
    go(page, "data")
    page.select_option('select[data-bind="sources.study"]', "LUMEN-ONCOLOGY-QC")
    page.click("[data-action=run-compare]")
    wait_idle(page)
    page.wait_for_function("document.querySelectorAll('.dw-pill[data-action=ds]').length === 8")
    assert page.inner_text("#overall-verdict") == "FAIL"
    assert visit_every_pill_and_tab(page) >= 8 * 7
    page.click('.dw-pill[data-ds="ADSL"]')
    tab(page, "rules")
    assert "LUMEN-ADSL-AGEGR1" in page.inner_text("#workbench-root")


def test_data_page_browse_and_upload(page, app_server, tmp_path):
    open_app(page, app_server)
    go(page, "data")
    page.click('[data-action=browse][data-target="sources.baseline"]')
    page.wait_for_selector(".dw-modal")
    page.fill('input[data-bind="browser.path"]', str(LUMEN_STUDIES_DIR))
    page.click("[data-action=browse-go]")
    page.wait_for_selector('.dw-browse .dw-count:has-text("Lumen story")')
    page.locator('.dw-browse [data-action=browse-use]', has_text="oncology.html").click()
    assert page.input_value('input[data-bind="sources.baseline"]') == str(LUMEN_STUDIES_DIR / "oncology.html")
    page.click('[data-action=browse][data-target="sources.candidate"]')
    page.fill('input[data-bind="browser.path"]', str(SDTM_DIR))
    page.click("[data-action=browse-go]")
    page.wait_for_selector('.dw-browse [data-action=browse-use]:has-text("dm.csv")')
    page.click("[data-action=browse-close]")

    # Upload two small CSV files into the baseline / candidate slots and compare them
    (tmp_path / "b").mkdir()
    (tmp_path / "c").mkdir()
    (tmp_path / "b" / "lab.csv").write_text("ID,V,W\n1,1.0,a\n2,2.0,b\n", encoding="utf-8")
    (tmp_path / "c" / "lab.csv").write_text("ID,V,W\n1,1.00001,a\n2,3.0,b\n", encoding="utf-8")
    page.set_input_files('input[data-action=upload][data-target="sources.baseline"]', str(tmp_path / "b" / "lab.csv"))
    page.wait_for_selector("text=Uploaded lab.csv (baseline)")
    page.set_input_files('input[data-action=upload][data-target="sources.candidate"]', str(tmp_path / "c" / "lab.csv"))
    page.wait_for_selector("text=Uploaded lab.csv (candidate)")
    assert "zdw-server-" in page.input_value('input[data-bind="sources.candidate"]')
    page.click("[data-action=run-compare]")
    wait_idle(page)
    page.wait_for_selector('.dw-pill[data-ds="LAB"]')
    tab(page, "cells")
    assert page.locator("tr[data-detail=row]").count() == 1  # 1.0 vs 1.00001 is within 0.01%

    # A non-story .html upload is refused with a message
    junk = tmp_path / "page.html"
    junk.write_text("<html></html>", encoding="utf-8")
    go(page, "data")
    page.watch.expect_error("status of 400 (Bad Request)")  # the refused upload answers HTTP 400
    page.set_input_files('input[data-action=upload][data-target="sources.baseline"]', str(junk))
    page.wait_for_selector(".dw-banner-error")
    assert "not a Lumen story" in page.inner_text(".dw-banner-error")


def test_typing_and_tabbing_between_fields_keeps_focus_and_values(page, app_server):
    """Regression: committing a field used to re-render the page and drop the next field's focus
    (and a click on "Run comparison" right after typing was swallowed)."""
    open_app(page, app_server)
    go(page, "data")
    page.click('input[data-bind="sources.dataset"]')
    page.keyboard.type("adsl")
    page.keyboard.press("Tab")
    page.keyboard.type("USUBJID")
    assert page.input_value('input[data-bind="sources.dataset"]') == "adsl"
    assert page.input_value('input[data-bind="sources.keys"]') == "USUBJID"
    assert page.evaluate("document.activeElement.getAttribute('data-bind')") == "sources.keys"
    page.click('input[data-bind="sources.baseline"]')
    page.keyboard.type(str(SDTM_DIR / "dm.csv"))
    page.click('input[data-bind="sources.candidate"]')
    page.keyboard.type(str(SDTM_DIR / "dm.csv"))
    with page.expect_request("**/api/compare") as req:
        page.click("[data-action=run-compare]")  # one click is enough
    sent = req.value.post_data_json
    assert sent["baseline"] == sent["candidate"] == str(SDTM_DIR / "dm.csv") and sent["dataset"] == "ADSL"
    wait_idle(page)
    page.wait_for_selector('.dw-pill[data-ds="ADSL"]')
    # a self-comparison: no differences (dm.csv is no ADSL, so the ADSL contract itself may complain)
    assert " 0 cell diffs" in page.inner_text("#footer-stats")


def test_settings_filter_tolerance_missing_values_apply_and_reset(page, app_server, tmp_path):
    (tmp_path / "b.csv").write_text("ID,V,FL\n1,1.0,Y\n2,2.0,N\n3,0,Y\n", encoding="utf-8")
    (tmp_path / "c.csv").write_text("ID,V,FL\n1,1.001,Y\n2,5.0,N\n3,,Y\n", encoding="utf-8")
    open_app(page, app_server)
    go(page, "data")
    page.fill('input[data-bind="sources.baseline"]', str(tmp_path / "b.csv"))
    page.fill('input[data-bind="sources.candidate"]', str(tmp_path / "c.csv"))
    page.fill('input[data-bind="sources.keys"]', "ID")
    page.click("[data-action=run-compare]")
    wait_idle(page)
    tab(page, "cells")
    assert page.locator("tr[data-detail=row]").count() == 3

    go(page, "settings")
    page.fill('input[data-bind="settings.filter"]', 'FL ==')
    page.click("[data-action=check-filter]")
    page.wait_for_selector(".dw-warn-text")
    page.click('[data-action=filter-example][data-value="SAFFL == \\"Y\\""]')
    page.fill('input[data-bind="settings.filter"]', 'FL == "Y"')
    page.click("[data-action=check-filter]")
    page.wait_for_selector("text=Valid. Uses column(s): FL.")
    page.fill('input[data-bind="settings.rel_tol_percent"]', "1")
    page.check('input[name="settings.null_policy.zero"][value="na"]')
    page.fill('textarea[data-bind="settings.column_tolerances"]', "V = abs 0.0001, rel 0")
    page.dispatch_event('textarea[data-bind="settings.column_tolerances"]', "change")
    assert "overrides for V" in page.inner_text("#workbench-root")
    with page.expect_request("**/api/compare") as req:
        page.click("[data-action=apply-settings]")
    sent = req.value.post_data_json["settings"]
    assert sent["filter"] == 'FL == "Y"' and sent["rel_tol_percent"] == 1
    assert sent["null_policy"]["zero"] == "na" and sent["column_tolerances"] == {"V": {"abs_tol": 0.0001, "rel_tol": 0}}
    wait_idle(page)
    tab(page, "cells")
    # rows FL == "Y" only: ID 1 differs by 0.001 (> the V override abs 0.0001, rel 0; the 1% default would
    # accept it); ID 3: 0 vs missing is equal because 0 counts as missing; ID 2 is filtered out
    assert page.locator("tr[data-detail=row] td.dw-mono").first.inner_text() == "1"
    assert page.locator("tr[data-detail=row]").count() == 1

    go(page, "settings")
    page.click("[data-action=reset-settings]")
    assert page.input_value('input[data-bind="settings.rel_tol_percent"]') == "0.01"
    assert page.input_value('input[data-bind="settings.filter"]') == ""
    assert page.is_checked('input[name="settings.null_policy.zero"][value="value"]')


# ---------------------------------------------------------------------------
# CLI-exported reports: offline (file://) and over HTTP
# ---------------------------------------------------------------------------


def test_app_without_engine_is_a_viewer(page, tmp_path):
    """`serve --no-api` (or the app opened from disk) works as a pure viewer, without failed requests."""
    srv = _serve(REPO, api=False)
    try:
        page.goto(f"http://127.0.0.1:{srv.server_address[1]}/index.html")
        page.wait_for_function("document.getElementById('overall-verdict').textContent !== 'LOADING'")
        page.wait_for_selector(".dw-engine:not(.dw-engine-on)")
        go(page, "data")
        assert "python3 -m diff_workbench serve" in page.inner_text("#workbench-root")
    finally:
        srv.shutdown()
        srv.server_close()
    page.goto((REPO / "index.html").as_uri())  # file:// - lazily loaded domains use <script> tags
    page.wait_for_function("document.getElementById('overall-verdict').textContent !== 'LOADING'")
    page.select_option("#domain-add", "ADPC")
    page.wait_for_selector('.dw-pill[data-ds="ADPC"]')
    assert visit_every_pill_and_tab(page) >= 3 * 7


REPORT_KINDS = ["diff_adsl", "diff_adlb", "parity", "drift", "sdtm", "validate", "lumen"]


@pytest.mark.parametrize("kind", REPORT_KINDS)
def test_exported_report_offline_file_protocol(page, reports, kind):
    path = reports[kind]
    page.goto(path.as_uri())
    page.wait_for_function("document.getElementById('overall-verdict').textContent !== 'LOADING'")
    expected = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    embedded = page.evaluate("window.__DIFF_REPORT__")
    assert page.inner_text("#overall-verdict") == expected["verdict"] == embedded["verdict"]
    assert page.inner_text("#report-title") == expected["title"] == embedded["title"]
    views = visit_every_pill_and_tab(page)
    assert views >= (1 if kind in ("drift", "validate") else 7)
    assert set(urlsplit(u).scheme for u in page.watch.requests) <= {"file", "data", "blob"}
    details = page.locator("tr[data-action=detail]")
    if details.count():
        details.first.click()
        page.wait_for_selector(".dw-drawer")
        page.click("[data-action=close-detail]")
    page.click("#btn-theme")
    if embedded["datasets"]:
        with page.expect_download() as dl:
            page.click("#btn-export-csv")
        assert Path(dl.value.path()).read_text(encoding="utf-8").startswith("dataset,")
    with page.expect_download() as dl:
        page.click("#btn-export-json")
    assert json.loads(Path(dl.value.path()).read_text(encoding="utf-8"))["verdict"] == expected["verdict"]
    # The CLI's own JSON output imports into the same viewer (incl. the raw `drift --json` document)
    page.set_input_files("#json-file-input", str(path.with_suffix(".json")))
    page.wait_for_function("document.getElementById('overall-verdict').textContent !== 'LOADING'")
    assert page.locator(".dw-banner-error").count() == 0
    assert page.inner_text("#report-title") == expected["title"]
    if kind == "drift":
        tab(page, "drift")
        assert page.locator("tr[data-detail=alert]").count() == len(expected["alerts"])


def test_exported_reports_over_http(page, reports, reports_server):
    for kind in ("diff_adlb", "lumen", "drift"):
        page.goto(f"{reports_server}/{reports[kind].name}")
        page.wait_for_function("document.getElementById('overall-verdict').textContent !== 'LOADING'")
        assert visit_every_pill_and_tab(page) >= 1
    assert all(urlsplit(u).hostname == "127.0.0.1" for u in page.watch.requests)
    page.goto(f"{reports_server}/lumen.html")
    page.wait_for_selector('.dw-pill[data-ds="ADQS"]')
    assert len(pills(page).all_inner_texts()) == 8
