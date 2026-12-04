# SPDX-License-Identifier: MIT
"""Readable names for the placeholder codes of random.cdisc.data-style data
(Gen 4's R/ae_dictionary.R and R/cm_dictionary.R, in Python).

Adverse events: ``cl A`` > ``cl A.1`` > ``hlgt A.1.1`` > ``hlt A.1.1.1`` >
``dcd A.1.1.1.1`` (``llt``, ``trm`` share the code): the code's depth gives
the level; every code has a distinct name within its level, so no groups are
merged. Medications: ``medname B_1/4``, ``B_1/4``, ``medcl B``, ``ATCCLAS1 B``
(``... p2`` / ``p3``: other ATC paths). Values that are not codes are left
alone; unknown codes are kept and reported (a warning, as R's).
The names are illustrative (MedDRA / WHODrug spelling), not clinically matched.
"""
from __future__ import annotations

import re
import warnings

import pandas as pd
from ..compat import is_text

AE = {
    "A": "Gastrointestinal disorders", "B": "Cardiovascular disorders", "C": "Infections and immune system disorders",
    "D": "Nervous system and general disorders",
    "A.1": "Gastrointestinal disorders", "B.1": "Cardiac disorders", "B.2": "Vascular disorders",
    "C.1": "Infections and infestations", "C.2": "Immune system disorders", "D.1": "Nervous system disorders",
    "D.2": "General disorders and administration site conditions",
    "A.1.1": "Gastrointestinal signs and symptoms", "B.1.1": "Coronary artery disorders",
    "B.2.1": "Vascular hypertensive disorders", "B.2.2": "Decreased and nonspecific blood pressure disorders and shock",
    "C.1.1": "Infections - pathogen unspecified", "C.2.1": "Allergic conditions", "D.1.1": "Central nervous system disorders",
    "D.2.1": "General system disorders NEC",
    "A.1.1.1": "Gastrointestinal signs and symptoms NEC", "B.1.1.1": "Ischaemic coronary artery disorders",
    "B.2.1.2": "Vascular hypertensive disorders NEC", "B.2.2.3": "Vascular hypotensive disorders",
    "C.1.1.1": "Lower respiratory tract and lung infections", "C.2.1.2": "Allergic conditions NEC",
    "D.1.1.1": "Central nervous system haemorrhages and cerebrovascular accidents", "D.1.1.4": "Headaches NEC",
    "D.2.1.5": "Asthenic conditions",
    "A.1.1.1.1": "Diarrhoea", "A.1.1.1.2": "Nausea", "B.1.1.1.1": "Myocardial infarction", "B.2.1.2.1": "Hypertension",
    "B.2.2.3.1": "Hypotension", "C.1.1.1.3": "Pneumonia", "C.2.1.2.1": "Hypersensitivity",
    "D.1.1.1.1": "Cerebrovascular accident", "D.1.1.4.2": "Headache", "D.2.1.5.3": "Fatigue",
}
AE_CODE = re.compile(r"^(cl|hlgt|hlt|llt|dcd|trm) ([A-Z](\.[0-9]+)*)$")
AE_TERMS = ["AETERM", "AELLT", "AEDECOD", "AEHLT", "AEHLGT", "AEBODSYS", "AESOC"]
AE_TEXT = ["SMQ01NAM", "SMQ02NAM", "CQ01NAM"]


def code_depth(code: str) -> int:
    return len(code.split("."))


def decode_ae_values(values):
    """Whole-value codes: "dcd A.1.1.1.1" -> "Diarrhoea"; anything else unchanged."""
    out = []
    for v in values:
        m = AE_CODE.match(v) if isinstance(v, str) else None
        out.append(AE.get(m.group(2), v) if m else v)
    return out


def decode_ae_text(values):
    """Codes inside text (basket names): "C.1.1.1.3/B.2.2.3.1 AESI" -> "Pneumonia/Hypotension AESI"."""
    pts = {k: v for k, v in AE.items() if code_depth(k) == 5}
    out = []
    for v in values:
        if isinstance(v, str):
            for code, name in pts.items():
                v = re.sub(r"(?<![A-Za-z0-9.])%s(?![0-9.])" % re.escape(code), name, v)
        out.append(v)
    return out


def recode_column(s: pd.Series, fun) -> pd.Series:
    """A character or factor column recoded through its unique values (factor
    levels keep their order; NA stays NA)."""
    if isinstance(s.dtype, pd.CategoricalDtype):
        new = fun(list(s.cat.categories))
        if len(set(new)) == len(new):
            return s.cat.rename_categories(new)
        return pd.Series(pd.Categorical([None if pd.isna(x) else dict(zip(s.cat.categories, new))[x] for x in s],
                                        categories=list(dict.fromkeys(new))), index=s.index)
    if is_text(s):
        u = list(dict.fromkeys(s.tolist()))
        m = dict(zip([("__na__" if pd.isna(x) else x) for x in u], fun(u)))
        return s.map(lambda x: x if pd.isna(x) else m[x])
    return s


def decode_ae_terms(adae: pd.DataFrame) -> pd.DataFrame:
    out = adae.copy()
    out.attrs = dict(adae.attrs)
    for c in [c for c in AE_TERMS if c in out.columns]:
        out[c] = recode_column(out[c], decode_ae_values)
    for c in [c for c in AE_TEXT if c in out.columns]:
        out[c] = recode_column(out[c], decode_ae_text)
    left = sorted({str(v) for c in AE_TERMS if c in out.columns for v in out[c].dropna().unique() if AE_CODE.match(str(v))})
    if left:
        warnings.warn("AE codes without a name in the dictionary (left unchanged): " + ", ".join(left), stacklevel=2)
    return out


