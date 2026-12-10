# SPDX-License-Identifier: MIT
"""Study library for the workbench app: bundled example studies plus user study folders.

A *study* tells the app where its data lives and how to compare it:

* ``compare`` studies have a baseline and a candidate (two folders of ADaM / SDTM files, or
  two dataset files) plus optional keys, tolerances and YAML rule packs;
* ``cuts`` studies have two or more data cuts (oldest first) and optional drift thresholds.

User studies are discovered under the folders given to ``serve --studies DIR``. Each study is
a folder with a ``study.json`` manifest, or one that simply contains ``baseline/`` and
``candidate/`` sub-folders (and/or ``cuts/<label>/`` sub-folders)::

    {
      "title": "ABC-123 ADaM re-run",
      "baseline": "adam_2024_06",            # paths are relative to the study folder
      "candidate": "adam_2024_09",
      "key_map": {"ADLB": ["USUBJID", "PARAMCD", "AVISIT"]},
      "tolerances": {"ADLB": {"AVAL": {"rel_tol": 1e-5}}},
      "rules": ["rules"],
      "cuts": ["cuts/IA1", "cuts/IA2", "cuts/FINAL"],
      "thresholds": "drift_thresholds.yaml"
    }
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .domains import DOMAIN_TOLERANCES, PREPARED_DOMAINS, generate_study_scenario, get_domain
from .fixtures import CUT_DATES, bundled_sdtm_dir, generate_synthetic_cuts
from .ingest import write_dataset_csv

from .resources import DRIFT_THRESHOLDS, LUMEN_RULES_DIR, LUMEN_STUDIES_DIR, PROJECT_ROOT, RULES_DIR  # noqa: F401
_ID_RE = re.compile(r"[^A-Za-z0-9_.-]+")


class StudyError(ValueError):
    """Raised for invalid study folders or manifests."""


@dataclass
class Study:
    id: str
    title: str
    kind: str  # compare | cuts
    source: str  # bundled | synthetic | user
    description: str = ""
    baseline: str | None = None
    candidate: str | None = None
    dataset: str | None = None
    keys: list[str] = field(default_factory=list)
    key_map: dict[str, list[str]] = field(default_factory=dict)
    tolerances: dict[str, dict[str, dict[str, float]]] = field(default_factory=dict)
    rules: list[str] = field(default_factory=list)
    cuts: list[str] = field(default_factory=list)
    cut_labels: list[str] = field(default_factory=list)
    thresholds: str | None = None
    folder: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items()}


def _tol_dict(tols: dict[str, Any]) -> dict[str, dict[str, float]]:
    return {col: {k: v for k, v in (("abs_tol", t.abs_tol), ("rel_tol", t.rel_tol)) if v is not None}
            for col, t in tols.items()}


def _bundled(cache: Path) -> list[Study]:
    """Example studies shipped with the workbench (materialized on first use)."""
    studies: list[Study] = []
    rules = [str(RULES_DIR)] if RULES_DIR.is_dir() else []

    sdtm = bundled_sdtm_dir()
    if sdtm is not None:
        folder = cache / "zeal-001-sdtm-qc"
        qc, prod = folder / "qc_adsl.csv", folder / "production_adsl.csv"
        if not prod.is_file():
            from .parity import derive_qc_adsl

            adsl = derive_qc_adsl(sdtm)
            write_dataset_csv(adsl, qc)
            adsl.rows[0]["AGEGR1"] = "<45"  # the production program's age-45 boundary bug
            write_dataset_csv(adsl, prod)
        studies.append(Study(
            id="ZEAL-001-SDTM-QC", title="ZEAL-001 - independent QC ADSL vs production ADSL", kind="compare",
            source="bundled", dataset="ADSL", keys=["USUBJID"], baseline=str(qc), candidate=str(prod), rules=rules,
            description="Bundled SDTM study ZEAL-001 (400 subjects, fixtures/sdtm): ADSL derived independently from "
                        "SDTM vs a production ADSL carrying one injected AGEGR1 error.",
        ))

    folder = cache / "study-001-transfer"
    if not (folder / "candidate" / "adsl.csv").is_file():
        base, cand, _ = generate_study_scenario(list(PREPARED_DOMAINS), n_subjects=24)
        for side, bundle in (("baseline", base), ("candidate", cand)):
            for name, tbl in bundle.items():
                write_dataset_csv(tbl, folder / side / f"{name.lower()}.csv")
    key_map = {"ADSL": ["USUBJID"], "ADAE": ["RECORD_ID"]}
    key_map.update({d: list(get_domain(d).key_columns) for d in PREPARED_DOMAINS})
    studies.append(Study(
        id="STUDY-001-TRANSFER", title="STUDY-001 - synthetic ADaM transfer (19 datasets)", kind="compare",
        source="synthetic", baseline=str(folder / "baseline"), candidate=str(folder / "candidate"),
        key_map=key_map, rules=rules,
        tolerances={d: _tol_dict(t) for d, t in DOMAIN_TOLERANCES.items() if t},
        description="Synthetic zero-PII study: ADSL, ADAE and 17 prepared domains; the candidate carries injected "
                    "value errors, dropped / re-windowed records, derivation errors and expected numeric noise.",
    ))

    folder = cache / "study-001-cuts"
    if not (folder / "FINAL" / "adsl.csv").is_file():
        for label, bundle in generate_synthetic_cuts():
            for name, tbl in bundle.items():
                write_dataset_csv(tbl, folder / label / f"{name.lower()}.csv")
    studies.append(Study(
        id="STUDY-001-CUTS", title="STUDY-001 - data cuts IA1 -> IA2 -> FINAL", kind="cuts", source="synthetic",
        cuts=[str(folder / label) for label in CUT_DATES], cut_labels=list(CUT_DATES),
        thresholds=str(DRIFT_THRESHOLDS) if DRIFT_THRESHOLDS.is_file() else None,
        description="Synthetic longitudinal cuts with injected attrition, a lost subject, an ALT unit error, lost "
                    "CRP samples and a RACE codelist change.",
    ))
    studies.extend(_lumen_studies(cache))
    return studies


#: The story used as the reference (baseline) of the bundled Lumen studies.
LUMEN_REFERENCE = "oncology"


def _lumen_studies(cache: Path) -> list[Study]:
    """Studies over the bundled Lumen story exports (fixtures/studies/lumen/*.html).

    * ``LUMEN-<AREA>``: the reference story vs another area's story. The embedded data of the
      bundled exports is identical (they differ only in ``meta.setup``), so these compare PASS;
    * ``LUMEN-ONCOLOGY-QC``: the reference story vs a copy with known, injected differences.
    """
    from .lumen import LUMEN_KEYS, read_lumen_story, write_lumen_story

    if not LUMEN_STUDIES_DIR.is_dir():
        return []
    stories = sorted(LUMEN_STUDIES_DIR.glob("*.html"))
    reference = LUMEN_STUDIES_DIR / f"{LUMEN_REFERENCE}.html"
    if not reference.is_file():
        return []
    rules = [str(LUMEN_RULES_DIR)] if LUMEN_RULES_DIR.is_dir() else []
    key_map = {k: [v] if isinstance(v, str) else list(v) for k, v in LUMEN_KEYS.items()}
    out: list[Study] = []

    qc = cache / "lumen-oncology-qc-1" / f"{LUMEN_REFERENCE}_candidate.html"  # bump when the scenario changes
    if not qc.is_file():
        from .fixtures import generate_lumen_qc_candidate

        story = read_lumen_story(reference)
        cand, _ = generate_lumen_qc_candidate(story.data)
        write_lumen_story(story, cand, qc)
    from .fixtures import LUMEN_QC_TOLERANCES

    out.append(Study(
        id="LUMEN-ONCOLOGY-QC", title="Lumen oncology story - QC re-run with injected differences", kind="compare",
        source="bundled", baseline=str(reference), candidate=str(qc), key_map=key_map, rules=rules,
        tolerances={d: _tol_dict(t) for d, t in LUMEN_QC_TOLERANCES.items()},
        description="Lumen story export (study AB12345, 400 subjects) read as ADSL, ADAE, ADTTE, ADRS, ADLB, ADVS, "
                    "ADEG, ADQS vs a copy with 1 AGEGR1 error, 1 ALT value +0.5, 1 missing AE, 1 flipped OS event, "
                    "1 missing PULSE record and in-tolerance CRP noise (rel 1e-7 vs tolerance 1e-6).",
    ))
    for path in stories:
        if path == reference:
            continue
        area = path.stem
        out.append(Study(
            id=f"LUMEN-{_ID_RE.sub('-', area).upper()}", title=f"Lumen story: {area} vs {LUMEN_REFERENCE}",
            kind="compare", source="bundled", baseline=str(reference), candidate=str(path), key_map=key_map,
            rules=rules,
            description=f"Bundled Lumen export '{path.name}' vs '{reference.name}'. The exports embed the same "
                        "study data (AB12345, 400 subjects) and differ only in the therapeutic-area setup that "
                        "Lumen applies in the browser, so this comparison is expected to PASS.",
        ))
    return out


def load_study_folder(folder: str | Path) -> Study | None:
    """A user study from ``folder`` (``study.json`` or baseline/candidate/cuts layout), else None."""
    root = Path(folder).resolve()
    manifest = root / "study.json"
    data: dict[str, Any] = {}
    if manifest.is_file():
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise StudyError(f"{manifest}: invalid JSON ({exc})") from None
        if not isinstance(data, dict):
            raise StudyError(f"{manifest}: expected a JSON object")
    else:
        if (root / "baseline").is_dir() and (root / "candidate").is_dir():
            data = {"baseline": "baseline", "candidate": "candidate"}
        if (root / "cuts").is_dir():
            data["cuts"] = sorted(f"cuts/{p.name}" for p in (root / "cuts").iterdir() if p.is_dir())
        if not data:
            return None

    def resolve(rel: Any, what: str) -> str:
        if not isinstance(rel, str) or not rel:
            raise StudyError(f"{root}: '{what}' must be a path")
        path = (root / rel).resolve()
        if not path.exists():
            raise StudyError(f"{root}: {what} {rel!r} does not exist")
        return str(path)

    cuts = [resolve(c, "cut") for c in data.get("cuts", [])]
    has_compare = "baseline" in data or "candidate" in data
    if not has_compare and len(cuts) < 2:
        raise StudyError(f"{root}: a study needs baseline + candidate, or at least two cuts")
    study = Study(
        id=_ID_RE.sub("-", str(data.get("id") or root.name)).strip("-") or "STUDY",
        title=str(data.get("title") or root.name),
        kind="compare" if has_compare else "cuts",
        source="user",
        description=str(data.get("description") or ""),
        baseline=resolve(data["baseline"], "baseline") if has_compare else None,
        candidate=resolve(data["candidate"], "candidate") if has_compare else None,
        dataset=data.get("dataset"),
        keys=list(data.get("keys") or []),
        key_map={k.upper(): list(v) for k, v in (data.get("key_map") or {}).items()},
        tolerances={k.upper(): v for k, v in (data.get("tolerances") or {}).items()},
        rules=[resolve(r, "rules") for r in data.get("rules", [])],
        cuts=cuts,
        cut_labels=list(data.get("cut_labels") or [Path(c).name for c in cuts]),
        thresholds=resolve(data["thresholds"], "thresholds") if data.get("thresholds") else None,
        folder=str(root),
    )
    return study


def discover_studies(roots: list[str | Path]) -> tuple[list[Study], list[str]]:
    """User studies under ``roots`` (a root may itself be a study). Returns (studies, problems)."""
    studies: list[Study] = []
    problems: list[str] = []
    for root in roots:
        base = Path(root).expanduser()
        if not base.is_dir():
            problems.append(f"Study folder not found: {base}")
            continue
        candidates = [base] + sorted(p for p in base.iterdir() if p.is_dir() and not p.name.startswith("."))
        for folder in candidates:
            try:
                study = load_study_folder(folder)
            except StudyError as exc:
                problems.append(str(exc))
                continue
            if study is not None:
                studies.append(study)
    return studies, problems


class StudyLibrary:
    """Bundled + user studies, keyed by id."""

    def __init__(self, cache_dir: str | Path, user_roots: list[str | Path] | None = None) -> None:
        self.cache_dir = Path(cache_dir)
        self.user_roots = list(user_roots or [])
        self._bundled: list[Study] | None = None

    def studies(self) -> tuple[list[Study], list[str]]:
        if self._bundled is None:
            self._bundled = _bundled(self.cache_dir)
        user, problems = discover_studies(self.user_roots)
        seen = {s.id for s in self._bundled}
        for s in user:
            while s.id in seen:
                s.id += "-2"
            seen.add(s.id)
        return self._bundled + user, problems

    def get(self, study_id: str) -> Study:
        for study in self.studies()[0]:
            if study.id == study_id:
                return study
        raise StudyError(f"Unknown study {study_id!r}")
