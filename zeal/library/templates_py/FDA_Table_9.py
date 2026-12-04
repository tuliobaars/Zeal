# SPDX-License-Identifier: MIT
# Zeal: FDA Table 9
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADAE, ADEX = z.datasets("ADAE", "ADEX")

adae = z.distinct(z.select(z.filter(ADAE, 'SAFFL == "Y"', 'DTHFL == "Y"'), "USUBJID", "TRT01A", "AGE", "SEX", "DTHADY", "DTHCAUS"), "USUBJID", "DTHCAUS", "DTHADY", keep_all=True)

adex = z.distinct(z.mutate(z.select(z.filter(ADEX, 'SAFFL == "Y"', 'PARAMCD == "TDOSE"'), "USUBJID", "AVAL", "TRTSDTM", "TRTEDTM"), DOSDUR="as.character(as.numeric(as.Date(TRTEDTM) - as.Date(TRTSDTM)) + 1)"), "USUBJID", keep_all=True)

data = z.arrange(z.select(z.left_join(adae, adex, by="USUBJID"), "TRT01A", "USUBJID", "AGE", "SEX", "DOSDUR", "DTHADY", "DTHCAUS"), "TRT01A", "USUBJID")

result = z.modify_column_alignment(z.modify_header(z.R("gtsummary::as_gtsummary(head(data, 50))"), TRT01A="**Treatment Arm**", USUBJID="**Unique  \n Subject ID**", AGE="**Age**", SEX="**Sex**", DOSDUR="**Dosing**  \n **Duration**  \n **(Days)**", DTHADY="**Study**  \n **Day of**  \n **Death**", DTHCAUS="**Cause of Death**"), "everything()", align='"left"')

print(z.text(result))
