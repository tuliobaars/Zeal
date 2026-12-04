# SPDX-License-Identifier: MIT
# Zeal: CMT01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADCM = z.datasets("ADSL", "ADCM")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

adcm = z.filter(ADCM, 'SAFFL == "Y"', 'ATIREL == "CONCOMITANT"')
adcm = z.df_explicit_na(adcm)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.add_overall_col(lyt, label="All Patients")
lyt = z.summarize_num_patients(lyt, var="USUBJID", stats=["unique", "nonunique"], labels={"unique": "Total number of patients with at least one treatment", "nonunique": "Total number of treatments"})
lyt = z.split_rows_by(lyt, "CMCLAS", child_labels="visible", nested=False, split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Medication Class")
lyt = z.summarize_num_patients(lyt, var="USUBJID", stats=["unique", "nonunique"], labels={"unique": "Total number of patients with at least one treatment", "nonunique": "Total number of treatments"})
lyt = z.count_occurrences(lyt, vars="CMDECOD", indent_mods=-1)
lyt = z.append_topleft(lyt, "  Other Treatment")

result = z.build_table(lyt, df=adcm, alt_counts_df=adsl)
result = z.prune_table(result)
result = z.sort_at_path(result, path="CMCLAS", scorefun=z.fn("cont_n_allcols"))
result = z.sort_at_path(result, path=["CMCLAS", "*", "CMDECOD"], scorefun=z.fn("score_occurrences"))

print(z.text(result))
