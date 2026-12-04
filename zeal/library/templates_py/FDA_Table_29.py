# SPDX-License-Identifier: MIT
# Zeal: FDA Table 29
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

z.R("set.seed(1)")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

adae = z.filter(z.mutate(ADAE, OCMQ01SC='"NARROW"', AESER='sample(c("Y", "N"), size = n(), replace = TRUE)', OCMQ01NAM='sample(c("OCMQ1", "OCMQ2", "OCMQ3"), size = n(), replace = TRUE)'), 'tolower(as.character(AEBODSYS)) == "vascular disorders"')

data = z.mutate(z.filter(adae, 'SAFFL == "Y"', 'AESER == "Y"', 'TRTEMFL == "Y"', 'OCMQ01SC == "NARROW"'), AEBODSYS="droplevels(as.factor(AEBODSYS))", AEDECOD="droplevels(as.factor(AEDECOD))")

ard_result = z.ard_stack_hierarchical(data, variables="c(AEBODSYS, OCMQ01NAM, AEDECOD)", by="TRT01A", id="USUBJID", denominator=adsl, include="c(OCMQ01NAM, AEDECOD)")

result = z.modify_header(z.tbl_ard_hierarchical(ard_result, variables="c(AEBODSYS, OCMQ01NAM, AEDECOD)", by="TRT01A", include="c(OCMQ01NAM, AEDECOD)"), label="**Organ System**")

print(z.text(result))
