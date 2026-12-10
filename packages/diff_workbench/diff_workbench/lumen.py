# SPDX-License-Identifier: MIT
"""Read (and re-write) Lumen "study story" HTML exports as ADaM-style datasets.

A Lumen story export is a single self-contained HTML page. Its study data is embedded as
JSON in ``<script type="application/json" id="lumen-story-data">`` with a compact, columnar
layout (subjects, time-to-event, response, adverse events, measurements, questionnaires).
The layout follows the ``random.cdisc.data`` demo study (study ``AB12345``: ADSL, ADAE,
ADTTE, ADRS, ADLB, ADVS, ADEG, ADQS), so it maps back onto ADaM datasets naturally:

=========  ================================================================================
ADSL       one record per subject: ARM/ARMCD/ACTARM/ACTARMCD, SAFFL/ITTFL, the subject
           variables (AGE, AGEGR1, SEX, RACE, COUNTRY, REGION1, STRATA1/2, BMRKR1/2, EOSSTT,
           DCSREAS, DTHFL, ...). Categorical variables are stored as level indices.
ADAE       one record per adverse event; AESEQ numbers a subject's events in story order.
ADTTE      one record per subject and parameter (OS, PFS, ...); ``CNSR = 1 - event``.
ADRS       one record per subject and response parameter; AVALC the category, AVAL its
           1-based position, RSPFL whether the category is a responder category.
ADLB/ADVS  one record per subject, parameter and visit (domains Lab / Vital sign / ECG);
ADEG       BASE = AVAL at the parameter's baseline visit, ABLFL on that record, CHG as
           stored, ANRIND from the stored normal-range indicator (-1/0/1).
ADQS       questionnaire scores; the story carries no baseline visit, so
           ``BASE = AVAL - CHG`` (rounded to the precision of the stored values).
=========  ================================================================================

Only the embedded data is read. Lumen's in-browser "study engine" may re-simulate patients
for a therapeutic-area profile (``meta.setup.area``); such client-side data is not part of
the file and therefore cannot be compared here. :func:`data_fingerprint` hashes the embedded
data without the setup block so identical embedded studies are easy to spot.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from .models import ColumnSpec, DatasetSchema, DatasetTable

STORY_DATA_ID = "lumen-story-data"
STORY_PROFILES_ID = "lumen-story-profiles"
_DATA_RE = re.compile(
    r'(<script\b[^>]*\bid="' + STORY_DATA_ID + r'"[^>]*>)(.*?)(</script>)', re.S | re.I)
_PROFILES_RE = re.compile(
    r'<script\b[^>]*\bid="' + STORY_PROFILES_ID + r'"[^>]*>(.*?)</script>', re.S | re.I)

#: ADaM datasets produced from a story, in the order they are built.
LUMEN_DATASETS: tuple[str, ...] = ("ADSL", "ADAE", "ADTTE", "ADRS", "ADLB", "ADVS", "ADEG", "ADQS")

#: Natural alignment keys of the produced datasets (used for diffs / parity).
LUMEN_KEYS: dict[str, str | tuple[str, ...]] = {
    "ADSL": "USUBJID",
    "ADAE": ("USUBJID", "AESEQ"),
    "ADTTE": ("USUBJID", "PARAMCD"),
    "ADRS": ("USUBJID", "PARAMCD"),
    "ADLB": ("USUBJID", "PARAMCD", "AVISIT"),
    "ADVS": ("USUBJID", "PARAMCD", "AVISIT"),
    "ADEG": ("USUBJID", "PARAMCD", "AVISIT"),
    "ADQS": ("USUBJID", "PARAMCD", "AVISIT"),
}

#: Story measurement domain -> ADaM dataset.
MEAS_DOMAINS: dict[str, str] = {
    "LAB": "ADLB", "LABORATORY": "ADLB", "VITAL SIGN": "ADVS", "VITAL SIGNS": "ADVS",
    "ECG": "ADEG", "QUESTIONNAIRE": "ADQS",
}

_DATASET_LABELS = {
    "ADSL": "Subject-Level Analysis Dataset (Lumen story)",
    "ADAE": "Adverse Events Analysis Dataset (Lumen story)",
    "ADTTE": "Time-to-Event Analysis Dataset (Lumen story)",
    "ADRS": "Response Analysis Dataset (Lumen story)",
    "ADLB": "Laboratory Analysis Dataset (Lumen story)",
    "ADVS": "Vital Signs Analysis Dataset (Lumen story)",
    "ADEG": "ECG Analysis Dataset (Lumen story)",
    "ADQS": "Questionnaire Analysis Dataset (Lumen story)",
}

_SEVERITY = {1: "MILD", 2: "MODERATE", 3: "SEVERE"}
_NRIND = {-1: "LOW", 0: "NORMAL", 1: "HIGH"}

_COMMON_LABELS = {
    "STUDYID": "Study Identifier", "USUBJID": "Unique Subject Identifier",
    "ARM": "Description of Planned Arm", "ARMCD": "Planned Arm Code",
    "ACTARM": "Description of Actual Arm", "ACTARMCD": "Actual Arm Code",
    "SAFFL": "Safety Population Flag", "ITTFL": "Intent-To-Treat Population Flag",
    "AESEQ": "Sequence Number", "AEDECOD": "Dictionary-Derived Term", "AEBODSYS": "Body System or Organ Class",
    "AETOXGR": "Analysis Toxicity Grade", "AESEV": "Severity/Intensity", "AESER": "Serious Event",
    "AEREL": "Causality", "AEACN": "Action Taken with Study Treatment", "ASTDY": "Analysis Start Relative Day",
    "AENDY": "Analysis End Relative Day",
    "PARAMCD": "Parameter Code", "PARAM": "Parameter", "PARCAT1": "Parameter Category 1",
    "AVISIT": "Analysis Visit", "AVISITN": "Analysis Visit (N)", "AVAL": "Analysis Value",
    "AVALC": "Analysis Value (C)", "AVALU": "Analysis Value Unit", "BASE": "Baseline Value",
    "CHG": "Change from Baseline", "ABLFL": "Baseline Record Flag", "ANRLO": "Analysis Normal Range Lower Limit",
    "ANRHI": "Analysis Normal Range Upper Limit", "ANRIND": "Analysis Reference Range Indicator",
    "CNSR": "Censor", "RSPFL": "Responder Flag",
}


class LumenError(ValueError):
    """Raised when a file is not a readable Lumen story export."""


@dataclass
class LumenStory:
    """The embedded data of one Lumen story export."""

    data: dict[str, Any]
    source: str = ""
    html: str | None = field(default=None, repr=False)
    profiles: dict[str, Any] | None = field(default=None, repr=False)

    @property
    def meta(self) -> dict[str, Any]:
        return dict(self.data.get("meta") or {})

    @property
    def study_id(self) -> str:
        return str(self.meta.get("study_id") or "LUMEN")

    @property
    def area(self) -> str | None:
        setup = self.meta.get("setup") or {}
        area = setup.get("area") if isinstance(setup, dict) else None
        return str(area) if area else None

    @property
    def n_subjects(self) -> int:
        return len((self.data.get("subjects") or {}).get("id") or [])

    def to_adam(self, datasets: Iterable[str] | None = None) -> dict[str, DatasetTable]:
        return story_to_adam(self, datasets=datasets)

    def summary(self) -> dict[str, Any]:
        return story_summary(self)


# --------------------------------------------------------------------------- reading


def is_lumen_story(path: str | Path) -> bool:
    """True for an ``.html``/``.htm`` file that embeds Lumen story data."""
    p = Path(path)
    if not p.is_file() or p.suffix.lower() not in (".html", ".htm"):
        return False
    try:
        with p.open("rb") as handle:
            marker = b'id="' + STORY_DATA_ID.encode() + b'"'
            tail = b""
            while True:
                chunk = handle.read(1 << 20)
                if not chunk:
                    return False
                if marker in tail + chunk:
                    return True
                tail = chunk[-len(marker):]
    except OSError:
        return False


def parse_lumen_story_html(text: str, *, source: str = "") -> LumenStory:
    """Parse the text of a story export."""
    match = _DATA_RE.search(text)
    if not match:
        raise LumenError(f"{source or 'HTML'}: no <script id=\"{STORY_DATA_ID}\"> block - not a Lumen story export")
    try:
        data = json.loads(match.group(2))
    except ValueError as exc:
        raise LumenError(f"{source or 'HTML'}: the embedded story data is not valid JSON ({exc})") from None
    if not isinstance(data, dict) or not isinstance(data.get("subjects"), dict):
        raise LumenError(f"{source or 'HTML'}: the embedded story data has no 'subjects' block")
    profiles = None
    pm = _PROFILES_RE.search(text)
    if pm:
        try:
            profiles = json.loads(pm.group(1))
        except ValueError:
            profiles = None
    _check_story(data, source)
    return LumenStory(data=data, source=source, html=text, profiles=profiles)


def read_lumen_story(path: str | Path) -> LumenStory:
    """Read a Lumen story export (``.html``)."""
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise LumenError(f"Cannot read Lumen story {p}: {exc}") from None
    return parse_lumen_story_html(text, source=str(p))


def _check_story(data: dict[str, Any], source: str) -> None:
    """Structural sanity checks (consistent column lengths, valid indices)."""
    where = source or "story"
    subjects = data["subjects"]
    ids = subjects.get("id")
    if not isinstance(ids, list) or not ids:
        raise LumenError(f"{where}: subjects.id is missing or empty")
    n = len(ids)
    if len(set(map(str, ids))) != n:
        raise LumenError(f"{where}: subjects.id contains duplicate subject identifiers")
    for col in ("arm", "actarm", "saf", "itt"):
        if col in subjects and len(subjects[col]) != n:
            raise LumenError(f"{where}: subjects.{col} has {len(subjects[col])} values for {n} subjects")
    for name, var in (subjects.get("vars") or {}).items():
        if len(var.get("values") or []) != n:
            raise LumenError(f"{where}: subjects.vars.{name} has {len(var.get('values') or [])} values for {n} subjects")
    ae = data.get("ae") or {}
    if ae:
        lengths = {k: len(v) for k, v in ae.items() if isinstance(v, list) and k not in ("terms", "socs", "term_soc")}
        if len(set(lengths.values())) > 1:
            raise LumenError(f"{where}: ae columns have different lengths {lengths}")
    for block in list(data.get("meas") or []) + list(data.get("qs") or []):
        lengths = {k: len(block.get(k) or []) for k in ("subj", "visit", "aval", "chg")}
        if block.get("nr") is not None:
            lengths["nr"] = len(block["nr"])
        if len(set(lengths.values())) > 1:
            raise LumenError(f"{where}: measurement {block.get('code')} has columns of different lengths {lengths}")
        if any(not (0 <= s < n) for s in block.get("subj") or []):
            raise LumenError(f"{where}: measurement {block.get('code')} references an unknown subject index")


# --------------------------------------------------------------------------- ADaM conversion


def arm_code(label: str, index: int) -> str:
    """``"A: Drug X"`` -> ``"ARM A"`` (the random.cdisc.data convention); else ``ARM <n>``."""
    m = re.match(r"\s*([A-Za-z0-9]{1,3})\s*:", str(label))
    return f"ARM {m.group(1).upper()}" if m else f"ARM {index + 1}"


def _level(var: Mapping[str, Any], value: Any) -> Any:
    if value is None:
        return None
    if var.get("type") == "cat":
        levels = var.get("levels") or []
        try:
            return levels[int(value)]
        except (IndexError, ValueError, TypeError):
            raise LumenError(f"category index {value!r} outside levels {levels}") from None
    return value


def _yn(value: Any) -> str | None:
    if value is None:
        return None
    return "Y" if int(value) else "N"


def _decimals(value: Any) -> int:
    if value is None or isinstance(value, int):
        return 0
    text = repr(float(value))
    if "e" in text or "E" in text:
        return 12
    return len(text.split(".", 1)[1].rstrip("0")) if "." in text else 0


def _visit_number(name: str, index: int, base: int | None) -> float:
    text = str(name).upper()
    if text == "SCREENING":
        return -1
    if text == "BASELINE":
        return 0
    m = re.match(r"WEEK\s+(\d+)", text)
    if m:
        return int(m.group(1))
    return index - base if base is not None else index + 1


def _story_data(story: LumenStory | Mapping[str, Any]) -> dict[str, Any]:
    return story.data if isinstance(story, LumenStory) else dict(story)


def story_to_adam(story: LumenStory | Mapping[str, Any], datasets: Iterable[str] | None = None,
                  ) -> dict[str, DatasetTable]:
    """Convert story data into ADaM-style :class:`DatasetTable` objects (see module docs)."""
    data = _story_data(story)
    wanted = {d.upper() for d in datasets} if datasets else None
    meta = data.get("meta") or {}
    study_id = str(meta.get("study_id") or "LUMEN")
    subjects = data["subjects"]
    ids = [str(s) for s in subjects["id"]]
    arms = [str(a) for a in data.get("arms") or []]
    source_meta = {"source_format": "lumen-story", "study_id": study_id,
                   "area": (meta.get("setup") or {}).get("area") if isinstance(meta.get("setup"), dict) else None}

    def table(name: str, columns: list[str], rows: list[dict[str, Any]], labels: dict[str, str],
              codelists: dict[str, list[str]] | None = None) -> DatasetTable:
        lab = {c: labels.get(c) or _COMMON_LABELS.get(c, "") for c in columns}
        return DatasetTable(name=name, columns=columns, rows=rows, labels={k: v for k, v in lab.items() if v},
                            codelists=codelists or {}, metadata=dict(source_meta, dataset_label=_DATASET_LABELS.get(name, "")))

    out: dict[str, DatasetTable] = {}

    def arm_of(index: Any) -> tuple[str | None, str | None]:
        if index is None:
            return None, None
        i = int(index)
        if not (0 <= i < len(arms)):
            raise LumenError(f"arm index {i} outside arms {arms}")
        return arms[i], arm_code(arms[i], i)

    if wanted is None or "ADSL" in wanted:
        svars = subjects.get("vars") or {}
        columns = ["STUDYID", "USUBJID", "ARM", "ARMCD", "ACTARM", "ACTARMCD", "SAFFL", "ITTFL"] + [
            v for v in svars if v not in ("STUDYID", "USUBJID")]
        labels = {name: str(var.get("label") or "") for name, var in svars.items()}
        codelists = {name: [str(x) for x in var.get("levels") or []] for name, var in svars.items()
                     if var.get("type") == "cat"}
        codelists["ARM"] = list(arms)
        codelists["ACTARM"] = list(arms)
        rows = []
        for i, usubjid in enumerate(ids):
            arm, armcd = arm_of((subjects.get("arm") or [None] * len(ids))[i])
            act, actcd = arm_of((subjects.get("actarm") or [None] * len(ids))[i])
            row: dict[str, Any] = {
                "STUDYID": study_id, "USUBJID": usubjid, "ARM": arm, "ARMCD": armcd, "ACTARM": act,
                "ACTARMCD": actcd, "SAFFL": _yn((subjects.get("saf") or [None] * len(ids))[i]),
                "ITTFL": _yn((subjects.get("itt") or [None] * len(ids))[i]),
            }
            for name, var in svars.items():
                row[name] = _level(var, var["values"][i])
            rows.append(row)
        out["ADSL"] = table("ADSL", columns, rows, labels, codelists)

    ae = data.get("ae") or {}
    if (wanted is None or "ADAE" in wanted) and ae.get("subj") is not None:
        terms, socs = ae.get("terms") or [], ae.get("socs") or []
        toxicity = str(ae.get("grade_scale") or "toxicity").lower().startswith("tox")
        grade_col = "AETOXGR" if toxicity else "AESEV"
        columns = ["STUDYID", "USUBJID", "AESEQ", "AEDECOD", "AEBODSYS", grade_col, "AESER", "AEREL", "AEACN",
                   "ASTDY", "AENDY"]
        seq: dict[str, int] = {}
        rows = []
        for i, s in enumerate(ae["subj"]):
            usubjid = ids[int(s)]
            seq[usubjid] = seq.get(usubjid, 0) + 1
            grade = (ae.get("grade") or [None] * len(ae["subj"]))[i]
            rows.append({
                "STUDYID": study_id, "USUBJID": usubjid, "AESEQ": seq[usubjid],
                "AEDECOD": terms[int(ae["term"][i])] if ae.get("term") is not None else None,
                "AEBODSYS": socs[int(ae["soc"][i])] if ae.get("soc") is not None else None,
                grade_col: (None if grade is None else (str(int(grade)) if toxicity else _SEVERITY.get(int(grade), str(grade)))),
                "AESER": _yn((ae.get("ser") or [None] * len(ae["subj"]))[i]),
                "AEREL": _yn((ae.get("rel") or [None] * len(ae["subj"]))[i]),
                "AEACN": "DRUG WITHDRAWN" if (ae.get("withdrawn") or [0] * len(ae["subj"]))[i] else None,
                "ASTDY": (ae.get("day") or [None] * len(ae["subj"]))[i],
                "AENDY": (ae.get("end") or [None] * len(ae["subj"]))[i],
            })
        out["ADAE"] = table("ADAE", columns, rows, {"AEACN": "Action Taken with Study Treatment (withdrawn only)"},
                            {"AEDECOD": list(terms), "AEBODSYS": list(socs)})

    if (wanted is None or "ADTTE" in wanted) and data.get("tte"):
        columns = ["STUDYID", "USUBJID", "PARAMCD", "PARAM", "AVAL", "AVALU", "CNSR"]
        rows = []
        for block in data["tte"]:
            for i, usubjid in enumerate(ids):
                time = block["time"][i]
                event = block["event"][i]
                rows.append({"STUDYID": study_id, "USUBJID": usubjid, "PARAMCD": block["code"],
                             "PARAM": block.get("label") or block["code"], "AVAL": time,
                             "AVALU": block.get("unit"), "CNSR": None if event is None else 1 - int(event)})
        out["ADTTE"] = table("ADTTE", columns, rows, {"CNSR": "Censor (0 = event, 1 = censored)"})

    if (wanted is None or "ADRS" in wanted) and data.get("rsp"):
        columns = ["STUDYID", "USUBJID", "PARAMCD", "PARAM", "AVALC", "AVAL", "RSPFL"]
        rows = []
        for block in data["rsp"]:
            cats = [str(c) for c in block.get("cats") or []]
            responders = {str(c) for c in block.get("responders") or []}
            for i, usubjid in enumerate(ids):
                v = block["values"][i]
                avalc = None if v is None else cats[int(v)]
                rows.append({"STUDYID": study_id, "USUBJID": usubjid, "PARAMCD": block["code"],
                             "PARAM": block.get("label") or block["code"], "AVALC": avalc,
                             "AVAL": None if v is None else int(v) + 1,
                             "RSPFL": None if avalc is None else ("Y" if avalc in responders else "N")})
        out["ADRS"] = table("ADRS", columns, rows, {"AVAL": "Analysis Value (category position, 1 = first)",
                                                    "RSPFL": "Responder Flag (category in the story's responders)"})

    bds: dict[str, list[dict[str, Any]]] = {}
    for block in list(data.get("meas") or []) + list(data.get("qs") or []):
        domain = str(block.get("domain") or "").upper()
        ds = MEAS_DOMAINS.get(domain) or ("AD" + (re.sub(r"[^A-Z]", "", domain)[:2] or "XX"))
        if wanted is not None and ds not in wanted:
            continue
        bds.setdefault(ds, []).append(block)
    for ds, blocks in bds.items():
        ranges = any(b.get("nr") is not None or b.get("lo") is not None or b.get("hi") is not None for b in blocks)
        columns = ["STUDYID", "USUBJID", "PARCAT1", "PARAMCD", "PARAM", "AVISIT", "AVISITN", "AVAL", "AVALU",
                   "BASE", "CHG", "ABLFL"] + (["ANRLO", "ANRHI", "ANRIND"] if ranges else [])
        rows = []
        for block in blocks:
            visits = [str(v) for v in block.get("visits") or []]
            base_idx = block.get("base")
            n = len(block.get("subj") or [])
            base_val: dict[int, Any] = {}
            if base_idx is not None:
                for i in range(n):
                    if block["visit"][i] == base_idx:
                        base_val[int(block["subj"][i])] = block["aval"][i]
            nr = block.get("nr")
            for i in range(n):
                s, vi = int(block["subj"][i]), int(block["visit"][i])
                aval, chg = block["aval"][i], block["chg"][i]
                if base_idx is not None:
                    base = base_val.get(s)
                elif aval is not None and chg is not None:
                    base = round(aval - chg, max(_decimals(aval), _decimals(chg)))
                else:
                    base = None
                row = {"STUDYID": study_id, "USUBJID": ids[s], "PARCAT1": block.get("domain"),
                       "PARAMCD": block["code"], "PARAM": block.get("label") or block["code"],
                       "AVISIT": visits[vi], "AVISITN": _visit_number(visits[vi], vi, base_idx),
                       "AVAL": aval, "AVALU": block.get("unit"), "BASE": base, "CHG": chg,
                       "ABLFL": "Y" if (base_idx is not None and vi == base_idx) else None}
                if ranges:
                    ind = None if nr is None else nr[i]
                    row.update({"ANRLO": block.get("lo"), "ANRHI": block.get("hi"),
                                "ANRIND": None if ind is None else _NRIND.get(int(ind), str(ind))})
                rows.append(row)
        labels = {"BASE": "Baseline Value" + ("" if any(b.get("base") is not None for b in blocks)
                                               else " (AVAL - CHG; the story has no baseline visit)")}
        out[ds] = table(ds, columns, rows, labels)

    order = {name: i for i, name in enumerate(LUMEN_DATASETS)}
    return dict(sorted(out.items(), key=lambda kv: (order.get(kv[0], len(order)), kv[0])))


def lumen_schemas(tables: Mapping[str, DatasetTable]) -> dict[str, DatasetSchema]:
    """Contracts for story-derived datasets: the columns a story provides, their types and codelists.

    Zeal's ADaM specs describe a much richer study (dates, SMQs, ...) that a story does not
    carry, so story datasets are checked against what the story format defines instead.
    """
    numeric = {"AGE", "BMRKR1", "AESEQ", "ASTDY", "AENDY", "AVAL", "AVISITN", "BASE", "CHG", "ANRLO", "ANRHI",
               "CNSR"}
    flags = {"SAFFL", "ITTFL", "AESER", "AEREL", "RSPFL"}
    always = {"STUDYID", "USUBJID", "PARAMCD", "PARAM", "AVISIT", "AESEQ", "AEDECOD", "ARM", "ARMCD"}
    out: dict[str, DatasetSchema] = {}
    for name, tbl in tables.items():
        cols = []
        for col in tbl.columns:
            values = [r.get(col) for r in tbl.rows]
            is_num = col in numeric or (
                col not in tbl.codelists and values and all(isinstance(v, (int, float)) or v is None for v in values)
                and any(v is not None for v in values))
            allowed: tuple[str, ...] = ()
            if col in flags:
                allowed = ("Y", "N")
            elif col == "ABLFL":
                allowed = ("Y",)
            elif col == "ANRIND":
                allowed = ("LOW", "NORMAL", "HIGH")
            elif col in tbl.codelists and tbl.codelists[col]:
                allowed = tuple(str(v) for v in tbl.codelists[col])
                if col in ("AEDECOD", "AEBODSYS"):  # normalization upper-cases dictionary terms
                    allowed = tuple(dict.fromkeys(allowed + tuple(v.upper() for v in allowed)))
            measured = col in ("AVAL", "BASE", "CHG", "ANRLO", "ANRHI", "BMRKR1") and name != "ADRS"
            whole = is_num and not measured and all(
                v is None or (isinstance(v, int) and not isinstance(v, bool)) for v in values)
            cols.append(ColumnSpec(
                name=col, label=tbl.labels.get(col, ""), dtype="integer" if whole else ("float" if is_num else "text"),
                required=True, nullable=col not in always, allowed_values=allowed,
                core="Req" if col in always else "Perm", origin="Lumen story"))
        key = LUMEN_KEYS.get(name)
        out[name] = DatasetSchema(
            name=name, label=_DATASET_LABELS.get(name, name), key_column="USUBJID" if name == "ADSL" else None,
            unique_key=name == "ADSL", columns=tuple(cols), required_columns=(),
            standard="Lumen study story (random.cdisc.data layout)",
            description=f"Natural key: {'+'.join(key) if isinstance(key, tuple) else key}" if key else "")
    return out


# --------------------------------------------------------------------------- summaries & writing


def data_fingerprint(story: LumenStory | Mapping[str, Any], *, include_setup: bool = False) -> str:
    """SHA-256 of the embedded data; by default ignoring ``meta.setup``/``meta.generated``."""
    data = copy.deepcopy(_story_data(story))
    meta = data.get("meta")
    if isinstance(meta, dict) and not include_setup:
        for k in ("setup", "generated", "title", "subtitle", "notes"):
            meta.pop(k, None)
    blob = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def story_summary(story: LumenStory) -> dict[str, Any]:
    data = story.data
    meta = story.meta
    tables = story_to_adam(story)
    return {
        "source": story.source,
        "study_id": story.study_id,
        "area": story.area,
        "declared_subjects": meta.get("n"),
        "subjects": story.n_subjects,
        "arms": list(data.get("arms") or []),
        "is_synthetic": meta.get("is_synthetic"),
        "version": meta.get("version"),
        "data_created": meta.get("data_created"),
        "datasets": {name: {"rows": len(t), "columns": len(t.columns)} for name, t in tables.items()},
        "fingerprint": data_fingerprint(story),
        "has_area_profiles": bool(story.profiles),
    }


def story_json_text(data: Mapping[str, Any]) -> str:
    """Serialise story data the way Lumen embeds it (compact JSON, ``<`` escaped)."""
    text = json.dumps(data, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return text.replace("<", "\\u003c")


def write_lumen_story(template: LumenStory | str | Path, data: Mapping[str, Any], path: str | Path) -> Path:
    """Write ``data`` into a copy of a story export (e.g. a modified study for QC testing)."""
    if isinstance(template, LumenStory):
        text = template.html
        if text is None:
            raise LumenError("the template story was parsed without its HTML")
    else:
        text = Path(template).read_text(encoding="utf-8")
    if not _DATA_RE.search(text):
        raise LumenError("the template is not a Lumen story export")
    _check_story(dict(data), "data")
    payload = story_json_text(data)
    new_text = _DATA_RE.sub(lambda m: m.group(1) + payload + m.group(3), text, count=1)
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(new_text, encoding="utf-8")
    return out
