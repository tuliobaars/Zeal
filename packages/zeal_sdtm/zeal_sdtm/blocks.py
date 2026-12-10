# SPDX-License-Identifier: MIT
"""Block registry for Zeal SDTM and ADaM visual pipeline blocks.

Blocks are declared with the ``@block`` decorator directly on their pure-Python
implementation so metadata, argument editors, and execution contracts stay in sync.
"""
from __future__ import annotations

import inspect
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import rlit

SCHEMA_VERSION = "zeal-registry/1"

PACKAGE_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_ROOT.parent
SPECS_DIR = PACKAGE_ROOT / "specs"
WEB_DIR = REPO_ROOT / "web"
INDEX_HTML = REPO_ROOT / "index.html"

EDITORS = (
    "column", "columns", "symbols", "conditions", "assign", "labels", "text",
    "number", "bool", "choice", "strings", "named", "aes", "data", "code",
)

CATEGORIES = [
    {"id": "sdtm", "label": "SDTM", "help": "Map raw EDC tables to CDISC SDTM domains (DM, AE, EX, LB and 15 more)", "icon": "data"},
    {"id": "adam", "label": "ADaM", "help": "Build analysis datasets (ADSL, ADAE) from SDTM, one derivation per block", "icon": "adam"},
    {"id": "analyze", "label": "Tables", "help": "Summary tables (TLG) from ADaM: demographics, AE incidence by SOC and PT", "icon": "table"},
]

STAGES = [
    {"id": "source", "label": "Sources", "help": "Raw EDC or SDTM datasets the pipeline reads", "icon": "source"},
    {"id": "start", "label": "Start", "help": "Where rows originate: raw mapping or domain start", "icon": "start"},
    {"id": "merge", "label": "Bring in", "help": "Columns from other datasets: supplemental qualifiers, subject data, treatments", "icon": "merge"},
    {"id": "timing", "label": "Dates", "help": "Dates, times, study days and durations", "icon": "timing"},
    {"id": "flags", "label": "Flags", "help": "Population flags, treatment-emergent, and first occurrences", "icon": "flags"},
    {"id": "events", "label": "Events", "help": "Disposition, death, and adverse event queries", "icon": "events"},
    {"id": "groups", "label": "Baseline & groups", "help": "Baseline values, age groups, and geographic regions", "icon": "groups"},
    {"id": "finish", "label": "Output", "help": "Domain validation and specification finalization", "icon": "finish"},
]
STAGE_IDS = [s["id"] for s in STAGES]

DATASET_LABELS = {
    "RAW_DM": "Raw EDC Demographics (CSV)",
    "RAW_AE": "Raw EDC Adverse Events (CSV)",
    "RAW_EX": "Raw EDC Exposure (CSV)",
    "RAW_LB": "Raw EDC Laboratory (CSV)",
    "RAW_DS": "Raw EDC Disposition (CSV)",
    "RAW_MH": "Raw EDC Medical History (CSV)",
    "RAW_DV": "Raw EDC Protocol Deviations (CSV)",
    "RAW_CE": "Raw EDC Clinical Events (CSV)",
    "RAW_HO": "Raw EDC Healthcare Encounters (CSV)",
    "RAW_CM": "Raw EDC Concomitant Medications (CSV)",
    "RAW_SU": "Raw EDC Substance Use (CSV)",
    "RAW_PR": "Raw EDC Procedures (CSV)",
    "RAW_VS": "Raw EDC Vital Signs (CSV)",
    "RAW_EG": "Raw EDC ECG (CSV)",
    "RAW_PE": "Raw EDC Physical Examination (CSV)",
    "RAW_QS": "Raw EDC Questionnaires (CSV)",
    "RAW_SC": "Raw EDC Subject Characteristics (CSV)",
    "RAW_IE": "Raw EDC Eligibility Criteria (CSV)",
    "RAW_SV": "Raw EDC Subject Visits (CSV)",
    "DM": "Demographics (SDTM)",
    "SUPPDM": "Supplemental DM (SDTM)",
    "EX": "Exposure (SDTM)",
    "DS": "Disposition (SDTM)",
    "AE": "Adverse Events (SDTM)",
    "VS": "Vital Signs (SDTM)",
    "LB": "Laboratory Test Results (SDTM)",
    "MH": "Medical History (SDTM)",
    "DV": "Protocol Deviations (SDTM)",
    "CE": "Clinical Events (SDTM)",
    "HO": "Healthcare Encounters (SDTM)",
    "CM": "Concomitant Medications (SDTM)",
    "SU": "Substance Use (SDTM)",
    "PR": "Procedures (SDTM)",
    "EG": "ECG Test Results (SDTM)",
    "PE": "Physical Examination (SDTM)",
    "QS": "Questionnaires (SDTM)",
    "SC": "Subject Characteristics (SDTM)",
    "IE": "Inclusion/Exclusion Criteria Not Met (SDTM)",
    "SV": "Subject Visits (SDTM)",
    "ADSL": "Subject-Level Analysis Dataset (ADaM)",
    "ADAE": "Adverse Events Analysis Dataset (ADaM)",
    "T_DEMOG": "Table 14.1.1 Demographics (TLG)",
    "T_AE": "Table 14.3.1 TEAEs by SOC and PT (TLG)",
}


