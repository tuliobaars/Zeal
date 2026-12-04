# SPDX-License-Identifier: MIT
# Zeal: Roche LBT01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADLB = z.datasets("ADSL", "ADLB")

adsl = z.filter(ADSL, 'TRT01A != "Screen Failure"', 'SAFFL == "Y"')

adlb = z.mutate(z.filter(ADLB, 'SAFFL == "Y"', 'PARAMCD %in% c("ALT", "CRP", "IGA")', 'AVISIT %in% c("BASELINE", "WEEK 4 DAY 29")'), PARAM="droplevels(as.factor(PARAM))", AVISIT="droplevels(as.factor(AVISIT))")

ard_result = z.ard_stack(adlb, 'ard_summary(variables = c(AVAL, CHG), statistic = everything() ~ continuous_summary_fns(c("N", "mean", "sd", "median", "min", "max")))', by="c(TRT01A, PARAM, AVISIT)")

result = z.modify_header(z.R('gtsummary::tbl_strata_nested_stack(adlb, strata = c(PARAM, AVISIT), ~gtsummary::tbl_summary(.x, by = "TRT01A", include = c(AVAL, CHG), type = all_continuous() ~ "continuous2", statistic = all_continuous() ~ c("{N_nonmiss}", "{mean} ({sd})", "{median} ({min}, {max})"), missing = "no", label = list(AVAL = "Analysis Value", CHG = "Change from Baseline")))'), label="**Lab / Visit**")

print(z.text(result))
