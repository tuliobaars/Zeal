# SPDX-License-Identifier: MIT
# Zeal: RSPT01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADRS = z.datasets("ADSL", "ADRS")

adsl = z.filter(ADSL, 'ITTFL == "Y"')
adsl = z.df_explicit_na(adsl)

adrs = z.filter(ADRS, 'ITTFL == "Y"', 'PARAMCD == "BESRSPI"')
adrs = z.mutate(adrs, is_rsp='AVALC %in% c("CR", "PR")', AVALC='factor(as.character(AVALC), levels = c("CR", "PR", "SD", "PD", "NE"))')
adrs = z.df_explicit_na(adrs)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, var="ARM", ref_group="B: Placebo")
lyt = z.estimate_proportion(lyt, vars="is_rsp", table_names="est_prop")
lyt = z.estimate_proportion_diff(lyt, vars="is_rsp", show_labels="visible", var_labels="Unstratified Analysis", table_names="est_prop_diff")
lyt = z.test_proportion_diff(lyt, vars="is_rsp", table_names="test_prop_diff")
lyt = z.estimate_odds_ratio(lyt, vars="is_rsp", table_names="est_or")
lyt = z.estimate_multinomial_response(lyt, var="AVALC")

result = z.build_table(lyt, df=adrs, alt_counts_df=adsl)

print(z.text(result))
