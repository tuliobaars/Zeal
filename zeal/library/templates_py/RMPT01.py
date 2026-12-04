# SPDX-License-Identifier: MIT
# Zeal: RMPT01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADEX = z.datasets("ADSL", "ADEX")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

adex = z.filter(ADEX, 'SAFFL == "Y"', 'PARAMCD == "TDURD"')
adex = z.mutate(adex, AVALCAT1='cut(AVAL, breaks = c(0, 30, 90, 180, Inf), right = FALSE, labels = c("< 1 month", "1 to <3 months", "3 to <6 months", ">=6 months"))')
adex = z.var_relabel(adex, AVALCAT1="Duration of exposure")
adex = z.df_explicit_na(adex)

lyt = z.basic_table(show_colcounts=True, main_footer="* Patient time is the sum of exposure across all patients in days.")
lyt = z.analyze_patients_exposure_in_cols(lyt, var="AVALCAT1", col_split=True, add_total_level=True, custom_label="Total patients number/person time*")
lyt = z.append_topleft(lyt, ["", "Duration of exposure"])

result = z.build_table(lyt, df=adex, alt_counts_df=adsl)

print(z.text(result))
