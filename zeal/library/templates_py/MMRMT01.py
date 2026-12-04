# SPDX-License-Identifier: MIT
# Zeal: MMRMT01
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

df = z.tidy(mmrm_results)

result = z.basic_table()
result = z.split_cols_by(result, "ARMCD", ref_group=z.R("mmrm_results$ref_level"))
result = z.add_colcounts(result)
result = z.split_rows_by(result, "AVISIT")
result = z.summarize_lsmeans(result, show_relative="increase")
result = z.append_topleft(result, "  Population Mean")
result = z.build_table(result, df, alt_counts_df=adsl)

print(z.text(result))
