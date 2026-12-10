# SPDX-License-Identifier: MIT
"""Stdlib-only Markdown & DOCX parser for clinical study Protocols and SAPs.

Pipeline::

    .md   --markdown_to_blocks()--+
                                  +--> [Block] --extract()--> ParsedDocument
    .docx --docx_to_blocks()------+

Both front-ends produce the same simple block model (headings, paragraphs,
list items, tables), so all extraction logic is shared and a Markdown file and
its Word rendition parse to the same result.

Extraction is *lenient*: anything that cannot be interpreted becomes a warning
on :class:`ParsedDocument` rather than an exception. Strict validation happens
when the document is imported (:mod:`protocol_tracker.protocol_import`).

What is recognised (case-insensitive, numbering like ``9.1`` ignored):

* **Study metadata** - ``Label: value`` lines or two-column ``Field | Value``
  tables (Protocol Number, Protocol Title, Protocol/SAP Version, Phase, Sponsor,
  Therapeutic Area, Indication, Investigational Product, Planned Enrollment,
  Randomization, Study Design, ...).
* **Arms** - a table with an ``Arm`` column (optional Abbreviation, Ratio,
  Treatment) or list items in a "Study Treatments"/"Arms" section.
* **Endpoints** - list items/paragraphs under "Primary/Secondary/Exploratory
  Endpoint(s)" headings, or an ``Endpoint`` table with a type column.
* **Milestones** - a table with Milestone + Date columns (optional Code).
* **Populations** - a table with Population/Analysis Set + Flag/Definition.
* **Datasets** - CDISC dataset names listed under a "Datasets" heading.
* **TLG shells** - any table with ``Output ID`` + ``Title`` columns (optional
  Type, Template, Population, Datasets, Milestone, Method, Shell, Footnotes).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import hashlib
import io
from pathlib import Path
import re
from typing import Any, Callable, Iterable, Iterator
import xml.etree.ElementTree as ET
import zipfile

from .models import KNOWN_CDISC_DATASETS, STUDY_PHASES, ValidationError, parse_date

PARSER_VERSION = "1"
MAX_DOCUMENT_BYTES = 25 * 1024 * 1024
MAX_DOCX_XML_BYTES = 60 * 1024 * 1024
SUPPORTED_SUFFIXES = (".md", ".markdown", ".txt", ".docx")


# ---- Result model -----------------------------------------------------------------------------------

@dataclass
class ParsedArm:
    key: str
    label: str
    short: str = ""
    ratio: float = 1.0
    rank: int = 1
    description: str = ""


@dataclass
class ParsedEndpoint:
    kind: str  # primary | secondary | exploratory | safety | other
    text: str


@dataclass
class ParsedMilestone:
    code: str
    name: str
    target_date: str
    description: str = ""


@dataclass
class ParsedPopulation:
    name: str
    flag: str = ""
    definition: str = ""

    @property
    def filter_expression(self) -> str:
        return f'{self.flag} == "Y"' if self.flag else ""


@dataclass
class ParsedShell:
    code: str
    title: str
    output_type: str = "Table"
    template_id: str = ""
    population: str = ""
    datasets: list[str] = field(default_factory=list)
    milestone: str = ""
    method: str = ""
    shell_reference: str = ""
    footnotes: list[str] = field(default_factory=list)
    section: str = ""
    #: Fields whose column exists in the source table. A present-but-empty cell is authoritative
    #: (e.g. "no template"); an absent column means "not specified here" and must not clear data.
    provided_fields: list[str] = field(default_factory=list)


@dataclass
class ParsedDocument:
    source_name: str
    source_format: str  # markdown | docx
    sha256: str
    document_type: str = "unknown"  # protocol | sap | unknown
    title: str = ""
    study_code: str = ""
    protocol_version: str = ""  # normalized "vX.Y" of the protocol this document is/references
    document_version: str = ""  # normalized "X.Y" of this document (SAP version, or protocol version)
    document_date: str | None = None
    sponsor: str = ""
    phase: str = ""
    therapeutic_area: str = ""
    indication: str = ""
    investigational_drug: str = ""
    design: str = ""
    allocation: str = ""
    target_enrollment: int | None = None
    summary: str = ""
    arms: list[ParsedArm] = field(default_factory=list)
    endpoints: list[ParsedEndpoint] = field(default_factory=list)
    milestones: list[ParsedMilestone] = field(default_factory=list)
    populations: list[ParsedPopulation] = field(default_factory=list)
    datasets: list[str] = field(default_factory=list)
    shells: list[ParsedShell] = field(default_factory=list)
    metadata: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    parser_version: str = PARSER_VERSION

    @property
    def primary_endpoint(self) -> str:
        return next((e.text for e in self.endpoints if e.kind == "primary"), "")

    def find_population(self, ref: str) -> ParsedPopulation | None:
        """Resolve 'ITT', 'ITTFL', 'Safety', 'Per-Protocol', or a full name to a parsed population."""
        key = _norm(ref)
        if not key:
            return None
        for pop in self.populations:
            name = _norm(pop.name)
            short = _norm(re.sub(r"(?i)\b(population|analysis set|set)\b", "", pop.name))
            flag = _norm(pop.flag)
            flag_stem = flag[:-2] if flag.endswith("fl") else flag
            if key in (name, short, flag, flag_stem) or (len(key) >= 3 and (name.startswith(key) or short.startswith(key))):
                return pop
        return None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ParsedDocument":
        """Rebuild a document from :meth:`to_dict` output (e.g. a stored version snapshot)."""
        known = {f for f in cls.__dataclass_fields__}
        kwargs = {k: v for k, v in data.items() if k in known}
        kwargs["arms"] = [ParsedArm(**a) for a in data.get("arms", [])]
        kwargs["endpoints"] = [ParsedEndpoint(**e) for e in data.get("endpoints", [])]
        kwargs["milestones"] = [ParsedMilestone(**m) for m in data.get("milestones", [])]
        kwargs["populations"] = [
            ParsedPopulation(**{k: v for k, v in p.items() if k != "filter_expression"})
            for p in data.get("populations", [])
        ]
        kwargs["shells"] = [ParsedShell(**sh) for sh in data.get("shells", [])]
        for key in ("datasets", "warnings"):
            kwargs[key] = list(data.get(key, []))
        kwargs["metadata"] = dict(data.get("metadata", {}))
        return cls(**kwargs)

    def content_dict(self) -> dict[str, Any]:
        """Document content without provenance (source name/format/hash/parser/warnings)."""
        data = self.to_dict()
        for key in ("source_name", "source_format", "sha256", "parser_version", "warnings"):
            data.pop(key, None)
        return data

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["primary_endpoint"] = self.primary_endpoint
        for pop, raw in zip(self.populations, data["populations"]):
            raw["filter_expression"] = pop.filter_expression
        return data


# ---- Block model ------------------------------------------------------------------------------------

@dataclass
class Block:
    kind: str  # heading | paragraph | list_item | table
    text: str = ""
    level: int = 0
    rows: list[list[str]] = field(default_factory=list)
    #: Source lines of a paragraph (Markdown joins consecutive lines; "Label: value" lines are kept apart).
    lines: list[str] = field(default_factory=list)


def _clean_text(text: str) -> str:
    text = text.replace("\u00a0", " ").replace("\u200b", "").replace("\t", " ")
    return re.sub(r"[ \r\n]+", " ", text).strip()


# ---- Markdown front-end -----------------------------------------------------------------------------

_MD_INLINE = (
    (re.compile(r"!\[([^\]]*)\]\([^)]*\)"), r"\1"),  # images -> alt text
    (re.compile(r"\[([^\]]+)\]\([^)]*\)"), r"\1"),  # links -> text
    (re.compile(r"<br\s*/?>", re.I), " "),
    (re.compile(r"<[^>]+>"), ""),  # other inline HTML
    (re.compile(r"`([^`]*)`"), r"\1"),
    (re.compile(r"(\*\*|__)(.+?)\1"), r"\2"),
    (re.compile(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])"), r"\1"),
    (re.compile(r"(?<![\w_])_(?!\s)(.+?)(?<!\s)_(?![\w_])"), r"\1"),
    (re.compile(r"~~(.+?)~~"), r"\1"),
    (re.compile(r"\\([\\`*_{}\[\]()#+\-.!|>~])"), r"\1"),
)
_MD_HEADING = re.compile(r"^ {0,3}(#{1,6})\s+(.*?)(?:\s+#+\s*)?$")
_MD_LIST = re.compile(r"^(\s*)(?:[-*+]|\d{1,3}[.)])\s+(.*)$")
_MD_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_MD_FENCE = re.compile(r"^\s*(```|~~~)")


def _md_inline(text: str) -> str:
    for pattern, repl in _MD_INLINE:
        text = pattern.sub(repl, text)
    return _clean_text(text)


def _md_split_row(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    cells, buf, i = [], [], 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line) and line[i + 1] == "|":
            buf.append("|")
            i += 2
            continue
        if ch == "|":
            cells.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    cells.append("".join(buf))
    return [_md_inline(c) for c in cells]


def markdown_to_blocks(text: str) -> list[Block]:
    """Parse CommonMark/GFM-style Markdown into blocks (headings, paragraphs, lists, pipe tables)."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[Block] = []
    para: list[str] = []
    i = 0

    def flush_para() -> None:
        if para:
            joined = _md_inline(" ".join(para))
            if joined:
                blocks.append(Block("paragraph", joined, lines=[_md_inline(p) for p in para]))
            para.clear()

    # YAML-style front matter: "key: value" lines between --- fences become paragraphs.
    if lines and lines[0].strip() == "---":
        end = next((j for j in range(1, len(lines)) if lines[j].strip() in ("---", "...")), None)
        if end is not None:
            for raw in lines[1:end]:
                if raw.strip():
                    blocks.append(Block("paragraph", _md_inline(raw)))
            i = end + 1

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            flush_para()
            i += 1
            continue
        if _MD_FENCE.match(line):
            flush_para()
            fence = _MD_FENCE.match(line).group(1)  # type: ignore[union-attr]
            i += 1
            while i < len(lines) and not lines[i].strip().startswith(fence):
                i += 1
            i += 1
            continue
        if stripped.startswith("<!--"):
            flush_para()
            while i < len(lines) and "-->" not in lines[i]:
                i += 1
            i += 1
            continue
        m = _MD_HEADING.match(line)
        if m:
            flush_para()
            blocks.append(Block("heading", _md_inline(m.group(2)), level=len(m.group(1))))
            i += 1
            continue
        # Setext headings: "Title\n=====" / "Title\n-----"
        if para and re.fullmatch(r"\s{0,3}(=+|-+)\s*", line) and len(para) == 1:
            level = 1 if stripped.startswith("=") else 2
            blocks.append(Block("heading", _md_inline(para[0]), level=level))
            para.clear()
            i += 1
            continue
        if "|" in stripped and i + 1 < len(lines) and _MD_TABLE_SEP.match(lines[i + 1]) and "-" in lines[i + 1]:
            flush_para()
            rows = [_md_split_row(line)]
            i += 2
            while i < len(lines) and lines[i].strip() and "|" in lines[i]:
                rows.append(_md_split_row(lines[i]))
                i += 1
            width = len(rows[0])
            blocks.append(Block("table", rows=[(r + [""] * width)[:width] for r in rows]))
            continue
        m = _MD_LIST.match(line)
        if m:
            flush_para()
            indent = len(m.group(1).expandtabs(4))
            item = [m.group(2)]
            i += 1
            while i < len(lines):
                nxt = lines[i]
                if not nxt.strip() or _MD_LIST.match(nxt) or _MD_HEADING.match(nxt):
                    break
                if len(nxt) - len(nxt.lstrip()) <= indent and not para_continuation(nxt):
                    break
                item.append(nxt.strip())
                i += 1
            blocks.append(Block("list_item", _md_inline(" ".join(item)), level=indent // 2))
            continue
        if stripped.startswith(">"):
            flush_para()
            quote = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip().lstrip(">").strip())
                i += 1
            blocks.extend(markdown_to_blocks("\n".join(quote)))
            continue
        para.append(stripped)
        i += 1
    flush_para()
    return blocks


def para_continuation(line: str) -> bool:
    """Lazy continuation: an unindented non-structural line continues the previous list item."""
    s = line.strip()
    return bool(s) and not s.startswith(("#", "|", ">", "```", "~~~")) and line[:1] not in ("-", "*", "+")


# ---- DOCX front-end ---------------------------------------------------------------------------------

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_SKIP_RUN_CONTAINERS = {f"{_W}del", f"{_W}moveFrom", f"{_W}instrText", f"{_W}delText"}


def _safe_xml(data: bytes, name: str) -> ET.Element:
    head = data[:4096].lower()
    if b"<!doctype" in head or b"<!entity" in data.lower():
        raise ValidationError(f"DOCX part {name} contains a DOCTYPE/ENTITY declaration; refusing to parse it.")
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise ValidationError(f"DOCX part {name} is not well-formed XML: {exc}") from None


def _read_zip_part(zf: zipfile.ZipFile, name: str, *, required: bool) -> bytes | None:
    try:
        info = zf.getinfo(name)
    except KeyError:
        if required:
            raise ValidationError(f"Not a Word document: missing {name}.") from None
        return None
    if info.file_size > MAX_DOCX_XML_BYTES:
        raise ValidationError(f"DOCX part {name} is too large ({info.file_size} bytes uncompressed).")
    return zf.read(info)


class _StyleInfo:
    def __init__(self, root: ET.Element | None) -> None:
        self.names: dict[str, str] = {}
        self.based_on: dict[str, str] = {}
        self.outline: dict[str, int] = {}
        if root is None:
            return
        for st in root.iter(f"{_W}style"):
            sid = st.get(f"{_W}styleId") or ""
            name_el = st.find(f"{_W}name")
            self.names[sid] = (name_el.get(f"{_W}val") if name_el is not None else sid) or sid
            based = st.find(f"{_W}basedOn")
            if based is not None:
                self.based_on[sid] = based.get(f"{_W}val") or ""
            lvl = st.find(f"{_W}pPr/{_W}outlineLvl")
            if lvl is not None and (lvl.get(f"{_W}val") or "").isdigit():
                self.outline[sid] = int(lvl.get(f"{_W}val") or "0")

    def heading_level(self, style_id: str) -> int | None:
        seen: set[str] = set()
        sid = style_id
        while sid and sid not in seen:
            seen.add(sid)
            name = (self.names.get(sid) or sid).strip().lower()
            m = re.fullmatch(r"heading\s*(\d)", name) or re.fullmatch(r"heading(\d)", sid.lower())
            if m:
                return int(m.group(1))
            if name == "title":
                return 1
            if sid in self.outline and self.outline[sid] < 9:
                return self.outline[sid] + 1
            sid = self.based_on.get(sid, "")
        return None

    def is_list_style(self, style_id: str) -> bool:
        name = (self.names.get(style_id) or style_id).lower()
        return "list" in name and "table" not in name


def _run_text(el: ET.Element, out: list[str]) -> None:
    for child in el:
        tag = child.tag
        if tag in _SKIP_RUN_CONTAINERS:
            continue
        if tag == f"{_W}t":
            out.append(child.text or "")
        elif tag in (f"{_W}tab", f"{_W}ptab"):
            out.append(" ")
        elif tag in (f"{_W}br", f"{_W}cr"):
            out.append("\n")
        elif tag == f"{_W}noBreakHyphen":
            out.append("-")
        elif tag in (f"{_W}pPr", f"{_W}rPr"):
            continue
        else:
            _run_text(child, out)


def _paragraph_text(p: ET.Element) -> str:
    out: list[str] = []
    _run_text(p, out)
    return _clean_text("".join(out))


def _cell_text(tc: ET.Element) -> str:
    parts = []
    for child in tc:
        if child.tag == f"{_W}p":
            parts.append(_paragraph_text(child))
        elif child.tag == f"{_W}tbl":
            for row in _table_rows(child):
                parts.append(" ".join(c for c in row if c))
        elif child.tag == f"{_W}sdt":
            content = child.find(f"{_W}sdtContent")
            if content is not None:
                parts.append(_cell_text(content))
    return _clean_text(" ".join(p for p in parts if p))


def _table_rows(tbl: ET.Element) -> list[list[str]]:
    rows: list[list[str]] = []
    previous: dict[int, str] = {}
    for tr in _iter_children(tbl, f"{_W}tr"):
        row: list[str] = []
        col = 0
        for tc in _iter_children(tr, f"{_W}tc"):
            tcpr = tc.find(f"{_W}tcPr")
            span = 1
            vmerge_continue = False
            if tcpr is not None:
                gs = tcpr.find(f"{_W}gridSpan")
                if gs is not None and (gs.get(f"{_W}val") or "").isdigit():
                    span = max(1, int(gs.get(f"{_W}val") or "1"))
                vm = tcpr.find(f"{_W}vMerge")
                if vm is not None and (vm.get(f"{_W}val") or "continue") == "continue":
                    vmerge_continue = True
            text = previous.get(col, "") if vmerge_continue else _cell_text(tc)
            for k in range(span):
                row.append(text if k == 0 else "")
                previous[col + k] = text if k == 0 else ""
            col += span
        rows.append(row)
    width = max((len(r) for r in rows), default=0)
    return [r + [""] * (width - len(r)) for r in rows]


def _iter_children(el: ET.Element, tag: str) -> Iterator[ET.Element]:
    """Direct children with ``tag``, looking through content controls (w:sdt) and custom XML."""
    for child in el:
        if child.tag == tag:
            yield child
        elif child.tag in (f"{_W}sdt", f"{_W}customXml"):
            inner = child.find(f"{_W}sdtContent") if child.tag == f"{_W}sdt" else child
            if inner is not None:
                yield from _iter_children(inner, tag)


def docx_to_blocks(data: bytes) -> list[Block]:
    """Parse a .docx (Office Open XML) byte string into blocks using only the standard library."""
    if len(data) > MAX_DOCUMENT_BYTES:
        raise ValidationError(f"Document is too large ({len(data)} bytes; limit {MAX_DOCUMENT_BYTES}).")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValidationError("Not a valid .docx file (not a ZIP container). Legacy .doc files are not supported.") from None
    with zf:
        document = _safe_xml(_read_zip_part(zf, "word/document.xml", required=True) or b"", "word/document.xml")
        styles_raw = _read_zip_part(zf, "word/styles.xml", required=False)
        styles = _StyleInfo(_safe_xml(styles_raw, "word/styles.xml") if styles_raw else None)
    body = document.find(f"{_W}body")
    if body is None:
        raise ValidationError("Word document has no body.")

    blocks: list[Block] = []

    def walk(container: ET.Element) -> None:
        for child in container:
            tag = child.tag
            if tag == f"{_W}p":
                text = _paragraph_text(child)
                if not text:
                    continue
                ppr = child.find(f"{_W}pPr")
                style_id = ""
                outline: int | None = None
                is_list = False
                ilvl = 0
                if ppr is not None:
                    ps = ppr.find(f"{_W}pStyle")
                    style_id = (ps.get(f"{_W}val") if ps is not None else "") or ""
                    ol = ppr.find(f"{_W}outlineLvl")
                    if ol is not None and (ol.get(f"{_W}val") or "").isdigit() and int(ol.get(f"{_W}val") or "9") < 9:
                        outline = int(ol.get(f"{_W}val") or "0") + 1
                    num = ppr.find(f"{_W}numPr")
                    if num is not None:
                        is_list = True
                        lvl = num.find(f"{_W}ilvl")
                        if lvl is not None and (lvl.get(f"{_W}val") or "").isdigit():
                            ilvl = int(lvl.get(f"{_W}val") or "0")
                level = outline or (styles.heading_level(style_id) if style_id else None)
                if level:
                    blocks.append(Block("heading", text, level=level))
                elif is_list or (style_id and styles.is_list_style(style_id)):
                    blocks.append(Block("list_item", text, level=ilvl))
                else:
                    for line in text.split("\n"):
                        if line.strip():
                            blocks.append(Block("paragraph", _clean_text(line)))
            elif tag == f"{_W}tbl":
                rows = _table_rows(child)
                if rows and any(any(c for c in r) for r in rows):
                    blocks.append(Block("table", rows=rows))
            elif tag == f"{_W}sdt":
                content = child.find(f"{_W}sdtContent")
                if content is not None:
                    walk(content)
            elif tag == f"{_W}customXml":
                walk(child)

    walk(body)
    return blocks


# ---- Extraction helpers -----------------------------------------------------------------------------

def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())


