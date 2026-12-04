# SPDX-License-Identifier: MIT
# Zeal: AEL02
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADAE = z.datasets("ADAE")

adae = z.filter(ADAE, 'SAFFL == "Y"')
adae = z.df_explicit_na(adae)

out = z.mutate(adae, CPID='paste(SITEID, SUBJID, sep = "/")', ASR='paste(AGE, substr(as.character(SEX), 1, 1), substr(as.character(RACE), 1, 1), sep = "/")', DURATION="as.numeric(AENDY) - as.numeric(ASTDY) + 1", SERIOUS='ifelse(AESER == "Y", "Yes", "No")', RELATED='ifelse(AEREL == "Y", "Yes", "No")')
out = z.select(out, "ACTARM", "CPID", "ASR", "AEDECOD", "ASTDY", "DURATION", "SERIOUS", "AESEV", "RELATED", "AEOUT", "AEACN", "AETOXGR")
out = z.arrange(out, "ACTARM", "CPID", "ASTDY")
out = z.var_relabel(out, ACTARM="Treatment", CPID="Center/Patient ID", ASR="Age/Sex/Race", AEDECOD="Adverse Event MedDRA Preferred Term", ASTDY="Study Day of Onset", DURATION="AE Duration in Days", SERIOUS="Serious", AESEV="Most Extreme Intensity", RELATED="Caused by Study Drug", AEOUT="Outcome", AEACN="Action Taken with Study Drug", AETOXGR="NCI CTCAE Grade")

result = z.as_listing(out, key_cols=["ACTARM", "CPID", "ASR"], disp_cols=z.names(out))

print(z.text(result))
