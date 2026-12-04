# SPDX-License-Identifier: MIT
# Zeal: PKPG01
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

urine = z.R("if (nrow(adpc_urine)) adpc_urine else adpc_plasma")

recovered = z.arrange(urine, "USUBJID", "NFRLT")
recovered = z.group_by(recovered, "USUBJID")
recovered = z.mutate(recovered, PCT="100 * cumsum(coalesce(AVAL, 0))/sum(AVAL, na.rm = TRUE)")
recovered = z.group_by(recovered, "ARM", "NFRLT")
recovered = z.summarise(recovered, PCT="mean(PCT, na.rm = TRUE)", groups="drop")

result = z.ggplot(recovered, z.aes(x="NFRLT", y="PCT", colour="ARM"))
result = result + z.geom_line()
result = result + z.geom_point(size=2.0)
result = result + z.labs(title="Mean cumulative percentage of recovered drug", x="Nominal time (hr)", y="Cumulative recovered (%)", colour="Treatment")
result = result + z.theme_minimal(base_size=13.0)

print(z.text(result))
