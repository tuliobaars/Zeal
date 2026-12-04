# SPDX-License-Identifier: MIT
# Zeal: FDA Table 13
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

z.R("set.seed(1)")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

adae = z.mutate(ADAE, OCMQ01SC='ifelse(is.na(SMQ01SC), "NARROW", as.character(SMQ01SC))', AESER='sample(c("Y", "N"), size = n(), replace = TRUE)', OCMQ01NAM='sample(c("OCMQ1", "OCMQ2", "OCMQ3"), size = n(), replace = TRUE)')

data = z.filter(adae, 'SAFFL == "Y"', 'OCMQ01SC == "NARROW"')

sliced_data = z.pull(z.slice_head(z.count(data, "AEBODSYS", sort=True), n=3.0), "AEBODSYS")

data = z.filter(data, "AEBODSYS %in% sliced_data")

result = z.tbl_hierarchical(data, variables="c(AEBODSYS, OCMQ01NAM)", by="TRT01A", id="USUBJID", denominator=adsl, label={"AEBODSYS": "Organ System", "OCMQ01NAM": "OCMQ (Narrow)"})

ard_result = z.R("gtsummary::gather_ard(result)$tbl_hierarchical")

print(z.text(result))
