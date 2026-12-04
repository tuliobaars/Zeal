# SPDX-License-Identifier: MIT
# Zeal: RBMIT01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADQS = z.datasets("ADQS")

adqs = z.filter(ADQS, 'ITTFL == "Y"', 'PARAMCD == "FKSI-FWB"')
adqs = z.mutate(adqs, ARMCD='factor(as.character(ARMCD), levels = c("ARM B", "ARM A", "ARM C"))', AVISIT="droplevels(factor(AVISIT))", USUBJID="factor(USUBJID)", STRATA1="droplevels(factor(STRATA1))")
adqs = z.select(adqs, "USUBJID", "ARMCD", "AVISIT", "STRATA1", "BASE", "CHG")
adqs = z.as_data_frame(adqs)

vars = z.set_vars(outcome="CHG", visit="AVISIT", subjid="USUBJID", group="ARMCD", covariates=["BASE", "STRATA1"])

method = z.method_condmean(type="jackknife")

z.R("set.seed(2025)")

draws_obj = z.draws(data=adqs, vars=vars, method=method)

impute_obj = z.impute(draws_obj, references={"ARM A": "ARM B", "ARM B": "ARM B", "ARM C": "ARM B"})

analyse_obj = z.analyse(impute_obj, z.fn("ancova"), vars=vars)

pool_obj = z.pool(analyse_obj)

result = z.as_data_frame(pool_obj)

print(z.text(result))
