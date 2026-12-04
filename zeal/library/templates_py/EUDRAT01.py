# SPDX-License-Identifier: MIT
# Zeal: EUDRAT01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

adae = z.filter(ADAE, 'SAFFL == "Y"', 'ANL01FL == "Y"', 'AESER == "N"')
adae = z.df_explicit_na(adae)

# non-serious preferred terms reported in at least 5% of the patients of any arm
n_arm = z.count(adsl, "ACTARM", name="N")

pt_5 = z.distinct(adae, "USUBJID", "ACTARM", "AEDECOD")
pt_5 = z.count(pt_5, "ACTARM", "AEDECOD", name="n")
pt_5 = z.left_join(pt_5, n_arm, by="ACTARM")
pt_5 = z.filter(pt_5, "n/N >= 0.05")
pt_5 = z.pull(pt_5, "AEDECOD")
pt_5 = z.as_character(pt_5)
pt_5 = z.unique(pt_5)

adae_5 = z.filter(adae, "AEDECOD %in% pt_5")

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.summarize_num_patients(lyt, var="USUBJID", stats=["unique", "nonunique"], labels={"unique": "Total number of patients with at least one non-serious AE (≥ 5%)", "nonunique": "Total number of non-serious AEs"})
lyt = z.split_rows_by(lyt, "AEBODSYS", child_labels="visible", nested=False, split_fun=z.fn("drop_split_levels"), indent_mod=-1, label_pos="topleft", split_label="Body System or Organ Class")
lyt = z.summarize_num_patients(lyt, var="USUBJID", stats=["unique", "nonunique"], labels={"unique": "Patients with at least one event", "nonunique": "Number of events"})
lyt = z.count_occurrences(lyt, vars="AEDECOD", indent_mods=-1)
lyt = z.append_topleft(lyt, "  Dictionary-Derived Term")

result = z.build_table(lyt, df=adae_5, alt_counts_df=adsl)
result = z.prune_table(result)
result = z.sort_at_path(result, path=["AEBODSYS", "*", "AEDECOD"], scorefun=z.fn("score_occurrences"))

print(z.text(result))
