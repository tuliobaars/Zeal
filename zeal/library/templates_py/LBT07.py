# SPDX-License-Identifier: MIT
# Zeal: LBT07
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADLB = z.datasets("ADSL", "ADLB")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

adlb = z.filter(ADLB, 'SAFFL == "Y"')

# worst grade in each direction (LOW/HIGH) per patient and parameter
adlb_out = z.h_adlb_abnormal_by_worst_grade(adlb)
adlb_out = z.filter(adlb_out, 'GRADE_DIR %in% c("LOW", "HIGH")')
adlb_out = z.mutate(adlb_out, GRADE_DIR='factor(GRADE_DIR, levels = c("LOW", "HIGH"))', GRADE_ANL='factor(GRADE_ANL, levels = c("0", "1", "2", "3", "4"))')
adlb_out = z.var_relabel(adlb_out, PARAM="Parameter", GRADE_DIR="Direction of Abnormality", GRADE_ANL="Highest NCI CTCAE Grade")
adlb_out = z.df_explicit_na(adlb_out)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.split_rows_by(lyt, "PARAM", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Parameter")
lyt = z.split_rows_by(lyt, "GRADE_DIR", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="  Direction of Abnormality")
lyt = z.count_abnormal_by_worst_grade(lyt, var="GRADE_ANL", variables={"id": "USUBJID", "param": "PARAM", "grade_dir": "GRADE_DIR"})
lyt = z.append_topleft(lyt, "    Highest NCI CTCAE Grade")

result = z.build_table(lyt, df=adlb_out, alt_counts_df=adsl)

print(z.text(result))
