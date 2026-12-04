# SPDX-License-Identifier: MIT
# Zeal: DORT01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADTTE = z.datasets("ADSL", "ADTTE")

adsl = z.filter(ADSL, 'ITTFL == "Y"')
adsl = z.df_explicit_na(adsl)

adtte = z.filter(ADTTE, 'ITTFL == "Y"', 'PARAMCD == "CRSD"')
adtte = z.mutate(adtte, AVAL="day2month(AVAL)", is_event="CNSR == 0", is_not_event="CNSR == 1")
adtte = z.df_explicit_na(adtte)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, var="ARM", ref_group="B: Placebo")
lyt = z.analyze_vars(lyt, "is_event", stats="count_fraction", labels={"count_fraction": "Patients with event (%)"}, show_labels="hidden", table_names="events")
lyt = z.analyze_vars(lyt, "is_not_event", stats="count_fraction", labels={"count_fraction": "Patients without event (%)"}, show_labels="hidden", table_names="non_events")
lyt = z.surv_time(lyt, vars="AVAL", var_labels="Duration of Confirmed Response (Months)", is_event="is_event", table_names="time_to_event")
lyt = z.coxph_pairwise(lyt, vars="AVAL", is_event="is_event", var_labels="Unstratified Analysis", control=z.control_coxph(pval_method="log-rank"), table_names="coxph_unstratified")
lyt = z.coxph_pairwise(lyt, vars="AVAL", is_event="is_event", var_labels="Stratified Analysis", strata=["STRATA1", "STRATA2"], control=z.control_coxph(pval_method="log-rank"), table_names="coxph_stratified")
lyt = z.surv_timepoint(lyt, vars="AVAL", var_labels="Months", time_point=12.0, is_event="is_event", method="both", control=z.control_surv_timepoint())

result = z.build_table(lyt, df=adtte, alt_counts_df=adsl)

print(z.text(result))
