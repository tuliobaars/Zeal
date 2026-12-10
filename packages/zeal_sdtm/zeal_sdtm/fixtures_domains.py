# SPDX-License-Identifier: MIT
"""Deterministic synthetic raw EDC extracts for the 15 extended SDTM domains.

Each extract has its own random stream (``random.Random(f"{seed}:RAW_XX")``) so
adding or changing one domain never changes another. Extracts are consistent
with each other: visit dates come from the laboratory visit schedule, hospital
stays from serious AEs, medications from medical history and AEs, disposition
from DM death / treatment status and the exposure cycles, and so on. They
deliberately contain the variation real EDC exports have (case, unit systems,
``DDMONYYYY`` and partial dates, synonyms) for the SDTM mapping to normalize.

Zero PII: synthetic identifiers only.
"""
from __future__ import annotations

import datetime as dt
import math
import random
from dataclasses import dataclass
from typing import Any

from .sdtm import to_iso8601
from .sdtm_domains import DOMAINS, PHQ9_ITEMS


@dataclass
class Context:
    """Inputs shared by the extended-domain generators."""

    seed: int
    study_id: str
    subjects: list[dict[str, Any]]
    ae_rows: list[dict[str, Any]]
    lb_rows: list[dict[str, Any]]

    def rng(self, name: str) -> random.Random:
        return random.Random(f"{self.seed}:{name}")

    def ids(self, s: dict[str, Any]) -> dict[str, str]:
        return {"STUDY_ID": self.study_id, "SITE_ID": s["site"], "SUBJECT_ID": s["subjid"]}

    def rand_date(self, s: dict[str, Any]) -> dt.date | None:
        """Randomization date (shared by RAW_DS and RAW_RAND): the day before the first dose,
        or a week after consent for randomized subjects never dosed."""
        if s["scrnfail"]:
            return None
        if s["first_dose"]:
            return _d(s["first_dose"]) - dt.timedelta(days=1)
        return _d(s["consent"]) + dt.timedelta(days=7)

    def schedule(self) -> dict[str, list[tuple[int, str, dt.date]]]:
        """Visit schedule per subject, taken from the laboratory collection dates."""
        visits: dict[str, dict[int, tuple[str, dt.date]]] = {}
        for r in self.lb_rows:
            iso = to_iso8601(r["COLLECTION_DATE"]) or ""
            visits.setdefault(r["SUBJECT_ID"], {})[int(r["VISIT_NUM"])] = (r["VISIT_NAME"], dt.date.fromisoformat(iso[:10]))
        return {s: [(v, n, d) for v, (n, d) in sorted(m.items())] for s, m in visits.items()}


def _d(x: str | None) -> dt.date | None:
    return dt.date.fromisoformat(x) if x else None


def _last_dose(s: dict[str, Any]) -> dt.date | None:
    """End of the last 28-day exposure cycle (same rule as the RAW_EX generator)."""
    first, last = _d(s["first_dose"]), _d(s["last_visit"])
    if first is None or last is None:
        return None
    end = first
    for cyc in range(3):
        start = first + dt.timedelta(days=28 * cyc)
        if start > last:
            break
        end = min(start + dt.timedelta(days=27), last)
    return end


def _row(ctx: Context, s: dict[str, Any], name: str, **values: Any) -> dict[str, Any]:
    cols = DOMAINS[name].raw_required
    out = dict.fromkeys(cols, "")
    out.update(ctx.ids(s))
    for k, v in values.items():
        if k not in out:
            raise KeyError(f"{k} is not a RAW_{name} column")
        out[k] = "" if v is None else (v.isoformat() if isinstance(v, dt.date) else str(v))
    return out


def _vary(rng: random.Random, text: str) -> str:
    return rng.choice([text, text.upper(), text.lower()])


def _ddmon(d: dt.date) -> str:
    return d.strftime("%d%b%Y").upper()


# ---- events ----------------------------------------------------------------------------------

