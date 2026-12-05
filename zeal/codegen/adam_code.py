# SPDX-License-Identifier: MIT
"""Zeal's ADaM blocks written as R (dplyr / tidyr) and as SAS (DATA steps,
PROC SORT / TRANSPOSE / SQL): the "R" and "SAS" cards of the code deck for
an ADaM pipeline, for double programming and review.

Each block's translation follows the rules of its Python implementation
(zeal/adam.py, zeal/adae.py): the same records, imputations and flags. The
R code defines its few date helpers once (ISO 8601 with time imputation,
partial dates, study days); the SAS code uses the same rules with
INPUT() informats and macro-free DATA steps, so both read top to bottom.

    r_code(graph)    the pipeline as R
    sas_code(graph)  the pipeline as SAS
"""
from __future__ import annotations

import json

from .. import rlit
from ..graph import match_args, nodes_by_id, topo_order
from ..registry import zeal_blocks

R_HELPERS = r'''# ISO 8601 --DTC values: a date-time (a missing time: 00:00:00 at the start,
# 23:59:59 at the end, flag "H"); a partial date imputed to the first day
# (flag "D": day, "M": month and day); the study day has no day 0
zeal_dtm <- function(dtc, time = c("first", "last")) {
  time <- match.arg(time)
  dtc <- dplyr::na_if(trimws(dtc), "")
  full <- nchar(dtc) >= 16
  filler <- if (time == "first") "T00:00:00" else "T23:59:59"
  txt <- ifelse(full, ifelse(nchar(dtc) == 16, paste0(dtc, if (time == "first") ":00" else ":59"), dtc),
                ifelse(nchar(dtc) == 10, paste0(dtc, filler), NA_character_))
  as.POSIXct(txt, format = "%Y-%m-%dT%H:%M:%S", tz = "UTC")
}
zeal_tmf <- function(dtc) ifelse(!is.na(dtc) & nchar(trimws(dtc)) == 10, "H", NA_character_)
zeal_date <- function(dtc) {
  dtc <- dplyr::na_if(trimws(dtc), "")
  txt <- ifelse(nchar(dtc) >= 10, substr(dtc, 1, 10), ifelse(nchar(dtc) == 7, paste0(dtc, "-01"),
                ifelse(nchar(dtc) == 4, paste0(dtc, "-01-01"), NA_character_)))
  as.Date(txt)
}
zeal_dtf <- function(dtc) dplyr::case_when(nchar(trimws(dtc)) == 7 ~ "D", nchar(trimws(dtc)) == 4 ~ "M")
zeal_study_day <- function(date, ref) {
  d <- as.numeric(as.Date(date) - as.Date(ref))
  ifelse(d >= 0, d + 1, d)
}
'''

SAS_HELPERS = """/* ISO 8601 --DTC values, as Zeal reads them: a missing time is 00:00:00 at
   the start, 23:59:59 at the end (flag H); a partial date is imputed to the
   first day (flag D: day, M: month and day); the study day has no day 0. */
"""


def _lit(n, b):
    """The block's arguments as Python values (and wires as node ids)."""
    out = {}
    try:
        m = match_args(n, b.params)
    except ValueError:
        m = {}
    for f, a in m.items():
        if a.get("ref"):
            out[f] = ("ref", a["ref"])
        elif "value" in a:
            try:
                out[f] = rlit.to_python(rlit.read(a["value"]))
            except rlit.RLiteralError:
                out[f] = ("code", a["value"])
    return out


def _rvec(v):
    if isinstance(v, str):
        return json.dumps(v)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return repr(v)
    if isinstance(v, (list, tuple)):
        return "c(" + ", ".join(_rvec(x) for x in v) + ")" if len(v) != 1 else _rvec(v[0])
    if isinstance(v, dict):
        return "c(" + ", ".join(f"{k} = {_rvec(x)}" for k, x in v.items()) + ")"
    if v is True:
        return "TRUE"
    if v is False:
        return "FALSE"
    return "NULL"


def _svec(v):
    vals = v if isinstance(v, (list, tuple)) else [v]
    return " ".join(json.dumps(str(x)) for x in vals)


