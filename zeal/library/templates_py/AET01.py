# SPDX-License-Identifier: MIT
# Zeal: AET01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

adae = z.filter(ADAE, 'SAFFL == "Y"', 'ANL01FL == "Y"')
adae = z.mutate(adae, FATAL='AESDTH == "Y"', SER='AESER == "Y"', SERWD='AESER == "Y" & AEACN == "DRUG WITHDRAWN"', SERDSM='AESER == "Y" & AEACN %in% c("DRUG INTERRUPTED", "DOSE INCREASED", "DOSE REDUCED")', RELSER='AESER == "Y" & AEREL == "Y"', WD='AEACN == "DRUG WITHDRAWN"', DSM='AEACN %in% c("DRUG INTERRUPTED", "DOSE INCREASED", "DOSE REDUCED")', REL='AEREL == "Y"', RELWD='AEREL == "Y" & AEACN == "DRUG WITHDRAWN"', RELDSM='AEREL == "Y" & AEACN %in% c("DRUG INTERRUPTED", "DOSE INCREASED", "DOSE REDUCED")', SEV='AESEV == "SEVERE"')
adae = z.var_relabel(adae, FATAL="AE with fatal outcome", SER="Serious AE", SERWD="Serious AE leading to withdrawal from treatment", SERDSM="Serious AE leading to dose modification/interruption", RELSER="Related Serious AE", WD="AE leading to withdrawal from treatment", DSM="AE leading to dose modification/interruption", REL="Related AE", RELWD="Related AE leading to withdrawal from treatment", RELDSM="Related AE leading to dose modification/interruption", SEV="Severe AE (at greatest intensity)")
adae = z.df_explicit_na(adae)

aesi_vars = z.c("FATAL", "SER", "SERWD", "SERDSM", "RELSER", "WD", "DSM", "REL", "RELWD", "RELDSM", "SEV")

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.add_overall_col(lyt, label="All Patients")
lyt = z.summarize_num_patients(lyt, var="USUBJID", stats=["unique", "nonunique"], labels={"unique": "Total number of patients with at least one AE", "nonunique": "Total number of AEs"})
lyt = z.count_patients_with_flags(lyt, "USUBJID", flag_variables=aesi_vars, denom="N_col", var_labels="Total number of patients with at least one", show_labels="visible")

result = z.build_table(lyt, df=adae, alt_counts_df=adsl)

print(z.text(result))
