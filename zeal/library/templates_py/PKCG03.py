# SPDX-License-Identifier: MIT
# Zeal: PKCG03
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

# ADPC is not part of the app's data: synthetic example data for the same patients
adpc = z.tlg_example_data("ADPC", adsl)
adpc = z.df_explicit_na(adpc)

is_urine = z.grepl("urine", z.R("adpc$PARAM"), ignore_case=True)

adpc_plasma = z.R("adpc[!is_urine, , drop = FALSE]")

adpc_plasma = z.filter(adpc_plasma, "PARAM == PARAM[1]")
adpc_plasma = z.mutate(adpc_plasma, PARAM="droplevels(factor(PARAM))")

adpc_urine = z.R("adpc[is_urine, , drop = FALSE]")

z.R("if (nrow(adpc_urine)) adpc_urine <- adpc_urine %>% filter(PARAM == PARAM[1]) %>% mutate(PARAM = droplevels(factor(PARAM)))")

means = z.group_by(adpc_plasma, "ARM", "NFRLT")
means = z.summarise(means, MEAN="mean(AVAL, na.rm = TRUE)", SD="sd(AVAL, na.rm = TRUE)", groups="drop")

result = z.ggplot(means, z.aes(x="NFRLT", y="MEAN", colour="ARM"))
result = result + z.geom_errorbar(z.aes(ymin="MEAN - SD", ymax="MEAN + SD"), width=0.3, alpha=0.6)
result = result + z.geom_line()
result = result + z.geom_point(size=2.0)
result = result + z.labs(title=z.paste("Mean (± SD) concentration over time:", z.R("adpc_plasma$PARAM[1]")), x="Nominal time (hr)", y=z.paste0("Concentration (", z.R("adpc_plasma$AVALU[1]"), ")"), colour="Treatment")
result = result + z.theme_minimal(base_size=13.0)

print(z.text(result))
