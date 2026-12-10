# SPDX-License-Identifier: MIT
"""Deterministic synthetic clinical dataset fixtures (zero PII, pure stdlib)."""
from __future__ import annotations

import datetime as dt
import math
import random
from pathlib import Path
from typing import Any

from .models import ColumnTolerance, DatasetTable
from .preprocess import round_half_away, study_day
from .specs import variable_labels_map

ARMS = (
    ("ARM A", "A: Drug X"),
    ("ARM B", "B: Placebo"),
    ("ARM C", "C: Combination"),
)
COUNTRIES = (
    ("USA", "North America"),
    ("CAN", "North America"),
    ("GBR", "Europe"),
    ("CHE", "Europe"),
    ("JPN", "Asia"),
)
RACES = ("ASIAN", "WHITE", "BLACK OR AFRICAN AMERICAN", "MULTIPLE")
ETHNICITIES = ("NOT HISPANIC OR LATINO", "HISPANIC OR LATINO", "NOT REPORTED")
AE_CATALOG = (
    ("Headache", "HEADACHE", "NERVOUS SYSTEM DISORDERS", "1", "N", "N", None, None, None),
    ("Rash", "RASH", "SKIN AND SUBCUTANEOUS TISSUE DISORDERS", "2", "N", "Y", "Severe cutaneous adverse reactions (SMQ)", "BROAD", None),
    ("Pneumonia", "PNEUMONIA", "INFECTIONS AND INFESTATIONS", "3", "Y", "N", None, None, "Infections (CQ)"),
    ("Nausea", "NAUSEA", "GASTROINTESTINAL DISORDERS", "1", "N", "Y", None, None, None),
    ("ALT Increased", "ALANINE AMINOTRANSFERASE INCREASED", "INVESTIGATIONS", "2", "N", "Y", None, None, None),
)


def bundled_sdtm_dir() -> Path | None:
    """Return the bundled SDTM fixture directory if present in the workspace."""
    from .resources import SDTM_DIR

    candidate = SDTM_DIR
    if candidate.is_dir() and (candidate / "dm.csv").is_file():
        return candidate
    return None


def generate_synthetic_adsl(
    *,
    n_subjects: int = 24,
    seed: int = 20260501,
    study_id: str = "STUDY-001",
    age_cutoff: int = 45,
) -> DatasetTable:
    """Generate a clean synthetic ADSL DatasetTable with zero PII."""
    rng = random.Random(seed)
    base_date = dt.date(2024, 1, 15)
    columns = [
        "STUDYID", "USUBJID", "SUBJID", "SITEID", "INVID",
        "AGE", "AGEU", "AGEGR1", "SEX", "RACE", "ETHNIC",
        "COUNTRY", "REGION1", "ARM", "ARMCD", "ACTARM", "ACTARMCD",
        "TRT01P", "TRT01A", "TRTSDT", "TRTEDT", "TRTDURD",
        "RANDDT", "ITTFL", "SAFFL", "EOTSTT", "EOSSTT", "DCSREAS",
        "DTHFL", "DTHDT", "DTHDTF", "HEIGHTBL", "WEIGHTBL", "BMIBL",
        "STRATA1", "STRATA2", "BMRKR1", "BMRKR2",
    ]
    rows: list[dict[str, Any]] = []
    for i in range(1, n_subjects + 1):
        site_num = 101 + (i - 1) // 8
        subjid = f"{i:04d}"
        usubjid = f"{study_id}-{site_num}-{subjid}"
        armcd, arm = ARMS[(i - 1) % len(ARMS)]
        country, region = COUNTRIES[rng.randrange(len(COUNTRIES))]
        age = 45 if i == 1 else (44 if i == 2 else rng.randint(24, 74))
        agegr1 = f"<{age_cutoff}" if age < age_cutoff else f">={age_cutoff}"
        sex = "F" if i % 2 == 0 else "M"
        race = RACES[rng.randrange(len(RACES))]
        ethnic = ETHNICITIES[rng.randrange(len(ETHNICITIES))]

        rand_dt = base_date + dt.timedelta(days=rng.randint(0, 120))
        untreated = (i == 3)
        if untreated:
            actarmcd, actarm = "NOTTRT", "Not Treated"
            trt01a = None
            trtsdt = trtedt = None
            trtdurd = None
            saffl = "N"
            eotstt = None
        else:
            actarmcd, actarm = armcd, arm
            trt01a = arm
            start_dt = rand_dt + dt.timedelta(days=rng.randint(1, 5))
            dur = rng.randint(45, 220)
            end_dt = start_dt + dt.timedelta(days=dur - 1)
            trtsdt = start_dt.isoformat()
            trtedt = end_dt.isoformat()
            trtdurd = dur
            saffl = "Y"
            eotstt = "COMPLETED" if i % 5 != 0 else "DISCONTINUED"

        died = (i % 9 == 0)
        dthfl = "Y" if died else "N"
        if died and trtedt:
            dth_date = dt.date.fromisoformat(trtedt) + dt.timedelta(days=12)
            dthdt = dth_date.isoformat()
            dthdtf = "D" if i == 9 else None
            eosstt = "DISCONTINUED"
            dcsreas = "DEATH"
        else:
            dthdt = None
            dthdtf = None
            eosstt = "ONGOING" if i % 7 == 0 else "COMPLETED"
            dcsreas = None

        height = round(rng.uniform(155.0, 190.0), 1)
        weight = round(rng.uniform(52.0, 98.0), 1)
        bmi = round_half_away(weight / ((height / 100.0) ** 2), digits=1)
        bmrkr1 = round(rng.uniform(1.2, 9.8), 4)
        bmrkr2 = ("LOW", "MEDIUM", "HIGH")[i % 3]

        rows.append({
            "STUDYID": study_id,
            "USUBJID": usubjid,
            "SUBJID": subjid,
            "SITEID": str(site_num),
            "INVID": f"INV-{site_num - 100:02d}",
            "AGE": age,
            "AGEU": "YEARS",
            "AGEGR1": agegr1,
            "SEX": sex,
            "RACE": race,
            "ETHNIC": ethnic,
            "COUNTRY": country,
            "REGION1": region,
            "ARM": arm,
            "ARMCD": armcd,
            "ACTARM": actarm,
            "ACTARMCD": actarmcd,
            "TRT01P": arm,
            "TRT01A": trt01a,
            "TRTSDT": trtsdt,
            "TRTEDT": trtedt,
            "TRTDURD": trtdurd,
            "RANDDT": rand_dt.isoformat(),
            "ITTFL": "Y",
            "SAFFL": saffl,
            "EOTSTT": eotstt,
            "EOSSTT": eosstt,
            "DCSREAS": dcsreas,
            "DTHFL": dthfl,
            "DTHDT": dthdt,
            "DTHDTF": dthdtf,
            "HEIGHTBL": height,
            "WEIGHTBL": weight,
            "BMIBL": bmi,
            "STRATA1": ("A", "B", "C")[i % 3],
            "STRATA2": ("S1", "S2")[i % 2],
            "BMRKR1": bmrkr1,
            "BMRKR2": bmrkr2,
        })

    labels = variable_labels_map("ADSL")
    return DatasetTable(
        name="ADSL",
        columns=columns,
        rows=rows,
        labels={c: labels.get(c, "") for c in columns if c in labels},
        metadata={"study_id": study_id, "generator": "synthetic_adsl", "seed": seed},
    )


