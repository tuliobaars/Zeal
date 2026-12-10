# SPDX-License-Identifier: MIT
"""Headless Playwright E2E tests for the offline web UI.

Covers: offline-only asset loading and Zeal tokens, Protocol/SAP import (dry-run preview
gate), the v1-vs-v2 diff viewer, impact flags, the actor switcher and the programmer /
validator QC sign-off controls, negative security checks (401/403, escaping, hidden
controls), and the self-contained static HTML export opened from file://.

Requires ``pip install playwright`` and ``python -m playwright install chromium``;
skipped automatically when either is missing.
"""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
import re
import threading
from typing import Any

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import Browser, Page, expect, sync_playwright  # noqa: E402

from protocol_tracker import exporter, protocol_import as PI, protocol_parser as P, server  # noqa: E402
from protocol_tracker import deliverables as D  # noqa: E402
from protocol_tracker.db import TrackerDatabase  # noqa: E402
from protocol_tracker.synthetic import synthetic_document  # noqa: E402

pytestmark = pytest.mark.ui
PW = "ui-password-1"
STUDY = "ACME-ONC-402"
LOCAL = re.compile(r"^(http://(127\.0\.0\.1|localhost)(:\d+)?/|file://|data:|blob:|about:)")
NON_LOCAL = re.compile(r"^(?!http://(127\.0\.0\.1|localhost)(:\d+)?/|file://|data:|blob:|about:)")


# ---- fixtures ---------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def chromium() -> Iterator[Browser]:
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Exception as exc:  # noqa: BLE001 - browsers not installed
            pytest.skip(f"Chromium is not available for Playwright: {exc}")
        yield browser
        browser.close()


class UI:
    """A page plus the evidence the tests assert on: console errors and attempted network requests."""

    def __init__(self, page: Page, base: str, db: TrackerDatabase) -> None:
        self.page, self.base, self.db = page, base, db
        self.errors: list[str] = []  # JavaScript errors: always a test failure
        self.http_errors: list[str] = []  # Chromium logs expected 4xx responses as console errors
        self.external: list[str] = []

        def on_console(msg: Any) -> None:
            if msg.type != "error":
                return
            (self.http_errors if msg.text.startswith("Failed to load resource") else self.errors).append(msg.text)

        page.on("console", on_console)
        page.on("pageerror", lambda e: self.errors.append(str(e)))

        def on_request(req: Any) -> None:  # passive evidence for every request
            if not LOCAL.match(req.url) and req.url not in self.external:
                self.external.append(req.url)

        page.on("request", on_request)
        # Intercept (and abort) only non-local URLs, so local traffic never round-trips through Python.
        page.route(NON_LOCAL, lambda route: route.abort())

    def open(self, path: str = "/") -> None:
        self.page.goto(self.base + path)

    def wait_grid(self) -> None:
        self.page.wait_for_selector("#pt-deliv-grid tr[data-deliv-id]")

    def row(self, code: str) -> Any:
        return self.page.locator(f"#pt-deliv-grid tr[data-deliv-id]:has(span.zt-out:text-is('{code}'))")

    def open_deliverable(self, code: str) -> None:
        self.row(code).click()
        expect(self.page.locator("#pt-deliv-drawer .pt-drawer-head .zt-out")).to_have_text(code)

    def sign_in(self, username: str, password: str = PW, *, via_menu: bool = True) -> None:
        page = self.page
        if via_menu and page.locator("#pt-actor-btn").count():
            page.click("#pt-actor-btn")
            page.click("[data-actor-cmd=signin]")
        page.fill("#si-user", username)
        page.fill("#si-pass", password)
        page.click("#si-go")
        expect(page.locator("#pt-actor-name")).to_have_text(username)

    def token(self, username: str) -> str:
        return self.page.evaluate(
            "u => JSON.parse(sessionStorage.getItem('zeal:sessions')).sessions[u].token", username
        )

    def api(self, method: str, path: str, body: dict | None = None, token: str | None = None) -> dict:
        return self.page.evaluate(
            """async ([m, p, b, t]) => {
                 const h = {"Content-Type": "application/json"};
                 if (t) h["Authorization"] = "Bearer " + t;
                 const r = await fetch(p, {method: m, headers: h, body: b ? JSON.stringify(b) : undefined});
                 return {status: r.status, body: await r.json()};
               }""",
            [method, path, body, token],
        )

    def assert_clean(self) -> None:
        assert self.errors == [], f"browser console errors: {self.errors}"
        assert self.external == [], f"non-local requests attempted: {self.external}"


