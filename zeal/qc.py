# SPDX-License-Identifier: MIT
"""QC of ADSL: an independent second program, and a compare.

Double programming, as a statistical programming team does it: the same
specification (zeal/specs/adsl.json) programmed a second time, on a
different code path, and the two datasets compared value by value.

* ``qc_adsl(sdtm_dir)`` reads the SDTM CSV files with the standard library
  only (csv, datetime, decimal): no pandas, no shared helper with
  zeal/adam.py, no block, no graph. Dates are handled as ISO strings.
* ``compare(prod, qc)`` is a PROC COMPARE: subjects in one and not the other,
  variables in one and not the other, and per variable the number of values
  that differ (numbers within 1e-9), with examples.

Both implementations come from one author here: the code paths are
independent, the reading of the spec is not. An independent programmer is
still needed for the QC of a submission (report.md, "QC").
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import math
import re
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path


# SDTM as delivered is sometimes padded (" M", "ARM A ") or in lower case ("scrnfail"). The production
# pipeline tidies it (zeal.adam.tidy_sdtm, from the spec's "coded" lists); the QC program does it its own
# way, by pattern, as one would with grep: every value trimmed, and the variables whose names say they hold
# controlled terms in upper case. tests/test_adam.py checks that the pattern and the spec name the same
# variables, and that padded, lower-case SDTM gives both programs the same datasets.
TRIM = re.compile(r"^\s+|\s+$")
CODED = re.compile(
    r"^(?:SEX|RACE|ETHNIC|COUNTRY|AGEU|DTHFL|A?C?T?ARMCD|RDOMAIN|QNAM|EPOCH"
    r"|AE(?:DECOD|BODSYS|SOC|SEV|SER|REL|ACN|OUT|SCONG|SDISAB|SDTH|SHOSP|SLIFE|SMIE)"
    r"|DS(?:DECOD|CAT|SCAT)|VS(?:TESTCD|BLFL)|LB(?:TESTCD|CAT|NRIND|STAT|BLFL))$")


def _clean(name: str, value):
    if value is None:
        return value
    v = TRIM.sub("", value)
    return v.upper() if CODED.match(name) else v


def _read(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return [{k: _clean(k, v) for k, v in row.items()} for row in csv.DictReader(f)]


def _blank(x):
    return None if x is None or x == "" else x


def _iso_date(s, impute_first=False):
    """'YYYY-MM-DD[Thh:mm[:ss]]' -> 'YYYY-MM-DD'; partial dates -> first day if asked."""
    s = _blank(s)
    if s is None:
        return None, None
    d = s[:10]
    if len(d) == 10:
        return d, None
    if not impute_first:
        return None, None
    if len(d) == 7:
        return d + "-01", "D"
    if len(d) == 4:
        return d + "-01-01", "M"
    raise ValueError(s)


def _dtm(s, end=False):
    s = _blank(s)
    if s is None or len(s) < 10:
        return None, None
    if len(s) == 10:
        return s + ("T23:59:59" if end else "T00:00:00"), "H"
    if len(s) == 16:
        return s + (":59" if end else ":00"), None
    return s[:19], None


def _days(a, b):
    return (dt.date.fromisoformat(a) - dt.date.fromisoformat(b)).days


def _sday(date, ref):
    if date is None or ref is None:
        return None
    d = _days(date, ref)
    return d + 1 if d >= 0 else d


def _round1(x):
    return float(Decimal(repr(x)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def qc_adsl(sdtm_dir, age_cutoff=45, death_days=30, regions=None) -> dict[str, dict]:
    sdtm_dir = Path(sdtm_dir)
    dm = _read(sdtm_dir / "dm.csv")
    supp = _read(sdtm_dir / "suppdm.csv")
    ex = _read(sdtm_dir / "ex.csv")
    ds = _read(sdtm_dir / "ds.csv")
    ae = _read(sdtm_dir / "ae.csv")
    vs = _read(sdtm_dir / "vs.csv")
    if regions is None:
        regions = {"USA": "North America", "CAN": "North America", "BRA": "South America", "GBR": "Europe",
                   "CHE": "Europe", "CHN": "Asia", "JPN": "Asia", "PAK": "Asia", "NGA": "Africa", "RUS": "Eurasia"}

    out: dict[str, dict] = {}
    for r in dm:
        if r["ARMCD"] == "SCRNFAIL":
            continue
        s = {k: _blank(r[k]) for k in ("STUDYID", "USUBJID", "SUBJID", "SITEID", "INVID", "AGEU", "SEX", "RACE", "ETHNIC",
                                         "COUNTRY", "ARM", "ARMCD", "ACTARM", "ACTARMCD", "RFSTDTC", "RFENDTC", "RFICDTC",
                                         "DTHDTC", "DTHFL")}
        s["AGE"] = int(r["AGE"]) if r["AGE"] else None
        s["AGEGR1"] = None if s["AGE"] is None else (f"<{age_cutoff}" if s["AGE"] < age_cutoff else f">={age_cutoff}")
        s["REGION1"] = regions.get(s["COUNTRY"])
        s["TRT01P"] = s["ARM"]
        s["TRT01A"] = None if s["ACTARMCD"] in ("NOTTRT", "SCRNFAIL", "NOTASSGN", None) else s["ACTARM"]
        for q in ("STRATA1", "STRATA2", "BMRKR1", "BMRKR2"):
            s[q] = None
        out[s["USUBJID"]] = s

    for r in supp:
        s = out.get(r["USUBJID"])
        if s is not None and r["QNAM"] in ("STRATA1", "STRATA2", "BMRKR1", "BMRKR2"):
            s[r["QNAM"]] = float(r["QVAL"]) if r["QNAM"] == "BMRKR1" else _blank(r["QVAL"])

    # exposure: valid doses only
    first, last = {}, {}
    for r in ex:
        dose = float(r["EXDOSE"]) if r["EXDOSE"] else None
        if dose is None or not (dose > 0 or (dose == 0 and "PLACEBO" in r["EXTRT"].upper())):
            continue
        st = _dtm(r["EXSTDTC"])
        en = _dtm(r["EXENDTC"] or r["EXSTDTC"], end=True)
        u = r["USUBJID"]
        if st[0] and (u not in first or st[0] < first[u][0] or (st[0] == first[u][0] and first[u][1] and not st[1])):
            first[u] = st
        if en[0] and (u not in last or en[0] > last[u][0] or (en[0] == last[u][0] and not last[u][1] and en[1])):
            last[u] = en
    for u, s in out.items():
        s["TRTSDTM"], s["TRTSTMF"] = first.get(u, (None, None))
        s["TRTEDTM"], s["TRTETMF"] = last.get(u, (None, None))
        s["TRTSDT"] = s["TRTSDTM"][:10] if s["TRTSDTM"] else None
        s["TRTEDT"] = s["TRTEDTM"][:10] if s["TRTEDTM"] else None
        s["TRTDURD"] = _days(s["TRTEDT"], s["TRTSDT"]) + 1 if s["TRTSDT"] and s["TRTEDT"] else None

    # disposition: the last record (DSSEQ) of each kind
    def last_ds(pred):
        best = {}
        for r in ds:
            if pred(r):
                if r["USUBJID"] not in best or int(r["DSSEQ"]) > int(best[r["USUBJID"]]["DSSEQ"]):
                    best[r["USUBJID"]] = r
        return best
    rand = last_ds(lambda r: r["DSDECOD"] == "RANDOMIZED" and r["DSCAT"] == "PROTOCOL MILESTONE")
    eot = last_ds(lambda r: r["DSCAT"] == "DISPOSITION EVENT" and r["DSSCAT"] == "STUDY TREATMENT")
    eos = last_ds(lambda r: r["DSCAT"] == "DISPOSITION EVENT" and r["DSSCAT"] == "STUDY PARTICIPATION")
    death_ds = last_ds(lambda r: r["DSDECOD"] == "DEATH" and r["DSSCAT"] == "STUDY PARTICIPATION")
    fatal = {}
    for r in sorted((r for r in ae if r["AESDTH"] == "Y"), key=lambda r: (r["USUBJID"], r["AESTDTC"])):
        fatal[r["USUBJID"]] = r["AEDECOD"]

    for u, s in out.items():
        s["RANDDT"] = _iso_date(rand[u]["DSSTDTC"], True)[0] if u in rand else None
        s["ITTFL"] = "Y" if s["RANDDT"] else "N"
        s["SAFFL"] = "Y" if s["TRTSDT"] else "N"
        if u in eot:
            s["EOTSTT"] = "COMPLETED" if eot[u]["DSDECOD"] == "COMPLETED" else "DISCONTINUED"
            s["DCTREAS"] = None if eot[u]["DSDECOD"] == "COMPLETED" else eot[u]["DSDECOD"]
        else:
            s["EOTSTT"] = "ONGOING" if s["TRTSDT"] else None
            s["DCTREAS"] = None
        if u in eos:
            s["EOSSTT"] = "COMPLETED" if eos[u]["DSDECOD"] == "COMPLETED" else "DISCONTINUED"
            s["DCSREAS"] = None if eos[u]["DSDECOD"] == "COMPLETED" else eos[u]["DSDECOD"]
            s["EOSDT"] = _iso_date(eos[u]["DSSTDTC"], True)[0]
        else:
            s["EOSSTT"], s["DCSREAS"], s["EOSDT"] = "ONGOING", None, None
        s["EOSDY"] = _sday(s["EOSDT"], s["TRTSDT"])

        s["DTHDT"], s["DTHDTF"] = _iso_date(s["DTHDTC"], True)
        s["DTHADY"] = _sday(s["DTHDT"], s["TRTSDT"])
        if s["DTHFL"] == "Y":
            if u in fatal:
                s["DTHCAUS"], s["DTHCAT"] = fatal[u], "ADVERSE EVENT"
            else:
                term = death_ds[u]["DSTERM"] if u in death_ds else None
                if term and term.startswith("DEATH DUE TO "):
                    term = term[len("DEATH DUE TO "):]
                s["DTHCAUS"] = term
                s["DTHCAT"] = "PROGRESSIVE DISEASE" if term and "PROGRESSIVE DISEASE" in term else "OTHER"
        else:
            s["DTHCAUS"] = s["DTHCAT"] = None
        s["LDDTHELD"] = _days(s["DTHDT"], s["TRTEDT"]) if s["DTHDT"] and s["TRTEDT"] else None
        s["LDDTHGR1"] = None if s["LDDTHELD"] is None else (f"<={death_days}" if s["LDDTHELD"] <= death_days else f">{death_days}")
        s["HEIGHTBL"] = s["WEIGHTBL"] = None

    for r in vs:
        s = out.get(r["USUBJID"])
        if s is not None and r["VSBLFL"] == "Y" and r["VSTESTCD"] in ("HEIGHT", "WEIGHT"):
            s[r["VSTESTCD"] + "BL"] = float(r["VSSTRESN"])
    for s in out.values():
        h, w = s["HEIGHTBL"], s["WEIGHTBL"]
        s["BMIBL"] = _round1(w / (h / 100) ** 2) if h and w else None
    return out


# ---- ADAE ---------------------------------------------------------------------------------------


def _month_end(y, m):
    nxt = dt.date(y + (m == 12), m % 12 + 1, 1)
    return (nxt - dt.timedelta(days=1)).isoformat()


def qc_adae(sdtm_dir, adsl_rows: dict[str, dict], window=30) -> dict[str, dict]:
    """ADAE, second program: keyed 'USUBJID|AESEQ'. `adsl_rows`: QC's own ADSL
    (qc_adsl()), so the two ADAEs share no code at all."""
    ae = _read(Path(sdtm_dir) / "ae.csv")
    carry = ["SUBJID", "SITEID", "AGE", "AGEGR1", "SEX", "RACE", "ETHNIC", "COUNTRY", "REGION1", "ARM", "ARMCD", "ACTARM",
             "ACTARMCD", "TRT01P", "TRT01A", "TRTSDTM", "TRTSDT", "TRTEDT", "SAFFL", "ITTFL", "STRATA1", "STRATA2",
             "BMRKR1", "BMRKR2"]
    smq = [("SMQ01", "Severe cutaneous adverse reactions (SMQ)", "BROAD", {"RASH", "PRURITUS"}),
           ("SMQ02", "Drug related hepatic disorders (SMQ)", "NARROW", {"ALANINE AMINOTRANSFERASE INCREASED"})]
    cq = ("CQ01", "Infections (CQ)", {"PNEUMONIA", "URINARY TRACT INFECTION", "SEPSIS"})
    out = {}
    for r in ae:
        s = {k: _blank(v) for k, v in r.items() if k not in ("DOMAIN",)}
        s["AESEQ"] = int(r["AESEQ"])
        sl = adsl_rows.get(r["USUBJID"], {})
        for c in carry:
            s[c] = sl.get(c)
        s["TRTP"], s["TRTA"] = s["TRT01P"], s["TRT01A"]
        trt = s["TRTSDT"]
        st = _blank(r["AESTDTC"])
        if st is None:
            s["ASTDT"] = s["ASTDTF"] = None
        elif len(st) >= 10:
            s["ASTDT"], s["ASTDTF"] = st[:10], None
        else:
            imp = st + "-01" if len(st) == 7 else st + "-01-01"
            s["ASTDTF"] = "D" if len(st) == 7 else "M"
            # the first dose, if in the same month (year) and later
            if trt and trt[:len(st)] == st and trt > imp:
                imp = trt
            s["ASTDT"] = imp
        en = _blank(r["AEENDTC"])
        if en is None:
            s["AENDT"] = s["AENDTF"] = None
        elif len(en) >= 10:
            s["AENDT"], s["AENDTF"] = en[:10], None
        elif len(en) == 7:
            s["AENDT"], s["AENDTF"] = _month_end(int(en[:4]), int(en[5:7])), "D"
        else:
            s["AENDT"], s["AENDTF"] = en[:4] + "-12-31", "M"
        s["ASTDY"] = _sday(s["ASTDT"], trt)
        s["AENDY"] = _sday(s["AENDT"], trt)
        s["ADURN"] = _days(s["AENDT"], s["ASTDT"]) + 1 if s["AENDT"] and s["ASTDT"] else None
        s["ADURU"] = "DAYS" if s["ADURN"] is not None else None
        te = bool(s["ASTDT"] and trt and s["TRTEDT"] and trt <= s["ASTDT"]
                  and _days(s["ASTDT"], s["TRTEDT"]) <= window)
        s["TRTEMFL"] = "Y" if te else None
        s["ANL01FL"] = s["TRTEMFL"]
        for pfx, name, scope, terms in smq:
            hit = r["AEDECOD"] in terms
            s[pfx + "NAM"], s[pfx + "SC"] = (name, scope) if hit else (None, None)
        s["CQ01NAM"] = cq[1] if r["AEDECOD"] in cq[2] else None
        out[f"{r['USUBJID']}|{s['AESEQ']}"] = s
    # first occurrences among TEAEs, by start then AESEQ
    teae = sorted((s for s in out.values() if s["TRTEMFL"] == "Y"), key=lambda s: (s["USUBJID"], s["ASTDT"] or "9999", s["AESEQ"]))
    for s in out.values():
        s["AOCCFL"] = s["AOCCSFL"] = s["AOCCPFL"] = None
    seen = {"AOCCFL": set(), "AOCCSFL": set(), "AOCCPFL": set()}
    for s in teae:
        for flag, key in (("AOCCFL", (s["USUBJID"],)), ("AOCCSFL", (s["USUBJID"], s["AEBODSYS"])),
                          ("AOCCPFL", (s["USUBJID"], s["AEBODSYS"], s["AEDECOD"]))):
            if key not in seen[flag]:
                seen[flag].add(key)
                s[flag] = "Y"
    return out


# ---- ADLB ---------------------------------------------------------------------------------------

LB_TARGETS = (("WEEK 4", 29), ("WEEK 8", 57), ("WEEK 12", 85), ("WEEK 24", 169), ("WEEK 36", 253), ("WEEK 48", 337))


def _fnum(x):
    x = _blank(x)
    return None if x is None else float(x)


def _visit_of(ady, baseline, targets=LB_TARGETS):
    """(AVISIT, AVISITN, AWTARGET) of a record: BASELINE for the baseline record, SCREENING for others up to day 1;
    a window per visit, its edges half way (rounded down) between two target days; the last window as wide on its
    right as on its left."""
    if baseline:
        return "BASELINE", 0.0, 1
    if ady is None:
        return None, None, None
    if ady <= 1:
        return "SCREENING", -1.0, None
    tg = sorted(targets, key=lambda kv: kv[1])
    for i, (name, day) in enumerate(tg):
        left = 2 if i == 0 else (tg[i - 1][1] + day) // 2 + 1
        if i + 1 < len(tg):
            right = (day + tg[i + 1][1]) // 2
        else:
            right = day + (day - (tg[i - 1][1] if i else 1)) // 2
        if left <= ady <= right:
            return name, float(i + 1), day
    return None, None, None


def _ctcae(paramcd, aval, lo, hi):
    if aval is None:
        return None
    if paramcd in ("ALT", "CREAT"):
        if not hi:
            return None
        x = aval / hi
        steps = (1.0, 3.0, 5.0, 20.0) if paramcd == "ALT" else (1.0, 1.5, 3.0, 6.0)
        g = 0
        for s in steps:
            if x > s:
                g += 1
        return str(g)
    if paramcd == "HGB":
        if lo is None:
            return None
        if aval >= lo:
            return "0"
        if aval < 80:
            return "3"
        return "2" if aval < 100 else "1"
    return None


def qc_adlb(sdtm_dir, adsl_rows: dict[str, dict], window=30) -> dict[str, dict]:
    """ADLB, second program: keyed 'USUBJID|PARAMCD|LBSEQ'. `adsl_rows`: QC's own ADSL (qc_adsl())."""
    lb = _read(Path(sdtm_dir) / "lb.csv")
    carry = ["SUBJID", "SITEID", "AGE", "AGEGR1", "SEX", "RACE", "COUNTRY", "ARM", "ARMCD", "ACTARM", "ACTARMCD",
             "TRT01P", "TRT01A", "TRTSDT", "TRTEDT", "SAFFL", "ITTFL"]
    out = {}
    for r in lb:
        s = {k: _blank(r[k]) for k in ("STUDYID", "USUBJID", "LBTESTCD", "LBTEST", "LBCAT", "LBORRES", "LBORRESU",
                                         "LBSTRESC", "LBSTRESU", "LBNRIND", "LBSTAT", "LBBLFL", "VISIT", "LBDTC")}
        s["LBSEQ"] = int(r["LBSEQ"])
        for k in ("LBSTRESN", "LBSTNRLO", "LBSTNRHI", "VISITNUM"):
            s[k] = _fnum(r[k])
        sl = adsl_rows.get(s["USUBJID"], {})
        for c in carry:
            s[c] = sl.get(c)
        s["TRTP"], s["TRTA"] = s["TRT01P"], s["TRT01A"]
        s["PARAMCD"], s["PARCAT1"] = s["LBTESTCD"], s["LBCAT"]
        s["PARAM"] = f"{s['LBTEST']} ({s['LBSTRESU']})" if s["LBSTRESU"] else s["LBTEST"]
        s["AVAL"], s["AVALC"], s["AVALU"] = s["LBSTRESN"], s["LBSTRESC"], s["LBSTRESU"]
        s["ANRLO"], s["ANRHI"] = s["LBSTNRLO"], s["LBSTNRHI"]
        s["ADT"] = s["LBDTC"][:10] if s["LBDTC"] and len(s["LBDTC"]) >= 10 else None
        s["ADY"] = _sday(s["ADT"], s["TRTSDT"])
        on = bool(s["ADT"] and s["TRTSDT"] and s["TRTEDT"] and s["TRTSDT"] <= s["ADT"]
                  and _days(s["ADT"], s["TRTEDT"]) <= window)
        s["ONTRTFL"] = "Y" if on else None
        v = s["AVAL"]
        if v is None:
            s["ANRIND"] = s["LBNRIND"]
        elif s["ANRLO"] is not None and v < s["ANRLO"]:
            s["ANRIND"] = "LOW"
        elif s["ANRHI"] is not None and v > s["ANRHI"]:
            s["ANRIND"] = "HIGH"
        else:
            s["ANRIND"] = "NORMAL"
        s["ATOXGR"] = _ctcae(s["PARAMCD"], v, s["ANRLO"], s["ANRHI"])
        s["ABLFL"] = s["ANL01FL"] = None
        out[f"{s['USUBJID']}|{s['PARAMCD']}|{s['LBSEQ']}"] = s
    # baseline: the last value on or before the first dose
    best = {}
    for k, s in out.items():
        if s["AVAL"] is None or not s["ADT"] or not s["TRTSDT"] or s["ADT"] > s["TRTSDT"]:
            continue
        g = (s["USUBJID"], s["PARAMCD"])
        rank = (s["ADT"], s["VISITNUM"] if s["VISITNUM"] is not None else -1e9, s["LBSEQ"])
        if g not in best or rank > best[g][0]:
            best[g] = (rank, k)
    for g, (_, k) in best.items():
        out[k]["ABLFL"] = "Y"
        out[k]["ANL01FL"] = "Y"
    for s in out.values():
        s["AVISIT"], s["AVISITN"], s["AWTARGET"] = _visit_of(s["ADY"], s["ABLFL"] == "Y")
    # the analysis record of each post-baseline visit: nearest the target day, the later on a tie
    pick = {}
    for k, s in out.items():
        if not (s["AVISITN"] and s["AVISITN"] > 0 and s["AVAL"] is not None and s["ONTRTFL"] == "Y" and s["ADY"] is not None):
            continue
        g = (s["USUBJID"], s["PARAMCD"], s["AVISITN"])
        rank = (-abs(s["ADY"] - s["AWTARGET"]), s["ADY"], s["LBSEQ"])
        if g not in pick or rank > pick[g][0]:
            pick[g] = (rank, k)
    for _, k in pick.values():
        out[k]["ANL01FL"] = "Y"
    base = {(out[k]["USUBJID"], out[k]["PARAMCD"]): out[k] for _, k in best.values()}
    for s in out.values():
        b = base.get((s["USUBJID"], s["PARAMCD"]))
        s["BASE"] = b["AVAL"] if b else None
        s["BNRIND"] = b["ANRIND"] if b else None
        s["BTOXGR"] = b["ATOXGR"] if b else None
        post = bool(s["AVISITN"] and s["AVISITN"] > 0)
        s["CHG"] = s["AVAL"] - s["BASE"] if post and s["AVAL"] is not None and s["BASE"] is not None else None
        s["PCHG"] = s["CHG"] / s["BASE"] * 100 if s["CHG"] is not None and s["BASE"] else None
    return out


