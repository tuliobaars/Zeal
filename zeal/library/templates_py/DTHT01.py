# SPDX-License-Identifier: MIT
# Zeal: DTHT01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

deaths = z.filter(adsl, 'DTHFL == "Y"')
deaths = z.mutate(deaths, DTHCAT="droplevels(factor(DTHCAT))", LDDTHGR1="droplevels(factor(LDDTHGR1))")
deaths = z.var_relabel(deaths, DTHCAT="Primary Cause of Death", LDDTHGR1="Days from Last Drug Administration")

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.add_overall_col(lyt, label="All Patients")
lyt = z.summarize_num_patients(lyt, var="USUBJID", stats="unique", labels={"unique": "Total number of deaths"})
lyt = z.count_occurrences(lyt, vars="DTHCAT", var_labels="Primary Cause of Death", show_labels="visible")
lyt = z.count_occurrences(lyt, vars="LDDTHGR1", var_labels="Days from Last Drug Administration", show_labels="visible")

result = z.build_table(lyt, df=deaths, alt_counts_df=adsl)

print(z.text(result))