def _heading_key(text: str) -> str:
    t = re.sub(r"^\s*(?:section\s+)?(?:\d+(?:\.\d+)*\.?|[A-Z]\.|[IVX]+\.)\s+", "", text, flags=re.I)
    return t.strip().lower()


_META_ALIASES: dict[str, tuple[str, ...]] = {
    "study_code": ("protocolnumber", "protocolno", "protocolid", "studycode", "studyid", "studynumber", "studyidentifier"),
    "title": ("protocoltitle", "studytitle", "fulltitle", "title", "officialtitle"),
    "protocol_version": ("protocolversion", "protocolversionnumber", "protocolamendment"),
    "document_version": ("version", "documentversion", "sapversion", "versionnumber"),
    "document_date": ("versiondate", "date", "documentdate", "sapdate", "protocoldate", "effectivedate"),
    "sponsor": ("sponsor", "sponsorname"),
    "phase": ("phase", "studyphase", "clinicalphase", "developmentphase"),
    "therapeutic_area": ("therapeuticarea", "ta"),
    "indication": ("indication", "disease", "condition", "targetindication"),
    "investigational_drug": ("investigationalproduct", "investigationaldrug", "studydrug", "imp", "investigationalmedicinalproduct"),
    "design": ("studydesign", "design"),
    "allocation": ("randomization", "randomisation", "randomizationratio", "allocation", "allocationratio"),
    "target_enrollment": ("plannedenrollment", "plannedenrolment", "targetenrollment", "enrollment", "enrolment",
                          "samplesize", "numberofsubjects", "numberofparticipants", "plannedsubjects", "plannedparticipants"),
    "primary_endpoint": ("primaryendpoint", "primaryefficacyendpoint"),
}
_META_LOOKUP = {alias: key for key, aliases in _META_ALIASES.items() for alias in aliases}
_KV_LINE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9 /&()'.-]{0,48}?)\s*[:：]\s*(.+)$")

_COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "code": ("outputid", "output", "outputnumber", "outputno", "id", "number", "no", "tlgid", "tflid", "displayid",
             "tablenumber", "tableid", "code"),
    "title": ("title", "outputtitle", "tabletitle", "displaytitle", "tlgtitle", "tfltitle"),
    "type": ("type", "outputtype", "kind", "displaytype"),
    "template": ("template", "templateid", "catalogid", "catalogtemplate", "tlgtemplate", "standardtemplate"),
    "population": ("population", "analysisset", "analysispopulation", "set", "populationset"),
    "datasets": ("datasets", "dataset", "source", "sourcedatasets", "adamdatasets", "inputdatasets", "data", "sourcedata"),
    "milestone": ("milestone", "delivery", "timing", "cut", "datacut", "deliverymilestone", "deliverable"),
    "method": ("method", "methods", "analysismethod", "statisticalmethod", "analysis", "statistics"),
    "shell": ("shell", "shellref", "shellreference", "shellid", "mock", "mockshell"),
    "footnotes": ("footnotes", "footnote", "notes"),
    "arm": ("arm", "armname", "treatmentarm", "group", "treatmentgroup", "cohort"),
    "short": ("abbreviation", "abbrev", "short", "shortname", "armcode", "key"),
    "ratio": ("ratio", "allocation", "allocationratio", "weight", "randomizationratio"),
    "treatment": ("treatment", "regimen", "intervention", "dose", "description", "dosing"),
    "flag": ("flag", "variable", "flagvariable", "adslflag", "populationflag"),
    "definition": ("definition", "description", "criteria"),
    "ms_name": ("milestone", "name", "event", "milestonename", "activity"),
    "ms_date": ("targetdate", "date", "planneddate", "duedate", "plannedtiming", "targettiming"),
    "ms_desc": ("description", "notes", "details", "comment"),
    "endpoint": ("endpoint", "endpoints", "outcome", "outcomemeasure"),
    "endpoint_kind": ("type", "category", "level", "objective", "endpointtype", "class"),
}