def icons() -> dict[str, str]:
    """Load the SVG icon inner markup map from ``web/zeal_icons.json``."""
    icon_file = WEB_DIR / "zeal_icons.json"
    if icon_file.exists():
        return json.loads(icon_file.read_text(encoding="utf-8"))["icons"]
    return {}


def arg(
    name: str,
    label: str | None = None,
    editor: str = "code",
    choices: list[str] | None = None,
    help: str | None = None,
    dots: bool = False,
    placeholder: str | None = None,
    main: bool = False,
    advanced: bool = False,
) -> dict[str, Any]:
    """Declare one block argument editor specification."""
    if editor not in EDITORS:
        raise ValueError(f"unknown editor {editor!r}")
    out: dict[str, Any] = {"name": name, "label": label or name, "editor": editor}
    if choices is not None:
        out["choices"] = list(choices)
    if help:
        out["help"] = help
    if dots:
        out["dots"] = True
    if placeholder:
        out["placeholder"] = placeholder
    if main:
        out["main"] = True
    if advanced:
        out["advanced"] = True
    return out


REF = object()  # sentinel for an unconnected wire socket


@dataclass(frozen=True)
class Code:
    """An insert value passed as raw literal text."""

    code: str


def insert(**kw: Any) -> list[dict[str, Any]]:
    """Build default argument entries for a block dropped from the palette."""
    out: list[dict[str, Any]] = []
    for k, v in kw.items():
        if v is REF:
            out.append({"name": k, "ref": None})
        else:
            out.append({"name": k, "value": v.code if isinstance(v, Code) else rlit.write(v)})
    return out


def reads(arg_name: str, domain: str, vars: list[str]) -> dict[str, Any]:
    """Declare a required input dataset wire and the variables it must contain."""
    return {"arg": arg_name, "domain": domain, "vars": list(vars)}


@dataclass
class Block:
    """Registered block metadata and pure-Python callable implementation."""

    spec: dict[str, Any]
    impl: Callable[..., Any]
    params: list[str] = field(default_factory=list)


_BLOCKS: dict[str, Block] = {}


def block(
    fn: str,
    label: str,
    cat: str,
    help: str,
    *,
    summary: str | None = None,
    input: bool = True,
    args: list[dict[str, Any]] | None = None,
    insert: list[dict[str, Any]] | None = None,
    palette: bool = True,
    hint: str | None = None,
    dataset: tuple[str, ...] = ("ADSL",),
    reads: list[dict[str, Any]] | None = None,
    requires: list[str] | None = None,
    derives: list[str] | dict[str, Any] | None = None,
    rows: str = "preserve",
    version: str = "0.1.0",
    stage: str = "events",
    icon: str | None = None,
):
    """Decorator registering a pure-Python function as a Zeal pipeline block."""

    def deco(f: Callable[..., Any]) -> Callable[..., Any]:
        sig = inspect.signature(f)
        formals = list(sig.parameters)
        if stage not in STAGE_IDS or stage == "source":
            raise ValueError(f"{fn}: unknown stage {stage!r}")
        spec: dict[str, Any] = {
            "fn": fn,
            "label": label,
            "cat": cat,
            "help": help,
            "input": bool(input),
            "formals": formals,
            "args": list(args or []),
            "palette": bool(palette),
            "zeal": {
                "runtime": "python",
                "impl": f"{f.__module__}:{f.__name__}",
                "dataset": list(dataset),
                "reads": list(reads or []),
                "requires": list(requires or []),
                "derives": derives if isinstance(derives, dict) else list(derives or []),
                "rows": rows,
                "version": version,
                "stage": stage,
            },
        }
        if summary:
            spec["summary"] = summary
        if insert:
            spec["insert"] = insert
        if hint:
            spec["hint"] = hint
        if icon:
            spec["icon"] = icon
        if fn in _BLOCKS:
            raise ValueError(f"block {fn} declared twice")
        _BLOCKS[fn] = Block(spec=spec, impl=f, params=formals)
        setattr(f, "zeal_block", spec)
        return f

    return deco


def all_blocks() -> dict[str, Block]:
    """Ensure SDTM and ADaM block modules are imported and return all registered blocks."""
    from . import adam, sdtm, sdtm_derive, sdtm_domains, tlg  # noqa: F401

    return dict(_BLOCKS)


def registry_client() -> dict[str, Any]:
    """Serialize the block registry in the format expected by the Zeal web board."""
    zb = [b.spec for b in all_blocks().values()]
    return {
        "blocks": zb,
        "categories": list(CATEGORIES),
        "datasets": dict(DATASET_LABELS),
        "icons": icons(),
        "zeal": {
            "schema": SCHEMA_VERSION,
            "blocks": [b["fn"] for b in zb],
            "stages": list(STAGES),
        },
    }
