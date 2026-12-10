# SPDX-License-Identifier: MIT
"""Tests for deterministic seeding, JSON/CSV/HTML export, CLI, HTTP server, and frontend asset integrity."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
import re
from urllib.request import Request, urlopen

import pytest

from protocol_tracker import cli, exporter, seed, server
from protocol_tracker.db import TrackerDatabase

PROJECT_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = PROJECT_ROOT / "web"


class TestDeterministicSeedAndExports:
    def test_seed_is_deterministic_and_idempotent(self) -> None:
        with TrackerDatabase(":memory:") as db1, TrackerDatabase(":memory:") as db2:
            r1 = seed.seed_database(db1, seed=20250101, base_date=dt.date(2026, 6, 15))
            r2 = seed.seed_database(db2, seed=20250101, base_date=dt.date(2026, 6, 15))
            assert r1 == r2

            s1 = exporter.build_snapshot(db1, today=dt.date(2026, 6, 15))
            s2 = exporter.build_snapshot(db2, today=dt.date(2026, 6, 15))
            assert [d["code"] for d in s1["deliverables"]] == [d["code"] for d in s2["deliverables"]]
            assert [d["status"] for d in s1["deliverables"]] == [d["status"] for d in s2["deliverables"]]
            assert s1["dashboard"]["percent"] == s2["dashboard"]["percent"]

            # Re-running seed on db1 does not duplicate studies or deliverables
            again = seed.seed_database(db1, seed=20250101, base_date=dt.date(2026, 6, 15))
            assert again["studies_created"] == 0
            assert again["deliverables_created"] == 0

    def test_json_csv_and_offline_html_exports(self, seeded_db: TrackerDatabase, tmp_path: Path) -> None:
        json_out = exporter.export_json(seeded_db, tmp_path / "snapshot.json", today=dt.date(2026, 6, 15))
        data = json.loads(json_out.read_text(encoding="utf-8"))
        assert data["format"] == exporter.SNAPSHOT_FORMAT
        assert len(data["studies"]) == 3
        assert len(data["catalog"]) >= 180
        assert len(data["deliverables"]) >= 40

        csv_out = exporter.export_csv(seeded_db, tmp_path / "deliverables.csv")
        csv_lines = csv_out.read_text(encoding="utf-8").splitlines()
        assert csv_lines[0].startswith("ID,Study ID,Code,Title")
        assert len(csv_lines) == len(data["deliverables"]) + 1

        html_out = exporter.export_html(seeded_db, tmp_path / "offline_tracker.html", today=dt.date(2026, 6, 15))
        html_text = html_out.read_text(encoding="utf-8")
        assert "<!DOCTYPE html>" in html_text
        assert "window.__TRACKER_MODE__ = 'static';" in html_text
        assert "window.__TRACKER_DATA__ =" in html_text
        assert "--zl-accent:" in html_text
        assert "ZealCatalog" in html_text
        assert "ZealDashboard" in html_text
        assert "ProtocolTracker" in html_text
        # Zero external CDN or remote HTTP links in static bundle
        assert not re.findall(r"https?://", html_text)


class TestCLI:
    def test_cli_full_workflow(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        db_file = str(tmp_path / "cli_test.db")
        assert cli.main(["--db", db_file, "--json", "init"]) == 0
        init_out = json.loads(capsys.readouterr().out)
        assert init_out["catalog_templates"] >= 180

        assert cli.main(["--db", db_file, "--json", "seed", "--seed", "42"]) == 0
        seed_out = json.loads(capsys.readouterr().out)
        assert seed_out["studies_created"] == 3

        assert cli.main(["--db", db_file, "--json", "studies", "list"]) == 0
        studies_out = json.loads(capsys.readouterr().out)
        assert len(studies_out) == 3
        first_code = studies_out[0]["study_code"]

        assert cli.main(["--db", db_file, "--json", "catalog", "list", "--dataset", "ADAE", "--limit", "5"]) == 0
        cat_out = json.loads(capsys.readouterr().out)
        assert len(cat_out) == 5

        assert cli.main([
            "--db", db_file, "--json", "deliverables", "create",
            "--study", first_code, "--code", "T-99.1", "--title", "CLI Test Table", "--auto-spec",
        ]) == 0
        created = json.loads(capsys.readouterr().out)
        did = created["id"]
        assert created["has_spec"] is True

        assert cli.main(["--db", db_file, "--json", "deliverables", "status", str(did), "In progress"]) == 0
        updated = json.loads(capsys.readouterr().out)
        assert updated["status"] == "In progress"

        assert cli.main(["--db", db_file, "--json", "specs", "validate", "--deliverable", str(did)]) == 0
        val_out = json.loads(capsys.readouterr().out)
        assert val_out["valid"] is True

        assert cli.main(["--db", db_file, "--json", "dashboard", "--study", first_code]) == 0
        dash_out = json.loads(capsys.readouterr().out)
        assert dash_out["total"] >= 15

        html_path = tmp_path / "cli_bundle.html"
        assert cli.main(["--db", db_file, "--json", "export", "--format", "html", "--out", str(html_path)]) == 0
        capsys.readouterr()
        assert html_path.exists() and html_path.stat().st_size > 20000


class TestLocalHTTPAPI:
    def test_dispatch_api_endpoints(self, seeded_db: TrackerDatabase) -> None:
        status, body, _ = server.dispatch_api(seeded_db, "GET", "/api/health", {})
        assert status == 200 and body["ok"] is True

        status, body, _ = server.dispatch_api(seeded_db, "GET", "/api/catalog", {"topic": ["Adverse Events"]})
        assert status == 200 and len(body["templates"]) >= 5

        status, body, _ = server.dispatch_api(
            seeded_db,
            "POST",
            "/api/studies",
            {},
            {"study_code": "ACME-API-900", "title": "API Test Trial", "therapeutic_area": "Oncology"},
        )
        assert status == 201
        sid = body["study"]["id"]

        status, body, _ = server.dispatch_api(
            seeded_db,
            "POST",
            "/api/deliverables",
            {},
            {"study_id": sid, "template_id": "DMT01", "from_template": True, "auto_spec": True},
        )
        assert status == 201
        did = body["deliverable"]["id"]

        status, body, _ = server.dispatch_api(
            seeded_db,
            "POST",
            f"/api/deliverables/{did}/status",
            {},
            {"status": "In progress"},
        )
        assert status == 200 and body["deliverable"]["status"] == "In progress"

        status, body, _ = server.dispatch_api(seeded_db, "GET", f"/api/deliverables/{did}/validate", {})
        assert status == 200 and body["validation"]["valid"] is True

        status, body, _ = server.dispatch_api(seeded_db, "GET", "/api/unknown", {})
        assert status == 404

    def test_live_loopback_http_server(self, live_server: tuple[str, TrackerDatabase]) -> None:
        base_url, _ = live_server

        # Static frontend HTML & assets
        with urlopen(f"{base_url}/", timeout=5) as resp:
            assert resp.status == 200
            html_body = resp.read().decode("utf-8")
            assert "Zeal Protocol Tracker" in html_body

        with urlopen(f"{base_url}/zeal_tokens.css", timeout=5) as resp:
            assert resp.status == 200
            assert "--zl-mint-300" in resp.read().decode("utf-8")

        # Live JSON API
        with urlopen(f"{base_url}/api/snapshot", timeout=5) as resp:
            assert resp.status == 200
            snap = json.loads(resp.read().decode("utf-8"))
            assert len(snap["studies"]) == 3
            assert len(snap["deliverables"]) >= 40

        # Live POST mutation
        req = Request(
            f"{base_url}/api/studies/{snap['studies'][0]['id']}/milestones",
            data=json.dumps({"code": "HTTP-MS", "name": "HTTP Milestone", "target_date": "2026-12-01"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req, timeout=5) as resp:
            assert resp.status == 201
            created = json.loads(resp.read().decode("utf-8"))
            assert created["milestone"]["code"] == "HTTP-MS"


class TestFrontendAndOfflineIntegrity:
    def test_required_web_assets_exist_and_are_offline(self) -> None:
        required = [
            "index.html",
            "zeal_tokens.css",
            "zeal_base.css",
            "zeal_board.css",
            "zeal_team.css",
            "zeal_catalog.js",
            "zeal_dashboard.js",
            "zeal_tracker.js",
            "zeal_logo.svg",
            "zeal_mark.svg",
        ]
        for filename in required:
            asset = WEB_DIR / filename
            assert asset.is_file(), f"Missing web asset: {filename}"
            content = asset.read_text(encoding="utf-8")
            # Zero external CDN or remote http(s) URLs (allow standard XML namespace in SVGs)
            stripped = content.replace("http://www.w3.org/2000/svg", "")
            assert not re.findall(r"https?://", stripped), f"External URL found in {filename}"

        # Local bundled font files referenced by zeal_tokens.css exist
        tokens_css = (WEB_DIR / "zeal_tokens.css").read_text(encoding="utf-8")
        for font_rel in re.findall(r"url\('([^']+\.woff2)'\)", tokens_css):
            assert (WEB_DIR / font_rel).is_file(), f"Missing local font asset: {font_rel}"