@pytest.fixture
def app(seeded_db: TrackerDatabase, fast_passwords: None) -> Iterator[tuple[str, TrackerDatabase]]:
    for name in ("protocol_v1.md", "sap_v1.docx"):
        PI.import_document(seeded_db, P.parse_file(synthetic_document(f"acme_onc_402_{name}")), actor="lead")
    httpd = server.create_server(seeded_db, host="127.0.0.1", port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}", seeded_db
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


@pytest.fixture
def ui(chromium: Browser, app: tuple[str, TrackerDatabase]) -> Iterator[UI]:
    context = chromium.new_context(viewport={"width": 1500, "height": 950}, accept_downloads=True)
    page = context.new_page()
    page.set_default_timeout(10_000)
    harness = UI(page, *app)
    try:
        yield harness
    finally:
        context.close()


def select_study(ui: UI, code: str = STUDY) -> None:
    option = ui.page.locator("#pt-study-select option", has_text=code)
    ui.page.select_option("#pt-study-select", option.first.get_attribute("value"))
    expect(ui.row("T-14.1.1")).to_be_visible()


# ---- offline shell & Zeal tokens --------------------------------------------------------------------

def test_offline_shell_tokens_and_theme(ui: UI) -> None:
    ui.open()
    ui.wait_grid()
    page = ui.page
    assert page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--zl-accent').trim()") == "#91E0B7"
    accent_bg = page.evaluate("getComputedStyle(document.querySelector('.pt-nav-btn[aria-selected=true]')).backgroundColor")
    assert accent_bg == "rgb(145, 224, 183)"  # mint accent applied through the token
    expect(page.locator("#pt-actor")).to_contain_text("Single-user mode")
    expect(page.locator("#pt-badge-flags")).to_have_text("0")
    page.click("#pt-theme-btn")
    assert page.get_attribute("html", "data-zl-theme") == "dark"
    page.reload()
    ui.wait_grid()
    assert page.get_attribute("html", "data-zl-theme") == "dark"  # persisted locally
    ui.assert_clean()


# ---- protocol import, diff viewer, flags ------------------------------------------------------------

def import_via_ui(ui: UI, filename: str) -> None:
    page = ui.page
    page.click("button[data-view=protocols]")
    page.click("#pt-btn-import-protocol")
    expect(page.locator("#imp-go")).to_be_disabled()
    page.set_input_files("#imp-file", str(synthetic_document(filename)))
    page.click("#imp-go", force=True)  # clicking a disabled button must do nothing
    page.click("#imp-preview")
    expect(page.locator("#imp-report")).to_be_visible()
    expect(page.locator("#imp-go")).to_be_enabled()
    page.click("#imp-go")
    expect(page.locator("#pt-modal-backdrop")).to_be_hidden()


