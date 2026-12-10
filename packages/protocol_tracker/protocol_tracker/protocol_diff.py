# SPDX-License-Identifier: MIT
"""Structured v1-vs-v2 diff of Protocol/SAP documents and deliverable impact classification.

This module is pure (no database access): it compares two parsed documents
(:class:`~protocol_tracker.protocol_parser.ParsedDocument` or their ``to_dict()``
snapshots) and classifies the effect of every change on tracked deliverables.

Matching
--------
Items are matched by their natural key first, then by fallback keys, so edits are
reported as *modified* rather than as unrelated removals + additions:

=============  ==============================  =========================================
Section        Primary key                     Fallbacks
=============  ==============================  =========================================
arms           arm key                         label, abbreviation
endpoints      exact text                      text similarity >= 0.6 (reworded endpoint)
milestones     code                            name
populations    ADSL flag (e.g. SAFFL)          name
datasets       dataset name                    -
shells         output ID                       title + template, then title (renumbering)
=============  ==============================  =========================================

Population references are compared semantically ("ITT" == "Intent-to-Treat Population"),
datasets as sets, and a shell column that is absent from either version's table is
treated as "not specified" rather than as a change.

Impact rules
------------
Every change gets an impact level and a scope (which deliverables it reaches):

==========================================  ========  =====================================
Change                                      Level     Deliverables reached
==========================================  ========  =====================================
arm added / removed                         major     all outputs (Table/Listing/Graph/Dataset)
arm label or abbreviation changed           minor     all outputs
population definition/flag changed/removed  major     outputs using that population
population renamed                          minor     outputs using that population
dataset removed                             major     outputs reading that dataset
milestone date/code changed, or removed     schedule  outputs linked to that milestone
output population/datasets/template/type/   major     that output
method changed
output title/footnotes/shell ref changed    minor     that output
output milestone changed                    schedule  that output
output removed or renumbered                removed   that (old) output
metadata, endpoints, additions, arm ratio   info      none (reported as study-level notes)
==========================================  ========  =====================================

Flags per deliverable (status-aware):

* ``stale``    - content changed (major/minor) and work has started (status != Not started)
* ``reqc``     - content changed and the output had reached Ready for QC / In QC / Done
* ``schedule`` - a linked milestone moved and the output is not Done
* ``removed``  - the output is no longer in the document (review, retire or restore)

Outputs that are still "Not started" get no content flags: the import already updated their spec.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import datetime as dt
import difflib
import re
from typing import Any, Callable, Iterable, Mapping, Sequence, TypeVar

from .protocol_parser import ParsedDocument, ParsedShell

SECTIONS = ("metadata", "arms", "endpoints", "milestones", "populations", "datasets", "shells")
METADATA_FIELDS = (
    "study_code", "title", "protocol_version", "document_version", "document_date", "sponsor", "phase",
    "therapeutic_area", "indication", "investigational_drug", "design", "allocation", "target_enrollment", "summary",
)
LEVELS = ("info", "schedule", "minor", "major")  # ascending severity; "removed" is its own category
OUTPUT_TYPES = frozenset({"Table", "Listing", "Graph", "Dataset"})
QC_STATUSES = frozenset({"Ready for QC", "In QC", "Done"})
ENDPOINT_SIMILARITY = 0.6

_SHELL_MAJOR = ("population", "datasets", "template_id", "output_type", "method")
_SHELL_MINOR = ("title", "footnotes", "shell_reference")
_PROVIDED_KEY = {"template_id": "template", "shell_reference": "shell"}  # ParsedShell.provided_fields names

T = TypeVar("T")


# ---- Diff model -------------------------------------------------------------------------------------

@dataclass
class FieldChange:
    field: str
    old: Any
    new: Any


@dataclass
class Change:
    section: str  # one of SECTIONS
    change: str  # added | removed | modified
    key: str  # item identity in the *new* document (old one for removals)
    label: str = ""
    fields: list[FieldChange] = field(default_factory=list)
    note: str = ""  # e.g. "matched by title (renumbered)", "+91 days"
    level: str = "info"  # impact level: info | schedule | minor | major | removed
    scope: tuple[str, ...] = ()  # ("all",) | ("population", flag/name...) | ("dataset", X) | ("milestone", C) | ("output", C)

    def get(self, name: str) -> FieldChange | None:
        return next((f for f in self.fields if f.field == name), None)

    def describe(self) -> str:
        what = {"arms": "arm", "endpoints": "endpoint", "milestones": "milestone", "populations": "population",
                "datasets": "dataset", "shells": "output", "metadata": ""}[self.section]
        name = self.label or self.key
        if self.change in ("added", "removed"):
            text = f"{what} {name} {self.change}".strip()
        else:
            parts = []
            for fc in self.fields:
                if fc.field == "code":
                    parts.append(f"renumbered {fc.old} -> {fc.new}")
                else:
                    parts.append(f"{fc.field} {_value_change(fc.old, fc.new)}")
            text = f"{what} {name}: {'; '.join(parts)}".strip() if what else "; ".join(parts)
        return f"{text} ({self.note})" if self.note else text

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["scope"] = list(self.scope)
        data["description"] = self.describe()
        return data


@dataclass
class DocumentDiff:
    document_type: str
    study_code: str
    from_version: str
    to_version: str
    from_source: str = ""
    to_source: str = ""
    changes: list[Change] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not self.changes

    @property
    def label(self) -> str:
        kind = {"protocol": "Protocol", "sap": "SAP"}.get(self.document_type, "Document")
        return f"{kind} {self.from_version or '?'} -> {self.to_version or '?'}"

    def section(self, name: str) -> list[Change]:
        return [c for c in self.changes if c.section == name]

    def summary(self) -> dict[str, dict[str, int]]:
        out: dict[str, dict[str, int]] = {}
        for c in self.changes:
            bucket = out.setdefault(c.section, {"added": 0, "removed": 0, "modified": 0})
            bucket[c.change] += 1
        return out

    def to_dict(self) -> dict[str, Any]:
        return {
            "document_type": self.document_type,
            "study_code": self.study_code,
            "from_version": self.from_version,
            "to_version": self.to_version,
            "from_source": self.from_source,
            "to_source": self.to_source,
            "label": self.label,
            "is_empty": self.is_empty,
            "summary": self.summary(),
            "changes": [c.to_dict() for c in self.changes],
            "warnings": list(self.warnings),
        }


# ---- Helpers ----------------------------------------------------------------------------------------

def _norm(text: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())


def _short(value: Any, limit: int = 60) -> str:
    text = "(none)" if value in (None, "", []) else str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def text_delta(old: str, new: str, limit: int = 160) -> str:
    """Word-level summary of how a long text changed, e.g. '+Amendment 1 adds ... -placebo'."""
    a, b = str(old or "").split(), str(new or "").split()
    parts: list[str] = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op in ("delete", "replace"):
            parts.append("-" + " ".join(a[i1:i2]))
        if op in ("insert", "replace"):
            parts.append("+" + " ".join(b[j1:j2]))
    return _short(" ".join(parts), limit)


def _value_change(old: Any, new: Any) -> str:
    if isinstance(old, list) or isinstance(new, list):
        o, n = set(old or []), set(new or [])
        delta = [f"+{x}" for x in sorted(n - o)] + [f"-{x}" for x in sorted(o - n)]
        return " ".join(delta) if delta else f"{_short(old)} -> {_short(new)}"
    if isinstance(old, str) and isinstance(new, str) and max(len(old), len(new)) > 60 and old and new:
        return text_delta(old, new)
    return f"{_short(old)} -> {_short(new)}"


def _as_doc(value: ParsedDocument | Mapping[str, Any]) -> ParsedDocument:
    return value if isinstance(value, ParsedDocument) else ParsedDocument.from_dict(dict(value))


def _version_label(doc: ParsedDocument) -> str:
    if doc.document_type == "sap":
        return doc.document_version or doc.protocol_version
    return doc.protocol_version or (f"v{doc.document_version}" if doc.document_version else "")


def _match(
    old: Sequence[T], new: Sequence[T], keys: Sequence[Callable[[T], str]]
) -> tuple[list[tuple[T, T, int]], list[T], list[T]]:
    """Pair items by successive key functions. Returns (pairs with key level, unmatched old, unmatched new)."""
    pairs: list[tuple[T, T, int]] = []
    olds, news = list(old), list(new)
    for level, key in enumerate(keys):
        index: dict[str, list[T]] = {}
        for o in olds:
            k = key(o)
            if k:
                index.setdefault(k, []).append(o)
        rest: list[T] = []
        for n in news:
            k = key(n)
            bucket = index.get(k) if k else None
            if bucket:
                o = bucket.pop(0)
                olds.remove(o)
                pairs.append((o, n, level))
            else:
                rest.append(n)
        news = rest
    return pairs, olds, news


def _fields(old: Any, new: Any, names: Iterable[str]) -> list[FieldChange]:
    out = []
    for name in names:
        a, b = getattr(old, name), getattr(new, name)
        if a != b:
            out.append(FieldChange(name, a, b))
    return out


def _days_between(a: str, b: str) -> int | None:
    try:
        return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days
    except (TypeError, ValueError):
        return None


def _population_identity(doc: ParsedDocument, ref: str) -> str:
    pop = doc.find_population(ref)
    if pop is None:
        return _norm(ref)
    return pop.flag.upper() if pop.flag else _norm(pop.name)


# ---- Diff engine ------------------------------------------------------------------------------------

def diff_documents(old: ParsedDocument | Mapping[str, Any], new: ParsedDocument | Mapping[str, Any]) -> DocumentDiff:
    """Compare two versions of a Protocol/SAP and return every structural change with its impact."""
    a, b = _as_doc(old), _as_doc(new)
    diff = DocumentDiff(
        document_type=b.document_type if b.document_type != "unknown" else a.document_type,
        study_code=b.study_code or a.study_code,
        from_version=_version_label(a),
        to_version=_version_label(b),
        from_source=a.source_name,
        to_source=b.source_name,
    )
    if a.document_type != b.document_type and "unknown" not in (a.document_type, b.document_type):
        diff.warnings.append(f"Comparing a {a.document_type} with a {b.document_type}; sections may not line up.")
    if a.study_code and b.study_code and a.study_code.upper() != b.study_code.upper():
        diff.warnings.append(f"Documents belong to different studies ({a.study_code} vs {b.study_code}).")

    add = diff.changes.append

    # metadata (field level)
    for name in METADATA_FIELDS:
        va, vb = getattr(a, name), getattr(b, name)
        if va == vb or (va in (None, "") and vb in (None, "")):
            continue
        kind = "added" if va in (None, "") else "removed" if vb in (None, "") else "modified"
        add(Change("metadata", kind, name, label=name, fields=[FieldChange(name, va, vb)]))

    # arms
    pairs, removed, added = _match(a.arms, b.arms, [lambda x: x.key, lambda x: _norm(x.label), lambda x: _norm(x.short)])
    for o, n, lvl in pairs:
        fields = _fields(o, n, ("key", "label", "short", "ratio", "rank", "description"))
        if fields:
            visible = any(f.field in ("label", "short", "key") for f in fields)
            add(Change("arms", "modified", n.key, n.label, fields, note="matched by label" if lvl else "",
                       level="minor" if visible else "info", scope=("all",) if visible else ()))
    for o in removed:
        add(Change("arms", "removed", o.key, o.label, level="major", scope=("all",)))
    for n in added:
        add(Change("arms", "added", n.key, n.label, note=f"ratio {n.ratio:g}", level="major", scope=("all",)))

    # endpoints (no identifiers: exact text, then similarity)
    pairs_e, rem_e, add_e = _match(a.endpoints, b.endpoints, [lambda x: _norm(x.text)])
    candidates = sorted(
        ((difflib.SequenceMatcher(None, o.text.lower(), n.text.lower()).ratio(), i, j)
         for i, o in enumerate(rem_e) for j, n in enumerate(add_e)),
        reverse=True,
    )
    used_o: set[int] = set()
    used_n: set[int] = set()
    for score, i, j in candidates:
        if score < ENDPOINT_SIMILARITY or i in used_o or j in used_n:
            continue
        used_o.add(i)
        used_n.add(j)
        pairs_e.append((rem_e[i], add_e[j], 1))
    for o, n, lvl in pairs_e:
        fields = _fields(o, n, ("kind", "text"))
        if fields:
            add(Change("endpoints", "modified", n.kind, _short(n.text, 80), fields, note="reworded" if lvl else ""))
    for i, o in enumerate(rem_e):
        if i not in used_o:
            add(Change("endpoints", "removed", o.kind, _short(o.text, 80)))
    for j, n in enumerate(add_e):
        if j not in used_n:
            add(Change("endpoints", "added", n.kind, _short(n.text, 80)))

    # milestones
    pairs_m, rem_m, add_m = _match(a.milestones, b.milestones, [lambda x: x.code.upper(), lambda x: _norm(x.name)])
    for o, n, _lvl in pairs_m:
        fields = _fields(o, n, ("code", "name", "target_date", "description"))
        if not fields:
            continue
        note = ""
        days = _days_between(o.target_date, n.target_date) if o.target_date != n.target_date else None
        if days is not None:
            note = f"{days:+d} days"
        moved = any(f.field in ("target_date", "code") for f in fields)
        add(Change("milestones", "modified", n.code, n.name, fields, note=note,
                   level="schedule" if moved else "info",
                   scope=("milestone", o.code.upper(), n.code.upper()) if moved else ()))
    for o in rem_m:
        add(Change("milestones", "removed", o.code, o.name, level="schedule", scope=("milestone", o.code.upper())))
    for n in add_m:
        add(Change("milestones", "added", n.code, n.name, note=n.target_date))

    # populations
    def pop_key(p: Any) -> str:
        return p.flag.upper() if p.flag else _norm(p.name)

    pairs_p, rem_p, add_p = _match(a.populations, b.populations, [pop_key, lambda x: _norm(x.name)])
    for o, n, _lvl in pairs_p:
        fields = _fields(o, n, ("name", "flag", "definition"))
        if not fields:
            continue
        semantic = any(f.field in ("flag", "definition") for f in fields)
        add(Change("populations", "modified", n.flag or n.name, n.name, fields,
                   level="major" if semantic else "minor",
                   scope=("population", *{o.flag.upper(), n.flag.upper(), _norm(o.name), _norm(n.name)} - {""})))
    for o in rem_p:
        add(Change("populations", "removed", o.flag or o.name, o.name, level="major",
                   scope=("population", *{o.flag.upper(), _norm(o.name)} - {""})))
    for n in add_p:
        add(Change("populations", "added", n.flag or n.name, n.name))

    # datasets
    old_ds = {d.upper() for d in a.datasets}
    new_ds = {d.upper() for d in b.datasets}
    for d in sorted(old_ds - new_ds):
        add(Change("datasets", "removed", d, d, level="major", scope=("dataset", d)))
    for d in sorted(new_ds - old_ds):
        add(Change("datasets", "added", d, d))

    # shells (TLG outputs)
    pairs_s, rem_s, add_s = _match(
        a.shells, b.shells,
        [lambda x: x.code.upper(), lambda x: f"{_norm(x.title)}|{x.template_id.upper()}", lambda x: _norm(x.title)],
    )
    for o, n, lvl in pairs_s:
        fields = _shell_fields(a, b, o, n)
        if not fields:
            continue
        if lvl:  # renumbered: the old deliverable is superseded by the new output ID
            add(Change("shells", "modified", n.code, n.title, fields, note="matched by title (renumbered)",
                       level="removed", scope=("output", o.code.upper())))
            continue
        names = {f.field for f in fields}
        level = ("major" if names & set(_SHELL_MAJOR) else "minor" if names & set(_SHELL_MINOR)
                 else "schedule" if "milestone" in names else "info")
        add(Change("shells", "modified", n.code, n.title, fields, level=level, scope=("output", n.code.upper())))
    for o in rem_s:
        add(Change("shells", "removed", o.code, o.title, level="removed", scope=("output", o.code.upper())))
    for n in add_s:
        add(Change("shells", "added", n.code, n.title, note=n.output_type))
    return diff


def _shell_fields(a: ParsedDocument, b: ParsedDocument, o: ParsedShell, n: ParsedShell) -> list[FieldChange]:
    out: list[FieldChange] = []
    if o.code.upper() != n.code.upper():
        out.append(FieldChange("code", o.code, n.code))
    for name in ("title", "output_type", "template_id", "population", "datasets", "milestone", "method",
                 "shell_reference", "footnotes"):
        provided = _PROVIDED_KEY.get(name, name)
        if provided in ("template", "population", "datasets", "milestone", "method", "shell", "footnotes") and not (
            provided in o.provided_fields and provided in n.provided_fields
        ):
            continue  # the column is missing from one version's table: not comparable
        va, vb = getattr(o, name), getattr(n, name)
        if name == "population":
            same = _population_identity(a, va) == _population_identity(b, vb)
        elif name == "datasets":
            same = {x.upper() for x in va} == {x.upper() for x in vb}
        elif name in ("template_id", "milestone"):
            same = str(va).upper() == str(vb).upper()
        else:
            same = va == vb
        if not same:
            out.append(FieldChange(name, va, vb))
    return out


# ---- Impact classification --------------------------------------------------------------------------

@dataclass
class DeliverableView:
    """What impact classification needs to know about a tracked deliverable."""

    id: int
    code: str
    status: str
    deliverable_type: str = "Table"
    milestone_code: str = ""
    population: str = ""
    population_filter: str = ""
    datasets: list[str] = field(default_factory=list)


@dataclass
class DeliverableImpact:
    deliverable_id: int
    code: str
    status: str
    level: str  # most severe: removed | major | minor | schedule
    flags: list[str]
    reasons: list[str]
    levels: list[str] = field(default_factory=list)  # every level that reached this deliverable
    reasons_by_level: dict[str, list[str]] = field(default_factory=dict)

    @property
    def content_level(self) -> str:
        """Severity used for stale/reqc flags."""
        return "major" if "major" in self.levels else "minor"

    def reasons_for(self, flag_type: str) -> list[str]:
        """Only the reasons relevant to one flag (a moved milestone is not a reason to re-QC)."""
        wanted = {"stale": ("major", "minor"), "reqc": ("major", "minor")}.get(flag_type, (flag_type,))
        return [r for lvl in wanted for r in self.reasons_by_level.get(lvl, [])]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _reaches(change: Change, d: DeliverableView) -> bool:
    if not change.scope:
        return False
    kind, values = change.scope[0], set(change.scope[1:])
    if kind == "all":
        return d.deliverable_type in OUTPUT_TYPES
    if kind == "output":
        return d.code.upper() in values
    if kind == "milestone":
        return bool(d.milestone_code) and d.milestone_code.upper() in values
    if kind == "dataset":
        return bool(values & {x.upper() for x in d.datasets})
    if kind == "population":
        flags = set(re.findall(r"\b[A-Z][A-Z0-9]{1,7}FL\b", d.population_filter.upper()))
        return bool(values & flags) or _norm(d.population) in values
    return False


def flags_for(level_set: set[str], status: str) -> list[str]:
    """Status-aware flag derivation (see module docstring)."""
    flags: list[str] = []
    content = bool(level_set & {"major", "minor"})
    if content and status != "Not started":
        flags.append("stale")
        if status in QC_STATUSES:
            flags.append("reqc")
    if "schedule" in level_set and status != "Done":
        flags.append("schedule")
    if "removed" in level_set:
        flags.append("removed")
    return flags


def classify_impact(diff: DocumentDiff, deliverables: Iterable[DeliverableView]) -> list[DeliverableImpact]:
    """Map every change in ``diff`` onto the deliverables it reaches and derive their flags."""
    impacts: list[DeliverableImpact] = []
    for d in deliverables:
        levels: set[str] = set()
        reasons: list[str] = []
        by_level: dict[str, list[str]] = {}
        for change in diff.changes:
            if change.level == "info" or not _reaches(change, d):
                continue
            level = change.level
            text = change.describe()
            if change.scope[0] == "output" and change.section == "shells" and change.get("code") is not None:
                text = f"renumbered to {change.key} in {diff.label}; this output ID is superseded"
            elif change.section == "shells" and change.change == "removed":
                text = f"output removed in {diff.label}"
            else:
                text = f"{diff.label}: {text}"
            levels.add(level)
            if text not in reasons:
                reasons.append(text)
            bucket = by_level.setdefault(level, [])
            if text not in bucket:
                bucket.append(text)
        if not levels:
            continue
        top = "removed" if "removed" in levels else max(levels, key=LEVELS.index)
        impacts.append(DeliverableImpact(d.id, d.code, d.status, top, flags_for(levels, d.status), reasons,
                                         sorted(levels), by_level))
    return impacts


def study_level_notes(diff: DocumentDiff) -> list[str]:
    """Changes that do not map to specific deliverables (metadata, endpoints, additions, ...)."""
    return [f"{c.section}: {c.describe()}" for c in diff.changes if c.level == "info"]


# ---- Text rendering ---------------------------------------------------------------------------------

_SYMBOL = {"added": "+", "removed": "-", "modified": "~"}


def render_diff(diff: DocumentDiff, impacts: Sequence[DeliverableImpact] | None = None) -> str:
    """Human-readable report used by the CLI."""
    lines = [f"{diff.study_code or '?'}  {diff.label}  ({len(diff.changes)} change(s))"]
    if diff.from_source or diff.to_source:
        lines.append(f"  {diff.from_source or '?'} -> {diff.to_source or '?'}")
    for w in diff.warnings:
        lines.append(f"  Warning: {w}")
    if diff.is_empty:
        lines.append("  No structural changes.")
    for section in SECTIONS:
        items = diff.section(section)
        if not items:
            continue
        lines.append(section.upper())
        for c in items:
            tag = "" if c.level == "info" else f"  [{c.level}]"
            if section == "metadata":
                fc = c.fields[0]
                lines.append(f"  {_SYMBOL[c.change]} {c.key}: {_value_change(fc.old, fc.new)}{tag}")
            elif c.change == "modified" and c.fields:
                head = f"  ~ {c.key}" + (f" {c.label}" if c.label and c.label != c.key else "")
                lines.append(head + (f"  ({c.note})" if c.note else "") + tag)
                for fc in c.fields:
                    lines.append(f"      {fc.field}: {_value_change(fc.old, fc.new)}")
            else:
                lines.append(f"  {_SYMBOL[c.change]} {c.key}  {c.label if c.label != c.key else ''}"
                             + (f"  ({c.note})" if c.note else "") + tag)
    if impacts is not None:
        lines.append("IMPACT ON DELIVERABLES")
        if not impacts:
            lines.append("  None.")
        for im in impacts:
            flags = ", ".join(im.flags) or "no flag (not started; spec already updated)"
            lines.append(f"  {im.code:<14} {im.status:<13} {im.level:<8} {flags}")
            for r in im.reasons:
                lines.append(f"      - {r}")
    return "\n".join(lines)
