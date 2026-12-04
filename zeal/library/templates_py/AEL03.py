# SPDX-License-Identifier: MIT
# Zeal: AEL03
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADAE = z.datasets("ADAE")

adae = z.filter(ADAE, 'SAFFL == "Y"', 'AESER == "Y"')
adae = z.df_explicit_na(adae)

out = z.mutate(adae, CPID='paste(SITEID, SUBJID, sep = "/")', ASR='paste(AGE, substr(as.character(SEX), 1, 1), substr(as.character(RACE), 1, 1), sep = "/")', DURATION="as.numeric(AENDY) - as.numeric(ASTDY) + 1", SERCRIT='trimws(paste(ifelse(AESDTH == "Y", "1", ""), ifelse(AESLIFE == "Y", "2", ""), ifelse(AESHOSP == "Y", "3", ""), ifelse(AESDISAB == "Y", "4", ""), ifelse(AESCONG == "Y", "5", ""), ifelse(AESMIE == "Y", "6", "")))', RELATED='ifelse(AEREL == "Y", "Yes", "No")')
out = z.select(out, "ACTARM", "CPID", "ASR", "AEDECOD", "ASTDY", "DURATION", "AESEV", "AETOXGR", "SERCRIT", "RELATED", "AEOUT", "AEACN")
out = z.arrange(out, "ACTARM", "CPID", "ASTDY")
out = z.var_relabel(out, ACTARM="Treatment", CPID="Center/Patient ID", ASR="Age/Sex/Race", AEDECOD="Adverse Event MedDRA Preferred Term", ASTDY="Study Day of Onset", DURATION="AE Duration in Days", AESEV="Most Extreme Intensity", AETOXGR="NCI CTCAE Grade", SERCRIT="Serious criteria (1 death, 2 life-threatening, 3 hospitalisation, 4 disability, 5 congenital anomaly, 6 other)", RELATED="Caused by Study Drug", AEOUT="Outcome", AEACN="Action Taken with Study Drug")

result = z.as_listing(out, key_cols=["ACTARM", "CPID", "ASR"], disp_cols=z.names(out))

print(z.text(result))