def generate_synthetic_adae(
    adsl: DatasetTable,
    *,
    seed: int = 20260501,
) -> DatasetTable:
    """Generate a synthetic ADAE DatasetTable aligned to an ADSL table."""
    rng = random.Random(seed + 17)
    columns = [
        "RECORD_ID", "STUDYID", "USUBJID", "AESEQ", "AETERM", "AEDECOD",
        "AEBODSYS", "AESOC", "AETOXGR", "AESER", "AEREL", "ASTDT",
        "TRTEMFL", "ANL01FL", "SMQ01NAM", "SMQ01SC", "SMQ02NAM", "SMQ02SC",
        "CQ01NAM", "ACTARM", "TRTP", "TRTA", "SAFFL",
    ]
    rows: list[dict[str, Any]] = []
    for srow in adsl.rows:
        n_aes = rng.randint(1, 2)
        trtsdt = srow.get("TRTSDT")
        for seq in range(1, n_aes + 1):
            term, decod, bodsys, toxgr, ser, rel, smq1, smq1sc, cq1 = AE_CATALOG[
                rng.randrange(len(AE_CATALOG))
            ]
            smq2 = "Drug related hepatic disorders (SMQ)" if decod == "ALANINE AMINOTRANSFERASE INCREASED" else None
            smq2sc = "NARROW" if smq2 else None
            if trtsdt:
                astdt = (dt.date.fromisoformat(trtsdt) + dt.timedelta(days=rng.randint(1, 35))).isoformat()
                trtemfl = "Y"
            else:
                astdt = srow.get("RANDDT")
                trtemfl = "N"
            rows.append({
                "RECORD_ID": f"{srow['USUBJID']}|{seq}",
                "STUDYID": srow["STUDYID"],
                "USUBJID": srow["USUBJID"],
                "AESEQ": seq,
                "AETERM": term,
                "AEDECOD": decod,
                "AEBODSYS": bodsys,
                "AESOC": bodsys,
                "AETOXGR": toxgr,
                "AESER": ser,
                "AEREL": rel,
                "ASTDT": astdt,
                "TRTEMFL": trtemfl,
                "ANL01FL": trtemfl,
                "SMQ01NAM": smq1,
                "SMQ01SC": smq1sc,
                "SMQ02NAM": smq2,
                "SMQ02SC": smq2sc,
                "CQ01NAM": cq1,
                "ACTARM": srow["ACTARM"],
                "TRTP": srow["TRT01P"],
                "TRTA": srow["TRT01A"],
                "SAFFL": srow["SAFFL"],
            })

    labels = variable_labels_map("ADAE")
    labels["RECORD_ID"] = "Composite Record Key (USUBJID|AESEQ)"
    return DatasetTable(
        name="ADAE",
        columns=columns,
        rows=rows,
        labels={c: labels.get(c, "") for c in columns if c in labels},
        metadata={"generator": "synthetic_adae", "seed": seed},
    )


