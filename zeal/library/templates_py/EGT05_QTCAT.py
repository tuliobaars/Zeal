# SPDX-License-Identifier: MIT
# Zeal: EGT05_QTCAT
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADEG = z.datasets("ADSL", "ADEG")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

adeg = z.filter(ADEG, 'SAFFL == "Y"', 'PARAMCD == "QT"', 'ONTRTFL == "Y"', '!grepl("POST-BASELINE", AVISIT)')
adeg = z.mutate(adeg, AVALCAT1='cut(AVAL, breaks = c(-Inf, 450, 480, 500, Inf), labels = c("<=450 msec", ">450 to <=480 msec", ">480 to <=500 msec", ">500 msec"))', CHGCAT1='cut(CHG, breaks = c(-Inf, 30, 60, Inf), labels = c("<=30 msec", ">30 to <=60 msec", ">60 msec"))')
adeg = z.df_explicit_na(adeg)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.split_rows_by(lyt, "AVISIT", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Analysis Visit")
lyt = z.analyze_vars(lyt, vars=["AVALCAT1", "CHGCAT1"], var_labels=["Value at Visit", "Change from Baseline"], stats="count_fraction")
lyt = z.append_topleft(lyt, "  QT Duration (msec)")

result = z.build_table(lyt, df=adeg, alt_counts_df=adsl)

print(z.text(result))