# -- R --------------------------------------------------------------------------------------------------
def r_block(fn, a, inp, refs):
    """One block as R: (statement, helpers used). inp: the input variable; refs: arg -> variable."""
    g = lambda k, d=None: a.get(k, d)  # noqa: E731
    if fn == "adam.adsl_from_dm":
        keep = ", ".join(["STUDYID", "USUBJID", "SUBJID", "SITEID", "INVID", "AGE", "AGEU", "SEX", "RACE", "ETHNIC",
                          "COUNTRY", "ARM", "ARMCD", "ACTARM", "ACTARMCD", "RFSTDTC", "RFENDTC", "RFICDTC", "DTHDTC", "DTHFL"])
        flt = "" if g("screen_failures") else '  filter(ARMCD != "SCRNFAIL") %>%\n'
        return (f"{{out}} <- {inp} %>%\n{flt}  select({keep}) %>%\n"
                "  mutate(across(where(is.character), ~ na_if(trimws(.x), \"\")), AGE = as.integer(AGE))"), False
    if fn == "adam.merge_supp":
        q = g("qnams", ["STRATA1", "STRATA2", "BMRKR1", "BMRKR2"])
        q = [q] if isinstance(q, str) else list(q)
        num = g("numeric", ["BMRKR1"]) or []
        num = [num] if isinstance(num, str) else list(num)
        supp = refs.get("supp", "SUPPDM")
        conv = f",\n    across(all_of({_rvec(num)}), as.numeric)" if num else ""
        return (f"supp_wide <- {supp} %>%\n  filter(QNAM %in% {_rvec(q)}) %>%\n"
                "  select(USUBJID, QNAM, QVAL) %>%\n  pivot_wider(names_from = QNAM, values_from = QVAL) %>%\n"
                f"  mutate(across(-USUBJID, ~ na_if(trimws(.x), \"\")){conv})\n"
                f"{{out}} <- {inp} %>%\n  select(-any_of({_rvec(q)})) %>%\n  left_join(supp_wide, by = \"USUBJID\")"), False
    if fn == "adam.derive_trt_vars":
        return (f"{{out}} <- {inp} %>%\n  mutate(\n    TRT01P = ARM,\n"
                "    TRT01A = if_else(is.na(ACTARMCD) | ACTARMCD %in% c(\"NOTTRT\", \"SCRNFAIL\", \"NOTASSGN\"), NA_character_, ACTARM)\n  )"), False
    if fn == "adam.derive_trt_dates":
        ex = refs.get("ex", "EX")
        return (f"# valid doses: a dose above 0, or placebo\nex_trt <- {ex} %>%\n"
                "  filter(EXDOSE > 0 | (EXDOSE == 0 & grepl(\"PLACEBO\", toupper(EXTRT)))) %>%\n"
                "  mutate(\n    start = zeal_dtm(EXSTDTC, \"first\"), start_tmf = zeal_tmf(EXSTDTC),\n"
                "    end_dtc = coalesce(na_if(trimws(EXENDTC), \"\"), EXSTDTC),\n"
                "    end = zeal_dtm(end_dtc, \"last\"), end_tmf = zeal_tmf(end_dtc)\n  ) %>%\n"
                "  group_by(USUBJID) %>%\n  summarise(\n"
                "    TRTSDTM = min(start, na.rm = TRUE), TRTSTMF = start_tmf[which.min(start)],\n"
                "    TRTEDTM = max(end, na.rm = TRUE), TRTETMF = end_tmf[which.max(end)],\n    .groups = \"drop\"\n  ) %>%\n"
                "  mutate(TRTSDT = as.Date(TRTSDTM), TRTEDT = as.Date(TRTEDTM), TRTDURD = as.integer(TRTEDT - TRTSDT) + 1L)\n"
                f"{{out}} <- {inp} %>%\n  select(-any_of(c(\"TRTSDTM\", \"TRTSTMF\", \"TRTSDT\", \"TRTEDTM\", \"TRTETMF\", \"TRTEDT\", \"TRTDURD\"))) %>%\n"
                "  left_join(ex_trt, by = \"USUBJID\")"), True
    if fn == "adam.derive_pop_flags":
        ds = refs.get("ds", "DS")
        return (f"rand <- {ds} %>%\n  filter(DSDECOD == \"RANDOMIZED\", DSCAT == \"PROTOCOL MILESTONE\") %>%\n"
                "  arrange(USUBJID, DSSEQ) %>%\n  group_by(USUBJID) %>%\n  slice_tail(n = 1) %>%\n  ungroup() %>%\n"
                "  transmute(USUBJID, RANDDT = zeal_date(DSSTDTC))\n"
                f"{{out}} <- {inp} %>%\n  select(-any_of(\"RANDDT\")) %>%\n  left_join(rand, by = \"USUBJID\") %>%\n"
                "  mutate(ITTFL = if_else(!is.na(RANDDT), \"Y\", \"N\"), SAFFL = if_else(!is.na(TRTSDT), \"Y\", \"N\"))"), True
    if fn == "adam.derive_disposition":
        ds = refs.get("ds", "DS")
        return (f"last_ds <- function(scat) {ds} %>%\n"
                "  filter(DSCAT == \"DISPOSITION EVENT\", DSSCAT == scat) %>%\n"
                "  arrange(USUBJID, DSSEQ) %>%\n  group_by(USUBJID) %>%\n  slice_tail(n = 1) %>%\n  ungroup()\n"
                "eot <- last_ds(\"STUDY TREATMENT\") %>%\n"
                "  transmute(USUBJID, EOTSTT = if_else(DSDECOD == \"COMPLETED\", \"COMPLETED\", \"DISCONTINUED\"),\n"
                "            DCTREAS = if_else(DSDECOD == \"COMPLETED\", NA_character_, DSDECOD))\n"
                "eos <- last_ds(\"STUDY PARTICIPATION\") %>%\n"
                "  transmute(USUBJID, EOSSTT = if_else(DSDECOD == \"COMPLETED\", \"COMPLETED\", \"DISCONTINUED\"),\n"
                "            DCSREAS = if_else(DSDECOD == \"COMPLETED\", NA_character_, DSDECOD), EOSDT = zeal_date(DSSTDTC))\n"
                f"{{out}} <- {inp} %>%\n  select(-any_of(c(\"EOTSTT\", \"DCTREAS\", \"EOSSTT\", \"EOSDT\", \"EOSDY\", \"DCSREAS\"))) %>%\n"
                "  left_join(eot, by = \"USUBJID\") %>%\n  left_join(eos, by = \"USUBJID\") %>%\n  mutate(\n"
                "    EOTSTT = coalesce(EOTSTT, if_else(!is.na(TRTSDT), \"ONGOING\", NA_character_)),\n"
                "    EOSSTT = coalesce(EOSSTT, \"ONGOING\"),\n    EOSDY = zeal_study_day(EOSDT, TRTSDT)\n  )"), True
    if fn == "adam.derive_death":
        ae, ds = refs.get("ae", "AE"), refs.get("ds", "DS")
        days = g("days", 30)
        return (f"fatal <- {ae} %>%\n  filter(AESDTH == \"Y\") %>%\n  arrange(USUBJID, AESTDTC) %>%\n"
                "  group_by(USUBJID) %>%\n  slice_tail(n = 1) %>%\n  ungroup() %>%\n  transmute(USUBJID, AE_CAUSE = AEDECOD)\n"
                f"ds_death <- {ds} %>%\n  filter(DSDECOD == \"DEATH\", DSSCAT == \"STUDY PARTICIPATION\") %>%\n"
                "  arrange(USUBJID, DSSEQ) %>%\n  group_by(USUBJID) %>%\n  slice_tail(n = 1) %>%\n  ungroup() %>%\n"
                "  transmute(USUBJID, DS_CAUSE = sub(\"^DEATH DUE TO \", \"\", DSTERM))\n"
                f"{{out}} <- {inp} %>%\n  left_join(fatal, by = \"USUBJID\") %>%\n  left_join(ds_death, by = \"USUBJID\") %>%\n"
                "  mutate(\n    DTHDT = zeal_date(DTHDTC), DTHDTF = zeal_dtf(DTHDTC),\n"
                "    DTHADY = zeal_study_day(DTHDT, TRTSDT),\n"
                "    DTHCAUS = if_else(DTHFL %in% \"Y\", coalesce(AE_CAUSE, DS_CAUSE), NA_character_),\n"
                "    DTHCAT = case_when(\n      !(DTHFL %in% \"Y\") ~ NA_character_,\n      !is.na(AE_CAUSE) ~ \"ADVERSE EVENT\",\n"
                "      grepl(\"PROGRESSIVE DISEASE\", DS_CAUSE) ~ \"PROGRESSIVE DISEASE\",\n      TRUE ~ \"OTHER\"\n    ),\n"
                "    LDDTHELD = as.integer(DTHDT - TRTEDT),\n"
                f"    LDDTHGR1 = case_when(is.na(LDDTHELD) ~ NA_character_, LDDTHELD <= {days} ~ \"<={days}\", TRUE ~ \">{days}\")\n"
                "  ) %>%\n  select(-AE_CAUSE, -DS_CAUSE)"), True
    if fn == "adam.derive_baseline_vitals":
        vs = refs.get("vs", "VS")
        return (f"vs_bl <- {vs} %>%\n  filter(VSBLFL == \"Y\", VSTESTCD %in% c(\"HEIGHT\", \"WEIGHT\")) %>%\n"
                "  select(USUBJID, VSTESTCD, VSSTRESN) %>%\n  pivot_wider(names_from = VSTESTCD, values_from = VSSTRESN) %>%\n"
                "  transmute(USUBJID, HEIGHTBL = HEIGHT, WEIGHTBL = WEIGHT,\n"
                "            # rounded half away from zero, as Zeal and SAS round\n"
                "            BMIBL = sign(WEIGHTBL / (HEIGHTBL / 100)^2) * floor(abs(WEIGHTBL / (HEIGHTBL / 100)^2) * 10 + 0.5) / 10)\n"
                f"{{out}} <- {inp} %>%\n  select(-any_of(c(\"HEIGHTBL\", \"WEIGHTBL\", \"BMIBL\"))) %>%\n  left_join(vs_bl, by = \"USUBJID\")"), False
    if fn == "adam.derive_age_group":
        c = g("cutoffs", 45)
        cuts = sorted([c] if isinstance(c, (int, float)) else list(c))
        from ..adam import age_group_labels
        labels = age_group_labels(cuts)
        return (f"{{out}} <- {inp} %>%\n  mutate(AGEGR1 = as.character(cut(AGE, breaks = c(-Inf, {', '.join(str(x) for x in cuts)}, Inf),\n"
                f"                                      right = FALSE, labels = {_rvec(labels)})))"), False
    if fn == "adam.derive_region":
        from ..adam import REGIONS
        mp = g("mapping") or REGIONS
        pairs = ",\n    ".join(f"COUNTRY == {json.dumps(k)} ~ {json.dumps(v)}" for k, v in mp.items())
        return f"{{out}} <- {inp} %>%\n  mutate(REGION1 = case_when(\n    {pairs}\n  ))", False
    if fn == "adam.finalize":
        ds = g("dataset", "ADSL")
        from ..adam import spec_of
        spec = spec_of(str(ds).lower())
        names = [v["name"] for v in spec["variables"]]
        lines = ",\n    ".join(", ".join(names[i:i + 8]) for i in range(0, len(names), 8))
        keys = ", ".join(spec["keys"])
        return (f"# {ds}: the variables of the specification, in its order, one record per {keys}\n"
                f"{{out}} <- {inp} %>%\n  select(\n    {lines}\n  ) %>%\n  arrange({keys})\n"
                f"stopifnot(!anyDuplicated({{out}}[{_rvec(spec['keys'])}]))"), False
    if fn == "adam.adae_from_ae":
        from ..adae import AE_KEEP
        return (f"{{out}} <- {inp} %>%\n  select({', '.join(AE_KEEP)}) %>%\n"
                "  mutate(across(where(is.character), ~ na_if(trimws(.x), \"\")), AESEQ = as.integer(AESEQ))"), False
    if fn == "adam.merge_adsl":
        from ..adae import ADSL_CARRY
        v = g("vars", list(ADSL_CARRY))
        v = [v] if isinstance(v, str) else list(v)
        adsl = refs.get("adsl", "adsl")
        return (f"{{out}} <- {inp} %>%\n  select(-any_of({_rvec(v)})) %>%\n"
                f"  left_join(select({adsl}, USUBJID, all_of({_rvec(v)})), by = \"USUBJID\", relationship = \"many-to-one\")"), False
    if fn == "adam.derive_trt_period":
        return f"{{out}} <- {inp} %>%\n  mutate(TRTP = TRT01P, TRTA = TRT01A)", False
    if fn == "adam.derive_ae_dates":
        return (f"{{out}} <- {inp} %>%\n  mutate(\n"
                "    ASTDTF = zeal_dtf(AESTDTC),\n"
                "    ASTDT = zeal_date(AESTDTC),\n"
                "    # a partial start in the month (year) of the first dose, before it: the first dose\n"
                "    ASTDT = if_else(!is.na(ASTDTF) & !is.na(TRTSDT) & TRTSDT > ASTDT &\n"
                "                      format(TRTSDT, if_else(ASTDTF == \"D\", \"%Y-%m\", \"%Y\")) == format(ASTDT, if_else(ASTDTF == \"D\", \"%Y-%m\", \"%Y\")),\n"
                "                    as.Date(TRTSDT), ASTDT),\n"
                "    AENDTF = zeal_dtf(AEENDTC),\n"
                "    # a partial end: the last day of the month (year)\n"
                "    AENDT = case_when(\n      AENDTF == \"D\" ~ lubridate::ceiling_date(zeal_date(AEENDTC), \"month\") - 1,\n"
                "      AENDTF == \"M\" ~ as.Date(paste0(substr(AEENDTC, 1, 4), \"-12-31\")),\n      TRUE ~ zeal_date(AEENDTC)\n    ),\n"
                "    ASTDY = zeal_study_day(ASTDT, TRTSDT), AENDY = zeal_study_day(AENDT, TRTSDT),\n"
                "    ADURN = as.integer(AENDT - ASTDT) + 1L, ADURU = if_else(is.na(ADURN), NA_character_, \"DAYS\")\n  )"), True
    if fn == "adam.derive_trtemfl":
        w = g("window", 30)
        return (f"{{out}} <- {inp} %>%\n  mutate(TRTEMFL = if_else(!is.na(ASTDT) & !is.na(TRTSDT) & ASTDT >= TRTSDT &\n"
                f"                             ASTDT <= as.Date(TRTEDT) + {w}, \"Y\", NA_character_))"), False
    if fn == "adam.derive_anl01fl":
        f = g("flag", "TRTEMFL")
        return f"{{out}} <- {inp} %>%\n  mutate(ANL01FL = if_else({f} %in% \"Y\", \"Y\", NA_character_))", False
    if fn == "adam.derive_occurrence":
        return (f"first_of <- function(d, ...) {{\n  te <- d %>% mutate(.row = row_number()) %>% filter(TRTEMFL %in% \"Y\") %>%\n"
                "    arrange(USUBJID, ASTDT, AESEQ)\n  te$.row[!duplicated(select(te, ...))]\n}\n"
                f"{{out}} <- {inp} %>%\n  mutate(\n"
                "    AOCCFL = if_else(row_number() %in% first_of(pick(everything()), USUBJID), \"Y\", NA_character_),\n"
                "    AOCCSFL = if_else(row_number() %in% first_of(pick(everything()), USUBJID, AEBODSYS), \"Y\", NA_character_),\n"
                "    AOCCPFL = if_else(row_number() %in% first_of(pick(everything()), USUBJID, AEBODSYS, AEDECOD), \"Y\", NA_character_)\n  )"), False
    if fn in ("adam.derive_smq", "adam.derive_cq"):
        from ..adae import CQ01, SMQ01
        default = SMQ01 if fn == "adam.derive_smq" else CQ01
        p = g("prefix", "SMQ01" if fn == "adam.derive_smq" else "CQ01")
        name = g("name", default["name"])
        terms = g("terms", default["terms"])
        terms = [terms] if isinstance(terms, str) else list(terms)
        sc = f",\n    {p}SC = if_else(AEDECOD %in% {_rvec(terms)}, {json.dumps(g('scope', 'BROAD'))}, NA_character_)" if fn == "adam.derive_smq" else ""
        return (f"{{out}} <- {inp} %>%\n  mutate(\n    {p}NAM = if_else(AEDECOD %in% {_rvec(terms)}, {json.dumps(name)}, NA_character_){sc}\n  )"), False
    if fn == "adam.adlb_from_lb":
        from ..adlb import LB_KEEP
        return (f"{{out}} <- {inp} %>%\n  select({', '.join(LB_KEEP)}) %>%\n"
                "  mutate(across(where(is.character), ~ na_if(trimws(.x), \"\")),\n"
                "         across(c(LBTESTCD, LBCAT, LBNRIND, LBSTAT, LBBLFL), toupper),\n"
                "         LBSEQ = as.integer(LBSEQ), across(c(LBSTRESN, LBSTNRLO, LBSTNRHI, VISITNUM), as.numeric))"), False
    if fn == "adam.derive_param":
        return (f"{{out}} <- {inp} %>%\n  mutate(\n    PARAMCD = LBTESTCD,\n"
                "    PARAM = if_else(is.na(LBSTRESU), LBTEST, paste0(LBTEST, \" (\", LBSTRESU, \")\")),\n"
                "    PARCAT1 = LBCAT, AVAL = LBSTRESN, AVALC = LBSTRESC, AVALU = LBSTRESU,\n"
                "    ANRLO = LBSTNRLO, ANRHI = LBSTNRHI\n  )"), False
    if fn == "adam.derive_lb_dates":
        return (f"{{out}} <- {inp} %>%\n  mutate(\n    ADT = as.Date(if_else(nchar(LBDTC) >= 10, substr(LBDTC, 1, 10), NA_character_)),\n"
                "    ADY = zeal_study_day(ADT, TRTSDT)\n  )"), True
    if fn == "adam.derive_avisit":
        from ..adlb import VISIT_TARGETS, _windows
        tg = g("targets", VISIT_TARGETS) or VISIT_TARGETS
        wins = _windows(tg)
        vis = "".join(f"      ADY >= {lo} & ADY <= {hi} ~ {json.dumps(name)},\n" for name, _, lo, hi in wins)
        num = "".join(f"      AVISIT == {json.dumps(name)} ~ {n:g},\n" for name, n, _, _ in wins)
        tgt = "".join(f"      AVISIT == {json.dumps(name)} ~ {int(tg[name])}L,\n" for name, _, _, _ in wins)
        return (f"# windows of study days around each visit's target day\n{{out}} <- {inp} %>%\n  mutate(\n"
                f"    AVISIT = case_when(\n      ABLFL %in% \"Y\" ~ \"BASELINE\",\n      is.na(ADY) ~ NA_character_,\n      ADY <= 1 ~ \"SCREENING\",\n{vis}"
                "      TRUE ~ NA_character_\n    ),\n"
                f"    AVISITN = case_when(\n      AVISIT == \"SCREENING\" ~ -1,\n      AVISIT == \"BASELINE\" ~ 0,\n{num}      TRUE ~ NA_real_\n    ),\n"
                f"    AWTARGET = case_when(\n      AVISIT == \"BASELINE\" ~ 1L,\n{tgt}      TRUE ~ NA_integer_\n    )\n  )"), False
    if fn == "adam.derive_ablfl":
        return ("# the last value on or before the first dose (by date, visit, sequence)\n"
                f"bl_rows <- {inp} %>%\n  mutate(.row = row_number()) %>%\n"
                "  filter(!is.na(AVAL), !is.na(ADT), !is.na(TRTSDT), ADT <= as.Date(TRTSDT)) %>%\n"
                "  arrange(USUBJID, PARAMCD, ADT, VISITNUM, LBSEQ) %>%\n"
                "  group_by(USUBJID, PARAMCD) %>%\n  slice_tail(n = 1) %>%\n  ungroup()\n"
                f"{{out}} <- {inp} %>%\n  mutate(ABLFL = if_else(row_number() %in% bl_rows$.row, \"Y\", NA_character_))"), False
    if fn == "adam.derive_ontrtfl":
        w = g("window", 30)
        return (f"{{out}} <- {inp} %>%\n  mutate(ONTRTFL = if_else(!is.na(ADT) & !is.na(TRTSDT) & ADT >= as.Date(TRTSDT) &\n"
                f"                             ADT <= as.Date(TRTEDT) + {w}, \"Y\", NA_character_))"), False
    if fn == "adam.derive_anrind":
        return (f"{{out}} <- {inp} %>%\n  mutate(ANRIND = case_when(\n    is.na(AVAL) ~ LBNRIND,\n"
                "    !is.na(ANRLO) & AVAL < ANRLO ~ \"LOW\",\n    !is.na(ANRHI) & AVAL > ANRHI ~ \"HIGH\",\n"
                "    TRUE ~ \"NORMAL\"\n  ))"), False
    if fn == "adam.derive_bds_anl01fl":
        return ("# in each post-baseline visit: the on-treatment value nearest the target day (the later on a tie)\n"
                f"visit_rows <- {inp} %>%\n  mutate(.row = row_number()) %>%\n"
                "  filter(AVISITN > 0, !is.na(AVAL), ONTRTFL %in% \"Y\", !is.na(ADY)) %>%\n"
                "  arrange(USUBJID, PARAMCD, AVISITN, abs(ADY - AWTARGET), desc(ADY), desc(LBSEQ)) %>%\n"
                "  distinct(USUBJID, PARAMCD, AVISITN, .keep_all = TRUE)\n"
                f"{{out}} <- {inp} %>%\n  mutate(ANL01FL = if_else(row_number() %in% visit_rows$.row | ABLFL %in% \"Y\", \"Y\", NA_character_))"), False
    if fn == "adam.derive_atoxgr":
        return ("# NCI CTCAE v5: ALT and creatinine increased (x ULN), anemia (hemoglobin, g/L)\n"
                f"{{out}} <- {inp} %>%\n  mutate(ATOXGR = case_when(\n    is.na(AVAL) ~ NA_character_,\n"
                "    PARAMCD == \"ALT\" ~ as.character((AVAL / ANRHI > 1) + (AVAL / ANRHI > 3) + (AVAL / ANRHI > 5) + (AVAL / ANRHI > 20)),\n"
                "    PARAMCD == \"CREAT\" ~ as.character((AVAL / ANRHI > 1) + (AVAL / ANRHI > 1.5) + (AVAL / ANRHI > 3) + (AVAL / ANRHI > 6)),\n"
                "    PARAMCD == \"HGB\" & AVAL >= ANRLO ~ \"0\",\n    PARAMCD == \"HGB\" & AVAL < 80 ~ \"3\",\n"
                "    PARAMCD == \"HGB\" & AVAL < 100 ~ \"2\",\n    PARAMCD == \"HGB\" ~ \"1\",\n    TRUE ~ NA_character_\n  ))"), False
    if fn == "adam.derive_base":
        return (f"bl <- {inp} %>%\n  filter(ABLFL %in% \"Y\") %>%\n"
                "  select(USUBJID, PARAMCD, BASE = AVAL, BNRIND = ANRIND, BTOXGR = ATOXGR)\n"
                f"{{out}} <- {inp} %>%\n  select(-any_of(c(\"BASE\", \"BNRIND\", \"BTOXGR\"))) %>%\n"
                "  left_join(bl, by = c(\"USUBJID\", \"PARAMCD\"), relationship = \"many-to-one\") %>%\n"
                "  mutate(\n    CHG = if_else(AVISITN > 0, AVAL - BASE, NA_real_),\n"
                "    PCHG = if_else(!is.na(CHG) & BASE != 0, CHG / BASE * 100, NA_real_)\n  )"), False
    raise KeyError(fn)