def generate_diff_scenario(
    *,
    n_subjects: int = 24,
    seed: int = 20260501,
) -> tuple[dict[str, DatasetTable], dict[str, DatasetTable]]:
    """Build baseline and candidate ADSL+ADAE bundles with controlled realistic diffs."""
    base_adsl = generate_synthetic_adsl(n_subjects=n_subjects, seed=seed)
    base_adae = generate_synthetic_adae(base_adsl, seed=seed)

    cand_adsl = base_adsl.copy()
    cand_adae = base_adae.copy()

    # 1) ADSL mutations:
    # - Age 45 boundary off-by-one (<45 vs >=45) on row 0
    if len(cand_adsl.rows) > 0:
        cand_adsl.rows[0]["AGEGR1"] = "<45"
    # - Rounding difference on BMIBL (+0.1) on row 4
    if len(cand_adsl.rows) > 4 and cand_adsl.rows[4]["BMIBL"] is not None:
        cand_adsl.rows[4]["BMIBL"] = round(float(cand_adsl.rows[4]["BMIBL"]) + 0.1, 1)
    # - Floating-point noise within 1e-9 tolerance (should be ignored as equal)
    if len(cand_adsl.rows) > 5 and cand_adsl.rows[5]["BMRKR1"] is not None:
        cand_adsl.rows[5]["BMRKR1"] = float(cand_adsl.rows[5]["BMRKR1"]) + 1e-12
    # - Dropped imputation flag DTHDTF on row 8 (subject 9)
    if len(cand_adsl.rows) > 8:
        cand_adsl.rows[8]["DTHDTF"] = None
    # - Remove the last subject and add a newly screened subject
    if len(cand_adsl.rows) > 10:
        removed = cand_adsl.rows.pop()
        added = dict(removed)
        added["USUBJID"] = "STUDY-001-103-0999"
        added["SUBJID"] = "0999"
        added["AGE"] = 51
        added["AGEGR1"] = ">=45"
        cand_adsl.rows.append(added)

    # 2) ADAE mutations:
    if len(cand_adae.rows) > 2:
        cand_adae.rows[1]["AETOXGR"] = "3"
        cand_adae.rows[2]["TRTEMFL"] = "N"
        cand_adae.rows[2]["ANL01FL"] = "N"
    if cand_adae.rows:
        extra_ae = dict(cand_adae.rows[0])
        extra_ae["AESEQ"] = 99
        extra_ae["RECORD_ID"] = f"{extra_ae['USUBJID']}|99"
        extra_ae["AETERM"] = "Fatigue"
        extra_ae["AEDECOD"] = "FATIGUE"
        cand_adae.rows.append(extra_ae)

    return (
        {"ADSL": base_adsl, "ADAE": base_adae},
        {"ADSL": cand_adsl, "ADAE": cand_adae},
    )


# ---------------------------------------------------------------------------
# ADaM BDS (ADLB) fixtures for composite-key + numeric-tolerance parity work
# ---------------------------------------------------------------------------

#: (PARAMCD, PARAM, PARCAT1, AVALU, ANRLO, ANRHI, mean, sd, clip_lo, clip_hi, digits)
#: PARAMCDs match the ADLB app defaults in contracts.json. CRP and IGA values are
#: clipped inside the normal range so their ANRIND is always NORMAL; only ALT
#: carries (deterministic) abnormal values and toxicity grades.
ADLB_PARAMS: tuple[tuple[Any, ...], ...] = (
    ("ALT", "Alanine Aminotransferase Measurement", "CHEMISTRY", "U/L", 7.0, 55.0, 28.0, 8.0, 8.0, 54.0, 1),
    ("CRP", "C-Reactive Protein Measurement", "CHEMISTRY", "mg/L", 0.0, 10.0, 3.0, 2.0, 0.2, 9.8, 2),
    ("IGA", "Immunoglobulin A Measurement", "IMMUNOLOGY", "g/L", 0.7, 4.0, 2.2, 0.5, 0.8, 3.9, 2),
)

#: (AVISIT, AVISITN, target study day); one record per subject x parameter x visit,
#: so (USUBJID, PARAMCD, AVISIT) is a unique key in the synthetic ADLB.
ADLB_VISITS: tuple[tuple[str, float, int | None], ...] = (
    ("SCREENING", -1.0, None),
    ("BASELINE", 0.0, 1),
    ("WEEK 1 DAY 8", 1.0, 8),
    ("WEEK 2 DAY 15", 2.0, 15),
    ("WEEK 3 DAY 22", 3.0, 22),
    ("WEEK 4 DAY 29", 4.0, 29),
    ("WEEK 5 DAY 36", 5.0, 36),
)

