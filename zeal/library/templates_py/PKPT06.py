# SPDX-License-Identifier: MIT
# Zeal: PKPT06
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

lyt = z.basic_table()
lyt = z.split_rows_by(lyt, "ARM", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Treatment Arm")
lyt = z.split_rows_by(lyt, "PARAM", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="  PK Parameter")
lyt = z.analyze_vars_in_cols(lyt, vars="AVAL", stats=["n", "mean", "sd", "cv", "geom_mean", "geom_cv", "median", "min", "max"], labels={"n": "n", "mean": "Mean", "sd": "SD", "cv": "CV (%)", "geom_mean": "Geometric Mean", "geom_cv": "CV % Geometric Mean", "median": "Median", "min": "Minimum", "max": "Maximum"})

adpp_norm = z.R('adpp_urine[grepl("norm|dose", adpp_urine$PARAM, ignore.case = TRUE), , drop = FALSE]')

z.R("if (!nrow(adpp_norm)) adpp_norm <- adpp_urine")

result = z.build_table(lyt, df=z.R("adpp_norm %>% mutate(PARAM = droplevels(factor(PARAM)))"))

print(z.text(result))
