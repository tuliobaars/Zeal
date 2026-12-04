# SPDX-License-Identifier: MIT
# Zeal: AET04
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

adae = z.filter(ADAE, 'SAFFL == "Y"', 'ANL01FL == "Y"')
adae = z.mutate(adae, AETOXGR='factor(as.character(AETOXGR), levels = c("1", "2", "3", "4", "5"))')
adae = z.df_explicit_na(adae)

grade_groups = z.list(z.arg("- Any Grade -", ["1", "2", "3", "4", "5"]), z.arg("Grade 1-2", ["1", "2"]), z.arg("Grade 3-4", ["3", "4"]), z.arg("Grade 5", "5"))

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.add_overall_col(lyt, label="All Patients")
lyt = z.count_occurrences_by_grade(lyt, var="AETOXGR", grade_groups=grade_groups)
lyt = z.split_rows_by(lyt, "AEBODSYS", child_labels="visible", nested=True, split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Body System or Organ Class")
lyt = z.summarize_occurrences_by_grade(lyt, var="AETOXGR", grade_groups=grade_groups)
lyt = z.split_rows_by(lyt, "AEDECOD", child_labels="visible", nested=True, indent_mod=-1, split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Dictionary-Derived Term")
lyt = z.summarize_occurrences_by_grade(lyt, var="AETOXGR", grade_groups=grade_groups)
lyt = z.append_topleft(lyt, "                            Grade")

# the groups hold summary rows only: prune_table() would remove them all (drop_split_levels already leaves out the terms that do not occur)
result = z.build_table(lyt, df=adae, alt_counts_df=adsl)
result = z.sort_at_path(result, path="AEBODSYS", scorefun=z.fn("cont_n_allcols"), decreasing=True)
result = z.sort_at_path(result, path=["AEBODSYS", "*", "AEDECOD"], scorefun=z.fn("cont_n_allcols"), decreasing=True)

print(z.text(result))