ADLB_COLUMNS: tuple[str, ...] = (
    "STUDYID", "USUBJID", "SUBJID", "SITEID", "AGE", "SEX", "RACE",
    "ARM", "ARMCD", "ACTARM", "ACTARMCD", "TRT01P", "TRT01A", "TRTSDT", "TRTEDT",
    "SAFFL", "ITTFL", "LBSEQ", "PARAMCD", "PARAM", "PARCAT1",
    "AVISIT", "AVISITN", "ADT", "ADY", "AVAL", "AVALU", "ANRLO", "ANRHI", "ANRIND",
    "ABLFL", "ONTRTFL", "ANL01FL", "BASE", "BNRIND", "CHG", "PCHG",
    "ATOXGR", "BTOXGR", "WGRLOVFL", "WGRLOFL", "WGRHIVFL", "WGRHIFL",
)

#: Round trip U/L -> ukat/L -> U/L with a 6-significant-digit factor: the candidate's
#: ALT values drift by a relative ~2e-6 (about 6e-5 U/L at 30 U/L).
ALT_UNIT_ROUND_TRIP = 0.0166667 * 60.0

#: Per-column tolerances that absorb the *expected* numeric noise injected by
#: :func:`generate_adlb_diff_scenario` (unit-conversion drift and 4-dp PCHG rounding)
#: while still flagging every genuine difference.
ADLB_QC_TOLERANCES: dict[str, ColumnTolerance] = {
    "AVAL": ColumnTolerance(rel_tol=1e-5),
    "BASE": ColumnTolerance(rel_tol=1e-5),
    "CHG": ColumnTolerance(rel_tol=1e-5),
    "PCHG": ColumnTolerance(abs_tol=1e-4),
}


def _alt_toxicity_grade(aval: float, uln: float) -> str:
    """NCI CTCAE v5 ALT increased grade (x ULN: >1, >3, >5, >20)."""
    ratio = aval / uln
    if ratio > 20:
        return "4"
    if ratio > 5:
        return "3"
    if ratio > 3:
        return "2"
    if ratio > 1:
        return "1"
    return "0"


def _range_indicator(aval: float, lo: float, hi: float) -> str:
    if aval < lo:
        return "LOW"
    if aval > hi:
        return "HIGH"
    return "NORMAL"


