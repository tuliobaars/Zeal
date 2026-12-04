# SPDX-License-Identifier: MIT
# Zeal: FDA Table 18
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

adae = z.mutate(ADAE, AESIFL='ifelse(tolower(as.character(AEBODSYS)) %in% "vascular disorders", "Y", "N")')

data = z.mutate(z.filter(adae, 'SAFFL == "Y"', 'AESIFL == "Y"'), AEDECOD="droplevels(as.factor(AEDECOD))", AESEV="droplevels(as.factor(AESEV))")

data_ae_fl = z.mutate(z.distinct(z.left_join(z.select(adsl, "USUBJID", "TRT01A"), z.mutate(z.select(data, "USUBJID", "AESER", "AESDTH", "AESLIFE", "AESHOSP", "AESDISAB", "AESCONG", "AEACN"), ae_ser='any(AESER == "Y")', ae_ser_death='any(AESER == "Y" & AESDTH == "Y")', ae_ser_life='any(AESER == "Y" & AESLIFE == "Y")', ae_ser_hosp='any(AESER == "Y" & AESHOSP == "Y")', ae_ser_disab='any(AESER == "Y" & AESDISAB == "Y")', ae_ser_cong='any(AESER == "Y" & AESCONG == "Y")', ae_withdraw='any(AEACN == "DRUG WITHDRAWN")', by="USUBJID"), by="USUBJID"), "USUBJID", keep_all=True), 'across(starts_with("ae_"), ~coalesce(.x, FALSE))')

tbl_ae_gp = z.modify_indent(z.tbl_hierarchical(data, variables="AEDECOD", id="USUBJID", denominator=adsl, by="TRT01A", overall_row=True, label={"..ard_hierarchical_overall..": "[Insert AE of Interest]", "AEDECOD": "AE of Interest Assessment"}), columns="label", rows='variable != "..ard_hierarchical_overall.."', indent=4)

ard_sev = z.ard_tabulate_max(data, variables="AESEV", id="USUBJID", by="TRT01A", denominator=adsl, quiet=True)

tbl_ae_sev = z.tbl_ard_summary(ard_sev, by="TRT01A", label={"AESEV": "Maximum severity"})

tbl_ae_fl = z.modify_indent(z.tbl_summary(data_ae_fl, by='"TRT01A"', include="c(ae_ser, ae_ser_death, ae_ser_life, ae_ser_hosp, ae_ser_disab, ae_ser_cong, ae_withdraw)", missing="no", label={"ae_ser": "SAE", "ae_ser_death": "Death", "ae_ser_life": "Life-threatening", "ae_ser_hosp": "Initial or prolonged hospitalization", "ae_ser_disab": "Disability or permanent damage", "ae_ser_cong": "Congenital anomaly or birth defect", "ae_withdraw": "Resulting in treatment discontinuation"}), columns="label", rows='!variable %in% c("ae_ser", "ae_withdraw")', indent=4)

result = z.tbl_stack([tbl_ae_gp, tbl_ae_sev, tbl_ae_fl], quiet=True)

ard_result = z.bind_ard(z.R("gtsummary::gather_ard(tbl_ae_gp)$tbl_hierarchical"), ard_sev, z.R("gtsummary::gather_ard(tbl_ae_fl)$tbl_summary"))

print(z.text(result))
