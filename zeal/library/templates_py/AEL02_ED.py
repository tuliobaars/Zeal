# SPDX-License-Identifier: MIT
# Zeal: AEL02_ED
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADAE = z.datasets("ADAE")

adae = z.filter(ADAE, 'SAFFL == "Y"')
adae = z.df_explicit_na(adae)

out = z.mutate(adae, CPID='paste(SITEID, SUBJID, sep = "/")', ASR='paste(AGE, substr(as.character(SEX), 1, 1), substr(as.character(RACE), 1, 1), sep = "/")', DURATION="as.numeric(AENDY) - as.numeric(ASTDY) + 1", SERIOUS='ifelse(AESER == "Y", "Yes", "No")', RELATED='ifelse(AEREL == "Y", "Yes", "No")')
out = z.select(out, "ACTARM", "CPID", "ASR", "TRT01A", "TRT02A", "AEDECOD", "ASTDY", "DURATION", "SERIOUS", "AESEV", "RELATED", "AEOUT", "AEACN")
out = z.arrange(out, "ACTARM", "CPID", "ASTDY")
out = z.var_relabel(out, ACTARM="Treatment", CPID="Center/Patient ID", ASR="Age/Sex/Race", TRT01A="Actual Treatment, Period 1", TRT02A="Actual Treatment, Period 2", AEDECOD="Adverse Event MedDRA Preferred Term", ASTDY="Study Day of Onset", DURATION="AE Duration in Days", SERIOUS="Serious", AESEV="Most Extreme Intensity", RELATED="Caused by Study Drug", AEOUT="Outcome", AEACN="Action Taken with Study Drug")

result = z.as_listing(out, key_cols=["ACTARM", "CPID", "ASR"], disp_cols=z.names(out))

print(z.text(result))
