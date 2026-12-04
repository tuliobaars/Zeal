# SPDX-License-Identifier: MIT
# Zeal: PKPG04
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

# ADPP is not part of the app's data: synthetic example data for the same patients
adpp = z.tlg_example_data("ADPP", adsl)
adpp = z.df_explicit_na(adpp)

specimen = z.R('if ("PPSPEC" %in% names(adpp)) as.character(adpp$PPSPEC) else as.character(adpp$PARAM)')

adpp_plasma = z.R('adpp[!grepl("urine", specimen, ignore.case = TRUE), , drop = FALSE]')
adpp_plasma = z.mutate(adpp_plasma, PARAM="droplevels(factor(PARAM))")

adpp_urine = z.R('adpp[grepl("urine", specimen, ignore.case = TRUE), , drop = FALSE]')
adpp_urine = z.mutate(adpp_urine, PARAM="droplevels(factor(PARAM))")

means = z.group_by(adpp_plasma, "PARAM", "ARM")
means = z.summarise(means, MEAN="mean(AVAL, na.rm = TRUE)", SD="sd(AVAL, na.rm = TRUE)", groups="drop")

result = z.ggplot(means, z.aes(x="ARM", y="MEAN", fill="ARM"))
result = result + z.geom_col(width=0.65)
result = result + z.geom_errorbar(z.aes(ymin="MEAN", ymax="MEAN + SD"), width=0.2)
result = result + z.facet_wrap(z.R("~PARAM"), scales="free_y")
result = result + z.labs(title="Mean (+ SD) plasma PK parameters", x=None, y="Mean", fill="Treatment")
result = result + z.theme_minimal(base_size=12.0)
result = result + z.theme(z.arg("axis.text.x", z.element_blank()))

print(z.text(result))
