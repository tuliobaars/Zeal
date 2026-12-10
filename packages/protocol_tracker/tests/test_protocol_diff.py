# SPDX-License-Identifier: MIT
"""Tests for protocol version snapshots, the v1-vs-v2 diff engine, impact classification and flags."""
from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest

from protocol_tracker import cli, deliverables as D, protocol_diff as X, protocol_import as PI
from protocol_tracker import protocol_parser as P, protocol_versions as PV, server, studies as ST
from protocol_tracker.db import TrackerDatabase
from protocol_tracker.models import NotFoundError, ValidationError
from protocol_tracker.synthetic import SYNTHETIC_DIR, list_synthetic_documents, synthetic_document


def parse(name: str) -> P.ParsedDocument:
    return P.parse_file(synthetic_document(f"acme_onc_402_{name}"))


def md(text: str, name: str = "doc.md") -> P.ParsedDocument:
    return P.parse_markdown(text, source_name=name)


def by_key(diff: X.DocumentDiff, section: str) -> dict[str, X.Change]:
    return {c.key: c for c in diff.section(section)}


# ---- synthetic files --------------------------------------------------------------------------------

def test_all_synthetic_files_live_in_one_place() -> None:
    names = {p.name for p in SYNTHETIC_DIR.iterdir()}
    for kind in ("protocol", "sap"):
        for v in ("v1", "v2"):
            assert {f"acme_onc_402_{kind}_{v}.md", f"acme_onc_402_{kind}_{v}.docx"} <= names
    assert {"study_profiles.json", "build_docx.py", "README.md"} <= names
    assert len(list_synthetic_documents()) == 8
    project = Path(__file__).resolve().parent.parent
    stray = [p for p in project.rglob("*") if p.suffix in (".md", ".docx") and "acme_onc" in p.name
             and p.parent != SYNTHETIC_DIR]
    assert stray == []
    with pytest.raises(FileNotFoundError):
        synthetic_document("../tlg_catalog.json")


# ---- diff engine on the synthetic amendment ---------------------------------------------------------

class TestFixtureDiffs:
    def test_protocol_v1_to_v2(self) -> None:
        d = X.diff_documents(parse("protocol_v1.md"), parse("protocol_v2.docx"))
        assert d.label == "Protocol v1.0 -> v2.0" and d.study_code == "ACME-ONC-402" and not d.warnings
        meta = by_key(d, "metadata")
        assert set(meta) == {"protocol_version", "document_version", "document_date", "allocation",
                             "target_enrollment", "summary"}
        assert (meta["target_enrollment"].fields[0].old, meta["target_enrollment"].fields[0].new) == (450, 520)
        arms = d.section("arms")
        assert [(c.change, c.key, c.level, c.scope) for c in arms] == [("added", "zlm", "major", ("all",))]
        ms = by_key(d, "milestones")
        assert {k: (c.note, c.level) for k, c in ms.items()} == {
            "IA1": ("+92 days", "schedule"), "DBL": ("+91 days", "schedule"), "CSR": ("+92 days", "schedule")}
        assert [(c.change, c.label) for c in d.section("endpoints")] == [
            ("added", "Duration of response (DoR) per RECIST 1.1")]
        assert [(c.change, c.key) for c in d.section("populations")] == [("added", "PPROTFL")]
        assert d.summary() == {"metadata": {"added": 0, "removed": 0, "modified": 6},
                               "arms": {"added": 1, "removed": 0, "modified": 0},
                               "endpoints": {"added": 1, "removed": 0, "modified": 0},
                               "milestones": {"added": 0, "removed": 0, "modified": 3},
                               "populations": {"added": 1, "removed": 0, "modified": 0}}

    def test_sap_v1_to_v2(self) -> None:
        d = X.diff_documents(parse("sap_v1.docx"), parse("sap_v2.md"))
        shells = by_key(d, "shells")
        assert {k: (c.change, c.level) for k, c in shells.items()} == {
            "T-14.3.1": ("modified", "minor"), "F-14.2.2": ("removed", "removed"),
            "T-14.2.1.1": ("added", "info"), "T-14.2.3": ("added", "info")}
        ae = shells["T-14.3.1"]
        assert [f.field for f in ae.fields] == ["title", "footnotes"]
        assert "title -SOC +System Organ Class" in ae.describe()

    @pytest.mark.parametrize("name", ["protocol_v1", "protocol_v2", "sap_v1", "sap_v2"])
    def test_same_content_in_md_and_docx_has_no_diff(self, name: str) -> None:
        assert X.diff_documents(parse(f"{name}.md"), parse(f"{name}.docx")).is_empty

    def test_render_and_dict(self) -> None:
        d = X.diff_documents(parse("protocol_v1.md"), parse("protocol_v2.md"))
        text = X.render_diff(d, [])
        assert "ARMS\n  + zlm  Zealumab Monotherapy  (ratio 1)  [major]" in text
        assert "~ summary: +Amendment 1 adds an exploratory zealumab monotherapy arm." in text
        assert "IMPACT ON DELIVERABLES\n  None." in text
        data = json.loads(json.dumps(d.to_dict()))
        assert data["label"] == "Protocol v1.0 -> v2.0" and len(data["changes"]) == 12


