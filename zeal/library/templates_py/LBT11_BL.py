# SPDX-License-Identifier: MIT
# Zeal: LBT11_BL
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAETTE = z.datasets("ADSL", "ADAETTE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

anl = z.filter(ADAETTE, 'SAFFL == "Y"', 'PARAMCD == "HYSTTEBL"')
anl = z.mutate(anl, is_event="CNSR == 0")
anl = z.df_explicit_na(anl)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM", ref_group="B: Placebo")
lyt = z.analyze_vars(lyt, "is_event", stats="count_fraction", labels={"count_fraction": "Patients meeting Hy's law criteria (%)"}, show_labels="hidden", table_names="events")
lyt = z.surv_time(lyt, vars="AVAL", var_labels="Time to first increase", is_event="is_event", table_names="time")
lyt = z.coxph_pairwise(lyt, vars="AVAL", is_event="is_event", var_labels="Unstratified analysis", control=z.control_coxph(pval_method="log-rank"), table_names="coxph")

result = z.build_table(lyt, df=anl, alt_counts_df=adsl)

print(z.text(result))
