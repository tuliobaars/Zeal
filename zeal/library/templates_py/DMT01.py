# SPDX-License-Identifier: MIT
# Zeal: DMT01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

vars = z.c("AGE", "AGEGR1", "SEX", "ETHNIC", "RACE", "COUNTRY", "BMRKR1", "BMRKR2")

var_labels = z.c(AGE="Age (yr)", AGEGR1="Age group", SEX="Sex", ETHNIC="Ethnicity", RACE="Race", COUNTRY="Country", BMRKR1="Continuous biomarker 1", BMRKR2="Categorical biomarker 2")

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.add_overall_col(lyt, label="All Patients")
lyt = z.analyze_vars(lyt, vars=vars, var_labels=z.R("var_labels[vars]"), stats=["n", "mean_sd", "median", "range", "count_fraction"])

result = z.build_table(lyt, df=adsl)

print(z.text(result))
