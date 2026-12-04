# SPDX-License-Identifier: MIT
# Zeal: LBT03
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADLB = z.datasets("ADSL", "ADLB")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

# summarize_change() needs the baseline flag as TRUE / FALSE
adlb = z.filter(ADLB, 'SAFFL == "Y"', 'AVISIT != "SCREENING"')
adlb = z.mutate(adlb, ABLFL='ABLFL %in% "Y"')
adlb = z.df_explicit_na(adlb)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.split_rows_by(lyt, "PARAM", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Parameter")
lyt = z.split_rows_by(lyt, "AVISIT", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="  Analysis Visit")
lyt = z.summarize_change(lyt, "CHG", variables={"value": "AVAL", "baseline_flag": "ABLFL"}, stats=["n", "mean_sd", "median", "range"])
lyt = z.append_topleft(lyt, "    Value at baseline / change from baseline")

result = z.build_table(lyt, df=adlb, alt_counts_df=adsl)

print(z.text(result))
