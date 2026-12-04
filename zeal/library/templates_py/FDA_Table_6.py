# SPDX-License-Identifier: MIT
# Zeal: FDA Table 6
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

adsl = z.filter(ADSL, 'TRT01A != "Screen Failure"')

data = z.mutate(z.mutate(z.mutate(z.filter(adsl, 'SAFFL == "Y"'), TRTDUR='lubridate::interval(.data[["TRTSDTM"]], .data[["TRTEDTM"]])'), TRTDUR_MONTHS='as.numeric(TRTDUR, "months")', TRTDUR='as.numeric(TRTDUR, "days")'), D_ANY="TRTDUR >= 1", D_GT1="TRTDUR_MONTHS >= 1", D_GT3="TRTDUR_MONTHS >= 3", D_GT6="TRTDUR_MONTHS >= 6", D_GT12="TRTDUR_MONTHS >= 12")

ard_result = z.ard_stack(data, 'ard_summary(variables = TRTDUR, statistic = everything() ~ continuous_summary_fns(summaries = c("mean", "sd", "median", "min", "max", "p25", "p75"), other_stats = list(tot_exposure = function(x) sum(x, na.rm = TRUE), person_yrs = function(x) as.numeric(lubridate::duration(sum(x, na.rm = TRUE), "days"), "years"))))', 'ard_tabulate_value(variables = c(D_ANY, D_GT1, D_GT3, D_GT6, D_GT12), statistic = everything() ~ c("n", "p"))', by="TRT01A")

result = z.modify_header(z.add_variable_group_header(z.add_stat_label(z.tbl_ard_summary(ard_result, by="TRT01A", type={"TRTDUR": "continuous2"}, statistic=z.R('all_continuous() ~ c("{mean} ({sd})", "{median} ({min}, {max})", iqr = "{p25} - {p75}", "{tot_exposure} ({person_yrs})")'), label={"TRTDUR": "Duration of Treatment, days", "D_ANY": ">= 1 day", "D_GT1": ">=1 month", "D_GT3": ">=3 months", "D_GT6": ">=6 months", "D_GT12": ">=12 months"}), label=[z.R('TRTDUR ~ c("Mean (SD)", "Median (min, max)", "Interquartile range", "Total exposure (person-years)")'), z.R("all_dichotomous() ~ NA_character_")]), "Subjects Treated, by duration, n (%)", "all_dichotomous()"), z.R('label ~ "**Parameter**"'), z.R('all_stat_cols() ~ "**{level}**  \\nN = {n}"'))

print(z.text(result))
