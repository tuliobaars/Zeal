# SPDX-License-Identifier: MIT
# Zeal: EGT02
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADEG = z.datasets("ADSL", "ADEG")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

adeg = z.filter(ADEG, 'SAFFL == "Y"', 'ONTRTFL == "Y"', 'PARAMCD %in% c("HR", "QT", "RR")')
adeg = z.df_explicit_na(adeg)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.split_rows_by(lyt, "PARAM", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Assessment")
lyt = z.count_abnormal(lyt, var="ANRIND", abnormal={"Low": "LOW", "High": "HIGH"}, exclude_base_abn=False)
lyt = z.append_topleft(lyt, "    Abnormality")

result = z.build_table(lyt, df=adeg, alt_counts_df=adsl)

print(z.text(result))