# ---- matching heuristics ----------------------------------------------------------------------------

BASE = """# Statistical Analysis Plan

Protocol Number: ACME-HEU-1
SAP Version: {v}

## Study Treatments

| Arm | Abbreviation | Ratio |
|---|---|---|
| Active | ACT | {ratio} |
| {pbo} | PBO | 1 |

## Secondary Endpoints

- {endpoint}

## Milestones

| Code | Milestone | Target Date |
|---|---|---|
| DBL | Database Lock | 2027-01-31 |
{extra_ms}
## Analysis Sets

| Analysis Set | Flag | Definition |
|---|---|---|
| Safety Population | SAFFL | {saf_def} |
| Intent-to-Treat Population | ITTFL | All randomized |

## Datasets

- ADSL
- {ds}

## Planned Outputs

| Output ID | Title | Template | Population | Datasets |
|---|---|---|---|---|
| {ae_id} | Adverse Events by SOC | AET02 | {ae_pop} | {ae_ds} |
| T-2 | Demographics | DMT01 | ITT | ADSL |
"""


def heuristic_doc(**overrides: str) -> P.ParsedDocument:
    values = {"v": "1.0", "ratio": "1", "pbo": "Placebo", "endpoint": "Objective response rate per RECIST 1.1",
              "extra_ms": "| FPI | First Participant In | 2026-01-31 |\n", "saf_def": "All treated participants",
              "ds": "ADAE", "ae_id": "T-1", "ae_pop": "Safety", "ae_ds": "ADAE, ADSL"}
    values.update(overrides)
    return md(BASE.format(**values))


