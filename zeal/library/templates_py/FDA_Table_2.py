# SPDX-License-Identifier: MIT
# Zeal: FDA Table 2
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

adsl = z.filter(ADSL, 'TRT01A != "Screen Failure"', 'SAFFL == "Y"')

result = z.remove_footnote_header(z.R('gtsummary::add_overall(gtsummary::tbl_summary(adsl, by = dplyr::all_of("TRT01A"), include = dplyr::all_of(c("SEX", "AGE", "AGEGR1", "ETHNIC", "RACE")), type = gtsummary::all_continuous() ~ "continuous2", statistic = list(gtsummary::all_continuous() ~ c("{mean} ({sd})", "{median} ({min}, {max})"), gtsummary::all_categorical() ~ "{n} ({p}%)"), label = list(AGEGR1 = "Age Group, Years")), last = TRUE, col_label = "**Total Population**  \\nN = {N}")'), columns="dplyr::everything()")

ard_result = z.R("gtsummary::gather_ard(result)$tbl_summary")

print(z.text(result))
