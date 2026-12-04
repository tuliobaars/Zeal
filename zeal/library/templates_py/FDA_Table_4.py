# SPDX-License-Identifier: MIT
# Zeal: FDA Table 4
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

adsl = z.filter(ADSL, 'TRT01A != "Screen Failure"')

pop_vars = z.c("rand_fl", "ITTFL", "SAFFL", "prot_fl")

lbl_pop_vars = z.c("Subjects randomized", "ITT population", "Safety population", "Per-protocol population")

data = z.mutate(adsl, 'across(all_of("SAFFL"), ~. == "Y")', ITTFL="!is.na(RANDDT)", rand_fl="!is.na(RANDDT)", prot_fl='EOSSTT == "COMPLETED"')

result = z.modify_header(z.modify_indent(z.tbl_summary(data, by='"TRT01A"', statistic=[z.R('all_dichotomous() ~ "{n} ({p}%)"')], include="all_of(pop_vars)", digits=[z.R("all_categorical() ~ c(0, 1)")], label=z.setNames(z.as_list(lbl_pop_vars), pop_vars)), columns='"label"', rows='variable != "rand_fl"', indent=4), label="**Population**")

ard_result = z.R("gtsummary::gather_ard(result)$tbl_summary")

print(z.text(result))