class TestMatchingHeuristics:
    def test_semantic_equivalents_are_not_changes(self) -> None:
        a = heuristic_doc()
        b = heuristic_doc(ae_pop="Safety Population", ae_ds="ADSL; ADAE", v="1.0")
        assert X.diff_documents(a, b).is_empty  # "Safety" == "Safety Population"; dataset order irrelevant

    def test_renumbered_output_is_matched_by_title(self) -> None:
        d = X.diff_documents(heuristic_doc(), heuristic_doc(ae_id="T-1.1"))
        [c] = d.section("shells")
        assert (c.change, c.key, c.level, c.scope) == ("modified", "T-1.1", "removed", ("output", "T-1"))
        assert c.get("code").old == "T-1" and "renumbered" in c.note  # type: ignore[union-attr]

    def test_reworded_endpoint_is_modified_not_replaced(self) -> None:
        d = X.diff_documents(heuristic_doc(),
                             heuristic_doc(endpoint="Objective response rate per RECIST 1.1 by central review"))
        [c] = d.section("endpoints")
        assert c.change == "modified" and c.note == "reworded" and c.get("text") is not None
        unrelated = X.diff_documents(heuristic_doc(), heuristic_doc(endpoint="Time to deterioration in QoL"))
        assert sorted(c.change for c in unrelated.section("endpoints")) == ["added", "removed"]

    def test_arm_changes(self) -> None:
        relabel = X.diff_documents(heuristic_doc(), heuristic_doc(pbo="Matching Placebo"))
        [c] = relabel.section("arms")
        assert (c.change, c.level, c.scope) == ("modified", "minor", ("all",))
        ratio = X.diff_documents(heuristic_doc(), heuristic_doc(ratio="2"))
        [c] = ratio.section("arms")
        assert (c.level, c.scope) == ("info", ())

    def test_population_dataset_milestone_changes(self) -> None:
        # ADAE must disappear from the dataset list *and* from every output to count as removed
        d = X.diff_documents(heuristic_doc(), heuristic_doc(saf_def="All participants with >=1 dose", ds="ADLB",
                                                            ae_ds="ADLB, ADSL", extra_ms=""))
        pop = by_key(d, "populations")["SAFFL"]
        assert pop.level == "major" and "SAFFL" in pop.scope
        ds = {c.key: (c.change, c.level) for c in d.section("datasets")}
        assert ds == {"ADAE": ("removed", "major"), "ADLB": ("added", "info")}
        still_used = X.diff_documents(heuristic_doc(), heuristic_doc(ds="ADLB"))  # T-1 still reads ADAE
        assert [c.key for c in still_used.section("datasets") if c.change == "removed"] == []
        ms = by_key(d, "milestones")["FPI"]
        assert (ms.change, ms.level, ms.scope) == ("removed", "schedule", ("milestone", "FPI"))

    def test_absent_column_is_not_a_change(self) -> None:
        a = md("# SAP\n\nProtocol Number: X-1\n\n| Output ID | Title | Footnotes |\n|---|---|---|\n| T-1 | A | note |\n")
        b = md("# SAP\n\nProtocol Number: X-1\n\n| Output ID | Title |\n|---|---|\n| T-1 | A |\n")
        assert X.diff_documents(a, b).is_empty
        c = md("# SAP\n\nProtocol Number: X-1\n\n| Output ID | Title | Footnotes |\n|---|---|---|\n| T-1 | A | |\n")
        assert [f.field for f in X.diff_documents(a, c).changes[0].fields] == ["footnotes"]

    def test_warnings_for_mismatched_documents(self) -> None:
        d = X.diff_documents(parse("protocol_v1.md"), parse("sap_v1.md"))
        assert any("protocol with a sap" in w for w in d.warnings)
        other = md("# Protocol\n\nProtocol Number: OTHER-1\n")
        assert any("different studies" in w for w in X.diff_documents(parse("protocol_v1.md"), other).warnings)


# ---- impact classification --------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("levels", "status", "flags"),
    [
        ({"major"}, "Not started", []),
        ({"major"}, "In progress", ["stale"]),
        ({"minor"}, "Blocked", ["stale"]),
        ({"minor"}, "QC issues", ["stale"]),
        ({"major"}, "Ready for QC", ["stale", "reqc"]),
        ({"minor"}, "In QC", ["stale", "reqc"]),
        ({"major"}, "Done", ["stale", "reqc"]),
        ({"schedule"}, "In progress", ["schedule"]),
        ({"schedule"}, "Not started", ["schedule"]),
        ({"schedule"}, "Done", []),
        ({"removed"}, "Not started", ["removed"]),
        ({"removed", "major", "schedule"}, "In QC", ["stale", "reqc", "schedule", "removed"]),
    ],
)
def test_flag_matrix(levels: set[str], status: str, flags: list[str]) -> None:
    assert X.flags_for(levels, status) == flags


