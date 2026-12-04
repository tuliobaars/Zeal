# SPDX-License-Identifier: MIT
# Zeal: DSL01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADAE = z.datasets("ADAE")

adae = z.filter(ADAE, 'SAFFL == "Y"', 'AEACN == "DRUG WITHDRAWN"')
adae = z.df_explicit_na(adae)

out = z.mutate(adae, CPID='paste(SITEID, SUBJID, sep = "/")', ASR='paste(AGE, substr(as.character(SEX), 1, 1), substr(as.character(RACE), 1, 1), sep = "/")', TRTSDT="as.Date(TRTSDTM)")
out = z.select(out, "ACTARM", "CPID", "ASR", "TRTSDT", "AEDECOD", "ASTDY", "AETOXGR", "AEOUT")
out = z.arrange(out, "ACTARM", "CPID", "ASTDY")
out = z.var_relabel(out, ACTARM="Treatment", CPID="Center/Patient ID", ASR="Age/Sex/Race", TRTSDT="Date of First Study Drug Administration", AEDECOD="Adverse Event Preferred Term", ASTDY="Study Day of Onset", AETOXGR="NCI CTCAE Grade", AEOUT="Outcome")

result = z.as_listing(out, key_cols=["ACTARM", "CPID", "ASR"], disp_cols=z.names(out))

print(z.text(result))
