# SPDX-License-Identifier: MIT
# Zeal: AET01_ARD
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

adae = z.filter(ADAE, 'SAFFL == "Y"', 'ANL01FL == "Y"')

modified = z.c("DRUG INTERRUPTED", "DOSE INCREASED", "DOSE REDUCED")

# Per patient: the number of AEs, and whether the patient had at least one AE of each kind
ae_patients = z.summarise(adae, N_AE="n()", ANY="TRUE", FATAL='any(AESDTH %in% "Y")', SER='any(AESER %in% "Y")', SERWD='any(AESER %in% "Y" & AEACN %in% "DRUG WITHDRAWN")', SERDSM='any(AESER %in% "Y" & AEACN %in% modified)', RELSER='any(AESER %in% "Y" & AEREL %in% "Y")', WD='any(AEACN %in% "DRUG WITHDRAWN")', DSM="any(AEACN %in% modified)", REL='any(AEREL %in% "Y")', RELWD='any(AEREL %in% "Y" & AEACN %in% "DRUG WITHDRAWN")', RELDSM='any(AEREL %in% "Y" & AEACN %in% modified)', SEV='any(AESEV %in% "SEVERE")', by="USUBJID")

# Every patient of the safety population (none: no AE)
ae_flags = z.select(adsl, "USUBJID", "ACTARM")
ae_flags = z.left_join(ae_flags, ae_patients, by="USUBJID")
ae_flags = z.mutate(ae_flags, "across(ANY:SEV, ~coalesce(.x, FALSE))", N_AE="coalesce(N_AE, 0L)")

# Every statistic, one row each: patients with at least one AE of each kind (n, N, %; N: the patients of the safety population) and the number of AEs
ard_result = z.ard_stack(ae_flags, "ard_tabulate_value(variables = ANY, value = everything() ~ TRUE)", 'ard_summary(variables = N_AE, statistic = everything() ~ list(sum = sum), fmt_fun = everything() ~ list(sum = 0L), stat_label = everything() ~ list(sum = "Number of AEs"))', "ard_tabulate_value(variables = FATAL:SEV, value = everything() ~ TRUE)", by="ACTARM", overall=True, total_n=True)

# The display table, made from the ARD
result = z.tbl_ard_summary(cards=ard_result, by="ACTARM", statistic=[z.R('N_AE ~ "{sum}"'), z.R('all_dichotomous() ~ "{n} ({p}%)"')], label={"ANY": "Total number of patients with at least one AE", "N_AE": "Total number of AEs", "FATAL": "AE with fatal outcome", "SER": "Serious AE", "SERWD": "Serious AE leading to withdrawal from treatment", "SERDSM": "Serious AE leading to dose modification/interruption", "RELSER": "Related Serious AE", "WD": "AE leading to withdrawal from treatment", "DSM": "AE leading to dose modification/interruption", "REL": "Related AE", "RELWD": "Related AE leading to withdrawal from treatment", "RELDSM": "Related AE leading to dose modification/interruption", "SEV": "Severe AE (at greatest intensity)"}, overall=True)

print(z.text(result))
