# SPDX-License-Identifier: MIT
# Zeal: RMPT03
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADEX = z.datasets("ADSL", "ADEX")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

adex = z.filter(ADEX, 'SAFFL == "Y"', 'PARAMCD == "TDURD"')
adex = z.mutate(adex, AGEGR='cut(AGE, breaks = c(0, 18, 65, Inf), right = FALSE, labels = c("<18", "18 - 64", ">=65"))', SEX="droplevels(factor(SEX))")
adex = z.var_relabel(adex, AGEGR="Age group (years)")
adex = z.df_explicit_na(adex)

lyt = z.basic_table(show_colcounts=True, main_footer="* Patient time is the sum of exposure across all patients in days.")
lyt = z.split_cols_by(lyt, "SEX", split_fun=z.add_overall_level("Total", first=False))
lyt = z.analyze_patients_exposure_in_cols(lyt, var="AGEGR", col_split=True, add_total_level=True, custom_label="Total patients number/person time*")
lyt = z.append_topleft(lyt, ["", "Age group (years)"])

result = z.build_table(lyt, df=adex, alt_counts_df=adsl)

print(z.text(result))
