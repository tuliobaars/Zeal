# SPDX-License-Identifier: MIT
# Zeal: CML01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADCM = z.datasets("ADCM")

adcm = z.filter(ADCM, 'SAFFL == "Y"')
adcm = z.df_explicit_na(adcm)

out = z.mutate(adcm, CPID='paste(SITEID, SUBJID, sep = "/")', ASR='paste(AGE, substr(as.character(SEX), 1, 1), substr(as.character(RACE), 1, 1), sep = "/")')
out = z.select(out, "ACTARM", "CPID", "ASR", "CMDECOD", "CMTRT", "ASTDY", "AENDY", "CMDOSE", "CMDOSU", "CMROUTE", "CMDOSFRQ", "ATIREL")
out = z.arrange(out, "ACTARM", "CPID", "ASTDY")
out = z.var_relabel(out, ACTARM="Treatment", CPID="Center/Patient ID", ASR="Age/Sex/Race", CMDECOD="Medication Preferred Name", CMTRT="Medication Name Given by Investigator", ASTDY="Study Day of Start", AENDY="Study Day of Stop", CMDOSE="Dose", CMDOSU="Dose Unit", CMROUTE="Route", CMDOSFRQ="Frequency", ATIREL="Previous or Concomitant")

result = z.as_listing(out, key_cols=["ACTARM", "CPID", "ASR"], disp_cols=z.names(out))

print(z.text(result))
