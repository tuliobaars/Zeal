# SPDX-License-Identifier: MIT
# Zeal: FDA Table 33
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADAE = z.datasets("ADAE")

z.R("set.seed(1)")

adae = z.mutate(ADAE, OCMQ01SC='"NARROW"', OCMQ01NAM='factor(ifelse(SEX == "M", sample(c("Erectile Dysfunction", "Gynecomastia"), n(), replace = TRUE), NA_character_), levels = c("Erectile Dysfunction", "Gynecomastia"))')

top_terms = z.pull(z.slice_head(z.count(z.filter(adae, 'SAFFL == "Y"', 'SEX == "M"'), "AEDECOD", sort=True), n=4.0), "AEDECOD")

data = z.mutate(z.select(z.filter(adae, 'SAFFL == "Y"', 'SEX == "M"', 'OCMQ01SC == "NARROW"', "AEDECOD %in% top_terms"), "OCMQ01SC", "TRT01A", "OCMQ01NAM", "AEDECOD", "USUBJID"), 'across(everything(), ~{\n    if (anyNA(.)) {\n        forcats::fct_na_value_to_level(as.factor(.), level = "<Missing>")\n    } else {\n        droplevels(as.factor(.))\n    }\n})')

denom = z.distinct(data, "USUBJID", "TRT01A")

result = z.tbl_hierarchical(data, by="TRT01A", variables="c(OCMQ01NAM, AEDECOD)", id="USUBJID", denominator=denom, include="c(AEDECOD)", label=[z.R('OCMQ01NAM ~ "OCMQ (Narrow)"'), z.R('AEDECOD ~ "Preferred Term"')])

ard_result = z.R("gtsummary::gather_ard(result)$tbl_hierarchical")

print(z.text(result))
