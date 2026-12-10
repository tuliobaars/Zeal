# SPDX-License-Identifier: MIT
"""Tests for the stdlib Markdown/DOCX Protocol & SAP parser."""
from __future__ import annotations

import io
from pathlib import Path
import zipfile

import pytest

from protocol_tracker.synthetic import SYNTHETIC_DIR

from protocol_tracker import protocol_parser as P
from protocol_tracker.models import ValidationError

FIXTURES = SYNTHETIC_DIR
DOCS = ("protocol_v1", "protocol_v2", "sap_v1", "sap_v2")


def fixture(name: str, ext: str) -> Path:
    return FIXTURES / f"acme_onc_402_{name}.{ext}"


# ---- fixtures: expected extraction ------------------------------------------------------------------

class TestFixtureExtraction:
    def test_protocol_v1(self) -> None:
        d = P.parse_file(fixture("protocol_v1", "md"))
        assert (d.document_type, d.study_code, d.protocol_version, d.document_version) == ("protocol", "ACME-ONC-402", "v1.0", "1.0")
        assert d.title.startswith("A Phase 3, Randomized, Double-Blind") and d.title.endswith("(ZEAL-LUNG 1)")
        assert (d.phase, d.therapeutic_area, d.sponsor) == ("Phase 3", "Oncology", "Acme Therapeutics")
        assert (d.allocation, d.target_enrollment, d.document_date) == ("2:1", 450, "2026-01-15")
        assert d.investigational_drug == "Zealumab (ZLM-402)"
        assert d.design.startswith("Multicenter, randomized")
        assert d.summary.startswith("This study evaluates whether adding zealumab")
        assert [(a.key, a.short, a.ratio, a.rank) for a in d.arms] == [("zlm_ct", "ZLM+CT", 2.0, 1), ("pbo_ct", "PBO+CT", 1.0, 2)]
        assert [e.kind for e in d.endpoints] == ["primary", "secondary", "secondary", "secondary", "exploratory"]
        assert d.primary_endpoint.startswith("Overall survival (OS)")
        assert [(m.code, m.target_date) for m in d.milestones] == [
            ("FPI", "2026-03-01"), ("IA1", "2027-06-30"), ("DBL", "2028-03-31"), ("CSR", "2028-06-30")]
        assert [(p.name, p.flag, p.filter_expression) for p in d.populations] == [
            ("Intent-to-Treat Population", "ITTFL", 'ITTFL == "Y"'), ("Safety Population", "SAFFL", 'SAFFL == "Y"')]
        assert d.shells == [] and d.warnings == []

    def test_sap_v2(self) -> None:
        d = P.parse_file(fixture("sap_v2", "md"))
        assert (d.document_type, d.study_code, d.protocol_version, d.document_version, d.document_date) == (
            "sap", "ACME-ONC-402", "v2.0", "2.0", "2026-10-15")
        assert d.datasets == ["ADSL", "ADAE", "ADTTE", "ADRS", "ADLB"]
        by_code = {s.code: s for s in d.shells}
        assert list(by_code) == ["T-14.1.1", "T-14.1.2", "T-14.2.1", "T-14.2.1.1", "T-14.2.2", "T-14.2.3",
                                 "T-14.3.1", "F-14.2.1", "L-16.2.7"]
        os_ = by_code["T-14.2.1"]
        assert (os_.output_type, os_.template_id, os_.population, os_.datasets, os_.milestone) == (
            "Table", "TTET01", "ITT", ["ADTTE", "ADSL"], "DBL")
        assert os_.footnotes == ["Stratified by PD-L1 status and histology.", "Median OS by Kaplan-Meier."]
        assert by_code["T-14.2.3"].template_id == "" and "template" in by_code["T-14.2.3"].provided_fields
        assert by_code["F-14.2.1"].output_type == "Graph" and "footnotes" not in by_code["F-14.2.1"].provided_fields
        assert by_code["L-16.2.7"].output_type == "Listing"
        assert d.find_population(by_code["T-14.2.1.1"].population).flag == "PPROTFL"  # type: ignore[union-attr]

    @pytest.mark.parametrize("name", DOCS)
    def test_markdown_and_docx_parse_identically(self, name: str) -> None:
        md = P.parse_file(fixture(name, "md")).to_dict()
        dx = P.parse_file(fixture(name, "docx")).to_dict()
        for key in ("source_name", "source_format", "sha256"):
            md.pop(key), dx.pop(key)
        assert dx == md
        assert md["study_code"] == "ACME-ONC-402"

    def test_docx_fixtures_come_from_two_different_producers(self) -> None:
        def app(name: str) -> str:
            with zipfile.ZipFile(fixture(name, "docx")) as zf:
                return zf.read("docProps/app.xml").decode("utf-8") if "docProps/app.xml" in zf.namelist() else ""
        assert "LibreOffice" in app("protocol_v2") and "LibreOffice" in app("sap_v2")
        assert "LibreOffice" not in app("protocol_v1")


