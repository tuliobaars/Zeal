# SPDX-License-Identifier: MIT
# Zeal: FDA Table 37
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADVS = z.datasets("ADSL", "ADVS")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

advs = z.R("ADVS")

data = z.mutate(z.slice_max(z.filter(advs, 'SAFFL == "Y"', 'PARAMCD == "DIABP"', "AVISITN >= 2"), "AVAL", n=1, by="USUBJID", with_ties=False), L60="AVAL < 60", G60="AVAL > 60", G90="AVAL > 90", G110="AVAL > 110", GE120="AVAL >= 120")

unit_lbl = z.R('if ("VSORRESU" %in% names(data)) data$VSORRESU[1] else as.character(data$AVALU[1])')

ard_result = z.bind_ard(z.ard_tabulate_value(data, variables="c(L60, G60, G90, G110, GE120)", by="TRT01A", statistic=z.R('~c("n", "p")'), denominator=z.distinct(data, "USUBJID", "TRT01A")), z.ard_tabulate(adsl, variables="TRT01A"))

result = z.modify_header(z.tbl_ard_summary(ard_result, by="TRT01A", label={"L60": "<60", "G60": ">60", "G90": ">90", "G110": ">110", "GE120": ">=120"}), z.R('label ~ paste0("**Diastolic Blood Pressure (", unit_lbl, ")**")'), z.R('all_stat_cols() ~ "**{level}**  \\nN = {n}"'))

print(z.text(result))
