# SPDX-License-Identifier: MIT
# Zeal: EGL01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADEG = z.datasets("ADEG")

adeg = z.filter(ADEG, 'SAFFL == "Y"', 'PARAMCD %in% c("HR", "QT", "RR")', '!grepl("POST-BASELINE", AVISIT)')
adeg = z.df_explicit_na(adeg)

out = z.mutate(adeg, CPID='paste(SITEID, SUBJID, sep = "/")', AVAL="round(AVAL, 1)")
out = z.select(out, "ACTARM", "CPID", "AVISIT", "ADY", "PARAMCD", "AVAL")
out = z.pivot_wider(out, names_from="PARAMCD", values_from="AVAL", values_fn=z.R("dplyr::first"))
out = z.arrange(out, "ACTARM", "CPID", "ADY")
out = z.var_relabel(out, ACTARM="Treatment", CPID="Center/Patient ID", AVISIT="Analysis Visit", ADY="Study Day", HR="Heart Rate (beats/min)", QT="QT Duration (msec)", RR="RR Duration (msec)")

result = z.as_listing(out, key_cols=["ACTARM", "CPID"], disp_cols=z.names(out))

print(z.text(result))