def _columns(header: list[str], *wanted: str) -> dict[str, int]:
    """Map logical column names to indices; first matching header wins, each header used once."""
    normalized = [_norm(h) for h in header]
    used: set[int] = set()
    out: dict[str, int] = {}
    for key in wanted:
        for alias in _COLUMN_ALIASES[key]:
            idx = next((i for i, h in enumerate(normalized) if h == alias and i not in used), None)
            if idx is not None:
                out[key] = idx
                used.add(idx)
                break
    return out


def _cell(row: list[str], cols: dict[str, int], key: str) -> str:
    idx = cols.get(key)
    return row[idx].strip() if idx is not None and idx < len(row) else ""


def _slug(text: str, *, upper: bool = False, max_len: int = 32) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")[:max_len].strip("_")
    return s.upper() if upper else s.lower()


def normalize_phase(value: str) -> str | None:
    """'Phase III' -> 'Phase 3', 'Phase IIb' -> 'Phase 2b', 'Phase I/II' -> 'Phase 1/2'."""
    text = str(value or "").strip()
    if not text:
        return None
    if "observational" in text.lower():
        return "Observational"
    roman = {"iv": "4", "iii": "3", "ii": "2", "i": "1"}

    def conv(tok: str) -> str:
        m = re.fullmatch(r"(iv|iii|ii|i|\d)([ab]?)", tok.lower())
        if not m:
            return ""
        return roman.get(m.group(1), m.group(1)) + m.group(2)

    m = re.search(r"(?i)(?:phase\s*)?\b((?:iv|iii|ii|i|\d)[ab]?)(?:\s*/\s*((?:iv|iii|ii|i|\d)[ab]?))?\b", text)
    if not m:
        return None
    first = conv(m.group(1))
    candidate = f"Phase {first}/{conv(m.group(2))}" if m.group(2) else f"Phase {first}"
    return candidate if candidate in STUDY_PHASES else None


