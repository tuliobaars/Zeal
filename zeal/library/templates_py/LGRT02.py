# SPDX-License-Identifier: MIT
# Zeal: LGRT02
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADRS = z.datasets("ADRS")

adrs = z.filter(ADRS, 'ITTFL == "Y"', 'PARAMCD == "BESRSPI"', 'ARMCD %in% c("ARM A", "ARM B")')
adrs = z.mutate(adrs, Response='as.integer(AVALC %in% c("CR", "PR"))', ARMCD='factor(as.character(ARMCD), levels = c("ARM B", "ARM A"))', SEX="droplevels(factor(SEX))")
adrs = z.var_relabel(adrs, ARMCD="Planned Arm Code", SEX="Sex", AGE="Age")

model = z.fit_logistic(adrs, variables={"response": "Response", "arm": "ARMCD", "covariates": ["AGE", "SEX"]})

# empty strings (e.g. no interaction) become "_NA_", rows that summarize_logistic() drops
df = z.tidy(model, conf_level=0.95)
df = z.df_explicit_na(df, na_level="_NA_")

result = z.basic_table()
result = z.summarize_logistic(result, conf_level=0.95, drop_and_remove_str="_NA_")
result = z.build_table(result, df=df)

print(z.text(result))