def test_impact_scoping_and_reasons() -> None:
    d = X.diff_documents(heuristic_doc(),
                         heuristic_doc(saf_def="Changed", ds="ADLB", ae_ds="ADLB, ADSL", extra_ms="",
                                       pbo="Matching Placebo"))
    views = [
        X.DeliverableView(1, "T-1", "In progress", "Table", "DBL", "Safety Population", 'SAFFL == "Y"', ["ADAE", "ADSL"]),
        X.DeliverableView(2, "T-2", "Done", "Table", "FPI", "Intent-to-Treat Population", 'ITTFL == "Y"', ["ADSL"]),
        X.DeliverableView(3, "RISK-1", "In progress", "Risk", "", "", "", []),
    ]
    impacts = {i.code: i for i in X.classify_impact(d, views)}
    assert set(impacts) == {"T-1", "T-2"}  # non-output deliverable types are not reached by arm changes
    t1, t2 = impacts["T-1"], impacts["T-2"]
    assert (t1.level, t1.flags, t1.levels) == ("major", ["stale"], ["major", "minor"])
    assert any("population Safety Population" in r for r in t1.reasons_for("stale"))
    assert any("dataset ADAE removed" in r for r in t1.reasons_for("stale"))
    assert (t2.level, t2.flags) == ("minor", ["stale", "reqc"])  # FPI removed -> schedule, but Done: no flag
    assert t2.reasons_for("schedule") == ["SAP 1.0 -> 1.0: milestone First Participant In removed"]
    assert all("milestone" not in r for r in t2.reasons_for("reqc"))


# ---- stored versions, flags and workflow (runs on SQLite and PostgreSQL) -----------------------------

def imp(db: TrackerDatabase, name: str, **kw: object) -> dict:
    return PI.import_document(db, parse(name), **kw)  # type: ignore[arg-type]


def progress(db: TrackerDatabase, code: str, *statuses: str) -> int:
    d = D.list_deliverables(db, query=code)[0]
    for st in statuses:
        D.transition_status(db, d.id, st)
    return d.id


def open_flags(db: TrackerDatabase) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for f in PV.list_flags(db, status="open"):
        out.setdefault(f.deliverable_code, []).append(f.flag_type)
    return out


@pytest.fixture
def amended(db: TrackerDatabase) -> TrackerDatabase:
    """Study imported at protocol v1 + SAP v1 with outputs in different workflow states."""
    imp(db, "protocol_v1.md")
    imp(db, "sap_v1.docx")
    progress(db, "T-14.1.1", "In progress")
    progress(db, "T-14.2.1", "In progress", "Ready for QC", "In QC", "Done")
    progress(db, "T-14.3.1", "In progress", "Ready for QC")
    progress(db, "F-14.2.2", "In progress", "Done")
    return db


