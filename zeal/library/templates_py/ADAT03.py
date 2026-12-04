# SPDX-License-Identifier: MIT
# Zeal: ADAT03
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

# ADAB is not part of the app's data: synthetic example data for the same patients
adab = z.tlg_example_data("ADAB", adsl)
adab = z.df_explicit_na(adab)

adpc = z.tlg_example_data("ADPC", adsl)
adpc = z.df_explicit_na(adpc)

adpc = z.R('adpc[!grepl("urine", adpc$PARAM, ignore.case = TRUE), , drop = FALSE]')
adpc = z.filter(adpc, "PARAM == PARAM[1]")

# the example data may have no AVISIT: use VISIT, else one group for all visits
z.R('if (!"AVISIT" %in% names(adab)) adab$AVISIT <- if ("VISIT" %in% names(adab)) adab$VISIT else "All visits"')

z.R('if (!"AVISIT" %in% names(adpc)) adpc$AVISIT <- if ("VISIT" %in% names(adpc)) adpc$VISIT else "All visits"')

# concentrations at the visits with an ADA sample
ada_visits = z.R("adab")
ada_visits = z.distinct(ada_visits, "USUBJID", "AVISIT")
ada_visits = z.mutate(ada_visits, AVISIT="as.character(AVISIT)")

anl = z.R("adpc")
anl = z.mutate(anl, AVISIT="as.character(AVISIT)")
anl = z.semi_join(anl, ada_visits, by=["USUBJID", "AVISIT"])
anl = z.mutate(anl, AVISIT="factor(AVISIT)")

z.R("if (!nrow(anl)) anl <- adpc %>% mutate(AVISIT = factor(AVISIT))")

lyt = z.basic_table()
lyt = z.split_rows_by(lyt, "ARM", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Treatment Group")
lyt = z.split_rows_by(lyt, "AVISIT", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="  Visit")
lyt = z.analyze_vars_in_cols(lyt, vars="AVAL", stats=["n", "mean", "sd", "median", "min", "max", "cv", "geom_mean"], labels={"n": "n", "mean": "Mean", "sd": "SD", "median": "Median", "min": "Minimum", "max": "Maximum", "cv": "CV (%)", "geom_mean": "Geometric Mean"})

result = z.build_table(lyt, df=anl)

print(z.text(result))