def generate_synthetic_adlb(
    adsl: DatasetTable,
    *,
    seed: int = 20260501,
) -> DatasetTable:
    """Generate a synthetic ADaM BDS ADLB aligned to an ADSL table (zero PII).

    Structure: one record per subject x PARAMCD (ALT, CRP, IGA) x AVISIT (SCREENING,
    BASELINE, WEEK 1 DAY 8 ... WEEK 5 DAY 36), so ``(USUBJID, PARAMCD, AVISIT)`` is
    unique. Subjects without TRTSDT (not treated) only have SCREENING records.
    Derivations follow the bundled ADLB spec: ADY (no day 0), ABLFL on BASELINE,
    BASE/BNRIND/BTOXGR from the baseline record, CHG/PCHG on post-baseline records,
    ANRIND vs. ANRLO/ANRHI, ONTRTFL (TRTSDT <= ADT <= TRTEDT + 30), ANL01FL and
    worst-grade flags for ALT. CHG and PCHG are left unrounded, as in production data.
    """
    rng = random.Random(seed + 29)
    rows: list[dict[str, Any]] = []

    for subj_idx, srow in enumerate(adsl.rows, start=1):
        trtsdt = srow.get("TRTSDT")
        trtedt = srow.get("TRTEDT")
        treated = bool(trtsdt)

        # Visit dates are shared by all parameters (one blood draw per visit).
        visit_dates: dict[str, str] = {}
        if treated:
            start = dt.date.fromisoformat(trtsdt)
            for avisit, _avisitn, target in ADLB_VISITS:
                if target is None:
                    day = start - dt.timedelta(days=14 + rng.randint(0, 3))
                elif target == 1:
                    day = start
                else:
                    day = start + dt.timedelta(days=target - 1 + rng.randint(-1, 1))
                visit_dates[avisit] = day.isoformat()
        else:
            rand_dt = dt.date.fromisoformat(srow["RANDDT"])
            visit_dates["SCREENING"] = (rand_dt - dt.timedelta(days=10)).isoformat()

        ontrt_end = (
            (dt.date.fromisoformat(trtedt) + dt.timedelta(days=30)).isoformat() if trtedt else None
        )
        seq = 0
        for paramcd, param, parcat1, unit, lo, hi, mean, sd, clip_lo, clip_hi, digits in ADLB_PARAMS:
            records: list[dict[str, Any]] = []
            for avisit, avisitn, _target in ADLB_VISITS:
                if avisit not in visit_dates:
                    continue
                aval = min(max(rng.gauss(mean, sd), clip_lo), clip_hi)
                # Deterministic ALT elevations so toxicity grades 1-3 are represented.
                if paramcd == "ALT" and treated:
                    if subj_idx % 6 == 2 and avisit == "WEEK 3 DAY 22":
                        aval = hi * 1.6
                    elif subj_idx % 6 == 2 and avisit == "WEEK 4 DAY 29":
                        aval = hi * 3.4
                    elif subj_idx % 6 == 5 and avisit == "WEEK 2 DAY 15":
                        aval = hi * 5.6
                aval = round_half_away(aval, digits)
                adt = visit_dates[avisit]
                seq += 1
                records.append({
                    "STUDYID": srow["STUDYID"],
                    "USUBJID": srow["USUBJID"],
                    "SUBJID": srow.get("SUBJID"),
                    "SITEID": srow.get("SITEID"),
                    "AGE": srow.get("AGE"),
                    "SEX": srow.get("SEX"),
                    "RACE": srow.get("RACE"),
                    "ARM": srow.get("ARM"),
                    "ARMCD": srow.get("ARMCD"),
                    "ACTARM": srow.get("ACTARM"),
                    "ACTARMCD": srow.get("ACTARMCD"),
                    "TRT01P": srow.get("TRT01P"),
                    "TRT01A": srow.get("TRT01A"),
                    "TRTSDT": trtsdt,
                    "TRTEDT": trtedt,
                    "SAFFL": srow.get("SAFFL"),
                    "ITTFL": srow.get("ITTFL"),
                    "LBSEQ": seq,
                    "PARAMCD": paramcd,
                    "PARAM": param,
                    "PARCAT1": parcat1,
                    "AVISIT": avisit,
                    "AVISITN": avisitn,
                    "ADT": adt,
                    "ADY": study_day(adt, trtsdt),
                    "AVAL": aval,
                    "AVALU": unit,
                    "ANRLO": lo,
                    "ANRHI": hi,
                    "ANRIND": _range_indicator(aval, lo, hi),
                    "ABLFL": "Y" if (treated and avisit == "BASELINE") else None,
                    "ONTRTFL": "Y" if (treated and ontrt_end and trtsdt <= adt <= ontrt_end) else None,
                    "ANL01FL": "Y" if (treated and avisitn >= 0) else None,
                    "BASE": None,
                    "BNRIND": None,
                    "CHG": None,
                    "PCHG": None,
                    "ATOXGR": _alt_toxicity_grade(aval, hi) if paramcd == "ALT" else None,
                    "BTOXGR": None,
                    "WGRLOVFL": None,
                    "WGRLOFL": None,
                    "WGRHIVFL": None,
                    "WGRHIFL": None,
                })

            base_rec = next((r for r in records if r["ABLFL"] == "Y"), None)
            if base_rec is not None:
                base_val = base_rec["AVAL"]
                for rec in records:
                    rec["BASE"] = base_val
                    rec["BNRIND"] = base_rec["ANRIND"]
                    rec["BTOXGR"] = base_rec["ATOXGR"]
                    if rec["AVISITN"] > 0:
                        rec["CHG"] = rec["AVAL"] - base_val
                        rec["PCHG"] = rec["CHG"] / base_val * 100.0 if base_val else None

            if paramcd == "ALT":
                post = [r for r in records if r["AVISITN"] > 0]
                for rec in post:
                    rec["WGRHIVFL"] = "Y"  # one record per visit -> worst of its visit
                if post:
                    worst = max(post, key=lambda r: (int(r["ATOXGR"]), r["AVAL"], -r["AVISITN"]))
                    worst["WGRHIFL"] = "Y"
            rows.extend(records)

    labels = variable_labels_map("ADLB")
    return DatasetTable(
        name="ADLB",
        columns=list(ADLB_COLUMNS),
        rows=rows,
        labels={c: labels.get(c, "") for c in ADLB_COLUMNS if c in labels},
        metadata={"generator": "synthetic_adlb", "seed": seed, "key": "USUBJID|PARAMCD|AVISIT"},
    )


def _find_adlb_row(
    table: DatasetTable, usubjid: str, paramcd: str, avisit: str
) -> dict[str, Any] | None:
    for row in table.rows:
        if row["USUBJID"] == usubjid and row["PARAMCD"] == paramcd and row["AVISIT"] == avisit:
            return row
    return None


