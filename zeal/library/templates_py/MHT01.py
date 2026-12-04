# SPDX-License-Identifier: MIT
# Zeal: MHT01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

# ADMH is not part of the app's data: synthetic example data for the same patients
admh = z.tlg_example_data("ADMH", adsl)
admh = z.df_explicit_na(admh)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ARM")
lyt = z.add_overall_col(lyt, label="All Patients")
lyt = z.summarize_num_patients(lyt, var="USUBJID", stats=["unique", "nonunique"], labels={"unique": "Total number of patients with at least one condition", "nonunique": "Total number of conditions"})
lyt = z.split_rows_by(lyt, "MHBODSYS", child_labels="visible", nested=False, split_fun=z.fn("drop_split_levels"), indent_mod=-1, label_pos="topleft", split_label="MedDRA System Organ Class")
lyt = z.summarize_num_patients(lyt, var="USUBJID", stats=["unique", "nonunique"], labels={"unique": "Total number of patients with at least one condition", "nonunique": "Total number of conditions"})
lyt = z.count_occurrences(lyt, vars="MHDECOD", indent_mods=-1)
lyt = z.append_topleft(lyt, "  MedDRA Preferred Term")

result = z.build_table(lyt, df=admh, alt_counts_df=adsl)
result = z.prune_table(result)

print(z.text(result))