def normalize_version(value: str) -> str:
    """'Version 2.0 (Amendment 1)' -> '2.0'; returns '' when no number is present."""
    m = re.search(r"(\d+(?:\.\d+)*)", str(value or ""))
    return m.group(1) if m else ""


def version_tuple(value: str) -> tuple[int, ...]:
    v = normalize_version(value)
    return tuple(int(p) for p in v.split(".")) if v else ()


_DATE_IN_TEXT = re.compile(
    r"\b(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|\d{1,2}[ -][A-Za-z]{3,9}\.?[ ,-]*\d{2,4}|[A-Za-z]{3,9}\.? \d{1,2},? \d{4})\b"
)


def _find_date(text: str) -> tuple[str | None, str]:
    m = _DATE_IN_TEXT.search(text or "")
    if not m:
        return None, text
    return parse_date(m.group(1)), (text[: m.start()] + text[m.end():]).strip(" -—–:,;")


_DATASET_TOKEN = re.compile(r"\b(AD[A-Z0-9]{1,6}|SUPP[A-Z]{2}|[A-Z]{2})\b")


def _dataset_tokens(text: str, *, strict_sdtm: bool = True) -> list[str]:
    out: list[str] = []
    for tok in _DATASET_TOKEN.findall(text.upper()):
        if tok.startswith("AD") and len(tok) > 2 or tok in KNOWN_CDISC_DATASETS or not strict_sdtm:
            if tok not in out:
                out.append(tok)
    return out


def _output_type(raw_type: str, code: str, section: str) -> str:
    t = raw_type.strip().lower()
    for key, value in (("table", "Table"), ("listing", "Listing"), ("figure", "Graph"), ("graph", "Graph"),
                       ("plot", "Graph"), ("dataset", "Dataset")):
        if key in t:
            return value
    prefix = re.match(r"(?i)^(tab(?:le)?|lis(?:ting)?|fig(?:ure)?|t|l|f|g)[\s._-]*\d", code.strip())
    if prefix:
        p = prefix.group(1)[0].lower()
        return {"t": "Table", "l": "Listing", "f": "Graph", "g": "Graph"}[p]
    s = section.lower()
    if "listing" in s:
        return "Listing"
    if "figure" in s or "graph" in s:
        return "Graph"
    return "Table"


def _normalize_output_code(raw: str, output_type: str) -> str:
    code = raw.strip()
    m = re.match(r"(?i)^(table|listing|figure)\s+(\d[\w.\-]*)$", code)
    if m:
        code = f"{m.group(1)[0].upper()}-{m.group(2)}"
    elif re.fullmatch(r"\d+(?:\.\d+)+", code):
        prefix = {"Table": "T", "Listing": "L", "Graph": "F"}.get(output_type, "T")
        code = f"{prefix}-{code}"
    return code


def _split_list(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"[;\n]+", text or "") if p.strip()]


# ---- Section helpers --------------------------------------------------------------------------------

@dataclass
class _Located:
    block: Block
    path: tuple[str, ...]  # heading keys from outermost to innermost


def _locate(blocks: list[Block]) -> list[_Located]:
    stack: list[tuple[int, str]] = []
    out: list[_Located] = []
    for b in blocks:
        if b.kind == "heading":
            while stack and stack[-1][0] >= b.level:
                stack.pop()
            stack.append((b.level, _heading_key(b.text)))
            out.append(_Located(b, tuple(k for _, k in stack[:-1])))
            continue
        out.append(_Located(b, tuple(k for _, k in stack)))
    return out


def _in_section(loc: _Located, pred: Callable[[str], bool]) -> bool:
    return any(pred(k) for k in loc.path)


def _innermost(loc: _Located, pred: Callable[[str], bool]) -> str:
    return next((k for k in reversed(loc.path) if pred(k)), "")


