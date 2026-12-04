# SPDX-License-Identifier: MIT
# Zeal: FDA Table 43
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

z.R("set.seed(1)")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

adae = z.mutate(ADAE, AESER='sample(c("Y", "N"), size = n(), replace = TRUE)', OCMQ01NAM='sample(c("OCMQ1", "OCMQ2", "OCMQ3"), size = n(), replace = TRUE)', OCMQ01SC='sample(c("BROAD", "NARROW"), size = n(), replace = TRUE)')

top_socs = z.pull(z.slice_head(z.count(adae, "AESOC", sort=True), n=3.0), "AESOC")

data = z.filter(adae, 'SAFFL == "Y"', 'TRTEMFL == "Y"', 'OCMQ01SC == "BROAD"', "AESOC %in% top_socs")

ard_result = z.ard_stack_hierarchical(data, variables="c(AEBODSYS, OCMQ01NAM, AEDECOD)", by="TRT01A", id="USUBJID", denominator=adsl, include="c(OCMQ01NAM, AEDECOD)")

result = z.tbl_ard_hierarchical(ard_result, variables="c(AEBODSYS, OCMQ01NAM, AEDECOD)", by="TRT01A", include="c(OCMQ01NAM, AEDECOD)", label={"AEBODSYS": "Organ System", "OCMQ01NAM": "OCMQ (Broad)", "AEDECOD": "Preferred Term"})

print(z.text(result))
