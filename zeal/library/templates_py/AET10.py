# SPDX-License-Identifier: MIT
# Zeal: AET10
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

adae = z.filter(ADAE, 'SAFFL == "Y"', 'ANL01FL == "Y"')
adae = z.df_explicit_na(adae)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.add_overall_col(lyt, label="All Patients")
lyt = z.count_occurrences(lyt, vars="AEDECOD")
lyt = z.append_topleft(lyt, "Dictionary-Derived Term")

result = z.build_table(lyt, df=adae, alt_counts_df=adsl)
result = z.prune_table(result, z.keep_rows(z.has_fraction_in_any_col(atleast=0.05)))
result = z.sort_at_path(result, path="AEDECOD", scorefun=z.fn("score_occurrences"))

print(z.text(result))
