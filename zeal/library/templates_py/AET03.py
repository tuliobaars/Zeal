# SPDX-License-Identifier: MIT
# Zeal: AET03
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

adae = z.filter(ADAE, 'SAFFL == "Y"', 'ANL01FL == "Y"')
adae = z.mutate(adae, AESEV='factor(as.character(AESEV), levels = c("MILD", "MODERATE", "SEVERE"))')
adae = z.df_explicit_na(adae)

grade_groups = z.list(z.arg("- Any Intensity -", ["MILD", "MODERATE", "SEVERE"]))

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.add_overall_col(lyt, label="All Patients")
lyt = z.count_occurrences_by_grade(lyt, var="AESEV", grade_groups=grade_groups)
lyt = z.split_rows_by(lyt, "AEBODSYS", child_labels="visible", nested=True, split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Body System or Organ Class")
lyt = z.summarize_occurrences_by_grade(lyt, var="AESEV", grade_groups=grade_groups)
lyt = z.split_rows_by(lyt, "AEDECOD", child_labels="visible", nested=True, indent_mod=-1, split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Dictionary-Derived Term")
lyt = z.summarize_occurrences_by_grade(lyt, var="AESEV", grade_groups=grade_groups)
lyt = z.append_topleft(lyt, "                            Intensity")

# the groups hold summary rows only: prune_table() would remove them all (drop_split_levels already leaves out the terms that do not occur)
result = z.build_table(lyt, df=adae, alt_counts_df=adsl)
result = z.sort_at_path(result, path="AEBODSYS", scorefun=z.fn("cont_n_allcols"), decreasing=True)
result = z.sort_at_path(result, path=["AEBODSYS", "*", "AEDECOD"], scorefun=z.fn("cont_n_allcols"), decreasing=True)

print(z.text(result))
