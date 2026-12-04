# SPDX-License-Identifier: MIT
# Zeal: MNG01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADLB = z.datasets("ADSL", "ADLB")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

adlb = z.filter(ADLB, 'SAFFL == "Y"', 'PARAMCD == "ALT"', 'AVISIT != "SCREENING"')
adlb = z.mutate(adlb, AVISIT="droplevels(factor(AVISIT))")
adlb = z.df_explicit_na(adlb)

result = z.g_lineplot(df=adlb, alt_counts_df=adsl, variables=z.control_lineplot_vars(group_var="ACTARM"), mid="mean", interval="mean_ci", title="Mean and 95% CI of ALT by visit")

print(z.text(result))