_IS_ARMS = lambda k: bool(re.search(r"\b(arms?|treatment groups?|study treatments?|study interventions?|treatments? administered)\b", k))  # noqa: E731
_IS_ENDPOINTS = lambda k: "endpoint" in k  # noqa: E731
_IS_MILESTONES = lambda k: bool(re.search(r"\b(milestones?|timelines?|key dates|study schedule|delivery schedule)\b", k))  # noqa: E731
_IS_POPULATIONS = lambda k: bool(re.search(r"\b(analysis (populations?|sets?)|populations?)\b", k))  # noqa: E731
_IS_DATASETS = lambda k: bool(re.search(r"\b(datasets?|data sources?)\b", k))  # noqa: E731
_IS_SUMMARY = lambda k: bool(re.search(r"\b(synopsis|protocol summary|study summary|abstract)\b", k))  # noqa: E731


def _endpoint_kind(text: str) -> str:
    t = text.lower()
    for kind in ("primary", "secondary", "exploratory", "safety", "tertiary"):
        if kind in t:
            return "exploratory" if kind == "tertiary" else kind
    return "other"


# ---- Extraction -------------------------------------------------------------------------------------

def extract(blocks: list[Block], *, source_name: str, source_format: str, sha256: str) -> ParsedDocument:
    """Extract study metadata, arms, endpoints, milestones, populations, datasets and TLG shells."""
    doc = ParsedDocument(source_name=source_name, source_format=source_format, sha256=sha256)
    located = _locate(blocks)
    warn = doc.warnings.append

    # -- document type & fallback title from the first heading
    first_heading = next((b.text for b in blocks if b.kind == "heading"), "")
    head_l = (first_heading + " " + source_name).lower()
    if "statistical analysis plan" in head_l or re.search(r"\bsap\b", head_l):
        doc.document_type = "sap"
    elif "protocol" in head_l:
        doc.document_type = "protocol"

    # -- metadata: key/value lines and 2-column field tables
    def take_meta(label: str, value: str) -> bool:
        key = _META_LOOKUP.get(_norm(label))
        value = value.strip()
        if not key or not value:
            return False
        doc.metadata.setdefault(key, value)
        return True

    def known_kv(line: str) -> re.Match[str] | None:
        m = _KV_LINE.match(line)
        return m if m and len(m.group(1).split()) <= 6 and _norm(m.group(1)) in _META_LOOKUP else None

    for loc in located:
        b = loc.block
        if b.kind in ("paragraph", "list_item"):
            lines = b.lines or [b.text]
            for idx, line in enumerate(lines):
                m = known_kv(line)
                if not m:
                    continue
                value = [m.group(2)]
                for cont in lines[idx + 1:]:  # a value may wrap onto following non-label lines
                    if known_kv(cont):
                        break
                    value.append(cont)
                take_meta(m.group(1), " ".join(value))
        elif b.kind == "table" and b.rows and len(b.rows[0]) == 2:
            hits = sum(1 for r in b.rows if _META_LOOKUP.get(_norm(r[0])))
            if hits >= 2 or (hits == 1 and len(b.rows) <= 2):
                for r in b.rows:
                    take_meta(r[0], r[1])

    md = doc.metadata
    doc.study_code = md.get("study_code", "").split()[0].rstrip(",;") if md.get("study_code") else ""
    doc.title = md.get("title", "") or re.sub(
        r"(?i)^(clinical study protocol|statistical analysis plan|protocol)\s*[:—–-]?\s*", "", first_heading
    ).strip()
    doc.sponsor = md.get("sponsor", "")
    doc.therapeutic_area = md.get("therapeutic_area", "")
    doc.indication = md.get("indication", "")
    doc.investigational_drug = md.get("investigational_drug", "")
    doc.design = md.get("design", "")
    if md.get("phase"):
        phase = normalize_phase(md["phase"])
        if phase:
            doc.phase = phase
        else:
            warn(f"Unrecognized phase '{md['phase']}'.")
    if md.get("allocation"):
        m = re.search(r"\d+(?:\s*:\s*\d+)+", md["allocation"])
        doc.allocation = re.sub(r"\s+", "", m.group(0)) if m else md["allocation"][:40]
    if md.get("target_enrollment"):
        m = re.search(r"\d[\d,]*", md["target_enrollment"])
        if m:
            doc.target_enrollment = int(m.group(0).replace(",", ""))
        else:
            warn(f"Could not read a number from planned enrollment '{md['target_enrollment']}'.")
    if md.get("document_date"):
        doc.document_date = parse_date(md["document_date"]) or _find_date(md["document_date"])[0]
        if not doc.document_date:
            warn(f"Unrecognized document date '{md['document_date']}'.")
    proto_v = normalize_version(md.get("protocol_version", ""))
    doc_v = normalize_version(md.get("document_version", ""))
    if doc.document_type == "protocol":
        proto_v = proto_v or doc_v
        doc_v = doc_v or proto_v
    doc.protocol_version = f"v{proto_v}" if proto_v else ""
    doc.document_version = doc_v
    if not doc.study_code:
        warn("No protocol number / study code found (expected e.g. 'Protocol Number: ACME-ONC-402').")

    # -- summary: first paragraph under a synopsis heading
    for loc in located:
        if loc.block.kind == "paragraph" and _in_section(loc, _IS_SUMMARY) and not _KV_LINE.match(loc.block.text):
            doc.summary = loc.block.text[:1000]
            break

    from_tables = _extract_tables(doc, located)
    _extract_lists(doc, located, from_tables)

    if md.get("primary_endpoint") and not any(e.kind == "primary" for e in doc.endpoints):
        doc.endpoints.insert(0, ParsedEndpoint("primary", md["primary_endpoint"]))
    if not doc.allocation and doc.arms and all(float(a.ratio).is_integer() for a in doc.arms):
        doc.allocation = ":".join(str(int(a.ratio)) for a in doc.arms)

    for ds in list(doc.datasets) + [d for s in doc.shells for d in s.datasets]:
        if ds not in doc.datasets:
            doc.datasets.append(ds)
    unknown = [d for d in doc.datasets if d not in KNOWN_CDISC_DATASETS]
    if unknown:
        warn(f"Non-standard CDISC dataset name(s): {', '.join(unknown)}.")
    for s in doc.shells:
        if s.population and not doc.find_population(s.population) and doc.populations:
            warn(f"Output {s.code}: population '{s.population}' does not match a defined analysis set.")
    return doc


