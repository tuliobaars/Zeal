# SPDX-License-Identifier: MIT
# Zeal: LBL02B
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADLB = z.datasets("ADLB")

adlb = z.filter(ADLB, 'SAFFL == "Y"', 'ONTRTFL == "Y"', 'ANRIND %in% c("LOW", "HIGH")')
adlb = z.df_explicit_na(adlb)

out = z.mutate(adlb, CPID='paste(SITEID, SUBJID, sep = "/")', RESULT="paste(LBSTRESC, AVALU)", RANGE='paste(round(ANRLO, 2), "-", round(ANRHI, 2), AVALU)')
out = z.select(out, "ACTARM", "CPID", "LBCAT", "PARAM", "AVISIT", "ADY", "RESULT", "RANGE", "ANRIND")
out = z.arrange(out, "ACTARM", "CPID", "LBCAT", "PARAM", "ADY")
out = z.var_relabel(out, ACTARM="Treatment", CPID="Center/Patient ID", LBCAT="Category", PARAM="Laboratory Test", AVISIT="Analysis Visit", ADY="Study Day", RESULT="Result (Unit)", RANGE="Normal Range (Unit)", ANRIND="Abnormality")

result = z.as_listing(out, key_cols=["ACTARM", "CPID", "LBCAT", "PARAM"], disp_cols=z.names(out))

print(z.text(result))
