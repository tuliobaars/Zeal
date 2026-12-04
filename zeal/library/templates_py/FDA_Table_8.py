# SPDX-License-Identifier: MIT
# Zeal: FDA Table 8
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

data = z.filter(ADAE, 'SAFFL == "Y"', 'DTHFL == "Y"')

tbl_dthcaus = z.modify_indent(z.sort_hierarchical(z.tbl_hierarchical(data, variables="DTHCAUS", id="USUBJID", by="TRT01A", denominator=adsl, overall_row=True, label={"..ard_hierarchical_overall..": "Death details", "DTHCAUS": "**Deaths**"})), columns="label", rows='variable == "DTHCAUS"', indent=4)

tbl_aesdth = z.modify_indent(z.sort_hierarchical(z.tbl_hierarchical(z.filter(data, 'AESDTH == "Y"'), variables="AEDECOD", id="USUBJID", by="TRT01A", denominator=adsl, overall_row=True, label={"..ard_hierarchical_overall..": "Adverse events with an outcome of death", "AEDECOD": "**Deaths**"})), columns="label", rows='variable == "AEDECOD"', indent=4)

result = z.tbl_stack([tbl_dthcaus, tbl_aesdth])

ard_result = z.bind_ard(z.R("gtsummary::gather_ard(tbl_dthcaus)$tbl_hierarchical"), z.R("gtsummary::gather_ard(tbl_aesdth)$tbl_hierarchical"))

print(z.text(result))
