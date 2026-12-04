# SPDX-License-Identifier: MIT
# Zeal: FDA Table 7
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'TRT01A != "Screen Failure"', 'SAFFL == "Y"')

adae = z.filter(ADAE, 'SAFFL == "Y"')

data = z.R("adae")

sae_vars = z.list(z.arg("SAE", "AESER"), z.arg("Death", "AESDTH"), z.arg("Life-threatening", "AESLIFE"), z.arg("Initial or prolonged hospitalization", "AESHOSP"), z.arg("Disability or permanent damage", "AESDISAB"))

tbl_sae = z.modify_indent(z.tbl_stack(z.lapply(z.seq_along(sae_vars), z.R('function(i) {\n    d_sub <- mutate(filter(data, .data[[sae_vars[[i]]]] == "Y"), !!sae_vars[[i]] := names(sae_vars)[i])\n    tbl_hierarchical(data = d_sub, variables = all_of(sae_vars[[i]]), by = TRT01A, id = USUBJID, denominator = adsl, label = sae_vars[[i]] ~ "Event")\n}'))), '"label"', rows="tbl_id1 != 1", indent=4)

disc_ae = z.mutate(z.filter(adae, 'AESER == "Y" & EOSSTT == "DISCONTINUED"'), AEDISC='"AE leading to permanent discontinuation of treatment"')

tbl_disc_ae = z.tbl_hierarchical(data=disc_ae, variables="AEDISC", by="TRT01A", id="USUBJID", denominator=adsl, label=z.R('AEDISC ~ "Event"'))

dose_mod_ae = z.mutate(data, AEACN='case_when(AEACN == "DRUG INTERRUPTED" ~ "AE leading to interruption of study drug", AEACN == "DOSE REDUCED" ~ "AE leading to reduction of study drug", AEACN == "DOSE RATE REDUCED" ~ "AE leading to dose delay of study drug", .default = "Other")')

tbl_dose_mod_ae = z.modify_indent(z.tbl_hierarchical(data=dose_mod_ae, denominator=adsl, id='"USUBJID"', by='"TRT01A"', variables='"AEACN"', label=z.R('list(AEACN ~ "Event", ..ard_hierarchical_overall.. = "AE leading to action taken of treatment")'), overall_row=True), columns="label", rows='variable == "AEACN"', indent=4)

tbl_any_ae = z.modify_indent(z.tbl_hierarchical(data=z.mutate(adae, AESEV="factor(.data$AESEV, ordered = TRUE)"), variables="AESEV", by="TRT01A", id="USUBJID", denominator=adsl, label=z.R('list(AESEV ~ "Event", ..ard_hierarchical_overall.. = "Any AE")'), overall_row=True), columns="label", rows='variable == "AESEV"', indent=4)

result = z.modify_header(z.tbl_stack([tbl_sae, tbl_disc_ae, tbl_dose_mod_ae, tbl_any_ae]), label="**Adverse Event Category**")

ard_result = z.R("gtsummary::gather_ard(tbl_any_ae)$tbl_hierarchical")

print(z.text(result))
