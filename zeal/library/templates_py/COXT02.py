# SPDX-License-Identifier: MIT
# Zeal: COXT02
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADTTE = z.datasets("ADTTE")

anl = z.filter(ADTTE, 'ITTFL == "Y"', 'PARAMCD == "OS"', 'ARM %in% c("A: Drug X", "B: Placebo")')
anl = z.mutate(anl, AVAL="day2month(AVAL)", EVENT="1 - CNSR", ARM='factor(as.character(ARM), levels = c("B: Placebo", "A: Drug X"))', SEX="droplevels(factor(SEX))", BMRKR2="droplevels(factor(BMRKR2))")

variables = z.list(time="AVAL", event="EVENT", arm="ARM", covariates=["SEX", "AGE", "BMRKR2"])

lyt = z.basic_table()
lyt = z.summarize_coxreg(lyt, variables=variables, multivar=True, control=z.control_coxreg(conf_level=0.95))

result = z.build_table(lyt, df=anl)

print(z.text(result))
