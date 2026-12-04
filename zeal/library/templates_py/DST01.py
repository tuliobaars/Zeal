# SPDX-License-Identifier: MIT
# Zeal: DST01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

adsl = z.df_explicit_na(ADSL)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ARM")
lyt = z.add_overall_col(lyt, label="All Patients")
lyt = z.count_occurrences(lyt, vars="EOSSTT", var_labels="Study status", show_labels="visible")
lyt = z.count_occurrences(lyt, vars="EOTSTT", var_labels="Treatment status", show_labels="visible")
lyt = z.split_rows_by(lyt, "EOSSTT", split_fun=z.keep_split_levels("DISCONTINUED"), child_labels="hidden")
lyt = z.count_occurrences(lyt, vars="DCSREAS", var_labels="Reason for study discontinuation", show_labels="visible")

result = z.build_table(lyt, df=adsl)
result = z.prune_table(result)

print(z.text(result))
