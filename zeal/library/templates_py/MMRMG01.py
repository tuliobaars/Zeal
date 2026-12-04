# SPDX-License-Identifier: MIT
# Zeal: MMRMG01
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADQS = z.datasets("ADSL", "ADQS")

adsl = z.filter(ADSL, 'ITTFL == "Y"')
adsl = z.mutate(adsl, ARMCD='factor(as.character(ARMCD), levels = c("ARM B", "ARM A", "ARM C"))')
adsl = z.df_explicit_na(adsl)

adqs = z.filter(ADQS, 'ITTFL == "Y"', 'PARAMCD == "FKSI-FWB"')
adqs = z.mutate(adqs, ARMCD='factor(as.character(ARMCD), levels = c("ARM B", "ARM A", "ARM C"))', AVISIT="droplevels(factor(AVISIT))", USUBJID="factor(USUBJID)")
adqs = z.df_explicit_na(adqs)

mmrm_results = z.fit_mmrm(vars={"response": "AVAL", "covariates": ["STRATA1", "BMRKR2"], "id": "USUBJID", "arm": "ARMCD", "visit": "AVISIT"}, data=adqs, cor_struct="unstructured", weights_emmeans="equal")

result = z.g_mmrm_lsmeans(mmrm_results, select=["estimates", "contrasts"], xlab="Visit", ylab="FKSI-FWB")

print(z.text(result))
