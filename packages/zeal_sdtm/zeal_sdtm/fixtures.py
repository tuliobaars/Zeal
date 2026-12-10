# SPDX-License-Identifier: MIT
"""Deterministic synthetic clinical fixtures for SDTM (raw EDC) and ADaM pipelines.

Zero PII: all identifiers use generic synthetic placeholders (STUDY-001, SITE-01,
SUBJ-0001, INV-01). Generated deterministically using Python's ``random.Random``.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import random
from pathlib import Path
from typing import Any

from .blocks import REPO_ROOT
from .fixtures_domains import Context, generate_extended, raw_biomarker_rows, raw_rand_rows
from .sdtm import (
    RAW_AE_OPTIONAL, RAW_AE_REQUIRED, RAW_BIOMARKER_REQUIRED, RAW_DM_OPTIONAL, RAW_DM_REQUIRED,
    RAW_EX_REQUIRED, RAW_LB_REQUIRED, RAW_RAND_REQUIRED, load_raw_edc, raw_edc_files,
)
from .sdtm_domains import DOMAINS
from .table import Table

FIXTURES_ROOT = REPO_ROOT / "fixtures"
RAW_EDC_DIR = FIXTURES_ROOT / "raw_edc"
SDTM_DIR = FIXTURES_ROOT / "sdtm"

_ARMS = [
    ("ARM A", "A: Drug X"),
    ("ARM B", "B: Placebo"),
    ("ARM C", "C: Combination"),
]

_RACES = [
    "WHITE",
    "ASIAN",
    "BLACK OR AFRICAN AMERICAN",
    "AMERICAN INDIAN OR ALASKA NATIVE",
    "OTHER",
]

_ETHNICS = [
    "NOT HISPANIC OR LATINO",
    "HISPANIC OR LATINO",
    "NOT REPORTED",
    "UNKNOWN",
]

_COUNTRIES = ["USA", "CAN", "GBR", "CHE", "JPN", "BRA"]

#: MedDRA-style coding of the AE catalog: PT -> (LLT, HLT, HLGT) as exported by the coding tool.
_AE_CODING = {
    "HEADACHE": ("Headache", "Headaches NEC", "Headaches"),
    "FATIGUE": ("Fatigue", "Asthenic conditions", "General system disorders NEC"),
    "NAUSEA": ("Nausea", "Nausea and vomiting symptoms", "Gastrointestinal signs and symptoms"),
    "RASH": ("Skin rash", "Rashes, eruptions and exanthems NEC", "Epidermal and dermal conditions"),
    "PRURITUS": ("Itching", "Pruritus NEC", "Epidermal and dermal conditions"),
    "COUGH": ("Cough", "Coughing and associated symptoms", "Respiratory disorders NEC"),
    "PNEUMONIA": ("Pneumonia", "Lower respiratory tract and lung infections", "Infections - pathogen unspecified"),
    "ARTHRALGIA": ("Joint pain", "Joint related signs and symptoms", "Joint disorders"),
    "PYREXIA": ("Fever", "Febrile disorders", "Body temperature conditions"),
    "DIZZINESS": ("Dizziness", "Neurological signs and symptoms NEC", "Neurological disorders NEC"),
}

_AE_CATALOG = [
    ("Headache", "HEADACHE", "NERVOUS SYSTEM DISORDERS"),
    ("Fatigue", "FATIGUE", "GENERAL DISORDERS AND ADMINISTRATION SITE CONDITIONS"),
    ("Nausea", "NAUSEA", "GASTROINTESTINAL DISORDERS"),
    ("Skin rash", "RASH", "SKIN AND SUBCUTANEOUS TISSUE DISORDERS"),
    ("Itching", "PRURITUS", "SKIN AND SUBCUTANEOUS TISSUE DISORDERS"),
    ("Cough", "COUGH", "RESPIRATORY, THORACIC AND MEDIASTINAL DISORDERS"),
    ("Pneumonia", "PNEUMONIA", "INFECTIONS AND INFESTATIONS"),
    ("Joint pain", "ARTHRALGIA", "MUSCULOSKELETAL AND CONNECTIVE TISSUE DISORDERS"),
    ("Fever", "PYREXIA", "GENERAL DISORDERS AND ADMINISTRATION SITE CONDITIONS"),
    ("Dizziness", "DIZZINESS", "NERVOUS SYSTEM DISORDERS"),
]


#: Planned treatment per arm code: [(TREATMENT as collected, dose in mg)].
_ARM_TREATMENTS = {
    "ARM A": [("Drug X", 100)],
    "ARM B": [("Placebo", 0)],
    "ARM C": [("Drug X", 50), ("Drug Y", 25)],
}

#: Raw lab catalog: TEST_CODE -> (TEST_NAME, CATEGORY, unit, ref low, ref high, mean, sd, decimals).
_LAB_CATALOG = {
    "ALT": ("Alanine Aminotransferase", "Chemistry", "U/L", "7", "56", 30.0, 14.0, 0),
    "CREAT": ("Creatinine", "Chemistry", "mg/dL", "0.6", "1.3", 0.95, 0.22, 2),
    "HGB": ("Hemoglobin", "Hematology", "g/dL", "12.0", "17.5", 14.2, 1.5, 1),
}

#: Lab visits: (VISIT_NUM, VISIT_NAME, days after first dose; None = screening).
_LAB_VISITS = [(1, "Screening", None), (2, "Day 1", 0), (3, "Week 4", 28), (4, "Week 8", 56)]

#: Case variants seen in raw EDC extracts (normalized by the SDTM mapping).
_UNIT_VARIANTS = {"U/L": ["U/L", "u/L"], "mg/dL": ["mg/dL", "MG/DL", "mg/dl"], "g/dL": ["g/dL", "G/DL"]}
_DOSE_UNIT_VARIANTS = ["mg", "MG", "Milligram"]


def _ddmonyyyy(d: dt.date) -> str:
    return d.strftime("%d%b%Y").upper()


def _raw_ex_rows(subjects: list[dict[str, Any]], seed: int, study_id: str) -> list[dict[str, Any]]:
    """28-day dosing cycles from first dose to last visit (at most 3) for treated subjects."""
    rng = random.Random(f"{seed}:RAW_EX")
    rows: list[dict[str, Any]] = []
    for s in subjects:
        if not s["first_dose"]:
            continue
        first = dt.date.fromisoformat(s["first_dose"])
        last = dt.date.fromisoformat(s["last_visit"])
        for cyc in range(3):
            start = first + dt.timedelta(days=28 * cyc)
            if start > last:
                break
            end = min(start + dt.timedelta(days=27), last)
            final_cycle = cyc == 2 or start + dt.timedelta(days=28) > last
            for trt, dose in _ARM_TREATMENTS[s["arm_cd"]]:
                reduced = dose > 0 and cyc > 0 and rng.random() < 0.15
                start_txt = start.isoformat()
                end_txt = end.isoformat()
                if s["idx"] == 1 and cyc == 0:
                    start_txt += "T09:30"  # first dose with a collected time
                if s["idx"] == 4 and final_cycle:
                    end_txt = end.isoformat()[:7]  # partial end date (YYYY-MM): kept, not imputed
                rows.append({
                    "STUDY_ID": study_id,
                    "SITE_ID": s["site"],
                    "SUBJECT_ID": s["subjid"],
                    "TREATMENT": trt,
                    "DOSE": str(dose // 2 if reduced else dose),
                    "DOSE_UNIT": rng.choice(_DOSE_UNIT_VARIANTS),
                    "DOSE_FORM": rng.choice(["Tablet", "TABLET"]),
                    "ROUTE": rng.choice(["Oral", "ORAL"]),
                    "START_DATE": start_txt,
                    "END_DATE": end_txt,
                })
    return rows


def _raw_lb_rows(subjects: list[dict[str, Any]], seed: int, study_id: str) -> list[dict[str, Any]]:
    """Screening, Day 1, Week 4 and Week 8 labs (screening only for untreated subjects)."""
    rng = random.Random(f"{seed}:RAW_LB")
    rows: list[dict[str, Any]] = []
    for s in subjects:
        consent = dt.date.fromisoformat(s["consent"])
        last = dt.date.fromisoformat(s["last_visit"])
        first = dt.date.fromisoformat(s["first_dose"]) if s["first_dose"] else None
        for vnum, vname, offset in _LAB_VISITS:
            if offset is None:
                when = consent + dt.timedelta(days=rng.randint(0, 2))
            elif first is None:
                break
            else:
                when = first + dt.timedelta(days=offset)
                if when > last:
                    break
            date_txt = when.isoformat()
            if s["idx"] == 5 and vnum == 3:
                date_txt = _ddmonyyyy(when)  # EDC export in DDMONYYYY: mapped to ISO 8601
            for testcd, (name, cat, unit, lo, hi, mean, sd, dec) in _LAB_CATALOG.items():
                value = max(rng.gauss(mean, sd), mean / 5)
                result = f"{value:.{dec}f}"
                not_done, reason = "", ""
                if s["idx"] == 2 and vnum == 2 and testcd == "ALT":
                    result, not_done, reason = "", "Y", "SAMPLE HEMOLYZED"  # baseline falls back to screening
                if s["idx"] == 3 and vnum == 3 and testcd == "ALT":
                    result = "<5"  # below the limit of quantitation: character result only
                rows.append({
                    "STUDY_ID": study_id,
                    "SITE_ID": s["site"],
                    "SUBJECT_ID": s["subjid"],
                    "VISIT_NUM": str(vnum),
                    "VISIT_NAME": vname,
                    "COLLECTION_DATE": date_txt,
                    "TEST_CODE": testcd if rng.random() > 0.1 else testcd.lower(),
                    "TEST_NAME": name,
                    "CATEGORY": cat,
                    "RESULT": result,
                    "RESULT_UNIT": rng.choice(_UNIT_VARIANTS[unit]),
                    "REF_LOW": lo,
                    "REF_HIGH": hi,
                    "NOT_DONE": not_done,
                    "REASON_NOT_DONE": reason,
                })
    return rows


def generate_raw_edc(
    n_subjects: int = 24,
    seed: int = 2026,
    study_id: str = "STUDY-001",
) -> dict[str, Table]:
    """Generate deterministic raw synthetic EDC extracts for all 19 mapped SDTM domains.

    Returns ``RAW_DM``, ``RAW_AE``, ``RAW_EX``, ``RAW_LB`` and the 15 extended
    extracts (``RAW_DS`` ... ``RAW_SV``, see ``fixtures_domains``). DM and AE come
    from one random stream; every other extract uses its own stream seeded from
    ``seed``, so adding a domain never changes the others.
    """
    if n_subjects < 1:
        raise ValueError("n_subjects must be >= 1")
    rng = random.Random(seed)
    base_date = dt.date(2025, 1, 10)

    dm_rows: list[dict[str, Any]] = []
    ae_rows: list[dict[str, Any]] = []
    subjects: list[dict[str, Any]] = []

    for idx in range(1, n_subjects + 1):
        site = f"SITE-{(idx - 1) % 3 + 1:02d}"
        subjid = f"SUBJ-{idx:04d}"
        arm_cd, arm_label = _ARMS[(idx - 1) % len(_ARMS)]
        is_scrnfail = idx == n_subjects and n_subjects >= 12
        is_nottrt = idx == n_subjects - 1 and n_subjects >= 12

        consent = base_date + dt.timedelta(days=rng.randint(0, 60))
        first_dose = "" if (is_scrnfail or is_nottrt) else (consent + dt.timedelta(days=rng.randint(3, 14))).isoformat()
        last_visit_dt = consent + dt.timedelta(days=rng.randint(45, 180))
        last_visit = last_visit_dt.isoformat()

        died = (not is_scrnfail) and (idx % 9 == 0)
        death_flag = "Yes" if died else ""
        death_date = last_visit if died else ""

        if is_scrnfail:
            p_cd, p_arm = "SCRNFAIL", "Screen Failure"
            a_cd, a_arm = "SCRNFAIL", "Screen Failure"
        elif is_nottrt:
            p_cd, p_arm = arm_cd, arm_label
            a_cd, a_arm = "NOTTRT", "Not Treated"
        else:
            p_cd, p_arm = arm_cd, arm_label
            a_cd, a_arm = arm_cd, arm_label

        sex_raw = rng.choice(["Male", "Female", "M", "F"])
        age = rng.randint(24, 78)

        dm_rows.append({
            "INVESTIGATOR_ID": f"INV-{(idx - 1) % 3 + 1:02d}",
            "STUDY_ID": study_id,
            "SITE_ID": site,
            "SUBJECT_ID": subjid,
            "AGE_YRS": str(age),
            "SEX_RAW": sex_raw,
            "RACE_RAW": rng.choice(_RACES),
            "ETHNIC_RAW": rng.choice(_ETHNICS),
            "COUNTRY_ISO3": rng.choice(_COUNTRIES),
            "PLANNED_ARM_CD": p_cd,
            "PLANNED_ARM": p_arm,
            "ACTUAL_ARM_CD": a_cd,
            "ACTUAL_ARM": a_arm,
            "CONSENT_DATE": consent.isoformat(),
            "FIRST_DOSE_DATE": first_dose,
            "LAST_VISIT_DATE": last_visit,
            "DEATH_FLAG": death_flag,
            "DEATH_DATE": death_date,
        })
        subjects.append({
            "idx": idx,
            "site": site,
            "subjid": subjid,
            "arm_cd": arm_cd,
            "consent": consent.isoformat(),
            "first_dose": first_dose,
            "last_visit": last_visit,
            "scrnfail": is_scrnfail,
            "nottrt": is_nottrt,
            "died": died,
            "death_date": death_date,
            "sex": "M" if sex_raw.upper().startswith("M") else "F",
            "age": age,
        })

        if is_scrnfail:
            continue
        n_ae = rng.randint(1, 3)
        for ev_i in range(n_ae):
            verbatim, pt, soc = rng.choice(_AE_CATALOG)
            is_fatal = died and ev_i == n_ae - 1
            if is_fatal:
                sev, grade, serious, fatal, action, outcome = (
                    "Severe", "5", "Yes", "Yes", "DRUG WITHDRAWN", "FATAL"
                )
            else:
                grade_num = rng.choices([1, 2, 3], weights=[55, 32, 13])[0]
                sev = {1: "Mild", 2: "Moderate", 3: "Severe"}[grade_num]
                grade = str(grade_num)
                serious = "Yes" if grade_num >= 3 else "No"
                fatal = "No"
                action = rng.choice(["DOSE NOT CHANGED", "DOSE REDUCED", "DRUG INTERRUPTED"])
                outcome = rng.choice(["RECOVERED/RESOLVED", "RECOVERING/RESOLVING", "NOT RECOVERED/NOT RESOLVED"])
            start_dt = consent + dt.timedelta(days=rng.randint(10, 90))
            end_dt = start_dt + dt.timedelta(days=rng.randint(2, 18))
            ae_rows.append({
                "STUDY_ID": study_id,
                "SITE_ID": site,
                "SUBJECT_ID": subjid,
                "VERBATIM_TERM": verbatim,
                "PREFERRED_TERM": pt,
                "BODY_SYSTEM": soc,
                "SEVERITY": sev,
                "SERIOUS_FLAG": serious,
                "RELATED_FLAG": rng.choice(["Yes", "No"]),
                "ACTION_TAKEN": action,
                "OUTCOME": outcome,
                "FATAL_FLAG": fatal,
                "TOX_GRADE": grade,
                "START_DATE": start_dt.isoformat(),
                "END_DATE": end_dt.isoformat(),
            })
            llt, hlt, hlgt = _AE_CODING[pt]
            ae_rows[-1].update({
                "LOWEST_LEVEL_TERM": llt,
                "HIGH_LEVEL_TERM": hlt,
                "HIGH_LEVEL_GROUP_TERM": hlgt,
                # serious events were hospitalizations (see RAW_HO); fatal ones were also life threatening
                "SAE_CONGENITAL_ANOMALY": "No",
                "SAE_DISABILITY": "No",
                "SAE_HOSPITALIZATION": "Yes" if serious == "Yes" else "No",
                "SAE_LIFE_THREATENING": "Yes" if fatal == "Yes" else "No",
                "SAE_MEDICALLY_IMPORTANT": "No",
            })

    lb_rows = _raw_lb_rows(subjects, seed, study_id)
    out = {
        "RAW_DM": Table.from_records(dm_rows, columns=RAW_DM_REQUIRED + RAW_DM_OPTIONAL, dataset="RAW_DM"),
        "RAW_AE": Table.from_records(ae_rows, columns=RAW_AE_REQUIRED + RAW_AE_OPTIONAL, dataset="RAW_AE"),
        "RAW_EX": Table.from_records(_raw_ex_rows(subjects, seed, study_id), columns=RAW_EX_REQUIRED, dataset="RAW_EX"),
        "RAW_LB": Table.from_records(lb_rows, columns=RAW_LB_REQUIRED, dataset="RAW_LB"),
    }
    ctx = Context(seed=seed, study_id=study_id, subjects=subjects, ae_rows=ae_rows, lb_rows=lb_rows)
    out["RAW_RAND"] = Table.from_records(raw_rand_rows(ctx), columns=RAW_RAND_REQUIRED, dataset="RAW_RAND")
    out["RAW_BIOMARKER"] = Table.from_records(raw_biomarker_rows(ctx), columns=RAW_BIOMARKER_REQUIRED, dataset="RAW_BIOMARKER")
    for name, rows in generate_extended(ctx).items():
        spec = DOMAINS[name.removeprefix("RAW_")]
        out[name] = Table.from_records(rows, columns=list(spec.raw_required), dataset=name)
    return out


def write_raw_edc_fixtures(
    folder: str | Path = RAW_EDC_DIR,
    *,
    n_subjects: int = 24,
    seed: int = 2026,
    study_id: str = "STUDY-001",
) -> dict[str, Any]:
    """Generate and persist synthetic raw EDC CSVs plus a checksum manifest."""
    dest = Path(folder)
    dest.mkdir(parents=True, exist_ok=True)
    tables = generate_raw_edc(n_subjects=n_subjects, seed=seed, study_id=study_id)
    files: dict[str, dict[str, Any]] = {}
    for key, (fname, _) in raw_edc_files().items():
        p = tables[key].to_csv(dest / fname)
        files[fname] = {
            "rows": tables[key].nrows,
            "cols": tables[key].ncols,
            "sha256": hashlib.sha256(p.read_bytes()).hexdigest()[:16],
        }
    manifest = {
        "study_id": study_id,
        "seed": seed,
        "n_subjects": n_subjects,
        "files": files,
    }
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def read_raw_edc_fixtures(folder: str | Path | None = None) -> dict[str, Table]:
    """Read every raw EDC extract of a study folder (default ``fixtures/raw_edc``)."""
    target = Path(folder) if folder is not None else RAW_EDC_DIR
    return load_raw_edc(target, extracts="all")


def read_sdtm_fixtures(folder: str | Path | None = None) -> dict[str, Table]:
    """Read bundled SDTM CSV domains (DM, SUPPDM, EX, DS, AE, VS, and LB if present) from ``fixtures/sdtm``."""
    target = Path(folder) if folder is not None else SDTM_DIR
    if not target.is_dir():
        raise FileNotFoundError(f"SDTM fixtures folder not found: {target}")
    out: dict[str, Table] = {}
    for dom in ("DM", "SUPPDM", "EX", "DS", "AE", "VS", "LB"):
        p = target / f"{dom.lower()}.csv"
        if p.is_file():
            out[dom] = Table.from_csv(p, dataset=dom)
    return out
