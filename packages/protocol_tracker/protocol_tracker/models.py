# SPDX-License-Identifier: MIT
"""Domain models, constants, validation rules, and spreadsheet-style value parsers
for the Zeal Protocol & Deliverable Tracker (v1).

Pure Python 3.11+ standard library only.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import datetime as dt
import re
from typing import Any


# ---- Exceptions -------------------------------------------------------------------------------------

class TrackerError(Exception):
    """Base error for protocol tracker domain operations."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class ValidationError(TrackerError):
    """Raised when input data violates domain validation rules."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=400)


class NotFoundError(TrackerError):
    """Raised when a requested study, template, deliverable, or spec does not exist."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=404)


class ConflictError(TrackerError):
    """Raised when an operation violates a uniqueness or state constraint."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=409)


class AuthenticationError(TrackerError):
    """Raised when credentials or a session token are missing, wrong, expired or locked out."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=401)


class PermissionDeniedError(TrackerError):
    """Raised when an authenticated actor lacks the role, ownership or separation of duties required."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=403)


class StorageBackendError(TrackerError):
    """Raised when a storage backend is misconfigured, unavailable, or cannot run a statement/migration."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=500)


# ---- Domain Constants -------------------------------------------------------------------------------

DELIVERABLE_TYPES: tuple[str, ...] = (
    "Table",
    "Listing",
    "Graph",
    "Dataset",
    "Flow",
    "Milestone",
    "Risk",
    "Issue",
)

STATUS_OPTIONS: tuple[dict[str, Any], ...] = (
    {"value": "Not started", "color": "grey", "done": False},
    {"value": "In progress", "color": "teal", "done": False},
    {"value": "Ready for QC", "color": "violet", "done": False},
    {"value": "In QC", "color": "violet", "done": False},
    {"value": "QC issues", "color": "crimson", "done": False},
    {"value": "Done", "color": "mint", "done": True},
    {"value": "Blocked", "color": "crimson", "done": False},
)

STATUS_VALUES: tuple[str, ...] = tuple(item["value"] for item in STATUS_OPTIONS)
STATUS_COLORS: dict[str, str] = {item["value"]: item["color"] for item in STATUS_OPTIONS}
DONE_STATUSES: frozenset[str] = frozenset(item["value"] for item in STATUS_OPTIONS if item["done"])

# Valid v1 single-user workflow transitions (force=True bypasses for import/correction)
VALID_STATUS_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "Not started": ("In progress", "Blocked", "Done"),
    "In progress": ("Ready for QC", "Blocked", "Not started", "Done"),
    "Ready for QC": ("In QC", "In progress", "QC issues", "Blocked"),
    "In QC": ("Done", "QC issues", "Blocked", "In progress"),
    "QC issues": ("In progress", "Ready for QC", "Blocked"),
    "Blocked": ("Not started", "In progress", "Ready for QC", "QC issues"),
    "Done": ("In progress", "QC issues"),
}

QC_LEVELS: tuple[str, ...] = (
    "Independent programming",
    "Code review",
    "Spot check",
    "None",
)

QC_COLORS: dict[str, str] = {
    "Independent programming": "violet",
    "Code review": "teal",
    "Spot check": "mint",
    "None": "grey",
}

PRIORITIES: tuple[str, ...] = ("High", "Medium", "Low")
PRIORITY_COLORS: dict[str, str] = {"High": "crimson", "Medium": "violet", "Low": "mint"}

RISK_LEVELS: tuple[str, ...] = ("High", "Medium", "Low")
RISK_COLORS: dict[str, str] = {"High": "crimson", "Medium": "violet", "Low": "mint"}

STUDY_PHASES: tuple[str, ...] = (
    "Phase 1",
    "Phase 1/2",
    "Phase 2",
    "Phase 2a",
    "Phase 2b",
    "Phase 3",
    "Phase 3b",
    "Phase 4",
    "Observational",
)

STUDY_STATUSES: tuple[str, ...] = (
    "Planning",
    "Active",
    "Database Lock",
    "Reporting",
    "Completed",
    "Archived",
)

MILESTONE_STATUSES: tuple[str, ...] = (
    "Planned",
    "In progress",
    "At risk",
    "Completed",
)

