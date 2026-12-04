# SPDX-License-Identifier: MIT
# Zeal: CML02A_GL
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADCM = z.datasets("ADCM")

adcm = z.filter(ADCM, 'SAFFL == "Y"')
adcm = z.df_explicit_na(adcm)

out = z.select(adcm, "ATC2", "CMDECOD", "CMTRT")
out = z.distinct(out)
out = z.arrange(out, "ATC2", "CMDECOD", "CMTRT")
out = z.var_relabel(out, ATC2="ATC Class Level 2", CMDECOD="WHODrug Preferred Name", CMTRT="Investigator-Specified Treatment Term")

result = z.as_listing(out, key_cols=["ATC2", "CMDECOD"], disp_cols=z.names(out))

print(z.text(result))
