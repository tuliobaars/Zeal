# SPDX-License-Identifier: MIT
# Zeal: AET02_ARD
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

adae = z.filter(ADAE, 'SAFFL == "Y"', 'ANL01FL == "Y"')

# Patients with at least one AE: in all, per system organ class and per preferred term (n, N, %; N: the patients of adsl), the most frequent first
ard_patients = z.ard_stack_hierarchical(adae, variables="c(AEBODSYS, AEDECOD)", by="ACTARM", id="USUBJID", denominator=adsl, overall=True, over_variables=True)
ard_patients = z.sort_ard_hierarchical(ard_patients, sort=z.R('everything() ~ "descending"'))

# Number of AEs: in all and per system organ class
ard_events = z.ard_stack(adae, "ard_tabulate_rows()", "ard_tabulate_rows(strata = AEBODSYS)", by="ACTARM", overall=True, by_stats=False)

# Every statistic, one row each
ard_result = z.bind_ard(ard_patients, ard_events)

# The display table, made from the ARD (by treatment; the statistics of all patients and the numbers of AEs are in the ARD)
result = z.tbl_ard_hierarchical(cards=z.R('ard_patients %>% filter(group1 %in% "ACTARM" | variable %in% "ACTARM")'), variables="c(AEBODSYS, AEDECOD)", by="ACTARM", label={"..ard_hierarchical_overall..": "Total number of patients with at least one adverse event", "AEBODSYS": "Body System or Organ Class", "AEDECOD": "Dictionary-Derived Term"})

print(z.text(result))
