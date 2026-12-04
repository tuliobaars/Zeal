# SPDX-License-Identifier: MIT
# Zeal: LBT01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADLB = z.datasets("ADSL", "ADLB")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

adlb = z.filter(ADLB, 'SAFFL == "Y"', 'AVISIT != "SCREENING"')
adlb = z.mutate(adlb, CHG='ifelse(AVISIT == "BASELINE", NA_real_, CHG)')
adlb = z.df_explicit_na(adlb)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.split_rows_by(lyt, "PARAM", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Parameter")
lyt = z.split_rows_by(lyt, "AVISIT", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="  Analysis Visit")
lyt = z.split_cols_by_multivar(lyt, vars=["AVAL", "CHG"], varlabels=["Value at Visit", "Change from Baseline"])
lyt = z.summarize_colvars(lyt, stats=["n", "mean_sd", "median", "range"])
lyt = z.append_topleft(lyt, "    Statistics")

result = z.build_table(lyt, df=adlb, alt_counts_df=adsl)

print(z.text(result))