def raw_ds_rows(ctx: Context) -> list[dict[str, Any]]:
    rng = ctx.rng("RAW_DS")
    fatal_pt = {r["SUBJECT_ID"]: r["PREFERRED_TERM"] for r in ctx.ae_rows if r["FATAL_FLAG"] == "Yes"}
    rows: list[dict[str, Any]] = []
    for s in ctx.subjects:
        consent = _d(s["consent"])
        rows.append(_row(ctx, s, "DS", EVENT_TERM=_vary(rng, "Informed consent obtained"), EVENT_TYPE="Milestone", EVENT_DATE=consent))
        if s["scrnfail"]:
            rows.append(_row(ctx, s, "DS", EVENT_TERM="Screen failure: inclusion criteria not met", EVENT_TYPE="Disposition",
                             PHASE="Study", EVENT_DATE=consent + dt.timedelta(days=rng.randint(5, 10))))
            continue
        first = _d(s["first_dose"])
        rand = ctx.rand_date(s)
        rows.append(_row(ctx, s, "DS", EVENT_TERM=_vary(rng, "Randomized"), EVENT_TYPE="Milestone", EVENT_DATE=rand))
        last = _d(s["last_visit"])
        if first is None:  # randomized, never treated
            rows.append(_row(ctx, s, "DS", EVENT_TERM="Withdrawal by subject", EVENT_TYPE="Disposition", PHASE="Study",
                             EVENT_DATE=rand + dt.timedelta(days=rng.randint(1, 5))))
            continue
        if s["died"]:
            death = _d(s["death_date"])
            rows.append(_row(ctx, s, "DS", EVENT_TERM="Death", EVENT_TYPE="Disposition", PHASE="Treatment", EVENT_DATE=death))
            cause = fatal_pt.get(s["subjid"], "unknown").lower()
            rows.append(_row(ctx, s, "DS", EVENT_TERM=f"Death due to {cause}", EVENT_TYPE="Disposition", PHASE="Study", EVENT_DATE=death))
            continue
        reason = rng.choices(
            [None, "Adverse event", "Withdrawal by subject", "Lack of efficacy", "Physician decision"],
            weights=[70, 9, 9, 6, 6],
        )[0]
        term = reason or "Completed"
        rows.append(_row(ctx, s, "DS", EVENT_TERM=_vary(rng, term), EVENT_TYPE=rng.choice(["Disposition", "DISPOSITION EVENT"]),
                         PHASE="Treatment", EVENT_DATE=_last_dose(s)))
        if s["idx"] % 7 != 3:  # a few subjects are still in follow-up: no end-of-study record
            rows.append(_row(ctx, s, "DS", EVENT_TERM=_vary(rng, term), EVENT_TYPE="Disposition", PHASE="Study", EVENT_DATE=last))
    return rows


_MH_CATALOG = [
    ("High blood pressure", "HYPERTENSION", "VASCULAR DISORDERS"),
    ("Type 2 diabetes", "TYPE 2 DIABETES MELLITUS", "METABOLISM AND NUTRITION DISORDERS"),
    ("Asthma", "ASTHMA", "RESPIRATORY, THORACIC AND MEDIASTINAL DISORDERS"),
    ("Hay fever", "SEASONAL ALLERGY", "IMMUNE SYSTEM DISORDERS"),
    ("Migraines", "MIGRAINE", "NERVOUS SYSTEM DISORDERS"),
    ("Acid reflux", "GASTROOESOPHAGEAL REFLUX DISEASE", "GASTROINTESTINAL DISORDERS"),
    ("Appendicitis", "APPENDICITIS", "INFECTIONS AND INFESTATIONS"),
]
_PRIMARY = ("Rheumatoid arthritis", "RHEUMATOID ARTHRITIS", "MUSCULOSKELETAL AND CONNECTIVE TISSUE DISORDERS")


def _fmt_history_date(rng: random.Random, d: dt.date) -> str:
    """Collected history dates are often partial and in mixed formats."""
    style = rng.choice(["iso", "month", "year", "dmy", "unday"])
    if style == "iso":
        return d.isoformat()
    if style == "month":
        return d.isoformat()[:7]
    if style == "year":
        return f"UN-UNK-{d.year}"
    if style == "dmy":
        return _ddmon(d)
    return f"UN{d.strftime('%b').upper()}{d.year}"


