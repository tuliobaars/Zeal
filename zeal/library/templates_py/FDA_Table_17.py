# SPDX-License-Identifier: MIT
# Zeal: FDA Table 17
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

z.R("set.seed(23)")

adae = z.mutate(z.filter(ADAE, 'SAFFL == "Y"'), OCMQ01NAM="as.character(AEHLT)", OCMQ01SC='sample(c("BROAD", "NARROW"), size = n(), replace = TRUE)')

top_ocmq = z.pull(z.slice_head(z.count(adae, "OCMQ01NAM", sort=True), n=6.0), "OCMQ01NAM")

adae = z.filter(adae, "OCMQ01NAM %in% top_ocmq")

result = z.modify_missing_symbol(z.tbl_strata(z.mutate(z.select(adae, "OCMQ01SC", "TRT01A", "OCMQ01NAM", "AEBODSYS", "USUBJID"), 'across(everything(), ~{\n    if (anyNA(.)) {\n        forcats::fct_na_value_to_level(as.factor(.), level = "<Missing>")\n    } else {\n        .\n    }\n})'), z.R('~tbl_hierarchical(.x, by = TRT01A, variables = c(AEBODSYS, OCMQ01NAM), id = USUBJID, denominator = adsl, include = c(OCMQ01NAM), label = list(OCMQ01NAM ~ "OCMQ", AEBODSYS ~ "System Organ Class"))'), strata="OCMQ01SC"), '"NA"', columns="everything()", rows='row_type == "level"')

ard_result = z.R("gtsummary::gather_ard(result)[[1]]$tbl_hierarchical")

print(z.text(result))
