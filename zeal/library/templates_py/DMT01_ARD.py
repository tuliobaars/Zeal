# SPDX-License-Identifier: MIT
# Zeal: DMT01_ARD
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

# Every statistic, one row each: numbers (n, mean, SD, median, min, max) and categories (n, N, %), by treatment and for all patients
ard_result = z.ard_stack(adsl, 'ard_summary(variables = c(AGE, BMRKR1), statistic = everything() ~ continuous_summary_fns(c("N", "mean", "sd", "median", "min", "max")))', "ard_tabulate(variables = c(AGEGR1, SEX, ETHNIC, RACE, COUNTRY, BMRKR2))", by="ACTARM", overall=True, attributes=True, total_n=True)

# The display table, made from the ARD
result = z.tbl_ard_summary(cards=ard_result, by="ACTARM", type=z.R('all_continuous() ~ "continuous2"'), statistic=[z.R('all_continuous() ~ c("{N}", "{mean} ({sd})", "{median}", "{min} - {max}")'), z.R('all_categorical() ~ "{n} ({p}%)"')], label={"AGE": "Age (yr)", "AGEGR1": "Age group", "SEX": "Sex", "ETHNIC": "Ethnicity", "RACE": "Race", "COUNTRY": "Country", "BMRKR1": "Continuous biomarker 1", "BMRKR2": "Categorical biomarker 2"}, include="c(AGE, AGEGR1, SEX, ETHNIC, RACE, COUNTRY, BMRKR1, BMRKR2)", overall=True)

print(z.text(result))