class TestVersionsAndFlags:
    def test_snapshots_dedupe_and_history(self, db: TrackerDatabase) -> None:
        r = imp(db, "protocol_v1.md")
        assert r["version"] == {"recorded": True, "version_id": r["version"]["version_id"], "previous_version_id": None}
        assert r["diff"] is None and r["flags"] == []  # first version is the baseline
        again = imp(db, "protocol_v1.docx")  # same content, different file/format
        assert again["version"]["recorded"] is False and again["changed"] is False
        imp(db, "protocol_v2.md")
        imp(db, "protocol_v1.md", force=True)  # a forced downgrade is a real new state
        versions = PV.list_versions(db, "ACME-ONC-402", "protocol")
        assert [v.label for v in versions] == ["v1.0", "v2.0", "v1.0"]
        assert versions[0].source_name == "acme_onc_402_protocol_v1.md" and versions[0].snapshot == {}
        assert PV.resolve_version(db, versions[0].study_id, "protocol", "2.0").id == versions[1].id
        assert PV.resolve_version(db, versions[0].study_id, "protocol", f"#{versions[0].id}").id == versions[0].id
        assert PV.get_version(db, versions[1].id).document().target_enrollment == 520
        with pytest.raises(NotFoundError):
            PV.resolve_version(db, versions[0].study_id, "protocol", "9.9")
        with pytest.raises(ValidationError):
            PV.list_versions(db, "ACME-ONC-402", "csr")

    def test_protocol_amendment_flags_by_status(self, amended: TrackerDatabase) -> None:
        db = amended
        r = imp(db, "protocol_v2.docx")
        impact = {i["code"]: (i["status"], i["flags"]) for i in r["impact"]}
        assert impact["T-14.1.1"] == ("In progress", ["stale", "schedule"])
        assert impact["T-14.2.1"] == ("Done", ["stale", "reqc"])
        assert impact["T-14.3.1"] == ("Ready for QC", ["stale", "reqc", "schedule"])
        assert impact["T-14.1.2"] == ("Not started", ["schedule"])
        assert impact["F-14.2.2"] == ("Done", ["stale", "reqc"])
        assert open_flags(db)["T-14.2.1"] == ["stale", "reqc"]
        # 8 outputs: stale for the 4 started ones, reqc for the 3 at QC/Done, schedule for the 6 not Done
        assert PV.flag_summary(db) == {"stale": 4, "reqc": 3, "schedule": 6, "removed": 0}
        st = ST.get_study(db, "ACME-ONC-402")
        assert D.compute_dashboard(db, study_id=st.id)["flags"]["reqc"] == 3
        stale = PV.list_flags(db, flag_type="stale", study_ref=st.id)[0]
        assert stale.reasons == ["Protocol v1.0 -> v2.0: arm Zealumab Monotherapy added (ratio 1)"]
        assert stale.impact == "major" and stale.from_version_id is not None

    def test_sap_amendment_merges_and_flags_removed(self, amended: TrackerDatabase) -> None:
        db = amended
        imp(db, "protocol_v2.docx")
        r = imp(db, "sap_v2.md")
        actions = {(f["code"], f["flag_type"]): f["action"] for f in r["flags"]}
        assert actions == {("T-14.3.1", "stale"): "merged", ("T-14.3.1", "reqc"): "merged",
                           ("F-14.2.2", "removed"): "raised"}
        reqc = [f for f in PV.list_flags(db, flag_type="reqc") if f.deliverable_code == "T-14.3.1"][0]
        assert reqc.impact == "major"  # merged minor SAP change never downgrades the open flag
        assert len(reqc.reasons) == 2 and "title -SOC +System Organ Class" in reqc.reasons[1]
        assert r["not_in_document"] == ["F-14.2.2"]

    def test_dry_run_previews_but_stores_nothing(self, amended: TrackerDatabase) -> None:
        db = amended
        before = (db.revision(), db.table_counts())
        dry = imp(db, "protocol_v2.md", dry_run=True)
        assert len(dry["flags"]) == 13 and dry["version"]["recorded"] is True
        assert (db.revision(), db.table_counts()) == before and PV.list_flags(db) == []

    def test_reimport_raises_no_new_flags(self, amended: TrackerDatabase) -> None:
        db = amended
        imp(db, "protocol_v2.md")
        before = (db.revision(), db.table_counts())
        r = imp(db, "protocol_v2.docx")
        assert r["flags"] == [] and (db.revision(), db.table_counts()) == before

    def test_workflow_auto_resolution(self, amended: TrackerDatabase) -> None:
        db = amended
        imp(db, "protocol_v2.md")
        imp(db, "sap_v2.md")
        t11 = progress(db, "T-14.1.1")  # In progress: stale + schedule
        D.transition_status(db, t11, "Blocked")
        assert open_flags(db)["T-14.1.1"] == ["stale", "schedule"]  # Blocked resolves nothing
        D.update_deliverable(db, t11, status="Ready for QC", force_status=True)  # via update_deliverable too
        assert open_flags(db)["T-14.1.1"] == ["schedule"]
        D.transition_status(db, t11, "In QC")
        D.transition_status(db, t11, "Done")
        assert "T-14.1.1" not in open_flags(db)
        t21 = progress(db, "T-14.2.1", "In progress")  # Done -> reopened for rework
        D.transition_status(db, t21, "Ready for QC")
        assert open_flags(db)["T-14.2.1"] == ["reqc"]
        D.transition_status(db, t21, "In QC")
        D.transition_status(db, t21, "Done")
        assert "T-14.2.1" not in open_flags(db)
        f22 = progress(db, "F-14.2.2")
        D.delete_deliverable(db, f22)  # retiring a removed output closes its flag
        retired = PV.list_flags(db, deliverable_id=f22, status="all", include_deleted=True)
        assert {f.flag_type: f.status for f in retired}["removed"] == "resolved"
        events = db.list_audit(entity_type="deliverable", entity_id=t21, action="flag_resolved")
        assert {e.field_name for e in events} == {"stale", "reqc"}
        assert all(e.new_value["resolution"].startswith("auto: status changed to") for e in events)

    def test_manual_resolution(self, amended: TrackerDatabase) -> None:
        db = amended
        imp(db, "protocol_v2.md")
        flag = PV.list_flags(db, flag_type="schedule")[0]
        [res] = PV.resolve_flags(db, [flag.id], actor="lead@example.com", note="timeline accepted")
        assert (res.status, res.resolved_by, res.resolution) == ("resolved", "lead@example.com", "timeline accepted")
        rev = db.revision()
        assert PV.resolve_flags(db, [flag.id])[0].resolved_by == "lead@example.com"  # idempotent
        assert db.revision() == rev
        with pytest.raises(NotFoundError):
            PV.resolve_flags(db, [999999])

    def test_stored_diff_with_current_impact(self, amended: TrackerDatabase) -> None:
        db = amended
        with pytest.raises(NotFoundError, match="at least two"):
            PV.diff_versions(db, "ACME-ONC-402", document_type="protocol")
        imp(db, "protocol_v2.md")
        imp(db, "sap_v2.docx")
        res = PV.diff_versions(db, "ACME-ONC-402", document_type="sap")
        assert res["diff"].label == "SAP 1.0 -> 2.0"
        assert {i.code for i in res["impacts"]} == {"T-14.3.1", "F-14.2.2"}
        explicit = PV.diff_versions(db, "ACME-ONC-402", document_type="protocol", from_ref="v2.0", to_ref="1.0")
        assert explicit["diff"].label == "Protocol v2.0 -> v1.0"  # reverse direction works too
        assert [c.change for c in explicit["diff"].section("arms")] == ["removed"]


