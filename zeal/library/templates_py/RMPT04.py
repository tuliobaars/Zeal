# SPDX-License-Identifier: MIT
# Zeal: RMPT04
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADEX = z.datasets("ADSL", "ADEX")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

adex = z.filter(ADEX, 'SAFFL == "Y"', 'PARAMCD == "TDURD"')
adex = z.var_relabel(adex, ETHNIC="Ethnicity")
adex = z.df_explicit_na(adex)
adex = z.mutate(adex, ETHNIC="droplevels(factor(ETHNIC))")

lyt = z.basic_table(show_colcounts=True, main_footer="* Patient time is the sum of exposure across all patients in days.")
lyt = z.analyze_patients_exposure_in_cols(lyt, var="ETHNIC", col_split=True, add_total_level=True, custom_label="Total patients number/person time*")
lyt = z.append_topleft(lyt, ["", "Ethnicity"])

result = z.build_table(lyt, df=adex, alt_counts_df=adsl)

print(z.text(result))
