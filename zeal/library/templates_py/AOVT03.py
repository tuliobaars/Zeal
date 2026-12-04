# SPDX-License-Identifier: MIT
# Zeal: AOVT03
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADQS = z.datasets("ADSL", "ADQS")

adsl = z.filter(ADSL, 'ITTFL == "Y"')
adsl = z.df_explicit_na(adsl)

adqs = z.filter(ADQS, 'ITTFL == "Y"')
adqs = z.mutate(adqs, ARMCD='factor(as.character(ARMCD), levels = c("ARM B", "ARM A", "ARM C"))')
adqs = z.df_explicit_na(adqs)

adqs_f = z.filter(adqs, 'AVISIT == "WEEK 1 DAY 8"', 'PARAMCD == "FKSI-FWB"')

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ARMCD", ref_group="ARM B")
lyt = z.summarize_ancova(lyt, vars="CHG", variables={"arm": "ARMCD", "covariates": ["BASE", "STRATA1"]}, conf_level=0.95, var_labels="Without interaction", table_names="main")
lyt = z.summarize_ancova(lyt, vars="CHG", variables={"arm": "ARMCD", "covariates": ["BASE", "STRATA1", "ARMCD*BASE"]}, conf_level=0.95, var_labels="With treatment-by-baseline interaction", table_names="interaction")

result = z.build_table(lyt, df=adqs_f, alt_counts_df=adsl)

print(z.text(result))