def _extract_tables(doc: ParsedDocument, located: list[_Located]) -> set[str]:
    """Extract table-shaped content; returns the kinds found in tables (lists for those kinds are ignored)."""
    warn = doc.warnings.append
    seen_codes: set[str] = set()
    found: set[str] = set()
    for loc in located:
        b = loc.block
        if b.kind != "table" or len(b.rows) < 2:
            continue
        header, body = b.rows[0], [r for r in b.rows[1:] if any(c.strip() for c in r)]

        shell_cols = _columns(header, "code", "title", "type", "template", "population", "datasets",
                              "milestone", "method", "shell", "footnotes")
        if "code" in shell_cols and "title" in shell_cols:
            found.add("shells")
            section = _innermost(loc, lambda k: bool(re.search(r"tables|figures|listings|outputs|tlg|tfl", k)))
            for r in body:
                raw_code, title = _cell(r, shell_cols, "code"), _cell(r, shell_cols, "title")
                if not raw_code or not title:
                    warn(f"Skipped output row without ID or title: {' | '.join(r)[:80]}")
                    continue
                otype = _output_type(_cell(r, shell_cols, "type"), raw_code, section)
                code = _normalize_output_code(raw_code, otype)
                if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/ -]{0,63}", code):
                    warn(f"Skipped output with invalid ID '{raw_code}'.")
                    continue
                if code.upper() in seen_codes:
                    warn(f"Duplicate output ID '{code}' ignored.")
                    continue
                seen_codes.add(code.upper())
                ds_text = _cell(r, shell_cols, "datasets")
                provided = [f for f in ("template", "population", "datasets", "milestone", "method", "shell", "footnotes")
                            if f in shell_cols]
                doc.shells.append(
                    ParsedShell(
                        code=code,
                        title=title[:240],
                        output_type=otype,
                        template_id=(_cell(r, shell_cols, "template").split() or [""])[0],
                        population=_cell(r, shell_cols, "population"),
                        datasets=_dataset_tokens(ds_text, strict_sdtm=False) if ds_text else [],
                        milestone=_cell(r, shell_cols, "milestone"),
                        method=_cell(r, shell_cols, "method"),
                        shell_reference=_cell(r, shell_cols, "shell"),
                        footnotes=_split_list(_cell(r, shell_cols, "footnotes")),
                        section=section,
                        provided_fields=provided,
                    )
                )
            continue

        pop_cols = _columns(header, "population", "flag", "definition")
        if "population" in pop_cols and ("flag" in pop_cols or "definition" in pop_cols):
            found.add("populations")
            for r in body:
                name = _cell(r, pop_cols, "population")
                if not name:
                    continue
                flag_src = _cell(r, pop_cols, "flag") or name
                m = re.search(r"\b[A-Z][A-Z0-9]{1,6}FL\b", flag_src)
                _add_population(doc, ParsedPopulation(name, m.group(0) if m else "", _cell(r, pop_cols, "definition")))
            continue

        arm_cols = _columns(header, "arm", "short", "ratio", "treatment")
        if "arm" in arm_cols and ({"short", "ratio", "treatment"} & set(arm_cols)):
            found.add("arms")
            for r in body:
                label = _cell(r, arm_cols, "arm")
                if label:
                    _add_arm(doc, label, _cell(r, arm_cols, "short"), _cell(r, arm_cols, "ratio"),
                             _cell(r, arm_cols, "treatment"))
            continue

        ms_cols = _columns(header, "code", "ms_name", "ms_date", "ms_desc")
        if "ms_name" in ms_cols and "ms_date" in ms_cols:
            found.add("milestones")
            for r in body:
                _add_milestone(doc, _cell(r, ms_cols, "code"), _cell(r, ms_cols, "ms_name"),
                               _cell(r, ms_cols, "ms_date"), _cell(r, ms_cols, "ms_desc"))
            continue

        ep_cols = _columns(header, "endpoint", "endpoint_kind")
        if "endpoint" in ep_cols:
            found.add("endpoints")
            default_kind = _endpoint_kind(_innermost(loc, _IS_ENDPOINTS))
            for r in body:
                text = _cell(r, ep_cols, "endpoint")
                if text:
                    kind = _endpoint_kind(_cell(r, ep_cols, "endpoint_kind")) if "endpoint_kind" in ep_cols else default_kind
                    _add_endpoint(doc, kind if kind != "other" else default_kind, text)
            continue

        if _in_section(loc, _IS_DATASETS):
            for r in body:
                for ds in _dataset_tokens(r[0]):
                    if ds not in doc.datasets:
                        doc.datasets.append(ds)
    return found


def _extract_lists(doc: ParsedDocument, located: list[_Located], from_tables: set[str]) -> None:
    # Endpoints: per endpoint heading, list items win; otherwise its paragraphs are the endpoints.
    ep_order: dict[str, None] = {}  # endpoint headings in document order
    ep_items: dict[str, list[str]] = {}
    ep_paras: dict[str, list[str]] = {}
    for loc in located:
        b = loc.block
        if b.kind not in ("list_item", "paragraph"):
            continue
        if _in_section(loc, _IS_ENDPOINTS):
            if "endpoints" in from_tables or (b.kind == "paragraph" and _KV_LINE.match(b.text)):
                continue
            heading = _innermost(loc, _IS_ENDPOINTS)
            ep_order.setdefault(heading)
            (ep_items if b.kind == "list_item" else ep_paras).setdefault(heading, []).append(b.text)
            continue
        if b.kind != "list_item":
            continue
        if _in_section(loc, _IS_ARMS) and "arms" not in from_tables:
            m = re.match(r"^(?P<label>[^:–—]+?)(?:\s*\((?P<short>[^)]{1,24})\))?\s*[:–—]\s*(?P<desc>.*)$", b.text)
            label, short, desc = (m.group("label"), m.group("short") or "", m.group("desc")) if m else (b.text, "", "")
            rm = re.search(r"(?i)ratio\s*[:=]?\s*(\d+(?:\.\d+)?)", b.text)
            _add_arm(doc, label, short, rm.group(1) if rm else "", desc)
        elif _in_section(loc, _IS_POPULATIONS) and "populations" not in from_tables:
            m = re.match(r"^(?P<name>[^:(]+?)\s*(?:\((?P<flag>[A-Z][A-Z0-9]{1,6}FL)\))?\s*:\s*(?P<defn>.*)$", b.text)
            if m:
                _add_population(doc, ParsedPopulation(m.group("name").strip(), m.group("flag") or "", m.group("defn")))
        elif _in_section(loc, _IS_MILESTONES) and "milestones" not in from_tables:
            date, rest = _find_date(b.text)
            cm = re.match(r"^([A-Z][A-Z0-9_-]{1,15})\s*[—–:-]\s*(.+)$", rest)
            code, name = (cm.group(1), cm.group(2)) if cm else ("", rest)
            _add_milestone(doc, code, name.strip(" -—–:"), date or "", "")
        elif _in_section(loc, _IS_DATASETS):
            for ds in _dataset_tokens(b.text.split(":")[0]):
                if ds not in doc.datasets:
                    doc.datasets.append(ds)
    for heading in ep_order:
        for text in ep_items.get(heading) or ep_paras.get(heading, []):
            _add_endpoint(doc, _endpoint_kind(heading), text)


