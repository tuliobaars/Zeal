# SPDX-License-Identifier: MIT
# Zeal: LBT15
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADLB = z.datasets("ADSL", "ADLB")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

adlb = z.filter(ADLB, 'SAFFL == "Y"', 'ONTRTFL == "Y"')
adlb = z.mutate(adlb, SHIFT_LOW='BTOXGR %in% c("0", "-1", "-2") & ATOXGR %in% c("-3", "-4")', SHIFT_HIGH='BTOXGR %in% c("0", "1", "2") & ATOXGR %in% c("3", "4")')
adlb = z.var_relabel(adlb, SHIFT_LOW="Low: baseline grade 0-2 to grade 3-4", SHIFT_HIGH="High: baseline grade 0-2 to grade 3-4")
adlb = z.df_explicit_na(adlb)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.split_rows_by(lyt, "PARAM", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Parameter")
lyt = z.count_patients_with_flags(lyt, "USUBJID", flag_variables=["SHIFT_LOW", "SHIFT_HIGH"], denom="N_col")
lyt = z.append_topleft(lyt, "  Shift")

result = z.build_table(lyt, df=adlb, alt_counts_df=adsl)

print(z.text(result))
