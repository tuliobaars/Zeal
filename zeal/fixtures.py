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
    if max_n_aes is not None:
        kept, seen = [], {}
        for a_ in ae:
            seen[a_["USUBJID"]] = seen.get(a_["USUBJID"], 0) + 1
            if seen[a_["USUBJID"]] <= int(max_n_aes):
                kept.append(a_)
        ae = kept
    _ae_enrich(ae)
    lb = _labs(seed, dm)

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


# ---- LB: laboratory results -----------------------------------------------------------------------------
# (LBTESTCD, LBTEST, LBCAT, standard unit, collected unit, collected -> standard factor, standard digits,
#  mean, sd, normal range low, high (standard units))
LAB_TESTS = [
    ("ALT", "Alanine Aminotransferase", "CHEMISTRY", "U/L", "U/L", 1.0, 0, 24.0, 8.0, 7.0, 40.0),
    ("AST", "Aspartate Aminotransferase", "CHEMISTRY", "U/L", "U/L", 1.0, 0, 23.0, 7.0, 8.0, 40.0),
    ("BILI", "Bilirubin", "CHEMISTRY", "umol/L", "mg/dL", 17.1, 1, 10.0, 3.5, 3.0, 21.0),
    ("CREAT", "Creatinine", "CHEMISTRY", "umol/L", "mg/dL", 88.4, 0, 80.0, 14.0, 53.0, 106.0),
    ("HGB", "Hemoglobin", "HEMATOLOGY", "g/L", "g/dL", 10.0, 0, 138.0, 12.0, 115.0, 165.0),
]
# the scheduled visits: (VISITNUM, VISIT, days after the first dose; None: at consent)
LAB_VISITS = [(1, "SCREENING", None), (2, "DAY 1", 0), (3, "WEEK 2", 14), (4, "WEEK 4", 28), (5, "WEEK 8", 56),
              (6, "WEEK 12", 84), (7, "WEEK 24", 168)]
GOLDEN_LB = {
    "0001": "ALT not done at DAY 1: the baseline is the screening value; ALT exactly at the upper limit at WEEK 4 "
            "(NORMAL); 3.2 times the upper limit at WEEK 8 (HIGH, grade 2)",
    "0002": "WEEK 4 done on day 33 and an unscheduled visit on day 28 (nearer the target day 29): ANL01FL on the unscheduled one",
    "0005": "DAY 1 labs with a time (08:00, before the first dose at 09:30): the baseline (dates compared as dates)",
    "0009": "HGB normal at baseline, 95 g/L at WEEK 4: ANRIND LOW, grade -2, SHIFT1 'NORMAL to LOW'",
}


