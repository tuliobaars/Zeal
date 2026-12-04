# SPDX-License-Identifier: MIT
# Zeal: RATET01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADTTE = z.datasets("ADSL", "ADTTE")

adsl = z.filter(ADSL, 'ITTFL == "Y"')
adsl = z.df_explicit_na(adsl)

# TNE: total number of exacerbations; lgTMATRSK: log of the time at risk
anl = z.filter(ADTTE, 'ITTFL == "Y"', 'PARAMCD == "TNE"')
anl = z.mutate(anl, ARM='factor(as.character(ARM), levels = c("B: Placebo", "A: Drug X", "C: Combination"))')
anl = z.df_explicit_na(anl)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ARM", ref_group="B: Placebo")
lyt = z.analyze_vars(lyt, "AVAL", var_labels="Number of events", stats=["n", "mean_sd", "median", "range"], show_labels="visible", table_names="events")
lyt = z.summarize_glm_count(lyt, vars="AVAL", variables={"arm": "ARM", "offset": "lgTMATRSK", "covariates": None}, conf_level=0.95, distribution="poisson", rate_mean_method="emmeans", var_labels="Unadjusted rate (per year)", table_names="unadjusted", stats=["rate", "rate_ci", "rate_ratio", "rate_ratio_ci", "pval"])

result = z.build_table(lyt, df=anl, alt_counts_df=adsl)

print(z.text(result))