def _paths():
    p = lambda l1, l2, l3, l4, code: ([l1, l2, l3, l4], code)  # noqa: E731
    return {
        "A": p("MUSCULO-SKELETAL SYSTEM", "ANTIINFLAMMATORY AND ANTIRHEUMATIC PRODUCTS",
               "ANTIINFLAMMATORY AND ANTIRHEUMATIC PRODUCTS, NON-STEROIDS", "PROPIONIC ACID DERIVATIVES", "M01AE"),
        "A p2": p("CARDIOVASCULAR SYSTEM", "CARDIAC THERAPY", "OTHER CARDIAC PREPARATIONS", "OTHER CARDIAC PREPARATIONS", "C01EB"),
        "B": p("CARDIOVASCULAR SYSTEM", "LIPID MODIFYING AGENTS", "LIPID MODIFYING AGENTS, PLAIN", "HMG COA REDUCTASE INHIBITORS", "C10AA"),
        "B p2": p("CARDIOVASCULAR SYSTEM", "LIPID MODIFYING AGENTS", "LIPID MODIFYING AGENTS, COMBINATIONS",
                  "COMBINATIONS OF VARIOUS LIPID MODIFYING AGENTS", "C10BA"),
        "B p3": p("CARDIOVASCULAR SYSTEM", "LIPID MODIFYING AGENTS", "LIPID MODIFYING AGENTS, COMBINATIONS",
                  "HMG COA REDUCTASE INHIBITORS, OTHER COMBINATIONS", "C10BX"),
        "C": p("ANTIINFECTIVES FOR SYSTEMIC USE", "ANTIBACTERIALS FOR SYSTEMIC USE", "BETA-LACTAM ANTIBACTERIALS, PENICILLINS",
               "PENICILLINS WITH EXTENDED SPECTRUM", "J01CA"),
        "C p2": p("ANTIINFECTIVES FOR SYSTEMIC USE", "ANTIBACTERIALS FOR SYSTEMIC USE", "BETA-LACTAM ANTIBACTERIALS, PENICILLINS",
                  "COMBINATIONS OF PENICILLINS, INCL. BETA-LACTAMASE INHIBITORS", "J01CR"),
        "C p3": p("SENSORY ORGANS", "OPHTHALMOLOGICALS", "ANTIINFECTIVES", "ANTIBIOTICS", "S01AA"),
    }


def cm_dictionary() -> dict:
    paths = _paths()
    return {
        "medication": {"medname A_1/3": "NAPROXEN", "medname A_2/3": "KETOPROFEN", "medname A_3/3": "IBUPROFEN",
                       "medname B_1/4": "ATORVASTATIN", "medname B_2/4": "ROSUVASTATIN", "medname B_3/4": "SIMVASTATIN",
                       "medname B_4/4": "PRAVASTATIN", "medname C_1/2": "AMOXICILLIN", "medname C_2/2": "AMPICILLIN"},
        "reported": {"A_1/3": "NAPROXEN 500 MG", "A_2/3": "KETOPROFEN", "A_3/3": "ADVIL", "B_1/4": "LIPITOR",
                     "B_2/4": "CRESTOR", "B_3/4": "SIMVASTATIN 20MG", "B_4/4": "PRAVACHOL", "C_1/2": "AMOXIL",
                     "C_2/2": "AMPICILLIN 500MG"},
        "class": {"medcl A": "ANTIINFLAMMATORY AGENTS (NSAIDS)", "medcl B": "LIPID MODIFYING AGENTS",
                  "medcl C": "ANTIBACTERIALS FOR SYSTEMIC USE"},
        "atc": {f"ATC{k}": {f"ATCCLAS{k} {c}": names[k - 1] for c, (names, _) in paths.items()} for k in range(1, 5)},
        "atc_code": {f"ATC{k}CD": {f"ATCCLAS{k} {c}": code[:[1, 3, 4, 5][k - 1]] for c, (_, code) in paths.items()}
                     for k in range(1, 5)},
    }


CM_CODE = re.compile(r"^(medname |medcl |ATCCLAS[1-4] )|^[A-Z]_[0-9]+/[0-9]+$")


def decode_cm_terms(adcm: pd.DataFrame) -> pd.DataFrame:
    d = cm_dictionary()
    maps = {"CMDECOD": d["medication"], "CMTRT": d["reported"], "CMCLAS": d["class"], "CMCAT": d["class"], **d["atc"], **d["atc_code"]}
    out = adcm.copy()
    out.attrs = dict(adcm.attrs)
    left = []
    for c, mp in maps.items():
        if c not in out.columns:
            continue
        out[c] = recode_column(out[c], lambda vals, mp=mp: [mp.get(v, v) if isinstance(v, str) else v for v in vals])
        left += [str(v) for v in out[c].dropna().unique() if CM_CODE.search(str(v))]
    if left:
        warnings.warn("Medication codes without a name in the dictionary (left unchanged): " + ", ".join(sorted(set(left))),
                      stacklevel=2)
    return out


def decode(datasets: dict) -> dict:
    """Every dataset with coded terms decoded (ADAE, ADCM); the others as they are."""
    out = dict(datasets)
    if "ADAE" in out and any(c in out["ADAE"].columns for c in AE_TERMS):
        out["ADAE"] = decode_ae_terms(out["ADAE"])
    if "ADCM" in out:
        out["ADCM"] = decode_cm_terms(out["ADCM"])
    return out