# -- SAS ------------------------------------------------------------------------------------------------
def sas_block(fn, a, inp, refs, out):
    g = lambda k, d=None: a.get(k, d)  # noqa: E731
    if fn == "adam.adsl_from_dm":
        where = "" if g("screen_failures") else '  where ARMCD ne "SCRNFAIL";\n'
        return (f"data {out};\n  set {inp};\n{where}"
                "  keep STUDYID USUBJID SUBJID SITEID INVID AGE AGEU SEX RACE ETHNIC COUNTRY ARM ARMCD ACTARM ACTARMCD\n"
                "       RFSTDTC RFENDTC RFICDTC DTHDTC DTHFL;\nrun;")
    if fn == "adam.merge_supp":
        q = g("qnams", ["STRATA1", "STRATA2", "BMRKR1", "BMRKR2"])
        q = [q] if isinstance(q, str) else list(q)
        num = g("numeric", ["BMRKR1"]) or []
        num = [num] if isinstance(num, str) else list(num)
        supp = refs.get("supp", "SUPPDM")
        conv = "".join(f"  {c}N = input({c}, best32.); drop {c}; rename {c}N = {c};\n" for c in num)
        return (f"proc sort data={supp}(where=(QNAM in ({_svec(q)}))) out=_supp; by USUBJID QNAM; run;\n"
                "proc transpose data=_supp out=_suppw(drop=_name_ _label_); by USUBJID; id QNAM; var QVAL; run;\n"
                f"data _suppw; set _suppw;\n{conv}run;\n"
                f"proc sort data={inp} out=_in; by USUBJID; run;\n"
                f"data {out};\n  merge _in(in=a drop={' '.join(q)}) _suppw;\n  by USUBJID;\n  if a;\nrun;")
    if fn == "adam.derive_trt_vars":
        return (f"data {out};\n  set {inp};\n  length TRT01P TRT01A $200;\n  TRT01P = ARM;\n"
                '  if missing(ACTARMCD) or ACTARMCD in ("NOTTRT" "SCRNFAIL" "NOTASSGN") then TRT01A = "";\n'
                "  else TRT01A = ACTARM;\nrun;")
    if fn == "adam.derive_trt_dates":
        ex = refs.get("ex", "EX")
        return (f"/* valid doses: a dose above 0, or placebo */\ndata _ex;\n  set {ex};\n"
                '  where EXDOSE > 0 or (EXDOSE = 0 and index(upcase(EXTRT), "PLACEBO"));\n'
                "  length _end $19;\n  _end = coalescec(strip(EXENDTC), EXSTDTC);\n"
                "  if length(strip(EXSTDTC)) >= 16 then START = input(substr(EXSTDTC, 1, 16), e8601dt16.);\n"
                "  else if length(strip(EXSTDTC)) = 10 then do; START = dhms(input(EXSTDTC, yymmdd10.), 0, 0, 0); STMF = \"H\"; end;\n"
                "  if length(strip(_end)) >= 16 then END = input(substr(_end, 1, 16), e8601dt16.) + 59;\n"
                "  else if length(strip(_end)) = 10 then do; END = dhms(input(_end, yymmdd10.), 23, 59, 59); ETMF = \"H\"; end;\n"
                "  format START END e8601dt19.;\nrun;\n"
                "proc sql;\n  create table _trt as\n  select USUBJID,\n"
                "    min(START) as TRTSDTM format=e8601dt19., max(END) as TRTEDTM format=e8601dt19.\n"
                "  from _ex group by USUBJID;\n"
                "  create table _trt2 as select t.*,\n"
                "    (select max(STMF) from _ex e where e.USUBJID = t.USUBJID and e.START = t.TRTSDTM) as TRTSTMF,\n"
                "    (select max(ETMF) from _ex e where e.USUBJID = t.USUBJID and e.END = t.TRTEDTM) as TRTETMF\n"
                "  from _trt t;\nquit;\n"
                f"proc sort data={inp} out=_in; by USUBJID; run;\n"
                f"data {out};\n  merge _in(in=a) _trt2;\n  by USUBJID;\n  if a;\n"
                "  TRTSDT = datepart(TRTSDTM); TRTEDT = datepart(TRTEDTM);\n"
                "  if n(TRTSDT, TRTEDT) = 2 then TRTDURD = TRTEDT - TRTSDT + 1;\n  format TRTSDT TRTEDT yymmdd10.;\nrun;")
    if fn == "adam.derive_pop_flags":
        ds = refs.get("ds", "DS")
        return (f"proc sort data={ds}(where=(DSDECOD = \"RANDOMIZED\" and DSCAT = \"PROTOCOL MILESTONE\")) out=_rand; by USUBJID DSSEQ; run;\n"
                "data _rand; set _rand; by USUBJID; if last.USUBJID;\n  RANDDT = input(substr(DSSTDTC, 1, 10), ?? yymmdd10.); format RANDDT yymmdd10.;\n  keep USUBJID RANDDT;\nrun;\n"
                f"proc sort data={inp} out=_in; by USUBJID; run;\n"
                f"data {out};\n  merge _in(in=a) _rand;\n  by USUBJID;\n  if a;\n"
                '  ITTFL = ifc(not missing(RANDDT), "Y", "N");\n  SAFFL = ifc(not missing(TRTSDT), "Y", "N");\nrun;')
    if fn == "adam.derive_disposition":
        ds = refs.get("ds", "DS")
        return (f"proc sort data={ds}(where=(DSCAT = \"DISPOSITION EVENT\")) out=_ds; by USUBJID DSSCAT DSSEQ; run;\n"
                "data _eot(keep=USUBJID EOTSTT DCTREAS) _eos(keep=USUBJID EOSSTT DCSREAS EOSDT);\n"
                "  set _ds; by USUBJID DSSCAT;\n  length EOTSTT EOSSTT $12 DCTREAS DCSREAS $200;\n  if last.DSSCAT;\n"
                '  if DSSCAT = "STUDY TREATMENT" then do;\n    EOTSTT = ifc(DSDECOD = "COMPLETED", "COMPLETED", "DISCONTINUED");\n'
                '    if DSDECOD ne "COMPLETED" then DCTREAS = DSDECOD;\n    output _eot;\n  end;\n'
                '  else if DSSCAT = "STUDY PARTICIPATION" then do;\n    EOSSTT = ifc(DSDECOD = "COMPLETED", "COMPLETED", "DISCONTINUED");\n'
                '    if DSDECOD ne "COMPLETED" then DCSREAS = DSDECOD;\n    EOSDT = input(substr(DSSTDTC, 1, 10), ?? yymmdd10.); format EOSDT yymmdd10.;\n    output _eos;\n  end;\nrun;\n'
                f"proc sort data={inp} out=_in; by USUBJID; run;\n"
                f"data {out};\n  merge _in(in=a) _eot _eos;\n  by USUBJID;\n  if a;\n"
                '  if missing(EOTSTT) and not missing(TRTSDT) then EOTSTT = "ONGOING";\n'
                '  if missing(EOSSTT) then EOSSTT = "ONGOING";\n'
                "  if n(EOSDT, TRTSDT) = 2 then EOSDY = EOSDT - TRTSDT + (EOSDT >= TRTSDT);\nrun;")
    if fn == "adam.derive_death":
        ae, ds = refs.get("ae", "AE"), refs.get("ds", "DS")
        days = g("days", 30)
        return (f"proc sort data={ae}(where=(AESDTH = \"Y\")) out=_fatal; by USUBJID AESTDTC; run;\n"
                "data _fatal; set _fatal; by USUBJID; if last.USUBJID; length AE_CAUSE $200; AE_CAUSE = AEDECOD; keep USUBJID AE_CAUSE; run;\n"
                f"proc sort data={ds}(where=(DSDECOD = \"DEATH\" and DSSCAT = \"STUDY PARTICIPATION\")) out=_dsd; by USUBJID DSSEQ; run;\n"
                "data _dsd; set _dsd; by USUBJID; if last.USUBJID; length DS_CAUSE $200;\n"
                "  DS_CAUSE = prxchange('s/^DEATH DUE TO //', 1, strip(DSTERM)); keep USUBJID DS_CAUSE; run;\n"
                f"proc sort data={inp} out=_in; by USUBJID; run;\n"
                f"data {out}(drop=AE_CAUSE DS_CAUSE _len);\n  merge _in(in=a) _fatal _dsd;\n  by USUBJID;\n  if a;\n"
                "  length DTHDTF $1 DTHCAUS DTHCAT $200 LDDTHGR1 $8;\n  _len = length(strip(DTHDTC));\n"
                "  if _len >= 10 then DTHDT = input(substr(DTHDTC, 1, 10), ?? yymmdd10.);\n"
                '  else if _len = 7 then do; DTHDT = input(cats(DTHDTC, "-01"), yymmdd10.); DTHDTF = "D"; end;\n'
                '  else if _len = 4 then do; DTHDT = input(cats(DTHDTC, "-01-01"), yymmdd10.); DTHDTF = "M"; end;\n'
                "  format DTHDT yymmdd10.;\n  if n(DTHDT, TRTSDT) = 2 then DTHADY = DTHDT - TRTSDT + (DTHDT >= TRTSDT);\n"
                '  if DTHFL = "Y" then do;\n    DTHCAUS = coalescec(AE_CAUSE, DS_CAUSE);\n'
                '    if not missing(AE_CAUSE) then DTHCAT = "ADVERSE EVENT";\n'
                '    else if index(DS_CAUSE, "PROGRESSIVE DISEASE") then DTHCAT = "PROGRESSIVE DISEASE";\n'
                '    else DTHCAT = "OTHER";\n  end;\n'
                f"  if n(DTHDT, TRTEDT) = 2 then do;\n    LDDTHELD = DTHDT - TRTEDT;\n"
                f'    LDDTHGR1 = ifc(LDDTHELD <= {days}, "<={days}", ">{days}");\n  end;\nrun;')
    if fn == "adam.derive_baseline_vitals":
        vs = refs.get("vs", "VS")
        return (f"proc sort data={vs}(where=(VSBLFL = \"Y\" and VSTESTCD in (\"HEIGHT\" \"WEIGHT\"))) out=_vs; by USUBJID VSTESTCD; run;\n"
                "proc transpose data=_vs out=_vsw(drop=_name_ _label_); by USUBJID; id VSTESTCD; var VSSTRESN; run;\n"
                f"proc sort data={inp} out=_in; by USUBJID; run;\n"
                f"data {out}(drop=HEIGHT WEIGHT);\n  merge _in(in=a) _vsw;\n  by USUBJID;\n  if a;\n"
                "  HEIGHTBL = HEIGHT; WEIGHTBL = WEIGHT;\n"
                "  if HEIGHTBL > 0 and not missing(WEIGHTBL) then BMIBL = round(WEIGHTBL / (HEIGHTBL / 100)**2, 0.1);\nrun;")
    if fn == "adam.derive_age_group":
        c = g("cutoffs", 45)
        cuts = sorted([c] if isinstance(c, (int, float)) else list(c))
        from ..adam import age_group_labels
        labels = age_group_labels(cuts)
        lines = [f'  if missing(AGE) then AGEGR1 = "";', f'  else if AGE < {cuts[0]} then AGEGR1 = "{labels[0]}";']
        for (lo, hi), lab in zip(zip(cuts, cuts[1:]), labels[1:-1]):
            lines.append(f'  else if AGE < {hi} then AGEGR1 = "{lab}";')
        lines.append(f'  else AGEGR1 = "{labels[-1]}";')
        return f"data {out};\n  set {inp};\n  length AGEGR1 $20;\n" + "\n".join(lines) + "\nrun;"
    if fn == "adam.derive_region":
        from ..adam import REGIONS
        mp = g("mapping") or REGIONS
        by = {}
        for k, v in mp.items():
            by.setdefault(v, []).append(k)
        lines = "\n".join(f'    when ({" ".join(json.dumps(c) for c in cs)}) REGION1 = {json.dumps(r)};' for r, cs in by.items())
        return f"data {out};\n  set {inp};\n  length REGION1 $40;\n  select (COUNTRY);\n{lines}\n    otherwise REGION1 = \"\";\n  end;\nrun;"
    if fn == "adam.finalize":
        ds = g("dataset", "ADSL")
        from ..adam import spec_of
        spec = spec_of(str(ds).lower())
        names = [v["name"] for v in spec["variables"]]
        label_lines = "\n".join(f'    {v["name"]} = "{v["label"]}"' for v in spec["variables"] if v.get("label"))
        return (f"/* {ds}: the variables of the specification, in its order, one record per {', '.join(spec['keys'])} */\n"
                f"data {out};\n  retain {' '.join(names)};\n  set {inp};\n  keep {' '.join(names)};\n  label\n{label_lines};\nrun;\n"
                f"proc sort data={out} nodupkey dupout=_dups; by {' '.join(spec['keys'])}; run;")
    if fn == "adam.adae_from_ae":
        from ..adae import AE_KEEP
        return f"data {out};\n  set {inp};\n  keep {' '.join(AE_KEEP)};\nrun;"
    if fn == "adam.merge_adsl":
        from ..adae import ADSL_CARRY
        v = g("vars", list(ADSL_CARRY))
        v = [v] if isinstance(v, str) else list(v)
        adsl = refs.get("adsl", "adsl")
        return (f"proc sort data={inp} out=_in; by USUBJID; run;\nproc sort data={adsl}(keep=USUBJID {' '.join(v)}) out=_adsl; by USUBJID; run;\n"
                f"data {out};\n  merge _in(in=a drop={' '.join(c for c in v if c not in ('STUDYID',))}) _adsl;\n  by USUBJID;\n  if a;\nrun;")
    if fn == "adam.derive_trt_period":
        return f"data {out};\n  set {inp};\n  TRTP = TRT01P;\n  TRTA = TRT01A;\nrun;"
    if fn == "adam.derive_ae_dates":
        return (f"data {out}(drop=_s _e);\n  set {inp};\n  length ASTDTF AENDTF $1 ADURU $4;\n"
                "  _s = length(strip(AESTDTC)); _e = length(strip(AEENDTC));\n"
                "  if _s >= 10 then ASTDT = input(substr(AESTDTC, 1, 10), ?? yymmdd10.);\n"
                '  else if _s = 7 then do; ASTDT = input(cats(AESTDTC, "-01"), yymmdd10.); ASTDTF = "D";\n'
                "    if not missing(TRTSDT) and put(TRTSDT, yymmn6.) = put(ASTDT, yymmn6.) and TRTSDT > ASTDT then ASTDT = TRTSDT; end;\n"
                '  else if _s = 4 then do; ASTDT = input(cats(AESTDTC, "-01-01"), yymmdd10.); ASTDTF = "M";\n'
                "    if not missing(TRTSDT) and year(TRTSDT) = year(ASTDT) and TRTSDT > ASTDT then ASTDT = TRTSDT; end;\n"
                "  if _e >= 10 then AENDT = input(substr(AEENDTC, 1, 10), ?? yymmdd10.);\n"
                '  else if _e = 7 then do; AENDT = intnx("month", input(cats(AEENDTC, "-01"), yymmdd10.), 0, "end"); AENDTF = "D"; end;\n'
                '  else if _e = 4 then do; AENDT = mdy(12, 31, input(AEENDTC, 4.)); AENDTF = "M"; end;\n'
                "  format ASTDT AENDT yymmdd10.;\n"
                "  if n(ASTDT, TRTSDT) = 2 then ASTDY = ASTDT - TRTSDT + (ASTDT >= TRTSDT);\n"
                "  if n(AENDT, TRTSDT) = 2 then AENDY = AENDT - TRTSDT + (AENDT >= TRTSDT);\n"
                '  if n(ASTDT, AENDT) = 2 then do; ADURN = AENDT - ASTDT + 1; ADURU = "DAYS"; end;\nrun;')
    if fn == "adam.derive_trtemfl":
        w = g("window", 30)
        return (f"data {out};\n  set {inp};\n  length TRTEMFL $1;\n"
                f'  if n(ASTDT, TRTSDT) = 2 and TRTSDT <= ASTDT <= TRTEDT + {w} then TRTEMFL = "Y";\nrun;')
    if fn == "adam.derive_anl01fl":
        f = g("flag", "TRTEMFL")
        return f'data {out};\n  set {inp};\n  length ANL01FL $1;\n  if {f} = "Y" then ANL01FL = "Y";\nrun;'
    if fn == "adam.derive_occurrence":
        return (f"data _in; set {inp}; _row = _n_; run;\n"
                "proc sort data=_in(where=(TRTEMFL = \"Y\")) out=_te; by USUBJID ASTDT AESEQ; run;\n"
                "data _f1; set _te; by USUBJID; if first.USUBJID; keep _row; run;\n"
                "proc sort data=_te out=_te2; by USUBJID AEBODSYS ASTDT AESEQ; run;\n"
                "data _f2; set _te2; by USUBJID AEBODSYS; if first.AEBODSYS; keep _row; run;\n"
                "proc sort data=_te out=_te3; by USUBJID AEBODSYS AEDECOD ASTDT AESEQ; run;\n"
                "data _f3; set _te3; by USUBJID AEBODSYS AEDECOD; if first.AEDECOD; keep _row; run;\n"
                "proc sql;\n  create table _occ as select a.*,\n"
                "    case when a._row in (select _row from _f1) then \"Y\" else \"\" end as AOCCFL,\n"
                "    case when a._row in (select _row from _f2) then \"Y\" else \"\" end as AOCCSFL,\n"
                "    case when a._row in (select _row from _f3) then \"Y\" else \"\" end as AOCCPFL\n"
                "  from _in a order by _row;\nquit;\n"
                f"data {out}(drop=_row); set _occ; run;")
    if fn in ("adam.derive_smq", "adam.derive_cq"):
        from ..adae import CQ01, SMQ01
        default = SMQ01 if fn == "adam.derive_smq" else CQ01
        p = g("prefix", "SMQ01" if fn == "adam.derive_smq" else "CQ01")
        name = g("name", default["name"])
        terms = g("terms", default["terms"])
        terms = [terms] if isinstance(terms, str) else list(terms)
        sc = f'; {p}SC = "{g("scope", "BROAD")}"' if fn == "adam.derive_smq" else ""
        return (f"data {out};\n  set {inp};\n  length {p}NAM $200{' ' + p + 'SC $8' if sc else ''};\n"
                f"  if AEDECOD in ({_svec(terms)}) then do; {p}NAM = {json.dumps(name)}{sc}; end;\nrun;")
    if fn == "adam.adlb_from_lb":
        from ..adlb import LB_KEEP
        return (f"data {out};\n  set {inp};\n  keep {' '.join(LB_KEEP)};\n"
                "  array _c _character_;\n  do over _c; _c = strip(_c); end;\n"
                "  LBTESTCD = upcase(LBTESTCD); LBCAT = upcase(LBCAT); LBNRIND = upcase(LBNRIND);\n"
                "  LBSTAT = upcase(LBSTAT); LBBLFL = upcase(LBBLFL);\nrun;")
    if fn == "adam.derive_param":
        return (f"data {out};\n  set {inp};\n  length PARAMCD $8 PARAM $200 PARCAT1 $40 AVALC $200 AVALU $40;\n"
                "  PARAMCD = LBTESTCD; PARCAT1 = LBCAT;\n"
                "  if missing(LBSTRESU) then PARAM = LBTEST; else PARAM = cats(LBTEST, \" (\", LBSTRESU, \")\");\n"
                "  AVAL = LBSTRESN; AVALC = LBSTRESC; AVALU = LBSTRESU; ANRLO = LBSTNRLO; ANRHI = LBSTNRHI;\nrun;")
    if fn == "adam.derive_lb_dates":
        return (f"data {out};\n  set {inp};\n  if length(strip(LBDTC)) >= 10 then ADT = input(substr(LBDTC, 1, 10), ?? yymmdd10.);\n"
                "  format ADT yymmdd10.;\n  if n(ADT, TRTSDT) = 2 then ADY = ADT - TRTSDT + (ADT >= TRTSDT);\nrun;")
    if fn == "adam.derive_avisit":
        from ..adlb import VISIT_TARGETS, _windows
        tg = g("targets", VISIT_TARGETS) or VISIT_TARGETS
        lines = "".join(f'  else if {lo} <= ADY <= {hi} then do; AVISIT = "{name}"; AVISITN = {n:g}; AWTARGET = {int(tg[name])}; end;\n'
                        for name, n, lo, hi in _windows(tg))
        return (f"data {out};\n  set {inp};\n  length AVISIT $40;\n"
                '  if ABLFL = "Y" then do; AVISIT = "BASELINE"; AVISITN = 0; AWTARGET = 1; end;\n'
                '  else if missing(ADY) then AVISIT = "";\n'
                '  else if ADY <= 1 then do; AVISIT = "SCREENING"; AVISITN = -1; end;\n'
                f"{lines}run;")
    if fn == "adam.derive_ablfl":
        return (f"proc sort data={inp} out=_in; by USUBJID PARAMCD LBSEQ; run;\n"
                "proc sort data=_in(where=(not missing(AVAL) and n(ADT, TRTSDT) = 2 and ADT <= TRTSDT)) out=_bl;\n"
                "  by USUBJID PARAMCD ADT VISITNUM LBSEQ;\nrun;\n"
                "data _bl; set _bl; by USUBJID PARAMCD; if last.PARAMCD; length ABLFL $1; ABLFL = \"Y\"; keep USUBJID PARAMCD LBSEQ ABLFL; run;\n"
                "proc sort data=_bl; by USUBJID PARAMCD LBSEQ; run;\n"
                f"data {out};\n  merge _in(in=a) _bl;\n  by USUBJID PARAMCD LBSEQ;\n  if a;\nrun;")
    if fn == "adam.derive_ontrtfl":
        w = g("window", 30)
        return (f"data {out};\n  set {inp};\n  length ONTRTFL $1;\n"
                f"  if n(ADT, TRTSDT, TRTEDT) = 3 and TRTSDT <= ADT <= TRTEDT + {w} then ONTRTFL = \"Y\";\nrun;")
    if fn == "adam.derive_anrind":
        return (f"data {out};\n  set {inp};\n  length ANRIND $8;\n  if missing(AVAL) then ANRIND = LBNRIND;\n"
                '  else if not missing(ANRLO) and AVAL < ANRLO then ANRIND = "LOW";\n'
                '  else if not missing(ANRHI) and AVAL > ANRHI then ANRIND = "HIGH";\n  else ANRIND = "NORMAL";\nrun;')
    if fn == "adam.derive_bds_anl01fl":
        return (f"data _in; set {inp}; _row = _n_; _dist = abs(ADY - AWTARGET); _ady = -ADY; _seq = -LBSEQ; run;\n"
                "proc sort data=_in(where=(AVISITN > 0 and not missing(AVAL) and ONTRTFL = \"Y\" and not missing(ADY))) out=_v;\n"
                "  by USUBJID PARAMCD AVISITN _dist _ady _seq;\nrun;\n"
                "data _v; set _v; by USUBJID PARAMCD AVISITN; if first.AVISITN; keep _row; run;\n"
                "proc sql;\n  create table _anl as select a.*,\n"
                "    case when a._row in (select _row from _v) or a.ABLFL = \"Y\" then \"Y\" else \"\" end as ANL01FL length=1\n"
                "  from _in a order by _row;\nquit;\n"
                f"data {out}(drop=_row _dist _ady _seq); set _anl; run;")
    if fn == "adam.derive_atoxgr":
        return (f"/* NCI CTCAE v5: ALT and creatinine increased (x ULN), anemia (hemoglobin, g/L) */\ndata {out};\n  set {inp};\n  length ATOXGR $1;\n"
                "  if missing(AVAL) then ATOXGR = \"\";\n"
                "  else if PARAMCD = \"ALT\" then ATOXGR = put((AVAL / ANRHI > 1) + (AVAL / ANRHI > 3) + (AVAL / ANRHI > 5) + (AVAL / ANRHI > 20), 1.);\n"
                "  else if PARAMCD = \"CREAT\" then ATOXGR = put((AVAL / ANRHI > 1) + (AVAL / ANRHI > 1.5) + (AVAL / ANRHI > 3) + (AVAL / ANRHI > 6), 1.);\n"
                "  else if PARAMCD = \"HGB\" then do;\n"
                '    if AVAL >= ANRLO then ATOXGR = "0"; else if AVAL < 80 then ATOXGR = "3"; else if AVAL < 100 then ATOXGR = "2"; else ATOXGR = "1";\n'
                "  end;\nrun;")
    if fn == "adam.derive_base":
        return (f"proc sort data={inp} out=_in; by USUBJID PARAMCD; run;\n"
                "data _bl; set _in(where=(ABLFL = \"Y\")); BASE = AVAL; BNRIND = ANRIND; BTOXGR = ATOXGR; keep USUBJID PARAMCD BASE BNRIND BTOXGR; run;\n"
                f"data {out};\n  merge _in(in=a) _bl;\n  by USUBJID PARAMCD;\n  if a;\n"
                "  if AVISITN > 0 and n(AVAL, BASE) = 2 then CHG = AVAL - BASE;\n"
                "  if not missing(CHG) and BASE ne 0 then PCHG = CHG / BASE * 100;\nrun;")
    raise KeyError(fn)


