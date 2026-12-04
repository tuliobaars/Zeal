# SPDX-License-Identifier: MIT
# Zeal: FDA Table 38
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADVS = z.datasets("ADSL", "ADVS")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

advs = z.R("ADVS")

data = z.mutate(z.slice_min(z.filter(advs, 'SAFFL == "Y"', 'PARAMCD %in% c("DIABP", "SYSBP")', "AVISITN >= 2"), "AVAL", n=1, by="c(USUBJID, PARAMCD)", with_ties=False), SBP90='PARAMCD == "SYSBP" & AVAL < 90', DBP60='PARAMCD == "DIABP" & AVAL < 60')

unit_lbl = z.R('if ("VSORRESU" %in% names(data)) data$VSORRESU[1] else as.character(data$AVALU[1])')

ard_result = z.bind_ard(z.ard_tabulate_value(data, variables="c(SBP90, DBP60)", by="TRT01A", statistic=z.R('~c("n", "p")'), denominator=z.distinct(data, "USUBJID", "TRT01A")), z.ard_tabulate(adsl, variables="TRT01A"))

result = z.modify_header(z.tbl_ard_summary(ard_result, by="TRT01A", label={"SBP90": "SBP<90", "DBP60": "DBP<60"}), z.R('label ~ paste0("**Blood Pressure (", unit_lbl, ")**")'), z.R('all_stat_cols() ~ "**{level}**  \\nN = {n}"'))

print(z.text(result))
