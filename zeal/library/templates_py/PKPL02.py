# SPDX-License-Identifier: MIT
# Zeal: PKPL02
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

urine = z.R("if (nrow(adpp_urine)) adpp_urine else adpp_plasma")

out = z.mutate(urine, AVAL="round(AVAL, 3)")
out = z.select(out, 'any_of(c("ARM", "USUBJID", "AVISIT", "PARAM", "AVAL", "AVALU"))')
out = z.arrange(out, "ARM", "USUBJID", "PARAM")
out = z.var_relabel(out, ARM="Treatment Group", USUBJID="Patient ID", PARAM="PK Parameter", AVAL="Value")

result = z.as_listing(out, key_cols=["ARM", "USUBJID"], disp_cols=z.names(out))

print(z.text(result))
