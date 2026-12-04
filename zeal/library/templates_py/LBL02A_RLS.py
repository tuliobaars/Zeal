# SPDX-License-Identifier: MIT
# Zeal: LBL02A_RLS
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADLB = z.datasets("ADLB")

# marked abnormalities: NCI CTCAE grade 3 or 4 (either direction)
adlb = z.filter(ADLB, 'SAFFL == "Y"', 'ONTRTFL == "Y"', 'as.character(ATOXGR) %in% c("3", "4", "-3", "-4")')
adlb = z.df_explicit_na(adlb)

out = z.mutate(adlb, CPID='paste(SITEID, SUBJID, sep = "/")', AVAL="round(AVAL, 2)")
out = z.select(out, "ACTARM", "CPID", "PARAM", "AVISIT", "ADY", "AVAL", "AVALU", "ATOXGR", "ANRIND")
out = z.arrange(out, "ACTARM", "CPID", "PARAM", "ADY")
out = z.var_relabel(out, ACTARM="Treatment", CPID="Center/Patient ID", PARAM="Laboratory Test", AVISIT="Analysis Visit", ADY="Study Day", AVAL="Result", AVALU="Unit", ATOXGR="NCI CTCAE Grade", ANRIND="Reference Range Indicator")

result = z.as_listing(out, key_cols=["ACTARM", "CPID", "PARAM"], disp_cols=z.names(out))

print(z.text(result))
