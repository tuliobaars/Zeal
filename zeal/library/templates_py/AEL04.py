# SPDX-License-Identifier: MIT
# Zeal: AEL04
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

adsl = z.filter(ADSL, 'SAFFL == "Y"', 'DTHFL == "Y"')
adsl = z.df_explicit_na(adsl)

out = z.mutate(adsl, CPID='paste(SITEID, SUBJID, sep = "/")', ASR='paste(AGE, substr(as.character(SEX), 1, 1), substr(as.character(RACE), 1, 1), sep = "/")', TRTSDT="as.Date(TRTSDTM)")
out = z.select(out, "ACTARM", "CPID", "ASR", "TRTSDT", "DTHADY", "LDDTHELD", "DTHCAUS")
out = z.arrange(out, "ACTARM", "CPID")
out = z.var_relabel(out, ACTARM="Treatment", CPID="Center/Patient ID", ASR="Age/Sex/Race", TRTSDT="Date of First Study Drug Administration", DTHADY="Day of Death", LDDTHELD="Days from Last Dose to Death", DTHCAUS="Cause of Death")

result = z.as_listing(out, key_cols=["ACTARM", "CPID", "ASR"], disp_cols=z.names(out))

print(z.text(result))