# ---- hand-built Word document with real-world quirks ------------------------------------------------

W_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'

STYLES_XML = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles {W_NS}>
  <w:style w:type="paragraph" w:styleId="berschrift1"><w:name w:val="heading 1"/></w:style>
  <w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/></w:style>
  <w:style w:type="paragraph" w:styleId="SapSection"><w:name w:val="SAP Section"/><w:basedOn w:val="Heading2"/></w:style>
  <w:style w:type="paragraph" w:styleId="ListBullet"><w:name w:val="List Bullet"/></w:style>
</w:styles>"""


def _p(text: str, style: str = "", extra_ppr: str = "") -> str:
    style_xml = '<w:pStyle w:val="%s"/>' % style if style else ""
    ppr = f"<w:pPr>{style_xml}{extra_ppr}</w:pPr>"
    return f"<w:p>{ppr}<w:r><w:t xml:space=\"preserve\">{text}</w:t></w:r></w:p>"


def _tc(text: str, tcpr: str = "") -> str:
    return f"<w:tc><w:tcPr>{tcpr}</w:tcPr>{_p(text) if text else '<w:p/>'}</w:tc>"


def _row(*cells: str) -> str:
    return "<w:tr>" + "".join(cells) + "</w:tr>"


def build_quirky_docx() -> bytes:
    body = "".join([
        _p("Statistical Analysis Plan", "berschrift1"),
        # label split across runs + bold run + tab, tracked insertion kept, deletion & move-from dropped
        "<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>Proto</w:t></w:r><w:r><w:t>col Number:</w:t></w:r>"
        "<w:r><w:tab/></w:r><w:r><w:t>ACME-QRK-</w:t></w:r>"
        "<w:ins w:id='1' w:author='a'><w:r><w:t>901</w:t></w:r></w:ins>"
        "<w:del w:id='2' w:author='a'><w:r><w:delText>900</w:delText></w:r></w:del>"
        "<w:moveFrom w:id='3' w:author='a'><w:r><w:t>MOVED</w:t></w:r></w:moveFrom></w:p>",
        "<w:p><w:r><w:t>SAP Version: </w:t></w:r><w:hyperlink r:id='x' "
        "xmlns:r='http://schemas.openxmlformats.org/officeDocument/2006/relationships'>"
        "<w:r><w:t>3.1</w:t></w:r></w:hyperlink></w:p>",
        _p("Phase: Phase IIb"),
        _p("Analysis Sets", "SapSection"),  # heading via basedOn chain
        _p("Safety Population (SAFFL): all treated participants", "ListBullet"),
        _p("Full Analysis Set (FASFL): all randomized participants", "", "<w:numPr><w:ilvl w:val='0'/><w:numId w:val='4'/></w:numPr>"),
        _p("Planned Outputs", "", "<w:outlineLvl w:val='1'/>"),  # heading via direct outline level
        # table wrapped in a content control, with a gridSpan header cell and a vertically merged column
        "<w:sdt><w:sdtContent><w:tbl>",
        _row(_tc("Output ID"), _tc("Title"), _tc("Population / Datasets", "<w:gridSpan w:val='2'/>")),
        _row(_tc("T-1"), _tc("Demographics"), _tc("Safety", "<w:vMerge w:val='restart'/>"), _tc("ADSL")),
        _row(_tc("T-2"), _tc("Adverse Events"), _tc("", "<w:vMerge/>"), _tc("ADAE, ADSL")),
        "</w:tbl></w:sdtContent></w:sdt>",
        _p(""),  # empty paragraph ignored
    ])
    document = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {W_NS}><w:body>{body}</w:body></w:document>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", document)
        zf.writestr("word/styles.xml", STYLES_XML)
    return buf.getvalue()


class TestDocxReader:
    def test_word_quirks(self) -> None:
        blocks = P.docx_to_blocks(build_quirky_docx())
        kinds = [(b.kind, b.level, b.text) for b in blocks if b.kind != "table"]
        assert kinds[0] == ("heading", 1, "Statistical Analysis Plan")
        assert ("paragraph", 0, "Protocol Number: ACME-QRK-901") in kinds
        assert ("heading", 2, "Analysis Sets") in kinds
        assert ("heading", 2, "Planned Outputs") in kinds
        assert [k for k in kinds if k[0] == "list_item"] == [
            ("list_item", 0, "Safety Population (SAFFL): all treated participants"),
            ("list_item", 0, "Full Analysis Set (FASFL): all randomized participants"),
        ]
        table = next(b for b in blocks if b.kind == "table")
        assert table.rows == [
            ["Output ID", "Title", "Population / Datasets", ""],
            ["T-1", "Demographics", "Safety", "ADSL"],
            ["T-2", "Adverse Events", "Safety", "ADAE, ADSL"],  # vMerge continuation inherits "Safety"
        ]

    def test_quirky_document_extraction(self) -> None:
        d = P.parse_docx(build_quirky_docx(), source_name="quirky.docx")
        assert (d.document_type, d.study_code, d.document_version, d.phase) == ("sap", "ACME-QRK-901", "3.1", "Phase 2b")
        assert [(p.name, p.flag) for p in d.populations] == [("Safety Population", "SAFFL"), ("Full Analysis Set", "FASFL")]
        assert [(s.code, s.title) for s in d.shells] == [("T-1", "Demographics"), ("T-2", "Adverse Events")]

    def test_rejects_unsafe_or_invalid_files(self, monkeypatch: pytest.MonkeyPatch) -> None:
        evil = io.BytesIO()
        with zipfile.ZipFile(evil, "w") as zf:
            zf.writestr("word/document.xml",
                        '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><w:document %s><w:body/></w:document>' % W_NS)
        with pytest.raises(ValidationError, match="DOCTYPE/ENTITY"):
            P.parse_docx(evil.getvalue())
        with pytest.raises(ValidationError, match="not a ZIP"):
            P.parse_docx(b"hello")
        empty = io.BytesIO()
        with zipfile.ZipFile(empty, "w") as zf:
            zf.writestr("other.xml", "<x/>")
        with pytest.raises(ValidationError, match="missing word/document.xml"):
            P.parse_docx(empty.getvalue())
        with pytest.raises(ValidationError, match="Legacy binary .doc"):
            P.parse_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 20, filename="old.doc")
        with pytest.raises(ValidationError, match="PDF is not supported"):
            P.parse_bytes(b"%PDF-1.7", filename="x.pdf")
        monkeypatch.setattr(P, "MAX_DOCX_XML_BYTES", 10)
        with pytest.raises(ValidationError, match="too large"):
            P.parse_file(fixture("sap_v1", "docx"))


# ---- Markdown robustness ----------------------------------------------------------------------------

LIST_STYLE_MD = """---
Protocol Number: ACME-LST-007
Phase: Phase I/II
---

