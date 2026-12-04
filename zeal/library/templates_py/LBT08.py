# SPDX-License-Identifier: MIT
# Zeal: LBT08
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADLB = z.datasets("ADSL", "ADLB")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

# direction of clinical interest per parameter: B = both, L = low, H = high
adlb = z.filter(ADLB, 'SAFFL == "Y"')
adlb = z.mutate(adlb, GRADDR='case_when(PARAMCD == "ALT" ~ "B", PARAMCD == "CRP" ~ "L", PARAMCD == "IGA" ~ "H")')
adlb = z.filter(adlb, "!is.na(GRADDR)")

# the direction ("High" / "Low") must be text for count_abnormal_lab_worsen_by_baseline()
df = z.h_adlb_worsen(adlb, worst_flag_low={"WGRLOFL": "Y"}, worst_flag_high={"WGRHIFL": "Y"}, direction_var="GRADDR")
df = z.mutate(df, GRADDR="as.character(GRADDR)")

# no split_fun here: drop_split_levels would turn GRADDR back into a factor
lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.split_rows_by(lyt, "PARAMCD", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Laboratory Test")
lyt = z.split_rows_by(lyt, "GRADDR", label_pos="topleft", split_label="  Direction of Abnormality")
lyt = z.count_abnormal_lab_worsen_by_baseline(lyt, var="ATOXGR", variables={"id": "USUBJID", "baseline_var": "BTOXGR", "direction_var": "GRADDR"})
lyt = z.append_topleft(lyt, "    Highest NCI CTCAE Grade")

result = z.build_table(lyt, df=df, alt_counts_df=adsl)

print(z.text(result))
