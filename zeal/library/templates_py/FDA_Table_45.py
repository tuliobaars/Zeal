# SPDX-License-Identifier: MIT
# Zeal: FDA Table 45
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADAE = z.datasets("ADAE")

z.R("set.seed(1)")

adae = z.mutate(ADAE, OCMQ01SC='as.factor(sample(c("BROAD", "NARROW"), n(), replace = TRUE))', OCMQ01NAM='if_else(SEX == "F", as.factor(sample(c("Abnormal Uterine Bleeding", "Amenorrhea", "Bacterial Vaginosis", "Decreased Menstrual Bleeding"), n(), replace = TRUE)), NA)')

top_terms = z.pull(z.slice_head(z.count(z.filter(adae, 'SAFFL == "Y"', 'SEX == "F"'), "AEDECOD", sort=True), n=4.0), "AEDECOD")

data = z.mutate(z.select(z.filter(adae, 'SAFFL == "Y"', 'SEX == "F"', 'OCMQ01SC == "BROAD"', "AEDECOD %in% top_terms"), "OCMQ01SC", "TRT01A", "OCMQ01NAM", "AEDECOD", "USUBJID"), 'across(everything(), ~{\n    if (anyNA(.)) {\n        forcats::fct_na_value_to_level(as.factor(.), level = "<Missing>")\n    } else {\n        droplevels(as.factor(.))\n    }\n})')

denom = z.distinct(data, "USUBJID", "TRT01A")

result = z.tbl_hierarchical(data, by="TRT01A", variables="c(OCMQ01NAM, AEDECOD)", id="USUBJID", denominator=denom, include="c(AEDECOD)", label=[z.R('OCMQ01NAM ~ "OCMQ (Broad)"'), z.R('AEDECOD ~ "Preferred Term"')])

ard_result = z.R("gtsummary::gather_ard(result)$tbl_hierarchical")

print(z.text(result))