KNOWN_CDISC_DATASETS: frozenset[str] = frozenset({
    # ADaM
    "ADSL", "ADAE", "ADLB", "ADLBPCA", "ADVS", "ADEG", "ADEX", "ADCM", "ADMH",
    "ADTTE", "ADRS", "ADTR", "ADQS", "ADPC", "ADPP", "ADHY", "ADAB", "ADSAFF",
    "ADAETTE", "ADSUB", "ADPR", "ADHO",
    # SDTM
    "DM", "SUPPDM", "AE", "LB", "VS", "EG", "EX", "CM", "MH", "DS", "DV", "DD",
    "PE", "PC", "PP", "QS", "RS", "TR", "TU", "PR", "HO", "SE", "SV", "TA", "TE", "TI", "TS", "TV",
})

COLORS: tuple[str, ...] = ("teal", "mint", "violet", "crimson", "grey")

COLUMN_TYPES: tuple[str, ...] = ("text", "number", "date", "select", "owner", "check", "link", "output")

DEFAULT_OWNER_PLACEHOLDERS: tuple[str, ...] = (
    "biostat-lead@example.com",
    "prog-01@example.com",
    "prog-02@example.com",
    "prog-03@example.com",
    "qc-01@example.com",
    "qc-02@example.com",
)


# ---- Time & Value Normalization Helpers (ported from Zeal tracker) ---------------------------------

def utc_now() -> str:
    """Return an ISO-8601 UTC timestamp truncated to seconds."""
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


MONTHS: dict[str, int] = {
    m: i + 1
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
    )
}

TRUE_TOKENS: frozenset[str] = frozenset(
    {"yes", "y", "true", "1", "x", "\u2713", "\u2714", "done", "oui", "ja", "sim", "si"}
)
FALSE_TOKENS: frozenset[str] = frozenset(
    {"no", "n", "false", "0", "", "-", "non", "nein", "nao", "n\u00e3o"}
)

HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "code": ("id", "outputid", "deliverableid", "tlgid", "tableid", "number", "shellid", "program"),
    "title": ("task", "name", "description", "activity", "item", "deliverable", "outputtitle"),
    "deliverable_type": ("type", "category", "kind", "outputtype"),
    "template_id": ("output", "template", "templateid", "catalogid", "tlg"),
    "topic": ("domain", "section", "group", "area"),
    "owner": ("fl", "firstline", "firstlineprogrammer", "programmer", "primary", "developer", "assignee"),
    "qc_owner": ("sl", "secondline", "qcprogrammer", "validator", "reviewer", "qcer"),
    "qc_level": ("qc", "qcneed", "qclevel", "qcmethod", "validation", "validationlevel", "qctype"),
    "status": ("state", "progress"),
    "priority": ("prio",),
    "risk": ("risklevel", "riskscore"),
    "milestone": ("targetmilestone", "cut", "delivery", "release"),
    "due_date": ("due", "duedate", "deadline", "date", "targetdate"),
    "notes": ("comments", "comment", "remarks"),
}


def _ymd(year: int, month: int, day: int) -> str | None:
    try:
        return dt.date(year, month, day).isoformat()
    except ValueError:
        return None


def parse_date(value: Any) -> str | None:
    """Parse common spreadsheet date formats into YYYY-MM-DD, or None if invalid."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, dt.datetime):
        return value.date().isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    text = str(value).strip()
    if not text:
        return None
    match = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[T ].*)?", text)
    if match:
        return _ymd(int(match[1]), int(match[2]), int(match[3]))
    match = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})", text)
    if match:
        a, b, y = int(match[1]), int(match[2]), int(match[3])
        y = y + 2000 if y < 100 else y
        if a > 12 >= b:
            return _ymd(y, b, a)
        if b > 12 >= a:
            return _ymd(y, a, b)
        return _ymd(y, b, a)
    match = re.fullmatch(r"(\d{1,2})[ -]([A-Za-z]{3,9})\.?[ ,\-]*(\d{2,4})", text)
    if match and match[2][:3].lower() in MONTHS:
        y = int(match[3])
        return _ymd(y + 2000 if y < 100 else y, MONTHS[match[2][:3].lower()], int(match[1]))
    match = re.fullmatch(r"([A-Za-z]{3,9})\.? (\d{1,2}),? (\d{4})", text)
    if match and match[1][:3].lower() in MONTHS:
        return _ymd(int(match[3]), MONTHS[match[1][:3].lower()], int(match[2]))
    match = re.fullmatch(r"\d{4,5}(?:\.0+)?", text)
    if match:
        serial = int(float(text))
        if 20000 < serial < 80000:
            return (dt.date(1899, 12, 30) + dt.timedelta(days=serial)).isoformat()
    return None


def parse_number(value: Any) -> int | float | None:
    """Parse integer, decimal, grouped, or percentage strings into numbers."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return value
    text = str(value).strip().replace("\u00a0", "").replace(" ", "")
    if not text:
        return None
    is_pct = text.endswith("%")
    text = text.rstrip("%")
    if re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?", text):
        text = text.replace(",", "")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+(,\d+)?", text):
        text = text.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"-?\d+,\d+", text):
        text = text.replace(",", ".")
    try:
        num = float(text)
    except ValueError:
        return None
    num = num / 100.0 if is_pct else num
    if num == int(num) and abs(num) < 1e15 and not is_pct:
        return int(num)
    return num


