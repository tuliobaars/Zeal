# SPDX-License-Identifier: MIT
# Zeal: FDA Table 12
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

adae = z.R("ADAE")

z.R('adae$DCSREAS[is.na(adae$DCSREAS)] <- "ADVERSE EVENT"')

data = z.filter(adae, 'SAFFL == "Y"', 'DCSREAS == "ADVERSE EVENT"')

ard_result = z.ard_stack_hierarchical(data, variables="c(AEBODSYS, AEDECOD)", by="TRT01A", denominator=adsl, id="USUBJID")

result = z.tbl_hierarchical(data, variables="c(AEBODSYS, AEDECOD)", by="TRT01A", id="USUBJID", denominator=adsl, overall_row=True, label={"..ard_hierarchical_overall..": "Subjects with at least one AE leading to treatment discontinuation"})

print(z.text(result))