def test_protocol_import_preview_diff_and_flags(ui: UI) -> None:
    db = ui.db
    ae = D.list_deliverables(db, query="T-14.3.1")[0]
    for status in ("In progress", "Ready for QC", "In QC", "Done"):
        D.transition_status(db, ae.id, status)
    ui.open()
    ui.wait_grid()
    page = ui.page

    page.click("button[data-view=protocols]")
    page.click("#pt-btn-import-protocol")
    page.set_input_files("#imp-file", str(synthetic_document("acme_onc_402_protocol_v2.docx")))
    page.click("#imp-preview")
    report = page.locator("#imp-report")
    expect(report).to_contain_text("Protocol v1.0 -> v2.0")
    expect(report).to_contain_text("added 1 (zlm)")
    expect(report.locator(".zt-pill", has_text="reqc")).to_be_visible()
    assert D.get_deliverable(db, ae.id).status == "Done" and db.list_audit(action="flag_raised") == []  # dry run
    page.click("#pt-modal-close")

    import_via_ui(ui, "acme_onc_402_protocol_v2.docx")
    view = page.locator("#pt-diff-view")
    expect(view.locator(".pt-diff-head h3")).to_have_text("Protocol v1.0 -> v2.0")
    arm = view.locator("[data-section=arms] .pt-chg-added[data-change-key=zlm]")
    expect(arm).to_contain_text("Zealumab Monotherapy")
    expect(arm.locator(".pt-lvl-major")).to_be_visible()
    expect(view.locator("[data-section=milestones] [data-change-key=DBL]")).to_contain_text("+91 days")
    expect(view.locator("[data-section=metadata] [data-change-key=target_enrollment]")).to_contain_text("450")
    impact = view.locator("tr[data-impact='T-14.3.1']")
    expect(impact.locator(".zt-pill", has_text="stale")).to_be_visible()
    expect(impact.locator(".zt-pill", has_text="reqc")).to_be_visible()
    expect(page.locator("#pt-versions .pt-version")).to_have_count(3)
    flags = page.locator("#pt-flags-panel .pt-flag")
    before = flags.count()
    assert before >= 9

    first = flags.first
    first.locator("[data-flag-resolve]").click()
    page.click("#pf-ok")  # note is required
    expect(page.locator("#pt-form-msg")).to_contain_text("required")
    page.fill("#pf-note", "Reviewed in UI test")
    page.click("#pf-ok")
    expect(flags).to_have_count(before - 1)
    assert db.list_audit(action="flag_resolved")[0].new_value["resolution"] == "Reviewed in UI test"

    page.select_option("#pt-diff-type", "sap")
    expect(view).to_contain_text("At least two stored SAP versions")
    import_via_ui(ui, "acme_onc_402_sap_v2.md")
    page.select_option("#pt-diff-type", "sap")
    expect(view.locator("[data-section=shells] .pt-chg-removed[data-change-key='F-14.2.2']")).to_be_visible()
    expect(view.locator("[data-section=shells] [data-change-key='T-14.3.1'] .pt-lvl-minor")).to_be_visible()
    view.locator("tr[data-impact='F-14.2.2'] [data-open-deliv]").click()
    expect(page.locator("#pt-deliv-drawer .pt-drawer-head .zt-out")).to_have_text("F-14.2.2")
    expect(page.locator(".pt-flags-inline")).to_contain_text("removed")
    ui.assert_clean()


def test_import_rejects_unsupported_files(ui: UI, tmp_path: Path) -> None:
    bogus = tmp_path / "protocol.pdf"
    bogus.write_bytes(b"%PDF-1.7 not really")
    ui.open()
    ui.wait_grid()
    page = ui.page
    page.click("button[data-view=protocols]")
    page.click("#pt-btn-import-protocol")
    page.click("#imp-preview")
    expect(page.locator("#pt-form-msg")).to_contain_text("Choose a .md or .docx file")
    page.set_input_files("#imp-file", str(bogus))
    page.click("#imp-preview")
    expect(page.locator("#pt-form-msg")).to_contain_text("PDF is not supported")
    expect(page.locator("#imp-go")).to_be_disabled()
    assert any("400" in e for e in ui.http_errors)
    ui.assert_clean()


# ---- multi-user: actor switcher & QC sign-off -------------------------------------------------------

def bootstrap_team(ui: UI) -> None:
    page = ui.page
    page.click("#pt-enable-multi")
    page.fill("#bs-user", "lead@acme.test")
    page.fill("#bs-pass", PW)
    page.fill("#bs-pass2", PW + "x")
    page.click("#bs-go")
    expect(page.locator("#pt-form-msg")).to_contain_text("do not match")
    page.fill("#bs-pass2", PW)
    page.click("#bs-go")
    expect(page.locator("#pt-actor-name")).to_have_text("lead@acme.test")
    page.click("#pt-actor-btn")
    page.click("[data-actor-cmd=users]")
    for name, role in (("prog@acme.test", "programmer"), ("val@acme.test", "validator")):
        page.fill("#nu-user", name)
        page.fill("#nu-pass", PW)
        page.check(f"[data-new-role={role}]")
        page.click("#nu-add")
        expect(page.locator(f"tr[data-user-row='{name}']")).to_be_visible()
    page.click("#nu-close")