def parse_bool(value: Any) -> bool | None:
    """Parse common boolean spreadsheet tokens into bool, or None if unrecognized."""
    if isinstance(value, bool):
        return value
    if value is None:
        return None
    low = str(value).strip().lower()
    if low in TRUE_TOKENS:
        return True
    if low in FALSE_TOKENS:
        return False
    return None


def normalize_choice(value: Any, allowed: tuple[str, ...], field_name: str, default: str | None = None) -> str:
    """Match a choice case-insensitively against allowed values or raise ValidationError."""
    if value is None or str(value).strip() == "":
        if default is not None:
            return default
        raise ValidationError(f"{field_name} is required and must be one of: {', '.join(allowed)}.")
    low = str(value).strip().lower()
    for opt in allowed:
        if opt.lower() == low:
            return opt
    raise ValidationError(f"Invalid {field_name} '{value}'. Expected one of: {', '.join(allowed)}.")


def normalize_header_label(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(label or "").lower())


def match_csv_headers(headers: list[str], known_fields: tuple[str, ...] | None = None) -> dict[int, str]:
    """Map spreadsheet/CSV header column indexes to canonical deliverable field keys."""
    fields = known_fields or tuple(HEADER_ALIASES.keys())
    mapping: dict[int, str] = {}
    taken: set[str] = set()
    for idx, raw in enumerate(headers):
        norm = normalize_header_label(raw)
        if not norm:
            continue
        hit: str | None = None
        for key in fields:
            if key in taken:
                continue
            if norm == normalize_header_label(key):
                hit = key
                break
        if hit is None:
            for key in fields:
                if key in taken:
                    continue
                if norm in HEADER_ALIASES.get(key, ()):
                    hit = key
                    break
        if hit:
            mapping[idx] = hit
            taken.add(hit)
    return mapping