def raw_mh_rows(ctx: Context) -> list[dict[str, Any]]:
    rng = ctx.rng("RAW_MH")
    rows: list[dict[str, Any]] = []
    for s in ctx.subjects:
        consent = _d(s["consent"])
        dx = consent - dt.timedelta(days=rng.randint(200, 3000))
        rows.append(_row(ctx, s, "MH", CONDITION=_PRIMARY[0], PREFERRED_TERM=_PRIMARY[1], BODY_SYSTEM=_PRIMARY[2],
                         CATEGORY="Primary diagnosis", START_DATE=dx.isoformat()[:7], ONGOING="Yes"))
        for verbatim, pt, soc in rng.sample(_MH_CATALOG, k=rng.choice([0, 1, 1, 2, 3])):
            start = consent - dt.timedelta(days=rng.randint(400, 6000))
            ongoing = pt != "APPENDICITIS" and rng.random() < 0.7
            end = None if ongoing else start + dt.timedelta(days=rng.randint(10, 300))
            rows.append(_row(ctx, s, "MH", CONDITION=verbatim, PREFERRED_TERM=pt, BODY_SYSTEM=soc, CATEGORY="General",
                             START_DATE=_fmt_history_date(rng, start), END_DATE=end and _fmt_history_date(rng, end),
                             ONGOING=rng.choice(["Yes", "Y"]) if ongoing else rng.choice(["No", "N"])))
    return rows


def raw_dv_rows(ctx: Context) -> list[dict[str, Any]]:
    rng = ctx.rng("RAW_DV")
    sched = ctx.schedule()
    rows: list[dict[str, Any]] = []
    for s in ctx.subjects:
        visits = sched.get(s["subjid"], [])
        if s["idx"] == 2:
            rows.append(_row(ctx, s, "DV", DEVIATION="Enrolled although exclusion criterion EX02 applied",
                             DEV_CATEGORY="Inclusion/Exclusion", SEVERITY="Major", START_DATE=visits[0][2]))
        if s["idx"] == 1 or (len(visits) > 2 and rng.random() < 0.25):
            v = visits[min(2, len(visits) - 1)]
            rows.append(_row(ctx, s, "DV", DEVIATION=f"{v[1]} visit outside the protocol window",
                             DEV_CATEGORY=rng.choice(["Visit window", "Visit schedule"]), SEVERITY="Minor", START_DATE=v[2]))
        if s["first_dose"] and rng.random() < 0.12:
            d = _d(s["first_dose"]) + dt.timedelta(days=rng.randint(5, 40))
            rows.append(_row(ctx, s, "DV", DEVIATION="Missed two consecutive doses of study drug", DEV_CATEGORY="Dosing",
                             SEVERITY=rng.choice(["Minor", "Major"]), START_DATE=d))
    return rows


_CE_TERMS = [("Low blood sugar episode", "HYPOGLYCAEMIA"), ("Fainting", "SYNCOPE")]


def raw_ce_rows(ctx: Context) -> list[dict[str, Any]]:
    rng = ctx.rng("RAW_CE")
    rows: list[dict[str, Any]] = []
    for s in ctx.subjects:
        if not s["first_dose"]:
            continue
        first, last = _d(s["first_dose"]), _d(s["last_visit"])
        for verbatim, pt in _CE_TERMS:
            if rng.random() < 0.12:
                start = first + dt.timedelta(days=rng.randint(3, max(3, (last - first).days - 3)))
                rows.append(_row(ctx, s, "CE", EVENT_TERM=verbatim, PREFERRED_TERM=pt, CATEGORY="Events of special interest",
                                 PRESPECIFIED="Y", OCCURRED="Yes", SEVERITY=rng.choice(["Mild", "Moderate"]),
                                 START_DATE=start, END_DATE=start + dt.timedelta(days=rng.randint(0, 2))))
            else:
                rows.append(_row(ctx, s, "CE", EVENT_TERM=verbatim, PREFERRED_TERM=pt, CATEGORY="Events of special interest",
                                 PRESPECIFIED="Y", OCCURRED=rng.choice(["No", "N"])))
        if rng.random() < 0.1:
            d = first + dt.timedelta(days=rng.randint(5, 40))
            rows.append(_row(ctx, s, "CE", EVENT_TERM="Fall at home", PREFERRED_TERM="FALL", CATEGORY="Events of special interest",
                             SEVERITY="Mild", START_DATE=d, END_DATE=d))
    return rows


def raw_ho_rows(ctx: Context) -> list[dict[str, Any]]:
    rng = ctx.rng("RAW_HO")
    by_subj = {s["subjid"]: s for s in ctx.subjects}
    rows: list[dict[str, Any]] = []
    for ae in ctx.ae_rows:
        if ae["SERIOUS_FLAG"] != "Yes":
            continue
        s = by_subj[ae["SUBJECT_ID"]]
        start = _d(ae["START_DATE"])
        if ae["FATAL_FLAG"] == "Yes":
            rows.append(_row(ctx, s, "HO", ENCOUNTER=rng.choice(["ICU stay", "Intensive care"]), ADMIT_DATE=start))
        else:
            rows.append(_row(ctx, s, "HO", ENCOUNTER=rng.choice(["Hospitalization", "Hospital admission", "Inpatient stay"]),
                             ADMIT_DATE=start, DISCHARGE_DATE=start + dt.timedelta(days=rng.randint(1, 8))))
    for s in ctx.subjects:
        if s["first_dose"] and (rng.random() < 0.1 or (s["idx"] == 1 and not rows)):
            d = _d(s["first_dose"]) + dt.timedelta(days=rng.randint(2, 30))
            rows.append(_row(ctx, s, "HO", ENCOUNTER=rng.choice(["ER visit", "Emergency room visit"]), ADMIT_DATE=d, DISCHARGE_DATE=d))
    return rows