def test_actor_switcher_and_dual_signature_qc(ui: UI) -> None:
    ui.open()
    ui.wait_grid()
    page = ui.page
    bootstrap_team(ui)
    select_study(ui)

    ui.open_deliverable("T-14.1.2")
    page.select_option("#pt-assign-owner", "prog@acme.test")
    page.select_option("#pt-assign-qc", "val@acme.test")
    page.click("[data-assign-save]")
    expect(page.locator(".za-toast", has_text="Assignment saved")).to_be_visible()

    ui.sign_in("prog@acme.test")
    expect(page.locator("#pt-btn-new-deliv")).to_be_hidden()  # lead-only controls disappear
    ui.open_deliverable("T-14.1.2")
    transitions = page.locator("#pt-deliv-drawer [data-transition]")
    assert set(transitions.all_inner_texts()) == {"\u2192 In progress", "\u2192 Blocked"}  # never QC states or Done
    page.click("[data-transition='In progress']")
    ui.open_deliverable("T-14.1.2")
    expect(page.locator("[data-qc-action=start]")).to_have_count(0)
    expect(page.locator("[data-qc-action=approve]")).to_have_count(0)
    page.click("[data-qc-action=submit]")
    expect(ui.row("T-14.1.2").locator(".zt-pill").first).to_have_text("Ready for QC")

    ui.sign_in("val@acme.test")
    ui.open_deliverable("T-14.1.2")
    page.click("[data-qc-action=start]")
    expect(page.locator(".pt-check")).to_have_count(5)
    approve = page.locator("[data-qc-action=approve]")
    expect(approve).to_be_disabled()
    expect(page.locator("#pt-qc-blockers")).to_contain_text("checklist items not yet checked")

    page.click("[data-qc-action=finding]")
    page.fill("#pf-description", "Age category boundaries differ from the shell")
    page.click("#pf-ok")
    expect(page.locator(".pt-finding")).to_contain_text("Age category")
    for item in page.locator(".pt-check").all():
        item.locator("[data-result=pass]").click()
        expect(item.locator(".pt-check-res")).to_have_text("pass")
    expect(approve).to_be_disabled()
    expect(page.locator("#pt-qc-blockers")).to_contain_text("not closed")

    page.click("[data-qc-action=reject]")
    page.fill("#pf-comment", "Please fix the age categories")
    page.click("#pf-ok")
    expect(ui.row("T-14.1.2").locator(".zt-pill").first).to_have_text("QC issues")

    # switch back to the programmer through the actor menu (both sessions stay signed in)
    page.click("#pt-actor-btn")
    page.click("[data-switch-actor='prog@acme.test']")
    expect(page.locator("#pt-actor-name")).to_have_text("prog@acme.test")
    ui.open_deliverable("T-14.1.2")
    page.click("[data-finding=resolve]")
    page.fill("#pf-resolution", "Aligned categories with the shell")
    page.click("#pf-ok")
    page.click("[data-qc-action=submit]")
    expect(ui.row("T-14.1.2").locator(".zt-pill").first).to_have_text("Ready for QC")

    page.click("#pt-actor-btn")
    page.click("[data-switch-actor='val@acme.test']")
    ui.open_deliverable("T-14.1.2")
    page.click("[data-qc-action=start]")
    page.click("[data-finding=close]")
    for item in page.locator(".pt-check").all():
        item.locator("[data-result=pass]").click()
        expect(item.locator(".pt-check-res")).to_have_text("pass")
    expect(approve).to_be_enabled()
    approve.click()
    expect(ui.row("T-14.1.2").locator(".zt-pill").first).to_have_text("Done")
    ui.open_deliverable("T-14.1.2")
    sigs = page.locator("#pt-qc-panel .pt-sig")
    expect(sigs).to_have_count(3)  # cycle 1 programmer (superseded), cycle 2 programmer + validator
    expect(sigs.nth(2)).to_contain_text("val@acme.test")
    ui.assert_clean()