# -- the pipeline -------------------------------------------------------------------------------------------
def _walk(graph):
    """The graph's Zeal blocks in order: [(node, args, input var, refs, out var)] by stack."""
    blocks = zeal_blocks()
    nodes = nodes_by_id(graph)
    order, _ = topo_order(graph)
    var = {}
    for n in graph["nodes"]:
        if n["type"] == "dataset":
            var[n["id"]] = n["dataset"]
    steps = []
    for i in order:
        n = nodes[i]
        if n["type"] != "call" or n.get("fn") not in blocks:
            continue
        b = blocks[n["fn"]]
        a = _lit(n, b)
        inp = var.get(n.get("input")) if n.get("input") else None
        if inp is None and b.spec["input"] and isinstance(a.get(b.params[0]), tuple):
            inp = var.get(a[b.params[0]][1])
        refs = {k: var.get(v[1], "") for k, v in a.items() if isinstance(v, tuple) and v[0] == "ref"}
        a = {k: v for k, v in a.items() if not isinstance(v, tuple)}
        end = n.get("name") or (b.spec.get("hint") if n["fn"] in ("adam.adsl_from_dm", "adam.adae_from_ae", "adam.adlb_from_lb") else None)
        out = end or var.get(n.get("input")) or "data"
        if n["fn"] == "adam.finalize":
            out = n.get("name") or str(a.get("dataset", "ADSL")).lower()
        var[i] = out
        steps.append((n, a, inp, refs, out))
    return steps


