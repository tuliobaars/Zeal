# SPDX-License-Identifier: MIT
# Zeal: DSL02
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

adsl = z.filter(ADSL, 'EOSSTT == "DISCONTINUED"')
adsl = z.df_explicit_na(adsl)

out = z.mutate(adsl, CPID='paste(SITEID, SUBJID, sep = "/")', ASR='paste(AGE, substr(as.character(SEX), 1, 1), substr(as.character(RACE), 1, 1), sep = "/")', EOSDT="as.Date(EOSDT)")
out = z.select(out, "ARM", "CPID", "ASR", "EOSDT", "EOSDY", "DCSREAS")
out = z.arrange(out, "ARM", "CPID")
out = z.var_relabel(out, ARM="Treatment", CPID="Center/Patient ID", ASR="Age/Sex/Race", EOSDT="Date of Discontinuation", EOSDY="Study Day of Discontinuation", DCSREAS="Reason for Discontinuation")

result = z.as_listing(out, key_cols=["ARM", "CPID", "ASR"], disp_cols=z.names(out))

print(z.text(result))
