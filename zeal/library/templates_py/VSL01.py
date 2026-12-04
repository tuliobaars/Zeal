# SPDX-License-Identifier: MIT
# Zeal: VSL01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADVS = z.datasets("ADVS")

advs = z.filter(ADVS, 'SAFFL == "Y"')
advs = z.df_explicit_na(advs)

out = z.mutate(advs, CPID='paste(SITEID, SUBJID, sep = "/")', AVAL="round(AVAL, 1)")
out = z.select(out, "ACTARM", "CPID", "AVISIT", "ADY", "PARAMCD", "AVAL")
out = z.pivot_wider(out, names_from="PARAMCD", values_from="AVAL", values_fn=z.R("dplyr::first"))
out = z.arrange(out, "ACTARM", "CPID", "ADY")
out = z.var_relabel(out, ACTARM="Treatment", CPID="Center/Patient ID", AVISIT="Analysis Visit", ADY="Study Day")

result = z.as_listing(out, key_cols=["ACTARM", "CPID"], disp_cols=z.names(out))

print(z.text(result))