def _add_arm(doc: ParsedDocument, label: str, short: str, ratio_text: str, description: str) -> None:
    label = label.strip()[:160]
    short = short.strip()
    m = re.search(r"\d+(?:\.\d+)?", ratio_text or "")
    ratio = float(m.group(0)) if m else 1.0
    if ratio <= 0:
        doc.warnings.append(f"Arm '{label}': ratio must be positive; using 1.")
        ratio = 1.0
    key = _slug(short or label) or f"arm_{len(doc.arms) + 1}"
    if any(a.key == key for a in doc.arms):
        doc.warnings.append(f"Duplicate arm '{label}' ignored.")
        return
    doc.arms.append(ParsedArm(key=key, label=label, short=(short or label)[:60], ratio=ratio,
                              rank=len(doc.arms) + 1, description=description.strip()[:500]))


def _add_population(doc: ParsedDocument, pop: ParsedPopulation) -> None:
    if any(_norm(p.name) == _norm(pop.name) for p in doc.populations):
        return
    pop.name = pop.name.strip()[:160]
    pop.definition = pop.definition.strip()[:500]
    doc.populations.append(pop)


def _add_milestone(doc: ParsedDocument, code: str, name: str, date_text: str, description: str) -> None:
    name = name.strip()
    if not name:
        return
    date = (parse_date(date_text) or _find_date(date_text)[0]) if date_text else None
    if not date:
        doc.warnings.append(f"Milestone '{name}' skipped: unrecognized target date '{date_text}'.")
        return
    code = (code.strip() or "".join(w[0] for w in re.findall(r"[A-Za-z0-9]+", name)))[:16].upper()
    code = _slug(code, upper=True, max_len=16).replace("_", "-") or "MS"
    if any(m.code == code for m in doc.milestones):
        doc.warnings.append(f"Duplicate milestone code '{code}' ignored.")
        return
    doc.milestones.append(ParsedMilestone(code=code, name=name[:160], target_date=date, description=description.strip()[:500]))


def _add_endpoint(doc: ParsedDocument, kind: str, text: str) -> None:
    text = text.strip()
    if text and not any(e.text == text for e in doc.endpoints):
        doc.endpoints.append(ParsedEndpoint(kind, text))


# ---- Public entry points ----------------------------------------------------------------------------

def _fresh(doc_blocks: list[Block], *, source_name: str, source_format: str, raw: bytes) -> ParsedDocument:
    return extract(doc_blocks, source_name=source_name, source_format=source_format,
                   sha256=hashlib.sha256(raw).hexdigest())


def parse_markdown(text: str, *, source_name: str = "document.md") -> ParsedDocument:
    raw = text.encode("utf-8")
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise ValidationError(f"Document is too large ({len(raw)} bytes; limit {MAX_DOCUMENT_BYTES}).")
    return _fresh(markdown_to_blocks(text.lstrip("\ufeff")), source_name=source_name, source_format="markdown", raw=raw)


def parse_docx(data: bytes, *, source_name: str = "document.docx") -> ParsedDocument:
    return _fresh(docx_to_blocks(data), source_name=source_name, source_format="docx", raw=data)


def detect_format(data: bytes, filename: str = "") -> str:
    suffix = Path(filename).suffix.lower()
    if data[:4] == b"PK\x03\x04" or suffix == ".docx":
        return "docx"
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" or suffix == ".doc":
        raise ValidationError("Legacy binary .doc files are not supported; save the document as .docx.")
    if data[:5] == b"%PDF-" or suffix == ".pdf":
        raise ValidationError("PDF is not supported; provide the protocol/SAP as .docx or Markdown.")
    return "markdown"


def parse_bytes(data: bytes, *, filename: str = "document", fmt: str | None = None) -> ParsedDocument:
    """Parse raw document bytes; the format is taken from ``fmt``, the magic bytes, or the file name."""
    fmt = (fmt or detect_format(data, filename)).lower()
    name = Path(filename).name or "document"
    if fmt in ("docx", "word"):
        return parse_docx(data, source_name=name)
    if fmt in ("md", "markdown", "text", "txt"):
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", errors="replace")
            doc = parse_markdown(text, source_name=name)
            doc.warnings.insert(0, "File is not valid UTF-8; decoded as Windows-1252.")
            return doc
        return parse_markdown(text, source_name=name)
    raise ValidationError(f"Unsupported document format '{fmt}'. Use Markdown (.md) or Word (.docx).")


def parse_file(path: str | Path) -> ParsedDocument:
    p = Path(path)
    size = p.stat().st_size
    if size > MAX_DOCUMENT_BYTES:
        raise ValidationError(f"Document is too large ({size} bytes; limit {MAX_DOCUMENT_BYTES}).")
    return parse_bytes(p.read_bytes(), filename=p.name)


def iter_blocks_text(blocks: Iterable[Block]) -> Iterator[str]:
    """Debug helper: a readable one-line rendering of each block."""
    for b in blocks:
        if b.kind == "table":
            yield f"[table {len(b.rows)}x{len(b.rows[0]) if b.rows else 0}] " + " | ".join(b.rows[0] if b.rows else [])
        else:
            yield f"[{b.kind}{b.level or ''}] {b.text}"