# ---- interventions ---------------------------------------------------------------------------

#: key -> (verbatim, standard name, class, indication, dose, unit, frequency, route)
_MEDS = {
    "HYPERTENSION": ("Zestril", "LISINOPRIL", "ACE INHIBITORS, PLAIN", "High blood pressure", "10", "mg", "Once daily", "PO"),
    "TYPE 2 DIABETES MELLITUS": ("Glucophage", "METFORMIN", "BLOOD GLUCOSE LOWERING DRUGS", "Type 2 diabetes", "500", "MG", "BID", "Oral"),
    "ASTHMA": ("Ventolin inhaler", "SALBUTAMOL", "ADRENERGICS, INHALANTS", "Asthma", "100", "mcg", "As needed", "Inhaled"),
    "SEASONAL ALLERGY": ("Zyrtec", "CETIRIZINE", "ANTIHISTAMINES FOR SYSTEMIC USE", "Hay fever", "10", "mg", "QD", "PO"),
    "MIGRAINE": ("Imitrex", "SUMATRIPTAN", "ANTIMIGRAINE PREPARATIONS", "Migraine", "50", "mg", "PRN", "PO"),
    "GASTROOESOPHAGEAL REFLUX DISEASE": ("Prilosec", "OMEPRAZOLE", "DRUGS FOR ACID RELATED DISORDERS", "Reflux", "20", "mg", "Daily", "PO"),
    "RHEUMATOID ARTHRITIS": ("Methotrexate", "METHOTREXATE", "IMMUNOSUPPRESSANTS", "Rheumatoid arthritis", "15", "mg", "Weekly", "PO"),
    "HEADACHE": ("Tylenol", "PARACETAMOL", "ANILIDES", "Headache", "500", "mg", "PRN", "PO"),
    "PYREXIA": ("Tylenol", "PARACETAMOL", "ANILIDES", "Fever", "1000", "mg", "TID", "PO"),
    "NAUSEA": ("Zofran", "ONDANSETRON", "ANTIEMETICS AND ANTINAUSEANTS", "Nausea", "4", "mg", "Single dose", "IV"),
    "PNEUMONIA": ("Amoxil", "AMOXICILLIN", "PENICILLINS WITH EXTENDED SPECTRUM", "Pneumonia", "500", "mg", "Three times daily", "PO"),
    "RASH": ("Hydrocortisone cream", "HYDROCORTISONE", "CORTICOSTEROIDS, DERMATOLOGICAL", "Skin rash", "1", "g", "BID", "Topical"),
    "PRURITUS": ("Zyrtec", "CETIRIZINE", "ANTIHISTAMINES FOR SYSTEMIC USE", "Itching", "10", "mg", "QD", "PO"),
}


