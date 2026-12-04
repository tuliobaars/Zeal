# SPDX-License-Identifier: MIT
# Zeal: FSTG02
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADTTE = z.datasets("ADTTE")

anl = z.filter(ADTTE, 'ITTFL == "Y"', 'PARAMCD == "OS"', 'ARM %in% c("A: Drug X", "B: Placebo")')
anl = z.mutate(anl, AVAL="day2month(AVAL)", is_event="CNSR == 0", ARM='factor(as.character(ARM), levels = c("B: Placebo", "A: Drug X"))', SEX="droplevels(factor(SEX))", BMRKR2="droplevels(factor(BMRKR2))", STRATA1="droplevels(factor(STRATA1))")
anl = z.var_relabel(anl, SEX="Sex", BMRKR2="Categorical Level Biomarker 2", STRATA1="Stratification Factor 1")

df = z.extract_survival_subgroups(variables={"tte": "AVAL", "is_event": "is_event", "arm": "ARM", "subgroups": ["SEX", "BMRKR2", "STRATA1"]}, data=anl)

tbl = z.basic_table()
tbl = z.tabulate_survival_subgroups(tbl, df, vars=["n_tot_events", "n", "n_events", "median", "hr", "ci"], time_unit="Months")

result = z.g_forest(tbl)

print(z.text(result))
