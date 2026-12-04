# SPDX-License-Identifier: MIT
# Zeal: CFBT01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADVS = z.datasets("ADSL", "ADVS")

adsl = z.filter(ADSL, 'ITTFL == "Y"')
adsl = z.df_explicit_na(adsl)

advs = z.filter(ADVS, 'ITTFL == "Y"', 'PARAMCD %in% c("DIABP", "SYSBP")', 'AVISIT != "SCREENING"')
advs = z.mutate(advs, CHG='ifelse(AVISIT == "BASELINE", NA_real_, CHG)')
advs = z.df_explicit_na(advs)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ARM")
lyt = z.split_rows_by(lyt, "PARAM", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Parameter")
lyt = z.split_rows_by(lyt, "AVISIT", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="  Analysis Visit")
lyt = z.split_cols_by_multivar(lyt, vars=["AVAL", "CHG"], varlabels=["Value at Visit", "Change from Baseline"])
lyt = z.summarize_colvars(lyt, stats=["n", "mean_sd", "median", "range"])
lyt = z.append_topleft(lyt, "    Statistics")

result = z.build_table(lyt, df=advs, alt_counts_df=adsl)

print(z.text(result))