Clinical Study Protocol
=======================

Version: 1.2

Treatment Arms
--------------

* **High Dose (HD):** Zealumab 10 mg/kg, ratio 2
* **Low Dose (LD):** Zealumab 3 mg/kg, ratio 1

## Primary Endpoint

Incidence of dose-limiting toxicities during cycle 1.

## Secondary Endpoints

The secondary endpoints are:

- Pharmacokinetic parameters (Cmax, AUC)
- Objective response rate

## Analysis Populations

- Safety Population (SAFFL): all participants dosed
- PK Population (PKFL): participants with evaluable PK

## Timeline

- FPI — First Participant In: 2026-02-01
- DBL — Database Lock: 31 Mar 2027
- Final report: sometime later

## Outputs

```
| Output ID | Title |
|---|---|
| T-99 | should be ignored (code block) |
```

<!-- | Output ID | Title | hidden -->

### Figures

| Output ID | Title | Population |
|---|---|---|
| 14.2.1 | Mean Concentration \\| Time Plot | PK |
| Table 14.1.1 | Demographics | Safety |
| T-3 | Third | Nobody |
| T-3 | Duplicate | Safety |
| | Missing ID | Safety |
"""


class TestMarkdownRobustness:
    def test_list_style_document(self) -> None:
        d = P.parse_markdown(LIST_STYLE_MD, source_name="lists.md")
        assert (d.study_code, d.phase, d.protocol_version, d.document_type) == ("ACME-LST-007", "Phase 1/2", "v1.2", "protocol")
        assert [(a.key, a.label, a.ratio) for a in d.arms] == [("hd", "High Dose", 2.0), ("ld", "Low Dose", 1.0)]
        assert d.allocation == "2:1"  # derived from arm ratios
        assert [(e.kind, e.text) for e in d.endpoints] == [
            ("primary", "Incidence of dose-limiting toxicities during cycle 1."),
            ("secondary", "Pharmacokinetic parameters (Cmax, AUC)"),
            ("secondary", "Objective response rate"),
        ]
        assert [(p.name, p.flag) for p in d.populations] == [("Safety Population", "SAFFL"), ("PK Population", "PKFL")]
        assert [(m.code, m.name, m.target_date) for m in d.milestones] == [
            ("FPI", "First Participant In", "2026-02-01"), ("DBL", "Database Lock", "2027-03-31")]
        assert [(s.code, s.output_type, s.title) for s in d.shells] == [
            ("F-14.2.1", "Graph", "Mean Concentration | Time Plot"),
            ("T-14.1.1", "Table", "Demographics"),
            ("T-3", "Table", "Third"),
        ]
        joined = " ".join(d.warnings)
        assert "Final report" in joined and "unrecognized target date" in joined
        assert "Duplicate output ID 'T-3'" in joined
        assert "without ID or title" in joined
        assert "population 'Nobody' does not match" in joined

    def test_missing_study_code_and_bad_phase_are_warnings(self) -> None:
        d = P.parse_markdown("# Protocol\n\nPhase: Phase Nine\n")
        assert d.study_code == "" and d.phase == ""
        assert any("No protocol number" in w for w in d.warnings)
        assert any("Unrecognized phase" in w for w in d.warnings)

    def test_encodings(self) -> None:
        bom = "\ufeff# Protocol\n\nProtocol Number: ACME-BOM-1\n".encode("utf-8")
        assert P.parse_bytes(bom, filename="a.md").study_code == "ACME-BOM-1"
        latin = "# Protocol\n\nProtocol Number: ACME-LAT-1\nSponsor: Société Acmé\n".encode("cp1252")
        d = P.parse_bytes(latin, filename="b.md")
        assert d.sponsor == "Société Acmé" and "Windows-1252" in d.warnings[0]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("Phase III", "Phase 3"), ("Phase 3", "Phase 3"), ("phase iib", "Phase 2b"), ("Phase I/II", "Phase 1/2"),
     ("III", "Phase 3"), ("Phase 4", "Phase 4"), ("Observational (registry)", "Observational"),
     ("Phase 7", None), ("", None)],
)
def test_normalize_phase(raw: str, expected: str | None) -> None:
    assert P.normalize_phase(raw) == expected


def test_versions_and_population_lookup() -> None:
    assert P.normalize_version("2.0 (Amendment 1)") == "2.0"
    assert P.version_tuple("v1.10") > P.version_tuple("v1.9")
    d = P.parse_file(fixture("sap_v2", "md"))
    for ref, flag in [("ITT", "ITTFL"), ("ittfl", "ITTFL"), ("Safety", "SAFFL"), ("SAF", "SAFFL"),
                      ("Per-Protocol", "PPROTFL"), ("Intent-to-Treat Population", "ITTFL")]:
        pop = d.find_population(ref)
        assert pop is not None and pop.flag == flag, ref
    assert d.find_population("Enrolled") is None and d.find_population("") is None