# ---- API & CLI --------------------------------------------------------------------------------------

class TestDiffApi:
    def test_endpoints(self, amended: TrackerDatabase) -> None:
        db = amended
        imp(db, "protocol_v2.md")
        call = lambda m, p, q=None, b=None: server.dispatch_api(db, m, p, q or {}, b)  # noqa: E731
        status, body, _ = call("GET", "/api/studies/ACME-ONC-402/protocol-versions", {"type": ["protocol"]})
        assert status == 200 and [v["label"] for v in body["versions"]] == ["v1.0", "v2.0"]
        vid = body["versions"][1]["id"]
        status, body, _ = call("GET", f"/api/studies/ACME-ONC-402/protocol-versions/{vid}")
        assert status == 200 and body["version"]["snapshot"]["target_enrollment"] == 520
        ST.register_study(db, study_code="OTHER-1", title="Other")
        status, body, _ = call("GET", f"/api/studies/OTHER-1/protocol-versions/{vid}")
        assert status == 404
        status, body, _ = call("GET", "/api/studies/ACME-ONC-402/protocol-diff", {"type": ["protocol"]})
        assert status == 200 and body["diff"]["label"] == "Protocol v1.0 -> v2.0" and len(body["impacts"]) == 8
        status, body, _ = call("GET", "/api/studies/ACME-ONC-402/flags", {"type": ["reqc"]})
        assert status == 200 and body["summary"]["reqc"] == 3 and len(body["flags"]) == 3
        did = body["flags"][0]["deliverable_id"]
        status, body, _ = call("GET", f"/api/deliverables/{did}")
        assert status == 200 and {f["flag_type"] for f in body["flags"]} >= {"reqc"}
        ids = [f["id"] for f in body["flags"]]
        status, body, _ = call("POST", "/api/flags/resolve", b={"ids": ids, "note": "ok", "actor": "web"})
        assert status == 200 and all(f["status"] == "resolved" for f in body["flags"])
        status, body, _ = call("GET", f"/api/deliverables/{did}/flags")
        assert status == 200 and all(f["status"] == "resolved" for f in body["flags"])
        status, body, _ = call("POST", "/api/flags/resolve", b={"ids": []})
        assert status == 400

    def test_diff_two_uploaded_documents(self, db: TrackerDatabase) -> None:
        old = {"filename": "v1.md", "content": synthetic_document("acme_onc_402_sap_v1.md").read_text("utf-8")}
        new = {"filename": "v2.docx",
               "content_base64": base64.b64encode(synthetic_document("acme_onc_402_sap_v2.docx").read_bytes()).decode()}
        status, body, _ = server.dispatch_api(db, "POST", "/api/protocols/diff", {}, {"old": old, "new": new})
        assert status == 200 and body["diff"]["summary"]["shells"] == {"added": 2, "removed": 1, "modified": 1}
        status, body, _ = server.dispatch_api(db, "POST", "/api/protocols/diff", {}, {"old": old})
        assert status == 400 and "Provide 'old' and 'new'" in body["error"]