def _sdtm_used(graph) -> list[str]:
    """The SDTM domains the graph reads (its dataset nodes), in the spec's order."""
    from ..adam import sdtm_coded
    names = {n.get("dataset") for n in graph.get("nodes", []) if n.get("type") == "dataset"}
    order = ["DM", "SUPPDM", "EX", "DS", "AE", "VS", "LB"]
    return [d for d in order if d in names and sdtm_coded(d)]


def _r_tidy(graph) -> str:
    from ..adam import sdtm_coded
    doms = _sdtm_used(graph)
    if not doms:
        return ""
    lines = ["# SDTM as delivered: every text value trimmed, the controlled terms in upper case (as Zeal reads it)",
             "zeal_tidy <- function(d, coded) {",
             "  d %>% mutate(across(where(is.character), trimws), across(any_of(coded), toupper))", "}"]
    lines += [f"{d} <- zeal_tidy({d}, {_rvec(sdtm_coded(d))})" for d in doms]
    return "\n".join(lines) + "\n"


def _sas_tidy(graph) -> str:
    from ..adam import sdtm_coded
    out = []
    for d in _sdtm_used(graph):
        up = " ".join(f"{v} = upcase({v});" for v in sdtm_coded(d))
        out.append(f"data {d};\n  set {d};\n  array _c _character_;\n  do over _c; _c = strip(_c); end;\n  {up}\nrun;")
    if not out:
        return ""
    return "/* SDTM as delivered: every text value trimmed, the controlled terms in upper case (as Zeal reads it) */\n" + "\n".join(out) + "\n"


