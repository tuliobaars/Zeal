# SPDX-License-Identifier: MIT
# Zeal: ADAL01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

# ADAB is not part of the app's data: synthetic example data for the same patients
adab = z.tlg_example_data("ADAB", adsl)
adab = z.df_explicit_na(adab)

out = z.select(adab, 'any_of(c("ARM", "USUBJID", "AVISIT", "PARAM", "AVALC", "AVAL", "AVALU"))')
out = z.arrange(out, "ARM", "USUBJID")
out = z.var_relabel(out, ARM="Treatment Group", USUBJID="Patient ID")

result = z.as_listing(out, key_cols=["ARM", "USUBJID"], disp_cols=z.names(out))

print(z.text(result))
