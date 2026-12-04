# SPDX-License-Identifier: MIT
# Zeal: LBL02A
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADLB = z.datasets("ADLB")

adlb = z.filter(ADLB, 'SAFFL == "Y"', 'ONTRTFL == "Y"', 'ANRIND %in% c("LOW", "HIGH")')
adlb = z.df_explicit_na(adlb)

out = z.mutate(adlb, CPID='paste(SITEID, SUBJID, sep = "/")', AVAL="round(AVAL, 2)", RANGE='paste(round(ANRLO, 2), "-", round(ANRHI, 2))')
out = z.select(out, "ACTARM", "CPID", "PARAM", "AVISIT", "ADY", "AVAL", "AVALU", "RANGE", "ANRIND")
out = z.arrange(out, "ACTARM", "CPID", "PARAM", "ADY")
out = z.var_relabel(out, ACTARM="Treatment", CPID="Center/Patient ID", PARAM="Laboratory Test", AVISIT="Analysis Visit", ADY="Study Day", AVAL="Result", AVALU="Unit", RANGE="Normal Range", ANRIND="Abnormality")

result = z.as_listing(out, key_cols=["ACTARM", "CPID", "PARAM"], disp_cols=z.names(out))

print(z.text(result))
