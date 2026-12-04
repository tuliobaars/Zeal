# SPDX-License-Identifier: MIT
# Zeal: EXT01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADEX = z.datasets("ADSL", "ADEX")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

# overall exposure: treatment duration, and total / number of doses for drug A
adex = z.filter(ADEX, 'SAFFL == "Y"', 'PARCAT1 == "OVERALL"', 'PARAMCD == "TDURD" | PARCAT2 == "Drug A"')
adex = z.df_explicit_na(adex)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.add_overall_col(lyt, label="All Patients")
lyt = z.split_rows_by(lyt, "PARAM", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Parameter")
lyt = z.analyze_vars(lyt, vars="AVAL", stats=["n", "mean_sd", "median", "range"], show_labels="hidden")

result = z.build_table(lyt, df=adex, alt_counts_df=adsl)

print(z.text(result))
