# SPDX-License-Identifier: MIT
# Zeal: FDA Table 36
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADVS = z.datasets("ADSL", "ADVS")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

advs = z.R("ADVS")

data = z.mutate(z.slice_max(z.filter(advs, 'SAFFL == "Y"', 'PARAMCD == "SYSBP"', "AVISITN >= 2"), "AVAL", n=1, by="USUBJID", with_ties=False), L90="AVAL < 90", GE90="AVAL >= 90", GE120="AVAL >= 120", GE140="AVAL >= 140", GE160="AVAL >= 160", GE180="AVAL >= 180")

unit_lbl = z.R('if ("VSORRESU" %in% names(data)) data$VSORRESU[1] else as.character(data$AVALU[1])')

ard_result = z.bind_ard(z.ard_tabulate_value(data, variables="c(L90, GE90, GE120, GE140, GE160, GE180)", by="TRT01A", statistic=z.R('~c("n", "p")'), denominator=z.distinct(data, "USUBJID", "TRT01A")), z.ard_tabulate(adsl, variables="TRT01A"))

result = z.modify_header(z.tbl_ard_summary(ard_result, by="TRT01A", label={"L90": "<90", "GE90": ">=90", "GE120": ">=120", "GE140": ">=140", "GE160": ">=160", "GE180": ">=180"}), z.R('label ~ paste0("**Systolic Blood Pressure (", unit_lbl, ")**")'), z.R('all_stat_cols() ~ "**{level}**  \\nN = {n}"'))

print(z.text(result))
