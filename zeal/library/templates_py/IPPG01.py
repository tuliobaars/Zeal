# SPDX-License-Identifier: MIT
# Zeal: IPPG01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADLB = z.datasets("ADLB")

adlb = z.filter(ADLB, 'SAFFL == "Y"', 'PARAMCD == "ALT"', 'AVISIT != "SCREENING"', 'ARMCD == "ARM A"')
adlb = z.mutate(adlb, AVISIT="droplevels(factor(AVISIT))")

# first 8 patients, for readability
adlb = z.filter(adlb, "USUBJID %in% head(unique(USUBJID), 8)")

result = z.g_ipp(df=adlb, xvar="AVISIT", yvar="AVAL", xlab="Visit", ylab=z.paste0("ALT (", z.R("adlb$AVALU[1]"), ")"), title="Individual patient plots (A: Drug X)", id_var="USUBJID", add_baseline_hline=True, yvar_baseline="BASE")

print(z.text(result))
