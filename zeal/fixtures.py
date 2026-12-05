# SPDX-License-Identifier: MIT
"""Synthetic SDTM: a small, fictitious study to build and test ADaM from.

``make_sdtm(seed)`` returns DM, SUPPDM, EX, DS, AE, VS and LB as pandas data
frames; ``write_sdtm()`` writes them as CSV to ``fixtures/sdtm/`` with a
manifest of row counts and SHA-256 checksums.

The study mirrors the shape of Gen 4's bundled data so that the ADSL built
from it can be dropped into Gen 4's existing consumers unchanged: three arms
(``A: Drug X`` / ``ARM A``, ``B: Placebo`` / ``ARM B``, ``C: Combination`` /
``ARM C``, the values of ``adam_app_defaults()``), 400 randomised subjects,
the same countries, races and stratification / biomarker variables.

Determinism: only the standard library's ``random.Random`` (its sequence for
``random()`` is stable across Python versions) and integer / ISO arithmetic; the
same seed writes byte-identical files (tests/test_fixtures.py checks the
committed files against a fresh build).

Golden subjects: a few subjects are *written* rather than drawn, so that
every edge case of the ADSL rules is present at a known USUBJID
(``GOLDEN`` below; tests/test_adsl_golden.py asserts each one).
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import random
from pathlib import Path

import pandas as pd

STUDYID = "ZEAL-001"
SEED = 20260501
N_RANDOMISED = 400
N_SCREEN_FAIL = 20
CUTOFF = dt.date(2025, 6, 30)  # data cut: subjects still in the study are ONGOING

ARMS = [
    # ARMCD, ARM, treatments (EXTRT, EXDOSE mg)
    ("ARM A", "A: Drug X", [("DRUG X", 200)]),
    ("ARM B", "B: Placebo", [("PLACEBO", 0)]),
    ("ARM C", "C: Combination", [("DRUG X", 200), ("DRUG Y", 100)]),
]
SITES = {  # SITEID -> (COUNTRY, INVID)
    "101": ("USA", "INV-01"), "102": ("USA", "INV-02"), "103": ("CAN", "INV-03"),
    "201": ("BRA", "INV-04"), "301": ("GBR", "INV-05"), "302": ("CHE", "INV-06"),
    "401": ("CHN", "INV-07"), "402": ("JPN", "INV-08"), "403": ("PAK", "INV-09"),
    "501": ("NGA", "INV-10"), "601": ("RUS", "INV-11"),
}
SITE_WEIGHTS = [14, 10, 6, 10, 8, 4, 20, 8, 8, 6, 6]
RACES = [("ASIAN", 38), ("WHITE", 30), ("BLACK OR AFRICAN AMERICAN", 18), ("AMERICAN INDIAN OR ALASKA NATIVE", 6),
         ("MULTIPLE", 4), ("NATIVE HAWAIIAN OR OTHER PACIFIC ISLANDER", 4)]
ETHNIC = [("NOT HISPANIC OR LATINO", 78), ("HISPANIC OR LATINO", 14), ("NOT REPORTED", 5), ("UNKNOWN", 3)]
EOT_REASONS = [("ADVERSE EVENT", 9), ("LACK OF EFFICACY", 6), ("PHYSICIAN DECISION", 4),
               ("PROTOCOL VIOLATION", 3), ("WITHDRAWAL BY SUBJECT", 5)]
# A small MedDRA-like dictionary: (AEDECOD, AEBODSYS)
AE_TERMS = [
    ("HEADACHE", "NERVOUS SYSTEM DISORDERS"), ("DIZZINESS", "NERVOUS SYSTEM DISORDERS"),
    ("NAUSEA", "GASTROINTESTINAL DISORDERS"), ("DIARRHOEA", "GASTROINTESTINAL DISORDERS"),
    ("VOMITING", "GASTROINTESTINAL DISORDERS"), ("FATIGUE", "GENERAL DISORDERS AND ADMINISTRATION SITE CONDITIONS"),
    ("PYREXIA", "GENERAL DISORDERS AND ADMINISTRATION SITE CONDITIONS"), ("RASH", "SKIN AND SUBCUTANEOUS TISSUE DISORDERS"),
    ("PRURITUS", "SKIN AND SUBCUTANEOUS TISSUE DISORDERS"), ("COUGH", "RESPIRATORY, THORACIC AND MEDIASTINAL DISORDERS"),
    ("DYSPNOEA", "RESPIRATORY, THORACIC AND MEDIASTINAL DISORDERS"), ("ARTHRALGIA", "MUSCULOSKELETAL AND CONNECTIVE TISSUE DISORDERS"),
    ("BACK PAIN", "MUSCULOSKELETAL AND CONNECTIVE TISSUE DISORDERS"), ("ANAEMIA", "BLOOD AND LYMPHATIC SYSTEM DISORDERS"),
    ("NEUTROPENIA", "BLOOD AND LYMPHATIC SYSTEM DISORDERS"), ("HYPERTENSION", "VASCULAR DISORDERS"),
    ("PNEUMONIA", "INFECTIONS AND INFESTATIONS"), ("URINARY TRACT INFECTION", "INFECTIONS AND INFESTATIONS"),
    ("ALANINE AMINOTRANSFERASE INCREASED", "INVESTIGATIONS"), ("DECREASED APPETITE", "METABOLISM AND NUTRITION DISORDERS"),
]
FATAL_TERMS = [("SEPSIS", "INFECTIONS AND INFESTATIONS"), ("MYOCARDIAL INFARCTION", "CARDIAC DISORDERS"),
               ("PULMONARY EMBOLISM", "RESPIRATORY, THORACIC AND MEDIASTINAL DISORDERS")]
SEV_GRADE = {"MILD": "1", "MODERATE": "2", "SEVERE": "3"}
# MedDRA-like hierarchy of each preferred term: (lowest level term, HLT, HLGT). Fictitious but shaped like MedDRA.
MEDDRA = {
    "HEADACHE": ("Headache", "Headaches NEC", "Headaches"),
    "DIZZINESS": ("Dizziness", "Neurological signs and symptoms NEC", "Neurological disorders NEC"),
    "NAUSEA": ("Nausea", "Nausea and vomiting symptoms", "Gastrointestinal signs and symptoms"),
    "DIARRHOEA": ("Diarrhoea", "Diarrhoea (excl infective)", "Gastrointestinal motility and defaecation conditions"),
    "VOMITING": ("Vomiting", "Nausea and vomiting symptoms", "Gastrointestinal signs and symptoms"),
    "FATIGUE": ("Tiredness", "Asthenic conditions", "General system disorders NEC"),
    "PYREXIA": ("Fever", "Febrile disorders", "Body temperature conditions"),
    "RASH": ("Skin rash", "Rashes, eruptions and exanthems NEC", "Epidermal and dermal conditions"),
    "PRURITUS": ("Itching", "Pruritus NEC", "Epidermal and dermal conditions"),
    "COUGH": ("Cough", "Coughing and associated symptoms", "Respiratory disorders NEC"),
    "DYSPNOEA": ("Breathlessness", "Breathing abnormalities", "Respiratory disorders NEC"),
    "ARTHRALGIA": ("Joint pain", "Joint related signs and symptoms", "Joint disorders"),
    "BACK PAIN": ("Back pain", "Musculoskeletal and connective tissue pain and discomfort", "Musculoskeletal and connective tissue disorders NEC"),
    "ANAEMIA": ("Anaemia", "Anaemias NEC", "Anaemias nonhaemolytic and marrow depression"),
    "NEUTROPENIA": ("Neutropenia", "Neutropenias", "White blood cell disorders"),
    "HYPERTENSION": ("High blood pressure", "Vascular hypertensive disorders NEC", "Vascular hypertensive disorders"),
    "PNEUMONIA": ("Pneumonia", "Lower respiratory tract and lung infections", "Infections - pathogen unspecified"),
    "URINARY TRACT INFECTION": ("Urinary tract infection", "Urinary tract infections", "Infections - pathogen unspecified"),
    "ALANINE AMINOTRANSFERASE INCREASED": ("ALT increased", "Liver function analyses", "Hepatobiliary investigations"),
    "DECREASED APPETITE": ("Appetite decreased", "Appetite disorders", "Appetite and general nutritional disorders"),
    "SEPSIS": ("Sepsis", "Sepsis, bacteraemia, viraemia and fungaemia NEC", "Infections - pathogen unspecified"),
    "MYOCARDIAL INFARCTION": ("Heart attack", "Ischaemic coronary artery disorders", "Coronary artery disorders"),
    "PULMONARY EMBOLISM": ("Pulmonary embolism", "Pulmonary thrombotic and embolic conditions", "Pulmonary vascular disorders"),
}


def _ae_enrich(rows):
    """MedDRA hierarchy and the serious criteria of every AE record: derived
    from the term and AESER / AESDTH, no random draw."""
    for a in rows:
        a["AELLT"], a["AEHLT"], a["AEHLGT"] = MEDDRA[a["AEDECOD"]]
        ser = a["AESER"] == "Y"
        a["AESDTH"] = a.get("AESDTH", "N")
        a["AESLIFE"] = "Y" if a["AESDTH"] == "Y" else "N"
        a["AESHOSP"] = "Y" if ser else "N"
        a["AESCONG"] = a["AESDISAB"] = "N"
        a["AESMIE"] = "Y" if ser and a["AESDTH"] != "Y" and a["AESEV"] == "SEVERE" and a["AEREL"] == "Y" else "N"
    return rows

# Golden subjects (SUBJID): the edge cases of the ADSL rules, written on purpose
GOLDEN = {
    "0001": "age exactly 45: AGEGR1 is >=45 (cut-off inclusive on the upper group)",
    "0002": "age 44: AGEGR1 is <45",
    "0003": "randomised, never dosed: ITTFL Y, SAFFL N, no TRTSDTM, ACTARM 'Not Treated'",
    "0004": "first EX record has EXDOSE 0 in an active arm (dose held): TRTSDTM is the next valid dose",
    "0005": "EXSTDTC with a time (T09:30): TRTSDTM keeps it, TRTSTMF empty; EXENDTC without time: TRTEDTM 23:59:59, TRTETMF H",
    "0006": "death after a fatal AE: DTHCAT ADVERSE EVENT, DTHCAUS the AE's term",
    "0007": "death, no fatal AE, DS term PROGRESSIVE DISEASE: DTHCAT PROGRESSIVE DISEASE",
    "0008": "death with a partial date (YYYY-MM): DTHDT imputed to the 1st, DTHDTF D",
    "0009": "no baseline height (VS): HEIGHTBL and BMIBL missing, WEIGHTBL present",
    "0010": "no SUPPDM BMRKR2 record: BMRKR2 missing",
    "0011": "still in the study at the data cut (no end-of-study record): EOSSTT ONGOING",
    "0012": "discontinued study for an adverse event: EOSSTT DISCONTINUED, DCSREAS ADVERSE EVENT",
}


def _pick(r: random.Random, weighted):
    total = sum(w for _, w in weighted)
    x = r.random() * total
    for v, w in weighted:
        x -= w
        if x < 0:
            return v
    return weighted[-1][0]


def _d(x: dt.date) -> str:
    return x.isoformat()


def make_sdtm(seed: int = SEED, n: int = N_RANDOMISED, n_screen_fail: int | None = None,
              max_n_aes: int | None = None) -> dict[str, pd.DataFrame]:
    """The study's SDTM: `n` randomised subjects (the golden ones first), and
    `n_screen_fail` screen failures (default: 5% of `n`); `max_n_aes`: at most
    that many AE records per subject (None: as drawn). The defaults give the
    committed fixtures, byte for byte."""
    if int(n) != n or n < 1:
        raise ValueError("n must be a positive whole number")
    n = int(n)
    r = random.Random(seed)
    dm, supp, ex, ds, ae, vs = [], [], [], [], [], []
    site_ids = list(SITES)
    study_start = dt.date(2023, 1, 9)

    n_sf = (N_SCREEN_FAIL if n == N_RANDOMISED else int(round(n * N_SCREEN_FAIL / N_RANDOMISED))) if n_screen_fail is None else int(n_screen_fail)
    n_total = n + n_sf
    # arms in balanced blocks of 3 (the randomisation list), shuffled per block
    arm_list = []
    while len(arm_list) < n:
        block = [0, 1, 2]
        r.shuffle(block)
        arm_list.extend(block)
    arm_list = arm_list[:n]
    # screen failures: spread over the subject numbers after the golden ones
    lo = 20 if n_total + 1 - 20 >= n_sf else 1
    sf_numbers = set(r.sample(range(lo, n_total + 1), n_sf))

    rand_i = 0
    for k in range(1, n_total + 1):
        subjid = f"{k:04d}"
        site = site_ids[0] if subjid in GOLDEN else _pick(r, list(zip(site_ids, SITE_WEIGHTS)))
        country, invid = SITES[site]
        usubjid = f"{STUDYID}-{site}-{subjid}"
        sex = "F" if r.random() < 0.52 else "M"
        age = max(20, min(80, int(round(r.gauss(46, 11)))))
        if subjid == "0001":
            age = 45
        if subjid == "0002":
            age = 44
        race = _pick(r, RACES)
        ethnic = _pick(r, ETHNIC)
        consent = study_start + dt.timedelta(days=r.randrange(0, 540))
        screen_fail = k in sf_numbers

        base = dict(STUDYID=STUDYID, DOMAIN="DM", USUBJID=usubjid, SUBJID=subjid, SITEID=site, INVID=invid,
                    AGE=age, AGEU="YEARS", SEX=sex, RACE=race, ETHNIC=ethnic, COUNTRY=country,
                    RFICDTC=_d(consent), DTHDTC="", DTHFL="")
        if screen_fail:
            dm.append(dict(base, RFSTDTC="", RFENDTC="", RFXSTDTC="", RFXENDTC="", RFPENDTC=_d(consent + dt.timedelta(days=10)),
                           ARMCD="SCRNFAIL", ARM="Screen Failure", ACTARMCD="SCRNFAIL", ACTARM="Screen Failure"))
            ds.append(dict(DSTERM="INFORMED CONSENT OBTAINED", DSDECOD="INFORMED CONSENT OBTAINED", DSCAT="PROTOCOL MILESTONE",
                           DSSCAT="", EPOCH="SCREENING", DSSTDTC=_d(consent), USUBJID=usubjid))
            ds.append(dict(DSTERM="SCREEN FAILURE: INCLUSION CRITERIA NOT MET", DSDECOD="SCREEN FAILURE", DSCAT="DISPOSITION EVENT",
                           DSSCAT="STUDY PARTICIPATION", EPOCH="SCREENING", DSSTDTC=_d(consent + dt.timedelta(days=10)), USUBJID=usubjid))
            continue

        arm_i = arm_list[rand_i]
        rand_i += 1
        if subjid == "0004":
            arm_i = 0  # the dose-held case needs an active arm
        armcd, arm, trts = ARMS[arm_i]
        rand_date = consent + dt.timedelta(days=r.randrange(7, 22))
        never_dosed = subjid == "0003"
        first_dose = rand_date + dt.timedelta(days=r.randrange(0, 4))
        # treatment: 21-day periods until end of treatment or the data cut
        n_periods = r.randrange(2, 18)
        # end of treatment: completed (all periods), discontinued (a reason), or ongoing at the cut
        u = r.random()
        eot = "COMPLETED" if u < 0.55 else ("DISC" if u < 0.85 else "ONGOING")
        if subjid == "0011":
            eot = "ONGOING"
        if subjid == "0012":
            eot = "DISC"
        eot_reason = "ADVERSE EVENT" if subjid == "0012" else _pick(r, EOT_REASONS)
        death = subjid in ("0006", "0007", "0008") or (subjid not in GOLDEN and r.random() < 0.05)
        if death:
            eot = "DISC"
            eot_reason = "DEATH"

        periods = []
        day = first_dose
        for p in range(n_periods):
            end = day + dt.timedelta(days=20)
            if end > CUTOFF:
                break
            periods.append((day, end))
            day = end + dt.timedelta(days=1)
        if not periods:
            periods = [(first_dose, first_dose + dt.timedelta(days=20))]
        if eot == "ONGOING":
            # still on treatment at the cut: dosing runs up to it
            while periods[-1][1] + dt.timedelta(days=21) <= CUTOFF:
                s0 = periods[-1][1] + dt.timedelta(days=1)
                periods.append((s0, s0 + dt.timedelta(days=20)))
        last_dose = periods[-1][1]

        if never_dosed:
            actarmcd, actarm = "NOTTRT", "Not Treated"
        else:
            actarmcd, actarm = armcd, arm

        # ---- EX
        if not never_dosed:
            for p_i, (s, e) in enumerate(periods):
                for extrt, dose in trts:
                    sdtc, edtc = _d(s), _d(e)
                    this_dose = dose
                    if subjid == "0004" and p_i == 0 and extrt == "DRUG X":
                        this_dose = 0  # dose held in the first period
                    if subjid == "0005" and p_i == 0:
                        sdtc = _d(s) + "T09:30"
                    ex.append(dict(USUBJID=usubjid, EXTRT=extrt, EXDOSE=this_dose, EXDOSU="mg",
                                   EXDOSFRM="TABLET", EXROUTE="ORAL", EXSTDTC=sdtc, EXENDTC=edtc, EPOCH="TREATMENT"))

        # ---- DS: milestones, then end of treatment and end of study
        ds.append(dict(DSTERM="INFORMED CONSENT OBTAINED", DSDECOD="INFORMED CONSENT OBTAINED", DSCAT="PROTOCOL MILESTONE",
                       DSSCAT="", EPOCH="SCREENING", DSSTDTC=_d(consent), USUBJID=usubjid))
        ds.append(dict(DSTERM="RANDOMIZED", DSDECOD="RANDOMIZED", DSCAT="PROTOCOL MILESTONE",
                       DSSCAT="", EPOCH="SCREENING", DSSTDTC=_d(rand_date), USUBJID=usubjid))
        death_date = None
        death_dtc = ""
        death_term = None
        fatal_ae = None
        eos_date = None
        if never_dosed:
            eos_date = rand_date + dt.timedelta(days=3)
            ds.append(dict(DSTERM="WITHDRAWAL BY SUBJECT", DSDECOD="WITHDRAWAL BY SUBJECT", DSCAT="DISPOSITION EVENT",
                           DSSCAT="STUDY PARTICIPATION", EPOCH="TREATMENT", DSSTDTC=_d(eos_date), USUBJID=usubjid))
        elif eot == "COMPLETED":
            ds.append(dict(DSTERM="COMPLETED", DSDECOD="COMPLETED", DSCAT="DISPOSITION EVENT", DSSCAT="STUDY TREATMENT",
                           EPOCH="TREATMENT", DSSTDTC=_d(last_dose), USUBJID=usubjid))
            eos_date = last_dose + dt.timedelta(days=28)
            if eos_date <= CUTOFF:
                ds.append(dict(DSTERM="COMPLETED", DSDECOD="COMPLETED", DSCAT="DISPOSITION EVENT", DSSCAT="STUDY PARTICIPATION",
                               EPOCH="FOLLOW-UP", DSSTDTC=_d(eos_date), USUBJID=usubjid))
            else:
                eos_date = None
        elif eot == "DISC":
            if death:
                death_date = last_dose + dt.timedelta(days=r.randrange(3, 75))
                if death_date > CUTOFF:
                    death_date = CUTOFF
                death_dtc = death_date.strftime("%Y-%m") if subjid == "0008" else _d(death_date)
                if subjid == "0006" or (subjid not in GOLDEN and r.random() < 0.5):
                    fatal_ae = FATAL_TERMS[r.randrange(len(FATAL_TERMS))]
                    death_term = fatal_ae[0]
                elif subjid == "0007" or r.random() < 0.6:
                    death_term = "PROGRESSIVE DISEASE"
                else:
                    death_term = "UNKNOWN"
                ds.append(dict(DSTERM="DEATH", DSDECOD="DEATH", DSCAT="DISPOSITION EVENT", DSSCAT="STUDY TREATMENT",
                               EPOCH="TREATMENT", DSSTDTC=_d(last_dose), USUBJID=usubjid))
                ds.append(dict(DSTERM="DEATH DUE TO " + death_term, DSDECOD="DEATH", DSCAT="DISPOSITION EVENT",
                               DSSCAT="STUDY PARTICIPATION", EPOCH="FOLLOW-UP", DSSTDTC=death_dtc, USUBJID=usubjid))
                eos_date = death_date
            else:
                ds.append(dict(DSTERM=eot_reason, DSDECOD=eot_reason, DSCAT="DISPOSITION EVENT", DSSCAT="STUDY TREATMENT",
                               EPOCH="TREATMENT", DSSTDTC=_d(last_dose), USUBJID=usubjid))
                # most who stop treatment also leave the study; some stay in follow-up (ongoing)
                if subjid == "0012" or r.random() < 0.7:
                    eos_date = last_dose + dt.timedelta(days=r.randrange(1, 30))
                    if eos_date <= CUTOFF:
                        ds.append(dict(DSTERM=eot_reason, DSDECOD=eot_reason, DSCAT="DISPOSITION EVENT", DSSCAT="STUDY PARTICIPATION",
                                       EPOCH="FOLLOW-UP", DSSTDTC=_d(eos_date), USUBJID=usubjid))
                    else:
                        eos_date = None

        # ---- DM
        dm.append(dict(base,
                       RFSTDTC="" if never_dosed else ex_first_dtc(ex, usubjid),
                       RFENDTC=_d(eos_date) if eos_date else "",
                       RFXSTDTC="" if never_dosed else ex_first_dtc(ex, usubjid),
                       RFXENDTC="" if never_dosed else _d(last_dose),
                       RFPENDTC=_d(eos_date or CUTOFF),
                       DTHDTC=death_dtc, DTHFL="Y" if death else "",
                       ARMCD=armcd, ARM=arm, ACTARMCD=actarmcd, ACTARM=actarm))

        # ---- SUPPDM: stratification factors and biomarkers (as the IxRS / lab sent them)
        strata1 = "ABC"[r.randrange(3)]
        strata2 = "S1" if r.random() < 0.5 else "S2"
        bm1 = round(r.lognormvariate(1.6, 0.6), 3)
        bm2 = _pick(r, [("LOW", 40), ("MEDIUM", 35), ("HIGH", 25)])
        for qnam, qlabel, qval in (("STRATA1", "Stratification Factor 1", strata1),
                                   ("STRATA2", "Stratification Factor 2", strata2),
                                   ("BMRKR1", "Continuous Level Biomarker 1", f"{bm1:.3f}"),
                                   ("BMRKR2", "Categorical Level Biomarker 2", bm2)):
            if subjid == "0010" and qnam == "BMRKR2":
                continue
            supp.append(dict(STUDYID=STUDYID, RDOMAIN="DM", USUBJID=usubjid, IDVAR="", IDVARVAL="",
                             QNAM=qnam, QLABEL=qlabel, QVAL=qval, QORIG="CRF" if qnam.startswith("STRATA") else "eDT"))

        # ---- VS: height at screening, weight at screening, day 1 (baseline), later visits
        height = round(r.gauss(163 if sex == "F" else 176, 7), 1)
        weight0 = round(r.gauss(68 if sex == "F" else 82, 12), 1)
        if subjid != "0009":
            vs.append(dict(USUBJID=usubjid, VSTESTCD="HEIGHT", VSTEST="Height", VSORRES=f"{height:.1f}", VSORRESU="cm",
                           VSSTRESN=height, VSSTRESU="cm", VSBLFL="Y", VISITNUM=1, VISIT="SCREENING", VSDTC=_d(consent)))
        vs.append(dict(USUBJID=usubjid, VSTESTCD="WEIGHT", VSTEST="Weight", VSORRES=f"{weight0 + 0.4:.1f}", VSORRESU="kg",
                       VSSTRESN=round(weight0 + 0.4, 1), VSSTRESU="kg", VSBLFL="", VISITNUM=1, VISIT="SCREENING", VSDTC=_d(consent)))
        vs.append(dict(USUBJID=usubjid, VSTESTCD="WEIGHT", VSTEST="Weight", VSORRES=f"{weight0:.1f}", VSORRESU="kg",
                       VSSTRESN=weight0, VSSTRESU="kg", VSBLFL="Y", VISITNUM=2, VISIT="DAY 1", VSDTC=_d(first_dose)))
        if not never_dosed:
            for vn, wk in ((3, 4), (4, 12)):
                d = first_dose + dt.timedelta(weeks=wk)
                if d <= last_dose:
                    w = round(weight0 + r.gauss(-0.5, 1.5), 1)
                    vs.append(dict(USUBJID=usubjid, VSTESTCD="WEIGHT", VSTEST="Weight", VSORRES=f"{w:.1f}", VSORRESU="kg",
                                   VSSTRESN=w, VSSTRESU="kg", VSBLFL="", VISITNUM=vn, VISIT=f"WEEK {wk}", VSDTC=_d(d)))

        # ---- AE: treated subjects; a fatal AE for the deaths that have one
        if not never_dosed:
            n_ae = r.choice([0, 0, 1, 1, 2, 2, 3, 4, 5, 7])
            for _ in range(n_ae):
                term, soc = AE_TERMS[r.randrange(len(AE_TERMS))]
                start = first_dose + dt.timedelta(days=r.randrange(0, max(1, (last_dose - first_dose).days + 1)))
                sev = _pick(r, [("MILD", 55), ("MODERATE", 33), ("SEVERE", 12)])
                ser = "Y" if (sev == "SEVERE" and r.random() < 0.5) else "N"
                acn = "DRUG WITHDRAWN" if (subjid == "0012" and not any(a["USUBJID"] == usubjid and a["AEACN"] == "DRUG WITHDRAWN" for a in ae)) \
                    else _pick(r, [("DOSE NOT CHANGED", 80), ("DRUG INTERRUPTED", 8), ("DOSE REDUCED", 6), ("NOT APPLICABLE", 6)])
                ae.append(dict(USUBJID=usubjid, AETERM=term.capitalize(), AEDECOD=term, AEBODSYS=soc, AESOC=soc, AESEV=sev, AESER=ser,
                               AEREL="Y" if r.random() < 0.35 else "N", AEACN=acn,
                               AEOUT=_pick(r, [("RECOVERED/RESOLVED", 75), ("RECOVERING/RESOLVING", 15), ("NOT RECOVERED/NOT RESOLVED", 10)]),
                               AESDTH="N", AETOXGR=SEV_GRADE[sev], AESTDTC=_d(start),
                               AEENDTC=_d(start + dt.timedelta(days=r.randrange(1, 20)))))
            if subjid == "0012" and not any(a["USUBJID"] == usubjid and a["AEACN"] == "DRUG WITHDRAWN" for a in ae):
                ae.append(dict(USUBJID=usubjid, AETERM="Rash", AEDECOD="RASH", AEBODSYS="SKIN AND SUBCUTANEOUS TISSUE DISORDERS", AESOC="SKIN AND SUBCUTANEOUS TISSUE DISORDERS",
                               AESEV="SEVERE", AESER="N", AEREL="Y", AEACN="DRUG WITHDRAWN", AEOUT="RECOVERED/RESOLVED",
                               AESDTH="N", AETOXGR="3", AESTDTC=_d(last_dose - dt.timedelta(days=2)), AEENDTC=_d(last_dose + dt.timedelta(days=9))))
            if fatal_ae:
                ae.append(dict(USUBJID=usubjid, AETERM=fatal_ae[0].capitalize(), AEDECOD=fatal_ae[0], AEBODSYS=fatal_ae[1], AESOC=fatal_ae[1],
                               AESEV="SEVERE", AESER="Y", AEREL="N", AEACN="DRUG WITHDRAWN", AEOUT="FATAL", AESDTH="Y",
                               AETOXGR="5", AESTDTC=_d(max(first_dose, death_date - dt.timedelta(days=4))), AEENDTC=_d(death_date)))

    ae.extend(_extra_aes(seed, dm, ex))
    lb = _labs(seed, dm, ex)
    if max_n_aes is not None:
        kept, seen = [], {}
        for a_ in ae:
            seen[a_["USUBJID"]] = seen.get(a_["USUBJID"], 0) + 1
            if seen[a_["USUBJID"]] <= int(max_n_aes):
                kept.append(a_)
        ae = kept
    _ae_enrich(ae)

    def frame(rows, domain, seq, order):
        df = pd.DataFrame(rows)
        df["STUDYID"] = STUDYID
        if domain:
            df["DOMAIN"] = domain
        if seq:
            df = df.sort_values(["USUBJID"], kind="stable").reset_index(drop=True)
            df[seq] = df.groupby("USUBJID").cumcount() + 1
        return df[order]

    spec = json.loads((Path(__file__).parent / "specs" / "sdtm.json").read_text())["domains"]
    out = {
        "DM": frame(dm, "DM", None, spec["DM"]["vars"]).sort_values("USUBJID", kind="stable").reset_index(drop=True),
        "SUPPDM": pd.DataFrame(supp)[spec["SUPPDM"]["vars"]].sort_values(["USUBJID"], kind="stable").reset_index(drop=True),
        "EX": frame(ex, "EX", "EXSEQ", spec["EX"]["vars"]),
        "DS": frame(ds, "DS", "DSSEQ", spec["DS"]["vars"]),
        "AE": frame(ae, "AE", "AESEQ", spec["AE"]["vars"]),
        "VS": frame(vs, "VS", "VSSEQ", spec["VS"]["vars"]),
        "LB": frame(lb, "LB", "LBSEQ", spec["LB"]["vars"]),
    }
    return out


# Golden AE records (SUBJID -> what they test), on golden subjects of ADSL
GOLDEN_AE = {
    "0001": "AE on the day before the first dose (not treatment-emergent), on the first dose day (TEAE), "
            "at TRTEDT + 30 (TEAE: the window is inclusive) and at TRTEDT + 31 (not)",
    "0002": "partial start dates: YYYY-MM in the month of the first dose (ASTDT imputed to TRTSDT, flag D), "
            "YYYY-MM later (the 1st, flag D); a partial end date (last day of the month, AENDTF D); no end date",
    "0005": "an AE on the first dose day when TRTSDTM has a time (09:30): dates are compared as dates, TEAE",
    "0009": "the same preferred term twice and a second term of the same SOC: occurrence flags only on the first",
}


def _ae(usubjid, term, soc, start, end, sev="MILD", ser="N", rel="N", acn="DOSE NOT CHANGED", out="RECOVERED/RESOLVED"):
    return dict(USUBJID=usubjid, AETERM=term.capitalize(), AEDECOD=term, AEBODSYS=soc, AESOC=soc, AESEV=sev, AESER=ser,
                AEREL=rel, AEACN=acn, AEOUT=out, AESDTH="N", AETOXGR=SEV_GRADE[sev], AESTDTC=start, AEENDTC=end)


def _extra_aes(seed, dm_rows, ex_rows):
    """AEs outside the treatment window (a stream of its own, so that the rest
    of the study does not move), then the golden AE records."""
    r = random.Random(seed + 1)
    out = []
    first = {}
    last = {}
    for e in ex_rows:
        u = e["USUBJID"]
        d0, d1 = dt.date.fromisoformat(e["EXSTDTC"][:10]), dt.date.fromisoformat(e["EXENDTC"][:10])
        first[u] = min(first.get(u, d0), d0)
        last[u] = max(last.get(u, d1), d1)
    for d in dm_rows:
        u = d["USUBJID"]
        if u not in first or d["SUBJID"] in GOLDEN or d["SUBJID"] in GOLDEN_AE:
            continue
        consent = dt.date.fromisoformat(d["RFICDTC"])
        if r.random() < 0.08 and (first[u] - consent).days > 2:  # before the first dose (screening)
            term, soc = AE_TERMS[r.randrange(len(AE_TERMS))]
            st = consent + dt.timedelta(days=r.randrange(0, (first[u] - consent).days - 1))
            out.append(_ae(u, term, soc, _d(st), _d(st + dt.timedelta(days=r.randrange(1, 6)))))
        if r.random() < 0.06 and last[u] + dt.timedelta(days=45) <= CUTOFF:  # late, after the window
            term, soc = AE_TERMS[r.randrange(len(AE_TERMS))]
            st = last[u] + dt.timedelta(days=r.randrange(31, 45))
            out.append(_ae(u, term, soc, _d(st), _d(st + dt.timedelta(days=r.randrange(1, 6)))))
    # golden AEs: written, not drawn (for the golden subjects a study has)
    by = {d["SUBJID"]: d["USUBJID"] for d in dm_rows}
    if not all(k in by and by[k] in first for k in GOLDEN_AE):
        return out
    HEAD, NERV = "HEADACHE", "NERVOUS SYSTEM DISORDERS"
    GI = "GASTROINTESTINAL DISORDERS"
    u1 = by["0001"]
    out += [_ae(u1, "COUGH", "RESPIRATORY, THORACIC AND MEDIASTINAL DISORDERS", _d(first[u1] - dt.timedelta(days=1)), _d(first[u1] + dt.timedelta(days=3))),
            _ae(u1, "NAUSEA", GI, _d(first[u1]), _d(first[u1] + dt.timedelta(days=2))),
            _ae(u1, "FATIGUE", "GENERAL DISORDERS AND ADMINISTRATION SITE CONDITIONS", _d(last[u1] + dt.timedelta(days=30)), _d(last[u1] + dt.timedelta(days=33))),
            _ae(u1, "PYREXIA", "GENERAL DISORDERS AND ADMINISTRATION SITE CONDITIONS", _d(last[u1] + dt.timedelta(days=31)), _d(last[u1] + dt.timedelta(days=32)))]
    u2 = by["0002"]
    out += [_ae(u2, "RASH", "SKIN AND SUBCUTANEOUS TISSUE DISORDERS", first[u2].strftime("%Y-%m"), _d(first[u2] + dt.timedelta(days=10))),
            _ae(u2, "BACK PAIN", "MUSCULOSKELETAL AND CONNECTIVE TISSUE DISORDERS", (first[u2] + dt.timedelta(days=45)).strftime("%Y-%m"),
                (first[u2] + dt.timedelta(days=80)).strftime("%Y-%m")),
            _ae(u2, "DIZZINESS", NERV, _d(first[u2] + dt.timedelta(days=20)), "")]
    u5 = by["0005"]
    out += [_ae(u5, "VOMITING", GI, _d(first[u5]), _d(first[u5] + dt.timedelta(days=1)))]
    u9 = by["0009"]
    out += [_ae(u9, HEAD, NERV, _d(first[u9] + dt.timedelta(days=40)), _d(first[u9] + dt.timedelta(days=41))),
            _ae(u9, HEAD, NERV, _d(first[u9] + dt.timedelta(days=10)), _d(first[u9] + dt.timedelta(days=12)), sev="MODERATE"),
            _ae(u9, "DIZZINESS", NERV, _d(first[u9] + dt.timedelta(days=25)), _d(first[u9] + dt.timedelta(days=26)))]
    return out


# ---- LB: laboratory tests (a stream of its own: the other domains do not move) -----------------

# LBTESTCD: (LBTEST, LBCAT, original unit, SI unit, factor original -> SI, SI digits,
#            normal range in the original unit by sex, mean and sd of a subject's baseline by sex (original unit))
LAB_TESTS = {
    "ALT": ("Alanine Aminotransferase", "CHEMISTRY", "U/L", "U/L", 1.0, 0, {"F": (7, 35), "M": (7, 45)}, {"F": (20, 6), "M": (26, 8)}),
    "CREAT": ("Creatinine", "CHEMISTRY", "mg/dL", "umol/L", 88.4, 1, {"F": (0.5, 1.1), "M": (0.7, 1.3)}, {"F": (0.76, 0.12), "M": (0.96, 0.14)}),
    "HGB": ("Hemoglobin", "HEMATOLOGY", "g/dL", "g/L", 10.0, 0, {"F": (12.0, 15.5), "M": (13.5, 17.5)}, {"F": (13.6, 0.9), "M": (15.3, 1.0)}),
}
LAB_NOISE = {"ALT": 0.14, "CREAT": 0.06, "HGB": 0.035}  # visit to visit, a fraction of the subject's baseline
ORIG_DIGITS = {"ALT": 0, "CREAT": 2, "HGB": 1}  # as the lab reports them
# scheduled visits: (VISITNUM, VISIT, week)
LAB_VISITS = [(3, "WEEK 4", 4), (4, "WEEK 8", 8), (5, "WEEK 12", 12), (6, "WEEK 24", 24), (7, "WEEK 36", 36), (8, "WEEK 48", 48)]
# what each arm does to a test, per week on treatment (a fraction of the baseline)
LAB_EFFECT = {"ARM A": {"ALT": 0.012}, "ARM C": {"ALT": 0.02, "HGB": -0.002}}
GOLDEN_LB = {
    "0002": "ALT at week 4 below the limit of quantification: LBORRES and LBSTRESC '<5', LBSTRESN missing "
            "(AVAL missing, AVALC '<5', ANRIND from the lab's LBNRIND: LOW)",
    "0003": "randomised, never dosed: a screening sample only (no baseline: TRTSDT missing)",
    "0005": "an unscheduled ALT on study day 32, in the window of week 4 with the week 4 visit (day 29): "
            "the visit is the analysis record (nearer the target day)",
    "0006": "ALT 4 x ULN at week 8: ANRIND HIGH, ATOXGR 2; shift NORMAL to HIGH",
    "0009": "the day-1 hemoglobin was not done (LBSTAT NOT DONE): the screening value is the baseline",
    "0008": "a follow-up sample 35 days after the last dose: not on treatment (ONTRTFL missing), not analysed",
}


def _labs(seed, dm_rows, ex_rows):
    """LB for every randomised subject: screening, day 1 (before the first dose), the scheduled visits while on
    treatment, a follow-up 35 days after the last dose; results in the original unit (LBORRES) and in SI
    (LBSTRESN), the lab's normal range and indicator; the golden cases of ADLB (GOLDEN_LB)."""
    r = random.Random(seed + 2)
    first, last = {}, {}
    for e in ex_rows:
        u = e["USUBJID"]
        d0, d1 = dt.date.fromisoformat(e["EXSTDTC"][:10]), dt.date.fromisoformat(e["EXENDTC"][:10])
        first[u] = min(first.get(u, d0), d0)
        last[u] = max(last.get(u, d1), d1)
    out = []

    def rec(d, u, sex, cd, visitnum, visit, day, value, blfl="", stat=""):
        test, cat, ou, su, f, dig, rng, _ = LAB_TESTS[cd]
        lo, hi = rng[sex]
        slo, shi = round(lo * f, dig), round(hi * f, dig)
        fmt = (lambda x: f"{x:.{dig}f}")
        if stat:
            orres = stresc = ""
            stresn = ""
            nrind = ""
        elif isinstance(value, str):  # below the limit of quantification: as the lab writes it
            orres = stresc = value
            stresn = ""
            nrind = "LOW" if float(value.lstrip("<")) * f < slo else "NORMAL"
        else:
            orres = f"{value:.{ORIG_DIGITS[cd]}f}"
            sn = round(float(orres) * f, dig)
            stresn = stresc = fmt(sn)
            nrind = "LOW" if sn < slo else ("HIGH" if sn > shi else "NORMAL")
        out.append(dict(USUBJID=u, LBTESTCD=cd, LBTEST=test, LBCAT=cat, LBORRES=orres, LBORRESU=ou,
                        LBORNRLO=f"{lo:g}", LBORNRHI=f"{hi:g}", LBSTRESC=stresc, LBSTRESN=stresn, LBSTRESU=su,
                        LBSTNRLO=fmt(slo), LBSTNRHI=fmt(shi), LBNRIND=nrind,
                        LBSTAT=stat, LBREASND="SAMPLE HEMOLYZED" if stat else "", LBBLFL=blfl,
                        VISITNUM=visitnum, VISIT=visit, LBDTC=_d(day)))

    for d in dm_rows:
        if d["ARMCD"] == "SCRNFAIL":
            continue
        u, sex, subjid = d["USUBJID"], d["SEX"], d["SUBJID"]
        consent = dt.date.fromisoformat(d["RFICDTC"])
        end = dt.date.fromisoformat(d["RFPENDTC"]) if d["RFPENDTC"] else CUTOFF
        if d["DTHDTC"]:
            end = min(end, dt.date.fromisoformat(d["DTHDTC"][:7] + "-01") if len(d["DTHDTC"]) == 7 else dt.date.fromisoformat(d["DTHDTC"]))
        base = {cd: max(spec[7][sex][0] * 0.4, r.gauss(*spec[7][sex])) for cd, spec in LAB_TESTS.items()}
        screen = consent + dt.timedelta(days=r.randrange(0, 3))
        for cd in LAB_TESTS:
            v = base[cd] * (1 + r.gauss(0, LAB_NOISE[cd]))
            # the SDTM baseline flag: the last result before the first dose (day 1's, unless it was not done)
            rec(d, u, sex, cd, 1, "SCREENING", screen, v, blfl="Y" if subjid == "0009" and cd == "HGB" else "")
        if u not in first:
            continue  # never dosed: screening only
        f0, l0 = first[u], last[u]
        for cd in LAB_TESTS:
            if subjid == "0009" and cd == "HGB":
                rec(d, u, sex, cd, 2, "DAY 1", f0, None, stat="NOT DONE")
            else:
                rec(d, u, sex, cd, 2, "DAY 1", f0, base[cd] * (1 + r.gauss(0, LAB_NOISE[cd])), blfl="Y")
        eff = LAB_EFFECT.get(d["ACTARMCD"], {})
        for vn, visit, wk in LAB_VISITS:
            day = f0 + dt.timedelta(days=7 * wk + r.randrange(-3, 4))
            if subjid == "0005" and wk == 4:
                day = f0 + dt.timedelta(days=28)  # study day 29: the target day of week 4
            if day > l0 or day > end:
                break
            for cd in LAB_TESTS:
                v = base[cd] * (1 + eff.get(cd, 0.0) * wk + r.gauss(0, LAB_NOISE[cd]))
                if subjid == "0002" and cd == "ALT" and wk == 4:
                    v = "<5"
                if subjid == "0006" and cd == "ALT" and wk == 8:
                    v = 4 * LAB_TESTS["ALT"][6][sex][1]  # 4 x the upper limit
                rec(d, u, sex, cd, vn, visit, day, v)
            if subjid == "0005" and wk == 4:
                rec(d, u, sex, "ALT", 3.1, "UNSCHEDULED 3.1", f0 + dt.timedelta(days=31), base["ALT"] * 1.1)
        fu = l0 + dt.timedelta(days=35)
        if fu <= end and (subjid == "0008" or r.random() < 0.5):
            for cd in LAB_TESTS:
                rec(d, u, sex, cd, 99, "FOLLOW-UP", fu, base[cd] * (1 + r.gauss(0, LAB_NOISE[cd])))
    return out


