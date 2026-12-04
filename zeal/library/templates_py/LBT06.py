# SPDX-License-Identifier: MIT
# Zeal: LBT06
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADLB = z.datasets("ADSL", "ADLB")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

adlb = z.filter(ADLB, 'SAFFL == "Y"', 'ONTRTFL == "Y"')
adlb = z.df_explicit_na(adlb)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.split_rows_by(lyt, "PARAM", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Parameter")
lyt = z.split_rows_by(lyt, "AVISIT", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="  Visit")
lyt = z.count_abnormal_by_baseline(lyt, var="ANRIND", abnormal={"Low": "LOW", "High": "HIGH"})
lyt = z.append_topleft(lyt, "    Abnormality at Visit / Baseline Status")

result = z.build_table(lyt, df=adlb, alt_counts_df=adsl)

print(z.text(result))