def generate_adlb_diff_scenario(
    adsl: DatasetTable | None = None,
    *,
    n_subjects: int = 12,
    seed: int = 20260501,
) -> tuple[DatasetTable, DatasetTable]:
    """Build a (baseline, candidate) ADLB pair with controlled BDS QC differences.

    With T = treated subjects in ADSL order, the candidate differs from the baseline by:

    1. *Unit-conversion drift* (expected noise): every ALT AVAL and BASE is multiplied by
       :data:`ALT_UNIT_ROUND_TRIP` (relative ~2e-6) and CHG/PCHG are recomputed.
    2. *Genuine value error*: T[1] CRP at WEEK 2 DAY 15 has AVAL + 25.0, so AVAL, CHG,
       PCHG and ANRIND (NORMAL -> HIGH) differ.
    3. *PCHG precision* (expected noise): all PCHG rounded to 4 decimals (|delta| <= 5e-5).
    4. *Missing record*: T[2] IGA at WEEK 5 DAY 36 is dropped (removed key).
    5. *Visit windowing*: T[3] ALT WEEK 3 DAY 22 is re-labelled AVISIT ``UNSCHEDULED``
       (AVISITN 3.1), i.e. one removed key plus one added key under the composite key.

    Diffing on ``(USUBJID, PARAMCD, AVISIT)`` with :data:`ADLB_QC_TOLERANCES` absorbs
    (1) and (3) and leaves exactly the 4 cell diffs of (2), 2 removed and 1 added keys.
    """
    if adsl is None:
        adsl = generate_synthetic_adsl(n_subjects=n_subjects, seed=seed)
    baseline = generate_synthetic_adlb(adsl, seed=seed)
    candidate = baseline.copy()
    treated = [r["USUBJID"] for r in adsl.rows if r.get("TRTSDT")]

    # 1) ALT unit-conversion round-trip drift.
    for row in candidate.rows:
        if row["PARAMCD"] != "ALT":
            continue
        row["AVAL"] = row["AVAL"] * ALT_UNIT_ROUND_TRIP
        if row["BASE"] is not None:
            row["BASE"] = row["BASE"] * ALT_UNIT_ROUND_TRIP
        if row["CHG"] is not None:
            row["CHG"] = row["AVAL"] - row["BASE"]
            row["PCHG"] = row["CHG"] / row["BASE"] * 100.0 if row["BASE"] else None

    # 2) Genuine transcription error on one CRP result.
    if len(treated) > 1:
        row = _find_adlb_row(candidate, treated[1], "CRP", "WEEK 2 DAY 15")
        if row is not None:
            row["AVAL"] = round_half_away(row["AVAL"] + 25.0, 2)
            row["ANRIND"] = _range_indicator(row["AVAL"], row["ANRLO"], row["ANRHI"])
            row["CHG"] = row["AVAL"] - row["BASE"]
            row["PCHG"] = row["CHG"] / row["BASE"] * 100.0

    # 3) PCHG stored at 4 decimals in the candidate.
    for row in candidate.rows:
        if row["PCHG"] is not None:
            row["PCHG"] = round_half_away(row["PCHG"], 4)

    # 4) Dropped record.
    if len(treated) > 2:
        target = _find_adlb_row(candidate, treated[2], "IGA", "WEEK 5 DAY 36")
        if target is not None:
            candidate.rows.remove(target)

    # 5) Visit re-windowed to an unscheduled visit.
    if len(treated) > 3:
        row = _find_adlb_row(candidate, treated[3], "ALT", "WEEK 3 DAY 22")
        if row is not None:
            row["AVISIT"] = "UNSCHEDULED"
            row["AVISITN"] = 3.1

    candidate.metadata["scenario"] = "adlb_diff_scenario"
    return baseline, candidate


# ---------------------------------------------------------------------------
# Longitudinal data cuts (IA1 -> IA2 -> FINAL) for drift profiling
# ---------------------------------------------------------------------------

#: Data-cut dates of the synthetic study (randomization runs 2024-01-15 .. 2024-05-14).
CUT_DATES: dict[str, str] = {"IA1": "2024-03-15", "IA2": "2024-04-15", "FINAL": "2024-12-31"}

#: Drift injected by :func:`generate_synthetic_cuts` (on top of normal enrollment growth and
#: maturing follow-up). Every item is detected by ``fixtures/drift/cut_thresholds.yaml``.
CUT_SCENARIO = (
    "One subject on study at IA2 withdraws consent with data removal: absent from every FINAL dataset.",
    "15% of the subjects on treatment at IA2 withdraw before FINAL (EOSSTT DISCONTINUED): attrition.",
    "The FINAL transfer delivers every ALT result in ukat/L while AVALU still says U/L (values / 60).",
    "CRP samples collected after the IA2 cut-off are lost: their AVAL (and CHG/PCHG/ANRIND) are missing.",
    "The FINAL transfer uses a new RACE codelist: BLACK OR AFRICAN AMERICAN becomes AFRICAN AMERICAN.",
)

#: Alerts the shipped thresholds raise on the synthetic cuts: (id, dataset, column, group, from, to).
CUT_SCENARIO_ALERTS = {
    ("COHORT-LOST", "ADSL", None, (), "IA2", "FINAL"),
    ("COHORT-LOST", "ADLB", None, (), "IA2", "FINAL"),
    ("COHORT-ATTRITION", "ADSL", None, (), "IA2", "FINAL"),
    ("LAB-MEAN", "ADLB", "AVAL", (("PARAMCD", "ALT"),), "IA2", "FINAL"),
    ("LAB-PSI", "ADLB", "AVAL", (("PARAMCD", "ALT"),), "IA2", "FINAL"),
    ("LAB-MISSING", "ADLB", "AVAL", (), "IA2", "FINAL"),
    ("ADSL-CODELIST", "ADSL", "RACE", (), "IA2", "FINAL"),
}


