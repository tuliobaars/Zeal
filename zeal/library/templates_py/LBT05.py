# SPDX-License-Identifier: MIT
# Zeal: LBT05
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADLB = z.datasets("ADSL", "ADLB")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

# ADLB has no marked-abnormality category: simulate AVALCAT1 as in the catalog
z.R('set.seed(1, kind = "Mersenne-Twister")')

adlb = z.filter(ADLB, 'SAFFL == "Y"', 'ONTRTFL == "Y"', 'ANRIND %in% c("LOW", "HIGH")')
adlb = z.mutate(adlb, abn_dir='factor(ifelse(ANRIND == "LOW", "Low", "High"), levels = c("Low", "High"))', AVALCAT1='factor(sample(c("LAST", "REPLICATED", "SINGLE"), n(), replace = TRUE), levels = c("LAST", "REPLICATED", "SINGLE"))')
adlb = z.df_explicit_na(adlb)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.split_rows_by(lyt, "PARAM", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Parameter")
lyt = z.summarize_num_patients(lyt, var="USUBJID", stats="unique_count")
lyt = z.split_rows_by(lyt, "abn_dir", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="  Direction of Abnormality")
lyt = z.count_abnormal_by_marked(lyt, var="AVALCAT1", variables={"id": "USUBJID", "param": "PARAM", "direction": "abn_dir"})

result = z.build_table(lyt, df=adlb, alt_counts_df=adsl)

print(z.text(result))
