# SPDX-License-Identifier: MIT
# Zeal: DST01_ARD
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

adsl = z.R("ADSL")

# Study and treatment status: patients per status (n, N, %)
ard_status = z.ard_stack(adsl, "ard_tabulate(variables = c(EOSSTT, EOTSTT))", by="ARM", overall=True, attributes=True, total_n=True)

# The patients who discontinued the study
adsl_disc = z.filter(adsl, 'EOSSTT == "DISCONTINUED"')

# Reasons for discontinuation (N: all the patients of adsl)
ard_reasons = z.ard_stack(adsl_disc, "ard_tabulate(variables = DCSREAS, denominator = adsl)", by="ARM", overall=True, by_stats=False)

# Every statistic, one row each
ard_result = z.bind_ard(ard_status, ard_reasons)

# The display table, made from the ARD
result = z.tbl_ard_summary(cards=ard_result, by="ARM", statistic=z.R('all_categorical() ~ "{n} ({p}%)"'), label={"EOSSTT": "Study status", "EOTSTT": "Treatment status", "DCSREAS": "Reason for study discontinuation"}, overall=True)

print(z.text(result))