def test_security_negative_checks(ui: UI) -> None:
    ui.open()
    ui.wait_grid()
    page = ui.page
    # stored-XSS probe: a hostile title must render as text
    xss = '<img src=x onerror="window.__pwned=1">Evil'
    status = ui.api("POST", "/api/deliverables", {"study_code": STUDY, "code": "X-1", "title": xss})["status"]
    assert status == 201
    page.reload()
    ui.wait_grid()
    page.fill("#pt-deliv-search", "X-1")
    ui.open_deliverable("X-1")
    expect(page.locator("#pt-deliv-drawer h2")).to_have_text(xss)
    assert page.evaluate("window.__pwned === undefined") and page.locator("#pt-deliv-drawer img").count() == 0

    bootstrap_team(ui)
    lead_token = ui.token("lead@acme.test")
    ui.sign_in("prog@acme.test")
    prog_token = ui.token("prog@acme.test")
    did = D.list_deliverables(ui.db, query="T-14.1.1")[0].id
    # server-side enforcement holds even when a client crafts requests the UI hides
    for method, path, body in (
        ("POST", f"/api/deliverables/{did}/status", {"status": "Done"}),
        ("POST", f"/api/deliverables/{did}/qc/approve", None),
        ("POST", "/api/users", {"username": "evil@x.test", "password": PW, "roles": ["lead"]}),
        ("POST", f"/api/deliverables/{did}/status", {"status": "Blocked", "actor": "lead@acme.test"}),
    ):
        res = ui.api(method, path, body, prog_token)
        assert res["status"] == 403, (path, res)
    assert ui.api("GET", "/api/snapshot")["status"] == 401
    assert ui.api("GET", "/api/snapshot", token="ptk_forged")["status"] == 401
    assert ui.api("GET", "/api/snapshot", token=lead_token)["status"] == 200

    # a fresh tab must sign in before it sees any data; a wrong password is reported inline
    fresh = page.context.new_page()
    fresh.goto(ui.base + "/")
    expect(fresh.locator("#pt-modal-title")).to_have_text("Sign in to the tracker")
    expect(fresh.locator("#pt-deliv-grid tr[data-deliv-id]")).to_have_count(0)
    fresh.fill("#si-user", "prog@acme.test")
    fresh.fill("#si-pass", "wrong-password")
    fresh.click("#si-go")
    expect(fresh.locator("#pt-form-msg")).to_contain_text("Invalid username or password")
    fresh.close()
    denials = ui.db.list_audit(action="access_denied")
    assert len(denials) == 4 and {e.actor for e in denials} == {"prog@acme.test"}
    assert [e.detail for e in ui.db.list_audit(action="login_failed")] == ["bad password"]
    assert any("403" in e for e in ui.http_errors) and any("401" in e for e in ui.http_errors)
    ui.assert_clean()


# ---- static offline export --------------------------------------------------------------------------

def test_static_export_works_from_file_url(chromium: Browser, app: tuple[str, TrackerDatabase],
                                          tmp_path: Path) -> None:
    _, db = app
    for name in ("protocol_v2.md", "sap_v2.docx"):
        PI.import_document(db, P.parse_file(synthetic_document(f"acme_onc_402_{name}")), actor="lead")
    out = exporter.export_html(db, tmp_path / "offline.html")
    html = out.read_text(encoding="utf-8")
    assert not re.findall(r"https?://", html) and "--zl-accent:" in html
    context = chromium.new_context(viewport={"width": 1500, "height": 950})
    page = context.new_page()
    try:
        harness = UI(page, out.as_uri(), db)
        page.goto(out.as_uri())
        harness.wait_grid()
        expect(page.locator("#pt-mode-badge")).to_have_text("offline snapshot")
        expect(page.locator("#pt-actor")).to_contain_text("Read-only snapshot")
        for hidden in ("#pt-btn-new-deliv", "#pt-btn-import-csv", "#pt-btn-import-protocol"):
            expect(page.locator(hidden)).to_be_hidden()
        page.click("button[data-view=protocols]")
        view = page.locator("#pt-diff-view")
        expect(view.locator(".pt-diff-head h3")).to_have_text("Protocol v1.0 -> v2.0")
        expect(page.locator("#pt-diff-from")).to_be_disabled()
        page.select_option("#pt-diff-type", "sap")
        expect(view.locator("[data-change-key='F-14.2.2']")).to_be_visible()
        expect(page.locator("#pt-flags-panel [data-flag-resolve]")).to_have_count(0)
        page.click("button[data-view=tracker]")
        page.fill("#pt-deliv-search", "T-14.1.1")
        harness.open_deliverable("T-14.1.1")
        expect(page.locator("#pt-deliv-drawer [data-transition]")).to_have_count(0)
        expect(page.locator("#pt-qc-panel")).to_contain_text("No e-signatures recorded")
        harness.assert_clean()
    finally:
        context.close()


