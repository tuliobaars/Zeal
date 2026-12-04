# SPDX-License-Identifier: MIT
# Zeal: AET09
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

adae = z.filter(ADAE, 'SAFFL == "Y"', 'ANL01FL == "Y"', 'AEREL == "Y"')
adae = z.df_explicit_na(adae)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.add_overall_col(lyt, label="All Patients")
lyt = z.summarize_num_patients(lyt, var="USUBJID", stats=["unique", "nonunique"], labels={"unique": "Total number of patients with at least one adverse event related to study drug", "nonunique": "Overall total number of events related to study drug"})
lyt = z.split_rows_by(lyt, "AEBODSYS", child_labels="visible", nested=False, split_fun=z.fn("drop_split_levels"), indent_mod=-1, label_pos="topleft", split_label="Body System or Organ Class")
lyt = z.summarize_num_patients(lyt, var="USUBJID", stats=["unique", "nonunique"], labels={"unique": "Total number of patients with at least one adverse event related to study drug", "nonunique": "Total number of events related to study drug"})
lyt = z.count_occurrences(lyt, vars="AEDECOD", indent_mods=-1)
lyt = z.append_topleft(lyt, "  Dictionary-Derived Term")

result = z.build_table(lyt, df=adae, alt_counts_df=adsl)
result = z.prune_table(result)
result = z.sort_at_path(result, path="AEBODSYS", scorefun=z.fn("cont_n_allcols"))
result = z.sort_at_path(result, path=["AEBODSYS", "*", "AEDECOD"], scorefun=z.fn("score_occurrences"))

print(z.text(result))
