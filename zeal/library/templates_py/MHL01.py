# SPDX-License-Identifier: MIT
# Zeal: MHL01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

admh = z.tlg_example_data("ADMH", adsl)
admh = z.df_explicit_na(admh)

out = z.mutate(admh, CPID='paste(SITEID, SUBJID, sep = "/")')
out = z.select(out, 'any_of(c("ARM", "CPID", "MHBODSYS", "MHDECOD", "MHTERM", "ASTDY", "AENDY", "ATIREL"))')
out = z.arrange(out, "ARM", "CPID")
out = z.var_relabel(out, ARM="Treatment", CPID="Center/Patient ID")

result = z.as_listing(out, key_cols=["ARM", "CPID"], disp_cols=z.names(out))

print(z.text(result))