class TestDiffCli:
    def test_file_diff_needs_no_database(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                         capsys: pytest.CaptureFixture[str]) -> None:
        monkeypatch.chdir(tmp_path)
        a, b = synthetic_document("acme_onc_402_protocol_v1.md"), synthetic_document("acme_onc_402_protocol_v2.docx")
        assert cli.main(["protocol", "diff", str(a), str(b)]) == 0
        out = capsys.readouterr().out
        assert "Protocol v1.0 -> v2.0" in out and "+ zlm  Zealumab Monotherapy" in out
        assert cli.main(["--json", "protocol", "diff", str(a), str(b)]) == 0
        assert json.loads(capsys.readouterr().out)["summary"]["arms"]["added"] == 1
        assert list(tmp_path.iterdir()) == []
        assert cli.main(["protocol", "diff", str(a)]) == 2
        assert "Give two files" in capsys.readouterr().err

    def test_stored_versions_diff_and_flags(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        base = ["--db", str(tmp_path / "d.db")]
        for name in ("protocol_v1.md", "sap_v1.md"):
            assert cli.main([*base, "protocol", "import", str(synthetic_document(f"acme_onc_402_{name}"))]) == 0
        assert cli.main([*base, "deliverables", "status", "1", "In progress"]) == 0
        assert cli.main([*base, "protocol", "import", str(synthetic_document("acme_onc_402_protocol_v2.md"))]) == 0
        out = capsys.readouterr().out
        assert "stored snapshot" in out and "Impact       T-14.1.1" in out
        assert cli.main([*base, "protocol", "versions", "--study", "ACME-ONC-402"]) == 0
        assert capsys.readouterr().out.count("\n") == 3
        assert cli.main([*base, "protocol", "diff", "--study", "ACME-ONC-402"]) == 0
        assert "IMPACT ON DELIVERABLES" in capsys.readouterr().out
        assert cli.main([*base, "--json", "flags", "list", "--study", "ACME-ONC-402", "--type", "stale"]) == 0
        [stale] = json.loads(capsys.readouterr().out)
        assert stale["deliverable_code"] == "T-14.1.1"
        assert cli.main([*base, "flags", "resolve", str(stale["id"]), "--note", "reviewed"]) == 0
        assert "resolved by cli-user: reviewed" in capsys.readouterr().out
        assert cli.main([*base, "protocol", "diff", "--study", "ACME-ONC-402", "--type", "sap"]) == 2
        assert "at least two" in capsys.readouterr().err
