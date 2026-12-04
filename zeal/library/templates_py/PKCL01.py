# SPDX-License-Identifier: MIT
# Zeal: PKCL01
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

out = z.select(adpc_plasma, 'any_of(c("ARM", "USUBJID", "AVISIT", "NFRLT", "AFRLT", "AVAL", "AVALU"))')
out = z.arrange(out, "ARM", "USUBJID", "NFRLT")
out = z.var_relabel(out, ARM="Treatment Group", USUBJID="Patient ID", AVAL=z.paste("Concentration:", z.R("adpc_plasma$PARAM[1]")))

result = z.as_listing(out, key_cols=["ARM", "USUBJID"], disp_cols=z.names(out))

print(z.text(result))