def _labs(seed, dm_rows):
    """LB for every subject: the screening labs, then the scheduled visits while on treatment (before the data cut,
    the end of study and death), a follow-up 28 days after the last dose, a few unscheduled repeats and tests not
    done. A stream of its own (seed + 2): the other domains do not move. The golden records are written."""
    r = random.Random(seed + 2)
    out = []

    def rec(u, test, visitnum, visit, dtc, std=None, not_done=False):
        cd, name, cat, su, ou, f, dg, _, _, lo, hi = test
        row = dict(USUBJID=u, LBTESTCD=cd, LBTEST=name, LBCAT=cat, LBORRESU=ou, LBSTRESU=su,
                   LBORNRLO=_num(lo / f, 2), LBORNRHI=_num(hi / f, 2), LBSTNRLO=lo, LBSTNRHI=hi,
                   VISITNUM=visitnum, VISIT=visit, LBDTC=dtc, LBBLFL="", LBSTAT="", LBREASND="")
        if not_done or std is None:
            row.update(LBORRES="", LBSTRESC="", LBSTRESN=None, LBNRIND="", LBSTAT="NOT DONE", LBREASND="SAMPLE NOT RECEIVED",
                       LBORRESU="", LBSTRESU="")
        else:
            orig = std / f
            std = round(orig * f, dg) if dg else float(int(round(orig * f)))
            row.update(LBORRES=_num(orig, 2 if f != 1 else 0), LBSTRESC=_num(std, dg), LBSTRESN=std,
                       LBNRIND="LOW" if std < lo else "HIGH" if std > hi else "NORMAL")
        out.append(row)
        return row

    for d in dm_rows:
        u, subjid = d["USUBJID"], d["SUBJID"]
        if d["ARMCD"] == "SCRNFAIL":
            continue
        consent = dt.date.fromisoformat(d["RFICDTC"])
        first = dt.date.fromisoformat(d["RFXSTDTC"][:10]) if d["RFXSTDTC"] else None
        last = dt.date.fromisoformat(d["RFXENDTC"][:10]) if d["RFXENDTC"] else None
        stop = min([x for x in (CUTOFF, dt.date.fromisoformat(d["RFENDTC"]) if d["RFENDTC"] else None,
                                dt.date.fromisoformat(d["DTHDTC"]) if len(d["DTHDTC"]) == 10 else None) if x])
        active = d["ARMCD"] in ("ARM A", "ARM C")
        level = {t[0]: max(t[9] * 0.6, r.gauss(t[7], t[8] * 0.8)) for t in LAB_TESTS}
        subj = []
        for vn, visit, after in LAB_VISITS:
            if after is None:
                day = consent + dt.timedelta(days=1)
            elif first is None:
                break
            else:
                day = first + dt.timedelta(days=after)
                if after and (day > last or day > stop):
                    break
            subj.append((vn, visit, day, after or 0))
        if first is not None and last + dt.timedelta(days=28) <= stop:
            subj.append((99, "FOLLOW-UP", last + dt.timedelta(days=28), (last - first).days + 28))
        for vn, visit, day, after in subj:
            weeks = after / 7
            for t in LAB_TESTS:
                cd, sd, lo, hi = t[0], t[8], t[9], t[10]
                v = level[cd] + r.gauss(0, sd * 0.35)
                if active and cd in ("ALT", "AST"):
                    v += 0.15 * weeks * (1.6 if d["ARMCD"] == "ARM C" else 1.0)
                if d["ARMCD"] == "ARM C" and cd == "HGB":
                    v -= 0.25 * weeks
                if cd in ("ALT", "AST") and after and r.random() < 0.02:
                    v *= r.uniform(2.5, 4.5)  # a spike
                v = max(v, lo * 0.3)
                rec(u, t, vn, visit, _d(day), std=v, not_done=r.random() < 0.015)
            # an unscheduled repeat now and then (a result to confirm), a few days later
            if after and vn < 99 and r.random() < 0.05:
                t = LAB_TESTS[r.randrange(len(LAB_TESTS))]
                rec(u, t, vn + 0.1, f"UNSCHEDULED {vn}.1", _d(day + dt.timedelta(days=r.randrange(2, 6))),
                    std=level[t[0]] + r.gauss(0, t[8] * 0.35))
        if subjid in GOLDEN_LB:
            _golden_labs(subjid, u, first, last, out, rec)
    # the baseline flag of SDTM: the last non-missing result on or before the first dose day
    firsts = {d["USUBJID"]: d["RFXSTDTC"][:10] for d in dm_rows if d["RFXSTDTC"]}
    out.sort(key=lambda x: (x["USUBJID"], x["LBDTC"], x["VISITNUM"], x["LBTESTCD"]))
    best = {}
    for x in out:
        f0 = firsts.get(x["USUBJID"])
        if f0 and x["LBSTRESN"] is not None and x["LBDTC"][:10] <= f0:
            best[(x["USUBJID"], x["LBTESTCD"])] = x
    for x in best.values():
        x["LBBLFL"] = "Y"
    for x in out:
        x["VISITNUM"] = _num(x["VISITNUM"], 1) if x["VISITNUM"] % 1 else int(x["VISITNUM"])
    return out


def _golden_labs(subjid, u, first, last, out, rec):
    """The golden LB records (GOLDEN_LB): the drawn ones of the visit replaced."""
    T = {t[0]: t for t in LAB_TESTS}

    def drop(test, visit):
        out[:] = [x for x in out if not (x["USUBJID"] == u and x["LBTESTCD"] == test and x["VISIT"] == visit)]

    def at(days):
        return _d(first + dt.timedelta(days=days))
    if subjid == "0001":
        drop("ALT", "DAY 1")
        rec(u, T["ALT"], 2, "DAY 1", at(0), not_done=True)
        drop("ALT", "WEEK 4")
        rec(u, T["ALT"], 4, "WEEK 4", at(28), std=40.0)
        drop("ALT", "WEEK 8")
        rec(u, T["ALT"], 5, "WEEK 8", at(56), std=128.0)
    elif subjid == "0002":
        for t in LAB_TESTS:
            drop(t[0], "WEEK 4")
        rec(u, T["ALT"], 4.1, "UNSCHEDULED 4.1", at(27), std=33.0)
        for t in LAB_TESTS:
            rec(u, t, 4, "WEEK 4", at(32), std=t[7])
    elif subjid == "0005":
        for t in LAB_TESTS:
            drop(t[0], "DAY 1")
            rec(u, t, 2, "DAY 1", at(0) + "T08:00", std=t[7])
    elif subjid == "0009":
        drop("HGB", "DAY 1")
        rec(u, T["HGB"], 2, "DAY 1", at(0), std=140.0)
        drop("HGB", "WEEK 4")
        rec(u, T["HGB"], 4, "WEEK 4", at(28), std=95.0)


def _num(x, digits):
    """A number as SDTM's character results write it: fixed digits, no trailing zeros, no '-0'."""
    s = f"{x:.{digits}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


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
    numeric = {"AGE", "EXDOSE", "VSSTRESN", "VISITNUM", "EXSEQ", "DSSEQ", "AESEQ", "VSSEQ", "LBSEQ", "LBSTRESN", "LBSTNRLO",
               "LBSTNRHI"}
    out = {}
    for name, meta in manifest["files"].items():
        df = pd.read_csv(indir / meta["file"], dtype=str, keep_default_na=False, na_values=[])
        for c in df.columns:
            if c in numeric:
                df[c] = pd.to_numeric(df[c].replace("", None))
        out[name] = df
    return out
