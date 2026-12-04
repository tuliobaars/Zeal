# SPDX-License-Identifier: MIT
# Zeal: AET04_PI
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

adae = z.filter(ADAE, 'SAFFL == "Y"', 'ANL01FL == "Y"')
adae = z.mutate(adae, AETOXGR='factor(as.character(AETOXGR), levels = c("1", "2", "3", "4", "5"))')
adae = z.df_explicit_na(adae)

# preferred terms reported in at least 10% of the patients of any arm
n_arm = z.count(adsl, "ACTARM", name="N")

pt_10 = z.distinct(adae, "USUBJID", "ACTARM", "AEDECOD")
pt_10 = z.count(pt_10, "ACTARM", "AEDECOD", name="n")
pt_10 = z.left_join(pt_10, n_arm, by="ACTARM")
pt_10 = z.filter(pt_10, "n/N >= 0.1")
pt_10 = z.pull(pt_10, "AEDECOD")
pt_10 = z.as_character(pt_10)
pt_10 = z.unique(pt_10)

adae_pi = z.filter(adae, "AEDECOD %in% pt_10")

grade_groups = z.list(z.arg("- Any Grade -", ["1", "2", "3", "4", "5"]), z.arg("Grade 1-2", ["1", "2"]), z.arg("Grade 3-4", ["3", "4"]), z.arg("Grade 5", "5"))

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.add_overall_col(lyt, label="All Patients")
lyt = z.split_rows_by(lyt, "AEBODSYS", child_labels="visible", nested=True, split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Body System or Organ Class")
lyt = z.split_rows_by(lyt, "AEDECOD", child_labels="visible", nested=True, split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Dictionary-Derived Term")
lyt = z.summarize_occurrences_by_grade(lyt, var="AETOXGR", grade_groups=grade_groups)
lyt = z.append_topleft(lyt, "                            Grade")

# the groups hold summary rows only: prune_table() would remove them all (drop_split_levels already leaves out the terms that do not occur)
result = z.build_table(lyt, df=adae_pi, alt_counts_df=adsl)

print(z.text(result))
