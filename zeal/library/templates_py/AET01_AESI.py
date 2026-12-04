# SPDX-License-Identifier: MIT
# Zeal: AET01_AESI
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

adae = z.filter(ADAE, 'SAFFL == "Y"', 'ANL01FL == "Y"')
adae = z.mutate(adae, AESI="TMP_SMQ01 | TMP_SMQ02 | TMP_CQ01", AESI_FATAL='AESI & AESDTH == "Y"', AESI_SER='AESI & AESER == "Y"', AESI_REL='AESI & AEREL == "Y"', AESI_WD='AESI & AEACN == "DRUG WITHDRAWN"', AESI_DSM='AESI & AEACN %in% c("DRUG INTERRUPTED", "DOSE INCREASED", "DOSE REDUCED")', AESI_GR34='AESI & AETOXGR %in% c("3", "4")')
adae = z.var_relabel(adae, AESI="Any AE of special interest (AESI)", AESI_FATAL="AESI with fatal outcome", AESI_SER="Serious AESI", AESI_REL="Related AESI", AESI_WD="AESI leading to withdrawal from treatment", AESI_DSM="AESI leading to dose modification/interruption", AESI_GR34="Grade 3-4 AESI")
adae = z.df_explicit_na(adae)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.add_overall_col(lyt, label="All Patients")
lyt = z.count_patients_with_flags(lyt, "USUBJID", flag_variables=["AESI", "AESI_FATAL", "AESI_SER", "AESI_REL", "AESI_WD", "AESI_DSM", "AESI_GR34"], denom="N_col", var_labels="Total number of patients with at least one", show_labels="visible", table_names="aesi_overall")
lyt = z.count_patients_with_flags(lyt, "USUBJID", flag_variables=["TMP_SMQ01", "TMP_SMQ02", "TMP_CQ01"], denom="N_col", var_labels="Patients with AESI by basket", show_labels="visible", table_names="aesi_baskets")

result = z.build_table(lyt, df=adae, alt_counts_df=adsl)

print(z.text(result))
