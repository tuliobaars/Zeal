# SPDX-License-Identifier: MIT
# Zeal: FDA Table 51
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.mutate(z.filter(ADSL, 'SAFFL == "Y"'), any_ae='"Any AE"')

data = z.slice_tail(z.mutate(z.filter(z.left_join(z.select(ADAE, '-any_of("AGEGR1")'), z.select(adsl, "USUBJID", "AGEGR1"), by="USUBJID"), 'SAFFL == "Y"', 'TRTEMFL == "Y"'), any_ae='"Any AE"'), n=1, by='all_of(c("USUBJID", "ARM"))')

ard_summary = z.ard_tabulate(data, variables="c(any_ae, SEX, AGEGR1, RACE, ETHNIC)", by="ARM", statistic=z.R('~"n"'))

ard_ns = z.mutate(z.ard_tabulate(adsl, variables="c(any_ae, SEX, AGEGR1, RACE, ETHNIC)", by="ARM", statistic=z.R('~"n"'), stat_label=z.R('~list(n = "N_s")')), stat_name='"N_s"')

ard_p = z.select(z.mutate(z.rowwise(z.R("tidyr::pivot_wider(select(cards::bind_ard(ard_summary, ard_ns), -stat_label), names_from = stat_name, values_from = stat, values_fn = unlist)")), stat_name='"p"', stat_label='"%"', stat="if_else(n > 0, list(n/N_s), list(0))", fmt_fun="list(label_round(digits = 1, scale = 100))"), "-n", "-N_s")

ard_result = z.tidy_ard_row_order(z.R('cards::bind_ard(ard_summary, ard_ns, ard_p, ard_tabulate(adsl, variables = ARM, statistic = ~"n"))'))

result = z.modify_header(z.R('gtsummary::modify_footnote_header(gtsummary::modify_indent(gtsummary::modify_table_body(tbl_ard_summary(ard_result, by = ARM, label = list(SEX = "Sex", AGEGR1 = "Age Group, years", RACE = "Race", ETHNIC = "Ethnicity")), function(x) filter(x, !label %in% "any_ae")), columns = label, rows = variable == "any_ae", indent = 0L), footnote = "n/N_s (%)", columns = all_stat_cols())'), z.R('all_stat_cols() ~ "**{level}**  \\n N = {n}"'))

print(z.text(result))