def r_code(graph, head="") -> str:
    steps = _walk(graph)
    if not steps:
        return ""
    body, helpers = [], False
    for n, a, inp, refs, out in steps:
        code, h = r_block(n["fn"], a, inp or "data", refs)
        helpers = helpers or h
        b = zeal_blocks()[n["fn"]]
        note = n.get("note") or b.spec.get("label", "")
        body.append(f"# {note}\n" + code.replace("{out}", out))
    lines = [head or f"# Zeal: {graph.get('title') or 'an ADaM pipeline'} · the same rules, in R", "library(dplyr)", "library(tidyr)", ""]
    if helpers:
        lines.append(R_HELPERS)
    tidy = _r_tidy(graph)
    if tidy:
        lines.append(tidy)
    lines.append("\n\n".join(body))
    return "\n".join(lines).rstrip() + "\n"


def sas_code(graph, head="") -> str:
    steps = _walk(graph)
    if not steps:
        return ""
    body = []
    for n, a, inp, refs, out in steps:
        b = zeal_blocks()[n["fn"]]
        note = n.get("note") or b.spec.get("label", "")
        body.append(f"/* {note} */\n" + sas_block(n["fn"], a, inp or "data", refs, out))
    lines = [head or f"/* Zeal: {graph.get('title') or 'an ADaM pipeline'} · the same rules, in SAS */",
             "/* The SDTM datasets (DM, SUPPDM, EX, DS, AE, VS, LB) in WORK, e.g. PROC IMPORT of the CSV files. */", SAS_HELPERS]
    tidy = _sas_tidy(graph)
    if tidy:
        lines.append(tidy)
    lines.append("\n\n".join(body))
    return "\n".join(lines).rstrip() + "\n"


def rest_graph(graph):
    """The graph's R blocks alone: each Zeal block they read becomes a dataset
    (the variable the R / SAS code of the Zeal part defines)."""
    blocks = zeal_blocks()
    outs = {n["id"]: out for n, a, inp, refs, out in _walk(graph)}
    nodes = []
    for n in graph["nodes"]:
        if n["type"] == "call" and n.get("fn") in blocks:
            continue
        nodes.append(n)
    used = set()
    for n in nodes:
        for d in [n.get("input")] + [a.get("ref") for a in n.get("args") or []]:
            if d in outs:
                used.add(d)
    for d in used:
        nodes.append({"id": d, "type": "dataset", "dataset": outs[d], "order": 0})
    return dict(graph, nodes=nodes)


def has_zeal_blocks(graph) -> bool:
    blocks = zeal_blocks()
    return any(n.get("type") == "call" and n.get("fn") in blocks for n in graph.get("nodes", []))