def _cut_adsl_row(row: dict[str, Any], cutoff: str) -> dict[str, Any]:
    """Subject-level record as known at ``cutoff`` (end-of-study events after it are not yet known)."""
    out = dict(row)
    trtedt = row.get("TRTEDT")
    if trtedt and trtedt > cutoff:
        out.update({"TRTEDT": None, "TRTDURD": None, "EOTSTT": "ONGOING"})
    end = row.get("DTHDT") or trtedt
    if row.get("EOSSTT") in ("COMPLETED", "DISCONTINUED") and (end is None or end > cutoff):
        out.update({"EOSSTT": "ONGOING", "DCSREAS": None})
    if row.get("DTHDT") and row["DTHDT"] > cutoff:
        out.update({"DTHFL": "N", "DTHDT": None, "DTHDTF": None})
    return out


def generate_synthetic_cuts(
    *,
    n_subjects: int = 48,
    seed: int = 20260501,
    cut_dates: dict[str, str] | None = None,
) -> list[tuple[str, dict[str, DatasetTable]]]:
    """Three longitudinal data cuts ``[(label, {"ADSL": ..., "ADLB": ...}), ...]`` of one study.

    Each cut holds the subjects randomized by its cut-off date and the lab results collected by
    then, with subject status as known at the cut. The drift described in :data:`CUT_SCENARIO` is
    injected on top of the natural enrollment growth.
    """
    dates = dict(cut_dates or CUT_DATES)
    labels = list(dates)
    if len(labels) < 3:
        raise ValueError("generate_synthetic_cuts needs three cut dates")
    ia1, ia2, final = (dates[k] for k in labels[:3])
    adsl = generate_synthetic_adsl(n_subjects=n_subjects, seed=seed)
    adlb = generate_synthetic_adlb(adsl, seed=seed)

    # subjects still on treatment at IA2: one is lost before FINAL, 15% of the cut withdraw
    enrolled_ia2 = [r for r in adsl.rows if r["RANDDT"] <= ia2]
    on_treatment = [r for r in enrolled_ia2 if r.get("TRTEDT") and r["TRTEDT"] > ia2
                    and _cut_adsl_row(r, ia2)["EOSSTT"] == "ONGOING" and r["DTHFL"] != "Y"]
    lost = on_treatment[0]["USUBJID"] if on_treatment else None
    n_withdraw = max(1, math.ceil(0.15 * len(enrolled_ia2)))
    withdraw_end = (dt.date.fromisoformat(ia2) + dt.timedelta(days=20)).isoformat()
    for row in on_treatment[1:1 + n_withdraw]:
        row.update({"EOSSTT": "DISCONTINUED", "DCSREAS": "WITHDRAWAL BY SUBJECT",
                    "TRTEDT": min(row["TRTEDT"], withdraw_end)})

    # CRP samples collected after the IA2 cut-off are lost
    for rec in adlb.rows:
        if rec["PARAMCD"] == "CRP" and rec["ADT"] > ia2:
            rec.update({"AVAL": None, "ANRIND": None, "CHG": None, "PCHG": None})

    cuts: list[tuple[str, dict[str, DatasetTable]]] = []
    for label in labels[:3]:
        cutoff = dates[label]
        subjects = {r["USUBJID"] for r in adsl.rows if r["RANDDT"] <= cutoff}
        if label == labels[2] and lost:
            subjects.discard(lost)
        cut_adsl = DatasetTable(
            name="ADSL", columns=list(adsl.columns),
            rows=[_cut_adsl_row(r, cutoff) for r in adsl.rows if r["USUBJID"] in subjects],
            labels=dict(adsl.labels), metadata={"cut": label, "cutoff": cutoff, "seed": seed},
        )
        if label == labels[2]:  # FINAL transfer: new RACE codelist
            for rec in cut_adsl.rows:
                if rec["RACE"] == "BLACK OR AFRICAN AMERICAN":
                    rec["RACE"] = "AFRICAN AMERICAN"
        cut_adlb = DatasetTable(
            name="ADLB", columns=list(adlb.columns),
            rows=[dict(r) for r in adlb.rows if r["USUBJID"] in subjects and r["ADT"] <= cutoff],
            labels=dict(adlb.labels), metadata={"cut": label, "cutoff": cutoff, "seed": seed},
        )
        if label == labels[2]:  # FINAL transfer: ALT delivered in ukat/L, still labelled U/L
            for rec in cut_adlb.rows:
                if rec["PARAMCD"] == "ALT":
                    for col in ("AVAL", "BASE", "CHG"):
                        if rec[col] is not None:
                            rec[col] = round_half_away(rec[col] / 60.0, 4)
        cuts.append((label, {"ADSL": cut_adsl, "ADLB": cut_adlb}))
    return cuts


# ---------------------------------------------------------------------------
# Lumen story QC scenario: a copy of a story's data with known, injected changes
# ---------------------------------------------------------------------------

