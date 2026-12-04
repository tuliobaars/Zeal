# SPDX-License-Identifier: MIT
# Zeal: LBL01_RLS
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADLB = z.datasets("ADLB")

adlb = z.filter(ADLB, 'SAFFL == "Y"', '!as.character(ATOXGR) %in% c("0", NA)')
adlb = z.df_explicit_na(adlb)

out = z.mutate(adlb, CPID='paste(SITEID, SUBJID, sep = "/")', AVAL="round(AVAL, 2)")
out = z.select(out, "ACTARM", "CPID", "PARAM", "AVISIT", "ADY", "AVAL", "AVALU", "BTOXGR", "ATOXGR")
out = z.arrange(out, "ACTARM", "CPID", "PARAM", "ADY")
out = z.var_relabel(out, ACTARM="Treatment", CPID="Center/Patient ID", PARAM="Laboratory Test", AVISIT="Analysis Visit", ADY="Study Day", AVAL="Result", AVALU="Unit", BTOXGR="Baseline NCI CTCAE Grade", ATOXGR="NCI CTCAE Grade")

result = z.as_listing(out, key_cols=["ACTARM", "CPID", "PARAM"], disp_cols=z.names(out))

print(z.text(result))