# ---- compare ----------------------------------------------------------------------------------


def normalize_prod(df, spec: dict, key=("USUBJID",)) -> dict[str, dict]:
    """The production ADSL (pandas) in QC's representation: ISO strings for
    dates, int / float / str, None for missing."""
    import pandas as pd

    types = {v["name"]: v["type"] for v in spec["variables"]}
    rows = {}
    for rec in df.to_dict("records"):
        o = {}
        for k, v in rec.items():
            if v is None or (not isinstance(v, str) and pd.isna(v)):
                o[k] = None
            elif types.get(k) == "date":
                o[k] = pd.Timestamp(v).strftime("%Y-%m-%d")
            elif types.get(k) == "datetime":
                o[k] = pd.Timestamp(v).strftime("%Y-%m-%dT%H:%M:%S")
            elif types.get(k) == "integer":
                o[k] = int(v)
            elif types.get(k) == "float":
                o[k] = float(v)
            else:
                o[k] = v
        rows["|".join(str(o[k]) for k in key)] = o
    return rows


def _same(a, b, tol=1e-9):
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, float) or isinstance(b, float):
        try:
            return math.isclose(float(a), float(b), rel_tol=0, abs_tol=tol)
        except (TypeError, ValueError):
            return False
    return a == b


def compare(prod: dict[str, dict], qc: dict[str, dict], variables: list[str]) -> dict:
    only_prod = sorted(set(prod) - set(qc))
    only_qc = sorted(set(qc) - set(prod))
    both = sorted(set(prod) & set(qc))
    pv = set().union(*(r.keys() for r in prod.values())) if prod else set()
    qv = set().union(*(r.keys() for r in qc.values())) if qc else set()
    by_var = {}
    for v in variables:
        if v not in pv or v not in qv:
            by_var[v] = {"status": "missing in " + ("production" if v not in pv else "QC")}
            continue
        diffs = [(u, prod[u].get(v), qc[u].get(v)) for u in both if not _same(prod[u].get(v), qc[u].get(v))]
        by_var[v] = {"status": "equal" if not diffs else "different", "n_diff": len(diffs),
                     "examples": [{"USUBJID": u, "prod": a, "qc": b} for u, a, b in diffs[:5]]}
    n_bad = sum(1 for x in by_var.values() if x["status"] != "equal")
    return {"subjects": {"production": len(prod), "qc": len(qc), "both": len(both),
                         "only_production": only_prod[:10], "only_qc": only_qc[:10]},
            "variables": {"compared": len(variables), "equal": len(variables) - n_bad, "unequal": n_bad},
            "values_compared": len(both) * len(variables),
            "by_variable": by_var,
            "verdict": "PASS" if n_bad == 0 and not only_prod and not only_qc else "FAIL"}


def compare_report(result: dict) -> str:
    s = result["subjects"]
    lines = [f"QC compare: {result['verdict']}",
             f"  records   production {s['production']}, QC {s['qc']}, in both {s['both']}",
             f"  variables {result['variables']['equal']} of {result['variables']['compared']} equal; "
             f"{result['values_compared']:,} values compared"]
    for v, r in result["by_variable"].items():
        if r["status"] != "equal":
            lines.append(f"  {v}: {r['status']} {r.get('n_diff', '')} " + json.dumps(r.get("examples", [])[:2], default=str))
    return "\n".join(lines)
