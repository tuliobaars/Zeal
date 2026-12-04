# SPDX-License-Identifier: MIT
# Zeal: FDA Table 5
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

adsl = z.R("ADSL")

ard_status = z.ard_stack(adsl, "ard_tabulate(variables = c(EOSSTT, EOTSTT))", by="ARM", overall=True, attributes=True, total_n=True)

adsl_disc = z.filter(adsl, 'EOSSTT == "DISCONTINUED"')

ard_reasons = z.ard_stack(adsl_disc, "ard_tabulate(variables = DCSREAS, denominator = adsl)", by="ARM", overall=True, by_stats=False)

ard_result = z.bind_ard(ard_status, ard_reasons)

result = z.tbl_ard_summary(cards=ard_result, by="ARM", statistic=z.R('all_categorical() ~ "{n} ({p}%)"'), label={"EOSSTT": "Study status", "EOTSTT": "Treatment status", "DCSREAS": "Reason for study discontinuation"}, overall=True)

print(z.text(result))
