# SPDX-License-Identifier: MIT
# Zeal: FDA Table 3
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

adsl = z.R("ADSL")

z.R("set.seed(1)")

scrnfail_reas_lvls = z.c("Inclusion/exclusion criteria not met", "Subject noncompliance", "Consent withdrawn", "Other")

is_sf = z.R('adsl$TRT01A %in% "Screen Failure"')

z.R("if (!any(is_sf)) is_sf <- seq_len(nrow(adsl))%%10 == 0")

data = z.mutate(adsl, ENRLDT="ifelse(is_sf, NA, RANDDT)", ENRLFL="!is.na(ENRLDT)", RANDFL="!is_sf & !is.na(RANDDT)", SCRNFL="TRUE", SCRNFRS="factor(ifelse(is_sf, sample(scrnfail_reas_lvls, size = sum(is_sf), replace = TRUE), NA_character_), levels = scrnfail_reas_lvls)")

tbl_scrn = z.tbl_summary(data=data, include='"SCRNFL"', missing="no", label={"SCRNFL": "Subjects screened"})

tbl_scrnfrs = z.modify_indent(z.modify_indent(z.tbl_hierarchical(data=z.filter(data, "!is.na(SCRNFRS)"), denominator=adsl, id="USUBJID", variables='"SCRNFRS"', label={"..ard_hierarchical_overall..": "Screening failures"}, overall_row=True), columns="label", rows='row_type == "level"', indent=4), columns="label", rows='variable == "SCRNFRS"', indent=8)

tbl_enrl_rand = z.tbl_summary(data=data, include='c("ENRLFL", "RANDFL")', missing="no", label={"ENRLFL": "Subjects enrolled", "RANDFL": "Subjects randomized"})

result = z.modify_header(z.tbl_stack([tbl_scrn, tbl_scrnfrs, tbl_enrl_rand]), label="**Disposition**")

ard_result = z.bind_ard(z.R("gtsummary::gather_ard(tbl_scrn)$tbl_summary"), z.R("gtsummary::gather_ard(tbl_scrnfrs)$tbl_hierarchical"), z.R("gtsummary::gather_ard(tbl_enrl_rand)$tbl_summary"))

print(z.text(result))