def raw_cm_rows(ctx: Context, mh_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rng = ctx.rng("RAW_CM")
    by_subj = {s["subjid"]: s for s in ctx.subjects}
    rows: list[dict[str, Any]] = []

    def med(s: dict[str, Any], key: str, start: str, end: str | None, ongoing: bool) -> None:
        verb, std, cls, indc, dose, unit, freq, route = _MEDS[key]
        rows.append(_row(ctx, s, "CM", MEDICATION=verb, STANDARD_NAME=std, DRUG_CLASS=cls, INDICATION=indc, DOSE=dose,
                         DOSE_UNIT=unit, FREQUENCY=freq, ROUTE=route, START_DATE=start, END_DATE=end,
                         ONGOING="Yes" if ongoing else "No"))

    for r in mh_rows:  # ongoing conditions are treated with a prior medication still taken
        if r["PREFERRED_TERM"] in _MEDS and r["ONGOING"] in ("Yes", "Y"):
            start = to_iso8601(r["START_DATE"]) or ""
            med(by_subj[r["SUBJECT_ID"]], r["PREFERRED_TERM"], start[:7], None, True)
    for ae in ctx.ae_rows:  # some AEs are treated
        if ae["PREFERRED_TERM"] in _MEDS and rng.random() < 0.6:
            end = None if not ae["END_DATE"] else ae["END_DATE"]
            med(by_subj[ae["SUBJECT_ID"]], ae["PREFERRED_TERM"], ae["START_DATE"], end, False)
    for s in ctx.subjects:
        if rng.random() < 0.2 or (s["idx"] == 1 and not rows):
            start = _d(s["consent"]) - dt.timedelta(days=rng.randint(30, 700))
            rows.append(_row(ctx, s, "CM", MEDICATION="Vitamin D3", STANDARD_NAME="COLECALCIFEROL", DRUG_CLASS="VITAMIN D AND ANALOGUES",
                             INDICATION="Supplement", DOSE="1000", DOSE_UNIT="IU", FREQUENCY="QD", ROUTE="PO",
                             START_DATE=start, ONGOING="Yes"))
    return rows


def raw_su_rows(ctx: Context) -> list[dict[str, Any]]:
    rng = ctx.rng("RAW_SU")
    rows: list[dict[str, Any]] = []
    for s in ctx.subjects:
        consent = _d(s["consent"])
        for substance, unit, freq, amounts in (
            ("Cigarettes", "PACK", "PER DAY", ["0.5", "1", "2"]),
            ("Alcohol", "DRINK", "PER WEEK", ["2", "5", "10"]),
            ("Coffee", "CUP", "PER DAY", ["1", "2", "3"]),
        ):
            status = rng.choice(["Never", "Current", "Former"] if substance != "Coffee" else ["Never", "Current"])
            values: dict[str, Any] = {"SUBSTANCE": substance, "USE_STATUS": status, "COLLECTION_DATE": consent}
            if status != "Never":
                values.update(AMOUNT=rng.choice(amounts), AMOUNT_UNIT=_vary(rng, unit.lower()) + "s", FREQUENCY=freq,
                              START_DATE=str(consent.year - rng.randint(3, 30)))
            if status == "Former":
                values["END_DATE"] = str(consent.year - rng.randint(1, 2))
            rows.append(_row(ctx, s, "SU", **values))
    return rows


def raw_pr_rows(ctx: Context) -> list[dict[str, Any]]:
    rng = ctx.rng("RAW_PR")
    by_subj = {s["subjid"]: s for s in ctx.subjects}
    rows: list[dict[str, Any]] = []
    for s in ctx.subjects:
        if s["idx"] == 1 or rng.random() < 0.25:
            rows.append(_row(ctx, s, "PR", PROCEDURE="Chest X-ray", STANDARD_NAME="CHEST X-RAY", INDICATION="Screening",
                             LOCATION="Chest", PROC_DATE=_d(s["consent"]) + dt.timedelta(days=1)))
    for ae in ctx.ae_rows:
        if ae["PREFERRED_TERM"] in ("PNEUMONIA", "COUGH") and rng.random() < 0.7:
            rows.append(_row(ctx, by_subj[ae["SUBJECT_ID"]], "PR", PROCEDURE=rng.choice(["Chest X-ray", "Chest x ray"]),
                             STANDARD_NAME="CHEST X-RAY", INDICATION=ae["VERBATIM_TERM"], LOCATION="chest", PROC_DATE=ae["START_DATE"]))
        if ae["PREFERRED_TERM"] == "ARTHRALGIA" and rng.random() < 0.4:
            rows.append(_row(ctx, by_subj[ae["SUBJECT_ID"]], "PR", PROCEDURE="Knee joint aspiration", STANDARD_NAME="ARTHROCENTESIS",
                             INDICATION=ae["VERBATIM_TERM"], LOCATION="Knee", PROC_DATE=ae["START_DATE"]))
    return rows


# ---- findings --------------------------------------------------------------------------------

_VS_NAMES = {"HEIGHT": "Height", "WEIGHT": "Weight", "SYSBP": "Systolic Blood Pressure",
             "DIABP": "Diastolic Blood Pressure", "PULSE": "Pulse Rate", "TEMP": "Temperature"}


def raw_vs_rows(ctx: Context) -> list[dict[str, Any]]:
    rng = ctx.rng("RAW_VS")
    sched = ctx.schedule()
    rows: list[dict[str, Any]] = []
    for s in ctx.subjects:
        imperial = s["site"] == "SITE-03"  # this site records in inches, pounds and Fahrenheit
        height = rng.gauss(170, 9)
        weight = rng.gauss(76, 13)
        for vnum, vname, day in sched.get(s["subjid"], []):
            weight += rng.gauss(0, 1.2)
            values = {
                "SYSBP": (f"{rng.gauss(124, 12):.0f}", "mmHg"),
                "DIABP": (f"{rng.gauss(79, 8):.0f}", "mmHg"),
                "PULSE": (f"{rng.gauss(72, 9):.0f}", rng.choice(["beats/min", "bpm"])),
                "TEMP": (f"{rng.gauss(98.3, 0.6):.1f}", "F") if imperial else (f"{rng.gauss(36.8, 0.3):.1f}", "C"),
                "WEIGHT": (f"{weight / 0.45359237:.1f}", "lb") if imperial else (f"{weight:.1f}", "kg"),
            }
            if vnum == 1:
                values["HEIGHT"] = (f"{height / 2.54:.1f}", "in") if imperial else (f"{height:.1f}", "cm")
            for testcd in ("HEIGHT", "WEIGHT", "SYSBP", "DIABP", "PULSE", "TEMP"):
                if testcd not in values:
                    continue
                result, unit = values[testcd]
                not_done = s["idx"] == 3 and vnum == 2 and testcd == "SYSBP"  # baseline falls back to screening
                rows.append(_row(ctx, s, "VS", VISIT_NUM=vnum, VISIT_NAME=vname, MEASURE_DATE=day,
                                 TEST_CODE=testcd if rng.random() > 0.1 else testcd.lower(), TEST_NAME=_VS_NAMES[testcd],
                                 RESULT="" if not_done else result, UNIT="" if not_done else unit,
                                 POSITION=rng.choice(["Sitting", "SITTING"]) if testcd in ("SYSBP", "DIABP", "PULSE") else "",
                                 NOT_DONE="Y" if not_done else "", REASON_NOT_DONE="EQUIPMENT FAILURE" if not_done else ""))
    return rows


_EG_NAMES = {"EGHRMN": "ECG Mean Heart Rate", "PRAG": "PR Interval, Aggregate", "QRSAG": "QRS Duration, Aggregate",
             "QTAG": "QT Interval, Aggregate", "QTCFAG": "QTcF Interval, Aggregate", "INTP": "Interpretation"}


def raw_eg_rows(ctx: Context) -> list[dict[str, Any]]:
    rng = ctx.rng("RAW_EG")
    sched = ctx.schedule()
    rows: list[dict[str, Any]] = []
    for s in ctx.subjects:
        in_seconds = s["site"] == "SITE-02"  # this site's machine reports intervals in seconds
        for vnum, vname, day in sched.get(s["subjid"], [])[:3]:
            hr = max(48.0, rng.gauss(70, 9))
            qt = rng.gauss(390, 22)
            qtcf = qt / math.pow(60.0 / hr, 1.0 / 3.0)
            ms = {"PRAG": rng.gauss(160, 18), "QRSAG": rng.gauss(92, 9), "QTAG": qt, "QTCFAG": qtcf}
            when = f"{day.isoformat()}T{rng.randint(7, 8):02d}:{rng.randint(0, 59):02d}"
            for testcd in ("EGHRMN", "PRAG", "QRSAG", "QTAG", "QTCFAG", "INTP"):
                if testcd == "EGHRMN":
                    result, unit = f"{hr:.0f}", "beats/min"
                elif testcd == "INTP":
                    result, unit = ("Abnormal" if qtcf > 450 else rng.choice(["Normal", "NORMAL"])), ""
                elif in_seconds:
                    result, unit = f"{ms[testcd] / 1000:.3f}", "sec"
                else:
                    result, unit = f"{ms[testcd]:.0f}", rng.choice(["msec", "ms"])
                not_done = s["idx"] == 4 and vnum == 3 and testcd == "QTCFAG"
                rows.append(_row(ctx, s, "EG", VISIT_NUM=vnum, VISIT_NAME=vname, ECG_DATE=when, TEST_CODE=testcd,
                                 TEST_NAME=_EG_NAMES[testcd], RESULT="" if not_done else result, UNIT="" if not_done else unit,
                                 NOT_DONE="Y" if not_done else "", REASON_NOT_DONE="LEAD DISCONNECTED" if not_done else ""))
    return rows


_PE_SYSTEMS = [("Skin", "Mild eczema on both forearms"), ("Cardiovascular", "Grade 1 systolic murmur"),
               ("Respiratory", "Scattered expiratory wheeze"), ("Abdomen", "Mild epigastric tenderness"),
               ("Neurological", "Reduced ankle reflexes")]


def raw_pe_rows(ctx: Context) -> list[dict[str, Any]]:
    rng = ctx.rng("RAW_PE")
    sched = ctx.schedule()
    rows: list[dict[str, Any]] = []
    for s in ctx.subjects:
        visits = sched.get(s["subjid"], [])
        exams = [visits[0]] + ([visits[-1]] if len(visits) > 1 else [])
        for vnum, vname, day in exams:
            for system, finding in _PE_SYSTEMS:
                abnormal = rng.random() < 0.08
                rows.append(_row(ctx, s, "PE", VISIT_NUM=vnum, VISIT_NAME=vname, EXAM_DATE=day, BODY_SYSTEM=system,
                                 RESULT="Abnormal" if abnormal else rng.choice(["Normal", "NORMAL"]),
                                 FINDING=finding if abnormal else "",
                                 CLIN_SIG=rng.choice(["No", "No", "Yes"]) if abnormal else ""))
    return rows


_PHQ9_RESPONSES = ["Not at all", "Several days", "More than half the days", "Nearly every day"]


def raw_qs_rows(ctx: Context) -> list[dict[str, Any]]:
    rng = ctx.rng("RAW_QS")
    sched = ctx.schedule()
    rows: list[dict[str, Any]] = []
    for s in ctx.subjects:
        visits = [v for v in sched.get(s["subjid"], []) if v[0] in (2, 4)]  # Day 1 and Week 8
        for vnum, vname, day in visits:
            severity = rng.random()
            for item, text in PHQ9_ITEMS.items():
                score = min(3, max(0, round(rng.gauss(severity * 2, 0.8))))
                not_done = s["idx"] == 2 and vnum == 4 and item == "PHQ909"  # no total for that visit
                rows.append(_row(ctx, s, "QS", VISIT_NUM=vnum, VISIT_NAME=vname, QS_DATE=day, QUESTIONNAIRE="PHQ-9",
                                 ITEM_CODE=item, ITEM_TEXT=text,
                                 RESPONSE="" if not_done else rng.choice([_PHQ9_RESPONSES[score], _PHQ9_RESPONSES[score].upper()]),
                                 NOT_DONE="Y" if not_done else "", REASON_NOT_DONE="SUBJECT REFUSED" if not_done else ""))
    return rows


def raw_sc_rows(ctx: Context) -> list[dict[str, Any]]:
    rng = ctx.rng("RAW_SC")
    rows: list[dict[str, Any]] = []
    for s in ctx.subjects:
        consent = _d(s["consent"])
        rows.append(_row(ctx, s, "SC", CHARACTERISTIC=rng.choice(["Education level", "Highest education level"]),
                         RESULT=rng.choice(["Secondary school", "Bachelor's degree", "Master's degree", "Doctorate"]),
                         COLLECTION_DATE=consent))
        rows.append(_row(ctx, s, "SC", CHARACTERISTIC="Marital status",
                         RESULT=rng.choice(["Married", "Single", "Divorced", "Widowed"]), COLLECTION_DATE=consent))
        if s["sex"] == "F":
            rows.append(_row(ctx, s, "SC", CHARACTERISTIC="Childbearing potential",
                             RESULT=("No" if s["age"] >= 55 else rng.choice(["Yes", "No"])), COLLECTION_DATE=consent))
    return rows


_CRITERIA = [
    ("IN01", "Inclusion", "Age 18 to 80 years at screening"),
    ("IN02", "Inclusion", "Rheumatoid arthritis diagnosed at least 6 months ago"),
    ("EX01", "Exclusion", "Pregnant or breastfeeding"),
    ("EX02", "Exclusion", "Biologic therapy within 12 weeks before screening"),
]


def raw_ie_rows(ctx: Context) -> list[dict[str, Any]]:
    rng = ctx.rng("RAW_IE")
    rows: list[dict[str, Any]] = []
    for s in ctx.subjects:
        for code, kind, text in _CRITERIA:
            met = (kind == "Inclusion")
            if s["scrnfail"] and code == "IN02":
                met = False
            if s["idx"] == 2 and code == "EX02":  # enrolled under a protocol deviation (see RAW_DV)
                met = True
            answer = "Yes" if met else "No"  # inclusion: criterion met; exclusion: criterion applies
            rows.append(_row(ctx, s, "IE", CRITERION_ID=code.lower() if rng.random() < 0.1 else code, CRITERION_TEXT=text,
                             CRITERION_TYPE=rng.choice([kind, kind.upper()]), ANSWER=rng.choice([answer, answer[0]]),
                             ASSESSMENT_DATE=_d(s["consent"])))
    return rows


def raw_sv_rows(ctx: Context) -> list[dict[str, Any]]:
    rng = ctx.rng("RAW_SV")
    sched = ctx.schedule()
    rows: list[dict[str, Any]] = []
    for s in ctx.subjects:
        visits = sched.get(s["subjid"], [])
        for vnum, vname, day in visits:
            rows.append(_row(ctx, s, "SV", VISIT_NUM=vnum, VISIT_NAME=vname, VISIT_DATE=day, UNSCHEDULED="N"))
        if len(visits) >= 4 and (s["idx"] == 1 or rng.random() < 0.2):
            day = visits[2][2] + dt.timedelta(days=rng.randint(5, 12))
            rows.append(_row(ctx, s, "SV", VISIT_NUM="3.1", VISIT_NAME="Unscheduled 3.1", VISIT_DATE=day, UNSCHEDULED="Y",
                             VISIT_REASON=rng.choice(["Repeat laboratory assessment", "Adverse event follow-up"])))
    return rows


# ---- SUPPDM sources: randomization (IRT) and biomarker transfer (eDT) -------------------------

def raw_rand_rows(ctx: Context) -> list[dict[str, Any]]:
    """IRT randomization: one record per randomized subject with its stratification factors."""
    from .sdtm import RAW_RAND_REQUIRED

    rng = ctx.rng("RAW_RAND")
    rows: list[dict[str, Any]] = []
    for s in ctx.subjects:
        rand = ctx.rand_date(s)
        if rand is None:
            continue
        row = dict.fromkeys(RAW_RAND_REQUIRED, "")
        row.update(ctx.ids(s))
        row.update(
            RAND_NUMBER=f"R{1000 + s['idx']:04d}",
            RAND_DATE=rand.isoformat(),
            STRATUM_1=rng.choice(["A", "B", "C", "a", " b"]),
            STRATUM_2=rng.choice(["S1", "S2", "s2"]),
        )
        rows.append(row)
    return rows


def raw_biomarker_rows(ctx: Context) -> list[dict[str, Any]]:
    """Central-lab biomarker transfer: BMK1 (continuous) and BMK2 (Low / Medium / High) at screening."""
    from .sdtm import RAW_BIOMARKER_REQUIRED

    rng = ctx.rng("RAW_BIOMARKER")
    rows: list[dict[str, Any]] = []
    for s in ctx.subjects:
        if s["scrnfail"]:
            continue
        sample = (_d(s["consent"]) + dt.timedelta(days=1)).isoformat()
        for marker in ("BMK1", "BMK2"):
            if marker == "BMK2" and s["idx"] == 10:  # no BMK2 result: ADSL BMRKR2 stays missing
                continue
            value = f"{rng.lognormvariate(1.6, 0.35):.3f}" if marker == "BMK1" else rng.choice(["Low", "Medium", "High", "MEDIUM"])
            row = dict.fromkeys(RAW_BIOMARKER_REQUIRED, "")
            row.update(ctx.ids(s))
            row.update(SAMPLE_DATE=sample, MARKER=marker, RESULT=value)
            rows.append(row)
    return rows


def generate_extended(ctx: Context) -> dict[str, list[dict[str, Any]]]:
    """Raw rows for every extended domain, keyed by ``RAW_XX``."""
    mh = raw_mh_rows(ctx)
    return {
        "RAW_DS": raw_ds_rows(ctx),
        "RAW_MH": mh,
        "RAW_DV": raw_dv_rows(ctx),
        "RAW_CE": raw_ce_rows(ctx),
        "RAW_HO": raw_ho_rows(ctx),
        "RAW_CM": raw_cm_rows(ctx, mh),
        "RAW_SU": raw_su_rows(ctx),
        "RAW_PR": raw_pr_rows(ctx),
        "RAW_VS": raw_vs_rows(ctx),
        "RAW_EG": raw_eg_rows(ctx),
        "RAW_PE": raw_pe_rows(ctx),
        "RAW_QS": raw_qs_rows(ctx),
        "RAW_SC": raw_sc_rows(ctx),
        "RAW_IE": raw_ie_rows(ctx),
        "RAW_SV": raw_sv_rows(ctx),
    }
