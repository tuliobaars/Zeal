# SPDX-License-Identifier: MIT
# Zeal: CML02B_GL
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADCM = z.datasets("ADCM")

adcm = z.filter(ADCM, 'SAFFL == "Y"')
adcm = z.df_explicit_na(adcm)

out = z.select(adcm, "ATC1", "ATC2", "ATC3", "CMDECOD", "CMTRT")
out = z.distinct(out)
out = z.arrange(out, "ATC1", "ATC2", "ATC3", "CMDECOD", "CMTRT")
out = z.var_relabel(out, ATC1="ATC Class Level 1", ATC2="ATC Class Level 2", ATC3="ATC Class Level 3", CMDECOD="WHODrug Preferred Name", CMTRT="Investigator-Specified Treatment Term")

result = z.as_listing(out, key_cols=["ATC1", "ATC2", "ATC3", "CMDECOD"], disp_cols=z.names(out))

print(z.text(result))
