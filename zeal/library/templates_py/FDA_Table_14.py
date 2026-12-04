# SPDX-License-Identifier: MIT
# Zeal: FDA Table 14
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

adae = z.R("ADAE")

sliced_data = z.pull(z.slice_min(z.count(adae, "AESOC"), order_by="n", n=5.0), "AESOC")

data = z.filter(adae, "AESOC %in% sliced_data")

ard_result = z.ard_stack_hierarchical(data, variables="c(AESOC, AEDECOD)", by="TRT01A", id="USUBJID", denominator=adsl)

result = z.tbl_ard_hierarchical(ard_result, variables="c(AESOC, AEDECOD)", by="TRT01A", label={"AESOC": "System Organ Class", "AEDECOD": "Preferred Term"})

print(z.text(result))