# ---- AC6: the whole acceptance story against the real CLI server process ---------------------------

@pytest.fixture
def cli_server(tmp_path: Path) -> Iterator[str]:
    """`python -m protocol_tracker serve --port 0`, exactly as a user runs it (separate process)."""
    import os
    import subprocess
    import sys

    project = Path(__file__).resolve().parent.parent
    env = {**os.environ, "PYTHONPATH": str(project)}
    env.pop("PROTOCOL_TRACKER_DB", None)
    proc = subprocess.Popen(
        [sys.executable, "-m", "protocol_tracker", "--db", str(tmp_path / "tracker.db"), "serve", "--port", "0"],
        cwd=tmp_path, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    try:
        line = proc.stdout.readline() if proc.stdout else ""
        match = re.search(r"http://127\.0\.0\.1:(\d+)", line)
        assert match, f"server did not start: {line!r}"
        yield f"http://127.0.0.1:{match.group(1)}"
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_acceptance_against_cli_server_process(chromium: Browser, cli_server: str) -> None:
    context = chromium.new_context(viewport={"width": 1500, "height": 950})
    page = context.new_page()
    page.set_default_timeout(15_000)
    ui = UI(page, cli_server, None)  # type: ignore[arg-type]
    try:
        ui.open()
        page.wait_for_selector("#pt-actor")
        page.click("button[data-view=protocols]")
        expect(page.locator("#pt-synthetic li")).to_have_count(8)  # synthetic documents are one click away

        # AC1: import v1 (bundled example, Markdown) and its SAP (file upload, Word)
        def import_doc(example: str | None = None, upload: str | None = None) -> None:
            page.click("#pt-btn-import-protocol")
            if example:
                page.select_option("#imp-example", example)
                expect(page.locator("#pt-form-msg")).to_contain_text("Loaded example")
            else:
                page.set_input_files("#imp-file", str(synthetic_document(upload or "")))
            page.click("#imp-preview")
            expect(page.locator("#imp-report")).to_be_visible()
            page.click("#imp-go")
            expect(page.locator("#pt-modal-backdrop")).to_be_hidden()

        import_doc(example="acme_onc_402_protocol_v1.md")
        import_doc(upload="acme_onc_402_sap_v1.docx")
        expect(page.locator("#pt-versions .pt-version")).to_have_count(2)

        # work has started on one output before the amendment arrives
        page.click("button[data-view=tracker]")
        page.fill("#pt-deliv-search", "T-14.3.1")
        ui.open_deliverable("T-14.3.1")
        page.click("[data-transition='In progress']")
        expect(ui.row("T-14.3.1").locator(".zt-pill").first).to_have_text("In progress")

        # AC1 + AC2: import v2 (.docx) -> structured diff with impacted deliverables flagged
        page.click("button[data-view=protocols]")
        import_doc(example="acme_onc_402_protocol_v2.docx")
        view = page.locator("#pt-diff-view")
        expect(view.locator(".pt-diff-head h3")).to_have_text("Protocol v1.0 -> v2.0")
        expect(view.locator("[data-section=arms] [data-change-key=zlm] .pt-lvl-major")).to_be_visible()
        expect(view.locator("tr[data-impact='T-14.3.1'] .zt-pill", has_text="stale")).to_be_visible()
        expect(page.locator("#pt-flags-panel .pt-flag").first).to_be_visible()
        assert int(page.inner_text("#pt-badge-flags")) >= 8

        # AC3: multi-user mode; only a *different*, assigned validator can close the output
        page.click("button[data-view=tracker]")
        bootstrap_team(ui)
        page.fill("#pt-deliv-search", "T-14.3.1")
        ui.open_deliverable("T-14.3.1")
        page.select_option("#pt-assign-owner", "prog@acme.test")
        page.select_option("#pt-assign-qc", "val@acme.test")
        page.click("[data-assign-save]")
        expect(page.locator(".za-toast", has_text="Assignment saved")).to_be_visible()
        ui.sign_in("prog@acme.test")
        page.fill("#pt-deliv-search", "T-14.3.1")
        ui.open_deliverable("T-14.3.1")
        page.click("[data-qc-action=submit]")
        expect(ui.row("T-14.3.1").locator(".zt-pill").first).to_have_text("Ready for QC")
        did = page.get_attribute("#pt-qc-panel", "data-deliv")
        prog_token = ui.token("prog@acme.test")
        assert ui.api("POST", f"/api/deliverables/{did}/qc/approve", None, prog_token)["status"] == 403
        forced = ui.api("POST", f"/api/deliverables/{did}/status", {"status": "Done", "force": True}, prog_token)
        assert forced["status"] == 403 and "QC sign-off workflow" in forced["body"]["error"]  # even forced
        ui.sign_in("val@acme.test")
        page.fill("#pt-deliv-search", "T-14.3.1")
        ui.open_deliverable("T-14.3.1")
        page.click("[data-qc-action=start]")
        # T-14.3.1 is "Independent programming": the checklist adds a double-programming item (6 total)
        expect(page.locator(".pt-check")).to_have_count(6)
        expect(page.locator("[data-qc-action=approve]")).to_be_disabled()
        for item in page.locator(".pt-check").all():
            item.locator("[data-result=pass]").click()
            expect(item.locator(".pt-check-res")).to_have_text("pass")
        page.click("[data-qc-action=approve]")
        expect(ui.row("T-14.3.1").locator(".zt-pill").first).to_have_text("Done")
        ui.open_deliverable("T-14.3.1")
        expect(page.locator("#pt-qc-panel .pt-sig")).to_have_count(2)
        expect(page.locator("#pt-qc-panel")).to_contain_text("prog@acme.test")
        expect(page.locator("#pt-qc-panel")).to_contain_text("val@acme.test")
        assert ui.errors == [] and ui.external == []
    finally:
        context.close()


# ---- Embedded in the main Zeal program (WSGI mount + single sign-on) ---------------------------------

def test_embedded_in_zeal_under_prefix_with_sso(chromium: Browser, db: TrackerDatabase, fast_passwords: None) -> None:
    from wsgiref.simple_server import WSGIRequestHandler, make_server

    from protocol_tracker import zeal_plugin
    from tests.test_integration import ZEAL_USERS, zeal_host

    class Quiet(WSGIRequestHandler):
        def log_message(self, *args: Any) -> None:
            return

    tracker = zeal_plugin.create_zeal_app(db, get_user=lambda env: env.get("zeal.user"),
                                          get_roles=lambda name: ZEAL_USERS.get(name, []))
    httpd = make_server("127.0.0.1", 0, zeal_host(tracker), handler_class=Quiet)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    context = chromium.new_context(viewport={"width": 1400, "height": 900})
    context.add_cookies([{"name": "zeal_session", "value": "boss", "url": base}])
    page = context.new_page()
    try:
        ui = UI(page, base, db)
        api_paths: list[str] = []
        page.on("request", lambda r: api_paths.append(r.url[len(base):]) if "/api/" in r.url else None)
        page.goto(base + "/protocols/")
        expect(page.locator("#pt-actor-name")).to_have_text("boss")
        expect(page.locator("#pt-actor")).to_contain_text("via host")
        expect(page.locator(".pt-brand")).to_be_hidden()  # embed mode: Zeal renders the chrome
        expect(page.locator("#pt-modal-backdrop")).to_be_hidden()  # no tracker sign-in under SSO
        page.click("button[data-view=protocols]")
        page.click("#pt-btn-import-protocol")
        page.select_option("#imp-example", "acme_onc_402_protocol_v1.md")
        expect(page.locator("#pt-form-msg")).to_contain_text("Loaded example")
        page.click("#imp-preview")
        page.click("#imp-go")
        expect(page.locator("#pt-versions .pt-version")).to_have_count(1)
        assert api_paths and all(p.startswith("/protocols/api/") for p in api_paths), api_paths
        # theme follows Zeal: another same-origin page (Zeal itself) flips the shared key
        other = context.new_page()
        other.goto(base + "/")
        other.evaluate("localStorage.setItem('zeal:theme', 'dark')")
        expect(page.locator("html")).to_have_attribute("data-zl-theme", "dark")
        ui.assert_clean()
    finally:
        context.close()
        httpd.shutdown()
        httpd.server_close()
