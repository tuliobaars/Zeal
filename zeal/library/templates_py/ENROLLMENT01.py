# SPDX-License-Identifier: MIT
# Zeal: ENROLLMENT01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

adsl = z.filter(ADSL, 'ITTFL == "Y"')
adsl = z.df_explicit_na(adsl)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ARM")
lyt = z.add_overall_col(lyt, label="All Patients")
lyt = z.split_rows_by(lyt, "REGION1", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Region")
lyt = z.summarize_row_groups(lyt, label_fstr="%s")
lyt = z.split_rows_by(lyt, "COUNTRY", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="  Country")
lyt = z.summarize_row_groups(lyt, label_fstr="%s")
lyt = z.count_occurrences(lyt, vars="INVID", indent_mods=0)
lyt = z.append_topleft(lyt, "    Investigator Number")

result = z.build_table(lyt, df=adsl)

print(z.text(result))