def guess_column_type(values: list[str]) -> str:
    """Infer a column type from sample pasted text values."""
    non_empty = [str(v).strip() for v in values if str(v or "").strip()]
    if not non_empty:
        return "text"
    if all(parse_date(v) is not None for v in non_empty) and not all(
        re.fullmatch(r"\d+", v) for v in non_empty
    ):
        return "date"
    if all(parse_number(v) is not None for v in non_empty):
        return "number"
    low = {v.lower() for v in non_empty}
    if low <= (TRUE_TOKENS | FALSE_TOKENS) and len(low) <= 3:
        return "check"
    if len(low) <= max(6, len(non_empty) // 4) and all(len(v) <= 40 for v in non_empty):
        return "select"
    return "text"


def normalize_identifier(value: str, field_name: str = "identifier") -> str:
    """Validate and normalize uppercase/alphanumeric codes like ACME-ONC-301 or T-14.1.1."""
    cleaned = str(value or "").strip()
    if not cleaned:
        raise ValidationError(f"{field_name} cannot be empty.")
    if len(cleaned) > 64:
        raise ValidationError(f"{field_name} must be at most 64 characters.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/ -]{0,63}", cleaned):
        raise ValidationError(
            f"Invalid {field_name} '{cleaned}': use letters, digits, spaces, dots, dashes, slashes, or underscores."
        )
    return cleaned


def validate_owner_placeholder(value: str | None) -> str:
    """Validate an owner placeholder string (email-like handle or role tag)."""
    cleaned = str(value or "").strip()
    if not cleaned:
        return ""
    if len(cleaned) > 120:
        raise ValidationError("Owner placeholder must be at most 120 characters.")
    return cleaned


# ---- Dataclasses ------------------------------------------------------------------------------------

@dataclass
class StudyArm:
    key: str
    label: str
    short: str = ""
    ratio: float = 1.0
    rank: int = 1

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Milestone:
    id: int
    study_id: int
    code: str
    name: str
    target_date: str
    status: str = "Planned"
    description: str = ""
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Study:
    id: int
    study_code: str
    title: str
    protocol_version: str = "v1.0"
    sponsor: str = "Acme Therapeutics"
    therapeutic_area: str = "General"
    indication: str = ""
    phase: str = "Phase 3"
    design: str = ""
    allocation: str = "1:1"
    investigational_drug: str = ""
    summary: str = ""
    target_enrollment: int = 200
    primary_endpoint: str = ""
    status: str = "Active"
    profile_key: str = ""
    arms: list[StudyArm] = field(default_factory=list)
    milestones: list[Milestone] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "study_code": self.study_code,
            "title": self.title,
            "protocol_version": self.protocol_version,
            "sponsor": self.sponsor,
            "therapeutic_area": self.therapeutic_area,
            "indication": self.indication,
            "phase": self.phase,
            "design": self.design,
            "allocation": self.allocation,
            "investigational_drug": self.investigational_drug,
            "summary": self.summary,
            "target_enrollment": self.target_enrollment,
            "primary_endpoint": self.primary_endpoint,
            "status": self.status,
            "profile_key": self.profile_key,
            "arms": [a.to_dict() for a in self.arms],
            "milestones": [m.to_dict() for m in self.milestones],
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class CatalogTemplate:
    id: str
    title: str
    output_type: str
    topic: str
    source_catalog: str = "TLG Catalog"
    featured: bool = False
    ard_ready: bool = False
    datasets: list[str] = field(default_factory=list)
    population: str = ""
    legacy_id: str = ""
    default_qc: str = "Code review"
    default_priority: str = "Medium"
    description: str = ""
    key_variables: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DeliverableSpec:
    id: int
    deliverable_id: int
    spec_version: str = "1.0"
    title: str = ""
    subtitle: str = ""
    population: str = ""
    population_filter: str = ""
    datasets: list[str] = field(default_factory=list)
    key_variables: list[str] = field(default_factory=list)
    analysis_method: str = ""
    shell_reference: str = ""
    footnotes: list[str] = field(default_factory=list)
    ard_enabled: bool = False
    programming_notes: str = ""
    updated_at: str = ""
    updated_by: str = "system"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SpecValidationIssue:
    severity: str  # "error" or "warning"
    field: str
    code: str
    message: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SpecValidationReport:
    deliverable_id: int
    deliverable_code: str
    valid: bool
    score: int
    issues: list[SpecValidationIssue] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "deliverable_id": self.deliverable_id,
            "deliverable_code": self.deliverable_code,
            "valid": self.valid,
            "score": self.score,
            "error_count": sum(1 for i in self.issues if i.severity == "error"),
            "warning_count": sum(1 for i in self.issues if i.severity == "warning"),
            "issues": [i.to_dict() for i in self.issues],
        }


@dataclass
class Deliverable:
    id: int
    study_id: int
    code: str
    title: str
    deliverable_type: str = "Table"
    template_id: str = ""
    topic: str = "General"
    status: str = "Not started"
    owner: str = ""
    qc_owner: str = ""
    qc_level: str = "Code review"
    priority: str = "Medium"
    risk: str = "Low"
    milestone_id: int | None = None
    milestone_code: str = ""
    due_date: str | None = None
    notes: str = ""
    position: float = 1.0
    deleted: bool = False
    has_spec: bool = False
    created_at: str = ""
    updated_at: str = ""
    completed_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AuditEvent:
    id: int
    timestamp: str
    actor: str
    entity_type: str
    entity_id: str
    action: str
    field_name: str = ""
    old_value: Any = None
    new_value: Any = None
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