def ex_first_dtc(ex_rows, usubjid):
    """RFXSTDTC: the first EX start of the subject (any dose, as SDTM defines it)."""
    starts = [e["EXSTDTC"] for e in ex_rows if e["USUBJID"] == usubjid]
    return min(starts) if starts else ""


# ---- files ---------------------------------------------------------------------------------

def to_csv_bytes(df: pd.DataFrame) -> bytes:
    """CSV as the fixtures store it: UTF-8, LF, every value quoted as text
    (SDTM is character data; numbers stay as written), empty = missing."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    w.writerow(df.columns)
    for row in df.itertuples(index=False):
        w.writerow(["" if (v is None or (isinstance(v, float) and v != v)) else (repr(v) if isinstance(v, float) else v) for v in row])
    return buf.getvalue().encode("utf-8")


def write_sdtm(outdir: Path, seed: int = SEED) -> dict:
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    data = make_sdtm(seed)
    manifest = {"study": STUDYID, "seed": seed, "cutoff": CUTOFF.isoformat(), "generator": "zeal.fixtures.make_sdtm",
                "golden": {f"{STUDYID}-101-{k}": v for k, v in GOLDEN.items()},
                "golden_ae": {f"{STUDYID}-101-{k}": v for k, v in GOLDEN_AE.items()},
                "golden_lb": {f"{STUDYID}-101-{k}": v for k, v in GOLDEN_LB.items()}, "files": {}}
    for name, df in data.items():
        b = to_csv_bytes(df)
        (outdir / f"{name.lower()}.csv").write_bytes(b)
        manifest["files"][name] = {"file": f"{name.lower()}.csv", "rows": int(len(df)), "cols": int(df.shape[1]),
                                   "sha256": hashlib.sha256(b).hexdigest()}
    (outdir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def read_sdtm(indir: Path) -> dict[str, pd.DataFrame]:
    """The fixtures as SDTM is delivered: every column as text, '' = missing;
    numeric SDTM variables (--SEQ, AGE, EXDOSE, VSSTRESN, VISITNUM) as numbers."""
    indir = Path(indir)
    manifest = json.loads((indir / "manifest.json").read_text())
    numeric = {"AGE", "EXDOSE", "VSSTRESN", "VISITNUM", "EXSEQ", "DSSEQ", "AESEQ", "VSSEQ", "LBSEQ", "LBSTRESN", "LBSTNRLO", "LBSTNRHI"}
    out = {}
    for name, meta in manifest["files"].items():
        df = pd.read_csv(indir / meta["file"], dtype=str, keep_default_na=False, na_values=[])
        for c in df.columns:
            if c in numeric:
                df[c] = pd.to_numeric(df[c].replace("", None))
        out[name] = df
    return out
