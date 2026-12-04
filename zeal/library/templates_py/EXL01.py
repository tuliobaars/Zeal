# SPDX-License-Identifier: MIT
# Zeal: EXL01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADEX = z.datasets("ADEX")

adex = z.filter(ADEX, 'SAFFL == "Y"', 'PARCAT1 == "OVERALL"')
adex = z.df_explicit_na(adex)

out = z.mutate(adex, CPID='paste(SITEID, SUBJID, sep = "/")')
out = z.select(out, "ACTARM", "CPID", "PARCAT2", "PARAM", "AVAL", "AVALU")
out = z.arrange(out, "ACTARM", "CPID", "PARCAT2", "PARAM")
out = z.var_relabel(out, ACTARM="Treatment", CPID="Center/Patient ID", PARCAT2="Drug", PARAM="Parameter", AVAL="Value", AVALU="Unit")

result = z.as_listing(out, key_cols=["ACTARM", "CPID"], disp_cols=z.names(out))

print(z.text(result))