#: Tolerances of the Lumen QC study: AVAL / BASE of ADLB carry rounding noise of ~1e-7.
LUMEN_QC_TOLERANCES: dict[str, dict[str, ColumnTolerance]] = {
    "ADLB": {"AVAL": ColumnTolerance(rel_tol=1e-6), "BASE": ColumnTolerance(rel_tol=1e-6)},
}


def generate_lumen_qc_candidate(data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """A candidate copy of Lumen story ``data`` with injected, known differences.

    Returns ``(candidate_data, expected)``; ``expected`` maps dataset -> ``cells`` (set of
    ``(key tuple, column)``), ``removed`` (list of key tuples) and ``rules`` (rule ids that must
    fail on the candidate), plus ``noise`` describing the in-tolerance CRP noise:

    * ADSL: one subject's AGEGR1 is flipped although AGE says otherwise (rule LUMEN-ADSL-AGEGR1);
    * ADLB: one post-baseline ALT value is 0.5 U/L higher while CHG is unchanged (rule LUMEN-BDS-CHG);
    * ADLB: every CRP value carries relative noise of 1e-7 (equal within the study's rel 1e-6 tolerance);
    * ADAE: one subject's last adverse event is missing;
    * ADTTE: one subject's OS event status is flipped (CNSR differs);
    * ADVS: one subject's last PULSE record is missing.
    """
    import copy as _copy

    cand = _copy.deepcopy(data)
    ids = [str(s) for s in cand["subjects"]["id"]]
    expected: dict[str, Any] = {}

    def entry(ds: str) -> dict[str, Any]:
        return expected.setdefault(ds, {"cells": set(), "removed": [], "rules": set()})

    # ADSL: AGEGR1 contradicting AGE
    svars = cand["subjects"]["vars"]
    levels = svars["AGEGR1"]["levels"]
    young, old = levels.index("<45"), levels.index(">=45")
    i = next(i for i, (age, grp) in enumerate(zip(svars["AGE"]["values"], svars["AGEGR1"]["values"]))
             if age is not None and age < 45 and grp == young)
    svars["AGEGR1"]["values"][i] = old
    e = entry("ADSL")
    e["cells"].add(((ids[i],), "AGEGR1"))
    e["rules"].add("LUMEN-ADSL-AGEGR1")

    meas = {m["code"]: m for m in cand.get("meas") or []}
    # ADLB: one ALT value off by 0.5 (post-baseline, well inside the normal range)
    alt = meas["ALT"]
    j = next(j for j in range(len(alt["subj"]))
             if alt["visit"][j] > alt["base"] and alt["chg"][j] is not None
             and alt["lo"] + 1 < alt["aval"][j] < alt["hi"] - 1)
    alt["aval"][j] = round(alt["aval"][j] + 0.5, 6)
    e = entry("ADLB")
    e["cells"].add(((ids[alt["subj"][j]], "ALT", alt["visits"][alt["visit"][j]]), "AVAL"))
    e["rules"].add("LUMEN-BDS-CHG")
    # ADLB: in-tolerance noise on every CRP value (AVAL and the derived BASE)
    crp = meas["CRP"]

    def band(v: float) -> int:
        lo, hi = crp.get("lo"), crp.get("hi")
        return -1 if (lo is not None and v < lo) else (1 if (hi is not None and v > hi) else 0)

    noisy = []
    for v in crp["aval"]:
        if v is None:
            noisy.append(None)
            continue
        up = v * (1 + 1e-7)
        noisy.append(up if band(up) == band(v) else v * (1 - 1e-7))  # never move across a range limit
    crp["aval"] = noisy
    expected["noise"] = {"dataset": "ADLB", "param": "CRP", "columns": ["AVAL", "BASE"], "rel": 1e-7,
                         "records": len(crp["aval"])}

    # ADAE: drop the last event of the first subject with two or more events
    ae = cand["ae"]
    counts: dict[int, int] = {}
    for s in ae["subj"]:
        counts[s] = counts.get(s, 0) + 1
    subj = next(s for s in ae["subj"] if counts[s] >= 2)
    last = max(k for k, s in enumerate(ae["subj"]) if s == subj)
    for col, values in ae.items():
        if isinstance(values, list) and col not in ("terms", "socs", "term_soc"):
            del values[last]
    entry("ADAE")["removed"].append((ids[subj], counts[subj]))

    # ADTTE: flip one OS event
    os_block = next(t for t in cand["tte"] if t["code"] == "OS")
    k = 10 if len(ids) > 10 else 0
    os_block["event"][k] = 1 - int(os_block["event"][k])
    entry("ADTTE")["cells"].add(((ids[k], "OS"), "CNSR"))

    # ADVS: drop one subject's last PULSE record
    pulse = meas["PULSE"]
    last_visit = max(pulse["visit"])
    r = next(r for r in range(len(pulse["subj"])) if pulse["visit"][r] == last_visit)
    removed_key = (ids[pulse["subj"][r]], "PULSE", pulse["visits"][last_visit])
    for col in ("subj", "visit", "aval", "chg", "nr"):
        if pulse.get(col) is not None:
            del pulse[col][r]
    entry("ADVS")["removed"].append(removed_key)
    return cand, expected
