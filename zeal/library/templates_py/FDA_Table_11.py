# SPDX-License-Identifier: MIT
# Zeal: FDA Table 11
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

adae = z.R("ADAE")

z.R("set.seed(1)")

adae = z.mutate(adae, OCMQ01SC='sample(c("NARROW", "BROAD"), size = nrow(adae), replace = TRUE)', OCMQ01NAM='sample(c("OCMQ1", "OCMQ2", "OCMQ3"), size = nrow(adae), replace = TRUE)', AE_serious='sample(c("Y", "N"), size = nrow(adae), replace = TRUE)')

data = z.filter(adae, 'SAFFL == "Y"', 'AE_serious == "Y"', 'OCMQ01SC == "NARROW"')

sliced_data = z.pull(z.slice_head(z.count(data, "AEBODSYS", sort=True), n=3.0), "AEBODSYS")

data = z.filter(data, "AEBODSYS %in% sliced_data")

ard_result = z.ard_stack_hierarchical(data, variables="c(AEBODSYS, OCMQ01NAM)", by="TRT01A", denominator=adsl, id="USUBJID")

result = z.tbl_hierarchical(data, variables="c(AEBODSYS, OCMQ01NAM)", by="TRT01A", id="USUBJID", include="OCMQ01NAM", denominator=adsl, overall_row=False, label={"AEBODSYS": "**Organ System**", "OCMQ01NAM": "**OCMQ (Narrow)**"})

print(z.text(result))
