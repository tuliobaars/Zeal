# SPDX-License-Identifier: MIT
# Zeal: MMRMG02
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

df = z.extract_mmrm_subgroups(fit=mmrm_results, visit=z.R("levels(adqs$AVISIT)[nlevels(adqs$AVISIT)]"), subgroups=["SEX", "BMRKR2"])

# the forest plot, drawn from the contrasts (difference in LS means and its CI)
forest = z.as_data_frame(z.R("df$contrasts"))
forest = z.mutate(forest, z.arg("label", 'ifelse(var == "ALL", as.character(subgroup), paste0(var_label, ": ", subgroup))'), z.arg("label", "factor(label, levels = rev(unique(label)))"))

result = z.ggplot(forest, z.aes(x="diff", y="label"))
result = result + z.geom_vline(xintercept=0.0, linetype="dashed", colour="grey50")
result = result + z.geom_errorbar(z.aes(xmin="lcl", xmax="ucl"), width=0.25, orientation="y")
result = result + z.geom_point(size=2.5)
result = result + z.labs(title="Difference in LS means at the last visit, by subgroup", x="Difference in LS means (95% CI)", y=None)
result = result + z.theme_minimal(base_size=12.0)

print(z.text(result))
