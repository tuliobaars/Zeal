# SPDX-License-Identifier: MIT
# Zeal: FDA Table 35
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

adae = z.filter(ADAE, 'SAFFL == "Y"')

result = z.modify_header(z.tbl_hierarchical(data=adae, variables="AEBODSYS", by="ARM", denominator=adsl, id="USUBJID"), z.R('label ~ "**System Organ Class**"'), z.R('all_stat_cols() ~ "**{level}**  \\nN = {n}"'))

ard_result = z.R("gtsummary::gather_ard(result)$tbl_hierarchical")

print(z.text(result))
