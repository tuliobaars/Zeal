# SPDX-License-Identifier: MIT
# Zeal: LBT04
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADLB = z.datasets("ADSL", "ADLB")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

adlb = z.filter(ADLB, 'SAFFL == "Y"', 'ONTRTFL == "Y"')
adlb = z.df_explicit_na(adlb)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.split_rows_by(lyt, "LBCAT", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Laboratory Category")
lyt = z.split_rows_by(lyt, "PARAM", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="  Parameter")
lyt = z.count_abnormal(lyt, var="ANRIND", abnormal={"Low": "LOW", "High": "HIGH"}, exclude_base_abn=True)
lyt = z.append_topleft(lyt, "    Direction of Abnormality")

result = z.build_table(lyt, df=adlb, alt_counts_df=adsl)

print(z.text(result))
