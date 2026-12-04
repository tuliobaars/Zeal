# SPDX-License-Identifier: MIT
# Zeal: DISCLOSUREST01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.add_overall_col(lyt, label="All Patients")
lyt = z.analyze_vars(lyt, vars=["AGE", "AGEGR1", "SEX", "RACE", "ETHNIC", "EOSSTT", "DCSREAS"], var_labels=["Age (yr)", "Age group", "Sex", "Race", "Ethnicity", "End of study status", "Reason for discontinuation from study"], stats=["n", "mean_sd", "median", "range", "count_fraction"])

result = z.build_table(lyt, df=adsl)

print(z.text(result))
