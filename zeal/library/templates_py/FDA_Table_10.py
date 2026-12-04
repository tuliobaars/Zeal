# SPDX-License-Identifier: MIT
# Zeal: FDA Table 10
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

adae = z.filter(ADAE, 'SAFFL == "Y"', 'AESER == "Y"')

result = z.tbl_hierarchical(adae, variables="c(AESOC, AEDECOD)", by="TRT01A", id="USUBJID", denominator=adsl, overall_row=True, label=z.R('"..ard_hierarchical_overall.." ~ "Any SAE"'))

ard_result = z.R("gtsummary::gather_ard(result)$tbl_hierarchical")

print(z.text(result))
