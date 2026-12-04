# SPDX-License-Identifier: MIT
# Zeal: ONCL01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADRS, ADTTE = z.datasets("ADSL", "ADRS", "ADTTE")

adsl = z.filter(ADSL, 'ITTFL == "Y"')

bor = z.filter(ADRS, 'ITTFL == "Y"', 'PARAMCD == "BESRSPI"')
bor = z.transmute(bor, "USUBJID", BOR="as.character(AVALC)")

tte = z.filter(ADTTE, 'ITTFL == "Y"', 'PARAMCD %in% c("OS", "PFS")')
tte = z.transmute(tte, "USUBJID", "PARAMCD", VALUE='paste0(round(day2month(AVAL), 1), ifelse(CNSR == 1, "+", ""))')
tte = z.pivot_wider(tte, names_from="PARAMCD", values_from="VALUE", values_fn=z.R("dplyr::first"))

out = z.mutate(adsl, CPID='paste(SITEID, SUBJID, sep = "/")')
out = z.select(out, "ARM", "CPID", "USUBJID", "AGE", "SEX")
out = z.left_join(out, bor, by="USUBJID")
out = z.left_join(out, tte, by="USUBJID")
out = z.select(out, "-USUBJID")
out = z.arrange(out, "ARM", "CPID")
out = z.var_relabel(out, ARM="Treatment", CPID="Center/Patient ID", AGE="Age", SEX="Sex", BOR="Best Overall Response", OS="Overall Survival (Months; + censored)", PFS="Progression-Free Survival (Months; + censored)")

result = z.as_listing(out, key_cols=["ARM", "CPID"], disp_cols=z.names(out))

print(z.text(result))
