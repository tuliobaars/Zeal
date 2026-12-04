# SPDX-License-Identifier: MIT
# Zeal: PKPL04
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

# one column per exposure parameter (AUC and Cmax), one row per patient and visit
out = z.filter(adpp_plasma, 'grepl("^AUC|^CMAX", PARAMCD, ignore.case = TRUE)')
out = z.mutate(out, AVAL="round(AVAL, 3)", PARAMCD="as.character(PARAMCD)")
out = z.select(out, 'any_of(c("ARM", "USUBJID", "AVISIT", "PARAMCD", "AVAL"))')
out = z.pivot_wider(out, names_from="PARAMCD", values_from="AVAL", values_fn=z.R("dplyr::first"))
out = z.arrange(out, "ARM", "USUBJID")
out = z.var_relabel(out, ARM="Treatment Group", USUBJID="Patient ID")

result = z.as_listing(out, key_cols=["ARM", "USUBJID"], disp_cols=z.names(out))

print(z.text(result))
