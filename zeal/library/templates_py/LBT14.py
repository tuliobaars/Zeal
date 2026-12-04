# SPDX-License-Identifier: MIT
# Zeal: LBT14
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADLB = z.datasets("ADSL", "ADLB")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

# worst post-baseline record per patient and parameter (low direction)
adlb = z.filter(ADLB, 'SAFFL == "Y"', 'WGRLOFL == "Y"')
adlb = z.mutate(adlb, BTOXGR='factor(as.character(BTOXGR), levels = c("0", "-1", "-2", "-3", "-4"))', ATOXGR='factor(as.character(ATOXGR), levels = c("0", "-1", "-2", "-3", "-4"))')
adlb = z.var_relabel(adlb, BTOXGR="Baseline NCI-CTCAE grade", ATOXGR="Worst post-baseline NCI-CTCAE grade")
adlb = z.df_explicit_na(adlb)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.split_rows_by(lyt, "PARAM", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Parameter")
lyt = z.split_rows_by(lyt, "BTOXGR", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="  Baseline NCI-CTCAE Grade")
lyt = z.summarize_num_patients(lyt, var="USUBJID", stats="unique_count", unique_count_suffix=False)
lyt = z.count_occurrences(lyt, vars="ATOXGR", drop=False)
lyt = z.append_topleft(lyt, "    Worst Post-Baseline NCI-CTCAE Grade")

result = z.build_table(lyt, df=adlb, alt_counts_df=adsl)

print(z.text(result))
