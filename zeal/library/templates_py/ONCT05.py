# SPDX-License-Identifier: MIT
# Zeal: ONCT05
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADRS = z.datasets("ADRS")

anl = z.filter(ADRS, 'ITTFL == "Y"', 'PARAMCD == "BESRSPI"', 'ARM %in% c("A: Drug X", "B: Placebo")')
anl = z.mutate(anl, is_rsp='AVALC %in% c("CR", "PR")', ARM='factor(as.character(ARM), levels = c("B: Placebo", "A: Drug X"))', SEX="droplevels(factor(SEX))", BMRKR2="droplevels(factor(BMRKR2))", STRATA1="droplevels(factor(STRATA1))")
anl = z.var_relabel(anl, SEX="Sex", BMRKR2="Categorical Level Biomarker 2", STRATA1="Stratification Factor 1")

df = z.extract_rsp_subgroups(variables={"rsp": "is_rsp", "arm": "ARM", "subgroups": ["SEX", "BMRKR2", "STRATA1"]}, data=anl)

result = z.basic_table()
result = z.tabulate_rsp_subgroups(result, df, vars=["n_tot", "n", "n_rsp", "prop", "or", "ci"])

print(z.text(result))
