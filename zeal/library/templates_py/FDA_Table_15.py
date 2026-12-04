# SPDX-License-Identifier: MIT
# Zeal: FDA Table 15
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

data = z.filter(ADAE, 'SAFFL == "Y"')

result = z.filter_hierarchical(z.tbl_hierarchical(data, variables="c(AEDECOD)", by="TRT01A", id="USUBJID", denominator=adsl, label=z.R('AEDECOD ~ "**Preferred Term**"')), "sum(n)/sum(N) >= 0.05")

ard_result = z.R("gtsummary::gather_ard(result)$tbl_hierarchical")

print(z.text(result))
