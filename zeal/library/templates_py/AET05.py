# SPDX-License-Identifier: MIT
# Zeal: AET05
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAETTE = z.datasets("ADSL", "ADAETTE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

adaette = z.filter(ADAETTE, 'SAFFL == "Y"', 'PARAMCD %in% c("AETTE1", "AETTE2", "AETTE3")')
adaette = z.mutate(adaette, is_event="CNSR == 0", n_events="as.integer(is_event)")
adaette = z.df_explicit_na(adaette)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.add_overall_col(lyt, label="All Patients")
lyt = z.split_rows_by(lyt, "PARAM", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Parameter")
lyt = z.estimate_incidence_rate(lyt, vars="AVAL", n_events="n_events", control=z.control_incidence_rate(num_pt_year=100.0))

result = z.build_table(lyt, df=adaette, alt_counts_df=adsl)

print(z.text(result))
