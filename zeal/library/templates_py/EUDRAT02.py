# SPDX-License-Identifier: MIT
# Zeal: EUDRAT02
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

adae = z.filter(ADAE, 'SAFFL == "Y"', 'ANL01FL == "Y"', 'AESER == "Y"')
adae = z.mutate(adae, SER="TRUE", SERFATAL='AESDTH == "Y"', SERREL='AEREL == "Y"')
adae = z.var_relabel(adae, SER="Serious AEs", SERFATAL="Fatal serious AEs", SERREL="Serious AEs related to study medication")
adae = z.df_explicit_na(adae)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.split_rows_by(lyt, "AEBODSYS", child_labels="visible", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Body System or Organ Class")
lyt = z.split_rows_by(lyt, "AEDECOD", child_labels="visible", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="  Dictionary-Derived Term")
lyt = z.count_patients_with_flags(lyt, "USUBJID", flag_variables=["SER", "SERFATAL", "SERREL"], denom="N_col")

result = z.build_table(lyt, df=adae, alt_counts_df=adsl)
result = z.prune_table(result)

print(z.text(result))
